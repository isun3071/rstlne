"""The reader's read of every letter call on the web page: the bot's reader judges each seat's call on the board as it
stood, as the letter study does (rstlne/analysis/letters.py)."""

import json
import random

from fastapi.testclient import TestClient

from rstlne.engine.puzzle import Puzzle
from rstlne.engine.rules import new_game, public_view
from rstlne.engine.state import Result, Solve
from rstlne.players.bot.belief import Belief, LetterStats
from rstlne.players.bot.player import BotPlayer
from rstlne.players.bot.reader import LETTERS, FrequencyReader
from rstlne.players.bot.seed import view_seed
from rstlne.web import server
from rstlne.web.reads import LETTER_CALLS, Judge, judged
from rstlne.web.replay import reads_of, replay
from rstlne.web.session import WebGame, WebHuman

PUZZLES = [Puzzle("Phrase", "BREAK THE ICE"), Puzzle("Thing", "SPARE TIRE"), Puzzle("Place", "HOT SPRINGS"),
           Puzzle("Food & Drink", "HOT COCOA")]
BONUS = Puzzle("Phrase", "GOOD LUCK", bonus=True)


def state(rules, wheel_spec, seed=7):
    return new_game(seed, rules, wheel_spec, PUZZLES, BONUS)


class Model(BotPlayer):
    """A seat the page knows as a model's: the bot plays it, but it has no read of its own."""

    def describe(self) -> dict:
        return {"kind": "llm", "model": "test/model"}


class Counting(FrequencyReader):
    def __init__(self):
        self.calls = []

    def read(self, view, refuted=frozenset(), suggested=None):
        self.calls.append((view.round_number, view.used_letters, refuted))
        return super().read(view, refuted)


class Seeded(FrequencyReader):
    """A reader whose odds hang on the whole view, as the full reader's samples do (seeded by view_seed)."""

    def read(self, view, refuted=frozenset(), suggested=None):
        rng = random.Random(view_seed(view))
        pool = sorted(LETTERS - set(view.used_letters))
        return Belief(letters={c: LetterStats(0.01 + 0.98 * rng.random(), 1.0, 1.0) for c in pool}, answers=(), oov=1.0)


def play(rules, wheel_spec, path, judge, seats=None):
    players = seats or [Model(0, rules, wheel_spec, FrequencyReader()),
                        *(BotPlayer(i, rules, wheel_spec, FrequencyReader()) for i in (1, 2))]
    game = WebGame(state(rules, wheel_spec), players, path, pause=0, solve_pause=0, judge=judge)
    events = []
    sub = game.subscribe()
    game.start()
    game.thread.join(60)
    while (e := game.next_event(sub, 0)) is not None:
        events.append(e)
    return events


def letter_rows(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return [r for r in rows if r["type"] == "action" and r["action"]["kind"] in LETTER_CALLS and r["state"]["round"]]


# The judgment of one call

def board_view(rules, wheel_spec, used):
    from dataclasses import replace
    s = state(rules, wheel_spec)
    return public_view(replace(s, round=replace(s.round, used=frozenset(used))), 0)


def test_a_call_is_judged_against_every_open_letter_of_its_kind(rules, wheel_spec):
    view = board_view(rules, wheel_spec, "RSTLNE")  # BREAK THE ICE with R S T L N E called
    belief = Belief(letters={"B": LetterStats(0.5, 1.0, 1.0), "C": LetterStats(0.8, 1.0, 1.0), "K": LetterStats(0.5, 1.0, 1.0),
                             "H": LetterStats(0.3, 1.0, 1.0), "A": LetterStats(0.9, 1.0, 1.0)},
                    answers=(("BREAK THE ICE", 0.4), ("BREAK THE ACE", 0.1)), oov=0.2, distinct=7)
    out = judged(belief, view, "K", found=1)
    assert out["letter"] == "K" and not out["vowel"] and out["p"] == 0.5 and out["found"] == 1
    assert out["open"] == 16  # 21 consonants less R S T L N: the vowel A doesn't count against a consonant
    assert out["best"] == ["C", 0.8, 1.0] and out["rank"] == 2  # C is likelier; B ties K, so K is second
    assert out["rule"] == ["H", 0.3, 1.0]  # English frequency order's first open consonant: T N S are called
    assert [o[0] for o in out["odds"][:4]] == ["C", "B", "K", "H"]  # likeliest first, ties in frequency order
    assert out["answers"] == [["BREAK THE ICE", 0.4], ["BREAK THE ACE", 0.1]] and out["best_answer"] == "BREAK THE ICE"
    assert out["oov"] == 0.2 and out["distinct"] == 7 and out["raw"] == 0.4
    k = out["breakdown"]  # its odds through the top answers: K is hidden in BREAK, once, in both
    assert k["answers"] == [["BREAK THE ICE", 0.4, 1], ["BREAK THE ACE", 0.1, 1]] and k["p"] == 0.5


def test_a_vowel_is_judged_against_the_open_vowels(rules, wheel_spec):
    view = board_view(rules, wheel_spec, "RSTLNE")
    belief = Belief(letters={"A": LetterStats(0.9, 1.0, 1.0), "I": LetterStats(0.7, 1.0, 1.0)}, answers=(), oov=1.0)
    out = judged(belief, view, "I", found=1)
    assert out["vowel"] and out["open"] == 4 and out["rank"] == 2 and out["best"][0] == "A" and out["rule"][0] == "A"


def test_a_letter_called_again_is_a_repeat_not_a_rank_among_the_open_letters(rules, wheel_spec):
    view = board_view(rules, wheel_spec, "RSTLNE")  # a model or a human may call N again; a bot never does
    belief = Belief(letters={"C": LetterStats(0.8, 1.0, 1.0), "K": LetterStats(0.5, 1.0, 1.0)}, answers=(), oov=1.0)
    out = judged(belief, view, "N", found=0)
    assert out["repeat"] and out["rank"] is None and out["p"] == 0 and out["found"] == 0
    assert out["open"] == 16 and "N" not in [o[0] for o in out["odds"]] and out["best"][0] == "C"
    assert not judged(belief, view, "K", found=1)["repeat"]


def test_a_wrong_solve_rules_its_answer_out_for_the_rest_of_the_round(rules, wheel_spec):
    reader = Counting()
    judge = Judge(reader, 6)
    view = board_view(rules, wheel_spec, "RSTLNE")
    judge.note(Result(seat=1, action=Solve("BREAK THE NICE"), outcome="wrong_solve"), 1)
    judge.read(view)
    assert reader.calls[-1][2] == frozenset({"BREAK THE NICE"})
    judge.read(view)
    assert len(reader.calls) == 1  # the same board is read once


# Live games, logs, and replays

def test_every_seats_letter_call_gets_the_readers_read_when_no_human_plays(rules, wheel_spec, tmp_path):
    path = tmp_path / "game.jsonl"
    events = play(rules, wheel_spec, path, Judge(FrequencyReader(), 6))
    reads = [e for e in events if e["type"] == "read"]
    calls = letter_rows(path)
    assert reads and len(reads) == len(calls)
    moves = {e["index"]: e for e in events if e["type"] == "move"}
    for read, row in zip(reads, calls):
        assert moves[read["move"]]["kind"] == row["action"]["kind"] and read["seat"] == row["seat"]
        assert read["letter"] == row["action"]["letter"] and read["found"] == row["result"]["count"]
        assert read["round"] == row["state"]["round"]["number"] and 0 <= read["shown"] <= 1
        assert 1 <= read["rank"] <= read["open"] == len(read["odds"]) and read["best"] == read["odds"][0]
    assert 0 in {e["seat"] for e in reads}  # the model's seat too, which has no read of its own
    assert not any(e["type"] == "mind" and e["seat"] == 0 for e in events)
    logged = [json.loads(line) for line in path.read_text().splitlines()]
    assert sum(r["type"] == "read" for r in logged) == len(reads)  # the log keeps them for replays


def test_with_a_human_seated_no_read_is_computed_or_sent(rules, wheel_spec, tmp_path):
    reader = Counting()
    human = WebHuman(0, emit=lambda e: None, seconds=10)
    game = WebGame(state(rules, wheel_spec), [human, BotPlayer(1, rules, wheel_spec, FrequencyReader()),
                                              BotPlayer(2, rules, wheel_spec, FrequencyReader())],
                   tmp_path / "game.jsonl", pause=0, solve_pause=0, judge=Judge(reader, 6))
    assert game.judge is None  # it would give the board away


def test_the_server_judges_calls_only_in_games_no_human_plays(tmp_path, monkeypatch):
    made = []
    real = server.WebGame

    def spy(*args, **kwargs):
        made.append((kwargs.get("judge"), args[1]))
        return real(*args, **kwargs)

    monkeypatch.setattr(server, "WebGame", spy)
    app = server.create_app(log_dir=tmp_path, pause=0, solve_pause=0)
    with TestClient(app) as c:
        for seats in (["bot", "bot", "bot"], ["human", "bot", "bot"]):
            game_id = c.post("/api/games", json={"seats": seats, "seed": 5}).json()["id"]
            c.delete(f"/api/games/{game_id}")
    (judge, players), (none, _) = made
    assert isinstance(judge, Judge) and none is None
    assert judge.reader is players[0].reader  # a bot seat's reader, not another copy of the word data


def seeded_game(rules, wheel_spec, path):
    """Seat 1 a model's (the bot plays it), seats 2 and 3 version 6 bots, all reading with one seeded reader."""
    reader = Seeded()
    players = [Model(0, rules, wheel_spec, reader), *(BotPlayer(i, rules, wheel_spec, reader, version=6) for i in (1, 2))]
    return play(rules, wheel_spec, path, Judge(reader, 6), seats=players)


def test_a_live_read_is_the_one_a_replay_rebuilds(rules, wheel_spec, tmp_path):
    # the beat before a spin reads the board too, in another phase on another wedge, and a bot reads boards on others'
    # turns: each call's read is still the one a log without reads gets back
    path = tmp_path / "game.jsonl"
    live = json.loads(json.dumps([e for e in seeded_game(rules, wheel_spec, path) if e["type"] == "read"]))
    assert len(live) >= 10 and {0, 1, 2} <= {e["seat"] for e in live}
    assert live == json.loads(json.dumps(reads_of(path, Judge(Seeded(), 6))))


def test_a_bots_read_of_its_call_is_the_read_it_played_by(rules, wheel_spec, tmp_path):
    # the reader's chip on a bot's card gives the letter the odds its own letter chips give it
    events = seeded_game(rules, wheel_spec, tmp_path / "game.jsonl")
    assert {e["seat"]: e["basis"] for e in events if e["type"] == "read"} == {0: "view", 1: "own", 2: "own"}
    minds = {e["move"]: e for e in events if e["type"] == "mind"}
    checked = 0
    for read in (e for e in events if e["type"] == "read" and e["seat"] in (1, 2)):
        ranked = (minds[read["move"]].get("letters") or {}).get("ranked") or []
        own = next((row[1] for row in ranked if row[0] == read["letter"]), None)
        if own is not None:
            assert read["p"] == own
            checked += 1
    assert checked >= 5


def test_a_replay_gives_back_the_logged_reads(rules, wheel_spec, tmp_path):
    path = tmp_path / "game.jsonl"
    events = play(rules, wheel_spec, path, Judge(FrequencyReader(), 6))
    live = [e for e in events if e["type"] == "read"]
    out = replay(path)
    assert [e for e in out["events"] if e["type"] == "read"] == json.loads(json.dumps(live))
    assert out["meta"]["letter_calls"] == out["meta"]["reads"] == len(live)


def test_the_server_reads_a_logs_calls_on_request_as_a_live_game_would(rules, wheel_spec, tmp_path):
    path = tmp_path / "20261209-120000-seed7.jsonl"
    events = play(rules, wheel_spec, path, Judge(FrequencyReader(), 6))
    live = json.loads(json.dumps([e for e in events if e["type"] == "read"]))
    old = tmp_path / "old" / path.name  # the same game as an older log, or a game a human played: no reads in it
    old.parent.mkdir()
    old.write_text("".join(line + "\n" for line in path.read_text().splitlines() if json.loads(line)["type"] != "read"))
    meta = replay(old)["meta"]
    assert meta["reads"] == 0 and meta["letter_calls"] == len(live)
    stale = tmp_path / "stale.jsonl"  # read lines from before each read said what it read (a beat's view, not the call's)
    stale.write_text("".join(json.dumps({k: v for k, v in json.loads(line).items() if k != "basis"}) + "\n"
                             for line in path.read_text().splitlines()))
    assert replay(stale)["meta"]["reads"] == 0 and not any(e["type"] == "read" for e in replay(stale)["events"])
    app = server.create_app(log_dir=old.parent, pause=0, solve_pause=0)
    with TestClient(app) as c:
        got = c.get(f"/api/logs/{old.name}/reads").json()
        assert got["reads"] == live
        assert c.get("/api/logs/..%2Fconfig.toml/reads").status_code in (400, 404)

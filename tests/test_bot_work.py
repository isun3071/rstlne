"""The bot's shown work: each decision's worths term by term, recomputed by the functions it chose by, so the totals
match its record, and asking for the work never changes a move."""

import json
from dataclasses import replace

import pytest
from bot_fixtures import SURE, view_at
from helpers import BONUS, PUZZLES, start

from rstlne.players.bot import versions
from rstlne.players.bot.player import BotPlayer
from rstlne.players.bot.reader import WordListReader
from rstlne.players.bot.steal import logistic
from rstlne.players.hybrid import HybridSteal
from rstlne.runner import GameLog, play_game

V6 = replace(versions.knobs(6), samples=120)
WORDS = {w: 50 for p in (*PUZZLES, BONUS) for w in p.answer.replace("-", " ").split()}
WORDS.update({"WELL-KNOWN": 40, "WHEAT": 30, "BANANAS": 20, "GOLDEN": 30, "FRACTURE": 5, "BIG": 60, "DIG": 20})
close = lambda a, b: a == pytest.approx(b, rel=1e-9, abs=1e-9)


def game(rules, spec, path, show, knobs=V6):
    reader = WordListReader(WORDS, knobs)
    players = [BotPlayer(i, rules, spec, reader, version=6, knobs=knobs) for i in range(3)]
    for p in players:
        p.show_work = show
    with GameLog(path, start(rules, spec), players) as log:
        play_game(start(rules, spec), players, log)
    return [r for r in map(json.loads, path.read_text().splitlines()) if r["type"] == "action"]


@pytest.fixture(scope="module")
def rows(tmp_path_factory, rules, wheel_spec):
    return game(rules, wheel_spec, tmp_path_factory.mktemp("work") / "game.jsonl", show=True)


def test_showing_its_work_never_changes_a_move(rules, wheel_spec, tmp_path, rows):
    plain = game(rules, wheel_spec, tmp_path / "plain.jsonl", show=False)
    assert [r["action"] for r in plain] == [r["action"] for r in rows]
    assert not any("work" in r["raw"] for r in plain)  # tournaments and self-play log no work
    assert sum("work" in r["raw"] for r in rows) > len(rows) / 2


def test_each_moves_worth_adds_up_to_the_worth_it_chose_by(rows):
    checked = 0
    for r in rows:
        values, work = r["raw"].get("values") or {}, r["raw"].get("work") or {}
        for kind, value in values.items():
            move = work["moves"][kind]
            assert close(move["total"], value), (kind, move, value)
            checked += 1
        if "solve" in values:
            s = work["moves"]["solve"]
            wrong, back = s["wrong"], s["wrong"]["back"]
            assert close(s["total"], s["c"] * s["won"] + (1 - s["c"]) * wrong["total"])
            assert close(wrong["total"], wrong["steal"] * wrong["stolen"] + (1 - wrong["steal"]) * back["total"])
            assert close(back["total"], back["race"] * back["won"] + (1 - back["race"]) * back["stolen"])
            assert close(back["race"], back["turn"] / (back["turn"] + (1 - back["turn"]) * wrong["steal"]))
        if "spin" in values:
            spin = work["moves"]["spin"]
            assert close(sum(g["share"] for g in spin["wedges"]), 1)
            assert close(spin["total"], sum(g["share"] * g["value"] for g in spin["wedges"]))
    assert checked > 10


def test_each_letters_odds_come_from_its_sampled_answers_and_its_worth_matches(rows):
    checked = 0
    for r in rows:
        pick, work = r["raw"].get("letter_pick"), r["raw"].get("work") or {}
        if not pick or not work.get("letters"):
            continue
        for (letter, p, count, value), shown in zip(pick["ranked"], work["letters"]):
            odds = shown["odds"]
            assert shown["letter"] == letter and close(odds["p"], p) and close(odds["count"], count)
            from_top = sum(share for _, share, copies in odds["answers"] if copies)
            assert from_top <= p + 1e-9 and close(odds["rest"], max(0.0, p - from_top))
            if value is not None and shown.get("worth"):
                w = shown["worth"]
                assert close(w["total"], value)
                assert close(w["total"], w["p"] * w["hit"]["total"] + (1 - w["p"]) * w["miss"]["total"])
                checked += 1
    assert checked > 5


def test_the_steal_odds_combine_each_opponents_chance_in_turn(rows):
    checked = 0
    for r in rows:
        work = r["raw"].get("work") or {}
        if r["raw"].get("p_steal") is None or "steal" not in work:
            continue
        steal = work["steal"]
        nxt, after = steal["next"], steal["after"]
        assert close(steal["total"], r["raw"]["p_steal"])
        assert close(steal["total"], nxt["q"] + (1 - nxt["q"]) * after["q"])
        for seat in (nxt, after):  # version 6: model and bot curves mixed by how model-like the seat plays
            assert close(seat["prior"], seat["llm_like"] * seat["as_model"] + (1 - seat["llm_like"]) * seat["as_bot"])
            odds = seat["prior"] / (1 - seat["prior"]) * (seat["solves"] + seat["k"]) / (seat["expected"] + seat["k"])
            assert close(seat["q"], odds / (1 + odds))
        checked += 1
    assert checked > 10


def test_from_round_3_taking_the_round_is_worth_its_chance_to_win(rows):
    checked = 0
    for r in rows:
        work = r["raw"].get("work") or {}
        if "goal" not in work or "solve" not in work.get("moves", {}):
            continue
        goal = work["goal"]
        assert work["win"] and close(goal["chance"], work["moves"]["solve"]["won"])
        me = r["seat"]
        assert goal["after"][me] == goal["totals"][me] + goal["banked"]
        assert goal["lead"] == goal["after"][me] - max(t for i, t in enumerate(goal["after"]) if i != me)
        checked += 1
    assert checked > 0


def test_the_known_answer_plan_shows_solving_now_against_spinning_again(rules, wheel_spec):
    class Fixed:
        name = "fixed"

        def read(self, view, refuted=frozenset(), suggested=None):
            return SURE

    bot = BotPlayer(0, rules, wheel_spec, Fixed(), version=6)
    bot.show_work = True
    bot.decide(view_at(rules, wheel_spec, bank=3000)[0])
    raw = bot.last_call.raw
    plan = raw["work"]["plan"]
    assert close(plan["solve"]["total"], raw["planner_values"]["solve"])
    assert close(plan["spin"]["total"], raw["planner_values"]["spin"])
    assert plan["answer"] == "WHEEL OF FORTUNE" and plan["letters"]  # its consonants left, most copies first


def test_a_hybrids_steal_odds_show_its_models_own_curve():
    knobs = versions.knobs(6)
    steal = HybridSteal(0, knobs, (-3.0, 4.0, 2.0, 1.5))
    steal.readable = 1
    parts = steal.parts(1, 0.4, 0.6)
    assert close(parts["as_model"], 1 / (1 + 2.718281828459045 ** -(-3.0 + 4.0 * 0.4 + 2.0 * 0.6 + 1.5)))
    assert close(parts["as_bot"], logistic(knobs.steal_turn_bot, 0.4, 0.6))
    assert close(parts["prior"], steal.turn_prior(1, 0.4, 0.6)) and close(parts["q"], steal.q(1, 0.4, 0.6))


def chose_by(raw):
    """The worth the bot chose by: its known-answer plan's, its turn choice's, or its letter's."""
    if raw.get("planner_values"):
        return raw["planner_values"][raw["planner"]]
    if raw.get("values"):
        return raw["values"][raw["chose"]]
    return raw["letter_pick"]["ranked"][0][3]


def check_chosen(rows):
    """Every move it valued shows its expected dollars and its chance to win, the one it decides by being exactly
    the worth it chose by. Returns the rounds where it played for money and for wins."""
    modes = {"money": set(), "wins": set()}
    for r in rows:
        raw = r["raw"]
        chosen = (raw.get("work") or {}).get("chosen")
        if chosen is None:
            continue
        win_mode = raw["work"]["win"]
        assert 0 <= chosen["win"] <= 1 and chosen["dollars"] >= 0
        assert close(chosen["win"] if win_mode else chosen["dollars"], chose_by(raw))
        modes["wins" if win_mode else "money"].add(r["state"]["round"]["number"])
    return modes


def test_every_valued_move_shows_its_dollars_and_its_chance_to_win(rows):
    assert check_chosen(rows) == {"money": {1, 2}, "wins": {3, 4}}


@pytest.mark.parametrize("variant, modes", [("all_money", {"money": {1, 2, 3, 4}, "wins": set()}),
                                            ("all_wins", {"money": set(), "wins": {1, 2, 3, 4}})])
def test_a_money_only_or_wins_only_bot_still_shows_both(rules, wheel_spec, tmp_path, variant, modes):
    knobs = replace(versions.strategy_knobs(6, variant), samples=120)
    assert check_chosen(game(rules, wheel_spec, tmp_path / f"{variant}.jsonl", show=True, knobs=knobs)) == modes

"""Replaying a logged game for the page: rebuild it from its header and re-apply every logged action.

The engine is deterministic, so the seed, rules, wheel, and puzzles in a log's header plus its actions give
back every state. Each replayed result is checked against the logged one, so a log the current engine no
longer reproduces is refused instead of drawn wrong. The page gets the same events as a live game, seen by a
spectator, with each seat's thinking rebuilt from its logged record.
"""

from __future__ import annotations

import json
from pathlib import Path

from rstlne.engine.puzzle import Puzzle
from rstlne.engine.rules import apply, new_game, public_view
from rstlne.engine.state import (
    Action,
    BonusPicks,
    BonusSolve,
    BuyVowel,
    CallConsonant,
    CallLetter,
    Choose,
    Forfeit,
    GameState,
    Rules,
    Solve,
    Spin,
    UseWild,
)
from rstlne.engine.wheel import Overlay, WheelSpec
from rstlne.players.bot import versions
from rstlne.players.bot.player import BotPlayer, explain
from rstlne.players.decision import decision_lines
from rstlne.players.hybrid import ask_line
from rstlne.web.reads import LETTER_CALLS, Judge
from rstlne.web.session import Narrator, mind_of, opponent_events, read_event


def label_of(seat: dict) -> str:
    """A seat's name on the page, from its logged description, as its player's label() gives it in play."""
    kind = seat.get("kind")
    words = versions.strategy_words(seat.get("strategy"))
    bot = f"bot v{seat.get('version', '?')}" + (f" ({words})" if words else "")
    if kind == "bot":
        return bot
    if kind == "hybrid":
        return f"{bot} + {seat.get('model')}" + (" (full trust)" if seat.get("trust_fit") else "")
    if kind == "decision":
        return f"{seat.get('model')} + {seat.get('solver')}"
    if kind == "llm":
        return str(seat.get("model"))
    if kind == "human":
        return str(seat.get("name") or "human")
    return str(kind or "seat")


def thoughts_of(seat: dict, raw: dict | None) -> list[str]:
    """A seat's thinking for one move, from the record its player logged."""
    if not isinstance(raw, dict) or not raw:
        return []
    kind = seat.get("kind")
    if kind in ("bot", "hybrid"):
        lines = explain(raw)
        if kind == "hybrid" and raw.get("ask"):
            lines.append(ask_line(str(seat.get("model")), raw["ask"]))
        return lines
    if kind == "decision":
        return decision_lines(raw)
    if kind == "llm":
        return [f"{key}: {raw[key].strip()}" for key in ("reasoning", "content") if isinstance(raw.get(key), str) and raw[key].strip()]
    return []


def action_of(logged: dict) -> Action:
    kind = logged["kind"]
    match kind:
        case "spin":
            return Spin()
        case "call_consonant":
            return CallConsonant(logged["letter"])
        case "call_letter":
            return CallLetter(logged["letter"])
        case "buy_vowel":
            return BuyVowel(logged["letter"])
        case "solve":
            return Solve(logged["answer"])
        case "use_wild":
            return UseWild(bool(logged["use"]))
        case "bonus_picks":
            return BonusPicks(tuple(logged["consonants"]), logged["vowel"])
        case "bonus_solve":
            return BonusSolve(logged["answer"])
        case "forfeit":
            return Forfeit()
    return Choose(logged.get("option", kind))  # keep, flip, pass, play


def game_of(header: dict) -> GameState:
    """The opening state of a logged game."""
    r = header["rules"]
    rules = Rules(**{**r, "bonus_letters": tuple(r["bonus_letters"])})
    w = header["wheel"]
    spec = WheelSpec(
        base=tuple(w["base"]), free_play=w["free_play"], million_center=w["million_center"],
        mystery_face=w["mystery_face"], mystery_prize=w["mystery_prize"], express=w["express"],
        overlays=tuple(Overlay(**{**o, "mystery": tuple(o.get("mystery") or ())}) for o in w["overlays"]),
        envelopes=tuple(w["envelopes"]), million_swap=tuple(w["million_swap"]),
    )
    puzzles = [Puzzle(**p) for p in header["puzzles"]]
    bonus = Puzzle(**header["bonus_puzzle"]) if header.get("bonus_puzzle") else None
    return new_game(header["seed"], rules, spec, puzzles, bonus)


def read_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def steps(path: Path, rows: list[dict]):
    """Each logged action applied again, checked against the log: its line number, its row, and the states before
    and after it."""
    header = rows[0]
    if header.get("type") not in ("game", "header"):
        raise ValueError(f"{Path(path).name} doesn't start with a game header")
    state = game_of(header)
    for n, row in enumerate(rows[1:], 2):
        if row.get("type") != "action":
            continue
        before = state
        try:
            state = apply(state, action_of(row["action"]))
        except Exception as err:
            raise ValueError(f"{Path(path).name} doesn't replay: line {n} was refused ({err})") from None
        logged, got = row["result"], state.last
        landed = (logged.get("wedge") or {}).get("number"), (got.wedge.number if got.wedge else None)
        if logged["outcome"] != got.outcome or (row["action"]["kind"] == "spin" and landed[0] != landed[1]):
            raise ValueError(f"{Path(path).name} doesn't replay: line {n} logged {logged['outcome']}"
                             f"{' on wedge ' + str(landed[0]) if landed[0] else ''}, the engine gives {got.outcome}"
                             f"{' on wedge ' + str(landed[1]) if landed[1] else ''}")
        yield n, row, before, state


def is_call(row: dict, before: GameState) -> bool:
    """A letter called or bought in a main round: the moves the reader's read judges (reads.py)."""
    return row["action"]["kind"] in LETTER_CALLS and before.round is not None


def replay(path: Path) -> dict:
    """A logged game as the page's events, with what the replay controls need to know about it."""
    rows = read_log(path)
    header = rows[0]
    if header.get("type") not in ("game", "header"):
        raise ValueError(f"{Path(path).name} doesn't start with a game header")
    seats = header["seats"]
    names = (header.get("tournament") or {}).get("names")
    entrants = (header.get("tournament") or {}).get("entrants")
    labels = [names[entrants[i]] if names and entrants else label_of(s) for i, s in enumerate(seats)]
    narrator = Narrator(labels, [s.get("kind") for s in seats], viewer=None, thoughts=True,
                        names=[s.get("name") if s.get("kind") == "human" else None for s in seats],
                        sources=header.get("puzzle_sources"))  # the game is over: thinking gives nothing away
    state = game_of(header)
    events = narrator.start(state)
    rounds = [{"round": p["round"] if p.get("round") else i + 1, "category": p["category"], "answer": p["answer"]}
              for i, p in enumerate(header["puzzles"])]
    if header.get("bonus_puzzle"):
        rounds.append({"round": None, "category": header["bonus_puzzle"]["category"], "answer": header["bonus_puzzle"]["answer"]})
    summary = next((r for r in rows if r.get("type") == "summary"), None)
    # the reader's read of a letter call, and each bot's read of the mover, follow their action's line (web games from 9
    # and 10 December 2026 on); a read without its basis read a beat's view of the board, not the call's or the bot's
    # own, and is read again
    logged_reads, logged_opponents, at = {}, {}, None
    for n, r in enumerate(rows[1:], 2):
        kind = r.get("type")
        if kind == "action":
            at = n
        elif kind == "read" and "basis" in r and at is not None:
            logged_reads[at] = {k: v for k, v in r.items() if k not in ("type", "seat", "move")}
        elif kind == "opponent" and at is not None:
            logged_opponents.setdefault(at, []).append({k: v for k, v in r.items() if k not in ("type", "move", "action")})
    calls = 0
    for n, row, before, state in steps(path, rows):
        raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
        skipped = state.last.outcome == "forfeit" and bool(raw.get("skipped"))
        seat = seats[row["seat"]]
        calls += is_call(row, before)
        events += narrator.move(before, state, [] if skipped else thoughts_of(seat, raw), skipped=skipped,
                                mind=None if skipped else mind_of(seat, raw), read=logged_reads.get(n),
                                opponents=logged_opponents.get(n, ()))
    if summary is not None:
        usage = [{"model": labels[i], **u} for i, u in enumerate(summary.get("usage_by_seat") or []) if (u or {}).get("calls")]
        usage = [{"model": u["model"], "calls": u.get("calls", 0), "tokens": u.get("total_tokens", 0),
                  "cached": u.get("cached_tokens", 0), "cost": u.get("cost", 0.0)} for u in usage]
        events.append(narrator.over(state, usage, str(path)))
    return {"meta": {"name": Path(path).name, "seed": header["seed"], "started": header.get("started"),
                     "seats": labels, "kinds": [s.get("kind") for s in seats], "moves": narrator.moves,
                     "finished": summary is not None, "rounds": rounds,
                     "letter_calls": calls, "reads": len(logged_reads),  # fewer reads than calls: GET .../reads
                     "opponents_logged": bool(header.get("opponent_lines"))},  # or none logged: GET .../reads
            "events": events}


def rebuilt(path: Path, judge: Judge) -> dict:
    """What a live game with no human seated logs for the bot's read, for a log that doesn't keep it (from before
    9 and 10 December 2026, or a game a human played): the reader's read of every letter call, and each bot's read of
    its opponents. A bot or hybrid seat that reads with the judge's reader gets back the reads it played by: a stand-in
    bot reads the boards as it did, on its own turns and others', and reads its opponents as it did."""
    rows = read_log(path)
    seats = rows[0].get("seats") or []
    reads, opponents, moves, own, seen = [], [], 0, None, {}
    for _, row, before, state in steps(path, rows):
        moves += 1
        if own is None:  # at the first move, which has the game's rules and wheel
            own = {i: BotPlayer(i, before.rules, before.wheel, judge.reader, version=judge.version)
                   for i, seat in enumerate(seats) if judge.reads_itself(seat)}
            seen = {i: 0 for i in own}  # each stand-in reads its opponents as the seat did
        seat = row["seat"]
        view = public_view(before, seat)
        belief = own[seat].read_of(view) if seat in own else None  # as its decision read the board
        if is_call(row, before):
            read = judge.call(view, state.last, belief)
            reads.append(read_event(before, seat, moves, read))
        if before.round:
            judge.note(state.last, before.round.number)
        for i, bot in own.items():
            bot.observe(public_view(state, i), state.last)
        opponents += [{"type": "opponent", "move": moves, "round": before.round.number if before.round else None,
                       "action": state.last.action.kind, **o} for o in opponent_events(own, seen)]
    return {"reads": reads, "opponents": opponents}


def list_logs(folder: Path, limit: int = 300) -> list[dict]:
    """The game logs in a folder, newest first: who played, the seed, and how it ended, read from each log's
    first and last lines only."""
    out = []
    for path in sorted(Path(folder).glob("*.jsonl"), key=lambda p: p.name, reverse=True)[:limit]:
        try:
            with path.open() as fh:
                first = fh.readline()
                last = first
                for line in fh:
                    if line.strip():
                        last = line
            header, end = json.loads(first), json.loads(last)
        except (OSError, json.JSONDecodeError):
            continue
        if header.get("type") not in ("game", "header") or "seats" not in header:
            continue
        names = (header.get("tournament") or {}).get("names")
        entrants = (header.get("tournament") or {}).get("entrants")
        seats = [names[entrants[i]] if names and entrants else label_of(s) for i, s in enumerate(header["seats"])]
        finished = end.get("type") == "summary"
        out.append({"name": path.name, "started": header.get("started"), "seed": header.get("seed"), "seats": seats,
                    "kinds": [s.get("kind") for s in header["seats"]], "finished": finished,
                    "totals": end.get("totals") if finished else None})
    return out

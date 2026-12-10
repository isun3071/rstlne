"""A game played in the browser: the runner on its own thread, streaming events to the page.

The page only ever gets public views. An answer reaches it once its round is solved or over, and the
seats' thinking only when no human is seated, as on the --live screen. The Narrator turns each move into
the page's events, so a live game and a replayed log (replay.py) draw the same way.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from rstlne.engine.bonus import before_bonus
from rstlne.engine.puzzle import LETTERS, board
from rstlne.engine.rules import legal_actions, public_view
from rstlne.engine.state import Action, BonusSolve, Forfeit, GameState, IllegalAction, Phase, PublicView
from rstlne.engine.wheel import Wedge
from rstlne.live import board_rows, missed_money
from rstlne.narrate import describe, money, wedge_text
from rstlne.llm.openrouter import Usage
from rstlne.players.base import CallRecord, InvalidResponse, Player
from rstlne.players.bot import calibration, versions
from rstlne.players.bot.player import BotPlayer, share_revealed
from rstlne.players.decision import DecisionPlayer
from rstlne.players.hybrid import ask_line
from rstlne.players.human_cli import parse_command, prompt
from rstlne.players.llm import LLMPlayer
from rstlne.runner import GameLog, play_game
from rstlne.web.reads import Judge

_STOP = object()


class GameStopped(Exception):
    """The page closed the game."""


def wedge_json(wedge: Wedge | None) -> dict | None:
    if wedge is None:
        return None
    return {"number": wedge.number, "kind": str(wedge.kind), "value": wedge.value, "wild": wedge.wild,
            "text": wedge_text(wedge)}


def table_json(view: PublicView, seats: Sequence[str]) -> dict:
    """The public view as the page draws it."""
    return {
        "phase": str(view.phase), "round": view.round_number, "category": view.category,
        "rows": board_rows(view.board), "used": list(view.used_letters),
        "banks": list(view.banks), "totals": list(view.totals),
        "wild": list(view.wild_cards), "million": list(view.million_cards),
        "turn": view.turn, "wedge": wedge_json(view.wedge), "express": view.express,
        "legal": list(view.legal_actions), "bonus_consonants": view.bonus_consonants,
        "wheel": [wedge_json(w) for w in view.wheel], "mystery_flipped": view.mystery_flipped,
        "seats": list(seats),
    }


def mind_of(seat: dict, raw: dict | None) -> dict | None:
    """What a bot or hybrid made of the board when it moved, from the record its player logged, for the page's
    bot's read: its confidence as it acts on it (calibrated, from its version) and the raw one, its top answers,
    what each move it weighed was worth, the letters it weighed, the steal odds, and for a hybrid, what its model
    said. Other seats, and a turn skipped after a model's calls failed, have none."""
    if seat.get("kind") not in ("bot", "hybrid") or not isinstance(raw, dict) or "confidence" not in raw:
        return None
    knobs = versions.VERSIONS.get(raw.get("version", seat.get("version")))
    acts_on = calibration.curve(knobs.calibration) if knobs else (lambda c: c)
    ask = raw.get("ask")
    return {
        "confidence": acts_on(raw["confidence"]), "raw": raw["confidence"],
        "sure_at": knobs.known_answer if knobs else None,
        "best": raw.get("best"), "answers": raw.get("answers") or [], "oov": raw.get("oov", 0.0),
        "distinct": raw.get("distinct") or 0, "p_steal": raw.get("p_steal"), "win": bool(raw.get("win_mode")),
        "values": raw.get("values") or {}, "chose": raw.get("chose"),
        "planner": raw.get("planner"), "planner_values": raw.get("planner_values") or {},
        "letters": raw.get("letter_pick"),
        "ask": ask_line(str(seat.get("model")), ask) if seat.get("kind") == "hybrid" and ask else None,
        "asked": asked_of(ask) if seat.get("kind") == "hybrid" and ask else None,
        "work": raw.get("work"),  # how it got each number (work.py); logs from before 2026-12-09 have none
    }


def asked_of(ask: dict) -> dict:
    """A hybrid's ask for its card: what its model said, how far the bot trusted it and the terms that trust read
    (logs from before 10 December 2026 have none), and its read before and after."""
    reply = ask.get("reply") or {}
    return {"status": ask.get("status"), "answer": reply.get("answer", ask.get("answer")), "trust": ask.get("trust"),
            "from": ask.get("reader_confidence"), "to": ask.get("merged_confidence"), "terms": ask.get("terms"),
            "reused": bool(ask.get("reused"))}


def opponent_events(players: Sequence, seen: dict[int, int]) -> list[dict]:
    """What each bot or hybrid seat made of the move just played, if the mover could have solved: how likely the choice
    is from an LLM and from a bot, on the curves it reads them by, and how LLM-like the mover reads before and after.
    `seen` holds how many of each seat's choices went out already."""
    out = []
    for i, start in seen.items():
        steal = players[i].steal
        for e in steal.seen[start:]:
            out.append({"observer": i, **e, "llm_curve": list(steal.knobs.steal_prior), "bot_curve": list(steal.knobs.steal_bot)})
        seen[i] = len(steal.seen)
    return out


def observers(players: Sequence) -> dict[int, int]:
    """The seats that read their opponents: bots and hybrids (by what they say they are), each with none sent yet."""
    return {i: 0 for i, p in enumerate(players) if isinstance(p, BotPlayer) and p.describe().get("kind") in ("bot", "hybrid")}


def read_event(before: GameState, seat: int, move: int, read: dict) -> dict:
    """The page's event for the reader's read of a move, a letter call on the board in `before` (reads.py)."""
    return {"type": "read", "seat": seat, "move": move, "round": before.round.number,
            "shown": share_revealed(public_view(before, seat).board), **read}


class Narrator:
    """Turns a game's states into the page's events, for a viewer's seat or, with none, for a spectator."""

    def __init__(self, labels: Sequence[str], kinds: Sequence[str], viewer: int | None, thoughts: bool | None = None,
                 names: Sequence[str | None] | None = None, sources: dict | None = None):
        self.labels = list(labels)
        self.names = list(names) if names else [None] * len(self.labels)  # human seats' nicknames
        self.sources = sources or {}  # where each puzzle came from, shown once its round is over: {"rounds": [...], "bonus": ...}
        self.kinds = list(kinds)
        self.viewer = viewer
        # Thinking would give a bot's or model's best guess away, so it shows only when no human plays
        self.thoughts = ("human" not in self.kinds) if thoughts is None else thoughts
        self.moves = 0

    def start(self, state: GameState) -> list[dict]:
        seats = [{"label": label, "kind": kind, "you": i == self.viewer, "name": name}
                 for i, (label, kind, name) in enumerate(zip(self.labels, self.kinds, self.names))]
        return [{"type": "start", "seed": state.seed, "seats": seats}, *self.banner(state), *self.table(state)]

    def view(self, state: GameState) -> PublicView:
        return public_view(state, self.viewer if self.viewer is not None else state.seat)

    def table(self, state: GameState) -> list[dict]:
        if state.phase is Phase.GAME_OVER:
            return []
        return [{"type": "table", **table_json(self.view(state), self.labels)}]

    def banner(self, state: GameState) -> list[dict]:
        if state.round:
            return [{"type": "round", "round": state.round.number, "starts": state.seat,
                     "category": state.round.puzzle.category}]
        if state.bonus:
            return [{"type": "round", "round": None, "starts": state.seat, "category": state.bonus.puzzle.category}]
        return []

    def move(self, before: GameState, state: GameState, thoughts: Sequence[str] = (), hold: float = 0,
             skipped: bool = False, mind: dict | None = None, read: dict | None = None,
             opponents: Sequence[dict] = ()) -> list[dict]:
        """The events for one applied action: the move, any thinking, a bot's read (mind_of), the reader's read of a
        letter call (reads.py), each bot's read of the mover (opponent_events), a solved board, the next round, the
        table."""
        result = state.last
        self.moves += 1
        text = describe(result, self.viewer, self.names)
        if skipped:  # a turn skipped from the page after the model's calls failed, not three invalid replies
            who = text.split(" used up")[0]
            text = f"{who}'s turn was skipped: its model didn't answer."
        move = {"type": "move", "index": self.moves, "seat": result.seat, "text": text,
                "outcome": result.outcome, "kind": result.action.kind, "events": list(result.events),
                "wedge": wedge_json(result.wedge) if result.action.kind == "spin" else None}
        if result.outcome == "solved" and before.round:
            move["note"] = missed_money(before).strip()
        events = [move]
        if self.thoughts and thoughts:
            events.append({"type": "thoughts", "seat": result.seat, "lines": [t for t in thoughts if t.strip()]})
        if self.thoughts and mind:  # the board it read is the one it moved on
            events.append({"type": "mind", "seat": result.seat, "move": self.moves,
                           "round": before.round.number if before.round else None,
                           "shown": share_revealed(public_view(before, result.seat).board), **mind})
        if self.thoughts and read:
            events.append(self.read(before, result.seat, read))
        if self.thoughts:
            events += [{"type": "opponent", "move": self.moves, "round": before.round.number if before.round else None,
                        "action": result.action.kind, **o} for o in opponents]
        puzzle = before.round.puzzle if before.round else None
        source = self._source(before)
        if result.outcome == "solved" and puzzle:
            events.append({"type": "solved", "category": puzzle.category, "bonus": False, "solved": True,
                           "rows": board_rows(board(puzzle.answer, LETTERS)), "seconds": hold, "source": source})
        elif result.outcome in ("bonus_solved", "bonus_missed") and before.bonus:
            bp = before.bonus.puzzle  # the bonus answer goes up on the board, right or wrong, as on the show
            events.append({"type": "solved", "category": bp.category, "bonus": True,
                           "solved": result.outcome == "bonus_solved", "answer": bp.answer,
                           "rows": board_rows(board(bp.answer, LETTERS)), "seconds": 0, "source": source})
        elif "turn_cap" in result.events and puzzle:
            events.append({"type": "round_over", "text": f"Nobody solved it. The answer was {puzzle.answer}.", "source": source})
        if "round_over" in result.events and state.phase is not Phase.GAME_OVER:
            events += self.banner(state)
        return events + self.table(state)

    def read(self, before: GameState, seat: int, read: dict) -> dict:
        return read_event(before, seat, self.moves, read)

    def _source(self, state: GameState) -> dict | None:
        if state.round:
            rounds = self.sources.get("rounds") or []
            return rounds[state.round.number - 1] if state.round.number <= len(rounds) else None
        return self.sources.get("bonus") if state.bonus else None

    def over(self, state: GameState, usage: Sequence[dict], log: str) -> dict:
        b = state.bonus
        return {
            "type": "over",
            "bonus": None if b is None else {"seat": b.seat, "answer": b.puzzle.answer, "category": b.puzzle.category,
                                             "rows": board_rows(board(b.puzzle.answer, LETTERS)),
                                             "envelope": b.envelope, "envelope_text": money(b.envelope),
                                             "solved": bool(b.solved), "used": sorted(b.used)},
            "before_bonus": before_bonus(state) if b else [s.total for s in state.seats],
            "totals": [s.total for s in state.seats],
            "usage": list(usage),
            "log": log,
        }


class WebHuman(Player):
    """A seat played from the page. It reads the terminal's commands, so typos and illegal moves reprompt."""

    max_attempts = None

    def __init__(self, seat: int, emit: Callable[[dict], None], seconds: float, name: str | None = None):
        self.seat = seat
        self.name = name  # a nickname typed on the setup screen; models never see it
        self.emit = emit
        self.seconds = seconds  # the bonus solve's clock
        self.inbox: queue.Queue = queue.Queue()

    def describe(self) -> dict:
        return {"kind": "human", **({"name": self.name} if self.name else {})}

    def label(self) -> str:
        return self.name or "human"

    def submit(self, command: str) -> None:
        self.inbox.put(command)

    def stop(self) -> None:
        self.inbox.put(_STOP)

    def _take(self, timeout: float | None = None):
        item = self.inbox.get(timeout=timeout)
        if item is _STOP:
            raise GameStopped
        return item

    def _prompt(self, view: PublicView, error: str | None) -> None:
        self.emit({"type": "prompt", "seat": self.seat, "phase": str(view.phase), "legal": list(view.legal_actions),
                   "hint": prompt(view).removesuffix(": "), "error": error, "bonus_consonants": view.bonus_consonants})

    def decide(self, view: PublicView, error: str | None = None) -> Action:
        if view.phase is Phase.BONUS_SOLVE:
            return self._timed_solve(error)
        self._prompt(view, error)
        while True:
            try:
                return parse_command(str(self._take()), view)
            except ValueError as err:
                self._prompt(view, str(err))

    def _timed_solve(self, error: str | None) -> Action:
        """One answer within the clock. A late or empty answer counts as wrong, as in the terminal."""
        while not self.inbox.empty():  # anything typed before the clock started doesn't count
            self._take()
        self.emit({"type": "prompt", "seat": self.seat, "phase": str(Phase.BONUS_SOLVE), "legal": ["bonus_solve"],
                   "hint": "Type your answer", "error": error, "seconds": self.seconds})
        start = time.monotonic()
        try:
            text = self._take(timeout=self.seconds)
        except queue.Empty:
            return Forfeit()
        if time.monotonic() - start > self.seconds or not str(text).strip():
            return Forfeit()
        return BonusSolve(str(text).strip())


def usage_of(players: Sequence[Player]) -> list[dict]:
    """Each model's calls, tokens, and cost this game."""
    pairs = []
    for p in players:
        if isinstance(p, DecisionPlayer):
            pairs += [(p.model, p.usage), (f"{p.solver.model} (solver)", p.solver.usage)]
        elif isinstance(p, LLMPlayer):
            pairs.append((p.model, p.usage))
    return [{"model": m, "calls": u.calls, "tokens": u.total_tokens, "cached": u.cached_tokens, "cost": u.cost}
            for m, u in pairs]


def might_call(state: GameState) -> bool:
    """Whether the next move might call a letter: after a spin, on Free Play or the Wild Card's consonant, or when a
    vowel is for sale."""
    legal = legal_actions(state)
    return any(kind in legal for kind in ("call_consonant", "buy_vowel", "call_letter"))


class WebGame:
    """One game on its own thread. Events go to every subscriber, and a late subscriber gets the history first."""

    def __init__(self, state: GameState, players: Sequence[Player], log_path: Path, *, pause: float,
                 solve_pause: float, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, sources: dict | None = None, verbose: bool = False,
                 judge: Judge | None = None):
        self.state = state
        self.verbose = verbose  # the bot's working in its thoughts, as --verbose in the CLI
        self.players = players
        self.log_path = Path(log_path)
        self.pause = pause
        self.solve_pause = solve_pause
        self.sleep = sleep
        self.humans = [i for i, p in enumerate(players) if isinstance(p, WebHuman)]
        self.judge = None if self.humans else judge  # the reader's read of each letter call: it would give the board away
        self.reads_itself = {i for i, p in enumerate(players) if self.judge and self.judge.reads_itself(p.describe())}
        self.observers = {} if self.humans else observers(players)  # how LLM-like each bot reads the others: not with a human
        self._log: GameLog | None = None
        self.viewer = self.humans[0] if len(self.humans) == 1 else None  # "You" only when one human plays
        names = [p.name if isinstance(p, WebHuman) else None for p in players]
        labels = ["You" if i == self.viewer and not names[i] else p.label() for i, p in enumerate(players)]
        self.sources = sources
        self.narrator = Narrator(labels, [p.describe().get("kind") for p in players], self.viewer, names=names,
                                 sources=sources)
        self.history: list[dict] = []
        self.subscribers: list[queue.Queue] = []
        self.clock = clock
        self.watchers = 0  # pages connected right now
        self.idle_since: float | None = clock()  # when the last page left, or the game was made; None while watched
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.controls: queue.Queue = queue.Queue()  # Try again or Skip, from the page, while a seat is stalled
        self.stalled: int | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        for seat, p in enumerate(players):
            if isinstance(p, BotPlayer):
                p.show_work = True  # the bot's read shows its work, live and in this game's replays
            if isinstance(p, WebHuman):
                p.emit = self.emit
            else:
                p.decide = self._guarded(seat, p, p.decide)  # this game's copy only: tournaments still fail a game

    # A model's calls failing after the client's retries

    def _guarded(self, seat: int, player: Player, decide: Callable) -> Callable:
        """The seat's decide, but a failure after its retries pauses the game instead of ending it. The page offers
        Try again (ask for the same move; nothing was applied) and Skip (the seat forfeits the turn, and the log says why)."""
        def guarded(view: PublicView, error: str | None = None) -> Action:
            while True:
                try:
                    return decide(view, error)
                except (GameStopped, InvalidResponse, IllegalAction):
                    raise  # a stop, or an invalid reply the runner counts toward its three tries
                except Exception as err:
                    text = f"{type(err).__name__}: {err}"
                    while not self.controls.empty():  # a click from before this failure doesn't count
                        self.controls.get_nowait()
                    self.stalled = seat
                    self.emit({"type": "stalled", "seat": seat, "text": text})
                    choice = self.controls.get()
                    self.stalled = None
                    if choice is _STOP:
                        raise GameStopped from None
                    if choice == "skip":
                        player.last_call = CallRecord(raw={"api_failure": text, "skipped": True}, usage=Usage())
                        return Forfeit()
                    self.emit({"type": "retrying", "seat": seat})
        return guarded

    def control(self, what: str) -> None:
        """Try again or Skip from the page; it counts only while a seat is stalled."""
        if what in ("retry", "skip") and self.stalled is not None:
            self.controls.put(what)

    # Events

    def emit(self, event: dict) -> None:
        with self.lock:
            self.history.append(event)
            for sub in self.subscribers:
                sub.put(event)

    def subscribe(self) -> queue.Queue:
        """A queue of every event so far, then each new one."""
        sub: queue.Queue = queue.Queue()
        with self.lock:
            for event in self.history:
                sub.put(event)
            self.subscribers.append(sub)
            self.watchers += 1
            self.idle_since = None
        return sub

    def unsubscribe(self, sub: queue.Queue) -> None:
        with self.lock:
            if sub in self.subscribers:
                self.subscribers.remove(sub)
                self.watchers -= 1
                if self.watchers == 0:
                    self.idle_since = self.clock()

    @staticmethod
    def next_event(sub: queue.Queue, timeout: float) -> dict | None:
        try:
            return sub.get(timeout=timeout)
        except queue.Empty:
            return None

    # The human's commands, and closing the game

    def submit(self, command: str, seat: int | None = None) -> None:
        """A command from the page, for the human seat it names (with one human, it may name none). It counts only
        while that seat is the one to move, so a stray click can't wait in a seat's inbox for its next turn."""
        seat = self.viewer if seat is None else seat
        if seat in self.humans and seat == self.state.seat:
            self.players[seat].submit(command)

    def stop(self) -> None:
        self.stopped.set()
        self.controls.put(_STOP)
        for p in self.players:
            if isinstance(p, WebHuman):
                p.stop()

    # The game

    def start(self) -> None:
        self.thread.start()

    def _run(self) -> None:
        state = self.state
        for event in self.narrator.start(state):
            self.emit(event)
        self._beat(state)
        try:
            header = ({"puzzle_sources": self.sources} if self.sources else {}) | ({"opponent_lines": True} if self.observers else {})
            with GameLog(self.log_path, state, self.players, header or None) as log:
                self._log = log
                final = play_game(state, self.players, log, on_result=self._result)
        except GameStopped:
            return
        except Exception as err:  # a failed API call or a bug: tell the page instead of hanging it
            self.emit({"type": "failed", "text": f"{type(err).__name__}: {err}"})
            return
        self.emit(self.narrator.over(final, usage_of(self.players), str(self.log_path)))

    def _result(self, state: GameState) -> None:
        if self.stopped.is_set():
            raise GameStopped
        before, self.state = self.state, state
        player = self.players[state.last.seat]
        hold = self.solve_pause if self.pause else 0
        raw = player.last_call.raw if player.last_call and isinstance(player.last_call.raw, dict) else {}
        skipped = state.last.outcome == "forfeit" and bool(raw.get("skipped"))
        thoughts = [] if skipped else player.thoughts(verbose=self.verbose)
        mind = None if skipped else mind_of(player.describe(), raw)
        read = None
        if self.judge and before.round:
            view = public_view(before, state.last.seat)
            own = player.read_of(view) if state.last.seat in self.reads_itself else None  # the read it played by
            read = self.judge.call(view, state.last, own)
            self.judge.note(state.last, before.round.number)
        opponents = opponent_events(self.players, self.observers)
        events = self.narrator.move(before, state, thoughts, hold, skipped=skipped, mind=mind, read=read, opponents=opponents)
        if read and self._log:  # after its action's line, so a replay gives it back
            self._log.record("read", seat=state.last.seat, move=self.narrator.moves, **read)
        for o in opponents if self._log else ():
            self._log.record("opponent", move=self.narrator.moves, action=state.last.action.kind, **o)
        for event in events:
            self.emit(event)
            if event["type"] == "solved" and hold:
                self.sleep(hold)
        self._beat(state)

    def _beat(self, state: GameState) -> None:
        """Before a bot or model moves: tell the page who is thinking, and wait a beat so play can be followed."""
        if state.phase is Phase.GAME_OVER or isinstance(self.players[state.seat], WebHuman):
            return
        self.emit({"type": "thinking", "seat": state.seat})
        wait = self.pause
        if self.judge and state.round and state.seat not in self.reads_itself and might_call(state):
            # read the board during the beat, so the call's read is ready; a bot's or hybrid's own read is its own
            start = self.clock()
            self.judge.read(public_view(state, state.seat))
            wait = max(0.0, wait - (self.clock() - start))
        if wait:
            self.sleep(wait)

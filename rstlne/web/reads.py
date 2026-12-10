"""The reader's read of every letter call, for the page's bot's read.

Before a seat calls a consonant or buys a vowel, the bot's reader reads the board as it stands, as the letter study
judges each call (rstlne/analysis/letters.py): the called letter's chance to hit against every open letter of its kind,
the best of them, and the letter English frequency order would call. It judges every seat's calls, models' and humans'
as well as bots'. It never moves a seat, and a live game with a human seated computes none: it would give the board away.
"""

from __future__ import annotations

from collections.abc import Callable

from rstlne.analysis.letters import CONSONANT_ORDER, TOP, VOWEL_ORDER
from rstlne.engine.puzzle import normalize
from rstlne.engine.state import PublicView, Result
from rstlne.players.bot import calibration, versions
from rstlne.players.bot.belief import Belief
from rstlne.players.bot.reader import Reader
from rstlne.players.bot.work import letter_odds

LETTER_CALLS = frozenset({"call_consonant", "buy_vowel", "call_letter"})


def judged(belief: Belief, view: PublicView, letter: str, found: int,
           acts_on: Callable[[float], float] = lambda c: c) -> dict:
    """One call on the board in `view`, the board before it: the letter's odds and rank among the open letters of its
    kind (likeliest first, ties in frequency order), the best of them, the frequency order's pick, what it found, and
    the reader's answers. A letter called before is a repeat, with no rank."""
    vowel = letter in VOWEL_ORDER
    order = VOWEL_ORDER if vowel else CONSONANT_ORDER
    used = set(view.used_letters)
    odds = [[c, belief.stats(c).p_hit, belief.stats(c).count] for c in order if c not in used]
    odds.sort(key=lambda o: -o[1])  # stable: ties keep frequency order
    stats = belief.stats(letter)
    rule = next(o for o in odds if o[0] == next(c for c in order if c not in used))
    repeat = letter in used  # called before this round: a model's or a human's slip, never open, never ranked
    return {
        "letter": letter, "vowel": vowel, "p": stats.p_hit, "count": stats.count, "found": found, "repeat": repeat,
        "rank": None if repeat else 1 + sum(o[1] > stats.p_hit for o in odds), "open": len(odds),
        "top": not repeat and stats.p_hit >= odds[0][1] - TOP,
        "best": odds[0], "rule": rule, "odds": odds, "breakdown": letter_odds(belief, view.board, letter),
        "confidence": acts_on(belief.confidence), "raw": belief.confidence, "best_answer": belief.best,
        "answers": [list(a) for a in belief.answers[:5]], "distinct": belief.distinct, "oov": belief.oov,
    }


class Judge:
    """One game's judge: the reader, the answers wrong solves ruled out in each round, and the boards read so far."""

    def __init__(self, reader: Reader, version: int):
        self.reader = reader
        self.version = version
        knobs = versions.VERSIONS.get(version)
        self.acts_on = calibration.curve(knobs.calibration) if knobs else (lambda c: c)
        self.refuted: dict[int | None, frozenset[str]] = {}
        self._beliefs: dict[tuple, Belief] = {}

    def read(self, view: PublicView) -> Belief:
        """The reader's read of this very view. Its samples are seeded by the whole view (bot/seed.py), so a board read
        in another phase or on another wedge, as the beat before a spin reads it, is another read: keyed by less, the
        call's read would be the spin's, not the one a replay or the calling bot gets."""
        refuted = self.refuted.get(view.round_number, frozenset())
        key = (view.round_number, repr(view), refuted)
        if key not in self._beliefs:
            self._beliefs = {k: b for k, b in self._beliefs.items() if k[0] == view.round_number}  # this round's only
            self._beliefs[key] = self.reader.read(view, refuted)
        return self._beliefs[key]

    def note(self, result: Result, round_number: int | None) -> None:
        """A wrong solve rules its answer out for the rest of the round, as the bot rules it out."""
        if result.outcome == "wrong_solve" and getattr(result.action, "answer", None):
            try:
                answer = normalize(result.action.answer)
            except ValueError:
                return
            self.refuted[round_number] = self.refuted.get(round_number, frozenset()) | {answer}

    def reads_itself(self, seat: dict) -> bool:
        """A bot or hybrid seat (by its description, as the log keeps it) that reads with this reader: its calls are
        judged on the read it played by, so its card's reader agrees with its own letter odds."""
        return (seat.get("kind") in ("bot", "hybrid") and seat.get("version") == self.version
                and seat.get("reader") == self.reader.name)

    def call(self, view: PublicView, result: Result, belief: Belief | None = None) -> dict | None:
        """The read of a letter call in a main round, or None for any other move: on `belief`, the calling seat's own
        read when it reads itself, else on the reader's read of the call's view."""
        if result.action.kind not in LETTER_CALLS or view.round_number is None:
            return None
        letter = getattr(result.action, "letter", None)
        if not letter:
            return None
        out = judged(belief or self.read(view), view, letter, result.count, self.acts_on)
        return {**out, "basis": "own" if belief else "view", "reader": self.reader.name, "version": self.version}

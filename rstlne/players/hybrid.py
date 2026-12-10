"""The hybrid seat: the bot plays every move, and a model reads the board for it.

On its own turns, once per new board, the hybrid asks the model whether the board looks solvable and,
if so, for the answer. A fitting answer joins the reader's samples with a share set by the model's
trust curve. The bot decides everything, including when to solve.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, replace

from rstlne.engine.puzzle import compact, fits_shown, normalize
from rstlne.engine.state import Action, Phase, PublicView, Result, Rules
from rstlne.engine.wheel import WheelSpec
from rstlne.llm.openrouter import OpenRouter, Usage, check_temperature
from rstlne.players.base import CallRecord, InvalidResponse
from rstlne.players.bot import versions
from rstlne.players.bot.belief import Belief, LetterStats
from rstlne.players.bot.player import BotPlayer, share_revealed
from rstlne.players.bot.reader import Reader, board_text
from rstlne.players.bot.steal import Steal

SYSTEM = (
    "You read Wheel of Fortune puzzle boards. Each request shows a board with _ for every hidden letter. "
    "Say whether the puzzle looks solvable from the board as it stands and, if it does, give the answer. "
    "An answer is the whole puzzle, every word. It must match the board: the same number of words, the "
    "same word lengths, every revealed letter in place, and the punctuation shown. A hidden square never "
    "holds a used letter, and an answer proven wrong this round is wrong."
)
READ_BOARD = {
    "type": "function",
    "function": {
        "name": "read_board",
        "description": "Say whether the puzzle looks solvable now and, if it does, the answer.",
        "parameters": {
            "type": "object",
            "properties": {
                "solvable": {"type": "boolean", "description": "True if you can tell the answer from the board as it stands."},
                "answer": {"type": "string", "description": "The whole puzzle, every word, with its punctuation. Required when solvable is true."},
            },
            "required": ["solvable"],
        },
    },
}
ATTEMPTS = 3  # the first try and 2 reprompts; after that the ask counts as "not solvable"
VARIANTS = ("trust_fit",)  # hybrid:<slug>+<variant>: a switch in versions.Knobs, off in every version


def hybrid_parts(model: str) -> tuple[str, frozenset[str]]:
    """A hybrid seat's model slug and its variants, from `<slug>+<variant>+...`. A variant is a switch in VARIANTS or a
    bot strategy from versions.STRATEGIES, one per part of play (hybrid_strategy picks them out)."""
    slug, *variants = model.split("+")
    unknown = [v for v in variants if v not in VARIANTS and v not in versions.STRATEGIES]
    if unknown:
        raise ValueError(f"unknown hybrid variant {unknown[0]!r}; known: {', '.join((*VARIANTS, *versions.STRATEGIES))}")
    if strategies := [v for v in variants if v in versions.STRATEGIES]:
        try:
            versions.strategy_names("+".join(strategies))
        except ValueError as err:
            raise ValueError(f"{err}, in {model!r}") from None
    return slug, frozenset(variants)


def hybrid_strategy(variants: frozenset[str]) -> str | None:
    """The bot strategies among a hybrid seat's variants, joined with + in versions.STRATEGIES' order, if any."""
    return "+".join(v for v in versions.STRATEGIES if v in variants) or None


def hybrid_knobs(version: int, variants: frozenset[str]) -> versions.Knobs | None:
    """The version's knobs with the seat's strategies and switches on; None plays the version as frozen."""
    if not variants:
        return None
    strategy = hybrid_strategy(variants)
    base = versions.strategy_knobs(version, strategy) if strategy else versions.knobs(version)
    return replace(base, **{v: True for v in variants if v in VARIANTS})


def certain(answer: str, used: frozenset[str]) -> Belief:
    """A belief holding one answer for sure: each of its unused letters hits, with its exact copies."""
    letters = {c: LetterStats(p_hit=1.0, count=float(answer.count(c)), entropy=0.0)
               for c in set(answer) if c.isalpha() and c not in used}
    return Belief(letters=letters, answers=((answer, 1.0),), oov=0.0, distinct=1)


def steal_table(version: int) -> str:
    """Where a version's hybrid steal curves live: per decision, or from version 6 per turn."""
    return "steal_turn" if versions.knobs(version).steal_turn else "steal"


def curves_for(config: dict, model: str) -> tuple[list | None, list | None]:
    """The model's trust and steal curves in config.toml, measured on the reader of `[bot] version`; the steal
    curve per turn when that version plays steal odds per turn."""
    version = versions.current(config)
    table = f"v{versions.reads_like(version)}"
    hybrid = config.get("hybrid", {})
    return (hybrid.get("trust", {}).get(table, {}).get(model),
            hybrid.get(steal_table(version), {}).get(table, {}).get(model))


def logistic(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    z = math.exp(x)  # the same value, without overflowing for a large negative x
    return z / (1 + z)


class HybridSteal(Steal):
    """The bot's steal odds on the model's own curve, which also knows whether the model can read the board.
    The curve is per decision, or from version 6 per turn, where it stands in for the LLM curve per turn."""

    def __init__(self, me: int, knobs: versions.Knobs, coefficients: tuple[float, float, float, float]):
        super().__init__(me, knobs)
        self.coefficients = coefficients
        self.readable = 0  # 1 when the latest ask this round got a fitting answer

    def _model(self, share: float, confidence: float) -> float:
        a, b, c, d = self.coefficients
        return logistic(a + b * share + c * confidence + d * self.readable)

    def prior(self, share: float, confidence: float) -> float:
        return super().prior(share, confidence) if self.knobs.steal_turn else self._model(share, confidence)

    def llm_curve(self, share: float, confidence: float) -> float:
        return self._model(share, confidence)  # the model's own curve stands in for the LLM curve per turn


def read_reply(message) -> tuple[bool, str | None]:
    """(solvable, answer) from a read_board call, or InvalidResponse."""
    calls = message.tool_calls or []
    if not calls:
        raise InvalidResponse("bad_tool_call", "No tool call. Call read_board.")
    call = calls[0].function
    if call.name != "read_board":
        raise InvalidResponse("bad_tool_call", f"{call.name} isn't on offer. Call read_board.")
    try:
        args = json.loads(call.arguments or "{}")
    except json.JSONDecodeError:
        raise InvalidResponse("bad_tool_call", "The arguments aren't valid JSON.") from None
    if not isinstance(args, dict) or not isinstance(args.get("solvable"), bool):
        raise InvalidResponse("bad_tool_call", "solvable must be true or false.")
    if not args["solvable"]:
        return False, None
    answer = args.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise InvalidResponse("malformed_solve", "solvable is true, so give the answer: the whole puzzle.")
    return True, answer


def ask_text(view: PublicView, refuted: frozenset[str]) -> str:
    used = " ".join(sorted(view.used_letters)) or "none"
    return "\n".join([
        f"Category: {view.category}",
        f"Board: {view.board}",
        f"Pattern: {compact(view.board)}",
        f"Used letters: {used}",
        f"Proven wrong this round: {'; '.join(sorted(refuted)) or 'none'}",
        "Does the board look solvable right now? Call read_board.",
    ])


@dataclass(frozen=True)
class Asked:
    reply: tuple[bool, str | None] | None  # (solvable, answer), or None after ATTEMPTS bad responses
    attempts: int
    seconds: float
    provider: str | None
    usage: Usage


def ask(client: OpenRouter, model: str, view: PublicView, refuted: frozenset[str], *, temperature: float | None = None,
        session_id: str | None = None, reasoning_effort: str | None = None, provider: str | None = None) -> Asked:
    """One ask: the hybrid's question about this board, reprompted up to ATTEMPTS times."""
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ask_text(view, refuted)}]
    began, routed, usage = time.monotonic(), None, Usage()
    for attempt in range(1, ATTEMPTS + 1):
        reply = client.chat(model=model, messages=messages, tools=[READ_BOARD], temperature=temperature,
                            session_id=session_id, reasoning_effort=reasoning_effort, provider=provider)
        usage += reply.usage
        routed = reply.provider
        try:
            return Asked(read_reply(reply.message), attempt, time.monotonic() - began, routed, usage)
        except InvalidResponse as err:
            messages.append(_assistant(reply.message))
            if reply.message.tool_calls:
                messages.append({"role": "tool", "tool_call_id": reply.message.tool_calls[0].id, "content": f"Error: {err}"})
            else:
                messages.append({"role": "user", "content": f"Error: {err}"})
    return Asked(None, ATTEMPTS, time.monotonic() - began, routed, usage)


def trust_terms(curve: tuple[float, ...], shown: float, alone: Belief, answer: str) -> dict:
    """What the trust curve reads: share showing, whether the reader's best answer is the model's, the reader's
    probability for it, and its confidence in its own best answer; with the curve, for the web page's work."""
    return {"shown": shown, "agree": float(alone.best == answer), "p_reader": dict(alone.answers).get(answer, 0.0),
            "confidence": alone.confidence, "curve": list(curve)}


def trust_of(curve: tuple[float, ...], shown: float, alone: Belief, answer: str) -> float:
    """The trust curve: t from share showing, agreement, the reader's probability for the answer, and its confidence."""
    a, b, c, d, g = curve
    t = trust_terms(curve, shown, alone, answer)
    return logistic(a + b * t["shown"] + c * t["agree"] + d * t["p_reader"] + g * t["confidence"])


def _assistant(message) -> dict:
    """The model's reply as a message to send back, reasoning included, with its first tool call only."""
    entry: dict = {"role": "assistant", "content": message.content}
    extra = message.model_extra or {}
    if extra.get("reasoning_details"):
        entry["reasoning_details"] = extra["reasoning_details"]
    elif extra.get("reasoning"):
        entry["reasoning"] = extra["reasoning"]
    if message.tool_calls:
        first = message.tool_calls[0]
        entry["tool_calls"] = [{"id": first.id, "type": "function",
                                "function": {"name": first.function.name, "arguments": first.function.arguments}}]
    return entry


class HybridPlayer(BotPlayer):
    def __init__(
        self,
        seat: int,
        model: str,
        client: OpenRouter,
        trust: tuple[float, float, float, float, float],  # a, b, c, d, g of the model's trust curve
        steal: tuple[float, float, float, float],  # a, b, c, d of the model's steal curve, per turn from version 6
        rules: Rules,
        spec: WheelSpec,
        reader: Reader,
        version: int = 1,
        knobs: versions.Knobs | None = None,
        temperature: float | None = None,  # None keeps the model's own default
        session_id: str | None = None,
        reasoning_effort: str | None = None,
        provider: str | None = None,
        strategy: str | None = None,  # bot strategies from versions.STRATEGIES joined with +, for the label and the log
    ):
        super().__init__(seat, rules, spec, reader, version, knobs, strategy=strategy)
        self.model = model
        self.client = client
        self.trust = tuple(trust)
        self.temperature = None if temperature is None else check_temperature(temperature)
        self.session_id = session_id
        self.reasoning_effort = reasoning_effort
        self.provider = provider
        self.steal = HybridSteal(seat, self.knobs, tuple(steal))
        self.usage = Usage()
        self._round: int | None | str = "start"
        self._asks: dict[tuple, dict] = {}  # one ask per board, with what came of it
        self._asked = 0  # asks this round
        self._alone: Belief | None = None  # the reader's own belief on the board being decided
        self._trusted: str | None = None  # with trust_fit: the model's answer this round, taken as the answer
        self._ask: dict | None = None
        self._ask_usage = Usage()

    def describe(self) -> dict:
        info = {**super().describe(), "kind": "hybrid", "model": self.model, "temperature": self.temperature,
                "reasoning_effort": self.reasoning_effort, "provider": self.provider}
        return {**info, "trust_fit": True} if self.knobs.trust_fit else info

    def label(self) -> str:
        strategy = f" ({versions.strategy_words(self.strategy)})" if self.strategy else ""
        return f"bot v{self.version}{strategy} + {self.model}" + (" (full trust)" if self.knobs.trust_fit else "")

    def observe(self, view: PublicView, result: Result) -> None:
        super().observe(view, result)
        self._new_round(view)

    def decide(self, view: PublicView, error: str | None = None) -> Action:
        self._alone, self._ask, self._ask_usage = None, None, Usage()
        try:
            return super().decide(view, error)
        finally:
            self._record["ask"] = self._ask
            self.last_call = CallRecord(raw=self._record, usage=self._ask_usage)

    def thoughts(self, verbose: bool = False) -> list[str]:
        lines = super().thoughts(verbose)
        if self._ask:
            lines.append(ask_line(self.model, self._ask))
        return lines

    # The bot's hooks

    def _belief(self, view: PublicView) -> Belief:
        self._new_round(view)
        alone = self._alone = self._read(view)
        if view.phase is Phase.BONUS_PICKS:
            return alone  # the picks are the reader's
        refuted = self._refuted_in(view)
        if self.knobs.trust_fit and view.round_number is not None and self._trusted is not None:
            if self._trusted not in refuted and fits_shown(board_text(view.board), self._trusted,
                                                           frozenset(view.used_letters)):
                self.steal.readable = 1
                self._ask = {"status": "trusted", "answer": self._trusted, "model": self.model}
                return certain(self._trusted, frozenset(view.used_letters))
            self._trusted = None  # the board or a wrong solve ruled it out: back to the reader, and asking
        key = (view.round_number, view.board, view.used_letters, refuted)
        entry = self._asks.get(key)
        if entry is None:
            entry = self._asks[key] = self._consult(view, alone, refuted)
            self._ask = {**entry["record"], "reused": False}
        else:
            self._ask = {**entry["record"], "reused": True}
        self.steal.readable = int(entry["record"]["status"] == "used")
        if self.knobs.trust_fit and view.round_number is not None and entry["record"]["status"] == "used":
            self._trusted = entry["answer"]
            self._ask = {**self._ask, "full": True}
            return certain(self._trusted, frozenset(view.used_letters))
        return entry["belief"]

    def _steal_belief(self, view: PublicView, belief: Belief) -> Belief:
        return self._alone or belief

    # The ask

    def _new_round(self, view: PublicView) -> None:
        if view.round_number != self._round:
            self._round = view.round_number
            self._asked = 0
            self.steal.readable = 0
            self._trusted = None

    def _consult(self, view: PublicView, alone: Belief, refuted: frozenset[str]) -> dict:
        """Ask the model about this board, check its answer, and mix it in."""
        self._asked += 1
        asked = ask(self.client, self.model, view, refuted, temperature=self.temperature, session_id=self.session_id,
                    reasoning_effort=self.reasoning_effort, provider=self.provider)
        self.usage += asked.usage
        self._ask_usage += asked.usage
        reply = asked.reply
        answer, status, trust, belief, terms = None, "failed" if reply is None else "not solvable", None, alone, None
        if reply and reply[0]:
            try:
                answer = normalize(reply[1])
            except ValueError:
                answer = None
            if answer is None or not fits_shown(board_text(view.board), answer, frozenset(view.used_letters)):
                status = "doesn't fit"
            elif answer in refuted:
                status = "refuted"
            else:
                status = "used"
                trust = trust_of(self.trust, share_revealed(view.board), alone, answer)
                terms = trust_terms(self.trust, share_revealed(view.board), alone, answer)
                belief = self.reader.read(view, refuted, (answer, trust))
        record = {
            "n": self._asked, "model": self.model, "provider": asked.provider,
            "reply": {"solvable": bool(reply and reply[0]), "answer": reply[1] if reply else None},
            "status": status, "trust": trust, "reader_confidence": alone.confidence,
            "merged_confidence": belief.confidence, "attempts": asked.attempts, "seconds": round(asked.seconds, 2),
        }
        if terms:
            record["terms"] = terms  # what its trust read, for the web page's trust curve; it changes nothing
        return {"record": record, "belief": belief, "answer": answer}


def ask_line(model: str, ask: dict) -> str:
    """What a hybrid's model said about the board, and what the bot made of it. Replays read it from the log."""
    name, status = model.split("/")[-1], ask["status"]
    if status == "trusted":  # the full-trust variant, holding an answer the model gave earlier this round
        return f"plays {ask['answer']} as the answer, which {name} gave and the board still allows"
    reply = ask["reply"]
    if status == "failed":
        said = f"{name} gave no answer (the call failed)"
    elif not reply["solvable"]:
        said = f"{name} said: not solvable"
    elif not reply["answer"]:
        said = f"{name} said: solvable, but gave no answer"
    elif status == "used" and ask.get("full"):
        said = f"{name} said: solvable, {reply['answer']} · fits, taken as the answer"
    elif status == "used":
        said = (f"{name} said: solvable, {reply['answer']} · fits, trusted {ask['trust']:.0%} · the bot's read "
                f"went from {ask['reader_confidence']:.0%} to {ask['merged_confidence']:.0%}")
    else:
        why = "already ruled wrong" if status == "refuted" else "doesn't fit the board"
        said = f"{name} said: solvable, {reply['answer']} · {why}, ignored"
    return said + (" (asked about this board already)" if ask.get("reused") else "")

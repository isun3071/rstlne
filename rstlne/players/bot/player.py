"""The bot seat."""

from __future__ import annotations

from dataclasses import replace

from rstlne.engine.puzzle import LETTERS, normalize
from rstlne.engine.state import (
    Action,
    BonusSolve,
    BuyVowel,
    CallConsonant,
    CallLetter,
    Choose,
    Phase,
    PublicView,
    Result,
    Rules,
    Solve,
    Spin,
    UseWild,
)
from rstlne.engine.wheel import Kind, WheelSpec
from rstlne.llm.openrouter import Usage
from rstlne.players.base import CallRecord, Player
from rstlne.players.bot import bonus, breakdown, calibration, info, lexicon, planner, versions, work
from rstlne.players.bot.belief import Belief
from rstlne.players.bot.full import FullReader
from rstlne.players.bot.objective import Objective
from rstlne.players.bot.reader import FREQUENCY, FrequencyReader, Reader, board_text
from rstlne.players.bot.steal import Steal
from rstlne.players.bot.value import Situation

_OPPORTUNITIES = ("spin", "buy_vowel", "solve")  # moves made when the seat could have solved


def make_reader(knobs: versions.Knobs, version: int | None = None) -> Reader:
    """The full reader when the word data is fetched, or letter frequency alone until it is.
    With a version, the data must be the data that version was frozen with."""
    root = lexicon.data_dir()
    if not lexicon.available(root):
        return FrequencyReader()
    found = lexicon.fingerprint(root, knobs.vocabulary, ("enwiki",) if knobs.ngrams else ())
    pinned = versions.DATA.get(version) if version is not None else None
    if pinned and found != pinned:
        raise ValueError(f"bot v{version} was frozen with word data {pinned}, but {root} holds {found}. "
                         "Fetch the data it was frozen with, or pick another version in config.toml.")
    reader = FullReader(lexicon.load(str(root), knobs.vocabulary, knobs.cased_lexicon, knobs.ngrams), knobs)
    reader.fingerprint = found
    return reader


def share_revealed(board: str) -> float:
    """Letter squares showing over all letter squares."""
    text = board_text(board)
    hidden = text.count("_")
    shown = sum(c in LETTERS for c in text)
    return shown / (shown + hidden) if shown + hidden else 1.0


MOVES = {"spin": "spin", "buy_vowel": "buy a vowel", "solve": "solve"}
FREE_PLAY_VOWEL_FLOOR = 0.10  # the free_play_vowel variant calls a vowel only if one hits at least this often


def explain(record: dict) -> list[str]:
    """A decision record in plain words: what the bot reads, the steal odds, and how it weighed its moves."""
    answers, oov = record.get("answers") or [], record.get("oov", 0.0)
    if answers:
        shown = answers[:2]  # the top two, then how many others it sampled and their share
        read = "Reads " + ", then ".join(f"{a} {p:.0%}" for a, p in shown)
        others = (record.get("distinct") or 0) - len(shown)
        if others > 0:
            rest = max(0.0, 1 - sum(p for _, p in shown) - oov)
            read += f", and {others} other answer{'s' if others > 1 else ''} ({rest:.0%})"
    else:
        read = "No answer in sight yet"
    lines = [f"{read} · {oov:.0%} chance it's outside its word lists"]
    if record.get("p_steal") is not None:
        lines.append(f"Chance an opponent solves before its next turn: {record['p_steal']:.0%}")
    return lines + weighing(record) + picked(record)


def worth(value: float, win: bool) -> str:
    """A move's worth as the bot weighs it: win chance from round 3, dollars before."""
    return f"{value:.1%}" if win else f"${value:,.0f}"


def picked(record: dict) -> list[str]:
    """The letter the bot picked and the next best it weighed, each with its worth, so a pick that is less
    likely to hit than a runner-up shows what it gains instead (more copies, or what a hit reveals)."""
    pick = record.get("letter_pick")
    if not pick:
        return []
    (letter, p, count, *value), rest = pick["ranked"][0], pick["ranked"][1:]
    if not value or value[0] is None:  # logs from before the worth was recorded
        then = f" (then {', '.join(f'{k} {q:.0%}' for k, q, *_ in rest)})" if rest else ""
        return [f"{pick['verb']} {letter}: {p:.0%} likely, about {count:.1f} copies{then}"]
    win = bool(pick.get("win_mode"))
    head = f"{pick['verb']} {letter}, worth {worth(value[0], win)}{' to win' if win else ''}: {p:.0%} likely, about {count:.1f} copies"
    nexts = [f"{k} {worth(v, win)} ({q:.0%}, {n:.1f} copies)" for k, q, n, v in rest if v is not None]
    return [head + (f". Next best: {', '.join(nexts)}" if nexts else "")]


# A strategy the bot plays (versions.STRATEGIES, or a self-play variant) and the words its line uses: the part of
# play it changes, then the web menu's words. TURN_RULES decide a turn; the rest pick a letter.
RULES = {"solve_on_sight": ("Endgame", "closes out when sure"), "milk_all": ("Endgame", "milks every answer"),
         "vowel_first": ("Vowel", "buys a vowel whenever it can"), "free_play_vowel": ("Vowel", "buys a vowel whenever it can"),
         "vowel_cover": ("Vowel", "buys vowels until every word shows one"), "never_vowel": ("Vowel", "never buys a vowel"),
         "hit_first": ("Consonant", "calls the likeliest consonant")}
TURN_RULES = {"solve_on_sight", "milk_all", "vowel_first", "vowel_cover", "never_vowel"}


def strategy(record: dict) -> list[str]:
    """The strategy behind this move, when one decided it, as one line."""
    v = record.get("variant")
    if not v or v.get("rule") not in RULES:
        return []
    part, words = RULES[v["rule"]]
    match v["rule"]:
        case "solve_on_sight":
            what = "solves now instead of spinning for more"
        case "milk_all":
            what = "spins for another consonant" if v.get("move") == "spin" else "no consonant left to call, so it solves"
        case "vowel_first":
            what = f"buys {v['letter']}, {v['p']:.0%} likely, before weighing its moves"
        case "vowel_cover" if v.get("done"):
            what = "every word shows a vowel, so it buys no more"
        case "vowel_cover":
            what = f"buys {v['letter']}, {v['p']:.0%} likely, since a word shows none yet"
        case "free_play_vowel":
            what = f"calls {v['letter']} on Free Play, since a word shows none yet"
        case "never_vowel":
            what = "buying one is off the table"
        case _:  # hit_first
            what = f"{v['letter']}, {v['p']:.0%} likely, " + (
                f"over {v['over']}, which its weighing preferred" if v.get("over") else "its weighing's pick too")
    return [f"{part} strategy, {words}: {what}"]


def turn_record(record: dict) -> bool:
    """A record that decided a turn: it weighed moves, planned a known answer, or a strategy chose for it."""
    return bool(record.get("values") or record.get("planner") or (record.get("variant") or {}).get("rule") in TURN_RULES)


def weighing(record: dict) -> list[str]:
    """How a turn choice weighed its moves, or what the bot does once it knows the answer, and any strategy that
    decided instead."""
    lines = []
    values = record.get("values") or {}
    if values:
        win = record.get("win_mode")
        listed = ", ".join(f"{MOVES.get(k, k)} {worth(v, bool(win))}" for k, v in values.items())
        chose = record.get("chose") or max(values, key=values.get)
        lines.append(f"{'Chance to win' if win else 'Worth'}: {listed} → {MOVES.get(chose, chose)}")
    if record.get("planner") and (record.get("variant") or {}).get("rule") != "milk_all":  # milking says it below
        line = "Knows the answer: " + ("solves now" if record["planner"] == "solve" else "spins to build its bank first")
        planned = record.get("planner_values") or {}
        if planned:
            win = bool(record.get("win_mode"))
            names = {"solve": "solve", "spin": "spin again"}
            line += " (" + ", ".join(f"{names.get(k, k)} {worth(v, win)}" for k, v in planned.items()) + ")"
        lines.append(line)
    return lines + strategy(record)


def covered(board: str) -> bool:
    """Every word on the board shows a vowel (a word with no letter squares, like &, needs none)."""
    words = [w for w in board_text(board).split() if any(c == "_" or c.isalpha() for c in w)]
    return all(any(c in "AEIOU" for c in w) for w in words)


def guess(belief: Belief, view: PublicView, refuted: frozenset[str] = frozenset()) -> str:
    """The best answer, or with none, the board with the commonest unused letter in every hidden square,
    skipping fills a wrong solve already refuted."""
    if belief.best:
        return belief.best
    unused = [c for c in sorted(FREQUENCY, key=FREQUENCY.get, reverse=True) if c not in view.used_letters]
    fills = [board_text(view.board).replace("_", c) for c in unused or ["E"]]
    return next((f for f in fills if f not in refuted), fills[0])


class BotPlayer(Player):
    max_attempts = 3

    def __init__(self, seat: int, rules: Rules, spec: WheelSpec, reader: Reader, version: int = 1,
                 knobs: versions.Knobs | None = None, strategy: str | None = None):
        self.seat = seat
        self.strategy = strategy  # names from versions.STRATEGIES joined with +, for the label and the log; knobs carry them
        self.rules = rules
        self.spec = spec
        self.reader = reader
        self.version = version
        self.experiment = knobs is not None and knobs != versions.knobs(version)
        self.knobs = knobs or versions.knobs(version)
        self.steal = Steal(seat, self.knobs)
        self.last_call: CallRecord | None = None
        self._beliefs: dict[tuple, Belief] = {}
        self._refuted: dict[int | None, frozenset[str]] = {}  # answers wrong solves ruled out, by round
        self._before: PublicView | None = None  # the table before the latest action
        self._pending = 0  # copies found on a Mystery wedge, waiting on keep or flip
        self._record: dict = {}
        self._context: dict = {}  # the situation and plan behind the latest decision, for verbose thoughts
        self._weighed: tuple[int | None, dict] | None = None  # the round and record of the last turn choice, for thoughts
        self.show_work = False  # on, each record adds its work (work.py) for the web page; it never changes a move

    def describe(self) -> dict:
        info = {"kind": "bot", "version": self.version, "reader": self.reader.name}
        if getattr(self.reader, "fingerprint", None):
            info["data"] = self.reader.fingerprint  # which fetched data the reader read
        if self.strategy:
            info["strategy"] = self.strategy
        return {**info, "experiment": True} if self.experiment else info

    def label(self) -> str:
        return f"bot v{self.version}" + (f" ({versions.strategy_words(self.strategy)})" if self.strategy else "")

    def observe(self, view: PublicView, result: Result) -> None:
        if result.seat == self.seat and result.outcome == "correct" and result.wedge and result.wedge.kind is Kind.MYSTERY:
            self._pending = result.count
        before = self._before
        if (result.seat != self.seat and before is not None and before.round_number is not None
                and before.phase in (Phase.TURN, Phase.EXPRESS) and result.action.kind in _OPPORTUNITIES):
            belief = self._read(before)
            self.steal.note(result.seat, share_revealed(before.board), belief.confidence, result.outcome == "solved")
        if before is None or view.round_number != before.round_number or view.turn != result.seat:
            self.steal.turn_over()  # the wheel moved on, or the round ended: the turn that held it is over
        if result.outcome == "wrong_solve":
            round_number = before.round_number if before is not None else view.round_number
            try:
                answer = normalize(result.action.answer)
            except ValueError:  # an answer with characters no puzzle holds can't match a sampled one anyway
                answer = None
            if answer:
                self._refuted[round_number] = self._refuted.get(round_number, frozenset()) | {answer}
        self._before = view

    def decide(self, view: PublicView, error: str | None = None) -> Action:
        belief = self._belief(view)
        self._record = {"version": self.version, "confidence": belief.confidence, "best": belief.best,
                        "answers": [list(a) for a in belief.answers[:5]], "distinct": belief.distinct, "oov": belief.oov,
                        "p_steal": None, "values": {}}
        self._goal = None
        self._context = {}
        try:
            return self._decide(view, belief)
        finally:
            if self._goal is not None and self._goal.last_flat:
                self._record["flat"] = True
            self.last_call = CallRecord(raw=self._record, usage=Usage())
            if self.show_work:  # after the choice and its flags are recorded: working it out never changes them
                self._record["work"] = self._work()
            if turn_record(self._record):
                self._weighed = (view.round_number, self._record, self._context)
            elif self._weighed and self._weighed[0] != view.round_number:
                self._weighed = None

    def thoughts(self, verbose: bool = False) -> list[str]:
        """The latest decision in plain words. A choice that weighs no moves, like which consonant to call,
        still shows how the bot weighed its turn, until its next turn choice or the round ends. Verbose adds
        each worth as its formula, with the numbers that went in."""
        if not self._record:
            return []
        lines = explain(self._record)
        letter = picked(self._record)
        turn = (self._record, self._context)
        if self._weighed and not turn_record(self._record):
            at = len(lines) - len(letter) - len(strategy(self._record))  # the turn's weighing goes before the letter it led to
            lines[at:at] = weighing(self._weighed[1])
            turn = (self._weighed[1], self._weighed[2])
        if verbose:
            if turn[0] is self._record:  # the working shows once, under the choice it explains
                at = len(lines) - len(letter)
                lines[at:at] = breakdown.turn(*turn, self.rules)
            lines += breakdown.letters(self._record, self._context, self.rules, self.spec)
        return lines

    def _work(self) -> dict | None:
        try:
            return work.of(self._record, self._context, self.steal, self.rules, self.spec)
        except Exception as err:  # the page says so; a display never stops a game
            return {"error": f"{type(err).__name__}: {err}"}

    def _decide(self, view: PublicView, belief: Belief) -> Action:
        legal = view.legal_actions
        if self.knobs.never_vowel or (self.knobs.vowel_cover is not None and covered(view.board)):
            legal = tuple(k for k in legal if k != "buy_vowel")  # vowel variants: buying one is off the table
        if view.phase is Phase.BONUS_PICKS:
            return bonus.picks(belief, view, self.rules)
        if view.phase is Phase.BONUS_SOLVE:
            return BonusSolve(guess(belief, view, self._refuted_in(view)))
        s = self._situation(view, belief)
        match view.phase:
            case Phase.TURN:
                eager = self.knobs.eager_solve
                if eager is not None and belief.best and "solve" in legal and s.c >= eager:
                    self._record["variant"] = {"rule": "solve_on_sight"}
                    return Solve(guess(belief, view, self._refuted_in(view)))
                vowel = None
                if s.c >= self.knobs.known_answer:
                    if self.knobs.milk_all:  # self-play variant: milk whatever the risk, then solve
                        kind = "spin" if "spin" in legal else "solve"
                        self._record["variant"] = {"rule": "milk_all", "move": kind}
                    else:
                        plan = planner.plan(s, legal)
                        kind = s.goal.choose(plan.options)
                        self._record["planner_values"] = {k: v.main for k, v in plan.options.items()}
                        self._record["win_mode"] = s.goal.win_mode
                        self._context["plan"] = plan
                    self._record["planner"] = kind
                elif (vowel := self._vowel_first(s, legal)) is not None:  # self-play variant: vowels before anything
                    kind = self._record["chose"] = "buy_vowel"
                    self._record["vowel_first"] = True
                    rule = "vowel_first" if self.knobs.vowel_first is not None else "vowel_cover"
                    self._record["variant"] = {"rule": rule, "letter": vowel, "p": s.belief.stats(vowel).p_hit}
                else:
                    if "buy_vowel" in view.legal_actions and "buy_vowel" not in legal:  # a vowel strategy took it away
                        self._record["variant"] = ({"rule": "never_vowel"} if self.knobs.never_vowel
                                                   else {"rule": "vowel_cover", "done": True})
                    options = s.turn_options(legal)
                    self._note(options)
                    kind = self._record["chose"] = s.goal.choose(options)
                if kind == "spin":
                    return Spin()
                if kind == "buy_vowel":
                    return BuyVowel(self._pick(s, "Buys", vowel or s.vowel()[0]))
                return Solve(guess(belief, view, self._refuted_in(view)))
            case Phase.EXPRESS:
                kind, letter = s.express_move(legal)
                if kind == "call_consonant":
                    return CallConsonant(self._pick(s, "Calls", letter))
                if kind == "buy_vowel":
                    return BuyVowel(self._pick(s, "Buys", letter))
                return Solve(guess(belief, view, self._refuted_in(view)))
            case Phase.CALL_CONSONANT:
                return CallConsonant(self._pick(s, "Calls", self._hit_first(s, s.consonant(view.wedge, fixes=True)[0])))
            case Phase.WILD_CONSONANT:
                letter = s.consonant(replace(view.wedge, wild=False), spend_wild=True, fixes=True)[0]
                return CallConsonant(self._pick(s, "Calls", self._hit_first(s, letter)))
            case Phase.FREE_PLAY:
                if self.knobs.free_play_vowel and s.vowels and s.c < self.knobs.known_answer and not covered(view.board):
                    # vowel variant: a vowel on Free Play while some word shows none and a vowel is still likely
                    vowel = max(s.vowels, key=lambda v: (s.belief.stats(v).p_hit, s.belief.stats(v).count, v))
                    if s.belief.stats(vowel).p_hit >= FREE_PLAY_VOWEL_FLOOR:
                        self._record["variant"] = {"rule": "free_play_vowel", "letter": vowel}
                        return CallLetter(self._pick(s, "Free Play: calls", vowel))
                return CallLetter(self._pick(s, "Free Play: calls", s.free_play()[0]))
            case Phase.MYSTERY_CHOICE:
                return Choose(s.mystery(self._pending))
            case Phase.EXPRESS_CHOICE:
                choice = s.express()
                self._record["ride"] = s.last_ride  # the estimate it boarded or passed on, checked against rides
                return Choose(choice)
            case Phase.WILD_CHOICE:
                return UseWild(s.wild(view.wedge))
        raise ValueError(f"the bot has no move for {view.phase}")

    def _hit_first(self, s: Situation, letter: str) -> str:
        """With the hit_first variant on and the answer not yet known, the likeliest consonant in place of `letter`,
        more expected copies breaking a tie. s.consonant still ran, so the letters it weighed are recorded."""
        if not self.knobs.hit_first or s.c >= self.knobs.known_answer or not s.consonants:
            return letter
        self._record["hit_first"] = True
        best = max(s.consonants, key=lambda c: (s.belief.stats(c).p_hit, s.belief.stats(c).count, c))
        self._record["variant"] = {"rule": "hit_first", "letter": best, "p": s.belief.stats(best).p_hit,
                                   "over": letter if letter != best else None}
        return best

    def _vowel_first(self, s: Situation, legal) -> str | None:
        """With the vowel_first variant on, the likeliest open vowel when buying one is legal and it hits often enough."""
        bar = self.knobs.vowel_first if self.knobs.vowel_first is not None else self.knobs.vowel_cover
        if bar is None or "buy_vowel" not in legal or not s.vowels:
            return None
        best = max(s.vowels, key=lambda v: (s.belief.stats(v).p_hit, s.belief.stats(v).count, v))
        return best if s.belief.stats(best).p_hit >= bar else None

    def _belief(self, view: PublicView) -> Belief:
        """What the bot believes when it decides. The hybrid seat mixes in its model's answer here."""
        return self._read(view)

    def _steal_belief(self, view: PublicView, belief: Belief) -> Belief:
        """The belief steal odds read: the one the steal curve was fit on."""
        return belief

    def _situation(self, view: PublicView, belief: Belief) -> Situation:
        share = share_revealed(view.board)
        letters = len(board_text(view.board).replace(" ", ""))
        # The next seat's likely call: the consonant with the most expected squares
        seen = self._steal_belief(view, belief)
        consonants = [c for c in seen.letters if c not in "AEIOU"]
        if consonants:
            top = max(consonants, key=lambda c: (seen.stats(c).p_hit * seen.stats(c).count, c))
            stats, after = seen.stats(top), info.after(seen, top)
            share_after = min(1.0, share + stats.p_hit * stats.count / max(letters, 1))
            confidence_after = stats.p_hit * after.hit + (1 - stats.p_hit) * after.miss
        else:
            top, share_after, confidence_after = None, share, seen.confidence
        odds = self.steal.odds(share, seen.confidence, share_after, confidence_after)
        self._context["steal"] = (share, seen.confidence, share_after, confidence_after, top)
        self._record["p_steal"] = odds.total
        shares = self.steal.llm_shares()
        if shares is not None:
            self._record["llm_like"] = {str(seat + 1): round(w, 3) for seat, w in shares.items()}
        goal = Objective(view, self.rules, self.spec, self.knobs, llm_share=shares)
        self._goal = goal
        own_turn = self.steal.own_turn
        s = Situation(view, belief, goal, odds, self.rules, self.spec, self.knobs,
                      calibrate=calibration.curve(self.knobs.calibration),
                      turn_chance=lambda c: max(c, own_turn(share, c)))
        self._context["s"] = s
        return s

    def _pick(self, s: Situation, verb: str, letter: str) -> str:
        """Record the letter picked and the next best the bot weighed, each with its chance to hit and copies."""
        weighed = s.letter_options if letter in s.letter_options else {letter: None}
        ranked = [letter] + sorted((k for k in weighed if k != letter), key=lambda k: -weighed[k].main)[:2]
        self._record["letter_pick"] = {"verb": verb, "win_mode": s.goal.win_mode, "ranked": [
            [k, s.belief.stats(k).p_hit, s.belief.stats(k).count, weighed[k].main if weighed[k] else None]
            for k in ranked],
            "after_hit": info.after(s.belief, letter).hit}  # the raw confidence a hit should leave, for version 7's fit
        return letter

    def _note(self, options: dict) -> None:
        self._record["values"] = {k: v.main for k, v in options.items()}
        self._record["win_mode"] = self._goal.win_mode

    def _refuted_in(self, view: PublicView) -> frozenset[str]:
        return self._refuted.get(view.round_number, frozenset())

    def read_of(self, view: PublicView) -> Belief:
        """Its reader's read of this board, the one it plays by (a hybrid's before its model's answer mixes in): read
        once per board, from the first view it read it in, on its own turn or watching another seat's. For the web
        page's reader's read of its calls (web/reads.py); it changes nothing."""
        return self._read(view)

    def _read(self, view: PublicView) -> Belief:
        refuted = self._refuted_in(view)
        key = (view.round_number, view.category, view.board, view.used_letters, refuted)
        if key not in self._beliefs:
            self._beliefs[key] = self.reader.read(view, refuted)
        return self._beliefs[key]

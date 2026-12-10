"""The bot's work for one decision, as numbers the web page lays out: each move's worth term by term, how sure it
would be after each outcome and how often that takes it the round, the steal odds per opponent, each letter's odds
from the answers it sampled, and from round 3 how a round's money becomes a chance to win.

Every number is recomputed from the situation the decision used, by the functions it chose by, so the totals match
the worths in its record. Nothing here feeds a choice, and nothing runs unless the bot is asked to show its work.
"""

from __future__ import annotations

from dataclasses import replace

from rstlne.engine.puzzle import CONSONANTS
from rstlne.engine.state import Phase, Rules
from rstlne.engine.wheel import Kind, WheelSpec
from rstlne.players.bot import info, planner
from rstlne.players.bot.objective import Objective, Value, win_chance
from rstlne.players.bot.reader import board_text
from rstlne.players.bot.value import Situation

WEDGES = 24
KIND_NAMES = {Kind.BANKRUPT: "Bankrupt", Kind.LOSE_A_TURN: "Lose a Turn", Kind.FREE_PLAY: "Free Play",
              Kind.MILLION: "Million", Kind.MYSTERY: "Mystery", Kind.EXPRESS: "Express"}


def of(record: dict, context: dict, steal, rules: Rules, spec: WheelSpec) -> dict | None:
    """The work behind the latest decision, or None for one that weighed nothing (the bonus round)."""
    s = context.get("s")
    if s is None:
        return None
    out: dict = {"win": s.goal.win_mode}
    inputs = context.get("steal")
    if inputs is not None:
        out["steal"] = steal_work(steal, s.odds, *inputs)
    if context.get("plan") is not None:
        out["plan"] = plan_work(s, context["plan"])
    else:
        values = record.get("values") or {}
        moves = {}
        if "solve" in values:
            moves["solve"] = solve_work(s)
        if "spin" in values:
            moves["spin"] = spin_work(s)
        if "buy_vowel" in values and s.vowels:
            vowel, _ = s.vowel()
            cost = _cost(s, rules)
            moves["buy_vowel"] = {"letter": vowel, "cost": cost, **letter_worth(s, vowel, s.bank - cost, 0),
                                  "odds": odds_work(s, vowel)}
        if moves:
            out["moves"] = moves
    pick = record.get("letter_pick")
    if pick:
        out["letters"] = [letter_work(s, k, pick["verb"], rules, spec) for k, *_ in pick["ranked"]]
    if s.goal.win_mode:
        out["goal"] = goal_work(s)
    chosen = chosen_work(record, s, steal)
    if chosen is not None:
        out["chosen"] = chosen
    return out


def _cost(s, rules: Rules) -> int:
    return rules.express_vowel_cost if s.view.express else rules.vowel_cost


# Holding the wheel, and losing it

def leaf_work(s, bank: float, c: float, wild: bool, million: bool) -> dict:
    """V(continue): holding the wheel at confidence c, it takes the round with the race's chance, else it's stolen."""
    race = s.race(c)
    won = s.goal.win_round(bank, wild, million).main
    stolen = s.stolen(wild).main
    return {"bank": bank, "banked": max(bank, s.goal.minimum), "c": c, "turn": s.turn_chance(c), "race": race,
            "won": won, "stolen": stolen, "total": s.leaf(bank, c, wild, million).main}


def passes_work(s, bank: float, c: float, wild: bool, million: bool) -> dict:
    """The wheel passes: an opponent solves first with the steal odds, else it comes back at confidence c."""
    return {"steal": s.odds.total, "stolen": s.stolen(wild).main, "back": leaf_work(s, bank, c, wild, million),
            "total": s.lose_wheel(bank, c, wild, million).main}


# The turn's moves

def solve_work(s) -> dict:
    wrong = s.calibrate(info.after_wrong_solve(s.belief))
    return {"c": s.c, "bank": s.bank, "banked": max(s.bank, s.goal.minimum),
            "won": s.goal.win_round(s.bank, s.wild_held, s.million_held).main,
            "wrong": passes_work(s, s.bank, wrong, s.wild_held, s.million_held), "total": s.solve().main}


def spin_work(s) -> dict:
    n = len(s.wheel)
    wedges = [{"wedge": wedge_name(g["wedge"]), "kind": str(g["wedge"].kind), "wedges": g["n"] * WEDGES / n,
               "share": g["n"] / n, "value": g["value"], "letter": g["letter"]} for g in s.spin_parts()]
    return {"wedges": wedges, "total": s.spin().main}


def wedge_name(wedge) -> str:
    """A wedge's short name: its dollars, or its kind, with the dollars a copy for the Million, Mystery and Express."""
    if wedge.kind is Kind.CASH:
        return f"${wedge.value:,}" + (" + Wild Card" if wedge.wild else "")
    name = KIND_NAMES[wedge.kind]
    return f"{name} ${wedge.value:,}" if wedge.kind in (Kind.MILLION, Kind.MYSTERY, Kind.EXPRESS) else name


def letter_worth(s, letter: str, bank: float, money: float, *, miss_keeps: bool = False, claim_wild: bool = False,
                 claim_million: bool = False, wild: bool | None = None) -> dict:
    """A letter = p(hit) × V(hold the wheel with its copies banked) + (1 − p) × V(miss)."""
    wild = s.wild_held if wild is None else wild
    stats = s.belief.stats(letter)
    after = info.after(s.belief, letter)
    c_hit, c_miss = s.calibrate(after.hit), s.calibrate(after.miss)
    hit = leaf_work(s, bank + money * stats.count, c_hit, wild or claim_wild, s.million_held or claim_million)
    miss = (leaf_work(s, bank, c_miss, wild, s.million_held) if miss_keeps
            else passes_work(s, bank, c_miss, wild, s.million_held))
    return {"p": stats.p_hit, "count": stats.count, "bank": bank, "money": money, "miss_keeps": miss_keeps,
            "hit": hit, "miss": miss, "total": hit["total"] * stats.p_hit + miss["total"] * (1 - stats.p_hit)}


def odds_work(s, letter: str) -> dict:
    return letter_odds(s.belief, s.view.board, letter)


def letter_odds(belief, board: str, letter: str) -> dict:
    """A letter's odds from the reader's sampled answers: its top answers' shares and copies in the hidden squares,
    and the share the rest of its samples (other answers, and answers with an unknown word) add."""
    stats = belief.stats(letter)
    text = board_text(board)
    hidden = [i for i, ch in enumerate(text) if ch == "_"]
    answers = []
    for answer, share in belief.answers[:5]:
        copies = sum(answer[i] == letter for i in hidden) if len(answer) == len(text) else 0
        answers.append([answer, share, copies])
    from_top = sum(share for _, share, copies in answers if copies)
    return {"p": stats.p_hit, "count": stats.count, "answers": answers, "rest": max(0.0, stats.p_hit - from_top)}


def letter_work(s, letter: str, verb: str, rules: Rules, spec: WheelSpec) -> dict:
    """A letter it weighed: its odds, and where the call pays plainly, its worth term by term."""
    phase, wedge = s.view.phase, s.view.wedge
    out: dict = {"letter": letter, "odds": odds_work(s, letter)}
    if verb.startswith("Buys"):
        cost = _cost(s, rules)
        out.update(label=f"{letter} for ${cost}", worth={**letter_worth(s, letter, s.bank - cost, 0), "cost": cost})
    elif phase is Phase.FREE_PLAY:
        money = spec.free_play if letter in CONSONANTS else 0
        out.update(label=f"{letter} on Free Play", worth=letter_worth(s, letter, s.bank, money, miss_keeps=True))
    elif phase in (Phase.CALL_CONSONANT, Phase.WILD_CONSONANT) and wedge and wedge.kind in (Kind.CASH, Kind.MILLION):
        spend = phase is Phase.WILD_CONSONANT
        w = replace(wedge, wild=False) if spend else wedge
        out.update(label=f"{letter} at {wedge_name(w)}",
                   worth=letter_worth(s, letter, s.bank, w.value, claim_wild=w.wild, claim_million=w.kind is Kind.MILLION,
                                      wild=False if spend else None))
    return out


def plan_work(s, plan) -> dict:
    """The known answer: solve now, or spin and call its consonants, most copies first. A wrong solve here leaves it
    knowing nothing."""
    wild, million = s.wild_held, s.million_held
    c = plan.confidence[0]
    out = {"answer": s.belief.best or "", "letters": [list(x) for x in plan.letters], "c": c,
           "solve": {"c": c, "banked": max(s.bank, s.goal.minimum), "won": s.goal.win_round(s.bank, wild, million).main,
                     "wrong": s.lose_wheel(s.bank, 0.0, wild, million).main, "total": plan.options["solve"].main}}
    if "spin" in plan.options:
        n = len(s.wheel)
        wedges = [{"wedge": KIND_NAMES.get(g["kind"]) or f"${g['money']:,.0f}", "wedges": g["share"] * WEDGES,
                   "share": g["share"], "value": g["value"], "hit_chance": g.get("hit_chance")} for g in plan.spin]
        busts = sum(g["share"] for g in plan.spin if g["kind"] in (Kind.BANKRUPT, Kind.LOSE_A_TURN))
        out["spin"] = {"wedges": wedges, "busts": busts, "steal": s.odds.total, "total": plan.options["spin"].main,
                       "slots": n}
    return out


# What it chose, in dollars and as a chance to win

def chosen_work(record: dict, s, steal) -> dict | None:
    """The move it chose, valued both ways in every round, whichever it plays for: its expected dollars as it plays
    (every worth carries them), and its chance to win, its own where it plays to win, and where it plays for money
    the win objective's rating of the same move. None for a move it valued no way (a special wedge's choice)."""
    own = chosen_value(record, s)
    if own is None:
        return None
    if s.goal.win_mode:
        return {"dollars": own.dollars, "win": own.main, "rated": "own"}
    other = chosen_value(record, as_win(s, steal))
    return {"dollars": own.dollars, "win": other.main if other is not None else None, "rated": "win objective"}


def chosen_value(record: dict, s) -> Value | None:
    """The worth of the move the record chose, from the function that valued it: the known-answer plan, the turn's
    options, or the chooser for the letter's phase."""
    legal = s.view.legal_actions
    if record.get("planner_values"):
        return planner.plan(s, legal).options.get(record["planner"])
    values = record.get("values")
    if values and record.get("chose") in values:
        return s.turn_options(tuple(values)).get(record["chose"])
    pick = record.get("letter_pick")
    if not pick:
        return None
    phase, wedge = s.view.phase, s.view.wedge
    if phase is Phase.CALL_CONSONANT:
        s.consonant(wedge, fixes=True)
    elif phase is Phase.WILD_CONSONANT:
        s.consonant(replace(wedge, wild=False), spend_wild=True, fixes=True)
    elif phase is Phase.FREE_PLAY:
        s.free_play()
    else:
        return None
    return s.letter_options.get(pick["ranked"][0][0])


def as_win(s, steal):
    """The same situation with the win objective, as from round 3: every outcome rated by the chance to win."""
    goal = Objective(s.view, s.rules, s.spec, replace(s.knobs, money_rounds=0), llm_share=steal.llm_shares())
    return Situation(s.view, s.belief, goal, s.odds, s.rules, s.spec, s.knobs, wheel=s.wheel, calibrate=s.calibrate,
                     turn_chance=s.turn_chance)


# The steal odds, and the chance to win

def steal_work(steal, odds, share: float, confidence: float, share_after: float, confidence_after: float,
               letter: str | None) -> dict:
    """The chance an opponent solves before the bot's next turn: the next seat at this board, then the one after at
    the board the next seat's likeliest call would leave."""
    nxt, after = odds.seats
    return {"next": steal.parts(nxt, share, confidence),
            "after": {**steal.parts(after, share_after, confidence_after), "letter": letter},
            "total": odds.total}


def goal_work(s) -> dict:
    """From round 3: taking the round with its bank as it stands, the totals that leaves, the lead, and the chance
    to finish first that lead gives with the rounds left (the self-play table where it has a row, else the formula)."""
    g = s.goal
    banked = max(s.bank, g.minimum)
    after = list(g.totals)
    after[g.seat] += banked
    lead = after[g.seat] - max(t for i, t in enumerate(after) if i != g.seat)
    table = g.rounds_left > 0 and g.knobs.win_table and win_chance(g.knobs.win_table, g.rounds_left, lead) is not None
    return {"totals": list(g.totals), "banked": banked, "after": after, "lead": lead, "rounds_left": g.rounds_left,
            "chance": g.first(after, g.rounds_left), "source": "table" if table else "formula"}

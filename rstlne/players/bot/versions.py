"""Bot versions. A version fixes the bot's code, data files, and knobs; tournaments never mix them."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Knobs:
    samples: int = 400  # whole answers the reader samples per board
    top_answers: int = 50  # answers a Belief keeps
    unknown_word: float = 0.02  # prior share of words outside the vocabulary
    known_answer: float = 0.95  # confidence at which the planner takes over
    safe_hit: float = 0.99  # p_hit at which a consonant is safe to call
    tie_margin: float = 0.005  # from round 3, win chances this close to the best count as tied
    win_sigma: float = 6000.0  # spread of one round's winnings, for the win chance heuristic
    wild_bonus_lift: float = 0.10  # rise in bonus solve chance from the Wild Card's extra consonant
    bonus_solve: float = 0.5  # chance of solving the bonus puzzle, for card values
    # Steal curve, logistic on (share revealed, raw confidence): fit on 4,303 turns of three LLMs on fresh puzzles
    steal_prior: tuple[float, float, float] = (-3.27, 2.61, 1.92)
    steal_pseudo: float = 2.0  # pseudo-count that shrinks each seat's estimate toward the prior
    # The full reader
    vocabulary: int = 100_000  # most common wordfreq words a free slot can hold
    slot_candidates: int = 400  # free words kept per slot, the likeliest first
    pair_weight: float = 0.95  # how far word pair counts (Witten-Bell) pull a word's odds from its own frequency
    phrase_odds: float = 1.0  # odds a run of slots is a known phrase or name that fits the category, against free words
    phrase_odds_other: float = 0.1  # the same for one whose kind doesn't fit the category
    name_odds: float = 0.05  # the same for a one-word name that fits the category
    name_odds_other: float = 0.005  # and a one-word name that doesn't
    fit_weight: float = 4.0  # how strongly word vectors' category fit scales a word's odds
    ing_boost: float = 20.0  # What Are You Doing?: words ending in ING
    same_letter_boost: float = 20.0  # Same Letter: neighbors sharing a first letter
    rhyme_boost: float = 20.0  # Rhyme Time: words that rhyme
    same_name_boost: float = 50.0  # Same Name: both halves name a known phrase with the shared ending
    # Confidence correction: (raw confidence, how often it was right) points; none means no change
    calibration: tuple[tuple[float, float], ...] = ()
    # Chance of finishing first by (rounds left, ((lead, chance), ...)), from self-play; none uses win_sigma's formula
    win_table: tuple[tuple[int, tuple[tuple[float, float], ...]], ...] = ()
    # Self-play only: solve as soon as calibrated confidence reaches this, like an LLM. None plays normally.
    eager_solve: float | None = None
    # From version 3. What an opponent adds to its bank before it solves, as equally likely gains (20 in a fit), by
    # (from round, ((from hidden letter squares, gains), ...)). None counts only the bank it holds now.
    stealer_gain: tuple[tuple[int, tuple[tuple[int, tuple[float, ...]], ...]], ...] = ()
    # From version 3. When every option scores within the tie margin, choose by dollars, as in rounds 1 and 2.
    flat_dollars: bool = False
    # From version 4. The stealer's gain split by opponent kind, in stealer_gain's form, and a steal curve for bot play
    # in steal_prior's form. With all three set, each opponent's gain mixes the two tables by how LLM-like it plays.
    stealer_gain_llm: tuple[tuple[int, tuple[tuple[int, tuple[float, ...]], ...]], ...] = ()
    stealer_gain_bot: tuple[tuple[int, tuple[tuple[int, tuple[float, ...]], ...]], ...] = ()
    steal_bot: tuple[float, ...] = ()
    # From version 5. A lexicon that keeps the larger frequency when two words uppercase alike (the dotless ı
    # overwrote I in earlier versions), and the only words a one-letter slot may hold; empty allows every letter.
    cased_lexicon: bool = False
    one_letter: tuple[str, ...] = ()
    # From version 5. Word pair counts from full English Wikipedia join the links; triples reweight whole answers by
    # their count against what their pairs predict (0 leaves them out), smoothed by a pseudo-count; an unseen pair's
    # link scales by e^(weight x cosine of the two words' vectors); and a one-word answer's category fit weight.
    ngrams: bool = False
    triple_weight: float = 0.0
    triple_smoothing: float = 1.0
    vector_pair_weight: float = 0.0
    single_fit_weight: float | None = None
    # From version 5. Whole answers resample by e^(weight x the average cosine between their content words); 0 is off.
    coherence_weight: float = 0.0
    # From version 5. Riding the Express, once the safe consonants run out, weigh buying a safe vowel against solving.
    express_vowels: bool = False
    # From version 5. Boarding the Express: (estimated chance the ride ends in a right solve, how often rides did)
    # points, from self-play rides; none means no change
    express_calibration: tuple[tuple[float, float], ...] = ()
    # From version 6. Steal odds per turn: the chance a seat solves correctly during its whole turn, from the board at its
    # first decision, in steal_prior's form, fit on LLM turns and on bot turns; an opponent's mixes the two by how
    # LLM-like it plays, and the bot's own turn chance reads the bot curve. Empty keeps the per-decision prior.
    steal_turn: tuple[float, ...] = ()
    steal_turn_bot: tuple[float, ...] = ()
    # Self-play variants, off in every version. vowel_first: while the bot doesn't know the answer, buy the likeliest
    # open vowel on any turn it hits at least this often, before weighing moves. milk_all: once it knows the answer,
    # spin while spinning is legal, whatever the Bankrupt and steal risk, and solve only when no consonant is left.
    vowel_first: float | None = None
    milk_all: bool = False
    # Hybrid variant, off in every version. trust_fit: the hybrid takes the model's first fitting answer of a round as
    # the answer, drops its own reader for it while the board allows it, and plays it with the known-answer planner.
    trust_fit: bool = False
    # Vowel variants (2026-11-13), off in every version. free_play_vowel: before the answer is known, a Free Play calls
    # the likeliest open vowel while some word shows none and that vowel hits at least 10% of the time. vowel_cover, a hit chance: before the answer is known, buy the likeliest open vowel that
    # hits at least this often while any word on the board shows no vowel, and once every word shows one, buy none that
    # round. never_vowel: never buy a vowel, on a turn or on the Express.
    free_play_vowel: bool = False
    vowel_cover: float | None = None
    never_vowel: bool = False
    # Hit first (2026-11-14), off in every version: on a consonant call after a spin, before the answer is known, call the
    # likeliest consonant, more expected copies breaking a tie, in place of the value function's pick.
    hit_first: bool = False
    # Mindset (2026-11-28), 2 in every version: rounds 1 to money_rounds play for money, later rounds for the chance of
    # finishing first. 0 plays every round to win; a number at or above the round count plays every round for money.
    money_rounds: int = 2
    # Version 7's letter fixes (2026-11-14), off in versions 1 to 6. Each changes only which consonant the bot calls
    # after a spin, not whether it spins. wheel_credit: a hit's value counts what the bot adds before it solves (the bot
    # table of stealer_gain_bot), so a miss risks those spins too. copy_shrink: expected copies beyond the first are
    # scaled by this, fit from bot games, since a chosen letter's estimate runs high. reveal_fit: points mapping the
    # predicted confidence after a hit to how often the bot's best answer was then right, fit from bot games, since the
    # prediction ignores how a reveal rules out answers outside the reader's list.
    wheel_credit: bool = False
    copy_shrink: float | None = None
    reveal_fit: tuple[tuple[float, float], ...] = ()


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, list) else value


def _knob_file(name: str) -> tuple:
    return _tuples(json.loads((Path(__file__).parent / name).read_text())["knob"])


# v1 and v2 frozen 2026-10-29. In bot games on grading puzzles they tied, 37% each (gap +0%, 95% interval -2% to +3%),
# so both are kept. v1 reads win chances from the formula; v2 from the win table built in self-play.
# v3 frozen 2026-10-30: v1 plus what a stealer banks before solving, fit from LLM and bot games on tuning puzzles,
# and choices where every option wins equally played for dollars.
# v4 frozen 2026-10-31: v3 plus a stealer's gain for each opponent, mixed from an LLM table and a bot table by how
# LLM-like that seat has played this game, with a solve curve fit on bot play.
# v5 frozen 2026-11-02: v4 reading with Wikipedia's pair and triple counts, a cased word list, one-letter words A, I, O,
# word vectors for unseen pairs and for a whole answer's coherence, a single-word category fit, and a confidence curve;
# riding the Express, it weighs safe vowels before the solve. Its ride estimates ran low, so no ride correction.
# A change to any of them is a new version, never an edit here.
VERSIONS = {
    1: Knobs(),
    2: Knobs(win_table=_knob_file("win-table-v2.json")),
    3: Knobs(stealer_gain=_knob_file("stealer-gain-v3.json"), flat_dollars=True),
    4: Knobs(
        stealer_gain=_knob_file("stealer-gain-v3.json"), flat_dollars=True,
        stealer_gain_llm=_knob_file("stealer-gain-llm-v4.json"), stealer_gain_bot=_knob_file("stealer-gain-bot-v4.json"),
        steal_bot=_knob_file("steal-bot-v4.json"),
    ),
    5: Knobs(
        stealer_gain=_knob_file("stealer-gain-v3.json"), flat_dollars=True,
        stealer_gain_llm=_knob_file("stealer-gain-llm-v4.json"), stealer_gain_bot=_knob_file("stealer-gain-bot-v4.json"),
        steal_bot=_knob_file("steal-bot-v4.json"),
        cased_lexicon=True, one_letter=("A", "I", "O"), ngrams=True, triple_weight=1.0, vector_pair_weight=8.0,
        coherence_weight=12.0, single_fit_weight=16.0, calibration=_knob_file("calibration-v5.json"), express_vowels=True,
    ),
    6: Knobs(  # version 5 with steal odds per turn; the retune kept every decision knob
        stealer_gain=_knob_file("stealer-gain-v3.json"), flat_dollars=True,
        stealer_gain_llm=_knob_file("stealer-gain-llm-v4.json"), stealer_gain_bot=_knob_file("stealer-gain-bot-v4.json"),
        steal_bot=_knob_file("steal-bot-v4.json"),
        cased_lexicon=True, one_letter=("A", "I", "O"), ngrams=True, triple_weight=1.0, vector_pair_weight=8.0,
        coherence_weight=12.0, single_fit_weight=16.0, calibration=_knob_file("calibration-v5.json"), express_vowels=True,
        steal_turn=_knob_file("steal-turn-v6.json"), steal_turn_bot=_knob_file("steal-turn-bot-v6.json"),
    ),
}
# The word data each version was frozen with, by fingerprint; 5 adds Wikipedia's counts.
DATA = {1: "0640bcd6a420", 2: "0640bcd6a420", 3: "0640bcd6a420", 4: "0640bcd6a420",
        5: "db6f159f6479", 6: "db6f159f6479"}
# The reader each version reads with, named by the first version to read that way. 2 to 4 changed only how the bot
# weighs money and timing, and 6 only its steal odds. A hybrid's trust and steal curves are measured on a reader,
# so only these versions share them.
READS_LIKE = {1: 1, 2: 1, 3: 1, 4: 1, 5: 5, 6: 5}


def current(config: dict) -> int:
    """The version `[bot] version` in config.toml picks."""
    version = config.get("bot", {}).get("version")
    if version is None:
        raise ValueError("config.toml needs [bot] version")
    if version not in VERSIONS:
        raise ValueError(f"bot version {version} doesn't exist. Known versions: {', '.join(map(str, VERSIONS))}")
    return version


def knobs(version: int) -> Knobs:
    return VERSIONS[version]


def reads_like(version: int) -> int:
    """The first version that reads the board as this one does."""
    if version not in READS_LIKE:
        raise ValueError(f"bot version {version} doesn't exist. Known versions: {', '.join(map(str, VERSIONS))}")
    return READS_LIKE[version]


# Strategies a bot seat can play in the CLI and on the web page (`bot:<name>`), each one of the self-play variants the
# paper tests, on top of the version's own knobs. Off in every version; plain `bot` and plain `hybrid:<slug>` play the
# version as frozen. A seat may join one strategy per part of play with + (`bot:hit_first+all_wins`), and
# `hybrid:<slug>+<strategy>+...` plays them the same way. The parts change different knobs, and the bot's turn order
# settles which acts: once it's sure of the answer the endgame decides, before that the vowel strategy goes first, a spin
# takes the consonant strategy's letter, and the mindset weighs every choice the rest leave open. Self-play tested each
# strategy alone, but closes_out_ahead, which is for play only, as is any combination. Names and the words the page
# shows, in the page's order.
STRATEGIES = {
    "solve_on_sight": "closes out when sure",
    "closes_out_ahead": "closes out when ahead",
    "milk_all": "milks every answer",
    "vowels_affordable": "buys a vowel whenever it can",
    "vowel_cover": "buys vowels until every word shows one",
    "never_vowel": "never buys a vowel",
    "hit_first": "calls the likeliest consonant",
    "all_money": "plays every round for money",
    "all_wins": "plays every round to win",
    "wins_from_round_2": "plays round 1 for money, then to win",
}
STRATEGY_PARTS = {"solve_on_sight": "endgame", "closes_out_ahead": "endgame", "milk_all": "endgame", "vowels_affordable": "vowel", "vowel_cover": "vowel",
                  "never_vowel": "vowel", "hit_first": "consonant",
                  "all_money": "mindset", "all_wins": "mindset", "wins_from_round_2": "mindset"}  # the part of play each changes, a menu each on the page


def strategies_by_part() -> dict[str, dict[str, str]]:
    """Each part of play's strategies with their words, in the page's order."""
    parts: dict[str, dict[str, str]] = {}
    for name, words in STRATEGIES.items():
        parts.setdefault(STRATEGY_PARTS[name], {})[name] = words
    return parts


def strategy_names(text: str) -> tuple[str, ...]:
    """The strategies in `<name>+<name>+...`, in STRATEGIES' order, at most one per part of play."""
    names = [n.strip() for n in text.split("+")]
    unknown = [n for n in names if n not in STRATEGIES]
    if unknown:
        raise ValueError(f"unknown bot strategy {unknown[0]!r}; known: {', '.join(STRATEGIES)}")
    for part in dict.fromkeys(STRATEGY_PARTS[n] for n in names):
        same = [n for n in STRATEGIES if n in names and STRATEGY_PARTS[n] == part]
        if len(same) > 1:
            named = f"{', '.join(same[:-1])} and {same[-1]} {'both' if len(same) == 2 else 'all'}"
            raise ValueError(f"{named} set the {part}; a seat plays one strategy per part of play")
    return tuple(n for n in STRATEGIES if n in names)


def strategy_words(text: str | None) -> str:
    """The words a seat's label gives its strategies, `<name>+<name>+...` as a log records it; a name this code no
    longer knows is left out."""
    return ", ".join(STRATEGIES[n] for n in (text or "").split("+") if n in STRATEGIES)


def strategy_knobs(version: int, name: str) -> Knobs:
    """The version's knobs with a strategy switched on, as its self-play run played it, or several joined with +."""
    base = knobs(version)
    changes = {"solve_on_sight": {"eager_solve": base.known_answer},  # takes the round the moment it's sure
               # in rounds played to win, the higher win chance however close; only exact ties go to dollars, so a
               # known answer with a big lead is solved, not milked (Ian, 2026-12-02; for play, not a self-play variant)
               "closes_out_ahead": {"tie_margin": 0.0},
               "milk_all": {"milk_all": True},
               "vowels_affordable": {"vowel_first": 0.1, "free_play_vowel": True},
               "vowel_cover": {"vowel_cover": 0.1},
               "never_vowel": {"never_vowel": True},
               "hit_first": {"hit_first": True},
               "all_money": {"money_rounds": 99},  # more rounds than any game has
               "all_wins": {"money_rounds": 0},
               "wins_from_round_2": {"money_rounds": 1}}
    return replace(base, **{k: v for n in strategy_names(name) for k, v in changes[n].items()})

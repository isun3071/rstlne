"""paper/numbers.json -> paper/numbers.tex: one LaTeX macro per number the paper cites.

    uv run python paper/make_numbers.py

The text never types a result; it uses these macros. A number numbers.json doesn't hold yet prints as a red
\\missing{...} placeholder, and the script lists it, so a gap can't slip into the draft unseen.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
SOL, TERRA = "llm:openai/gpt-6.1-sol", "llm:openai/gpt-6.1-terra"
LUNA, HAIKU = "llm:openai/gpt-6-luna", "llm:anthropic/claude-haiku-5.5"
DEEPSEEK, QWEN = "llm:deepseek/deepseek-v4.1-flash-1017", "llm:qwen/qwen3.8-flash"
EMBER = "llm:meta/muse-ember"
NOT_REFUSED = {"solve doesn't fit the board", "repeated letter"}  # logged, but played with their penalty
GUESS = "fits, but wrong"  # the one kind of wrong solve that breaks nothing the board shows
LUNA_H, HAIKU_H = "hybrid:openai/gpt-6-luna", "hybrid:anthropic/claude-haiku-5.5"
LUNA_D, D1, JEV = "decision:openai/gpt-6-luna-decisions", "decision:liquid/d1-ultra", "decision:typesafe/jev-1.14"
HAIKU_W = "@anthropic/claude-haiku-5.5"  # a decision seat whose answers Haiku writes
GEMINI_D = "decision:google/gemini-decision-1"
TERRA_W = "@openai/gpt-6.1-terra"  # a decision seat whose answers Terra writes
D13 = "decision:liquid/d1.3-ultra"  # macros name it DoneThree, beside d1-ultra's Done
BISON = "decision:baseten/bison-1"
MS_D = "decision:microsoft/microsoft-decision-1.1"  # macros name it MsDec
ALONE = {"Sol": ("2", SOL), "Terra": ("2t", TERRA), "DeepSeek": ("3c", DEEPSEEK), "Qwen": ("3r", QWEN), "Ember": ("3m", EMBER),
         "Luna": ("3b", LUNA), "Haiku": ("3d", HAIKU), "LunaHybrid": ("3", LUNA_H), "HaikuHybrid": ("3f", HAIKU_H), "TerraHybrid": ("3t", "hybrid:openai/gpt-6.1-terra"),
         "TerraFull": ("3tf", "hybrid:openai/gpt-6.1-terra+trust_fit"), "LunaFull": ("3lf", "hybrid:openai/gpt-6-luna+trust_fit"),
         "LunaDec": ("d2", LUNA_D), "Done": ("d1", D1), "Jev": ("dj", JEV),
         "LunaDecH": ("d2h", LUNA_D + HAIKU_W), "DoneH": ("d1h", D1 + HAIKU_W), "JevH": ("djh", JEV + HAIKU_W),
         "GemDec": ("dg", GEMINI_D), "GemDecH": ("dgh", GEMINI_D + HAIKU_W),
         "LunaDecT": ("d2t", LUNA_D + TERRA_W), "DoneT": ("d1t", D1 + TERRA_W), "JevT": ("djt", JEV + TERRA_W),
         "GemDecT": ("dgt", GEMINI_D + TERRA_W),
         "DoneThree": ("d13", D13), "DoneThreeH": ("d13h", D13 + HAIKU_W), "DoneThreeT": ("d13t", D13 + TERRA_W),
         "Bison": ("db", BISON), "BisonH": ("dbh", BISON + HAIKU_W), "BisonT": ("dbt", BISON + TERRA_W),
         "MsDec": ("dm", MS_D), "MsDecH": ("dmh", MS_D + HAIKU_W), "MsDecT": ("dmt", MS_D + TERRA_W)}


SPELLED = {"d1.3": "DoneThree"}  # d1.3-ultra, which would otherwise share d1-ultra's DUltra


def pct(x, places=1):
    return None if x is None else f"{100 * x:.{places}f}\\%"


def pts(x, places=1):
    return None if x is None else f"{'+' if x >= 0 else '$-$'}{abs(100 * x):.{places}f}"


def money(x):
    return None if x is None else f"\\${x:,.0f}"


def signed_money(x):
    return None if x is None else f"{'+' if x >= 0 else '$-$'}\\${abs(x):,.0f}"


def get(d, *path):
    for p in path:
        if d is None:
            return None
        d = d[p] if isinstance(d, list) and isinstance(p, int) and p < len(d) else (d.get(p) if isinstance(d, dict) else None)
    return d


# Table 7.2's grid: each model alone against two bots, in order of games won, as (macro name, (lineup, entrant))
GRID_MODELS = [("Sol", ("2", "llm:openai/gpt-6.1-sol")), ("Terra", ("2t", "llm:openai/gpt-6.1-terra")),
               ("Ember", ("3m", "llm:meta/muse-ember")), ("DeepSeek", ("3c", "llm:deepseek/deepseek-v4.1-flash-1017")),
               ("Qwen", ("3r", "llm:qwen/qwen3.8-flash")), ("Luna", ("3b", "llm:openai/gpt-6-luna")),
               ("Haiku", ("3d", "llm:anthropic/claude-haiku-5.5"))]


def grid(pairs: list[dict], models=GRID_MODELS) -> dict[str, str | None]:
    """Grid{Row}{Column}: the row model minus the column model, set by set, in points, for every row above its column.
    A pair stored the other way round is flipped. A gap whose 95% interval leaves out zero is bold."""
    found = {(tuple(p["a"]), tuple(p["b"])): p for p in pairs}
    m = {}
    for i, (rname, r) in enumerate(models):
        for cname, c in models[i + 1:]:
            p, sign = found.get((r, c)), 1
            if p is None:
                p, sign = found.get((c, r)), -1
            if p is None:
                m[f"Grid{rname}{cname}"] = None
                continue
            lo, hi = sorted(sign * x for x in p["ci95"])
            cell = pts(sign * p["diff"])
            m[f"Grid{rname}{cname}"] = f"\\textbf{{{cell}}}" if lo > 0 or hi < 0 else cell
    return m


ROUND_WORDS = {"1": "One", "2": "Two", "3": "Three", "4": "Four"}


def mindset(run: dict, label: str, entrant: str | None = None) -> dict[str, str | None]:
    """A self-play run's rounds won and median won-round bank per round, the share of games won after leading alone
    after a round, and the median winning margin: the variant's, and Base for the two copies of the bot pooled."""
    m: dict[str, str | None] = {}
    for who, prefix in (((entrant or label).lower(), ""), ("copies", "Base")):
        seat = next((v for k, v in (run.get("rounds") or {}).items() if k.lower() == who), None) or {}
        leads = next((v for k, v in (run.get("leads") or {}).items() if k.lower() == who), None) or {}
        margin = next((v for k, v in (run.get("margin") or {}).items() if k.lower() == who), None)
        for r, word in ROUND_WORDS.items():
            m[f"Variant{label}{prefix}Round{word}Won"] = f"{round(seat[r]['won']):,}" if r in seat else None
            m[f"Variant{label}{prefix}Round{word}Bank"] = money(seat[r]["bank"]) if r in seat else None
            lead = leads.get(r)
            m[f"Variant{label}{prefix}Led{word}Won"] = pct(lead["won"] / lead["led"], 0) if lead and lead["led"] else None
        m[f"Variant{label}{prefix}Margin"] = money(margin)
    return m


def macros(n: dict) -> dict[str, str | None]:
    m: dict[str, str | None] = {}
    lineups = n["lineups"]
    m["NumLineups"] = str(len(lineups))
    m["NumGames"] = f"{sum(L['games'] for L in lineups.values()):,}"
    m["GamesPerLineup"] = str(next(iter(lineups.values()))["games"])
    m["SetsPerLineup"] = str(next(iter(lineups.values()))["sets"])
    m["Seed"] = str(n["meta"]["seed"])
    m["Resamples"] = f"{n['meta']['resamples']:,}"
    m["TotalCost"] = f"\\${sum(L['cost'] for L in lineups.values()):,.2f}"
    m["NoiseMedian"] = pct(get(n, "noise", "median"))
    m["NoiseLargest"] = pct(get(n, "noise", "largest"))
    m["NoisePairs"] = str(len(get(n, "noise", "pairs") or [])) if get(n, "noise") else None
    m["RstlneDeck"] = pct(get(n, "bonus", "rstlne_share", "deck", "mean"), 0)  # R S T L N E's fill on our bonus boards
    m["RstlneAired"] = pct(get(n, "bonus", "rstlne_share", "aired", "mean"), 0)  # and on aired bonus puzzles
    aired = get(n, "bonus", "rstlne_share", "aired", "puzzles")
    m["RstlneAiredPuzzles"] = f"{aired:,}" if aired else None  # aired bonus puzzles the fill is measured on
    for name, (lid, key) in ALONE.items():
        e = get(lineups, lid, "entrants", key)
        m[f"{name}Win"] = pct(get(e, "win_rate"))
        ci = get(e, "win_ci95")
        m[f"{name}WinCI"] = f"{100 * ci[0]:.1f}--{100 * ci[1]:.1f}" if ci else None
        m[f"{name}Acc"] = pct(get(e, "solve_accuracy"), 0)
        m[f"{name}Shown"] = pct(get(e, "shown_at_correct_solve", "median"), 0)
        m[f"{name}Rounds"] = f"{get(e, 'rounds_won_per_game'):.2f}" if get(e, "rounds_won_per_game") is not None else None
        m[f"{name}Wrong"] = f"{get(e, 'wrong_solves_per_game'):.2f}" if get(e, "wrong_solves_per_game") is not None else None
        m[f"{name}Place"] = f"{get(e, 'place', 'mean'):.2f}" if get(e, "place", "mean") is not None else None
        m[f"{name}RoundMoney"] = money(get(e, "money_per_round_won", "median"))
        cost = get(e, "cost", "mean")
        m[f"{name}Cost"] = None if cost is None else f"{100 * cost:.1f}\\textcent"
        # Section 6. A refusal is a reply the engine sent back; a misfit or a repeated letter is played, with its penalty
        invalid = get(e, "invalid")
        if invalid is not None:
            refused = sum(v for k, v in invalid.items() if k not in NOT_REFUSED)
            m[f"{name}Refusals"] = f"{refused:,}"
            m[f"{name}RefusalsPerGame"] = f"{refused / e['games']:.2f}"
        # moves a game: every move the seat played, bonus round included; refusals per 100 of them
        moves = get(e, "moves_per_game")
        m[f"{name}MovesPerGame"] = None if moves is None else f"{moves:.1f}"
        m[f"{name}RefusalsPerHundred"] = (f"{100 * refused / (moves * e['games']):.2f}"
                                          if moves and invalid is not None else None)
        wrong = get(e, "play", "wrong_solves")
        if wrong is not None:
            total = sum(wrong.values())
            broke = total - wrong.get(GUESS, 0)
            m[f"{name}WrongAll"] = str(total)
            m[f"{name}WrongBoard"] = str(broke)
            m[f"{name}WrongBoardShare"] = pct(broke / total, 0) if total else None
    forfeits = [get(e, "play", "forfeits") for L in lineups.values() for e in L["entrants"].values()]
    m["NumForfeits"] = str(sum(f or 0 for f in forfeits)) if any(f is not None for f in forfeits) else None
    for lid, mates in (("6a", "Lunas"), ("6b", "Haikus"), ("6d2", "LunaDecs"), ("6d1", "Dones"), ("6dj", "Jevs"), ("6dg", "GemDecs"), ("6d13", "DoneThrees"),
                      ("6db", "Bisons"), ("6dm", "MsDecs")):
        m[f"BotVs{mates}"] = pct(get(lineups, lid, "entrants", "bot", "win_rate"))
    # Section 7: letters, judged by the bot's reader on the board before each call, and the reading gap
    models = ("Sol", "Terra", "DeepSeek", "Ember", "Qwen", "Luna", "Haiku")
    gap_kinds = {"Other": "the bot's reader had another answer", "Unsure": "right, but the bot wasn't sure",
                 "Turn": "the bot would have known it, but it was the other seat's turn",
                 "First": "a bot knew it first and lost the wheel"}
    bots = defaultdict(list)
    for name in models:
        lid, key = ALONE[name]
        e = get(lineups, lid, "entrants", key)
        vow = get(e, "vowels", "per_game")
        m[f"{name}Vowels"] = None if vow is None else f"{vow:.1f}"
        c = get(n, "letters", "rows", lid, key, "consonant")
        m[f"{name}ConsHit"] = pct(get(c, "hit"), 0)
        m[f"{name}ConsJudge"] = pct(get(c, "judge"), 0)
        m[f"{name}ConsTop"] = pct(get(c, "top"), 0)
        # the gap between the two percentages as printed, so it matches what a reader subtracts from the table
        m[f"{name}ConsBeat"] = pts((round(100 * c["hit"]) - round(100 * c["judge"])) / 100, 0) if c else None
        cats = get(n, "reading_gap", "lineups", lid, "players", key, "categories") or {}
        for k, label in gap_kinds.items():
            m[f"{name}Gap{k}"] = pct(get(cats, label, "share"), 0)
        hard = [get(cats, gap_kinds[k], "share") for k in ("Other", "Unsure")]
        m[f"{name}GapHard"] = pct(sum(hard), 0) if None not in hard else None
        bots_here = get(lineups, lid, "bots")  # the lineup's two bots as one player, as the charts draw them
        r = get(bots_here, "rounds_won_per_game")
        m[f"{name}BotRounds"] = None if r is None else f"{r:.2f}"
        # the median bank of a round won by the bots at this model's table, and how much more it is than the model's
        bot_bank, own_bank = get(bots_here, "money_per_round_won", "median"), get(e, "money_per_round_won", "median")
        m[f"{name}BotRoundMoney"] = money(bot_bank)
        m[f"{name}BankGap"] = money(bot_bank - own_bank) if None not in (bot_bank, own_bank) else None
        bots["money"].append(get(bots_here, "money_per_round_won", "median"))
        bots["shown"].append(get(bots_here, "shown_at_correct_solve", "median"))
        bots["acc"].append(get(bots_here, "solve_accuracy"))
        bots["wrong"].append(get(bots_here, "wrong_solves_per_game"))
        bc = get(n, "letters", "rows", lid, "bot", "consonant")
        bots["hit"].append(get(bc, "hit"))
        bots["judge"].append(get(bc, "judge"))
        bots["top"].append(get(bc, "top"))
        # when the bots in this lineup were first sure of the answer, against when they solved, in rounds they solved
        sp = get(n, "sure_points", "lineups", lid)
        m[f"{name}BotSureShown"] = pct(get(sp, "shown_sure_won_median"), 0)
        m[f"{name}BotSolveShown"] = pct(get(sp, "shown_solve_median"), 0)
        # how many letters short the bot was on the boards it wasn't ready for: the walk from each winning board
        wk = get(n, "reading_gap", "lineups", lid, "players", key, "walk")
        starts = get(wk, "starts") or {}
        unsure, wrong = starts.get(gap_kinds["Unsure"]), starts.get(gap_kinds["Other"])
        letters = lambda x: None if x is None else f"{x:g}"  # noqa: E731
        m[f"{name}WalkUnsure"] = letters(get(unsure, "letters_median"))
        m[f"{name}WalkOther"] = letters(get(wrong, "letters_median"))
        m[f"{name}WalkOtherNever"] = pct(1 - wrong["reached"], 0) if wrong else None
        m[f"{name}WalkUnsureShown"] = pct(get(unsure, "shown_sure_median"), 0)
        m[f"{name}WalkOtherShown"] = pct(get(wrong, "shown_sure_median"), 0)
        for k, word in (("1", "One"), ("2", "Two"), ("3", "Three")):
            m[f"{name}Walk{word}"] = pct(get(wk, "within", k), 0)
        m["WalkCap"] = str(wk["cap"]) if wk else m.get("WalkCap")
    span = lambda xs, f: None if None in xs else f"{f(min(xs))}--{f(max(xs))}"  # noqa: E731
    sure = get(n, "sure_points", "pooled")
    m["BotSureRounds"] = f"{sure['rounds']:,}" if sure else None
    m["BotSureWon"] = pct(get(sure, "won"), 0)
    m["BotSureLostModel"] = pct(get(sure, "taker", "model"), 0)
    m["BotSureLostBot"] = pct(get(sure, "taker", "bot"), 0)
    m["BotSureWrong"] = f"{sure['wrong']:,}" if sure else None
    m["BotSureShown"] = pct(get(sure, "shown_sure_won_median"), 0)
    m["BotSureSolveShown"] = pct(get(sure, "shown_solve_median"), 0)
    m["BotSureMilked"] = None if get(sure, "milked_mean") is None else f"{100 * sure['milked_mean']:.0f}"  # points of board
    m["BotSureOnSpot"] = pct(get(sure, "on_the_spot"), 0)
    m["BotSureLetters"] = None if get(sure, "letters_mean") is None else f"{sure['letters_mean']:.1f}"
    m["BotRoundMoneyRange"] = span(bots["money"], lambda x: f"\\${x:,.0f}")
    for k in ("shown", "hit", "judge", "top"):
        m[f"Bot{k.capitalize()}Range"] = span(bots[k], lambda x: f"{100 * x:.0f}")
    m["BotAccRange"] = span(bots["acc"], lambda x: f"{100 * x:.0f}")  # right solves, % (Table 7.3's bot row)
    m["BotWrongRange"] = span(bots["wrong"], lambda x: f"{x:.2f}")  # wrong solves a game, per bot
    # Section 8: each seat against each bot in its lineup, how often it tries to solve, the hybrids' asks, the decision
    # seats' wedges and letters, and the bot against two copies of a seat
    for name, (lid, key) in ALONE.items():
        e = get(lineups, lid, "entrants", key)
        gaps = [p for p in get(lineups, lid, "pairwise") or [] if p["a"] == key and p["b"].startswith("bot")]
        if len(gaps) == 2:
            m[f"{name}VsBots"] = f"{pts(gaps[0]['win_rate_gap'], 0)} and {pts(gaps[1]['win_rate_gap'], 0)}"
            m[f"{name}VsBotsCI"] = "; ".join(f"{pts(g['ci95'][0], 0)} to {pts(g['ci95'][1], 0)}" for g in gaps)
        tries = get(e, "solve_tries_per_game")
        m[f"{name}Tries"] = None if tries is None else f"{tries:.2f}"
        m[f"{name}TriesAll"] = None if tries is None else f"{round(tries * e['games']):,}"  # main-round solve attempts in all
        asks = get(e, "play", "hybrid_asks")
        if asks:
            m[f"{name}AskFit"] = pct(asks.get("fitting_share"), 0)
            m[f"{name}AskFirstShown"] = pct(get(asks, "first_fitting_answer_shown", "median"), 0)
        if key.startswith("decision"):
            sp = get(e, "play", "specials") or {}
            mystery, express = sp.get("mystery") or {}, sp.get("express") or {}
            m[f"{name}MysteryKeep"] = str(mystery.get("keep", 0))
            m[f"{name}MysteryFlip"] = str(mystery.get("flip", 0))
            m[f"{name}MysteryBankrupt"] = str(mystery.get("flipped_bankrupt", 0))
            m[f"{name}ExpressPass"] = str(express.get("pass", 0))
            m[f"{name}ExpressPlay"] = str(express.get("play", 0))
            c = get(n, "letters", "rows", lid, key, "consonant")
            m[f"{name}ConsHit"] = pct(get(c, "hit"), 0)
            m[f"{name}ConsRule"] = pct(get(c, "rule_hit"), 0)
    for lid, mates in (("6a", "Lunas"), ("6b", "Haikus"), ("6d2", "LunaDecs"), ("6d1", "Dones"), ("6dj", "Jevs"), ("6dg", "GemDecs"), ("6d13", "DoneThrees"),
                      ("6db", "Bisons"), ("6dm", "MsDecs")):
        gaps = [p for p in get(lineups, lid, "pairwise") or [] if p["a"] == "bot"]
        m[f"BotOver{mates}"] = " and ".join(pts(g["win_rate_gap"], 0) for g in gaps) if len(gaps) == 2 else None
    aired_pairs = {(p["a"], p["b"]): p for p in get(n, "aired_bonus", "pairwise") or []}
    for name, key in (("LunaHybrid", LUNA_H), ("HaikuHybrid", HAIKU_H), ("Done", D1), ("LunaDec", LUNA_D), ("DoneThree", D13),
                      ("Bison", BISON), ("MsDec", MS_D)):
        p = aired_pairs.get((key, "bot"))
        m[f"AiredBonus{name}MinusBot"] = None if p is None else f"{pts(p['gap'], 0)} ({pts(p['ci95'][0], 0)} to {pts(p['ci95'][1], 0)})"
        m[f"AiredBonus{name}MinusBotGap"] = None if p is None else pts(p["gap"], 0)
        m[f"AiredBonus{name}MinusBotCI"] = None if p is None else f"{pts(p['ci95'][0], 0)} to {pts(p['ci95'][1], 0)}"
    # Section 9: the bonus test on our deck and on aired puzzles, the memory probe, Blatt's 15. Counts print as the
    # number right; a ...N macro holds the asks when they aren't the whole deck.
    players = {name: key for name, (_, key) in ALONE.items()} | {"Bot": "bot",
                                                                  "Hydrogen": "llm:google/gemini-4-hydrogen"}  # bonus tests only
    for prefix, test in (("Bonus", "bonus"), ("AiredBonus", "aired_bonus")):
        rows = {e["entrant"]: e for e in get(n, test, "entrants") or []}
        m[f"{prefix}Puzzles"] = str(max((e["puzzles"] for e in rows.values()), default=0)) if rows else None
        for name, key in players.items():
            e = rows.get(key)
            if e is None and name == "Hydrogen":
                continue  # Hydrogen played the aired puzzles only, by choice
            m[f"{prefix}{name}"] = str(e["solved"]) if e else None
            m[f"{prefix}{name}Shown"] = pct(e.get("shown_after_picks"), 0) if e else None
            if e and e.get("consonants") and e.get("vowels"):
                # its picks: its three commonest consonants and commonest vowel, and the share of its consonant picks
                # that are the contestants' favourites C, M and D (Spaniel 2013)
                cons = sorted(e["consonants"].items(), key=lambda kv: (-kv[1], kv[0]))
                m[f"{prefix}{name}Picks"] = ", ".join(k for k, _ in cons[:2]) + f", and {cons[2][0]}"
                m[f"{prefix}{name}Vowel"] = sorted(e["vowels"].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                m[f"{prefix}{name}Letters"] = ", ".join(k for k, _ in cons[:3]) + f", and {m[f'{prefix}{name}Vowel']}"
                m[f"{prefix}{name}Favourites"] = pct(sum(e["consonants"].get(c, 0) for c in "CMD") / sum(e["consonants"].values()), 0)
    # the bots' consonant calls in the alone lineups: likelier letters passed over, and what each would have done
    t = get(n, "letter_trade") or {}
    m["LetterTradeCalls"] = f"{t['calls']:,}" if t.get("calls") else None
    m["LetterTradePassed"] = f"{t['passed_over']:,}" if t.get("passed_over") else None
    m["LetterTradeShare"] = pct(t["passed_over"] / t["calls"], 0) if t.get("calls") else None
    m["LetterTradeGaveUp"] = f"{100 * t['gave_up']:.1f}" if t.get("gave_up") is not None else None  # points of hit chance
    m["LetterTradeCopies"] = f"{t['more_copies']:.2f}" if t.get("more_copies") is not None else None
    m["LetterTradeHitChosen"] = pct(t.get("hit_chosen"))
    m["LetterTradeHitLikelier"] = pct(t.get("hit_likelier"))
    m["LetterTradeMoneyChosen"] = money(t.get("money_chosen"))
    m["LetterTradeMoneyLikelier"] = money(t.get("money_likelier"))
    # solves on our deck by how much of the board R S T L N E fills, and how aired bonus puzzles split across those bands
    bands = get(n, "bonus", "by_rstlne_share", "entrants") or {}
    for name, key in players.items():
        for (k, right_of) in zip(("Low", "Mid", "High"), bands.get(key) or []):
            m[f"Bonus{name}Band{k}"] = pct(right_of[0] / right_of[1], 0) if right_of[1] else None
    for k, share in zip(("Low", "Mid", "High"), get(n, "bonus", "rstlne_share", "aired", "bands") or []):
        m[f"RstlneAiredBand{k}"] = pct(share, 0)
    boards = {"blank": "Blank", "RSTLNE": "Rstlne"}
    probed = get(n, "memory", "players") or {}
    for name, key in players.items():
        if probed and key not in probed:
            continue  # not in the probe: no macros, so citing one fails loudly
        for board, b in boards.items():
            cell = get(n, "memory", "players", key, board)
            for deck, d in (("aired", "Aired"), ("generated", "Control")):
                k = get(cell, deck)
                m[f"Mem{name}{b}{d}"] = str(k[0]) if k else None
                m[f"Mem{name}{b}{d}N"] = str(k[1]) if k else None
            m[f"Mem{name}{b}Gap"] = pts(get(cell, "gap"), 0)
            ci = get(cell, "ci95")
            m[f"Mem{name}{b}GapCI"] = f"{pts(ci[0], 0)} to {pts(ci[1], 0)}" if ci else None
    for board, b in boards.items():
        cell = get(n, "memory", "models_pooled", board)
        for deck, d in (("aired", "Aired"), ("generated", "Control")):
            k = get(cell, deck)
            m[f"MemPooled{b}{d}"] = f"{k[0]} of {k[1]:,}" if k else None
            m[f"MemPooled{b}{d}Rate"] = pct(k[0] / k[1]) if k else None
        m[f"MemPooled{b}Gap"] = pts(get(cell, "gap"))
        ci = get(cell, "ci95")
        m[f"MemPooled{b}GapCI"] = f"{pts(ci[0])} to {pts(ci[1])}" if ci else None
    m["BlattPuzzles"] = str(get(n, "blatt", "puzzles")) if get(n, "blatt") else None
    m["BlattShownRstlne"] = pct(get(n, "blatt", "shown", "RSTLNE"), 0)
    m["BlattShownContestant"] = pct(get(n, "blatt", "shown", "contestant"), 1)
    for board, b in (("blank", "Blank"), ("RSTLNE", "Rstlne"), ("contestant", "Contestant"), ("own", "Own")):
        ran = get(n, "blatt", "boards", board)
        for name, key in players.items():
            if ran and key not in ran:
                continue  # this player wasn't asked on this board
            k = get(ran, key)
            m[f"Blatt{name}{b}"] = str(k[0]) if k else None
    for name, key in players.items():
        m[f"Blatt{name}OwnShown"] = pct(get(n, "blatt", "own_shown", key), 0)
    # Appendix C: the bot's self-play variants, each minus the two copies of the bot it played
    for variant, (v, label) in {"milk_all": ("milk", "Milk"), "vowel_first": ("vowels", "Vowels"),
                                "solve_on_sight": ("solve", "Solve"), "vowels_affordable": ("afford", "Afford"),
                                "vowel_cover": ("cover", "Cover"), "never_vowel": ("novowel", "NoVowel"),
                                "hit_first": ("hitfirst", "HitFirst"), "all_money": ("allmoney", "AllMoney"),
                                "all_wins": ("allwins", "AllWins"), "wins_from_round_2": ("winsfrom2", "WinsFromTwo")}.items():
        for copy, c in (("v6a", "A"), ("v6b", "B")):
            gap = next((p for p in get(n, "variants", variant, "pairwise") or [] if {p["a"], p["b"]} == {v, copy}), None)
            sign = 1 if gap and gap["a"] == v else -1
            m[f"Variant{label}Vs{c}"] = pts(sign * gap["gap"]) if gap else None  # one place, as for pairs: a bound near zero reads −0.5, not −0
            ci = sorted(sign * x for x in gap["ci95"]) if gap and gap.get("ci95") else None
            m[f"Variant{label}Vs{c}CI"] = f"{pts(ci[0])} to {pts(ci[1])}" if ci else None
            m[f"Variant{label}MainVs{c}"] = signed_money(sign * gap["main_gap"]) if gap and gap.get("main_gap") is not None else None
            mci = sorted(sign * x for x in gap["main_ci95"]) if gap and gap.get("main_ci95") else None
            m[f"Variant{label}MainVs{c}CI"] = f"{signed_money(mci[0])} to {signed_money(mci[1])}" if mci else None
        m[f"Variant{label}Games"] = f"{get(n, 'variants', variant, 'games'):,}" if get(n, "variants", variant) else None
        seats = {e["entrant"]: e for e in get(n, "variants", variant, "entrants") or []}
        me, copies = seats.get(v), [seats[c] for c in ("v6a", "v6b") if c in seats]
        both = lambda key: sum(e[key] for e in copies) / len(copies) if len(copies) == 2 else None  # noqa: E731
        m[f"Variant{label}Win"] = pct(me["win_rate"]) if me else None
        # the variant minus the average of the two copies: the seat after it and the seat before it, weighted alike
        m[f"Variant{label}VsBoth"] = pts(me["field_gap"]) if me and me.get("field_gap") is not None else None
        m[f"Variant{label}VsBothCI"] = f"{pts(me['field_ci95'][0])} to {pts(me['field_ci95'][1])}" if me and me.get("field_ci95") else None
        m[f"Variant{label}MainVsBoth"] = signed_money(me["field_main_gap"]) if me and me.get("field_main_gap") is not None else None
        fm = me.get("field_main_ci95") if me else None
        m[f"Variant{label}MainVsBothCI"] = f"{signed_money(fm[0])} to {signed_money(fm[1])}" if fm else None
        # v6a always sits right after the variant (every game of every run), so v6a minus v6b is what the variant's
        # play does to the seat after it, against the seat before it
        after = next((p for p in get(n, "variants", variant, "pairwise") or [] if {p["a"], p["b"]} == {"v6a", "v6b"}), None)
        sign = 1 if after and after["a"] == "v6a" else -1
        m[f"Variant{label}AfterMinusBefore"] = pts(sign * after["gap"]) if after else None
        aci = sorted(sign * x for x in after["ci95"]) if after and after.get("ci95") else None
        m[f"Variant{label}AfterMinusBeforeCI"] = f"{pts(aci[0])} to {pts(aci[1])}" if aci else None
        m[f"Variant{label}Acc"] = pct(me["solve_accuracy"]) if me else None
        m[f"Variant{label}BaseAcc"] = pct(both("solve_accuracy"))  # the two copies of the bot in the same run
        m[f"Variant{label}Shown"] = pct(me["shown_median"], 0) if me else None
        m[f"Variant{label}BaseShown"] = pct(both("shown_median"), 0)
        m[f"Variant{label}Bankrupts"] = f"{me['bankrupts_per_game']:.2f}" if me else None
        m[f"Variant{label}BaseBankrupts"] = f"{both('bankrupts_per_game'):.2f}" if copies else None
        m.update(mindset(get(n, "variants", variant) or {}, label, v))
    for p in n["pairs"]:
        words = p["label"].replace("-", " ").split()
        # TeX macro names are letters only, so a name that would lose its digits to another's spells them out
        key = "Pair" + "".join(SPELLED.get(w) or "".join(c for c in w if c.isalpha()).capitalize() for w in words)
        m[key] = pts(p["diff"])
        m[key + "CI"] = f"{pts(p['ci95'][0])} to {pts(p['ci95'][1])}" if p.get("ci95") else None
    m.update(grid(n["pairs"]))
    m.update(unsigned(m))
    return m


_SIGNED = r"(?:\+|\$-\$)(?:\\\$)?[\d,]+(?:\.\d+)?"


def unsigned(m: dict[str, str | None]) -> dict[str, str | None]:
    """Each signed gap's size without its sign, as {name}Abs, for prose that says the direction in words ("trails by",
    "costs"): +19 and +19 gives 19, $-$41 and $-$39 gives 41 and 39, $-$\\$1,619 gives \\$1,619. Intervals keep their signs."""
    out = {}
    for name, value in m.items():
        if value is None or name.endswith("CI") or not re.fullmatch(f"{_SIGNED}(?: and {_SIGNED})?", value):
            continue
        parts = [re.sub(r"^(?:\+|\$-\$)", "", p) for p in value.split(" and ")]
        out[name + "Abs"] = parts[0] if len(set(parts)) == 1 else " and ".join(parts)
    return out


def main() -> None:
    n = json.loads((HERE / "numbers.json").read_text())
    m = macros(n)
    lines = ["% Made by paper/make_numbers.py from paper/numbers.json. Don't edit by hand.",
             "\\providecommand{\\missing}[1]{\\textcolor{red}{[#1?]}}"]
    missing = []
    for name, value in sorted(m.items()):
        if value is None:
            missing.append(name)
            value = f"\\missing{{{name}}}"
        lines.append(f"\\newcommand{{\\{name}}}{{{value}}}")
    (HERE / "numbers.tex").write_text("\n".join(lines) + "\n")
    print(f"wrote numbers.tex: {len(m)} macros" + (f"; not in numbers.json yet: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()

import json
from dataclasses import replace

import pytest
from helpers import start

from rstlne.engine.rules import public_view
from rstlne.players.bot import versions
from rstlne.players.bot.belief import Belief, LetterStats
from rstlne.players.bot.seed import view_seed
from rstlne.tournament import check_bot_versions, folder_name

DEV = "puzzles/dev.json"


def belief(**changes):
    base = dict(
        letters={"T": LetterStats(p_hit=0.9, count=1.5, entropy=1.2), "Q": LetterStats(p_hit=0.0, count=0.0, entropy=0.0)},
        answers=(("WHEEL OF FORTUNE", 0.6), ("WHEEL OF FORTUNES", 0.1)),
        oov=0.2,
    )
    return Belief(**{**base, **changes})


# Belief


def test_belief_names_its_best_answer_and_confidence():
    b = belief()
    assert b.best == "WHEEL OF FORTUNE" and b.confidence == 0.6
    assert Belief(letters={}, answers=(), oov=1.0).best is None
    assert Belief(letters={}, answers=(), oov=1.0).confidence == 0.0


def test_letters_the_belief_leaves_out_never_hit():
    assert belief().stats("Z") == LetterStats(p_hit=0.0, count=0.0, entropy=0.0)
    assert belief().stats("T").count == 1.5


def test_belief_is_frozen():
    with pytest.raises(AttributeError):
        belief().oov = 0.5


@pytest.mark.parametrize("changes, message", [
    ({"letters": {"t": LetterStats(0.5, 1.0, 1.0)}}, "letter"),
    ({"letters": {"T": LetterStats(1.2, 1.0, 1.0)}}, "p_hit"),
    ({"letters": {"T": LetterStats(0.5, 0.8, 1.0)}}, "count"),
    ({"letters": {"T": LetterStats(0.0, 2.0, 0.0)}}, "count"),
    ({"letters": {"T": LetterStats(0.5, 1.0, -0.1)}}, "entropy"),
    ({"answers": (("A", 0.1), ("B", 0.3))}, "most likely first"),
    ({"answers": (("A", 0.7), ("B", 0.2))}, "sum"),
    ({"oov": -0.1}, "oov"),
])
def test_belief_rejects_impossible_numbers(changes, message):
    with pytest.raises(ValueError, match=message):
        belief(**changes)


# Seeding from the view


def test_the_same_view_gives_the_same_seed_and_a_new_board_a_new_one(rules, wheel_spec):
    state = start(rules, wheel_spec)
    view = public_view(state, 0)
    assert view_seed(view) == view_seed(public_view(state, 0))
    moved = replace(state, round=replace(state.round, used=frozenset("T")))
    assert view_seed(public_view(moved, 0)) != view_seed(view)
    assert view_seed(public_view(state, 1)) != view_seed(view)  # another seat's view


def test_view_seed_is_stable_across_processes(rules, wheel_spec):
    seed = view_seed(public_view(start(rules, wheel_spec), 0))
    assert isinstance(seed, int) and 0 <= seed < 2**64
    assert seed == view_seed(public_view(start(rules, wheel_spec), 0))  # blake2b, not Python's salted hash()


# Versions


def test_config_picks_a_known_version():
    assert versions.current({"bot": {"version": 1}}) == 1
    with pytest.raises(ValueError, match="bot version 99"):
        versions.current({"bot": {"version": 99}})
    with pytest.raises(ValueError, match=r"\[bot\] version"):
        versions.current({})


def test_the_project_config_names_a_known_version():
    from rstlne import settings
    assert versions.current(settings.load_config()) in versions.VERSIONS


def test_v1_plays_the_formula_and_v2_the_win_table():
    v1, v2 = versions.knobs(1), versions.knobs(2)
    assert v1.win_table == () and [left for left, _ in v2.win_table] == [1, 2, 3, 4]
    assert replace(v2, win_table=()) == v1  # the table is their only difference


V5_KNOBS = {"cased_lexicon": False, "one_letter": (), "ngrams": False, "triple_weight": 0.0, "triple_smoothing": 1.0,
            "vector_pair_weight": 0.0, "single_fit_weight": None, "coherence_weight": 0.0,
            "express_vowels": False, "express_calibration": ()}  # added after version 4's freeze, at these values in 1 to 4
V6_KNOBS = {"steal_turn": (), "steal_turn_bot": ()}  # added after version 5's freeze, at these values in 1 to 5
VARIANT_KNOBS = {"vowel_first": None, "milk_all": False, "trust_fit": False, "free_play_vowel": False,
                 "vowel_cover": None, "never_vowel": False, "hit_first": False, "money_rounds": 2}  # variants added after version 6's freeze, off in every version
V7_KNOBS = {"wheel_credit": False, "copy_shrink": None, "reveal_fit": ()}  # added after version 6's freeze, off in 1 to 6
LATER_KNOBS = {"stealer_gain", "flat_dollars", "stealer_gain_llm", "stealer_gain_bot", "steal_bot", *V5_KNOBS,
               *V6_KNOBS, *VARIANT_KNOBS, *V7_KNOBS}  # off in 1 and 2
V4_KNOBS = {"stealer_gain_llm", "stealer_gain_bot", "steal_bot"}  # added after version 3's freeze, off in it


def knob_hash(version):
    from dataclasses import asdict
    import hashlib
    knobs = {k: v for k, v in asdict(versions.knobs(version)).items() if k not in LATER_KNOBS}
    return hashlib.sha256(json.dumps(knobs, sort_keys=True).encode()).hexdigest()[:12]


def test_frozen_versions_never_change():
    """A frozen version's knobs are fixed. A change belongs in a new version, never in an old one."""
    from dataclasses import asdict
    import hashlib
    assert knob_hash(1) == "ee505edb9891" and knob_hash(2) == "4b391d4eb285"
    v3 = {k: v for k, v in asdict(versions.knobs(3)).items()
          if k not in V4_KNOBS | set(V5_KNOBS) | set(V6_KNOBS) | set(VARIANT_KNOBS) | set(V7_KNOBS)}
    assert hashlib.sha256(json.dumps(v3, sort_keys=True).encode()).hexdigest()[:12] == "342c440f08d6"
    assert all(getattr(versions.knobs(v), k) == () for v in (1, 2, 3) for k in V4_KNOBS)
    v4 = {k: v for k, v in asdict(versions.knobs(4)).items()
          if k not in V5_KNOBS | V6_KNOBS.keys() | VARIANT_KNOBS.keys() | V7_KNOBS.keys()}
    assert hashlib.sha256(json.dumps(v4, sort_keys=True).encode()).hexdigest()[:12] == "4c039cc65dbf"
    assert all(getattr(versions.knobs(v), k) == off for v in (1, 2, 3, 4) for k, off in V5_KNOBS.items())
    v5 = {k: v for k, v in asdict(versions.knobs(5)).items() if k not in V6_KNOBS | VARIANT_KNOBS | V7_KNOBS}  # added later, off in 5
    assert hashlib.sha256(json.dumps(v5, sort_keys=True).encode()).hexdigest()[:12] == "b94185438839"
    assert all(getattr(versions.knobs(v), k) == off for v in (1, 2, 3, 4, 5) for k, off in V6_KNOBS.items())
    v6 = {k: v for k, v in asdict(versions.knobs(6)).items() if k not in VARIANT_KNOBS | V7_KNOBS}
    assert hashlib.sha256(json.dumps(v6, sort_keys=True).encode()).hexdigest()[:12] == "be7b36b1cdb4"
    assert all(getattr(versions.knobs(v), k) == off for v in versions.VERSIONS for k, off in VARIANT_KNOBS.items())
    assert all(getattr(versions.knobs(v), k) == off for v in range(1, 7) for k, off in V7_KNOBS.items())


def test_v6_is_v5_with_steal_odds_per_turn():
    v5, v6 = versions.knobs(5), versions.knobs(6)
    assert v6.steal_turn == (-1.418, 2.736, 0.85)  # LLM turns of prior-101 and prior-trial
    assert v6.steal_turn_bot == (-1.156, 1.549, 0.652)  # version 5 self-play turns on tuning-818
    assert replace(v6, steal_turn=(), steal_turn_bot=()) == v5  # the retune kept every decision knob (2026-11-04)
    assert versions.DATA[6] == versions.DATA[5] and versions.reads_like(6) == 5


def test_v5_is_v4_with_the_reading_fixes_its_confidence_curve_and_vowels_on_the_express():
    v4, v5 = versions.knobs(4), versions.knobs(5)
    changed = {k for k in [*V5_KNOBS, "calibration"] if getattr(v5, k) != getattr(v4, k)}
    assert changed == {"cased_lexicon", "one_letter", "ngrams", "triple_weight", "vector_pair_weight", "coherence_weight",
                       "single_fit_weight", "express_vowels", "calibration"}
    assert replace(v5, **{k: getattr(v4, k) for k in changed}) == v4  # nothing else moved
    assert (v5.triple_weight, v5.vector_pair_weight, v5.coherence_weight, v5.single_fit_weight) == (1.0, 8.0, 12.0, 16.0)
    assert v5.one_letter == ("A", "I", "O") and v5.triple_smoothing == 1.0
    assert v5.express_calibration == ()  # its ride estimates ran low, not high, so none was fit in (Ian, 2026-11-02)
    assert len(v5.calibration) == 21 and v5.calibration[0] == (0.0, 0.0) and v5.calibration[-1] == (1.0, 0.9963)
    assert all(a[1] <= b[1] for a, b in zip(v5.calibration, v5.calibration[1:]))


def test_v4_is_v3_with_a_gain_table_per_opponent_kind_and_a_bot_solve_curve():
    v3, v4 = versions.knobs(3), versions.knobs(4)
    assert replace(v4, stealer_gain_llm=(), stealer_gain_bot=(), steal_bot=()) == v3
    assert len(v4.steal_bot) == 3
    for table in (v4.stealer_gain_llm, v4.stealer_gain_bot):
        assert [start for start, _ in table] == [1, 4]
        assert all(len(gains) == 20 and bands[0][0] == 0 for _, bands in table for _, gains in bands)


def test_v3_is_v1_with_the_stealers_gain_and_flat_choices_for_dollars():
    v1, v3 = versions.knobs(1), versions.knobs(3)
    assert replace(v3, stealer_gain=(), flat_dollars=False) == v1
    assert [start for start, _ in v3.stealer_gain] == [1, 4]
    assert all(len(gains) == 20 and bands[0][0] == 0 for _, bands in v3.stealer_gain for _, gains in bands)


MONEY_KNOBS = {"win_table", "stealer_gain", "flat_dollars", "stealer_gain_llm", "stealer_gain_bot", "steal_bot",
               "steal_turn", "steal_turn_bot"}


def test_versions_that_read_alike_share_a_reader():
    """A hybrid's trust curves are measured on a reader, so versions share them only when they read the same way."""
    from dataclasses import asdict
    assert {v: versions.reads_like(v) for v in versions.VERSIONS} == {1: 1, 2: 1, 3: 1, 4: 1, 5: 5, 6: 5}
    for v in versions.VERSIONS:
        first = versions.reads_like(v)
        a, b = asdict(versions.knobs(v)), asdict(versions.knobs(first))
        assert {k for k in a if a[k] != b[k]} <= MONEY_KNOBS and versions.DATA[v] == versions.DATA[first]
    v4, v5 = asdict(versions.knobs(4)), asdict(versions.knobs(5))
    assert {k for k in v4 if v4[k] != v5[k]} - MONEY_KNOBS  # version 5 reads differently
    with pytest.raises(ValueError, match="bot version 99"):
        versions.reads_like(99)


def test_each_version_is_pinned_to_its_word_data():
    assert versions.DATA[1] == versions.DATA[2] == versions.DATA[3] == versions.DATA[4] == "0640bcd6a420"
    assert versions.DATA[5] == "db6f159f6479"  # the same files plus Wikipedia's pair and triple counts
    assert versions.DATA[6] == versions.DATA[5]  # version 6 changes no data


class _Reader:
    def __init__(self, lexicon, knobs):
        self.knobs = knobs


@pytest.mark.parametrize("found, ok", [("0640bcd6a420", True), ("abcdef123456", False)])
def test_a_version_refuses_word_data_it_wasnt_frozen_with(monkeypatch, found, ok):
    from rstlne.players.bot import lexicon, player
    monkeypatch.setattr(lexicon, "available", lambda root: True)
    monkeypatch.setattr(lexicon, "load", lambda path, vocabulary, *variant: None)
    monkeypatch.setattr(lexicon, "fingerprint", lambda root, vocabulary, extra=(): found)
    monkeypatch.setattr(player, "FullReader", _Reader)
    assert player.make_reader(versions.knobs(1)).fingerprint == found  # self-play experiments aren't checked
    if ok:
        assert player.make_reader(versions.knobs(1), version=1).fingerprint == found
    else:
        with pytest.raises(ValueError, match="0640bcd6a420"):
            player.make_reader(versions.knobs(1), version=1)


# Tournaments


def test_folder_name_covers_the_bot_version_only_when_a_bot_plays():
    llms = ["llm:a/one", "llm:b/two", "llm:c/three"]
    with_bot = ["bot", "llm:b/two", "llm:c/three"]
    v1, v2 = {"bot": {"version": 1}}, {"bot": {"version": 2}}
    assert folder_name(llms, 42, DEV, v1) == folder_name(llms, 42, DEV, v2) == folder_name(llms, 42, DEV, {})
    assert folder_name(with_bot, 42, DEV, v1) != folder_name(with_bot, 42, DEV, v2)


def write_log(path, seats, finished=True):
    lines = [{"type": "game", "seats": seats}]
    if finished:
        lines.append({"type": "summary"})
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")


def test_resuming_refuses_finished_games_from_another_bot_version(tmp_path):
    llm = {"kind": "llm", "model": "a/one"}
    write_log(tmp_path / "set000-perm0.jsonl", [{"kind": "bot", "version": 1}, llm, llm])
    write_log(tmp_path / "set000-perm1.jsonl", [llm, llm, llm])
    write_log(tmp_path / "set000-perm2.jsonl", [{"kind": "bot", "version": 2}, llm, llm], finished=False)  # replayed anyway
    check_bot_versions(tmp_path, 1)
    with pytest.raises(ValueError, match="bot v1.*bot v2"):
        check_bot_versions(tmp_path, 2)

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("make_numbers", Path(__file__).parent.parent / "paper" / "make_numbers.py")
make_numbers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_numbers)


def test_the_grid_gives_row_minus_column_flipping_a_pair_stored_the_other_way_and_bolds_clear_gaps():
    models = [("Sol", ("2", "llm:sol")), ("Terra", ("2t", "llm:terra")), ("Luna", ("3b", "llm:luna"))]
    pairs = [
        {"a": ["2t", "llm:terra"], "b": ["2", "llm:sol"], "diff": -0.0083, "ci95": [-0.0694, 0.05]},  # stored Terra minus Sol
        {"a": ["2", "llm:sol"], "b": ["3b", "llm:luna"], "diff": 0.3167, "ci95": [0.25, 0.38]},
    ]
    m = make_numbers.grid(pairs, models)
    assert m["GridSolTerra"] == "+0.8"  # flipped to Sol minus Terra, a tie: plain
    assert m["GridSolLuna"] == "\\textbf{+31.7}"  # the interval leaves out zero: bold
    assert m["GridTerraLuna"] is None  # no such pair yet: a placeholder in the paper


def test_mindset_macros_give_rounds_won_banks_and_margins_for_the_variant_and_the_copies():
    run = {"rounds": {"allmoney": {"4": {"won": 283, "bank": 6500}}, "copies": {"4": {"won": 359.5, "bank": 3700}}},
           "leads": {"allmoney": {"2": {"led": 333, "won": 170}}, "copies": {"2": {"led": 333.0, "won": 215.5}}},
           "margin": {"allmoney": 9150, "copies": 6000}}
    m = make_numbers.mindset(run, "AllMoney")
    assert m["VariantAllMoneyRoundFourWon"] == "283" and m["VariantAllMoneyBaseRoundFourWon"] == "360"
    assert m["VariantAllMoneyRoundFourBank"] == "\\$6,500" and m["VariantAllMoneyBaseRoundFourBank"] == "\\$3,700"
    assert m["VariantAllMoneyLedTwoWon"] == "51\\%" and m["VariantAllMoneyBaseLedTwoWon"] == "65\\%"
    assert m["VariantAllMoneyMargin"] == "\\$9,150" and m["VariantAllMoneyBaseMargin"] == "\\$6,000"
    assert m["VariantAllMoneyRoundOneWon"] is None  # no such round in the run: a placeholder in the paper

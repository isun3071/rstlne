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

"""Stage 6 helpers: Wilson intervals, weighted precision, LaTeX output."""

import math

import pandas as pd
import pytest

from phase1.analyze import precision_table, tex_escape, to_booktabs, wilson


def test_wilson_known_values():
    lo, hi = wilson(82, 100)
    assert lo == pytest.approx(0.7337, abs=1e-3) and hi == pytest.approx(0.8829, abs=1e-3)
    assert wilson(0, 10)[0] == 0.0 and wilson(10, 10)[1] == pytest.approx(1.0)
    assert all(math.isnan(x) for x in wilson(0, 0))


def test_precision_table_weighting():
    sheet = pd.DataFrame({
        "ref_type": ["PATH", "PATH", "TOOL", "TOOL"],
        "is_stale": ["yes", "no", "yes", "unsure"],
        "sampling_weight": [10.0, 10.0, 1.0, 1.0],
        "stratum_population": [20, 20, 2, 2],
    })
    t = precision_table(sheet, 0.95).set_index("ref_type")
    assert t.loc["PATH", "precision"] == 0.5 and t.loc["TOOL", "unsure"] == 1
    assert t.loc["All", "precision"] == 0.5 and t.loc["All", "population"] == 22
    assert t.loc["All", "weighted_precision"] == pytest.approx((10 + 1) / 22)


def test_booktabs_escapes(tmp_path):
    df = pd.DataFrame({"Type": ["impl_api", "All"], "Share": ["50%", "100%"]})
    p = tmp_path / "t.tex"
    to_booktabs(df, p, "A & B", "tab:x")
    tex = p.read_text(encoding="utf-8")
    assert r"impl\_api & 50\%" in tex and r"A \& B" in tex
    assert tex.count(r"\midrule") == 2 and r"\toprule" in tex and r"\bottomrule" in tex
    assert tex_escape("a#b_c") == r"a\#b\_c"

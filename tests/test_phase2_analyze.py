"""Stage G statistics helpers on small hand-checkable inputs."""
import math

import numpy as np
import pandas as pd
import pytest

from phase2.analyze import (bootstrap_ci, complete_cells, holm, paired_diffs, task_means,
                            wilcoxon_p)


def runs(rows):
    return pd.DataFrame(rows, columns=["instance_id", "condition", "seed", "resolved"])


def test_holm_matches_hand_computation():
    # sorted p: 0.01*3=0.03, 0.02*2=0.04, 0.04*1=0.04 (monotone), back in input order
    assert holm([0.04, 0.01, 0.02]) == pytest.approx([0.04, 0.03, 0.04])
    assert holm([0.5, 0.6]) == pytest.approx([1.0, 1.0])       # capped at 1
    assert holm([0.3, 0.001]) == pytest.approx([0.3, 0.002])
    assert holm([]) == []
    nan_kept = holm([float("nan"), 0.01])
    assert math.isnan(nan_kept[0]) and nan_kept[1] == pytest.approx(0.01)


def test_task_means_and_paired_diffs():
    df = runs([("a", "x", 0, 1), ("a", "x", 1, 0), ("b", "x", 0, 1), ("b", "x", 1, 1),
               ("a", "y", 0, 1), ("a", "y", 1, 1), ("b", "y", 0, 0), ("b", "y", 1, 1),
               ("c", "y", 0, 1)])
    m = task_means(df, "x", "resolved")
    assert m.to_dict() == {"a": 0.5, "b": 1.0}
    d = paired_diffs(df, "x", "y", "resolved")             # x - y over tasks in both
    assert d.to_dict() == {"a": -0.5, "b": 0.5}


def test_wilcoxon_all_ties_is_one_and_clear_shift_is_small():
    assert wilcoxon_p(pd.Series([0.0, 0.0, 0.0])) == 1.0
    assert math.isnan(wilcoxon_p(pd.Series([], dtype=float)))
    assert wilcoxon_p(pd.Series(np.arange(1, 21, dtype=float))) < 0.001


def test_bootstrap_ci_is_seeded_and_brackets_mean():
    d = pd.Series([0.0, 0.5, 1.0, -0.5, 0.25, 0.0, 0.75])
    a = bootstrap_ci(d, n_boot=2000, level=0.95, seed=1)
    b = bootstrap_ci(d, n_boot=2000, level=0.95, seed=1)
    assert a == b
    assert a[0] < d.mean() < a[1]
    assert bootstrap_ci(pd.Series([0.0] * 5), 500, 0.95, 1) == (0.0, 0.0)


def test_complete_cells_drops_partial_seed():
    df = runs([("a", "x", 0, 1), ("b", "x", 0, 1), ("a", "x", 1, 1),
               ("a", "y", 0, 0), ("b", "y", 0, 1)])
    keep, dropped = complete_cells(df, n_tasks=2)
    assert set(map(tuple, keep[["condition", "seed"]].drop_duplicates().values)) == \
        {("x", 0), ("y", 0)}
    assert dropped == [("x", 1, 1)]

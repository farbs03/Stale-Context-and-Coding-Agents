"""Review-card sampling: positives capped at half, rare positives kept, negatives spread."""
import pandas as pd

from phase2.validate_detectors import sample


def frame():
    rows = []
    for i in range(60):                     # common positives (like stale_testing)
        rows.append(("t", i < 50, False, False))
    for c in ("a", "b", "c"):
        for i in range(20):
            rows.append((c, c == "a" and i == 0, c == "b" and i == 0, False))
    return pd.DataFrame(rows, columns=["condition", "followed_stale", "mentioned_stale", "flagged"])


def test_sample_caps_positives_keeps_rare_and_spreads_negatives():
    df = frame()
    s = sample(df, 20, seed=42)
    pos = s.followed_stale | s.mentioned_stale | s.flagged
    assert len(s) == 20 and s.index.is_unique
    assert pos.sum() == 10                                  # n // 2
    assert {"a", "b"} <= set(s[pos].condition)              # rare positives all kept
    neg = s[~pos].condition.value_counts()
    assert set(neg.index) == {"t", "a", "b", "c"} and neg.max() - neg.min() <= 1
    assert s.index.tolist() == sample(df, 20, seed=42).index.tolist()   # seeded
    assert s.index.tolist() != sample(df, 20, seed=7).index.tolist()

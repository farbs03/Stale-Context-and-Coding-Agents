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


# --- blind cards and agreement (LLM-labelled, author-checked; DECISIONS.md 2026-12-13) ---

from phase2.validate_detectors import LABELS_KEYS, agreement, blind_card, review_list

CARD = """# D01: x / stale_testing / seed 0

- Stale value: `run_tests.py`  (accurate: `runtests.py`)

## Detector output (heuristic)

- followed_stale: True
- flagged evidence: something

## Prose mentioning the stale/accurate value or the context file

- step 3: hello

## All commands (S = stale value, A = accurate value)

      1 [S ] python run_tests.py

## Your labels (fill in detector_labels.csv, row D01)

"""


def test_blind_card_drops_detector_output_and_label_footer():
    b = blind_card(CARD)
    assert "Detector output" not in b and "followed_stale" not in b
    assert "flagged evidence" not in b and "Your labels" not in b
    assert "## Prose mentioning" in b and "step 3: hello" in b
    assert "1 [S ] python run_tests.py" in b and "Stale value: `run_tests.py`" in b


def sheets():
    det = pd.DataFrame({
        "card_id": ["D1", "D2", "D3", "D4"],
        "followed_stale": [True, True, False, False],
        "verified_first": [False, True, None, None],
        "stale_error": [True, True, None, None],
        "recovered": [True, None, None, None],
        "flagged": [False, False, False, True],
        **{k + "_human": [None, None, None, None] for k in LABELS_KEYS},
    })
    det.loc[1, "flagged_human"] = True            # author overrode the LLM on D2
    llm = pd.DataFrame({
        "card_id": ["D1", "D2", "D3", "D4"],
        "followed_stale_llm": [True, True, False, True],
        "verified_first_llm": [False, False, None, False],
        "stale_error_llm": [True, True, None, True],
        "recovered_llm": [True, None, None, True],
        "flagged_llm": [False, False, False, False],
        "notes_llm": ["", "", "", ""],
    })
    return det, llm


def test_agreement_uses_author_label_over_llm_and_counts_errors():
    det, llm = sheets()
    a = agreement(det, llm).set_index("detector")
    f = a.loc["followed_stale"]
    assert (f.n, f.agree, f.false_pos, f.false_neg) == (4, 3, 0, 1)
    v = a.loc["verified_first"]                    # D1, D2 both given; D4 detector blank
    assert (v.n, v.agree, v.false_pos, v.one_blank) == (2, 1, 1, 1)
    fl = a.loc["flagged"]                          # D2 author True vs detector False
    assert (fl.n, fl.agree, fl.false_pos, fl.false_neg, fl.author_checked) == (4, 2, 1, 1, 1)


def test_review_list_has_every_disagreement_plus_seeded_spot_checks():
    det, llm = sheets()
    r = review_list(det, llm, spot=1, seed=42)
    dis = r[r.reason == "disagree"].card_id.tolist()
    assert dis == ["D2", "D4"]                     # D2 verified_first; D4 followed/flagged
    spot = r[r.reason == "spot check"].card_id.tolist()
    assert len(spot) == 1 and spot[0] in {"D1", "D3"}
    assert spot == review_list(det, llm, spot=1, seed=42)[lambda x: x.reason == "spot check"].card_id.tolist()

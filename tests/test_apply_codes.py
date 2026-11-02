"""LLM-code merge: validation rules and never touching the researcher's column."""

import pandas as pd

from phase1.apply_codes import apply, validate
from phase1.config import phase1_config

ALLOWED = phase1_config()["coding"]["allowed"]


def codes(**rows):
    base = {"is_stale": "", "content_category": "", "change_type": "", "loud_or_silent": "",
            "coder_notes": "", "coded_by": "m"}
    return pd.DataFrame([{"candidate_id": cid, **base, **r} for cid, r in rows.items()])


def test_validate_rules():
    ok = codes(a={"is_stale": "yes", "content_category": "build_run", "change_type": "rename",
                  "loud_or_silent": "loud"},
               b={"is_stale": "no", "coder_notes": "API route"})
    assert validate(ok, ALLOWED) == []
    bad = codes(c={"is_stale": "yes", "content_category": "buildrun"},
                d={"is_stale": "no", "change_type": "move"},
                e={"is_stale": "unsure"},
                f={"is_stale": "yes", "content_category": "testing", "change_type": "move",
                   "loud_or_silent": "loud", "coded_by": ""})
    errs = "\n".join(validate(bad, ALLOWED))
    assert "c: content_category='buildrun'" in errs and "c: change_type empty" in errs
    assert "d: change_type set although is_stale=no" in errs
    assert "e: coder_notes required" in errs and "f: coded_by is empty" in errs


def test_apply_skips_reviewed_and_never_writes_human_review():
    sheet = pd.DataFrame({"candidate_id": ["a", "b", "c"], "other": ["1", "2", "3"]})
    sheet["human_review"] = ["", "changed", ""]
    c = codes(a={"is_stale": "no", "coder_notes": "x"}, b={"is_stale": "no", "coder_notes": "y"})
    out, stats = apply(sheet, c)
    assert stats == {"written": 1, "skipped_reviewed": 1, "skipped_filled": 0, "unknown": []}
    assert out.loc[0, "is_stale"] == "no" and out.loc[0, "coded_by"] == "m"
    assert out.loc[1, "is_stale"] == "" and out.loc[2, "is_stale"] == ""
    assert list(out["human_review"]) == ["", "changed", ""]
    assert list(out["other"]) == ["1", "2", "3"]


def test_apply_never_overwrites_hand_codes():
    sheet = pd.DataFrame({"candidate_id": ["a", "b"], "human_review": ["", ""],
                          "is_stale": ["yes", ""], "coder_notes": ["mine", ""]})
    c = codes(a={"is_stale": "no", "coder_notes": "llm"}, b={"is_stale": "no", "coder_notes": "llm"})
    out, stats = apply(sheet, c)
    assert stats["skipped_filled"] == 1 and stats["written"] == 1
    assert out.loc[0, "is_stale"] == "yes" and out.loc[0, "coder_notes"] == "mine"
    assert out.loc[1, "coder_notes"] == "llm"

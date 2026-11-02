"""Merge LLM codes into the coding sheet (LLM-coded, human-verified; see DECISIONS.md).

Reads `coding.codes_file` (candidate_id + the five coding columns + coded_by), validates
every value against `coding.allowed`, and writes them into data/processed/coding_sheet.csv.
The codes file is kept unchanged as the record of what the model proposed, so the
researcher's corrections in the sheet can be compared against it.

Never writes `human_review`; skips rows the researcher has already reviewed and rows whose
coding columns already hold different codes (e.g. typed in by hand).

Usage: python -m phase1.apply_codes
"""

from __future__ import annotations

import sys
from typing import Any

import pandas as pd

from phase1.config import DATA_PROCESSED, ROOT, phase1_config
from phase1.sample import CODING_COLUMNS, HUMAN_COLUMNS, PROVENANCE_COLUMN, SHEET_COLUMNS

DEPENDENT = ["content_category", "change_type", "loud_or_silent"]   # only when is_stale = yes


def validate(codes: pd.DataFrame, allowed: dict[str, list[str]]) -> list[str]:
    errors = []
    for r in codes.itertuples(index=False):
        row = r._asdict()
        cid = row["candidate_id"]
        for col, values in allowed.items():
            v = row[col].strip()
            if v and v not in values:
                errors.append(f"{cid}: {col}={v!r} not in {values}")
        if not row["is_stale"].strip():
            errors.append(f"{cid}: is_stale is empty")
        if not row[PROVENANCE_COLUMN].strip():
            errors.append(f"{cid}: coded_by is empty")
        if row["is_stale"] == "yes":
            errors += [f"{cid}: {c} empty for is_stale=yes" for c in DEPENDENT
                       if not row[c].strip()]
        else:
            errors += [f"{cid}: {c} set although is_stale={row['is_stale']}" for c in DEPENDENT
                       if row[c].strip()]
            if not row["coder_notes"].strip():
                errors.append(f"{cid}: coder_notes required for is_stale={row['is_stale']}")
    return errors


def apply(sheet: pd.DataFrame, codes: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    sheet = sheet.copy()
    for col in SHEET_COLUMNS:
        if col not in sheet.columns:
            sheet[col] = ""
    unknown = sorted(set(codes["candidate_id"]) - set(sheet["candidate_id"]))
    by_id = codes.set_index("candidate_id")
    written = skipped_reviewed = skipped_filled = 0
    for i, cid in sheet["candidate_id"].items():
        if cid not in by_id.index:
            continue
        if any(sheet.at[i, h].strip() for h in HUMAN_COLUMNS):
            skipped_reviewed += 1
            continue
        current = [sheet.at[i, c].strip() for c in CODING_COLUMNS]
        expected = [by_id.at[cid, c].strip() for c in CODING_COLUMNS]
        if any(current) and current != expected:   # someone else's codes: never overwrite
            skipped_filled += 1
            continue
        for col in CODING_COLUMNS + [PROVENANCE_COLUMN]:
            sheet.at[i, col] = by_id.at[cid, col]
        written += 1
    return sheet, {"written": written, "skipped_reviewed": skipped_reviewed,
                   "skipped_filled": skipped_filled, "unknown": unknown}


def main() -> int:
    cfg = phase1_config()["coding"]
    codes = pd.read_csv(ROOT / cfg["codes_file"], dtype=str, keep_default_na=False,
                        encoding="utf-8")
    missing = [c for c in ["candidate_id", *CODING_COLUMNS, PROVENANCE_COLUMN]
               if c not in codes.columns]
    if missing:
        print(f"codes file lacks columns: {missing}")
        return 1
    errors = validate(codes, cfg["allowed"])
    if codes["candidate_id"].duplicated().any():
        errors.append("duplicate candidate_id in codes file")
    if errors:
        print("validation failed:\n  " + "\n  ".join(errors))
        return 1
    path = DATA_PROCESSED / "coding_sheet.csv"
    sheet = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    sheet, stats = apply(sheet, codes)
    if stats["unknown"]:
        print(f"codes for ids not in the sheet: {stats['unknown']}")
        return 1
    sheet.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"applied {stats['written']} rows; skipped {stats['skipped_reviewed']} already "
          f"reviewed, {stats['skipped_filled']} already coded differently; is_stale counts: {codes['is_stale'].value_counts().to_dict()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

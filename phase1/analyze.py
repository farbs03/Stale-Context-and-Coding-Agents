"""Stage 6: analysis of the coded sheet.

Codes are LLM-proposed (`coded_by`) and human-verified (`human_review`); see DECISIONS.md.
Detector outputs (DRIFT candidates) are heuristic; `is_stale` is the validated label.

Usage: python -m phase1.analyze
Outputs: outputs/tables/*.tex (booktabs), outputs/figures/*.pdf, outputs/phase1_summary.md
"""

from __future__ import annotations

import json
import math
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from phase1.config import DATA_INTERIM, DATA_PROCESSED, DATA_REPOS, OUTPUTS, phase1_config  # noqa: E402
from phase1.gitutil import repo_dir  # noqa: E402
from phase1.resolve import Resolver  # noqa: E402

TABLES, FIGURES = OUTPUTS / "tables", OUTPUTS / "figures"
TYPE_ORDER = ["PATH", "IDENT", "SCRIPT", "TOOL"]
CATEGORY_LABELS = {"structure": "Project structure", "impl_api": "Implementation / APIs",
                   "conventions": "Conventions & style", "build_run": "Build & run",
                   "testing": "Testing", "tooling_deps": "Tooling & dependencies",
                   "other": "Other"}


# ------------------------------------------------------------------ statistics
def wilson(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n == 0:
        return (math.nan, math.nan)
    z = {0.90: 1.6448536, 0.95: 1.9599640, 0.99: 2.5758293}[level]
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def precision_table(sheet: pd.DataFrame, level: float) -> pd.DataFrame:
    rows = []
    present = [t for t in TYPE_ORDER if (sheet.ref_type == t).any()]
    for t in present + ["All"]:
        d = sheet if t == "All" else sheet[sheet.ref_type == t]
        n, yes = len(d), int((d.is_stale == "yes").sum())
        no, unsure = int((d.is_stale == "no").sum()), int((d.is_stale == "unsure").sum())
        lo, hi = wilson(yes, n, level)
        rows.append({"ref_type": t, "n": n, "yes": yes, "no": no, "unsure": unsure,
                     "precision": yes / n if n else math.nan, "ci_low": lo, "ci_high": hi,
                     "population": int(d.stratum_population.max()) if t != "All"
                     else int(sheet.groupby("ref_type").stratum_population.max().sum())})
    out = pd.DataFrame(rows)
    # Population-weighted estimate (strata were sampled disproportionately).
    w = sheet.sampling_weight
    out.loc[out.ref_type == "All", "weighted_precision"] = \
        float((w * (sheet.is_stale == "yes")).sum() / w.sum())
    return out


def duration_summary(stale: pd.DataFrame) -> dict[str, Any]:
    d = stale.stale_duration_days
    fixed = stale[~stale.still_stale_at_head]
    return {
        "n": len(stale),
        "median_all": float(d.median()), "q1_all": float(d.quantile(0.25)),
        "q3_all": float(d.quantile(0.75)),
        "median_fixed": float(fixed.stale_duration_days.median()) if len(fixed) else math.nan,
        "q1_fixed": float(fixed.stale_duration_days.quantile(0.25)) if len(fixed) else math.nan,
        "q3_fixed": float(fixed.stale_duration_days.quantile(0.75)) if len(fixed) else math.nan,
        "n_fixed": len(fixed),
        "pct_fixed": len(fixed) / len(stale) if len(stale) else math.nan,
        "pct_still_stale": float(stale.still_stale_at_head.mean()) if len(stale) else math.nan,
        "n_same_day_fix": int((fixed.stale_duration_days < 1).sum()),
        "n_correction_flag": int(fixed.correction_message_flag.sum()),
    }


# ----------------------------------------------------------- sensitivity check
def generated_only_idents(cands: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """IDENT candidates that would fail at S if generated/bundled files were excluded."""
    excludes = cfg["drift"]["ident_grep_excludes"] + \
        [f":(exclude){g}" for g in cfg["analysis"]["generated_path_globs"]]
    rows = []
    for repo_name, group in cands[cands.ref_type == "IDENT"].groupby("repo"):
        owner, name = repo_name.split("/", 1)
        res = Resolver(repo_dir(DATA_REPOS, owner, name), excludes)
        try:
            res.set_ident_universe(set(group.ref_value))
            for r in group.itertuples():
                extra = r.ref_extra if isinstance(r.ref_extra, dict) else json.loads(r.ref_extra)
                present = res.idents_present(r.version_commit, {r.ref_value})
                ok, _, _ = res.resolve_ident(r.version_commit, r.ref_value, extra, present)
                rows.append({"candidate_id": r.candidate_id, "generated_only_at_start": not ok})
        finally:
            res.close()
    return pd.DataFrame(rows)


# ------------------------------------------------------------------- writers
def tex_escape(s: Any) -> str:
    s = str(s)
    for a, b in [("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("#", r"\#"),
                 ("_", r"\_"), ("{", r"\{"), ("}", r"\}"), ("$", r"\$")]:
        s = s.replace(a, b)
    return s


def to_booktabs(df: pd.DataFrame, path: Path, caption: str, label: str,
                align: str | None = None) -> None:
    align = align or "l" + "r" * (len(df.columns) - 1)
    lines = [r"\begin{table}[t]", r"\centering", rf"\caption{{{tex_escape(caption)}}}",
             rf"\label{{{label}}}", rf"\begin{{tabular}}{{{align}}}", r"\toprule",
             " & ".join(tex_escape(c) for c in df.columns) + r" \\", r"\midrule"]
    for i, row in enumerate(df.itertuples(index=False)):
        if i == len(df) - 1 and str(row[0]) in ("All", "Total"):
            lines.append(r"\midrule")
        lines.append(" & ".join(tex_escape(v) for v in row) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def to_markdown(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(out)


def pct(x: float) -> str:
    return "n/a" if x != x else f"{100 * x:.0f}%"


# ------------------------------------------------------------------- figures
def style_axes(ax, colors: dict[str, Any]) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(colors["grid"])
    ax.tick_params(colors=colors["text_secondary"], labelsize=9)
    ax.set_facecolor(colors["surface"])


def fig_categories(stale: pd.DataFrame, path: Path, colors: dict[str, Any]) -> None:
    ct = pd.crosstab(stale.content_category, stale.loud_or_silent)
    ct = ct.reindex(columns=["loud", "silent"], fill_value=0)
    ct = ct.loc[ct.sum(axis=1).sort_values().index]
    fig, ax = plt.subplots(figsize=(5.5, 2.8), facecolor=colors["surface"])
    labels = [CATEGORY_LABELS.get(c, c) for c in ct.index]
    left = [0] * len(ct)
    for col, color in zip(["loud", "silent"], colors["series"]):
        ax.barh(labels, ct[col], left=left, color=color, height=0.6, label=col,
                edgecolor=colors["surface"], linewidth=2)
        left = [a + b for a, b in zip(left, ct[col])]
    for y, total in enumerate(left):
        ax.text(total + 0.4, y, str(total), va="center", fontsize=9, color=colors["text"])
    ax.set_xlabel("Confirmed stale instances", fontsize=9, color=colors["text_secondary"])
    ax.xaxis.grid(True, color=colors["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    style_axes(ax, colors)
    ax.legend(frameon=False, fontsize=9, loc="lower right", labelcolor=colors["text"])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def fig_duration(stale: pd.DataFrame, path: Path, colors: dict[str, Any]) -> None:
    fig, ax = plt.subplots(figsize=(5.5, 2.8), facecolor=colors["surface"])
    groups = [("fixed by a later version", stale[~stale.still_stale_at_head]),
              ("still stale at HEAD (censored)", stale[stale.still_stale_at_head])]
    for (label, d), color in zip(groups, colors["series"]):
        x = sorted(d.stale_duration_days)
        if not x:
            continue
        y = [(i + 1) / len(x) for i in range(len(x))]
        ax.step([0] + x, [0] + y, where="post", color=color, linewidth=2,
                label=f"{label} (n={len(x)})")
    ax.set_xlabel("Days stale (cause commit to fix, or to HEAD)", fontsize=9,
                  color=colors["text_secondary"])
    ax.set_ylabel("Cumulative share", fontsize=9, color=colors["text_secondary"])
    ax.set_ylim(0, 1.02)
    ax.grid(True, color=colors["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    style_axes(ax, colors)
    ax.legend(frameon=False, fontsize=8, loc="lower right", labelcolor=colors["text"])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# ---------------------------------------------------------------------- main
def load_sheet() -> pd.DataFrame:
    sheet = pd.read_csv(DATA_PROCESSED / "coding_sheet.csv", encoding="utf-8-sig", dtype=str,
                        keep_default_na=False)
    for col in ("stale_duration_days", "sampling_weight"):
        sheet[col] = pd.to_numeric(sheet[col])
    for col in ("stratum_population", "stratum_sample"):
        sheet[col] = pd.to_numeric(sheet[col]).astype(int)
    for col in ("still_stale_at_head", "right_censored", "correction_message_flag"):
        sheet[col] = sheet[col] == "True"
    return sheet


def run_metadata(sheet: pd.DataFrame) -> dict[str, str]:
    git_v = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip()
    return {"python": platform.python_version(), "pandas": pd.__version__,
            "matplotlib": matplotlib.__version__, "git": git_v,
            "coded_by": ", ".join(sorted(set(sheet.coded_by) - {""})) or "none",
            "as_of_date": str(phase1_config()["as_of_date"])}


def main() -> int:
    cfg = phase1_config()
    acfg, level = cfg["analysis"], cfg["analysis"]["ci_level"]
    colors = acfg["colors"]
    TABLES.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})

    sheet = load_sheet()
    uncoded = int((sheet.is_stale.str.strip() == "").sum())
    unreviewed = int((sheet.human_review.str.strip() == "").sum())
    if uncoded:
        print(f"ERROR: {uncoded} rows have no is_stale code; code them before analysis.")
        return 1
    review = sheet.human_review.value_counts().to_dict()
    stale = sheet[sheet.is_stale == "yes"].copy()

    # 1. precision
    prec = precision_table(sheet, level)
    t1 = prec.assign(precision=prec.precision.map(pct),
                     **{f"{int(level * 100)}% CI": [f"{100 * a:.0f}--{100 * b:.0f}%"
                                                    for a, b in zip(prec.ci_low, prec.ci_high)]})
    t1 = t1[["ref_type", "population", "n", "yes", "no", "unsure", "precision",
             f"{int(level * 100)}% CI"]]
    t1.columns = ["Type", "Candidates", "Coded", "Stale", "Not stale", "Unsure", "Precision",
                  f"{int(level * 100)}% CI"]
    to_booktabs(t1, TABLES / "precision.tex",
                "Detector precision on the coded sample (heuristic detector; labels "
                "LLM-coded, human-verified).", "tab:precision")
    weighted = float(prec.loc[prec.ref_type == "All", "weighted_precision"].iloc[0])

    # 2. categories
    cat = stale.content_category.value_counts()
    t2 = pd.DataFrame({"Category": [CATEGORY_LABELS.get(c, c) for c in cat.index],
                       "Count": cat.values,
                       "Share": [pct(v / len(stale)) for v in cat.values]})
    t2.loc[len(t2)] = ["Total", len(stale), "100%"]
    to_booktabs(t2, TABLES / "categories.tex",
                "Content categories of confirmed stale instances.", "tab:categories")

    # 3. category x change type
    ct = pd.crosstab(stale.content_category, stale.change_type, margins=True,
                     margins_name="Total")
    order = [c for c in ["rename", "move", "deletion", "tool_switch", "version_config", "other"]
             if c in ct.columns] + ["Total"]
    ct = ct[order]
    ct.index = [CATEGORY_LABELS.get(c, c) for c in ct.index]
    t3 = ct.reset_index().rename(columns={"index": "Category"})
    t3.columns = [str(c).replace("_", " ") for c in t3.columns]
    to_booktabs(t3, TABLES / "category_by_change.tex",
                "Content category by change type (confirmed stale instances).",
                "tab:category-change")

    # 4. loud vs silent
    ls = pd.crosstab(stale.content_category, stale.loud_or_silent).reindex(
        columns=["loud", "silent"], fill_value=0)
    ls["share_silent"] = ls.silent / (ls.loud + ls.silent)
    ls = ls.sort_values("share_silent", ascending=False)
    t4 = pd.DataFrame({"Category": [CATEGORY_LABELS.get(c, c) for c in ls.index],
                       "Loud": ls.loud.values, "Silent": ls.silent.values,
                       "Silent share": ls.share_silent.map(pct).values})
    t4.loc[len(t4)] = ["Total", int(ls.loud.sum()), int(ls.silent.sum()),
                       pct(ls.silent.sum() / len(stale))]
    to_booktabs(t4, TABLES / "loud_silent.tex",
                "Loud vs. silent staleness by content category.", "tab:loud-silent")

    # 5. duration
    dur = duration_summary(stale)
    t5 = pd.DataFrame([
        ["Confirmed stale instances", str(dur["n"])],
        ["Fixed by a later version", f"{dur['n_fixed']} ({pct(dur['pct_fixed'])})"],
        ["Still stale at HEAD (right-censored)", f"{dur['n'] - dur['n_fixed']} "
                                                 f"({pct(dur['pct_still_stale'])})"],
        ["Median days stale, fixed (IQR)",
         f"{dur['median_fixed']:.1f} ({dur['q1_fixed']:.1f}--{dur['q3_fixed']:.1f})"],
        ["Median days stale, all incl. censored (IQR)",
         f"{dur['median_all']:.1f} ({dur['q1_all']:.1f}--{dur['q3_all']:.1f})"],
        ["Fixed within one day", str(dur["n_same_day_fix"])],
        ["Fix message matches correction regex (heuristic)", str(dur["n_correction_flag"])],
    ], columns=["Measure", "Value"])
    to_booktabs(t5, TABLES / "duration.tex",
                "Stale duration of confirmed instances (censored durations are lower bounds).",
                "tab:duration", align="lr")

    # 6. repos
    repos_csv = pd.read_csv(DATA_INTERIM / "repos.csv")
    cands = pd.read_json(DATA_PROCESSED / "candidates.jsonl", lines=True)
    n_repos = {"mined": len(repos_csv), "with_candidates": cands.repo.nunique(),
               "in_sample": sheet.repo.nunique(), "with_confirmed": stale.repo.nunique()}

    # 7. sensitivity: generated-only IDENT evidence
    gen = generated_only_idents(cands, cfg)
    gen_ids = set(gen[gen.generated_only_at_start].candidate_id)
    sens = sheet[sheet.candidate_id.isin(gen_ids)]
    sens_codes = sens.is_stale.value_counts().to_dict()

    # figures
    fig_categories(stale, FIGURES / "categories_loud_silent.pdf", colors)
    fig_duration(stale, FIGURES / "stale_duration_ecdf.pdf", colors)

    # summary
    meta = run_metadata(sheet)
    all_row = prec[prec.ref_type == "All"].iloc[0]
    lines = [
        "# Phase 1 (RQ1) summary", "",
        f"Generated by `python -m phase1.analyze`. As-of date {meta['as_of_date']}.", "",
        "**Provenance.** DRIFT candidates come from a heuristic detector (Stage 4). Coding "
        f"labels were proposed by an LLM ({meta['coded_by']}) and verified by the researcher "
        f"(`human_review`: {review}). Report labels as LLM-coded, human-verified.", "",
        "## Sample", "",
        f"- Repositories mined: {n_repos['mined']}; with >= 1 DRIFT candidate: "
        f"{n_repos['with_candidates']}; in the coded sample: {n_repos['in_sample']}; with >= 1 "
        f"confirmed stale instance: {n_repos['with_confirmed']}.",
        f"- DRIFT candidates: {len(cands)}; coded sample: {len(sheet)} (stratified by "
        f"reference type, <= {cfg['max_per_repo_in_sample']} per repo).", "",
        "## Detector precision", "",
        to_markdown(t1), "",
        f"Overall precision {pct(all_row.precision)} (Wilson {int(level * 100)}% CI "
        f"{pct(all_row.ci_low)}-{pct(all_row.ci_high)}); population-weighted estimate over all "
        f"{len(cands)} candidates: {pct(weighted)}.", "",
        "## Content categories (confirmed stale)", "", to_markdown(t2), "",
        "## Category x change type", "", to_markdown(t3), "",
        "## Loud vs. silent", "", to_markdown(t4), "",
        "## Stale duration", "", to_markdown(t5), "",
        "## Sensitivity: identifiers found only in generated files", "",
        f"With {', '.join(acfg['generated_path_globs'])} also excluded from identifier "
        f"lookups, {len(gen_ids)} of {int((cands.ref_type == 'IDENT').sum())} IDENT candidates "
        f"would not resolve at their version commit (i.e. would drop out as NEVER_RESOLVED). "
        f"{len(sens)} of them are in the coded sample, coded {sens_codes or '{}'}"
        + (f" (ids: {', '.join(sorted(sens.candidate_id))})" if len(sens) else "") + ". "
        "The sample was not re-drawn; this only bounds the effect of the stricter rule.", "",
        "## Outputs", "",
        "- Tables: " + ", ".join(f"`outputs/tables/{p.name}`" for p in sorted(TABLES.glob("*.tex"))),
        "- Figures: " + ", ".join(f"`outputs/figures/{p.name}`"
                                  for p in sorted(FIGURES.glob("*.pdf"))), "",
        "## Run metadata", "",
        *(f"- {k}: {v}" for k, v in meta.items()), "",
    ]
    if unreviewed:
        lines.insert(4, f"**Warning:** {unreviewed} rows have no `human_review` yet.\n")
    (OUTPUTS / "phase1_summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"precision: {pct(all_row.precision)} ({int(all_row.yes)}/{int(all_row.n)}), "
          f"CI {pct(all_row.ci_low)}-{pct(all_row.ci_high)}; weighted {pct(weighted)}")
    print(t1.to_string(index=False))
    print(f"confirmed stale: {len(stale)}; categories: {cat.to_dict()}")
    print(f"silent share: {pct(ls.silent.sum() / len(stale))}; fixed: {pct(dur['pct_fixed'])}; "
          f"median days (fixed): {dur['median_fixed']:.1f}")
    print(f"repos: {n_repos}; generated-only IDENT candidates: {len(gen_ids)} "
          f"(in sample: {len(sens)}, codes {sens_codes})")
    if unreviewed:
        print(f"WARNING: {unreviewed} rows lack human_review.")
    print(f"wrote {OUTPUTS / 'phase1_summary.md'}, {len(list(TABLES.glob('*.tex')))} tables, "
          f"{len(list(FIGURES.glob('*.pdf')))} figures")
    return 0


if __name__ == "__main__":
    sys.exit(main())

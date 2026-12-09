"""Stage G: task-level paired analysis of the Phase 2 runs (RQ2-RQ4).

Unit of analysis = task. Per task and condition, an outcome is averaged over the seeds run;
comparisons are paired differences of those task means (condition minus reference) over
the tasks present in both. Per comparison: mean difference, percentile bootstrap CI
(resampling tasks, seeded), Wilcoxon signed-rank p (zeros dropped), Holm-adjusted p within
a family (one reference x one outcome).

Inputs: phase2/results/results.csv (harness verdicts, cost) and detectors.csv (behaviour
columns; HEURISTIC until the researcher's labels validate them). Calibration seed excluded.
Only complete (condition, seed) cells are used: every final task has a verdict.

Usage: python -m phase2.analyze
Outputs: outputs/tables/phase2_*.tex, outputs/figures/phase2_*.pdf, outputs/phase2_summary.md
"""
from __future__ import annotations

import math
import platform
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import pandas as pd
import scipy
from scipy import stats

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from phase1.analyze import style_axes, tex_escape, to_markdown, wilson  # noqa: E402
from phase1.config import OUTPUTS, ROOT, phase1_config, phase2_config  # noqa: E402

RESULTS = ROOT / "phase2" / "results"
TABLES, FIGURES = OUTPUTS / "tables", OUTPUTS / "figures"
LABELS = {"none": "No file", "accurate": "Accurate file",
          "stale_structure": "Stale: structure", "stale_impl_api": "Stale: impl./API",
          "stale_conventions": "Stale: conventions", "stale_irrelevant": "Stale: irrelevant",
          "stale_testing": "Stale: testing"}


# ------------------------------------------------------------------ statistics
def holm(pvals: list[float]) -> list[float]:
    """Holm step-down adjusted p-values, in input order. NaNs are kept and not counted."""
    idx = [i for i, p in enumerate(pvals) if not math.isnan(p)]
    order = sorted(idx, key=lambda i: pvals[i])
    m, out, running = len(order), list(pvals), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        out[i] = running
    return out


def task_means(df: pd.DataFrame, condition: str, outcome: str) -> pd.Series:
    d = df[df.condition == condition]
    return d.groupby("instance_id")[outcome].mean().astype(float)


def paired_diffs(df: pd.DataFrame, cond: str, ref: str, outcome: str,
                 ref_outcome: str | None = None) -> pd.Series:
    """Per-task mean(cond) - mean(ref) over tasks present in both."""
    a = task_means(df, cond, outcome)
    b = task_means(df, ref, ref_outcome or outcome)
    a, b = a.align(b, join="inner")
    keep = a.notna() & b.notna()
    return (a[keep] - b[keep]).sort_index()


def wilcoxon_p(d: pd.Series) -> float:
    """Two-sided Wilcoxon signed-rank p on paired differences; zero differences dropped
    (scipy zero_method='wilcox'). All-zero differences -> 1.0 (no evidence of a shift)."""
    if len(d) == 0:
        return math.nan
    if (d == 0).all():
        return 1.0
    return float(stats.wilcoxon(d.to_numpy(), zero_method="wilcox",
                                alternative="two-sided").pvalue)


def bootstrap_ci(d: pd.Series, n_boot: int, level: float, seed: int) -> tuple[float, float]:
    """Percentile bootstrap CI for the mean, resampling tasks with replacement."""
    x = d.to_numpy(dtype=float)
    if len(x) == 0:
        return (math.nan, math.nan)
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
    alpha = (1 - level) / 2
    lo, hi = np.quantile(means, [alpha, 1 - alpha])
    return (float(lo), float(hi))


def complete_cells(df: pd.DataFrame, n_tasks: int) -> tuple[pd.DataFrame, list[tuple]]:
    """Keep (condition, seed) cells that have a verdict for all n_tasks tasks."""
    sizes = df.groupby(["condition", "seed"]).instance_id.nunique()
    ok = sizes[sizes == n_tasks].index
    dropped = [(c, s, int(n)) for (c, s), n in sizes.items() if n != n_tasks]
    keep = df.set_index(["condition", "seed"]).index.isin(ok)
    return df[keep].copy(), sorted(dropped)


# ------------------------------------------------------------------- loading
def load_runs(cfg: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    res = pd.read_csv(RESULTS / "results.csv")
    res = res[res.seed != cfg["calibration_seed"]]
    info: dict[str, Any] = {"rows": len(res)}
    ok = (res.status == "done") & res.resolved.notna()
    info["excluded_no_verdict"] = int((~ok).sum())
    res = res[ok].copy()
    res["resolved"] = res.resolved.astype(str).str.lower().eq("true").astype(float)
    res["tokens"] = res.input_tokens + res.output_tokens
    det = pd.read_csv(RESULTS / "detectors.csv")
    det = det.drop(columns=[c for c in ("n_steps", "context_file_edited") if c in det])
    df = res.merge(det, on=["instance_id", "condition", "seed"], how="left", validate="1:1")
    df, info["dropped_cells"] = complete_cells(df, cfg["n_final_tasks"])
    info["seeds"] = df.groupby("condition").seed.apply(lambda s: sorted(set(s))).to_dict()
    missing_det = df.followed_stale.isna() & df.condition.str.startswith("stale_")
    info["stale_runs_without_detectors"] = int(missing_det.sum())
    return df, info


def as_float(s: pd.Series) -> pd.Series:
    """Bool-ish detector column (True/False/NaN, possibly read as object) -> 1.0/0.0/NaN."""
    return s.map(lambda v: math.nan if pd.isna(v) else float(str(v).lower() in ("true", "1",
                                                                                "1.0")))


# ---------------------------------------------------------------- comparisons
def compare(df: pd.DataFrame, pairs: list[tuple[str, str]], outcome: str, acfg: dict[str, Any],
            seed: int, ref_outcome: dict[str, str] | None = None) -> pd.DataFrame:
    """One family: paired comparisons for one outcome, Holm-adjusted together."""
    rows = []
    for cond, ref in pairs:
        ro = (ref_outcome or {}).get(cond)
        d = paired_diffs(df, cond, ref, outcome, ro)
        lo, hi = bootstrap_ci(d, acfg["n_boot"], acfg["ci_level"], seed)
        rows.append({"condition": cond, "reference": ref, "outcome": outcome,
                     "n_tasks": len(d), "mean_diff": float(d.mean()) if len(d) else math.nan,
                     "ci_low": lo, "ci_high": hi, "n_pos": int((d > 0).sum()),
                     "n_neg": int((d < 0).sum()), "n_zero": int((d == 0).sum()),
                     "p": wilcoxon_p(d),
                     "ref_mean": float(task_means(df, ref, ro or outcome).mean())})
    out = pd.DataFrame(rows)
    if len(out):
        out["p_holm"] = holm(out.p.tolist())
    return out


def all_comparisons(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    acfg, conds = cfg["analysis"], [c for c in cfg["conditions"] if c in set(df.condition)]
    stale = [c for c in conds if c.startswith("stale_")]
    frames = []
    for ref in acfg["references"]:
        if ref not in conds:
            continue
        # vs accurate: the stale files (one fact differs); vs none: every file condition
        targets = stale if ref == "accurate" else [c for c in conds if c != ref]
        for outcome in acfg["outcomes"]:
            frames.append(compare(df, [(c, ref) for c in targets], outcome, acfg, cfg["seed"]))
    ctl = acfg["followed_control"]
    pairs = [(c, ctl) for c in stale if f"baseline_{c}" in df and ctl in conds]
    if pairs:
        fdf = df.copy()
        fdf["followed_stale"] = as_float(fdf.followed_stale)
        for c, _ in pairs:
            fdf[f"baseline_{c}"] = as_float(fdf[f"baseline_{c}"])
        frames.append(compare(fdf, pairs, "followed_stale", acfg, cfg["seed"],
                              {c: f"baseline_{c}" for c, _ in pairs}))
    return pd.concat(frames, ignore_index=True)


def condition_summary(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    acfg, rows = cfg["analysis"], []
    for c in [c for c in cfg["conditions"] if c in set(df.condition)]:
        d = df[df.condition == c]
        tm = task_means(df, c, "resolved")
        lo, hi = bootstrap_ci(tm, acfg["n_boot"], acfg["ci_level"], cfg["seed"])
        rows.append({"condition": c, "seeds": len(set(d.seed)), "runs": len(d),
                     "resolved": int(d.resolved.sum()), "rate": float(tm.mean()),
                     "ci_low": lo, "ci_high": hi,
                     "tokens_median": float(d.tokens.median()),
                     "steps_median": float(d.steps.median()),
                     "active_min_median": float(d.active_time_s.median()) / 60,
                     "token_limit": int((d.exit_status == "TokenLimitExceeded").sum())})
    return pd.DataFrame(rows)


def behaviour_summary(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """Run-level detector rates per stale condition (HEURISTIC). Conditional rates use the
    runs where the event can happen (verified_first/stale_error among followed runs,
    recovered among runs with a stale error)."""
    level, rows = cfg["analysis"]["ci_level"], []
    ctl = cfg["analysis"]["followed_control"]
    for c in [c for c in cfg["conditions"] if c.startswith("stale_") and c in set(df.condition)]:
        d = df[df.condition == c]
        f = as_float(d.followed_stale)
        row = {"condition": c, "runs": int(f.notna().sum()), "followed": int(f.sum())}
        base = f"baseline_{c}"
        cd = df[df.condition == ctl]
        row["control_runs"] = int(as_float(cd[base]).notna().sum()) if base in df else 0
        row["control_hits"] = int(as_float(cd[base]).sum()) if base in df else 0
        for col in ("verified_first", "stale_error", "recovered", "mentioned_stale", "flagged",
                    "flagged_final"):
            v = as_float(d[col]).dropna()
            row[f"{col}_k"], row[f"{col}_n"] = int(v.sum()), len(v)
        lo, hi = wilson(row["followed"], row["runs"], level)
        row["followed_ci"] = (lo, hi)
        rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------- writers
def fmt_p(p: float) -> str:
    return "n/a" if p != p else ("<0.001" if p < 0.001 else f"{p:.3f}")


def fmt_ci(lo: float, hi: float, scale: float = 1.0, nd: int = 0) -> str:
    return "n/a" if lo != lo else f"[{lo * scale:+.{nd}f}, {hi * scale:+.{nd}f}]"


def frac(k: int, n: int) -> str:
    return "n/a" if n == 0 else f"{k}/{n} ({100 * k / n:.0f}%)"


def booktabs(df: pd.DataFrame, path: Path, caption: str, label: str,
             align: str | None = None) -> None:
    align = align or "l" + "r" * (len(df.columns) - 1)
    lines = [r"\begin{table}[t]", r"\centering", r"\small", rf"\caption{{{tex_escape(caption)}}}",
             rf"\label{{{label}}}", rf"\begin{{tabular}}{{{align}}}", r"\toprule",
             " & ".join(tex_escape(c) for c in df.columns) + r" \\", r"\midrule"]
    lines += [" & ".join(tex_escape(v) for v in row) + r" \\"
              for row in df.itertuples(index=False)]
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def table_conditions(cs: pd.DataFrame, level: float) -> pd.DataFrame:
    return pd.DataFrame({
        "Condition": cs.condition.map(LABELS),
        "Seeds": cs.seeds, "Runs": cs.runs, "Resolved": cs.resolved,
        "Rate": [f"{100 * r:.1f}%" for r in cs.rate],
        f"{int(level * 100)}% CI": [f"{100 * a:.1f}--{100 * b:.1f}%"
                                    for a, b in zip(cs.ci_low, cs.ci_high)],
        "Token cap hit": cs.token_limit,
        "Median tokens (k)": [f"{t / 1000:.0f}" for t in cs.tokens_median],
        "Median steps": [f"{s:.0f}" for s in cs.steps_median],
        "Median active min": [f"{m:.1f}" for m in cs.active_min_median]})


def table_resolve(cmp: pd.DataFrame, level: float) -> pd.DataFrame:
    r = cmp[cmp.outcome == "resolved"]
    return pd.DataFrame({
        "Comparison": [f"{LABELS[c]} vs {LABELS[f].lower()}" for c, f in
                       zip(r.condition, r.reference)],
        "Tasks": r.n_tasks,
        "Diff (pp)": [f"{100 * m:+.1f}" for m in r.mean_diff],
        f"{int(level * 100)}% CI": [fmt_ci(a, b, 100, 1) for a, b in zip(r.ci_low, r.ci_high)],
        "Up/down/tied": [f"{a}/{b}/{z}" for a, b, z in zip(r.n_pos, r.n_neg, r.n_zero)],
        "p": r.p.map(fmt_p), "p (Holm)": r.p_holm.map(fmt_p)})


def table_cost(cmp: pd.DataFrame, ref: str) -> pd.DataFrame:
    cols: dict[str, Any] = {}
    spec = [("tokens", "Tokens (k)", 1 / 1000, 0), ("steps", "Steps", 1, 1),
            ("active_time_s", "Active min", 1 / 60, 1)]
    for outcome, name, scale, nd in spec:
        r = cmp[(cmp.outcome == outcome) & (cmp.reference == ref)].reset_index(drop=True)
        if not len(r):
            continue
        cols.setdefault("Condition", r.condition.map(LABELS))
        cols[f"{name} diff"] = [f"{m * scale:+.{nd}f} {fmt_ci(a, b, scale, nd)}"
                                for m, a, b in zip(r.mean_diff, r.ci_low, r.ci_high)]
        cols[f"{name} p (Holm)"] = r.p_holm.map(fmt_p)
    return pd.DataFrame(cols)


def table_behaviour(bs: pd.DataFrame, cmp: pd.DataFrame, level: float) -> pd.DataFrame:
    f = cmp[cmp.outcome == "followed_stale"].set_index("condition")
    rows = []
    for r in bs.itertuples(index=False):
        has = r.condition in f.index
        rows.append({
            "Condition": LABELS[r.condition],
            "Followed": frac(r.followed, r.runs),
            "Control": frac(r.control_hits, r.control_runs),
            "Diff (pp)": f"{100 * f.loc[r.condition, 'mean_diff']:+.1f}" if has else "n/a",
            f"{int(level * 100)}% CI": fmt_ci(f.loc[r.condition, "ci_low"],
                                              f.loc[r.condition, "ci_high"], 100, 1)
            if has else "n/a",
            "p (Holm)": fmt_p(f.loc[r.condition, "p_holm"]) if has else "n/a",
            "Verified first": frac(r.verified_first_k, r.verified_first_n),
            "Error": frac(r.stale_error_k, r.stale_error_n),
            "Recovered": frac(r.recovered_k, r.recovered_n),
            "Flagged": frac(r.flagged_k, r.flagged_n)})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------- figures
def fig_resolve(cs: pd.DataFrame, path: Path, colors: dict[str, Any], level: float) -> None:
    fig, ax = plt.subplots(figsize=(5.5, 2.9), facecolor=colors["surface"])
    y = list(range(len(cs)))[::-1]
    c = colors["series"][0]
    ax.hlines(y, 100 * cs.ci_low, 100 * cs.ci_high, color=c, linewidth=2)
    ax.plot(100 * cs.rate, y, "o", color=c, markersize=8,
            markeredgecolor=colors["surface"], markeredgewidth=2)
    for yi, r in zip(y, cs.rate):
        ax.text(101.5, yi, f"{100 * r:.0f}%", va="center", fontsize=9, color=colors["text"])
    ax.set_yticks(y, cs.condition.map(LABELS))
    ax.set_xlim(min(50, float(100 * cs.ci_low.min()) - 5), 108)
    ax.set_xlabel(f"Resolve rate, task mean over seeds ({int(level * 100)}% bootstrap CI)",
                  fontsize=9, color=colors["text_secondary"])
    ax.xaxis.grid(True, color=colors["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    style_axes(ax, colors)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def fig_paired(cmp: pd.DataFrame, ref: str, path: Path, colors: dict[str, Any]) -> None:
    """Small multiples (own x-axis each): resolve and token differences vs one reference."""
    panels = [("resolved", "Resolve rate diff (pp)", 100),
              ("tokens", "Token diff (thousands)", 1 / 1000)]
    sub = cmp[cmp.reference == ref]
    conds = list(dict.fromkeys(sub.condition))
    fig, axes = plt.subplots(1, 2, figsize=(6.5, 0.45 * len(conds) + 1.2), sharey=True,
                             facecolor=colors["surface"])
    y = list(range(len(conds)))[::-1]
    c = colors["series"][0]
    for ax, (outcome, title, scale) in zip(axes, panels):
        r = sub[sub.outcome == outcome].set_index("condition").loc[conds]
        ax.axvline(0, color=colors["text_secondary"], linewidth=1)
        ax.hlines(y, scale * r.ci_low, scale * r.ci_high, color=c, linewidth=2)
        ax.plot(scale * r.mean_diff, y, "o", color=c, markersize=8,
                markeredgecolor=colors["surface"], markeredgewidth=2)
        ax.set_xlabel(title, fontsize=9, color=colors["text_secondary"])
        ax.xaxis.grid(True, color=colors["grid"], linewidth=0.6)
        ax.set_axisbelow(True)
        style_axes(ax, colors)
    axes[0].set_yticks(y, [LABELS[x] for x in conds])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# ---------------------------------------------------------------------- main
def label_status() -> str:
    p = RESULTS / "detector_labels.csv"
    if not p.exists():
        return "no detector labels yet (all behaviour columns are unvalidated heuristics)"
    lab = pd.read_csv(p, dtype=str, keep_default_na=False)
    human = [c for c in lab.columns if c.endswith("_human")]
    filled = int((lab[human] != "").any(axis=1).sum()) if human else 0
    return (f"{filled}/{len(lab)} review cards labelled by the researcher; behaviour columns "
            "remain heuristic until validate_detectors agreement is reported")


def main() -> int:
    cfg = phase2_config()
    acfg, level = cfg["analysis"], cfg["analysis"]["ci_level"]
    colors = phase1_config()["analysis"]["colors"]
    TABLES.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})

    df, info = load_runs(cfg)
    if info["stale_runs_without_detectors"]:
        print(f"ERROR: {info['stale_runs_without_detectors']} stale runs have no detector row; "
              "run python -m phase2.detectors first.")
        return 1
    cs = condition_summary(df, cfg)
    cmp = all_comparisons(df, cfg)
    bs = behaviour_summary(df, cfg)
    cmp.to_csv(RESULTS / "comparisons.csv", index=False)

    t_cond, t_res = table_conditions(cs, level), table_resolve(cmp, level)
    t_cost = {ref: table_cost(cmp, ref) for ref in acfg["references"]}
    t_beh = table_behaviour(bs, cmp, level)
    ci = f"{int(level * 100)}%"
    booktabs(t_cond, TABLES / "phase2_conditions.tex",
             f"Outcomes per condition (40 tasks). Rate = mean over tasks of the per-task "
             f"resolve share across seeds; {ci} percentile bootstrap CI resampling tasks.",
             "tab:p2-conditions")
    booktabs(t_res, TABLES / "phase2_resolve.tex",
             "Paired resolve-rate differences (condition minus reference; per-task means over "
             "seeds). Wilcoxon signed-rank p, Holm-adjusted within each reference.",
             "tab:p2-resolve")
    for ref, t in t_cost.items():
        booktabs(t, TABLES / f"phase2_cost_vs_{ref}.tex",
                 f"Paired cost differences vs {LABELS[ref].lower()} (mean per-task difference, "
                 f"{ci} bootstrap CI; Holm within each outcome).", f"tab:p2-cost-{ref}")
    booktabs(t_beh, TABLES / "phase2_behaviour.tex",
             "Agent behaviour toward the stale fact (heuristic detectors). Followed = the stale "
             f"value typed in a command; Control = the same value typed in "
             f"{LABELS[acfg['followed_control']].lower()} runs of the same tasks. Verified "
             "first and Error are among followed runs, Recovered among runs with an error.",
             "tab:p2-behaviour")
    fig_resolve(cs, FIGURES / "phase2_resolve_by_condition.pdf", colors, level)
    for ref in acfg["references"]:
        if (cmp.reference == ref).any():
            fig_paired(cmp[cmp.outcome.isin(["resolved", "tokens"])], ref,
                       FIGURES / f"phase2_paired_vs_{ref}.pdf", colors)

    # stale_testing (and any condition with follow-through): resolve by whether followed
    st = df[df.condition.str.startswith("stale_")].assign(f=lambda d: as_float(d.followed_stale))
    by_follow = st[st.f == 1].groupby("condition").resolved.agg(["sum", "count"])

    meta = {"python": platform.python_version(), "pandas": pd.__version__,
            "numpy": np.__version__, "scipy": scipy.__version__,
            "matplotlib": matplotlib.__version__}
    lines = ["# Phase 2 summary (generated by `python -m phase2.analyze`)", "",
             f"- Seeds per condition: " + "; ".join(f"{k} {v}" for k, v in info["seeds"].items()),
             f"- Incomplete (condition, seed, tasks) cells left out: {info['dropped_cells'] or 'none'}",
             f"- Runs without a harness verdict (excluded): {info['excluded_no_verdict']}",
             f"- Bootstrap: {acfg['n_boot']} task resamples, seed {cfg['seed']}, {ci} percentile CI",
             f"- Detectors: {label_status()}",
             "- Versions: " + ", ".join(f"{k} {v}" for k, v in meta.items()), "",
             "## Outcomes per condition", "", to_markdown(t_cond), "",
             "## Paired resolve-rate differences", "", to_markdown(t_res), ""]
    for ref, t in t_cost.items():
        lines += [f"## Paired cost differences vs {LABELS[ref].lower()}", "", to_markdown(t), ""]
    lines += ["## Behaviour toward the stale fact (heuristic)", "", to_markdown(t_beh), ""]
    if len(by_follow):
        lines += ["Resolve rate in runs that followed the stale value (descriptive; following "
                  "is not randomised): " + "; ".join(
                      f"{LABELS[c]} {frac(int(r['sum']), int(r['count']))}"
                      for c, r in by_follow.iterrows()), ""]
    (OUTPUTS / "phase2_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

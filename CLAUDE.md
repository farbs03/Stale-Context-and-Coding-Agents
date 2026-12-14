# Stale Context Files & Coding Agents — Course Research Project

Empirical study of how outdated repository context files (CLAUDE.md / AGENTS.md)
affect AI coding agents. Two phases:

- **Phase 1 (RQ1):** Mine real GitHub repositories to find and categorize real-world
  staleness in context files. Produces the staleness taxonomy. Plan: `PLAN_phase1.md`.
- **Phase 2 (RQ2–RQ4):** Inject historically grounded stale facts into otherwise accurate
  context files and run a coding agent (mini-swe-agent) on SWE-bench Verified tasks.
  Plan: `PLAN_phase2.md`.

## Repository layout

```
CLAUDE.md, PLAN_phase1.md, PLAN_phase2.md
config.yaml              # all thresholds, sizes, seeds, model settings
requirements.txt         # pinned versions
phase1/                  # mining pipeline (python -m phase1.<stage>)
phase2/                  # experiment pipeline (python -m phase2.<stage>)
tests/                   # pytest; required for parsers and detectors
data/raw/                # immutable inputs (API responses, downloads)
data/interim/            # derived, reproducible from scripts
data/processed/          # final datasets, coding sheets
data/repos/              # git clones (gitignored)
outputs/tables/, outputs/figures/   # report-ready artifacts (LaTeX tables, PDFs)
DECISIONS.md             # deviations from the plans, one line each
```

## Phase 1 commands

Use the venv: `.venv/Scripts/python` (Python 3.11). `GITHUB_TOKEN` is read from the
environment or `.env`.

```
python -m phase1.check_env      # Stage 0: token + git version
python -m phase1.discover       # Stage 1: code-search sample -> data/interim/repos.csv
python -m phase1.clone [--benchmark]  # Stage 2a: bare full clones -> data/repos/
python -m phase1.history        # Stage 2b: context-file versions -> data/interim/versions.jsonl
python -m phase1.extract [--sample 20]  # Stage 3: references -> data/interim/references.jsonl
python -m phase1.drift          # Stage 4: DRIFT candidates -> data/processed/candidates.jsonl
python -m phase1.sample [--verify]  # Stage 5: coding_sheet.csv + coding_cards/; --verify checks permalinks
python -m phase1.apply_codes    # merge data/processed/llm_codes.csv into the sheet (skips reviewed/hand-coded rows)
python -m phase1.analyze        # Stage 6: outputs/tables/*.tex, outputs/figures/*.pdf, outputs/phase1_summary.md
python -m pytest -q tests       # run before committing
```

## Phase 2 commands

Data-prep stages run in the Windows `.venv`; agent runs and the SWE-bench harness run in
WSL2 Ubuntu (Docker Desktop with WSL integration). Pins: `requirements.txt` +
`requirements-phase2.txt`. Model: vLLM on the cluster, run as a chain of ~4 h Slurm
standby jobs that restart (possibly on a new node) every ~4 h. The laptop reaches it through
the watcher `phase2/cluster/stale_tunnel.sh` (run in WSL with `bash`; `CLUSTER_LOGIN` and
`VLLM_API_KEY` in `.env`; `login` once interactively, then `watch`). Runs wait out restarts
(`phase2/endpoint.py`). Handoffs: `phase2/cluster/CLUSTER_SETUP.md` (cluster side, done),
`phase2/cluster/LAPTOP_HANDOFF.md` (laptop side). Never modify Slurm jobs or `~/.stale-p2/`
on the cluster from here. `phase2/cluster/vllm_serve.sbatch` is the original single-job
template; the running chain differs (see LAPTOP_HANDOFF.md, `config.yaml` model.server).
WSL venv: `~/.venvs/stale-p2/bin/python` (created with uv, Python 3.11).

```
python -m phase2.tasks            # Stage B: dataset snapshot -> phase2/data/tasks.csv (Windows venv)
python -m phase2.corpus_profile   # shape of Phase 1 context files -> phase2/data/corpus_profile.json
python -m phase2.validate_context <group> [--update-lines]   # Stage C: facts resolve at every base_commit, leakage, coverage
python -m phase2.check_env [--skip-endpoint]   # Stage A checks + versions -> phase2/results/env.json (WSL)
python -m phase2.run --instances <ids|@file> --conditions <c,...> --seeds <s,...>   # agent runs -> phase2/runs/ (WSL)
python -m phase2.evaluate [--conditions c,...] [--seeds s,...]   # harness verdicts -> runs/*/eval.json, phase2/results/results.csv (WSL)
python -m phase2.inject [--groups g,...]   # Stage D: stale variants -> phase2/data/variants/ + manifest.jsonl (Windows venv)
python -m phase2.inject_testing   # Stage D addendum: stale_testing variants (appends to manifest.jsonl)
python -m phase2.select_tasks     # final <=40 tasks -> phase2/data/final_ids.txt, final_tasks.csv (Windows venv)
python -m phase2.detectors         # Stage F (heuristic): per-run behaviour columns -> phase2/results/detectors.csv
python -m phase2.validate_detectors [--n 30]   # Stage F: review cards -> phase2/results/detector_cards/ + detector_labels.csv (never overwrites labels)
python -m phase2.validate_detectors --blind     # cards without detector output -> detector_cards_blind/ (for the blind LLM labeller -> detector_labels_llm.csv)
python -m phase2.validate_detectors --review [--spot 5]   # cards for the author to check (LLM vs detector disagreements + seeded spot checks) -> detector_review.csv
python -m phase2.validate_detectors --agreement   # detector vs reference (author label if given, else LLM) -> detector_agreement.csv, outputs/tables/phase2_detector_agreement.tex
tar -xzf phase2/data/runs_archive.tar.gz   # restores phase2/runs/ (traj/meta/eval/patch, 919 runs; API key redacted) for detectors/command_use
python -m phase2.command_use       # heuristic: runs typing runtests.py / test_sqlite / AGENTS.md -> phase2/results/command_use.csv
python -m phase2.analyze           # Stage G: paired task-level stats -> outputs/tables/phase2_*.tex, outputs/figures/phase2_*.pdf, outputs/phase2_summary.md, phase2/results/comparisons.csv (run detectors first)
bash phase2/jobs.sh watcher|pilot|main <seeds>|run <name> <args>|status   # long jobs, detached inside WSL; logs/<name>.log
```

Long jobs (tunnel watcher, agent batches) must run detached via `phase2/jobs.sh`, not as
Claude Code background shells: those were killed under memory pressure on 2026-12-06. WSL is
capped at 10 GB (`%USERPROFILE%\.wslconfig`).

```
```

API responses are cached gzipped under `data/raw/<namespace>/` (`phase1/github_api.py`);
`data/raw/commits/` is gitignored because it holds commit-author emails.

## How to work

- Implement the plans **stage by stage**. After each stage: run its acceptance checks,
  print a short summary of results, and make a git commit.
- **Stop at every `HUMAN CHECKPOINT`** in the plans and wait for the user. Do not proceed
  past one on your own.
- When unsure how an external API or tool behaves (GitHub API, git, mini-swe-agent,
  SWE-bench harness, vLLM), check its documentation or `--help` instead of assuming.
  Note any deviation from the plan in `DECISIONS.md` with a one-line rationale.

## Non-negotiable rules

1. **Never fabricate or simulate data, results, or API responses.** If a step fails,
   report the failure. Never silently substitute synthetic or placeholder data.
2. **Coding columns are LLM-coded, human-verified** (researcher's decision, see
   `DECISIONS.md`). Claude may pre-fill `is_stale`, `content_category`, `change_type`,
   `loud_or_silent`, `coder_notes` from the card evidence, and must set `coded_by` to the
   model id on every row it codes. `human_review` holds the researcher's verdict (`ok` /
   `changed`): Claude never fills it on its own judgment, only to record verdicts the
   researcher states explicitly (logged in `DECISIONS.md`), and never presents unreviewed
   codes as human judgments.
3. **Reproducibility:** all parameters live in `config.yaml`; fixed random seeds; pinned
   dependency versions; record tool and model versions in run metadata. `data/raw/` is
   never modified after download.
4. **Secrets:** read tokens and API keys from environment variables only. Never print or
   commit them. `.env` is gitignored.
5. **Rate limits and cost:** cache every API response; back off on rate-limit errors.
   No paid model API calls unless `config.yaml` explicitly enables them.
6. **Heuristics are labeled as heuristics.** Any detector or classifier output that a
   human has not validated is named and documented as heuristic.

## Code conventions

- Python 3.11+, type hints, small single-purpose modules, CLI entry points.
- Use `subprocess` calls to the `git` CLI (not a git library) for history operations.
- Large artifacts (clones, Docker images, model weights) are gitignored.

## Keep this file accurate

This project studies stale context files. If the layout, commands, or conventions change,
update this file in the same commit.

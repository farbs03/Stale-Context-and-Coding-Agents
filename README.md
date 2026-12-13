# Stale Context Files and Coding Agents

Course project (CS 593-ASE) studying what happens when a
repository's agent context file (CLAUDE.md / AGENTS.md) goes out of date.

- **Phase 1 (RQ1):** mine the history of context files in 150 GitHub repositories, flag
  references that stopped resolving while the file stayed the same, and code a sample of 100
  into a staleness taxonomy.
- **Phase 2 (RQ2-RQ4):** inject one historically grounded stale fact into otherwise accurate
  AGENTS.md files and run mini-swe-agent (Qwen3.6-27B-FP8 served by vLLM) on 40 SWE-bench
  Verified Django tasks: 7 conditions x 3 seeds = 840 runs, scored with the SWE-bench harness,
  plus heuristic behavior detectors over the trajectories.

Research questions:

1. What kinds of staleness occur in real context files, and how common is each?
2. How much does a stale file change resolve rate, tokens, time and steps compared with no
   file and with an accurate file?
3. Which kinds of staleness hurt most?
4. Do agents follow, verify, recover from, or flag stale instructions?

Every deviation from the original plans (`PLAN_phase1.md`, `PLAN_phase2.md`) is logged, one
line each, in `DECISIONS.md`.

## Layout

```
config.yaml                 all thresholds, sample sizes, seeds, model and analysis settings
phase1/                     mining pipeline        (python -m phase1.<stage>)
phase2/                     experiment pipeline    (python -m phase2.<stage>)
phase2/cluster/             vLLM serving scripts and setup notes for the Slurm cluster
tests/                      pytest suite
data/raw/                   cached GitHub API responses (gzipped; commit responses are not committed)
data/interim/, data/processed/   Phase 1 derived data, coding sheet and coding cards
phase2/data/                task list, validated AGENTS.md files + fact lists, stale variants
                            (variants/ + manifest.jsonl), runs_archive.tar.gz
phase2/results/             results.csv (harness verdicts, cost), detectors.csv, command_use.csv,
                            comparisons.csv, detector review cards and labels
outputs/tables/, outputs/figures/, outputs/phase*_summary.md   report-ready artifacts
```

## Setup

Phase 1, the Phase 2 data-preparation stages and the analysis run on Windows (or any OS) with
Python 3.11:

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt        # .venv/bin/pip on Linux/macOS
.venv/Scripts/python -m pytest -q tests
```

Phase 2 agent runs and the SWE-bench harness run under Linux (we used WSL2 Ubuntu with Docker
Desktop) in a second environment with `requirements-phase2.txt`. The model is served by vLLM
on a GPU node; `phase2/cluster/CLUSTER_SETUP.md` and `phase2/cluster/LAPTOP_HANDOFF.md`
describe the serving side and the SSH tunnel. Secrets come from environment variables or a
gitignored `.env`: `GITHUB_TOKEN` (Phase 1), `VLLM_API_KEY` and `CLUSTER_LOGIN` (Phase 2).

## Reproducing the analysis (no GPU needed)

The committed CSVs are enough to rebuild every table, figure and number in the report:

```
python -m phase1.analyze      # Phase 1 tables/figures -> outputs/, outputs/phase1_summary.md
python -m phase2.analyze      # Phase 2 paired stats -> outputs/tables/phase2_*.tex,
                              # outputs/figures/phase2_*.pdf, outputs/phase2_summary.md,
                              # phase2/results/comparisons.csv
```

To re-derive the behavior columns from the raw trajectories, unpack the run archive first. It
holds `traj.json`, `meta.json`, `eval.json` and `patch.diff` for all 840 study runs and the 79
calibration runs, with the API key in each trajectory's model config replaced by
`<redacted>`:

```
tar -xzf phase2/data/runs_archive.tar.gz       # recreates phase2/runs/<condition>/s<seed>/<instance>/
python -m phase2.detectors                     # -> phase2/results/detectors.csv
python -m phase2.command_use                   # -> phase2/results/command_use.csv
python -m phase2.analyze
```

The detectors are heuristics. `python -m phase2.validate_detectors` writes 30 review cards
(seeded, stratified sample) and a label sheet for checking them by hand; it never overwrites
labels that are already filled in.

## Re-running the pipelines

Phase 1 (needs `GITHUB_TOKEN`; clones go to `data/repos/`, which is gitignored):

```
python -m phase1.check_env
python -m phase1.discover       # code-search sample -> data/interim/repos.csv
python -m phase1.clone          # bare full clones
python -m phase1.history        # context-file versions
python -m phase1.extract        # references per version
python -m phase1.drift          # DRIFT candidates -> data/processed/candidates.jsonl
python -m phase1.sample         # coding sheet + coding cards
python -m phase1.apply_codes    # merge LLM-proposed codes (rows already reviewed are kept)
python -m phase1.analyze
```

GitHub code search results change over time, so `discover` will not return the same files
today; the cached responses under `data/raw/` reproduce the original sample.

Phase 2 (data prep on Windows, runs and harness in WSL):

```
python -m phase2.tasks                          # dataset snapshot -> phase2/data/tasks.csv
python -m phase2.corpus_profile                 # shape of Phase 1 context files
python -m phase2.validate_context <group>       # every fact resolves at every base commit
python -m phase2.inject                         # stale variants + manifest.jsonl
python -m phase2.inject_testing                 # stale_testing variants
python -m phase2.select_tasks                   # final 40 tasks
python -m phase2.check_env                      # (WSL) versions and endpoint check
python -m phase2.run --instances @phase2/data/final_ids.txt --conditions <c,...> --seeds 0,1,2   # (WSL)
python -m phase2.evaluate                       # (WSL) harness verdicts -> results.csv
python -m phase2.detectors
python -m phase2.analyze
```

Long batches should run detached through `bash phase2/jobs.sh` (see `CLAUDE.md` for its
subcommands). Pinned versions: mini-swe-agent 2.4.6, swebench 5.0.2, model
`Qwen/Qwen3.6-27B-FP8` at revision `a56219b8202864dc6d3e565be5ff1eea01f54cb4`, thinking off,
temperature 0.7, top-p 0.8, top-k 20, presence penalty 1.5. Observed tool and model versions
are recorded in `phase2/results/env.json` and in each run's `meta.json`.

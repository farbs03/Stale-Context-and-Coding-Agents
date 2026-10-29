# Phase 1 Codebook: Staleness in Agent Context Files

Used to code `data/processed/coding_sheet.csv`. Each row is one **DRIFT candidate**: a
reference in a context file (CLAUDE.md / AGENTS.md) that resolved when that version of the
file was written but no longer resolved before the file was next edited. The detector is a
**heuristic**; coding decides whether each candidate is real staleness.

Open the row's card (`data/processed/coding_cards/<candidate_id>.md`) and the permalink.
Code the **pilot first** (rows with `pilot = True`, the first 50 by `sample_order`).

Only the five HUMAN columns are coded; never edit the detector columns.

---

## 1. `is_stale` — yes / no / unsure

Would an agent reading the context file at the **end of the live window** be told
something false about the repository?

- **yes**: the statement was true when written and is false by the end of the live window.
  Example: "Entry point is `src/server.ts`" after `src/server.ts` was moved to `apps/api/server.ts`.
- **no**: detector false positive. Typical reasons (note them in `coder_notes`):
  - the reference is to something outside the repo (an external package, URL path, API
    route, CLI of another tool) that happened to match a repo path at S;
  - the text already described the change as historical or conditional ("formerly",
    "if present", "optional");
  - the "missing" item still exists under a form the detector cannot see (generated file,
    gitignored build output, created by a setup script, defined in a workspace package);
  - the reference is an example or placeholder the extractor did not filter.
- **unsure**: cannot decide from the card and permalink in ~2 minutes. Explain in notes.

Code `content_category`, `change_type`, and `loud_or_silent` **only when `is_stale = yes`**.

## 2. `content_category`: what the stale statement is about

Seed categories, adapted from Chatlatanagulchai et al., *Agent READMEs* (2025):

| Code | Definition | Example stale statement |
|---|---|---|
| `build_run` | How to build, run, start, or deploy the project | "Start the dev server with `npm run dev`" |
| `testing` | How to run tests, test layout, fixtures, coverage | "Unit tests live in `tests/unit/`" |
| `structure` | Project structure / architecture: where things live, module layout, directory trees | "API handlers are in `src/routes/`" |
| `impl_api` | Implementation details and APIs: specific functions, classes, config keys, env vars | "Use `getUserSession()` to read auth state" |
| `conventions` | Conventions and style: naming, patterns, lint/format rules, commit rules | "Follow the pattern in `src/components/Button.tsx`" |
| `tooling_deps` | Tooling and dependencies: package manager, build tools, linters, runtime versions | "We use `yarn` for dependencies" |
| `other` | None of the above; describe in notes | |

Pick the single best category, judged by the **purpose of the sentence**, not the reference
type. A PATH reference inside a "how to run tests" sentence is `testing`.

## 3. `change_type`: what happened in the repository

| Code | Definition |
|---|---|
| `rename` | Same item, new name in the same place (file, function, script key, target) |
| `move` | Same item, new location (directory restructure, monorepo move) |
| `deletion` | Item removed without a direct replacement |
| `tool_switch` | Replaced by a different tool (npm→pnpm, pip→uv, jest→vitest, make→just) |
| `version_config` | Version bump or configuration change that invalidated the statement |
| `other` | Describe in notes |

Use the cause-commit diff in the card. If a PATH was renamed into a different directory,
prefer `move` when the directory changed and `rename` when only the basename changed.

## 4. `loud_or_silent`

Would an agent that **follows the stale statement** likely get an immediate, visible error?

- **loud**: following it fails right away (command not found, missing script, file not
  found on open, import error). Example: `npm run build` when `build` no longer exists.
- **silent**: following it does not error but leads to wrong or wasted work (edits the
  wrong file that still exists elsewhere, follows an outdated convention, creates a file in
  an abandoned directory, uses a deprecated but still-present API).

If it depends on what the agent does, choose the more likely outcome and note why.

## 5. `coder_notes`

Free text. Always fill it for `no` and `unsure`. Also use it for new codes (below) and
anything surprising about the case.

---

## Adding codes inductively

When no existing code fits, add a new one rather than forcing `other`:

1. Pick a short snake_case name.
2. Add it to the log below with a **one-line definition** and **one example** (candidate id).
3. Revisit earlier rows coded `other` to see if the new code applies.

### New-code log

| Date | Column | Code | Definition | Example candidate |
|---|---|---|---|---|
| | | | | |

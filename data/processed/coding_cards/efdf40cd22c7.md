# Candidate efdf40cd22c7 (IDENT: `child_process.spawn`)

- **Sample position:** 63 (main)
- **Repo:** [get-bb/bb](https://github.com/get-bb/bb), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/get-bb/bb/blob/c87c91ca3e19c361dcf89583a68ba26361d6b60d/AGENTS.md#L42
- **Version written:** 2026-03-19, commit [c87c91ca3e](https://github.com/get-bb/bb/commit/c87c91ca3e19c361dcf89583a68ba26361d6b60d)
- **Version live until:** commit [498eee5049](https://github.com/get-bb/bb/commit/498eee50498f06b148c4a7677dc6d8407912306c)

## Stale line (±3 lines)

````text
     39 | **Mock when the real thing is expensive, slow, or has side effects:**
     40 | - External providers (Codex, OpenAI) — network calls, cost, flakiness.
     41 | - File system operations that create/delete real files.
>>   42 | - Process spawning (`child_process.spawn`).
     43 | - Network listeners (HTTP servers, WebSocket).
     44 | - Timers and delays (use `vi.useFakeTimers`).
     45 | 
````

## Cause commit

[bc803c83ab](https://github.com/get-bb/bb/commit/bc803c83ab0dd08fb671dea7e5ca402820010f59) (2026-03-22): chore: delete legacy service packages


````diff
--- a/apps/server/src/__tests__/orchestrator.test.ts
+++ /dev/null
-// Mock child_process.spawn while preserving other exports.
````

## Fix

[9d5b865aa3](https://github.com/get-bb/bb/commit/9d5b865aa36984555297067e2d50da7d371c1bae) (2026-03-25, reference_removed): add code quality audit and improvement plans for app and CLI

- Stale duration: 3.46 days
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'child_process.spawn' occurs in non-doc files (e.g. apps/server/src/__tests__/orchestrator.test.ts)
- **At end of live window (E):** 'child_process.spawn' not found in non-doc files

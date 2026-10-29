# Candidate ca10cd71dbdd (PATH: `ui/mod.rs`)

- **Sample position:** 44 (PILOT)
- **Repo:** [fastrepl/anarlog](https://github.com/fastrepl/anarlog), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/fastrepl/anarlog/blob/0e1d41bf3920a6a9ae098419d8050dd89e51d071/AGENTS.md#L53
- **Version written:** 2026-03-20, commit [0e1d41bf39](https://github.com/fastrepl/anarlog/commit/0e1d41bf3920a6a9ae098419d8050dd89e51d071)
- **Version live until:** commit [fe5381df65](https://github.com/fastrepl/anarlog/commit/fe5381df6588256e002f6abaa92f195de9919f3b)

## Stale line (±3 lines)

````text
     50 | Naming rules:
     51 | - Types drop the command prefix: `App`, `Action`, `Effect`, `Runtime`, `RuntimeEvent`
     52 | - `app.rs` → `app/mod.rs` with private submodules when state is complex
>>   53 | - `ui.rs` → `ui/mod.rs` with sub-files when rendering is complex
     54 | - `action.rs`/`effect.rs` are siblings of `mod.rs` when they exist; do not create them by default for simple list/detail screens
     55 | - `app.rs` contains no rendering logic, no API calls, no async code when using the reducer pattern
     56 | - Prefer `screen.rs` plus a small local state struct for simple browse/select flows
````

## Cause commit

[03b473b9eb](https://github.com/fastrepl/anarlog/commit/03b473b9eb8d027685540aae0fef27b91ede1cf1) (2026-03-21): various api/cli updates


````diff
D	apps/cli/src/commands/debug/transcribe/ui/mod.rs
````

## Fix

none (still stale at HEAD; resolves again at HEAD: False)

- Stale duration: 220.78 days (right-censored)
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** suffix match: 'apps/cli/src/commands/chat/ui/mod.rs', 'apps/cli/src/commands/connect/ui/mod.rs', 'apps/cli/src/commands/debug/transcribe/ui/mod.rs' (+3 more)
- **At end of live window (E):** 'ui/mod.rs' not in tree (no exact or suffix match)

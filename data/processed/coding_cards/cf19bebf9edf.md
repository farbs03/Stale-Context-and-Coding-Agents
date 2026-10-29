# Candidate cf19bebf9edf (IDENT: `init_registry`)

- **Sample position:** 64 (main)
- **Repo:** [gvanderest/grim](https://github.com/gvanderest/grim), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/gvanderest/grim/blob/dd995d957b06bdf049a2bc5275bfa780800236b7/AGENTS.md#L58
- **Version written:** 2026-07-29, commit [dd995d957b](https://github.com/gvanderest/grim/commit/dd995d957b06bdf049a2bc5275bfa780800236b7)
- **Version live until:** commit [0f1101eb23](https://github.com/gvanderest/grim/commit/0f1101eb23378dfa8c407a0d9d443b0a553a2af7)

## Stale line (±3 lines)

````text
     55 | - **`Exit` vs `Exits`**: The component is `Exits { exits: HashMap<Cardinal, Entity> }`. On a Room entity.
     56 | - **`Name` vs `GrimName`**: Import aliased from `grim` as `GrimName` in binary/client to avoid collisions with Bevy's `Name`.
     57 | - **Single-letter directions** (`n`/`e`/`s`/`w`/`u`/`d`) work via prefix matching against the `CommandRegistry`. Directions are registered last in `parser.rs::build_registry()`, and `register` puts each new command at the front of the priority ordering, so directions win single-character input.
>>   58 | - **Command resolution**: `grim::CommandRegistry<Command>` (from `grim-command`). Commands are registered by name + `fn(&str) -> Option<Command>` factory. Resolution is case-insensitive: exact name first, then highest-priority prefix. Priority is explicit and reorderable via `prioritize`/`deprioritize` — not `max(entry_idx)`. `l` is a registered name; `n` matches `north` via prefix. `init_registry` logs any contested prefix at startup. Still held in a `OnceLock` (not yet a live resource) — see ARCHITECTURE.md §8.
     59 | - **Character takeover**: If a character is already online (has `Player` with `connection: Some(...)`) and another session selects it, the old session receives "Someone else has logged into this character." and is immediately disconnected. The new session proceeds normally.
     60 | - **Online indicator**: The character select menu shows "(online)" for characters with a live `Player` connection and "(linkdead)" for linkdead characters.
     61 | - **Multiple characters per account**: Allowed simultaneously. No check prevents multiple characters from the same account being `InGame` at the same time.
````

## Cause commit

[68102dd941](https://github.com/gvanderest/grim/commit/68102dd941683dbc4f981183cab71cdc0c5459a9) (2026-07-30): refactor: grim-scene + CommandRegistry as a resource (step 6)


````diff
--- a/crates/grim-client/src/lib.rs
+++ b/crates/grim-scene/src/lib.rs
-        parser::init_registry();
--- a/crates/grim-client/src/parser.rs
+++ b/crates/grim-scene/src/parser.rs
-/// Panics if called before [`init_registry`] has been invoked.
-        .expect("CommandRegistry not initialized — call init_registry() before parse_command()");
-pub fn init_registry() -> &'static CommandRegistry<Command> {
-    use super::{init_registry, parse_command};
-        init_registry();
````

## Fix

[6472a65005](https://github.com/gvanderest/grim/commit/6472a65005575faed483e788495dffb712900864) (2026-07-30, reference_removed): docs: sync ARCHITECTURE/AGENTS/README with the completed decomposition

- Stale duration: 0.01 days
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'init_registry' occurs in non-doc files (e.g. crates/grim-client/src/lib.rs, crates/grim-client/src/parser.rs)
- **At end of live window (E):** 'init_registry' not found in non-doc files

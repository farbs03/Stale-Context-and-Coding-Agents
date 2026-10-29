# Candidate f8ecd5e4afc7 (IDENT: `showSplashAndStartServer`)

- **Sample position:** 22 (PILOT)
- **Repo:** [0xc00010ff/proq](https://github.com/0xc00010ff/proq), file `CLAUDE.md`
- **Context file at version (permalink):** https://github.com/0xc00010ff/proq/blob/307f2967851264b704f550b94a0878d52b9cae09/CLAUDE.md#L259
- **Version written:** 2026-04-20, commit [307f296785](https://github.com/0xc00010ff/proq/commit/307f2967851264b704f550b94a0878d52b9cae09)
- **Version live until:** commit [e3be78bb08](https://github.com/0xc00010ff/proq/commit/e3be78bb082ceac08ddb0aa5a0e12bdb1249f82d)

## Stale line (±3 lines)

````text
    256 | - **`isDevMode()`** in `desktop/src/main/config.ts` — checks `PROQ_DEV` env or `config.devMode`; gates all update logic
    257 | - **Deploy (web)**: `npm run deploy` — patch bump, build, merge develop → main, tag, push, create GitHub Release
    258 | - **Deploy (desktop)**: `npm run deploy -- --desktop` — minor bump, build web + desktop, merge develop → main, tag, push, publish GitHub Release with .dmg
>>  259 | - **Updates on launch**: `showSplashAndStartServer()` checks for web updates behind the splash screen before starting the server
    260 | - **Shell updates**: `electron-updater` checks GitHub Releases for newer `.app` versions (`desktop/src/main/shell-updater.ts`)
    261 | - **`force-dynamic`** on root layout ensures runtime env vars (WS port) work in production
    262 | 
````

## Cause commit

[b3e938a24b](https://github.com/0xc00010ff/proq/commit/b3e938a24b32a6bf0e26a17299c6b3e6735901c2) (2026-04-20): desktop: route every entry point through state machine


````diff
--- a/desktop/src/main/index.ts
+++ b/desktop/src/main/index.ts
-    showSplashAndStartServer()
-async function showSplashAndStartServer(): Promise<void> {
-    // the IPC handler calls showSplashAndStartServer().
-    await showSplashAndStartServer()
````

## Fix

none (still stale at HEAD; resolves again at HEAD: False)

- Stale duration: 34.37 days (right-censored)
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'showSplashAndStartServer' occurs in non-doc files (e.g. desktop/src/main/index.ts)
- **At end of live window (E):** 'showSplashAndStartServer' not found in non-doc files

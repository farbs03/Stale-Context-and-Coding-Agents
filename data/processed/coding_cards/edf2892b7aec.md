# Candidate edf2892b7aec (SCRIPT: `dev:server`)

- **Sample position:** 46 (PILOT)
- **Repo:** [mikeyobrien/ralph-orchestrator](https://github.com/mikeyobrien/ralph-orchestrator), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/mikeyobrien/ralph-orchestrator/blob/92be62f66ffda3063a0d1c6f7f9b4b289d16d29a/AGENTS.md#L26
- **Version written:** 2026-02-02, commit [92be62f66f](https://github.com/mikeyobrien/ralph-orchestrator/commit/92be62f66ffda3063a0d1c6f7f9b4b289d16d29a)
- **Version live until:** commit [9bb5415f6c](https://github.com/mikeyobrien/ralph-orchestrator/commit/9bb5415f6c4e417da2304282bd3ce2076232d059)

## Stale line (±3 lines)

````text
     23 | ralph web                                    # Launch both servers (backend:3000, frontend:5173)
     24 | npm install                                  # Install all dependencies
     25 | npm run dev                                  # Dev mode (both)
>>   26 | npm run dev:server                           # Backend only
     27 | npm run dev:web                              # Frontend only
     28 | npm run test:server                          # Backend tests
     29 | ```
````

## Cause commit

[7b53ead52d](https://github.com/mikeyobrien/ralph-orchestrator/commit/7b53ead52d7e7988a1590a5c46a30c0d1ee306a9) (2026-02-24): feat: add Rust RPC v1 control plane and migrate web client (#181)


````diff
--- a/package.json
+++ b/package.json
@@ -13,6 +13,7 @@
     "build:web": "npm run build -w @ralph-web/dashboard",
-    "dev": "npm run dev --workspaces --if-present",
-    "dev:server": "npm run dev -w @ralph-web/server",
+    "dev": "npm run dev:web",
+    "dev:api": "cargo run -p ralph-api",
     "dev:web": "npm run dev -w @ralph-web/dashboard",
-    "start": "npm run start -w @ralph-web/server",
+    "dev:legacy-server": "npm run dev -w @ralph-web/server",
+    "start": "cargo run -p ralph-api",
     "test": "npm run test --workspaces --if-present",
````

## Fix

none (still stale at HEAD; resolves again at HEAD: False)

- Stale duration: 232.66 days (right-censored)
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** package.json defines script 'dev:server'
- **At end of live window (E):** no script 'dev:server' in package.json

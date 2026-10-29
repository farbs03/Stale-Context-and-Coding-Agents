# Candidate d53b6b6ccc7c (PATH: `pages/workspaces`)

- **Sample position:** 45 (PILOT)
- **Repo:** [oxy-hq/oxygen](https://github.com/oxy-hq/oxygen), file `web-app/CLAUDE.md`
- **Context file at version (permalink):** https://github.com/oxy-hq/oxygen/blob/e4093c4302ae2297746add77fc6386c4545b3e93/web-app/CLAUDE.md#L62
- **Version written:** 2026-04-20, commit [e4093c4302](https://github.com/oxy-hq/oxygen/commit/e4093c4302ae2297746add77fc6386c4545b3e93)
- **Version live until:** commit [5f7cc23322](https://github.com/oxy-hq/oxygen/commit/5f7cc23322d12ba02ed3611b70168eac9a49a1e5)

## Stale line (±3 lines)

````text
     59 | │   ├── workflow/    # Workflow page
     60 | │   ├── app/         # Data App page
     61 | │   ├── context-graph/
>>   62 | │   ├── workspaces/
     63 | │   └── ...
     64 | ├── services/
     65 | │   └── api/         # Axios client + domain API functions (one file per domain)
````

## Cause commit

[5765defcca](https://github.com/oxy-hq/oxygen/commit/5765defcca5cd6701dcbe4ba289c8eb9eaec0e2f) (2026-04-23): feat: multi org improvement (#2120)
- **Renamed to:** `web-app/src/components/workspaces`

````diff
R100	web-app/src/pages/workspaces/components/CreateWorkspaceDialog/components/GitHubOnboardingStep.tsx	web-app/src/components/workspaces/components/CreateWorkspaceDialog/components/GitHubOnboardingStep.tsx
R100	web-app/src/pages/workspaces/components/CreateWorkspaceDialog/components/OptionCard.tsx	web-app/src/components/workspaces/components/CreateWorkspaceDialog/components/OptionCard.tsx
R100	web-app/src/pages/workspaces/components/LocalWorkspaceSetupDialog/index.tsx	web-app/src/components/workspaces/components/LocalWorkspaceSetupDialog/index.tsx
R069	web-app/src/pages/workspaces/components/NewWorkspaceCard.tsx	web-app/src/components/workspaces/components/ManageWorkspacesDialog/components/NewWorkspaceCard.tsx
R100	web-app/src/pages/workspaces/types.ts	web-app/src/components/workspaces/types.ts
R100	web-app/src/pages/workspaces/utils.ts	web-app/src/components/workspaces/utils.ts
D	web-app/src/pages/workspaces/components/CreateWorkspaceDialog/index.tsx
D	web-app/src/pages/workspaces/components/WorkspaceCard.tsx
D	web-app/src/pages/workspaces/components/WorkspaceReminderDialog.tsx
D	web-app/src/pages/workspaces/index.tsx
````

## Fix

none (still stale at HEAD; resolves again at HEAD: False)

- Stale duration: 188.68 days (right-censored)
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** suffix match: 'web-app/src/pages/workspaces'
- **At end of live window (E):** 'pages/workspaces' not in tree (no exact or suffix match)

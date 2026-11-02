# Candidate b6ecbdb6ac41 (IDENT: `PermissionPreviewModal`)

- **Sample position:** 42 (PILOT)
- **Repo:** [EdanStarfire/claudecode_webui](https://github.com/EdanStarfire/claudecode_webui), file `frontend/CLAUDE.md`
- **Context file at version (permalink):** https://github.com/EdanStarfire/claudecode_webui/blob/23fbd49851aa9610f6e0372eb5cd556af0603281/frontend/CLAUDE.md#L225
- **Version written:** 2026-05-02, commit [23fbd49851](https://github.com/EdanStarfire/claudecode_webui/commit/23fbd49851aa9610f6e0372eb5cd556af0603281)
- **Version live until:** commit [5890f325c3](https://github.com/EdanStarfire/claudecode_webui/commit/5890f325c37390a0a8b9f94213a7e27150d379f6)

## Stale line (±3 lines)

````text
    222 | | `McpServerRow` | Individual server row in list |
    223 | | `NotificationsTab` | Sound/browser notification preferences |
    224 | | `ReadAloudTab` | TTS voice selection and settings |
>>  225 | | `PermissionPreviewModal` | Preview effective permissions from settings files |
    226 | 
    227 | ### Messages (`messages/`) — 12 components
    228 | 
````

## Cause commit

[9d2996e275](https://github.com/EdanStarfire/claudecode_webui/commit/9d2996e275e57792fc7d07e1f19302076fa17c44) (2026-05-05): chore(settings): Phase 5 — decommission legacy ConfigurationModal and related components [#1268] (#1283)


````diff
----
-...ey:1},bV={class:"table table-sm table-striped"},yV={key:2,class:"mt-3"},kV={key:3,class:"mt-3"},$V={class:"modal-footer"},wV=["disabled"],SV={__name:"PermissionPreviewModal",props:{workingDirectory:{type:String,required:!0},settingSources:{type:Array,default:()=>["user","project","local"]},sessionAl... [117017 chars]
--- a/frontend/src/components/configuration/ConfigurationModal.vue
+++ /dev/null
-  <PermissionPreviewModal
-import PermissionPreviewModal from './PermissionPreviewModal.vue'
````

## Fix

[55d1cca260](https://github.com/EdanStarfire/claudecode_webui/commit/55d1cca2605655278d430873103559a9373966dc) (2026-05-19, reference_removed): chore: remove 10 dead Vue components and refresh frontend/CLAUDE.md inventory (#1483)

- Stale duration: 14.3 days
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** 'PermissionPreviewModal' occurs in non-doc files (e.g. frontend/dist/assets/index-DA5fGK0H.js, frontend/src/components/configuration/ConfigurationModal.vue)
- **At end of live window (E):** 'PermissionPreviewModal' not found in non-doc files

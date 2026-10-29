# Candidate c4f2e6b8fece (TOOL: `npm`)

- **Sample position:** 54 (main)
- **Repo:** [PackmindHub/packmind](https://github.com/PackmindHub/packmind), file `AGENTS.md`
- **Context file at version (permalink):** https://github.com/PackmindHub/packmind/blob/122d99abbf8dcf71d9cc30709cef02be4ad20bd2/AGENTS.md#L36
- **Version written:** 2026-06-04, commit [122d99abbf](https://github.com/PackmindHub/packmind/commit/122d99abbf8dcf71d9cc30709cef02be4ad20bd2)
- **Version live until:** commit [1b428a1407](https://github.com/PackmindHub/packmind/commit/1b428a140726ccfb2e710228c614b987b6203532)

## Stale line (±3 lines)

````text
     33 | - Test a project: `./node_modules/.bin/nx test <project-name>`
     34 | - Lint a project: `./node_modules/.bin/nx lint <project-name>`
     35 | - Build a project: `./node_modules/.bin/nx build <project-name>`
>>   36 | - Test affected projects: `npm run test:staged`
     37 | - Lint affected projects: `npm run lint:staged`
     38 | 
     39 | ## Code Quality
````

## Cause commit

[9311030619](https://github.com/PackmindHub/packmind/commit/9311030619301ab6bf7e800ca61a65d7937ad417) (2026-06-10): Spike: npm -> pnpm (#339)


````diff
D	package-lock.json
A	pnpm-lock.yaml
````

## Fix

[8410be371d](https://github.com/PackmindHub/packmind/commit/8410be371d96d9666b5a58e3d0f63989667ce0ae) (2026-06-11, reference_removed): 📝 docs: use pnpm instead of npm in setup and dev docs

- Stale duration: 1.02 days
- Correction-message flag (heuristic): False

## Resolution evidence (heuristic detector)

- **At version commit (S):** lockfiles present: package-lock.json
- **At end of live window (E):** lockfiles present: pnpm-lock.yaml

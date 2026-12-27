---
name: prepare-docs
description: >
  Use when a domain's documentation needs sealing before a pull request — verify tasks.md,
  refresh INDEX status, audit conformance, and land a checkpoint commit. Does not trigger as a
  standalone doc audit with no PR pending (that is /sdd:audit), and does not open the PR itself.
---

> **Configuration.** This skill uses project-specific commands and branch names. Resolve each placeholder from `.claude/sdd/config.json` at the repo root, replaced by `$SDD_CONFIG` when set (keys: `commands.test`→`<TEST_CMD>`, `commands.testOne`→`<TEST_CMD> <test-file>`, `commands.lint`→`<LINT_CMD>`, `commands.build`→`<BUILD_CMD>`, `commands.dev`→`<DEV_CMD>`, `commands.devHost`→`<DEV_HOST_CMD>`, `commands.install`→`<INSTALL_CMD>`, `branching.devBranch`→`<DEV_BRANCH>`, `branching.mainBranch`→`<MAIN_BRANCH>`, `source.dir`→`<SOURCE_DIR>`, `branching.featurePrefix`→ the `feature/` prefix in `<feature-branch>`). A command that is not set there comes from `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect.py show`, which finds the repository's own commands; a repository needs no config. One it does not find does not exist here: skip that check and do not guess. Otherwise default branches to `main` (and `development` only if it exists on the remote); default `<SOURCE_DIR>` to `src`. Use the resolved values wherever a placeholder appears below.

**Usage:** `/sdd:prepare-docs <domain>`

Brings documentation to a verified, committed state on the feature branch so the PR captures the final docs snapshot. Run this after all implementation tasks are done, before `/create-pr`.

> Called automatically by `/publish` as its first step. Run manually when working outside the pipeline.

> **Note on status semantics:** Marking tasks `[x]` and INDEX status `Implemented` here represents the anticipated state once the PR is merged. These are forward-looking markers on the feature branch — they do not mean the feature is live.

---

## Steps

`docs/specs/` below is `$SDD_SPECS_DIR` when set. When that is outside the repository, skip step 2 and
commit no specs. Only spec entries stay out of `docs/INDEX.md`: ADR and standards rows are still added
(`${CLAUDE_PLUGIN_ROOT}/standards/doc-structure.md`, *Config and specs outside the
repository*); step 4 commits only other docs, and nothing when there are none.

### 1. Check tasks.md

If `docs/specs/<domain>/tasks.md` exists locally, open it and verify task completion (`tasks.md` is a local, untracked working file; when it is absent, skip the task checks in this step and in step 5):
- All implementation tasks should be checked `[x]`
- If any are still `[ ]`, stop and surface them to the user — do not auto-check tasks that were not actually completed

### 2. Update INDEX.md status

In `docs/INDEX.md`, find the row for `<domain>` and set Status to `Implemented`.

### 2b. Apply the repository's standards

List `<STANDARDS_DIR>` (`docs.standardsDir` in `.claude/sdd/config.json`, default `<docs.root>/standards/`) and, in the `## Stage rules` section of each standard, follow the **Publish** rules: confirm the tasks they ask for are `[x]` and run the checks they name. A failing check is blocking, like a failed audit. A spec written before a standard existed gets what its **Spec** rules ask for now. No standards folder, or no Stage rules in it: skip this step.

### 3. Run `/audit <domain>` and fix issues

- Template sections missing → add them
- Unresolved TBD rows in design.md → flag to user (do not silently resolve)
- Do not proceed to commit if blocking issues remain

### 4. Commit as docs checkpoint

Commit all changed docs files to the current feature branch:

```
chore(docs): prepare <domain> docs
```

Only commit docs files: `INDEX.md`, `requirements.md`, `design.md`, ADRs, and any spec fixes from the audit. `tasks.md` is not committed. Do not touch source code.

### 5. Verify issue links (if applicable)

If tasks.md contains issue references (`#N`), confirm every completed `[x]` task with a linked issue will be auto-closed by the PR. Flag any gaps for the user to add `Closes #N` in the PR description (handled by `/publish`).

If no issues are linked — e.g., triggered as a periodic doc audit or the domain was implemented without GitHub issues — skip this step silently.

---

## Rules

- Run on the feature branch, not on `<DEV_BRANCH>` directly
- If tasks are already all `[x]`, step 1 is a no-op (idempotent)
- If INDEX.md already shows `Implemented`, step 2 is a no-op (idempotent)
- Do not close issues manually — `Closes #N` in the PR description handles this on merge

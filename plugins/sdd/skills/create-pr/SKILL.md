---
name: create-pr
description: >
  Use when the current branch is ready to push and a pull request should be opened from it, with
  a description supplied or drafted. Does not trigger to review a PR (that is /sdd:review-pr),
  to act on review feedback (that is /sdd:fix-pr), or to merge one.
---

> **Configuration.** This skill uses project-specific commands and branch names. Resolve each placeholder from `.claude/sdd/config.json` at the repo root, replaced by `$SDD_CONFIG` when set (keys: `commands.test`→`<TEST_CMD>`, `commands.testOne`→`<TEST_CMD> <test-file>`, `commands.lint`→`<LINT_CMD>`, `commands.build`→`<BUILD_CMD>`, `commands.dev`→`<DEV_CMD>`, `commands.devHost`→`<DEV_HOST_CMD>`, `commands.install`→`<INSTALL_CMD>`, `commands.verify`→`<VERIFY_CMD>`, `branching.devBranch`→`<DEV_BRANCH>`, `branching.mainBranch`→`<MAIN_BRANCH>`, `source.dir`→`<SOURCE_DIR>`, `branching.featurePrefix`→ the `feature/` prefix in `<feature-branch>`). A command that is not set there comes from `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect.py show`, which finds the repository's own commands; a repository needs no config. One it does not find does not exist here: skip that check and do not guess. Otherwise default branches to `main` (and `development` only if it exists on the remote); default `<SOURCE_DIR>` to `src`. Use the resolved values wherever a placeholder appears below.

**Usage:** `/sdd:create-pr [title] [--tests affected|full] [--no-verify <reason>] [--no-wait]` — title is optional and inferred from the branch name if omitted. `--no-verify` skips Step 2 and needs a reason.

Create a pull request for the current branch.

## Step 1: Verify state

1. Run `git status` — abort if there are uncommitted changes
2. Identify current branch name
3. Determine the **base branch** from branch prefix:
   | Branch prefix    | Base branch     |
   |------------------|-----------------|
   | `feature/`       | `<DEV_BRANCH>`  |
   | `hotfix/`        | `<MAIN_BRANCH>` |
   | `release/`       | `<MAIN_BRANCH>` |
   | anything else    | `<DEV_BRANCH>`  |

## Step 2: Verify before push

Check the change on this machine before it is pushed. The tree is clean here (Step 1), so every result below is about the commit that will be pushed. Parts 2a to 2c run in order and share one fix budget (2d).

**2a Self-review.** Reuse `.review/findings.json` when its `head` is HEAD. It also counts when its `head` is an ancestor of HEAD (`git merge-base --is-ancestor <head> HEAD`) and `git diff --name-only <head> HEAD` lists only documentation: files under `docs.root`, default `docs/`, or Markdown at the repository root. Markdown elsewhere is not documentation here, because skills and prompts are Markdown and are the product. Reuse also needs `gate-review.py .review/findings.json --final` to pass. Otherwise run `/sdd:review-diff`, then `gate-review.py .review/findings.json` and read its verdict. Verdict `revise`: run `cp .review/findings.json .review/pass1.json`, fix each high finding test-first and commit, then run `/sdd:review-diff --verify` and `gate-review.py .review/findings.json --previous .review/pass1.json --final`. If that still fails, stop and ask. Medium and low findings go to Review notes. The review is not repeated after later fix commits in this step; Review notes name them.

**2b Checks.** Reuse `.review/evidence/pre-pr.json` only when its `git.sha` is HEAD and `git.dirty` is false. Otherwise run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label pre-pr --only typecheck,build,verify --touched origin/<base-branch>`. Then run the tests once: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py tests --base origin/<base-branch>`. It runs the tests that the change affects when CI tests pull requests, else the whole test command, records `test` itself, and reuses a run that passed at this code. Exit 1 is a failing check. Add `--scope full` or `--scope affected` when the user asked for it (`--tests`, or words such as "run all tests"). Never ask which; after an affected run, say in one line what ran and that they can ask for all tests. In both cases run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py lint --base origin/<base-branch>` once. It finds the repository's own linter, runs it on the parts the change touches and records the result; with no linter it does nothing. Only problems the change adds count. Exit 1 is a failing check. Never judge style yourself and never install a linter or a git hook. The snapshot exits 0 whenever the commands ran. Read each check's `pass` or `FAIL (exit N)` line: a timeout is exit 124, a failure. Skipped checks are reported as skipped.

**2c Run the change.** Use the first of these that applies:
- the repository verify skill, `.claude/skills/verify/SKILL.md` or `.agents/skills/verify/SKILL.md`;
- the verify command in `verify.cli` (written by `/sdd:verify-kit`): `<verify.cli> up`, then the Drive invocation of each row in the feature map (`verify.featureMap`) whose Code the diff touches, then `<verify.cli> down`;
- the `verify` check from 2b, when `commands.verify` is set;
- the screenshot step for a UI change (Step 7);
- otherwise, run the changed command, request or function once as a user would.

Write the steps and what was seen to `.review/evidence/run.md`. Nothing runnable: say why. When a verify skill exists and `commands.verify` also fails in 2b, the failing check is handled as a failing check in 2d.

**2d Fix budget.** A failing check in 2b or a defect seen in 2c is fixed (test-first for a defect) and committed. Then run the checks of 2b again and, if the fix touched what 2c ran, a new run. At most three such rounds in total for the step; in a ship run, ask `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/effort.py spend pre-pr` before each, and treat exit 1 or 3 as used up. When they are used up and something is still red, do not push. Tell the user the failing check or defect, the output tail and what was tried. Open the PR only on the user's say-so, with that Testing line unticked and naming the failure. Never edit, skip or disable a test or check configuration to get green, and never re-run a failing check without a change in between.

**Known failures.** When `evidence.py tests` is red and `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py known --failing <names>` exits 0 (with the failing test names), the tests are red only on known failures. Record `ledger.py record --stage test --status skipped --reason "red only on known failures; see known-failures"` and `ledger.py record --stage known-failures --status ran --exit 0`, then continue. Each tolerated failure goes into the Testing section with its owner and `expires`, from its entry in `.claude/sdd/known-failures.json`. Exit 1 is a failing check. Exit 2 is a setup problem: stop and ask.

**CI decides.** When the tests that `evidence.py tests` picks cannot finish or be trusted on this machine and CI tests the pull request, run the test files the change adds or touches one at a time instead. When they pass, record `ledger.py record --stage test --status skipped --reason "CI decides: <why>; passed here: <what ran>"` and judge `pre-pr` by the other checks. Testing says so in an unticked line. A failure here still counts as red, unless it is known or fails the same way on the base commit. The work is finished only when CI is green. When no check on the pull request ran tests, run `evidence.py tests --scope full`.

**Ledger.** Record each check after it runs, at HEAD: `ledger.py record --stage review --status ran --exit <code>` after 2a; `evidence.py tests` and `evidence.py lint` record `test` and `lint` themselves; `ledger.py record --stage pre-pr` after the snapshot, with `--exit 1` when any check in it failed or timed out (the snapshot itself exits 0). A check that was not run is recorded `--status skipped --reason "<why>"`; one whose command is not configured gets no entry. A reused result is recorded as ran with exit 0 only when it passed at this HEAD; a red one is recorded failed. A red `test` that is red only on known failures follows the Known failures rule above.

**After a fix.** A fix commit from 2a to 2d is a code commit after the records above, so the records are redone at its HEAD before the push. Keep the last audit pass as `.review/pass1.json` (copy `.review/findings.json` there only when its `pass_mode` is `audit`; after an earlier verification pass, `.review/pass1.json` already holds it, and `gate-review.py` accepts only an audit pass as `--previous`). Run `/sdd:review-diff --verify` on the fix, then `gate-review.py .review/findings.json --previous .review/pass1.json --final`, and record `review` at the new HEAD. This verification pass does not repeat the review. Run 2b again, which records `test` and `lint` at the new HEAD, and record `pre-pr` there. Under a ship run, the ship runbook's Ledger refresh then runs before the push and ends with `ledger.py check --profile <profile>`. Outside a ship run, run `ledger.py check` and report its `FAIL:` lines in Testing.

When the publisher called this skill (a `/sdd:ship` run), this session does not write the fix itself: a high finding, failing check or defect goes to the orchestrator, which routes it to the executor, as for a CI code failure. The same budgets apply.

`--no-verify <reason>` skips 2a to 2d. Testing says "Verification skipped: <reason>". `--no-verify <reason>` records `review`, `test` and `pre-pr` as skipped with that reason. With no reason, ask for one.

## Step 3: Push

```bash
git push -u origin <current-branch>
```

On an update (a PR already exists for the branch), rewrite the PR body before `git push`, not after: Step 5 builds the Verification section from the ledger at the HEAD being pushed, and Step 6 updates the PR with it. Then push, so the `synchronize` event carries the current ledger. A new PR gets its body in Step 6, and its `opened` event carries that body.

A rejected push (the remote branch moved) stops and asks. Never force-push.

## Step 4: Infer title (if not provided)

**Read the full commit history first**: `git log <base-branch>..<current-branch> --oneline`. The title describes what the branch as a whole does, not just the branch-name slug and not just the first or latest commit. If the branch's scope has drifted from its name (common on a long-running branch), the title follows the real scope.

Write the title in **Conventional Commits** form, `type(scope): description`, with the scope optional. Pick the type from the change, using the branch prefix as a hint:

| Branch prefix | Type |
|---|---|
| `feature/`, `feat/` | `feat` |
| `fix/`, `bugfix/`, `hotfix/` | `fix` |
| `docs/` | `docs` |
| `chore/` | `chore` |
| `refactor/` | `refactor` |
| `test/` | `test` |
| anything else | whichever of the above fits the change |

Write the description in lowercase, for a reader of the release notes rather than as a restated branch name.

Examples:
- `feature/add-cart-total` → `feat: add cart total`
- `fix/login-redirect-loop` → `fix(auth): stop the login redirect loop`

## Step 5: Build PR body

Read every commit on the branch (`git log <base-branch>..<current-branch>`), not just the latest one: the body covers everything the PR contains. If a description was supplied, use it as the content and fit it to the structure below.

**Choose the structure.** The repo's description template is one file, found in this order (first match wins):

1. The path in `pullRequest.template` in `.claude/sdd/config.json`, relative to the repo root. This works on any code host.
2. If that key is absent, the first of these that exists: `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md` (GitHub), `.gitlab/merge_request_templates/Default.md` (GitLab), `docs/pull_request_template.md`, `pull_request_template.md`.

If a template is found, its headings are the description's headings, in its order, and its comments say what goes in each. If none is found, use this default:

```markdown
## Summary

<One or two sentences a reviewer can read on their own: what changes and why.>

**Before:** <what a user or developer sees today>

**After:** <what they see once this merges; screenshots go here for UI changes>

## Risk

**Tier:** <low | medium | high>: <one-line reason>
**How to undo:** <revert this PR | turn off <flag> | <migration down step>>
**Written by:** <agent (prompted by <person>) | person | both>

## Changes

### <Area> (<task ids, e.g. T1–T3, when there is a spec>)

- <change>

## Not in this PR

- <deferred work and where it goes next>

## Testing

- [ ] Tests: <what ran: the affected tests, or all> — <result>
- [ ] Lint / typecheck: <command> — <result>
- [ ] Build: <not run — reason>
- [ ] Manual / QA: <scenarios run, or why not>
- [ ] Run: <steps run and what was seen, from .review/evidence/run.md>
- [ ] Self-review: <verdict and finding counts, from .review/findings.json>

## Verification

<!-- The output of `ledger.py render`, unchanged; rebuild it on every push. -->

## Review notes

<Where to start reading, the risky parts, anything you are unsure about.>

## Deploy notes

<Migrations, env or config changes, breaking changes, rollout order.>

## Related

- Closes #N
- Spec: <spec path, if there is one; none when `SDD_SPECS_DIR` is outside the repository>
- <PRs this builds on or overlaps with, and how to resolve the overlap>
```

**Risk tier.** Pick one tier from the change, using the first row that fits:

| Tier | When |
|---|---|
| `high` | `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect.py sensitive --base origin/<base-branch>` prints a changed file (from `review.sensitivePaths`, else its built-in list), or the change touches auth, payments, secrets, data migrations, CI or release config, or deletes data |
| `medium` | any other change to behaviour |
| `low` | docs, tests only, copy, or an additive change behind a flag that is off by default |

Name the file it printed in the reason when that set the tier.

Rules for filling it, whichever source the sections came from:

- Keep the sections in the template's order. Delete the guidance comments (`<!-- … -->`) once a section is filled.
- Leave out an optional section that has nothing to say (in the default: Changes on a small PR, Not in this PR, Deploy notes) instead of writing "None".
- Each Testing line names what was run and the result. Tick a box only once that check has actually passed; a box stays unchecked only with a reason.
- Testing lines come from the final `pre-pr.json`, `run.md` and `findings.json`, even when a description was supplied. A supplied claim the evidence contradicts is replaced. When Step 2 was skipped, Testing says "Verification skipped: <reason>" and the Run and Self-review lines are removed.
- Review notes say which findings were reused (Step 2a) and which medium or low findings were left open.
- The Verification section is the `ledger.py render` output, pasted unchanged and rebuilt on every push. It says in one line what was checked and names only what a reader should know; the full table is folded. Always include the section, even when the render says `No verification recorded.` When it exits 1, a required check of the ship run did not pass: do not publish and do not write the section by hand. Run or record the checks it names again. Only when the user says to publish anyway, run `ledger.py render --unverified "<their reason>"` and repeat its `Not fully verified` line as the first line of the Summary. After the ledger, add the output of `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/effort.py render` (the Cost section) when it prints one; it prints nothing outside a ship run. On an update, Step 3 rebuilds it before the push, and the Step 6 update carries them.
- With `SDD_SPECS_DIR` outside the repository, summarise the requirements and give no link or path to the specs.
- Put `Closes #N` for every linked issue in Related, never in a section of its own.
- The description may start with lines the platform or tool adds (an attribution line, for example). Keep them where they are and put the sections below them.

## Step 6: Create or update PR

**First, check whether a PR already exists for this branch**: `gh pr list --head <branch> --json number,title,body`, the MCP `list_pull_requests` tool filtered by `head`, or `glab mr list --source-branch <branch>` on GitLab. These return an empty list, not an error, when there is none. Someone may have opened one from the "Create PR" link that a push prints. If one exists, don't leave the title and body the host auto-filled (usually the first commit's subject): treat this run as an **update** and apply the title and body from Steps 4–5 to the existing PR.

Check which tool for the repo's code host is available and use the first that works:

1. **GitHub MCP** — `create_pull_request` (new) or `update_pull_request` (existing)
2. **gh CLI**:
   ```bash
   # New PR:
   gh pr create --base <base-branch> --title "<title>" --body "<body>"
   # Existing PR:
   gh pr edit <number> --title "<title>" --body "<body>"
   ```
   > **Local Claude Code only**: if `gh` fails with auth errors, prepend `unset GH_TOKEN GITHUB_TOKEN;` — this clears a stale env var that may override keyring credentials. Do **not** do this in GitHub Actions or Copilot cloud agents where `GITHUB_TOKEN` is the valid runtime token.
3. **glab CLI** — when `origin` is a GitLab remote, use a merge request:
   ```bash
   # New MR:
   glab mr create --target-branch <base-branch> --title "<title>" --description "<body>"
   # Existing MR:
   glab mr update <number> --title "<title>" --description "<body>"
   ```

## Step 7: Screenshots (UI-changing PRs only)

**If the PR includes UI changes, you must complete this step before marking the PR ready. Do not skip it.**

Attempt to capture before and after screenshots of the running app and embed them in the PR body.

### Claude Code — local

1. Start the app (`<DEV_CMD>`) if the dev server (`devServer.url` in `.claude/sdd/config.json`, default `http://localhost:3000`) is not already reachable.
2. Use Playwright MCP browser tools to capture before and after screenshots from the running app.
3. Upload images manually through the GitHub web UI in a normal human/browser session to get `https://github.com/user-attachments/assets/...` URLs and embed them in the PR body.
   Do **not** use Playwright MCP or any other automation to navigate to `github.com` for the upload step.

### Claude Code — cloud agent

Screenshot upload is not automatable (no browser session cookies for the GitHub upload endpoint). Add the placeholder below and request manual reviewer attachment:

> ⚠️ Some required screenshots are still missing. Please attach the missing before and/or after screenshot(s) via the GitHub web UI before merging.

If neither screenshots nor a placeholder are present, add the placeholder now, then mark ready.

## Step 8: Finalize the PR before stopping

Do not end the session with a WIP or draft PR.

Before you stop:

1. Ensure the PR body is complete and real — every section of the structure chosen in Step 5 filled or deliberately left out, and `Closes #N` in Related when applicable
2. If the PR was created or left as draft, mark it ready for review after the screenshot requirement in Step 7 is satisfied
3. Remove any generic firewall/environment warning dump from the PR body and replace it with the project-specific screenshot state
4. Confirm the branch is pushed and the PR reflects the final description, not a placeholder TODO body

## Step 9: Watch CI and review feedback

Skip this step when the publisher called this skill: the publisher watches CI itself. Skip it too when the user asked not to wait (for example `--no-wait`); then report the initial check status and stop.

Otherwise, stay with the PR until its checks are green and its feedback is answered:

1. **Watch the checks** until every one completes: `gh pr checks <number> --watch` on GitHub, `glab ci status --live` on GitLab. Don't stop while checks are pending.
2. **Allow time for review bots.** Automated reviewers (Copilot, Gemini, linters, deploy previews) usually post within a couple of minutes of the PR opening or checks finishing. Read the PR's review comments and reviews once more after that window (`gh api repos/:owner/:repo/pulls/<number>/comments`, `.../reviews`; `glab mr view <number> --comments` on GitLab).
3. **Act on failures and comments.** If a check failed or a review or comment is unanswered, run `/sdd:fix-pr <number>`: it resolves conflicts, fixes code or tests, replies in each thread and pushes. Then watch the checks again.
4. **Finish** when every check is green, every review thread and comment has its own reply, and the description matches what the PR now contains.

**Fix rounds.** A round is one push that answers what is open. Allow at most three fix rounds for the PR, then stop and report what is still red. A failing test is fixed or reported, never re-run to green. An infrastructure failure (no test ran) may be re-run once: the runner or job was lost, stuck or cancelled, or the registry was unreachable. A second failure escalates to the user. Never re-run a job unchanged to see whether it passes.

## Rules

- Never push to `<MAIN_BRANCH>` or `<DEV_BRANCH>` directly.
- If no tool for the repo's code host is available, instruct the user to install `gh` (GitHub) or `glab` (GitLab), or enable the GitHub MCP server.
- **Never commit screenshot files to any git branch** (feature, hotfix, or otherwise).
- **Never create a GitHub Release (draft, pre-release, or otherwise) to host PR screenshots.** Releases are reserved for versioned software artifacts.
- Do not leave a PR in draft or WIP state at session end.
- Unless Step 9 says to skip it, do not stop while checks are pending or review bots have not had time to post.
- Never push with a red check unless the user said so.
- Never report the change as working without the steps run and what was seen.

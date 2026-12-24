---
name: verify-kit
description: >
  Use when a repository needs one command to start and drive its running app for verification,
  and a map of where each feature lives: write the feature map (Feature, Reach, Drive, Code) from
  its docs, routes and commands, write a verify command with up, down, open, shot and run, set
  verify.cli and verify.featureMap in the config, and check the map. --refresh updates the rows
  that a branch changed. Does not trigger for exploring a feature by hand to find bugs (that is
  /sdd:qa-explore), for a bug hunt over an area (that is /sdd:bug-hunt), or for writing one
  task's QA scenarios (that is /sdd:qa).
version: 1.0.0
owner: zenithml
updated: 2026-12-02
source: docs/specs/proof-and-checks/design.md
changelog: |
  1.0.0 — Initial release.
---

> **Configuration.** This skill uses project-specific commands and branch names. Resolve each placeholder from `.claude/sdd/config.json` at the repo root, replaced by `$SDD_CONFIG` when set (keys: `commands.dev`→`<DEV_CMD>`, `commands.devHost`→`<DEV_HOST_CMD>`, `devServer.url` (the dev URL), `devServer.credentialEnv` (credential variable names, never their values), `branching.devBranch`→`<DEV_BRANCH>`, `source.dir`→`<SOURCE_DIR>`, `verify.cli` and `verify.featureMap`, written by this skill). If `.claude/sdd/config.json` is absent, auto-detect: read `package.json` scripts or `pyproject.toml` and `Makefile` for the dev command; default the dev URL to `http://localhost:3000`; default `<DEV_BRANCH>` to `development` when it exists on the remote, else `main`. Use the resolved values wherever a placeholder appears below.

This skill delegates no work to other roles. It reads the repo and writes the map, the verify command
and the config keys itself. Before any delegation the harness adds, Read the target role in full. In
Codex, pass only this stage's scoped inputs to a fresh native subagent. Read and apply the
Cross-harness delegation contract in `${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md`.

**Usage:** `/sdd:verify-kit [--refresh]`

Give the team one way to start the app, drive it and prove what it shows, so a change is verified
without a new script each time.

```
read the repo's surface → write the feature map → write the verify command → set the config keys
  → up, down, feature-map check → [Human gate]
```

| Flag | Effect |
|---|---|
| (none) | Build the map and the verify command from scratch, check them, then the Human gate |
| `--refresh` | Update only the map rows that the branch changed, and add rows for new routes, commands and menu entries |

## Step 1: Read the repo's surface

Read the docs (README, AGENTS.md, `docs/`), the route and page files under `<SOURCE_DIR>`, the
command entry points (`package.json` scripts, `Makefile`, `bin/`) and any menu definitions. Collect
the reach candidates: URL paths, commands and menu paths a user can get to. Do not edit anything yet.

## Step 2: Write the feature map

Write `.claude/verify/feature-map.md` (or `verify.featureMap` when it is already set). It is one
Markdown table with the columns Feature, Reach, Drive and Code, in that order:

| Feature | Reach | Drive | Code |
|---|---|---|---|
| Add an item to the cart | `/cart` then "Add" | `<cli> open /cart` | `src/cart/add.ts`, `src/cart/cart.tsx` |

- **Feature:** the name a user would use.
- **Reach:** how a user gets there (a URL path, a command, a menu path).
- **Drive:** the verify command invocation that opens or runs it.
- **Code:** one or more repository paths, comma-separated, each in backticks. Every path must exist.

Do not invent a row for a route, command or menu entry that the repo does not have.

## Step 3: Write the verify command

Write `.claude/verify/verify` as a POSIX sh or python3 script that uses only the standard
library. Use no GNU-only flags, so it runs the same on macOS and Linux. It has these subcommands:

- `up`: start the app with `<DEV_CMD>` in the background, wait until the dev URL answers, and exit 0 only then.
- `down`: stop what `up` started.
- `open <reach>`: go to the reach (a URL path or a command) and print what is there.
- `shot <name> [--scenario S]`: take a capture named `<name>` and record it with `proof.py add --scenario S --kind screenshot --file <capture>`.
  The script finds `proof.py` at `.claude/scripts/proof.py` (a flat install) first. When that file is absent, it runs the
  plugin copy at `${CLAUDE_PLUGIN_ROOT}/scripts/proof.py`. The skill resolves that plugin path once, when it writes the
  script, and writes the resolved path into the script as a literal string. The script never searches for it at run time.
- `run <command>`: run a command in the app's environment and print its output and exit code.

Read credentials from the variables named in `devServer.credentialEnv`. Never write a credential value
into the script or the map.

Then set two keys in `.claude/sdd/config.json`, keeping every existing key:

- `verify.cli`: `.claude/verify/verify`
- `verify.featureMap`: `.claude/verify/feature-map.md`

## Step 4: Check it

1. Run `<cli> up`. It must exit 0 and the dev URL must answer.
2. Run `<cli> down`. It must stop the app.
3. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/feature-map.py check`. It must exit 0.

A `FAIL:` line names the row that is wrong (a missing path, a missing column). Fix that row and run the
check again. If `up` cannot start the app (no dev command), stop and say so in the report. Do not
report the kit as working without these three results.

## Human gate

Show the map and the verify command. Ask the person to confirm that each Reach is a path a user takes
and that each Feature is named the way the team names it. Ask before you overwrite a `verify.cli` or
`verify.featureMap` key that is already set. Install nothing.

## Step 5: Refresh (`--refresh`)

1. Run `git diff --name-only <DEV_BRANCH>...HEAD`.
2. If it works, update the rows whose Code paths appear in that list. Add one row for each route,
   command or menu entry the diff adds.
3. If `git diff` fails (no git, no base branch), say so and review every row.
4. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/feature-map.py check` again.

`--refresh` ends at the Human gate too.

## Constraints

- Never invent a route, command or menu entry. Every row points at code that exists.
- Never report the kit as working without `up`, `down` and `feature-map.py check` passing.
- Never leave the app running after the check: `down` must run.
- The verify command uses POSIX sh or python3 with the standard library only, and no GNU-only flags.
- Never write a credential value into the map, the command or the config.
- Never install a tool to drive the app. Use what the project already runs.

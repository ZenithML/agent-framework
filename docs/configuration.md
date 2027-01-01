# Configuration

**You do not have to configure anything.** Install the harness and run `/sdd:ship <what you want>`. It finds the
repository's own commands, picks how much work a change needs, and tells you both.

`detect.py show` prints what it found:

```bash
python3 .claude/scripts/detect.py show
```

Two settings are worth knowing. Both go into `.claude/sdd/config.json`, and both are optional:

```json
{
  "pipeline": { "effort": "auto" },
  "review": { "sensitivePaths": ["src/auth/**", "db/migrations/**"] }
}
```

Everything else is on the [advanced page](advanced-configuration.md).

## Effort in `/sdd:ship`

One setting moves a run between a small fix, an ordinary feature and a risky change:

| Effort | Use for | Runs | Time limit |
|---|---|---|---|
| `light` | small fixes, UI tweaks, docs | the `fast` profile: change, tests, diff review, CI | 60 minutes |
| `standard` | ordinary features | short spec and design with one critic round, one critique and QA pass for up to 3 tasks, exploratory QA when a UI or a command changed | 180 minutes |
| `thorough` | several domains, hard to undo, sensitive files | longer docs, critique and QA per task, exploratory QA | 360 minutes |

You do not have to choose. The session picks a level for each change and says why in one line. Add
`--effort light|standard|thorough` to choose for one run, or name another level at any time.
`"pipeline": { "effort": "standard" }` fixes it for a repository.

Two things raise a level that you did not set with a flag:

- **A sensitive file.** Such a change runs at `thorough` (see [Sensitive files](#sensitive-files)).
- **Size.** A `light` run whose change grows past `pipeline.lightMaxLines` (default 200, added plus removed)
  asks whether to go on at `standard`. In our own merged pull requests, larger changes needed a later fix
  about twice as often. With `--autonomous` it goes on at `standard`.

Both are checked again on the real change before the review. When you say "stay", the run stays and asks only
about something new. With a flag you get a note, not a question.

`effort.py` counts fix rounds and active minutes, so a run cannot argue its way past them. Time spent
waiting for you does not count, and a silence of more than an hour, such as a night with the computer asleep, counts
as one hour. At the limit the run asks whether to go on; with `--autonomous` it finishes
the required stages without more fix rounds. The pull request gets a Cost table with minutes, fix rounds and,
when the host reports them, tokens per stage. Each review pass also records what it found, in a Found column.

## Sensitive files

A change to a sensitive file runs at `thorough` and gets Risk tier `high` in its pull request. Without a setting, a
built-in list is used: sign-in, payments, secrets, database migrations, and release or deploy workflows, but not
documentation or tests. `detect.py show` prints it.

`review.sensitivePaths` replaces that list with your own glob patterns (`**` crosses folders). `[]` turns it off.

## Commands the harness finds

For `install`, `test`, `lint`, `typecheck`, `build` and `dev`, the first of these is used:

1. the setting `commands.<name>`, when there is one
2. a target of that name in a `Makefile` or `justfile` at the root
3. a script of that name in `package.json`, run with npm, pnpm, yarn or bun by the lock file
4. for `test`: pytest, `unittest`, `go test` or `cargo test`; for `lint`: a linter the repository has set up

In a repository with several parts, such as a Python service beside a web app, each part uses its own. Before a pull
request, a type check found in a subfolder runs only when the change touches that folder. When a change elsewhere can
break it, let CI run it, or set `commands.typecheck`, which always runs.

## Which tests run, and when

While a change is built, only the tests of the task at hand run. At the end, before the push, a script runs the tests
once:

- **Your CI tests pull requests:** it runs only the tests that the change affects, and CI checks the rest. The script
  sees this in `.github/workflows/` or `.gitlab-ci.yml`; a workflow that only lints or deploys does not count.
- **No such CI:** it runs the whole test command.

To run everything here anyway, say so ("run all tests") or pass `--tests full` to `/sdd:ship` or `/sdd:create-pr`.
`--tests affected` does the opposite. By hand: `python3 <plugin>/scripts/evidence.py tests --scope full`.

A test is affected when it changed, when it imports or names a changed file, or when it is named after one. Jest, Vitest
and Go use their own imports. A runner that cannot run single tests, such as `cargo test` or an unknown script, runs in
full. When your own test command already picks tests (`--affected`), it runs as it is. A test that depends on the change
in a way no import or name shows is left to CI: a red CI run goes back to be fixed, as before.

## The linter

The linter is an ordinary command. A script finds it and runs it once before the pull request opens and again after
a later fix. No model judges style.

| Linter | Found by |
|---|---|
| ESLint, Biome | their config file |
| Ruff, Flake8 | their config file, or their section in `pyproject.toml`, `setup.cfg` or `tox.ini` |
| golangci-lint | `.golangci.*` |
| Clippy | `clippy.toml`, or `[lints.clippy]` in `Cargo.toml` |
| RuboCop | `.rubocop.yml` |

- **Only the parts that the change touches** are checked.
- **Only new problems count.** When the linter already failed before the change, it runs on the base too and the
  old problems are left out.
- **No linter:** nothing runs and nobody asks you to add one. The harness installs no linter and no git hook. A
  hook the repository already has keeps working.
- **Set up but not installed here:** the pull request says so in one line, and CI decides.

## Warnings

A warning means that you have to do something, for example that no tests were found. Optional checks that are off
do not warn, and the pull request does not mention them.

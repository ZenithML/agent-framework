# Installation

Pick the method that matches your situation:

| Your situation | Method |
|---|---|
| **You just want it to work** — locally, on claude.ai/code, and in CI — with no install step that can silently skip on a fresh VM | **[Flat copy](#flat-copy-recommended)** (recommended) |
| You want every session to fetch the harness from GitHub, pinned or tracking `main` | **[GitHub marketplace](#github-marketplace)** |
| You want a frozen copy committed to your repo, pinned to a version, with no GitHub access needed at runtime | **[Vendored copy](#vendored-copy)** |
| You want to try it in a project, and its worktrees, without committing anything yet | **[Flat copy with `--local`](#trying-it-locally-without-committing)** |

All three end the same way: run the onboarding skill once, then the **ship** skill to start the
pipeline. They differ only in *how the skills get into your repo*. Every method is exercised in
CI by [`tests/install-paths.sh`](../tests/install-paths.sh).

> **Command names differ by method.** Flat copy installs the skills **without** the `sdd:`
> namespace but with an `sdd-` prefix, so you invoke them as `/sdd-ship`, `/sdd-spec`, `/sdd-init`
> (game-art skills get `game-art-`: `/game-art-frames`; ui-design skills get `ui-design-`: `/ui-design-look`). The marketplace and vendored
> methods install them as a **plugin**, which keeps the namespace: `/sdd:ship`, `/sdd:spec`,
> `/sdd:sdd-init`. (The `sdd-init` name avoids clashing with Claude Code's built-in `/init`.)

A host that runs sessions for you can also load the plugin (`claude --plugin-dir plugins/sdd`) with
nothing added to the repository: see
[Config and specs outside the repository](advanced-configuration.md#config-and-specs-outside-the-repository).

After installing, you can start: [Configuration](configuration.md) says what works without settings.

---

## Flat copy (recommended)

Copies the harness (skills, agents, standards, templates, config schema, and the SessionStart
hook) straight into your project's `.claude/` directory. They become ordinary committed files,
so **every session type loads them unconditionally**. There's no marketplace and no install step
to go wrong on a cloud VM.

**Step 1: get a checkout of this harness** (anywhere on your machine):

```bash
git clone https://github.com/zenithml/agent-framework.git
cd agent-framework
```

**Step 2: install it into your project.** Point the script at your project's root (add
`--dry-run` first if you want to preview, and `--with-game-art` to include the game-art plugin;
`--with-render` still works, it is the plugin's former name). Add `--with-ui-design` for the
ui-design plugin (`/ui-design-system`, `/ui-design-icons`, `/ui-design-look`); the two flags combine:

```bash
./scripts/install-skills.sh /path/to/your-project
```

The script does these things:
- copies `plugins/sdd/{skills,agents,standards,templates,config,hooks}` into
  `<your-project>/.claude/`
- rewrites the plugin's `${CLAUDE_PLUGIN_ROOT}` paths to repo-relative `.claude/` paths, and
  `/sdd:<skill>` references to `/sdd-<skill>` (flat-installed skills have no namespace; every skill
  is renamed with its plugin prefix, so none shadows a Claude Code built-in)
- declares the SessionStart hook in `.claude/settings.json`
- symlinks `.agents/skills` to `.claude/skills`, so Antigravity (`agy`) and Codex discover the skills
  too (foreign symlinks and existing directories remain intact, with a warning)
- seeds a root `AGENTS.md` routing map only when absent; existing project guidance stays intact
- with `--harness codex`, also wires up Codex (see [Using Codex](#using-codex))
- writes a `.claude/sdd/.harness-version` stamp and a `.claude/sdd/.harness-manifest` that
  records each installed file's hash, so a later re-run can tell your edits from upstream changes

It refuses to write into a `.claude/` it didn't create unless you pass `--force`. With `--force`
it installs alongside your own skills and leaves them untouched.

**Step 3: commit the files in your project:**

```bash
cd /path/to/your-project
git add AGENTS.md .gitignore .claude/ .agents/   # plus .codex/config.toml if MCP is configured
git commit -m "chore: install sdd harness"
```

**Step 4: open Claude Code in your project and run `/sdd-init`.** Then run `/sdd-ship <feature>` to
start the pipeline.

**To update later:** `git pull` in your harness checkout, re-run
`./scripts/install-skills.sh /path/to/your-project`, and commit. The re-run updates harness
files you have not edited and deletes unedited files a newer version no longer ships. The game-art
skills (`--with-game-art`, formerly `--with-render`) are installed only when you pass that flag. A
re-run without it removes the unedited game-art and `render-*` skills and keeps the ones you edited,
so pass the flag on every run that should keep them. Only a run with the flag moves an old `render-*`
skill to its `game-art-*` name. The ui-design skills work the same way with `--with-ui-design`.
Files you **have**
edited since the last install are kept. If upstream changed one of those too, the new upstream copy
is written to `.claude/sdd/upstream/<path>` for you to merge by hand (don't commit that directory),
or pass `--overwrite-local` to take the upstream version. Unresolved incoming copies survive
subsequent reruns until reconciled. Customized retired files remain
tracked so an explicit later `--overwrite-local` can retire them. An install from before the manifest
existed has no record of your edits, so its first re-run overwrites them. Check `git diff` after
that run.

**To check whether an install is behind** without changing anything, run:

```bash
./scripts/install-skills.sh --status /path/to/your-project
```

It compares the project's install with this checkout and lists what a re-run would add, update
or remove, an out-of-date short-lived files block, the local edits it would keep, conflicts
(edited locally and changed upstream), copies still waiting in `.claude/sdd/upstream/`, and Codex
MCP drift when `.codex/config.toml` exists. It exits `0` when a re-run would change nothing, `3`
when an update is available or a merge is pending, and `2` when the project has no harness
install, so a scheduled CI job in the consumer
repository can flag drift. An install with the game-art or ui-design plugin is detected automatically.

### Upgrading from before 0.20

Flat installs before 0.20 used unprefixed skill names (`/ship`). From 0.20 every skill carries its
plugin prefix (`/sdd-ship`, `game-art-frames`). Re-running the installer over a project with a
`.harness-manifest` moves the old `.claude/skills/<skill>/` directories to the prefixed names
automatically (keeping local edits, and setting `name:` in an edited `SKILL.md`), and prints
`Renamed skills/<skill>/ -> skills/<flat>/` for each. Without a manifest, or when an old directory
holds files the installer did not move, it is left in place and a warning on stderr names it:
delete those leftovers once you have kept what you need. Then update your `AGENTS.md` and docs
from `/ship` to `/sdd-ship` (and likewise for the other skills).

### Trying it locally, without committing

To evaluate the harness in a project before the team agrees to adopt it, add `--local`:

```bash
./scripts/install-skills.sh --local /path/to/your-project
```

It installs the same flat copy, with three differences, so `git status` stays clean and there
is nothing to commit:
- every path it writes is added to the repository's `.git/info/exclude` (not the shared
  `.gitignore`); that file lives in the common git directory, so linked worktrees share it
- the SessionStart hook goes into `.claude/settings.local.json` instead of `.claude/settings.json`
- no `AGENTS.md` is seeded

It refuses to run if git already tracks any of those paths, because it would then change
committed files; install without `--local` and commit instead. The target must be the root of
a git working tree.

**Worktrees.** A linked worktree has its own `.claude/`. When git tracks nothing under the
project's `.claude/`, `--local` also excludes `.claude` itself, so you can install once and
point each worktree at that copy:

```bash
ln -s /path/to/your-project/.claude /path/to/worktree/.claude
```

Updating the one install then updates every worktree. Alternatively, run `--local` against each
worktree for an independent copy. Files the pipeline writes outside `.claude/`, such as specs
under `docs/`, are not excluded: add them to `.git/info/exclude` yourself if they should stay
private too.

To adopt the harness later, delete the `--local` block from `.git/info/exclude`, move the hook
into `.claude/settings.json` (or re-run without `--local`), and commit as in Step 3.

### Short-lived files stay out of git

The installer writes one managed block that ignores the pipeline's working files:

```gitignore
# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>
docs/specs/*/tasks.md
.review/
.claude/sdd/upstream/
# <<< sdd harness: short-lived files <<<
```

- `docs/specs/*/tasks.md` is each domain's task checklist. It is a local working file, never
  committed. `docs` is `docs.root` from `.claude/sdd/config.json` (see
  [Advanced configuration](advanced-configuration.md)), so a project that uses another root gets that root in the pattern.
- `.review/` holds review findings from `/review-diff`.
- `.claude/sdd/upstream/` holds incoming upstream copies waiting for a hand merge (see
  under [Flat copy](#flat-copy-recommended), "To update later").

A flat install writes the block to `.gitignore`. With `--local` it writes the same block to
`.git/info/exclude` instead and leaves `.gitignore` alone.

Re-running the installer keeps exactly one block: it replaces the block in place and leaves every
other line of `.gitignore` as it was, including your own ignore rules. If the markers are broken
(a start marker without its end, or two blocks), the installer prints a warning, names the file,
and leaves it unchanged.

The installer never untracks files. If any of these paths were committed before the block existed,
it prints how many are still tracked and the command that would untrack them:

```
2 short-lived file(s) are still tracked; untrack them with:
git rm -r --cached -- '.review/findings.json' 'docs/specs/a/tasks.md'
```

Running the command removes the files from git but keeps them on disk. Run it yourself, and only
when you mean it. To untrack old checklists in one commit:

```bash
git rm -r --cached -- 'docs/specs/old-feature/tasks.md' 'docs/specs/other-feature/tasks.md'
git commit -m "chore: stop tracking local task checklists"
```

### Using Codex

`./scripts/install-skills.sh --harness claude,codex /path/to/your-project` (the `claude` entry is
implied, since `.claude/` stays the one canonical copy). A project can serve Claude Code, `agy` and
Codex at once. Codex has no plugin marketplace path here; flat copy is the supported route.

| Piece | Claude Code | Codex |
|---|---|---|
| Rules | `AGENTS.md` | `AGENTS.md` (same file) |
| Skills | `.claude/skills/` | `.agents/skills/`, a symlink to `.claude/skills/`; invoke with `$sdd-ship`, `$sdd-init` or `/skills` |
| Subagents | Registered roles from `agents/*.md` | Native generic subagents receive the full canonical `.claude/agents/*.md` and scoped stage inputs; no generated role copies |
| MCP servers | `.mcp.json` | `.codex/config.toml`: the installer mirrors `.mcp.json` into a marked `[mcp_servers.*]` block and leaves the rest of the file alone |

Each dispatcher reads its canonical role Markdown in full before spawning. Codex uses fresh
native context, passes the complete role including frontmatter and handoff contract, and
supplies only the inputs permitted for that stage. Nested planner and publisher
calls follow the same procedure. Claude tool names map to native operations, and Codex
reads `.claude/sdd/model-tiers.json` and resolves the target role's tier for OpenAI,
with an optional `provider_defaults.openai` role override, when the host supports it,
falling back to the session model when resolution or support checks fail. If native
subagents are unavailable, report that limitation instead of substituting self-review.

Codex role restrictions are advisory instructions under the caller's environment permissions.
No Codex per-role sandbox or tool allowlist is installed; in particular, source-blind QA is
not enforced by a generated agent configuration. Claude Code retains its declared role tools.
Edit `.claude/sdd/model-tiers.json` to change defaults for a whole tier. Add a partial
`provider_defaults` mapping to one role for an exception. These local edits are preserved
on updates by the installer. Anthropic catalog or override changes also require updating
the affected legacy role `model` fields for older Claude tooling.
Read the installed `.claude/standards/agent-pipeline.md` for the complete delegation contract.

Existing `.codex/agents/` files are left untouched, including legacy generated files. The
installer warns about those legacy copies; review and retire them manually after checking
for customizations. The pipeline no longer uses registered Codex roles. Likewise, a flat
install warns about an enabled `sdd@...` plugin without changing its registration: disable
that duplicate pipeline after review, preserving other plugins, permissions and hooks.

The Claude SessionStart hook remains Claude-specific. Flat onboarding retains the existing
snapshot, avoids adding plugin registrations, and preserves `AGENTS.md` and project config.
A new project receives a shared routing map; existing project instructions are never replaced
by the installer. Restart or reload the client if new skills are absent from discovery.

In this framework source checkout, both `.claude/skills` and `.agents/skills` link directly
to `plugins/sdd/skills`, and `.claude/agents` links to `plugins/sdd/agents`. Starting Claude
from the repository root exposes `/ship`, `/spec`, etc. as project skills (source names; a flat consumer install uses `/sdd-ship`, `/sdd-spec`) without a plugin
install; Codex discovers the same canonical files. The source project's settings disable
`sdd@sdd-harness`, preventing a globally cached older plugin from replacing or duplicating
these project skills. Consumer marketplace and vendored routes below retain `/sdd:` names.

The root `AGENTS.md` explains source path resolution: `${CLAUDE_PLUGIN_ROOT}` refers to
`plugins/sdd` and plugin command examples use the unnamespaced project equivalent here.
No flat snapshot needs to be installed into the framework itself. Consumers keep the
`.claude/` canonical layout described above. After updating an existing source-checkout
session, restart Claude or run `/reload-skills`, then check `/skills` for `ship`, `spec`,
`review-diff`, and `triage-pr`.

`python3 -m unittest discover -s tests -p test_source_discovery.py` exercises actual Claude
startup with an empty configuration directory and no credentials or MCP servers. It checks
the reported skill and role inventories before the expected unauthenticated model result;
no model call is needed. CI installs Claude before running this regression test.

### Shared MCP configuration

Keep server definitions in the project's `.mcp.json`; it is the single source of truth.
With `--harness codex`, installation synchronizes those definitions into a marked block of
`.codex/config.toml` and installs a reusable helper. MCP sync requires Python 3.11+ (or the `tomli`
package on older Pythons) and no other packages. It makes no connections and does not authenticate.

After editing, adding or removing servers in `.mcp.json`, run from the consumer root:

```sh
python3 .claude/sdd/sync_mcp.py
python3 .claude/sdd/sync_mcp.py --check  # nonzero on drift; writes nothing
```

The helper preserves unrelated Codex settings and manual servers. Same-name manual entries
must be reconciled into `.mcp.json` first; they are never overwritten. Missing/empty source
removes only the managed servers. Malformed input fails before writing.
HTTP and stdio are supported. `Bearer ${TOKEN}` becomes `bearer_token_env_var`, bare
header `${TOKEN}` becomes `env_http_headers`, and stdio `TOKEN: "${TOKEN}"` becomes
`env_vars`. No environment values are read or written. A server Codex cannot express
(another transport such as SSE, a field such as `headersHelper`, or other interpolation) is
left out of the managed block with a warning naming the server, and the rest still sync. If
Codex needs that server, write its `[mcp_servers.<name>]` table by hand outside the managed
block; a hand-written entry for a skipped server is not treated as a conflict.
Keep credentials outside committed configuration. OAuth login remains per client, for example
`codex mcp login atlassian`. Trust the project so Codex loads `.codex/config.toml`, then restart
or reload the client to pick up changed servers. Commit the helper and generated MCP block;
edit server definitions only in `.mcp.json`.

## GitHub marketplace

Each session fetches the plugin from GitHub. That fetch is an install step, and it can silently
skip on a fresh claude.ai/code or CI VM, so prefer [flat copy](#flat-copy-recommended) if
reliability there matters. You don't need a checkout of this repo; you only edit one file. The
repository is public, so no GitHub token is needed.

**Step 1: add two keys to your project's `.claude/settings.json`** (create the file if it does
not exist), then commit it so every teammate and CI session inherits the plugin:

```json
{
  "extraKnownMarketplaces": {
    "sdd-harness": {
      "source": { "source": "github", "repo": "zenithml/agent-framework" }
    }
  },
  "enabledPlugins": {
    "sdd@sdd-harness": true,
    "game-art@sdd-harness": true,
    "ui-design@sdd-harness": true
  }
}
```

Omit the `game-art` line for projects with no visual output, and the `ui-design` line for projects
with no web UI. Add `"ci-runner@sdd-harness": true`
for the `/ci-runner:setup` skill; the `ci-runner` command itself is installed with
`plugins/ci-runner/install.sh` from a checkout (see its [README](../plugins/ci-runner/README.md)).

To pin an exact version, add a `ref` to the source. Without one, the repo tracks the default
branch and picks up updates automatically:

```json
"source": { "source": "github", "repo": "zenithml/agent-framework", "ref": "v0.6.0" }
```

**Step 2: open Claude Code in your project and run `/sdd:sdd-init`.** Then run
`/sdd:ship <feature>` to start the pipeline.

> **Warning:** Do not add a directory marketplace for `sdd-harness` to your global
> `~/.claude/settings.json` unless you intend every local repository to resolve `sdd-harness`
> to that path. Claude Code keeps one source per marketplace name per machine.

---

## Vendored copy

Commits a frozen copy of the plugin into your repo (under `.claude/vendors/`) and enables it
through a *local* marketplace. It works offline and pins an exact version with no GitHub access
at runtime. Like the marketplace method, and unlike flat copy, the skills stay namespaced:
`/sdd:ship`, `/sdd:sdd-init`.

**Step 1: get a checkout of this harness** (anywhere on your machine):

```bash
git clone https://github.com/zenithml/agent-framework.git
cd agent-framework
```

**Step 2: vendor it into your project** (add `--dry-run` first to preview):

```bash
./scripts/vendor.sh /path/to/your-project
```

The vendor key defaults to your project's directory name (override it with `--name`). For a
project at `/home/alice/my-repo`, the script does three things:
- copies the plugin into `<your-project>/.claude/vendors/my-repo/`
- names that local marketplace `my-repo`
- updates `<your-project>/.claude/settings.json` to register the marketplace and enable
  `sdd@my-repo`

**Step 3: commit the files in your project:**

```bash
cd /path/to/your-project
git add .claude/
git commit -m "chore: vendor sdd plugin"
```

**Step 4: open Claude Code in your project and run `/sdd:sdd-init`.** Then run
`/sdd:ship <feature>` to start the pipeline.

**To update later:** `git pull` in your harness checkout and re-run
`./scripts/vendor.sh /path/to/your-project`. It is idempotent and overwrites the previous copy.

# agent-framework

An open-source framework of reusable [Claude Code plugins](https://code.claude.com/docs/en/plugins)
for driving software work with an agent.

| Plugin | For |
|---|---|
| **`sdd`** | The pipeline — **spec → plan → implement → QA → publish**, with embedded critic gates and a TDD implement loop |
| **`game-art`** (formerly `render`) | Game art and perceptual work: an art director (art direction, asset list, a 2D, 3D or mixed world, 3D models in Blender, 2D and UI art, pixel characters that walk, levels that can be walked, their materials, light and shadow, PC and VR budgets), a review of a picture that names what is missing, visual verification (capture, frames, tune, traps) and code-driven 3D & audio (DCG). The art skills need `uv`; characters need Blender 5.2+, levels Node.js 18+, painted images an Antigravity sign-in |
| **`ui-design`** | UI of any web app: one `DESIGN.md` that every screen follows, colour drift, an SVG icon set, and pictures of real pages at desktop and phone width, light and dark. Needs no other plugin |
| **`ci-runner`** | CI on your own machine — a `ci-runner` command that installs a self-hosted GitHub Actions runner and switches a repo between it and GitHub-hosted runners |
| **`learn`** | Learning with an AI tutor — an evidence-based learner model, placement, session planning, Socratic tutoring and objective grading; first subject pack: cyber resilience (SOC, SIEM, NDR) |

## How it works

`/sdd:ship <feature>` takes one sentence to an open pull request. Your session writes the spec and
design with you; separate agents with their own limited context implement, review and test it.

![The lifecycle: agree what to build (spec, your approval, plan), build each task (tests then code, review, QA that never sees the code), then check the whole change and ship it (exploratory QA, diff review, pull request, your merge)](docs/assets/how-it-works/01-lifecycle.excalidraw.svg)

[How it works](docs/how-it-works.md) has the full set of diagrams: each stage, retry budgets,
profiles, what each agent can see, installing and upgrading, and layering a private platform on
top.
New to the pipeline? [The pipeline, stage by stage](docs/pipeline-stages.md) walks through each
stage and what it is for, and [Reviewing the pipeline's work](docs/reviewing.md) says what to
check before you approve a spec or merge a PR.

**Framework, not a hosted service.** Everything runs inside your own Claude Code sessions and
your own repository. No account, server or external infrastructure is required.

## Tech stack

The plugins are Markdown skills, agents and standards for Claude Code, plus a JSON config schema.
The installers, gates and tests are Bash and Python 3 (standard library only). The development plugins are
stack-agnostic: each consuming repo describes its own toolchain in `.claude/sdd/config.json`.

## Getting started

Copy the harness into your project and commit it:

```bash
git clone https://github.com/zenithml/agent-framework.git
./agent-framework/scripts/install-skills.sh /path/to/your-project
cd /path/to/your-project && git add AGENTS.md .gitignore .claude/ .agents/ && git commit -m "chore: install sdd harness"
```

The install also ignores the local task checklists, reviews and upstream copies; see
[Short-lived files stay out of git](docs/installation.md#short-lived-files-stay-out-of-git).

To also wire the project for Codex, add `--harness claude,codex`. Skills are exposed through a
symlink, native subagents read the canonical Markdown roles, and MCP definitions are synced
from `.mcp.json`; see [Using Codex](docs/installation.md#using-codex). `agy` is covered by default.

Then open Claude Code in your project, run `/sdd-init` once, and `/sdd-ship <feature>` to start the
pipeline. To install through the GitHub marketplace or as a vendored copy instead, see
[Installation](docs/installation.md).

## Working on this framework

Launch Claude or Codex from this checkout's root. Discovery links expose the canonical
`plugins/sdd/skills` to both clients, and `.claude/agents` exposes the canonical roles to
Claude. Use `/ship` in Claude or `$ship` in Codex; no plugin installation is needed for
this source checkout. Consumer plugin installations still use `/sdd:ship`.

## Documentation

| Guide | Covers |
|---|---|
| [How it works](docs/how-it-works.md) | Diagrams of the pipeline, agents, context isolation, profiles, upgrades and layering |
| [The pipeline, stage by stage](docs/pipeline-stages.md) | Each stage and gate of a `/sdd-ship` run: purpose, who does it, what it leaves, when it asks you |
| [Reviewing the pipeline's work](docs/reviewing.md) | What to check in the spec, design, tests, QA evidence, diff review and pull request |
| [Installation](docs/installation.md) | Flat copy, GitHub marketplace and vendored copy, and how to update each |
| [Plugins](docs/plugins.md) | What `sdd`, `game-art`, `ui-design` and `ci-runner` contain, and every skill |
| [Configuration](docs/configuration.md) | What works without a config, effort levels, sensitive files, the linter |
| [Advanced configuration](docs/advanced-configuration.md) | Every other setting, `sdd-init`, the CI ledger check, running from another host |
| [Branching](docs/branching.md) | GitHub Flow (default), trunk-based and Gitflow |
| [Docs index](docs/INDEX.md) | Standards, research, and everything else in `docs/` |

## Contributing, license and security

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local development, the checks to run, and
versioning. The project is licensed under the [Apache License 2.0](LICENSE), and contributions
are accepted under the same license. To report a vulnerability, follow [`SECURITY.md`](SECURITY.md)
rather than opening a public issue.

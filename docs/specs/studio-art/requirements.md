# Studio: 2D art, and a name that fits — Requirements

**Status:** Approved
**Last Updated:** 2026-12-27

## Problem Statement

The `render` plugin checks visual work and builds 3D models and sound in code, but it cannot make 2D
art: no sprites, icons or illustrations. Its name describes only the checking half. Good open-source
tools for the missing part exist, and they can run on subscriptions a user already has.

## Goals

- With one skill, an agent can make pixel art of 8 to 48 px itself, and painted images through the user's own
  Antigravity (`agy`) sign-in.
- Our commands never use a provider API key and never start a paid route.
- Every raster asset passes a check command before it is used, and every asset, SVG included, has a row in `ASSETS.md`.
- Upstream tools run at pinned commits and are cited in one table; none of their code is copied here.
- The plugin is called `studio`. An existing `render` install is moved over and keeps its local edits.

## Out of Scope

- Video and image-to-video animation (needs Grok or a paid key).
- Making every feature work on every provider: painted art relies on Antigravity.
- Engine import (Godot, Unity), and replacing `dcg` with Blender.
- Renaming the `render` key in `.claude/sdd/config.json` (a breaking schema change).
- Moving `zenith-agent-platform` to the new name; it pins an older release and is not affected.

## User Stories & Acceptance Criteria

### Story 1: pixel art without another model call
**Given** an agent wrote a character grid (a palette and rows of keys)
**When** it runs the pixel command on that file
**Then** the output folder holds the PNG frames, an enlarged preview and a report. A grid that breaks a rule exits non-zero and names the frame and row.

### Story 2: painted art on the Google plan
**Given** `agy` is installed and signed in
**When** the agent runs the paint command with a prompt and an output path
**Then** a PNG and a report with the prompt and provider are written there.

**Given** `agy` is missing, signed out or out of image quota
**When** the agent runs the paint command
**Then** it exits non-zero with upstream's reason, writes no PNG, and tries no other provider and no second time.

### Story 3: no paid route
**Given** variables that hold provider keys are set (the design lists the names)
**When** any command runs
**Then** the upstream tool does not see them.

**Given** an option that names another provider, a paid batch or credits (the design lists them)
**When** any command runs with it
**Then** it exits 2, names the option, and starts nothing. Spending AI credits after the plan's quota is a
switch in the user's own Antigravity account that we cannot read; doctor and the skill say so.

### Story 4: know what works here
**Given** any machine with Python
**When** the agent runs the doctor command
**Then** it prints one line per route (local tools, Claude, Antigravity) that says ready, or what to do, and makes no
image. It exits 0 when `uv` is there and 1 when it is not.

### Story 5: check before use
**Given** image files and a size, transparency or colour limit
**When** the agent runs the check command
**Then** it exits 0 when all pass, else non-zero naming the file and the limit.

**Given** a set of image files
**When** the agent runs the sheet command with an output path
**Then** that file shows all of them, enlarged and labelled, on one image.

### Story 6: the art skill
**Given** a user asks for a sprite, icon, texture or UI illustration
**When** the agent follows the skill
**Then** the skill has it write a style brief first; pick SVG, pixel or painted by the kind of asset; paint at most two images before
showing them to the user; run check; look at the asset in the real screen; and add a row to `ASSETS.md` with
file, tool and commit, prompt or grid, and licence. When Antigravity is itself the agent, it uses its own image
generator and follows the same steps.

### Story 7: rename without breakage
**Given** a project with `render@sdd-harness` enabled
**When** it updates the marketplace
**Then** the marketplace's `renames` map sends `render` to `studio`.

**Given** a flat install made with `--with-render`
**When** the new installer runs with `--with-studio` or `--with-render`
**Then** `render-*` skills move to `studio-*` with local edits kept. When the `studio-*` file already exists, an unedited old
file is removed, and an edited one stays with a warning.

**Given** a flat install under either name
**When** the installer runs with `--status`
**Then** it says that the studio plugin is included and lists what a re-run would change. The `render` key in `.claude/sdd/config.json` is read as before.

### Story 8: credit
**Given** the plugin's standards
**When** a reader opens the art standard
**Then** one table names each upstream project with author, licence, pinned commit and use, and the pins are the ones the script runs.

## Constraints

- Our script uses the Python standard library only. Every command but doctor needs `uv`; `pixel --subject` also needs a Claude sign-in
  and `paint` an Antigravity one. No configuration file is needed. macOS and Linux.
- Terms: only the unmodified `agy` binary in headless mode, for the person signed in.
- UI art meets WCAG 2.1 AA: text stays real text (1.4.5), meaningful graphics have 3:1 contrast (1.4.11) and a text
  alternative, decorative ones are hidden from assistive technology (1.1.1). The skill lists these as checks.

## References

- sprite-gen (Apache-2.0), awesome-gamedev-agent-skills (Apache-2.0), agent-sprite-forge (MIT), ply2d (MIT)
- [Antigravity FAQ](https://antigravity.google/docs/faq), [Claude Code plugin renames](https://code.claude.com/docs/en/plugins/host-marketplace)
- [`flat-skill-prefix`](../flat-skill-prefix/design.md), [`release`](../../standards/release/design.md)

# ui-design: one DESIGN.md that every screen follows — Requirements

**Status:** Approved
**Last Updated:** 2026-12-27

## Problem Statement

Agents that build screens guess colours, spacing and type, so an app drifts apart one change at a time. A
`DESIGN.md` at the repository root fixes the guessing, and Google publishes an open format for it with exact values
(design tokens) and a linter. Nothing here helps a person write one, notice when the code stops following it, or
look at the result. The parts we have sit in `game-art`, beside Blender and VR limits that a web app has no use for.

## Goals

- A new plugin, `ui-design`, works in any project with a web UI, game or not, and needs no other plugin.
- `system` writes `DESIGN.md` from what the app already does, or from a short talk with the user when there is no app.
- `icons` draws an SVG icon set with one grid, stroke and corner style, taken from `DESIGN.md` when it says so.
- `look` takes pictures of real pages at desktop and phone width, light and dark, and the agent reads them.
- One command says whether `DESIGN.md` is valid; one lists colours in the code that it does not define.
- No service or key beyond the agent's own subscription. Google's format and linter are cited; nothing is copied.
- `ui-design`, `game-art` and `sdd` do not name each other's skills or read each other's settings.

## Out of Scope

- Painted images and pixel art, 3D, and anything in `ART.md`: `game-art` keeps them.
- Moving `frames`, `tune` and `trap` out of `game-art`: they serve animated, canvas-like output that needs a frozen
  clock and fixed random numbers. `look` is for ordinary pages.
- Native mobile and desktop apps; Figma import or export; generating components.
- Fixing the colours that the drift command finds: it reports, the person or agent decides.
- A CI gate. Both commands have exit codes, so a repository can add one.

## User Stories & Acceptance Criteria

### Story 1: a DESIGN.md from an existing app
**Given** a repository with a web UI and no `DESIGN.md`
**When** the user runs `system`
**Then** the agent reads the theme sources (CSS variables, Tailwind theme, component styles), writes `DESIGN.md` in
Google's format with values that are used in the code, runs the lint command, and shows the user the palette and
open questions before calling it done. A value it had to choose itself is listed under `### Chosen, not found in the
code` at the end of the Overview section. No other file changes.

**Given** an app with a light and a dark theme
**When** the file is written
**Then** both are in it, as the `light` and `dark` groups under `colors` that the format describes; a one-theme app gets no groups.

**Given** text colours in the app that are below WCAG AA
**When** the file is written
**Then** the text pairs are `components` entries as in Story 2, the real values stay in the file, the lint command exits 1,
and the agent shows each failing pair with a passing value to choose. It does not change it unasked.

### Story 2: a DESIGN.md from scratch
**Given** a repository with no UI yet
**When** the user runs `system`
**Then** the agent asks at most three questions (what the product is, how it should feel, a reference), then writes the
same file with light and dark colours. Every text pair it uses is a `components` entry with a
`backgroundColor` and a `textColor`, per theme, because those are the pairs the linter checks, and all pass WCAG AA.

### Story 3: an existing DESIGN.md wins
**Given** a `DESIGN.md` already exists, in any format
**When** the user runs `system`
**Then** the agent does not rewrite it. It reports what the lint command says and proposes changes as a diff, which it
applies after a yes.

### Story 4: say whether the file is valid
**Given** a `DESIGN.md` in Google's format
**When** the lint command runs
**Then** it prints each finding with its place and the number of text pairs checked (a `components` entry with both
colours), or `contrast: no pair to check`. It exits 1 when there is an error or a pair below WCAG AA, and 0 otherwise.

**Given** no `DESIGN.md`, or one in which the linter finds no tokens (Google's linter reports such a file as clean)
**When** the lint command runs
**Then** it exits 2 and says that nothing was checked, and why.

**Given** Node or the network is missing
**When** the lint command runs
**Then** it exits 3, says what is missing, and does not report the file as valid.

### Story 5: find colours that drifted
**Given** a `DESIGN.md` in any format, and a folder or files (default: the repository)
**When** the drift command runs
**Then** it lists every colour value in the source files that `DESIGN.md` does not contain, with file, line and count, most used
first. The same colour in another notation (`#fff`, `#FFFFFF`, `rgb(255,255,255)`) counts as one. It exits 1 when it
found some, 0 when not, and 2 when `DESIGN.md` is missing or holds no colour.
It reads files that git tracks or would track, with the endings css, scss, less, html, js, jsx, ts, tsx, vue, svelte and astro, and skips
tests, minified files and `node_modules`, `vendor`, `dist` and `build` folders. A colour value is hex (3, 4, 6 or 8 digits), `rgb()`, `rgba()`, `hsl()` or `hsla()` with plain
numbers; opacity is ignored when comparing, but a see-through black or white is not reported. Named colours, `oklch()` and Tailwind classes such as `bg-red-500` are not found, and the output says so.
Outside a git work tree it walks the folder with the same endings and skips. When it read no source file it exits 2 and says so.

**Given** a line that says `design-ok`
**When** the drift command runs
**Then** that line is skipped.

### Story 6: look at the real page
**Given** a running app and one or more URLs or local HTML files
**When** the shoot command runs
**Then** it writes one full-page PNG per page, width (1440 and 390) and colour scheme (light and dark), and `report.json`, to the
folder given with `--out` (default: a new temporary folder, printed). The report has, per picture: console errors, HTTP status,
sideways overflow, a `cut` mark when the page is taller than 10,000 px and the picture stops there, and, at phone width, tap targets under 24 by 24 px. It exits 1 when a page did not load or answered 400 or more, 0 otherwise.

**Given** an app that picks its theme by a class, attribute or stored setting
**When** the shoot command runs with only the browser's colour scheme
**Then** light and dark pictures that are identical are reported as `dark: same picture as light`, and `--dark-class <name>` or
`--dark-attr <name=value>` sets it on the page's root element before the dark picture.

**Given** the pictures
**When** the `look` skill reports
**Then** the agent has opened every picture, names each problem with the picture and the `DESIGN.md` rule it breaks, and
does not say a screen is fine because the report is empty.

**Given** Playwright or its browser is missing
**When** the shoot command runs
**Then** it exits 3 with the install command, and installs nothing itself.

### Story 7: icons in one style
**Given** a list of icons, and `DESIGN.md` when there is one
**When** the user runs `icons`
**Then** the agent writes one SVG per icon on one grid (24 by 24), stroke width and corner style, coloured with `currentColor`, with no script, text, or outside
link in the file. They go to the app's existing icon folder, else `icons/`; an existing file is replaced only after a yes. It looks at a
sheet of all icons at 16, 24 and 48 px on light and dark before showing it to the user; without a browser it says the icons were not looked at.

### Story 8: install it
**Given** the marketplace, a flat install, or a source checkout
**When** the user picks `ui-design` (`ui-design@sdd-harness`, `install-skills.sh --with-ui-design`, `dev.sh --with-ui-design`)
**Then** the skills are `/ui-design:system`, `/ui-design:icons`, `/ui-design:look`, or `/ui-design-system`, `/ui-design-icons`,
`/ui-design-look` when flat. It can be installed with or without `game-art`, `--status` detects it, and an install
without the flag is unchanged. A re-run without the flag removes unedited ui-design files, as for `game-art`.

## Constraints

- Python 3.9 standard library for the lint and drift commands; Node 18 or later for the linter and pictures. macOS and Linux.
- Google's linter runs at a pinned version through `npx`. The format is alpha, so a version bump is a reviewed change.
- Text pairs that `system` chooses meet WCAG 2.1 AA (4.5:1 for normal text); failing pairs found in an app are reported, not hidden.
- The shoot command opens only the pages it is given, and never signs in or sends a form.

## References

- Format and linter: <https://github.com/google-labs-code/design.md>
- `docs/specs/game-art/`: the other half, and why `ART.md` and `DESIGN.md` are split.

---
name: system
description: Write or check the DESIGN.md that every screen of a web app follows — colours, type, spacing, corners and text pairs in Google's DESIGN.md format, taken from the app's theme or from a short talk. Use for "set up a design system", "write DESIGN.md", "our colours keep drifting". Does not trigger for drawing icons (use icons instead), looking at rendered pages (use look instead), or painted images, pixel art, game sprites and 3D, which this plugin does not make.
---

**Usage:** `/ui-design:system`

Order: look, read or ask, write, lint, drift, show, then one line for `AGENTS.md`. Run every
command from the project root.

Apart from `DESIGN.md`, change no other file. The only exception is the line in step 5.

## Step 1: Look before you ask

Look for `DESIGN.md` at the repository root and for a web UI in the code.

**If `DESIGN.md` exists, do not rewrite it**, whatever its format. Run step 4, report what the
commands say, and propose changes as a diff. Apply the diff only after a yes. Then stop, or go to
step 5 if the `AGENTS.md` line is missing.

## Step 2a: An app exists — read it

Read the theme sources: CSS variables, the Tailwind theme, theme objects in code, and the styles of
the main components (button, card, input, navigation).

- Write only values that the code uses.
- An app with a light and a dark theme gets `light` and `dark` groups under `colors`. A one-theme
  app gets no groups.
- A value that you had to choose yourself goes in a list under `### Chosen, not found in the code`,
  at the end of the Overview section. Leave the `### Chosen` list out when nothing was chosen.
- Each place where text sits on a colour becomes a `components` entry with a `backgroundColor` and a
  `textColor`, one per theme. The linter checks only these pairs.
- **Text pairs below WCAG AA (4.5:1): keep the real values** in the file. Show each failing pair
  with a passing value to choose. Do not change them unasked, in the file or in the code.

## Step 2b: No app yet — ask

Ask at most three questions, in one message:

1. What is the product, and who uses it?
2. How should it feel?
3. Is there a reference, such as a site, a product or an object?

Then write the file with light and dark colours. Every text pair you use is a `components` entry,
per theme, and all of them pass WCAG AA.

## Step 3: Write the file

A short, filled example:

````markdown
---
version: alpha
name: Pantry
colors:
  light:
    primary: "#8A3B12"
    on-primary: "#FFFFFF"
    surface: "#FBF7F0"
    on-surface: "#2B2118"
  dark:
    primary: "#F0A878"
    on-primary: "#2B1400"
    surface: "#1C1712"
    on-surface: "#F1E9DD"
typography:
  headline:
    fontFamily: Georgia
    fontSize: 28px
    fontWeight: 600
    lineHeight: 1.2
  body:
    fontFamily: system-ui
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
spacing:
  sm: 8px
  md: 16px
  lg: 32px
rounded:
  sm: 4px
  md: 8px
components:
  page-light:
    backgroundColor: "{colors.light.surface}"
    textColor: "{colors.light.on-surface}"
    typography: "{typography.body}"
  page-dark:
    backgroundColor: "{colors.dark.surface}"
    textColor: "{colors.dark.on-surface}"
    typography: "{typography.body}"
  button-light:
    backgroundColor: "{colors.light.primary}"
    textColor: "{colors.light.on-primary}"
    rounded: "{rounded.md}"
  button-dark:
    backgroundColor: "{colors.dark.primary}"
    textColor: "{colors.dark.on-primary}"
    rounded: "{rounded.md}"
---

## Overview

A calm recipe box, like a paper cookbook. One accent, plenty of space.

### Chosen, not found in the code

- Dark `on-primary`: the app had no text on its dark accent yet.

## Colors

Warm paper and ink. `primary` is for the one main action on a screen.

## Typography

Serif headlines, the system font for everything that is read at length.

## Layout

One column, 16px gutters on a phone, at most 720px wide.

## Elevation & Depth

Flat. A border or a change of surface shows depth.

## Shapes

Corners of 4px on inputs, 8px on buttons and cards.

## Components

Buttons and pages in both themes; see the tokens above.

## Do's and Don'ts

- Do use `primary` once per screen.
- Don't add a colour that is not in this file.
````

**Section order**, each present one as a `##` heading: Overview, Colors, Typography, Layout,
Elevation & Depth, Shapes, Components, Do's and Don'ts.

Icon style (stroke width, corners) goes in Shapes when the app has one.

## Step 4: Check

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/system/scripts/ui_design.py"
python3 "$S" lint
```

Exit 0 valid; 1 an error or a text pair below WCAG AA; 2 nothing was checked; 3 the linter did not
run (it needs Node 18 or later, and the network the first time). After 2 or 3, do not call the file
valid. Exit 1 is expected when the app's own pairs fail: show them, keep the values.

For an app, two warnings are expected: `'light.border' is defined but never referenced by any
component` (borders, status colours and other tokens with no text on them), and `No 'primary' color
defined` when no group of colours has a `primary`. Do not invent a pair or a colour to silence them.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/system/scripts/ui_design.py"
python3 "$S" drift
```

This lists colours in the code that `DESIGN.md` does not hold. Exit 0 none; 1 some; 2 nothing to
compare. In a new `DESIGN.md`, add the ones the app really means. Report the rest; do not edit the
code unasked. Name what the command says it does not check.

## Step 5: Show, then finish

Show the user the palette, the pairs that fail, what you chose yourself and your open questions. It
is not done before that.

Offer one line for `AGENTS.md`, and write it only after a yes:

```text
Before UI work, read `DESIGN.md`.
```

To see the screens, run `/ui-design:look`. For icons, `/ui-design:icons`.

## Credit

The format and the linter are Google's [DESIGN.md](https://github.com/google-labs-code/design.md),
under Apache-2.0. The format is alpha. The linter runs at a pinned version through `npx`; nothing
of it is copied here.

---
name: look
description: Take pictures of a web app's real pages at desktop and phone width, light and dark, read every one and report what breaks DESIGN.md. Use for "look at the page", "check the screens", "does it work on a phone", "check dark mode". Does not trigger for writing DESIGN.md (use system instead), drawing icons (use icons instead), or judging game sprites, pixel art, painted images or 3D scenes, which this plugin is not for.
---

**Usage:** `/ui-design:look {URLs or HTML files}`

Order: shoot, open every picture, report. Run every command from the project root.

## Step 1: Shoot

The app must be running; start it the way the project does. Give the pages to look at as URLs or
local HTML files.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/look/scripts/shoot.mjs"
node "$S" http://localhost:3000/ http://localhost:3000/settings
```

The command writes one full-page PNG per page, width (1440 and 390) and colour scheme (light and
dark), and `report.json`, to a new temporary folder that it prints (`--out DIR` to choose).

| Exit | Meaning |
|---|---|
| 0 | every page was pictured |
| 1 | a page did not load, or answered 400 or more |
| 2 | bad arguments or a missing file |
| 3 | Playwright or its browser is missing |

**Exit 3:** ask the user to install it with the command that was printed. Do not install anything
yourself.

**`dark: same picture as light`:** the app may set its theme by a class or an attribute. Find how in
the code, then shoot again with one of these:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/look/scripts/shoot.mjs"
node "$S" --dark-class dark http://localhost:3000/
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/look/scripts/shoot.mjs"
node "$S" --dark-attr data-theme=dark http://localhost:3000/
```

An app with no dark theme gives the same note; say that. An icon sheet made by `icons` gets no note.

## Step 2: Open every picture

Open every picture with your file reading tool, all widths and schemes. Then read `report.json`:
console errors, HTTP status, sideways overflow, `cut` (the page is taller than 10,000 px and the
picture stops there), and tap targets under 24 by 24 px at phone width.

A full-page picture has two limits. A fixed or sticky bar can appear in the middle of it, which is
not an overlap by itself. A page that scrolls inside a panel shows only its first screen: say that
the rest was not seen.

Compare the final URL with the one you asked for. A final URL that differs usually means a sign-in
page. Pages behind a sign-in are out of reach, because the command never signs in: say so, and do
not report on the sign-in page as if it were the page.

## Step 3: Report

Read `DESIGN.md` when there is one. For each problem name the picture and the `DESIGN.md` rule it
breaks:

```text
02-localhost-3000-settings-390-dark.png: the Save label is dark on dark; button-dark sets on-primary text.
```

A problem with no rule behind it (overlap, clipped text, overflow) is still a problem; say that no
rule covers it.

An empty report is not a pass: it only counts what a script can measure. Say a screen is fine only
for pictures that you opened and read.

Fix only what the user asked you to fix, then shoot again.

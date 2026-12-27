---
name: icons
description: Draw a set of SVG interface icons with one grid, stroke width and corner style, taken from DESIGN.md when it says so, then check them and look at them on light and dark. Use for "make icons for the app", "an icon set", "our icons do not match". Does not trigger for colours and type (use system instead), looking at pages (use look instead), or painted icons, pixel art, game sprites and 3D, which this plugin does not make.
---

**Usage:** `/ui-design:icons {the icons you need}`

Order: style, draw, check, look, show. Run every command from the project root.

## Step 1: Style

Read `DESIGN.md` when there is one, and take the stroke width, corner style and feel from it.
Then look at the app's existing icons and match them. With neither, use stroke width 2 with round
caps and corners, and say so.

The icons go to the app's existing icon folder; without one, to `icons/`. Replace an existing file
only after a yes.

## Step 2: Draw

One SVG per icon, named in lower case with dashes. Every file:

- one grid, 24 by 24: `viewBox="0 0 24 24"`;
- the SVG `xmlns` on the root element (without it the file does not show as an image);
- one stroke width and one corner style across the set;
- a `fill` on the root element (without one a shape is black);
- only `currentColor` or `none` as colours;
- no `<style>` element: set attributes;
- no script, no animation, no text, no image, no outside link.

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor"
     stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <path d="M5 12h14M12 5v14"/>
</svg>
```

## Step 3: Check and make a sheet

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/system/scripts/ui_design.py"
python3 "$S" svg icons/*.svg --sheet "${TMPDIR:-/tmp}/icons-sheet.html"
```

Use the folder from step 1. The sheet shows every icon at 16, 24 and 48 px on light and dark.
Exit 0 all pass; 1 a rule is broken (fix the named file); 2 no file or an unreadable one.

## Step 4: Look

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/look/scripts/shoot.mjs"
node "$S" "${TMPDIR:-/tmp}/icons-sheet.html"
```

Open the pictures of the sheet. Each icon reads at 16 px, looks the same weight as the others and
shows on light and dark. Fix what does not, then check again.

Without Node (`node: command not found`) or a browser (exit 3), say that the icons were not looked at. Ask the user to install
it; do not install it yourself.

## Step 5: Show

Show the user the sheet and the files. An icon that carries meaning needs a text alternative where
it is used; a decorative one gets `aria-hidden="true"`.

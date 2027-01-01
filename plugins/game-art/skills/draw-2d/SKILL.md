---
name: draw-2d
description: Make 2D game art and UI — sprites, pixel art, icons, seamless textures, concept images and UI illustrations — as SVG, a pixel grid or a painted image, checked before use. Use for "draw a sprite", "make an icon", "a texture" or "concept art". Does not trigger for 3D models (use model-3d instead), a whole asset list (use director instead), theme values of a running app (use tune instead), or sound (use dcg instead).
---

**Usage:** `/game-art:draw-2d {what to draw}`

Order: style brief, route, make, check, look at it in the real screen, record. Rules and
licences: `${CLAUDE_PLUGIN_ROOT}/standards/art.md`. Run every command from the project root.

## Step 1: Style brief

Write five lines before drawing: subject and use, size on screen in px, style and references,
palette, background (transparent or not). Add the file name in lower-case with dashes.
For UI and icons, take them from `DESIGN.md` at the repository root when it exists, and otherwise
from `ART.md`; all other art follows `ART.md`.

## Step 2: Pick the route

| What | Route |
|---|---|
| Flat icon, UI frame, button, shape that must scale | SVG written by hand |
| Sprite or icon of 8 to 48 px | pixel grid |
| Concept image, texture, illustration, larger icon set | painted (`paint`) |

A humanoid or four-legged animal of 32 to 128 px in a 2D or mixed world is a pixel character: use `/game-art:pixel-character`, not this skill. In a mixed world a standing humanoid is a pixel character with the idle movement. Other creatures are models in a mixed world and draw-2d sprites in a 2D world (birds, slimes). A figure under 32 px is a sprite drawn frame-by-frame in both worlds: animate it frame by frame, one `FRAME` block per frame; a clip has several frame blocks. Backgrounds are painted images.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" doctor
```

If **Antigravity is the agent** running this skill, use its own image generator instead of
`paint`, save the PNG to the target path, and follow every other step. Without `agy` there are no
painted images: use SVG or pixel art, or ask the user to install it from antigravity.google and
open `agy` once. Never switch to a service that needs an API key.

## Step 3a: SVG

Write the file with a `viewBox`, shapes and the palette's colours. Keep text out of the image:
labels stay real text in the page.

## Step 3b: Pixel art

Write the grid yourself, save it as `art/pixel/<name>.txt`. `PALETTE` lines are `<key>
<#RRGGBB|transparent>`; each `FRAME <name>` is followed by one row of keys per pixel row, all the
same length; `END` closes the file. 16 x 16 example:

```text
PALETTE
. transparent
k #1B1B2F
s #C9D1D9
h #8B5A2B

FRAME idle
................
..............kk
.............ksk
............kssk
...........kssk.
..........kssk..
.........kssk...
........kssk....
...k...kssk.....
...kk.kssk......
....kkssk.......
.....kkk........
....khhkk.......
...khh..k.......
..khh...........
..kk............
END
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" pixel --grid art/pixel/sword.txt --out-dir art/pixel/sword
```

The folder gets `frame-<name>.png` per frame, `preview-x<n>.png` (enlarged n times: x16 for
16 px, x10 for 24 px) and `report.json`. Read the preview. A broken grid exits non-zero and names
the frame and row; fix that row. Copy the frames you use to the asset folder.
`--subject "a red potion" --size 16` in place of `--grid` has Claude draw it in a run of its own;
prefer your own grid.

## Step 3c: Painted

The Antigravity image quota is small. Draft few: **at most two images** for one asset before you
show them to the user. Change a near-miss by editing it, not by painting again.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" paint --prompt "<subject, style, palette, view, plain background>" --aspect-ratio 1:1 --out art/concept/knight.png
python3 "$S" paint --prompt "same image, cape dark red, change nothing else" --ref art/concept/knight.png --out art/concept/knight-2.png
```

Options: `--transparent` (keyed from a magenta background), `--chroma-key green` for a subject
with magenta, `--aspect-ratio` 1:1 2:3 3:2 3:4 4:3 9:16 16:9. A non-zero exit means no image:
report the message and stop painting. Do not retry a used-up quota.

- **Concept for a model:** ask for front and side views, same scale, plain background.
- **Icon set:** one image saves quota. Ask for a 3 x 2 grid of objects on flat magenta, then:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" edit slice-sheet --sheet art/concept/icons.png --out-dir assets/icons --chroma-key magenta \
  --grid 3x2 --names sword,potion,key,coin,map,ring --cell-width 128 --cell-height 128 \
  --target-height 112 --baseline-y 120 --fit contain
```

- **One cut-out:**

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" edit cutout art/concept/shield.png --out assets/shield.png
```

- **Seamless texture:** ask for "seamless tileable <material>, flat light, no shadows, top
  view", then join both axes. For a 1024 input, period 896 and overlap 128 give 896 x 896; resize
  to a power of two:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" edit background-tile --source art/concept/floor.png --out art/concept/floor-x.png --period 896 --overlap 128 --axis x
python3 "$S" edit background-tile --source art/concept/floor-x.png --out art/concept/floor-xy.png --period 896 --overlap 128 --axis y
uv run --no-project --with pillow python -c "from PIL import Image; Image.open('art/concept/floor-xy.png').resize((1024, 1024), Image.LANCZOS).save('assets/stone-floor.png')"
```

Look at it tiled 2 x 2 before using it. On the surfaces of a 3D level, `/game-art:scene-look` makes a material set from it. Other local tools of `edit`: `recolor-palette` (list the
colours of a sheet), `recolor`, `shadow`.

## Step 4: Check

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" check assets/icons/*.png --expect-size 128x128 --require-alpha
python3 "$S" check art/pixel/sword/frame-*.png --expect-size 16x16 --require-alpha --max-colors 16
python3 "$S" sheet assets/icons/*.png --out art/review/icons.png
```

Set the size, transparency and colour limits from the brief. A non-zero exit names the file and
the limit. Open the sheet and read it: same style, same light, readable at size. SVG has no
raster check; open it.

Accessibility, for UI art:

- **1.4.5** text stays real text, never part of an image (a logo is the exception).
- **1.4.11** meaningful graphics have 3:1 contrast against what is behind them.
- **1.1.1** a meaningful image has a text alternative; a decorative one is hidden from assistive
  technology (`alt=""` or `aria-hidden="true"`).

## Step 5: Look and record

Put the asset in the **real screen** of the game or app and look at it there at its real size;
`/game-art:frames` does this when the project has a capture set. Then add a row to `ASSETS.md`
next to the assets, SVG included:

```markdown
| file | source | tool and commit | prompt or grid | licence |
|---|---|---|---|---|
| sword.png | art/pixel/sword/ | sprite-gen 927b393 pixel-draw | art/pixel/sword.txt | made here |
| stone-floor.png | art/concept/floor.png | sprite-gen 927b393 gen, Antigravity | "seamless tileable stone floor, top view" | Antigravity terms |
| shield.svg | hand-written | none | none | made here |
```

A painted image keeps its `<name>.report.json` beside it. In a project run by
`/game-art:director`, set the row's status.

**Review.** Run `/game-art:art-review` once on the asset in the real screen, for the first asset of a kind, not for concept images or compare sheets. Without a real screen yet, run it on the contact sheet of step 4, and squint the asset file, not the sheet; an SVG is squinted as a PNG screenshot at its real size, or judged by eye. Make the changes that lie in this skill's own unapproved work and only name the others; no further painted image in this round; such a change is left open; run the checks again; drop a worse version.

---
name: pixel-character
description: Make a pixel character that walks, runs or idles for a 2D or mixed game, as a transparent sprite sheet on an exact pixel grid, from pictures painted with Antigravity or by hand. Use for "a pixel knight", "a walking cat sprite" or a humanoid or four-legged animal in 32 to 128 px cells. Does not trigger for one sprite, icon or UI piece (use draw-2d instead), a 3D character or creature (use model-3d instead), or a level (use level instead).
---

**Usage:** `/game-art:pixel-character {character name and view}`

Order: brief; the character picture and one direction; cut; show both and stop for the yes; the rest; cut; sheet; check; look; record. The painting is `paint` (Antigravity). Cutting and sheets are ours, run by `game_art.py character`. The pose cards and prompts come from `nb3-pixel-craft`, a pinned upstream folder. Run every command from the project root.

## Step 0: Look first

Check `art/<Name>/` before anything. The brief, `pixel/char.png`, and the strips and sheets that exist are kept. A new movement uses the approved `char.png` and paints only the missing directions. Never repaint an approved character unless the user asks. The direction that comes first is S for top and angle, R for side, SE for animal. There is no starter card for a species (the fox): use the nearest starter card for the style and the species' pose picture for the body.

## Step 1: Brief

Read `ART.md`. Its `## World` line must be `2D` or `pixel characters in a 3D world`. Write the brief in `art/<Name>/brief.md`: name, body, view, movements, colours, outfit, in a few lines. Write it, the prompts and all file names in the language of `ART.md`; upstream's catalogues hold Chinese names, so never copy their Chinese text.

| Body | Cell | footY | View |
|---|---|---|---|
| chibi_32 | 32 | 27 | top, angle |
| cozy_48 | 48 | 40 | top, angle |
| studio_64 | 64 | 58 | top, angle |
| heroic_128 | 128 | 110 | top, angle |
| side_chibi_64 | 64 | 59 | side |
| quad_pet_64 | 64 | 51 | animal |

The cell is in px. `footY` is the ground line of the figure in its cell. Views: `side` moves to the right (R) and is mirrored to the left. `top` paints S, E and N, and W is mirrored from E. `angle` paints S, SE, E, NE and N; the rest are mirrored. `animal` is the angle view for a four-legged animal: cat_chibi, dog_shiba, teacup_piggy, fox_spirit, or the nearest. Movements: walk, run and idle.

Say the number of images before you paint: 1 for the character, then per movement 1 for side, 3 for top, 5 for angle and animal, double for heroic_128, as its two halves (h0 and h1) are separate pictures.

## Step 2: Tools

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
NB3="$(python3 "$S" upstream nb3-pixel-craft)"
python3 "$S" doctor
```

`upstream` prints the folder of the pinned commit (or exits 1 with git's message: stop). Every block below starts with these two lines, because shell variables do not last between calls. `doctor` must show `agy` signed in. Without it, go to "Without agy, or when the quota runs out".

## Step 3: Character picture, then one direction

Paint the character at 1:1, from a starter card of its body, then one direction only (two images, three for the 128 px body). The side character starts from the pose picture, not from a starter card. The prompt is the template named in the table below, its text in `$NB3/references/prompt-templates.md` under its ID, with your brief filled in. A picture holds 4 frames (side and heroic_128, 16:9) or 8 frames (the others, 4:3); the cut refuses another ratio.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
NB3="$(python3 "$S" upstream nb3-pixel-craft)"
mkdir -p art/Knight/pixel art/Knight/strips
python3 "$S" paint --prompt "<template A1 with the brief>" --aspect-ratio 1:1 \
  --ref "$NB3/starters/studio_64/<style>_nb3_card.png" --out art/Knight/pixel/char.png
python3 "$S" paint --prompt "<template B0 with the brief>" --aspect-ratio 4:3 \
  --ref art/Knight/pixel/char.png --ref "$NB3/mannequins/studio_64/topdown4/cards/ref2_walk_S_2x4.png" \
  --out art/Knight/pixel/walk_S.png
python3 "$S" character cut art/Knight/pixel/walk_S.png --body studio_64 --out art/Knight/strips/Knight_walk_S.png
```

After the first direction, show `char.png` and the strip, and stop for the yes. Ask the user to say yes, or to name a change. Change a near miss by painting that direction again, not by painting the rest.

| View | Character picture from | Pose card | Prompts | Ratio |
|---|---|---|---|---|
| top, angle (four bodies) | `$NB3/starters/<body>/*_nb3_card.png` | `$NB3/mannequins/<body>/topdown4/cards/ref2_<movement>_<DIR>_2x4.png` (top), or `.../iso8/cards/...` (angle) | A1, B0 | 4:3 |
| heroic_128 | the same | `..._<DIR>_h0.png`, then `..._<DIR>_h1.png` with the painted h0 as the first picture | A1, B, C | 16:9 |
| side (side_chibi_64) | `$NB3/mannequins/side_chibi_64/side2/cards/ref_pose_idle_R.png` (the pose picture, not a starter card) | `$NB3/mannequins/side_chibi_64/side2/cards/ref2_<movement>_R_1x4.png` | the side text below (in place of S1), S2 | 1:1 for the character, 16:9 for the strip |
| animal (quad_pet_64) | `$NB3/starters/quad_pet_64/*_nb3_card.png` and `$NB3/mannequins/quad_pet_64/<species>/iso8/ref1_pose_SE.png` | `$NB3/mannequins/quad_pet_64/<species>/iso8/cards/ref2_<movement>_<DIR>_2x4.png` | Q1, Q2 | 4:3 |

The side text, with the brief filled in, for the character picture (1:1, `--ref` the pose picture):

```text
Redraw the chibi character in Image 1 as a 2D side-scroller pixel sprite, facing right, in the pose of the grey
figure in Image 1. Keep the brief's outfit and colours: <brief>. Bright porcelain skin, big glossy eyes with a
white shine, a tiny closed dot mouth, a glossy horizontal hair highlight band, and a 1 px pure black (#000000)
outline around all hair, head, hands, body and shoes. Hard pixel edges: no blur, no anti-aliasing, no shadow,
no ground line, no text. Flat pure magenta (#FF00FF) background everywhere outside the figure.
```

Give `paint` the character first, then the pose card, as two `--ref` options. Keep the magenta background: never `--transparent`, the cutter needs the magenta. The cut for `heroic_128` has `_h0` and `_h1` in the strip names.
## Step 4: The rest

After the yes, paint and cut each direction of each movement, one pair of commands each, as in step 3; only the picture names and the pose card change. A failed `paint` (quota used up, or no picture) stops painting: go to "Without agy, or when the quota runs out".

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
NB3="$(python3 "$S" upstream nb3-pixel-craft)"
python3 "$S" paint --prompt "<template B0 with the brief>" --aspect-ratio 4:3 \
  --ref art/Knight/pixel/char.png --ref "$NB3/mannequins/studio_64/topdown4/cards/ref2_walk_E_2x4.png" \
  --out art/Knight/pixel/walk_E.png
python3 "$S" character cut art/Knight/pixel/walk_E.png --body studio_64 --out art/Knight/strips/Knight_walk_E.png
```

## Step 5: Sheet

Make one sheet per movement. `--view` must match the body: `side` with `side_chibi_64`, `animal` with `quad_pet_64`, `top` and `angle` with the other four. Another pair exits 2 and names the right views.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" character sheet --body studio_64 --view top --strips art/Knight/strips --name Knight_walk --out assets/knight-walk.png
python3 "$S" check assets/knight-walk.png --expect-size 512x256 --require-alpha
```

`sheet` writes `assets/knight-walk.png` and `knight-walk.meta.json` beside it (cell size, rows, `footY`, file name). The file name is lower case with dashes, as every 2D file; `--name` stays the strips' prefix. A missing direction, an empty or clipped frame, or a frame larger than its cell exits 1: it names every missing strip and writes no file. A floating foot or a wobble prints `LOOK:` and does not fail: a person decides.

Sheet sizes: 8 cells wide (4 for side), and as many rows as the view has (4 top, 8 angle and animal, 2 side).

| Body | Cell | top | angle or animal | side |
|---|---|---|---|---|
| chibi_32 | 32 | 256x128 | 256x256 | - |
| cozy_48 | 48 | 384x192 | 384x384 | - |
| studio_64 | 64 | 512x256 | 512x512 | - |
| heroic_128 | 128 | 1024x512 | 1024x1024 | - |
| side_chibi_64 | 64 | - | - | 256x128 |
| quad_pet_64 | 64 | - | 512x512 | - |

## Step 6: Look

Look at each row at three times its size, with nearest-neighbour scaling so the pixels stay square:

```bash
mkdir -p art/Knight/review && uv run --no-project --python 3.13 --with pillow==13.0.0 python -c "from PIL import Image; im = Image.open('assets/knight-walk.png'); im.resize((im.width * 3, im.height * 3), Image.NEAREST).save('art/Knight/review/knight-walk-x3.png')"
```

Engine values, from `$NB3/references/engine-import-guide.md`: filter `Nearest`; in Godot, Hframes is the columns (8, or 4 for side) and Vframes the rows; the pivot is `footY`: Centered on, with Offset Y at minus (footY minus half the cell). In a 3D world the sheet stands on a flat card that faces the camera.

**Review.** Run `/game-art:art-review` once on one row at three times its size, for the first character of a kind, not for concept images or compare sheets. Make the changes that lie in this skill's own unapproved work and only name the others; no further painted image in this round; such a change is left open; run the checks again; drop a worse version.

## Step 7: Record

Add a row per sheet to `ASSETS.md` next to the assets: the strips, the upstream commit (`nb3-pixel-craft`, in the Upstream table of `art.md`), the brief's prompt IDs, and `made here`. Set the row to `checked` when the check passes and you have looked. Only the user writes `approved`.

## Without agy, or when the quota runs out

Without agy, or when the quota runs out, the skill keeps the pictures already made. Stop painting. Give the user every `--ref` picture of that step, in the same order (starter card or pose picture, or `char.png` and the pose card), the filled prompt, the aspect ratio, and the path where to save the result from the Gemini app. When that picture is saved, run the same `character cut` on it. If the user does not do it, the row says `blocked: missing <directions>`. Never use a service that needs a key. When Antigravity is the agent, use its own image tool with the same pictures and names.

## When to stop

- After the first direction: the user's yes.
- A cut fails twice on the same picture: show the picture and the message, and ask. `upstream` fails or the quota ends: keep the pictures, give the fallback above.

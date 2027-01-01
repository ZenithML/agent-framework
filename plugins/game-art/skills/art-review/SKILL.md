---
name: art-review
description: Look at one picture of a game asset or level and say, in the words of the trade, what is missing and at most three changes that help most, each with a setting or step this plugin has. Use for "it looks flat", "review this render", "what is missing in this picture" or "make the icon read better". Does not trigger for making or changing the picture itself (use draw-2d, model-3d, scene-look, level or pixel-character), for frames of a running app against its contract (use frames) or for one theme value of a running app (use tune).
---

**Usage:** `/game-art:art-review {picture path}`

Order: find the picture; read the style and the terms; squint; look; write; stop for the pick.
Run commands from the project root. Frames of a running app are `frames`; one theme value to try is `tune`.

## Step 1: Find the picture

Use the path the user gives. Otherwise read `docs/art/assets.md`: one row `checked` with a picture, use it;
several or none, ask which one, and stop. Without a path and without an asset list, ask for the picture. A GLB
without a picture needs a look file for `game_art.py look shot LOOK.json FILE.glb OUT_DIR`; without one, use the renders
of its own skill, else ask.

## Step 2: Read the style and the terms

Read `ART.md` for the world and `DESIGN.md` for UI and icons when there is one. Without either, take the style
from the user's words, say so, and do not write the file. What they ask for is never a fault, even if it is flat,
hard-edged or near black; a change never goes against them. Then read `${CLAUDE_PLUGIN_ROOT}/standards/art-terms.md`.
You may use other terms. Check the documentation for a setting you are not sure of, and do not guess.

## Step 3: Squint

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" squint art/concept/harbour-dusk.png --out art/review/harbour-dusk-squint.png
```

The command makes the folder of FILE. Panels: the picture, its lightness in greys, three tones of a copy.
Numbers: the share below 5 and above 97 (lightness), the 5th and 95th percentile, the share dark (below 35),
middle (35 to 65), light (above 65). Take the numbers from the asset's own file. Of a sheet use only the three panels.

An SVG cannot be squinted at: take a PNG screenshot in a browser at its real size, then squint that PNG.

Read the message. A message that starts with the picture's path: stop and show it.
Any other failure (`uv` missing, packages cannot be fetched): go on by eye and say the brightness was not measured.

## Step 4: Look and write

Open the picture and the squint picture. For each area (shape, composition, surfaces, light, effects, camera,
animation, 2D and pixel art) write pass, fail, or not shown / not applicable, with what is seen and where.

- The squint numbers are not faults by themselves: a white icon, a night scene or fog is right at an edge.
  Read them against `ART.md` and the kind of asset.
- A fine picture: say so, give no table, pick nothing, and end.
- With a VR version: blur, depth of field, camera shake and self-moving cameras are never proposed for VR.

## Step 5: The answer

Example for a grey harbour picture, with the words "it looks flat" and an `ART.md` that asks for a warm evening:

| Area | Seen where | Term | Change | Who |
|---|---|---|---|---|
| Light | the house fronts have no lit side and no shade side | Key light (the main light from one side) | in the look: `sun.strength` 0.5 to 3.2, `sky.strength` 0.8 to 0.3, `sun.azimuth` 90 to 250 | look |
| Surfaces | the roof is one flat colour, like paper | Surface detail (a real texture on the surface) | `material make --metres 2` from a painted roof tile, then `material put` on the roof | surface |
| Shape | the two houses are one block | Silhouette (the outline of the whole thing) | in the blockout, the gable up 1.2 m (`model-3d` step 3) | model |

Composition: fail. Nothing draws the eye; put a warm lamp in `lamps[]` at the door.
Pass: Camera (the bridge is clear). Not shown or not applicable: Effects, Animation, 2D and pixel art.
Not tried: the other two looks. The values are starting points; try them and look again.

The answer: a table of at most three changes, best help for the work first (where it is seen, the term with a
plain explanation, the exact present and new value, who makes it); then one line per failing area not in the table,
one line for the passes, and one line for the rest.

## Step 6: Stop for the pick

Stop for the user's pick. No file is changed. The user picks one, two or three changes.
Each change is made by the skill of its row: `scene-look` (look, surface), `model-3d` (model), `level` (layout),
`draw-2d` or `pixel-character` (picture), the game project (engine).
An approved asset, look or layout changes only through its own skill's yes.

## Step 7: Used by another skill

Used by another skill before its stop, on its own unapproved work: run this review once per asset.

- Step 6 does not apply here: the calling skill stops, not this review.
- Make each change inside that skill's own work, with its tools; a change outside it is only named.
- No further painted image in this round; such a change is left open.
- Render from the same camera, run the checks again, and drop a worse version; keep the better one and bring
  its `ASSETS.md` row up to date.

## When to stop

- After the answer, for the user's pick. A fine picture: say so, and stop.
- A message that starts with the picture's path: stop and show it. Other failures: go on by eye, and say so.

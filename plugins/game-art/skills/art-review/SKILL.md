---
name: art-review
description: Look at one picture of a game asset or level and say, in the words of the trade, what is missing and at most three changes that help most, each with a setting or step this plugin has. Use for "it looks flat", "review this render", "what is missing in this picture" or "make the icon read better". Does not trigger for making or changing the picture itself (use draw-2d, model-3d, scene-look, level or pixel-character), for frames of a running app against its contract (use frames) or for one theme value of a running app (use tune).
---

**Usage:** `/game-art:art-review {picture path}`

Order: find the picture; read the style and the terms; squint; look; write; stop for the pick.
Run every command from the project root. Frames of a running app against its contract are `frames`; one theme
value to try is `tune`. This skill does neither.

## Step 1: Find the picture

Use the path the user gives. Otherwise read `docs/art/assets.md` and take the rows with status
`checked` that have a picture. One row: use it. Several, or none: ask which one, and stop.
For a GLB with no picture, run `game_art.py look shot` or use the renders of its own skill.

## Step 2: Read the style and the terms

Read `ART.md` first. What it asks for is the style: it is never a fault, even if it is flat,
hard-edged or near black. Then read `${CLAUDE_PLUGIN_ROOT}/standards/art-terms.md`: eight tables
of terms, each with the change that fixes it here. You may use other terms. Check the documentation
for a setting it is not sure of, and do not guess.

## Step 3: Squint

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" squint art/concept/harbour-dusk.png --out art/review/harbour-dusk-squint.png
```

The output has three panels: the picture, its lightness in greys, and three tones of a small copy.
It prints numbers only: the share below 5 and above 97 (lightness), the 5th and 95th percentile,
and the share that is dark (below 35), middle (35 to 65) and light (above 65).
If it exits 1 (missing, broken or fully transparent picture), stop and show the reason.

Without `uv`: go on by eye, and say in the answer that the brightness was not measured.

## Step 4: Look and write

Open the picture and the squint picture. For each area (shape, composition, surfaces, light,
effects, camera, animation, 2D and pixel art) write pass, fail or not shown, with what is seen
and where in the picture. Not shown is for what a still cannot show, such as animation.

- The squint numbers are not faults by themselves: a white icon, a night scene or fog is right at an edge.
  Read them against `ART.md` and the kind of asset.
- A fine picture gets no change. Say that the picture is fine, and name nothing.
- In a game with a VR version, blur, depth of field, camera shake and self-moving cameras are never proposed for VR.
  Use the VR column of the table.
- Name at most three changes, the most useful first, weighed against the work they cost.
  Each one has: what is seen and where, the term, the setting, file or command that exists, and who does it.

## Step 5: The answer

Example for a grey harbour picture, with the words "it looks flat" and an `ART.md` that asks for a warm evening:

| Area | Seen where | Term | Change | Who |
|---|---|---|---|---|
| Light | the house fronts have no shade side | Fill light | `sky.strength` from 0.2 to 0.6 in the look | look |
| Light | all grey, no warm colour | Warm against cool | `sun.color` to `#FFB873` in the look | look |
| Surfaces | the roof is one flat colour | Roughness variation | a second set on the roof: `material put` | surface |

Pass: composition (the bridge is clear). Not shown: animation, camera. No file is changed.

## Step 6: Stop for the pick

Stop for the user's pick and end the work. Change no file. The user picks one, two or three changes.
Each change is then made by the skill of its row: `scene-look` for a look or a surface, `model-3d` for a
model, `level` for a layout, `draw-2d` or `pixel-character` for a picture, and the game project for the engine.
An approved asset, look or layout changes only through its own skill's yes.

## Step 7: Used by another skill

Used by another skill before its stop, on its own unapproved work. Run this review once, then:

- Make each change named, with that skill's own tools, within the image limit. Never a further `paint` or `edit`
  beyond the image limit: such a change is left open and said so.
- Render from the same camera. Its checks run again: that skill's own checks, then the squint again.
- A worse version is dropped, and the better one is kept; bring its `ASSETS.md` row up to date.

## When to stop

- After the answer, for the user's pick.
- When squint exits 1: show the reason, and review by eye.
- When the picture is fine: say so, and stop.

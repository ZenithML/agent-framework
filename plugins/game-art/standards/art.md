# Game art — Standard

The rules behind `/game-art:director`, `/game-art:model-3d`, `/game-art:draw-2d`, `/game-art:level`,
`/game-art:pixel-character`, `/game-art:scene-look` and `/game-art:art-review`. A game's own art direction
(`ART.md`, at the repository root) holds its choices and wins where it is stricter.

## Where a fact lives

Drawn flat on the screen -> `DESIGN.md`; in the world and lit -> `ART.md`; one home per fact.

- `DESIGN.md`, optional, at the repository root, defines screens: UI colours, type, spacing,
  components, icons, contrast. It is Google's open format, YAML design tokens (colors, typography,
  spacing, rounded, motion, components) plus prose: <https://github.com/google-labs-code/design.md>.
  It is still alpha, so read it as text.
- A token is exact in UI. On a 3D material it is the base colour, and the result is judged in the
  running game.

## Style brief

Before anything is drawn: subject and use, size on screen in px, style and references, palette,
background, file name. One art direction per game; an asset that does not fit it is redone, not the
direction.

## Scale and naming

- 1 unit = 1 m. In Blender Z is up and a subject faces -Y; origin at the ground contact point,
  or at the grip for a held item. GLB is the delivery format.
- Prefixes `CH_`, `CR_`, `WP_`, `PR_`, `AR_`, `EN_`, `LV_` (a level's GLB), `LK_` (a look file); meshes `<Name>_<Part>_LOD<n>`; colliders
  `COL_<part>`; sockets `SOCKET_<role>`; clips `<Name>_<Clip>`, `_loop` when it loops.
- One humanoid skeleton for all humanoids, one rig per creature body type.

## PC and VR

| profile | prop triangles | character triangles | materials | texture edge |
|---|---|---|---|---|
| pc | 50,000 | 150,000 | 6 | 4096 |
| vr | 10,000 | 40,000 | 3 | 2048 |

A value at the limit passes. A VR scene in view: at most 1,300,000 triangles and 200 draw calls,
the low end of Meta's published Quest 3 range. `game_art.py glb` checks both.

- One master per asset; the VR version is made from it, lighter. Never two hand-kept masters.
- Real depth in geometry where a player looks closely: in VR a normal map on a flat surface
  looks flat.
- Few transparent surfaces: they cost the most per pixel.

## Choosing a route

| Need | Route |
|---|---|
| UI shapes, flat icons | SVG by hand; text stays real text |
| Sprites of 8 to 48 px | a pixel grid |
| Concept images, textures, illustration | painted through Antigravity |
| Characters, creatures, weapons, props, kits | Blender (`/game-art:model-3d`) |
| A level in a 3D world: a grey blockout first, then the finished level | `/game-art:level` |
| Materials, light and shadow of a 3D level, baked for VR | `/game-art:scene-look` |
| A pixel character in a 2D or mixed world | `/game-art:pixel-character` |
| A simple shape or a sound in code | `/game-art:dcg` |

## Image quota

Antigravity's image quota is small and separate. At most two images for one asset before the user
sees them; edit a near-miss instead of repainting; one sheet for a set of icons. A used-up quota
is not retried. Spending AI credits after the quota is a switch in the user's Antigravity account
that we cannot read.
One exception: a 128 px pixel character takes three images for its first direction, not two
(`/game-art:pixel-character`).

## Checks

- 2D: `game_art.py check` (size, transparency, colours) and a contact sheet with `game_art.py sheet`.
- 3D: `game_art.py glb`, and renders from three views that were looked at. With clips also `game_art.py motion`, and
  pictures of their poses (`render_views.py --clip`): a render of the rest pose says nothing about a movement.
- UI art meets WCAG 2.1 AA: text stays real text (1.4.5), meaningful graphics have 3:1 contrast
  (1.4.11) and a text alternative, decorative ones are hidden from assistive technology (1.1.1).
- Levels: `game_art.py level check` on the map data; `level preview` is walked in a browser; `level finished`
  for the finished level; `level walk` with an installed Blender (without it the skill says the walk check was
  not done).
- Material sets: `game_art.py material check`. Looks: `game_art.py look check`, and the pictures of `look shot` side by
  side; baked light: `glb --scene --profile vr` on the file of `look bake`.
- Pixel characters: `game_art.py character cut` on each picture and `character sheet` on the strips; then
  `game_art.py check <sheet> --expect-size <WxH> --require-alpha`, and the sheet looked at at three times its size.
- Every asset is looked at in the real screen at its real size.
- A picture under review: `game_art.py squint PICTURE --out FILE.png` prints the brightness numbers, and
  `/game-art:art-review` names at most three changes from `standards/art-terms.md`. The numbers are read against
  `ART.md`. The review changes nothing before the user's pick, or, run by another skill, only that skill's own unapproved work.

## Source record

`ASSETS.md` next to the assets, one row per file, SVG included:
`| file | source | tool and commit | prompt or grid | licence |`. A painted image keeps its
`.report.json`. An asset without a known licence does not ship.

## Free sources

Nothing is copied into this repository, and none is required. Only Poly Haven is fetched by a command.

| Source | What | Licence |
|---|---|---|
| [Poly Haven](https://polyhaven.com) | HDRIs, textures, models; `game_art.py material fetch` gets its textures | CC0. Its [API terms](https://github.com/Poly-Haven/Public-API/blob/master/ToS.md) (read 2027-01-01) ask for a program name and a visible credit: "Textures from Poly Haven" in the game's credits |
| [Quaternius Universal Animation Library](https://quaternius.com) | humanoid rig with animation clips | CC0 |
| [MakeHuman / MPFB2](https://github.com/makehumancommunity/mpfb2) | human base meshes in Blender | its [licence file](https://github.com/makehumancommunity/mpfb2/blob/master/LICENSE.md): source code GPLv3, bundled assets CC0, no claim on what you make with them |

## Image to 3D

No model is bundled or run. A user with Linux and an NVIDIA GPU with 24 GB of memory can run
[microsoft/TRELLIS.2](https://github.com/microsoft/TRELLIS.2) (MIT) and bring its output in as a
starting mesh; it still needs retopology and the checks above. Do not use Hunyuan3D-2.1 in the
EU, the UK or South Korea: its licence excludes them.

## Upstream

Run or read at a pinned commit, fetched on the user's machine; none of their code is copied here.
`game_art.py` holds the pins it uses. The `run` rows are exactly those pins; an `idea` row was read at the
commit shown and is credited for ideas only. Dates are `YYYY-MM-DD`: the commit's date, and the day we added it.

| Project | Author | Licence | Commit | Commit date | Added | Use | What we use |
|---|---|---|---|---|---|---|---|
| [sprite-gen](https://github.com/aldegad/sprite-gen) | aldegad | Apache-2.0 | `927b393b3a105346d21c9feff90345974e3d4d62` | 2026-12-21 | 2026-12-27 | run | `pixel`, `paint` and `edit` |
| [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | gamedev-skills | Apache-2.0 | `2edd54a2af7234030770e862b155057df79988be` | 2026-12-21 | 2026-12-27 | run | the asset report and contact sheet scripts (`check`, `sheet`) |
| [blender-game-skills](https://github.com/majidmanzarpour/blender-game-skills) | Majid Manzarpour | MIT | `f5a1a73aad4a75911185df76dcafd60b1a506c6d` | 2026-12-03 | 2026-12-27 | run | `blender-image-to-3d`, the spine of the model-3d skill |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | EL4CTEO | MIT | `d26a1324ab74b5e1b952b1f7d5e776231d3aae8e` | 2026-12-26 | 2026-12-27 | run | rigging, animation, kits, LODs, baking and export tools |
| [hd2d-world-builder](https://github.com/Return7-T/hd2d-world-builder) | Return7-T | MIT | `8d5004738401c7059b8a307de8f759d4f049c888` | 2026-12-24 | 2026-12-30 | run | the level scripts (`level`): map check, blockout preview, views, finished check and the Blender walk check. Ideas only: its English `lighting.md` and `materials.md`, for `scene-look` |
| [nb3-pixel-craft](https://github.com/cayden970207/nb3-pixel-craft) | cayden970207 | MIT (code); CC0 (pictures) | `4735224b41d8a8e888bca3c7c32e063b5e872add` | 2026-12-29 | 2026-12-30 | run | the cutter and sheet tools (`character`), with its pose cards and mannequins |
| [agent-sprite-forge](https://github.com/0x0funky/agent-sprite-forge) | 0x0funky | MIT | `d8a39eb98e0ce78d101f70b383ac660b5221348b` | 2026-12-27 | 2026-12-27 | idea | 2D game art made with agent skills from a fixed hero look |
| [ply2d](https://github.com/danielwh2/ply2d) (formerly sprite-stacking) | Daniel White | MIT | `ff25a42226608bbe260a7e44b9a68554c56145b4` | 2026-12-26 | 2026-12-27 | idea | sprites made from a 3D model |
| [agent-prompts](https://github.com/melodic-software/agent-prompts) | Melodic Software | MIT | `8dadc2efed08520e2ac2015c48f717ed3e9dd99a` | 2027-01-01 | 2027-01-01 | idea | its lists of art, camera and level terms, used to check which areas and terms our table should cover |
| [game-polish-skill](https://github.com/adewale/game-polish-skill) | Ade Oshineye | MIT | `7665f4e356791e21c1c9373c227ff9691d5c86b9` | 2026-12-28 | 2027-01-01 | idea | from a symptom someone reports to a term: judgement comes first, and the vocabulary second |
| [vibedgames](https://github.com/kyh/vibedgames) | Kaiyu Hsu | MIT | `75f669c3d2849fe228c6866a620bdcd7ec1ecb43` | 2027-01-01 | 2027-01-01 | idea | statements that pass or fail when a picture is looked at |

### Ideas

Sources with no commit (an article, a hosted tool). `Page date` is the date on the page, or `undated`.

| Source | Author | Page date | Read | What we took |
|---|---|---|---|---|
| [Meta: Quest performance ranges](https://developers.meta.com/vr/documentation/unity/unity-perf/) | Meta | undated | 2026-12-27 | the scene budget: the low end of the Quest 3 range, 1,300,000 triangles and 200 draw calls (`glb --scene`) |
| [Facebook post](https://www.facebook.com) | AI Zhi Ban Suo | undated | 2027-01-01 | when asking an AI for a picture, name the exact effect (the light, the shadow, the lens) and not only a mood; the post's own link is not known |

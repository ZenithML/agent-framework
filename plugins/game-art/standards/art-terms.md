# Game art — Terms for the review

The words that `/game-art:art-review` uses. Each row has what a person says about a picture, the
term, the change that fixes it in this plugin (a setting, a command or a step), who makes the change,
and what to do in VR.

- **Who:** `model` (`model-3d`), `surface` (a material set, `scene-look`), `look` (a look file,
  `scene-look`), `layout` (a level, `level`), `picture` (a 2D picture, `draw-2d` or `pixel-character`),
  `animation` (a clip, `model-3d` or `pixel-character`), `engine` (the game project, its settings and
  its camera, in `## Camera` of `ART.md`).
- **VR:** `same` means the change works on the headset too. `avoid` means do not use it for VR.
  `instead: <what>` names the VR replacement.
- Engine words are general. Where engines differ, the row says so.

## Shape

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| you cannot tell what it is from its dark outline | Silhouette | `## Silhouettes` in `ART.md` names the hero, enemy and loot shapes; read them in the blockout renders of `model-3d` step 3 | model | same |
| the big parts look lost among small bits | Primary, secondary and tertiary forms | Block the big forms first, then the middle and small ones (`model-3d` step 3, blockout then forms) | model | same |
| the corners are too sharp, like a cardboard box | Bevelled edge | Round the hard edges in Blender before export (`model-3d` step 3, forms); a Blender edit, no setting | model | same |
| the door looks too small for the hero | Proportion and scale cue | Compare with `## Scale` in `ART.md` (hero height, door size in metres) and fix the model, not the scale | model | same |
| the chest looks new, as if nothing was ever used | Wear and edge wear | The Wear line of `## Materials` in `ART.md`; paint the worn edge into a tile with `/game-art:draw-2d`, then `material make` | surface | instead: a chip that the eye sees close is real geometry, not a texture |
| the floor is blurry up close, or the bricks look huge | Texel density | The Texel density line of `## Materials` in `ART.md` (pixels per metre); the tile size is `material make --metres` | surface | same |
| the same tile again and again, like wallpaper | Repetition | A second set on some parts with `material put` and a names list such as `"Quay*"`, or a second tile from `material make` | surface | same |

## Composition

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| my eye goes to the wrong place | Focal point | Aim `views[].look_at` in the look file at the thing to see | look | same |
| the hero melts into the wall | Value contrast | Move the light with `sun.azimuth` and `sun.height` so the hero's side is lit and the wall is in shade; `game_art.py look check` prints both colours | look | same |
| the path does not lead anywhere | Leading line | The route and the layout in `world.json`; `level preview` shows `plan.svg`, and the bend goes toward the goal | layout | same |
| the picture is cut off at the edge | Framing | `views[].eye`, `views[].look_at` and `views[].fov` in the look file, the game's real camera | look | instead: the headset sets the view; keep the eye height from `## Camera` in `ART.md` |
| I get lost, nothing to steer by | Landmark | A tall, unique model placed in the layout; check it in `level preview` | layout | same |
| too busy, nothing to rest the eye on | Negative space | Fewer props in the layout, and empty ground round the focal point | layout | same |
| the far wall looks as close as the near one | Depth layers | In 3D, `fog.start` and `fog.density` in the look (see Fog depth); in 2D, one picture per layer (`draw-2d`) | look | same |

## Surfaces

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| it looks like plastic | Roughness variation | `material make --roughness` sets one value for the whole set (0 to 1, default 0.8); to vary it, put a second set on some parts with `material put` | surface | same |
| it looks like grey paint, not metal | Metal or not | `material make --metal` (0 to 1, default 0); a metal is 1 | surface | same |
| it looks as if it rained on it | Wetness | Wet is darker and glossier: a lower `--roughness` and a darker tile colour | surface | same |
| a line shows where two tiles meet | Seam | `material make` refuses a tile with a visible seam and says so; `game_art.py edit background-tile` closes the seam, and the tile is looked at tiled 2 by 2 | surface | same |
| it looks like wax, not skin or leaves | Subsurface (skin, leaves) | Engine only: subsurface scattering in the engine's own material; the tile gets a warm base colour | engine | instead: a warm base colour in the tile, with no subsurface pass |
| it looks like car paint | Clear coat | Engine only: a second shiny layer in the engine's material; a set has one roughness | engine | instead: a lower `--roughness` in the set |
| stickers stuck on | Decal | A separate small mesh with the picture, made in `model-3d`; the engine draws it on top | model | instead: a small mesh with real depth when the eye is near |
| it glows like a lamp, but nothing is lit | Emissive | The glowing part stays in the `model-3d` export; `game_art.py look bake` lights what is near it, and an unlit material keeps its look | model | same |

## Light

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| no main direction, all the same | Key light | `sun.azimuth`, `sun.height`, `sun.color` and `sun.strength` (0 to 20) in the look | look | same |
| the shade side is black | Fill light | `sky.strength` (0 to 5) lifts the shade; `sky.color` sets its colour | look | same |
| the hero has no edge and blends in | Rim light | A lamp behind the hero: `lamps[]` with `at`, `color`, `strength` (watts, 0 to 5000) and `radius` | look | same |
| all one colour, like a grey day | Warm against cool | `sun.color` warm and `sky.color` cool in the look; the two colours from `look check` show it | look | same |
| things float above the ground | Contact shadow | `game_art.py look bake` draws the dark line where things touch; moving things get a blob shadow (`scene-look` step 6) | look | instead: the baked file from `look bake`; a standalone headset needs baked shadows (Meta) |
| the shadow edge is too sharp or too soft | Soft and hard shadow | `sun.softness` (degrees, 0 to 20) for the live light; `look bake --detail` (0.25 to 4 m) for the baked edges | look | instead: the baked file from `look bake` |
| the far hills fade to a blue haze | Fog depth | `fog.start` (metres) and `fog.density` (per metre) in the look; the formula is in `scene-look` step 7 | look | same |
| blacks are mud and whites are glare | Crushed blacks, blown whites | `squint` prints the share below 5 and above 97 in lightness; lower `sun.strength` or `sky.strength`, or raise them | look | same |

## Effects

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the sparks are flat cards | Particles | The engine's particle system; this plugin writes no particle file. One puff as a picture comes from `draw-2d` | engine | instead: meshes near the viewer, not flat particles (Unreal) |
| a smear that follows the sword | Trail | The engine's trail effect, with a picture of the trail from `draw-2d` if it needs one | engine | instead: a mesh ribbon when it is near the eye |
| a slideshow of flat pictures | Flipbook | A row of frames: `game_art.py sheet` for the contact sheet, `pixel-character` for a walk strip | picture | instead: a mesh near the eye |
| the hit does not register | Hit flash | A short flash of the hit part's colour; its length is a setting of the game | engine | same |
| it pops off instead of fading | Fade-out | The effect eases to nothing over its last frames; a setting of the game | engine | same |
| the world is dead, nothing moves | Ambient life | Small moving things (leaves, dust, birds) set in the layout or by the engine | engine | instead: few, still, and away from the eye |
| the lights smear into white | Glow (bloom) | Bloom off in the engine's settings; a glow from a sprite in the scene | engine | instead: a sprite glow (Meta: no real bloom on a standalone headset) |
| the floor is a mirror it should not be | Screen-space reflections | Use the engine's reflection probes (Godot: screen-space reflections are Forward+ only) | engine | instead: reflection probes (Unreal) |
| light falls through the trees as a haze | Sun beams | Engine only: volumetric light (Godot: volumetric fog is Forward+ only) | engine | avoid |

## Camera

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| it feels like a telescope | Field of view | `views[].fov` (8 to 100 degrees) in the look; `camera.fov` in `world.json` | look | instead: the headset sets the view; keep the eye height from `## Camera` |
| it looks down on me like a bird | Low or high angle | `camera.pitch` (5 to 85 degrees) in `world.json`; `views[].eye` height in the look | layout | instead: the camera is the player's head, eye height 1.6 m in `## Camera` of `ART.md` |
| a flat front view, with no depth | Three-quarter view | The front, side and three-quarter renders of `model-3d` step 5; the angle is named in `## Camera` of `ART.md` | model | same |
| the view jerks along with the hero | Follow camera | A camera that follows the hero, set in the engine | engine | avoid |
| the background is blurred like a photo | Depth of field | Off in the engine's settings (Godot: not in Compatibility) | engine | avoid |
| smeared when I turn my head | Motion blur | Off in the engine's settings | engine | avoid |
| the screen shakes and bobs | Camera shake | Off in the engine's settings, with head bob; show a hit with the hit flash instead | engine | avoid |
| the camera slides along a rail next to the hero | Tracking shot | A camera moved along a path by the engine, not by the player | engine | avoid |

## Animation

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the hit comes out of nothing | Anticipation | A small pull back before the move, in the clip of the animation set (`model-3d` step 3) | animation | same |
| the cape stops dead when he stops | Follow-through | Hair and cloth keep moving after the body stops; set in the clip (`model-3d` step 3) | animation | same |
| it floats, with no weight | Weight | `## Animation` of `ART.md` says snappy, weighty or realistic; the clips follow it | animation | same |
| the arm moves in a straight line, like a robot | Arcs | Hands and feet move in curves; read the side render of `model-3d` step 5 and fix the clip | animation | same |
| the pose sticks for too long | Holds | A held pose is kept for a beat and then moves on; the frame count of the clip | animation | same |
| the feet skate over the ground | Foot sliding | A planted foot must not move; fix the walk clip in Blender and read the side render | animation | same |
| it jumps when the walk starts again | Loop seam | The first and last frames match; `loop_check` in the animation set of `model-3d` step 3, and the `_loop` name in `## Naming` of `ART.md` | animation | same |
| the fight feels slow | Timing (windup, hit, recovery) | The frame counts of the windup, the hit and the recovery in the clip | animation | same |

## 2D and pixel art

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the pixels are scattered like dust | Cluster | Group the same colour into shapes in the `PALETTE` grid (`draw-2d` step 3b); `check --max-colors 16` reports too many colours | picture | same |
| the outline is on some parts only | Selective outline | A 1 px dark outline all round the figure, as in the `pixel-character` prompt (step 3) | picture | same |
| the shade looks speckled, like a screen door | Dithering | Two colours in a checker in the shade, written by hand in the grid | picture | same |
| every sprite has a light in the middle, like a pillow | Pillow shading | The shade follows one light side in the grid, with the palette keys of the light side | picture | same |
| the gradient has stripes in it | Banding | Too few colour steps: add steps in the `PALETTE` grid; `check --max-colors N` counts the colours of a picture | picture | same |
| some sprites are finer than the rest | Mixed pixel sizes | One grid size for a set; `check --expect-size 16x16` on every frame | picture | same |
| the far layer moves at the same speed as the near one | Parallax layers | One picture per layer, scrolled at its own speed by the engine | picture | instead: real geometry for a layer near the eye |
| the corners stretch when the box grows | 9-slice frame | Corners keep their size and the middle stretches; an SVG by hand (`draw-2d`), text stays real text; the engine's 9-slice setting | picture | same |
| I cannot tell what the icon is | Icon readability | `game_art.py squint` shows the dark, middle and light tones; `check --expect-size` keeps the size | picture | same |

## Sources checked

The pages below were read on the date shown, for the facts in the rows above. Any other number in a row comes
from this plugin's own files.

- [Unreal Engine: XR best practices](https://dev.epicgames.com/documentation/en-us/unreal-engine/xr-best-practices-in-unreal-engine), read 2027-01-01: avoid depth of field, motion blur, head bob and camera shake; cameras taken from the player; reflection probes instead of screen-space reflections; normal maps look flat in VR, use geometry; meshes instead of flat particles near the viewer.
- [Meta: PC rendering techniques to avoid when developing for mobile VR](https://developers.meta.com/horizon/blog/pc-rendering-techniques-to-avoid-when-developing-for-mobile-vr/), blog of 2019-11-19, read 2027-01-01: bake shadows; avoid post-processing and real bloom on a standalone headset; a glow from a sprite.
- [Godot: rendering methods](https://docs.godotengine.org/en/latest/tutorials/rendering/renderers.html), read 2027-01-01: volumetric fog and screen-space reflections only in Forward+; depth of field not in Compatibility.
- [Wet materials](https://groups.csail.mit.edu/graphics/pubs/wet_materials_egwr99.pdf), MIT CSAIL copy, read 2027-01-01: wet means darker and glossier.

# Game art — Terms for the review

The words that `/game-art:art-review` uses. Each row has what a person says about a picture, the
term, the change that fixes it in this plugin (a setting, a command or a step), who makes the change,
and what to do in VR.

- **Sounds like:** is a complaint or a wish of a person who looks at the picture, never a description of the
  term. Write it the way the person would say it.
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
| a mush of small bits, nothing big to read | Primary, secondary and tertiary forms | Block the big forms first, then the middle and small ones (`model-3d` step 3, blockout then forms) | model | same |
| the corners are too sharp, like a cardboard box | Bevelled edge | Round the hard edges in Blender before export (`model-3d` step 3, forms); a Blender edit, no setting | model | same |
| the door looks too small for the hero | Proportion and scale cue | Compare with `## Scale` in `ART.md` (hero height, door size in metres) and fix the model, not the scale | model | same |
| the chest looks new, as if nothing was ever used | Wear and edge wear | The Wear line of `## Materials` in `ART.md`; paint the worn edge into a tile with `/game-art:draw-2d`, then `material make` | surface | instead: real geometry for a chip near the eye |
| the floor is blurry up close, or the bricks look huge | Texel density | The Texel density line of `## Materials` in `ART.md` (pixels per metre); the tile size is `material make --metres` | surface | same |
| the same tile again and again, like wallpaper | Repetition | A second set on some parts with `material put` and a names list such as `"Quay*"`, or a second tile from `material make` | surface | same |

## Composition

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| my eye goes to the wrong place | Focal point | The eye goes to the strongest contrast: put a lamp in `lamps[]` at that spot, or the lightest and warmest colour there, with calmer colours around it. `views[].look_at` only frames it | look | same |
| the hero melts into the wall | Value contrast | Move the light so the hero's side is lit and the wall is in shade (`sun.azimuth`, `sun.height`). Name the base colours of the hero and the wall in `## Palette` of `ART.md`; the second and third panel of `squint` show the tones | look | same |
| the path does not lead anywhere | Leading line | The route and the layout in `world.json`; `level preview` shows `plan.svg`, and the bend goes toward the goal | layout | same |
| the picture is cut off at the edge | Framing | `views[].eye`, `views[].look_at` and `views[].fov` in the look file, from the game's real camera | look | instead: the headset sets the view; keep the eye height from `## Camera` in `ART.md` |
| I get lost, nothing to steer by | Landmark | A tall, unique model placed in the layout; check it in `level preview` | layout | same |
| too busy, nothing to rest the eye on | Negative space | Fewer props in the layout, and empty ground round the focal point | layout | same |
| the level looks like a flat cut-out | Depth layers | Something near, middle and far in the frame: the layout, and the eye's place (`views[].eye`). In 2D, one picture per layer (`draw-2d`) | layout | same |

## Surfaces

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the wall is one flat colour, like paper | Surface detail | A material set with a normal picture: `game_art.py material fetch` from Poly Haven, or a painted tile made into a set with `material make`; then `material put` on the walls. In VR, large bumps are geometry, not the picture | surface | same |
| it looks like plastic | Roughness variation | `material make --roughness` sets one value for the whole set (0 to 1, default 0.8); to vary it, put a second set on some parts with `material put` | surface | same |
| it looks like grey paint, not metal | Metal or not | `material make --metal` (0 to 1, default 0); a metal is 1 | surface | same |
| it should look wet after the rain | Wetness | Wet is darker and glossier: a lower `--roughness` and a darker tile colour | surface | same |
| a line shows where two tiles meet | Seam | `material make` refuses a tile with a visible seam and says so; `game_art.py edit background-tile` closes it; look at the tile tiled 2 by 2 | surface | same |
| the skin looks like wax | Subsurface (skin, leaves) | Engine only: subsurface scattering in the engine's material; a warm base colour in the tile | engine | instead: a warm base colour in the tile, no subsurface pass |
| it should shine like lacquer or car paint | Clear coat | Engine only: a second glossy layer in the engine's material; a set has one roughness | engine | instead: a lower `--roughness` in the set |
| walls and ground are too clean | Decal | Cracks, posters and puddles as a separate small mesh or picture, made in `model-3d`; the engine draws it on top | model | instead: a small mesh with real depth when the eye is near |
| the lamp does not look lit | Emissive | Engine only: a glow colour on that part in the engine's material; `game_art.py look bake` lights what is near it, and an unlit material keeps its look | engine | same |

## Light

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| light from everywhere, no lit side and no shade side | Key light | Raise `sun.strength` against `sky.strength`, and turn `sun.azimuth` so that two sides of a house differ, in the look | look | same |
| the shade side is black | Fill light | Raise `sky.strength` (0 to 5) to lift the shade; `sky.color` sets its colour | look | same |
| the hero has no edge and blends in | Rim light | For something that stands still: a lamp behind it in `lamps[]` (`at`, `color`, `strength` in watts, 0 to 5000, `radius`). For a hero that moves: the engine's rim light, or a light that follows | look | same |
| all one colour, like a grey day | Warm against cool | `sun.color` warm and `sky.color` cool in the look; the two colours from `game_art.py look check` show it | look | same |
| things float above the ground | Contact shadow | With a bake: `look bake` draws the dark line where things touch, and moving things get a blob shadow (`scene-look` step 6). On PC without a bake: the engine's ambient occlusion and live shadows | look | instead: the baked file from `look bake`; a standalone headset needs baked shadows (Meta) |
| the shadow edge is too sharp or too soft | Soft and hard shadow | `sun.softness` (degrees, 0 to 20) for the live light; `look bake --detail` (0.25 to 4 m) for the baked edges | look | instead: the baked file from `look bake` |
| the shade is dead grey | Bounced light | `look bake` stores the light that bounces off the surfaces around, with their colour. Without a bake: the engine's global illumination or probes, or `sky.color` | look | instead: the baked file from `look bake` |
| far things look as near as close ones, or the world just ends | Fog depth | Fog colour near the horizon colour of `sky.color`; `fog.start` (metres) and `fog.density` (per metre) in the look; the formula is in `scene-look` step 7 | look | same |
| near black has no detail, near white is glare | Crushed blacks, blown whites | Near black: raise `sky.strength` or add a lamp. Near white: lower `sun.strength` or that lamp. `squint` prints the share below 5 and above 97 | look | same |

## Effects

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| nothing flies off when it breaks | Particles | The engine's particle system; this plugin writes no particle file. One puff as a picture comes from `draw-2d` | engine | instead: meshes near the viewer, not flat particles (Unreal) |
| I cannot follow the sword | Trail | The engine's trail effect, with a picture of the trail from `draw-2d` if it needs one | engine | instead: a mesh ribbon when it is near the eye |
| the fire or smoke should move | Flipbook | A row of frames: `game_art.py sheet` for the contact sheet, `pixel-character` for a walk strip | picture | instead: a mesh near the eye |
| the hit does not register | Hit flash | A short flash of the hit part's colour; its length is a setting of the game | engine | same |
| the blast has no punch | Timing | A short build-up, the largest and brightest at once, then a slow fade; the length of each part is a setting of the effect in the engine | engine | same |
| the world is dead, nothing moves | Ambient life | Small moving things (leaves, dust, birds) set in the layout or by the engine | engine | same |
| the lamp is bright but does not feel hot | Glow (bloom) | The engine's bloom on PC with a high threshold, so only the brightest parts glow; too much glow: raise the threshold | engine | instead: a sprite glow (Meta: no real bloom on a standalone headset) |
| the wet floor mirrors nothing | Reflections | PC: the engine's screen-space reflections or reflection probes (Godot: screen-space reflections are Forward+ only) | engine | instead: reflection probes |
| I want rays of light through the trees or the window | Sun beams | Engine only: volumetric light (Godot: volumetric fog is Forward+ only); on a headset, cone meshes | engine | instead: one or two see-through cone meshes; few, because transparent surfaces cost the most per pixel |

## Camera

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| it feels like a telescope | Field of view | `views[].fov` (8 to 100 degrees) in the look; `camera.fov` in `world.json` | look | instead: the headset sets the view; keep the eye height from `## Camera` in `ART.md` |
| it looks down on me like a bird | Low or high angle | A low angle makes things big and strong; a high one gives an overview. `camera.pitch` (5 to 85 degrees) in `world.json`; `views[].eye` height in the look | layout | instead: the camera is the player's head; eye height 1.6 m in `## Camera` of `ART.md` |
| a flat front view, with no depth | Three-quarter view | The front, side and three-quarter renders of `model-3d` step 5; the angle is named in `## Camera` of `ART.md` | model | same |
| the view jerks along with the hero | Follow camera | Engine only: the camera lags smoothly and looks a little ahead of the hero | engine | instead: the head moves the view; the rig follows without turning or stopping hard |
| blur the background like a film | Depth of field | Weak in play, so off in play and on only in cut scenes, in the engine's settings (Godot: not in Compatibility) | engine | avoid |
| everything smears when I turn my head | Motion blur | Off in play; on only in cut scenes, in the engine's settings | engine | avoid |
| the hit has no force | Camera shake | PC: small and short, with a switch to turn it off; a hit is also shown by the hit flash | engine | avoid |
| the camera slides along a rail next to the hero | Tracking shot | A camera moved along a path by the engine, in cut scenes only | engine | avoid |

## Animation

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the hit comes out of nothing | Anticipation | A small pull back before the move, in the clip of the animation set (`model-3d` step 3) | animation | same |
| the cape stops dead when he stops | Follow-through | Hair and cloth keep moving after the body stops; set in the clip (`model-3d` step 3) | animation | same |
| it floats, as if it has no mass | Weight | `## Animation` of `ART.md` says snappy, weighty or realistic; the clips follow it | animation | same |
| the arm moves in a straight line, like a robot | Arcs | Hands and feet move in curves; read the side render of `model-3d` step 5 and fix the clip | animation | same |
| the pose sticks for too long | Holds | A held pose is kept for a beat and then moves on; the frame count of the clip | animation | same |
| the feet skate over the ground | Foot sliding | A planted foot must not move; fix the walk clip in Blender and read the side render | animation | same |
| it jumps when the walk starts again | Loop seam | The first and last frames match; `loop_check` in the animation set of `model-3d` step 3, and the `_loop` name in `## Naming` of `ART.md` | animation | same |

## 2D and pixel art

| Sounds like | Term | Change | Who | VR |
|---|---|---|---|---|
| the pixels are scattered like dust | Cluster | Group the same colour into shapes in the `PALETTE` grid (`draw-2d` step 3b), with fewer stray pixels | picture | same |
| the black outline looks harsh | Selective outline | The outline is not all black: it takes a darker tone of the colour next to it, and a lighter tone on the lit side. In the grid, other keys for the outline on the lit side. `## Style` of `ART.md` decides between a full dark outline and this | picture | same |
| the shade looks like a screen door | Dithering | A checker of two colours only for rough material or large areas; on smooth or small areas use a middle colour | picture | same |
| the shades look like dirt | Hue shift | Darker steps turn toward blue or violet, lighter ones toward yellow; set the keys in the `PALETTE` (`draw-2d` step 3b) | picture | same |
| the shade has stripes that line up along the edge | Banding | In pixel art, break the bands so that their ends do not line up. A smooth painted gradient needs more steps than a pixel palette of 16 colours, so do not cut it to 16; `check --max-colors N` counts the colours | picture | same |
| the far layer moves at the same speed as the near one | Parallax layers | One picture per layer, scrolled at its own speed by the engine | picture | instead: real geometry for a layer near the eye |
| the corners stretch when the box grows | 9-slice frame | Corners keep their size and the middle stretches; an SVG by hand (`draw-2d`), text stays real text; the engine's 9-slice setting | picture | same |
| I cannot tell what the icon is | Icon readability | `game_art.py squint` shows the dark, middle and light tones; `check --expect-size` keeps the size | picture | same |

## Sources checked

The pages below were read on the date shown. The rows above use these facts; any other number in a row comes
from this plugin's own files.

- [Unreal Engine: XR best practices](https://dev.epicgames.com/documentation/en-us/unreal-engine/xr-best-practices-in-unreal-engine), read 2027-01-01: avoid depth of field, motion blur, head bob and camera shake; cameras taken from the player; reflection probes instead of screen-space reflections; normal maps look flat in VR, use geometry; meshes instead of flat particles near the viewer.
- [Meta: PC rendering techniques to avoid when developing for mobile VR](https://developers.meta.com/horizon/blog/pc-rendering-techniques-to-avoid-when-developing-for-mobile-vr/), blog of 2019-11-19, read 2027-01-01: bake shadows; no real bloom on a standalone headset; a glow from a sprite.
- [Godot: rendering methods](https://docs.godotengine.org/en/latest/tutorials/rendering/renderers.html), read 2027-01-01: volumetric fog and screen-space reflections only in Forward+; depth of field not in Compatibility.
- [Wet materials](https://groups.csail.mit.edu/graphics/pubs/wet_materials_egwr99.pdf), MIT CSAIL copy, read 2027-01-01: wet means darker and glossier.

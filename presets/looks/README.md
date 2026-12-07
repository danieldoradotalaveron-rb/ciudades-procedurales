# Look presets

A look preset is a JSON file holding the `grading` and `pixel_art` blocks of a
scene, i.e. its visual style, independent of any place. Scenes reuse a look
instead of copying it.

The main session will implement `extends` in the scene loader so a scene can
inherit a look preset. Until then these files are plain data and are not read
by the pipeline. Keys starting with `_` (such as `_description`) are comments.

Files:
- `collapse-noir-pixel.json`: night, mostly dark, warm fire ramp, cool neutrals,
  540x960 pixel-art grid. Kept in sync with the pilot scene by
  `tests/presets/test_looks.py`.
- `dawn.json`: cool lifted shadows, low warm glow, moderate contrast.
- `overcast.json`: flat grey light, saturation 0.7, almost no bloom.
- `golden-hour.json`: strong warm bias and orange bloom, violet shadows.
- `noir-day.json`: near black and white, hard contrast, 32-colour palette.

The alternative looks are derived from `collapse-noir-pixel.json` (same `mobile`
readability block and 540x960 grid); only the grade, matrix strengths, palette
size and dither change. Every file is checked by `tests/presets/test_looks.py`
(required blocks and numeric ranges), but only the noir one is tied to a scene.
They have not been rendered yet: judge them on a frame before using one.

## Melancholic set (agent C, task C3)

`grey-dawn`, `amber-dusk`, `blue-night`, `ashen-noon`, `storm`, `mist` and `bruised-violet`. Each is the full
`collapse-noir-pixel` blocks with another grade (`_extends` records the base; the resolver applies `extends` to scenes,
not to presets). Pair each with the atmospheres named in its `_notes` (`presets/atmospheres/`).
Seen on one smoke frame each (see `tests/presets_c`): what they change is value, contrast, glow and a slight cast.
The 540x960 art pass snaps colours to a fixed designed palette (`src/compositor/pixelart.py`; `palette_size` is not read),
so hue shifts are muted: a warm sepia or a true blue night cannot be reached by grading alone (a sepia look was dropped
for reading blue). Since A's per-look override a look can carry `pixel_art.palette`:
`{"ramps": {group: [sRGB stops...]}, "tint": [r, g, b]}` (groups: sky, neutral, cold, warmstone, smokewarm, smokecold,
ember, fire; the tint spares the accents). Example sepia: `"tint": [1.18, 0.96, 0.66]` plus warm `sky` and `cold` ramps.

A look can also inherit from another: `"extends": ["grey-dawn"]` at the top of the file layers that look under this one
(recursively, weakest first; cycles are rejected), so a variant only lists what it changes. The older files keep
`_extends` as a record of where they were copied from; it is a comment and is not applied.

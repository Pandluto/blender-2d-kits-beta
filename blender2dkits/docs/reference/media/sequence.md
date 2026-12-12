# blender2dkits.sequence

Image-sequence layers: one PNG per scene frame, as an ordinary core layer (z order, opacity, blend, blur, `visible`,
`key_opacity`, `key_position`, masks from other modules all work). Also usable as an alpha / luma source for another
layer's material.

```python
from blender2dkits import core, sequence
```

## How it renders
The timing is computed in Python (`timeline`) and written as **constant keyframes**, so it is deterministic and survives
save / reopen.
- **Numbered family** (`band%03d.png`, or a list whose names differ only in one number): one Blender image with
  `source='SEQUENCE'`; the keyed `image_user.frame_offset` picks the file number per scene frame (the method a production
  port used for its front-glass masks). No limit on file count. Missing numbers are gaps.
- **Frame maps** with more than 12 entries automatically use one sequence texture when all files belong to one
  numbered family in the same folder. Dict keys still select scene frames. Paths may repeat or run out of order,
  and missing scene keys remain gaps. To select a file-number interval directly, use
  `frames=(folder, "F%04d.png"), numbers=(first, last)`.
- **Free file names** (unrelated names): one Image Texture per file plus a keyed `Index` selector.
  Eevee has a texture-slot limit, so at most `MAX_FILES_UNNUMBERED = 12` files; more raises an error with the advice to
  rename to a numbered family.
- Hidden frames: a keyed `Show` value (0/1) multiplies the alpha.

## API
`sequence_layer(name, frames, rect, z=1, *, start_frame=1, offset=0, hold='last', opacity=1.0, blend='normal',
blur=None, soft=None, numbers=None, effects=None, frame_range=None, extension='CLIP', interpolation='Linear',
collection=None)` -> `core.Layer` (with `.seq`, a `SeqSource`). `effects` takes `blender2dkits.fx` effects (`docs/reference/effects_2d/fx.md`) and legacy
`(fn, params)` tuples (tuples first); `sequence_alpha_layer` takes `effects=` the same way.

| Parameter | Meaning |
|---|---|
| `frames` | pattern `'dir/band%03d.png'` (or `#`s), `(folder, 'band%03d.png')`, list of paths, or dict `{position: path}` |
| `numbers` | `(first, last)` file numbers to use from a pattern |
| `rect` | `(x, y, w, h)` px, top-left origin; the image is stretched to it (use the image size for 1:1) |
| `start_frame` | scene frame on which the first position appears; nothing is shown before |
| `offset` | positions skipped (+) or delayed (-): `position = first + (frame - start_frame) + offset` |
| `hold` | after the last position: `'last'` keeps it, `'loop'` wraps over first..last, `'hide'` hides, `'pingpong'` plays back to the first and forward again, forever |
| `frame_range` | scene frames to key, default the scene's `frame_start..frame_end` (build the scene range first) |

Positions: pattern / numbered list = the file numbers; other list = 0..n-1; dict = **scene frames** (`position = frame +
offset`, `start_frame` ignored). Frames without a file (dict gaps, missing numbers) are hidden. `hold` applies after the
last defined position (for a dict, after its last key).

`hold='pingpong'`: with positions `lo..hi` (`span = hi - lo`), a position `p > hi` shows `lo + r` for `r = (p - lo) % (2*span)`
when `r <= span`, else `lo + 2*span - r`. The endpoints are not repeated, so 0..3 plays `0 1 2 3 2 1 0 1 2 3 2 1 0 ...`
(period `2*span` frames). A single position just holds. Gaps (missing numbers, dict holes) stay hidden when the bounce
passes over them. Works with `offset`, `start_frame` and frame maps like the other holds, and in `sequence_source` /
`sequence_alpha_layer` (masks).

`sequence_alpha_layer(name, frames, rect, color, z=1, *, channel='luma', invert=False, ...)` (same timing and layer
parameters): a solid `color` whose alpha is the sequence's `channel` (`'luma'` with Rec.709 weights, `'alpha'`, `'r'`,
`'g'`, `'b'`) times the colour's alpha; `invert` uses 1 - channel.

`sequence_source(m, frames, *, name, numbers, start_frame, offset, hold, frame_range, uv=None, interpolation,
extension, scene)` -> `SeqSource` with sockets `.color`, `.alpha`, `.luma` (all already times Show), and
`.channel('alpha'|'luma'|'r'|'g'|'b')`. `m` is a `core.LayerMaterial`; wire the sockets yourself, e.g. as the alpha of
a gradient or text material, or through `m.apply_alpha(fn)`. `uv` defaults to the material's UV; pass another UV socket to
map the sequence differently.

`timeline(positions, frames_range, start_frame=1, offset=0, hold='last', absolute=False)` -> `{frame: position|None}`;
`parse_frames(frames, numbers=None)` -> `({position: Path}, kind)`.

The layer object carries `k2d_kind = 'sequence'` and `k2d_seq_info` (JSON: kind, file count, first/last, timing).

## Example
```python
sc = core.new_scene('demo', 886, 898)
core.color_layer('bg', (0, 0, 1920, 1080), '#2040c0', z=0)
sequence.sequence_alpha_layer('front', 'masks/front%04d.png', (0, 0, 1920, 1080), '#ff3366', z=1,
                              channel='luma', start_frame=886, numbers=(886, 898))
core.render(sc, range(886, 899), 'out')
```

## Measured (tests/sequence, Blender 5.3.0)
Noise PNGs 320x180 inside 1280x800: start / offset / hold last, loop, hide, dict frame map with gaps, list with gaps:
pixel-identical on all 12 frames. Multiply layer vs numpy: <= 1 level. `blur=2`: mean preserved, std ratio 0.14.
Reopened in a fresh Blender: frames 4 and 9 identical. `front0886..0898` as luma alpha over a colour vs numpy: max error
0.60 level (8-bit rounding). `tests/core` and `tests/platform` pass.

## With groups, rigs and masks
A sequence layer is a core layer: it can be grouped, rigged by `anim` (rotate / scale about an anchor, either order) and masked with
`mask.add_mask(..., follow=True)` so the mask turns with it. Tested in `tests/interop`: frame 1 pixel exact, rotated frames equal the
numpy bilinear lookup of the right file within 1 level, the other files differ by 20x more.

## Limits
- Timing is baked at build time for `frame_range`; changing `start_frame` / `offset` later means rebuilding the layer.
  Frames outside the keyed range keep the state of the nearest end.
- Non-numbered file sets are capped at 12 files.
- All files of one sequence should have the same size (the layer stretches whatever image is current to `rect`).
- Blender clamps the sequence window before adding the offset; the code keys a window equal to the scene range for this
  reason (do not set `image_user.frame_duration` by hand).

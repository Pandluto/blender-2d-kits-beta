# blender2dkits.mask

Shader-level masks on a layer's alpha. No compositor nodes, no extra view layer: a mask is a node group that
multiplies the alpha going into the layer's "Opacity" node by a per-pixel coverage computed from the **frame pixel
position** (origin top left of the frame, x right, y down). The mask stays put in the frame when the layer moves; move
it with its own `Offset`, or attach it to the layer with `add_mask(..., follow=True)`.

```python
from blender2dkits import core, mask
L = core.image_layer('pic', 'pic.png', (0, 0, 1920, 1080), z=2)
m = mask.add_mask(L, 'rect', rect=(300, 200, 800, 500), radius=40, feather=12)
m.key_offset(0, 0, 1, "LINEAR"); m.key_offset(200, 0, 30, "LINEAR")   # keyed position (default is CONSTANT)
m.key_feather(0, 1); m.key_feather(40, 30, curve="ease-out")   # keyed feather with an anim.py curve
m.key_expansion(0, 1, curve="ease-out"); m.key_expansion(30, 20)   # AE Mask Expansion: grow the rect by 30 px
```

## Edge rule
Shapes are signed distances `d` in px (negative inside). Coverage = `clamp(0.5 - d / w)` with `w = max(feather, 1)`.
So `feather = 0` is a 1 px linear anti-aliased edge (exact box coverage for straight axis-aligned edges; up to ~30 alpha
levels away from true area coverage on curved or diagonal edges, measured), and `feather = F` is a ramp F px wide
centred on the shape edge. `smooth` (0..1) blends the ramp towards smoothstep. `invert` flips the mask, `opacity` is the
mask strength (0 = mask has no effect). Several masks on one layer multiply by default; `mode=` (below) changes how
they combine.

## API
All helpers: `fn(tree, alpha_socket, **params) -> alpha_socket` (the socket's `.node` is the group node). `name=` names the node.
Common params: `feather=0` px, `invert=False`, `opacity=1`, `offset=(0, 0)` px, `smooth=0`.

| helper | params | group |
|---|---|---|
| `rect(tree, alpha, rect, radius=0, expansion=0, ...)` | `rect=(x, y, w, h)` frame px, corner `radius` px, `expansion` px (below) | `blender2dkits.mask_rect` (`X Y W H Radius`, `Expansion`) |
| `ellipse(tree, alpha, rect, expansion=0, ...)` | bounding `rect`; distance `k0(k0-1)/k1` (exact for circles, first-order for ellipses) | `blender2dkits.mask_ellipse` (`X Y W H`, `Expansion`) |
| `gradient(tree, alpha, p1, p2, ...)` | 1 at `p1=(x1, y1)`, 0 at `p2`, linear, clamped; `feather` unused | `blender2dkits.mask_gradient` (`X1 Y1 X2 Y2`) |
| `polygon(tree, alpha, points, margin=64, expansion=0, ...)` | `[(x, y), ...]` frame px, even-odd; baked signed-distance image of bbox + `margin` px | `blender2dkits.mask_polygon.<hash>` (`X Y W H` = baked area, `Expansion`) |
| `image(tree, alpha, path=None, array=None, rect=None, channel='alpha', feather=0, ...)` | PNG `path` or `array` (H, W[, 3/4], 0..1, top row first); `channel` alpha/luma/red/green/blue (luma = Rec.709 on code values); `rect` = px area it is stretched over (default image size at 0,0), 0 outside before invert | `blender2dkits.mask_image.<image>.<channel>` (`X Y W H`) |
| `tile_image(tree, alpha, path=None, array=None, tile_size=None, channel='luma', scale=1, rotation=0, levels=(0, 1), feather=0, ...)` | seamless repeating image mask across the frame; `scale`, `rotation` (deg clockwise), `levels=(black, white)` contrast remap, wrap-padded `feather` | `blender2dkits.mask_tile.<image>.<channel>` (`Tile W Tile H Scale Rotation Black White`) |
| `add_mask(layer, kind, follow=False, mode='intersect', **params) -> Mask` | `kind` in rect/ellipse/gradient/polygon/image/tile_image/points/bars; inserts the mask before the layer's `Opacity` node (Layer or object with an Opacity node, so text layers work) | |
| `swap_image(target, path=None, array=None, channel=None, feather=0, tile_size=None)` | swap the texture of an existing `image` or `tile_image` mask (`Mask`, `Layer`, or object) while keeping node links and animation keys | |
| `ensure_rect_group()`, `ensure_ellipse_group()`, `ensure_gradient_group()`, `ensure_polygon_group(image)`, `ensure_image_group(image, channel)`, `ensure_tile_group(image, channel)` | create the group once, return it | |

Every group exposes `Alpha` (in/out), `Offset X`, `Offset Y`, `Feather`, `Invert`, `Opacity`, `Smooth` and its shape inputs, all
keyframable; rect, ellipse and polygon also `Expansion`. `Mask` handle: `.node`, `.kind`, `.socket(name)`, `.key(name, value, frame, interpolation=None, curve=None)`,
`.key_offset(dx, dy, frame, ...)`, `.key_feather(f, frame, ...)`, `.key_expansion(e, frame, ...)`, `.key_opacity(o, frame, ...)`, `.key_window(frame=, x0=, x1=, y0=, y1=, ...)` (all with `interpolation=None, curve=None`); `curve=` takes any `anim.py` curve (CSS easing of the segment starting at the key), no curve = hard cut; `curve=` together with `interpolation=` raises `ValueError`.
`anim.ease(mask.socket('Offset X'), 'default_value', [...], curve)` works too.

## Mask Expansion (`expansion=`)
After Effects' Mask Expansion for `rect`, `ellipse` and `polygon`: `expansion` px, positive grows the shape outwards, negative
shrinks it, 0 = unchanged (pixel-identical to a mask built without it). Keyable like every other input:
`m.key_expansion(e, frame, interpolation=None, curve=None)` (= `m.key('Expansion', ...)`), hard cut by default.
Feather, invert, opacity, offset, `mode=` and `follow=True` work on the expanded shape (the feather ramp is centred on the
expanded edge, as in AE).

```python
L = core.color_layer('card', (0, 0, 800, 500), '#f0c030', z=2)
m = mask.add_mask(L, 'rect', rect=(200, 150, 400, 200), radius=10, expansion=0)
m.key_expansion(0, 1, curve='ease-out'); m.key_expansion(60, 24)       # grows 60 px on every side, corners round to 70
p = mask.add_mask(L, 'polygon', points=[(100, 400), (300, 300), (500, 420)], expansion=-8, feather=6)   # shrunk 8 px
```

| kind | what the expansion E does | how (group input `Expansion`, the last input) |
|---|---|---|
| `rect` | grown by E on every side, corner radius `Radius + E`; sharp corners round off with radius E. E < 0: shrunk, radius `max(Radius + E, 0)`; gone when `W` or `H` + 2E <= 0 | signed distance minus E (the rounded-rect distance is exact, so this is the true offset curve) |
| `ellipse` | radii `W/2 + E` and `H/2 + E` around the same centre: an ellipse again (not the exact offset curve of an ellipse, which is not an ellipse; for a circle the two are the same). Empty when a radius reaches 0 | radii plus E in the shader; a flag adds 1e6 to the distance when a radius is <= 1e-4 px |
| `polygon` | the edge moves by E: growing rounds convex corners off (radius E) and keeps concave ones sharp, shrinking does the opposite | the baked signed-distance field is thresholded at E instead of 0 |

- **Polygon range:** the field is baked for the bbox + `margin` px and clamped there, so keep every keyed `|expansion| + feather / 2`
  below `margin - 2`. A nonzero `expansion` given at build time raises `margin` to at least `|expansion| + max(feather, 1) / 2 + 4`
  (a mask without expansion keeps its bake and picture).
- **Polygon precision:** Blender uploads float images to the GPU as half floats by default. That is exact enough at the edge
  (distance 0), but an expanded edge reads the field at |d| = E, where half floats step 1/128 px at 8-16 px and 1/16 px at
  64 px (measured: 6 code values off at E = 70). So a polygon mask built with an expansion, or one on which
  `Mask.key('Expansion', ...)` / `key_expansion` is called, uses a full-float copy of its distance image
  (`k2d_mask_poly_<hash>_f`, `image.use_half_precision = False`, with its own group `blender2dkits.mask_polygon.<image>`; keying
  moves the node to that group and keeps its input values, keys and links). The half-float image stays shared by the masks
  with the same points and margin that use no expansion, so they keep the old upload and render exactly as before. Typing a
  value into the group input by hand does not switch it; key it, or build the mask with an expansion.
- **Thin shapes:** the 1 px anti-aliased edge comes from the distance, so a shape shrunk to a sliver thinner than 1 px still shows at
  about half strength until it is gone (rect, polygon), and an ellipse whose smaller radius goes from just above 0 to 0 drops out in
  one frame. The same as a rect with a tiny `W` before this change (follows from the edge rule; not measured).
- **Old files:** a `blender2dkits.mask_rect` / `_ellipse` / `_polygon.*` group saved before this change has no `Expansion` input.
  Building a mask on it with `expansion=0` works as before; a nonzero expansion, or `key_expansion`, raises an error that says to delete
  the old group and rebuild.
- Tested (`tests/mask/run.py`, a second 16-cell scene x 4 frames): rect grown 12 (sharp corners round off), rect radius 25 shrunk 15,
  ellipse +20, ellipse -25 with feather 10, polygon +10, polygon -6 with feather 6, polygon +70 (margin raised), an ellipse shrunk away,
  rect +16 inverted and feathered, rect + ellipse both expanded in `add` mode with an offset; keyed rect 0 -> 30 linear, ellipse
  0 -> -30 ease-in-out, polygon 0 -> 12 hard cut: all within 1 level (hard) / 2 levels (feathered) of the numpy model. Rect, ellipse,
  polygon with `expansion=0`: identical to the same masks without it (max diff 0), and the first scene of the test renders
  exactly as before the change (MAE 0). Save + reopen in a fresh Blender: identical (max diff 0).

## Compositing modes (`mode=`)
`add_mask(layer, kind, mode=..., **params)` combines the new mask with the masks already on the layer, with CSS
`mask-composite` semantics. With `m` = the masks combined so far and `k` = the new mask (0..1, after its own invert / feather):

| `mode` | result | meaning |
|---|---|---|
| `'intersect'` (default) | `m * k` | only where both cover (what several masks always did: unchanged, pixel-identical) |
| `'add'` | `k + m * (1 - k)` | union |
| `'subtract'` | `m * (1 - k)` | cut `k` out of what is there |
| `'exclude'` (alias `'difference'`) | `m * (1 - k) + k * (1 - m)` | where exactly one of the two covers |

- **Order:** masks fold in the order they are added: `m` starts from the first mask and each later `add_mask` applies its mode to the
  running result, so add-then-subtract and subtract-then-add differ. Masks are combined first; the combined mask multiplies the layer
  alpha once (a layer with non-opaque material alpha keeps it).
- **First mask on a layer:** there is no `m` yet. `intersect`, `add` and `exclude` give `k` itself (CSS: the first layer is just itself).
  `subtract` subtracts from the full layer, `1 - k` (After Effects: the first Subtract mask cuts a hole in the whole layer).
- **Strength:** `opacity` is the strength of the operation in every mode (0 = this mask has no effect). For `add` / `subtract` /
  `exclude` it scales `k` before the formula (`k -> opacity * k`); for `intersect` it is the old `1 - opacity * (1 - k)`.
- **Every kind** (rect, ellipse, gradient, polygon, image, points, bars), `follow=True`, `offset` / `feather` / `opacity` keys and the
  `Mask` handle work with every mode. The **mode itself is fixed**, not keyframable (animate `Opacity` instead: a mask whose
  opacity goes 0 -> 1 fades its operation in).
- **Stored:** custom property `k2d_mask_mode` on the mask's group node (`Mask.mode`). Group nodes keep `Alpha` as output 0 and gain two
  outputs, `Cover` (the intersect factor) and `Amount` (`Opacity * inverted shape`). For `add` / `subtract` / `exclude`, a Math
  multiply node labelled "mask combine" (custom property `k2d_mask_combine`) feeds the "Opacity" node with
  `unmasked alpha * combined mask`; a layer that only uses `intersect` keeps the old alpha chain with no extra node.
- **Old files:** a `blender2dkits.mask_*` group saved before this change lacks `Cover` / `Amount`. Using a non-default mode on it
  raises an error that says to delete the old groups and let blender2dkits create them again; the default mode never needs them.
- `points_layer` / `bars_layer` use the plain (intersect) mask; use `add_mask(layer, 'points', ..., mode=...)` for other modes.

```python
L = core.color_layer('card', (0, 0, 800, 500), '#f0c030', z=2)
mask.add_mask(L, 'rect', rect=(40, 40, 520, 380), radius=30)                          # the card shape
mask.add_mask(L, 'ellipse', rect=(400, 100, 300, 300), feather=20, mode='add')         # plus a soft blob
hole = mask.add_mask(L, 'rect', rect=(200, 150, 240, 160), mode='subtract')            # minus a window
hole.key_offset(0, 0, 1, 'LINEAR'); hole.key_offset(120, 0, 30, 'LINEAR')              # that slides
```
Tested (`tests/mask_ops`, 16 cells x 4 frames): each mode hard and feathered with 3 overlapping masks, both orders of add / subtract,
subtract as first mask, intersect after a combine, `difference` with reduced opacity, gradient + polygon + rect, a keyed subtract offset and keyed
add opacity, `follow=True` on a moving layer: all within 1 level (hard) / 2 levels (feathered) of the numpy fold.

## Following the layer (`follow=True`)
`add_mask(layer, kind, follow=True, **params)`: the mask is attached to the layer. Its coordinates are the frame px of the
layer's **rest pose** (its `matrix_basis` position when `add_mask` is called, before animation; group and pivot chains are the
identity at rest, so it does not matter whether the layer is rigged or grouped yet), and the shader evaluates it in the
object's local space, so it moves, rotates and scales with the layer's own keys, its `anim.rig` pivot and every group above
it (nested groups included). It works for any layer with an `Opacity` node: image, colour, poly, sequence, text.
- Group inputs added: `Follow` (0/1), `Rest X`, `Rest Y` (rest position in px). The helpers `rect`, `ellipse`, `gradient`,
  `polygon`, `image` take `follow=False, rest=(0, 0)` for use without `add_mask`. With `follow=0` the result is bit-identical.
- `Offset`, `Feather`, shape inputs and keys stay in rest-frame px: `key_offset` moves the mask relative to the layer.
- Under a scale `s` of the layer the mask scales too, so a 1 px anti-aliased edge (and a feather of F px) becomes s (F * s) px
  wide on screen; the edge position stays exact.
- Call `add_mask` while the layer is at its authored position (a layer whose `location` is keyed through `core.key_position` is
  taken at its current-frame location; the mask then follows those keys too, relative to that pose).
- Tested (`tests/interop`): sequence layer in a group, rotated 25 deg by an `anim` key: mask edges within 0.06 px of the rotated
  rectangle on 24 rows per frame; interior equals the numpy bilinear lookup within 1 level; mask added before or after the
  group / rig gives the same picture; `follow=False` keeps the mask at its frame position.

## Notes and limits
- Polygon/image groups are per image (Blender has no image socket); identical polygons reuse one image and group.
- Polygon: keep keyed feather (plus |expansion|) below `margin - 2` and keyed offsets modest (the field is baked for bbox + margin and continues
  constant outwards). Integer offsets sample the field exactly; fractional ones interpolate bilinearly (tiny error at sharp corners).
- Image mask `feather` is static: a baked Gaussian blur, sigma = feather / 2, padded so edges blur outwards. Generated images are
  packed into the .blend.
- Masks live in frame space by default; a layer moved/rotated by `anim.py` does not carry its mask along (default,
  unchanged). Pass `follow=True` to `add_mask` to attach it, see below.
- Tested (`tests/mask/run.py`, 16 cases x 4 frames, 960x720): all within 1 level (hard) / 2 levels (feathered), keyed offsets exact.

## Batch marks: `points`, `bars`, keyed reveal window
For dot grids and tick rows without building arrays yourself. Both bake **one** coverage image (numpy, inside the helper) of the marks'
bounding box, pixel aligned, and sample it through the group `blender2dkits.mask_marks.<image>`; the arrays never leave the module.

| helper | params | notes |
|---|---|---|
| `points(tree, alpha, points, radius=None, sigma=None, amp=1, window=None, invert, opacity, offset, name, follow, rest)` | `points=[(x, y)]` or `[(x, y, size)]`, frame px (pixel centre = +0.5); exactly one of `radius` (hard disc, true area coverage, analytic to 1/64 px) or `sigma` (Gaussian `amp * exp(-d^2 / 2 sigma^2)` at pixel centres) | overlaps take the max |
| `bars(tree, alpha, rects, amp=1, window=None, ...)` | `rects=[(x, y, w, h)]` frame px, sub-pixel edges, exact box coverage | overlaps take the max |
| `points_layer(name, points, color, radius=None, sigma=None, amp=1, z, opacity, blend, collection, blur, soft, effects, **mask_kw)`, `bars_layer(name, rects, color, ...)` | colour layer exactly covering the marks' bounding box, mask attached (`follow=True` by default); returns the `core.Layer`, mask handle `layer.marks` | `mask_kw` = window, invert, opacity, offset, name, follow |
| `add_mask(layer, 'points' / 'bars', ...)` | same params as the helpers | |

- **Baked, documented:** node math cannot take a list of points, so the marks are baked once per distinct set into a float image (16 bytes per pixel
  of the bounding box, packed into the .blend: 100 x 100 px = 160 kB, a full 1920 x 816 field = 25 MB, so bake only the area you need). The marks
  are therefore fixed shapes; everything else is live: `offset`, `invert`, `opacity`, `follow`, and the reveal window.
- **One colour per mark** (`points_layer` / `bars_layer`): `color` is one colour (a string or an `(r, g, b[, a])` tuple, unchanged: a plain
  colour layer) or a list with exactly one colour per rect / dot (`'#rrggbb'` or `(r, g, b[, a])` code values; the alpha multiplies that mark;
  a wrong count raises `ValueError`). The colours are baked into a second float RGBA image on the same pixel grid as the coverage (16 bytes
  per px, packed; coverage and colour images are shared between identical sets) and sampled 1:1 with no filtering, so each mark keeps its
  exact colour. Where marks overlap a pixel takes the colour of the mark with the higher coverage, the later one on a tie (whole-pixel bars:
  list order, last wins; it is a pick, not an "over" blend of partly covered edges). `amp`, `window`, `opacity`, `blur`, `soft`, `blend`,
  `effects` (they see the per-mark colour), `show`, keys, groups and `readback.describe` (kind `marks`) work as with one colour. Not
  available for the bare `bars` / `points` / `add_mask` helpers (a mask has no colour).

  ```python
  ink = mask.bars_layer('ink', [(x, y, w, 1) for x, y, w, c in rows], [c for *_, c in rows], z=5)   # 1 px bars, one colour each
  core.show(ink, [12, 13])
  ```
- **Reveal window** (no stacked masks): `window=(x0, x1[, y0, y1])` in frame px shows only the marks inside the box; its edges are exact 1 px box
  coverage and all four are group inputs `Win X0 Win X1 Win Y0 Win Y1`, keyable: `m.key_window(frame, x0=None, x1=None, y0=None, y1=None)` (or `m.key_window(x0=.., x1=.., frame=..)`, the convention form) (constant
  by default). A sweep from right to left is `x1` fixed large and `x0` keyed per frame; a growing region keys both edges.
- Measured (`tests/marks`): 72 dots r 2.3 within 0.8 level of a 2048-step numpy integral; 50 sigma 1.6 dots within 0.5 level; 33 sub-pixel bars within
  0.5 level; a keyed right-to-left sweep over 4 frames within 0.5 level (8-bit rounding) on every frame.

- Measured (`tests/bars_color`, 1920 x 816): 1200 whole-pixel bars with 1200 distinct colours match the numpy paint-in-order model exactly
  (0.00 level, 218956 px covered); built in 0.21 s, 4 frames rendered in 1.7 s on the local GPU (the .blend with the baked images is 0.3 MB,
  deflate-compressed; in memory the two float images of a full frame are 2 x 25 MB). One colour as a list of identical colours renders
  pixel-identical to the plain colour. With per-mark colour: `amp` 0.5 + keyed opacity, per-bar alpha, invert effect, keyed window, group
  opacity within 0.5 level, 18 coloured sigma dots within 0.7 level (Gaussian model), blur 1.5 keeps the channel energy within 0.1 %.

## Keyframe defaults
`Mask.key`, `key_offset`, `key_feather`, `key_opacity`, `key_window` now default to **CONSTANT**, like `core.key` and every other `key_*`
(they used to default to LINEAR). Pass `'LINEAR'` for a ramp (or `curve=` for an easing). Only `tests/mask` depended on the old default
(`key_rect_offset`, `key_polygon_offset`, `key_opacity` cases keyed two frames and read the ramp): they now pass `'LINEAR'` explicitly, results unchanged.

For a gradient mask, `p1=(x1, y1, x2, y2)` and `p1=((x1, y1), (x2, y2))` both specify the full axis.
You can also supply separate `p1` and `p2`. Values are frame pixels, measured at the rest pose when `follow=True`.

## Tileable texture masks and hot-swapping (`tile_image` / `swap_image`)

Use `kind='tile_image'` (or `mask.tile_image(...)`) when a paper grain, halftone pattern, or halftone stencil must repeat seamlessly across a layer or follow a rigged/animated layer via `follow=True`.

```python
import numpy as np
from blender2dkits import core, mask

sc = core.new_scene('tile_mask', 1, 5, 640, 360)
checker = np.zeros((32, 32, 4), dtype=np.float32); checker[..., 3] = 1.0
checker[:16, :16, :3] = 1.0; checker[16:, 16:, :3] = 1.0

layer = core.color_layer('ink', (40, 40, 560, 280), '#1f3a8a', z=5)
m = mask.add_mask(layer, 'tile_image', array=checker, channel='luma', scale=1.0, rotation=45.0, levels=(0.2, 0.8), follow=True)
mask.swap_image(m, array=1.0 - checker, channel='luma')  # keeps follow links, Rotation, Levels, and keyframes intact
```

- **Controls & wrap safety**: `tile_size` overrides physical tile `(w, h)` px; `scale` and clockwise `rotation` repeat around the layer/frame tile grid; `levels=(black, white)` remaps contrast before masking; `feather` blurs using periodic wrap padding so no dark seam appears along tile borders.
- **Measured (`tests/tracefx/run.py`)**: `tile_image` checker sampling exact `(0, 255, 255, 0)`, `follow=True` tracks layer offset with `diff=0.00`, `swap_image` updates live mask pixels while `readback.describe` preserves `kind='tile'`, `mode='intersect'`, and animated `Rotation`/`Levels` sockets.

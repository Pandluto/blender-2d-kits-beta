> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.core

Layered 2D scenes in Blender 5.3, built from plain Python calls (headless, deterministic).
Pixel space: origin top left of the full frame, x right, y down. 1 px = 0.01 BU, orthographic camera, Eevee,
filter size 0, Standard view transform, PNG 8-bit RGB. Layer colours are CSS sRGB code values; blending is done on
those values and the compositor decodes sRGB to scene-linear once at the end, so output PNG values equal the input
code values.

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import core
```

## Scene
`new_scene(name, frame_start, frame_end, width=1920, height=1080, fps=30, letterbox=None)` -> scene.
Resets the Blender file (empty factory settings). `letterbox=(top_px, bottom_px)` adds black bars (z=900).
Layer z must be below 899.

## Layers
All return a `Layer` (`.obj`, `.material`, `.name`). Common parameters: `z` (stacking order, higher is in front),
`opacity` (0..1), `blend` (any of the 16 CSS names in `core.BLENDS`, see Blend modes below), `effects` (a list of `blender2dkits.fx` effects, e.g. `[fx.saturate(1.2), fx.blur(6)]`, executed in list order: the leading
shader-stage effects are built in the material between the source and the emission, the rest in the layer's compositor pass; see
`docs/reference/effects_2d/fx.md`. Legacy `[(fn, params)]` tuples, each applied as `fn(tree, colour_socket, **params) -> colour_socket`, still work
and must come first), `blur`, `soft` (below).

| Function | Geometry (px, top-left origin) | Source |
|---|---|---|
| `image_layer(name, path=None, rect=None, ..., array=None, fit='fill', position=('50%', '50%'))` | `rect=(x, y, w, h)`; None = image size at (0,0) | PNG (or a numpy `array`), raw code values and alpha (`extension='CLIP'`, `interpolation='Linear'`); `fit` / `position` = CSS `object-fit` / `object-position` (below) |
| `color_layer(name, rect, color, ...)` | `rect` | any CSS colour (`rgba()` below), `'color(xyz-d65 x y z)'` or `(r,g,b[,a])` |
| `gradient_layer(name, rect, stops, endpoints, ..., bbox=False)` | `rect` | `stops=[(pos 0..1, colour, alpha)]`; `endpoints=(x1,y1,x2,y2)` px relative to the rect's top-left; `bbox=True` = SVG objectBoundingBox diagonal (endpoints ignored) |
| `poly_layer(name, points, color, ...)` | `points=[(x,y)]` full-frame px | solid colour; UVs from the bounding box |

### Colours: `rgba(color, alpha=1.0)`
Every function that takes a colour goes through `core.rgba`, which returns `(r, g, b, a)` floats, sRGB code values 0..1. It reads (case-insensitive, spaces around are ignored):

| form | examples | notes |
|---|---|---|
| hex | `#rgb` `#rgba` `#rrggbb` `#rrggbbaa`, bare `rrggbb` | the last is what the function always accepted |
| `rgb()` / `rgba()` | `rgb(255, 128, 0)`, `rgba(255,128,0,.5)`, `rgb(255 128 0 / 50%)`, `rgb(100% 50% 0%)` | channels are numbers 0..255 or percentages (they may be mixed, as in CSS Color 4), alpha a number 0..1 or a percentage; `none` counts as 0; out-of-range values are **clamped** (`rgb(300, -20, 0)` is red) |
| `hsl()` / `hsla()` | `hsl(120, 100%, 50%)`, `hsl(0.5turn 100% 50%)`, `hsla(240deg, 50%, 25%, .4)` | hue: a number of degrees (any value, wraps) or with `deg` `rad` `grad` `turn`; s and l percentages, a bare number counts as percent; clamped to 0..100 % |
| keywords | `transparent` (0, 0, 0, 0), the 148 CSS names (`red`, `rebeccapurple`, `grey` and `gray`, ...; table: `core.NAMED_COLORS`) | |
| `color(xyz-d65 x y z)` | | converted to sRGB code values, as before |
| tuple / list | `(0.1, 0.2, 0.3)`, `(r, g, b, a)` | code values 0..1 |

Channel values are not rounded to 8 bit (`rgb(128, 0, 0)` gives `128 / 255`). An alpha the colour **carries** (`#ff000080`, `rgba(...)`, `transparent`, a 4-tuple)
wins over the `alpha` argument, which is only used for colours that carry none. Anything else raises `ValueError`. (`fx.parse_color`, used by the
colour parameters of `fx`, passes strings to `core.rgba`, so it takes the same list; its tuples must be within 0..1. Text colours
take the same strings too, see `docs/reference/composition/text.md`.) Tested in `tests/core_helpers`: a 62-row table, `hsl()` against `colorsys` on 720 points, the
148 names against a checksum of matplotlib's CSS4 table, and 19 malformed inputs.

### Arrays and PNG files: `write_png`, `image_layer(array=...)`
`write_png(path, array, compress_level=1)` writes a numpy array as a PNG without Pillow and returns the `Path`. `array` is `(H, W)` or `(H, W, 1)` grey, `(H, W, 2)` grey + alpha, `(H, W, 3)` RGB or `(H, W, 4)` RGBA, **row 0 at the top**. `uint8` = code values 0..255; float (any width) = code values 0..1, clipped and rounded with `np.rint`; NaN / inf and every other dtype raise `ValueError`. Alpha is stored as given (straight), nothing is converted, which is also how `image_layer` reads a PNG, so a round trip is exact (tested: decoded by an independent reader, and read back by Blender including alpha-0 pixels). Missing folders are created; the file is written to a temporary name and renamed.

`image_layer(name, array=arr, ...)` takes the array instead of `path`: it is written to `<bake cache>/images/img_<hash>.png` (`bake.cache_dir()`; the name comes from the pixels, so the same pixels are written once, and float and uint8 versions of the same picture share a file) and loaded from there. Give `path` or `array`, not both. The layer is an ordinary image layer; the file lives in the cache folder, so keep that folder as long as the .blend is used.

### `image_layer(fit=..., position=...)`: CSS `object-fit` / `object-position` inside `rect`
`fit` is one of `core.FITS = ('fill', 'contain', 'cover', 'none', 'scale-down')`, default `'fill'` (the old behaviour: the image is stretched over the rect).
`'fill'` is the CSS name; `'stretch'` (the name `video.video_layer` used first) is accepted as an alias (`core.FIT_ALIASES`), in `fit_box` too.
The others keep the image's aspect ratio. With the image `iw x ih` and the rect `w x h` (px):

| fit | drawn size | result |
|---|---|---|
| `fill` | `w x h` | stretched |
| `contain` | `iw*k x ih*k`, `k = min(w/iw, h/ih)` | the whole image, transparent margins along the longer side |
| `cover` | `k = max(w/iw, h/ih)` | the rect filled, the rest cropped |
| `none` | `iw x ih` | natural size; margins or a crop, per axis |
| `scale-down` | `k = min(1, w/iw, h/ih)` | `none` or `contain`, whichever is smaller |

`position` (default `('50%', '50%')`) places the drawn image: each of x, y is `'N%'` (the CSS rule: the point at N % of the image is put on the point at N % of the rect, i.e. `(rect - drawn) * N / 100`), a number or `'Npx'` (offset of the image's left / top edge from the rect's), or a keyword (`left` `center` `right` `top` `bottom`); also one string such as `'left top'`, `'center'`, `'right'`. `core.fit_box((iw, ih), (w, h), fit, position)` returns the drawn box `(dx, dy, dw, dh)` relative to the rect, which may stick out of it.

How it is built: for any fit but `'fill'` the plane covers only the **visible part** (the drawn image intersected with `rect`) with the matching UV window, so margins are simply outside the plane (transparent) and a crop is a UV crop. Consequences: the layer's own rect (`readback`'s `rect`, `key_position`'s origin) is that visible part, which for `contain` is smaller than `rect`; `extension='CLIP'` is sampled as `'EXTEND'` (the plane is the clip; the half-texel soft edge of `CLIP` that `'fill'` keeps does not appear); fractional edges follow Eevee's pixel-centre rule (a pixel is in when its centre is inside the plane). A drawn image that does not overlap `rect` raises `ValueError`. Measured (`tests/core_helpers`, two image aspect ratios x two rect aspect ratios x 5 fits x 4 positions = 68 cases against a numpy bilinear reference written from the CSS rules): interior pixels within 1.46 code values, the layer rect equals the expected visible box, and no pixel within 0.6 px of an edge is wrong (pixels whose centre lies exactly on an edge are not judged: in or out is the rasteriser's rule). Shrinking an image a lot with `interpolation='Linear'` may pick a mip level (measured 93 code values off a bilinear reference at 200x150 into 103x71); use `interpolation='Exact'` there (0.96 off).

### Blend modes
`blend=` takes the 16 CSS `mix-blend-mode` names (`core.BLENDS`, hyphenated): `normal`, `multiply`, `screen`, `overlay`,
`darken`, `lighten`, `color-dodge`, `color-burn`, `hard-light`, `soft-light`, `difference`, `exclusion`, `hue`,
`saturation`, `color`, `luminosity`. It works everywhere `blend=` exists (every layer function, `group`, `text_layer`,
`mask.points_layer` / `bars_layer`, sequence layers, `register_layer`). Names are case-insensitive and `_` counts as `-`
(`norm_blend`), so the old spelling `'soft_light'` still works. The canonical name is what gets stored in `k2d_blend`
(`'soft-light'`); `finalize` normalises on read, so a layer from an older .blend that stores `'soft_light'` renders as
before (tested). An unknown name raises `ValueError`.

Layers with `blend != 'normal'` are rendered in their own view layer and blended in the compositor onto everything
below (opaque backdrop assumed), on code values, with the W3C Compositing and Blending formulas: the straight source
colour `cs` is blended with the backdrop `cb` to `B(cb, cs)`, then `cb * (1 - a) + B * a` (`a` = layer alpha x opacity);
the backdrop alpha is kept. Consecutive normal layers share a view layer (Eevee alpha blending, z order).

| Mode | `B(cb, cs)` | Built as |
|---|---|---|
| multiply / screen | `cb*cs` / `cb+cs-cb*cs` | Mix node |
| overlay / hard-light | `HardLight(cs, cb)` / `cs <= .5 ? multiply(cb, 2cs) : screen(cb, 2cs-1)` | Mix OVERLAY (hard-light: inputs swapped) |
| darken / lighten | `min` / `max` | Mix node |
| color-dodge | `cb=0: 0; cs=1: 1; else min(1, cb/(1-cs))` | Mix DODGE |
| difference / exclusion | `abs(cb-cs)` / `cb+cs-2*cb*cs` | Mix node |
| color-burn | `cb=1: 1; cs=0: 0; else 1-min(1, (1-cb)/cs)` | node group `blender2dkits.blend_color_burn` |
| soft-light | W3C cubic/sqrt form (`D(cb)`) | node group `blender2dkits.blend_soft_light` |
| hue / saturation / color / luminosity | `SetLum(SetSat(cs, Sat(cb)), Lum(cb))`, `SetLum(SetSat(cb, Sat(cs)), Lum(cb))`, `SetLum(cs, Lum(cb))`, `SetLum(cb, Lum(cs))` (Lum = .3R+.59G+.11B, ClipColor included) | node groups `blender2dkits.blend_hue`, `_saturation`, `_color`, `_luminosity` |

The six Math networks are node groups (`ensure_blend_group(mode)`, created once per file, inputs `Backdrop` and `Source`
(straight RGB), output `Color`), so they appear as one labelled node in the compositor; the nine single-Mix modes stay
inline. Blender's own SOFT_LIGHT / HUE / SATURATION / COLOR / VALUE / BURN differ from W3C and are not used. Details and
the two verified simplifications (branch-free SetSat, one ClipColor multiplier): `docs/notes/blend_modes.md`.

Precision: Eevee's render pass carries about one half-float step (about 5e-4 of full scale) of error on code values.
Most modes turn that into at most 1 code value. `color-dodge` and `color-burn` divide by `1-cs` / `cs`, and `luminosity`
/ `hue` / ... divide in ClipColor, so where the formula is ill-conditioned (dark backdrop under a near-white source for
dodge, near-white backdrop under a very dark source for burn; low source alpha divides the noise by alpha) the result can
be several code values off (measured up to 9). `tests/blend_modes` reports the error on well-conditioned pixels (worst
0.79) separately from these.

### Per-layer blur
Every layer function takes `blur=` (Gaussian sigma in px, or `(sigma_x, sigma_y)`) and `soft=(sigma_px, mix)` (the
sharp/blurred mix, measured step width `sigma * sqrt(mix)`). Both are implemented with `blender2dkits.blur`
(`gaussian` / `soft`) in `finalize`: a blurred layer is rendered in its own view layer, blurred on its own premultiplied
pass (so transparent edges blur correctly), and only then blended onto the stack below (normal = alpha over, or the
any non-normal blend). If both are given, `blur` is applied first and `soft` on that result. Layers
without blur render exactly as before (they still share view layers). The blur is static; change it with
`set_blur(layer, blur=None, soft=None)` (None clears; accepts a Layer or an object); `layer_blur(layer)` returns
`((sx, sy) | None, (sigma, mix) | None)`. The layer's edge spread in the output is that sigma (measured 2.018 px for
`blur=2` in the platform test). Pixels outside the frame are not blurred in (no extended bounds).

### Per-layer pixelate
Every layer function (`image_layer`, `color_layer`, `gradient_layer`, `poly_layer`, `ring_layer`, `line_layer`) and `group`
takes `pixelate=`: the cell size in whole px, a number (`4` = 4 x 4) or `(cx, cy)` (`(7, 3)` = 7 wide, 3 high). `1` / `(1, 1)` /
`None` = off (the layer then shares view layers as usual). Text layers, mask `points_layer` / `bars_layer` and sequence
layers have no `pixelate=` argument; call `set_pixelate(layer, ...)` on them.

Definition: the frame (the scene's resolution) is cut into cells of `cx` x `cy` px with the grid anchored at the frame's
top-left corner (0, 0): cell columns start at x = 0, cx, 2cx, ..., cell rows at y = 0, cy, 2cy, .... Every cell becomes
the **mean of its premultiplied RGBA** (all four channels, so a half-transparent cell keeps its mean alpha and a transparent
corner of a cell pulls the colour towards black before the later alpha-over, which is the usual box-filter result). Cells
cut by the right / bottom frame edge are smaller and average only the pixels inside the frame. The grid is the frame's, not
the layer's: moving the layer (`key_position`) does not move the cells. The mean is exact (tested to <= 1 code value
against numpy, i.e. 8-bit rounding only).

Order of the per-layer passes in `finalize`: **fx stack (compositor part), blur (or keyed blur sigma), soft, pixelate, matte, opacity, blend**
(`blur=` / `soft=` / `pixelate=` are shorthand for the same effects appended at the end of the stack, see `docs/reference/effects_2d/fx.md`). So a
blurred layer is pixelated from its blurred picture (flat cells), and the matte / opacity / blend see the pixelated result.
For a group it is the same order, applied once to the composite of the members.

`set_pixelate(layer, pixelate=None)` sets or clears it (stored as the custom property `k2d_pixelate = [cx, cy]`);
`layer_pixelate(layer)` returns `(cx, cy)` or None. Cell sizes must be whole pixels >= 1 (`ValueError` otherwise); fractional
cells are not supported.

Implementation (`core._pixelate`): square cells use Blender's compositor **Pixelate** node. Measured in 5.3 (`Size` is one
integer, no anisotropic option): it is an exact box mean of all four channels for any whole size, and the grid starts at the
buffer's bottom-left, so the pass is flipped in Y around the node (a Flip Y before and after) to anchor at the top-left. Cells
that are not square use `core._cell_mean`: a window sum at every pixel by binary doubling (Translate nodes with Nearest
interpolation and Mix ADD, O(log cx + log cy) nodes; RGB and alpha as two chains because the Mix node keeps only the first
input's alpha), taken at each pixel's cell origin with an exact Displace (cell geometry from the Image Coordinates node), and
divided by the number of in-frame pixels of the cell. That network also handles square cells (tested against the same
numpy reference); it is only not used for them because the node is cheaper.

Not done: a keyframable cell size (the node count of the general network depends on the size; the Pixelate node's `Size`
socket could be keyed for square cells only) and an anchor offset (the window trick cannot sample cells that start left of /
above the frame).

### Registering other objects as layers
A core layer is an object with custom properties: `k2d_z` (stack order, float), `k2d_blend`, optional `k2d_blur` /
`k2d_soft`, `k2d_pixelate`, `k2d_origin` (`(px, px)` offset from the object location to the layer's top-left, used by
`key_position`), optional `k2d_kind` (written by layer modules; text sets `text`), and the `k2d_pass_*` collections that
`finalize` creates. Other modules keep their own source parameters under their own prefix (text: `k2d_text_*`).
`register_layer(obj, z, blend='normal', collection=None, blur=None, soft=None, pixelate=None)` writes the core properties and links the
object; give it a material built with `LayerMaterial` (a node named `Opacity`) so `key_opacity` works. The text module
does exactly that, see `docs/reference/composition/text.md`.

### Material builder

`LayerMaterial` already sets `surface_render_method='BLENDED'` for smooth alpha in EEVEE. For custom additive lights and UV-centred radial falloff, see the [layer3d material notes](../scene_3d/layer3d.md#custom-light-materials).
`Graph.split_color(colour)` / `Graph.join_color(r, g, b[, a])` separate / combine a colour in either tree type (Shader or Compositor nodes,
chosen by the tree; alpha exists only in the compositor). `LayerMaterial(name)` (a `Graph`): set `m.color` / `m.alpha` (sockets or values), call `m.apply(fn, **params)` /
`m.apply_alpha(fn, **params)` to insert effects, then `m.finish(opacity)`. `finish` adds a Math node named
`Opacity` (keyframable) and Emission -> Transparent mix -> Output. Helpers on `Graph`: `op`, `vec`, `mix`, `tex`, `texel`,
`ramp`, `node`, `arrange`; also `rgba(colour, alpha)`, `put(tree, socket, value_or_socket)`, `load_image(path)`. `Graph.tex(path_or_image, uv=None, extend='EXTEND', interp='Linear')`
returns `(colour, alpha)`; it takes a PNG path or a bpy Image, and `interp` may be `'Exact'` (below).

## Animation (hard cut by default; one key convention, see `CONTRACT.md`)
Every `core.key_*` is `key_<thing>(target, <value(s)>, frame, interpolation=None, curve=None)`: `curve=` is the CSS easing of the
segment that STARTS at this key (`anim.parse_curve`: names, 4-tuple, `'cubic-bezier(...)'`; written to `k2d_anim_curves`, reported by
`readback.describe`); no `curve` = hard cut. `interpolation=` ('CONSTANT' / 'LINEAR' / 'BEZIER') still works; passing both raises
`ValueError`. The full table of key functions is in `docs/reference/motion/anim.md`.
- `key(target, prop, value, frame, interpolation=None, curve=None)` - target: any ID or node socket (`prop='default_value'`).
  The interpolation is set on the inserted key itself (Blender ignored the user preference for node-socket keys and
  produced Bezier; fixed here, so `key_opacity` cuts are really constant).
- `set_interpolation(target='all', interpolation='CONSTANT')` - every key of all actions, or of one object.
- `visible(layer, first, last=None, scene=None)` - show only on frames first..last (render + viewport). `show(layer, frames)` (below) is the recommended form.
- `key_position(layer, x, y, frame, interpolation=None, curve=None)` - in the layer's OWN coordinates (the object `location`): rect
  layers: top-left px; poly layers and groups: px offset from the authored position. On a layer with an `anim` pivot, rotation or
  scale it moves inside the rotated / scaled frame; it then warns once per session and points to `anim.key_position`.
- `key_offset(layer, dx, dy, frame, interpolation=None, curve=None)` - px offset from the authored position, in the layer's own
  (pre-transform) coordinates, any layer kind; `key_offset(L, 0, 0, f)` = authored place; never warns. The authored position is
  recorded (`k2d_rest_loc`) the first time `key_position` / `key_offset` touches the layer.
- `key_opacity(layer, value, frame, interpolation=None, curve=None)`.

## Output
- `render(scene, frames, out_dir, prefix='F')` -> list of `out_dir/F####.png` paths (bakes the `bake` effects for exactly these frames, then calls `finalize`; `frames` may be any iterable, a list with gaps or in any order works).
- `save(path)` - .blend with relative image and render paths (bakes the `bake` effects for the scene's whole frame range, then calls `finalize`; see `docs/reference/procedural/bake.md`).
- `finalize(scene)` - builds view layers and compositor from the layers; idempotent.
- `comp_tree(scene, tree=None)` - the scene's compositor node group (set it with `tree`). Use this instead of `scene.compositing_node_group`, which Blender 5.3 deprecates; it lives in `_compat.py`, the one file that holds version shims.
- `mae(png_a, png_b, rows=None)` - RGB mean absolute error in 0..255; `rows=(first, last)` inclusive, top origin.

## Example
```python
sc = core.new_scene('demo', 1, 3, letterbox=(132, 132))
core.gradient_layer('bg', (0, 132, 1920, 816), [(0, '#281642', 1), (1, '#1A1230', 1)], (0, 0, 1920, 816), z=1)
core.poly_layer('shard', [(120, 132), (640, 132), (380, 948)], '#A65CF5', z=2, opacity=.28)
logo = core.image_layer('logo', 'logo.png', (0, 132, 1920, 816), z=5)
core.visible(logo, 2, 3, sc)
core.key_opacity(logo, 0.0, 2); core.key_opacity(logo, 1.0, 3)
core.render(sc, [1, 2, 3], 'out'); core.save('demo.blend')
```

## Test
`python tools/run.py tests/core/run.py`: rebuilds three frames of a private production port and compares them to its reference frames
(rows 132-947; skipped when that data is missing), and checks the three non-normal blends against numpy.
`python tools/run.py tests/pixelate/run.py`: pixelate 1 / 4 / 7x3 / 3x7 / 16 / 5 / 37x23 on an image layer with alpha over a backdrop
(partial edge cells in both axes), the general network on square and exact-multiple cells, group pixelate (two members), blur + pixelate
order, pixelate + multiply, `set_pixelate` / clear, all layer kinds, all vs numpy (<= 1 code value).
`python tools/run.py tests/blend_modes/run.py`: all 16 modes (layer and group) vs a numpy W3C reference on 65536 backdrop x
source colour pairs incl. alpha 0.5 / 0.25 rows, the `soft_light` alias and old stored value, validation, save + reopen.
`python tools/run.py tests/platform/run.py`: core + blur + text in one 1920x1080 scene (per-layer blur sigma, text colours,
exact opacity cut, refresh keeping z/blend/blur/keys, missing-sharp error).

## Groups (precomps)
`group(name, layers, z=None, opacity=1, blend='normal', blur=None, soft=None, collection=None, pixelate=None, effects=None)` -> `Group` (`.obj`,
`.name`, `.members`). `layers` are Layers, text objects or other groups. The members are composited together first
(on a transparent backdrop, with their own z, blend, blur and so on), then the result is one layer:

- group `opacity` multiplies all four premultiplied channels of the combined result, so two overlapping members do not
  show through each other (tested: group 50% = numpy "composite, then 50%", per-layer 50% differs by 51 levels in the overlap);
- group `blend`, `blur`, `soft` act once on the combined result. Order: `effects` (fx stack, every effect in the compositor), blur, soft, pixelate, matte, opacity, blend;
- `z` orders the group among its siblings (default: lowest member z); members keep their own z inside it;
- the group is an empty (`k2d_kind='group'`) at the frame origin and the members are parented to it, so
  `key_position(group, x, y, frame)` (px offset) moves every member. A member that was rigged with `anim.rig` (or is rigged
  later) hangs as group empty -> pivot -> layer; the pivot (`<layer>.xform`, no `k2d_z`) is never a layer, and members /
  z / opacity / blend / blur / matte logic go by the `k2d_group` and `k2d_z` properties, not by the parent chain. A
  group can be rigged too (`anim.key_scale/key_rotation/key_position(group, ...)`, nested groups included), see
  `docs/reference/motion/anim.md`; `Group.members` is looked up live, so it survives a text engine switch; `key_opacity(group, v, frame)` keys the group
  opacity (custom property `k2d_opacity`, fed to the compositor by a driver); `visible(group, ...)` hides every member;
  `set_blur`, `layer_blur`, `key_blur`, `matte` accept a group;
- Pass a glyph group as `group('card', glyphs)` or alongside siblings as `group('card', [glyphs, border])`. Iterating `glyphs` gives its individual letters, which already belong to it.
- limits: `core.key_position` on a group translates only; rotate / scale a group (about an anchor) with `anim`;
  a non-normal member blends against the group's own content, not the scene below; opacity keys of
  members that were already keyed before grouping keep working because members are not otherwise touched.
  Text layers keep group membership, pivot and parent inverse across `text.refresh_*`, engine switch included.
- Non-uniform scale on a group whose members are themselves rotated shears them (Blender parent matrices); keep a
  group's scale uniform, or do not rotate its members.

## Track matte
`matte(target, source, mode='alpha', show_source=False)`, `clear_matte(target)`. Target and source are layers or groups.
`mode`: `alpha` (target x source alpha), `alpha_inverted` (x (1 - alpha)), `luma` / `luma_inverted` (Rec.709 luma
0.2126 R + 0.7152 G + 0.0722 B of the source's code values over black, i.e. of its premultiplied colour, so a half-transparent
orange counts darker). The source is used as it would look on its own (its blur, matte, opacity and group content, blend
mode ignored). The matte multiplies all four premultiplied channels of the target after the target's blur and before its
opacity/blend. The source is not drawn unless `show_source=True`; then it is drawn normally in its own z position.
One matte per target (calling again replaces it); matte loops raise `ValueError` at `finalize`. Source and target may live in
different groups. A layer that is a matte target or source gets its own view layer (like blurred layers).
Tested against numpy within 1 level for all four modes plus `show_source`.

## Animated blur
`key_blur(layer_or_group, sigma_px, frame, interpolation=None, curve=None)`, `clear_key_blur(target)`.
Keys are an fcurve on the object's custom property `k2d_blur_sigma` (editable in the Dope Sheet / Graph Editor; isotropic
sigma). `finalize` builds a Single Property driver (no Python script, so it runs headless without auto-exec) from that
property into a Math node in the compositor, and `blur.gaussian_calibrated` converts sigma to the Blur node size at every
frame with the same calibration table as static blur (see `docs/reference/effects_2d/blur.md`). Keyed values replace `blur` on that object; `soft`
still applies after. The default is a hard cut like every other `key_*`; pass `curve='linear'` / `'ease-in-out'` / ... (or `interpolation='LINEAR'`) for a ramp.
Measured: 4.78 -> 7.40 linear over frames 1-4 gives 4.777, 5.642, 6.503, 7.398 (targets 4.780, 5.653, 6.527, 7.400, errors
under 0.4%); a keyed frame is pixel-identical to the static blur of that sigma.
`finalize` clears the compositor's drivers and rebuilds them each time, so edit the object property, not the driver.

## Test
`python tools/run.py tests/interop/run.py`: groups x rigs x masks x text x sequence together (see `docs/reference/motion/anim.md`).
`python tools/run.py tests/groups/run.py`: group opacity (static and keyed), group blur sigma 3 (3.037 measured), group
multiply, keyed group move (pixel exact), the four mattes and `show_source`, animated blur on layer and group (linear and
constant), nesting.

## Strokes: rings and lines
`ring_layer(name, cx, cy, r, width, color, dash=None, z=1, opacity=1, blend='normal', effects=None, collection=None, blur=None, soft=None, bounds=None)`
and `line_layer(name, p1, p2, width, color, dash=None, cap='butt', ...same...)` return a normal `Layer`. The stroke is computed
per pixel in a node group (`blender2dkits.stroke_ring`, `blender2dkits.stroke_line`; inputs exposed and keyable), on a plane that is the whole
frame by default (`bounds=(x, y, w, h)` shrinks it; the stroke is clipped to it).

- Ring: stroke `width` px **centred on** radius `r` px around `(cx, cy)` in frame px (a pixel centre is at +0.5, like everywhere).
  `dash=dict(count=N, duty=0..1, phase=deg)`: N angular dashes, `duty` = lit fraction of each pitch, a dash is centred on
  `phase` degrees, angles run clockwise on screen from +x. No external arrays.
- Line: from `p1` to `p2`, butt caps (`cap='square'` extends each end by width / 2). `dash=dict(pitch=px, duty, phase=px)`: lit
  length `duty * pitch`, a dash centred `phase` px from `p1`, then every `pitch`; dashes are clipped to the line.
- Edges are **exact area coverage**: the pixel square inside the (locally straight) stroke, 1 px anti-aliased edges, sub-pixel
  radius / width / centre / endpoints, dash ends included. A 0.4 px wide stroke has 40 % coverage. (Corners of a line's end are
  the product of the across and along coverages.)
- Keys: `key_ring(layer, frame, cx=None, cy=None, r=None, width=None, opacity=None, dash_count=None, dash_duty=None, dash_phase=None, interpolation=None, curve=None)`,
  `key_line(layer, frame, p1=None, p2=None, width=None, opacity=None, dash_pitch=None, dash_duty=None, dash_phase=None, interpolation=None, curve=None)`; only the
  given values are keyed. Both call forms work: `key_ring(L, 10, cx=5, r=40)` (legacy) and `key_ring(L, cx=5, r=40, frame=10)` (convention). The group node is `layer.stroke` (its inputs `CX CY R Width 'Dash Count' 'Dash Duty' 'Dash Phase'`, or
  `X1 Y1 X2 Y2 Width Cap 'Dash Pitch' 'Dash Duty' 'Dash Phase'`), so `key_table` and `anim.ease` work on them too.
- The stroke is evaluated in the layer's rest frame (the plane centre), so `key_position`, groups, `anim` rigs and `mask.add_mask(follow=True)`
  carry it like any layer. Masks (`mask.add_mask`) and `blur` work on it.
- Measured (`tests/marks`): ring centre / radius / width fits within 0.02 px (centre) and 0.002 px (r, w) for w from 0.5 to 9 px; dashed ring
  count exact, duty within 0.001, dash centres within 0.03 deg; line endpoints within 0.03 px (horizontal and diagonal); dashed line within
  0.5 level of the analytic model.

## Anti-aliased plain layers (`aa=True`)
`color_layer`, `image_layer`, `poly_layer` take `aa=False`. Default: the plane is rasterised by Eevee, a pixel is in or out (edges
snap to pixel centres). `aa=True`:
- `color_layer` / `image_layer`: the plane is grown by 1 px and the alpha is multiplied by the exact box coverage of the rect (product of the two 1-D
  overlaps, `blender2dkits.aa_box`, object space), so a 0.4 px thin rect or a 0.6 px dot comes out at its true coverage and moves smoothly with
  `key_position`. Measured within 0.5 level of the analytic coverage. For `image_layer`, `extension='CLIP'` is sampled as `'EXTEND'`
  (the soft half-texel clip edge would multiply in); the image's own transparent pixels still work. Under a layer scale `s` the edge ramp is `s` px.
- `poly_layer`: the mesh becomes the bounding box + 3 px and a baked polygon mask (`mask.polygon`, margin 4, `follow=True`) provides the
  1 px anti-aliased edge: exact on axis-aligned edges (0.5 level), up to ~30 levels off true area on diagonals and 50 levels at sharp corners
  (the mask's signed-distance rule). Use a ring / line layer or `aa` rects when exactness matters.

## Animation additions
- `key_table(target, prop_or_socket, {frame: value}, interpolation=None, curve=None)`: one call per property (`curve` applies to every segment). `prop_or_socket` is a node socket (its
  `default_value`), `'opacity'`, `'blur'`, `'position'` (values `(x, y)`), a mask handle's group input name (`'Win X0'`), a ring / line
  input name or lower-case alias (`'r'`, `'width'`, `'cx'`, `'x1'`, `'dash_count'`), or an RNA property name (`'location'`, vectors as tuples).
  Frames may be in any order.
- `show(target, frames, scene=None)`: **the recommended visibility API.** `frames` = an int, a list / set / `range`, or a list that mixes ints and
  inclusive `(first, last)` ranges: `show(L, [(3, 5), 9, 12])` shows frames 3, 4, 5, 9, 12 and hides every other frame (before and after too).
  A bare top-level tuple `(3, 5)` means the two frames 3 and 5, not a range. It replaces earlier `show` / `visible` keys on the object, hard cuts,
  and on an ordinary group it replaces those keys on every drawable descendant. The default group mode warns when a
  descendant has visibility keys and their last recorded writer was another group, the child itself, or is unknown.
  Use `show(group, frames, children='intersect')` or `visible(group, first, last, children='intersect')` to keep only
  frames allowed by both schedules. Render and viewport visibility are evaluated independently. For example, a child
  shown on 5836 and 5837 stays visible only on 5837 after intersecting with 5837..5840. Key group opacity for a fade.
  On an adjustment, `show` and `visible` switch its effects
  on and off while preserving the children's keys and the adjustment's keyed opacity.
- **`visible` / `show` vs opacity.** `show` / `visible` key the object's render toggle (`hide_render`, `hide_viewport`): a hidden layer is not
  drawn at all and costs no render time. Opacity (`key_opacity`: the material's `Opacity` node; for a group the `k2d_opacity` property) only
  multiplies the alpha of a layer that is drawn. They are independent and multiply: a layer is seen on frame f if it is shown on f AND its
  opacity is above 0. Use `show` for appear / disappear, `key_opacity` for flashes, fades and dimming (opacity 0 still renders the layer).

## Collections
`collection=` (every layer function, `group`, `register_layer`) accepts a bpy collection **or a name**. A name that does not exist is
created and linked under the scene's master collection (`core.resolve_collection(x)` does the lookup). `finalize` still moves layers into its own
`k2d_pass_*` collections; the named collection is the one they are created in (and it is empty and excluded after `finalize`, as before).
`text_layer` and `sequence` layers hand their `collection` to `register_layer`, so they accept names too.

## Background after `finalize`
There is no implicit background layer: the scene renders with a transparent film (`film_transparent`) and the compositor never adds one. The PNG
is written as RGB, so every pixel that no layer covers comes out **black (0, 0, 0)**, and a partly transparent layer over nothing comes out as
its premultiplied colour, i.e. blended over black (tested: empty canvas = (0, 0, 0), white at 20 % opacity = 51). Only the letterbox bars (if
asked for) are drawn as black layers on top. Add a full-frame `color_layer` at the lowest z when you want any other backdrop; for an opaque
backdrop under multiply / screen / soft-light layers one is needed anyway (those blends assume an opaque backdrop).

## Test
`python tools/run.py tests/marks/run.py`: ring / line fits, dashes, points / bars vs numpy, keyed sweep, `aa=True`, `key_table`, `show`,
collections, mask key defaults (see `docs/reference/composition/mask.md`).


## Custom shader layer
`shader_layer(name, rect, build, z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None, pixelate=None, kind=None, source=None)` -> `Layer`

A plane `rect=(x, y, w, h)` px whose picture your own node graph computes per pixel. `build(g, px)` is called once with `g`, a
`Graph` on the layer's material (`g.op`, `g.vec`, `g.mix`, `g.tex`, `g.texel`, `g.ramp`, `g.uv()`, `g.split_color`, `g.join_color`, `g.node(...)`,
`g.tree` for raw nodes) and `px = (x, y)`, float sockets holding the pixel position in frame px (y down, pixel centres, see
`pixel_xy`). It returns `(colour, alpha)`: `colour` a colour socket or an `(r, g, b)` tuple of CSS sRGB code values, `alpha` a float
socket or number, **straight** (not premultiplied). Anything else raises `ValueError`.

It is a peer of `color_layer`: `z`, keyable `opacity`, `blend` (16 modes), `effects` (shader effects sit in this material between
your output and the `Opacity` node, exactly as for the other sources; comp effects in the compositor), `blur` / `soft` / `pixelate`,
masks (`mask.add_mask` inserts before `Opacity`, after the fx segment), groups, mattes, `key_position`, `anim` rigs, `show`, and save +
reopen (the graph lives in the material; the Python `build` is not needed again). `readback.describe` reports `kind='shader'` and
`source = {'builder': build.__name__}`, or your `kind` and `source` (a JSON-serialisable dict; a builder module that wraps
`shader_layer` passes its own kind and its call parameters). `readback` recognises a custom kind only when `k2d_source` is present, so
`shader_layer` always writes it.

```python
def ring(g, px):                                   # a 17 px wide ring of radius 35 around (100, 80), 1 px soft edge
    x, y = px
    d = g.op('SQRT', g.op('ADD', g.sqr(g.op('SUBTRACT', x, 100)), g.sqr(g.op('SUBTRACT', y, 80))))
    a = g.clamp01(g.op('SUBTRACT', 8.5, g.op('ABSOLUTE', g.op('SUBTRACT', d, 35))))
    return (1.0, 0.5, 0.0), a
L = core.shader_layer('ring', (0, 0, 200, 160), ring, z=2, effects=[fx.blur(2)])
```

## Pixel helpers
- `pixel_xy(g, where)` -> `(x, y)` float sockets, frame px, origin top left, y down, **pixel centres** (the first pixel reads
  (0.5, 0.5)). `where` is a rect `(x, y, w, h)` or a Layer / object (its position when called is the rest pose, like
  `mask.add_mask(follow=True)`). It is `_local_px` with the plane centre filled in (`_local_px` still works). The value is evaluated
  in the layer's own space and expressed in rest-frame px, so `key_position`, groups and scale carry whatever you draw with it
  (the ring layers work the same way). Measured (`tests/platform_api`): `floor(x)`, `floor(y)` equal the pixel index at every pixel of
  a 150 x 120 layer at rest and after a keyed move; the pixel-centre residual is below 0.0004 px (1 code of a x10 probe); under a
  uniform object scale 2 the value is the rest px of the shaded point (error 0.25 code of a gradient). Moves and uniform scale are
  tested; rotation follows from the same mapping but is not tested.
- `pixels(png, alpha=False)` -> float64 array (H, W, 3), or (H, W, 4) with `alpha=True`, 8-bit code values 0..255, top row first, raw
  (no colour management), alpha straight (the colour under alpha 0 is kept; tested). `core._pixels` is the same function.

## Data images
`data_image(name, array, packed=True)` -> bpy Image: float32, Non-Color (`colorspace_settings.is_data`), alpha mode CHANNEL_PACKED, from a
numpy `(H, W)` or `(H, W, C)` (C = 1..4) array, **row 0 at the top** (like `pixels`). 2-D / C = 1: R = G = B = value, A = 1; C = 2 or 3 fill the
first channels, the rest 0, A = 1; C = 4 as given. Negative values, values above 1 and large values are kept (no clamping, no colour
conversion); NaN / inf raise `ValueError`. `packed=True` packs it into the .blend and sets a fake user (an image with no user is not
saved). `packed=False` leaves a generated image that is blank after reopening. Calling again with the same name and size refills the
image in place (users keep it), another size replaces it. `data_array(img_or_name)` reads it back as float32 `(H, W, 4)`, row 0 at the top.

Measured (`tests/platform_api`): Blender packs a float image as 32-bit OpenEXR; values including `-7.77`, `5000.123`, `65504` and
`1 + 2^-12` are **bit-identical** after save + reopen (also (H, W, 2) and (H, W, 4)).

Reading it in a material:
- `texel_uv(g, img_or_(w, h), i, j)` -> UV socket of the centre of texel (i, j), i = column from the left, j = row from the top
  (numbers or float sockets); `Graph.texel(img, i, j, extend='EXTEND')` -> `(colour, alpha)` does that plus a `Closest` lookup.
  Measured: the texel read back at its centre equals the array value (within the 8-bit rounding of the test output).
- In the compositor: `ctx.image(name)` inside a comp-stage effect, see `docs/reference/effects_2d/fx.md`.

**Precision of the two paths (measured, 1 + k*2^-12 for k = 0..255, shown as code k):** the compositor path (`ctx.image`) returns all 256
exactly (float32). The material path (Eevee GPU texture) returns only 65 of 256 exactly and the rest within 2 code: Eevee uploads a float
image as **half float** (11-bit mantissa; relative step 2^-11, so `5000.123` reads as 5000 and integers above 2048 are coarse). The cause is inferred from the
error pattern (multiples of 4 in k), not read from Blender's source. Keep data that must be exact small in magnitude, store large values as differences, or read the table in the compositor.

## Exact bilinear lookup
`Graph.tex(img, uv, extend='EXTEND', interp='Exact')`: four `Closest` fetches at the neighbouring texel centres and a lerp (Mix nodes on colour,
Math on alpha): true bilinear, texel centres at `(i + 0.5) / size`, and **no mip level selection**. `extend` 'EXTEND' (clamp), 'REPEAT' or 'CLIP'
(outside texels read transparent black, so edge texels blend towards 0); 'MIRROR' raises. Cost: 4 image nodes + about 30 Math nodes per lookup.

Why: with `interp='Linear'` the GPU chooses the mip level from the UV derivatives of the 2 x 2 pixel quad. A UV that jumps from cell to
cell (halftone, mosaic, any "sample once per cell" effect) has a huge derivative in the quads that straddle a cell border, so those
pixels read a coarse mip level. Measured on a 192 x 144 noise texture sampled at a fixed fractional UV per cell, cell size in px:

| cell | lookup | max error (code) | mean error | pixels of border quads off by > 1 code |
|---|---|---|---|---|
| 7 (borders inside 2 x 2 quads) | Linear | 116.0 | 8.05 | 1827 of 1872 |
| 7 | Exact | 1.0 | 0.042 | 0 |
| 8 (borders between quads) | Linear | 1.0 | 0.278 | none exist |
| 8 | Exact | 1.0 | 0.042 | none exist |

So the artefact only shows where a quad contains a jump, and only when the texture is much larger than the jump per pixel (in an earlier run with a
16 x 12 texture, where the jump is under 1.5 texels per pixel, nothing was visible). Linear's 0.278 mean error where there is no jump is attributed to the
GPU's 8-bit bilinear weights (not isolated). Exact matches numpy bilinear within 1 code (8-bit rounding), including REPEAT and CLIP with a UV outside 0..1.
`halftone.halftone(..., filter='exact')` uses it (`docs/reference/effects_2d/halftone.md`).

## Test
`python tools/run.py tests/platform_api/run.py`: shader layer (ring + gradient formula, effects, mask, group, blend modes, keyed opacity,
save + reopen identical, readback), `pixel_xy` on moved / scaled layers, `pixels`, `data_image`, `ctx.image`, Exact vs Linear lookup, halftone filter.

`python tools/run.py tests/core_helpers/run.py`: `write_png` round trip (independent PNG decoder + Blender), `image_layer(array=)`, the CSS colour table in `rgba`, and `fit` / `position` against a numpy reference.

## Two-point coordinates

`gradient_layer(..., endpoints=((0, 0), (80, 20)))` measures from the layer rectangle's top-left corner.
`line_layer("rule", ((20, 30), (100, 50)), width=2, color="white")` measures from the frame's top-left corner.
Both also accept a flat `(x1, y1, x2, y2)`. Lines still accept separate `p1, p2` arguments.
`key_line(layer, endpoints=(20, 30, 100, 50), frame=8)` keys both frame-pixel points together.

## Working with native Blender data

`core.as_object(target)` returns the Blender object for a kit Layer or Group and passes a raw object through.
For a shader socket, obtain its F-curve in the node tree's active action slot with
`fc = core.ensure_fcurve(socket.id_data, socket.path_from_id("default_value"), index=0)`.
This also works before the first key. Insert a point with `fc.keyframe_points.insert(frame, value)`.

In an existing compositor tree, build and connect Glare using the Blender 5.3 socket names.
The returned node exposes both the combined image and the glare-only output.

```python
glare = core.Graph(tree).glare(source.outputs["Image"], "Fog Glow", Quality="High",
                              Threshold=1.05, Strength=0.35, Size=0.5)
tree.links.new(glare.outputs["Image"], output.inputs["Image"])
```

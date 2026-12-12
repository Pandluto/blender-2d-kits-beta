> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.fx

The per-layer **effect stack** and the CSS colour filters. A stack is an ordered list of effects hung on a layer or a group;
the order is the execution order, like CSS `filter: a() b() c()`.

```python
from blender2dkits import core, fx
L = core.image_layer("hero", path, rect, z=2, effects=[fx.saturate(1.2), fx.hue_rotate(20), fx.blur(6)])
g = core.group("g", [a, b], effects=[fx.grayscale(1.0)])
fx.add(L, fx.contrast(1.3))            # append to an existing stack
fx.set(L, [fx.sepia(0.5)])             # replace the whole stack ([] clears it)
hs = fx.of(L)                          # handles in order: hs[0].id, hs[0].stage, hs[0].params
hs[0].key("amount", 0.0, 1, curve="ease-out")   # keys: hard cut by default; curve = easing of the segment starting here
hs[0].key("amount", 1.0, 20)
fx.catalog()                           # registry rows: id, stage, params (name, default, unit, range, doc), doc
```

**Read this before putting an effect on a picture.** Every effect here is a building block you can hang on ANY layer or group (a headline, a card,
a photo, a whole scene group), not only on the full frame. The colour filters change every pixel of the layer; `glow` / `drop_shadow` default to
a BLACK halo UNDER the layer (see below); `chromatic_aberration` fringes red / blue. Before adding one, say what it changes and choose its colours
from the picture's palette (the dominant / accent colours), the blend and the scope (which layer or group) on purpose.

`fx.<name>(...)` returns plain data, `fx.Effect(id, params)` (all parameters, defaults filled in, validated: a wrong name, a
non-number or an out-of-range value raises `ValueError` when the effect is built). Units are CSS: amounts are numbers
(1 = 100 %), hue in degrees, blur / pixelate in output px. `fx.add` also takes a list. `fx.set` / `fx.add` / `fx.of` accept a
Layer, a Group or an object.

## Stages and the placement rule

| stage | what it may do | where it runs |
|---|---|---|
| `shader` | per pixel, no neighbours | the leading run of a layer's shader effects is built **in the layer's material**, between the source and the `Opacity` node. From the first `comp` effect on, shader effects run in the compositor too (below) |
| `comp` | needs neighbouring pixels | the layer's own compositor pass (premultiplied RGBA); the layer gets its own view layer, like a blurred layer |
| `bake` | algorithms nodes cannot do: a numpy function of the layer's picture | the port interface, `docs/reference/procedural/bake.md`: per frame in Python on the picture the layer has at that point of its stack, cached on disk, shown in place of the layer's pass; the effects after it go on from there. The layer (or group) gets its own view layer like a `comp` layer |

Rules:

- List order = execution order. `[fx.saturate(1.2), fx.blur(6), fx.contrast(1.3)]`: saturate in the material, blur and then
  contrast in the compositor. A run of shader effects in the compositor is wrapped in *un-premultiply ... premultiply*, so it works
  on the straight colour and the alpha, exactly like in the material.
- On a **group** every effect runs in the compositor, on the composite of the members.
- After the stack come the legacy shorthands `blur=`, `soft=`, `pixelate=` (in that order; `set_blur`, `key_blur`, `set_pixelate`
  work as before), then matte, opacity and blend. So `effects=[X], blur=3` equals `effects=[X, fx.blur(3)]`
  (pixel-identical, tested), and `fx.blur(6)` equals `blur=6`.
- Legacy `effects=[(fn, params)]` tuples still work as the first, shader-stage effects. They must come before every `fx.Effect`
  of the same list (`ValueError` otherwise: a tuple cannot be stored on the object, so it cannot be ordered after one).
- Shader builders work in both a material tree and the compositor tree (only Math-style nodes; `Graph.split_color` /
  `join_color` pick the Shader or Compositor node by tree type). Each effect clamps its result to 0..1 before the next one
  (CSS clamps after every filter function).

`effects=` is also accepted by `text.text_layer`, `sequence.sequence_layer` / `sequence_alpha_layer` (these still accept legacy tuples too,
under the same "tuples first" rule) and `mask.points_layer` / `bars_layer`. Everywhere else, `fx.add(layer, ...)` does the same.

## The effects

All formulas are the W3C Filter Effects Module Level 1 ones, on **sRGB code values** (0..1) of the straight (non-premultiplied)
colour; each result is clamped to 0..1.

| id | parameters | formula |
|---|---|---|
| `brightness(amount=1)` | amount >= 0 | `c * amount` |
| `contrast(amount=1)` | amount >= 0 | `(c - 0.5) * amount + 0.5` |
| `saturate(amount=1)` | amount >= 0 | matrix rows `[.213+.787s, .715-.715s, .072-.072s]`, `[.213-.213s, .715+.285s, .072-.072s]`, `[.213-.213s, .715-.715s, .072+.928s]` (built as `lum + s (c - lum)`, `lum = .213 R + .715 G + .072 B`, the same numbers) |
| `hue_rotate(angle=0)` | degrees, any | matrix with `c = cos`, `s = sin`: `[.213+.787c-.213s, .715-.715c-.715s, .072-.072c+.928s]`, `[.213-.213c+.143s, .715+.285c+.140s, .072-.072c-.283s]`, `[.213-.213c-.787s, .715-.715c+.715s, .072+.928c+.072s]` |
| `grayscale(amount=1)` | amount >= 0, clamped to 1 | `[.2126+.7874k, .7152-.7152k, .0722-.0722k]`, `[.2126-.2126k, .7152+.2848k, .0722-.0722k]`, `[.2126-.2126k, .7152-.7152k, .0722+.9278k]` with `k = 1 - amount` |
| `sepia(amount=1)` | amount >= 0, clamped to 1 | `[.393+.607k, .769-.769k, .189-.189k]`, `[.349-.349k, .686+.314k, .168-.168k]`, `[.272-.272k, .534-.534k, .131+.869k]` (full sepia matrix interpolated with the identity by `k = 1 - amount`) |
| `invert(amount=1)` | amount >= 0, clamped to 1 | `c * (1 - amount) + (1 - c) * amount` |
| `opacity(amount=1)` | amount >= 0, clamped to 1 | `alpha * amount` (colour unchanged) |
| `blur(sigma)` | `sigma_x`, `sigma_y` px; `fx.blur(6)`, `fx.blur((6, 2))`, `fx.blur(6, 2)` | the calibrated Gaussian of `blender2dkits.blur` on the premultiplied pass (the same call as `blur=`); keyed values use the calibration table at every frame |
| `soft(sigma, mix)` | `sigma` px (static), `mix` 0..1 (keyable) | `mix(source, gaussian(source, sigma), mix)`, a sharp/blurred mix (measured on a production shot) |
| `drop_shadow(dx, dy, blur, color, only)` | see below | CSS `drop-shadow()`: a BLACK (default), blurred (sigma = blur), offset copy of the alpha UNDER the layer; `only=1` returns just the shadow |
| `glow(blur, color, strength, threshold, knee, mode, only)` | see below | DEFAULT = BLACK halo UNDER the layer: `min(1, strength * color.a * G(alpha * s))`; `mode='add'` / `'screen'` / `'over'` and `only=True` change how it meets the layer; strength 1 and threshold 0 = `drop_shadow(0, 0, blur, color)`; `s` = the luma threshold, below |
| `chromatic_aberration(amount, angle, channels)` | see below | red -amount, blue +amount along the angle, green fixed (`channels='rb'`; other pairs `'br' 'rg' 'gr' 'gb' 'bg'`); alpha = max |
| `levels(in_black, in_white, gamma, out_black, out_white, r, g, b)` | see "More effects" | Photoshop / AE Levels |
| `gradient_map(stops)`, `duotone(dark, light)` | | luma -> colour ramp |
| `threshold(level, softness)`, `posterize(levels)` | | black / white; N levels |
| `color_matrix(matrix)`, `component_transfer(r, g, b, a)` | | SVG `feColorMatrix`, `feComponentTransfer` |
| `vignette(amount, radius, softness, color, center)`, `displace(map, scale_x, scale_y, channel_x, channel_y, edge)` | | comp stage |
| `morphology(radius, operator='erode')` | `radius_x`, `radius_y` px (keyable), `operator` `'erode'` / `'dilate'` (static) | SVG `feMorphology`: per-channel min / max of the premultiplied RGBA over a (2 rx + 1) x (2 ry + 1) rectangle; see "morphology" below |
| `pixelate(cell)` | `cx`, `cy` whole px >= 1 (static); `fx.pixelate(4)`, `fx.pixelate((7, 3))` | cell means of the premultiplied RGBA, grid from the frame top-left (see `docs/reference/composition/core.md`) |

Precision: Eevee's pass is half-float, so measured against a numpy reference on a 65536-pixel colour sweep with alpha 1 / 0.5 /
0.25 / 0, the largest error is 0.62 code values in the material and 0.74 in the compositor (`tests/fx`; the floor is the 0.5 of 8-bit
rounding).

**Assumption, not verified against a browser:** computing the colour filters on sRGB code values (no linear-light conversion) is what
the Filter Effects spec says for the filter *functions* and what Chromium (Remotion's renderer) does in practice, as far as I know;
I could not confirm it from a local source (`docs/reference/authoring/remotion.md` assumes the same). The SVG `url(#filter)` primitives
(`feColorMatrix` ...) default to `color-interpolation-filters: linearRGB` and would differ; use this module for the `filter:` functions only.

## Shadow, glow, chromatic aberration (comp stage)

All three run in the layer's compositor pass on the premultiplied RGBA, work on layers and groups, are stored and reported like
the others, and survive save + reopen (`tests/fx_light`). Colour parameters (`color`) are a new parameter type, below.

### `drop_shadow(dx=0, dy=0, blur=0, color='#000000', only=False)`

**Default is a BLACK shadow UNDER the layer.** It darkens whatever lies below the layer, and shows only where the layer is not opaque. Pass `color`
(any palette colour, alpha = shadow strength) for another tint; `only=True` returns the shadow alone, a transparent layer with no source on top,
to be composited by hand. It changes the picture by adding pixels around the layer; it goes on any layer or group.

CSS `filter: drop-shadow(dx dy blur color)`. `dx`, `dy` px (CSS: +y is down; keyable, any real value), `blur` px >= 0 (keyable),
`color` static. The layer's alpha `A` is shifted by `(dx, dy)`, blurred with `sigma = blur * DROP_SHADOW_SIGMA_PER_BLUR` (= 1.0),
then `shadow_alpha = min(1, blurred * color.a)`, shadow colour = `color.rgb` (straight sRGB code values); the result is
`layer OVER shadow` (premultiplied: `P + (1 - A) * shadow`). A colour alpha is the shadow opacity (`#rrggbbaa`, `rgba(r, g, b, a)`,
tuple `(r, g, b, a)`). The shadow is not clipped to the layer box, but content shifted or blurred outside the frame is lost.
Where the layer is semi-transparent the shadow shows through it (it sits under the layer, as in the browser).

**The blur length -> sigma (researched 2026-12-03 from Chromium `main`, read via chromium.googlesource.com):**
`drop-shadow()` uses the length as the Gaussian standard deviation, no halving (`box-shadow` / `text-shadow` halve it).

- `third_party/blink/renderer/core/css/resolver/filter_operation_resolver.cc`, `case CSSValueID::kDropShadow` (~l.260):
  `StyleBuilderConverter::ConvertShadow(...)` -> `DropShadowFilterOperation(shadow)`. `ConvertShadow` (`style_builder_converter.cc`
  ~l.2736) stores the raw computed length, `float blur = shadow.blur ? shadow.blur->ComputeLength<float>(...) : 0`, in `ShadowData`.
- `third_party/blink/renderer/core/paint/filter_effect_builder.cc`, `BuildFilterEffect`, `case kDropShadow` (~l.295-311):
  `// The blur values are stored in sigma form.` then `FEDropShadow(parent_filter, blur.width(), blur.height(), offset.x(), ...)`
  with `blur = shadow.BlurValueXY() * shorthand_scale_` (scale 1); the same file's `BuildFilterOperations` (~l.482-495) passes
  `shadow.BlurValue() * shorthand_scale_` as `radius` to `AppendDropShadowFilter`. No `/ 2` anywhere on this path.
- `blink/renderer/platform/graphics/filters/fe_drop_shadow.cc`, `CreateImageFilter` (l.66-83): `DropShadowPaintFilter(dx, dy, std_x, std_y, ...)`;
  `cc/paint/render_surface_filters.cc` (~l.216-223): `DropShadowPaintFilter(offset.x, offset.y, op.amount(), op.amount(), ...)`.
  Contrast `ShadowData::BlurRadiusToStdDev(radius) = radius * 0.5f` (`core/style/shadow_data.h` ~l.76), used for box-shadow, not here.

So `drop-shadow(0 0 6px)` = Gaussian sigma 6, matching the W3C Filter Effects wording (equivalent `feGaussianBlur stdDeviation`).
Measured: this is the source code only. I did not render a browser screenshot, and Skia's own sigma convention (that a
`SkDropShadowImageFilter` sigma is a true Gaussian sigma) is assumed from Skia's API, not checked. One more difference I could not
settle: the compositor path (`BuildFilterOperations`) floors the offset to whole px (`ToFlooredVector2d`, ~l.484), the paint path does not;
which one Remotion's screenshot uses depends on whether the element is composited. This module does not floor (fractional offsets are bilinear).
To change the convention set `fx.DROP_SHADOW_SIGMA_PER_BLUR` (0.5 gives box-shadow).

Blurring uses `blur.gaussian` / `gaussian_calibrated` (keyed blur), so it is the calibrated Gaussian of `docs/reference/effects_2d/blur.md`.
Fractional offsets use the Translate node with bilinear interpolation; the translated mask is then resampled onto the frame grid
(measured: without that step, a fractional offset also smeared the layer itself, 8 / 24 / 106 / 209 values on its edge; the Translate node moves the image's domain, and the next node combining it with another image resamples the other image. `fx._realize` adds the channel to `0 * alpha`, so only the mask is interpolated; edge values are now 255 / 128 exactly).

### `glow(blur=0, color='#000000', strength=1, threshold=0, knee=0, mode='under', only=False)`

**The default is a BLACK glow UNDER the layer: `fx.glow(blur=12)` draws a dark halo, not a light one.** For a light glow pass a bright colour and
`mode='add'` (the glow's light is added to the layer's own premultiplied colour, so the halo also brightens the layer where they overlap) or
`mode='screen'`; or use `lookfx.ae_glow`. Choose the colour from the picture's palette (its highlight or accent), not white by habit.

| `mode` | what happens |
|---|---|
| `'under'` (default) | glow composited BEHIND the layer (above) |
| `'over'` | glow composited IN FRONT of the layer |
| `'add'` | glow colour added to the layer colour (premultiplied, clamped to the alpha); alpha = union of layer and glow |
| `'screen'` | the same with screen: `a + b - a b` |

`only=True` outputs only the glow (no layer): a glow-only transparent layer for you to place and blend yourself. The glow goes on any layer or group.

Outer glow: `glow_alpha = min(1, strength * color.a * G(A))`, `G` = the same blurred, unshifted alpha as in `drop_shadow`
(`sigma = blur * 1.0`), colour `color.rgb`, composited under the layer. With `strength = 1` it is **pixel-identical** to
`drop_shadow(0, 0, blur, color)` (tested, max diff 0). `strength` is keyable (0 = off, above 1 saturates the halo, clipped at alpha 1).

**`threshold` and `knee`** (so that only the bright parts glow, like After Effects' Glow Threshold). `threshold` 0..1 and `knee` >= 0, both keyable.
The blurred mask becomes `G(A * s)` with `s = clamp(1 + (L - threshold) / max(knee, 1e-6), 0, 1)` and
`L = .2126 R + .7152 G + .0722 B` the **luma of the straight sRGB colour** (the premultiplied pass divided by alpha). `knee` is the width of the soft
edge *below* the threshold: `s = 1` where `L >= threshold`, falling linearly to 0 at `L = threshold - knee`; `knee = 0` is a hard cut
(`L >= threshold` glows). `threshold = 0` (the default, also `threshold=None`) is exactly the old glow: `s = 1` everywhere, and the node network is not even
built, so the output is **pixel-identical** to the render made before this parameter existed (`tests/fx_more` compares against stored renders). Only the glow's source is thresholded;
the layer itself is drawn whole on top. Pixels with `L` within half-float noise of `threshold` (hard cut) may fall either way.

### `chromatic_aberration(amount=0, angle=0, channels='rb')`

`channels` picks the pair of channels that move: `'rb'` (default: red -amount, blue +amount, green stays), `'br'`, `'rg'`, `'gr'`, `'gb'`, `'bg'` (the first
letter's channel moves by `-amount * d`, the second by `+amount * d`, the third stays). A red / blue split is the stock look; on a warm or
cool palette pick the pair whose fringe colours belong to it. It colours edges only; `amount` 0 (default) is off.

`amount` px (keyable, may be negative), `angle` degrees clockwise from +x (keyable; CSS y-down; 0 = horizontal). With
`d = (cos angle, sin angle)` in CSS coordinates: the red channel's content moves by `-amount * d`, green stays, blue moves by
`+amount * d` (angle 0: red left, blue right). Built as Translate of the premultiplied pass, one copy per colour channel, taking R from the red copy, G from
the original, B from the blue copy. **Alpha = max of the three shifted alphas** (the union of the three silhouettes), so every
premultiplied channel stays <= alpha (valid premultiplied data); an edge pixel reached by only one channel shows that channel's colour at full alpha.
Integer shifts are exact; fractional shifts are bilinear (linear mix of the two neighbouring pixels of the premultiplied channel,
so a hard edge becomes a ramp). Tested against a numpy bilinear shift: <= 0.5 code value for integer, half-pixel and oblique shifts.

### Colour parameters

`Param(..., type='color', keyable=False)`: a straight sRGB RGBA, stored on the object as a 4-float custom property `k2d_fx_<i>_<param>`
and as a list in `k2d_fx`; `stack()` / `Handle.params` return a tuple. Accepted: everything `core.rgba` takes (CSS names, `#rgb[a]`, `#rrggbb[aa]`,
`rgb()` / `rgba()` with numbers or percentages, `hsl()` / `hsla()`, `transparent`, ...; out-of-range CSS channels clamp) and an `(r, g, b[, a])` tuple of 0..1 (outside 0..1 raises). Colours are **static** (keying one raises `ValueError`;
change with `fx.set`). `readback.describe` reports it as `[r, g, b, a]` rounded to 4 decimals.

### Measured (tests/fx_light, 200 x 160 synthetic layers)

Integer and half-pixel shifts and interiors: <= 0.5 code value vs numpy. Gaussian parts (calibrated Blur node vs a true Gaussian): worst
1.64 code values (glow strength 2.5), tolerance set to 3. Keyed values equal the static render at the same value (keyed glow blur: max diff 0).

## More effects (levels, maps, matrices, vignette, displace)

Shader-stage ones (everything except `vignette` and `displace`) work on the **straight sRGB code values** like the CSS filters, clamp each channel they
change, run in the material or in the compositor, and on groups. Colours are anything `core.rgba` takes. In the compositor the pass is
premultiplied, so the colour under alpha 0 is gone (0): an effect that *raises* alpha from 0 (an alpha offset in `color_matrix`, an `a` function with an intercept,
a stop alpha) gives black there in the compositor but keeps the PNG's colour in the material. Where alpha > 0 the two agree.

| id | formula (`c` = straight channel 0..1, `L = .2126 R + .7152 G + .0722 B`) |
|---|---|
| `levels(in_black=0, in_white=1, gamma=1, out_black=0, out_white=1, r=1, g=1, b=1)` | `x = clamp((c - in_black) / max(in_white - in_black, 1e-6))`, `y = x ^ (1 / gamma)`, `lv = clamp(out_black + y * (out_white - out_black))`, `c' = clamp(c + w * (lv - c))` with `w` = `r` / `g` / `b` (0..1, default 1). gamma > 1 brightens (Photoshop / AE). `r=1, g=0, b=0` acts on red only; stack three `levels` for different values per channel. All keyable. `in_white <= in_black` is a hard step at `in_black`. |
| `gradient_map(stops)` | `t = L`; stops `[(position, colour[, alpha]), ...]` as in `core.gradient_layer` (sorted, positions may repeat); colour = piecewise linear interpolation of sRGB code values, held beyond the first / last stop; two stops at the same position make a hard step (`t >` position takes the later one). The interpolated stop alpha multiplies the layer alpha. Static (not keyable). Built as `c0 + sum(clamp((t - p_i) / (p_(i+1) - p_i)) * (c_(i+1) - c_i))`. |
| `duotone(dark, light)` | `gradient_map([(0, dark), (1, light)])`: `c' = dark + L * (light - dark)` (colour alphas multiply the layer alpha). Static colours. |
| `threshold(level=0.5, softness=0)` | `v = clamp((L - level) / max(softness, 1e-6) + 0.5)`, colour `(v, v, v)`, alpha unchanged. `softness` is the full width of the transition centred on `level`; 0 = hard (1 above, 0 below, 0.5 exactly at it). Both keyable. |
| `posterize(levels=4)` | `c' = clamp(floor(c * N) / (N - 1))` per colour channel, `N` = levels (int 2..256, static): N evenly spaced output levels, bins of equal width (`N = 2`: c < 0.5 -> 0, else 1). Values within half-float noise of a bin edge (`c * N` whole) may land in either bin. |
| `color_matrix(matrix)` | SVG `feColorMatrix type="matrix"`: `[R' G' B' A']^T = M [R G B A 1]^T` on the straight colour and alpha, `M` 4 x 5 row-major (20 numbers or 4 rows of 5; parameters `m00 .. m34` = row, column, identity by default, all keyable), each result clamped. `fx.color_matrix(m00=0.5)` changes single entries. |
| `component_transfer(r, g, b, a)` | SVG `feComponentTransfer`, one function per channel on the straight values (`None` = identity), clamped: `('linear', slope, intercept=0)`: `slope * C + intercept`; `('gamma', amplitude=1, exponent=1, offset=0)`: `amplitude * C ^ exponent + offset`; `('table', [v0 .. vn])`: with `k = floor(C n)`, `v_k + (C - k / n) * n * (v_(k+1) - v_k)` (`C = 1` gives `v_n`; one value = a constant); `('discrete', [v0 .. v(n-1)])`: `v[min(floor(C n), n - 1)]`. SVG-style dicts work too (`{'type': 'linear', 'slope': .5}`, `tableValues`). Static; for a keyed linear function use `color_matrix` (the diagonal and the last column). A paper-grain filter's `feFuncA slope` is `a=('linear', slope)`. |

**linearRGB, not verified in a browser.** `color_matrix` and `component_transfer` use the sRGB code values as they are, which is how the CSS `filter:` functions work and what an SVG filter
primitive does with `color-interpolation-filters="sRGB"`. A bare SVG `<filter>` defaults to `linearRGB`: the browser then converts sRGB -> linear light, applies the matrix, and converts back, which gives
different numbers for the same matrix (the same only for the alpha row and for a matrix that is the identity on colour). To reproduce a default SVG filter either set `color-interpolation-filters="sRGB"`
in the source, or convert the matrix by hand; this module has no linear option. (From my memory of the Filter Effects spec, not re-read online here.)

### `vignette(amount=0, radius=0.5, softness=0.5, color='#000000', center=(0.5, 0.5))`

Comp stage, **in frame coordinates** (so it is the same on a layer and on a group, wherever the layer sits; to centre it on a smaller layer pass `center=(cx / W, cy / H)` of the layer's middle).
At pixel centre `(x, y)` (px, y down from the top): `u = (x - cx W) / (W / 2)`, `v = (y - cy H) / (H / 2)`, `d = sqrt(u^2 + v^2)`: an **ellipse by the frame's aspect** (`d = 1` at the middles of the frame edges,
`sqrt(2)` in the corners; on 16:9 the vignette is wider than tall). `t = clamp((d - radius) / max(softness, 1e-6))`, `w = clamp(amount * color.a * t^2 (3 - 2t))` (smoothstep), and
the premultiplied pass goes to `P + w * (alpha * color.rgb - P)` (= the straight colour `lerp(c, color.rgb, w)`, alpha unchanged). `amount`, `radius`, `softness`, `center_x`, `center_y`
are keyable (`center` is two parameters); `color` is static. A static `amount = 0` builds nothing. Coordinates come from the compositor's Image Coordinates node.

### `displace(map, scale_x=0, scale_y=None, channel_x='R', channel_y='G', edge='clip')`

SVG `feDisplacementMap` on the premultiplied pass: `P'(x, y) = P(x + scale_x * (XC(x, y) - 0.5), y + scale_y * (YC(x, y) - 0.5))` with `y` down (CSS) and `XC`, `YC` the chosen channels of the map
at the **same pixel** (SVG `in2`). `scale_y` defaults to `scale_x`; both keyable. Channels `'R' 'G' 'B' 'A'` (or 0..3; SVG's own default is A for both, here R and G, as nearly every map uses).
A map value of 0.5 = no move; 1 in R moves the sampling point `scale_x / 2` px right, so the *content* moves left (a G of 1 samples further down, so the content moves up).
Built with the compositor Displace node (displacement in px, +y up, content moves along the vector): `D = (-scale_x (XC - .5), +scale_y (YC - .5))`.

- `map` is a numpy array `(H, W[, C])` of floats (turned into a packed `core.data_image` named by the array's SHA-1), the name of an image already in the .blend (`core.data_image`), a PNG path, or a
  `bpy` Image. Values are used **raw**: for a PNG its sRGB code values with alpha kept straight (= `color-interpolation-filters="sRGB"`; in SVG that property applies to `in2` only, and
  its default linearRGB would first convert the map to linear light), for a data image whatever floats it holds. Row 0 is the top row. A map of another size is stretched to the frame with
  nearest sampling (`ctx.image(..., frame=True)`).
- A layer as the map is **not supported** (the effect cannot reach another layer's pass; render it to a PNG or array first).
- Sampling is **bilinear** (a fractional displacement blends the neighbours of the premultiplied pass). Browsers may differ (the spec leaves interpolation to the UA, and I believe Skia's displacement map
  does not interpolate; not checked), so an exact browser match needs integer displacements. Outside the frame it samples **transparent black** by default (the Displace node's `Clip` extension; SVG says the same for out-of-input pixels as far as I remember). `edge='extend'` repeats the border pixels, `edge='repeat'` tiles the frame; `edge` is static. The tests compare the whole frame, border included.
- As for any effect, the module must be imported before opening a .blend that uses it; a numpy map is packed into the .blend, a path map needs the file at the same path.

### `morphology(radius, operator='erode')`

SVG `feMorphology`（腐蚀 / 膨胀），comp 阶段，用 Blender 合成器自带的 **Dilate/Erode** 节点做。

```python
L = core.image_layer("logo", path, rect, effects=[fx.morphology(3, "dilate")])     # 方形核 7 x 7，变粗
fx.morphology((5, 2), "erode")                                                     # 长方形核 11 x 5，变细
h = fx.of(L)[0]
h.key("radius_x", 1, 1); h.key("radius_x", 6, 20, curve="ease-out")                 # 半径能打关键帧
```

| 参数 | 单位 | 说明 |
|---|---|---|
| `radius_x` / `radius_y` | px | 核的半宽。核是 (2 rx + 1) x (2 ry + 1) 像素的长方形，以像素为中心。按整像素算，小数向下取整（和 Chromium 一样）。可打关键帧 |
| `operator` | | `'erode'`（取最小，变细，SVG 默认）或 `'dilate'`（取最大，变粗）。静态 |

- 写法：`fx.morphology(r)`、`fx.morphology(r, "dilate")`、`fx.morphology((rx, ry), "dilate")`。
- 算法：在预乘的 RGBA 通道上，R、G、B、A 各自取窗口里的最小或最大值。这就是规范的写法（Filter Effects 1，feMorphology 在预乘颜色上算）。
- 任一半径 <= 0（取整后为 0）时效果关闭，图层原样输出。这是规范的规则；Chromium 对 `"5 0"` 只在 x 方向做，这里不做。
- 节点结构：每个通道一个 Dilate/Erode 节点（Steps 模式，正方形核），`Size` = min(rx, ry)，腐蚀时为负数。Size 是节点的整数输入，由效果参数驱动，在 Blender 界面里能直接看到。
  rx 和 ry 不同时，长边多出来的部分用整像素的 Translate 节点按二进制位叠加（每一位一次左右平移再取 min / max），结果和长方形核完全一样。半径打了关键帧时，位数按关键帧里的最大值算。
- **边缘和规范不同（已测量，没有改）**：规范里画面外面是透明黑。Dilate/Erode 节点在画面边缘重复边缘像素（等于把窗口裁到画面内）。
  膨胀两者完全一样。腐蚀时，离画面边缘不到 r 像素、并且贴着边缘有内容的地方，规范会变成 0，这里保留内容。`tests/dash_morph` 里内容贴边的源图，这一圈最大差到 245 个码值；离边缘 r 像素以外完全一致。
  要和浏览器一致，让内容离画面边缘至少 r 像素，或者在图层外面留透明边。
- 实测（`tests/dash_morph`，120 x 90 的色块源图，透明度 1 / 0.5 / 0.25 / 0，内容贴边）：和 numpy 参考（窗口裁到画面内）比，预乘颜色最大差 0.49 码值，透明度最大差 1.0 码值（透明度由黑底和白底两次渲染反推，本身有 1 码值的量化）。
  方形、长方形（5 x 2、1 x 4）、小数半径、单轴为 0、负半径、跟在 shader 效果后面、在组上、半径逐帧打关键帧（膨胀和腐蚀各 3 帧）都在这个范围内。存盘再打开渲染结果完全相同。

## Keys

Every parameter is a custom property on the object, `k2d_fx_<index>_<param>` (for example `k2d_fx_0_amount`), and that property is
the single source of truth. The stack itself is `k2d_fx` = JSON `[{"id": ..., "params": {...}}]` (the authored values; the
properties hold the live ones). Material and compositor inputs are fed from the properties by **Single Property drivers** (no Python
expressions, so it runs headless without auto-exec); a material is driven always, the compositor only for animated parameters
(the pass is rebuilt by `finalize` each time and reads the property). Keys sit on the property, so they survive `finalize`,
a save and a reopen, and a text layer's object / material replacement.

`handle.key(param, value, frame, curve=None)`:

- default = **hard cut** (CONSTANT): the previous value holds until `frame`;
- `curve` = the CSS easing of the segment that **starts** at this key (name, `(x1, y1, x2, y2)` or `'cubic-bezier(...)'`, see
  `docs/reference/motion/anim.md`): the same rule as `anim.key_*` and `Mask.key`. An eased ramp is `key("amount", 0, 1, curve="ease-out")` then
  `key("amount", 1, 20)`; the curve of the last key has no effect. It is stored per segment on the key where the segment starts
  (`k2d_anim_curves`), which is also how `readback` reports it;
- inserting a key between two others leaves the earlier segment's curve in place; the new key's own segment is a hard cut unless given a `curve`;
- `handle.ease(param, [(frame, value), ...], curve)` keys a whole table with one curve or one per segment (like `anim.ease`);
- `handle.clear_keys(param)`; static parameters (`soft.sigma`, `pixelate`) raise `ValueError` when keyed (change them with `fx.set`).

`fx.set` removes the old parameter properties together with their keys (a new stack starts without keys).

## Registering a new effect

The registry is the single source of metadata for validation, `fx.catalog()`, this table and `readback.describe`.

```python
@fx.register("luma_step", "shader",
             [fx.Param("level", 0.5, "", (0.0, 1.0), "luma level")],      # name, default, unit, (low, high), doc
             "Black / white around a level.")
def _luma_step(m, px, p):
    r, g, b, a = px                       # float sockets (straight colour, alpha)
    lum = m("MULTIPLY_ADD", r, .2126, m("MULTIPLY_ADD", g, .7152, m("MULTIPLY", b, .0722)))
    t = m("GREATER_THAN", lum, p["level"])         # m(kind, *inputs, clamp=False) = a Math node; numbers are folded
    return (t, t, t, a)

L = core.image_layer("x", path, rect, effects=[fx.luma_step(0.4)])
```

- `fx.register(id, stage, params=(), doc='', factory=None, *, frame_dependent=True, version=0)` decorates the builder and adds `fx.<id>(...)` (positional or keyword by
  parameter name). `frame_dependent` and `version` are for the `bake` stage only (below). `factory(*args, **kw) -> {param: value}` customises the call (`fx.blur` uses it for `(sx, sy)`).
- `Param(name, default, unit='', range=(low, high), doc='', keyable=True, type='float', normalize=None)`; `type='int'` for whole numbers, `type='color'` for a static RGBA (see below);
  `type='data'` for a static structured value (a colour ramp, a transfer function, an image name): `normalize(value)` validates it (raise `ValueError`) and returns a
  JSON-able value made of numbers, strings and nested tuples; it is stored as a JSON string in the custom property and `stack()` / `Handle.params` give it back as nested tuples;
  `keyable=False` when the builder cannot take a driven value. In a **material** builder a colour or data parameter arrives as plain numbers / tuples (not a socket), so
  the builder may branch on it; keyable parameters are sockets there, and plain numbers or sockets in the compositor.
- **shader stage**: `build(m, px, p)` returns the new `(r, g, b, a)`. `p[name]` is a socket (driven) or a number; use only Math nodes through
  `m` (valid in both trees); end every channel you change with `clamp=True`.
- **comp stage**: `build(g, img, p, ctx)` with `g` a `core.Graph` on the compositor tree, `img` the premultiplied RGBA socket, `p[name]` a
  number (a socket only when that parameter is keyed), `ctx.width` / `ctx.height`; return the new socket. Do not touch other layers.
  `ctx.image(name, frame=False)` returns an Image node's colour socket for the bpy image `name` (typically a `core.data_image`), so an
  effect reads a table without any node-naming convention. Raw values (negatives and values above 1 are kept), float32 precision
  (measured: `1 + k*2^-12` for k = 0..255 all exact), the image at its own size with its first array row at the top of the frame
  when the sizes match. `frame=True` stretches an image of another size to the frame size with nearest sampling. A missing image
  raises `ValueError` naming it at `finalize`. Each call adds a node, so call it once per image. The image must be packed
  (`data_image` default) to survive save + reopen, and the effect module must be imported before opening the file.
- **bake stage**: `build(frame_rgba, p, ctx) -> ndarray`, the port interface, written up in `docs/reference/procedural/bake.md` with a worked example in `docs/reference/authoring/porting.md`.
  `frame_rgba` is the layer's whole frame as float32 `(H, W, 4)`, **straight** (not premultiplied) sRGB code values 0..1, row 0 at the top;
  `p[name]` the parameters evaluated at that frame (numbers, an int for `type='int'`, a 4-tuple for a colour; keyed values work like
  any other parameter and are rounded to 7 significant digits, the precision Blender stores them with); `ctx` a `bake.BakeContext`
  (`frame`, `width`, `height`, `layer`, `effect`, `index`, `frame_start`, `frame_end`, `fps`). Return `(H, W, 4)`, `(H, W, 3)` (opaque) or
  `(H, W)` (grey, opaque) floats 0..1 or uint8 0..255, the same size. Cached by hash(effect id, the builder's source text, `version`,
  parameters at the frame, the picture the effect received, size, the frame number unless `frame_dependent=False`); keep the function free of global state, because it is skipped on a cache hit. Bake effects are
  not keyed in the material: `fx.of(layer)[i].key(...)` works as for any parameter (`readback` shows the keys).
- `ensure_material` tags every node it builds (`k2d_fx_role`, `k2d_fx_idx`) so `fx.set` can rebuild the segment; a builder needs nothing for that.

### Namespaced ids, derive, chain, part (`forge`)

A dotted id such as `local.ink_glitch` is registered like any other and called `fx.local.ink_glitch(...)` (the part before the dot becomes a namespace object on `fx`; it must not be the name of an existing `fx` attribute). `fx.make(id, *args, **kw)` builds an effect from an id string. `fx.derive(base, new_id, defaults=, lock=, add=, wrap=)`, `fx.chain(new_id, steps, expose=)` and `fx.part(effect, ...)` make new effects out of registered ones, and `fx.shader_run(g, img, steps)` runs shader builders inside a compositor graph (what `apply_comp` uses). They live in `blender2dkits.forge`; see [forge.md](../extensions/forge.md).

Re-register after a restart: effects live in the Python session, not in the .blend, so a script that opens a file with a custom
effect in its stack must import the module that registers it first (an unknown id raises `ValueError` naming the id).

## Notes

- Material segment: a pass-through node pair is spliced at both ends of the leading run (colour: Mix factor 0; alpha: Math ADD 0). It is
  installed when the first shader effect appears and removed again by `fx.set([...])` without any (the material is then the plain one;
  a layer without fx has exactly the nodes it always had). Masks (`mask.add_mask`) added later sit between the segment's end and `Opacity`;
  masks that were already there when the first shader effect was added stay in front of it (the effects act after them), and a later
  `add_mask(mode='add' / 'subtract' / 'exclude')` then treats those earlier masks as part of the layer's alpha (add the effects first
  if that matters).
- Text layers: `text.refresh_text` / an engine switch copy the properties and keys to the new object and call `fx.ensure_material`;
  `finalize` also rebuilds a material that does not match its stack. Changing a native text layer's colour writes behind the segment
  (`fx.source_sockets`).
- Test: `python tools/run.py tests/fx/run.py` (the bake stage: `tests/bake/run.py`).
- `fx.parse_color` (the colour parameters of effects) calls `core.rgba` for strings, so it takes the same CSS syntax (names, `hsl()`, percentages, `#rgba`); tuples must be within 0..1.

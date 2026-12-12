> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.wipes

After Effects **Transition** effects as ready-made `fx` effects: Linear Wipe, Radial Wipe, Venetian Blinds, Iris Wipe,
Block Dissolve, Gradient Wipe. Each one is a `comp`-stage effect that multiplies the layer's alpha (all four premultiplied
channels) by a coverage 0..1. So it works on any layer, on a `core.group`, on a `comp.adjustment_layer` (it wipes the composite
of everything below) and on a `comp.precomp` group.

```python
from blender2dkits import core, fx, wipes          # `fx.linear_wipe` etc. load wipes by themselves; the import is for gradient_wipe_layer
L = core.image_layer("hero", path, (0, 0, 1920, 1080), z=2, effects=[fx.linear_wipe(0, angle=90, feather=60)])
h = fx.of(L)[0]
h.key("completion", 0, 1, curve="ease-in-out")     # AE Transition Completion, percent
h.key("completion", 100, 30)

fx.radial_wipe(40, start_angle=0, center=(960, 540), wipe="clockwise", feather=20)
fx.venetian_blinds(50, direction=0, width=40, feather=4)
fx.iris_wipe(30, center=None, feather=10, points=6, rotation=0)
fx.block_dissolve(50, block_width=24, block_height=24, feather=0, seed=1)
fx.gradient_wipe(50, softness=20, gradient="radial")
h = wipes.gradient_wipe_layer(L, grad_layer, 0, softness=10)   # a layer as the gradient
```

A wipe changes only the layer's alpha (what is shown of it); it touches no colour. It is a building block: put it on any one layer or group
(a card, a title, an adjustment layer over several), not only on a full-frame picture; the example above wipes a full-frame image because
that is the plain transition case. `completion` is the only thing you must key; `feather`, `angle`, `width` and the rest are starting values
to tune to the shot.

Everything is built from native compositor nodes: **Image Coordinates** (pixel positions), **Math** nodes, **Combine XYZ**,
**White Noise Texture** (block order), **Blur** (block feather), **Image** + **Scale** (gradient maps), **Separate / Combine Color**.
Open the .blend, select the layer's compositor nodes, and every value is visible and editable. Keyed parameters are driven from
the object's custom properties like every other `fx` parameter (`docs/reference/effects_2d/fx.md`, "Keys").

## Shared conventions

| item | rule |
|---|---|
| `completion` | 0..100 %, keyable. AE *Transition Completion*. 0 = the layer is untouched (a static 0 builds no node at all), 100 = fully transparent |
| `feather` | px, keyable. Width of the linear ramp across the moving edge. `w = max(feather, 1)`: 0 gives a 1 px anti-aliased edge (the rule of `mask`) |
| positions | frame px, origin top left, x right, y down |
| angles | degrees, AE convention: 0 = up (12 o'clock), clockwise positive, 90 = right |
| `box=(x, y, w, h)` | static. The rectangle the wipe is laid out on. AE uses the layer's bounds; here the default is the whole frame. Give the layer's rect for AE timing on a small layer |
| `center=None` | the centre of the box. `center=(x, y)` sets `center_x`, `center_y` (keyable) and `center_auto = 0` |

**Travel.** The moving half-alpha line goes from `-w / 2` to `L + w / 2`, where `L` is the distance the shape has to cover:
`e = c (L + w) - w / 2` with `c = completion / 100`. The ramp is fully outside the box at 0 % and fully past it at 100 %, so
both ends are exact even with a wide feather. This is how AE behaves at the ends; AE's exact in-between timing was not measured.

**Where it runs.** A wipe is a comp effect, so the layer gets its own view layer and compositor pass (like a blurred layer).
For one plain layer, `mask.add_mask(L, "gradient" | "ellipse" | "rect")` with keyed offsets does a similar job in the material
and costs less; use the wipes for AE parameters, groups, adjustment layers and precomps.

## `linear_wipe(completion=0, angle=90, feather=0, box=None)`

AE **Linear Wipe** (Transition Completion, Wipe Angle, Feather).

| parameter | unit | meaning |
|---|---|---|
| `completion` | % | keyable |
| `angle` | deg | AE Wipe Angle = the direction the wipe travels. 90 = left to right (the left side goes first), 0 = bottom to top, 180 = top to bottom, 270 = right to left. Keyable |
| `feather` | px | keyable |

Formula: `u = (sin a, -cos a)` in screen px (y down), `s = p . u` at the pixel centre `p`. `s_min` and `D` are the start and the
extent of the box along `u` (`D = |w u_x| + |h u_y|`). Half-alpha line `e = s_min + c (D + w) - w / 2`;
`alpha *= clamp((s - e) / w + 0.5)`.

## `radial_wipe(completion=0, start_angle=0, center=None, wipe='clockwise', feather=0, box=None)`

AE **Radial Wipe** (clock wipe): Transition Completion, Start Angle, Wipe Center, Wipe, Feather.

| parameter | unit | meaning |
|---|---|---|
| `start_angle` | deg | where the wipe starts. 0 = 12 o'clock, clockwise positive. Keyable |
| `center` | px | AE Wipe Center. Default = box centre. Keyable as `center_x`, `center_y` |
| `wipe` | | `'clockwise'`, `'counterclockwise'` or `'both'` (also `'cw'`, `'ccw'`). Static |
| `feather` | px | measured along the arc, so the angular softness shrinks with the radius (like AE) |

Formula: the erased wedge has its middle line at `m = start + k c 180 deg` (`k` = 1 clockwise, -1 counterclockwise, 0 both) and
half angle `c 180 deg`. Clockwise and counterclockwise therefore keep one edge on the start angle and sweep the other edge around;
`both` opens symmetrically from the start angle. Per pixel: `r` = distance to the centre, `rel` = |angle between the pixel and `m`|
(radians, from `atan2` of the vector rotated by `-m`, so there is no modulo seam), arc distance `rel r`.
Half-alpha line where `rel r = c (pi r + w) - w / 2`; `alpha *= clamp((rel r - (c (pi r + w) - w / 2)) / w + 0.5)`.
The visible sector is `360 (1 - c)` degrees. At the centre itself (`r = 0`) the formula gives `alpha *= 1 - c`: the centre pixel
fades evenly over the transition instead of picking a side, and `atan2(0, 0) = 0` so it never produces NaN. The fixed edge drifts by at most `w / 2` px of arc
(it sits at `+w / 2` at 0 % and `-w / 2` at 100 %): that is what keeps both ends exact.

## `venetian_blinds(completion=0, direction=0, width=10, feather=0, box=None)`

AE **Venetian Blinds** (Transition Completion, Direction, Width, Feather).

| parameter | unit | meaning |
|---|---|---|
| `direction` | deg | the direction each stripe is wiped in, with the Linear Wipe convention. 0 = horizontal stripes, each erased from its lower side upwards; 90 = vertical stripes erased left to right. Keyable. **Assumed** to match AE; check one frame against AE |
| `width` | px | stripe period (>= 0.5). Keyable |
| `feather` | px | keyable |

Formula: `s = p . u - s_min` (stripes start at the box side the wipe starts from; a partial stripe is left at the far side).
Each stripe is a small linear wipe. Its erased part is centred at `c width / 2` with half width `h = c (width / 2 + w) - w / 2`;
`q = ((s - c width / 2 + width / 2) mod width) - width / 2` (Math `FLOORED_MODULO`); `alpha *= clamp((|q| - h) / w + 0.5)`.
Because the distance is symmetric about the middle of the erased part, the compositor's approximate modulo at exact multiples
(see `docs/notes/compositor_nodes.md`) cannot cause a seam. Visible fraction = `1 - c` within 1 px per stripe.

## `iris_wipe(completion=0, center=None, feather=0, points=0, rotation=0, invert=False, box=None)`

AE **Iris Wipe** (and CC Radial ScaleWipe, Resolve *Iris* transitions), driven by completion.

| parameter | unit | meaning |
|---|---|---|
| `center` | px | AE Iris Center. Keyable as `center_x`, `center_y` |
| `points` | | 0 = a circle, 3 or more = a regular polygon, one vertex at 12 o'clock before rotation. Static |
| `rotation` | deg | polygon rotation, clockwise. Keyable |
| `invert` | | `False` (default): a hole opens from the centre, the layer vanishes inside it (Resolve Iris, CC Radial ScaleWipe). `True`: the layer stays visible inside an iris that closes (AE Iris Wipe with a shrinking Outer Radius). Static |

Formula: `rho` = distance to the centre (circle), or the polygon gauge `r cos(t) / cos(pi / N)` with `t` the angle to the nearest
edge normal (so `rho` = the circumradius on the polygon outline). `R` = the largest `rho` of the four box corners, so **100 %
always reaches the farthest corner**, wherever the centre is. Hole: `e = c (R + w) - w / 2`, `alpha *= clamp((rho - e) / w + 0.5)`.
Closing: `e = (1 - c) (R + w) - w / 2`, `alpha *= clamp((e - rho) / w + 0.5)`. For a polygon the feather is measured along the radius.

Not supported: AE's star iris (*Use Inner Radius*) and a separate outer radius (the radius always comes from completion).

## `block_dissolve(completion=0, block_width=10, block_height=None, feather=0, soft_edges=True, seed=0, box=None)`

AE **Block Dissolve** (Transition Completion, Block Width, Block Height, Feather, Soft Edges).

| parameter | unit | meaning |
|---|---|---|
| `block_width`, `block_height` | px | block size (>= 0.5); `block_height` defaults to `block_width`. Keyable |
| `feather` | px | soft block edges: the 0/1 block mask is blurred with a Gaussian, `sigma = feather / 2.5` (`wipes.FEATHER_SIGMA_DIVISOR`: same centre slope as a linear ramp `feather` px wide; a guess at AE's unit). Keyable |
| `soft_edges` | | AE Soft Edges. `True` = the feather applies, `False` = hard blocks. Static |
| `seed` | | the random order (any whole number). Static |

Formula: block index `(i, j) = floor((p - box corner) / block size)`; `r` = **White Noise Texture** (3D) at `(i, j, seed)`, one
value in 0..1 per block. The block is gone when `r < c (1 + 1e-6)`. So the order is fixed and random, a block never comes back
as completion grows, the same seed gives the same order, and the number of blocks gone is about `c N` (a random sample: the
spread is binomial, about `sqrt(N c (1 - c))` blocks; it is not an exact count). With a feather, the mask and a constant 1 are
blurred together and divided, so the frame border is not darkened. The order differs from AE's (another hash): the look matches,
the exact blocks do not.

## `gradient_wipe(completion=0, softness=0, gradient='linear', angle=90, center=None, invert=False, box=None)`

AE **Gradient Wipe** (Transition Completion, Transition Softness, Gradient Layer, Invert Gradient). Pixels vanish in order of
the gradient's luminance: the darkest first.

| parameter | unit | meaning |
|---|---|---|
| `softness` | % | AE Transition Softness, percent of the luminance range. 0 = a hard threshold. Keyable |
| `gradient` | | `'linear'` (built-in ramp along `angle`, dark at the start side), `'radial'` (0 at the centre, 1 at the farthest box corner), the name of an image in the .blend (`core.data_image`), a PNG path, a numpy array `(H, W[, C])` (packed into the .blend), or a bpy Image. Static |
| `angle` | deg | direction of the built-in linear gradient, Linear Wipe convention (90 = dark on the left). Keyable |
| `center` | px | centre of the built-in radial gradient |
| `invert` | | AE Invert Gradient: `L -> 1 - L`. Static |

Formula: `L` = `.2126 R + .7152 G + .0722 B` of the gradient's code values times its alpha (a PNG is read raw, no sRGB decode).
An image of another size is stretched to the frame (Scale node, bilinear, edges extended). `s = max(softness / 100, 1e-4)`;
`alpha *= clamp((L - c (1 + s) + s) / s)`. At 0 % everything stays, at 100 % everything goes; with softness 0 the pixels with
`L < c` are gone.

**AE Gradient Placement** (Tile / Center / Stretch): only Stretch. **A layer as the gradient**: a comp effect cannot read another
layer's pass, so use `wipes.gradient_wipe_layer` instead.

### `wipes.gradient_wipe_layer(target, gradient_layer, completion=0, softness=0, invert=False)`

Appends the shader-stage effect `fx.gradient_wipe_matte(completion, softness, invert)` to `gradient_layer` (its colour becomes the grey
`v = clamp((L - c (1 + s) + s) / s)`, `L` the luma of its straight colour) and makes it the luma track matte of `target`
(`core.matte(target, gradient_layer, "luma")`; the gradient layer is then not drawn). The gradient is the layer as rendered:
its transform, effects and opacity count. Returns the `fx.Handle` of the matte effect: key `"completion"` on it.
A target has one track matte only.

## Measured (tests/wipes, 200 x 120 frame, 131 checks)

All against float64 numpy references of the formulas above, white opaque layer on black (a PNG value = 255 x coverage).

| effect | max error (code values) | properties checked |
|---|---|---|
| linear_wipe | 0.62 (coloured, half-transparent source; 0.50 on white) | 7 angles / feathers, box, keyed completion + angle + feather; half-alpha line within 0.01 px of `c (W + w) - w / 2`; 10-90 % ramp = 0.8 feather (16.00 for 20, 6.42 for 8); 90 deg = left goes first, 0 deg = bottom first |
| radial_wipe | 0.50 | all three modes, custom centres on and off pixel centres; visible annulus fraction vs `1 - c` within 0.002; clockwise / counterclockwise start side; keyed 0 / 50 / 100 % |
| venetian_blinds | 0.50 | 5 directions / widths / feathers; stripe period = width (within 0.01 px); visible fraction = `1 - c` (+- 1 px per stripe); keyed width |
| iris_wipe | 0.50 | circle, pentagon, hexagon, square; hole and closing; hole edge on the centre row within 0.07 px of `c (R + 1) - 0.5`; keyed 99 % leaves only the farthest corner, 100 % (keyed) is fully gone |
| block_dissolve | exact (0) for repeat renders | blocks uniform; fraction gone 0 / 0.263 / 0.500 / 0.760 / 1 at 0 / 25 / 50 / 75 / 100 % (300 blocks); monotone; static = keyed; other seed differs; feather keeps the border untouched at 0 % |
| gradient_wipe | 0.50 | built-in linear (3 angles / softness), radial and inverted radial, a numpy map (threshold exact away from `L = c`), softness, keyed completion + softness, a 20 x 12 PNG stretched; `gradient_wipe_layer` plain and inverted |

Also: a wipe on a group equals the wipe times the group's composite; `iris_wipe` on `comp.adjustment_layer` wipes the composite below;
`check.similarity` of a radial render vs its reference = 100.00 %; save + reopen in a fresh Blender renders identical frames and
`readback.describe` rows.

## Notes

- Register: the wipe ids are in `fx.BUILTIN_PROVIDERS`, so `fx.linear_wipe(...)` and a reopened .blend load `blender2dkits.wipes` by
  themselves; `import blender2dkits.wipes` is only needed to call the module's own functions (`gradient_wipe_layer`). Ids: `linear_wipe`, `radial_wipe`, `venetian_blinds`, `iris_wipe`,
  `block_dissolve`, `gradient_wipe`, `gradient_wipe_matte`.
- The wipes are in frame coordinates (like `fx.vignette`). A moving layer does not carry its wipe along unless you key `center` or give a `box` that follows it.
- Resolve: put the wipe on the outgoing (upper) clip's layer and key `completion` 0 -> 100 over the transition. Edge Wipe = `linear_wipe`,
  Clock Wipe = `radial_wipe`, Venetian Blind Wipe = `venetian_blinds`, Iris (Oval: a circle only; Square = `points=4, rotation=45`;
  Diamond = `points=4`; Pentagon / Hexagon / Triangle = `points=5 / 6 / 3`) = `iris_wipe`. Center / Barn Door / Band wipes:
  `gradient_wipe` with a numpy map of the order you want.
- Test: `python tools/run.py tests/wipes/run.py`.

> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.genfx

Ready-made "Generate" effects of After Effects, Fusion and DaVinci Resolve, built on native Blender nodes. Two layer builders and
three comp-stage effects for the per-layer stack (`docs/reference/effects_2d/fx.md`).

```python
from blender2dkits import core, fx, genfx          # importing genfx registers the effects
# A sky that fades from pale blue to transparent over a lower picture, a faint cell pattern, one tinted flare (a flare is drawn over the whole
# frame, not only inside the layer rect; its strength is what you keep low).
# The colours come from the picture's palette, none of the defaults below is meant to be kept.
G = genfx.four_color_gradient_layer("sky", (0, 0, 1920, 1080),
                                    points=[(200, 120), (1700, 120), (200, 900), (1700, 900)],
                                    colors=["#9fd0ff", "#d6ecff", "#eaf6ff00", "#ffffff00"],   # #rrggbbaa: the lower corners are transparent
                                    z=1, opacity=0.9)
C = genfx.cell_pattern_layer("cells", (0, 0, 1920, 1080), cell_type="bubbles", size=60, z=2, blend="soft-light", opacity=0.12,
                             colors=("#7fb2e5", "#ffffff"))
genfx.key_cell_pattern(C, evolution=0, frame=1, curve="linear"); genfx.key_cell_pattern(C, evolution=360, frame=120)

L = core.image_layer("lamp", lamp_png, (1250, 180, 300, 300), z=3, effects=[    # a layer that holds only the object
    fx.light_rays(intensity=0.5, length=0.3, threshold=0.7, operation="screen"),   # no center = the frame centre; pass center=(x, y)
    fx.lens_flare(center=(1400, 260), brightness=0.6, tint="#cfe6ff", saturation=0.4, operation="screen")])
fx.of(L)[1].key("center_x", 1400, 1, curve="ease-in-out"); fx.of(L)[1].key("center_x", 1500, 90)
```

| id / function | replaces | Blender nodes |
|---|---|---|
| `genfx.four_color_gradient_layer` | AE 4-Color Gradient | material: node group `blender2dkits.four_color_gradient` (Math, Separate / Combine Color) |
| `genfx.cell_pattern_layer` | AE Cell Pattern | material: node group `blender2dkits.cell_pattern` (two Voronoi Texture 4D, Math) |
| `fx.noise` | AE Noise | Image Coordinates, White Noise Texture (4D), Scene Time, Math, Premul Key |
| `fx.light_rays` | AE CC Light Rays, Fusion Rays, Resolve Light Rays | Glare (**Sun Beams**), Combine XYZ, Math |
| `fx.lens_flare` | AE Lens Flare, Resolve Lens Flare | Image Coordinates, Math, Glare (**Ghosts**, **Streaks**) |

**Layer or effect?** AE's 4-Color Gradient and Cell Pattern replace the layer's picture with a pattern that only depends on their
parameters, so here they are layers (like `lookfx.fractal_noise_layer`). AE's Blending Mode / Blend With Original become the
layer's `blend`, `opacity`, masks or `core.matte`. Noise, Light Rays and Lens Flare work on a picture (the layer's pixels, its bright
parts, or drawn over it), so they are effects in the stack. Put them on `comp.adjustment_layer` to act on everything below. For a
flare on its own, use a black layer in add mode: `core.color_layer("flare", rect, "#000", blend="add", effects=[fx.lens_flare(...)])`.

**What each one changes, and how to match it to the picture's main colour.**

| function | what it changes | matching it to the picture |
|---|---|---|
| `four_color_gradient_layer` | covers its whole rect with a colour field. The default colours (yellow, green, magenta, blue) are AE's and neon | always pass your own four colours from the picture's palette; give the outer ones an alpha (`#rrggbbaa`) or use `opacity` / `blend` so it does not replace what is below. On a pale-blue picture: two close blues and a near-white, not four hues |
| `cell_pattern_layer` | a black-to-white pattern over its rect | use `colors=(dark, light)` from the palette, `blend='soft-light'` or `'overlay'` and a low `opacity` (0.1-0.3), and `seam` to thin the dark seams; full-strength `normal` hides the picture |
| `fx.noise` | adds uniform noise to every pixel of the layer (brightens pure black, grains pure white) | keep `amount` small (0.05-0.15) or put it on one object |
| `fx.light_rays` | adds rays cast by every pixel above `threshold`; the tint is `color` x `warmth`, default the source's own colours | **A bright sky casts rays from the whole sky.** A pale-blue sky `#bfe3ff` (luma 0.87) is above the default `threshold=0.5`, so rays come out of all of it. Use a layer that holds only the light source, or `threshold` above the sky's luma (0.9), and `operation='screen'` so the rays do not clip to white. Pick `color` / `warmth` toward the picture's light: `warmth=-0.5` for a cold scene |
| `fx.lens_flare` | adds a flare drawn from nothing (it ignores the layer's pixels): warm cream halo, blue-ish ghosts | `tint` multiplies the whole flare (a pale blue `#cfe6ff` for a bright sky), `saturation` 0-0.5 for a flare that is mostly white; `operation='screen'` on a bright layer. Fix the centre: without one it sits at the frame centre |

**Separable parts**:

- `four_color_gradient_layer`: `points` and `colors` are independent (use the same colour four times for a flat fill, keyed on one point); alpha of each colour is independent (a gradient to transparent).
- `cell_pattern_layer`: `cell_type`, `seam`, `colors`, `contrast` / `overflow` / `invert` shape the pattern separately; `evolution` is the only moving part.
- `fx.light_rays`: `rays_only=1` outputs only the rays (put them on a `screen` layer), `warmth` / `color` / `intensity` / `length` / `threshold` are independent.
- `fx.lens_flare`: `halo`, `ring`, `ghosts`, `streaks` are per-element gains (set the others to 0 to keep one element); `flare_only=1` outputs only the flare; `tint` / `saturation` recolour it.

Every numeric effect parameter is keyable (`fx.of(L)[i].key(param, value, frame, curve=)`); the layers use `key_four_color_gradient`
and `key_cell_pattern`. Choices (types, colours, quality) are static: change them with `fx.set`. Everything is ordinary nodes: open
the .blend and tweak them in Blender. The two layers need no Python after a save (their node groups live in the material). A
reopened .blend imports `genfx` by itself once the effect ids are in `fx.BUILTIN_PROVIDERS`.

## `four_color_gradient_layer(name, rect, points=None, colors=None, blend_amount=100, z=1, opacity=1, blend='normal', ...)`

AE 4-Color Gradient. Inverse-distance weights of the four points; colours are mixed as sRGB code values (like AE in 8 / 16 bpc).

| parameter | AE | formula |
|---|---|---|
| `points` | Point 1..4 | four (x, y) frame px. Default 10 % in from the rect corners: top-left, top-right, bottom-left, bottom-right |
| `colors` | Color 1..4 | four colours (any `core.rgba` form, alpha included: `'#rrggbbaa'`, `rgba()`). Default AE's yellow, green, magenta, blue |
| `blend_amount` | Blend | exponent `p = FOUR_COLOR_BLEND_K / blend_amount` (200 / 100 = 2). **A guess**: larger = smoother, smaller = sharper regions |
| (none) | Jitter | not built. Add `fx.noise(0.01)` for dither |
| `opacity`, `blend` | Opacity, Blending Mode | the layer's own (CSS blend names) |

Colour = `sum(w_i C_i) / sum(w_i)`, `w_i = ((dmin + 0.001) / (d_i + 0.001)) ^ p`, `d_i` = distance of the pixel centre to point i,
`dmin` the smallest. The nearest point always has weight 1, so there is no overflow for any `p`. **Alpha:** with colour alphas `a_i` the layer
alpha is `sum(w_i a_i) / sum(w_i)` and the colour is weighted by `w_i a_i` (a transparent corner does not tint its neighbours); with all
alphas 1 the layer is opaque as before. `key_four_color_gradient` keys the alpha of a colour you pass too.
`key_four_color_gradient(L, points=[...4], colors=[...4], blend_amount=, opacity=, frame=, curve=)` keys only what you pass; an
entry `None` in `points` / `colors` leaves that point alone. Within 0.62 code values of a numpy reference (tests/genfx).

## `cell_pattern_layer(name, rect, cell_type='bubbles', size=60, disperse=1, contrast=100, overflow='clip', invert=False, offset=None, evolution=0, seed=0, colors=None, ...)`

AE Cell Pattern from two 4D Voronoi Texture nodes: F1 (distance to the nearest point, plus a random colour per cell) and
Distance to Edge. W of the 4D Voronoi is the evolution, so cells drift, grow and shrink smoothly when you key it.

| parameter | AE | formula |
|---|---|---|
| `cell_type` | Cell Pattern | see the table below |
| `size` | Size | cell spacing, px (Voronoi coordinates = px / size) |
| `disperse` | Disperse | Voronoi Randomness, clamped to 0..1 (AE's 1..1.5 looks the same as 1 here) |
| `contrast` | Contrast | `(v - 0.5) * contrast / 100 + 0.5` |
| `overflow` | Overflow | `'clip'` (clamp), `'soft_clamp'` (0.5 + 0.5 tanh(2 (c - 0.5)) / tanh 1), `'wrap_back'` (ping-pong) |
| `invert` | Invert | `v = 1 - v` before the contrast |
| `offset` | Offset | (x, y) frame px of the pattern origin; default the rect centre |
| `evolution` | Evolution | degrees; 4D W = evolution / 360. Key it with `curve='linear'` |
| `seed` | Random Seed | W offset 10 per seed |
| `colors` | (none) | (dark, light): 0 -> dark, 1 -> light. Default black -> white |
| `seam` | (none) | width factor of the seams in the crystals / plates / pillow / tubular types: 1 = built in (0.3 / 0.04 / 0.25 / 0.12 of a cell), 0.4 = thin, 2.5 = broad (keyable) |
| (none) | Tiling, Cycle Evolution | not built |

Cell shapes are look guesses (nobody compared with an AE render). `F1` = 4D distance to the nearest point, `e` = distance to the
cell edge, `r` = random grey of the cell:

| `cell_type` | AE names | value |
|---|---|---|
| `'bubbles'` | Bubbles | `1 - (F1 / 0.7)^2`: soft domes |
| `'crystals'` | Crystals, Crystals HQ, Mixed Crystals | `clamp(e / 0.3)`: faceted pyramids, black seams |
| `'plates'` | Plates, Plates HQ, Static Plates (HQ) | `r * clamp(e / 0.04)`: flat tiles with thin dark seams |
| `'crystallize'` | Crystallize, Crystallize HQ | `r`: flat random grey per cell |
| `'pillow'` | Pillow | `sqrt(clamp(e / 0.25))`: rounded cushions |
| `'tubular'` | Tubular | `sqrt(1 - clamp(e / 0.12)^2)`: round tubes along the edges |

Static Plates keeps each plate's shade fixed while it evolves in AE; here the shade changes with the 4D W like the cells do.
`key_cell_pattern(L, size=, disperse=, contrast=, evolution=, offset=, seed=, invert=, seam=, opacity=, frame=, curve=)`.

## `noise(amount=0, color_noise=1, clip=1, seed=0, animated=1)`

AE Noise: uniform noise per pixel, new every frame (W of a 4D White Noise Texture = the scene frame; no keys or drivers).
Not `fx.film_grain` (smooth Perlin grain with tonal weights) and not `grain.grain_layer` (SVG feTurbulence).

| parameter | AE | formula |
|---|---|---|
| `amount` | Amount of Noise % / 100 | straight colour `c += amount * NOISE_GAIN * (u - 0.5)`, u uniform 0..1. `NOISE_GAIN = 1.0` (**a guess**): stdev 0.289 * amount |
| `color_noise` | Noise Type "Use Color Noise" | 1 = independent R, G, B noise; 0 = one value for all three |
| `clip` | Clipping "Clip Result Values" | 1 = clamp 0..1; 0 = wrap around (a pixel pushed over 1 comes back dark) |
| `seed`, `animated` | (none) | W offset 1000 per seed; `animated=0` holds one pattern |

Alpha is unchanged. Tests: mean kept within 0.4, stdev within 0.2 % of `amount * 255 / sqrt(12)`, frames uncorrelated.

## `light_rays(center=None, intensity=1, length=0.4, threshold=0.5, softness=0.1, warmth=0, color='white', rays_only=0, quality='high', operation='add')`

Light rays streaming away from a source point, cast by the layer's bright parts. Built on the compositor **Glare** node, type
**Sun Beams** (Blender smears the highlights radially away from Sun Position). The rays are then scaled, tinted and added onto the
layer (premultiplied plus: they show beyond the layer's alpha too).

| parameter | Glare input | AE CC Light Rays | Fusion Rays | Resolve Light Rays |
|---|---|---|---|---|
| `center` (x, y) px | Sun Position = (x / W, 1 - y / H) | Center | Center (x W, (1 - y) H) | Source position |
| `intensity` | gain after the node | Intensity / 100 | Weight x Exposure | Brightness / Intensity |
| `length` 0..1 | Size (fraction of the frame) | Radius * `LIGHT_RAYS_LENGTH_PER_RADIUS` (0.01, **a guess**) | Decay | Ray Length |
| `threshold` | Threshold | (none: use about 0.3 for "all but the darks") | Threshold | Threshold |
| `softness` | Smoothness | Warp Softness (roughly) | (none) | Softness |
| `warmth` -1..1 | tint after the node | (none) | (none) | Warmth: +1 multiplies by (1, .8, .55), -1 by (.6, .8, 1) |
| `color` | tint after the node | Color (with Color from Source off) | (none) | Color |
| `rays_only` | (none) | Transfer Mode "None" | (none) | "Rays only" output |
| `quality` | Quality | (none) | (none) | (none) |
| `operation` | (none) | Transfer Mode Add / Screen | (none) | (none) |

`center=None` (the default) is the middle of the current scene's frame when the effect is made (it used to be the fixed (960, 540));
a given `center` is used as is. `operation='screen'` puts the rays on with `o + r - o r` (rays clamped to 1) instead of plus.

Out = layer + rays x intensity x tint, rgb clamped to the new alpha `a + ra (1 - a)`, `ra` = max channel of the rays. Tests: rays
stream away from the source in x and in y, a threshold above the layer's luma gives the plain layer, a keyed intensity matches
the static one. Not built: CC's Shape (square), Direction, Allow Brightening; Fusion's per-channel controls. Look-alike only: the
Sun Beams falloff is Blender's, not CC's.

## `lens_flare(center=None, brightness=1, type='zoom', blend_with_original=0, halo=1, ring=1, ghosts=1, streaks=1, flare_only=0, tint='white', saturation=1, operation='add')`

AE Lens Flare / Resolve Lens Flare, a look-alike from native nodes. It does not depend on the layer's pixels (like AE). Elements,
with `d` the distance to the flare centre and `D` the frame diagonal:

| element | how | preset values |
|---|---|---|
| core | Math: `exp(-(d / (c D))^2)` | `core`, `core_gain` |
| halo | Math: `1 / (1 + (d / (h D))^2)`, tinted | `halo`, `halo_gain`, `halo_tint` |
| ring | Math: `exp(-((d - R D) / (w D))^2)` (zoom only) | `ring`, `ring_width`, `ring_gain` |
| ghost discs | Math: soft discs at `frame centre + t (flare centre - frame centre)` for a preset list of t (negative = beyond the frame centre) | `discs` |
| ghost haze | a soft disc at the centre through Glare **Ghosts** (copies scaled about the frame centre, colour modulation) | `ghost_size`, `ghost_gain`, ... |
| star | the core through Glare **Streaks** (count, angle, fade) | `streaks`, `streak_gain`, `streak_angle`, `streak_fade` |

| parameter | AE | Resolve |
|---|---|---|
| `center` (x, y) px | Flare Center | Position |
| `brightness` | Flare Brightness % / 100 | Brightness / Global Intensity |
| `type` | Lens Type: `'zoom'` = 50-300mm Zoom, `'prime35'` = 35mm Prime, `'prime105'` = 105mm Prime (the AE names work too) | pick the nearest of the three |
| `blend_with_original` | Blend With Original % / 100 | (none) |
| `halo`, `ring`, `ghosts`, `streaks` | (none) | per-element gains (1 = preset) |
| `flare_only` | (none) | flare alone, on transparent |
| `tint` | (none) | colour multiplied onto the whole flare (static); white = the preset colours |
| `saturation` | (none) | `lerp(luma, light, saturation)` of the flare light before the tint: 0 = a white flare, 2 = more colour |
| `operation` | (none) | `'add'` (plus) or `'screen'` (`o + f - o f`, `f` clamped to 1): a bright layer is not blown out as fast |

`center=None` is the frame centre when the effect is made (it used to be the fixed (960, 540)); an explicit `center` is unchanged.

The light is added onto the layer like `light_rays`. Presets live in `genfx.FLARE_TYPES` (look guesses by eye). Fidelity: about
75 % of AE's look. The structure is right (core, halo, ring, ghosts on the axis through the frame centre, star) and the centre
animates, but AE's ghosts are crisp hexagons with exact per-lens sizes and colours. Resolve's many presets and its custom
element editor are not built. For an exact flare, use the AE render as an image layer. Tests: the brightest spot sits on the
centre, the ghosts lie on the axis, brightness 0 adds nothing.

## Constants

| name | value | meaning |
|---|---|---|
| `FOUR_COLOR_BLEND_K` | 200 | `p = K / blend_amount` (guess) |
| `NOISE_GAIN` | 1.0 | noise span at amount 1 (guess) |
| `LIGHT_RAYS_LENGTH_PER_RADIUS` | 0.01 | CC Radius -> `length` (guess) |
| `CELL_TYPES`, `OVERFLOW` | tuples | the choices; index = the group's Type / Overflow input |
| `FLARE_TYPES` | dict | flare presets |

Test: `python tools/run.py tests/genfx/run.py` (256 x 160 frames, about 11 s; or `python tools/run_all.py --only genfx`).

For a native compositor pass, use `core.Graph(tree).glare(...)` to build the same Blender 5.3 node
used by light rays and lens flares. See [core helpers](../composition/core.md#working-with-native-blender-data).

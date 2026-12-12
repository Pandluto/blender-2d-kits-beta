# blender2dkits.lookfx

Ready-made "look" effects of After Effects, Fusion and DaVinci Resolve, built on native Blender nodes. Four comp-stage effects
for the per-layer stack (`docs/reference/effects_2d/fx.md`) and one layer builder.

```python
from blender2dkits import core, fx, lookfx          # importing lookfx registers the effects
# A local glow on ONE object, a faint overlay grain on the background, nothing full-frame and opaque:
lamp = core.image_layer("lamp", lamp_png, (820, 300, 280, 420), z=3, effects=[
    fx.ae_glow(threshold=0.85, radius=14, intensity=0.6, colors="ab",     # AE Glow: only the brightest part of THIS layer
               color_a="#fff4d6", color_b="#ffb55a")])                    # core / faint edge colour: pick them from the picture
sky = core.image_layer("sky", sky_png, (0, 0, 1920, 1080), z=1, effects=[
    fx.film_grain(0.5, 1.5, blend="overlay")])                            # overlay: no grain on pure black / white, low strength
core.image_layer("title", title_png, (120, 760, 900, 160), z=4, opacity=0.9, effects=[
    fx.curves(rgb=[(0, 0), (0.5, 0.56), (1, 1)], mix=0.6)])               # AE Curves, points 0..1, only 60 % of the curve
fx.of(lamp)[0].key("intensity", 0.0, 1, curve="ease-out"); fx.of(lamp)[0].key("intensity", 0.6, 20)

N = lookfx.fractal_noise_layer("noise", (0, 0, 1920, 1080), scale=200, complexity=5)
lookfx.key_fractal_noise(N, evolution=0, frame=1, curve="linear"); lookfx.key_fractal_noise(N, evolution=720, frame=120)
```

| id / function | replaces | Blender nodes |
|---|---|---|
| `fx.ae_glow` | AE Glow, Fusion Glow / Soft Glow, Resolve Glow | Separate / Combine Color, Math, Blur (calibrated Gaussian, `blur.gaussian`), Alpha Over |
| `fx.hue_saturation` | AE Hue/Saturation (master + Colorize), Resolve Hue / Sat, Fusion Color Corrector hue / saturation | Premul Key, Separate / Combine Color in **HSL** mode, Math |
| `fx.curves` | AE Curves, Resolve Custom Curves, Fusion Color Curves | RGB Curves (`CompositorNodeCurveRGB`), Premul Key |
| `fx.film_grain` | Resolve Film Grain, AE Add Grain, Fusion Film Grain | Image Coordinates, Noise Texture (4D), Scene Time, Math, Blur |
| `lookfx.fractal_noise_layer` | AE Fractal Noise, Fusion Fast Noise | material: node group `blender2dkits.fractal_noise` (Noise Texture 4D, Math) |

**What each effect changes, and how to match it to the picture's main colour.** These effects work on the layer they sit on and read
its own pixels; none knows what is behind it. Check the numbers before you stack them.

| effect | what it changes | matching it to the picture |
|---|---|---|
| `ae_glow` | every pixel whose luma is above `threshold` blooms into its surroundings, in its own colours (`colors='original'`) or in `color_a` / `color_b` | **A bright sky glows as a whole.** A pale-blue sky `#bfe3ff` has luma 0.87, so the default `threshold=0.6` (+ intensity 1, add) pushes the entire sky toward white. Put the glow on a layer that holds only the bright object, or raise `threshold` above the sky's luma (0.9 here), or lower `intensity` and use `operation='screen'`. On a cold picture use `colors='ab'` with a pale cold core (`#e8f4ff`) and a mid blue edge (`#5aa0e6`) |
| `hue_saturation` | `hue` turns every hue; `saturation` and `lightness` act on every pixel; `colorize=1` throws the picture's colours away and makes it one hue | On a blue-and-white picture keep `hue` at 0 (a +30 turn pushes the sky toward cyan-green); to cool a warm object use a small negative `saturation` instead of `colorize` |
| `curves` | the tone of the whole layer (master) or of one channel | Lift the master a little (`(0.5, 0.56)`), or pull the red channel down to cool a picture; `mix` below 1 keeps part of the original |
| `film_grain` | adds `d = intensity * 0.04 * w(L) * grain` to every pixel: lifts pure black (mean about +12 at intensity 3) and is the same strength on all tones | Use `blend='overlay'` (grain 0 at pure black and white, full at mid grey) or `'soft_light'` (half of that); `intensity` 0.3-0.8 for a subtle layer. On a bright sky keep `highlights` low |

**Separable parts** (each can be used alone):

- `ae_glow`: `composite='none'` returns only the glow (put it on its own layer with `blend='screen'`); `colors='ab'` replaces the picture's colours with two of yours; `dimensions='horizontal'` / `'vertical'` makes a one-axis streak.
- `hue_saturation`: `hue`, `saturation`, `lightness` and `colorize` are independent; leave the others at 0.
- `curves`: `rgb`, `r`, `g`, `b` are independent curves; `mix` is the share of the curved colour.
- `film_grain`: grain alone = `film_grain` on a flat mid-grey layer (`#808080`) used as an `overlay` / `soft-light` layer on top of the picture; `saturation`, `shadows`, `midtones`, `highlights` shape it; `blend` chooses how it goes on.

Every numeric parameter is keyable (`fx.of(L)[i].key(param, value, frame, curve=)`; for the noise layer `key_fractal_noise`).
Choices (modes, colours, curve points) are static: change them with `fx.set`. All work on sRGB code values of the straight colour,
like the rest of the kit, and on layers and groups. Everything is ordinary nodes: open the .blend and tweak them in Blender.
A reopened .blend imports `lookfx` by itself once its ids are in `fx.BUILTIN_PROVIDERS` (the noise layer needs no Python at all:
its node group is stored in the material).

## `ae_glow(threshold=0.6, radius=10, intensity=1, softness=0.05, composite='behind', operation='add', colors='original', color_a='white', color_b='black', dimensions='both')`

After Effects Glow ("Glow Based On: Color Channels"). Only the bright parts glow, in their own colours, with a Gaussian falloff.
`fx.glow` is a different effect (a coloured halo under the alpha, CSS-like); keep using it for outer glows.

| parameter | AE | formula |
|---|---|---|
| `threshold` 0..1 | Glow Threshold % / 100 | mask `m = clamp((L - threshold) / softness)`, `L` = Rec.709 luma of the straight colour |
| `softness` 0..1 | (none) | width of the ramp above the threshold; 0 = hard cut. Default 0.05 (look guess) |
| `radius` px | Glow Radius | Gaussian sigma = `radius * GLOW_SIGMA_PER_RADIUS` (0.5, **a guess**, see below) |
| `intensity` >= 0 | Glow Intensity | glow = `gaussian(premultiplied RGBA * m) * intensity`, clamped 0..1 |
| `composite` | Composite Original | `'behind'` (AE default): out = operation(original, glow). `'on_top'`: original OVER glow. `'none'`: the glow alone |
| `operation` | Glow Operation | `'add'` = clamp(o + g) (Porter-Duff plus), `'screen'` = o + g - o g, `'lighten'` = W3C lighten; all on premultiplied RGBA |
| `colors` | Glow Colors | `'original'`; `'ab'`: e = clamp(luma(glow) * intensity), colour = lerp(color_b, color_a, e), glow = colour * e, alpha e |
| `color_a`, `color_b` | Color A / B | static colours; A at the bright core, B at the faint edge |
| `dimensions` | Glow Dimensions | `'both'`, `'horizontal'` (sigma_y = 0), `'vertical'` (sigma_x = 0) |

**Radius.** AE does not publish its radius -> sigma rule. `lookfx.GLOW_SIGMA_PER_RADIUS = 0.5` is the starting value
`translate_data` gives. To measure it: render a hard vertical edge through AE Glow (threshold 0, intensity 1, composite none),
read one row, `blur.step_sigma(profile)` gives sigma, and `k = sigma / radius`. Set the constant once.

**Why not the Glare node.** Blender's Glare node has Bloom and Fog Glow types. Bloom is a multi-scale, energy-conserving bloom whose
`Size` is a fraction of the image, not px, and its falloff is not one Gaussian; Fog Glow convolves with a fixed kernel whose size
is a power of two. Neither can follow AE's Radius in px, a keyed radius, or Glow Dimensions. AE Glow is "threshold, blur, add",
so it is built exactly that way, on the calibrated Gaussian of `docs/reference/effects_2d/blur.md`. (For a lens-like bloom, use Glare yourself.)

Fusion and Resolve:

| source | parameter | `ae_glow` |
|---|---|---|
| Fusion Glow | Glow Size / Glow / Threshold / Apply Mode | `radius` (sigma = size * k, measure) / `intensity` / `threshold` / Normal -> `'add'`, Merge Under -> `composite='on_top'` |
| Fusion Soft Glow | Threshold / Gain / Glow Size | `threshold` / `intensity` / `radius`, with `operation='screen'` |
| Resolve Glow (ResolveFX) | Shine Threshold / Spread / Brightness, Gain / Composite Type / H-V Ratio | `threshold` / `radius` (measure) / `intensity` / `operation` (Add, Screen, Lighten) / `dimensions` (only the extremes) |

Not covered: Glow Based On Alpha (use `fx.glow`), Color Looping / Midpoint, Resolve Gamma / Color Filter / Opacity, Fusion
High-Low threshold and per-channel gain.

## `hue_saturation(hue=0, saturation=0, lightness=0, colorize=0, colorize_hue=0, colorize_saturation=25, colorize_lightness=0)`

After Effects Hue/Saturation, master channel (the Photoshop formulas). On the straight colour:

1. Separate Color (HSL): `H = fract(H + hue / 360)`.
2. `S = clamp(S * f)` with `s = saturation / 100`, `f = 1 + s` for `s <= 0`, `f = 1 / (1 - s)` for `s > 0` (+100 = every coloured pixel fully saturated).
3. Combine Color (HSL), then lightness `l = lightness / 100`: `c = c (1 - |l|) + max(l, 0)` (mix to white for `l > 0`, to black for `l < 0`).

`colorize = 1`: every pixel becomes `HSL(colorize_hue, colorize_saturation / 100, L)` with `L` = its Rec.709 luma, then
`colorize_lightness` (same formula). Alpha is untouched (un-premultiply, work, premultiply).

| case | result |
|---|---|
| `hue=120` | pure red -> pure green (exact) |
| `saturation=-100` | grey = HSL lightness `(max + min) / 2` (red -> 128), like Photoshop / AE, **not** luma |
| `lightness=100` / `-100` | white / black |

Why not Blender's Hue Saturation Value node: it scales HSV saturation, so `-100` turns pure red white (HSV keeps the max
channel), far from AE. Hue rotation is the same in HSV and HSL; saturation and lightness are not. `fx.hue_rotate` is the W3C
matrix (it changes luma and leaves the colour cube): another effect.

Guesses: positive saturation `1 / (1 - s)` is the usual description of Photoshop's slider (not published); Colorize uses
Rec.709 luma as the lightness. Not covered: per-range channel control (Reds, Yellows, ...; use `CompositorNodeHueCorrect`).

Resolve / Fusion: Resolve colour page Hue (0..100, 50 = none) -> `hue = (Hue - 50) * 3.6`; Sat (0..100, 50 = none, a
multiplier Sat / 50) -> `saturation = Sat * 2 - 100` below 50, `100 * (1 - 50 / Sat)` above 50; Lum Mix has no equivalent.
Fusion Color Corrector Hue (turns) -> `hue = turns * 360`; Saturation (multiplier m) -> `saturation = 100 (m - 1)` for m <= 1,
`100 (1 - 1 / m)` above 1.

## `curves(rgb=None, r=None, g=None, b=None, mix=1, interpolation='smooth')`

After Effects Curves / Resolve Custom Curves / Fusion Color Curves on Blender's RGB Curves node (straight colour).

- Points are `(x, y)` in **0..1** (input, output). Divide 8-bit values by 255. At least two points, distinct x; they are sorted.
  A curve you leave out is the identity.
- `rgb` is the master curve (node curve C), `r` / `g` / `b` the channel curves. Blender 5.3 GPU evaluates `channel(rgb(in))`. The CPU compositor evaluates `rgb(channel(in))`. The original GPU reference maps red 204 to 102, while the same single-node CPU fixture gives 26.
- Outside the first / last point the curve holds the end value (`extend = 'HORIZONTAL'`), output clipped to 0..1.
- `interpolation`: `'smooth'` (Blender Auto handles), `'smooth_clamped'` (Auto Clamped: no overshoot), `'linear'` (Vector
  handles: straight segments, exact).
- `mix` (keyable) is the node's Factor: share of the curved colour. Key `mix`, not the points (points are static data).

**How close to AE's spline.** The curve passes through every point (within 1 code value, tested). Between points Blender's
Auto-handle curve and a natural cubic spline differ by up to 4.5 code values on an S-curve (4 points) and 9.9 on a lopsided
3-point curve `(0, 0), (0.4, 0.6), (1, 1)`. AE's exact spline is not published; expect the same order of difference. For a
pixel-exact AE curve, sample it and use `fx.component_transfer(r=('table', ...))`.

Not covered: AE's alpha curve (use `fx.component_transfer(a=...)`), Resolve's luma-only Y curve and soft clip.

## `film_grain(intensity=1, size=1, softness=0, saturation=0, shadows=1, midtones=1, highlights=1, seed=0, animated=1, blend='add')`

Resolve Film Grain / AE Add Grain / Fusion Film Grain. Grain is a 4D Noise Texture evaluated in the compositor:

- Coordinates: pixel centres / `size`, on a grid turned by 0.61 rad so the samples fall everywhere inside the noise cells (the
  statistics are then the same for every size: stdev changes < 1 % from size 0.5 to 8, measured).
- `W` = scene frame (Compositor **Scene Time** node) + 1000 x seed. Each frame lands on its own lattice layer of the 4D noise, so
  frames are uncorrelated (r = 0.00, measured) and no keys or drivers are needed. `animated=0` uses `W = 1000 x seed`: one held pattern.
- grain = `(n - 0.5) / 0.1109` (unit stdev); `saturation` 0 = one noise for R, G and B, 1 = independent G and B noises.
- straight colour `c = clamp(c + d)`, `d = intensity * GRAIN_STDEV * w(L) * grain`, `GRAIN_STDEV = 0.04` (10 code values at intensity 1,
  a look guess near AE's default), `w(L) = shadows (1 - L)^2 + midtones 2 L (1 - L) + highlights L^2` (`L` = Rec.709 luma). Alpha unchanged.
- `blend` (static) decides how `d` goes onto `c`:

| `blend` | result | pure black / white | mid grey 0.5 |
|---|---|---|---|
| `'add'` (default) | `c + d` | black is lifted (a black layer at intensity 3: mean +12, tested), white clips | full strength |
| `'overlay'` | `c + 2 d min(c, 1 - c)` (the overlay of a grey `0.5 + d`) | unchanged (exactly 0 / 255, tested) | full strength; 0.2 of it at `c = 0.1` |
| `'soft_light'` | `c + 2 d c (1 - c)` | unchanged | half strength (0.50, tested) |
- `softness` = Gaussian sigma (px) on the grain. It is a plain blur, so it also weakens the grain. Measured stdev ratios:

| size | softness | stdev kept |
|---|---|---|
| 1 | 0.7 / 1.5 / 3 | 30 % / 11 % / 6 % |
| 4 | 1 / 3 | 66 % / 17 % |
| 8 | 4 | 32 % |

  Keep softness below about size / 2, or raise `intensity`.

| source | parameter | `film_grain` |
|---|---|---|
| AE Add Grain | Intensity / Size / Softness / Saturation (Color) / Shadows, Midtones, Highlights / Random Seed / Animation Speed 0 | `intensity` / `size` / `softness` / `saturation` / tonal weights / `seed` / `animated=0` |
| Resolve Film Grain | Grain Strength / Grain Size / Softness / Saturation / Shadows, Midtones, Highlights | `intensity` / `size` / `softness` / `saturation` / tonal weights |
| Fusion Film Grain | Strength / Size / Softness / Monochrome / Seed, Lock Seed | `intensity` / `size` / `softness` / `saturation=0` / `seed` / `animated=0` |

Not covered: presets (film stocks), aspect ratio, per-channel size, Animation Speed other than 0 / 1.

## `fractal_noise_layer(name, rect, fractal_type='basic', contrast=100, brightness=0, scale=100, complexity=6, sub_influence=70, sub_scaling=56, evolution=0, offset=None, rotation=0, invert=False, seed=0, colors=None, z=1, ...)`

After Effects Fractal Noise as a layer (a `core.shader_layer`: z, opacity, blend, effects, masks, groups work as usual). The
material holds one node group, `blender2dkits.fractal_noise` (node name `Fractal Noise`), with every parameter as a socket you can
drag in Blender. Inside: a Noise Texture, 4D, fBM, normalised.

| parameter | AE | formula / node |
|---|---|---|
| `fractal_type` | Fractal Type | `'basic'`: `v = 0.5 + (n - 0.5) * 2.75`; `'turbulent'`: `v = clamp(abs(n - 0.5) * 9)` (creases) |
| `invert` | Invert | `v = 1 - v` (before contrast) |
| `contrast`, `brightness` | Contrast, Brightness | `value = clip((v - 0.5) * contrast / 100 + 0.5 + brightness / 100)` (Overflow: Clip) |
| `scale` px | Scale | base cell size in px; AE Scale % x `FRACTAL_PX_PER_SCALE` (1.0, a guess: AE 100 % ~ 100 px) |
| `complexity` 1..16 | Complexity | octaves; Noise Detail = complexity - 1 |
| `sub_influence` % | Sub Influence | Roughness = / 100 |
| `sub_scaling` % | Sub Scaling | Lacunarity = 100 / sub_scaling (56 -> 1.79) |
| `evolution` deg | Evolution | 4D `W = evolution / 360`; key it with `curve='linear'` for steady motion |
| `offset` (x, y) px | Offset Turbulence | noise origin in frame px (default the rect centre); moving it slides the pattern |
| `rotation` deg | Rotation | clockwise about the offset point |
| `seed` | Random Seed | `W += 10 * seed` |
| `colors` (dark, light) | (Colorama / Tint) | `lerp(dark, light, value)`; default black -> white |

`key_fractal_noise(L, evolution=, contrast=, brightness=, scale=, complexity=, sub_influence=, sub_scaling=, offset=(x, y), rotation=, invert=, seed=, opacity=, frame=, curve=None)`
keys the group's sockets (hard cut by default, `curve` = easing of the segment starting there). `readback` reports kind
`'fractal_noise'` and the call parameters as `source`.

Measured (160 x 160, scale 40, complexity 5): basic mean 0.50, stdev 0.17; turbulent mean 0.44. Contrast, brightness, invert,
rotation 90 and offset match their formulas within 1 code value (unclipped pixels); evolution 10 deg per frame changes 5.4..7.4
code values per frame (even), 29 from frame 1 to 9. The offset point maps to a fixed point off the noise lattice
(`_FN_ORIGIN`): at the lattice origin every fBM octave is 0, which drew a straight crease through it.

Look-alike only: the basis is Blender's Perlin noise, not AE's, so feature size, octave mix and motion match, pixels do not.
AE's turbulent type takes abs(noise) per octave; Blender's node has no per-octave absolute value, so turbulent creases come from
the summed field (`FRACTAL_TURB_GAIN`). Not covered: Noise Type Block / Linear (always smooth), Sub Rotation / Sub Offset,
Cycle Evolution, Perspective Offset, Overflow Wrap / Soft Clamp, Scale Width / Height separately.

Fusion Fast Noise: Detail -> `complexity = Detail + 1`; Contrast (1 = none) -> `contrast = 100 * Contrast`; Brightness
(-1..1) -> `brightness = 100 * Brightness`; Scale (relative to the image width) -> `scale = width / (Scale * 10)` px (guess);
Seethe -> `evolution = 360 * Seethe`, Seethe Rate -> key evolution linearly with `360 * rate` per frame; Angle (CCW) ->
`rotation = -Angle`; Gradient (two stops) -> `colors`.

## Tests

`tests/lookfx/run.py` (113 checks): glow vs a true Gaussian of the thresholded picture (max 1.9 code values, every
composite / operation / colour mode; `check.similarity` 99.8 %), nothing below the threshold glows, intensity is linear; hue /
saturation / lightness / colorize vs `colorsys` HSL references (max 0.6); curves hit their points (max 0.75), master-then-channel
order, keyed mix; noise contrast / brightness / invert / rotation / offset formulas, smooth keyed evolution; grain mean (within 1),
stdev 10.2 for intensity 1 (0.4 % off), proportional to intensity, new grain every frame, `animated=0` identical; keyed parameters
equal the static render at the same value; save + reopen in a fresh Blender gives identical frames and `readback` rows.

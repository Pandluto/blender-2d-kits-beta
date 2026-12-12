# blender2dkits.gradefx

Ready-made colour-grading effects of After Effects, Fusion and DaVinci Resolve, built on native Blender nodes. Ten comp-stage
effects for the per-layer stack (`docs/reference/effects_2d/fx.md`).

```python
from blender2dkits import core, fx, gradefx          # importing gradefx registers the effects
# A pale-blue, bright picture: every colour push below goes the same way as the picture (cool), nothing is warmed on top of the
# picture's own colour. Use one or two of these, not the whole list; they are all here to show the call forms.
L = core.image_layer("hero", path, rect, effects=[
    fx.lumetri(exposure=0.1, contrast=10, temperature=-12, vibrance=10),  # AE Lumetri Color (Basic + Creative): temperature < 0 = cooler
    fx.color_balance(shadow_blue=15),                                     # AE Color Balance: shadows only, toward the picture's blue
    fx.color_corrector(midtones_gamma=1.05, master_saturation=1.1),       # Fusion Color Corrector
    fx.hue_curves(saturation=[(0.0, 0.5), (0.33, 0.2), (0.66, 0.5)]),     # Fusion Hue Curves
    fx.unsharp_mask(60, 1.2),                                             # AE Unsharp Mask: amount %, radius px
    fx.halation(0.85, 14, 0.35, color="#7fb4ff")])                        # Resolve Halation: threshold, spread px, strength, tint = the picture's light
fx.of(L)[0].key("exposure", 0.0, 1, curve="ease-out"); fx.of(L)[0].key("exposure", 0.4, 20)

# Four single-purpose AE effects (each one alone is a whole grade; same call forms, same keying):
fx.exposure(0.5, offset=0.0, gamma=1.0)                                   # AE Exposure: stops, linear light
fx.leave_color("#3a7bd5", amount=100, tolerance=20, edge_softness=10)     # AE Leave Color: all but this blue goes grey
fx.change_to_color("#3a7bd5", "#2fb3a0", hue_tolerance=8)                 # AE Change To Color: this blue -> the teal's hue
fx.vibrance(25)                                                           # AE Lumetri Vibrance on its own
```

**What each one changes, and how to match the picture's main colour.**

| effect | what it changes | matching it to the picture |
|---|---|---|
| `lumetri` | tone and colour of the whole layer (`temperature` / `tint` shift every pixel) | `temperature` toward the picture's own cast (negative on a cool / blue picture); keep `tint` 0 unless fixing a green or magenta cast |
| `color_balance` | one range of the tones (shadows, mids, highlights) per channel | push the range toward a colour already in the picture; the default is neutral |
| `color_corrector`, `hue_curves` | colourless unless you set hue / a curve; `hue_curves` changes only the hue range you edit | pick the hue range of the colour in the picture |
| `unsharp_mask` | detail only, no colour | none |
| `halation` | adds a **red-orange** glow (`color=(1, 0.25, 0.06)`) around every pixel above `threshold`, and blurs it by `spread` | **the default red-orange is film's, not yours.** Pass `color` from the picture's light: `"#7fb4ff"` for a blue scene, a pale tone of the highlight on a white one. A bright picture has highlights everywhere, so raise `threshold` (0.85-0.95) and lower `strength` (0.2-0.4), or use `output='halation_only'` and place the glow on its own layer |
| `exposure` | brightness only, no colour shift | none |
| `leave_color` | turns every colour but one grey | `color` = a colour picked from the picture (the default red is only a placeholder) |
| `change_to_color` | the hue (and lightness, saturation) of one colour range | `from_color` picked from the picture; `to_color` a colour that belongs with the rest of the picture |
| `vibrance` | saturation, mostly of dull colours | none (it pushes the picture's own colours) |

`lumetri` and `color_balance` both warm or cool the picture, and `halation` tints the highlights: **if two of them push
the same direction their effects add** (a warm temperature, a red highlight and a red-orange halation make a strong orange cast). Choose one
carrier of the colour change, and let the others be neutral or follow it.

**Separable parts**: `lumetri` is a chain of independent steps (exposure / temperature / tint in linear light, contrast, tones, saturation and
vibrance, faded film, sharpen); a neutral step builds no nodes, so `fx.lumetri(contrast=15)` is only a contrast change. `halation`:
`threshold` / `softness` choose the highlights, `spread` / `strength` the glow, `color` its colour, `output='halation_only'` returns the glow
alone and leaves the picture to you.

| id | replaces | Blender nodes |
|---|---|---|
| `fx.color_balance` | AE Color Balance | Premul Key, Separate / Combine Color (**HSL**), Math |
| `fx.lumetri` | AE Lumetri Color (Basic Correction, part of Creative) | Convert Colorspace, Exposure, Color Balance (**White Point**), Color Correction, Math, Blur |
| `fx.color_corrector` | Fusion Color Corrector, Resolve primaries (lift / gamma / gain) | **Color Correction** (`CompositorNodeColorCorrection`), Separate / Combine Color (HSL) for hue |
| `fx.hue_curves` | Fusion Hue Curves, Resolve Hue vs Hue / Hue vs Sat / Hue vs Lum | **Hue Correct** (`CompositorNodeHueCorrect`) |
| `fx.unsharp_mask` | AE Unsharp Mask, Resolve Sharpen, Fusion Sharpen | Blur (calibrated Gaussian, `blur.gaussian`), Math |
| `fx.halation` | Resolve Halation | Math, Blur (calibrated Gaussian), Separate / Combine Color |
| `fx.exposure` | AE Exposure (Master) | Convert Colorspace, **Exposure**, Math |
| `fx.leave_color` | AE Leave Color | RGB (the colour to leave), Separate Color (**RGB** or **HSL**), Math |
| `fx.change_to_color` | AE Change To Color | RGB (From, To), Separate / Combine Color (**HSL**), Math |
| `fx.vibrance` | AE Lumetri Vibrance (as its own effect) | Separate Color (RGB, **HSL**), Math |

Every numeric parameter is keyable (`fx.of(L)[i].key(param, value, frame, curve=)`). Choices, colours and curve points are
static: change them with `fx.set`. All effects work on sRGB code values of the straight colour, like the rest of the kit (alpha
is untouched unless said), and on layers and groups. Everything is ordinary nodes: open the .blend and tweak them in Blender.
A neutral setting builds no nodes at all (exact identity). A reopened .blend imports `gradefx` by itself once its ids are in
`fx.BUILTIN_PROVIDERS`.

## `color_balance(shadow_red=0, shadow_green=0, shadow_blue=0, midtone_red=0, ..., highlight_blue=0, preserve_luminosity=0)`

After Effects Color Balance (the Photoshop tool). Nine sliders, -100..100, one per range and channel. Adobe does not publish the
formula; this is GIMP's published model of Photoshop's Color Balance, which looks the same.

| step | formula |
|---|---|
| lightness | `L = (max + min) / 2` of the straight colour (Separate Color, HSL) |
| range masks | `u1 = clamp((L - 0.333) / 0.25 + 0.5)`, `u2 = clamp((L - 0.667) / 0.25 + 0.5)`; `w_s = 0.7 (1 - u1)`, `w_m = 0.7 u1 (1 - u2)`, `w_h = 0.7 u2` |
| channel | `c = clamp(c + (shadow_c w_s + midtone_c w_m + highlight_c w_h) / 100)` |
| `preserve_luminosity=1` | the result's HSL lightness is replaced by the original `L` (Combine Color, HSL) |

The masks add up to 0.7 everywhere, so the same value in all three ranges shifts the channel by 0.7 x value / 100. Constants:
`gradefx.BALANCE_MASK = (0.25, 0.333, 0.7)`. Tested against a numpy copy of the model: max error 0.7 code values.

## `lumetri(exposure=0, contrast=0, highlights=0, shadows=0, whites=0, blacks=0, temperature=0, tint=0, saturation=100, vibrance=0, faded_film=0, sharpen=0)`

After Effects Lumetri Color: the Basic Correction panel and Saturation, Vibrance, Faded Film, Sharpen of the Creative panel.
Steps, in this order (each one is skipped while its sliders are neutral):

| step | parameters | nodes and formula |
|---|---|---|
| 1. linear light | `exposure` (stops), `temperature`, `tint` (-100..100) | Convert Colorspace sRGB -> Linear Rec.709; Exposure node (`x 2^exposure`); Color Balance node type **White Point**: input temperature `1e6 / (1e6 / 6500 - temperature x 1.0)` K, input tint `10 + tint x 1.5`, output D65 (6500 K, tint 10); back to sRGB |
| 2. contrast | `contrast` -100..100 | Color Correction node, Master Contrast `1 + contrast / 100 x 0.6` (pivot 0.5) |
| 3. tones | `highlights`, `shadows`, `whites`, `blacks` -100..100 | per channel `x + 6.75 x 0.25 (sh x (1-x)^2 + hi x^2 (1-x)) + 0.2 (wh x^2 + bl (1-x)^2)`, sliders / 100, clamped |
| 4. colour | `saturation` 0..200, `vibrance` -100..100 | `c = luma + (c - luma) f`, `f = max(0, saturation / 100 x (1 + vibrance / 100 x (1 - (max - min))))` |
| 5. faded film | `faded_film` 0..100 | `c += faded_film / 100 x 0.2 x (1 - c)^2` (lifts the blacks) |
| 6. sharpen | `sharpen` 0..100 | `unsharp_mask` with amount `sharpen` %, sigma 1 px |

Exposure is exact (tested against the sRGB formulas: 0.6 code values). Everything else is a **look guess**: Adobe does not
publish the shape of its tone curves, its temperature scale or vibrance. The factors are module constants, so a person who
measures Lumetri can set them once: `LUMETRI_CONTRAST_K` 0.6, `LUMETRI_TONE_K` 0.25 (peak shift of highlights / shadows at
100), `LUMETRI_ENDS_K` 0.2 (whites / blacks), `LUMETRI_MIRED_PER_UNIT` 1.0, `LUMETRI_TINT_PER_UNIT` 1.5, `LUMETRI_FADE_K` 0.2,
`LUMETRI_SHARPEN_SIGMA` 1.0. Measured on mid greys: temperature +50 -> R +10, B -18 code values; tint +50 -> G -7.

Highlights and shadows are bumps that keep black and white in place (peaks at 2/3 and 1/3); whites and blacks move the ends.
Positive temperature warms, positive tint goes magenta (as in Lumetri).

Not covered: Input LUT, Creative Look, Adjustments wheels (use `color_corrector`), Curves (use `fx.curves`, `hue_curves`), HSL
Secondary, Vignette (use `fx.vignette`), Auto / Tone mapping.

## `color_corrector(master_gain=1, master_lift=0, master_gamma=1, master_contrast=1, master_saturation=1, master_brightness=0, shadows_..., midtones_..., highlights_..., shadows_end=0.2, highlights_start=0.7, hue=0, blend=1)`

Fusion Color Corrector (Correction tab) on ONE Blender Color Correction node. Four groups, each with six controls:
`master_`, `shadows_`, `midtones_`, `highlights_` + `gain`, `lift`, `gamma`, `contrast`, `saturation`, `brightness`.

| Fusion | parameter | node socket |
|---|---|---|
| Gain | `<r>_gain` | `<R> Gain = gain x (1 - lift)` |
| Lift | `<r>_lift` -1..1 | Fusion lift is `c (1 - lift) + lift` (black rises, white stays): the `(1 - lift)` goes into Gain, `lift` into Offset |
| Brightness | `<r>_brightness` | added to Offset |
| Gamma | `<r>_gamma` | `<R> Gamma`: `c^(1 / gamma)`, > 1 brightens |
| Contrast | `<r>_contrast` | `<R> Contrast`: `0.5 + (c - 0.5) x contrast` |
| Saturation | `<r>_saturation` | `<R> Saturation`: `luma + (c - luma) x saturation` (Rec.709) |
| Ranges | `shadows_end`, `highlights_start` | Midtones Start / Midtones End |
| Hue (turns) | `hue` = turns x 360, degrees | after the node: HSL hue rotation |
| Blend | `blend` | node Mask (with hue: a final lerp to the original) |

What the node does (tested against a numpy copy of it: 0.6 code values): `level = (R + G + B) / 3`; the shadows / midtones /
highlights weights are 1 / 0 with linear hand-overs 0.2 wide centred on Midtones Start and End; each control is the weighted
range value, then times the master value (Offset: plus). Then `c = luma + sat (c - luma)`, `c = 0.5 + (c - 0.5) contrast`,
`c = (c gain + offset)^(1 / gamma)`, `out = lerp(in, c, blend)`, clamped to 0..1.

Not covered: per-channel (R / G / B) gain wheels (use `color_balance` or stack `fx.levels`), Fusion's spline-shaped ranges (here
fixed linear hand-overs), Histogram match, Suppress.

## `hue_curves(hue=None, saturation=None, luminance=None, mix=1, interpolation='smooth')`

Fusion Hue Curves / Resolve Hue vs Hue, Hue vs Sat, Hue vs Lum on Blender's Hue Correct node (HSV, straight colour).

- Points are `(hue, y)`, both 0..1. Hue in turns: 0 red, 1/3 green, 2/3 blue (degrees / 360).
- `y = 0.5` is "unchanged". Hue curve: `H += y - 0.5` (a shift of `d` degrees is `y = 0.5 + d / 360`). Saturation curve:
  `S *= 2 y`. Luminance curve: `V *= 2 y` (HSV value). A curve you leave out is flat (no change).
- The curve wraps: when there is no point at hue 0 / 1, one is added with the value on the straight line from the last point
  to the first point + 1, so red does not jump.
- `interpolation`: `'smooth'` (Auto handles) or `'linear'` (straight segments).
- `mix` (keyable) is the node's Factor. Key `mix`, not the points (points are static data).

Tested: a flat hue curve at `0.5 + 60 / 360` turns the hue ramp by exactly 60 degrees; a saturation dip at green halves green's
saturation and leaves red alone. Not covered: Fusion's R / G / B and Suppress curves, Resolve's Lum vs Sat / Sat vs Sat.

## `unsharp_mask(amount=50, radius=1, threshold=0)`

After Effects Unsharp Mask. On premultiplied R, G, B (alpha unchanged):

`d = c - gaussian(c, sigma)`, `sigma = radius x UNSHARP_SIGMA_PER_RADIUS` (1.0), `out = clamp(c + amount / 100 x d, 0, alpha)` where
`|d| > threshold / 255` (per channel, hard gate), else `c`.

| parameter | AE | unit |
|---|---|---|
| `amount` | Amount | percent (AE default 50) |
| `radius` | Radius | px; sigma = radius x 1.0 (**a guess**: Photoshop's Radius is usually read as sigma; AE does not say) |
| `threshold` | Threshold | 8-bit levels 0..255 |

Tested against numpy with a true Gaussian: 1.1 code values. Resolve Sharpen / Fusion Sharpen: use the same call (Amount ->
`amount`, Radius / Size -> `radius`).

## `halation(threshold=0.7, spread=20, strength=0.6, softness=0.1, color=(1, 0.25, 0.06), mode='screen', output='composite')`

Resolve Halation: in film, bright light scatters back through the base and exposes the red layer again, so highlights get a
red-orange glow that shows on the dark side of an edge.

| step | formula |
|---|---|
| highlights | `m = clamp((L - threshold) / softness)`, `L` = Rec.709 luma of the straight colour |
| scatter | `h = gaussian(m x alpha, sigma = spread)` (calibrated Gaussian) |
| tint | `gA = clamp(h x strength x color.a)`, glow = `(gA x color.rgb, gA)` |
| composite | `'screen'`: `o + g - o g` on premultiplied RGBA; `'add'`: `clamp(o + g)` |
| `output` | `'composite'` (default): the table above. `'halation_only'`: the glow `(gA x color.rgb, gA)` alone, premultiplied, on transparent: the picture is dropped, so grade or mask the glow, or put it on a `screen` layer over any picture (`screen(original, halation_only)` equals the composite). Static |

| Resolve | `halation` |
|---|---|
| Threshold / Highlights | `threshold`, `softness` |
| Spread / Size | `spread` (sigma px; Resolve's unit is not published: by eye) |
| Strength / Amount | `strength` |
| Hue / Tint | `color` (static) |

Tested against numpy: 0.8 code values; `output='halation_only'` against the numpy glow (max error 0.9 code value) and
`screen(original, halation_only)` against the composite (equal). Not covered: Resolve's per-channel spread.

The default colour is red-orange; on a cool or pale picture it reads as a foreign warm glow. Choose `color` from the picture's
main colour (`color="#7fb4ff"` on a blue scene) and keep the colour of the picture's other warm / cool pushes in the same family.
On a bright picture with highlights everywhere, the glow forms around all of them: raise `threshold`.

## `exposure(exposure=0, offset=0, gamma=1, bypass_linear=0)`

After Effects Exposure with Channels set to Master. The kit's layers are sRGB code values, so the effect first goes to linear
light (as AE does), with the same nodes as `lumetri`'s exposure: `fx.exposure(1)` and `fx.lumetri(exposure=1)` render the
same pixels.

| step | formula | nodes |
|---|---|---|
| to linear | `x = srgb_decode(c)` (straight colour) | Convert Colorspace sRGB -> Linear Rec.709 |
| exposure | `x = x * 2^exposure` | Exposure |
| offset | `x = max(x + offset, 0)` | Math |
| gamma correction | `x = x ^ (1 / gamma)` (> 1 brightens the midtones) | Math (Power) |
| back | `c = clamp(srgb_encode(x))`, alpha unchanged | Convert Colorspace Linear Rec.709 -> sRGB |

| parameter | AE | unit |
|---|---|---|
| `exposure` | Exposure | stops, -20..20 |
| `offset` | Offset | added in linear light, -1..1: lifts (or crushes) the shadows most, the highlights least |
| `gamma` | Gamma Correction | 0.01..10, 1 = unchanged |
| `bypass_linear` | Bypass Linear Light Conversion | 0 / 1, static: 1 runs the same three steps on the code values |

The order exposure -> offset -> gamma and the direction of gamma (> 1 brightens) are **estimates** (Adobe describes the three
controls, not the formula). Tested against the sRGB formulas: 0.6 code values; offset +0.02 lifts dark greys by about 21 code
values and bright greys by about 3. Not covered: Channels = Individual Channels (separate R / G / B values).

## `leave_color(color='#ff0000', amount=100, tolerance=15, edge_softness=0, match='rgb')`

After Effects Leave Color: every colour except the one to leave goes towards grey. `color` is static (change it with `fx.set`;
in the node tree it is the RGB node "Color To Leave"); the other three numbers are keyable.

| step | formula |
|---|---|
| distance, `match='rgb'` | `d = length(c - color) / sqrt(3)` (Euclidean in R, G, B on the code values; 0 = same colour, 1 = black vs white) |
| distance, `match='hue'` | `d = 2 x circular distance of the HSL hues in turns` (0 = same hue, 1 = opposite); lightness and saturation are ignored |
| keep | `keep = clamp((t + s - d) / max(s, 1e-6))`, `t = tolerance / 100`, `s = edge_softness / 100` |
| decolour | `f = amount / 100 x (1 - keep)`; `out = c + (luma - c) f`, `luma = .2126 R + .7152 G + .0722 B` (code values) |

So colours within the tolerance are kept, colours beyond `tolerance + edge_softness` get the full `amount`, with a linear ramp
in between; `tolerance=100` keeps every colour, `edge_softness=0` is a hard edge. `match` accepts AE's labels too
(`'Using RGB'`, `'Using Hue'`). AE starts the effect at Amount to Decolor 0 %; here the default is 100 % because calling the
effect means you want it (key `amount` from 0 to fade the colour out).

**Estimates**: the distance measures, the way tolerance and edge softness combine, and the grey (Rec.709 luma) are ours; Adobe
does not publish them. Tested against numpy: 0.8 code values; the kept colour's own pixels are untouched (0.0) and with
`amount=100, edge_softness=0` every hue beyond the tolerance comes out with R = G = B.

## `change_to_color(from_color='#ff0000', to_color='#0000ff', change='hue', change_by='setting', hue_tolerance=5, lightness_tolerance=50, saturation_tolerance=50, softness=50, view_matte=0)`

After Effects Change To Color, on HSL (Separate / Combine Color in HSL mode, straight colour). The colours are static (RGB
nodes "From" and "To"); tolerances and softness are keyable.

| step | formula |
|---|---|
| HSL | pixel `(h, s, l)`, From `(hf, sf, lf)`, To `(ht, st, lt)`; hue in turns 0..1 |
| how far | `e = max(dh / th, abs(l - lf) / tl, abs(s - sf) / ts)`: `dh` = circular hue distance in turns (0..0.5), `th, tl, ts` = the three tolerances / 100 (hue tolerance 5 % = 18 degrees each way) |
| matte | `w = clamp((1 + k - e) / k)`, `k = softness / 100`: full change inside all three tolerances, none beyond `1 + k` times them |
| `change_by='setting'` | `h += w wrap(ht - h)`, `l += w (lt - l)`, `s += w (st - s)`: matched pixels take the To values |
| `change_by='transforming'` | `h += w wrap(ht - hf)`, `l += w (lt - lf)`, `s += w (st - sf)`: shifted by To - From, the pixel keeps its own variation |
| result | only the channels named by `change`; `wrap` takes the short way round the hue circle (-0.5..0.5), hue mod 1, `l` and `s` clamped; alpha unchanged |

`change` (static): `'hue'`, `'hue_lightness'`, `'hue_lightness_saturation'`, `'hue_saturation'` (AE's menu: Hue, Hue &
Lightness, Hue Lightness & Saturation, Hue & Saturation; the AE labels are accepted) and `'saturation'` (saturation only, a kit
extra). `change_by` (static): `'setting'` (Setting To Color) or `'transforming'` (Transforming To Color). `view_matte=1`
(static, View Correction Matte) returns the matte `w` as grey (white = changed most) instead of the picture: use it to tune the
tolerances.

With `change='hue'` and `'setting'` the shading of the matched area stays (lightness and saturation kept); `'hue_lightness'`
with `'setting'` flattens it to the To colour's lightness, so prefer `'transforming'` when you also change lightness.

**Estimates**: the matte (largest of the three normalised distances, linear softness ramp beyond the tolerance box) and the
meaning of the percentages are ours; Adobe does not publish them. Tested against numpy for every `change` value and both
`change_by` values: 1.4 code values (inside a steep matte ramp the layer's tiny input deviations are amplified); pixels beyond
`tolerance x (1 + softness)` are untouched.

## `vibrance(vibrance=0)`

The Vibrance slider of After Effects Lumetri Color as its own effect: saturation goes up (or down) more where a colour is dull,
less where it is already saturated, and less around skin hues.

| step | formula |
|---|---|
| dullness | `spread = max(R, G, B) - min(R, G, B)` (straight colour, code values) |
| skin | `u = clamp(1 - abs(h - 25 deg) / 30 deg)` (circular HSL hue distance), `skin = u^2 (3 - 2u)` |
| factor | `f = max(0, 1 + vibrance / 100 x (1 - spread) x (1 - 0.7 skin))` |
| colour | `c = luma + (c - luma) f`, clamped; `luma` Rec.709 on the code values; alpha unchanged |

`vibrance` is -100..100 and keyable. At +80 (measured): a dull blue's spread x 1.63, a vivid blue x 1.15, a skin tone x 1.16
against x 1.51 for a blue of the same spread.

`lumetri(vibrance=)` uses the same formula **without** the skin term (`f` there also includes Lumetri's Saturation). The skin
constants are **look guesses**, module constants a person can change: `VIBRANCE_SKIN_HUE` 25 (degrees), `VIBRANCE_SKIN_WIDTH`
30 (degrees), `VIBRANCE_SKIN_PROTECT` 0.7 (0 turns skin protection off). Tested against numpy: 0.6 code values.

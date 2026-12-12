> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.stylefx

Ready-made stylize, matte, layer-style, distortion and depth-of-field effects for the effect stack (`docs/reference/effects_2d/fx.md`). Each one is a
`comp` stage effect built from native compositor nodes, so a person can open the .blend and tweak it in Blender's node editor.
They turn these `translate_data.py` rows into one-line kit calls: AE Find Edges, Roughen Edges, Simple Choker, Bevel Alpha,
Inner Shadow, Twirl, Offset, Camera Lens Blur, Motion Tile, CC Kaleida, Emboss, and Resolve Tilt-Shift Blur, Lens Blur, Edge Detect.

```python
from blender2dkits import core, fx, stylefx          # importing stylefx registers the effects
# a logo (a layer with its own alpha) keeps its shape; the colours below come from a pale-blue picture
L = core.image_layer("logo", path, rect, effects=[fx.simple_choker(2),
                                                  fx.bevel_alpha(3, -60, color="#ffffff", intensity=0.3, shadow_color="#2a5d9f"),
                                                  fx.inner_shadow(5, 120, 8, color="#17406f", opacity=40)])
fx.add(L, fx.twirl(angle=0, radius=300))
h = fx.of(L)[3]
h.key("angle", 0, 1, curve="ease-in-out"); h.key("angle", 180, 30)
```

| id | replaces | native nodes |
|---|---|---|
| `find_edges` | AE Find Edges; Resolve Edge Detect | Premul Key, Filter (Sobel / Prewitt / Kirsch / Laplace), Math |
| `roughen_edges` | AE Roughen Edges (Cut) | Dilate/Erode (Distance), Noise Texture (4D), Displace, Blur |
| `simple_choker` | AE Simple Choker; the choke of Matte Choker | Dilate/Erode (Distance) |
| `bevel_alpha` | AE Bevel Alpha | Blur (calibrated Gaussian), Translate, Math |
| `inner_shadow` | AE / Photoshop Inner Shadow layer style (Inner Glow approx.) | Translate, Dilate/Erode (Distance), Blur, Math |
| `twirl` | AE Twirl | Image Coordinates, Math, Map UV |
| `offset` | AE Offset | Translate (Extension Repeat), Math |
| `lens_blur` | AE Camera Lens Blur; Resolve Lens Blur | Bokeh Image, Bokeh Blur |
| `tilt_shift` | Resolve Tilt-Shift Blur | Image Coordinates, Math, Bokeh Blur (variable size) |
| `scanlines` | Periodic CRT-style raster modulation | Image Coordinates, Math -> RGB multiplier (`blender2dkits.scanlines`) |
| `edge_hollow` | Sobel ink outline with interior cutout | Sobel Filter, Blur, Interior Lift (`blender2dkits.edge_hollow`) |
| `ionization` | Optical relief emboss, stroke hollow & flash cut | Liquid/Scan Warp, 2-Scale Gate, Bevel + Prism (`blender2dkits.ionization`) |
| `photomosh` | 4-layer translucent prism, smear & echo stack | Liquid/Scan Warp, Gradient Refract, 3-Tap Prism + Ghost (`blender2dkits.photomosh`) |
| `motion_tile` | AE Motion Tile | Image Coordinates, Math (Fract / Ping-Pong), Map UV |
| `kaleida` | AE CC Kaleida (look-alike symmetry modes) | Image Coordinates, Math (Round / Ping-Pong / Arctan2), Map UV |
| `emboss` | AE Emboss | Translate x 2 (bilinear), Math |

## What each effect changes, and matching it to the picture

Most of these effects only move or hollow pixels. The ones that **add or choose a colour** are listed here; every default colour
below is the source shot's (neutral black / white, warm amber, cool cyan), not yours. Pass the picture's own colours.

| effect | what it changes | colour parameters (default) | on a bright, cool (pale blue) picture |
|---|---|---|---|
| `find_edges` | replaces the picture by lines | `line_color` / `paper_color` (default: the picture's per-channel edge, black on white) | `line_color="#1f4f8a", paper_color="#eaf4ff"`, or `paper_color="#ffffff00"` for lines only |
| `bevel_alpha` | adds a highlight and a shade along the alpha edge | `color` highlight (white), `shadow_color` (black) | highlight `#ffffff`, `shadow_color="#2a5d9f"` so the shade is a deep blue, not grey-black |
| `scanlines` | lightens or darkens periodic stripes | `mode` (`'darken'`), `color` (black / white by mode) | `mode="darken", color="#2a5d9f", depth=0.15`; `mode="lighten"` with `color="#ffffff"` on a dark picture |
| `edge_hollow` | lifts dark interiors toward paper and inks the edges | `hollow_color` (0.95 grey), `outline_color` (near black), `dark_level` (0.50) | `hollow_color="#eaf4ff", outline_color="#17406f"` |
| `ionization` | recolours the stroke edges with a warm and a cool halo, lifts hollowed strokes to near white | `warm_color` (amber `#ff851a`), `cool_color` (cyan `#26bfff`), `lift_level` (0.96), `shadow_level` (0.03) | `warm_color="#9fd0ff", cool_color="#2a5d9f"` (both blue family), or lower `chroma_shift`; `lift_level` near the paper's luma |
| `photomosh` | the same, as a four-layer prism with smear and echo | `warm_color` (`#ff7510`), `cool_color` (`#1fbdff`), `lift_level` (0.82), `shadow_level` (0.04) | as `ionization`; the warm halo is the part that looks foreign on a blue picture |
| `emboss` | replaces the colour by a grey relief (50 % grey where flat) | none: the relief is always grey | `blend=40` to `60` keeps the picture's own colours under the relief |

The matching rule: take the picture's main colour, use it (or a lighter / darker step of it) for the new colour, and keep the neutral
ends (`black`, `white`) where the picture itself has them. The effects do not read the picture's colours.

**Separable sub-effects** (each of these can be used alone by setting the rest to 0 / neutral; a neutral setting builds no nodes):

- `ionization`: warp = `wobble` + `scan_shear`; hollow = `hollow` (+ `lift_level`, `ink_threshold`); relief = `relief` (+ `shadow_level`); prism = `chroma_shift` (+ `warm_color`, `cool_color`); echo = `smear`; flash = `flash_invert`. `intensity` scales all of them, `mix` blends the result.
- `photomosh`: layer (a) glass = `glass_translucent`; (b) relief = `relief` and prism = `chroma_shift`; (c) smear = `smear`, ghost = `ghost_mix`; (d) wobble = `wobble` and `scan_shear`. The chromatic dispersion alone is `intensity=1` with `glass_translucent=0, relief=0, wobble=0, scan_shear=0, smear=0, ghost_mix=0` and a `chroma_shift`.
- `edge_hollow`: the outline (`outline_mix`, `outline_color`, `stroke_width`), the interior lift (`hollow`, `hollow_color`, `dark_level`) and the colour fringe (`chroma_split`) are independent (`hollow=0` = outline only, `outline_mix=0` = lift only).
- `bevel_alpha`: highlight (`color`) and shade (`shadow_color`) share one lighting model; set `shadow_color` to the paper's colour to see only the highlight.
- `scanlines`: stripe shape (`waveform`, `period_px`, `angle`, `phase`) and strength (`depth`, `mix`) and colour (`mode`, `color`) are independent.

## `scale`: pixel constants that follow the frame size

The tuned px values (stroke widths, wave periods, shear bands, blur sigmas, chroma spans) assume about a 1920 px wide frame. `scale`
(on `scanlines`, `edge_hollow`, `ionization`, `photomosh`) multiplies **all** of them (parameters and built-in constants). `scale=1.0` (default) is
exactly the old behaviour; `scale='auto'` (or `None`) is `max(W, H) / 1920` of the current scene when the effect is made (stored as a
number, so build the effect after `core.new_scene`); a number is used as is. `stylefx.resolve_scale(scale, w=None, h=None)` returns it, and
`stylefx.SCALE_REF_PX = 1920.0` is the reference width. (`tracefx` has its own `resolve_scale` with a different reference; the two are
not the same number.) Tested: `ionization` / `photomosh` with `scale=2` on a 2x frame match the 1x render (mean error 1.7 / 0.5 code values,
against 11.7 / 11.5 without it). `scale` is not on `roughen_edges`, `bevel_alpha`, `inner_shadow`, `find_edges`.

Conventions, as in `docs/reference/effects_2d/distortfx.md`:

- Positions are frame px: origin at the top left, x right, y **down**. Angles are degrees.
- AE percentages stay AE numbers, 0..100 (`blend`, `choke`, `opacity`, `roundness`, `scale`).
- Every number is keyable (`fx.of(L)[i].key(param, value, frame, curve=)`). Static: the mode switches (`invert`, `kernel`,
  `blend_mode`, `blades`, `map_invert`, `mirror_edges`, `horizontal_phase_shift`, `mirroring`, `edge`), the `box` of
  `motion_tile`, colours and the blur `map`. Change those with `fx.set`.
- Mode switches are stored as whole numbers; the `fx.<id>(...)` call also takes their names.
- Defaults that depend on the frame (a centre, a radius, a band size) are filled in from the current scene's size when the effect is
  made, and stored as plain numbers.
- A static value that switches the effect off (border 0, choke 0, thickness 0, opacity 0, angle 0, shift 0, radius 0, max_blur 0,
  emboss blend 100, a `motion_tile` whose one tile is the whole frame) builds no nodes: the layer is untouched.
- The effects work on the premultiplied layer pass. Matte effects change only the alpha (the colour stays the straight colour).

### The canvas of a comp-stage effect: the frame

A comp-stage effect receives the layer's own render pass **at the size of the frame**: the layer drawn where it sits, transparent
everywhere else. So an effect can draw anywhere inside the frame, also outside the layer's rectangle (tested: `motion_tile` with
output 200 % on a 128 x 80 layer fills the whole 256 x 160 frame). Two limits follow from it:

- Nothing is drawn outside the frame, and the effect only sees the part of the layer that is inside the frame. A layer that hangs
  over the frame edge is cut there before the effect runs.
- Moving a layer with its position keys happens before the effect (the plane is rendered where it is), so the effect never sees
  the part that moved out of the frame.

When you need a canvas larger than the frame (AE: a tiled layer with output 300 % that is then moved by its Position), build it
in a precomp rendered at the larger size and move the precomp layer (tested, see `motion_tile` below):

```python
from blender2dkits import comp, core, fx, stylefx
W, H = 1920, 1080

def build(sc):                                   # the precomp's own frame is 3W x H; the picture sits in the middle third
    core.image_layer("bg", path, (W, 0, W, H), effects=[fx.motion_tile(output_width=300, box=(W, 0, W, H))])

P = comp.precomp("tiled", build, rect=(-W, 0, 3 * W, H), mode="render")    # size defaults to the rect's size
core.key_position(P, -W, 0, 1, curve="ease-in"); core.key_position(P, -W + 1600, 0, 12)
```

For a slide or whip pan inside the frame you do not need this: key `motion_tile`'s `center_x` / `center_y` (the tiles slide and
wrap, no edge ever shows) and put `fx.directional_blur` after it for the smear.

## Node facts these effects rely on (measured, Blender 5.3.0)

| node | fact |
|---|---|
| Filter (Sobel, Prewitt, Kirsch) | unnormalised kernel response per channel: a ramp of slope `s` (per px) gives `8 s` (Sobel), `6 s` (Prewitt), about `22 s` (Kirsch). A hard step of 1 saturates (> 1). Laplace gives about 0.53 on a step. |
| Dilate/Erode, 'Distance' | grey-scale morphology over a disc: a soft ramp moves by `Size` px without changing shape. `Size > 0` dilates, `< 0` erodes. Whole px (an int socket; a linked float is truncated). 'Steps' is the square version. |
| Bokeh Blur | `Size` = kernel radius in px (Size 10 spreads a dot over 21-22 px). A **linked** per-pixel `Size` gives a true variable-size blur. The `Mask` input is not a size factor: any value above 0 blurs fully, 0 keeps the pixel. |
| Translate, Extension 'Repeat' | wraps the content around the frame, also after resampling onto the frame grid. |

## `find_edges(invert=False, blend=0, kernel='sobel', line_color=None, paper_color=None)`

AE Find Edges. The Filter node runs on the straight colour, per channel; `e` is its raw response.

| parameter | AE | meaning |
|---|---|---|
| `invert` | Invert | 0 (AE default): `out = 1 - e`, dark coloured lines on white. 1: `out = e`, bright lines on black |
| `blend` % | Blend With Original | `lerp(out, original, blend / 100)` |
| `kernel` | (none) | 0 `'sobel'` (default), 1 `'prewitt'`, 2 `'kirsch'`, 3 `'laplace'` |
| `line_color`, `paper_color` | (none) | static colours (CSS sRGB, alpha allowed). With either one given the line strength is `e = max(e_r, e_g, e_b)` (clamped 0..1) and `out = lerp(paper, line, e)`, alpha `a * lerp(paper.a, line.a, e)`; a missing one defaults to black on white (`invert=0`) or white on black (`invert=1`). `paper_color="#ffffff00"` gives lines on transparent, so the effect can sit on a layer over the picture. With neither given the per-channel result above is unchanged |

`out` is clamped to 0..1. Alpha is unchanged. Resolve Edge Detect = `find_edges(invert=True, kernel='sobel' | 'prewitt' | 'kirsch')`.
AE's own line strength is not public; Sobel's raw response is close in look (hard edges give full-contrast lines). The default
lines are coloured by the picture (per channel); use `line_color` for one ink, `blend` < 100 to keep the picture under it.

## `roughen_edges(border=8, sharpness=1, scale=100, complexity=2, evolution=0, influence=1, offset=(0, 0))`

AE Roughen Edges, Edge Type Cut. The edge is eaten into with fractal detail; the colour is untouched.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `border` | px | Border | how far the rough edge reaches into the layer. 0 = off |
| `sharpness` | | Edge Sharpness | the roughened alpha is blurred with sigma = `ROUGH_SOFT_PX / sharpness` (0.6 px at 1) |
| `scale` | % | Scale | noise cell = `scale * ROUGH_PX_PER_SCALE` px (100 % = 40 px) |
| `complexity` | | Complexity | noise octaves: `Detail = complexity - 1` |
| `evolution` | deg | Evolution | 4th noise coordinate `W = evolution / 360`. Key it to animate |
| `influence` | | Fractal Influence | Noise Texture `Roughness = 0.5 * influence` (fine detail) |
| `offset_x`, `offset_y` | px | Offset (Turbulence) | shifts the noise field |

How it is built: erode the alpha by `round(border / 2)` px (Dilate/Erode Distance); displace that alpha by two decorrelated fBM
noises (as `turbulent_displace`: `d = clamp((n - 0.5) * TURB_GAIN, -1, 1) * border / 2`, Displace node); blur it; take the minimum
with the original alpha. So the new edge lies between 0 and `border` px inside the old one, the interior stays opaque and nothing
grows outside (tested). **Guessed constants:** `ROUGH_PX_PER_SCALE = 0.4`, `ROUGH_SOFT_PX = 0.6`. Not supported: the Rusty / Spiky
edge types and Edge Color, Stretch Width or Height. The edge is a displaced line, so it has no detached islands like AE's.

## `simple_choker(choke=0)`

AE Simple Choker. `choke` px: > 0 shrinks the matte, < 0 grows it.

The alpha goes through Dilate/Erode 'Distance' (grey-scale min / max over a disc), so a soft edge moves and keeps its shape.
A fractional choke mixes the `floor(choke)` and `floor(choke) + 1` results: the edge moves smoothly when `choke` is keyed. When the
matte grows, the new rim takes the colour of the nearest opaque pixels (the premultiplied colour dilated the same way, divided by
the dilated alpha). Tested: choke 3 / -3 move the edges by exactly 3 px; 1.5 half-covers the edge pixel. Matte Choker's Gray Level
Softness is not modelled (put `fx.blur` on a group, or use `roughen_edges` sharpness).

## `bevel_alpha(thickness=2, angle=-60, color='white', intensity=0.4, shadow_color='black')`

AE Bevel Alpha. A lit, raised edge along the alpha.

| parameter | AE | meaning |
|---|---|---|
| `thickness` px | Edge Thickness | Gaussian sigma of the alpha = `thickness * BEVEL_SIGMA_PER_PX` (1.0, **a guess**) |
| `angle` deg | Light Angle | where the light comes from, clockwise from up (-60 = upper left, AE default) |
| `color` | Light Color | colour of the highlights (static) |
| `intensity` 0..1 | Light Intensity | 0 = off |
| `shadow_color` | (none) | colour of the shaded side (static, default black = the old `c * (1 - k)`). Another colour `S`: `c * (1 - k) + S * k` (the shade lerps toward `S`) |

Formula: `b` = blurred alpha; `l = (sin angle, -cos angle)` points to the light; `s = (b(p - sigma l) - b(p + sigma l)) / 0.6827`
(1 on a straight edge facing the light, -1 facing away). Highlight `h = clamp(s * intensity)` lerps the colour toward the light colour;
shadow `k = clamp(-s * intensity)` darkens it (`c * (1 - k)`). Alpha unchanged. Matches the numpy version within 0.7 code values.

## `inner_shadow(distance=5, angle=120, size=5, choke=0, color='black', opacity=75, blend_mode='multiply')`

Layer Style Inner Shadow (AE, Photoshop). Defaults are AE's.

| parameter | meaning |
|---|---|
| `distance` px | offset of the shadow, away from the light |
| `angle` deg | light angle, counter-clockwise from +x (120 = upper left). Offset = `(-cos a, +sin a) * distance` on screen |
| `size` px | softness: Gaussian sigma = `size * (1 - choke / 100) * INNER_SIGMA_PER_SIZE` (0.5, **a guess**) |
| `choke` % | part of `size` that is a solid spread (`round(choke / 100 * size)` px, Dilate/Erode Distance) instead of blur |
| `color` | shadow colour (static); its alpha scales the opacity |
| `opacity` % | 0 = off |
| `blend_mode` | 0 `'normal'`, 1 `'multiply'` (default), 2 `'screen'` |

Formula: `m = 1 - alpha`, moved, spread, blurred; `k = clamp(m * opacity / 100 * color.a)`. The colour inside the alpha becomes
normal `lerp(c, colour, k)`, multiply `c * lerp(1, colour, k)`, screen `c + k colour (1 - c)`. Alpha unchanged. AE Inner Glow is close
to `inner_shadow(0, 0, size, color=light, blend_mode='screen')`. Global Light, Contour and Noise are not modelled.

## `twirl(angle=50, radius=0.3 * max(W, H), center=frame centre)`

AE Twirl, a Map UV warp. `r = |p - c|`, `f = max(0, 1 - r / radius)^2`, `phi = angle * f`. The pixel at p shows the source at
`c + R(-phi)(p - c)`: the content turns clockwise by `phi`, most at the centre, none beyond `radius`. AE's Twirl Radius is a
percentage: `radius px = % / 100 * max(layer W, H)`. The `(1 - r / R)^2` falloff is **a guess** for AE. Bilinear, transparent outside
the frame. Tested against the formula within 0.62 px of sampling position, also with a keyed angle.

## `offset(shift=(0, 0), blend=0)` or `offset(center_to=(x, y), blend=0)`

AE Offset. The picture moves by `(shift_x, shift_y)` px and wraps around (Translate, Extension Repeat; fractions are bilinear),
then `lerp(shifted, original, blend / 100)`. `center_to` is AE's Shift Center To: `shift = point - frame centre`. The wrap period is
the frame, not the layer rect (AE wraps at the layer size).

## `lens_blur(radius=5, blades=6, rotation=0, roundness=0, map=None, map_invert=False)`

AE Camera Lens Blur, Resolve Lens Blur. Native Bokeh Blur with a Bokeh Image iris.

| parameter | AE | node input |
|---|---|---|
| `radius` px | Blur Radius | Bokeh Blur `Size` (kernel radius, measured) |
| `blades` | Iris Shape (Triangle 3 ... Decagon 10) | Bokeh Image `Flaps` (static) |
| `rotation` deg | Iris Rotation | Bokeh Image `Angle` |
| `roundness` % | Iris Roundness | Bokeh Image `Roundness` (100 = a disc) |
| `map` | Blur Map layer | an image name, PNG path or numpy array (as `fx.displace`); per-pixel `Size = radius * luma(map)` |
| `map_invert` | Invert Blur Map | `radius * (1 - luma)` |

Not modelled: Specular Brightness / Threshold (highlight bloom, the visible difference on bright points; boost highlights before
the blur yourself), Diffraction Fringe, Blur Focal Distance (make the map with the focal plane at 0). For a layer as the blur map,
render it to a PNG first.

## `tilt_shift(center=frame centre, angle=0, size=H / 5, falloff=H / 4, max_blur=12, blades=8, roundness=100)`

Resolve Tilt-Shift Blur. A sharp band through `center` at `angle` (clockwise from horizontal); blur grows on both sides.

`d = (p - c) . (-sin a, cos a)` is the distance to the focus line; `t = clamp((|d| - size / 2) / falloff)`; the per-pixel blur radius
`max_blur * t` is linked into the `Size` of one Bokeh Blur node (a true variable-size blur). Inside the band the picture is untouched
(tested: max diff 0). The linear falloff is a look guess; Resolve's own falloff curve is not public. `blades` / `roundness` shape the
bokeh (default a disc).

## `motion_tile(center=None, tile_width=100, tile_height=100, output_width=100, output_height=100, mirror_edges=False, phase=0, horizontal_phase_shift=False, box=None)`

AE Motion Tile, as one Map UV warp: the layer is shrunk into a tile, the tile is repeated (or mirrored) in both directions, and the
result is drawn over an output area. Used for seamless backgrounds and, with a keyed centre, for slides and whip pans.

```python
from blender2dkits import core, fx, stylefx
sc = core.new_scene("tiles", 1, 24, width=1920, height=1080)
L = core.image_layer("bg", path, (0, 0, 1920, 1080), effects=[fx.motion_tile(tile_width=25, tile_height=25, mirror_edges=True)])
h = fx.of(L)[0]
h.key("center_x", 960, 1, curve="ease-in"); h.key("center_x", 960 + 1920, 24)      # an endless slide to the right
fx.add(L, fx.directional_blur(40, 90))                                                    # horizontal whip smear (motionfx)
```

| parameter | unit | AE | meaning |
|---|---|---|---|
| `center` | px | Tile Center | centre of the main tile, frame px (y down). Default the centre of the box. Keyable as `center_x`, `center_y` |
| `tile_width`, `tile_height` | % | Tile Width / Height | one tile = `% / 100` of the box size (0..100; at least 1 px) |
| `output_width`, `output_height` | % | Output Width / Height | the drawn area = `% / 100` of the box, centred on the box. < 100 crops, > 100 also fills around the box (up to the frame edge) |
| `mirror_edges` | static | Mirror Edges | every other tile is flipped, so neighbouring tiles meet without a seam |
| `phase` | deg | Phase | every other column slides down by `fmod(phase / 360, 1)` of a tile height (180 = bricks, 360 = back in line) |
| `horizontal_phase_shift` | static | Horizontal Phase Shift | 1: every other **row** slides right instead (by `fmod(phase / 360, 1)` of a tile width) |
| `box=(x, y, w, h)` | px, static | (the layer bounds) | the rectangle that is shrunk into one tile and that the output area is centred on. Default the whole frame. Give the layer's rect for a layer smaller than the frame. Stored as `box_x`, `box_y`, `box_w`, `box_h` (`box_w = 0` = the frame) |

Formula, for each pixel centre `p` (frame px):

- tile size `tw = max(clamp(tile_width, 0, 100) / 100 * bw, 1)`, `th` likewise; the main tile's corner `t = center - (tw, th) / 2`.
- phase: `f = fmod(phase / 360, 1)`. A column is odd when `fract((x - tx) / (2 tw)) >= 0.5` (counted from the main tile); there
  `q = p - (0, f th)`. With `horizontal_phase_shift` the odd rows (`fract((y - ty) / (2 th)) >= 0.5`) take `q = p - (f tw, 0)`.
- position in tiles `u = (q - t) / (tw, th)`; repeat: `fract(u)`; mirror: `pingpong(u, 1)` (Math node Ping-Pong).
- the pixel shows the source at `box corner + that * (bw, bh)`, clamped to half a pixel inside the box (no bleed at the seams), bilinear.
- outside the output area (`output_width / 100 * bw` x `output_height / 100 * bh`, centred on the box) the result is transparent;
  a fractional border is antialiased.

The meaning of Phase (degrees, 360 = one tile, every other column or row, columns by default) and of the output area (centred on
the layer, not on the tile centre) follows the open-source Lottie renderer Skia (`skottie`, `MotionTileEffect.cpp`), which
implements AE's effect. No guessed constants. Small tiles are sampled bilinear without a pre-filter: fine detail in a tile below
about 50 % can shimmer when the tiles move; blur the layer slightly first if it does.

Tested: sampling position against the formula within 0.5 px (the rounding of the 8-bit test image) for plain tiles, mirror +
row phase, phase 180 and a keyed centre and phase; the output area of a `box` smaller than the frame; the whole frame filled from a
128 x 80 layer at output 200 %; output 50 % keeps only the middle; the 3x-wide precomp recipe above; the static switches refuse keys.

## `kaleida(center=frame centre, size=100, mirroring='flower', rotation=0, edge='clip')`

AE CC Kaleida, a kaleidoscope as one Map UV warp: the picture near `center` is reflected by a set of mirrors so that one small cell
of it fills the frame.

```python
from blender2dkits import core, fx, stylefx
L = core.image_layer("hero", path, (0, 0, 1920, 1080), effects=[fx.kaleida((960, 540), 180, "flower")])
fx.of(L)[0].key("rotation", 0, 1, curve="linear"); fx.of(L)[0].key("rotation", 120, 48)      # the pattern turns over 48 frames
```

| parameter | unit | CC Kaleida | meaning |
|---|---|---|---|
| `center` | px | Center | the point the mirrors meet at and the picture is read around. Keyable as `center_x`, `center_y` |
| `size` | px | Size | side of the mirror triangle / square (`'wheel'`: width of one mirrored ring). Keyable |
| `mirroring` | static | Mirroring | the mirror pattern, below |
| `rotation` | deg | Rotation | turns the picture under the fixed mirrors, clockwise. Keyable |
| `edge` | static | | where the read reaches past the frame: `'clip'` (transparent, default), `'extend'`, `'repeat'` |

| `mirroring` | mirrors | look |
|---|---|---|
| 0 `'flower'` (default) | the three sides of an equilateral triangle (side `size`), one corner at the centre (wallpaper group p3m1) | six-petal flowers on a hexagonal grid |
| 1 `'starlish'` | the sides of a 30-60-90 triangle (the equilateral one cut by its altitudes; p6m) | twelve-point stars |
| 2 `'square'` | the sides of a 45-45-90 triangle (half a `size` square; p4m) | a square kaleidoscope, eight wedges round each corner |
| 3 `'diamond'` | as `'square'`, the grid turned 45 deg | diamonds |
| 4 `'wheel'` | 12 straight mirrors through the centre (`KALEIDA_WHEEL_SEGMENTS`, every 30 deg) and mirrored rings every `size` px | a round mandala |
| 5 `'mirror'` | the four sides of a `size` square (pmm) | a four-way mirrored grid |

Formula: `d = p - center` is folded by the pattern's mirrors into one base cell `f` (the triangle, square or wedge next to the
centre, below or to the right of it). Folding uses closed forms on Math nodes: Ping-Pong for a family of parallel mirrors or
for mirrors through one point (on the angle from Arctan2), Maximum / Minimum for the diagonal; `'flower'` first finds the nearest
equivalent 3-fold centre (a triangular lattice of spacing `size * sqrt(3)`, as two rectangular grids and Round), `'starlish'` adds
the fold round the triangle's centroid. The pixel shows the source at `center + R(-rotation) f`, bilinear. At rotation 0 the base
cell is the picture itself (tested: max diff 0 on `'mirror'`).

The six mirror patterns are ours: CC Kaleida's own styles (its menu has more names) are not published, so the names describe the
look, not the plug-in's exact geometry. `KALEIDA_WHEEL_SEGMENTS = 12` is our choice. Tested: every mode against the same fold in
numpy within 0.62 px of sampling position, mirror symmetry of `'flower'` (horizontal line) and `'starlish'` (both axes) exact,
rotation 30, a keyed rotation and size; `mirroring` refuses keys.

## `emboss(direction=45, relief=1, contrast=100, blend=0)`

AE Emboss: the picture becomes a grey relief lit from one side. Colours are dropped (50 % grey where the picture is flat).

```python
from blender2dkits import core, fx, stylefx
L = core.image_layer("logo", path, rect, effects=[fx.emboss(135, 2, 150, blend=30)])
fx.of(L)[0].key("direction", 0, 1, curve="linear"); fx.of(L)[0].key("direction", 360, 60)      # the light circles round
```

| parameter | unit | AE | meaning |
|---|---|---|---|
| `direction` | deg | Direction | where the light comes from, clockwise from up (45 = upper right, AE default) |
| `relief` | px | Relief | the height is read `relief` px toward and away from the light; a hard edge gives a lit (or shaded) band about `2 * relief` px wide. 0 = flat grey |
| `contrast` | % | Contrast | strength; 0 = flat grey |
| `blend` | % | Blend With Original | `lerp(emboss, original, blend / 100)`; 100 = off |

Formula: height `h` = Rec.709 luma of the premultiplied colour (so a transparent surround is height 0 and the layer's outline
embosses too); `l = (sin direction, -cos direction)` points to the light (y down). Two Translate nodes (bilinear, Extension Extend)
give `h(p - relief l)` and `h(p + relief l)`;
`e = clamp(0.5 + EMBOSS_GAIN * contrast / 100 * (h(p - relief l) - h(p + relief l)))`. Slopes that face the light are bright, the
others dark. Colour = `lerp(e, original, blend / 100)`, alpha unchanged.

**Guessed constant:** `EMBOSS_GAIN = 0.5`, so a full black-to-white step reaches pure white / black at AE's default Contrast 100.
Why Translate and not the Filter or Convolve node: the Filter node's 'Shadow' type is a fixed 3 x 3 emboss in one direction, and the
Convolve node takes a fixed kernel image; two bilinear Translates are the same 2-tap directional convolution, with a direction and a
distance that can be keyed. Not modelled: AE Color Emboss (keeps the colours; use `blend` for a coloured relief).

Tested: a white rectangle lit from the right, relief 1 (lit right edge 255, dark left edge 0, flat 127) and a checker at
direction 45, relief 2.5, contrast 150, blend 30, both against numpy within 0.5 code values; keyed direction and relief; blend 100
leaves the layer untouched.

## Scanlines

`fx.scanlines(period_px=6.0, depth=0.25, angle=0.0, phase=0.0, waveform='sine', mix=1.0, mode='darken', color=None, scale=1.0)`

Adds periodic CRT-style luminance scanlines without blurring edges or altering layer alpha, backed by reusable compositor node group `blender2dkits.scanlines` (`stylefx.ensure_scanlines_group()`, tagged `is_strip_modifier = True` and `allow_usage_in_scene_compositor_effect = True`).

- **Model**: projects pixel centre onto rotated axis `u = (x + 0.5) sin a - (y + 0.5) cos a` and evaluates phase `t = u / period_px + phase` with `'sine'` (`0.5 + 0.5 cos(2 pi t)`), `'square'` (`cos(2 pi t) > 0`), or `'triangle'` (`1 - arccos(cos(2 pi t)) / pi`). RGB multiplies by `1 - mix * depth * (1 - w)`; alpha is untouched (`depth = 0` or `mix = 0` inserts no nodes).

| parameter | unit | keyable | meaning |
|---|---|---|---|
| `period_px` | px | yes | scanline stripe spacing (>= 1 px recommended to avoid Moire aliasing) |
| `depth` | 0..1 | yes | trough attenuation depth (`0 = off`, `1 = black troughs`) |
| `angle` | deg | yes | stripe rotation clockwise from horizontal (`90 = vertical stripes`) |
| `phase` | cycles | yes | phase offset (`0.5` shifts stripes by half a period) |
| `waveform` | static | no | `'sine'`, `'square'`, or `'triangle'` |
| `mix` | 0..1 | yes | blend factor (`0 = off`) |
| `mode` | static | no | `'darken'` (default: `c * (1 - depth * trough)`, the stripes pull toward `color`, default black) or `'lighten'` (the stripes pull toward `color`, default white) |
| `color` | static | no | stripe colour (CSS sRGB). Default black for `'darken'`, white for `'lighten'`. Formula: `out = c * (1 - k) + color * k`, `k = mix * depth * (1 - w)`; alpha untouched |
| `scale` | | yes | `period_px` multiplier; `'auto'` = `max(W, H) / 1920` |

```python
from blender2dkits import core, fx, stylefx
sc = core.new_scene("scanlines_demo", 1, 24, width=1280, height=720)
# a pale-blue picture; the stripes are a deep blue, light (depth 0.15), on one band of the picture rather than the whole frame
core.color_layer("Card", (0, 0, 1280, 720), "#bfe3ff", z=1)
L = core.color_layer("Band", (0, 200, 1280, 320), "#bfe3ff", z=2, effects=[
    fx.scanlines(period_px=6.0, depth=0.15, angle=0.0, waveform="sine", mode="darken", color="#2a5d9f", scale="auto"),
])
fx.of(L)[0].key("phase", 0.0, 1, curve="linear"); fx.of(L)[0].key("phase", 1.0, 24)
```

- **Difference vs `photomosh` / boundaries**: applies purely multiplicative brightness modulation (`1 - depth`) without geometric displacement or color fringing; sub-2 px periods sample without prefiltering so odd non-integer periods shimmer intentionally when animated.
- **Verification**: `python tools/run.py tests/stylefx/run.py` measures exact 6 px period (`153.0..197.0`, drift `0.00 px`), `phase = 0.5` 3 px inversion, `'square'` plateaus `(100.0, 200.0)`, `angle = 90` column modulation, `depth = 0` / `mix = 0` exact `0` diff, and standalone node group `max diff 0.00`. New in v2 (`blender2dkits.scanlines`, sockets `Scale`, `Color R/G/B`): `mode='lighten'`, `color`, `scale` (the period at `scale=2` on a 2x frame equals the 1x render; `'auto'` resolves from the scene).

## Edge Hollow

`fx.edge_hollow(threshold=0.18, stroke_width=2.0, hollow=0.85, outline_mix=0.9, chroma_split=0.0, mix=1.0, hollow_color=None, outline_color=None, dark_level=0.50, scale=1.0)`

Extracts Sobel ink contours on high-contrast monochrome/flat graphics and lifts enclosed dark interiors toward paper white, backed by reusable compositor node group `blender2dkits.edge_hollow` (`stylefx.ensure_edge_hollow_group()`, `is_strip_modifier = True`, `allow_usage_in_scene_compositor_effect = True`).

- **Model**: straight RGB runs through `CompositorNodeFilter` (`Sobel`), thresholded at `threshold` and dilated by calibrated Gaussian (`0.4 * stroke_width` px) to build `edge_mask`. Dark interior pixels (`L < 0.50`) lift toward `0.95` scaled by `hollow * (1 - edge_mask)`; edges ink toward `0.015` by `outline_mix`; R and B shift horizontally by `+-chroma_split` px.

| parameter | unit | keyable | meaning |
|---|---|---|---|
| `threshold` | 0..1 | yes | Sobel edge sensitivity cutoff |
| `stroke_width` | px | yes | outline dilation spread radius |
| `hollow` | 0..1 | yes | bright interior cutout strength on dark non-edge fills |
| `outline_mix` | 0..1 | yes | dark contour ink opacity along edges |
| `chroma_split` | px | yes | horizontal R/B separation (`+` shifts R left, B right) |
| `mix` | 0..1 | yes | effect blend (`0 = off`) |
| `hollow_color` | static | no | colour the dark interiors are lifted toward (default 0.95 grey, `#f2f2f2`) |
| `outline_color` | static | no | ink of the edge contours (default `#040404`) |
| `dark_level` | 0..1 | yes | luma below which an interior counts as dark and is hollowed (default 0.50; the old fixed value) |
| `scale` | | yes | multiplier for `stroke_width` and `chroma_split`; `'auto'` = `max(W, H) / 1920` |

```python
from blender2dkits import core, fx, stylefx, text
sc = core.new_scene("edge_hollow_demo", 1, 24, width=1280, height=720)
core.color_layer("Paper", (0, 0, 1280, 720), "#eaf4ff", z=1)                       # a pale-blue picture
# text.text_layer(name, text, font, size_px, x, y, color, ..., effects=): x, y is the baseline anchor in px
L = text.text_layer("Title", "HOLLOW", font="Barlow", size_px=140, x=140, y=400, color="#17406f", z=2,
                    effects=[fx.edge_hollow(threshold=0.18, stroke_width=2.0, hollow=0.9, chroma_split=3.0,
                                            hollow_color="#eaf4ff", outline_color="#17406f", scale="auto")])
fx.of(L)[0].key("hollow", 0.0, 1, curve="ease-out"); fx.of(L)[0].key("hollow", 0.9, 12)
```

- **Difference vs `ionization` / boundaries**: `edge_hollow` hollows *every* dark interior including large solid blocks and has no liquid wobble or directional bevel; thin sub-2 px lines collapse completely into `edge_mask` and remain solid dark ink. For continuous-tone photos or smoky textures, Sobel triggers across mid-tone gradients (`photomosh` / `ionization` guard those with multi-scale luminance gating).
- **Verification**: `python tools/run.py tests/stylefx/run.py` measures paper preservation (`max diff 0.0`), ink hollowing (`38.0 -> 211.7`), dark border preservation (`min 7.0`), 4 px chroma fringe (`226.0 vs 4.0`), and standalone group `max diff 0.00`. New parameters (group v2, sockets `Dark Level`, `Scale`, `Hollow R/G/B`, `Outline R/G/B`; defaults give the v1 pixels): `hollow_color`, `outline_color`, `dark_level`, `scale` are each tested by a pixel change in `tests/stylefx` (and scale equivalence at 2x).

## Ionization

`fx.ionization(intensity=1.0, chroma_shift=7.0, hollow=0.92, relief=1.0, wobble=3.5, scan_shear=4.0, smear=0.45, flash_invert=0.0, seed=0, evolution=0.0, mix=1.0, warm_color=(1.0, 0.52, 0.10), cool_color=(0.15, 0.75, 1.0), lift_level=0.96, shadow_level=0.03, ink_threshold=0.45, scale=1.0)`

High-contrast optical glass relief, bright bold-stroke hollowing, and flash-cut luminance inversion (`blender2dkits.ionization` v2, `stylefx.ensure_ionization_group()`, `is_strip_modifier = True`, `allow_usage_in_scene_compositor_effect = True`). Designed specifically for short 1-4 frame flash transitions and peak glitch impulses.

- **Stage 1 (Warp)**: low-frequency sinusoidal + 4D noise `wobble` (px) combined with intermittent 3 px horizontal `scan_shear` bands via `CompositorNodeDisplace` (`Bilinear`, `Extend`).
- **Stage 2 (Multi-scale Hollow Gate)**: combines narrow Gaussian luminance (`L_narrow`, `sigma = 2.6 px`), wide surround luminance (`L_wide`, `sigma = 20.0 px`), and smoothed edge magnitude (`G_7(|gx| + |gy|)`) so only isolated sharp dark strokes (`L_narrow < 0.60`, `L_wide > 0.43`, sharp edges) hollow toward bright neutral (`0.96`). Thin `1-1.5 px` grids, soft clouds, and large dark regions stay tonal and un-whitened.
- **Stage 3-4 (Relief + Prism + Flash)**: Extend-safe directional derivatives add dark left/top shadow bevels (`0.03`) and bright right/bottom specular edges (`+0.40`), followed by warm-amber left / cool-cyan right prism halos, directional echo smear, and `flash_invert` (`1 - L`).

| parameter | unit | keyable | meaning |
|---|---|---|---|
| `intensity` | 0..4 | yes | global multiplier on warp, hollow, relief, prism and smear (`0` disables distortion) |
| `chroma_shift` | px | yes | horizontal prism span (`+` = warm orange left, cool cyan right) |
| `hollow` | 0..1 | yes | bright interior cutout strength on isolated thick strokes |
| `relief` | 0..4 | yes | directional emboss shadow/specular contrast |
| `wobble` | px | yes | smooth liquid ripple displacement amplitude |
| `scan_shear` | px | yes | intermittent 3 px horizontal scan crack shear |
| `smear` | 0..1 | yes | directional echo/smear blend |
| `flash_invert` | 0..1 | yes | transient negative-flash inversion (`1 = inverted`) |
| `seed` | | yes | noise seed selecting ripple and shear bands |
| `evolution` | deg | yes | 4D noise phase for temporal animation |
| `mix` | 0..1 | yes | effect mix (`0 = off`) |
| `warm_color` | static | no | the left (warm) prism halo colour (default amber `#ff851a`); the group absorbs `1 - colour` per channel |
| `cool_color` | static | no | the right (cool) halo colour (default cyan `#26bfff`) |
| `lift_level` | 0..1 | yes | brightness the hollowed stroke interiors are lifted to (default 0.96, near white); set it near the paper's luma |
| `shadow_level` | 0..1 | yes | brightness of the dark relief wall (default 0.03) |
| `ink_threshold` | 0..1 | yes | luma gate of the "ink" the flare and smear act on (default 0.45); lower = only the darkest strokes |
| `scale` | | yes | multiplier for **every** px value and constant (wave periods, shear band, blur sigmas, prism steps); `'auto'` = `max(W, H) / 1920` |

The new parameters live in a separate node group `blender2dkits.ionization_ext`; the effect uses it only when one of the six differs from its default (or is keyed).
With all at their defaults the original `blender2dkits.ionization` v2 group is used, so existing files and renders are unchanged (measured: the `_ext` group at defaults
differs from the original by 0.0 code values).

```python
from blender2dkits import core, fx, stylefx, text
sc = core.new_scene("ionization_flash_demo", 1, 6, width=1280, height=720)
core.color_layer("Paper", (0, 0, 1280, 720), "#eaf4ff", z=1)                       # a pale-blue picture
L = text.text_layer("Cut", "SIGNAL", font="Barlow", size_px=160, x=180, y=420, color="#17406f", z=2,
                    effects=[fx.ionization(intensity=1.2, flash_invert=0.0, warm_color="#9fd0ff", cool_color="#2a5d9f",
                                           lift_level=0.92, scale="auto")])
fx.of(L)[0].key("flash_invert", 0.0, 1); fx.of(L)[0].key("flash_invert", 1.0, 2); fx.of(L)[0].key("flash_invert", 0.0, 4)
```

- **Difference vs `photomosh` / boundaries**: `ionization` fills isolated thick strokes toward near-opaque bright glass (`0.96`) and includes `flash_invert` for jarring cut frames; sustained hero title holds look flatter/whiter inside thick stems than `photomosh`, which preserves background bleed-through via refraction. Very dense kanji junctions where ink fills >55% inside a `40 px` window reduce `L_wide` and stay dark rather than hollowing.
- **Verification**: `python tools/run.py tests/stylefx/run.py` measures thin grid preservation (`h_min 211.0`, `v_min 143.0`), wide dark square non-whitening (`62.8`), 12 px isolated stroke hollowing (`219.7`), left/right prism (`230.0 / 168.0`), `flash_invert=1` paper inversion (`20.2`), and standalone group `max diff 0.00`. The new parameters are each tested by a pixel change (`tests/stylefx`: warm and cool colours land in the halo, `lift_level` sets the hollowed level, `ink_threshold` changes the flare, `scale=2` on a 2x frame matches the 1x render).

## Photomosh

`fx.photomosh(intensity=1.0, chroma_shift=13.0, glass_translucent=0.72, relief=1.2, wobble=4.0, scan_shear=4.5, smear=0.60, ghost_mix=0.32, seed=0, evolution=0.0, mix=1.0, warm_color=(1.0, 0.46, 0.06), cool_color=(0.12, 0.74, 1.0), lift_level=0.82, shadow_level=0.04, ink_threshold=0.32, scale=1.0)`

Four-layer optical crystal refraction, wide multi-band rainbow dispersion, anisotropic horizontal color smear, and diagonal chromatic double-echo (`blender2dkits.photomosh` v1, `stylefx.ensure_photomosh_group()`, `is_strip_modifier = True`, `allow_usage_in_scene_compositor_effect = True`). Suited for sustained editorial holds over bright grids, typography, and soft/dark nebula illustrations.

- **Layer (a) Translucent Refracted Glass (`glass_translucent`)**: shares the same 3-way scale + edge-sharpness gate (`L_narrow`, `L_wide`, `G_7(|grad|)`) so thin grids and large soft/dark nebula masses stay un-hollowed. Triggered strokes run through a gradient-driven `CompositorNodeDisplace` (`Extend`) so refracted background colors bleed through shaded crystal glow (`paper_glow` + `0.20 * ch_ref`) instead of flat opaque white cutouts.
- **Layer (b) Directional Relief (`relief`) + Wide 3-Layer Rainbow Prism (`chroma_shift`)**: tight `1.0/2.2 px` Extend-safe emboss gradients carve dark inner shadow rims (`0.04`) and bright specular borders (`+0.38`); three stepped dispersion halos (`0.35`, `0.72`, `1.12 * chroma_shift` px) tint left dark boundaries warm amber-orange and right boundaries cool cyan-cobalt while masking off light `#D5D5D3`/`#A4A2A0` grid lines.
- **Layer (c) Anisotropic Smear + Diagonal Ghost (`smear`, `ghost_mix`)**: calibrated 1D horizontal Gaussian ink trails (`sigma_x = 0.60 * |chroma_shift|`, `sigma_y = 0.75 px`, `ink_smear_src = 0` on borders) pull continuous warm/cool trails off crosshairs and nebula edges without zebra dot ringing, paired with an upper-left chromatic double-echo (`-0.95/-0.82/-0.70 * chroma_shift`, `+0.42 * chroma_shift`).
- **Layer (d) Liquid Wobble + Scan Shear (`wobble`, `scan_shear`)**: continuous sinusoidal ripple plus 3 px horizontal scan cracks (`Extend`).

| parameter | unit | keyable | meaning |
|---|---|---|---|
| `intensity` | 0..4 | yes | global scale for warp, refraction, prism, smear and ghost (`0 = off`) |
| `chroma_shift` | px | yes | 3-layer rainbow dispersion and horizontal smear span |
| `glass_translucent` | 0..1 | yes | translucent frosted crystal fill blend inside isolated sharp strokes |
| `relief` | 0..4 | yes | directional refractive dark edge wall and specular bevel strength |
| `wobble` | px | yes | smooth liquid ripple displacement amplitude |
| `scan_shear` | px | yes | intermittent 3 px scanline crack amplitude |
| `smear` | 0..1 | yes | continuous horizontal warm-left / cool-right ink smear strength |
| `ghost_mix` | 0..1 | yes | upper-left diagonal chromatic echo strength |
| `seed` | | yes | noise seed selecting wave and scan-shear pattern |
| `evolution` | deg | yes | 4D noise phase for keyframed organic drift |
| `mix` | 0..1 | yes | effect blend (`0 = off`) |
| `warm_color` | static | no | the left warm halo / trail colour (default `#ff750f`) |
| `cool_color` | static | no | the right cool halo / trail colour (default `#1fbdff`) |
| `lift_level` | 0..1 | yes | base brightness of the glass fill inside the isolated strokes (default 0.82) |
| `shadow_level` | 0..1 | yes | brightness of the dark relief wall (default 0.04) |
| `ink_threshold` | 0..1 | yes | luma gate of the ink (default 0.32); the smear's own gate is this value + 0.10 |
| `scale` | | yes | multiplier for every px value and constant; `'auto'` = `max(W, H) / 1920` |

As for `ionization`, the six new parameters use `blender2dkits.photomosh_ext` only when one differs from its default; otherwise the original group (and render) is used
(measured: the `_ext` group at defaults differs from the original by at most 1.0 code value).

```python
from blender2dkits import core, fx, stylefx, text
sc = core.new_scene("photomosh_demo", 1, 30, width=1280, height=720)
core.color_layer("Paper", (0, 0, 1280, 720), "#eaf4ff", z=1)                       # a pale-blue picture
L = text.text_layer("Hero", "REIONIZATION", font="Barlow", size_px=110, x=120, y=400, color="#17406f", z=2,
                    effects=[fx.photomosh(chroma_shift=9.0, glass_translucent=0.72, smear=0.40, ghost_mix=0.2,
                                          warm_color="#a8d4ff", cool_color="#2a5d9f", scale="auto")])
fx.of(L)[0].key("evolution", 0.0, 1, curve="linear"); fx.of(L)[0].key("evolution", 180.0, 30)
```

- **Difference vs `ionization` / boundaries**: keeps translucent refraction (`~152.4` mean luminance on a 12 px stroke vs `219.7` near-white in `ionization`) and smoother 1D horizontal smear without zebra dots; excludes `flash_invert`. Because `L_wide` (`sigma = 20 px`) and `G_7(|grad|)` deliberately reject large dark fills and soft gradients, broad solid areas (>50 px wide) stay dark ink rather than crystallizing, and wide `chroma_shift` halos rely on `Extend` boundary clamping at the canvas edge.
- **Verification**: `python tools/run.py tests/stylefx/run.py` verifies grid preservation (`211.0 / 143.0`), un-whitened wide nebula center (`63.7`), translucent 12 px crystal fill (`152.4` vs `23.0` when `glass_translucent = 0`), wide warm/cool prism (`L 196.0, R 168.0`), nebula cyan smear (`146.0`), standalone node group `max diff 0.00`, and `.blend` save/reopen parity (`max diff [0.0, 0.0]`). The new parameters are each tested by a pixel change in `tests/stylefx` (colours, `lift_level`, `ink_threshold`, `scale=2` on a 2x frame vs the 1x render).

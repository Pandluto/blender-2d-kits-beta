> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.distortfx

Ready-made distortion effects for the effect stack (`docs/reference/effects_2d/fx.md`). Each one is a `comp` stage effect built from native
compositor nodes, so a person can open the .blend and tweak it in Blender's own node editor. They replace the
"write your own compositor wrapper" rows of `translate_data.py` for AE Turbulent Displace, Corner Pin, Optics Compensation,
Wave Warp, Bulge, Polar Coordinates, Mirror, Ripple, Spherize, Magnify and their Fusion / Resolve cousins.

```python
from blender2dkits import core, fx, distortfx        # importing distortfx registers the effects
L = core.image_layer("hero", path, rect, effects=[fx.wave_warp("sine", height=12, width=80)])
fx.add(L, fx.bulge(center=(960, 540), radius=200, height=0.8))
h = fx.of(L)[1]
h.key("height", 0.0, 1, curve="ease-out"); h.key("height", 0.8, 20)
```

| id | replaces | native nodes |
|---|---|---|
| `turbulent_displace` | AE Turbulent Displace; Fusion Displace + Fast Noise | Noise Texture (4D, FBM) -> Displace |
| `corner_pin` | AE Corner Pin, CC Power Pin; Fusion Corner Positioner | Corner Pin |
| `optics_compensation` | AE Optics Compensation | Image Coordinates + Math -> Map UV |
| `lens_distortion` | Resolve Lens Distortion; Fusion Lens Distort | Lens Distortion |
| `wave_warp` | AE Wave Warp | Image Coordinates + Scene Time + Math -> Map UV |
| `bulge` | AE Bulge; CC Lens (approximate) | Image Coordinates + Math -> Map UV |
| `scan_jitter` | Analog / CRT scan-band glitch shift | Image Coordinates + Noise Texture (4D) -> Displace (`blender2dkits.scan_jitter`) |
| `polar_coordinates` | AE Polar Coordinates (Rect to Polar, Polar to Rect) | Image Coordinates + Math (Arctan2, Fraction) -> Map UV |
| `mirror` | AE Mirror | Image Coordinates + Math -> Map UV |
| `ripple` | AE Ripple | Image Coordinates + Scene Time + Math -> Map UV |
| `spherize` | AE Spherize (with a Photoshop-style amount) | Image Coordinates + Math (Arcsine) -> Map UV |
| `magnify` | AE Magnify | Image Coordinates + Math -> Map UV, then a per-channel mix with the layer |

**What they change, and how to use them as building blocks.** These effects only move pixels (and, for the two chromatic options, shift
the red / blue channels): they never recolour the picture, so no palette matching is needed, except for the fringe colours of
`scan_jitter` (**on by default**, see below), `optics_compensation(chromatic=)` and `lens_distortion(chromatic=)`. Each one works on any layer
or group (`fx.add(layer_or_group, fx.wave_warp(...))`): put it on ONE element (a headline, a card, a photo) to wobble just that, not on the whole
frame; on a group it warps the group's composite. Past the frame edge a warp reads transparent black by default; pass `edge='extend'` (smear the
border pixels) or `edge='repeat'` (tile the frame) when the displaced border must not show the backdrop. The `chromatic` fringes are red /
blue; pass `channels=` (`'rb'` default, `'br'`, `'rg'`, `'gr'`, `'gb'`, `'bg'`: the first letter's channel moves one way, the second the
other, the third stays) to fringe in the pair that suits your palette (for a warm orange / teal picture `'rg'` or `'gb'` fringes look
less like stock RGB glitch than red / blue does).

Conventions, as in the rest of the kit:

- Positions are frame px: origin at the top left, x right, y **down**. Angles are degrees.
- Every number is a keyable parameter (`fx.of(L)[i].key(param, value, frame, curve=)`). Only the mode switches and integer seeds are static:
  `displacement`, `orientation`, `reverse`, `fit`, `wave_type`, `conversion`, `shape`, `edge`, `channels` and the `seed`s (keying one
  raises `ValueError`; change it with `fx.set`).
- Mode switches are stored as whole numbers; the `fx.<id>(...)` call also takes their names (table of each effect).
- Defaults that depend on the frame (a centre, the corner pins) follow the current scene's size: the effect is made with them filled in
  and stores plain numbers, and `fx.catalog()` shows the live value (the 1920 x 1080 numbers in the registry are only the nominal values).
- Sampling is bilinear. Outside the frame reads transparent black unless `edge=` says otherwise (`'clip'` default, `'extend'`, `'repeat'`;
  on every warp here except `lens_distortion` and `scan_jitter`, and on `fx.displace`).
- A static value that switches the effect off (amount 0, height 0, fov 0, interpolation 0, magnification 100) builds no nodes at all: the
  layer is untouched.
- In a warp, "the pixel at p shows the source at s" means: output(p) = input(s). Content moves by p - s.

## Node facts these effects rely on (measured, Blender 5.3.0)

| node | fact |
|---|---|
| Map UV | samples `input(UV * size - 0.5)` in pixel-index space. `UV = (X / W, 1 - Y / H)` with (X, Y) the screen position of the pixel centre is the exact identity (max diff 0). `UV.z` multiplies the result like an alpha mask: 1 keeps, 0 is transparent. With z = 0 everywhere the output is black. 'Bicubic' darkens the frame border; the effects use 'Bilinear'. |
| Image Coordinates | `Pixel` = integer index, y counted from the bottom row; `Normalized` = (i + 0.5) / W. |
| Displace | moves the **content** along its vector, in px, +y up. |
| Corner Pin | corners are normalised to the frame's pixel **edges**, y up: screen px (x, y) -> (x / W, 1 - y / H). Corners can be linked (keyed) sockets. |
| Lens Distortion | a pixel at per-axis normalised radius `rho_s` (x by W / 2, y by H / 2) appears at `rho_o = (1 + d) rho_s / (1 + d rho_s^2)`; edge midpoints stay. With Fit (d > 0) the inner scale is `1 / (1 + 2 d)` instead of `1 / (1 + d)`. The lens centre is the centre of the node's input domain: a Translate or Scale before the node does not move it (tried). |
| Scene Time | `Seconds` = frame / fps (frame 1 at 30 fps = 1/30 s). |

## `turbulent_displace(amount=50, size=100, offset=(0, 0), complexity=1, evolution=0, displacement='turbulent', edge='clip', seed=0, roughness=0.5, lacunarity=2.0)`

AE Turbulent Displace. The layer is pushed around by smooth fractal noise.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `amount` | px | Amount | largest displacement. 0 = off |
| `size` | px | Size | noise feature size: one noise cell = `size` px |
| `offset_x`, `offset_y` | px | Offset (Turbulence) | shifts the noise field. AE's default is the layer centre; here 0 = field origin at the frame's top left, so AE offset minus the layer centre |
| `complexity` | | Complexity | octaves: Noise Texture `Detail = complexity - 1` (1..16) |
| `evolution` | deg | Evolution | 4th noise coordinate `W = evolution / 360`. Key it to animate |
| `displacement` | static | Displacement | 0 `'turbulent'`, 1 `'bulge'`, 2 `'twist'`, 3 `'horizontal'`, 4 `'vertical'` |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'`: what a displaced pixel reads when it lands past the frame |
| `seed` | static int | Random Seed | a different noise field per integer (0 = the default field); moves the field by `seed * 101.7` along the W axis |
| `roughness` | 0..1 | | fBM roughness (gain per octave); only matters with `complexity` > 1. Default 0.5 |
| `lacunarity` | 0.5..16 | | fBM lacunarity (frequency step per octave); only matters with `complexity` > 1. Default 2 |

How it is built. Noise Texture node, 4D, FBM, normalised, Scale 1, Roughness `roughness`, Lacunarity `lacunarity`, on
`q = ((x - offset_x) / size, (y - offset_y) / size)` (pixel centres, screen px), `W = evolution / 360 + 101.7 * seed`. The content moves by `d`
(Displace node, bilinear, `edge`):

| displacement | d |
|---|---|
| turbulent | `d = clamp((n - 0.5) * TURB_GAIN, -1, 1) * amount` per axis; x and y use two noises (the y noise is offset by (37.13, 17.71) cells) |
| bulge | `d = clamp(-grad n * GRAD_GAIN, -1, 1) * amount` per axis: away from the noise peaks, which look magnified |
| twist | `d = clamp(perp(grad n) * GRAD_GAIN, -1, 1) * amount`, `perp(gx, gy) = (-gy, gx)`: around the peaks |
| horizontal / vertical | the turbulent x (or y) part only |

`grad n` is a forward difference over 0.02 noise cells (three Noise Texture nodes).

**Guessed constants.** AE's own scale is not public. `distortfx.TURB_GAIN = 4`: Blender's normalised fBM at complexity 1 has
`|n - 0.5| <= 0.24` on 99 % of the pixels, so the biggest pushes reach about `amount`. `distortfx.GRAD_GAIN = 1.4`: the gradient is
<= 0.7 on 99 % of the pixels. The clamp keeps every displacement within `amount` per axis (tested). The noise itself is Blender's
Perlin, not AE's: judge by feature size and motion, tune `amount` by eye.

Not supported: the Smoother / Cross displacement types (use a lower complexity), Pinning (mask the result instead), Resize Layer
(the pass is frame-sized), Cycle Evolution.

## `corner_pin(upper_left, upper_right, lower_left, lower_right, source=None, edge='clip')`

AE Corner Pin. A projective (perspective) warp that moves four corners to four pins.

| parameter | unit | meaning |
|---|---|---|
| `ul_x`, `ul_y`, `ur_x`, `ur_y`, `ll_x`, `ll_y`, `lr_x`, `lr_y` | px | the pins (upper left, upper right, lower left, lower right) |
| `src_x`, `src_y`, `src_w`, `src_h` | px | the rect whose corners are pinned. Default: the whole frame (the scene's size) |
| `edge` | static | `'clip'` (default: transparent outside the quad), `'extend'`, `'repeat'` |

- `fx.corner_pin((x, y), (x, y), (x, y), (x, y))` in AE's order. An omitted corner stays where it is.
- AE pins the **layer's** corners. The layer pass here is frame-sized, so for a layer smaller than the frame pass its rect:
  `fx.corner_pin(ul, ur, ll, lr, source=(x, y, w, h))`. The homography source rect -> pins is solved in nodes (Heckbert's
  square-to-quad formula), applied to the four frame corners, and those go to the native Corner Pin node. With static pins all of
  this is plain Python numbers; with keyed pins it is about 60 Math nodes feeding the corner sockets.
- Bilinear, transparent outside the quad. The node antialiases the quad's edges.
- A degenerate quad (three pins on a line) gives garbage, as in AE.

## `optics_compensation(fov=0, reverse=False, center=None, orientation='horizontal', chromatic=0, channels='rb', edge='clip')`

AE Optics Compensation, as a Map UV warp (circular, about any centre).

| parameter | unit | AE | meaning |
|---|---|---|---|
| `fov` | deg | Field Of View (FOV) | 0..179; 0 = off |
| `reverse` | static | Reverse Lens Distortion | 0: barrel / fisheye (the middle bulges). 1: pincushion (undistorts a fisheye) |
| `center_x`, `center_y` | px | View Center | default: the frame centre |
| `orientation` | static | FOV Orientation | 0 `'horizontal'` (R0 = W / 2), 1 `'vertical'` (R0 = H / 2), 2 `'diagonal'` (R0 = half the diagonal) |
| `chromatic` | px | (none) | lens fringe: the first channel of `channels` (red) samples `chromatic` px further out, the second (blue) further in, at radius R0 (scales with the radius). 0 = off |
| `channels` | static | (none) | which two channels fringe: `'rb'` (default), `'br'`, `'rg'`, `'gr'`, `'gb'`, `'bg'`; the third channel stays |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` at the frame border. The area past the lens limit (`rho t >= 90 deg`) stays transparent whatever `edge` is |

Formula. `rho = |p - c| / R0`, `t = fov / 2`. The pixel at p shows the source at `c + (p - c) * rho_s / rho`, with

| reverse | rho_s |
|---|---|
| 0 | `tan(rho t) / tan t`; transparent where `rho t >= 90 deg` (Map UV z = 0) |
| 1 | `atan(rho tan t) / t` |

Points at `rho = 1` (the edge midpoints for 'horizontal' on the sides) stay; the centre is magnified `tan t / t` (barrel) or
shrunk by its inverse. **Guess:** AE's exact model is not public. This is a rectilinear <-> equidistant lens mapping, which gives
the fisheye look AE gives; the edge-fixed normalisation is also assumed. With `chromatic`, three Map UV nodes are built (red,
green, blue); alpha = the max of the three.

Why not the Lens Distortion node: it normalises x by W / 2 and y by H / 2 separately (an ellipse on 16:9, so the top edge stays
fixed where AE would push it out), and its centre is locked to the frame centre (measured, see the table above). For the
native node use `lens_distortion`.

Not supported: Optimal Pixels and Resize (the pass is frame-sized; content pushed out of the frame is gone).

## `lens_distortion(distortion=0, chromatic=0, fit=False)`

Resolve Lens Distortion and Fusion Lens Distort, on the native Lens Distortion node (type Radial, frame-centred).

| parameter | unit | meaning |
|---|---|---|
| `distortion` | -0.999..1 | node Distortion. > 0 barrel (centre magnified 1 + d, corners pulled in from outside the frame), < 0 pincushion |
| `chromatic` | 0..1 | node Dispersion: red and blue get distortion d +- chromatic, spread across the spectrum by the node |
| `fit` | static | node Fit: scales the picture so no transparent corners show |

Measured model (see the node table): `rho_o = (1 + d) rho_s / (1 + d rho_s^2)`, per-axis normalised. The node's Jitter stays off
(it is random). To match an AE FOV with this node: `d = tan(t) / t - 1`, `t = fov / 2` (same centre magnification, edges fixed
in both; the node's ellipse still differs from AE's circle). With `chromatic` the node also rescales the picture a little and
averages the channels along their paths; that part is the node's own and is not modelled here.

## `wave_warp(wave_type='sine', height=10, width=40, direction=90, speed=1, phase=0, edge='clip')`

AE Wave Warp. A travelling transverse wave.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `wave_type` | static | Wave Type | 0 `'sine'`, 1 `'square'`, 2 `'triangle'`, 3 `'sawtooth'` |
| `height` | px | Wave Height | amplitude |
| `width` | px | Wave Width | wavelength |
| `direction` | deg | Direction | travel direction, clockwise from up. 90 = waves travel right and pixels move up / down |
| `speed` | cycles / s | Wave Speed | driven by the scene clock |
| `phase` | deg | Phase | 360 = one cycle |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` |

Formula. Travel `t = (sin a, -cos a)`, displacement direction `n = (cos a, sin a)` (screen, y down; `a` = direction).
`u = (p . t) / width - speed * seconds + phase / 360`, `d = height * wave(u)`, and the content moves by `d n`.

| wave_type | wave(u) |
|---|---|
| sine | `sin(2 pi u)` |
| square | `sign(sin(2 pi u))` |
| triangle | `2 |2 fract(u - 1/4) - 1| - 1` |
| sawtooth | `2 fract(u + 1/2) - 1` |

All four start at 0 rising, period 1. **Time** comes from the native Scene Time node: `seconds = frame / fps`, so the wave
moves with no keys and no driver. A person can retime it in the node editor. With a keyed `speed` the phase is `speed(frame) *
seconds` (not the integral of the speed), so a speed ramp makes the wave jump; key `phase` instead for an exact ramp.
Not supported: Circle, Semicircle, Uncircle, Noise, Smooth Noise wave types; Pinning.
The sign of `n` (which way a positive sine moves first) is assumed, not checked against AE.

## `bulge(center=None, radius=50, height=1, radius_y=None, edge='clip')`

AE Bulge. A smooth magnifier (or pinch) inside an ellipse.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `center_x`, `center_y` | px | Bulge Center | default: the frame centre |
| `radius_x`, `radius_y` | px | Horizontal / Vertical Radius | `radius=r` sets both, `radius=(rx, ry)` each |
| `height` | -4..4 | Bulge Height | > 0 bulge, < 0 pinch, 0 = off |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` (only matters when the ellipse reaches the frame border) |

Formula. `q^2 = ((x - cx) / rx)^2 + ((y - cy) / ry)^2`, `f = max(0, 1 - q^2)^2`,
`a = clamp(height * BULGE_GAIN, -1.2, 0.95)`. The pixel at p shows the source at `p - a f (p - c)`.

- Outside the ellipse `f = 0`: pixels are unchanged (tested, max diff 0). The centre stays and is magnified `1 / (1 - a)`.
- The clamp keeps the warp one-to-one (no fold-over): `a < 1` for a bulge, `a > -1.25` for a pinch.
- **Guesses:** the falloff shape and `distortfx.BULGE_GAIN = 0.5` (height 1 -> 2x at the centre). AE's are not public.
- CC Lens: `bulge(center, radius = Size, height ~ Convergence / 100)` is a rough stand-in, not the same sphere mapping.
- Not supported: Taper Radius, Pinning.

## Scan Jitter

`fx.scan_jitter(amount=6.0, band_height=4.0, density=0.35, chromatic=3.0, seed=1, evolution=0.0, mix=1.0, channels='rb')`

**Default splits RGB.** `chromatic=3.0` is on out of the box: on every active band the red and blue channels move 3 px apart on top of the band shift, which tints the edges red / cyan. Pass `chromatic=0` for the plain shift, or `channels=` (`'rb'` default, `'br'`, `'rg'`, `'gr'`, `'gb'`, `'bg'`) to split another channel pair.

Horizontal scan-band displacement and optional R/B split glitch backed by reusable compositor node group `blender2dkits.scan_jitter` (`distortfx.ensure_scan_jitter_group()`, tagged `is_strip_modifier = True` and `allow_usage_in_scene_compositor_effect = True`). Quantizes vertical pixel index into discrete horizontal slices rather than smooth sinusoidal displacement.

- **Formula**: band index `b = floor((py + 0.001) / max(band_height, 1))`. Two decorrelated 4D FBM Noise Texture nodes (`Detail = 0`, `W = evolution / 360`) drive a density step gate (`0` or `1`) and band offset `|dx| <= amount * mix` (`dy = 0`) applied through `CompositorNodeDisplace`; optional `chromatic` splits R and B horizontally in opposing directions while holding G intact.

| parameter | unit | keyable | meaning |
|---|---|---|---|
| `amount` | px | yes | maximum horizontal shift per active scan band (`0 = off`) |
| `band_height` | px | yes | scan band height (`>= 1 px`; non-integer heights vary row count per band) |
| `density` | 0..1 | yes | fraction of scan bands firing (`0 = off`) |
| `chromatic` | px | yes | horizontal R/B separation across active bands |
| `seed` | | no (static) | noise seed selecting active bands and directions; change it with `fx.set`, not with keys |
| `channels` | static | no | the channel pair `chromatic` splits (default `'rb'`: red -, blue +, green stays) |
| `evolution` | deg | yes | 4D noise phase for keyframed glitches |
| `mix` | 0..1 | yes | effect mix (`0 = off`) |

```python
from blender2dkits import core, fx, distortfx
sc = core.new_scene("scan_jitter_demo", 1, 24, width=1280, height=720)
from blender2dkits import text
L = text.text_layer("HUD", "SYSTEM", "Barlow", 120, x=200, y=300, color="#ECECE9",     # your palette's light tone
                    effects=[fx.scan_jitter(amount=10.0, band_height=6.0, density=0.45, chromatic=4.0, channels="rb")])
fx.of(L)[0].key("evolution", 0.0, 1, curve="linear"); fx.of(L)[0].key("evolution", 360.0, 24)
```

- **Difference vs `wave_warp` / boundaries**: moves rows purely horizontally in crisp rectangular slices (`max |dy| <= 0.5 px`), whereas `wave_warp` bends smoothly across arbitrary directions. Sampling uses `Extend` bounds outside the displaced frame edge (the edge pixels repeat; there is no `edge=` option here); static `amount=0`, `density=0`, or `mix=0` inserts no nodes (`max diff 0`).
- **Verification**: `python tools/run.py tests/distortfx/run.py` checks horizontal-only banded displacement (`within-band std <= 0.6 px`, `max |dy| <= 0.5 px`), active fraction (`0.1..0.85`), R/B split holding G invariant (`<= 1.0`), deterministic `seed`/`evolution`, standalone node group parity (`max diff <= 1.0`), and `.blend` save/reopen exact pixel match (`max diff 0`).

## `polar_coordinates(interpolation=100, conversion='rect_to_polar', source=None, edge='clip')`

AE Polar Coordinates. Wraps a rectangle into a ring, or unwraps a ring into a rectangle.

```python
fx.polar_coordinates()                                   # the frame wraps into a ring (top edge -> centre)
fx.polar_coordinates(conversion="polar_to_rect")         # the inverse
fx.polar_coordinates(source=(x, y, w, h))                # a layer smaller than the frame: its own rect is wrapped
h = fx.of(L)[0]; h.key("interpolation", 0.0, 1, curve="ease-in-out"); h.key("interpolation", 100.0, 24)
```

| parameter | unit | AE | meaning |
|---|---|---|---|
| `interpolation` | % | Interpolation | 0 = the plain layer, 100 = the full conversion. Keyable. AE defaults to 0; here the default is 100 so the call does something |
| `conversion` | static | Type of Conversion | 0 `'rect_to_polar'`, 1 `'polar_to_rect'` (also takes `'Rect to Polar'`, `'polar-to-rect'`) |
| `src_x`, `src_y`, `src_w`, `src_h` | px | (the layer) | the rect treated as the layer. Default: the whole frame (the scene's size). AE uses the layer's bounds; the pass here is frame-sized, so pass `source=` for a smaller layer, as with `corner_pin` |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` |

Formula. `c` = the rect's centre, `(a, b) = (w / 2, h / 2)`: the ring is the ellipse inscribed in the rect (a circle when the rect is
square).

| conversion | the pixel at p = (x, y) shows the source at |
|---|---|
| rect_to_polar | `u = (x - cx) / a`, `v = (y - cy) / b`, `r = sqrt(u^2 + v^2)`, `theta = atan2(u, -v)` (clockwise from 12 o'clock): `(x0 + w * fract(theta / 2 pi), y0 + h * r)` |
| polar_to_rect | `theta = 2 pi (x - x0) / w`, `r = (y - y0) / h`: `(cx + a r sin theta, cy - b r cos theta)` (the exact inverse) |

With `interpolation` k the sampling position is `p + k / 100 * (s - p)`: the picture warps part of the way (as in AE), it does not
cross-fade. rect_to_polar maps the top edge to the centre, the bottom edge to the rim, and the left and right edges meet at
12 o'clock; x grows clockwise. Pixels outside the ellipse (the corners) sample below the rect: transparent with `edge='clip'`, the
bottom row smeared with `'extend'`.

- **Guesses** (AE's exact mapping is not public): top -> centre, the 12 o'clock seam, clockwise, and the inscribed ellipse (AE also
  gives an ellipse on a non-square layer). Checked by eye against the usual results: horizontal stripes become rings, vertical
  stripes become rays.
- The seam: along the 12 o'clock line the sample jumps from the right edge to the left edge. With `edge='clip'` the bilinear sample
  there reads half transparent black, so a faint 1 px line can show when the source is the whole frame; `edge='repeat'` wraps it
  (but also wraps the corners). Content seams (left and right edges that do not match) show as in AE.
- Not supported: nothing else; AE has only these two controls.

## `mirror(center=None, angle=0, edge='clip')`

AE Mirror. A line through `center` splits the layer: one side stays, the other is replaced by the mirror image of the first.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `center_x`, `center_y` | px | Reflection Center | a point on the mirror line. Default: the frame centre |
| `angle` | deg | Reflection Angle | clockwise. 0: the left side is reflected onto the right; 90: the top onto the bottom (AE's documented behaviour) |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'`: what the reflection reads when it reaches past the frame |

Formula. `n = (cos a, sin a)` (screen, y down), `d = (p - c) . n`. Where `d > 0` the pixel shows the source at `p - 2 d n`, its
reflection in the line; elsewhere itself. The kept side is exactly unchanged (tested, max diff 0) and the two sides meet without
a seam. Every value is keyable (a keyed angle swings the mirror line).

## `ripple(center=None, radius=200, width=30, height=4, speed=1, phase=0, edge='clip')`

AE Ripple. Concentric waves that push the picture in and out from a centre and travel outward.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `center_x`, `center_y` | px | Center of Ripple | default: the frame centre |
| `radius` | px | Radius | how far the rings reach; they fade out towards it. AE's Radius is a share of the layer size: px ~ AE value / 100 * max(layer W, H) (**guess**) |
| `width` | px | Wave Width | wavelength |
| `height` | px | Wave Height | the largest radial push. AE's own unit is not px (its default 100 is not 100 px): start at 2..6 px and tune by eye. 0 = off |
| `speed` | cycles / s | Wave Speed | driven by the scene clock; > 0 rings travel outward |
| `phase` | deg | Ripple Phase | 360 = one cycle |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` |

Formula. `r = |p - c|`, `u = r / width - speed * seconds + phase / 360`, `seconds = frame / fps` (native Scene Time node, as in
`wave_warp`: the rings move with no keys and no driver).

```
env = smoothstep(0, width, r) * max(0, 1 - (r / radius)^2)^2
d   = height * sin(2 pi u) * env
```

The pixel at p shows the source at `p - d (p - c) / r`: the content moves outward by `d`.

- Outside the radius nothing moves (tested, max diff 0); the centre pixel stays.
- **Guesses:** the envelope. The outer factor (the same falloff as `bulge`) fades the rings to nothing at the radius; the inner
  smoothstep over the first wavelength keeps the centre from tearing (a radial push has no direction at the centre itself).
- When `height` exceeds about `width / (2 pi)` the push folds over (rings overlap), as it does in AE with big heights.
- With a keyed `speed` the phase is `speed(frame) * seconds`, as in `wave_warp`: key `phase` for an exact ramp.
- Not supported: Type of Conversion Asymmetric (only the radial, symmetric push), Pinning.

## `spherize(center=None, radius=100, amount=100, edge='clip')`

AE Spherize: the disc looks wrapped onto a ball. AE has only Radius and Center; `amount` is Photoshop's Spherize amount and lets the
effect fade in or turn into a pinch.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `center_x`, `center_y` | px | Center of Sphere | default: the frame centre |
| `radius` | px | Radius | the sphere's radius. (AE defaults to 0 = off; here 100) |
| `amount` | -100..100 | (none; Photoshop Amount) | 100 = AE Spherize. > 0 the middle bulges out, < 0 it is pinched inward. 0 = off. Keyable across 0 |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` |

Formula. `rho = |p - c| / radius`, `k = amount / 100`. Inside the disc the pixel shows the source at radius `rho_s` along the same
direction:

| amount | rho_s |
|---|---|
| > 0 | `rho + k (asin(rho) * 2 / pi - rho)`: a flat picture wrapped onto a hemisphere seen head on; centre magnified pi / 2 at 100, rim squeezed to a hard edge |
| < 0 | `rho - k (sin(rho * pi / 2) - rho)`: the inverse; centre shrunk to 2 / pi at -100 |

Both are one-to-one at every amount, the centre and the rim stay put, and outside the disc nothing moves (tested, max diff 0). A
keyed amount builds both branches (each scaled by `max(k, 0)` / `max(-k, 0)`), so it can pass through 0. The sphere mapping is
the textbook one; AE's exact curve is not public (**guess**).

## `magnify(shape='circle', center=None, magnification=200, size=100, feather=0, opacity=100, edge='clip')`

AE Magnify. A magnifying glass: inside a circle or square the picture is shown enlarged about the centre, outside it is untouched.

| parameter | unit | AE | meaning |
|---|---|---|---|
| `shape` | static | Shape | 0 `'circle'`, 1 `'square'` |
| `center_x`, `center_y` | px | Center | default: the frame centre |
| `magnification` | % | Magnification | 200 = twice as big; below 100 shrinks. 100 = off |
| `size` | px | Size | radius of the circle, half the side of the square. 0 = off |
| `feather` | px | Feather | width of the soft edge, inward from `size`. 0 = a 1 px antialiased edge |
| `opacity` | % | Opacity | how much of the magnified view shows. 0 = off |
| `edge` | static | | `'clip'` (default), `'extend'`, `'repeat'` (only matters when the glass sits near the frame border) |

Formula. Map UV samples the layer at `c + (p - c) * 100 / magnification` (the magnified view). Then

```
dist = |p - c|                      (circle)      or  max(|x - cx|, |y - cy|)   (square)
mask = clamp((size + 0.5 - dist) / (feather + 1), 0, 1) * opacity / 100
out  = layer + (magnified - layer) * mask          per channel, premultiplied RGBA
```

Outside the shape the layer is exactly unchanged (tested, max diff 0). The `+ 0.5` and `+ 1` give a 1 px antialiased edge at
feather 0; the soft edge running inward from `size` is our choice (**guess** for AE).

Not supported: Link (size / feather scaled with the magnification: key them yourself), Scaling (Soft / Scatter; this is bilinear,
AE's Standard), **Blending Mode** (the magnified view always replaces the layer, AE's Normal; for another mode put the effect on a
duplicate layer with that `blend=`) and **Resize Layer** (the pass is frame-sized, so a glass reaching past a small layer's bounds
already shows whatever the frame-sized pass holds there).

## In the node editor

Each effect's nodes sit in the layer's compositor pass with labels: 'Turbulence x', 'Turbulent displace', 'Corner pin',
'Optics compensation (Map UV)', 'Lens distortion', 'Wave warp (Map UV)', 'Scene time', 'Bulge (Map UV)', 'Polar coordinates (Map UV)',
'Mirror (Map UV)', 'Ripple (Map UV)', 'Spherize (Map UV)', 'Magnify (Map UV)'. As for every fx effect,
`core.finalize` rebuilds the pass from the parameters (custom properties `k2d_fx_<i>_<param>` on the object); change values
there (or with `fx.of(L)[i].key(...)`) so they survive the next finalize. Keyed values reach the nodes through Single Property
drivers.

## Reopening a .blend

Effects live in the Python session. A script that opens a .blend using these effects must import `blender2dkits.distortfx`
first, unless the ids are listed in `fx.BUILTIN_PROVIDERS` (then `fx` imports the module by itself on the first lookup).
Registered ids: `distortfx.IDS`. `polar_coordinates`, `mirror`, `ripple`, `spherize` and `magnify` are not in
`fx.BUILTIN_PROVIDERS` yet: a .blend that uses only these needs `from blender2dkits import distortfx` before rendering (one that
also uses an older distortfx effect loads them along with it).

## Measured (`tests/distortfx`, 240 x 180, 222 checks)

A coordinate image (R = x, G = y code values) shows, at each rendered pixel, the source position the warp sampled. Against the
formulas above, on every pixel whose source lies inside the frame:

| effect | max sampling error (px) |
|---|---|
| corner_pin: perspective pins; source = a smaller layer's rect; keyed pins | 0.62; 0.56; 0.62 |
| corner_pin: where the source corner lands vs the pin | 0.09 .. 0.20 |
| wave_warp: sine, triangle, sawtooth, square (away from the jumps), moving (frames 1, 4), keyed | <= 0.62 |
| wave_warp: centroid of a horizontal line vs `90 + 12 sin(2 pi x / 60)` | 0.003 |
| bulge: bulge, pinch, ellipse, keyed | <= 0.62; outside the radius 0 |
| optics_compensation: barrel, reverse, off-centre, diagonal, vertical, keyed, chromatic channels | <= 0.62 |
| lens_distortion vs the measured node model (d 0.25, -0.3, Fit) | <= 0.62 |
| polar_coordinates: rect_to_polar, polar_to_rect, interpolation 50 / 30, a smaller source rect, keyed interpolation | <= 0.62 |
| mirror: angles 0, 90, 30, -135, keyed angle and centre (the mirrored side); the kept side | <= 0.62; 0 |
| ripple: three static sets, moving (speed 1.5, frames 1, 4), keyed height / radius / width; outside the radius | <= 0.62; 0 |
| spherize: amount 100, 50, -100, -60, keyed amount -80 -> 100 (both branches); outside the radius | <= 0.62; 0 |
| magnify: circle, square, feather, opacity 60, 60 % (shrinks), keyed (mixed result on every pixel); outside the shape | <= 0.60; 0 |

(0.5 is 8-bit rounding; the rest is the half-float pass.) On a textured source against a numpy bilinear reference,
`check.similarity` is 98.9 (corner_pin), 99.5 (wave_warp), 99.7 (bulge), 99.5 (optics_compensation), 99.5 (polar_coordinates),
99.7 (mirror), 99.6 (ripple), 99.6 (spherize), 99.7 (magnify), max interior error <= 1.2 code values. polar_to_rect after
rect_to_polar gives the textured picture back within a mean 4.7 code values (rows 60..170; the ring resamples it). rect_to_polar
puts the top row next to the centre and samples (W / 4, bottom row) at 3 o'clock on the rim; mirror angle 0 shows x = 39.5 at
x = 200.5 (left onto right), angle 90 the top onto the bottom.
turbulent_displace: amount 0 = the plain layer (diff 0), every displacement within `amount`, horizontal / vertical move one axis only, same parameters = same frame, the offset moves the field by exactly that many px, a keyed evolution
equals the static value at that frame and changes about 0.5 px per frame for 10 deg per frame (steady). Save + reopen in a fresh
Blender: frames identical (max diff 0), `readback.describe` identical (the saved scene carries all twelve effects, the new five
keyed or moving).

One measured quirk: with keyed pins the corners are computed in Math nodes (float32) instead of Python, and the Corner Pin
node's edge antialiasing reacts to that: a few partly covered edge pixels differ by up to 38 code values from the static render,
while the inside of the quad agrees within 1.

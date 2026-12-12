> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.motionfx

Motion effects on native Blender mechanisms: a directional blur, a radial (spin / zoom) blur, layer motion blur and posterize
time. They replace AE Directional Blur, Radial Blur, the layer Motion Blur switch and Posterize Time (and the Fusion / Resolve
equivalents listed below).

```python
from blender2dkits import core, fx, motionfx
L = core.image_layer("hero", path, rect, effects=[fx.directional_blur(24, 90)])   # 24 px streak, horizontal
fx.add(L, fx.radial_blur(15, center=(0.5, 0.5), type="spin"))                     # spin blur, 15 deg in total
h = fx.of(L)[0]
h.key("length", 0, 1, curve="ease-out"); h.key("length", 40, 12)                 # keyable like every effect parameter
motionfx.motion_blur(L, shutter_angle=180)       # this layer only; motionfx.motion_blur(sc) blurs the whole frame
motionfx.posterize_time(L, 12)                   # the layer's animation updates 12 times a second
```

The two blurs and the motion blur switch are comp-stage effects of the `fx` stack (`docs/reference/effects_2d/fx.md`): they run in the layer's own
compositor pass on the premultiplied RGBA, work on layers and groups, are stored on the object, reported by
`readback.describe`, and survive save + reopen. Import `blender2dkits.motionfx` once per session to register them (a reopened
.blend loads it by itself once the ids are in `fx.BUILTIN_PROVIDERS`).

| id / function | replaces | Blender mechanism |
|---|---|---|
| `fx.directional_blur(length, direction=0, side='both')` | AE Directional Blur; Fusion Directional Blur (Linear, Centered); Resolve Directional Blur | compositor Directional Blur node (CompositorNodeDBlur), two passes |
| `fx.radial_blur(amount, center=(0.5, 0.5), type='spin', quality='high', side='both')` | AE Radial Blur (Spin, Zoom); Resolve Radial Blur, Zoom Blur; Fusion Directional Blur (Radial, Zoom); CC Radial Fast Blur (`side='one'`) | the same node, Rotation / Scale about Center |
| `motionfx.motion_blur(target, shutter_angle, shutter_phase, samples, steps)` | AE layer Motion Blur switch + Composition Shutter Angle / Phase / Samples Per Frame; CC Force Motion Blur; Resolve Motion Blur | Eevee motion blur, per view layer (`ViewLayer.use_motion_blur`) |
| `motionfx.posterize_time(target, fps)` | AE Posterize Time effect, expression `posterizeTime(fps)`; Resolve Stop Motion | F-curve Stepped Interpolation modifier (FModifierStepped) |

## What the Directional Blur node does (measured, Blender 5.3.0)

Probed with a single white pixel on a 200 x 200 frame. Both blurs are built on these facts.

| socket | measured behaviour |
|---|---|
| `Samples` (int) | an **exponent**: the node averages `2^Samples + 1` copies, the first one the unmoved image (Samples 1 = 3 copies, 4 = 17). Capped at `ceil(frame diagonal)` steps. A float link (Math node) works. |
| `Amount` | the total move of the last copy, as a fraction of the frame diagonal. Copy k moves `k / 2^Samples` of it. |
| `Direction` | radians; the streak grows along `-(cos a, sin a)` in screen px (y down): 0 = to the left, pi/2 = upwards |
| `Rotation` | radians, the total turn of the last copy about `Center`; positive smears counter-clockwise on screen |
| `Scale` | the zoom of the last copy about `Center` (1.4: a point 50 px out smears to 70 px; 0.6: inward to 30 px). The steps in between are close to linear in the scale (tested: linear steps fit the render better than geometric ones, mean error 0.003 vs 0.007) |
| `Center` | normalised 0..1, y up |

The node is **one-sided**: every streak starts at the content. The kit makes it two-sided without resampling: pass A goes one
way, pass B the other way with the same step count, and

`out = (n (A + B) - I) / (2n - 1)`,  with `n = 2^s + 1` copies per pass and `I` the input,

per premultiplied channel. A and B both contain `I` once, so this is exactly the mean of `2n - 1` equally weighted copies at
`k = -(n - 1) .. n - 1` steps: a centred box.

Sample count: `s = ceil(log2(2 * pass length))`, clamped to `1 .. floor(log2(ceil(diagonal)))`, so neighbouring copies are at most
0.5 px apart at the longest streak (pass length = `length / 2` for a directional blur; the arc or zoom length at the farthest frame
corner for a radial blur). A keyed length computes `s` with Math nodes from the same formula, so a keyed value renders exactly like
the same static value.

## `directional_blur(length, direction=0, side='both')`

| parameter | unit | meaning |
|---|---|---|
| `length` | px | the whole streak, half on each side (AE Blur Length). Keyable. Total = `length * DIRECTIONAL_LENGTH_SCALE` (1.0) |
| `direction` | deg | AE convention: **0 = vertical streak**, 90 = horizontal, clockwise on screen (45 runs from lower left to upper right). `d` and `d + 180` are the same. Keyable |
| `side` | | `'both'` (AE, centred) or `'one'`: one pass of the full length, the streak runs from the content along the direction vector (0 = upwards). Fusion Directional Blur *Linear* is one-sided; *Centered* is `'both'` |

- Formula: the mean of `2n - 1` copies of the premultiplied layer moved by `k * (length / 2) / 2^s` px along `u = (sin d, -cos d)`
  (screen, y down), `k = -(n - 1) .. n - 1`, sampled bilinearly, transparent outside the frame.
- Nodes: two `CompositorNodeDBlur` (Direction `d + 90 deg` and `d + 270 deg`, Amount `length / 2 / diagonal`), Math nodes,
  Separate / Combine Color. `length = 0` builds nothing.
- **Assumption, not checked against AE:** AE's Blur Length is the whole streak (half each way). If an AE render of a dot shows the
  full length on each side, set `motionfx.DIRECTIONAL_LENGTH_SCALE = 2.0`. AE's kernel may also have softer ends than this box.
- Measured (`tests/motionfx`): against the numpy formula above, max error 0.53 code values (horizontal, vertical, 30 deg, -60 deg,
  one-sided, on a group); `check.similarity` 99.97. A dot becomes a streak of length `length` (extent 30.0 / 40.0 px), centred
  on the dot (centroid error < 0.01 px), along the AE direction (axis error < 0.05 deg). An opaque edge becomes a linear ramp
  exactly `length` px wide, centred on the edge.

## `radial_blur(amount, center=(0.5, 0.5), type='spin', quality='high', side='both')`

| parameter | unit | meaning |
|---|---|---|
| `amount` | | spin: the total arc in **degrees**, both sides together (`* RADIAL_SPIN_DEG_PER_AMOUNT`, 1.0). Zoom: `S = 1 + amount * RADIAL_ZOOM_PER_AMOUNT` (0.01); a point at distance r is smeared from `r / sqrt(S)` to `r * sqrt(S)`, so the streak is about `amount` % of r. Keyable |
| `center_x`, `center_y` | | the centre as fractions of the frame, x from the left, y from the top (AE Center: `(x / W, y / H)`). `center=(cx, cy)` in the call. Keyable |
| `type` | | `'spin'` (circular streaks) or `'zoom'` (streaks pointing at the centre). Static |
| `quality` | | AE Antialiasing: `'high'` (copies <= 0.5 px apart at the farthest corner) or `'low'` (<= 2 px, a quarter of the work; far from the centre the copies show) |
| `side` | | `'both'` (AE) or `'one'`: spin counter-clockwise on screen only, zoom outward only (CC Radial Fast Blur look) |

- Spin: pass A turns by `+amount / 2`, pass B by `-amount / 2` about Center, merged as above. The arc length is `r * angle`, so it
  grows with the distance from the centre, and the centre stays sharp. Zoom: pass A scales to `sqrt(S)`, pass B to `1 / sqrt(S)`.
- Nodes: two `CompositorNodeDBlur` (Rotation or Scale, Center = `(cx, 1 - cy)`), Math nodes, Combine XYZ for a keyed centre.
- A keyed centre sizes the sample count for the frame diagonal (it cannot know where the centre goes), so it can take more
  samples than the same static centre; the picture differs from the static one by at most 1 code value (measured).
- **Guesses:** AE does not document its units. Spin is taken as degrees of total arc; the zoom scale `S = 1 + amount / 100` is a
  guess. Change the two module constants if a side-by-side with AE says otherwise.
- Measured (`tests/motionfx`, 240 x 240): spin 20 deg and zoom 40 against a numpy reference (the mean of the copies rotated /
  scaled about the centre), max error 0.53 code values, `check.similarity` 100.0. The centre pixel is unchanged. Dots at r = 30, 60,
  90 px spread over 20 deg (plus their own size) centred on the dot, so their arcs grow 1 : 1.9 : 2.7 (2 : 3 minus the dot size). A
  zoom streak lies on the line to the centre (axis error < 0.5 deg) and spans `r / sqrt(S) .. r * sqrt(S)` within 1.5 px.

## Layer motion blur: `motion_blur(target=None, shutter_angle=180, shutter_phase=None, samples=16, steps=1, scene=None)`

Eevee's own motion blur. The kit renders each non-plain layer in its own view layer, and Eevee honours
`ViewLayer.use_motion_blur`, so the blur can be switched per layer (measured). Blending happens after the blur, as in AE.

| argument | maps to | meaning |
|---|---|---|
| `target` | | `None` or a Scene: the whole frame. A layer / group (or a list): only those (AE's per-layer switch); a group blurs all its members |
| `shutter_angle` | `scene.render.motion_blur_shutter = angle / 360` | AE Shutter Angle, degrees (0 < angle <= 720) |
| `shutter_phase` | `scene.render.motion_blur_position` | AE Shutter Phase, degrees. `None` = centred (AE default `-angle / 2`) -> `CENTER`; `0` -> `START`; `-angle` -> `END`. Other phases are not native: the nearest is used, with a warning |
| `samples` | `scene.eevee.taa_render_samples` | render samples that smooth the velocity blur: 16 gives a clean ramp, 1 a stepped one |
| `steps` | `scene.eevee.motion_blur_steps` | sub-frame renders per frame (AE Samples Per Frame). Needed for keyed material values and helps curved motion; render time grows with it |

- Per layer: `motion_blur(layer)` appends the `motion_blur` switch effect to the layer's stack. A comp effect gives the layer its own
  view layer; when the compositor is built (`finalize`, i.e. every render and save) the switch sets `use_motion_blur` on the view
  layers that hold switched layers (or a switched group's members) and clears it on all others. Its pixels pass through unchanged.
  `fx.motion_blur()` alone also works, with whatever shutter the scene has.
- The shutter, samples and steps are **scene settings**, shared by every blurred layer (AE's composition shutter works the same way).
  A per-layer shutter (CC Force Motion Blur's own angle) is not possible.
- What is blurred: object and rig motion (position, rotation, scale, `anim.*` pivots, parallax) along its velocity. With `steps > 1`,
  keyed material values (masks, ring / line / gradient keys, opacity) are blurred too, as `steps` overlaid sub-frame copies.
  **Not blurred:** keyed compositor parameters (effect parameters such as `directional_blur.length`, keyed blur sigma): the
  compositor runs once per frame on the finished pass.
- `clear_motion_blur(target=None, scene=None)`: without a target, switches it off everywhere (switches removed, scene flag off, view layers
  back on, samples / steps back to their values before `motion_blur`). With a layer: removes its switch (later effects keep their
  keys: their properties move down one index); when no switch is left and the whole frame was not on, the scene flag goes off.
- `motion_blur_info(scene=None)`: `{'on', 'mode', 'shutter_angle', 'position', 'shutter_phase', 'samples', 'steps', 'layers'}`,
  read from Blender's own settings, so hand edits show.
- Measured (`tests/motionfx`, a bar moving 40 px / frame): 180 deg gives an edge ramp exactly 20 px wide (40 * 0.5), 90 deg 10 px;
  against a linear ramp max 8.1, mean 1.2 code values (Eevee's velocity blur). Phase 0 moves the ramp by +10.0 px. Per layer: the
  switched bar is blurred, the other bar and static layers are pixel-identical to the render without blur. A scene without motion
  renders pixel-identically with motion blur on at 16 samples (filter size 0: no jitter).
- **Limit (measured):** in whole-frame mode, static layers that share a view layer with moving ones can change at their edges
  near the motion (up to 18 code values on a 1 px edge column 30 px from the blurred bar; interiors unchanged): Eevee gathers the
  velocity blur by screen tiles. Switching only the moving layers avoids it.
- Other routes, not used: the compositor Vector Blur node (CompositorNodeVecBlur) needs a vector pass per view layer and blurs the
  finished pass by its motion vectors, which Eevee's own blur already does better; sub-frame averaging in numpy (`bake`) is not native.

## Posterize time: `posterize_time(target, fps, offset=None, prop=None, scene=None)`

AE Posterize Time / `posterizeTime(fps)`: the layer's animation updates `fps` times a second while the comp keeps its frame rate.
Every keyed F-curve of the layer gets an F-curve **Stepped Interpolation** modifier (named `k2d_posterize_time`):

| modifier setting | value |
|---|---|
| `frame_step` | `scene fps / fps` (fractions work: 30 / 12 = 2.5) |
| `frame_offset` | `offset`, default the scene's first frame (AE counts from comp time 0) |
| `use_frame_start` / `use_frame_end` | off |

- Blender then evaluates every curve at `offset + floor((frame - offset) / step) * step`, so the value only changes on those frames
  and there equals the unmodified curve (a fractional step samples between frames, as AE does).
- Which curves: the layer object (position, effect parameters `k2d_fx_*`, keyed custom properties), its `anim` pivot (rotation,
  scale, anchored position) and its material (masks, opacity, ring / line / gradient keys, video and sequence frame keys, so footage
  is stepped too). A group posterizes its members as well (AE: the effect on a precomp layer). `prop=` limits it to one property,
  named as in `anim.clear_keys` / `readback` (`'position'`, `'rig.rotation'`, `'Opacity'`, a raw data path); then only the target.
  Visibility keys (`core.visible` / `show`) are left alone, so in and out points do not move. Drivers are not touched (effect
  inputs driven from a posterized property follow it).
- Calling again replaces the old modifiers. Keys added later have no modifier: call `posterize_time` again. A text layer whose object
  is replaced (`text.refresh_text`, engine switch) gets new F-curves: call it again after that.
- `posterize_time(target, None)` or `clear_posterize_time(target)` removes the kit's modifiers (hand-made Stepped modifiers stay).
  `posterize_info(target)` lists every Stepped modifier on the target's curves (`path`, `step`, `offset`, `fps`, `kit`).
- `readback.describe` shows the modifiers on the key rows (`modifiers: [{'type': 'STEPPED', 'frame_step': 3.0, 'frame_offset': 1.0, ...}]`).
  **Note:** it reads key values with the modifiers applied, so a key that is not on the step grid is reported with its stepped value
  (key 145 at frame 30, step 3 from frame 1, reads 135).
- Measured (`tests/motionfx`): 8 curves (position, effect parameter, opacity, pivot rotation; steps 3 and 2.5) equal the unmodified
  curve at the step frames on every frame 1..30 (max difference 0); a rect moving 5 px / frame renders at x = 0, 0, 0, 15, 15, ..., and
  frames inside a step are pixel-identical.

## Not supported

- AE Directional Blur / Radial Blur exact numbers: no public spec; the length and amount factors are module constants (above).
- A different shutter angle per layer, and shutter phases other than 0, `-angle / 2`, `-angle` (Blender has three positions).
- Motion blur of keyed compositor parameters, and of anything inside a `bake` effect.
- A keyable on / off for posterize time or the motion blur switch.

Test: `python tools/run.py tests/motionfx/run.py` (85 checks; save + reopen in a fresh Blender included).

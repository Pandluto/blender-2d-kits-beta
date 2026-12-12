> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.blur

Gaussian blur for the Blender compositor with sigma in **output pixels**, the sharp/blurred `soft` mix (measured on a production shot), the
variance rule that sizes defocus relative to a face, and a step-response measurement.

## Calibration

Blender's Blur node (Type Gaussian, separable) with `Size = (sx, sy)` is a Gaussian with sigma about `size / 3`
(the original port used `3 * sigma`). Measured with 16-bit step edges the plain factor 3.0 comes out ~1.2 % narrow for
sigma >= 4 (49 -> 48.36) and ~3 % narrow at 0.55 (port: 12/31/49 -> 11.93/30.83/48.73, 0.55 -> 0.53), so `gaussian`
applies a measured factor table (`SMALL_SIGMA_FIX`, 3.0 to 3.1). Tested result: every case within 0.03 px
(sigma < 1.5) or 0.7 % (larger). Socket-driven sigma and the group use one constant, `GROUP_SIZE_PER_SIGMA = 3.03`
(errors up to 0.02 px at 0.55-2 px, under 0.6 % above).

## API

| function | description |
|---|---|
| `gaussian(tree, input_socket, sigma_px, sigma_y_px=None, use_group=False) -> socket` | Blur. `sigma_px`, `sigma_y_px`: px, number or float socket; y defaults to x. 0 on both returns the input. `use_group=True` inserts the `blender2dkits.gaussian` group node. |
| `soft(tree, input_socket, sigma_px, mix, sigma_y_px=None) -> socket` | `mix(source, gaussian, mix)` on all four premultiplied channels, `mix` 0..1 (number or socket). Measured step width = `sigma_px * sqrt(mix)`. |
| `mix(tree, a, b, factor) -> socket` | Linear `a*(1-f) + b*f` on RGBA. |
| `face_referenced_sigma(face_sigma, multiple, asset_sigma=0, screen_scale=1) -> float` | `sqrt(max(0, (face_sigma*multiple)^2 - asset_sigma^2)) / screen_scale`, px. Does not blur pre-blurred assets twice. |
| `ensure_blur_group() -> NodeTree` | Group `blender2dkits.gaussian`; inputs `Image`, `Sigma` (px), `Sigma Y` (px, negative = same as Sigma), `Mix` (0..1, 1 = plain Gaussian); output `Image`. Created once. |
| `size_for_sigma(sigma_px) -> float` | Blur node Size (px) used for a numeric sigma. |
| `measure_sigma(build, size=1024, channel=0, axis="x", premultiplied_alpha=False) -> float` | Renders a 16-bit step through `build(tree, socket) -> socket` in a temporary scene and returns the edge sigma (px). Keep `size >= 20 * sigma`. |
| `step_sigma(profile) -> float` | Sigma of a 1-D step profile (sqrt of the variance of its normalised derivative). |

Notes: blur acts on premultiplied values, so edges of transparent layers blur correctly; the compositor Blur node
leaves `Extend Bounds` off. Keyframe sigma on a group node's `Sigma` input or drive a socket.

## Example

```python
from blender2dkits import blur      # the folder that contains the blender2dkits package must be on sys.path
# BL_LAB_ROOT, set by tools/run.py (and read by the test scripts), is exactly that folder: the repository's parent. Started Blender
# yourself? Put the folder on sys.path (or install the package); the variable itself is not needed.

# inside a compositor tree `tree` with a layer output `layer`:
sig = blur.face_referenced_sigma(face_sigma=4.0, multiple=3, asset_sigma=6.0)   # extra blur for a pre-blurred asset
out = blur.gaussian(tree, layer, sig)                                          # plain Gaussian
out = blur.soft(tree, out, 1.35, 0.45)                                         # soft(): measured sigma 0.907 px
measured = blur.measure_sigma(lambda t, i: blur.gaussian(t, i, 12))            # ~12.02
```

Test: `python tools/run.py tests/blur/run.py` (prints a target/measured table, exits non-zero on failure).

## Calibrated blur for keyframed / driven sigma
| function | description |
|---|---|
| `size_socket(tree, sigma_socket) -> socket` | Blur node Size (px) for a *socket* sigma with the full `SMALL_SIGMA_FIX` calibration, evaluated per value by a Color Ramp (`ShaderNodeValToRGB`; stores k/4 at sigma/49, linear) times sigma. Works headless with drivers and keys. |
| `gaussian_calibrated(tree, input_socket, sigma_px, sigma_y_px=None) -> socket` | Like `gaussian` but a socket sigma uses `size_socket` instead of the single 3.03 constant. Numbers behave exactly as in `gaussian`. |

`blender2dkits.core.key_blur` uses this: keyed sigma 4.78 -> 7.40 (linear, frames 1-4) measured 4.777 / 5.642 / 6.503 / 7.398 px
against 4.780 / 5.653 / 6.527 / 7.400 (max error 0.36%); the table is held below 0.55 px and above 49 px (ramp clamps).
`gaussian`, `soft`, `ensure_blur_group` and their numbers are unchanged.

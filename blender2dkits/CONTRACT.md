> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Blender 2D Kits for Agent: contract (package `blender2dkits`)

The one thing that sets it apart: a person directing a coding agent should find 2D motion work in Blender easy to
steer. Everything below (plain-data parameters, fixed units, constant keys, built-in render + error checks) serves that.

blender2dkits turns helpers first written while porting a production motion-graphics project into one reusable toolkit
for layered 2D motion graphics in Blender 5.3. It is driven by scripts first (agents run Blender headless through
`tools/run.py`); a UI panel may come later.

## Rules for every module

1. **Callable headless.** Every feature is a plain Python function. Parameters are plain data (numbers, strings,
   tuples, lists, dicts). No `bpy.ops` call that needs a UI context (area, region, selected objects).
2. **Deterministic.** The same inputs render the same pixels every time.
3. **Reusable node groups.** An effect lives in a node group named `blender2dkits.<name>` with its parameters exposed as group
   inputs, so a person can drop it in and tweak it in the UI. Create it once with `ensure_<name>_group()`; calling
   again returns the existing group.
4. **Socket-in, socket-out wiring.** Effect helpers take a node tree and an input socket and return the output socket:
   `fn(tree, input_socket, **params) -> output_socket`. They do not create scenes, cameras or files.
5. **Docs.** Each module has `docs/<module>.md`: what it does, the API, the parameters with units, one example.
6. **Tests.** Each module has `tests/<module>/run.py` (run with `python tools/run.py tests/<module>/run.py`) that
   prints its measured numbers and exits non-zero on failure.

## Shared conventions

- Output 1920×1080, 30 fps. Pixel coordinates: origin at the top left of the full frame, x right, y down.
  A letterboxed picture area (for example rows 132–947, 1920×816) is optional, not a hard rule.
- Orthographic camera, 1 px = 0.01 Blender units. Eevee, texture filter size 0, Standard view transform,
  sRGB display, PNG 8-bit RGB.
- Layer materials emit **CSS sRGB code values**; blending happens on those values (normal, multiply, screen,
  W3C soft light); the last compositor step decodes once for the Standard transform.
- Blur sizes are Gaussian **σ in output pixels**.
- Keyframes for 2D cuts use **constant** interpolation unless a smooth move is intended.

## Keyframe functions (one convention)

`key_<thing>(target, <value(s)>, frame, curve=None)` for every function that keys a value (`core.key_*`, `Mask.key_*`, `shape.key_*`,
`anim.key_*`, `fx.Handle.key`); table in `docs/reference/motion/anim.md`.
- **Order.** Target first, then the value(s), then `frame`, then options (`curve=`; `anchor=` for `anim.key_*`). A selector that names which
  part of the target is keyed (`shape.key_color`'s `'fill'`, `shape.key_stop`'s index) belongs to the target and comes first.
- **Many optional values** (ring, line, mask window, gradient centre / radius / stops): pass them by keyword and give `frame=` by keyword
  too, e.g. `key_ring(L, cx=5, r=40, frame=10)`. The older form with `frame` right after the layer, `key_ring(L, 10, cx=5, r=40)`,
  keeps working. Only the given values are keyed. A call that fits no form, or gives a value twice, raises `TypeError`; a `frame` that is
  not a number raises `TypeError` with the convention in the message. Nothing is guessed.
- **`curve=`** is the CSS easing of the segment that STARTS at this key: `anim.parse_curve` names (`'linear'`, `'ease'`, `'ease-in'`,
  `'ease-out'`, `'ease-in-out'`, `'step'`), a `(x1, y1, x2, y2)` tuple or `'cubic-bezier(...)'`. It is written to `k2d_anim_curves` and
  reported by `readback.describe`. The curve of a table's last key has no effect. Default: **hard cut** (constant), except
  `anim.key_scale / key_rotation / key_position`, which default to `'linear'` (kept for compatibility; `curve='step'` cuts).
- **`interpolation=`** (`'CONSTANT'`, `'LINEAR'`, `'BEZIER'`) still works wherever it existed; passing it together with `curve=` raises
  `ValueError`. Prefer `curve=`.
- **Positions.** `core.key_position` / `core.key_offset` work in the layer's own coordinates (before any `anim` pivot); to move a rotated
  / scaled layer on screen use `anim.key_position` (anchor at frame px). `core.key_position` on a layer with a pivot, rotation or scale
  warns once per session.

## Import

Inside a script run by `tools/run.py` (it sets `BL_LAB_ROOT` to the folder that contains `blender2dkits/`):

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import core, halftone
```

## Reference material

The first helpers (halftone, stretch, blur calibration, the core scene setup) were ported from a private production
project. Its scripts, reports and reference frames are not part of this repo. The tests that compare against those
frames (`tests/core` part 1, `tests/halftone`, `tests/stretch`, `tests/sequence` part 3) skip when the data is missing.

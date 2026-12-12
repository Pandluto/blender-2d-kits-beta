> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.gltf

A three.js scene (exported as glTF with `GLTFExporter`, or any glTF) as a layer.

```python
from blender2dkits import core, gltf
sc = core.new_scene('demo', 1, 31)
gltf.gltf_layer('logo3d', 'scene.gltf', frames=(1, 31), units_px=100, z=2)     # three.js unit 1 = 100 px, origin at the frame centre
core.render(sc, range(1, 32), 'out')
```

## How: a baked sequence, not a view layer
The file is imported with Blender's importer into a **private scene** (`k2d_gltf_tmp`), mapped onto the toolkit's pixel space, rendered with
Eevee to RGBA PNGs (one per frame, cached by hash), and shown as an ordinary `sequence.sequence_layer`. The private scene and everything the importer
added (objects, meshes, materials, images, cameras, actions) are removed again, so the layer scene and the saved .blend contain only the layer.

Why a bake: the layer then composes exactly like every other layer (z, opacity, 16 blend modes, effects, blur, masks, mattes, groups, rigs, `show`,
save + reopen identical) with no change to `finalize`'s view-layer builder, no lights / cameras leaking into other layers, and it is checkable frame by frame.
A view layer inside the scene would need `finalize` to know about 3D objects. Cost: one Eevee render per frame the first time (measured 120 ms per
frame at 1920 x 1080, small scene, 20 frames 2.4 s), nothing the second time. Not interactive: change the file or a parameter and the layer is rebuilt.

## `gltf_layer(name, path, rect=None, frames=None, units_px=100.0, origin=None, camera='toolkit', camera_name=None, z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None, pixelate=None, start_frame=None, unlit='auto', samples=1)`
| Parameter | Meaning |
|---|---|
| `path` | `.gltf` / `.glb`; external buffers / textures next to it are read and hashed |
| `rect` | `(x, y, w, h)` px, default the whole frame. `camera='toolkit'`: the render is that region of the toolkit's view at 1:1 pixels (a crop of the full render, tested exact). `camera='file'`: the file camera's picture stretched to the rect (keep the aspect; other aspects untested) |
| `frames` | None = scene range; int; `(first, last)` inclusive; list / range. Other frames are hidden |
| `start_frame` | scene frame where glTF time 0 plays (default first of `frames`); time = (frame - start_frame) / fps. Before it the first key holds |
| `units_px`, `origin` | `camera='toolkit'`: px per three.js unit (100) and the frame px of the three.js origin (default frame centre) |
| `camera` | `'toolkit'`: ignore the file's cameras, orthographic 1 px = 0.01 BU camera. `'file'`: the file's camera (`camera_name` = node name, default the first), importer bugs fixed (below) |
| `unlit` | `'auto'`: no lights in the file -> every Principled material becomes an Emission of its base colour (alpha kept); `True` always, `False` keep (add lights to the file) |
| `samples` | Eevee samples, 1 = hard pixel edges (deterministic, default); more also turns on a 1.5 px filter |

**Mapping** (measured, `docs/notes/threejs.md`): the importer maps glTF `(X, Y, Z)` to Blender `(X, -Z, Y)`. One parent empty over every imported root object
(`rotation_euler = (-pi/2, 0, 0)`, `location = origin px`, scale `units_px / 100`) puts a point `(X, Y, 0)` on frame pixel `(ox + units_px * X, oy - units_px * Y)`; +Z is toward the
viewer (orthographic, no foreshortening). **Camera fixes** for `camera='file'`: orthographic -> `sensor_fit = 'HORIZONTAL'`, `ortho_scale = 2 * xmag` (the importer's `2 * max(xmag, ymag)` with AUTO fit
is right only at 16:9); perspective -> `sensor_fit = 'VERTICAL'`, `angle_y = yfov`. **fps** is set on the private scene before the import (key position = seconds x fps). **Colour**: linear
`baseColorFactor` renders as its sRGB code value (Standard view transform); `KHR_materials_unlit` (three.js `MeshBasicMaterial`) is already emission + transparent. The PNGs are straight alpha RGBA.

`gltf.inspect(path)` (no Blender): cameras (type, xmag / ymag / yfov), light count, animations (name, duration), external files, unlit flag. `GltfError` (a `ValueError`) for no camera, unknown `camera_name`,
a missing sidecar file. `set_cache_dir` / `cache_dir()` (`$BLENDER2DKITS_GLTF_CACHE`, default `<temp>/blender2dkits_gltf`; the .blend references the PNGs by relative path, see `docs/reference/procedural/glsl.md`).

`readback.describe`: `kind='gltf'`, `source` = path, file sha1, camera, camera_name, units_px, origin, size, frames, start_frame, fps, unlit, samples, cache folder; plus `sequence` and the sequence timing `keys`.

## Test
`python tools/run.py tests/gltf/run.py` (hand-written glTF with 4 unlit quads and two cameras, plus a real export from three.js r187's `GLTFExporter` through `node` when the `three` npm package is found; `THREE_DIR` points at it, else that part prints SKIP):
- static quad bbox exact `(460, 240, 660, 440)`, 40000 px, colour 243 / 124 / 89 vs 243.45 / 123.55 / 89.04 (sRGB of the linear factor); front quad at z = +1 (orthographic) exact
- animated rotated quad: IoU 1.00000 / 0.99990 / 1.00000 at frames 1 / 16 / 31, centroid error 0.000 px
- fps 24 (set before import): centre x 1260 / 1360 / 1460 at t = 0 / 0.5 / 1 s, exact; `start_frame=10` correct
- `camera='file'` orthographic == toolkit camera, max diff 0.0; perspective: z = 0 quad 1:1 exact bbox, z = +1 quad scaled 10/9 (bbox within 1 px, IoU 1.00000)
- `rect` crop equals the crop of the full render (diff 0); `units_px=50, origin=(300, 300)` bbox exact
- half transparent quad over black: 122 / 94 / 45 vs 0.5 x code 121.7 / 93.8 / 44.5
- rebuild renders 0 frames; private scene and imported data gone (1 scene, 1 camera, no `Q_*` meshes); readback; save + reopen: frames identical, rows identical
- three.js export: plane bbox exact, lit `MeshStandardMaterial` box auto-converted, IoU 1.00000 / 0.99990 / 1.00000, file ortho camera == toolkit render
**Untested**: Mac / Metal, lights with `unlit=False`, skeletons, morph targets, GLB (header parsing is written, no GLB was imported), `KHR_texture_transform`, textured materials from three.js (the
notes' hand-written textured scene passed with Blender's importer; no textured scene ran through `gltf_layer`), render aspect different from the camera aspect, anti-aliased output (`samples > 1`), long animations (cost is linear in frames).

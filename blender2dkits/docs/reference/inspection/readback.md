> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.readback

Reads the scene back as plain data, so an agent sees what is there before it changes anything, and a value a person tuned by
hand in Blender can be copied back into the script. Everything is read from the objects' custom properties, materials and fcurves
(nothing is cached), so it also works on a .blend opened in a fresh Blender.

```python
from blender2dkits import readback
rows = readback.describe(sc)            # JSON-serialisable list of dicts, stacking order; groups carry "members"
print(readback.describe_text(sc))       # compact markdown table for agents
```

`describe(scene=None)` returns one row per layer or group, **back to front** (ascending `z`, then name); inside a group the
`members` list is ordered the same way. Fields that would be empty are left out (no `"masks": []`), so test for presence. Numbers are
rounded to 4 decimals (Blender stores locations as float32), frames are ints where whole. `json.dumps(rows)` always works.

## Row fields

| field | meaning |
|---|---|
| `name` | object name (unique) |
| `kind` | `image`, `color`, `gradient`, `poly`, `ring`, `line`, `text`, `sequence`, `marks` (a dot / bar layer from `mask.points_layer` / `bars_layer`), `group`; layers made by older versions (no `k2d_kind`) are recognised from their material |
| `z` | stacking order (`k2d_z`) |
| `rect` | `[x, y, w, h]` frame px, y down: the layer's own geometry (mesh bounding box) at the scene's **first frame**, i.e. with `core.key_position` keys evaluated at `frame_start` and without rig, parallax and group transforms (those are reported on their own). A group: the union of its members. Ring / line layers: their plane (the whole frame unless `bounds=`). Native text has no plane (no `rect`; see `text.x` / `text.y`) |
| `blend` | one of the 16 CSS names |
| `opacity` | number, or a keys dict (below); the material's `Opacity` node, or `k2d_opacity` for a group |
| `show` | `[[first, last], ...]` inclusive frame runs on which the layer is rendered (`core.show` / `visible`); absent = always shown, `[]` = never |
| `blur` | `[sigma_x, sigma_y]` of the `blur=` shorthand, or a keys dict for `key_blur` (isotropic sigma) |
| `soft` | `[sigma, mix]` |
| `pixelate` | `[cx, cy]` |
| `effects` | the `fx` stack in order: `{"id", "stage", "params": {name: number or keys dict}}` (`docs/reference/effects_2d/fx.md`) |
| `masks` | `{"kind": rect / ellipse / gradient / polygon / image / marks, "mode": intersect / add / subtract / exclude, "params": {...}, "source": image name}`. `params` are the mask group's inputs by their Blender names (`X Y W H Radius`, `X1 Y1 X2 Y2`, `Win X0 ...`, `Feather`, `Invert`, `Opacity`, `Smooth`, `Offset X`, `Offset Y`, `Follow`); the common ones are listed only when they differ from their default or are keyed; a keyed input is a keys dict. `Invert` / `Follow` are booleans |
| `matte` | `{"source", "mode": alpha / alpha_inverted / luma / luma_inverted, "show_source"}` |
| `group` | name of the group the layer belongs to (also on members) |
| `members` | rows of a group's members |
| `rig` | `{"anchor": [x, y]}` of an `anim.rig` pivot (frame px of the rest pose) |
| `parallax` | `anim.parallax_info`: `{"factor", "center", "keys": [[frame, pan_x, pan_y, zoom, curve], ...]}` |
| `text` | text layers: `text`, `font`, `size_px`, `engine` (`raster` / `native`), `x`, `y` (baseline anchor), `color`; `align`, `tracking`, `body`, `reveal` when set |
| `sequence` | sequence layers: the `k2d_seq_info` dict (`kind`, `files`, `first`, `last`, `start_frame`, `offset`, `hold`) |
| `source` | layers made by a builder outside `core` (`shape`, `grain`, ...): the parsed `k2d_source` JSON the builder wrote (its call parameters). Such a builder also writes its own `k2d_kind`, which is then reported as `kind` |
| `keys` | every other keyed property, `[{"path", "frames", "values", "curves"}]` (below) |
| `constraints` | constraints on the layer (`owner: "layer"`) or its `anim.rig` pivot (`owner: "rig"`): `[{"owner", "name", "type", "target", "influence"}]`; a `FOLLOW_PATH` (`anim.follow_path`) adds `follow`, `forward`, `offset` and the path curve's `eval_time` (number or keys); `key_skew` shows as `COPY_TRANSFORMS` named `k2d_skew` |
| `nla` | NLA tracks (native `comp.precomp` time remap): `[{"track", "strips": [{"action", "start", "end", "action_start", "action_end", "scale", "repeat", "reversed", "blend", "extrapolation", "keys"}]}]`; `keys` are the strip action's keys in **action** time; tracks on the pivot carry `owner: "rig"` |
| `procs` | the `anim` procedural-call log (`k2d_anim_procs`: stagger / wiggle / loop / follow_path), a record only; the live state is the modifiers and constraints |

A keys dict may also carry `modifiers`: the F-curve modifiers of its component fcurves, `[{"index", "type", <plain settings>}]`
(`NOISE` = `anim.wiggle`, `CYCLES` = `anim.loop`, `LIMITS`, ...). `describe_text` marks them as `path~noise`; `to_script` leaves a
TODO for them (it does not re-emit modifiers, constraints or NLA).

### Keys

A keyed value is `{"frames": [...], "values": [...], "curves": [...]}`: one value per key, and `curves[i]` = the easing of the segment
`frames[i] -> frames[i + 1]` (so `curves` is one entry shorter than `frames`). A curve is `"step"` (hard cut, the toolkit default),
`"linear"`, a CSS name (`"ease"`, `"ease-in"`, `"ease-out"`, `"ease-in-out"`), or `[x1, y1, x2, y2]` for any other cubic-bezier; `"bezier"`
means Blender's own automatic handles (a key made by hand, not a CSS curve) and any other Blender interpolation is reported by its
lower-case name. They are read from `k2d_anim_curves` (what `anim` / `fx` / `Mask.key` wrote); when that is missing, the handle formula
of `docs/reference/motion/anim.md` is inverted (`x1 = (hr.x - f0) / (f1 - f0)`, `y1 = (hr.y - v0) / (v1 - v0)`, likewise `x2`, `y2` from the next key's left
handle; FREE handles only), so keys edited or copied elsewhere still read back. A segment whose value does not change has no readable
curve and reads `"linear"`.

`keys[*].path` names (values are in the unit you key them with):

| path | values |
|---|---|
| `position` | `[x, y]` px, exactly what `core.key_position(layer, x, y, frame)` was given (rect layers: top-left; poly layers and groups: offset) |
| `rig.position` | `[x, y]` px of the pivot (the anchor moved by `anim.key_position`) |
| `rig.rotation` | degrees clockwise |
| `rig.scale` | `[sx, sy]` |
| `<Node>.<Input>` | a keyed node input of the layer's material, by node and socket name: `Stroke.R`, `Stroke.Width` (rings and lines), the text reveal / body nodes, ... |
| anything else | the raw Blender data path (a sequence's own timing nodes are left out: `sequence` describes it) |

Opacity, blur, effect parameters and mask inputs are not repeated in `keys`; they carry their keys inline. Visibility keys are `show`,
the parallax empty's keys are summarised by `parallax`.

## Example

```
| name | kind | z | rect | blend | opacity | effects | notes |
|---|---|---|---|---|---|---|---|
| bg2 | color | 1.5 | 10,10,100,60 | normal | 1 |  | pixelate 4,2 |
| hero | image | 2 | 40,40,200,120 | screen | keyed(3) | saturate(keyed(2)) hue_rotate(20) blur(6,6) | blur keyed(2); soft 3,0.5 |
| G | group | 3 | 300,40,260,290 | multiply | keyed(2) | grayscale(keyed(2)) pixelate(4,4) |  |
| G/grad | gradient | 3 | 300,40,200,100 | normal | 1 |  | mask rect; mask ellipse(subtract); keys position |
| ring | ring | 5 | 0,0,640,360 | normal | 1 |  | rig@100,250; keys rig.scale,rig.rotation,Stroke.R |
| line | line | 6 | 0,0,640,360 | normal | 1 |  | matte ms luma; parallax f=0.5 |
| txt | text | 7 | 203,300,43,30 | normal | 1 | invert(1) | show 3-5,9,12; 'Hi' IBM Plex Mono 40px raster |
```

`describe_text` shows group members as `group/name`; `keyed(n)` = n keys (use `describe` for them). One row of `describe` (the `hero` row above):

```json
{"name": "hero", "kind": "image", "z": 2, "rect": [40.0, 40.0, 200.0, 120.0], "blend": "screen",
 "opacity": {"frames": [1, 10, 20], "values": [0.0, 1.0, 0.5], "curves": ["ease-in-out", [0.2, 0.9, 0.7, 0.1]]},
 "blur": {"frames": [1, 10], "values": [3.0, 8.0], "curves": ["linear"]}, "soft": [3.0, 0.5],
 "effects": [
   {"id": "saturate", "stage": "shader",
    "params": {"amount": {"frames": [1, 20], "values": [1.2, 2.0], "curves": ["ease-out"]}}},
   {"id": "hue_rotate", "stage": "shader", "params": {"angle": 20.0}},
   {"id": "blur", "stage": "comp", "params": {"sigma_x": 6.0, "sigma_y": 6.0}}]}
```

A ring layer with a rig and keys:

```json
{"name": "ring", "kind": "ring", "z": 5, "rect": [0.0, 0.0, 640.0, 360.0], "blend": "normal", "opacity": 1.0,
 "rig": {"anchor": [100.0, 250.0]},
 "keys": [{"path": "rig.scale", "frames": [1, 10, 20], "values": [[1.0, 1.0], [1.5, 1.5], [2.0, 2.0]], "curves": ["linear", "ease-out"]},
          {"path": "rig.rotation", "frames": [1, 20], "values": [0.0, 45.0], "curves": ["linear"]},
          {"path": "Stroke.R", "frames": [1, 10], "values": [50.0, 80.0], "curves": ["step"]}]}
```

## diff: what a person changed by hand

```python
changes = readback.diff(script_scene, "tuned.blend")     # a, b: scene | .blend path | .json path / JSON text | describe rows | None
print(readback.diff_text(script_scene, "tuned.blend"))   # compact table; also takes the list diff returned
```

`diff(a, b=None, tol=5e-5)` returns `[{"layer", "path", "before", "after", "op"}]` (`b=None` = the current scene). A `.blend` path is read by a
separate background Blender (`bpy.app.binary_path`, factory settings), so the running session is not touched and no files are left behind.
Layers (and group members) are matched by name; `op` is `changed`, `added` or `removed`.

| change | entry |
|---|---|
| a value changed | `path` is the row path: `opacity`, `blend`, `rect`, `effects[1].params.amount`, `masks[0].params.Feather`, `keys[position].values[2]`. `effects` / `masks` are matched by index, `keys` by their own `path` label. Vectors (`rect`, `blur`, a position value) are compared and reported whole |
| a keyed value, same frames | one entry per changed `values[i]` / `curves[i]`, e.g. `opacity.curves[0]`: `"ease"` -> `"ease-in"` |
| a keyed value, other frames (key added / removed / moved) | one entry at the keyed value (`opacity`, `blur`, `keys[position]`), before / after = the whole keys dicts, plus `"note": "keys added at [5], removed at []"` |
| a field appears / disappears (`matte`, `masks[1]`, `keys[rig.scale]`) | `op` `added` / `removed`, `None` on the missing side |
| a layer appears / disappears | `path == ""`, `op` `added` (row in `after`) / `removed` (row in `before`) |

A group's `rect` is derived from its members and is not compared. Numbers closer than `tol` are equal (rows are rounded to 4 decimals, so the
smallest real difference is 0.0001). `diff_text` prints one line per change (`| layer | path | before | after |`) or `(no differences)`.

Use: the script builds the scene; a person tunes the saved .blend; `diff(scene_from_script, "tuned.blend")` lists exactly the edited values, which
then go back into the script (SKILL.md section 7).

## to_script: rows back to Python

```python
src = readback.to_script(sc)               # or to_script(rows); rows alone carry no colours / image paths (placeholders, marked TODO)
exec(compile(src, "rebuild.py", "exec"))   # resets Blender with core.new_scene and rebuilds the supported subset
```

`to_script(src, style="calls", scene=None)` returns Python source made of public toolkit calls. **For the supported subset, `describe` of the
rebuilt scene equals the rows** (tested on a scene with every item below, rebuilt from the scene and from its rows alone).

Emitted: `core.new_scene` (name, frame range, size, fps from the scene; a TODO line when only rows are given), `core.color_layer` /
`core.image_layer` (rect, z, opacity, blend, `blur=` / `soft=` / `pixelate=`, `effects=[fx.Effect(id, {...})]`), `core.group` (members, same
fields), then per layer: `mask.add_mask` for rect / ellipse / gradient masks (mode, follow, feather, invert, opacity, smooth, offset, radius;
keyed inputs through `Mask.key(..., curve=)`), keyed opacity (`anim.ease` on the opacity socket; groups: `core.key_opacity`), keyed effect
parameters (`fx.of(L)[i].ease` / `.key`), keyed blur (`core.key_blur`), `core.show`, position keys (`core.key_position`, or `anim.ease` on
`location` for easing curves), `anim.rig` + `anim.key_scale` / `key_rotation` / `key_position` with their curves, and at the end `core.matte` and
`anim.parallax` (layers with the same camera keys share one call). Group opacity, blur and position keys take only `step` and `linear` through
`core`; other curves become a TODO line (position keys use `anim.ease` instead, which takes any CSS curve).

Colours and image paths are not in the rows. With a scene (`to_script(sc)` or `scene=`) they are read from its materials (best effort: a colour
behind a shader-effect chain is found in the effect scaffold; if not found, a TODO); without a scene a grey colour / a 4x4 zero image stands in
and the line carries `# TODO: color (not in the rows)`.

Not rebuilt, each as `# TODO: <layer>.<path> = <value> (<reason>)` (the value is the row's own JSON, so nothing is lost): layers of kind
gradient / poly / ring / line / text / sequence / marks / shader and any `source` layer (their builder arguments are not in the rows); a group
whose members are all of those; polygon / image / marks masks; keys on node sockets (`Stroke.R`, ...) and raw Blender paths (`rotation_euler`);
`text`, `sequence`, `source` fields; effects of an unregistered custom `fx`; curves no public call can take (Blender's automatic `bezier`
handles). A skipped mask shifts the `masks[i]` index of the later ones in the rebuilt layer.

Tests: `python tools/run.py tests/readback_diff/run.py`.

## Notes and limits

- `rect` is not the position on a given frame: read `position` / `rig.*` / `parallax` for the motion.
- Effects from a custom `fx.register` that is not imported in this session read back with `"stage": "?"` and their stored parameters.
- Masks: a polygon / image / marks mask has its baked image's name in `source`; the polygon points themselves are not stored in a readable form
  (the baked signed-distance image covers the bounds in `X Y W H`).
- Layers are objects with `k2d_z` in the scene; helper empties (pivots, parallax) are not rows. Layers made by `core` since this module
  was added carry `k2d_kind`; older ones are inferred.
- Tests: `python tools/run.py tests/readback/run.py` (a scene using most features, easing read-back of 9 named / tuple curves with and
  without `k2d_anim_curves`, JSON, save + reopen in a fresh Blender gives identical rows).

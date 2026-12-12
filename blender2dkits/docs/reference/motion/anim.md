# blender2dkits.anim

For motion presets, AE influence, editable bounce and curve previews, see [Choosing a motion curve](curves.md).

Anchored scale / rotation / position, CSS-style easing, multiplane parallax, procedural helpers (stagger, wiggle, loop, follow_path, skew, shake) and parenting on top of `core` keyframes.

```python
from blender2dkits import core, anim
L = core.image_layer('card', 'card.png', (500, 300, 240, 120), z=3)
anim.key_scale(L, 1, 1, 1, anchor=(500, 300))                 # anchor = frame px in the layer's rest pose
anim.key_scale(L, 1.5, 1.5, 20, curve='ease-out')
anim.key_rotation(L, 0, 1); anim.key_rotation(L, 45, 20, curve='ease-in-out')   # clockwise degrees, same anchor
anim.key_position(L, 500, 300, 1); anim.key_position(L, 700, 260, 20, curve=(0.2, 0.9, 0.7, 0.1))
anim.ease(L.opacity_socket, 'default_value', [(1, 0.0), (10, 1.0)], 'ease')        # node-socket property
anim.ease(L.obj, 'location', [(1, (0, 0, 0)), (30, (4, 0, 0))], ['ease-in', 'step'])   # per-segment curves
```

## Easing
Curves: `'linear'`, `'ease'` (.25,.1,.25,1), `'ease-in'` (.42,0,1,1), `'ease-out'` (0,0,.58,1), `'ease-in-out'` (.42,0,.58,1),
`'step'` (hold the start value until the next key, = CSS step-end), a tuple `(x1, y1, x2, y2)` or `'cubic-bezier(x1,y1,x2,y2)'`
(x within 0..1, y may overshoot). The curve of a key is the timing function of the segment that starts at that key.

**Exact mapping, no baking.** For a segment (f0, v0) -> (f1, v1) the first key's right handle goes to
`(f0 + x1 (f1-f0), v0 + y1 (v1-v0))` and the second key's left handle to `(f0 + x2 (f1-f0), v0 + y2 (v1-v0))` (FREE handles). Blender
solves x(s) = frame on that cubic and returns y(s): the CSS definition. `step` = CONSTANT, `linear` = LINEAR. Curves are remembered in
the ID property `k2d_anim_curves`, so inserting more keys later keeps every handle right.

| function | description |
|---|---|
| `ease(target, data_path, keys, curve='ease-out')` | `keys=[(frame, value), ...]`; value number or tuple (array properties: `location`, `scale`, ...). `curve`: one curve or a list per segment. target: Layer / object / ID / node socket (`data_path='default_value'`; `layer.opacity_socket`) |
| `cubic_bezier_value(curve, t)` / `parse_curve(curve)` | CSS reference value at progress t; normalise a curve |
| `PRESETS` | name -> curve |
| `in_hold_out(target, prop, frames, values, curves=('ease-out-expo', 'drift', 'ease-in-cubic'))` | 进场、停留、出场一次打好，见下 |
| `ease_lens(camera, keys, curve='cinema', optical=True, step=1)` | 相机焦距，按 1/lens 走曲线，见下 |

`curve=` 可以是 `curves.PRESETS` 里的任何名字（`ease-out-expo`、`pop`、`cinema`……）、Blender 原生名（`back-out`、`elastic-out`）、4 元组或 `cubic-bezier(...)`；
先选用途再选曲线：`docs/reference/motion/curves.md`。**默认不缓动**：`key_scale / key_rotation / key_position` 不写 `curve=` 就是 `linear`，`ease` 默认 `ease-out`（CSS，偏软，PV 进场请换 `ease-out-expo` / `cinema`）。

**一条轨迹过好几个关键帧，用 `curve='smooth'`。**
- CSS 缓动每段各算各的，`ease-out` 一族每段结尾速度为 0。连着摆，图层会在每个关键帧上刹停再起步，`keyframe_check` 会报 `chained_stop_reaccel`。
- `'smooth'` 按前后关键帧取速度：同向时取两侧较慢那段的平均速度，转向时为 0。关键帧两侧速度相同，段内不掉速，不冲过关键帧。
- 轨迹上每一段都写 `'smooth'`，才能全程连续。单独一段等于匀速。
- 多层共用一股动势（远慢近快、反向层），或者跨切点接着走，用 `docs/reference/motion/shared_motion.md` 的 `shared_motion.drive`。

### in_hold_out：进场、停留、出场
```python
anim.in_hold_out(title, 'location', frames=(1, 20, 150, 166),
                 values=((-6, 0, 0), (0, 0, 0), (.4, 0, 0), (7, 0, 0)),
                 curves=('ease-out-expo', 'drift', 'ease-in-cubic'))
```
`frames=(起, 到位, 离开, 终)`，`values=(起值, 到位值, 离开值, 终值)`，四个关键帧三段曲线：起到到位是进场，到位到离开是停留（两个值相同就是纯停留，略有差别就是慢漂），离开到终是出场。
`curves` 三项各管一段，默认进场 `ease-out-expo`、停留 `drift`、出场 `ease-in-cubic`。60 fps 下进场 14–24 帧、出场 8–14 帧比较利落。值可以是数，也可以是元组（`location`、`scale`）。帧不递增或个数不对会 `ValueError`。返回被打关键帧的对象。
停留段同一个属性上的别的动效（`wiggle`、`loop`）照常叠加。

### 3D 物体和相机
`ease` 对任何 ID 都能用，包括 3D 物体和它们的数据：相机的 `location` / `rotation_euler`、`camera.data` 的 `lens`、灯的 `energy`。运镜用 `cinema` 一族：
```python
anim.ease(cam, 'location', [(1, (0, -10, 2)), (73, (0, -4, 2))], 'cinema')   # 与 curves.value('cinema', t) 逐帧相差 1.6e-6
anim.ease_lens(cam, [(1, 24), (73, 50)], 'cinema')                           # 1/lens 走曲线，每帧一个线性关键帧
```
`ease_lens(optical=False)` 则只在 `lens` 上用曲线（两个关键帧、手柄可在图表编辑器里改）。

### 一个坑：线性段或 step 段旁边的贝塞尔段
Blender 重算手柄时，一个关键帧一边是 FREE 手柄、一边是自动手柄，会把 FREE 那边改歪。以前 `['ease-out-expo', 'linear', 'ease-in-cubic']` 这样的列表，贝塞尔段会走样（最大差 3% 的值域）。
`ease` 现在把 `linear` / `step` 段两端的手柄也设成 FREE，三段都和 `curves.value` 对得上（`tests/anim/run.py` 第 4 节）。

## Key functions: one convention (table)
Convention (`CONTRACT.md`): `key_<thing>(target, <value(s)>, frame, curve=None)`. `curve=` = CSS easing of the segment that STARTS at this
key; none = hard cut (exception: `anim.key_scale / key_rotation / key_position` default to `curve='linear'`, as before; pass `'step'` for a
cut). `interpolation=` ('CONSTANT' / 'LINEAR' / 'BEZIER') is accepted by every `core` / `mask` key function; with `curve=` it raises
`ValueError`. Several optional values: keyword values and `frame=` as keyword (the old frame-second form keeps working).

| function | signature | units | `curve=` |
|---|---|---|---|
| `core.key` | `(target, prop, value, frame, interpolation=None, curve=None)` | RNA units | yes |
| `core.key_opacity` | `(target, value, frame, interpolation=None, curve=None)` layer or group | 0..1 | yes |
| `core.key_blur` | `(target, sigma_px, frame, interpolation=None, curve=None)` | px sigma | yes |
| `core.key_position` | `(target, x, y, frame, interpolation=None, curve=None)` | px, layer's own frame (rect: top-left; poly / group: offset); warns on a rigged layer | yes |
| `core.key_offset` | `(target, dx, dy, frame, interpolation=None, curve=None)` | px offset from the authored position, layer's own frame | yes |
| `core.key_ring` | `(layer, frame=, cx= cy= r= width= opacity= dash_count= dash_duty= dash_phase=, interpolation=None, curve=None)`; also `(layer, frame, ...)` | px | yes |
| `core.key_line` | `(layer, frame=, p1= p2= width= opacity= dash_pitch= dash_duty= dash_phase=, interpolation=None, curve=None)`; also `(layer, frame, ...)` | px | yes |
| `core.key_table` | `(target, prop_or_socket, {frame: value}, interpolation=None, curve=None)` | per property | yes (every segment) |
| `mask.Mask.key` | `(name, value, frame, interpolation=None, curve=None)` | group input units | yes |
| `Mask.key_offset / key_feather / key_opacity` | `(dx, dy | value, frame, interpolation=None, curve=None)` | px / px / 0..1 | yes |
| `Mask.key_window` | `(frame=, x0= x1= y0= y1=, interpolation=None, curve=None)`; also `(frame, ...)` | px | yes |
| `shape.key_radial` | `(layer, center, radius, frame, curve=None)`, keywords `(layer, center=, radius=, frame=)`, legacy `(layer, frame, center=, radius=)` | px | yes |
| `shape.key_stop` | `(layer, i, color, frame, curve=None)`, keywords `(layer, i, color= alpha= position=, frame=)`, legacy `(layer, i, frame, color=...)` | colour / 0..1 / fraction | yes |
| `shape.key_trim` | `(layer, start, end, frame, curve=None)` | fractions of path length | yes |
| `shape.key_stroke_width` | `(layer, width, frame, curve=None)` | px | yes |
| `shape.key_color` | `(layer, 'fill'/'stroke', color, frame, curve=None, alpha=None)` | colour | yes |
| `anim.key_scale` | `(layer, sx, sy, frame, anchor=None, curve='linear')` | factor, about anchor px | yes (default linear) |
| `anim.key_rotation` | `(layer, degrees, frame, anchor=None, curve='linear')` | degrees clockwise | yes (default linear) |
| `anim.key_position` | `(layer, x, y, frame, anchor=None, curve='linear')` | frame px of the anchor | yes (default linear) |
| `anim.key_skew` | `(layer, sx_deg, sy_deg, frame, curve=None, anchor=None)` | degrees (CSS skew), about the anchor | yes |
| `anim.ease` | `(target, data_path, keys, curve='ease-out')` | any property | per-segment list |
| `fx.Handle.key` | `(param, value, frame, curve=None)` | per parameter | yes |
| `core.show` / `core.visible` | `(target, frames ...)` visibility cuts | frames | no (always a hard cut) |

## Clearing keys
```python
res = anim.clear_keys(L, 'rig.rotation')               # a path read from readback.describe(...)[i]['keys'][j]['path']
anim.clear_keys(L, 'Stroke.Width', hold='first')       # '<Node>.<Input>' of the layer's material
anim.clear_keys(mask_handle, 'Feather')                # a Mask (or any node): its input name
anim.clear_keys(L.opacity_socket)                      # one node socket
anim.clear_keys(L)                                     # everything keyed on the layer, its pivot and its material
```
`clear_keys(target, path=None, hold='last')` removes the fcurves (all components of an array property) and the matching `k2d_anim_curves`
entries, and the drivers on the same property, then returns `[{'path', 'data_path', 'id', 'frames', 'held'}]` (`[]` when the property was not
keyed; `held` = the value left on the property).
- **target:** a `Layer` / `Group` / object (its own keys, its `anim.rig` pivot, its material), a material, a node tree, a node, a `mask.Mask`
  (that node) or one node socket (`path` None or `'default_value'`). The parallax empty is not covered: call `parallax` again.
- **path:** the names `readback.describe` reports in `keys[*].path` (`position`, `rig.position`, `rig.rotation`, `rig.scale`,
  `<Node>.<Input>`), plus the three it shows as fields of the row: `'Opacity'` (a group's `k2d_opacity` too), `'blur'` (keyed `key_blur`),
  `'show'` (both visibility keys). A raw Blender data path also works (`'location'`, `'["k2d_fx_1_amount"]'`,
  `'nodes["X"].inputs[2].default_value'`; `location` here is the object's, the pivot's is `rig.position`). For a node / mask target use the
  input name (`'Feather'`); the returned `path` is then `<Node>.<Input>`, as `describe` would print it. An unknown path raises `ValueError`
  listing the keyed paths; a known but unkeyed one returns `[]`.
- **Value left behind:** `hold='last'` (default) = the value of the last key; `'first'`; `'current'` = the curve at the scene's current frame;
  or a frame number. It is written explicitly onto the property, so it does not depend on what the depsgraph evaluated last, and it is
  saved with the file. The unit is the stored one (Blender radians for `rotation_euler`, BU for `location`).
- Tested (`tests/clear_keys`): about a dozen properties keyed; clearing one at a time leaves the others, their `k2d_anim_curves` entries and the
  `describe` rows intact; held values for all four modes; a driver goes with its property; after save + reopen in a fresh Blender `readback`
  no longer lists the cleared path and no stored curve is left without its fcurve.
- `fx` parameters have their own `Handle.clear_keys(param)`; the raw path form above clears them here too.

## Anchored transforms
`key_scale(layer, sx, sy, frame, anchor=None, curve='linear')`, `key_rotation(layer, degrees, frame, anchor=None, curve='linear')`,
`key_position(layer, x, y, frame, anchor=None, curve='linear')` (puts the ANCHOR at (x, y)), `rig(layer, anchor=None)`, `anchor_of(layer)`.
Implementation: a pivot empty `<layer>.xform` at the anchor, in the scene's master collection, with the layer object parented to it (parent
inverse = rest pose, so creating the rig moves nothing). The empty holds the keys, hence scale, rotation and position compose exactly at
every frame, with any curves, and a rotation about a point away from the layer travels on its true arc.
- `anchor` is in frame px (y down) of the layer's rest position; default = centre of the layer's bounding box. It is fixed by the first
  call; a different anchor later raises `ValueError`.
- Rotation: degrees clockwise on screen. Scale is applied before rotation (about the anchor, in layer axes).
- `core.key_position` still works on the layer object but then offsets inside the rotated/scaled frame (and warns once per session on a rigged layer); use `anim.key_position` to move on screen, `core.key_offset` for a deliberate offset in the layer's own frame.
- Works for rect, poly, image, and passes (blend modes / blur layers: the empty is in the master collection, visible to every pass).
- Text layers: `text.refresh_text` (also an engine switch, which replaces the object) keeps the pivot, the parent inverse
  and the group; the very same pivot empty stays between group and layer (tested).

## Groups and rigs (either order)
Hierarchy: `[outer group empty ->] pivot -> layer`, and for a group: `[outer group empty ->] pivot -> group empty -> members`.
- `core.group` of an already rigged layer parents its pivot to the group; `rig` / `key_*` of a layer already in a group inserts
  the pivot between layer and group. Both orders give the same hierarchy and pixel-identical frames (tested). Any other
  parent still raises `ValueError('... already has a parent')`.
- `key_scale / key_rotation / key_position / rig / anchor_of` accept a `Group` (or its object): the whole group is scaled,
  rotated or moved about `anchor` (frame px of the rest pose; default = centre of the bounding box of all members, nested groups
  included). Nested groups compose (inner pivot first). The anchor is in the rest frame, whatever the groups above do.
- Keep a group's scale uniform if its members are rotated (otherwise the non-uniform scale shears them, as in any Blender
  parent chain); a group with non-uniform scale and unrotated members stays a rectangle.
- `core.key_position(group, ...)` offsets inside the pivot's rotated/scaled frame once the group is rigged; use `anim.key_position`.
- Group opacity / blend / blur / matte are unaffected by pivots: they act on the composited group result.

## Multiplane parallax (virtual camera)

To specify the subject and its screen placement at each beat, generate `camera_keys` with [framing.focus_keys](framing.md).
No real perspective: a virtual camera move (pan + zoom) is turned into one 2D transform per layer or group.

```python
sky  = core.image_layer('sky',  'sky.png',  (0, 0, 1920, 1080), z=1)
hill = core.image_layer('hill', 'hill.png', (0, 500, 1920, 580), z=2)
hero = core.image_layer('hero', 'hero.png', (800, 300, 300, 600), z=3)
rock = core.image_layer('rock', 'rock.png', (100, 700, 400, 380), z=4)
anim.key_scale(hero, 1, 1, 1, anchor=(950, 900)); anim.key_scale(hero, 1.1, 1.1, 30)    # own animation: still works
anim.parallax([(sky, 0), (hill, 0.4), (hero, 1), (rock, 1.8)],
              [(1, 0, 0, 1.0, 'ease-in-out'), (60, 240, -80, 1.5, 'ease-out'), (90, 160, 0, 1.2)])
```
`parallax(layers, camera_keys, center=None)` -> list of parallax empties; `parallax_info(layer)` -> `{'factor', 'center', 'keys'}` or `None`.
- `layers`: `[(layer_or_group, factor), ...]`. `camera_keys`: `[(frame, pan_x, pan_y, zoom[, curve]), ...]`; pan in frame px (y down, 0 = rest),
  zoom 1 = rest, `curve` = CSS easing of the segment starting at that key (same names as `ease`; default `'linear'`, `'step'` = hard cut).
  `center` = zoom centre in frame px, default the middle of the render frame.
- Formula, per layer with factor `f`, pan `P`, zoom `Z` at a frame; a rest-pose frame point `p` goes to

      s  = 1 + (Z - 1) f
      p' = center + s (p - center) - P f

  `f = 1` moves with the scene, `f = 0` stays fixed on screen (sky), `0 < f < 1` slower (far), `f > 1` faster (near). Pan and zoom are
  interpolated linearly in value and eased in time (the same curve for both), so every frame, not just the keys, follows the formula.
  Before the first key the first value holds, after the last key the last value (constant extrapolation).
- Composition with the layer's own animation: each target gets one extra OUTER empty `<name>.parallax` at `center`, in the master
  collection. Hierarchy: `[group empty ->] parallax -> [anim pivot ->] layer` (for a group: `parallax -> [pivot ->] group empty -> members`).
  It holds only the camera-derived `location` and `scale` keys. The layer's own keys (`core.key_position`, `anim.key_*` on the anim pivot,
  opacity, ...) are not touched, so they work before or after `parallax` and in either order with `core.group` / `anim.rig`: the own
  motion is carried and zoomed by the parallax empty, i.e. the final point is `parallax(own(p))` (tested). `anim.rig` and `core.group`
  know about the parallax empty (`core.PARALLAX_PROP`, `core._top`) and keep it outermost.
- Keys are written with the camera key's curve (exact CSS mapping as in `ease`); calling `parallax` again on a target replaces its parallax
  keys (the centre is fixed by the first call, a different one raises `ValueError`). A `ValueError` is also raised for no keys or a scale
  `s <= 0` at a key.
- Custom props (read back with `parallax_info`): on the empty `k2d_parallax_factor`, `k2d_parallax_center`, `k2d_parallax_keys` (JSON
  `[[frame, pan_x, pan_y, zoom, curve], ...]`); on the layer / group `k2d_parallax_rig` (empty name).
- Limits: zoom is interpolated linearly in value (not exponentially, so a long zoom feels slightly fast at the end); one centre per call; the
  same scale on x and y; layer blur sigma and stroke width are in screen px and do not zoom (group / layer blur is applied after the
  transform); a layer can have one parallax (nested: put it in a group and give the group its own parallax with its own factor); no
  depth-of-field, occlusion or perspective.

## 程序化动画：stagger、wiggle、loop、follow_path、key_skew

这几个函数都用 Blender 自己的机制来做，人打开 .blend 就能在界面里改：

| 函数 | Blender 里是什么 | 人在哪里改 |
|---|---|---|
| `stagger` | 普通关键帧 | 时间线、曲线编辑器 |
| `wiggle` | F 曲线的 **Noise** 修改器 | 曲线编辑器 > 侧栏 > Modifiers |
| `loop` | F 曲线的 **Cycles** 修改器 | 同上 |
| `follow_path` | 枢轴空物体上的 **Follow Path** 约束 + 一条贝塞尔曲线物体 `<层名>.path` | 约束面板；曲线可以进编辑模式改点；曲线的 Path Animation 里的 `Evaluation Time` 管时间 |
| `key_skew` | 层上的自定义属性 `k2d_skew_x` / `k2d_skew_y`（度）+ 驱动器 + Copy Transforms 约束 | 物体属性 > Custom Properties，或曲线编辑器 |

每次调用还会在目标上记一条 JSON 日志 `k2d_anim_procs`，用 `anim.procs(target)` 读。它只是日志，真正起作用的是上面的修改器和约束。

```python
from blender2dkits import core, anim
cards = [core.image_layer(f'c{i}', f'card{i}.png', (100 + 220 * i, 400, 200, 120), z=i + 1) for i in range(5)]
anim.stagger(cards, [('opacity', 0, 0, 'linear'), ('opacity', 1, 8)], every=3, order='center')   # 中间先出
anim.wiggle(cards[0], 'position', (20, 10), 2, (1, 90), seed=3)          # 像 AE 的 wiggle(2, 20)
anim.key_position(cards[1], 320, 460, 1); anim.key_position(cards[1], 420, 460, 31)
anim.loop(cards[1], 'rig.position', 'pingpong')                           # 来回播，一直播
anim.follow_path(cards[2], 'M 100 900 C 600 500 1300 1100 1800 600', (1, 60), curve='ease-in-out', orient=True)
anim.key_skew(cards[3], 0, 0, 1, curve='ease-out'); anim.key_skew(cards[3], 20, 0, 15)   # CSS skew(20deg, 0)
```

### stagger：同一组关键帧，每层错开一点
`stagger(layers, key_fn, every=1, start=None, order='index', seed=0)` → `[(layer, 起始帧), ...]`（按输入顺序）。

- 第 i 层的起始帧 = `start + rank[i] * every`。`start` 默认是场景第一帧。`every` 可以是小数。
- `key_fn` 两种写法：
  - 函数 `key_fn(layer, frame)`，在 `frame` 附近写关键帧；
  - 数据列表 `[(prop, value, at[, curve]), ...]`，`at` = 起始帧之后第几帧。`prop` 可以是：

| prop | value | 调的函数 |
|---|---|---|
| `'opacity'` | 0..1 | `core.key_opacity` |
| `'blur'` | σ px | `core.key_blur` |
| `'offset'` | (dx, dy) px | `core.key_offset` |
| `'position'` | (x, y) 锚点 px | `anim.key_position` |
| `'scale'` | s 或 (sx, sy) | `anim.key_scale` |
| `'rotation'` | 度，顺时针 | `anim.key_rotation` |
| `'skew'` | (sx, sy) 度 | `anim.key_skew` |

  不写 `curve` 就用那个函数自己的默认（`core.*` 硬切，`anim.key_*` 线性）。
- `order`：

| order | rank[i] | 效果 |
|---|---|---|
| `'index'` | i | 从第一个开始 |
| `'reverse'` | n-1-i | 从最后一个开始 |
| `'center'` | \|i-(n-1)/2\| 减去它的最小值 | 中间先动（偶数个时中间两个一起） |
| `'edges'` | 最大值减去 \|i-(n-1)/2\| | 两头先动 |
| `'random'` | `perm = list(range(n)); random.Random(seed).shuffle(perm)`，第 k 个 perm[k] 的 rank 是 k | 随机，同一 seed 结果固定 |
| 数字列表 | 你给的 | 自己定 |

- 纯计算：`stagger_frames(n, every, start, order, seed)` 只返回起始帧列表，不动场景。

### wiggle：Noise 修改器
`wiggle(target, prop, amplitude, frequency, frames=None, seed=0, octaves=1, amp_mult=0.5)` → Noise 修改器列表。

看起来像 AE 的 `wiggle(freq, amp, octaves, amp_mult)`，数值不逐位一样。参数这样换算（在 Blender 5.3 上量过：新噪声，depth 0，strength 1 时峰值约 ±0.33，每 `scale` 帧穿过均值约 1.5 次）：

| Noise 修改器 | 取值 |
|---|---|
| Blend Type | `Replace`（噪声以原曲线为中心） |
| Strength | `3 × amplitude`（峰值约等于 amplitude；位置要乘 0.01 换成 BU，旋转换成弧度） |
| Scale | `1.5 × fps / frequency` 帧（每秒约 frequency 次摆动） |
| Phase | `1 + 10 × seed + 3 × 通道`（x、y 各一条不同的噪声） |
| Offset | 0 |
| Depth | `octaves - 1` |
| Lacunarity / Roughness | 2 / `amp_mult` |
| Restrict Frame Range | `frames=(first, last)` 时打开，范围就是这两帧；`None` = 一直有 |

- `prop`（目标是层或组）：`'position'`（锚点 px，`amplitude` 可写 (ax, ay)，通道 0/1）、`'x'`、`'y'`、`'rotation'`（度）、`'scale'`（倍数，x、y 用同一条噪声，所以等比）、`'opacity'`（另加一个 Limits 修改器把值夹在 0..1）。位置、旋转、缩放挂在 `anim.rig` 的枢轴上。
- 其他目标（物体、ID、节点接口）：`prop` 写 RNA 路径，数组属性每个分量一个通道，`amplitude` 可以每个分量一个值，单位是 Blender 自己的。
- 噪声叠在原来的动画上（原来的关键帧还在）。属性还没有关键帧时，先在第一帧打一个常量关键帧当底。再调一次会替换工具包加的噪声。
- 期望值请直接问 Blender：`fcurve.evaluate(frame)` 已经包含修改器。

### loop：Cycles 修改器
`loop(target, prop=None, mode='repeat', count=None)` → `[{'path', 'data_path', 'id', 'mode', 'count'}]`。`loop_info(target)` 从修改器本身读回（人手加的也能读到）：`[{'path', 'data_path', 'mode', 'count', 'span'}]`。

| mode | Cycles 设置 | 对应 |
|---|---|---|
| `'repeat'` | After Mode = Repeat Motion | AE `loopOut('cycle')`，Remotion `<Loop>` |
| `'offset'` | Repeat with Offset | AE `loopOut('offset')`：每轮接着上一轮的终点 |
| `'pingpong'` | Repeat Mirrored | AE `loopOut('pingpong')` |
| `None` | 删掉循环 | |

- `prop`：`None` = 目标上所有带关键帧的属性；或者 `readback` 里的路径名，和 `clear_keys` 一样（`'rig.position'`、`'Opacity'`、`'<Node>.<Input>'`、原始数据路径）。
- 一轮 = 这条曲线第一个关键帧到最后一个关键帧，周期 P = last - first。
- `count` = 总共播几轮（含第一轮，同 Remotion `times`），`None` = 一直播。Blender 的做法：第 n 轮占 (first + nP, first + (n+1)P]，**每轮的最后一帧显示这一轮的终值**（repeat 时 last 那帧是终值，下一帧直接跳到第二个关键帧的位置；想要无缝循环，让最后一个关键帧的值等于第一个）。播完 `count` 轮以后停在**最后一个关键帧的值**；pingpong 播偶数轮时这里会跳一下，用奇数轮或 `None` 就不会。
- 关键帧本身没变：`readback.describe` 列第一轮的关键帧，循环写在那条 `keys` 的 `modifiers` 里（`CYCLES`，带前后模式和次数）；`wiggle` 的 `NOISE` 也在那里，`follow_path` / `key_skew` 的约束在行的 `constraints` 里，调用记录在 `procs` 里。也可以用 `loop_info`。

### follow_path：Follow Path 约束
`follow_path(layer, d_or_points, frames, curve=None, orient=False, offset=0, anchor=None, duration=100)` → 曲线物体。

- `d_or_points`：SVG 路径字符串（`shape.parse_path` 认的命令都行，弧线转成三次贝塞尔）或点列表 `[(x, y), ...]`（直线段）。变成一条贝塞尔曲线物体 `<层名>.path`，渲染时隐藏。有 `Z` 的子路径是闭合的（cyclic）；有好几段子路径时只用第一段，并警告。
- 锚点（`anim.rig`，默认层的中心）的枢轴上加约束 `k2d_follow`，枢轴自己的 x、y 位置设成 0，所以锚点正好落在曲线上。
- 时间：曲线的 `eval_time`（Path Animation，`path_duration = duration`）在 `first` 帧打 `offset × duration`，在 `last` 帧打 `(offset + 1) × duration`，这一段用 `curve` 缓动（`None` = 线性）。Blender 按曲线**弧长**的比例放锚点。闭合路径会绕回去，开放路径夹在两端（`use_path_clamp`）。为什么不用约束的 `offset_factor`：它被限制在 0..1，带 `offset` 的闭合路径绕不过去，回弹的缓动也会被截掉。
- `orient`：`False`；`True` = 约束的 Follow Curve，旋转跟着前进方向（CSS `offset-rotate: auto`）；数字 = 跟着方向再加这么多度（`auto 90deg`），写在枢轴自己的旋转上。
- 精度（`tests/anim_more`）：Blender 的位置和角度与解析的圆差 0.05 px 以内，点列表的直线段误差 0.0001 px。尖角处 Blender 会把切线在一两个采样（约 2 px）里抹圆。
- 限制：枢轴已经有 `rig.position` 关键帧时报 `ValueError`（先 `anim.clear_keys(layer, 'rig.position')`）。曲线在画面坐标里，所以上层的组或视差只做平移时结果正确；上层旋转、缩放时，它会先作用在层上，然后才加路径偏移（Follow Path 约束本身就是这样）。Blender 的循环贝塞尔路径从样条的最后一个点开始，工具包已经把 SVG 的起点放到最后，所以 `offset=0` 就是 SVG 的起点。

### key_skew：CSS skew()
`key_skew(layer, sx_deg, sy_deg, frame, curve=None, anchor=None)` → 辅助空物体。`skew_info(layer)` → `{'skew_x', 'skew_y'}`（每个是当前值，或带关键帧时的 `{'frames', 'values', 'curves'}`），没有错切时是 `None`。

- 相对锚点：`x' = x + tan(sx)·y`，`y' = tan(sy)·x + y`（px，y 向下），先错切，再做枢轴的缩放和旋转，和 CSS 的 `rotate() scale() skew()` 一样。
- 关键帧打在层的自定义属性 `k2d_skew_x` / `k2d_skew_y`（度）上，`curve` 是角度的缓动（`None` = 硬切），和 CSS 插值 skew() 的方式一样。`readback.describe` 把它们列成 `["k2d_skew_x"]`、`["k2d_skew_y"]` 两个关键帧；`anim.clear_keys(layer, '["k2d_skew_x"]')` 也能清。
- 原理：Blender 的物体变换只有位置、旋转、缩放，没有错切。所以建了两个辅助空物体 `<层名>.skew`（位置、旋转、缩放）和它的子物体 `<层名>.skew.r`（旋转），六个通道由驱动器根据 `k2d_skew_x/y` 算出来，让子物体的世界矩阵正好是“绕锚点的错切”（旋转 × 不等比缩放 × 旋转）。层上的 Copy Transforms 约束 `k2d_skew`（Before Original (Full)，owner Local，target World）把它放进层自己的坐标里，层和枢轴、组、视差之间的父子关系都不变。驱动器都是 Blender 的“简单表达式”，不需要打开 Python 自动运行。
- 层和组都行（组的错切带着组员一起，已测试）。
- 没做：CSS `matrix()`。CSS 在两个矩阵之间插值时要先分解再插值，用驱动器做出来人也没法直观地调，所以先不做。静态的矩阵可以用旋转、缩放加错切拼出来。
- 限制：`text.refresh_text` 换引擎时会换掉物体，约束和自定义属性不会跟过去，要重新 `key_skew`。

### 测试（`tests/anim_more/run.py`）
期望值都直接从 Blender 读：带修改器的 `fcurve.evaluate(frame)`、`frame_set` 之后物体的 `matrix_world`（渲染后层在各自的渲染层里，从那个视图层的 depsgraph 读）。再拿渲染出来的像素去比：比 Blender 给的多边形往里 0.75 px 的像素必须是白，往外 0.75 px 必须是黑；重心差 0.75 px 以内（`aa=False` 的边会贴到像素中心，每个方向最多差 0.5）；长条的角度差 0.5° 以内；透明度按 255 × 不透明度比，差 1 个码值以内。有解析式的地方也比了：stagger、loop 的三种模式、错切加旋转加缩放（0.0002 px），圆形路径（0.05 px）。还查了修改器、约束、驱动器的参数和换算表，以及存档后在新的 Blender 里重开，结果一样。

## loopIn, posterizeTime, shake, parenting

### loopIn: `loop(..., before=, before_count=)`
`loop(target, prop=None, mode='repeat', count=None, before=None, before_count=None)`. `before` sets the Cycles modifier's
**Before Mode**, so the keys also repeat before the first key (AE `loopIn`). Default `None` = no loop before (the old behaviour).

| AE | call |
|---|---|
| `loopIn('cycle')` | `anim.loop(L, 'rig.position', None, before='repeat')` |
| `loopIn('offset')` | `before='offset'` (Repeat with Offset: each earlier cycle ends where the next starts) |
| `loopIn('pingpong')` | `before='pingpong'` (Repeat Mirrored) |
| `loopIn(...)` + `loopOut(...)` | `anim.loop(L, p, 'pingpong', before='offset')`: one Cycles modifier, both sides |

- `before_count` = plays before the first key, counting the first (`None` = forever), like `count` after the last key.
- `mode=None` with `before` = loop before only (After Mode None: the value holds the last key after it).
- The return rows and `procs` get `before` / `before_count` only when `before` is given. `loop_info` adds `before` /
  `before_count` when a Cycles modifier loops before the first key, and reports `mode: None` when it loops only before.

### posterizeTime
AE `posterizeTime(fps)` is `motionfx.posterize_time(L, fps, offset=None, prop=None)` (F-curve Stepped Interpolation modifier,
`frame_step = scene fps / fps`); see `docs/reference/effects_2d/motionfx.md`. Not duplicated in `anim`.

### shake: Fusion Shake modifier
`shake(target, amplitude_px, rotation_deg=0, frequency=2, seed=0, frames=None, octaves=1, amp_mult=0.5)` -> Noise modifiers.
Built on `wiggle`: Noise on the pivot's x / y location and on its rotation (`rig`).

| Fusion Shake | here |
|---|---|
| Minimum / Maximum (Center) | `amplitude_px = (Maximum - Minimum) / 2 × frame width` (Fusion positions are 0..1 of the width); a number or (ax, ay) |
| Minimum / Maximum (Angle) | `rotation_deg = (Maximum - Minimum) / 2` |
| Smoothness | `frequency = fps / Smoothness` swings per second (a guess) |
| Random Seed | `seed` (rotation uses `seed + 0.5`, so it does not move in step with x) |
| centre of the range | the layer's own animation; Fusion's offset `(Maximum + Minimum) / 2 - 0.5` is a `key_position` move |
| Lock X and Y | not supported |

Numbers as `wiggle`: strength = 3 × amplitude (BU / radians), scale = 1.5 × fps / frequency. Measured in the test: peak 0.99 ×
amplitude over 240 frames.

### parent: AE pick-whip parenting
`parent(child, parent_obj, frame=None, anchor=None)` -> the parented object. `parent_of(child)` -> parent name or None.

- Native object parenting (Object Properties > Relations). The child is rigged first (`rig(child, anchor)`), and its pivot (or the
  parallax empty above it) is parented. So `key_position / key_scale / key_rotation / wiggle / loop / shake` on the child keep
  working: hierarchy `parent object -> child.xform -> child`.
- `parent_obj`: a layer, a group or any object (an empty works as AE's Null Object). The child follows the parent's whole world
  transform: its `anim.key_*` pivot, `core.key_position`, its groups and parallax.
- Keep transform: the parent inverse is set so the child does not move at `frame` (default the scene's current frame), like AE's
  pick-whip without Shift. After that the child's own keys are in frame px of the parent's pose at that frame.
- `parent(child, None)` detaches: the child goes back under its group (or the scene); only its own keys move it.
- Rules: no cycles (ValueError). A child in a `core.group` may only get a parent inside the same group (else it would leave the
  group's transform; ValueError). Call `core.group` and `parallax` on the child before `parent`: both re-parent the child's top
  helper. Visibility and opacity are not inherited (as in AE).
- Works across passes: a child with its own pass (blend mode, blur) follows a parent in another collection (tested by render).

### Test (`tests/pathops/run.py`, shared with pathops)
loopIn repeat / offset + pingpong / before_count against the keyed values, the default call unchanged; shake modifier settings and
peak; parent: no jump at the parenting frame, child = parent move + 90 deg rotation (eased) + its own keys, 1.5e-5 px; rendered
through a screen-blend pass; cycle and group rules; detach; save + reopen.

## Test (`tests/anim/run.py`; together with groups / masks / text / sequence: `tests/interop/run.py`)
Corner positions measured from moments of the rendered rectangle: scale, rotation (including 45 deg: 0.43 px, the diagonal edges pass
exactly through pixel centres, a measurement bias), rotation inside the layer, combined scale+rotation+position with three curves,
a screen-blend pass layer, a poly layer: all within 0.5 px (usually below 0.03). Easing: 6 presets + 6 custom curves (overshoot,
decreasing range, 3 keys with per-segment curves, array index): max 0.007 % of range at every frame (limit 0.5 %); socket opacity fcurve
exact, rendered eased opacity within 0.5 level.

## Test (`tests/parallax/run.py`)
Layers with factors 0, 0.4, 1, 1.8 under a 3-key camera (pan + zoom, `ease-in-out`, a custom cubic-bezier and linear), a layer with its own scale /
rotation / position animation (parallax before or after it, explicit zoom centre), `core.key_position` offset, a layer grouped after
parallax, a group target (also rigged later), `parallax_info` read-back, re-call and `ValueError` cases. Checks per case: exact evaluated geometry vs the
formula (max 0.0002 px), rendered centroid (limit 0.6 px, max 0.40), rendered corners (limit 0.75 px, max 0.65). Rendered axis-aligned edges
at fractional positions are anti-aliased with up to about 0.5 px of bias by the layer shader (same renderer as the anim test), which is why the
exact geometry check is the formula check and the rendered ones guard the whole path to pixels.

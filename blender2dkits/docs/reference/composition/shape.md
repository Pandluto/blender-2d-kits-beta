# blender2dkits.shape

Vector shapes drawn natively in the layer's shader: CSS radial gradients, SVG paths (fill + stroke + trim, dashes, gradient paints,
clip paths) and an SVG file reader (gradients, `<use>` / `<symbol>`, `<clipPath>`). Pixel space, y down, 1 px = 0.01 BU. Eevee runs with 1 sample and filter 0, so geometry edges are
aliased by themselves; all anti-aliasing is analytic in the shader.

```python
from blender2dkits import core, shape
shape.radial_gradient_layer('bg', (0, 0, 1920, 1080), ['#fff', ('#000', '60%')], shape='circle',
                            size='closest-side', center=('30%', '40%'), repeating=False)
P = shape.path_layer('p', 'M10 80 C 40 10, 65 10, 95 80 S 150 150, 180 80', fill='#ff0', stroke='#000',
                     stroke_width=6, linecap='round', linejoin='round', trim=(0, 1))
shape.key_trim(P, 0, 0, 1, curve='ease-out')      # (layer, start, end, frame, curve): draw-on from frame 1 ...
shape.key_trim(P, 0, 1, 40)                         # ... to frame 40
shape.key_trim_offset(P, 0, 1, curve='linear')      # (layer, offset, frame, curve=None): AE trim offset in turns
shape.key_trim_offset(P, 1, 40)                     # once around the path, wrapping past the end
shape.key_stroke_width(P, 2, 1)                     # (layer, width, frame, curve=None)
shape.key_stroke_width(P, 12, 40)
shape.key_color(P, 'stroke', '#f00', 40)            # (layer, 'fill' | 'stroke', colour, frame, curve=None)
shape.svg_layer('icon', 'icon.svg', rect=(100, 100, 400, 400))     # -> core.group (group=False: list of layers)
```

## radial_gradient_layer
`radial_gradient_layer(name, rect, stops, shape='ellipse'|'circle', size='farthest-corner'|'closest-corner'|
'closest-side'|'farthest-side'|(rx, ry), center=None, repeating=False, z, opacity, blend, effects, ...)`.
Stops use the `core.gradient_layer` format; positions are fractions or percentages (no px). CSS stop fix-up (monotone
positions, missing positions interpolated) is done in Python. The gradient is a node group (`blender2dkits.shape_radial.<n>`),
nothing is baked; keywords are resolved in the shader from the (possibly keyed) centre. Interpolation is premultiplied sRGB.
Keys (hard cut by default, `curve=` = CSS easing of the segment starting at the key; the convention of `CONTRACT.md`):
`key_radial(layer, center, radius, frame, curve=None)` (None skips a value) and `key_stop(layer, i, color, frame, curve=None)`, or by keyword
`key_radial(layer, center=, radius=, frame=, curve=)`, `key_stop(layer, i, color=, alpha=, position=, frame=, curve=)`. The legacy forms
`key_radial(layer, frame, center=, radius=)` and `key_stop(layer, i, frame, color=, alpha=, position=)` keep working (told apart by the type
of the first positional argument; a call that fits none, or gives a value twice, raises `TypeError`).

## path_layer
`path_layer(name, d, fill=None, stroke=None, stroke_width=2, fill_rule='nonzero'|'evenodd', linecap, linejoin,
miterlimit=4, trim=(0, 1), max_stroke_width=None, clip=None, ..., clip_path=None, dasharray=None, dashoffset=0,
path_length=None, trim_offset=0)`. `fill` / `stroke`: a colour, a gradient
(`shape.linear` / `shape.radial`, below) or None. Path data: M L H V C S Q T A Z, absolute and relative.
`shape.parse_path(d)` and `shape.path_length(d)` are exposed.

Design: the path is flattened in Python (0.01 px flatness), then baked into float32 images on the pixel grid:
image A = fill signed distance (R), stroke unsigned distance (G), arc length s (B), end-overshoot data (A); for miter/bevel
joins a second image J holds the offset from the nearest join vertex and the in/out directions. The shader turns the distances
into exact straight-edge pixel coverage (box-filter trapezoid), so trim, stroke width and colours need no re-bake.
Nonzero fill removes edges that do not separate inside from outside before taking distances (skipped above 6000 edges, with a warning).

Bake rect = path bounds + margin; a side above 8192 px needs `clip=(x, y, w, h)`.
**Cache:** images are packed into the .blend (full float precision, verified after save + reopen) and cached as `.npz` in
`$BLENDER2DKITS_SHAPE_CACHE`, default `<system temp>/blender2dkits_shape` (`shape.set_cache_dir(path)`, `shape.cache_dir()`).
Key = hash of geometry + build params + BAKE_VERSION.

**Max keyable stroke width** = `max_stroke_width`, default `max(4 * stroke_width, 16)` px; the bake margin is sized from it
(times miterlimit for miter joins, sqrt 2 for square caps). `key_stroke_width` raises above it.
Build-time (not keyable): `linecap`, `linejoin`, `miterlimit`, `fill_rule`, geometry.

Keys: `key_trim(layer, start, end, frame, curve=None)`, `key_trim_offset(layer, offset, frame, curve=None)` (below), `key_stroke_width(layer, width, frame, curve=None)`, `key_dash_offset(layer, offset, frame, curve=None)`, `key_color(layer, 'fill'|'stroke', color, frame, curve=None, alpha=None)`,
also Handle style. Hard cut by default; `curve` is a CSS easing for the segment that STARTS at the key. Parameters are
`k2d_shape_*` custom props driven into the material by Single Property drivers, so they survive save/reopen. `readback.describe`
shows `k2d_kind` "radial"/"path", JSON `k2d_source`, and keys as raw paths such as `["k2d_shape_trim"]`.

### Gradient paints: `shape.linear` / `shape.radial`
`fill=` and `stroke=` of `path_layer` also take an SVG gradient (a plain JSON-able dict; build it with the helpers or write
the same dict yourself):

```python
shape.path_layer('card', 'M60 60 H340 V240 H60 Z',
                 fill=shape.linear((60, 0), (340, 0), [(0, '#f00'), ('50%', '#fff', 0.5), (1, '#00f')], spread='pad'),
                 stroke=shape.radial((0.5, 0.5), 0.5, [(0, '#ff0'), (1, '#0f0')], units='objectBoundingBox'),
                 stroke_width=20)
```

- `linear(p1, p2, stops, spread='pad', units='userSpaceOnUse', transform=None)`: t = projection on p1 -> p2.
- `radial(center, r, stops, focal=None, focal_radius=0, spread='pad', units='userSpaceOnUse', transform=None)`: SVG 2 /
  canvas two-point gradient from the focal circle (t = 0) to the end circle (t = 1); focal defaults to the centre.
- `units`: `'userSpaceOnUse'` = frame px; `'objectBoundingBox'` = fractions of the path's fill bounds (stroke paints use
  the fill bounds too, as SVG does). `transform` (gradientTransform): `(a, b, c, d, e, f)` or an SVG transform string,
  applied after the bounding-box mapping; t is computed in gradient space, so skews skew the bands.
- `spread`: `'pad' | 'reflect' | 'repeat'`. `stops`: `[(offset, colour[, alpha])]`, offset a fraction or `'40%'`
  (None = spread like CSS); clamped to 0..1 and made non-decreasing (SVG rule).
- Colours interpolate in **straight** (not premultiplied) sRGB: Chromium does this for SVG gradients (CSS gradients, and
  `radial_gradient_layer`, are premultiplied).
- Degenerate cases follow SVG: p1 == p2 or r = 0 paints the last stop; one stop (or all stops equal) is a solid colour;
  an objectBoundingBox paint on a zero-width or zero-height shape draws nothing.
- The gradient is a node group `blender2dkits.shape_paint.<n stops>` evaluated per pixel (nothing baked) and fixed at build
  time; `key_color` on a gradient paint raises. `readback.describe` shows the dict in `source`.

### Clip paths: `clip_path=`
`path_layer(..., clip_path=...)`: path data (frame px), `{'d': d, 'rule': 'nonzero'|'evenodd'}`, `{'union': [those]}`
(one SVG `<clipPath>` with several children), or a list of these (intersected: nested clips). The clip area's signed
distance is baked once (`clip_<hash>.npz` in the cache, packed into the .blend) and turned into exact straight-edge
coverage in the shader (node group `blender2dkits.shape_clip.<image>`), the same anti-aliasing as the fill. The plane
shrinks to the clip bounds; a clip that hides everything raises `ValueError`. Unions are a min of signed distances and
intersections a max, so pixels right at a crossing of two clip edges are approximate.

### 虚线：`dasharray=` / `dashoffset=` / `path_length=`

SVG 的 `stroke-dasharray` 和 `stroke-dashoffset`。虚线在着色器里按弧长算，每段虚线两端都带 `linecap`。偏移能打关键帧。

```python
P = shape.path_layer('ants', 'M40 60 H360 V200', stroke='#fc0', stroke_width=8, linecap='round',
                     dasharray=[24, 16], dashoffset=0)
shape.key_dash_offset(P, 0, 1, curve='linear')     # (layer, offset, frame, curve=None)：蚂蚁线
shape.key_dash_offset(P, 40, 31)                   # 偏移走一个周期（24 + 16），循环无缝
D = shape.path_layer('draw', d, stroke='#fff', dasharray=[1, 1], path_length=1, dashoffset=1)
shape.key_dash_offset(D, 1, 1, curve='ease-out')   # 画线动画：偏移 1 -> 0
shape.key_dash_offset(D, 0, 40)
```

| 参数 | 单位 | 说明 |
|---|---|---|
| `dasharray` | px（有 `path_length` 时用它的单位） | 实线、空白交替的长度。列表或字符串 `'8 4'`、`'8,4'`。奇数个会重复一遍（SVG 规则）。`None`、`'none'`、全是 0 = 实线。有负数时报 `ValueError`。最多 64 个（重复之后）。建层时定下个数 |
| `dashoffset` | 同上 | 图案从自己的第几个单位开始，可以是负数。`key_dash_offset` 打关键帧 |
| `path_length` | | SVG 的 `pathLength`：把整条路径当成这么长。`path_length=1` 时 `dasharray=[1, 1]`、偏移 1 -> 0 就是画线动画。必须 > 0 |

按 SVG 规范：
- 每个子路径（每个 `M`）从头重新开始图案。
- 每段虚线是一条独立的描边：两端用 `linecap`（butt 平头、round 圆头、square 方头），中间经过的拐角用 `linejoin`。
- 长度为 0 的虚线：round 画圆点，square 画方块（沿路径方向），butt 不画。
- 闭合子路径（`Z`）：如果起点前后都在实线里，两段连成一段，在起点用 `linejoin`；否则起点两边各自带端头。
- 实线伸出路径端点的部分不存在（开放路径的端点之外不画端头）。
- 和 `trim` 一起用时取交集：只画既在 trim 范围里、又在实线里的部分。

节点（人能在 Blender 里调）：路径节点组 `blender2dkits.shape_path.<图>.d<n>` 多出输入 `Dash Offset`、`Dash Scale`（每个单位多少 px，`path_length` 时 = 实际长度 / path_length）、`Dash 1` .. `Dash n`。
`Dash Offset` 由物体上的 `k2d_shape_dash_offset` 驱动，`Dash k` 由 `k2d_shape_dasharray[k-1]` 驱动，改属性或打关键帧都行，不用重新烘焙。
`readback.describe` 的 `source` 里有 `dasharray`（重复后的列表）、`dashoffset`、`path_length`；关键帧显示为 `["k2d_shape_dash_offset"]`。

烘焙的数据（只和几何有关，不随帧变）：有虚线时多烘两张 float 图。`_D`：最近点在自己子路径里的弧长、子路径长度、是否闭合、顶点标记（拐角 / 闭合起点）。
`_D2`：拐角内侧的像素同时落在两条线段的描边里，这里记另一条线段上的投影（弧长、距离），这样虚线在拐角附近断开时，内侧也按两条线段各自的实线状态画。
这两张图关掉了 Blender 的半精度上传（`use_half_precision = False`）：默认 GPU 拿到的是 half float，弧长 240 px 处只有 1/8 px 的精度，虚线端头会错位。

`svg_layer` 读 `stroke-dasharray`、`stroke-dashoffset`（属性、`style=`、继承）和元素的 `pathLength`。长度是用户单位，乘变换的 sqrt|det| 换成 px；百分比按视口对角线 / sqrt 2；
有 `pathLength` 时直接用它的单位。负数或不是长度的值：警告，画实线（SVG 规则）。`pathLength` <= 0：警告并忽略。
svg 图层上 `key_dash_offset` 的单位是画面 px（有 `pathLength` 时是 pathLength 单位）。

实测（`tests/dash_morph`，58 项全过）。参考图按 SVG 规范的几何手算（每段虚线 = 线段 + 端头 + 连接），边缘 16x16 超采样。单位：8 位码值。

| 情况 | 远离边缘 最大 | 边缘像素 平均 / 最大 |
|---|---|---|
| 直线：butt / round / square，正负偏移，奇数列表，点，方块（d01-d06） | 0 | 0.02-0.50 / 8-21 |
| 拐角：round / miter 连接（d07、d09） | 0 | 0.19-0.22 / 5-11 |
| 闭合矩形，起点处端头 / 连接（d10、d11） | 1 | 0.02-0.03 / 11-21 |
| 多个子路径、`path_length`、和 trim 一起（d12-d14） | 0 | 0.05-0.38 / 11 |
| 圆（d15、d16） | 0 | 0.84-1.68 / 30-42 |
| 关键帧：蚂蚁线 + 画线动画，4 帧（k01） | 0（f11 是 22） | 0.03-0.21 / 11-67 |
| `svg_layer`：rect + line、circle + pathLength、百分比 + 非法值（s01-s03） | 0 | 0.11-0.44 / 11-14 |
| 虚线正好断在拐角顶点上，butt（d08） | 16 | 0.55 / 113 |

存盘后在新的 Blender 里打开：画面一样（最大差 0），`readback.describe` 一样。

虚线的已知限制：
- 虚线正好在拐角顶点断开（d08），或端头刚好越过拐角（k01 第 11 帧）：拐角外侧个别像素差 16-22，边缘最大 113。最近点只属于一条线段，那里的覆盖率是近似的。
- 曲线上的断口按直线垂直切（和 trim 一样）。圆上边缘最大 30-42。
- 开放路径端点外的端头：有虚线的图层按"超出端点的距离 + 到虚线的距离"算。没有虚线的图层保持原来的算法：trim 切口离开放端点不到半个线宽时，端头会偏一点（没改，避免改变现有画面）。
- 图 A 里的弧长 s 仍按 Blender 默认的 half float 上传（240 px 处只有 1/8 px），trim 切口受它影响。虚线用的 `_D` / `_D2` 是全精度。

### 修剪偏移：`trim_offset=` / `key_trim_offset`

AE 修剪路径（Trim Paths）的「偏移」。被描的那一段 [start, end] 沿路径整体挪动，越过终点就从起点接上。加载圈、绕圈描边用它。

```python
R = shape.path_layer('spin', 'M160 100 A60 60 0 1 1 40 100 A60 60 0 1 1 160 100 Z', stroke='#fff', stroke_width=8,
                     linecap='round', trim=(0, 0.25))
shape.key_trim_offset(R, 0, 1, curve='linear')     # (layer, offset, frame, curve=None)：四分之一圈的弧
shape.key_trim_offset(R, 1, 31)                    # 30 帧绕一圈，首尾无缝
shape.key_trim(R, 0, 0.1, 1, curve='ease-in-out')  # 和起点、终点的关键帧一起用：AE 加载圈那种一伸一缩
shape.key_trim(R, 0, 0.6, 16, curve='ease-in-out')
shape.key_trim(R, 0, 0.1, 31)
```

| 参数 | 单位 | 说明 |
|---|---|---|
| `trim_offset` | 圈（1 = 360°） | AE 的 Offset 是度，除以 360 填进来。正数顺着路径方向走，负数倒着走，大于 1、小于 -1 都行（按圈取模）。不给（0）、也不调 `key_trim_offset` 的图层就是原来的修剪，画面逐像素不变 |
| `key_trim_offset(layer, offset, frame, curve=None)` | 圈 | 打关键帧。默认硬切，`curve` 是从这个关键帧开始那一段的 CSS 缓动。调过它的图层每一帧都按下面的 AE 修剪算（偏移 0 那一帧和偏移 1 一样）。旧版本建的图层没有这个属性，会报错让重建 |

算法（着色器里按弧长 s 算，不重新烘焙）：
- start、end 先夹到 0..1，start 大于 end 时两者对调（AE、Lottie 都是这样）。a = (start + offset) 对 1 取模，b = a + (end - start)。
- b <= 1：画 [a, b] 一段。b > 1：画 [a, 1] 和 [0, b - 1] 两段，像素到两段的切口距离取小的那个。end - start >= 1：整条路径，没有切口。
- 开放路径绕回时是两段，各自两头按 `linecap` 收头：路径本身的终点、起点用原来的端头，切口用 trim 切口的端头。
- 只有一个闭合子路径（`Z`）时，距离绕着圈量：(s - a·L) 对总长 L 取模。起点在这里只是普通的一点，跨过它的那段连着画，没有缝、没有多出来的线帽；正好落在起点上的切口两边都有抗锯齿。起点是拐角时，那里照常用 `linejoin`。
- start > end：按上面对调后照画，和 AE 一样。没用过偏移的图层（`Offset Mode` = 0、偏移 0）还是原来的修剪，start > end 时什么都不画。

多条子路径（多个 `M`）：沿用「拼接后的总长」这个口径，所有子路径按 `d` 里的顺序首尾相接，当成一条长路径来修剪和绕回。对照 AE「修剪多重形状」：

| AE | 这里 |
|---|---|
| 单独（Individually）：所有形状按顺序当一条路径修剪 | 一个 `path_layer` 放所有子路径，就是这种。AE 按图层里形状的堆叠顺序排，可能和 `d` 里的顺序相反，对不上就把子路径倒过来写 |
| 同时（Simultaneously）：每个形状各自从 0 到 100% 修剪 | 每个子路径建一个 `path_layer`，用同样的 `trim`、`trim_offset` 和关键帧 |

节点：路径节点组 `blender2dkits.shape_path.<图>...` 最后多三个输入，放在最后，前面各个输入的序号不变：
- `Trim Offset`：由物体上的 `k2d_shape_trim_offset` 驱动，改属性或打关键帧都行。
- `Offset Mode`：开关，不打关键帧。1 = 每一帧都按 AE 修剪算；0 = 只在 `Trim Offset` 不为 0 的帧按 AE 修剪算，其余帧走原来的节点。建层时 `trim_offset` 不为 0、或调了 `key_trim_offset`，就设成 1。
- `Closed Loop`：建层时写定，1 = 只有一个闭合子路径（绕着圈量距离）。

两个开关都是 0、偏移也是 0 时，着色器里走的就是原来那几个节点（AE 分支的结果乘 0 加回去），画面逐像素不变。
打开旧文件时，同名的旧节点组（没有这几个输入）留给旧图层用，新建的图层另建一个 `<原名>.o`。

我们自己定的常数（估的，不是 AE 的值）：a < 1e-6 当作「从起点开始」、b > 1 - 1e-6 当作「到终点结束」，这两处不算切口；b > 1 + 1e-6 才算绕回；end - start > 1 - 1e-6 当整条。

实测（`tests/shape/run.py` 的 trim offset 一节）。参考图是 numpy 按精确几何（圆弧、线段、方框的描边，端头、斜接连接）每像素 16x16 超采样算的覆盖率，逐像素比。
「里面」「外面」指 3x3 邻域全被覆盖 / 全没被覆盖的像素，用来查缝和多出来的线帽；其余是边缘像素。单位：8 位码值。

| 情况 | 里面 / 外面 最大 | 边缘 平均 / 最大 |
|---|---|---|
| 圆，偏移 0（原来的修剪，对照用） | 0 / 0 | 0.58 / 15 |
| 圆，偏移 0.25；1.25（大于 1） | 0 / 0 | 0.62-0.86 / 17-32 |
| 圆，跨过起点：偏移 0.7（平头、圆头）、-0.3、2.6 | 0 / 0 | 0.70-0.98 / 30-55 |
| 圆，整圈 (0, 1) 偏移 0.37 | 0 / 0 | 0.51 / 7 |
| 开放直线绕回成两段：圆头、方头 | 0 / 0 | 0.42-1.42 / 8-20 |
| 闭合方框，起点在拐角，斜接连接跨过起点 | 0 / 0 | 0.04 / 10 |
| 开放折线绕回成两段，段内有斜接拐角 | 0 / 0 | 0.78 / 19 |
| 两条子路径，按拼接总长绕回 | 0 / 0 | 0.22 / 10 |
| 开放直线 (0, 0.3)，调过 `key_trim_offset`、偏移 0：起点照常用圆头 | 0 / 0 | 0.33 / 8 |
| 关键帧：线性 0.1 -> 0.7、缓动 0 -> -1（圆头，第 1 帧偏移 0 时起点的切口落在闭合起点上），4 帧 | 0 / 0 | 0.64-1.12 / 19-47 |

另外：trim (0.1, 0.4) 偏移 0.25 和 trim (0.35, 0.65) 不偏移，画面一样（最大差 0）；偏移 1、-2（整圈）和偏移 0 一样（最大差 0）。
改动前后同一帧对比：13 个图层（开放、闭合、多子路径、虚线、拐角内侧、填充 + 描边、超出 0..1 的 trim、start > end、关键帧 trim）× 3 帧，MAE 0，最大差 0。
存盘后在新的 Blender 里打开：画面一样（最大差 0），`readback.describe` 一样（关键帧显示为 `["k2d_shape_trim_offset"]`）。

修剪偏移的已知限制：
- 没用过偏移的图层还是原来的修剪：闭合路径上 trim 从 0 开始，起点那里的切口没有抗锯齿（一边全画、一边全不画）。用了偏移（`Offset Mode` = 1）、只有一个闭合子路径时没有这个问题。
- 切口正好落在拐角顶点上时，拐角外侧的连接楔形按切口算一半覆盖（和原来的 trim、虚线一样，见上面「虚线的已知限制」）。
- 多个闭合子路径拼在一起时，绕回、切口只按拼接总长算：某个闭合子路径自己的起点上要是正好有切口，那里没有抗锯齿，也不会出线帽。
- 曲线上的切口按直线垂直切、方头沿着曲线伸出（和原来的 trim 一样）。圆上边缘最大 30-55。

## svg_layer
Reads path, rect (rx), circle, ellipse, line, polyline, polygon; nested `<g>` / `<a>` transforms, viewBox, style /
attributes and inheritance (including `color` / currentColor, `visibility`, `display`). One path layer per element, inside
one `core.group` (or a list with `group=False`).

- **Gradients**: `fill` / `stroke` = `url(#id)` or `url(#id) fallback` to a `<linearGradient>` / `<radialGradient>`, with
  `gradientUnits` (objectBoundingBox default, userSpaceOnUse; % lengths resolve against the viewBox), `gradientTransform`,
  `spreadMethod` pad / reflect / repeat, `x1 y1 x2 y2`, `cx cy r fx fy fr`, `<stop offset stop-color stop-opacity>` (attributes
  or `style=`), `fill-opacity` / `stroke-opacity`, and `href` / `xlink:href` inheritance between gradients (attributes and
  stops; linear and radial may reference each other). A missing paint server uses the fallback colour or draws nothing (warned).
- **`<use href="#id">`** with `x` / `y` / `transform`, of shapes, groups, other uses, `<symbol>` (viewBox,
  preserveAspectRatio incl. none / slice, width / height from the use, default 100 %) and nested `<svg>`. The referenced
  content inherits style from the `<use>`. Symbol / svg viewports clip their content (overflow hidden) unless
  `overflow="visible"`. Circular references stop at depth 32 with a warning.
- **`<clipPath>`** via `clip-path="url(#id)"` on shapes, groups and uses: `clipPathUnits` userSpaceOnUse / objectBoundingBox
  (bbox of the referencing element in its own user space), the clipPath's `transform`, `clip-rule`, `<use>` children
  pointing at shapes, and a `clip-path` on the `<clipPath>` itself (intersected). On a group the clip is applied to each
  element (overlapping anti-aliased edges inside the group can differ slightly from a browser).
- **Opacity**: `opacity` on a shape is the layer's opacity; on a `<g>`, `<use>`, `<symbol>` or nested `<svg>` it becomes a
  nested `core.group` with that opacity (exact group opacity). With `group=False` it multiplies each element (warned when
  the group has more than one element).

- **Dashes**: `stroke-dasharray`, `stroke-dashoffset` and `pathLength`, see "虚线" above.

Warned and skipped (never silently): patterns, masks, filters, markers, text, images, CSS classes /
`<style>` sheets, clip-path basic shapes (`circle(...)`), a clip-path on an element inside a `<clipPath>`, `<g>` inside a
`<clipPath>`. A non-uniform scale or skew scales the stroke width (and dash lengths) by sqrt|det| only (warned).

### Closed-path strokes
SVG strokes are centred on the path (w/2 on each side) and a closed subpath (`Z`) joins at its start point with the
layer's `linejoin`, no cap and no gap; a closing point that repeats the start before `Z` is dropped. `path_layer` does
this (checked in `tests/svg`: a 16 px stroke across the start point covers 16.000 px centred on the path, a circle stroke
matches the analytic annulus). The half-width seen with Blender's own curve importer (`bevel_depth`, docs/notes/svg_import.md)
does not apply: `path_layer` does not use that importer.

## Measured (tests/shape/run.py, 117 checks (30 of them for the trim offset), plus readback 43, core, mask 21 all pass)
Reference: radial vs numpy spec; path vs Node + sharp (librsvg), plus an exact-coverage truth (16x16 supersampling),
because librsvg itself is 2-5 code values off exact area coverage.
- Radial: max 1 code value from numpy in all 13 cases and keyed cases.
- Path: interior and exterior exact (max 0) in every case. Edge-pixel mean vs librsvg: fills 2.1-4.7, strokes 1.0-5.5,
  thin miter-limit wedge ~7 (librsvg itself 7.3-7.6 off exact). Vs exact coverage: star fills 0.45-0.50, zigzag w=24 1.95
  (librsvg 2.11), quad fill+stroke 0.70 (librsvg 3.19), miter/butt 1.99, bevel/square 2.10, closed triangle 0.60.
- Trim vs dasharray: edge mean 3.4-4.7. Keyed trim/width/colour at 4 frames: edge mean 2.6-4.8. svg_layer: 2.17.
- Save + reopen: identical render (max diff 0) and identical readback rows.
- Perf, 1920x1080 full-frame bake: 1.4 s cold (round), 3.8 s with miter, 0.04 s cached.

## Measured (tests/svg/run.py, 49 checks, all pass; analytic numpy reference, no browser)
Reference per case written by hand: exact shapes (circles, ellipses, polygons, transforms worked out in the test), SVG gradient
formulas (the two-point radial t is itself checked against bisection), coverage supersampled 16x16 at edges, paint at the pixel
centre (as browsers do).
- Away from edges: max 1 code value in every case (13 gradient cases: linear / radial, both units, gradientTransform, pad /
  reflect / repeat, focal + fr, stop-opacity, href, stroke gradients, fill-opacity, rotated element, degenerate / fallback;
  4 use / symbol cases; 7 clip cases; 4 closed-stroke cases; group opacity). Pixels within 0.01 of a repeat wrap-around are skipped.
- Edge pixels: mean 0.01-1.23 code values; max 4-14 for most cases (corner pixels, the path limit below), up to 60-63 where a
  rotated clip edge crosses a shape edge (c03, c06) and 49-50 at sharp clip / join corners.
- Closed strokes: 16 px stroke across the start point covers 16.000 px centred at 60.000; circle stroke vs the analytic
  annulus edge mean 0.43; closed path with the start point repeated before Z and an arc-closed path: edge mean 0.19.

## Limits and doubts (known, not fixed)
- Edge max errors: trim cuts on curved paths, a few pixels up to ~85 code values; sharp fill vertices and miter tips up to 25-60;
  pixels equidistant to two edges inside convex corners ~6-11 low.
- Round joins/caps are exact; miter and bevel are approximate wedge coverage.
- Trim treats subpaths as one concatenated length (AE "Individually"); nearby subpaths or self-overlapping strokes share the
  nearest-point s. The trim offset wraps on that length too (see "修剪偏移").
- Under a layer transform, nearest sampling of s/E/J is exact only for integer-pixel translations.
- Radial: positions must stay non-decreasing when keyed; first key holds backwards; keying radius makes size explicit.
- Assumed, not measured: banding/dither against a browser for radial gradients; behaviour in non-sRGB view transforms.
- SVG gradients: matched to the SVG spec / Chromium behaviour as documented (straight-alpha interpolation, two-point radial),
  not to an actual Chromium render (no browser in the tests); Chromium's gradient dithering, if any, is not modelled.
  A focal point exactly ON the end circle is transparent behind the focal point; Chromium's degenerate gradient with
  reflect / repeat may paint the average colour where we paint the last stop.
- Clip on a group is applied per element; union / intersection of clip areas are min / max of signed distances (approximate
  only at pixels where two clip edges cross). Gradient paints and clip paths are build-time (not keyable).
- svg_layer still lacks: patterns, masks, filters, markers, text, images, CSS classes / `<style>`,
  clip-path basic shapes, `<g>` or clip-path inside a `<clipPath>`; % values on shape geometry (x, width, r ...).

For linear paint, `shape.linear(((x1, y1), (x2, y2)), stops=stops)` also accepts a flat four-tuple or
the original two separate points. The default units are frame pixels. With `units='objectBoundingBox'`,
coordinates are fractions of the path's fill bounds.

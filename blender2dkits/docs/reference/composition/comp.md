> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.comp

合成结构：调整图层、剪贴到下层、预合成（有自己的时间轴）、首尾相接排片。对应 AE 的 adjustment layer、clipping mask、precomp + time remap，
和 Remotion 的 `<Sequence>`、`<Loop>`、`<Series>`。全部搭在已有的原生积木上：组（`core.group`）、合成器效果栈（`fx`）、轨道蒙版（`core.matte`）、NLA 条带；
预合成另有一个渲染成序列的备选（`mode='render'`）。

```python
from blender2dkits import comp, core, fx
sc = core.new_scene('demo', 1, 60)
core.color_layer('bg', (0, 0, 1920, 1080), '#203040', z=0)
core.image_layer('hero', 'hero.png', (600, 200, 720, 680), z=1)
comp.adjustment_layer('grade', z=5, effects=[fx.saturate(0.3)], opacity=0.5)   # 对 z < 5 的全部图层调色
core.color_layer('tint', (600, 200, 400, 400), '#ff3366', z=6)
core.color_layer('logo', (650, 250, 200, 200), '#ffffff', z=7)
comp.clip_to_below('logo')                                                   # logo 只露在 tint 有像素的地方

def title(s):                                                                # 子合成：坐标是它自己画面的像素
    core.color_layer('card', (0, 0, 400, 120), '#ffffff', z=1)
    bar = core.color_layer('bar', (0, 0, 40, 120), '#36c5f0', z=2)
    core.key_position(bar, 0, 0, 1, curve='ease-out'); core.key_position(bar, 360, 0, 30)
comp.precomp('title', title, (100, 800, 400, 120), frames=30, start=10, speed=0.5, loop=True, z=10)
core.render(sc, range(1, 61), 'out')
```

## 调整图层

`adjustment_layer(name, z, effects=None, blur=None, opacity=1.0, *, parent=None, soft=None, pixelate=None)` -> `Adjustment`（是 `core.Group`）

做法：把**同一父级里 z 比它小**的图层和组收进一个新组 `name`（组的 z 就是 `z`），效果挂在这个组上。组在 `finalize` 里本来就是"先合成成员，再跑效果栈"，
调用 `core.show(adj, frames)` 时，合成器只在指定帧应用调整效果。其余帧直接显示调整前的合成结果。下层的显隐关键帧和调整层原有的不透明度动画都保留。

按帧跳过素材时，用 `core.show(layer, frames)` 控制素材的显隐，然后用 `core.render` 渲染。`finalize` 已经把每个渲染通道接进合成器；之后改 `vl.use=False` 会让节点缺少本帧的输入。调整层从下层合成结果取得画幅，缺少通道时可能截断右侧。套件在渲染前检测到被禁用的输入通道时会给出警告。

| 参数 | 说明 |
|---|---|
| `effects` | `fx` 效果列表，按顺序跑在下面所有东西合成后的画面上（组上的效果全在合成器里跑） |
| `blur` | σ 像素，或 `(σx, σy)`。追加成效果栈末尾的 `fx.blur`，所以 `opacity` 也会混它 |
| `opacity` | 0..1。AE 的意思：调整后的画面和调整前的画面按它混合（预乘的线性插值），**不是**把下面的图层变淡。不等于 1 时，效果栈前后各加一个标记效果 `adjustment_in` / `adjustment_mix` |
| `parent` | `None` = 顶层；给一个组 = 只收这个组里 z 更小的成员，新组再挂回这个组里 |
| `soft`、`pixelate` | 组自带的写法，排在效果栈（和 opacity 混合）之后 |

| 函数 | 说明 |
|---|---|
| `update_adjustment(adj)` | 后来又加了 z 更小的图层（同一父级），调用它收进来。返回收进来的名字 |
| `key_adjustment_opacity(adj, value, frame, curve=None)` | 给调整图层的 opacity 打关键帧（默认硬切）。要求创建时 `opacity` 不是 1（那样才有混合的标记），否则报错，提示用 0.999 之类的值创建。打了关键帧以后，没打关键帧的初始值不再起作用 |

"下面"指什么：
- 只看同一个父级。顶层的调整图层不会钻进组里，组里的调整图层（`parent=组`）不管组外。
- z 相等不算下面。
- 只收**调用那一刻**已经有的图层。之后加的图层要 `update_adjustment`；改了图层的 z 不会自动进出。
- 收进去的图层就是组成员了：它们不能再被 `core.group` 收进别的组。整个组再被别的调整图层收，没问题（叠两层调整图层就这样嵌套）。
- `core.key_opacity` / `core.group` 的 `opacity` 作用在组上，会把下面所有图层一起变淡，不是调整图层的 opacity，别混用。

只对整帧的效果（暗角、颗粒），把调整图层放在最上面就等于整帧。5.3 的 `scene.compositor_effects` 那条路没有做：组的做法已经覆盖，还能参与 z 顺序。

存下的 .blend 用了 `opacity` 时，重新打开后不用手动 import：`fx.spec` 碰到这两个标记效果会自己导入 `comp`（`fx.BUILTIN_PROVIDERS`）。

## 剪贴到下层

`clip_to_below(layer, mode='alpha')` -> 底层对象

Photoshop / AE 的剪贴蒙版：`layer` 只在它正下方那一层（同一父级，按 z 再按名字排）有像素的地方显示，那一层照常画出来。等于
`core.matte(layer, 下一层, mode, show_source=True)`。下一层自己也剪贴在别人身上时，`layer` 剪贴到同一个底层（一串剪贴层共用一个底，和 Photoshop 一样）。
`mode` 同 `core.matte`（`'alpha'`、`'luma'`、`'alpha_inverted'`、`'luma_inverted'`）。蒙版是底层"看上去的样子"：底层的透明度、模糊、自己的蒙版都算进去。

`layer_below(target)`：同一父级里正下方的图层或组，没有就是 `None`。

图层可以写名字，也可以给句柄或对象。剪贴关系记在 `k2d_matte*`（`readback` 的 `matte` 字段）和 `k2d_clip`（底层名字）上。之后改了 z，剪贴关系不跟着变，要重新调用。

## 预合成

`precomp(name, build, rect=None, frames=None, offset=0, speed=1.0, loop=False, *, start=None, duration=None, hold=None, size=None, z=1, opacity=1.0, blend='normal', effects=None, blur=None, soft=None, pixelate=None, collection=None, mode='native', clip=True, cache=True)`
-> `Precomp`（`mode='native'`，是 `core.Group`）或 `core.Layer`（`mode='render'`）

| 参数 | 说明 |
|---|---|
| `build` | `build(scene)`：往给它的私有场景里加图层。坐标是预合成自己画面的像素，帧号是 `frames`。任何图层函数都能用，也能再套 `precomp`、调整图层。**不能**调 `core.new_scene`（会清空整个文件，调用会报 `RuntimeError`） |
| `rect` | `(x, y, w, h)`：画在父场景的哪里，默认整帧 |
| `size` | 预合成画面的 `(w, h)`，默认等于 `rect` 的大小；不等时缩放到 `rect` |
| `frames` | 预合成自己的帧范围：整数 N 表示 1..N，或 `(first, last)`；默认和父场景一样 |
| `start` | 父场景第几帧开始放预合成的第一帧（Remotion 的 `from`），默认父场景首帧 |
| `duration` | 放多少个父帧后隐藏（Remotion 的 `durationInFrames`），默认一直到结尾 |
| `offset` | 跳过（正）或推迟（负）几个预合成帧，和 `sequence_layer` 一样 |
| `speed` | 大于 0，每个父帧走几个预合成帧：2 = 两倍速（隔帧取），0.5 = 每帧放两次 |
| `loop` / `hold` | 放完以后：`'last'`（默认，停在末帧）、`'loop'`（`loop=True` 也是它）、`'hide'`、`'pingpong'`（来回放，端点不重复） |
| `mode` | `'native'`（默认）：原生的组加 NLA，不渲染，什么都能在 Blender 里打开改。`'render'`：渲成 PNG 再当序列层放，什么内容都行（见下） |
| `clip` | `'native'`：`True`（默认）把内容裁到预合成自己的画面里（AE 的预合成就是这样），`False` 不裁 |
| `cache` | `'render'`：`False` 把需要的帧都重新渲染 |
| 其余 | 和所有图层、组一样 |

哪一帧放哪一帧（`precomp_timeline(sub_range, frames_range, start, offset, speed, hold, duration)` 纯 Python 算出来，可以单独调用；两种模式都照它）：

| 量 | 公式 |
|---|---|
| 步数 | `v = floor((f - start) * speed + 1e-6)`，`f < start` 不显示 |
| 预合成帧 | `p = first + v + offset`；`p < first` 不显示；`p > last` 按 `hold` 处理（规则和 `sequence.timeline` 完全一样，它就是用那个算的） |
| 时长 | `f >= start + duration` 不显示 |

例：`frames=(1, 6)`，`start=1, offset=2, speed=0.5, loop=True`，父帧 1..9 放 `3 3 4 4 5 5 6 6 1`。

### 为什么默认是原生的组加 NLA

先看过 Blender 自己"把另一个场景拿进来"的几条路：
- 合成器的 Render Layers 节点可以指向别的场景，但它只给那个场景的原始渲染层，不跑那个场景自己的合成器（我们的混合模式、模糊、多渲染层叠加都在合成器里），而且没有帧偏移和变速；`finalize` 每次重建合成树，也放不进这种节点。
- 序列编辑器的场景条带有偏移和变速，也会跑那个场景的合成器，但它的输出进不了我们的图层栈，排不进 z 顺序。

所以 `'native'` 换了个思路：预合成本来就是 `core.group`（"先合成成员，再当一层"），时间轴交给 NLA：
1. 新建一个私有场景（大小 `size`、帧范围 `frames`），在它里面跑 `build`（调整图层、剪贴等只看得到预合成自己的图层）。
2. 把建出来的物体挪进父场景，私有场景删掉。
3. 这些物体、它们的材质节点树、新建的节点组上的动作，全部从"当前动作"挪进一条 NLA 轨道（轨道名 `precomp <名字>`）：起点和 offset 是条带位置和动作范围，speed 是条带的 Scale，循环是 Repeat，来回放是正放和倒放（Reversed）的条带交替。
4. 顶层图层收进组 `name`；组的空物体放在 `rect` 的左上角，按 `rect / size` 缩放。
5. `clip=True` 时加一个不画出来的白色矩形 `<名字>.frame`（预合成画面大小，组成员），当组的轨道蒙版。
6. 该隐藏的帧（开始前、`duration` 之后、`hold='hide'` 放完、负 offset 推迟的那几帧）用组不透明度的硬切关键帧做（成员自己的 `show` 关键帧照样在里面起作用）。

两个实测的细节（`tests/comp`）：Blender 把正好落在两个条带交界的那一帧算给**前一个**条带；常量关键帧在 1/3 这种速度下会读到 0.9999 这样的时间。所以每个条带的动作范围起点往后推 0.001 帧、终点往前收 0.001 帧（重复的条带保持精确周期），起点按精确值摆，不会越摆越偏。

在 Blender 里能改的：NLA 编辑器里每条轨道就是一个成员的时间（拖条带、改 Scale、Repeat）；组的位置、缩放、不透明度、效果栈；成员本身。

`'native'` 的限制：
- 帧号取自**场景帧**的内容（编号图片序列、视频、`glsl` / `gltf` 层，它们用 `image_user.frame_offset` 加场景帧）没法用 NLA 平移，会报 `NotImplementedError`，提示改用 `mode='render'`。改名不连号的序列（最多 12 张，按 `Index` 关键帧换图）没问题。
- 预合成套预合成：外层 `hold` 是 `'loop'` / `'pingpong'` 时报错（里层的 NLA 条带没法跟着重复）；外层 `'last'` 而且放到了末帧时也报错（里层会接着放，不会停住）。外层用 `'hide'`、`duration`，或者有一层用 `'render'`。
- 成员的关键帧挪进了 NLA，`readback.describe` 只读当前动作，所以成员的 `keys` 不在 `keys` 里，而在 `nla` 字段里：每条轨道的条带（起点、Scale、Repeat、倒放）和条带动作的关键帧（动作时间）。在父场景里再给成员打关键帧，会落在 NLA 之上的新动作里，按父场景的帧算。
- 组不透明度被用来隐藏：别再用 `core.key_opacity(预合成, ...)`，会和它打架；要整体淡入淡出，给内容打，或者再套一个组。
- `clip=True` 多一个渲染层（轨道蒙版的源）。
- 私有场景里的物体和父场景同名时会被 Blender 改成 `名字.001`。`build` 里别按名字去找 `bpy.data.objects`，用图层函数返回的句柄；`collection='名字'` 在 `build` 里会找到父场景同名的集合，别用。

返回的 `Precomp`：组的空物体上 `k2d_kind = 'group'`，`k2d_source` 是 JSON：`role = 'precomp'`、`mode`、`frames`、`size`、`rect`、`start`、`duration`、`offset`、`speed`、`hold`、`build`（函数名）、
`layers`（顶层成员）、`strips`（每个动作几个条带）、`retimed`（挪了几个数据块的动画）、`frame`。`h.rows` 是私有场景的 `describe`，`h.frame` 是裁剪用的矩形层。

### `mode='render'`

1. 私有场景按 `core.new_scene` 的设置建（正交相机、1 次采样、Standard、透明底），跑 `build`。
2. 用 `readback.describe(私有场景)`，加上它读进来的图片文件（路径、大小、修改时间）、画面大小、帧范围、fps、渲染引擎，算一个哈希。
3. 只渲染父场景真正用到的预合成帧，存成 RGBA PNG（缓存目录 `pc_<哈希>/S####.png`）。哈希一样、文件已在就不渲染。
4. 私有场景和它建的物体、网格、材质、图片、动作、集合全部删掉；共用的 `blender2dkits.*` 节点组留着。
5. 按父帧做一组硬链接 `place_<哈希>/P#####.png`（链接不了就复制），用 `sequence.sequence_layer` 一帧对一帧放进来。

透明度：`finalize` 最后一步是在**预乘**的画面上把 sRGB 解码成线性，PNG 写出时又先反预乘再编码，所以半透明像素存下来是 `s = enc(dec(c·a)/a)`，不是 `c`
（`a` 为 0 或 1 时没差别）。按 16 位渲染，再用 `c = enc(a·dec(s))/a` 换回来，存 8 位直通 alpha。实测半透明图层放进预合成和直接画差 1 个码值。

缓存目录：`set_cache_dir(path)` / `cache_dir()`，默认 `$BLENDER2DKITS_PRECOMP_CACHE` 或 `<临时目录>/blender2dkits_precomp`。.blend 里用相对路径指向这些 PNG（`core.save` 做的），缓存删了就得重跑脚本。

返回的图层：`k2d_kind = 'precomp'`，`k2d_source` 同上（`mode = 'render'`，另有 `hash`、`cache`）。`layer.bake = {'folder', 'rendered', 'cached', 'frames', 'hash'}`，`layer.rows` 同上。

`'render'` 的限制：哈希只认 `describe` 读得出的东西和读进来的图片文件（`shader_layer` 的节点公式、`bake` 函数的代码、字体改了要 `cache=False`）；`build` 每次都跑；是烘好的图，改了要重跑这一句；
调用前父场景已经渲染过也没关系（会先把父场景的分层集合拆回去，下次渲染再建）；`readback` 跳过 `precomp` 的计时节点，不列进 `keys`。

## 首尾相接：`series`

`series(items, start=None)` -> `[(layer, first_frame, duration), ...]`

Remotion 的 `<Series>`。`items` 是字典列表，一个接一个放：

| 键 | 说明 |
|---|---|
| `build`（预合成） | 其余键就是 `precomp` 的参数：`name`、`rect`、`frames`、`speed`、`loop`、`z`、`effects` …… |
| `sequence`（图片序列） | 值是 `sequence_layer` 的 `frames`；其余键是它的参数：`name`、`rect`、`numbers`、`hold`（默认 `'hide'`）、`z` …… |
| `duration` | 占多少个父帧（Remotion 的 `durationInFrames`）。默认放完一遍：预合成是 `ceil((last - first + 1 - offset) / speed)`，序列是文件编号跨度减 `offset` |
| `gap` | 和上一段结尾之间空几帧（Remotion `<Series.Sequence offset>`），负数就是重叠 |

`start`：第一段从父场景第几帧开始，默认首帧。每段只在自己那几帧显示（预合成用 `duration`，序列用 `core.visible`）。

## 对照表

| AE / Remotion / CSS | 这里 |
|---|---|
| AE 调整图层、CSS `backdrop-filter`（作用于下面全部） | `comp.adjustment_layer(name, z, effects=[...], blur=, opacity=)` |
| AE 调整图层的不透明度 | `opacity=`、`comp.key_adjustment_opacity` |
| Photoshop 剪贴蒙版、AE "Alpha 遮罩" 用下一层 | `comp.clip_to_below(layer)` |
| AE 预合成 | `comp.precomp(name, build, rect, frames)` |
| AE 时间伸缩、时间重映射（匀速） | `speed=`、`offset=`（`'native'` 下就是 NLA 条带的 Scale 和动作范围） |
| Remotion `<Sequence from={F} durationInFrames={D}>` | `precomp(..., start=F, duration=D)` |
| Remotion `<Loop durationInFrames={N}>` | `precomp(..., frames=N, loop=True)` |
| Remotion `<Freeze frame={n}>` | `precomp(..., frames=(n, n))`（`hold='last'`） |
| Remotion `<Series>` / `<Series.Sequence offset>` | `comp.series([...])`、`gap=` |

## 测试

`python tools/run.py tests/comp/run.py`（240 × 120 和 200 × 100 的小场景，8 位码值，按公式算期望值），71 项：
- 调整图层：反相只作用在下面（背景、A），上面两层原样，误差 0；opacity 0.25 / 关键帧 0 / 1 都对上 `c·(1-o) + (255-c)·o`，最大差 0.25；
  blur σ 3 的边和高斯公式比最大差 0.51，上面的层边缘不糊；组里的调整图层只灰掉组里下面的成员，组外背景不动；`update_adjustment` 收进后加的层，别的父级不收
- 剪贴：抗锯齿三角形当底，按底层覆盖率算期望，最大差 0.86；底外一个像素都没有；剪贴链共用底层
- 预合成，两种模式各跑一遍：一个每帧移 10 像素的方块，4 种时间设置（起点；offset 2 + 0.5 倍速 + 循环；2 倍速 + 来回；时长 3）在 12 个父帧上和手写公式、`precomp_timeline` 都一致；
  预合成套预合成（外层起点 3 + `'hide'`，里层 2 倍速）；半透明内容和直接画差 0（native）/ 1（render）个码值；预合成里套预合成加调整图层；先渲染过的父场景照样对；
  私有场景删干净，只剩一台相机；`build` 里调 `new_scene` 被拒，文件没坏；两种模式 12 帧逐像素最大差 1
- native：关键帧真的挪进了 NLA（offset 那段加一个 Repeat 条带，Scale 2；来回放是正倒交替的条带）；预合成是带轨道蒙版的组；`size` 20 × 20 放大 2 倍到 `rect`，
  伸出画面的部分被裁掉，`clip=False` 不裁，外框逐像素对；编号图片序列在 native 下被拒（提示 render）、不留垃圾，在 render 下正常
- render：第二次不渲染，`cache=False` 重渲
- `series`：两个预合成加一个图片序列，空帧和重叠都对，每段只在自己那几帧
- `readback`：调整图层是 `group`，`source.role = 'adjustment'`；剪贴是 `matte`；native 预合成是带 `source.role = 'precomp'` 的组（成员含 `.frame`，`matte` 指向它）；
  render 预合成 `kind = 'precomp'`；存盘后在新 Blender 打开（NLA、组、蒙版都在），4 帧逐像素一样，`describe` 一样
- 报错：下面没东西、speed 0、`loop` 和 `hold` 冲突、起点在场景之外、没混合标记时给 opacity 打关键帧

没测：`'render'` 的 `size` 拉伸、带缓动（`curve=`）的关键帧变速后的样子（NLA 会在小数时间上求值，所以变速后缓动是连续的，这是想要的，但没量）、
几百帧的长预合成（`'pingpong'` 每个来回两个条带）、预合成里有文字层、Mac。

## Adding a layer or group

`comp.attach(group, parent)` adds an ungrouped Kit layer or group to a Kit group in the active scene. Pass handles or their objects. This keeps local coordinates. Use the parent handle to update its members list. Existing parents and cycles are rejected.

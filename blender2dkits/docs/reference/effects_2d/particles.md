> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.particles

2D 粒子层：火花、灰尘、碎片、彩纸。用的是 Blender 原生的几何节点**模拟区域**（Simulation Zone）。每个发射器是一个物体，挂一个几何节点修改器，跑共用的节点组 `blender2dkits.particles`。所有参数都是修改器输入：人打开 .blend 就能在属性面板里改、能打关键帧。

```python
from blender2dkits import core, fx, particles
sc = core.new_scene('demo', 1, 60, 1920, 1080)
core.color_layer('bg', (0, 0, 1920, 1080), '#101418', z=1)
L = particles.emitter_layer('sparks', None, (1, 60), rate=40, seed=7,
                            emitter=('point', 960, 760), speed=14, speed_jitter=5, direction=-90, spread=70,
                            gravity=0.6, drag=0.02, life=30, life_jitter=8,
                            size=(5, 1), fade_out=0.3, color=['#ffd27a', '#ff8a3d'], shape='streak',
                            z=20, blend='screen', effects=[fx.glow(blur=6, color='#ffb060')])
particles.key_input(L, 'Rate', 0, 40)      # 第 40 帧起不再发射（硬切）
particles.bake()                           # 改过输入或关键帧后重新烘焙
core.render(sc, range(1, 61), 'out')
```

粒子层是一个普通的层：可以放在任意层之上、之下或某个分组里，用 `rect` 只盖一小块，`effects=`、蒙版、遮罩、`blend` 都照常能用。它不会改变下面的画面，只在粒子所在处加东西。

**颜色怎么取：** 上面例子里的 `#ffd27a`、`#ff8a3d` 是占位，不是默认值（默认是 `#ffffff`）。粒子色请取自当前画面的主色：亮色点缀取画面里最亮的强调色，暗背景上的发光用 `blend='screen'` 或 `'add'`；**亮底上不要用 `screen` / `add`**（加亮亮底几乎看不见），改用 `blend='normal'` 或 `'multiply'`，颜色取画面的深色或对比色，例如：

```python
# 浅色底：深色碎屑，不发光。blend 用 normal，颜色取画面里的深色，softness 让圆点边缘柔和（尘粒、颗粒感）
particles.emitter_layer('dust', (0, 0, 1920, 1080), (1, 120), rate=2, seed=3, emitter=('rect', 0, 0, 1920, 1080),
                        speed=0.6, direction=-90, spread=360, life=90, size=(10, 3), alpha=0.5, fade_in=0.2, fade_out=0.4,
                        color=['#3a3226', '#6b5a43'], softness=0.7, blend='normal', z=8)

# 暗底：多色渐变的火星，颜色沿寿命依次走过 4 个色标，screen 叠亮
particles.emitter_layer('embers', None, (1, 120), rate=6, emitter=('line', 200, 1000, 1700, 1000), speed=5, spread=40,
                        life=70, size=(8, 2), fade_out=0.4, color=['#fff1c9', '#ffb347', '#d9481c', '#3b1a12'], color_life='stops',
                        blend='screen', z=8)
```

## API

| 调用 | 作用 |
|---|---|
| `emitter_layer(name, rect=None, frames=None, rate=None, count=None, seed=0, emitter=None, emit=None, speed=5, speed_jitter=0, direction=-90, spread=0, gravity=0, drag=0, life=30, life_jitter=0, size=4, size_jitter=0, alpha=1, fade_in=0, fade_out=0, color='#ffffff', color_life=False, shape='circle', stretch=1, sprite=None, tint=False, rotation=0, rotation_jitter=0, spin=0, spin_jitter=0, align=False, flip=0, flip_jitter=0, z=1, opacity=1, blend='normal', effects=None, collection=None, scene=None, bake_now=True, softness=0.0, tint_mode=None)` -> `core.Layer` | 建发射器层，默认当场烘焙 |
| `bake(target=None, scene=None, force=False)` -> 名字列表 | 烘焙一个层，或场景里所有粒子层。输入、关键帧、帧范围都没变的层跳过（`force=True` 强制） |
| `is_baked(target, scene=None)` | 当前的烘焙是否对得上现在的输入和关键帧 |
| `evaluate(target, frame, scene=None)` -> dict | Blender 算出来的这一帧的粒子（读求值后的几何体）：`id x y w h rotation alpha t color`，按绘制顺序 |
| `set_input(target, name, value)` / `get_input(target, name)` / `inputs(target)` | 读写修改器输入，名字见下表。菜单用项名（`'Point'`、`'Streak'`），颜色用 CSS 颜色，P1 / P2 / Gravity 用 `(x, y)` |
| `key_input(target, name, value, frame, curve=None)` | 给修改器输入打关键帧，和工具包其他 `key_*` 一样：默认硬切，`curve=` 是从这一帧开始那一段的 CSS 缓动 |
| `params_of(target)` | 建层时的调用参数（`k2d_source`），`emitter_layer(**params_of(o))` 能重建 |
| `ensure_particles_group()` | 共用节点组，没有就建，版本不对就原地重建 |
| `INPUTS`、`GROUP`、`MODIFIER` | 输入表、节点组名、修改器名（`'Particles'`） |

## 参数

坐标都是画面像素（左上角原点，y 向下）。

| 参数 | 单位 | 含义 |
|---|---|---|
| `rect` | px | `(x, y, w, h)` 裁剪框，框外不画；None 是整个画面 |
| `frames` | 帧 | `(first, last)`：层只在这些帧显示，也是默认的发射窗口 |
| `rate` | 个/帧 | 持续发射，窗口 `emit=(e0, e1)`，默认 `frames`，再默认场景帧范围 |
| `count` | 个 | 一次爆发，全部在 `emit` 那一帧出生（默认第一帧）。`rate` 和 `count` 只能给一个 |
| `emit` | 帧 | 可以早于场景第一帧：等于预热，开场时画面里已经有粒子 |
| `seed` | 整数 | 同参数同 seed，结果一样 |
| `emitter` | px | `('point', x, y)`、`('line', x1, y1, x2, y2)`、`('rect', x, y, w, h)`、`('circle', cx, cy, r)`（圆面）、`('ring', cx, cy, r)`（圆周）、`('path', d)` 或直接给 SVG 路径字符串（沿轮廓，按长度均匀）。默认 `rect`（或画面）的中心点 |
| `speed`, `speed_jitter` | px/帧 | 初速度在 `speed ± jitter` 里均匀取 |
| `direction` | 度 | 0 向右，90 向下（屏幕上顺时针为正），默认 -90 向上；`'radial'` = 背离发射器中心 |
| `spread` | 度 | 散布锥的全宽 |
| `gravity` | px/帧² | 一个数（向下），或 `(gx, gy)` |
| `drag` | 每帧比例 | 每帧损失的速度比例，0 <= drag < 1 |
| `life`, `life_jitter` | 帧 | 寿命 `life ± jitter` |
| `size` | px | 圆的直径 / 方块边长 / 贴图宽度。一个数，或 `(出生时, 寿命结束时)`，中间线性 |
| `size_jitter` | 比例 | 0.3 = 每个粒子大小乘 1 ± 30 % |
| `alpha` | 0..1 | 每个粒子的不透明度；整层的是 `opacity` |
| `fade_in`, `fade_out` | 寿命比例 | 线性淡入、淡出占寿命的多少，0 = 不淡 |
| `color` | CSS 颜色 | 一个，或最多 4 个的列表（每个粒子随机挑一个） |
| `color_life` | | True：从第 1 个颜色渐变到第 2 个；`'stops'`：依次走过给出的全部颜色（2 到 4 个，等距），例如火星 白 -> 橙 -> 红 -> 暗红 |
| `softness` | 0..1 | 只对圆形粒子：边缘淡出占半径的比例。0（默认）= 原来的 1 px 硬边；1 = 从中心到边缘的柔和光斑。方块、长条、贴图的边不变 |
| `tint_mode` | | 贴图粒子怎么吃颜色：`'multiply'`、`'screen'`、`'add'`、`'flat'`（整张贴图的形状涂成纯色，当剪影用）。给了就等于 `tint=True`；默认 None = 原来的行为（`tint=True` 是相乘） |
| `shape` | | `'circle'`、`'square'`、`'streak'`（沿速度方向的长条，长 `size + 速度 × stretch`）、`'sprite'` |
| `stretch` | 帧 | 长条拖尾：最近 `stretch` 帧走过的距离 |
| `sprite` | 路径 | 一张 PNG，画 `size` px 宽，高按原图比例；给了就是 `'sprite'`。`tint=True` 乘粒子颜色 |
| `rotation`, `rotation_jitter` | 度 | 初始角度，顺时针 |
| `spin`, `spin_jitter` | 度/帧 | 自转 |
| `align` | | True：角度再加上速度方向 |
| `flip`, `flip_jitter` | 度/帧 | 彩纸翻转：高度乘 `|cos(随机相位 + flip × 年龄)|` |
| `z`, `opacity`, `blend`, `effects`, `collection` | | 和其他层一样：前后顺序、整层透明度、16 种 CSS 混合、`fx` 效果栈 |

## 修改器输入（在 Blender 里改的就是这些）

建层时上面的参数都写进修改器输入，之后以修改器为准。属性面板里的名字：

| 组 | 输入 |
|---|---|
| 发射 | `Seed`、`Burst`（勾上 = 爆发）、`Rate`、`Count`、`Emit Start`、`Emit End` |
| 发射器 | `Emitter`（下拉：Point / Line / Rect / Circle / Ring / Path）、`Emitter Object`（Path 用的曲线物体）、`P1`、`P2`、`Radius` |
| 运动 | `Speed`、`Speed Jitter`、`Direction`、`Spread`、`Radial`、`Gravity`、`Drag` |
| 寿命和外观 | `Life`、`Life Jitter`、`Size Start`、`Size End`、`Size Jitter`、`Alpha`、`Fade In`、`Fade Out` |
| 颜色 | `Color 1`..`Color 4`、`Color Count`、`Color Over Life`、`Color Stops`（勾上 = 寿命内依次走过全部 `Color Count` 个颜色）、`Softness`（圆形软边） |
| 形状 | `Shape`（下拉：Circle / Square / Streak / Sprite）、`Stretch`、`Sprite Aspect`、`Tint`、`Tint Mode`（0 相乘 / 1 滤色 / 2 相加 / 3 纯色） |
| 角度 | `Rotation`、`Rotation Jitter`、`Spin`、`Spin Jitter`、`Align`、`Flip`、`Flip Jitter` |
| 其他 | `Material`（层材质，别动）、`FPS`（场景帧率，`Delta Time` 是秒，要换成帧） |

- 发射器各形状怎么用 `P1` / `P2` / `Radius`：point 用 P1；line 是 P1 到 P2；rect 是 P1 = (x, y)、P2 = (w, h)；circle、ring 是 P1 圆心加 Radius。
- 颜色输入里存的是 **CSS 码值**，渲出来就是这个值。Blender 的取色框把它当线性色显示，所以框里的颜色看着会偏亮，这是显示问题，不影响结果。
- 关键帧路径是 `modifiers["Particles"].properties.inputs["Socket_N"]["value"]`，`key_input` 帮你找。

## 节点组里做了什么

**模拟区域里，每一步（一帧）：**

1. 已有的点：按这一步的时长 `dt` 精确推进位置和速度。重力恒定、阻力线性时，`dv/dt = g - k v`（`k = -ln(1 - drag)`）有精确解：`v' = g/k + (v - g/k) e^(-k dt)`，`p' = p + (g/k) dt + (v - g/k)(1 - e^(-k dt))/k`；没有阻力时是 `p + v dt + g dt²/2`。年龄加 `dt`。
2. 新出生的点：`rate` 模式第 i 个粒子在 `e0 + i / rate` 出生（`i < floor((e1 + 1 - e0) × rate)`），爆发模式全部在 `e0`。这一帧该有多少个减去上一帧已有多少个，就是这一步新建的个数。新点按出生到现在的小数年龄先推进一段（同一个公式），所以不会一帧一帧扎堆。
3. 随机数：Random Value 节点，ID = 粒子序号，Seed = `Seed × 16 + 编号`（每种属性一个编号）。一个粒子的属性只看它自己的序号。
4. 旧点在前、新点在后合并（后出生的画在上面），删掉年龄 >= 寿命的点。

`dt = Delta Time × FPS`。在场景第一帧，区域跑一次、`dt = 0`，这时把出生时刻 <= 第一帧的粒子一次建好，这就是预热。

**模拟区域之后：** 按年龄 / 寿命算大小、透明度（淡入淡出）、颜色、角度、翻转；每个粒子放一个方片（四边各多 1.5 px 给抗锯齿留地方），实例化后合成一个网格，挂层材质。方片上存着这些属性：`k2d_px`（中心，px）、`k2d_w`、`k2d_h`、`k2d_rot`、`k2d_alpha`、`k2d_color`、`k2d_t`、`k2d_id` 等，`evaluate` 读的就是它们。

**材质：** 在每个像素中心按方片坐标算覆盖率。圆：`clip(r + 0.5 - 距离, 0, 1)`；方块和长条：两条轴各算一次像素和方块的重叠（转了角度时像素投影宽度 `(|cos| + |sin|)/2`）；贴图：按方片坐标取图（线性插值）。乘粒子透明度和颜色的 alpha，然后接工具包的效果栈和 Opacity，跟其他层一样。渲染设置是 1 次采样、过滤 0，着色正好落在像素中心，所以边缘是解析的抗锯齿，不是硬边。

## 烘焙：后台逐帧渲染要做的事

实测（Blender 5.3 后台）：

- 不烘焙时，模拟区域只在**按顺序逐帧**求值时往前走。从第 5 帧直接跳到第 12 帧，拿到的还是第 5 帧的状态。`core.render` 可能按任意帧列表渲，所以必须烘焙。
- `bpy.ops.object.geometry_node_bake_single(session_uid=, modifier_name=, bake_id=)` 在后台能用，要 `context.temp_override(scene=, view_layer=, object=, active_object=, selected_objects=)`。烘焙范围是场景帧范围，存储方式 `PACKED`（打包进 .blend，存盘重开还在）。烘好后任意跳帧、任意视图层渲染都对。
- 所以 `emitter_layer` 建完就烘一次（`bake_now=False` 可以不烘）。之后用脚本改了输入、打了关键帧、改了场景帧范围，要再调 `particles.bake()`；它记着烘焙时的输入和关键帧的哈希（`k2d_baked`），没变的层不重烘。
- 在 Blender 界面里改：修改器面板的 Bake 区（或物体属性 > 物理 > Simulation Nodes）里先 Delete Bake，拖时间轴从第一帧播一遍就能实时看到效果，满意了再点 Bake。烘焙后改输入不会自动更新，要重烘。

## 读回、确定性、存盘重开

- `k2d_kind = 'particles'`，`k2d_source` 是建层时的调用参数（JSON），`readback.describe` 报成 `kind` 和 `source`；`rect` 是裁剪框（没给就是整个画面）。修改器输入后来被人改过的话，`source` 不会跟着变，看现值用 `particles.inputs(layer)`。打了关键帧的输入在 `keys` 里，路径是原始数据路径。
- 确定性：同参数同 seed，求值出来的位置逐位相同；重新烘焙结果也一样；同一帧渲两次像素一样。
- 存盘重开：烘焙数据在 .blend 里，新开的 Blender 里渲染逐像素一样，`evaluate` 结果逐位一样，`is_baked` 仍为 True。在新开的文件里改 `Seed` 再烘，粒子会动；改回去再烘，又回到原样（测试里做过，就是人在界面里调参的路子）。

## 实测耗时

开发机 RTX 5060 Ti，Windows，1920×1080，粒子数稳定在 N 个（圆点，带淡出）：

| 粒子数 | 建层 + 烘焙 30 帧 | 渲染（每帧） |
|---|---|---|
| 500 | 0.49 s | 约 180 ms |
| 3000 | 0.52 s | 约 180 ms |

渲染时间基本只看画面大小，几千个方片对 Eevee 不算什么。烘焙是几何节点在 CPU 上算，几千个粒子一帧不到 20 ms。

## 限制

- 只支持一张贴图（不能每个粒子随机挑一张）；贴图缩小时靠 GPU 自己的 mip，没有专门的滤波。
- 粒子之间只有 `over` 叠法（后出生的盖在上面），没有粒子之间的相加；要发光感用 `blend='screen'` 或 `fx.glow`。
- 没有碰撞、吸引子、湍流；发射器本身不能动（可以给 `P1` 打关键帧，但已出生的粒子不跟着走）。
- 大小和透明度随寿命只有线性两端（`Size Start` / `Size End`、淡入淡出），没有任意曲线。
- 改了输入要重新烘焙才会在 `core.render` 里生效。
- 方块、长条转了角度时覆盖率是近似（面积误差在 0.1 % 量级）；圆和不转的方块是精确的。

## 测试

`python tools/run.py tests/particles/run.py`（100 多项）：共用节点组和全部修改器输入、菜单、读回；求值出来的运动和精确公式比（误差 0.0000 px）、按 rate 的小数出生时刻、绘制顺序；渲染结果和按求值粒子算出的整幅预期图逐像素比（最大 0.82 个码值），孤立粒子的质心和求值中心比（最大 0.02 px）；淡入淡出、寿命、颜色和大小随寿命；效果栈；发射器五种形状、radial、长条、自转、翻转、预热；给输入打关键帧、烘焙过期检测和重烘；贴图原尺寸和旋转 90°、裁剪框；确定性；readback；存盘后在新 Blender 里重开（渲染、求值、改 Seed 再烘）；1080p 下 500 / 3000 个粒子的耗时。

Line emitter endpoints are in frame pixels. Pass `emitter=('line', x1, y1, x2, y2)` or
`emitter=('line', (x1, y1), (x2, y2))`. A packed pair or four-tuple also works as `('line', endpoints)`.

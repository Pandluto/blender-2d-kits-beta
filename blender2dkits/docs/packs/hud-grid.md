> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.kits.analytical_grid（分析数据工业感平面构成体系）

源于制图 / 数据分析工业平面（FUI / Cartographic Grid）构成法。主模块 `kits/analytical_grid.py` **仅依赖 NumPy**，把一整套工业平面拆成 6 类可以单独调用、混搭的子手法，全部画在你自己的 float32 `[0,1]`、`HxWx3` 画布上。

- **测试命令**：`python tools/run.py tests/kits_analytical_grid/run.py`（也支持纯 Python：`python -B tests/kits_analytical_grid/run.py`，可用环境变量 `BL_LAB_ROOT` 指定包所在目录）

---

## 1. 适用场景与配色

- **什么时候用**：数据测绘风开场、参数分析过场、黑白灰为主的高秩序 FUI 卡片切入。
- **原片的配色是这样的（换画面时改这些参数）**：炭灰底 `CHARCOAL_BG`（`#18191B`）、很深的压阵圆 `PURE_BLACK_ANCHOR`（`#030304`）、冷灰到近白的线。函数签名里的默认颜色都是这一套，是**这一个设计的默认值，不是用法要求**。
- 层次的做法是通用的：背景 → 正交辅网（最弱）→ 主等高线 / 3D 线框（中）→ 亮色核心与方点（最强，加柔晕）。明暗关系要保持，具体颜色按你的画面换：暗底用亮线，亮底（蓝天、白纸）就用深色线、浅色圆盘。
- 所有 `draw_*` 的颜色参数收 `(r, g, b)`，0–255 或 0–1 都行（最大值超过 1 当 0–255）。

---

## 2. 哪些函数会改你的画布

| 函数 | 对画布做什么 | 怎么控制 |
|---|---|---|
| `render_ortho_local_grid` | 只在 `rect` 里画线，`rect` 外不动 | `alpha`、三种颜色、三种线宽 |
| `draw_tilted_orbit_ring`、`draw_wireframe_ridge`、`draw_wireframe_cube`、`draw_signal_waveform` | 只覆盖线条经过的像素 | `color`、`width`、`alpha` |
| `draw_negative_disc_anchor` | **盘面是实心圆，会把圆里面的背景（等高线、网格）整个盖掉**，这是它的用途（压住杂讯）；加环和亮核 | `disc_color`、`ring_color`、`inner_rings`、`core_color`、`alpha`（< 1 时只染色不盖掉） |
| `draw_fui_node_callouts` | 引线、方点、字、点阵；方点是实心方块 | `line_color`、`node_color`、`code_color`、`dot_color`、`alpha` |
| `apply_additive_glow` | 返回新数组，不改传入的画布 | `blend='add'`（会过曝）或 `'screen'`（不会过曝）、`strength` |
| `build_topo_contour_field` | 只返回强度图，不画 | `seed`、`center` |

**没有任何一个函数会把整张画布铺满。** 所有 `draw_*` 都是就地修改（直接写传入的画布）。要保留原图，先 `canvas.copy()`，或者用下面第 4 节的透明层方式。

---

## 3. 子手法清单（全部可单独调用）

| 子手法 | 作用 | 关键参数 |
|---|---|---|
| `render_ortho_local_grid(canvas, rect, *, cell=26, major_every=5, reveal=1.0, minor_color, major_color, frame_color, minor_width=1, major_width=2, frame_width=1, alpha=1.0)` | 局部正交工程网格，每 `major_every` 格一根主线，`reveal` 控制横向扫入 | `rect=(x0,y0,x1,y1)` |
| `build_topo_contour_field(w, h, *, phase=0.0, n_levels=24, thresh=0.055, seed=None, center=(0.5, 0.5))` | 多频有机高度场的等高线强度图，自己乘颜色后相加 / 滤色叠到任意位置 | `seed=None` 保持原地形，整数得到另一块可重复的地形；`center` 是峰的位置（占宽高的比例） |
| `draw_tilted_orbit_ring(canvas, center, rx, ry, rot_deg, color=None, *, width=1, ticks=0, tick_len=12, tick_phase=0, tick_color=None, alpha=1.0)` | 倾斜椭圆轨道环，可选内侧径向刻度 | `color=None` 是原片灰；传了 `color` 之后刻度默认取它的 0.88 倍，`tick_color` 可单独指定 |
| `draw_negative_disc_anchor(canvas, glow, center, radius, *, core_ratio=0.13, disc_color, ring_color, inner_rings, core_color, glow_color, alpha=1.0)` | 实心圆 + 同心环 + 亮核（同步写 `glow` 缓冲） | `inner_rings=((半径比, 颜色), ...)`，`()` 不画；`glow` 可为 `None` |
| `project_3d_points` / `draw_wireframe_ridge(..., color=None, cross_color=None, shade=True, width=1, cam_dist=5.2, alpha=1.0)` / `draw_wireframe_cube(..., color, width, cam_dist, alpha)` | 真 3D 透视投影，旋转双峰地形网格与透视立方体框 | `rot_y`、`rot_x`、`height_scale`；`ridge` 的 `color=None` 是原片的冷灰渐变（越近越亮），给了 `color` 就按它染并沿同一条渐变变暗，`shade=False` 取平色 |
| `draw_signal_waveform(canvas, p0, p1, *, phase=0.0, reveal=1.0, amplitude=42.0, color, width=1, alpha=1.0)` | 有机的示波器 / 书法感曲线 | `reveal` 画出进度 |
| `draw_fui_node_callouts(canvas, glow, nodes, edges, *, codes=(), dot_matrix_origin=None, reveal=1.0, node_size=10, line_color, node_color, glow_color, code_color, dot_color, line_width=1, dot_matrix_shape=(2, 4), dot_pitch=24, dot_radius=7.5, alpha=1.0)` | 细引线 + 方点 + 短编号 + 空心点阵 | `codes=((文字, (x, y), 倍数), ...)` |
| `apply_additive_glow(canvas, glow, *, radius=12, strength=0.65, blend='add')` | 两遍可分离盒式模糊（近似高斯）后叠回画布 | `'add'` 加法、`'screen'` 滤色 |
| `draw_on_transparent(draw_fn, size, *args, **kwargs)` / `composite_rgba(canvas, layer, *, blend, opacity, origin)` / `downsample_box(img, factor)` | 透明层与合成辅助，见第 4 节 | |

### 线条与抗锯齿（修正）

`draw_line_aa` 以及所有基于它的线条都是**硬边、最近像素取样的细线，没有抗锯齿**（旧文档写过「2× 超采样抗锯齿」，实际没有这回事）。要柔边细线：在 `k` 倍大的画布上画（`width`、半径、坐标都放大 `k` 倍），再 `downsample_box(canvas, k)` 缩回去。线宽只有奇数像素：`width=1` 和 `2` 都是 1 px，`3`、`4` 是 3 px，`5`、`6` 是 5 px。`alpha < 1` 时，同一条宽线只混合一次（不会因采样点重叠而变深）。

### 字（`kits/_mono_font.py`）

内置 5×7 点阵字，不用字体文件。支持的字符：空格、`. , : - _ + = * / # % @ " ( ) < >`、数字 `0-9`、字母 `A-Z`（小写按大写画）。**没有** `! ? [ ] | ; ' &`、重音字母、中文、emoji：默认静默跳过（占一格位置），`draw_text_mono(..., on_missing='raise')` 报 `ValueError`，`'warn'` 发警告；`unsupported_chars(text)` 可以先检查。`draw_text_mono(canvas, x, y, text, color, *, scale=1, line_gap=2, alpha=1.0, on_missing='skip', upper=True)` 的 `alpha` 是字的透明度。

---

## 4. 最小调用示例

暗底（原片版本）：

```python
import numpy as np
from blender2dkits.kits import analytical_grid as ag

H, W = 1080, 1920
canvas = np.broadcast_to(np.array(ag.CHARCOAL_BG, np.float32), (H, W, 3)).copy()
glow = np.zeros_like(canvas)

ag.render_ortho_local_grid(canvas, (180, 200, 1160, 840), reveal=1.0)
topo = ag.build_topo_contour_field(900, 840, phase=0.4)
canvas[100:940, 120:1020] = np.clip(canvas[100:940, 120:1020] + topo[..., None] * 0.85, 0.0, 1.0)
ag.draw_negative_disc_anchor(canvas, glow, (470, 485), 240)
ag.draw_wireframe_ridge(canvas, (1520, 540), rot_y=0.55)
ag.draw_fui_node_callouts(canvas, glow, [(470, 485), (1080, 485)], [(0, 1)],
                          codes=[('F03', (1170, 275), 3)], dot_matrix_origin=(1180, 325))
out = ag.apply_additive_glow(canvas, glow)
```

### 换色板：蓝天白云的亮底画面

不要铺炭灰底，把线画到透明层上，再合成到你的图上；颜色用深海军蓝（线）和白（高光），柔光用 `'screen'`：

```python
import numpy as np
from blender2dkits.kits import analytical_grid as ag

W, H = 1920, 1080
INK, PALE = (14, 42, 85), (255, 255, 255)          # 深蓝线、白高光（按你的画面主色选）
sky = load_your_float_rgb_image()                   # HxWx3 float32 0..1，蓝天白云

def poster(canvas):                                 # 一层要画的东西；参数里的颜色都是自己的
    ag.render_ortho_local_grid(canvas, (180, 200, 1160, 840), minor_color=INK, major_color=INK,
                               frame_color=INK, alpha=0.35)
    ag.draw_tilted_orbit_ring(canvas, (900, 520), 520, 190, -28, color=INK, ticks=60, alpha=0.7)
    ag.draw_wireframe_ridge(canvas, (1520, 540), rot_y=0.55, color=INK, alpha=0.8)
    ag.draw_negative_disc_anchor(canvas, None, (470, 485), 200, disc_color=(238, 244, 252), ring_color=INK,
                                 inner_rings=((0.7, INK), (0.4, INK)), core_color=INK, alpha=0.9)

layer = ag.draw_on_transparent(poster, (W, H))      # 只有被画到的地方不透明，其余全透明
frame = ag.composite_rgba(sky.copy(), layer)        # 也可以 blend='multiply' / 'screen' / 'add'，opacity=0.8
glow_buf = np.zeros_like(frame)                     # 要柔光的话：自己往 glow_buf 里画亮点，再
frame = ag.apply_additive_glow(frame, glow_buf, blend='screen')
```

`draw_on_transparent` 把 `draw_fn` 在黑、白两张画布上各画一次，由差值还原出每个像素的颜色和 alpha（对不透明线条和 `alpha < 1` 都是精确的）。所以 `draw_fn` 只能写它收到的画布，别依赖外部状态；传进去的 `glow` 缓冲会被写两次（内容相同）。

---

## 5. 动起来：先过曲线再传

`reveal`、`phase`、`radius`、`height_scale`、`n_levels` 这些参数是逐帧传进来的普通数。如果直接传线性的 `t`，动起来就是匀速、没性格。先用曲线接口算出值再传：

```python
from blender2dkits import curves

for f in range(1, 49):
    reveal = curves.remap(f, 1, 24, 'ease-out-expo')            # 帧 1..24 之间的进度，过 ease-out-expo（区间外的取值以 curves.remap 的文档为准）
    ridge_h = curves.remap(f, 10, 40, 'ease-out-cubic')
    breath = curves.value('drift', (f - 1) / 47)                # 或者直接对 0..1 的 t 取值
    canvas = base.copy()
    ag.render_ortho_local_grid(canvas, (180, 200, 1160, 840), reveal=reveal)
    ag.draw_wireframe_ridge(canvas, (1520, 540), rot_y=0.55, height_scale=ridge_h)
    topo = ag.build_topo_contour_field(900, 840, phase=breath * 2.0)
    ...
```

（`curves.value(name, t)`、`curves.remap(frame, f0, f1, curve)` 是主包新增的曲线取值接口，这里按这个签名写；曲线名清单看 `docs/reference/motion/curves.md`。）

做法上的建议：

1. 每个元素各自一条 `reveal` / `radius` / `height_scale`，用不同的起始帧和不同的曲线（错峰、错开），而不是整张图一起缩放或推镜。
2. 入场用「快出慢停」的曲线（`ease-out-expo` 之类），出场再换另一条，不要整段用 `linear`。
3. `phase` 做呼吸微动，幅度别大，只让等高线慢慢漂。

---

## 6. 开工前核对

1. 画面主色是什么？线、盘面、核心的颜色要取得出对比，别沿用默认的冷灰。
2. 网格是局部框体还是整屏？默认示例是局部矩形，留出呼吸边；这是版面选择，不是限制，`rect` 可以铺满。
3. 压阵圆想不想盖掉背后的东西？想盖：用实色 `alpha=1`；只想让背景退后：用 `alpha` 或淡色盘面。示波线放在圆之后画，才会从圆上方切过。
4. 字符在支持集里吗（`unsupported_chars(text)`）？
5. 要抗锯齿吗？要的话用 `k` 倍画布 + `downsample_box`。

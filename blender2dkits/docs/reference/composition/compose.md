# 搭积木：每个元素都能借别的手法的零件

**每个效果都能挂到任意图层或分组上，手法文档里的「整套」只是一种搭法。** 硫酸纸手法不必带着一整张纸，晕墨可以单独挂在一颗星上；故障可以只挂在一个 HUD 小件上；发光可以挂在任何带透明度的东西上。工具包里没有「这个效果只能配那个手法」的限制，缺的是示例。这一篇讲怎么把零件拆出来用，配套的可运行示例是 [`examples/07_compose_element.py`](../../../examples/07_compose_element.py)。

先说结论：新加一个元素，不要只做「造形」就停。每个元素过三道工序，每道工序都去别的手法里找零件。

## 一、三道工序

| 工序 | 做什么 | 常用零件（都是真实存在的函数，参数以各模块文档为准） |
|---|---|---|
| **造形** | 把元素的外形做出来 | `shape.path_layer(name, d, fill=, stroke=, ...)`（SVG 路径，曲线星、箭头、线框）、`shape.radial_gradient_layer`、`core.poly_layer` / `ring_layer` / `line_layer`、`text.text_layer(name, text, font=, size_px=, x=, y=, color=, reveal=, ...)`、`text.glyph_layers`；kits 里画出来的东西（见第四节，先画到透明层再变图层）；`reion.acid_star_layer`、`petal_cross_layer`（现成的星形和花瓣，**默认颜色是 REION 的深墨 `#1F242F`，要改 `color=`**） |
| **质感** | 让它不像「刚画出来的矢量」 | `layer.effects` 里挂任意 `fx.*`：`fx.ink_bleed`（晕墨）、`fx.scan_jitter`（扫描带故障）、`fx.glow`（光晕）、`fx.wave_warp` / `fx.turbulent_displace`（形变）、`fx.edge_hollow`、`fx.scanlines`、`fx.photomosh` / `fx.ionization`（玻璃色散）、`fx.roughen_edges`（毛边）、`fx.drop_shadow`、`fx.bevel_alpha` 等；已有图层用 `fx.add(layer, fx.xxx(...))` 追加，用 `fx.of(layer)[i]` 取句柄给参数打关键帧 |
| **运动** | 进场、停留、出场，加轨迹 | `anim.in_hold_out(target, prop, frames, values, curves=)`（一次写完三段）、`anim.ease`、`anim.follow_path(layer, d_or_points, frames, ...)`（沿曲线走）、`anim.stagger(layers, key_fn, every=, start=)`（错开）、`anim.key_position` / `key_scale` / `key_rotation`（绕锚点）、`anim.wiggle`、`anim.loop`；曲线名见 [`curves.md`](../motion/curves.md)，数值型参数（`reveal`、`phase`）用 `curves.remap(f, f0, f1, 'ease-out-expo')` 先过曲线 |

「借零件」的意思是：只取手法里有用的那一个子效果，不取它的纸、底色、整屏反色、整屏扫描线。取之前先看该手法文档开头「会改什么」那一段，下面零件表的最后一列写了每个零件的默认皮肤。

## 二、零件表

「能挂在什么上」：图层 = `core.*_layer` / `text_layer` / `sequence_layer` / `shape.path_layer` 返回的图层；分组 = `core.group(...)`；调整图层 = `comp.adjustment_layer(...)`，作用在它下面所有层上；numpy = 函数直接写你的 float32 画布，不是图层效果。

### 硫酸纸（`tracefx`，文档 [tracefx.md](../compatibility/tracefx.md)）

| 零件 | 来自 | 能挂在什么上 | 一句话用途；默认皮肤 |
|---|---|---|---|
| `fx.ink_bleed` | 硫酸纸 | 图层、分组 | 笔画边缘洇开，只要晕染不要纸。**需要干净的透明边**（透明底的形状、文字）；默认以 `multiply` 叠一圈和墨同色的晕，半径按 `scale='auto'` 跟分辨率走（1080p 有 0.78 的下限） |
| `fx.ink_extract` | 硫酸纸 | 图层（扫描件、numpy 图） | 把白纸上的黑线提成无白边的透明墨线（`mode='soft_ink'` / `'threshold'` / `'line_valley'`），再配 `ink_bleed` |
| `fx.trace_paper` | 硫酸纸 | 调整图层，或图层 | 在它下面的东西前面盖一张半透明的纸（模糊、纤维、纸边）。**默认偏厚的暖灰白**，亮底请 `paper_opacity=0.15–0.32` 并染成衍生色 |
| `fx.paper_edge` | 硫酸纸 | 图层、分组 | 毛边、内沿高光、投影，给任何剪影一圈「裁切的纸」的边 |
| `fx.sheet_clip` | 硫酸纸 | 图层、分组 | 把内容裁成旋转、圆角、毛边的一块 |
| `fx.homogenize` | 硫酸纸 | 调整图层 | 整体收尾：提黑、封白、颗粒、暗角。整屏改动，只在最上面用一次 |
| `tracefx.trace_layer(target_or_path, ...)` | 硫酸纸 | 已有图层 / 分组 / 图片路径 | 一步做「提墨 + 晕墨」，**默认把整层所有颜色拍成一种墨色**，要保留颜色请看它的 `mode` |
| `tracefx.trace_sheet`、`tracefx.holographic_hud` | 硫酸纸 | 新建一组 | 整套（多层纸 + 墨）。这是「整套搭法」，不是零件 |

### 风格化与色散（`stylefx`，文档 [stylefx.md](../effects_2d/stylefx.md)；故障在 `distortfx`）

| 零件 | 来自 | 能挂在什么上 | 一句话用途；默认皮肤 |
|---|---|---|---|
| `fx.scan_jitter` | `distortfx` | 图层、分组 | 水平扫描条带错位的故障，进场出场几帧用。**默认 `chromatic=3` 会把红蓝分开**，蓝色元素在亮底上会冒紫边和黄绿边；要干净就 `chromatic=0` |
| `fx.photomosh`、`fx.ionization` | REION | 图层、分组 | 玻璃折射加色散。**色散固定是左橙右青**，且默认较强；用前降 `intensity`、`mix`，或只用 `reion.ionization_flash(target, frame, ...)` 在一个时间点爆一下 |
| `fx.edge_hollow` | REION | 图层、分组 | 提边缘线，把暗色内部「掏空」成浅色。**会改色**：`hollow_color` / `outline_color` 要换成你的色板 |
| `fx.scanlines` | REION | 图层、分组 | 周期性扫描线；`mode` 选暗线或亮线，`color` 选线色。默认暗线 |
| `fx.find_edges`、`fx.roughen_edges`、`fx.simple_choker`、`fx.bevel_alpha`、`fx.inner_shadow` | `stylefx` | 图层、分组 | 提边线、边缘毛糙、收放边、斜面、内阴影；对应 AE 同名效果，参数少 |
| `fx.wave_warp`、`fx.turbulent_displace`、`fx.bulge` | `distortfx` | 图层、分组 | 只搬像素不改色的形变，单挂在一个元素上让它微微晃动 |
| `fx.pixel_stretch`、`fx.pixel_sort` | `stylefx` | 图层、分组 | **不传参数就会大面积改画面**，必须收窄参数，并放在自己独立的图层或分组上 |

### 发光与通用效果（`fx`、`lookfx`，文档 [fx.md](../effects_2d/fx.md)、[lookfx.md](../effects_2d/lookfx.md)）

| 零件 | 来自 | 能挂在什么上 | 一句话用途；默认皮肤 |
|---|---|---|---|
| `fx.glow(blur=, color=, strength=, threshold=, mode=, only=)` | `fx` | 图层、分组 | 外发光，光晕跟图层透明度走。**默认是黑色光晕垫在图层下面**；要亮光晕必须传亮色。`mode`：`'under'`（垫在下面）、`'over'`、`'add'`、`'screen'`。`add` / `screen` 会把光也叠到图层内部，**深色元素会被洗灰**，深色星配亮光晕用 `under`；浅色或暗底上的亮元素才用 `add` / `screen` |
| `fx.ae_glow`、`fx.halation`、`fx.light_rays` | `lookfx`、`gradefx`、`genfx` | 图层、分组 | 按亮度阈值发光、胶片溢光、光线 |
| `fx.drop_shadow(dx, dy, blur, color)` | `fx` | 图层、分组 | 投影，**默认黑色垫在下面** |
| `fx.chromatic_aberration`、`fx.duotone`、`fx.gradient_map` | `fx` | 图层、分组 | 色差、双色调、渐变映射；改色的类，先从色板取色 |

### kits 的子手法（文档 `kits_*.md`）

kits 里的函数大多直接写一个 numpy 画布；要变成图层，看第四节。

| 零件 | 来自 | 能挂在什么上 | 一句话用途；默认皮肤 |
|---|---|---|---|
| `inspection_boxes.apply_box_look(mode, beauty, box_slice=...)` 和 `look_*`（`xray`、`thermal`、`wire`、`halftone`、`dither`、`ascii`、`glitch`、`pixels` 等 14 种） | 窥视窗 | numpy（一张图或一块裁剪） | 给一块区域换一种「看法」；每个 Look 有固定色板，用 `palette_overrides=` / `look_kwargs=` 改；`compose_inspection_boxes(..., output='layer')` 可直接出透明层 |
| `industrial_slice.apply_cobalt_data_slice(crop_rgb, mode=, accent_rgb=)` | 工业切片 | numpy | 把一块图变成单色调的数据切片（`ascii_blue` / `scan_blue` / `solid_cobalt`）；**默认钴蓝**，传 `accent_rgb` 换色 |
| `industrial_slice.compose_data_slices(frame_rgb, slices, ..., output=)`、`draw_code_marquee_bars(frame_rgb, text, ..., output=)` | 工业切片 | numpy，`output='layer'` 出透明层 | 数据切片、反向代码跑马灯边栏；`scroll_px` 逐帧传进来做滚动 |
| `analytical_grid.draw_line_aa`、`draw_circle_outline`、`draw_filled_disc`、`render_ortho_local_grid`、`draw_tilted_orbit_ring`、`draw_wireframe_ridge`、`draw_wireframe_cube`、`draw_signal_waveform`、`draw_fui_node_callouts` | 测绘分析 | numpy；`analytical_grid.draw_on_transparent(draw_fn, size, ...)` 得到透明层 | 细线、网格、轨道环、线框、示波线、节点引线加编号；颜色参数全是自己的，默认是炭灰底上的冷灰 |
| `analytical_grid.apply_additive_glow(canvas, glow, blend='screen')` | 测绘分析 | numpy | 给画好的点和线加柔光；`'add'` 会过曝，亮底用 `'screen'` |
| `chromatic_studio.apply_floor_caustic_wash(frame_rgb, ..., output=)`、`draw_precision_1px_punct(frame_rgb, ..., output=)` | 高明度色散棚 | numpy，`output='layer'` | 地面焦散的一层洗色；1 px 准星、箭头、白条这类精密标记 |
| `reion.acid_star_layer`、`petal_cross_layer`、`nebula_plate_layer`、`cv_callout_cluster`、`telemetry_perimeter`、`perspective_code_wall` | REION | 新建图层 / 分组 | 星、花瓣、星云板、标注簇、四边遥测字、透视代码墙；文档示例都先 `kits.load_kit('reion')`；颜色走 `palette=`，`reion.derive_palette(paper, ink)` 可以从两个颜色推出整套 |
| `reion.editorial_chapter_card`、`reion_motion_sequence` | REION | 新建一组 | 整套章卡和整段序列，**默认整屏纸底、暗场整帧反色**，是「整套」，不是零件 |

## 三、numpy 画的东西怎么变图层

kits 和 `analytical_grid` 的 `draw_*` 把东西画进一块 numpy 画布。要让它们成为**独立的图层**（可以单独挂效果、单独做进出场），分两步：

1. 画到透明层，得到 straight-alpha 的 RGBA。有两种来源：
   - 函数自己带 `output='layer'`（`compose_inspection_boxes`、`compose_data_slices`、`draw_code_marquee_bars`、`apply_floor_caustic_wash`、`draw_precision_1px_punct`）：返回 RGBA（`output='mask'` 只返回 alpha）。注意 `output='layer'` 一律按 `normal` 混合画，混合模式在图层上再设；
   - 没有 `output` 参数的 `draw_*`：用 `analytical_grid.draw_on_transparent(draw_fn, (宽, 高), *args, **kwargs)`，`draw_fn(canvas, *args)` 在黑白两张画布上各画一次，还原出 float32 RGBA。`draw_fn` 只能写它收到的画布。
2. 变图层：`core.image_layer(name, array=rgba, rect=(x, y, w, h), z=..., effects=[...])`。`array` 收 uint8 0–255 或 float 0–1、第 0 行在上、可带 alpha 通道的数组。

```python
from blender2dkits import core, fx
from blender2dkits.kits import analytical_grid as ag

def hud(canvas):                                   # 只能写 canvas
    ag.draw_line_aa(canvas, (6, 100), (634, 100), (13, 52, 86), width=3)

rgba = ag.draw_on_transparent(hud, (640, 150))     # float32, H x W x 4
core.image_layer('hud', rect=(640, 672, 640, 150), array=rgba, z=30,
                 effects=[fx.scan_jitter(amount=14, chromatic=0)])
```

**逐帧变化的东西**（比如一条线一点点画出来）：每帧生成一张 RGBA，用 `core.write_png(path, array)` 写成编号 PNG，再 `sequence.sequence_layer(name, (文件夹, 'hud_%03d.png'), rect, start_frame=, hold='last', numbers=(0, N-1))`。自由命名的文件最多 12 张（Eevee 贴图槽），多于 12 张必须用编号序列加 `numbers=`。示例 07 就是这样做的。

太复杂的话，可以只做一张静态的透明层，用图层的透明度、位置和效果关键帧做进出场，效果差一点但简单。

## 四、示例逐步讲解（`examples/07_compose_element.py`）

1920×1080，60 fps，186 帧。晴空渐变背景上放一组前景元素：一张硫酸纸，纸下垫着测绘网格，纸上是一颗网点星（带晕墨描边）、刻度环 HUD、两行大字、一条代码跑马灯。**每个零件来自不同的手法，每个都三段有动画**，不是「造形加一个效果」。

### 零件和它们的来源

| 零件 | 来自 | 用到的函数 | 进场 | 停留里在动什么 | 出场 |
|---|---|---|---|---|---|
| 纸 | `tracefx` | `fx.trace_paper`（`comp.adjustment_layer`，局部 `box`） | `angle` 摆进来、`box_y` 落下、`diffusion` 和 `paper_opacity` 升（`ease-out-expo`） | `evolution` 让纤维缓慢变化，`diffusion` 9→15 | 淡出（`ease-in-cubic`） |
| 网格 | `analytical_grid` | `render_ortho_local_grid` + `draw_on_transparent` → `core.image_layer` | `fx.linear_wipe` 从左擦出 | 垫在纸下面，被纸糊开（这是「纸」读得出的原因） | `fx.iris_wipe` 合拢 |
| 星身 | `inspection_boxes` | `look_halftone_45deg`，每帧算一张，`sequence_layer` | 网点从星心向外长出（`ease-out-expo`） | 一条亮带扫过，亮带里冒出浅色小点（周期 52 帧） | `dissolvefx.dissolve_layer`，边缘 `PALE` 光边 |
| 星的描边 | `tracefx` + `shape` | `shape.path_layer`（只描边）+ `fx.ink_bleed` | `shape.key_trim` 画出 | `bleed_radius` 8→26、`wicking` 6→14：晕墨洇开 | 和星一起溶解 |
| 光心、反向小星 | `shape` | `radial_gradient_layer`、`path_layer` | `pop` | 光心呼吸；小星反向转 | 同上 |
| HUD | `analytical_grid` | `draw_circle_outline`、`draw_line_aa`、`draw_tilted_orbit_ring`、`draw_fui_node_callouts`、`draw_text_mono`；2 倍超采样再 `downsample_box` | `rev` 先过曲线再画；`fx.scan_jitter` 开 16 帧 | 刻度环转、轨道节点绕行、读数每 2 帧跳字 | 故障 + `fx.radial_wipe` |
| 字 | `mask` + `tracefx` | `mask.add_mask('rect')` 右移擦出（三行错开 5 帧）；`fx.ink_bleed` | 蒙版擦出 | 晕墨半径放大 3 倍 | `fx.venetian_blinds` |
| 边栏 | `industrial_slice` | `draw_code_marquee_bars(output='layer')`，`scroll_px` 逐帧 | `linear_wipe` | 滚动 3.4 px / 帧 | `fx.block_dissolve` |
| 反相闪 | `fx` | `fx.invert` 加 `fx.duotone`，只在 F140、F141 | | | 星、HUD、字一起反相 |

颜色只有背景是给定的，`INK`、`MID`、`PALE` 三个色从背景色相推出来；不在色板里的颜色只出现在一个地方：反相闪。`fx.invert` 会把深蓝翻成暖黄，所以后面接一个 `fx.duotone`，它的 `dark` / `light` 用 `duotone_pair()` 解出来，使平时的 INK 和 PALE 保持原色，闪的时候两色对调，闪帧像素里没有偏暖的颜色（自检 11）。

### 三段动画怎么写

- **进场**：每个元素用 `anim.in_hold_out` 或 `ioh()`（示例里的小函数，给 fx 参数写同样的三段曲线）。星的 `pop` 缩放、`ease-out-expo` 旋转进来；元素之间错开 4 到 8 帧，各用不同的出场方式（擦、画、蒙版、故障、长出）。
- **停留**：F62 到 F140，78 帧（1.3 秒）。同时在动的有六件事，节奏不同：网点亮带（52 帧一遍）、刻度环（0.0215 弧度 / 帧）、轨道节点（0.04 弧度 / 帧）、读数（每 2 帧）、跑马灯（3.4 px / 帧）、晕墨（整段慢慢洇）。星整组还在 `drift` 曲线上慢转 26°。
- **出场**：F140、F141 反相闪两帧，之后各走各的：星溶解、HUD 径向擦除、字百叶窗、边栏块溶解、网格光圈、纸淡出，曲线是 `ease-in-cubic` / `ease-in-quint` 一族，和进场不同。

### 做这个例子时试出来的做法

- **晕墨要挂在细线和字上**：实心块上的晕墨读起来只是一圈柔和投影。描边（`stroke_width` 7）和 130 px 的字上，`wicking=6`、`fiber_scale=8`、`edge_pooling=0.9`、`bleed_radius` 8 以上，才能看出毛边和洇开。
- **纸要有东西可糊**：纸下面没有细节时，`trace_paper` 看起来只是一块发白的卡片。垫一层网格，纸里的网格变糊、纸外的清楚，纸才读得出来。
- **纸用 `comp.adjustment_layer(..., opacity=0.999)` 创建**，才能用 `comp.key_adjustment_opacity` 把它整个淡掉，包括纸边和投影；只把 `paper_opacity` 降到 0，纸边和投影还在。
- **`draw_code_marquee_bars` 的条高被限制在画布高的 1/4 以内**（`bar_h` 超过会被截成 12 px），所以画布要给 4 倍条高，条贴在画布底边。示例里 `BAR_RECT` 就是这么算的。
- **`fx` 句柄的 `mix` 在第一个关键帧之前取默认值 1**：故障只开在设定的帧时，先在第 1 帧打一个 `mix=0`，否则它在第一次开之前一直是开的（序列图层看不见，但检查读数会错）。
- **`scan_jitter` 在亮底上用 `chromatic=0`**。
- **深色元素配亮光晕用 `fx.glow(mode='under')`**，本例没有用光晕，改用 `radial_gradient_layer` 做光心。

### 自检（示例末尾 12 条，全是读数）

1. 第 1 帧没有任何元素：和出场后的第 186 帧逐像素一致（最大差 0）。
2. 停留段每个区域（星、HUD 环、字、边栏、纸纤维）在相隔 10 帧的采样帧之间都有变化，并打印相邻 1 帧的差：星 14.7 / 3.6，HUD 4.7 / 3.7，字 1.0 / 0.2，边栏 36.6 / 34.1，纸纤维 0.57 / 0.07（平均绝对差，码值，最小值）。
3. 进出场是曲线：星的旋转在进场 26% 的时间走了 0.84，出场 25% 的时间缩放只走了 0.02（匀速分别是 0.26、0.25）；字的蒙版擦出在 23% 的时间里已出现 77% 的墨。
4. 故障（`scan_jitter` 的 `mix`）只开在 F20–35 和 F140–153，没有一个停留帧；反相闪只在 F140、F141；闪帧里星区亮度跳 22，没有偏暖像素；停留帧没有偏暖像素。

跑法：`python tools/run.py examples/07_compose_element.py`，输出在 `examples/out/07_compose/`（已被 `.gitignore` 忽略）。完整 186 帧约 3 到 5 分钟；设 `COMPOSE_QUICK=1` 只渲自检用到的帧（约 40 秒）。

## 五、常见错

| 错 | 为什么错 | 怎么改 |
|---|---|---|
| **把整套默认皮肤贴上来**：想要晕边，却整套 `trace_sheet`；想要故障，却整套 `photomosh` 不降参 | 带来了你没要的纸、色散色、整屏改动，和主色板打架 | 只取那一个子效果（`fx.ink_bleed`、`fx.scan_jitter`），显式传颜色、`mix`、`intensity` |
| **只造形不加工**：星星画出来直接贴上去 | 矢量边太干净，和有质感的背景分了层 | 至少借一道别的手法的质感（晕墨、故障、光晕），并配进出场 |
| **进出场匀速**：不写 `curve`，或只用 CSS 的 `ease-out` | `core.key` 默认硬切、`anim.key_*` 默认 `linear`；CSS 四种缓动都偏软 | 进场 `ease-out-expo`，停留 `drift`，出场 `ease-in-cubic`，强调 `pop`，见 [curves.md](../motion/curves.md)；`reveal` / `phase` 先过 `curves.remap` |
| **每个元素各用一套色** | 画面像拼贴 | 从背景取主色，推出墨色和近白，所有元素只用这几个；每个函数的 `color=` / `palette=` 都显式传 |
| **深色元素配亮光晕却用 `screen` / `add`** | 光会叠进元素内部，把深色洗灰 | 用 `mode='under'`；`screen` / `add` 留给浅色或暗底上的亮元素 |
| **故障一直开着，或颜色冒出调色板外** | 故障是转折用的，常开就脏；`scan_jitter` 默认红蓝分色 | 只在进场、出场、转场几帧开（`mix` 打关键帧），亮底蓝色元素用 `chromatic=0` |
| **一次堆很多手法** | 色板打架，画面发脏 | 宁缺毋滥：每个元素借一两个零件，精雕比堆满好 |
| **晕墨挂在实心块上** | 读起来只是一圈柔和投影，看不出是纸上的墨 | 挂在描边、文字、细线上，`wicking` 5 以上、`edge_pooling` 0.9，让毛边和洇开露出来；纸下垫点东西（网格），纸才读得出来 |
| **停留段只加几像素漂移** | 看起来是静止的 | 停留里至少三件事在动、节奏不同：扫光、转环、跳字、滚动、洇墨；检查里量相隔 10 帧的采样帧差，不要只看缩略图 |
| **`draw_code_marquee_bars` 画布太矮** | 条高被限制在画布高的 1/4，`bar_h=34` 只剩 12 px | 画布高给 4 倍条高 |

# Blender 2D Kits 技术速查

[Agent 入口](creation-guide.md) · [创作接口与离线包](cli.md)

## 0. 开始之前

- 渲染默认只用 N 卡（3D 光追走 OptiX/CUDA，2D 和合成走显卡）；CPU 渲染代码保留但默认不用，只在没有 N 卡时兜底，未调优。
- 正式渲染前，在设备空闲时从 Kit 目录执行一次 `python tools/farm.py selftest`，后续渲染前读取 `<BLENDER2DKITS_HOME>/benchmarks/RENDER_SELFTEST.md`。详见[渲染自测](reference/rendering/render.md#first-use)。
- 用户和代理出片统一运行 `python tools/farm.py run 场景.py`，由调度器选择单进程或多进程。测试和开发才使用 `tools/run.py`。详见 [Smart rendering](reference/rendering/render.md)。
- 渲染前的钩子：`run_all.py` 每组开跑前会调用环境变量 `BLENDER2DKITS_PRE_RENDER_HOOK` 里的命令：退出码 0 才开渲，非 0 就隔一会儿再问，可以用来等显卡空出来。`--no-hook` 关掉。
- `--factory-startup` 不会读用户的插件目录，所以脚本第一行要把**包含 `blender2dkits/` 的那个文件夹**加进 `sys.path`（例子里都写好了）。
- 贴图文字依赖 Node 的 sharp（找不到时设 `BLENDER2DKITS_SHARP`），字体用机器上装好的（额外目录设 `BLENDER2DKITS_FONT_DIRS`）。工具包不带字体。`text.missing_requirements()` 告诉你缺什么。细节见 `docs/reference/composition/text.md`。
- 渲染出来的是 PNG 序列。要看结果，就打开 PNG；要检查结果，就读像素（见第 3 节）。

## 1. 心智模型：五条规则

1. **坐标就是画面像素。** 原点在左上角，x 向右，y 向下。所有矩形都是 `(x, y, w, h)`。相机锁死，你不用管 Blender 的 3D。
2. **前后靠 `z`。** 数大的在前面，像 AE 的图层栈。`z` 要小于 899。
3. **颜色就是 CSS 颜色。** 写 `"#36c5f0"`，渲出来的 PNG 里就是这个码值，不用管色彩管理。
4. **关键帧默认是硬切。** 想要缓动就明说：`curve="ease-out-expo"`，或者 `(x1, y1, x2, y2)`，和 CSS 的 cubic-bezier 一样。`curve` 管的是从这个关键帧开始的那一段。所有 `key_*` 都是 `key_某物(目标, 值, 帧, curve=None)` 这一个写法。选哪条曲线见第 5 节。
5. **参数是普通数据。** 函数参数都是数字、字符串、元组，单位固定：像素、帧、度，模糊用 σ（像素）。参数记在物体上，改了重跑就行。

## 2. 三个例子，按顺序跑

| 例子 | 学什么 | 跑法 |
|---|---|---|
| [examples/01_minimal.py](../examples/01_minimal.py) | 建场景、纯色层、一个硬切、渲染、读像素自检 | `python tools/run.py examples/01_minimal.py` |
| [examples/02_motion.py](../examples/02_motion.py) | 渐变、绕锚点缩放加缓动、两个蒙版做镂空、打字机文字、分组透明度和模糊、存 .blend | 同上，换文件名 |
| [examples/03_parallax.py](../examples/03_parallax.py) | 虚拟相机：多层视差、平移加推近、和图层自己的动画叠加 | 同上 |
| [examples/04_effects.py](../examples/04_effects.py) | 常用效果：径向渐变背景、CSS 投影、路径描边画出来、色差、胶片颗粒；按公式自检 | 同上 |
| [examples/07_compose_element.py](../examples/07_compose_element.py) | **搭积木**：一个前景元素过造形 → 质感 → 运动三道工序；从硫酸纸手法只借晕墨、从故障手法只借进场撕裂、numpy 画的 HUD 转图层、进场-停留-出场走曲线。做原创画面前必看，讲解在 `docs/reference/composition/compose.md` | 同上 |
| [examples/08_star_2d_to_3d.py](../examples/08_star_2d_to_3d.py) | **2D 和 3D 互转**：同一条轮廓出 2D 白星和 3D 玻璃星，静止姿态下投影逐像素重合；快切白闪变立体、转动打光折射、再连续落回扁平；3D 段要 Cycles，先确认显卡空闲，讲解在 `docs/reference/scene_3d/dim.md` | 同上 |

每个例子最后都会打印 PASS 或 FAIL，失败时退出码不是 0。你自己写场景时也这样做。

## 3. 每次改完都要自检

这个工具包的核心承诺是**结果能自己验证**。不要只渲完就说"做好了"：

- **改之前先读场景**：`readback.describe(sc)` 把现有图层、效果栈、蒙版、关键帧和缓动列成数据，`print(readback.describe_text(sc))` 出一张表。接手别人的场景或人手调过的 .blend 时，先看它再动手。见 `docs/reference/inspection/readback.md`。

- **复刻先看图，再看数**：用 `review` 出关键帧并排图和盲审包，再查 M1–M9 的不通过项。见 [docs/reference/inspection/review.md](reference/inspection/review.md)。

- **用 `check.Report` 记账**：每一项检查打印一行 PASS/FAIL，最后 `r.exit()` 汇总并按结果设退出码，还能写 JSON。
  ```python
  from blender2dkits import check
  r = check.Report('我的镜头', json='out/report.json')
  r.pixel(png, 960, 400, '#36c5f0')                 # 某点的颜色，容差 1 个码值
  r.region(png, (0, 0, 200, 100), '#101418')        # 一块区域的平均色
  r.bbox(png, '#ffffff', want=(860, 300, 1060, 500))  # 某种颜色占的外框，和你算的位置比（边缘容差 0.5 像素）
  r.diff(png, ref_png, max_mae=3)                   # 和参考帧比平均差
  r.exit()
  ```
  还有 `centroid`、`edge`、`track`/`curve_error`（跟踪一个东西逐帧的位置，和缓动公式比）。见 `docs/reference/inspection/check.md`。
- **曲线有没有刹停，读场景查，不要自己造数组**：`core.render` 出片前默认跑 `keyframe_check.pre_render`，读真实 F-Curve，查关键帧之间刹停再加速，只提示不拦（`BLENDER2DKITS_KEYFRAME_CHECK=strict` 才拦，`off` 关掉）。自检脚本里用 `r.audit_scene(sc)`，外部查 `.blend` 用 `keyframe_check.audit_blend(path)`。不要把手写的公式数组喂给 `check.velocity_continuity` 充数。这项检查只在少数几个认可成品上回测过：它只说明有没有刹停，好不好看要人审。
- **读像素**：`core.pixels(png)` 返回 H×W×3 的 0..255 码值，第 0 行是画面顶部（`alpha=True` 带透明通道）。
- **看位置**：动起来的东西，用文档里的公式算它在某一帧应该在哪，再去读那个位置的像素。例子 03 就是这么做的。
- **出对比图给人看**：`check.compare_sheet([(原片帧, 你的帧), ...], 'out/sheet.png')`，左边原片、右边你的结果，每格标出平均差。`check.video(pngs, 'out/review.mp4')` 出一段压到 2 MB 以内的小视频。
- **"像不像"用感知分**：复刻别人的效果时逐像素平均差不是好尺子，用 `r.similarity(参考帧, 你的帧, align=2, min_score=95)`：结构、边缘、颜色三项合成一个百分比，一半看整帧、一半看最差的那一块，所以缺了一个元素分数会掉得很明显。它只是筛子，最后还是要看对比图：分数过了但画面看着不对，就是不对。

## 4. 能力地图：要什么，去哪找

按任务查用下面这张表。想知道每个文件管什么、名字像的几个文件（`anim` / `shared_motion` / `motionfx`，`check` / `keyframe_check` / `review`）怎么分，看 [docs/modules.md](../docs/modules.md)。

| 想做 | 用 | 文档 |
|---|---|---|
| 对照原片逐帧自审复刻效果 | `review.review(ref_dir, proto_dir, frames)` | `docs/reference/inspection/review.md` |
| 图片、纯色、渐变、多边形、圆环、直线、虚线 | `core.image_layer` / `color_layer` / `gradient_layer` / `poly_layer` / `ring_layer` / `line_layer` | `docs/reference/composition/core.md` |
| 图片怎么塞进框：CSS 的 object-fit / object-position | `core.image_layer(name, path, rect, fit="cover", position=(0.5, 0.5))`；也能直接给 numpy 数组 `array=` | `docs/reference/composition/core.md` |
| 颜色写法 | CSS 的写法都认：`"#36c5f0"`、`"#0008"`、`"rebeccapurple"`、`"rgb(54 197 240 / 50%)"`、`"hsl(...)"`；效果栈里的颜色参数也一样 | `docs/reference/composition/core.md` |
| 文字：贴图或原生、沿曲线、按墨迹对齐、按帧换字、打字机 | `text.text_layer(..., body=, reveal=, anchor=)` | `docs/reference/composition/text.md` |
| 效果栈：调色（亮度、对比度、饱和度、色相旋转、灰度、褐色、反相、不透明度）、投影、外发光（可只让亮部发光）、色差、模糊、柔化、像素化，按顺序执行，参数能打关键帧 | `effects=[fx.saturate(1.2), fx.drop_shadow(0, 8, 12, '#0008'), fx.blur(6)]`、`fx.add`、`fx.set`、`fx.of(layer)[0].key(...)`、`fx.catalog()` | `docs/reference/effects_2d/fx.md` |
| 把别的手法里的一个零件拿来加工自己的元素（只要晕墨、只要故障、只要光晕；numpy 画的件转图层再加效果） | 任意效果加到任意图层或分组：`effects=[...]` / `fx.add`；numpy 件 `output='layer'` 或 `analytical_grid.draw_on_transparent` 再 `core.image_layer(name, array=rgba)` | `docs/reference/composition/compose.md`，第 6 节 |
| 调色进阶和 SVG 滤镜：色阶、渐变映射、双色调、阈值、色调分离、暗角、置换（feDisplacementMap）、颜色矩阵（feColorMatrix）、分通道传递（feComponentTransfer） | `fx.levels`、`fx.gradient_map`、`fx.duotone`、`fx.threshold`、`fx.posterize`、`fx.vignette`、`fx.displace`、`fx.color_matrix`、`fx.component_transfer`。注意：这些在 sRGB 码值上算，SVG 默认是 linearRGB | `docs/reference/effects_2d/fx.md` |
| 自己写逐帧滤镜（numpy 处理整帧像素，比如移植 DaVinci 或开源滤镜） | `fx.register(id, 'bake', params, doc)` 加一个 `build(frame_rgba, p, ctx)`，渲染前 `bake.ensure(scene)` 烘好缓存 | `docs/reference/authoring/porting.md` |
| 颗粒（胶片噪点）：SVG feTurbulence，可每 N 帧换种子 | `grain.grain_layer(name, rect, 0.8, monochrome=True, alpha=1, blend='overlay', opacity=0.12, animate=2)` | `docs/reference/effects_2d/grain.md` |
| 径向渐变；SVG 路径的填充、描边、画线动画（修剪路径带首尾绕回的偏移，做加载圈）；读 SVG 文件（线性和径向渐变、`<use>`、`<symbol>`、裁剪路径、组透明度） | `shape.radial_gradient_layer`、`shape.path_layer(name, d, fill=shape.linear(...), stroke=, trim=, clip_path=)`、`shape.key_trim`、`shape.key_trim_offset`、`shape.svg_layer` | `docs/reference/composition/shape.md` |
| 自己写像素公式的图层 | `core.shader_layer(name, rect, build)`，`build(g, px)` 返回颜色和透明度；像素坐标 `core.pixel_xy`；数据表 `core.data_image` | `docs/reference/composition/core.md` |
| 清掉某个关键帧 | `anim.clear_keys(layer, "Opacity")`，路径名照抄 `readback.describe` 的 `keys[*].path` | `docs/reference/motion/anim.md` |
| 混合模式：CSS 的 16 种 | `blend="multiply"`、`"overlay"`、`"color-dodge"`、`"luminosity"`……名字照抄 CSS | `docs/reference/composition/core.md` |
| 像素化（马赛克） | `pixelate=格子像素` 或 `(cx, cy)`，也可 `core.set_pixelate` | `docs/reference/composition/core.md` |
| 模糊 | `blur=σ`、`soft=(σ, mix)`、`core.key_blur` | `docs/reference/effects_2d/blur.md` |
| 蒙版：矩形、椭圆、渐变、多边形、图片、点阵、刻度；加减交差；扩展（`expansion`，可打关键帧） | `mask.add_mask(layer, kind, mode=...)` | `docs/reference/composition/mask.md` |
| 轨道蒙版 | `core.matte(target, source, mode="alpha"/"luma"...)` | `docs/reference/composition/core.md` |
| 分组（预合成）：整组透明度、混合、模糊、移动 | `core.group(name, layers, ...)` | `docs/reference/composition/core.md` |
| 缓动、绕锚点缩放旋转位移 | `anim.ease`、`anim.key_scale/key_rotation/key_position`；所有关键帧函数一览在 `docs/reference/motion/anim.md` 的表里 | `docs/reference/motion/anim.md` |
| Remotion 的 `interpolate`、`spring`、`Easing`、`interpolateColors`（逐位一致的移植） | `easing.interpolate`、`easing.spring`、`easing.Easing.bezier(...)`；写成关键帧：`easing.key_spring(layer, prop, ...)`、`easing.key_interpolate(...)` | `docs/reference/motion/easing.md` |
| 视频片段：起点、偏移、停住、变速、按时间或按帧对齐 | `video.video_layer(name, path, rect, start=, offset=, speed=, fps_mode="time")`；存档用 `video.save` | `docs/reference/media/video.md` |
| 音频：踩点、按节拍打关键帧、振幅逐帧打关键帧（AE 将音频转换为关键帧）、频谱柱状条、混音、合成带声音的 mp4 | `audio.onsets`、`audio.key_on_beats`、`audio.key_amplitude`、`audio.spectrum_layer`、`audio.attach`、`audio.mux` | `docs/reference/media/audio.md` |
| three.js 的 ShaderMaterial、Shadertoy 着色器 | `glsl.glsl_layer(name, source, rect, uniforms=)`；只转换代码看结果：`glsl.convert` | `docs/reference/procedural/glsl.md` |
| 3D 模型（glTF / glb）放进 2D 画面 | `gltf.gltf_layer(name, path, rect)`，先 `gltf.inspect(path)` 看里面有什么 | `docs/reference/scene_3d/gltf.md` |
| 水面、玻璃、体积云、图片受光或透视推拉变焦 | `layer3d.scene_layer(name, rect, build, frames=...)`；`layer3d.camera_dolly_zoom` 生成相机关键帧 | `docs/reference/scene_3d/layer3d.md` |
| 虚拟相机视差 | `anim.parallax(layers, camera_keys)` | `docs/reference/motion/anim.md` |
| 一股动势带多层（各层系数可为负）、跨切点接着走、3D 镜头跟同一条运动 | `shared_motion.track` / `shared_motion.by_speed`，`shared_motion.drive`、`shared_motion.key` | `docs/reference/motion/shared_motion.md` |
| 多关键帧轨迹速度连续 | 所有 `curve=` 都认 `'smooth'` | `docs/reference/motion/anim.md` |
| 读真实 F-Curve 查刹停再加速 | `keyframe_check.audit_scene` / `audit_blend`；`core.render` 前默认跑 `pre_render` | `docs/reference/inspection/check.md` |
| 在两个构图之间移焦并留出阅读停顿 | `framing.focus_keys(canvas, cues)` 生成可交给 `anim.parallax` 的相机关键帧 | `docs/reference/motion/framing.md` |
| 将镜头拆为可复用手法、角色和逐帧子操作 | `techniques.plan(library, study, frame=...)`，外部手法包由 `plugins.discover()` 发现 | `docs/reference/authoring/techniques.md`、`docs/studies/all-these-nights.md` |
| 图片序列：偏移、停住、循环、来回播、当蒙版 | `sequence.sequence_layer(..., hold="last"/"loop"/"hide"/"pingpong")`；逐帧生成的序列用编号写法 `(文件夹, 'hud_%03d.png')` 加 `numbers=`（自由命名的文件列表最多 12 张） | `docs/reference/media/sequence.md` |
| 网点、像素拉伸 | `halftone`、`stretch` | `docs/reference/effects_2d/halftone.md`、`docs/reference/effects_2d/stretch.md` |
| 相加混合（AE 的 Add / Linear Dodge、CSS plus-lighter） | `blend="add"`（别名 `"linear-dodge"`、`"plus-lighter"`） | `docs/reference/composition/core.md` |
| 逐字、逐词、逐行动画；文字描边 | `g = text.glyph_layers(name, text, ..., split="char")` 加 `text.key_glyphs(g, fn, start, every=2, order="center")`；`text_layer(..., stroke=(4, "#f00"), paint_order="stroke")` | `docs/reference/composition/text.md` |
| 程序化动画：错开、抖动（AE wiggle）、循环（loopOut）、沿路径走、错切 | `anim.stagger`、`anim.wiggle`（F 曲线噪波修改器）、`anim.loop`（Cycles 修改器）、`anim.follow_path`（跟随路径约束）、`anim.key_skew` | `docs/reference/motion/anim.md` |
| 调整图层、剪贴蒙版、带自己时间轴的预合成、首尾相接 | `comp.adjustment_layer`、`comp.clip_to_below`、`comp.precomp(..., start=, offset=, speed=, loop=)`（原生组加 NLA 条带）、`comp.series` | `docs/reference/composition/comp.md` |
| 粒子：火花、灰尘、碎片、彩纸 | `particles.emitter_layer(name, rect, frames, rate=, emitter=, speed=, gravity=, shape=...)`（几何节点模拟区，参数全是修改器输入） | `docs/reference/effects_2d/particles.md` |
| SVG 虚线、跑马灯、画线动画；形态学（腐蚀、膨胀） | `shape.path_layer(..., dasharray=, dashoffset=, path_length=)`、`shape.key_dash_offset`；`fx.morphology(r, "erode"/"dilate")` | `docs/reference/composition/shape.md`、`docs/reference/effects_2d/fx.md` |
| 方向模糊、径向（旋转、缩放）模糊、图层运动模糊、抽帧（Posterize Time） | `fx.directional_blur`、`fx.radial_blur`、`motionfx.motion_blur(layer)`、`motionfx.posterize_time(layer, 12)` | `docs/reference/effects_2d/motionfx.md` |
| 扭曲：湍流置换、四角定位、光学补偿、镜头畸变、波形、凸出、极坐标、镜像、波纹、球面化、放大镜 | `fx.turbulent_displace`、`fx.corner_pin`、`fx.optics_compensation`、`fx.lens_distortion`、`fx.wave_warp`、`fx.bulge`、`fx.polar_coordinates`、`fx.mirror`、`fx.ripple`、`fx.spherize`、`fx.magnify` | `docs/reference/effects_2d/distortfx.md` |
| AE 式发光（按亮度阈值）、色相/饱和度、曲线、分形噪波、胶片颗粒 | `fx.ae_glow`、`fx.hue_saturation`、`fx.curves`、`lookfx.fractal_noise_layer`、`fx.film_grain` | `docs/reference/effects_2d/lookfx.md` |
| 调色：色彩平衡、Lumetri 基础调色、Fusion 调色器、色相曲线、USM 锐化、Halation、曝光度、保留颜色、更改为颜色、自然饱和度 | `fx.color_balance`、`fx.lumetri`、`fx.color_corrector`、`fx.hue_curves`、`fx.unsharp_mask`、`fx.halation`、`fx.exposure`、`fx.leave_color`、`fx.change_to_color`、`fx.vibrance` | `docs/reference/effects_2d/gradefx.md` |
| 生成和光效：四色渐变、细胞图案（图层）；杂色、光线、镜头光晕（效果） | `genfx.four_color_gradient_layer`、`genfx.cell_pattern_layer`、`fx.noise`、`fx.light_rays`、`fx.lens_flare` | `docs/reference/effects_2d/genfx.md` |
| 风格化和遮罩：查找边缘、毛边、收缩扩展、Alpha 斜面、内阴影、旋转扭曲、偏移、镜头模糊、移轴、动态拼贴、万花筒（CC Kaleida）、浮雕 | `fx.find_edges`、`fx.roughen_edges`、`fx.simple_choker`、`fx.bevel_alpha`、`fx.inner_shadow`、`fx.twirl`、`fx.offset`、`fx.lens_blur`、`fx.tilt_shift`、`fx.motion_tile`、`fx.kaleida`、`fx.emboss` | `docs/reference/effects_2d/stylefx.md` |
| AE 形状层路径操作：偏移路径、圆角、锯齿、摆动路径、收缩和膨胀、扭转；路径关键帧（两个形状之间变形）（结果喂给 `shape.path_layer`） | `pathops.offset_path`、`pathops.round_corners`、`pathops.zig_zag`、`pathops.wiggle_path`、`pathops.wiggle_path_frames`、`pathops.pucker_bloat`、`pathops.twist_path`、`pathops.morph_path`、`pathops.morph_path_frames` | `docs/reference/composition/pathops.md` |
| 曲线预设库：`curve=` 收 `pop`、`settle`、`snappy` 等动效预设、Penner 全套、AE Easy Ease、Blender 原生回弹/弹跳/弹性；看曲线、换算 AE 速度和影响度 | `curve='pop'`、`curve='bounce-out'`、`curves.preview_png`、`curves.describe`、`curves.ae_ease` | `docs/reference/motion/curves.md` |
| `loopIn`、抖动镜头（Fusion Shake）、父子绑定（AE 拾取父级） | `anim.loop(..., before=)`、`anim.shake`、`anim.parent` | `docs/reference/motion/anim.md` |
| 转场划像：线性、径向（时钟）、百叶窗、光圈、块溶解、渐变擦除 | `fx.linear_wipe(completion, angle, feather)` 等，`completion` 0..100 打关键帧，组和调整图层上也能用 | `docs/reference/transitions/wipes.md` |
| 纹理溶解、烧纸、水墨消散 | `dissolvefx.dissolve_layer(layer, dissolve_tex=tex)`，给返回的 handle 打 threshold 关键帧 | [docs/reference/transitions/dissolvefx.md](reference/transitions/dissolvefx.md) |
| 光学硫酸纸、毛细渗墨、无白边提墨、双面背印与全息 HUD | `tracefx`：`fx.trace_paper`、`fx.ink_bleed`、`fx.ink_extract`、`tracefx.trace_sheet`、`tracefx.holographic_hud` | `docs/reference/compatibility/tracefx.md` |
| 局部多通道窥视窗（X 光、热成像、线框、45° 网点、点阵、ASCII、故障切片） | `kits.inspection_boxes`：`compose_inspection_boxes` 及 13 种独立 `look_*` / `compute_tri_edge` 算子 | `docs/packs/hud-scan-windows.md` |
| 测绘与分析工业 FUI 构成（呼吸网格、等高线、轨道环、压阵黑圆、3D 线框、波形节点） | `kits.analytical_grid`：`render_ortho_local_grid`、`build_topo_contour_field`、`draw_fui_node_callouts` 等 | `docs/packs/hud-grid.md` |
| 工业单色电光数据切片、反向代码跑马灯边栏、冷金属灯带反射棚与倒角 | `kits.industrial_slice`：`apply_cobalt_data_slice`、`compose_data_slices`、`draw_code_marquee_bars`、`setup_cam_ray_metal_world` | `docs/packs/hud-data-slices.md` |
| 高明度浅灰棚、单轴光谱色散带、45° 菱形摩尔纹、地面焦散与 1px 建筑准星 | `kits.chromatic_studio`：`setup_highkey_caustic_studio`、`create_single_axis_spectrum`、`apply_floor_caustic_wash`、`draw_precision_1px_punct` | `docs/packs/scene-lighting.md` |
| 国际主义模块化网格与酸性编辑排版（双语反相章卡、点阵星云、棱镜折射过场） | `kits.reion`：`editorial_chapter_card`、`reion_motion_sequence`、`fx.photomosh`、`fx.ionization`、`fx.scanlines` | `docs/packs/style-acid-editorial.md` |
| 同一个形状要有 2D 和 3D 两种形态（2D 星快切白闪变成 3D 玻璃星、转、打光、折射，再落回扁平） | `dim.star` / `polygon` / `from_path` / `from_text` 出轮廓；`dim.layer2d`、`dim.solid_layer` 出两个形态；`dim.cut`、`dim.flash` 交接 | `docs/reference/scene_3d/dim.md` |
| 3D 玻璃要折射、色散、软箱高光 | `dim.solid_layer(..., material=dict(ior=, dispersion=), palette=, lights=, rotation=dict(y=[...]), rotation_curve=dict(y='cinema'))`，Cycles 渲染 | `docs/reference/scene_3d/dim.md` |
| 主包没有、但能用现有效果拼出来的效果（只在本项目用） | `forge.use(项目文件夹)`；`fx.derive` 改默认值，`fx.chain` 把几个效果合成一个，`fx.part` 借某个效果里的一步；效果写在 `<项目>/k2d_local/`，id 是 `local.<名字>`；骨架 `python -m blender2dkits.forge new <名字> --from <效果id>` | `docs/reference/extensions/forge.md` |
| 把自创效果交给另一位创作者 | `plugin.json` 描述能力，`pack-files.txt` 列出共享文件，`b2d pack` 导出 ZIP | [离线分享](packages.md) |
| 重开使用插件的工程 | 受管包检查来源、摘要和依赖。旧式 `PLUGIN` 包自动重开前需另行核对并授权 | [执行与重开](reference/extensions/plugins.md) |
| AE / 达芬奇 / Fusion 的某个效果该怎么做 | `translate.explain("Turbulent Displace")`；命令行 `python -m blender2dkits.translate 名字` | `docs/translate.md`，见第 7 节 |

**完整函数清单**在 `docs/API.md`（由 `catalog.write_api_md` 生成）；在 Blender 里可以 `print(catalog.catalog_text())` 现查。

**没有的东西**（SVG 里的文字、图案、蒙版、滤镜、CSS 类……读到时会警告；`translate.entries(route="custom")` 列出还要自己写的效果）看 `ARCHITECTURE.md` 的路线和 `docs/notes/`。那里记着 Blender 里实测过的做法和坑。

## 5. 曲线：动效的进场和出场都靠它

- **不写 curve 就不缓动**：`core.key` 默认硬切，`anim.key_scale/key_rotation/key_position` 默认 `linear`。
- **CSS 的 `ease` / `ease-out` / `ease-in` / `ease-in-out` 都偏软**（`ease-out` 起步只有平均速度的 1.7 倍），PV 进场别只用这四种。先选用途再选曲线（60 fps 帧数，30 fps 减半）：

| 用途 | 曲线 | 帧数 |
|---|---|---|
| 进场 | `ease-out-expo`；稳一点 `ease-out-quint` / `ease-out-quart`；大面积重物 `ease-out-cubic` / `glide` | 14–30 |
| 出场 | `ease-in-cubic`；更急 `ease-in-quint` / `ease-in-expo` / `whip` | 8–16 |
| 停留慢漂 | `drift`（不要用 ease-in-out 做漂移） | 60–240 |
| 强调弹出 | `pop`（冲过约 7%）、小回弹 `settle`、掉落 `bounce-out` | 14–30 |
| 3D 运镜（推拉、换视角） | `cinema`（速度峰 t=0.375）、`cinema-push`、`cinema-long` | 40–120 |

- **一条轨迹过好几个关键帧，用 `curve='smooth'`**：CSS 缓动每段各算各的，`ease-out` 一族每段结尾速度为 0，连着摆就是一段段刹停再起步。`'smooth'` 让关键帧两侧速度相同，段内不掉速。
- **多层一起漂、转场带着速度切进来，用一股动势**：`m = shared_motion.by_speed([(1, (-30, 20)), (4, (-2, 1.3)), (120, (-2, 1.3))])`（冲击后收成匀速漂移，px/帧），`shared_motion.drive([(远层, .3), (碎片, 1), (反向层, -.6)], m)`。下一镜的层挂同一条 `m`，方向不变，换系数就换速度。分开渲染的 3D 镜头用 `shared_motion.key(cam, 'location', m, axes=...)` 跟同一条运动。`m.describe()` 列出每段速度，不渲染就能看出有没有掉速。见 `docs/reference/motion/shared_motion.md`。
- **进场-停留-出场一次写完**：`anim.in_hold_out(obj, 'location', frames=(1, 20, 150, 166), values=(起, 到位, 离开, 终), curves=('ease-out-expo', 'drift', 'ease-in-cubic'))`。
- **变速（快进-慢展-快出）**：`r = curves.ramp([(1, 6, 'ease-out-expo'), (3, 1, 'linear'), (1, 3, 'ease-in-cubic')])`，`keys, per = r.keys(f0, f1, v0, v1)`，再 `anim.ease(obj, prop, keys, per)`。
- **numpy 手法**（`reveal` / `phase` / `scroll_px` / `progress` 只收数值）先过曲线再传，不要传匀速的 `f/N`：`reveal = curves.remap(f, 10, 28, 'ease-out-expo')`。`curves.value(name, t)` 是纯 Python，不依赖 bpy。
- **3D 镜头**：`layer3d.camera_dolly_zoom(..., curve='cinema')`、`layer3d.camera_zoom(...)`、`anim.ease_lens(cam, [(1, 24), (73, 50)], 'cinema')`（让 1/焦距走曲线），不要手写 smoothstep 逐帧打关键帧。
- 看曲线：`curves.preview_png([...], 'x.png')`；核对实际运动：`check.curve(...)` 认所有预设名。完整说明：`docs/reference/motion/curves.md`。

## 6. 手法是零件，不是皮肤（原创/平面设计必读）

1. **默认值多半是某部参考片的皮肤，不是你的。** 例如：`layout.*` 的线框、引线、条码缺省是 REION 的深墨 `#1F242F`；`fx.glow()` 默认是黑色光晕、垫在图层下面；`fx.pixel_stretch()` / `fx.pixel_sort()` 不传参就大面积改画面；`stylefx.photomosh` / `ionization` 的色散是左橙右青；`halftone` 默认整幅不透明纸加紫墨；`tracefx` 的纸默认偏厚的暖灰白；reion 整段序列默认整屏纸底、暗场整帧反色；`inspection_boxes` 的 Look 和 `industrial_slice` 的边栏各有固定色板。**动手前先从画面主色取色，显式传 `color=` / `palette=` / `paper_color=` / `warm_color=` / `blend=` / `opacity=` 这类参数。**各模块文档开头都写了「会改什么、按主色怎么配」。
2. **会改色或遮挡主体的手法必做二次调参**：按当前色板重配颜色、透明度、混合方式、羽化和面积。亮底用 `multiply` / `soft_light` 加低不透明度；暗底用 `screen` / `add`。例：亮底晴空上的硫酸纸用 `airy_veil` / `tinted_glass_veil` 预设，或把 `paper_opacity` 降到 0.15–0.32 并染衍生色，不要贴 0.58 的死白大卡。
3. **一个元素要过三道工序，每道都能从别的手法里借零件**：
   - **造形**：`shape.*`、`text.text_layer`，或者 kits 画出来的东西。kits 里直接写画布的函数带 `output='layer'|'mask'`（或用 `analytical_grid.draw_on_transparent`），先画到透明 RGBA 层，再 `core.image_layer(name, array=rgba, ...)` 变成独立图层。
   - **质感**：任何效果都能加在任意图层或分组上，不必连着它原来那一套。例：只要硫酸纸的晕边、不要纸，就给星形单挂 `fx.ink_bleed(...)`；给 HUD 小件挂 `fx.scan_jitter(...)`（亮底上传 `chromatic=0`，否则冒紫边黄绿边）或 `reion.ionization_flash` 做进场故障（装了 PV 手法库 `pv_techniques` 的话还有 `slice_glitch.apply(layer, ...)`）；发光用 `fx.glow`：深色元素配亮光晕用 `mode='under'`，`screen` / `add` 会把深色洗灰，只给浅色元素或暗底用。每套手法文档都列了「可拆子效果」，完整零件表和走一遍的例子在 `docs/reference/composition/compose.md` 和 `examples/07_compose_element.py`。
   - **运动**：进场、停留、出场都用第 5 节的曲线；路径用 `anim.follow_path`，错开用 `anim.stagger`，故障只放在进场和转场那几帧。
   新加的每个元素，至少借一道别的手法的质感、配一段带曲线的进出场，颜色从同一套色板里取。
4. **可拆子算子与自定义像素公式**：预设仍违和时，只取有用的子算子（如 `compute_tri_edge`、`look_xray_fresnel(..., palette=...)`），或配合 `core.shader_layer` / 蒙版 / 混合模式做变体，不要硬塞冲突画面。
5. **宁缺毋滥，服从整体美感**：删掉会让画面变脏、色板打架的元素；精雕少数高度融合的手法，远胜于把十几种互不兼容的默认预设堆成大杂烩。
6. **分辨率**：`stylefx` 的像素类效果传 `scale='auto'`（基准 1920）；`tracefx` 的 `scale='auto'` 基准是 3000。两边默认值各自配套，不要互抄数值。
7. **一个元素有 2D 和 3D 两种形态时**，用 `dim` 从同一条轮廓生成两个形态，不要手搓两份：手搓的轮廓对不齐，交接会跳。3D 态的颜色从画面色板取，两个形态挂同一份效果栈，交接那一帧让 2D 层处在静止姿态。
8. **想要的组合主包里没有**：不改主包，用 `forge` 在项目里做临时效果（见第 4 节最后一行和 `docs/reference/extensions/forge.md`），写完跑 `forge.smoke("local.<名字>")`。

## 7. 转写 AE、达芬奇、Fusion 的效果

用户说"做一个 AE 的湍流置换""达芬奇那种发光"时，不要凭印象搭节点，按这个顺序来：

1. **先量参考**：有参考画面就先量（颜色、尺寸、时间、边缘的模糊轮廓），不要从一个词开始做。
2. **查表**：`print(translate.explain("名字"))`（中文名、别名、拼错都能查到）。它给出路线和参数换算：
   - `kit`：工具包已经有一行的调用，照参数公式填；
   - `native`：用它点名的 Blender 原生节点、F 曲线修改器、约束自己接（合成器的活包在 `fx.register(id, 'comp', ...)` 里），这样人还能在 Blender 里调；
   - `custom`：原生和工具包都差得远，才自己写：`fx.register(id, 'bake', ...)`、`glsl.glsl_layer`、几何节点，或者做成插件（`docs/reference/extensions/plugins.md`）留着复用。
3. **写着 "k is NOT known" 的系数**，用参考量一次（比如对边缘轮廓用 `blur.step_sigma`），不要猜。
4. **自检**：关键帧上 `check.similarity(参考, 渲染, align=2, min_score=95)`，再出 `check.compare_sheet` 看一眼（左原片、右结果）。分数是筛子，看图才是结论。
5. 表里的 fidelity 除非写着 `measured`，都是估计；你自己量出来的结果才算数。效果差不多就行（95–99%），只有公开规范的地方才要求逐位一致。

## 8. 常见的坑

- **原生文字有锯齿。** 渲染设置是 1 次采样、过滤 0。成品文字用贴图引擎（默认的 `engine="raster"`）。
- **键位置要用 `anim.key_position`。** 图层一旦缩放或旋转过，`core.key_position` 的偏移就在旋转后的坐标系里算了（这种情况它会警告一次）。只想在原位上平移几个像素，用 `core.key_offset(layer, dx, dy, frame)`。
- **组的缩放要等比。** 组里有旋转过的图层时，不等比缩放会把它们拉斜。
- **特殊混合模式只和组内内容混合。** 组里用了 multiply 等模式的层，看不到组下面的画面。
- **每个非正常混合、带模糊或用了轨道蒙版的图层，都会单独占一个渲染层。** 这类图层多了，渲染会变慢。
- **改了 Blender 版本**，先重跑 `tests/blur`，模糊系数是在 5.3.0 上标定的。
- **自定义滤镜要先注册再渲染。** 工具包自带模块（comp、wipes、motionfx、distortfx、lookfx、gradefx、genfx、stylefx）的效果和插件里的效果，重开 .blend 后 `core.render` 会自己加载。只有在插件之外用 `fx.register` 注册的效果，重新打开渲染前要先 import 注册它的模块；要复用就做成插件（`docs/reference/extensions/plugins.md`）。
- **粒子层改了参数要重新烘焙。** `core.render` / `core.save` 会自己烘过期的粒子层；在 Blender 界面里改，要先删烘焙、拖时间线看，再烘一次。
- **清关键帧用 `anim.clear_keys`**，不要自己删 fcurve：它会把值停在你要的那一帧（`hold="last"`）。
- **Blender 5.x 改了很多接口**（合成器、动作、几何节点修改器、序列编辑器）。自己写 bpy 代码之前，先读 `docs/notes/blender53_api.md`。

## 9. 工具包做不到的时候

1. 先查 `translate.explain(...)`、`docs/notes/` 和 `ARCHITECTURE.md`，看这件事有没有实测过的做法。
2. 能用现有积木拼出来的，先拼：分组加蒙版加缓动能组合出很多效果。效果层面的拼装用 `forge`（`fx.chain` / `fx.derive` / `fx.part`），放在项目的 `k2d_local/` 里，不动主包。
3. 真的需要新功能时，按 `ARCHITECTURE.md` 第 6 节的五条来加：一个函数、一个节点组、参数记在物体上、一个像素测试、一段文档。不要在场景脚本里塞一次性的 bpy 黑魔法：下一个人看不懂，也测不了。
4. 做不到，或者没把握，就直接告诉用户差在哪里，不要用"差不多"的效果糊过去。

## 10. 和人协作

- 人可能会在 Blender 里打开你存的 `.blend` 手调参数。参数都记在物体的 `k2d_*` 自定义属性和节点组的输入上，读回来再写进脚本，下次重跑才不会把人调过的值覆盖掉。
- 找出人改了什么：改之前存一份 `before = readback.describe(sc)`，人调完再读一份，`print(readback.diff_text(before, readback.describe(sc)))` 列出每处变化。`readback.to_script(sc)` 把当前场景写回成一段能重跑的脚本。
- 给人看结果时，说清楚：渲了哪几帧、自检过了哪几项、哪些没验证。

## Recreate a reference shot

Follow the [recreation workflow](../docs/recreation-workflow.md) in order.

1. Before building, run `review.breakdown` on the requested reference range. Inspect every mandatory frame and tile at 1:1, then record the items actually viewed with `review.mark_viewed`. Require `python tools/review.py breakdown PACKET --check` to pass.
2. Measure the layers and map the techniques with `translate.explain`. Run `review.asset_check` on every generated or matted asset before compositing it.
3. Before delivery, run `review.review` on every requested frame at native resolution with segmented plates, all measures, `stride=1` and `downscale=1`. Pass the reference breakdown directory and both frame rates. Pass your own agent ID as main_agent. Inspect every gate-chosen frame in checklist.json and answer V1–V8 and the per-side subject quiz from the images. For pointed subjects, inspect the tip count, angular spacing and left/right silhouette symmetry independently. Attribute each shape observation to its pair, panel and subject. Spawn a fresh subagent with only the blind packet images in blind/pairs and the questions from blind/PROMPT.md. Never write the blind field yourself. Follow the two-pass visual analysis workflow below. Rerun the gate with the reviewer’s verified pass-2 record. Keep the same attempt ledger across revisions. Only the user may authorize a reset through the reset-attempts CLI with --user-approved and a reason. Preserve the ledger and its pair binding.
4. Never deliver on non-PASS. On ESCALATE, send the escalation packet (ESCALATION.md and its images) to the user and stop. Never reduce resolution or frame range to make it pass. Cite the PASS certificate (PASS.json and its summary SHA-256) in the delivery note with the measured width and height, frame range and count, gate result and accepted waivers (or none).


### Visual analysis workflow

1. For pass 1, spawn a fresh subagent with the images in `blind/pairs/` and the prompt only. Have them return an annotated `blind/pass1/REPORT.md` and `elements.json` in that folder.
2. As the main agent, run the measurement challenge by rerunning review. Compare pass 1 against each pair’s `subjects.json`. Send the list of contradictory claims, the native image pair and the `subjects` tool back to the **same subagent**.
3. In pass 2 the reviewer runs `python -m blender2dkits.review subjects A.png B.png --out DIR`, inspects the masks and numbered overlay, and derives every geometric claim from a named mask. They return `blind/pass2/elements.json` and the challenge-bound checklist record with their ID and verbatim report. Never write the blind field yourself. See [the schemas and workflow](reference/inspection/review.md#visual-analysis-workflow).
4. On a reference frame (F0042), pass 1 called the reference star “asymmetric.” Its measured eight tips have regular 45° spacing (SD 3.4°) and a left/right mirror IoU of 0.678. The vertical pair is longer. In the prototype, anchor the shell to the white core and inspect both outlined layers: eight outer tips and eight inner tips rotated 18–23°, sixteen in total. Check tip spacing, tip lengths and silhouette symmetry separately.

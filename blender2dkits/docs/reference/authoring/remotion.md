# Remotion 到 blender2dkits 对照表

这张表回答一个问题：Remotion 合成里写的每一个 CSS、SVG、Remotion 写法，在 blender2dkits 里是哪一句；没有的，就写"要加"。

数据来源：一个私有 Remotion 项目的 6 个合成和它们共用的图元（演示和实验用的目录不算）。"用了多少次"是对这些文件的粗略 grep，数的是字面出现次数，不是效果个数，只能用来排优先级。没出现的写 0。

整理日期 2026-12-02，2026-12-03 补了缓动、视频、声音、颜色写法和一批滤镜。"已有"只指文档和代码里真有的。没单独测过的组合用法写"部分"。

## 先对齐五件事

**坐标。** 两边都是像素，原点在左上角，x 向右，y 向下。Remotion 里写的 `left, top, width, height` 直接就是 `rect=(x, y, w, h)`。原项目几乎全是 `position: absolute`（141 处），所以几乎不用换算。flex、grid、`calc()`、百分比这类布局，由调用方在 Python 里先算成像素。

**颜色。** 两边都是 CSS sRGB 码值，渲出来的 PNG 里就是这个值。CSS 颜色字符串可以照抄（2026-12-03 起）：
- `core` 的颜色（`core.rgba`）和 `fx` 的颜色参数认全部 CSS 写法：`#rgb`、`#rgba`、`#rrggbb`、`#rrggbbaa`、`rgb()`、`rgba()`（逗号或空格写法，数字或百分比）、`hsl()`、`hsla()`、`transparent`、148 个颜色名，另有 `'color(xyz-d65 x y z)'`。`rgba(54,52,57,.52)` 直接写这个字符串。测试在 `tests/core_helpers`。
- 写成元组时，**四个数都是 0 到 1 的小数**，不是 0 到 255：`(54/255, 52/255, 57/255, 0.52)`。
- 文字层的 `color` 也认上面全部写法，另外还认 0..255 整数元组。文字颜色最后存成 8 位的 `#rrggbbaa`，所以小数会四舍五入到 8 位。
- `easing.interpolate_colors` 另有自己的解析（照抄 Remotion，还认 `oklch()`、`lab()`、`hwb()` 等），只用来算插值。

**时间。** Remotion 的帧号就是我们的帧号，`fps` 也一样（`core.new_scene(..., fps=30)`）。想让两边帧号完全一致，场景从 0 开始：`new_scene(name, 0, durationInFrames - 1)`。`interpolate(frame / fps, ...)` 这类按秒写的，换成帧再抄。

**默认缓动不一样。** 这是最容易错的地方。
- 我们的关键帧默认是**硬切**（`core.key`、`key_opacity`、`key_position`、`key_offset`、`key_blur`、`mask` 的 `key_*` 都是 CONSTANT）。
- Remotion 的 `interpolate` 默认是**线性**。所以要显式写：用 `anim.ease(...)`、`anim.key_*`（它们默认 `'linear'`）；或者给 `core.key_*`、`mask` 的 `key_*` 传 `curve='linear'`（旧写法 `interpolation='LINEAR'` 也行）。
- 带 `easing: Easing.bezier(a, b, c, d)` 的，写 `curve=(a, b, c, d)`，每个 `core.key_*`、`mask` 的 `key_*`、`anim.key_*` 都收（2026-12-03 起，对照表在 `docs/reference/motion/anim.md`）。曲线属于**从这个关键帧出发的那一段**，不是到达这一帧的那一段。
- 不是三次贝塞尔的缓动（`Easing.in(Easing.quad)`、`spring` 等）用 `easing` 模块，它是 remotion 4.0.547 源码的逐行移植，逐帧烘成关键帧，见第 1 节。
- Remotion 的 `extrapolateLeft/Right` 默认是 `"extend"`（线延长），我们超出首尾关键帧是**保持**，等于 `"clamp"`。原项目几乎都写了 clamp，所以直接对得上。真要 extend，多键一个更远的帧。

**万能退路。** Remotion 里任何写成"帧的函数"的东西（`Math.sin`、`spring`、`Easing.in(Easing.quad)`、`Math.floor(frame / 3)`），都可以在 Python 里逐帧算好，再用 `core.key_table(target, prop, {frame: value}, interpolation='CONSTANT')` 一次写进去。逐帧一个值，用 CONSTANT 就对。下面表里写"逐帧表"的就是这个办法。`easing.key(target, prop, frames, fn, origin=0)` 是它的现成写法：对每个整数帧写 `fn(frame - origin)` 的 CONSTANT 关键帧；`spring`、`Easing.*`、`interpolate`、`interpolateColors` 已经包好（`easing.key_spring`、`key_interpolate`、`key_color`）。

状态四种：**已有**（直接能用）、**部分**（能用但有限制或要手工拼）、**要加**（没有；备注里写了现在能怎么绕）、**不打算做**（超出 2D 子集，或 Python 里就能做）。

---

## 1. 时间和动画

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `interpolate(frame, [a, b], [v0, v1], {extrapolateLeft/Right: "clamp"})` | `anim.ease(target, prop, [(a, v0), (b, v1)], 'linear')` | 已有 | 值可以是数或元组（`location`、`scale` 这类数组属性）。超出首尾保持，等于 clamp。位置、缩放、旋转用 `anim.key_*`，不透明度用 `anim.ease(layer.opacity_socket, 'default_value', ...)`；文字层没有 `opacity_socket`，用 `core.key_opacity(obj, v, frame, curve='linear')` | 30 |
| `interpolate` 的全部选项（`extend`、`identity`、`wrap`、`posterize`、`output: "perceptual-scale"`），以及只在 Python 里要这个数 | `easing.interpolate(frame, input_range, output_range, easing=None, extrapolate_left='extend', extrapolate_right='extend', posterize=None, output='linear')`；烘成关键帧用 `easing.key_interpolate(target, prop, frame_range, input_range, output_range, ...)` | 已有 | 逐行移植 remotion 4.0.547，568 种组合 × 69 帧最大差 4.3e-14（`tests/easing`）。**注意默认外推和 Remotion 一样是 `'extend'`**，原代码写了 clamp 就照写。`frame_range` 以外 Blender 保持首末值，所以 extend 只在 `frame_range` 里起作用 | 含在上一行 |
| `interpolate` 多段 `[0, 10, 20]` | `anim.ease(..., keys, [curve1, curve2])` | 已有 | `curve` 传列表，一段一个。段数 = 关键帧数 - 1 | 含在上一行 |
| `interpolate` 的 `easing: Easing.bezier(x1, y1, x2, y2)` | `curve=(x1, y1, x2, y2)` 或 `'cubic-bezier(x1,y1,x2,y2)'` | 已有 | x 必须在 0..1，y 可以冲出去（回弹）。映射是精确的，不烘焙，测得误差不超过 0.007% | 0 |
| `Easing.linear` | `'linear'` | 已有 | | 0 |
| `Easing.ease` | `curve='ease-in'` 或 `curve=(.42, 0, 1, 1)` | 已有 | 注意名字同、曲线不同：我们的 `'ease'` 是 CSS 的 (.25,.1,.25,1)；Remotion 的 `Easing.ease` 是 `Easing.bezier(0.42, 0, 1, 1)`（已对过 remotion 包源码 `easing.js`，2026-12-02），等于 CSS 的 `ease-in` | 0 |
| CSS `ease-in`、`ease-out`、`ease-in-out`、`step-end` | `'ease-in'`、`'ease-out'`、`'ease-in-out'`、`'step'` | 已有 | `'step'` 是 step-end：这一段保持起点值 | 0 |
| `Easing.in/out/inOut(Easing.quad / cubic / sin / exp / circle / poly(n))` | `easing.key_interpolate(..., easing=E.Easing.out(E.Easing.cubic))`（`from blender2dkits import easing as E`） | 已有 | `in` 是 Python 关键字，写 `E.Easing.in_(...)`，另两个是 `out`、`in_out`。这些不是三次贝塞尔，不能换成 `curve=`，所以逐帧烘成 CONSTANT 关键帧，每帧等于 Remotion 的值。52 种缓动 × 79 个 t 最大差 2.2e-16（`tests/easing`）。用近似贝塞尔（如 `(.33, 1, .68, 1)`）会有误差 | 0 |
| `Easing.elastic / bounce / back`、`Easing.bezier`、`Easing.step0 / step1` | `E.Easing.elastic(bounciness=1)`、`E.Easing.bounce`、`E.Easing.back(s=1.70158)` 等，同上烘表 | 已有 | `Easing.bezier(a, b, c, d)` 本身是三次贝塞尔，直接写 `curve=(a, b, c, d)` 更省，两个关键帧就够 | 0 |
| `spring({frame, fps, config, from, to, durationInFrames, delay, reverse})` | `easing.spring(frame, fps, config=None, from_=0, to=1, duration_in_frames=None, duration_rest_threshold=None, delay=0, reverse=False)`；烘成关键帧 `easing.key_spring(target, prop, frame_range=None, config=None, from_=0, to=1, fps=None, ...)` | 已有 | `config` 的键照抄 Remotion：`damping`、`mass`、`stiffness`、`overshootClamping`。`fps` 默认取场景的，`frame_range` 默认到弹簧稳定（`measure_spring`）。56 种配置共 7168 个值最大差 3.6e-15，渲染出的不透明度差 ≤ 0.42 色阶（`tests/easing`） | 0 |
| `measureSpring` | `easing.measure_spring(fps, config=None, threshold=0.005)` | 已有 | 整数帧数，和 Remotion 完全相同 | 0 |
| `interpolateColors` | `easing.interpolate_colors(frame, input_range, colors, easing=None, posterize=None)`；烘到颜色插口或颜色属性 `easing.key_color(target, prop, frame_range, input_range, colors, ...)` | 已有 | 和 Remotion 一样在 sRGB 8 位 RGBA 上逐通道线性插值（不是感知空间），456 个输出字符串完全一致。`color_layer` 的颜色是写死的，没有插口；要动颜色就用有颜色插口的节点，或用能打关键帧的 `fx` 数值参数（比如 `color_matrix` 的各项）；`fx` 的颜色参数是静态的 | 0 |
| `<Sequence from={F} durationInFrames={D}>` | `comp.precomp(name, build, frames=(F, F + D - 1), offset=, speed=)`：`build` 里建的层整体当一个素材，按 Sequence 的局部时间播；单层也可以 `core.show(layer, [(F, F + D - 1)])` | 已有 | 预合成用原生场景当素材，偏移、变速、停住、循环都在一处设；嵌套能用（`docs/reference/composition/comp.md`，`tests/comp`）。图片序列有自己的 `start_frame=F`，视频是 `start=F`，`easing.key_*` 是 `origin=F` | 0（techniques 里 3） |
| `<Loop durationInFrames>` | `comp.precomp(..., loop=True)`；单个属性 `anim.loop(target, prop, mode='repeat')` | 已有 | `anim.loop` 用原生 F 曲线循环修改器，打开 .blend 还能调；`mode='pingpong'` 来回 | 0 |
| `<Freeze frame>` | `comp.precomp(..., hold='last')` 或 `speed=0`；图片序列 `hold='last'`；普通关键帧超出末帧自动保持 | 已有 | | 0 |
| `<Series>`、`<TransitionSeries>` | `comp.series(items, start=)` 首尾接排预合成；转场用 `wipes` 或交叉透明度 | 已有 | `TransitionSeries` 的重叠转场没有专门函数：前后两段重叠几帧，后一段加 `wipes.linear_wipe` 之类 | 0 |
| `useCurrentFrame()` 加 `Math.sin/cos` 的周期运动 | 逐帧表 | 部分 | `core.key_table(..., 'position', {f: (x, y)})` 之类。这是正路，不用想办法在 Blender 里放表达式 | 11 |
| `Math.floor(frame / n)` 的阶梯值 | 逐帧表，或 `curve='step'` | 已有 | | 少量 |
| `random(seed)` | Python 的 `random.Random(seed)` | 不打算做 | Remotion 的 `random` 是自己的哈希，数值对不上。要逐像素复刻，把 Remotion 里算出的值导成 JSON 再读 | 0 |
| 错开 `stagger`（`delay = i * n`） | `anim.stagger(layers, key_fn, every=n, order='index'\|'reverse'\|'center'\|'edges'\|'random')` | 已有 | `key_fn(layer, f0)` 里写一层的关键帧（也可以给 `(属性, 值, 相对帧, 缓动)` 的数据列表），`stagger` 按顺序给起始帧；`anim.stagger_frames` 只算帧号 | - |
| `noise2D`/`noise3D` 抖动（`@remotion/noise`） | `anim.wiggle(target, prop, amplitude, frequency, seed=)` | 部分 | 用原生 F 曲线噪声修改器，像 AE 的 `wiggle()`，数值和 Remotion 的 simplex 噪声对不上；要逐像素就导出 JSON 走逐帧表 | 0 |
| `getPointAtLength`/`evolvePath` 沿路径运动（`@remotion/paths`） | `anim.follow_path(layer, d, frames, curve=, orient=)` | 已有 | 原生"跟随路径"约束，路径是 SVG `d`；`orient=True` 跟着切线转 | 0 |
| `staticFile("a/b.png")` | 普通文件路径 | 已有 | | 80 |

## 2. 版面和图层来源

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `<AbsoluteFill>` | 全屏 `rect=(0, 0, 1920, 1080)` 的图层；要容器用 `core.group` | 已有 | 没有"盒子"的概念，每层自己带 `rect`。`z` 小于 899，大的在前 | 59 |
| `position: absolute; left; top; width; height` | `rect=(x, y, w, h)` | 已有 | | 141 |
| flex、grid、`calc()`、百分比 | 调用方在 Python 里算像素 | 不打算做 | 不做排版引擎 | calc 0；百分比少量 |
| `overflow: hidden` | `mask.add_mask(layer, 'rect', rect=...)` | 已有 | 蒙版默认钉在画面上，不跟着层走；要跟随传 `follow=True` | 15 |
| div 的 `backgroundColor` | `core.color_layer(name, rect, color, z=...)` | 已有 | 小数像素边缘要精确，传 `aa=True` | 约 17 个文件 |
| `border-radius` | `mask.add_mask(layer, 'rect', rect=..., radius=r)` | 已有 | 圆角蒙版的边是 1 px 线性抗锯齿 | 0 |
| `<Img src={staticFile(...)}>` | `core.image_layer(name, path, rect, z)` | 已有 | 只认 PNG（带透明）。贴图读原始码值，`interpolation='Linear'`。CSS 的 `image-rendering: pixelated` 对应 `interpolation='Closest'` | 68 |
| `object-fit`、`object-position` | `core.image_layer(name, path, rect, fit='fill'\|'contain'\|'cover'\|'none'\|'scale-down', position=('50%', '50%'))` | 已有 | 五种 fit 和 CSS 一样，默认 `'fill'`（拉伸，和以前一样）。`position` 收百分比、像素或 `left` `center` `right` `top` `bottom`。只铺可见部分，`cover` 的溢出直接裁掉，不用另加蒙版。注意 `contain` 时图层自己的 `rect`（读回、`key_position` 的原点）是画出来的那块，比传入的 `rect` 小。68 种组合对 numpy 内部 ≤ 1.46 色阶（`tests/core_helpers`）。SVG `<image preserveAspectRatio="xMidYMid meet">` 就是 `contain`，`slice` 是 `cover` | 35 |
| `<OffthreadVideo>`、`<Video>` | `video.video_layer(name, path, rect, z=1, start=F, fps_mode='time', speed=1.0, hold='last', fit='stretch')` | 已有 | Remotion 按真实时间播，所以写 `fps_mode='time'`（默认的 `'frames'` 是一个素材帧对一个场景帧，24 fps 素材在 30 fps 场景里会快 1.25 倍）。`<Sequence from={F}>` 里的视频写 `start=F`；`playbackRate` 写 `speed`；`loop` 写 `hold='loop'`；`startFrom`（`trimBefore`）是按合成 fps 数的帧，`offset` 是片内帧，要乘 `素材 fps / 场景 fps` 换算。`fit` 收 `'fill'`（CSS 的名字，和 `'stretch'` 一样）、`'contain'`、`'cover'`；`image_layer` 也两个名字都认。视频自带的声音不用，`volume`、`muted` 改走 `audio`。每帧取对，颜色和原片差 ≤ 2 码值，ProRes 4444 的透明能用（`tests/video`）。存工程用 `video.save` | 0 |
| `<Audio src volume>` | `audio.attach(scene, wav, frame_start=F, volume=v)`，出片时 `audio.mux(frames, wav, out_mp4, fps=30, audio_offset=0.0)` | 已有 | 我们平时出 PNG 序列：`attach` 让 .blend 里能听到，成片用 `mux` 把图片序列和声音用 ffmpeg 合成 H.264 + AAC 的 MP4（没有 ffmpeg 时返回 None 并警告）。几条声音先 `audio.mixdown(scene, out_wav)` 混成一个 WAV 再 `mux`。`<Sequence from={F}>` 里的声音写 `frame_start=F`，或在 `mux` 里用 `audio_offset`（秒）。按节拍卡点用 `audio.onsets` 加 `audio.key_on_beats`（`tests/audio`） | 1 |
| `<Gif>`、Lottie | 把帧导成 PNG 序列，用 `sequence_layer` | 不打算做 | | 0 |
| three.js `ShaderMaterial`（片元着色器）、`@remotion/three` 里的着色器、ShaderToy | `glsl.glsl_layer(name, source, rect, frames=None, uniforms=None, textures=None, kind='auto', ...)`；只转换不渲染用 `glsl.convert(source, kind='threejs')` | 已有 | 转换器做固定替换（uniform、sampler、`varying vec2 vUv`、`gl_FragColor`、`texture2D` 补 ClampToEdge 等），逐帧在后台 GPU 上算、缓存成图、当序列层放进来，所以和别的层一样能混合、加效果、加蒙版。`time`、`resolution`、`frame`（以及 `uTime`、`iTime` 这些别名）自动填；别的 uniform 给数、`{frame: value}` 表或函数。输出就是 sRGB 码值（`output='linear'` 时先编码）。不支持数组和矩阵 uniform、多趟渲染、读下面的图层。对 numpy ≤ 0.49 色阶（`tests/glsl`）；没和浏览器里真的 three.js 比过 | - |
| three.js 场景（`GLTFExporter` 导出的 glTF） | `gltf.gltf_layer(name, path, rect=None, frames=None, units_px=100.0, origin=None, camera='toolkit', ...)` | 已有 | three.js 1 个单位默认 = 100 px，原点在画面中心；`camera='file'` 用文件里的相机。没有灯时材质自动转成不受光的颜色。逐帧用 Eevee 渲成图再当序列层，第二次不重渲。包围盒精确，动画 IoU ≥ 0.9999（`tests/gltf`）。骨骼、形态键、带贴图的 three.js 材质没测 | - |
| CSS `linear-gradient(角度, ...)` | `core.gradient_layer(name, rect, stops, endpoints)` | 已有 | CSS 角度要换成端点，见本节末的公式。`stops=[(位置0..1, 颜色, 透明度)]` | 约 4 |
| SVG `<linearGradient>` + `<stop>` | 同上 | 已有 | `gradientUnits="userSpaceOnUse"` 时，`endpoints` 是**相对 rect 左上角**的像素，要减去 `rect` 的 x、y。`objectBoundingBox` 用 `bbox=True`，但只支持包围盒对角线，自定义的 x1、y1、x2、y2 不支持。`stop-opacity` 写进 stops 的第三项。`<stop>` 在原项目出现 107 次 | 约 74 |
| `radial-gradient`、`repeating-radial-gradient` | `shape.radial_gradient_layer(name, rect, stops, shape='ellipse'\|'circle', size='farthest-corner'\|...\|(rx, ry), center=, repeating=)` | 已有 | CSS 的尺寸关键字、停靠点修正、预乘 sRGB 插值都照规范；在着色器里算，不烘图，中心、半径、停靠点颜色能用 `shape.key_radial` / `key_stop` 打关键帧。停靠点位置只收比例或百分比，不收 px。对 numpy 规范公式最大差 1 色阶（`tests/shape`，2026-12-03）。`svg_layer` 读 SVG 渐变的情况见 `docs/reference/composition/shape.md` | 13 |
| SVG `<rect>` | `core.color_layer(..., aa=True)` | 已有 | `rx`、`ry` 圆角加一个矩形蒙版。描边见下一节 | 231 |
| SVG `<circle>` 填充 | `color_layer` 加 `mask.add_mask(layer, 'ellipse', rect=外接方框)`；一堆小圆点用 `mask.points_layer` | 部分 | 正圆的蒙版边是精确的。椭圆边缘距离是近似算法 | 40 |
| SVG `<circle>` 描边 | `core.ring_layer(name, cx, cy, r, width, color, dash=...)` | 已有 | 描边宽度**以半径为中心**，和 SVG 一致。边缘是精确面积覆盖，拟合误差不超过 0.02 px | 21 |
| SVG `<ellipse>` | 椭圆蒙版 | 部分 | 近似边缘 | 4 |
| SVG `<polygon>` 填充 | `core.poly_layer(name, points, color, aa=True)` | 已有 | `points` 是整帧像素坐标。`aa=True` 在斜边和尖角上偏差可到 30 到 50 个色阶，要精确用环、线或矩形。`fill-rule="evenodd"` 靠 `mask.polygon`（奇偶规则）；原项目用了 1 处 | 25 |
| SVG `<polygon>`、`<polyline>`、`<rect>`、`<path>` 的 `stroke` | `shape.path_layer(name, d, stroke=, stroke_width=, linecap=, linejoin=, miterlimit=)`，或整份 SVG `shape.svg_layer` | 已有 | 圆角拐角和圆头精确；斜接角、斜切角是近似，尖角处少数边缘像素差 25–60 色阶。描边粗细、颜色能打关键帧（`key_stroke_width`、`key_color`），粗细上限是 `max_stroke_width`。对 librsvg 边缘平均差 1.0–5.5，内部 0（`tests/shape`） | line 40、circle 21、path 11、polyline 7、rect 6、polygon 3 |
| SVG `<line>` | `core.line_layer(name, p1, p2, width, color, cap='butt'\|'square')` | 已有 | 只有平头和方头，**没有圆头**（`stroke-linecap="round"`）。端点是亚像素精确的。原项目没出现 `stroke-linecap` | 46 |
| `stroke-dasharray`、`stroke-dashoffset`、`pathLength`（任意路径） | `shape.path_layer(..., dasharray=[d, g, ...], dashoffset=o, path_length=L)`；偏移动画 `shape.key_dash_offset(layer, o, frame, curve=)` | 已有 | 照 SVG 规则：奇数个数重复一遍、每个子路径重新起算、端点样式套到每一段。行进蚂蚁线：偏移从 0 键到图案总长，`curve='linear'`。画线进度：`dasharray=[L, L]` 键偏移从 L 到 0。拐角上的断口边缘是近似（`docs/reference/composition/shape.md`，`tests/dash_morph`） | - |
| `stroke-dasharray`（`core.line_layer` 的简化写法） | `line_layer(..., dash=dict(pitch, duty, phase))` | 部分 | 只支持"一段亮一段暗"的单一周期：`pitch = d + g`，`duty = d / pitch`。要完整规则用 `shape.path_layer` |  - |
| `stroke-dasharray`（圆） | `ring_layer(..., dash=dict(count, duty, phase))` | 部分 | 环的虚线是按角度数的：`count = round(2πr / (d + g))`，`duty = d / (d + g)`，`phase` 单位是度、取亮段中心，顺时针从 +x 起，和 SVG 圆的起点（3 点钟、顺时针）一致。同样是推出来的，没渲过 | 含在上一行 |
| SVG `<path d="...">` | `shape.path_layer(name, d, fill=, stroke=, fill_rule='nonzero'\|'evenodd')` | 已有 | M L H V C S Q T A Z 全部命令，绝对和相对。路径在 Python 里展平后烘成距离场图，着色器算精确覆盖率。内部外部 0 误差，边缘对 16×16 超采样真值平均 0.45–2.1（librsvg 自己 2.1–3.2）。`svg_layer` 读 path、rect、circle、ellipse、line、polyline、polygon 和 `<g transform>`；渐变、`<use>`、`<clipPath>` 等别的元素读到什么程度见 `docs/reference/composition/shape.md` | 29 |
| SVG `<g>`、`<g transform>` | `core.group(...)`，变换用 `anim.key_*(group, ...)` | 已有 | 组可以嵌套。组缩放尽量等比 | 约 94（`transform=`） |
| SVG `<g opacity>`、`<g filter>` | `core.group(..., opacity=, blur=)` | 已有 | 组内先合成，再整体乘透明度、再模糊，和浏览器一致：重叠部分不会透出来 | - |
| SVG `<text>`、HTML 文字 | `text.text_layer(...)` | 已有 | 见第 6 节 | 162 |
| SVG `<image href preserveAspectRatio="none">` | `core.image_layer(name, path, rect)` | 已有 | `none` 就是拉伸，和 `image_layer` 一致 | 10 |
| SVG `<pattern>`（点阵、扫描线、网点） | 点阵 `mask.points_layer`，横条 `mask.bars_layer`，网点 `halftone` | 部分 | 点阵和横条是**烘成图**的，形状固定，铺满全屏约 25 MB。`patternTransform="rotate(45)"` 的旋转网点用 `halftone`（单色旋转网格；两轴印刷变体没做） | 8 |
| SVG `<use>` | 自己写时在 Python 里再调一次函数；整份 SVG 用 `shape.svg_layer` 读时见 `docs/reference/composition/shape.md` | 部分 | | 0 |
| SVG `<defs>`、`id` 引用 | Python 变量 | 不打算做 | | - |

CSS 线性渐变角度换成 `endpoints`。角度 θ 从正上方起、顺时针，盒子宽 w、高 h：

```python
import math
def css_linear(rect, deg):
    x, y, w, h = rect
    t = math.radians(deg)
    dx, dy = math.sin(t), -math.cos(t)             # 渐变方向，y 向下
    half = (abs(w * math.sin(t)) + abs(h * math.cos(t))) / 2
    cx, cy = w / 2, h / 2                           # 相对 rect 左上角
    return (cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half)
```

这是 CSS 规范里渐变线长度的定义，没渲过，用之前拿一个 `to bottom right` 的盒子对一下。

## 3. 变换

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `translate(x, y)`、`translateX/Y` | `anim.key_position(layer, x, y, frame, anchor=None, curve='linear')` | 已有 | **`x`、`y` 是锚点要到的位置，不是位移量**。位移 `dy` 要写成 `y = 锚点 y + dy`。图层默认锚点是包围盒中心。另有 `core.key_position`（矩形层的左上角，默认硬切）和 `core.key_offset(target, dx, dy, frame, curve=None)`（相对原位置的位移，最接近 `translate` 的写法），只用在没转、没缩放、没绑锚点的层上：这种层上 `core.key_position` 会发警告，因为它会在转过的坐标系里偏移，要用 `anim.key_position` | 88 |
| `scale(s)`、`scale(sx, sy)` | `anim.key_scale(layer, sx, sy, frame, anchor=None, curve='linear')` | 已有 | 不等比缩放可以（如 `scale(0.92, 1.18)`）。层或组里有旋转的子层时，不等比会把它们拉斜 | 66 |
| `rotate(deg)` | `anim.key_rotation(layer, degrees, frame, anchor=None, curve='linear')` | 已有 | 度数、顺时针为正，和 CSS、SVG 一致。**不用换符号**（Blender 内部是 +y 向上，封装里已经取反） | 34 |
| SVG `rotate(a, cx, cy)` | `anim.key_rotation(layer, a, frame, anchor=(cx, cy))` | 已有 | 锚点是图层静止姿态下的画面像素，第一次调用时定死，之后换锚点会报 `ValueError` | 含在上一行 |
| `transform-origin`、`transform-box` | `anchor=(x, y)` | 已有 | CSS 默认 `50% 50%` = 包围盒中心 = 我们的默认锚点。SVG 默认原点是 `(0, 0)`，要自己传 `anchor=` | 16 |
| `transform: translate() rotate() scale()` 连写，同一个原点 | 三个 `key_*` 用同一个 `anchor` | 已有 | 实现是一个枢轴空物体，先缩放、再旋转、再平移，三者在每一帧精确叠加，缓动各自独立 | 约 20 |
| 连写顺序不同或原点不同（比如先 `rotate` 再 `translate`、各自不同原点） | 嵌套 `core.group`，每层一个变换 | 部分 | 只有一个枢轴的顺序是固定的。别的顺序用分组套出来 | - |
| `skew()`、`skewX()`、`skewY()` | `anim.key_skew(layer, sx_deg, sy_deg, frame, curve=, anchor=)` | 已有 | 用父子矩阵剪切，能打关键帧；`matrix()` 没封装，拆成平移、旋转、缩放、斜切 | 0 |
| `perspective`、`rotateX/Y`、`translateZ` | `anim.parallax(...)` 做深度错位 | 不打算做 | 没有真透视。多层视差用虚拟相机：每层一个深度系数 | 0 |
| `will-change`、GPU 提示 | - | 不打算做 | | 0 |

## 4. 合成

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `opacity`（CSS 单个元素） | 图层 `opacity=`；动画 `core.key_opacity(layer, v, frame)` 或 `anim.ease(layer.opacity_socket, ...)` | 已有 | `core.key_opacity` 默认硬切，要渐变传 `interpolation='LINEAR'`，要曲线用 `anim.ease`。`show` 管出现和消失，`key_opacity` 管淡入淡出，两者相乘 | 极多（`opacity` 字面 3000 多处，大半是 SVG 属性和插值变量） |
| `opacity`（容器，内含多个子元素） | `core.group(..., opacity=)`；动画 `core.key_opacity(group, v, frame)` | 已有 | 整组算一次，子元素重叠不透出来，和 CSS 一致 | - |
| `fill-opacity`、`stop-opacity`、`rgba()` 的 a | 颜色元组第四项 | 已有 | | - |
| `mix-blend-mode: normal` | `blend='normal'` | 已有 | | - |
| `mix-blend-mode: multiply` | `blend='multiply'` | 已有 | 假定下面是不透明背景。底下没有铺满的图层时，要先铺一个全屏 `color_layer` | 6 |
| `mix-blend-mode: screen` | `blend='screen'` | 已有 | 同上 | 1 |
| `mix-blend-mode: soft-light` | `blend='soft-light'` | 已有 | 名字和 CSS 一样用连字符；旧写法 `soft_light` 也认。W3C 公式，测过 | 0 |
| `mix-blend-mode: plus-lighter` | `blend='add'`（也认 `plus-lighter`、`linear-dodge`） | 已有 | 相加后截到 1，同 CSS 和 AE 的线性减淡 | 0 |
| `overlay`、`darken`、`lighten`、`difference`、`exclusion`、`hard-light`、`color-dodge` | `blend='overlay'` 等，名字照抄 CSS | 已有 | 对 W3C 公式逐像素测过（`tests/blend_modes`，≤ 1 色阶；color-dodge 在分母接近 0 的病态像素上会差几个色阶，见 `docs/notes/blend_modes.md`） | 0 |
| `color-burn`、`hue`、`saturation`、`color`、`luminosity` | `blend='color-burn'` 等，名字照抄 CSS | 已有 | 用数学节点组按 W3C 公式搭（`blender2dkits.blend_*`），`tests/blend_modes` 测过；color-burn 病态像素同上 | 0 |
| `isolation: isolate` | `core.group(...)` | 已有 | 组内的混合只和组内内容叠，不碰组下面的画面，等于建了一个堆叠上下文。反过来，想要组里的层透到组外去混合，目前做不到（已知限制） | 1 |
| `clip-path: polygon(...)` | `mask.add_mask(layer, 'polygon', points=[...])` | 部分 | 点用整帧像素；CSS 百分比要自己换算。多边形是**烘成图**的，顶点不能打关键帧，只能整体 `key_offset`。顶点会动的擦除，要每帧一个多边形蒙版（逐帧 `show`） | 14 |
| `clip-path: inset(t r b l round R)` | `mask.add_mask(layer, 'rect', rect=..., radius=R)` | 已有 | 矩形蒙版的 `X Y W H` 都能打关键帧，擦除动画走这条。`curve=` 接受 CSS 缓动 | 6 |
| `clip-path: circle()`、`ellipse()` | `mask.add_mask(layer, 'ellipse', rect=外接方框)` | 已有 | 正圆精确，椭圆是近似 | 0 |
| `clip-path: url(#id)`、SVG `<clipPath>` | 把里面的图形换成对应蒙版 | 部分 | 一个 `<clipPath>` 里有多个图形时，用 `mode='add'` 合并。整份 SVG 用 `shape.svg_layer` 读时，`<clipPath>` 的支持情况见 `docs/reference/composition/shape.md` | 4 加 5 |
| `mask-image: url(...)`、`mask-position`、`mask-size`（alpha 蒙版） | `mask.add_mask(layer, 'image', path=..., rect=位置和大小, channel='alpha')` | 已有 | `rect` 以外的地方蒙版为 0，等于 `mask-repeat: no-repeat`。重复平铺没做 | 10 |
| `mask-mode: luminance` | `channel='luma'` | 已有 | Rec.709 亮度，按码值算 | 2 |
| `mask-composite` | `add_mask(..., mode='intersect'\|'add'\|'subtract'\|'exclude')` | 已有 | 顺序按加入顺序折叠。`mode` 本身不能打关键帧，动画用 `Opacity` | 0 |
| SVG `<mask>`（用子元素亮度当蒙版） | `core.matte(target, source, mode='luma')` | 已有 | 源图层不会画出来，除非 `show_source=True` | 4 |
| `backdrop-filter` | `comp.adjustment_layer(name, z, effects=[...], blur=σ)` | 部分 | 等于 AE 调整图层：对 `z` 以下的全部画面做效果。CSS 只作用在元素盒子里，要限定范围就给调整图层加蒙版。透明度能打关键帧（建时给 `opacity < 1`） | 0 |
| `box-shadow`、`text-shadow` | `fx.drop_shadow`，σ 减半 | 部分 | `box-shadow` 的 σ 是模糊半径的一半（Chromium `ShadowData::BlurRadiusToStdDev`）：`fx.drop_shadow(dx, dy, blur / 2, color)`。`box-shadow` 的扩展半径（spread）和内阴影（inset）没做；`drop_shadow` 跟着图层 alpha 走，`box-shadow` 跟着盒子走，盒子是实心矩形时两者一样 | 0 |
| DOM 顺序、`z-index` | `z=` | 已有 | | - |

## 5. 滤镜

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `filter: blur(Npx)` | 图层或组 `blur=N` | 已有 | CSS 规范里 `blur()` 的长度**就是高斯的标准差**，所以我们的 `blur=σ` 抄同一个数。这一条我很确定（Filter Effects 规范：参数定义高斯函数的标准差）。实测 `blur=2` 的边缘展宽是 2.018 px。画面外的像素不会糊进来 | 14 |
| `filter: blur(Npx)` 随 `interpolate` 变化 | `core.key_blur(layer, sigma, frame, curve='linear')` | 已有 | `key_blur(target, sigma_px, frame, interpolation=None, curve=None)`：`curve=` 收 CSS 缓动（`'linear'`、`'ease-out'`、`(x1, y1, x2, y2)`），和其他 `key_*` 一样属于从这一帧出发的那一段；不给就是硬切。`Easing.out(Easing.cubic)` 这类非贝塞尔缓动用 `easing.key_interpolate(layer, 'blur', ...)` 烘表。也可以用 `fx.blur` 加 `fx.of(layer)[i].key(...)`。动画时只能横竖同值 | - |
| SVG `<feGaussianBlur stdDeviation="s">` | `blur=s`；`stdDeviation="sx sy"` 写 `blur=(sx, sy)` | 已有 | σ 单位是 SVG 用户单位，`viewBox` 缩放过的要乘上缩放比。注意三条差别：SVG 滤镜默认区域是包围盒外扩 10%，大 σ 的模糊会被**截掉**，我们不截；SVG 滤镜原语默认在 linearRGB 里算（`color-interpolation-filters`），我们在码值上算，高反差边缘会有差；原项目 7 个文件里只有 Op2NekoReveal 写了这个属性（2 处），其余按默认。这两点我没量化过 | 7 |
| `filter: brightness(k)` | `fx.brightness(k)` | 已有 | W3C：RGB 各乘 k，作用在 sRGB 码值上（`docs/reference/effects_2d/fx.md`，`tests/fx`） | 10 |
| `filter: contrast(k)` | `fx.contrast(k)` | 已有 | RGB 各 `k·c + (1 - k)/2` | 3 |
| `filter: saturate(s)`、SVG `feColorMatrix type="saturate"` | `fx.saturate(s)` | 已有 | W3C **颜色矩阵**，不是 Blender 的 HSV 饱和度节点。SVG 的 feColorMatrix 默认在 linearRGB 里算，和 CSS 的 `filter:` 不同，要注意 | 10 加 3 |
| `filter: hue-rotate(deg)`、`feColorMatrix type="hueRotate"` | `fx.hue_rotate(deg)` | 已有 | W3C 矩阵，不是 HSV 色相；SVG 版的色彩空间同上 | 9 |
| `filter: grayscale(a)`、`sepia(a)`、`invert(a)` | `fx.grayscale(a)`、`fx.sepia(a)`、`fx.invert(a)` | 已有 | W3C 矩阵和公式 | 7 |
| 滤镜链 `filter: sepia(.4) saturate(1.6) hue-rotate(185deg) brightness(1.1)` | `effects=[fx.sepia(.4), fx.saturate(1.6), fx.hue_rotate(185), fx.brightness(1.1)]` | 已有 | 按列表顺序执行，同 CSS；每一步结果截到 0..1。参数能用 `fx.of(layer)[i].key(...)` 打关键帧 | 链 5 处，函数共约 50 |
| `filter: opacity(a)` | 图层 `opacity=` | 已有 | | 0 |
| `filter: drop-shadow(dx dy blur color)`、SVG `feDropShadow` | `fx.drop_shadow(dx, dy, blur, color)`；外发光 `fx.glow(blur, color, strength)` | 已有 | `dy` 向下为正（封装里处理了合成器 +Y 向上）。**σ = blur，不减半**：查了 Chromium 源码（`filter_effect_builder.cc` kDropShadow 一段，2026-12-03），模糊长度原样当高斯 σ 传给 Skia；只读了源码，没拿浏览器截图对。Chromium 的合成路径会把偏移取整到整像素，绘制路径不取整，我们不取整。`feDropShadow` 的 `stdDeviation` 也直接是 σ（但 SVG 原语默认在 linearRGB 里算，见 feGaussianBlur 一行）。颜色是静态的，不能打关键帧；`dx`、`dy`、`blur` 能。`glow` 在 strength 1 时和 `drop_shadow(0, 0, blur, color)` 逐像素相同（`tests/fx_light`） | 6 |
| SVG `feTurbulence`（`fractalNoise`，`baseFrequency` 0.75，`numOctaves` 2）加 `feComponentTransfer` 的 `feFuncA slope` | `grain.grain_layer(name, rect, 0.75, num_octaves=2, type='fractalNoise', ..., effects=[fx.component_transfer(a=('linear', k))])` | 已有 | 按规范参考算法逐行移植到 numpy（种子、格点表、八度叠加、拼接），对 librsvg：sRGB 平均差 0.26–0.34、最大 2 色阶；默认的 linearRGB 最大 8.5（librsvg 中间结果是 8 位，暗部有色带，`emulate_8bit=True` 可复现，差降到 1–3）。采样点是像素左上角，不是中心。没和 Chromium 比过。`feComponentTransfer` 见下一行 | 3 加 3 |
| SVG `feColorMatrix type="matrix"`、`luminanceToAlpha` | `fx.color_matrix(matrix)`（4 × 5，20 个数或 4 行；单项写 `fx.color_matrix(m00=0.5)`） | 已有 | 各项都能打关键帧。`luminanceToAlpha` 就是前三行全 0、第四行 `(.2125, .7154, .0721, 0, 0)` 的矩阵。**色彩空间**：我们直接在 sRGB 码值上算，等于 `color-interpolation-filters="sRGB"`；SVG `<filter>` 不写这个属性时默认是 linearRGB，同一个矩阵结果不同（只有 alpha 行和颜色上的单位矩阵一样）。要对上，在源文件里加 `color-interpolation-filters="sRGB"`，或者自己换算矩阵；我们没有 linear 选项（`docs/reference/effects_2d/fx.md`，`tests/fx_more`） | 0 |
| SVG `feComponentTransfer`（`feFuncR/G/B/A`） | `fx.component_transfer(r=None, g=None, b=None, a=None)`，每个通道 `('linear', slope, intercept)`、`('gamma', amplitude, exponent, offset)`、`('table', [...])`、`('discrete', [...])`，也收 SVG 写法的字典 | 已有 | 公式照规范；参数是静态的，要打关键帧的线性函数改用 `color_matrix` 的对角和最后一列。色彩空间同上一行 | 3 |
| SVG `feOffset`、`feFlood`、`feMerge`、`feBlend`、`feComposite` | `feOffset` = 移图层（`core.key_offset` / `anim.key_position`），`feFlood` = `core.color_layer`，`feMerge` = 按 `z` 叠或 `core.group`，`feBlend` = `blend=`，`feComposite` 的 `in` / `out` = `core.matte` 或 `mask` 的 `intersect` / `subtract` | 部分 | 拼得出来，但没有逐个原语的函数，也没有逐像素对过。`arithmetic` 没有对应。`feComposite` 原项目出现 1 次 | 1 |
| SVG `feMorphology`（`erode` / `dilate`） | `fx.morphology(radius, operator='erode'\|'dilate')`，`radius` 可写 `(rx, ry)` | 已有 | 矩形结构元，半径能打关键帧；在合成器里做（`docs/reference/effects_2d/fx.md`，`tests/dash_morph`） | 0 |
| SVG `feDisplacementMap` | `fx.displace(map, scale_x=0, scale_y=None, channel_x='R', channel_y='G')` | 已有 | 位移照规范 `scale · (C - 0.5)`，y 向下；`map` 是 numpy 数组、PNG 路径或 .blend 里的图。**两处默认不同**：SVG 的通道默认是 A，我们默认 R 和 G；SVG 默认 linearRGB 会先把置换图转成线性，我们直接用码值（等于 `color-interpolation-filters="sRGB"`）。双线性取样，浏览器可能不插值，要逐像素对上就用整数位移。不能拿另一层当置换图，先渲成 PNG（`docs/reference/effects_2d/fx.md`） | 0 |
| 常用调色：色阶、渐变映射、双色调、阈值、色调分离、暗角（Remotion 里多半是 SVG 滤镜拼的或者没有） | `fx.levels(...)`、`fx.gradient_map(stops)`、`fx.duotone(dark, light)`、`fx.threshold(level, softness)`、`fx.posterize(levels)`、`fx.vignette(amount, radius, softness, color, center)` | 已有 | 公式见 `docs/reference/effects_2d/fx.md`，都在 sRGB 码值上算。外发光只让亮部发光：`fx.glow(blur, color, strength, threshold, knee)` | 0 |
| SVG `filter` 的 `filterUnits`、`primitiveUnits` | 无 | 不打算做 | | 1 |

## 6. 文字

| Remotion / CSS 写法 | blender2dkits | 状态 | 备注 | 用了多少次 |
|---|---|---|---|---|
| `fontFamily`、`fontSize`、`fontWeight` | `text_layer(name, text, font=, size_px=, family=, weight=)` | 已有 | `font` 是别名、文件名或绝对路径。blender2dkits **不带字体**，用机器上装好的；CSS 的字体回退列表没有，一个字体一层。`fontSize` 就是 `size_px`（像素） | 138 |
| 文字颜色 `fill`、`color` | `color=` | 已有 | | - |
| `letter-spacing` | `tracking=`（像素） | 已有 | CSS 的 `em` 要乘 `size_px` 换成像素。贴图引擎和原生引擎都精确 | 87 |
| SVG `text-anchor: start/middle/end` | `align='left'\|'center'\|'right'`，`x` 是锚点 | 已有 | `y` 默认是第一行的基线，和 SVG 默认的字母基线一致 | 32 |
| `text-align`、HTML 文字的对齐 | `align=` | 已有 | | 0 |
| `line-height` | `line_height=`（像素，基线到基线） | 已有 | CSS 无单位的倍数要乘 `size_px`。默认是 `1.2 × size_px`，不等于 CSS 的 `normal`（随字体变） | 0 |
| `dominant-baseline`、`alignment-baseline` | `anchor='ink-center'`、`'ink-top-left'` 等 | 部分 | 我们的 `ink-*` 对齐的是**墨迹框**（真正涂到的像素），不是 em 框，所以 `central`、`hanging` 不会逐值对上。要对齐就量一下浏览器里的位置再调 `y` | 9 |
| SVG `textLength` | 自己算 `tracking=` | 部分 | 没有直接对应。用 `text.advances` 或 `glyph_boxes` 量出自然宽度，再算 `tracking = (目标宽 - 自然宽) / 字符间隙数`。`lengthAdjust` 默认是调间距，思路一致，没渲过 | 5 |
| 打字机（按字数显示） | `text_layer(..., reveal={frame: n})` 或 `text.type_on(layer, start, chars_per_frame)` | 已有 | 版面不动，字一个个出来。要求没有字距调整（kerning），曲线文字和 `body` 不能同用 | - |
| 按帧换内容（计数器、乱码闪烁） | `text_layer(..., body={frame: "text"})` | 已有 | 所有字符串烘成一张图集，一帧一格，和单独渲这个字符串逐像素相同 | - |
| 逐字的位移、透明度、缩放、错开 `stagger` | `text.glyph_layers(name, text, ...)` 拆成每字一层，`text.key_glyphs(glyphs, fn, start, every=, order=)` 逐字错开打关键帧 | 已有 | 每个字是一层贴图文字，位置和整行排版逐像素相同；`fn(layer, f0, i)` 里用普通 `key_*` 或 `anim.*`（`docs/reference/composition/text.md`，`tests/text_glyphs`） | - |
| 沿曲线排字（SVG `<textPath>`） | `text_layer(..., curve=text.arc_curve(...))` | 已有 | 没有字距调整，半径小于约 2 倍字号时间隙不均匀 | 0 |
| 渐变填充文字（`background-clip: text`） | `core.matte(渐变层, 文字层, mode='alpha')` | 部分 | 用现有轨道蒙版组合得出，没有专门测 | 0 |
| 文字描边（`-webkit-text-stroke`、`paint-order`） | `text_layer(..., stroke=(width, color), paint_order='normal'\|'stroke')` | 已有 | 贴图引擎画；`paint_order='stroke'` 先描边再填充，同 SVG `paint-order: stroke` | 0 |
| `text-transform`、`white-space` | Python 字符串处理，`\n` 换行 | 不打算做 | | 0 |

---

## 7. 一个小例子

Remotion 里一张图在第 10 到 40 帧淡入，同时向上滑 60 px（贝塞尔缓动），再从模糊 12 变清晰。

```tsx
const frame = useCurrentFrame();
const c = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const o = interpolate(frame, [10, 40], [0, 1], c);
const ty = interpolate(frame, [10, 40], [60, 0], { ...c, easing: Easing.bezier(0.16, 1, 0.3, 1) });
const b = interpolate(frame, [10, 40], [12, 0], c);
return <Img src={staticFile("hero.png")} style={{
  position: "absolute", left: 700, top: 300, width: 520, height: 480,
  opacity: o, transform: `translateY(${ty}px)`, filter: `blur(${b}px)` }} />;
```

blender2dkits 里的对应写法（场景从 0 帧开始，和 Remotion 帧号一一对应）：

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import anim, core

sc = core.new_scene("hero", 0, 59)
hero = core.image_layer("hero", "hero.png", (700, 300, 520, 480), z=3)      # left, top, width, height
anim.ease(hero.opacity_socket, "default_value", [(10, 0.0), (40, 1.0)], "linear")   # 线性，和 interpolate 默认一致
anim.key_position(hero, 960, 600, 10, anchor=(960, 540), curve=(0.16, 1, 0.3, 1))    # translateY(60)：锚点中心 (960, 540) 向下 60
anim.key_position(hero, 960, 540, 40)                                                # translateY(0)
core.key_blur(hero, 12, 10, curve="linear")                                          # blur(12px)，σ 就是这个数
core.key_blur(hero, 0, 40)
core.render(sc, range(0, 60), "out")
```

对照要点：
- `translateY(ty)` 里的 `ty` 变成"锚点的目标位置"：中心 `(960, 540)` 加上位移。贝塞尔写在**起点那个关键帧**上，管 10 到 40 这一段。
- 第 10 帧之前三个值都保持首值（透明、下移 60、模糊 12），等于 `clamp`。
- 淡入是线性的，所以 `anim.ease` 的曲线写 `"linear"`；如果写成 `core.key_opacity` 而不给 `curve`，会变成硬切。
- 模糊和其他 `key_*` 一样用 `curve=`。原代码带 `Easing.bezier` 就写那四个数；带 `Easing.out(Easing.cubic)` 这类，改用 `easing.key_interpolate(hero, "blur", (10, 40), [10, 40], [12, 0], easing=E.Easing.out(E.Easing.cubic))` 逐帧烘（`from blender2dkits import easing as E`）。
- 两段代码的 Python 语法我检查过，没有跑 Blender。

## 8. 怎么加一行

有人补上一个"要加"的功能时，同一次改动里更新这张表（ARCHITECTURE 第 6 节第 5 点）。步骤：

1. 找到对应的行，把"状态"改成"已有"（有限制就写"部分"，限制写进备注）。
2. 把"blender2dkits"列换成真实的函数名和签名，抄文档里的，别凭印象写。
3. 备注里写清三件事：参数怎么从 CSS 写法换算（单位、方向、σ 还是半径），差在哪（边缘、色彩空间、默认值），测试在哪个 `tests/<模块>/`。
4. 把"没核对"换成实测数字，并写上日期。dash 的换算公式现在还没核对（drop-shadow 的 σ 已于 2026-12-03 查过 Chromium 源码：σ = blur）。
5. 表里没有的新 CSS 或 SVG 写法，加一行，用一次 grep 估个"用了多少次"。
6. 状态数量变了，同步改 README "现在做到哪一步"表第 3 行（搬 Remotion、three.js）的说明。

优先级按"用了多少次"排。调色滤镜链（2026-12-02）和径向渐变、形状描边和路径、阴影和外发光、程序化颗粒，以及 Remotion 的缓动和弹簧（`easing`）、视频层、声音、`object-fit`、CSS 颜色写法、`feColorMatrix`、`feComponentTransfer`、`feDisplacementMap`（2026-12-03）都已补上。还缺的：`box-shadow` 的扩展和内阴影、文字描边、逐字动画和 `stagger`、`<Loop>` 的关键帧循环、`skew()` 和 `matrix()`、`backdrop-filter`（调整图层）、`feMorphology`、SVG 滤镜默认的 linearRGB 色彩空间、`mask-repeat` 平铺。这些在原项目里几乎都是 0 次，遇到再做。

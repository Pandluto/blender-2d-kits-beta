> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Blender 2D Kits 详细状态与验收记录

[English overview](../README.md) · [简体中文首页](../README.zh-CN.md)

以下命令从仓库根目录运行。

## 主旨

1. **在 Blender 里用 agent 做平面设计效果。**
2. **可以自行转译达芬奇的开源效果和插件。**
3. **直接把你们最喜欢的 Remotion、three.js 搬进 Blender。**

目标：让原生 Blender 也能做出像 AE、达芬奇那样的 2D 动效，而且是给 coding agent 用的。

### 现在做到哪一步（2026-12-03）

| 主旨 | 已经能做 | 还没做 |
|---|---|---|
| 1. agent 做平面效果 | 图层、效果栈（CSS 调色 8 种、色阶、渐变映射、双色调、阈值、色调分离、颜色矩阵、分量传递、暗角、置换、投影、外发光（可设亮度阈值）、色差）、程序化颗粒（feTurbulence）、径向渐变、SVG 路径（填充、描边、画线进度）、视频层、音频卡点和合流出片、场景读回和改动对比、17 种混合模式、模糊、像素化、蒙版（含加减交差）、分组、缓动、视差、序列、文字（贴图和原生）、网点、像素拉伸；预合成和调整图层（`comp`）、粒子（`particles`）、AE 式转场（`wipes`）、方向和径向模糊加运动模糊（`motionfx`）、扭曲（`distortfx`）、发光和曲线等调色（`lookfx`）、色彩平衡和 Lumetri 等调色（`gradefx`）、四色渐变、细胞图案、光线和镜头光晕（`genfx`）、查找边缘、内阴影、斜面、镜头和移轴模糊等（`stylefx`）、AE 形状层路径操作（`pathops`）；插件平台（`plugins`，存档重开自动重载）；自检模块 `check`（取色、定位、对比图、感知相似度 `similarity`）；给 agent 的上手指南；Windows 和 Mac 都能跑 | 某个作品专用的手法放在作品自己的本地手法库（可做成插件），不在本仓库 |
| 2. 转译达芬奇开源效果和插件 | 已验证可行：purzos OFX、Mug 网点等 10 个开源效果按源码逐位转成了 numpy。移植接口已做：`fx.register(id, 'bake', ...)` 登记一个 numpy 函数，工具包逐帧调用、缓存、放回图层；移植指南见 [docs/reference/authoring/porting.md](reference/authoring/porting.md)。转写表 `translate` 收录 244 条 AE、达芬奇和 Fusion 效果与手法（工具包 179 条、Blender 原生 43 条、自写 20 条）。`translate.explain("效果名")` 给出调用、参数和组合手法的执行顺序，见 [转写表](translate.md)。 | 具体插件由用户和他们的 agent 自己移植，我们不替人转 |
| 3. 搬 Remotion、three.js | Remotion：一个私有项目的两段动效整段搬进来了，对无损 Remotion 平均每像素差 0.66 和 0.24 个色阶（满分 255）；`Easing`、`interpolate`、`spring`、`interpolateColors` 按 remotion 4.0.547 源码逐行移植（`easing`）；`<Video>` 和 `<Audio>`、CSS 颜色写法、`object-fit` 已有对应；CSS 和 SVG 的模糊、混合、蒙版、渐变、调色滤镜、投影、feTurbulence、feColorMatrix、feComponentTransfer、feDisplacementMap、feMorphology、`stroke-dasharray`、路径描边、`mix-blend-mode: plus-lighter`、`backdrop-filter`（调整图层）、`skew()`、逐字动画和文字描边、`<Sequence>`/`<Series>`/`<Loop>`/`<Freeze>`（预合成）已有对应，对照表见 [docs/reference/authoring/remotion.md](reference/authoring/remotion.md)。three.js：`ShaderMaterial` 和 ShaderToy 着色器当图层（`glsl`），`GLTFExporter` 导出的场景当图层（`gltf`） | `box-shadow` 扩展和内阴影；SVG 滤镜默认的 linearRGB 色彩空间（我们按 sRGB 码值算） |

**差异化只有一条：让人指挥 agent 做 2D 动效时顺手。** 能力本身 Blender 都有；我们补的是让 agent 好上手、改得准、结果能自己验证的那一层：
- 程序化：Python 和节点，一切按数据生成，参数能改、能重跑；
- 接口小而一致：每个功能是一个带普通参数的函数，名字和单位固定（像素、帧）；
- 可验证：自带渲染、误差计算和测试，agent 改完能自己量对不对；
- 原生优先：不需要 AE、达芬奇开着；字体用机器上装好的，缺的由用户自己补。

Python 包名是 `blender2dkits`（`import blender2dkits`）。从一个私有动效项目的两段 Blender 移植里整理出来，2026-12-02。用脚本驱动，后台跑 Blender，暂时没有界面面板。

## 快速开始

装好 Blender 5.3（安装说明见 [docs/install.md](install.md)），然后：

```
python tools/run.py examples/01_minimal.py   # 跑一个例子：后台启动 Blender，渲染一个小场景
python tools/run_all.py                            # 跑全部测试，出汇总表
```

自己的脚本开头写 `sys.path.insert(0, os.environ["BL_LAB_ROOT"])`，再 `from blender2dkits import core, fx, anim, check`，用 `python tools/run.py 脚本.py` 跑。

## 三层

| 层 | 模块 | 状态 |
|---|---|---|
| 平台 | `core`：建场景、按像素铺图层（图片、纯色、渐变、多边形）、CSS 的 17 种混合模式、每层模糊、像素化、关键帧默认逐帧硬切、渲染、存工程、算误差；自定义着色器图层 `shader_layer`（给一个像素公式就是一层）、公开的读像素 `pixels` 和像素坐标 `pixel_xy`、浮点数据表贴图 `data_image`、精确双线性查表；`write_png` 和 `image_layer(array=)`（numpy 数组直接当一层）、`image_layer(fit=, position=)`（同 CSS `object-fit`、`object-position`）；`rgba` 认全部 CSS 颜色写法（颜色名、`#rgb[a]`、`rgb()`、`hsl()`），`fx` 的颜色参数同样认 | 做完 |
| | `core` 关键帧：所有 `key_*` 都收 `curve=`（CSS 缓动），新增 `key_offset`（相对原位置的位移）；`key_position` 用在绑过锚点、转过或缩放过的层上会警告，这种层用 `anim.key_position`。对照表在 `docs/reference/motion/anim.md` | 做完 |
| | `text`：文字层。改参数后刷新就重渲；贴图和 Blender 原生文字两种引擎；能沿曲线排；中文能用；按墨迹对齐；一层按帧换内容；打字机效果 | 做完 |
| | `blur`：按 σ（像素）设模糊、清晰和模糊混合、按脸推算其他部位的规则、测 σ；σ 可打关键帧 | 做完 |
| | `core` 描边：圆环、直线，可带虚线；纯色、图片、多边形层可选抗锯齿；按帧表打关键帧；统一显隐 `show` | 做完 |
| | `core` 分组：组透明度、叠加、模糊按整组算一次；组可嵌套；拿另一层当蒙版（透明度、亮度、反转） | 做完 |
| | `mask`：层上蒙版，矩形、椭圆、渐变、多边形、图片、点阵、刻度；可反转、羽化、打关键帧（默认硬切）、跟随图层、扫入窗口；一层多个蒙版按加、减、交、差合成（同 CSS mask-composite）；点阵和刻度可以每个点、每根条单独上色 | 做完 |
| | `anim`：绕锚点缩放、旋转、位移，对图层和组都能用；CSS 缓动曲线，材质参数也能用；虚拟相机多层视差（平移、推近，和图层自己的动画叠加）；`clear_keys` 按 readback 报出的路径名清掉任意关键帧 | 做完 |
| | `fx`：效果栈。每层或每组一串按顺序执行的效果（同 CSS `filter`），参数能打关键帧；自带 CSS 调色 8 种（亮度、对比度、饱和度、色相旋转、灰度、褐色、反相、不透明度）、色阶 `levels`、渐变映射 `gradient_map`、双色调 `duotone`、阈值 `threshold`、色调分离 `posterize`、颜色矩阵 `color_matrix`（feColorMatrix）、分量传递 `component_transfer`（feComponentTransfer）、暗角 `vignette`、置换 `displace`（feDisplacementMap）、投影（同 CSS `drop-shadow`）、外发光 `glow`（可设亮度阈值 `threshold`、`knee`）、色差和模糊、柔化、像素化；用户可登记新效果。新效果都按 sRGB 码值算，SVG 滤镜默认是 linearRGB，差别见 `docs/reference/effects_2d/fx.md` | 做完 |
| | `bake`：效果栈的烘焙阶段，也是移植接口。`fx.register(id, 'bake', ...)` 登记一个 numpy 函数（输入整帧、参数、帧号，输出整帧），渲染时逐帧调用、按输入缓存、放回图层；`bake_layer` 用一个按帧号出图的函数做一层 | 做完 |
| | `readback`：`describe(scene)` 把场景读回成数据（每层的类型、位置、混合、效果栈、蒙版、关键帧和缓动），`describe_text` 出给 agent 看的表；`diff` / `diff_text` 列出人在 .blend 里手调过的值；`to_script` 把场景写回成工具包调用的 Python | 做完 |
| | `check`：渲染自检。取色和区域断言、亚像素定位（`bbox`、`centroid`、`edge`）、和参考图比（`diff`，可出热力图）、对比图 `compare_sheet`（原片在左、复刻在右）、`contact_sheet`、预览视频 `video`、运动轨迹 `track` 对缓动公式（`curve`、`curve_error`）、汇总 `Report`。纯 numpy，不进 Blender 也能用 | 做完 |
| | `review`：先用 `review.breakdown` 逐帧分析原片，逐一查看必看帧和图块。合成前用 `review.asset_check` 检查生成或抠像素材，交付前用 `review.review` 按分段底图做原分辨率、全帧 A/B 对照，检查交付门槛。门禁不通过时抛出 `ReviewFailed`，返修超时转 ESCALATE 并生成差异包；目检问答与实测对账；`review subjects` 测主体与刺尖几何，配合两轮盲审。见 [docs/reference/inspection/review.md](reference/inspection/review.md) | 做完 |
| | `video`：视频文件当一层（`video_layer`），起始帧、偏移、停住、循环、来回播、变速；`fps_mode='frames'` 逐帧对应，`'time'` 按真实时间；`fit` 可铺满、包含、覆盖；`video.save` 存工程时把影片路径改成相对路径 | 做完 |
| | `audio`：起音检测 `onsets`、换帧号 `beats_to_frames`、按节拍打关键帧 `key_on_beats`、挂声音条 `attach`、混音导出 `mixdown`、PNG 序列加声音合成 MP4 `mux`（要 ffmpeg） | 做完 |
| | `glsl`：着色器当一层。`convert` 把 three.js `ShaderMaterial` 或 ShaderToy 片元着色器转成 Blender 能跑的 GLSL，`glsl_layer` 逐帧在后台 GPU 上算、缓存成图、当序列层放进来；uniform 可以按帧给值 | 做完 |
| | `gltf`：glTF 场景当一层（`gltf_layer`），three.js 的 `GLTFExporter` 导出直接能用；按工具包的像素坐标对齐，逐帧渲成图再当序列层；`inspect` 不进 Blender 先看文件里有什么 | 做完 |
| | `layer3d`：把透视场景按指定帧渲成普通序列层；内置体积云、玻璃、水面和受光图片，支持景深和推拉变焦。见 [layer3d.md](reference/scene_3d/layer3d.md) | 已实现，Blender 测试待运行 |
| | `easing`：remotion 4.0.547 的 `Easing`、`interpolate`、`spring`、`measureSpring`、`interpolateColors` 逐行移植（`Easing`、`interpolate`、`spring`、`measure_spring`、`interpolate_colors`），数学部分不依赖 Blender；`key`、`key_interpolate`、`key_spring`、`key_color` 把结果逐帧写成关键帧 | 做完 |
| | [`curves`](reference/motion/curves.md)：运动曲线预设库，像 PS 的画笔预设。easings.net 的 24 种 Penner 曲线、AE 缓动（`easy-ease` 及入、出）、10 种动效预设（`pop`、`settle`、`snappy`、`anticipate`、`whip` 等）、Blender 原生缓动（回弹、弹跳、弹性，参数可调）；`ae_ease` 把 AE 的影响和速度换成贝塞尔手柄；`describe`、`speed_profile`、`preview_png` 出速度图，不进 Blender 也能用。`anim` 的 `curve=` 直接认这些名字，readback 读回预设名 | 做完 |
| | `catalog`：从代码自动列出全部公开函数和签名（`catalog`、`catalog_text`、`catalog_json`），`write_api_md` 重写 [docs/API.md](API.md) | 做完 |
| | `grain`：SVG `feTurbulence` 的 numpy 逐行移植，做颗粒层（可每 N 帧换种子）；对 librsvg 平均差 0.3 色阶 | 做完 |
| | `shape`：CSS 径向渐变（着色器里算，参数能打关键帧）；SVG 路径的填充和描边（烘距离场，描边粗细、画线进度、颜色能打关键帧）；读简单 SVG 文件 | 做完；斜接角和曲线上的画线断口边缘是近似 |
| | `sequence`：图片序列层，起始帧、偏移、停住、循环、来回播、消失、有空缺的帧表；也能当蒙版用 | 做完 |
| | `text` 逐字：`glyph_layers` 把一行字拆成每字一层，`key_glyphs` 逐字错开打关键帧；描边 `stroke`、`paint_order` | 做完 |
| | `anim` 程序化动画：`stagger` 错开、`wiggle` 抖动和 `loop` 循环（用原生 F-curve 修改器，打开 .blend 还能调）、`follow_path` 沿路径走（原生约束）、`skew` 斜切 | 做完 |
| | `comp`：预合成 `precomp`（一组层当一个素材，可偏移、变速、循环、停住）、`series` 首尾接排；调整图层 `adjustment_layer`（对下面所有层做效果，同 AE 调整图层、CSS `backdrop-filter`），透明度可打关键帧 | 做完 |
| | `particles`：几何节点粒子层，发射、速度、重力、阻力、湍流、寿命、大小和透明度随寿命变化，按种子可复现；存档重开、改参数后渲染前自动重烘 | 做完 |
| | `shape` 虚线和 `fx.morphology`：SVG `stroke-dasharray`/`dashoffset`/`pathLength`、行进蚂蚁线；feMorphology 膨胀和腐蚀 | 做完；路径拐角上的虚线断口边缘是近似 |
| | `wipes`：AE 式转场，线性、径向、百叶窗、光圈、块溶解、渐变擦除（可拿一层当渐变图） | 做完 |
| | [纹理溶解层](reference/transitions/dissolvefx.md)：阈值动画、遮罩、扰动和边色 | 做完 |
| | `motionfx`：方向模糊、径向模糊（旋转和缩放）、按图层运动的运动模糊 | 做完 |
| | `distortfx`：湍流置换、四角定位、镜头畸变和光学补偿、波形变形、凸出 | 做完 |
| | `lookfx`：AE 式发光 `ae_glow`、色相饱和度、曲线、胶片颗粒 | 做完 |
| | `gradefx`：AE 色彩平衡、Lumetri 基础调色、Fusion 调色器和色相曲线、USM 锐化、达芬奇 Halation | 做完；Lumetri 除曝光外是按观感估的系数 |
| | `genfx`：四色渐变和细胞图案图层；杂色、光线（AE、Fusion、达芬奇三种参数）、镜头光晕效果 | 做完；镜头光晕约 75% 像 |
| | `stylefx`：查找边缘、毛边、简单收缩、Alpha 斜面、内阴影、旋转扭曲、偏移、镜头模糊（光圈叶片、模糊图）、移轴 | 做完 |
| | `pathops`：AE 形状层路径操作，偏移路径、圆角、锯齿、摆动路径（逐帧烘）；`anim` 加了 `loopIn`（`loop(before=)`）、`shake`、父子绑定 `parent` | 做完 |
| | 混合模式 `add`（线性减淡，CSS `plus-lighter`），共 17 种 | 做完 |
| | `readback` 补充：读出 F-curve 修改器（抖动、循环）、约束（沿路径走等）、NLA 片段、程序化动画记录、几何节点参数的友好名字 | 做完 |
| | `check.similarity`：感知相似度 0–100（亮度结构、边缘、色差三项加权，取全局和最差分块的平均，可对齐微小错位），给"像不像"打分；1080p 上加颗粒、1 像素错位、轻微模糊都在 96 以上，少一行字 50–60，颜色错 30 | 做完 |
| | `plugins`：插件平台。插件自带 `PLUGIN` 说明，`register_effect` 登记效果并记下归属；场景记下用到的插件，存档重开后渲染时自动找回并加载；工具包内置效果模块也按需自动加载 | 做完 |
| | `translate`：244 条效果与手法，支持按别名查找；`explain` 给出路线、参数和分步时序。参考镜头见[复刻流程](recreation-workflow.md) | 做完 |
| 手法库 | `halftone`：单色旋转网格网点 | 做完；两轴测量网格的印刷变体没做 |
| | [`stretch`](reference/effects_2d/stretch.md)：效果栈支持 `fx.band_tear`、`fx.pixel_sort`、`fx.pixel_stretch`；条带和矩形可按帧表错位 | 做完 |
| | 印刷网点变体、玻璃块、切条错位等某个作品专用的手法 | 不进本仓库：放在作品自己的本地手法库 |
| 管线 | `tools/run.py` 后台跑 Blender（自动找 Blender，设好 `BL_LAB_ROOT`，写日志）；`tools/run_all.py` 跑全部测试出汇总表 | 做完 |

**agent 从这里开始：[docs/creation-guide.md](creation-guide.md)**，一份由浅入深的上手指南，例子在 `examples/`，都能直接跑。

全部公开函数和签名见 [docs/API.md](API.md)（由 `catalog` 从代码生成，跟着代码走）。共同约定见 [CONTRACT.md](../CONTRACT.md)，每个模块的用法见 `docs/`。移植开源插件效果见 [docs/reference/authoring/porting.md](reference/authoring/porting.md)。当前的运行边界和插件入口见[架构总览](../ARCHITECTURE.md)。Blender 5.3 里实测过、还没写进接口的行为（混合模式、合成器节点、SVG、glTF 和 GLSL、音视频、几何节点文字、5.x 接口变化、别的开源项目）见 [docs/notes/](notes/README.md)。

## 验收（全部重跑过）

日常改动先跑 `python tools/run_all.py --quick`，固定跑 19 个套件（核心、动画、关键帧、蒙版、组、效果栈、调色、插件、读回、自检、曲线和缓动、接口目录和转写表），台式机上约 90 秒。合并前跑完整的 `python tools/run_all.py`，包括逐像素渲染对照。

| 测试 | 内容 | 结果 |
|---|---|---|
| `tests/core` | 重建三帧私有参考画面（没有数据就跳过） | 和移植帧逐像素相同 |
| `tests/halftone` | 重建两帧私有参考画面（没有数据就跳过） | 误差 0.0011 |
| `tests/stretch` | 重建三帧私有参考画面（没有数据就跳过） | 逐像素相同 |
| `tests/stretchfx` | 合成图逐像素检查、矩形重叠、关键帧读回、存档重开 | 通过（Windows 和 Mac） |
| `tests/blur` | σ 0.55–49 共 21 项 | 全部在容差内，49 测得 49.006 |
| `tests/text` | 四种文字、改字刷新、引擎切换 | 通过，改动外 0 像素变化 |
| `tests/platform` | 渐变、图片、正片叠底、带模糊的中文、英文、硬切合在一个场景 | 通过：字色误差 0，模糊 σ 2.018，硬切精确，刷新后层级和关键帧不丢 |
| `tests/groups` | 组透明度、组模糊、组叠加、组移动、四种轨道蒙版、σ 动画 | 34 项通过；σ 4.78→7.40 每帧偏差不到 0.4% |
| `tests/fx` | 8 种调色 × 65536 色（含半透明）、顺序、调色排在模糊后面、组效果、关键帧、文字和序列层、刷新和存档重开、用户登记效果 | 162 项通过；对 W3C 公式最大差 0.74 色阶 |
| `tests/readback` | 各类图层、文字、组加效果、蒙版运算、轨道蒙版、锚点缓动、视差、序列、带关键帧的效果参数；缓动读回；存档重开 | 43 项通过；重开后读出完全一样 |
| `tests/fx_light` | 投影（整数和小数偏移）、外发光、色差、关键帧、顺序、组、存档重开 | 通过；平移 ≤ 0.5 色阶，高斯部分 ≤ 1.64 |
| `tests/grain` | 13 组 feTurbulence 参数对 librsvg、图层对 numpy、换种子、效果栈、蒙版、组、存档重开 | 50 项通过；sRGB 平均差 0.26–0.34 色阶 |
| `tests/shape` | 径向渐变 13 种对 numpy；路径（曲线、圆弧、相对命令、奇偶和非零、端点和拐角、画线进度）对 librsvg 和 16×16 超采样；关键帧；存档重开 | 85 项通过；内外部 0 误差，边缘平均 0.45–2.1（librsvg 自己 2.1–3.2） |
| `tests/blend_modes` | 17 种混合模式 × 65536 对颜色（含半透明），组混合、旧名 `soft_light`、别名 `plus-lighter`、存档重开 | 通过；正常像素 ≤ 0.79 色阶，color-dodge/burn 的病态像素单独报告 |
| `tests/pixelate` | 格子 1、4、5、16、7×3、37×23 等，边缘残格、组、和模糊的先后、和混合模式叠加 | 48 项通过；最大差 0.91 色阶 |
| `tests/mask` | 16 种蒙版 × 4 帧 | 硬边差不超过 1 色阶，羽化边不超过 2 |
| `tests/mask_ops` | 蒙版加、减、交、差，顺序、第一个蒙版是减、跟随图层、关键帧 | 23 项通过；对 numpy 公式最大差 1 色阶 |
| `tests/anim` | 缩放旋转四角、12 条缓动曲线 | 四角误差 ≤ 0.43 px；曲线误差 ≤ 0.007% |
| `tests/parallax` | 4 种深度系数、平移加推近加缓动、和自身动画及分组叠加 | 37 项通过；几何误差 0.00024 px，渲染角点 ≤ 0.65 px |
| `tests/sequence` | 各种播放方式、存档重开、真实序列当蒙版 | 逐像素正确；真实序列最大差 0.6 色阶 |
| `tests/pingpong` | 来回播：帧号表、起始帧和偏移、空缺、单帧、序列当透明度 | 19 项通过，逐像素正确 |
| `tests/marks` | 圆环、虚线、直线、点阵、刻度、扫入、抗锯齿、按帧表、显隐 | 32 项通过；圆环拟合误差 ≤ 0.02 px |
| `tests/text2` | 墨迹对齐、按帧换内容、打字机、存档重开 | 通过；对齐误差 ≤ 0.023 px，换内容和打字机逐像素正确 |
| `tests/platform_api` | 着色器图层（加效果、蒙版、组、混合、关键帧）、像素坐标、数据表贴图存档往返和合成器读取、精确查表对 mip 问题 | 75 项通过；着色器图层对 numpy ≤ 0.93 色阶，数据表存档逐位不变 |
| `tests/bars_color` | 1200 根各自颜色的条、和单色写法一致、透明度关键帧、组、模糊 | 通过；对 numpy 差 0 |
| `tests/clear_keys` | 十几种关键帧逐个清除、其他不受影响、存档重开 | 通过 |
| `tests/interop` | 旋转和分组任意顺序、整组旋转缩放、文字刷新、序列加蒙版加旋转、组加蒙版加 σ 动画 | 59 项通过 |
| `tests/core_helpers` | `write_png` 往返、`image_layer(array=)`、CSS 颜色写法（148 个颜色名、`hsl()`、坏输入）、`object-fit` 5 种 × `object-position` | 64 项通过；PNG 往返逐位相同，fit 68 种组合内部 ≤ 1.46 色阶 |
| `tests/keys_api` | 每个 `key_*` 新旧写法一致、`curve=` 写出的缓动对 CSS 公式、默认硬切、读回缓动、`key_offset` 对 `key_position` 渲染 | 100 项通过 |
| `tests/fx_more` | 色阶、渐变映射、双色调、阈值、色调分离、暗角、置换、颜色矩阵、分量传递、外发光阈值、颜色解析，对 numpy；材质里、合成器里、组上 | 新加，数字见 `docs/reference/effects_2d/fx.md` |
| `tests/bake` | 烘焙阶段：用户登记的效果对 numpy、关键帧参数、按帧号变化、缓存命中和失效、前后接别的效果、`bake_layer`、存档重开；Kuwahara 移植例子 | 68 项通过 |
| `tests/readback_diff` | `diff` 找出手调过的值（数值、缓动、关键帧增删、图层增删）、相同场景无差别、`to_script` 往返、做不到的部分标 TODO | 55 项通过 |
| `tests/check` | PNG 读取、取色容差、包围盒、质心、边缘定位、`diff`、对比图版式、缓动轨迹对公式、`Report` 退出码；一次真实渲染 | 88 项通过；抗锯齿矩形定位误差 < 0.01 px |
| `tests/catalog` | 每个公开函数都列出、签名等于 `inspect.signature`、没有私有名、文档路径存在 | 179 项通过 |
| `tests/easing` | 对真的 remotion 4.0.547（node 导出参考值）：52 种缓动、568 种 `interpolate`、56 种 `spring`、`measureSpring`、`interpolateColors`；写成关键帧后渲染 | 通过；缓动最大差 2.2e-16，`spring` 3.6e-15，颜色字符串完全一致；渲染 ≤ 0.42 色阶 |
| `tests/video` | H.264 颜色、起始帧、偏移、停住、循环、隐藏、来回播、变速、`fps_mode='time'`、蒙版、轨道蒙版、`fit`、ProRes 4444 透明、存档重开 | 33 项通过；每帧取对，颜色 ≤ 2 码值 |
| `tests/audio` | 起音检测（干净、加噪声、立体声、持续音上）、`key_on_beats` 各模式、声音条、混音、`mux` 出 MP4 和声音偏移 | 32 项通过；帧号全对，起音误差 0.06–0.07 ms，MP4 读回 ≤ 0.1 ms |
| `tests/glsl` | three.js 渐变、带 `time` 的动画、贴图查表、ShaderToy、按帧 uniform、缓存、编译报错行号、混合加蒙版、存档重开 | 49 项通过；对 numpy ≤ 0.49 色阶，贴图采样 ≤ 1.44 |
| `tests/gltf` | 手写 glTF 和真实 three.js `GLTFExporter` 导出：静止和动画四边形、fps、文件相机、裁切、半透明、重建不重渲、存档重开 | 41 项通过；包围盒精确，IoU ≥ 0.9999 |
| `tests/layer3d` | 透视相机与推拉变焦、按帧缓存、体积云、玻璃、水面和受光图片 | 通过（Windows 和 Mac）；水面覆盖 100%，波纹对比 8.6 / 255；受光图片近远亮度差约 180 / 255 |
| `tests/svg` | SVG 渐变、`<use>`/`<symbol>`、`<clipPath>`、闭合路径描边，对 numpy | 49 项通过 |
| `tests/text_glyphs` | 逐字拆层、逐字错开关键帧、描边、`paint_order`、存档重开 | 42 项通过；重开后逐像素相同 |
| `tests/anim_more` | 错开、抖动、循环、沿路径走、斜切，对解析公式和渲染 | 92 项通过；解析对 Blender ≤ 0.0002 px，渲染质心 ≤ 0.61 px |
| `tests/comp` | 预合成（偏移、变速、循环、停住、嵌套）、首尾接排、调整图层、透明度关键帧、存档重开 | 72 项通过；≤ 1 色阶 |
| `tests/particles` | 发射、速度、重力、阻力、湍流、寿命曲线、种子复现、存档重开 | 108 项通过；求值对公式 0 px，像素对求值 ≤ 0.82 |
| `tests/dash_morph` | 虚线 16 种（端点、拐角、偏移、pathLength、裁剪）、关键帧、SVG 读入；膨胀腐蚀 15 种 | 58 项通过；内部 0 误差（拐角断口除外） |
| `tests/wipes` | 六种转场、关键帧、组、存档重开不导入模块 | 131 项通过；≤ 0.62 码值 |
| `tests/motionfx` | 方向模糊、径向模糊、运动模糊、存档重开 | 85 项通过 |
| `tests/distortfx` | 四角定位、波形四种、凸出、光学补偿、镜头畸变、湍流置换、关键帧 | 96 项通过；≤ 0.63 码值，相似度 ≥ 98.9 |
| `tests/lookfx` | 发光、色相饱和度、曲线、胶片颗粒 | 113 项通过；≤ 1.92 码值，颗粒标准差误差 0.36% |
| `tests/plugins` | 插件说明、登记效果和图层、记下归属、存档重开自动重载、缺插件报错 | 65 项通过 |
| `tests/readback_more` | F-curve 修改器、沿路径约束、斜切、NLA、调整图层不导入重开、diff、粒子友好名和自动重烘 | 24 项通过 |
| `tests/similarity` | 相似度刻度（颗粒、错位、模糊、缺字、颜色错）、对齐、热力图、最差块位置 | 26 项通过 |
| `tests/translate` | 模糊查找、来源词、别名、分步时序、筛选、命令行 | 53 项通过 |
| `tests/gradefx` | 色彩平衡、Lumetri、调色器、色相曲线、USM、Halation 对 numpy；关键帧；存档重开 | 30 项通过；≤ 1.07 码值 |
| `tests/genfx` | 四色渐变对 numpy、细胞图案、杂色标准差、光线方向、镜头光晕、关键帧、存档重开 | 29 项通过；渐变 ≤ 0.62 码值 |
| `tests/stylefx` | 九种风格化效果对 numpy 或按性质查、关键帧、存档重开 | 27 项通过；≤ 0.65 码值，扭曲取样 ≤ 0.62 px |
| `tests/pathops` | 偏移路径、圆角、锯齿、摆动路径的几何和渲染面积；`loopIn`、`shake`、`parent`；存档重开 | 47 项通过；面积差 ≤ 0.02%，父子位置 ≤ 1.5e-5 px |
| `tests/curves` | 24 种 Penner 曲线对 easings.net 公式、AE `ae_ease` 手柄、10 种动效预设、原生缓动对 Blender 自己的求值；`preview_png` 不进 Blender；存档重开后手柄和参数还在 | 13 项通过；原生缓动对 Blender 最大差 9.2e-7 |
| `tests/dissolvefx` | 纹理溶解的阈值、锐度、边色和扰动关键帧；`describe` 读回、存档重开逐帧一致、`to_script` 重建效果栈 | 49 项通过；重开后逐帧完全一致 |
| `tests/review` | 自审 M1–M9 在合成素材上的判定；门禁状态、豁免上限、返修账本与升级；`subjects` 分层星和漏天空合成用例；两轮盲审对账；完整 `review()` 路径；120 帧 4K 内存；有私有复刻数据时再做回测（含 F0042） | 通过；私有回测缺数据时报 SKIP |
| `tests/translate_data` | 244 条转写记录的格式、参数、路线、接口和文档同步 | 43 项通过 |

运行（任意目录，任意系统 Python）：

```
python tools/run.py tests/<模块>/run.py          # 跑一个；日志默认写到脚本旁边的同名 .log（这里是 run.log），--log 可改
python tools/run_all.py                          # 跑全部 62 个套件，出汇总表；--only a,b / --skip c,d / --list / --fail-fast
python tools/run.py my_scene.py -- 参数           # 自己的脚本也这样跑
```

`run.py` 按 `BLENDER` 环境变量、PATH、常见安装位置的顺序找 Blender，用 `-b --factory-startup` 启动，并把包的上一级目录设成 `BL_LAB_ROOT`。`run_all.py` 可以在每个测试前先跑一个检查命令（`BLENDER2DKITS_PRE_RENDER_HOOK`，退出码 0 才开跑，否则等一会再查），给和别的程序共用 GPU 的机器用；没设这个变量时一般不跑钩子（只有机器上装了一个可选的 GPU 路由命令时才默认用它，见 `tools/run_all.py`）；设成空串或 `none`、或传 `--no-hook` 就关掉。缺数据或字体的测试会报 SKIP，不算失败。


## 已知限制

- 原生文字在这条管线里边缘有锯齿，因为渲染设置是 1 次采样、过滤 0。成品文字用贴图引擎。
- 组里用了特殊叠加模式的层只和组内内容叠，看不到组下面的画面。
- 组做了不等比缩放时，组里旋转过的层会被拉斜，组的缩放尽量保持等比。
- σ 动画只能横竖同值。
- 文件名不按编号的序列，一组最多 12 张（Eevee 贴图数量上限）。
- 椭圆蒙版的边缘距离是近似算法，正圆才精确。
- 多边形层抗锯齿的角上像素差约 50 色阶；点阵和刻度烘成图后形状不能再改，铺满全屏约 25 MB。
- 刻度的扫入窗口是一个框，扫入时要同时键左右两边（`Win X0`、`Win X1`）。
- 按帧换内容和打字机只支持贴图引擎；打字机不支持曲线文字。
- 贴图文字依赖 sharp，要自己装（见 `docs/install.md`），默认找 `~/.blender2dkits/node_modules/sharp`，各台机器用同一版本（0.34.5）。找不到时会报错，提示设置 `BLENDER2DKITS_SHARP` 或 `SHARP_MODULE`。
- blender2dkits 不带字体：用机器上装好的字体，缺的由用户自己补，也可以用 `BLENDER2DKITS_FONT_DIRS` 借用别的软件的字体文件夹。
- Mac 上：把仓库和场景数据拷过去（字体不随仓库走，要另装），用 `python3 tools/run.py <脚本>` 跑。字体齐全时，文字像素和 Windows 一致（实测最多差 4 色阶）；缩小显示的图片因为 GPU 不同，边缘最多差 17 色阶。
- 所选字体里没有的字，会用机器上的替补字体，两台机器装的字体不同时结果可能不同。
- 模糊的校正表只在 Blender 5.3.0 上测过，升级后要重跑 `tests/blur`。
- 每个非正常叠加或带模糊的图层会单独占一个渲染层，这类图层多了渲染会变慢。

## 仓库说明

许可证：GPL-3.0-or-later，见 [LICENSE](../LICENSE)。安装（Blender、Node 和 sharp、字体）见 [docs/install.md](install.md)。移植开源插件效果见 [docs/reference/authoring/porting.md](reference/authoring/porting.md)。Remotion 写法对照表见 [docs/reference/authoring/remotion.md](reference/authoring/remotion.md)。

本仓库只含 blender2dkits 本身。测试用 `tools/run.py` 启动，放在哪个目录都行。部分测试要读仓库外的移植数据、字体和素材（比如 `tests/core` 重建移植帧，`tests/easing` 要本机装有 remotion 包来出参考值），这些不在仓库里；缺的时候多数测试报 SKIP。测试渲出的图在 `tests/*/out/`，日志 `*.log`，都已忽略。

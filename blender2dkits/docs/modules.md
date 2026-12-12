# 按用途找文件

[源码目录](../src/README.md)按任务划分。下表使用模块短名，完整路径可在源码目录查看。

- 知道要做什么效果、不知道函数名：看 [技术速查](quick-reference.md) 第 4 节「能力地图」。
- 知道文件、要查函数签名：看 [docs/API.md](API.md)（`catalog.py` 自动生成）。
- 主包加了新文件，在这页对应的组里补一行。`tests/catalog` 会查有没有漏。

## 自己写算法，或复用社区插件

- `compute.py` 在普通 Python 里用 NumPy [试算一帧](reference/procedural/compute.md)。`primitives.py` 提供公共数学、颜色和节点辅助函数。
- `contracts.py` 定义包身份、内容摘要和跨进程数据。`manifest.py` 只读解析声明。`discovery.py` 组合接口索引和可用插件。
- `env.py` 管理[本机插件目录与配置](reference/extensions/environment.md)。[命令行](cli.md)提供打包、安装、检索、授权和卸载。
- `run_record.py` 归档[单次运行](reference/rendering/run_record.md)，`lockfile.py` 记录工程依赖和内容摘要。

## 检查会不会拦你

- 只有一项检查会自己跑：`core.render` 出片前的关键帧检查（`keyframe_check.pre_render`）。
  - 默认只打印提示，照样渲染。
  - 只看这次要渲的那段帧。
  - `BLENDER2DKITS_KEYFRAME_CHECK=strict` 才拦渲染，`off` 关掉。
- 其余检查都要自己调用。写简单测试、试做东西时，不用管它们。

## 名字容易混的

| 看着像 | 区别 |
|---|---|
| `anim`、`shared_motion`、`curves`、`easing` | `anim` 给单个图层打关键帧；`shared_motion` 让很多层跟着同一股运动走；`curves` 管 `curve=` 能填哪些曲线、怎么画出来看；`easing` 是从 Remotion 搬来的缓动和弹簧公式 |
| `motionfx`、`shared_motion` | `motionfx` 是运动模糊、抽帧这类视觉效果，不负责让东西动 |
| `check`、`keyframe_check`、`review/` | `check` 查渲出来的像素；`keyframe_check` 不渲染，直接读关键帧曲线；`review/` 是复刻时拿成片和原片比 |
| `review/motion.py`、`shared_motion.py` | 前者是复刻审查里测整帧运动的，两者无关 |
| `fx`、`distortfx`、`gradefx` 等 `*fx` | `fx` 是每个图层的效果栈；各个 `*fx` 文件是一类类现成效果，加到图层上时写成 `fx.效果名`（例如 `fx.ae_glow`） |

## 1. 搭画面：场景、图层、形状、文字

| 文件 | 干什么 |
|---|---|
| `core.py` | 建场景、纯色和渐变和图片图层、分组、轨道蒙版、关键帧、渲染出图。几乎每个脚本都从它开始 |
| `shape.py` | 矢量形状：SVG 路径（填充、描边、虚线）、CSS 径向渐变 |
| `text.py` | 可编辑的文字图层，逐字、逐词、逐行动画，文字描边 |
| `mask.py` | 图层上的蒙版：矩形、椭圆、渐变、多边形、图片等，可以加减交差 |
| `comp.py` | 合成结构：调整图层、剪贴到下层、带自己时间轴的预合成 |
| `layout.py` | 平面版式部件：模块网格、技术边框、括号、标尺、条码、标注线 |
| `pathops.py` | AE 形状层的路径操作：偏移路径、圆角、锯齿、摆动路径 |

## 2. 让东西动

| 文件 | 干什么 |
|---|---|
| `anim.py` | 在 core 的关键帧上加锚点缩放、旋转、位移和 CSS 缓动；错开、抖动、循环、沿路径走；多层视差 |
| `curves.py` | 曲线预设库（`curve='pop'` 这类）、AE 式时间手柄、把曲线画成预览图 |
| `easing.py` | 缓动和弹簧的公式，逐行照搬 Remotion，可以逐帧写成关键帧 |
| `shared_motion.py` | 一股运动带多层：各层按系数走（系数可为负），关键帧和切点两侧速度连续，3D 相机也能跟同一条 |
| `framing.py` | 一张平面大图上的移焦推拉：在几个构图之间走，中间留阅读停顿 |

## 3. 2D 图像特效

| 文件 | 干什么 |
|---|---|
| `fx.py` | 每个图层的效果栈和 CSS 颜色滤镜；下面这些 `*fx` 文件里的效果都挂在它上面 |
| `blur.py` | 高斯模糊（σ 按画面像素算），清晰和模糊混合 |
| `motionfx.py` | 方向模糊、旋转和缩放模糊、图层运动模糊、抽帧 |
| `distortfx.py` | 扭曲：湍流置换、四角定位、镜头畸变、波形、凸出 |
| `genfx.py` | 生成：四色渐变、细胞图案、杂色、光线、镜头光晕 |
| `gradefx.py` | 调色：色彩平衡、Lumetri、色相曲线、锐化、Halation |
| `lookfx.py` | 质感：AE 式发光、色相饱和度、分形噪波、胶片颗粒 |
| `stylefx.py` | 风格化和抠像：查找边缘、毛边、收缩扩展、斜面、内阴影、镜头模糊、移轴 |
| `wipes.py` | 转场划像：线性、径向、百叶窗、光圈、块溶解、渐变擦除 |
| `dissolvefx.py` | 按纹理阈值溶解：烧纸、水墨消散 |
| [`canvas.py`](reference/composition/canvas.md) | 在 NumPy 画布上画刻度、描线、叠色，输出透明图层或遮罩 |
| `tracefx.py` | 硫酸纸与墨迹的旧入口。六种效果由[独立插件](channels.md)提供 |
| `stretch.py` | 像素拉伸拖尾，按行或按带撕裂 |
| `halftone.py` | 网点 |
| `grain.py` | 颗粒和噪声（SVG feTurbulence） |
| `particles.py` | 粒子：火花、灰尘、碎片、彩纸 |
| `bake.py` | 用 NumPy 写的逐帧算法当效果用：逐帧算、存缓存、在场景里直接显示 |
| `forge.py` | 用现有效果拼出自己的效果，只在本项目里用 |
| `plugins.py` | 第三方效果包，存档后重开自动加载 |
| `kits/` | 五个旧风格模块的导入入口，指向[受管频道插件](channels.md)。开发仓另保留旧版作回归对照 |
| `packs/` | 开发仓的外部手法试点。用户从 2D 动效频道获取动态版式插件 |

## 4. 素材进来：视频、图片序列、声音、3D、着色器

| 文件 | 干什么 |
|---|---|
| `video.py` | 视频文件当图层：起点、偏移、停住、变速 |
| `sequence.py` | 图片序列当图层，也能当蒙版：偏移、停住、循环、来回播 |
| `audio.py` | 声音：找节拍、在节拍上打关键帧、混音、合成带声音的 mp4 |
| `layer3d.py` | 在 Blender 里搭透视 3D 场景，渲成普通的 2D 序列图层（水面、玻璃、体积云、推拉变焦） |
| `dim.py` | 同一条轮廓出 2D 和 3D 两种形态，静止时投影重合，用来做 2D 和 3D 之间的切换 |
| `gltf.py` | three.js 导出的 glTF 场景当图层 |
| `glsl.py` | GLSL 着色器当图层（three.js ShaderMaterial、Shadertoy） |

## 5. 从别的软件搬过来

| 文件 | 干什么 |
|---|---|
| `translate.py` | 查 AE、Fusion、达芬奇里的某个效果在 Blender 里怎么做 |
| `translate_data.py` | `translate` 用的对照表本身，是数据，不用直接调 |
| `techniques.py` | 把手法库和一个镜头的时间线整理成规划记录（JSON） |
| `workflows/oneshot_cutin/` | 可选的 OneShot 切入流程：镜头规划、选帧、开工前检查 |

Remotion 的缓动和弹簧在第 2 组的 `easing.py`。

## 6. 检查和读回

| 文件 | 干什么 |
|---|---|
| `readback.py` | 把场景读回成数据和表格：有哪些图层、效果、蒙版、关键帧。改别人的场景之前先看它 |
| `check.py` | 检查渲出来的图和视频：某点颜色、区域平均色、外框位置、和参考帧的差、逐帧位置和速度 |
| `report.py` | 轻量检查结果与报告。关键帧分析与像素检查共用同一套返回类型 |
| `keyframe_check.py` | 不渲染，直接读场景里的关键帧曲线，查刹停再起步、多余的关键帧、该动没动 |
| `review/` | 复刻用的审查包：成片和原片逐帧对比，出并排图和盲审包 |
| `catalog.py` | 自动列出全部公开函数和签名，`docs/API.md` 就是它生成的 |

## 7. 出片和测试

| 文件 | 干什么 |
|---|---|
| `tools/farm.py` | 正式出片：`python tools/farm.py run 脚本.py`，按本机自测结果决定开几个进程；第一次用先跑 `selftest` |
| `tools/run.py` | 在后台启动 Blender 跑一个脚本，只给测试和开发用 |
| `tools/run_all.py` | 跑单测；`--only 组名` 只跑改到的几组 |
| `tools/review.py`、`tools/review_env.py` | 启动 `review/` 的命令行，准备它要的 Python 环境 |
| `devices.py` | 选渲染设备，场景和 `farm` 共用 |

## 内部文件，不用直接调

| 文件 | 干什么 |
|---|---|
| `__init__.py` | 包入口 |
| `_compat.py` | Blender 各版本的接口差异都集中在这里，升级 Blender 只改这一个文件 |
| `_render_jobs.py` | 渲染进程和调度器之间传任务用的文件格式 |
| `tools/_*.py`、`tools/hw.py` | `farm` 自测、测速、读硬件用 |

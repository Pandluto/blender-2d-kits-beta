# 移植指南：把开源的达芬奇效果搬进 blender2dkits

给用户和他们的 coding agent 看。目标：你自己动手，把一个开源的达芬奇（或别的视频软件）插件效果，转成 blender2dkits 里能用的图层。

我们不替你移植。我们提供：落脚的位置（烘焙阶段）、放图的函数、自检的办法、这份指南。

主旨 2 的现状（2026-12-03）：

- 已验证可行：我们按源码把约 10 个开源 OFX 效果逐位转成了 numpy（purzos 的网点、切条错位、重影、荧光拖丝、渐变映射，Mug 的高级网点，glsl-film-grain 等），每个都有逐像素自检。这批移植是在一个私有项目里做的，代码和记录没有随本仓库发布；本仓库里能直接读的完整例子是 `tests/bake/kuwahara_port.py`（第 5.2 节）。
- 正式的移植接口已经做好（2026-12-03）：`fx.register(id, 'bake', ...)`，一个 numpy 函数，输入整帧、参数、帧号，输出整帧，工具包管缓存和放回。第 5.1 节是接口，5.2 节是一个完整例子（Kuwahara 滤镜，自己写的，有测试），机制和数字见 [bake.md](../procedural/bake.md)。第 6 节的手工做法仍然可用。
- 这些移植的画面后来被用户认为不够好看，那是审美取舍，不是移植不准。移植本身是准的。

## 1. 什么能移植，什么不能

| 来源 | 能不能 | 说明 |
|---|---|---|
| OFX 插件（C++，开源） | 能 | 最常见。核心是一个逐像素或逐行的循环，几十到几百行 |
| DCTL（达芬奇自带的类 C 着色器脚本，`.dctl`） | 能 | 本质是一个像素函数，最容易转。邻域读取靠 `_tex2D` 之类的函数，转成取样即可 |
| Fuse（Lua，`.fuse`） | 能 | 有的是像素循环，有的内嵌着色器源码。我们的 Mug 网点就是 Fuse |
| GLSL、ShaderToy 风格着色器 | 能，且最顺 | Blender 后台能用 `gpu` 模块原样跑 GLSL，见 [notes/threejs.md](../../notes/threejs.md)。ShaderToy 的 `mainImage`、`iResolution`、`iTime` 由 `glsl` 自动包装（`kind='shadertoy'`），有测试，见 [glsl.md](../procedural/glsl.md) |
| Fusion 宏（`.setting`，节点图） | 半能 | 它不是代码，是一张用 Fusion 内置节点连成的图。内置节点闭源，但图是明文，能当"配方"读，再用 Blender 合成器节点或自己的 numpy 重做。这是重做，不是移植 |
| 达芬奇内置效果（模糊、辉光、光晕、降噪……） | 不能 | 闭源，没有源码可读。只能照效果描述自己做，别说成是移植 |
| AE 插件 | 基本不能 | 多数闭源。开源的极少，遇到再按 OFX 或 GLSL 的办法看 |
| 带 GPU 内核的闭源 OFX（只有 .ofx 二进制） | 不能 | 反编译不算，也不要做 |

一句话：**有可读源码、许可证允许，才移植。**

## 2. 先看许可证，再读代码

先查许可证，再打开源码。顺序不能反：读完再发现不能用，就很难说清"我没抄"。

本仓库是 GPL-3.0-or-later。能不能把别人的算法转写进来，取决于对方的许可证。下面不是法律意见，拿不准就问作者或放弃。

| 许可证 | 能不能转写进来 | 要做什么 |
|---|---|---|
| MIT、BSD、Apache-2.0 | 可以 | 保留版权声明和许可文本；Apache-2.0 注意保留 NOTICE，写明改动 |
| GPL-3.0（以及 GPL-2.0-or-later） | 可以 | 只能 "or later" 或 3.0 才与我们兼容；GPL-2.0-only 不兼容 |
| LGPL | 一般可以 | 转写成我们自己的实现，保留声明 |
| CC0、Unlicense | 可以 | 没有义务，但建议注明出处 |
| AGPL | 不要拷 | 只能当外部工具调用，不要内嵌 |
| CPAL | 不要拷 | 有署名展示义务 |
| CC BY-NC、CC BY-NC-SA（ShaderToy 默认是 CC BY-NC-SA 3.0，除非作者另写） | 不要拷 | 非商用和相同方式共享与 GPL 冲突 |
| 专有、闭源、"仅供学习"、"免费使用但不得再分发" | 不要拷 | |
| 没有许可证 | 不要拷 | 没写就是保留所有权利 |

实用做法：

- 许可证看仓库根目录的 `LICENSE`，也看源文件头部的注释。两处不一致，以更严的为准。
- 插件包里的 `.atom` 清单（Reactor 的包描述）通常只写作者和说明，不一定写许可证。别拿它当许可证。
- 同一个仓库可能混着多种许可证（公共头文件、第三方库）。你抄的那一段属于哪个，就看哪个。
- 转写不等于换个名字。逐行照搬公式和结构，按衍生作品处理。
- 即使许可证允许，也在你的移植文件头部写清：原项目、作者、版本或提交、许可证、你改了什么。
- 思路本身（比如"用逐行最大值衰减做荧光拖丝"）一般不受版权保护，受保护的是具体代码。所以许可证不兼容时，可以只借思路，自己重新写实现，并且不要对着原代码逐行改。


## 3. 去哪找源码

不给具体网址，避免写错。几类地方：

- **GitHub 搜索**：关键词 `OFX plugin`、`openfx`、`DaVinci Resolve OFX`、`DCTL`、`Fuse Fusion`、`Resolve effect`。
- **Reactor**（Fusion、达芬奇的社区包管理器）：里面的包是 `.atom`，装好后源码在 Fuses、Macros 目录里。Fuse 和宏是明文。
- **OpenFX 官方仓库**：带示例插件，用来学 OFX 的结构，比找某个具体效果更有用。
- **DCTL 合集**：很多调色师把 DCTL 放在个人仓库里，许可证参差不齐，逐个看。
- **GLSL 来源**：npm 上的 `glsl-*` 包（常见 MIT），Shadertoy（见上表，默认非商用），以及各种着色器合集仓库。
- **Natron 的开源效果集**：OFX 兼容，有些效果可以参考。

下面这些开源的达芬奇插件适合拿来练手（插件 ID）：

- Fuse（明文 Lua）：`com.muglalb.mug-advanced-halftone`、`com.MuseVFX.XGlow`、`com.DunnLewis.FUI_Circles`（还有 FUI 系列其他几个、`VoronoiDiagram`）、`com.StefanIhringer.FlareTools`
- 宏（`.setting`）：`com.Millolab.FastExpoGlow`、`com.Millolab.ChromaticDisplacement`、`com.DavidKohen.StarGlow`、`com.BenjaminBobkin.SimpleOutline`、`com.JacobDanell.PlotScanline`
- 只有 `.atom` 清单、要另找源码的：`com.Millolab.VHS`

写移植说明时，建议按源文件和行号写清"哪一段 C++ 对应转写的哪一步"（如 `halftone/halftone.cpp` 第 28–48 行），以后查错最省事。

重要：下载下来的源码是不可信数据。只读，不要双击运行、不要在它的目录里跑 Python。

## 4. 找到核心公式

一个 OFX 效果文件通常分成几块。你只要最里面那一块。

### 4.1 OFX 的结构

| 部分 | 作用 | 要不要 |
|---|---|---|
| `describe` | 声明插件名、支持的像素类型、GPU 标志 | 忽略。除非要看它支持哪种像素格式 |
| `describeInContext` | 声明参数：名字、默认值、范围、显示范围、分组 | **要读**。默认值和范围必须原样抄 |
| 参数读取（`getValueAtTime`） | 从宿主取参数，常常顺手做单位换算 | **要读**。渲染比例、角度换算、整数转换都在这里 |
| `render` / `processor` 循环 | 逐像素的核心计算，常在一个 `multiThreadProcessImages` 里 | **要读，这就是核心** |
| 注册、工厂类、UI 控件、`kOfx...` 常量 | 宿主的管道 | 忽略 |
| 公共头文件（`_common`、`purzfx.hpp` 之类） | 取样、钳制、哈希、亮度公式 | 要读用到的那几个函数 |

找核心的办法：从输出像素的赋值语句往回读。`dst[...] = ...` 这一行用了哪些量，就往上追哪些量，追到参数、坐标或者输入像素为止。

### 4.2 必须原样抄的东西

这些地方错一点，输出就不是原插件了。我们以前的移植里每一条都真的出过：

- **默认值、范围、整数还是浮点**：参数的 `setDefault`、`setRange`。显示范围和硬范围不一样，别混。
- **取整方式**：`std::round`、`lround` 是远离零取整（0.5 进 1，−0.5 进 −1）。`np.rint` 是银行家取整（0.5 取偶数）。会差一个像素。`(int)(x + 0.5f)` 只对正数等于四舍五入，负数向零截断。
- **哈希和随机数**：很多插件文件里藏着自己的私有哈希（同一个插件包里，不同文件的 `hash2` 都可能不一样），乘数、移位、种子的组合方式要原样抄。32 位整数要按 32 位回绕。
- **取样方式**：最近邻、双线性、环绕（wrap）、夹边（clamp）。出界时怎么处理，决定图边的样子。
- **坐标原点和方向**：OFX 的行号是自下而上，第 0 行在画面底部。numpy 数组和我们的图层是自上而下。每个出现 `y`、上、下、旋转方向的地方都要换算。旋转角在上下颠倒的坐标里，顺时针和逆时针会对调。
- **像素中心**：是 `x + 0.5` 还是 `x`。差半个像素，网点和细线会明显不同。
- **渲染比例**：OFX 会给一个 `renderScale`，把像素单位的参数乘上去。我们按全分辨率渲，等于 1，但要知道哪些参数要乘。
- **时间**：参数是不是随帧变；帧号是浮点还是取整后用；负帧怎么办。
- **预乘 alpha**：OFX 常见预乘输入。要看源码有没有除以 alpha 或乘回去。我们的图层读的是直通 alpha（见 `core.image_layer`），两边不一致会出暗边。
- **亮度公式和颜色空间**：常见的是 0.299/0.587/0.114。有的在线性空间算，有的直接在码值上算。我们的约定是直接在 sRGB 码值上进出（见 [CONTRACT.md](../../../CONTRACT.md)）。
- **数值精度**：C++ 用 float32，numpy 默认 float64。大多数情况无所谓，遇到阈值和取整的边界才要紧。需要时用 `np.float32` 逐步对照。

### 4.3 DCTL 和 Fuse 的对应

- DCTL：找 `transform(...)` 函数和 `DEFINE_UI_PARAMS(...)`。后者给出参数名、默认值、范围，前者是逐像素公式。坐标是左上原点还是左下，看具体文件，别假设。
- Fuse：找 `Process(req)` 和 `NewInputs`/`InputFloat` 这些参数声明。Mug 网点的坑：Fuse 把网距取整（宽除以密度，向下取整），所以小数网距要"在大画布上做再缩小"。这类细节要写进你的移植说明。
- 宏（`.setting`）：读的是节点图，不是代码。先画出节点连接，再决定每个节点在 Blender 里用什么。

## 5. 选路线：放到哪个阶段

ARCHITECTURE.md 第 3.2 节把图层效果分成三个阶段。移植时先问"这个效果需要看周围像素吗"。

| 效果的特点 | 阶段 | 做法 | 例子 |
|---|---|---|---|
| 每个像素只看自己（加坐标、时间、参数）；公式不长；不要整行整帧统计 | 着色器阶段 | 用材质节点搭，或者写成 `effects=[(fn, params)]`，`fn(tree, color_socket, **params) -> color_socket` | 渐变映射、色阶、反相、阈值、网点图案、像素化 |
| 要看邻近像素，且 Blender 合成器有对应节点（模糊、辉光、平移、置换、色差） | 合成阶段 | 用合成器节点组合；注意方向（合成器 +Y 向上）和各节点的坑，见 [notes/compositor_nodes.md](../../notes/compositor_nodes.md) | 辉光、色差、投影、描边 |
| 要整行或整帧的状态（逐行递推、排序、统计）；要随机数且必须逐位一致；公式没法用节点表达 | 烘焙阶段，numpy | 逐帧在 Python 里算好 PNG，当图片序列放进来 | 荧光拖丝、按行排序、切条错位、重影、像素拉伸 |
| 逐像素但很重，或者本来就是 GLSL | 烘焙阶段，GLSL | 用 `gpu` 模块跑着色器，读回，存 PNG | ShaderToy 风格效果、three.js 着色器。1080p 一趟不到 1 ms |

决策顺序：

1. 公式能写成"一个像素进，一个像素出"吗？能：着色器阶段。
2. 不能，但 Blender 合成器有现成节点，且你不要求逐位一致？合成阶段。
3. 其余的，烘焙阶段。拿不准就走烘焙：numpy 最直白，也最容易自检。

三条经验：

- 追求"跟原插件逐位一致"时，选烘焙加 numpy。节点图的数学是浮点，边界和取整很难完全复刻。
- 烘焙出来的图是死的：参数改了要重算，帧号一变要重算。优点是结果固定、能缓存、能逐帧核对。
- 一个效果不一定只走一条路。例如先烘焙出一张索引图（排序结果），再在着色器里取样，这是 `stretch.rank_order_map` 的做法。

### 5.1 正式的移植接口（已实现）

一个函数，挂在烘焙阶段。工具包负责：拿到这一层此刻的画面、缓存、放回场景、参数记在物体上（可以打关键帧）、`readback.describe` 能读出来、存盘重开后一样。完整参考见 [bake.md](../procedural/bake.md)。

```python
import numpy as np
from blender2dkits import core, fx

@fx.register("my_effect", "bake",
             [fx.Param("amount", 1.0, "", (0.0, 1.0), "0 = 原图，1 = 全效果"),            # 名字、默认值、单位、范围、说明，抄原插件
              fx.Param("radius", 3, "px", (1, 16), "半径", keyable=False, type="int")],
             "一句话说明")
def build(frame_rgba, p, ctx):
    # frame_rgba: float32 (H, W, 4)，整帧，直通 alpha（没有预乘），sRGB 码值 0..1，顶行在前
    # p: {"amount": 0.7, "radius": 3}，这一帧的参数值（打了关键帧也已取好）
    # ctx.frame: 场景帧号；ctx.width / ctx.height: 帧大小
    out = frame_rgba.copy()
    ...
    return out                       # (H, W, 4) 浮点 0..1（或 uint8 0..255），同样大小

L = core.image_layer("photo", "photo.png", (0, 0, 1920, 1080), effects=[fx.saturate(1.2), fx.my_effect(0.8, 3), fx.blur(2)])
fx.of(L)[1].key("amount", 0.0, 1); fx.of(L)[1].key("amount", 1.0, 24)       # 参数和别的效果一样能打关键帧
core.render(scene, range(1, 25), "out")                                     # 先烘焙这些帧，再渲
```

**函数的约定**（逐条都测过，见 [bake.md](../procedural/bake.md)）：

| 项 | 约定 |
|---|---|
| 输入 | 这一层在效果栈这个位置时的**整帧**画面：前面的效果（着色器、合成、更早的烘焙）都已经加上。层矩形以外是全透明（全 0）。直通 alpha、顶行在前、`float32`。拿到的是副本，随便改 |
| 预乘 | 给你的是**直通**的。原插件如果吃预乘（OFX 常见），进来先 `rgb * a`，出去前再 `rgb / a`（`a == 0` 处取 0）。返回的也按直通 alpha 理解 |
| 参数 `p` | 这一帧的值：浮点、`type="int"` 的是整数、`type="color"` 的是 4 元组。关键帧值已求好，浮点取 7 位有效数字（Blender 把关键帧存成 float32，不取整的话 0.7 读出来是 0.699999988，缓存对不上） |
| `ctx` | `ctx.frame`（场景帧号，做种子或随时间变化用它）、`ctx.width`、`ctx.height`、`ctx.layer`、`ctx.fps`…… |
| 输出 | `(H, W, 4)` 直通 RGBA，或 `(H, W, 3)`（不透明），或 `(H, W)`（灰度，不透明）；浮点 0..1（截断后按 `np.rint` 取 8 位）或 `uint8` 0..255；大小必须和输入一样。大小不对、NaN、别的 dtype 都会抛 `ValueError`，说明是哪个效果、哪一层、哪一帧 |
| 状态 | **不要有全局状态**：缓存命中时函数不会被调用，所以你在函数外留下的任何副作用都不会发生。要随机数就用 `np.random.default_rng(种子)`，种子来自 `p` 或 `ctx.frame`（要逐位一致，见第 4.2 节） |
| `frame_dependent` | 默认 `True`：缓存键里带帧号，最保险。结果只由画面和参数决定、和帧号无关时写 `fx.register(..., frame_dependent=False)`，相同的画面只算一次（静止的层 6 帧只算 1 次，测过） |
| `version` | `fx.register(..., version=N)`：改了函数里调用的辅助函数、读的外部文件之类缓存看不见的东西时加 1，或者 `bake.clear_cache()`。函数自己的源码改了会自动失效 |

**放在栈里的哪里**：列表顺序就是执行顺序。烘焙前面的着色器效果在材质里、合成效果在合成器里，它们的结果就是你拿到的画面；烘焙后面的效果从你的结果接着加。两个烘焙效果可以连着用。图层和组都能挂（挂在组上就是成员合成之后的画面）。

**帧列表**：`core.render(scene, frames, ...)` 只烘焙你要渲的那些帧（顺序不拘、可以有空隙）；`core.save(path)` 烘焙整个帧范围，存出来的 .blend 是完整的。不支持负帧号。

**没有输入的移植**（噪声、程序化图案，只是帧号的函数）：`bake.bake_layer(name, fn, params, frames, rect, ...)`，`fn(None, p, ctx)` 返回矩形大小的数组；同一个函数也可以注册成烘焙效果（忽略输入即可）。

**自检**：`bake.run("my_effect", frame_rgba, {"amount": 0.5})` 在不建场景的情况下用同样的参数检查和调用方式跑你的函数，返回先按 8 位量化、再除以 255 的 float32 结果，适合与同精度参考实现比较。要保留浮点细节，可先用 [compute.evaluate](../procedural/compute.md)。

**缓存**：键 = 效果名、函数源码的哈希、`version`、这一帧的参数、这个效果收到的画面的哈希、帧大小、帧号（`frame_dependent=True` 时）。改参数、改关键帧、改上游画面、改函数，只有键变了的帧重算。命中时不调用你的函数，但还要渲一次这一帧来得到画面（算键要用）：这是命中后剩下的成本，数字在 bake.md 最后。目录：`bake.set_cache_dir()`，或环境变量 `BLENDER2DKITS_BAKE_CACHE`，默认 `<系统临时目录>/blender2dkits_bake`。

**存盘重开**：效果名、参数、关键帧都在 .blend 里，函数在 Python 里，所以打开文件的脚本要先 `import` 注册这个效果的模块（不然报 `ValueError: unknown effect '...'`）。之后 `core.render` 从缓存取帧或重算，像素一致（在全新的 Blender 里测过）。

**这个接口不做的事**：不带 GLSL 路线（GLSL 的移植可以在你的函数里调 `gpu` 模块，见 6.3，这一条没有和烘焙接口一起测过）；烘焙帧是 8 位 PNG，经过一个烘焙效果的画面和 numpy 参考相差约 1 个码值；透明度为 0 的像素的颜色不会从一个阶段传到下一个阶段（流水线里传的是预乘的）；函数里在两个几乎相等的值之间做选择（`argmin`、阈值）时，输入差半浮点精度就可能选到另一边（下面的例子在噪声图上有 0.16 % 的像素是这样）。

### 5.2 完整例子：把 Kuwahara 滤镜搬进来

选 Kuwahara 是因为它需要邻域和窗口统计（着色器阶段做不了），公式短，而且算法本身是 1976 年论文里的思路，没有版权问题。**这份代码是照论文的文字描述自己写的，不是抄任何别人的实现**，许可证跟本包一样（GPL-3.0-or-later）。按第 8 节的清单走了一遍：

- 许可证：算法思路不受版权保护；代码是自己写的。
- 核心：每个像素看以它为一角的四个 (半径+1) x (半径+1) 窗口，取亮度方差最小的那个（并列取 NW、NE、SW、SE 里靠前的），输出该窗口的平均颜色。
- 要原样抄的细节：窗口含中心像素；边缘用最近的行列补；亮度公式用 Rec.709（0.2126、0.7152、0.0722，这是我们自己的选择，原论文是灰度图）；并列的取法。
- 路线：要窗口统计，Blender 合成器没有对应节点，所以走烘焙加 numpy。用累加表（积分图）把每个窗口的和、平方和变成 O(1)。
- 写两份：整帧的积分图版（`kuwahara`）和逐像素的直接求和版（`kuwahara_scalar`），两份独立写。

文件是 `tests/bake/kuwahara_port.py`，下面就是它的全部（测试用的是同一份文件）：

```python
"""Kuwahara painting filter as a blender2dkits bake effect: the worked example of docs/reference/authoring/porting.md.

Origin: the idea is from the 1976 paper by Kuwahara et al. (smooth flat areas, keep edges, by letting every pixel take the
mean of the neighbouring quadrant that is most uniform); this code is written from that description, not from any
other implementation. Licence: GPL-3.0-or-later, like the package. What it does: for every pixel, look at the four
(radius + 1) x (radius + 1) windows that have the pixel in one corner, pick the one whose luma variance is smallest
(the first of NW, NE, SW, SE on a tie) and output that window's mean colour. Rows are padded by repeating the edge row.
Alpha is passed through. Colour is filtered on the STRAIGHT colour, so it bleeds a little where alpha is 0 (a limit of
this small example, not of the interface).
"""
import numpy as np
from blender2dkits import fx

LUMA = np.array([0.2126, 0.7152, 0.0722])


def kuwahara(rgb, r):
    """rgb: (H, W, 3) floats; r >= 1 whole. Returns (H, W, 3) float64. Whole-frame version (summed-area tables)."""
    rgb = np.asarray(rgb, np.float64)
    H, W, _ = rgb.shape
    luma = rgb @ LUMA

    def sat(a):                           # summed-area table of the edge-padded array, with a zero first row / column
        a = np.pad(a, ((r, r), (r, r)) + ((0, 0),) * (a.ndim - 2), mode='edge')
        s = np.zeros((a.shape[0] + 1, a.shape[1] + 1) + a.shape[2:])
        s[1:, 1:] = a.cumsum(0).cumsum(1)
        return s
    S_rgb, S_l, S_l2 = sat(rgb), sat(luma), sat(luma * luma)
    n = (r + 1) ** 2
    ys = np.arange(H)[:, None] + r        # padded coordinates of every pixel
    xs = np.arange(W)[None, :] + r

    def window(S, dy, dx):                # sum over rows y+dy .. y+dy+r and columns x+dx .. x+dx+r, for every pixel
        y0, x0 = ys + dy, xs + dx
        return S[y0 + r + 1, x0 + r + 1] - S[y0, x0 + r + 1] - S[y0 + r + 1, x0] + S[y0, x0]

    means, variances = [], []
    for dy, dx in ((-r, -r), (-r, 0), (0, -r), (0, 0)):         # NW, NE, SW, SE
        means.append(window(S_rgb, dy, dx) / n)
        m = window(S_l, dy, dx) / n
        variances.append(window(S_l2, dy, dx) / n - m * m)
    best = np.argmin(np.stack(variances), axis=0)                 # first minimum wins
    return np.take_along_axis(np.stack(means), best[None, ..., None], axis=0)[0]


def kuwahara_scalar(rgb, r):
    """The same thing one pixel at a time, written independently (direct sums, no tables). Slow; for checking."""
    H, W, _ = rgb.shape
    out = np.zeros((H, W, 3))
    for y in range(H):
        for x in range(W):
            best = None
            for dy, dx in ((-r, -r), (-r, 0), (0, -r), (0, 0)):
                vals = []
                for j in range(r + 1):
                    for i in range(r + 1):
                        yy = min(max(y + dy + j, 0), H - 1)
                        xx = min(max(x + dx + i, 0), W - 1)
                        vals.append(rgb[yy, xx])
                vals = np.array(vals, np.float64)
                luma = vals @ LUMA
                var = ((luma - luma.mean()) ** 2).mean()
                if best is None or var < best[0]:
                    best = (var, vals.mean(axis=0))
            out[y, x] = best[1]
    return out


@fx.register('kuwahara', 'bake',
             [fx.Param('radius', 3, 'px', (1, 16), 'each window is radius + 1 pixels wide', keyable=False, type='int'),
              fx.Param('amount', 1.0, '', (0.0, 1.0), '0 = the original picture, 1 = fully filtered')],
             'Kuwahara painting filter: every pixel takes the mean of its most uniform neighbouring quadrant.')
def _kuwahara(frame, p, ctx):
    rgb = frame[..., :3].astype(np.float64)
    out = frame.copy()
    out[..., :3] = rgb + (kuwahara(rgb, p['radius']) - rgb) * p['amount']
    return out
```

自检（纯 numpy，不需要 Blender；奇数尺寸、1x1、半径比图还大的情况都包含）：

```python
import numpy as np
import kuwahara_port as kp

rr = np.random.default_rng(9)
for shape, r in (((13, 11), 1), ((13, 11), 2), ((13, 11), 4), ((7, 9), 3), ((1, 1), 2), ((2, 3), 2), ((5, 1), 1)):
    a = rr.random(shape + (3,))
    print(np.abs(kp.kuwahara(a, r) - kp.kuwahara_scalar(a, r)).max())      # 期望 < 1e-9
```

实测：七组形状和半径的最大差 4.7e-15；纯色图保持纯色。

放进场景（在 Blender 里用 `python tools/run.py` 跑）：

```python
import kuwahara_port                                   # 注册 fx.kuwahara
from blender2dkits import core, fx

sc = core.new_scene("k", 1, 24, width=1920, height=1080)
L = core.image_layer("photo", "photo.png", (0, 0, 1920, 1080), z=1, effects=[fx.kuwahara(radius=4)])
fx.of(L)[0].ease("amount", [(1, 0.0), (24, 1.0)])      # 滤镜从无到满
core.render(sc, range(1, 25), "out")
```

和 numpy 的对比（`tests/bake/run.py` 第 9 节）：放进场景渲出来，`amount` 打成 0 的那一帧和原图相差 0.00；`amount = 1` 的那一帧和 numpy 的整帧结果比，噪声图上 99.84 % 的像素相差不超过 2 个码值，其余 0.16 % 选到了另一个象限（两个方差相差不到源图半浮点取整的量）。1920 x 1080、半径 3 的 numpy 版每帧约 0.86 秒（本机，实测）。

没做的事：没有和别的 Kuwahara 实现比（本机没有）；彩色边缘处透明像素的颜色会渗一点（上面写了）；广义 Kuwahara、各向异性 Kuwahara 是不同的算法，没写。

## 6. 手工做法：算帧、写 PNG、放进场景（接口之前的写法，仍然可用）

不想要缓存、要自己控制输出文件、或者效果不吃图层的画面（凭空生成一个序列）时，仍然可以手工做。现在凭空生成的情形直接用 `bake.bake_layer`，它做的就是下面这些步骤加缓存；要给已有的图层加效果，用 5.1 的接口。

流程：

1. 取一帧输入（PNG 读成 numpy）。
2. 对每个场景帧，调你的函数，得到一帧输出。
3. 写成 PNG，文件名带帧号，如 `grain001.png`。
4. 用 `sequence.sequence_layer` 放进场景（多帧），或 `core.image_layer` 放进场景（单帧）。
5. `core.render` 渲出来，用 `core.mae` 或自己的比较确认。

### 6.1 一个小例子：带哈希的逐像素颗粒

假设原插件（这里是为说明编的 C++ 片段，不是真实插件）是这样的：

```cpp
// 私有哈希，32 位回绕
uint32_t hash(uint32_t x){ x^=x>>16; x*=0x7feb352d; x^=x>>15; x*=0x846ca68b; x^=x>>16; return x; }

// 每个像素；y 是 OFX 行号，0 在画面底部
uint32_t n   = hash(x*1973 + y*9277 + frame*26699 + seed);
float noise  = (n & 0xFFFF) / 65535.0f - 0.5f;
float out    = clamp(src + noise*amount, 0.f, 1.f);
dst          = (int)(out*255.f + 0.5f);       // 写回 8 位
```

要抄对的点：哈希按 32 位回绕、`y` 自下而上、取整是 +0.5 截断、同一个噪声加到三个通道。

下面是转写，一份逐像素标量（对照用），一份 numpy 整帧版。这段是纯 Python 加 numpy，不依赖 Blender，可以单独跑：

```python
import struct, zlib
import numpy as np

M32 = 0xFFFFFFFF

# ---- 标量参考：逐行照抄，慢，只用来对照 ----
def hash_scalar(x):
    x &= M32
    x ^= x >> 16; x = (x * 0x7feb352d) & M32
    x ^= x >> 15; x = (x * 0x846ca68b) & M32
    x ^= x >> 16
    return x

def grain_scalar(rgb8, x, row, frame, amount, seed, H):
    """rgb8: 顶行在前的 uint8 数组；row 是数组行号（顶行 = 0）。"""
    y = H - 1 - row                                   # 换成 OFX 的 y，底行 = 0
    n = hash_scalar(x * 1973 + y * 9277 + frame * 26699 + seed)
    noise = (n & 0xFFFF) / 65535.0 - 0.5
    out = []
    for c in range(3):
        v = rgb8[row, x, c] / 255.0 + noise * amount
        v = min(max(v, 0.0), 1.0)
        out.append(int(v * 255.0 + 0.5))              # 正数，+0.5 截断 = 四舍五入
    return out

# ---- numpy 整帧版：核心函数，一帧进一帧出 ----
def hash_np(x):
    x = x.astype(np.uint32)                           # uint32 数组乘法自动按 32 位回绕
    x ^= x >> np.uint32(16); x *= np.uint32(0x7feb352d)
    x ^= x >> np.uint32(15); x *= np.uint32(0x846ca68b)
    x ^= x >> np.uint32(16)
    return x

def grain(rgb8, frame, amount=0.15, seed=0):
    """rgb8: (H, W, 3) uint8，顶行在前。返回同形状 uint8。"""
    H, W, _ = rgb8.shape
    xs = np.arange(W, dtype=np.uint32)[None, :]
    ys = (H - 1 - np.arange(H, dtype=np.uint32))[:, None]   # OFX 的 y
    n = hash_np(xs * np.uint32(1973) + ys * np.uint32(9277)
                + np.uint32((frame * 26699 + seed) & M32))
    noise = (n & np.uint32(0xFFFF)).astype(np.float64) / 65535.0 - 0.5
    v = rgb8.astype(np.float64) / 255.0 + noise[..., None] * amount
    return np.floor(np.clip(v, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)

# ---- 不依赖 PIL 的 PNG 写出（8 位 RGB，码值原样；包里现在有 core.write_png(path, array)，这里保留自包含的版本，好单独跑） ----
def write_png(path, rgb8):
    h, w, _ = rgb8.shape
    raw = b''.join(b'\x00' + rgb8[r].tobytes() for r in range(h))
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & M32)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n'
                + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
```

自检（也是纯 Python）：

```python
rng = np.random.default_rng(1)
src = rng.integers(0, 256, (37, 53, 3), dtype=np.uint8)   # 奇数尺寸，故意不是 2 的幂
src[:, :5] = 0; src[:, -5:] = 255                         # 放进纯黑、纯白，测钳制
worst = 0
for frame in (0, 1, 7, 100000):                           # 含 0 和大帧号
    for seed in (0, 12345, 2**31 + 5):                    # 含超过 2^31 的种子
        out = grain(src, frame, 0.2, seed)
        for _ in range(400):                              # 随机抽 400 个像素
            r, x = int(rng.integers(37)), int(rng.integers(53))
            ref = grain_scalar(src, x, r, frame, 0.2, seed, 37)
            worst = max(worst, max(abs(int(a) - b) for a, b in zip(out[r, x], ref)))
print('最大差', worst)                                    # 期望 0
```

这段在本机用 numpy 2.5 实跑过，最大差为 0。

为什么标量版和 numpy 版会各写一遍：两份是**独立**写的，同一个错误不太可能在两处都犯。如果两份一致，说明向量化没写错；至于对不对得上原插件，要靠"逐行对照 C++"和第 7 节的其他办法。

### 6.2 放进场景（在 Blender 里跑）

用 `python tools/run.py 你的脚本.py` 启动（在仓库根目录下）。下面假设上面的函数已经在同一个文件里：

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
import numpy as np
from blender2dkits import core, sequence

W, H, F0, F1 = 1920, 1080, 1, 24
scene = core.new_scene("grain_demo", F0, F1, W, H)

# 1. 读输入。core.pixels 返回自上而下、只含 RGB 的 float64 码值（0..255，已取整）。
#    它是内部函数，名字以后可能会变；也可以换成你自己的 PNG 读法。
src = core.pixels("plate.png").astype(np.uint8)          # (H, W, 3)

# 2. 每帧算一张，写成 grain001.png ...
os.makedirs("out", exist_ok=True)
for f in range(F0, F1 + 1):
    write_png(f"out/grain{f:03d}.png", grain(src, f, amount=0.15, seed=7))

# 3. 底图用普通图层，序列叠在上面（要叠成颗粒，给 sequence_layer 加 blend=...）
core.image_layer("plate", "plate.png", (0, 0, W, H), z=1)
sequence.sequence_layer("grain", "out/grain%03d.png", (0, 0, W, H), z=2, start_frame=F0)

# 4. 渲出来
core.render(scene, range(F0, F1 + 1), "render")
```

要点：

- 序列文件按编号命名（`grain%03d.png`）最省事，数量不限。文件名不规律的最多 12 张，见 [sequence.md](../media/sequence.md)。
- `sequence_layer` 的 `start_frame` 是第一张出现的场景帧；我们的文件号和场景帧号一致，所以这里等于 `F0`。
- 单帧效果直接 `core.image_layer(name, path, rect, z=...)`。
- 图层读的 PNG 是码值原样进出，没有颜色转换。你的函数在码值上算，结果就是屏幕上看到的值。
- 如果输出带透明度：写 RGBA 的 PNG（颜色类型 6），并清楚你的数据是直通 alpha 还是预乘。`core.image_layer` 按直通 alpha 读。预乘的数据要先除以 alpha，否则边缘发暗。
- 这个例子的输出是整张加了噪声的图，会盖住底图，所以底图那一层其实可以省掉。想把颗粒当单独一层叠上去，就让函数输出"灰 128 加噪声"，再用 `blend='soft_light'` 等混合模式。建议把"效果本身"和"怎么叠"分开。
- 改参数、换输入后要重算。别手动覆盖旧文件却忘了重算：把参数写进输出目录名（`out_amount015_seed7/`）最省心。
- 重的效果用 `numpy` 分块或只算要渲的帧，不要一次算几千帧。

### 6.3 走 GLSL 的路线

如果源码本来是 GLSL（或很容易写成 GLSL），用 [notes/threejs.md](../../notes/threejs.md) 里的 `gpu` 模块办法：

1. 把片元着色器按那里的 9 项替换清单处理（uniform、sampler、varying、`gl_FragColor`、`texture2D`、补夹边……）。
2. 输入图用 Non-Color 载入，`GPUOffScreen` 画一遍，`fb.read_color` 读回成 numpy。
3. 读回的第 0 行是画面底部，写 PNG 前要上下翻转成我们的自上而下。
4. 结果存 8 位 PNG（`float_buffer=False`），再用上面的 `sequence_layer` 或 `image_layer` 放进场景。

注意：硬件采样器固定是线性加重复，没有夹边。出界取样会绕到对边，图边最多差 49/255。要在着色器里自己夹 uv。ShaderToy 的取样默认夹边还是重复，看它的 channel 设置，别假设。

## 7. 自检

不要靠"看着像"。每个移植至少做下面几件，从便宜的到贵的。

### 7.1 标量参考加向量化版（必做）

- 先写一份逐行照抄的标量版（纯 Python，一次一个像素，哪怕很慢）。
- 再写 numpy 或 GLSL 的整帧版。
- 随机抽几百个像素对比。要求：整数输出最大差 0；浮点输出最大差在 float32 精度内。
- 如果两份对不上，先查标量版是不是抄错了，再查向量化版。

我们以前的做法：标量对照由另一位写（独立转写），再人工对照 C++ 抽查参数名、默认值、范围、哈希和坐标方向。Halftone 抽了 4060 个像素加参数组合，最大差 0。

### 7.2 边界和特殊情形

至少测这些：

- 奇数尺寸、很小的尺寸（1×1、2×3）、非 2 的幂尺寸。
- 图边和四个角（夹边、环绕、出界取样）。
- 纯黑、纯白、全透明、半透明。
- 参数取范围两端和默认值；整数参数的边界。
- 帧号 0、负数、很大的数；种子很大。
- 哈希的 32 位回绕（输入超过 2^32 时）。
- 取整的平局点（正好 .5）。

### 7.3 和原插件的输出对比（可选，从不是运行时依赖）

如果你机器上有 Resolve（或 Natron 等 OFX 宿主），可以在里面用同样的输入和参数渲一帧，导出 PNG，再和你的结果比：

- 用 `core.mae(a, b)` 算平均绝对误差（码值，0..255）。
- 注意宿主会做颜色转换（线性、伽马、色彩管理），导出前要设成原样输出，否则比不出来。
- 逐位一致不是每次都能要求的：宿主可能把 float 取整成 8 位的位置和你不同。差在 ±1 码值内通常就算对上。
- 没有宿主就不比。**我们的运行时不依赖达芬奇。** 我们以前的移植没有做真插件对比（手边没有可用的 OFX 宿主），靠的是 7.1 的标量对照加逐段读 C++。这在确定性公式上够用。

### 7.4 和我们自己的图层比

- 渲完一帧，读回像素，和你的 numpy 输出比：`core.mae(渲出的PNG, 你的PNG)`，应该接近 0。这一项测的是"放进场景后有没有被弄坏"（颜色转换、缩放、半像素偏移），不是移植本身。
- 1:1 放置（矩形尺寸等于图片尺寸、整数坐标），否则缩放会引入偏差。

## 8. 清单

动手前：

- [ ] 许可证查了，兼容（MIT、BSD、Apache-2.0、GPL-3.0 或更高、CC0）。不兼容或没有就停。
- [ ] 确认源码可读，不是只有二进制。
- [ ] 记下：原项目、作者、版本或提交、许可证。

读源码：

- [ ] 找到核心循环，往回追到参数和坐标。
- [ ] 抄下参数名、默认值、硬范围、显示范围、整数还是浮点。
- [ ] 记下取整方式、哈希、取样方式、出界处理。
- [ ] 记下坐标原点、行方向、角度方向、像素中心。
- [ ] 记下渲染比例、时间、预乘 alpha 的处理。

选路线：

- [ ] 按第 5 节的表决定阶段；拿不准走烘焙加 numpy。
- [ ] 核心函数是"一帧进一帧出"，没有全局状态。

写和验：

- [ ] 先写标量版，再写整帧版，两者独立。
- [ ] 随机像素对比，最大差满足要求。
- [ ] 边界情形都测过（第 7.2 节）。
- [ ] 注册成烘焙效果（`fx.register(..., 'bake', ...)`，5.1 节），挂在图层上渲出来，和 numpy 输出对比（或手工写 PNG，用 `sequence_layer` / `image_layer` 放进场景，第 6 节）。
- [ ] 如果有宿主，做一次和原插件输出的对比；没有就在文档里写明"没做"。

交付：

- [ ] 移植文件头部写清出处、许可证、改动。
- [ ] 写一页说明：参数表（默认值、范围、含义）、对应原源码的哪几行、自检怎么做、已知差异。`docs/reference/procedural/bake.md` 和 `tests/bake/kuwahara_port.py` 的写法可当模板。
- [ ] 不确定的、还没验的，诚实写下来，别写成已完成。
- [ ] 美不美、适不适合你的片子，是另一件事。移植要准，效果好不好看是后面的审美判断。

## 参考

- [ARCHITECTURE.md](../../../ARCHITECTURE.md) 第 3.2 节（三个阶段）、第 5 节（搬运层）、第 6 节（每项功能要做到的事）
- [bake.md](../procedural/bake.md)：烘焙阶段（移植接口）的参考：函数约定、机制、缓存、数字
- [stretch.md](../effects_2d/stretch.md)：烘焙阶段的现成例子（numpy 预算索引图，着色器里取样）
- [sequence.md](../media/sequence.md)：序列层
- [notes/threejs.md](../../notes/threejs.md)：用 `gpu` 模块跑 GLSL
- [notes/prior_art.md](../../notes/prior_art.md)：别的开源项目的许可证备忘

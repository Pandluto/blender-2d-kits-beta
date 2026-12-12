# 合成器效果节点

结论：辉光、色差、置换、调色、曲线、模糊、平移这些节点在 5.3 后台模式里都能跑，结果可测。把它们封装成工具包效果时，要注意下面每个节点的单位和方向。实测脚本和完整节点清单没有随仓库发布。

接口变化（节点选项变成输入插座、合成树挂在哪、哪些着色器节点能用）见 [blender53_api.md](blender53_api.md#合成器)。

## 节点速查

| 用途 | idname | 关键输入 | 实测和注意 |
|---|---|---|---|
| 辉光 | `CompositorNodeGlare` | `Type`：Bloom、Ghosts、Streaks、Fog Glow、Simple Star、Sun Beams、Kernel；`Quality`、`Threshold`、`Strength`、`Size`、`Smoothness`、`Saturation`、`Tint` | 7 种都能跑。Bloom 的 CPU 和 GPU 结果差约 14%，测试时要固定 `compositor_device`。太阳光束不是单独节点，是 Glare 的一种 |
| 镜头畸变 | `CompositorNodeLensdist` | `Type`、`Distortion`、`Dispersion`、`Jitter`、`Fit` | `Dispersion` 0.3 时 R、G、B 分别放大 1.055、1.076、1.097 倍，三个通道都会变大，没有一个通道保持原位。**不要用它做色差** |
| 色差（推荐） | `CompositorNodeSeparateColor` → 每个通道一个 `CompositorNodeTranslate` → `CompositorNodeCombineColor` | 每个通道的位移 | 质心位置精确。CSS 和 Remotion 里常见的"红左蓝右"就是这个 |
| 置换 | `CompositorNodeDisplace` | `Displacement`（2D 向量，单位像素）、`Interpolation`、`Extension X/Y` | (10, 0) 正好右移 10.00 px。**+y 向上** |
| 色彩平衡 | `CompositorNodeColorBalance` | `Type`：LGG（提升、伽马、增益）、ASC-CDL、White Point | 输出和公式一致 |
| 色相、饱和度、明度 | `CompositorNodeHueSat` | `Hue`（0.5 是不变）、`Saturation`、`Value`、`Factor` | 按 HSV 算。CSS 的 `saturate()`、`hue-rotate()` 是颜色矩阵，**不能**用这个节点代替，要按 W3C 矩阵自己搭 |
| 色相曲线 | `CompositorNodeHueCorrect` | `mapping.curves[0..2]` | 改完曲线点要调 `mapping.update()`。不改时误差 1.8e-7 |
| RGB 曲线 | `CompositorNodeCurveRGB` | 曲线点 | 曲线是平滑样条，不是折线 |
| 亮度对比度 | `CompositorNodeBrightContrast` | `Bright`、`Contrast`，单位 -100..100 | 结果不截断到 0..1 |
| 模糊 | `CompositorNodeBlur` | `Size`（像素，2D） | Gaussian 下 σ ≈ 0.33 × Size。工具包 `blur.py` 已有标定表，用 `blur.gaussian`，不要直接设 Size |
| 平移 | `CompositorNodeTranslate` | `X`、`Y`（像素） | **+Y 向上**。CSS 的 `translateY(8px)` 是向下，要写成 `Y = -8` |
| 叠底 | `CompositorNodeAlphaOver` | 两个图像 | 预乘颜色 |
| 像素化 | `CompositorNodePixelate` | `Color`、`Size`（**一个整数**，像素；没有分别的 X、Y） | 实测（5.3，2026-12-02）：对 R、G、B、A 四个通道做**精确的方块平均**（不是取样），任何整数 Size 都对（2、3、4、5、6、7、8、16 全部和 numpy 逐格平均差 ≤ 0.56 个色阶，即 8 位取整）。格子从缓冲区的**左下角**起（+y 向上），所以图像高度不是 Size 的整数倍时，不满的格子在**上边**；要从左上角起算，前后各接一个 `CompositorNodeFlip`（`Flip Y`）。边上不满的格子只平均画面里的像素。要不同的横竖尺寸只能自己搭，见 `core._cell_mean` |
| 翻转 | `CompositorNodeFlip` | `Flip X`、`Flip Y`（布尔输入插座） | 精确 |
| 图像坐标 | `CompositorNodeImageCoordinates` | `Image`（取它的尺寸）；输出 `Uniform`、`Normalized`、`Pixel` | `Pixel` 是整数像素下标（x 向右、y 向上，原点在左下），不是像素中心 |

## 投影（drop-shadow）网络

实测边缘落在理论像素上，内部精确：

```
图层 alpha → CombineColor(R,G,B = 投影颜色, A = alpha)
          → blur.gaussian(σ)
          → Translate(X = dx, Y = -dy)
          → 乘以投影不透明度
          → AlphaOver(下 = 投影, 上 = 原图层)
```

CSS 的 `drop-shadow(dx dy blur color)` 里，第三个长度怎么换成 σ 还没核对：`box-shadow` 是 σ = blur / 2，而 Filter Effects 规范给 `drop-shadow()` 写的等效 SVG 是 `feGaussianBlur stdDeviation = blur`。实现前要拿浏览器截图对一次。外发光就是 dx = dy = 0 的投影，颜色换成亮色。

## 节点组的接口约定

Blender 5.0–5.3 里，同一个合成节点组可以用在三处：普通 Group 节点、序列条带修改器（5.0 起）、场景级效果列表 `scene.compositor_effects`（5.3 起）。要能三处通用，节点组的接口要守 Blender 的约定（来自 Blender 源码 `MOD_compositor.cc`）：

1. 第 1 个输入是 Color 类型，作为输入图像。
2. 第 2 个输入如果也是 Color，作为蒙版（修改器用了蒙版时）或第二张图。
3. 其余输入是参数，会出现在修改器或效果的面板里，能打关键帧。
4. 第 1 个输出是结果图像。
5. 节点组打上 `is_strip_modifier = True`（5.2 起）和 `allow_usage_in_scene_compositor_effect = True`（5.3 起）。

工具包的合成阶段效果都按这个约定做成 `blender2dkits.<名字>` 节点组。逐图层的效果仍走工具包自己的合成阶段（每层一个渲染层）；`scene.compositor_effects` 是整帧后处理，只适合调整图层、暗角、颗粒这类对整帧的效果。

## 工具包要做的事

- 每个效果一个函数，参数用 CSS 或 AE 的写法和单位（像素、度、0..1），内部负责换算方向（+Y 向上）和单位（σ 和 Size）。
- 色差用逐通道平移，不用 Lens Distortion。
- CSS 的 `saturate`、`hue-rotate`、`sepia`、`grayscale`、`brightness`、`contrast`、`invert` 按 W3C Filter Effects 规范的矩阵和公式搭，测试对照 numpy 版公式。
- 测试固定 `compositor_device`；Bloom 不进逐像素测试，或者只在一种设备上比。

## 数学节点在合成器里是 GPU 算的：除法不精确

合成器里的 `ShaderNodeMath`（GPU 设备）把 `MODULO` 做成 `x - y * floor(x / y)`，除法用近似倒数，所以 **x 正好是 y 的整数倍时，`33 mod 33` 会算出 33 而不是 0**（实测 W=200 的一行里，x = 33、66、132 出错，99、165 却对，和值有关）。要对整数下标取模，先加 0.5 再取模再减 0.5 再取整：`ROUND(MODULO(i + 0.5, c) - 0.5)`。`FLOOR(a / b)` 同理，别在 a 正好是 b 的倍数时用。`core._cell_mean` 用的就是这种写法，测试里有 33、66 这样的整倍数格子。

## 没测

- 条带修改器和 `scene.compositor_effects` 在后台模式下的实际渲染，以及它们和"平面加合成器"做法的像素差异。
- GPU 合成器在 `-b` 下是真在 GPU 上跑，还是自动退回了 CPU。
- 各节点在 4K 下的耗时。

## 效果栈里新确认的几点（2026-12-02，`tests/fx`）

- `ShaderNodeMath` 的 `MULTIPLY_ADD`（三输入）、`SINE`、`COSINE`、`GREATER_THAN` 在合成器和材质里都能用，且逐像素结果一致，所以 CSS 滤镜写成"只用 Math 节点"的一份构建函数，材质树和合成树共用。拆、合通道才需要按树类型换节点（`Graph.split_color` / `join_color`）。
- `CompositorNodePremulKey`（To Straight / To Premultiplied）对 alpha = 0 的像素不出 NaN，来回一圈后和 numpy 参考最大差 0.74 个码值（颜色矩阵都在内）。
- 材质节点树上的 Single Property 驱动器（自定义属性 -> Math 节点输入）在后台 Eevee 里每帧都会求值，不需要允许自动执行脚本；删节点前要先删它的驱动器曲线（`fx` 的 `_remove_nodes` 做了）。

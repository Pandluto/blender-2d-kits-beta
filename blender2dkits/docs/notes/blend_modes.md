# CSS 的 16 种混合模式

结论：CSS `mix-blend-mode` 的 16 种模式都能在合成器里做到与 W3C 公式一致。其中 10 种直接用一个 Mix 节点，另外 6 种 Blender 的算法和 W3C 不一样，要用数学节点按公式搭。

验证方法：16384 对颜色逐对和 W3C 公式比较，最大误差 ≤ 1.6e-6，CPU 合成器和 GPU 合成器结果一致。实测脚本没有随仓库发布。

## 记号

- `cb` = 底色（下面的层，backdrop），`cs` = 源色（这一层，source）。
- Blender 的 Mix 节点里 A 是底，B 是叠上去的层。所以一般写成 `Mix(A=cb, B=cs)`。
- 节点用 `ShaderNodeMix`（`data_type='RGBA'`，颜色输入 `inputs[6]`、`inputs[7]`），或旧的 `ShaderNodeMixRGB`，两者在合成器里都能用。

## 对照表

| CSS | 做法 | 最大误差 |
|---|---|---|
| normal | Mix `MIX` | ≤ 1.2e-7 |
| multiply | Mix `MULTIPLY` | ≤ 1.2e-7 |
| screen | Mix `SCREEN` | ≤ 1.2e-7 |
| overlay | Mix `OVERLAY` | ≤ 1.2e-7 |
| darken | Mix `DARKEN` | ≤ 1.2e-7 |
| lighten | Mix `LIGHTEN` | ≤ 1.2e-7 |
| difference | Mix `DIFFERENCE` | ≤ 1.2e-7 |
| exclusion | Mix `EXCLUSION` | ≤ 1.2e-7 |
| hard-light | Mix `OVERLAY`，**A、B 对调**（A=cs，B=cb） | 5.7e-8 |
| color-dodge | Mix `DODGE` | 1e-7 |
| color-burn | 数学网络（见下） | 1.2e-7 |
| soft-light | 数学网络，工具包已有：`core._soft_light` | 6.7e-8 |
| hue | 数学网络 | ≤ 1.6e-6 |
| saturation | 数学网络 | ≤ 1.6e-6 |
| color | 数学网络 | ≤ 1.6e-6 |
| luminosity | 数学网络 | ≤ 1.6e-6 |

## 为什么这 6 种不能直接用 Mix

- **color-burn**：Blender 的 `BURN` 只在一处和 W3C 不同：cb=1 且 cs=0 时，W3C 得 1，Blender 得 0。网络：`1 - min(1, (1-cb) / max(cs, 1e-6))`。
- **soft-light**：Blender 的 `SOFT_LIGHT` 是另一个公式 `(1-a)·b·a + a·screen(a,b)`，和 W3C 最大差 0.108。W3C：
  ```
  cs <= 0.5:  cb - (1 - 2cs)·cb·(1 - cb)
  cs >  0.5:  cb + (2cs - 1)·(D(cb) - cb)
  D(cb) = cb <= 0.25 ? ((16cb - 12)·cb + 4)·cb : sqrt(cb)
  ```
- **hue / saturation / color / luminosity**：Blender 的 `HUE`、`SATURATION`、`COLOR`、`VALUE` 用 HSV 算，W3C 用加权亮度算，两者差 0.89–1.0，几乎是另一种效果。

## W3C 的四个非分离模式

```
Lum(C)    = 0.3·R + 0.59·G + 0.11·B
SetLum(C, l):  d = l - Lum(C); C = C + d; 再 ClipColor(C)
ClipColor(C):  l = Lum(C); n = min(R,G,B); x = max(R,G,B)
               n < 0 时 C = l + (C - l)·l / (l - n)
               x > 1 时 C = l + (C - l)·(1 - l) / (x - l)
Sat(C)    = max(R,G,B) - min(R,G,B)
SetSat(C, s):  逐通道 (c - min) · s / max(max - min, eps)

hue        = SetLum(SetSat(cs, Sat(cb)), Lum(cb))
saturation = SetLum(SetSat(cb, Sat(cs)), Lum(cb))
color      = SetLum(cs, Lum(cb))
luminosity = SetLum(cb, Lum(cs))
```

搭节点时的两个化简（实测仍精确）：
- SetSat 不用按"最大、中间、最小"分支，直接逐通道算 `(c - min) · s / max(max - min, eps)`。
- ClipColor 的两种缩放可以合成一个乘数，用 min/max 节点算，不需要条件分支。

拆、合通道用 `CompositorNodeSeparateColor` / `CompositorNodeCombineColor`。合成器里不能用 `ShaderNodeSeparateColor`。

## 工具包要做的事

- [x] `blend=` 参数接受 16 个 CSS 名字（连字符写法，如 `"color-burn"`），内部按上表选做法。`core.BLENDS`、`core.norm_blend`（大小写不敏感，`_` 当 `-`，所以旧写法 `soft_light` 仍可用；存进 `k2d_blend` 的是规范名 `soft-light`，`finalize` 读取时再规范化，旧 .blend 里存的 `soft_light` 照常渲染）。
- [x] 6 个网络各做成一个节点组 `blender2dkits.blend_<名字>`（连字符换成下划线，如 `blend_color_burn`），建一次、各处复用：`core.ensure_blend_group(mode)`。其余 10 种是 `_blend_over` 里的单个 Mix 节点。
- [x] 测试：`tests/blend_modes/run.py`，对每种模式渲 256×256 的色板（65536 对颜色，含 0 和 1 通道，含 alpha 128/255、64/255 的条），和 numpy 版 W3C 公式逐像素比较；另测 group 混合、`soft_light` 别名、旧属性值、保存重开。

2026-12-02 实测补充：

- alpha < 1 的完整公式已验证（straight 源色先混合，再按 alpha 合到底上；底的 alpha 保留），误差和 alpha = 1 的行一样（各模式最大 ≤ 1.05，病态像素之外 ≤ 0.79）。
- 渲染通道不是精确浮点：Eevee 的渲染通道有约一个半精度步长（约 5e-4）的误差，从 color-burn 的输出反推，`cb = 254/255` 经渲染后约为 `0.99561`（差一个半精度步长；CPU 和 GPU 合成器结果相同，所以是 Eevee 通道本身，不是合成器）。大多数模式把它放大成不到 1 个色阶，但 **color-dodge、color-burn 在分母接近 0 时会放大**（实测最大差 9 个色阶，例：`cb=3, cs=252` 的 dodge 理论值正好卡在 1 的拐点上）；源层 alpha 低时（`a = 0.25`）反预乘还会把噪声放大 1/a 倍。这不是节点网络的错，单个浮点输入下网络和公式一致（见上面的 1.6e-6）。测试因此把"病态像素"（公式对 5e-4 输入扰动的敏感度 > 0.25 个色阶）单独报告，其余像素要求 ≤ 1 个色阶。
- 网络渲染耗时：一帧 256×256 含一个网络混合，约 0.1 s，没有可感知的额外开销。
- HDR 输入（值大于 1）仍没测。

## 没测

- HDR 输入（值大于 1）。

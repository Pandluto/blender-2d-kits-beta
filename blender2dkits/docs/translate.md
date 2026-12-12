# blender2dkits.translate_data

AE / Fusion / 达芬奇的效果，在 Blender 里怎么做。这是一张查表：一个效果一行，写明走哪条路、用哪个节点、参数怎么换算、能像到几成。

目的：用户要一个 AE 级的效果时，代理先查这张表。能用 Blender 原生功能做的就用原生，工具包已经有的就直接调，两样都不行才自己写代码。目标是画面像到 95% 到 99%。

数据在 `translate_data.py`（纯 Python，不 import bpy，普通 Python 也能读）。本文下半部分的表格由 `translate_data.markdown()` 生成。

Search with `translate.best(query)` or `translate.explain(query)`. Glitch and Slice resolve to Band Tear,
Stretch to Pixel Stretch, Gradient Map to Colorama, Tritone to CC Toner, and Bloom to Glow.
Pixel Sort and Camera Shake resolve by name. Lightning resolves to Advanced Lightning and Datamosh resolves by name;
both entries describe custom recipes.

```python
from blender2dkits import translate_data as td
td.find('高斯模糊')            # 中文名、英文名、别名都能查，不分大小写
td.find('Glow', 'fusion')      # 限定来源：'ae' | 'fusion' | 'resolve'
td.counts()                    # 按来源、路线、优先级计数
td.write_doc()                 # 改了数据以后，重新生成本文的表格
```

## 一行里有什么

| 字段 | 意思 |
|---|---|
| `source` | `'ae'`、`'fusion'`、`'resolve'` |
| `category` | 来源软件自己的菜单分类，例如 `Blur & Sharpen`、`Layer`、`Shape operators` |
| `name`、`aliases` | 英文界面名；别名里有其他写法和中文界面名 |
| `route` | 走哪条路，见下表 |
| `blender` | 原生做法：节点、插座、单位。优先级 1 的写到能直接接线 |
| `bl_idnames` | 做法里用到的每个原生类型：节点 `bl_idname`、`FModifier:<类型>`、`Constraint:<类型>`、`Modifier:<类型>` |
| `kit` | 工具包里对应的调用，没有就是 None |
| `recipe` | Ordered calls and their timing for a multi-step technique. Read them with `translate.explain("Ink reveal")`. |
| `params` | 来源参数 → 这里怎么设 |
| `fidelity`、`fidelity_basis` | 相似度和它的来历，见"怎么读相似度" |
| `priority` | 1 = 动态图形最常用的约 40 个（参数写全），2 = 常用，3 = 少用（一句话） |
| `pending` | True = 用到了正在并行开发的接口，名字可能还会变 |
| `notes`、`custom_hint` | 限制和差异；要自己写代码时怎么写 |

## 三条路线

| 路线 | 意思 | 代理要做什么 |
|---|---|---|
| 原生 `native` | Blender 自带的节点、F 曲线修改器、约束或几何节点能算出来 | 接几个到十几个节点。合成器节点一般包进 `fx.register(id, 'comp', builder)`，挂到图层的效果栈上；F 曲线修改器、约束直接加在物体上 |
| 工具包 `kit` | 工具包已经有这个调用（底下也是原生节点，单位和方向已经换算好） | 直接调，按 `params` 换算参数 |
| 自写 `custom` | 原生和工具包都做不到 95% | 按 `custom_hint` 写：烘焙阶段（`fx.register(..., 'bake')`、`bake.bake_layer`）、`glsl.glsl_layer`、几何节点图，或做成插件（`docs/reference/extensions/plugins.md`） |

先原生，再工具包，最后自写。原生和工具包都能做时，表里写 `kit`，因为工具包那份已经标定过（例如模糊的 σ 换算），`blender` 字段照样写出原生节点。

## 流程

For a reference shot, follow the [recreation workflow](recreation-workflow.md) through full-range review.

1. **量参考。** 先量参考画面：颜色、尺寸、模糊宽度、时间点。不要先动手做。
2. **查表。** `td.find(名字)`，看 `route`、`params`、`notes`。
3. **原生优先。** `route == 'native'` 就照 `blender` 接线。下面有包装成效果的写法。
4. **工具包。** `route == 'kit'` 就调 `kit` 里的函数，参数按 `params` 换算。
5. **自写。** `route == 'custom'` 时照 `custom_hint` 写。写好的效果用 `fx.register` 注册，或者做成插件，下次能复用。
6. **验证。** 渲出来和参考比：现在用 `check.diff(ref, out, max_mae=...)` 和 `check.compare_sheet`（左原版、右重制）。相似度评分 `check` 下一步加。噪波、颗粒这类只能看起来像的效果，比频谱和直方图，不比逐像素误差。

原生节点包成效果，最少这么写：

```python
from blender2dkits import core, fx

@fx.register('zoom_blur', 'comp', [fx.Param('scale', 1.0, '', (0.5, 2.0), 'end zoom'),
                                   fx.Param('samples', 48, '', (1, 256), type='int', keyable=False)],
             'CompositorNodeDBlur zoom streaks (one-sided, outward when scale > 1).')
def _zoom_blur(g, img, p, ctx):
    n = g.node('CompositorNodeDBlur')
    core.put(g.tree, n.inputs['Scale'], p['scale'])      # 数字或被打了关键帧的插座都行
    n.inputs['Samples'].default_value = int(p['samples'])
    g.tree.links.new(img, n.inputs['Image'])
    return n.outputs[0]

L = core.image_layer('hero', 'hero.png', (600, 200, 720, 680), effects=[fx.zoom_blur(1.2)])
```

## 怎么读相似度

- `fidelity` 是"1:1 照做以后，画面能像到几成"的数。
- **现在每一行都是估计（`fidelity_basis='estimate'`），不是保证。** 没有人把两边都渲出来比过。代理不能把这个数当成承诺告诉用户，交付前要自己渲出来比。
- 以后谁真渲了、比了，把那一行改成 `'measured'`，数字换成量到的值，备注里写怎么量的。
- 粗略含义：`~99%` 公式相同，只差取整；`~95%` 公式相同，有一个系数没量（例如模糊大小换算成 σ 的系数），量一次就对；`~90%` 做法相近，细节不同（例如 HSV 和 HSL）；`~85%` 及以下是看起来像，不是同一个算法（噪波、颗粒、光晕、粒子）。
- 很多行写着"系数没量"。量法：在来源软件里把效果加在一条硬边上渲一帧，读一行像素，用 `blur.step_sigma(profile)` 算出 σ，再除以设置值。

## 已经实测的原生行为

`CompositorNodeDBlur`（5.3.0，2026-12-03，只测了 Blender 这一边，见 `td.DBLUR_PROBE`）：

| 输入 | 实测 |
|---|---|
| `Samples` | 默认 1，等于没有模糊。要设 32 到 64 |
| `Amount` | 画面**对角线**的比例。240 × 240 的画面上 0.1 拉出 34 px。**单向**，均匀平均 |
| `Direction` | 弧度。拖尾朝 -(cos a, sin a)，屏幕坐标 y 向下：0 向左，π/2 向上 |
| `Rotation` | 弧度，总旋转角，单向 |
| `Scale` | 终点缩放倍数，单向。1.2 向外，0.8 向内 |
| `Center` | 归一化 0..1，默认画面中心 |

AE 的定向模糊是两边对称的，所以 DBlur 后面要再平移半个长度（`blender` 字段里写了）。

`td.VERIFIED` 是 5.3.0 后台模式里 `nodes.new` 能建出来的全部节点类型，还有 F 曲线修改器、约束、物体修改器的类型名。表里每个 `bl_idnames` 都在这份清单里。Blender 升级后用 `tests/translate_data/list_native.py` 重列。`td.VERIFIED_MENUS` 是几个菜单插座实际接受的值（例如 Glare 的 `'Sun Beams'`，模糊的方框叫 `'Flat'` 不叫 `'Box'`，Transform 的边缘没有 `'Mirror'`）。

5.3 的合成器里可以直接用纹理节点（`ShaderNodeTexNoise`、`TexVoronoi`、`TexWave`、`TexWhiteNoise`、`TexChecker`、`TexGradient`、`TexMagic`、`TexBrick`、`TexGabor`）和 `ShaderNodeRadialTiling`，配 `CompositorNodeImageCoordinates` 取像素坐标。分形杂色、湍流置换、颗粒、擦除转场都靠这一点走原生路线。

注意：合成器里的 `CompositorNodeLevels` 是统计节点（输出均值和标准差），不是色阶调整。色阶用 `fx.levels`。

## 测试

`tests/translate_data/run.py`，普通 Python 能跑，`tools/run.py` 下也能跑。检查：字段齐全、类型对；同一来源里名字和别名不重复；`kit` 里引用的工具包函数在 `docs/API.md` 里都有（待定接口除外，但那一行要标 `pending=True`）；`bl_idnames` 和做法文字里提到的节点名都在 5.3 清单里；本文的表格和 `markdown()` 生成的一致；模块不 import bpy。

<!-- 以下由 translate_data.markdown() 生成，不要手改 -->

## After Effects

### Blur & Sharpen

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Directional Blur | 定向模糊, Motion Blur (effect), 方向模糊 | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channel as (n(A+B) - I)/(2n - 1) = an exactly centred equal-weight box (no resampling); every value keyable and editable in the node editor. | fx.directional_blur(length, direction=0, side="both"); keyed: fx.of(L)[i].key("length", v, f) | ~95% | Streak length / direction within 0.01 px of the formula (tests/motionfx). Box kernel; AE ends are softer. |
| 1 | Gaussian Blur | 高斯模糊, Gaussian Blur (Legacy), Blur | 工具包 | CompositorNodeBlur Type 'Gaussian' on the layer's premultiplied pass; the toolkit's calibrated table turns sigma into the node Size (blur.size_for_sigma). | fx.blur(sigma) / fx.blur((sx, sy)); keyed: fx.of(L)[i].key("sigma_x", v, f) | ~97% | Kernel shape is Gaussian on both sides; only the Blurriness->sigma factor is unknown. Blur runs on premultiplied colour like AE (no dark fringes). Animated Blurriness: key sigma (calibration per frame). |
| 1 | Radial Blur | 径向模糊, Spin Blur, Zoom Blur | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channel as (n(A+B) - I)/(2n - 1) = an exactly centred equal-weight box (no resampling); every value keyable and editable in the node editor. | fx.radial_blur(amount, center=(x / W, y / H), type="spin" \| "zoom", quality="high" \| "low") | ~93% | AE zoom blur grows both ways around each point; DBlur grows one way only (measured). Use Scale = 1 + a/2 then a second DBlur with Scale = 1/(1 + a/2) and average, if the asymmetry shows. |
| 2 | Camera Lens Blur | 摄像机镜头模糊, Lens Blur | 工具包 | stylefx comp effect: CompositorNodeBokehBlur (Size = radius px, measured kernel radius) with a CompositorNodeBokehImage iris; blur map: the Size socket is li... | fx.lens_blur(radius=5, blades=6, rotation=0, roundness=0, map=None, map_invert=False) | ~88% | Highlight bloom ('Specular'), Diffraction Fringe and Blur Focal Distance are not modelled; a layer as the map must be rendered to a PNG first. |
| 2 | CC Radial Fast Blur | CC 径向快速模糊 | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channe... | fx.radial_blur(amount, center=, type="zoom", side="one") | ~85% | Streak is one-sided outward, which is what CC Radial Fast Blur looks like. |
| 2 | Fast Box Blur | 快速方框模糊, Fast Blur, 快速模糊, Box Blur | 工具包 | Iterations >= 3: a Gaussian (CompositorNodeBlur 'Gaussian'). Iterations 1: CompositorNodeBlur Type 'Flat' (box), Size = Blur Radius. | fx.blur(sigma) | ~95% | sigma formula is the box-variance identity, not measured against AE. |
| 2 | Unsharp Mask | 钝化蒙版, USM | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: out = img + Amount * (img - gaussian(img, sigma)), only where \|img - blur\| > Thresh... | fx.unsharp_mask(amount=50, radius=1, threshold=0)  # gradefx | ~95% | c + amount/100 * (c - gaussian) where \|c - blur\| > threshold / 255 (hard gate, per channel), on premultiplied RGB; tested vs numpy 1.1 code values. |
| 3 | Bilateral Blur | 双向模糊, Smart Blur, 智能模糊 | 原生 | CompositorNodeBilateralblur (Size = Radius, Threshold). |  | ~85% |  |
| 3 | Channel Blur | 通道模糊 | 原生 | CompositorNodeSeparateColor -> one CompositorNodeBlur per channel (calibrated sigma) -> CompositorNodeCombineColor. | blur.gaussian per channel | ~95% |  |
| 3 | Compound Blur | 复合模糊 | 原生 | CompositorNodeBokehBlur with the blur layer's luma in Mask (variable size), Size = Maximum Blur. |  | ~85% |  |
| 3 | Sharpen | 锐化 | 原生 | CompositorNodeFilter Type 'Box Sharpen', Factor = Sharpen Amount / 100 (rough). |  | ~85% |  |

**Directional Blur 参数对照**

- `Direction`: direction deg, AE convention as is (0 = vertical streak, clockwise)
- `Blur Length`: length px = the whole streak, half each side (DIRECTIONAL_LENGTH_SCALE = 1, a guess)

**Gaussian Blur 参数对照**

- `Blurriness`: sigma = Blurriness * k. k is NOT known: render a hard vertical edge through the source effect once, read a row, and get sigma with blur.step_sigma(profile); k = sigma / setting. Until then start with k = 0.5 and check by eye.
- `Blur Dimensions`: Horizontal and Vertical -> fx.blur(s); Horizontal -> fx.blur((s, 0)); Vertical -> fx.blur((0, s))
- `Repeat Edge Pixels`: off = default (transparent outside the layer). On: give the layer a rect larger than the picture with extension='EXTEND' (core.image_layer) or blur a clamped copy; no flag

**Radial Blur 参数对照**

- `Amount`: amount (spin: degrees of total arc; zoom: S = 1 + amount / 100; both guesses)
- `Center`: center=(x / W, y / H)
- `Type`: type
- `Antialiasing (Best Quality)`: quality

### Color Correction

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Curves | 曲线 | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. RGB Curves node. | fx.curves(rgb=[(x, y), ...], r=, g=, b=, mix=1, interpolation='smooth')  (points 0..1) | ~95% | Master first, then channel (measured). Control points within 0.75 code values; between them 4.5-9.9 from a natural spline. |
| 1 | Hue/Saturation | 色相/饱和度, Hue Saturation | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. HSL Separate / Combine Color (Photoshop saturation formula). | fx.hue_saturation(hue, saturation, lightness, colorize=0, colorize_hue=, colorize_saturation=25, colorize_lightness=) | ~96% | Within 0.57 code values of colorsys HSL references (tests/lookfx). fx.hue_rotate is the W3C matrix (differs). |
| 1 | Levels | 色阶, Levels (Individual Controls), 色阶（单独控件） | 工具包 | Native alternative: ShaderNodeMapRange + ShaderNodeMath POWER per channel (the kit does exactly this in the material). | fx.levels(in_black, in_white, gamma, out_black, out_white, r=1, g=1, b=1) | ~99% | Formula identical to AE Levels in 8/16 bpc. In 32 bpc AE does not clamp and works in linear light if the project is linearised; the kit works on sRGB code values. |
| 1 | Tint | 色调 | 工具包 | Linear in RGB, so one colour matrix is exact: out = (1 - a) c + a (D + L (Wt - D)), L = wr R + wg G + wb B. | fx.color_matrix(matrix) | ~99% | Luma weights w assumed Rec.709 (.2126, .7152, .0722) like fx.duotone; if AE uses Rec.601 (.299, .587, .114) the mid-greys of saturated colours move by a few code values: check one frame. |
| 2 | Brightness & Contrast | 亮度和对比度, Brightness and Contrast | 工具包 | Legacy mode is linear: fx.brightness / fx.contrast. Non-legacy is a curve: CompositorNodeCurveRGB master curve. | fx.brightness(amount), fx.contrast(amount) | ~90% | New-mode curve shape not documented; estimate. |
| 2 | Channel Mixer | 通道混合器 | 工具包 | A 3 x 4 matrix plus constant: exactly feColorMatrix. | fx.color_matrix(matrix) | ~99% |  |
| 2 | Color Balance | 色彩平衡 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: CompositorNodeColorCorrection (shadows / midtones / highlights gain per channel, Mi... | fx.color_balance(shadow_red=0, shadow_green=0, shadow_blue=0, midtone_red=0, midtone_green=0, midtone_blue=0, highlight_red=0, highlight_green=0, highlight_blue=0, preserve_luminosity=0)  # gradefx | ~92% | GIMP's published model of Photoshop Color Balance: masks over HSL lightness (ramps 0.25 wide at 0.333 / 0.667, x 0.7), c += slider / 100 * mask. Adobe's own formula is not published. Nodes: Separate / Combine Color (HSL), Math. |
| 2 | Colorama | 彩色光, Gradient Map | 工具包 | Input Phase = luminance -> Output Cycle colour ramp: fx.gradient_map(stops). Cycle repetitions = repeat the stops. | fx.gradient_map(stops) | ~92% | Other phase sources (Hue, Saturation, Alpha) need a fx.register shader effect. |
| 2 | Invert | 反转 | 工具包 | Channel RGB: 1 - c. | fx.invert(1) | ~99% |  |
| 2 | Lumetri Color | Lumetri 颜色 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: Chain: Basic (exposure, contrast, highlights/shadows) -> CompositorNodeColorBalance... | fx.lumetri(exposure=0, contrast=0, highlights=0, shadows=0, whites=0, blacks=0, temperature=0, tint=0, saturation=100, vibrance=0, faded_film=0, sharpen=0)  # gradefx; + fx.curves, fx.hue_curves, fx.vignette, fx.color_corrector for the other panels | ~85% | Exposure exact; tone / temperature / vibrance scales are look guesses (module constants LUMETRI_*). Not covered: Input LUT, Creative Look, HSL Secondary, auto tone. |
| 2 | Photo Filter | 照片滤镜 | 工具包 | Multiply-like tint: out = lerp(c, c * F, density); Preserve Luminosity rescales to the original luma. | fx.color_matrix(matrix) | ~88% |  |
| 3 | Auto Levels | 自动色阶, Auto Contrast, 自动对比度, Auto Color, 自动颜色 | 自写 | No native histogram-driven grade. | fx.levels (keyed) | ~90% | Measure each frame's black / white points in numpy (core.pixels on a pre-render), key fx.levels per frame. |
| 3 | Black & White | 黑色和白色 | 工具包 | Per-hue weights are not native; Rec.709 grey is. | fx.grayscale(1) | ~88% | AE weights Reds/Yellows/... separately; defaults differ from Rec.709. |
| 3 | CC Toner | CC 调色, Tritone | 工具包 | Tritone / pentone = 3 or 5 stop gradient map. | fx.gradient_map(stops) | ~95% |  |
| 3 | Change to Color | 更改为颜色, Change Color, 更改颜色 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md): HSL of pixel / From / To (Separate Color HSL, RGB nodes for the colours); matte = clamp((1 + softn... | fx.change_to_color(from_color, to_color, change='hue', change_by='setting', hue_tolerance=5, lightness_tolerance=50, saturation_tolerance=50, softness=50, view_matte=0)  # gradefx | ~88% | Matte formula and the meaning of the tolerance percentages are estimates. |
| 3 | Exposure | 曝光度 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md): straight colour -> Convert Colorspace sRGB -> Linear Rec.709 -> CompositorNodeExposure (x 2^stops)... | fx.exposure(exposure=0, offset=0, gamma=1, bypass_linear=0)  # gradefx | ~95% | Exposure exact in linear light (0.6 code values vs the sRGB formulas); the order exposure -> offset -> gamma and the gamma direction are estimates. |
| 3 | Gamma/Pedestal/Gain | 灰度系数/基值/增益 | 工具包 | Per channel a * c ^ g + p. | fx.component_transfer(r=('gamma', gain, gamma, pedestal), ...) | ~97% |  |
| 3 | Leave Color | 保留颜色 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md): distance to the colour to leave (RGB: Euclidean / sqrt 3; Hue: 2 x circular HSL hue distance), kee... | fx.leave_color(color, amount=100, tolerance=15, edge_softness=0, match='rgb')  # gradefx | ~90% | Distance measures, tolerance / softness combination and the grey (Rec.709 luma) are estimates; Adobe does not publish them. |
| 3 | Selective Color | 可选颜色 | 自写 | No native CMYK-range adjustment. | fx.register (shader) | ~85% | fx.register shader stage: hue-range weights from max/min channel (Math nodes), then CMYK-style offsets. |
| 3 | Shift Channels | 转换通道 | 工具包 | Take each channel from another: a permutation matrix. | fx.color_matrix(matrix) | ~99% |  |
| 3 | Vibrance | 自然饱和度 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md): f = max(0, 1 + vibrance / 100 x (1 - (max - min)) x (1 - 0.7 skin)), skin = smoothstep bump at HSL... | fx.vibrance(vibrance=0)  # gradefx; also fx.lumetri(vibrance=) without the skin term | ~88% | Skin protection constants (VIBRANCE_SKIN_HUE 25, _WIDTH 30, _PROTECT 0.7) are look guesses. |

**Curves 参数对照**

- `RGB`: rgb=
- `Red / Green / Blue`: r= / g= / b=
- `Alpha`: fx.component_transfer(a=('table', ...))

**Hue/Saturation 参数对照**

- `Master Hue`: hue deg
- `Master Saturation`: saturation -100..100
- `Master Lightness`: lightness -100..100 (mix toward black / white)
- `Colorize`: colorize=1 + colorize_hue / _saturation / _lightness
- `Channel Range`: CompositorNodeHueCorrect by hand

**Levels 参数对照**

- `Channel`: RGB -> r=g=b=1; Red/Green/Blue -> stack one fx.levels per channel with only that flag 1; Alpha -> fx.component_transfer(a=('table', v0..v64)) sampled from the same formula
- `Input Black / Input White`: value / 255 in 8 bpc, / 32768 in 16 bpc, as is in 32 bpc
- `Gamma`: gamma (same meaning: y = x ^ (1 / gamma))
- `Output Black / Output White`: value / 255 (8 bpc)
- `Clip To Output Black / White`: kit always clamps (AE default On)

**Tint 参数对照**

- `Map Black To`: D (rgb 0..1)
- `Map White To`: Wt (rgb 0..1)
- `Amount to Tint`: a = percent / 100. Row c (c = R, G, B): m[c][j] = (1 - a) [c == j] + a (Wt_c - D_c) w_j for j = R, G, B; m[c][3] = 0; m[c][4] = a D_c. Alpha row = identity. a = 1: fx.duotone(D, Wt)

### Distort

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Corner Pin | 边角定位, CC Power Pin | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame px, y down. Corner Pin node; the source -> pins homography is solved in nodes. | fx.corner_pin(ul, ur, ll, lr, source=layer_rect) | ~98% | Pins land within 0.2 px (tests/distortfx). With keyed pins a few part-covered edge pixels differ. |
| 1 | Optics Compensation | 光学补偿, Lens Distortion, 镜头扭曲 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame px, y down. Map UV with a circular closed-form lens model. | fx.optics_compensation(fov, reverse=False, center=None, orientation='horizontal', chromatic=0) | ~90% | Map UV, circular; the lens model (rectilinear <-> equidistant) is a guess. Blender's Lens Distortion node is elliptical on non-square frames and frame-centred (measured), so it is only used by fx.lens_distortion. |
| 1 | Transform | 变换, Transform (effect) | 工具包 | Object transforms of the layer plane (location / rotation / scale about a pivot empty). | anim.key_position(L, x, y, f, anchor=), anim.key_scale, anim.key_rotation, core.key_opacity | ~99% | Interpolation: AE linear keys -> curve='linear'; Easy Ease -> see Layer > Easy Ease. |
| 1 | Turbulent Displace | 湍流置换 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame px, y down. Noise Texture (4D fBM) -> Displace. | fx.turbulent_displace(amount, size, offset=(x, y), complexity, evolution, displacement='turbulent') | ~90% | Same parameters = same frame; every displacement stays within amount (tests/distortfx). The noise itself is Blender's, so the pattern differs from AE's; the look (scale, strength, motion) matches. |
| 2 | Band Tear | Glitch, Slice, 切片错位 | 工具包 | Offset selected bands on the measured frames. | fx.band_tear(frame_table=rows) | ~95% |  |
| 2 | Bulge | 凸出, CC Lens | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.bulge(center, radius=(rx, ry), height) | ~90% | Pixels outside the radius exactly unchanged. |
| 2 | Displacement Map | 置换图 | 工具包 | feDisplacementMap-equivalent; native core: CompositorNodeDisplace with a map image. | fx.displace(map, scale_x, scale_y, channel_x, channel_y) | ~96% | Direction sign of AE vs SVG to check once (AE: positive = left/up?). |
| 2 | Offset | 偏移 | 工具包 | stylefx comp effect: CompositorNodeTranslate (Extension X / Y 'Repeat', bilinear) -> lerp with the original by blend. | fx.offset(shift=(dx, dy), blend=0) or fx.offset(center_to=(x, y)) | ~99% | Wraps at the frame size, not the layer rect. |
| 2 | Pixel Sort | 像素排序 | 工具包 | Rank nontransparent pixels by luminance inside each row. | fx.pixel_sort(low=0, high=1) | ~95% |  |
| 2 | Pixel Stretch | Stretch, 像素拉伸 | 工具包 | Sweep a row-dependent trail across the image. | fx.pixel_stretch(progress=0.5, stretch=0.6) | ~95% |  |
| 2 | Twirl | 旋转扭曲 | 工具包 | stylefx comp effect (Map UV warp): f = max(0, 1 - r / R)^2, phi = angle * f, source = c + R(-phi)(p - c); CompositorNodeMapUV bilinear. | fx.twirl(angle=50, radius=px, center=(x, y)) | ~90% | The (1 - r / R)^2 falloff is a guess for AE. Tested against the formula within 0.62 px. |
| 2 | Wave Warp | 波形变形 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.wave_warp(wave_type='sine', height=10, width=40, direction=90, speed=1, phase=0) | ~95% |  |
| 3 | Magnify | 放大 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.magnify(shape='circle', center=(x, y), magnification=200, size=100, feather=0, opacity=100) | ~92% | Outside the shape exactly unchanged (tests/distortfx). |
| 3 | Mesh Warp | 网格变形, Bezier Warp, 贝塞尔曲线变形, Liquify, 液化 | 自写 | No native Bezier-grid image warp. | fx.register (bake) or CompositorNodeMapUV | ~85% | Evaluate the warp grid in numpy into a UV image (core.data_image), feed CompositorNodeMapUV. |
| 3 | Mirror | 镜像 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.mirror(center=(x, y), angle=0) | ~98% | The kept side is exactly unchanged; no seam on the line (tests/distortfx). |
| 3 | Polar Coordinates | 极坐标 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.polar_coordinates(interpolation=100, conversion='rect_to_polar', source=None) | ~90% | Top edge -> centre, seam at 12 o'clock, clockwise, ellipse on a non-square layer: guesses for AE. Both directions and keyed interpolation within 0.62 px of the formula; polar_to_rect undoes rect_to_polar (tests/distortfx). |
| 3 | Puppet Tool | 操控点工具, Puppet Pin, 操控点 | 原生 | Subdivided layer plane + Modifier LATTICE or HOOK empties keyed per pin (mesh deform, UVs follow). |  | ~85% | Kit layers are planes, so mesh deformers apply; AE's rigidity solve is not reproduced. |
| 3 | Ripple | 波纹 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.ripple(center=(x, y), radius=200, width=30, height=4, speed=1, phase=0) | ~85% | Envelope smoothstep(0, width, r) * (1 - (r / radius)^2)^2 is a guess; outside the radius exactly unchanged. |
| 3 | Spherize | 球面化 | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.spherize(center=(x, y), radius=100, amount=100) | ~90% | Outside the radius exactly unchanged; the centre and the rim stay. AE's exact curve is not public. |

**Corner Pin 参数对照**

- `Upper Left / Upper Right / Lower Left / Lower Right`: px pairs (keys ul_x ... lr_y)
- `Layer rect`: source=(x, y, w, h)

**Optics Compensation 参数对照**

- `Field Of View`: fov deg
- `Reverse Lens Distortion`: reverse
- `FOV Orientation`: orientation
- `View Center`: center px
- `Optimal Pixels / Resize`: not supported

**Transform 参数对照**

- `Anchor Point`: anchor=(x, y) frame px (anim.rig)
- `Position`: anim.key_position(L, x, y, f, anchor=a): AE semantics (where the anchor lands)
- `Uniform Scale / Scale Height / Scale Width`: anim.key_scale(L, w / 100, h / 100, f)
- `Skew / Skew Axis`: not a kit transform: CompositorNodeCornerPin with the sheared corners (x' = x + tan(skew) * y along the axis rotated by Skew Axis)
- `Rotation`: anim.key_rotation(L, deg, f): both clockwise-positive on screen
- `Opacity`: core.key_opacity(L, percent / 100, f)
- `Use Composition Shutter Angle / Shutter Angle`: see Layer > Motion Blur

**Turbulent Displace 参数对照**

- `Displacement`: displacement='turbulent' | 'bulge' | 'twist' | 'horizontal' | 'vertical' (Smoother / Cross not supported)
- `Amount`: amount px (TURB_GAIN 4, a guess)
- `Size`: size px
- `Offset (Turbulence)`: offset = AE offset - layer centre
- `Complexity`: complexity
- `Evolution`: evolution deg (keyable, smooth)
- `Pinning`: not supported

### Generate

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Fill | 填充 | 工具包 | Constant colour inside the layer alpha: a colour matrix with zero gains and the colour as offset. | fx.color_matrix(matrix) | ~99% | Exact on straight sRGB code values (the kit matrix acts on straight colour). |
| 1 | Gradient Ramp | 梯度渐变, Ramp, 渐变 | 工具包 | Linear: core.gradient_layer with endpoints. Radial: shape.radial_gradient_layer with an explicit radius. | core.gradient_layer(name, rect, stops, endpoints=(x1, y1, x2, y2)); shape.radial_gradient_layer(name, rect, stops, shape="circle", size=(r, r), center=(cx, cy)) | ~98% | Both interpolate sRGB code values in 8/16 bpc (same as the kit). AE 32 bpc linear projects blend in linear light. |
| 1 | Stroke | 描边 | 工具包 | Stroke along the mask path: a vector path layer with trim. | shape.path_layer(name, d, stroke=color, stroke_width=size, linecap="round", trim=(s, e)); shape.key_trim | ~95% | AE draws round brush dabs; a round-capped stroke is the same at default spacing. |
| 2 | 4-Color Gradient | 四色渐变 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: core.shader_layer: inverse-distance weights w_i = 1 / d_i^p of the four points, colour ... | genfx.four_color_gradient_layer(name, rect, points=[(x, y) x4], colors=[c x4], blend_amount=100); genfx.key_four_color_gradient(L, points=, colors=, blend_amount=, frame=) | ~85% | Inverse-distance weights w_i = ((dmin + eps) / (d_i + eps))^p on sRGB code values, node group blender2dkits.four_color_gradient in the layer material; within 0.62 code values of a numpy reference (tests/genfx). The Blend -> p mapping is a guess. |
| 2 | CC Light Rays | CC 光线 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: CompositorNodeGlare Type 'Sun Beams' (Sun Position = centre normalised, Size = ray leng... | fx.light_rays(center=(x, y), intensity=1, length=0.4, threshold=0.5, softness=0.1, warmth=0, color='white', rays_only=0, quality='high') | ~85% | CompositorNodeGlare 'Sun Beams' (Sun Position = (x / W, 1 - y / H), Size = length) x intensity x tint, added onto the layer (premultiplied plus). |
| 2 | CC Light Sweep | CC 扫光 | 工具包 | A soft linear band (core.gradient_layer 3 stops) moving across, clipped to the layer, blend 'screen' or 'color-dodge'. | core.gradient_layer + core.matte(sweep, layer) + core.key_position | ~90% |  |
| 2 | Cell Pattern | 单元格图案 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ShaderNodeTexVoronoi on pixel coordinates (core.shader_layer): feature F1 (Bubbles), DI... | genfx.cell_pattern_layer(name, rect, cell_type='bubbles', size=60, disperse=1, contrast=100, overflow='clip', invert=False, offset=None, evolution=0, seed=0, colors=None); genfx.key_cell_pattern(L, evolution=, frame=, curve='linear') | ~80% | Two 4D Voronoi Texture nodes (F1 + Distance to Edge) in node group blender2dkits.cell_pattern; cell shapes are look guesses, not compared with AE. Static Plates' fixed shade is not kept while evolving. |
| 2 | Grid | 网格 | 工具包 | A batch of rectangles = one mask; or Math fract on pixel coordinates. | mask.bars_layer(name, rects, color) | ~98% |  |
| 2 | Lens Flare | 镜头光晕, LensFlare, Optical Flare, Lens Flare (3D light) | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: Glare Ghosts / Streaks only approximate a flare from bright pixels. | fx.lens_flare(center=(x, y), brightness=1, type='zoom', blend_with_original=0, halo=1, ring=1, ghosts=1, streaks=1, flare_only=0) | ~75% | Look-alike from native nodes: Math core / halo / ring / ghost discs on the axis flare centre -> frame centre, Glare 'Ghosts' haze and Glare 'Streaks' star; presets genfx.FLARE_TYPES are guesses by eye. AE's crisp hexagonal ghosts and exact per-lens elements are not reproduced. On a black layer use blend='add'. For a moving 3D light, build the source and camera in layer3d.scene_layer. Project the source into frame pixels at each key and drive fx.lens_flare center_x and center_y. |
| 3 | Advanced Lightning | 高级闪电, Lightning | 自写 | No native lightning generator. | shape.path_layer + fx.glow | ~80% | Midpoint-displacement polyline in Python (seeded per frame) -> path_layer stroke -> fx.glow. |
| 3 | Audio Spectrum | 音频频谱, Audio Waveform, 音频波形 | 工具包 | mask.bars_layer (full-height bars, baked box coverage) + node group blender2dkits.audio_spectrum.<n>.<side> between the layer alpha and 'Opacity': ShaderNode... | audio.spectrum_layer(name, wav, rect, bands=32, color=, side='up' \| 'down' \| 'both', freq_range=(20, 16000), window_ms=90, db_floor=None, smooth=0); levels only: audio.spectrum(wav, fps, bands) | ~85% | Digital bars only. Linear level: a full-scale sine = 1; db_floor=-60 maps dBFS to 0..1. Level scale not compared with AE. tests/audio: renders within 0.5 code of a numpy reference, silent frames have no bar pixel. |
| 3 | Beam | 光束 | 工具包 | Straight stroke with keyed endpoints; glow from fx.glow. | core.line_layer + core.key_line; fx.glow | ~90% | AE beam tapers (start/end thickness): use shape.path_layer polygon for a taper. |
| 3 | Checkerboard | 棋盘 | 原生 | ShaderNodeTexChecker on pixel coordinates scaled by 1 / (2 * size). | core.shader_layer | ~98% |  |
| 3 | Circle | 圆形 | 工具包 | Ring or disc. | core.ring_layer / mask.ellipse | ~98% |  |
| 3 | Ellipse | 椭圆 | 工具包 | Elliptical ring: mask.ellipse minus a smaller mask.ellipse (mode subtract). | mask.add_mask(L, "ellipse", ...) | ~95% |  |
| 3 | Radio Waves | 无线电波 | 工具包 | Rings born at intervals with keyed radius and opacity. | core.ring_layer + core.key_ring; anim.stagger | ~90% |  |
| 3 | Scribble | 涂写 | 自写 | Zig-zag fill path generation. | shape.path_layer + shape.key_trim | ~85% | Generate the hatch polyline in Python, stroke + trim. |
| 3 | Write-on | 书写, Vegas, 勾画 | 工具包 | Draw-on of a stroke path. | shape.key_trim | ~92% | Vegas segments need dashes: shape.path_layer(dasharray=...) (pending). |

**Fill 参数对照**

- `Color`: C (rgb 0..1)
- `Opacity`: o: rows R, G, B: m[c][c] = 1 - o, m[c][4] = o * C_c; alpha row identity
- `Invert`: fill outside a mask -> mask.add_mask(..., invert=True)
- `Fill Mask / All Masks`: mask.add_mask on the layer (mode)
- `Horizontal / Vertical Feather`: mask feather px

**Gradient Ramp 参数对照**

- `Start of Ramp / End of Ramp`: endpoints relative to the rect top-left (px); radial: centre = start, r = |end - start|
- `Start Color / End Color`: stops=[(0, start), (1, end)]
- `Ramp Shape`: Linear Ramp -> gradient_layer; Radial Ramp -> radial_gradient_layer
- `Ramp Scatter`: dither noise: a grain layer at very low opacity (or ignore: <1 code value)
- `Blend With Original`: the effect replaces the layer picture: build the ramp as its own layer clipped to the layer (comp.clip_to_below, pending) or core.matte(ramp, layer); blend % = ramp opacity

**Stroke 参数对照**

- `Path`: d = the mask path as SVG path data (px)
- `Color`: stroke colour
- `Brush Size`: stroke_width = diameter px
- `Brush Hardness`: < 100 %: fx.blur(sigma) on the path layer, sigma ~ (1 - hardness) * size / 4 (estimate)
- `Opacity`: opacity=
- `Start / End`: trim=(start / 100, end / 100), keyed with shape.key_trim
- `Spacing`: <= 15 %: continuous (default); larger: dashed dabs -> shape.path_layer(dasharray=...) (pending)
- `Paint Style`: On Original Image = above the layer; On Transparent = the path layer alone; Reveal Original Image = core.matte(layer, path_layer)

### Keying

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 3 | Advanced Spill Suppressor | 高级溢出抑制器, Spill Suppressor, 溢出抑制 | 原生 | CompositorNodeColorSpill. |  | ~85% |  |
| 3 | Color Key | 颜色键 | 原生 | CompositorNodeChromaMatte or CompositorNodeColorMatte. |  | ~85% |  |
| 3 | Difference Matte | 差值遮罩 | 原生 | CompositorNodeDiffMatte. |  | ~85% |  |
| 3 | Keylight | Keylight (1.2) | 原生 | CompositorNodeKeying (Key Color, Black/White Level, Despill). |  | ~85% |  |
| 3 | Linear Color Key | 线性颜色键 | 原生 | CompositorNodeDistanceMatte. |  | ~85% |  |
| 3 | Luma Key | 亮度键, Extract, 提取 | 原生 | CompositorNodeLumaMatte (Minimum / Maximum). | core.matte(mode="luma") | ~90% |  |

### Matte

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Simple Choker | 简单阻塞工具, Matte Choker, 遮罩阻塞工具 | 工具包 | stylefx comp effect: CompositorNodeDilateErode Type 'Distance' (grey-scale disc min / max) on the alpha, Size = -floor(choke) and -floor(choke) - 1 mixed by ... | fx.simple_choker(choke) | ~93% | Soft edges keep their shape (grey-scale morphology). Tested: edges move by exactly choke px. |
| 3 | Refine Soft Matte | 调整柔和遮罩, Refine Hard Matte, 调整实边遮罩 | 自写 | No native edge-aware matte refinement. |  | ~80% | Guided-filter in numpy via a bake effect. |

### Noise & Grain

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Add Grain | 添加颗粒, Grain | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. 4D Noise Texture with W = Scene Time frame (+ 1000 * seed), blurred for size. | fx.film_grain(intensity, size, softness, saturation, shadows=, midtones=, highlights=, seed=0, animated=1) | ~90% | Statistical match only. AE grain is film-scanned profiles; check by histogram/spectrum, not MAE. |
| 1 | Fractal Noise | 分形杂色, Turbulent Noise, 湍流杂色 | 工具包 | Layer builder (lookfx): node group blender2dkits.fractal_noise (Noise Texture 4D fBM) in the layer material; k2d_kind fractal_noise. | lookfx.fractal_noise_layer(name, rect, fractal_type, contrast, brightness, scale, complexity, sub_influence, sub_scaling, evolution, offset, rotation, invert, seed, colors) + lookfx.key_fractal_noise(L, evolution=, frame=, curve='linear') | ~90% | Blender's noise, so the pattern differs from AE's; contrast / brightness / scale / motion match the look. |
| 2 | Noise | 杂色 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: ShaderNodeTexWhiteNoise per pixel per frame (W = frame), added at Amount. | fx.noise(amount, color_noise=1, clip=1, seed=0, animated=1) | ~90% | White Noise Texture (4D) per integer pixel, W = scene frame (CompositorNodeSceneTime): a new pattern every frame without keys. c += amount * NOISE_GAIN * (u - 0.5), NOISE_GAIN = 1.0 is a guess. |
| 3 | Median | 中间值, Dust & Scratches, 蒙尘与划痕 | 自写 | No native median filter (Despeckle / Bilateral differ). | fx.register (bake) | ~85% | numpy median over a (2r+1)^2 window (sliding views) in a bake effect. |
| 3 | Remove Grain | 移除颗粒, Reduce Noise | 原生 | CompositorNodeDenoise (OIDN) or CompositorNodeBilateralblur. |  | ~80% |  |

**Add Grain 参数对照**

- `Intensity`: intensity (stdev = 0.04 * intensity, a guess)
- `Size`: size px
- `Softness`: softness
- `Saturation`: saturation
- `Tonal weights`: shadows / midtones / highlights
- `Random Seed`: seed
- `Animation Speed 0`: animated=0

**Fractal Noise 参数对照**

- `Fractal Type`: basic / turbulent
- `Contrast / Brightness`: AE numbers
- `Scale`: scale px (= AE %)
- `Complexity`: complexity (Detail = complexity - 1)
- `Sub Influence`: sub_influence %
- `Sub Scaling`: sub_scaling %
- `Evolution`: evolution deg (key it linearly to animate)
- `Offset Turbulence`: offset (x, y) px
- `Rotation`: rotation
- `Invert`: invert
- `Random Seed`: seed

### Perspective

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Drop Shadow | 投影 | 工具包 | Native core: alpha -> colour -> CompositorNodeBlur (calibrated) -> CompositorNodeTranslate -> under the layer. | fx.drop_shadow(dx, dy, blur, color) | ~96% | Geometry and colour exact; Softness->sigma factor is the only unknown. |
| 2 | Bevel Alpha | 斜面 Alpha, Bevel Edges, 边缘斜面 | 工具包 | stylefx comp effect: Gaussian of the alpha (calibrated CompositorNodeBlur) sampled at p -/+ sigma * light vector (two CompositorNodeTranslate) -> s = differe... | fx.bevel_alpha(thickness=2, angle=-60, color='white', intensity=0.4) | ~82% | Gaussian bevel profile (AE's own profile is not public); matches the numpy formula within 0.7 code values. |
| 3 | CC Sphere | CC 球体, CC Cylinder, CC 圆柱体 | 自写 | A real textured UV sphere / cylinder. | gltf.gltf_layer (a 3D scene as a layer) | ~85% | Export / build a sphere with the layer as texture; render as a layer (gltf.gltf_layer) or bake frames. |
| 3 | Radial Shadow | 径向阴影 | 自写 | Shadow scaled away from a point light. | fx.drop_shadow + anim.key_scale on a copy | ~85% | Copy the layer, fill black (fx.color_matrix), scale about the light point by (d + Distance) / d, blur. |

**Drop Shadow 参数对照**

- `Shadow Color`: color (rgb)
- `Opacity`: colour alpha = Opacity / 100 (e.g. 'rgba(0,0,0,.5)')
- `Direction`: AE 0 deg = up, clockwise: dx = Distance * sin(Direction), dy = -Distance * cos(Direction) (screen y down; 135 deg -> down-right)
- `Distance`: see Direction (px)
- `Softness`: blur = sigma = Softness * k. k is NOT known: render a hard vertical edge through the source effect once, read a row, and get sigma with blur.step_sigma(profile); k = sigma / setting. Until then start with k = 0.5 and check by eye.
- `Shadow Only`: not a flag: hide the layer and keep the shadow -> core.matte trick or render the shadow as its own layer (copy of the layer with fx.color_matrix fill + fx.blur, offset)

### Simulation

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | CC Particle World | CC 粒子仿真世界, CC Particle Systems II, CC 粒子系统 II, Particular | 工具包 | Deterministic numpy particle model baked per frame (no native 2D particle look; Blender particles are 3D). | particles.emitter_layer(name, rect, frames, rate=, emitter=, speed=, direction=, spread=, gravity=, life=, size=, color=, shape=, mix=) | ~85% | 3D camera / depth of CC Particle World is not modelled (2D emitter). Look-alike, seed differs. |
| 2 | CC Rainfall | CC 下雨, CC Snowfall, CC 下雪 | 工具包 | Streak particles falling, slight wind angle. | particles.emitter_layer(shape="streak", direction=90+wind, ...) | ~85% |  |
| 3 | Card Dance | 卡片动画, Caustics, 焦散, Foam, 泡沫, Wave World, 波形环境 | 自写 | 3D cards / caustics / foam / wave world have no 2D equivalent. |  | ~70% | GN Instance on Points of planes textured with the layer (Card Dance) or a bake effect. |
| 3 | Particle Playground | 粒子运动场 | 工具包 | Grid / cannon emitters. | particles.emitter_layer | ~80% |  |
| 3 | Shatter | 碎片, CC Pixel Polly, CC 像素多边形 | 自写 | No native 2D shatter. | core.poly_layer per shard + anim keys | ~80% | Voronoi cells (scipy-free: numpy nearest seed) -> one poly_layer per cell textured by core.matte of the layer, animate position / rotation with gravity. |

**CC Particle World 参数对照**

- `Birth Rate`: rate (particles / frame) = Birth Rate * k (AE unit is per second-ish; match the count)
- `Longevity (sec)`: life = Longevity * fps
- `Producer Position / Radius X,Y,Z`: emitter=('rect', ...) or ('point', x, y)
- `Physics: Animation`: Explosive -> direction="radial", spread 360; Direction Axis -> direction / spread
- `Velocity`: speed px / frame (scale unknown: AE world units)
- `Gravity`: gravity px / frame^2
- `Resistance`: drag
- `Particle Type`: Line -> shape='streak'; Faded Sphere -> 'circle' + fx.blur; Textured -> sprite=
- `Birth / Death Size`: size=[(0, birth), (1, death)]
- `Opacity Map`: alpha=[(t, a), ...]
- `Birth / Death Color`: color_life=[(0, c0), (1, c1)]
- `Transfer Mode`: mix='add' for Add, else 'over'

### Stylize

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Chromatic Aberration (RGB split) | 色差, RGB 分离, Channel Shift | 工具包 | Native core: CompositorNodeSeparateColor -> CompositorNodeTranslate per channel -> CompositorNodeCombineColor (the kit does this; not Lens Distortion dispersion). | fx.chromatic_aberration(amount, angle) | ~98% | AE has no single built-in: the usual recipe is three channel copies. Linear split is exact; radial split needs the copy route. |
| 1 | Glow | 发光, Deep Glow, Bloom | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. Luma threshold -> calibrated Gaussian (blur.gaussian) -> x intensity -> add / screen / lighten over the original. (The Glare node cannot follow a radius in px or Glow Dimensions.) | fx.ae_glow(threshold, radius, intensity, softness=0.05, composite='behind', operation='add', colors='original', color_a=, color_b=, dimensions='both') | ~93% | Within 1.9 code values of a true Gaussian of the thresholded picture (tests/lookfx). |
| 1 | Mosaic | 马赛克 | 工具包 | Native core: CompositorNodePixelate (exact block mean, one integer size). | fx.pixelate((cx, cy)) | ~97% | AE fits exactly N blocks across the layer (fractional cell size); the kit needs whole-pixel cells anchored at the frame top-left, so the last column can be narrower. Pick a layer size divisible by the block count. |
| 1 | Posterize | 色调分离 | 工具包 | Native alternative: CompositorNodePosterize (Steps). | fx.posterize(levels) | ~99% | Values exactly on a bin edge may round either way (half-float). |
| 2 | Find Edges | 查找边缘 | 工具包 | stylefx comp effect: CompositorNodePremulKey (To Straight) -> CompositorNodeFilter Type 'Sobel' (or Prewitt / Kirsch / Laplace) on the straight colour -> 1 -... | fx.find_edges(invert=False, blend=0, kernel='sobel') | ~85% | Line strength = the Filter node's raw Sobel response (AE's scale not public); kernel='prewitt' \| 'kirsch' \| 'laplace' too. |
| 2 | Roughen Edges | 毛边 | 工具包 | stylefx comp effect: alpha eroded by border / 2 (CompositorNodeDilateErode Distance) -> displaced by two fBM noises (ShaderNodeTexNoise 4D, amplitude border ... | fx.roughen_edges(border=8, sharpness=1, scale=100, complexity=2, evolution=0, influence=1, offset=(0, 0)) | ~80% | Edge Type Cut only (no Rusty / Spiky colours); the edge is a displaced line, so no detached islands; constants are guesses. |
| 2 | Threshold | 阈值 | 工具包 | Luma > level -> white. | fx.threshold(level, softness=0) | ~98% | AE luma weights assumed Rec.709. |
| 3 | Cartoon | 卡通, Brush Strokes, 画笔描边 | 原生 | CompositorNodeKuwahara (painterly flattening) + fx.posterize + edge lines from Filter Sobel. | fx.posterize | ~75% |  |
| 3 | CC Kaleida | CC 万花筒, Kaleidoscope | 工具包 | stylefx comp effect, one CompositorNodeMapUV warp (bilinear): p - center is folded by the pattern's mirrors (Math Ping-Pong / Round / Arctan2 / Maximum / Min... | fx.kaleida(center=None, size=100, mirroring='flower' \| 'starlish' \| 'square' \| 'diamond' \| 'wheel' \| 'mirror', rotation=0, edge='clip') | ~70% | Look-alike: CC Kaleida's style geometry is not published and its menu has more styles; the six patterns are exact reflection groups named by their look. At rotation 0 the base cell shows the picture itself. Tested against a numpy fold within 0.62 px. |
| 3 | Emboss | 浮雕, Color Emboss, 彩色浮雕 | 工具包 | stylefx comp effect: height = Rec.709 luma of the premultiplied colour; two CompositorNodeTranslate (bilinear, Extend) read it relief px toward and away from... | fx.emboss(direction=45, relief=1, contrast=100, blend=0) | ~85% | EMBOSS_GAIN = 0.5 is a guess (a full black-white step is pure white / black at Contrast 100). Color Emboss is not a separate mode: fx.emboss(..., blend=40..60) keeps the colours under the relief. Tested against numpy within 0.5 code values. |
| 3 | Motion Tile | 动态拼贴 | 工具包 | stylefx comp effect, one CompositorNodeMapUV warp (bilinear): the box (default the frame; AE: the layer) is scaled into a tile of tile_width % x tile_height ... | fx.motion_tile(center=None, tile_width=100, tile_height=100, output_width=100, output_height=100, mirror_edges=False, phase=0, horizontal_phase_shift=False, box=None) | ~95% | Phase and output-area semantics follow Skia's open-source Lottie MotionTileEffect. box=(x, y, w, h) gives a layer smaller than the frame its bounds (default the frame). The comp stage works on the frame: output > 100 % fills around the layer up to the frame edge, not beyond; for a larger canvas use comp.precomp(..., size=, mode='render') and move that layer (tested). Tested against the formula within 0.5 px. |
| 3 | Scatter | 散布 | 原生 | CompositorNodeDisplace driven by ShaderNodeTexWhiteNoise (px jitter). |  | ~85% |  |
| 3 | Strobe Light | 闪光灯, Flicker | 工具包 | Keyed fill / opacity on every n-th frame (hard cuts). | core.key_table(layer, "opacity", {frame: value}) / core.show | ~97% |  |

**Chromatic Aberration (RGB split) 参数对照**

- `per-channel Transform position (AE recipe: Shift Channels + Transform on R and B copies)`: amount = |offset| px, angle = direction (red goes -amount, blue +amount)
- `radial (scale-based) split`: not this effect: scale R / B copies about the centre (anim.key_scale on channel copies via fx.color_matrix isolation + blend "screen")

**Glow 参数对照**

- `Glow Threshold`: threshold = % / 100 (luma of the straight colour)
- `Glow Radius`: radius (sigma = 0.5 * radius, GLOW_SIGMA_PER_RADIUS, a guess)
- `Glow Intensity`: intensity
- `Composite Original`: 'behind' / 'on_top' / 'none'
- `Glow Operation`: operation 'add' / 'screen' / 'lighten'
- `Glow Colors`: colors='original' or 'ab' with color_a / color_b
- `Glow Dimensions`: dimensions
- `Glow Based On Alpha`: fx.glow
- `Color Looping`: not supported

**Mosaic 参数对照**

- `Horizontal Blocks / Vertical Blocks`: cx = round(W_layer / blocks_h), cy = round(H_layer / blocks_v) (px)
- `Sharp Colors`: Off = cell mean (the kit); On = centre sample -> custom (bake) or accept the mean

**Posterize 参数对照**

- `Level`: levels = Level (AE: c = floor(c * N) / (N - 1), clamped: the kit formula)

### Time

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Echo | 残影, Trails | 工具包 | No native temporal access in the compositor: N time-shifted copies of the source, each faded, composited with the operator. | comp.precomp(name, build, rect, frames, offset=-k*dt) per echo; sequence.sequence_layer(offset=) for image sequences; video.video_layer(offset=) | ~95% | Exact for keyed layers (keys shifted) and sequences; use blend='add' for AE's Add operator. |
| 1 | Posterize Time | 色调分离时间 | 工具包 | F-curve Stepped Interpolation modifier (k2d_posterize_time) on every keyed curve of the layer, its pivot, material and effect parameters; frame_step = scene fps / fps. | motionfx.posterize_time(L, fps, offset=None); fps=None removes it | ~98% | Video / sequence layers: the source frame index must be stepped too -> video.timeline / sequence.timeline with a stepped mapping (round down to the step). |
| 3 | Datamosh | 数据抹除 | 自写 | Propagate stale image blocks with motion from subsequent frames. |  | ~95% | Decode consecutive frames, estimate block motion, then warp the last retained image recursively until the next reset. Import the baked sequence with sequence.sequence_layer. |
| 3 | Time Displacement | 时间置换 | 自写 | Per-pixel time offset needs many source frames at once. | fx.register (bake) reading neighbour frames | ~90% | Bake effect: load the source sequence frames f - maxshift .. f, pick per pixel by the map value. |
| 3 | Timewarp | 时间扭曲, Pixel Motion Blur, 像素运动模糊 | 自写 | Optical-flow retiming is not native. |  | ~80% | Frame blending (mean of neighbour frames) in a bake effect; real flow needs an external tool. |

**Echo 参数对照**

- `Echo Time (seconds)`: dt_frames = Echo Time * fps (negative = past -> offset each copy by -k * dt)
- `Number Of Echoes`: N copies k = 1..N (plus the original)
- `Starting Intensity`: I0: opacity of the original
- `Decay`: copy k opacity = I0 * Decay^k
- `Echo Operator`: Add -> blend='screen' approximates (no 'add' blend in the kit: see Layer > Add); Maximum -> 'lighten'; Minimum -> 'darken'; Screen -> 'screen'; Composite In Back -> z below, normal; Composite In Front -> z above, normal; Blend -> each copy opacity 1/(N+1)

**Posterize Time 参数对照**

- `Frame Rate`: fps (frame_step = scene fps / fps, offset = scene start)

### Transition

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Dissolve (texture threshold) | Dissolve, 溶解, Turbulent Displace + Threshold, Textured Linear Wipe, CC Image Wipe with noise, dissolve shader, Unity dissolve shader, Unreal dissolve material, burn dissolve, 烧纸, 水墨溶解, 能量消散 | 工具包 | Map UV samples each texture independently. Smoothstep the signed threshold distance, multiply premultiplied RGBA. | fx.dissolve(...) / dissolvefx.dissolve_layer(...) | ~95% | Estimated from the game threshold formula; AE feather depends on the local texture slope. See Gradient Wipe for AE completion. sRGB decoding changes coverage compared with raw Non-Color samples. |
| 1 | Linear Wipe | 线性擦除 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultiplied RGBA by a coverage, so it works on layers, groups, adjustment layers and precomps. completion 0..100 keyable; 0 % untouched, 100 % fully transparent. | fx.linear_wipe(completion, angle=90, feather=0, box=None)  (one plain layer: mask.add_mask(L, 'gradient') is cheaper) | ~98% | Half-alpha line within 0.01 px of the formula (tests/wipes). The wipe uses the frame or a static box=, not the layer's live bounds. |
| 1 | Radial Wipe | 径向擦除, Clock Wipe | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultiplied RGBA by a coverage, so it works on layers, groups, adjustment layers and precomps. completion 0..100 keyable; 0 % untouched, 100 % fully transparent. | fx.radial_wipe(completion, start_angle=0, center=(x, y), wipe='clockwise', feather=0) | ~97% | Visible sector = 360 * (1 - c) within 0.002 (tests/wipes). |
| 1 | Venetian Blinds | 百叶窗 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultiplied RGBA by a coverage, so it works on layers, groups, adjustment layers and precomps. completion 0..100 keyable; 0 % untouched, 100 % fully transparent. | fx.venetian_blinds(completion, direction=0, width=10, feather=0) | ~96% | Stripe period = width exactly. Direction 0 orientation not checked against AE. |
| 2 | Block Dissolve | 块溶解 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.block_dissolve(completion, block_width, block_height, feather=0, soft_edges=False, seed=0) | ~92% | One White Noise value per block (seeded): monotone, deterministic, the count is about c (binomial), and the order differs from AE's. |
| 2 | Gradient Wipe | 渐变擦除, CC Image Wipe, CC 图像擦除 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.gradient_wipe(completion, softness, gradient=map \| 'linear' \| 'radial', invert=False); a layer as the gradient: wipes.gradient_wipe_layer(target, grad_layer, ...) | ~97% |  |
| 2 | Iris Wipe | 光圈擦除 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.iris_wipe(completion, center=(x, y), feather=0, points=0, rotation=0, invert=False) | ~95% |  |
| 3 | Card Wipe | 卡片擦除 | 自写 | 3D flipping cards. |  | ~80% | Grid of image_layers (one per card) cropped from the layer, flip via anim.key_scale x through 0 with a swap to the back image at the midpoint; staggered (anim.stagger). |
| 3 | CC Grid Wipe | CC 网格擦除 | 工具包 | Cells revealed in order: mask.bars_layer + keyed window, or per-cell rects. | mask.bars_layer; Mask.key_window | ~88% |  |
| 3 | CC Jaws | CC 锯齿 | 自写 | Zig-zag split halves sliding apart. | core.poly_layer mattes + core.key_position | ~88% | Two zig-zag polygons as mattes of two copies, slide apart. |
| 3 | CC Radial ScaleWipe | CC 径向缩放擦除, CC Light Wipe, CC 光线擦除 | 工具包 | Expanding circle matte (mask.ellipse keyed W/H). | fx.iris_wipe(completion, center, feather)  (also on groups) | ~88% |  |
| 3 | CC Twister | CC 扭曲 | 自写 | Twisting 3D strip. |  | ~70% | Row-wise horizontal scale = cos(twist(y)) with a back-face swap: bake effect. |

**Dissolve (texture threshold)**

1. Before the reveal, add fx.dissolve(texture, mask=mask, disturb=flow) with measured sharpness, rim_width and rim_color.
2. Across the transition, use fx.Handle.key on threshold. The mask multiplies threshold coverage from the dissolve texture.
3. During edge breakup, key rim_intensity and disturb_strength_u/v on the same handle for rim light and UV disturbance.

**Dissolve (texture threshold) 参数对照**

- `Threshold Level / _DissolveThreshold / Cutoff`: threshold (8-bit levels / 255)
- `Turbulent Displace Amount / Size`: disturb_strength in UV units / disturb_scale (inverse feature size)
- `Linear Wipe Feather / EdgeSharp`: sharpness; grey transition width = 0.44 / max(1, sharpness)
- `EdgeWidth / EdgeColor`: rim_width in grey levels 0..1 / rim_color
- `DissolveTex ST`: dissolve_scale, dissolve_offset (v up)
- `Disturb/Flow map strength`: disturb_strength=(u, v), sampled from RG minus 0.5

**Linear Wipe 参数对照**

- `Transition Completion`: completion (percent, keyable)
- `Wipe Angle`: angle deg, AE convention (90 = left -> right, 0 = bottom -> top)
- `Feather`: feather px (linear ramp width)

**Radial Wipe 参数对照**

- `Transition Completion`: completion
- `Start Angle`: start_angle deg (0 = 12 o'clock)
- `Wipe Center`: center px (None = box centre)
- `Wipe`: wipe 'clockwise' / 'counterclockwise' / 'both'
- `Feather`: feather px along the arc

**Venetian Blinds 参数对照**

- `Transition Completion`: completion
- `Direction`: direction deg (Linear Wipe convention; 0 = horizontal stripes, assumed to match AE)
- `Width`: width px (stripe period)
- `Feather`: feather px

### Layer

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | 3D Camera parallax | 3D 摄像机, Camera, 摄像机, Parallax, 视差 | 工具包 | Multiplane: one 2D transform per layer from a virtual camera (no true perspective). | anim.parallax([(layer, factor), ...], camera_keys=[(frame, pan_x, pan_y, zoom, curve)]) | ~95% | Exact for camera moves parallel to the layers. Use layer3d.scene_layer for perspective, real depth of field and camera_dolly_zoom, or gltf.gltf_layer for an imported scene. |
| 1 | Add (Linear Dodge) blend | 相加, 线性减淡, Linear Dodge, Plus Lighter | 工具包 | A Mix node blend 'ADD' (clamped at 1) in the layer's compositor blend step: min(1, backdrop + source), mixed by the source alpha. | blend='add' on any layer or group (aliases 'linear-dodge', 'plus-lighter') | ~98% | Very common in MG (glows, light leaks, particles). tests/blend_modes: max err 0.64 code values vs numpy min(1, b + s). Linear Burn / Subtract are still custom. |
| 1 | Adjustment Layer | 调整图层 | 工具包 | A group of everything below (same parent) with the effect stack on the group. | comp.adjustment_layer(name, z, effects=[...], blur=, opacity=) | ~98% |  |
| 1 | Blending Modes | 混合模式, Blend Mode, Transfer Mode | 工具包 | The 16 W3C modes are built as compositor Mix nodes / node groups on code values (core). | blend='multiply' \| 'screen' \| 'overlay' \| 'darken' \| 'lighten' \| 'color-dodge' \| 'color-burn' \| 'hard-light' \| 'soft-light' \| 'difference' \| 'exclusion' \| 'hue' \| 'saturation' \| 'color' \| 'luminosity' (core.norm_blend) | ~98% | AE Soft Light is close to, not identical with, W3C soft-light; Hue/Saturation/Color/Luminosity use the same Lum weights (.3, .59, .11) family. 8/16 bpc AE blends on code values like the kit. |
| 1 | Easy Ease | 缓动, F9, Easy Ease In, Easy Ease Out | 工具包 | CSS cubic-bezier on the F-curve handles (exact solve). | anim.ease(target, prop, keys, curve='easy-ease') | ~99% | Exact for 1D properties. AE spatial position paths with roving / curved motion paths: also key the path shape. |
| 1 | Masks | 蒙版, Mask | 工具包 | Shader masks on the layer alpha. | mask.add_mask(L, kind="rect" \| "ellipse" \| "polygon" \| "gradient", mode=, feather=, invert=) | ~97% | Rect / ellipse params and feather / offset / opacity / expansion are keyable (Mask.key); polygon shape is baked once (static). Expansion: rect and polygon = signed distance minus E (true offset curve, convex corners round off), ellipse = both radii + E (stays an ellipse). |
| 1 | Motion Blur | 运动模糊, Motion Blur switch | 工具包 | Eevee's own motion blur (scene.render.use_motion_blur, motion_blur_shutter = angle / 360, position START / CENTER / END), per layer through ViewLayer.use_motion_blur: the switch gives the layer its own view layer. | motionfx.motion_blur(layer_or_None, shutter_angle=180, shutter_phase=None, samples=16, steps=1) | ~92% | Measured: a bar moving 40 px/frame gets a 20 px ramp at 180 deg (tests/motionfx). Blurs object / rig motion (and keyed material values with steps > 1); keyed compositor parameters are not blurred. Shutter is scene-wide. |
| 1 | Precompose | 预合成, Precomp, Pre-compose | 工具包 | Group = composite then treat as one layer. With its own time: comp.precomp. | core.group(name, layers) (no own timeline); comp.precomp(name, build, rect, frames, offset=, speed=, loop=) | ~99% |  |
| 1 | Track Matte | 轨道遮罩, Track Matte (Alpha / Luma) | 工具包 | The source layer's alpha / luma multiplies the target (core). | core.matte(target, source, mode="alpha" \| "alpha_inverted" \| "luma" \| "luma_inverted") | ~99% | Luma = Rec.709 of the premultiplied colour over black (AE uses the same for 8/16 bpc as far as known). |
| 2 | Inner Shadow (Layer Style) | 内阴影, Inner Glow, 内发光 | 工具包 | stylefx comp effect: 1 - alpha -> CompositorNodeTranslate (away from the light) -> CompositorNodeDilateErode Distance (choke spread) -> calibrated Compositor... | fx.inner_shadow(distance=5, angle=120, size=5, choke=0, color='black', opacity=75, blend_mode='multiply') | ~92% | Global Light, Contour and Noise not modelled. Defaults are the AE ones. |
| 2 | Outer Glow (Layer Style) | 外发光 | 工具包 | Coloured blurred alpha under the layer. | fx.glow(blur, color, strength) | ~93% |  |
| 2 | Parenting | 父级, Parent, Null Object, 空对象 | 工具包 | Native object parenting (obj.parent + matrix_parent_inverse = keep transform at `frame`): parent object -> child.xform (anim.rig pivot) -> child. | anim.parent(child, parent_obj, frame=None, anchor=None); anim.parent_of(child); anim.parent(child, None) detaches | ~98% | Child follows the parent's whole world transform (anim.key_* pivot, core.key_position, groups, parallax); its own anim.key_* keep working (in frame px of the parent's pose at the parenting frame). A grouped child needs a parent inside the same group; call core.group / anim.parallax on the child before parent. Opacity / visibility are not inherited (as in AE). |
| 2 | Stroke (Layer Style) | 描边（图层样式）, Outline | 工具包 | Dilated alpha minus alpha, filled with the colour, under / over the layer. | fx.morphology(radius, "dilate") on a filled copy | ~93% |  |
| 2 | Time Remapping | 时间重映射, Time Remap, Time Stretch, 时间伸缩, Time-Reverse Layer, 时间反向图层 | 工具包 | Precomp frame index as a function of time. | comp.precomp(..., speed=, offset=) for linear; per-frame table via comp.precomp(frames=) + sequence | ~95% | Non-linear remap: render the precomp once (frames), then sequence_layer with numbers mapped per frame. |
| 3 | Auto-Orient | 自动定向, Orient Along Path | 原生 | Constraint FOLLOW_PATH with use_curve_follow, or anim.follow_path(orient=True). | anim.follow_path(layer, d, frames, orient=True) | ~95% |  |
| 3 | Color Overlay (Layer Style) | 颜色叠加 | 工具包 | = Fill effect. | fx.color_matrix(matrix) | ~99% |  |
| 3 | Gradient Overlay (Layer Style) | 渐变叠加 | 工具包 | Gradient layer clipped to the layer. | core.gradient_layer + core.matte(grad, layer) | ~97% |  |

**3D Camera parallax 参数对照**

- `layer Z position`: factor f = zoom / (zoom + z) relative to the focus plane (z = 0 -> f = 1; far layers f < 1)
- `Camera position (pan)`: pan_x, pan_y px
- `Camera Zoom / dolly`: zoom ratio (Z)
- `Depth of Field`: per-layer fx.blur with sigma growing with |z - focus| (blur.face_referenced_sigma)

**Add (Linear Dodge) blend 参数对照**

- `Mode Add`: blend='add'
- `Opacity`: opacity= (or key_opacity); the add is mixed by alpha

**Adjustment Layer 参数对照**

- `effects`: the AE effects in order -> fx list
- `Opacity`: opacity= (mix adjusted vs not, AE meaning)
- `Mask on the adjustment layer`: mask the group result (mask.add_mask on a copy / core.matte)

**Blending Modes 参数对照**

- `Normal / Multiply / Screen / Overlay / Darken / Lighten / Difference / Exclusion`: same name
- `Color Dodge / Color Burn / Hard Light / Soft Light / Hue / Saturation / Color / Luminosity`: same name (AE 'Classic Color Dodge/Burn' differ slightly)
- `Add / Linear Dodge`: blend='add' (aliases 'linear-dodge', 'plus-lighter')
- `Linear Burn / Vivid Light / Linear Light / Pin Light / Hard Mix / Subtract / Divide / Darker Color / Lighter Color / Dissolve / Silhouette / Stencil`: not in the kit (custom); Stencil / Silhouette = core.matte on everything below

**Easy Ease 参数对照**

- `Easy Ease (both)`: curve='easy-ease'
- `Easy Ease In (Shift+F9)`: curve='easy-ease-in' on the preceding key
- `Easy Ease Out (Ctrl+Shift+F9)`: curve='easy-ease-out' on the selected key
- `Graph Editor speed / influence`: curves.ae_ease(out_influence, in_influence, out_speed, in_speed, value_delta, duration_frames, fps)

**Masks 参数对照**

- `Mask Path`: polygon points px (static) / rect / ellipse
- `Mask Feather`: feather= px
- `Mask Opacity`: opacity=
- `Mask Expansion`: expansion= px (rect / ellipse / polygon; > 0 grows, < 0 shrinks), keyed with Mask.key_expansion
- `Mode Add / Subtract / Intersect / Difference`: mode='add' / 'subtract' / 'intersect' / 'exclude'
- `Inverted`: invert=True
- `Mask Path animation`: custom: see custom_hint

**Motion Blur 参数对照**

- `Shutter Angle`: shutter_angle
- `Shutter Phase`: shutter_phase (0 / -angle/2 / -angle only)
- `Samples Per Frame`: steps
- `Motion Blur switch`: target layer (None = whole frame)

**Precompose 参数对照**

- `Collapse Transformations`: core.group keeps layers live (similar); precomp renders a sub-scene
- `Time stretch / start offset`: precomp speed= / offset= / start=

**Track Matte 参数对照**

- `Alpha Matte`: mode="alpha"
- `Alpha Inverted Matte`: mode="alpha_inverted"
- `Luma Matte`: mode="luma"
- `Luma Inverted Matte`: mode="luma_inverted"
- `matte layer visibility (eye off)`: show_source=False (default)

### Shape operators

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Path keyframes (shape morph) | 路径关键帧, 路径变形, 形状变形, Shape Morph, Mask Path keyframes | 工具包 | Python on the SVG path data: both key shapes flattened onto one arc-length parameter (every point of both kept, so corners stay sharp), start point and direction of the second picked by the smallest total squared move (128 start points x 2 directions for closed paths); the in-between shape at the eased progress (curves.value) is baked as one shape.path_layer per frame, shown with core.show. Extra subpaths shrink to / grow from the centre of their outline. | pathops.morph_path(d_a, d_b, t, points=None, align=True); animated: pathops.morph_path_frames(name, [(frame, d), ...], frames=None, curve='linear' \| 'ease-in-out' \| [one per segment], fill=, stroke=, z=) | ~85% | t = 0 / 1 give the key shapes unchanged; in-between shapes are polylines within 0.05 px. Subpaths pair in order. One bake per frame (step=2 animates on twos). Use the frame layers as a track matte for an animated free-form mask. |
| 1 | Repeater | 中继器 | 工具包 | N copies with a compounding transform; plain Python loop over layer calls. | loop: shape.path_layer(...) + anim.key_position / key_scale / key_rotation per copy | ~99% | Exact: AE Repeater is the matrix power T^i about the anchor; compute each copy's matrix in Python and set position / rotation / scale from it. |
| 1 | Trim Paths | 修剪路径, Trim Path | 工具包 | Stroke drawn between two arc-length fractions (exact coverage shader, no re-bake). Start / End / Offset are custom props driven into the path node group; the offset interval wraps past the path end back to the start (one closed subpath: measured around the loop, no seam, no extra cap; open path: two pieces, each capped). | shape.path_layer(..., trim=(s, e), trim_offset=o); shape.key_trim(layer, start, end, frame, curve=); shape.key_trim_offset(layer, offset_turns, frame, curve=) | ~98% | Ends take the layer linecap like AE's stroke cap. Start > End: swapped as AE does once the layer uses the offset (trim_offset or key_trim_offset); a layer without it keeps the old trim, which draws nothing then. Measured vs exact stroke geometry (tests/shape): no gap / extra cap, edge mean 0.04-1.42 code values. |
| 2 | Gradient Fill | 渐变填充, Gradient Stroke, 渐变描边 | 工具包 | SVG linear / radial gradient paint. | shape.path_layer(fill=shape.linear(p1, p2, stops) \| shape.radial(center, r, stops)) | ~98% |  |
| 2 | Merge Paths | 合并路径 | 工具包 | Add / Exclude = concatenated subpaths with fill_rule; Subtract / Intersect = masks between two path layers. | shape.path_layer(d=d1 + " " + d2, fill_rule="nonzero" \| "evenodd"); core.matte(a, b, "alpha" \| "alpha_inverted") | ~97% |  |
| 2 | Offset Paths | 位移路径, Offset Path | 工具包 | Python vector offset of the SVG path data before shape.path_layer bakes it (Clipper-style: raw offset, split at self-intersections, keep the positive-winding... | shape.path_layer(name, pathops.offset_path(d, amount, join='miter' \| 'round' \| 'bevel', miter_limit=4.0, fill_rule='nonzero'), ...) | ~96% | Each closed contour offset on its own (like AE). Open subpaths become the closed outline at \|amount\| (round caps for 'round', flat otherwise; follows Illustrator, AE undocumented). Result is a polyline (round joins within 0.005 px). Animated Amount: pathops.path_frames(name, lambda f: pathops.offset_path(d, a(f)), (first, last), ...). |
| 2 | Round Corners | 圆角 | 工具包 | Python rewrite of the SVG path data: each line-line corner becomes an SVG arc A r r, then shape.path_layer. | shape.path_layer(name, pathops.round_corners(d, radius), ...) | ~96% | Curved segments and corners next to them are left as they are. Animated Radius: pathops.path_frames. |
| 2 | Stroke Dashes | 虚线, Dashes | 工具包 | SVG stroke-dasharray on the path layer. | shape.path_layer(..., dasharray=[dash, gap, ...], dashoffset=); shape.key_dash_offset | ~97% |  |
| 2 | Wiggle Paths | 摆动路径, Wiggle Path | 工具包 | Python 2D gradient noise on subdivided path points, one baked shape.path_layer per frame shown with core.show (wiggle_path_frames). Exact AA of the path laye... | pathops.wiggle_path(d, size, detail, frame, fps=None, wiggles_per_second=2, seed=0, smooth=False, correlation=0.5, temporal_phase=0, spatial_phase=0); animated: pathops.wiggle_path_frames(name, d, (first, last), size, detail, wiggles_per_second=, seed=, ..., fill=, stroke=, z=) | ~88% | Noise differs from AE's (size, speed, correlation look the same). step=2 animates on twos; group=True wraps the frame layers in one core.group. |
| 2 | Zig Zag | 锯齿, ZigZag | 工具包 | Python: ridges points per segment (equal arc length), all points pushed alternately +-size along the normal; Smooth = Catmull-Rom cubics; then shape.path_lay... | shape.path_layer(name, pathops.zig_zag(d, size, ridges, smooth=False), ...) | ~92% | Vertices alternate too (normal = bisector at a corner). Animated Size: pathops.path_frames. |
| 3 | Pucker & Bloat | 收缩和膨胀 | 工具包 | Python on the SVG path data before shape.path_layer bakes it: every subpath as AE-style cubics (straight segments keep their handles on the vertices, arcs sp... | shape.path_layer(name, pathops.pucker_bloat(d, amount), ...) | ~95% | Each subpath (an AE path) gets its own centre; output is cubics. Animated Amount: pathops.path_frames(name, lambda f: pathops.pucker_bloat(d, a(f)), (first, last), ...). |
| 3 | Twist | 扭转 | 工具包 | Python on the SVG path data before shape.path_layer bakes it: the path is flattened and split adaptively (twisted chords within 0.05 px), every point turns a... | shape.path_layer(name, pathops.twist_path(d, angle, center=None), ...) | ~85% | Falloff linear in distance with R = the farthest point: our guess (AE does not publish it). Result is a polyline. Animated Angle: pathops.path_frames(name, lambda f: pathops.twist_path(d, a(f)), (first, last), ...). |

**Path keyframes (shape morph) 参数对照**

- `Path keyframes`: keys=[(frame, d), ...] (SVG path data, px)
- `Keyframe easing`: curve= any kit curve name, or a list with one per segment; Hold = curve='step'
- `First Vertex`: align=True picks the start / direction automatically; align=False keeps each path's own start
- `Vertex count`: points=None keeps every vertex of both shapes; points=N resamples both to N

**Repeater 参数对照**

- `Copies`: N
- `Offset`: start index o (copy i uses i + o)
- `Composite`: Above -> copy i z = base + i * 0.001; Below -> base - i * 0.001
- `Transform: Anchor Point`: anchor= of every copy
- `Transform: Position`: copy i offset = (i + o) * P (applied in the rotated frame: compose T^i)
- `Transform: Scale`: copy i scale = S^(i+o) (per axis, as fractions)
- `Transform: Rotation`: copy i rotation = (i + o) * R deg (clockwise)
- `Start / End Opacity`: copy i opacity = lerp(Start, End, i / (N - 1)) / 100

**Trim Paths 参数对照**

- `Start / End (%)`: start = Start / 100, end = End / 100 (key both with the AE easing)
- `Offset (deg)`: trim_offset = Offset / 360 (turns, any size, negative runs backwards), keyed with shape.key_trim_offset; wraps around the path end
- `Trim Multiple Shapes`: Individually -> one path_layer with all subpaths (concatenated length, in the order of d); Simultaneously -> one path_layer per subpath with the same trim / offset keys

### Text

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Range Selector | 范围选择器, Range Selector (Characters) | 工具包 | Amount per character from Start / End / Offset and Shape; turn it into per-glyph delays or values. | text.key_glyphs(glyphs, fn, start, every, order); anim.stagger_frames(n, every, start, order, seed) | ~96% | A cascade (Offset keyed 0 -> 100 with Square shape) is exactly 'glyph i starts at start + i * every' with every = duration / N: use text.key_glyphs / anim.stagger. Formulas for Ramp / Triangle shapes are the common reading of AE, check one frame. |
| 1 | Text Animator (per-character Position / Scale / Rotation / Opacity) | 文本动画制作工具, Animator, 动画制作工具, Per-character animation, 逐字动画 | 工具包 | One layer per glyph at its laid-out position, each keyed with a delay. | text.glyph_layers(name, text, ...) + text.key_glyphs(glyphs, fn, start, every, order) / anim.stagger | ~95% | Glyph-level layers keep the font's look; kerning is not applied in per-glyph layouts (same as reveal). |
| 1 | Typewriter | 打字机, Type on, 打字效果 | 工具包 | One layer, first n characters shown (keyed reveal). | text.type_on(layer, start, chars_per_frame); text.set_reveal(layer, {frame: n}) | ~99% | No kerning in reveal layouts (as documented in text.md). |
| 2 | Character Offset (decoder / scramble) | 字符位移, Decoder, 解码效果 | 工具包 | Random-character strings per frame resolving into the final text. | text.set_body(layer, {frame: scrambled}) | ~97% | Build the table in Python: character i shows random glyphs until frame start + i * every. |
| 2 | Per-character Blur | 逐字模糊, Blur animator | 工具包 | Glyph layers each with a keyed fx.blur. | text.glyph_layers + fx.blur per glyph + text.key_glyphs | ~95% |  |
| 2 | Source Text keyframes | 源文本 | 工具包 | A per-frame string table on one layer. | text.set_body(layer, {frame: "text"}) | ~99% |  |
| 2 | Text on a Path | 路径文本, Path Options, 路径选项 | 工具包 | Text laid along a curve. | text.text_layer(..., curve=points); text.arc_curve | ~95% | Animated First Margin (text sliding along the path) needs per-frame layout: text.glyph_layers + anim.follow_path (pending). |
| 2 | Tracking animation | 字符间距动画, Tracking | 工具包 | Glyph layers moved apart: glyph i offset by i * tracking. | text.glyph_layers + anim.key_position | ~96% |  |
| 2 | Wiggly Selector | 摆动选择器 | 工具包 | Per-glyph noise on the animated values. | anim.wiggle(target, prop, amplitude, frequency, seed=i) per glyph | ~88% | Noise basis differs; look match. |

**Range Selector 参数对照**

- `Start / End / Offset (%)`: N units (characters / words / lines). Unit i covers [i, i+1); selection window [s, e] = [(Start + Offset) / 100 * N, (End + Offset) / 100 * N]
- `Shape`: Square: amount_i = clamp(e - i) * clamp(i + 1 - s) (overlap fraction); Ramp Up: amount = clamp((i + .5 - s) / (e - s)); Ramp Down: 1 - Ramp Up; Triangle: 1 - |2 t - 1|; Round: sqrt(1 - (2 t - 1)^2); Smooth: smoothstep(t) with t = (i + .5 - s) / (e - s)
- `Ease High / Ease Low`: remap amount through a bezier (ease)
- `Mode`: Add / Subtract / Intersect ... between selectors
- `Based On`: Characters / Characters Excluding Spaces / Words / Lines
- `Order Randomize / Random Seed`: order='random', seed
- `Amount`: scales every property value

**Text Animator (per-character Position / Scale / Rotation / Opacity) 参数对照**

- `Position`: per glyph anim.key_position offset from its rest place
- `Scale`: anim.key_scale about the glyph anchor (Anchor Point Grouping: Character)
- `Rotation`: anim.key_rotation
- `Opacity`: core.key_opacity
- `Fill / Stroke Color`: fx.color_matrix per glyph (keyed)
- `Tracking Amount`: shift glyph i by i * t px
- `Anchor Point Grouping`: Character -> glyph boxes; Word / Line -> group glyphs (core.group) first

**Typewriter 参数对照**

- `Range Selector Start keyed 0 -> 100 with Opacity 0 (Square)`: chars_per_frame = N / duration_frames
- `Cursor`: a separate text / color layer keyed to the glyph box x (text.glyph_boxes)

### Expressions

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | loopOut('cycle') | 循环, loopOut, loopOut('pingpong'), loopOut('offset') | 工具包 | F-curve modifier CYCLES: mode_after 'REPEAT' (cycle), 'MIRROR' (pingpong), 'REPEAT_OFFSET' (offset); 'continue' = F-curve extrapolation 'LINEAR'. | anim.loop(target, prop, mode='repeat' \| 'pingpong' \| 'offset') | ~99% | Exact for keyed values. |
| 1 | wiggle(freq, amp) | 摆动, wiggle | 工具包 | F-curve modifier NOISE on the property's F-curve(s): blend_type 'ADD', scale = fps / freq, strength = 2 * amp, depth = octaves - 1, phase = per-axis seed, offset. | anim.wiggle(target, prop, amplitude, frequency, seed=, octaves=, amp_mult=) | ~88% | Statistical match (same frequency and amplitude); the exact path differs. anim.wiggle may bake its own noise for an exact AE-like curve. |
| 2 | Inertial bounce / overshoot | 弹性, bounce, overshoot, 惯性回弹 | 工具包 | Bake the exact expression formula per frame: v + amp * sin(freq * t * 2 pi) / exp(decay * t) after the last key. | anim.ease(target, prop, keys, curve='elastic-out') for editable oscillation; easing.key(target, prop, frames, fn) for the exact expression | ~99% | Native elastic oscillates within a keyed segment. AE expressions can derive amplitude from incoming velocity and continue beyond the last key. The fidelity estimate applies to the baked expression. |
| 2 | linear() / ease() | linear, ease, easeIn, easeOut, 插值表达式 | 工具包 | Remotion-style interpolate baked per frame. | easing.key_interpolate(target, prop, frame_range, input_range, output_range, easing=) | ~97% |  |
| 2 | loopIn('cycle') | loopIn | 工具包 | F-curve modifier CYCLES mode_before (same values as loopOut). | anim.loop(target, prop, mode=None, before='repeat' \| 'offset' \| 'pingpong', before_count=None) | ~99% | before_count = plays before the first key including the first (None = forever). loop_info reports 'before' / 'before_count'. |
| 2 | posterizeTime(fps) | posterizeTime | 工具包 | F-curve modifier STEPPED frame_step = scene fps / fps. | motionfx.posterize_time(L, fps, offset=None) | ~99% |  |
| 2 | valueAtTime(time - delay) | 延时, delay, valueAtTime | 工具包 | Bake f(t - d) per frame, or copy and shift the keys. | easing.key(target, prop, frames, fn) | ~99% |  |
| 3 | Math.sin oscillation | 正弦, sin | 原生 | F-curve modifier FNGENERATOR function_type 'SIN': amplitude, phase_multiplier = 2 pi f / fps, phase_offset, value_offset. |  | ~99% |  |
| 3 | random() / seedRandom() | random, seedRandom, 随机 | 工具包 | Python random values baked as keys. | core.key_table | ~97% | Values differ from AE's generator; distribution matches. |
| 3 | smooth() | smooth | 原生 | F-curve modifier SMOOTH (sigma, filter_width). |  | ~92% |  |
| 3 | time * n | time*, 匀速旋转 | 原生 | Linear F-curve with extrapolation 'LINEAR', or F-curve modifier GENERATOR (poly order 1). |  | ~99% |  |

**loopOut('cycle') 参数对照**

- `type`: cycle -> REPEAT; pingpong -> MIRROR; offset -> REPEAT_OFFSET; continue -> fcurve.extrapolation = 'LINEAR'
- `numKeyframes`: restrict the cycle range: use_restricted_range / frame_start on the modifier, or key only the last n keys in a separate F-curve

**wiggle(freq, amp) 参数对照**

- `freq`: scale = fps / freq (frames per noise period)
- `amp`: strength = 2 * amp (Blender noise is about +-strength/2; check the max excursion once)
- `octaves`: depth = octaves - 1
- `amp_mult`: roughness
- `t (time)`: not supported (noise runs on the frame)

### Animation

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Camera Shake | 摄像机抖动 | 工具包 | Apply position and rotation noise to a rigged group. | anim.shake(target, amplitude_px, rotation_deg=0, frequency=2, seed=0) / anim.wiggle | ~95% |  |

### Material

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 3 | Iridescent / Holographic | Iridescent, Holographic, 虹彩 | 原生 | Render a lit thin-film surface at the measured angles. |  | ~95% | Set thin-film thickness and IOR on a Principled material. Animate the view or light and composite the RGBA sequence over the art. |

### Technique

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | 3D layer over 2D | 三维叠二维, Water, Water Surface, Glass, Refraction, Glass/Refraction, Volume, Fog, Cloud, Volume/Fog/Cloud, Depth of Field | 工具包 | Composite a perspective RGBA pass over the graphic plate. | core.image_layer + layer3d.scene_layer (or gltf.gltf_layer for an imported scene) | ~95% |  |
| 2 | Dolly zoom (vertigo) | Dolly zoom, Vertigo, 滑动变焦 | 工具包 | Hold the subject size while the background grows faster. | layer3d.camera_dolly_zoom + layer3d.scene_layer | ~95% |  |
| 2 | Glitch block deletion | 块状缺失 | 工具包 | Cut rectangular holes in the affected layer. | mask.add_mask | ~95% |  |
| 2 | Luma-mask reveal / ink reveal | Luma-mask reveal, Ink reveal, 墨迹显现 | 工具包 | Use ink luminance to order the reveal. | core.image_layer + wipes.gradient_wipe_layer | ~95% |  |
| 2 | Positive/negative flip | Negative flash, 正负片切换 | 工具包 | Switch inversion on exact frame boundaries. | fx.add + fx.invert | ~95% |  |

**Luma-mask reveal / ink reveal**

1. Before the reveal, load the measured luma map with core.image_layer.
2. At onset, apply wipes.gradient_wipe_layer(target, map_layer, completion=100).
3. Over the reveal, use the returned fx.Handle.key to reduce completion to 0 at the last exposed frame.

**Positive/negative flip**

1. Before the flash, attach fx.invert(0) with fx.add and key amount to 0.
2. At the flash frame, key amount to 1 with fx.Handle.key using constant interpolation.
3. On the first normal frame, key amount back to 0.

**Glitch block deletion**

1. Before playback, create one subtractive mask.add_mask(layer, "rect", rect=rect, mode="subtract") per measured rectangle.
2. Use the returned handle’s key_opacity to set 0 before each run, 1 on the first deleted frame, and 0 on the first restored frame. Repeat for each run in the frame table.

**Dolly zoom (vertigo)**

1. At setup, measure subject distance and focal length at the first frame. Keep the target on the subject.
2. Use layer3d.camera_dolly_zoom(frames, distances, target=subject, lens=f0) with increasing distances. Focal length grows in proportion to distance over those frames.
3. Pass the returned camera to layer3d.scene_layer for the full move. Verify stable subject width and growing background landmarks.

**3D layer over 2D**

1. At setup, place the 2D plate with core.image_layer and measure its registration points.
2. For the active range, call layer3d.scene_layer(name, rect, build, frames=frames, camera=camera, z=z) above the plate. Use gltf.gltf_layer for an imported model scene.
3. At focus and lighting changes, compare occlusion, depth of field and highlights against the same reference frames.

### Keyframe Assistant

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Convert Audio to Keyframes | 将音频转换为关键帧, 音频转关键帧, Audio Amplitude, 音频振幅 | 工具包 | Blender's own Graph Editor > Channel > Sound to Samples (bpy.ops.graph.sound_to_samples, audaspace peak envelope, run headless on a throwaway scene), read at... | audio.key_amplitude(target, prop, wav, scale=, offset=, channel='both' \| 'left' \| 'right', method='native' \| 'rms' \| 'peak', smooth=0); values only: audio.amplitude(wav, fps) | ~85% | native = peak envelope (attack 5 ms, release 0.2 s; ~0.95 A on a sine, falls off after the sound stops); method='rms' drops to 0 in a silent frame like AE's per-frame value. AE's slider scale is not matched. |

## Fusion

### Nodes

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Blur | 模糊, Blur (Fusion) | 工具包 | Calibrated CompositorNodeBlur (Gaussian). | fx.blur(sigma) | ~96% |  |
| 1 | Fast Noise | 快速噪波, FastNoise | 工具包 | Layer builder (lookfx), see AE Fractal Noise. | lookfx.fractal_noise_layer(...) | ~90% |  |
| 1 | Glow | 辉光, 发光 | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. | fx.ae_glow(threshold, radius, intensity) | ~92% |  |
| 1 | Merge | 合并, Merge (Fusion) | 工具包 | Foreground over background: z order + blend + opacity. | z order; blend= (16 W3C modes); opacity= | ~96% |  |
| 1 | Text+ | 文本+, Text Plus, TextPlus, Follower, 跟随器 | 工具包 | Editable text layer; Follower = per-character animation. | text.text_layer(...); per character: text.glyph_layers + text.key_glyphs | ~95% |  |
| 1 | Transform | 变换, Xf | 工具包 | Object transforms with an anchor (pivot). | anim.key_position(L, x, y, f, anchor=), anim.key_scale, anim.key_rotation | ~99% |  |
| 2 | Background | 背景 | 工具包 | Solid or gradient fill. | core.color_layer / core.gradient_layer / shape.radial_gradient_layer | ~99% |  |
| 2 | Brightness Contrast | 亮度对比度, BrightnessContrast, BC | 工具包 | Gain, lift, gamma, contrast, brightness, saturation per channel. | fx.levels / fx.component_transfer / fx.contrast / fx.saturate | ~93% |  |
| 2 | Channel Booleans | 通道布尔, ChannelBooleans | 工具包 | Copy / combine channels: a colour matrix, or SeparateColor + Math + CombineColor. | fx.color_matrix(matrix) | ~98% |  |
| 2 | Color Corrector | 色彩校正器, ColorCorrector | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: CompositorNodeColorCorrection (master / shadows / midtones / highlights). | fx.color_corrector(master_gain=1, master_lift=0, master_gamma=1, master_contrast=1, master_saturation=1, master_brightness=0, shadows_*, midtones_*, highlights_*, shadows_end=0.2, highlights_start=0.7, hue=0, blend=1)  # gradefx | ~88% | ONE CompositorNodeColorCorrection node (tested vs its formula, 0.6 code values). Fixed linear range hand-overs 0.2 wide instead of Fusion's spline ranges; no per-channel wheels (use fx.color_balance). |
| 2 | Color Curves | 颜色曲线, ColorCurves | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. RGB Curves node. | fx.curves(r=, g=, b=) | ~95% |  |
| 2 | Corner Positioner | 边角定位器, CornerPositioner | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.corner_pin(ul, ur, ll, lr, source=layer_rect) | ~98% |  |
| 2 | Directional Blur | 方向模糊, DirectionalBlur | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channe... | fx.directional_blur(length, angle, side="one" \| "both"); Radial / Zoom: fx.radial_blur(..., type=) | ~95% |  |
| 2 | Displace | 置换 | 工具包 | Map-driven displacement. | fx.displace(map, scale_x, scale_y, channel_x, channel_y) | ~92% |  |
| 2 | Duplicate | 复制 | 工具包 | N copies with compounding transform (= AE Repeater). | loop of layer calls + anim.key_position / anim.key_scale / anim.key_rotation per copy | ~98% |  |
| 2 | Film Grain | 胶片颗粒, FilmGrain | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. | fx.film_grain(...) | ~90% |  |
| 2 | Hue Curves | 色相曲线, HueCurves | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: CompositorNodeHueCorrect (hue-indexed curves). | fx.hue_curves(hue=[(h, y), ...], saturation=[...], luminance=[...], mix=1, interpolation='smooth')  # gradefx | ~92% | CompositorNodeHueCorrect; points (hue 0..1, y 0..1), y 0.5 = unchanged; the curve wraps (hue 0 / 1 ends added). |
| 2 | Lens Distort | 镜头畸变, LensDistort | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.lens_distortion(distortion, chromatic=0, fit=False) | ~88% |  |
| 2 | Rays | 光线 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: CompositorNodeGlare 'Sun Beams' (Sun Position, Size). | fx.light_rays(center=(x, y), intensity=, length=, threshold=) | ~85% | Same Glare 'Sun Beams' wrapper as CC Light Rays (genfx). |
| 2 | Shadow | 阴影 | 工具包 | Offset, softened alpha shadow. | fx.drop_shadow(dx, dy, blur, color) | ~93% |  |
| 2 | Soft Glow | 柔光辉光, SoftGlow | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. | fx.ae_glow(threshold, radius, intensity, operation='screen') | ~90% |  |
| 3 | Color Gain | 色彩增益, ColorGain | 工具包 | Per-channel gain / lift / gamma. | fx.levels / fx.color_matrix | ~95% |  |
| 3 | Crop | 裁切 | 原生 | CompositorNodeCrop, or simply the layer rect / mask.rect. | mask.add_mask(L, "rect") | ~99% |  |
| 3 | Defocus | 散焦 | 原生 | CompositorNodeBokehBlur with CompositorNodeBokehImage. |  | ~85% |  |
| 3 | Delta Keyer | DeltaKeyer | 原生 | CompositorNodeKeying. |  | ~85% |  |
| 3 | Dissolve | 溶解 | 工具包 | Cross-fade: keyed opacity of the top layer. | core.key_opacity | ~99% |  |
| 3 | Highlight | 高光 | 原生 | CompositorNodeGlare 'Streaks' (Streaks count, Streaks Angle, Fade) or 'Simple Star'. | fx.register (comp wrapper) | ~82% |  |
| 3 | Letterbox | 遮幅 | 工具包 | Bars outside the picture area. | core.new_scene(..., letterbox=) | ~99% |  |
| 3 | Luma Keyer | 亮度键, LumaKeyer | 原生 | CompositorNodeLumaMatte. | core.matte(mode="luma") | ~90% |  |
| 3 | Vortex | 漩涡 | 原生 | CompositorNodeMapUV with a UV built from CompositorNodeImageCoordinates(img).Normalized and ShaderNodeVectorMath / ShaderNodeMath (the warp formula); Interpo... |  | ~85% |  |

**Blur 参数对照**

- `Filter`: Gaussian -> fx.blur; Box -> CompositorNodeBlur 'Flat'; Fast Gaussian -> fx.blur; Multi-box -> fx.blur
- `Blur Size (X / Y)`: sigma = Blur Size * k (Fusion size is in pixels-ish; unmeasured). k is NOT known: render a hard vertical edge through the source effect once, read a row, and get sigma with blur.step_sigma(profile); k = sigma / setting. Until then start with k = 0.5 and check by eye.
- `Lock X/Y`: fx.blur((sx, sy)) when unlocked
- `Blend`: mix with the input (fx.soft(sigma, blend))
- `Clipping Mode`: Frame -> kit default; Domain / None: n/a

**Fast Noise 参数对照**

- `Detail`: complexity = Detail + 1
- `Contrast / Brightness`: x 100
- `Seethe`: evolution = 360 * Seethe
- `Seethe Rate`: key evolution linearly
- `Angle`: rotation = -Angle
- `Gradient`: colors

**Glow 参数对照**

- `Glow Size`: radius
- `Apply Mode Merge Under`: composite='on_top'

**Merge 参数对照**

- `Apply Mode`: Normal / Screen / Multiply / Overlay / Soft Light / Hard Light / Color Dodge / Color Burn / Darken / Lighten / Difference / Exclusion / Hue / Saturation / Color / Luminosity -> same blend name
- `Operator`: Over (default); In -> core.matte(fg, bg, "alpha"); Held Out -> "alpha_inverted"; Atop -> comp.clip_to_below (pending); XOr -> custom
- `Subtractive - Additive slider`: 1 = normal over; 0 = additive -> no kit add blend (see AE Layer > Add)
- `Alpha Gain`: 0 -> additive
- `Blend`: opacity
- `Center / Size / Angle`: transform of the foreground (Transform row)

**Text+ 参数对照**

- `Font / Style / Size`: font=, weight=, size_px = Size * H (Fusion Size is relative to frame height; check)
- `Tracking / Line Spacing`: tracking=, line_height=
- `Center`: x, y px from normalised (y up)
- `Write On (Start / End)`: text.type_on / set_reveal
- `Shading elements (outline, shadow)`: fx.drop_shadow / fx.morphology (pending) / fx.glow
- `Follower Delay / Order`: text.key_glyphs(every=, order=)

**Transform 参数对照**

- `Center`: normalised, y up, origin bottom-left: x_px = cx * W, y_px = (1 - cy) * H
- `Pivot`: anchor = (px * W, (1 - py) * H)
- `Size / Aspect`: sx = Size * Aspect, sy = Size (check Aspect side)
- `Angle`: Fusion CCW positive -> kit clockwise: degrees = -Angle
- `Flip Horizontal / Vertical`: anim.key_scale(-1, 1) / (1, -1)
- `Edges`: Canvas (transparent) = default; Wrap -> CompositorNodeTransform Extension Repeat
- `Motion Blur`: Layer > Motion Blur

### Masks

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Polygon | 多边形遮罩, Polygon Mask, PolygonMask | 工具包 | Polygon mask on the layer alpha (static shape). | mask.add_mask(L, "polygon", points=[...], feather=, mode=, invert=) | ~97% |  |
| 2 | BSpline | B样条遮罩, BSpline Mask | 工具包 | Uniform cubic B-spline -> Bezier conversion, then a path matte. | shape.path_layer(d) + core.matte | ~96% | B-spline control points P0..P3 -> Bezier: B0 = (P0 + 4P1 + P2)/6, B1 = (2P1 + P2)/3, B2 = (P1 + 2P2)/3, B3 = (P1 + 4P2 + P3)/6. |
| 2 | Ellipse / Rectangle mask | 椭圆遮罩, 矩形遮罩, Ellipse Mask, Rectangle Mask | 工具包 | Keyable ellipse / rect masks with feather and corner radius. | mask.add_mask(L, "ellipse" \| "rect", rect=, feather=, radius=) | ~98% |  |

**Polygon 参数对照**

- `Points`: normalised (y up) -> px (x * W, (1 - y) * H); Bezier handles -> flatten in Python or shape.path_layer as matte
- `Soft Edge`: feather px = Soft Edge * W (normalised; check)
- `Border Width`: dilate / erode: fx.morphology on a matte (pending)
- `Invert`: invert=True
- `Paint Mode`: mode=
- `Animated shape`: custom (see AE Masks)

### Particles

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | pEmitter | 粒子发射器, pEmitter + pRender | 工具包 | 2D particle model baked per frame. | particles.emitter_layer(...) | ~85% |  |

### Modifiers

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Shake | 抖动, Shake modifier | 工具包 | F-curve modifier NOISE on position / rotation (see wiggle). | anim.shake(target, amplitude_px, rotation_deg=0, frequency=2, seed=0, frames=None, octaves=1, amp_mult=0.5) | ~88% | Built on anim.wiggle: F-curve Noise modifiers on the rig pivot's x, y location and rotation (strength 3 * amp, scale 1.5 * fps / frequency). |
| 3 | XY Path | 路径, Path modifier | 原生 | Constraint FOLLOW_PATH on a curve, or anim.follow_path. | anim.follow_path(layer, d, frames, orient=) | ~95% |  |

## DaVinci Resolve OpenFX

### OpenFX

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 1 | Film Grain | 胶片颗粒 | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. | fx.film_grain(...) | ~90% |  |
| 1 | Glow | 发光, Glow (ResolveFX) | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. | fx.ae_glow(threshold, radius, intensity, operation=) | ~92% |  |
| 1 | Vignette | 暗角 | 工具包 | Elliptical darkening in frame coordinates. | fx.vignette(amount, radius, softness, color, center=(cx, cy)) | ~93% | Falloff curve is smoothstep in the kit; Resolve's falloff shape is not documented. |
| 2 | Directional Blur | 方向模糊 | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channe... | fx.directional_blur(length, angle) | ~95% |  |
| 2 | Gaussian Blur | 高斯模糊 | 工具包 | Calibrated Gaussian. | fx.blur(sigma) | ~96% |  |
| 2 | Halation | 光晕, 光晕效果 | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: Highlights (Math threshold on luma) -> big Gaussian (blur.gaussian) -> tint red/ora... | fx.halation(threshold=0.7, spread=20, strength=0.6, softness=0.1, color=(1, 0.25, 0.06), mode='screen')  # gradefx | ~88% | luma threshold -> calibrated Gaussian -> tint -> screen / add on premultiplied RGBA. |
| 2 | Lens Distortion | 镜头畸变, Lens Correction | 工具包 | Comp-stage effect from blender2dkits.distortfx built from native compositor nodes (every value keyable and editable in the node editor); positions in frame p... | fx.lens_distortion(distortion, chromatic=0, fit=False) | ~88% | Frame-centred, elliptical on non-square frames (measured). For a circular lens use fx.optics_compensation. |
| 2 | Lens Flare | 镜头光斑 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: Flare element sprites along the axis (see AE Lens Flare). | fx.lens_flare(center=(x, y), brightness=1, type='zoom', halo=, ring=, ghosts=, streaks=) | ~70% | Same look-alike as AE Lens Flare (genfx); Resolve's many presets and its element editor are not built. For a moving 3D light, build the source and camera in layer3d.scene_layer. Project the source into frame pixels at each key and drive fx.lens_flare center_x and center_y. |
| 2 | Light Rays | 光线 | 工具包 | Kit module genfx (docs/reference/effects_2d/genfx.md). Native recipe: CompositorNodeGlare 'Sun Beams'. | fx.light_rays(center=(x, y), intensity=, length=, threshold=, softness=, warmth=, rays_only=) | ~85% | Same Glare 'Sun Beams' wrapper as CC Light Rays (genfx). |
| 2 | Mosaic | 马赛克 | 工具包 | Cell mean (CompositorNodePixelate underneath). | fx.pixelate((cx, cy)) | ~96% |  |
| 2 | Prism Blur | 棱镜模糊 | 工具包 | Per-channel offset plus blur. | fx.chromatic_aberration(amount, angle) + fx.blur | ~85% |  |
| 2 | Radial Blur | 径向模糊 | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channe... | fx.radial_blur(amount, center=, type="spin") | ~93% |  |
| 2 | Tilt-Shift Blur | 移轴模糊 | 工具包 | stylefx comp effect: per-pixel radius = max_blur * clamp((\|distance to the focus line\| - size / 2) / falloff) linked into the Size of one CompositorNodeBokeh... | fx.tilt_shift(center=(x, y), angle=0, size=px, falloff=px, max_blur=12, blades=8, roundness=100) | ~88% | Linear falloff (Resolve's curve is not public); bokeh shape via blades / roundness. |
| 2 | Zoom Blur | 缩放模糊 | 工具包 | Comp-stage effect from blender2dkits.motionfx: two native Directional Blur nodes (CompositorNodeDBlur) running opposite ways, merged per premultiplied channe... | fx.radial_blur(amount, center=, type="zoom") | ~93% |  |
| 3 | Aperture Diffraction | 光圈衍射 | 原生 | CompositorNodeGlare 'Streaks' / 'Kernel' (custom kernel image). |  | ~70% |  |
| 3 | Box Blur | 方框模糊 | 原生 | CompositorNodeBlur Type 'Flat'. |  | ~95% |  |
| 3 | Edge Detect | 边缘检测 | 工具包 | stylefx find_edges with invert=True (bright edges on black). | fx.find_edges(invert=True, kernel='sobel' \| 'prewitt' \| 'kirsch') | ~85% |  |
| 3 | Film Damage | 胶片损坏, Analog Damage, 模拟信号损坏 | 自写 | Scratches, dust, flicker: sprite / noise layers. | grain.grain_layer + core.key_table opacity flicker | ~80% | Random vertical line layers (core.line_layer) per frame + dust sprites + opacity flicker. |
| 3 | Lens Blur | 镜头模糊 | 工具包 | stylefx lens_blur: CompositorNodeBokehBlur + CompositorNodeBokehImage. | fx.lens_blur(radius, blades=6, rotation=0, roundness=0) | ~85% | Same effect as AE Camera Lens Blur. |
| 3 | Mirrors | 镜像 | 原生 | CompositorNodeFlip + half-plane masks. |  | ~95% |  |
| 3 | Sharpen | 锐化, Soften & Sharpen | 工具包 | Kit module gradefx (docs/reference/effects_2d/gradefx.md). Native recipe: Unsharp mask recipe (see AE Unsharp Mask) or CompositorNodeFilter 'Box Sharpen'. | fx.unsharp_mask(amount, radius, threshold)  # gradefx | ~85% | Same unsharp mask as AE Unsharp Mask (CompositorNodeFilter 'Box Sharpen' remains a native alternative). |
| 3 | Stop Motion | 定格动画 | 工具包 | F-curve modifier STEPPED (see Posterize Time). | motionfx.posterize_time(L, fps) | ~97% |  |
| 3 | Transform | 变换, Inspector Transform, 检查器变换 | 工具包 | Same as Fusion Transform (Resolve inspector Zoom / Position / Rotation). | anim.key_position / key_scale / key_rotation | ~99% |  |
| 3 | Warper | 变形器 | 自写 | Point-based warp: UV map baked in numpy -> CompositorNodeMapUV. |  | ~85% | Thin-plate spline from the pins in numpy -> UV image -> MapUV. |

**Film Grain 参数对照**

- `Strength / Size / Softness / Saturation / Shadows, Midtones, Highlights`: one to one

**Glow 参数对照**

- `Shine Threshold`: threshold
- `Spread`: radius
- `Brightness / Gain`: intensity
- `Composite Type`: operation
- `H/V Ratio`: dimensions (extremes only)

**Vignette 参数对照**

- `Size`: radius (0..1 of the half-frame ellipse)
- `Softness`: softness
- `Amount / Opacity`: amount
- `Roundness / Anamorphism`: kit is frame-aspect ellipse only: Roundness 1 (circle) -> custom
- `Center X / Y`: center (0..1)
- `Color`: color
- `Blend (Multiply vs Normal)`: kit lerps to the colour (normal)

### Video Transitions

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Center Wipe | Barn Door Wipe, 中心划像 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.gradient_wipe(completion, softness, gradient=<numpy map>) | ~93% |  |
| 2 | Clock Wipe | 时钟划像 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.radial_wipe(completion, start_angle, center, wipe='clockwise', feather) | ~95% |  |
| 2 | Edge Wipe | 边缘划像 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.linear_wipe(completion, angle, feather) | ~95% |  |
| 2 | Iris | Oval Iris, Square Iris (points=4, rotation=45), Diamond Iris (points=4), Pentagon Iris, Hexagon Iris, Triangle Iris, 光圈划像 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.iris_wipe(completion, center, feather, points=, rotation=) | ~93% |  |
| 2 | Venetian Blind Wipe | 百叶窗划像 | 工具包 | Comp-stage effect from blender2dkits.wipes (native Image Coordinates + Math nodes; every value editable in the node editor): multiplies the layer's premultip... | fx.venetian_blinds(completion, direction, width, feather) | ~95% |  |

### Color page

| 优先级 | 效果 | 别名 | 路线 | Blender 做法 | 工具包 | 相似度 | 备注 |
|---|---|---|---|---|---|---|---|
| 2 | Custom Curves | 自定义曲线 | 工具包 | Comp-stage effect from blender2dkits.lookfx built from native compositor nodes; every value keyable. RGB Curves node. | fx.curves(rgb=, r=, g=, b=) | ~93% | The luma-only Y curve and Soft Clip are not supported. |

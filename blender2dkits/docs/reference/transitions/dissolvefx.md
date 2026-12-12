# 纹理溶解层

`fx.dissolve` 用纹理亮度决定各像素消失的顺序。**它会改什么：** 只改层的透明度（逐像素乘覆盖 S×M），默认不改颜色、不加边光；只有设了 `rim_color` 才会在消失边缘染一圈色。它可以加到任意层或组上（一个标题、一张卡片，不必是整屏），不透明的整屏图层一旦溶解就露出下面的东西，所以溶解的是哪一层要想清楚。它在 comp 阶段处理层、组、调整层或预合成的预乘 RGBA。`dissolvefx.dissolve_layer` 可以直接从主图创建普通 image 层，也可以向已有层或组的效果栈末尾追加溶解。两个入口使用相同的参数和节点。

```python
from blender2dkits import dissolvefx, fx

# 纸张主图、云墨溶解图以及可选的笔锋遮罩
h = dissolvefx.dissolve_layer("paper.png", name="Paper", dissolve_tex="cloud.png",
                             mask_tex="brush.png", sharpness=6,
                             dissolve_uv={"scale": (1.5, 1)}, srgb={"dissolve": True})
h.key("threshold", -.22, 1, curve="ease-in")
h.key("threshold", 1.22, 40)
```

**采样坐标。** 静态 `box=(bx,by,bw,bh)` 和屏幕像素中心 `(x,y)` 均以左上为原点，y 向下。每槽用 `U=((x-bx)/bw, 1-(y-by)/bh)` 建立纹理坐标。**UV 以 box 左下角为原点，v 向上**，是 kit 坐标约定只在 UV 参数上的例外。数组的第 0 行仍是最上面一行。

每个槽单独按 `U * scale + offset + t * speed` 双线性采样。scale、offset、speed 都是二元组，默认分别为 (1,1)、(0,0)、(0,0)。正 U 偏移表示向右取样，画面中的图样会向左移动。speed 单位为 UV/秒。t 是场景秒数减去 `time_origin * fps_base / fps`。底层效果的 time_origin 默认第 0 帧，快捷函数取 scene.frame_start。

| 入口 | 参数 |
|---|---|
| `fx.dissolve(dissolve=tex, mask=…, disturb=…)` | 逐槽传 `dissolve_scale`、`dissolve_offset`、`dissolve_speed`、`dissolve_wrap`、`dissolve_srgb` 等，mask/disturb 同理。默认 box 为整帧。 |
| `dissolve_layer(layer_or_main_tex, dissolve_tex=…)` | 三槽分别用 `dissolve_uv`、`mask_uv`、`disturb_uv` 字典。键为 scale、offset、speed、wrap、srgb。全局 srgb 可传 bool 或按槽名指定的字典；槽内 srgb 优先。已有层取自身矩形，组取成员矩形并集，取不到时用整帧。建新层时 rect 默认为整帧。 |
| 三个贴图槽 | 必填 dissolve，可选 mask 和 disturb。接受图像名、PNG 路径、float numpy 数组（通常 0..1）或 bpy Image。数组以内容命名并打包。repeat 对坐标取 fract 并跨接缝过滤；extend 将坐标限制到 [0,1] 并延伸边缘。默认 mask 为 extend，另两槽为 repeat。 |

**颜色空间。** 默认用 Non-Color，即 PNG 的 RGB 码值除以 255。启用 srgb 后先逐 texel 解码 RGB，再做双线性采样：c ≤ 0.04045 时用 c/12.92，否则用 ((c+0.055)/1.055)^2.4。Alpha 原值参与过滤。182/255 从约 0.714 降至 0.468，同一阈值下保留面积会改变。

**覆盖和颜色。** N 默认取溶解图的 R；dissolve_channel 也接受 g、b、a、luma，整数编号依次为 0 到 4。luma 权重为 .2126/.7152/.0722。invert 启用时先取 1−N。

```text
d = N − threshold
S = smoothstep(−0.22, +0.22, d × max(1, sharpness))
M = mask.a × (mask.r if mask_mode == 'r' else max(mask.rgb))  # 无 mask 时为 1
off = (disturb.rg − 0.5) × disturb_strength                  # 无 disturb 时为 0
main = premultiplied_layer(x + off.u × bw, y − off.v × bh)
w = clamp(1 − smoothstep(0, rim_width, d), 0, 1) × rim_color.a
RGBout = mix(main.rgb, main.a × rim_color.rgb × rim_intensity, w) × S × M
Aout = main.a × S × M
```

rim_width 为 0 时 w 为 0。边光怎样并入由 `rim_blend` 决定（静态）：`'replace'`（默认，上面的公式：边带里的颜色被拉向 rim_color × rim_intensity，会盖掉原色）、`'add'`（把这份光加到原色上，预乘后不超过 alpha，边缘变亮而不是换色）、`'screen'`（滤色）、`'multiply'`（用 rim_color 给边带上色，rim_intensity 作上色强度，边缘变暗而不是变亮）。主图的双线性查找超出**帧**时采透明黑。扰动只作用于主图，mask 和 dissolve 各自在原有 UV 上采样。`rim_color` 是直通 CSS 色，默认透明黑。rim_width 以灰度单位控制带宽，rim_intensity 只缩放目标色的 RGB：默认 1，取 0 时边带混向黑色，大于 1 时可供后续 glow 使用。

阈值升高时暗部先消失，N=T 处保留 50%。设 s=max(1,sharpness)，完全保留需要 T ≤ min(N)−0.22/s，完全消失需要 T ≥ max(N)+0.22/s。过渡宽度 0.44/s 是**灰度差**；同样的灰度差，在平缓纹理上跨越更多像素。mask 仍可降低完全保留处的透明度。

**动画与读回。** threshold、sharpness、rim_width、rim_intensity、disturb_strength_u/v、三个槽的 offset_u/v 可打关键帧。默认 threshold=0、sharpness=1、rim_width=0。阈值无上下限，锐度、边宽和强度非负（扰动的两个分量可有符号）。scale/speed、box、wrap、srgb、通道、invert、mask_mode、time_origin、颜色及贴图名是静态参数。用 `h.ease('threshold', [(1, -.22), (40, 1.22)], curve='ease-in')` 可一次写入整段缓动。效果在 k2d_fx 栈中；`readback.describe` 读取纹理名、参数和曲线，`to_script` 写回名称。独立运行重建脚本时，按名称引用的贴图需已在场景中，PNG 路径则可直接加载。

**参数起点**

| 画面 | 配置 |
|---|---|
| 烧纸 | 云纹作 dissolve，rim_color 取画面色板里最亮的暖色或强调色（原型用过橙色，别照抄）、rim_width=.08、rim_intensity=2，`rim_blend='add'` 让边缘发亮；要外发光再追加 `fx.glow(blur=..., color=<同一个色板色>, mode='add')`，fx.glow 默认是黑色垫在下面，不会发光。 |
| 水墨 | 大团纹理作 dissolve，笔锋纹理作 mask，sharpness=5–8；定向揭卷用单向渐变、sharpness=17.7，阈值从高往低走。不设 rim_color，墨色由层本身决定。 |
| 云烟 | 柔软噪声、sharpness=1、dissolve_uv={'speed': (.015,.01)}，阈值和主层透明度可分别控制孔形和浓度。 |
| 能量消散 | 边光取画面色板的强调色、sharpness=6、rim_width=.05，disturb_strength=(.03,.02)，让流图沿 U 滚动。 |

**按画面主色选 rim_color：** 先量画面的主色（背景色、主体色、一个强调色），边光用强调色或比背景亮一档的同色相色；背景是暗色时用 `'add'` / `'screen'` 让边光发亮，背景是浅色时 `'replace'` 或 `'multiply'`（染深）更合适，用亮色边光在浅底上看不见。`rim_color` 没有默认，别写死某个色相。

AE 的百分比完成度、渐变图层和 Transition Softness 见 [wipes.md](wipes.md)。游戏材质的 Cutoff 对应 threshold，ST 对应 scale/offset，Flow map 强度对应 disturb_strength。本效果的图样铺在静态屏幕 box 上；移动图层时可给各槽 offset 打键跟随，或先预合成再移动。主图扰动也在屏幕空间完成，主图有旋转或非均匀缩放时，取样位置会与网格自身 UV 的偏移有差别。

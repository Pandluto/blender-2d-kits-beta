> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.kits.industrial_slice（冷金属棚打光 × 单色电光数据切片 × 反向代码边栏）

源于 Ticcle《Into Clarity》的 **Graphic Realism（平面化工业动态视觉）** 体系。主模块 `kits/industrial_slice.py` 拆为「Blender 冷金属棚/倒角/3D 空间线框子手法」与「纯 NumPy 单色电光切片/反向代码跑马灯边栏子手法」，所有子手法均可独立跨项目调用。

- **测试命令**：`python tools/run.py tests/kits_industrial_slice/run.py`（亦支持纯 Python `python -B tests/kits_industrial_slice/run.py`）

---

## 1. 适用场景与核心对比法则

- **什么时候用**：3D 武器/机械体拆解展示、高冷单色 PV 过场，或任何需要「局部数据切片 + 动态代码跑马灯」叠层的场景（不仅限于暗底钴蓝，也支持亮底/高调画面的轻透融合叠层）。
- **可换色与融合设计**：
  - 所有颜色参数（`accent_rgb`、`deep_rgb`、`highlight_rgb`、`border_color`、`tag_color`、`bar_color`、`text_color` 等）统一支持 `#RRGGBB` / `#RGB` 十六进制、0..1 浮点三元组、0..255 整数三元组。
  - 切片支持自定义暗部色 `deep_rgb` 与高光色 `highlight_rgb`，不再写死冷白高光与固定蓝调暗部；`SliceSpec` / `compose_data_slices` 支持 `opacity`、`blend_mode`（`normal` / `screen` / `multiply` / `overlay` / `add`）、`show_border`、`border_color`、`feather_px`（边缘羽化）。
  - 代码边栏 `draw_code_marquee_bars` 支持单边放置（`position='top' | 'bottom' | 'both'`）、自定义 `bar_color` / `text_color`、`opacity` 和 `blend_mode`，不再强迫上下双条死黑硬框。

---

## 2. 子手法清单（全部可单独调用）

### A. Blender 3D 精工棚与结构子手法
| 子手法 | 作用 | 核心原理 |
|---|---|---|
| `setup_cam_ray_metal_world(scene, cam_grey, strip_strength, strip_pos, strip_color=(1,1,1), ramp_dark, ramp_mid, ramp_top, replace_world=True)` | 解决金属发灰塑料感的核心打光招式 | 用 `Light Path -> Is Camera Ray` 拆分两路 World：相机看到平顺中灰底（`cam_grey` 支持 hex/RGB），金属物体反射高亮灯带；`strip_color` 给灯带上色（暖白 / 冷蓝），`ramp_dark/mid/top` 是灯带两侧渐变的三个色；`replace_world=True`（默认）**会清空 `scene.world` 现有节点树**再重建，`False` 则保留你的 World 数据块，只在其上追加 |
| `apply_precision_bevel(obj, width=0.015, segments=2)` | 精工机械倒角 + 平滑着色 | 挂 `Bevel` 修改器让拉丝金属和黑塑料边沿自然捕捉锐利切光 |
| `create_3d_wire_frame(center, size_xy, thickness, parent, color, strength, material=None)` | 3D 空间工程参考框 | 放在真实三维透视中与主体共轴，衔接写实 3D 与 2D HUD（`color` 支持 hex/RGB）；非默认 `color` / `strength` 各自生成 `k2d.guide_hairline.<hex>.<strength>` 材质，先画的框不会被后画的改色；`material=` 可直接传你自己的 bpy 材质 |

### B. 纯 NumPy 2D 切片与代码边栏子手法（零外依赖）
| 子手法 | 作用 | 模式 / 参数 |
|---|---|---|
| `apply_cobalt_data_slice(crop_rgb, mode, accent_rgb, flash, deep_rgb, highlight_rgb, flash_color=None)` | 单框高反差数据切片算子 | `ascii_blue`（轮廓边 + 高光区密集 ASCII 字符矩阵）、`scan_blue`（反相调 + 3px 扫描线 + 高光穿透）、`solid_cobalt`（紧凑数据条）；模式名里的 blue / cobalt 只是历史命名，色相就是 `accent_rgb`，也接受别名 `'ascii'` / `'scan'` / `'solid'`（`SLICE_MODE_ALIASES`）；`deep_rgb` / `highlight_rgb` 可自由替换暗部与高光色，`flash∈[0,1]` 控切入白闪，`flash_color` 给白闪换色（默认近白） |
| `compose_data_slices(frame_rgb, slices, accent_rgb, opacity, blend_mode, border_color, show_border, feather_px, deep_rgb, highlight_rgb, tag_color, show_tag, tag_template='{tag} // {w}X{h}', flash_color=None, output='frame')` | 批量按 `SliceSpec` 合成切片窗 | `SliceSpec` 的可选字段（`flash`、`opacity`、`blend_mode`、`border_color`、`show_border`、`feather_px`、`deep_rgb`、`highlight_rgb`、`accent_rgb`）逐字段覆盖函数级同名参数；`tag_template` 改标签文字（可用 `{tag}` `{w}` `{h}`），`show_tag=False` 完全不画标签；`flash_color` 白闪换色；`output` 见下面 C 节 |
| `draw_code_marquee_bars(frame_rgb, text, bar_h=34, scroll_px=0, scale=2, bar_color=None, text_color=None, opacity=1.0, position='both', blend_mode='normal', bar_colors=None, text_colors=None, rule_color=None, default_text=' / CLARITY / PART_04 / >>> ', output='frame')` | 技术代码执行流跑马灯边栏 | 支持 `position='top' | 'bottom' | 'both'` 单/双边布局、任意 `bar_color`/`text_color`、半透 `opacity` 与 `blend_mode`；`bar_colors=(上, 下)` / `text_colors=(上, 下)` 给上下两条不同色，`rule_color` 是边栏内侧那条细线的颜色，`default_text` 是 `text` 为空时的底文；内置纯 NumPy 5×7 等宽像素字模（只有大写字母、数字和常用符号，没有中文字形，小写按大写画） |

### C. 输出到透明图层 / 遮罩（`output='layer'` / `'mask'`）

`compose_data_slices`、`draw_code_marquee_bars` 默认把切片 / 边栏直接画进 `frame_rgb`。传 `output='layer'` 得到只含这些元素的
HxWx4 uint8 透明图层（straight alpha），`output='mask'` 得到 HxW float32 的 alpha。规则：

- 图层 / 遮罩输出一律按 `normal` 画（`blend_mode` 被忽略），混合模式在贴图层时给；
- `frame_rgb` 只作为切片采样的底图，不会出现在图层里；
- 默认 `output='frame'`，输出与不传时逐像素一致。

桥接到 Blender 图层（`core.image_layer` 的 `array=` 吃 RGBA straight alpha，第 0 行在上）：

```python
from blender2dkits import core
from blender2dkits.kits import industrial_slice as isl

H, W = beauty_u8.shape[:2]
slices_layer = isl.compose_data_slices(beauty_u8, slices, accent_rgb='#2f7fd0', output='layer')   # HxWx4 uint8
bars_layer = isl.draw_code_marquee_bars(beauty_u8, ' SKYLINE // TELEMETRY // ', position='top',
                                        bar_color='#e8f2fc', text_color='#1d3557', output='layer')
core.image_layer('slices', array=slices_layer, rect=(0, 0, W, H), z=30, blend='multiply', opacity=0.8)
core.image_layer('bars', array=bars_layer, rect=(0, 0, W, H), z=31)
```

> `core.data_image(name, array)` 是 float 非色彩数据图（着色器数值贴图），不是图层；要图层用 `core.image_layer(array=...)`。

### D. 每个子手法会改什么，按画面主色怎么配

| 子手法 | 会改什么 | 要换的色参数 |
|---|---|---|
| `setup_cam_ray_metal_world` | 相机看到的背景色（`cam_grey`）+ 金属反射的灯带；`replace_world=True` 时**清空并重建当前 World**，你之前在 World 里搭的节点会丢 | `cam_grey`、`strip_color`、`ramp_*`、`strip_strength` |
| `apply_precision_bevel` | 只给物体加 Bevel 修改器 + 平滑着色，不改颜色 | 无 |
| `compose_data_slices` | 框内整块换成单色相的数据画面（暗部 `deep_rgb` → 高光 `highlight_rgb`），框外不动；默认 `normal` + `opacity=1` 会盖死框内原画 | `accent_rgb`、`deep_rgb`、`highlight_rgb`、`border_color`、`tag_color` |
| `draw_code_marquee_bars` | 画面上 / 下缘盖一条（默认两条不透明深灰）边栏 | `bar_color(s)`、`text_color(s)`、`rule_color`、`opacity` |

| 画面主色 | 配色方向 | 混合模式 / 不透明度 | 避开 |
|---|---|---|---|
| 暗冷灰 / 钴蓝（原版） | 默认 `accent_rgb=(36,43,240)`；灯带白 | `normal`，`opacity 0.9–1.0` | — |
| 蓝天白云（亮、高调） | `accent_rgb='#2f7fd0'`，`deep_rgb='#1b3b5a'`，`highlight_rgb='#fff7e6'`；边栏 `#e8f2fc` 底 + `#1d3557` 字 | 切片 `multiply` 或 `screen`（天空偏蓝时），`opacity 0.4–0.6`，`show_border=False`，`feather_px 10–14`；边栏单边 `position='top'`，`opacity 0.4–0.6` | 近白底上 `screen` / `add` 看不见；默认死黑双边栏 |
| 暖橙黄昏 | `accent_rgb='#f08a3c'`，`deep_rgb='#3a1d10'`，`highlight_rgb='#ffe9c4'`，`flash_color='#ffd7a8'`；灯带 `strip_color='#ffe2b8'` | `overlay` / `screen`，`opacity 0.5–0.8` | 默认钴蓝色相与蓝偏的 `deep_rgb` 默认倍率 |

不传 `deep_rgb` 时暗部是 `accent_rgb` 乘一组偏蓝倍率 `(0.36, 0.41, 0.66)`，蓝色相没问题，红 / 黄色相会偏色，所以非蓝色相请显式传 `deep_rgb`。

**可拆子效果**（都能脱离整套使用）：`apply_cobalt_data_slice`（直接对任意裁剪图做一块数据切片）、`compose_data_slices`（不要标签：`show_tag=False`，不要边框：`show_border=False`）、
`draw_code_marquee_bars`（可单独当字幕条 / 滚动字带）、`apply_precision_bevel`（只倒角）、`create_3d_wire_frame`（只放 3D 参考框）。

---

## 3. 最小调用示例

```python
from blender2dkits.kits import industrial_slice as isl

# Blender 端：冷金属灯带反射分离 + 精工倒角
isl.setup_cam_ray_metal_world(scene)
isl.apply_precision_bevel(weapon_mesh, width=0.015)

# 纯 NumPy 2D 端（经典高冷钴蓝）
slices = [
    isl.SliceSpec('CHK_01', 'ascii_blue', 1075, 415, 255, 210, flash=0.0),
    isl.SliceSpec('CHK_02', 'scan_blue',  645,  450, 145, 92,  flash=0.6),
]
out = isl.compose_data_slices(beauty_u8, slices, accent_rgb=(36, 43, 240))
out = isl.draw_code_marquee_bars(out, ' DROP ("TAPE_LINES") WRAP  / CLARITY / >>> ', scroll_px=frame * 4)

# 亮底 / 暖调 / 轻透叠层用法（去死黑框、羽化融合、单边轻色跑马灯）
soft_slices = [
    isl.SliceSpec('AIR_01', 'scan_blue', 180, 120, 260, 160,
                  opacity=0.45, blend_mode='screen', show_border=False, feather_px=12,
                  deep_rgb='#1b3b5a', highlight_rgb='#fff7e6'),
]
out = isl.compose_data_slices(sky_u8, soft_slices, accent_rgb='#38bdf8', show_tag=False)
out = isl.draw_code_marquee_bars(
    out, ' SKYLINE // TELEMETRY // ',
    bar_h=24, scale=1, position='top',
    bar_color='#e8f2fc', text_color='#1d3557', opacity=0.55, blend_mode='normal',
)
```

### 动起来

切片窗与边栏本身是逐帧函数：每帧换 `SliceSpec` 的位置 / 尺寸 / `opacity` / `flash`，边栏用 `scroll_px` 滚动，就是动画。用缓动曲线把帧号映射成 0..1：

> `curves.remap(frame, f0, f1, curve='ease-out-cubic', v0=0.0, v1=1.0, clamp=True)` 把帧号映射成 `v0..v1` 的曲线值（曲线名同 `curves` / `easing` 文档）。该函数由曲线模块提供，本分支的 `curves.py` 里还没有它，下面的示例是文档用法，不进本模块的测试；缺它时用 `t = 1 - 2 ** (-10 * u)`（`u` 为 0..1 的线性进度）手算 ease-out-expo 即可。

```python
from blender2dkits import curves

for frame in range(1, 49):
    t = curves.remap(frame, 1, 16, 'ease-out-expo')                  # 0 -> 1
    w = int(255 * t) + 2
    sl = [isl.SliceSpec('CHK_01', 'ascii', 1075, 415, w, 210, flash=max(0.0, 1.0 - (frame - 1) / 3.0),
                        opacity=0.9 * t)]
    out = isl.compose_data_slices(beauty_u8, sl, accent_rgb='#2f7fd0', flash_color='#ffffff')
    out = isl.draw_code_marquee_bars(out, ' SKYLINE // TELEMETRY // ', position='top', scroll_px=frame * 4,
                                     bar_color='#e8f2fc', text_color='#1d3557', opacity=0.55)
```

---

## 4. 常见踩坑与开工前核对

1. **禁止只用单色灰环境光打金属**：金属会整体灰暗发闷，必须启用 `setup_cam_ray_metal_world`。
2. **镜头留足冷灰留白**：拆解主体占画幅宽 50–60% 最显精工微缩感，切忌塞满画框。
3. **切片总面积克制**：电光切片窗总面积建议控制在画幅 8–15%，过多会破坏「95% 素冷撞 5% 刺点」的平衡。
4. **亮底画面别硬扣死黑边栏和 100% 硬边框**：在晴空、白棚或暖色画面里，把 `draw_code_marquee_bars` 切到单边浅色半透（`position='top'`, `opacity=0.4–0.6`），并给 `SliceSpec` 开 `feather_px`、`blend_mode='screen'/'multiply'` 与 `show_border=False`。
5. **`setup_cam_ray_metal_world` 默认会清空当前 World**：`replace_world=True` 重建 `scene.world` 的节点树，之前在 World 里连好的节点会丢；要保留你自己的 World 传 `replace_world=False`。
6. **非蓝色相要传 `deep_rgb`**：默认暗部倍率偏蓝，红 / 黄 `accent_rgb` 不传 `deep_rgb` 暗部会发脏。
7. **别在整幅画面上铺不透明 `normal` 的大切片**：切片窗是局部刺点（总面积 8–15%）；整幅铺、`opacity=1`、`normal` 会把画面整个换成单色数据画。要大面积请 `output='layer'` 出图层后给低 `opacity` + `multiply` / `screen`。

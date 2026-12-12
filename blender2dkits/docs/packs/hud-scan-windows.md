> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.kits.inspection_boxes（多通道局部窥视窗体系）

源于 `specimen.bizar.ro`（Luis Bizarro，WebGPU/WGSL）的**屏幕空间局部多通道覆写体系**。主模块 `kits/inspection_boxes.py` 仅依赖 NumPy（无 Pillow / OpenCV / 系统字体依赖），可在任意干净的 Blender 后台或普通 Python 环境中运行；配套的 Blender 3D 辅助 Pass 材质在 `kits/inspection_boxes.py（内置延迟 bpy Pass 助手）`。

- **测试命令**：`python tools/run.py tests/kits_inspection_boxes/run.py`（亦支持纯 Python `python -B tests/kits_inspection_boxes/run.py`）

---

## 1. 适用场景与设计原则

- **什么时候用**：3D 写实/哑光主体或高对比人物实拍切入时，用多个浮动矩形框在同一画面上「一景多看」——把局部切片重渲染为线框、X 光、热成像、印刷网点、点阵、ASCII 等科学取样窗口。
- **什么时候别用**：全屏套单一滤镜；或者需要花哨霓虹发光 HUD。
- **核心约束**：
  1. 必须配合真实辅助缓冲（Coverage / Depth / Facing / Wireframe）才能让内部交界线锐利；框体必须按 **严格 Z-order** 逐个贴图并立刻画边，防止底层框线穿透上层框。
  2. **不要生搬默认色板和硬黑框贴死**：各 Look 的默认色值（青绿 X 光、6 色红外、黑底白线、暖米白纸网点）只是 `Specimen` 原片基准；二次开发时务必按画面主色调传入自定义色板（`palette` / `stops` / `bg_color` / `line_color` / `tint` 或全局 `palette_overrides`），并按镜头气氛选 `blend_mode`、`feather_px` 与 `show_border` / `border_color` / `border_alpha`，避免像生硬贴纸一样浮在画面上。

---

## 2. 子手法清单（全部可单独调用）

### A. 几何边缘与外晕子手法
| 子手法 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `compute_tri_edge(coverage, depth, facing)` | 3 张同尺寸 `[0,1]` 浮点图 | `[0,1]` float32 边缘图 | 三合一结构边：`coverage` 轮廓 + 相对深度突变 + 视角法线点积突变，保证重叠物体的内部交界线清晰 |
| `compute_dual_halo(coverage, r_inner=6, r_outer=18)` | 2D coverage 图 | `(halo_in, halo_out)` | 两遍可分离盒式模糊近似双尺度高斯外晕，供 `xray` 和 `silhouette` 复用 |

### B. 13 种独立 Look 算子（每个可脱离框体单独用于整帧或遮罩区）

所有颜色参数均支持 `'#RRGGBB'`、`0xRRGGBB`、`(r, g, b)` 0..1 浮点或 0..255 整数；不传时 100% 保持原版默认输出。

| 子手法 | 核心公式 / 可定制参数（均为可选关键字） | 适用拍点 |
|---|---|---|
| `look_xray_fresnel(cov, facing, edge, halo_in, halo_out, *, stripes=None, palette=None, shell_gamma=1.4)` | 菲涅尔壳 `(1-facing)^shell_gamma` + 外晕；`palette=(low, mid, hi)` 默认 `#0B5D63 → #63E3E6 → #EEFFFE` | 透视扫描、机械/人体剖面切窗 |
| `look_thermal_6stop(cov, lit, facing, *, stops=None, bg_gradient=(0.76, 0.96), ground_mode='ramp', return_alpha=False)` | 多段色带插值；`stops` 支持任意 ≥2 色序列（默认 6 色红外），`bg_gradient=(top, bottom)` 控底色渐变；`ground_mode='transparent'` 不画主体以外的底色，必须配 `return_alpha=True`，返回 `(rgb, alpha)`（`alpha = cov`），框内主体以外露出下层画面（`compose_inspection_boxes` 会自动处理） | 高饱和冷暖视觉刺点 / 主色调渐变图 |
| `look_wire_bipolar(cov, wire_grid, edge, *, dark=True, bg_color=None, line_color=None, grid_weight=0.82, edge_weight=1.15)` | `wire_grid*cov*grid_weight + edge*edge_weight`；默认深底白线 / 浅底灰线，可指定任意 `bg_color`/`line_color` | CAD 结构对比切片 / `screen` 叠线 |
| `look_halftone_45deg(beauty_full, *, origin_xy=(0,0), size_hw=None, cell=7.0, paper_color=None, ink_color=None, dot_scale=1.15)` | 45° 旋转网格采样亮度转圆点半径；默认纸底 `#EFEDE6` + 墨黑 `#1D1D1F`，可自定义 `paper_color`/`ink_color`/`dot_scale` | 印刷质感对冲 3D 光滑体 |
| `look_bayer_dot_dither(beauty_crop, *, lit_crop=None, size=5, lo=0.05, hi=0.58, bg_color=None, fg_color=None)` | 4×4 Bayer 矩阵 + 圆点整形；`bg_color`/`fg_color` 替换默认黑底白点 | 复古点阵打印窗 |
| `look_ascii_density(beauty_crop, *, lit_crop=None, scale=1, lo=0.04, hi=0.55, bg_color=None, fg_color=None)` | 内置 16 级纯 NumPy 等宽字模表（零字体依赖）；`bg_color`/`fg_color` 替换默认暗底青白字 | 字符终端密度图 |
| `look_silhouette_halo(cov, facing, edge, halo_in, *, bg_color=None, fg_color=None, halo_color=None)` | 主体剪影带内边缘反切 + `1 - exp(-halo*2.2)` 外辉光；可分别定制底色、前景与外晕色 | 高明度留白 / 发光剪影平衡窗 |
| `look_duotone_block(cov, edge, *, palette_idx=0, palette=None)` | 2 色平面剪影块 + 轮廓反切；传 `palette=(back_color, front_color)` 覆盖内置 4 套配色 | 强平面色块冲击 |
| `look_scan_glitch(beauty_full, *, origin_xy=(0,0), size_hw=None, frame_idx=0, seed=0.5, band_h=14, split_px=6, tint=None, scan_dim=0.88, tear_chance=0.22, tear_gain=260.0)` | 水平分带撕裂 + RGB 错位 + 3px 扫描线；可调 `tint` 偏色与 `scan_dim` 扫描线压暗度；`tear_chance` 是每条带被撕裂的概率（0 = 不撕裂），`tear_gain` 是撕裂位移幅度（像素量级） | 故障扰动切窗 |
| `look_pixels_mosaic(beauty_crop, *, cov_crop=None, size=11, negative=False, frame_idx=0, seed=0.5, sparkle_colors=None, tint=None, sparkle_density=0.025)` | 大像素块 / 反相大像素；`sparkle_colors` 自定义闪烁噪点色（传 `()` 关闭），`sparkle_density` 控闪烁噪点占比（0 = 无），`tint` 整体染色 | 低分信号降采样窗 |
| `look_scan_bright(beauty_crop, *, lift=0.58, scan_dim=0.88, tint=None)` | 提亮洗白 + 3px 扫描线，支持 `lift` / `scan_dim` / `tint` | 缓冲过渡与提亮扫描窗 |
| `look_smoke_tint(beauty_crop, *, scale=0.46, bias=0.03, tint=None)` | 压暗半透烟雾窗（`scale*b + bias`），支持 `tint` 染成有色滤光片 | 层次压暗与有色玻璃窗 |

### C. 窗口编排、混合模式与 Blender Pass 子手法
| 子手法 | 所在模块 | 说明 |
|---|---|---|
| `BoxSpec(...)` | `inspection_boxes` | 单窗配置；除几何与 `opacity`/`flash`/`label` 外，支持 `blend_mode`（`'normal'` / `'screen'` / `'multiply'` / `'overlay'` / `'add'` / `'soft_light'`）、`look_kwargs`、`border_color`、`border_alpha`、`show_border`、`show_ticks`、`show_label`、`feather_px` |
| `apply_box_look(mode, beauty, ..., look_kwargs=None)` | `inspection_boxes` | 按名称分派单窗 Look，并将 `look_kwargs` 透传给对应算子（可覆盖 `dark`、`palette_idx`、`size` 等推导默认值） |
| `compose_inspection_boxes(beauty, boxes, ..., default_blend_mode='normal', palette_overrides=None, border_color=None, grain_scope='frame', grain_seed=None, flash_color=None, auto_label=True, strict_buffers=False, output='frame')` | `inspection_boxes` | 严格 Z-order 贴窗 + 白闪 + 混合模式 + `feather_px` 边缘羽化 + 可控装饰框线；`palette_overrides` 按 `mode` 统一覆写全片色板（单窗 `BoxSpec.look_kwargs` 优先级更高）；`default_blend_mode` 作用于未单独指定非 `'normal'` 混合模式的框体。新增参数见下面 D 节 |
| `ensure_info_pass_material(depth_min, depth_max)` | `inspection_boxes` | Blender 1-sample 纯 Emission 材质，输出 `R=depth, G=kind, B=facing`，配合 `film_transparent=True` 得 `A=coverage` |
| `ensure_detail_pass_material(u_freq, v_freq, ...)` | `inspection_boxes` | Blender 1-sample 纯 Emission 材质，输出 `R=stripes, G=wireframe, B=lit` |

### D. 颗粒范围、白闪色、警告与「输出到透明图层」

`compose_inspection_boxes` 新增的开关，默认值全部保持原来的输出（不传就和以前逐像素一致）：

| 参数 | 默认 | 作用 |
|---|---|---|
| `grain_scope` | `'frame'` | `'frame'`：颗粒（`grain_strength`，默认 0.018）加在整幅画面，框外的画面也会变；`'boxes'`：只加在框内，框外画面一像素不动 |
| `grain_seed` | `None` | `None`：随 `frame_idx` 换种子（颗粒会动）；传整数：每帧同一张颗粒（静态） |
| `flash_color` | `None`（近白） | 白闪的颜色，传 `'#ffd7a8'` 等与画面主色一致的色，避免在暖调 / 暗调画面里闪出一片死白 |
| `auto_label` | `True` | `False` 去掉自动生成的 `#01 wire 280x300` 调试标签（`BoxSpec.label` 自己写的文字仍会画） |
| `strict_buffers` | `False` | 某个 Look 需要的缓冲（`cov` / `facing` / `wire_grid`）没传时，默认发 `UserWarning` 并用平的默认值；`True` 直接抛 `ValueError` |
| `output` | `'frame'` | `'frame'` 返回烘进 `beauty` 的 uint8 RGB；`'layer'` 只返回框体本身的 HxWx4 uint8 透明图层（straight alpha）；`'mask'` 返回 HxW float32 的 alpha |

**输出到透明图层 / 遮罩**：`output='layer'` 让窗体不再被烘进画面，而是拿到一层独立的 RGBA，之后可以单独给混合模式、不透明度、曲线和特效。规则：

- 图层输出里每个框一律按 `normal` 画（`BoxSpec.blend_mode` / `default_blend_mode` 被忽略），要混合模式请在贴图层时给 `blend=`；
- 颗粒只加在框内；`beauty` 只作为各 Look 采样的底图，不会出现在图层里；
- `thermal` 配 `look_kwargs={'ground_mode': 'transparent'}` 时，主体以外的像素 alpha 为 0。

桥接到 Blender 图层（`core.image_layer` 的 `array=` 吃 uint8 / float 的 RGBA straight alpha，第 0 行在上）：

```python
from blender2dkits import core
from blender2dkits.kits import inspection_boxes as ib

H, W = beauty_u8.shape[:2]
layer = ib.compose_inspection_boxes(beauty_u8, boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit,
                                    output='layer', grain_seed=3)          # HxWx4 uint8
core.image_layer('boxes_layer', array=layer, rect=(0, 0, W, H), z=30, blend='screen', opacity=0.9)

mask = ib.compose_inspection_boxes(beauty_u8, boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit,
                                   output='mask')                          # HxW float32，可当遮罩用
```

> `core.data_image(name, array)` 做的是 float 非色彩数据图（给着色器当数值贴图），不是图层；要得到图层请用上面的 `core.image_layer(array=...)`，要把 `mask` 当数据图读也可以 `core.data_image('boxes_mask', mask)`。

### E. 每个 Look 会改什么，按画面主色怎么配

**会改什么**（框内像素被整块替换；框外不动，除非 `grain_scope='frame'`）：

| Look | 框内变成 | 要换的色参数 |
|---|---|---|
| `xray` | 菲涅尔壳 + 内外晕：默认青绿 → 近白；暗处几乎透明感 | `palette=(低, 中, 高)`、`shell_gamma` |
| `thermal` | 整框按 6 色红外 LUT 重新上色，底色渐变默认铺满框 | `stops`、`bg_gradient`，想让底透出来用 `ground_mode='transparent'` |
| `wire` | 默认纯黑底 + 白线，亮底时 `dark=False` 换浅底灰线 | `bg_color`、`line_color`、`dark` |
| `halftone` | 暖米白纸 `#EFEDE6` + 黑墨点：整框变成印刷纸 | `paper_color`、`ink_color`、`dot_scale` |
| `dither` / `ascii` | 黑底白点 / 暗底青白字 | `bg_color`、`fg_color` |
| `silhouette` / `block`（`look_duotone_block`） | 平面剪影块：底色 + 前景色 + 外晕 | `bg_color` / `fg_color` / `halo_color`，`palette=(底, 前景)` |
| `glitch` / `pixels`（`look_pixels_mosaic`，`negative` 为反相版） / `scan`（`look_scan_bright`） / `smoke` | 保留画面内容，只在原图上做撕裂 / 大像素 / 提亮 / 压暗 | `tint`（染色）、`scan_dim`、`lift`、`scale` |

**按画面主色怎么配**（不要生搬默认色板；混合模式决定能不能融进去）：

| 画面主色 | 色板方向 | 混合模式 / 不透明度 | 避开 |
|---|---|---|---|
| 暗夜蓝 / 暗调 | 深底 + 一支亮同色线（见 §3 的 `night_palette`） | `screen` / `add`，`opacity 0.75–0.9` | 白闪不要纯白，`flash_color` 取主色的浅色 |
| 蓝天白云（亮、高调） | 浅底 + 一支深一档的同色线，底色取天空的浅色 | `multiply` / `soft_light`，`opacity 0.45–0.7` | 亮底上 `screen` / `add` 几乎看不见；`halftone` 默认暖米白纸盖在蓝天上会出戏 |
| 暖橙黄昏 | 深棕底 + 浅金线，`thermal` 的 `stops` 取暖色序列 | `overlay` / `soft_light`，`opacity 0.5–0.8` | 青绿 `xray` 默认色 |

蓝天白云（亮底）示例：

```python
sky_palette = {
    'wire':     {'dark': False, 'bg_color': '#eaf4fd', 'line_color': '#2f6fb0'},
    'halftone': {'paper_color': '#f6faff', 'ink_color': '#3b82c4', 'dot_scale': 0.9},
    'thermal':  {'stops': ('#eaf6ff', '#a9d4f5', '#5aa3dc', '#245d96'), 'ground_mode': 'transparent'},
    'xray':     {'palette': ('#cfe6f8', '#6db2e6', '#ffffff'), 'shell_gamma': 1.8},
}
sky_boxes = [
    ib.BoxSpec(1, 'wire',     160, 90, 300, 220, opacity=0.55, blend_mode='multiply', feather_px=10,
               show_border=False, show_ticks=False, show_label=False),
    ib.BoxSpec(2, 'halftone', 520, 200, 260, 200, opacity=0.5, blend_mode='soft_light', feather_px=8,
               border_color='#2f6fb0', border_alpha=0.4, show_label=False),
    ib.BoxSpec(3, 'thermal',  300, 330, 320, 160, opacity=0.6, blend_mode='multiply', feather_px=12,
               show_border=False, show_ticks=False, show_label=False),
]
out = ib.compose_inspection_boxes(
    sky_u8, sky_boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit,
    palette_overrides=sky_palette, grain_scope='boxes', auto_label=False, flash_color='#ffffff',
)
```

**可拆子效果**（都能脱离 `compose_inspection_boxes` 单独用）：`compute_tri_edge` / `compute_dual_halo`（只算边缘与外晕图）、
13 个 `look_*` 算子（直接喂整帧或一块裁剪区）、`apply_box_look`（按名分派单窗）、`ensure_info_pass_material` /
`ensure_detail_pass_material`（只出 3D 缓冲）。想只要「色块 + 羽化」而不要边框 / 标签：`show_border=False, show_ticks=False, show_label=False`。

---

## 3. 最小调用示例

```python
import numpy as np
from blender2dkits.kits import inspection_boxes as ib

# 1) 单独调用某一个原子 Look（不需要整套框体）
edge = ib.compute_tri_edge(cov, depth, facing)
halo_in, halo_out = ib.compute_dual_halo(cov)
xray_frame = ib.look_xray_fresnel(cov, facing, edge, halo_in, halo_out)

# 2) 多框 Z-order 合成（原版硬切白闪风格）
boxes = [
    ib.BoxSpec(1, 'wire',     200, 120, 280, 300, seed=0.8),
    ib.BoxSpec(2, 'halftone', 420, 240, 240, 220, seed=0.3, flash=0.75),
    ib.BoxSpec(3, 'thermal',  560, 310, 260, 240, seed=0.2),
]
out_u8 = ib.compose_inspection_boxes(beauty_u8, boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit)

# 3) 二次开发：贴合夜蓝主色调的自定义色板 + 柔和混合 + 羽化 + 去硬边框
night_palette = {
    'wire':     {'bg_color': '#050B16', 'line_color': '#8ED4FF'},
    'halftone': {'paper_color': '#0E1C30', 'ink_color': '#BCE6FF', 'dot_scale': 1.0},
    'thermal':  {'stops': ('#071124', '#163D6E', '#4CA3DD', '#D8F2FF')},
    'xray':     {'palette': ('#0B2145', '#3B8EEA', '#E8F7FF'), 'shell_gamma': 1.6},
}
soft_boxes = [
    # 线框用 screen 叠加 + 14px 羽化 + 无硬框线，让结构线直接融进暗部主体
    ib.BoxSpec(1, 'wire', 180, 110, 300, 320, opacity=0.85, blend_mode='screen',
               feather_px=14, show_border=False, show_ticks=False, show_label=False),
    # 网点用 soft_light + 轻淡同色细框，不抢主体明度
    ib.BoxSpec(2, 'halftone', 410, 220, 240, 220, opacity=0.75, blend_mode='soft_light',
               feather_px=8, border_color='#8ED4FF', border_alpha=0.45, show_ticks=True, show_label=False),
    # 单窗单独覆盖 look_kwargs（优先级高于 palette_overrides）
    ib.BoxSpec(3, 'xray', 550, 300, 260, 240, opacity=0.80, blend_mode='add',
               feather_px=12, show_border=False, show_ticks=False, show_label=False,
               look_kwargs={'palette': ('#1A1040', '#7B5CFF', '#F3E8FF')}),
]
out_soft = ib.compose_inspection_boxes(
    beauty_u8, soft_boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit,
    palette_overrides=night_palette, border_color='#8ED4FF',
)
```

### 动起来

窗体本身是逐帧函数：每帧给不同的 `BoxSpec`（位置 / 尺寸 / `opacity` / `flash`）和 `frame_idx` 就是动画。用缓动函数把帧号映射成 0..1，再驱动窗体的展开、淡入和白闪：

> `curves.remap(frame, f0, f1, curve='ease-out-cubic', v0=0.0, v1=1.0, clamp=True)` 把帧号映射成 `v0..v1` 的曲线值（曲线名同 `curves` / `easing` 文档）。该函数由曲线模块提供，本分支的 `curves.py` 里还没有它，下面的示例是文档用法，不进本模块的测试；缺它时用 `t = 1 - 2 ** (-10 * u)`（`u` 为 0..1 的线性进度）手算 ease-out-expo 即可。

```python
from blender2dkits import curves

for frame in range(1, 49):
    t = curves.remap(frame, 1, 18, 'ease-out-expo')                 # 0 -> 1，前快后慢
    h = int(220 * t) + 2                                             # 窗口从一条线展开
    flash = max(0.0, 1.0 - (frame - 1) / 3.0)                        # 约 0.1s 衰减到 0
    boxes = [ib.BoxSpec(1, 'wire', 160, 90, 300, h, opacity=0.55 * t, blend_mode='multiply',
                        feather_px=10, flash=flash, show_border=False, show_ticks=False, show_label=False)]
    out = ib.compose_inspection_boxes(sky_u8, boxes, cov=cov, depth=depth, facing=facing, wire_grid=wire, lit=lit,
                                      palette_overrides=sky_palette, frame_idx=frame, grain_scope='boxes',
                                      grain_seed=None)               # None：颗粒每帧换；整数：静态颗粒
    # 存 PNG 序列，或 output='layer' 逐帧得到透明图层后交给 core.image_layer
```

---

## 4. 常见踩坑与开工前核对

1. **不要生搬默认色板硬贴到异色画面**：原版 `Specimen` 偏高明度灰白工业底，默认暖米白纸底网点（`#EFEDE6`）、6 色高饱和红外和纯黑硬框直接贴到暗调/暖调/二次元镜头里会严重出戏。动手前先从原画提取 2–4 个主色调，通过 `palette_overrides` / `look_kwargs` 改色，再按需配 `blend_mode='screen'/'soft_light'/'multiply'`、`feather_px` 和 `show_border=False`（或低 `border_alpha`）融入画面。
2. **高明度浅色主体用 `dither`/`ascii` 容易整块发黑**：原版 `Specimen` 阈值 `0.26–0.84` 会压死浅色柔光球体，必须用本模块校准后的 `lo=0.05, hi=0.58` 并传入 `lit` 通道。
3. **禁止先合成全部框体再统一画边框**：必须使用 `compose_inspection_boxes` 的逐框 Z-order 绘制，否则底层框线会穿透上层框。
4. **白闪时序**：硬切切换瞬间 `flash` 应在 `0.09–0.11s` 内线性衰减到 0，切勿拖长成慢淡出。
5. **默认颗粒是加在整幅画面上的**：`grain_scope='frame'`（默认）会让框外的画面也带上颗粒、每帧换种子；只想让框内有颗粒用 `grain_scope='boxes'`，要静态用 `grain_seed=<整数>`。
6. **缺缓冲会警告**：`wire` 要 `cov` + `wire_grid`，`xray` / `thermal` / `silhouette` 要 `cov`、`facing`，`block` / `pixels` / `negative` 要 `cov`，没传就用平的默认值并发 `UserWarning`（`strict_buffers=True` 直接报错）；别忽略这条警告，否则框内是一片平色。
7. **图层输出不带混合模式**：`output='layer'` / `'mask'` 一律按 `normal` 画；要 `screen` / `multiply`，在 `core.image_layer(..., blend='screen')` 里给。
8. **别在整幅画面上铺不透明 `normal` 的大框**：全屏 + `opacity=1` + `blend_mode='normal'` 等于把画面整个换成 Look 的结果；整幅用时配 `opacity` 与 `multiply` / `soft_light`，或用 `output='layer'` 先出图层再调。

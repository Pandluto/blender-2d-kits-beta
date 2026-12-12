> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.kits.chromatic_studio（高明度浅灰棚 × 单轴光谱色散 × 硬几何叠片）

源于 Spot Studio × Felipe Pantone《Prisma Scissura / Art & Eyewear Collide》的**高明度浅灰白棚光学美学**。主模块 `kits/chromatic_studio.py` 按「Blender 3D 搭棚/材质子手法 + 纯 NumPy 2D 光学点缀子手法」拆解，任意一项都可单独引入不同角色 PV（不局限于彩虹色，色带 `stops` 支持按角色配色自定义）。

- **测试命令**：`python tools/run.py tests/kits_chromatic_studio/run.py`（亦支持纯 Python `python -B tests/kits_chromatic_studio/run.py`）

---

## 1. 适用场景与构图铁律

- **什么时候用**：想跳出「黑底赛博」套路，做美术馆级干净高明度、高饱和单轴光学冲击、角色主题色色散切入。
- **构图铁律**：
  1. **留白必须占 70%+**：相机切忌拉太近（推荐 45mm 退远），水平光谱轴只占画面高度约 20–24%，两端留足空间；
  2. **极黑压阵不反灰**：黑卡材质必须将 `Specular IOR Level` 压到 `0.02`、粗糙度 `0.92`，防止在柔光棚下发灰；
  3. **地面彩光必须克制**：焦散反射只叠在亮地面像素上，峰值占比控制在 10–14%。

---

## 2. 子手法清单（全部可单独调用）

所有颜色参数均支持 `#RRGGBB` / `#RGB` 十六进制、0..1 浮点或 0..255 整数 RGB/RGBA。

### A. Blender 3D 场景与材质子手法
| 子手法 | 作用 | 可定制点 |
|---|---|---|
| `setup_highkey_caustic_studio(scene, bg_color, floor_z, floor_roughness, bounce_lights, bg_strength, floor_color, softbox_energy, fill_energy, replace_world=True, add_floor=True, floor_size=60.0, add_lights=True)` | 一键建立浅灰白高明度世界 + 微反射地面 + 顶/前柔光箱 + 彩色底反光灯，返回 `{'world', 'floor', 'lights'}` | 可自由调 `bg_color`/`bg_strength`/`floor_color`/柔光箱能量，以及任意角色主题 `bounce_lights`（传 `()` 可关闭彩光反弹）；`replace_world=True`（默认）**清空 `scene.world` 现有节点树**再重建，`False` 则新建一个 World 数据块赋给场景、保留你原来的 World（旧名记在 `world['k2d_previous_world']`）；`add_floor=False` 不建地面，`floor_size` 是地面边长（米），`add_lights=False` 不建顶 / 前柔光箱 |
| `create_single_axis_spectrum(name, location, width, height, stops=None, strength=1.25, rotation_deg=(90,0,0), interpolation='LINEAR')` | 单轴高饱和自发光色散带，返回 `(obj, shift_socket)` 方便直接给水平漂移打关键帧 | `stops=None` 用默认彩虹色带；也可传入任意 `(pos, color)` 角色色带（支持 hex/RGB/RGBA）与倾角 `rotation_deg` |
| `create_moire_diamond_bar(name, location, width, height, freq_x, freq_y, line_thresh, bg_color, line_color, strength)` | UV 程序化 45°/-45° 菱形斜格条（Op-Art 摩尔纹锚点，替代易糊的 Brick 节点） | `freq_x/freq_y` 控网眼疏密，`bg_color`/`line_color`/`strength` 自由换色与亮度 |
| `build_acetate_clash_materials(palettes=None, include_defaults=True, prefix='k2d.cs_')` | 返回校准过的对冲材质字典（默认含实色红/青/钴蓝、黄醋酸片、磨砂白/青半透、`spec=0.02` 纯黑卡、深钢） | 传 `palettes={'hero': {'color': '#38bdf8', 'alpha': 0.7, 'rough': 0.16}}` 或简写 `{'red': '#ff2e63'}` 覆盖/扩展色板；设 `include_defaults=False` 仅构建自定义色板 |
| `create_acetate_slice_array(count, origin, step, scale, rot_deg, material)` | 等距倾斜薄片阵列（7–11 片），制造分层切面节奏 | `count`、`step` 与材质自由换 |

### B. 纯 NumPy 2D 后期点缀子手法（无 bpy 也能跑）
| 子手法 | 作用 | 可定制点 |
|---|---|---|
| `apply_floor_caustic_wash(frame_rgb, shift_px=0.0, strength=1.0, tint=None, lobes=None, y_center=0.78, y_spread=0.048, bright_thresh=0.55, max_opacity=0.35, blend_mode='normal', output='frame')` | 仅在亮地面像素上叠加柔和彩色焦散漫反射（支持随镜头横移 `shift_px`） | `tint` 可传单色（如 `'#38bdf8'`）或多色列表取代默认彩虹 4 瓣；`lobes` 支持完全自定义 `(cx, var, color, gain)`；`y_center`/`bright_thresh`/`max_opacity` 精调位置与上限；`blend_mode`（`normal/screen/multiply/overlay/add/soft_light`）决定彩光怎么叠到画面上（`multiply` 染色、`screen` / `add` 发光）；`output='layer'` / `'mask'` 见下面 C 节 |
| `draw_precision_1px_punct(frame_rgb, crosshair_xy='auto', arm=None, tri_points='auto', arrow_xy='auto', arrow_len=None, white_bar_rect='auto', units='px', scale=1.0, color=None, alpha=1.0, tri_colors=None, crosshair_color=None, arrow_color=None, bar_color=None, output='frame')` | 极简 1px 建筑十字准星 `+`、三角折线节点、细箭头、细框条 | **坐标不传 = 用按画幅比例存的默认布局**（原版 1920x816 的像素坐标除以画幅，落在任意分辨率的同一相对位置）；自己的坐标按 `units='px'`（像素，默认）或 `units='ratio'`（0..1 占宽 / 高的比例）传；传 `None` 跳过该元素；`arm` / `arrow_len` 默认 24 / 75 px，`scale`（数值或 `'auto'` = `max(W,H)/1920`）统一缩放所有长度、线宽、点大小；`color` 统一换色、`alpha` 控整体半透（交点不重叠加深），也可按 `tri_colors` / `crosshair_color` / `arrow_color` / `bar_color` 分别指定 |

### C. 输出到透明图层 / 遮罩，以及 1px 标点的坐标写法

`apply_floor_caustic_wash` 与 `draw_precision_1px_punct` 默认返回烘好的整帧。传 `output='layer'` 只得到这些元素本身：焦散是「彩光 + 强度 alpha」，标点是「线 / 点 + alpha」，straight alpha RGBA（输入 uint8 → 返回 uint8，否则 float32）；`output='mask'` 返回 HxW float32 的 alpha。图层输出一律按 `normal` 画，混合模式在贴图层时给；输入的 `frame_rgb` 只取尺寸 / 亮度蒙版，不会出现在图层里。

桥接到 Blender 图层（`core.image_layer` 的 `array=` 吃 RGBA straight alpha，第 0 行在上）：

```python
from blender2dkits import core
from blender2dkits.kits import chromatic_studio as cs

H, W = raw_u8.shape[:2]
wash = cs.apply_floor_caustic_wash(raw_u8, tint='#38bdf8', strength=0.8, output='layer')   # HxWx4 uint8
marks = cs.draw_precision_1px_punct(raw_u8, color='#1e3a5f', alpha=0.65, output='layer')
core.image_layer('caustic', array=wash, rect=(0, 0, W, H), z=30, blend='screen', opacity=0.9)
core.image_layer('punct', array=marks, rect=(0, 0, W, H), z=31)
```

> `core.data_image(name, array)` 是 float 非色彩数据图（着色器数值贴图），不是图层；要图层用 `core.image_layer(array=...)`。

**1px 标点的坐标**：不传坐标就是按比例存的默认布局，换任何分辨率都落在同一相对位置。自己指定时：

```python
# 比例坐标（0..1），任意分辨率通用
out = cs.draw_precision_1px_punct(
    frame_u8, crosshair_xy=(0.82, 0.77), tri_points=((0.41, 0.47), (0.46, 0.49), (0.42, 0.51), (0.46, 0.57)),
    arrow_xy=(0.72, 0.77), white_bar_rect=(0.22, 0.83, 0.38, 0.84), units='ratio', scale='auto', color='#1e3a5f')

# 旧的绝对像素布局：只在 1920x816 的画幅上才落在原位，放进文档作为显式例子；别拿它去套其它尺寸
ref = cs.PUNCT_REFERENCE_LAYOUT      # crosshair_xy=(1585, 632), arm=24, tri_points=((795, 385), ...), ...
out = cs.draw_precision_1px_punct(frame_1920x816_u8, units='px', **ref)
```

### D. 每个子手法会改什么，按画面主色怎么配

| 子手法 | 会改什么 | 要换的色参数 |
|---|---|---|
| `setup_highkey_caustic_studio` | 场景 World（平色浅灰白）、一块反射地面、顶 / 前柔光箱、4 盏彩色底反光灯；`replace_world=True` **清空并重建当前 World** | `bg_color`、`bg_strength`、`floor_color`、`bounce_lights`；不要的东西用 `add_floor` / `add_lights` / `bounce_lights=()` 关掉 |
| `create_single_axis_spectrum` | 加一个自发光色带物体，默认彩虹色 | `stops`、`strength` |
| `create_moire_diamond_bar` | 加一个菱形斜格条物体 | `bg_color`、`line_color`、`strength` |
| `build_acetate_clash_materials` | 新建若干命名材质（`k2d.cs_*`），不动场景现有物体 | `palettes` |
| `apply_floor_caustic_wash` | 只在画面亮地面像素上叠一层彩光，默认彩虹 4 瓣（紫 / 琥珀 / 青 / 蓝） | `tint`、`lobes`、`blend_mode`、`max_opacity` |
| `draw_precision_1px_punct` | 在画面上画十字、三角折线、箭头、细条；默认三角是蓝 / 绿 / 红、十字灰、箭头近黑、细条近白 | `color` 或各元素色、`alpha` |

| 画面主色 | 配色方向 | 混合模式 / 不透明度 | 避开 |
|---|---|---|---|
| 浅灰白棚（原版） | 默认彩虹焦散 + 彩虹色带 | `normal`，`strength 0.8–1.0` | — |
| 蓝天白云（亮、高调） | 焦散 `tint='#38bdf8'` 单色；标点 `#1e3a5f`；`bg_color='#eef4fb'`；色带 `stops` 取天蓝 → 白 → 深蓝 | 焦散 `multiply` / `soft_light`，`strength 0.5–0.8`，`max_opacity 0.2–0.3`；标点 `alpha 0.5–0.7` | 近白画面上 `screen` / `add` 的焦散看不见；默认白色细条在白地上不可见；多色彩虹盖在蓝天上发杂 |
| 暗夜蓝 | `tint='#7dd3fc'`，标点 `#cfe6ff`，`bg_color='#0b1424'` | 焦散 `screen` / `add`，`max_opacity 0.25–0.35`；标点 `normal` | 默认近黑箭头在暗底上看不见，需传 `arrow_color` |

蓝天白云（亮底）示例：

```python
out = cs.apply_floor_caustic_wash(sky_u8, shift_px=12.0, tint='#38bdf8', strength=0.7, max_opacity=0.25,
                                  blend_mode='soft_light')
out = cs.draw_precision_1px_punct(out, color='#1e3a5f', alpha=0.6, white_bar_rect=None, scale='auto')
```

**可拆子效果**（都能脱离整套使用）：`create_single_axis_spectrum`（只要一条色带）、`create_moire_diamond_bar`（只要菱形格条）、
`build_acetate_clash_materials`（只要材质字典）、`create_acetate_slice_array`（只要薄片阵列）、`apply_floor_caustic_wash`（只要地面彩光）、
`draw_precision_1px_punct`（只要标点；每个元素传 `None` 单独关掉）。

---

## 3. 最小调用示例

```python
from blender2dkits.kits import chromatic_studio as cs

# Blender 端：搭高明度棚 + 自定义角色单轴色带 + 斜菱形格 + 自定义色板材质
cs.setup_highkey_caustic_studio(scene, bg_color='#eef4fb', bg_strength=0.88)
band, shift_sock = cs.create_single_axis_spectrum(
    width=11.2, height=0.46,
    stops=[(0.0, '#0a1220'), (0.45, '#38bdf8'), (0.7, '#f8fafc'), (1.0, '#0a1220')],
)
cs.create_moire_diamond_bar(bg_color='#102038', line_color='#cfe6ff')
mats = cs.build_acetate_clash_materials(palettes={
    'sky_acetate': {'color': '#7dd3fc', 'rough': 0.16, 'alpha': 0.68},
})
cs.create_acetate_slice_array(count=7, material=mats['sky_acetate'])

# 后期 2D 端（纯 NumPy）：单主题色焦散润色 + 轻透自定义 1px 标点
out = cs.apply_floor_caustic_wash(raw_u8, shift_px=12.0, tint='#38bdf8', strength=0.8)
out = cs.draw_precision_1px_punct(out, color='#1e3a5f', alpha=0.65, white_bar_rect=None)
```

### 动起来

`create_single_axis_spectrum` 返回 `(obj, shift_socket)`，对这个浮点输入打关键帧就是色带水平漂移；2D 端的 `apply_floor_caustic_wash(shift_px=...)` 同理逐帧给位移。曲线用缓动函数：

> `curves.remap(frame, f0, f1, curve='ease-out-cubic', v0=0.0, v1=1.0, clamp=True)` 把帧号映射成 `v0..v1` 的曲线值（曲线名同 `curves` / `easing` 文档）。该函数由曲线模块提供，本分支的 `curves.py` 里还没有它，下面的示例是文档用法，不进本模块的测试；缺它时用 `t = 1 - 2 ** (-10 * u)`（`u` 为 0..1 的线性进度）手算 ease-out-expo 即可。

```python
from blender2dkits import curves

# Blender 端：色带水平漂移（在 bpy 背景里验证过：关键帧写进材质节点树的 Action）
band, shift_sock = cs.create_single_axis_spectrum()
for frame in (1, 24):
    shift_sock.default_value = curves.remap(frame, 1, 24, 'ease-out-expo', 0.0, 0.5)
    shift_sock.keyframe_insert('default_value', frame=frame)

# 2D 端：逐帧位移 + 逐帧淡入
for frame in range(1, 49):
    t = curves.remap(frame, 1, 20, 'ease-out-expo')                  # 0 -> 1
    out = cs.apply_floor_caustic_wash(raw_u8, shift_px=60.0 * t, tint='#38bdf8', strength=0.8 * t)
    out = cs.draw_precision_1px_punct(out, color='#1e3a5f', alpha=0.65 * t, scale='auto')
```

---

## 4. 常见踩坑与开工前核对

1. **右端色带不留白边**：`create_single_axis_spectrum` 两端应以纯黑或真实几何终点收束，不要在自发光 `ColorRamp` 里用灰白冒充背景（会被 `strength > 1` 推爆成白条）。
2. **菱形格条必须用 UV 双斜波**：用 `Object` 坐标 `Brick` 贴扁薄方块会被拉伸发灰。
3. **`setup_highkey_caustic_studio` 默认会清空当前 World**：`replace_world=True` 重建 `scene.world` 的节点树，之前在 World 里搭的节点会丢；要保留自己的 World 传 `replace_world=False`（会建新 World 数据块并赋给场景）。已经有自己的地面和灯就用 `add_floor=False, add_lights=False, bounce_lights=()`。
4. **`draw_precision_1px_punct` 的旧像素坐标只对 1920x816 有效**：别把 `PUNCT_REFERENCE_LAYOUT` 的像素数直接套到别的分辨率，用默认（比例）布局或 `units='ratio'`。
5. **亮底别用默认配色**：焦散彩虹 4 瓣、白色细条、近黑箭头都是为浅灰白棚定的，贴到蓝天白云或暗夜画面会杂乱或不可见，按 §2 D 的表改色。
6. **别把焦散或标点整幅铺成不透明 `normal`**：焦散的强度由亮度蒙版和 `max_opacity` 封顶，别把 `max_opacity` 拉到 1 再配 `normal`；要整幅大面积的彩光请 `output='layer'` 出图层，再用低 `opacity` + `screen` / `multiply` 贴。

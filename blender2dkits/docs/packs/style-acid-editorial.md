> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.kits.reion（国际主义网格 × 酸性编辑感的宇宙学动效手法包）

再电离版式的完整 ID 为 `pandluto/reion`，旧名为 `reion`。先安装[风格套装 · 酸性编辑设计](../channels.md)，核对、授权并启用该成员。核心保留旧导入路径，八个图层构建器由插件提供。

## 选择入口

- 频道版可单独安装。源码仓库另有[色板依赖试点](../pilots/managed-migration.md)。两者 ID 和版本相同，来源与内容摘要不同。重开试点工程时应使用原包和原色板，切换来源前先保留原工程和安装包。
- 兼容入口 `blender2dkits.kits.reion` 先检查旧名是否已有受管提供者。只有未安装提供者时才调用源码树里的配方，旧标签为 `reion@0.1.0`。重开旧工程时，应由脚本显式加载已审阅的入口，或为旧包登记本地许可。

受管包可直接这样调用。

```python
from importlib import import_module
from blender2dkits import core, plugins

reion = import_module(plugins.load('pandluto/reion').module)
sc = core.new_scene('reion_demo', 1, 90, 1280, 720, fps=30)
seq = reion.reion_motion_sequence('reion_seq', frame_size=(1280, 720), duration_scale=0.6)
```

**先读这一段：文档里写的颜色、纸底、整屏特效、文案都是原片那一版的默认值，不是用法要求。** 做别的画面时，下面「换色板」「会整屏改色的东西」两节里列的参数就是用来换这些的；不要把默认皮肤原样贴到不相干的画面上。

```python
from blender2dkits import core, kits
from blender2dkits.kits import reion

kits.load_kit('reion')
sc = core.new_scene('reion_demo', 1, 90, 1280, 720, fps=30)
seq = reion.reion_motion_sequence('reion_seq', frame_size=(1280, 720), duration_scale=0.6)   # 原片默认版
core.render(sc, [1, 10, 36, 61, 78], 'out')
```

---

## 1. 换色板（先看这一节）

所有积木都收 `palette=`（字典，合并覆盖 `REION_LIGHT`）。`derive_palette(paper, ink)` 按原片的明度间距，从「底色 + 墨色」两个颜色推出整套（网格线、水印、星云深浅、光晕、差值字色）：

```python
sky = reion.derive_palette(paper='#9CCBEF', ink='#0E2A55')       # 蓝天白云的亮底：浅蓝纸 + 深海军蓝墨
sky = reion.derive_palette('#9CCBEF', '#0E2A55', overrides={'grid': '#FFFFFF'})   # 单个键再覆盖
```

蓝天白云（亮底、彩色）画面的配法。三个整屏特效全关，纸底去掉，让你的图自己当底：

```python
sc = core.new_scene('sky_poster', 1, 120, 1920, 1080, fps=30)
core.image_layer('sky', 'sky_clouds.jpg', (0, 0, 1920, 1080), z=0)       # 你的底图，z=0
reion.reion_motion_sequence(
    'seq', frame_size=(1920, 1080), palette=sky,
    include_paper=False,                       # 不铺不透明纸底（章节卡的底板也跟着不铺）
    enable_mosh=False, enable_spike=False, enable_dark=False,   # 不加整屏色散 / 闪帧 / 反相暗色
    cn_title='云海', en_title='CLOUD SEA', sub_title='NO. 07', chapter_cn='章节', chapter_en='Chapter',
    star_specs=reion.default_star_specs((1920, 1080))[:3],     # 星形只留 3 个
    callouts=[], code_lines=['ROUTE = 7', 'ALT = 4200'], terminal_text='> LOCKED_',
    nebula_seed=11, nebula_mode='negative',
)
```

选色时按画面主色走：

| 画面 | 纸底（`paper`）与墨（`ink`） | 其他 |
|---|---|---|
| 亮底、彩色（蓝天） | 不用纸底（`include_paper=False`）；墨取比底图深的同色相 | 网格线 `grid` 取白或浅色；差值英文标题改 `en_blend='normal'` 并给 `difference_ink` 一个在底图上看得清的颜色 |
| 暗底 | `paper` 用深色，`ink` 用浅色 | `derive_palette` 的光晕会向白推；`enable_dark=False`，反相会把暗底翻亮 |
| 暖纸（原片） | `REION_LIGHT` 默认 | 一切照原样 |

---

## 2. 会整屏改色、整屏遮挡的东西（以及控制它们的参数）

| 谁 | 做了什么 | 怎么控制 |
|---|---|---|
| `reion_motion_sequence` 的纸底 | 整屏不透明 `palette['paper']`，整个时长都在 | `include_paper=False` |
| 章节卡 `editorial_chapter_card` | `include_bg=True`（默认）铺整屏不透明纸底；英文标题用 `difference` 混合，颜色随下面的图变 | `include_bg=False`；`en_blend='normal'|'screen'|…`；`palette['difference_ink']` |
| `reion_motion_sequence` 的 `mosh`（`fx.photomosh`） | 整屏调整层：色散（左暖琥珀、右冷青蓝，颜色固定在节点组里，不能改）、液态扭曲、重影 | `enable_mosh=False`；`fx_scope=`；强度用 `ionization_flash` 之类自己做 |
| `reion_motion_sequence` 的 `spike`（`fx.ionization`） | 整屏两次 2 帧闪帧，第二次把整屏反相 | `enable_spike=False`；`fx_scope=` |
| `reion_motion_sequence` 的 `dark` / `dark_effects` | 整屏反相（默认逐通道反：蓝天变橙色）+ 抬黑 + 6 px 扫描线 + 颗粒 | `enable_dark=False`；`dark_options={'invert': 'luma'}`；`dark_effects(invert=None)` |
| `ionization_flash`、`ionization_transition` | 在你指定的层 / 整个场景上加色散和闪帧 | `target=` 指定层；`invert_peak=False` |
| `nebula_plate_layer` | 一张带 alpha 的程序化星云（不铺满，边缘羽化） | `mode`、`ink_color`、`core_tint`、`opaque` |
| `perspective_code_wall` | 左侧代码墙（透视 + 向右渐隐），不带底板 | `opacity`、`code_lines`、`palette['code_ink']` |

`fx_scope`：默认（`None`）三个特效作用在整屏。传分组名（`'grid' 'code' 'nebula' 'plus' 'hero' 'callouts' 'stars' 'petals' 'peri'` 里任选，字符串或集合），特效只作用在这些分组，纸底、章节卡和其他分组不受影响。被选分组会合成一个组，叠在其他海报分组上面（原来的相对 z 顺序在两个组之间不再保持）。例：只让星云被反相、被色散：

```python
reion.reion_motion_sequence('seq', fx_scope=('nebula',))
```

没有 `fx_scope`、关了某个 `enable_*`，对应的调整层就不会创建。

---

## 3. 设计令牌、字体、时间常量

- `DISSOLVE_FRAMES = 13`、`MATRIX_STEP_FRAMES = 8`、`HOLD_FRAMES = 45`：30 fps 下的淡入淡出、点阵步进、停留时长。
- `REION_LIGHT`：原片暖纸那一套（纸 `#ECECE9`、光晕 `#F1F1F1`、墨 `#1F242F`、差值字 `#EFEFEC`、水印 `#DDDDDD`、网格 `#AEAEAB`、星云深浅 `#332F2F` / `#959392`、花瓣浅色 `#E0DEDC`）。这是默认值，换色用 `palette=`。
- `REION_DARK`：`scanline_period=6.0`、`scanline_depth=0.24`、`grain_intensity=0.85` 是 `dark_effects` 的默认值。`paper`（`#2F2F2F`）、`ink`、`grid` 这三个键**没有任何函数读取**，只是记录原片经过 `dark_effects` 后的样子，手工搭暗色镜头（例如 `ionization_transition` 的入镜）时可以照着取色。
- `REION_MOSH`：`mosh_effects` / `ionization_*` 的默认强度（`intensity=1.0`、`chroma_shift=13` px、`glass_translucent=0.72`、`relief=1.2`、`wobble=4` px、`scan_shear=4.5` px、`smear=0.60`、`ghost_mix=0.32`）。琥珀 / 青蓝两种色散色写死在 `photomosh` 节点组里，`chroma_shift` 只管它们分开多远，颜色改不了（旧版文档说 `REION_MOSH` 控制色散色，那是错的，已删掉对应的色值键）。
- `DEFAULT_CODE_LINES`、`DEFAULT_CALLOUTS`、`DEFAULT_TERMINAL_TEXT`、`default_star_specs(frame_size)`、`default_petal_specs(frame_size, palette)`：原片的文案和版面，改版面时先拿来复制再改。
- `derive_palette(paper, ink, *, overrides=None)`：见第 1 节。

### 字体（`resolve_reion_fonts`）

`kits.reion` 不带字体文件。

```python
resolve_reion_fonts(editorial_font=None, acid_font=None, mono_font=None, *, strict_fonts=False)
```

- 三个角色：`editorial`（中文大标题，所以候选里是能显示中文的字体：OPlusSans3、Noto Sans SC，后面才是只含拉丁字母的衬线体）、`acid`（英文衬线）、`mono`（等宽）。
- 展示字禁用：雅黑、黑体（SimHei）、等线，华文全系列（ST*），以及所有宋体、楷体、仿宋（SimSun、NSimSun、Songti、KaiTi、SimKai、FangSong、NotoSerifSC、SourceHanSerif 等）。按文件名过滤（`is_blocked_legacy_font`），默认候选里没有它们；显式传进来的字体如果在屏蔽表里，会给 `RuntimeWarning`，但仍然使用。
- **找不到默认候选时的退路**：非 strict 模式下，退到字体目录里（按文件名排序）第一个「不在屏蔽表里、且含该角色所需字形」的字体（`editorial` 要能显示中文，另外两个要有拉丁字母和数字），并发 `RuntimeWarning` 写明用了哪个文件；连这样的字体也没有时，该角色返回 `None`（文字不画，代码墙画几何占位条），警告里写明试过哪些、搜了哪些目录。`strict_fonts=True` 不走退路，直接 `FileNotFoundError`。每个积木都收 `strict_fonts=`（序列、章节卡、代码墙、标注、边栏）。退路选到的字体不一定好看，正式出图先看警告，再用下面的办法指定字体。
- 补救办法：把字体放进 `BLENDER2DKITS_FONT_DIRS`，或显式传 `cn_font=` / `en_font=` / `mono_font=`（序列里是 `editorial_font=` / `acid_font=` / `mono_font=`）。
- 候选里没有 CJK 字体的机器上，退路会找一个含中文字形的字体；想要确定的字形，还是自己传 `cn_font=`。

---

## 4. 章节卡（`editorial_chapter_card`）

低对比水印、条形码擦入、中英双语标题；英文行用 `en_blend`（默认 `difference`）和中文行叠出反色。

```python
editorial_chapter_card(
    name, cn_title, en_title, *, watermark='EPOCH // 01', rect=(0, 0, 1920, 1080),
    palette=None, cn_font=None, en_font=None, mono_font=None, engine='auto',
    enter_frame=1, hold_frames=45, dissolve_frames=13, z=10, include_bg=True, collection=None,
    en_blend='difference', watermark_scale=0.21, barcode_seeds=(11, 19),
    curve_in='ease-out', curve_fade='linear', strict_fonts=False,
)
```

| 参数 | 含义 |
|---|---|
| `watermark` | 右侧叠放的章节标记，`\n` 分行，颜色 `palette['watermark']`。 |
| `include_bg` | 默认铺一块不透明的 `palette['paper']` 整屏底板。叠在你自己的图上时设 `False`。`True` 且下面没有别的底时，`enter_frame` 那帧透明度为 0，会透出黑。 |
| `en_blend` | 英文行混合模式。`difference` 的结果颜色是 `difference_ink` 与下面颜色之差，只在原片的浅纸 + 深墨组合上好看；彩色底图上改 `'normal'` 或 `'screen'`。 |
| `watermark_scale` | 水印字号占 `rect` 高度的比例。 |
| `barcode_seeds` | （左侧竖条、底部横条）条形码种子。 |
| `dissolve_frames` | 整组透明度淡入 `[enter_frame, enter_frame + dissolve_frames]` 与淡出的长度。 |
| `curve_in` / `curve_fade` | 条形码擦入曲线 / 整组淡入淡出曲线（默认线性，让纸底均匀溶解）。 |

```python
sc = core.new_scene('chapter_only', 1, 30, 1280, 720, fps=30)
core.image_layer('bg', 'photo.jpg', (0, 0, 1280, 720), z=0)
reion.editorial_chapter_card(
    'chap', '制作流程', 'Design Process', watermark='COSMIC\nEPOCH\n01', rect=(0, 0, 1280, 720),
    palette=reion.derive_palette('#9CCBEF', '#0E2A55'), include_bg=False, en_blend='normal',
    enter_frame=1, hold_frames=16, dissolve_frames=4, z=10,
)
core.render(sc, [1, 10, 24], 'out_chap')
```

---

## 5. 透视代码墙（`perspective_code_wall`）

等宽代码块用 `fx.corner_pin` 做 Y 轴透视，向右渐隐，不带底板。

```python
perspective_code_wall(
    name, rect, *, code_lines=None, palette=None, mono_font=None, engine='auto',
    size_px=None, tilt_x=0.14, tilt_y=0.07, fade_right=0.92, enter_frame=1,
    reveal_frames=16, z=3, opacity=0.82, collection=None, curve_in='ease-out', strict_fonts=False,
)
```

- `code_lines`：任意文字行；默认是宇宙学代码片段，不是用法要求。颜色 `palette['code_ink']`。
- `tilt_x`、`tilt_y`：占 `w`、`h` 的比例，透视梯形收缩和上下收口。
- `fade_right`：横向渐隐遮罩的终点（占 `rect` 宽度的比例，起点是 8%）。
- `reveal_frames`：raster 引擎下用 `text.type_on` 逐字打出；打字之后才挂遮罩，保证 `Opacity` 插座连线完整。`curve_in` 是整组淡入的曲线。
- native 引擎下跳过打字，改整组淡入；找不到等宽字体时画 24 条几何占位条。

---

## 6. 网格、遥测边栏与标注框

```python
cv_callout_cluster(
    name, specs, *, frame_size=(1920, 1080), palette=None, mono_font=None,
    engine='auto', start_frame=1, stagger_every=3, trim_frames=8,
    line_width=1.25, z=15, collection=None, box_opacity=0.85, label_opacity=0.88,
    curve_in='ease-out', curve_fade='linear', strict_fonts=False,
)
telemetry_perimeter(
    name, *, frame_size=(1920, 1080), palette=None, mono_font=None,
    engine='auto', start_frame=1, reveal_frames=12,
    top_status=..., right_status=..., bottom_status=..., z=20, collection=None,
    text_opacity=0.92, barcode_seeds=(21, 37), right_rotation=90.0,
    curve_in='ease-out', curve_fade='linear', strict_fonts=False,
)
```

- 标注 `specs`：`{'rect': (x, y, w, h), 'label': str, 'corner': 'top-left'|'top-right'|'bottom-left'|'bottom-right'}`；`rect` 的值都 `<= 1.05` 时按 `frame_size` 当作比例。框和字的颜色都是 `palette['ink']`，透明度用 `box_opacity` / `label_opacity`。
- 三条状态字符串是宇宙学占位文案，换成你自己的。`right_rotation` 是右侧竖排字的旋转角（度）。
- 网格线直接用 `layout.grid_layer`，线宽 1.4、`fade_x` 向右渐强是原片的做法：下面再叠 `fx.photomosh` 时细线不会被糊黑。

```python
sc = core.new_scene('grid_hud_only', 1, 24, 1280, 720, fps=30)
pal = reion.derive_palette('#9CCBEF', '#0E2A55')
core.image_layer('bg', 'sky.jpg', (0, 0, 1280, 720), z=0)
layout.grid_layer('grid', (0, 0, 1280, 720), cols=7, rows=4, style='lines', color=pal['grid'],
                  line_width=1.4, fade_x=(0.15, 1.0), z=2)
reion.cv_callout_cluster('cv', reion.DEFAULT_CALLOUTS, frame_size=(1280, 720), palette=pal, start_frame=2, z=8)
reion.telemetry_perimeter('peri', frame_size=(1280, 720), palette=pal, start_frame=4, z=12,
                          top_status='ROUTE 07  ALT 4200', right_status='LOCKED', bottom_status='CHECKSUM OK')
core.render(sc, [18], 'out_hud')
```

---

## 7. 酸性几何与程序化星云

```python
acid_star_layer(name, center, size=90.0, *, concavity=0.22, rotation=0.0, color='#1F242F',
                tangent_crosshair=True, crosshair_scale=1.65, crosshair_width=1.2,
                crosshair_color=None, reveal=1.0, z=10, opacity=1.0, blend='normal',
                collection=None, effects=None, crosshair_opacity=0.45)
petal_cross_layer(name, center, size=100.0, *, petal_aspect=0.18, gap_ratio=0.14,
                  core_spikes=8, core_ratio=0.22, rotation=45.0, color='#1F242F', ...)
nebula_plate_layer(name, rect, *, seed=42, mode='negative', contrast=1.35, particle_density=1.0,
                   paper_color='#ECECE9', ink_color='#332F2F', core_tint='#585453', falloff=1.3,
                   resolution=(720, 720), z=2, opacity=1.0, blend='normal',
                   collection=None, effects=None, opaque=False)
```

- 星形与花瓣默认颜色 `#1F242F`（原片的墨）：换画面就传 `color=`。
- `nebula_plate_layer`：纯 NumPy 多层分形噪声 + 域扭曲 + 脊线 + 多尺度星点，边缘正弦羽化。`mode='negative'`（默认）是从 `ink_color` 到 `core_tint` 的烟雾，**alpha 是形状**，颜色会透出下面的底；`mode='positive'` 是青蓝到白的等离子。`seed` 任意整数，换一个种子就是另一团云。`paper_color` 只在 `opaque=True` 时使用：把星云预先合成到 `paper_color` 上、alpha 全 1，用于 `multiply` / `screen` 混合；默认 `opaque=False` 时它不起作用。
- 画面里的星云和星点配色：`ink_color` / `core_tint` 对应 `palette['nebula_core']` / `palette['nebula_mid']`。
- 云是构建时烘出的一张静态图（`resolution=(720, 720)`），不是逐帧动的湍流。

```python
sc = core.new_scene('acid_nebula_only', 1, 20, 1280, 720, fps=30)
pal = reion.derive_palette('#9CCBEF', '#0E2A55')
core.image_layer('bg', 'sky.jpg', (0, 0, 1280, 720), z=0)
reion.nebula_plate_layer('neb', (520, 40, 680, 640), seed=11, mode='negative',
                         ink_color=pal['nebula_core'], core_tint=pal['nebula_mid'], z=2)
reion.acid_star_layer('star', (360, 260), size=120.0, color=pal['ink'], z=6)
pet = reion.petal_cross_layer('pet', (860, 360), size=110.0, rotation=18.0, color=pal['petal_light'], z=8)
anim.key_rotation(pet, 18.0, 1, curve='ease-out'); anim.key_rotation(pet, 63.0, 20)
core.render(sc, [1, 20], 'out_acid')
```

---

## 8. 玻璃浮雕色散（`mosh_effects` / `fx.photomosh`）

半透明折射玻璃、宽幅暖琥珀 / 冷青蓝色散、水平色拖影、对角双重影和液态 / 扫描线扭曲。**作为调整层或组效果时，会改变下面所有像素的颜色（色散会把暖色、冷色带到图形边缘）**；细 1 px 网格和大块暗云在里面有保护，不会被抠空。

```python
mosh_effects(*, intensity=None, chroma_shift=None, glass_translucent=None,
             relief=None, wobble=None, scan_shear=None, smear=None,
             ghost_mix=None, seed=1, evolution=0.0, mix=1.0)
```

| 参数 | 默认（`REION_MOSH`） | 光学作用 |
|---|---|---|
| `intensity` / `mix` | `1.0` / `1.0` | 总强度 / 效果混合（0 = 关）。 |
| `glass_translucent` | `0.72`（`0..1`） | 孤立粗笔画内部的折射水晶填充；1 px 网格线和大面积暗云不被掏空。 |
| `chroma_shift` | `13.0` px | 暖（琥珀）左、冷（青蓝）右的色散偏移；两种色固定，不能换。 |
| `relief` | `1.2`（`0..4`） | 平移梯度的斜面阴影和高光边。 |
| `wobble`、`scan_shear` | `4.0`、`4.5` px | 液态正弦 / 噪声起伏，以及随 `evolution` 间歇出现的 3 px 扫描线错位。 |
| `smear`、`ghost_mix` | `0.60`、`0.32` | 水平色拖影和左上方向的色重影。 |

`fx.photomosh` 与 `fx.ionization` 的区别：前者保留星云的明暗渐变，适合 28–32 帧的持续展示；后者更硬，空心 + 可选整屏 `flash_invert` 反相闪，只用于 1–4 帧的冲击。

```python
sc = core.new_scene('photomosh_only', 1, 24, 1280, 720, fps=30)
base = core.group('plate', [
    core.color_layer('bg', (0, 0, 1280, 720), reion.REION_LIGHT['paper'], z=0),
    reion.nebula_plate_layer('neb', (580, 60, 620, 600), seed=42, mode='negative', z=2),
    reion.acid_star_layer('st', (420, 320), size=110.0, color=reion.REION_LIGHT['ink'], z=4),
], z=1, effects=reion.mosh_effects(seed=5, evolution=30.0))
fx.of(base)[0].key('evolution', 0.0, 1, curve='linear'); fx.of(base)[0].key('evolution', 120.0, 24)
core.render(sc, [1, 12, 24], 'out_mosh')
```

---

## 9. 闪帧与切换（`ionization_flash` / `ionization_transition`）

```python
ionization_flash(
    target, frame, *, duration=9, peak_intensity=1.35, chroma_shift=13.0,
    glass_translucent=0.78, relief=1.2, wobble=4.2, scan_shear=5.0,
    smear=0.60, ghost_mix=0.32, invert_peak=False, seed=3,
    evolution_step=150.0, z=None, parent=None, name=None,
    curve_in='ease-in-out', curve_out='ease-out',
)
ionization_transition(
    scene_a, scene_b, frame, *, duration=15, cut_at=0.45, peak_intensity=1.40,
    chroma_shift=13.5, glass_translucent=0.78, incoming_glass=None,
    relief=1.25, wobble=4.5, scan_shear=5.5, smear=0.62, ghost_mix=0.35,
    invert_peak=True, seed=7, evolution_step=180.0, clip_visibility=True,
    curve_in='ease-in', curve_out='ease-out',
)
```

- `ionization_flash(target=None, ...)` 会新建一个整屏调整层；传一个层 / 组作 `target` 就只作用在它上面。
- `invert_peak=True` 在峰值那 1–2 帧整屏反相（`flash_invert`）；`False`（`ionization_flash` 默认）不反相。`ionization_transition` 默认反相，不想要就传 `invert_peak=False`。
- 在 `[frame, frame + duration)` 之外 `mix` 硬切回 `0.0`，与原画面逐像素相同。`ionization_transition` 对 `scene_a` / `scene_b` 用 `core.visible(..., children='intersect')`，所以里面各自的错峰动画不受影响。
- 切到暗色镜头时给 `incoming_glass=0.0`（或很小），暗底在色散尾巴里不会被洗亮。
- `curve_in` 管起势的几个键，`curve_out` 管收尾衰减的键（任何 `h.key` 认的曲线名都行）。

```python
sc = core.new_scene('flash_cut_only', 1, 24, 1280, 720, fps=30)
shot_a = core.group('a', [
    core.color_layer('abg', (0, 0, 1280, 720), reion.REION_LIGHT['paper'], z=0),
    reion.acid_star_layer('ast', (640, 360), size=140.0, color=reion.REION_LIGHT['ink'], z=2),
], z=1)
shot_b = core.group('b', [
    core.color_layer('bbg', (0, 0, 1280, 720), reion.REION_DARK['paper'], z=0),
    reion.acid_star_layer('bst', (640, 360), size=140.0, color=reion.REION_DARK['ink'], z=2),
], z=2)
reion.ionization_transition(shot_a, shot_b, frame=4, duration=15, incoming_glass=0.0, invert_peak=True)
core.render(sc, [2, 10, 11, 14, 19], 'out_cut')
```

---

## 10. CRT 暗色（`dark_effects`）

```python
dark_effects(*, period_px=None, depth=None, grain_intensity=None, seed=7, invert='rgb',
             levels=None, grain=None, scanlines=None)
```

- 管线：`fx.invert(1.0)` → `fx.levels(in_black=0, in_white=0.92, gamma=1.06, out_black=0.11, out_white=1)` → `fx.scanlines(period_px=6, depth=0.24, waveform='sine')` → `fx.film_grain(intensity=0.85, saturation=0, animated=1)`。
- **它会改变下面每个像素的颜色，不止纸底。** `invert='rgb'`（默认）逐通道反相，彩色画面会变成补色（蓝天变橙）；`invert='luma'` 只反亮度、保留色相（`invert` 加 180 度 `hue_rotate`），颜色还认得出来；`invert=None` 不反相（仍然会抬黑、加扫描线和颗粒，`levels` 自己调）。
- `levels`、`grain`、`scanlines` 是字典，合并覆盖上面那些默认键（`levels` 的键是 `fx.levels` 的参数，`grain` 是 `fx.film_grain` 的参数如 `size softness saturation shadows midtones highlights animated`，`scanlines` 是 `fx.scanlines` 的参数如 `angle phase waveform mix`）。`depth=0`、`grain_intensity=0` 分别让扫描线、颗粒失效。
- 在序列里：从 `fx.photomosh` 到暗色之间走的是 2 帧 `fx.ionization(flash_invert=1.0, hollow=0.0)` 硬切，不是慢速 `0..1` 叠化（反相叠化在 0.5 处会是一片糊灰）。

```python
sc = core.new_scene('dark_crt_only', 1, 10, 1280, 720, fps=30)
core.group('crt', [
    core.color_layer('bg', (0, 0, 1280, 720), reion.REION_LIGHT['paper'], z=0),
    reion.nebula_plate_layer('neb', (520, 60, 680, 600), seed=42, mode='negative', z=2),
    reion.acid_star_layer('st', (340, 360), size=120.0, color=reion.REION_LIGHT['ink'], z=4),
], z=1, effects=reion.dark_effects(seed=9, invert='luma', levels={'out_black': 0.2}))
core.render(sc, [1], 'out_dark')
```

---

## 11. 完整序列（`reion_motion_sequence`）

```python
reion_motion_sequence(
    name='reion_seq', *, frame_size=(1920, 1080), start_frame=1, duration_scale=1.0,
    cn_title='再电离', en_title='REIONIZATION', sub_title='NGC 604',
    chapter_cn='制作流程', chapter_en='Design Process', watermark='EPOCH\n01',
    editorial_font=None, acid_font=None, mono_font=None, engine='auto', collection=None,
    palette=None, include_paper=True, chapter_bg=None,
    star_specs=None, star_concavity=0.22, star_color=None, petal_specs=None,
    callouts=None, code_lines=None, terminal_text=None,
    grid_cols=7, grid_rows=4, nebula_seed=42, nebula_mode='negative',
    enable_mosh=True, enable_spike=True, enable_dark=True, fx_scope=None, dark_options=None,
    curve_in='ease-out', curve_fade='linear', curve_mosh='ease-in-out', curve_spin='linear',
    strict_fonts=False,
)
```

四个阶段（受 `duration_scale` 缩放）：章节卡 → 模块网格 + 遥测搭建（点阵、网格线、代码墙、打字的主标题与终端提示、星云、标注框、旋转花瓣、切线生长的星形）→ RGB 空心 + 色散 + 扫描抖动的冲击 → 2 帧 `fx.ionization` 反相闪切到暗色 CRT。

新增参数一览（默认值保持旧行为）：

| 参数 | 默认 | 含义 |
|---|---|---|
| `palette` | `None` | 合并覆盖 `REION_LIGHT`（`derive_palette` 的结果可直接传）。 |
| `include_paper` | `True` | 整屏不透明纸底。`False` 去掉，章节卡的底板默认也跟着去掉。 |
| `chapter_bg` | `None` | 章节卡是否铺底板；`None` 跟 `include_paper`。 |
| `star_specs` | `None`（`default_star_specs`） | `[((cx, cy), size, rotation_deg), ...]`，像素；`[]` 不要星形。 |
| `star_concavity`、`star_color` | `0.22`、`palette['ink']` | 星形凹度、颜色。 |
| `petal_specs` | `None`（`default_petal_specs`） | `[(tag, (cx, cy), size, color, rotation, opacity, blend), ...]`，`color=None` 取墨色；`[]` 不要。 |
| `callouts` | `None`（`DEFAULT_CALLOUTS`） | 标注框列表；`[]` 不要。 |
| `code_lines`、`terminal_text` | `None` | 代码墙文字、终端提示文字（`''` 不要终端行）。 |
| `grid_cols`、`grid_rows` | `7`、`4` | 网格列、行数。 |
| `nebula_seed`、`nebula_mode` | `42`、`'negative'` | 星云种子与模式。 |
| `enable_mosh`、`enable_spike`、`enable_dark` | `True` | 三个整屏调整层各自的开关。 |
| `fx_scope` | `None` | 只对指定分组加这三个特效，见第 2 节。 |
| `dark_options` | `None` | 传给 `dark_effects` 的参数字典，例如 `{'invert': 'luma'}`。 |
| `curve_in`、`curve_fade`、`curve_mosh`、`curve_spin` | `'ease-out'`、`'linear'`、`'ease-in-out'`、`'linear'` | 入场 / 淡入 / 色散进程 / 花瓣旋转的曲线名；`step`（点阵步进）和 `evolution`（噪声相位）仍然是固定的。 |
| `strict_fonts` | `False` | 字体找不到时报错而不是警告。 |

序列的 `k2d_source` 里会记下 `beats`（各阶段帧号，下面的帧表就来自它）、`include_paper`、`enable`、`fx_scope`、`nebula_seed`。

### 阶段帧表（`duration_scale=0.6`，30 fps，默认参数）

| 阶段 | 调整层 / 效果 | 帧范围 | 占比 |
|---|---|---:|---:|
| 纸底章节卡 + 模块搭建 | `paper`（`z=0`）+ `chap` + `poster_grp` | F0001..F0037（37 帧） | 43.5% |
| 入口闪帧 | `spike_adj`（`fx.ionization`，`flash_invert=0`） | F0038..F0039（2 帧） | 2.4% |
| 半透明玻璃演进 | `mosh_adj`（`fx.photomosh`，`glass_translucent`、`evolution` 有动画） | F0040..F0057（18 帧） | 21.2% |
| 宽棱镜稳定保持 | `mosh_adj` | F0058..F0069（12 帧） | 14.1% |
| 反相闪切 | `spike_adj`（`flash_invert=1.0, hollow=0.0`） | F0070..F0071（2 帧） | 2.4% |
| 暗色 CRT 6 px 扫描线 | `dark_adj`（`dark_effects`） | F0072..F0085（14 帧） | 16.5% |

---

## 12. 动起来：先过曲线再传

这个包里 `reveal`、`rotation`、`phase`、`evolution` 这类参数收的都是 0..1（或角度）的原始值。直接把线性时间 `t` 塞进去就是匀速，看着像程序在跑。按下面做，先把时间过一遍曲线再传：

```python
from blender2dkits import curves

# 用 key 动画（积木内部的做法）：给每个键指定「从这里出发的那一段」的曲线
layout.key_reveal(bar, 0.0, 10, curve='ease-out-expo')
layout.key_reveal(bar, 1.0, 26)

# 逐帧自己算值（例如驱动 reveal、阈值、phase）：先 remap 再用（也可以对自己算好的 0..1 时间用 `curves.value(name, t)`）
for f in range(1, 31):
    p = curves.remap(f, 1, 30, 'ease-out-expo')        # 帧号 f 在 [1, 30] 上先过曲线，得 0..1
    ...  # 再把 p 作为 reveal / 旋转量 / phase 传给你自己的函数
```

（`curves.value(name, t)`、`curves.remap(frame, f0, f1, curve)` 是主包新增的曲线取值接口，上面按这个签名写；曲线名清单看 `docs/reference/motion/curves.md`。）

本包里能直接换曲线的位置：

- 序列：`curve_in`（网格、星形、花瓣、切线生长的入场）、`curve_fade`（星云 / 标题 / 终端的淡入）、`curve_mosh`（色散强度 / 玻璃 / 色散距离 / 拖影的进程）、`curve_spin`（花瓣旋转）。
- 单个积木：章节卡、代码墙、标注、边栏的 `curve_in` / `curve_fade`；`ionization_flash` / `ionization_transition` 的 `curve_in` / `curve_out`。
- 默认值就是原片的基础缓动（`ease-out`、`ease-in-out`、`linear`）。做重要的入场时，把 `curve_in` 换成更有性格的曲线（如 `ease-out-expo`），再配合 `stagger_every` 错开入场时间；不要用整屏缩放代替逐元素的入场。

---

## 13. 复现与验证

```sh
python -B -m unittest discover -s pilots/reion/tests
python -B tests/kits_reion/managed.py --build-only
python -B tests/kits_reion/managed.py
python tools/run.py tests/kits_reion/run.py
python tools/run.py examples/06_reion_motion_kit.py
```

`managed.py` 默认使用临时 HOME。传 `--out <新目录>` 会保留 ZIP、安装副本、日志、工程及样本帧。以同一脚本构建 640 × 360 镜头，8 个构建器各至少调用一次。先以旧入口建立对照，再在独立进程中加载受管包。测试先验证移除依赖会受阻，再仅对测试副本允许移除，核对缺失包与版本、入口未执行、重新授权后原脚本能直接运行、两次新进程重开以及另一套预设的纸色。`--build-only` 只验证构造、持久化和加载。旧版 `run.py` 要在未安装试点包的独立 HOME 运行。

`tests/kits_reion/run.py` 验证：手法包发现与持久化、`#ECECE9` 纸色、星形凹口对比、NumPy 星云动态范围、`primitives.blend` 跨进程重开像素一致、`ionization_flash` 前后零差与半透明衰减尾巴、`ionization_transition` 切点与反相时序、序列首帧的纸色、`fx.photomosh` 对星云烟雾的保留与宽棱镜、闪切反相、暗色 CRT 扫描线调制；以及第 5 节新增的解耦参数（字体屏蔽与不兜底、`derive_palette`、`dark_effects` 的三种反相与字典覆盖、星云种子与 `opaque`、`palette` / `include_paper` / `enable_*` / `fx_scope` / 版面参数 / 曲线名 / 章节卡与边栏参数）。
`examples/06_reion_motion_kit.py` 是默认版序列的采样帧检查。
动图素材在 `docs/notes/reion-photomosh-ablation.webp`、`docs/notes/reion-flash-cut.webp`。

### A10 交接

源码试点 `pilots/reion` 与 `tests/kits_reion/reion-presets` 用于测试依赖停用、恢复与重开。试点代码和测试色板不随核心分发。

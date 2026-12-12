> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.tracefx

Optical translucent tracing paper effects in the Blender 5.3 compositor: backdrop Gaussian scattering, fill-opacity vellum veil independent of front ink, 3-scale cellulose fiber modulation, capillary ink bleed with wicking and edge pooling, halo-free ink extraction, reverse-side backprint and multi-sheet stacking, multi-depth holographic HUD typography, deckled paper edges, and print/scanner homogenize grading.

## Installed effect package

Install the [paper channel](../../channels.md) and verify, trust and enable `pandluto/trace-paper` to use the six effects. The plugin contains `preview.png` and `examples/basic.py`. The core ships the `tracefx` import path only. See the [offline package guide](../../packages.md).

```python
from blender2dkits import fx, plugins

plugins.activate("pandluto/trace-paper")
effect = fx.make("pandluto/trace-paper#trace_paper", preset="airy_veil", diffusion=5)
```

Use full references in new scripts. With a managed installation, importing `tracefx` uses the same checked module. Disabled, untrusted or conflicting installations fail before registration. In the absence of a managed provider, the old module forwards to the shipped implementation for legacy scripts and short-ID scenes. After opening a managed scene call `plugins.ensure(scene)` before reading the stack.

When opening an old built-in stack with a verified managed provider, the original effect ID and keys stay intact. The next save records the provider's full capability reference, source and digest. A subsequent change of provider content requires explicit permission and the previous scene still reports the mismatch. Test this with the non-rendering legacy round trip below.

Development checks from the repository root:

```sh
python -B -m unittest discover -s tests/tracefx
python -B tests/tracefx/legacy.py
python tools/run.py tests/tracefx/run.py
python tools/run.py tests/tracefx/managed.py -- --graph-only
python tools/run.py tests/tracefx/managed.py
python tools/run.py tests/tracefx/previews.py
```

The managed test uses a temporary HOME, tests both blocked states, authorizes only its own ZIP and reopens the saved project in a new Blender process. Preview pairs are written under `out/tracefx/previews`. Override the test output directory with `B2D_TRACE_OUT`.

Quick links to standalone techniques:
- [Optical Paper Veil (`trace_paper`)](#optical-paper-veil-trace_paper)
- [Capillary Ink Bleed (`ink_bleed`)](#capillary-ink-bleed-ink_bleed)
- [Halo-Free Ink Extraction (`ink_extract`)](#halo-free-ink-extraction-ink_extract)
- [Double-Sided Backprint & Multi-Sheet Stacking (`trace_sheet`)](#double-sided-backprint--multi-sheet-stacking-trace_sheet)
- [Holographic Data HUD Typography (`holographic_hud`)](#holographic-data-hud-typography-holographic_hud)
- [Paper Edge & Homogenize Finishing (`paper_edge` / `homogenize`)](#paper-edge--homogenize-finishing-paper_edge--homogenize)
- [Mask Texture Swapping (`swap_mask_texture` / `tile_image`)](#mask-texture-swapping-swap_mask_texture--tile_image)

## Node groups, scale, and style presets

All reusable node groups live in `CompositorNodeTree` with `Input 1 = Image (Color)`, `Output 1 = Image (Color)`, `is_strip_modifier = True`, and `allow_usage_in_scene_compositor_effect = True`:

| helper | node group | role |
|---|---|---|
| `ensure_trace_group()` | `blender2dkits.trace_paper` | Backdrop blur, Fill-Opacity vellum veil + absorption, 3-scale cellulose fibers, satin wave, localized rotated/rounded/deckled SDF, cut-edge rim, drop shadow |
| `ensure_bleed_group()` | `blender2dkits.ink_bleed` | Ink softening, fractional capillary dilation, fiber wicking displacement, edge pigment pooling, pore breakup |
| `ensure_extract_group()` | `blender2dkits.ink_extract` | Premultiplied white-paper removal without halos (`soft_ink` / `threshold` / `line_valley`) |

- **`SCALE_PRESETS`**: `'s': 0.5`, `'m': 0.75`, `'l': 1.0`, `'xl': 1.6667`, `'auto': None` (`auto` resolves to `max(W, H) / 3000.0`; see "Why the scale base is 3000" below). Sheet `bounds` always stay in frame px, while micro-parameters (`diffusion`, `fiber_scale`, `edge_roughness`, `line_sigma`, etc.) scale via `resolve_scale`. Note that `ink_bleed` applies a `720p` legibility floor `max(0.78, _eff_scale)` when `scale='auto'` so capillary ink bleed stays visible at `1280x720` and `1920x1080`.
- **`STYLE_PRESETS`**: `'clean_vellum'`, `'soft_ink_bleed'`, `'heavy_bleed'`, `'ghost_diffused'`, `'backlit_white'`, `'ribbed_satin'`, `'double_sided'`, `'holographic_hud'` (alias `'vellum_hud'`), `'airy_veil'`, `'tinted_glass_veil'`.

### Why the scale base is 3000（`scale='auto'` 为什么除以 3000）

`scale='auto'` 把所有「微观像素参数」乘 `max(W, H) / 3000`：`diffusion`、`fiber_scale`、`edge_roughness`、`line_sigma` 等都跟分辨率走，纸纤维、渗墨半径、颗粒在 1080p 和 4K 上看起来是同一张纸。**基数取 3000 的原因**：本模块所有预设与参数默认值（`diffusion=8`、`fiber_scale=32`、`bleed_radius=4` …）是在约 3000 px 宽的画面上调出来的，`scale=1.0` 就等于「按那个尺寸调好的样子」；换成别的基数，所有默认数值都要重新标定，所以基数不改、数值不动。

- 不要和另一组的 `stylefx` 混：那组的 `scale='auto'` 以 **1920** 为基数（它的默认值是按 1080p 调的）。两组各自的默认值与基数配套，同一个画面里混用时各自 `auto` 即可，不要把一边的数字抄到另一边。
- 想让某个微观参数不随分辨率变，传 `scale=1.0`（数值）；`'s'/'m'/'l'/'xl'` 是 0.5 / 0.75 / 1.0 / 1.6667 的固定倍率。
- `ink_bleed` 在 `scale='auto'` 时有 `0.78` 的下限（720p / 1080p 上保证渗墨看得见）；传数值 `scale` 可绕过下限。

| registered `fx` id | stage | key parameters |
|---|---|---|
| `fx.trace_paper` | `comp` | `diffusion`, `paper_opacity`, `paper_color`, `absorption`, `fiber_strength`, `fiber_scale`, `ripple_amount`, `ripple_scale`, `box`, `angle`, `corner_radius`, `edge_roughness`, `rim_width`, `rim_strength`, `shadow_opacity`, `shadow_blur`, `fiber_tex`, `mask_map`, `paper_blend` (`normal`/`multiply`/`screen`/`overlay`), `output` (`composite`/`veil`/`mask`), `preset`, `scale` |
| `fx.ink_bleed` | `comp` | `bleed_radius`, `bleed_spread`, `bleed_opacity`, `bleed_mode` (`normal`/`multiply`/`screen`), `ink_blur`, `edge_pooling`, `wicking`, `fiber_scale`, `fiber_breakup`, `core_darken`, `pool_depth`, `bleed_color`, `fiber_tex`, `preset`, `scale` |
| `fx.ink_extract` | `comp` | `mode` (`soft_ink`/`threshold`/`line_valley`), `ink_color`, `black_point`, `white_point`, `gamma`, `level`, `softness`, `line_sigma`, `line_low`, `line_high`, `invert`, `keep_color`, `scale` |
| `fx.paper_edge` | `comp` | `roughness`, `scale`, `sharpness`, `evolution`, `rim_width`, `rim_strength`, `rim_color`, `shadow_dx`, `shadow_dy`, `shadow_blur`, `shadow_opacity`, `shadow_color` |
| `fx.homogenize` | `comp` | `variant` (`standard`/`high_contrast`/`subtle`), `black_lift`, `white_cap`, `contrast`, `grain_intensity`, `grain_size`, `grain_animated`, `grain_seed`, `soft_mix`, `soft_sigma`, `vignette`, `vignette_radius`, `vignette_softness`, `vignette_color`, `sharpen`, `sharpen_radius`, `sharpen_threshold` |
| `fx.sheet_clip` | `comp` | `box`, `angle`, `corner_radius`, `edge_roughness`, `edge_scale`, `mask_map`, `flip_x`, `scale` |

---

## Optical Paper Veil (`trace_paper`)

Applies a physical translucent vellum overlay on a `comp.adjustment_layer(z=...)` or layer without touching surface layers placed at higher `z`.

- **When to use**: diffusing background photos, gradients, or lower text layers behind a frosted translucent sheet while keeping sheet bounds animated (`box_x`, `angle`, `diffusion`) and leaving pixels outside the sheet untouched.
- **Core parameters & physical model**:
  - `diffusion` (`px`, default `8.0`): calibrated Gaussian blur sigma over everything below the adjustment layer's `z`.
  - `paper_opacity` (`0..1`, default `0.55`): controls the translucent vellum veil blend (equivalent to Fill Opacity on paper) independently of front surface ink at `z + 0.1`.
  - `paper_color` (default `(0.910, 0.918, 0.937, 1.0)`), `absorption` (`0..1`, default `0.18`), `fiber_strength` (`0..1`, default `0.22`), `fiber_scale` (`px`, default `32.0`): modulates light transmitted through 3-scale procedural cellulose fibers (`70%` macro vellum clouds + mid-scale and fine crossed fibers) or an optional repeating `fiber_tex`.
  - `ripple_amount`, `ripple_scale` (`px`): optional horizontal satin wave undulation.
  - Localization: pass `box=(x, y, w, h)` (`use_box=1`), `angle`, `corner_radius`, `edge_roughness`, `rim_width`/`rim_strength`, and `shadow_opacity`/`shadow_blur`, or supply `mask_map`.
- **Limits & boundaries**:
  - `comp.adjustment_layer(z)` affects only layers strictly below `z`. If `shadow_opacity == 0`, pixels outside the sheet SDF have zero change (`MAE == 0`); nonzero `shadow_opacity` casts soft drop-shadow pixels outside the right/bottom edge.
  - Procedural fibers are generated natively; custom paper scans must be supplied by the caller via `fiber_tex` (no external textures are bundled).

```python
from blender2dkits import comp, core, fx, tracefx

sc = core.new_scene("veil_only", 1, 24, 1280, 720)
core.color_layer("bg", (0, 0, 1280, 720), "#10141c", z=0)
core.color_layer("mark", (180, 140, 420, 420), "#e04f3d", z=2)

veil = comp.adjustment_layer(
    "vellum_veil", z=20,
    effects=[fx.trace_paper(
        box=(120, 90, 960, 540), angle=-2.5, corner_radius=12.0,
        diffusion=12.0, paper_opacity=0.62, paper_color="#c7cac4", fiber_strength=0.40,
    )],
)
fx.of(veil)[0].key("diffusion", 3.0, 1, curve="ease-out")
fx.of(veil)[0].key("diffusion", 14.0, 24)
```

- **Measured (`tests/tracefx/run.py`)**: outside localized `box` (`shadow_opacity=0`) `MAE=(0.0000, 0.0000)`; dark `#000` backdrop lifted to `135.0`, `#FFF` capped to `235.0 (< 245)`; diffusion sigma calibrated `8.42 vs 8.0 px`; `paper_opacity` lifts backdrop (`62.33 -> 202.0`) while ink luminance remains invariant (`122.0 -> 124.03`); `scale='auto'` normalized sigma matches across resolutions (`[0.00396, 0.00403]`).

### 亮底 / 高调画面二次调参指南（Light / High-Key Scene Tuning Guide）

> **重要提醒**：`clean_vellum` / `soft_ink_bleed` / `holographic_hud` 等预设的 `paper_opacity` 在 `0.50–0.72` 之间，原本面向**暗底或重色底图**。**严禁在晴空、白底或高调画面上直接照抄 `0.55–0.65` 的暖白大卡片**（例如铺满画幅的 `960x540` `paper_opacity=0.62` 矩形），否则画面会被糊成一块死白 PPT 卡片，彻底抹平云层、光影和主体层次。

在晴空、高明度白棚或浅色调画面上使用 `trace_paper` / `trace_sheet` 时，请按以下规则做二次调参：

1. **优先选用轻透预设并压低 `paper_opacity` 至 `0.15–0.32`**：
   - `'airy_veil'`：`paper_opacity=0.22, diffusion=6.5, paper_color='#e8f2fc', absorption=0.08, fiber_strength=0.14, shadow_opacity=0.10`——适合晴空/高调画面的空气感轻透叠层。
   - `'tinted_glass_veil'`：`paper_opacity=0.28, diffusion=9.0, paper_color='#d6e8fa', absorption=0.10, fiber_strength=0.12, ripple_amount=0.18, shadow_opacity=0.12`——适合带色温与细微横纹折射的半透光学片。
2. **把 `paper_color` 染成画面衍生色**：从天空、光晕或角色主题色取高明度浅色（如淡冰蓝 `#e8f2fc` / `#d6e8fa`、浅青雾 `#dff4f6`、浅暖金 `#faf0dc`），不要在蓝天或彩光上直接盖灰白/死白。
3. **用多块小 `box` 或 `mask_map` 错落透叠，避开整块大卡片**：将单块巨型矩形拆成 2–3 块尺寸不一、带轻微 `angle` 或 `mask_map` 异形切口的局部薄片，留出主体和天空呼吸感，并把 `shadow_opacity` 压低至 `0.0–0.12`。

```python
from blender2dkits import comp, core, fx, tracefx  # noqa: F401

sc = core.new_scene("highkey_airy_veils", 1, 1, 1280, 720)
core.color_layer("sky_bg", (0, 0, 1280, 720), "#8ec5f5", z=0)

# 多块小尺寸轻透光学片错落叠层（不盖死主体与天空）
comp.adjustment_layer(
    "veil_a", z=20,
    effects=[fx.trace_paper(
        preset="airy_veil",
        box=(90, 70, 340, 210), angle=-2.0, corner_radius=6.0,
        paper_opacity=0.20, paper_color="#e8f2fc",
    )],
)
comp.adjustment_layer(
    "veil_b", z=30,
    effects=[fx.trace_paper(
        preset="tinted_glass_veil",
        box=(780, 340, 380, 240), angle=1.8, corner_radius=8.0,
        paper_opacity=0.26, paper_color="#d6e8fa",
    )],
)
```

---

## Capillary Ink Bleed (`ink_bleed`)

Simulates printed or hand-inked pigment spreading laterally into paper fibers without leaving dark digital halos. Can be attached standalone to any text, shape, or alpha-extracted image layer via `fx.ink_bleed(...)` or `tracefx.trace_layer(...)`.

- **When to use**: making vector text, `layout` reticles, or crisp line drawings look optically printed on porous vellum rather than sharp vector overlays.
- **Core parameters & physical model**:
  - `bleed_radius` (`px`, default `4.0`) and `bleed_spread` (`px`, default `1.0`): fractional dilated Gaussian capillary halo outside strokes, composited via `bleed_mode` (`'normal'` | `'multiply'` | `'screen'`, controlled by `bleed_opacity`).
  - `wicking` (`px`, default `1.2`) and `fiber_scale` (`px`, default `24.0`): microscopic anisotropic displacement pulling pigment along cellulose fibers.
  - `edge_pooling` (`0..1`, default `0.15`): darkens pigment concentration along ink contours.
  - `ink_blur` (`px`, default `0.4`) and `fiber_breakup` (`0..1`, default `0.12`): softens core edges and introduces pore-level micro-transparency through strokes so underlying watermarks dimly show through.
- **`720p` / `1080p` scaling floor (`_eff_bleed_scale`)**: when `scale='auto'` (`0.0`), `ink_bleed` resolves `max(0.78, max(W, H) / 3000.0)` instead of shrinking linearly below `0.5` at `1280x720`, keeping capillary bleed and fiber wicking legible on HD deliverables. Pass a positive float `scale` (or `'s'`/`'m'`/`'l'`/`'xl'`) to override the floor.
- **Limits & boundaries**: expects clean premultiplied alpha around strokes; unextracted white-paper scans must pass through `fx.ink_extract` first, otherwise the paper rectangle itself bleeds. Very thin hairlines (`< 1.5 px`) with high `fiber_breakup` can break up into dots.

```python
from blender2dkits import core, fx, layout, tracefx  # noqa: F401

sc = core.new_scene("bleed_only", 1, 1, 1280, 720)
core.color_layer("paper_bg", (0, 0, 1280, 720), "#d7d9d4", z=0)
grid = layout.grid_layer("reticle", (160, 120, 960, 480), cols=5, rows=3, style="crosshairs", color="#ffffff", z=10)
grid.blend = "multiply"
fx.add(grid, fx.duotone("#272b28", "#272b28"))
fx.add(grid, fx.ink_bleed(preset="holographic_hud", bleed_radius=5.0, wicking=1.7, edge_pooling=0.24))
```

- **Measured (`tests/tracefx/run.py`)**: `ink_bleed` expands capillary halo outside stroke edges (`clean=236` vs `bled_b=213` adjacent blue channel); at `1280x720` with `scale='auto'`, `holographic_hud` shows measurable bleed `4 px` outside strokes (`133.7` vs `151.5`).

---

## Halo-Free Ink Extraction (`ink_extract`)

Extracts dark strokes or bright chalk markings from scanned paper images into clean premultiplied RGBA without milky white edge halos.

- **When to use**: importing scanned sketches, uneven phone photos of pen-on-paper diagrams, or printed schematics before compositing onto tracing sheets or applying `ink_bleed`.
- **Three extraction modes**:
  1. `soft_ink` (default): smooth ramp mapping luminance `<= black_point` (`0.15`) to opaque ink and `>= white_point` (`0.85`) to alpha `0.0` via exponent `gamma` (`1.0`). Best for evenly lit clean white paper with antialiased ink.
  2. `threshold`: crisp cutoff at `level` (`0.5`) with transition `softness` (`0.04`). Best for binary line diagrams and stamps.
  3. `line_valley`: divides pixel luminance by a blurred local background estimate `Gaussian(L, line_sigma)` and maps `1 - L / Gaussian(L, line_sigma)` across `[line_low, line_high]` (`0.05..0.18`). Best for unevenly shaded paper scans or gradient shadows across the page.
- **`keep_color` & `invert`**: set `keep_color=0` (default) to re-tint cleanly with `ink_color` (guaranteed `rgb = 0, a = 0` on paper pixels), or `keep_color=1` to preserve source ink hues; set `invert=1` to lift bright strokes off dark paper.
- **Limits & boundaries**: `line_valley` acts as a high-pass valley detector — solid filled dark shapes much wider than `~2 * line_sigma` lose opacity in their interior (raise `line_sigma` or use `soft_ink`/`threshold` for heavy solid fills).

```python
import numpy as np
from blender2dkits import core, fx, tracefx  # noqa: F401

sc = core.new_scene("extract_only", 1, 1, 640, 360)
core.color_layer("vellum", (0, 0, 640, 360), "#cfd2cc", z=0)
# Unevenly shaded synthetic paper scan with a dark stroke down the middle
scan = np.linspace(0.35, 0.95, 640, dtype=np.float32)[None, :, None] * np.ones((360, 1, 4), np.float32)
scan[175:185, 80:560, :3] *= 0.25
scan[..., 3] = 1.0
core.image_layer("diagram", rect=(0, 0, 640, 360), array=scan, z=10,
                 effects=[fx.ink_extract(mode="line_valley", line_sigma=12.0, ink_color="#272b28")])
```

- **Measured (`tests/tracefx/run.py`)**: all 3 modes produce `a=0.0, rgb=0.0` (zero halo) on bright paper and `a=255.0` on ink strokes; `line_valley` suppresses shaded background (`0.0`) while cleanly extracting dark strokes (`255.0`).

---

## Double-Sided Backprint & Multi-Sheet Stacking (`trace_sheet`)

High-level assembly builder returning `TraceSheet(name, veil, ink, backprint)` (`under`, `ghost`, `accent`, `glow` optional).

- **When to use**: assembling localized or full-frame vellum cards with reverse-side mirrored ink showing faintly underneath (`backprint`) and stacking multiple translucent sheets in ascending `z` so upper sheets doubly diffuse lower sheets.
- **Depth order & rules**:
  1. `.backprint` (`z - 0.1`): optional layers flipped horizontally and clipped to exact sheet SDF via `fx.sheet_clip(flip_x=True, ...)` + `fx.blur(backprint_blur, backprint_blur)` at `backprint_opacity`.
  2. `.ink` (`z + 0.1`): surface `content` layers built **before** the veil so `comp.adjustment_layer` does not capture surface ink. Applies `fx.duotone` (`mode='single_color'`), `fx.ink_bleed`, and `fx.sheet_clip`.
  3. `.veil` (`z`): `comp.adjustment_layer` carrying `fx.trace_paper`, diffusing everything below `z` (background + lower sheets + `backprint`).
  4. **Multi-sheet stacking**: calling `trace_sheet(..., z=20)` followed by `trace_sheet(..., z=40)` naturally creates second-pass optical double diffusion (`sigma_total ~ hypot(sigma_1, sigma_2)`).
- **Limits & boundaries**: `z` ordering is strict — overlapping sheets must increase monotonically in `z`. When `bounds` or `angle` is animated, key both `sheet.veil`'s `trace_paper` handle (`box_x`, `angle`) and the `fx.sheet_clip` handles on `.ink`/`.backprint` together (or parent transforms via `anim.rig`).

```python
from blender2dkits import core, tracefx

sc = core.new_scene("multi_sheet", 1, 1, 1280, 720)
core.color_layer("bg", (0, 0, 1280, 720), "#1c222b", z=0)

bp = core.color_layer("stamp_back", (260, 200, 140, 140), "#ffffff", z=10)
fg1 = core.color_layer("bar_1", (220, 260, 380, 48), "#ffffff", z=15)
s1 = tracefx.trace_sheet("sheet_lower", z=20, bounds=(140, 100, 580, 500), angle=-4.0,
                         content=[fg1], backprint=[bp], mode="single_color", preset="double_sided")

fg2 = core.color_layer("bar_2", (560, 300, 360, 44), "#ffffff", z=35)
s2 = tracefx.trace_sheet("sheet_upper", z=40, bounds=(480, 140, 560, 480), angle=3.0,
                         content=[fg2], mode="single_color", preset="clean_vellum")
```

- **Measured (`tests/tracefx/run.py`)**: `backprint` horizontally mirrors source geometry (`orig_pos=232, center=231, mirrored=160`); stacking a 2nd `trace_sheet` strictly widens blurred edge spread (`15.84 -> 19.15 px`).

---

## Holographic Data HUD Typography (`holographic_hud`)

Multi-depth telemetry data overlay built around the `'holographic_hud'` (alias `'vellum_hud'`) preset and designed specifically for holographic HUD data cards and typographic telemetry stacks rather than flat gray boxes. Works seamlessly with `layout` primitives (`grid_layer`, `frame_layer`, `ruler_layer`, `barcode_layer`) and `text.text_layer`.

- **4-depth plane structure (built strictly before `.veil` at `z`)**:
  - `sheet.under` (`z - 1.5`, `multiply`, `under_opacity=0.45`, `under_blur=7.0`): giant blurred background numerals / index codes seen deep beneath the sheet.
  - `sheet.ghost` (`z - 0.6`, `multiply`, `ghost_opacity=0.38`, `ghost_blur=3.8`): subtle mid-depth echo labels and alignment grids.
  - `sheet.veil` (`z`) + `sheet.ink` (`z + 0.1`): 3-scale organic mottled warm vellum (`#c7cac4`, `paper_opacity=0.66`, `diffusion=13.0`, `absorption=0.26`, `fiber_strength=0.44`) + charcoal surface typography (`#272b28`, 720p-floored `ink_bleed`).
  - `sheet.accent` (`z + 0.2`, `multiply`, `accent_opacity=0.88`, terracotta `#b65032`): callout frames, spec values, and connector paths with capillary bleed (`bleed_radius=3.5`).
  - `sheet.glow` (`z + 0.3`, `screen`, `glow_opacity=0.92`, pale luminescent `#eef2ed`): backlit glowing rings and lock seals (`bleed_radius=6.0`, `bleed_mode='screen'`).
- **Limits & boundaries**: relies on host system fonts (`text.any_font()`); no font files are bundled. To avoid visual overlap on dense HUDs, place `accent` callout boxes cleanly clear of hero titles and reticle borders, and verify frames with `readback` / rendered PNG inspection.

```python
from blender2dkits import core, layout, text, tracefx

sc = core.new_scene("hud_demo", 1, 1, 1280, 720)
core.color_layer("backdrop", (0, 0, 1280, 720), "#242c33", z=0)
fnt = text.any_font() or "Bfont"

u_num = text.text_layer("u_num", "(42)", font=fnt, size_px=260, x=240, y=380, color="#ffffff", z=5)
g_txt = text.text_layer("g_txt", "OPTICAL ENGINE", font=fnt, size_px=42, x=140, y=165, color="#ffffff", z=10)
s_hd  = text.text_layer("s_hd", "Trace-Paper", font=fnt, size_px=108, x=140, y=380, color="#ffffff", z=15)
a_box = layout.frame_layer("a_box", (780, 210, 300, 140), stroke="#ffffff", line_width=2.6, corner_radius=5.0, z=15)
gl_c  = core.ring_layer("gl_c", 960, 520, 46, 3.0, "#ffffff", z=15)

hud = tracefx.holographic_hud(
    "hud_main", z=20, bounds=(70, 50, 1140, 620), corner_radius=10.0,
    under_content=[u_num], ghost_content=[g_txt], ink_content=[s_hd],
    accent_content=[a_box], glow_content=[gl_c],
)
```

- **Measured (`tests/tracefx/run.py` Section 8b & `examples/05_trace_paper.py`)**: mottled vellum lift `mean=147.9, std=4.98`; 720p-floor bleed 4px outside stroke `133.7 vs 151.5`; backlit glow ring pops at `240.7 vs 147.9`; full example `05_trace_paper` passes `4/4` (`vellum mean=131.4, std=18.23`, terracotta rule `(162.7, 126.2, 109.8)`, highlight cap `(154, 250)`, animated diffusion delta `0.472`).

---

## Paper Edge & Homogenize Finishing (`paper_edge` / `homogenize`)

Standalone tactile finishing passes that can run independently of `trace_sheet`:

- **`fx.paper_edge(...)`**: turns any flat cutout rectangle or artwork layer into a physical paper scrap by eroding deckled edges inward (`roughness`, `scale`, `sharpness`, `evolution`), adding a translucent paper-thickness rim highlight (`rim_width`, `rim_strength`, `rim_color`), and casting a soft drop shadow (`shadow_dx`, `shadow_dy`, `shadow_blur`, `shadow_opacity`). Uses `stylefx._roughen_edges_fx` internally, so torn deckle cuts stay strictly within `0..roughness` px inside the original matte (nothing grows outward except the drop shadow).
- **`fx.homogenize(...)`**: top-level print/scanner grading pass (`variant='standard'` or `'high_contrast'`) placed on a high-`z` `comp.adjustment_layer` (`z=80`). Rolls off pure white (`white_cap`, `0.90`/`0.94`), lifts deep blacks (`black_lift`, `0.06`/`0.04`), applies contrast + subtle optical softness (`soft_mix`, `soft_sigma`), static (`grain_animated=0`) or per-frame (`grain_animated=1`) film grain, vignette, and unsharp crispness (`sharpen`).
- **Limits & boundaries**: `homogenize` deliberately compresses `[0, 255]` so `#FFF` renders around `~230..242`; place `homogenize` above all sheets rather than inside an individual sheet if you want stacked cards to share consistent print paper tone.

```python
from blender2dkits import comp, core, fx, tracefx  # noqa: F401

sc = core.new_scene("edge_homogenize", 1, 1, 960, 540)
core.color_layer("desk", (0, 0, 960, 540), "#252932", z=0)
core.color_layer("scrap", (220, 120, 480, 280), "#d5d7d0", z=10,
                 effects=[fx.paper_edge(roughness=5.0, rim_strength=0.35, shadow_opacity=0.28)])
comp.adjustment_layer("print_finish", z=80, effects=[fx.homogenize(variant="high_contrast")])
```

- **Measured (`tests/tracefx/run.py`)**: `paper_edge` casts drop shadow below card (`mean_alpha=29.0`); `homogenize` lifts `#000` to `12` and caps `#FFF` at `240`.

---

## Mask Texture Swapping (`swap_mask_texture` / `tile_image`)

Swap procedural textures, grain maps, or cutout masks on live scenes without breaking animation curves or node sockets.

- **`swap_mask_texture(target, new_texture=None, *, slot='fiber_tex', path=None, array=None, channel=None, feather=0.0, tile_size=None)`**:
  - On a `mask.Mask` (`tile_image` / `image` mask), delegates directly to `mask.swap_image(...)`, replacing the packed image while keeping `Offset X`/`Y`, `Scale`, `Rotation`, `Levels`, and `Feather` keyframes untouched.
  - On a `TraceSheet`, `fx.Handle`, or layer/group, updates `slot='fiber_tex'` across `.veil` and `.ink` (or `slot='mask_map'` across `.veil`, `.ink`, `.backprint`) while preserving all `Param` curves (`diffusion`, `box_x`, `angle`, etc.).
- **Limits & boundaries**: when swapping a `tile_image` mask, keep seamless/tileable arrays or paths so wrap boundaries do not show seams (`mask.tile_image` supports wrap-padded `feather`). No paper scan packs are bundled.

```python
import numpy as np
from blender2dkits import core, tracefx

sc = core.new_scene("swap_tex", 1, 5, 640, 360)
core.color_layer("bg", (0, 0, 640, 360), "#181d26", z=0)
sheet = tracefx.trace_sheet("vellum", z=20, bounds=(60, 40, 520, 280))
sheet.paper.key("diffusion", 2.0, 1, curve="ease-out")
sheet.paper.key("diffusion", 12.0, 5)

tex_a = np.full((64, 64, 4), 0.5, dtype=np.float32)
tracefx.swap_mask_texture(sheet, tex_a, slot="fiber_tex")  # diffusion keys remain intact
```

- **Measured (`tests/tracefx/run.py`)**: `swap_mask_texture` preserves eased `diffusion` keyframes verbatim (`{'frames': [1, 5], 'values': [2.0, 12.0], 'curves': ['ease-out']}`); `mask.tile_image` with `follow=True` tracks layer translation (`diff=0.00`) and updates live via `swap_image`.

---

## 解耦开关与配色指南（Decoupling Switches & Colour Guide）

默认值全部保持原来的输出（不传新参数就和以前逐像素一致）；下面的新开关用来让默认的「暖白纸 / 藏青墨 / 暗角」适配不同画面。

### 1. 新增参数一览

| 位置 | 参数 | 默认 | 作用 |
|---|---|---|---|
| `fx.trace_paper` / `ensure_trace_group` | `paper_blend` | `'normal'` | 纸色怎么盖到背景上：`normal` 直接盖（暖白纸会把蓝天变暖白），`multiply` 只会让背景变暗但保留色相，`screen` 只会提亮，`overlay` 保对比 |
| 同上 | `output` | `'composite'` | `'composite'` = 原样（背景透过纸看见）；`'veil'` = 只输出纸膜 + 阴影本身（预乘，纸外透明），可作为独立透明图层；`'mask'` = 纸的形状灰度图（含圆角 / 毛边） |
| `fx.ink_bleed` | `core_darken` | `0.22` | 仅 `multiply` 渗墨：墨核在晕圈下被压暗的程度 |
| 同上 | `pool_depth` | `0.45` | `edge_pooling=1` 时轮廓上颜料堆积的深浅 |
| `fx.homogenize` | `variant='subtle'` | — | 轻量档：几乎不抬黑 / 压白、颗粒很淡、无柔化 / 暗角 / 锐化，给已经调过色的亮画面用 |
| 同上 | `vignette_radius` / `vignette_softness` | `0.55` / `0.55` | 暗角半径（占半对角线的比例）与衰减宽度 |
| 同上 | `vignette_color` | `(0.02, 0.02, 0.03, 1)` | 暗角颜色，亮画面可改成浅色（做「亮角」）或与画面同色相的深色，不再硬编码近黑 |
| 同上 | `grain_seed` | `0.0` | 颗粒种子 |
| 同上 | `sharpen_radius` / `sharpen_threshold` | `1.0` px / `2.0` | 反锐化蒙版半径与阈值 |
| `trace_layer` | `tint` | `None`（= `mode=='single_color'`） | `False` 不把整层压成单色墨，只加渗墨、保留图层原色 |
| `trace_sheet` | `paper_blend` | `None`（= 预设） | 透传给纸膜 |
| `holographic_hud` | `paper_color`、`absorption`、`fiber_scale`、`paper_blend`、`ink_opacity`、`ink_blend`、`tint_planes`、`under_color`、`ghost_color`、`under_blend`、`ghost_blend`、`accent_blend`、`glow_blend`、`accent_bleed`、`glow_bleed` | 与原来的暖纸 HUD 一致 | 纸色 / 墨色 / 各层混合模式 / 各层渗墨参数全部透传，不用再改源码 |

### 2. 默认值与混合规则（修正后的文字）

- **`trace_layer`** 默认会把整层所有颜色压成**一种墨色**（`mode='single_color'` → `fx.duotone(ink, ink)`），墨色取预设的 `ink_color`（默认预设 `soft_ink_bleed` 是藏青 `#1f3a8a`，`clean_vellum` 是 `#181a1f`），新建的图层混合模式 `multiply`（浅色墨用 `normal`）。要保留图层自己的颜色，传 `tint=False` 或 `mode='full_color'`，此时只加渗墨、新建图层用 `normal`。
- **`trace_sheet` 的 `.ink` 组**：单色深墨默认 `multiply`；`ink_color` 是浅色（亮度 > 0.55）时自动改 `normal`（`multiply` 会让浅墨消失）；`screen` 渗墨的预设（如 `backlit_white`）用 `screen`。`ink_blend=` 可显式指定。
- **`homogenize`** 的暗角不再硬编码近黑：`vignette` 是强度，`vignette_color` 是颜色，`vignette_radius` / `vignette_softness` 是形状；亮画面用 `variant='subtle'` 或把 `vignette_color` 换成浅色。

### 3. 每个效果会改什么，按画面主色怎么配

| 效果 | 会改什么 | 要换的色 / 混合 |
|---|---|---|
| `trace_paper` / `trace_sheet` 的纸膜 | 纸以下的所有图层被模糊，并盖上一层 `paper_color` 的半透明膜；默认暖白 `#e8ebef` 附近，所以彩色背景会被「洗灰洗暖」 | `paper_color`、`paper_opacity`、`paper_blend` |
| 墨（`ink_bleed` / `trace_layer`） | 笔画向外渗出一圈晕；`single_color` 会把笔画颜色整个换成一种墨 | `ink_color`、`bleed_mode`、`bleed_color`、`tint` |
| `homogenize` | 压白 / 抬黑 / 加颗粒 / 加暗角：整幅画面的影调都变 | `variant`、`vignette_color`、`white_cap` |
| `paper_edge` | 只改被作用图层的边缘（毛边、边缘高光、投影） | `rim_color`、`shadow_color` |

| 画面主色 | 配色方向 | 混合 / 不透明度 | 避开 |
|---|---|---|---|
| 暗灰 / 重色底（原版） | 默认暖白纸 `#c7cac4`，`paper_opacity 0.55–0.66`，炭黑墨 | `normal` | — |
| 蓝天白云（亮、高调） | 纸 `#e8f2fc` / `#d6e8fa`（取自天空的高明度色），墨藏青 `#1d2d44`；预设 `airy_veil` / `tinted_glass_veil` | `paper_opacity 0.15–0.32`；整页覆盖时 `paper_blend='multiply'` 保天空的蓝；局部 `box` 多块错落，`shadow_opacity 0–0.12`；`homogenize` 用 `subtle` | 暖白大卡片 `paper_opacity 0.6` 铺满画幅（会糊成一块死白）；`homogenize` 默认暗角 |
| 暖橙黄昏 | 纸 `#faf0dc`，墨深棕 `#3a2418`，`vignette_color` 深棕 | `paper_blend='overlay'` / `multiply`，`paper_opacity 0.25–0.4` | 冷藏青墨（与暖底打架） |
| 夜蓝 | 纸 `#0e1c30` 深蓝，墨浅冰蓝（浅墨用 `normal` / `screen`） | `screen` 或 `normal` | 浅墨配 `multiply`（会消失） |

蓝天白云（亮）示例：纸膜不盖死云层、墨用藏青、最后只做轻量整饰。

```python
from blender2dkits import comp, core, fx, tracefx

sc = core.new_scene("sky_trace", 1, 1, 1280, 720)
core.color_layer("sky", (0, 0, 1280, 720), "#8ec5f5", z=0)
core.color_layer("cloud", (300, 200, 600, 260), "#ffffff", z=2)

# 局部薄纸：multiply 保天空的蓝，低不透明度，不画阴影
comp.adjustment_layer("veil", z=20, effects=[fx.trace_paper(
    preset="airy_veil", box=(160, 110, 460, 300), angle=-2.0, corner_radius=8.0,
    paper_color="#e8f2fc", paper_opacity=0.24, paper_blend="multiply", shadow_opacity=0.0)])

# 文字 / 线稿：只加渗墨，保留图层自己的颜色（tint=False），或指定藏青单色墨
title = core.color_layer("title_bar", (200, 150, 360, 40), "#1d2d44", z=25)
tracefx.trace_layer(title, preset="airy_veil", tint=False)

# 整饰：轻量档，暗角换成浅色
comp.adjustment_layer("finish", z=80, effects=[fx.homogenize(variant="subtle", vignette=0.10,
                                                             vignette_color="#dfeeff", vignette_radius=0.7)])
```

### 4. 输出成透明纸膜 / 遮罩（`output='veil'` / `'mask'`）

`trace_paper` 默认是「调整层」效果：对它下面的合成结果做模糊并覆盖纸膜。`output='veil'` 把效果放在一个**普通图层**上时，只输出纸膜 + 阴影本身（预乘 alpha，纸以外完全透明），这个图层就能当成独立的纸膜，叠在任何画面上并单独给混合模式 / 不透明度 / 曲线；`output='mask'` 输出纸的形状灰度，可当别的图层的遮罩。

```python
# 一张纸膜图层：纸以外透明，背景完全不被改动
film = core.color_layer("film", (0, 0, 1280, 720), "#ffffff", z=5, effects=[fx.trace_paper(
    box=(160, 110, 460, 300), corner_radius=10.0, paper_color="#ff8800", paper_opacity=0.5,
    shadow_opacity=0.25, output="veil")])
film.blend = "multiply"      # 纸膜自己的混合模式，在图层上给

# 形状遮罩：灰度，含圆角 / 毛边
shape = core.color_layer("shape", (0, 0, 1280, 720), "#ffffff", z=6, effects=[fx.trace_paper(
    box=(160, 110, 460, 300), corner_radius=10.0, edge_roughness=3.0, output="mask")])
```

> 注意：`comp.adjustment_layer` 是对下面已合成好的画面做处理再替换，所以 `output='veil'` / `'mask'` 只对**普通图层**上的 `trace_paper` 有意义；放在调整层上用它没有意义（也没有测试覆盖）。`trace_sheet` / `holographic_hud` 没有 `output` 参数，固定按 `composite` 工作，要独立纸膜请直接用 `fx.trace_paper(output='veil')`。

### 5. 可拆子效果

`tracefx` 的每个效果都能单独用，不必走 `trace_sheet`：

- `fx.ink_bleed(...)`：任何文字 / 形状 / 线稿图层单独加毛细渗墨（`bleed_mode='multiply'` 压暗墨核、`'screen'` 发光、`'normal'` 同色晕）；
- `fx.ink_extract(...)`：只把扫描纸抠成无白边的墨层；
- `fx.paper_edge(...)`：只给一个图层加毛边 + 边缘高光 + 投影；
- `fx.sheet_clip(...)`：只把图层裁成旋转圆角 / 毛边的纸形；
- `fx.homogenize(...)`：只做整幅整饰；
- `fx.trace_paper(...)`：只要纸膜（普通图层上 `output='veil'` 就是一个独立纸膜）。

### 6. 动起来

纸的位置、角度、模糊、不透明度都是可关键帧参数（`box_x`、`angle`、`diffusion`、`paper_opacity` …），用缓动函数逐帧驱动即可：

> `curves.remap(frame, f0, f1, curve='ease-out-cubic', v0=0.0, v1=1.0, clamp=True)` 把帧号映射成 `v0..v1` 的曲线值（曲线名同 `curves` / `easing` 文档）。该函数由曲线模块提供，本分支的 `curves.py` 里还没有它，下面的示例是文档用法，不进 tracefx 的测试；缺它时用 `t = 1 - 2 ** (-10 * u)`（`u` 为 0..1 的线性进度）手算 ease-out-expo 即可。

```python
from blender2dkits import curves, fx

veil = comp.adjustment_layer("veil", z=20, effects=[fx.trace_paper(
    preset="airy_veil", box=(160, 110, 460, 300), paper_opacity=0.0, diffusion=0.0)])
h = fx.of(veil)[0]
for frame in range(1, 25):
    u = curves.remap(frame, 1, 20, 'ease-out-expo')          # 0 -> 1，前快后慢
    h.key("paper_opacity", 0.24 * u, frame)
    h.key("diffusion", 9.0 * u, frame)
    h.key("angle", -4.0 * (1.0 - u) - 2.0 * u, frame)
```

不用 `curves.remap` 时，直接两帧关键帧 + 曲线名也行（见上面 `trace_paper` 的示例：`.key("diffusion", 3.0, 1, curve="ease-out")`）。

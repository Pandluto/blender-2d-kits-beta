> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.text

Editable text layers for layered 2D motion graphics. A text layer is a **core layer** (`blender2dkits.core`): it uses core's
`LayerMaterial` (emission of CSS code values, keyframable `Opacity` node), is registered with `core.register_layer`
and is stacked, blended (any of the 16 CSS blend modes in `core.BLENDS`), blurred and decoded by `core.finalize` / `core.render`
like any other layer; `core.key_opacity` / `key_position` / `visible` work on the returned object. One call creates
it, every text source parameter lives in custom properties `k2d_text_*` on the object, and `refresh_text` /
`refresh_all` rebuild the layer after the properties were edited (UI or script, headless too).

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import text
```

## Engines

| | `raster` (default) | `native` |
|---|---|---|
| Object | mesh plane + PNG texture | Blender text object (FONT curve) |
| Glyphs | SVG -> PNG via sharp/librsvg (Node), the same stack a browser-based renderer uses; hinted, kerned, browser-like | Blender's own outline fill, anti-aliased by Eevee samples |
| Editable in Blender | through the `k2d_*` properties + `refresh` (the PNG is regenerated, ~0.1 s per batch) | directly in the UI (Tab, edit mode) as well as through the properties |
| Needs outside tools | Node + sharp (see below) | none |
| Curved text | glyphs placed along the path one by one (advance widths from the font file, no kerning) | Blender Text on Curve |
| Tracking | exact (CSS `letter-spacing`) | exact (Blender adds `(space_character-1) * 0.5 * size` to each advance; derived from that) |
| Pixel match | the reference (matches browser-rendered text) | straight line: ink box MAE 30/255, width within 1.2 % of raster; curved: MAE 6.8/255 (see test) |

Trade-off: use `raster` when the text has to look exactly like the browser rendering (a production port could not get
Blender's native text closer than MAE 1.40 on small type; layout differences such as kerning/hinting add up along a
line). Use `native` when the text should stay a live Blender object (animatable `body`, extrude/bevel, shape keys,
no external process) and a few pixels of layout drift are acceptable. Switching `k2d_engine` and calling
`refresh_text` converts the object in place (name, location and properties are kept; the new object is returned).

## API

### `text_layer(name, text, font="Barlow", size_px=32, x=0, y=0, color="#ffffff", tracking=0, line_height=None, align="left", curve=None, engine="raster", z=0, family=None, weight=None, collection=None, opacity=1.0, blend="normal", blur=None, soft=None, anchor="baseline-left", body=None, reveal=None, effects=None, stroke=None, paint_order="normal") -> bpy.types.Object`

| parameter | unit / values | meaning |
|---|---|---|
| `name` | string | object name; base of the PNG file name |
| `text` | string | `\n` starts a new line (curved text: line breaks become spaces) |
| `font` | alias, file name, or absolute path | aliases: `Barlow` (= `Barlow Bold`), `Barlow SemiBold`, `Barlow Black`, `DINish`, `DINish Black`, `DINish Expanded` (`... Black`, `... Regular`), `IBM Plex Mono`, `IBM Plex Mono SemiBold`, `Inter` (`Inter Bold`), `Segoe UI`, `Segoe UI Bold`, `Times New Roman` (`Times New Roman Bold`), and for Chinese `Noto Sans SC`, `OPlus Sans` (`OPlus Sans Bold` / `Medium` / `Regular`), `Microsoft YaHei` (`YaHei`, `Microsoft YaHei Bold`). **Font rule for display / title type:** do not use YaHei (the two aliases stay only as a fallback), SimHei / Heiti, DengXian, any STxxx (Huawen) face, or any Song / Kai / FangSong style; pick a modern face (`OPlus Sans`, `Noto Sans SC`, `DINish Expanded`, `Inter`) that fits the picture. The aliases are file names, nothing is shipped: a face is found only if its file is in a font folder (see below), so a missing one raises an error naming the file. A file name is searched in `BLENDER2DKITS_FONT_DIRS` and the system font folders. blender2dkits ships no fonts: users borrow installed ones or add a folder (for example another program's fonts) with `BLENDER2DKITS_FONT_DIRS`. Family and weight for the raster engine are read from the font file. |
| `size_px` | px | font size (em) in output pixels |
| `x`, `y` | px, origin top-left, y down | the anchor point (see `anchor`; default: baseline origin of the first line). The object location is the anchor (`x*0.01`, `-y*0.01`). |
| `color` | anything `core.rgba` takes (`#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, CSS names, `rgb()` / `rgba()`, `hsl()` / `hsla()`, `transparent`), or tuple (floats 0..1 or ints 0..255) | CSS sRGB code values, stored as 8-bit `#rrggbbaa` |
| `tracking` | px | extra advance after each glyph |
| `line_height` | px | baseline to baseline; default `1.2 * size_px` |
| `align` | `left` / `center` / `right` | about the anchor; for curved text about the path (start, middle, end) |
| `curve` | list of `3n+1` (x, y) px points, relative to `(x, y)` | cubic Bezier path (p0, c1, c2, p1, c1, c2, p2 ...). Text starts at `p0`, glyph tops point to the left of the travel direction. Helper: `arc_curve(cx, cy, r, a0, a1)` (degrees, screen coordinates, 0 = +x, 90 = down). |
| `engine` | `raster` / `native` | see above |
| `anchor` | `baseline-left` (default), `ink-center`, `ink-left`, `ink-right`, `ink-top-left`, `ink-top-center`, `ink-top-right`, `ink-bottom-left`, ... (`ink-middle-left` = `ink-left`) | what `(x, y)` is. See "Ink anchoring". |
| `body` | `{frame: "text"}` or None | string shown from that frame on (constant keys); `text` is shown before the first key. See "Text that changes over frames". Raster only. |
| `reveal` | `{frame: n_chars}` or None | type-on: first n characters shown from that frame on. See "Typing". Raster, straight text, not with `body`. |
| `z` | core stacking order, float, `0 <= z < 899` | stored in core's `k2d_z`; object z = `z * 0.01` |
| `family`, `weight` | string, CSS weight | override what the font file says (raster only) |
| `opacity` | 0..1 | value of the material's `Opacity` node (core's, keyframable with `core.key_opacity(obj, v, frame)`) |
| `blend` | one of the 16 CSS names in `core.BLENDS` (`normal`, `multiply`, `screen`, `overlay`, `soft-light`, `color-dodge`, ...; `soft_light` still accepted) | core blend mode (`k2d_blend`) |
| `blur`, `soft` | sigma px or `(sx, sy)`; `(sigma px, mix)` | core per-layer blur (`k2d_blur`, `k2d_soft`), see `docs/reference/composition/core.md`; change later with `core.set_blur(obj, ...)` |
| `stroke` | None or `(width_px, color)` | 描边（CSS `-webkit-text-stroke`），见下文"描边"。只限 raster。 |
| `paint_order` | `normal` / `stroke` | `normal`：描边画在填充上面（CSS 默认）；`stroke`：描边垫在填充下面（CSS `paint-order: stroke`） |

`color` also accepts core's `'color(xyz-d65 x y z)'` strings (see `docs/reference/composition/core.md` for the full colour list). Text layers have `k2d_origin = (0, 0)`, so
`core.key_position(obj, x, y, frame)` positions the baseline anchor (same meaning as `x`, `y`).
Stored properties (editable in the Object properties panel, "Custom Properties").
Text source parameters, namespace `k2d_text_`: `k2d_text_text`, `k2d_text_font`, `k2d_text_family`,
`k2d_text_weight`, `k2d_text_size_px`, `k2d_text_x`, `k2d_text_y`, `k2d_text_color`, `k2d_text_tracking`,
`k2d_text_line_height` (0 = default), `k2d_text_align`, `k2d_text_curve` (JSON string, empty = straight),
`k2d_text_engine`, `k2d_text_anchor`, `k2d_text_body` (JSON `{"frame": "text"}`), `k2d_text_reveal` (JSON `{"frame": n}`);
bookkeeping `k2d_text_applied`, `k2d_text_applied_xy`, `k2d_text_keyed_*` (frames of the generated keys).
Shared with core (not text parameters): `k2d_kind` (= `text`), `k2d_z` (the one stacking property of every layer: shared
on purpose so core and text cannot disagree about z; edit it in the panel and refresh to restack), `k2d_blend`,
`k2d_blur`, `k2d_soft`, `k2d_origin`. Files saved before the integration (`k2d_text`, `k2d_x`, ... without the
`text_` namespace) are renamed automatically on the next refresh.

### `refresh_text(obj) -> obj`
Rebuild one layer from its properties. z, blend, blur and keyframes (opacity, position, visibility) are kept; changing
`k2d_text_engine` builds the new object with the same properties, location, material opacity and the same actions
(it is the only case that returns a different object). Raster: re-renders the PNG (skipped when the same parameters were rendered
before: the file name carries a hash of all inputs), swaps the texture and resizes/moves the plane's mesh to the new
ink box. Native: updates body, size, spacing, alignment, colour and the path. Returns the object (a new object when
`k2d_engine` changed).

Rigs and groups: a text layer may be rigged with `anim` and/or belong to a `core.group` (either order). `refresh_text` keeps the
pivot empty, the parent inverse, `k2d_group`, z, blend, blur and all keys; an engine switch builds the new object under the same
parent with the same parent inverse and renames it to the old name (`Group.members` finds it again). Tested in `tests/interop`
(raster -> native -> raster, edited text, world matrices equal at every keyed frame).

### `glyph_layers`, `key_glyphs`, `pen_positions`, `glyph_info`
见下文"逐字图层"。

### `set_body`, `set_reveal`, `type_on`, `glyph_boxes`, `ink_bounds`
See the sections above. All take the object (or a core `Layer`); the setters refresh and return the object.

### `refresh_all(scene=None) -> [obj]`
Refresh every text layer of the scene with one Node call. Layers whose parameters did not change are skipped;
the returned list holds the layers that were rebuilt (native layers are always rebuilt, which is cheap).

### Position handling
`k2d_text_x` / `k2d_text_y` edited -> the object moves on the next refresh. Object moved in the viewport -> the next
refresh writes its position back into `k2d_text_x` / `k2d_text_y`. When the object's `location` is keyframed
(`core.key_position`) the refresh neither moves it nor reads it back: the properties stay the authored anchor that the
raster is baked for, and the animation owns the position (keep animated positions on whole pixels to stay sharp). The raster is always baked for the fractional part of the anchor, so
it lands on the pixel grid; if you move the object by sub-pixel amounts afterwards, glyph edges soften slightly.

### Other
`set_raster_dir(path)`, `raster_dir()`: where PNGs go (default: `<blend folder>/<blend name>_text/`, or the OS temp
folder for an unsaved file). Image datablocks are named `k2d.text.<object>`, texture node `Texture` (loaded with `core.load_image`: Non-Color,
channel-packed alpha; `Closest` / `CLIP` so the baked glyphs land on the pixel grid), opacity node `Opacity`
(keyframable): the same `core.LayerMaterial` every layer uses. `resolve_font`, `advances` are public helpers.

## Ink anchoring (`anchor=`)
`anchor='baseline-left'` (default) keeps the old meaning: `(x, y)` is the baseline origin of the first line (`align` picks
left / centre / right). `anchor='ink-...'` places the **ink box** (the pixels the glyphs actually cover) instead:

| anchor | `(x, y)` is |
|---|---|
| `ink-center` | centre of the ink box |
| `ink-left`, `ink-right` | left / right edge, vertical centre (`ink-middle-left` / `-right`) |
| `ink-top-left`, `ink-top-center`, `ink-top-right` | top edge, left / centre / right |
| `ink-bottom-left`, `ink-bottom-center`, `ink-bottom-right` | bottom edge, left / centre / right |

The raster engine measures the real rendering: it renders, measures the ink box (sub-pixel edges: the outermost row /
column counts with the coverage of its strongest pixel, same function as the public `ink_box(alpha)`), shifts the text by the
error and repeats (2-3 passes, tolerance 0.02 px), then bakes the PNG so the ink box lands on `(x, y)` with the fractional
part of `(x, y)` rendered into the pixels. Measured in `tests/text2` for Barlow, Times New Roman, Microsoft YaHei (also
the cat string) on 10 layers (single line, two lines, curve, tracking, several anchor kinds): error at most 0.023 px,
unchanged after `refresh_all` and after editing text / size / position through the properties. Multi-line text and
curved text anchor their whole ink. The anchor is a property (`k2d_text_anchor`), so it survives `refresh_text`.
Public helpers: `ink_box(alpha)` (numpy, same definition), `ink_bounds(layer)` (box in output px as measured when the
layer was rasterised), `body_ink_bounds(layer)`, `parse_anchor(name)`. `core.key_position` keeps its meaning: the anchor
point (the ink point for ink anchors).

Native engine: `ink-*` works too, from the evaluated outline mesh (shifted with the text curve's `offset_x/offset_y`; the
box is that of the tessellated outlines). Checked by the outline box centre, not pixel-measured.

With `body`, every string is anchored on its own ink (each frame's glyphs centre on the point).

## Text that changes over frames (`body=`)
`text_layer(..., body={frame: "text", ...})`: one layer, one mesh, one material. `text` is shown until the first key,
then each key's string from its frame on (constant keys, no blending). Raster engine: every distinct string is rendered
once (one Node call for all of them), the crops are packed on **one atlas PNG** (grid of equal cells, 1 px transparent
margin, cell = union of all ink boxes) and a keyed `Cell X` / `Cell Y` pair (Value nodes into a Mapping node in front of
the texture) selects the cell. So only one texture slot is used: the Eevee limit that caps `sequence_layer` with free
file names (12) does not apply. The cap is the atlas size, `ATLAS_MAX = 8192` px per side (hundreds of one-character
cells, tens of long lines); over the limit raises `RuntimeError('atlas too large ...')`, then split the table over two
layers. A 96-string table of one/two-character cells is a 4704 x 32 px atlas. A rendered frame is pixel-identical to a
layer showing that string alone (tested: 8 strings x 10 frames, and a 96-string table with ink anchor, diff 0).
Only the frames where the string changes get keys (plus one key before the first so `text` shows before it). Edit with
`set_body(layer, {frame: text})` (None clears) or the `k2d_text_body` property (JSON `{"frame": "text"}`) + refresh.
Native engine: not possible (Blender cannot animate a text object's body string), `body` raises `ValueError`.

## Typing / per-character reveal (`reveal=`, `type_on`)
`text_layer(..., reveal={frame: n})` or `type_on(layer, start, chars_per_frame, last=None)`: one layer in which only the
first `n` characters show (a newline counts as a character and shows nothing). `type_on` writes
`n(f) = min(N, floor((f - start + 1) * chars_per_frame))` for `f >= start` (0 before; a float rate such as 0.5 types one
character every other frame) and returns the table; `set_reveal(layer, table)` sets an arbitrary one. Before the first key
no character shows, after the last key the last value holds.
Glyph positions do not move: the whole string is rendered once and a keyed `Reveal n` value gates the pixels through a
second texture, a per-pixel character-index map (16 bit in R, G of a PNG; glyph-box ownership, see below). Characters appear,
the layout stays. For the boxes to be exact, a reveal layer places every glyph by its advance width from the font file plus
`tracking` (**no kerning**, like curved text); `align` shifts each line about `x`.
`glyph_boxes(layer)` returns `[(index, char, x0, x1, y0, y1)]` in output px: pixel `(i, j)` belongs to the glyph whose box has
`x0 <= i + .5 < x1` (before the first box: the first glyph, past the last: the last) in the line whose territory
(centre `baseline - 0.3 * size`, boundaries half a line height away) holds `j + .5`. Tested: 10 frames of a one-line mono
string and of a two-line ink-anchored string equal the full string's render masked to the first n boxes (0 levels
difference), and the glyphs of the first n characters are identical in different frames.
Not supported (raise `ValueError`): reveal with `curve`, with `body`, with the native engine.

## 逐字图层（`glyph_layers`）
`glyph_layers(name, text, font="Barlow", size_px=32, x=0, y=0, color="#ffffff", tracking=0, line_height=None, align="left", z=0, family=None, weight=None, collection=None, opacity=1.0, blend="normal", blur=None, soft=None, anchor="baseline-left", effects=None, stroke=None, paint_order="normal", split="char") -> Glyphs`

把一段文字拆成一字一层（ARCHITECTURE.md 里的做法 A）。每一块都是普通的 raster 文字图层，画质和 `text_layer` 一样。
参数和 `text_layer` 相同（只能 raster、直线文字，没有 `curve` / `body` / `reveal`），多一个 `split`：

| `split` | 一块是 |
|---|---|
| `char`（默认） | 一个看得见的字（空格不建层） |
| `word` | 一个词（连续的非空白字符），词内的字距由 librsvg 自己排 |
| `line` | 一整行（去掉首尾空格） |

位置：每块放在它在整段文字里的笔位上。笔位从字体文件算：hmtx 字宽 + GPOS `kern` 成对字距（没有 GPOS 时读老的 `kern` 表）+ `tracking`（加在字与字之间，第一个字前、最后一个字后不加，和 Pango 一样）。`align`、多行、`ink-*` 锚点都按整段文字算（ink 锚点会先把整段渲染一次量出来，和 `text_layer` 一样，有缓存）。公开函数 `pen_positions(font, line, size_px, tracking=0) -> (xs, width)` 给出一行的笔位。

返回 `Glyphs`：它就是一个 `core.Group`（`.obj` 是组的空物体），成员按阅读顺序排。`len(g)`、`g[k]`、`for o in g` 拿到每块的物体；`g.info` 是 `[{"index", "char", "line", "rank"}]`。

| 放在哪 | 什么 |
|---|---|
| 组 | `opacity`、`blend`、`blur` / `soft`、`effects`（整段文字当一层看，和 `text_layer` 一样） |
| 每块 | 字体、字号、颜色、描边；z = `z + rank * 0.001`（组内顺序） |

每块的属性：`k2d_kind = 'text'`（`refresh_text` / `refresh_all` / readback 都把它当文字层），名字 `<name>.g<index>`，另有 `k2d_source` JSON：

| 键 | 含义 |
|---|---|
| `builder` | `"text.glyph_layers"` |
| `group` | 组名 |
| `index` | 这块第一个字在 `text` 里的位置，从 1 数，换行也算一个（和 `glyph_boxes` / reveal 一样） |
| `char` | 这块的字符串（一个字、一个词或一行） |
| `split`, `line`, `rank` | 拆法；第几行（从 0 数）；阅读顺序（从 0 数） |

组的空物体也有 `k2d_source`（`builder`、`text`、`split`、`font`、`size_px`、`x`、`y`、`anchor`、`align`、`count`）。`readback.describe` 里组是 `group` 行带 `source`，每块是 `text` 行带 `source`。`glyph_info(obj)` 读回一块的 `k2d_source`（不是逐字图层返回 None）。

动画：每块是普通图层，用普通关键帧。`core.key_opacity(g[k], ...)`、`core.key_offset(g[k], dx, dy, f)`（相对原位置的像素位移）、`anim.key_scale` / `key_rotation`（默认枢轴是这个字的墨迹中心）、`core.key_blur` 都能用；曲线、F-curve 修改器都在 Blender 里照常可改。没有逐帧烘焙。

### 和 `text_layer` 比（`tests/text_glyphs`）
同样的文字，一边 `text_layer`，一边 `glyph_layers`，同一帧渲染比像素（白字黑底，0..255）：

| 情况 | 最大差 | 文字框内平均差 |
|---|---|---|
| Barlow 字距对（AV、Wy、To）18 块 | 5 | 0.05 |
| Times New Roman（kern 表）17 块 | 12 | 0.02 |
| 微软雅黑（喵喵喵，喵喵喵 AV） | 8 | 0.50 |
| 两行居中 + tracking 3；ink-center；ink-top-left + tracking | 5–6 | 0.05–0.08 |
| `split='word'` / `split='line'` | 3 / 0 | 0.03 / 0 |
| 墨迹重叠（Times AVATAR、tracking -1） | 28 | 0.16 |
| 描边 3 px `paint-order: stroke` | 27 | 0.07 |

笔位是准的（单字左右挪 0.02 px 误差就变大）。剩下的差来自两处：
- cairo 单独光栅化一个字和在一串字里光栅化，边缘像素差几个色阶（雅黑的横笔最明显）。看不出来。
- 两个字的墨迹压在同一个像素上时（AV 这类紧字距、负 tracking、描边伸到邻字上），整段是一张图里算覆盖，分层是一层叠一层（OVER），这几个像素差到 ~30。`paint-order: stroke` 整段时所有描边垫在所有填充下面，分层时后一个字的描边会压在前一个字的填充上。

### 限制
- 连字（fi、fl 等）和其他字形替换（`calt`、阿拉伯文）不建模：`split='char'` 时每个字单独画，不成连字。要保留连字用 `split='word'`。
- 组合附加符号（é 拆成 e + ◌́）会被拆成两块；用预组合字符或 `split='word'`。
- 字体里没有的字，Pango 会换字体画，笔位按缺字字形算，会错。
- GPOS 只读 `kern` 特性里的成对字距（类型 2，含扩展类型 9）的 X 位移和 X 前进，不读 device 表、上下文字距。
- 只限 raster 引擎。原生文字物体逐字做在我们的渲染设置下是硬边（见 ARCHITECTURE.md 做法 B）。

## 逐字动画（`key_glyphs`）
`key_glyphs(glyphs, fn, start, every=1, order="forward", seed=0) -> [(obj, frame)]`

错开时间：第 k 块（阅读顺序）在 `frame = start + floor(step_k * every)` 调用一次 `fn(obj, frame, k)`。`fn` 里用普通的 key 函数打关键帧。`glyphs` 可以是 `Glyphs`，也可以是任意图层列表。

| `order` | `step_k` |
|---|---|
| `forward` | 0, 1, 2 … |
| `reverse` | … 2, 1, 0 |
| `center` | 中间先，离中间一样远的同一帧 |
| `edges` | 两头先，往中间 |
| `random` | 用 `seed` 打乱（同一个 seed 结果一样） |
| 列表 | 一个排列：第 s 项是第 s 个出场的块 |
| 函数 | `order(k, n) -> step` |

`every` 可以是小数（0.5 = 一帧两块）。

```python
g = text.glyph_layers("title", "喵喵喵，喵喵喵", "OPlus Sans", 64, x=960, y=540, anchor="ink-center")

def pop(o, f, k):
    core.key_opacity(o, 0.0, f - 1)
    core.key_opacity(o, 1.0, f)
    core.key_offset(o, 0, 24, f - 1, curve="ease-out")   # 这一段的缓动；是普通 F-curve，在 Blender 里能改
    core.key_offset(o, 0, 0, f + 8)

text.key_glyphs(g, pop, start=10, every=2, order="center")
```

## 描边（`stroke=`）
`text_layer(..., stroke=(width_px, color), paint_order="normal")`，`glyph_layers` 同样。描边由 librsvg 画在贴图里（SVG `stroke`、`stroke-width`、`paint-order`），和字形一样锐利。

| `paint_order` | 对应 CSS | 看到的 |
|---|---|---|
| `normal`（默认） | `-webkit-text-stroke: w color` | 描边压在填充上：墨迹外扩 w/2，填充内缩 w/2 |
| `stroke` | `-webkit-text-stroke` + `paint-order: stroke` | 描边垫在填充下：墨迹外扩 w/2，填充完整 |

`width_px` 是整条描边的宽度（一半在轮廓外，一半在内），转角是斜接（miter，限 4，CSS/SVG 默认）。颜色写法和 `color` 一样，可带透明度。也可以写成 `stroke=(w, color, "stroke")`。
属性 `k2d_text_stroke`：JSON `{"width": px, "color": "#rrggbbaa", "order": "normal" | "stroke"}`，空串 = 没有描边；改完 `refresh_text` 生效。没有描边的图层不写这个属性，缓存文件名（哈希）和以前一样。
实测（Barlow 120 px 的 I，宽 4 / 8 px，两种顺序）：外框正好大 w（误差 < 0.01 px），`normal` 填充正好小 w，`stroke` 填充不变，描边像素是描边颜色。
原生引擎不支持，`engine='native'` 加 `stroke` 抛 `ValueError`。

## The sharp dependency
The raster engine (so also ink anchoring, `body`, `reveal`) needs Node + the `sharp` module (SVG -> PNG), nothing else.
Without it `refresh` raises a `RuntimeError` that names the missing module and says to set `SHARP_MODULE` (folder of an
installed `node_modules/sharp`, passed to `require()`) or to use `engine='native'` (anchors only; no `body` / `reveal`).
The lookup order is `SHARP_MODULE` env (explicit override), else `BLENDER2DKITS_SHARP` env, else `<BLENDER2DKITS_HOME>/node_modules/sharp`, else a `node_modules/sharp` in the folder that contains `blender2dkits/`, else the global npm root (`BLENDER2DKITS_HOME` env, default `~/.blender2dkits`; see "Other machines" below and
`docs/install.md`). Rendered PNGs are cached by a hash of all inputs, so a raster folder that already
holds them (with their `.json`) re-renders with no Node at all. Cache version 4: PNGs from older versions are not used.

## Raster engine requirements
The raster step runs `node _render.cjs` as a subprocess (a copy of the script is written into the raster folder),
one process per `refresh` call. It needs:
- Node: `BLENDER2DKITS_NODE` env var, else `node` on PATH, else `C:/Program Files/nodejs/node.exe`, `/opt/homebrew/bin/node`,
  `/usr/local/bin/node`.
- The sharp module (folder of an installed `node_modules/sharp`): `SHARP_MODULE` env (explicit override), else `BLENDER2DKITS_SHARP` env, else `<BLENDER2DKITS_HOME>/node_modules/sharp`, else a `node_modules/sharp` in the folder that contains `blender2dkits/`, else the global npm root. Nothing is installed for you.
  If none is found, or node cannot load it, a `RuntimeError` says to set the `SHARP_MODULE` environment variable to the folder of an installed sharp
  (or use `engine='native'`). Cached PNGs need neither Node nor sharp.
- Fonts are given to librsvg through a generated fontconfig file (`FONTCONFIG_FILE`), so font files that are not
  installed in Windows work too.

## Colour
Following CONTRACT.md the materials emit CSS sRGB code values (core's colour handling): the raster texture is read as
Non-Color, the native colour is written unconverted. `core.render` / `core.finalize` decode once at the end for the
Standard transform, so unblurred glyph interiors come out equal to the CSS code value (platform test: max error 0
levels for raster `#7be0ff`, within 1 level for native `#ff7a90`). A scene rendered without `finalize` (the text test's
own text-only scene) should set the view transform to `Raw` to see the code values unchanged.

## Example

```python
import os, sys, bpy
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import text

text.set_raster_dir("out/text")
title = text.text_layer("title", "Hello Barlow", "Barlow", 44, x=30, y=70, color="#f2f2f2", tracking=1)
label = text.text_layer("label", "LABEL 0123", "IBM Plex Mono", 22, x=30, y=120, color="#9fd0ff")
cn    = text.text_layer("cn", "你好，世界", "OPlus Sans", 40, x=30, y=190, color="#ffd166")
arc   = text.text_layer("arc", "CURVED LINE OF TEXT", "Barlow", 26, x=400, y=250, color="#ff7a90", tracking=2,
                        curve=text.arc_curve(0, 160, 160, 215, 325))

title["k2d_text"] = "Edited!"       # edit like a user would in the UI
title["k2d_tracking"] = 8.0
text.refresh_all(bpy.context.scene)  # headless-safe; only `title` is regenerated
```

## Test
Integration with core: `python tools/run.py tests/platform/run.py` (colour, blur, cut, refresh keeping z/blend/blur/keys,
engine switch, missing sharp).
`python tools/run.py tests/interop/run.py` (text in a rigged group: refresh and engine switch keep pivot, group, z, blend, blur, keys).
`python tools/run.py tests/text/run.py` (property names updated to `k2d_text_*`): four layers, two edited through properties, one
`refresh_all`, pixel diff confined to those two layers' rectangles (0 pixels outside), determinism, anchor edit,
engine switch, and a raster-vs-native MAE report (straight, tracking, curved). PNGs land in `tests/text/out/`.

`python tools/run.py tests/text_glyphs/run.py`: 逐字图层（11 组和 `text_layer` 对比、字距、readback、`key_glyphs` 错开淡入逐帧对像素、逐字 `key_offset` / `anim.key_scale`）、描边宽度（4 / 8 px，两种顺序）、存盘重开后 `refresh_all` 不重建且画面一致。42 项。

`python tools/run.py tests/text2/run.py`: ink anchoring (10 layers, 3 fonts, refresh / edit), body table (8 strings x 10 frames,
96-string atlas), type-on (10 frames, two layers), save + reopen in a fresh Blender. Prints the numbers, exit code 1 on failure.

## Limits
- `body` / `reveal` are raster-only; a body table is bounded by the 8192 px atlas; reveal lays glyphs out without kerning.
- Ink anchoring measures the un-blurred rendering; a layer blurred later (`core.set_blur`) keeps its un-blurred ink centre.
- Native text under core's pipeline is rendered with 1 Eevee sample and filter size 0, so its edges are aliased (colours
  are exact). Raising the scene's filter would soften every layer; use `engine='raster'` for finished text.
- Raster curved text uses font advance widths without kerning and places each glyph by its centre; very tight curves
  (radius < ~2x size) show uneven gaps.
- Native curved text with `center`/`right` alignment follows Blender's own behaviour (not covered by the test).
- Raster text is not shaped for complex scripts beyond what librsvg/Pango does per `<text>` run on straight text; on a
  curve each character is its own run (fine for CJK/Latin, not for Arabic).
- Glyph layers: no ligatures with `split='char'`; overlapping ink of neighbours composites with OVER (see "逐字图层").
- Old PNGs from earlier text versions stay in the raster folder (names carry a hash); delete the folder to prune.

## Other machines (macOS, Linux)
Install sharp into `BLENDER2DKITS_HOME` (default `~/.blender2dkits`): `npm install --save-exact sharp@0.34.5`
inside that folder (use the same version on every machine, here libvips 8.17.3, so glyph rasters match).
On macOS blender2dkits sets `PANGOCAIRO_BACKEND=fc`: pango's default CoreText backend ignores `FONTCONFIG_FILE` and would pick a
system font instead of the one asked for.
Fonts are the user's business: blender2dkits reads the system font folders and `BLENDER2DKITS_FONT_DIRS`; a font that is not there is
not found. Copy the repo and your scene data to the other machine; fonts are not part of it.

## Font lookup

`text.font_dirs()` returns a fresh list of font search directories in lookup order. It includes `BLENDER2DKITS_FONT_DIRS` before system directories.

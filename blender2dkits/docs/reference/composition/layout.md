> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# SPDX-License-Identifier: GPL-3.0-or-later
# Layout grids, technical frames, brackets, rulers, barcodes and callouts
# (`blender2dkits.layout`).

`blender2dkits.layout` provides reusable 2D editorial and technical annotation
primitives in Blender screen pixels (top-left origin, `+y` down), built on
native procedural shader node groups (`blender2dkits.layout_grid`,
`blender2dkits.layout_frame`, `blender2dkits.layout_bracket`,
`blender2dkits.layout_ruler`, `blender2dkits.layout_dot`), `mask.bars_layer`, and
`shape.path_layer`.

Every layer supports `z`, `opacity`, `blend`, `parent` (a `bpy.types.Collection`,
`core.Group`, or parent `Layer`), and `effects`, and records `k2d_source` for
`readback.describe` and `.blend` save/reopen persistence.

**These are building blocks, and their default colours are not yours.** Every piece below is a plain layer (the callout is a group): it can be
added to any layer, group or collection (`parent=`), takes `effects=`, `blend=` and `opacity`, and changes nothing but the pixels it draws
(thin lines, ticks, bars, a dot: no fill, no full-frame cover unless you ask for `fill=` on a frame).

- When `color` is not given, every piece takes `layout.DEFAULT_INK` (`'#1F242F'`, a dark blue-black) and the grid takes `layout.DEFAULT_GRID`
  (`'#999999'`). These are the ink colours of the REION reference film (a light paper): on a dark or saturated picture they are almost invisible
  or clash. **Always pass `color=`** (`stroke=` for `frame_layer`) taken from the picture's own palette: a light ink from the highlights for a
  dark picture, the deepest tone of the picture for a light one; grids sit quieter (a mid tone, `opacity` 0.3 to 0.6).
  Assigning `layout.DEFAULT_INK = '#...'` at the top of a script changes the default for every piece built afterwards.
- The examples below pass `color=INK` / `GRID`, which you define from the picture; the sizes, counts and seeds in them are only examples.

```python
INK, GRID = '#e9e4d8', '#6b7280'     # a light ink and a mid grey for a dark picture: YOUR picture's palette goes here
```

## `Grid`

```python
g = layout.Grid(rect, cols=4, rows=4, gutter=(0.0, 0.0), margin=0.0)
```

Pure coordinate calculator (creates no Blender objects):

- `rect = (x, y, w, h)` in frame pixels.
- `gutter`: scalar or `(gx, gy)` spacing between adjacent cells.
- `margin`: scalar, `(mx, my)`, or `(left, top, right, bottom)` inner inset.
- `.col_x(col)` / `.row_y(row)`: boundary coordinate (`0 .. cols` / `0 .. rows`).
- `.cell(col, row, colspan=1, rowspan=1) -> (x, y, w, h)`
- `.point(col, row, anchor='top-left') -> (x, y)`: anchors `'top-left'`,
  `'top-center'`, `'top-right'`, `'center-left'`, `'center'`, `'center-right'`,
  `'bottom-left'`, `'bottom-center'`, `'bottom-right'`; `'top-left'` also accepts
  outer grid coordinates `col == cols` / `row == rows`.
- `.subgrid(col, row, colspan=1, rowspan=1, *, cols=2, rows=2, gutter=(0.0, 0.0), margin=0.0) -> Grid`

## Layer Builders

### Grid Layer

```python
layout.grid_layer(
    name, rect, cols=4, rows=4, *,
    style='lines', color=None, line_width=1.5,
    cross_size=10.0, dot_radius=2.0, border=False,
    fade_x=None, fade_y=None, reveal=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
    reveal_from='left',
)
```

Builds a procedural editorial architecture grid (`blender2dkits.layout_grid`) inside `rect = (x, y, w, h)` px in a single shader pass without importing grid PNG overlays.

- `style='lines'`: evenly spaced column/row dividers inside `rect` (plus outer rectangle when `border=True`, linewidth in screen px).
- `style='crosshairs'` / `'dots'`: `cols * rows` lattice centered inside each cell (`cross_size` is the total `+` span in px; `dot_radius` is disc radius in px).
- `fade_x=(left_a, right_a)` / `fade_y=(top_a, bottom_a)`: linear alpha ramps across `rect` (`0..1`).
- `color=None` is `DEFAULT_GRID` (grey `'#999999'`): pass one from your palette.
- `reveal`: `0..1` wipe across `rect`; `reveal_from='left'` (default) | `'right'` | `'top'` | `'bottom'` is the side it starts from.
- **Boundary**: cell counts are fixed at build time (key `reveal` or `fade_x`/`fade_y`/layer transform rather than cell count); sub-1 px lines render anti-aliased softly.

```python
from blender2dkits import core, layout
sc = core.new_scene("grid_demo", 1, 24, width=1280, height=720)
g = layout.grid_layer("G", (80, 60, 1120, 600), cols=6, rows=4, style="lines",
                      color=GRID, line_width=1.5, border=True, fade_x=(0.2, 1.0), reveal=0.0)
layout.key_reveal(g, 0.0, 1, curve="ease-out"); layout.key_reveal(g, 1.0, 20)
```

### Frame Layer

```python
layout.frame_layer(
    name, rect, *, stroke='default', line_width=1.5, fill=None,
    corner_radius=0.0, trim=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
    trim_from='top-left', clockwise=True,
)
```

Exact SDF rounded or sharp rectangle (`blender2dkits.layout_frame`) with 1 px pixel-accurate coverage along edges, optional interior `fill`, and perimeter draw-on `trim` (`0..1`). By default it starts at the top-left corner and runs clockwise; `trim_from` (`'top-left'`, `'top-right'`, `'bottom-right'`, `'bottom-left'`) picks the corner it starts from and `clockwise=False` runs it counter-clockwise (from `'top-left'` it then goes down the left edge first).

- `stroke='default'` is `DEFAULT_INK`: pass your own colour; `stroke=None` draws no stroke (then give `fill=`). `fill=` paints the whole rectangle inside the frame, so a frame with an opaque `fill` covers what is under it: use a translucent colour or `blend` if you want the picture to show through.

- **Boundary**: perimeter `trim` masks the border stroke cleanly down to `0` (`max pixel = 0` at `trim = 0`); optional `fill` renders immediately inside the rounded border unless opacity/reveal is keyed separately.

```python
from blender2dkits import core, layout
sc = core.new_scene("frame_demo", 1, 24, width=1280, height=720)
f = layout.frame_layer("Box", (120, 100, 420, 240), stroke=INK, line_width=2.0, corner_radius=8.0, trim=0.0, trim_from="bottom-left", clockwise=False)
layout.key_reveal(f, 0.0, 1, curve="ease-in-out"); layout.key_reveal(f, 1.0, 18)
```

### Bracket Layer

```python
layout.bracket_layer(
    name, rect, *, color=None, line_width=2.0, arm_len=24.0, trim=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
)
```

Four-corner viewfinder L-brackets (`blender2dkits.layout_bracket`) extending inward along `rect` edges by `arm_len` px; `trim` (`0..1`) draws arms symmetrically outward from all four corners simultaneously.

```python
from blender2dkits import core, layout
sc = core.new_scene("bracket_demo", 1, 24, width=1280, height=720)
br = layout.bracket_layer("Corners", (160, 120, 360, 220), color=INK, arm_len=28.0, line_width=2.0, trim=0.0)
layout.key_reveal(br, 0.0, 1, curve="ease-out"); layout.key_reveal(br, 1.0, 16)
```

### Ruler Layer

```python
layout.ruler_layer(
    name, p1, p2, *, major_step=100.0, minor_div=5,
    major_len=14.0, minor_len=7.0, side=1,
    color=None, line_width=1.5, reveal=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
    reveal_from='start',
)
```

Graduated ruler baseline from `p1` to `p2` at any orientation (`blender2dkits.layout_ruler`), anti-aliased along arbitrary diagonal angles via `core._strip`, with major ticks every `major_step` px and `minor_div` subdivisions. `side=1` projects ticks along `(-ty, tx)` (`+y` down on horizontal left-to-right baselines); `side=-1` flips ticks to the opposite side; `reveal` (`0..1`) wipes progressively from `p1` to `p2`; `reveal_from='end'` grows it from `p2` instead (tick positions stay measured from `p1`).

- **Boundary**: tick spacing (`major_step`, `minor_div`) is baked to object coordinates at creation time (not keyed); `p1 == p2` is invalid.

```python
from blender2dkits import core, layout
sc = core.new_scene("ruler_demo", 1, 24, width=1280, height=720)
ru = layout.ruler_layer("Scale", (120, 560), (1160, 560), color=INK, major_step=100.0, minor_div=5, side=1, reveal=0.0, reveal_from="end")
layout.key_reveal(ru, 0.0, 1, curve="ease-out"); layout.key_reveal(ru, 1.0, 20)
```

### Barcode Layer

```python
layout.barcode_layer(
    name, rect, *, orientation='horizontal', count=48, seed=1,
    color=None, duty=0.55, gap=0.25, reveal=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
    width_range=(0.25, 1.75), reveal_from='start',
)
```

Deterministic pseudo-random stripe sequence built on `mask.bars_layer` supporting `orientation in ('horizontal', 'vertical')`, stripe count `count`, average fill `duty`, inter-bar spacing `gap`, reproducible `seed`, and directional wipe `reveal` (`0..1`; `reveal_from='start'` = from the left / top, `'end'` = from the right / bottom). `width_range=(lo, hi)` is the range of the random relative bar width before the bars are scaled to the mean `duty`: a narrow range such as `(0.9, 1.1)` gives an even comb, a wide one such as `(0.1, 3.0)` a few heavy bars among hairlines.

- **Boundary**: encodes visual editorial barcodes rather than scannable EAN/Code128 data; individual stripe positions are fixed at layer creation.

```python
from blender2dkits import core, layout
sc = core.new_scene("barcode_demo", 1, 24, width=1280, height=720)
bc = layout.barcode_layer("Code", (80, 620, 320, 44), orientation="horizontal", color=INK, count=48, seed=7, reveal=0.0, width_range=(0.6, 1.4), reveal_from="end")
layout.key_reveal(bc, 0.0, 1, curve="linear"); layout.key_reveal(bc, 1.0, 16)
```

### Callout Layer

```python
layout.callout_layer(
    name, start, elbow, end, *, color=None, line_width=1.5,
    dot_radius=4.0, ring=True, trim=1.0,
    z=1, opacity=1.0, blend='normal', parent=None, effects=None,
    dot_color=None, ring_color=None, ring_radius=None, linecap='round', appear='pop',
)
```

Returns a `core.Group` combining an anchor disc at `start`, optional concentric outer halo ring (`ring=True`), and `shape.path_layer` polyline (`start -> elbow -> end`, or direct two-point leader `start -> end` when `elbow=None`).

- `dot_color` / `ring_color` default to `color`; `ring_radius` px (default `max(2 * dot_radius, dot_radius + 3)`); `linecap` `'round'` (default) | `'butt'` | `'square'` for the line ends.
- `appear` is how the dot and the ring come in while `trim` grows: `'pop'` (default) makes them fully visible once `trim` passes 10 %, `'fade'` makes their opacity follow `trim` (0 to 1).
- **Boundary**: `key_reveal` animates leader draw-on `trim` (`0..1`); at `trim = 0` nothing is drawn (`max pixel = 0`).

```python
from blender2dkits import core, layout
sc = core.new_scene("callout_demo", 1, 24, width=1280, height=720)
co = layout.callout_layer("Pin", (420, 360), (540, 220), (760, 220), color=INK, dot_radius=4.5, ring=True, trim=0.0, appear="fade")
layout.key_reveal(co, 0.0, 1, curve="ease-out"); layout.key_reveal(co, 1.0, 18)
```

## Keyframing: `key_reveal`

```python
layout.key_reveal(layer, value, frame, curve=None)
```

Keyframes `reveal` or `trim` (`0..1`) uniformly across `grid_layer`,
`frame_layer`, `bracket_layer`, `ruler_layer`, `barcode_layer`, and
`callout_layer`, using the standard CSS easing rules (`k2d_anim_curves`) that
survive `.blend` save and reopen.

## Verification

`python tools/run.py tests/layout/run.py` exercises `Grid` cell/subgrid arithmetic and out-of-range `IndexError`, `grid_layer` lines/crosshairs/dots and `fade_x`/`fade_y`, `frame_layer` corners and `trim=0` zero output, `bracket_layer`, horizontal/flipped/diagonal `ruler_layer` ticks, `barcode_layer` seed determinism/direction/wipe, `callout_layer` polyline/ring/zero-trim behavior, and `.blend` save/reopen exact frame parity (`max diff 0`, `readback.describe` schema match).

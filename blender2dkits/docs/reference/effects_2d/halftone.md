> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.halftone

Single-ink rotated-grid halftone screen (ported from the "HalftoneInk" of a production shot), as shader node groups. Dot radius
follows the tone read at each cell centre; at full ink the dots grow past touching and merge. All per pixel,
deterministic, no numpy pre-pass. Colours are CSS sRGB code values (nothing is converted).

The print variant of another shot (measured two-axis grid, per-cell radius/width LUTs, tone-dependent dot/gap colours) is not
covered; it needs per-frame measured maps.

## Node groups

Blender has no image socket, and a group cannot sample an image at a coordinate computed inside itself, so the effect
is two groups joined by one texture lookup (done by `halftone()`):

| Group | Inputs | Outputs |
|---|---|---|
| `blender2dkits.halftone_grid` | UV, Width, Height (px), Cell Size (px), Angle (deg) | Centre UV, Local |
| `blender2dkits.halftone` | Tone, Local, Threshold, Ink Amount, Dot Merge, Edge Low, Edge High, Ink Colour, Paper Colour | Colour, Coverage |

`ensure_halftone_grid_group()` / `ensure_halftone_group()` create them once and return the existing one on later calls.

## API

```python
halftone(tree, input_socket=None, *, tone_image, uv=None, size=None, under_alpha=None,
         cell=3.84, angle=-30.0, threshold=0.02, ink=0.9, merge=1.52, edge=(-0.14, 0.10),
         ink_color=(0x6A/255, 0x67/255, 0xB6/255, 1), paper_color=(1, 1, 1, 1), filter='gpu',
         return_coverage=False, transparent_paper=False) -> output_socket
         # return_coverage=True -> (colour, coverage); transparent_paper=True -> (colour, alpha)
```

| Parameter | Unit / range | Meaning |
|---|---|---|
| `input_socket` | colour socket, optional | Drawn over the screen where `under_alpha` is 1 (e.g. a continuous-tone image). None = dots on paper only. |
| `tone_image` | bpy Image, Non-Color | Grey tone map in picture space, 1 = paper, 0 = full ink. Read only at cell centres. |
| `uv` | vector socket | Picture-plane UV (0..1, v up); default: new Texture Coordinate UV. |
| `size` | px | Width, height of the picture the UV spans (pixel coordinates start at its top left). `None` (default) = the current scene's render size (it used to be the fixed (1920, 816) of the source shot; pass `size=(1920, 816)` to get that back). |
| `cell` | px | Screen pitch. |
| `angle` | degrees | Screen angle. |
| `threshold` | 0..1 | Ink (1 - tone) must exceed it for a dot. |
| `ink` | 0..1 | Maximum ink opacity. |
| `merge` | half-cells | Dot radius = `merge * (1 - tone)^2` (the tone is the grey read at the cell centre, 1 = paper, so full ink, tone 0, gives `merge`). Above sqrt(2) = 1.41 neighbouring dots fuse. (`ink` is the opacity, not part of the radius.) |
| `edge` | half-cells | (low, high) of the smoothstep on `radius - distance`; sets edge softness. |
| `ink_color`, `paper_color` | RGBA, CSS sRGB | Dot and background colour. **The defaults are the source shot's: a violet ink (#6A67B6) on opaque white paper.** Pass the picture's own ink colour; with `paper_color` opaque white the layer hides everything below it (see `transparent_paper`). |
| `return_coverage` | bool | `True` returns `(colour, coverage)`: the coverage is the `blender2dkits.halftone` node's second output (0 = paper, up to `ink` = solid dot), so the screen can be used as a mask / alpha / on another colour. |
| `transparent_paper` | bool | `True` returns `(colour, alpha)`: the paper is the ink colour with alpha 0, so only the dots remain (`alpha` = coverage; with `input_socket`, `ua + coverage (1 - ua)` where `ua` is `under_alpha`). Return it straight from the `build` of a `core.shader_layer`: the layer is then dots on transparent. `paper_color` is ignored. |
| `filter` | `'gpu'` (default, alias `'linear'`) or `'exact'` | How the tone map is read at the cell centre: one Image Texture `Linear` lookup (what the original port does), or `Graph.tex(..., interp='Exact')` (four nearest fetches + lerp, no mip selection). Anything else raises `ValueError`. |

Every numeric parameter may also be a socket. The default return value is the colour socket (dots over paper, then
`input_socket` over that by `under_alpha`). The two flags above change what is returned (a tuple); `return_coverage` and
`transparent_paper` can be combined (the return is then `(colour, alpha)`).

**What it changes, and the picture's main colour.** The default is a full-frame opaque layer in one violet: it replaces what is below.
Use `transparent_paper=True` and a layer `blend` (`'multiply'` for ink on a light picture, `'screen'` for light dots on a dark one) with a
low `opacity`, or put the layer on one object / one band. The ink colour is the picture's own shade: on a pale-blue picture
(`#bfe3ff`) use a deep blue ink such as `#2a5d9f`, not the default violet. **Separable parts**: the tone map (where dots are
large) is independent of the colour; `cell`, `angle`, `merge`, `edge`, `threshold` shape the screen without touching colour;
`return_coverage` gives the screen with no colour at all.

## Filter: gpu vs exact
The tone lookup UV jumps from cell to cell, so with `'gpu'` the pixels of 2 x 2 quads that straddle a cell border can read a coarse mip
level of the tone map (details: `docs/reference/composition/core.md`, "Exact bilinear lookup"). Measured by `tests/platform_api` on a 160 x 100 layer, cell 4.5 px, angle -30,
random tone map, against a numpy implementation of the screen (an 8-bit render is 0.5 code from a float reference):

| tone map | filter | MAE (code) | max (code) | pixels off by > 2 code |
|---|---|---|---|---|
| 160 x 100 (picture size, 4.5 texels per jump) | gpu | 1.860 | 136.8 | 575 of 16000 (3.59 %) |
| 160 x 100 | exact | 0.057 | 0.7 | 0 |
| 32 x 20 (under 1 texel per jump: no mip effect) | gpu | 0.107 | 4.7 | 169 (1.06 %) |
| 32 x 20 | exact | 0.059 | 0.8 | 0 |

The default stays `'gpu'` because `tests/halftone` (the port of two production frames, MAE 0.0011) was matched with it. For a tone map at picture
resolution `'exact'` is the correct one; the 32 x 20 rows show the small remainder that is not mip related (probably the GPU's 8-bit bilinear
weights near steep dot edges; attributed by size, not isolated). A tone map is best passed as `core.data_image(...)` (float) or
`core.load_image(path)`; values above 1 are not meaningful for a tone map.

## Example

```python
import numpy as np
from blender2dkits import core, halftone

core.new_scene("demo", 1, 1, 1920, 1080)          # new_scene first: it clears the file's images
core.color_layer("bg", (0, 0, 1920, 1080), "#bfe3ff", z=1)       # the picture

# tone map: 1 = paper, 0 = full ink (a left-to-right ramp here; use your own picture's luminance)
ramp = np.tile(np.linspace(1.0, 0.0, 1920), (1080, 1))
tone = core.data_image("tone", ramp)              # float, Non-Color; or core.load_image(path)

def build(g, px):
    # dots only, transparent paper: (colour, alpha) goes straight to the layer
    return halftone.halftone(g.tree, None, tone_image=tone, cell=9, angle=45, filter="exact",
                             ink_color=(0x2a / 255, 0x5d / 255, 0x9f / 255, 1), transparent_paper=True)

core.shader_layer("dots", (0, 0, 1920, 1080), build, z=2, blend="multiply", opacity=0.6)
```

Coverage as a mask: `col, cov = halftone.halftone(g.tree, None, tone_image=tone, return_coverage=True)`, then use `cov` as the
alpha (`return col, cov`) or in your own graph.

## Test

`python tools/run.py tests/halftone/run.py` (needs no private data): `return_coverage` against a numpy version of the screen (max error
under 2.5 code values), colour = mix(paper, ink, coverage), `transparent_paper` over a grey layer (paper stays grey, dots are solid ink),
with `input_socket`, and `size=None` equal to the explicit scene size. It then rebuilds two frames of a private production port
with the group and compares rows 132-947 with its reference frames; that part prints a `SKIP` line when the data is missing (set
`BLENDER2DKITS_PV_ROOT` to the folder that holds `pv/common` and `pv/out/op1`): MAE 0.0011 (target 0.1), 0.27-0.29 % of pixels differ (max 66-76
code values, at dot rims; float operation order differs from the original node chain).

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg">
  <img alt="Blender 2D Kits for Agent" src="assets/banner-light.svg" width="100%">
</picture>

<br/>

<p>
  <a href="./README.zh-CN.md"><strong>简体中文</strong></a> ·
  <a href="./docs/agent-plugins.md"><strong>Install for Codex or Claude Code</strong></a> ·
  <a href="./AGENTS.md"><strong>Agent instructions</strong></a> ·
  <a href="docs/creation-guide.md">Agent creation guide</a> ·
  <a href="./docs/README.md">Guides by task</a> ·
  <a href="./ARCHITECTURE.md">Architecture</a> ·
  <a href="#three-pillars">Three Pillars</a> ·
  <a href="./docs/API.md">API Reference</a> ·
  <a href="docs/reference/authoring/techniques.md">Technique packs and shot breakdown</a> ·
  <a href="docs/reference/authoring/remotion.md">Remotion Mapping</a> ·
  <a href="./docs/translate.md">244 FX Table</a> ·
  <a href="./docs/install.md">Install</a>
</p>

<p>
  <img src="https://img.shields.io/badge/Blender-5.3-111113?style=flat-square&logo=blender&logoColor=FF4D1A" alt="Blender 5.3">
  <img src="https://img.shields.io/badge/Python-3.13%20Headless-334155?style=flat-square&logo=python&logoColor=white" alt="Python 3.13 Headless">
  <img src="https://img.shields.io/badge/Remotion%20Port-0.24%20MAE%20%2F%20255-FF4D1A?style=flat-square" alt="Remotion Port 0.24 MAE">
  <img src="https://img.shields.io/badge/Baseline-62%20Suites-111113?style=flat-square" alt="Historical 62-suite baseline">
  <img src="https://img.shields.io/badge/FX%20table-244%20rows%20%7C%20195%20kit%20%7C%2030%20native%20%7C%2019%20custom-334155?style=flat-square" alt="244 rows: 195 kit, 30 native, 19 custom">
  <img src="https://img.shields.io/badge/License-GPL--3.0--or--later-64748B?style=flat-square" alt="GPL-3.0-or-later">
</p>

</div>

---

## Install for Codex or Claude Code

Use Blender 2D Kits from any project. Install Git, Node.js 18+ and Python 3.13+, then run **one** of the following blocks in a terminal. No separate clone or MCP configuration is needed. Blender 5.3 is needed for scene work.

**Codex**

```sh
codex plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
codex plugin add blender2dkits@pandluto-kits
```

**Claude Code**

```sh
claude plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
claude plugin install blender2dkits@pandluto-kits
```

Start a new session and try this without rendering.

> Use the blender2dkits MCP tool `show` with `ref=compute.evaluate`. Return its signature without starting Blender.

You should see `compute.evaluate(fn, rgba, params, *, frame, frame_start, fps, precision)`. Review local scripts before approving `run`. [Desktop clients, verification, updates and troubleshooting](docs/agent-plugins.md) · [Manual MCP setup](docs/mcp.md)

## Find code by creative task

| Task | Start here |
|---|---|
| Animate type or choreograph layers | [2D motion](src/motion) · [Lettering pack](docs/channels.md#2d-motion) |
| Switch from shot A to shot B | [Wipes and dissolves](src/transitions) · [Two-shot transitions](docs/channels.md#transitions) |
| Change a layer’s appearance | [2D effects](src/effects_2d) · [Paper and ink](docs/channels.md#2d-effects) |
| Build an overlay or light a set | [UI and HUD](docs/channels.md#ui-hud) · [Scene lighting](docs/channels.md#scene-lighting) |
| Apply a complete art direction or study a reference | [REION](docs/channels.md#style-acid-editorial) · [All These Nights breakdown](docs/studies/all-these-nights.md) |

[Source map](src/README.md) · [Runnable examples](examples/README.md) · [Optional packs and migration](docs/channels.md)

## Why `blender2dkits`?

Design a shot in Python, render selected frames in headless Blender, and hand an editable `.blend` to a designer. The kit handles layers, timing and rendering. An agent can [try an original NumPy algorithm](docs/reference/procedural/compute.md), [find a reusable capability](docs/reference/extensions/discovery.md) or combine both. After review, the author decides what to [share as an offline plugin](docs/packages.md).

[Current features and pilots](docs/architecture/CURRENT.md) · [CLI](docs/cli.md) · [MCP setup](docs/mcp.md) · [Authoring plugins](docs/authoring-plugins.md)

| Starting point | What you can bring into Blender |
|---|---|
| Remotion / Web | Map easing, layer timing, gradients and supported CSS or SVG effects to kit calls. |
| After Effects / Resolve / Fusion | Look up a technique by name to find a kit call, a Blender mechanism or a custom implementation recipe. |
| Blender Python | Combine a native scene or a custom node effect with the kit’s 2D layer stack. |

```mermaid
flowchart LR
    A["Shot intent"] --> B["Custom algorithm or artwork"]
    A --> C["Existing plugin or technique"]
    B --> D["Kit layers and timeline"]
    C --> D
    D --> E["Blender render and editable .blend"]
    E --> F["Review the result and run record"]
    F -->|Revise| A
    F -->|Author approves sharing| G["Offline plugin ZIP"]
```

## Three Pillars

### 1. Agent-first 2D motion design

Stack text, artwork, gradients and SVG paths in a pixel-coordinate scene with 17 blend modes. Key layer transforms, masks and effect parameters. Use `readback.describe` to inspect the stack and `check` to measure rendered pixels.

For glitch work, use `fx.band_tear` with a frame table of bands or rectangles, `fx.pixel_sort` to sort by row luminance, and `fx.pixel_stretch` for moving smear trails. [Stretch effects](docs/reference/effects_2d/stretch.md)

### 2. Translate effects by name

The table covers **244** After Effects, Resolve and Fusion entries. Of these, **195** use kit calls, **30** describe native Blender mechanisms and **19** need custom code. Try `translate.explain("Ink reveal")` for an ordered recipe. Use the bake stage to register a NumPy implementation of a per-frame effect. [Translation table](docs/translate.md) · [Effect porting guide](docs/reference/authoring/porting.md)

### 3. Bring Remotion and Three.js work into Blender

Use the Remotion mappings for easing, springs, sequencing and colour interpolation. Import a glTF scene with `gltf.gltf_layer` or adapt a supported shader with `glsl.convert`. [Remotion mappings](docs/reference/authoring/remotion.md) · [glTF layers](docs/reference/scene_3d/gltf.md)

Use `layer3d.scene_layer` when a shot depends on perspective. It renders a private 3D scene as an RGBA sequence layer. Builders cover volume clouds, glass, Ocean water and lit artwork. The camera supports depth of field and `camera_dolly_zoom`. [3D layer guide](docs/reference/scene_3d/layer3d.md)

## Quick Start

From a checkout named `blender2dkits`, inspect a creative interface with Python 3.13+. This step works without Blender. For an installed [local npm package](docs/install.md#本地-npm-包), use the `b2d` launcher in place of `python tools/b2d.py`.

```sh
python tools/b2d.py show compute.evaluate
```

To build and render a scene, [install Blender 5.3](docs/install.md) and follow the [rendering guide](docs/reference/rendering/render.md#first-use). Try `python tools/run.py examples/01_minimal.py` for a development example. The text demo below also needs Node.js, sharp and a local font.

Save the sample as `demo.py` and run `python tools/run.py demo.py`. Replace the font with one installed on your machine.

```python
import os
import sys

sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import core, text, anim, fx

sc = core.new_scene("demo", frame_start=1, frame_end=30, width=1920, height=1080, fps=30)

core.gradient_layer(
    "bg", (0, 0, 1920, 1080),
    stops=[(0, "#1E1B4B", 1.0), (1, "#0F172A", 1.0)],
    endpoints=(0, 0, 1920, 1080), z=1,
)
title = text.text_layer(
    "title", "BLENDER 2D KITS",
    font="Segoe UI Bold", size_px=96, x=960, y=540,
    color="#F8FAFC", anchor="ink-center", z=10,
    effects=[fx.drop_shadow(dx=0, dy=8, blur=12, color="#00000088")],
)

anim.key_scale(title, 0.92, 0.92, frame=1, anchor=(960, 540), curve="ease-out")
anim.key_scale(title, 1.00, 1.00, frame=18, anchor=(960, 540))
core.key_opacity(title, 0.0, 1, curve="linear")
core.key_opacity(title, 1.0, 12)

core.render(sc, [1, 12, 18], out_dir="out")
core.save("demo.blend")
```

## Recreating a reference shot

1. Before building, run `review.breakdown` for codec-style key-frame detection, 4K tile sheets, computer-vision diagnostics and `hints.txt`. Inspect every mandatory frame and tile at 1:1, record them with `review.mark_viewed`, and pass `breakdown PACKET --check`.
2. Before compositing, run `review.asset_check` on each generated or matted asset.
3. Compare every frame at native resolution with `review.review` and a clean plate per segment. Fix flags or submit documented waivers. Deliver after the gate passes and the visual verdict is complete. Cite measured resolution, frame coverage, gate result and waivers.
4. The gate blocks delivery. `review.review` raises `review.ReviewFailed` on FAIL, INCOMPLETE or ESCALATE (diagnostic callers pass `explore=True`). Deliver only with a `PASS.json` certificate. After 20 minutes of fixes, or two non-improving reviews of the same spot, the gate returns ESCALATE: send `ESCALATION.md` and its key frames to the user and stop.
5. Look before you judge. Answer the gate-chosen subject quiz (count, spikes, regular/symmetric, colours, strokes) for each side. Then run the two-pass blind review: an independent reviewer annotates the images, the main agent challenges the claims with `python -m blender2dkits.review subjects A.png B.png --out DIR`, and the same reviewer re-measures every geometric claim. Only a pass 2 that matches the measurements counts.

[Recreation workflow](docs/recreation-workflow.md) · [Review commands and outputs](docs/reference/inspection/review.md)

## Verification

The original Blender 5.3 baseline covered 62 suites on Windows. On macOS, six suites requiring fonts or private data were skipped. The full regression suite runs in the development repository. See [current implementation status](docs/architecture/CURRENT.md) for the scope of the plugin pilots. [Detailed status and acceptance tables](docs/STATUS.md)

| Fixture | Recorded result |
|---|---|
| Two sequences compared with lossless Remotion renders | Mean pixel errors of 0.66 and 0.24 on a 0–255 scale |
| Gaussian blur calibration | Target σ = 49 px, measured σ = 49.006 px |
| SVG turbulence compared with librsvg | Mean sRGB difference of 0.26–0.34 code levels |
| Six wipes | Pixel difference ≤ 0.62 code levels |

<details>
<summary>Historical 62-suite baseline</summary>

`anim`, `anim_more`, `audio`, `bake`, `bars_color`, `blend_modes`, `blur`, `catalog`, `check`, `clear_keys`, `comp`, `core`, `core_helpers`, `curves`, `dash_morph`, `dissolvefx`, `distortfx`, `easing`, `fx`, `fx_light`, `fx_more`, `genfx`, `glsl`, `gltf`, `gradefx`, `grain`, `groups`, `halftone`, `interop`, `keys_api`, `layer3d`, `lookfx`, `marks`, `mask`, `mask_ops`, `motionfx`, `parallax`, `particles`, `pathops`, `pingpong`, `pixelate`, `platform`, `platform_api`, `plugins`, `readback`, `readback_diff`, `readback_more`, `review`, `sequence`, `shape`, `similarity`, `stretch`, `stretchfx`, `stylefx`, `svg`, `text`, `text2`, `text_glyphs`, `translate`, `translate_data`, `video`, `wipes`

Some checks need optional fonts, reference data or external tools. [Suite requirements](docs/install.md)

</details>

## Architecture & Docs

See [how the runtime fits together](ARCHITECTURE.md) and [which interfaces are available](docs/architecture/CURRENT.md). `catalog.TIERS` groups Python modules by topic. [API reference](docs/API.md) · [Conventions](CONTRACT.md) · [Detailed status](docs/STATUS.md)

Licensed under [GPL-3.0-or-later](LICENSE).

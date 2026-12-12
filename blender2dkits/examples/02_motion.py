"""Step 2: motion. Text, CSS easing, a scale about an anchor, a group with opacity and blur, a two-mask cut-out.

Run (from the repo root):  python tools/run.py examples/02_motion.py
Needs sharp for raster text (see docs/reference/composition/text.md) and an installed font (set FONT below).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender2dkits import anim, core, mask, text

HERE = Path(__file__).resolve().parent
OUT = HERE / "out" / "02"
text.set_raster_dir(OUT / "raster")                    # where the text PNGs go
FONT = "Segoe UI Bold" if os.name == "nt" else "Helvetica.ttc"   # blender2dkits ships no fonts: use one you have

sc = core.new_scene("motion", 1, 30)
core.gradient_layer("bg", (0, 0, 1920, 1080), [(0, "#0b1020", 1), (1, "#1d2a4a", 1)], (0, 0, 0, 1080), z=0)

# A panel that grows from its left edge with an ease-out, then holds.
panel = core.color_layer("panel", (360, 420, 1200, 240), "#f2f4f8", z=1)
anim.key_scale(panel, 0, 1, 1, anchor=(360, 540))
anim.key_scale(panel, 1, 1, 12, curve="ease-out")

# Cut a window out of the panel: rounded rect minus an ellipse (mask modes follow CSS mask-composite).
mask.add_mask(panel, "rect", rect=(360, 420, 1200, 240), radius=24)
mask.add_mask(panel, "ellipse", rect=(1380, 460, 140, 140), mode="subtract")

# Title types on, then the title and a rule fade in as one group with a little blur.
title = text.text_layer("title", "Blender 2D Kits", font=FONT, size_px=96, x=420, y=580, color="#0b1020",
                        z=2, reveal={1: 0, 13: 3, 14: 6, 15: 9, 16: 15})
rule = core.line_layer("rule", (420, 610), (1100, 610), 6, "#36c5f0", z=3)
g = core.group("title_group", [title, rule], blur=1.0)
core.key_opacity(g, 0.0, 1)
core.key_opacity(g, 1.0, 12)

paths = core.render(sc, [1, 6, 12, 16, 30], str(OUT))
core.save(str(OUT / "motion.blend"))                   # open it in Blender to inspect or hand-tune

# Self-check: the panel is hidden at frame 1, half grown at frame 6, the cut-out stays background at frame 30.
fr = {f: core.pixels(p) for f, p in zip([1, 6, 12, 16, 30], paths)}
panel_rgb = (0xF2, 0xF4, 0xF8)
checks = [
    ("frame 1: panel not drawn yet", tuple(fr[1][440, 1500]) != panel_rgb),
    ("frame 30: panel drawn", all(abs(a - b) <= 1 for a, b in zip(fr[30][440, 1300], panel_rgb))),
    ("frame 30: ellipse cut shows background", tuple(fr[30][530, 1450]) != panel_rgb),
    ("frame 6: panel partly grown (right end not reached)", tuple(fr[6][440, 1540]) != panel_rgb),
]
fail = 0
for name, ok in checks:
    fail += not ok
    print(("PASS " if ok else "FAIL ") + name)
sys.exit(1 if fail else 0)

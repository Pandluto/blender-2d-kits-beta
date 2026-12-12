"""Step 1: the smallest useful scene. Two layers, one hard cut, render two frames, check two pixels.

Run (from the repo root):  python tools/run.py examples/01_minimal.py
Run (plain Blender):    blender -b --factory-startup --python-exit-code 1 --python examples/01_minimal.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # the folder that contains blender2dkits/
from blender2dkits import core

OUT = Path(__file__).resolve().parent / "out" / "01"

sc = core.new_scene("minimal", 1, 30)                              # 1920x1080, 30 fps, frames 1..30
core.color_layer("bg", (0, 0, 1920, 1080), "#101418", z=0)         # rect = (x, y, w, h) px, top-left origin
card = core.color_layer("card", (760, 390, 400, 300), "#36c5f0", z=1)
core.key_opacity(card, 0.0, 1)
core.key_opacity(card, 1.0, 10)                                    # keys are hard cuts unless you ask for easing

paths = core.render(sc, [1, 10], str(OUT))                         # -> [out/01/F0001.png, out/01/F0010.png]

# Self-check: output PNG code values equal the CSS colours you wrote.
f1, f10 = core.pixels(paths[0]), core.pixels(paths[1])           # H x W x 3, 0..255, top row first
fail = 0
for name, got, want in [("frame 1 centre = bg", f1[540, 960], (0x10, 0x14, 0x18)),
                        ("frame 10 centre = card", f10[540, 960], (0x36, 0xC5, 0xF0))]:
    ok = all(abs(g - w) <= 1 for g, w in zip(got, want))
    fail += not ok
    print(("PASS " if ok else "FAIL ") + f"{name}: got {tuple(int(v) for v in got)}, want {want}")
sys.exit(1 if fail else 0)

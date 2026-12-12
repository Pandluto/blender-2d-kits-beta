"""Step 3: a virtual camera. Four depth planes, a pan and zoom with easing, one plane keeps its own animation.

Run (from the repo root):  python tools/run.py examples/03_parallax.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender2dkits import anim, core

OUT = Path(__file__).resolve().parent / "out" / "03"

sc = core.new_scene("parallax", 1, 60)
sky = core.color_layer("sky", (0, 0, 1920, 1080), "#20304a", z=0)
hill = core.poly_layer("hill", [(0, 760), (700, 560), (1400, 720), (1920, 600), (2400, 640), (2400, 1080), (0, 1080)], "#2f4a3a", z=1)
hero = core.color_layer("hero", (900, 520, 120, 240), "#f2b84b", z=2)
rock = core.poly_layer("rock", [(80, 1080), (260, 820), (520, 900), (640, 1080)], "#111418", z=3)

anim.key_rotation(hero, 0, 1, anchor=(960, 760))       # the hero sways on its own...
anim.key_rotation(hero, 8, 30, curve="ease-in-out")
anim.key_rotation(hero, 0, 60, curve="ease-in-out")

# ...and the camera moves over everything: factor 0 = fixed, 1 = moves with the scene, >1 = near foreground.
anim.parallax([(sky, 0), (hill, 0.4), (hero, 1), (rock, 1.8)],
              [(1, 0, 0, 1.0, "ease-in-out"), (60, 300, 0, 1.2)])

paths = core.render(sc, [1, 30, 60], str(OUT))

# Self-check against the documented formula: p' = center + s (p - center) - P f, s = 1 + (Z - 1) f.
# Hero's anchor (960, 760) at frame 60: P = 300, Z = 1.2, f = 1 -> x' = 960 + 1.2 * 0 - 300 = 660, y' = 540 + 1.2 * 220 = 804.
f60 = core.pixels(paths[2])
ok = all(abs(a - b) <= 1 for a, b in zip(f60[790, 660], (0xF2, 0xB8, 0x4B)))
print(("PASS " if ok else "FAIL ") + "frame 60: hero moved by the camera to x ~ 660")
sys.exit(0 if ok else 1)

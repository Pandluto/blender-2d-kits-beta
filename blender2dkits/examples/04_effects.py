"""Step 4: the common-effects layer. A radial-gradient backdrop, a card with a CSS drop-shadow, a logo path that draws itself
on, chromatic aberration on a title bar, and film grain over everything. Then self-check a few pixels against formulas.

Run (from the repo root):  python tools/run.py examples/04_effects.py
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender2dkits import core, fx, grain, readback, shape

OUT = Path(__file__).resolve().parent / "out" / "04"
grain.set_cache_dir(str(OUT / "grain"))

sc = core.new_scene("effects", 1, 40, 640, 360)

# 1. Backdrop: CSS radial-gradient(circle closest-side at 50% 50%, #2a3550, #0b0e14).
shape.radial_gradient_layer("bg", (0, 0, 640, 360), [(0.0, "#2a3550", 1.0), (1.0, "#0b0e14", 1.0)],
                            shape="circle", size="closest-side", z=0)

# 2. A card with filter: drop-shadow(0 12px 8px #000000aa). sigma = the blur length (Chromium, see docs/reference/effects_2d/fx.md).
card = core.color_layer("card", (220, 90, 200, 140), "#f2efe6", z=2,
                        effects=[fx.drop_shadow(0, 12, 8, "#000000aa")])

# 3. A stroke that draws on from frame 1 to frame 30, ease-out (curve = easing of the segment starting at that key).
logo = shape.path_layer("logo", "M250 200 C 280 120, 360 120, 390 200", stroke="#e8573c", stroke_width=6,
                        linecap="round", z=3, trim=(0, 0))
shape.key_trim(logo, 0, 0, 1, curve="ease-out")
shape.key_trim(logo, 0, 1, 30)

# 4. A title bar with an RGB split of 3 px (red left, blue right).
core.color_layer("bar", (40, 300, 160, 24), "#ffffff", z=4, effects=[fx.chromatic_aberration(3, 0)])

# 5. Film grain: monochrome feTurbulence, overlay at 10 %, re-seeded every 2 frames.
grain.grain_layer("grain", (0, 0, 640, 360), 0.8, num_octaves=2, type="fractalNoise", monochrome=True, alpha=1.0,
                  z=50, opacity=0.10, blend="overlay", animate=2)

print(readback.describe_text(sc))                       # look before you trust: what is in the scene
paths = core.render(sc, [1, 15, 30], str(OUT))
f1, f15, f30 = (core.pixels(p).astype(int) for p in paths)

fail = 0
def check(name, ok, detail):
    global fail
    fail += not ok
    print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")

# Grain at 10 % overlay moves a pixel by at most ~13 code values, so the checks use that tolerance or compare frames.
card_px = f30[160, 320]
check("card interior is the card colour", all(abs(c - w) <= 14 for c, w in zip(card_px, (0xF2, 0xEF, 0xE6))), tuple(card_px))
# Backdrop by formula: closest-side circle at the centre = radius 180, linear from #2a3550 to #0b0e14.
def backdrop(y, x):
    t = min(1.0, math.hypot(x + 0.5 - 320, y + 0.5 - 180) / 180)
    return sum((1 - t) * a + t * b for a, b in zip((0x2A, 0x35, 0x50), (0x0B, 0x0E, 0x14)))
below, want = f30[236, 320].sum(), backdrop(236, 320)    # 6 px under the card: inside the shadow
check("shadow darkens below the card", below < 0.6 * want, f"under card {below} vs bare backdrop {want:.0f}")
# Draw-on: the stroke's middle (the curve's top, about y = 140, over the card) appears between frame 1 and frame 30.
mid1, mid30 = f1[140, 320], f30[140, 320]
check("stroke middle absent at frame 1 (card shows)", mid1[1] > 200, tuple(mid1))
check("stroke middle drawn at frame 30", mid30[0] > 180 and mid30[2] < 120, tuple(mid30))
# RGB split: at the bar's left edge, x = 38 has red only (red moved 3 px left), x = 201 has blue only.
l, r = f30[312, 38], f30[312, 201]
check("aberration: red fringe on the left", l[0] > 180 and l[2] < 90, tuple(l))
check("aberration: blue fringe on the right", r[2] > 180 and r[0] < 90, tuple(r))
# Grain changes every 2 frames. At 10 % overlay on a near-white card a pixel moves by only 1-2 code values (overlay barely
# changes light colours), so test how many pixels changed between frames 1 and 15 (the scene is otherwise identical there).
d = abs(f1[100:220, 225:245] - f15[100:220, 225:245]).max(axis=2)
check("grain re-seeds over time", (d > 0).mean() > 0.2, f"{(d > 0).mean():.0%} of card pixels changed, max {d.max()}")
sys.exit(1 if fail else 0)

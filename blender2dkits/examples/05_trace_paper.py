# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 5: optical translucent tracing paper (`tracefx`) holographic telemetry HUD showcase.

Demonstrates multi-depth typography (`under_content` blurred numerals, mid-depth `ghost_content` echo, mottled
vellum veil via `holographic_hud`, capillary-bled surface typography & `layout` instruments, terracotta callouts, and
backlit `screen`-blended glowing seals), plus `ink_extract(mode='line_valley')` and `homogenize('high_contrast')`.

Run (from the repo root):  python tools/run.py examples/05_trace_paper.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender2dkits import check, comp, core, fx, layout, readback, shape, text, tracefx  # noqa: E402

OUT = Path(__file__).resolve().parent / 'out' / '05'
OUT.mkdir(parents=True, exist_ok=True)


def _atmospheric_plate(w=1280, h=720):
    """Muted slate-teal and warm peach tonal backdrop emulating studio photography beneath vellum."""
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    u, v = xx / w, yy / h
    # Base slate-sage gradient
    base_r = 0.25 + 0.14 * u + 0.08 * (1.0 - v)
    base_g = 0.30 + 0.11 * u + 0.06 * v
    base_b = 0.31 + 0.08 * (1.0 - u)
    # Soft warm silhouette highlight on the right side
    dx, dy = (u - 0.66) / 0.22, (v - 0.56) / 0.44
    fig = np.exp(-0.5 * (dx * dx + dy * dy))
    head = np.exp(-0.5 * (((u - 0.64) / 0.11) ** 2 + ((v - 0.28) / 0.16) ** 2))
    warm = np.clip(0.85 * fig + 0.70 * head, 0.0, 1.0)
    r = np.clip(base_r * (1.0 - 0.65 * warm) + 0.78 * warm, 0.0, 1.0)
    g = np.clip(base_g * (1.0 - 0.65 * warm) + 0.63 * warm, 0.0, 1.0)
    b = np.clip(base_b * (1.0 - 0.65 * warm) + 0.54 * warm, 0.0, 1.0)
    return np.stack([r, g, b], axis=-1)


def _uneven_scan(w=300, h=220):
    yy, xx = np.mgrid[:h, :w]
    paper = np.clip(0.92 - 0.34 * (xx / w), 0.50, 0.96).astype(np.float32)
    arr = np.repeat(paper[..., None], 3, axis=2)
    r1 = np.abs(np.hypot(xx - 150.0, yy - 110.0) - 62.0)
    r2 = np.abs(np.hypot(xx - 150.0, yy - 110.0) - 28.0)
    diag = np.abs((yy - 110.0) - 0.5 * (xx - 150.0))
    arr[(r1 < 3.2) | (r2 < 2.2) | (diag < 2.5)] = 0.12
    return arr


sc = core.new_scene('trace_paper_hud', 1, 30, 1280, 720)
sc.render.compositor_device = 'CPU'
sc.render.image_settings.color_mode = 'RGBA'

core.image_layer('photo_plate', rect=(0, 0, 1280, 720), z=0, array=_atmospheric_plate())
core.image_layer('scan_diagram', rect=(820, 75, 320, 235), z=2, array=_uneven_scan(),
                 effects=[fx.ink_extract(mode='line_valley', ink_color='#272b28', scale=1.0)])

font_path = text.any_font()
use_raster = font_path is not None and not text.missing_requirements([font_path], raster=True)
engine = 'raster' if use_raster else 'native'
font_arg = font_path if font_path is not None else 'Bfont'

# Depth 1: Giant background numerals & secondary display title seen through vellum
u_num = text.text_layer('u_num', '(42)', font=font_arg, size_px=310, x=360, y=385,
                        color='#ffffff', engine=engine, z=5)
u_sub = text.text_layer('u_sub', 'LAYER DEPTH', font=font_arg, size_px=130, x=190, y=585,
                        color='#ffffff', engine=engine, z=5)

# Depth 2: Mid-depth ink echo slightly shifted
g_echo = text.text_layer('g_echo', 'OPTICAL ENGINE', font=font_arg, size_px=54, x=150, y=148,
                         color='#ffffff', engine=engine, z=10)
g_cross = layout.grid_layer('g_cross', (110, 120, 1060, 480), cols=6, rows=3, style='crosshairs',
                            color='#ffffff', line_width=2.0, cross_size=16.0, z=10)

# Depth 3-5: Surface charcoal ink + terracotta accent callouts + backlit glowing HUD seals
s_tag = text.text_layer('s_tag', '>VELLUM__TELEMETRY<', font=font_arg, size_px=22, x=135, y=88,
                        color='#ffffff', engine=engine, z=15)
s_hero = text.text_layer('s_hero', 'Trace-Paper', font=font_arg, size_px=108, x=135, y=388,
                         color='#ffffff', engine=engine, z=15)
s_meta = text.text_layer('s_meta', '[OPTICAL+SHADER]\nVELLUM TELEMETRY HUD', font=font_arg, size_px=24,
                         x=140, y=452, color='#ffffff', engine=engine, z=15)
s_ret1 = layout.frame_layer('s_ret1', (138, 165, 114, 114), stroke='#ffffff', line_width=2.0, z=15)
s_ring1 = core.ring_layer('s_ring1', 195, 222, 46, 2.0, '#ffffff', z=15)
s_ring2 = core.ring_layer('s_ring2', 325, 222, 46, 2.0, '#ffffff', z=15)
s_dots = layout.grid_layer('s_dots', (410, 178, 180, 90), cols=5, rows=3, style='dots',
                           color='#ffffff', dot_radius=5.0, z=15)
s_code = layout.barcode_layer('s_code', (140, 565, 340, 26), count=44, color='#ffffff', seed=9, z=15)
s_rule = layout.ruler_layer('s_rule', (140, 610), (760, 610), major_step=120.0, minor_div=4,
                            color='#ffffff', line_width=1.8, major_len=12.0, minor_len=6.0, z=15)

# Terracotta accent spec box & stepped connector lines
a_box = layout.frame_layer('a_box', (815, 250, 320, 165), stroke='#ffffff', line_width=2.8, corner_radius=6.0, z=15)
a_txt = text.text_layer('a_txt', '3000PX\n1280PX\n720PX', font=font_arg, size_px=24, x=838, y=300,
                        color='#ffffff', engine=engine, z=15)
a_spec = text.text_layer('a_spec', '08 PRESETS\n06 EFFECTS\n03 DEPTH PLANES', font=font_arg, size_px=22,
                         x=515, y=455, color='#ffffff', engine=engine, z=15)
a_lead = shape.path_layer('a_lead', 'M 710 448 L 930 448 L 930 390 M 740 476 L 965 476 L 965 390',
                          stroke='#ffffff', stroke_width=2.5, linecap='round', linejoin='round', z=15)

# Backlit glowing HUD reticles & seals
gl_c1 = core.ring_layer('gl_c1', 960, 540, 62, 3.0, '#ffffff', z=15)
gl_c2 = core.ring_layer('gl_c2', 1105, 540, 62, 3.0, '#ffffff', z=15)
gl_lbl = text.text_layer('gl_lbl', 'OPTICAL LOCK 04', font=font_arg, size_px=20, x=890, y=640,
                         color='#ffffff', engine=engine, z=15)

hud = tracefx.holographic_hud(
    name='hud_sheet',
    z=20,
    bounds=(60, 35, 1160, 650),
    angle=-0.8,
    corner_radius=8.0,
    under_content=[u_num, u_sub],
    ghost_content=[g_echo, g_cross],
    ink_content=[s_tag, s_hero, s_meta, s_ret1, s_ring1, s_ring2, s_dots, s_code, s_rule],
    accent_content=[a_box, a_txt, a_spec, a_lead],
    glow_content=[gl_c1, gl_c2, gl_lbl],
    preset='holographic_hud',
    under_opacity=0.55,
    ghost_blur=2.4,
    paper_edge=dict(roughness=2.5, rim_strength=0.25, shadow_opacity=0.24, shadow_blur=10.0),
    scale='auto',
)
hud.paper.key('diffusion', 6.0, 1, curve='ease-out')
hud.paper.key('diffusion', 14.0, 30)

comp.adjustment_layer('homogenize_top', z=80, effects=[fx.homogenize(variant='high_contrast', vignette=0.14)])

print(readback.describe_text(sc))
paths = core.render(sc, [1, 15, 30], str(OUT))
f1, f15, f30 = (core.pixels(p) for p in paths)

r = check.Report('05_trace_paper', json=str(OUT / 'report.json'))
# Mottled vellum background over dark photo area keeps warm luminous haze (125..195, not crushed < 110)
veil_dark = f30[80:160, 120:240]
r.expect('mottled vellum veil stays luminous over dark backdrop',
         125.0 <= float(veil_dark.mean()) <= 195.0 and float(veil_dark.std()) > 3.0,
         got=(round(float(veil_dark.mean()), 1), round(float(veil_dark.std()), 2)), want='mean in 125..195, std > 3')
# Terracotta accent box visible in warm burnt orange
acc_px = f30[250:254, 860:940].mean(axis=(0, 1))
r.expect('terracotta accent rule shows warm rust ink', acc_px[0] > acc_px[2] + 25.0,
         got=tuple(round(float(c), 1) for c in acc_px), want='R > B + 25')
# No clipped pure-white blowout on vellum or glowing seals
r.expect('vellum highlights capped cleanly without clipping',
         int(veil_dark.max()) <= 220 and int(f30[60:660, 90:1190].max()) < 255,
         got=(int(veil_dark.max()), int(f30[60:660, 90:1190].max())), want='veil <= 220, peak < 255')
# Animated diffusion between frame 1 and frame 30
d_anim = float(np.abs(f1[250:420, 360:580].astype(float) - f30[250:420, 360:580].astype(float)).mean())
r.expect('animated diffusion changes blur of (42) under sheet', d_anim > 0.35,
         got=round(d_anim, 3), want='> 0.35')
r.exit()

# SPDX-License-Identifier: GPL-3.0-or-later
"""第 7 步：搭积木。一个前景元素组，由六个领域的手法拼成；进场、停留、出场三段都有动画。

  零件（每个来自不同模块，颜色全从背景的蓝天色板推出）
    硫酸纸 tracefx       fx.trace_paper 的一张半透明纸（盖住下面的网格，让它在纸里变糊）；fx.ink_bleed 的晕墨（挂在描边和字上）
    测绘分析 analytical_grid  底下的正交网格；HUD 的刻度环、轨道和节点引线、读数
    印刷网点 inspection_boxes 星身是 look_halftone_45deg 算出来的网点，一条亮带扫过去
    工业切片 industrial_slice draw_code_marquee_bars 的代码跑马灯边栏
    故障 distortfx        fx.scan_jitter，只在进场和出场几帧开
    划像与溶解 wipes / dissolvefx / mask   网格、边栏、字、HUD 的出入场；星的溶解退场；字的蒙版擦出
    还有：shape 的描边画出（trim）、fx.invert + fx.duotone 的反相闪帧（只在出场前 2 帧）

  三段动画
    进场  曲线驱动（ease-out-expo / pop），六个零件错开 4-6 帧，每个用不同的出场方式（擦出、画出、蒙版、故障……）
    停留  78 帧（1.3 秒），六件事同时在动，节奏不同：网点亮带扫过星、刻度环转、轨道节点绕行、读数跳字、
          跑马灯滚动、晕墨慢慢洇开；纸的纤维也在缓慢变化
    出场  先反相闪 2 帧，再各走各的退场（溶解、径向擦除、百叶窗、块溶解、光圈），曲线是 ease-in 一族

Run (from the repo root):  python tools/run.py examples/07_compose_element.py
1920x1080, 60 fps, 186 帧。要快速看几帧：设环境变量 COMPOSE_QUICK=1（只渲自检用到的帧）。
需要 sharp 做贴图文字（见 docs/reference/composition/text.md）和 Barlow 字体（找不到时退回机器上的任意字体）。
"""
import colorsys
import math
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # 含 blender2dkits/ 的那个文件夹
import blender2dkits  # noqa: E402
from blender2dkits import anim, check, comp, core, curves, dissolvefx, fx, mask, sequence, shape, text  # noqa: E402
from blender2dkits.kits import analytical_grid as ag  # noqa: E402
from blender2dkits.kits import industrial_slice as isl  # noqa: E402
from blender2dkits.kits import inspection_boxes as ib  # noqa: E402
from blender2dkits.kits._mono_font import draw_text_mono  # noqa: E402

print('blender2dkits from', blender2dkits.__file__)
HERE = Path(__file__).resolve().parent
OUT = HERE / 'out' / '07_compose'
for sub in ('hud', 'dots', 'bar'):
    (OUT / sub).mkdir(parents=True, exist_ok=True)
text.set_raster_dir(OUT / 'raster')

W, H, FPS, LAST = 1920, 1080, 60, 186


def hex_rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def hsv_hex(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return '#%02x%02x%02x' % (round(r * 255), round(g * 255), round(b * 255))


# ---------------------------------------------------------------- 色板：只有背景是「给定」的，其余全从它推出来
BG_TOP, BG_BOT = '#4f9ee3', '#d6ecfb'
_h, _s, _v = colorsys.rgb_to_hsv(*[c / 255 for c in hex_rgb(BG_TOP)])
INK = hsv_hex(_h, _s + 0.20, _v * 0.38)      # 同一色相压到深海军蓝：星、字、HUD 线、网点
MID = hsv_hex(_h, _s + 0.05, _v * 0.62)      # 中蓝：轨道环、网格主线
PALE = hsv_hex(_h, 0.10, 1.0)                # 同一色相拉到近白：星心、亮带、纸的底色
INK_RGB, MID_RGB, PALE_RGB = hex_rgb(INK), hex_rgb(MID), hex_rgb(PALE)


def duotone_pair(ink, pale):
    """fx.duotone 按亮度在 dark / light 之间取色。反相闪时 INK 变亮、PALE 变暗，直接用 (INK, PALE) 会让平时的画面也偏色：
    这里解出一对 dark / light，使亮度等于 INK 的像素仍是 INK、等于 PALE 的仍是 PALE，闪的时候两色对调，颜色不离开色板。"""
    lum = lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]   # noqa: E731
    ti, tp = lum(ink), lum(pale)
    delta = [(p - i) / (tp - ti) for i, p in zip(ink, pale)]
    dark = [i - ti * d for i, d in zip(ink, delta)]
    return tuple(max(0.0, min(1.0, v)) for v in dark) + (1.0,), tuple(max(0.0, min(1.0, d + v)) for d, v in zip(dark, delta)) + (1.0,)


DUO_DARK, DUO_LIGHT = duotone_pair([c / 255 for c in INK_RGB], [c / 255 for c in PALE_RGB])
print('palette', dict(bg_top=BG_TOP, bg_bot=BG_BOT, ink=INK, mid=MID, pale=PALE))

sc = core.new_scene('compose_element', 1, LAST, W, H, FPS)
sc.render.image_settings.color_mode = 'RGB'

# ---------------------------------------------------------------- 版面
SHEET = (330, 150, 1500, 760)                 # 硫酸纸：x, y, w, h
C = (1250, 500)                               # 星心
R = 240                                       # 星的半径

# ---------------------------------------------------------------- 时间表（60 fps）。停留：F_LAND 之后到 F_LEAVE，共 78 帧
F_GRID, F_PAPER, F_STAR, F_HUD, F_LABEL, F_BAR = 4, 8, 14, 20, 26, 34
F_LAND = 62                                   # 最后一个元素落定
F_FLASH = 140                                 # 出场前反相闪 2 帧：140、141
F_LEAVE = 142                                 # 各元素开始各自的退场
F_END = 176                                   # 全部退完
HOLD = (F_LAND, F_FLASH)                      # 停留段
GLITCH_IN = (F_HUD, F_HUD + 16)               # HUD 进场故障的帧范围
GLITCH_OUT = (F_FLASH, F_FLASH + 14)          # HUD 出场故障

# ---------------------------------------------------------------- 背景：晴空渐变 + 左上一点亮
core.gradient_layer('bg', (0, 0, W, H), [(0, BG_TOP, 1), (1, BG_BOT, 1)], (0, 0, 0, H), z=0)
shape.radial_gradient_layer('bg_sun', (0, 0, W, H), [(0, PALE, 0.55), (1, PALE, 0.0)], shape='circle',
                            size=820, center=(460, 190), z=1)


def ioh(h, param, frames, values, curve_names=('ease-out-expo', 'drift', 'ease-in-cubic')):
    """给一个效果参数写「进场 / 停留 / 出场」三段曲线（和 anim.in_hold_out 同一个写法，目标是 fx 句柄）。"""
    h.ease(param, list(zip(frames, values)), list(curve_names))


# ================================================================ 1 网格（测绘分析 analytical_grid）：垫在纸下面
GRID_RECT = (260, 90, 1660, 880)


def grid_rgba():
    def draw(c):
        ag.render_ortho_local_grid(c, (0, 0, GRID_RECT[2] - 1, GRID_RECT[3] - 1), cell=56, major_every=4,
                                   minor_color=INK_RGB, major_color=INK_RGB, frame_color=INK_RGB,
                                   minor_width=1, major_width=1, frame_width=1, alpha=0.30)
    return ag.draw_on_transparent(draw, (GRID_RECT[2], GRID_RECT[3]))


grid = core.image_layer('grid', array=grid_rgba(), rect=GRID_RECT, z=5, effects=[
    fx.linear_wipe(100, angle=270, feather=140),          # 借 wipes：进场从左往右擦出来
    fx.iris_wipe(0, center=(SHEET[0] + SHEET[2] // 2, SHEET[1] + SHEET[3] // 2), feather=80, points=6),   # 借 wipes：出场光圈合上
])

# ================================================================ 2 硫酸纸（tracefx）：一张盖在网格上的半透明纸
paper_fx = fx.trace_paper(preset='airy_veil', box=SHEET, angle=6.0, corner_radius=14.0, diffusion=0.0, paper_opacity=0.0,
                          paper_color=PALE, fiber_strength=0.55, fiber_scale=22.0, absorption=0.10,
                          edge_roughness=2.5, rim_width=2.0, rim_strength=0.55, shadow_opacity=0.14, shadow_blur=16.0,
                          shadow_dx=6.0, shadow_dy=12.0)
paper = comp.adjustment_layer('paper', z=15, effects=[paper_fx], opacity=0.999)

# ================================================================ 3 星：网点身 + 晕墨描边 + 反向小星 + 光心（成组，一起转、一起缩）
def star_pts(cx, cy, r, waist=0.13, rot=0.0, n=48):
    """四角星的一圈点（四段二次曲线）；rot 是度。供描边路径和网点遮罩共用，保证两者重合。"""
    k = r * waist
    q = [((cx, cy - r), (cx + k, cy - k), (cx + r, cy)), ((cx + r, cy), (cx + k, cy + k), (cx, cy + r)),
         ((cx, cy + r), (cx - k, cy + k), (cx - r, cy)), ((cx - r, cy), (cx - k, cy - k), (cx, cy - r))]
    pts = []
    for p0, p1, p2 in q:
        for t in np.linspace(0, 1, n, endpoint=False):
            pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                        (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
    pts = np.array(pts, np.float64)
    if rot:
        a = math.radians(rot)
        d = pts - (cx, cy)
        pts = np.stack([cx + d[:, 0] * math.cos(a) - d[:, 1] * math.sin(a), cy + d[:, 0] * math.sin(a) + d[:, 1] * math.cos(a)], 1)
    return pts


def star_path(cx, cy, r, waist=0.13):
    k = r * waist
    return (f'M {cx} {cy - r} Q {cx + k} {cy - k} {cx + r} {cy} Q {cx + k} {cy + k} {cx} {cy + r} '
            f'Q {cx - k} {cy + k} {cx - r} {cy} Q {cx - k} {cy - k} {cx} {cy - r} Z')     # 旋转用图层的枢轴做，路径本身不旋转


# 网点身的有符号距离（正数在星里面），一次算好，每帧只换亮带和出现进度
DOTS = 600
DOTS_RECT = (C[0] - DOTS // 2, C[1] - DOTS // 2, DOTS, DOTS)


def star_sdf():
    pts = star_pts(DOTS // 2, DOTS // 2, R)
    yy, xx = np.mgrid[:DOTS, :DOTS].astype(np.float64)
    inside = np.zeros((DOTS, DOTS), bool)
    dmin = np.full((DOTS, DOTS), 1e9)
    for a, b in zip(pts, np.roll(pts, -1, 0)):
        ex, ey = b - a
        t = np.clip(((xx - a[0]) * ex + (yy - a[1]) * ey) / (ex * ex + ey * ey + 1e-9), 0, 1)
        dmin = np.minimum(dmin, np.hypot(xx - a[0] - t * ex, yy - a[1] - t * ey))
        cross = ((a[1] > yy) != (b[1] > yy)) & (xx < a[0] + (yy - a[1]) * ex / (ey if ey else 1e-9))
        inside ^= cross
    return np.where(inside, dmin, -dmin).astype(np.float32)


SDF = star_sdf()
_yy, _xx = np.mgrid[:DOTS, :DOTS].astype(np.float32)
RAD = np.hypot(_xx - DOTS / 2, _yy - DOTS / 2)
BAND_DIR = math.radians(-35)                  # 亮带的方向
BAND_U = (_xx - DOTS / 2) * math.cos(BAND_DIR) + (_yy - DOTS / 2) * math.sin(BAND_DIR)
BAND_PERIOD = 52                              # 亮带扫一遍的帧数


def dots_rgba(f):
    """一帧星身：look_halftone_45deg 算网点（印刷手法的零件），INK 的大点，亮带经过处里面冒出 PALE 的小点。"""
    rev = float(curves.remap(f, F_STAR + 2, F_STAR + 34, 'ease-out-expo'))             # 网点从星心向外长出来，过曲线
    edge = np.clip((SDF + 2.0) / 12.0, 0, 1)                                           # 贴着轮廓的点变小
    base = (0.18 + 0.50 * np.clip(1 - RAD / R, 0, 1) ** 0.9) * edge
    grow = np.clip((rev * 1.25 * R - RAD) / 60.0, 0, 1)                                # 出现进度：半径圈
    amp = float(np.clip((f - (F_STAR + 26)) / 12.0, 0, 1)) * (1.0 - float(np.clip((f - F_FLASH) / 6.0, 0, 1)))
    ph = ((f - F_STAR - 26) % BAND_PERIOD) / BAND_PERIOD
    centre = (ph * 2.1 - 1.05) * R                                                      # 亮带中心：线性匀速扫过星
    band = np.exp(-((BAND_U - centre) / 52.0) ** 2) * amp * edge
    ink = np.clip(base * grow + 0.55 * band, 0, 1)
    lit = np.clip(band * 1.1, 0, 1)

    def cov(tone, dot_scale):
        beauty = np.repeat((1.0 - tone)[..., None].astype(np.float32), 3, axis=2)
        out = ib.look_halftone_45deg(beauty, cell=9.0, paper_color=(1, 1, 1), ink_color=(0, 0, 0), dot_scale=dot_scale)
        return 1.0 - out[..., 0]

    a = cov(ink, 1.15)
    b = np.clip(cov(lit, 0.34) / np.maximum(a, 1e-3), 0, 1) * (a > 0.02)
    rgb = np.array(INK_RGB, np.float32) * (1 - b[..., None]) + np.array(PALE_RGB, np.float32) * b[..., None]
    return np.dstack([rgb, a * 255.0]).clip(0, 255).round().astype(np.uint8)


# 星描边：shape.path_layer，只描边不填色；晕墨挂在它上面（细线条上，纤维毛边和洇开才读得出来）
star_line = shape.path_layer('star_line', star_path(*C, R), stroke=INK, stroke_width=7, linejoin='miter', z=22, trim=(0.0, 0.0),
                             effects=[fx.ink_bleed(bleed_radius=8.0, bleed_spread=4.0, bleed_opacity=0.85, wicking=6.0,
                                                   fiber_scale=8.0, edge_pooling=0.9, fiber_breakup=0.15, ink_blur=1.2,
                                                   pool_depth=0.6)])
star_echo = shape.path_layer('star_echo', star_path(*C, R * 0.60), stroke=PALE, stroke_width=4, linejoin='miter', z=23,
                             trim=(0.0, 0.0))
star_core = shape.radial_gradient_layer('star_core', (C[0] - 130, C[1] - 130, 260, 260),
                                        [(0, PALE, 1.0), (0.25, PALE, 0.85), (1, PALE, 0.0)], shape='circle', size=1,
                                        center=C, z=24)
# 先把网点帧写成编号 PNG，再当序列图层
quick = bool(os.environ.get('COMPOSE_QUICK'))

# ---- 要渲的帧（先定下来，序列只生成这些帧）
HOLD_SAMPLES = list(range(66, 138, 10))
CHECK = sorted(set([1, 6, 14, F_LABEL + 6, 20, 26, 32, 40, 50, F_LAND, 100, 101, 112, F_FLASH - 1, F_FLASH, F_FLASH + 1, F_FLASH + 2,
                    150, 158, 166, 174, LAST] + HOLD_SAMPLES + [h + 1 for h in HOLD_SAMPLES]))
frames = CHECK if quick else list(range(1, LAST + 1))
need = set(frames)

for f in range(F_STAR, F_END + 1):
    if f in need:
        core.write_png(OUT / 'dots' / f'dots_{f:03d}.png', dots_rgba(f))
dots = sequence.sequence_layer('star_dots', {f: str(OUT / 'dots' / f'dots_{f:03d}.png') for f in range(F_STAR, F_END + 1) if f in need},
                               DOTS_RECT, z=20) if need else None

star = core.group('star', [dots, star_line, star_echo, star_core], z=20)

# ================================================================ 4 HUD（测绘分析）：刻度环、轨道节点、引线、读数。numpy 画、2 倍超采样、做成序列图层
HUD_RECT = (C[0] - 420, C[1] - 380, 840, 760)
HC = (420, 380)
K = 2


def hud_draw(c, rev, f):
    k = K
    cx, cy = HC[0] * k, HC[1] * k
    a1 = float(min(1.0, rev * 2.0))
    spin = 0.0215 * f                                                  # 刻度环转速：弧度 / 帧
    ag.draw_circle_outline(c, cx, cy, 318 * k, INK_RGB, width=3, steps=360, alpha=a1)
    for i in range(72):                                                # 一圈刻度（每三根一根长的），整体在转
        a = i * math.tau / 72 + spin
        ln = (24 if i % 3 == 0 else 11) * k * rev
        ca, sa = math.cos(a), math.sin(a)
        ag.draw_line_aa(c, (cx + 318 * k * ca, cy + 318 * k * sa), (cx + (318 * k - ln) * ca, cy + (318 * k - ln) * sa),
                        INK_RGB, width=3 if i % 3 == 0 else 1, alpha=a1)
    for a in (0, 90, 180, 270):                                        # 四个固定的十字标记，不转，当参照
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        ag.draw_line_aa(c, (cx + 330 * k * ca, cy + 330 * k * sa), (cx + (330 + 30 * rev) * k * ca, cy + (330 + 30 * rev) * k * sa),
                        INK_RGB, width=3, alpha=a1)
    ag.draw_tilted_orbit_ring(c, (cx, cy), 372 * k, 112 * k, -26, MID_RGB, width=3, alpha=a1)   # 倾斜轨道环
    th = 0.040 * f + 1.0                                               # 轨道上的节点：绕行
    ex, ey = 372 * math.cos(th), 112 * math.sin(th)
    ra = math.radians(-26)
    nx, ny = cx + (ex * math.cos(ra) - ey * math.sin(ra)) * k, cy + (ex * math.sin(ra) + ey * math.cos(ra)) * k
    if rev > 0.3:
        ag.draw_filled_disc(c, nx, ny, 10 * k * rev, INK_RGB)
        ag.draw_circle_outline(c, nx, ny, 19 * k * rev, INK_RGB, width=3)
    # 引线 + 编号（draw_fui_node_callouts 借来的）
    ring = (cx + 318 * k * math.cos(math.radians(-48)), cy + 318 * k * math.sin(math.radians(-48)))
    ag.draw_fui_node_callouts(c, None, [ring, (ring[0] + 70 * k, ring[1] - 60 * k)], [(0, 1)], reveal=rev,
                              codes=[('N07.A', (ring[0] + 84 * k, ring[1] - 76 * k), 3 * k)] if rev > 0.7 else [],
                              node_size=11 * k, line_color=INK_RGB, node_color=PALE_RGB, code_color=INK_RGB, line_width=3)
    if rev > 0.6:                                                      # 读数：每 2 帧换一次
        n = f // 2
        lines = f'AZ {42.7 + 0.37 * n:05.1f}\nEL {17.3 + 0.21 * n:+05.1f}\nKP {5.33 + 0.07 * n:05.2f}'
        draw_text_mono(c, cx + 236 * k, cy + 218 * k, lines, INK_RGB, scale=3 * k, line_gap=3)


def hud_rgba(f):
    rev = float(curves.remap(f, F_HUD, F_HUD + 36, 'ease-out-expo'))
    big = ag.draw_on_transparent(hud_draw, (HUD_RECT[2] * K, HUD_RECT[3] * K), rev, f)
    small = ag.downsample_box(big, K)
    return np.rint(small * 255).astype(np.uint8)


for f in range(F_HUD, F_END + 1):
    if f in need:
        core.write_png(OUT / 'hud' / f'hud_{f:03d}.png', hud_rgba(f))
hud = sequence.sequence_layer('hud', {f: str(OUT / 'hud' / f'hud_{f:03d}.png') for f in range(F_HUD, F_END + 1) if f in need},
                              HUD_RECT, z=30, effects=[
    fx.scan_jitter(amount=18.0, band_height=5.0, density=0.5, chromatic=0.0, seed=3, mix=0.0),   # 借 distortfx：只在进场和出场开
    fx.invert(0.0), fx.duotone(DUO_DARK, DUO_LIGHT),
    fx.radial_wipe(0, start_angle=0, center=C, wipe='clockwise', feather=40),                    # 借 wipes：出场顺时针扫掉
])

# ================================================================ 5 标签（字）：蒙版擦出进场，晕墨洇开，百叶窗退场
def pick_font(*names):
    for f in names:
        if not text.missing_requirements([f]):
            return f
    return text.any_font()


FONT = pick_font('Barlow SemiBold', 'Barlow', 'Inter Bold')
MONO = pick_font('IBM Plex Mono', 'Barlow')
LAB_X, LAB_Y = 410, 470
INKFX = dict(bleed_radius=8.0, bleed_spread=4.0, bleed_opacity=0.85, wicking=6.0, fiber_scale=8.0, edge_pooling=0.9,
             fiber_breakup=0.15, ink_blur=1.2, pool_depth=0.6)
lab1 = text.text_layer('label_a', 'NORTH', font=FONT, size_px=132, x=LAB_X, y=LAB_Y, color=INK, tracking=6, z=35,
                       effects=[fx.ink_bleed(**INKFX), fx.venetian_blinds(0, direction=0, width=26, feather=3), fx.invert(0.0),
                                                               fx.duotone(DUO_DARK, DUO_LIGHT)])
lab2 = text.text_layer('label_b', 'LIGHT', font=FONT, size_px=132, x=LAB_X, y=LAB_Y + 130, color=INK, tracking=6, z=35,
                       effects=[fx.ink_bleed(**INKFX), fx.venetian_blinds(0, direction=0, width=26, feather=3), fx.invert(0.0),
                                                               fx.duotone(DUO_DARK, DUO_LIGHT)])
lab3 = text.text_layer('label_c', 'AURORA INDEX / 07', font=MONO, size_px=30, x=LAB_X + 4, y=LAB_Y + 200, color=INK, tracking=2,
                       z=35, effects=[fx.ink_bleed(**{**INKFX, 'bleed_radius': 5.0, 'wicking': 3.0}),
                                      fx.venetian_blinds(0, direction=0, width=26, feather=3), fx.invert(0.0),
                                                               fx.duotone(DUO_DARK, DUO_LIGHT)])
labels = [lab1, lab2, lab3]
# 借 mask：一条随时间右移的矩形蒙版把字擦出来（着色器里算，不占合成器）
lab_masks = [mask.add_mask(L, 'rect', rect=(LAB_X - 60, LAB_Y - 160, 640, 420), feather=60, offset=(-760, 0)) for L in labels]

# ================================================================ 6 代码跑马灯（工业切片）：边栏在纸的下沿滚动，块溶解退场
BAR_H = 34
BAR_VIS = (SHEET[0] + 60, SHEET[1] + SHEET[3] - 74, SHEET[2] - 120, BAR_H)      # 看得见的那一条
# draw_code_marquee_bars 把条高限制在画布高的 1/4 以内，所以画布要给 4 倍条高，条贴在画布底边
BAR_RECT = (BAR_VIS[0], BAR_VIS[1] + BAR_H - 4 * BAR_H - 2, BAR_VIS[2], 4 * BAR_H + 2)
BAR_TEXT = ' NORTH LIGHT / 07 / AURORA INDEX / AZ 042.7 / EL +17.3 / KP 05.33 / '
for f in range(F_BAR, F_END + 1):
    if f in need:
        core.write_png(OUT / 'bar' / f'bar_{f:03d}.png', isl.draw_code_marquee_bars(
            np.zeros((BAR_RECT[3], BAR_RECT[2], 3), np.uint8), BAR_TEXT, bar_h=BAR_H, scroll_px=int(f * 3.4), scale=3,
            bar_color=INK, text_color=PALE, opacity=0.92, position='bottom', rule_color=PALE, output='layer'))
bar = sequence.sequence_layer('bar', {f: str(OUT / 'bar' / f'bar_{f:03d}.png') for f in range(F_BAR, F_END + 1) if f in need},
                              BAR_RECT, z=36, effects=[
    fx.linear_wipe(100, angle=270, feather=60),                              # 借 wipes：进场从左往右擦出来
    fx.block_dissolve(0, block_width=26, block_height=34, feather=0, seed=5),   # 借 wipes：出场碎成块
])

# ================================================================ 运动：每个元素的进场、停留、出场，全部走曲线
EXPO, DRIFT, INC = 'ease-out-expo', 'drift', 'ease-in-cubic'


def fr(start, land, leave, end):
    return (start, land, leave, end)


# ---- 网格：进场线性擦除，出场光圈合拢
g_wipe, g_iris = fx.of(grid)
ioh(g_wipe, 'completion', fr(F_GRID, F_GRID + 32, F_LEAVE + 8, F_LEAVE + 8 + 24), (100.0, 0.0, 0.0, 0.0))
g_iris.ease('completion', [(F_LEAVE + 8, 0.0), (F_END, 100.0)], 'ease-in-quint')

# ---- 纸：整张纸摆着落下（angle 过 pop 的冲过效果），模糊度和不透明度同时升；停留里纤维在变（evolution），慢慢变厚；出场淡掉
paper_h = next(h for h in fx.of(paper) if h.id == paper_fx.id)
ioh(paper_h, 'angle', fr(F_PAPER, F_PAPER + 40, F_LEAVE, F_END), (6.0, -1.6, -0.6, 3.0), (EXPO, DRIFT, INC))
ioh(paper_h, 'diffusion', fr(F_PAPER, F_PAPER + 40, F_LEAVE, F_END), (0.0, 9.0, 15.0, 0.0), (EXPO, DRIFT, INC))
ioh(paper_h, 'paper_opacity', fr(F_PAPER, F_PAPER + 40, F_LEAVE, F_END), (0.0, 0.26, 0.36, 0.0), (EXPO, DRIFT, INC))
ioh(paper_h, 'box_y', fr(F_PAPER, F_PAPER + 40, F_LEAVE, F_END), (SHEET[1] - 90.0, float(SHEET[1]), float(SHEET[1] + 6), SHEET[1] + 120.0),
    (EXPO, DRIFT, INC))
paper_h.ease('evolution', [(F_PAPER, 0.0), (F_END, 3.0)], 'linear')
comp.key_adjustment_opacity(paper, 0.0, 1)
comp.key_adjustment_opacity(paper, 1.0, F_PAPER, curve='ease-out-cubic')
comp.key_adjustment_opacity(paper, 1.0, F_END - 14, curve='ease-in-cubic')
comp.key_adjustment_opacity(paper, 0.0, F_END)

# ---- 星：描边画出来 -> 网点从星心长出来；整组 pop 着转进来，停留里慢转，出场反相闪一下后溶解
shape.key_trim(star_line, 0, 0, F_STAR, curve='ease-out-expo')
shape.key_trim(star_line, 0, 1, F_STAR + 30)
shape.key_trim(star_echo, 0, 0, F_STAR + 8, curve='ease-out-expo')
shape.key_trim(star_echo, 0, 1, F_STAR + 34)
core.key_opacity(star_core, 0.0, 1)
core.key_opacity(star_core, 1.0, F_STAR + 4)
shape.key_radial(star_core, radius=1, frame=F_STAR + 4, curve='pop')
shape.key_radial(star_core, radius=70, frame=F_STAR + 30)
# 光心在停留里呼吸（正弦来回，一个周期 70 帧，和亮带同步）
for i, f in enumerate(range(F_STAR + 30, F_FLASH + 1, 35)):
    shape.key_radial(star_core, radius=70 if i % 2 == 0 else 112, frame=f, curve='ease-in-out-sine')
shape.key_radial(star_core, radius=112, frame=F_FLASH + 1, curve='ease-in-cubic')
shape.key_radial(star_core, radius=1, frame=F_FLASH + 18)
sh_star = fx.of(star_line)[0]
ioh(sh_star, 'bleed_radius', fr(F_STAR, F_LAND, F_FLASH, F_END), (3.0, 8.0, 26.0, 30.0))
ioh(sh_star, 'wicking', fr(F_STAR, F_LAND, F_FLASH, F_END), (2.0, 6.0, 14.0, 16.0))
pv = anim.rig(star, anchor=C)
anim.in_hold_out(pv, 'scale', fr(F_STAR, F_STAR + 34, F_FLASH, F_END), ((.30, .30, 1), (1, 1, 1), (1.05, 1.05, 1), (.80, .80, 1)),
                 curves=('pop', DRIFT, INC))
anim.in_hold_out(pv, 'rotation_euler', fr(F_STAR, F_STAR + 34, F_FLASH, F_END),
                 ((0, 0, math.radians(100)), (0, 0, 0), (0, 0, -math.radians(26)), (0, 0, -math.radians(80))),
                 curves=(EXPO, DRIFT, INC))
pe = anim.rig(star_echo, anchor=C)                               # 反向小星：和整组反方向转，停留里转得更快
anim.in_hold_out(pe, 'rotation_euler', fr(F_STAR, F_STAR + 34, F_FLASH, F_END),
                 ((0, 0, -math.radians(140)), (0, 0, 0), (0, 0, math.radians(70)), (0, 0, math.radians(130))),
                 curves=(EXPO, DRIFT, INC))
# 出场：反相闪（fx.invert + fx.duotone 把闪出来的色钉回色板）+ 溶解
fx.add(star, fx.invert(0.0))
fx.add(star, fx.duotone(DUO_DARK, DUO_LIGHT))
star_inv = fx.of(star)[0]


def cloud(size=256, seed=7):
    """云纹贴图：几层低频噪声叠起来（纯 numpy），给 dissolve 当「消失顺序」。"""
    rng = np.random.default_rng(seed)
    out = np.zeros((size, size), np.float32)
    for o, amp in ((4, 1.0), (8, 0.5), (16, 0.25), (32, 0.12)):
        g = rng.random((o, o)).astype(np.float32)
        z = np.kron(g, np.ones((size // o, size // o), np.float32))
        k = np.ones(max(3, size // o)) / max(3, size // o)
        z = np.apply_along_axis(lambda v: np.convolve(np.pad(v, len(k), mode='wrap'), k, 'same')[len(k):-len(k)], 0, z)
        z = np.apply_along_axis(lambda v: np.convolve(np.pad(v, len(k), mode='wrap'), k, 'same')[len(k):-len(k)], 1, z)
        out += amp * z
    out = (out - out.min()) / (out.max() - out.min())
    return np.repeat(out[..., None], 3, axis=2)


dis = dissolvefx.dissolve_layer(star, dissolve_tex=cloud(), threshold=-0.25, sharpness=7, rim_color=PALE, rim_width=0.07,
                                rim_intensity=1.0, rim_blend='screen', dissolve_uv={'scale': (2.0, 2.0)}, box=DOTS_RECT)
dis.key('threshold', -0.25, F_LEAVE, curve='ease-in-cubic')
dis.key('threshold', 1.25, F_END - 8)

# ---- HUD：故障撕开进场，刻度环由 rev 画出来，退场前反相闪 + 故障，再顺时针扫掉
h_jit, h_inv, h_duo, h_rad = fx.of(hud)


def key_glitch(h, f_on, f_off, decay_to):
    """故障只开在 [f_on, f_off) 这些帧：mix 在 f_on 变 1、f_off 变 0（硬切），期间位移量按曲线衰减、条带每 3 帧换一次图案。"""
    h.key('mix', 1.0, f_on)
    h.key('amount', 18.0, f_on, curve='ease-out-cubic')
    h.key('amount', decay_to, f_off - 2)
    for i, f in enumerate(range(f_on, f_off, 3)):
        h.key('evolution', 47.0 * (i + 1), f)
    h.key('mix', 0.0, f_off)


h_jit.key('mix', 0.0, 1)                                          # 先关着：故障只在下面设定的帧开
key_glitch(h_jit, *GLITCH_IN, 3.0)
key_glitch(h_jit, *GLITCH_OUT, 3.0)
for h in [h_inv, star_inv] + [fx.of(L)[2] for L in labels]:
    h.key('amount', 0.0, 1)
    h.key('amount', 1.0, F_FLASH)
    h.key('amount', 0.0, F_FLASH + 2)
h_rad.ease('completion', [(F_LEAVE, 0.0), (F_END - 10, 100.0)], 'ease-in-cubic')
hud_pv = anim.rig(hud)
anim.in_hold_out(hud_pv, 'scale', fr(F_HUD, F_HUD + 36, F_FLASH, F_END), ((1.18, 1.18, 1), (1, 1, 1), (1, 1, 1), (.94, .94, 1)),
                 curves=(EXPO, DRIFT, INC))

# ---- 字：蒙版右移擦出（三行错开 5 帧），晕墨在停留里洇开，百叶窗退场
for i, (L, m) in enumerate(zip(labels, lab_masks)):
    f0 = F_LABEL + 5 * i
    m.key_offset(-760, 0, f0, curve='ease-out-expo')
    m.key_offset(0, 0, f0 + 26)
    b = fx.of(L)[0]
    ioh(b, 'bleed_radius', fr(f0, F_LAND, F_FLASH, F_END), (2.0, b.params['bleed_radius'], b.params['bleed_radius'] * 3.0,
                                                           b.params['bleed_radius'] * 3.4))
    ioh(b, 'wicking', fr(f0, F_LAND, F_FLASH, F_END), (1.0, b.params['wicking'], b.params['wicking'] * 2.2, b.params['wicking'] * 2.4))
    v = fx.of(L)[1]
    v.ease('completion', [(F_LEAVE + 4 * i, 0.0), (F_END - 14 + 2 * i, 100.0)], 'ease-in-quint')

# ---- 边栏：线性擦出进场，块溶解退场
b_wipe, b_blk = fx.of(bar)
b_wipe.ease('completion', [(F_BAR, 100.0), (F_BAR + 26, 0.0)], 'ease-out-expo')
b_blk.ease('completion', [(F_LEAVE + 4, 0.0), (F_END - 6, 100.0)], 'ease-in-quad')

# ================================================================ 渲染
paths = dict(zip(frames, core.render(sc, frames, str(OUT))))
core.save(str(OUT / 'compose.blend'))        # 可以在 Blender 里打开手调

import bpy  # noqa: E402

# ================================================================ 自检
px = {f: core.pixels(p) for f, p in paths.items()}
r = check.Report('07_compose_element', json=str(OUT / 'report.json'))


def crop(f, x, y, w, h):
    return px[f][y:y + h, x:x + w].astype(float)


def mad(a, b):
    return float(np.abs(a - b).mean())


REG = {'star dots': (DOTS_RECT[0], DOTS_RECT[1], DOTS, DOTS), 'hud rings': HUD_RECT, 'label': (400, 380, 520, 330),
       'bar': BAR_VIS, 'paper fibres': (380, 180, 320, 150)}
STAR_MASK = np.hypot(*np.meshgrid(np.arange(HUD_RECT[2]) - HC[0], np.arange(HUD_RECT[3]) - HC[1])) > 280    # HUD 里去掉星的那一块

# 1 第 1 帧没有任何元素：和全部退完后的帧逐像素几乎一致，没有深色
d_bg = int(np.abs(px[1].astype(int) - px[LAST].astype(int)).max())
dark = int((px[1].max(axis=2) < 90).sum())
r.expect('frame 1 shows no element (same as the frame after the exit)', d_bg <= 2 and dark == 0,
         got=f'max diff {d_bg}, dark px {dark}', want='max diff <= 2, dark px 0')

# 2 停留段：每个区域在相隔 10 帧的采样帧之间都有变化（平均绝对差，码值）；同时给出相邻 1 帧的差
NEED = {'star dots': 1.0, 'hud rings': 0.15, 'label': 0.3, 'bar': 1.0, 'paper fibres': 0.03}
for name, (x, y, w, h) in REG.items():
    ds = []
    for a, b in zip(HOLD_SAMPLES, HOLD_SAMPLES[1:]):
        A, B = crop(a, x, y, w, h), crop(b, x, y, w, h)
        if name == 'hud rings':
            A, B = A[STAR_MASK], B[STAR_MASK]
        ds.append(mad(A, B))
    A, B = crop(HOLD_SAMPLES[3], x, y, w, h), crop(HOLD_SAMPLES[3] + 1, x, y, w, h)
    d1 = mad(A[STAR_MASK], B[STAR_MASK]) if name == 'hud rings' else mad(A, B)
    r.expect(f'hold: {name} changes between samples 10 frames apart', min(ds) >= NEED[name],
             got=f'min {min(ds):.3f} mean {sum(ds) / len(ds):.3f} (1-frame step {d1:.3f})', want=f'min >= {NEED[name]}')

# 3 进出场用的是曲线：读枢轴的真实值，进度（走了多少）和匀速的比


def rot_z(f):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    return math.degrees(anim.rig(star).rotation_euler.z)


def scl(f):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    return anim.rig(star).scale.x


a0, a1 = rot_z(F_STAR), rot_z(F_STAR + 34)
p_in = (rot_z(F_STAR + 9) - a0) / (a1 - a0)                       # 进场的 26%：匀速是 0.26
s0, s1 = scl(F_FLASH), scl(F_END)
p_out = (scl(F_FLASH + 9) - s0) / (s1 - s0)                       # 出场的 25%：匀速是 0.25
r.expect('entrance rotation follows ease-out-expo (far ahead of linear), exit scale follows ease-in-cubic (behind linear)',
         p_in > 0.6 and p_out < 0.12, got=f'entrance progress at 26% of time: {p_in:.2f}; exit progress at 25%: {p_out:.2f}',
         want='> 0.6 and < 0.12 (linear: 0.26 / 0.25)')
# 像素上的曲线：标签 NORTH 的蒙版擦出。擦出到一半时间时，墨迹像素已经多于一半
LAB = (400, 380, 520, 160)
ink = lambda f: float((px[f][LAB[1]:LAB[1] + LAB[3], LAB[0]:LAB[0] + LAB[2]].max(axis=2) < 110).sum())  # noqa: E731
f_half = F_LABEL + 6
r.expect('label wipe-on (mask) is eased: more than half of the ink after 23% of the time (linear: 23%)',
         ink(f_half) > 0.5 * ink(F_LAND), got=f'{ink(f_half):.0f} / {ink(F_LAND):.0f} dark px', want='> 50%')

# 4 故障和闪帧只出现在设定的帧：读故障混合量和反相量
def prop_at(h, param, f):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    return float(h.obj[h.prop(param)])


glitch_on = [f for f in range(1, LAST + 1) if prop_at(h_jit, 'mix', f) > 0.5]
flash_on = [f for f in range(1, LAST + 1) if prop_at(star_inv, 'amount', f) > 0.5]
want_g = list(range(*GLITCH_IN)) + list(range(*GLITCH_OUT))
r.expect('glitch (scan_jitter) is on only in the set frames, none of the hold frames',
         glitch_on == want_g and not any(HOLD[0] <= f < HOLD[1] for f in glitch_on),
         got=f'{len(glitch_on)} frames: {glitch_on[0]}-{GLITCH_IN[1] - 1}, {GLITCH_OUT[0]}-{glitch_on[-1]}', want=f'{GLITCH_IN} and {GLITCH_OUT}')
r.expect('inverted flash is on exactly frames %d and %d' % (F_FLASH, F_FLASH + 1), flash_on == [F_FLASH, F_FLASH + 1],
         got=flash_on, want=[F_FLASH, F_FLASH + 1])
# 像素上：闪帧的星区亮度和前后帧差很多，且色还在色板里（不出现暖色）
lum = lambda f: float(crop(f, *REG['star dots']).mean())          # noqa: E731
jump = abs(lum(F_FLASH) - lum(F_FLASH - 1))
warm = int(((px[F_FLASH][..., 0].astype(int) - px[F_FLASH][..., 2].astype(int)) > 12).sum())     # 红比蓝高 12 以上 = 偏离蓝色板
r.expect('flash frame: star area brightness jumps and no warm (off-palette) colour', jump > 8 and warm == 0,
         got=f'jump {jump:.1f}, warm px {warm}', want='jump > 8, warm px 0')
# 画面里的所有主要色相都在蓝色系：停留帧里偏暖的像素数
mid = px[HOLD_SAMPLES[2]]
warm_hold = int(((mid[..., 0].astype(int) - mid[..., 2].astype(int)) > 10).sum())
r.expect('hold frame stays on the blue palette (no warm pixels)', warm_hold == 0, got=warm_hold, want=0)
r.exit()

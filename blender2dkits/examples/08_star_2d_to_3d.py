# SPDX-License-Identifier: GPL-3.0-or-later
"""第 8 步：同一颗星的两个形态。2D 四角星 -> 快切白闪 -> 3D 玻璃星（转、打光、折射、色散）-> 连续落回扁平 -> 2D 退场。

  2D 态   dim.layer2d（shape.path_layer，白色），进场走 pop / ease-out-expo，停留里呼吸 + 轻微摇摆，回到静止姿态；
          旁边三颗小星错峰闪烁。
  交接 1  dim.cut(2D, 3D, 帧, flash_args=...)：硬切 + 白闪（1 帧升到峰值，ease-out-expo 衰减）。
  3D 态   dim.solid_layer：同一条轮廓挤出、倒角、做成四棱尖锥；Cycles 玻璃（折射、色散）+ 软箱打光。
          自转 360 度走 cinema 曲线，俯仰和滚转各自走 ease-in-out-sine（三条轴各有自己的时间）。
  交接 2  连续过渡：depth（形状键）和 mix（玻璃 -> 白色自发光）都落到 0，3D 物体变回逐像素等于 2D 的扁平态，
          再无痕换回 2D 图层（同一份效果栈，换层时画面不跳）。
  合成    3D 结果就是一个普通序列图层：和 2D 层共用 z、效果栈（glow）、不透明度关键帧。

Run (from the repo root):  python tools/run.py examples/08_star_2d_to_3d.py
1920x1080, 60 fps, 180 帧。3D 段用 Cycles 烘 91 帧（每帧 1.5-2 s，Mac Metal / 本机 OptiX），之后命中缓存。
环境变量：STAR_QUICK=1 只渲自检要的帧；STAR_BAKE_ONLY=1 只烘 3D（放到别的机器上烘，把缓存文件夹拷回来）；
STAR_CACHE=缓存目录；STAR_ENGINE=EEVEE 用 EEVEE 出草稿。
"""
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # 含 blender2dkits/ 的那个文件夹
import blender2dkits  # noqa: E402
from blender2dkits import anim, check, core, dim, fx, shape  # noqa: E402

print('blender2dkits from', blender2dkits.__file__)
HERE = Path(__file__).resolve().parent
OUT = HERE / 'out' / '08_star'
OUT.mkdir(parents=True, exist_ok=True)
CACHE = os.environ.get('STAR_CACHE') or str(OUT / 'cache3d')
ENGINE = os.environ.get('STAR_ENGINE', 'CYCLES')

W, H, FPS, LAST = 1920, 1080, 60, 180
CX, CY, R = 960, 540, 240                      # 星心、尖角半径（像素）
BG_TOP, BG_BOT = '#4f9ee3', '#d6ecfb'          # 亮蓝天渐变

# ---------------------------------------------------------------- 时间表（60 fps）
F_IN, F_LAND = 6, 28                            # 2D 进场
F_CUT = 62                                      # 快切 + 白闪：3D 从这一帧开始
F_SPIN_END = 138                                # 转完一整圈、正对镜头
F_FLAT = 152                                    # 3D 落回扁平的最后一帧；下一帧换回 2D
F_OUT = 166                                     # 2D 开始退场

sc = core.new_scene('star_2d_to_3d', 1, LAST, W, H, FPS)
sc.render.image_settings.color_mode = 'RGB'

# ---------------------------------------------------------------- 背景
core.gradient_layer('bg', (0, 0, W, H), [(0, BG_TOP, 1), (1, BG_BOT, 1)], (0, 0, 0, H), z=0)
shape.radial_gradient_layer('bg_sun', (0, 0, W, H), [(0, '#ffffff', 0.5), (1, '#ffffff', 0.0)], shape='circle',
                            size=900, center=(520, 220), z=1)

# ---------------------------------------------------------------- 同一条轮廓：2D 层和 3D 物体都由它而来
star = dim.star(CX, CY, R)                      # 四角星，内凹的边
GLOW = dict(blur=26.0, color='#ffffff', strength=0.55, mode='under')      # 两个形态共用，换层时不跳

# ================================================================ 2D 态
flat = dim.layer2d('star2d', star, fill='#ffffff', z=20, effects=[fx.glow(**GLOW)])
piv = anim.rig(flat, anchor=star.center)
rz = lambda d: (0.0, 0.0, -math.radians(d))     # noqa: E731  顺时针为正，同 anim.key_rotation
# 缩放：进场 pop（冲过约 7%），停留里呼吸一次（1 -> 1.07 -> 1），切走那帧回到整 1.0
anim.ease(piv, 'scale', [(F_IN, (.3, .3, 1)), (F_LAND, (1, 1, 1)), (46, (1.07, 1.07, 1)), (F_CUT - 1, (1, 1, 1))],
          ['pop', 'ease-in-out-sine', 'ease-in-out-sine'])
# 旋转：进场转进来（ease-out-expo），停留里晃 +6 度再回 0
anim.ease(piv, 'rotation_euler', [(F_IN, rz(-120)), (F_LAND, rz(0)), (46, rz(6)), (F_CUT - 1, rz(0))],
          ['ease-out-expo', 'ease-in-out-sine', 'ease-in-out-sine'])
core.key_opacity(flat, 0.0, 1)
core.key_opacity(flat, 0.0, F_IN, curve='ease-out-expo')
core.key_opacity(flat, 1.0, F_IN + 8)

# 三颗小星：同一个 dim.star，各自 pop 进来、停一下、缩回去，错开 + 各闪两次
SPARKS = [(702, 372, 34, 14), (1262, 690, 46, 22), (1196, 330, 24, 30)]        # x, y, 半径, 第一次出现的帧
sparks = []
for i, (sx, sy, sr, f0) in enumerate(SPARKS):
    o = dim.star(sx, sy, sr)
    s = dim.layer2d(f'spark{i}', o, fill='#ffffff', z=15 + i)
    p = anim.rig(s, anchor=o.center)
    keys, rots = [], []
    for rep in range(2):
        t = f0 + rep * 70
        keys += [(t, (.001, .001, 1)), (t + 10, (1, 1, 1)), (t + 40, (1, 1, 1)), (t + 52, (.001, .001, 1))]
        rots += [(t, rz(-60)), (t + 10, rz(0)), (t + 40, rz(0)), (t + 52, rz(40))]
    # 每段曲线：进场 pop、停留 drift、出场 ease-in-cubic、两次之间保持 0
    seg = ['pop', 'drift', 'ease-in-cubic', 'linear'] * 2
    anim.ease(p, 'scale', keys, seg[:-1])
    anim.ease(p, 'rotation_euler', rots, seg[:-1])
    sparks.append(s)

# ================================================================ 3D 态
SPIN = [(F_CUT, 0), (F_SPIN_END, 360)]                                       # 一整圈，cinema：峰值速度在 t=0.375
TILT = [(F_CUT, 0), (100, -15), (F_SPIN_END, 0)]                              # 俯仰：中途低头 15 度再回正
ROLL = [(F_CUT, 0), (100, 9), (F_SPIN_END, 0)]                                # 滚转：中途歪 9 度再回正
solid = dim.solid_layer(
    'star3d', star, (F_CUT, F_FLAT), engine=ENGINE, samples=64, z=21, cache_dir=CACHE,
    rotation=dict(x=TILT, y=SPIN, z=ROLL),
    rotation_curve=dict(x='ease-in-out-sine', y='cinema', z='ease-in-out-sine'),
    scale=[(F_CUT, 1.0), (F_CUT + 4, 1.1), (F_CUT + 24, 1.0)], scale_curve=['ease-out-expo', 'ease-in-out-cubic'],
    depth=[(F_CUT, 1), (F_SPIN_END, 1), (F_FLAT, 0)], depth_curve=['linear', 'ease-in-out-cubic'],     # 立体 -> 扁平
    mix=[(F_CUT, 1), (F_SPIN_END + 4, 1), (F_FLAT, 0)], mix_curve=['linear', 'ease-in-out-cubic'],     # 玻璃 -> 白色
    effects=[fx.glow(**GLOW), fx.ae_glow(threshold=0.9, radius=20.0, intensity=0.6)])
print('3D bake:', solid.bake)
if os.environ.get('STAR_BAKE_ONLY'):
    print('baked only; cache =', CACHE)
    sys.exit(0)
bloom = fx.of(solid)[1]
bloom.key('intensity', 0.6, F_SPIN_END)                      # 光晕在落回扁平的过程里收掉，免得和 2D 层的白色换层时跳变
bloom.key('intensity', 0.0, F_FLAT)

# ================================================================ 交接
dim.cut(flat, solid, F_CUT, flash_args=dict(frames=11, peak=0.92, rise=1, name='flash'))      # 快切 + 白闪
core.key_opacity(solid, 1.0, F_FLAT)
core.key_opacity(solid, 0.0, F_FLAT + 1)                                                       # 连续过渡后换回 2D（无闪）
core.key_opacity(flat, 0.0, F_FLAT)
core.key_opacity(flat, 1.0, F_FLAT + 1)
# 2D 退场：放大、转开、淡出
anim.ease(piv, 'scale', [(F_FLAT + 1, (1, 1, 1)), (LAST, (1.45, 1.45, 1))], 'ease-in-cubic')
anim.ease(piv, 'rotation_euler', [(F_FLAT + 1, rz(0)), (LAST, rz(35))], 'ease-in-cubic')
core.key_opacity(flat, 1.0, F_OUT, curve='ease-in-cubic')
core.key_opacity(flat, 0.0, LAST)

# ================================================================ 渲染
CHECK = sorted({1, 20, 36, 40, 46, F_CUT - 1, F_CUT, F_CUT + 4, F_CUT + 6, F_CUT + 10, F_CUT + 16, 92, 118, F_SPIN_END, F_FLAT - 4, F_FLAT, F_FLAT + 1, 176, LAST})
frames = CHECK if os.environ.get('STAR_QUICK') else list(range(1, LAST + 1))
paths = dict(zip(frames, core.render(sc, frames, str(OUT / 'frames'))))
core.save(str(OUT / 'star.blend'))

# ================================================================ 自检
px = {f: core.pixels(p) for f, p in paths.items()}
rx, ry, rw, rh = json.loads(solid.obj['k2d_dim'])['rect']
rect_of = lambda a: a[ry:ry + rh, rx:rx + rw].astype(float)    # noqa: E731  3D 层覆盖的那块画面
r = check.Report('08_star_2d_to_3d', json=str(OUT / 'report.json'))
png3d = lambda f: sorted(Path(solid.bake['folder']).glob('*.png'))[f - F_CUT]                 # noqa: E731  烘好的第 f 帧

# 1 投影重合：同一条轮廓的 2D 覆盖率 vs 烘出来的 3D 层 alpha。放在一个临时场景里量，量完才写 overlay 图
rest_png, flat_png = png3d(F_CUT), png3d(F_FLAT)
ref_sc = core.new_scene('star_ref', 1, 1, W, H, FPS)
ref_sc.render.image_settings.color_mode = 'RGB'
core.color_layer('black', (0, 0, W, H), '#000000', z=0)
dim.layer2d('white', star, fill='#ffffff', z=2)
cover = core.pixels(core.render(ref_sc, [1], str(OUT / 'ref'))[0])[ry:ry + rh, rx:rx + rw, 0] / 255.0   # 2D 的覆盖率
inside = cover > 0.98
edge = (cover > 0.02) & (cover < 0.98)


def alpha_of(png):
    return core.pixels(png, alpha=True)[:, :, 3] / 255.0


def overlap(png):
    a = alpha_of(png)
    iou = np.count_nonzero((a > .5) & (cover > .5)) / np.count_nonzero((a > .5) | (cover > .5))
    d = np.abs(a - cover)
    return iou, float(d.mean()), float(d[edge].mean()), float(d[inside].max()), int(np.count_nonzero(d > 0.5))


for label, png in ((f'rest pose (glass, frame {F_CUT})', rest_png), (f'flat state (frame {F_FLAT})', flat_png)):
    iou, mean, edge_mean, inner_max, bad = overlap(png)
    print('OVERLAP', label, iou, mean, edge_mean, inner_max, bad, flush=True)
    r.expect(f'projection: 3D alpha vs 2D coverage, {label}', iou > 0.99 and inner_max < 0.15 and bad < 50,
             got=f'IoU {iou:.4f}, mean |diff| {mean:.5f}, edge mean {edge_mean:.3f}, inside max {inner_max:.3f}, px off > 0.5: {bad}',
             want='IoU > 0.99, inside max < 0.15, fewer than 50 pixels off by more than half')
origin = (rx + rw / 2, ry + rh / 2)
geo = dim.overlap_error(star, dim.solid_mesh(star, origin=origin, distance=dim.camera_distance(rw), thickness=0.19 * R,
                                             bulge=0.38 * R), origin=origin, distance=dim.camera_distance(rw))
r.expect('projection: mesh rim vs 2D contour (geometry, no render)', geo['rim_max'] < 1e-6 and geo['outside_max'] <= 0.41,
         got=f"rim {geo['rim_max']:.1e} px, rim edges outside {geo['outside_max']:.2f} px", want='rim < 1e-6 px, outside <= 0.41 px')

# 2 白闪：只看一块没有星、没有小星的天空（右上角），它的亮度就是白闪本身：峰值那帧最亮，之后逐帧衰减，回到切入前
sky = lambda f: float(px[f][20:220, 1600:1900].mean())    # noqa: E731
base_sky = sky(F_CUT - 1)
r.expect('flash: peak on the cut frame', sky(F_CUT) > 0.85 * 255 and sky(F_CUT) > base_sky + 60,
         got=f'sky patch {base_sky:.0f} -> {sky(F_CUT):.0f}', want=f'> {0.85 * 255:.0f} and +60 over the frame before')
dec = [sky(F_CUT + k) for k in (0, 4, 6, 10, 16)]
r.expect('flash: decays frame after frame and ends', all(a > b for a, b in zip(dec, dec[1:-1])) and abs(dec[-1] - base_sky) < 3,
         got=' > '.join(f'{v:.0f}' for v in dec), want=f'strictly decreasing, back to {base_sky:.0f} +-3')

# 3 动：2D 停留段在动；3D 段每一帧都在变
d_hold = float(np.abs(px[40][CY - R:CY + R, CX - R:CX + R].astype(int) - px[46][CY - R:CY + R, CX - R:CX + R].astype(int)).mean())
r.expect('2D hold moves (frames 40 and 46 differ in the star area)', d_hold > 0.5, got=f'mean diff {d_hold:.2f}', want='> 0.5')
if not os.environ.get('STAR_QUICK'):
    ser = {f: core.pixels(paths[f]).astype(int) for f in range(F_CUT + 3, F_SPIN_END + 1)}
    steps = [float(np.abs(rect_of(ser[f + 1]) - rect_of(ser[f])).mean()) for f in range(F_CUT + 3, F_SPIN_END)]
    print('STEPS', [round(s, 2) for s in steps], flush=True)
    r.expect('3D spin: every frame changes', min(steps) > 0.03, got=f'min step {min(steps):.3f}, mean {np.mean(steps):.3f}',
             want='> 0.03 (mean abs code value in the 3D rect) on every frame pair')
    ratio = max(max(a, b) / max(min(a, b), 1e-6) for a, b in zip(steps[8:], steps[9:]))
    r.expect('3D spin: no jump in speed (frame-to-frame change ratio)', ratio < 3.0, got=f'worst ratio {ratio:.2f}',
             want='< 3 after the first 8 frames')

# 4 交接 1：切前是白色 2D，切后（闪过之后）是玻璃，星心颜色明显不同
c = lambda f: px[f][CY - 4:CY + 5, CX - 4:CX + 5].mean(axis=(0, 1))     # noqa: E731
r.expect('cut: white 2D before, glass after the flash', c(F_CUT - 1).min() > 240 and np.abs(c(F_CUT + 16) - c(F_CUT - 1)).max() > 20,
         got=f'centre {tuple(round(float(v)) for v in c(F_CUT - 1))} -> {tuple(round(float(v)) for v in c(F_CUT + 16))}',
         want='>240 before, >20 levels different after')
# 5 交接 2：连续落回扁平后换回 2D，画面不跳
jump = float(np.abs(rect_of(px[F_FLAT]) - rect_of(px[F_FLAT + 1])).mean())
mx = float(np.abs(rect_of(px[F_FLAT]) - rect_of(px[F_FLAT + 1])).max())
r.expect('hand-back: flat 3D -> 2D layer does not jump', jump < 1.0, got=f'mean {jump:.3f}, max {mx:.0f} (code values, 3D rect)',
         want='mean < 1.0')
gone = float(np.abs(rect_of(px[LAST]) - rect_of(px[1])).mean())
r.expect('exit: the star is gone on the last frame', gone < 3.0, got=f'{gone:.2f}', want='< 3.0 vs frame 1')

# 6 给人看的图：叠图（2D 轮廓描在 3D 帧上）、8 帧拼图、小视频
fg = core.new_scene('star_overlay', 1, 1, W, H, FPS)
fg.render.image_settings.color_mode = 'RGB'
core.gradient_layer('bg', (0, 0, W, H), [(0, BG_TOP, 1), (1, BG_BOT, 1)], (0, 0, 0, H), z=0)
core.image_layer('3d at rest', str(rest_png), (rx, ry, rw, rh), z=2)
shape.path_layer('2d outline', star.d, stroke='#ff2a2a', stroke_width=1.5, z=3)
ov = core.pixels(core.render(fg, [1], str(OUT / 'overlay_tmp'))[0]).astype(np.uint8)
tipx, tipy = int(CX + R), CY                                           # 右尖角：放大 8 倍看边缘
tip = np.kron(ov[tipy - 18:tipy + 18, tipx - 60:tipx + 12], np.ones((8, 8, 1), np.uint8))
core.write_png(OUT / 'overlay_2d_outline_on_3d.png', ov[ry:ry + rh, rx:rx + rw])
core.write_png(OUT / 'overlay_tip_x8.png', tip)
small = lambda f: px[f].astype(np.float32).reshape(H // 3, 3, W // 3, 3, 3).mean(axis=(1, 3)).astype(np.uint8)   # noqa: E731
KEY = ([36, F_CUT - 1, F_CUT, F_CUT + 6], [92, 118, F_FLAT - 4, 176])
core.write_png(OUT / 'sheet_key_frames.png', np.vstack([np.hstack([small(f) for f in row]) for row in KEY]))
if not os.environ.get('STAR_QUICK'):
    r.add(check.video([paths[f] for f in range(1, LAST + 1)], str(OUT / 'star_2d_to_3d.mp4'), fps=FPS, max_mb=1.9))
r.exit()

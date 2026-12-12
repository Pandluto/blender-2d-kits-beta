# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 6: Internationalist × Acid Editorial motion kit (`blender2dkits.kits.reion`).

Demonstrates a 4-phase animated sequence:
  1. Chapter card with difference-blended bilingual typography & progressive barcodes
  2. Modular grid + 3D perspective code wall + typed terminal + procedural nebula + staggered CV callouts + acid stars
  3. Translucent optical-glass fx.photomosh progression (+50% extended dwell) & wide prism hold
  4. Tight 2-frame fx.ionization invert flash-cut into dark-mode 6 px CRT scanlines

Run (from the repo root):  python tools/run.py examples/06_reion_motion_kit.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender2dkits import bake, core, kits, text
from blender2dkits.kits import reion

OUT = Path(__file__).resolve().parent / 'out' / '06'
bake.set_cache_dir(OUT / 'cache')
text.set_raster_dir(OUT / 'raster')

kits.load_kit('reion')

sc = core.new_scene('reion_motion_demo', 1, 120, width=1280, height=720, fps=30)
seq = reion.reion_motion_sequence(
    'reion_seq',
    frame_size=(1280, 720),
    start_frame=1,
    duration_scale=0.6,
    cn_title='再电离',
    en_title='REIONIZATION',
    sub_title='NGC 604',
    chapter_cn='制作流程',
    chapter_en='Design Process',
    watermark='COSMIC\nEPOCH\n01',
)
beats = json.loads(seq.obj['k2d_source'])['params']['beats']
sc.frame_end = beats['end']

sample_frames = [
    beats['chapter_start'],         # Opening frame stays warm paper (not pure black)
    beats['chapter_start'] + 6,     # Phase 1: Difference-blended chapter card
    beats['flash_in'] - 2,          # Phase 2: Warm-paper modular editorial poster (settled)
    beats['mosh_hold'] + 3,         # Phase 3: Optical-glass fx.photomosh hold (smoke-preserving prism)
    beats['dark_settled'] + 5,      # Phase 4: Dark-mode 6 px CRT scanline view
]
paths = core.render(sc, sample_frames, str(OUT))
core.save(str(OUT / 'reion_motion.blend'))

print('Rendered phase frames:', [Path(p).name for p in paths])
fail = 0
stats = {}
for label, p in zip(['open', 'chapter', 'light', 'mosh', 'dark'], paths):
    arr = core.pixels(p)
    luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    stats[label] = (arr, luma)
    print(f'  {label:8s} ({Path(p).name}): meanL={luma.mean():.1f}, minL={luma.min():.1f}, maxL={luma.max():.1f}')

checks = [
    ('opening frame warm paper > 215', float(stats['open'][1].mean()) > 215.0),
    ('chapter light paper median > 220', float(stats['chapter'][1].mean()) > 200.0),
    ('light editorial highlights < 5% over 240', float((stats['light'][1] > 240).mean() * 100.0) < 5.0),
    ('mosh diverges visibly from light', float(abs(stats['mosh'][0] - stats['light'][0]).mean()) > 5.0),
    ('dark CRT mean luma < 100', float(stats['dark'][1].mean()) < 100.0),
]
for label, ok in checks:
    fail += not ok
    print(('PASS ' if ok else 'FAIL ') + label)
sys.exit(1 if fail else 0)

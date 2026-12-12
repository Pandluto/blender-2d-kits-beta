"""Small Cycles CPU/GPU comparison used only with explicit CPU benchmarking."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ['BL_LAB_ROOT'])
import bpy
from blender2dkits import core, devices

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.render.resolution_x, scene.render.resolution_y = 256, 192
scene.render.resolution_percentage = 100
scene.cycles.samples = 24
scene.render.filepath = str(Path(os.environ['BLENDER2DKITS_FARM_PROBE']).with_suffix('.png'))
seconds = {}
for choice in ('CPU', 'GPU'):
    os.environ['BLENDER2DKITS_DEVICE'] = choice
    backend = devices.setup(scene)['cycles']
    if choice == 'GPU' and backend == 'CPU':
        continue
    core._render_output(scene)
    start = time.perf_counter()
    core._render_output(scene)
    seconds[backend] = time.perf_counter()-start
gpu = next((key for key in seconds if key != 'CPU'), None)
Path(os.environ['BLENDER2DKITS_FARM_PROBE']).write_text(json.dumps(dict(seconds=seconds, backend=gpu,
    cpu_to_gpu=seconds['CPU']/seconds[gpu] if gpu else None)), encoding='utf-8')

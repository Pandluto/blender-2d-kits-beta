# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the scene's stored requirements without importing plugins or saving."""
import json
from pathlib import Path
import sys

import bpy

scene = bpy.context.scene
record = json.loads(scene.get('k2d_env_record', '{}'))
legacy = json.loads(scene.get('k2d_plugins', '{}'))
if not record:
    record = dict(schema_version=1, plugins=[], incomplete=True)
    for plugin_id, meta in legacy.items():
        managed = meta.get('managed')
        if isinstance(managed, dict) and managed.get('id') == plugin_id:
            record['plugins'].append(managed)
        else:
            record['plugins'].append(dict(id=plugin_id, version=meta.get('version', '')))
render = scene.render
record['current_render_settings'] = {
    key: getattr(render, key) for key in ('engine', 'resolution_x', 'resolution_y',
                                         'resolution_percentage', 'fps', 'fps_base')
}
record['scene_summary'] = dict(objects=len(scene.objects), frames=[scene.frame_start, scene.frame_end],
                               packed_images=sum(bool(image.packed_file) for image in bpy.data.images))
Path(sys.argv[-1]).write_text(json.dumps(record), encoding='utf-8')

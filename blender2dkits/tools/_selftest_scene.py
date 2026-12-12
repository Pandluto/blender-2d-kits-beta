"""Asset-free first-use scenes for compositing and Cycles ray tracing."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ['BL_LAB_ROOT'])
import bpy
from mathutils import Vector
from blender2dkits import core, fx, layer3d

out, shot = sys.argv[sys.argv.index('--')+1:]
width, height = (1920, 1080) if shot == '1080p' else (3840, 2160)
frames = 10 if shot == '3d' else 60
scene = core.new_scene('Render self-test', 1, frames, width, height, fps=60)
if shot == '3d':
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = layer3d._DEFAULT_CYCLES_SAMPLES
    scene.cycles.seed = 19
    scene.cycles.use_denoising = True
    scene.render.film_transparent = False
    world = bpy.data.worlds.new('Studio environment')
    world.use_nodes = True
    world.node_tree.nodes.get('Background').inputs['Color'].default_value = (.28, .32, .38, 1)
    world.node_tree.nodes.get('Background').inputs['Strength'].default_value = .45
    scene.world = world

    def surface(name, color, roughness, metallic=0):
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = (*color, 1)
        shader.inputs['Roughness'].default_value = roughness
        shader.inputs['Metallic'].default_value = metallic
        bpy.context.object.data.materials.append(material)

    bpy.ops.object.camera_add(location=(4, -7, 3.8))
    scene.camera = bpy.context.object
    scene.camera.rotation_euler = (Vector((0,0,.8))-scene.camera.location).to_track_quat('-Z','Y').to_euler()
    scene.camera.data.lens = 48
    bpy.ops.mesh.primitive_plane_add(size=100)
    surface('Ground', (.32,.36,.40), .82)
    bpy.ops.mesh.primitive_cube_add(size=1.4,location=(-1.45,.1,.7))
    cube = bpy.context.object
    cube.rotation_euler.z = .28
    cube.keyframe_insert(data_path='rotation_euler', frame=1)
    cube.rotation_euler.z = .52
    cube.keyframe_insert(data_path='rotation_euler', frame=frames)
    surface('Cube', (.48,.17,.09), .66)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48,ring_count=24,radius=.92,location=(.25,.2,.92))
    bpy.ops.object.shade_smooth()
    surface('Sphere', (.12,.34,.55), .28, .18)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=.55,depth=1.15,location=(1.65,-.45,.575))
    surface('Cylinder', (.52,.43,.21), .44)
    bpy.ops.object.light_add(type='AREA',location=(-2,-3,5))
    light = bpy.context.object
    light.rotation_euler = (Vector((0,0,.4))-light.location).to_track_quat('-Z','Y').to_euler()
    light.data.energy, light.data.shape, light.data.size = 850, 'DISK', 4
    # Toolkit finalize rebuilds pass collections. Keep native geometry visible.
    for obj in list(scene.objects):
        if scene.collection not in obj.users_collection:
            scene.collection.objects.link(obj)
else:
    core.color_layer('Paper',(0,0,width,height),'#204561',z=1)
    bar = core.color_layer('Bar',(0,height/8,width/3,height/3),'#ffaa33',z=2,
                           effects=[fx.blur(width/200)])
    core.key_offset(bar,0,0,1,curve='linear')
    core.key_offset(bar,width/2,height/3,frames)
core.render(scene,range(1,frames+1),Path(out))

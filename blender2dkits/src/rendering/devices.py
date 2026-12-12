"""Render device selection shared by toolkit scenes and the farm probe."""
import os
from functools import lru_cache

_BACKENDS = ('OPTIX', 'CUDA', 'HIP', 'METAL', 'ONEAPI')


def _devices(kind):
    import bpy
    addon = bpy.context.preferences.addons.get('cycles')
    if addon:
        prefs = addon.preferences
        try:
            prefs.compute_device_type = kind
            return [d for d in prefs.get_devices_for_type(kind)
                    if d.type == 'CPU' or getattr(d, 'meets_driver_requirement', True)]
        except (TypeError, RuntimeError):
            pass
    return []


def available():
    """List Cycles compute devices grouped by backend, in preference order."""
    import bpy
    addon = bpy.context.preferences.addons.get('cycles')
    if not addon:
        return {}
    prefs = addon.preferences
    saved = prefs.compute_device_type
    try:
        return {kind: names for kind in _BACKENDS
                if (names := [d.name for d in _devices(kind) if d.type == kind])}
    finally:
        prefs.compute_device_type = saved


def _graphics_gpu():
    # Before the first draw Blender can have a valid GPU compositor but no GPU
    # module context. Query failure leaves the scene's compositor untouched.
    import gpu
    try:
        renderer = (gpu.platform.renderer_get() or '').lower()
    except (RuntimeError, SystemError):
        return None
    if not renderer or 'unknown' in renderer:
        return None
    return not any(x in renderer for x in ('llvmpipe', 'software', 'swiftshader', 'softpipe'))


@lru_cache(maxsize=1)
def _backend():
    # Preserve the toolkit's fallback order after NVIDIA's two backends.
    import bpy
    addon = bpy.context.preferences.addons.get('cycles')
    if not addon:
        return None
    prefs = addon.preferences
    saved = prefs.compute_device_type
    try:
        return next((k for k in _BACKENDS if any(d.type == k for d in _devices(k))), None)
    finally:
        prefs.compute_device_type = saved


def _cache_settings(engine):
    graphics = os.getenv('BLENDER2DKITS_GPU_BACKEND')
    if graphics and graphics.lower() == os.getenv('BLENDER2DKITS_FARM_NATIVE_BACKEND'):
        graphics = None
    legacy = os.getenv('BLENDER2DKITS_CYCLES_DEVICE', '').upper() if engine == 'CYCLES' else ''
    return [legacy, graphics, os.getenv('BLENDER2DKITS_DEVICE'), os.getenv('BLENDER2DKITS_COMPOSITOR')]


def setup(scene):
    """Select a Cycles GPU and record the scene's effective compositor and thread settings."""
    r = scene.render
    kind = _backend()
    nvidia = kind in ('OPTIX', 'CUDA')
    requested = os.getenv('BLENDER2DKITS_DEVICE', os.getenv('BLENDER2DKITS_CYCLES_DEVICE', 'GPU')).upper()
    if requested not in ('GPU', 'CPU', 'HYBRID', *_BACKENDS):
        raise ValueError(f'unknown BLENDER2DKITS_DEVICE: {requested}')
    if not nvidia:
        print('[blender2dkits] 没有检测到 N 卡：走 CPU 兜底路径（保留代码，未调优）', flush=True)
    backend = 'unused'
    if r.engine == 'CYCLES':
        selected = requested if requested in _BACKENDS else kind
        backend = 'CPU'
        if nvidia and requested != 'CPU':
            devices = _devices(selected)
            if any(d.type == selected for d in devices):
                for device in devices:
                    device.use = device.type == selected or (requested == 'HYBRID' and device.type == 'CPU')
                backend = selected + ('+CPU' if any(d.type == 'CPU' and d.use for d in devices) else '')
        scene.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
        if hasattr(scene.cycles, 'denoising_use_gpu'):
            scene.cycles.denoising_use_gpu = backend != 'CPU'
        r.use_persistent_data = True
    compositor = os.getenv('BLENDER2DKITS_COMPOSITOR', '').upper()
    if compositor and compositor not in ('CPU', 'GPU'):
        raise ValueError(f'unknown BLENDER2DKITS_COMPOSITOR: {compositor}')
    if not nvidia or requested == 'CPU' and not compositor:
        r.compositor_device = 'CPU'
    elif compositor:
        r.compositor_device = compositor
    if _graphics_gpu() is None:
        print(f'[blender2dkits] renderer 未初始化，保持 {r.compositor_device}', flush=True)
    values = dict(cycles=backend, compositor=r.compositor_device,
                  threads=str(r.threads) if r.threads_mode == 'FIXED' else 'AUTO', engine=r.engine)
    scene['k2d_devices'] = values
    print('[blender2dkits] devices ' + ' '.join(f'{k}={v}' for k, v in values.items()), flush=True)
    return values

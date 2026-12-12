"""File protocol shared by the Blender renderer and host scheduler (standard library only)."""
import json
import os
import re
import time
import shutil
import subprocess
from pathlib import Path

PROFILE_WINDOW = 24


def hook_command(engine="EEVEE") -> str | None:
    if "BLENDER2DKITS_PRE_RENDER_HOOK" in os.environ:
        v = os.environ["BLENDER2DKITS_PRE_RENDER_HOOK"].strip()
        return None if v.lower() in ("", "none", "off") else v
    if shutil.which("macair"):
        return "macair route" if engine.upper() == "CYCLES" else "macair route --light"
    return None


def route_env(cmd, owned):
    """Discount only the Blender processes already occupying slots for this job."""
    env = dict(os.environ)
    if owned and cmd in ('macair route', 'macair route --light'):
        heavy = cmd == 'macair route'
        key = 'MACAIR_LOCAL_MAX_HEAVY' if heavy else 'MACAIR_LOCAL_MAX_LIGHT'
        env[key] = str(int(env.get(key, '1' if heavy else '4')) + owned)
    return env


def wait_for_go(cmd: str, *, owned=0) -> tuple[bool, str]:
    step = float(os.environ.get("BLENDER2DKITS_HOOK_WAIT", 30))
    limit = float(os.environ.get("BLENDER2DKITS_HOOK_TIMEOUT", 1800))
    t0 = time.time()
    while True:
        r = subprocess.run(cmd, shell=True, env=route_env(cmd, owned), capture_output=True, text=True)
        if r.returncode == 0:
            return True, ""
        waited = time.time() - t0
        msg = f"hook {cmd!r} exit {r.returncode}"
        if waited + step > limit:
            return False, f"{msg} after waiting {waited:.0f}s"
        print(f"  [hook] {msg}; waiting {step:.0f}s", flush=True)
        time.sleep(step)


def select_frames(spec, frames):
    if spec is None:
        return list(frames)
    if spec.strip().lower() == 'none':
        return []
    intervals = []
    for part in spec.split(','):
        m = re.fullmatch(r'\s*(-?\d+)(?:\s*-\s*(-?\d+))?\s*', part)
        if not m:
            raise ValueError(f'invalid BLENDER2DKITS_FRAMES: {part!r}')
        first = int(m[1])
        last = int(m[2] or first)
        if last < first:
            raise ValueError(f'reversed frame range: {part!r}')
        intervals.append((first, last))
    return [f for f in frames if any(lo <= f <= hi for lo, hi in intervals)]


def write_json(path, data):
    path = Path(path)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def wait_ready(folder):
    while (folder / 'PAUSE').exists():
        time.sleep(.2)


def gate(engine):
    root = os.getenv('BLENDER2DKITS_FARM_GATE')
    if root:
        folder = Path(root)
        if engine == 'CYCLES' and not (folder / 'heavy.ok').exists():
            (folder / 'heavy.request').touch()
            while not (folder / 'heavy.ok').exists():
                time.sleep(.1)
        wait_ready(folder)


def claim(folder, frame, owner=None):
    lock = folder / f'{frame}.claim'
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, 'w') as f:
        f.write(str(os.getpid()))
    return True


def release(folder, pid, idle=False):
    for lock in folder.glob('*.claim'):
        if lock.with_suffix('.complete').exists():
            continue
        try:
            owner = lock.read_text()
            if owner == str(pid) or (idle and not owner):
                lock.unlink(missing_ok=True)
        except FileNotFoundError:
            pass


def controlled():
    return any('BLENDER2DKITS_' + key in os.environ for key in
               ('FRAMES', 'SKIP_EXISTING', 'QUEUE', 'EXIT_AFTER_RENDER', 'FARM_SERIAL'))


def profile_decision(info, profile, startup, observed):
    """Choose among measured configurations that fit this shot's live preparation footprint."""
    count = len(info['frames'])
    w, h, percent = info['resolution']
    bucket = ('3d' if info['engine']=='CYCLES' else
              '4k' if w*h*(percent/100)**2 > 1920*1080 else '1080p')
    hint = profile['plans'].get(bucket)
    if not hint or not count:
        return None
    rows = [r for r in profile['rows'] if r['shot']==bucket and r['fpm']>0]
    singles = [r for r in rows if r['workers']==1]
    if not singles:
        return None
    solo = max(singles,key=lambda r:r['fpm'])
    capacity = min(count, profile['maximum'])
    limits = {}
    for key, reserve, peak_key in [('vram',1.5*1024**3,'dedicated'),('ram',profile['ram_reserve'],'peak_rss')]:
        free, peak = profile['free_'+key], observed.get(peak_key)
        if free is not None and peak:
            limits[key] = max(1,int((free-reserve)/(1.2*peak)))
            capacity = min(capacity,limits[key])
    candidates = [r for r in rows if 1 < r['workers'] <= min(capacity,hint['workers'])]
    # Setup is already paid once. Every parallel route still launches a new
    # process and rebuilds the scene at finish. Use measured aggregate rates.
    def parallel_cost(r):
        return 2*startup + 2*(r['workers']-1) + 60*count/r['fpm']
    best = min(candidates,key=parallel_cost) if candidates else None
    serial = 60*count/solo['fpm']
    # When no parallel configuration fits, report its hypothetical cost too.
    unconstrained = [r for r in rows if 1 < r['workers'] <= hint['workers']]
    alternative = best or (min(unconstrained,key=parallel_cost) if unconstrained else solo)
    parallel = parallel_cost(alternative)
    use_single = best is None or serial <= parallel
    chosen = solo if use_single else best
    reason = ('本镜头准备阶段的资源只够一个进程' if best is None and limits and capacity==1 and hint['workers']>1
              else '任务太小，单进程更快' if use_single else '本镜头预计多进程更快')
    # If no parallel rate was measured before timeout, a sufficiently long job
    # can gather two throughput windows while producing final frames.
    if (use_single and best is None and capacity > 1
            and solo['backend'] in hint.get('budget_truncated_backends', ())
            and serial >= 2*startup + 2 + 2*PROFILE_WINDOW):
        use_single = False
        reason = '自测预算截断，从单进程开始实测并发吞吐'
    return dict(mode='serial' if use_single else 'queue', reason=reason, source='selftest',
                estimated_serial_seconds=startup+serial, estimated_parallel_seconds=startup+parallel,
                seconds_per_frame=60/solo['fpm'], prepare_seconds=startup, backend=chosen['backend'],
                workers=chosen['workers'], fpm=chosen['fpm'], selftest_worker_limit=(
                    None if chosen['backend'] in hint.get('budget_truncated_backends', ()) else hint['workers']),
                prepare_limits=limits, prepare_peak=observed, parallel_admitted=not use_single, bucket=bucket)


def render(scene, frames, out_dir, prefix):
    import sys
    env = os.environ
    manifest = env.get('BLENDER2DKITS_FARM_MANIFEST')
    expected = env.get('BLENDER2DKITS_FARM_EXPECT')
    if manifest or expected:
        info = dict(frames=frames, out=str(out_dir.resolve()), prefix=prefix, engine=scene.render.engine,
                    resolution=[scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage])
        if manifest:
            write_json(manifest, info)
            if env.get('BLENDER2DKITS_FARM_NATIVE_INFO'):
                import gpu
                try:
                    gpu.init()
                    name = gpu.platform.backend_type_get().lower()
                except (RuntimeError, SystemError):
                    name = None
                write_json(env['BLENDER2DKITS_FARM_NATIVE_INFO'], name)
            shortcut = env.get('BLENDER2DKITS_FARM_SHORT')
            if shortcut:
                folder = Path(manifest).parent
                backend = scene['k2d_devices']['cycles'] if scene.render.engine == 'CYCLES' else name
                observed_file = folder/'prepare-peak.json'
                observed = json.loads(observed_file.read_text(encoding='utf-8')) if observed_file.exists() else {}
                decision = profile_decision(info,json.loads(Path(shortcut).read_text(encoding='utf-8')),
                                            time.perf_counter()-float(env['BLENDER2DKITS_FARM_LAUNCH']),observed)
                if decision:
                    # Keep the process and its evaluated scene if the selected backend is already active.
                    decision['inline'] = (decision['mode']=='serial' and
                                          (backend or '').lower()==decision['backend'].lower())
                    write_json(folder/'profile-decision.json',decision)
                if decision and decision['inline']:
                    write_json(folder/'short-decision.json', decision)
                    for key in ('FARM_MANIFEST', 'FARM_SHORT', 'FRAMES', 'EXIT_AFTER_RENDER', 'FARM_NATIVE_INFO'):
                        env.pop('BLENDER2DKITS_'+key, None)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    settings = dict(env, BLENDER2DKITS_FARM_SERIAL='1', BLENDER2DKITS_FARM_METRICS=str(folder/'serial.jsonl'))
                    return _stills(scene, frames, out_dir, prefix, None, False, settings)
        if expected and info != json.loads(Path(expected).read_text(encoding='utf-8')):
            raise ValueError('the top-level render changed between farm stages (frames, output, engine or resolution)')
    out_dir = Path(env.get('BLENDER2DKITS_FARM_OUTPUT', out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = select_frames(env.get('BLENDER2DKITS_FRAMES'), frames)
    folder = env.get('BLENDER2DKITS_QUEUE')
    queue = Path(folder) if folder else None
    if queue:
        queue.mkdir(parents=True, exist_ok=True)
        write_json(queue/f'{os.getpid()}.active',time.monotonic())
        import gpu
        try:
            gpu.init()
            write_json(queue/f'{os.getpid()}.backend',gpu.platform.backend_type_get().lower())
        except (RuntimeError,SystemError):
            pass
    skip = env.get('BLENDER2DKITS_SKIP_EXISTING') == '1'

    if queue and env.get('BLENDER2DKITS_FARM_START_TOGETHER'):
        (queue / f'{os.getpid()}.ready').touch()
        while not (queue / 'start').exists():
            time.sleep(.02)
    if queue and env.get('BLENDER2DKITS_FARM_RESERVED_START'):
        first = json.loads((queue/'start').read_text(encoding='utf-8')).get(str(os.getpid()))
        env = dict(env, BLENDER2DKITS_FARM_OWNED_START=first)
    animation = env.get('BLENDER2DKITS_FARM_ANIMATION', '1') == '1'
    barrier = env.get('BLENDER2DKITS_FARM_GRAPHICS_BARRIER')
    if barrier:
        barrier = Path(barrier)
        (barrier/f'{os.getpid()}.ready').touch()
        while not (barrier/'go').exists():
            time.sleep(.02)
    work_start = time.perf_counter()
    if animation and (queue or env.get('BLENDER2DKITS_FARM_SERIAL') or env.get('BLENDER2DKITS_FARM_ANIMATION')):
        paths = _render_blocks(scene, frames, out_dir, prefix, queue, skip, env)
    else:
        paths = _stills(scene, frames, out_dir, prefix, queue, skip, env)
    if env.get('BLENDER2DKITS_EXIT_AFTER_RENDER') == '1':
        work_end = time.perf_counter()
        usage_path = env.get('BLENDER2DKITS_FARM_USAGE')
        if queue or usage_path:
            from .tools import hw
            usage = hw.processes([os.getpid()]).get(os.getpid(), {})
            usage['cpu_seconds'] = time.process_time()
            if usage_path or queue:
                import gpu
                try:
                    gpu.init()
                    usage['backend'] = gpu.platform.backend_type_get().lower()
                except (SystemError, RuntimeError):
                    usage['backend'] = None
                usage.update(work_start=work_start, work_end=work_end)
            write_json(Path(usage_path) if usage_path else queue/f'{os.getpid()}.usage', usage)
        sys.stdout.flush()
        raise SystemExit(0)
    if env.get('BLENDER2DKITS_FARM_SERIAL'):
        for key in ('FARM_EXPECT', 'FARM_METRICS', 'FARM_SERIAL', 'FARM_ANIMATION', 'FARM_RETAINED'):
            os.environ.pop('BLENDER2DKITS_'+key, None)
    if env.get('BLENDER2DKITS_FARM_FINISH') == '1':
        # Subsequent render calls in the script's tail use their normal output rules.
        os.environ.pop('BLENDER2DKITS_SKIP_EXISTING', None)
        os.environ.pop('BLENDER2DKITS_FARM_FINISH', None)
        os.environ.pop('BLENDER2DKITS_FARM_EXPECT', None)
    return paths


def _stills(scene, frames, out_dir, prefix, queue, skip, env):
    from . import core, bake
    def path_for(f):
        return out_dir / f'{prefix}{f:04d}.png'

    retained = {int(v) for v in env.get('BLENDER2DKITS_FARM_RETAINED','').split(',') if v}
    needed = [f for f in frames if f not in retained and (not skip or not path_for(f).is_file())]
    # Rebuild the tapped compositor only after owning the frame. Each one-frame
    # sequence includes the frame in its content key; identical store PNGs publish atomically.
    incremental = queue or (env.get('BLENDER2DKITS_FARM_METRICS') and not env.get('BLENDER2DKITS_FARM_SERIAL'))
    if incremental:
        from . import plugins
        plugins.ensure(scene)
    per_frame_bake = bool(incremental and bake._bake_items(scene))
    if needed and not per_frame_bake:
        bake.ensure(scene, [] if queue else needed)
        core.finalize(scene)
    elif not frames and 'BLENDER2DKITS_FRAMES' not in env:
        bake.ensure(scene, frames)
        core.finalize(scene)
    paths = []
    barrier = env.get('BLENDER2DKITS_FARM_BARRIER')
    if env.get('BLENDER2DKITS_FARM_WARMUP') and frames:
        frames = [frames[0], *frames]
    for index, f in enumerate(frames):
        if barrier and index == 1:
            folder = Path(barrier)
            (folder/f'{os.getpid()}.ready').touch()
            while not (folder/'go').exists():
                time.sleep(.02)
        dest = path_for(f)
        if f in retained or (skip and dest.is_file()):
            paths.append(str(dest))  # the finishing script still gets its complete sequence
            continue
        if queue:
            wait_ready(queue)
            if env.get('BLENDER2DKITS_FARM_OWNED_START') != f and not claim(queue, f):
                continue
        gate(scene.render.engine)
        t0, cpu = time.perf_counter(), time.process_time()
        if per_frame_bake:
            bake.ensure(scene, [f])
            core.finalize(scene)
        base = out_dir / f'{prefix}{f:04d}'
        target = base if not queue else base.with_name(f'.{base.name}.{os.getpid()}.part')
        result = core._write_frame(scene, f, target)
        if queue:
            if 'FINISHED' not in result:
                raise RuntimeError(f'render failed at frame {f}: {result}')
            Path(str(target) + '.png').replace(dest)
            scene.render.filepath = str(base)
        end = time.perf_counter()
        record = dict(frame=f, pid=os.getpid(), start=t0, end=end, seconds=end-t0, cpu_seconds=time.process_time()-cpu)
        if queue:
            write_json(queue / f'{f}.done', record)
            (queue/f'{f}.complete').touch()
        metrics = env.get('BLENDER2DKITS_FARM_METRICS')
        if env.get('BLENDER2DKITS_FARM_DIFF'):
            write_json(env['BLENDER2DKITS_FARM_DIFF'], _pixels_difference(dest, env['BLENDER2DKITS_FARM_REFERENCE']))
        backend_reference = env.get('BLENDER2DKITS_FARM_BACKEND_REFERENCE')
        if backend_reference:
            record['backend_max'] = _pixels_difference(dest, backend_reference)['max']
        if metrics:
            with open(metrics, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(record) + '\n')
        paths.append(str(dest))
    return paths


def blocks(frames, size):
    block = []
    for f in frames:
        if block and (len(block) == size or f != block[-1]+1):
            yield block
            block = []
        block.append(f)
    if block:
        yield block


def _pixels_difference(dest, reference):
    import numpy as np
    from . import core
    path = Path(reference)
    if path.is_dir():
        path = path/dest.name
    delta = np.abs(core.pixels(dest, alpha=True) - core.pixels(path, alpha=True))
    return dict(mae=float(delta.mean()), max=float(delta.max()))


def _animate(scene, frames, out_dir, prefix, queue, metrics, reference, setup_time, setup_cpu):
    """Publish only finished PNGs. Keep the original scene range outside the animation operator."""
    import bpy
    from . import core
    r = scene.render
    start, end, step = scene.frame_start, scene.frame_end, scene.frame_step
    settings = r.filepath, r.use_overwrite, r.use_placeholder, r.use_file_extension
    pid = os.getpid()
    records, published = {}, []
    errors = []
    clock = [0., 0.]

    def pre(sc, *args):
        if queue:
            wait_ready(queue)
        gate(r.engine)
        clock[:] = time.perf_counter(), time.process_time()

    def post(sc, *args):
        f = sc.frame_current
        now = time.perf_counter()
        records[f] = dict(frame=f, pid=pid, start=clock[0], end=now, seconds=now-clock[0],
                          cpu_seconds=time.process_time()-clock[1], setup_seconds=setup_time/len(frames),
                          setup_cpu_seconds=setup_cpu/len(frames))

    def publish(sc, *args):
        f = sc.frame_current
        try:
            stage = Path(r.frame_path(frame=f))
            dest = out_dir/f'{prefix}{f:04d}.png'
            stage.replace(dest)
            row = records[f]
            if queue:
                write_json(queue/f'{f}.done', row)
            published.append(f)
        except Exception as exc:
            # Blender prints exceptions from handlers and continues. Relay them to the caller.
            errors.append(exc)

    handlers = bpy.app.handlers
    callbacks = [(handlers.render_pre, pre), (handlers.render_post, post), (handlers.render_write, publish)]
    try:
        scene.frame_start, scene.frame_end, scene.frame_step = frames[0], frames[-1], 1
        r.filepath = str((out_dir/f'.k2d-{pid}-{prefix}####').resolve())
        r.use_overwrite, r.use_placeholder, r.use_file_extension = True, False, True
        for hook, fn in callbacks:
            hook.append(fn)
        start_work = time.perf_counter()
        result = core._render_output(scene, animation=True)
        block_seconds = time.perf_counter() - start_work + setup_time
        if errors:
            raise RuntimeError(f'animation frame could not be published: {errors[0]}') from errors[0]
        if 'FINISHED' not in result or published != frames:
            raise RuntimeError(f'animation wrote {published}, expected {frames}')
    finally:
        for hook, fn in callbacks:
            if fn in hook:
                hook.remove(fn)
        scene.frame_start, scene.frame_end, scene.frame_step = start, end, step
        r.filepath, r.use_overwrite, r.use_placeholder, r.use_file_extension = settings
    if metrics:
        with open(metrics, 'a', encoding='utf-8') as stream:
            for f in frames:
                row = records[f]
                row['block_seconds_per_frame'] = block_seconds / len(frames)
                if os.environ.get('BLENDER2DKITS_FARM_VALIDATE_SHOT') and f == frames[0]:
                    rgb = core.pixels(out_dir/f'{prefix}{f:04d}.png')[..., :3]
                    row['contrast'] = float(rgb.max()-rgb.min())
                compare_frames = os.getenv('BLENDER2DKITS_FARM_COMPARE_FRAMES')
                if reference and (not compare_frames or select_frames(compare_frames, [f])):
                    row.update(_pixels_difference(out_dir/f'{prefix}{f:04d}.png', reference))
                    backend_reference = os.getenv('BLENDER2DKITS_FARM_BACKEND_REFERENCE')
                    if backend_reference:
                        row['backend_max'] = _pixels_difference(out_dir/f'{prefix}{f:04d}.png', backend_reference)['max']
                stream.write(json.dumps(row)+'\n')


def _render_blocks(scene, frames, out_dir, prefix, queue, skip, env):
    from . import bake, core, plugins
    plugins.ensure(scene)
    baked = bool(bake._bake_items(scene))
    initialized = False
    size = max(1, int(env.get('BLENDER2DKITS_FARM_BLOCK', 12 if queue else len(frames))))
    paths = []
    retained = {int(v) for v in env.get('BLENDER2DKITS_FARM_RETAINED','').split(',') if v}
    for block in blocks(frames, size):
        if queue:
            wait_ready(queue)
            if env.get('BLENDER2DKITS_FARM_OWNED_START') != block[0] and not claim(queue, block[0]):
                continue
        missing = []
        for f in block:
            dest = out_dir/f'{prefix}{f:04d}.png'
            if queue and (queue/f'{f}.done').exists():
                continue
            paths.append(str(dest))
            if f not in retained and (not skip or not dest.is_file()):
                missing.append(f)
        for run in blocks(missing, size):
            wall, cpu = time.perf_counter(), time.process_time()
            if baked or not initialized:
                bake.ensure(scene, run)
                core.finalize(scene)
                initialized = True
            _animate(scene, run, out_dir, prefix, queue, env.get('BLENDER2DKITS_FARM_METRICS'),
                     env.get('BLENDER2DKITS_FARM_REFERENCE'), time.perf_counter()-wall, time.process_time()-cpu)
        if queue:
            (queue/f'{block[0]}.complete').touch()
    return paths

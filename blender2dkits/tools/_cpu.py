"""Optional CPU/Cycles comparisons. NVIDIA jobs opt in explicitly."""
import json
import math
import statistics
import time


def worker_threads(machine, count):
    cores = min(machine['logical'], machine.get('caps', {}).get('CORES', machine['logical']))
    n = math.ceil(cores/count)+2
    return min(cores, n) if 'CORES' in machine.get('caps', {}) else min(1024, n)


def choose(rows, tolerance):
    eligible = [r for r in rows if r['max'] <= tolerance]
    gpu = [r for r in eligible if r['device'] not in ('CPU', 'HYBRID') and r['compositor'] == 'GPU']
    best = min(eligible, key=lambda r: r['seconds'])
    if gpu:
        first = min(gpu, key=lambda r: r['seconds'])
        if best['seconds'] >= .95*first['seconds']:
            return first
    return best


def tune(job, info, machine, workers, trial):
    fixed = worker_threads(machine, workers)
    explicit = job.env.get('BLENDER2DKITS_THREADS')
    if explicit is not None:
        return dict(chosen=int(explicit), seconds={}, reason='explicit')
    frames = max(job.blocks(info['frames'], 4), key=len)
    results = {}
    for n in ([fixed] if 'CORES' in machine.get('caps', {}) else [fixed, 0]):
        out = job.folder/f'threads-{n}'
        job.phase(out.name, THREADS=n, FRAMES=','.join(map(str, frames)), EXIT_AFTER_RENDER=1,
                  FARM_OUTPUT=out, FARM_METRICS=out/'metrics', FARM_ANIMATION=int(trial['animation']))
        rows = [json.loads(v) for v in (out/'metrics').read_text().splitlines()]
        results[n] = statistics.mean(r['seconds'] + r.get('setup_seconds', 0) for r in (rows[1:] or rows))
    return dict(chosen=min(results, key=results.get), seconds=results, fixed=fixed, frames=frames)


def paired(job, frame, reference, gpu, cpu, threads, tolerance):
    folder = job.folder/'cpu-pair'
    folder.mkdir()
    children = []
    try:
        for label, row in [('gpu', gpu), ('cpu', cpu)]:
            dest = folder/label
            p, log = job.start('pair-'+label, FRAMES=frame, DEVICE=row['device'], COMPOSITOR=row['compositor'],
                               THREADS=threads[label], FARM_OUTPUT=dest, FARM_BARRIER=folder, FARM_WARMUP=1,
                               FARM_METRICS=dest/'metrics', FARM_REFERENCE=reference, FARM_DIFF=dest/'diff',
                               EXIT_AFTER_RENDER=1)
            children.append((p, log))
        while any(p.poll() is None for p, _ in children):
            job.gate.poll()
            for p, log in children:
                if p.poll() not in (0, None):
                    raise RuntimeError(log.read_text(encoding='utf-8', errors='replace')[-1000:])
            if len(list(folder.glob('*.ready'))) == 2:
                (folder/'go').touch(exist_ok=True)
            time.sleep(.02)
        if any(p.returncode for p, _ in children):
            raise RuntimeError('paired trial failed')
    finally:
        for p, _ in children:
            if p.poll() is None:
                p.kill()
            p.wait()
            job.gate.owned.discard(p.pid)
    g, c = [json.loads((folder/label/'metrics').read_text().splitlines()[-1]) for label in ('gpu', 'cpu')]
    overlap = min(g['end'],c['end'])-max(g['start'],c['start'])
    gain = (1/g['seconds']+1/c['seconds'])*gpu['seconds']
    ok = all(json.loads((folder/label/'diff').read_text())['max'] <= tolerance for label in ('gpu','cpu'))
    return dict(eligible=ok and overlap > 0 and c['seconds'] <= 4*g['seconds'] and g['seconds'] <= gpu['seconds'] and gain > 1.05,
                overlap=overlap, gain=gain, gpu_seconds=g['seconds'], cpu_seconds=c['seconds'], cpu_rss=cpu['rss'], threads=threads)


def profile(job, info, hardware, machine, tolerance):
    frame = info['frames'][len(info['frames'])//2]
    cycles = info['engine'] == 'CYCLES'
    candidates = ['CPU', *hardware['devices'], 'HYBRID'] if cycles else [None]
    reference, rows, failures = None, [], []
    for device in candidates:
        for compositor in ('CPU', 'GPU'):
            out = job.folder/f'cpu-bench-{device}-{compositor}'
            opts = dict(FRAMES=frame, COMPOSITOR=compositor, FARM_OUTPUT=out, FARM_METRICS=out/'metrics',
                        FARM_WARMUP=1, EXIT_AFTER_RENDER=1)
            if device:
                opts['DEVICE'] = device
            if reference:
                opts.update(FARM_REFERENCE=reference, FARM_DIFF=out/'diff')
            try:
                reads = job.phase(out.name, monitor=True, **opts)
            except RuntimeError as e:
                if reference is None:
                    raise
                failures.append(dict(device=device, compositor=compositor, error=str(e)))
                continue
            actual = job.logs[-1].read_text(encoding='utf-8',errors='replace').rsplit('[blender2dkits] devices ',1)[-1].splitlines()[0]
            if f'compositor={compositor} ' not in actual or (cycles and device != 'CPU' and 'cycles=CPU ' in actual):
                continue
            r = json.loads((out/'metrics').read_text().splitlines()[-1])
            delta = json.loads((out/'diff').read_text()) if reference else dict(max=0,mae=0)
            reference = reference or out/f"{info['prefix']}{frame:04d}.png"
            rows.append(dict(device=device, compositor=compositor, seconds=r['seconds'],
                             rss=max((p.get('rss',0) for _,p in reads),default=0), **delta))
    selected = rows
    for key, prop in [('BLENDER2DKITS_DEVICE','device'),('BLENDER2DKITS_COMPOSITOR','compositor')]:
        value = job.env.get(key, '').upper()
        matches = [r for r in selected if r[prop] == value or
                   (prop == 'device' and value == 'GPU' and r[prop] not in ('CPU','HYBRID'))]
        if matches:
            selected = matches
    best = choose(selected, tolerance)
    cpu = next((r for r in rows if r['device']=='CPU' and r['compositor']=='CPU'),None)
    pair = None
    cores = min(machine['logical'], machine.get('caps', {}).get('CORES', machine['logical']))
    if cycles and best['device'] not in ('CPU','HYBRID') and cpu and cpu['seconds'] <= 4*best['seconds'] and cores >= 4:
        if 1.2*(cpu['rss']+best['rss'])+4*1024**3 < machine['memory_available']:
            try:
                pair = paired(job, frame, reference, best, cpu, dict(gpu=2,cpu=cores-2), tolerance)
            except RuntimeError as exc:
                pair = dict(eligible=False, error=str(exc))
    return dict(frame=frame, comparisons=rows, failures=failures, best=best, pair=pair, tolerance=tolerance)


def short(job, machine, hardware):
    path = job.folder/'speed.json'
    probe = type(job)(job.repo/'tools'/'_probe_scene.py', [], job.folder)
    heavy = job.folder/'heavy.request'
    was_heavy = heavy.exists()
    try:
        probe.phase('hardware', FARM_PROBE=path)
    finally:
        if not was_heavy:
            heavy.unlink(missing_ok=True)
            (job.folder/'heavy.ok').unlink(missing_ok=True)
    return json.loads(path.read_text())

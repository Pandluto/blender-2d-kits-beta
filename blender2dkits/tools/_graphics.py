"""Measure EEVEE graphics backends and rank only pixel-qualified, observed worker counts."""
import json
import time


def measure_pool(job, info, name, count, trial, hardware, pressure, duration=None, deadline=None):
    folder = job.folder / f'graphics-{name}-{count}'
    folder.mkdir()
    frames = info['frames']
    length = max(1, min(6 if duration is None else int((duration+5)/trial['seconds']*2)+1, len(frames)//count))
    procs = []
    readings = []
    peak = {}
    started = None
    window = None
    spill = False
    job.gate.wait()
    def check_deadline():
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('shot calibration budget exhausted')
    try:
        for i in range(count):
            check_deadline()
            if i:
                time.sleep(2)
            job.gate.wait()
            if pressure(hardware.sample()):
                raise RuntimeError('available memory dropped before backend calibration')
            dest = folder/str(i)
            block = frames[i*len(frames)//count: i*len(frames)//count+length]
            proc, log = job.start(f'{name}-scale-{i}', GPU_BACKEND=name,
                                  FRAMES=','.join(map(str, block)), FARM_OUTPUT=dest, EXIT_AFTER_RENDER=1,
                                  FARM_GRAPHICS_BARRIER=folder, FARM_USAGE=dest/'usage.json', FARM_METRICS=dest/'metrics',
                                  FARM_ANIMATION=int(trial['animation']))
            procs.append((proc, log, dest))
        while any(p.poll() is None for p, _, _ in procs):
            job.gate.poll()
            if any(p.returncode not in (0, None) for p, _, _ in procs):
                raise RuntimeError('backend calibration worker failed: ' + ' '.join(
                    log.read_text(encoding='utf-8', errors='replace')[-800:] for p, log, _ in procs if p.returncode))
            if started is None and not job.gate.paused and len(list(folder.glob('*.ready'))) == count:
                (folder/'go').touch()
                started = time.monotonic()
            if pressure(hardware.sample()):
                raise RuntimeError('available memory dropped during backend calibration')
            counters = hardware.processes([p.pid for p, _, _ in procs])
            for pid, row in counters.items():
                high = peak.setdefault(pid, {})
                for field in ('dedicated', 'shared', 'rss'):
                    if row.get(field) is not None:
                        high[field] = max(high.get(field, 0), row[field])
                if trial.get('shared') is not None and (row.get('shared') or 0) > trial['shared'] + 256*hardware.MiB:
                    spill = True
            if spill and duration is None:
                raise RuntimeError('shared GPU memory rose by more than 256 MiB during calibration')
            if duration and started and (spill or time.monotonic()-started >= duration):
                elapsed = time.monotonic()-started
                counts = [len(list(dest.glob(info['prefix']+'*.png'))) for _, _, dest in procs]
                window = dict(workers=count, frames=sum(counts), counts=counts, seconds=elapsed,
                              fpm=60*sum(counts)/elapsed, spill=spill, processes=peak)
                break
            check_deadline()
            time.sleep(.12)
        if window is not None:
            return window
        for proc, log, dest in procs:
            if proc.returncode:
                raise RuntimeError(log.read_text(encoding='utf-8', errors='replace')[-1000:])
            reading = json.loads((dest/'usage.json').read_text(encoding='utf-8'))
            if reading['backend'] != name:
                raise RuntimeError(f"Blender used {reading['backend']} for the requested {name} trial")
            if duration is None:
                job.remember(name, dest, [json.loads(line) for line in (dest/'metrics').read_text().splitlines()])
            readings.append(reading)
    finally:
        for proc, _, _ in procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            job.gate.owned.discard(proc.pid)
    start = min(r['work_start'] for r in readings)
    end = max(r['work_end'] for r in readings)
    overlap = min(r['work_end'] for r in readings) - max(r['work_start'] for r in readings)
    if overlap <= 0:
        raise RuntimeError('calibration workers did not render concurrently')
    return dict(workers=count, frames=length*count, seconds=end-start, overlap=overlap,
                fpm=60*length*count/(end-start), spill=spill, processes=peak)


def rank(rows, reference, override, serial, tolerance):
    for name, row in rows.items():
        row['eligible'] = row['max_difference'] <= tolerance
        row['measurements'] = {int(k): v for k, v in row['measurements'].items()}
        counts = [n for n in row['measurements'] if n <= row['allowed'] and (not serial or n == 1)]
        best = max(counts, key=lambda n: row['measurements'][n]['fpm'])
        row['workers'] = best
        row['predicted_fpm'] = row['measurements'][best]['fpm']
        row['speedup'] = row['predicted_fpm'] / row['measurements'][1]['fpm']
    if override:
        if override not in rows or not rows[override]['eligible']:
            raise ValueError(f'forced graphics backend {override} unavailable or exceeds pixel tolerance {tolerance}')
        return override
    return max((k for k in rows if rows[k]['eligible']), key=lambda k: (rows[k]['predicted_fpm'], k == reference))

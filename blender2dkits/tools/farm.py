#!/usr/bin/env python3
"""Probe the host, schedule a toolkit render, compare devices, or read a farm report."""
import argparse
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import hw, run, run_all, _graphics, _cpu, _selftest
else:
    import hw
    import run
    import run_all
    import _graphics
    import _cpu
    import _selftest

# The file protocol and user paths are shared with Blender, without importing bpy.
from blender2dkits import _render_jobs as jobs, env as kit_env

PREFIX = 'BLENDER2DKITS_'
POLICY, FALLBACK = _selftest.POLICY, _selftest.FALLBACK
LABELS = dict(cpu='CPU 核数', memory='内存', vram='显存', gpu='显卡占用', frames='帧数', maximum='进程上限')


def reserve(total):
    return max(4 * hw.GiB, total * .15)


def memory_pressure(sample):
    return sample['memory_available'] < reserve(sample['memory_total'])


def resource_caps(env):
    caps = {}
    for key in ('CORES', 'RAM_GB', 'VRAM_GB'):
        raw = env.get(PREFIX+'FARM_MAX_'+key)
        if raw is not None:
            value = int(raw) if key == 'CORES' else float(raw)
            if not 0 < value < float('inf'):
                raise ValueError(f'FARM_MAX_{key} must be positive')
            caps[key] = value
    return caps


def core_budget(machine):
    return min(machine['logical'], machine.get('caps', {}).get('CORES', machine['logical']))


def worker_count(machine, trial, frames, maximum):
    cards = machine['gpus']
    idle = 1 - (machine['cpu'] or 0)/100
    caps = machine.get('caps', {})
    ram = min(machine['memory_total'], caps.get('RAM_GB', float('inf')) * hw.GiB)
    free = min(ram, machine['memory_available'])
    cores = min(machine['logical'] * idle, core_budget(machine))
    limits = dict(cpu=int(cores * .9 / max(trial['cores'], .5)),
                  memory=int((free - reserve(ram)) /
                             (1.2 * trial['rss'])) if trial['rss'] else 1,
                  vram=None, gpu=None, frames=frames, maximum=maximum)
    for card, measured in zip(cards, trial['gpus']):
        delta = measured['delta']
        if delta and card['total'] is not None and card['used'] is not None:
            free_vram = min(card['total'] - card['used'], caps.get('VRAM_GB', float('inf'))*hw.GiB)
            n = int((free_vram - 1.5*hw.GiB) // (1.2*delta))
            limits['vram'] = min(limits['vram'], n) if limits['vram'] is not None else n
        util = measured['utilization']
        if util:
            n = 1 if util > 80 else int((90 - (card['utilization'] or 0)) // util)
            limits['gpu'] = min(limits['gpu'], n) if limits['gpu'] is not None else n
    if 'VRAM_GB' in caps and limits['vram'] is None:
        # An explicit VRAM ceiling cannot justify extra workers without a measured footprint.
        limits['vram'] = 1
    n = min(x for x in limits.values() if x is not None)
    return dict(workers=max(1, n), limits=limits, limiting=[k for k, v in limits.items() if v == n])


def estimate_mode(frames, workers, trial, prepare_seconds, minimum):
    # Preparation has already been paid for. Measure the cost of entering the same
    # scene twice (preparation and trial) to estimate finishing setup without running
    # the script's output tail twice. The tail is common to both alternatives.
    startup, teardown = trial['startup'], trial['teardown']
    setup = startup + teardown
    render = frames * trial['seconds']
    # With an initial VRAM allowance of one, a queue may later try two.
    workers = max(2, workers)
    stagger = 2 * (workers-1)
    # A cold asset bake in prepare is common to both routes. The warm trial
    # measures how long a subsequent Blender process takes to enter the scene.
    shared_prepare = max(0, prepare_seconds - setup)
    fixed = prepare_seconds - shared_prepare + setup + startup + stagger
    single = setup + render
    parallel = fixed + render/workers
    margin = .15 * fixed
    small = single <= fixed + margin
    serial = minimum <= 1 and (small or single <= parallel)
    reason = '任务太小，单进程更快' if serial else '使用进程队列'
    return dict(mode='serial' if serial else 'queue', reason=reason, estimated_serial_seconds=shared_prepare+single,
                estimated_parallel_seconds=shared_prepare+parallel, fixed_seconds=fixed, margin_seconds=margin,
                common_prepare_seconds=shared_prepare,
                prepare_seconds=prepare_seconds, finish_setup_seconds=setup, worker_startup_seconds=startup,
                stagger_seconds=stagger, minimum_workers=minimum)


def live_capacity(machine, sample, trial, own, own_cores, plan):
    # Free counters already exclude external applications. Add back only our running
    # workers to estimate a total worker budget, without charging external Blender twice.
    budget = dict(machine, **sample)
    budget['memory_available'] += sum(p['rss'] for p in own.values())
    budget['cpu'] = max(0, (sample['cpu'] or 0) - 100*own_cores/machine['logical'])
    budget['gpus'] = []
    for card, measured in zip(sample['gpus'], trial['gpus']):
        gpu = card.copy()
        if gpu['used'] is not None:
            gpu['used'] = max(0, gpu['used'] - sum(p.get('dedicated', measured['delta'] or 0) for p in own.values()))
        if gpu['utilization'] is not None:
            gpu['utilization'] = max(0, gpu['utilization'] - len(own)*(measured['utilization'] or 0))
        budget['gpus'].append(gpu)
    return worker_count(budget, trial, plan['limits']['frames'], plan['limits']['maximum'])


class VramSearch:
    """Compare one extra WDDM worker with the preceding steady throughput window."""
    window = jobs.PROFILE_WINDOW
    spill = 256 * hw.MiB

    def __init__(self, trial, events):
        self.trial, self.events = trial, events
        self.accepted = 0
        self.probe = None
        self.baseline = None
        self.rejected = None
        self.rejected_context = None
        self.shared = {}
        self.busy = []
        self.drop_since = None

    def observe(self, counters):
        if self.probe:
            for pid, usage in counters.items():
                value = usage.get('shared')
                if value is not None:
                    base = self.probe['shared_before'].get(pid, self.trial['shared'])
                    if base is not None:
                        self.shared[pid] = max(self.shared.get(pid, 0), value - base)

    def close(self, reason, now, done):
        p = self.probe
        seconds = now - p['start']
        rate = (done-p['done']) / max(.001, seconds)
        gain = rate / p['baseline_fps']
        self.events.append(dict(event='vram_result', workers=p['workers'], reason=reason, seconds=seconds,
                                baseline_fps=p['baseline_fps'], actual_fps=rate, gain=gain,
                                shared_growth=dict(self.shared)))
        self.probe = self.baseline = None
        if reason == 'faster':
            self.accepted = p['workers']
        elif reason in ('spill', 'no_gain', 'missing_counters'):
            self.rejected = p['workers']
            self.rejected_context = p['external'], p['budget']

    def target(self, cap, machine, sample, live, done, now, floor, minimum, available_work, paused, explore=False):
        limits = cap['limits']
        # Estimated utilization is an initial packing heuristic. A 45% solo GPU
        # can narrowly miss the nominal two-worker cutoff and still scale well.
        solo_load = max((g.get('utilization') or 0 for g in self.trial['gpus']), default=100)
        soft_gpu = solo_load < 75 and (limits['gpu'] is None or limits['gpu'] > 0)
        hard = min(v for k, v in limits.items()
                   if k != 'vram' and not (k == 'gpu' and soft_gpu) and v is not None)
        if 'VRAM_GB' in machine.get('caps', {}):
            # A declared machine size is a hard budget even when the physical card is larger.
            peak = max((g['delta'] or 0 for g in self.trial['gpus']), default=0)
            if peak:
                hard = min(hard, int((machine['caps']['VRAM_GB']*hw.GiB-1.5*hw.GiB) // (1.2*peak)))
        cards = sample['gpus']
        levels = [g['utilization'] for g in cards if g['utilization'] is not None]
        self.busy = (self.busy + [max(levels, default=100)])[-5:]
        busy = statistics.mean(self.busy)
        external = tuple(sorted(p['pid'] for p in sample.get('external_blender', [])))
        # Exclude our workers from the free-memory comparison so a game starting
        # outside Blender also invalidates the previous admission decision.
        free = min((g['total']-g['used'] for g in cards if g['total'] and g['used'] is not None), default=0)
        budget = free + sum(p.get('dedicated') or 0 for p in live.values())
        if self.rejected_context and (external != self.rejected_context[0] or budget > self.rejected_context[1]+512*hw.MiB):
            self.rejected = self.rejected_context = None
        spill = self.accepted and self.trial.get('shared') is not None and any(v.get('shared') is not None and
                                     v['shared'] - self.accepted_shared.get(pid, self.trial['shared']) > self.spill
                                     for pid, v in live.items())
        # Card-wide and WDDM per-PID samples are asynchronous, especially while
        # new contexts initialize. A single mismatched sample is not an external allocation.
        shortfall = self.accepted and budget < self.accepted_budget-512*hw.MiB
        self.drop_since = (now if self.drop_since is None else self.drop_since) if shortfall else None
        lower_budget = self.drop_since is not None and now-self.drop_since >= 5
        if self.accepted:
            reason = ('shared' if spill else 'limits' if hard < self.accepted else 'pause' if paused else
                      'external_blender' if external != self.accepted_external else 'free_vram' if lower_budget else None)
            if reason:
                self.events.append(dict(event='vram_reset', workers=floor, reason=reason, budget=budget,
                                        free_vram=free, limits=limits))
                self.accepted = 0
                self.baseline = None
        desired = max(floor, min(self.accepted, hard))
        if self.probe:
            p = self.probe
            if paused or hard < p['workers'] or p['external'] != external or budget < p['budget']-512*hw.MiB:
                self.close('resource_drop', now, done)
            elif max(self.shared.values(), default=0) > self.spill:
                self.close('spill', now, done)
            elif now-p['start'] >= self.window:
                observed = (len(self.shared) >= p['workers'] or
                            (p.get('within_estimate') and self.trial.get('shared') is None and len(live) >= p['workers']))
                rate = (done-p['done']) / (now-p['start'])
                reason = 'missing_counters' if not observed else ('faster' if rate >= 1.15*p['baseline_fps'] else 'no_gain')
                self.close(reason, now, done)
                if reason == 'faster':
                    self.accepted_external, self.accepted_budget = external, budget
                    self.accepted_shared = p['shared_before']
            else:
                return max(desired, p['workers'])
            return max(desired, self.accepted)
        within_estimate = explore and (limits['vram'] is None or desired < limits['vram'])
        if (paused or not available_work or budget < 1.5*hw.GiB
                or (not within_estimate and (limits['vram'] is None or desired < limits['vram'] or self.trial.get('shared') is None))
                or solo_load >= 75 or busy >= 75 or hard <= desired
                or self.rejected == desired+1):
            self.baseline = None
            return desired
        if len(live) < desired and minimum <= desired:
            self.baseline = None
            return desired
        if self.baseline is None or self.baseline[2] != desired:
            self.baseline = (now, done, desired)
        start, count, _ = self.baseline
        if minimum > desired and now == start:
            rate = desired/self.trial['seconds']
        elif len(live) >= desired and now-start >= self.window:
            rate = (done-count)/(now-start)
        else:
            return desired
        if rate > 0:
            self.probe = dict(workers=desired+1, start=now, done=done, baseline_fps=rate,
                              shared_before={p: v['shared'] for p, v in live.items() if v.get('shared') is not None},
                              budget=budget, external=external, within_estimate=within_estimate)
            self.shared = {}
            self.events.append(dict(event='vram_probe', workers=desired+1, baseline_fps=rate))
            return desired+1
        return desired


def read_json(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write_baselines(paths, baselines):
    jobs.write_json(kit_env.baselines_path(kit_env.ensure_home(paths)), baselines)


def cache_key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


class RenderFailure(RuntimeError):
    """A Blender child exited unsuccessfully."""


class Gate:
    def __init__(self, folder):
        self.folder = folder
        self.heavy = False
        self.owned = set()
        self.checked = -1e9
        self.paused = False
        self.since = None

    def poll(self):
        heavy = (self.folder / 'heavy.request').exists()
        now = time.monotonic()
        if heavy == self.heavy and now - self.checked < 30:
            return
        self.checked, self.heavy = now, heavy
        cmd = run_all.hook_command('CYCLES' if heavy else 'EEVEE')
        route_env = jobs.route_env(cmd, len(self.owned))
        self.paused = bool(cmd and subprocess.run(cmd, shell=True, env=route_env, capture_output=True).returncode)
        pause = self.folder / 'PAUSE'
        if self.paused:
            pause.touch()
            self.since = self.since or now
            if now - self.since >= float(os.getenv(PREFIX+'HOOK_TIMEOUT', 1800)):
                raise RuntimeError(f'render gate timed out: {cmd}')
        else:
            self.since = None
            pause.unlink(missing_ok=True)
            if heavy:
                (self.folder / 'heavy.ok').touch()

    def wait(self):
        self.poll()
        while self.paused:
            time.sleep(.5)
            self.poll()


class Job:
    repo = run.REPO
    blocks = staticmethod(jobs.blocks)

    def __init__(self, script, args, folder):
        self.folder = folder
        self.gate = Gate(folder)
        self.env = run.build_env()
        for name in ('FRAMES', 'QUEUE', 'EXIT_AFTER_RENDER', 'SKIP_EXISTING'):
            self.env.pop(PREFIX+name, None)
        self.env.update(BLENDER2DKITS_PRE_RENDER_HOOK='off', BLENDER2DKITS_FARM_GATE=str(folder))
        self.exe = run.find_blender()
        self.cmd = [str(self.exe), '-b', '--factory-startup', '--python-exit-code', '1', '-P', str(script), '--', *args]
        self.products = {}
        self.retained = {}
        self.logs = []
        self.timings = {}
        self.events = []
        self.samples = []
        self.launch_times = {}

    def start(self, name, **opts):
        env = dict(self.env, **{PREFIX+k: str(v) for k, v in opts.items()})
        log = self.folder / f'{len(self.logs)}-{name}.log'
        with log.open('wb') as stream:
            flags = run.thread_args(env) + run.graphics_args(env)
            if run.supports_qos(self.exe):
                flags += ['--qos', 'high']
            cmd = [self.cmd[0], *flags, *self.cmd[1:]]
            flags = subprocess.NORMAL_PRIORITY_CLASS if sys.platform == 'win32' else 0
            proc = subprocess.Popen(cmd, env=env, stdout=stream, stderr=subprocess.STDOUT, creationflags=flags)
        self.gate.owned.add(proc.pid)
        self.logs.append(log)
        return proc, log

    def phase(self, name, monitor=False, **opts):
        self.gate.wait()
        start = time.monotonic()
        self.launch_times[name] = start
        proc, log = self.start(name, **opts)
        readings = []
        next_sample = next_pid = start
        prepare_peak = {}
        inspect_prepare = bool(opts.get('FARM_SHORT'))
        try:
            while proc.poll() is None:
                self.gate.poll()
                if monitor and time.monotonic() >= next_sample:
                    snap = hw.sample()
                    snap['sample_time'] = time.monotonic()
                    readings.append((snap, hw.processes([proc.pid]).get(proc.pid, {})))
                    if inspect_prepare:
                        new_peak = accumulate_usage(dict(prepare_peak), readings[-1][1])
                        if new_peak != prepare_peak:
                            jobs.write_json(self.folder/'prepare-peak.json',new_peak)
                            prepare_peak = new_peak
                        inspect_prepare = not (self.folder/'profile-decision.json').exists()
                    if name == 'serial' or (name == 'prepare' and (self.folder/'short-decision.json').exists()):
                        snap.update(seconds=round(time.monotonic()-start, 3), workers=0,
                                    external_blender=hw.blender_processes([proc.pid]))
                        self.samples.append(snap)
                    next_sample = time.monotonic() + .5
                    next_pid = time.monotonic() + .1
                elif monitor and time.monotonic() >= next_pid:
                    readings.append((dict(gpus=[], sample_time=time.monotonic()), hw.processes([proc.pid]).get(proc.pid, {})))
                    next_pid = time.monotonic() + .1
                time.sleep(.035)
            if proc.returncode:
                raise RenderFailure(log.read_text(encoding='utf-8', errors='replace')[-4000:])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            self.gate.owned.discard(proc.pid)
        self.timings[name] = time.monotonic() - start
        return readings

    def prepare(self, profile=None, machine=None, maximum=1):
        manifest = self.folder / 'manifest.json'
        options = {}
        if profile:
            path = self.folder/'short-profile.json'
            free = [g['total']-g['used'] for g in machine['gpus'] if g['total'] and g['used'] is not None]
            caps = machine['caps']
            if 'VRAM_GB' in caps:
                free.append(caps['VRAM_GB']*hw.GiB)
            ram = min(machine['memory_total'],caps.get('RAM_GB',float('inf'))*hw.GiB)
            rows = [{k:r[k] for k in ('shot','backend','workers','fpm')} for r in profile['measurements']
                    if r['result'] in ('通过','参考')]
            jobs.write_json(path,dict(plans=profile['plans'], rows=rows, maximum=maximum,
                                      free_ram=min(machine['memory_available'],ram),ram_reserve=reserve(ram),
                                      free_vram=min(free) if free else None))
            # Start with the fastest single-process graphics backend when both
            # resolution classes agree; the script will supply its actual dimensions.
            preferred = set()
            for bucket in ('1080p','4k'):
                candidates = [r for r in rows if r['shot']==bucket and r['workers']==1]
                if candidates:
                    preferred.add(max(candidates,key=lambda r:r['fpm'])['backend'])
            if len(preferred)==1 and preferred <= {'vulkan','opengl'}:
                options['GPU_BACKEND'] = preferred.pop()
            options.update(FARM_SHORT=path,FARM_LAUNCH=time.perf_counter())
        self.prepare_readings = self.phase('prepare', monitor=bool(profile), FRAMES='none', EXIT_AFTER_RENDER=1,
                                           FARM_MANIFEST=manifest, FARM_NATIVE_INFO=self.folder/'native.json', **options)
        info = read_json(manifest)
        if not info or not info['frames']:
            raise ValueError('script must call core.render with at least one frame')
        self.env[PREFIX+'FARM_EXPECT'] = str(manifest)
        if info['engine'] == 'CYCLES':
            (self.folder/'heavy.request').touch()
        else:
            (self.folder/'heavy.request').unlink(missing_ok=True)
            (self.folder/'heavy.ok').unlink(missing_ok=True)
        info['frames'] = list(dict.fromkeys(info['frames']))
        info['native_backend'] = read_json(self.folder/'native.json')
        return info

    def trial(self, info, machine, variant='default', reference=None):
        root = self.folder / ('profile-' + variant)
        root.mkdir(exist_ok=True)
        frames = info['frames']
        selected = list(dict.fromkeys([frames[0], frames[len(frames)//2], frames[-1]]))
        start = hw.sample()
        if len(frames) > 2 and frames[1] == frames[0]+1:
            selected = list(dict.fromkeys([frames[0], frames[1], *selected]))
        metrics = root / 'trial.jsonl'
        readings = self.phase('trial', monitor=True, FRAMES=','.join(map(str, selected)), EXIT_AFTER_RENDER=1,
                              FARM_OUTPUT=root / 'trial', FARM_METRICS=metrics, FARM_BACKEND_REFERENCE=reference or '')
        rows = [json.loads(line) for line in metrics.read_text().splitlines()]
        if len(rows) != len(selected):
            raise RuntimeError('trial did not write the selected frames')
        reference_rows = rows
        verification = root/'animation.jsonl'
        usage_path = root/'animation-usage.json'
        # GPU allocators can grow across a block. Measure a real contiguous run as
        # well as the sparse reference frames and never discard either observed peak.
        wanted = set(selected) | set(max(jobs.blocks(frames, 8), key=len))
        native_frames = [f for f in frames if f in wanted]
        animated = self.phase('animation', monitor=True, FRAMES=','.join(map(str, native_frames)),
                              FARM_COMPARE_FRAMES=','.join(map(str, selected)), FARM_BACKEND_REFERENCE=reference or '',
                              FARM_ANIMATION=1, EXIT_AFTER_RENDER=1, FARM_OUTPUT=root/'animation',
                              FARM_METRICS=verification, FARM_REFERENCE=root/'trial', FARM_USAGE=usage_path)
        checked = [json.loads(line) for line in verification.read_text().splitlines()]
        compared = [r for r in checked if 'max' in r]
        if [r['frame'] for r in compared] != [r['frame'] for r in rows]:
            raise RuntimeError('animation calibration wrote a different frame list')
        equivalent = all(r['max'] == 0 for r in compared)
        if equivalent:
            rows, readings = checked, readings + animated
            readings.append((dict(gpus=[], sample_time=time.monotonic()), read_json(usage_path, {})))
        warm = rows[1:] or rows
        cards = []
        dedicated = max((p.get('dedicated', 0) for _, p in readings), default=0)
        for i, card in enumerate(start['gpus']):
            samples = [s['gpus'][i] for s, _ in readings if i < len(s['gpus'])]
            used = [g['used'] for g in samples if g['used'] is not None]
            warm_cards = [s['gpus'][i] for s, _ in readings if i < len(s['gpus'])
                          and any(r['start'] <= s['sample_time'] <= r['end'] for r in warm)]
            util = [g['utilization'] for g in (warm_cards or samples) if g['utilization'] is not None]
            delta = max(0, max(used)-card['used']) if used and card['used'] is not None else None
            cards.append(dict(delta=dedicated or delta, source='WDDM dedicated' if dedicated else 'card delta',
                              utilization=max(1, statistics.mean(util) - (card['utilization'] or 0)) if util else None))
        # The still trial starts its timer before baking. Animation prepares an
        # entire block before render_pre, and its validation decodes PNGs afterwards.
        # Neither cost belongs in the fixed process startup/shutdown estimate.
        launch = self.launch_times['trial']
        startup = max(0, reference_rows[0]['start'] - launch)
        teardown = max(0, launch + self.timings['trial'] - reference_rows[-1]['end'])
        work = sum(r['seconds']+r.get('setup_seconds', 0) for r in warm)
        usage = read_json(usage_path, {})
        frame_wall = statistics.mean(r.get('block_seconds_per_frame', r['seconds']) for r in rows)
        self.remember(usage.get('backend'), root/('animation' if equivalent else 'trial'), rows)
        return dict(backend=usage.get('backend'), frame_wall_seconds=frame_wall,
                    cross_max=max((r.get('backend_max', 0) for r in (compared if equivalent else reference_rows)), default=0),
                    animation=equivalent, max_pixel_difference=max(r['max'] for r in compared),
                    still_seconds=sum(r['seconds'] for r in reference_rows),
                    animation_seconds=sum(r['seconds']+r.get('setup_seconds', 0) for r in checked), startup=startup, teardown=teardown,
                    seconds=work/len(warm), cores=sum(r['cpu_seconds']+r.get('setup_cpu_seconds', 0) for r in warm)/work,
                    shared=max((p['shared'] for _, p in readings if p.get('shared') is not None), default=None),
                    rss=max((p.get('peak_rss', p.get('rss', 0)) for _, p in readings), default=0), gpus=cards, frames=rows)

    def remember(self, backend, folder, rows):
        found = self.products.setdefault(backend, {})
        for row in rows:
            found.setdefault(row['frame'], (folder, row))

    def retain(self, info, backend):
        out = Path(info['out'])
        out.mkdir(parents=True, exist_ok=True)
        for frame, (source, record) in self.products.get(backend, {}).items():
            name = f"{info['prefix']}{frame:04d}.png"
            temp = out/f'.{name}.{os.getpid()}.tmp'
            try:
                shutil.copyfile(source/name, temp)
                temp.replace(out/name)
            finally:
                temp.unlink(missing_ok=True)
            self.retained[frame] = dict(record, calibration=True)
            jobs.write_json(self.folder/f'{frame}.done', self.retained[frame])

    def serial(self, machine, trial, inline=None):
        metrics = self.folder/'serial.jsonl'
        if inline:
            readings = self.prepare_readings
            self.timings['serial'] = max(.001, self.timings['prepare'] - inline['prepare_seconds'])
            self.timings['prepare'] = inline['prepare_seconds']
        else:
            readings = self.phase('serial', monitor=True, FARM_SERIAL=1, FARM_METRICS=metrics,
                                  FARM_ANIMATION=int(trial['animation']), FARM_RETAINED=','.join(map(str,self.retained)))
        rows = [json.loads(line) for line in metrics.read_text().splitlines()] if metrics.exists() else []
        records = dict(self.retained)
        records.update({r['frame']:r for r in rows})
        usage = {}
        for _, sample in readings:
            accumulate_usage(usage, sample)
        if inline:
            usage['backend'] = read_json(self.folder/'native.json')
        return dict(processes=[dict(pid=rows[0]['pid'], **usage)] if rows else [], started=0, peak_workers=0,
                    final_target=0, frames=[records[f] for f in self.frame_order])

    def render(self, info, plan, trial, machine, minimum=1, pair=None):
        frames = info['frames']
        queue = self.folder
        original = plan['workers']
        target = max(min(original,minimum), plan.get('selftest_start',original))
        observed = dict(trial, gpus=[card.copy() for card in trial['gpus']])
        size = max(1, min(30, max(8, round(5 / trial['seconds'])), math.ceil(len(frames)/max(target, minimum))))
        if not trial.get('animation', True):
            size = 1
        remaining = [f for f in frames if f not in getattr(self, 'retained', {})]
        if minimum > 1 and remaining:
            size = min(size, math.ceil(len(remaining)/minimum))
        chunks = list(jobs.blocks(remaining, size))
        def pending():
            return [chunk for chunk in chunks if not (queue/f'{chunk[0]}.claim').exists()
                    and any(not (queue/f'{f}.done').exists() for f in chunk)]

        live = {}
        helper = None
        extra = 0
        helped = False
        started = crashes = peak = 0
        usage = {}
        next_process_sample = 0
        t0 = last_check = next_sample = next_launch = time.monotonic()
        prior_done = 0
        prior_rate = None
        hill_cap = plan.get('throughput_limit', plan['limits']['maximum'])
        previous_cpu = {}
        launch_delays = []
        launch_stamps = {}
        previous_time = t0
        recovery = 0
        adjustment_done = False
        low = False
        stalled = None
        search = VramSearch(observed, self.events)

        if plan.get('validated_workers'):
            search.accepted = plan['validated_workers']
            search.accepted_budget = min((g['total']-g['used'] for g in machine['gpus']
                                          if g['total'] and g['used'] is not None), default=0)
            search.accepted_external = tuple(sorted(p['pid'] for p in machine.get('external_blender', [])))
            search.accepted_shared = {}

        def retire(pid):
            proc, _ = live.pop(pid)
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            self.gate.owned.discard(pid)
            accumulate_usage(usage[pid], read_json(queue/f'{pid}.usage', {}))
            backend = read_json(queue/f'{pid}.backend')
            if backend:
                usage[pid]['backend'] = backend
            jobs.release(queue, pid, idle=not live)
            for f in frames:
                part = Path(info['out']) / f".{info['prefix']}{f:04d}.{pid}.part.png"
                part.unlink(missing_ok=True)
                (Path(info['out'])/f".k2d-{pid}-{info['prefix']}{f:04d}.png").unlink(missing_ok=True)

        try:
            while True:
                self.gate.poll()
                now = time.monotonic()
                for pid, (proc, log) in list(live.items()):
                    if proc.poll() is not None:
                        if proc.returncode:
                            crashes += 1
                            self.events.append(dict(event='crash', pid=pid, exit=proc.returncode))
                        retire(pid)
                        if crashes > max(2, original):
                            raise RuntimeError('workers repeatedly failed:\n'+log.read_text(encoding='utf-8', errors='replace')[-4000:])
                if helper not in live:
                    helper = None
                done = sum(1 for _ in queue.glob('*.done'))
                if done == len(frames) and not live:
                    if search.probe:
                        search.close('shot_finished', now, done)
                    break
                if now >= next_process_sample:
                    counters = hw.processes(live)
                    search.observe(counters)
                    for pid, sample in counters.items():
                        accumulate_usage(usage[pid], sample)
                        observed['rss'] = max(observed['rss'], usage[pid]['peak_rss'])
                        if sample.get('dedicated'):
                            for card in observed['gpus']:
                                card['delta'] = max(card['delta'] or 0, sample['dedicated'])
                    next_process_sample = now + .25
                if now >= next_sample:
                    snap = hw.sample()
                    snap.update(seconds=round(now-t0, 3), workers=len(live), completed=done)
                    self.samples.append(snap)
                    snap['external_blender'] = hw.blender_processes(live)
                    ram = min(snap['memory_total'], machine.get('caps', {}).get('RAM_GB', float('inf')) * hw.GiB)
                    available = min(snap['memory_available'], ram-sum(p['rss'] for p in counters.values()))
                    low = memory_pressure(dict(memory_total=ram, memory_available=available))
                    own_cores = sum(max(0, v['cpu_seconds'] - previous_cpu.get(p, v['cpu_seconds']))
                                    for p, v in counters.items()) / max(.01, now-previous_time)
                    previous_cpu = {p: v['cpu_seconds'] for p, v in counters.items()}
                    previous_time = now
                    for pid, launched in list(launch_stamps.items()):
                        ready_at = read_json(queue/f'{pid}.active')
                        if ready_at is not None:
                            launch_delays.append(max(0,ready_at-launched))
                            del launch_stamps[pid]
                    cap = live_capacity(machine, snap, observed, counters, own_cores, plan)
                    safe_floor = min(minimum, cap['limits']['memory'], cap['limits']['vram']
                                     if cap['limits']['vram'] is not None else minimum)
                    desired = max(1, safe_floor, min(hill_cap, cap['workers']))
                    desired = search.target(cap, machine, snap, counters, done, now, desired, minimum,
                                            done < len(frames) and bool(pending()), low or self.gate.paused,
                                            explore=plan.get('budget_truncated',False))
                    extra = int(bool(pair and desired == 1 and cap['limits']['memory'] >= 2 and not low and
                                     (helper or available > reserve(ram)+1.2*pair['cpu_rss'])))
                    if helper and not extra:
                        retire(helper)
                        helper = None
                    if low:
                        desired = max(1, min(desired, len(live)-1))
                    if desired < target or (low and live):
                        target, recovery = desired, 0
                        if live and (low or len(live) > target+extra):
                            retire(next(reversed(live)))
                        self.events.append(dict(event='memory' if low else 'resource_drop', workers=target,
                                                limiting=cap['limiting'], available=snap['memory_available']))
                    elif desired > target:
                        recovery += 1
                        if recovery >= 2 or search.probe:
                            target += 1
                            recovery = 0
                            self.events.append(dict(event='resource_recovery', workers=target))
                    else:
                        recovery = 0
                        if len(live) > target+extra:
                            retire(next(reversed(live)))
                    stalled = (stalled or now) if low and not live else None
                    if stalled and now-stalled > 30:
                        raise RuntimeError('insufficient available memory for one worker')
                    next_sample = now + 1
                if self.gate.paused or low:
                    last_check, prior_done = now, done
                elif now-last_check >= 30 and not plan.get('profile') and not adjustment_done and not (search.probe or search.accepted):
                    rate = (done-prior_done)/(now-last_check)
                    predicted = target/trial['seconds']
                    if prior_rate is not None:
                        if rate < prior_rate:
                            hill_cap = plan.get('throughput_limit', plan['limits']['maximum'])
                            target = min(cap['workers'], target+1)
                        adjustment_done = True
                    elif rate < .75*predicted and target > max(1, minimum):
                        prior_rate = rate
                        target -= 1
                        hill_cap = target
                        if len(live) > target+extra:
                            retire(next(reversed(live)))
                    self.events.append(dict(event='throughput', actual_fps=rate, predicted_fps=predicted, workers=target))
                    last_check, prior_done = now, done
                if not self.gate.paused and not low and len(live) < target+extra and now >= next_launch:
                    unclaimed = pending()
                    # Existing processes can drain this work while a new one builds
                    # the scene. Use actual first-ready times as soon as they exist.
                    delay = statistics.median(launch_delays) if launch_delays else trial.get('startup',0)
                    spare = sum(len(block) for block in unclaimed)
                    can_help = (not live or minimum > len(live) or
                                spare * trial['seconds'] > delay * len(live))
                    if unclaimed and can_help:
                        options = dict(FARM_BLOCK=size, FARM_ANIMATION=int(trial.get('animation', True)))
                        if getattr(self, 'retained', {}):
                            options['FRAMES'] = ','.join(map(str,remaining))
                        if minimum > 1:
                            options.update(FARM_START_TOGETHER=1, FARM_RESERVED_START=1)
                        if 'thread_trial' in plan:
                            options['THREADS'] = plan['thread_trial']['chosen']
                        cpu_worker = extra and not helper and len(live) == target
                        if cpu_worker:
                            options.update(DEVICE='CPU', COMPOSITOR='CPU', THREADS=pair['threads']['cpu'])
                        elif extra:
                            options.update(THREADS=pair['threads']['gpu'])
                        proc, log = self.start('worker', QUEUE=queue, EXIT_AFTER_RENDER=1, **options)
                        if cpu_worker:
                            helper, helped = proc.pid, True
                        live[proc.pid] = (proc, log)
                        launch_stamps[proc.pid] = now
                        usage[proc.pid] = dict(pid=proc.pid, dedicated=None, shared=None,
                                               requested_backend=getattr(self,'env',{}).get(PREFIX+'GPU_BACKEND'))
                        started += 1
                        peak = max(peak, len(live))
                        next_launch = now + 2
                    elif not live and done < len(frames):
                        jobs.release(queue, -1, idle=True)
                        if not pending():
                            raise RuntimeError('queue stalled with incomplete frames')
                if minimum > 1 and not (queue/'start').exists():
                    ready = sum((queue/f'{pid}.ready').exists() for pid in live)
                    if ready >= min(minimum, len(remaining)) and not low:
                        assignments = {}
                        for pid, block in zip((p for p in live if (queue/f'{p}.ready').exists()), chunks):
                            if jobs.claim(queue, block[0], owner=pid):
                                assignments[str(pid)] = block[0]
                        jobs.write_json(queue/'start', assignments)
                    elif now-t0 > 60 and target < min(minimum,len(remaining)):
                        raise RuntimeError('available resources no longer admit the requested concurrent launch')
                time.sleep(.1)
        finally:
            for pid in list(live):
                retire(pid)
        self.timings['workers'] = time.monotonic()-t0
        return dict(**(dict(cpu_helper_used=helped) if pair else {}), block_size=size, processes=list(usage.values()), started=started, peak_workers=peak, final_target=target,
                    frames=[read_json(queue / f'{f}.done') for f in frames])

    def audit_log(self):
        """The `keyframe_check.pre_render` lines the script printed (prepare / serial stage), deduplicated."""
        lines = []
        for log in self.logs:
            for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
                if '[blender2dkits] keyframe_check' in line:
                    text = line.split('[blender2dkits] keyframe_check', 1)[1].rstrip()
                    if text not in lines:
                        lines.append(text)
        return lines

    def device_log(self):
        records = []
        for log in self.logs:
            if log.name.split('-', 1)[1] not in ('prepare.log', 'worker.log', 'serial.log', 'finish.log', 'default.log'):
                continue
            for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
                if '[blender2dkits] devices ' in line:
                    row = dict(item.split('=', 1) for item in line.split('devices ', 1)[1].split())
                    if row not in records:
                        records.append(row)
        return records


def accumulate_usage(record, sample):
    for field in ('cpu_seconds', 'dedicated', 'shared'):
        if sample.get(field) is not None:
            record[field] = max(record.get(field) or 0, sample[field])
    record['peak_rss'] = max(record.get('peak_rss', 0), sample.get('peak_rss', sample.get('rss', 0)))
    if sample.get('backend'):
        record['backend'] = sample['backend']
    return record


def utilization(samples):
    values = dict(cpu=[], memory_used=[], gpu=[], vram_used=[])
    for row in samples:
        values['cpu'].append(row['cpu'])
        values['memory_used'].append(row['memory_used'])
        for field, metric in [('gpu', 'utilization'), ('vram_used', 'used')]:
            readings = [g[metric] for g in row['gpus'] if g[metric] is not None]
            values[field].append(max(readings, default=None))
    summary = {}
    for key, vals in values.items():
        known = [x for x in vals if x is not None]
        summary[key] = dict(mean=statistics.mean(known), peak=max(known)) if known else dict(mean=None, peak=None)
    return summary


def warnings(report):
    devices, usage = report['devices'], report['utilization']
    messages = []
    if any(d['cycles'] == 'CPU' and d['engine'] == 'CYCLES' for d in devices):
        messages.append('Cycles 使用了 CPU。')
    if (report['machine']['gpus'] or report['blender']['devices']) and any(d['compositor'] == 'CPU' for d in devices):
        messages.append('检测到显卡，合成器使用了 CPU。')
    if all(usage[k]['mean'] is not None and usage[k]['mean'] < 40 for k in ('cpu', 'gpu')):
        messages.append('CPU 和显卡的平均占用均低于 40%，可能还有其他瓶颈。')
    baseline = report['baseline_fpm']
    if baseline and report['frames_per_minute'] < .7 * baseline:
        messages.append('总吞吐比基准低 30% 以上。')
    return messages


def summary(r):
    if r.get('default_device'):
        return POLICY + '\n\n' + r['reason'] + '\n'
    plan = r['plan']
    limits = '，'.join(f'{LABELS[k]} {v if v is not None else "未测得"}' for k, v in plan['limits'].items())
    reason = '、'.join(LABELS[k] for k in plan['limiting'])
    m = r['machine']
    decision = r['decision']
    lines = [r.get('policy', POLICY), '# 智能渲染报告', '', f"{m['host']}，{m['logical']} 个逻辑核，内存 {m['memory_total']/hw.GiB:.1f} GiB。",
             '显卡：' + ('、'.join(g['name'] for g in m['gpus']) or '无独显监测数据') + '。',
             f"资源允许 {plan['workers']} 个进程，限制项为{reason}。{decision['reason']}。", limits,
             f"预计单进程 {decision['estimated_serial_seconds']:.2f} 秒，多进程 {decision['estimated_parallel_seconds']:.2f} 秒。"
             f"实际启动 {r['render']['started']} 个队列进程。",
             f"{len(r['render']['frames'])} 帧，总用时 {r['elapsed']:.2f} 秒，含准备和收尾 {r['frames_per_minute']:.2f} 帧/分钟。",
             f"渲染阶段 {r['render_fpm']:.2f} 帧/分钟，平均每帧渲染 {r['mean_frame_seconds']:.3f} 秒。",
             '设备：' + '；'.join(f"{d['engine']} / {d['cycles']} / 合成器 {d['compositor']}" for d in r['devices']) + '。']
    seen = {p['pid']: p for row in [dict(external_blender=m.get('probe_external_blender', [])), m, *r['timeline']] for p in row.get('external_blender', [])}
    lines.append('其他 Blender 进程：' + ('、'.join(str(p) for p in seen) or '无') + '。')
    if m.get('caps'):
        lines.append('模拟上限：' + '，'.join(f'{k}={v}' for k, v in m['caps'].items()) + '。')
    for field, label, unit in [('cpu', 'CPU', '%'), ('gpu', '显卡', '%'), ('memory_used', '已用内存', 'GiB'),
                               ('vram_used', '已用显存', 'GiB')]:
        data = r['utilization'][field]
        scale = hw.GiB if unit == 'GiB' else 1
        if data['mean'] is not None:
            lines.append(f"{label}平均 {data['mean']/scale:.1f} {unit}，峰值 {data['peak']/scale:.1f} {unit}。")
    if r.get('selftest'):
        h = r['selftest']
        lines.append(f"参照自测：{_selftest.NAMES[h['bucket']]} 用 {h['backend']}、{h['workers']} 个进程，"
                     f"{h['fpm']:.1f} 帧/分。" + ('已按本镜头估算选择方案。' if plan.get('profile') else '本场景另行校准。'))
        if r.get('selected_backend'):
            lines.append(f"本镜头选用 {r['selected_backend']}，{decision['reason']}。")
        if plan.get('prepare_peak'):
            peak = plan['prepare_peak']
            lines.append(f"准备进程实测 RSS 峰值 {peak.get('peak_rss',0)/hw.MiB:.1f} MiB，"
                         f"专用显存峰值 {peak.get('dedicated',0)/hw.MiB:.1f} MiB。")
    if r.get('cpu_benchmark'):
        speed = r['cpu_benchmark']['short']
        if speed.get('cpu_to_gpu'):
            lines.append(f"可选基准：{speed['backend']} 吞吐为 CPU 的 {speed['cpu_to_gpu']:.2f} 倍。")
        if 'thread_trial' in plan:
            lines.append(f"可选线程校准：{plan['thread_trial']}。")
    graphics = r.get('graphics_backend')
    if graphics:
        options = []
        for name, row in graphics['candidates'].items():
            options.append(f"{name} 显存估算 {row['limits']['vram']} 个，综合资源允许 {row['allowed']} 个，"
                           f"选用 {row['workers']} 个的实测吞吐 {row['predicted_fpm']:.1f} 帧/分，"
                           f"最大像素差 {row['max_difference']:.1f}/255" + ('（超过容差，排除）' if not row['eligible'] else ''))
        reason = '用户指定' if graphics['override'] else ('按单进程帧时选择' if graphics['single_process'] else '按并发实测选择')
        lines.append(f"图形后端：{graphics['chosen']}（{reason}）。" + '。'.join(options) + '。')
        for name, failure in graphics['failures'].items():
            lines.append(f"后端 {name} 无法校准：{failure}")
    for p in r['render']['processes']:
        backend = p.get('backend') or ('请求 '+p['requested_backend']+'，实际读数缺失' if p.get('requested_backend') else '未采集')
        vram = '无读数' if p.get('dedicated') is None else f"{p['dedicated']/hw.MiB:.1f} MiB"
        shared = '无读数' if p.get('shared') is None else f"{p['shared']/hw.MiB:.1f} MiB"
        lines.append(f"PID {p['pid']}，图形接口 {backend}：内存峰值 {p['peak_rss']/hw.MiB:.1f} MiB，专用显存峰值 {vram}，"
                     f"共享显存峰值 {shared}，CPU {p.get('cpu_seconds', 0):.3f} 秒。")
    if not r['trial']['animation']:
        lines.append(f"校准帧最大像素差 {r['trial']['max_pixel_difference']}/255，已沿用逐帧渲染。")
    for event in r['adjustments']:
        if event['event'] == 'vram_result':
            reasons = dict(faster='保留', spill='共享显存上涨，退回', no_gain='吞吐提升不足，退回',
                           missing_counters='缺少共享显存读数，退回', resource_drop='可用资源下降，退回',
                           shot_finished='任务结束，观察时间不足')
            growth = max(event['shared_growth'].values(), default=0) / hw.MiB
            lines.append(f"显存试探 {event['workers']} 个进程，{event['seconds']:.1f} 秒，吞吐比 {event['gain']:.2f}，"
                         f"每进程最大共享显存增量 {growth:.1f} MiB。{reasons[event['reason']]}。")
    if r.get('keyframe_check'):
        lines.append('出片前曲线检查（keyframe_check，默认只提示、不拦渲染）：\n' + '\n'.join('- ' + x.strip() for x in r['keyframe_check']))
    for w in r['warnings']:
        lines.append('警告：' + w)
    return '\n\n'.join(lines) + '\n'


def graphics_profile(job, info, machine, key, args, tolerance, hint=None):
    """Keep the active Blender backend as the pixel reference, including on Metal-only hosts."""
    override = job.env.pop(PREFIX+'GPU_BACKEND', '').lower()
    path = hw.CACHE / f'graphics-{cache_key(key, "scale-v2")}.json'
    cache = read_json(path)
    reused = cache is not None and args.command != 'bench'
    if not reused:
        seed = (hint or {}).get('backend')
        seeded = None
        if seed in ('opengl','vulkan') and seed != info.get('native_backend') and not override:
            job.env[PREFIX+'GPU_BACKEND'] = seed
            try:
                seeded = job.trial(info, machine, 'seed')
            except RenderFailure:
                pass
            job.env.pop(PREFIX+'GPU_BACKEND', None)
        default = job.trial(info, machine, reference=job.folder/'profile-seed'/'trial' if seeded else None)
        reference = default['backend'] or 'default'
        trials, failures = {reference: default}, {}
        alternatives = {'vulkan': 'opengl', 'opengl': 'vulkan'}
        job.env[PREFIX+'FARM_NATIVE_BACKEND'] = reference
        alternate = alternatives.get(reference)
        if seeded and seeded['backend'] == alternate:
            seeded['cross_max'], default['cross_max'] = default['cross_max'], 0
            trials[alternate] = seeded
        elif alternate:
            job.env[PREFIX+'GPU_BACKEND'] = alternate
            try:
                other = job.trial(info, machine, alternate, job.folder/'profile-default'/'trial')
                if other['backend'] == alternate:
                    trials[alternate] = other
                else:
                    failures[alternate] = f"Blender used {other['backend']}"
            except RenderFailure as exc:
                failures[alternate] = str(exc)
        job.env.pop(PREFIX+'GPU_BACKEND', None)
        cache = dict(reference=reference, trials=trials, failures=failures, measurements={})
    reference, trials = cache['reference'], cache['trials']
    job.env[PREFIX+'FARM_NATIVE_BACKEND'] = reference
    machine.update(hw.sample())
    maximum = getattr(args, 'max_workers', 16)
    minimum = getattr(args, 'min_workers', 1)
    plans = {name: worker_count(machine, trial, len(info['frames']), maximum) for name, trial in trials.items()}
    solo = min((t for t in trials.values() if t['cross_max'] <= tolerance), key=lambda t: t['seconds'])
    count = max(p['workers'] for p in plans.values())
    serial = maximum == 1 or (args.command != 'bench' and estimate_mode(len(info['frames']), count, solo,
                              job.timings['prepare'], minimum)['mode'] == 'serial')
    rows = {}
    for name, trial in trials.items():
        allowed = plans[name]['workers']
        samples = cache['measurements'].setdefault(name, {})
        samples['1'] = dict(workers=1, fpm=60/trial['frame_wall_seconds'])
        row = dict(allowed=allowed, limits=plans[name]['limits'], seconds=trial['frame_wall_seconds'],
                   peak_dedicated=max((card['delta'] or 0 for card in trial['gpus']), default=0),
                   max_difference=trial['cross_max'], measurements=samples, failures=[])
        rows[name] = row
        if serial or name not in ('vulkan', 'opengl') or trial['cross_max'] > tolerance or (override and name != override):
            continue
        counts = list(range(2, allowed+1))
        preferred = (hint or {}).get('workers')
        if hint and name == hint['backend'] and preferred in counts:
            counts.remove(preferred)
            counts.insert(0,preferred)
        for n in counts:
            if str(n) in samples:
                continue
            machine.update(hw.sample())
            if worker_count(machine, trial, len(info['frames']), maximum)['workers'] < n:
                row['failures'].append(f'{n}: available resources fell before the trial')
                break
            try:
                samples[str(n)] = _graphics.measure_pool(job, info, name, n, trial, hw, memory_pressure)
            except RuntimeError as exc:
                row['failures'].append(f'{n}: {exc}')
                break
    chosen = _graphics.rank(rows, reference, override, serial, tolerance)
    jobs.write_json(path, cache)
    if chosen in ('vulkan', 'opengl'):
        job.env[PREFIX+'GPU_BACKEND'] = chosen
    return (dict(chosen=chosen, reference=reference, override=override or None, single_process=serial,
                 tolerance=tolerance, candidates=rows, failures=cache['failures']), trials[chosen], reused, path)


def profile_trial(reference, bucket, hint, machine, startup):
    rows = [r for r in reference['measurements'] if r['shot'] == bucket and r['backend'] == hint['backend']]
    single = next(r for r in rows if r['workers'] == 1)
    peaks = [p.get('rss', 0) for row in rows for p in row.get('observations', {}).get('processes', {}).values()]
    memory = single.get('rss') or max(peaks, default=0)
    if not memory:
        memory = max(hw.GiB, single.get('dedicated') or 0)
    seconds = 60/single['fpm']
    return dict(backend=hint['backend'], seconds=seconds, frame_wall_seconds=seconds,
                startup=startup, teardown=0, animation=True, frames=[], cores=single.get('cores') or 1,
                rss=memory, shared=single.get('shared'), gpus=[
                    dict(delta=single.get('dedicated'), utilization=single.get('gpu_utilization'),
                         source='selftest') for _ in machine['gpus']])


def execute(args, passthru):
    script = args.script.resolve()
    if not script.is_file():
        raise ValueError(f'script not found: {script}')
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='k2d-farm-') as temp:
        job = Job(script, passthru, Path(temp))
        job.gate.wait()
        machine = hw.machine()
        machine['caps'] = resource_caps(os.environ)
        hardware = hw.blender_devices(job.exe, job.env)
        reference = _selftest.check(job.exe,job.env,hardware) if args.command == 'run' else None
        nvidia = any(k in hardware['devices'] for k in ('OPTIX', 'CUDA'))
        manual = job.env.get(PREFIX+'DEVICE', job.env.get(PREFIX+'CYCLES_DEVICE','')).upper()
        allow_cpu = nvidia and (args.allow_cpu or manual in ('CPU','HYBRID'))
        if not nvidia:
            job.env.update(BLENDER2DKITS_DEVICE='CPU', BLENDER2DKITS_COMPOSITOR='CPU')
        elif not allow_cpu:
            job.env.setdefault(PREFIX+'COMPOSITOR','GPU')
        use_profile = bool(reference and not allow_cpu)
        inline_ok = use_profile and args.min_workers == 1 and not job.env.get(PREFIX+'GPU_BACKEND') and not manual
        info = job.prepare(reference if inline_ok else None, machine, getattr(args,'max_workers',1))
        job.frame_order = info['frames']
        inline = read_json(job.folder/'short-decision.json')
        measured_decision = read_json(job.folder/'profile-decision.json')
        original_hint = reference['plans'].get(_selftest.bucket(info)) if reference else None
        hint = original_hint
        if measured_decision:
            hint = dict(original_hint,backend=measured_decision['backend'],workers=measured_decision['workers'],
                        fpm=measured_decision['fpm'],seconds=60/measured_decision['fpm'])
        if hint and info['engine']=='CYCLES' and not manual and hint['backend'] in ('OPTIX','CUDA'):
            job.env[PREFIX+'DEVICE'] = hint['backend']
        machine_id = [machine[k] for k in ('host', 'platform', 'logical', 'memory_total')]
        machine_id += [[(g['name'], g['total']) for g in machine['gpus']], hardware]
        key = cache_key('gpu-only-1', hashlib.sha256(script.read_bytes()).hexdigest(), passthru, machine_id, info['resolution'],
                        info['frames'], info['engine'], machine['caps'],
                        manual, job.env.get(PREFIX+'COMPOSITOR'), allow_cpu, job.env.get(PREFIX+'DEVICE'))
        cpu_bench = None
        if allow_cpu:
            path = hw.CACHE / f'cpu-{key}.json'
            cpu_bench = read_json(path)
            if cpu_bench is None or args.command == 'bench':
                cpu_bench = dict(short=_cpu.short(job, machine, hardware),
                                 scene=_cpu.profile(job, info, hardware, machine, getattr(args, 'tolerance', 1)))
                jobs.write_json(path, cpu_bench)
            best = cpu_bench['scene']['best']
            for key_name, field in [('DEVICE','device'),('COMPOSITOR','compositor')]:
                if best.get(field):
                    job.env.setdefault(PREFIX+key_name, best[field])
        graphics = graphics_path = None
        selected_profile = None
        if hint and use_profile:
            bucket = _selftest.bucket(info)
            chosen = hint['backend']
            override = job.env.get(PREFIX+'GPU_BACKEND') if 'EEVEE' in info['engine'] else manual
            if override and override not in ('GPU', chosen):
                match = next((r for r in reference['measurements'] if r['shot']==bucket and r['workers']==1 and
                              r['backend']==override and r['result'] in ('通过','参考')), None)
                if not match:
                    raise ValueError(f'{override} has no passing self-test result in {bucket}')
                chosen = override
                hint = dict(hint,backend=chosen,workers=1,fpm=match['fpm'],seconds=60/match['fpm'])
            if nvidia and 'EEVEE' in info['engine']:
                job.env[PREFIX+'GPU_BACKEND'] = chosen
                job.env[PREFIX+'FARM_NATIVE_BACKEND'] = info.get('native_backend') or ''
            elif info['engine']=='CYCLES':
                job.env[PREFIX+'DEVICE'] = chosen
            selected_profile = hint
            startup = inline['prepare_seconds'] if inline else job.timings['prepare']
            trial = profile_trial(reference,bucket,hint,machine,startup)
            if measured_decision:
                peak = measured_decision['prepare_peak']
                trial['rss'] = max(trial['rss'],peak.get('peak_rss',0))
                for card in trial['gpus']:
                    card['delta'] = max(card['delta'] or 0,peak.get('dedicated',0))
            reused = True
        elif nvidia and 'EEVEE' in info['engine']:
            tolerance = getattr(args, 'tolerance', None)
            if tolerance is None:
                tolerance = read_json(hw.CACHE / f'tolerance-{key}.json', 1)
            graphics, trial, reused, graphics_path = graphics_profile(job, info, machine, key, args, tolerance, hint)
        if (graphics and reused and not graphics['single_process'] and graphics['chosen'] != graphics['reference']):
            job.phase('backend_prepare', FRAMES='none', EXIT_AFTER_RENDER=1)
        trial_path = hw.CACHE / f'trial-{key}.json'
        if graphics is None and not selected_profile:
            trial = read_json(trial_path)
            reused = trial is not None and args.command != 'bench'
            if not reused:
                trial = job.trial(info, machine)
                jobs.write_json(trial_path, trial)
        if args.command == 'bench':
            if graphics:
                jobs.write_json(hw.CACHE / f'tolerance-{key}.json', tolerance)
            print(json.dumps(dict(**(dict(cpu_benchmark=cpu_bench) if cpu_bench else {}), engine=info['engine'], devices=job.device_log(), graphics_backend=graphics,
                                  seconds=trial['seconds'], peak_rss=trial['rss'], gpu=trial['gpus']),
                             ensure_ascii=False, indent=2))
            return
        machine.update(hw.sample())
        machine['probe_external_blender'] = machine['external_blender']
        machine['external_blender'] = hw.blender_processes()
        maximum = args.max_workers
        if selected_profile:
            truncated = selected_profile['backend'] in selected_profile.get('budget_truncated_backends', ())
            if truncated and measured_decision:
                maximum = min([maximum, *measured_decision['prepare_limits'].values()])
            elif not truncated:
                maximum = min(maximum, max(args.min_workers, selected_profile['workers']))
        plan = worker_count(machine, trial, len(info['frames']), maximum)
        if selected_profile:
            plan['profile'] = True
            allowed = min(v for k,v in plan['limits'].items() if v is not None and k!='vram')
            # A self-test count above the VRAM estimate has already passed the
            # shared-memory and throughput checks. Reuse it on comparable free VRAM.
            def free_vram(cards):
                return min((g['total']-g['used'] for g in cards if g['total'] and g['used'] is not None),default=0)
            if (not measured_decision and trial.get('shared') is not None and 'VRAM_GB' not in machine['caps'] and
                    free_vram(machine['gpus']) >= free_vram(reference['machine']['gpus'])-512*hw.MiB):
                plan['validated_workers'] = max(1,min(selected_profile['workers'], allowed))
                plan['workers'] = max(plan['validated_workers'], plan['workers'])
            plan['budget_truncated'] = truncated
            plan['throughput_limit'] = min(maximum, max(args.min_workers, selected_profile['workers']))
            plan['workers'] = min(plan['workers'], plan['throughput_limit'])
            if measured_decision:
                plan['prepare_limits'] = measured_decision['prepare_limits']
                plan['prepare_peak'] = measured_decision['prepare_peak']
        if graphics and not graphics['single_process']:
            picked = graphics['candidates'][graphics['chosen']]
            plan['formula_workers'] = plan['workers']
            if picked['workers'] < picked['allowed']:
                plan['throughput_limit'] = picked['workers']
            plan['workers'] = min(plan['workers'], picked['workers'])
        if hint:
            plan['selftest_start'] = max(1, min(plan['workers'],hint['workers']))
        minimum = args.min_workers if nvidia else 1
        if minimum > 1:
            hard = [args.max_workers, len(info['frames']), core_budget(machine), plan['limits']['memory']]
            vram = plan['limits']['vram']
            if vram is not None and minimum > vram:
                # A requested second worker is one measured experiment at a time.
                # Shared memory telemetry is mandatory for going beyond the estimate.
                hard.append(max(1, vram) + int(trial.get('shared') is not None))
                if 'VRAM_GB' in machine['caps']:
                    peak = max((g['delta'] or 0 for g in trial['gpus']), default=0)
                    if peak:
                        hard.append(int((machine['caps']['VRAM_GB']*hw.GiB-1.5*hw.GiB) // (1.2*peak)))
                hard.append(plan['limits']['cpu'])
                load = max((g['utilization'] or 0 for g in trial['gpus']), default=100)
                if load >= 75 and plan['limits']['gpu'] is not None:
                    hard.append(plan['limits']['gpu'])
            if min(hard) < minimum:
                raise ValueError(f'--min-workers {minimum} exceeds current admission limits: {plan["limits"]}, hard bounds {hard}')
            plan['recommended_workers'] = plan['workers']
            plan['workers'] = max(minimum if vram is None else min(minimum, vram), plan['workers'])
        job.retain(info, trial['backend'])
        decision = measured_decision or estimate_mode(len(info['frames']), plan['workers'], trial, job.timings['prepare'], minimum)
        if selected_profile and not measured_decision:
            serial = minimum == 1 and (maximum == 1 or decision['estimated_serial_seconds'] <= decision['estimated_parallel_seconds'])
            decision.update(mode='serial' if serial else 'queue', source='selftest',
                            reason='自测推荐单进程' if serial else '采用自测推荐的并发方案')
        if graphics and graphics['single_process'] and minimum == 1:
            decision.update(mode='serial', reason='任务太小，单进程更快' if args.max_workers > 1 else '单进程上限')
        if not nvidia:
            decision.update(mode='serial', reason=FALLBACK)
        if decision['mode'] == 'serial':
            render = job.serial(machine, trial, inline)
            stage = 'serial'
        else:
            pair = None
            if allow_cpu:
                plan['thread_trial'] = _cpu.tune(job, info, machine, max(minimum, plan['workers']), trial)
                candidate = cpu_bench['scene']['pair']
                if (candidate and candidate['eligible'] and plan['limits']['gpu'] == 1
                        and args.max_workers >= 2 and len(info['frames']) >= 2):
                    pair = candidate
            render = job.render(info, plan, trial, machine, minimum, pair)
            stage = 'workers'
        if any(not (Path(info['out'])/f"{info['prefix']}{f:04d}.png").is_file() for f in info['frames']):
            raise RuntimeError('a worker output disappeared before postprocessing')
        if stage == 'workers':
            job.phase('finish', SKIP_EXISTING=1, FARM_FINISH=1)
        # Reuse observed steady-state footprints on subsequent runs of the same job.
        learned = dict(trial, gpus=[card.copy() for card in trial['gpus']])
        for worker in render['processes']:
            learned['rss'] = max(learned['rss'], worker['peak_rss'])
            if worker.get('dedicated'):
                for card in learned['gpus']:
                    card['delta'] = max(card['delta'] or 0, worker['dedicated'])
                    card['source'] = 'WDDM dedicated'
        if graphics_path:
            profile = read_json(graphics_path)
            profile['trials'][graphics['chosen']] = learned
            jobs.write_json(graphics_path, profile)
        elif not selected_profile:
            jobs.write_json(trial_path, learned)
        elapsed = time.monotonic()-start
        baseline_key = cache_key(str(script), info['resolution'], machine_id)
        paths = kit_env.resolve_home(job.env.get(kit_env.HOME_ENV))
        baselines = read_json(kit_env.baselines_path(paths), {})
        old = baselines.get(baseline_key, {}).get('frames_per_minute')
        count = len(info['frames'])
        report = dict(policy=POLICY if nvidia else FALLBACK, **(dict(cpu_benchmark=cpu_bench) if cpu_bench else {}), script=str(script), args=passthru, scene=info, machine=machine, blender=hardware, trial=trial,
                      graphics_backend=graphics, selected_backend=(selected_profile['backend'] if selected_profile else trial['backend']),
                      retained_frames=sorted(job.retained), trial_cached=reused, devices=job.device_log(), keyframe_check=job.audit_log(), plan=plan, render=render, decision=decision, stages=job.timings,
                      timeline=job.samples, utilization=utilization(job.samples), adjustments=job.events, elapsed=elapsed,
                      mean_frame_seconds=statistics.mean(row['seconds'] for row in render['frames']),
                      frames_per_minute=60*count/elapsed, render_fpm=60*count/job.timings[stage],
                      worker_fpm=60*count/job.timings['workers'] if stage == 'workers' else None, baseline_fpm=old)
        if hint:
            report['selftest'] = dict(bucket=_selftest.bucket(info), fingerprint=reference['fingerprint_id'], **original_hint)
        report['warnings'] = warnings(report)
        out = Path(info['out'])
        jobs.write_json(out / 'farm_report.json', report)
        md = summary(report)
        (out/'farm_report.md').write_text(md, encoding='utf-8')
        print(md)
        if args.update_baseline:
            baselines[baseline_key] = dict(script=str(script), resolution=info['resolution'], host=machine['host'],
                                           frames_per_minute=report['frames_per_minute'])
            write_baselines(paths, baselines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos = argv.index('--') if '--' in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('selftest').add_argument('--quick',action='store_true',help='run the same bounded first-use profile')
    probe_cmd = sub.add_parser('probe')
    probe_cmd.add_argument('--allow-cpu', action='store_true')
    run_cmd = sub.add_parser('run')
    run_cmd.add_argument('script', type=Path)
    run_cmd.add_argument('--min-workers', type=int, default=1, help='force queue execution when greater than 1')
    run_cmd.add_argument('--max-workers', type=int, default=16)
    run_cmd.add_argument('--update-baseline', action='store_true')
    bench_cmd = sub.add_parser('bench')
    bench_cmd.add_argument('script', type=Path)
    bench_cmd.add_argument('--tolerance', type=float, default=1, help='maximum absolute channel difference (0-255)')
    for command in (run_cmd, bench_cmd):
        command.add_argument('--allow-cpu', action='store_true', help='enable retained CPU comparisons and thread tuning')
    sub.add_parser('report').add_argument('out', type=Path)
    args = parser.parse_args(argv[:pos])
    if args.command == 'selftest':
        env = run.build_env()
        env['BL_LAB_ROOT'] = str(run.PARENT)
        _selftest.run(kit_env.resolve_home(), run.find_blender(), env, Job, worker_count, memory_pressure,
                      resource_caps, jobs.write_json, args.quick, repo=run.REPO)
    elif args.command == 'report':
        path = args.out / 'farm_report.json'
        print(summary(read_json(path)))
    elif args.command == 'probe':
        m = hw.machine()
        m['caps'] = resource_caps(os.environ)
        hardware = hw.blender_devices(run.find_blender(), run.build_env())
        nvidia = any(k in hardware['devices'] for k in ('OPTIX', 'CUDA'))
        print(POLICY if nvidia else FALLBACK, flush=True)
        if args.allow_cpu and nvidia:
            with tempfile.TemporaryDirectory() as root:
                job = Job(run.REPO/'tools'/'_probe_scene.py', [], Path(root))
                m['cpu_benchmark'] = _cpu.short(job, m, hardware)
        print(json.dumps(dict(**m, blender=hardware), ensure_ascii=False, indent=2))
    else:
        if getattr(args, 'max_workers', 1) < 1 or getattr(args, 'tolerance', 0) < 0:
            parser.error('max-workers must be positive and tolerance nonnegative')
        if args.command == 'run' and not 1 <= args.min_workers <= args.max_workers:
            parser.error('min-workers must be positive and no greater than max-workers')
        execute(args, argv[pos+1:])


if __name__ == '__main__':
    main()

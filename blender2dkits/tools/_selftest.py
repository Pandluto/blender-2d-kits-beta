"""A machine-local render profile. Host-side code has no mandatory third-party dependencies."""
import csv
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

if __package__:
    from . import hw, _graphics
else:
    import hw, _graphics

if not __package__ or __package__ == 'tools':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from blender2dkits import __version__, env as kit_env

POLICY = '渲染默认只用 N 卡（3D 光追走 OptiX/CUDA，2D 和合成走显卡）；CPU 渲染代码保留但默认不用，只在没有 N 卡时兜底，未调优。'
FALLBACK = '没有检测到 N 卡：走 CPU 兜底路径（保留代码，未调优）'
MISSING = '还没做首次自测：先运行 python tools/farm.py selftest'
STALE = '自测场景、硬件、驱动或 Blender 有变化，或报告不完整，请重跑 selftest'
NAMES = {'1080p':'2D 1080p','4k':'2D 4K','3d':'3D 光追 4K'}
SCENE_VERSION = 2  # Core blur only. Profiles for the old glow scene are incompatible.


def fingerprint(exe, env, hardware=None):
    rows = hw.command(['nvidia-smi','--query-gpu=name,driver_version,memory.total','--format=csv,noheader,nounits'])
    cards = sorted((dict(model=r[0].strip(),driver=r[1].strip(),vram_mib=int(r[2].strip()) if r[2].strip().isdigit() else None)
                    for r in csv.reader(rows.splitlines()) if len(r)==3), key=lambda c:c['model'])
    hardware = hardware or hw.blender_devices(exe, env)
    if not cards:
        names = sorted({name for values in hardware['devices'].values() for name in values})
        cards = [dict(model=name,driver=None,vram_mib=None) for name in names]
    return dict(cards=cards, blender=hardware['version'], scene_version=SCENE_VERSION)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:16]


def _valid_plans(plans, measurements):
    """Check the rows used by farm.Job.prepare and profile_trial before enabling fast startup."""
    if not isinstance(plans, dict) or plans.keys() != NAMES.keys() or not isinstance(measurements, list):
        return False

    def nonnegative(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    passing = {}
    seen = set()
    for row in measurements:
        if not isinstance(row, dict) or not isinstance(row.get('result'), str):
            return False
        shot, backend, workers = row.get('shot'), row.get('backend'), row.get('workers')
        allowed = ('OPTIX', 'CUDA', 'CPU') if shot == '3d' else ('vulkan', 'opengl', 'EEVEE')
        if shot not in NAMES or backend not in allowed or type(workers) is not int or workers < 1:
            return False
        key = shot, backend, workers
        if key in seen:
            return False
        seen.add(key)
        for field in ('rss', 'cores', 'dedicated', 'shared', 'gpu_utilization'):
            if row.get(field) is not None and not nonnegative(row[field]):
                return False
        observations = row.get('observations', {})
        if not isinstance(observations, dict) or not isinstance(observations.get('processes', {}), dict):
            return False
        for process in observations.get('processes', {}).values():
            if not isinstance(process, dict) or not nonnegative(process.get('rss', 0)):
                return False
        if row['result'] in ('通过', '参考'):
            if not nonnegative(row.get('fpm')) or not row['fpm']:
                return False
            passing[key] = row['fpm']

    # A pool can be selected only when the same backend also has a single-worker trial.
    for shot, backend, _ in passing:
        if (shot, backend, 1) not in passing:
            return False
    for shot, plan in plans.items():
        if not isinstance(plan, dict) or type(plan.get('workers')) is not int:
            return False
        if not nonnegative(plan.get('fpm')) or passing.get((shot, plan.get('backend'), plan['workers'])) != plan['fpm']:
            return False
        if not isinstance(plan.get('budget_truncated_backends', []), list):
            return False
    return True


def status(paths, current=None):
    """Check the local report, optionally comparing it with live hardware."""
    md, data = kit_env.selftest_paths(paths)
    if not md.is_file() or not data.is_file():
        return None, MISSING
    try:
        report = json.loads(data.read_text(encoding='utf-8'))
        fp = report['fingerprint']
        if (fp['scene_version'] == SCENE_VERSION and (current is None or fp == current)
                and report['fingerprint_id'] == digest(fp) and _valid_plans(report['plans'], report['measurements'])):
            return report, ''
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        pass
    return None, STALE


def check(exe, env, hardware=None):
    paths = kit_env.resolve_home(env.get(kit_env.HOME_ENV))
    current = fingerprint(exe,env,hardware) if kit_env.selftest_paths(paths)[1].is_file() else None
    report, message = status(paths,current)
    if message and env.get('BLENDER2DKITS_SELFTEST_HINT','').lower() not in ('off','0'):
        print(message,flush=True)
    return report


def bucket(info):
    if info['engine'] == 'CYCLES':
        return '3d'
    w,h,p = info['resolution']
    return '4k' if w*h*(p/100)**2 > 1920*1080 else '1080p'


def markdown(r):
    m = r['machine']
    fp = r['fingerprint']
    gpu = '、'.join(c['model']+'，驱动 '+str(c['driver'] or '未知')+'，显存 '+str(c['vram_mib'] or '未知')+' MiB' for c in fp['cards']) or '未检测到独显'
    lines = [r['policy'],'','# 首次渲染自测','',
             f"{r['date']}，用时 {r['elapsed']:.1f} 秒。指纹 `{r['fingerprint_id']}`。",
             f"{m['host']}，{gpu}。内存 {m['memory_total']/hw.GiB:.1f} GiB，{m['physical']} 个物理核，{m['logical']} 个逻辑核。",
             f"{fp['blender']}，工具包 `{r['kit_version']}`。",'',
             '| 场景 | 后端 | 进程 | 秒/帧(1) | 帧/分 | 专用/共享峰值 MiB(2) | 最大通道差 /255 | 结果 |',
             '|---|---|---:|---:|---:|---:|---:|---|']
    for row in r['measurements']:
        mem = '/'.join('未知' if row[k] is None else f"{row[k]/hw.MiB:.0f}" for k in ('dedicated','shared'))
        diff = '—' if row.get('difference') is None else f"{row['difference']:.0f}"
        seconds = f"{60/row['fpm']:.3f}" if row['fpm'] else '—'
        fpm = f"{row['fpm']:.1f}" if row['result'] in ('通过','参考') else '—'
        lines.append(f"| {NAMES[row['shot']]} | {row['backend']} | {row['workers']} | {seconds} | {fpm} | {mem} | {diff} | {row['result']} |")
    lines.extend(['','(1) 多进程按总耗时除以总完成帧数。(2) 各进程中最高的按 PID 采样值。','',
                  '| 推荐方案 | 后端 | 进程 | 预计秒/帧 | 预计帧/分 | 限制项 |','|---|---|---:|---:|---:|---|'])
    for shot,p in r['plans'].items():
        lines.append(f"| {NAMES[shot]} | {p['backend']} | {p['workers']} | {p['seconds']:.3f} | {p['fpm']:.1f} | {p['limit']} |")
    lines.extend(['','3D 每帧耗时随场景内容差别很大。这个数只代表本机光追能力，具体项目的速度需要单独实测。'])
    for note in r.get('notes',[]):
        lines.append(note)
    return '\n'.join(lines)+'\n'


def publish(paths, report, write_json):
    target, data = kit_env.selftest_paths(kit_env.ensure_home(paths))
    md = target.with_name(f'.RENDER_SELFTEST.{os.getpid()}.tmp')
    md.write_text(markdown(report),encoding='utf-8')
    md.replace(target)
    write_json(data,report)


def single(job, shot, backend, reference, nvidia):
    dest = job.folder/backend
    frames = (10 if nvidia else 2) if shot=='3d' else 4
    options = dict(FRAMES=f'1-{frames}',FARM_ANIMATION=1,FARM_OUTPUT=dest,EXIT_AFTER_RENDER=1,
                   FARM_METRICS=dest/'metrics',FARM_USAGE=dest/'usage.json',FARM_VALIDATE_SHOT=1)
    if shot == '3d':
        options['DEVICE'] = backend
    elif nvidia:
        options['GPU_BACKEND'] = backend
    if reference:
        options['FARM_REFERENCE'] = reference
    base = hw.sample()
    readings = job.phase('selftest-'+backend,monitor=True,**options)
    usage = json.loads((dest/'usage.json').read_text())
    actual = usage.get('backend')
    if shot!='3d' and nvidia and actual != backend:
        raise RuntimeError(f'{backend} 启动后实际使用 {actual}')
    if shot=='3d' and not any('cycles='+backend+' ' in line for line in job.logs[-1].read_text(encoding='utf-8',errors='replace').splitlines()):
        raise RuntimeError(f'Cycles 未使用 {backend}')
    records = [json.loads(v) for v in (dest/'metrics').read_text().splitlines()]
    if len(records)!=frames or records[0].get('contrast',0)<8:
        raise RuntimeError('standard scene produced incomplete or blank frames')
    seconds = statistics.mean(r['block_seconds_per_frame'] for r in records)
    samples = [p for _,p in readings]+[usage]
    def peak(field):
        return max((p[field] for p in samples if p.get(field) is not None),default=None)
    dedicated, shared = peak('dedicated'), peak('shared')
    cards = []
    for i,g in enumerate(base['gpus']):
        snapshots = [s['gpus'][i] for s,_ in readings if len(s['gpus'])>i and
                     any(r['start']<=s['sample_time']<=r['end'] for r in records)]
        readings_gpu = [v['utilization'] for v in snapshots if v['utilization'] is not None]
        values = [s['gpus'][i]['used'] for s,_ in readings if len(s['gpus'])>i and s['gpus'][i]['used'] is not None]
        delta = max(0,max(values)-(g['used'] or 0)) if values else None
        cards.append(dict(delta=dedicated or delta,utilization=statistics.mean(readings_gpu) if readings_gpu else None))
    trial = dict(seconds=seconds, shared=shared,rss=peak('peak_rss') or peak('rss') or 0,
                 cores=sum(r['cpu_seconds'] for r in records)/(frames*seconds),gpus=cards,animation=True)
    diff = max((r.get('max',0) for r in records),default=0)
    row = dict(shot=shot,backend=backend,workers=1,fpm=60/seconds,dedicated=dedicated,shared=shared,
               difference=diff,result='参考' if reference is None else ('通过' if diff<=1 else '像素超差'),
               frames=frames, seconds=seconds*frames, contrast=records[0]['contrast'], rss=trial['rss'], cores=trial['cores'],
               gpu_utilization=max((g['utilization'] or 0 for g in cards),default=None))
    return dest, row, trial


def _kit_version(repo):
    # npm installs may be nested inside an unrelated project checkout.
    if not (repo/'.git').exists():
        return __version__
    git = ['git', '--no-optional-locks', '-C', str(repo)]
    revision = hw.command([*git, 'rev-parse', '--short=12', 'HEAD'])
    if revision and hw.command([*git, 'status', '--porcelain', '--untracked-files=normal']):
        revision += ' (dirty)'
    return revision or __version__


def run(paths, exe, env, job_type, worker_count, pressure, resource_caps, write_json, quick=False, *, repo):
    start = time.monotonic()
    hardware = hw.blender_devices(exe,env)
    nvidia = any(k in hardware['devices'] for k in ('OPTIX','CUDA'))
    machine = hw.machine()
    machine['caps'] = resource_caps(env)
    fp = fingerprint(exe,env,hardware)
    revision = _kit_version(repo)
    report = dict(policy=POLICY if nvidia else FALLBACK,date=datetime.now().astimezone().isoformat(timespec='seconds'),
                  machine=machine,kit_version=revision,fingerprint=fp,fingerprint_id=digest(fp),tolerance=1,
                  measurements=[],plans={},notes=[],quick=quick)
    with tempfile.TemporaryDirectory(prefix='k2d-selftest-') as tmp:
        for shot in ('3d','1080p','4k'):
            shot_start = time.monotonic()
            if shot == '1080p':
                # Split the remaining four-minute envelope once. Each 2D shot
                # owns its allocation, including time to measure both backends.
                shot_budget = max(0, (240 - (shot_start-start) - 4)/2)
            folder = Path(tmp)/shot
            folder.mkdir()
            job = job_type(repo/'tools'/'_selftest_scene.py',[str(folder/'output'),shot],folder)
            job.env['BL_LAB_ROOT'] = str(repo.parent)
            for key in ('DEVICE','CYCLES_DEVICE','COMPOSITOR','GPU_BACKEND','THREADS'):
                job.env.pop('BLENDER2DKITS_'+key,None)
            if not nvidia:
                job.env.update(BLENDER2DKITS_DEVICE='CPU',BLENDER2DKITS_COMPOSITOR='CPU')
            info = job.prepare()
            names = (['OPTIX','CUDA'] if shot=='3d' else ['vulkan','opengl']) if nvidia else (['CPU'] if shot=='3d' else ['EEVEE'])
            if shot=='3d' and nvidia:
                names = [name for name in names if name in hardware['devices']]
            tested = []
            truncated = []
            reference = None
            for index, name in enumerate(names):
                if shot != '3d':
                    deadline = shot_start + shot_budget * (index+1)/len(names)
                try:
                    dest,row,trial = single(job,shot,name,reference,nvidia)
                except RuntimeError as exc:
                    report['notes'].append(f"{NAMES[shot]} {name} 未通过校准：{str(exc)[-300:]}")
                    continue
                reference = reference or dest
                report['measurements'].append(row)
                if row['difference']>1:
                    continue
                best = row
                sample = dict(machine,**hw.sample())
                plan = worker_count(sample,trial,len(info['frames']),16)
                labels = {'cpu':'CPU 场景计算','memory':'内存','vram':'显存','gpu':'显卡占用','maximum':'进程上限','frames':'帧数'}
                limit = '、'.join(labels[k] for k in plan['limiting'])
                if shot=='3d' or not nvidia:
                    limit += '（3D 单进程）' if nvidia else '（CPU 兜底单进程）'
                else:
                    for count in range(2,17):
                        sample.update(hw.sample())
                        limits = worker_count(sample,trial,len(info['frames']),16)['limits']
                        warm = max((g['utilization'] or 0 for g in trial['gpus']),default=0)
                        if count > min(limits['cpu'],limits['memory']) or count > (limits['gpu'] or 1) and warm >= 75:
                            break
                        if limits['vram'] is not None and count>limits['vram'] and (trial['shared'] is None or
                                'VRAM_GB' in machine['caps'] or warm>=75):
                            break
                        try:
                            sample_run = _graphics.measure_pool(job,info,name,count,trial,hw,pressure,duration=21,
                                                                deadline=deadline)
                        except TimeoutError:
                            truncated.append(name)
                            limit = '自测预算截断，运行时可继续试探'
                            report['notes'].append(f'{NAMES[shot]} {name} 在自测时间预算内完成到 {count-1} 个进程。')
                            break
                        except RuntimeError as exc:
                            report['notes'].append(f"{NAMES[shot]} {name} {count} 进程停止试探：{str(exc)[-200:]}")
                            break
                        peaks = list(sample_run['processes'].values())
                        def maximum(k):
                            return max((p[k] for p in peaks if p.get(k) is not None),default=None)
                        shared = maximum('shared')
                        gain = sample_run['fpm']/best['fpm']
                        result = '共享显存上涨' if sample_run['spill'] else ('通过' if gain>=1.15 else '吞吐提升不足 15%')
                        if (result == '通过' and limits['vram'] is not None and count > max(1, limits['vram'])
                                and sample_run['seconds'] < 20):
                            result = '超出显存估算，观察不足 20 秒'
                        if count>max(1,limits['vram'] or 0) and (len(peaks)<count or any('shared' not in p for p in peaks)):
                            result = '缺少共享显存读数'
                        multi = dict(shot=shot,backend=name,workers=count,fpm=sample_run['fpm'],dedicated=maximum('dedicated'),
                                     shared=shared,difference=row['difference'],result=result,gain=gain,observations=sample_run)
                        report['measurements'].append(multi)
                        if result != '通过':
                            limit = '再多开会挤进共享显存' if sample_run['spill'] else limit+'；并发吞吐未达标'
                            break
                        best = multi
                tested.append(dict(backend=name,workers=best['workers'],fpm=best['fpm'],seconds=60/best['fpm'],limit=limit))
            if not tested:
                raise RuntimeError(f'{NAMES[shot]} 没有通过像素检查的方案：'+str(report['notes']))
            report['plans'][shot] = max(tested,key=lambda x:x['fpm'])
            report['plans'][shot]['budget_truncated_backends'] = truncated
    order = list(NAMES)
    report['measurements'].sort(key=lambda r:order.index(r['shot']))
    report['plans'] = {key:report['plans'][key] for key in order}
    report['elapsed'] = time.monotonic()-start
    publish(paths,report,write_json)
    print(markdown(report),flush=True)
    return report

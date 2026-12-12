"""Host hardware and process counters. Byte counts are bytes, CPU times are seconds."""
import csv
import ctypes as ct
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

GiB = 1024 ** 3
MiB = 1024 ** 2
CACHE = Path(tempfile.gettempdir()) / 'blender2dkits_farm'


def command(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=20)
        return result.stdout.strip() if result.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


def memory():
    if psutil:
        m = psutil.virtual_memory()
        return m.total, m.available
    if sys.platform == 'win32':
        class Status(ct.Structure):
            _fields_ = [('size', ct.c_uint32), ('load', ct.c_uint32)] + [
                (name, ct.c_uint64) for name in ('total', 'available', 'page', 'free_page', 'virtual', 'free_virtual', 'ex')]
        m = Status()
        m.size = ct.sizeof(m)
        if not ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(m)):
            raise ct.WinError()
        return m.total, m.available
    if sys.platform == 'darwin':
        total = int(command(['sysctl', '-n', 'hw.memsize']))
        vm = command(['vm_stat'])
        page = int(re.search(r'page size of (\d+)', vm)[1])
        return total, page * sum(int(n) for n in re.findall(r'Pages (?:free|inactive|speculative):\s*(\d+)', vm))
    fields = dict(re.findall(r'^(\w+):\s+(\d+) kB', Path('/proc/meminfo').read_text(), re.M))
    return int(fields['MemTotal']) * 1024, int(fields.get('MemAvailable', fields['MemFree'])) * 1024


@lru_cache(maxsize=1)
def physical_cores():
    if psutil:
        return psutil.cpu_count(logical=False)
    if sys.platform == 'darwin':
        return int(command(['sysctl', '-n', 'hw.physicalcpu']))
    if sys.platform == 'win32':
        size = ct.c_uint32()
        query = ct.windll.kernel32.GetLogicalProcessorInformationEx
        query(0, None, ct.byref(size))
        buf = ct.create_string_buffer(size.value)
        if query(0, buf, ct.byref(size)):
            pos = count = 0
            while pos < size.value:
                pos += int.from_bytes(buf[pos+4:pos+8], 'little')
                count += 1
            return count
        return None
    cores = set(re.findall(r'physical id\s*:\s*(\d+).*?core id\s*:\s*(\d+)', Path('/proc/cpuinfo').read_text(), re.S))
    return len(cores) or None


_previous_cpu = None


def cpu_percent():
    global _previous_cpu
    if psutil:
        return psutil.cpu_percent()
    if sys.platform == 'darwin':
        output = command(['top', '-l', '1', '-n', '0'])
        idle = re.search(r'([\d.]+)% idle', output)
        return 100 - float(idle[1]) if idle else None
    if sys.platform == 'win32':
        idle, kernel, user = (ct.c_uint64() for _ in range(3))
        if not ct.windll.kernel32.GetSystemTimes(ct.byref(idle), ct.byref(kernel), ct.byref(user)):
            return None
        total, idle = kernel.value + user.value, idle.value
    else:
        ticks = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        total, idle = sum(ticks), ticks[3] + ticks[4]
    prev, _previous_cpu = _previous_cpu, (total, idle)
    if prev and total > prev[0]:
        return round(100 * (1 - (idle - prev[1]) / (total - prev[0])), 2)
    return None


@lru_cache(maxsize=1)
def _mac_gpu():
    data = command(['system_profiler', 'SPDisplaysDataType', '-json'])
    return [dict(name=g.get('sppci_model', 'Apple GPU'), total=None, used=None, utilization=None)
            for g in json.loads(data or '{}').get('SPDisplaysDataType', [])]


def gpus():
    if sys.platform == 'darwin':
        return _mac_gpu()
    rows = command(['nvidia-smi', '--query-gpu=name,memory.total,memory.used,utilization.gpu',
                    '--format=csv,noheader,nounits'])
    def number(field, unit):
        return int(field.strip()) * unit if field.strip().isdigit() else None
    cards = []
    for row in csv.reader(rows.splitlines()):
        if len(row) == 4:
            name, total, used, util = row
            cards.append(dict(name=name.strip(), total=number(total, MiB), used=number(used, MiB),
                              utilization=number(util, 1)))
    return cards


def sample():
    total, available = memory()
    return dict(cpu=cpu_percent(), memory_total=total, memory_available=available, memory_used=total-available, gpus=gpus())


def machine():
    cpu_percent()
    time.sleep(.1)
    return dict(host=platform.node(), platform=platform.platform(), logical=os.cpu_count() or 1,
                physical=physical_cores(), external_blender=blender_processes(), **sample())


def _windows_process(pid):
    from ctypes import wintypes as wt
    api = ct.windll.kernel32
    api.OpenProcess.restype = wt.HANDLE
    handle = wt.HANDLE(api.OpenProcess(0x410, False, pid))
    if not handle:
        return None
    class Counters(ct.Structure):
        _fields_ = [('cb', wt.DWORD), ('faults', wt.DWORD)] + [(n, ct.c_size_t) for n in
            ('peak', 'rss', 'peak_paged', 'paged', 'peak_pool', 'pool', 'pagefile', 'peak_pagefile')]
    try:
        m = Counters()
        m.cb = ct.sizeof(m)
        clocks = [ct.c_uint64() for _ in range(4)]
        if (api.K32GetProcessMemoryInfo(handle, ct.byref(m), m.cb)
                and api.GetProcessTimes(handle, *(ct.byref(c) for c in clocks))):
            return dict(rss=m.rss, peak_rss=m.peak, cpu_seconds=(clocks[2].value + clocks[3].value) / 1e7)
    finally:
        api.CloseHandle(handle)


def processes(pids):
    results = {}
    for pid in pids:
        if psutil:
            try:
                p = psutil.Process(pid)
                t = p.cpu_times()
                mem = p.memory_info()
                results[pid] = dict(rss=mem.rss, peak_rss=getattr(mem, 'peak_wset', mem.rss), cpu_seconds=t.user+t.system)
            except psutil.Error:
                pass
        elif sys.platform == 'win32':
            row = _windows_process(pid)
            if row:
                results[pid] = row
        else:
            row = command(['ps', '-p', str(pid), '-o', 'rss=', '-o', 'time=']).split()
            if len(row) == 2:
                days, _, clock = row[1].rpartition('-')
                seconds = sum(float(v)*60**i for i, v in enumerate(reversed(clock.split(':'))))
                results[pid] = dict(rss=int(row[0])*1024, cpu_seconds=int(days or 0)*86400+seconds)
    if sys.platform == 'win32' and results:
        if __package__:
            from . import _wddm
        else:
            import _wddm
        for pid, counters in _wddm.memory(results).items():
            results[pid].update(counters)
    return results


def blender_devices(exe, env):
    version = command([str(exe), '--version']).splitlines()[0]
    key = hashlib.sha256(repr((3, version, str(exe), platform.node(), [(g['name'],g['total']) for g in gpus()])).encode()).hexdigest()[:20]
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f'blender-{key}.json'
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    code = ("import os,sys,json; sys.path.insert(0,os.environ['BL_LAB_ROOT']); "
            "from blender2dkits.devices import available; print('K2D_GPU='+json.dumps(available()))")
    res = subprocess.run([str(exe), '-b', '--factory-startup', '--python-exit-code', '1', '--python-expr', code],
                         env=env, capture_output=True, text=True, errors='replace', check=True)
    devices = json.loads(next(line[8:] for line in res.stdout.splitlines() if line.startswith('K2D_GPU=')))
    result = dict(version=version, devices=devices)
    tmp = path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(result), encoding='utf-8')
    tmp.replace(path)
    return result


def blender_processes(exclude=()):
    """External Blender PIDs and observed RSS/VRAM. WDDM and unified memory may hide per-PID VRAM."""
    exclude = set(exclude)
    if psutil:
        pids = [p.info['pid'] for p in psutil.process_iter(['pid', 'name'])
                if (p.info['name'] or '').lower() in ('blender', 'blender.exe')]
    elif sys.platform == 'win32':
        rows = csv.reader(command(['tasklist', '/FI', 'IMAGENAME eq blender.exe', '/FO', 'CSV', '/NH']).splitlines())
        pids = [int(row[1]) for row in rows if len(row) > 1 and row[0].lower() == 'blender.exe']
    else:
        pids = []
        for line in command(['ps', '-A', '-o', 'pid=,comm=']).splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and Path(parts[1]).name.lower() == 'blender':
                pids.append(int(parts[0]))
    pids = sorted(set(pids) - exclude)
    if not pids:
        return []
    usage = processes(pids)
    vram = {}
    rows = command(['nvidia-smi', '--query-compute-apps=pid,used_memory', '--format=csv,noheader,nounits'])
    for row in csv.reader(rows.splitlines()):
        if len(row) == 2 and all(v.strip().isdigit() for v in row):
            pid = int(row[0])
            vram[pid] = vram.get(pid, 0) + int(row[1])*MiB
    return [dict(pid=p, rss=usage.get(p, {}).get('rss'), vram=usage.get(p, {}).get('dedicated', vram.get(p)), shared=usage.get(p, {}).get('shared')) for p in pids]


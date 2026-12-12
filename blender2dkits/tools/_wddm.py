"""Windows WDDM process memory via PDH English counters. Values are bytes."""
import ctypes as ct
import re
from ctypes import wintypes as wt


class Value(ct.Structure):
    _fields_ = [('status', wt.DWORD), ('large', ct.c_longlong)]


class Item(ct.Structure):
    _fields_ = [('name', wt.LPWSTR), ('value', Value)]


def memory(pids):
    if not pids:
        return {}
    api = ct.windll.pdh
    query = wt.HANDLE()
    if api.PdhOpenQueryW(None, 0, ct.byref(query)):
        return {}
    counters = {}
    try:
        for key, field in [('dedicated', 'Dedicated Usage'), ('shared', 'Shared Usage')]:
            counter = wt.HANDLE()
            path = rf'\GPU Process Memory(*)\{field}'
            if not api.PdhAddEnglishCounterW(query, path, 0, ct.byref(counter)):
                counters[key] = counter
        if api.PdhCollectQueryData(query):
            return {}
        result = {}
        for key, counter in counters.items():
            size, count = wt.DWORD(), wt.DWORD()
            status = api.PdhGetFormattedCounterArrayW(counter, 0x400, ct.byref(size), ct.byref(count), None)
            if status & 0xffffffff != 0x800007d2 or not size.value:  # PDH_MORE_DATA
                continue
            buf = ct.create_string_buffer(size.value)
            if api.PdhGetFormattedCounterArrayW(counter, 0x400, ct.byref(size), ct.byref(count), buf):
                continue
            items = ct.cast(buf, ct.POINTER(Item))
            for i in range(count.value):
                item = items[i]
                match = re.match(r'pid_(\d+)_', item.name or '', re.I)
                if not match or item.value.status not in (0, 1):
                    continue
                pid = int(match[1])
                if pid in pids:
                    row = result.setdefault(pid, {})
                    row[key] = row.get(key, 0) + max(0, item.value.large)
        return result
    finally:
        api.PdhCloseQuery(query)

"""Resource limits and multiprocessing startup for disk-backed review workers."""
import multiprocessing as mp
from multiprocessing import spawn
from multiprocessing.context import SpawnContext, SpawnProcess
import os
import threading


def available_memory():
    """Available physical memory in bytes, or zero if the host cannot report it."""
    try:
        import psutil
        return psutil.virtual_memory().available
    except (ImportError, OSError, NotImplementedError):
        pass
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                        ("total_phys", ctypes.c_uint64), ("avail_phys", ctypes.c_uint64),
                        ("total_page", ctypes.c_uint64), ("avail_page", ctypes.c_uint64),
                        ("total_virtual", ctypes.c_uint64), ("avail_virtual", ctypes.c_uint64),
                        ("extended_virtual", ctypes.c_uint64)]

        status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.avail_phys
        return 0
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        return max(0, pages) * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return 0


def default_workers(native_shape):
    height, width = native_shape
    # Native decoding precedes cropping/downscaling. Allow for the interpreter
    # and OpenCV even when the input is a thumbnail.
    estimate = max(96 << 20, .6 * (1 << 30) * height * width / (4096 * 1716))
    memory_limit = int(available_memory() / (2 * estimate))
    return max(1, min(os.cpu_count() or 1, 16, memory_limit))


_launch_lock = threading.Lock()


class ReviewSpawnProcess(SpawnProcess):
    @staticmethod
    def _Popen(process):
        # The pool only pickles kit functions. Drop the optional caller import
        # from this launch's preparation data without changing __main__ itself.
        with _launch_lock:
            prepare = spawn.get_preparation_data
            launcher = threading.get_ident()

            def prepare_worker(name):
                data = prepare(name)
                if threading.get_ident() == launcher and name == process.name:
                    data.pop("init_main_from_path", None)
                    data.pop("init_main_from_name", None)
                return data

            spawn.get_preparation_data = prepare_worker
            try:
                return SpawnProcess._Popen(process)
            finally:
                spawn.get_preparation_data = prepare


class ReviewSpawnContext(SpawnContext):
    Process = ReviewSpawnProcess


def worker_context():
    context = mp.get_context()
    return context if context.get_start_method() == "fork" else ReviewSpawnContext()

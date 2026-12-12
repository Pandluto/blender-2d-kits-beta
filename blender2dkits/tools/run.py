#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless Blender launcher for blender2dkits (works from any directory, with any system Python).

    python tools/run.py <script.py> [--blend file.blend] [--log out.log] [--gui] [--quiet] -- <args for the script>

Runs ``blender -b --factory-startup --python-exit-code 1 [file.blend] -P script.py -- args``. ``--factory-startup`` ignores user
preferences and add-ons, so results do not depend on the machine. ``BL_LAB_ROOT`` is set to the folder that contains the
``blender2dkits`` package (the repo's parent), which the scripts put on ``sys.path``. A script reads its arguments with
``sys.argv[sys.argv.index("--") + 1:]``.

Blender is looked up in this order: ``BLENDER`` env (``BLENDER_EXE`` is accepted too), ``blender`` on PATH, then the usual
install folders (Windows Program Files / registry, macOS /Applications, Linux /usr/bin, /snap/bin, /opt).
"""
from __future__ import annotations

import argparse
import glob
from functools import lru_cache
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]      # .../blender2dkits
PARENT = REPO.parent                            # the folder that contains the package: must be on sys.path


def _windows_registry_blender():
    try:
        import winreg
    except ImportError:
        return None
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in roots:
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(key)[0]):
            try:
                sub = winreg.OpenKey(key, winreg.EnumKey(key, i))
                if "blender" not in str(winreg.QueryValueEx(sub, "DisplayName")[0]).lower():
                    continue
                exe = Path(winreg.QueryValueEx(sub, "InstallLocation")[0]) / "blender.exe"
                if exe.is_file():
                    return exe
            except OSError:
                continue
    return None


def find_blender() -> Path:
    for var in ("BLENDER", "BLENDER_EXE"):
        v = os.environ.get(var)
        if v and Path(v).is_file():
            return Path(v)
    which = shutil.which("blender")
    if which:
        return Path(which)
    cands: list[str] = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                cands += sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender *", "blender.exe")), reverse=True)
        exe = _windows_registry_blender()
        if exe:
            cands.append(str(exe))
    elif sys.platform == "darwin":
        cands += ["/Applications/Blender.app/Contents/MacOS/Blender",
                  str(Path.home() / "Applications/Blender.app/Contents/MacOS/Blender")]
    else:
        cands += ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"] + sorted(glob.glob("/opt/blender*/blender"))
    for c in cands:
        if Path(c).is_file():
            return Path(c)
    raise SystemExit("blender not found: set the BLENDER environment variable to the Blender executable "
                     "(e.g. BLENDER=C:/Program Files/Blender Foundation/Blender 5.3/blender.exe) or put it on PATH")


def python_exe() -> str:
    """A Python 3 interpreter for calling this launcher in a subprocess (tests reopen a saved .blend this way).

    Inside Blender ``sys.executable`` is Blender's bundled Python (e.g. ``.../5.3/python/bin/python3.13``), which always
    exists and needs nothing on PATH, so it comes first. Otherwise PATH is searched: ``python3`` then ``python`` (macOS and
    many Linux systems have only ``python3``; on Linux ``python`` may even be Python 2), on Windows ``python`` then
    ``python3`` (``python3.exe`` there is often the Microsoft Store stub).
    """
    exe = sys.executable
    if exe and "python" in Path(exe).name.lower() and Path(exe).is_file():
        return exe
    for name in (("python", "python3") if sys.platform == "win32" else ("python3", "python")):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("no Python 3 interpreter found: put python3 (or python on Windows) on PATH")


def build_env() -> dict:
    env = dict(os.environ)
    env.setdefault("BL_LAB_ROOT", str(PARENT))
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


@lru_cache(maxsize=8)
def supports_qos(exe):
    result = subprocess.run([str(exe), '--help'], capture_output=True, text=True, errors='replace')
    return '--qos' in result.stdout


def thread_args(env):
    value = env.get('BLENDER2DKITS_THREADS')
    if value is None:
        return []
    count = int(value)
    if not 0 <= count <= 1024:
        raise ValueError('BLENDER2DKITS_THREADS must be in 0..1024')
    return ['-t', str(count)]


def graphics_args(env):
    name = env.get('BLENDER2DKITS_GPU_BACKEND', '').lower()
    if name and name not in ('vulkan', 'opengl'):
        raise ValueError('BLENDER2DKITS_GPU_BACKEND must be vulkan or opengl')
    return ['--gpu-backend', name] if name else []


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    passthru: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, passthru = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", help="Python script to run inside Blender")
    ap.add_argument("--blend", help=".blend file to open first (optional)")
    ap.add_argument("--log", help="log file (default: <script>.log next to the script; *.log is git-ignored)")
    ap.add_argument("--gui", action="store_true", help="open the UI instead of -b (debugging)")
    ap.add_argument("--quiet", action="store_true", help="do not echo Blender's output")
    args = ap.parse_args(argv)

    script = Path(args.script).resolve()
    env = build_env()
    if "B2D_EXPECTED_ROOT" in env:
        expected = Path(env["B2D_EXPECTED_ROOT"]).resolve(strict=True)
        lab = Path(env["BL_LAB_ROOT"]).resolve(strict=True)
        if Path(__file__).resolve() != expected / "tools" / "run.py":
            raise SystemExit(f"wrong checkout for launcher: {REPO} != {expected}")
        if (lab / "blender2dkits").resolve() != expected:
            raise SystemExit(f"wrong checkout for BL_LAB_ROOT: {lab} does not contain {expected}")
        if not script.is_relative_to(expected):
            raise SystemExit(f"wrong checkout for script: {script} outside {expected}")
        # A test can reopen a scene from another cwd. Pass absolute paths to every child.
        env.update(B2D_EXPECTED_ROOT=str(expected), BL_LAB_ROOT=str(lab))
    exe = find_blender()
    if not script.is_file():
        raise SystemExit(f"script not found: {script}")
    if script.is_relative_to(REPO/'tests'):
        env['BLENDER2DKITS_SELFTEST_HINT'] = 'off'
    else:
        if __package__:
            from . import _selftest
        else:
            import _selftest
        _selftest.check(exe,env)
    cmd = [str(exe), *thread_args(os.environ), *graphics_args(os.environ)] + ([] if args.gui else ["-b"]) + ["--factory-startup", "--python-exit-code", "1"]
    if args.blend:
        cmd.append(str(Path(args.blend).resolve()))
    cmd += ["-P", str(script), "--", *passthru]
    log_path = Path(args.log) if args.log else script.with_suffix(".log")

    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    lines: list[str] = []
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.decode("utf-8", errors="replace")
        lines.append(line)
        if not args.quiet:
            sys.stdout.write(line)
            sys.stdout.flush()
    code = proc.wait()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("".join(lines), encoding="utf-8")
    print(f"[run.py] exe={exe}")
    print(f"[run.py] exit={code} elapsed={time.perf_counter() - t0:.2f}s log={log_path}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())

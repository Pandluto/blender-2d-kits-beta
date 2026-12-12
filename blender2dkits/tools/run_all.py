#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run every ``tests/*/run.py`` in headless Blender and print a summary table.

    python tools/run_all.py [--quick | --only a,b] [--skip c,d] [--list] [--no-hook] [--fail-fast]

``--quick`` runs a fixed tier (``QUICK``: core, anim, keys, masks, groups, fx, grading, plugins, readback, check, keyframe_check, shared_motion, curves
and easing, catalog and translate) that takes about 90 s on a desktop GPU; run the full set before merging. Use --quick --list to print its suites.
Every suite runs by default (keep going after a failure); ``--fail-fast`` stops at the first failing suite.

Exit code is 0 only if no suite failed. A suite that needs data or fonts this machine does not have prints ``SKIP ...``
lines (a skipped part) or ``RESULT: SKIPPED (<reason>)`` (the whole suite) and still exits 0; the table shows them as SKIP.

Optional pre-render hook (for machines that share a GPU with something else): if ``BLENDER2DKITS_PRE_RENDER_HOOK`` is set to
a shell command, it runs before every suite. Exit 0 = go; any other code = wait ``BLENDER2DKITS_HOOK_WAIT`` seconds
(default 30) and check again, up to ``BLENDER2DKITS_HOOK_TIMEOUT`` seconds (default 1800), then the run stops and
reports. Set it to an empty string or ``none`` (or pass ``--no-hook``) to turn the hook off. If the variable is not set at
all and a command named ``macair`` is on PATH (an optional GPU-router command), ``macair route --light`` is used.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO.parent))
from blender2dkits._render_jobs import hook_command, wait_for_go
TESTS = REPO / "tests"
RUN = HERE / "run.py"
QUICK = ("catalog", "translate", "translate_data", "curves", "easing", "readback", "readback_diff", "core", "core_helpers",
         "anim", "keys_api", "mask", "groups", "fx", "fx_light", "lookfx", "gradefx", "plugins", "check", "keyframe_check", "shared_motion")


def suites() -> list[str]:
    return sorted(p.parent.name for p in TESTS.glob("*/run.py"))


def classify(code: int, out: str) -> tuple[str, str]:
    skips = [ln.strip() for ln in out.splitlines() if ln.lstrip().startswith("SKIP")]
    whole = re.search(r"^RESULT:\s*SKIPPED\b(.*)$", out, re.M)
    if code != 0:
        return "FAIL", f"exit {code}"
    if whole:
        return "SKIP", whole.group(1).strip(" ():") or "all skipped"
    if skips:
        return "PASS*", f"{len(skips)} part(s) skipped"
    return "PASS", ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    tier = ap.add_mutually_exclusive_group()
    tier.add_argument("--quick", action="store_true", help="run the fixed quick tier")
    tier.add_argument("--only", help="comma-separated suite names to run (default: all)")
    ap.add_argument("--skip", help="comma-separated suite names to leave out")
    ap.add_argument("--list", action="store_true", help="list the suites and exit")
    ap.add_argument("--no-hook", action="store_true", help="do not run the pre-render hook")
    ap.add_argument("--fail-fast", action="store_true", help="stop at the first failing suite")
    args = ap.parse_args(argv)

    names = suites()
    if args.list and not args.quick:
        print("\n".join(names))
        return 0
    only = [s for s in (args.only or "").split(",") if s]
    skip = {s for s in (args.skip or "").split(",") if s}
    unknown = [s for s in only + sorted(skip) if s not in names]
    if unknown:
        print(f"unknown suite(s): {', '.join(unknown)}; available: {', '.join(names)}")
        return 2
    selected = QUICK if args.quick else (only or names)
    todo = [n for n in selected if n not in skip]
    if args.list:
        print("\n".join(todo))
        return 0
    hook = None if args.no_hook else hook_command()
    rows, aborted = [], None
    t_all = time.perf_counter()
    for n in todo:
        if hook:
            ok, why = wait_for_go(hook)
            if not ok:
                aborted = f"stopped before {n}: {why}"
                break
        print(f"\n=== {n} ===", flush=True)
        t0 = time.perf_counter()
        script = TESTS / n / "run.py"
        r = subprocess.run([sys.executable, str(RUN), str(script), "--log", str(TESTS / n / "run.log")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, PYTHONIOENCODING="utf-8", BLENDER2DKITS_SELFTEST_HINT="off"))
        out = (r.stdout or "") + (r.stderr or "")
        status, note = classify(r.returncode, out)
        dt = time.perf_counter() - t0
        rows.append((n, status, dt, note))
        tail = "\n".join(out.strip().splitlines()[-12:]) if status == "FAIL" else \
            "\n".join(ln for ln in out.splitlines() if ln.lstrip().startswith("SKIP"))
        print(f"{status} ({dt:.1f}s) {note}" + (f"\n{tail}" if tail else ""), flush=True)
        if status == "FAIL" and args.fail_fast:
            break

    print("\n" + "-" * 62)
    print(f"{'suite':<16}{'result':<8}{'time':>8}  note")
    for n, st, dt, note in rows:
        print(f"{n:<16}{st:<8}{dt:>7.1f}s  {note}")
    counts = {k: sum(1 for r in rows if r[1] == k) for k in ("PASS", "PASS*", "SKIP", "FAIL")}
    print("-" * 62)
    print(f"{len(rows)} run in {time.perf_counter() - t_all:.0f}s: {counts['PASS']} pass, {counts['PASS*']} pass with skipped "
          f"parts, {counts['SKIP']} skipped, {counts['FAIL']} FAIL")
    if aborted:
        print(aborted)
    return 1 if counts["FAIL"] or aborted else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Command line interface and interpreter discovery (standard library only)."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


def interpreters():
    override = os.environ.get("BLENDER2DKITS_REVIEW_PY")
    if override:
        yield Path(override)
    default = Path.home() / ".blender2dkits" / "review-venv"
    for venv in [os.environ.get("BLENDER2DKITS_REVIEW_VENV"), default]:
        if venv:
            yield Path(venv) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def rect(value):
    parts = tuple(map(int, value.split(",")))
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Expected x,y,w,h")
    return parts


def main(argv=None):
    args = argparse.ArgumentParser(description="Compare reference and prototype frame sequences",
                               epilog="Other commands: subjects, breakdown, mark-viewed, reset-attempts, asset-check (use --help with each).")
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0] if argv and argv[0] in ("subjects","breakdown","asset-check","mark-viewed","reset-attempts") else "review"
    params = argv if mode=="review" else argv[1:]
    if mode=="reset-attempts":
        args.add_argument("directory",nargs="?",default=".")
        args.add_argument("--pair",help="Ledger pair ID when several cycles are open")
        args.add_argument("--user-approved",required=True,metavar="REASON")
    elif mode=="subjects":
        args.add_argument("ref_png")
        args.add_argument("proto_png")
        args.add_argument("--out",required=True)
    elif mode=="asset-check":
        args.add_argument("paths",nargs="+")
        args.add_argument("--config")
        args.add_argument("--out")
    elif mode=="mark-viewed":
        args.add_argument("out")
        args.add_argument("items",nargs="+")
    elif mode=="breakdown":
        args.add_argument("source",help="Reference frame directory, or packet directory with --check")
        args.add_argument("--out")
        args.add_argument("--check",action="store_true")
        args.add_argument("--config")
        args.add_argument("--ref-pattern",default="F{frame}.png")
    else:
        comparison_args(args)
    if mode in ("review","breakdown"):
        args.add_argument("--fps",type=float)
        args.add_argument("--source-fps",type=float)
    opts = vars(args.parse_args(params))
    return execute(mode,opts,argv)


def comparison_args(args):
    for name in ("ref_dir", "proto_dir"):
        args.add_argument(name)
    args.add_argument("frames",nargs="?")
    args.add_argument("--segments")
    args.add_argument("--waivers")
    args.add_argument("--attempt-dir")
    args.add_argument("--breakdown-dir")
    args.add_argument("--workers",type=int)
    args.add_argument("--main-agent")
    args.add_argument("--stride",type=int,default=1)
    args.add_argument("--downscale",type=int,default=1)
    for name in ("crop", "proto-crop"):
        args.add_argument("--" + name, type=rect)
    for name in ("out", "config", "keyframes", "ref-pattern", "proto-pattern"):
        args.add_argument("--" + name, default=argparse.SUPPRESS)
    args.add_argument("--plate-frame", type=int)
    args.add_argument("--layers", nargs="+", metavar="NAME=X,Y,W,H")
    args.add_argument("--measures", default="all")
    args.add_argument("--no-gif", dest="gif", action="store_false")


def execute(mode,opts,argv):
    try:
        if sys.version_info < (3,13):
            raise ImportError("Python 3.13+ required")
        import cv2
    except (ImportError, OSError):
        for exe in interpreters():
            if exe.is_file() and subprocess.run(
                    [str(exe), "-c", "import sys,cv2,numpy; sys.exit(sys.version_info < (3,13))"], capture_output=True).returncode == 0:
                script = Path(__file__).resolve().parents[1] / "tools" / "review.py"
                cmd = [str(exe), str(script)] if script.exists() else [str(exe), "-m", "blender2dkits.review"]
                return subprocess.call(cmd + list(sys.argv[1:] if argv is None else argv))
        print("Python 3.13+ with cv2 is required. Run python tools/review_env.py or set BLENDER2DKITS_REVIEW_PY.", file=sys.stderr)
        return 2
    try:
        if mode=="subjects":
            from .subjects import inspect_subjects
            inspect_subjects(**opts)
            print(Path(opts["out"])/"subjects.json")
            return 0
        if mode=="reset-attempts":
            from .attempts import reset
            reset(opts["directory"],opts["user_approved"],opts["pair"])
            return 0
        if mode!="review":
            import json
            from blender2dkits.review import asset_check, breakdown, mark_viewed, check_viewed
            if mode=="breakdown" and opts["check"]:
                result = check_viewed(opts["source"])
            elif mode=="breakdown":
                if not opts["out"]:
                    raise ValueError("breakdown requires --out")
                result = breakdown(opts["source"],opts["out"],opts["config"],ref_pattern=opts["ref_pattern"],fps=opts["fps"],source_fps=opts["source_fps"])
                print(f"{len(result['mandatory'])} mandatory frames; output: {opts['out']}")
                return 0
            elif mode=="mark-viewed":
                result = mark_viewed(opts["out"],opts["items"])
            else:
                result = asset_check(opts["paths"],opts["config"])
                if opts["out"]:
                    Path(opts["out"]).write_text(json.dumps(result,indent=2),encoding="utf8")
            print(json.dumps(result))
            return 0 if result["ok"] else 1
        if opts["layers"]:
            layers = {}
            for spec in opts["layers"]:
                name, value = spec.split("=", 1)
                layers[name] = rect(value)
            opts["layers"] = layers
        from blender2dkits.review import review
        result = review(explore=True, **opts)
    except (OSError, ValueError, KeyError, TypeError, cv2.error, argparse.ArgumentTypeError) as exc:
        print(f"Review error: {exc}", file=sys.stderr)
        return 2
    for dim, status in result.status.items():
        print(f"{dim:10} {status}")
    gate = result.gate
    print(f"Gate {gate['status']}: {len(gate['unresolved'])} unresolved, "
          f"{len(gate['waivers'])} waived, unmeasured: {result.skipped}; output: {result.out}")
    return 0 if result.ok else 1

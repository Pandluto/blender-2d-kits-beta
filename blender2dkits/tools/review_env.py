"""Prepare or inspect an external review environment."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

PACKAGES = ["numpy>=2.0", "opencv-python-headless>=4.8", "pillow>=10"]
FALLBACK = "https://pypi.tuna.tsinghua.edu.cn/simple"


def install(python, index=None, mirrors=(), runner=subprocess.run):
    """Try the configured pip index, then mirrors. runner is injectable for offline tests."""
    reasons = []
    for attempt,url in enumerate(dict.fromkeys([index, *mirrors, FALLBACK]),1):
        label = f"index {attempt}" if url else "pip default"
        print(f"Trying {label}", flush=True)
        # Short timeout and one retry: a broken proxy / SSL path should fail fast and fall through to the next index.
        cmd = [str(python), "-m", "pip", "install", "--timeout", "20", "--retries", "1", *PACKAGES]
        if url:
            cmd.extend(["--index-url", url])
        try:
            result = runner(cmd, capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError):
            reasons.append(f"{label}: pip could not run")
            continue
        if result.returncode == 0:
            return
        # pip output can echo decoded credentials as well as URLs.
        diagnostic = (result.stderr or result.stdout or "").lower()
        category = next((s for s in ("offline","timed out","certificate verify failed",
                                     "no matching distribution","unauthorized") if s in diagnostic),None)
        reason = f"{label}: pip exit {result.returncode}"
        if category:
            reason += f" ({category})"
        reasons.append(reason)
        print(reason)
    raise RuntimeError("All pip indices failed: " + " | ".join(reasons))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", type=Path, default=Path(os.getenv("BLENDER2DKITS_REVIEW_VENV",
                        Path.home() / ".blender2dkits" / "review-venv")))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--index")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    exe = args.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    try:
        if not args.check:
            subprocess.run([args.python, "-c", "import sys; sys.exit(sys.version_info < (3,13))"], check=True)
            subprocess.run([args.python, "-m", "venv", str(args.venv)], check=True)
            mirrors = os.getenv("BLENDER2DKITS_PIP_MIRRORS", "").split(",")
            install(exe, args.index, [url.strip() for url in mirrors if url.strip()])
        probe = ("import sys; "
                 "sys.version_info >= (3,13) or sys.exit('Review requires Python 3.13+'); "
                 f"sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r}); "
                 "import cv2, numpy, PIL; from blender2dkits.review._runner import review; "
                 "print('cv2', cv2.__version__, 'numpy', numpy.__version__, 'Pillow', PIL.__version__)")
        subprocess.run([str(exe), "-c", probe], check=True)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f"Set BLENDER2DKITS_REVIEW_PY to {exe.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

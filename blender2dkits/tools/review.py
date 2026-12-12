"""Launch the review CLI, including from a Python without numpy or cv2."""
import sys
from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root.parent))
    raise SystemExit(run_path(str(root / "review" / "cli.py"))["main"]())

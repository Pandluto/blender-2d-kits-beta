"""2D motion graphics for Blender. Public imports stay flat across source directories."""
from pathlib import Path as _Path

__version__ = "0.1.0"

# Keep one canonical name per module (e.g. blender2dkits.fx) without touching
# sys.path, importing bpy at discovery time or loading the optional plugins.
_ROOT = _Path(__file__).resolve().parent
_SOURCE_DIRS = (
    "composition", "motion", "effects_2d", "transitions", "media", "scene_3d",
    "procedural", "rendering", "extensions", "authoring", "inspection", "compatibility",
)
__path__.extend(str(_ROOT / "src" / group) for group in _SOURCE_DIRS)

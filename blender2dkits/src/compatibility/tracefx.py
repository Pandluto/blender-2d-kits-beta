# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.tracefx - optical translucent tracing paper, ink bleed, scan extraction, and multi-sheet stacking."""
from importlib import import_module
from pathlib import Path

from . import discovery, plugins

_ID = 'pandluto/trace-paper'


def _implementation():
    """Prefer the selected installation. Never fall back from a failed activation."""
    fixture = Path(__file__).resolve().parents[2] / 'pilots/trace-paper/__init__.py'
    if not fixture.is_file() or _ID in plugins.loaded() or discovery.has_local_provider({_ID}):
        global MANAGED_EFFECT_PROVIDER
        MANAGED_EFFECT_PROVIDER = plugins.activate(_ID)
        return import_module(MANAGED_EFFECT_PROVIDER.module)
    # Pre-migration scripts and .blend files use short effect IDs. Only import
    # the shipped implementation here, never an unverified copy from HOME.
    return import_module('.pilots.trace-paper', __package__)


_impl = _implementation()
__all__ = list(_impl.__all__)
globals().update({key: getattr(_impl, key) for key in __all__})


def __getattr__(name):
    return getattr(_impl, name)

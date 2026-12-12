# SPDX-License-Identifier: GPL-3.0-or-later
"""Legacy module name for the installed channel plugin."""
import sys
from . import _implementation

sys.modules[__name__] = _implementation(__name__.rsplit('.', 1)[1])

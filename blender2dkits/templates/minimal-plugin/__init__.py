# SPDX-License-Identifier: GPL-3.0-or-later
"""Register the local capability ID under the package ID from plugin.json."""
from blender2dkits import fx, plugins
from .effect import fade_color


def register():
    amount = fx.Param('amount', 0.75, '', (0.0, 1.0), 'Fraction of colour removed', keyable=True)
    plugins.register_effect('fade_color', 'bake', [amount], frame_dependent=False, version=1)(fade_color)

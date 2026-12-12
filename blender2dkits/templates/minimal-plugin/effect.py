# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure numerical kernel for both compute.evaluate and the Kit bake stage."""
import numpy as np

from blender2dkits.primitives import luma_weights


def fade_color(image, params, ctx):
    """Mix straight sRGB toward its Rec.709 luma and preserve alpha."""
    amount = float(params['amount'])
    if not 0 <= amount <= 1:
        raise ValueError('amount must be in [0, 1]')
    rgb = image[..., :3]
    luma = rgb @ np.asarray(luma_weights(), dtype=np.float32)
    out = image.copy()
    out[..., :3] = rgb * (1.0 - amount) + luma[..., None] * amount
    return out

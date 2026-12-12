# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy this file to a project, then run b2d run basic.py --direct -- --amount 0.75."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, os.environ['BL_LAB_ROOT'])
import numpy as np
from blender2dkits import bake, core, fx, plugins, primitives, run_record


def postcard():
    """A small original colour test card with no external inputs."""
    y, x = np.mgrid[:180, :320] + .5
    frame = np.empty((180, 320, 4), np.float32)
    frame[:] = primitives.parse_rgba('#28345d')
    frame[(x - 212)**2 + (y - 78)**2 <= 48**2] = primitives.parse_rgba('#ffcc64')
    frame[y >= 91] = primitives.parse_rgba('#ff896c')
    frame[y >= np.interp(x, [0, 88, 162, 244, 320], [100, 39, 101, 74, 103])] = primitives.parse_rgba('#44c2c0')
    frame[y >= np.interp(x, [0, 72, 180, 274, 320], [77, 85, 122, 93, 98])] = primitives.parse_rgba('#153d5e')
    frame[122:] = primitives.parse_rgba('#236f8a')
    for row, left, width in [(127, 168, 68), (135, 191, 52), (144, 182, 44), (154, 202, 26)]:
        frame[row:row+3, left:left+width] = primitives.parse_rgba('#ffcc64')
    return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--amount', type=float, default=.75)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    out = Path(os.environ['B2D_RUN_DIR'])
    plugins.load('example/minimal-plugin')
    effect = fx.make('example/minimal-plugin#fade_color', amount=args.amount)
    source = postcard()
    result = bake.run(effect, source)
    np.testing.assert_array_equal(result[..., 3], source[..., 3])
    core.write_png(out / 'comparison.png', np.concatenate([source, result], axis=1))
    run_record.measure(parameters=effect.params)
    print('Saved comparison.png with amount', args.amount)


if __name__ == '__main__':
    main()

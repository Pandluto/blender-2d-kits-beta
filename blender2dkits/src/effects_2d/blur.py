"""blender2dkits.blur: Gaussian blur with sigma in output pixels, the sharp/blurred `soft` mix, and step-response measurement.

Calibration (from the original production port, measured with 16-bit step edges):
    Blender's compositor Blur node (Type Gaussian, Separable) with Size = (sx, sy) produces a Gaussian whose
    standard deviation is sigma = size / 3, so  size = 3 * sigma.  The port requested 12/31/49 px and measured
    11.93/30.83/48.73; tests/blur/run.py prints the residual of this module.  Very small sigmas come out slightly
    narrow because the kernel is truncated and sampled (0.55 -> 0.53 in the port); `SMALL_SIGMA_FIX` holds an
    empirical size multiplier table for those, filled from the test measurements.

Sigma may be a number or a float output socket (e.g. a group input or a driven value).
"""
from __future__ import annotations

import math

import bpy

from ._compat import comp_tree

SIZE_PER_SIGMA = 3.0  # nominal; the measured kernel is ~1.2 % narrower for sigma >= 4, see SMALL_SIGMA_FIX
GROUP_SIZE_PER_SIGMA = 3.03  # used for socket-driven sigma and inside the group (one constant, mid-range fit)
GROUP_NAME = "blender2dkits.gaussian"

# (sigma, size multiplier) pairs, piecewise linear in sigma; the multiplier is held constant below the first pair and
# is the last value above it (3.04 for large sigmas). Empty = plain 3.0 everywhere.
SMALL_SIGMA_FIX: tuple = ((0.55, 3.096), (1.1, 3.0), (2.0, 3.018), (4.0, 3.027), (6.5, 3.026), (12.0, 3.036),
                          (31.0, 3.039), (49.0, 3.04))


def size_for_sigma(sigma_px: float) -> float:
    """Blender Blur node Size (pixels) for a Gaussian of the given sigma in pixels."""
    sigma = float(sigma_px)
    if not math.isfinite(sigma) or sigma < 0:
        raise ValueError("sigma must be finite and non-negative")
    k = SIZE_PER_SIGMA
    pts = SMALL_SIGMA_FIX
    if pts and sigma > pts[-1][0]:
        k = pts[-1][1]
    elif pts:
        if sigma <= pts[0][0]:
            k = pts[0][1]
        else:
            for (s0, k0), (s1, k1) in zip(pts, pts[1:]):
                if sigma <= s1:
                    k = k0 + (k1 - k0) * (sigma - s0) / (s1 - s0)
                    break
    return k * sigma


def face_referenced_sigma(face_sigma: float, multiple: float, asset_sigma: float = 0.0, screen_scale: float = 1.0) -> float:
    """Additional blur (output px) that brings a layer to `multiple` x the face's blur.

    target = face_sigma * multiple;  sigma = sqrt(max(0, target^2 - asset_sigma^2)) / screen_scale.
    Gaussians add in variance, so a pre-blurred asset (asset_sigma) is not blurred twice. This is the port's
    Defocus.tsx / `local_sigma` rule.
    """
    for name, v in (("face_sigma", face_sigma), ("multiple", multiple), ("asset_sigma", asset_sigma)):
        if not math.isfinite(v) or v < 0:
            raise ValueError(f"{name} must be finite and non-negative")
    if not math.isfinite(screen_scale) or screen_scale <= 0:
        raise ValueError("screen_scale must be positive and finite")
    target = face_sigma * multiple
    return math.sqrt(max(0.0, target * target - asset_sigma * asset_sigma)) / screen_scale


def _is_socket(v):
    return isinstance(v, bpy.types.NodeSocket)


def _link_or_set(tree, socket, value):
    if _is_socket(value):
        tree.links.new(value, socket)
    else:
        socket.default_value = value


def _times(tree, value, k):
    n = tree.nodes.new("ShaderNodeMath")
    n.operation = "MULTIPLY"
    tree.links.new(value, n.inputs[0])
    n.inputs[1].default_value = k
    return n.outputs[0]


def gaussian(tree, input_socket, sigma_px, sigma_y_px=None, use_group=False):
    """Gaussian blur of `input_socket`; sigma in output pixels (sigma_y_px defaults to sigma_px). Returns the output socket.

    sigma_px / sigma_y_px: number (px) or float output socket (px). Numbers use the small-sigma calibration; a socket
    is scaled by GROUP_SIZE_PER_SIGMA (3.03). Zero sigma on both axes returns the input untouched. use_group=True instantiates the
    `blender2dkits.gaussian` group (sigma editable in the UI) instead of a bare Blur node.
    """
    sy = sigma_px if sigma_y_px is None else sigma_y_px
    if not _is_socket(sigma_px) and not _is_socket(sy) and sigma_px == 0 and sy == 0:
        return input_socket
    if use_group:
        n = tree.nodes.new("CompositorNodeGroup")
        n.node_tree = ensure_blur_group()
        n.label = "Gaussian"
        tree.links.new(input_socket, n.inputs["Image"])
        _link_or_set(tree, n.inputs["Sigma"], sigma_px)
        _link_or_set(tree, n.inputs["Sigma Y"], -1.0 if sigma_y_px is None else sigma_y_px)
        return n.outputs["Image"]
    n = tree.nodes.new("CompositorNodeBlur")
    n.label = "Gaussian"
    tree.links.new(input_socket, n.inputs["Image"])
    n.inputs["Type"].default_value = "Gaussian"
    if not _is_socket(sigma_px) and not _is_socket(sy):
        n.inputs["Size"].default_value = (size_for_sigma(sigma_px), size_for_sigma(sy))
    else:
        c = tree.nodes.new("ShaderNodeCombineXYZ")
        for i, s in enumerate((sigma_px, sy)):
            _link_or_set(tree, c.inputs[i], _times(tree, s, GROUP_SIZE_PER_SIGMA) if _is_socket(s) else size_for_sigma(s))
        tree.links.new(c.outputs[0], n.inputs["Size"])
    return n.outputs["Image"]


CALIB_MAX_SIGMA = 49.0   # the colour ramp that applies SMALL_SIGMA_FIX spans 0..CALIB_MAX_SIGMA px (held beyond)
_RAMP_SCALE = 4.0        # ramp colours must lie in 0..1, so the stored multiplier is k / 4


def size_socket(tree, sigma_socket):
    """Float socket holding the Blender Blur Size (px) for a *socket* sigma (px), with the same calibration as
    `size_for_sigma` (the `SMALL_SIGMA_FIX` table, piecewise linear, evaluated per frame by a Color Ramp node).

    Nodes: Math (sigma / 49, clamped) -> Color Ramp (k / 4 at each table sigma) -> Separate Color R -> x 4 -> x sigma.
    Because everything is nodes, a driven or keyframed sigma is calibrated at every frame, headless and in the UI.
    """
    pts = SMALL_SIGMA_FIX
    if not pts:
        return _times(tree, sigma_socket, SIZE_PER_SIGMA)
    pos = tree.nodes.new("ShaderNodeMath")
    pos.operation, pos.use_clamp, pos.label = "MULTIPLY", True, "sigma / 49"
    tree.links.new(sigma_socket, pos.inputs[0])
    pos.inputs[1].default_value = 1.0 / CALIB_MAX_SIGMA
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.label = "Size multiplier (blender2dkits calibration)"
    r = ramp.color_ramp
    r.interpolation = "LINEAR"
    r.elements.remove(r.elements[1])
    for i, (s, k) in enumerate(pts):
        e = r.elements.new(s / CALIB_MAX_SIGMA) if i else r.elements[0]
        e.position = s / CALIB_MAX_SIGMA
        e.color = (k / _RAMP_SCALE, k / _RAMP_SCALE, k / _RAMP_SCALE, 1.0)
    tree.links.new(pos.outputs[0], ramp.inputs["Fac"])
    sep = tree.nodes.new("CompositorNodeSeparateColor")
    tree.links.new(ramp.outputs["Color"], sep.inputs[0])
    k = _times(tree, sep.outputs[0], _RAMP_SCALE)
    mul = tree.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    tree.links.new(k, mul.inputs[0])
    tree.links.new(sigma_socket, mul.inputs[1])
    return mul.outputs[0]


def gaussian_calibrated(tree, input_socket, sigma_px, sigma_y_px=None):
    """Like `gaussian`, but a socket sigma gets the full per-value calibration (`size_socket`) instead of the single
    constant 3.03. Use it for keyframed / driven sigma. Numbers behave exactly as in `gaussian`."""
    sy = sigma_px if sigma_y_px is None else sigma_y_px
    if not _is_socket(sigma_px) and not _is_socket(sy):
        return gaussian(tree, input_socket, sigma_px, sy)
    n = tree.nodes.new("CompositorNodeBlur")
    n.label = "Gaussian (calibrated)"
    tree.links.new(input_socket, n.inputs["Image"])
    n.inputs["Type"].default_value = "Gaussian"
    c = tree.nodes.new("ShaderNodeCombineXYZ")
    sx_size = size_socket(tree, sigma_px) if _is_socket(sigma_px) else size_for_sigma(sigma_px)
    sy_size = sx_size if sy is sigma_px else (size_socket(tree, sy) if _is_socket(sy) else size_for_sigma(sy))
    for i, v in enumerate((sx_size, sy_size)):
        _link_or_set(tree, c.inputs[i], v)
    tree.links.new(c.outputs[0], n.inputs["Size"])
    return n.outputs["Image"]


def mix(tree, a, b, factor):
    """Linear a*(1-f) + b*f on all four (premultiplied) channels. factor: number or float socket."""
    n = tree.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.label = "Mix"
    _link_or_set(tree, n.inputs[0], factor)
    tree.links.new(a, n.inputs[6])
    tree.links.new(b, n.inputs[7])
    return n.outputs[2]


def soft(tree, input_socket, sigma_px, mix_amount, sigma_y_px=None):
    """The `soft()` kernel of a production shot: mix(source, gaussian(source, sigma), mix_amount) on premultiplied channels.

    The result is a sharp spike plus a Gaussian, so its measured step width is sigma_px * sqrt(mix_amount)
    (variance adds with the weight). mix_amount 0 returns the input, 1 a plain Gaussian.
    """
    if not _is_socket(mix_amount):
        if not 0 <= mix_amount <= 1:
            raise ValueError("mix must be in 0..1")
        if mix_amount == 0:
            return input_socket
        if mix_amount == 1:
            return gaussian(tree, input_socket, sigma_px, sigma_y_px)
    return mix(tree, input_socket, gaussian(tree, input_socket, sigma_px, sigma_y_px), mix_amount)


def ensure_blur_group():
    """Compositor node group `blender2dkits.gaussian` (created once, then returned).

    Inputs: Image, Sigma (px), Sigma Y (px, negative = same as Sigma), Mix (0..1; 1 = plain Gaussian, less = soft()).
    Output: Image. Uses GROUP_SIZE_PER_SIGMA (3.03; within 1.5 % over 0.55-49 px, 3 % at the very smallest).
    """
    g = bpy.data.node_groups.get(GROUP_NAME)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(GROUP_NAME, "CompositorNodeTree")
    it = g.interface

    def sock(name, io, kind, default=None, lo=None, hi=None, desc=""):
        s = it.new_socket(name=name, in_out=io, socket_type=kind)
        if default is not None:
            s.default_value = default
        if lo is not None:
            s.min_value = lo
        if hi is not None:
            s.max_value = hi
        s.description = desc
        return s

    sock("Image", "INPUT", "NodeSocketColor", (0, 0, 0, 1))
    sock("Sigma", "INPUT", "NodeSocketFloat", 4.0, 0.0, 1000.0, "Gaussian sigma in output pixels")
    sock("Sigma Y", "INPUT", "NodeSocketFloat", -1.0, -1.0, 1000.0, "Vertical sigma in pixels; negative = same as Sigma")
    sock("Mix", "INPUT", "NodeSocketFloat", 1.0, 0.0, 1.0, "1 = Gaussian only; less keeps that share of the sharp image")
    sock("Image", "OUTPUT", "NodeSocketColor")
    gi = g.nodes.new("NodeGroupInput")
    go = g.nodes.new("NodeGroupOutput")
    gi.location, go.location = (-700, 0), (500, 0)

    def math_node(op, a=None, b=None):
        n = g.nodes.new("ShaderNodeMath")
        n.operation = op
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if _is_socket(v):
                g.links.new(v, n.inputs[i])
            else:
                n.inputs[i].default_value = v
        return n.outputs[0]

    sx, sy_in = gi.outputs["Sigma"], gi.outputs["Sigma Y"]
    # effective sigma y = sx + (sy >= 0) * (sy - sx)
    has_y = math_node("GREATER_THAN", sy_in, -0.5)
    ey = math_node("ADD", sx, math_node("MULTIPLY", has_y, math_node("SUBTRACT", sy_in, sx)))
    c = g.nodes.new("ShaderNodeCombineXYZ")
    g.links.new(math_node("MULTIPLY", sx, GROUP_SIZE_PER_SIGMA), c.inputs[0])
    g.links.new(math_node("MULTIPLY", ey, GROUP_SIZE_PER_SIGMA), c.inputs[1])
    b = g.nodes.new("CompositorNodeBlur")
    b.inputs["Type"].default_value = "Gaussian"
    g.links.new(gi.outputs["Image"], b.inputs["Image"])
    g.links.new(c.outputs[0], b.inputs["Size"])
    g.links.new(mix(g, gi.outputs["Image"], b.outputs["Image"], gi.outputs["Mix"]), go.inputs["Image"])
    return g


# ---------------------------------------------------------------- measurement

def step_sigma(profile):
    """Sigma (px) of the edge spread of a 1-D step profile: sqrt of the variance of its normalised derivative."""
    import numpy as np
    w = np.diff(np.asarray(profile, dtype=float))
    total = w.sum()
    if abs(total) < 1e-9:
        return float("nan")
    w = w / total
    x = np.arange(len(w))
    mu = w @ x
    return float(math.sqrt(max(0.0, w @ (x - mu) ** 2)))


def measure_sigma(build, size=1024, channel=0, axis="x", premultiplied_alpha=False):
    """Render a 16-bit step edge through `build(tree, input_socket) -> output_socket`; return the measured sigma (px).

    axis "x": a (size x 16) frame, black | white with a vertical edge in the middle (horizontal blur is measured);
    axis "y": a (16 x size) frame with a horizontal edge (vertical blur). Raw view transform, no dither; the profile
    is read back from the 16-bit PNG as Non-Color. channel: 0-2 RGB, 3 alpha. premultiplied_alpha=True uses a
    transparent | opaque-white step (alpha edge, premultiplied colour) instead of black | white at alpha 1.
    Uses a temporary scene, image and node group, and removes them afterwards. Keep size >= 20 * sigma.
    """
    import os
    import shutil
    import tempfile
    import numpy as np
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    w, h = (size, 16) if axis == "x" else (16, size)
    sc = bpy.data.scenes.new("blender2dkits.blur.measure")
    img = bpy.data.images.new("blender2dkits.blur.step", w, h, alpha=True, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    img.alpha_mode = "CHANNEL_PACKED"
    px = np.zeros((h, w, 4), dtype=np.float32)
    px[..., 3] = 1.0
    if axis == "x":
        px[:, w // 2:, :3] = 1.0
        if premultiplied_alpha:
            px[:, : w // 2, 3] = 0.0
    else:  # the pixel buffer is bottom-up; the edge is mid-frame either way
        px[h // 2:, :, :3] = 1.0
        if premultiplied_alpha:
            px[: h // 2, :, 3] = 0.0
    img.pixels.foreach_set(px.ravel())
    folder = tempfile.mkdtemp(prefix="blender2dkits_blur_")
    path = os.path.join(folder, "step.png")
    tree = bpy.data.node_groups.new("blender2dkits.blur.measure", "CompositorNodeTree")
    try:
        r = sc.render
        r.engine = "BLENDER_WORKBENCH"
        r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
        r.film_transparent = True
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGBA"
        r.image_settings.color_depth = "16"
        r.dither_intensity = 0
        sc.view_settings.view_transform = "Raw"
        sc.view_settings.look = "None"
        sc.display_settings.display_device = "sRGB"
        comp_tree(sc, tree)
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        src = tree.nodes.new("CompositorNodeImage")
        src.image = img
        go = tree.nodes.new("NodeGroupOutput")
        tree.links.new(build(tree, src.outputs["Image"]), go.inputs["Image"])
        from . import core
        r.filepath = path
        core._render_output(sc)
        out = bpy.data.images.load(path)
        out.colorspace_settings.name = "Non-Color"
        arr = np.array(out.pixels[:], dtype=np.float64).reshape(h, w, 4)
        bpy.data.images.remove(out)
        prof = arr[h // 2, :, channel] if axis == "x" else arr[:, w // 2, channel]
        return step_sigma(prof)
    finally:
        bpy.data.images.remove(img)
        bpy.data.node_groups.remove(tree)
        bpy.data.scenes.remove(sc)
        shutil.rmtree(folder, ignore_errors=True)

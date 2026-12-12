import numpy as np
from .spatial import native_box
from .measures import flag, pair


def fit(cv, a, b, rect, cfg):
    x, y, w, h = rect
    mask = np.zeros_like(a)
    mask[y:y + h, x:x + w] = 255
    empty = dict(scale=None, dx=None, dy=None, center_dx=None, center_dy=None, inliers=0, inlier_ratio=0.)
    p = cv.goodFeaturesToTrack(a, cfg["features"], cfg["quality"], cfg["distance"], mask=mask)
    if p is None or len(p) < cfg["min_inliers"]:
        return empty
    win = cfg["window"]
    q, status, _ = cv.calcOpticalFlowPyrLK(a, b, p, None, winSize=(win, win), maxLevel=cfg["levels"])
    valid = status.ravel().astype(bool)
    if valid.sum() < 2:
        return empty
    m, ins = cv.estimateAffinePartial2D(p[valid], q[valid], method=cv.RANSAC, ransacReprojThreshold=cfg["ransac"])
    if m is None:
        return empty
    empty.update(inliers=int(ins.sum()), inlier_ratio=float(ins.mean()))
    if empty["inliers"] >= cfg["min_inliers"] and empty["inlier_ratio"] >= cfg["inlier_ratio"]:
        center = np.array([x+(w-1)/2,y+(h-1)/2])
        shift = m[:,:2] @ center + m[:,2] - center
        empty.update(center_dx=float(shift[0]),center_dy=float(shift[1]))
        empty.update(scale=float(np.hypot(*m[:, 0])), dx=float(m[0, 2]), dy=float(m[1, 2]))
    return empty


def zoom_summary(scales):
    zooms = {name: scale - 1 for name, scale in scales.items()}
    amounts = ", ".join(f"{name} {zoom:+.2%}" for name, zoom in zooms.items())
    magnitudes = [abs(zoom) for zoom in zooms.values()]
    if min(zooms.values()) < 0 < max(zooms.values()):
        ratio = "opposite directions"
    elif min(magnitudes) < 1e-9:
        ratio = "max/min n/a: stationary layer"
    else:
        ratio = f"max/min {max(magnitudes) / min(magnitudes):.1f}x"
    return f"{amounts} ({ratio})"


def motion_pairs(ctx):
    if ctx.motion_pairs is not None:
        return ctx.motion_pairs
    anchors = ctx.ids[::ctx.config["motion"]["stride"]]
    if anchors[-1] != ctx.ids[-1]:
        anchors.append(ctx.ids[-1])
    return zip(anchors,anchors[1:])


def motion(ctx):
    cfg = ctx.config["motion"]
    h, w = ctx.stats[0][ctx.ids[0]]["gray"].shape
    layers = ctx.layers or {"center": (int(.30 * w), 0, int(.68 * w) - int(.30 * w), h),
                            "left": (0, 0, int(.22 * w), int(.8 * h)),
                            "right": (int(.72 * w), 0, w - int(.72 * w), int(.8 * h))}
    if ctx.layers:
        for name, (x, y, width, height) in layers.items():
            if min(x, y) < 0 or min(width, height) < 1 or x + width > w or y + height > h:
                raise ValueError(f"Motion layer {name!r} outside aligned frame")
    rows, flags = [], []
    for start, end in motion_pairs(ctx):
        if start not in ctx.ids or end not in ctx.ids or start >= end:
            raise ValueError(f"Invalid motion pair: {start}, {end}")
        frame = f"F{start:04d}->F{end:04d}"
        scales = {}
        for name, rect in layers.items():
            flag_offset = len(flags)
            a, b = [fit(ctx.cv, s[start]["gray"], s[end]["gray"], rect, cfg) for s in ctx.stats]
            rows.append(pair(dict(frame=start, end=end, layer=name), a, b))
            r, p = a["scale"], b["scale"]
            for metric in ("transform","scale","displacement"):
                rows[-1]["comparable_"+metric] = int(None not in (r,p))
            if None in (r, p):
                if (r is None)!=(p is None):
                    flags.append(flag("M7",frame,"tracking",r,p,1,f"{name}: one-sided tracking loss"))
                    flags[-1].update(tile=name,layer=name,bbox=native_box(rect,(h,w),getattr(ctx,"resolution",(w,h))))
                continue
            scales[name] = (r, p)
            displacement = float(np.hypot(a["center_dx"]-b["center_dx"],a["center_dy"]-b["center_dy"]))
            tolerance = cfg["translation_fraction"]*np.hypot(w,h)
            rows[-1]["displacement_error_px"] = displacement
            rows[-1]["displacement_limit_px"] = tolerance
            if displacement>tolerance:
                flags.append(flag("M7",frame,"displacement",0,displacement,tolerance,
                                  f"{name}: layer translation differs (pixels)"))
            limit = max(cfg["floor"], abs(r - 1) * cfg["relative"])
            if abs(r - p) > limit:
                flags.append(flag("M7", frame, "scale", r, p, limit,
                                  f"{name} zoom: reference {r - 1:+.2%}, prototype {p - 1:+.2%}"))
            for item in flags[flag_offset:]:
                item.update(tile=name,layer=name,bbox=native_box(rect,(h,w),getattr(ctx,"resolution",(w,h))))
        if len(scales) >= 2:
            r, p = np.ptp(list(scales.values()), axis=0)
            if r > cfg["spread"] and p < r / cfg["factor"]:
                ref = zoom_summary({k: a for k, (a, b) in scales.items()})
                proto = zoom_summary({k: b for k, (a, b) in scales.items()})
                flags.append(flag("M7", frame, "whole-plate", r, p, r / cfg["factor"],
                                  f"Reference layers zoom {ref}; prototype {proto}: whole plate pushed as one"))
    valid = rows and all(r["comparable_transform"] for r in rows)
    return dict(rows=rows, flags=flags, incomplete=None if valid else "Missing required layer/pair motion")

import numpy as np
from .keyframes import events
from .measures import flag, pair, relative


def best_iou(cv, ink, hole, cfg):
    step = cfg["downsample"]
    native_h, native_w = ink.shape
    h, w = native_h, native_w
    size = max(1, w // step), max(1, h // step)
    source, target = [(cv.resize(m.astype(np.float32),size,interpolation=cv.INTER_AREA)>0).astype(np.uint8)
                      if step>1 else m for m in (ink,hole)]
    w, h = size
    target_area = cv.countNonZero(target)
    best = (0., 1., 0, 0)
    if not target_area or not cv.countNonZero(source):
        return best
    # Even a zero-overlap winner must belong to the requested search grid.
    best = (-1.,1.,0,0)
    xs = [(dx,round(dx*w/native_w)) for dx in cfg["dx"]]
    ys = [(dy,round(dy*h/native_h)) for dy in cfg["dy"]]
    sx = max(abs(delta) for _,delta in xs)+1
    sy = max(abs(delta) for _,delta in ys)+1
    tx,ty,tw,th = cv.boundingRect(target)
    start, end, inc = cfg["scale_range"]
    for scale in np.arange(start, end + .5 * inc, inc):
        affine = np.float32([[scale, 0, (1 - scale) * w / 2 + sx], [0, scale, (1 - scale) * h / 2 + sy]])
        warped = cv.warpAffine(source, affine, (w + 2 * sx, h + 2 * sy), flags=cv.INTER_NEAREST)
        wx,wy,ww,wh = cv.boundingRect(warped)
        warped_area = cv.countNonZero(warped)
        for dx,xshift in xs:
            for dy,yshift in ys:
                x, y = sx-xshift, sy-yshift
                # Restrict the exact integer counts to their possible support.
                # This avoids a full-canvas temporary for every candidate shift.
                area = warped_area
                if wx<x or wy<y or wx+ww>x+w or wy+wh>y+h:
                    area = cv.countNonZero(warped[y:y+h,x:x+w])
                left,top = max(tx,wx-x),max(ty,wy-y)
                right,bottom = min(tx+tw,wx+ww-x),min(ty+th,wy+wh-y)
                overlap = 0
                if left<right and top<bottom:
                    overlap = cv.countNonZero(cv.bitwise_and(
                        warped[y+top:y+bottom,x+left:x+right],target[top:bottom,left:right]))
                score = overlap / (target_area + area - overlap)
                if score > best[0]:
                    best = (score, float(scale), dx, dy)
    if step>1:
        _,scale,dx,dy = best
        h,w = ink.shape
        transform = np.float32([[scale,0,(1-scale)*w/2+dx],[0,scale,(1-scale)*h/2+dy]])
        native = cv.warpAffine(ink,transform,(w,h),flags=cv.INTER_NEAREST)
        union = cv.countNonZero(native | hole)
        best = (cv.countNonZero(native & hole)/max(1,union),scale,dx,dy)
    return best


def transition_pairs(ctx):
    cfg = ctx.config["transition"]
    timing = events(ctx.stats[0], ctx.ids, ctx.config["curve"], ctx.config["keyframes"]["flash_margin"])
    first = min((f for group in timing.values() for f in group), default=ctx.ids[0])
    pairs = {(f, f + cfg["k"]) for f in ctx.ids if f + cfg["k"] in ctx.ids}
    pairs.update((first, first + k) for k in cfg["long_offsets"] if first + k in ctx.ids)
    return sorted(pairs)


def transition(ctx, pairs=None):
    cv, cfg = ctx.cv, ctx.config["transition"]
    kernel = np.ones((cfg["opening"],) * 2, np.uint8)
    if pairs is None:
        pairs = transition_pairs(ctx)
    rows, flags = [], []
    for start, end in pairs:
        results = []
        for side in ctx.stats:
            a, b = side[start], side[end]
            h0, h1 = [cv.morphologyEx((d["diff"] <= cfg["hole_thresh"]).astype(np.uint8), cv.MORPH_OPEN, kernel)
                      for d in (a, b)]
            ink = a["gray"] < cfg["ink_thresh"]
            darkened = a["gray"].astype(np.int16) - b["gray"] > cfg["drop"]
            new = (h1 == 1) & (h0 == 0)
            dist = []
            if h0.any() and new.any():
                dist = cv.distanceTransform(1 - h0, cv.DIST_L2, 5)[new]
            _, lab, stats, _ = cv.connectedComponentsWithStats(h1)
            touched = np.unique(lab[h0.astype(bool)])
            seeds = np.flatnonzero(stats[1:, 4] >= cfg["seed_area"]) + 1
            score, scale, dx, dy = best_iou(cv, ink.astype(np.uint8), h1, cfg)
            results.append(dict(revealed_fraction=float(new.mean()), ink_to_hole=float(h1[ink].mean()) if ink.any() else None,
                                paper_to_cloud=float(darkened[~ink].mean()) if (~ink).any() else None,
                                recover=float((1 - h1)[h0 > 0].mean()) if h0.any() else None,
                                p50=float(np.median(dist)) if len(dist) else None,
                                p90=float(np.percentile(dist, 90)) if len(dist) else None,
                                seeds=len(np.setdiff1d(seeds, touched)), best_iou=score if ink.any() and h1.any() else None,
                                scale=scale, dx=dx, dy=dy))
        a, b = results
        rows.append(pair(dict(frame=start, end=end, iou_downsample=cfg["downsample"]), a, b))
        if bool(a["revealed_fraction"]) != bool(b["revealed_fraction"]):
            flags.append(flag("M9",f"F{start:04d}->F{end:04d}","reveal_activity",a["revealed_fraction"],
                              b["revealed_fraction"],0,"One side has no newly revealed pixels"))
        for k in ("revealed_fraction","ink_to_hole", "paper_to_cloud", "recover", "p50", "p90", "seeds", "best_iou"):
            rows[-1]["comparable_"+k] = int(None not in (a[k],b[k]))
            rows[-1]["evidence_"+k] = ("inapplicable" if a[k] is b[k] is None else
                                        "incomplete" if None in (a[k],b[k]) else "comparable")
            if (a[k] is None)!=(b[k] is None):
                flags.append(flag("M9",f"F{start:04d}->F{end:04d}",k,a[k],b[k],cfg["ratio"],
                                  "One-sided loss of transition evidence"))
            if None in (a[k], b[k]):
                continue
            limit = cfg["speed"] if k in ("p50","p90","seeds") else cfg["ratio"]
            error = relative(a[k], b[k]) if k in ("p50","p90","seeds") else abs(a[k] - b[k])
            if error > limit:
                flags.append(flag("M9", f"F{start:04d}->F{end:04d}", k, a[k], b[k], limit, "Transition differs"))
    return dict(rows=rows, flags=flags, incomplete=("No transition pair" if not rows else "Missing paired transition evidence"
                                                if any(v=="incomplete" for row in rows for k,v in row.items() if k.startswith("evidence_")) else None))

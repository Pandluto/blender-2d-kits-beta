"""Frame and sequence measurements. Ratios are fractions unless labelled otherwise."""
from functools import lru_cache
from copy import copy
from itertools import zip_longest

import numpy as np
from .frames import gray
from .objects import match_objects, main_subjects
from .spatial import native_box, edge_comparison, edge_groups, bounds, mask_box
from .keyframes import events
from .visual import distribution_image


def pair(row, ref, proto):
    for prefix, values in (("ref", ref), ("proto", proto)):
        row.update({f"{prefix}_{key}": value for key, value in values.items()})
    return row


def flag(dim, frame, metric, a, b, threshold, msg):
    return dict(dim=dim, frame=frame, metric=metric, ref=a, proto=b, threshold=threshold, msg=msg)


def relative(a, b, floor=1.):
    return abs(a - b) / max(abs(a), floor)


def threshold_units(over, limit):
    """Bound severity in threshold units. Exact-match rules use one native unit."""
    return float(min(10,max(0,over)/(limit or 1.)))


def exposure(ctx):
    cfg = ctx.config["exposure"]
    rows, flags = [], []
    for f in ctx.ids:
        values = []
        for side in (ctx.ref,ctx.proto):
            g = gray(side[f],ctx.cv)
            values.append({"mean": float(g.mean()), **{f"p{p:g}": v for p, v in zip(
                cfg["percentiles"], np.percentile(g, cfg["percentiles"]))}})
        a, b = values
        rows.append(pair({"frame": f}, a, b))
        for key in a:
            if key != "mean" and abs(a[key] - b[key]) > cfg["difference"]:
                flags.append(
                    flag(
                        "M1",
                        f,
                        key,
                        a[key],
                        b[key],
                        cfg["difference"],
                        "Percentile difference (code values)"))
    return dict(rows=rows, flags=flags)


def curve(ctx):
    result = _curve(ctx)
    groups = getattr(ctx,"groups",[ctx.ids])
    if len(groups)==1:
        return result
    # Cuts and flashes need both sides of a boundary. Easing and half-coverage
    # crossings are meaningful only against a single plate.
    local_metrics = ("power","half coverage")
    result["flags"] = [f for f in result["flags"] if f["metric"] not in local_metrics]
    rows = {r["frame"]:r for r in result["rows"]}
    for group in filter(None,groups):
        local = copy(ctx)
        local.ids = group
        part = _curve(local)
        result["flags"].extend(f for f in part["flags"] if f["metric"] in local_metrics)
        for r in part["rows"]:
            for prefix in ("ref_","proto_"):
                row = rows[r["frame"]]
                row[prefix+"power"] = r[prefix+"power"]
                events_key = prefix+"events"
                labels = [e for e in row[events_key].split(", ") if e and e!="half coverage"]
                if "half coverage" in r[events_key]:
                    labels.append("half coverage")
                row[events_key] = ", ".join(labels)
    return result


def _curve(ctx):
    cfg = ctx.config["curve"]
    rows = [{"frame": f} for f in ctx.ids]
    timings, powers = [], []
    flags = []
    for prefix, side in zip(("ref", "proto"), ctx.stats):
        timing = events(side, ctx.ids, cfg, ctx.config["keyframes"]["flash_margin"])
        timings.append(timing)
        covers = np.array([side[f]["cover"].mean() for f in ctx.ids])
        power = None
        if np.ptp(covers) > 0 and len(covers) > 2:
            target = (covers - covers.min()) / np.ptp(covers)
            if covers[-1] < covers[0]:
                target = 1 - target
            t = (np.array(ctx.ids) - ctx.ids[0]) / (ctx.ids[-1] - ctx.ids[0])
            candidates = np.linspace(*cfg["power_range"], cfg["power_steps"])
            power = float(candidates[np.argmin(((t**candidates[:, None] - target)**2).sum(1))])
        powers.append(power)
        for row, f, cover in zip(rows, ctx.ids, covers):
            data = side[f]
            values = dict(coverage=cover, luma=data["luma"], change=data["change"], power=power,
                          events=", ".join(k for k, v in timing.items() if f in v))
            for label, cells in zip(("coverage", "luma", "change"), data["regions"]):
                values.update({f"{label}_{i}": v for i, v in enumerate(cells)})
            row.update({f"{prefix}_{k}": v for k, v in values.items()})
    for name in sorted(set(timings[0]) | set(timings[1])):
        for a, b in zip_longest(*(timing.get(name, []) for timing in timings)):
            if a is None or b is None or abs(a - b) > cfg["event_frames"]:
                flags.append(
                    flag(
                        "M3",
                        a if a is not None else b,
                        name,
                        a,
                        b,
                        cfg["event_frames"],
                        "Event missing or mistimed"))
    if None not in powers and relative(*powers,floor=.1) > cfg["power"]:
        flags.append(flag("M3", ctx.ids[-1], "power", *powers, cfg["power"], "Coverage easing exponent differs"))
    return dict(rows=rows, flags=flags)


def geometry(cv, mask, cfg):
    n, labels, boxes, _ = cv.connectedComponentsWithStats(mask)
    areas, circular, rough = [], [], []
    spikes = 0
    for i in np.flatnonzero(boxes[1:, 4] >= cfg["min_area"]) + 1:
        x, y, w, h, area = boxes[i]
        local = (labels[y:y + h, x:x + w] == i).astype(np.uint8)
        contours, _ = cv.findContours(local, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv.contourArea)
        per = cv.arcLength(contour, True)
        hull = cv.convexHull(contour)
        if per > 0:
            circular.append(4 * np.pi * cv.contourArea(contour) / per**2)
            rough.append(per / max(cv.arcLength(hull, True), 1))
        areas.append(area)
        if area > cfg["large_area"] and len(hull) >= 3:
            try:
                defects = cv.convexityDefects(contour, cv.convexHull(contour, returnPoints=False))
            except cv.error:  # Self-touching digital contour has no ordered convex defects.
                defects = None
            if defects is not None:
                spikes += int((defects.reshape(-1, 4)[:, 3] > 256 * cfg["depth"]).sum())
    return dict(count=len(areas), median=float(np.median(areas)) if areas else 0,
                p90=float(np.percentile(areas, 90)) if areas else 0,
                circularity=float(np.mean(circular)) if circular else 0,
                roughness=float(np.mean(rough)) if rough else 0, spikes=spikes)


def object_measure(ctx,f):
    cfg = ctx.config["objects"]
    ref,proto = ctx.native_pair(f) if hasattr(ctx,"native_pair") else (ctx.ref[f],ctx.proto[f])
    pairs,proto_objects = match_objects(ctx.cv,ref,proto,ctx.config)
    subjects = [main_subjects([r for r,_ in pairs]),main_subjects(proto_objects)]
    flags = []
    for r,p in pairs:
        evidence = {}
        severity = 1.
        if p is None:
            evidence["presence"] = [True,False]
        else:
            severity = 0.
            for key,limit in (("area",cfg["area_error"]),("spikes",cfg["spike_error"])):
                err = relative(r[key],p[key]) if key=="area" else abs(r[key]-p[key])
                if err>limit:
                    evidence[key] = [r[key],p[key]]
                    severity = max(severity,threshold_units(err-limit,limit))
            levels = r["spikes_by_level"].keys() & p["spikes_by_level"].keys()
            if (r["layered_stars"] != p["layered_stars"] or
                    (r["layered_stars"] and any(abs(r["spikes_by_level"][k]-p["spikes_by_level"][k])>
                                                cfg["spike_error"] for k in levels))):
                evidence["layered_stars"] = [r["spikes_by_level"],p["spikes_by_level"]]
                severity = max(1.,severity)
            for colour,value in r["colours"].items():
                other = p["colours"][colour]
                error = abs(value-other)
                if error>cfg["hue_error"]:
                    evidence[colour] = [value,other]
                    severity = max(severity,threshold_units(error-cfg["hue_error"],cfg["hue_error"]))
        if evidence:
            x,y,w,h = r["bbox"]
            desc = []
            for key,(v,b) in evidence.items():
                if key=="presence":
                    desc.append("missing")
                elif key=="layered_stars":
                    desc.append("layered_stars")
                elif key in ("area","spikes"):
                    desc.append(f"{key} {v}->{b}")
                else:
                    desc.append(f"{key} {v:.0%}->{b:.0%}")
            msg = r["kind"]+" object: "+", ".join(desc)
            # Expose diagnostic evidence without publishing a completed quiz.
            def summary(obj):
                if obj is None:
                    return None
                return {k:obj[k] for k in ("kind","bbox","area","contrast","spikes_by_level","layered_stars","spike_geometry")
                        if k in obj}
            item = flag("M4",f,"object",summary(r),summary(p),"presence, area, spikes and interior colours",msg)
            flags.append(dict(item,bbox=r["bbox"],rect=bounds([r["bbox"],p["bbox"]]) if p else r["bbox"],
                              tile=f"{r['kind']}@{x},{y},{w},{h}",evidence=evidence,threshold_units=severity))
    return flags,subjects


def shape(ctx):
    cfg = ctx.config["shape"]
    if cfg["region"] not in ("cover", "frame"):
        raise ValueError("shape.region must be 'cover' or 'frame'")
    rows, flags = [], []
    from .blobs import statistics
    blob_cfg = ctx.config["blob"]
    subjects = {}
    for f in ctx.ids:
        row, failures = {"frame": f}, []
        regions = []
        shape_hw = ctx.stats[0][f]["gray"].shape
        resolution = getattr(ctx,"resolution",shape_hw[::-1])
        thresholds = [(n, str(n), np.less) for n in cfg["levels"]]
        thresholds += [(n, f"bright_{n}", np.greater) for n in cfg["bright_levels"]]
        for n, level, compare in thresholds:
            previous = len(failures)
            masks = [compare(s[f]["gray"], n).astype(np.uint8) for s in ctx.stats]
            if cfg["region"] == "cover":
                for mask, side in zip(masks, ctx.stats):
                    mask &= side[f]["cover"]
            a, b = [geometry(ctx.cv, m, cfg) for m in masks]
            union = np.count_nonzero(masks[0] | masks[1])
            iou = np.count_nonzero(masks[0] & masks[1]) / union if union else None
            row[f'applicable_{level}'] = bool(union)
            row[f"iou_{level}"] = iou
            for prefix, result in (("ref", a), ("proto", b)):
                row.update({f"{prefix}_{k}_{level}": v for k, v in result.items()})
            for k in ("count", "median", "p90"):
                if relative(a[k], b[k]) > cfg["relative"]:
                    failures.append((f"{level}/{k}", a[k], b[k]))
            if iou is not None and masks[0].mean() >= cfg["min_cover"] and iou < cfg["iou"]:
                failures.append((f"{level}/iou", None, iou))
            if len(failures)>previous:
                box = mask_box(masks[0]^masks[1],shape_hw,resolution)
                if box:
                    regions.append(box)
        if failures:
            details = [f"{k} {b:.4g} (<{cfg['iou']:.4g})" if a is None else
                       f"{k} {a:.4g}->{b:.4g}" for k, a, b in failures]
            flags.append(flag("M4", f, "shape", {k: a for k, a, b in failures if a is not None},
                              {k: b for k, a, b in failures}, [cfg["relative"], cfg["iou"]], "; ".join(details)))
            if regions:
                flags[-1]["bbox"] = bounds(regions)
        a,b = [statistics(ctx.cv,side[f],blob_cfg,images[f]) for side,images in zip(ctx.stats,(ctx.ref,ctx.proto))]
        pair(row,a,b)
        blob_flag_start = len(flags)
        blob_evidence = {"dark": {}, "bright": {}}
        hue_evidence = {}
        largest = 0.
        for key,v in a.items():
            if key.startswith("hue_"):
                _,hue,quantity = key.split("_")
                error = relative(v,b[key])
                hue_evidence.setdefault(hue,{})[quantity] = dict(ref=v,proto=b[key],relative_error=error)
                largest = max(largest,error)
                continue
            limit = blob_cfg["width_error" if "width" in key else
                             "roundness_error" if "roundness" in key else "count_error"]
            if None in (v,b[key]):
                if v == b[key]:
                    continue
                error, units = None, 1.  # One-sided loss of measurable contours
            else:
                error = relative(v,b[key]) if "count" in key else abs(v-b[key])
                if error <= limit:
                    continue
                units = threshold_units(error-limit,limit)
            polarity = "bright" if key.startswith("bright_") else "dark"
            blob_evidence[polarity][key] = dict(ref=v,proto=b[key],error=error,threshold=limit,
                                                threshold_units=units)
        for polarity,detail in blob_evidence.items():
            if detail:
                worst = max(detail,key=lambda key:detail[key]["threshold_units"])
                value = detail[worst]
                item = flag("M4",f,polarity+"_blob_distribution",value["ref"],value["proto"],value["threshold"],
                            f"{len(detail)} {polarity} blob measurements differ; worst: {worst}")
                flags.append(dict(item,evidence=detail,threshold_units=value["threshold_units"]))
        if largest>blob_cfg["count_error"]:
            item = flag("M4",f,"coloured_elongated_structures",0,largest,blob_cfg["count_error"],
                        "Elongated component counts or total skeleton lengths differ by hue")
            flags.append(dict(item,evidence=hue_evidence))
        if len(flags)>blob_flag_start:
            covers = [s[f]["cover"] for s in ctx.stats]
            box = mask_box(covers[0]|covers[1],shape_hw,resolution)
            if box:
                for item in flags[blob_flag_start:]:
                    item["bbox"] = box
        if hasattr(ctx,"spatial"):
            objects,subjects[f] = ctx.spatial[f]["objects"],ctx.spatial[f]["subjects"]
        else:
            objects,subjects[f] = object_measure(ctx,f)
        flags.extend(objects)
        row["ref_layered_stars"],row["proto_layered_stars"] = [
            sum(obj["layered_stars"] for obj in side) for side in subjects[f]]
        rows.append(row)
    applicable = any(r[f"applicable_{level}"] for r in rows for level in [label for _,label,_ in thresholds])
    return dict(rows=rows, flags=flags, inapplicable=not applicable and not flags and not any(any(s) for s in subjects.values()),subjects=subjects)


def edge_stats(ctx, g):
    cv = ctx.cv
    cfg = ctx.config["edge"]
    k = cfg["kernel"]
    mask = cv.Canny(cv.GaussianBlur(g, (k, k), 0), *cfg["canny"]) > 0
    fine, coarse = [], []
    blurred = cv.GaussianBlur(g, (0, 0), cfg["coarse_sigma"])
    for dx, dy in ((1, 0), (0, 1)):
        fine.append(cv.Sobel(g, cv.CV_32F, dx, dy)[mask])
        coarse.append(cv.Sobel(blurred, cv.CV_32F, dx, dy)[mask])
    result = dict(edge_density=float(mask.mean() * 100), sharpness=None, aniso=None, axis=None, radial=None,
                  spikes=geometry(cv, (g < cfg["dark"]).astype(np.uint8),
                                  {**ctx.config["shape"], "min_area": ctx.config["shape"]["large_area"] + 1})["spikes"])
    gx, gy = fine
    if gx.size and np.hypot(gx, gy).sum() > 0:
        mag = np.hypot(gx, gy)
        ang = np.arctan2(gy, gx)
        direction = (mag * np.exp(2j * ang)).sum() / mag.sum()
        y, x = np.nonzero(mask)
        radial = np.arctan2(y - g.shape[0] / 2, x - g.shape[1] / 2)
        result.update(sharpness=float((gx**2 + gy**2).mean() / max((coarse[0]**2 + coarse[1]**2).mean(), 1e-6)),
                      aniso=float(abs(direction)), axis=float(np.degrees(np.angle(direction) / 2) % 180),
                      radial=float(np.abs(np.cos(ang - radial)).mean()))
    return result


def spatial_measure(ctx,f):
    objects,subjects = object_measure(ctx,f)
    cfg = ctx.config["edge"]
    flags = []
    images = ctx.native_pair(f) if hasattr(ctx,"native_pair") else (ctx.ref[f],ctx.proto[f])
    _,tiles = edge_comparison(ctx.cv,*images)
    edge_score = max((t["score"] for t in tiles),default=0.)
    for group in edge_groups(tiles,cfg["disagreement"]):
        worst = max(group,key=lambda t:t["disagreement"])
        box = bounds([t["bbox"] for t in group])
        item = flag("M5",f,"edge_disagreement",0,worst["disagreement"],cfg["disagreement"],
                    f"Tolerated edge mismatch in {len(group)} connected tiles")
        flags.append(dict(item,bbox=box,rect=box,tile=group[0]["tile"],tiles=group,
                          threshold_units=threshold_units(worst["disagreement"]-cfg["disagreement"],cfg["disagreement"])))
    return dict(objects=objects,subjects=subjects,edges=flags,edge_score=edge_score)


def edges(ctx):
    cfg = ctx.config["edge"]
    rows, flags = [], []
    for f in ctx.ids:
        a, b = [edge_stats(ctx, s[f]["gray"]) for s in ctx.stats]
        rows.append(pair({"frame": f}, a, b))
        spatial = ctx.spatial[f] if hasattr(ctx,"spatial") else spatial_measure(ctx,f)
        flags.extend(spatial["edges"])
        rows[-1]["worst_edge_score"] = spatial["edge_score"]
        for key in ("sharpness", "edge_density", "spikes", "radial", "axis"):
            if a[key] is None or b[key] is None:
                continue
            delta = abs(a[key] - b[key])
            if key == "axis":
                if a["aniso"] <= cfg["aniso"]:
                    continue
                delta = min(delta, 180 - delta)
            elif key != "radial":
                delta /= max(a[key] + (key == "spikes"), .1)
            if delta > cfg[key]:
                flags.append(flag("M5", f, key, a[key], b[key], cfg[key], f"Edge {key} differs"))
    return dict(rows=rows, flags=flags)


@lru_cache(maxsize=1)
def ring_map(h,w):
    y, x = np.ogrid[:h, :w]
    radius = np.hypot((x + .5 - w / 2) / (w / 2), (y + .5 - h / 2) / (h / 2))
    rings = np.minimum(radius*4,3).astype("B")
    return rings, [np.count_nonzero(rings==i) for i in range(4)]


def distribution(ctx):
    cfg = ctx.config["distribution"]
    rows, flags = [], []
    rings,areas = ring_map(*ctx.stats[0][ctx.ids[0]]["gray"].shape)
    for f in ctx.ids:
        flag_start = len(flags)
        values = []
        for s in ctx.stats:
            cover = s[f]["cover"]
            cells = s[f]["regions"][0]
            counts = np.bincount(rings[cover],minlength=4)
            values.append({**{f"cell_{i}": v for i, v in enumerate(cells)},
                           **{f"ring_{i}": float(counts[i]/areas[i]) if areas[i] else None for i in range(4)}})
        a, b = [np.array(list(v.values())[:9]) for v in values]
        rows.append(pair({"frame": f}, *values))
        i = int(np.argmax(abs(a - b)))
        if abs(a[i] - b[i]) > cfg["cell"]:
            flags.append(
                flag(
                    "M8",
                    f,
                    "cell",
                    a[i],
                    b[i],
                    cfg["cell"],
                    f"Coverage differs in row {i // 3 + 1}, column {i % 3 + 1}"))
            flags[-1]["tile"] = f"tile_{i}"
        if a[4] < a.mean() * cfg["clear"] and b[4] > b.mean() * cfg["covered"]:
            flags.append(flag("M8", f, "center", a[4], b[4], [cfg["clear"], cfg["covered"]],
                              "center cleared in reference but still covered in prototype"))
            low,high = a.mean()*cfg["clear"], b.mean()*cfg["covered"]
            flags[-1].update(tile="tile_4", threshold_units=float(min(
                (low-a[4])/(low or 1.),(b[4]-high)/(high or 1.))))
        for item in flags[flag_start:]:
            i = int(item["tile"][5:])
            ry,rx = divmod(i,3)
            h,w = cover.shape
            def cut(length,index):
                return length//3*index+min(index,length%3)
            x,y = cut(w,rx),cut(h,ry)
            item["bbox"] = native_box([x,y,cut(w,rx+1)-x,cut(h,ry+1)-y],(h,w),getattr(ctx,"resolution",(w,h)))
        if f in ctx.keyframes:
            distribution_image(ctx, f, a, b)
    return dict(rows=rows, flags=flags)

from math import ceil

import numpy as np
from .config import DEFAULTS, load_config
from .frames import gray
from ._cv import cv, ReviewDependencyError


def grid(image):
    return [block for band in np.array_split(image, 3) for block in np.array_split(band, 3, axis=1)]


def plate_difference(rgb, plate, backend):
    if backend is None:
        return np.abs(rgb.astype(np.int16)-plate).max(2).astype(np.uint8)
    delta = backend.absdiff(rgb,plate)
    return np.maximum(np.maximum(delta[:,:,0],delta[:,:,1]),delta[:,:,2])


def describe(images, plates, ids, cfg, backend, previous=None):
    """Cache full-resolution curve inputs for M3 and M8."""
    plate = plates if backend is not None else plates.astype(np.int16)
    result = {}
    for f in ids:
        rgb = images[f]
        g = gray(rgb, backend)
        diff = plate_difference(rgb,plate,backend)
        cover = diff > cfg["curve"]["cover_thresh"]
        if previous is None:
            delta = np.zeros_like(g)
        elif backend is not None:
            delta = backend.absdiff(g,previous)
        else:
            delta = np.abs(g.astype(np.int16)-previous)
        result[f] = dict(gray=g, diff=diff, cover=cover,
                         luma=float(g.mean()), change=float(delta.mean()),
                         regions=[[float(b.mean()) if b.size else 0 for b in grid(v)]
                                  for v in (cover, g, delta)])
        previous = g
    return result


def flash_peaks(lights, margin):
    for i in range(1, len(lights) - 1):
        if lights[i - 1] < lights[i] > lights[i + 1]:
            neighbors = lights[max(0, i - 3):i] + lights[i + 1:i + 4]
            excess = lights[i] - np.median(neighbors)
            if excess > margin:
                yield i, excess


def events(stats, ids, cfg, flash_margin=None):
    """Curve timing markers used by M3 and M9."""
    changes = [stats[f]["change"] for f in ids]
    lights = [stats[f]["luma"] for f in ids]
    covers = [stats[f]["cover"].mean() >= cfg["crossing"] for f in ids]
    out = {}
    if max(changes) > 0:
        out["maximum change"] = [ids[np.argmax(changes)]]
    if flash_margin is None:
        flash_margin = DEFAULTS["keyframes"]["flash_margin"]
    out["flash"] = [ids[i] for i, _ in flash_peaks(lights, flash_margin)]
    out["cut"] = [f for f, d in zip(ids, changes) if d > cfg["cut_thresh"]]
    out["half coverage"] = [ids[i] for i in range(1, len(ids)) if covers[i] != covers[i - 1]]
    return out


def thumbnail(rgb, backend):
    h, w = rgb.shape[:2]
    scale = max(h, w) / 128
    if scale <= 1:
        return rgb
    if backend is None:
        return rgb[::ceil(scale), ::ceil(scale)].copy()
    return backend.resize(rgb, (max(1, round(w/scale)), max(1, round(h/scale))),
                          interpolation=backend.INTER_AREA)


def descriptor(rgb, plate, cfg, backend):
    img = thumbnail(rgb, backend)
    g = gray(img, backend)
    tiles = np.array([b.mean() if b.size else 0 for b in grid(g)])
    signed = img.astype(np.int16)
    chroma = signed - signed.min(2, keepdims=True)
    color = chroma.mean(axis=(0, 1))
    coverage = np.mean(np.abs(signed - plate).max(2) > cfg["curve"]["cover_thresh"])
    sample = g[::cfg["keyframes"]["feature_stride"], ::cfg["keyframes"]["feature_stride"]]
    if backend is not None:
        density = backend.Canny(sample, *cfg["edge"]["canny"]).mean() / 255
    elif sample.shape[1] > 1:
        density = np.mean(np.abs(np.diff(sample.astype(float), axis=1)) > cfg["edge"]["canny"][0])
    else:
        density = 0.
    light = g.mean()
    stage = [light / 255, (chroma.max(2) / np.maximum(signed.max(2), 1)).mean(), coverage, density]
    # Allow sparse compression residue on a nominally solid frame.
    solid = None
    if (img > 5).mean() < .001:
        solid = "black"
    elif (img < 250).mean() < .001:
        solid = "white"
    return dict(img=img, gray=g, tiles=tiles, color=color, stage=stage, light=light, solid=solid)


def excursion(before, current, after):
    """Largest channel or tile reversal, limited by its weaker side."""
    left, right = current - before, current - after
    return np.maximum(np.minimum(left, right), np.minimum(-left, -right)).max()


def effect_scores(rows, ids, cfg, backend):
    """Return weighted evidence per index. Back-to-back boundaries share an owner
    when the intervening image is a one-frame excursion."""
    scores = [{} for row in rows]

    def record(i, name, strength, weight):
        score = strength * weight
        scores[i][name] = max(scores[i].get(name, 0), score)

    changes = [0.] + [np.abs(a["img"].astype(np.int16) - b["img"]).mean()
                      for a, b in zip(rows, rows[1:])]
    owners = list(range(len(rows)))
    for i in range(1, len(rows)-1):
        before, row, after = rows[i-1:i+2]
        strength = min(changes[i:i+2])
        bridge = np.abs(before["img"].astype(np.int16) - after["img"]).mean()
        consecutive = ids[i+1] - ids[i-1] == 2
        if consecutive and strength >= 15 and bridge < .65 * strength:
            record(i, "single-frame insertion", strength - bridge, 12)
            owners[i+1] = i
        if consecutive and row["solid"] and row["solid"] not in (before["solid"], after["solid"]):
            purity = 255 - row["light"] if row["solid"] == "black" else row["light"]
            record(i, "pure " + row["solid"], purity, 1.)
        # Two-sided tile excursions catch a reversal confined to one grid cell.
        flicker = excursion(before["tiles"], row["tiles"], after["tiles"])
        if flicker >= 8:
            record(i, "tile flicker", flicker, 1.)
        # A brief dark pulse can interrupt a bright shot just as a flash can.
        dip = min(before["light"], after["light"]) - row["light"]
        if dip > cfg["keyframes"]["flash_margin"]:
            record(i, "dark pulse", dip, 3.)
        color_peak = excursion(before["color"], row["color"], after["color"])
        if color_peak >= 16:
            record(i, "chroma jump", color_peak, 4.)
        left_window, right_window = rows[max(0,i-3):i], rows[i+1:i+4]
        # A desaturation pulse can last several frames. Use the most
        # desaturated frame, with a recovery on both sides of the trough.
        chroma = row["stage"][1]
        if before["stage"][1] >= chroma < after["stage"][1]:
            drop = min(max(r["stage"][1] for r in window)
                       for window in (left_window, right_window)) - chroma
            if drop * 255 >= 16:
                record(i, "chroma jump", drop * 255, 3.)
    for i, excess in flash_peaks([r["light"] for r in rows], cfg["keyframes"]["flash_margin"]):
        record(i, "flash", excess, 1.)
    if max(changes) > 0:
        i = int(np.argmax(changes))
        record(owners[i], "maximum change", changes[i], 1.)
    for i in range(1, len(rows)):
        prev, row = rows[i-1:i+1]
        at = owners[i]
        if changes[i] > cfg["curve"]["cut_thresh"]:
            record(at, "cut", changes[i], 1.)
        color = np.abs(row["color"] - prev["color"]).max()
        if color >= 16:
            record(at, "chroma jump", color, 2.)
        coverage = cfg["curve"]["crossing"]
        a, b = prev["stage"][2], row["stage"][2]
        if (a >= coverage) != (b >= coverage):
            record(at, "half coverage", abs(a-b)*255, .25)
        # Coarse redistribution is also detectable without OpenCV. Subtract
        # the global exposure shift before measuring the typical tile change.
        tile_delta = row["tiles"] - prev["tiles"]
        redistribution = np.median(np.abs(tile_delta - tile_delta.mean()))
        if redistribution >= 20:
            record(at, "composition jump", redistribution, 1.)
        if changes[i] > 1 and backend is not None and min(row["gray"].shape) >= 4:
            shift, confidence = backend.phaseCorrelate(prev["gray"].astype(np.float32),
                                                       row["gray"].astype(np.float32))
            distance = np.linalg.norm(shift) / max(row["gray"].shape)
            if confidence >= .1 and distance >= .05:
                record(at, "composition jump", min(distance, .5)*255, 1.5)
    # A jump in a quiet passage is more salient than the same change during
    # sustained motion. Exclude the two boundaries of the candidate frame.
    for i, evidence in enumerate(scores):
        background = changes[max(1,i-6):i] + changes[i+2:i+8]
        if background:
            scale = 32 / (16 + np.median(background))
            for name in evidence:
                evidence[name] *= scale
    return scores


def choose(rows, runs, cfg, backend, fps):
    ids = [f for run in runs for f in run]
    scores = {}
    for run in runs:
        scores.update(zip(run, effect_scores([rows[f] for f in run], run, cfg, backend)))
    features = [rows[f]["stage"] for f in ids]
    # Merge adjacent stages by the least increase in within-stage squared error (Ward).
    stages = [(i, i + 1, np.array(v)) for i, v in enumerate(features)]
    while len(stages) > max(1, cfg["keyframes"]["stages"]):
        costs = []
        for (a, b, u), (_, c, v) in zip(stages, stages[1:]):
            costs.append((b - a) * (c - b) / (c - a) * np.sum((u - v)**2))
        i = int(np.argmin(costs))
        a, b, u = stages[i]
        _, c, v = stages[i + 1]
        stages[i:i + 2] = [(a, c, ((b - a) * u + (c - b) * v) / (c - a))]
    for a, b, _ in stages:
        scores[ids[(a + b - 1) // 2]]["stage midpoint"] = .01

    fps = cfg["keyframes"]["fps"] if fps is None else fps
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError("Expected positive finite fps")
    span = ids[-1] - ids[0] + 1
    cap = max(2, cfg["keyframes"]["max"], ceil(span / fps * cfg["keyframes"]["picks_per_second"]))
    picks = {ids[0], ids[-1]}
    ranked = sorted((f for f in ids if scores[f]), key=lambda f: (-max(scores[f].values()), f))
    # Reserve a representative for each time segment, then compete globally.
    segments = min(cfg["keyframes"]["stages"], cap)

    def segment(f):
        return (f - ids[0]) * segments // span

    represented = {segment(f) for f in picks}
    for reserve in (True, False):
        for f in ranked:
            if len(picks) >= cap:
                break
            if reserve and segment(f) in represented:
                continue
            if all(abs(f - other) > 2 for other in picks):
                picks.add(f)
                represented.add(segment(f))
    return {f: (["start"] if f == ids[0] else []) + (["end"] if f == ids[-1] else []) +
            list(scores[f]) for f in sorted(picks)}


def keyframes(reference, plate_frame=None, config=None, *, fps=None):
    """Select {frame: reasons} from an ordered {frame: RGB uint8 array} mapping."""
    ids = sorted(reference)
    cfg = load_config(config)
    try:
        backend = cv()
    except ReviewDependencyError:
        backend = None
    plate = thumbnail(reference[ids[-1] if plate_frame is None else plate_frame], backend)
    rows = {f: descriptor(reference[f], plate, cfg, backend) for f in ids}
    return choose(rows, [ids], cfg, backend, fps)

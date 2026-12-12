"""CIEDE2000 (unit parametric weights) and prevalence-ranked Lab palettes."""
from functools import lru_cache

import numpy as np
from ..check import write_png
from .measures import flag, pair, relative, threshold_units
from .prediction import tiles
from .visual import palette_panel


def delta_e(a, b):
    l1, x1, y1 = map(float, a)
    l2, x2, y2 = map(float, b)
    chroma = (np.hypot(x1, y1) + np.hypot(x2, y2)) / 2
    gain = .5 * (1 - np.sqrt(chroma**7 / (chroma**7 + 25**7)))
    x1, x2 = x1 * (1 + gain), x2 * (1 + gain)
    c1, c2 = np.hypot(x1, y1), np.hypot(x2, y2)
    h1, h2 = np.arctan2(y1, x1) % (2 * np.pi), np.arctan2(y2, x2) % (2 * np.pi)
    dh = h2 - h1
    if dh > np.pi:
        dh -= 2 * np.pi
    elif dh < -np.pi:
        dh += 2 * np.pi
    if c1 * c2:
        h = (h1 + dh / 2) % (2 * np.pi)
    else:
        dh, h = 0, h1 + h2
    l, c = (l1 + l2) / 2, (c1 + c2) / 2
    rad = np.deg2rad
    t = 1 - .17 * np.cos(h - rad(30)) + .24 * np.cos(2 * h) + .32 * \
        np.cos(3 * h + rad(6)) - .20 * np.cos(4 * h - rad(63))
    dl = (l2 - l1) / (1 + .015 * (l - 50)**2 / np.sqrt(20 + (l - 50)**2))
    dc = (c2 - c1) / (1 + .045 * c)
    d_h = 2 * np.sqrt(c1 * c2) * np.sin(dh / 2) / (1 + .015 * c * t)
    rot = -2 * np.sqrt(c**7 / (c**7 + 25**7)) * np.sin(rad(60) * np.exp(-((np.degrees(h) - 275) / 25)**2))
    return float(np.sqrt(dl**2 + dc**2 + d_h**2 + rot * dc * d_h))


def palette(cv, rgb, cfg):
    pixels = rgb.reshape(-1, 3)
    sample = pixels[np.linspace(0, len(pixels) - 1, min(len(pixels), cfg["samples"]), dtype=int)]
    lab = cv.cvtColor(sample[None].astype(np.float32) / 255, cv.COLOR_RGB2Lab).reshape(-1, 3)
    count = min(len(lab), cfg["clusters"])
    if count == 1:
        return [(lab[0], 1.)]
    cv.setRNGSeed(cfg["seed"])
    _, labels, colors = cv.kmeans(lab, count, None, (cv.TERM_CRITERIA_EPS | cv.TERM_CRITERIA_MAX_ITER, cfg["iterations"], cfg["epsilon"]),
                                  1, cv.KMEANS_PP_CENTERS)
    weights = np.bincount(labels.ravel(), minlength=count) / len(labels)
    return [(colors[i], weights[i]) for i in np.argsort(-weights, kind="stable")]


def match_palette(reference, prototype):
    """Minimize total CIEDE2000 distance with a one-to-one assignment."""
    costs = [[delta_e(a, b) for b, _ in prototype] for a, _ in reference]

    @lru_cache(maxsize=None)
    def assign(row, used):
        if row == len(reference):
            return 0.0, ()
        options = []
        for col, distance in enumerate(costs[row]):
            if not used & (1 << col):
                tail, columns = assign(row + 1, used | (1 << col))
                options.append((distance + tail, (col, *columns)))
        return min(options)

    _, columns = assign(0, 0)
    return [prototype[col] for col in columns], [costs[i][col] for i, col in enumerate(columns)]


def hue_distance(a, b):
    """Circular earth mover distance on saturated hue histograms, in degrees."""
    mass_a, mass_b = 1-a[-1], 1-b[-1]
    distance = 90*abs(mass_a-mass_b)
    if min(mass_a,mass_b)>0:
        flow = np.cumsum(a[:-1]/mass_a-b[:-1]/mass_b)
        distance += min(mass_a,mass_b)*360*np.mean(np.abs(flow-np.median(flow)))
    return float(distance)


def tile_colors(cv, image, options):
    result = []
    for _,(ys,xs) in tiles(image.shape,options["tile"]):
        rgb = image[ys,xs]
        lab = cv.cvtColor(rgb.astype(np.float32)/255,cv.COLOR_RGB2Lab)
        hsv = cv.cvtColor(rgb,cv.COLOR_RGB2HSV)
        saturation = hsv[:,:,1]
        floor = options["saturation"]
        selected = saturation>floor
        hue = hsv[:,:,0][selected].astype(np.int32)
        # Fade in near the saturation cutoff: a one-code perturbation of a grey
        # patch must not be interpreted as a jump between neutral and full hue.
        weight = np.minimum(1.,(saturation[selected].astype(float)-floor)/max(1,floor))
        bins = options["hue_bins"]
        histogram = np.bincount(hue*bins//180,weights=weight,minlength=bins+1).astype(float)
        # A handful of saturated compression speckles cannot represent the whole tile.
        support = max(hue.size, min(64, rgb.shape[0]*rgb.shape[1]*.01), 1)
        histogram /= support
        histogram[-1] = max(0.,1-histogram[:-1].sum())
        rect = [xs.start,ys.start,rgb.shape[1],rgb.shape[0]]
        result.append((rect,lab.mean(axis=(0,1)),histogram))
    return result


def coherent(candidates, minimum, size, limit):
    if any(max(t["ref"],t["proto"]) > 2*limit for t in candidates):
        return True
    for side in ("ref","proto"):
        pending = {(t["rect"][0]//size,t["rect"][1]//size) for t in candidates if t[side]>limit}
        while pending:
            stack = [pending.pop()]
            count = 0
            while stack:
                x,y = stack.pop()
                count += 1
                if count >= minimum:
                    return True
                for neighbor in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                    if neighbor in pending:
                        pending.remove(neighbor)
                        stack.append(neighbor)
    return False


def temporal_flags(previous, current, frame, row, cfg, size):
    flags = []
    for metric,index,measure,limit in (("temporal_de",1,delta_e,cfg["jump_de"]),
                                       ("temporal_hue",2,hue_distance,cfg["jump_hue"])):
        candidates = []
        for i,(a,b,c,d) in enumerate(zip(*previous,*current)):
            r,p = measure(a[index],c[index]),measure(b[index],d[index])
            row[f"ref_{metric}_{i}"],row[f"proto_{metric}_{i}"] = r,p
            if (r>limit) != (p>limit):
                candidates.append(dict(tile=f"tile_{i}",rect=c[0],bbox=c[0],ref=r,proto=p))
        if coherent(candidates,cfg["min_tiles"],size,limit):
            worst = max(candidates,key=lambda t:max(t["ref"],t["proto"]))
            item = flag("M2",frame,metric,worst["ref"],worst["proto"],limit,
                        f"One-sided jump in {len(candidates)} tiles; worst {worst['tile']}")
            item.update(bbox=worst["rect"],tiles=candidates,excess=threshold_units(max(worst["ref"],worst["proto"])-limit,limit))
            flags.append(item)
    return flags


def color_frame(ctx, f):
    cv,cfg = ctx.cv,ctx.config["color"]
    flags,panel = [],None
    values, palettes, distributions = [], [], []
    for imgs in (ctx.ref, ctx.proto):
        hsv = cv.cvtColor(imgs[f], cv.COLOR_RGB2HSV)
        hist = cv.calcHist([imgs[f]],[0,1,2],None,[8,8,8],[0,256]*3)
        distributions.append(hist/hist.sum())
        angles = np.arange(180) * np.pi / 90
        counts = np.bincount(hsv[..., 0].ravel(), weights=hsv[..., 1].ravel(), minlength=180)
        hue = np.dot(counts, np.exp(1j * angles))
        values.append(dict(saturation=float(hsv[..., 1].mean()),
                           hue=float(np.degrees(np.angle(hue)) % 360) if abs(hue) > 1e-8 else None))
        if f in ctx.keyframes:
            palettes.append(palette(cv, imgs[f], cfg))
    saturation = [v["saturation"] for v in values]
    if relative(*saturation) > cfg["saturation"]:
        flags.append(flag("M2", f, "saturation", *saturation, cfg["saturation"], "Frame saturation differs"))
    row = pair({"frame": f}, *values)
    tv = float(abs(distributions[0]-distributions[1]).sum()/2)
    row["distribution_tv"] = tv
    if tv>cfg["histogram_error"]:
        flags.append(flag("M2",f,"distribution_tv",0,tv,cfg["histogram_error"],"Frame RGB histogram differs"))
    row["palette_sample_limit"] = cfg["samples"]
    if palettes:
        palettes[1], scores = match_palette(*palettes)
        weight_error = sum(abs(a[1]-b[1]) for a,b in zip(*palettes))/2
        row["weight_tv"] = weight_error
        if weight_error>cfg["weight_error"]:
            flags.append(flag("M2",f,"weight_tv",0,weight_error,cfg["weight_error"],"Matched palette weights differ"))
        row["dominant_delta_e"] = scores[0]
        if scores[0] > cfg["delta_e"]:
            ref_lab, proto_lab = [p[0][0].tolist() for p in palettes]
            flags.append(flag("M2", f, "dominant_delta_e", ref_lab, proto_lab, cfg["delta_e"],
                              f"Dominant Lab colors differ (CIEDE2000 {scores[0]:.2f})"))
        panel = palette_panel(cv, f, palettes, scores)
    grids = [tile_colors(cv,img,ctx.config["breakdown"]) for img in ctx.native_pair(f)]
    return row,flags,panel,grids


def color(ctx):
    cfg = ctx.config["color"]
    rows,flags,panels = [],[],[]
    previous = None
    for f in ctx.ids:
        row,static,panel,grids = color_frame(ctx,f)
        flags.extend(static)
        if panel is not None:
            panels.append(panel)
        if previous is not None and previous[0] == f-1:
            flags.extend(temporal_flags(previous[1],grids,f"F{f-1:04d}->F{f:04d}",row,cfg,
                                        ctx.config["breakdown"]["tile"]))
        previous = f,grids
        rows.append(row)
    if panels:
        write_png(ctx.out / "palettes.png", np.vstack(panels))
    return dict(rows=rows, flags=flags)

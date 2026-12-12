"""Local edge spread and radial autocorrelation in source pixels."""
from math import erf
import numpy as np
from .measures import flag, pair, relative


def texture_stats(ctx, g):
    cv, cfg = ctx.cv, ctx.config["texture"]
    hf = g.astype(np.float32) - cv.GaussianBlur(g, (0, 0), cfg["highpass"])
    r = cfg["radius"]
    y, x = np.nonzero(cv.Canny(g, *ctx.config["edge"]["canny"]))
    edge_candidates = len(x)
    valid = (x >= r) & (y >= r) & (x < g.shape[1] - r) & (y < g.shape[0] - r)
    y, x = y[valid], x[valid]
    sigma = None
    if len(x):
        take = np.linspace(0, len(x) - 1, min(cfg["profiles"], len(x)), dtype=int)
        y, x = y[take], x[take]
        gx = cv.Sobel(g, cv.CV_32F, 1, 0)[y, x]
        gy = cv.Sobel(g, cv.CV_32F, 0, 1)[y, x]
        length = np.maximum(np.hypot(gx, gy), 1)
        offsets = np.arange(-r, r + 1)[None, :]
        xx = x[:, None] + (gx / length)[:, None] * offsets
        yy = y[:, None] + (gy / length)[:, None] * offsets
        profiles = cv.remap(g, xx.astype("f"), yy.astype("f"), cv.INTER_LINEAR).astype(float)
        contrast = profiles[:, -1] - profiles[:, 0]
        profiles = profiles[contrast >= cfg["contrast"]]
        if len(profiles) >= cfg["minimum"]:
            norm = (profiles - profiles[:, :1]) / (profiles[:, -1:] - profiles[:, :1])
            sigmas = np.geomspace(cfg["sigma_min"], r, cfg["sigma_steps"])
            offsets_fit = np.array(cfg["offsets"])
            grid = (offsets - offsets_fit[:, None, None]) / (np.sqrt(2) * sigmas[:, None])
            models = .5 * (1 + np.vectorize(erf)(grid)).reshape(-1, 2 * r + 1)
            models = (models - models[:, :1]) / (models[:, -1:] - models[:, :1])
            best = ((norm[:, None, :] - models)**2).mean(2).argmin(1)
            sigma = float(np.median(sigmas[best % len(sigmas)]))
    radii = []
    n = min(cfg["block"], *g.shape)
    y, x = np.ogrid[:n, :n]
    ring = np.rint(np.hypot(np.minimum(x, n - x), np.minimum(y, n - y))).astype(int).ravel()
    counts = np.maximum(1, np.bincount(ring))
    limit = cfg["blocks_per_axis"]
    for y0 in np.linspace(0, g.shape[0] - n, min(limit, max(1, g.shape[0] // n)), dtype=int):
        for x0 in np.linspace(0, g.shape[1] - n, min(limit, max(1, g.shape[1] // n)), dtype=int):
            patch = g[y0:y0 + n, x0:x0 + n].astype(float)
            ac = np.fft.ifft2(abs(np.fft.fft2(patch - patch.mean()))**2).real
            profile = np.bincount(ring, weights=ac.ravel()) / counts
            below = np.flatnonzero(profile[:n // 2 + 1] < profile[0] / np.e)
            if len(below):
                radii.append(below[0])
    return dict(edge_candidates=edge_candidates, high_frequency=float(hf.std()), sigma=sigma, scale=float(np.median(radii)) if radii else None)


def texture(ctx):
    cfg = ctx.config["texture"]
    rows, flags = [], []
    for f in ctx.ids:
        a, b = [texture_stats(ctx, s[f]["gray"]) for s in ctx.stats]
        rows.append(pair({"frame": f}, a, b))
        if abs(a["high_frequency"]-b["high_frequency"]) > cfg["energy_delta"]:
            flags.append(flag("M6",f,"high_frequency",a["high_frequency"],b["high_frequency"],
                              cfg["energy_delta"],"High-pass energy differs"))
        rows[-1]["comparable_high_frequency"] = 1
        for k in ("sigma", "scale"):
            rows[-1]["comparable_"+k] = int(None not in (a[k],b[k]))
            status = "comparable"
            if not rows[-1]["comparable_"+k]:
                signal = "edge_candidates" if k=="sigma" else "high_frequency"
                applicable = max(a[signal],b[signal])>0
                status = "incomplete" if applicable or a[k] is not b[k] else "inapplicable"
            rows[-1]["evidence_"+k] = status
            if (a[k] is None) != (b[k] is None):
                flags.append(flag("M6",f,k,a[k],b[k],cfg[k],"One-sided loss of texture evidence"))
            if None not in (a[k], b[k]) and relative(a[k], b[k],floor=.25 if k=="sigma" else 1.) > cfg[k]:
                flags.append(flag("M6", f, k, a[k], b[k], cfg[k], f"Texture {k} differs (px)"))
        if not (rows[-1]["comparable_scale"] or rows[-1]["comparable_sigma"]):
            rows[-1]["evidence_scale"] = rows[-1]["evidence_sigma"] = "incomplete"
    missing = any(not (r["comparable_sigma"] or r["comparable_scale"]) for r in rows)
    missing |= any(row["evidence_"+key]=="incomplete" for row in rows for key in ("scale","sigma"))
    return dict(rows=rows, flags=flags, incomplete="Insufficient comparable texture evidence" if missing else None)

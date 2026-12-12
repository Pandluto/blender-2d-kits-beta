"""Heuristic inspection of straight-alpha, uint8 RGBA assets."""
from pathlib import Path
import numpy as np
from ._cv import cv
from .config import load_config


def _rgba(source, backend):
    if isinstance(source, (str, Path)):
        raw = backend.imdecode(np.fromfile(source, np.uint8), backend.IMREAD_UNCHANGED)
        if raw is None or raw.ndim != 3 or raw.shape[2] != 4:
            raise ValueError("Expected an RGBA image")
        source = backend.cvtColor(raw, backend.COLOR_BGRA2RGBA)
    if source.dtype != np.uint8 or source.ndim != 3 or source.shape[2] != 4:
        raise ValueError("Expected uint8 straight-alpha RGBA")
    return source


def _scores(rgba, cfg, cv):
    rgb = rgba[:, :, :3].astype(np.float32)
    alpha = rgba[:, :, 3]
    solid = (alpha >= cfg["opaque"]).astype("f")
    rim = (alpha > 0) & (alpha < cfg["opaque"])
    k = (cfg["edge_window"],) * 2
    support = cv.blur(solid, k)
    rim &= support > 0
    core = cv.blur(rgb * solid[:, :, None], k) / np.maximum(support[:, :, None], 1e-7)
    delta = abs(rgb - core).max(2)
    fringe = rim & (delta >= cfg["color_delta"])
    grey = fringe & (np.ptp(rgb, axis=2) <= cfg["grey_chroma"])
    mask = (alpha >= cfg["contour_alpha"]).astype("B")
    contours = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0] if mask.min()==0 else []
    straight, square, rounds, areas = 0., 0., [], []
    g = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    # Also find enclosed RGB blocks in opaque texture.
    edges = cv.Canny(g.astype("B"), 40, 110) * (solid > 0)
    color_contours = cv.findContours(edges, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)[0]
    for idx, c in enumerate([*contours, *color_contours]):
        perimeter = cv.arcLength(c, True)
        area = cv.contourArea(c)
        if perimeter == 0 or area < cfg["min_area"]:
            continue
        poly = cv.approxPolyDP(c, cfg["line_tolerance"], True)[:, 0]
        if idx < len(contours):
            straight = max(straight, float(np.linalg.norm(np.roll(poly, 1, axis=0)-poly, axis=1).max()))
            rounds.append(4*np.pi*area/perimeter**2)
            areas.append(area)
        (_, _), (w, h), _ = cv.minAreaRect(c)
        corners = cv.approxPolyDP(c, max(1.5, .015*perimeter), True)
        if len(corners) == 4 and min(w,h) > 0 and area/(w*h) > .88:
            square = max(square, min(w,h)/max(w,h))
    symmetry = radial = 0.
    if contours and mask.min() == 0:
        x,y,w,h = cv.boundingRect(mask)
        m = mask[y:y+h,x:x+w]
        def iou(a,b):
            return float((a & b).sum()/max(1,(a | b).sum()))
        symmetry = max(iou(m,m[::-1]), iou(m,m[:,::-1]))
        moments = cv.moments(m, binaryImage=True)
        center = (moments["m10"]/moments["m00"], moments["m01"]/moments["m00"])
        area = cv.countNonZero(m)
        for angle in cfg["rotation_angles"]:
            matrix = cv.getRotationMatrix2D(center,angle,1)
            rotated = cv.warpAffine(m,matrix,(w,h),flags=cv.INTER_NEAREST)
            overlap = cv.countNonZero(m & rotated)
            # Rotated pixels outside the original box still contribute to union.
            radial = max(radial,overlap/max(1,2*area-overlap))
    texture = (g-cv.GaussianBlur(g,(0,0),2)) * cv.erode(solid,np.ones((5,5),np.uint8))
    peak = 0.
    if texture.std() >= cfg["texture_std"]:
        ac = np.fft.irfft2(abs(np.fft.rfft2(texture))**2, s=g.shape, axes=(0,1)).real
        y,x = np.ogrid[:g.shape[0], :g.shape[1]]
        radius = np.hypot(np.minimum(y,g.shape[0]-y), np.minimum(x,g.shape[1]-x))
        band = (radius >= cfg["min_period"]) & (radius <= max(g.shape)/3)
        if band.any():
            peak = float(ac[band].max()/ac[0,0])
    uniform = (len(areas) >= cfg["min_blobs"] and np.std(areas)/np.mean(areas) <= cfg["size_cv"])
    return dict(fringe=float(fringe.sum()/max(1,rim.sum())), grey_rim=float(grey.sum()/max(1,rim.sum())),
                straight=straight, mirror=symmetry, radial=radial,
                round_blobs=float(min(rounds)) if uniform else 0., repeat=peak, square=square)


def asset_check(paths_or_arrays, config=None):
    """Score straight-alpha RGBA assets and return per-input evidence and artifact flags."""
    cv2 = cv()
    cfg = load_config(config)["assets"]
    sources = paths_or_arrays
    if isinstance(sources, (str, Path, np.ndarray)):
        sources = [sources]
    results = []
    for i, source in enumerate(sources):
        scores = _scores(_rgba(source, cv2), cfg, cv2)
        results.append(dict(index=i, scores=scores,
                            flags=[k for k,v in scores.items() if v >= cfg["limits"][k]]))
    if not results:
        raise ValueError("Expected at least one asset")
    return dict(ok=not any(r["flags"] for r in results), assets=results)

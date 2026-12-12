"""One chart per metric, with a common y-axis across its small multiples."""
from math import ceil
from numbers import Real
import re

import numpy as np


def charts(ctx, name, rows):
    if ctx.cv is None or not rows:
        return []
    groups = {}
    for row in rows:
        group = row.get("layer", "")
        if not group and "end" in row:
            group = f"span {row['end'] - row['frame']}"
        groups.setdefault(group, []).append(row)

    panels = {}
    for group, samples in groups.items():
        for key in dict.fromkeys(k for row in samples for k in row):
            paired = key.startswith("ref_")
            shape_iou = name == "m4_shape" and key.startswith("iou_")
            if not paired and not (shape_iou or key == "dominant_delta_e"):
                continue
            metric = key.removeprefix("ref_")
            if metric in ("edge_candidates", "dx", "dy", "center_dx", "center_dy", "inliers", "inlier_ratio") or (name == "m9_transition" and metric == "scale"):
                continue
            keys = (key, "proto_" + metric) if paired else (key,)
            if not any(isinstance(row.get(k), Real) for row in samples for k in keys):
                continue
            family, suffix = metric, group or "whole frame"
            match = re.fullmatch(r"(.+)_(\d+)", metric)
            if match and name=="m2_color" and metric.startswith("temporal_"):
                family, index = match.groups()
                suffix = f"tile {index}"
            if match and name.startswith(("m3_", "m4_", "m8_")):
                family, index = match.groups()
                if name.startswith("m4_"):
                    suffix = f"threshold {index}"
                elif family == "ring":
                    suffix = f"ring {int(index) + 1}"
                else:
                    y, x = divmod(int(index), 3)
                    suffix = f"row {y + 1}, col {x + 1}"
            if name == "m4_shape" and metric.startswith(("width_p", "roundness_p", "dark_count_le_")):
                family, suffix = "blob_distributions", metric
            hue_band = re.fullmatch(r"hue_(\d+)_(count|length)",metric)
            if name == "m4_shape" and hue_band:
                band,quantity = hue_band.groups()
                family,suffix = "elongated_"+quantity,"hue "+band
            if name == "m9_transition" and metric in ("p50", "p90"):
                family, suffix = "reveal_distances", f"{metric.upper()} {group}"
            panels.setdefault(family, []).append((suffix, samples, keys))

    paths = []
    cv = ctx.cv
    for metric, parts in panels.items():
        values = [row[k] for _, samples, keys in parts for row in samples for k in keys
                  if isinstance(row.get(k), Real)]
        lo, hi = min(values), max(values)
        # Keep the nine spatial cells together; put the whole-frame curve below.
        parts.sort(key=lambda part: part[0] == "whole frame")
        cols = min(3, len(parts))
        width, height = (560 if cols == 1 else 340), 160
        canvas = np.full((40 + height * ceil(len(parts) / cols), cols * width, 3), 249, np.uint8)
        colors = ((165, 70, 15), (0, 95, 200))

        def label(value, point, color=(50, 50, 50)):
            cv.putText(canvas, str(value), point, cv.FONT_HERSHEY_SIMPLEX, .44, color, 1, cv.LINE_AA)

        label(f"{name}   {metric}", (8, 22))
        if len(parts[0][2]) == 2:
            label("REF", (cols * width - 115, 22), colors[0])
            label("PROTO", (cols * width - 74, 22), colors[1])
        for index, (caption, samples, keys) in enumerate(parts):
            top = 40 + index // cols * height
            left = index % cols * width

            def x(frame):
                duration = max(1, ctx.ids[-1] - ctx.ids[0])
                return left + 56 + round((width - 83) * (frame - ctx.ids[0]) / duration)

            label(caption, (left + 5, top + 14))
            label(f"{hi:.3g}", (left + 2, top + 35))
            label(f"{lo:.3g}", (left + 2, top + 124))
            label(ctx.ids[0], (left + 48, top + 147))
            label(ctx.ids[-1], (left + width - 49, top + 147))
            for frame in ctx.keyframes:
                cv.line(canvas, (x(frame), top + 25), (x(frame), top + 129), (205, 205, 205))
            for color, k in zip(colors, keys):
                previous = None
                for row in samples:
                    value = row.get(k)
                    if value is None:
                        previous = None
                        continue
                    y = top + 124 - round(92 * (value - lo) / (hi - lo)) if hi > lo else top + 78
                    point = x(row["frame"]), y
                    if previous:
                        cv.line(canvas, previous, point, color, 1, cv.LINE_AA)
                    cv.circle(canvas, point, 2, color, -1)
                    previous = point
        filename = "charts/" + re.sub(r"[^\w.-]+", "_", f"{name}_{metric}") + ".png"
        cv.imencode(".png", canvas)[1].tofile(ctx.out / filename)
        paths.append(filename)
    return paths

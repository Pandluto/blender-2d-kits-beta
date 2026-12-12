"""Native-grid backward prediction and optional fixed-QP encoder diagnostics."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import numpy as np


def tiles(shape, size):
    h, w = shape[:2]
    for y in range(0, h, size):
        for x in range(0, w, size):
            yield f"{x}_{y}", (slice(y,y+size), slice(x,x+size))


def residual(cv, a, b, cfg):
    ga, gb = [cv.cvtColor(rgb, cv.COLOR_RGB2GRAY) for rgb in (a,b)]
    try:
        dis = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM)
        flow = dis.calc(gb, ga, None)
    except (AttributeError, cv.error):
        flow = cv.calcOpticalFlowFarneback(gb, ga, None, .5, 4, 21, 4, 7, 1.5, 0)
    h,w = ga.shape
    yy,xx = np.indices((h,w), dtype=np.float32)
    xx += flow[:,:,0]
    yy += flow[:,:,1]
    pred = cv.remap(a, xx, yy, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    err = cv.absdiff(b,pred).mean(2,dtype=np.float32)
    valid = (xx >= 0) & (xx <= w-1) & (yy >= 0) & (yy <= h-1)
    def stats(region):
        v = err[region][valid[region]]
        if not v.size:
            return (0.,0.,0.)
        return float(v.mean()), float(np.percentile(v,95)), float((v >= cfg["unpredictable"]).mean())
    return stats(np.s_[:,:]), {key: stats(region) for key,region in tiles(ga.shape,cfg["tile"])}


def encoder(images, ids, cfg):
    if not cfg["encoder"]:
        return {}, "disabled"
    ff, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ff or not probe:
        return {}, "ffmpeg or ffprobe unavailable"
    shape = images[ids[0]].shape
    h,w = shape[:2]
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp)/"scan.mkv")
        cmd = [ff,"-v","error","-f","rawvideo","-pixel_format","rgb24","-video_size",f"{w}x{h}",
               "-framerate","30","-i","pipe:0","-c:v","libx264","-qp",str(cfg["qp"]),
               "-x264-params","scenecut=40:bframes=0","-pix_fmt","yuv444p",path]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with proc.stdin as pipe:
                    for f in ids:
                        image = images[f]
                        if image.shape != shape:
                            raise ValueError("Frame dimensions changed")
                        pipe.write(image.tobytes())
            except BrokenPipeError:
                pass
        if proc.returncode:
            return {}, "x264 encode failed"
        response = subprocess.run([probe,"-v","error","-select_streams","v:0","-show_frames",
                                   "-show_entries","frame=pict_type,pkt_size","-of","json",path],
                                  capture_output=True)
        if response.returncode:
            return {}, "ffprobe failed"
        frames = json.loads(response.stdout)["frames"]
        if len(frames) != len(ids):
            return {}, "encoder frame count mismatch"
        return dict(zip(ids,frames)), "fixed QP " + str(cfg["qp"])


def outlier(values, i, floor, cfg):
    window = cfg["window"]
    # A one-frame insertion produces two adjacent residual spikes. Leave a
    # guard sample on either side so its return edge cannot set the baseline.
    nearby = values[max(1,i-window):max(1,i-1)] + values[i+2:i+1+window]
    base = np.median(nearby) if nearby else 0.
    mad = np.median(np.abs(np.asarray(nearby)-base)) if nearby else 0.
    return values[i] > base + max(floor, cfg["spike_mad"]*mad)


def scan(cv, images, ids, config):
    cfg = config["breakdown"]
    codes, state = encoder(images, ids, cfg)
    rows, tile_rows = [], []
    prev = images[ids[0]]
    previous_luma = None
    for i,f in enumerate(ids):
        rgb = images[f]
        if rgb.shape != prev.shape:
            raise ValueError("Frame dimensions changed")
        if i:
            whole, local = residual(cv, prev, rgb, cfg)
        else:
            whole = (0.,0.,0.)
            local = {k:whole for k,_ in tiles(rgb.shape,cfg["tile"])}
        tile_rows.append(local)
        code = codes.get(f,{})
        mean = cv.mean(rgb)[:3]
        rows.append(dict(frame=f, mean_abs=whole[0], p95=whole[1], unpredictable=whole[2],
                         change=float(np.mean(cv.mean(cv.absdiff(prev,rgb))[:3])),
                         grade_step=float(np.mean(np.abs(np.subtract(mean,previous_luma)))) if i else 0.,
                         luma=float(np.dot(mean,[.299,.587,.114])), pict_type=code.get("pict_type",""),
                         packet_size=int(code.get("pkt_size",0)) if code else None))
        prev, previous_luma = rgb, mean
    series = {k:[r[k] for r in rows] for k in ("mean_abs","p95","unpredictable")}
    local_series = {k:list(map(list,zip(*(r[k] for r in tile_rows)))) for k in tile_rows[0]}
    sizes = [r["packet_size"] or 0 for r in rows]
    floors = [cfg["spike"], cfg["p95_floor"], cfg["fraction_floor"]]
    reasons = {f:[] for f in ids}
    starts = [ids[0]]
    cumulative = grade = residual_sum = 0.
    for i,(f,row) in enumerate(zip(ids,rows)):
        hit = reasons[f]
        cumulative += row["change"]
        grade += row["grade_step"]
        residual_sum += row["mean_abs"]
        row["cumulative_change"] = cumulative
        row["spiking_tiles"] = [k for k, channels in local_series.items() if i and
                                any(outlier(v,i,t,cfg) for v,t in zip(channels,floors))]
        predicted = bool(i and (row["spiking_tiles"] or any(
            outlier(v,i,t,cfg) for v,t in zip(series.values(),floors))))
        cut = i and row["mean_abs"] > config["curve"]["cut_thresh"]
        flash = 0 < i < len(ids)-1 and row["luma"]-max(rows[i-1]["luma"],rows[i+1]["luma"]) >= cfg["flash"]
        row["packet_spike"] = bool(i and codes and outlier(sizes,i,cfg["packet_floor"],cfg))
        row["residual_spike"] = predicted
        encoded = row["pict_type"] == "I" or row["packet_spike"]
        row["encoder_agreement"] = ("both" if predicted and encoded else "encoder only" if encoded else
                                    "residual only" if predicted else "neither") if codes else "unavailable"
        if predicted:
            hit.append("prediction spike")
        if cut:
            hit.append("cut")
        if flash:
            hit.append("flash")
        if encoded:
            hit.append("encoder I-frame" if row["pict_type"]=="I" else "encoder packet spike")
        unexplained = residual_sum >= cfg["cumulative_ratio"]*cumulative
        boundary = cut or (cumulative >= cfg["cumulative"] and (unexplained or grade >= cfg["grade_floor"]))
        if boundary and not cut:
            hit.append("cumulative change")
        if boundary and i:
            starts.append(f)
            hit.append("segment start")
            reasons[ids[i-1]].append("segment end")
        if predicted or flash or cut or (encoded and i):
            for j in (i-1,i+1):
                if 0 <= j < len(ids):
                    reasons[ids[j]].append("adjacent to spike")
        if predicted or flash or cut or encoded or boundary:
            cumulative = grade = residual_sum = 0.
    reasons[ids[0]].append("segment start")
    reasons[ids[-1]].append("segment end")
    for row in rows:
        row["reasons"] = sorted(set(reasons[row["frame"]]))
        row["key_frame"] = bool(row["reasons"])
    spans = [dict(start=f,end=e,plate=e) for f,e in zip(starts,[ids[ids.index(s)-1] for s in starts[1:]]+[ids[-1]])]
    return rows, tile_rows, spans, state

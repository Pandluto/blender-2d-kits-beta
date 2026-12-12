"""Repair history and native-resolution escalation evidence."""
from collections import Counter, defaultdict
import csv
from contextlib import contextmanager
import hashlib
import time
from textwrap import wrap
from pathlib import Path
import json
import os

import numpy as np

from ..check import _draw_text, write_png
from .frames import align, gray, tile_statistics
from .visual import jpeg
from .measures import relative, threshold_units
from .gate import frames_of, matched_lines
from .spatial import edge_comparison, overlap


@contextmanager
def exclusive(directory, name=".review.lock"):
    """Serialize publication and history decisions. The OS releases locks on exit."""
    with (directory / name).open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def cycle(directory, pair):
    ledger = directory / "review_attempts.jsonl"
    history = []
    if ledger.exists():
        with ledger.open(encoding="utf8") as stream:
            for line in stream:
                row = json.loads(line)
                if row.get("pair") not in (None,pair):
                    continue
                if row["status"] in ("PASS","RESET"):
                    history.clear()
                else:
                    history.append(row)
    return history


@contextmanager
def project_history(ref, proto, dest, requested):
    """Bind an input pair independently of packet names and caller-selected ledger paths."""
    proto = Path(proto).resolve()
    paths = [os.path.normcase(str(Path(p).resolve())) for p in (ref,proto)]
    pair = hashlib.sha256(json.dumps(paths).encode()).hexdigest()
    registry = proto.parent / ".review-history"
    registry.mkdir(exist_ok=True)
    binding = registry / (pair + ".json")
    default = next((p for p in (dest,*dest.parents) if p.name.lower()=="review"),proto.parent)
    desired = Path(requested or default).resolve()
    with exclusive(registry, pair+".lock"):
        if binding.exists():
            bound = Path(json.loads(binding.read_text(encoding="utf8")))
            if not (bound/"review_attempts.jsonl").is_file():
                raise ValueError("Registered review ledger missing; restore its history")
            if bound != desired:
                with exclusive(bound):
                    history = cycle(bound,pair)
                    if history:
                        yield bound,pair,history,["History directory changed during repair cycle"]
                        return
        desired.mkdir(parents=True,exist_ok=True)
        with exclusive(desired):
            ledger = desired/"review_attempts.jsonl"
            ledger.touch(exist_ok=True)
            pending = binding.with_suffix(".tmp")
            pending.write_text(json.dumps(str(desired)),encoding="utf8")
            pending.replace(binding)
            yield desired,pair,cycle(desired,pair),[]


def reset(directory, reason, pair=None):
    directory = Path(directory).resolve()
    ledger = directory/"review_attempts.jsonl"
    if not reason.strip() or not ledger.is_file():
        raise ValueError("Reset requires an existing ledger and a nonblank user-approved reason")
    with exclusive(directory):
        rows = [json.loads(line) for line in ledger.read_text(encoding="utf8").splitlines()]
        pairs = {row.get("pair") for row in rows if row["status"]!="RESET"}
        if pair is None:
            active = [p for p in pairs if cycle(directory,p)]
            if len(active)!=1:
                raise ValueError("Choose one open cycle using --pair and its ledger pair ID")
            pair = active[0]
        elif pair not in pairs or not cycle(directory,pair):
            raise ValueError("Unknown or closed review cycle")
        row = dict(status="RESET",timestamp=time.time(),reason=reason.strip(),pair=pair)
        with ledger.open("a",encoding="utf8") as stream:
            stream.write(json.dumps(row)+"\n")


SCORE_UNITS = "threshold units, capped at 10"


def excess(f):
    a,b,t = f["ref"],f["proto"],f["threshold"]
    dim,m = f["dim"],f["metric"]
    if "threshold_units" in f:
        return threshold_units(f["threshold_units"],1)
    if "excess" in f:
        return threshold_units(f["excess"],1 if f.get("tiles") else t)
    if a is None or b is None or isinstance(t,str):
        return 1.  # categorical evidence loss / aspect mismatch
    if dim=="M4" and m=="shape":
        return max(threshold_units(t[1]-v,t[1]) if k.endswith("/iou") else
                   threshold_units(relative(a[k],v)-t[0],t[0]) for k,v in b.items())
    if dim=="M2" and m=="dominant_delta_e":
        from .color import delta_e
        return threshold_units(delta_e(a,b)-t,t)
    if dim=="M7" and m=="whole-plate":
        return threshold_units(t-b,t)
    if not all(isinstance(v,(int,float,np.number)) for v in (a,b,t)):
        return 1.
    delta = abs(a-b)
    if dim=="M5" and m=="axis":
        delta = min(delta,180-delta)
    elif dim=="M5" and m!="radial":
        delta /= max(abs(a)+(m=="spikes"),.1)
    elif (dim,m)==("M3","power"):
        delta = relative(a,b,floor=.1)
    elif ((dim=="M6" and m!="high_frequency") or (dim,m)==("M2","saturation")
          or (dim=="M9" and m in ("p50","p90","seeds")) or (dim=="M4" and "count" in m)):
        delta = relative(a,b,floor=.25 if m=="sigma" else 1.)
    return threshold_units(delta-t,t)


def record(gate, flags, timestamp, history, cfg, deviations):
    values, descriptions = {}, {}
    unresolved = set(gate["unresolved"])
    open_keys = set()
    for f in flags:
        key = json.dumps([f["dim"],f["frame"],f["metric"],f.get("tile","frame")],separators=(",",":"))
        descriptions[key] = f.get("msg",f["metric"])
        if f["id"] in unresolved:
            open_keys.add(key)
        values[key] = max(values.get(key,0),excess(f))
    attempt = dict(score_units=SCORE_UNITS,timestamp=timestamp,status=gate["status"],flags=values,descriptions=descriptions,unresolved=sorted(open_keys),deviations=deviations)
    if gate["status"]=="PASS":
        return attempt
    cycle = []
    for row in history:
        if row["status"] in ("PASS","RESET"):
            cycle.clear()
        else:
            cycle.append(row)
    first = next((r for r in cycle if r["unresolved"]),None)
    if first:
        cycle = cycle[cycle.index(first):]
        factor = 1-cfg["improvement_margin"]
        stalled = False
        if len(cycle)>=2 and all(row.get("score_units")==SCORE_UNITS for row in cycle[-2:]):
            a,b = (row["flags"] for row in cycle[-2:])
            stalled = any((b[k]>=a[k] or b[k]>factor*a[k]) and
                          (values[k]>=b[k] or values[k]>factor*b[k]) for k in open_keys.intersection(cycle[-1]["unresolved"],cycle[-2]["unresolved"]))
        sticky = any(r["status"]=="ESCALATE" for r in cycle)
        expired = timestamp-first["timestamp"] >= 1200
        if sticky or expired or stalled:
            if sticky:
                reason = "An earlier attempt escalated and requires user review."
            elif expired:
                reason = "Twenty minutes elapsed since the first FAIL."
            else:
                reason = "The same outstanding flag missed the improvement margin twice."
            gate["escalation_reason"] = attempt["reason"] = reason
            attempt["status"] = gate["status"] = "ESCALATE"
            gate["ok"] = False
    return attempt


def severity(flags, active, k):
    by_frame = defaultdict(list)
    for flag in flags:
        for n in frames_of(flag):
            by_frame[n].append(flag)
    ranked = []
    for frame in active:
        items = by_frame[frame]
        metrics = Counter()
        metric_scores = Counter()
        for f in items:
            name = f"{f['dim']}/{f['metric']}"
            metrics[name] += 1
            metric_scores[name] += excess(f)
        leaders = sorted(metrics,key=lambda name:(-metrics[name],-metric_scores[name],name))[:3]
        ranked.append(dict(frame=frame,count=len(items),excess=sum(excess(f) for f in items),
                           dimensions=dict(Counter(f["dim"] for f in items)),top_metrics=[(name,metrics[name]) for name in leaders]))
    return sorted(ranked,key=lambda x:(-x["count"],-x["excess"],x["frame"]))[:k]


def _mae_color(background, mae):
    opacity = .65*np.minimum(mae/64,1)
    return (1-opacity)*background + opacity*np.array([255,56,0])


def _mae_legend(width):
    scale = 2 if width>=180 else 1
    pad = 3*scale
    legend = np.full((24*scale,width,3),24,np.uint8)
    _draw_text(legend,pad,pad,"TILE MAE",(245,245,245),scale)
    y = 14*scale
    _draw_text(legend,pad,y,"0",(245,245,245),scale)
    left = pad+8*scale
    right = min(width-pad-20*scale,left+96*scale)
    if right>left:
        ramp = np.linspace(0,64,right-left)[:,None]
        legend[y:y+7*scale,left:right] = _mae_color(128,ramp)
    _draw_text(legend,max(left,right)+2*scale,y,"64+",(245,245,245),scale)
    return legend


def overview(ctx, a, b, tiles, boxes, edges=None):
    h,w = a.shape[:2]
    width = min(1920,w)
    height = max(1,round(h*width/w))
    if ctx.cv is None:
        panels = [align(v,(height,width),None).copy() for v in (a,b)]
    else:
        panels = [ctx.cv.resize(v,(width,height),interpolation=ctx.cv.INTER_AREA) for v in (a,b)]
    heatmap = np.repeat(gray(panels[1],ctx.cv)[:,:,None],3,axis=2)
    panels.append(heatmap)
    for tile in tiles:
        x,y = tile["x"],tile["y"]
        x0,y0 = round(x*width/w),round(y*height/h)
        x1,y1 = round(min(x+256,w)*width/w),round(min(y+256,h)*height/h)
        area = heatmap[y0:y1,x0:x1]
        area[:] = _mae_color(area,tile["mae"])
    if edges is not None:
        masks = [ctx.cv.resize(e,(width,height),interpolation=ctx.cv.INTER_AREA)>0 for e in edges]
        heatmap[masks[0]] = (0,255,255)
        heatmap[masks[1]] = (245,70,240)
        heatmap[masks[0]&masks[1]] = 255
    for number,item in enumerate(boxes,1):
        x,y,bw,bh = item["bbox"]
        left,top = min(width-1,round(x*width/w)),min(height-1,round(y*height/h))
        right = max(left+1,round((x+bw)*width/w))
        bottom = max(top+1,round((y+bh)*height/h))
        for panel in panels:
            box = panel[top:bottom,left:right]
            box[:2] = box[-2:] = box[:,:2] = box[:,-2:] = (255,225,0)
            label_x = max(0,min(left+2,width-15))
            label_y = max(0,min(top+2,height-18))
            _draw_text(panel,label_x+3,label_y+3,str(number),(20,20,20),2)
            _draw_text(panel,label_x+2,label_y+2,str(number),(255,225,0),2)
        label = item["metric"].replace("_"," ")
        tx = max(0,min(width-6*len(label),label_x+16))
        _draw_text(heatmap,tx+1,label_y+5,label,(0,0,0),1)
        _draw_text(heatmap,tx,label_y+4,label,(255,225,0),1)
    legend = _mae_legend(width)
    if edges is not None:
        for i,(name,color) in enumerate((("REF EDGE",(0,255,255)),("PROTO EDGE",(245,70,240)),("BOTH",(255,255,255)))):
            _draw_text(legend,260+i*160,12,name,color,2)
    scale = 2 if width>=720 else 1
    lines = [line for number,box in enumerate(boxes,1) for line in
             wrap(f"{number}. {box['label']}",width=max(12,(width-8)//(6*scale)))]
    captions = np.full((len(lines)*10*scale,width,3),24,np.uint8)
    for i,line in enumerate(lines):
        _draw_text(captions,4,i*10*scale,line,(245,245,245),scale)
    return np.vstack([*panels,legend,captions])


def native_crop(a,b,tile,threshold):
    x,y = tile["x"],tile["y"]
    ref,proto = [v[y:y+256,x:x+256] for v in (a,b)]
    delta = np.abs(ref.astype(np.int16)-proto).max(axis=2).astype(np.uint8)
    mask = delta>threshold
    pad = np.pad(mask,1)
    interior = pad[:-2,1:-1] & pad[2:,1:-1] & pad[1:-1,:-2] & pad[1:-1,2:]
    contour = mask & ~interior
    difference = np.repeat(delta[:,:,None],3,axis=2)
    difference[contour] = (0,255,255)
    return np.hstack([ref,proto,difference])


def overview_boxes(frame,shape,flags,tiles,edge_tiles):
    h,w = shape
    by_xy = {tuple(t["bbox"][:2]):t for t in edge_tiles}
    for t in tiles:
        x,y = t["x"],t["y"]
        edge = by_xy.get((x,y),{})
        t["bbox"] = [x,y,min(256,w-x),min(256,h-y)]
        t["edge_score"] = edge.get("score",0.)
        t["disagreement"] = edge.get("disagreement",0.)
    # Native edge support is primary. A normalized colour error orders weak
    # or equally structural tiles without letting a flat colour wash dominate.
    ranked = sorted(tiles,key=lambda t:-(t["edge_score"]+t["mae"]/255))
    located = []
    for f in flags:
        if frame not in frames_of(f):
            continue
        for part in f.get("tiles",[f]):
            box = part.get("bbox",part.get("rect"))
            if not box or box==[0,0,w,h]:
                continue  # Frame-wide evidence cannot localize the discrepancy.
            x,y,bw,bh = box
            central = max(0.,1-float(np.hypot((x+bw/2-w/2)/(w/2),(y+bh/2-h/2)/(h/2)))/np.sqrt(2))
            weight = 1.
            score = excess(f)
            label = f["metric"]
            if label=="object":
                obj = f["ref"]
                weight += 8*central**2*np.sqrt(obj["area"]/(w*h))*obj["contrast"]/64
                label = f["msg"]
            elif label=="edge_disagreement":
                score = threshold_units(part["disagreement"]-f["threshold"],f["threshold"])
                weight += central*part["score"]/12
            elif label.startswith("temporal_"):
                score = threshold_units(max(part["ref"],part["proto"])-f["threshold"],f["threshold"])
            located.append(dict(bbox=box,metric=f["metric"],label=label,score=float(score*weight)))
    boxes = []
    candidates = sorted(located,key=lambda b:-b["score"])
    candidates.extend(dict(bbox=t["bbox"],metric="tile",label=f"edge score {t['edge_score']:.1f}, MAE {t['mae']:.1f}")
                      for t in ranked)
    for candidate in candidates:
        if all(overlap(candidate["bbox"],b["bbox"])<.65 for b in boxes):
            boxes.append(candidate)
            if len(boxes)==3:
                break
    return boxes,ranked


def packet(ctx, ranks, history, matches, flags=()):
    doc = ["# Escalation", "", "not passed, not deliverable", "未通过，不可交付", ""]
    doc.extend([*matched_lines(matches),history[-1]["reason"],"",
                "| Frame | Flags | Flags by dimension | Top metrics (count) | Total excess |",
                "|---:|---:|---|---|---:|"])
    for r in ranks:
        dimensions = ", ".join(f"{key} {n}" for key,n in sorted(r["dimensions"].items()))
        metrics = ", ".join(f"{name} ({n})" for name,n in r["top_metrics"])
        doc.append(f"| F{r['frame']:04d} | {r['count']} | {dimensions} | {metrics} | {r['excess']:.2f} |")
    threshold = ctx.config["inputs"]["contour_delta"]
    (ctx.out/"escalation").mkdir(parents=True,exist_ok=True)
    doc.extend(["", "Top reference, middle prototype, bottom tile-MAE heatmap. "
                "Orange intensity on the greyscale prototype shows tile MAE from 0 to 64 code values. "
                "Numbers locate measurement flags first, then tiles ranked by edge disagreement and colour MAE. "
                "Reference edges are cyan, prototype edges magenta and coincident edges white.",
                f"Native crops show reference, prototype and maximum absolute channel difference. "
                f"Cyan contours enclose differences above {threshold} code values.",""])
    for rank in ranks:
        f = rank["frame"]
        a,b = ctx.native_pair(f)
        tiles,_ = tile_statistics(a,b)
        edges,edge_tiles = edge_comparison(ctx.cv,a,b) if ctx.cv is not None else (None,[])
        boxes,ranked_tiles = overview_boxes(f,a.shape[:2],flags,tiles,edge_tiles)
        worst = ranked_tiles[:3]
        stem = f"escalation/F{f:04d}"
        image = overview(ctx,a,b,tiles,boxes,edges)
        if ctx.cv is None:
            view = stem+".png"
            write_png(ctx.out/view,image)
        else:
            view = stem+".jpg"
            jpeg(ctx,ctx.out/view,image,shrink=False)
        doc.extend([f"## F{f:04d}","",f"![Reference and prototype overview]({view})",""])
        for number,box in enumerate(boxes,1):
            doc.append(f"Box {number} {box['bbox']} — {box['label']}")
        doc.append("")
        for number,tile in enumerate(worst,1):
            path = f"{stem}_tile{number}.png"
            write_png(ctx.out/path,native_crop(a,b,tile,threshold))
            doc.extend([f"Native tile {number} at ({tile['x']}, {tile['y']}), MAE {tile['mae']:.2f}.",
                        f"![Native comparison, tile {number}]({path})",""])
    path = "escalation/history.csv"
    with (ctx.out/path).open("w",encoding="utf8",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dimension","frame","metric","tile","description",*[
            f"Attempt {n}: {row['status']} at {row['timestamp']} ({row.get('score_units','legacy raw excess')})"
            for n,row in enumerate(history,1)]])
        for key in sorted(set().union(*(r["flags"] for r in history))):
            description = next(r["descriptions"][key] for r in reversed(history) if key in r["flags"])
            writer.writerow([*json.loads(key),description,*[r["flags"].get(key,"absent") for r in history]])
    doc.append(f"[Per-difference history across {len(history)} attempts]({path})")
    (ctx.out/"ESCALATION.md").write_text("\n".join(doc)+"\n",encoding="utf8")

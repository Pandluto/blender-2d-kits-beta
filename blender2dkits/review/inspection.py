"""Generate and attest a reference inspection packet."""
import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from collections import defaultdict
import numpy as np
from ._cv import cv
from .config import load_config, scaled_config
from .diagnostics import diagnose
from .frames import CachedFrames, load
from .prediction import scan, tiles
from .sequence import discover


def _json(path, data):
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as stream:
        json.dump(data,stream,indent=2,allow_nan=False)
    Path(stream.name).replace(path)


def _csv(path, rows, keys=None):
    with path.open("w",newline="",encoding="utf8") as stream:
        writer = csv.DictWriter(stream,keys or list(rows[0]))
        writer.writeheader()
        writer.writerows({k:json.dumps(v) if isinstance(v,(list,dict)) else v for k,v in row.items()}
                        for row in rows)


def _image(cv, path, rgb):
    path.parent.mkdir(parents=True,exist_ok=True)
    data = cv.cvtColor(rgb,cv.COLOR_RGB2BGR) if rgb.ndim==3 else rgb
    cv.imencode(".png",data)[1].tofile(path)


def _hue_timeline(cv, out, ids, rows, bins):
    """Each cell gets one strip, with hue vertically and time horizontally."""
    colors = np.zeros((1,bins,3),np.uint8)
    colors[0,:,0] = (np.arange(bins)+.5)*180/bins
    colors[0,:,1:] = 255
    colors = cv.cvtColor(colors,cv.COLOR_HSV2RGB)[0]
    hist = { (r["frame"],r["cell"]): [r[f"bin_{i}"] for i in range(bins)] for r in rows }
    for start in range(0,len(ids),128):
        page = ids[start:start+128]
        canvas = np.full((30+9*(2*bins+3),100+len(page)*7,3),28,np.uint8)
        cv.putText(canvas,f"F{page[0]}..F{page[-1]}",(4,18),0,.5,(235,235,235),1)
        for cell in range(9):
            y = 27+cell*(2*bins+3)
            cv.putText(canvas,f"cell {cell}",(4,y+bins+4),0,.48,(235,235,235),1)
            for j,f in enumerate(page):
                distribution = hist.get((f,cell))
                if distribution is not None:
                    strip = (np.asarray(distribution)[:,None]*colors).astype("B")
                    canvas[y:y+2*bins,96+7*j:103+7*j] = strip.repeat(2,axis=0)[:,None,:]
        _image(cv,out/f"hue_timeline_{start//128+1:03d}.png",canvas)


def breakdown(ref_frames, out, config=None, *, ref_pattern="F{frame}.png", fps=None, source_fps=None):
    """Inspect a numbered reference directory or mapping of frame IDs to uint8 RGB arrays."""
    if any(not np.isfinite(v) or v <= 0 for v in (fps,source_fps) if v is not None):
        raise ValueError("FPS must be finite and positive")
    backend, cfg = cv(), load_config(config)
    options = cfg["breakdown"]
    if options["tile"] < 1 or options["window"] < 1 or options["hue_bins"] < 1:
        raise ValueError("tile, window and hue_bins must be positive")
    if cfg["transition"]["k"] < 1 or cfg["transition"]["downsample"] < 1:
        raise ValueError("transition.k and downsample must be positive")
    if isinstance(ref_frames,(str,Path)):
        ids = discover(ref_frames,ref_pattern)
        images = CachedFrames(ids,lambda f:load(ref_frames,ref_pattern,f,None,backend,cfg["inputs"]["background"]),3)
    else:
        ids = sorted(ref_frames)
        images = ref_frames
    if not ids or ids != list(range(ids[0],ids[-1]+1)):
        raise ValueError("Expected a nonempty consecutive reference sequence")
    if not isinstance(ref_frames,(str,Path)):
        for f in ids:
            a = images[f]
            if a.dtype != np.uint8 or a.ndim!=3 or a.shape[2]!=3:
                raise ValueError("Expected uint8 RGB")
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    # A partial rerun can never inherit a completed acknowledgement log.
    _json(out/"breakdown.json",dict(required=[],complete=False))
    _json(out/"coverage.json",[])
    rows,local,spans,encoder = scan(backend,images,ids,cfg)
    _csv(out/"frames.csv",rows)
    _csv(out/"tile_residuals.csv",[dict(frame=f,tile=k,mean_abs=v[0],p95=v[1],unpredictable=v[2])
                                  for f,group in zip(ids,local) for k,v in group.items()])
    _json(out/"segments.json",spans)
    canvas = np.full((220,800,3),242,np.uint8)
    points = []
    peak = max(1,max(r["mean_abs"] for r in rows))
    for i,r in enumerate(rows):
        x = 10+round(779*i/max(1,len(rows)-1))
        y = 195-round(155*r["mean_abs"]/peak)
        if r["key_frame"]:
            backend.line(canvas,(x,30),(x,195),(205,155,145))
        points.append((x,y))
    backend.polylines(canvas,[np.int32(points)],False,(35,70,155),2)
    backend.putText(canvas,f"Mean prediction residual (0..{peak:.1f})   F{ids[0]}..F{ids[-1]}   vertical = mandatory",
                    (8,20),0,.55,(20,20,20),1)
    _image(backend,out/"change_curve.png",canvas)
    required,mandatory = [],{}
    for i,r in enumerate(rows):
        if not r["key_frame"]:
            continue
        f = r["frame"]
        mandatory[f] = r["reasons"]
        required.append(str(f))
        prev,rgb = images[ids[max(0,i-1)]],images[f]
        size = cfg["breakdown"]["tile"]
        h,w = rgb.shape[:2]
        grid = np.full((h+2*((h-1)//size),w+2*((w-1)//size),3),128,np.uint8)
        for tile,region in tiles(rgb.shape,size):
            y,x = region[0].start,region[1].start
            patch = rgb[region]
            top,left = y+2*(y//size),x+2*(x//size)
            grid[top:top+patch.shape[0],left:left+patch.shape[1]] = patch
            token = f"{f}/{tile}"
            required.append(token)
            _image(backend,out/"tiles"/(token+".png"),np.hstack((prev[region],rgb[region])))
        _image(backend,out/"tiles"/f"F{f}_grid.png",grid)
    tables = defaultdict(list)
    def emit(name,f,values,sheet):
        rel = f"sheets/{name}/F{f}.png"
        if sheet.ndim == 2:
            sheet = backend.cvtColor(sheet,backend.COLOR_GRAY2RGB)
        caption = f"F{f}  {name}"
        if name in ("threshold","canny"):
            caption += "  " + "  |  ".join(v["level"] for v in values)
        sheet = backend.copyMakeBorder(sheet,26,0,0,0,backend.BORDER_CONSTANT,value=(25,25,25))
        backend.putText(sheet,caption,(6,18),0,.48,(255,255,255),1)
        _image(backend,out/rel,sheet)
        tables[name].extend(dict(frame=f,sheet=rel,**v) for v in values)
    cfg = scaled_config(cfg,images[ids[0]].shape[:2])
    hints = diagnose(backend,images,ids,spans,cfg,emit)
    for name in ("threshold","canny","transfer","material","morphology","rings","chromatic","sharpness","hue"):
        data = tables[name]
        if not data:
            # No within-segment temporal pair.
            panel = np.zeros((45,340,3),np.uint8)
            backend.putText(panel,"No within-segment pair",(8,30),0,.65,(255,255,255),1)
            emit(name,ids[0],[dict(status="No within-segment pair")],panel)
        _csv(out/(name+".csv"),data)
    _hue_timeline(backend,out,ids,tables["hue"],options["hue_bins"])
    (out/"hints.txt").write_text("".join(f"{k}: {v}\n" for k,v in hints.items()),encoding="utf8")
    manifest = dict(reviewed_fps=fps, source_fps=source_fps, complete=True,resolution=list(images[ids[0]].shape[1::-1]),frame_count=len(ids),encoder=encoder,config=cfg,
                    mandatory=mandatory,required=required)
    _json(out/"breakdown.json",manifest)
    return manifest


def _coverage(out):
    manifest = json.loads((out/"breakdown.json").read_text(encoding="utf8"))
    entries = json.loads((out/"coverage.json").read_text(encoding="utf8"))
    if not isinstance(entries,list) or not all(isinstance(v,str) for v in entries):
        raise ValueError("coverage.json must contain a list of frame and tile tokens")
    return set(manifest["required"]),set(entries)


def mark_viewed(out, items):
    """Acknowledge frame IDs or frame/x_y tile tokens actually inspected."""
    out = Path(out)
    required,viewed = _coverage(out)
    if isinstance(items,(str,int)):
        items = [items]
    viewed.update(map(str,items))
    if not viewed <= required:
        raise ValueError("Unknown frame/tile acknowledgement")
    _json(out/"coverage.json",sorted(viewed))
    return check_viewed(out)


def check_viewed(out):
    """Report missing frame and tile acknowledgements."""
    out = Path(out)
    required,viewed = _coverage(out)
    missing = sorted(required-viewed)
    return dict(ok=bool(required) and not missing and viewed<=required,missing=missing)

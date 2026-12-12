"""Worker-local frame access. Only paths, settings and compact measurement rows cross processes."""
from pathlib import Path
from typing import NamedTuple
from types import SimpleNamespace
from copy import copy
from ..check import write_png
import numpy as np

from .frames import CachedFrames, align, gray, load_rgba, composite, tile_statistics
from .spatial import mask_box
from .keyframes import describe, descriptor, thumbnail, plate_difference
from . import measures
from .color import color_frame, temporal_flags
from .texture import texture
from .motion import motion, motion_pairs
from .transition import transition, transition_pairs
from .visual import key_preview


class FrameSpec(NamedTuple):
    ref_dir: str | Path
    proto_dir: str | Path
    ref_pattern: str
    proto_pattern: str
    crop: tuple | None
    proto_crop: tuple | None
    shape: tuple
    source_shape: tuple
    policy: dict
    needed: list


def sources(spec, backend, capacity):
    (ref_dir,proto_dir,ref_pattern,proto_pattern,crop,proto_crop,shape,source_shape,policy,needed) = spec
    alignment = {}
    # Keep small shots hot. Large shots trade extra decodes for bounded RAM.
    def mapping(root, pattern, rectangle, reference):
        def read(f, target):
            rgba = load_rgba(root,pattern,f,None,backend)
            original = rgba.shape[1::-1]
            if rectangle is not None:
                x,y,w,h = rectangle
                if min(x,y)<0 or min(w,h)<1 or x+w>original[0] or y+h>original[1]:
                    raise ValueError("Crop outside input")
                rgba = rgba[y:y+h,x:x+w]
            ih,iw = rgba.shape[:2]
            if reference and (ih,iw)!=source_shape:
                raise ValueError("Reference dimensions change inside frame range")
            th,tw = target
            mismatch = iw*source_shape[0] != ih*source_shape[1]
            rh,rw = th,tw
            if mismatch and policy["aspect"]=="flag":
                factor = min(th/ih,tw/iw)
                rh,rw = max(1,round(ih*factor)),max(1,round(iw*factor))
            image = rgba
            if rgba[:,:,3].min()!=255:
                image = np.dstack((composite(rgba,policy["background"]),rgba[:,:,3]))
            if (rh,rw)!=(ih,iw):
                image = align(image,(rh,rw),backend)
            if (rh,rw)!=target:
                canvas = np.empty((th,tw,4),np.uint8)
                canvas[:] = [*policy["background"],0]
                x,y = (tw-rw)//2,(th-rh)//2
                canvas[y:y+rh,x:x+rw] = image
                image = canvas
            if target==shape:
                alignment.setdefault(f,{})["reference" if reference else "prototype"] = dict(
                    source=list(original), cropped=[iw,ih], scale=[rw/iw,rh/ih],
                    filter="identity" if (iw,ih)==(rw,rh) else "bilinear",
                    aspect_mismatch=mismatch, fitted=[rw,rh])
            return image
        return CachedFrames(needed,lambda f:read(f,shape),capacity),read
    ref_images,read_ref = mapping(ref_dir, ref_pattern, crop, True)
    proto_images,read_proto = mapping(proto_dir, proto_pattern, proto_crop, False)
    def rgb_frames(images):
        def rgb(f):
            image = images[f]
            return backend.cvtColor(image,backend.COLOR_RGBA2RGB) if backend is not None else image[:,:,:3]
        return CachedFrames(needed,rgb,capacity)
    ref,proto = rgb_frames(ref_images),rgb_frames(proto_images)
    def native_rgba(f):
        if shape==source_shape:
            return ref_images[f],proto_images[f]
        return read_ref(f,source_shape),read_proto(f,source_shape)
    def native_pair(f):
        return tuple(img[:,:,:3] for img in native_rgba(f))
    return SimpleNamespace(ref=ref,proto=proto,ref_images=ref_images,proto_images=proto_images,
                           native_rgba=native_rgba,native_pair=native_pair,alignment=alignment)


def statistics(side,backend,cfg,plate_at,prior,capacity):
    def read(f):
        prev = gray(side[prior[f]],backend) if prior[f] is not None else None
        return describe(side,side[plate_at[f]],[f],cfg,backend,previous=prev)[f]
    return CachedFrames(plate_at,read,capacity)

def inspect_frame(source,f,resolution,requested,plate,cfg,fingerprint=None):
    policy = cfg["inputs"]
    a,b = source.ref_images[f],source.proto_images[f]
    alignment = source.alignment[f]
    mismatch = alignment["prototype"]["aspect_mismatch"]
    flags = []
    if mismatch and policy["aspect"]=="flag":
        flags.append(measures.flag("INPUT",f,"aspect",resolution,alignment["prototype"]["cropped"],
                                   "equal aspect","Prototype fitted with padding"))
    delta = np.abs(a[:,:,3].astype(np.int16)-b[:,:,3])
    max_delta = int(delta.max())
    checks = dict(alpha_max_delta=max_delta)
    if max_delta>policy["alpha_delta"]:
        flags.append(measures.flag("INPUT",f,"alpha",0,max_delta,policy["alpha_delta"],
                                   f"Alpha differs at {np.count_nonzero(delta)} pixels"))
        flags[-1]["bbox"] = mask_box(delta>policy["alpha_delta"],a.shape[:2],resolution)
    copied,tiles,mae,preview = False,[],None,None
    if requested:
        r,p = source.native_rgba(f)
        if fingerprint is not None:
            fingerprint.update(str(f).encode())
            for image in (r,p):
                fingerprint.update(np.ascontiguousarray(image).data)
        h,w = r.shape[:2]
        x,y,native_mae = 0,0,None
        if not mismatch and np.array_equal(r,p):
            copied = True
        else:
            rows,native_mae = tile_statistics(r[:,:,:3],p[:,:,:3])
            best = max(rows,key=lambda t:t["mae"])
            x,y = best["x"],best["y"]
            copied = not mismatch and max(t["peak"] for t in rows)<=1 and np.array_equal(r[:,:,3],p[:,:,3])
            if not copied:
                tiles = sorted(rows,key=lambda t:(-t["mae"],-t["peak"]))[:cfg["gate"]["worst_k"]]
                mae = float(np.average([t["mae"] for t in rows],weights=[
                    min(256,w-t["x"])*min(256,h-t["y"]) for t in rows]))
        preview = dict(native_mae=None if copied else native_mae,native_width=w,
                       crop=[x,y,min(256,w-x),min(256,h-y)])
    if plate:
        count = 0
        if not copied or policy["plate_delta"]<1:
            # Compare channels directly to avoid a slow inner-axis max reduction.
            d = np.abs(a[:,:,:3].astype(np.int16)-b[:,:,:3])
            changed = np.maximum(np.maximum(d[:,:,0],d[:,:,1]),d[:,:,2])>policy["plate_delta"]
            count = int(np.count_nonzero(changed))
        checks["plate_pixels_above_delta"] = count
        if count>=policy["plate_pixels"]:
            flags.append(measures.flag("INPUT",f,"plate",0,count,policy["plate_pixels"],
                                       "Plate pixels exceed channel difference tolerance"))
            flags[-1]["bbox"] = mask_box(changed,a.shape[:2],resolution)
    return alignment,checks,flags,copied,tiles,mae,preview


def initialize(spec,cfg,plate_at,prior,automatic,selected):
    import cv2
    global _worker
    cv2.setNumThreads(1)
    source = sources(spec,cv2,2)
    _worker = SimpleNamespace(source=source,cv=cv2,config=cfg,plate_at=plate_at,prior=prior,
                              automatic=automatic,selected=selected,ref=source.ref,proto=source.proto,
                              native_pair=source.native_pair,resolution=spec.source_shape[::-1])
    _worker.stats = [statistics(side,cv2,cfg,plate_at,prior,2) for side in (source.ref,source.proto)]


def scan(f):
    ctx = _worker
    info = inspect_frame(ctx.source,f,ctx.resolution,f in ctx.plate_at,f in ctx.plate_at.values(),ctx.config)
    compact,feature = [],None
    if f in ctx.plate_at and not info[3]:
        for side,stats in enumerate(ctx.stats):
            if "M3" in ctx.selected or side==0 and "M9" in ctx.selected:
                row = stats[f]
                compact.append(dict(luma=row["luma"],change=row["change"],regions=row["regions"],
                                    cover=row["cover"].mean()))
        if ctx.automatic:
            feature = descriptor(ctx.ref[f],thumbnail(ctx.ref[ctx.plate_at[f]],ctx.cv),ctx.config,ctx.cv)
    spatial = measures.spatial_measure(ctx,f) if f in ctx.plate_at and not info[3] else None
    return info,compact,feature,spatial


FRAME_MEASURES = {"M1":measures.exposure,"M4":measures.shape,"M5":measures.edges,
                  "M6":texture,"M8":measures.distribution}


def measure_frame(task):
    f,key,active,preview,out,gif,selected,spatial = task
    ctx = copy(_worker)
    ctx.spatial = {f:spatial}
    ctx.out,ctx.ids,ctx.keyframes,ctx.skipped = out,[f],([f] if key else []),{}
    result = {}
    if key:
        result["preview"] = key_preview(ctx,f,key,gif,preview)
        result["skipped"] = ctx.skipped
    if active:
        for dim in selected:
            if dim in FRAME_MEASURES:
                result[dim] = FRAME_MEASURES[dim](ctx)
            if dim=="M2":
                row,flags,panel,grids = color_frame(ctx,f)
                result[dim] = dict(rows=[row],flags=flags,grids=grids,panel=panel)
    return f,result


def measure_pair(task):
    dim,pair,layers = task
    ctx = copy(_worker)
    ctx.ids,ctx.layers,ctx.motion_pairs = pair,layers,[pair]
    # Pair measures need grayscale endpoints, plus plate differences for M9.
    # Avoid calculating full curve statistics and decoding both predecessors.
    backend,plate_at = ctx.cv,ctx.plate_at
    def endpoints(images):
        def read(f):
            rgb = images[f]
            row = {"gray":gray(rgb,backend)}
            if dim=="M9":
                row["diff"] = plate_difference(rgb,images[plate_at[f]],backend)
            return row
        return CachedFrames(pair,read,2)
    ctx.stats = [endpoints(images) for images in (ctx.ref,ctx.proto)]
    return motion(ctx) if dim=="M7" else transition(ctx,[pair])


def combine(parts):
    return {key:[v for part in parts for v in part[key]] for key in ("rows","flags")}


def collect_frames(work,cfg):
    # Consume in submission order while the next frames are being measured.
    # Only adjacent descriptors are needed; retain the resulting CSV rows.
    frames = {}
    last_frame,previous = None,None
    for f,result in work:
        frames[f] = result
        if "M2" in result:
            color = result["M2"]
            grids = color.pop("grids")
            if last_frame==f-1:
                color["flags"].extend(temporal_flags(previous,grids,f"F{f-1:04d}->F{f:04d}",
                    color["rows"][0],cfg["color"],cfg["breakdown"]["tile"]))
            last_frame,previous = f,grids
    return frames


def frame_results(dim,active,frames,out):
    parts = [frames[f][dim] for f in active]
    if dim=="M2":
        panels = [part["panel"] for part in parts if part["panel"] is not None]
        if panels:
            write_png(out/"palettes.png",np.vstack(panels))
    result = combine(parts)
    if dim=="M4":
        result["subjects"] = {f:frames[f][dim]["subjects"][f] for f in active}
        result["inapplicable"] = all(p["inapplicable"] for p in parts)
    if dim=="M6":
        result["incomplete"] = next((p["incomplete"] for p in parts if p["incomplete"]),None)
    return result

def parallel_measures(pool,ctx,ids,compact,selected,gif):
    """Queue independent frame and pair jobs before consuming them in source order."""
    for name in ("blind","diff","charts",*(["flicker"] if gif else [])):
        (ctx.out/name).mkdir(exist_ok=True)
    indexes = {f:i for i,f in enumerate(ctx.keyframes,1)}
    active = set(ctx.ids)
    work = pool.map(measure_frame,((f,indexes.get(f),f in active,ctx.native_previews.get(f),ctx.out,gif,selected,ctx.spatial.get(f))
                                  for f in ids if f in active or f in indexes))
    pair_jobs = {}
    if active and "M7" in selected:
        pairs = list(motion_pairs(ctx))
        if pairs:
            pair_jobs["M7"] = pool.map(measure_pair,(("M7",p,ctx.layers) for p in pairs))
    missing_group = False
    if active and "M9" in selected:
        local = copy(ctx)
        local.stats = compact
        pairs = []
        for group in filter(None,ctx.groups):
            local.ids = group
            group_pairs = transition_pairs(local)
            missing_group |= not group_pairs
            pairs.extend(group_pairs)
        pair_jobs["M9"] = pool.map(measure_pair,(("M9",p,None) for p in pairs))
    frames = collect_frames(work,ctx.config)
    for frame in frames.values():
        ctx.skipped.update(frame.get("skipped",{}))
    results = {}
    for dim,completed in pair_jobs.items():
        parts = list(completed)
        result = combine(parts)
        missing = next((p["incomplete"] for p in parts if p["incomplete"]),None)
        if dim=="M9":
            if not parts:
                missing = "No transition pair"
            if len(ctx.groups)>1 and (missing_group or missing):
                missing = "Insufficient within-segment comparisons"
        result["incomplete"] = missing
        results[dim] = result
    return frames,results

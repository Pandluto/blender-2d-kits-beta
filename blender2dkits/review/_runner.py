"""Reference-versus-prototype visual inspection and measurement gate."""
import hashlib
import time
import os
import numpy as np
from copy import copy
from functools import lru_cache
from contextlib import ExitStack
from concurrent.futures import ProcessPoolExecutor
from .gate import ReviewFailed, checklist, contains, declarations, delivery_gate, frames_of, read_json
from . import attempts, frame_jobs as jobs
from .worker_pool import default_workers, worker_context
from .inspection import check_viewed
from .sequence import discover, segments_for
import csv
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace
from ..check import Rec
from ._cv import cv, ReviewDependencyError
from .config import load_config, scaled_config
from .frames import load_rgba, numbers
from .keyframes import choose, descriptor, thumbnail
from . import measures as _m
from .color import color
from .texture import texture
from .motion import motion
from .transition import transition
from .visual import visual, cap_pngs, contact_pages, blind_packet
from .charts import charts
from .verdict import reports

_BUILTINS = {
    "M1": _m.exposure, "M2": color, "M3": _m.curve,
    "M4": _m.shape, "M5": _m.edges, "M6": texture,
    "M7": motion, "M8": _m.distribution, "M9": transition,
}
_registry = dict(_BUILTINS)


def register_measure(name, fn):
    """Register a named fn(ctx) returning rows and flags for subsequent reviews."""
    if not name.isidentifier() or not callable(fn):
        raise ValueError("Expected an identifier and callable")
    _registry[name] = fn


def _remove_superseded(dest, files):
    previous = dest / "summary.json"
    if not previous.exists():
        return
    try:
        manifest = json.loads(previous.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        return
    if not isinstance(manifest, dict) or manifest.get("out") not in (".",str(dest)):
        return
    owned = re.compile(
        r"(?:diff/F\d+\.png|flicker/F\d+\.gif|edges_F\d+\.jpg|distribution_F\d+\.png"
        r"|escalation/(?:F\d+\.(?:jpg|png)|F\d+_tile[1-3]\.png|history\.csv)|charts/[\w.-]+\.png|\w+_measure\.csv|m[1-9]_\w+\.csv|palettes\.png"
        r"|keyframes_sheet(?:_\d+)?\.(?:jpg|png)|contact_sheet(?:_\d+)?\.(?:jpg|png)"
        r"|analysis/F\d+/(?:subjects\.json|(?:A|B|masks|overlay)\.png)|blind/challenge\.json"
        r"|blind/pairs/pair_\d+\.(?:jpg|png)|blind/(?:crop_\d+\.png|frames\.png|pair_\d+\.(?:jpg|png)))"
    )
    for name in manifest.get("files", []):
        if not isinstance(name, str) or name in files or not owned.fullmatch(name):
            continue
        path = dest / name
        if path.resolve().is_relative_to(dest) and path.is_file():
            path.unlink()


def packet_path(path,dest,policy):
    if policy["path_mode"]=="relative":
        try:
            return os.path.relpath(path,dest)
        except ValueError:
            pass
    return "(redacted)"


def review(ref_dir, proto_dir, frames=None, crop=None, proto_crop=None, out=None,
           ref_pattern="F{frame}.png", proto_pattern="F{frame}.png", keyframes=None,
           plate_frame=None, layers=None, motion_pairs=None, config=None, measures="all", gif=True,
           segments=None, stride=1, downscale=1, waivers=None, *, explore=False, breakdown_dir=None,
           fps=None, source_fps=None, clock=time.time, attempt_dir=None, workers=None, main_agent=None):
    """Write a review packet. Non-PASS raises ReviewFailed unless explore=True."""
    main_agent = main_agent if main_agent is not None else os.environ.get("CODEX_THREAD_ID","")
    if not isinstance(main_agent,str):
        raise ValueError("main_agent must be a reviewer ID string")
    main_agent = main_agent.strip()
    if workers is not None and (type(workers) is not int or workers<1):
        raise ValueError("workers must be a positive integer")
    dest = Path(out if out is not None else mkdtemp(prefix="blender2dkits-review-")).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with attempts.project_history(ref_dir,proto_dir,dest,attempt_dir) as (history_dir,pair,history,changes), ExitStack() as stack:
        (dest/"PASS.json").unlink(missing_ok=True)
        rec = _review(ref_dir, proto_dir, frames, crop, proto_crop, dest, ref_pattern, proto_pattern,
                      keyframes, plate_frame, layers, motion_pairs, config, measures, gif, segments,
                      stride, downscale, waivers, breakdown_dir, fps, source_fps, clock, history_dir,pair,history,changes,workers,stack,main_agent)
    if not rec.ok and not explore:
        raise ReviewFailed(rec)
    return rec


def _review(ref_dir, proto_dir, frames, crop, proto_crop, dest, ref_pattern, proto_pattern,
            keyframes, plate_frame, layers, motion_pairs, config, measures, gif, segments,
            stride, downscale, waivers, breakdown_dir, fps, source_fps, clock, history_dir,pair,history,changes,workers,stack,main_agent):
    ledger = history_dir / "review_attempts.jsonl"
    issues = list(changes)
    if breakdown_dir is None and isinstance(segments, (Path,str)):
        breakdown_dir = Path(segments).parent
    breakdown_dir = Path(breakdown_dir or dest)
    manifest = read_json(breakdown_dir/"breakdown.json", {})
    if not manifest.get("complete") or not (breakdown_dir/"coverage.json").is_file() or not check_viewed(breakdown_dir)["ok"]:
        issues.append("Missing breakdown or unviewed mandatory frames/tiles")
    declared_rates = [rate for rate in (source_fps,manifest.get("source_fps")) if rate is not None]
    source_fps = max(declared_rates, default=None)
    fps = fps if fps is not None else manifest.get("reviewed_fps")
    if any(not np.isfinite(v) or v<=0 for v in (fps,source_fps) if v is not None):
        raise ValueError("FPS must be finite and positive")
    reviewed_fps = fps/stride if fps is not None else None
    if reviewed_fps is None or (source_fps is not None and reviewed_fps<source_fps):
        issues.append("Reviewed cadence below declared source fps or unknown")
    available = discover(ref_dir, ref_pattern)
    requested = numbers(frames) if frames is not None else list(range(available[0], available[-1] + 1))
    if not all(type(x) is int and x >= 1 for x in (stride, downscale)):
        raise ValueError("stride and downscale must be positive integer factors")
    ids = requested[::stride]
    spans = segments_for(ids, segments, plate_frame)
    cfg = load_config(config)
    packet_tile = manifest.get("config",{}).get("breakdown",{}).get("tile")
    if packet_tile is not None:
        if type(packet_tile) is not int or packet_tile<1:
            raise ValueError("Invalid native tile size in breakdown manifest")
        cfg["breakdown"]["tile"] = packet_tile
    if cfg["lang"] not in ("en", "zh"):
        raise ValueError("lang must be en or zh")
    if measures == "all":
        selected = list(_registry)
    elif isinstance(measures, str):
        selected = measures.split(",")
    else:
        selected = list(measures)
    if not selected or any(d not in _registry for d in selected):
        raise ValueError(f"Unknown or empty measure selection: {selected}")
    try:
        backend = cv()
    except ReviewDependencyError:
        backend = None
    plates = [s['plate'] for s in spans]
    native_shape = load_rgba(ref_dir, ref_pattern, ids[0], None, backend).shape[:2]
    if workers is None:
        workers = default_workers(native_shape)
    source_shape = (crop[3],crop[2]) if crop is not None else native_shape
    resolution = source_shape[::-1]
    try:
        deviations = declarations(history_dir/"deviations.json", resolution)
    except (ValueError,KeyError,TypeError) as exc:
        issues.append(f"Invalid deviations.json: {exc}")
        deviations = []
    if history:
        first = history[0]
        if deviations != first["deviations"]:
            issues.append("deviations.json changed during repair cycle")
            deviations = first["deviations"]
        pinned = next((row["gate_config"] for row in history if "gate_config" in row),cfg["gate"])
        if pinned != cfg["gate"]:
            changes.append("Gate configuration changed during repair cycle")
            issues.append(changes[-1])
            cfg["gate"] = pinned
    shape = tuple(max(1, n // downscale) for n in source_shape)
    needed = list(dict.fromkeys([*ids, *plates]))
    cfg = scaled_config(cfg,shape)
    policy = cfg["inputs"]
    spec = jobs.FrameSpec(ref_dir,proto_dir,ref_pattern,proto_pattern,crop,proto_crop,shape,source_shape,policy,needed)
    capacity = min(8,max(3,(256 << 20)//(12*shape[0]*shape[1])))
    source = jobs.sources(spec,backend,capacity)
    ref,proto = source.ref,source.proto
    native_pair,native_rgba = source.native_pair,source.native_rgba
    alignment = source.alignment
    input_flags,input_checks = [],{}
    @lru_cache(maxsize=None)
    def changed_bounds(frame, area):
        x,y,w,h = area
        a,b = native_rgba(frame)
        changed = (a[y:y+h,x:x+w] != b[y:y+h,x:x+w]).any(axis=2)
        xs = np.flatnonzero(changed.any(axis=0))
        if xs.size:
            ys = np.flatnonzero(changed.any(axis=1))
            return [x+xs[0],y+ys[0],xs[-1]-xs[0]+1,ys[-1]-ys[0]+1]
        return None

    def difference_in_region(flag, region):
        # Aggregate measurements have no tile ID. Only accept a scope containing
        # every native pixel mismatch on both endpoints and any contributing plates.
        w,h = resolution
        size = cfg["breakdown"]["tile"]
        if isinstance(region,str):
            row,col = divmod(int(region[5:]),(w+size-1)//size)
            x,y = col*size,row*size
            if y>=h:
                return False
            region = [x,y,min(size,w-x),min(size,h-y)]
        area = tuple(flag.get("rect",[0,0,w,h]))
        frames = set(frames_of(flag))
        if flag["dim"] in ("M4","M9"):
            frames.update(plate_at[f] for f in list(frames))
        bounds = [box for f in frames if (box := changed_bounds(f,area)) is not None]
        return bool(bounds) and all(contains(region,box) for box in bounds)

    fingerprint = hashlib.sha256(json.dumps(resolution).encode())
    copied, tiles, errors, native_previews = [], {}, {}, {}
    k = cfg["gate"]["worst_k"]
    groups = [[f for f in ids if s["start"] <= f <= s["end"]] for s in spans]
    plate_at = {f:p for group,p in zip(groups,plates) for f in group}
    prior = dict(zip(ids,[None,*ids]))
    selected_builtin = [dim for dim in dict.fromkeys(selected) if dim in _BUILTINS and _registry[dim] is _BUILTINS[dim]]
    tmp = Path(stack.enter_context(TemporaryDirectory(dir=dest)))
    pool = None
    compact = [{},{}]
    features = {}
    spatial = {}
    scan_ctx = SimpleNamespace(native_pair=native_pair,config=cfg,cv=backend)
    if workers>1 and len(needed)>1 and backend is not None:
        pool = stack.enter_context(ProcessPoolExecutor(max_workers=min(workers,len(needed)),mp_context=worker_context(),
            initializer=jobs.initialize,initargs=(spec,cfg,plate_at,prior,keyframes is None,selected_builtin)))
        scanned = pool.map(jobs.scan,needed)
        # Preserve the original streaming SHA-256 byte order. Decode once in the
        # coordinator for both the contact sheet and hash while workers scan.
        def visit(f):
            fingerprint.update(str(f).encode())
            for img in native_rgba(f):
                fingerprint.update(np.ascontiguousarray(img).data)
        contact_pages(SimpleNamespace(ref=ref,proto=proto,ids=ids,cv=backend,out=tmp,skipped={}),visit)
    else:
        scanned = ((jobs.inspect_frame(source,f,resolution,f in plate_at,f in plates,cfg,fingerprint),
                    (),None,None) for f in needed)
    for f,(info,brief,feature,localized) in zip(needed,scanned):
        meta,checks,flags,is_copy,worst,mae,preview = info
        if f in plate_at and not is_copy and backend is not None:
            spatial[f] = localized if pool else _m.spatial_measure(scan_ctx,f)
        if preview is not None:
            native_previews[f] = preview
        alignment[f] = meta
        input_checks[f] = checks
        input_flags.extend(flags)
        if is_copy:
            copied.append(f)
        if mae is not None:
            tiles[f],errors[f] = worst,mae
        for side,row in enumerate(brief):
            compact[side][f] = row
        if feature is not None:
            features[f] = feature
    active = [f for f in ids if f not in copied]
    runs = []
    for f in active:
        if prior[f] is None or prior[f] in copied:
            runs.append([])
            prior[f] = None
            for side in compact:
                if f in side:
                    side[f]["change"] = 0.
                    side[f]["regions"][2] = [0.]*9
        runs[-1].append(f)
    stats = [jobs.statistics(side,backend,cfg,plate_at,prior,capacity) for side in (ref,proto)]
    if keyframes is None:
        selection_runs = runs or [ids[:1]]
        plate_thumbs = {}
        for run in selection_runs:
            for f in run:
                if f not in features:
                    p = plate_at[f]
                    if p not in plate_thumbs:
                        plate_thumbs[p] = thumbnail(ref[p],backend)
                    features[f] = descriptor(ref[f],plate_thumbs[p],cfg,backend)
        keys = choose(features, selection_runs, cfg, backend, fps)
        features.clear()
    else:
        keys = {f: ["manual"] for f in numbers(keyframes)}
    if not keys or not keys.keys() <= set(ids):
        raise ValueError("Keyframes must be in the requested frame range")
    ctx = SimpleNamespace(spatial=spatial,resolution=resolution,ids=ids, ref=ref, proto=proto, stats=stats, keyframes=keys, config=cfg,
                          out=Path(tmp), cv=backend, native_pair=native_pair, native_previews=native_previews, groups=groups, layers=layers, motion_pairs=motion_pairs, skipped={}, copied_reference=set(copied))
    ctx.ids = active
    ctx.groups = [[f for f in group if f in active] for group in groups]
    if motion_pairs is not None:
        if any(a not in ids or b not in ids or a>=b for a,b in motion_pairs):
            raise ValueError("Invalid motion pair")
        ctx.motion_pairs = [(a,b) for a,b in motion_pairs if a in active and b in active]
    elif copied:
        ctx.motion_pairs = []
        for run in runs:
            anchors = run[::cfg["motion"]["stride"]]
            if anchors[-1]!=run[-1]:
                anchors.append(run[-1])
            ctx.motion_pairs.extend(zip(anchors,anchors[1:]))
    measured_frames, measured_pairs = {},{}
    if pool:
        measured_frames,measured_pairs = jobs.parallel_measures(pool,ctx,ids,compact,selected_builtin,gif)
        visual(ctx,gif,{f:measured_frames[f]["preview"] for f in keys})
    else:
        ctx.ids = ids
        visual(ctx,gif)
        ctx.ids = active
    flags, artifacts = input_flags, {}
    status = {k: "SKIP (not selected)" for k in _registry}
    status["INPUT"] = "FAIL" if input_flags else "PASS"
    evidence = {}
    for dim in selected:
        if backend is None and dim in _BUILTINS and dim != "M1":
            ctx.skipped[dim] = "cv2 missing"
            status[dim] = "INCOMPLETE"
            continue
        if not active:
            ctx.skipped[dim] = "No active frames"
            status[dim] = "INCOMPLETE"
            continue
        measured = ctx
        if pool and dim=="M3" and dim in selected_builtin:
            measured = copy(ctx)
            measured.stats = compact
        if pool and dim in selected_builtin and (dim in jobs.FRAME_MEASURES or dim=="M2"):
            result = jobs.frame_results(dim,active,measured_frames,tmp)
        elif dim in measured_pairs:
            result = measured_pairs[dim]
        elif dim == "M3" and len(runs)>1:
            parts = []
            for run in runs:
                local = copy(measured)
                local.ids = run
                local.groups = [[f for f in group if f in run] for group in ctx.groups]
                parts.append(_registry[dim](local))
            result = {key:[v for part in parts for v in part[key]] for key in ("rows","flags")}
        elif dim == "M9" and len(groups) > 1:
            parts = []
            for group in filter(None, ctx.groups):
                local = copy(ctx)
                local.ids = group
                parts.append(_registry[dim](local))
            result = {k: [v for part in parts for v in part[k]] for k in ("rows", "flags")}
            if any(p.get("incomplete") for p in parts):
                result["incomplete"] = "Insufficient within-segment comparisons"
        else:
            result = _registry[dim](measured)
        rows = result["rows"]
        flags.extend(result["flags"])
        status[dim] = "FAIL" if result["flags"] else "PASS"
        evidence[dim] = [{k:v for k,v in r.items() if k in ("frame","end","layer") or k.startswith(("comparable_","evidence_"))}
                         for r in rows if any(k.startswith("comparable_") for k in r)]
        if result.get("inapplicable"):
            status[dim] = "INAPPLICABLE"
        if result.get("incomplete") or result.get("skip") or not rows:
            ctx.skipped[dim] = result.get("incomplete") or result.get("skip") or "No measurement rows"
            status[dim] = "INCOMPLETE"
        if rows:
            stem = dim.lower() + "_" + (_BUILTINS[dim].__name__ if dim in _BUILTINS else "measure")
            filename = stem + ".csv"
            with (ctx.out / filename).open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, list(dict.fromkeys(k for row in rows for k in row)))
                writer.writeheader()
                writer.writerows(rows)
            artifacts[dim] = [filename, *charts(ctx, stem, rows)]
    cap_pngs(ctx)
    mandatory = {int(f) for f in manifest.get("mandatory",{})}
    if mandatory-set(ids):
        issues.append("Review does not include all mandatory breakdown frames")
    edge_peak = max((m["edge_score"] for m in spatial.values()),default=0) or 1
    def visual_risk(f):
        m = spatial.get(f,{})
        obj = max((attempts.excess(v) for v in m.get("objects",[])),default=0)
        return obj/10 + m.get("edge_score",0)/edge_peak
    worst = sorted(active,key=lambda f:(-visual_risk(f),f))[:k]
    quiz_frames = sorted(set(worst) | (mandatory & set(ids)))
    expected = {}
    for f in quiz_frames:
        if f in spatial:
            expected[f] = spatial[f]["subjects"]
        elif backend is not None:
            expected[f] = _m.object_measure(ctx,f)[1]
    if backend is None:
        issues.append("Visual object measurements require OpenCV")
    fingerprint.update(json.dumps(quiz_frames).encode())
    pairs = blind_packet(ctx,quiz_frames,fingerprint.hexdigest())
    sheet,missing,contradictions = checklist(dest,quiz_frames,fingerprint.hexdigest(),expected,main_agent,pairs)
    from .blind import reconcile
    contradictions.extend(reconcile(ctx,dest,quiz_frames,sheet["packet"],main_agent,sheet["blind"]))
    (ctx.out/"checklist.json").write_text(json.dumps(sheet,indent=2,ensure_ascii=False),encoding="utf8")
    gate = delivery_gate(flags, ctx.skipped, waivers, deviations, issues+missing, cfg["gate"],difference_in_region)
    if contradictions:
        gate["incomplete"].extend(contradictions)
    if changes or contradictions:
        gate.update(status="INCOMPLETE",ok=False)
    ranking = attempts.severity(flags,active,k)
    attempt = attempts.record(gate,flags,float(clock()),history,cfg["gate"],deviations)
    if contradictions:
        gate.update(status="INCOMPLETE",ok=False)
        attempt["status"] = "INCOMPLETE"
    attempt.update(pair=pair,gate_config=cfg["gate"],history_dir=str(history_dir))
    if changes:
        attempt["policy_changes"] = changes
    if gate["status"]=="ESCALATE":
        attempts.packet(ctx,ranking,[*history,attempt],gate["deviations"],flags)
    files = sorted([p.relative_to(ctx.out).as_posix() for p in ctx.out.rglob("*") if p.is_file()]
                   + ["flags.txt", "summary.json", "VERDICT.md"] + (["PASS.json"] if gate["ok"] else []))
    comparable_counts = {dim:{k:sum(row.get(k,0) for row in rows) for k in
                              dict.fromkeys(key for row in rows for key in row if key.startswith("comparable_"))}
                         for dim,rows in evidence.items()}
    path_labels = dict(reference=packet_path(ref_dir,dest,policy),prototype=packet_path(proto_dir,dest,policy))
    alignment_notes = sorted({f"Aligned prototype {r['prototype']['cropped']} to {resolution}"
                              for r in alignment.values() if r["prototype"]["cropped"]!=list(resolution)})
    active_stats = dict(count=len(active), frame_mae_percentiles={
        str(q):float(np.percentile(list(errors.values()),q)) for q in (0,50,90,95,100) if errors},
        worst_frames=sorted(errors.items(),key=lambda item:-item[1])[:k],
        worst_tiles=sorted((dict(frame=f,**t) for f in tiles for t in tiles[f]),key=lambda t:-t["mae"])[:k],
        worst_flagged_frames=ranking)
    active_stats["ranges"] = []
    for span in spans:
        contiguous = []
        for f in [*ids, None]:
            if f in errors and span["start"] <= f <= span["end"]:
                contiguous.append(f)
            elif contiguous:
                values = [errors[n] for n in contiguous]
                active_stats["ranges"].append(dict(first=contiguous[0],last=contiguous[-1],
                    count=len(values),mae_p50=float(np.median(values)),mae_p95=float(np.percentile(values,95))))
                contiguous = []
    subject_frames = {f:data["subjects"] for f,data in spatial.items()}
    subject_frames.update(expected)
    # Use the same native subject box as object matching and located flags.
    geometry = {f:{side:[{**o["spike_geometry"], "bbox":o["bbox"], "kind":o["kind"]} for o in objects]
                   for side,objects in zip(("ref","proto"),sides)} for f,sides in subject_frames.items()}
    rec = Rec(checklist=sheet, spike_geometry=geometry, copied_reference=copied, active_statistics=active_stats, reviewed_fps=reviewed_fps,
              source_fps=source_fps, input_paths=path_labels, input_checks=input_checks, comparable_counts=comparable_counts, ok=gate["ok"], gate=gate, resolution=list(ref[ids[0]].shape[1::-1]),
              evidence=evidence, source_alignment=alignment, keyframe_previews=ctx.preview_info,
              measurement_config=cfg, native_resolution=list(native_shape[::-1]), frame_count=len(ids), segments=spans,
              coverage=dict(frames=ids, available=available, stride=stride, downscale=downscale,
                            crop=crop, proto_crop=proto_crop, alignment=alignment_notes,
                            requested=requested, selected_measures=selected,
                            active_frames=active, frame_fraction=(len(active)/(available[-1]-available[0]+1-len(copied))
                                if available[-1]-available[0]+1>len(copied) else None),
                            full_resolution=shape==source_shape,
                            full_range=ids == list(range(available[0], available[-1]+1))),
              flags=flags, keyframes=list(keys), out=str(dest),
              skipped=ctx.skipped, files=files, status=status)
    reports(ctx, rec, status, artifacts, dict(**path_labels, frames=ids,
                                              crop=crop, proto_crop=proto_crop, segments=spans, resolution=rec.resolution,
                                              full_range=rec.coverage["full_range"], stride=stride,
                                              downscale=downscale, alignment="See source_alignment in summary.json"))
    if gate["ok"]:
        digest = hashlib.sha256((ctx.out/"summary.json").read_bytes()).hexdigest()
        (ctx.out/"PASS.json").write_text(json.dumps(dict(status="PASS",summary_sha256=digest)),encoding="utf8")
    if gate["status"]!="ESCALATE":
        (dest/"ESCALATION.md").unlink(missing_ok=True)
    with ledger.open("a",encoding="utf8") as stream:
        stream.write(json.dumps(attempt,allow_nan=False)+"\n")
    _remove_superseded(dest, set(files))
    for name in sorted(files, key=lambda name: (name == "PASS.json", name == "summary.json")):
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        (ctx.out / name).replace(dest / name)
    return rec

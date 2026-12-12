"""Resolve only exact, current measurement flags with a written rationale."""
import hashlib
import re
from collections import Counter
import json
from pathlib import Path
from .shape_claims import agrees, text_issues


class ReviewFailed(RuntimeError):
    """Raised by review() on FAIL, INCOMPLETE or ESCALATE after the packet is written; `.result` holds the Rec. Pass explore=True to get the Rec instead."""
    def __init__(self, result):
        self.result = result
        super().__init__(f"{result.gate['status']}: {result.out}")


def frames_of(flag):
    frame = flag["frame"]
    return [frame] if isinstance(frame, int) else [int(v) for v in re.findall(r"F(\d+)", str(frame))]


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


PROTECTED = {"M2","M4","M7","M9","blobs"}


def rectangle(region):
    return (isinstance(region,list) and len(region)==4 and all(type(n) is int for n in region)
            and min(region[:2])>=0 and min(region[2:])>0)


def contains(outer, inner):
    x,y,w,h = outer
    a,b,c,d = inner
    return x<=a and y<=b and a+c<=x+w and b+d<=y+h


def matched_lines(matches):
    lines = ["## Matched pre-registered deviations",""]
    for identity,entries in matches.items():
        for d in entries if isinstance(entries,list) else [entries]:
            lines.append(f"- {identity}: {d['reason']} ({d['region']}, frames {d['frames']})")
    return [*lines,*([] if matches else ["None"]),""]


def scoped(d,f,locate):
    region = d["region"]
    protected = d["dim"] in PROTECTED
    tile = isinstance(region,str) and re.fullmatch(r"tile_\d+",region)
    if protected and (not d.get("metric") or not (tile or rectangle(region))):
        return False
    if rectangle(region) and "rect" in f and contains(region,f["rect"]):
        return True
    if tile and f.get("tile")==region and not f.get("layer"):
        return True
    if locate and (tile or rectangle(region)):
        return locate(f,region)
    return not protected and (region=="frame" or region==f.get("tile"))


def declarations(path, resolution):
    entries = read_json(path, [])
    if not isinstance(entries, list):
        raise ValueError("Expected a deviations list")
    for d in entries:
        lo, hi = d["frames"]
        if (not all(type(n) is int for n in (lo, hi)) or lo > hi or
                not all(isinstance(d[k], str) and d[k].strip() for k in ("dim","reason"))):
            raise ValueError("Invalid deviation")
        region = d.get("region")
        if rectangle(region):
            full = [0,0,*resolution]
            if region==full or not contains(full,region):
                raise ValueError("Deviation rectangle must be inside and smaller than the frame")
        elif not isinstance(region,str) or not region.strip():
            raise ValueError("Expected a tile identifier or a native [x,y,width,height] rectangle")
        if d["dim"] in PROTECTED and (not (rectangle(region) or re.fullmatch(r"tile_\d+", region))
                                      or not isinstance(d.get("metric"),str)
                                      or not d["metric"].strip()):
            raise ValueError("Protected deviation requires a metric and localized region")
    return entries


def check_subjects(answer, measured):
    from .objects import COLOURS
    count,details = answer.get("subjects"),answer.get("details")
    if count is None or not isinstance(details,list):
        return "missing"
    if type(count) is not int or count!=len(measured) or len(details)!=count:
        return "contradiction"
    for detail,obj in zip(details,measured):
        if not isinstance(detail,dict) or any(detail.get(k) is None for k in ("spikes","interior_colours","strokes")):
            return "missing"
        colours = detail["interior_colours"]
        if not isinstance(colours,list) or not all(isinstance(c,str) and c in COLOURS for c in colours):
            return "contradiction"
        if any(c not in colours and ratio>.05 or c in colours and ratio==0 for c,ratio in obj["colours"].items()):
            return "contradiction"
        spikes,strokes = detail["spikes"],detail["strokes"]
        if not agrees(obj,"spikes",spikes) or type(strokes) is not int or strokes!=obj["strokes"]:
            return "contradiction"
        for prop in ("regular","symmetric"):
            if obj["spike_geometry"]["regular"] is not None and detail.get(prop) is None:
                return "missing"
            if detail.get(prop) is not None and not agrees(obj,prop,detail[prop]):
                return f"contradiction: {prop} measured {obj['spike_geometry'][prop]}"
    return "ok"


def checklist(dest, keys, fingerprint, expected, main_agent, pairs):
    from .objects import COLOURS
    previous = read_json(dest/"checklist.json", {})
    if not isinstance(previous,dict) or previous.get("packet")!=fingerprint:
        previous = {}
    cells = previous.get("frames",{})
    cells = cells if isinstance(cells,dict) else {}
    quiz = previous.get("quiz",{})
    quiz = quiz if isinstance(quiz,dict) else {}
    filled,answers,contradictions = {},{},[]
    missing = []
    for f in keys:
        row = filled[str(f)] = {}
        saved = cells.get(str(f),{})
        for i in range(1,9):
            key = f"V{i}"
            cell = saved.get(key) if isinstance(saved,dict) else None
            cell = cell if isinstance(cell,dict) else {}
            row[key] = {"decision":cell.get("decision",""),"reason":cell.get("reason","")}
            if cell.get("decision") not in ("same","different") or not isinstance(cell.get("reason"),str) or not cell["reason"].strip():
                missing.append(f"F{f} {key}")
            elif key=="V2":
                contradictions.extend(text_issues(cell["reason"],expected,keys,key,initial_frame=f))
        saved = quiz.get(str(f),{})
        answers[str(f)] = {}
        for i,side in enumerate(("ref","proto")):
            answer = saved.get(side) if isinstance(saved,dict) else None
            answer = answer if isinstance(answer,dict) else {}
            answer = dict(subjects=answer.get("subjects"),details=answer.get("details",[]))
            answers[str(f)][side] = answer
            state = check_subjects(answer,expected[f][i]) if f in expected else "missing"
            if state.startswith("contradiction"):
                detail = state.removeprefix("contradiction")
                contradictions.append(f"visual answer contradicts measurement at F{f:04d}: look again ({side}{detail})")
            elif state=="missing":
                missing.append(f"F{f:04d} {side} visual quiz")
    blind = previous.get("blind")
    blind = blind if isinstance(blind,dict) else {}
    reviewer,text = blind.get("reviewer",""),blind.get("text","")
    reviewer = reviewer.strip() if isinstance(reviewer,str) else ""
    text = text if isinstance(text,str) else ""
    if not main_agent or not reviewer or reviewer.casefold()==main_agent.strip().casefold() or not text.strip():
        missing.append("blind")
    return dict(packet=fingerprint,frames=filled,quiz=answers,pairs=pairs,main_agent=main_agent,
                instructions="For each side count the main subjects. In left-to-right order give one detail entry per subject.",
                detail_fields={"spikes":"integer","interior_colours":list(COLOURS),"strokes":"integer",
                               "regular":"boolean for three or more tips, based on angular spacing",
                               "symmetric":"boolean for three or more tips, based on left/right silhouette"},
                blind={"pass":blind.get("pass"),"challenge":blind.get("challenge",""),
                       "reviewer":reviewer,"text":text}),missing,contradictions


def delivery_gate(flags, skipped, waivers, deviations, issues, cfg, locate=None):
    known = set()
    for flag in flags:
        payload = json.dumps({k:v for k,v in flag.items() if k!="id"}, sort_keys=True, allow_nan=False)
        prefix = f"{flag['dim']}-{flag['frame']}-{flag['metric']}"
        base = prefix + "-" + hashlib.sha256(payload.encode()).hexdigest()[:12]
        identity = base
        i = 1
        while identity in known:
            i += 1
            identity = f"{base}-{i}"
        flag["id"] = identity
        known.add(identity)
    errors = []
    try:
        entries = [] if waivers is None else json.loads(Path(waivers).read_text(encoding="utf8"))
    except (ValueError,OSError) as exc:
        errors.append(f"Unreadable waiver document ({type(exc).__name__})")
        entries = []
    if not isinstance(entries, list):
        errors.append("Waivers must be a list of per-flag entries")
        entries = []
    remaining = known.copy()
    matches = {}
    by_id = {f["id"]: f for f in flags}
    for f in flags:
        frames = frames_of(f)
        eligible = [d for d in deviations if frames and d["dim"]==f["dim"]
                    and d.get("metric",f["metric"])==f["metric"]
                    and d["frames"][0]<=min(frames) and max(frames)<=d["frames"][1]]
        if not eligible:
            continue
        used = []
        for tile in f.get("tiles",[{}]):
            part = {**f,**tile}
            entry = next((d for d in eligible if scoped(d,part,locate)),None)
            if entry is None:
                break
            if entry not in used:
                used.append(entry)
        else:
            if used:
                remaining.remove(f["id"])
                matches[f["id"]] = used[0] if len(used)==1 else used
    accepted = []
    reasons, dims = Counter(), Counter()
    for item in entries:
        identity = item.get("id") if isinstance(item, dict) else None
        if not isinstance(identity,str) or identity not in remaining:
            errors.append("Unknown, duplicate or already resolved waiver ID")
            continue
        f = by_id[identity]
        reason, evidence = item.get("reason"), item.get("evidence")
        if (f["dim"] in PROTECTED or not isinstance(reason,str)
                or not reason.strip() or not isinstance(evidence,str)
                or not re.search(r"(?i)(?:\bF(?:rame\s*)?\d+\b|\btile[ /:_-]*\d+|\S+\.(?:png|jpe?g|gif)\b)", evidence)):
            errors.append(f"Protected flag or missing reason/evidence: {identity}")
            continue
        reasons[" ".join(reason.casefold().split())] += 1
        dims[f["dim"]] += 1
        accepted.append(item)
        remaining.remove(identity)
    if (len(accepted)>cfg["total_cap"] or max(dims.values(),default=0)>cfg["dimension_cap"]
            or max(reasons.values(),default=0)>cfg["reason_cap"]):
        errors.append("Waiver cap exceeded")
        remaining.update(item["id"] for item in accepted)
        accepted = []
    status = "FAIL" if errors or remaining else "INCOMPLETE" if skipped or issues else "PASS"
    return dict(status=status, ok=status=="PASS", unresolved=sorted(remaining), waivers=accepted,
                deviations=matches, errors=errors, incomplete=issues, skipped=list(skipped))

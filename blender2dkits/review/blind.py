"""Issue a measurement-backed challenge and reconcile the independent second pass."""
import hashlib
import json
import math

from .shape_claims import text_issues, _claims
from .subjects import inspect_pair, write_png
from .config import load_config, scaled_config


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def document(path):
    data = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(data,dict):
        raise ValueError(f"Expected an object in {path.name}")
    return data


def annotated_pairs(pairs,count):
    if not isinstance(pairs,dict) or set(pairs)!={str(i) for i in range(1,count+1)}:
        return False
    for row in pairs.values():
        if not isinstance(row,dict) or set(row)!={"A","B"}:
            return False
        for items in row.values():
            if not isinstance(items,list):
                return False
            for element in items:
                if not isinstance(element,dict) or not isinstance(element.get("note"),str) or not element["note"].strip():
                    return False
    return True


def same_measure(key,value,measured):
    if isinstance(measured,list):
        return (isinstance(value,list) and len(value)==len(measured) and
                all(same_measure(key,x,y) for x,y in zip(value,measured)))
    if isinstance(measured,dict):
        if key=="layers":
            return (isinstance(value,dict) and {"count","masks"}<=value.keys()<=measured.keys()
                    and all(same_measure(k,v,measured[k]) for k,v in value.items()))
        return isinstance(value,dict) and value.keys()==measured.keys() and all(
            same_measure(k,value[k],v) for k,v in measured.items())
    if measured is None or isinstance(measured,bool):
        return value is measured
    if isinstance(measured,str):
        return value==measured
    if type(value) not in (float,int) or not math.isfinite(value):
        return False
    tolerance = {"tip_angles_deg":2,"tip_radii_px":2,"center_px":2,"spacing_std_deg":.5,
                 "mirror_iou":.01,"offset_from_first_deg":1,"offsets_deg":2,"elongation":.05}.get(key,0)
    difference = abs((value-measured+180)%360-180) if key=="tip_angles_deg" else abs(value-measured)
    return difference<=tolerance


def observations(pairs,reports,second,first_pairs=None):
    """Only indexed subjects and colour components can support measured geometry."""
    issues = []
    if not isinstance(pairs,dict) or pairs.keys()!={str(i) for i in range(1,len(reports)+1)}:
        return ["elements.json must cover every numbered pair"]
    for pair,(f,path) in enumerate(reports.items(),1):
        report = document(path)
        sides = pairs[str(pair)]
        if not isinstance(sides,dict) or sides.keys()!={"A","B"}:
            issues.append(f"F{f:04d} needs both panels")
            continue
        for panel,side in zip(("A","B"),("ref","proto")):
            prefix = f"F{f:04d} {side}"
            entries = sides[panel]
            if not isinstance(entries,list):
                issues.append(prefix+" needs an element list")
                continue
            seen = set()
            reported = {}
            data = report[side]
            for pos,entry in enumerate(entries,1):
                loc = f"{prefix} element {pos}"
                if not isinstance(entry,dict) or not isinstance(entry.get("note"),str) or not entry["note"].strip():
                    issues.append(loc+" needs an annotated observation")
                    continue
                geometry = entry.get("geometry",{})
                recipe = entry.get("mask_recipe")
                source = entry.get("source")
                if second and entry.keys()-{"subject","colour","component","note","geometry","mask_recipe","source"}:
                    issues.append(loc+" put all geometric claims under geometry")
                if not isinstance(geometry,dict):
                    issues.append(loc+" geometry must be an object")
                    continue
                if second and (source not in ("visual","measured") or "mask_recipe" not in entry):
                    issues.append(loc+" needs source and mask_recipe")
                    continue
                if second and source=="visual":
                    if recipe is not None or geometry or list(_claims(entry["note"])):
                        issues.append(loc+" geometric claims require a measured mask")
                    continue
                idx = entry.get("subject")
                colour = entry.get("colour")
                if colour is None and type(idx) is int and 1<=idx<=len(data["subjects"]):
                    obj = data["subjects"][idx-1]
                    if idx in seen:
                        issues.append(loc+" duplicates a subject")
                    seen.add(idx)
                    if second and recipe!=obj["spike_geometry"]["mask"]:
                        issues.append(loc+" use the selected silhouette for the main subject and layers for threshold-specific sets")
                        continue
                    profile = obj["profiles"][recipe] if second else obj["spike_geometry"]
                    target = {k:profile[k] for k in ("count","symmetric","regular","center_px","mirror_iou",
                                      "tip_angles_deg","tip_radii_px","spacing_std_deg")}
                    target.update(bbox=profile.get("bbox",obj["bbox"]),area=profile.get("area_px",obj["area"]),
                                  strokes=obj["strokes"],layers=obj["layers"])
                    if second and not {"count","symmetric","regular"}.issubset(geometry):
                        issues.append(loc+" needs measured count, regular and symmetric")
                elif isinstance(colour,str) and colour in data["colours"]:
                    inv = data["colours"][colour]
                    if second and recipe!=colour:
                        issues.append(loc+" wrong colour mask")
                    target = {"count":inv["count"]}
                    if "component" in entry:
                        n = entry["component"]
                        if type(n) is not int or not 1<=n<=inv["count"]:
                            issues.append(loc+" missing colour component")
                            continue
                        target.update(inv["components"][n-1])
                elif not second and not geometry and idx is None:
                    continue
                else:
                    issues.append(loc+" has no matching measured element")
                    continue
                if second and not geometry:
                    issues.append(loc+" lacks measured geometry")
                reported[(idx,colour,entry.get("component"))] = geometry.keys()
                for key,value in geometry.items():
                    if key not in target or not same_measure(key,value,target[key]):
                        issues.append(f"{loc}: {key} claimed {value}, measured {target.get(key)}")
                note = f"{side} subject {idx}: "+entry["note"] if idx is not None else f"{side}: "+entry["note"]
                measured = tuple(report[s]["subjects"] for s in ("ref","proto"))
                issues.extend(text_issues(note,{f:measured},[f],loc,initial_frame=f))
            for n in sorted(set(range(1,len(data["subjects"])+1))-seen):
                issues.append(f"{prefix} subject {n} is missing")
            if first_pairs is not None:
                for original in first_pairs[str(pair)][panel]:
                    keys = original.get("geometry",{})
                    if not keys or not isinstance(keys,dict):
                        continue
                    index = (original.get("subject"),original.get("colour"),original.get("component"))
                    if index in reported and not keys.keys()<=reported[index]:
                        issues.append(prefix+" remeasure the first-pass claims: "+", ".join(sorted(keys.keys()-reported[index])))
                    elif index not in reported:
                        # A reviewer can disprove a proposed colour component by
                        # reporting the measured inventory count for its mask.
                        idx,colour,n = index
                        if type(idx) is int and idx>len(data["subjects"]) and colour is None:
                            continue  # The complete subject inventory disproves this extra subject.
                        inventory = reported.get((None,colour,None),())
                        if not (colour in data["colours"] and type(n) is int and n>data["colours"][colour]["count"]
                                and "count" in inventory):
                            issues.append(prefix+" pass 2 must address the first-pass element")
    return issues


def reconcile(ctx,dest,keys,packet,main_agent,blind):
    """The challenge hash binds native measurements, the first report and both identities."""
    folder = dest/"blind"
    submitted = folder/"pass1"/"elements.json"
    final = folder/"pass2"/"elements.json"
    if not submitted.is_file():
        return ["Blind pass 1 and measurement challenge required"] if any(blind.values()) else []
    try:
        first = document(submitted)
        # A packet change invalidates its submissions. Fresh measurements still enter the repair ledger.
        if first.get("packet")!=packet:
            return ["Blind pass 1 belongs to a different packet"] if blind.get("reviewer") else []
        reviewer = first.get("reviewer")
        if (not isinstance(reviewer,str) or not reviewer.strip() or not main_agent or
                reviewer.strip().casefold()==main_agent.strip().casefold()):
            return ["Blind pass 1 requires an independent reviewer"]
        annotation = (submitted.parent/"REPORT.md").read_text(encoding="utf8")
        pairs = first.get("pairs")
        if not annotation.strip() or not annotated_pairs(pairs,len(keys)):
            return ["Blind pass 1 needs REPORT.md and annotated element lists for both panels of every pair"]
        if ctx.cv is None:
            return ["The blind challenge requires OpenCV"]
        reports,bindings,measured = {},{},{}
        for i,f in enumerate(keys,1):
            pair = ctx.native_pair(f)
            output = ctx.out/"analysis"/f"F{f:04d}"
            configs = [scaled_config(load_config(),img.shape[:2]) for img in pair]
            report = inspect_pair(ctx.cv,*pair,output,configs)
            reports[f] = output/"subjects.json"
            # Keep only what the cross-frame prose checker needs in memory.
            # Inventories and full radial profiles can be large on native frames.
            measured[f] = [[dict(spikes=o["spikes"],layered_stars=o["layered_stars"],spikes_by_level=o["spikes_by_level"],
                                 layers=[{k:v for k,v in l.items() if k in ("name","count","regular","symmetric","mirror_iou","spacing_std_deg")}
                                         for l in o["layers"]],
                                 spike_geometry={k:o["spike_geometry"][k] for k in
                                                 ("regular","symmetric","spacing_std_deg","mirror_iou","mask")})
                            for o in report[side]["subjects"]] for side in ("ref","proto")]
            for name,img in zip(("A","B"),pair):
                write_png(ctx.cv,output/(name+".png"),img)
            bindings[str(i)] = dict(path=f"analysis/F{f:04d}/subjects.json",
                                    sha256=hashlib.sha256((output/"subjects.json").read_bytes()).hexdigest())
        conflicts = observations(pairs,reports,False)+text_issues(annotation,measured,keys,"pass 1")
        challenge = dict(packet=packet,main_agent=main_agent,reviewer=reviewer,pass1_sha256=digest([first,annotation]),
                         measurements=bindings,contradictions=conflicts)
        challenge["id"] = digest(challenge)
        (ctx.out/"blind"/"challenge.json").write_text(json.dumps(challenge,indent=2,ensure_ascii=False),encoding="utf8")
        previous = folder/"challenge.json"
        if not previous.is_file() or document(previous).get("id")!=challenge["id"]:
            return ["Blind measurement challenge issued. Return it to the pass-1 reviewer for pass 2."]
        if not final.is_file() or blind.get("pass")!=2:
            return ["Blind pass 2 and its elements.json are required"]
        final_bytes = final.read_bytes()
        second = json.loads(final_bytes)
        if not isinstance(second,dict):
            return ["Expected a pass-2 object in elements.json"]
        if (blind.get("reviewer")!=reviewer or second.get("reviewer")!=reviewer or
                any(row.get("challenge")!=challenge["id"] for row in (blind,second))):
            return ["Blind pass 2 must answer the current challenge with the same independent reviewer"]
        text = second.get("text")
        if not isinstance(text,str) or not text.strip() or blind.get("text")!=text:
            return ["Blind pass 2 requires the reviewer's verbatim assessment"]
        issues = observations(second.get("pairs"),reports,True,pairs)+text_issues(text,measured,keys,"blind pass 2")
        if not issues:
            blind["elements_sha256"] = hashlib.sha256(final_bytes).hexdigest()
        return issues
    except (OSError,ValueError,TypeError) as exc:
        return [f"Invalid blind review evidence ({exc})"]

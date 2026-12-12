"""Reconcile attributed visual observations with the measured outer silhouette."""
import re

_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen".split()
_CN = "零一二三四五六七八九"
_NUMBER = r"(?:\d+|"+"|".join(_NUMBERS)+r")"
_COUNT = re.compile(r"\b("+_NUMBER+r")[-\s]*(?:point(?:ed|s)?|spik(?:ed|es?)|tips?|rays?)\b"
                    r"|\b(?:spikes?|points?|tips?|rays?)\s*[:=]\s*(\d+)"
                    r"|([零一二三四五六七八九十\d]+)\s*(?:个尖角|个尖刺|个尖峰|角星|芒星|个角)",re.I)
_QUALITY = re.compile(r"\b(?:asymmetr(?:ic(?:al)?|y)|symmetr(?:ic(?:al)?|y)|"
                      r"irregular(?:ly)?|regular(?:ly)?|unevenly\s+spaced|evenly\s+spaced)\b"
                      r"|不对称|对称|不规则|规则|间距不均匀|间距均匀",re.I)
_SIDE = re.compile(r"(?i:\b(?:panel|side|image|column)\s+([ab])\b|\b(ref(?:erence)?|proto(?:type)?)\b"
                   r"|\b(top|bottom)(?=\s+(?:panel|image|is|has|shows)|\s*:))"
                   r"|(?<![a-zA-Z0-9])([AB])(?=\s*[:：,，、与和]|\s+(?:subject|has|is|shows|looks|and|are|appears)\b)"
                   r"|原图|参考图?|原型|复刻|上图|下图")
_FRAME = re.compile(r"\b(?:(pair)[\s_#-]*(\d+)|(?:F|frame\s*#?)\s*(\d+))\b|第\s*(\d+)\s*对",re.I)
_SUBJECT = re.compile(r"(?:\bsubject\s*#?|主体\s*)\s*(\d+)",re.I)
_VALUE = r"(\d+(?:\.\d+)?)"
_IS = r"\s*(?:(?:is|of|was|about)\s+|[=:≈]\s*)?"
_SCALARS = {
    "mirror_iou": re.compile(r"\b(?:mirror[- ]?)?IoU"+_IS+_VALUE,re.I),
    "spacing_std_deg": re.compile(r"\b(?:spacing\s+)?(?:std(?:\.?\s+dev)?|standard deviation|SD)"+_IS+_VALUE,re.I),
    "mean_gap": re.compile(_VALUE+r"\s*(?:°|degrees?)\s+(?:angular\s+)?spacing",re.I),
}


def _number(token):
    if token.isdigit():
        return int(token)
    if token.casefold() in _NUMBERS:
        return _NUMBERS.index(token.casefold())
    if "十" in token:
        tens,units = token.split("十",1)
        if (not tens or tens in _CN) and (not units or units in _CN):
            return 10*(_CN.index(tens) if tens else 1)+(_CN.index(units) if units else 0)
    return _CN.index(token) if token in _CN else None


def _claims(text):
    layer = ""
    for part in re.split(r"\b(inner|outer|combined)\b|(?=内层|外层)",text,flags=re.I):
        if not part:
            continue
        if part.lower() in ("inner","outer","combined"):
            layer = "" if part.lower()=="combined" else part.lower()+"."
            continue
        if part.startswith(("内层","外层")):
            layer = "inner." if part.startswith("内层") else "outer."
        for prop,value in _shape_values(part):
            yield layer+prop,value


def _shape_values(text):
    for prop,pattern in _SCALARS.items():
        for match in pattern.finditer(text):
            yield prop,float(match[1])
    for m in _COUNT.finditer(text):
        # A subset of tips can have a different length on an evenly spaced star.
        if re.match(r"\s+(?:(?:are|look|appear)\s+)?(?:longer|shorter|longest|shortest|pointing)\b",
                    text[m.end():],re.I) or re.search(r"\b(?:only\s+the|except\s+for|including)\s*$",text[:m.start()],re.I):
            continue
        n = _number(next(v for v in m.groups() if v is not None))
        if n is not None:
            yield "spikes",n
    for m in _QUALITY.finditer(text):
        word = m[0].lower()
        # A claim about the fill, character or colours does not measure the outline.
        unrelated = r"(?:fill|character|figure|colou?rs?|background|texture|strokes?|radii|lengths?|layout)"
        if re.match(r"\s+"+unrelated+r"\b",text[m.end():],re.I):
            continue
        if re.search(unrelated+r"\s+(?:is|are|looks?)\s+(?:not\s+)?$",text[:m.start()],re.I):
            continue
        prop = "symmetric" if "symmetr" in word or "对称" in word else "regular"
        value = not word.startswith(("asym","irreg","uneven","不")) and "不均" not in word
        if re.search(r"(?:\bnot(?:\s+mirror[- ])?|\bisn't|\bisn’t|\bno)\s*$",text[:m.start()],re.I):
            value = not value
        yield prop,value


def agrees(obj,prop,value):
    geometry = obj["spike_geometry"]
    if "." in prop:
        name,key = prop.split(".",1)
        actual = measured_value(obj,prop)
        if actual is None:
            return False
        prop = key
        if prop=="spikes":
            return abs(actual-value)<=1
        if prop in _SCALARS:
            return abs(actual-value)<={"mirror_iou":.01,"spacing_std_deg":.5,"mean_gap":2}[prop]
        return actual==value
    if prop=="spikes":
        counts = {obj["spikes"]}
        if obj["layered_stars"] and geometry.get("mask")!="core_layers":
            counts.update(obj["spikes_by_level"].values())
        return type(value) is int and value>=0 and any(abs(value-n)<=1 for n in counts)
    if prop in _SCALARS:
        actual = measured_value(obj,prop)
        tolerance = {"mirror_iou":.01,"spacing_std_deg":.5,"mean_gap":2}[prop]
        return actual is not None and abs(actual-value)<=tolerance
    return type(value) is bool and value==geometry[prop]


def measured_value(obj,prop):
    if "." in prop:
        name,key = prop.split(".",1)
        layer = next((l for l in obj.get("layers",[]) if l.get("name")==name),None)
        if layer is None:
            return measured_value(obj,key) if name=="outer" else None
        if key=="mean_gap":
            return 360/layer["count"]
        return layer.get("count" if key=="spikes" else key)
    if prop=="spikes":
        return obj["spikes"]
    if prop=="mean_gap":
        return 360/obj["spikes"] if obj["spikes"] else None
    return obj["spike_geometry"][prop]


def text_issues(text,expected,frames,source,initial_frame=None):
    """Use packet order for pair IDs. Ambiguous claims need an attributed answer."""
    issues = []
    frame,side,subject = initial_frame,None,None
    for sentence in re.split(r"[\n;；。！？!?]+|(?<!\d)\.(?:\s|$)|\.(?=\s+[A-Z])",text):
        fm = _FRAME.search(sentence)
        if fm:
            if fm[3]:
                frame = int(fm[3])
            else:
                i = int(fm[2] or fm[4])
                frame = frames[i-1] if 1<=i<=len(frames) else -1
            side,subject = None,None
        markers = list(_SIDE.finditer(sentence))
        if len(markers)>1:
            parts = [(m,sentence[m.end():markers[i+1].start() if i+1<len(markers) else len(sentence)])
                     for i,m in enumerate(markers)]
            # "A and B are symmetric" attributes the same claim to both sides.
            if len(parts)==2 and parts[0][1].strip().casefold() in ("and","与","和","、","&"):
                parts[0] = (parts[0][0],parts[1][1])
        else:
            parts = [(markers[0] if markers else None,sentence)]
        for marker,part in parts:
            if marker:
                name = next((g for g in marker.groups() if g),marker[0]).lower()
                side = 0 if name in ("a","reference","ref","top","原图","参考","参考图","上图") else 1
                subject = None
            sm = _SUBJECT.search(part)
            if sm:
                subject = int(sm[1])
            for prop,value in _claims(part):
                candidates = []
                for f in ([frame] if frame is not None else frames):
                    if f not in expected:
                        continue
                    for i in ([side] if side is not None else (0,1)):
                        objects = expected[f][i]
                        if subject is not None:
                            objects = objects[subject-1:subject] if subject>=1 else []
                        elif re.search(r"\bstar\b|星",part,re.I) and len(objects)>1:
                            objects = [o for o in objects if o["spikes"]>=3]
                        candidates.extend((f,i,o) for o in objects)
                if candidates and all(agrees(o,prop,value) for _,_,o in candidates):
                    continue
                qualifier = f"{source}, {prop}={value}"
                if candidates and not any(agrees(o,prop,value) for _,_,o in candidates):
                    f,i,obj = candidates[0]
                    measured = measured_value(obj,prop)
                    panel = ("A","B")[i]
                    issues.append(f"visual answer contradicts measurement at F{f:04d}: look again "
                                  f"({qualifier}; panel {panel} measured {measured})")
                else:
                    issues.append(f"Identify the pair, panel and subject for the visual claim ({qualifier})")
    return list(dict.fromkeys(issues))

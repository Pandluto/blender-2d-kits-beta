"""Reference-led component matching and visual quiz measurements."""
from collections import Counter
import numpy as np
from .spatial import overlap
from .star_layers import split_layers, spike_geometry

COLOURS = ("red","orange","yellow","green","cyan","blue","purple","magenta","white","black","grey")
# OpenCV hue is in half degrees. Red wraps at 180.
_HUE = np.searchsorted([7,19,39,81,100,130,148,172],np.arange(180),side="right")%8


def components(cv,mask,minimum):
    _,labels,stats,centers = cv.connectedComponentsWithStats(mask)
    ids = np.flatnonzero(stats[1:,4]>=minimum)+1
    return labels,stats,centers,ids


def contour_of(cv,labels,index,rect):
    x,y,w,h = rect
    binary = (labels[y:y+h,x:x+w]==index).astype("B")
    contour = max(cv.findContours(binary,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_NONE)[0],key=cv.contourArea)
    return contour


class Scene:
    def __init__(self,cv,rgb,cfg):
        self.cv,self.rgb,self.cfg = cv,rgb,cfg
        self.gray = cv.cvtColor(rgb,cv.COLOR_RGB2GRAY)
        hue,sat,value = cv.split(cv.cvtColor(rgb,cv.COLOR_RGB2HSV))
        self.colours = _HUE.astype("B")[hue]
        neutral = sat < cfg["blob"]["saturation"]
        self.colours[neutral] = 10
        self.colours[neutral & (value>=200)] = 8
        self.colours[value<40] = 9
        self.bright_cache = {}
        h,w = self.gray.shape
        width = min(1920,w)
        height = max(1,round(h*width/w))
        sample = cv.resize(rgb,(width,height),interpolation=cv.INTER_AREA) if width<w else rgb
        self.bright_scale = (w/width,h/height)
        self.bright_gray = cv.cvtColor(sample,cv.COLOR_RGB2GRAY) if width<w else self.gray
        self.lightness = cv.cvtColor(sample,cv.COLOR_RGB2LAB)[:,:,0].copy()
        self.saturation = cv.cvtColor(sample,cv.COLOR_RGB2HSV)[:,:,1].copy() if width<w else sat
        self.minimum = max(8,cfg["shape"]["min_area"])

    def bright_mask(self,level):
        close,opening = 7,5
        if level=="pale":
            selected = (self.lightness>150)&(self.saturation<80)
        elif level in ("shell","neutral_shell"):
            selected = (self.lightness>180)&(self.saturation<(90 if level=="shell" else 48))
            opening = 7
        elif level=="core":
            selected = (self.lightness>248)&(self.saturation<30)
            close,opening = 5,3
        else:
            selected = self.bright_gray>level
        cv = self.cv
        closed = cv.morphologyEx(selected.astype("B"),cv.MORPH_CLOSE,np.ones((close,close),"B"))
        outer = cv.findContours(closed,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
        filled = np.zeros_like(closed)
        cv.drawContours(filled,outer,-1,1,cv.FILLED)
        return cv.morphologyEx(filled,cv.MORPH_OPEN,np.ones((opening,opening),"B"))

    def bright_components(self,level):
        if level in self.bright_cache:
            return self.bright_cache[level]
        cv = self.cv
        opened = self.bright_mask(level)
        contours = cv.findContours(opened,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_NONE)[0]
        sx,sy = self.bright_scale
        rows,shapes = [],[]
        for c in contours:
            # Lattice polygon area including the boundary pixel centres.
            area = round((cv.contourArea(c)+len(c)/2+1)*sx*sy)
            if area>=self.minimum:
                x,y,w,h = cv.boundingRect(c)
                if w*h >= .85*opened.size:
                    continue  # A frame-wide light background cannot identify a subject.
                l,t = round(x*sx),round(y*sy)
                rows.append([l,t,round((x+w)*sx)-l,round((y+h)*sy)-t,area])
                shapes.append(c)
        self.bright_cache[level] = np.asarray(rows,dtype=int).reshape(-1,5),shapes
        return self.bright_cache[level]

    def boxes(self,kind):
        if kind=="bright":
            return np.concatenate([self.bright_components(level)[0] for level in ("pale",170,"shell","core")])
        mask = self.mask(kind)
        if not self.cv.countNonZero(mask):
            return np.empty((0,5),dtype=int)
        _,stats,_,ids = components(self.cv,mask,self.minimum)
        return stats[ids]

    def mask(self,kind,roi=None):
        gray = self.gray if roi is None else self.gray[roi]
        colours = self.colours if roi is None else self.colours[roi]
        if kind=="dark":
            return (gray<self.cfg["blob"]["level"]).astype("B")
        return (colours==COLOURS.index(kind)).astype("B")

    def candidates(self):
        h,w = self.gray.shape
        # Integral RGB on a thumbnail supplies local contrast for all bounding
        # boxes in one pass. Component areas and outlines stay at review resolution.
        small = self.cv.resize(self.rgb,(max(1,w//4),max(1,h//4)),interpolation=self.cv.INTER_AREA)
        integral = self.cv.integral(small,sdepth=self.cv.CV_64F)
        sh,sw = small.shape[:2]
        def sums(x,y,r,b):
            return integral[b,r]+integral[y,x]-integral[y,r]-integral[b,x]
        candidates = []
        for kind in ("bright","dark",*COLOURS[:8]):
            boxes = self.boxes(kind)
            if not len(boxes):
                continue
            x,y,bw,bh,area = boxes.T.astype(np.int64)
            x0,y0 = x*sw//w,y*sh//h
            x1,y1 = ((x+bw)*sw+w-1)//w,((y+bh)*sh+h-1)//h
            dx,dy = np.maximum(2,(x1-x0)//3),np.maximum(2,(y1-y0)//3)
            l,t,r,b = np.maximum(0,x0-dx),np.maximum(0,y0-dy),np.minimum(sw,x1+dx),np.minimum(sh,y1+dy)
            n = (x1-x0)*(y1-y0)
            ring = (r-l)*(b-t)-n
            inner = sums(x0,y0,x1,y1)
            contrast = np.max(np.abs(inner/n[:,None]-(sums(l,t,r,b)-inner)/np.maximum(1,ring[:,None])),axis=1)
            borders = (x==0).astype(int)+(y==0)+(x+bw==w)+(y+bh==h)
            valid = (ring>0)&(contrast>=6)&(bw.astype(float)*bh < .85*w*h)&(borders<3)
            valid &= (borders<2)|(bw.astype(float)*bh < .30*w*h)
            for idx in np.flatnonzero(valid)[np.argsort(-(area*contrast)[valid],kind="stable")[:self.cfg["objects"]["top_n"]*2]]:
                candidates.append(dict(kind=kind,bbox=boxes[idx,:4].tolist(),area=int(area[idx]),
                                       borders=int(borders[idx]),contrast=float(contrast[idx]),salience=float(area[idx]*contrast[idx])))
        selected = []
        for item in sorted(candidates,key=lambda c:-c["salience"]):
            if all(overlap(item["bbox"],other["bbox"])<.8 for other in selected):
                selected.append(item)
                if len(selected)==self.cfg["objects"]["top_n"]:
                    break
        return selected

    def describe(self,obj,keep_profiles=False):
        x,y,w,h = obj["bbox"]
        profiles = {}
        footprints = {}
        if obj["kind"]=="bright":
            for level in ("pale",170,200,230,"shell","core"):
                boxes,contours = self.bright_components(level)
                hits = [(overlap(obj["bbox"],box[:4].tolist()),i) for i,box in enumerate(boxes)]
                if hits:
                    iou,i = max(hits)
                    if iou>=.12:
                        footprints[str(level)] = boxes[i].tolist()
                        profiles[str(level)] = spike_geometry(self.cv,contours[i],scale=self.bright_scale,keep_profile=keep_profiles)
        else:
            labels,stats,_,ids = components(self.cv,self.mask(obj["kind"],roi=np.s_[y:y+h,x:x+w]),self.minimum)
            i = min(ids,key=lambda i:abs(int(stats[i,4])-obj["area"]))
            rect = stats[i,:4]
            contour = contour_of(self.cv,labels,i,rect)
            profiles[obj["kind"]] = spike_geometry(self.cv,contour,(x+int(rect[0]),y+int(rect[1])),keep_profile=keep_profiles)
        counts = {k:v["count"] for k,v in profiles.items()}
        votes = Counter(counts.values())
        source = max(profiles,key=lambda k:(bool(profiles[k]["regular"] and counts[k]>=4),votes[counts[k]]))
        layers = None
        if obj["kind"]=="bright":
            for seed in ("core",230,200):
                candidate = profiles.get(str(seed))
                if candidate and candidate["regular"] and candidate["count"]>=4:
                    layers = split_layers(self,obj["bbox"],seed)
                    if layers:
                        break
        if layers:
            combined,obj["layers"] = layers
            source = "core_layers"
            profiles[source] = combined
            counts[source] = combined["count"]
            votes[counts[source]] += 1
            obj.update(bbox=combined["bbox"],area=combined["area_px"])
        elif footprints:
            obj.update(bbox=footprints[source][:4],area=footprints[source][4])
        x,y,w,h = obj["bbox"]
        inventory = self.colours[y:y+h,x:x+w]
        histogram = np.bincount(inventory.ravel(),minlength=len(COLOURS))/(w*h)
        obj["colours"] = dict(zip(COLOURS,map(float,histogram)))
        geometry = profiles[source].copy()
        if not keep_profiles:
            for detail in ("radial_profile_px","contour_px"):
                geometry.pop(detail,None)
        obj["spike_geometry"] = dict(geometry,mask=source,support=votes[counts[source]],mask_counts=counts)
        if keep_profiles:
            obj["profiles"] = profiles
        obj["spikes"] = counts[source]
        obj["spikes_by_level"] = {k:v for k,v in counts.items() if k.isdigit()}
        ladder = obj["spikes_by_level"].values()
        obj["layered_stars"] = bool(layers) or (len(ladder)==3 and min(ladder)>=4 and len(set(ladder))>1)
        strokes = 0
        for i in np.flatnonzero(np.bincount(inventory.ravel(),minlength=11)[:8]>=self.minimum):
            mask = (inventory==i).astype("B")
            mask = self.cv.morphologyEx(mask,self.cv.MORPH_OPEN,np.ones((3,3),"B"))
            contours = self.cv.findContours(mask,self.cv.RETR_EXTERNAL,self.cv.CHAIN_APPROX_SIMPLE)[0]
            for contour in contours:
                short,long = sorted(self.cv.minAreaRect(contour)[1])
                l,t,bw,bh = self.cv.boundingRect(contour)
                area = self.cv.contourArea(contour)
                thin_arc = (2*area/max(1,self.cv.arcLength(contour,True))<.15*long
                            and area<.6*short*long)
                elongated = (long+1)/(short+1)>=self.cfg["blob"]["elongation"]
                if (min(l,t,w-l-bw,h-t-bh)<=0 or long<.06*max(w,h)
                        or not (elongated or thin_arc) or area<max(self.minimum,.0004*w*h)):
                    continue
                margin = max(3,round(short*.5))
                left,top = max(0,l-margin),max(0,t-margin)
                patch = self.rgb[y+top:y+min(h,t+bh+margin),x+left:x+min(w,l+bw+margin)]
                stroke = np.zeros(patch.shape[:2],"B")
                self.cv.drawContours(stroke,[contour-[left,top]],-1,1,self.cv.FILLED)
                kernel = self.cv.getStructuringElement(self.cv.MORPH_ELLIPSE,(2*margin+1,)*2)
                rim = self.cv.dilate(stroke,kernel)-stroke
                inner = np.array(self.cv.mean(patch,mask=stroke)[:3])
                outer = np.array(self.cv.mean(patch,mask=rim)[:3])
                strokes += int(np.max(abs(inner-outer))>=45)
        obj["strokes"] = strokes
        return obj


def match_objects(cv,ref,proto,cfg):
    a,b = Scene(cv,ref,cfg),Scene(cv,proto,cfg)
    return match_scenes(a,b)


def match_scenes(a,b,keep_profiles=False):
    refs = a.candidates()
    protos = b.candidates()
    ah,aw = a.gray.shape
    bh,bw = b.gray.shape
    # Match against every eligible prototype component of each reference kind,
    # including ones that missed the prototype's own top-N salience cutoff.
    matches = {}
    for kind in dict.fromkeys(o["kind"] for o in refs):
        stats = b.boxes(kind)
        ids = range(len(stats))
        used = set()
        for obj in (o for o in refs if o["kind"]==kind):
            x,y,w,h = obj["bbox"]
            target = [x*bw/aw,y*bh/ah,w*bw/aw,h*bh/ah]
            best = max(((overlap(target,stats[i,:4].tolist()),int(i)) for i in ids if i not in used),default=(0,-1))
            if best[0]>=a.cfg["objects"]["min_overlap"] and best[1]>=0:
                i = best[1]
                used.add(i)
                matches[id(obj)] = dict(kind=kind,bbox=stats[i,:4].tolist(),area=int(stats[i,4]))
    memo = {}
    def prototype(obj):
        key = (obj["kind"],*obj["bbox"])
        if key not in memo:
            memo[key] = b.describe(obj,keep_profiles)
        return {**obj,**memo[key]}
    # Thresholds that looked distinct before isolation may resolve to one
    # silhouette. Retain its best available match and its original salience.
    pairs = {}
    for obj in refs:
        ref = a.describe(obj,keep_profiles)
        proto = prototype(matches[id(obj)]) if id(obj) in matches else None
        key = ref["kind"],tuple(ref["bbox"])
        if key not in pairs or (pairs[key][1] is None and proto is not None):
            pairs[key] = (ref,proto)
    return list(pairs.values()),[prototype(o) for o in protos]


def main_subjects(objects):
    # Nested components are interior detail of the enclosing subject. Order
    # independent subjects left-to-right so the answers have a stable meaning.
    # The open background and cropped fields along the canvas perimeter do
    # not contain a whole subject when detached foreground components exist.
    whole = [o for o in objects if not o.get("borders",0)]
    objects = whole or objects
    greatest = max((o["salience"] for o in objects),default=0)
    objects = [o for o in objects if o["salience"]>=.35*greatest]
    main = []
    for obj in sorted(objects,key=lambda o:-(o["bbox"][2]*o["bbox"][3])):
        x,y,w,h = obj["bbox"]
        if any(max(x,l)<min(x+w,l+bw) and max(y,t)<min(y+h,t+bh) and
               (min(x+w,l+bw)-max(x,l))*(min(y+h,t+bh)-max(y,t))>.75*w*h
               for l,t,bw,bh in (p["bbox"] for p in main)):
            continue
        main.append(obj)
    return sorted(main,key=lambda o:(o["bbox"][0],o["bbox"][1]))

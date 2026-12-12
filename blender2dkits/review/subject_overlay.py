"""Draw measured contours and register missing foreground elements to their subject."""
import numpy as np

from .objects import COLOURS
from .spatial import overlap

OUTER = (52,245,244)
INNER = (255,168,45)
MISSING = (255,105,90)
OTHER = (255,113,229)
HUES = dict(zip(COLOURS[:8],[(254,94,98),(255,167,60),(255,239,61),(114,254,109),
                              (105,245,239),(114,164,255),(190,134,255),(255,132,218)]))
SIDES = ("ref","proto")


def label(cv,panel,text,position,colour,size=.65):
    (w,h),base = cv.getTextSize(text,cv.FONT_HERSHEY_SIMPLEX,size,2)
    x,y = np.rint(position).astype(int)
    pos = (max(1,min(x,panel.shape[1]-w-2)),max(h+1,min(y,len(panel)-base-1)))
    cv.putText(panel,text,pos,cv.FONT_HERSHEY_SIMPLEX,size,(14,16,21),5,cv.LINE_AA)
    cv.putText(panel,text,pos,cv.FONT_HERSHEY_SIMPLEX,size,colour,2,cv.LINE_AA)


def dashed(cv,panel,points,colour,outlined=False):
    points = np.asarray(points,dtype=float)
    distances = np.r_[0,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
    offsets = np.arange(0,distances[-1]+1,1.)
    path = np.rint([np.interp(offsets,distances,axis) for axis in points.T]).T.astype("i")
    for i in range(0,len(path),14):
        if outlined:
            cv.polylines(panel,[path[i:i+8]],False,(25,19,29),5,cv.LINE_AA)
        cv.polylines(panel,[path[i:i+8]],False,colour,2,cv.LINE_AA)


def element_outline(scene,element):
    x,y,w,h = element["bbox"]
    if element["kind"]=="bright":
        level = element["mask"]
        boxes,contours = scene.bright_components(int(level) if level.isdigit() else level)
        i = max(range(len(boxes)),key=lambda i:overlap(element["bbox"],boxes[i,:4]))
        return contours[i][:,0]*scene.bright_scale
    mask = scene.mask(element["kind"],roi=np.s_[y:y+h,x:x+w])
    contours = scene.cv.findContours(mask,scene.cv.RETR_EXTERNAL,scene.cv.CHAIN_APPROX_SIMPLE)[0]
    contour = max(contours,key=lambda c:overlap([0,0,w,h],scene.cv.boundingRect(c)))
    return contour[:,0]+[x,y]


def matched_centers(report):
    """Match only subjects with measured counterparts, in normalized coordinates."""
    anchors = []
    for obj in report["ref"]["subjects"]:
        bbox = obj["bbox"]
        for item in report["elements"]:
            if not item["ref"] or not item["proto"] or item["ref"]["bbox"]!=bbox:
                continue
            protos = report["proto"]["subjects"]
            other = max(protos,key=lambda o:overlap(o["bbox"],item["proto"]["bbox"]),default=None)
            if other and overlap(other["bbox"],item["proto"]["bbox"])>.5:
                anchors.append(tuple((np.array(o["spike_geometry"]["center_px"])/report[s]["size"],
                                      np.array(o["bbox"])/np.tile(report[s]["size"],2))
                                     for s,o in zip(SIDES,(obj,other))))
                break
    return anchors


def foreground_shift(entry,index,report,anchors):
    """Leave background regions in frame coordinates. Move local details with their subject."""
    if entry["kind"] not in HUES:
        return np.zeros(2)
    box = np.array(entry["bbox"])/np.tile(report[SIDES[index]]["size"],2)
    center = box[:2]+box[2:]/2
    nearby = []
    for pair in anchors:
        own,region = pair[index]
        if (np.all(center>=region[:2]-.15*region[2:]) and np.all(center<=region[:2]+1.15*region[2:])
                and np.prod(box[2:])<.8*np.prod(region[2:])):
            nearby.append((np.linalg.norm(center-own),pair[1-index][0]-own))
    return min(nearby,key=lambda a:a[0])[1] if nearby else np.zeros(2)


def add_colour_details(report,anchors):
    """Keep the largest localized components of each marked colour around the subjects."""
    elements = report["elements"]
    for index,side in enumerate(SIDES):
        data = report[side]
        for obj in data["subjects"]:
            x,y,w,h = obj["bbox"]
            for colour,inventory in data["colours"].items():
                if sum(c["area"] for c in inventory["components"])>.06*np.prod(data["size"]):
                    continue  # Background fields already have salient-object outlines.
                nearby = 0
                for comp in inventory["components"]:
                    l,t,bw,bh = comp["bbox"]
                    if comp["area"]<max(data["minimum_area_px"],.001*w*h):
                        break
                    if not (x-.12*w<=l+bw/2<=x+1.12*w and y-.12*h<=t+bh/2<=y+1.12*h and bw*bh<.4*w*h):
                        continue
                    nearby += 1
                    if nearby>3:
                        break
                    if any(e[side] and e[side]["kind"]==colour and e[side]["bbox"]==comp["bbox"] for e in elements):
                        continue
                    item = dict(kind=colour,bbox=comp["bbox"],mask=colour)
                    other = SIDES[1-index]
                    box = np.array(comp["bbox"])/np.tile(data["size"],2)
                    box[:2] += foreground_shift(item,index,report,anchors)
                    candidates = [e for e in elements if e[side] is None and e[other]["kind"]==colour]
                    match = max(candidates,key=lambda e:overlap(box,e[other]["bbox"]/np.tile(report[other]["size"],2)),default=None)
                    if match and overlap(box,match[other]["bbox"]/np.tile(report[other]["size"],2))>=.3:
                        match[side] = item
                    else:
                        elements.append({"id":len(elements)+1,side:item,other:None})


def draw_subject(cv,panel,obj,scale):
    center = np.array(obj["spike_geometry"]["center_px"])*scale
    for i,layer in enumerate(obj["layers"]):
        colour = INNER if i else OUTER
        contour = np.rint(np.array(layer["contour_px"])*scale).astype("i")
        cv.polylines(panel,[contour],True,(18,23,26),5,cv.LINE_AA)
        cv.polylines(panel,[contour],True,colour,3,cv.LINE_AA)
        angles = np.array(layer["tip_angles_deg"])
        # The tip nearest twelve o'clock is T1. Continue clockwise across north.
        first = np.argmin(abs((angles+180)%360-180))
        for n,j in enumerate(np.roll(np.arange(len(angles)),-first),1):
            t = np.deg2rad(angles[j])
            direction = np.array([np.sin(t),-np.cos(t)])
            pos = center+direction*layer["tip_radii_px"][j]*scale
            cv.circle(panel,np.rint(pos).astype(int),3,colour,-1,cv.LINE_AA)
            label(cv,panel,f"T{n}",pos+direction*20+[-10,7],colour,.85)
    cv.drawMarker(panel,np.rint(center).astype(int),(15,20,20),cv.MARKER_CROSS,35,6)
    cv.drawMarker(panel,np.rint(center).astype(int),OUTER,cv.MARKER_CROSS,35,3)


def render_overlay(cv,scenes,report):
    width = min(1920,max(s.gray.shape[1] for s in scenes))
    anchors = matched_centers(report)
    add_colour_details(report,anchors)
    panels = []
    for i,side in enumerate(SIDES):
        img = scenes[i].rgb
        h,w = img.shape[:2]
        panel = cv.resize(img,(width,max(1,round(h*width/w))),interpolation=cv.INTER_AREA)
        size = np.array([width,len(panel)])
        subjects = report[side]["subjects"]
        for item in report["elements"]:
            missing = item[side] is None
            j = 1-i if missing else i
            entry = item[SIDES[j]]
            scale = size/report[SIDES[j]]["size"]
            x,y,bw,bh = entry["bbox"]
            shift = foreground_shift(entry,j,report,anchors)*size if missing else np.zeros(2)
            start = np.rint(np.array([x,y])*scale+shift).astype(int)
            end = np.rint(np.array([x+bw,y+bh])*scale+shift).astype(int)-1
            cv.rectangle(panel,start,end,(104,107,115),1)
            if not missing and any(obj["bbox"]==entry["bbox"] and obj["layers"] for obj in subjects):
                continue
            colour = MISSING if missing else HUES.get(entry["kind"],(201,206,226))
            if entry["mask"]=="core_layers":
                obj = next((o for o in report[SIDES[j]]["subjects"] if o["bbox"]==entry["bbox"]),None)
                if not obj:
                    continue
                outline = np.array(obj["spike_geometry"]["contour_px"])
            else:
                outline = element_outline(scenes[j],entry)
            outline = outline*scale+shift
            if missing:
                dashed(cv,panel,np.vstack([outline,outline[:1]]),colour)
            else:
                cv.polylines(panel,[np.rint(outline).astype("i")],True,colour,2,cv.LINE_AA)
            label(cv,panel,f"{item['id']} {entry['kind']}",start+[2,-3],colour,.65)
        for obj in subjects:
            draw_subject(cv,panel,obj,size/[w,h])
        for obj in report[SIDES[1-i]]["subjects"]:
            center = size*np.array(obj["spike_geometry"]["center_px"])/report[SIDES[1-i]]["size"]
            for axis in (np.array([23,0]),np.array([0,23])):
                dashed(cv,panel,[center-axis,center+axis],OTHER,outlined=True)
        panels.append(panel)
    return panels


def legend(cv,width,report):
    lines = []
    for side,title in zip(SIDES,("A   REFERENCE","B   PROTOTYPE")):
        items = [o["spike_geometry"].get("headline",f"{o['spikes']} tips") for o in report[side]["subjects"]]
        lines.append((title+"    "+", ".join(items),(235,238,245)))
    lines.extend([("Cyan: silhouette / outer tips     Orange: inner tips",OUTER),
                  ("Solid cross: centre     Dashed cross: other centre",OTHER),
                  ("Solid: present     Dashed: missing at registered position",MISSING)])
    factor = min(.8,max(.18,width/900))
    step = max(15,round(36*factor))
    strip = np.full((step*len(lines)+10,width,3),(25,28,35),"B")
    for i,(text,colour) in enumerate(lines):
        cv.putText(strip,text,(6,step*(i+1)),cv.FONT_HERSHEY_SIMPLEX,factor,colour,max(1,round(factor*2)),cv.LINE_AA)
    return strip

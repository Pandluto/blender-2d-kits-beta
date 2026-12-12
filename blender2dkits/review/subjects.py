"""Standalone paired subject inspection in the pixel coordinates of each input."""
import json
from pathlib import Path

import numpy as np

from ._cv import cv as opencv
from .config import load_config, scaled_config
from .objects import COLOURS, Scene, components, main_subjects, match_scenes
from .spatial import overlap
from .subject_overlay import render_overlay,legend


def write_png(cv,path,rgb):
    ok,data = cv.imencode(".png",cv.cvtColor(rgb,cv.COLOR_RGB2BGR),[cv.IMWRITE_PNG_COMPRESSION,2])
    if not ok:
        raise OSError(f"Cannot encode {path}")
    data.tofile(path)


def _layers(obj):
    """Describe threshold-dependent tip sets. A positive offset is clockwise."""
    if "layers" in obj:
        return obj["layers"]
    profile = obj["spike_geometry"]
    if profile["count"]<3:
        return []
    return [dict(name="silhouette",masks=[profile["mask"]],offset_from_first_deg=None,
                 **{k:profile[k] for k in ("count","center_px","tip_angles_deg","tip_radii_px",
                                           "spacing_std_deg","regular","contour_px")})]


def _inventory(scene,colour):
    cv = scene.cv
    mask = scene.mask(colour)
    items = []
    if cv.countNonZero(mask):
        labels,stats,_,ids = components(cv,mask,scene.minimum)
        for i in ids:
            x,y,w,h,area = map(int,stats[i])
            points = cv.findNonZero((labels[y:y+h,x:x+w]==i).astype("B"))
            short,long = sorted(cv.minAreaRect(points)[1])
            items.append(dict(bbox=[x,y,w,h],area=area,elongation=(long+1)/(short+1)))
    items.sort(key=lambda c:(-c["area"],c["bbox"]))
    return dict(count=len(items),components=items)


def _preview(cv,img,width):
    h,w = img.shape[:2]
    return cv.resize(img,(width,max(1,round(h*width/w))),interpolation=cv.INTER_AREA)


def _elements(pairs,protos):
    items = [[r,p] for r,p in pairs]
    for obj in protos:
        if not any(p and p["kind"]==obj["kind"] and overlap(p["bbox"],obj["bbox"])>=.65 for _,p in items):
            items.append([None,obj])
    return [dict(id=i,**{k:dict(kind=o["kind"],bbox=o["bbox"],mask=o["spike_geometry"]["mask"]) if o else None
                         for k,o in zip(("ref","proto"),item)}) for i,item in enumerate(items,1)]


def _contact_sheet(cv,scenes,colours,overlays):
    width = 384
    rows = []
    for mask in ["overlay","luma","170","200","230","pale","shell","neutral_shell","core",*colours]:
        panels = []
        for i,scene in enumerate(scenes):
            if mask=="overlay":
                image = _preview(cv,overlays[i],width)
            elif mask=="luma":
                image = cv.cvtColor(_preview(cv,scene.gray,width),cv.COLOR_GRAY2RGB)
            else:
                if mask in colours:
                    binary = scene.mask(mask)
                else:
                    binary = scene.bright_mask(int(mask) if mask.isdigit() else mask)
                tile = _preview(cv,binary*255,width)
                image = cv.cvtColor(tile,cv.COLOR_GRAY2RGB)
            title = np.zeros((25,width,3),"B")
            label = {"pale":"S < 80, Lab L > 150","shell":"S < 90, Lab L > 180",
                     "neutral_shell":"S < 48, Lab L > 180","core":"S < 30, Lab L > 248"}.get(mask,"luma > "+mask if mask.isdigit() else mask)
            cv.putText(title,("A","B")[i]+"   "+label,(8,18),cv.FONT_HERSHEY_SIMPLEX,.55,(245,245,245),1,cv.LINE_AA)
            panels.append(np.vstack([title,image]))
        h = max(map(len,panels))
        rows.append(np.hstack([np.pad(p,((0,h-len(p)),(0,0),(0,0))) for p in panels]))
    return np.vstack(rows)


def inspect_pair(cv,ref,proto,out,configs):
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    scenes = [Scene(cv,img,cfg) for img,cfg in zip((ref,proto),configs)]
    pairs,protos = match_scenes(*scenes,keep_profiles=True)
    elements = _elements(pairs,protos)
    recipes = {str(n):f"luma > {n}" for n in (170,200,230)}
    recipes["pale"] = "HSV S < 80 and 8-bit Lab L > 150"
    recipes.update(shell="HSV S < 90, Lab L > 180, close 7 and open 7",
                   neutral_shell="HSV S < 48, Lab L > 180, close 7 and open 7",
                   core="HSV S < 30, Lab L > 248, close 5 and open 3",
                   core_layers="Core-connected shell, continuous radial runs and separate, rotated core tips")
    recipes["dark"] = f"luma < {configs[0]['blob']['level']}"
    cuts = (0,7,19,39,81,100,130,148,172)
    for i,colour in enumerate(COLOURS[:8]):
        hue = f"[{cuts[i]}, {cuts[i+1]})"+(" or [172, 180)" if i==0 else "")
        recipes[colour] = f"OpenCV HSV H in {hue}, S >= {configs[0]['blob']['saturation']}, V >= 40"
    report = dict(schema_version=1,recipes=recipes,elements=elements,
                  bright_cleanup="Width capped at 1920, close 7x7, fill holes, open 5x5",
                  angle_convention="Clockwise from up, native pixels for centres and radii")
    totals = {}
    for side,scene,objects in zip(("ref","proto"),scenes,([r for r,_ in pairs],protos)):
        subjects = main_subjects(objects)
        for obj in subjects:
            obj["layers"] = _layers(obj)
        inventories = {c:_inventory(scene,c) for c in COLOURS[:8]}
        for colour,inv in inventories.items():
            totals[colour] = totals.get(colour,0)+sum(c["area"] for c in inv["components"])
        report[side] = dict(size=list(scene.gray.shape[::-1]),subjects=subjects,colours=inventories,
                            minimum_area_px=scene.minimum)
    dominant = sorted((c for c in totals if totals[c]),key=lambda c:-totals[c])
    report["panel_hues"] = dominant
    panels = render_overlay(cv,scenes,report)
    write_png(cv,out/"overlay.png",np.vstack([*panels,legend(cv,panels[0].shape[1],report)]))
    write_png(cv,out/"masks.png",_contact_sheet(cv,scenes,dominant,panels))
    (out/"subjects.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
    return report


def inspect_subjects(ref_png,proto_png,out):
    """Write subjects.json, masks.png and a numbered stacked overlay.png for two images."""
    cv = opencv()
    imgs = []
    for path in (ref_png,proto_png):
        image = cv.imdecode(np.fromfile(path,"B"),cv.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"Cannot decode {path}")
        imgs.append(cv.cvtColor(image,cv.COLOR_BGR2RGB))
    configs = [scaled_config(load_config(),img.shape[:2]) for img in imgs]
    return inspect_pair(cv,*imgs,out,configs)

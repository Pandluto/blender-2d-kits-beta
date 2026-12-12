"""Contour-normal 10-90% edge width and within-cover component distributions."""
import numpy as np


# Parallel Zhang-Suen thinning. Each LUT index encodes the eight neighbors clockwise from north.
_NEIGHBORS = np.array([[128,1,2],[64,0,4],[32,16,8]],dtype=np.float32)


def thinning_tables():
    bits = (np.arange(256)[:,None] >> np.arange(8)) & 1
    north,east,south,west = bits[:,::2].T.astype(bool)
    transitions = ((1-bits)*np.roll(bits,-1,axis=1)).sum(1)
    border = (bits.sum(1)>=2) & (bits.sum(1)<=6) & (transitions==1)
    first = border & ~(north & east & south) & ~(east & south & west)
    second = border & ~(north & east & west) & ~(north & south & west)
    return first.astype("B"),second.astype("B")


_REMOVE = thinning_tables()


def skeleton_length(cv, component):
    line = component.copy()
    while True:
        before = cv.countNonZero(line)
        for lut in _REMOVE:
            neighbors = cv.filter2D(line,-1,_NEIGHBORS,borderType=cv.BORDER_CONSTANT)
            line &= 1-cv.LUT(neighbors,lut)
        if cv.countNonZero(line)==before:
            break
    # Sum pixel-center links, counting a diagonal only where there is no orthogonal shortcut.
    horizontal = (line[:,:-1] & line[:,1:]).sum()
    vertical = (line[:-1] & line[1:]).sum()
    nw,ne,sw,se = line[:-1,:-1],line[:-1,1:],line[1:,:-1],line[1:,1:]
    diagonals = (nw & se & ~(ne|sw)).sum() + (ne & sw & ~(nw|se)).sum()
    return float(horizontal + vertical + np.sqrt(2)*diagonals)


def statistics(cv, data, cfg, rgb=None):
    gray = data["gray"]
    result = {}
    for polarity, selected in (("dark",gray<cfg["level"]),("bright",gray>cfg["bright_level"])):
        mask = (selected & data["cover"]).astype("B")
        _, labels, boxes, _ = cv.connectedComponentsWithStats(mask)
        areas = boxes[1:,cv.CC_STAT_AREA]
        low = 0
        for high in cfg["small_bins"]:
            result[f"{polarity}_count_le_{high}"] = int(((areas>low)&(areas<=high)).sum())
            low = high
        prefix = "" if polarity=="dark" else "bright_"
        for key,value in contour_profiles(cv,gray,labels,boxes,cfg).items():
            result[prefix+key] = value
    if rgb is not None:
        # Components outside cover cannot contribute. Keep the 2x2 labelling
        # grid aligned with the native canvas, including for odd crop origins.
        cover = data["cover"]
        x,y,w,h = cv.boundingRect(cover.view("B"))
        roi = np.s_[y//2*2:y+h,x//2*2:x+w]
        if cover[roi].size:
            hsv = cv.cvtColor(rgb[roi],cv.COLOR_RGB2HSV)
            bucket = (hsv[:,:,0]+15)%180//30
            eligible = cover[roi] & (hsv[:,:,1]>=cfg["saturation"])
        for hue in range(0,180,30):
            if not cover[roi].size:
                result[f"hue_{hue}_count"] = result[f"hue_{hue}_length"] = 0
                continue
            mask = (eligible & (bucket==hue//30)).astype("B")
            _, labels_hue, boxes_hue, _ = cv.connectedComponentsWithStats(mask)
            lengths = []
            for i in np.flatnonzero(boxes_hue[1:,cv.CC_STAT_AREA]>=cfg["min_area"])+1:
                x,y,w,h,_ = boxes_hue[i]
                local = (labels_hue[y:y+h,x:x+w]==i).astype("B")
                contour = cv.findContours(local,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0][0]
                short,long = sorted(cv.minAreaRect(contour)[1])
                ratio = (long+1)/(short+1)
                if ratio >= cfg["elongation"]:
                    lengths.append(skeleton_length(cv,local))
            result[f"hue_{hue}_count"] = len(lengths)
            result[f"hue_{hue}_length"] = sum(lengths)
    return result


def contour_profiles(cv, gray, labels, boxes, cfg):
    areas = boxes[1:,cv.CC_STAT_AREA]
    result = {}
    widths,roundness = [],[]
    r = cfg["radius"]
    steps = np.arange(-r,r+1,dtype=np.float32)
    for i in np.flatnonzero(areas>=cfg["min_area"])+1:
        x,y,w,h,_ = boxes[i]
        local = (labels[y:y+h,x:x+w]==i).astype("B")
        c = max(cv.findContours(local,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_NONE)[0],key=cv.contourArea)
        perimeter = cv.arcLength(c,True)
        if not perimeter:
            continue
        roundness.append(4*np.pi*cv.contourArea(c)/perimeter**2)
        pts = c[:,0].astype("f")
        tangent = np.roll(pts,-1,axis=0)-np.roll(pts,1,axis=0)
        sel = np.linspace(0,len(pts)-1,min(len(pts),cfg["profiles"]),dtype=int)
        normals = tangent[sel,::-1].copy()
        normals[:,0] *= -1
        normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1)
        xx = x+pts[sel,0,None]+normals[:,0,None]*steps
        yy = y+pts[sel,1,None]+normals[:,1,None]*steps
        valid = ((xx>=0)&(xx<gray.shape[1])&(yy>=0)&(yy<gray.shape[0])).all(1)
        profiles = cv.remap(gray,xx.astype('f'),yy.astype('f'),cv.INTER_LINEAR).astype(float)[valid]
        samples = []
        for p in profiles:
            if p[0]>p[-1]:
                p=p[::-1]
            if p[-1]-p[0]>=cfg["contrast"]:
                profile = np.maximum.accumulate((p-p[0])/(p[-1]-p[0]))
                samples.append(float(np.diff(np.interp([.1,.9],profile,steps))[0]))
        if samples:
            widths.append(np.median(samples))
    for name,values in (("width",widths),("roundness",roundness)):
        for q in (10,50,90):
            result[f"{name}_p{q}"] = float(np.percentile(values,q)) if values else None
    return result

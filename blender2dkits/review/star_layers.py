"""Separate a bright radial core and a rotated, connected pale silhouette."""
import numpy as np


def mirror_iou(mask,axis):
    width = mask.shape[1]
    axis = round(2*axis)
    common = mask[:,max(0,axis-width+1):min(width,axis+1)]
    intersection = np.count_nonzero(common & common[:,::-1])
    return float(intersection/(2*np.count_nonzero(mask)-intersection))


def spike_geometry(cv, contour, origin=(0,0), scale=(1.,1.), keep_profile=False):
    """Measure the filled silhouette. Angles increase clockwise from twelve o'clock."""
    x,y,w,h = cv.boundingRect(contour)
    points = contour[:,0] - [x,y]
    mask = np.zeros((h,w),"B")
    cv.fillPoly(mask,[points.astype("i")],1)
    moments = cv.moments(mask,binaryImage=True)
    area = moments["m00"]
    cx,cy = moments["m10"]/area,moments["m01"]/area
    dx,dy = (points[:,0]-cx)*scale[0],(points[:,1]-cy)*scale[1]
    angles = np.floor(np.degrees(np.arctan2(dx,-dy))%360).astype(int)%360
    profile = np.zeros(360)
    np.maximum.at(profile,angles,np.hypot(dx,dy))
    known = np.flatnonzero(profile)
    if len(known):
        # Carry the last observed radius across empty degree bins, including north.
        profile = profile[known[np.searchsorted(known,np.arange(360),side="right")-1]]
    ring = np.tile(profile,3)
    peaks = []
    for i in np.flatnonzero((profile>=np.roll(profile,1)) & (profile>np.roll(profile,-1)))+360:
        peak = ring[i]
        if peak==ring[i-8:i+9].max() and peak-ring[i-25:i+26].min()>.12*profile.max():
            peaks.append(int(i-360))
    # Non-maximum suppression must also join peaks straddling 359/0 degrees.
    tips = []
    for i in sorted(peaks,key=lambda a:-profile[a]):
        if all(min(abs(i-j),360-abs(i-j))>=10 for j in tips):
            tips.append(i)
    tips.sort()
    spacing = float(np.std(np.diff([*tips,tips[0]+360]))) if len(tips)>=3 else None
    # Reflect about the vertical centroid axis; pixels outside the original
    # bbox contribute to the union, never wrap to the other edge.
    iou = mirror_iou(mask,cx)
    result = dict(count=len(tips),center_px=[(x+cx+.5)*scale[0]-.5+origin[0],(y+cy+.5)*scale[1]-.5+origin[1]],
                tip_angles_deg=tips,tip_radii_px=profile[tips].tolist(),spacing_std_deg=spacing,
                regular=spacing<=.15*360/len(tips) if spacing is not None else None,
                mirror_iou=iou,symmetric=iou>=.65)
    if keep_profile:
        result.update(radial_profile_px=profile.tolist(),area_px=round(area*scale[0]*scale[1]),
                      contour_px=((cv.approxPolyDP(contour,1.,True)[:,0]+.5)*scale-.5+origin).round(2).tolist(),
                      bbox=[round(x*scale[0])+origin[0],round(y*scale[1])+origin[1],
                            round((x+w)*scale[0])-round(x*scale[0]),round((y+h)*scale[1])-round(y*scale[1])])
    return result


def polar_profile(cv, contour, center):
    """Follow each ray out of the core, stopping at its first exit from the mask."""
    x,y,w,h = cv.boundingRect(contour)
    filled = np.zeros((h+2,w+2),"B")
    cv.drawContours(filled,[contour],-1,1,cv.FILLED,offset=(1-x,1-y))
    angles = np.deg2rad(np.arange(360))[:,None]
    radius = np.arange(np.ceil(np.hypot(w,h))+2)
    cx,cy = center-np.array([x-1,y-1])
    xx = np.rint(cx+np.sin(angles)*radius).astype(int).clip(0,w+1)
    yy = np.rint(cy-np.cos(angles)*radius).astype(int).clip(0,h+1)
    return np.maximum(0,np.argmin(filled[yy,xx],axis=1)-1)


def split_layers(scene,box,seed):
    cv = scene.cv
    scale = np.array(scene.bright_scale)
    boxes,cores = scene.bright_components(seed)
    x,y,w,h = box
    # Associate a white seed with this candidate, never a distant bright spot.
    for i in np.argsort(-boxes[:,4],kind="stable"):
        bx,by,bw,bh,area = boxes[i]
        if min(bw,bh)<24 or area<.025*w*h or not (x<=bx+bw/2<x+w and y<=by+bh/2<y+h):
            continue
        core = spike_geometry(cv,cores[i],scale=scale,keep_profile=True)
        if core["count"]<4 or not core["regular"]:
            continue
        center = (np.array(core["center_px"])+.5)/scale-.5
        for recipe in ("shell","neutral_shell"):
            _,shells = scene.bright_components(recipe)
            shell = next((c for c in shells if cv.pointPolygonTest(c,tuple(center),False)>=0),None)
            if shell is None or cv.contourArea(shell)<1.15*cv.contourArea(cores[i]):
                break
            layers = separate_rays(cv,core,polar_profile(cv,shell,center),center,scale,recipe,str(seed))
            if layers:
                return layers
    return None


def separate_rays(cv,core,radii,center,scale,recipe,seed):
    inner_angles = np.array(core["tip_angles_deg"])
    pitch = 360/len(inner_angles)
    if pitch<18:
        return None
    outer_angles = []
    for a,gap in zip(inner_angles,np.diff(np.r_[inner_angles,inner_angles[0]+360])):
        # Seek a real maximum between inner rays. A plain white star only
        # has a valley here. A second set must persist around the entire core.
        arc = np.arange(a+1,a+gap)%360
        candidates = arc[(np.arange(1,gap)>.20*gap)&(np.arange(1,gap)<.80*gap)]
        if not len(candidates):
            return None
        peak = candidates[np.argmax(radii[candidates])]
        neighbours = radii[(peak+np.arange(-5,6))%360]
        cut = (peak-a)%360-1
        depth = radii[peak]-max(radii[arc[:cut+1]].min(),radii[arc[cut:]].min())
        if radii[peak]<neighbours.max() or depth<.10*radii[peak]:
            return None
        outer_angles.append(int(peak))
    outer_angles = np.array(sorted(outer_angles))
    gaps = np.diff(np.r_[outer_angles,outer_angles[0]+360])
    if np.std(gaps)>.15*pitch or np.median(radii[outer_angles])*scale.mean()<1.12*np.median(core["tip_radii_px"]):
        return None
    if len(outer_angles)%2==0:
        lengths = radii[outer_angles]
        if np.any(lengths>1.65*np.roll(lengths,len(lengths)//2)):
            return None  # A one-sided sky extension survives this threshold.

    # Between supported tips the shortest observed rays locate the clefts.
    # This reconstructs the outer star beneath the overlapping white tips
    # and discards sky lobes outside its regular, core-connected branches.
    polygon = []
    for a,gap in zip(outer_angles,gaps):
        arc = (a+np.arange(1,gap))%360
        # Infer the hidden valley from the observed flanks on either side
        # of the inner tip (pool equally deep minima about the bisector).
        valley = arc[radii[arc]<=radii[arc].min()+1]
        v = valley[np.argmin(abs((valley-a)%360-gap/2))]
        polygon.extend([(a,radii[a]),(v,radii[v])])
    def coordinates(angles,lengths):
        t = np.deg2rad(angles)
        points = center+np.column_stack([np.sin(t)*lengths,-np.cos(t)*lengths])
        return (points+.5)*scale-.5
    outline = coordinates(*np.array(polygon).T)
    outer_tips = coordinates(outer_angles,radii[outer_angles])
    native_radii = np.linalg.norm(outer_tips-core["center_px"],axis=1)
    delta = (inner_angles[:,None]-outer_angles+180)%360-180
    offsets = delta[np.arange(len(inner_angles)),np.argmin(abs(delta),axis=1)]
    phase = np.angle(np.mean(np.exp(2j*np.pi*offsets/pitch)))*pitch/(2*np.pi)
    outer = dict(name="outer",masks=[recipe],count=len(outer_angles),center_px=core["center_px"],
                 tip_angles_deg=outer_angles.tolist(),tip_radii_px=native_radii.tolist(),
                 spacing_std_deg=float(np.std(gaps)),regular=True,contour_px=outline.round(2).tolist(),
                 offset_from_first_deg=None)
    inner = {k:core[k] for k in ("count","center_px","tip_angles_deg","tip_radii_px","spacing_std_deg",
                                  "regular","mirror_iou","symmetric","contour_px")}
    inner.update(name="inner",masks=[seed],offset_from_first_deg=float(phase),offsets_deg=offsets.tolist())

    # Compute the headline symmetry on the union of the isolated polygons.
    both = [np.rint(layer["contour_px"]).astype("i") for layer in (outer,inner)]
    x,y,w,h = cv.boundingRect(np.vstack(both))
    mask = np.zeros((h,w),"B")
    cv.fillPoly(mask,[both[0]-[x,y]],1)
    outer["mirror_iou"] = mirror_iou(mask,core["center_px"][0]-x)
    outer["symmetric"] = outer["mirror_iou"]>=.65
    cv.fillPoly(mask,[both[1]-[x,y]],1)
    area = int(mask.sum())
    iou = mirror_iou(mask,core["center_px"][0]-x)
    angles = np.r_[outer_angles,inner_angles]
    order = np.argsort(angles)
    ordered = angles[order]
    std = float(np.std(np.diff(np.r_[ordered,ordered[0]+360])))
    headline = f"layered {outer['count']}+{inner['count']} = {len(angles)}"
    all_contours = cv.findContours(mask,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
    combined = max(all_contours,key=cv.contourArea)+[x,y]
    profile = dict(count=len(angles),headline=headline,center_px=core["center_px"],tip_angles_deg=ordered.tolist(),
                   tip_radii_px=np.r_[native_radii,core["tip_radii_px"]][order].tolist(),spacing_std_deg=std,
                   regular=std<=.15*360/len(angles),symmetric=iou>=.65,mirror_iou=iou,
                   bbox=[x,y,w,h],area_px=area,contour_px=combined[:,0].tolist(),
                   radial_profile_px=polar_profile(cv,combined.astype("i"),np.array(core["center_px"])).tolist())
    return profile,[outer,inner]

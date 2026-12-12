"""Reference-only diagnostics. Measurements use source pixels; sheets are labelled previews."""
from collections import defaultdict
import numpy as np
from .transition import best_iou


def preview(cv, image):
    if image.ndim == 2:
        image = cv.cvtColor(image, cv.COLOR_GRAY2RGB)
    h,w = image.shape[:2]
    return cv.resize(image,(320,max(1,round(h*320/w))),interpolation=cv.INTER_AREA)


def chromatic(cv, rgb, band, cfg):
    # Sample inside the band only; compare centered, normalized channel signals.
    y,x = np.nonzero(band)
    r = cfg["shift"]
    keep = (x>=r)&(x<rgb.shape[1]-r)&(y>=r)&(y<rgb.shape[0]-r)
    y,x = y[keep],x[keep]
    take = np.linspace(0,len(y)-1,min(len(y),8192),dtype=int)
    y,x = y[take],x[take]
    result = {}
    for channel,name in [(0,"red"),(2,"blue")]:
        best = None
        if len(y)>=cfg["min_band"]:
            base = rgb[y,x,1].astype(float)
            for dx,dy in sorted(((i,j) for i in range(-r,r+1) for j in range(-r,r+1)),
                                key=lambda p:p[0]**2+p[1]**2):
                inside = band[y+dy,x+dx]
                if inside.sum()<cfg["min_band"]:
                    continue
                reference = base[inside] - base[inside].mean()
                a = rgb[y[inside]+dy,x[inside]+dx,channel].astype(float)
                a -= a.mean()
                den = np.linalg.norm(reference)*np.linalg.norm(a)
                if den:
                    score = float(reference@a/den)
                    if best is None or score > best[0]+1e-7:
                        best = score,dx,dy
        for value,key in zip(best or (None,None,None),("correlation","dx","dy")):
            result[name+"_"+key] = value
    return result


def diagnose(cv, images, ids, spans, cfg, emit):
    opts, trans = cfg["breakdown"],cfg["transition"]
    hints = defaultdict(str)
    def hint(name,f,evidence):
        hints.setdefault(name,f"F{f}: {evidence}")
    for span in spans:
        plate = images[span["plate"]]
        prev_g = cv.cvtColor(images[span["start"]-1],cv.COLOR_RGB2GRAY) if span["start"]>ids[0] else None
        prev_hue = last_rings = None
        for f in (i for i in ids if span["start"]<=i<=span["end"]):
            rgb = images[f]
            g = cv.cvtColor(rgb,cv.COLOR_RGB2GRAY)
            diff = cv.absdiff(plate,rgb).max(2)
            cover = diff > cfg["curve"]["cover_thresh"]
            prior = g if prev_g is None else prev_g
            for name,params in (("threshold",cfg["shape"]["levels"]),("canny",opts["canny_levels"])):
                panels,rows = [],[]
                for p in params:
                    def make(img):
                        if name=="canny":
                            return cv.Canny(img,*p)
                        return (img < p).astype("B")*255
                    old,new = make(prior),make(g)
                    def outline(m):
                        return cv.morphologyEx(m,cv.MORPH_GRADIENT,np.ones((3,3),np.uint8)) if name=="threshold" else m
                    panels.append(preview(cv,np.stack([outline(old),outline(new),new//3],axis=2)))
                    rows.append(dict(level=str(p),fraction=float(new.mean()/255),
                                     changed=float((old!=new).mean())))
                emit(name,f,rows,np.hstack(panels))
            band = (g >= opts["band"][0]) & (g <= opts["band"][1])
            chroma_rows, chroma_panels = [], []
            for label, mask in (("covered",band & cover), ("revealed",band & ~cover)):
                offsets = chromatic(cv,rgb,mask,opts)
                chroma_rows.append(dict(mask=label,pixels=int(mask.sum()),**offsets))
                chroma_panels.append(preview(cv,np.where(mask[:,:,None],rgb,0)))
                shifts = [np.hypot(offsets[n+"_dx"],offsets[n+"_dy"]) for n in ("red","blue")
                          if (offsets[n+"_correlation"] or 0) > opts["shift_confidence"]]
                if shifts and max(shifts)>=opts["shift_hint"]:
                    for medium in ("glass","refraction"):
                        hint("3D layer candidate - "+medium,f,f"channel displacement {max(shifts):.1f}px in {label} luminance band")
            emit("chromatic",f,chroma_rows,np.hstack(chroma_panels))
            h,w = g.shape
            y,x = np.ogrid[:h,:w]
            rings = np.minimum(3,(4*np.hypot((x+.5-w/2)/(w/2),(y+.5-h/2)/(h/2))).astype(int))
            rates = [float(cover[rings==i].mean()) if (rings==i).any() else 0. for i in range(4)]
            changes = [now-before for now,before in zip(rates,last_rings or rates)]
            direction = ""
            if abs(changes[0]-changes[-1])>opts["ring_delta"]:
                lead = 0 if abs(changes[0])>=abs(changes[-1]) else -1
                direction = ("center-first" if lead==0 else "edge-first") + (
                    " reveal" if changes[lead]<0 else " cover")
                hint("radial wipe",f,f"{direction}; inner/outer coverage changes {changes[0]:+.2f}/{changes[-1]:+.2f}")
            emit("rings",f,[dict(ring=i,coverage=v,delta=changes[i],direction=direction) for i,v in enumerate(rates)],
                 preview(cv,(np.take(rates,rings)*255).astype("B")))
            last_rings = rates
            hsv = cv.cvtColor(rgb,cv.COLOR_RGB2HSV)
            sharp = cv.Laplacian(g,cv.CV_32F)
            histograms,materials,focus = [],[],[]
            for j in range(3):
                for i in range(3):
                    region = np.s_[j*h//3:(j+1)*h//3,i*w//3:(i+1)*w//3]
                    tile = hsv[region]
                    if not tile.size:
                        continue
                    sat = tile[:,:,1]>=opts["saturation"]
                    hist = np.histogram(tile[:,:,0][sat],bins=opts["hue_bins"],range=(0,180))[0]
                    histograms.append(hist/max(hist.sum(),1))
                    materials.append(dict(cell=j*3+i,coverage=float(cover[region].mean()),
                                          plate_delta=float(diff[region].mean()),luma=float(g[region].mean()),
                                          saturation=float(tile[:,:,1].mean())))
                    focus.append(dict(cell=j*3+i,laplacian_rms=float(np.sqrt((sharp[region]**2).mean()))))
            emit("material",f,materials,np.hstack([preview(cv,v) for v in (rgb,plate,diff)]))
            emit("sharpness",f,focus,preview(cv,np.clip(abs(sharp),0,255).astype("B")))
            magnitudes = [row["laplacian_rms"] for row in focus]
            if max(magnitudes)>opts["focus_ratio"]*max(1,min(magnitudes)):
                hint("3D layer candidate - DOF",f,f"regional Laplacian RMS range {min(magnitudes):.1f}..{max(magnitudes):.1f}")
            hist = np.array(histograms)
            bins = int((hist.max(0)>opts["bin_mass"]).sum())
            drift = float(abs(hist-prev_hue).sum(1).mean()/2) if prev_hue is not None else 0.
            hue_rows = [dict(cell=m["cell"],drift=drift,**{f"bin_{i}":float(v) for i,v in enumerate(row)})
                        for row,m in zip(hist,materials)]
            emit("hue",f,hue_rows,cv.resize((hist*255).astype("B"),(320,120),interpolation=cv.INTER_NEAREST))
            if bins>=opts["rainbow_bins"]:
                hint("rainbow or iridescent fill",f,f"{bins} occupied hue bins across grid")
                if drift>=opts["hue_drift"]:
                    hint("thin-film-like changing hue",f,f"regional hue histogram drift {drift:.2f}")
            elif bins <= 2 and np.ptp([m["luma"] for m in materials]) >= opts["gradient_span"] and max(magnitudes)<opts["volume_texture"]:
                hint("flat tonal gradient",f,f"{bins} saturated hue bins with smooth regional luminance variation")
            prev_hue = hist
            bright = float((g>=opts["flare_level"]).mean())
            if opts["flare_fraction"]<=bright<opts["flare_max"] and np.percentile(g,50)<opts["flare_background"]:
                hint("3D layer candidate - lens flare",f,f"{bright:.1%} highlight pixels on darker field")
            end = f+trans["k"]
            if end in ids and end<=span["end"]:
                after = cv.absdiff(images[end],plate).max(2)
                kernel = np.ones((trans["opening"],)*2,np.uint8)
                old,new = [cv.morphologyEx((d<=trans["hole_thresh"]).astype("B"),cv.MORPH_OPEN,kernel)
                           for d in (diff,after)]
                ink = (g<trans["ink_thresh"]).astype("B")
                score,scale,dx,dy = best_iou(cv,ink,new,trans)
                emit("transfer",f,[dict(end=end,iou=score,scale=scale,dx=dx,dy=dy)],
                     preview(cv,np.stack([ink,new,new*0],axis=2)*255))
                if score>=opts["transfer_iou"]:
                    hint("shape transfer",f,f"transformed ink/reveal IoU {score:.2f} at F{end}")
                fresh = (new>old)
                _,labels,boxes,_ = cv.connectedComponentsWithStats(new)
                touched = np.unique(labels[old>0])
                attached = fresh & np.isin(labels,touched[touched!=0])
                dist = cv.distanceTransform(1-old,cv.DIST_L2,5)[attached] if attached.any() else []
                seeds = len(np.setdiff1d(np.flatnonzero(boxes[1:,4]>=trans["seed_area"])+1,touched))
                speed = float(np.median(dist)/trans["k"]) if len(dist) else None
                recover = float((new[old>0]==0).mean()) if old.any() else None
                emit("morphology",f,[dict(end=end,speed_px_per_frame=speed,
                     p90_px_per_frame=float(np.percentile(dist,90)/trans["k"]) if len(dist) else None,
                     seeds=seeds,recover=recover)],
                     preview(cv,np.stack([old,new,fresh],axis=2).astype("B")*255))
                if speed:
                    for medium in ("water","waves"):
                        hint("3D layer candidate - "+medium,f,f"expanding reveal front {speed:.2f}px/frame")
                if seeds:
                    hint("3D layer candidate - splash",f,f"{seeds} detached reveal components")
                if recover and recover>opts["volume_recover"] and min(magnitudes)<opts["volume_texture"]:
                    hint("3D layer candidate - volume",f,f"re-cover {recover:.1%} with low regional texture")
            prev_g = g
    return hints

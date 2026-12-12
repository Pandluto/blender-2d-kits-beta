"""Native review coordinates and tolerated edge disagreement."""
from collections import deque
import numpy as np
from .frames import gray


def native_box(rect, shape, resolution):
    h,w = shape
    nw,nh = resolution
    x,y,bw,bh = rect
    x0,y0 = x*nw//w,y*nh//h
    return [x0,y0,((x+bw)*nw+w-1)//w-x0,((y+bh)*nh+h-1)//h-y0]


def bounds(boxes):
    left = min(b[0] for b in boxes)
    top = min(b[1] for b in boxes)
    return [left,top,max(b[0]+b[2] for b in boxes)-left,max(b[1]+b[3] for b in boxes)-top]


def overlap(a,b):
    w = max(0,min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]))
    h = max(0,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))
    inter = w*h
    return inter/max(1,a[2]*a[3]+b[2]*b[3]-inter)


def edge_comparison(cv,a,b):
    """Tile support counts both sides. Dilate before tiling to tolerate cross-border shifts."""
    edges = [cv.Canny(cv.GaussianBlur(gray(im,cv),(0,0),2),40,110) for im in (a,b)]
    kernel = np.ones((9,9),np.uint8)
    misses = [cv.bitwise_and(edge,cv.bitwise_not(cv.dilate(other,kernel)))
              for edge,other in (edges,edges[::-1])]
    h,w = a.shape[:2]
    tiles = []
    for y in range(0,h,256):
        for x in range(0,w,256):
            roi = np.s_[y:y+256,x:x+256]
            support = sum(cv.countNonZero(e[roi]) for e in edges)
            if support<200:
                continue
            missed = sum(cv.countNonZero(m[roi]) for m in misses)
            error = missed/support
            box = [x,y,min(256,w-x),min(256,h-y)]
            tiles.append(dict(bbox=box,rect=box,tile=f"edge_{x}_{y}",miss=missed,edge_pixels=support,
                              disagreement=error,score=error*float(np.sqrt(support))))
    return edges,tiles


def edge_groups(tiles,limit):
    by_xy = {tuple(t["bbox"][:2]):t for t in tiles if t["disagreement"]>limit}
    for tile in tiles:
        key = tuple(tile["bbox"][:2])
        if key not in by_xy:
            continue
        group = []
        queue = deque([by_xy.pop(key)])
        while queue:
            here = queue.popleft()
            group.append(here)
            x,y = here["bbox"][:2]
            for neighbor in ((x-256,y),(x+256,y),(x,y-256),(x,y+256)):
                if neighbor in by_xy:
                    queue.append(by_xy.pop(neighbor))
        yield group


def mask_box(mask,shape,resolution):
    xs = np.flatnonzero(mask.any(axis=0))
    if xs.size:
        ys = np.flatnonzero(mask.any(axis=1))
        return native_box([int(xs[0]),int(ys[0]),int(xs[-1]-xs[0]+1),int(ys[-1]-ys[0]+1)],shape,resolution)

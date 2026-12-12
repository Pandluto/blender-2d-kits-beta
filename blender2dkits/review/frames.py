from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
import numpy as np
from .. import check
from .png_alpha import apply_key


class CachedFrames(Mapping):
    """Frame mapping with bounded decoded-image storage."""
    def __init__(self, ids, reader, capacity):
        self.ids = dict.fromkeys(ids)
        self.read = lru_cache(maxsize=capacity)(reader)

    def __getitem__(self, frame):
        if frame not in self.ids:
            raise KeyError(frame)
        return self.read(frame)

    def __len__(self):
        return len(self.ids)

    def __iter__(self):
        return iter(self.ids)


def numbers(frames):
    if isinstance(frames, str):
        result = []
        for group in frames.split(","):
            ends = [int(x) for x in group.split("-")]
            if len(ends) > 2 or ends[-1] < ends[0]:
                raise ValueError("Expected a frame number or inclusive range")
            result.extend(range(ends[0], ends[-1] + 1))
    else:
        result = list(frames)
    if not result or sorted(set(result)) != result:
        raise ValueError("Expected increasing unique frame numbers")
    return result


def load_rgba(root, pattern, frame, crop, cv):
    path = Path(root) / pattern.format(frame=frame)
    if cv is None:
        img = check._read_png_pure(path, alpha=True).astype(np.uint8)
        apply_key(path.read_bytes(),img)
    else:
        encoded = np.fromfile(path, np.uint8)
        bgr = cv.imdecode(encoded, cv.IMREAD_UNCHANGED)
        if bgr is None:
            raise ValueError(f"Unreadable image: {path}")
        native_gray = bgr if bgr.ndim==2 else None
        if bgr.dtype == np.uint16:
            bgr = ((bgr.astype(np.uint32)+128)//257).astype(np.uint8)
        conversion = cv.COLOR_GRAY2RGBA if bgr.ndim==2 else (
            cv.COLOR_BGRA2RGBA if bgr.shape[2]==4 else cv.COLOR_BGR2RGBA)
        img = cv.cvtColor(bgr, conversion)
        if native_gray is not None:
            apply_key(encoded.tobytes(),img,native_gray)
    if crop is not None:
        x, y, w, h = crop
        if min(x, y) < 0 or min(w, h) < 1 or y + h > img.shape[0] or x + w > img.shape[1]:
            raise ValueError(f"Crop {crop} outside {path}")
        img = img[y:y + h, x:x + w]
    return np.ascontiguousarray(img)


def composite(rgba, background):
    alpha = rgba[...,3:4].astype(np.uint16)
    return ((rgba[...,:3].astype(np.uint16)*alpha +
             np.asarray(background,np.uint16)*(255-alpha)+127)//255).astype(np.uint8)


def load(root, pattern, frame, crop, cv, background=(128,128,128)):
    return composite(load_rgba(root,pattern,frame,crop,cv), background)


def gray(rgb, cv):
    if cv is not None:
        return cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    return np.rint(rgb @ [.299, .587, .114]).astype(np.uint8)


def tile_statistics(a,b):
    rows,total = [],0
    h,w,channels = a.shape
    # Reduce a band at a time. Integer sums are exact, even at the partial
    # right/bottom edges, and peak temporary storage is independent of height.
    starts = np.arange(0,w,256)
    widths = np.minimum(256,w-starts)
    for y in range(0,h,256):
        delta = np.abs(a[y:y+256].astype(np.int16)-b[y:y+256])
        totals = np.add.reduceat(delta.sum(axis=0).sum(axis=1),starts)
        peaks = np.maximum.reduceat(delta.max(axis=0).max(axis=1),starts)
        total += int(totals.sum())
        means = totals/(widths*delta.shape[0]*channels)
        for x,mae,peak in zip(starts,means,peaks):
            rows.append(dict(x=int(x),y=y,mae=float(mae),peak=int(peak)))
    return rows,total/a.size


def align(image, shape, cv):
    h, w = shape
    # Pixel-center bilinear sampling, in strips to bound temporary storage.
    ih, iw = image.shape[:2]
    def axis(src,dest):
        coord = np.clip((np.arange(dest)+.5)*src/dest-.5,0,src-1)
        left = coord.astype(int)
        return left,np.minimum(left+1,src-1),coord-left
    x,x1,wx = axis(iw,w)
    y,y1,wy = axis(ih,h)
    wx = wx[None,:,None]
    result = np.empty((h,w,image.shape[2]),np.uint8)
    for start in range(0,h,64):
        s = slice(start,start+64)
        def line(yy):
            return image[yy[:,None],x]*(1-wx) + image[yy[:,None],x1]*wx
        t = wy[s,None,None]
        result[s] = np.rint((1-t)*line(y[s])+t*line(y1[s]))
    return result

"""Recover PNG color-key transparency for decoders returning grayscale or RGB."""
import struct
import zlib
import numpy as np


def _exact16(data, width, height, key):
    """Compare unrounded 16-bit samples. Adjacent codes can map to the same uint8."""
    stride = 2*len(key)
    previous = bytearray(width*stride)
    raw = memoryview(zlib.decompress(b"".join(data)))
    result = np.empty((height,width),bool)
    for y in range(height):
        start = y*(1+len(previous))
        kind = raw[start]
        row = bytearray(raw[start+1:start+1+len(previous)])
        for i in range(len(row)) if kind else ():
            a = row[i-stride] if i>=stride else 0
            b = previous[i]
            c = previous[i-stride] if i>=stride else 0
            if kind==1:
                prediction = a
            elif kind==2:
                prediction = b
            elif kind==3:
                prediction = (a+b)//2
            else:
                p = a+b-c
                prediction = min((a,b,c),key=lambda v:abs(p-v))
            row[i] = (row[i]+prediction)&255
        samples = np.frombuffer(row,dtype=">u2").reshape(width,-1)
        result[y] = (samples==key).all(axis=1)
        previous = row
    return result


def apply_key(raw, rgba, native_gray=None):
    if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[25] not in (0,2):
        return
    depth = raw[24]
    offset = 8
    key = None
    data = []
    while offset+12<=len(raw):
        size = struct.unpack_from(">I",raw,offset)[0]
        kind = raw[offset+4:offset+8]
        if kind==b"tRNS":
            key = np.frombuffer(raw[offset+8:offset+8+size],dtype=">u2").astype(int)
        if kind==b"IDAT":
            if key is None:
                return
            if depth==16 and native_gray is None:
                data.append(raw[offset+8:offset+8+size])
        offset += size+12
    if key is None:
        return
    if depth==16 and native_gray is not None:
        match = native_gray==key[0]
    elif depth==16:
        h,w = rgba.shape[:2]
        match = _exact16(data,w,h,key)
    else:
        codes = np.rint(key*255/((1<<depth)-1)).astype(np.uint8)
        match = (rgba[:,:,:len(key)]==codes).all(2)
    rgba[:,:,3] = np.where(match,0,255)

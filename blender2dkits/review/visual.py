import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
import numpy as np
from .. import check
from .frames import align
from ._cv import pillow

PREVIEW_BYTES = 2_000_000


def jpeg(ctx, path, rgb, shrink=True):
    """Encode a chat-sized preview using the available image backend."""
    image = pillow() if ctx.cv is None else None
    while True:
        if ctx.cv is not None:
            ok, data = ctx.cv.imencode(".jpg", rgb[:, :, ::-1], [ctx.cv.IMWRITE_JPEG_QUALITY, 90])
            if not ok:
                raise OSError(f"Cannot encode {path}")
            data.tofile(path)
        elif image is not None:
            image.fromarray(rgb).save(path, quality=90)
        elif "bpy" in sys.modules or find_spec("bpy") is not None:
            # Blender ships a JPEG encoder even in a numpy-only installation.
            import bpy
            source = path.with_suffix(".tmp.png")
            check.write_png(source, rgb)
            loaded = bpy.data.images.load(str(source), check_existing=False)
            try:
                loaded.pixels[0]  # Decode the PNG before changing its backing path.
                loaded.file_format = "JPEG"
                loaded.filepath_raw = str(path)
                loaded.save()
            finally:
                bpy.data.images.remove(loaded)
                source.unlink()
        elif check.find_ffmpeg():
            h, w = rgb.shape[:2]
            subprocess.run([check.find_ffmpeg(), "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "pipe:0", "-frames:v", "1",
                            "-q:v", "3", str(path)], input=rgb.tobytes(), check=True)
        else:
            path = path.with_suffix(".png")
            check.write_png(path, rgb)
            ctx.skipped["JPEG"] = "No JPEG encoder; PNG previews written"
        if not shrink or path.stat().st_size <= PREVIEW_BYTES:
            return path
        rgb = thumbnail(rgb, max(1, int(max(rgb.shape[:2]) * .8)), ctx.cv)


def sheet(ctx, path, writer, *args, shrink=True, **kwargs):
    source = path.with_suffix(".tmp.png")
    writer(*args, source, **kwargs)
    if ctx.cv is not None:
        rgb = ctx.cv.imdecode(np.fromfile(source, np.uint8), ctx.cv.IMREAD_COLOR)[:, :, ::-1]
    else:
        rgb = check._read_png_pure(source, alpha=False).astype(np.uint8)
    source.unlink()
    return jpeg(ctx, path, rgb, shrink=shrink)


def cap_pngs(ctx):
    """Keep full-resolution measurements; resize only oversized rendered previews."""
    for path in ctx.out.rglob("*.png"):
        if path.stat().st_size <= PREVIEW_BYTES:
            continue
        image = (ctx.cv.imdecode(np.fromfile(path,np.uint8),ctx.cv.IMREAD_COLOR)[:,:,::-1] if ctx.cv is not None
                 else check._read_png_pure(path, alpha=False).astype(np.uint8))
        while path.stat().st_size > PREVIEW_BYTES:
            image = thumbnail(image, max(1, int(max(image.shape[:2]) * .8)), ctx.cv)
            check.write_png(path, image)


def thumbnail(img, width, cv):
    h, w = img.shape[:2]
    scale = min(1, width / max(h, w))
    return align(img, (max(1, round(h * scale)), max(1, round(w * scale))), cv)


def flicker(ctx, images, path, width=960):
    frames = []
    for rgb, label in zip(images, ("REF", "PROTO")):
        tile = thumbnail(rgb, width, ctx.cv).copy()
        tile[:21, :76] = 0
        check._draw_text(tile, 3, 3, label, (255, 255, 255), 2)
        frames.append(tile)
    image = pillow()
    if image is not None:
        a, b = map(image.fromarray, frames)
        a.save(path, save_all=True, append_images=[b], duration=500, loop=0, disposal=2)
    elif check.find_ffmpeg():
        h, w = frames[0].shape[:2]
        subprocess.run([check.find_ffmpeg(), "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", f"{w}x{h}", "-r", "2", "-i", "pipe:0", "-loop", "0", str(path)],
                       input=np.stack(frames).tobytes(), check=True)
    else:
        ctx.skipped["GIF"] = "Pillow and ffmpeg missing"
    if path.exists() and path.stat().st_size > PREVIEW_BYTES:
        flicker(ctx, images, path, max(1, int(width * .8)))


def write_heatmap(a, b, path):
    # The inputs have 256 possible channel differences. Reuse the public heat
    # ramp once, then apply its exact colors without 4K float64 RGB buffers.
    ramp = np.arange(256,dtype=np.uint8).reshape(1,256,1).repeat(3,axis=2)
    colors = np.rint(check.heatmap(ramp,np.zeros_like(ramp))[0]).astype(np.uint8)
    image = np.empty_like(a)
    for y in range(0,a.shape[0],64):
        strip = slice(y,y+64)
        delta = np.abs(a[strip].astype(np.int16)-b[strip])
        difference = np.maximum(np.maximum(delta[:,:,0],delta[:,:,1]),delta[:,:,2])
        image[strip] = colors[difference]
    check.write_png(path,image)


def key_preview(ctx,f,i,gif,info):
    out = ctx.out
    a,b = ctx.native_pair(f)
    x,y,w,h = info["crop"]
    area = np.s_[y:y+h,x:x+w]
    check.write_png(out/"blind"/f"crop_{i:02d}.png",np.hstack([a[area],b[area]]))
    images = ctx.ref[f], ctx.proto[f]
    write_heatmap(*images, out / "diff" / f"F{f:04d}.png")
    if gif:
        flicker(ctx, images, out / "flicker" / f"F{f:04d}.gif")
    if ctx.cv is not None:
        overlays = []
        for rgb in images:
            tile = rgb.copy()
            tile[ctx.cv.Canny(ctx.cv.cvtColor(rgb,ctx.cv.COLOR_RGB2GRAY), *ctx.config["edge"]["canny"]) > 0] = (255, 0, 0)
            overlays.append(thumbnail(tile, 960, ctx.cv))
        jpeg(ctx, out / f"edges_F{f:04d}.jpg", np.hstack(overlays))
    pair = tuple(thumbnail(s[f],640,ctx.cv) for s in (ctx.ref,ctx.proto))
    path = sheet(ctx, out / "blind" / f"pair_{i:02d}.jpg", check.compare_sheet, [pair],
                 labels=[f"{i:02d}"], names=("A", "B"), show_mae=False)
    np.save(out/f"thumb_{i}.npy",np.stack(pair),allow_pickle=False)
    return info,path.name


def contact_pages(ctx, visit=None):
    out = ctx.out
    def thumbs(f,size):
        if visit is not None:
            visit(f)
        return tuple(thumbnail(s[f],size,ctx.cv) for s in (ctx.ref,ctx.proto))
    for offset in range(0, len(ctx.ids), 16):
        page = ctx.ids[offset:offset + 16]
        filename = "contact_sheet.jpg" if offset == 0 else f"contact_sheet_{offset // 16 + 1:02d}.jpg"
        sheet(ctx, out / filename, check.contact_sheet, [np.hstack(thumbs(f,320)) for f in page],
              frames=page, tile_w=640, cols=2)


def visual(ctx, gif, previews=None):
    out = ctx.out
    for name in ("blind","diff","charts",*(["flicker"] if gif else [])):
        (out/name).mkdir(parents=True,exist_ok=True)
    ids = list(ctx.keyframes)
    if previews is None:
        previews = {f:key_preview(ctx,f,i,gif,ctx.native_previews[f]) for i,f in enumerate(ids,1)}
        contact_pages(ctx)
    ctx.preview_info = {f:previews[f][0] for f in ids}
    for offset in range(0,len(ids),4):
        page = ids[offset:offset+4]
        pairs = []
        for i in range(offset+1,offset+1+len(page)):
            scratch = out/f"thumb_{i}.npy"
            pairs.append(np.load(scratch,allow_pickle=False))
            scratch.unlink()
        ph,pw = pairs[0][0].shape[:2]
        width = max(1,min(640,round(640*pw/ph)))
        filename = "keyframes_sheet.jpg" if offset==0 else f"keyframes_sheet_{offset//4+1:02d}.jpg"
        while True:
            labels = []
            for f in page:
                info = ctx.preview_info[f]
                info["preview_scale"] = width/info["native_width"]
                value = "copied_reference" if info["native_mae"] is None else f"MAE {info['native_mae']:.2f}"
                labels.append(f"F{f:04d} {value} SCALE {info['preview_scale']:.3f}X")
            path = sheet(ctx,out/filename,check.compare_sheet,pairs,labels=labels,tile_w=width,
                         show_mae=False,shrink=False)
            if path.stat().st_size<=PREVIEW_BYTES or width==1:
                break
            width = max(1,int(.8*width))
    reasons = [f"F{f:04d} {', '.join(r)}" for f, r in ctx.keyframes.items()]
    (out / "keyframes.txt").write_text("\n".join(reasons) + "\n", encoding="utf-8")


def blind_packet(ctx,ids,packet):
    folder = ctx.out/"blind"/"pairs"
    folder.mkdir(parents=True,exist_ok=True)
    pairs,links = {},[]
    for i,f in enumerate(ids,1):
        a,b = ctx.native_pair(f)
        pair = np.vstack([thumbnail(v,1920,ctx.cv) for v in (a,b)])
        path = jpeg(ctx,folder/f"pair_{i:02d}.jpg",pair)
        pairs[str(f)] = "blind/pairs/"+path.name
        links.append(f"![Pair {i}, A above B](pairs/{path.name})")
    template = Path(__file__).parent/"prompts"/f"blind_review.{ctx.config['lang']}.md"
    prompt = template.read_text(encoding="utf8").replace("{images}","\n\n".join(links))
    (folder.parent/"PROMPT.md").write_text(prompt+f"\nPacket ID: `{packet}`\n",encoding="utf8")
    return pairs


def distribution_image(ctx, f, a, b):
    cv = ctx.cv
    canvas = np.zeros((175, 480, 3), np.uint8)
    for side, values in enumerate((a, b)):
        cv.putText(canvas, ("REFERENCE", "PROTOTYPE")[side], (side * 240 + 5, 18), 0, .5, (255, 255, 255), 1)
        for i, v in enumerate(values):
            x, y = side * 240 + i % 3 * 80, 25 + i // 3 * 50
            canvas[y:y + 48, x:x + 78] = [30, int(45 + v * 120), int(70 + v * 140)]
            cv.putText(canvas, f"{100 * v:.1f}%", (x + 4, y + 29), 0, .48, (255, 255, 255), 1)
    check.write_png(ctx.out / f"distribution_F{f:04d}.png", canvas)


def palette_panel(cv, f, palettes, scores):
    n = len(scores)
    cell = 100
    canvas = np.full((142, 112 + cell * n, 3), 32, np.uint8)
    cv.putText(canvas, f"F{f:04d}", (4, 18), 0, .5, (255, 255, 255), 1)
    for side, palette in enumerate(palettes):
        y = 25 + side * 48
        cv.putText(canvas, ("REFERENCE", "PROTOTYPE")[side], (4, y + 16), 0, .48, (255, 255, 255), 1)
        for i, (lab, weight) in enumerate(palette):
            rgb = cv.cvtColor(lab.reshape(1, 1, 3), cv.COLOR_Lab2RGB)[0, 0]
            x = 110 + cell * i
            canvas[y:y + 24, x:x + cell - 3] = np.rint(rgb * 255)
            cv.putText(canvas, f"{weight:.1%}", (x, y + 41), 0, .42, (255, 255, 255), 1)
            if side:
                cv.putText(canvas, f"dE00 {scores[i]:.2f}", (x, 135), 0, .42, (255, 255, 255), 1)
    return canvas

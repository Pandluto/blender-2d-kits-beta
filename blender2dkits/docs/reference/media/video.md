# blender2dkits.video

A movie file as an ordinary core layer: z order, opacity, blend, blur, masks, groups, `fx`, `anim` moves, `core.matte` (as source or
target), `readback`, save + reopen all work as for an image layer.

```python
from blender2dkits import core, video
sc = core.new_scene('demo', 1, 90, 1920, 1080)                    # build the scene range first
v = video.video_layer('clip', 'media/clip.mp4', (0, 0, 1920, 1080), z=1, start=10, fps_mode='time')
core.render(sc, range(1, 91), 'out')
video.save('demo.blend')                                          # relative movie paths (core.save leaves them absolute)
```

## How it works
A plane with an Image Texture whose image has `source = 'MOVIE'` (Blender's bundled FFmpeg decodes it). Which source frame shows on which
scene frame is computed in Python (`timeline`) and written as **constant keys** of `image_user.frame_offset`, plus a keyed `Show`
(0/1) multiplied into the alpha for hidden frames - the same scheme as `sequence`, so any order (loop, pingpong, speed, negative offset)
is random access and deterministic. The image is read as Non-Color / channel-packed, like `core.image_layer`: the material emits the
decoded code values unchanged. Source frames are numbered from 0.

## API
`video_layer(name, path, rect=None, z=1, *, start=1, offset=0, hold='last', fps_mode='frames', speed=1.0, source_fps=None, opacity=1.0,
blend='normal', blur=None, soft=None, effects=None, fit='stretch', alpha=False, frame_range=None, extension='CLIP',
interpolation='Linear', collection=None)` -> `core.Layer` with `.video` (`SeqSource`: `.color .alpha .luma .channel(..)`;
`.video.info['index']` is the keyed `{scene frame: source frame | None}` table).

| parameter | meaning |
|---|---|
| `rect` | `(x, y, w, h)` px top-left origin; None = the movie's size at (0, 0) |
| `fit` | `'stretch'` (or `'fill'`, the CSS `object-fit` name, same thing; `video.FIT_ALIASES`) fills the rect; `'contain'` whole picture centred, aspect kept (plane shrinks to it); `'cover'` rect filled, aspect kept, overflow cropped |
| `start` | scene frame on which source frame 0 appears; nothing before |
| `offset` | source frames skipped (+) or delayed (-) (index < 0 is hidden) |
| `hold` | after the last source frame: `'last'`, `'loop'`, `'hide'`, `'pingpong'` (0 1 2 3 2 1 0 1 ..., endpoints not repeated) - same meaning as `sequence` |
| `fps_mode` | `'frames'`: one source frame per scene frame, the movie's rate ignored (a 24 fps clip in a 30 fps scene plays 1.25x fast). `'time'`: real time, `index = floor((f - start) / scene_fps * speed * source_fps + 1e-6) + offset`; 24 in 30 shows `0 0 1 2 3 4 4 5 6 ...`; source fps is read from the file (`source_fps=` overrides) |
| `speed` | > 0; `'frames'`: `index = floor((f - start) * speed) + offset` (0.5 = every frame twice); `'time'`: playback rate multiplier |
| `alpha` | True uses the movie's alpha (straight); False ignores it |

Also: `video_source(m, path, ...)` (sockets for a custom material), `video_info(path)` -> `{frames, width, height, fps}` (read by Blender's
own decoder, so the count is what the layer sees), `timeline(n_frames, frames_range, start, offset, hold, fps_mode, speed, scene_fps,
source_fps)`, `relativize(blend_path)` / `save(path)` (make MOVIE paths relative, then `core.save`).
Readback: `kind = 'video'`, `source` = the call parameters (path, rect, fit, start, offset, hold, fps_mode, speed, source_fps, frames, alpha).
Note: the keyed `frame_offset` / `Show` nodes appear in `readback`'s `keys` (only `kind == 'sequence'` hides them).

## Measured (tests/video, Blender 5.3.0, ffmpeg-made 320x180 / 24 fps / 48-frame clip, 30 fps scene)
- Timing, 60 scene frames each, every frame identified by its flat colour: start, offset, hold last / loop / hide / pingpong, speed 0.5,
  `fps_mode='time'` (24 in 30 and speed 2): all frames show the expected source frame.
- Colour vs the ORIGINAL RGB values: RGB-in-H.264 error 0; yuv420p tagged bt709 (made with the bt709 matrix) max 2 codes; yuv420p untagged
  (bt601) max 2 codes. Full-frame compare (markers, orientation) max 0.
- Under a rect mask: exact. As a luma matte of a red layer: <= 0.41 vs numpy. contain / cover geometry checked. Opacity 0.5: 0.5 code.
- Save with `video.save` + reopen in a fresh Blender: frames 1, 4, 9 pixel identical, paths relative.
- Alpha: ProRes 4444 `.mov` (yuva444p10le) decodes with alpha; straight alpha composites over a background within 0.3 code (half
  alpha band). `alpha_mode='STRAIGHT'` was measured WRONG (colour comes out brightened), so the layer always uses channel-packed.
- Speed: about 30-40 ms per frame for the small test scenes; 1080p about 85 ms/frame (`docs/notes/audio_video.md`).

## Untested / limits
- VP9 / WebM alpha (Blender's decoder may ignore it), 10-bit sources, variable frame rate (fps = what Blender reports), long-GOP files,
  Mac. Colour matrices other than the two above, full-range YUV.
- The movie's own sound is ignored: extract it and use `audio.attach`.
- Timing is baked for `frame_range`; change `start` / `offset` by rebuilding the layer. Use `video.save` to get relative movie paths.
- A scene range much longer than the movie with `fps_mode='time'` writes about one key per frame.

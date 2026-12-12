> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Framing a move between two details

For the complete shot breakdown and the machine-readable external pack see
[editorial motion study](../../studies/all-these-nights.md) and [technique planning](../authoring/techniques.md).

Use `framing.focus_keys` to move the eye across a flat artwork plane. Specify the subject and where it should land in the frame at each beat. The planner fits the subject, widens the view during travel, then closes in on the next subject. It returns ordinary camera keys for [anim.parallax](anim.md).

```python
from blender2dkits import anim, framing

# atlas is a core.Group containing the artwork, including both subjects.
cues = [
    dict(frame=1,  rect=(0, 0, 400, 232), slot=(70, 60, 560, 325)),
    dict(frame=19, rect=(0, 0, 400, 232), slot=(70, 60, 560, 325)),
    dict(frame=103, rect=(1360, -126, 400, 232), slot=(138, 45, 560, 325)),
]
keys = framing.focus_keys((768, 432), cues, pullback=1.55)
anim.parallax([(atlas, 1)], keys)
```

Each `rect` is a rest-pose artwork box in top-left-origin pixels. Each screen `slot` uses the same `(x, y, width, height)` convention and defaults to the entire canvas. The subject is centred in the slot and scaled uniformly until one pair of edges touches. A slot can leave intentional space for the next word or for an overlay. Supply the render canvas dimensions and use the default parallax centre. Screen overlays can stay outside the moving group.

Cue frames are strictly increasing integers. Duplicate a pose at a later frame to hold it. Each move starts and settles with zero velocity and acceleration on the analytic path. The Blender rig linearly interpolates the returned keys. The pixel tolerance applies at integer frames on the visible factor-1 plane. Subframes, other parallax depths, occlusion, text legibility and the content between boxes need their own visual checks.

## Path and editability

The view travels along a geodesic in upper half-space, using artwork-space centre coordinates scaled by twice `pullback` and the visible artwork width as height. With equal endpoint widths `w` and centre separation `L`, midpoint width is `hypot(w, pullback * L)`. For a zoom in place the midpoint zoom is the geometric mean. The clock uses `6t⁵ − 15t⁴ + 10t³`. This combines a pan/zoom metric with an explicit reading hold and a specified arrival frame. [Van Wijk and Nuij, *Smooth and efficient zooming and panning*](https://research.tue.nl/en/publications/smooth-and-efficient-zooming-and-panning/)

Increase `pullback` to show more surrounding artwork between cues. With equal endpoint zooms, zero gives a straight pan with the same clock. Increasing `tolerance_px` can reduce key count. The planner checks all integer frames between candidate keys, splits the interval at the largest screen error, and retains every authored cue. For a uniform scale plus translation, the maximum displacement over the exact visible rectangle occurs at a corner. Zero tolerance keeps every sample on moving intervals. Long moves cost memory proportional to their frame count.

## Edit a measured screen-space path

A word can keep moving after the camera settles. Track its screen rectangle through
one visible interval and reduce the measurements to editable linear transform keys.
Supply integer frame numbers (irregular sampling is supported) and top-left pixel
bounds. The first and last sample are always retained.

```python
samples = [(10, 350, 90, 80, 24), (12, 326, 90, 80, 24), (15, 290, 90, 80, 24)]
keys = framing.simplify_box_keys(samples, tolerance_px=.35)
# [(10, 350, 90, 80, 24), (15, 290, 90, 80, 24)]
```

For a master with bounds anchored at its top left, key its position to `(x, y)` and
its two scale channels to `(width / master_width, height / master_height)`, using
linear interpolation. Split at a cut, a visibility gap, or a required beat.
At every sample the maximum displacement over the axis-aligned box occurs at one
of its four corners. The reducer checks that distance in screen pixels.
The bound applies to the measured translation and scale. A changing silhouette,
rotation or perspective requires its own representation.

An image-free fixture records 702 measured poses from 62 outlined elements of
[-Ethfe-'s *All These Nights*](https://www.bilibili.com/video/BV18ZtHzwEFz/).
Each of its 65 visible intervals starts at relative frame and position zero.
Run `python tests/framing/measure_tracks.py` in ordinary Python to interpolate
the retained keys and check all four corners against every input sample.

| Corner budget | Retained poses | Worst measured corner error |
| ---: | ---: | ---: |
| 0 px | 312 | 0 px |
| 0.35 px | 304 | 0.333333 px |
| 1 px | 229 | 1 px |
| 2 px | 210 | 2 px |

Distances of the three quotation lines from their final horizontal positions · GitHub preview

Each curve begins when its whole word outline becomes visible. From F76 to F79
the lines travel 38, 70 and 134 px. Open circles mark retained transform poses.
Generate the figure with `python tests/framing/measure_tracks.py --plot docs/reading-paths.png`
in a Python environment with Matplotlib.

The local full-length vector rotoscoping study used Blender 5.3 EEVEE and the
public 1920 × 1080, 30 fps reference. Across 497 decoded H.264 frames its mean
luma SSIM was 0.9889, edge F1 was 0.9825 and change-mask F1 was 0.9718
(496 adjacent pairs). These measure the complete reconstruction, including
time-sampled outlines, the continuous sky and calibrated inks. The box-key
experiment above isolates the transform reducer's contribution. The end title's
mean change-mask F1 was 0.8473.

The framewise scores use zero-based
presentation order and native resolution. Luma SSIM uses an 11 px Gaussian
window with sigma 1.5 and 8-bit constants. L2 Canny thresholds are 55 and 130.
A changed pixel has mean absolute channel difference above 18 from the previous
frame in the same stream. Both F1 measures allow a 2 px elliptical dilation
in each direction. Two empty masks score one, a single empty mask scores zero.
`rgb_mae` is the mean absolute channel difference in 8-bit code values.

Run `python tests/framing/score_clip.py /path/to/reference /path/to/render.mp4 /tmp/scores.csv`
with NumPy and OpenCV. Supply consecutively numbered native PNGs starting at
`F0000.png`. The script checks dimensions and length and reports SHA-256 values.
For the recorded study the movie digest is
`3804c68cbf2b6d1126d187b5b3731af91811692e462a0ee486388848e373b50b`.
The SHA-256 of the concatenated binary PNG digests in frame order is
`237de2b4a993faae2fed10e6f41c3cd2e50d463c47e8dcc4cf186cf9f644e020`.

## Reproduce the comparison

From a checkout installed as described in [installation](../../install.md), run these commands with Blender 5.3. The measurement script uses Pillow and NumPy in the host Python. Set `FRAMING_FONT` to a font path to select the specimen typeface (the recorded run uses Barlow SemiBold).

```sh
python tools/run.py tests/framing/run.py
python tools/run.py tests/framing/experiment.py -- /path/to/out
blender -b /path/to/out/direct/direct.blend -a
blender -b /path/to/out/flight/flight.blend -a
python tests/framing/measure.py /path/to/out
```

The two original eclipse cards, placements, cue frames, timing function and render settings match. Only `pullback` changes, from 0 to 1.55. The script checks exact image equality at the four cues. For each rendered frame it counts pixels within two RGB code values of each card's ink. A card qualifies as visible when that ink occupies at least 0.5% of the full frame. This measures continuity of the two subjects in this shot. Small type can still be unreadable while its card qualifies.

Matched direct pan and focus flight across the eclipse atlas · GitHub preview

Recorded with Blender 5.3.0 EEVEE, 768 × 432, 60 fps, 121 PNGs per variant. The preview samples those renders at 20 fps.

| Measurement | Direct pan | Focus flight |
| --- | ---: | ---: |
| Frames with neither card visible | 15 | 0 |
| Frames with both cards visible | 0 | 13 |
| Screen area in each card's ink at frame 61 | 0%, 0% | 3.42%, 3.42% |
| Peak frame-to-frame travel of the artwork under the screen centre | 41.03 px | 22.41 px |

At frame 61 each card clears the nearest frame edge by 64 px. The centre-travel metric in each build's `motion.json` maps the artwork point under screen centre through the next evaluated Blender transform. Zoom changes motion elsewhere in the frame. For this shot the centre metric improves at the cost of smaller lettering in transit. A shorter move between adjacent captions may need little or no pullback.

## Let the camera settle while the next line forms

At about 2.0–2.3 seconds in -Ethfe-'s *All These Nights*, the orange stroke and the incoming three-line quote have different timing. On a 384 px analysis image the stroke travels 51 px to the left in the first four frames of the 30 fps version, then just 2 px in the next four. More of the right-hand lettering appears during both intervals. This observation suggests two independent controls for an original shot. [Reference video](https://www.bilibili.com/video/BV18ZtHzwEFz/)

In the example below both pages use identical camera keys. The camera arrives on frame 19 and holds. On the right version, a rectangle mask attached to each line opens in its rest coordinates. The three masks begin on frames 13, 20 and 27. The delay, reveal duration and reading hold can all be edited separately.

Camera alone and camera with independent line reveals · GitHub preview

```python
# obj is one native text layer. x and y are its baseline position in artwork px.
gate = mask.add_mask(obj, 'rect', rect=(x - 3, y - 66, 1, 82), follow=True)
gate.key('W', 0, first, curve='ease-out')
gate.key('W', 200, first + 11)
```

The mask dimensions above fit this specimen. For other typefaces and sizes, choose bounds that contain the full line, including descenders. To reproduce with your own two font paths:

```sh
python tools/run.py tests/framing/reading.py -- /path/to/out /path/to/serif.ttf /path/to/sans.ttf
blender -b /path/to/out/camera/camera.blend -a
blender -b /path/to/out/reading/reading.blend -a
python tests/framing/measure_reading.py /path/to/out
```

Measured with DejaVu Serif and Barlow SemiBold at 60 fps. In the camera-only render the three lines reached 95% of their final dark-pixel counts on frames 10, 10 and 12. With the local reveals they reached it on frames 18, 23 and 32. Both endpoints match pixel for pixel, as does the entire area up to the column rule in all 65 frames. This checks which part of the image the second timing control affects.

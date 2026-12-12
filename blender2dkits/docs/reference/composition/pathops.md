# blender2dkits.pathops

After Effects shape-layer **path operators** as plain functions: SVG path data in, new SVG path data out. Give the result to
`shape.path_layer`. Pixel space, y down.

```python
from blender2dkits import core, shape, pathops
d = 'M100 100 H300 V200 H100 Z'
shape.path_layer('grown', pathops.offset_path(d, 12, join='round'), fill='#fc0', z=2)     # Offset Paths
shape.path_layer('soft', pathops.round_corners(d, 30), fill='#0cf', z=3)                   # Round Corners
shape.path_layer('zz', pathops.zig_zag('M100 300 H500', 8, 10), stroke='#fff', z=4)       # Zig Zag
pathops.wiggle_path_frames('wig', d, (1, 60), size=6, detail=4, wiggles_per_second=2,    # Wiggle Paths, animated
                           fill='#f0c', z=5)
circle = 'M250 150 A50 50 0 1 1 150 150 A50 50 0 1 1 250 150 Z'
pathops.morph_path_frames('mo', [(1, d), (30, circle)], curve='ease-in-out', fill='#fff', z=6)  # path keyframes
shape.path_layer('star', pathops.pucker_bloat(d, -40), fill='#fff', z=7)                     # Pucker & Bloat
shape.path_layer('swirl', pathops.twist_path(d, 90), fill='#fff', z=8)                        # Twist
```

## Why Python and not a live modifier
`shape.path_layer` flattens the path and bakes it once into distance-field images; the shader draws fill and stroke from them.
So a path operator has to change the path data **before** the bake. The operators here are Python geometry on the path data.
This is a deliberate exception to the "Blender-native first" rule: the baked path layer has no live geometry to modify. What a
person can still tweak in Blender: stroke width, trim, dashes and colours of each path layer (they stay keyable).

Animated operators (Wiggle Paths, or any operator with a changing parameter) become **one baked path layer per frame**, each shown
only on its own frame with `core.show` (`path_frames`, `wiggle_path_frames`).

Input: an SVG path string (all commands of `shape.parse_path`) or a list of `parse_path` segments. Curves are flattened with
`shape`'s flattener (`tolerance`, default 0.05 px) where the operator needs points.

## Offset Paths
`offset_path(d, amount, join='miter', miter_limit=4.0, fill_rule='nonzero', tolerance=0.05)` -> path data (`''` when nothing is
left).

| AE parameter | here |
|---|---|
| Amount | `amount` px; > 0 grows the filled area, < 0 shrinks it |
| Line Join | `join='miter' \| 'round' \| 'bevel'` |
| Miter Limit | `miter_limit` (SVG ratio miter length / width; a sharper corner falls back to bevel) |
| Copies / Copy Offset | not built in: concatenate `offset_path(d, a + k * step)` for k in range(copies) |

- Each closed contour is offset on its own (like AE: overlapping results overlap and the fill merges them).
- The outside of a contour comes from `fill_rule`, so a hole shrinks when the shape grows.
- Self-overlaps are removed like Clipper does it: the raw offset polygon goes through the corner points at inner joins; it is
  split at its self-intersections and only the pieces that separate positive winding from the rest are kept.
- A contour that shrinks past its own width disappears; a hole narrower than 2 × amount closes.
- An **open** subpath becomes the closed outline around it at distance |amount|: round caps for `'round'`, flat ends otherwise.
  AE does not document open paths; this follows Illustrator.
- The result is a polyline (curves are flattened first, round joins are polygon arcs within 0.005 px).

## Round Corners
`round_corners(d, radius)` -> path data.

| AE parameter | here |
|---|---|
| Radius | `radius` px: every corner between two straight segments becomes an SVG arc `A r r` |

- The arc's tangent points sit `radius × tan(turn / 2)` from the corner. If a segment is too short they are clamped (half the
  segment when both its ends are rounded, else the whole segment) and the radius shrinks to fit.
- Curved segments, and corners next to them, are kept as they are. Open ends are not corners.

## Zig Zag
`zig_zag(d, size, ridges, smooth=False, tolerance=0.05)` -> path data.

| AE parameter | here |
|---|---|
| Size | `size` px: each point moves this far (peak to valley = 2 × size; a guess) |
| Ridges per segment | `ridges`: extra points per segment, equal arc length along the segment |
| Points Corner / Smooth | `smooth=False` (polyline) / `True` (Catmull-Rom cubics through the points) |
| Size: Absolute / Relative | absolute only (px) |

All points, the vertices too, are pushed alternately +size / -size along the normal; the first point of each subpath goes to the
right of the path direction. At a vertex the normal is the bisector of the two segment normals.

## Wiggle Paths
`wiggle_path(d, size, detail, frame, fps=None, wiggles_per_second=2, seed=0, smooth=False, correlation=0.5, temporal_phase=0,
spatial_phase=0, tolerance=0.05)` -> path data of one frame.

| AE parameter | here |
|---|---|
| Size | `size` px: per-axis offset stays within ±size (typical peaks about 0.7 × size) |
| Detail | `detail`: extra points per segment |
| Points Corner / Smooth | `smooth=False / True` |
| Wiggles/Second | `wiggles_per_second`: one noise cell per wiggle |
| Correlation | `correlation` = percent / 100 (1 = all points move together, 0 = neighbours independent) |
| Temporal Phase / Spatial Phase | degrees, 360 = one noise cell |
| Random Seed | `seed` |

Noise: 2D gradient noise per axis, sampled at `u = 0.5 + i × (1 - correlation) + spatial_phase / 360` (point i along the path) and
`t = frame / fps × wiggles_per_second + temporal_phase / 360`. Same arguments give the same path. AE's own noise differs; size,
speed and correlation look the same.

## Pucker & Bloat
`pucker_bloat(d, amount)` -> path data (cubics).

| AE parameter | here |
|---|---|
| Amount | `amount` -100..100 (AE percent; outside raises `ValueError`) |

Each subpath becomes a chain of cubics the way AE stores a path: vertices with in / out handles; a straight segment has both
handles on its vertices, a quadratic is raised to a cubic, an arc is split into cubics of at most 90° (the split points are
vertices too, so a circle drawn with two `A` commands has 4 vertices, like AE's ellipse). With `p = amount / 100` and
`c` = the average of the subpath's vertices:

```
vertex  v -> v + (c - v) * p
handle  h -> h - (c - h) * p        (in and out handles, absolute positions)
```

- amount < 0 = **Pucker**: the vertices move away from `c` and the handles toward it, so the segments bend inward and the
  vertices become spikes (at -100 every handle sits on `c`).
- amount > 0 = **Bloat**: the vertices move toward `c` and the handles away from it, so the segments bulge out (at +100
  every vertex sits on `c`: petals). On a polygon the corners pinch inward a little, as in AE.
- On a straight edge from `v0` to `v1` the midpoint moves to `m - (p / 2) (c - m)`, `m` = the old midpoint.
- Every subpath gets its own centre (in AE each path of a group is processed alone). An open path stays open.
- This is AE's rule as published in the Lottie player's Pucker & Bloat modifier, so it is not a guess.

## Twist
`twist_path(d, angle, center=None, tolerance=0.05)` -> path data (a polyline).

| AE parameter | here |
|---|---|
| Angle | `angle` degrees; positive = clockwise on screen |
| Center | `center=(x, y)` px; None = centre of the path's bounding box (`path_bounds_center(d)`) |

Every point turns about the centre by an angle that grows with its distance from it:

```
theta(p) = angle * |p - center| / R        R = distance of the path point farthest from the centre
```

The centre stays put, the farthest point turns by exactly `angle`, and a straight line through the centre becomes an
Archimedean spiral. The path is flattened first and every segment is split until the twisted polyline stays within
`tolerance` px of the twisted segment (pieces start at most `TWIST_STEP` = 8 px long and `TWIST_TURN` = 0.25 rad of twist,
then halve where needed), so the result is smooth at any angle.

Our own choices (AE does not publish its falloff, so these are estimates): the linear falloff `|p - center| / R`, `R` taken
from the farthest point, and the bounding-box centre as the default (AE's default Center is the group's anchor, which is the
shape's centre for a polystar or rectangle made at the origin). Large angles (360° and more) wind the outer points into thin
spiral arms, as in AE.

## Path keyframes (morph between shapes)
AE animates a shape or mask path by keying the Path property: between two keys the path changes from one shape to the
other. `morph_path` gives one in-between shape; `morph_path_frames` builds the animation.

`morph_path(d_a, d_b, t, points=None, align=True, tolerance=0.05)` -> path data at progress `t`.

- `t = 0` returns `d_a` and `t = 1` returns `d_b` unchanged (a segment list comes back as a path string). Other `t` give a
  polyline; `t` outside 0..1 carries on in a straight line, so an overshooting curve overshoots the shape.
- **Same point count.** Each pair of subpaths is flattened (curves within `tolerance`) and put on a common arc-length
  parameter `s` (0..1 along the outline):
  - `points=None` (default): every source point of both shapes is kept. Shape A is sampled at its own points plus B's
    points mapped by arc length, and the other way round, so corners stay sharp at both ends and straight edges stay
    straight in between.
  - `points=N`: both shapes are resampled to N points at equal arc length (corners are only kept where a sample lands).
- **Start point and direction** (`align=True`): the second shape's parameter is `s_B = (dir * s_A + offset) mod 1`. For two
  closed subpaths every `offset` in steps of 1 / `MORPH_SEARCH` (128) around the outline, in both directions, is tried; two
  open subpaths try forward and reversed. The one with the smallest total squared point move wins (ties keep the given
  start and direction). This keeps the shape from twisting through itself. `align=False` keeps each path's own first
  point and direction (AE's First Vertex).
- **Closed with open.** A closed subpath paired with an open one is cut open where the move is smallest; the in-between
  shape is open.
- **Subpath counts differ.** Subpaths pair up in order: the first with the first, the second with the second, and so on.
  An extra subpath of `d_a` shrinks toward the centre of its outline (scale `1 - t`) and is gone at `t = 1`; an extra
  subpath of `d_b` grows from the centre of its outline (scale `t`). To pair them differently, reorder the subpaths in the
  path data.

`morph_path_frames(name, keys, frames=None, curve='linear', points=None, align=True, step=1, group=False, tolerance=0.05,
**path_kwargs)` -> the layers (or the Group).

| AE | here |
|---|---|
| Path keyframes | `keys=[(frame, d), ...]`: at least two, frames increasing |
| Keyframe interpolation / easing | `curve`: one curve for every segment, or a list with one curve per segment. Any name `curve=` takes elsewhere in the kit: `'linear'` (default, AE's default key), `'easy-ease'`, `'ease-in-out'`, `'ease-out-cubic'`, `'pop'`, `'back-out'`, `'cubic-bezier(...)'`, a 4-tuple. Evaluated with `curves.value` |
| Hold keyframe | `curve='step'` (the shape jumps at the next key) |

- `frames=(first, last)` inclusive; None = from the first key to the last. Before the first key the first shape holds, after
  the last key the last shape holds.
- The pairing of each segment is worked out once; then every frame is one `shape.path_layer` shown only on its frame
  (`path_frames`). Other path_layer arguments (fill, stroke, stroke_width, z, ...) pass through.
- Each layer records the call in `k2d_pathops` (JSON: keys, curves, points, align) and its eased progress in `k2d_morph_t`.
- `morph_progress(keys, frame, curve)` -> `(segment, progress)` of a frame, for scripts.

Our choices (estimates, not AE's numbers): the arc-length correspondence, `MORPH_SEARCH = 128` start points, the in-order
pairing of subpaths and the shrink / grow rule for extra subpaths. AE itself adds vertices to the key with fewer of
them and goes First Vertex to First Vertex; between simple shapes the look is the same.

## Animated paths: one layer per frame
| function | description |
|---|---|
| `path_frames(name, d_fn, frames, step=1, group=False, **path_kwargs)` | `frames=(first, last)`; for every `step`-th frame builds `shape.path_layer(f'{name}.f{frame:04d}', d_fn(frame), **path_kwargs)` and shows it on its frames only (`core.show`). Any operator: `d_fn=lambda f: pathops.offset_path(d, f * 0.5)` |
| `wiggle_path_frames(name, d, frames, size, detail, wiggles_per_second=2, seed=0, smooth=False, correlation=0.5, temporal_phase=0, spatial_phase=0, fps=None, step=1, group=False, **path_kwargs)` | Wiggle Paths over time. `size` may be a function of the frame (a keyed AE Size). Each layer records the call in `k2d_pathops` |

- `morph_path_frames(name, keys, ...)`: path keyframes, see above.
- Any keyed number: pass a function of the frame, e.g. a twist that eases from 0 to 120 degrees over frames 1 to 30:
  `pathops.path_frames('tw', lambda f: pathops.twist_path(d, curves.remap(f, 1, 30, 'ease-out', 0, 120)), (1, 30), fill='#fff')`.
- `group=True` wraps the layers in `core.group(name, ...)` (one handle to move or fade them; a group is a precomp).
- Cost: one bake per frame. Use `step=2` (on twos) for long shots.
- Each layer carries `k2d_pathops_frame` (its frame).

## Helpers
`polygons(d, tol=0.05)` -> `[(points, closed)]` (flattened subpaths). `polygon_area(d, fill_rule='nonzero', tol=0.05)` -> filled
area in px² (signed-area sum; a test helper, not a clipper). `path_bounds_center(d)` -> centre of the bounding box.

## Not supported
Merge Paths booleans beyond `fill_rule` / `core.matte` (see `docs/translate.md`). Offset Paths Copies is a loop. Zig Zag
relative size. Path morph does not keep curves as curves in between (the in-between shapes are polylines within
`tolerance`), has no AE-style First Vertex picking per vertex (only `align=False` = each path's own start) and pairs subpaths
only in order.

## Test (`tests/pathops/run.py`)
Closed forms: offset miter / bevel squares exact, round square area 1.5e-5 relative, circle radius 0.007 px, concave L-shape and hole
exact, open-line capsule, miter limit tip position 0.001 px; round corners area 4e-5 relative and length; zig zag exact points;
wiggle bounded, deterministic, rigid at correlation 1, smooth in time. Pucker & Bloat: vertices and straight-edge midpoints on the
closed form (exact to the 0.001 px of the output), 5-fold symmetry of a puckered star, a bloated circle's vertices at the right
radius, range check. Twist: inverse twist of every output point lands on the source within 0.001 px, corners turn by exactly
the angle, chords within the 0.05 px tolerance, 4-fold symmetry, -angle = mirror image. Morph: t = 0 / 1 unchanged, a square
with another start corner or direction morphs onto itself (no twist), `align=False` slides corners (area 5000), `points=N`
gives N points, corners of both shapes kept with `points=None`, extra subpaths shrink / grow, overshoot past t = 1, eased
progress. Rendered coverage of offset and rounded layers within 0.02 % of the closed-form area; wiggle, two morph frames,
pucker, bloat and two twist frames (`path_frames` with a keyed angle) within 0.5 % of their polygons. Save + reopen without
importing pathops: per-frame visibility of the wiggle, morph and twist layers, morph records.

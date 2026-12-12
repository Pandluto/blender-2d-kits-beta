# Recreate a reference shot

1. Run `review.breakdown(ref_frames, packet)` on the requested reference range. Use the dense motion-compensated scan to locate abrupt and cumulative changes. Read the mandatory list in `breakdown.json`. Open every mandatory frame grid and every tile pair at 1:1, including all tiles of a 4K frame. Inspect the CV sheets and check `hints.txt` against the pixels. Call `review.mark_viewed(packet, items)` with the frame IDs and tile tokens actually inspected. Require `review.check_viewed(packet)["ok"]` before building. The CLI equivalent, `python tools/review.py breakdown PACKET --check`, must exit 0.
2. Identify the physical medium with the table below. Split the shot into layers by occlusion, depth and motion. Track a landmark on each moving layer.
3. Write the spec before building. Record source fps, time origin, crop, resolution and inclusive first and last frame IDs. Verify both endpoint images against the user's range. For each layer record positions and widths in pixels, sampled colours, event frames, hold lengths and tolerances.
4. Run `translate.explain` for every technique. Put the kit call, measured parameters and timing beside the observation. Record any kit gap and implement one project-local wrapper for the missing operation.
5. Build the individual layers and animate them independently. Apply the detail checklist below. Prepare generated and matted assets for inspection before compositing.
6. Run `review.asset_check(paths_or_arrays)` on every generated or matted asset before compositing it. Inspect flagged regions and test alpha on light and dark backgrounds. Repair defects, repeat the check and document any confirmed false positives. Composite the checked assets.
7. Run `review.review(ref_dir, proto_dir, frames, out=output, breakdown_dir=packet, fps=fps, source_fps=source_fps, segments=segments, stride=1, downscale=1, measures="all")` over the full requested range at native resolution on both sides. Start with the breakdown packet’s `segments.json`. Verify each inclusive segment has a clean plate ID on both sides and supply layer regions for motion tracking. Check the measured dimensions, alignment and every frame ID in `summary.json` against the spec.
8. Complete checklist.json and its blind assessment, fix unresolved flags, and rerun. Pass a waiver file path only for eligible flags, with an exact ID, evidence reference and reason per flag. Register intended colour, component and temporal deviations before the first run. Keep the attempt ledger across versions. Only the user may authorize a reset through the reset-attempts CLI with --user-approved and a reason. Preserve the ledger and its pair binding. On ESCALATE send the escalation packet to the user and stop.
9. Review the mandatory key frames side by side in matching pairs, **original on top and recreation below**. Compare silhouette, texture, colour and relative motion at native scale. Revisit steps 5–9 for any visible mismatch.
10. Deliver after the full-range gate passes and the visual verdict is complete. Cite the PASS.json certificate and summary SHA-256 in the delivery note. Report `resolution` (measured width × height), the first and last measured frame IDs from `coverage.frames`, `frame_count` against the expected total, `gate.ok`, and every accepted ID and reason in `gate.waivers` (or none).

## Choose the medium per layer

| Reference cue | Default construction |
|---|---|
| Wave crests occlude troughs, splashes cast shadows, or ripple reflections move across a surface | Use a 3D water surface. Use Ocean for waves, Dynamic Paint for contact ripples and particles for spray. |
| Background lines bend behind glass or a moving bright caustic falls on a receiver | Use 3D glass, refraction and a lit receiver. |
| Fog, cloud or smoke hides distant objects first and changes density as the camera travels | Use a 3D volume. |
| Focus crosses depth planes or near and far landmarks slide at different rates | Place layers at real 3D depths and animate the camera or focus distance. |
| Flare ghosts or streaks track a light as the camera turns | Track the 3D source and drive the flare from its projected position. |
| Rainbow bands change colour as the viewing angle changes | Use a thin-film material on the 3D surface. |
| A moving highlight rakes across flat artwork and follows its orientation | Light the artwork on a plane in the 3D scene. |
| Shapes and type keep flat fills and crisp silhouettes | Build 2D shape and text layers. |
| A boundary reveals or clips art without changing perspective | Apply a 2D mask or wipe. |
| Tonal shifts follow luminance, fine grain stays screen-sized or blocks jump on exact frames | Apply 2D grading, grain or glitch to the affected layer. |

## Rules from failed recreations

- Measure before building. Mark unknown values and sample them from the reference.
- Reserve independent evidence for acceptance. If you tuned coverage, check edge shape, local motion and a blind visual comparison.
- Inspect generated assets at 1:1 for symmetric starbursts, round spots, straight cut edges and matting halos. Repair the source asset when those details disagree with the reference.
- Use Blender's Ocean modifier, Dynamic Paint, volumes or particles when the observed motion depends on physics. Match scale and timing before adding surface noise.
- Use the kit wrapper for each operation. Record missing wrappers as gaps and keep raw bpy wiring in one local function per gap.
- Track foreground, subject and background separately. Split a plate wherever their measured transforms diverge.
- Convert the user's time range with the source fps and time origin. Confirm boundary frames before rendering.
- Fix discrepancies before delivery. A remark about a visible defect leaves the review open.

## Detail checklist

Tick observed techniques after matching their layer, strength and timing. Mark absent techniques as inapplicable.

- [ ] Per-layer chromatic split
- [ ] Grain
- [ ] Flicker
- [ ] Frame holds and stepped time
- [ ] Motion smear
- [ ] Dry-brush breaks
- [ ] Glitch blocks and slices
- [ ] Pixel sort and stretch
- [ ] Light leaks
- [ ] Flares
- [ ] Halation
- [ ] Vignette
- [ ] Focus changes

Keep a technique in the project's library for its first shot. Admit it to the kit on its second, generic use.

For delivery review, inspect the gate-selected frames, fill the per-side subject quiz and V1–V8, and give a fresh independent reviewer only the blind packet images and prompt. Collect the annotated first report and elements.json, run the subjects challenge, and return the measurements to the same reviewer. Use their challenge-bound pass-2 record as described in the [visual analysis workflow](reference/inspection/review.md#visual-analysis-workflow). A contradictory quiz requires another inspection.

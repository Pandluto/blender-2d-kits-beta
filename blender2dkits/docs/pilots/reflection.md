> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# P01 reflection pilot

Run from the checkout named `blender2dkits`. Complete the [origin check](../reference/inspection/testing-origin.md)
first. Use an isolated `BLENDER2DKITS_HOME`, set `B2D_EXPECTED_ROOT` to this
checkout and `BL_LAB_ROOT` to its parent. Set `BLENDER` if needed. Use a
fresh `B2D_RUN_DIR` for each invocation.

```text
python -m unittest discover -s tests/creative_pilot
python tools/run.py tests/creative_pilot/run.py
```

The first command needs only NumPy. The second uses the regular Kit
`core.render` test path in headless Blender. It installs and explicitly authorizes a small synthetic
reflection pack in an isolated test home under the output,
keeps a shared cold cache inside that directory and writes one subdirectory per
case. No source artwork or fonts are required. With no output root specified,
the regression script creates a separate temporary directory and prints it.

For an independent scheduled shot, use the same approved fixture by pointing
`BLENDER2DKITS_HOME` at the regression output's `test-home` directory. Alternatively,
[install and approve the sample](../packages.md) in a separate home.
Follow the machine self-test policy, set
`B2D_RUN_DIR` and `BLENDER2DKITS_BAKE_CACHE` to fresh absolute paths and run
`python tools/farm.py run tests/creative_pilot/farm.py`. The default case is
`base`. Set `P01_CASE` to `ellipse`, `contact` or `title` to render a variation.
This entry point only renders one shot, as required by the scheduler.

## Evidence to review

At 960 × 540, y=380 separates the gate from the water. Seed 17 and 60 fps
are the defaults. The dark ellipse should remain legible near the waterline
while progressively shorter waves break up its reflection below. The red point
marks the centre of the ripple. The two geometric letters stay outside the group.

- Compare `raw-*.npy` with `report.json` for frames 1, 31 and 61. The raw
  float result and `bake.run` share the same sampler. Compare both float error
  and RGBA8 error. Exact code values do not establish float precision.
- Compare `base/` and `repeat/` for all three frames. A cache hit skips the
  builder but the renderer still samples upstream pixels. The report keeps
  sampling time, builder plus PNG storage time and sequence linking time separate.
- Frame 31 changes one input at a time. Moving the ellipse 64 pixels changes
  both the upper image and the reflection. Moving the contact 48 pixels changes
  only water. Recolouring the title reuses cached water. Changing the seed,
  timebase, helper revision or gate texture must trigger a fresh build. A helper
  revision bump alone does not change the visible pixels.
- The four editable `.blend` snapshots cover frame 31 only, to avoid sampling
  61 frames on each save. Each is loaded in a fresh Blender process with no
  manual effect import. The test compares controls and rendered pixels. A final
  check withholds the disposable implementation and verifies a missing-plugin
  diagnostic, intact cache files and an unchanged baseline.
- Keep the run directory together. Snapshots reference its local plugin and
  cached frames. The report and logs are local evidence and can include
  machine-specific paths. Do not put them in a shared package.

This checks explicit re-rendering, not live synchronization in the Blender UI.
The `revision` and `fps` parameters compensate for dependencies the current
cache does not infer. This pilot cannot measure the aesthetic merit of an effect.
Human selection and publication decisions remain independent.

> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Smart rendering

渲染默认只用 N 卡（3D 光追走 OptiX/CUDA，2D 和合成走显卡）；CPU 渲染代码保留但默认不用，只在没有 N 卡时兜底，未调优。

Use `python tools/farm.py run` for all production output. It chooses serial or parallel rendering. `tools/run.py` is the test and development launcher. Run a script that calls `core.render(scene, frames, out_dir)`. Use the same package layout and Blender executable as the [single-process launcher](../../install.md).

```sh
python tools/farm.py probe
python tools/farm.py run scene.py --max-workers 8 -- --project my-shot
python tools/farm.py report path/to/frames
python tools/farm.py bench scene.py --tolerance 1 -- --project my-shot
```

## First use

When the GPU is idle, run `python tools/farm.py selftest` from the Kit directory before the first render. For an npm install, run `python node_modules/blender2dkits/tools/farm.py selftest` from the project root. Both commands support a read-only installation. They write `RENDER_SELFTEST.md` and `render_selftest.json` under `<BLENDER2DKITS_HOME>/benchmarks/`, which defaults to `~/.blender2dkits/benchmarks/`. Read that Markdown report before subsequent renders.

The 2D tests use solid layers, motion and core blur at two EEVEE resolutions. The 4K Cycles test uses native geometry. These scenes need no optional plugins. Rerun the test after upgrading from the earlier glow scene. The launcher ignores reports in the package directory and rejects older scene fingerprints even if copied into the new directory.

Each recommendation records measured throughput and a limiting resource. A current profile supplies measured backend speeds and process counts. Each 2D shot has its own scaling budget. If that budget expires, a sufficiently long render can test another process on the same backend while monitoring throughput and memory. Scene setup time, observed RAM and VRAM, and the remaining work determine the final choice. The scheduler can reduce concurrency if available resources fall. A missing profile or changed GPU, driver, VRAM or Blender version produces a reminder. Tests suppress reminders with `BLENDER2DKITS_SELFTEST_HINT=off`.

## Devices and calibration

The earlier glow-based self-test took 215.9 seconds on the RTX 5060 Ti (8151 MiB, Blender 5.3.0). Both current 2D shots span 60 frames at 60 fps. The 4K Cycles shot compares ten frames per backend with the standard 32 samples used by layer3d. Each backend trial renders only the frames it needs.

Cycles selects OptiX first, then CUDA. The compositor keeps Blender's scene setting. On Blender 5.3 the factory scene, a new Blender scene and a toolkit scene all defaulted to GPU. In background mode the renderer query can raise an initialization error. The scene keeps its device. Workers use Blender's default threads, normal process priority and `--qos high` when supported.

Without a current self-test, EEVEE compares Vulkan and OpenGL with the active backend as its pixel reference. It checks all RGBA channels on the sampled frames and excludes alternatives above the bench tolerance (default one code value out of 255). A single-process shot chooses the faster eligible backend. For parallel jobs the scheduler times admitted worker counts on disjoint frame ranges released together, including bake, compositing and PNG output. Its throughput estimate uses measured concurrency. Set `BLENDER2DKITS_GPU_BACKEND=vulkan` or `opengl` to request a pixel-qualified backend. Cycles bench profiles the selected GPU. Calibration is cached by machine, script, arguments, resolution and resource caps.

### Retained, off by default

On NVIDIA, `farm.py run --allow-cpu` and `farm.py bench --allow-cpu` enable the retained CPU/GPU compositor comparisons, short Cycles CPU/GPU benchmark, CPU-only and hybrid Cycles trials and optional thread calibration. A hybrid choice must be over 5% faster than eligible GPU rendering. A CPU helper must stay within four GPU frame times and improve measured concurrent throughput without slowing the GPU. Explicit choices include `BLENDER2DKITS_DEVICE=CPU|HYBRID`, `BLENDER2DKITS_COMPOSITOR=CPU|GPU` and `BLENDER2DKITS_THREADS=N`. Without NVIDIA, the farm uses one process, CPU Cycles and the CPU compositor. EEVEE continues to use the available graphics hardware.

## Scheduling

1. One process builds content-addressed layer3d, glTF and precomposition caches and discovers the top-level frame list. Construction must be repeatable. Put video encoding and contact sheet generation after the render.
2. With a current self-test, the farm compares the fastest qualified single-process backend with measured parallel configurations that fit this scene. When serial wins, the process that built the scene also renders it and runs its output tail if its backend matches. The queue avoids launching another process when existing processes can finish the remaining work before it becomes ready. A missing or stale profile triggers trials on the first, middle, last and an adjacent frame. It measures a contiguous animation block and compares its output to still rendering. A pixel difference selects stills for that script. A small job runs in one process including its output tail when its estimated serial time fits within the fixed parallel overhead plus 15%. The report includes both estimates. Accepted calibration frames from the selected backend are atomically published and excluded from the remaining work.
3. Workers start two seconds apart and acquire exclusive file claims for contiguous blocks, normally 8 to 30 frames. They bake only owned frames, finalize the compositor and call Blender's animation operator once per contiguous run. Render handlers time and atomically publish frames. A crashed worker's unfinished claim returns to the queue. The scheduler samples resources every second and checks throughput after 30 seconds. The scheduler checks GPU availability and honors `BLENDER2DKITS_PRE_RENDER_HOOK` on behalf of all workers.
4. For a queued render one final process receives the original ordered output paths and runs the script's output tail. Use a separate output directory per simultaneous job. `--min-workers 2 --max-workers 2` exercises the queue for a short shot.

The initial worker count is limited by idle cores, available RAM, free VRAM, current GPU utilization, requested frames and the maximum number of workers. RAM reserve is the larger of 4 GiB and 15% of capacity. The starting VRAM estimate divides free VRAM less 1.5 GiB by 1.2 times peak worker VRAM. Windows PDH measures per-PID dedicated and shared GPU memory. Missing readings are reported. External Blender processes and resource changes are recorded.

When VRAM limits a lightly utilized GPU, the farm compares a 24-second throughput window with a trial of one additional worker. A worker qualifies when total throughput rises by at least 15% and no worker's shared memory grows by more than 256 MiB. An interruption, missing readings or a shot ending early cannot qualify a permanent increase. A successful trial permits another step. Memory pressure and competing applications can reduce the count again.

| Variable | Effect |
| --- | --- |
| `BLENDER2DKITS_FARM_MAX_CORES` | Cap idle logical cores used for worker admission. |
| `BLENDER2DKITS_FARM_MAX_RAM_GB` | Cap available RAM and reserve calculations in GiB. |
| `BLENDER2DKITS_FARM_MAX_VRAM_GB` | Cap free VRAM per card in GiB. |
| `BLENDER2DKITS_FRAMES=1-12,20` | Select from the script's frame list in its original order. Use `none` to build only. |
| `BLENDER2DKITS_QUEUE=directory` | Share a fresh claim directory across workers on the same frame list. A `PAUSE` file suspends rendering. |
| `BLENDER2DKITS_SKIP_EXISTING=1` | Reuse existing outputs and return their paths for postprocessing. |
| `BLENDER2DKITS_EXIT_AFTER_RENDER=1` | Exit after the first top-level render. Nested precompositions complete normally. |

The CPU cap applies to admission. Each worker uses Blender's default thread pool. Simulated RAM and VRAM limits apply during both startup and runtime adjustments.

## Output entry points

All Blender still and animation operators live in `core._render_output`. This low-level entry applies `devices.setup` and the render gate, then renders the caller's prepared graph and file format.

| Producer | Route to output |
| --- | --- |
| Production scripts and the eight skill examples | `farm.py run` discovers the main `core.render` call. Postprocessing runs once, including later calls to `core.render`. |
| Main stills and queued animations | `core.render` selects the original still path or the file-claim protocol. Both end in the shared operator. |
| Precompositions | Internal `core._render` uses the same operator and excludes nested work from top-level frame selection. |
| Bake tap and blur calibration | The shared operator preserves the tap's linear EXR or the calibration graph's 16-bit PNG. Rebuilding the main compositor here would change the measured image. |
| layer3d, dim and glTF | Private scenes use the shared operator with their own cameras, frame offsets, dimensions and file paths. |
| Test graphs and performance fixtures | Raw-node, partial-view-layer, text and animation comparisons use the same prepared-scene operator. |
| Review, check and media delivery | These read rendered pixels, draw diagnostic overlays, produce contact sheets or encode video. They do not invoke Blender's scene renderer. |

## Measurements and reports

On Blender 5.3.0 and an RTX 5060 Ti (8 GB), the 320 x 180 animated blur/glow shot took 1.816 s for 30 still calls and 1.665 s for one animation call. All decoded RGBA pixels matched. Run `tests/farm/animation_compare.py` inside Blender to repeat. For the following backend comparison, each fresh process rendered the same eight-frame shot with the GPU compositor. Times include the first frame and PNG output. Reproduce with `python tests/farm/backend_compare.py OUTPUT_DIR`.

| Resolution | Backend | Dedicated peak (MiB) | Shared peak (MiB) | Milliseconds/frame |
| --- | --- | ---: | ---: | ---: |
| 320 x 180 | VULKAN | 1382.6 | 96.0 | 108.84 |
| 320 x 180 | OPENGL | 969.9 | 34.6 | 189.67 |
| 3840 x 2160 | VULKAN | 3826.0 | 506.9 | 566.13 |
| 3840 x 2160 | OPENGL | 1871.0 | 74.6 | 684.44 |

Read `farm_report.json` and the Chinese `farm_report.md` in the frame directory. They include hardware, other Blender PIDs, calibration, graphics backend, limits, actual worker peaks, per-frame times, utilization and warnings. `--update-baseline` records end-to-end frames per minute for the script, resolution and machine in `<BLENDER2DKITS_HOME>/benchmarks/baselines.json`.

# blender2dkits.audio

Cut to the beat: onset detection (numpy), keys on the beats, amplitude keys (AE "Convert Audio to Keyframes"), audio
spectrum bars (AE "Audio Spectrum"), sound strip, mixdown, mux to MP4.

```python
from blender2dkits import core, audio
sc = core.new_scene('demo', 1, 300, 1920, 1080, fps=30)
beats = audio.onsets('bgm.wav')                                    # seconds
L = core.color_layer('flash', (0, 0, 1920, 1080), '#fff', z=5)
audio.key_on_beats(L.opacity_socket, 'default_value', beats, 1.0, mode='pulse', rest=0.0, length=5, curve='ease-out')
audio.attach(sc, 'bgm.wav', frame_start=1)                         # the .blend plays it
paths = core.render(sc, range(1, 301), 'out')
audio.mux('out', 'bgm.wav', 'final.mp4', fps=30)                   # PNG sequence + sound -> H.264 + AAC
```

**Time convention:** audio time 0 is the start of scene frame `frame_start` (default 1); a sound at time t belongs to frame
`frame_start + floor(t * fps)` (+ 1e-6 so exact multiples of 1/fps stay on their frame).

## Onsets
`onsets(wav, method='energy', *, window_ms=2.0, threshold=0.05, ratio=6.0, lookback_ms=60.0, min_gap_ms=80.0, n_fft=1024, hop=256,
delta=0.08, median_ms=300.0, gamma=100.0, refine=True, start=0.0, end=None, return_strength=False)` -> sorted list of seconds.
`wav` is a path or `(samples, rate)`. WAV integer PCM 8/16/24/32 bit via `wave` (channels averaged); other formats via ffmpeg if present.
- `'energy'`: causal 2 ms RMS envelope; an onset = first sample with envelope > `threshold` (full scale 1) and > `ratio` x its minimum over
  the previous `lookback_ms`; at least `min_gap_ms` apart. Best for percussive hits on a quiet background. It fails over loud sustained
  sound (the look-back minimum rises): use flux.
- `'flux'`: log-compressed STFT, half-wave spectral flux, running-median + `delta` threshold, local-maximum picking, then (`refine`) the first
  sample of the hit in the picked window (judged on the first difference, so a sustained tone does not count).
Other: `read_wav(path)` -> `(mono float32, rate)`, `beats_to_frames(times, fps, frame_start=1, latency=0.0, frame_end=None, unique=True)`.

## Keys
`key_on_beats(target, prop, beats, values, *, fps=None, frame_start=1, frame_end=None, mode='cut', rest=0.0, length=6, curve='ease-out',
initial=None, latency=0.0, in_frames=False)` -> beat frames keyed. `target`/`prop` as `anim.ease` (layer opacity: `L.opacity_socket,
'default_value'`; array property e.g. `L.obj, 'location'` with tuple values). `values`: one value, or a LIST cycled per beat (a single
array value is a tuple). `latency` seconds shifts the beats (negative = ahead of the sound).
- `'cut'`: hard cut, value holds until the next beat; `initial` keyed at `frame_start` if the first beat is later.
- `'pulse'`: jump to the value on the beat, fall to `rest` over `length` frames with a CSS curve (`anim.PRESETS`, cubic-bezier tuple, 'linear');
  shortened to end one frame before the next beat when beats are closer than `length`.
Keys go through `anim`, so `readback` shows them with their curves (cut = `step`).

## Amplitude (AE "Convert Audio to Keyframes")
```python
amp = audio.amplitude('bgm.wav', 30)                                # numpy array, one value per frame 1..(end of audio)
audio.key_amplitude(L.obj, 'scale', 'bgm.wav', scale=0.3, offset=1.0)        # scale 1.0 .. ~1.3 with the music (x, y, z)
audio.key_amplitude(L.opacity_socket, 'default_value', 'bgm.wav', channel='left', smooth=3)
```
`amplitude(wav, fps, channel='both', *, method='native', window_ms=None, smooth=0, smooth_sigma=0.33, attack=0.005, release=0.2,
low=0.0, high=100000.0, threshold=0.0, frame_start=1, frame_end=None)` -> numpy array, frames `frame_start..frame_end` (default: the last
frame the audio reaches). Full scale = 1. `wav`: path or `(samples, rate)` (samples 1-D or `(n, channels)`).
`channel`: `'both'` = the mono mix (L + R) / 2, `'left'`, `'right'` (AE's three sliders; a mono file gives the same for all three).

- `method='native'` (default): Blender's own Graph Editor > Channel > **Sound to Samples** (`bpy.ops.graph.sound_to_samples`, audaspace).
  It runs headless: the call borrows the largest area of the current window as a Graph Editor (F-Curve mode, channel filters such as
  Only Selected, a collection filter or a hidden Transforms filter cleared for the call) and shows a throwaway scene with one
  throwaway F-curve meanwhile. Afterwards the filters, the editor mode, the area, the window's scene and its view layer are put back
  and the throwaway data is deleted, also when the call fails, so nothing of the user's file or UI changes. The chain is
  mono mix -> optional band (`low` / `high` Hz; Blender's defaults 0 / 100000 = off) -> peak envelope follower (`attack` / `release`
  seconds = the time to close 90 % of the gap, measured for release; `threshold`: |x| below it counts as 0) -> the envelope read at
  one instant per frame. We read it at the END of each frame (t = (f - frame_start + 1) / fps), so a frame shows the sound played
  during it. Defaults are Blender's (attack 5 ms, release 0.2 s, no band). audaspace mixes a stereo file as L + R; it is divided by 2
  here, so `'both'` means the same as for numpy; `'left'` / `'right'` and `(samples, rate)` go through a temporary 16-bit mono WAV.
  Needs a Blender window (the UI, or `blender -b` with the default startup, as `tools/run.py` and the farm start it); outside
  Blender, or without a window, it raises a RuntimeError that points to `method='rms'` / `'peak'`.
- `method='rms'` / `'peak'` (numpy): RMS / largest |sample| over the frame's own span `[(f - frame_start) / fps, (f - frame_start + 1) / fps)`,
  or over `window_ms` centred on the frame's middle. Samples outside the audio count as silence.

How they differ (measured on a 440 Hz sine): native reads about 0.95 A (a peak follower with a 0.2 s release ripples a little), rms
0.707 A, peak A. After the sound stops, rms / peak drop to exactly 0 on the next frame; native falls off with `release`
(0.2 s: 10 % after 0.2 s, 1 % after 0.4 s; `release=0.02` is near 0 one frame later). Native reads one instant per frame, so a hit
shorter than a frame shows only through the release tail; rms / peak see every sample of the frame. Native also offers the
band (`low` / `high`) without numpy: e.g. `low=0, high=150` for the kick only.

`key_amplitude(target, prop, wav, *, scale=1.0, offset=0.0, index=None, channel='both', method='native', fps=None, frame_start=1,
frame_end=None, window_ms=None, smooth=0, smooth_sigma=0.33, attack, release, low, high, threshold)` keys `offset + scale * amplitude` on every
frame `frame_start..frame_end` (default: the scene's end; frames past the audio get `offset`). `target` / `prop` as `key_on_beats`
(Layer / object / ID / node socket with `'default_value'`); an array property (`'scale'`, `'location'`) gets every component, or only
`index`. Keys are LINEAR; keys of that curve inside the range are replaced, keys outside it stay. Returns the F-curves. The keys are written
in bulk on the curve `core.ensure_fcurve` makes (one `core.key` per frame is O(n^2): too slow for minutes of audio). The call is logged in
`anim.procs(target)`.

`smooth=n` (frames, both functions): Blender's **SMOOTH F-curve modifier** (filter width n, `smooth_sigma`, Blender's default 0.33). `key_amplitude`
adds the modifier to the keyed curves, so the smoothing stays editable in the Graph Editor; `amplitude` returns the same numbers. The modifier
is a Gaussian over frames f - n .. f + n with weights `exp(-(i / n)^2 / (2 sigma^2))`, normalised, the curve held constant beyond its
first / last key (measured; tests/audio compares it with the numpy replica to 1e-5). Blender's limits: n 1..32, sigma 0.1..100
(outside them the call raises).

## Spectrum (AE "Audio Spectrum")
```python
lv = audio.spectrum('bgm.wav', 30, bands=32)                       # (frames, 32), full-scale sine = 1
L = audio.spectrum_layer('eq', 'bgm.wav', (160, 700, 1600, 300), 64, color='#7fd4ff', db_floor=-50, smooth=2)
L.spectrum.inputs['Gain'].default_value = 1.4                     # keyable, like 'Max H'
```
`band_edges(bands=32, freq_range=(20, 16000), scale='log')` -> the `bands + 1` edges in Hz (equal ratios, or equal steps with `'linear'`).

`spectrum(wav, fps, bands=32, freq_range=(20, 16000), scale='log', *, channel='both', method='fft', window_ms=90.0, db_floor=None, smooth=0,
smooth_sigma=0.33, attack=0.005, release=0.2, frame_start=1, frame_end=None)` -> numpy array `(frames, bands)`.
- `method='fft'` (default): short-time Fourier transform per frame. Hann window of `window_ms` centred on the frame's middle, zero padded
  to a power of two >= 4x its length, magnitude x 2 / sum(window), so a full-scale sine reads 1 (scalloping < 1 % with the padding). A
  band's level is its strongest bin; a band narrower than a bin reads the spectrum at its centre frequency. Bands above Nyquist are 0.
  Silent frames are exactly 0. Blender has no spectrum analysis to call (its sound API, `aud`, offers filters and envelopes, no FFT), so
  this part is numpy; the result is keyed, and every key stays editable.
- `method='native'`: one Sound to Samples per band (`low` / `high` = the band's edges, then the envelope with `attack` / `release`): the
  classic Blender visualiser recipe. audaspace's filters are gentle, so neighbouring bands rise too (a 440 Hz tone, 16 log bands
  50..8000 Hz: 0.18 / 0.36 / **0.57** / 0.52 / 0.29 around its band) and levels can pass 1 near a filter's corner. Use it for the look,
  `fft` for clean bands.
- `db_floor` (e.g. -60): level in dBFS mapped `db_floor..0 -> 0..1` (lifts the quiet high bands of real music); None = linear magnitude
  (AE's look: bass dominates).
- `smooth`: as for amplitude, per band along time.

`spectrum_layer(name, wav, rect, bands=32, *, color='#ffffff', gap=0.25, side='up', max_height=None, gain=1.0, <spectrum parameters>, fps=None,
frame_start=1, frame_end=None, z=1, opacity=1.0, blend='normal', collection=None, blur=None, soft=None, effects=None)` -> `core.Layer`:
- `rect = (x, y, w, h)` px. `bands` bars side by side, pitch `w / bands`, width `pitch * (1 - gap)`, centred in their slot.
- Built as `mask.bars_layer` (full-height bars, exact box coverage, `color` one colour or one per bar) plus a node group
  `blender2dkits.audio_spectrum.<bands>.<side>` between the layer's alpha and its "Opacity" node. Per pixel it finds the band of the pixel's
  column (`floor((x - X) / Pitch)`, a chain of float Mix nodes over the inputs `Band 1..n`) and keeps the part of the bar between `Base` and
  `Base - level * Gain * Max H` ('up'), with exact 1 px coverage at the moving end. The bars' own window is not used: a `bars_layer` has one
  window for all its bars, the group gives each bar its own height.
- `Band 1..n` are keyed on every frame (`frame_start..frame_end`, default the scene's end) with the `spectrum` levels; `smooth` adds a
  SMOOTH modifier to each band curve. `Max H` (px of level 1, default h), `Gain` (default 1) are plain inputs: key them like any socket
  (`core.key(L.spectrum.inputs['Max H'], 'default_value', v, f)`).
- `side`: `'up'` (from the bottom of rect), `'down'` (from the top), `'both'` (centred, AE's "Side A & B"). Static: it is built into the group
  (its name ends in the side), not an input. Levels above 1 / gain stop at the rect.
- The pixel is taken in the layer's rest frame (`Rest X` / `Rest Y` = the plane's centre), so moving, scaling or grouping the layer carries
  the bars. Returns the layer with `.spectrum` (the group node), `.levels` (the keyed array), `.frames`; the parameters are stored as JSON in
  `obj['k2d_spectrum']` (wav, rect, bands, side, gap, freq_range, scale, channel, method, window_ms, db_floor, smooth, frames, group).
  `readback.describe` lists it as a `marks` layer.

AE parameters: Start / End Frequency -> `freq_range`; Frequency bands -> `bands`; Maximum Height -> `max_height` / `Gain`; Audio Duration
(ms) -> `window_ms`; Thickness -> `gap`; Side Options -> `side`; Inside / Outside Color -> `color` per bar (no inside/outside split);
Start / End Point -> `rect` (horizontal only); Display Options Analog lines / dots, Softness, Hue Interpolation, Dynamic Hue Phase, Use Polar
Path: not done.

Estimated constants (ours, not measured against AE): `window_ms=90` (AE's "Audio Duration" default as remembered), `gap=0.25`,
default `freq_range=(20, 16000)` (AE's own defaults are, as remembered, 20..2000 Hz and 64 bands), `bands=32`, `side='up'` (AE: A & B).

## Sound strip, mixdown, mux
- `attach(scene, wav, frame_start=1, *, name='audio', channel=1, volume=1.0, mute=False)` -> sound strip (`strips.new_sound`).
- `mixdown(scene, out_wav)` -> 16-bit WAV of the scene's sound strips over `frame_start..frame_end`, headless (`bpy.ops.sound.mixdown`).
- `mux(frames, wav, out_mp4, fps=30, *, audio_offset=0.0, crf=16, preset='medium', pix_fmt='yuv420p', audio_bitrate='192k')`: ffmpeg;
  `frames` = folder of numbered images (unbroken run), a `'out/F%04d.png'` pattern, or a video (picture copied). `audio_offset` s: + delays
  the sound, - starts it later in the file. Audio is padded/cut to the picture length. Returns the path; with no ffmpeg on PATH it
  returns None with a warning and writes nothing (`ffmpeg_path()` tells).
- `relativize(blend)` / `save(path)`: relative sound (and movie) paths, then `core.save`.

## Measured (tests/audio, Blender 5.3.0, 44.1 kHz, 30 fps)
- Energy onsets of 7 synthetic clicks (one exactly on a frame boundary, one at 4.0001 s): all on the exact frame, time error +0.06..0.07 ms;
  with white noise sigma 0.01 and as stereo: same. 3 minutes of audio (210 onsets): 0.23 s.
- Flux over a 0.12-amplitude two-tone pad plus noise: 7/7, error < 0.1 ms (the energy method also got 7/7 here, the pad was too quiet to
  break it). Not tested on real music.
- key_on_beats: cut, linear pulse, shortened pulse, CSS ease-out (vs `anim.cubic_bezier_value`, < 0.01), array property with latency: values equal
  the expected on all 180 frames; render pixels 0 / 255 / 76 as keyed.
- attach: strip at frame 31, 180 frames long; mixdown: clicks 1.0 s later, deviation 0.08 ms. mux: mp4 with h264 + aac streams, 3.000 s
  video, 2.995 s audio; clicks read back from the mp4 within 0.1 ms; `audio_offset` +0.5 / -0.4 verified.

- Amplitude, file 440 Hz (A 0.5) 0..0.5 s | silence | 2000 Hz (A 0.8) 1.0..1.5 s at 30 fps: rms = A / sqrt 2 within 0.5 %, peak = A within
  1 %, every silent frame exactly 0; native 0.85..1.02 A on tone frames, falling through the silence (< 0.01 after 0.4 s; with
  `release=0.02` < 0.001 from the 2nd silent frame). Stereo L = x, R = x / 2: left / right / both = 1 / 0.5 / 0.75 for rms and native.
  `key_amplitude`: keys = the returned values (< 1e-6), SMOOTH modifier = the numpy replica (< 1e-5), opacity render 91 / 0 / 144 for
  rms 90.6 / 0 / 144.4.
- Spectrum fft, 32 log bands: the peak band holds 440 / 2000 Hz on every frame whose window is inside the tone, level 0.496 / 0.800
  (A 0.5 / 0.8), bands 2+ away < 0.0001, silent frames 0. Native 16 bands: peak band right.
- spectrum_layer 240 x 180, 16 bars 'up' with keyed Gain / Max H and 12 bars 'both' with per-bar colours and smooth=2: renders within
  0.5 code of the numpy reference; the silent frame has no bar pixel; save + reopen in a fresh Blender renders identical frames.
- Speed: 3 minutes at 60 fps, 64 bands: `spectrum_layer` 1.9 s (10 800 frames keyed); native `key_amplitude` 0.1 s.

## Untested
Real music (flux thresholds; amplitude / spectrum only on synthetic music), 24-bit / float WAV (code path written, not run), sound-strip offsets / trims inside Blender, several overlapping
strips, rendering straight to MP4 with the strip (Blender FFMPEG output; `notes/audio_video.md` measured it earlier), Mac.

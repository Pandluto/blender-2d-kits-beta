"""blender2dkits.audio - cut to the beat: onset detection, keys on beats, amplitude and spectrum keys, sound strip, mixdown, mux.

=====================  =====================================================================================================
function               what it does
=====================  =====================================================================================================
``onsets``             onset (beat / hit) times in seconds, numpy ('energy' or 'flux')
``key_on_beats``       keys a property on every beat (hard cut or pulse)
``amplitude``          one amplitude per frame (AE "Convert Audio to Keyframes"); default = Blender's own Sound to Samples
``key_amplitude``      that amplitude keyed on every frame of any property (scale, opacity, glow, shake ...)
``spectrum``           one level per frequency band per frame (AE "Audio Spectrum" data): numpy STFT, or Blender band-passes
``spectrum_layer``     bars that jump with the music: ``mask.bars_layer`` + a height node group keyed per frame
``attach``             sound strip in the .blend
``mixdown``            the scene's sound strips -> WAV
``mux``                PNG sequence + WAV -> MP4 (ffmpeg)
=====================  =====================================================================================================

Time convention (the same everywhere): audio time 0 is the START of scene frame `frame_start` (default 1), so a sound at
time t belongs to frame ``frame_start + floor(t * fps)``. `attach` puts the sound strip at that frame, `mux` starts
the audio with the first PNG. Frame f therefore covers the audio time ``[(f - frame_start) / fps, (f - frame_start + 1) / fps)``.

Amplitude (`amplitude`, `key_amplitude`), method:

* ``'native'`` (default): Blender's Graph Editor > Channel > Sound to Samples (``bpy.ops.graph.sound_to_samples``, audaspace),
  run headless on a throwaway scene: mono mix -> optional low / high pass (``low`` / ``high`` Hz) -> peak envelope follower
  (``attack`` / ``release`` seconds: the time to close 90 % of the gap) -> the envelope read at the END of each frame.
  It is a peak follower (a sine of amplitude A reads about 0.95 A) that falls off with ``release`` after the sound stops.
* ``'rms'`` / ``'peak'`` (numpy): RMS / largest |sample| over the frame's own time span (``window_ms=None``) or a window of
  ``window_ms`` centred on the frame's middle. Drops to exactly 0 in a silent frame.

``channel`` = 'both' (the mono mix (L + R) / 2), 'left', 'right'. ``smooth`` = n frames adds Blender's SMOOTH F-curve
modifier (Gaussian over +-n frames, ``smooth_sigma`` relative to n, Blender's default 0.33) to the keyed curves;
`amplitude` / `spectrum` return the same smoothed numbers (the modifier's kernel, reproduced and checked in tests/audio).

Onset detection is plain numpy on the standard-library ``wave`` reader (no scipy, no librosa). Two methods:

* ``'energy'`` (default; exact for percussive hits on a quiet background): a *causal* 2 ms RMS envelope (every point uses
  only the samples before it, so a click exactly on a frame boundary is not pulled into the previous frame); an onset is
  the first sample where the envelope exceeds ``threshold`` AND ``ratio`` times its minimum over the previous
  ``lookback_ms``; successive onsets are at least ``min_gap_ms`` apart.
* ``'flux'`` (music with sustained sound under the hits): log-compressed STFT, half-wave rectified spectral flux,
  adaptive threshold (running median + ``delta``), local-maximum picking, then the time is refined to the first sample of the
  hit inside the picked window.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import warnings
import wave
from pathlib import Path

import numpy as np

__all__ = ['read_wav', 'onsets', 'beats_to_frames', 'key_on_beats', 'amplitude', 'key_amplitude', 'band_edges', 'spectrum',
           'spectrum_layer', 'attach', 'mixdown', 'mux', 'ffmpeg_path', 'relativize', 'save']

# Defaults of Blender's Sound to Samples operator (seconds / Hz); `high` >= the file's sample rate means "no low-pass".
ATTACK, RELEASE, NATIVE_HIGH = 0.005, 0.2, 100000.0
# Blender's default sigma of the SMOOTH F-curve modifier (relative to the filter width).
SMOOTH_SIGMA = 0.33
# Spectrum analysis window (ms). Taken from AE's Audio Spectrum "Audio Duration" default as remembered (estimated).
SPECTRUM_WINDOW_MS = 90.0
# Gap between spectrum bars as a fraction of the bar pitch (estimated: looks like AE's thin bars at 32-64 bands).
SPECTRUM_GAP = 0.25


# ---------------------------------------------------------------- wav

def ffmpeg_path():
    """Path of the ffmpeg executable on PATH, or None."""
    return shutil.which('ffmpeg')


def read_wav(path):
    """WAV file -> ``(mono float32 array in -1..1, sample_rate)``. Integer PCM 8 / 16 / 24 / 32 bit is read with the
    standard library (channels averaged); a float WAV or another format is converted through ffmpeg when available."""
    try:
        x, sr = _read_pcm(path)
    except wave.Error:
        return _read_via_ffmpeg(path)
    return x.mean(1), sr


def _read_channels(path):
    """Audio file -> ``(float32 array (samples, channels) in -1..1, sample_rate)``. Integer PCM WAV with the standard library;
    anything else through Blender's audaspace (``aud``, inside Blender), else ffmpeg (mono only)."""
    try:
        return _read_pcm(path)
    except wave.Error:
        pass
    try:
        import aud
        s = aud.Sound(str(path))
        return np.asarray(s.data(), np.float32).reshape(-1, int(s.specs[1])), int(round(s.specs[0]))
    except ImportError:
        x, sr = _read_via_ffmpeg(path)
        return x[:, None], sr


def _read_pcm(path):
    with wave.open(str(path), 'rb') as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 1:
        a = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 2:
        a = np.frombuffer(raw, '<i2').astype(np.float32) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        a = v.astype(np.float32) / float(1 << 23)
    elif sw == 4:
        a = np.frombuffer(raw, '<i4').astype(np.float32) / float(1 << 31)
    else:
        raise ValueError(f'unsupported sample width {sw}')
    return a.reshape(-1, ch), sr


def _read_via_ffmpeg(path):
    ff = ffmpeg_path()
    if not ff:
        raise ValueError(f'{path}: not an integer-PCM WAV and ffmpeg is not available to convert it')
    r = subprocess.run([ff, '-v', 'error', '-i', str(path), '-f', 's16le', '-ac', '1', '-'], capture_output=True)
    if r.returncode != 0:
        raise ValueError(f'ffmpeg could not read {path}: {r.stderr.decode(errors="replace")[-300:]}')
    sr = _ffmpeg_rate(ff, path)
    return np.frombuffer(r.stdout, '<i2').astype(np.float32) / 32768.0, sr


def _ffmpeg_rate(ff, path):
    r = subprocess.run([ff, '-i', str(path)], capture_output=True)
    import re
    m = re.search(r'(\d+) Hz', r.stderr.decode(errors='replace'))
    return int(m.group(1)) if m else 44100


# ---------------------------------------------------------------- onsets

def _sliding_min(x, n):
    """min of x over the n samples BEFORE each index (not including it); +inf for the first sample."""
    out = np.full(len(x), np.inf, np.float32)
    if n < 1 or len(x) < 2:
        return out
    pad = np.concatenate([np.full(n, np.inf, np.float32), x[:-1]])
    step = 1 << 16
    for s in range(0, len(x), step):
        seg = pad[s:s + step + n - 1]
        w = np.lib.stride_tricks.sliding_window_view(seg, n)
        out[s:s + len(w)] = w.min(1)[:len(x) - s]
    return out


def _min_gap(idx, gap):
    keep, last = [], -10 ** 18
    for i in idx:
        if i - last >= gap:
            keep.append(i)
            last = i
    return np.asarray(keep, np.int64)


def _onsets_energy(x, sr, window_ms, threshold, ratio, lookback_ms, min_gap_ms):
    w = max(1, int(round(sr * window_ms / 1000.0)))
    c = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    idx = np.arange(len(x))
    lo = np.maximum(idx - w + 1, 0)
    env = np.sqrt((c[idx + 1] - c[lo]) / (idx + 1 - lo)).astype(np.float32)        # causal: samples <= n only
    step = max(1, int(round(sr / 4000)))                                        # 0.25 ms grid for the look-back minimum
    env_d = env[::step]
    pmin = _sliding_min(env_d, max(1, int(round(lookback_ms / 1000.0 * sr / step))))
    pmin_full = np.repeat(pmin, step)[:len(env)]
    cand = np.flatnonzero((env > threshold) & (env > ratio * pmin_full))
    # the look-back minimum of the 0.25 ms grid is known from the previous grid point on; fine for hits (>= 1 ms rise)
    sel = _min_gap(cand, int(round(sr * min_gap_ms / 1000.0)))
    return sel / float(sr), env[sel] if len(sel) else np.zeros(0, np.float32)


def _onsets_flux(x, sr, n_fft, hop, delta, median_ms, min_gap_ms, gamma, refine):
    if len(x) < n_fft:
        return np.zeros(0), np.zeros(0)
    win = np.hanning(n_fft).astype(np.float32)
    starts = np.arange(0, len(x) - n_fft + 1, hop)
    fr = np.stack([x[s:s + n_fft] * win for s in starts])
    mag = np.log1p(gamma * np.abs(np.fft.rfft(fr, axis=1)))
    flux = np.maximum(mag[1:] - mag[:-1], 0).sum(1)
    flux = np.concatenate([[0.0], flux])
    flux = flux / (flux.max() + 1e-12)
    k = max(3, int(round(median_ms / 1000.0 * sr / hop)) | 1)
    padf = np.pad(flux, (k // 2, k // 2), mode='edge')
    med = np.median(np.lib.stride_tricks.sliding_window_view(padf, k), axis=1)
    thr = med + delta
    pk = [i for i in range(len(flux)) if flux[i] > thr[i] and flux[i] >= flux[max(0, i - 2):i + 3].max()]
    out_t, out_s = [], []
    for i in pk:
        centre = starts[i] + n_fft // 2
        if refine:
            a, b = max(0, centre - n_fft), min(len(x), centre + n_fft // 2)
            seg = np.abs(np.diff(x[a:b], prepend=x[a]))        # first difference: a sustained low tone drops out
            hit = np.flatnonzero(seg >= 0.2 * seg.max())
            t = (a + (hit[0] if len(hit) else 0)) / sr
        else:
            t = centre / sr
        out_t.append(t)
        out_s.append(flux[i])
    out_t, out_s = np.asarray(out_t), np.asarray(out_s)
    if len(out_t):
        keep = _min_gap(np.round(out_t * sr).astype(np.int64), int(round(sr * min_gap_ms / 1000.0)))
        sel = np.isin(np.round(out_t * sr).astype(np.int64), keep)
        out_t, out_s = out_t[sel], out_s[sel]
    return out_t, out_s


def onsets(wav, method='energy', *, window_ms=2.0, threshold=0.05, ratio=6.0, lookback_ms=60.0, min_gap_ms=80.0,
           n_fft=1024, hop=256, delta=0.08, median_ms=300.0, gamma=100.0, refine=True, start=0.0, end=None,
           return_strength=False):
    """Onset times in seconds (sorted list of floats) of a WAV file (path) or of ``(samples, sample_rate)``.

    method='energy': see the module doc. `window_ms` RMS window, `threshold` absolute envelope level (full scale = 1),
    `ratio` rise over the minimum of the previous `lookback_ms`, `min_gap_ms` dead time after an onset.
    method='flux': `n_fft` / `hop` STFT samples, `delta` margin over the running median (`median_ms` long) of the
    normalised flux, `gamma` log compression, `refine` snaps the time to the first sample of the hit; `min_gap_ms` as above.
    `start` / `end` (seconds) restrict the search; the returned times stay relative to the file start.
    return_strength=True returns ``(times, strengths)`` (envelope level for 'energy', normalised flux for 'flux')."""
    if isinstance(wav, (str, Path)):
        x, sr = read_wav(wav)
    else:
        x, sr = np.asarray(wav[0], np.float32), int(wav[1])
    a = int(round(start * sr))
    b = len(x) if end is None else int(round(end * sr))
    seg = x[a:b]
    if method == 'energy':
        t, s = _onsets_energy(seg, sr, window_ms, threshold, ratio, lookback_ms, min_gap_ms)
    elif method == 'flux':
        t, s = _onsets_flux(seg, sr, n_fft, hop, delta, median_ms, min_gap_ms, gamma, refine)
    else:
        raise ValueError("method must be 'energy' or 'flux'")
    t = [float(v) + a / sr for v in t]
    return (t, [float(v) for v in s]) if return_strength else t


def beats_to_frames(times, fps, frame_start=1, latency=0.0, frame_end=None, unique=True):
    """Seconds -> scene frames: ``frame_start + floor((t + latency) * fps)`` (a tiny epsilon keeps times that are an exact
    multiple of 1/fps on that frame). `latency` (seconds, may be negative) shifts the beats, e.g. to hit slightly ahead of the
    sound. Beats before `frame_start` or after `frame_end` are dropped; `unique` merges beats that land on the same frame."""
    out = []
    for t in times:
        f = int(frame_start + math.floor((float(t) + latency) * fps + 1e-6))
        if f < frame_start or (frame_end is not None and f > frame_end):
            continue
        if unique and out and out[-1] == f:
            continue
        out.append(f)
    return out


# ---------------------------------------------------------------- keys

def key_on_beats(target, prop, beats, values, *, fps=None, frame_start=1, frame_end=None, mode='cut', rest=0.0, length=6,
                 curve='ease-out', initial=None, latency=0.0, in_frames=False):
    """Key `prop` of `target` on every beat. `target`: a core Layer / object / ID / node socket (``prop='default_value'``;
    a layer's opacity is ``layer.opacity_socket``), as `anim.ease`. `beats`: onset times in seconds (`audio.onsets`), or scene
    frames with ``in_frames=True``. `fps` defaults to the current scene's.

    values : one value (number, or tuple for array properties such as ``location``) used on every beat, or a LIST of values
             used in turn (cycled): ``[0.0, 1.0]`` alternates. (A single array value is a tuple, not a list.)
    mode='cut'   : hard cut (constant interpolation): the value changes on the beat frame and holds until the next beat.
                   `initial` (optional) is keyed at `frame_start` when the first beat comes later, otherwise the property
                   shows the first beat's value from the start.
    mode='pulse' : each beat jumps to its value (the peak) and falls back to `rest` over `length` frames with the CSS easing
                   `curve` (`anim.PRESETS`, a cubic-bezier tuple, ``'linear'``); a pulse is shortened when the next beat is
                   closer than `length` frames, so it always ends one frame before the next beat. `rest` is also the
                   value before the first beat.
    Returns the list of scene frames that were keyed as beats."""
    from . import anim, core
    import bpy
    sc = bpy.context.scene
    if fps is None:
        fps = sc.render.fps / sc.render.fps_base
    if frame_end is None:
        frame_end = sc.frame_end
    if in_frames:
        fr = sorted({int(round(b + latency * fps)) for b in beats if frame_start <= b <= frame_end})
    else:
        fr = beats_to_frames(beats, fps, frame_start, latency, frame_end)
    if not fr:
        return []
    vals = list(values) if isinstance(values, list) else [values]
    if mode == 'cut':
        keys = []
        if initial is not None and fr[0] > frame_start:
            keys.append((frame_start, initial))
        keys += [(f, vals[i % len(vals)]) for i, f in enumerate(fr)]
        if len(keys) == 1:
            core.key(target, prop, keys[0][1], keys[0][0])
        else:
            anim.ease(target, prop, keys, 'step')
    elif mode == 'pulse':
        keys, curves = [], []
        if fr[0] > frame_start:
            keys.append((frame_start, rest))
            curves.append('step')
        for i, f in enumerate(fr):
            gap = (fr[i + 1] - f) if i + 1 < len(fr) else 10 ** 9
            ln = min(int(length), gap - 1)
            keys.append((f, vals[i % len(vals)]))
            if ln >= 1:
                curves.append(curve)
                keys.append((f + ln, rest))
                curves.append('step')
            else:
                curves.append('step')
        if len(keys) == 1:
            core.key(target, prop, keys[0][1], keys[0][0])
        else:
            anim.ease(target, prop, keys, curves[:-1])
    else:
        raise ValueError("mode must be 'cut' or 'pulse'")
    return fr


# ---------------------------------------------------------------- amplitude (AE: Keyframe Assistant > Convert Audio to Keyframes)

def _signal(wav):
    """A path or ``(samples, rate)`` (samples 1-D, or (n, channels)) -> ``((n, channels) float32, rate)``."""
    if isinstance(wav, (str, Path)):
        return _read_channels(wav)
    a = np.asarray(wav[0], np.float32)
    return (a[:, None] if a.ndim == 1 else a), int(wav[1])


def _pick(x, channel):
    """(n, channels) -> mono: 'both' = mean of the channels, 'left' = the first, 'right' = the second (a mono file: its only one)."""
    if channel == 'both':
        return x.mean(1)
    if channel == 'left':
        return x[:, 0]
    if channel == 'right':
        return x[:, min(1, x.shape[1] - 1)]
    raise ValueError("channel must be 'both', 'left' or 'right'")


def _frame_list(n_samples, sr, fps, frame_start, frame_end):
    """Scene frames frame_start..frame_end; frame_end None = the last frame the audio reaches."""
    if frame_end is None:
        frame_end = frame_start + max(1, int(math.ceil(n_samples / sr * fps - 1e-9))) - 1
    if frame_end < frame_start:
        raise ValueError('frame_end < frame_start')
    return np.arange(int(frame_start), int(frame_end) + 1)


def _temp_wav(x, sr):
    """Mono float samples -> a 16-bit PCM WAV in the temp folder (the caller deletes it)."""
    fd, p = tempfile.mkstemp(prefix='k2d_audio_', suffix='.wav')
    os.close(fd)
    with wave.open(p, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(np.round(np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
    return p


def _smooth_kernel(width, sigma):
    """Weights for offsets -width..width of Blender's SMOOTH F-curve modifier (and Graph Editor > Smooth (Gaussian)):
    exp(-(i / width)^2 / (2 sigma^2)), normalised to sum 1."""
    i = np.arange(int(width) + 1) / float(width)
    k = np.exp(-i * i / (2.0 * sigma * sigma))
    k /= k[0] + 2.0 * k[1:].sum()
    return np.concatenate([k[:0:-1], k])


def _smooth(v, width, sigma=SMOOTH_SIGMA):
    """What Blender's SMOOTH F-curve modifier (filter_width = `width`, `sigma`) gives on a curve keyed on every frame with
    values `v` (1-D, or (frames, bands)): sum_i k(i) v(f + i), the curve held constant before the first / after the last key."""
    v = np.asarray(v, np.float64)
    width = int(width or 0)
    if width <= 0:
        return v
    if not sigma > 0:
        raise ValueError('smooth_sigma must be > 0')
    k = _smooth_kernel(width, sigma)
    pad = np.pad(v, [(width, width)] + [(0, 0)] * (v.ndim - 1), mode='edge')
    if v.ndim == 1:
        return np.convolve(pad, k, mode='valid')
    return np.stack([np.convolve(pad[:, j], k, mode='valid') for j in range(v.shape[1])], 1)


_NEEDS_WINDOW = ("audio method='native' needs Blender with a window (the UI, or blender -b with the default startup, as "
                 "tools/run.py and the farm start it); outside Blender or without a window use method='rms' or 'peak'")
# Graph Editor channel filters that could hide the throwaway curve: set for the call, put back after.
_DS_SHOW_ALL = {'show_only_selected': False, 'show_hidden': True, 'filter_text': '', 'use_filter_invert': False,
                'show_only_errors': False, 'filter_collection': None, 'show_transforms': True}


def _native_env(path, fps, low=0.0, high=NATIVE_HIGH, attack=ATTACK, release=RELEASE, threshold=0.0):
    """Blender's own Sound to Samples (``bpy.ops.graph.sound_to_samples``, audaspace) run on a throwaway F-curve in a throwaway
    scene: returns the envelope read at t = i / fps, i = 0, 1, ... (one value per sample point, mono mix of the file).

    The operator wants a Graph Editor that lists the curve: the largest area of the current window is switched to one in
    F-Curve mode with its channel filters cleared (`_DS_SHOW_ALL`) for the call, and the window shows the throwaway scene
    meanwhile. Afterwards the filters, the editor mode, the area type, the window's scene and its view layer are put back
    and the throwaway data is removed (also when the call fails), so nothing of the user's file or UI is changed."""
    try:
        import bpy
    except ImportError:
        raise RuntimeError(_NEEDS_WINDOW) from None
    wm = bpy.context.window_manager
    win = bpy.context.window or (wm.windows[0] if wm.windows else None)
    if win is None or win.screen is None or not win.screen.areas:
        raise RuntimeError(_NEEDS_WINDOW)
    area = max(win.screen.areas, key=lambda a: a.width * a.height)
    old_scene, old_vl, old_type = win.scene, win.view_layer, area.type
    tmp = ob = act = space = old_mode = ds = None
    saved = {}
    try:
        tmp = bpy.data.scenes.new('k2d_sound_bake')
        fps_i = max(1, int(round(fps)))
        tmp.render.fps, tmp.render.fps_base = fps_i, fps_i / float(fps)
        ob = bpy.data.objects.new('k2d_sound_bake', None)
        tmp.collection.objects.link(ob)
        ob['k2d_level'] = 0.0
        ob.keyframe_insert('["k2d_level"]', frame=1)
        act = ob.animation_data.action
        fc = next(iter(_fcurves_of(act)), None)
        if fc is None:
            raise RuntimeError('audio native: no F-curve found on the throwaway action (this Blender has no layered actions?)')
        fc.select = True
        win.scene = tmp
        # Setting area.type resets a Graph Editor to F-Curve mode: remember the mode of the area's own one (e.g. Drivers) first
        old_space = next((s for s in area.spaces if s.type == 'GRAPH_EDITOR'), None)
        old_mode = old_space.mode if old_space is not None else None
        area.type = 'GRAPH_EDITOR'
        space = area.spaces.active
        space.mode = 'FCURVES'
        ds = space.dopesheet
        for k, v in _DS_SHOW_ALL.items():
            if hasattr(ds, k):
                saved[k] = getattr(ds, k)
                setattr(ds, k, v)
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
            r = bpy.ops.graph.sound_to_samples(filepath=str(Path(path).resolve()), low=float(low), high=float(high),
                                               attack=float(attack), release=float(release), threshold=float(threshold))
        if 'FINISHED' not in r:
            raise RuntimeError(f'graph.sound_to_samples returned {r}')
        pts = sorted((p.co[0], p.co[1]) for p in fc.sampled_points)
        if not pts and len(fc.keyframe_points):         # the operator left the curve's key alone: it never saw the curve
            raise RuntimeError('graph.sound_to_samples did not bake the throwaway curve (the Graph Editor did not list it); '
                               "use method='rms' or 'peak'")
        return np.array([v for _, v in pts], np.float64)
    finally:
        for k, v in saved.items():
            setattr(ds, k, v)
        area.type = old_type                            # first: it would reset the editor's mode again
        if space is not None and old_mode is not None and space.mode != old_mode:
            space.mode = old_mode
        if win.scene != old_scene:
            win.scene = old_scene
        if old_vl is not None and win.view_layer != old_vl:
            win.view_layer = old_vl
        if ob is not None:
            bpy.data.objects.remove(ob)
        if act is not None:
            bpy.data.actions.remove(act)
        if tmp is not None:
            bpy.data.scenes.remove(tmp)


def _fcurves_of(action):
    for layer in getattr(action, 'layers', ()):
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def _native_frames(env, frames, frame_start):
    """Envelope samples at t = i / fps -> one value per frame, read at the END of the frame (i = f - frame_start + 1), so a
    frame shows the sound played during it. The last partly covered frame takes the last sample; past the audio: 0."""
    i = np.asarray(frames) - frame_start + 1
    out = np.zeros(len(i))
    ok = (i >= 0) & (i < len(env))
    out[ok] = env[i[ok]]
    if len(env):
        out[i == len(env)] = env[-1]
    return out


def _native_levels(x, sr, path, channel, fps, frames, frame_start, bands, attack, release, threshold):
    """One native envelope per (low, high) band, mapped to frames -> (frames, len(bands)). A stereo file with
    channel='both' goes to audaspace as it is (it mixes L + R; divided by 2 here); otherwise a temporary mono WAV."""
    if path is not None and channel == 'both' and x.shape[1] <= 2:
        src, div, tmp = str(path), float(x.shape[1]), None
    else:
        tmp = src = _temp_wav(_pick(x, channel), sr)
        div = 1.0
    try:
        return np.stack([_native_frames(_native_env(src, fps, lo, hi, attack, release, threshold) / div, frames, frame_start)
                         for lo, hi in bands], 1)
    finally:
        if tmp:
            os.remove(tmp)


def _window_bounds(frames, frame_start, fps, sr, window_ms):
    """Sample ranges [a, b) of each frame's window: the frame's own span (window_ms None) or window_ms centred on its middle."""
    t0 = (np.asarray(frames, np.float64) - frame_start) / fps
    if window_ms is None:
        a, b = np.round(t0 * sr), np.round((t0 + 1.0 / fps) * sr)
    else:
        c, half = (t0 + 0.5 / fps) * sr, float(window_ms) / 2000.0 * sr
        a, b = np.round(c - half), np.round(c + half)
    a = a.astype(np.int64)
    return a, np.maximum(b.astype(np.int64), a + 1)


def amplitude(wav, fps, channel='both', *, method='native', window_ms=None, smooth=0, smooth_sigma=SMOOTH_SIGMA,
              attack=ATTACK, release=RELEASE, low=0.0, high=NATIVE_HIGH, threshold=0.0, frame_start=1, frame_end=None):
    """One amplitude per frame (AE "Convert Audio to Keyframes"): numpy float array for frames frame_start..frame_end
    (default: up to the last frame the audio reaches). Full scale = 1. `wav`: a path or ``(samples, rate)``.

    method='native' (default; needs Blender): Blender's Sound to Samples, i.e. the peak envelope (`attack` / `release` s,
    optional `low` / `high` Hz band, `threshold`) read at the end of each frame. 'rms' / 'peak' (numpy): RMS / max |x| over
    the frame's span, or `window_ms` centred on the frame. `channel`: 'both' ((L + R) / 2), 'left', 'right'.
    `smooth` = n frames: Blender's SMOOTH F-curve modifier (filter width n, `smooth_sigma`) applied to the values."""
    x, sr = _signal(wav)
    frames = _frame_list(len(x), sr, fps, frame_start, frame_end)
    if method == 'native':
        path = wav if isinstance(wav, (str, Path)) else None
        v = _native_levels(x, sr, path, channel, fps, frames, frame_start, [(low, high)], attack, release, threshold)[:, 0]
    elif method in ('rms', 'peak'):
        s = _pick(x, channel)
        n = len(s)
        a, b = _window_bounds(frames, frame_start, fps, sr, window_ms)
        lo, hi = np.clip(a, 0, n), np.clip(b, 0, n)
        if method == 'rms':        # samples outside the audio count as silence
            c = np.concatenate([[0.0], np.cumsum(s.astype(np.float64) ** 2)])
            v = np.sqrt((c[hi] - c[lo]) / (b - a))
        else:
            ab = np.abs(s)
            v = np.array([float(ab[i:j].max()) if j > i else 0.0 for i, j in zip(lo, hi)])
    else:
        raise ValueError("method must be 'native', 'rms' or 'peak'")
    return _smooth(v, smooth, smooth_sigma)


def _key_frames(target, prop, frames, values, index=None):
    """Key `prop` of `target` to values[i] on frames[i] (LINEAR between frames); every component of an array property
    when `index` is None. Keys of that curve inside the frame range are replaced, keys outside it stay. Returns the F-curves.
    Writes the points in bulk on the curve `core.ensure_fcurve` gives (``core.key`` per key is O(n^2) for thousands of keys)."""
    from . import anim, core
    t = core.as_object(target)
    idb = t.id_data
    path = prop if t is idb else t.path_from_id(prop)
    cur = t.path_resolve(prop)
    comps = [int(index)] if index is not None else (list(range(len(cur))) if hasattr(cur, '__len__') else [0])
    frames = np.asarray(frames, np.float64)
    vals = np.asarray(values, np.float64)
    f0, f1 = float(frames[0]) - 1e-4, float(frames[-1]) + 1e-4
    out = []
    for c in comps:
        fc = core.ensure_fcurve(idb, path, c)
        kps = fc.keyframe_points
        if all(f0 <= k.co[0] <= f1 for k in kps):
            kps.clear()
        else:
            for kp in reversed([k for k in kps if f0 <= k.co[0] <= f1]):
                kps.remove(kp, fast=True)
        start = len(kps)
        kps.add(len(frames))
        co = np.empty(2 * len(kps), np.float32)
        kps.foreach_get('co', co)
        co[2 * start::2], co[2 * start + 1::2] = frames, vals
        kps.foreach_set('co', co)
        for j in range(start, len(kps)):
            kps[j].interpolation = 'LINEAR'
        fc.update()
        out.append(fc)
    if anim._STORE in idb:            # forget CSS curves recorded by anim for keys this range replaced
        data = json.loads(idb[anim._STORE])
        rec = {k: v for k, v in data.get(path, {}).items() if not f0 <= float(k) <= f1}
        if rec:
            data[path] = rec
        else:
            data.pop(path, None)
        idb[anim._STORE] = json.dumps(data)
    return out


def _check_smooth(width, sigma):
    """Raise before anything is keyed when Blender's SMOOTH modifier would clamp `width` / `sigma` (its numbers would then
    differ from `amplitude` / `spectrum`)."""
    if int(width or 0) <= 0:
        return
    import bpy
    p = bpy.types.FModifierSmooth.bl_rna.properties
    fw, sg = p['filter_width'], p['sigma']
    if not (fw.hard_min <= int(width) <= fw.hard_max and sg.hard_min - 1e-6 <= float(sigma) <= sg.hard_max):
        raise ValueError(f"smooth={width} / smooth_sigma={sigma} outside Blender's SMOOTH modifier range (filter width "
                         f"{fw.hard_min}..{fw.hard_max} frames, sigma {sg.hard_min:g}..{sg.hard_max:g})")


def _set_smooth(fc, width, sigma):
    """Replace the SMOOTH modifier of `fc` (none when width is 0)."""
    for m in [m for m in fc.modifiers if m.type == 'SMOOTH']:
        fc.modifiers.remove(m)
    if int(width or 0) > 0:
        m = fc.modifiers.new('SMOOTH')
        m.filter_width = int(width)
        m.sigma = float(sigma)


def key_amplitude(target, prop, wav, *, scale=1.0, offset=0.0, index=None, channel='both', method='native', fps=None,
                  frame_start=1, frame_end=None, window_ms=None, smooth=0, smooth_sigma=SMOOTH_SIGMA, attack=ATTACK,
                  release=RELEASE, low=0.0, high=NATIVE_HIGH, threshold=0.0):
    """Key ``offset + scale * amplitude`` on every frame frame_start..frame_end (default: the scene's end) of `prop` of
    `target` (a Layer / object / ID / node socket with ``prop='default_value'``, as `key_on_beats`; an array property such
    as ``'scale'`` gets every component, or only `index`). Keys are LINEAR; old keys of the curve inside the range are
    replaced. `smooth` > 0 adds Blender's SMOOTH F-curve modifier (filter width `smooth` frames, `smooth_sigma`), so the
    smoothing stays editable in the Graph Editor. Analysis parameters as `amplitude`. Returns the keyed F-curves."""
    from . import anim
    import bpy
    _check_smooth(smooth, smooth_sigma)
    sc = bpy.context.scene
    if fps is None:
        fps = sc.render.fps / sc.render.fps_base
    if frame_end is None:
        frame_end = sc.frame_end
    raw = amplitude(wav, fps, channel, method=method, window_ms=window_ms, smooth=0, attack=attack, release=release,
                    low=low, high=high, threshold=threshold, frame_start=frame_start, frame_end=frame_end)
    fcs = _key_frames(target, prop, np.arange(frame_start, frame_end + 1), offset + scale * raw, index)
    for fc in fcs:
        _set_smooth(fc, smooth, smooth_sigma)
    anim._record_proc(target, {'fn': 'audio.key_amplitude', 'prop': prop, 'index': index,
                               'wav': str(wav) if isinstance(wav, (str, Path)) else '(samples)', 'channel': channel,
                               'method': method, 'scale': scale, 'offset': offset, 'frames': [frame_start, frame_end],
                               'smooth': smooth})
    return fcs


# ---------------------------------------------------------------- spectrum (AE: Generate > Audio Spectrum)

def band_edges(bands=32, freq_range=(20.0, 16000.0), scale='log'):
    """The ``bands + 1`` band edges in Hz: geometric steps (scale='log') or equal steps ('linear') over `freq_range`."""
    lo, hi = float(freq_range[0]), float(freq_range[1])
    if not 0 < lo < hi or int(bands) < 1:
        raise ValueError('need bands >= 1 and 0 < freq_range[0] < freq_range[1]')
    if scale == 'log':
        return np.geomspace(lo, hi, int(bands) + 1)
    if scale == 'linear':
        return np.linspace(lo, hi, int(bands) + 1)
    raise ValueError("scale must be 'log' or 'linear'")


def _stft_bands(x, sr, fps, frames, frame_start, edges, window_ms):
    """Per frame: Hann window of `window_ms` centred on the frame's middle (zero padded x4), magnitude scaled so a full-scale
    sine reads 1; per band the largest bin inside it (a band narrower than a bin reads the spectrum at its centre)."""
    n = len(x)
    nb = len(edges) - 1
    if n == 0:                                          # no audio: every band of every frame is silent
        return np.zeros((len(frames), nb))
    L = max(16, int(round(window_ms / 1000.0 * sr)))
    n_fft = 1 << int(math.ceil(math.log2(4 * L)))
    win = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(L) / L)
    norm = 2.0 / win.sum()
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    sel =[np.flatnonzero((freqs >= edges[k]) & (freqs < edges[k + 1])) for k in range(nb)]
    cpos = np.clip(np.sqrt(edges[:-1] * edges[1:]) * n_fft / sr, 0, len(freqs) - 1)
    c0 = np.floor(cpos).astype(np.int64)
    c1 = np.minimum(c0 + 1, len(freqs) - 1)
    cw = cpos - c0
    start = np.round((np.asarray(frames) - frame_start + 0.5) / fps * sr - L / 2).astype(np.int64)
    out = np.zeros((len(frames), nb))
    step = 64
    for s in range(0, len(frames), step):
        idx = start[s:s + step, None] + np.arange(L)
        seg = np.where((idx >= 0) & (idx < n), x[np.clip(idx, 0, max(n - 1, 0))], 0.0) * win
        mag = np.abs(np.fft.rfft(seg, n_fft, axis=1)) * norm
        mid = mag[:, c0] * (1 - cw) + mag[:, c1] * cw
        for k in range(nb):
            out[s:s + step, k] = np.maximum(mag[:, sel[k]].max(1), mid[:, k]) if len(sel[k]) else mid[:, k]
    out[:, edges[:-1] >= sr / 2] = 0.0
    return out


def spectrum(wav, fps, bands=32, freq_range=(20.0, 16000.0), scale='log', *, channel='both', method='fft',
             window_ms=SPECTRUM_WINDOW_MS, db_floor=None, smooth=0, smooth_sigma=SMOOTH_SIGMA, attack=ATTACK, release=RELEASE,
             frame_start=1, frame_end=None):
    """Level of each frequency band on each frame (AE "Audio Spectrum"): numpy array (frames, bands), frames
    frame_start..frame_end (default: up to the last frame the audio reaches). Bands: `band_edges(bands, freq_range, scale)`.

    method='fft' (default): short-time Fourier transform, Hann window `window_ms` centred on the frame's middle; a band's
    level is its strongest bin, a full-scale sine = 1. method='native' (needs Blender): one Sound to Samples per band
    (Blender's low / high pass at the band edges, then the envelope, `attack` / `release` s): the classic
    Blender visualiser; its filters are broad, so neighbouring bands rise too.
    `db_floor` (e.g. -60): levels as dB, db_floor..0 dBFS -> 0..1 (lifts quiet high bands); None = linear.
    `smooth` / `smooth_sigma`: Blender's SMOOTH F-curve modifier along time, per band (see `amplitude`)."""
    x, sr = _signal(wav)
    frames = _frame_list(len(x), sr, fps, frame_start, frame_end)
    edges = band_edges(bands, freq_range, scale)
    if method == 'fft':
        lv = _stft_bands(_pick(x, channel), sr, fps, frames, frame_start, edges, float(window_ms))
    elif method == 'native':
        lv = _native_levels(x, sr, wav if isinstance(wav, (str, Path)) else None, channel, fps, frames, frame_start,
                            list(zip(edges[:-1], edges[1:])), attack, release, 0.0)
    else:
        raise ValueError("method must be 'fft' or 'native'")
    if db_floor is not None:
        if db_floor >= 0:
            raise ValueError('db_floor must be negative (dBFS), e.g. -60')
        lv = np.clip((20.0 * np.log10(np.maximum(lv, 1e-12)) - db_floor) / -float(db_floor), 0.0, 1.0)
    return _smooth(lv, smooth, smooth_sigma)


SIDES = ('up', 'down', 'both')


def _spectrum_group(n, side):
    """``blender2dkits.audio_spectrum.<n>.<side>``: multiplies Alpha by the vertical coverage of the bar the pixel's column
    belongs to. Inputs: Alpha, Max H (px of level 1), Gain, X (left edge of band 1, px), Pitch (px per band), Base (px: the
    bottom for 'up', the top for 'down', the middle for 'both'), Rest X / Rest Y (the layer plane's centre: the pixel is
    taken in the layer's rest frame, so moving / scaling the layer carries the bars), Band 1..n (levels). The bar of band k
    spans Base - level * Gain * Max H .. Base ('up'), Base .. Base + h ('down'), Base -+ h / 2 ('both'), with exact 1 px
    box coverage at its moving end. The side is fixed in the group (not keyable)."""
    import bpy
    from . import core
    name = f'blender2dkits.audio_spectrum.{n}.{side}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    specs = [('Alpha', 1.0, 0.0, 1.0), ('Max H', 100.0, 0.0, 1e5), ('Gain', 1.0, 0.0, 1e3), ('X', 0.0, -1e5, 1e5),
             ('Pitch', 10.0, 1e-3, 1e5), ('Base', 0.0, -1e5, 1e5), ('Rest X', 0.0, -1e5, 1e5), ('Rest Y', 0.0, -1e5, 1e5)]
    specs += [(f'Band {k + 1}', 0.0, 0.0, 1e3) for k in range(n)]
    for nm, d, lo, hi in specs:
        s = t.interface.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.default_value, s.min_value, s.max_value = d, lo, hi
    t.interface.new_socket(name='Alpha', in_out='OUTPUT', socket_type='NodeSocketFloat')
    i = t.nodes.new('NodeGroupInput').outputs
    go = t.nodes.new('NodeGroupOutput')
    g = core.Graph(t)
    sep = g.node('ShaderNodeSeparateXYZ')
    t.links.new(g.node('ShaderNodeTexCoord').outputs['Object'], sep.inputs[0])
    px = g.op('ADD', i['Rest X'], g.op('MULTIPLY', sep.outputs[0], 1 / core.S))
    py = g.op('ADD', i['Rest Y'], g.op('MULTIPLY', sep.outputs[1], -1 / core.S))
    idx = g.op('FLOOR', g.op('DIVIDE', g.op('SUBTRACT', px, i['X']), i['Pitch']))
    level = i['Band 1']
    for k in range(1, n):            # level = Band (idx + 1): a chain of float mixes switched by idx > k - 0.5
        m = g.node('ShaderNodeMix')
        m.data_type = 'FLOAT'
        t.links.new(g.op('GREATER_THAN', idx, k - 0.5), m.inputs['Factor'])
        t.links.new(level, m.inputs['A'])
        t.links.new(i[f'Band {k + 1}'], m.inputs['B'])
        level = m.outputs['Result']
    h = g.op('MULTIPLY', g.op('MAXIMUM', g.op('MULTIPLY', level, i['Gain']), 0.0), i['Max H'])
    if side == 'up':
        lo, hi = g.op('SUBTRACT', i['Base'], h), i['Base']
    elif side == 'down':
        lo, hi = i['Base'], g.op('ADD', i['Base'], h)
    else:
        half = g.op('MULTIPLY', h, 0.5)
        lo, hi = g.op('SUBTRACT', i['Base'], half), g.op('ADD', i['Base'], half)
    top = g.op('MINIMUM', g.op('ADD', py, 0.5), hi)
    bot = g.op('MAXIMUM', g.op('SUBTRACT', py, 0.5), lo)
    cov = g.op('SUBTRACT', top, bot)
    cov.node.use_clamp = True
    t.links.new(g.op('MULTIPLY', i['Alpha'], cov), go.inputs[0])
    g.arrange()
    return t


def spectrum_layer(name, wav, rect, bands=32, *, color='#ffffff', gap=SPECTRUM_GAP, side='up', max_height=None, gain=1.0,
                   freq_range=(20.0, 16000.0), scale='log', channel='both', method='fft', window_ms=SPECTRUM_WINDOW_MS,
                   db_floor=None, smooth=0, smooth_sigma=SMOOTH_SIGMA, attack=ATTACK, release=RELEASE, fps=None,
                   frame_start=1, frame_end=None, z=1, opacity=1.0, blend='normal', collection=None, blur=None, soft=None,
                   effects=None):
    """Bars that jump with the music (AE "Audio Spectrum", digital bars): `bands` bars side by side across
    ``rect = (x, y, w, h)`` px, one per frequency band, their heights keyed on every frame frame_start..frame_end (default:
    the scene's end) from `spectrum` (all analysis parameters as there; `smooth` adds SMOOTH modifiers to the band curves).

    The bars are a `mask.bars_layer` (full-height bars, pitch w / bands, width pitch * (1 - gap), centred in their slot;
    `color` one colour or one per bar) and a ``blender2dkits.audio_spectrum.<bands>.<side>`` node group between its alpha
    and "Opacity" that cuts each bar to its band's level: inputs ``Band 1..n`` (keyed), ``Max H`` (px of level 1, default
    h), ``Gain`` (both keyable), side 'up' (from the bottom of rect), 'down' (from the top), 'both' (centred, AE's
    Side A & B). Levels above 1 / gain stop at the rect. Returns the `core.Layer` with ``.spectrum`` (the group node),
    ``.levels`` (the keyed array, frames x bands) and ``.frames``; the parameters are stored in ``obj['k2d_spectrum']``."""
    import bpy
    from . import core, mask
    if side not in SIDES:
        raise ValueError(f'side must be one of {SIDES}')
    _check_smooth(smooth, smooth_sigma)
    sc = bpy.context.scene
    if fps is None:
        fps = sc.render.fps / sc.render.fps_base
    if frame_end is None:
        frame_end = sc.frame_end
    n = int(bands)
    lv = spectrum(wav, fps, n, freq_range, scale, channel=channel, method=method, window_ms=window_ms, db_floor=db_floor,
                  smooth=0, attack=attack, release=release, frame_start=frame_start, frame_end=frame_end)
    x, y, w, h = map(float, rect)
    pitch = w / n
    bw = pitch * (1.0 - float(gap))
    rects = [(x + k * pitch + (pitch - bw) / 2, y, bw, h) for k in range(n)]
    L = mask.bars_layer(name, rects, color, z=z, opacity=opacity, blend=blend, collection=collection, blur=blur, soft=soft,
                        effects=effects)
    tree = L.material.mat.node_tree
    opa = tree.nodes['Opacity']
    src = opa.inputs[0].links[0].from_socket
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = _spectrum_group(n, side)
    node.name = node.label = 'Spectrum'
    node.location = (opa.location.x - 220, opa.location.y + 220)
    tree.links.new(src, node.inputs['Alpha'])
    tree.links.new(node.outputs['Alpha'], opa.inputs[0])
    t = L.obj.matrix_basis.translation
    base = {'up': y + h, 'down': y, 'both': y + h / 2}[side]
    for k, v in (('Max H', h if max_height is None else max_height), ('Gain', gain), ('X', x), ('Pitch', pitch),
                 ('Base', base), ('Rest X', t.x / core.S), ('Rest Y', -t.y / core.S)):
        node.inputs[k].default_value = float(v)
    frames = np.arange(frame_start, frame_end + 1)
    for k in range(n):
        for fc in _key_frames(node.inputs[f'Band {k + 1}'], 'default_value', frames, lv[:, k]):
            _set_smooth(fc, smooth, smooth_sigma)
    L.obj['k2d_spectrum'] = json.dumps({
        'wav': str(wav) if isinstance(wav, (str, Path)) else '(samples)', 'rect': [x, y, w, h], 'bands': n, 'side': side,
        'gap': gap, 'freq_range': [float(freq_range[0]), float(freq_range[1])], 'scale': scale, 'channel': channel,
        'method': method, 'window_ms': window_ms, 'db_floor': db_floor, 'smooth': smooth, 'smooth_sigma': smooth_sigma,
        'frames': [int(frame_start), int(frame_end)], 'group': node.node_tree.name})
    L.spectrum, L.levels, L.frames = node, lv, frames
    return L


# ---------------------------------------------------------------- sound strip, mixdown, mux

def attach(scene, wav, frame_start=1, *, name='audio', channel=1, volume=1.0, mute=False):
    """Add `wav` to the scene's sequencer as a sound strip starting at scene frame `frame_start`, so the .blend plays it and
    ``mixdown`` / a render to a video format includes it. Returns the strip (``strip.frame_final_duration`` is its length in
    scene frames). Several calls on different `channel`s mix."""
    import bpy
    sc = scene or bpy.context.scene
    path = str(Path(wav).resolve())
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    se = sc.sequence_editor_create()
    strip = se.strips.new_sound(name, filepath=path, channel=channel, frame_start=int(frame_start))
    strip.volume = float(volume)
    strip.mute = bool(mute)
    return strip


def mixdown(scene, out_wav, *, accuracy=1024):
    """Export the scene's sound strips (scene frame_start..frame_end) as a 16-bit PCM WAV, headless (no UI context needed).
    Returns the path."""
    import bpy
    sc = scene or bpy.context.scene
    Path(out_wav).parent.mkdir(parents=True, exist_ok=True)
    if bpy.context.window is not None and bpy.context.window.scene is not sc:
        bpy.context.window.scene = sc
    r = bpy.ops.sound.mixdown(filepath=str(Path(out_wav).resolve()), check_existing=False, container='WAV', codec='PCM',
                              accuracy=accuracy, format='S16')
    if 'FINISHED' not in r:
        raise RuntimeError(f'sound.mixdown returned {r}')
    return str(out_wav)


def _frame_pattern(frames):
    """Directory / pattern / first file of a PNG sequence -> (ffmpeg input pattern, start_number)."""
    import re
    p = Path(frames)
    if '%' in p.name:
        files = sorted(p.parent.glob(re.sub(r'%0?\d*d', '*', p.name)))
        if not files:
            raise FileNotFoundError(f'no files match {frames}')
        m = re.match(r'^(.*?)(\d+)(\.\w+)$', files[0].name)
        return str(p), int(m.group(2))
    d = p if p.is_dir() else p.parent
    files = sorted(f for f in d.iterdir() if f.suffix.lower() in ('.png', '.jpg', '.jpeg', '.exr', '.tif', '.tiff'))
    if p.is_file():
        files = [f for f in files if f.suffix == p.suffix]
    if not files:
        raise FileNotFoundError(f'no image files in {d}')
    m = re.match(r'^(.*?)(\d+)(\.\w+)$', files[0].name)
    if not m:
        raise ValueError(f'{files[0].name}: image files need a running number')
    nums = [int(re.match(r'^(.*?)(\d+)(\.\w+)$', f.name).group(2)) for f in files]
    if nums != list(range(nums[0], nums[0] + len(nums))):
        raise ValueError('image numbers are not consecutive; ffmpeg needs an unbroken run')
    return str(d / f'{m.group(1)}%0{len(m.group(2))}d{m.group(3)}'), nums[0]


def mux(frames, wav, out_mp4, fps=30, *, audio_offset=0.0, crf=16, preset='medium', pix_fmt='yuv420p',
        audio_bitrate='192k', overwrite=True):
    """Make an MP4 from a PNG sequence (or an existing video) plus a WAV, with ffmpeg.

    frames : a folder of numbered images (``F0001.png`` ...; the numbers must be an unbroken run), a pattern ``'out/F%04d.png'``,
             or a video file (its picture is copied, `fps` ignored). Audio time 0 meets the first image.
    audio_offset : seconds the sound is delayed (+) or started later in the file (-).
    The audio is padded or cut to the picture's length. H.264 (`crf`, `preset`, `pix_fmt`) + AAC (`audio_bitrate`).
    Returns the output path, or ``None`` (with a warning, nothing written) when ffmpeg is not on PATH."""
    ff = ffmpeg_path()
    if not ff:
        warnings.warn('audio.mux skipped: ffmpeg not found on PATH', RuntimeWarning)
        return None
    Path(out_mp4).parent.mkdir(parents=True, exist_ok=True)
    cmd = [ff, '-y' if overwrite else '-n', '-loglevel', 'error']
    fp = Path(frames)
    if fp.is_file() and fp.suffix.lower() in ('.mp4', '.mov', '.mkv', '.webm', '.avi'):
        cmd += ['-i', str(fp)]
        vcodec = ['-c:v', 'copy']
    else:
        pat, start = _frame_pattern(frames)
        cmd += ['-framerate', f'{fps:g}', '-start_number', str(start), '-i', pat]
        vcodec = ['-c:v', 'libx264', '-crf', str(crf), '-preset', preset, '-pix_fmt', pix_fmt, '-r', f'{fps:g}']
    cmd += ['-i', str(wav)]
    af = []
    if audio_offset > 0:
        af.append(f'adelay={int(round(audio_offset * 1000))}:all=1')
    elif audio_offset < 0:
        af.append(f'atrim=start={-audio_offset:.6f},asetpts=PTS-STARTPTS')
    af.append('apad')
    cmd += ['-map', '0:v:0', '-map', '1:a:0'] + vcodec + ['-c:a', 'aac', '-b:a', audio_bitrate, '-af', ','.join(af),
                                                           '-shortest', '-movflags', '+faststart', str(out_mp4)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('ffmpeg failed:\n' + r.stderr[-800:])
    return str(out_mp4)


# ---------------------------------------------------------------- saving

def relativize(blend_path):
    """Make the sound files' paths relative to the .blend written at `blend_path` (`core.save` leaves them absolute)."""
    import bpy
    base = Path(blend_path).resolve().parent
    for s in bpy.data.sounds:
        if s.filepath and not s.filepath.startswith('//'):
            try:
                s.filepath = bpy.path.relpath(str(Path(bpy.path.abspath(s.filepath)).resolve()), start=str(base))
            except ValueError:
                pass


def save(path):
    """Relativize sound and movie paths, then `core.save(path)`; returns the saved path."""
    from . import core, video
    relativize(path)
    video.relativize(path)
    return core.save(path)

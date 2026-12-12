"""blender2dkits.keyframe_check: audit real Blender scene / `.blend` F-Curves for motion kinks and missing animation.

Works inside Blender (`audit_scene`) and from plain Python (`audit_blend`, spawning a background Blender).
Replaces hand-written toy arrays fed to `velocity_continuity` with real `fc.evaluate(f)` inspection over
the resolved visible frame runs of every animated layer, group, and `.xform`/`.parallax` pivot empty.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import bpy
except ImportError:
    bpy = None

import numpy as np

if __package__:
    from .report import Report, Result, _result
else:  # The standalone check module imports the trajectory inspector.
    from report import Report, Result, _result

__all__ = ['motion_kinks', 'audit_scene', 'audit_blend', 'audit_report_exit', 'pre_render']

_CHANNEL_ALIASES = {
    'position': 'location',
    'rig.position': 'location',
    'rotation': 'rotation_euler',
    'rig.rotation': 'rotation_euler',
    'rig.scale': 'scale',
}
_DEFAULT_MIN_TRAVEL = {
    'location_px': 2.0,
    'location_bu': 0.02,
    'scale': 0.05,
    'rotation_euler': 1.0,
    'default': 0.02,
}
_DEFAULT_MIN_PEAK_SPEED = {
    'location_px': 0.5,
    'location_bu': 0.005,
    'scale': 0.002,
    'rotation_euler': 0.05,
    'default': 0.0,
}


def _norm_segments(segments):
    """Group segment specs into contiguous non-CONSTANT runs with join frames and segment metadata."""
    norm = []
    for s in segments:
        if isinstance(s, dict):
            a = float(s['start'] if 'start' in s else s['f0'])
            b = float(s['end'] if 'end' in s else s['f1'])
            interp = str(s.get('interpolation', '')).upper()
            curve_tag = s.get('curve')
            if not interp and str(curve_tag).lower() == 'step':
                interp = 'CONSTANT'
            elif not interp and str(curve_tag).lower() == 'linear':
                interp = 'LINEAR'
        else:
            a, b = float(s[0]), float(s[1])
            tag = str(s[2]) if len(s) > 2 else ''
            low = tag.lower()
            interp = 'CONSTANT' if low in ('constant', 'step') else ('LINEAR' if low == 'linear' else tag.upper())
            curve_tag = tag or None
        if b > a:
            norm.append({'start': a, 'end': b, 'interpolation': interp, 'curve': curve_tag})
    norm.sort(key=lambda x: (x['start'], x['end']))
    runs, cur = [], None
    for seg in norm:
        if seg['interpolation'] == 'CONSTANT':
            cur = None
            continue
        if cur is None or seg['start'] > cur['end'] + 1e-6:
            cur = {'start': seg['start'], 'end': seg['end'], 'segs': [seg], 'joins': []}
            runs.append(cur)
        else:
            cur['joins'].append(seg['start'])
            cur['end'] = max(cur['end'], seg['end'])
            cur['segs'].append(seg)
    return runs


def _split_kink_runs(p_all, f_all, segments):
    """Partition positions/frames into contiguous finite runs (honoring segment breaks and missing-frame gaps)."""
    runs = []
    if segments is not None:
        for sr in _norm_segments(segments):
            mask = (f_all >= sr['start'] - 1e-6) & (f_all <= sr['end'] + 1e-6) & np.isfinite(p_all)
            idx = np.flatnonzero(mask)
            if len(idx) < 4:
                continue
            dt_idx = np.diff(idx)
            dt_f = np.diff(f_all[idx])
            dt_med = float(np.median(dt_f[dt_f > 0])) if len(dt_f) else 1.0
            breaks = np.flatnonzero((dt_idx > 1) | (dt_f > 1.5 * dt_med + 1e-6)) + 1
            for sp in np.split(idx, breaks):
                if len(sp) >= 4:
                    runs.append((f_all[sp], p_all[sp], sr))
        return runs
    idx = np.flatnonzero(np.isfinite(p_all))
    if len(idx) < 4:
        return runs
    dt_f = np.diff(f_all[idx])
    dt_med = float(np.median(dt_f[dt_f > 0])) if len(dt_f) else 1.0
    breaks = np.flatnonzero((np.diff(idx) > 1) | (dt_f > 1.5 * dt_med + 1e-6)) + 1
    for sp in np.split(idx, breaks):
        if len(sp) >= 4:
            runs.append((f_all[sp], p_all[sp], None))
    return runs


def _scan_velocity_lobe(v_clean, av_clean, dt, idx0, step, sgn, hold_cap, eps, deliberate_hold_frames=8):
    """Walk outward from a valley along one same-direction lobe to find its active peak speed and lobe travel."""
    n_v = len(v_clean)
    best_v, best_m = 0.0, 0.0
    lobe_travel = 0.0
    seen_peak = False
    min_seen = av_clean[idx0]
    low_span = 0.0
    k = idx0
    while 0 <= k < n_v:
        val, mag = v_clean[k], av_clean[k]
        if val != 0.0 and np.sign(val) != sgn:
            break
        if mag <= hold_cap:
            low_span += float(dt[k])
            if low_span >= deliberate_hold_frames - 1e-6 and best_m <= hold_cap:
                break
        else:
            low_span = 0.0
        if mag < min_seen:
            min_seen = mag
        if mag > best_m:
            if seen_peak and mag > min_seen + max(eps, 0.05 * best_m):
                break
            best_m, best_v = mag, val
        elif best_m > 0 and mag < best_m - max(eps, 0.05 * best_m):
            seen_peak = True
            min_seen = min(min_seen, mag)
        lobe_travel += mag * float(dt[k])
        k += step
    return float(best_v), float(lobe_travel)


def _find_run_kinks(f, p, sr, *, speed_floor_ratio, reaccel_ratio, min_travel, cruise_dip_ratio,
                    min_peak_speed=0.0, deliberate_hold_frames=8):
    """Detect chained stop-reaccel kinks and cruise-join dips inside one continuous finite run."""
    if np.ptp(p) < min_travel:
        return []
    dt = np.diff(f)
    v = np.diff(p) / dt
    av = np.abs(v)
    v_glob = float(av.max())
    if v_glob <= 1e-12 or v_glob < min_peak_speed:
        return []
    eps = max(1e-9, 1e-5 * v_glob)
    v_clean = np.where(av <= eps, 0.0, v)
    av_clean = np.abs(v_clean)
    n_v = len(v_clean)
    hold_cap = speed_floor_ratio * v_glob
    joins = sr['joins'] if sr else []

    def snap(cand, alt):
        if joins:
            best = min(joins, key=lambda jf: min(abs(jf - cand), abs(jf - alt)))
            if min(abs(best - cand), abs(best - alt)) <= float(np.max(dt)) + 1e-6:
                return float(best)
        return float(cand)

    # 1. Local velocity valleys / flat troughs -> chained_stop_reaccel
    valleys = []
    i = 0
    while i < n_v:
        j = i
        while j + 1 < n_v and abs(av_clean[j + 1] - av_clean[i]) <= eps:
            j += 1
        if i > 0 and j + 1 < n_v and av_clean[i - 1] > av_clean[i] + eps and av_clean[j + 1] > av_clean[j] + eps:
            valleys.append((i, j))
        i = j + 1

    kinks = []
    for i0, i1 in valleys:
        jl, jr = i0 - 1, i1 + 1
        while jl >= 0 and v_clean[jl] == 0.0:
            jl -= 1
        while jr < n_v and v_clean[jr] == 0.0:
            jr += 1
        if jl < 0 or jr >= n_v:
            continue
        sl, sr_sgn = np.sign(v_clean[jl]), np.sign(v_clean[jr])
        if sl != sr_sgn or sl == 0.0:
            continue
        vb, trav_b = _scan_velocity_lobe(v_clean, av_clean, dt, i0 - 1, -1, sl, hold_cap, eps, deliberate_hold_frames)
        va, trav_a = _scan_velocity_lobe(v_clean, av_clean, dt, i1 + 1, +1, sr_sgn, hold_cap, eps, deliberate_hold_frames)
        m_b, m_a = abs(vb), abs(va)
        m_at = float(av_clean[i0:i1 + 1].min())
        if m_b <= eps or m_a <= eps or m_b < min_peak_speed or m_a < min_peak_speed:
            continue
        if min(trav_b, trav_a) < 0.5 * min_travel:
            continue
        near_zero = max(eps, 1e-4 * min(m_b, m_a))
        lo_h, hi_h = i0, i1
        while lo_h > 0 and av_clean[lo_h - 1] <= near_zero:
            lo_h -= 1
        while hi_h + 1 < n_v and av_clean[hi_h + 1] <= near_zero:
            hi_h += 1
        pause_span = float(f[hi_h + 1] - f[lo_h])
        if pause_span >= deliberate_hold_frames - 1e-6:
            continue
        if m_at <= speed_floor_ratio * m_b and m_at <= speed_floor_ratio * m_a and m_a >= reaccel_ratio * m_b and m_b >= 0.08 * v_glob:
            kframe = snap(f[i1 + 1], f[i0]) if abs(av_clean[i1 + 1] - m_at) >= abs(av_clean[i0 - 1] - m_at) else snap(f[i0], f[i1 + 1])
            kinks.append(dict(
                kind='chained_stop_reaccel', frame=kframe,
                v_before=float(vb), v_at=float(v[i0]), v_after=float(va),
                ratio_at_to_before=float(m_at / m_b), ratio_after_to_before=float(m_a / m_b),
                reason=f'same-direction speed dipped from {vb:.3g} to {v[i0]:.3g} then reaccelerated to {va:.3g}',
            ))

    # 2. Cruise join dips (deceleration dipping below subsequent LINEAR/constant cruise speed)
    checked_joins = set()

    def check_cruise(start_idx, v_cruise, join_frame, min_k=0):
        mc = abs(v_cruise)
        if mc <= eps or mc < min_peak_speed or start_idx < 2 or start_idx - 1 < min_k:
            return
        sgn = np.sign(v_cruise)
        hold_eps = max(eps, 1e-4 * max(mc, v_glob))
        k = start_idx - 1
        max_pre, peak_idx = 0.0, None
        zero_span = 0.0
        while k >= min_k and (v_clean[k] == 0.0 or np.sign(v_clean[k]) == sgn):
            if av_clean[k] <= hold_eps:
                zero_span += float(dt[k])
                if zero_span >= deliberate_hold_frames - 1e-6:
                    break
            else:
                zero_span = 0.0
            if av_clean[k] > max_pre:
                max_pre, peak_idx = av_clean[k], k
            k -= 1
        if peak_idx is None or peak_idx >= start_idx:
            return
        # Only inspect the deceleration window between the entry peak and the cruise start (never prior ease-in ramp-up).
        window = av_clean[peak_idx:start_idx]
        rel_min = int(np.argmin(window))
        min_idx = peak_idx + rel_min
        min_mag = float(window[rel_min])
        if max_pre >= 1.15 * mc and mc >= 0.02 * max_pre and min_mag < cruise_dip_ratio * mc and (mc - min_mag) > 0.05 * min_travel:
            jf = float(join_frame)
            checked_joins.add(jf)
            if not any(abs(x['frame'] - jf) <= 1.0 for x in kinks):
                vb_s = float(max_pre * sgn)
                kinks.append(dict(
                    kind='cruise_join_dip', frame=jf,
                    v_before=vb_s, v_at=float(v[min_idx]), v_after=float(v_cruise),
                    ratio_at_to_before=float(min_mag / max_pre), ratio_after_to_before=float(mc / max_pre),
                    reason=f'deceleration dipped to {v[min_idx]:.3g} (< {cruise_dip_ratio:g}x cruise {v_cruise:.3g}) before cruise',
                ))

    if sr is not None:
        for idx_seg in range(1, len(sr['segs'])):
            seg_next = sr['segs'][idx_seg]
            if seg_next.get('interpolation') == 'LINEAR':
                inext = np.flatnonzero((f[:-1] >= seg_next['start'] - 1e-6) & (f[1:] <= seg_next['end'] + 1e-6))
                if len(inext) >= 2:
                    min_k = 0
                    for prev_seg in reversed(sr['segs'][:idx_seg]):
                        if prev_seg.get('interpolation') == 'LINEAR':
                            iprev = np.flatnonzero((f[:-1] >= prev_seg['start'] - 1e-6) & (f[1:] <= prev_seg['end'] + 1e-6))
                            if len(iprev) >= 2 and abs(float(np.mean(v_clean[iprev]))) > eps:
                                min_k = int(iprev[-1]) + 1
                                break
                    check_cruise(int(inext[0]), float(np.mean(v_clean[inext])), seg_next['start'], min_k=min_k)
    else:
        i = 0
        prev_plat_end = 0
        while i < n_v:
            if av_clean[i] <= eps:
                i += 1
                continue
            sgn = np.sign(v_clean[i])
            j = i
            while j + 1 < n_v and np.sign(v_clean[j + 1]) == sgn:
                cand = v_clean[i:j + 2]
                mean_v = float(np.mean(cand))
                if np.max(np.abs(cand - mean_v)) <= max(eps, 0.005 * abs(mean_v)):
                    j += 1
                else:
                    break
            plat_len = j - i + 1
            if plat_len >= 4 or (plat_len >= 3 and j == n_v - 1):
                jf = snap(f[i], f[i])
                if jf not in checked_joins:
                    check_cruise(i, float(np.mean(v_clean[i:j + 1])), jf, min_k=prev_plat_end)
                prev_plat_end = j + 1
            i = j + 1

    return kinks


def motion_kinks(positions, *, frames=None, segments=None, speed_floor_ratio=0.15, reaccel_ratio=0.35,
                 min_travel=1.0, cruise_dip_ratio=0.65, min_peak_speed=0.0, deliberate_hold_frames=8, name=None):
    """Detect same-direction stop-and-reaccel kinks and cruise-join dips on sampled 1-D trajectories (pure NumPy).

    Passes single-segment ease-out stops, legitimate direction reversals / oscillations, C2 cinema curves, smooth ramps,
    ultra-slow drifts below `min_peak_speed`, and intentional holds lasting >= `deliberate_hold_frames` frames (default 8;
    pauses of 2-7 frames followed by same-direction reacceleration fail as kinks). Fails on chained same-direction ease-out
    segments (`chained_stop_reaccel`) and deceleration that dips below a following constant cruise speed (`cruise_join_dip`).
    Returns a `report.Result` with `kinks=[{frame, v_before, v_at, v_after, kind, reason, ...}]`."""
    p_all = np.asarray([np.nan if x is None else float(x) for x in positions], float)
    f_all = np.arange(len(p_all), dtype=float) if frames is None else np.asarray(frames, float)
    if p_all.ndim != 1 or f_all.ndim != 1 or len(p_all) != len(f_all):
        raise ValueError('positions and frames must be matching 1-D sequences')
    if len(p_all) and (not np.all(np.isfinite(f_all)) or (len(f_all) > 1 and not np.all(np.diff(f_all) > 0))):
        raise ValueError('frames must be finite and strictly increasing')
    if np.isinf(p_all).any():
        raise ValueError('positions cannot contain inf')
    if not (0.0 <= speed_floor_ratio < 1.0 and reaccel_ratio > 0.0 and min_travel >= 0.0
            and 0.0 < cruise_dip_ratio <= 1.0 and min_peak_speed >= 0.0 and int(deliberate_hold_frames) >= 2):
        raise ValueError('invalid threshold parameters')
    kinks = []
    for rf, rp, sr in _split_kink_runs(p_all, f_all, segments):
        kinks.extend(_find_run_kinks(
            rf, rp, sr, speed_floor_ratio=float(speed_floor_ratio), reaccel_ratio=float(reaccel_ratio),
            min_travel=float(min_travel), cruise_dip_ratio=float(cruise_dip_ratio),
            min_peak_speed=float(min_peak_speed), deliberate_hold_frames=int(deliberate_hold_frames),
        ))
    kinks.sort(key=lambda k: k['frame'])
    nm = name or 'motion kinks'
    got = '0 kinks' if not kinks else f'{len(kinks)} kink(s) at {[k["frame"] for k in kinks]}'
    detail = kinks[0]['reason'] if kinks else f'{len(p_all)} sample(s)'
    return _result('motion_kinks', nm, not kinks, got, '0 kinks', detail, kinks=kinks, kink_count=len(kinks))


def _norm_channel(name):
    return _CHANNEL_ALIASES.get(str(name), str(name))


def _norm_channels(channels):
    if channels is None:
        return None
    if isinstance(channels, str):
        channels = [x for x in channels.split(',') if x.strip()] if ',' in channels else ([channels] if channels.strip() else [])
    return {_norm_channel(str(c).strip()) for c in channels if str(c).strip()}


def _norm_required(require_animated):
    """Normalize `require_animated` specs -> list of `(layer_name, data_path, array_index_or_None)`."""
    if not require_animated:
        return []
    out = []
    if isinstance(require_animated, dict):
        items = []
        for layer, spec in require_animated.items():
            if isinstance(spec, str):
                items.append((layer, spec, None))
            else:
                for sub in spec:
                    if isinstance(sub, str):
                        items.append((layer, sub, None))
                    elif len(sub) == 2 and isinstance(sub[0], str) and isinstance(sub[1], int):
                        items.append((layer, sub[0], sub[1]))
                    else:
                        items.append((layer, *sub))
        require_animated = items
    for item in require_animated:
        if len(item) == 2:
            layer, path = item
            idx = None
        elif len(item) == 3:
            layer, path, idx = item
        else:
            raise ValueError(f'require_animated item must be (object, data_path[, array_index]), got {item!r}')
        out.append((str(layer), _norm_channel(path), None if idx is None else int(idx)))
    return out


def _resolve_threshold(spec, defaults, data_path, unit):
    if spec is None:
        if data_path == 'location':
            return defaults['location_px' if unit == 'px' else 'location_bu']
        return defaults.get(data_path, defaults['default'])
    if isinstance(spec, dict):
        if data_path in spec:
            return float(spec[data_path])
        if unit in spec:
            return float(spec[unit])
        return float(spec.get('default', defaults['default']))
    return float(spec)


def _resolve_min_travel(min_travel, data_path, unit):
    return _resolve_threshold(min_travel, _DEFAULT_MIN_TRAVEL, data_path, unit)


def _resolve_min_peak_speed(min_peak_speed, data_path, unit):
    return _resolve_threshold(min_peak_speed, _DEFAULT_MIN_PEAK_SPEED, data_path, unit)


def _is_2d_object(obj, owner_of):
    if obj.name in owner_of:
        return True
    return any(k in obj for k in ('k2d_z', 'k2d_kind', 'k2d_anim_anchor', 'k2d_parallax_center'))


def _unit_and_scale(obj, data_path, array_index, owner_of, px_scale):
    if data_path == 'location':
        if _is_2d_object(obj, owner_of) and array_index in (0, 1):
            return 'px', (-1.0 / px_scale if array_index == 1 else 1.0 / px_scale)
        return 'bu', 1.0
    if data_path == 'rotation_euler':
        if _is_2d_object(obj, owner_of) and array_index == 2:
            return 'deg', -180.0 / math.pi
        return 'deg', 180.0 / math.pi
    if data_path == 'scale':
        return 'scale', 1.0
    return 'raw', 1.0


def _resolve_target_objects(sc, objects, core):
    if objects is None:
        return sorted(sc.objects, key=lambda o: o.name), [], []
    if isinstance(objects, str):
        objects = [objects]
    out, seen = [], set()
    missing = []
    explicit_groups = []
    for item in objects:
        if isinstance(item, str):
            obj = sc.objects.get(item)
        else:
            obj = core.as_object(item)
        if obj is None:
            missing.append({
                'kind': 'missing_object',
                'object': str(item),
                'layer': str(item),
                'data_path': None,
                'array_index': None,
                'reason': f'{item!s}: object not found in scene {sc.name!r}',
            })
            continue
        cands = [obj]
        for prop in (core.RIG_PROP, core.PARALLAX_PROP):
            helper_name = obj.get(prop)
            if helper_name and helper_name in sc.objects:
                cands.append(sc.objects[helper_name])
        explicit_groups.append((obj, cands))
        for c in cands:
            if c.name not in seen:
                seen.add(c.name)
                out.append(c)
    return out, missing, explicit_groups


def _build_segments(kps, vis_lo, vis_hi, readback, ignore_step_cuts):
    """Build contiguous `(start, end, interpolation)` segment list covering `[vis_lo, vis_hi]`."""
    if len(kps) < 2:
        return None
    segs = []
    first_f = float(kps[0].co[0])
    if vis_lo < first_f - 1e-6:
        segs.append({'start': float(vis_lo), 'end': min(float(vis_hi), first_f), 'interpolation': 'LINEAR'})
    for kp, nxt in zip(kps, kps[1:]):
        a, b = float(kp.co[0]), float(nxt.co[0])
        if b <= a or b < vis_lo - 1e-6 or a > vis_hi + 1e-6:
            continue
        interp = str(kp.interpolation)
        if interp == 'CONSTANT' and not ignore_step_cuts:
            interp = 'STEP'
        curve_tag = readback._from_handles(kp, nxt) if interp == 'BEZIER' else interp.lower()
        segs.append({
            'start': max(float(vis_lo), a),
            'end': min(float(vis_hi), b),
            'interpolation': interp,
            'curve': curve_tag,
        })
    last_f = float(kps[-1].co[0])
    if vis_hi > last_f + 1e-6:
        segs.append({'start': max(float(vis_lo), last_f), 'end': float(vis_hi), 'interpolation': 'LINEAR'})
    return segs or None


def _clip_runs_to_cycle(vis_runs, kps, has_cycles):
    if not has_cycles or len(kps) < 2:
        return vis_runs
    c0, c1 = int(math.floor(kps[0].co[0])), int(math.ceil(kps[-1].co[0]))
    clipped = []
    for a, b in vis_runs:
        lo, hi = max(a, c0), min(b, c1)
        if hi >= lo:
            clipped.append([lo, hi])
    return clipped


def _audit_fcurve(obj, fc, vis_runs, *, source='object', owner_of, core, readback, check_kinks, ignore_step_cuts,
                  speed_floor_ratio, reaccel_ratio, min_travel, min_peak_speed, deliberate_hold_frames):
    kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
    if not kps:
        return None, []
    unit, scale_factor = _unit_and_scale(obj, fc.data_path, fc.array_index, owner_of, core.S)
    ch_min_travel = _resolve_min_travel(min_travel, fc.data_path, unit)
    ch_min_peak = _resolve_min_peak_speed(min_peak_speed, fc.data_path, unit)
    mods = [m.type for m in fc.modifiers if not m.mute]
    has_noise = 'NOISE' in mods
    has_cycles = 'CYCLES' in mods
    eval_runs = _clip_runs_to_cycle(vis_runs, kps, has_cycles)
    all_key_vals = [float(kp.co[1]) * scale_factor for kp in kps]
    total_ptp = (max(all_key_vals) - min(all_key_vals)) if all_key_vals else 0.0
    # Dense curve evaluation between keys can overshoot (pop / back-out / elastic) even when keys match.
    if len(kps) >= 2 and total_ptp <= 1e-7:
        lo_k, hi_k = int(math.floor(kps[0].co[0])), int(math.ceil(kps[-1].co[0]))
        if hi_k > lo_k:
            k_samples = [float(readback._eval_raw(fc, f)) * scale_factor for f in range(lo_k, hi_k + 1)]
            total_ptp = max(k_samples) - min(k_samples)

    vis_ptp = 0.0
    max_speed = 0.0
    kinks = []
    for vis_lo, vis_hi in eval_runs:
        if vis_hi < vis_lo:
            continue
        frames = list(range(int(vis_lo), int(vis_hi) + 1))
        vals = [float(readback._eval_raw(fc, f)) * scale_factor for f in frames]
        if vals:
            vis_ptp = max(vis_ptp, max(vals) - min(vals))
            if len(vals) >= 2:
                max_speed = max(max_speed, max(abs(b - a) for a, b in zip(vals, vals[1:])))
        if check_kinks and not has_noise and len(frames) >= 4:
            segs = _build_segments(kps, vis_lo, vis_hi, readback, ignore_step_cuts)
            res = motion_kinks(
                vals, frames=frames, segments=segs,
                speed_floor_ratio=speed_floor_ratio, reaccel_ratio=reaccel_ratio,
                min_travel=ch_min_travel, min_peak_speed=ch_min_peak,
                deliberate_hold_frames=deliberate_hold_frames,
                name=f'{obj.name}.{fc.data_path}[{fc.array_index}]',
            )
            for k in res.get('kinks', ()):
                kinks.append({
                    'kind': k['kind'],
                    'object': obj.name,
                    'layer': owner_of.get(obj.name, obj.name),
                    'data_path': fc.data_path,
                    'array_index': int(fc.array_index),
                    'join_frame': float(k['frame']),
                    'v_before': float(k['v_before']),
                    'v_at': float(k['v_at']),
                    'v_after': float(k['v_after']),
                    'ratio_at_to_before': float(k['ratio_at_to_before']),
                    'ratio_after_to_before': float(k['ratio_after_to_before']),
                    'unit': unit,
                    'reason': (f"{obj.name}.{fc.data_path}[{fc.array_index}] @ frame {k['frame']:g}: "
                               f"{k['reason']} ({unit}/f)"),
                })

    interps = []
    for kp, nxt in zip(kps, kps[1:]):
        interps.append(kp.interpolation if kp.interpolation != 'BEZIER' else str(readback._from_handles(kp, nxt)))
    status = 'SKIP_NOISE' if has_noise else ('FAIL' if kinks else ('PASS' if vis_ptp > 1e-6 else 'STATIC'))
    entry = {
        'object': obj.name,
        'source': source,
        'layer': owner_of.get(obj.name, obj.name),
        'data_path': fc.data_path,
        'array_index': int(fc.array_index),
        'unit': unit,
        'visible_runs': [[int(a), int(b)] for a, b in vis_runs],
        'key_count': len(kps),
        'key_frames': [round(float(kp.co[0]), 4) for kp in kps],
        'interpolations': interps,
        'modifiers': mods,
        'travel': round(float(vis_ptp), 4),
        'total_travel': round(float(total_ptp), 4),
        'max_speed': round(float(max_speed), 4),
        'kink_count': len(kinks),
        'status': status,
    }
    return entry, kinks


def _iter_object_fcurves(obj, channel_set, readback):
    """Yield `(source_tag, fc)` matching `channel_set` across object, `obj.data`, `shape_keys`, and material Opacity."""
    for fc in readback._anim_fcurves(obj):
        if fc.keyframe_points:
            if fc.data_path in ('hide_render', 'hide_viewport') and (channel_set is None or fc.data_path not in channel_set):
                continue
            if channel_set is None or _norm_channel(fc.data_path) in channel_set:
                yield 'object', fc
    data = getattr(obj, 'data', None)
    if data is not None:
        for fc in readback._anim_fcurves(data):
            if fc.keyframe_points and (channel_set is None or _norm_channel(fc.data_path) in channel_set):
                yield 'data', fc
        sk = getattr(data, 'shape_keys', None)
        if sk is not None:
            for fc in readback._anim_fcurves(sk):
                if fc.keyframe_points and (
                    channel_set is None or _norm_channel(fc.data_path) in channel_set
                    or ('shape_keys' in channel_set and fc.data_path.startswith('key_blocks['))
                ):
                    yield 'shape_keys', fc
    if channel_set is None or 'opacity' in channel_set:
        mat = readback._material(obj)
        if mat is not None and mat.node_tree is not None:
            for fc in readback._anim_fcurves(mat.node_tree):
                if fc.keyframe_points and fc.data_path == 'nodes["Opacity"].inputs[1].default_value':
                    yield 'material', fc


def _check_required(sc, req_specs, owner_of, core, readback):
    failures = []
    for layer_name, path, req_idx in req_specs:
        obj = sc.objects.get(layer_name)
        if obj is None:
            failures.append({
                'kind': 'missing_animation',
                'object': layer_name,
                'layer': layer_name,
                'data_path': path,
                'array_index': req_idx,
                'reason': f'{layer_name}: object not found in scene {sc.name!r}',
            })
            continue
        vis_runs = readback._visible_runs(obj, sc)
        if not vis_runs:
            failures.append({
                'kind': 'missing_animation',
                'object': obj.name,
                'layer': owner_of.get(obj.name, obj.name),
                'data_path': path,
                'array_index': req_idx,
                'reason': f'{obj.name}.{path}: object has no visible frames in scene',
            })
            continue
        cands = [obj]
        for prop in (core.RIG_PROP, core.PARALLAX_PROP):
            hname = obj.get(prop)
            if hname and hname in sc.objects:
                cands.append(sc.objects[hname])
        matched = []
        for c in cands:
            for idb in (c, getattr(c, 'data', None), getattr(getattr(c, 'data', None), 'shape_keys', None)):
                if idb is None:
                    continue
                for fc in readback._anim_fcurves(idb):
                    if fc.keyframe_points and fc.data_path == path and (req_idx is None or fc.array_index == req_idx):
                        matched.append((c, fc))
            if path == 'opacity':
                if core._is_group(c):
                    op_path = f'["{core.OPACITY_PROP}"]'
                    for fc in readback._anim_fcurves(c):
                        if fc.keyframe_points and fc.data_path == op_path:
                            matched.append((c, fc))
                else:
                    mat = readback._material(c)
                    if mat is not None and mat.node_tree is not None:
                        op_path = 'nodes["Opacity"].inputs[1].default_value'
                        for fc in readback._anim_fcurves(mat.node_tree):
                            if fc.keyframe_points and fc.data_path == op_path:
                                matched.append((c, fc))
        moving = False
        for c, fc in matched:
            c_runs = readback._visible_runs(c, sc) or vis_runs
            for a, b in c_runs:
                vals = [float(readback._eval_raw(fc, f)) for f in range(int(a), int(b) + 1)]
                if vals and (max(vals) - min(vals)) > 1e-6:
                    moving = True
                    break
            if moving:
                break
        if not matched or not moving:
            idx_s = '' if req_idx is None else f'[{req_idx}]'
            why = 'no keyed F-curve on layer or its .xform/.parallax rig' if not matched else 'F-curve has zero variation in visible range'
            failures.append({
                'kind': 'missing_animation',
                'object': obj.name,
                'layer': owner_of.get(obj.name, obj.name),
                'data_path': path,
                'array_index': req_idx,
                'reason': f'{obj.name}.{path}{idx_s}: missing required animation ({why})',
            })
    return failures


def audit_scene(sc=None, *, objects=None, channels=('location', 'scale', 'rotation_euler'),
                check_kinks=True, check_dead_keys=True, strict_dead_keys=False,
                require_animated=None, ignore_step_cuts=True,
                speed_floor_ratio=0.15, reaccel_ratio=0.35, min_travel=None,
                min_peak_speed=None, deliberate_hold_frames=8, min_channels=1,
                name='scene curve audit'):
    """Audit real Blender scene F-Curves across resolved `hide_render` visible runs and `.xform` pivots.

    Detects chained stop-and-reaccel kinks (`chained_stop_reaccel`), deceleration-to-LINEAR cruise dips
    (`cruise_join_dip`), missing required animations (`missing_animation`), missing/hidden explicit targets
    (`missing_object`/`never_visible`), and empty audits below `min_channels` (`insufficient_channels`).
    Static multi-key channels (`dead_keys`/`dead_in_visible`) are recorded in `warnings` by default (pass
    `strict_dead_keys=True` to escalate them into blocking failures). Returns a `report.Result`."""
    if bpy is None:
        raise RuntimeError('keyframe_check.audit_scene requires Blender (bpy); use keyframe_check.audit_blend(path) outside Blender')
    from . import core, readback

    min_ch = int(min_channels)
    if min_ch < 0:
        raise ValueError('min_channels must be >= 0')

    sc = sc or bpy.context.scene
    owner_of = {}
    for o in sc.objects:
        for prop in (core.RIG_PROP, core.PARALLAX_PROP):
            hname = o.get(prop)
            if hname and (prop == core.RIG_PROP or hname not in owner_of):
                owner_of[hname] = o.name

    channel_set = _norm_channels(channels)
    targets, missing_obj_fails, explicit_groups = _resolve_target_objects(sc, objects, core)
    audited_channels = []
    failures = list(missing_obj_fails)
    warnings = []
    dead_list = []
    audited_objs = set()
    skipped_hidden = []

    if objects is not None:
        for req_obj, cands in explicit_groups:
            if not any(readback._visible_runs(c, sc) for c in cands):
                failures.append({
                    'kind': 'never_visible',
                    'object': req_obj.name,
                    'layer': owner_of.get(req_obj.name, req_obj.name),
                    'data_path': None,
                    'array_index': None,
                    'reason': f'{req_obj.name}: explicitly audited object is hidden across all scene frames',
                })

    for obj in targets:
        vis_runs = readback._visible_runs(obj, sc)
        if not vis_runs:
            skipped_hidden.append(obj.name)
            continue
        by_path = {}
        for source_tag, fc in _iter_object_fcurves(obj, channel_set, readback):
            entry, kinks = _audit_fcurve(
                obj, fc, vis_runs, source=source_tag, owner_of=owner_of, core=core, readback=readback,
                check_kinks=check_kinks, ignore_step_cuts=ignore_step_cuts,
                speed_floor_ratio=speed_floor_ratio, reaccel_ratio=reaccel_ratio, min_travel=min_travel,
                min_peak_speed=min_peak_speed, deliberate_hold_frames=deliberate_hold_frames,
            )
            if entry is None:
                continue
            audited_objs.add(obj.name)
            audited_channels.append(entry)
            failures.extend(kinks)
            by_path.setdefault((source_tag, fc.data_path), []).append(entry)

        if check_dead_keys:
            for (source_tag, data_path), entries in by_path.items():
                max_keys = max(e['key_count'] for e in entries)
                if max_keys < 2:
                    continue
                if any(e['modifiers'] for e in entries):
                    continue
                vis_motion = max(e['travel'] for e in entries)
                tot_motion = max(e['total_travel'] for e in entries)
                if tot_motion <= 1e-5 and max_keys >= 3:
                    dead_entry = {
                        'kind': 'dead_keys',
                        'object': obj.name,
                        'source': source_tag,
                        'layer': owner_of.get(obj.name, obj.name),
                        'data_path': data_path,
                        'array_index': None,
                        'reason': f'{obj.name}.{data_path}: {max_keys} keyframes with zero variation across all axes',
                    }
                    dead_list.append(dead_entry)
                    (failures if strict_dead_keys else warnings).append(dead_entry)
                elif tot_motion > 1e-5 and vis_motion <= 1e-5:
                    dead_entry = {
                        'kind': 'dead_in_visible',
                        'object': obj.name,
                        'source': source_tag,
                        'layer': owner_of.get(obj.name, obj.name),
                        'data_path': data_path,
                        'array_index': None,
                        'reason': f'{obj.name}.{data_path}: animated only outside visible frames (frozen in visible range)',
                    }
                    dead_list.append(dead_entry)
                    (failures if strict_dead_keys else warnings).append(dead_entry)

    req_specs = _norm_required(require_animated)
    if req_specs:
        failures.extend(_check_required(sc, req_specs, owner_of, core, readback))

    if len(audited_channels) < min_ch:
        failures.append({
            'kind': 'insufficient_channels',
            'object': None,
            'layer': None,
            'data_path': None,
            'array_index': None,
            'reason': f'audited {len(audited_channels)} channel(s) (< required min_channels={min_ch})',
        })

    kink_list = [f for f in failures if f['kind'] in ('chained_stop_reaccel', 'cruise_join_dip')]
    miss_list = [f for f in failures if f['kind'] == 'missing_animation']
    miss_obj_list = [f for f in failures if f['kind'] == 'missing_object']
    never_vis_list = [f for f in failures if f['kind'] == 'never_visible']
    ok = not failures
    got = f'{len(audited_channels)} channel(s), {len(failures)} failure(s)' + (f', {len(warnings)} warning(s)' if warnings else '')
    want = '0 failures'
    detail = failures[0]['reason'] if failures else f'{len(audited_objs)} animated object(s) clean'
    return _result(
        'keyframe_check', name, ok, got, want, detail,
        scene=sc.name,
        frame_range=[int(sc.frame_start), int(sc.frame_end)],
        audited_objects=sorted(audited_objs),
        skipped_hidden_objects=sorted(set(skipped_hidden)),
        audited_channels=audited_channels,
        failures=failures,
        warnings=warnings,
        kinks=kink_list,
        dead_keys=dead_list,
        missing_required=miss_list,
        missing_objects=miss_obj_list,
        never_visible=never_vis_list,
    )


_PRE_RENDER_SEEN = {}      # scene fingerprint -> full audit
_PRE_RENDER_SHOWN = set()  # (fingerprint, frame span) already printed


def _anim_signature(sc):
    """Cheap fingerprint of every keyed curve in the scene, so repeated renders of an unchanged scene audit once."""
    from . import readback
    sig = []
    for o in sorted(sc.objects, key=lambda x: x.name):
        for idb in (o, getattr(o, 'data', None)):
            if idb is None:
                continue
            for fc in readback._anim_fcurves(idb):
                kps = fc.keyframe_points
                if len(kps):
                    sig.append((o.name, fc.data_path, fc.array_index, len(kps), tuple(kps[0].co), tuple(kps[-1].co),
                                round(sum(k.handle_right[1] + k.handle_left[1] for k in kps), 6)))
    return hash((sc.name, sc.frame_start, sc.frame_end, tuple(sig)))


def _in_window(res, window):
    """`res` with only the problems inside the rendered frames ``window = (first, last)``; stop-and-go outside is counted in
    ``outside_window`` and dropped (it cannot show in this render). Problems without a frame (a layer never visible) stay."""
    if window is None:
        return res
    lo, hi = window
    keep = lambda f: 'join_frame' not in f or lo <= f['join_frame'] <= hi
    fails = [f for f in res.get('failures', ()) if keep(f)]
    out = Result(res)
    out.update(failures=fails, kinks=[f for f in res.get('kinks', ()) if keep(f)], ok=not fails, window=[lo, hi],
               outside_window=len(res.get('failures', ())) - len(fails))
    out['summary'] = (f"{'PASS' if out['ok'] else 'FAIL'} {res.get('name', 'curve audit')} (frames {lo}-{hi}): "
                      f"{len(fails)} problem(s), {out['outside_window']} outside these frames")
    return out


def pre_render(scene=None, frames=None):
    """The check `core.render` runs before it renders: `audit_scene` on the whole scene (kinks only; `min_channels=0`).

    ``frames`` = the frames about to be rendered (`core.render` passes them): only stop-and-go inside their span is reported;
    the rest is counted as ``outside_window``. Controlled by the environment variable ``BLENDER2DKITS_KEYFRAME_CHECK``: ``warn``
    (default) prints a summary line and the failures and renders anyway, ``strict`` raises before rendering, ``off`` skips it.
    ``BLENDER2DKITS_KEYFRAME_CHECK_JSON`` = a path also writes the result there. Skipped in farm queue workers (the farm's
    prepare stage reports it once). An unchanged scene is audited once per process, and the same frame span reported once.
    Returns the Result, or None when skipped."""
    mode = os.environ.get('BLENDER2DKITS_KEYFRAME_CHECK', 'warn').strip().lower()
    if mode in ('off', '0', 'no', 'none', 'false'):
        return None
    if mode not in ('warn', 'strict'):
        raise ValueError('BLENDER2DKITS_KEYFRAME_CHECK must be warn, strict or off')
    if bpy is None or os.environ.get('BLENDER2DKITS_QUEUE'):
        return None
    sc = scene or bpy.context.scene
    fl = [int(f) for f in frames] if frames is not None else []
    window = (min(fl), max(fl)) if fl else None
    try:
        sig = _anim_signature(sc)
    except Exception:            # a fingerprint failure must never stop a render
        sig = None
    full = _PRE_RENDER_SEEN.get(sig) if sig is not None else None
    if full is None:
        try:
            full = audit_scene(sc, min_channels=0, name=f'curve audit before render ({sc.name})')
        except Exception as exc:
            print(f'[blender2dkits] keyframe_check skipped: {type(exc).__name__}: {exc}', flush=True)
            return None
        if sig is not None:
            _PRE_RENDER_SEEN[sig] = full
    res = _in_window(full, window)
    if sig is None or (sig, window) not in _PRE_RENDER_SHOWN:
        if sig is not None:
            _PRE_RENDER_SHOWN.add((sig, window))
        fails = res.get('failures', ())
        span = f' in frames {window[0]}-{window[1]}' if window else ''
        outside = (f" ({res['outside_window']} more outside these frames, not shown)"
                   if window and res.get('outside_window') else '')
        if res.get('ok'):
            print(f"[blender2dkits] keyframe_check PASS {len(res.get('audited_channels', ()))} channel(s), "
                  f"no stop-and-go between keys{span}{outside}", flush=True)
        else:
            print(f"[blender2dkits] keyframe_check FAIL {len(fails)} problem(s){span}{outside} "
                  f"({'rendering anyway' if mode == 'warn' else 'strict: not rendering'}; docs/reference/inspection/check.md)", flush=True)
            for f in fails[:12]:
                print(f"[blender2dkits] keyframe_check   {f.get('reason')}", flush=True)
            if len(fails) > 12:
                print(f'[blender2dkits] keyframe_check   ... {len(fails) - 12} more (BLENDER2DKITS_KEYFRAME_CHECK_JSON=path for all)',
                      flush=True)
        path = os.environ.get('BLENDER2DKITS_KEYFRAME_CHECK_JSON')
        if path:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(dict(res), indent=2, ensure_ascii=False), encoding='utf-8')
    if mode == 'strict' and not res.get('ok'):
        raise RuntimeError(f"keyframe_check (strict): {len(res.get('failures', ()))} problem(s) before render; "
                           f"first: {res['failures'][0].get('reason')}")
    return res


def _find_blender_exe(blender_exe=None):
    if blender_exe:
        p = Path(blender_exe)
        if not p.is_file():
            raise FileNotFoundError(f'Blender executable not found: {blender_exe}')
        return p
    if bpy is not None and getattr(bpy.app, 'binary_path', None):
        return Path(bpy.app.binary_path)
    from .tools.run import find_blender
    return find_blender()


def audit_blend(blend_path, *, scene_name=None, blender_exe=None, timeout=120, **kwargs):
    """Audit a `.blend` file in a clean background Blender subprocess (works from plain Python or Blender)."""
    path = Path(blend_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f'.blend file not found: {blend_path}')
    if timeout is not None:
        timeout = float(timeout)
        if timeout <= 0:
            raise ValueError('timeout must be positive')
    exe = _find_blender_exe(blender_exe)
    repo_root = Path(__file__).resolve().parents[2]
    fd, out = tempfile.mkstemp(suffix='.json')
    os.close(fd)
    # Load this exact checkout as `blender2dkits` so git worktrees audit their own code, not a sibling main checkout.
    expr = (
        "import importlib.util, json, sys; "
        f"root = {str(repo_root)!r}; "
        "spec = importlib.util.spec_from_file_location('blender2dkits', root + '/__init__.py'); "
        "pkg = importlib.util.module_from_spec(spec); sys.modules['blender2dkits'] = pkg; spec.loader.exec_module(pkg); "
        "import bpy; from blender2dkits import keyframe_check; "
        f"kw = json.loads({json.dumps(kwargs)!r}); "
        f"sname = json.loads({json.dumps(scene_name)!r}); "
        "sc = bpy.data.scenes[sname] if sname else bpy.context.scene; "
        "res = keyframe_check.audit_scene(sc, **kw); "
        f"open({out!r}, 'w', encoding='utf-8').write(json.dumps(res, ensure_ascii=False))"
    )
    cmd = [str(exe), '-b', '--factory-startup', '--python-exit-code', '1', str(path), '--python-expr', expr]
    try:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f'background Blender audit timed out after {timeout:g}s on {path}') from exc
        if proc.returncode != 0:
            raise RuntimeError(
                f'could not audit {path} in background Blender (exit {proc.returncode}):\n'
                + (proc.stdout or '')[-800:] + (proc.stderr or '')[-400:]
            )
        data = json.loads(Path(out).read_text(encoding='utf-8'))
        return Result(data)
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def audit_report_exit(res, *, json_path=None):
    """Print audit summary and failure lines, optionally write JSON, and exit non-zero on failure."""
    if isinstance(res, Report):
        if json_path and not res.json_path:
            res.json_path = json_path
        res.exit()
        return
    print(str(res), flush=True)
    for w in res.get('warnings', ()):
        print(f"  WARN [{w.get('kind')}] {w.get('reason')}", flush=True)
    for f in res.get('failures', ()):
        print(f"  FAIL [{f.get('kind')}] {f.get('reason')}", flush=True)
    if json_path:
        p = Path(json_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(res), indent=2, ensure_ascii=False), encoding='utf-8')
    sys.exit(0 if res.get('ok') else 1)


def _parse_require(items):
    reqs = []
    for item in items or ():
        parts = item.split(':')
        if len(parts) not in (2, 3):
            raise SystemExit(f'--require expects OBJECT:DATA_PATH[:INDEX], got {item!r}')
        reqs.append((parts[0], parts[1], int(parts[2])) if len(parts) == 3 else (parts[0], parts[1]))
    return reqs or None


def _main(argv=None):
    if argv is None:
        raw = sys.argv[1:]
        if '--' in raw:
            raw = raw[raw.index('--') + 1:]
        argv = raw
    ap = argparse.ArgumentParser(description='Audit real Blender F-Curves in a .blend file (or current scene).')
    ap.add_argument('blend', nargs='?', help='.blend file to audit (optional inside Blender when --blend opened it)')
    ap.add_argument('--scene', help='Scene name to audit (default: active scene)')
    ap.add_argument('--objects', nargs='*', help='Filter to these object/layer names')
    ap.add_argument('--channels', nargs='*', help='Filter to these data_paths (default: location scale rotation_euler)')
    ap.add_argument('--require', action='append', help='Require animated channel OBJECT:DATA_PATH[:INDEX]')
    ap.add_argument('--min-channels', type=int, default=1, help='Fail if fewer than N real channels are audited (default: 1)')
    ap.add_argument('--timeout', type=float, default=120.0, help='Background Blender subprocess timeout in seconds (default: 120)')
    ap.add_argument('--no-kinks', action='store_true', help='Disable kink checks')
    ap.add_argument('--no-dead-keys', action='store_true', help='Disable dead-key detection')
    ap.add_argument('--strict-dead-keys', action='store_true', help='Escalate dead_keys / dead_in_visible warnings into FAIL')
    ap.add_argument('--no-ignore-step-cuts', action='store_true', help='Do not split on CONSTANT step cuts')
    ap.add_argument('--json', help='Optional JSON report output path')
    args = ap.parse_args(argv)

    kw = dict(
        objects=args.objects if args.objects is not None else None,
        channels=args.channels if args.channels is not None else ('location', 'scale', 'rotation_euler'),
        check_kinks=not args.no_kinks,
        check_dead_keys=not args.no_dead_keys,
        strict_dead_keys=args.strict_dead_keys,
        require_animated=_parse_require(args.require),
        ignore_step_cuts=not args.no_ignore_step_cuts,
        min_channels=args.min_channels,
    )
    if args.blend:
        res = audit_blend(args.blend, scene_name=args.scene, timeout=args.timeout, **kw)
    elif bpy is not None:
        sc = bpy.data.scenes[args.scene] if args.scene else bpy.context.scene
        res = audit_scene(sc, **kw)
    else:
        ap.error('blend path is required when running outside Blender')
        return 2
    audit_report_exit(res, json_path=args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())

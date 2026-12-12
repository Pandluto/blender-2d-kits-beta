"""Plan a two-act cut-in and measure candidate stills using display-space RGB."""
from __future__ import annotations

from copy import deepcopy
from itertools import product
import json
import math
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

import numpy as np

if __package__ and __package__.count('.') >= 2:
    from ... import check
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from blender2dkits import check


def seconds_to_frames(seconds, fps):
    """Convert nonnegative seconds to the nearest frame (half up)."""
    if not math.isfinite(fps) or fps <= 0 or not math.isfinite(seconds) or seconds < 0:
        raise ValueError('expected positive fps and nonnegative seconds')
    return math.floor(seconds * fps + 0.5)


def scale_fps_param(value_at_src, src_fps, target_fps):
    """Convert signed px/source-frame to px/output-frame, preserving px/second."""
    if not all(map(math.isfinite, (value_at_src, src_fps, target_fps))) or min(src_fps, target_fps) <= 0:
        raise ValueError('expected finite speed and positive frame rates')
    return value_at_src * src_fps / target_fps


def c2_entry_to_cruise(frame, *, f_start, f_join, entry_offset, v_cruise, power=3.2):
    """Position relative to the join. entry_offset is signed displacement from the cruise tangent at start."""
    if not all(map(math.isfinite, (f_start, f_join, entry_offset, v_cruise, power))):
        raise ValueError('nonfinite curve parameter')
    if f_join <= f_start or power <= 2 or entry_offset * v_cruise > 0:
        raise ValueError('need a positive entry duration, power > 2 and offset opposite to cruise')
    t = np.asarray(frame, float) - f_join
    # At zero the residual and both of its first two derivatives vanish.
    position = v_cruise * t + entry_offset * (np.maximum(-t, 0) / (f_join - f_start)) ** power
    return float(position) if position.ndim == 0 else position


HARD = ('optical_flow_in_out', 'fine_matte', 'solo_reveal', 'multi_beat_bridge', 'cropped_reentry',
        'gradual_color', 'full_color_hold', 'horizontal_c2_cruise', 'diagonal_zero_residue',
        'slow_source_over_final')
OPTIONAL = ('giant_background_type', 'foreground_title', 'micro_graphics', 'offset_silhouette',
            'falling_foreground', 'cold_start_qa')
DURATIONS = dict(live_in=0.5, solo=0.7, bridge=0.4, reentry=0.5, hold=2.0, exit=0.35, live_out=0.5)
# Ordered slot options for each art direction. Every variant keeps the hard requirements.
POOLS = {
    'two_act_reentry': [('matte_reveal', 'contour_reveal'), ('echo_beats', 'type_beats'),
                        ('negative_space_card', 'offset_card'), ('diagonal_slice', 'diagonal_shutter')],
    'halftone_card': [('dot_reveal', 'ink_reveal'), ('screen_beats', 'ink_beats'),
                      ('screen_card', 'dot_grid'), ('diagonal_screen', 'diagonal_ink')],
    'layered_depth_burst': [('depth_reveal', 'plane_reveal'), ('plane_beats', 'depth_beats'),
                            ('depth_card', 'layer_stack'), ('diagonal_planes', 'diagonal_depth')],
}
SLOTS = ('entry', 'bridge', 'layout', 'exit')
# First-proof responsibilities are distributed across the nine aligned RGBA delivery layers.
COMPOSITION_SPEC = {
    'anti_reskin_rule': {
        'stage_1': 'Derive an original motif from this character and shot. Record source evidence in the blueprint.',
        'evidence': ['native world setting', 'weapon physics', 'scene materials', 'compositional center of gravity'],
        'stage_4': 'Recheck the motif against the source frame before choosing forms, materials, and motion.',
        'review_stages': [1, 4],
        'references': 'Judge craft quality only. Never copy graphic parts from prior characters or approved stills.',
    },
    'planes': ['textured or reconstructed base', 'far spatial depth', 'subject motion echo',
               'interwoven flat type and graphics', 'restrained optical focus', 'defocused foreground object'],
    'depth': {
        'far': dict(base_opacity=1, treatment='large-scale soft focus', fade_at=['face', 'title']),
        'focus': dict(sigma_px=0, face_mad=0, reference='same source coordinates at 4K'),
        'near': dict(treatment='physical camera DoF or defocused photographic texture',
                     object_scale=[1.3, 2.5], bleed=True, soft_offset_shadow=True),
    },
    'surface': dict(texture='real material matched to the source scene',
                    effects='extracted or photographed physical effects',
                    type_contact='isolate unreadable intersections locally',
                    main_flares=[1, 2], exposure_curve='exponential',
                    highlight_budget=dict(max_y240_pct=0.5, max_y220_pct=3.0, max_peak245_pct=2.0)),
    'matte': dict(alpha_choke=14/255, gamma=1.18, eroded_seed_radius_px=3,
                  physical_unmix=True, premultiplied_resize=True, check_sizes=['4K', 'delivery'],
                  edge_halo_guard=dict(max_halo_p90=22.0, max_halo_gt25_pct=10.0)),
    'typography_rules': dict(pure_2d_sharp_only=True, forbid_3d_extruded_type=True,
                             forbid_unanchored_corner_microtext=True, forbid_swiss_style=True,
                             axes='measured weapon or motion axis and normal',
                             font='preinstalled compliant sans serif', font_gate='check_font_compliance',
                             title_layer='fg_title_microhud', role='flat title and functional typography'),
    'forbidden': ['template_reskin_from_prior_character', 'flat untextured base', 'unprocessed source plate',
                  'synthetic brush imitation', 'hard neon echo', 'washed-out photographic blend',
                  'magazine poster styling', 'sticker on large color blocks', 'unstructured decoration'],
}
QA = dict(highlight_budget=dict(max_y240_pct=0.5, max_y220_pct=3., max_peak245_pct=2.),
          velocity_continuity=dict(min_cruise_ratio=0.9, max_reaccel_tol=0.05),
          transition_step_limit=dict(max_step_mad=20.), steady_layer_flicker=dict(max_median_drift=1.5),
          parallax_direction_and_bounds=dict(tol=1e-6), check_font_compliance={},
          compare_track_sync=dict(max_sync_mae=6., min_wait_mae_vs_post=15.))


def _segments(durations):
    end, spans = 0, {}
    for key in DURATIONS:
        spans[key] = (end, end + durations[key])
        end = spans[key][1]
    return spans


ROUTES = ('static_cutin', 'moving_burst')
_BURST_PIPELINE = ('guided_filter_alpha', 'stylize_moving_plate_frame', 'build_pose_flash_variants')


def _requirements(version, source_kind):
    if version == 3 and source_kind == 'still':
        return ('fine_matte',), {gate: QA[gate] for gate in ('highlight_budget', 'check_font_compliance')}
    return (HARD + OPTIONAL if version == 2 else HARD), QA


def _video_fields(durations, src_fps, fps, features, plan_version):
    seconds = dict(DURATIONS, **(durations or {}))
    frames = {k: seconds_to_frames(v, fps) for k, v in seconds.items()}
    spans = _segments(frames)
    sign = features.get('travel_sign', 1)
    cruise_src = sign * 2.
    cruise = scale_fps_param(cruise_src, src_fps, fps)
    return dict(fps=fps, src_fps=src_fps, seconds=seconds, frames=frames,
                motion=dict(f_start=0, f_join=frames['reentry'], entry_offset=-sign * 100.,
                            power=3.2, v_cruise=cruise, src_speed=cruise_src),
                parallax=dict(expected_sign=sign, layer_deltas={
                    layer: [speed] * (frames['hold'] - 1)
                    for layer, speed in [('background', cruise * 0.3), ('title' if plan_version == 2 else 'subject', cruise)]}),
                compare=dict(top='slow_source', bottom='finished',
                             live_sync_indices=[*range(*spans['live_in']), *range(*spans['live_out'])],
                             wait_indices=list(range(spans['solo'][0], spans['live_out'][0])),
                             post_cut_ref=spans['live_out'][0]))


def plan_cutin_spec(*, mode='auto', src_fps=30, fps=60, paradigm=None, answers=None,
                    features=None, recent_history=None, durations=None, route='static_cutin', plan_version=3,
                    source_kind=None):
    """Build a shot-led plan. Select a named paradigm or supply history to opt into pool rotation.

    In version 3, source_kind='still' (also accepted in features) plans from one image.
    An unspecified source kind retains the video contract, including for static cut-ins.
    Version 2 reproduces the former fixed composition. History accepts plans, slot dicts, or a JSON path.
    The plan version describes creative planning only; layer manifests have their own version.
    """
    if type(plan_version) is not int or plan_version not in (2, 3):
        raise ValueError('unknown plan_version')
    features = dict(features or {})
    if plan_version == 3:
        if source_kind is not None and features.get('source_kind', source_kind) != source_kind:
            raise ValueError('conflicting source_kind declarations')
        source_kind = features.get('source_kind', 'video') if source_kind is None else source_kind
        if source_kind not in ('still', 'video'):
            raise ValueError('source_kind must be still or video')
    still = plan_version == 3 and source_kind == 'still'
    if still and route == 'moving_burst':
        raise ValueError('moving_burst requires a video source')
    preferences = features.get('preferred_slots', {})
    if paradigm is None:
        use_pool = plan_version == 2 or recent_history is not None or preferences or mode == 'standard'
        paradigm = 'two_act_reentry' if use_pool else 'shot_led'
    if (mode not in ('auto', 'standard') or
            (paradigm not in POOLS and not (plan_version == 3 and paradigm == 'shot_led'))):
        raise ValueError('unknown mode or paradigm')
    use_pool = paradigm in POOLS
    choices = dict(standard='full', assembly='four_slots' if use_pool else 'shot_led',
                   exploration='library' if use_pool else 'shot_led', keyframes='auto')
    choices.update(answers or {})
    options = dict(standard=('full', 'review'), assembly=('four_slots', 'one_accent', 'shot_led'),
                   exploration=('library', 'experiment', 'search', 'shot_led'), keyframes=('auto', 'pick'))
    if choices.keys() != options.keys() or any(choices[k] not in allowed for k, allowed in options.items()):
        raise ValueError('unknown menu answer')
    if still and route == 'auto':
        route = 'static_cutin'
    if route == 'auto':
        energy = features.get('motion_energy', 0)
        if not isinstance(energy, (float, int, np.floating, np.integer)) or not 0 <= energy <= 1:
            raise ValueError('motion_energy must be normalized to [0,1]')
        route = 'moving_burst' if energy >= 0.5 else 'static_cutin'
    if route not in ROUTES:
        raise ValueError('unknown cut-in route')
    history_path = Path(recent_history) if isinstance(recent_history, (str, Path)) else None
    slots = {}
    if use_pool:
        if history_path:
            history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
        else:
            history = list(recent_history or ())
        pools = dict(zip(SLOTS, POOLS[paradigm]))
        if any(choice not in pools.get(slot, ()) for slot, choice in preferences.items()):
            raise ValueError('unknown preferred technique for this paradigm')
        variants = [dict(zip(SLOTS, v)) for v in product(*pools.values())]
        variants.sort(key=lambda v: sum(v[k] != value for k, value in preferences.items()))
        recent = [h.get('slots', h) for h in history[-(len(variants) - 1):]]
        slots = next(v for v in variants if v not in recent)
    elif recent_history is not None or preferences:
        raise ValueError('history and preferred_slots require a pool paradigm')
    design = dict(palette='sample subject and source contrast', background='select clean plate or reconstruct',
                  layout='plan from subject and measured negative space', font='select if text is used',
                  font_paths=[])
    for key in design.keys() & features.keys():
        design[key] = features[key]
    if plan_version == 2:
        design['composition'] = deepcopy(COMPOSITION_SPEC)
    hard, gates = _requirements(plan_version, source_kind)
    accents = {'four_slots': list(SLOTS), 'one_accent': ['layout'], 'shot_led': []}
    plan = dict(plan_version=plan_version, route=route, mode=mode, paradigm=paradigm, answers=choices,
                hard=dict.fromkeys(hard, True), design=design, slots=slots, accent_slots=accents[choices['assembly']],
                review_still=choices['standard'] == 'review', explore_before_lock=choices['exploration'] in ('experiment', 'search'),
                manual_picks=['stage_1', 'stage_4'] if choices['keyframes'] == 'pick' else [],
                qa={k: v.copy() for k, v in gates.items()})
    if not still:
        plan.update(_video_fields(durations, src_fps, fps, features, plan_version))
    if plan_version == 3:
        plan['source_kind'] = source_kind
        plan['optional'] = dict.fromkeys(OPTIONAL, False)
        # The public gate returns the measured percentages with its caps disabled.
        plan['qa']['highlight_budget'] = dict.fromkeys(QA['highlight_budget'])
    if route == 'moving_burst':
        plan['burst_pipeline'] = list(_BURST_PIPELINE)
    validate_spec(plan)
    if history_path:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=history_path.parent, delete=False) as tmp:
            json.dump((recent + [slots])[-len(variants):], tmp)
        Path(tmp.name).replace(history_path)
    return plan


def validate_spec(spec):
    """Raise ValueError with the offending requirement. Return True for a renderable plan."""
    try:
        _validate(spec)
    except (KeyError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError(f'invalid or missing spec field: {exc}') from exc
    return True


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def layered_blend_mode(value):
    """Normalize the supported sRGB8 subset without importing Blender's bpy."""
    mode = str(value).strip().lower().replace('_', '-')
    mode = {'over': 'normal', 'linear-dodge': 'add', 'plus-lighter': 'add',
            'plus': 'add'}.get(mode, mode)
    if mode not in ('normal', 'multiply', 'screen', 'overlay', 'soft-light', 'add'):
        raise ValueError(f'unsupported layered blend_mode: {value!r}')
    return mode


def _validate_graphic_source(value, extensions):
    if not _nonempty(value):
        raise ValueError('graphic source must be a relative file path')
    path = PureWindowsPath(value)
    if path.anchor or ':' in value or '\x00' in value or path.suffix.lower() not in extensions:
        raise ValueError(f'expected relative {"/".join(extensions)} source path: {value!r}')


def validate_layer_manifest(manifest):
    """Validate a JSON layer manifest, without opening referenced files.

    The unversioned dictionary is the legacy nine-layer format. Version 2 uses
    independent layer IDs and stacking indices. With no composite field the
    delivery uses srgb8_straight_over. srgb8_layered adds blend_mode and
    opacity per layer. blender_native replays blend_file at render_frame.
    Other declared names remain readable but need a matching QA verifier.
    chosen_draft is a path. display_copy, copy_provenance and optical_finish
    describe the delivery without affecting its pixel compositing order.
    """
    if not isinstance(manifest, dict):
        raise ValueError('manifest must be an object')
    version = manifest.get('manifest_version', 1)
    if type(version) is not int or version not in (1, 2):
        raise ValueError(f'unknown manifest_version: {version!r}')
    if version == 1:
        layers = manifest.get('layers', manifest)
        required = ('bg_base', 'bg_depth_or_graphic', 'bg_giant_type', 'offset_silhouette',
                    'operator', 'weapon', 'hand_front', 'fg_particles', 'fg_title_microhud')
        if not isinstance(layers, dict):
            raise ValueError('legacy layers must be a dictionary')
        for name in required:
            entry = layers.get(name)
            path = (entry.get('path') or entry.get('file')) if isinstance(entry, dict) else entry
            if not _nonempty(path):
                raise ValueError(f'missing legacy layer path: {name}')
        return True

    canvas = manifest.get('canvas')
    if not isinstance(canvas, dict) or any(
            type(canvas.get(key)) is not int or canvas[key] <= 0 for key in ('width', 'height')):
        raise ValueError('canvas needs positive integer width and height')
    for field in ('hero', 'plan'):
        if not _nonempty(manifest.get(field)):
            raise ValueError(f'missing {field} path')
    if not _nonempty(manifest.get('composite', 'srgb8_straight_over')):
        raise ValueError('composite must be a nonempty name')
    if 'blend_file' in manifest and not _nonempty(manifest['blend_file']):
        raise ValueError('blend_file must be a path')
    if 'chosen_draft' in manifest and not _nonempty(manifest['chosen_draft']):
        raise ValueError('chosen_draft must be a path')
    if 'fonts' in manifest and (not isinstance(manifest['fonts'], list) or
                                not all(map(_nonempty, manifest['fonts']))):
        raise ValueError('fonts must be a list of names or paths')
    if 'source_html_files' in manifest:
        if not isinstance(manifest['source_html_files'], list):
            raise ValueError('source_html_files must be a list of relative HTML/SVG paths')
        for source in manifest['source_html_files']:
            _validate_graphic_source(source, ('.html', '.svg'))
    layers = manifest.get('layers')
    if not isinstance(layers, list) or not layers:
        raise ValueError('layers must be a nonempty list')
    ids, order = set(), set()
    for layer in layers:
        if not isinstance(layer, dict) or not all(_nonempty(layer.get(k)) for k in ('id', 'path', 'role')):
            raise ValueError('each layer needs an id, a path and a role')
        for key, suffix in (('source_html', '.html'), ('source_svg', '.svg')):
            if key in layer:
                _validate_graphic_source(layer[key], (suffix,))
        z = layer.get('z_order')
        if manifest.get('composite') == 'srgb8_layered':
            layered_blend_mode(layer.get('blend_mode', 'normal'))
            opacity = layer.get('opacity', 1)
            if type(opacity) not in (int, float) or not 0 <= opacity <= 1:
                raise ValueError('layer opacity must be a number from 0 to 1')
        if type(z) not in (int, float) or (type(z) is float and not math.isfinite(z)):
            raise ValueError('z_order must be a finite sorting index')
        if z in order or layer['id'] in ids:
            raise ValueError('layer ids and z_order entries must be unique')
        ids.add(layer['id'])
        order.add(z)
    return True


def _coordinates(value, length, *, normalized):
    if not isinstance(value, (tuple, list)) or len(value) != length:
        return False
    if normalized:
        return all(type(v) in (float, int) and 0 <= v <= 1 for v in value)
    return all(type(v) is int and v >= 0 for v in value)


def _box(value, *, normalized):
    return (_coordinates(value, 4, normalized=normalized) and
            value[0] < value[2] and value[1] < value[3])


def validate_plan_facts(plan):
    """Validate declared source observations, including partial and legacy plans.

    Pixel rectangles are half-open [left, top, right, bottom]. Anchor pairs
    and protection boxes are normalized within the active source rectangle.
    A centerline references anchor names or contains normalized pairs directly.
    Absence of optional observations supplies no evidence for their checks.
    """
    if not isinstance(plan, dict):
        raise ValueError('plan must be an object')
    source = plan.get('source')
    has_facts = any(k in plan for k in ('anchors', 'weapon_check', 'protection_zones'))
    if has_facts or (isinstance(source, dict) and 'active_rect_px' in source):
        if not isinstance(source, dict) or not _box(source.get('active_rect_px'), normalized=False):
            raise ValueError('source.active_rect_px must be an ordered source pixel rectangle')
    anchors = plan.get('anchors', {})
    if not isinstance(anchors, dict) or any(
            not _nonempty(k) or not _coordinates(v, 2, normalized=True) for k, v in anchors.items()):
        raise ValueError('anchors must map names to normalized points')
    if 'weapon_check' in plan:
        weapon = plan['weapon_check']
        if not isinstance(weapon, dict) or not _nonempty(weapon.get('layer_id')):
            raise ValueError('weapon_check needs a layer_id')
        if 'grip' in anchors and 'blade_root' in anchors and tuple(anchors['grip']) == tuple(anchors['blade_root']):
            raise ValueError('grip and blade_root are distinct observations')
        line = weapon.get('centerline')
        if not isinstance(line, list) or len(line) < 2:
            raise ValueError('weapon_check.centerline needs at least two points')
        previous = None
        for point in line:
            uv = anchors.get(point) if isinstance(point, str) else point
            if not _coordinates(uv, 2, normalized=True) or tuple(uv) == previous:
                raise ValueError('weapon_check.centerline contains an invalid or repeated point')
            previous = tuple(uv)
        occluders = weapon.get('valid_occluders')
        if (not isinstance(occluders, list) or not all(map(_nonempty, occluders)) or
                len(set(occluders)) != len(occluders) or weapon['layer_id'] in occluders):
            raise ValueError('valid_occluders must list distinct other layer ids')
    zones = plan.get('protection_zones', {})
    if not isinstance(zones, dict) or any(
            not _nonempty(k) or not _box(box, normalized=True) for k, box in zones.items()):
        raise ValueError('protection_zones must map names to normalized rectangles')
    return True


def _validate(s):
    # Saved plans predating routes describe static cut-ins.
    validate_plan_facts(s)
    route = s.get('route', 'static_cutin')
    if route not in ROUTES:
        raise ValueError('unknown cut-in route')
    if route == 'moving_burst' and s.get('burst_pipeline') != list(_BURST_PIPELINE):
        raise ValueError('moving_burst requires the ordered burst_pipeline')
    version = s.get('plan_version', 2)
    if type(version) is not int or version not in (2, 3):
        raise ValueError('unknown plan_version')
    source_kind = s.get('source_kind', 'video')
    if version == 3 and source_kind not in ('still', 'video'):
        raise ValueError('source_kind must be still or video')
    still = version == 3 and source_kind == 'still'
    if still and route != 'static_cutin':
        raise ValueError('a still source requires static_cutin')
    hard, gates = _requirements(version, source_kind)
    missing = [k for k in hard if s['hard'].get(k) is not True]
    if missing:
        raise ValueError(f'missing hard requirements: {missing}')
    slots = s['slots']
    if s['paradigm'] == 'shot_led' and version == 3:
        if not isinstance(slots, dict) or any(not _nonempty(k) or not _nonempty(v) for k, v in slots.items()):
            raise ValueError('shot-led slots must map names to techniques')
    elif set(slots) != set(SLOTS) or any(slots[k] not in pool for k, pool in zip(SLOTS, POOLS[s['paradigm']])):
        raise ValueError('incomplete or unknown technique combination')
    qa = s['qa']
    for gate, defaults in gates.items():
        for key in defaults:
            value = qa[gate][key]
            if version == 3 and gate == 'highlight_budget' and value is None:
                continue
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'invalid QA threshold: {gate}.{key}')
        if not isinstance(qa[gate], dict):
            raise ValueError(f'invalid QA configuration: {gate}')
    design = s['design']
    if not all(isinstance(design[k], str) and design[k].strip() for k in ('palette', 'background', 'layout', 'font')):
        raise ValueError('incomplete shot design')
    if not isinstance(design['font_paths'], (list, tuple)):
        raise ValueError('font_paths must be a list')
    fonts = check.check_font_compliance([design['font'], *design['font_paths']])
    if not fonts.ok:
        raise ValueError(str(fonts))
    if still:
        return
    frames = s['frames']
    if set(frames) != set(DURATIONS) or set(s['seconds']) != set(DURATIONS):
        raise ValueError('incomplete timeline')
    for key, count in frames.items():
        if type(count) is not int or count < 1 or count != seconds_to_frames(s['seconds'][key], s['fps']):
            raise ValueError(f'duration must be converted from seconds: {key}')
    m = s['motion'].copy()
    expected = scale_fps_param(m.pop('src_speed'), s['src_fps'], s['fps'])
    if not expected or not math.isclose(expected, m['v_cruise']) or m['f_join'] != frames['reentry'] or m['f_start'] != 0:
        raise ValueError('entry timing or cruise speed disagrees with timeline')
    positions = c2_entry_to_cruise(np.arange(frames['reentry'] + frames['hold']), **m)
    motion = check.velocity_continuity(positions, v_cruise=expected, join_index=m['f_join'],
                                       **qa['velocity_continuity'])
    p = s['parallax']
    if p['expected_sign'] != np.sign(expected) or not all(np.any(np.asarray(d) != 0)
                                                          for d in p['layer_deltas'].values()):
        raise ValueError('parallax layers must travel with the cruise')
    bounds = check.parallax_direction_and_bounds(**p, **qa['parallax_direction_and_bounds'])
    for result in (motion, bounds):
        if not result.ok:
            raise ValueError(str(result))
    spans = _segments(frames)
    c = s['compare']
    live = c['live_sync_indices']
    wait = c['wait_indices']
    before = range(*spans['live_in'])
    after = range(*spans['live_out'])
    if (c['top'] != 'slow_source' or c['bottom'] != 'finished' or c['post_cut_ref'] not in after or
            not any(i in before for i in live) or not any(i in after for i in live) or
            not all(i in before or i in after for i in live) or not wait or
            not all(before.stop <= i < after.start for i in wait)):
        raise ValueError('invalid live/wait comparison samples')


def rank_keyframe_candidates(frames, *, top_k=6, min_gap=8, thumb_out=None, font_path=None):
    """Return score-ranked dicts with zero-based indices. The sheet shows up to six picks in rank order."""
    n = len(frames)
    if n < 1 or min_gap < 1 or top_k < 1:
        raise ValueError('need frames, positive min_gap and top_k')
    if font_path is not None and not check.check_font_compliance(font_path).ok:
        raise ValueError('banned thumbnail font')
    scores, motion, previous = [], [], None
    for frame in frames:
        rgb = check.read(frame)
        h, w = rgb.shape[:2]
        # Bound analysis cost while retaining aspect and common sampling coordinates.
        stride = max(1, math.ceil(max(w, h) / 640))
        sample = rgb[::stride, ::stride]
        gray = sample @ [0.2126, 0.7152, 0.0722]
        edge = np.abs(np.diff(gray, axis=0, prepend=gray[:1]))
        edge += np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
        x = (np.arange(gray.shape[1]) + 0.5) / gray.shape[1] - 0.5
        offset = abs(float(edge.sum(axis=0) @ x)) / max(1., edge.sum())
        scores.append((float(edge.mean()), float(offset)))
        if previous is not None:
            if previous.shape != sample.shape or (w, h) != size:
                raise ValueError('candidate frame size mismatch')
            motion.append(float(np.abs(sample - previous).mean()))
        size = (w, h)
        previous = sample
    rows = []
    for i, (sharpness, offset) in enumerate(scores):
        neighbors = motion[max(0, i - 1):i + 1]
        movement = sum(neighbors) / max(1, len(neighbors))
        score = math.log1p(sharpness) - math.log1p(movement) + offset
        rows.append(dict(index=i, score=score, sharpness=sharpness, motion=movement, offset=offset))
    # Select the best feasible set of exactly k frames; a greedy middle pick can block both ends.
    k = min(top_k, 1 + (n - 1) // min_gap)
    best = np.full((k + 1, n + 1), -np.inf)
    best[0] = 0.
    take = np.zeros_like(best, dtype=bool)
    for count in range(1, k + 1):
        for end, row in enumerate(rows, 1):
            include = row['score'] + best[count - 1, max(0, end - min_gap)]
            take[count, end] = include > best[count, end - 1]
            best[count, end] = max(include, best[count, end - 1])
    chosen, end = [], n
    while k:
        if take[k, end]:
            chosen.append(rows[end - 1])
            k -= 1
            end = max(0, end - min_gap)
        else:
            end -= 1
    chosen.sort(key=lambda row: (-row['score'], row['index']))
    if thumb_out is not None:
        sheet = np.zeros((2 * 160, 3 * 240, 3), dtype=np.uint8)
        tw, th = max(1, round(w * min(240 / w, 136 / h))), max(1, round(h * min(240 / w, 136 / h)))
        for rank, row in enumerate(chosen[:6]):
            x, y = rank % 3 * 240, rank // 3 * 160
            left, top = x + (240 - tw) // 2, y + (136 - th) // 2
            sheet[top:top + th, left:left + tw] = check.resize_nearest(check.read(frames[row['index']]), tw, th)
            check.draw_bitmap_text(sheet, x + 6, y + 139, f"{rank + 1}  F{row['index']}", (255, 255, 255))
        check.write_png(thumb_out, sheet)
    return chosen

"""Review specification section 2. Fractions use 0..1 unless marked otherwise."""
from copy import deepcopy
import json
import math
from pathlib import Path

DEFAULTS = {
    "preset": "general",
    "gate": {"total_cap": 8, "dimension_cap": 4, "reason_cap": 2, "improvement_margin": .1, "worst_k": 5},
    "calibration_resolution": [1920,1080],
    "inputs": {"background": [128,128,128], "aspect": "flag", "path_mode": "redacted",
               "contour_delta": 16, "plate_delta": 16, "plate_pixels": 4, "alpha_delta": 0},
    "assets": {"opaque": 245, "edge_window": 11, "color_delta": 40, "grey_chroma": 15,
               "contour_alpha": 64, "min_area": 12, "line_tolerance": .8, "min_blobs": 3,
               "rotation_angles": [45,60,72,90,120,180], "size_cv": .15, "texture_std": 3, "min_period": 5,
               "limits": {"fringe": .25, "grey_rim": .25, "straight": 48, "mirror": .97,
                          "radial": .95, "round_blobs": .78, "repeat": .55, "square": .88}},
    "blob": {"elongation": 3., "saturation": 64, "level": 100, "bright_level": 200, "min_area": 8, "small_bins": [4, 16, 64, 256],
             "radius": 8, "contrast": 25, "profiles": 32, "width_error": 1.2,
             "roundness_error": .18, "count_error": .5},
    "breakdown": {"tile": 256, "window": 6, "unpredictable": 32, "p95_floor": 24,
                  "fraction_floor": .025, "cumulative": 65, "cumulative_ratio": .65, "grade_floor": 20, "encoder": True,
                  "qp": 24, "packet_floor": 2048, "canny_levels": [[20,60],[40,110],[80,180]], "flash": 25, "spike": 8, "spike_mad": 3,
                  "band": [30, 225], "shift": 4, "min_band": 16, "saturation": 35,
                  "hue_bins": 12, "rainbow_bins": 5, "hue_drift": .35,
                  "flare_level": 245, "flare_fraction": .003, "focus_ratio": 4,
                  "transfer_iou": .5, "ring_delta": .2, "shift_confidence": .8, "shift_hint": 2,
                  "bin_mass": .05, "flare_max": .25, "flare_background": 150,
                  "volume_recover": .1, "volume_texture": 8, "gradient_span": 35},
    "lang": "en",
    "keyframes": {"max": 8, "stages": 4, "feature_stride": 4, "fps": 30.,
                  "picks_per_second": 3., "flash_margin": 12.},
    "exposure": {"percentiles": [0.5, 5, 50, 95, 99.5], "difference": 12},  # M1
    "color": {"jump_de": 12., "jump_hue": 40., "min_tiles": 2, "clusters": 6, "samples": 8192, "seed": 42, "iterations": 30,
              "weight_error": .15, "histogram_error": .2, "epsilon": .05, "delta_e": 10, "saturation": .15},  # M2
    "curve": {"cover_thresh": 35, "cut_thresh": 45, "event_frames": 1, "power": .25,
              "power_range": [.1, 10], "power_steps": 200, "crossing": .5},  # M3, shared with M8
    "objects": {"top_n": 6, "min_overlap": .15, "area_error": .35, "spike_error": 1, "hue_error": .035},
    "shape": {"region": "cover", "levels": [50, 70, 100, 140], "bright_levels": [160, 200, 230], "min_area": 24, "large_area": 1024,
              "depth": 25, "relative": .5, "iou": .5, "min_cover": .01},  # M4
    "edge": {"disagreement": .6, "canny": [40, 110], "kernel": 5, "coarse_sigma": 3, "dark": 70,
             "sharpness": .25, "axis": 20, "aniso": .15, "radial": .08,
             "spikes": .5, "edge_density": .35},  # M5
    "texture": {"energy_delta": 4., "sigma": .30, "scale": .40, "highpass": 12, "block": 64,
                "profiles": 256, "contrast": 25, "minimum": 5, "radius": 8,
                "sigma_min": .25, "sigma_steps": 32, "offsets": [-.5, 0, .5],
                "blocks_per_axis": 5},  # M6
    "motion": {"stride": 1, "min_inliers": 8, "inlier_ratio": .5, "translation_fraction": .003, "spread": .01,
               "factor": 2, "floor": .005, "relative": .5, "features": 600,
               "quality": .01, "distance": 8, "window": 31, "levels": 4, "ransac": 2.0},  # M7
    "distribution": {"cell": .20, "clear": .6, "covered": .8},  # M8
    "transition": {"k": 1, "long_offsets": [2, 3, 4], "ink_thresh": 70, "hole_thresh": 35,
                   "opening": 3, "drop": 25, "seed_area": 40, "ratio": .15, "speed": .5,
                   "scale_range": [.9, 1.1, .05], "downsample": 1,
                   "dx": [-32, -16, 0, 16, 32], "dy": [-32, -16, 0, 16, 32]},  # M9
}


def load_config(config=None):
    """Return an independent defaults tree with nested dictionary or JSON overrides."""
    if isinstance(config, (str, Path)):
        config = json.loads(Path(config).read_text(encoding="utf-8"))

    def merge(target, changes):
        for key, value in changes.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                merge(target[key], value)
            else:
                target[key] = deepcopy(value)
        return target

    if config is not None and not isinstance(config,dict):
        raise ValueError("Expected configuration object")
    cfg = deepcopy(DEFAULTS)
    preset = (config or {}).get("preset","general")
    if preset == "occluded_overlay":
        merge(cfg, {"calibration_resolution":[1920,1080],
                    "motion":{"min_inliers":12,"inlier_ratio":.3,"spread":.006,"factor":3,"floor":.004},
                    "shape":{"min_area":40,"large_area":2000,"depth":25},
                    "transition":{"opening":5,"seed_area":40,"scale_range":[.8,2.6,.05],
                                  "dx":list(range(-120,121,20)), "dy":list(range(-80,81,20))}})
    elif preset != "general":
        raise ValueError("Unknown review preset")
    cfg = merge(cfg, config or {})
    validate(cfg)
    return cfg


def validate(cfg):
    fractions = set("disagreement min_overlap hue_error size_cv fringe grey_rim mirror radial round_blobs repeat square fraction_floor cumulative_ratio hue_drift flare_fraction transfer_iou ring_delta shift_confidence bin_mass flare_max volume_recover weight_error histogram_error crossing iou min_cover aniso quality inlier_ratio cell clear covered ratio translation_fraction".split())
    byte_keys = set("flash_margin contour_delta bright_level bright_levels opaque color_delta grey_chroma contour_alpha level unpredictable p95_floor flash saturation flare_level flare_background cover_thresh cut_thresh dark ink_thresh hole_thresh drop background band canny_levels levels".split())
    positive = set("fps picks_per_second top_n min_tiles tile window hue_bins min_band min_area radius profiles edge_window min_blobs min_period stages feature_stride max clusters samples iterations epsilon power_steps kernel coarse_sigma block highpass minimum sigma_min sigma_steps blocks_per_axis stride min_inliers factor features quality distance ransac k opening downsample calibration_resolution plate_pixels contrast".split())
    def finite_extra(value):
        if isinstance(value,dict):
            for v in value.values():
                finite_extra(v)
        elif isinstance(value,(list,tuple)):
            for v in value:
                finite_extra(v)
        elif isinstance(value,float) and not math.isfinite(value):
            raise ValueError("Non-finite extension configuration")
    def walk(value, default, path):
        key = path[-1] if path else ""
        if isinstance(default,dict):
            if not isinstance(value,dict):
                raise ValueError(f"Expected object at {path}")
            for k,v in value.items():
                if k in default:
                    walk(v,default[k],(*path,k))
                else:
                    finite_extra(v)
        elif isinstance(default,list):
            if not isinstance(value,list) or (not value and key!="long_offsets"):
                raise ValueError(f"Expected nonempty list at {path}")
            for v in value:
                walk(v,default[0],path)
        elif isinstance(default,(int,float)) and not isinstance(default,bool):
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                raise ValueError(f"Expected finite number at {path}")
            if isinstance(default,int) and not isinstance(value,int) and key not in ("percentiles","power_range","scale_range"):
                raise ValueError(f"Expected integer at {path}")
            if key not in ("dx","dy","offsets") and value<0 or key in positive and value<=0:
                raise ValueError(f"Invalid range at {path}")
            if key in fractions and value>1 or key in byte_keys and value>255 or key=="percentiles" and value>100:
                raise ValueError(f"Invalid range at {path}")
        elif not isinstance(value,type(default)):
            raise ValueError(f"Invalid type at {path}")
    walk(cfg,DEFAULTS,())
    if not 0 < cfg["gate"]["improvement_margin"] <= 1 or cfg["gate"]["worst_k"] < 1:
        raise ValueError("Invalid improvement margin or worst_k")
    if cfg["keyframes"]["picks_per_second"] < 1:
        raise ValueError("Expected at least one keyframe slot per second")
    for vals,n in [(cfg["inputs"]["background"],3),(cfg["calibration_resolution"],2)]:
        if len(vals)!=n:
            raise ValueError("Invalid color or resolution length")
    for vals in [cfg["edge"]["canny"],cfg["breakdown"]["band"],*cfg["breakdown"]["canny_levels"],cfg["curve"]["power_range"]]:
        if len(vals)!=2 or vals[0]>vals[1]:
            raise ValueError("Invalid interval")
    scale = cfg["transition"]["scale_range"]
    if len(scale)!=3 or not 0<scale[0]<=scale[1] or scale[2]<=0:
        raise ValueError("Invalid scale_range")
    if any(x<=0 for x in cfg["transition"]["long_offsets"]) or cfg["motion"]["quality"]<=0:
        raise ValueError("Motion quality and temporal offsets must be positive")
    if sorted(set(cfg["blob"]["small_bins"]))!=cfg["blob"]["small_bins"] or min(cfg["blob"]["small_bins"])<=0:
        raise ValueError("Component bins must increase from a positive size")
    if cfg["curve"]["power_range"][0]<=0 or cfg["edge"]["axis"]>180:
        raise ValueError("Invalid search or edge range")
    if cfg["breakdown"]["band"][1]>255 or cfg["inputs"]["alpha_delta"]>255 or cfg["inputs"]["plate_delta"]>255:
        raise ValueError("Input code value outside 0..255")
    if cfg["motion"]["min_inliers"]<2 or cfg["assets"]["contour_alpha"]>cfg["assets"]["opaque"]:
        raise ValueError("Invalid fit minimum or alpha interval")
    if cfg["edge"]["kernel"]%2==0 or cfg["breakdown"]["qp"]>51 or cfg["color"]["clusters"]>16:
        raise ValueError("Invalid kernel, encoder QP or palette size")
    if cfg["inputs"]["aspect"] not in ("flag","stretch") or cfg["inputs"]["path_mode"] not in ("redacted","relative"):
        raise ValueError("Invalid input policy")


def scaled_config(cfg, shape):
    cfg = deepcopy(cfg)
    h,w = shape
    cw,ch = cfg["calibration_resolution"]
    area = w*h/(cw*ch)
    for group,key in (("shape","min_area"),("shape","large_area"),("transition","seed_area")):
        cfg[group][key] = max(1,round(cfg[group][key]*area))
    cfg["shape"]["depth"] *= math.sqrt(area)
    cfg["blob"]["min_area"] = max(1,round(cfg["blob"]["min_area"]*area))
    cfg["blob"]["small_bins"] = sorted({max(1,round(n*area)) for n in cfg["blob"]["small_bins"]})
    t = cfg["transition"]
    t["opening"] = max(1,2*round((t["opening"]*math.sqrt(area)-1)/2)+1)
    for key,scale in (("dx",w/cw),("dy",h/ch)):
        t[key] = sorted({round(v*scale) for v in t[key]})
    return cfg

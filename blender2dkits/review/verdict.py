"""Render the evidence and gate decision for the published review packet."""
import json
from .gate import matched_lines
from numbers import Real
from pathlib import Path


def number(value):
    if isinstance(value, Real):
        return f"{value:.4g}"
    if isinstance(value, (tuple, list)):
        return ", ".join(number(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{key}={number(v)}" for key, v in value.items())
    return "n/a" if value is None else str(value)


def flag_line(flag):
    dim, metric, frame = flag["dim"], flag["metric"], flag["frame"]
    if isinstance(frame, int):
        frame = f"F{frame:04d}"
    prefix = f"{dim}\t{frame}\t{metric}\t"
    if dim == "M4" and metric in ("shape","object"):
        return prefix + flag["msg"] + (f" at {flag['bbox']}" if "bbox" in flag else "")
    a, b, rule = flag["ref"], flag["proto"], flag["threshold"]
    if a is None or b is None:
        return prefix + f"ref={number(a)} proto={number(b)}  {flag['msg']}"
    if (dim == "M8" or (dim == "M9" and metric not in ("p50","p90","seeds")) or
            (dim == "M7" and metric == "whole-plate") or (dim == "M5" and metric == "radial")):
        values = f"{100 * a:.4g}% vs {100 * b:.4g}%, diff {100 * abs(a - b):.4g} pts"
        threshold = (f"center/mean: ref < {100 * rule[0]:.4g}%, proto > {100 * rule[1]:.4g}%"
                     if metric == "center" else f"{100 * rule:.4g} pts")
    elif dim == "M7" and metric == "scale":
        values = f"ref zoom={(a - 1) * 100:+.4g}%  proto zoom={(b - 1) * 100:+.4g}%"
        threshold = f"{100 * rule:.4g} pts"
    else:
        values = f"ref={number(a)}  proto={number(b)}"
        if dim == "M5" and metric == "edge_density":
            values = f"{a:.4g}% vs {b:.4g}%, diff {abs(a-b):.4g} pts"
        if dim == "M2" and metric == "saturation":
            values = f"mean saturation: {100*a/255:.4g}% vs {100*b/255:.4g}%"
        relative = ((dim == "M6" and metric!="high_frequency") or (dim == "M2" and metric == "saturation") or
                    (dim == "M5" and metric != "axis") or (dim, metric) in (("M3", "power"), ("M9", "p50"), ("M9","p90"), ("M9","seeds")))
        threshold = f"{100 * rule:.4g}% relative" if relative else number(rule)
    return f"{prefix}{values}\trule={threshold}\t{flag['msg']}"


def reports(ctx, result, status, artifacts, inputs):
    out = ctx.out
    zh = ctx.config["lang"] == "zh"
    flags = result.flags
    failing = sorted({f["dim"] for f in flags})
    failed_names = ", ".join(failing) or "none"
    skipped_names = ", ".join(result.skipped) or "none"
    lines = [f"copied_reference = {result.copied_reference}", f"{len(flags)} flags, dims failing: {failed_names}, skipped: {skipped_names}"]
    if ctx.cv is None:
        dims = ", ".join(k for k, v in result.skipped.items() if v == "cv2 missing")
        if dims == ", ".join(f"M{i}" for i in range(2, 10)):
            dims = "M2..M9"
        if dims:
            lines.append(f"SKIPPED (cv2 missing): {dims} — install: python tools/review_env.py")
    for k, v in result.skipped.items():
        if v != "cv2 missing":
            lines.append(f"SKIPPED {k}: {v}")
    lines.extend(f"{f['id']}  {flag_line(f)}" for f in flags)
    ledger = "\n".join(lines)
    (out / "flags.txt").write_text(ledger + "\n", encoding="utf-8")
    doc = ["# " + ("复刻自审" if zh else "Reference vs prototype review"), ""]
    doc.extend([lines[0], "", f"Gate: **{result.gate['status']}**"])
    doc.extend(matched_lines(result.gate["deviations"]))
    stats = result.active_statistics
    doc += ["", f"Reviewed fps: {number(result.reviewed_fps)}. Source fps: {number(result.source_fps)}.",
            "", "## Active ranges", "", "| First | Last | Frames | MAE p50 | MAE p95 |",
            "|---:|---:|---:|---:|---:|"]
    for span in stats["ranges"]:
        doc.append("| {first} | {last} | {count} | {mae_p50:.3f} | {mae_p95:.3f} |".format(**span))
    doc += ["", "Worst frames by native MAE: " + ", ".join(f"F{f} ({e:.3f})" for f,e in stats["worst_frames"]),
            "", "Worst native tiles by MAE:"]
    for t in stats["worst_tiles"]:
        doc.append("- F{frame} at ({x}, {y}), MAE {mae:.3f}".format(**t))
    doc.extend([line for line in lines if line.startswith("SKIPPED")])
    doc += ["", "## " + ("输入" if zh else "Inputs"), "", *["- " + k + " = " + str(v) for k, v in inputs.items()],
            "", "| Frame | Selection |", "|---|---|", *
                [f"| F{f:04d} | {', '.join(r)} |" for f, r in ctx.keyframes.items()],
            "", "## 1. " + ("目检" if zh else "Visual inspection"), "",
            "Use same / different with specific evidence. “Roughly similar” is insufficient."]
    questions = ["Elements — what is missing or extra?", "Shapes — elongated or symmetric, round or torn, how many spikes and how thick?",
                 "Edges — hard or soft, trailing, jagged or broken?", "Colors — dominant, shadows, highlights, saturation and hue?",
                 "Texture — paint, pits, grain or clouds, at what scale?", "Layers and depth — independent planes, ordering and focus?",
                 "Motion — direction, scale and speed of each layer?", "Distribution — what occupies the center and each edge?"]
    sheet = result.checklist
    for key in sheet["frames"]:
        f = int(key)
        doc += ["", f"### F{f:04d}", "", "| Question | Same / different | One-line reason |", "|---|---|---|"]
        for i,q in enumerate(questions,1):
            cell = sheet["frames"][str(f)][f"V{i}"]
            doc.append(f"| V{i} {q} | {cell['decision']} | {cell['reason']} |")
    doc += ["", "## 2. " + ("盲审" if zh else "Blind review"), "", "[Blind review packet](blind/PROMPT.md)",
            "", f"Reviewer: {sheet['blind']['reviewer']}", "", "Verbatim blind assessment:", "", sheet["blind"]["text"], "", "## 3. " + ("测量" if zh else "Measurements"), "",
            "| Dimension | Result | Flags | CSV and charts |", "|---|---|---:|---|"]
    for dim, state in status.items():
        links = " ".join(f"[{Path(p).stem}]({p})" for p in artifacts.get(dim, []))
        doc.append(f"| {dim} | {state} | {sum(f['dim'] == dim for f in flags)} | {links} |")
    doc += ["", "## 4. " + ("问题清单" if zh else "Flags"), "", "```text", ledger, "```", "",
            "## 5. " + ("进化" if zh else "Evolution"), "",
            "For each user criticism, identify which check should have caught it. Record the change and backtest the triggering version."]
    doc += ["", "## Delivery gate", "", result.gate["status"]]
    doc.extend(f"- {reason}" for reason in result.gate["incomplete"] + result.gate["errors"])
    if result.gate["status"]=="ESCALATE":
        doc.append("[Escalation packet](ESCALATION.md)")
    if (out/"blind/challenge.json").is_file():
        doc += ["", "[First blind report](blind/pass1/REPORT.md) · [Measurement challenge](blind/challenge.json)"]
    if sheet["blind"].get("elements_sha256"):
        doc.append("[Reconciled pass-2 elements](blind/pass2/elements.json)")
    doc.extend(f"- Waived {w['id']}: {w['reason']} ({w['evidence']})" for w in result.gate["waivers"])
    (out / "VERDICT.md").write_text("\n".join(doc) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(dict(result,out="."), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

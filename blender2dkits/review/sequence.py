"""Numbered sequence discovery and inclusive plate segments."""
import json
from pathlib import Path
import re
from string import Formatter


def discover(root, pattern):
    regex = ""
    for literal, field, fmt, conversion in Formatter().parse(pattern):
        regex += re.escape(literal)
        if field is not None:
            if field != "frame" or conversion or "(?P<frame>" in regex:
                raise ValueError("Expected one {frame} field")
            regex += r"(?P<frame>\d+)"
    if "(?P<frame>" not in regex:
        raise ValueError("Missing {frame} field")
    ids = []
    for path in Path(root).glob(re.sub(r"\{frame[^}]*\}", "*", pattern)):
        name = path.relative_to(root).as_posix()
        match = re.fullmatch(regex, name)
        if match and path.is_file():
            f = int(match["frame"])
            if pattern.format(frame=f) == name:
                ids.append(f)
    if not ids:
        raise ValueError("No reference frames match the supplied pattern")
    return sorted(ids)


def segments_for(ids, segments, plate):
    if isinstance(segments, (Path, str)):
        segments = json.loads(Path(segments).read_text(encoding="utf8"))
    if segments is None:
        return [dict(start=ids[0], end=ids[-1], plate=ids[-1] if plate is None else plate)]
    if plate is not None:
        raise ValueError("Choose segments or plate_frame")
    result = []
    for item in segments:
        start, end = item["start"], item["end"]
        p = item.get("plate", end)
        if not start <= p <= end or result and start <= result[-1]["end"]:
            raise ValueError("Expected ordered disjoint segments with an internal plate")
        result.append(dict(start=start, end=end, plate=p))
    if any(not any(s["start"] <= f <= s["end"] for s in result) for f in ids):
        raise ValueError("Segments must cover all requested frames")
    return result

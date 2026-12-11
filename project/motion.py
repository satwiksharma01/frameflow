"""The moves a storyboard can ask for, and the speed arithmetic they share.

A clip's `speed` is IR keyframes against seconds of its source: each point an
`at` and a `value`, its `curve` how the speed reaches it from the point before
("hold" keeps the earlier speed until it; "linear", and "smooth", which a speed
treats as linear, move in a straight line). Before the first point the first
speed holds, after the last the last.
"""
import math

ZOOM = (1.05, 1.5)
SPEED = (0.25, 4.0)
EASE_SECONDS = 0.15
PUNCH_ZOOM = 1.15
PUSH_ZOOM = 1.1


def speed_keys(ramp: dict) -> list[dict]:
    """A storyboard ramp as IR speed keyframes: normal speed, easing to `speed` over
    EASE_SECONDS up to `from`, held to `to`, easing back to normal by `to` + EASE_SECONDS."""
    start, end, speed = ramp["from"], ramp["to"], ramp["speed"]
    return [{"at": max(0.0, round(start - EASE_SECONDS, 6)), "value": 1.0},   # near 0, a shorter ease
            {"at": start, "value": speed, "curve": "linear"},
                   {"at": end, "value": speed, "curve": "hold"},
                   {"at": round(end + EASE_SECONDS, 6), "value": 1.0, "curve": "linear"}]


def scale_keys(moves: list[dict], start: float, end: float, fps: float) -> list[dict] | None:
    """IR size keyframes for a scene's punches, pushes and pulls over source start..end, their
    times in seconds of the source; None without a zoom. A punch is a cut in size: a point at
    the size before it and one a frame later at its own, held."""
    frame, keys = 1 / fps, []
    for move in moves:
        if move["move"] == "punch":
            zoom = move.get("zoom", PUNCH_ZOOM)
            keys += [{"at": move["at"], "value": 1.0}, {"at": round(move["at"] + frame, 6), "value": zoom, "curve": "hold"}]
            if move.get("until") is not None:
                until = move["until"]
                keys += [{"at": until, "value": zoom}, {"at": round(until + frame, 6), "value": 1.0, "curve": "hold"}]
        elif move["move"] in ("push", "pull"):
            zoom = move.get("zoom", PUSH_ZOOM)
            a, b = move.get("from", start), move.get("to", end)
            first, last = (1.0, zoom) if move["move"] == "push" else (zoom, 1.0)
            keys += [{"at": a, "value": first}, {"at": b, "value": last}]
    return sorted(keys, key=lambda k: k["at"]) or None


def _segments(speed: list[dict] | None, start: float, end: float):
    """(a, b, speed at a, speed at b) for each straight piece of start..end."""
    if not speed:
        yield start, end, 1.0, 1.0
        return
    points = sorted(speed, key=lambda k: k["at"])
    edges = [(float("-inf"), points[0]["value"], "hold")] + \
            [(k["at"], k["value"], k.get("curve", "smooth")) for k in points] + \
            [(float("inf"), points[-1]["value"], "hold")]
    for (a, va, _), (b, vb, curve) in zip(edges, edges[1:]):
        lo, hi = max(a, start), min(b, end)
        if hi <= lo:
            continue
        if curve == "hold" or math.isinf(a) or math.isinf(b):
            yield lo, hi, va, va
        else:
            at = lambda s: va + (vb - va) * (s - a) / (b - a)
            yield lo, hi, at(lo), at(hi)


def _piece_time(a: float, b: float, va: float, vb: float) -> float:
    """Seconds to play source a..b, its speed moving straight from va to vb: ∫ ds / v."""
    if abs(vb - va) < 1e-12:
        return (b - a) / va
    return (b - a) * math.log(vb / va) / (vb - va)


def timeline_seconds(speed: list[dict] | None, source_in: float, source_out: float) -> float:
    """How long source_in..source_out plays at its speed."""
    return sum(_piece_time(*piece) for piece in _segments(speed, source_in, source_out))


def source_after(speed: list[dict] | None, source_in: float, timeline: float) -> float:
    """The source second reached after playing `timeline` seconds from source_in."""
    left = timeline
    for a, b, va, vb in _segments(speed, source_in, float("inf")):
        if math.isinf(b):       # the last speed holds for ever
            return a + left * va
        spent = _piece_time(a, b, va, vb)
        if spent >= left:
            if abs(vb - va) < 1e-12:
                return a + left * va
            k = (vb - va) / (b - a)        # v(s) = va + k (s - a); t = ln(v / va) / k
            return a + (va * math.exp(k * left) - va) / k
        left -= spent
    return source_in

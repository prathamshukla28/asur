"""OpenTimelineIO interchange adapter (Apache-2.0) - behind asur[generation].

Declaration-only shell. OTIO is the timeline interchange format; it lets an ASUR
Timeline round-trip to/from the industry-standard .otio form so other tools can
read it. The heavy dependency is imported lazily inside each call and raises a
clear error when the generation extra is absent. Module level stays stdlib-only
so the boundary linter and the stdlib control path never see opentimelineio.

The ASUR Timeline dict shape (``asur.editing.timeline.Timeline.to_dict()``) is
the source of truth; OTIO is only a transport. These functions never mutate the
Timeline and never touch the network.
"""

from __future__ import annotations

import json
from typing import Any

# OTIO metadata namespace that carries the authoritative ASUR Timeline dict. The
# ASUR dict is the source of truth (ASUR-VERSION-01); OTIO is a lossless transport,
# so we round-trip the full dict verbatim rather than lossily mapping fields. OTIO's
# AnyDictionary coerces nested Python containers on assignment, so the dict is stashed
# as a JSON string (which survives untouched) and parsed back on import.
_ASUR_METADATA_KEY = "asur"


def _require_otio() -> Any:
    """Import opentimelineio or raise a clear, actionable error. Never in CI."""
    try:  # pragma: no cover - requires the generation extra, never in CI
        import opentimelineio as otio  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "OTIO adapter needs the generation extra: "
            "pip install -e '.[generation]'. This never runs in CI."
        ) from exc
    return otio  # pragma: no cover


def _timeline_dict(timeline: Any) -> dict:
    to_dict = getattr(timeline, "to_dict", None)
    return to_dict() if callable(to_dict) else dict(timeline)


def _frames(seconds: float, rate: float) -> int:
    """Seconds -> a whole frame count at *rate* (NLE interchange is frame-based)."""
    return max(round(seconds * rate), 0)


def _lanes(clips: list[dict], rate: float) -> list[list[tuple[int, int, dict]]]:
    """Place clips on sequential lanes as ``(start_frame, duration_frames, clip)``.

    An OTIO Track is sequential: each child starts where the previous one ends,
    so a clip's position is set by the Gaps before it. ASUR clips carry an
    absolute ``timeline_start`` and may overlap on one ASUR track, so each clip
    goes on the first lane whose last clip has ended by then (a new lane, i.e. an
    extra OTIO track, only when it overlaps every existing one).
    """
    placed: list[tuple[int, int, dict]] = []
    for clip in clips:
        speed = float(clip.get("speed", 1.0)) or 1.0
        src_s = max(float(clip.get("out", 0.0)) - float(clip.get("in", 0.0)), 0.0)
        at_s = float(clip.get("timeline_start", 0.0))
        # Round the start and the END to frames (not the duration), so clips
        # that touch in seconds also touch in frames: no 1-frame overlap or gap.
        start, end = _frames(at_s, rate), _frames(at_s + src_s / speed, rate)
        placed.append((start, max(end - start, 0), clip))
    placed.sort(key=lambda item: item[0])  # stable: equal starts keep track order
    lanes: list[list[tuple[int, int, dict]]] = []
    ends: list[int] = []
    for start, dur, clip in placed:
        for i, lane_end in enumerate(ends):
            if start >= lane_end:
                lanes[i].append((start, dur, clip))
                ends[i] = start + dur
                break
        else:
            lanes.append([(start, dur, clip)])
            ends.append(start + dur)
    return lanes


def to_otio(timeline: Any) -> Any:  # pragma: no cover - needs the generation extra
    """Convert an ASUR Timeline (or its to_dict()) to an OTIO Timeline.

    Requires asur[generation]; raises RuntimeError otherwise. Human-run, local-only.
    Builds the standard OTIO track/clip structure for interoperability, and stashes
    the authoritative ASUR dict in timeline metadata so ``from_otio`` is lossless.

    Time units: ASUR stores seconds; OTIO ``RationalTime(value, rate)`` counts
    frames, so every time is converted to whole frames at the timeline ``fps``.
    Each clip sits at its ``timeline_start`` (Gaps fill the space before it), its
    ``source_range`` starts at the clip's ``in`` point, and its duration is the
    time it occupies on the timeline, ``(out - in) / speed``. A speed other than
    1.0 is also recorded as a ``LinearTimeWarp`` effect. Audio tracks are
    exported with the Audio track kind.
    """
    otio = _require_otio()
    data = _timeline_dict(timeline)
    resolution = data.get("resolution", {})

    otio_timeline = otio.schema.Timeline(name=str(data.get("timeline_id", "")))
    otio_timeline.metadata[_ASUR_METADATA_KEY] = json.dumps(data, sort_keys=True)
    otio_timeline.metadata["resolution"] = {
        "width": resolution.get("w"),
        "height": resolution.get("h"),
    }

    rate = float(data.get("fps", 30))
    for track in data.get("tracks", []):
        kind = (otio.schema.TrackKind.Audio if track.get("type") == "audio"
                else otio.schema.TrackKind.Video)
        track_id = str(track.get("track_id", ""))
        for lane_no, lane in enumerate(_lanes(list(track.get("clips", [])), rate)):
            name = track_id if lane_no == 0 else f"{track_id}#{lane_no + 1}"
            otio_track = otio.schema.Track(name=name, kind=kind)
            position = 0
            for start, dur, clip in lane:
                if start > position:
                    otio_track.append(otio.schema.Gap(
                        source_range=otio.opentime.TimeRange(
                            start_time=otio.opentime.RationalTime(0, rate),
                            duration=otio.opentime.RationalTime(start - position, rate),
                        )
                    ))
                otio_clip = otio.schema.Clip(
                    name=str(clip.get("clip_id", "")),
                    source_range=otio.opentime.TimeRange(
                        start_time=otio.opentime.RationalTime(
                            _frames(float(clip.get("in", 0.0)), rate), rate),
                        duration=otio.opentime.RationalTime(dur, rate),
                    ),
                )
                speed = float(clip.get("speed", 1.0))
                if speed != 1.0:
                    otio_clip.effects.append(otio.schema.LinearTimeWarp(time_scalar=speed))
                otio_clip.metadata[_ASUR_METADATA_KEY] = json.dumps(clip, sort_keys=True)
                otio_track.append(otio_clip)
                position = start + dur
            otio_timeline.tracks.append(otio_track)
    return otio_timeline


def from_otio(otio_obj: Any) -> dict:  # pragma: no cover - needs the generation extra
    """Convert an OTIO Timeline back into an ASUR Timeline dict.

    Requires asur[generation]; raises RuntimeError otherwise. Human-run, local-only.
    Reads back the authoritative ASUR dict stashed in metadata so the round-trip is
    lossless; fails closed (ASUR-GATE-01) if the OTIO object was not produced by
    ``to_otio`` and carries no ASUR metadata.
    """
    _require_otio()
    metadata = getattr(otio_obj, "metadata", {}) or {}
    payload = metadata.get(_ASUR_METADATA_KEY)
    if not isinstance(payload, str):
        raise TypeError(
            "OTIO object carries no ASUR timeline metadata; refusing to guess "
            "a lossy reconstruction (ASUR-GATE-01)."
        )
    return json.loads(payload)

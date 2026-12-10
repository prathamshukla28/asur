"""The mirrored slide transitions match ffmpeg's own, minus its out-of-bounds line.

ffmpeg's ``slideup`` / ``slideleft`` xfade read one row (column) past the end
of each plane on the first transition frame when the offset falls on a frame,
which is a garbage line at best and a SIGSEGV at worst (fixed upstream in
FFmpeg 16a4ce48c7). The adapter runs them as ``slidedown`` / ``slideright`` on
flipped frames instead. Real ffmpeg (opt-in ``pytest -m integration``) on small
frames, so this is fast: every frame must be pixel-identical to the plain
transition away from that one line, and the first transition frame (progress
1.0, which shows only the outgoing scene) must equal the outgoing frame exactly.
"""

from __future__ import annotations

import subprocess

import pytest

from asur.core.binaries import ffmpeg_bin
from asur.generation.adapters import ffmpeg

pytestmark = pytest.mark.integration

W, H, FPS = 64, 96, 30
# Offsets 1.0 s and 2.0 s land exactly on frames 30 and 60: the crashing case.
DURATIONS = [1.0, 1.0, 1.12]
TRANSITION_S = 0.12


def _inputs() -> list[str]:
    args: list[str] = []
    for k, dur in enumerate(DURATIONS):
        length = dur + (TRANSITION_S if k < len(DURATIONS) - 1 else 0.0)
        args += [
            "-f", "lavfi", "-i",
            f"testsrc2=s={W}x{H}:r={FPS}:d={length:.3f},hue=h={k * 120},format=yuv420p",
        ]
    return args


def _frame_md5s(graph: str, label: str = "[v]") -> list[str]:
    proc = subprocess.run(
        [ffmpeg_bin(), "-v", "error", *_inputs(), "-filter_complex", graph, "-map", label,
         "-pix_fmt", "yuv444p", "-f", "framemd5", "-"],
        capture_output=True, text=True, timeout=120, check=True,
    )
    return [ln.rsplit(",", 1)[-1].strip() for ln in proc.stdout.splitlines() if not ln.startswith("#")]


def _plain_graph(transition: str) -> str:
    parts, prev, offset = [], "[0:v]", 0.0
    for k in range(1, len(DURATIONS)):
        offset += DURATIONS[k - 1]
        label = "[v]" if k == len(DURATIONS) - 1 else f"[x{k}]"
        parts.append(f"{prev}[{k}:v]xfade=transition={transition}:duration={TRANSITION_S:.3f}"
                     f":offset={offset:.3f}{label}")
        prev = label
    return ";".join(parts)


@pytest.mark.parametrize(
    ("transition", "crop"),
    [("slideup", f"crop={W}:{H - 1}:0:1"), ("slideleft", f"crop={W - 1}:{H}:1:0")],
)
def test_mirrored_slide_matches_ffmpegs_slide_off_the_bad_line(transition, crop):
    plain = _plain_graph(transition)
    mirrored = ffmpeg._xfade_graph(DURATIONS, transition=transition, transition_s=TRANSITION_S)
    assert f"transition={transition}" not in mirrored

    full_plain, full_mirrored = _frame_md5s(plain), _frame_md5s(mirrored)
    assert len(full_plain) == len(full_mirrored) == round(sum(DURATIONS) * FPS)
    # Away from the line ffmpeg reads out of bounds, every frame is identical.
    assert _frame_md5s(f"{plain};[v]{crop}[c]", "[c]") == _frame_md5s(f"{mirrored};[v]{crop}[c]", "[c]")
    # Only the first frame of each transition may differ at all.
    differing = {i for i, (a, b) in enumerate(zip(full_plain, full_mirrored)) if a != b}
    assert differing <= {30, 60}


def test_first_transition_frame_is_exactly_the_outgoing_frame():
    mirrored = ffmpeg._xfade_graph(DURATIONS, transition="slideup", transition_s=TRANSITION_S)
    joined = _frame_md5s(mirrored)
    outgoing = _frame_md5s("[0:v]format=yuv444p[v]")
    assert joined[30] == outgoing[30]

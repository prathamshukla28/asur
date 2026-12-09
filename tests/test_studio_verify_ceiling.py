"""Studio scripts judge a finished video against the final-render ceiling.

``studio/edit_video.py`` trims to TARGET_SECONDS (24 s) and ``studio/render_demo.py``
stitches nine narrated sections, so both produce full final videos. They used
to call ``verify_render`` with its default ceiling, which is the 15 s HERO-PROOF
cap, so a correct 19 s edit printed ``status: fail``. Each output must be judged
against the ceiling that applies to it: the platform's final-render ceiling
(``hero_proof.final_render_cap_s``), the same one ``build_final_render`` uses.

The probe is faked (1080x1920, 19.2 s) so these run offline with no ffmpeg.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from asur.generation import hero_proof

STUDIO = Path(__file__).resolve().parent.parent / "studio"
NINETEEN_SECONDS = 19.2


def _load_studio(name: str):
    path = STUDIO / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_studio_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def nineteen_second_video(tmp_path, monkeypatch):
    """A file that probes as a correct 1080x1920 vertical video, 19.2 s long."""
    video = tmp_path / "variant_punchy.mp4"
    video.write_bytes(b"\x00")
    monkeypatch.setattr(hero_proof, "_ffprobe_available", lambda: True)
    monkeypatch.setattr(
        hero_proof,
        "_probe_dimensions_duration",
        lambda _path: (1080, 1920, NINETEEN_SECONDS),
    )
    return video


def test_hero_cap_still_fails_a_19s_video(nineteen_second_video):
    """Control: the default (hero-proof) ceiling is 15 s and does fail 19 s."""
    report = hero_proof.verify_render(nineteen_second_video)
    assert report["status"] == "fail"


def test_final_render_cap_matches_platform_bands():
    assert hero_proof.final_render_cap_s() == float("inf")  # Instagram: no band
    assert hero_proof.final_render_cap_s("youtube_shorts") == 60.0
    assert hero_proof.final_render_cap_s("youtube_long") == 1200.0


def test_edit_video_passes_a_19s_edit(nineteen_second_video, monkeypatch, capsys):
    edit_video = _load_studio("edit_video")
    monkeypatch.setattr(edit_video, "edit", lambda *a, **k: [nineteen_second_video])

    assert edit_video.main(["--input", str(nineteen_second_video)]) == 0

    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if nineteen_second_video.name in ln and "status:" in ln)
    assert "status:pass" in line, out


def test_render_demo_passes_a_19s_reel(nineteen_second_video, monkeypatch, capsys):
    render_demo = _load_studio("render_demo")
    monkeypatch.setattr(render_demo, "render", lambda *a, **k: nineteen_second_video)

    assert render_demo.main([]) == 0

    out = capsys.readouterr().out
    assert "status : pass" in out, out
    assert "status : fail" not in out

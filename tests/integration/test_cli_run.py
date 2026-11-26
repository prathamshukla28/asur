"""Full `asur run`: real render + measured viral check + publish gate (needs ffmpeg)."""

from __future__ import annotations

import json

import pytest

from asur.cli import main
from asur.core.workspace import Workspace

pytestmark = pytest.mark.integration


def test_run_end_to_end_produces_mp4_trail_and_measured_check(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ASUR_LLM", raising=False)
    code = main([
        "run", "--idea", "why most people waste money on AI tools",
        "--takeaway", "cancel AI subscriptions that run the same underlying model",
        "--project", str(tmp_path), "--self-approve", "--platform", "youtube_shorts",
    ])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert "VIRAL_CHECK_APPROVED" in out  # measured check ran on the real file
    ws = Workspace(tmp_path, tmp_path.name)
    render = ws.load_latest("render")
    viral = ws.load_latest("viral_check")
    assert render is not None and viral is not None
    video = render.body["final_video"]
    assert video.endswith(".mp4")
    # The viral check is bound to the exact bytes on disk.
    from asur.tools.pipeline import file_sha256

    assert file_sha256(video) in viral.body["bundle_hashes"].values()
    # Every scored dimension is backed by measured/plan components.
    for d in viral.body["dimensions"]:
        assert (d["score"] is None) == (d["status"] == "unknown")
    # The run log records the state machine's real progress.
    log = (tmp_path / ".asur" / "runs" / "run-1.jsonl").read_text().splitlines()
    states = [json.loads(line).get("tokens", {}).get("state") for line in log]
    assert "QA" in states


def test_stop_at_gate_one_then_self_approve_resumes_with_real_renders(tmp_path, capsys, monkeypatch):
    """README flow, real ffmpeg: HOLD at human gate #1, then re-run with --self-approve.

    The re-run regenerates the script; its own earlier hooks must not count as
    repeats, so it clears the originality check and human gate #1 and renders.
    """
    monkeypatch.delenv("ASUR_LLM", raising=False)
    argv = ["run", "--idea", "why most people waste money on AI tools",
            "--takeaway", "cancel AI subscriptions that run the same underlying model",
            "--project", str(tmp_path), "--no-voice"]
    assert main(argv) == 1
    out = capsys.readouterr().out
    assert "HELD at HERO_PROOF_APPROVED" in out
    assert (tmp_path / "youtube" / tmp_path.name / "render" / "hero-proof.mp4").is_file()

    code = main([*argv, "--self-approve"])
    out = capsys.readouterr().out
    assert code in (0, 1)  # a silent render may still HOLD later, at the publish checks
    assert "[HOLD] originality" not in out
    assert "[->] HERO_PROOF_APPROVED" in out
    assert "[->] QA" in out

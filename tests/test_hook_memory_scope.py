"""Hook memory is scoped to catch repeats ACROSS videos, not re-runs of one project.

One project is one video. Re-running the same project (the same idea twice, or
the README's "stop at gate #1, then re-run with --self-approve" flow) must not
see its own earlier hooks as repeats. A different project that reuses the same
hooks must still be flagged as derivative by the originality check.
"""

from __future__ import annotations

import pytest

from asur.cli import main
from asur.core.gate import HOLD, SHIP
from asur.core.workspace import Workspace
from asur.generation.render import RenderError
from asur.script.hook_memory import HookMemory
from asur.tools import pipeline

IDEA = "why most people waste money on AI tools"
TAKEAWAY = "list every AI subscription you pay for and cancel the ones that run the same underlying model"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.delenv("ASUR_LLM", raising=False)


def _originality(result) -> dict:
    return next(r for r in result.gate.reasons if r["check"] == "originality")


def _chain(root, project_id):
    ws = Workspace(root, project_id).ensure()
    return pipeline.build_script_chain(ws, IDEA, platform="instagram_reels", takeaway=TAKEAWAY)


def test_prior_hook_texts_can_exclude_one_project(tmp_path):
    mem = HookMemory(tmp_path).ensure()
    mem.record(hook_text="mine", event="generated", project_id="this")
    mem.record(hook_text="theirs", event="generated", project_id="other")
    mem.record(hook_text="shared", event="published", project_id="this")
    mem.record(hook_text="shared", event="published", project_id="other")

    assert mem.prior_hook_texts() == ["mine", "theirs", "shared"]
    assert mem.prior_hook_texts(exclude_project="this") == ["theirs", "shared"]
    assert mem.prior_hook_texts(exclude_project="other") == ["mine", "shared"]


def test_same_idea_twice_in_one_project_still_ships(tmp_path):
    first = _chain(tmp_path, "proj")
    second = _chain(tmp_path, "proj")
    assert first.gate.disposition == SHIP
    assert _originality(second)["disposition"] == SHIP, _originality(second)
    assert second.gate.disposition == SHIP
    # The run is still recorded (append-only audit trail), just not self-compared.
    assert len(HookMemory(tmp_path).all_records()) == 2 * len(first.artifacts["hooks"].body["hooks"])


def test_a_different_project_reusing_the_hooks_is_flagged(tmp_path):
    assert _chain(tmp_path, "video-one").gate.disposition == SHIP
    other = _chain(tmp_path, "video-two")
    assert _originality(other)["disposition"] == HOLD
    assert "derivative" in _originality(other)["reason"]
    assert other.gate.disposition == HOLD


def test_gate_one_then_self_approve_resumes_past_the_script_gate(tmp_path, capsys, monkeypatch):
    """The README flow: stop at human gate #1, watch the hero proof, re-run with --self-approve.

    Rendering is stubbed so this runs without ffmpeg: the hero proof "verifies",
    and the full render fails, so the approved re-run stops at FULL_GENERATION,
    which proves it cleared the script gate (originality) and human gate #1.
    """
    hero = tmp_path / "hero-proof.mp4"
    monkeypatch.setattr(pipeline, "render_hero_proof",
                        lambda *a, **k: {"path": str(hero), "verify": {"status": "pass"}})
    argv = ["run", "--idea", IDEA, "--takeaway", TAKEAWAY, "--project", str(tmp_path), "--no-voice"]

    assert main(argv) == 1
    out = capsys.readouterr().out
    assert "HELD at HERO_PROOF_APPROVED" in out and "HUMAN_APPROVAL_REQUIRED" in out

    def no_render(*a, **k):
        raise RenderError("render stubbed out in this test")

    monkeypatch.setattr(pipeline, "render_final", no_render)
    assert main([*argv, "--self-approve"]) == 1
    out = capsys.readouterr().out
    assert "[HOLD] originality" not in out
    assert "[->] SCRIPT_APPROVED" in out
    assert "[->] HERO_PROOF_APPROVED" in out
    assert "HELD at FULL_GENERATION" in out


def test_a_second_project_in_the_same_root_holds_on_originality(tmp_path, capsys, monkeypatch):
    def no_render(*a, **k):
        raise RenderError("render stubbed out in this test")

    monkeypatch.setattr(pipeline, "render_hero_proof", no_render)
    argv = ["run", "--idea", IDEA, "--takeaway", TAKEAWAY, "--project", str(tmp_path),
            "--no-voice", "--self-approve"]
    assert main([*argv, "--project-id", "video-one"]) == 1
    assert "HELD at HERO_PROOF_READY" in capsys.readouterr().out  # past the script gate
    assert main([*argv, "--project-id", "video-two"]) == 1
    out = capsys.readouterr().out
    assert "HELD at SCRIPT_APPROVED" in out
    assert "[HOLD] originality: selected hook is derivative of a prior hook" in out

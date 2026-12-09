"""SDXL images get distinct, reproducible seeds, and the seed is recorded.

``dispatch.run_job`` used to call the image adapter as ``adapter(prompt, out)``,
so every SDXL image ran on the adapter's default seed 0 and the backgrounds of
one video came out alike. ``produce_assets`` now seeds image job ``i`` (in plan
order) with ``base_seed + i``, passes it through ``params['seed']``, and records
it in the asset's ``provenance['seed']``.

No model is loaded: ``torch``, ``diffusers`` and ``PIL`` are replaced in
``sys.modules`` with small fakes, so the real ``sdxl.generate`` code path runs
(device pick, generator seeding, provenance) without torch, weights or a GPU.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from asur.core.envelope import make_artifact
from asur.generation.produce import produce_assets

PROJECT_ID = "test-sdxl-seeds"


class _FakeImage:
    size = (832, 1216)

    def resize(self, size, _resample):
        img = _FakeImage()
        img.size = size
        return img

    def crop(self, box):
        img = _FakeImage()
        img.size = (box[2] - box[0], box[3] - box[1])
        return img

    def save(self, path, format=None):
        Path(path).write_bytes(b"\x89PNG fake")


@pytest.fixture
def fake_sdxl_stack(monkeypatch):
    """Install fake torch/diffusers/PIL; return the seeds torch.Generator received."""
    generator_seeds: list[int] = []

    class _Generator:
        def __init__(self, device=None):
            self.device = device

        def manual_seed(self, seed):
            generator_seeds.append(seed)
            return self

    def _unavailable():
        return False

    torch = types.ModuleType("torch")
    torch.float16 = "float16"
    torch.float32 = "float32"
    torch.Generator = _Generator
    torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=_unavailable))
    torch.cuda = types.SimpleNamespace(is_available=_unavailable)

    class _Pipeline:
        @classmethod
        def from_pretrained(cls, _model_id, **_kwargs):
            return cls()

        def to(self, _device):
            return self

        def enable_attention_slicing(self):
            return None

        def __call__(self, **_kwargs):
            return types.SimpleNamespace(images=[_FakeImage()])

    diffusers = types.ModuleType("diffusers")
    diffusers.StableDiffusionXLPipeline = _Pipeline

    pil_image = types.ModuleType("PIL.Image")
    pil_image.LANCZOS = 1
    pil = types.ModuleType("PIL")
    pil.Image = pil_image

    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "diffusers", diffusers)
    monkeypatch.setitem(sys.modules, "PIL", pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", pil_image)
    return generator_seeds


def _image_plan(n_images: int):
    jobs = [
        {
            "job_id": f"job-{i:02d}-scene-{i:02d}-background",
            "target_asset": f"scene-{i:02d}-background",
            "model": "SDXL",
            "params": {"media_type": "image", "source_strategy": "ai_image", "prompt": f"scene {i}"},
            "depends_on": [],
        }
        for i in range(n_images)
    ]
    # A skipped FFmpeg job in the middle must not consume an image index.
    jobs.insert(1, {
        "job_id": "job-99-scene-00-onscreen-text",
        "target_asset": "scene-00-onscreen-text",
        "model": "FFmpeg",
        "params": {"media_type": "graphic"},
        "depends_on": ["scene-00-background"],
    })
    return make_artifact(
        kind="generation_plan",
        project_id=PROJECT_ID,
        body={"subject": "seeds", "job_count": len(jobs), "jobs": jobs},
        status="ready",
    )


def _seeds(result):
    return [asset["provenance"]["seed"] for asset in result["assets"]]


def test_each_sdxl_image_gets_its_own_seed(fake_sdxl_stack, tmp_path):
    result = produce_assets(_image_plan(3), out_dir=str(tmp_path))

    assert _seeds(result) == [0, 1, 2]
    assert fake_sdxl_stack == [0, 1, 2]  # the seeds torch actually used
    assert len(result["backgrounds"]) == 3


def test_base_seed_is_configurable(fake_sdxl_stack, tmp_path):
    result = produce_assets(_image_plan(3), out_dir=str(tmp_path), base_seed=1000)

    assert _seeds(result) == [1000, 1001, 1002]
    assert fake_sdxl_stack == [1000, 1001, 1002]


def test_seeds_are_reproducible(fake_sdxl_stack, tmp_path):
    plan = _image_plan(4)
    first = produce_assets(plan, out_dir=str(tmp_path / "a"), base_seed=42)
    second = produce_assets(plan, out_dir=str(tmp_path / "b"), base_seed=42)

    assert _seeds(first) == _seeds(second) == [42, 43, 44, 45]
    # The plan artifact itself is not mutated with seeds.
    assert all("seed" not in job["params"] for job in plan.body["jobs"])

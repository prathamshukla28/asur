"""The v1 and v2 brand-guide generators write different PDFs.

``guides/make_brand_guide.py`` (v2, the current guide) writes
``ASUR-Complete-Guide.pdf`` and says the previous edition is kept as
``ASUR-Complete-Guide-v1.pdf``. ``guides/make_brand_guide_v1.py`` used to write
``ASUR-Complete-Guide.pdf`` too, so running it overwrote the current guide.

The first test reads each script's ``__main__`` block with ``ast`` (no
reportlab needed, so it runs in CI). The second actually runs both scripts on
copies in a temp dir and needs reportlab (the ``guides`` extra); it skips
without it.
"""

from __future__ import annotations

import ast
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

GUIDES = Path(__file__).resolve().parent.parent / "guides"
V1 = "make_brand_guide_v1.py"
V2 = "make_brand_guide.py"


def _main_block_pdf_names(script: Path) -> list[str]:
    """Every ``*.pdf`` string literal inside the script's ``if __name__ == "__main__":``."""
    tree = ast.parse(script.read_text(encoding="utf-8"), str(script))
    for node in tree.body:
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
        ):
            return [
                sub.value
                for stmt in node.body
                for sub in ast.walk(stmt)
                if isinstance(sub, ast.Constant)
                and isinstance(sub.value, str)
                and sub.value.endswith(".pdf")
            ]
    raise AssertionError(f"{script.name} has no __main__ block")


def test_v1_and_v2_write_different_files():
    v1_names = _main_block_pdf_names(GUIDES / V1)
    v2_names = _main_block_pdf_names(GUIDES / V2)
    assert v2_names == ["ASUR-Complete-Guide.pdf"]
    # The v2 guide names the previous edition's file; v1 must write exactly that.
    assert v1_names == ["ASUR-Complete-Guide-v1.pdf"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_running_v1_leaves_the_v2_guide_untouched(tmp_path):
    pytest.importorskip("reportlab")
    for name in (V1, V2):
        shutil.copy(GUIDES / name, tmp_path / name)

    def run(name: str) -> None:
        subprocess.run([sys.executable, name], cwd=tmp_path, check=True, capture_output=True)

    run(V2)
    v2_pdf = tmp_path / "ASUR-Complete-Guide.pdf"
    assert v2_pdf.is_file()
    v2_hash = _sha256(v2_pdf)

    run(V1)
    v1_pdf = tmp_path / "ASUR-Complete-Guide-v1.pdf"
    assert v1_pdf.is_file(), sorted(p.name for p in tmp_path.iterdir())
    assert _sha256(v2_pdf) == v2_hash, "running the v1 script overwrote the v2 guide"
    assert _sha256(v1_pdf) != v2_hash

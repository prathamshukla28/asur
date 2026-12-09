"""Optional-dependency declarations match what the code actually imports.

pyproject.toml pinned ``librosa`` in the ``generation`` extra although nothing
imports it, while ``demucs`` and ``uroman`` (studio/lyric_video/timing.py) and
``reportlab`` (every guides/ PDF builder) were imported but declared nowhere, so
no ``pip install -e .[...]`` could set those scripts up.

This test parses every ``.py`` file under asur/, studio/ and guides/ with
``ast`` (imports inside functions included, nothing executed) and checks that
each third-party top-level import is declared in some optional extra. It only
reads files, so it stays stdlib-only, no-network, no-GPU.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

tomllib = pytest.importorskip(
    "tomllib",
    reason="tomllib is stdlib only on Python >= 3.11; skip the metadata check below it",
)

ROOT = Path(__file__).resolve().parent.parent
SCANNED_DIRS = ("asur", "studio", "guides")

# Import name -> distribution name, where they differ beyond "_" vs "-".
_DIST_FOR_IMPORT = {
    "PIL": "pillow",
}


def _normalize(dist: str) -> str:
    return dist.strip().lower().replace("_", "-")


def _requirement_name(requirement: str) -> str:
    name = requirement.strip()
    for sep in ("==", ">=", "<=", "~=", "!=", "<", ">", "[", ";", " "):
        idx = name.find(sep)
        if idx != -1:
            name = name[:idx]
    return _normalize(name)


def _optional_dependencies() -> dict[str, list[str]]:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["optional-dependencies"]


def _declared() -> set[str]:
    return {
        _requirement_name(req)
        for reqs in _optional_dependencies().values()
        for req in reqs
    }


def _third_party_imports() -> dict[str, set[str]]:
    """Map each third-party distribution name to the files that import it."""
    found: dict[str, set[str]] = {}
    for top_dir in SCANNED_DIRS:
        for path in sorted((ROOT / top_dir).rglob("*.py")):
            # Scripts under studio/ and guides/ import sibling scripts by bare
            # name (e.g. `from make_brand_guide import ...`); inside the asur
            # package every first-party import is `asur.` or relative.
            siblings: set[str] = set()
            if top_dir != "asur":
                siblings = {p.stem for p in path.parent.glob("*.py")}
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    top = module.split(".")[0]
                    if top in sys.stdlib_module_names or top == "asur" or top in siblings:
                        continue
                    dist = _normalize(_DIST_FOR_IMPORT.get(top, top))
                    found.setdefault(dist, set()).add(str(path.relative_to(ROOT)))
    return found


def test_scan_sees_known_third_party_imports() -> None:
    """Guard the scanner itself: lazy, in-function imports are found."""
    found = _third_party_imports()
    for dist in ("torch", "diffusers", "pillow", "faster-whisper", "anthropic"):
        assert dist in found, sorted(found)


def test_every_third_party_import_is_declared() -> None:
    declared = _declared()
    missing = {
        dist: sorted(files)
        for dist, files in _third_party_imports().items()
        if dist not in declared
    }
    assert not missing, f"imported but not declared in any optional extra: {missing}"


def test_lyric_and_guide_dependencies_are_declared() -> None:
    declared = _declared()
    for dist in ("demucs", "uroman", "reportlab"):
        assert dist in declared, f"{dist} is imported but undeclared; declared={sorted(declared)}"


def test_librosa_is_not_declared() -> None:
    """librosa is imported nowhere, so it must not be installed by any extra."""
    assert "librosa" not in _third_party_imports()
    assert "librosa" not in _declared()


def test_lyrics_and_guides_extras_are_pinned() -> None:
    extras = _optional_dependencies()
    for extra in ("lyrics", "guides"):
        for req in extras[extra]:
            assert "==" in req, f"{extra} dependency {req!r} is not pinned"

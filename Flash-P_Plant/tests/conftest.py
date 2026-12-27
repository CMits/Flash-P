"""Shared pytest fixtures for the trim3 pipeline tests.

Tests run offline from Flash-P_Plant:  python3 -m pytest
"""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHARED = ROOT / "Agent" / "shared"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Scripts import each other as top-level modules (light_io, schemas, provenance ...).
if str(SHARED) not in sys.path:
    sys.path.insert(0, str(SHARED))


@pytest.fixture
def shared_dir() -> Path:
    return SHARED


@pytest.fixture
def net_copy(tmp_path):
    """Factory: copy a fixture network into tmp and return its path (tests may write freely)."""
    def _copy(name: str) -> Path:
        src = FIXTURES / name
        if not src.is_dir():
            raise FileNotFoundError(f"no fixture network {name!r} under {FIXTURES}")
        dst = tmp_path / name
        shutil.copytree(src, dst)
        return dst
    return _copy

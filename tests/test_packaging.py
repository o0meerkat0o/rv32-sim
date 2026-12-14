"""Packaging metadata and the version flag stay consistent."""

import re
import sys
from pathlib import Path

import pytest

import rv32
from rv32.cli import main

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_version_is_semver_like():
    assert re.fullmatch(r"\d+\.\d+\.\d+", rv32.__version__)


def test_version_flag_prints_package_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"rv32-sim {rv32.__version__}"


def test_version_is_single_sourced():
    assert 'dynamic = ["version"]' in PYPROJECT
    assert 'attr = "rv32.__version__"' in PYPROJECT
    assert not re.search(r'^version\s*=\s*"', PYPROJECT, re.MULTILINE)


def test_console_script_points_at_main():
    assert 'rv32 = "rv32.cli:main"' in PYPROJECT
    assert callable(main)


def test_every_subpackage_module_is_packaged():
    # Only the flat ``rv32`` package is listed, so no subpackage may exist unlisted.
    assert 'packages = ["rv32"]' in PYPROJECT
    assert not [p for p in (ROOT / "rv32").iterdir() if p.is_dir() and p.name != "__pycache__"]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib needs Python 3.11+")
def test_pyproject_parses_and_declares_entry_point():
    import tomllib

    data = tomllib.loads(PYPROJECT)
    assert data["project"]["scripts"]["rv32"] == "rv32.cli:main"
    assert data["project"]["name"] == "rv32-sim"

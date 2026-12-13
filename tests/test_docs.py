"""Keep the architecture note in step with the code it describes."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCH = (ROOT / "docs" / "ARCHITECTURE.md").read_text()


def test_every_module_is_documented():
    modules = sorted(p.name for p in (ROOT / "rv32").glob("*.py")
                     if p.name not in ("__init__.py", "__main__.py"))
    missing = [m for m in modules if f"`rv32/{m}`" not in ARCH]
    assert not missing, f"modules missing from docs/ARCHITECTURE.md: {missing}"


def test_documented_modules_exist():
    import re
    for name in set(re.findall(r"`rv32/(\w+\.py)`", ARCH)):
        assert (ROOT / "rv32" / name).exists(), name


def test_readme_links_architecture_note():
    assert "docs/ARCHITECTURE.md" in (ROOT / "README.md").read_text()

import shutil
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def template_snapshot(tmp_path: Path) -> Path:
    """复制工作区模板，使 Copier 直接使用待审查的文件。"""
    source = tmp_path / "source"
    source.mkdir()
    shutil.copy2(REPOSITORY_ROOT / "copier.yml", source)
    shutil.copytree(
        REPOSITORY_ROOT / "template",
        source / "template",
        ignore=shutil.ignore_patterns("__pycache__", ".ruff_cache"),
    )
    return source

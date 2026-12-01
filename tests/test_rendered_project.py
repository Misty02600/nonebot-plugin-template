import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest
from copier import run_copy

pytestmark = pytest.mark.integration

AUTHOR = 'Template "Author"'
ANSWERS = {
    "repo_owner": "TemplateTest",
    "author_name": AUTHOR,
    "author_email": "author@example.invalid",
}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("module_name", "class"),
        ("module_name", "_json"),
        ("module_name", "json"),
        ("repo_owner", "owner--name"),
        ("repo_name", "-invalid"),
        ("repo_name", "a" * 101),
        ("author_name", "   "),
        ("author_email", "invalid"),
    ],
)
def test_invalid_answers(template_snapshot: Path, tmp_path: Path, key: str, value: str):
    with pytest.raises(ValueError, match=key):
        run_copy(
            str(template_snapshot),
            tmp_path / "plugin",
            data={**ANSWERS, key: value},
            defaults=True,
        )


@pytest.mark.parametrize("length", [42, 71])
def test_rendered_literals_fit_after_wrapping(
    template_snapshot: Path, tmp_path: Path, length: int
):
    """覆盖 URL 和模块名恰好需要换行、但字符串本身仍能放在一行的情况。"""
    destination = tmp_path / "plugin"
    run_copy(
        str(template_snapshot),
        destination,
        data={**ANSWERS, "repo_name": "x" * length},
        defaults=True,
    )
    subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        cwd=destination,
        check=True,
    )


def test_long_plugin_passes_quality_checks(template_snapshot: Path, tmp_path: Path):
    destination = tmp_path / "plugin"
    repo_name = "nonebot-plugin-" + "a" * 85
    run_copy(
        str(template_snapshot),
        destination,
        data={**ANSWERS, "repo_name": repo_name},
        defaults=True,
    )
    for args in (
        ["sync", "--all-groups", "--all-extras"],
        ["run", "--no-sync", "ruff", "check", "."],
        ["run", "--no-sync", "ruff", "format", "--check", "."],
        ["run", "--no-sync", "basedpyright"],
        ["run", "--no-sync", "pytest"],
    ):
        subprocess.run(["uv", *args], cwd=destination, check=True)
    for source in (
        destination / "tests/test_handlers.py",
        *destination.glob("src/*/*.py"),
    ):
        assert all(len(line) <= 88 for line in source.read_text("utf-8").splitlines())

    # 模拟下游启用 localstore 并实际创建目录；起手插件本身未依赖它。
    subprocess.run(
        ["uv", "add", "--group", "test", "nonebot-plugin-localstore>=0.7.4,<1"],
        cwd=destination,
        check=True,
    )
    probe = destination / "tests/test_storage.py"
    probe.write_text(
        """from pathlib import Path
from tempfile import gettempdir

from nonebot import require


def test_storage(app):
    storage = require("nonebot_plugin_localstore")
    for directory in (storage.get_data_dir, storage.get_cache_dir, storage.get_config_dir):
        path = directory("test-plugin")
        assert path.is_dir()
        assert path.is_relative_to(Path(gettempdir()).resolve())
        assert not path.is_relative_to(Path.cwd())
""",
        "utf-8",
    )
    subprocess.run(
        ["uv", "run", "--no-sync", "pytest", "tests/test_storage.py"],
        cwd=destination,
        check=True,
    )
    assert not any(
        (destination / name).exists() for name in ("data", "cache", "config")
    )


def test_custom_module_build_and_identity(template_snapshot: Path, tmp_path: Path):
    destination = tmp_path / "plugin"
    run_copy(
        str(template_snapshot),
        destination,
        data={**ANSWERS, "module_name": "custom_plugin"},
        defaults=True,
    )
    with (destination / "pyproject.toml").open("rb") as file:
        config = tomllib.load(file)
    assert config["project"]["authors"] == [
        {"name": AUTHOR, "email": ANSWERS["author_email"]}
    ]
    assert config["tool"]["commitizen"]["version_provider"] == "pep621"
    assert set(p.name for p in (destination / "tests").iterdir()) == {
        "__init__.py",
        "conftest.py",
        "fake.py",
        "test_handlers.py",
    }

    subprocess.run(["uv", "build", "--no-sources"], cwd=destination, check=True)
    (wheel,) = (destination / "dist").glob("*.whl")
    (sdist,) = (destination / "dist").glob("*.tar.gz")
    with zipfile.ZipFile(wheel) as archive:
        files = archive.namelist()
        assert "custom_plugin/__init__.py" in files
        assert any(p.endswith(".dist-info/licenses/LICENSE") for p in files)
        metadata = next(p for p in files if p.endswith(".dist-info/METADATA"))
        assert b"License-Expression: MIT" in archive.read(metadata).splitlines()
    with tarfile.open(sdist) as archive:
        assert any(
            p.endswith("/src/custom_plugin/__init__.py") for p in archive.getnames()
        )
        assert any(p.endswith("/LICENSE") for p in archive.getnames())

import subprocess
from pathlib import Path

import pytest
import yaml
from copier import run_copy, run_update

pytestmark = pytest.mark.integration


def snapshot(repo: Path, version: str | None = None) -> None:
    """把临时工作树保存为可供 Copier 检出的版本。"""

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    parent = ["-p", "HEAD"] if (repo / ".git").exists() else []
    if not parent:
        git("init", "-b", "main")
        git("config", "user.name", "Template Test")
        git("config", "user.email", "template@example.invalid")
    git("add", "-A")
    revision = git("commit-tree", git("write-tree"), *parent, "-m", version or "plugin")
    git("update-ref", "HEAD", revision)
    if version:
        git("update-ref", f"refs/tags/{version}", revision)


def test_upgrade_preserves_downstream_plugin(template_snapshot: Path, tmp_path: Path):
    source = template_snapshot
    config = source / "copier.yml"
    current = config.read_text("utf-8")
    legacy = yaml.safe_load(current)
    del legacy["_exclude"]
    config.write_text(yaml.safe_dump(legacy, allow_unicode=True), "utf-8")
    snapshot(source, "v0.1.0")

    project = tmp_path / "plugin"
    run_copy(
        f"git+{source.as_uri()}",
        project,
        data={
            "repo_owner": "Consumer",
            "repo_name": "consumer-plugin",
            "module_name": "custom_plugin",
            "author_name": "Plugin Author",
            "author_email": "author@example.invalid",
        },
        defaults=True,
    )
    answers = project / ".copier-answers.yml"
    initial = yaml.safe_load(answers.read_text("utf-8"))
    assert initial["_commit"] == "v0.1.0"

    package = project / "src/custom_plugin"
    new_handlers = package / "bot/handlers/__init__.py"
    new_handlers.parent.mkdir(parents=True)
    (package / "handlers.py").rename(new_handlers)
    (project / "tests/test_handlers.py").unlink()
    owned = {
        "README.md": "# Consumer plugin\n",
        "src/custom_plugin/__init__.py": "from .bot import handlers\n",
        "src/custom_plugin/config.py": "setting = 1\n",
        "tests/fake.py": "user_id = 123\n",
    }
    for path, content in owned.items():
        (project / path).write_text(content, "utf-8")
    # 两边分别修改同一受控文件的不同位置，检查三方合并。
    managed = project / "ruff.toml"
    managed.write_text(managed.read_text("utf-8") + "\n# consumer rule\n", "utf-8")
    snapshot(project)

    config.write_text(current, "utf-8")
    template = source / "template"
    for path in [
        "README.md.jinja",
        "src/{{ module_name }}/__init__.py.jinja",
        "src/{{ module_name }}/config.py",
        "src/{{ module_name }}/handlers.py",
        "tests/fake.py",
        "tests/test_handlers.py.jinja",
    ]:
        (template / path).write_text("changed upstream\n", "utf-8")
    rules = template / "ruff.toml"
    rules.write_text("# upstream rule\n" + rules.read_text("utf-8"), "utf-8")
    snapshot(source, "v0.2.0")

    run_update(project, skip_answered=True, overwrite=True)
    assert yaml.safe_load(answers.read_text("utf-8")) == {
        **initial,
        "_commit": "v0.2.0",
    }
    assert (
        managed.read_text("utf-8") == rules.read_text("utf-8") + "\n# consumer rule\n"
    )
    for path, content in owned.items():
        assert (project / path).read_text("utf-8") == content
    assert new_handlers.is_file()
    assert not (package / "handlers.py").exists()
    assert not (project / "tests/test_handlers.py").exists()
    assert not list(project.rglob("*.rej"))
    subprocess.run(["git", "diff", "--check"], cwd=project, check=True)

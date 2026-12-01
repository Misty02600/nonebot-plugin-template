from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class NewRecipeHarness:
    template: Path
    environment: dict[str, str]
    call_log: Path

    def invoke(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ("just", "--justfile", str(self.template / "justfile"), *arguments),
            cwd=self.template,
            env=self.environment,
            check=False,
            text=True,
            encoding="utf-8",
            capture_output=True,
        )

    def read_calls(self) -> list[dict[str, Any]]:
        if not self.call_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.call_log.read_text(encoding="utf-8").splitlines()
        ]


@pytest.fixture
def new_recipe_harness(tmp_path: Path, template_snapshot: Path) -> NewRecipeHarness:
    if shutil.which("pwsh") is None or shutil.which("just") is None:
        pytest.skip("pwsh and just are required")

    template = tmp_path / "template"
    template.mkdir()
    shutil.copy2(REPOSITORY_ROOT / "justfile", template / "justfile")

    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    call_log = tmp_path / "calls.jsonl"
    capture_script = tmp_path / "capture.py"
    capture_script.write_text(
        """from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

tool, *arguments = sys.argv[1:]
with Path(os.environ["CALL_LOG"]).open("a", encoding="utf-8") as file:
    file.write(json.dumps({"tool": tool, "arguments": arguments}) + "\\n")
if tool == "git" and arguments[-2:] == ["rev-parse", "--show-toplevel"]:
    print(os.environ["STUB_TEMPLATE_ROOT"])
elif tool == "git" and arguments[-3:] == ["remote", "get-url", "origin"]:
    print("git@github.com:TemplateFork/nonebot-plugin-template.git")
elif tool == "git" and arguments[:1] == ["ls-remote"]:
    print("0" * 40 + "\\tHEAD")
elif tool == "gh" and arguments == ["api", "user", "--jq", ".login"]:
    print("Authenticated-Owner")
elif tool == "git" and ("init" in arguments or "config" in arguments):
    sys.exit(subprocess.call([os.environ["STUB_REAL_GIT"], *arguments]))
elif tool == "uvx":
    os.environ["PATH"] = os.environ["STUB_ORIGINAL_PATH"]
    options = arguments[arguments.index("copy") + 1:-2]
    sys.exit(subprocess.call([sys.executable, "-m", "copier", "copy", *options,
                              os.environ["STUB_SOURCE"], arguments[-1]]))
""",
        encoding="utf-8",
    )
    for tool in ("uvx", "git", "gh"):
        if os.name == "nt":
            python = sys.executable.replace("'", "''")
            capture = str(capture_script).replace("'", "''")
            (bin_directory / f"{tool}.ps1").write_text(
                f"& '{python}' '{capture}' '{tool}' @args\nexit $LASTEXITCODE\n",
                "utf-8",
            )
        else:
            script = bin_directory / tool
            cmd = shlex.join([sys.executable, str(capture_script), tool])
            script.write_text(f'#!/bin/sh\nexec {cmd} "$@"\n', "utf-8")
            script.chmod(0o755)

    environment = os.environ.copy()
    environment["PATH"] = f"{bin_directory}{os.pathsep}{environment['PATH']}"
    if sys.platform == "win32":
        environment["PATHEXT"] = f".PS1;{environment.get('PATHEXT', '')}"
    environment["STUB_ORIGINAL_PATH"] = os.environ["PATH"]
    environment["STUB_SOURCE"] = str(template_snapshot)
    environment["STUB_REAL_GIT"] = str(shutil.which("git"))
    # 作者身份只在目标目录下生效，验证 includeIf 使用了新仓库的位置。
    identity = tmp_path / "identity"
    identity.write_text(
        "[user]\nname = Git Author\nemail = author@example.invalid\n", "utf-8"
    )
    config = tmp_path / "gitconfig"
    config.write_text(
        f'[includeIf "gitdir:{tmp_path.as_posix()}/**/nonebot-plugin-stub/.git"]\n'
        f'path = "{identity.as_posix()}"\n',
        "utf-8",
    )
    environment["GIT_CONFIG_GLOBAL"] = str(config)
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["CALL_LOG"] = str(call_log)
    environment["STUB_TEMPLATE_ROOT"] = str(template.resolve())
    return NewRecipeHarness(template, environment, call_log)


@pytest.mark.integration
@pytest.mark.parametrize("custom", [False, True])
def test_new_passes_target_and_git_identity(
    new_recipe_harness: NewRecipeHarness, custom: bool
):
    harness = new_recipe_harness
    parent = harness.template.parent
    args = ["new"]
    owner = "Authenticated-Owner"
    if custom:
        parent = parent / "plugin projects"
        parent.mkdir()
        owner = "Plugin-Org"
        args += [
            "--parent",
            "../plugin projects",
            "--owner",
            owner,
            "--module",
            "custom_plugin",
        ]
    result = harness.invoke(*args, "nonebot-plugin-stub", "private")
    assert result.returncode == 0, result.stderr

    target = parent / "nonebot-plugin-stub"
    module = "custom_plugin" if custom else "nonebot_plugin_stub"
    assert (target / "src" / module / "handlers.py").is_file()
    calls = harness.read_calls()
    git = [c["arguments"] for c in calls if c["tool"] == "git"]
    for key in ("user.name", "user.email"):
        assert ["-C", str(target), "config", "--get", key] in git
    (copier,) = [c["arguments"] for c in calls if c["tool"] == "uvx"]
    assert copier[-2:] == [
        "https://github.com/TemplateFork/nonebot-plugin-template.git",
        str(target),
    ]
    assert {
        f"repo_owner={owner}",
        "repo_name=nonebot-plugin-stub",
        "author_name=Git Author",
        "author_email=author@example.invalid",
    } <= set(copier)
    if custom:
        assert "module_name=custom_plugin" in copier
    gh = [c["arguments"] for c in calls if c["tool"] == "gh"]
    assert (["api", "user", "--jq", ".login"] in gh) == (not custom)
    assert gh[-1] == [
        "repo",
        "create",
        f"{owner}/nonebot-plugin-stub",
        "--private",
        "--source",
        str(target),
        "--remote",
        "origin",
        "--push",
    ]


@pytest.mark.integration
def test_generated_pr_protects_main(tmp_path: Path):
    if shutil.which("just") is None or shutil.which("pwsh") is None:
        pytest.skip("pwsh and just are required")
    shutil.copy2(REPOSITORY_ROOT / "template/justfile", tmp_path)
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / ("gh.cmd" if os.name == "nt" else "gh")
    gh.write_text(
        "@echo %*\n" if os.name == "nt" else '#!/bin/sh\necho "$@"\n', "utf-8"
    )
    gh.chmod(0o755)
    env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}
    for branch in ("main", "feature"):
        subprocess.run(
            ["git", "symbolic-ref", "HEAD", f"refs/heads/{branch}"],
            cwd=tmp_path,
            check=True,
        )
        result = subprocess.run(
            ["just", "pr"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if branch == "main":
            assert result.returncode != 0
            assert "不能在 main 分支向 main 创建 PR" in result.stderr
        else:
            assert result.returncode == 0, result.stderr
            assert result.stdout.splitlines() == [
                "pr create --base main --fill",
                "pr view --web",
            ]

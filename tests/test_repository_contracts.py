from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("tree", [ROOT, ROOT / "template"])
def test_ci_python_matrix_and_dependencies(tree: Path):
    workflow = yaml.safe_load((tree / ".github/workflows/ci.yml").read_text("utf-8"))
    test = workflow["jobs"]["test"]
    assert test["strategy"]["matrix"]["python-version"] == [
        "3.11",
        "3.12",
        "3.13",
        "3.14",
    ]
    commands = [s["run"] for s in test["steps"] if "run" in s]
    assert "uv sync --no-dev --group test" in commands
    assert all("--all-extras" not in cmd for cmd in commands)
    assert "uv run --no-sync pytest" in commands


def test_generated_ci_checks_each_pr_and_cancels_superseded_runs():
    path = ROOT / "template/.github/workflows/ci.yml"
    # BaseLoader 保留 Actions 的 on 键和表达式原文。
    ci = yaml.load(path.read_text("utf-8"), Loader=yaml.BaseLoader)
    assert ci["on"]["pull_request"] == {"branches": ["main"]}
    assert ci["concurrency"] == {
        "group": "${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }


def test_release_jobs_share_validated_artifacts_with_scoped_permissions():
    path = ROOT / "template/.github/workflows/release.yml"
    workflow = yaml.safe_load(path.read_text("utf-8"))
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert {name: job["permissions"] for name, job in jobs.items()} == {
        "validate": {"contents": "read"},
        "publish-pypi": {"id-token": "write"},
        "github-release": {"contents": "write"},
    }
    assert jobs["publish-pypi"]["needs"] == "validate"
    assert jobs["publish-pypi"]["environment"]["name"] == "release"
    assert set(jobs["github-release"]["needs"]) == {"validate", "publish-pypi"}

    (uploaded,) = [
        step["with"]["name"]
        for step in jobs["validate"]["steps"]
        if step.get("uses", "").startswith("actions/upload-artifact@")
    ]
    for name in ("publish-pypi", "github-release"):
        steps = jobs[name]["steps"]
        actions = [s["uses"].split("@")[0] for s in steps if "uses" in s]
        assert "actions/checkout" not in actions
        assert [
            s["with"]["name"]
            for s in steps
            if s.get("uses", "").startswith("actions/download-artifact@")
        ] == [uploaded]
    assert any(
        "uv publish --trusted-publishing always" in s.get("run", "")
        for s in jobs["publish-pypi"]["steps"]
    )

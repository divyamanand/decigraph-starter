"""Release metadata: one version source, and a pinned GitHub Action."""
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import yaml

import decigraph

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT_VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
ACTION = yaml.safe_load((ROOT / "action.yml").read_text())
README = (ROOT / "README.md").read_text()


def test_package_version_matches_pyproject():
    assert decigraph.__version__ == PYPROJECT_VERSION


def test_cli_version_matches_pyproject():
    out = subprocess.run(
        [sys.executable, "-m", "decigraph", "--version"], capture_output=True, text=True, cwd=ROOT
    )
    assert out.returncode == 0, out.stderr
    assert (out.stdout + out.stderr).strip() == f"decigraph {PYPROJECT_VERSION}"


def test_version_is_not_hardcoded_in_package():
    source = (ROOT / "src" / "decigraph" / "__init__.py").read_text()
    assert PYPROJECT_VERSION not in source


def _action_run_scripts():
    return [s["run"] for s in ACTION["runs"]["steps"] if "run" in s]


def test_action_installs_from_action_path_only():
    installs = [r for r in _action_run_scripts() if "pip install" in r]
    assert installs, "action must install DeciGraph"
    for script in installs:
        assert "$GITHUB_ACTION_PATH" in script
        assert "git+" not in script and "http" not in script


def test_action_has_no_unpinned_remote_references():
    text = (ROOT / "action.yml").read_text()
    assert "@main" not in text and "@master" not in text
    assert "git+" not in text
    for step in ACTION["runs"]["steps"]:
        if "uses" in step:
            assert re.search(r"@v\d+(\.\d+){0,2}$|@[0-9a-f]{40}$", step["uses"]), step["uses"]


def test_readme_examples_use_version_tag():
    action_refs = re.findall(r"uses:\s*Hemlata009/decigraph-starter@(\S+)", README)
    assert action_refs, "README must show the Action usage"
    assert all(re.fullmatch(r"v\d+(?:\.\d+\.\d+)?", r) for r in action_refs), action_refs
    assert "@main" not in README


def test_readme_documents_how_v1_tag_moves():
    assert re.search(r"^#+ .*(Versioning|Release)", README, re.M)
    assert "`v1`" in README and "moving tag" in README
    assert "v1.0.0" in README or "immutable" in README

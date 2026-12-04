"""X3: the Action never silently passes; doctor warns about gaps; samples are pinned and bounded."""
import json
import re
from pathlib import Path

import yaml

from decigraph import doctor
from decigraph.cli import main

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "action.yml").read_text()
ACTION = yaml.safe_load(TEXT)
STEP = next(step for step in ACTION["runs"]["steps"] if step.get("id") == "review")
README = (ROOT / "README.md").read_text()
PINNED = re.compile(r"@(?:[0-9a-f]{40}|v\d+\.\d+\.\d+)(?:\s|$)")


def test_action_has_no_early_silent_pass():
    script = STEP["run"]
    assert "nothing to review" not in script
    assert "[ ! -d .decisions ]" not in script
    assert not re.search(r'result=passed[^\n]*\n\s*exit 0', script)


def test_comment_step_is_not_skipped_when_decisions_were_deleted():
    comment = next(s for s in ACTION["runs"]["steps"] if "Comment" in s.get("name", ""))
    assert "hashFiles" not in comment["if"]


def test_action_pins_its_own_dependencies():
    for step in ACTION["runs"]["steps"]:
        if "uses" in step:
            assert PINNED.search(step["uses"] + " "), step["uses"]


def sample_blocks():
    return re.findall(r"```yaml\n(.*?)```", README, re.S)


def workflow_sample():
    return next(block for block in sample_blocks() if "uses: " in block and "decigraph" in block)


def test_readme_sample_is_pinned_and_bounded():
    sample = workflow_sample()
    for line in re.findall(r"uses:\s*(\S+)", sample):
        assert PINNED.search(line + " "), line
    workflow = yaml.safe_load(sample)
    assert "concurrency" in workflow
    assert all("timeout-minutes" in job for job in workflow["jobs"].values())


def test_readme_says_codeowners_and_branch_protection_must_cover_github():
    gate = README[README.index("### Making it a real gate"):]
    gate = gate[:gate.index("### Versioning")]
    assert "/.github/" in gate and "workflow" in gate.lower() and "Code Owners" in gate


def repo_with(tmp_path, codeowners=None, workflow=None):
    (tmp_path / ".decisions").mkdir()
    (tmp_path / ".decisions" / "config.yaml").write_text("", encoding="utf-8")
    if codeowners is not None:
        (tmp_path / ".github").mkdir(exist_ok=True)
        (tmp_path / ".github" / "CODEOWNERS").write_text(codeowners, encoding="utf-8")
    if workflow is not None:
        (tmp_path / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
        (tmp_path / ".github" / "workflows" / "decisions.yml").write_text(workflow, encoding="utf-8")
    return tmp_path


GOOD_WORKFLOW = """name: d
on: pull_request
concurrency:
  group: d-${{ github.ref }}
  cancel-in-progress: true
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4.2.2
      - uses: Hemlata009/decigraph-starter@v1.0.0
"""


def messages(root):
    return doctor.inspect(root, False)["warnings"]


def test_doctor_warns_when_codeowners_does_not_cover_github(tmp_path):
    root = repo_with(tmp_path, "/.decisions/ @org/owners\n", GOOD_WORKFLOW)
    assert any(".github/" in w and "CODEOWNERS" in w for w in messages(root))


def test_doctor_is_quiet_when_github_is_covered(tmp_path):
    root = repo_with(tmp_path, "/.decisions/ @org/owners\n/.github/ @org/owners\n", GOOD_WORKFLOW)
    assert messages(root) == []


def test_doctor_warns_when_no_codeowners_at_all(tmp_path):
    root = repo_with(tmp_path, None, GOOD_WORKFLOW)
    assert any(".github/" in w for w in messages(root))


def test_doctor_warns_about_unbounded_and_unpinned_workflow(tmp_path):
    loose = GOOD_WORKFLOW.replace("    timeout-minutes: 10\n", "").replace(
        "concurrency:\n  group: d-${{ github.ref }}\n  cancel-in-progress: true\n", "").replace("@v1.0.0", "@v1")
    root = repo_with(tmp_path, "/.github/ @o/x\n", loose)
    joined = " ".join(messages(root))
    assert "timeout-minutes" in joined and "concurrency" in joined and "pinned" in joined


def test_doctor_ignores_workflows_that_do_not_use_decigraph(tmp_path):
    root = repo_with(tmp_path, "/.github/ @o/x\n", "name: x\non: push\njobs: {}\n")
    assert messages(root) == []


def test_doctor_cli_lists_warnings(tmp_path, monkeypatch, capsys):
    repo_with(tmp_path, "/.decisions/ @o/x\n", GOOD_WORKFLOW)
    monkeypatch.chdir(tmp_path)
    main(["doctor"])
    assert ".github/" in capsys.readouterr().out
    main(["doctor", "--json"])
    assert json.loads(capsys.readouterr().out)["warnings"]

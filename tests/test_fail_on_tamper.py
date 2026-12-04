"""The `tamper` fail-on tier, the doctor command and the honest-gate documentation."""
import json
from pathlib import Path

import pytest
import yaml

from conftest import git
from decigraph import review
from decigraph.cli import build_parser, main
from decigraph.review import Finding, ReviewReport

ROOT = Path(__file__).resolve().parent.parent


def report(*findings):
    return ReviewReport(base="main", head="HEAD", findings=list(findings))


@pytest.mark.parametrize("code", sorted(review.TAMPER_WARNING_CODES))
def test_tamper_fails_on_each_tampering_warning(code):
    assert report(Finding(code, "warning", "x")).failed("tamper")


def test_tamper_fails_on_errors_but_not_on_plain_conflicts():
    assert report(Finding("hash_mismatch", "error", "x")).failed("tamper")
    assert not report(Finding("accepted_decisions_conflict", "conflict", "x")).failed("tamper")


def test_tamper_ignores_agent_unconfirmed_and_other_warnings():
    assert not report(Finding("unconfirmed_agent_decision", "warning", "x")).failed("tamper")
    assert not report(Finding("unconfirmed", "warning", "x")).failed("tamper")
    assert not report(Finding("something_else", "warning", "x")).failed("tamper")
    assert not report(Finding("policy_changed", "warning", "x", new=False)).failed("tamper")


def test_existing_levels_unchanged():
    warn = report(Finding("policy_changed", "warning", "x"))
    assert not warn.failed("never") and not warn.failed("errors") and not warn.failed("conflicts")
    assert warn.failed("warnings")
    assert report(Finding("c", "conflict", "x")).failed("conflicts")
    assert not report(Finding("c", "conflict", "x")).failed("errors")
    assert list(review.FAIL_LEVELS)[:4] == ["never", "errors", "conflicts", "warnings"]


def test_every_tamper_code_is_documented():
    assert set(review.TAMPER_CODE_DOCS) == set(review.TAMPER_WARNING_CODES)
    assert all(text.strip() for text in review.TAMPER_CODE_DOCS.values())
    assert "unconfirmed" not in review.TAMPER_WARNING_CODES


def test_cli_accepts_tamper_and_keeps_conflicts_default(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "init")
    assert main(["review", "--base", "HEAD", "--head", "HEAD", "--fail-on", "tamper"]) == 0
    assert build_parser().parse_args(["review", "--base", "x"]).fail_on == "conflicts"


def test_action_default_is_tamper_and_documented():
    action = yaml.safe_load((ROOT / "action.yml").read_text())
    spec = action["inputs"]["fail-on"]
    assert spec["default"] == "tamper"
    assert "tamper" in spec["description"] and "conflicts" in spec["description"]


def test_doctor_reports_and_exits_zero(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    for word in ("CODEOWNERS", "verify_approvals", "fail-on", "shallow", "version"):
        assert word in out
    assert "CODEOWNERS covers .decisions/: absent" in out
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @asha\n")
    assert main(["doctor"]) == 0
    assert "CODEOWNERS covers .decisions/: present" in capsys.readouterr().out


def test_doctor_json(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    main(["init"])
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["codeowners"] == "absent" and data["verify_approvals"] is False


def test_init_prints_codeowners_recommendation(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    out = capsys.readouterr().out
    assert "CODEOWNERS" in out and "/.decisions/" in out
    assert not (git_repo / ".github").exists()


def test_docs_are_honest():
    readme = (ROOT / "README.md").read_text()
    assert "the real gate" not in readme.lower()
    assert "audit trail" not in readme.lower()
    assert "Making it a real gate" in readme
    for needle in ("CODEOWNERS", "branch protection", "verify_approvals", "fail-on: tamper",
                   "admin", "local-only", "pull-requests: read", "lock"):
        assert needle in readme, needle
    model = (ROOT / "docs" / "security-model.md").read_text().lower()
    for needle in ("careless agent", "rogue agent", "malicious contributor", "malicious admin",
                   "prevented", "detected", "not covered"):
        assert needle in model, needle

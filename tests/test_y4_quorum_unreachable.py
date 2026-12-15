"""H11: an impossible quorum is reported (doctor, validate, review) instead of silently deadlocking."""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import PolicyViolation
from decigraph.service.policy import DecisionPolicy

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")

SOLE_OWNER = "approvers: [asha@example.com]\nallow_self_approval: false\n"
SMALL_POOL = ("required_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n"
              "path_approvers:\n  - path: src/db\n    approvers: [asha@example.com]\n")
DISJOINT = ("path_approvers:\n  - path: src/db\n    approvers: [asha@example.com]\n"
            "  - path: src/ui\n    approvers: [ben@example.com]\n")


def config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def run_json(capsys, *argv):
    code = main([*argv, "--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("text", [SOLE_OWNER, SMALL_POOL])
def test_doctor_warns_about_an_unreachable_quorum(git_repo, monkeypatch, capsys, text):
    config(git_repo, text)
    DecisionService(git_repo)
    monkeypatch.chdir(git_repo)
    code, data = run_json(capsys, "doctor")
    assert code == 0
    assert any("quorum_unreachable" in warning for warning in data["warnings"]), data["warnings"]


def test_a_healthy_policy_has_no_quorum_warning(git_repo, monkeypatch, capsys):
    config(git_repo, "required_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n"
                     "allow_self_approval: false\n")
    DecisionService(git_repo)
    monkeypatch.chdir(git_repo)
    _, data = run_json(capsys, "doctor")
    assert not any("quorum_unreachable" in warning for warning in data["warnings"])


def test_validate_warns_and_counts(git_repo, monkeypatch, capsys):
    config(git_repo, SOLE_OWNER)
    DecisionService(git_repo)
    monkeypatch.chdir(git_repo)
    code, data = run_json(capsys, "validate")
    assert code == 0
    assert "quorum_unreachable" in [issue["code"] for issue in data["issues"]]
    assert data["counts"]["warnings"] >= 1


def test_scope_touching_rules_with_no_common_approver_is_reported(git_repo, monkeypatch, capsys):
    config(git_repo, DISJOINT)
    service = DecisionService(git_repo)
    service.propose(Decision(title="Share a cache layer", summary="S",
                             scope=Scope(paths=["src/db/cache.py", "src/ui/cache.ts"])), actor=ASHA)
    monkeypatch.chdir(git_repo)
    _, data = run_json(capsys, "validate")
    found = [issue for issue in data["issues"] if issue["code"] == "quorum_unreachable"]
    assert found and "src/db" in found[0]["message"] and "src/ui" in found[0]["message"]


def test_review_reports_it(git_repo):
    config(git_repo, SOLE_OWNER)
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "propose")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "quorum_unreachable"]
    assert found and all(f.level == "warning" for f in found)
    assert not report.failed("conflicts")


def test_path_rule_error_message_is_plain_text_with_a_fix():
    policy = DecisionPolicy.parse("path_approvers:\n  - path: src/db\n    approvers: [asha@example.com]\n"
                                  "lead_approvers: [asha@example.com]\n")
    with pytest.raises(PolicyViolation) as caught:
        policy.check_scope("accept", BEN, Scope(paths=["src/db"]))
    text = str(caught.value)
    assert "src/db" in text and "onboarding" in text and "path_approvers for" not in text
    with pytest.raises(PolicyViolation) as caught:
        policy.check_scope("accept", BEN, Scope(tags=["x"]))
    text = str(caught.value)
    assert "lead_approvers" in text and "path_approvers for lead_approvers" not in text and "onboarding" in text


def test_validate_summary_counts_integrity_errors(git_repo, monkeypatch, capsys):
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                        actor=ASHA).decisions[0]
    service.accept(d.id, actor=ASHA)
    path = service.decisions.path_for(d.id)
    path.write_text(path.read_text(encoding="utf-8").replace("summary: S", "summary: Changed"), encoding="utf-8")
    monkeypatch.chdir(git_repo)
    code, data = run_json(capsys, "validate")
    assert code == 1 and data["verify"]["issues"]
    assert data["counts"]["errors"] >= len([i for i in data["verify"]["issues"] if i["level"] == "error"]) >= 1
    main(["validate"])
    text = capsys.readouterr().out
    assert {i["code"] for i in data["verify"]["issues"] if i["level"] == "error"} == {
        "hash_mismatch", "approval_provenance_missing", "accepted_without_quorum"}
    assert text.strip().splitlines()[-1].startswith(f"{data['counts']['errors']} errors,")

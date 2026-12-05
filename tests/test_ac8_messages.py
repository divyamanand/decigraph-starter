"""H64 (AC8): message and documentation fixes, each pinned by a test."""
import json
import re
from pathlib import Path

from conftest import git
from test_authorship_events import ASHA, BEN, CARA, mismatches
from test_authorship_identity import commit, make_project

from decigraph import Decision, DecisionService, Scope, doctor, review
from decigraph.cli import main
from decigraph.service.policy import DecisionPolicy

ROOT = Path(__file__).resolve().parent.parent


def test_nothing_was_approved_is_spelled_correctly(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    service = DecisionService(git_repo)
    service.propose(Decision(title="Use queues for mail", summary="S", scope=Scope(paths=["src/m"])), actor=ASHA)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    main(["accept", "--all-ready"])
    capsys.readouterr()
    code = main(["approve", "--all-ready"])
    out = capsys.readouterr()
    assert "approveed" not in out.out + out.err


def test_doctor_strict_needs_codeowners_for_github_dir(git_repo, monkeypatch):
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n", encoding="utf-8")
    data = doctor.inspect(git_repo, True, None, [])
    assert data["codeowners"] == "present" and data["github_dir_owned"] is False
    assert any(".github/" in item for item in doctor.strict_failures({**data, "signing": {"require_signed_commits": True}}))
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n/.github/ @org/owners\n", encoding="utf-8")
    data = doctor.inspect(git_repo, True, None, [])
    assert data["github_dir_owned"] is True
    assert not any(".github/" in item for item in doctor.strict_failures({**data, "signing": {"require_signed_commits": True}}))


def test_doctor_does_not_call_a_site_packages_install_editable(monkeypatch):
    monkeypatch.setattr(doctor, "__file__", "/venv/lib/python3.13/site-packages/decigraph/doctor.py")
    assert doctor._editable() is False
    text = doctor.to_text({"codeowners": "present", "codeowners_source": "x", "verify_approvals": True, "signing": {},
                           "shallow_clone": False, "merge_driver": "installed", "merge_driver_command": None,
                           "version": "1", "editable_install": False, "warnings": []})
    assert "regular install" in text and "editable install" not in text


def test_exactly_n_people_path_rule_is_a_policy_warning_when_self_approval_is_off():
    from decigraph import reachability
    policy = DecisionPolicy.parse("required_approvals: 2\nallow_self_approval: false\npath_approvers:\n"
                                  "  - path: src/db\n    approvers: [asha@example.com, ben@example.com]\n")
    assert any(text.startswith("quorum_unreachable") for text in reachability.policy_problems(policy))


def test_quorum_unreachable_for_a_decision_the_pull_request_adds_is_introduced_here(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text(
        "required_approvals: 2\nallow_self_approval: false\npath_approvers:\n  - path: src/db\n"
        "    approvers: [asha@example.com, ben@example.com]\n", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "policy")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service = DecisionService(git_repo)
    service.propose(Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA)
    commit(git_repo, "add", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    stuck = [f for f in report.findings if f.code == "quorum_unreachable" and f.decision_ids]
    assert stuck and all(f.new for f in stuck)


def test_local_review_puts_not_checked_here_above_the_verdict(git_repo):
    from test_aa7_replay_and_messages import BOTH, start
    service, d = start(git_repo, config="verify_approvals: true\n")
    service.accept(d.id, actor=BOTH)
    commit(git_repo)
    text = review.to_markdown(review.review(git_repo, "main", "HEAD", local=True))
    assert text.index("Not checked here") < min(i for i in (text.find("**Passed"), text.find("**Failed")) if i >= 0)


def test_actor_commit_mismatch_names_each_events_own_action(git_repo):
    service, pg = make_project(git_repo, "identities:\n  asha@example.com: a\n  ben@example.com: b\n  cara@example.com: c\n")
    service.comment(pg.id, actor=CARA, text="forged comment")
    service.comment(pg.id, actor=BEN, text="forged comment two")
    commit(git_repo, "x", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    message = mismatches(report)[0].message
    assert len(re.findall(r"evt_[0-9a-f]+ comment", message)) >= 2


def test_init_writes_required_approvals_commented_out_at_its_default(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    path = git_repo / ".decisions" / "config.yaml"
    text = path.read_text(encoding="utf-8")
    assert "\n# required_approvals: 1\n" in text and "\nrequired_approvals:" not in text
    path.write_text(text + "required_approvals: 2\n", encoding="utf-8")        # the documented append
    assert DecisionPolicy.load(git_repo / ".decisions").required_approvals == 2


def test_the_waiver_no_op_message_does_not_tell_the_proposer_to_unlink_and_relink(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    main(["init"])
    service = DecisionService(git_repo)
    a = service.propose(Decision(title="Use PostgreSQL for orders", summary="S", scope=Scope(paths=["src/o"])), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB for orders", summary="S", scope=Scope(paths=["src/o"])), actor=ASHA).decisions[0]
    main(["link", a.id, "related_to", b.id, "-m", "independent: other area"])
    capsys.readouterr()
    main(["link", a.id, "related_to", b.id, "-m", "independent: other area"])
    out = capsys.readouterr().out
    assert "Linking it again yourself would not help" in out and "link it again." not in out


def test_the_docs_no_longer_promise_what_is_false():
    checklist = (ROOT / "docs" / "rollout-checklist.md").read_text(encoding="utf-8")
    assert "tightening and passes review" not in checklist and "policy_changed" in checklist
    guide = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
    assert "some noise and some misses" not in guide
    assert ".github/" in checklist and "exactly that many people" in checklist

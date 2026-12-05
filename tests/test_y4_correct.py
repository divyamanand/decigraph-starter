"""H12: `decigraph correct` fixes a typo in an accepted decision through a journaled, bound `correct` event."""
import json

import pytest
from conftest import git
from forge import hash_of, write_event

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.correction import binding_note
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction, PolicyViolation

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BOT = Actor.agent("bot", on_behalf_of="ben@example.com")


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def found(report, code):
    return [f for f in report.findings if f.code == code]


def build(repo, config="approvers: [asha@example.com, ben@example.com]\n"):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    d = service.propose(Decision(title="Use PostgreSQL", summary="Use Postgres for all storge",
                                 rationale="Mature", scope=Scope(paths=["src/db"])), actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    if "required_approvals: 2" in config:
        service.approve(d.id, actor=BEN)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, service.get(d.id)


def test_typo_fix_by_approver_passes_review(git_repo):
    service, d = build(git_repo)
    result = service.correct(d.id, actor=ASHA, reason="typo", summary="Use Postgres for all storage")
    assert result.event.action == "correct" and "typo" in result.event.note
    fixed = service.get(d.id)
    assert fixed.summary.endswith("storage") and fixed.status == "accepted" and fixed.revision == d.revision + 1
    assert [s.by for s in fixed.approvals] == ["human:asha@example.com"]
    assert fixed.approvals[0].content_hash == fixed.text_digest()
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert not report.failed("tamper"), [(f.code, f.message) for f in report.findings if f.level != "info"]
    assert not found(report, "approval_content_changed") and not found(report, "accepted_content_changed")


@pytest.mark.parametrize("actor", [BOT, CARA])
def test_agent_or_non_approver_cannot_correct(git_repo, actor):
    service, d = build(git_repo)
    with pytest.raises(PolicyViolation):
        service.correct(d.id, actor=actor, reason="typo", summary="Use Postgres for all storage")


def test_correct_needs_a_reason_a_known_field_and_a_change(git_repo):
    service, d = build(git_repo)
    with pytest.raises(InvalidAction):
        service.correct(d.id, actor=ASHA, reason=" ", summary="x y z")
    with pytest.raises(InvalidAction):
        service.correct(d.id, actor=ASHA, reason="r", consequences=["x"])
    with pytest.raises(InvalidAction):
        service.correct(d.id, actor=ASHA, reason="r")
    with pytest.raises(InvalidAction):
        service.correct(d.id, actor=ASHA, reason="r", summary=d.summary)        # nothing changes


def test_path_approvers_govern_correct(git_repo):
    service, d = build(git_repo, "path_approvers:\n  - path: src/db\n    approvers: [asha@example.com]\n")
    with pytest.raises(PolicyViolation):
        service.correct(d.id, actor=BEN, reason="typo", summary="Use Postgres for all storage")
    service.correct(d.id, actor=ASHA, reason="typo", summary="Use Postgres for all storage")


def test_hand_edit_with_a_forged_correct_label_errors(git_repo):
    service, d = build(git_repo)
    path = service.decisions.path_for(d.id)
    path.write_text(path.read_text(encoding="utf-8").replace("rationale: Mature", "rationale: Cheap"), encoding="utf-8")
    write_event(git_repo, d.id, after_hash=hash_of(path), action="correct")      # no binding in the note
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert found(report, "accepted_content_changed") and report.failed("errors")


def test_correct_event_bound_to_other_text_does_not_explain_the_edit(git_repo):
    service, d = build(git_repo)
    service.correct(d.id, actor=ASHA, reason="typo", summary="Use Postgres for all storage")
    path = service.decisions.path_for(d.id)
    path.write_text(path.read_text(encoding="utf-8").replace("rationale: Mature", "rationale: Cheap"), encoding="utf-8")
    write_event(git_repo, d.id, after_hash=hash_of(path), action="amend")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert found(report, "accepted_content_changed") and report.failed("errors")


def test_correct_event_by_a_non_approver_written_by_hand_errors(git_repo):
    service, d = build(git_repo)
    path = service.decisions.path_for(d.id)
    old = service.get(d.id)
    path.write_text(path.read_text(encoding="utf-8").replace("storge", "storage"), encoding="utf-8")
    new = service.get(d.id)
    event = write_event(git_repo, d.id, after_hash=hash_of(path), action="correct", actor=CARA)
    data = json.loads(event.read_text())
    data["note"] = binding_note("typo", ["summary"], old.text_digest(), new.text_digest())
    event.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert report.failed("errors")
    assert found(report, "policy_violation") or found(report, "accepted_content_changed")


def test_two_approvals_policy_clears_and_requires_approvals_again(git_repo):
    cfg = "required_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n"
    service, d = build(git_repo, cfg)
    assert d.status == "accepted"
    service.correct(d.id, actor=ASHA, reason="clarify", summary="Do not use Postgres for all storage")
    waiting = service.get(d.id)
    assert waiting.status == "proposed" and [s.by for s in waiting.approvals] == ["human:asha@example.com"]
    commit(git_repo, "typo fix, awaiting second approval")
    report = review.review(git_repo, "main", "HEAD")
    assert not found(report, "approval_content_changed") and not found(report, "accepted_content_changed")
    assert not report.failed("errors"), [(f.code, f.message) for f in report.findings if f.level == "error"]
    service.approve(d.id, actor=BEN)
    done = service.get(d.id)
    assert done.status == "accepted" and len(done.approvals) == 2
    commit(git_repo, "second approval", author=("Ben Okoro", "ben@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    assert not report.failed("errors"), [(f.code, f.message) for f in report.findings if f.level == "error"]


def test_cli_correct_then_validate(git_repo, monkeypatch):
    service, d = build(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["correct", d.id, "--field", "summary", "--value", "Use Postgres for all storage",
                 "--reason", "typo"]) == 0
    assert service.get(d.id).summary.endswith("storage")
    assert main(["validate"]) == 0

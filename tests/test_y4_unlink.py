"""H18: a journaled human `unlink` of a conflicts_with link, with a reason, is info; hand deletion stays an error."""
import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import PolicyViolation

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
AGENT = Actor.agent("bot", on_behalf_of="asha@example.com")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def found(report, code):
    return [f for f in report.findings if f.code == code]


@pytest.fixture
def conflicted(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (git_repo / ".decisions" / "config.yaml").write_text(
        "approvers: [asha@example.com]\npath_approvers:\n  - path: src/db\n    approvers: [asha@example.com]\n",
        encoding="utf-8")
    a = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                        actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S", scope=Scope(paths=["src/db/mongo"])),
                        actor=ASHA).decisions[0]
    service.link(b.id, "conflicts_with", a.id, actor=ASHA)
    service.accept(a.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "cleanup")
    return git_repo, service, a, b


def test_unlink_with_a_reason_by_a_permitted_human_is_info_and_passes(conflicted):
    repo, service, a, b = conflicted
    result = service.unlink(b.id, "conflicts_with", a.id, actor=ASHA, reason="Mongo is only used for the audit log")
    assert result.event.note == "Mongo is only used for the audit log"
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_unlinked")] == ["info"]
    assert not found(report, "conflict_link_removed")
    assert not report.failed("tamper")


def test_unlink_without_a_reason_is_still_a_warning(conflicted):
    repo, service, a, b = conflicted
    service.unlink(b.id, "conflicts_with", a.id, actor=ASHA)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_removed")] == ["warning"]
    assert report.failed("tamper")


def test_hand_deletion_stays_an_error(conflicted):
    repo, service, a, b = conflicted
    for path in (repo / ".decisions" / "graph" / "edges").glob("edge_*.json"):
        path.unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_removed")] == ["error"]
    assert not found(report, "conflict_link_unlinked")


def test_unlink_in_a_change_that_also_edits_the_decision_text_is_not_info(conflicted):
    repo, service, a, b = conflicted
    service.unlink(b.id, "conflicts_with", a.id, actor=ASHA, reason="no longer conflicting")
    service.amend(b.id, actor=ASHA, summary="Mongo, but only for the audit log")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert not found(report, "conflict_link_unlinked") and found(report, "conflict_link_removed")


def test_agent_and_non_approver_cannot_unlink_a_protected_conflict(conflicted):
    repo, service, a, b = conflicted
    for actor in (AGENT, BEN):
        with pytest.raises(PolicyViolation):
            service.unlink(b.id, "conflicts_with", a.id, actor=actor, reason="x")


def test_path_approvers_govern_the_unlink(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text(
        "approvers: [asha@example.com, ben@example.com]\npath_approvers:\n  - path: src/db\n"
        "    approvers: [asha@example.com]\n", encoding="utf-8")
    a = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                        actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S", scope=Scope(paths=["src/db"])),
                        actor=ASHA).decisions[0]
    service.link(b.id, "conflicts_with", a.id, actor=ASHA)
    service.accept(a.id, actor=ASHA)
    with pytest.raises(PolicyViolation):
        service.unlink(b.id, "conflicts_with", a.id, actor=BEN, reason="x")


def test_cli_unlink_takes_a_reason(conflicted, monkeypatch):
    repo, service, a, b = conflicted
    monkeypatch.chdir(repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["unlink", b.id, "conflicts_with", a.id, "--reason", "audit log only"]) == 0
    assert any(e.note == "audit log only" for e in service.history(b.id))

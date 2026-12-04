"""X1, X1b, X7, X4b: review compares the CONTENT of decisions with the merge-base, not just hashes."""
import json

import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BOT = Actor.agent("bot", on_behalf_of="ben@example.com")


def commit(repo, message="change", who=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=(who.split("@")[0], who) if who else None)


def found(report, code):
    return [f for f in report.findings if f.code == code]


def edit(service, decision, old, new):
    path = service.decisions.path_for(decision.id)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", rationale="Mature",
                                  scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    waiting = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg, waiting


# ---------------------------------------------------------------- X1

def test_hash_correct_self_attributed_rewrite_of_accepted_text_is_an_error(project):
    repo, service, pg, _ = project
    path = edit(service, pg, "rationale: Mature", "rationale: Cheap")
    write_event(repo, pg.id, after_hash=hash_of(path), action="amend")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [(f.level, f.decision_ids) for f in found(report, "accepted_content_changed")] == [("error", (pg.id,))]
    assert report.failed("errors")


@pytest.mark.parametrize("old,new", [("title: Use PostgreSQL", "title: Use MySQL"),
                                     ("summary: S", "summary: Changed")])
def test_hand_edit_then_a_real_journaled_write_is_an_error(project, old, new):
    repo, service, pg, _ = project
    edit(service, pg, old, new)
    service.implement(pg.id, actor=ASHA, commits=["abc1234"])     # re-hashes the hand-edited file
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "accepted_content_changed")] == ["error"]
    assert not found(report, "hash_mismatch")


def test_alternatives_change_is_an_error(project):
    repo, service, pg, _ = project
    path = service.decisions.path_for(pg.id)
    path.write_text(path.read_text(encoding="utf-8").replace("alternatives: []", "alternatives:\n- name: Mongo"), encoding="utf-8")
    assert "name: Mongo" in path.read_text(encoding="utf-8")
    service.implement(pg.id, actor=ASHA, commits=["abc1234"])
    commit(repo)
    assert [f.level for f in found(review.review(repo, "main", "HEAD"), "accepted_content_changed")] == ["error"]


def test_label_does_not_matter_status_flip_needs_a_permitted_actor_for_its_real_effect(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (git_repo / ".decisions" / "config.yaml").write_text("approvers:\n- asha@example.com\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    # Ben is not an approver. He hand-deprecates the decision and writes an event labelled 'implement'.
    path = edit(service, pg, "status: accepted", "status: deprecated")
    write_event(git_repo, pg.id, after_hash=hash_of(path), action="implement", actor=BEN,
                before_status="accepted", after_status="deprecated")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert [f.level for f in found(report, "accepted_change_not_permitted")] == ["error"]


def test_legitimate_changes_to_accepted_decisions_pass(project):
    repo, service, pg, _ = project
    service.amend(pg.id, actor=ASHA, review_by="2031-01-01")
    service.implement(pg.id, actor=ASHA, commits=["abc1234"])
    service.comment(pg.id, actor=ASHA, text="note")
    other = service.propose(Decision(title="Use PostGIS", summary="S"), actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    service.supersede(pg.id, other.id, actor=ASHA)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert not [f for f in report.findings if f.level == "error"], report.findings


def test_legitimate_deprecate_and_agent_confirm_pass(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    a = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(a.id, actor=ASHA)
    b = service.propose(Decision(title="Cache pages", summary="S"), actor=BOT).decisions[0]
    service.accept(b.id, actor=BOT)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.deprecate(a.id, actor=ASHA, reason="gone")
    service.confirm(b.id, actor=ASHA)
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.level == "error"], report.findings


# ---------------------------------------------------------------- X1b

def test_hand_edit_of_a_proposed_decision_is_an_error(project):
    repo, service, _, waiting = project
    edit(service, waiting, "title: Adopt GraphQL", "title: Adopt gRPC")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "unjournaled_change")] == ["error"]


def test_deleting_a_proposed_decision_is_an_error(project):
    repo, service, _, waiting = project
    service.decisions.path_for(waiting.id).unlink()
    commit(repo)
    assert [f.level for f in found(review.review(repo, "main", "HEAD"), "decision_removed")] == ["error"]


# ---------------------------------------------------------------- X7

def test_approval_records_the_hash_of_the_approved_text(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    d = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    got = service.approve(d.id, actor=BEN).decisions[0]
    assert got.approvals[0].content_hash == got.text_digest()


def two_approval_project(repo):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    d = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(d.id, actor=BEN)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, d


def test_text_change_after_approval_invalidates_it_in_review_and_verify(git_repo):
    service, d = two_approval_project(git_repo)
    path = edit(service, d, "title: Adopt GraphQL", "title: Adopt gRPC")
    write_event(git_repo, d.id, after_hash=hash_of(path), action="amend", before_status="proposed",
                after_status="proposed")                      # hash-correct, self-attributed
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert [f.level for f in found(report, "approval_content_changed")] == ["error"]
    result = review.verify_worktree(git_repo)
    assert [i.code for i in result.errors if i.code == "approval_hash_mismatch"] == ["approval_hash_mismatch"]


def test_real_amend_drops_approvals_so_there_is_nothing_to_invalidate(git_repo):
    service, d = two_approval_project(git_repo)
    service.amend(d.id, actor=ASHA, title="Adopt gRPC")
    commit(git_repo, "amend", "asha@example.com")
    service.approve(d.id, actor=BEN)
    commit(git_repo, "ben", "ben@example.com")
    service.approve(d.id, actor=CARA)
    commit(git_repo, "cara", "cara@example.com")
    report = review.review(git_repo, "main", "HEAD")
    assert not found(report, "approval_content_changed") and not [f for f in report.findings if f.level == "error"]
    assert review.verify_worktree(git_repo).ok


# ---------------------------------------------------------------- X4b

@pytest.fixture
def conflicted(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (git_repo / ".decisions" / "config.yaml").write_text("approvers:\n- asha@example.com\n", encoding="utf-8")
    a = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S"), actor=ASHA).decisions[0]
    service.link(b.id, "conflicts_with", a.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, a, b


def test_hand_deleted_conflict_edge_with_one_end_accepted_at_head_is_an_error(conflicted):
    repo, service, a, b = conflicted
    service.accept(a.id, actor=ASHA)
    service.accept(b.id, actor=ASHA)
    for path in (repo / ".decisions" / "graph" / "edges").glob("edge_*.json"):
        path.unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_removed")] == ["error"]
    assert report.failed("errors") and report.failed("tamper")


def test_hand_deleted_edge_when_only_one_end_is_accepted_is_an_error(conflicted):
    repo, service, a, b = conflicted
    service.accept(a.id, actor=ASHA)
    for path in (repo / ".decisions" / "graph" / "edges").glob("edge_*.json"):
        path.unlink()
    commit(repo)
    assert [f.level for f in found(review.review(repo, "main", "HEAD"), "conflict_link_removed")] == ["error"]


def test_journaled_unlink_by_a_permitted_person_is_only_a_warning(conflicted):
    repo, service, a, b = conflicted
    service.accept(a.id, actor=ASHA)
    commit(repo, "accept")
    git(repo, "checkout", "-q", "-B", "main")
    git(repo, "checkout", "-q", "-b", "cleanup")
    service.unlink(b.id, "conflicts_with", a.id, actor=ASHA)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_removed")] == ["warning"]


def test_forged_unlink_event_by_a_non_approver_is_an_error(conflicted):
    repo, service, a, b = conflicted
    service.accept(a.id, actor=ASHA)
    commit(repo, "accept")
    git(repo, "checkout", "-q", "-B", "main")
    git(repo, "checkout", "-q", "-b", "cleanup")
    edges = list((repo / ".decisions" / "graph" / "edges").glob("edge_*.json"))
    assert len(edges) == 1
    edge_id = edges[0].stem
    edges[0].unlink()
    path = write_event(repo, b.id, after_hash=None, action="unlink", actor=BEN)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["edge_ids"] = [edge_id]
    path.write_text(json.dumps(data), encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in found(report, "conflict_link_removed")] == ["error"]

"""A4: the file of every changed decision must match the hash its newest new journal event recorded."""
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
BOT = Actor.agent("bot", on_behalf_of="ben@example.com")


def commit(repo, message="change", who=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=(who.split("@")[0], who) if who else None)


def finding(report, code):
    return [f for f in report.findings if f.code == code]


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    agent = service.propose(Decision(title="Cache pages", summary="S"), actor=BOT).decisions[0]
    service.accept(agent.id, actor=BOT)
    waiting = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg, agent, waiting


def edit(service, decision, old, new):
    path = service.decisions.path_for(decision.id)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


def test_text_edit_of_accepted_decision_without_event_is_an_error(project):
    repo, service, pg, *_ = project
    edit(service, pg, "title: Use PostgreSQL", "title: Use MySQL")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = finding(report, "unjournaled_change")
    assert [(f.level, f.new, f.decision_ids) for f in found] == [("error", True, (pg.id,))]
    assert report.failed("errors")


def test_edit_with_bumped_revision_and_no_event_is_an_error(project):
    repo, service, pg, *_ = project
    edit(service, pg, "title: Use PostgreSQL", "title: Use MySQL")
    edit(service, pg, "revision: 2", "revision: 3")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in finding(report, "unjournaled_change")] == ["error"]


def test_hand_set_confirmed_by_is_an_error(project):
    repo, service, _, agent, _ = project
    path = service.decisions.path_for(agent.id)
    text = path.read_text(encoding="utf-8")
    assert "  confirmed_by: null\n  confirmed_at: null" in text
    path.write_text(text.replace("  confirmed_by: null\n  confirmed_at: null",
                                 "  confirmed_by: human:asha@example.com\n  confirmed_at: '2026-12-01T00:00:00Z'"), encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in finding(report, "unjournaled_change")] == ["error"] and report.failed("errors")


def test_hand_flip_proposed_to_accepted_is_an_error(project):
    repo, service, _, _, waiting = project
    edit(service, waiting, "status: proposed", "status: accepted")
    edit(service, waiting, "decided_by: null", "decided_by: human:asha@example.com")
    edit(service, waiting, "decided_at: null", "decided_at: '2026-12-01T00:00:00Z'")
    edit(service, waiting, "approval: null", "approval:\n  mode: human")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = finding(report, "unjournaled_change")
    assert [(f.level, f.decision_ids) for f in found] == [("error", (waiting.id,))]


def test_hand_edited_proposed_decision_is_an_error(project):
    repo, service, _, _, waiting = project
    edit(service, waiting, "title: Adopt GraphQL", "title: Adopt gRPC")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [(f.code, f.level) for f in report.findings if f.code == "unjournaled_change"] == [("unjournaled_change", "error")]
    assert report.failed("errors")


def test_forged_event_with_wrong_hash_is_an_error_naming_the_decision(project):
    repo, service, pg, *_ = project
    path = edit(service, pg, "title: Use PostgreSQL", "title: Use MySQL")
    write_event(repo, pg.id, after_hash=hash_of(service.decisions.path_for(pg.id)).replace("sha256:", "sha256:0")[:71])
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = finding(report, "hash_mismatch")
    assert len(found) == 1 and found[0].level == "error" and found[0].decision_ids == (pg.id,)
    assert "Use MySQL" in found[0].message and report.failed("errors")
    assert not finding(report, "unjournaled_change")


def test_edit_on_top_of_a_legitimate_amend_is_a_mismatch(project):
    repo, service, pg, *_ = project
    service.amend(pg.id, actor=ASHA, review_by="2030-01-01")
    edit(service, pg, "title: Use PostgreSQL", "title: Use MySQL")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in finding(report, "hash_mismatch")] == ["error"]


def test_new_legacy_event_cannot_hide_a_hand_edit(project):
    # X5: review judges the newest hashed event of the whole merged tree, as verify does. A new hash-less (legacy)
    # event no longer makes a hand edit invisible.
    repo, service, pg, *_ = project
    edit(service, pg, "title: Use PostgreSQL", "title: Use MySQL")
    write_event(repo, pg.id, after_hash=None, schema="1.0", chain=False)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in finding(report, "hash_mismatch")] == ["error"] and not finding(report, "unjournaled_change")
    assert review.verify_worktree(repo).errors


def test_legitimate_changes_have_no_hash_findings(project):
    repo, service, pg, agent, waiting = project
    service.amend(pg.id, actor=ASHA, review_by="2031-01-01")
    commit(repo, "asha 1", "asha@example.com")
    service.confirm(agent.id, actor=BEN)
    service.accept(waiting.id, actor=BEN)
    commit(repo, "ben", "ben@example.com")
    service.comment(pg.id, actor=ASHA, text="note")
    service.amend(pg.id, actor=ASHA, review_by="2032-01-01")
    commit(repo, "asha 2", "asha@example.com")
    report = review.review(repo, "main", "HEAD")
    assert not [f for f in report.findings if f.level == "error"] and not finding(report, "unjournaled_change")


def test_pure_hash_check():
    from decigraph import verify
    assert verify.check_record([], "dec_x", "sha256:" + "0" * 64) == "unjournaled"

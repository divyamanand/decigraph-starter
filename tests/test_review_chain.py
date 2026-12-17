"""A5: the events a change adds must extend each decision's journal chain without gaps, inserts or reordering."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from decigraph import Decision, DecisionService, Scope, review, verify
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


BEN_GIT = ("Ben Okoro", "ben@example.com")     # events by Ben must be committed by Ben (A7)


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def chain_findings(report):
    return [(f.code, f.level) for f in report.findings if f.code.startswith("chain_")]


def journal(repo):
    return sorted((repo / ".decisions" / "journal").glob("*.json"))


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    other = service.propose(Decision(title="Use REST", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg, other


def test_a_long_valid_chain_passes(project):
    repo, service, pg, other = project
    service.comment(pg.id, actor=ASHA, text="one")
    service.amend(pg.id, actor=ASHA, review_by="2031-01-01")
    service.comment(pg.id, actor=BEN, text="two")
    service.link(pg.id, "depends_on", other.id, actor=ASHA)      # chains under pg only (decision_ids[0])
    service.comment(other.id, actor=BEN, text="other")
    commit(repo)
    assert chain_findings(review.review(repo, "main", "HEAD")) == []


def test_inserted_event_with_wrong_prev_hash_is_an_error(project):
    repo, service, pg, _ = project
    service.comment(pg.id, actor=ASHA, text="one")
    later = datetime.now(timezone.utc) + timedelta(seconds=5)
    write_event(repo, pg.id, after_hash=hash_of(service.decisions.path_for(pg.id)), prev_hash="sha256:" + "1" * 64,
                when=later, action="comment")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert chain_findings(report) == [("chain_broken", "error")]
    finding = next(f for f in report.findings if f.code == "chain_broken")
    assert finding.decision_ids == (pg.id,) and finding.new and report.failed("errors")


def test_event_claiming_to_be_first_when_history_exists_is_an_error(project):
    repo, service, pg, _ = project
    write_event(repo, pg.id, after_hash=hash_of(service.decisions.path_for(pg.id)), prev_hash=None, action="comment")
    commit(repo)
    assert chain_findings(review.review(repo, "main", "HEAD")) == [("chain_broken", "error")]


def test_missing_link_is_an_error(project):
    repo, service, pg, _ = project
    for number in range(3):
        service.comment(pg.id, actor=ASHA, text=f"note {number}")
    journal(repo)[-2].unlink()                                    # a new event, so J1 does not apply
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert chain_findings(report) == [("chain_broken", "error")] and report.failed("errors")


def test_reordered_events_are_an_error(project):
    repo, service, pg, _ = project
    service.comment(pg.id, actor=ASHA, text="first")
    service.comment(pg.id, actor=ASHA, text="second")
    first, second = journal(repo)[-2:]
    a, b = json.loads(first.read_text(encoding="utf-8")), json.loads(second.read_text(encoding="utf-8"))
    a["timestamp"], b["timestamp"] = b["timestamp"], a["timestamp"]      # swap the order they claim to have happened in
    first.write_text(json.dumps(a, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    second.write_text(json.dumps(b, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit(repo)
    assert ("chain_broken", "error") in chain_findings(review.review(repo, "main", "HEAD"))


def test_merge_fork_is_info_not_a_warning_or_error(project):
    repo, service, pg, _ = project
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "branch-a")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="from a")
    commit(repo, "a")
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "branch-b")
    DecisionService(repo).comment(pg.id, actor=BEN, text="from b")
    commit(repo, "b", author=BEN_GIT)
    git(repo, "checkout", "-q", "branch-a")
    git(repo, "merge", "-q", "branch-b", "-m", "merge")
    report = review.review(repo, "main", "HEAD")
    assert chain_findings(report) == [("chain_forked", "info")]
    assert not report.failed("errors") and not report.failed("conflicts") and not report.failed("tamper")
    from decigraph import repair
    from decigraph.service.errors import InvalidAction
    from decigraph.service.policy import DecisionPolicy
    import pytest
    with pytest.raises(InvalidAction, match="ambiguous"):
        DecisionService(repo).comment(pg.id, actor=ASHA, text="before acknowledgement")
    plan = repair.plan(repo, acknowledge=True)
    [joined] = repair.apply(repo, plan, ASHA, DecisionPolicy.load(repo / ".decisions"))
    assert len(joined.join_parents) == 2
    DecisionService(repo).comment(pg.id, actor=ASHA, text="after the merge")
    commit(repo, "after")
    assert [code for code, level in chain_findings(review.review(repo, "main", "HEAD")) if level == "error"] == []


def test_unbound_legacy_event_cannot_authorize_a_new_write(project):
    repo, service, pg, _ = project
    git(repo, "checkout", "-q", "main")
    write_event(repo, pg.id, after_hash=None, schema="1.0", chain=False, action="comment",
                when=datetime.now(timezone.utc) + timedelta(seconds=1))
    commit(repo, "legacy")
    git(repo, "checkout", "-q", "-b", "feature2")
    import pytest
    from decigraph.service.errors import InvalidAction
    with pytest.raises(InvalidAction, match="root"):
        DecisionService(repo).comment(pg.id, actor=ASHA, text="first with hashes")


def _hashed(event_id_number, primary, prev, at=None):
    from decigraph.service.journal import JournalEvent
    event = JournalEvent(event_id=f"evt_{event_id_number:032x}", timestamp=datetime(2026, 1, 1, 0, 0, at if at is not None else event_id_number, tzinfo=timezone.utc),
                         actor=ASHA, action="comment", decision_ids=[primary], prev_hash=prev)
    return verify.HashedEvent(event, "sha256:" + f"{event_id_number:064x}")


def test_pure_chain_check():
    first = _hashed(1, "dec_a", None)
    second = _hashed(2, "dec_a", first.file_hash)
    third = _hashed(3, "dec_a", second.file_hash)
    assert verify.check_chain([], [first, second, third]) == []
    assert verify.check_chain([first], [second, third]) == []
    assert [i.code for i in verify.check_chain([first], [third])] == ["chain_broken"]
    swapped = _hashed(2, "dec_a", first.file_hash, at=0)                # claims to be older than the event it follows
    assert [i.code for i in verify.check_chain([], [first, swapped], timedelta(0), enforce_clock=True)] == ["chain_broken"]
    assert [i.code for i in verify.check_chain([], [first, swapped], timedelta(0))] == ["event_clock_skew"]
    # one second of skew is within the default window: info, not an error (H31)
    assert {(i.code, i.level) for i in verify.check_chain([], [first, swapped])} == {("event_clock_skew", "info")}
    fork = _hashed(4, "dec_a", first.file_hash)
    assert [(i.code, i.level) for i in verify.check_chain([first], [second, fork])] == [("chain_forked", "info")]
    other_primary = _hashed(5, "dec_b", None)
    assert verify.check_chain([first], [other_primary]) == []

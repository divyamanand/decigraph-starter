"""A6: deleting an accepted decision, or rewriting its text in place, fails the review."""
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from forge import write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def findings(report, code):
    return [f for f in report.findings if f.code == code]


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    accepted = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(accepted.id, actor=ASHA)
    proposed = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    rejected = service.propose(Decision(title="Use Mongo", summary="S"), actor=ASHA).decisions[0]
    service.reject(rejected.id, actor=ASHA, reason="no")
    superseded = service.propose(Decision(title="Use MySQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(superseded.id, actor=ASHA)
    service.supersede(superseded.id, Decision(title="Use Maria", summary="S"), actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, accepted, proposed, rejected, superseded


def test_deleting_an_accepted_decision_is_an_error(project):
    repo, service, accepted, *_ = project
    service.decisions.path_for(accepted.id).unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = findings(report, "decision_removed")
    assert [(f.level, f.new, f.decision_ids) for f in found] == [("error", True, (accepted.id,))]
    assert "Use PostgreSQL" in found[0].message and report.failed("errors") and report.failed("conflicts")


def test_deleting_an_accepted_decision_fails_the_cli_check(project, monkeypatch, capsys):
    repo, service, accepted, *_ = project
    service.decisions.path_for(accepted.id).unlink()
    commit(repo)
    monkeypatch.chdir(repo)
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json"]) == 1
    assert "decision_removed" in capsys.readouterr().out


def test_deleting_proposed_or_rejected_decisions_stays_a_warning(project):
    repo, service, _, proposed, rejected, _ = project
    service.decisions.path_for(proposed.id).unlink()
    service.decisions.path_for(rejected.id).unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [(f.level, f.new) for f in findings(report, "decision_removed")] == [("warning", True)] * 2
    assert not report.failed("errors") and not report.failed("conflicts")


def test_deleting_a_superseded_decision_stays_a_warning(project):
    repo, service, *_, superseded = project
    service.decisions.path_for(superseded.id).unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [f.level for f in findings(report, "decision_removed")] == ["warning"]


def test_rewriting_accepted_text_with_a_matching_event_but_other_hash_is_an_error(project):
    repo, service, accepted, *_ = project
    path = service.decisions.path_for(accepted.id)
    path.write_text(path.read_text(encoding="utf-8").replace("title: Use PostgreSQL", "title: Use Oracle"), encoding="utf-8")
    write_event(repo, accepted.id, after_hash="sha256:" + "ab" * 32)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = findings(report, "hash_mismatch")
    assert [(f.level, f.new, f.decision_ids) for f in found] == [("error", True, (accepted.id,))]
    assert report.failed("errors")


def test_problems_already_on_the_base_still_only_warn(project):
    repo, service, accepted, *_ = project
    git(repo, "checkout", "-q", "main")
    (repo / ".decisions" / "decisions" / "dec_00000000000000000000000000000000.md").write_text("not a record\n", encoding="utf-8")
    commit(repo, "broken record on main")
    git(repo, "checkout", "-q", "-b", "later")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [(f.code, f.level, f.new) for f in report.findings] == [("unreadable_record", "error", False)]
    assert not report.failed("errors") and not report.failed("warnings")

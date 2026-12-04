"""H23/H32 (Z1): a decision file written already `accepted`, with forged approvals and a hand-edited propose event,
must fail review and verify; raising required_approvals must not fail decisions accepted under the old rule."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.integrity import content_hash
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
NOW = datetime.now(timezone.utc)

TWO = ("required_approvals: 2\nallow_self_approval: false\n"
       "approvers: [asha@example.com, cara@example.com, ben@example.com]\n")


def commit(repo, message="change", who=None, when=None):
    git(repo, "add", "-A")
    env = {**os.environ}
    if who:
        env.update(GIT_AUTHOR_NAME=who.split("@")[0], GIT_AUTHOR_EMAIL=who,
                   GIT_COMMITTER_NAME=who.split("@")[0], GIT_COMMITTER_EMAIL=who)
    if when:
        env.update(GIT_AUTHOR_DATE=when.isoformat(), GIT_COMMITTER_DATE=when.isoformat())
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env=env, capture_output=True)


def config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def codes(report, *wanted):
    return [(f.code, f.level) for f in report.findings if f.code in wanted]


@pytest.fixture
def base(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    config(git_repo, TWO)
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    DecisionService(git_repo).propose(Decision(title="Seed", summary="S"), actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo


def forge_born_accepted(repo, approvals=(ASHA, CARA), mode="human", confirmed_by=None):
    """r1's forgery: propose honestly as Ben, rewrite the file as accepted with forged approvals, edit the event."""
    service = DecisionService(repo)
    decision = service.propose(Decision(title="Drop the audit log", summary="S", scope=Scope(paths=["src/audit"])),
                               actor=BEN).decisions[0]
    path = service.decisions.path_for(decision.id)
    fields = parse_markdown(path.read_text(encoding="utf-8")).model_dump()
    approval = {"mode": mode}
    if confirmed_by:
        approval.update(confirmed_by=confirmed_by, confirmed_at=NOW)
    fields.update(status="accepted", decided_by=BEN.label() if mode == "human" else "agent:bot",
                  decided_at=NOW, approval=approval,
                  approvals=[{"by": person.label(), "name": person.name, "at": NOW} for person in approvals])
    path.write_text(render_markdown(Decision.model_validate(fields)), encoding="utf-8")
    journal = repo / ".decisions" / "journal"
    event_path = next(p for p in journal.glob("*.json") if decision.id in p.read_text(encoding="utf-8"))
    data = json.loads(event_path.read_text(encoding="utf-8"))
    for change in data["changes"]:
        if change["record_id"] == decision.id:
            change["after_status"] = "accepted"
            change["after_hash"] = content_hash(path.read_bytes())
    event_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return decision, path


def test_born_accepted_forgery_fails_review(base):
    forge_born_accepted(base)
    commit(base, "Forged", who="ben@example.com")
    report = review.review(base, "main", "HEAD")
    assert ("accepted_without_quorum", "error") in codes(report, "accepted_without_quorum")
    assert report.failed("errors")


def test_born_accepted_forgery_fails_review_with_verify_approvals(base):
    config(base, TWO + "verify_approvals: true\n")
    commit(base, "Verify approvals on")
    git(base, "checkout", "-q", "main")
    git(base, "merge", "-q", "--ff-only", "feature")
    git(base, "checkout", "-q", "-b", "feature2")
    forge_born_accepted(base)
    commit(base, "Forged", who="ben@example.com")
    report = review.review(base, "main", "HEAD", local=True)
    assert ("accepted_without_quorum", "error") in codes(report, "accepted_without_quorum")
    assert report.failed("errors")


def test_born_accepted_forgery_fails_verify(base, capsys):
    forge_born_accepted(base)
    commit(base, "Forged", who="ben@example.com")
    code = main(["verify", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 1 and "accepted_without_quorum" in {i["code"] for i in data["issues"]}


def test_born_accepted_with_one_required_approval_still_fails(base):
    """Quorum 1, a forged signoff naming Asha: the journal has no approve by Asha."""
    config(base, "required_approvals: 1\nallow_self_approval: true\n")
    forge_born_accepted(base, approvals=(ASHA,))
    commit(base, "Forged", who="ben@example.com")
    assert review.review(base, "main", "HEAD").failed("errors")


def test_first_event_leaving_decision_accepted_is_an_error(base):
    config(base, "required_approvals: 1\nallow_self_approval: true\n")
    forge_born_accepted(base, approvals=(BEN,))
    commit(base, "Forged", who="ben@example.com")
    report = review.review(base, "main", "HEAD")
    assert ("decision_born_accepted", "error") in codes(report, "decision_born_accepted")


def test_born_accepted_agent_claiming_a_human_confirmation_fails(base):
    config(base, "required_approvals: 1\nallow_agent_accept: true\n")
    forge_born_accepted(base, approvals=(), mode="agent", confirmed_by="human:asha@example.com")
    commit(base, "Forged", who="ben@example.com")
    assert review.review(base, "main", "HEAD").failed("errors")


def test_honest_two_approver_accept_passes_review_and_verify(base):
    service = DecisionService(base)
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=BEN).decisions[0]
    service.approve(decision.id, actor=ASHA)
    service.approve(decision.id, actor=CARA)
    commit(base, "Honest")
    report = review.review(base, "main", "HEAD")
    assert not [f for f in report.findings if f.code in ("accepted_without_quorum", "decision_born_accepted")]
    assert main(["verify"]) == 0


# H32 ---------------------------------------------------------------------------------------------------------

def test_raising_required_approvals_grandfathers_old_accepted_decisions(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "required_approvals: 1\nallow_self_approval: true\n")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    ticks = iter(range(1000))
    service = DecisionService(git_repo, clock=lambda: NOW - timedelta(days=5) + timedelta(seconds=next(ticks)))
    old = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=BEN).decisions[0]
    service.approve(old.id, actor=ASHA)
    commit(git_repo, "Old accept", when=NOW - timedelta(days=5))
    config(git_repo, "required_approvals: 2\nallow_self_approval: true\n")
    commit(git_repo, "Raise the quorum", when=NOW - timedelta(days=1))
    assert main(["validate", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["valid"] and data["quorum"]["grandfathered"] == 1


def test_a_decision_accepted_after_the_raise_needs_the_new_quorum(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "required_approvals: 1\nallow_self_approval: true\n")
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    DecisionService(git_repo, clock=lambda: NOW - timedelta(days=5)).propose(
        Decision(title="Seed", summary="S"), actor=ASHA)
    commit(git_repo, "Start", when=NOW - timedelta(days=5))
    config(git_repo, "required_approvals: 2\nallow_self_approval: true\n")
    commit(git_repo, "Raise the quorum", when=NOW - timedelta(days=1))
    service = DecisionService(git_repo)
    late = service.propose(Decision(title="Use Redis", summary="S"), actor=BEN).decisions[0]
    # An accept recorded after the raise with one approval: hand-forge it as accepted by one person.
    path = service.decisions.path_for(late.id)
    fields = parse_markdown(path.read_text(encoding="utf-8")).model_dump()
    fields.update(status="accepted", decided_by=ASHA.label(), decided_at=NOW, approval={"mode": "human"},
                  approvals=[{"by": ASHA.label(), "name": "Asha Rao", "at": NOW}])
    path.write_text(render_markdown(Decision.model_validate(fields)), encoding="utf-8")
    assert main(["validate", "--json"]) == 1

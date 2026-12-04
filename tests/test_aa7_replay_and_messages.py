"""AA7 (H46): review judges an approval by the scope at approve time; correct refusals name the fix; the local
review summary shows the skipped check; same-second required_approvals raise (pinned and documented)."""
import pytest

from decigraph import Decision, DecisionService, Scope, meta_files, review
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction, PolicyViolation
from decigraph.service.policy import DecisionPolicy
from conftest import git

BILL = Actor.human("bill@example.com")
ORD = Actor.human("ord@example.com")
BOTH = Actor.human("both@example.com")
PROPOSER = Actor.human("prop@example.com")

RULES = """path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com, both@example.com]
  - path: services/orders/**
    approvers: [ord@example.com, both@example.com]
"""


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def start(repo, config=RULES, *, scope=("services/billing/**",)):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (repo / ".decisions" / ".gitignore").write_text(meta_files.IGNORE_TEXT, encoding="utf-8")
    service = DecisionService(repo)
    d = service.propose(Decision(title="Billing rule", summary="S", scope=Scope(paths=list(scope))), actor=PROPOSER).decisions[0]
    commit(repo, "start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, d


def violations(repo):
    return [f for f in review.review(repo, "main", "HEAD").findings if f.code == "policy_violation"]


# ----------------------------------------------------- scope at approve time

def test_widening_scope_after_a_valid_approval_does_not_make_the_pull_request_red(git_repo):
    service, d = start(git_repo)
    service.accept(d.id, actor=BILL)                      # valid: Bill owns billing
    service.amend(d.id, actor=BOTH, scope=Scope(paths=["services/billing/**", "services/orders/**"]))
    commit(git_repo)
    assert violations(git_repo) == []


def test_a_forged_widening_by_someone_not_listed_for_the_new_scope_is_still_an_error(git_repo):
    service, d = start(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("", encoding="utf-8")      # the forger switches the rules off locally
    service.accept(d.id, actor=BILL)
    service.amend(d.id, actor=BILL, scope=Scope(paths=["services/billing/**", "services/orders/**"]))
    commit(git_repo)
    found = violations(git_repo)
    assert found and all("rescope" in f.message for f in found)       # judged by the base rules: the widening is the violation


def test_approvals_dropped_by_an_amend_are_not_replayed_against_the_new_scope(git_repo):
    config = RULES + "required_approvals: 2\n"
    service, d = start(git_repo, config)
    service.approve(d.id, actor=BILL)                     # one of two: still proposed
    service.amend(d.id, actor=PROPOSER, scope=Scope(paths=["services/billing/**", "services/orders/**"]))   # drops it
    service.approve(d.id, actor=BOTH)
    commit(git_repo)
    assert violations(git_repo) == []


def test_an_approval_by_the_wrong_person_on_the_final_scope_is_still_an_error(git_repo):
    """The fix must not hide a real violation: the decision already covers orders when Bill accepts it."""
    service, d = start(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("", encoding="utf-8")
    service.amend(d.id, actor=PROPOSER, scope=Scope(paths=["services/billing/**", "services/orders/**"]))
    service.accept(d.id, actor=BILL)
    commit(git_repo)
    assert any("accept by" in f.message for f in violations(git_repo))


# ------------------------------------------------- correct refusals name the fix

@pytest.fixture
def accepted(git_repo):
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="Orders live in PostgreSQL.", scope=Scope(paths=["src/db"])),
                        actor=PROPOSER).decisions[0]
    service.accept(d.id, actor=BOTH)
    return service, d


def test_correct_on_a_proposal_names_amend(git_repo):
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=PROPOSER).decisions[0]
    with pytest.raises(InvalidAction, match=r"Fix: .*decigraph amend"):
        service.correct(d.id, actor=BOTH, reason="typo", summary="Orders")


def test_correct_without_a_reason_names_the_flag(accepted):
    service, d = accepted
    with pytest.raises(InvalidAction, match=r"--reason"):
        service.correct(d.id, actor=BOTH, reason=" ", summary="Orders live in PostgreSQL 16.")


def test_correct_by_an_agent_names_the_fix(accepted):
    service, d = accepted
    with pytest.raises(PolicyViolation, match=r"Fix: .*person"):
        service.correct(d.id, actor=Actor.agent("claude-code"), reason="typo", summary="Orders live in PostgreSQL 16.")


def test_correct_by_someone_not_listed_names_the_fix(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("approvers: [both@example.com]\n", encoding="utf-8")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S1", scope=Scope(paths=["src/db"])), actor=PROPOSER).decisions[0]
    service.accept(d.id, actor=BOTH)
    with pytest.raises(PolicyViolation, match=r"Fix: .*approvers"):
        service.correct(d.id, actor=BILL, reason="typo", summary="S2")


def test_correct_by_the_proposer_when_self_approval_is_off_names_the_fix(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("allow_self_approval: false\n", encoding="utf-8")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S1", scope=Scope(paths=["src/db"])), actor=PROPOSER).decisions[0]
    service.accept(d.id, actor=BOTH)
    with pytest.raises(PolicyViolation, match=r"Fix: .*another"):
        service.correct(d.id, actor=PROPOSER, reason="typo", summary="S2")


# --------------------------------------- local review shows the skipped check

def test_local_review_markdown_shows_the_skipped_verify_approvals_check(git_repo):
    service, d = start(git_repo, config="verify_approvals: true\n")
    service.accept(d.id, actor=BOTH)
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD", local=True)
    text = review.to_markdown(report)
    assert "verify_approvals" in text and "not checked" in text.lower()
    assert "###" not in text or text.index("Not checked here") < text.index("###")


def test_a_review_without_verify_approvals_has_no_such_notice(git_repo):
    service, d = start(git_repo, config="")
    service.accept(d.id, actor=BOTH)
    commit(git_repo)
    assert "not checked" not in review.to_markdown(review.review(git_repo, "main", "HEAD", local=True)).lower()


# ------------------------------- same-second required_approvals raise (pinned)

def test_a_raise_committed_in_the_same_second_as_an_accept_is_judged_strictly(git_repo):
    """Documented in docs/pm-guide.md: commit dates have one-second precision, so an accept recorded in the same
    second as the commit that raises required_approvals is held to the raised number (fails closed)."""
    from datetime import datetime, timezone
    from decigraph import quorum
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 1\n", encoding="utf-8")
    commit(git_repo, "one")
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    commit(git_repo, "two")
    raised = datetime.fromisoformat(git(git_repo, "log", "-1", "--format=%aI").strip())
    required_at = quorum.required_history(git_repo)
    assert required_at(raised.replace(microsecond=999999)) == 2          # same second: the raised number applies

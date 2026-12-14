"""AA7 (H46): review judges an approval by the scope at approve time; correct refusals name the fix; the local
review summary shows the skipped check; same-second required_approvals policy history (pinned and documented)."""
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

@pytest.mark.parametrize("same_second_config_commits", [False, True])
def test_same_second_raise_preserves_documented_historical_policy(git_repo, same_second_config_commits):
    """Pin both commit dates; historical grandfathering (AD2) superseded the old AA7 rule."""
    from datetime import datetime, timedelta, timezone
    from decigraph import quorum
    from test_ac4_policy_grandfathering import commit as dated_commit

    raised = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
    (git_repo / ".decisions").mkdir()
    path = git_repo / ".decisions" / "config.yaml"
    # Establish a prior committed policy even when the two subsequent versions share a second.
    path.write_text("required_approvals: 1\n", encoding="utf-8")
    dated_commit(git_repo, "initial policy", when=raised - timedelta(days=1))
    path.write_text("required_approvals: 1\nallow_self_approval: false\n", encoding="utf-8")
    dated_commit(git_repo, "one", when=raised if same_second_config_commits else raised - timedelta(seconds=1))
    path.write_text("required_approvals: 2\nallow_self_approval: false\n", encoding="utf-8")
    dated_commit(git_repo, "two", when=raised)
    required_at = quorum.required_history(git_repo)
    policy_at = quorum.policy_history(git_repo)
    for offset, expected in [(-1, 1), (0, 1), (999999, 1), (1000000, 2)]:
        moment = raised + timedelta(microseconds=offset)
        assert required_at(moment) == expected
        assert policy_at(moment).required_approvals == expected


def test_new_pr_accept_in_raise_second_is_not_grandfathered(git_repo):
    """The historical rule must never bypass the base policy for a newly accepted decision."""
    from datetime import datetime, timedelta, timezone
    from test_ac4_policy_grandfathering import commit as dated_commit, config

    raised = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
    config(git_repo, "required_approvals: 1\n")
    dated_commit(git_repo, "initial policy", when=raised - timedelta(days=1))
    config(git_repo, "required_approvals: 2\n")
    dated_commit(git_repo, "raise", when=raised)
    git(git_repo, "checkout", "-q", "-b", "feature")
    # Deliberately use a weaker working-tree policy, then restore it before committing.
    config(git_repo, "required_approvals: 1\n")
    ticks = iter(range(10000))
    service = DecisionService(git_repo, clock=lambda: raised + timedelta(milliseconds=10 * next(ticks)))
    d = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=PROPOSER).decisions[0]
    service.accept(d.id, actor=BOTH)
    config(git_repo, "required_approvals: 2\n")
    dated_commit(git_repo, "accept with insufficient quorum", when=raised)
    report = review.review(git_repo, "main", "HEAD")
    assert any(f.code == "accepted_without_quorum" and f.level == "error" for f in report.findings), report.findings

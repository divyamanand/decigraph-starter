"""X21: review judges by PRINCIPAL (the person behind an actor) and never lets the head's config stand as base policy."""
from decigraph import Decision, DecisionService, review
from decigraph.service import Actor
from conftest import git

ASHA_EMAIL, CARA_EMAIL = "asha@example.com", "cara@example.com"
LOOSE = "allow_self_approval: true\nallow_agent_accept: true\n"


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def codes(report, code):
    return [f for f in report.findings if f.code == code]


def setup_base(repo, config, proposer):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    proposal = DecisionService(repo).propose(Decision(title="Use Redis", summary="S"), actor=proposer).decisions[0]
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return proposal


def forge(repo, proposal_id, actor, action="accept"):
    """Write the event the way a forger would: loosen the config for the write, restore it before the commit."""
    config = repo / ".decisions" / "config.yaml"
    original = config.read_text(encoding="utf-8")
    config.write_text(LOOSE, encoding="utf-8")
    getattr(DecisionService(repo), action)(proposal_id, actor=actor)
    config.write_text(original, encoding="utf-8")
    commit(repo, "forged")


def test_second_agent_id_of_same_user_is_self_approval(git_repo):
    proposal = setup_base(git_repo, "allow_self_approval: false\nallow_agent_accept: true\n",
                          Actor.agent("agent-a", on_behalf_of=ASHA_EMAIL))
    forge(git_repo, proposal.id, Actor.agent("agent-b", on_behalf_of=ASHA_EMAIL))
    found = codes(review.review(git_repo, "main", "HEAD"), "policy_violation")
    assert found and found[0].level == "error" and "own proposal" in found[0].message


def test_human_same_person_accepting_agent_proposal_is_self_approval(git_repo):
    proposal = setup_base(git_repo, "allow_self_approval: false\n", Actor.agent("agent-a", on_behalf_of=ASHA_EMAIL))
    forge(git_repo, proposal.id, Actor.human(ASHA_EMAIL))
    assert codes(review.review(git_repo, "main", "HEAD"), "policy_violation")


def test_agent_accepting_a_humans_proposal_for_the_same_person_is_self_approval(git_repo):
    proposal = setup_base(git_repo, "allow_self_approval: false\nallow_agent_accept: true\n", Actor.human(ASHA_EMAIL))
    forge(git_repo, proposal.id, Actor.agent("agent-b", on_behalf_of=ASHA_EMAIL))
    assert codes(review.review(git_repo, "main", "HEAD"), "policy_violation")


def test_a_different_person_is_not_self_approval(git_repo):
    proposal = setup_base(git_repo, "allow_self_approval: false\n", Actor.agent("agent-a", on_behalf_of=ASHA_EMAIL))
    forge(git_repo, proposal.id, Actor.human(CARA_EMAIL))
    assert not codes(review.review(git_repo, "main", "HEAD"), "policy_violation")


def test_agent_for_unlisted_person_fails_approvers(git_repo):
    proposal = setup_base(git_repo, f"approvers: [{ASHA_EMAIL}]\nallow_agent_accept: true\n", Actor.human(ASHA_EMAIL))
    forge(git_repo, proposal.id, Actor.agent("agent-x", on_behalf_of=CARA_EMAIL))
    assert codes(review.review(git_repo, "main", "HEAD"), "policy_violation")


def test_quorum_counts_principals_not_agent_labels():
    """Two approvals under different labels of one person are one approval."""
    from datetime import datetime, timezone
    from decigraph.review import _distinct_principals
    from decigraph.schema import Signoff
    now = datetime.now(timezone.utc)
    decision = Decision(title="Title", summary="S", approvals=[Signoff(by="human:asha@example.com", at=now),
                                                           Signoff(by="agent:agent-b", at=now)])
    events = [type("E", (), {"actor": Actor.agent("agent-b", on_behalf_of=ASHA_EMAIL)})()]
    assert _distinct_principals(decision, events) == 1
    assert _distinct_principals(decision, []) == 2


def broken_base(repo, bad):
    proposal = setup_base(repo, "required_approvals: 1\n", Actor.human(ASHA_EMAIL))
    git(repo, "checkout", "-q", "main")
    config = repo / ".decisions" / "config.yaml"
    config.write_bytes(bad) if isinstance(bad, bytes) else config.write_text(bad, encoding="utf-8")
    commit(repo, "broken base config")
    git(repo, "checkout", "-q", "-B", "feature2")
    config.write_text(LOOSE, encoding="utf-8")
    return proposal


def test_unparseable_base_config_is_an_error_and_head_config_does_not_stand(git_repo):
    proposal = broken_base(git_repo, "allow_self_approval: [unclosed\n")
    DecisionService(git_repo).accept(proposal.id, actor=Actor.human(ASHA_EMAIL))
    commit(git_repo, "self accept under head config")
    report = review.review(git_repo, "main", "HEAD")
    assert [f.level for f in codes(report, "base_policy_invalid")] == ["error"]
    assert codes(report, "policy_violation")          # strict defaults: self-accept refused


def test_agent_accept_refused_under_strict_defaults_when_base_config_invalid(git_repo):
    proposal = broken_base(git_repo, "required_approvals: banana\n")
    DecisionService(git_repo).accept(proposal.id, actor=Actor.agent("bot", on_behalf_of=CARA_EMAIL))
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert codes(report, "base_policy_invalid") and codes(report, "policy_violation")


def test_base_config_not_valid_utf8_is_invalid_not_missing(git_repo):
    broken_base(git_repo, b"\xff\xfe\x00bad")
    commit(git_repo)
    assert codes(review.review(git_repo, "main", "HEAD"), "base_policy_invalid")


def test_bootstrap_from_head_config_is_reported_not_silent(git_repo):
    (git_repo / "README.md").write_text("x\n", encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 1\n", encoding="utf-8")
    DecisionService(git_repo).propose(Decision(title="Title", summary="S"), actor=Actor.human(ASHA_EMAIL))
    commit(git_repo)
    assert [f.level for f in codes(review.review(git_repo, "main", "HEAD"), "policy_bootstrap")] == ["info"]

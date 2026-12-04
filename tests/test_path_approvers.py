"""Per-path approvers (B7): who may decide on decisions that touch a governed path."""
import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from decigraph.service.errors import InvalidConfig, PolicyViolation
from decigraph.service.policy import DecisionPolicy
from conftest import git

BILL = Actor.human("bill@example.com")
ORD = Actor.human("ord@example.com")
BOTH = Actor.human("both@example.com")
OTHER = Actor.human("other@example.com")
PROPOSER = Actor.human("prop@example.com")

RULES = """path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com, both@example.com]
  - path: services/orders/**
    approvers: [ord@example.com, both@example.com]
"""


def parse(text):
    return DecisionPolicy.parse(text)


def service_with(repo, config_text=RULES):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(config_text, encoding="utf-8")
    return DecisionService(repo)


def accepted(service, title, *paths):
    d = service.propose(Decision(title=title, summary="S", scope=Scope(paths=list(paths))), actor=PROPOSER).decisions[0]
    return service.accept(d.id, actor=BOTH if paths else PROPOSER).decisions[0]


# ---------------------------------------------------------------- validation

def test_parses_rules_and_lowercases_emails():
    policy = parse("path_approvers:\n  - path: libs/**\n    approvers: [A@X.io]\n")
    assert policy.path_approvers[0].path == "libs/**"
    assert policy.path_approvers[0].approvers == ["a@x.io"]


def test_default_has_no_rules():
    assert DecisionPolicy().path_approvers == []


@pytest.mark.parametrize("text", [
    "path_approvers: libs\n",
    "path_approvers:\n  - libs\n",
    "path_approvers:\n  - path: libs\n",
    "path_approvers:\n  - approvers: [a@x.io]\n",
    "path_approvers:\n  - path: libs\n    approvers: []\n",
    "path_approvers:\n  - path: libs\n    approvers: a@x.io\n",
    "path_approvers:\n  - path: libs\n    approvers: [not-an-email]\n",
    "path_approvers:\n  - path: ''\n    approvers: [a@x.io]\n",
    "path_approvers:\n  - path: /etc\n    approvers: [a@x.io]\n",
    "path_approvers:\n  - path: ../x\n    approvers: [a@x.io]\n",
    "path_approvers:\n  - path: libs\n    approvers: [a@x.io]\n    extra: 1\n",
    "path_approvers:\n  - path: libs\n    approvers: [a@x.io]\n  - path: libs/\n    approvers: [b@x.io]\n",
    "path_approvers:\n  - path: 12\n    approvers: [a@x.io]\n",
])
def test_invalid_rules_are_rejected(text):
    with pytest.raises(InvalidConfig):
        parse(text)


# ---------------------------------------------------------------- weakening

def test_removing_a_rule_is_weakening():
    old, new = parse(RULES), parse(RULES.split("  - path: services/orders")[0])
    assert any("services/orders/**" in line and "removed" in line for line in old.weakened_by(new))


def test_removing_all_rules_is_weakening():
    assert parse(RULES).weakened_by(DecisionPolicy())


def test_widening_a_rule_is_weakening():
    new = parse(RULES.replace("[bill@example.com, both@example.com]", "[bill@example.com, both@example.com, x@example.com]"))
    found = parse(RULES).weakened_by(new)
    assert found and "x@example.com" in found[0]


def test_narrowing_or_adding_rules_is_not_weakening():
    narrower = parse(RULES.replace("[bill@example.com, both@example.com]", "[bill@example.com]"))
    added = parse(RULES + "  - path: libs/**\n    approvers: [a@example.com]\n")
    assert parse(RULES).weakened_by(narrower) == [] and parse(RULES).weakened_by(added) == []


def test_review_reports_weakened_path_approvers_as_policy_weakened(git_repo):
    service_with(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions" / "config.yaml").write_text("", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "drop rules")
    report = review.review(git_repo, "main", "HEAD")
    assert [f.code for f in report.findings if f.level == "error"] == ["policy_weakened"]


# ---------------------------------------------------------------- enforcement

def test_billing_owner_cannot_deprecate_an_orders_decision(git_repo):
    service = service_with(git_repo)
    orders = accepted(service, "Orders use sagas", "services/orders/api")
    with pytest.raises(PolicyViolation) as error:
        service.deprecate(orders.id, actor=BILL, reason="no longer")
    assert "services/orders/**" in str(error.value) and "bill@example.com" in str(error.value)
    assert service.deprecate(orders.id, actor=ORD, reason="no longer").decisions[0].status == "deprecated"


def test_decision_touching_two_areas_needs_an_actor_listed_for_both(git_repo):
    service = service_with(git_repo)
    shared = accepted(service, "Shared client", "services/billing/client", "services/orders/client")
    for actor in (BILL, ORD, OTHER):
        with pytest.raises(PolicyViolation):
            service.deprecate(shared.id, actor=actor, reason="r")
    assert service.deprecate(shared.id, actor=BOTH, reason="r").decisions[0].status == "deprecated"


def test_every_deciding_action_is_governed(git_repo):
    service = service_with(git_repo, "")           # rules are added after the decisions exist
    proposed = [service.propose(Decision(title=f"Decision {i}", summary="S", scope=Scope(paths=["services/orders/x"])),
                                actor=PROPOSER).decisions[0] for i in range(4)]
    agent_accepted = service.accept(proposed[3].id, actor=Actor.agent("bot", on_behalf_of="ord@example.com")).decisions[0]
    service = service_with(git_repo)
    with pytest.raises(PolicyViolation):
        service.accept(proposed[0].id, actor=BILL)
    with pytest.raises(PolicyViolation):
        service.approve(proposed[0].id, actor=BILL)
    with pytest.raises(PolicyViolation):
        service.reject(proposed[0].id, actor=BILL, reason="r")
    with pytest.raises(PolicyViolation):
        service.confirm(agent_accepted.id, actor=BILL)
    with pytest.raises(PolicyViolation):
        service.supersede(agent_accepted.id, Decision(title="Newer one", summary="S"), actor=BILL)
    assert service.confirm(agent_accepted.id, actor=ORD).decisions[0].approval.confirmed_by == "human:ord@example.com"
    assert service.accept(proposed[0].id, actor=ORD).decisions[0].status == "accepted"


def test_supersede_checks_the_replacement_scope_too(git_repo):
    service = service_with(git_repo, "")
    old = accepted(service, "Old", "services/orders/a")
    new = service.propose(Decision(title="Newer", summary="S", scope=Scope(paths=["services/billing/a"])),
                          actor=PROPOSER).decisions[0]
    new = service.accept(new.id, actor=BOTH).decisions[0]
    service = service_with(git_repo)
    with pytest.raises(PolicyViolation):
        service.supersede(old.id, new.id, actor=ORD)           # orders owner, but the replacement is billing
    assert service.supersede(old.id, new.id, actor=BOTH).decisions[1].status == "superseded"


def test_agent_acts_as_the_person_it_works_for(git_repo):
    service = service_with(git_repo, "")
    d = service.propose(Decision(title="Some decision", summary="S", scope=Scope(paths=["services/orders/x"])),
                        actor=PROPOSER).decisions[0]
    service = service_with(git_repo)
    with pytest.raises(PolicyViolation):
        service.accept(d.id, actor=Actor.agent("bot", on_behalf_of="bill@example.com"))
    with pytest.raises(PolicyViolation):
        service.accept(d.id, actor=Actor.agent("bot"))
    assert service.accept(d.id, actor=Actor.agent("bot", on_behalf_of="ord@example.com")).decisions[0].status == "accepted"


def test_decisions_outside_every_rule_and_without_paths_are_unaffected(git_repo):
    service = service_with(git_repo)
    free = accepted(service, "Docs style", "docs")
    assert service.deprecate(free.id, actor=OTHER, reason="r").decisions[0].status == "deprecated"
    nopath = service.propose(Decision(title="Team habit", summary="S"), actor=PROPOSER).decisions[0]
    assert service.accept(nopath.id, actor=OTHER).decisions[0].status == "accepted"


def test_directory_scope_above_a_rule_still_touches_it(git_repo):
    service = service_with(git_repo, "")
    d = service.propose(Decision(title="All services", summary="S", scope=Scope(paths=["services"])),
                        actor=PROPOSER).decisions[0]
    service = service_with(git_repo)
    with pytest.raises(PolicyViolation):
        service.accept(d.id, actor=BILL)
    assert service.accept(d.id, actor=BOTH).decisions[0].status == "accepted"


def test_no_rules_means_behaviour_is_unchanged(git_repo):
    service = service_with(git_repo, "")
    d = service.propose(Decision(title="Some decision", summary="S", scope=Scope(paths=["services/orders/x"])),
                        actor=PROPOSER).decisions[0]
    assert service.accept(d.id, actor=OTHER).decisions[0].status == "accepted"
    assert service.deprecate(d.id, actor=BILL, reason="r").decisions[0].status == "deprecated"

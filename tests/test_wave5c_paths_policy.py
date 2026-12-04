"""X18: path_approvers matching holes (normalisation, globs, component-only scope) and X10b config warnings."""
import pytest

from decigraph import Scope, paths
from decigraph.service import Actor
from decigraph.service.errors import InvalidConfig, PolicyViolation
from decigraph.service.policy import DecisionPolicy

BILL = Actor.human("bill@example.com")
ORD = Actor.human("ord@example.com")
LEAD = Actor.human("lead@example.com")
OTHER = Actor.human("other@example.com")

RULES = """path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com, lead@example.com]
  - path: services/orders/**
    approvers: [ord@example.com, lead@example.com]
"""


@pytest.mark.parametrize("raw, clean", [
    ("a//b", "a/b"), ("./a/b", "a/b"), ("a/./b", "a/b"), ("a/b/../c", "a/c"), ("a/b/", "a/b"),
    (".//a", "a"), ("a\\b", "a/b"), ("a/..", ""), ("**/x", "**/x"),
])
def test_normalize_collapses_separators_dots_and_parents(raw, clean):
    assert paths.normalize(raw) == clean


def test_covers_uses_normalised_paths():
    assert paths.covers("services//orders", "services/orders/./x.py")
    assert paths.covers("services/orders", "services/billing/../orders/x.py")


@pytest.mark.parametrize("a, b, expected", [
    ("services/*/api", "services/billing/**", True),
    ("services/*", "services/billing/**", True),
    ("**/api", "services/billing/**", True),
    ("**", "services/billing/**", True),
    ("services/orders/api", "services/billing/**", False),
    ("services/o*/api", "services/billing/**", False),
    ("services", "services/billing/**", True),
    ("libs/*/x", "services/billing/**", False),
    ("services/billing/**/*.py", "services/billing/**", True),
])
def test_may_overlap(a, b, expected):
    assert paths.may_overlap(a, b) is expected


@pytest.mark.parametrize("scope_path", [
    "services//billing/x", "./services/billing/x", "services/./billing//x",
    "services/*/x", "services/**", "**/x", "services",
])
def test_unnormalised_and_glob_scopes_still_touch_a_rule(scope_path):
    policy = DecisionPolicy.parse(RULES)
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", OTHER, Scope(paths=[scope_path]))


def test_listed_actor_passes_for_every_touched_rule():
    policy = DecisionPolicy.parse(RULES)
    policy.check_scope("accept", BILL, Scope(paths=["services//billing/x"]))
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", BILL, Scope(paths=["services/*/x"]))   # glob also reaches orders
    policy.check_scope("accept", LEAD, Scope(paths=["services/*/x"]))


COMPONENTS = (RULES + "component_paths:\n  billing: [services/billing]\n  orders: [services/orders]\n"
              "lead_approvers: [lead@example.com]\n")


def test_component_only_scope_maps_through_component_paths():
    policy = DecisionPolicy.parse(COMPONENTS)
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", ORD, Scope(components=["billing"]))
    policy.check_scope("accept", BILL, Scope(components=["billing"]))


def test_unmapped_component_or_tag_only_scope_needs_a_lead_approver():
    policy = DecisionPolicy.parse(COMPONENTS)
    for scope in (Scope(components=["mystery"]), Scope(tags=["security"]), Scope(components=["billing", "mystery"])):
        with pytest.raises(PolicyViolation):
            policy.check_scope("accept", BILL, scope)
        policy.check_scope("accept", LEAD, scope)


def test_without_lead_approvers_an_unmapped_component_needs_every_rule():
    policy = DecisionPolicy.parse(RULES)
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", BILL, Scope(components=["mystery"]))
    policy.check_scope("accept", LEAD, Scope(components=["mystery"]))


def test_completely_unscoped_decisions_stay_unaffected():
    DecisionPolicy.parse(RULES).check_scope("accept", OTHER, Scope())


def test_no_rules_means_no_component_check():
    DecisionPolicy().check_scope("accept", OTHER, Scope(components=["x"], tags=["t"]))


@pytest.mark.parametrize("text", [
    "component_paths: x\n", "component_paths:\n  a: services\n", "component_paths:\n  a: ['../x']\n",
    "lead_approvers: [nope]\n",
])
def test_component_paths_and_lead_approvers_are_validated(text):
    with pytest.raises(InvalidConfig):
        DecisionPolicy.parse(text)


def test_weakening_component_mapping_and_lead_list():
    old = DecisionPolicy.parse(COMPONENTS)
    assert old.weakened_by(DecisionPolicy.parse(RULES))
    widened = DecisionPolicy.parse(COMPONENTS.replace("lead_approvers: [lead@example.com]",
                                                      "lead_approvers: [lead@example.com, x@example.com]"))
    assert any("x@example.com" in line for line in old.weakened_by(widened))


# ---------------------------------------------------------------- X10b

def test_empty_approvers_with_two_approvals_warns():
    warnings = DecisionPolicy.parse("required_approvals: 2\n").config_warnings()
    assert len(warnings) == 1 and "approvers" in warnings[0] and "required_approvals" in warnings[0]


@pytest.mark.parametrize("text", [
    "required_approvals: 1\n", "required_approvals: 2\napprovers: [a@x.io, b@x.io]\n", "",
])
def test_no_warning_otherwise(text):
    assert DecisionPolicy.parse(text).config_warnings() == []

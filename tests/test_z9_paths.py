"""Z9 (H37): a path plus an unmapped component under path_approvers gets an accurate refusal."""
import pytest

from decigraph import Decision, Scope
from decigraph.service import Actor
from decigraph.service.errors import PolicyViolation
from decigraph.service.policy import DecisionPolicy

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CONFIG = """
approvers: [asha@example.com, ben@example.com]
path_approvers:
  - path: src/db
    approvers: [asha@example.com]
  - path: docs/
    approvers: [ben@example.com]
"""


def refusal(scope, config=CONFIG):
    policy = DecisionPolicy.parse(config)
    with pytest.raises(PolicyViolation) as caught:
        policy.check_scope("accept", ASHA, scope)
    return str(caught.value)


def test_path_plus_unmapped_component_does_not_claim_the_scope_touches_an_unrelated_rule():
    text = refusal(Scope(paths=["src/db"], components=["billing"]))
    assert "docs/" in text
    assert "scope touches docs/" not in text
    assert "billing" in text and "component_paths" in text and "every path rule" in text


def test_a_plain_path_refusal_is_unchanged():
    text = refusal(Scope(paths=["docs/guide.md"]))
    assert "scope touches docs/" in text


def test_an_unmapped_component_alone_names_the_component():
    text = refusal(Scope(components=["billing"]))
    assert "billing" in text and "component_paths" in text


def test_lead_approvers_message_is_unchanged_for_tags_only():
    text = refusal(Scope(tags=["x"]), CONFIG + "lead_approvers: [ben@example.com]\n")
    assert "lead_approvers" in text and "cannot be placed" in text

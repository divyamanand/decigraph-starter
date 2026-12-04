"""H42: case, punctuation, whitespace and article/stopword-only edits are typo-class; meaning signals still demote."""
import pytest

from decigraph import Decision, DecisionService, Scope, correction
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
OLD = "Refund requests are processed asynchronously via a queue and the results are stored"


def _d(summary):
    return Decision(title="Title", summary=summary, scope=Scope(paths=["a"]))


@pytest.mark.parametrize("new", [
    "REFUND REQUESTS ARE PROCESSED ASYNCHRONOUSLY VIA A QUEUE AND THE RESULTS ARE STORED",
    "Refund requests are processed asynchronously via a queue and the results are stored...",
    "Refund requests are processed asynchronously via a queue and the results are stored.",
    "Refund  requests are processed\nasynchronously via a queue and the results are stored",
    "Refund requests are processed asynchronously via queue and results are stored",
    "Refund requests processed asynchronously via an queue and the results stored",
    "Refund requests, are processed asynchronously; via a queue, and the results are stored",
])
def test_trivial_wording_edits_are_typo_class(new):
    a = correction.assess(_d(OLD), _d(new))
    assert a.signals == () and not a.guarded and not a.refused, a


@pytest.mark.parametrize("new,fragment", [
    ("Refund requests are processed synchronously via a queue and the results are stored", "negated"),
    ("Refund requests are not processed asynchronously via a queue and the results are stored", "negation"),
    ("Refund requests are processed asynchronously via a queue and the 5 results are stored", "number"),
    ("Refund requests are processed asynchronously via a queue and the audit results are stored", "added"),
])
def test_meaning_signals_still_guard(new, fragment):
    a = correction.assess(_d(OLD), _d(new))
    assert a.guarded and a.signals, a
    assert any(fragment in s for s in a.signals), a.signals


def test_demotion_message_names_the_signal_and_the_way_forward(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com, ben@example.com]\n")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Refunds", summary="Refunds are asynchronous", scope=Scope(paths=["r"])),
                        actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    result = service.correct(d.id, actor=ASHA, reason="wording", summary="Refunds are not asynchronous")
    text = " ".join(w.message for w in result.warnings)
    assert "negation" in text and "not" in text and "decigraph approve" in text and "supersede" in text


def test_refusal_message_names_the_field_and_the_way_forward(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com]\n")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Refunds", summary="Refunds are asynchronous via queue",
                                 scope=Scope(paths=["r"])), actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    with pytest.raises(InvalidAction) as error:
        service.correct(d.id, actor=ASHA, reason="x", summary="Everything is synchronous in a transaction now")
    message = str(error.value)
    assert "summary" in message and "%" in message and "decigraph supersede" in message

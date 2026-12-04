"""Z9 (H37): `unlink` warns what review will say, as the README row claims."""
from decigraph import Decision, DecisionService, Scope
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def conflicting_pair(repo, accepted=True):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(repo)
    a = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S", scope=Scope(paths=["src/db/mongo"])), actor=ASHA).decisions[0]
    service.link(b.id, "conflicts_with", a.id, actor=ASHA)
    if accepted:
        service.accept(a.id, actor=ASHA)
    return service, a, b


def test_unlink_of_a_conflict_on_an_accepted_decision_warns_what_review_will_say(git_repo):
    service, a, b = conflicting_pair(git_repo)
    result = service.unlink(b.id, "conflicts_with", a.id, actor=ASHA, reason="independent: audit log only")
    text = " ".join(w.message for w in result.warnings)
    assert "conflict_link_unlinked" in text and "text" in text


def test_unlink_without_a_reason_warns_that_review_will_warn(git_repo):
    service, a, b = conflicting_pair(git_repo)
    result = service.unlink(b.id, "conflicts_with", a.id, actor=ASHA)
    text = " ".join(w.message for w in result.warnings)
    assert "conflict_link_removed" in text and "--reason" in text


def test_unlink_of_a_conflict_between_proposals_does_not_warn(git_repo):
    service, a, b = conflicting_pair(git_repo, accepted=False)
    assert service.unlink(b.id, "conflicts_with", a.id, actor=ASHA).warnings == []


def test_cli_unlink_prints_the_warning(git_repo, monkeypatch, capsys):
    service, a, b = conflicting_pair(git_repo)
    monkeypatch.chdir(git_repo)
    assert main(["unlink", b.id, "conflicts_with", a.id, "--reason", "independent"]) == 0
    assert "warning:" in capsys.readouterr().out

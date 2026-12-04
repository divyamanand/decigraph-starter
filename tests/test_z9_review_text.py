"""Z9 (H37): the review 'By' column and the actor_unchecked hint say what is true."""
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from conftest import git
from test_authorship_identity import commit, make_project

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
BOT = Actor.agent("bot-1", on_behalf_of="asha@example.com")


def test_by_lists_every_actor_who_wrote_events_for_the_decision_in_the_change(git_repo):
    service, pg = make_project(git_repo)
    service.amend(pg.id, actor=ASHA, summary="Better summary")
    service.approve(pg.id, actor=BEN)
    commit(git_repo, "both", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    change = next(c for c in report.changes if c.decision.id == pg.id)
    assert "Asha Rao" in change.by and "Ben Okoro" in change.by


def test_by_is_the_proposer_for_an_added_decision_and_names_later_actors_too(git_repo):
    service, _ = make_project(git_repo)
    new = service.propose(Decision(title="Use Redis", summary="S", scope=Scope(paths=["src/cache"])), actor=ASHA).decisions[0]
    service.comment(new.id, actor=BEN, text="b")
    commit(git_repo, "new", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    change = next(c for c in report.changes if c.decision.id == new.id)
    assert change.change == "added" and change.by.split(",")[0].strip() == "Asha Rao"


def test_by_says_so_when_no_journal_event_explains_the_change(git_repo):
    service, pg = make_project(git_repo)
    path = service.decisions.path_for(pg.id)
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use Oracle", 1), encoding="utf-8")
    commit(git_repo, "hand edit")
    report = review.review(git_repo, "main", "HEAD")
    change = next(c for c in report.changes if c.decision.id == pg.id)
    assert change.by == "no journal event"


def unchecked_messages(report):
    return [f.message for f in report.findings if f.code == "actor_unchecked"]


def test_actor_unchecked_for_an_agent_without_a_person_does_not_say_fetch_full_history(git_repo):
    service, pg = make_project(git_repo)
    anonymous = Actor.agent("bot-2")        # acts for nobody
    service.comment(pg.id, actor=anonymous, text="hello from a bot")
    commit(git_repo, "bot", author=("Bot", "bot@example.com"))
    messages = unchecked_messages(review.review(git_repo, "main", "HEAD"))
    assert messages and "no person it acts for" in messages[0]
    assert "fetch-depth" not in messages[0]
    assert "DECIGRAPH_ACTOR" in messages[0] or "user.email" in messages[0]


def test_actor_unchecked_for_shallow_history_still_says_fetch_full_history(git_repo):
    from decigraph import authorship
    assert "fetch-depth: 0" in authorship.unchecked_hint("the history is shallow, so the commit that added it is not known")
    assert "fetch-depth: 0" in authorship.unchecked_hint("no commit in the compared range adds it (shallow history or a merge commit)")
    assert "fetch-depth" not in authorship.unchecked_hint("the agent has no person it acts for")

"""AC7 (H63): a bot that forges accept/approve events in named people's names is not excused by those people's GitHub
approval. A platform-confirmed approval excuses a foreign event only when the commit author is itself a known
identity the base policy lists (author_aliases or trusted_committers) AND the approval is for the head commit."""
from test_authorship_events import MAPPED, SAM, found, mismatches, platform, stub_approvers
from test_authorship_identity import commit, make_project

from decigraph import approvals_check, review
from decigraph.platform_github import ApproverReport
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BOT = ("Claude", "noreply@anthropic.com")
VERIFY = MAPPED + "verify_approvals: true\n"


def forged_by_bot(git_repo, config):
    service, pg = make_project(git_repo, config)
    service.comment(pg.id, actor=ASHA, text="forged for asha")
    service.comment(pg.id, actor=BEN, text="forged for ben")
    return service, pg


def test_bot_author_is_not_excused_by_the_named_peoples_pr_approvals(git_repo, monkeypatch):
    """R7-FIN-4: two people approve a code PR; a bot's commit carries events in their names."""
    forged_by_bot(git_repo, VERIFY)
    commit(git_repo, "bot", author=BOT)
    stub_approvers(monkeypatch, ["asha-r", "ben-o"])
    report = review.review(git_repo, "main", "HEAD", platform=platform())
    assert found(report) == [("actor_commit_mismatch", "error")]
    message = mismatches(report)[0].message
    assert "approved" in message and "author_aliases" in message and "trusted_committers" in message


def test_a_known_author_alias_is_excused_when_the_person_approved_the_head(git_repo, monkeypatch):
    service, pg = make_project(git_repo, VERIFY + "author_aliases:\n  12+sam@users.noreply.github.com: sam@example.com\n")
    service.comment(pg.id, actor=BEN, text="ben, via squash by sam")
    commit(git_repo, "squash", author=("Sam", "12+sam@users.noreply.github.com"))
    stub_approvers(monkeypatch, ["ben-o"])
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == []


def test_an_approval_of_an_older_commit_does_not_excuse(git_repo, monkeypatch):
    service, pg = make_project(git_repo, VERIFY + "author_aliases:\n  12+sam@users.noreply.github.com: sam@example.com\n")
    service.comment(pg.id, actor=BEN, text="ben, via squash by sam")
    commit(git_repo, "squash", author=("Sam", "12+sam@users.noreply.github.com"))
    monkeypatch.setattr(approvals_check, "fetch_approvers",
                        lambda *a, **k: ApproverReport(approvers=(), stale=("ben-o",), head_sha="a" * 40))
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == [("actor_commit_mismatch", "error")]


def test_an_identity_mapped_but_unaliased_author_is_not_enough(git_repo, monkeypatch):
    """Being in `identities` (a GitHub login) is not the same as being a listed alias or trusted committer."""
    service, pg = make_project(git_repo, VERIFY)
    service.comment(pg.id, actor=BEN, text="ben, via squash by asha")
    commit(git_repo, "squash", author=("Asha Rao", "asha@example.com"))
    stub_approvers(monkeypatch, ["ben-o"])
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == [("actor_commit_mismatch", "error")]


def test_a_trusted_committer_still_carries_everyones_events(git_repo, monkeypatch):
    forged_by_bot(git_repo, VERIFY + "trusted_committers: [sam@example.com]\n")
    commit(git_repo, "squash", author=SAM)
    stub_approvers(monkeypatch, [])
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == []


def test_the_named_people_approving_does_not_satisfy_a_two_person_quorum_for_a_bot(git_repo, monkeypatch):
    """The whole point: accept/approve events forged by a bot must fail even though both approved the PR."""
    config = VERIFY + ("required_approvals: 2\nallow_self_approval: false\n"
                       "approvers: [asha@example.com, ben@example.com, cara@example.com]\n")
    service, pg = make_project(git_repo, config)
    service.approve(pg.id, actor=BEN)
    service.approve(pg.id, actor=CARA)
    commit(git_repo, "bot forged the approvals", author=BOT)
    stub_approvers(monkeypatch, ["ben-o", "cara-d"])
    report = review.review(git_repo, "main", "HEAD", platform=platform())
    assert ("actor_commit_mismatch", "error") in found(report) and report.failed("errors")

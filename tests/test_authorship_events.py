"""Y1 (H1-H5, H19): every journal event is judged on its own against the commit that added it."""
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph import authorship, approvals_check
from decigraph.approvals_check import PlatformInfo
from decigraph.platform_github import ApproverReport
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git
from forge import hash_of, write_event
from test_authorship_identity import commit, make_project

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
SAM = ("Sam Squash", "sam@example.com")
AUTH = ("actor_commit_mismatch", "actor_unchecked", "commit_unsigned", "signer_mismatch", "legacy_event_added")
MAPPED = "identities:\n  asha@example.com: asha-r\n  ben@example.com: ben-o\n  cara@example.com: cara-d\n"


def found(report, *codes):
    return [(f.code, f.level) for f in report.findings if f.code in (codes or AUTH)]


def mismatches(report):
    return [f for f in report.findings if f.code == "actor_commit_mismatch"]


def test_forged_event_next_to_the_authors_own_event_is_an_error_even_when_everyone_is_mapped(git_repo):
    service, pg = make_project(git_repo, MAPPED)
    service.comment(pg.id, actor=ASHA, text="mine")
    service.comment(pg.id, actor=CARA, text="forged for cara")
    commit(git_repo, "squash", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    assert found(report) == [("actor_commit_mismatch", "error")]
    assert "cara@example.com" in mismatches(report)[0].message
    assert report.failed("errors")


def test_squash_by_a_third_person_flags_every_foreign_person(git_repo):
    service, pg = make_project(git_repo, MAPPED)
    service.comment(pg.id, actor=ASHA, text="a")
    service.comment(pg.id, actor=BEN, text="b")
    commit(git_repo, "squash", author=SAM)
    report = review.review(git_repo, "main", "HEAD")
    people = " ".join(f.message for f in mismatches(report))
    assert "asha@example.com" in people and "ben@example.com" in people
    assert all(f.level == "error" for f in mismatches(report))


def test_trusted_committer_may_carry_everyones_events(git_repo):
    service, pg = make_project(git_repo, "trusted_committers:\n  - sam@example.com\n")
    service.comment(pg.id, actor=ASHA, text="a")
    service.comment(pg.id, actor=BEN, text="b")
    commit(git_repo, "squash", author=SAM)
    assert found(review.review(git_repo, "main", "HEAD")) == []


def test_bot_looking_author_is_an_error_unless_trusted(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=BEN, text="b")
    commit(git_repo, "bot", author=("Bot", "x[bot]@users.noreply.github.com"))
    assert found(review.review(git_repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def platform():
    return PlatformInfo("o/r", 7, "tok", "a" * 40)


def stub_approvers(monkeypatch, logins):
    monkeypatch.setattr(approvals_check, "fetch_approvers",
                        lambda *a, **k: ApproverReport(approvers=tuple(logins), head_sha="a" * 40))


def test_foreign_event_is_accepted_when_the_platform_confirms_that_persons_approval(git_repo, monkeypatch):
    # H63: the excuse needs the commit author to be a listed alias (or trusted committer) as well.
    service, pg = make_project(git_repo, MAPPED + "verify_approvals: true\n"
                               "author_aliases:\n  12+asha@users.noreply.github.com: asha@example.com\n")
    service.comment(pg.id, actor=ASHA, text="mine")
    service.comment(pg.id, actor=BEN, text="ben, via squash")
    commit(git_repo, "squash", author=("Asha Rao", "12+asha@users.noreply.github.com"))
    stub_approvers(monkeypatch, ["ben-o"])
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == []
    stub_approvers(monkeypatch, ["someone-else"])
    assert found(review.review(git_repo, "main", "HEAD", platform=platform())) == [("actor_commit_mismatch", "error")]


def test_signed_by_the_actors_key_vouches_for_the_actors_event(git_repo, monkeypatch):
    service, pg = make_project(git_repo, "signing_keys:\n  ben@example.com:\n    - ABCD1234ABCD1234\n")
    service.comment(pg.id, actor=BEN, text="signed by ben, committed by sam")
    commit(git_repo, "x", author=SAM)
    monkeypatch.setattr(authorship, "_signature_status", lambda root, sha: "G")
    monkeypatch.setattr(authorship, "_signature_identity", lambda root, sha: {"abcd1234abcd1234"})
    assert found(review.review(git_repo, "main", "HEAD")) == []
    monkeypatch.setattr(authorship, "_signature_identity", lambda root, sha: {"ffff0000ffff0000"})
    assert found(review.review(git_repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_co_authored_by_trailer_does_not_vouch_for_an_unmapped_person(git_repo):
    service, pg = make_project(git_repo, MAPPED)
    service.comment(pg.id, actor=CARA, text="forged")
    commit(git_repo, "pair\n\nCo-authored-by: Cara <cara@example.com>", author=("Ben Okoro", "ben@example.com"))
    assert found(review.review(git_repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_co_authored_by_trailer_counts_only_for_a_person_the_base_alias_map_names(git_repo):
    service, pg = make_project(git_repo, "author_aliases:\n  12+cara@users.noreply.github.com: cara@example.com\n")
    service.comment(pg.id, actor=CARA, text="pair")
    commit(git_repo, "pair\n\nCo-authored-by: Cara <cara@example.com>", author=("Ben Okoro", "ben@example.com"))
    assert found(review.review(git_repo, "main", "HEAD")) == []


KEYS = "signing_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n  ben@example.com: [BBBB2222BBBB2222]\n"


def test_signer_must_be_a_key_of_the_commit_author(git_repo, monkeypatch):
    service, pg = make_project(git_repo, "require_signed_commits: true\n" + KEYS)
    service.comment(pg.id, actor=ASHA, text="mine")
    commit(git_repo)
    monkeypatch.setattr(authorship, "_signature_status", lambda root, sha: "G")
    monkeypatch.setattr(authorship, "_signature_identity", lambda root, sha: {"aaaa1111aaaa1111"})
    assert found(review.review(git_repo, "main", "HEAD")) == []
    monkeypatch.setattr(authorship, "_signature_identity", lambda root, sha: {"bbbb2222bbbb2222", "ben@example.com"})
    report = review.review(git_repo, "main", "HEAD")
    assert found(report) == [("signer_mismatch", "error")]
    assert report.failed("errors")


def test_signing_keys_removal_and_change_count_as_policy_changes():
    old = DecisionPolicy.parse(KEYS)
    assert old.weakened_by(DecisionPolicy())
    assert old.weakened_by(DecisionPolicy.parse("signing_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n"))
    widened = DecisionPolicy.parse(KEYS.replace("[AAAA1111AAAA1111]", "[AAAA1111AAAA1111, CCCC]"))
    assert old.onboarding_changes(widened)
    with pytest.raises(Exception):
        DecisionPolicy.parse("signing_keys:\n  not-an-email: [X]\n")


def test_bare_review_checks_commit_authors_like_the_action(git_repo):
    service, pg = make_project(git_repo, MAPPED)
    service.comment(pg.id, actor=CARA, text="forged")
    commit(git_repo, "forged", author=("Mallory", "mallory@evil.test"))
    assert found(review.review(git_repo, "main")) == [("actor_commit_mismatch", "error")]


def test_bare_review_says_so_when_history_cannot_attribute(git_repo, tmp_path):
    import subprocess
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=BEN, text="b")
    commit(git_repo, "x", author=("Ben Okoro", "ben@example.com"))
    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-single-branch", git_repo.resolve().as_uri(), str(clone)],
                   check=True, capture_output=True, timeout=90)
    git(clone, "checkout", "-q", "feature")
    report = review.review(clone, "origin/main")
    assert ("actor_unchecked", "warning") in found(report)


def test_mismatch_message_gives_next_steps(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=Actor.agent("claude-code", on_behalf_of="cara@example.com"), text="n")
    commit(git_repo, "x", author=("Ben", "ben@example.com"))
    text = mismatches(review.review(git_repo, "main", "HEAD"))[0].message
    for needle in ("author_aliases", "noreply", "DECIGRAPH_ACTOR", "trusted_committers", "verify_approvals",
                   "signing_keys", "separate commit"):
        assert needle in text


def test_new_legacy_event_that_is_the_newest_of_a_decision_is_an_error(git_repo):
    service, pg = make_project(git_repo)
    write_event(git_repo, pg.id, after_hash=None, actor=ASHA, action="comment", schema="1.0", chain=False)
    commit(git_repo, "legacy")
    report = review.review(git_repo, "main", "HEAD")
    assert ("legacy_event_added", "error") in found(report)
    assert report.failed("errors")


def test_new_legacy_event_followed_by_a_newer_event_stays_a_warning(git_repo):
    from datetime import datetime, timedelta, timezone
    service, pg = make_project(git_repo)
    write_event(git_repo, pg.id, after_hash=None, actor=ASHA, action="comment", schema="1.0", chain=False,
                when=datetime.now(timezone.utc) - timedelta(hours=1))
    # Exercise the review detector with a deliberately hand-written successor;
    # the real service must refuse unbound legacy history.
    import pytest
    from decigraph.service.errors import InvalidAction
    with pytest.raises(InvalidAction, match="root"):
        service.comment(pg.id, actor=ASHA, text="newer")
    legacy = next(e for e in service.journal.list_all() if e.schema_version == "1.0")
    from decigraph.integrity import file_hash
    write_event(git_repo, pg.id, after_hash=None, actor=ASHA, action="comment",
                prev_hash=file_hash(service.journal.path_for(legacy)),
                when=datetime.now(timezone.utc))
    commit(git_repo, "legacy then current")
    assert ("legacy_event_added", "warning") in found(review.review(git_repo, "main", "HEAD"))


def test_info_actor_unchecked_is_rendered_collapsed_in_the_comment():
    from decigraph.review import Finding, ReviewReport
    report = ReviewReport(base="main", head="HEAD")
    report.findings.append(Finding("actor_unchecked", "info", "2 events could not be tied to a commit author: x."))
    text = review.to_markdown(report)
    assert "<details>" in text and "could not be tied to a commit author" in text

"""H47 / H46 (AA8): `decigraph commit`, whoami env, doctor merge-driver PATH check, --note aliases, message fixes."""
import json
import re

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import PolicyViolation
from conftest import git
from forge import write_event, hash_of

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.delenv(name, raising=False)

    def run(*args, expect=0):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured.out if code == 0 else captured.err
    run.repo = git_repo
    return run


def decision_file(repo, pg):
    return repo / ".decisions" / "decisions" / f"{pg.id}.md"


def shared_checkout(git_repo):
    """Asha (the git user) and Ben both wrote events in one checkout; nothing is committed yet."""
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "start")
    git(git_repo, "checkout", "-q", "-b", "work")
    # Ben is known to the project through an earlier commit of his own
    (git_repo / "ben.txt").write_text("x", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "ben was here", author=("Ben Okoro", "ben@example.com"))
    service.comment(pg.id, actor=ASHA, text="asha note")
    service.comment(pg.id, actor=BEN, text="ben note")
    (git_repo / "app.py").write_text("print(1)\n", encoding="utf-8")
    return service, pg


def test_commit_splits_events_into_one_commit_per_person(cli):
    shared_checkout(cli.repo)
    out = cli("commit", "--final-message", "app code", "--path", "app.py")
    log = git(cli.repo, "log", "--format=%an <%ae> | %cn <%ce> | %s", "-4").splitlines()
    assert log[0].startswith("Asha Rao <asha@example.com> | Asha Rao <asha@example.com> | app code")
    authors = {line.split(" | ")[0] for line in log[1:3]}
    assert authors == {"Ben Okoro <ben@example.com>", "Asha Rao <asha@example.com>"}
    ben_line = next(line for line in log[1:3] if line.startswith("Ben Okoro"))
    assert "| Asha Rao <asha@example.com> |" in ben_line            # committer stays the current user
    assert "2 commit" in out
    assert git(cli.repo, "status", "--porcelain").strip() == ""
    report = review.review(cli.repo, "main", "HEAD")
    assert [f.code for f in report.findings if f.code in ("actor_commit_mismatch", "actor_unchecked")] == []


def test_non_decision_changes_wait_for_the_named_final_commit(cli):
    shared_checkout(cli.repo)
    cli("commit")
    assert "app.py" in git(cli.repo, "status", "--porcelain")
    cli("commit", "--final-message", "add app", "--path", "app.py")
    assert git(cli.repo, "status", "--porcelain").strip() == ""


def test_dry_run_changes_nothing(cli):
    shared_checkout(cli.repo)
    before = git(cli.repo, "rev-parse", "HEAD")
    out = cli("commit", "--dry-run")
    assert "ben@example.com" in out and git(cli.repo, "rev-parse", "HEAD") == before


def test_unknown_person_is_refused_and_nothing_is_committed(cli):
    service, pg = shared_checkout(cli.repo)
    write_event(cli.repo, pg.id, after_hash=hash_of(decision_file(cli.repo, pg)), actor=Actor.human("ceo@x.com", name="The CEO"),
                action="comment")
    before = git(cli.repo, "rev-parse", "HEAD")
    err = cli("commit", expect=1)
    assert "ceo@x.com" in err and "not a known person" in err
    assert git(cli.repo, "rev-parse", "HEAD") == before


def test_person_without_an_email_is_refused(cli):
    service, pg = shared_checkout(cli.repo)
    write_event(cli.repo, pg.id, after_hash=hash_of(decision_file(cli.repo, pg)),
                actor=Actor.human("nobody", name="No Body"), action="comment")
    err = cli("commit", expect=1)
    assert "e-mail" in err and "nobody" in err


def test_agent_without_a_person_is_refused(cli):
    service, pg = shared_checkout(cli.repo)
    write_event(cli.repo, pg.id, after_hash=hash_of(decision_file(cli.repo, pg)),
                actor=Actor.agent("bot"), action="comment")
    assert "bot" in cli("commit", expect=1)


def test_modified_existing_journal_event_is_refused(cli):
    shared_checkout(cli.repo)
    git(cli.repo, "add", "-A")
    git(cli.repo, "commit", "-q", "-m", "all")
    old = sorted((cli.repo / ".decisions" / "journal").glob("*.json"))[0]
    old.write_text(old.read_text(encoding="utf-8").replace('"note": ""', '"note": "edited"'), encoding="utf-8")
    assert "journal" in cli("commit", expect=1)


def test_helper_does_not_make_a_forgery_pass_review(cli):
    """A forged event naming an unknown person is refused, so it cannot be laundered into a matching commit."""
    service, pg = shared_checkout(cli.repo)
    write_event(cli.repo, pg.id, after_hash=hash_of(decision_file(cli.repo, pg)),
                actor=Actor.human("ceo@x.com"), action="comment")
    cli("commit", expect=1)
    git(cli.repo, "add", "-A")
    git(cli.repo, "commit", "-q", "-m", "by hand")
    report = review.review(cli.repo, "main", "HEAD")
    assert any(f.code == "actor_commit_mismatch" for f in report.findings)


def test_nothing_to_commit_says_so(cli):
    DecisionService(cli.repo)
    assert "Nothing" in cli("commit")


# ------------------------------------------------------------------ H46 parts

def test_whoami_honours_git_author_email_like_git(cli, monkeypatch):
    DecisionService(cli.repo)
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "ben@example.com")
    assert cli("whoami").split()[0] == "human:ben@example.com"
    monkeypatch.delenv("GIT_AUTHOR_EMAIL")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "cy@example.com")
    assert cli("whoami").split()[0] == "human:cy@example.com"


def test_doctor_warns_when_the_merge_driver_command_is_not_on_path(cli):
    cli("init")
    git(cli.repo, "config", "merge.decigraph.driver", "no-such-decigraph-binary merge-driver %O %A %B %P")
    data = json.loads(cli("doctor", "--json"))
    assert data["merge_driver_command"]["resolves"] is False
    assert any("no-such-decigraph-binary" in w and "PATH" in w for w in data["warnings"])
    git(cli.repo, "config", "merge.decigraph.driver", "git merge-driver %O %A %B %P")
    data = json.loads(cli("doctor", "--json"))
    assert data["merge_driver_command"]["resolves"] is True
    assert not any("merge driver" in w.lower() and "PATH" in w for w in data["warnings"])


def test_note_is_an_alias_of_reason_for_deprecate_correct_unlink(cli):
    cli("init", "--required-approvals", "1")
    ids = []
    for title, path in (("Alpha thing", "src/a"), ("Beta thing", "src/b")):
        out = cli("propose", "--title", title, "--summary", "S", "--path", path, "--json")
        ids.append(json.loads(out)["decisions"][0]["short_id"])
    a, b = ids
    cli("accept", a)
    cli("link", a, "related_to", b)
    assert "Unlinked" in cli("unlink", a, "related_to", b, "--note", "no longer related")
    cli("correct", a, "--title", "Alpha thingy", "--note", "typo")
    assert "Deprecated" in cli("deprecate", a, "--note", "gone")
    cli("deprecate", b, "-m", "short flag")
    cli("accept", "zzzz", "--note", "x", expect=1)        # accept keeps --note (parses; fails only on the id)


@pytest.fixture
def mismatch_message(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    for n in range(3):
        service.comment(pg.id, actor=Actor.human("ceo@x.com", name="The CEO"), text=f"n{n}")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "x", author=("Mallory", "mallory@evil.test"))
    report = review.review(git_repo, "main", "HEAD")
    return next(f.message for f in report.findings if f.code == "actor_commit_mismatch")


def test_actor_list_has_no_stray_count(mismatch_message):
    assert "(The CEO)" in mismatch_message
    assert not re.search(r"\(The CEO, \d+\)", mismatch_message)


def test_cross_cutting_refusal_names_every_rule_and_hints_at_lead_route(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text(
        "path_approvers:\n  - path: services/billing/**\n    approvers: [bill@example.com, both@example.com]\n"
        "  - path: services/orders/**\n    approvers: [ord@example.com, both@example.com]\n"
        "lead_approvers: [lead@example.com]\n", encoding="utf-8")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Shared client", summary="S",
                                 scope=Scope(paths=["services/billing/c", "services/orders/c"])),
                        actor=Actor.human("prop@example.com")).decisions[0]
    with pytest.raises(PolicyViolation) as error:
        service.accept(d.id, actor=Actor.human("other@example.com"))
    text = str(error.value)
    assert "services/billing/**" in text and "services/orders/**" in text
    assert "lead_approvers" in text and "tag" in text
    with pytest.raises(PolicyViolation) as error:
        service.accept(d.id, actor=Actor.human("bill@example.com"))
    assert "services/orders/**" in str(error.value) and "lead_approvers" in str(error.value)

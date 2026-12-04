"""H52 (AB5): `decigraph commit` under require_signed_commits + signing_keys, untracked sweep, author names."""
import pytest

from decigraph import Decision, DecisionService, Scope
from decigraph.cli import main
from decigraph.commit_helper import signing_conflict
from decigraph.doctor import inspect
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
SIGNED = "require_signed_commits: true\nsigning_keys: {asha@example.com: [AAAA], ben@example.com: [BBBB]}\n"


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


def shared(repo, config=""):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                         actor=ASHA).decisions[0]
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "ben.txt").write_text("x", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ben was here", author=("Ben Okoro", "ben@example.com"))
    service.comment(pg.id, actor=ASHA, text="asha note")
    return service, pg


def test_signed_policy_refuses_per_person_commits_and_says_why(cli):
    service, pg = shared(cli.repo, SIGNED)
    service.comment(pg.id, actor=BEN, text="ben note")
    before = git(cli.repo, "rev-parse", "HEAD")
    err = cli("commit", expect=1)
    for needle in ("signer_mismatch", "trusted_committers", "signs their own", "--as-me", "Nothing was committed"):
        assert needle in err, err
    assert git(cli.repo, "rev-parse", "HEAD") == before


def test_as_me_commits_when_every_event_is_the_signers(cli):
    service, pg = shared(cli.repo, SIGNED)
    out = cli("commit", "--as-me")
    assert "1 commit" in out
    assert git(cli.repo, "log", "-1", "--format=%ae|%ce").strip() == "asha@example.com|asha@example.com"


def test_as_me_refuses_someone_elses_event(cli):
    service, pg = shared(cli.repo, SIGNED)
    service.comment(pg.id, actor=BEN, text="ben note")
    err = cli("commit", "--as-me", expect=1)
    assert "only for events that all belong to you" in err and "ben@example.com" in err


def test_trusted_committer_may_use_the_helper_under_signing(cli):
    service, pg = shared(cli.repo, SIGNED + "trusted_committers: [asha@example.com]\n")
    service.comment(pg.id, actor=BEN, text="ben note")
    assert "2 commit" in cli("commit")


def test_unsigned_policy_and_keyless_policy_are_not_affected(cli):
    assert signing_conflict(DecisionPolicy(), "a@x.com") is None
    assert signing_conflict(DecisionPolicy(require_signed_commits=True), "a@x.com") is None
    assert signing_conflict(DecisionPolicy(require_signed_commits=True, signing_keys={"a@x.com": ["K"]}), "a@x.com")


def test_doctor_warns_when_signing_is_required_and_the_helper_is_in_use(cli):
    shared(cli.repo)                                    # no signing yet: the helper works
    service = DecisionService(cli.repo)
    pg = service.list()[0] if hasattr(service, "list") else None
    ids = [p.stem for p in (cli.repo / ".decisions" / "decisions").glob("*.md")]
    service.comment(ids[0], actor=BEN, text="ben note")
    cli("commit")
    (cli.repo / ".decisions" / "config.yaml").write_text(SIGNED, encoding="utf-8")
    policy = DecisionPolicy.load(cli.repo / ".decisions")
    warnings = inspect(cli.repo, False, policy)["warnings"]
    assert any("shared-checkout helper" in w and "signer_mismatch" in w for w in warnings), warnings


def test_doctor_is_quiet_when_the_helper_was_never_used(cli):
    shared(cli.repo)
    (cli.repo / ".decisions" / "config.yaml").write_text(SIGNED, encoding="utf-8")
    policy = DecisionPolicy.load(cli.repo / ".decisions")
    assert not any("shared-checkout helper" in w for w in inspect(cli.repo, False, policy)["warnings"])


def test_untracked_files_are_not_swept_into_the_final_commit(cli):
    service, pg = shared(cli.repo)
    (cli.repo / "tracked.txt").write_text("1", encoding="utf-8")
    git(cli.repo, "add", "tracked.txt")
    git(cli.repo, "commit", "-q", "-m", "t")
    (cli.repo / "tracked.txt").write_text("2", encoding="utf-8")
    (cli.repo / "scratch.log").write_text("junk", encoding="utf-8")
    (cli.repo / "secret.env").write_text("K=1", encoding="utf-8")
    out = cli("commit", "--final-message", "tracked change")
    assert "scratch.log" in out and "secret.env" in out and "Left alone" in out
    status = git(cli.repo, "status", "--porcelain")
    assert "?? scratch.log" in status and "?? secret.env" in status and "tracked.txt" not in status
    shown = git(cli.repo, "show", "--stat", "--format=%s", "HEAD")
    assert "tracked.txt" in shown and "scratch.log" not in shown


def test_explicit_path_includes_an_untracked_file_and_unknown_path_is_refused(cli):
    service, pg = shared(cli.repo)
    (cli.repo / "new.py").write_text("1", encoding="utf-8")
    (cli.repo / "junk.log").write_text("1", encoding="utf-8")
    assert "named changed" not in cli("commit", "--final-message", "add", "--path", "new.py")
    assert "?? junk.log" in git(cli.repo, "status", "--porcelain")
    assert "new.py" in git(cli.repo, "show", "--stat", "--format=%s", "HEAD")
    assert "no changed file" in cli("commit", "--path", "nope.txt", expect=1)


def test_author_name_comes_from_history_never_the_local_committer_name(cli):
    service, pg = shared(cli.repo)
    git(cli.repo, "config", "user.name", "Local Nickname")
    cli("commit")
    log = git(cli.repo, "log", "--format=%an|%ae|%cn", "-2").splitlines()
    assert all("Local Nickname" not in line.split("|")[0] for line in log)
    asha = next(line for line in log if "asha@example.com" in line)
    assert asha.split("|")[0] == "Asha Rao"

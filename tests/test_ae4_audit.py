"""AE4 (audit): backdated chains, bulk actions, policy history, doctor strictness, rollback docs, anchors."""
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, Scope, anchor, authorship, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git, gpg_path
from forge import hash_of, write_event
from test_authorship_identity import commit, make_project

ROOT = Path(__file__).resolve().parent.parent
ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
needs_gpg = pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg not installed")


def days_ago(n):
    return datetime.now(timezone.utc) - timedelta(days=n)


def dates(when):
    iso = when.isoformat()
    return {"GIT_AUTHOR_DATE": iso, "GIT_COMMITTER_DATE": iso}


def backdated_proposal(repo, days=10):
    """What a skewed clock writes: a whole new decision whose events are all dated in the past (a consistent chain)."""
    past = DecisionService(repo, clock=lambda: days_ago(days))
    return past.propose(Decision(title="Retain card data for 7 years", summary="x", scope=Scope(paths=["src/billing"])),
                        actor=ASHA).decisions[0]


def skews(report):
    return [f for f in report.findings if f.code == "event_timestamp_skew"]


# ------------------------------------------------------------------ dates the signer cannot move

def test_chain_backdated_with_matching_git_dates_is_flagged_against_the_parent_commit(git_repo):
    make_project(git_repo)                                    # the base commit is dated now
    backdated_proposal(git_repo)
    commit(git_repo, env_extra=dates(days_ago(10)))           # event, author date and committer date all agree
    report = review.review(git_repo, "main", "HEAD")
    found = skews(report)
    assert len(found) == 1 and found[0].level == "warning"
    assert "parent" in found[0].message and "earlier" in found[0].message
    assert report.failed("tamper") and not report.failed("errors")


def test_a_commit_dated_after_its_parent_is_not_flagged(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="now")
    commit(git_repo)
    assert skews(review.review(git_repo, "main", "HEAD")) == []


def test_a_rebase_that_keeps_an_author_date_within_a_day_is_not_flagged(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="now")
    commit(git_repo, env_extra={"GIT_AUTHOR_DATE": (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()})   # committer date is today
    assert skews(review.review(git_repo, "main", "HEAD")) == []


def test_a_few_minutes_of_clock_difference_between_machines_is_not_flagged(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="now")
    commit(git_repo, env_extra=dates(datetime.now(timezone.utc) - timedelta(minutes=2)))
    assert skews(review.review(git_repo, "main", "HEAD")) == []


def test_signature_time_is_read_from_the_gpg_status_line():
    raw = ("[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG ABCDEF0123456789 Asha <a@x>\n"
           "[GNUPG:] VALIDSIG " + "A" * 40 + " 2026-12-05 1796428800 0 4 0 22 8 00 " + "A" * 40 + "\n")
    assert authorship.parse_signature_time(raw) == datetime.fromtimestamp(1796428800, timezone.utc)
    assert authorship.parse_signature_time("[GNUPG:] ERRSIG x\n") is None
    assert authorship.parse_signature_time("") is None


@pytest.fixture
def signed_world(git_repo, monkeypatch):
    home = Path(tempfile.mkdtemp(prefix="dg-ae4-", dir="/tmp" if Path("/tmp").is_dir() else None))

    def run(*args):
        result = subprocess.run(["gpg", "--homedir", gpg_path(home), "--batch", "--yes", "--no-tty",
                                 "--pinentry-mode", "loopback", *args], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=90)
        assert result.returncode == 0, result.stderr
        return result
    run("--passphrase=", "--quick-generate-key", "Asha Rao <asha@example.com>", "ed25519", "sign", "never")
    fingerprint = next(line.split(":")[9] for line in run("--list-keys", "--with-colons").stdout.splitlines()
                       if line.startswith("fpr:"))
    git(git_repo, "config", "user.signingkey", fingerprint)
    git(git_repo, "config", "gpg.program", Path(shutil.which("gpg")).as_posix())
    git(git_repo, "config", "gpg.format", "openpgp")
    monkeypatch.setenv("GNUPGHOME", gpg_path(home))
    yield git_repo, fingerprint
    subprocess.run(["gpgconf", "--homedir", gpg_path(home), "--kill", "all"], capture_output=True, timeout=30)
    shutil.rmtree(home, ignore_errors=True)


def signed_commit(repo, env=None):
    git(repo, "add", "-A")
    subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=true", "commit", "-q", "-S", "-m", "signed",
                    "--allow-empty"], check=True, capture_output=True, timeout=90, env={**os.environ, **(env or {})})


def signed_project(repo, fingerprint):
    config = f"require_signed_commits: true\nsigning_keys:\n  asha@example.com: [{fingerprint.lower()}]\n"
    service, pg = make_project(repo, config)
    return service, pg


@needs_gpg
def test_signature_made_today_on_a_commit_dated_ten_days_ago_is_flagged(signed_world):
    repo, fingerprint = signed_world
    signed_project(repo, fingerprint)
    # the parent check fires too; the signature finding is the one only the real signature time can give
    backdated_proposal(repo)
    signed_commit(repo, dates(days_ago(10)))
    report = review.review(repo, "main", "HEAD")
    found = [f for f in skews(report) if "signature" in f.message]
    assert len(found) == 1 and report.failed("tamper")


@needs_gpg
def test_an_honest_signed_commit_has_no_signature_skew(signed_world):
    repo, fingerprint = signed_world
    service, pg = signed_project(repo, fingerprint)
    service.comment(pg.id, actor=ASHA, text="now")
    signed_commit(repo)
    assert skews(review.review(repo, "main", "HEAD")) == []


# ------------------------------------------------------------------ bulk actions are visible

@pytest.fixture
def bulk_repo(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    service = DecisionService(git_repo)
    for i in range(6):
        service.propose(Decision(title=f"Adopt convention {i} for module m{i}", summary=f"Convention {i}",
                                 scope=Scope(paths=[f"src/mod{i}"])), actor=BEN)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "proposals")
    git(git_repo, "checkout", "-q", "-b", "feature")
    capsys.readouterr()
    return git_repo


def journal(repo):
    return [json.loads(p.read_text()) for p in sorted((repo / ".decisions" / "journal").glob("*.json"))]


def test_bulk_accept_marks_every_event_with_a_bulk_note(bulk_repo):
    assert main(["accept", "--all-ready"]) in (0, None)
    accepts = [e for e in journal(bulk_repo) if e["action"] == "accept"]
    assert len(accepts) == 6 and all(e["note"].startswith("[bulk: true") for e in accepts)
    assert "n=6" in accepts[0]["note"]


def test_a_single_accept_is_not_marked_bulk(bulk_repo):
    one = DecisionService(bulk_repo).list()[0]
    assert main(["accept", one.id]) in (0, None)
    accepts = [e for e in journal(bulk_repo) if e["action"] == "accept"]
    assert len(accepts) == 1 and "bulk" not in accepts[0]["note"]


def test_verify_reports_bulk_action_as_info_and_review_warns_with_the_count(bulk_repo, capsys):
    assert main(["accept", "--all-ready"]) in (0, None)
    git(bulk_repo, "add", "-A")
    git(bulk_repo, "commit", "-q", "-m", "accept all")
    capsys.readouterr()
    assert main(["verify", "--json"]) == 0
    issues = json.loads(capsys.readouterr().out)["issues"]
    bulk = [i for i in issues if i["code"] == "bulk_action"]
    assert len(bulk) == 1 and bulk[0]["level"] == "info" and "6 " in bulk[0]["message"]
    report = review.review(bulk_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "bulk_action"]
    assert len(found) == 1 and found[0].level == "warning" and found[0].count == 6
    assert "6 decision" in found[0].message and "asha@example.com" in found[0].message
    assert report.failed("warnings") and not report.failed("tamper") and not report.failed("errors")


def test_same_second_accepts_without_the_note_are_still_flagged(git_repo):
    service, pg = make_project(git_repo, "allow_self_approval: true\n")
    ids = [service.propose(Decision(title=f"Rule {i} about topic{i}", summary="S", scope=Scope(paths=[f"src/t{i}"])),
                           actor=BEN).decisions[0].id for i in range(6)]
    for ref in ids:
        service.accept(ref, actor=ASHA)
    moment = datetime.now(timezone.utc).replace(microsecond=0)
    for path in sorted((git_repo / ".decisions" / "journal").glob("*.json")):   # a hand-run loop: one second, no note
        data = json.loads(path.read_text())
        if data["action"] == "accept":
            data["timestamp"] = moment.isoformat()
            path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    commit(git_repo, "all", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    assert [f.count for f in report.findings if f.code == "bulk_action"] == [6]


# ------------------------------------------------------------------ policy changes are evidence

def test_review_names_who_changed_the_policy_and_how_it_was_signed(git_repo):
    make_project(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    commit(git_repo, "tighten", author=("Cara Diaz", "cara@example.com"))
    found = [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "policy_strengthened"]
    assert len(found) == 1 and found[0].level == "info"
    assert "cara@example.com" in found[0].message and "not signed" in found[0].message


def test_unsigned_policy_change_is_an_error_when_the_base_requires_signed_commits(git_repo):
    make_project(git_repo, "require_signed_commits: true\nsigning_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n")
    (git_repo / ".decisions" / "config.yaml").write_text(
        "require_signed_commits: true\nsigning_keys:\n  asha@example.com: [AAAA1111AAAA1111]\nrequired_approvals: 2\n",
        encoding="utf-8")
    commit(git_repo, "tighten")                                # strengthening, but nobody signed it
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "policy_change_unsigned"]
    assert len(found) == 1 and found[0].level == "error" and report.failed("errors")


def test_a_commit_that_does_not_touch_the_policy_adds_no_policy_finding(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="x")
    commit(git_repo)
    assert [f for f in review.review(git_repo, "main", "HEAD").findings if f.code.startswith("policy_")] == []


def doctor_strict(capsys, *args):
    capsys.readouterr()
    code = main(["doctor", "--strict", *args])
    return code, capsys.readouterr().out


READY = ("verify_approvals: true\nrequire_signed_commits: true\napprovers: [asha@example.com]\n"
         "required_approvals: 1\nidentities:\n  asha@example.com: asha-rao\n"
         "signing_keys:\n  asha@example.com: ABCD1234ABCD1234ABCD1234ABCD1234ABCD1234\n")


def ready_repo(repo, monkeypatch, config):
    monkeypatch.chdir(repo)
    assert main(["init"]) in (0, None)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (repo / ".github").mkdir(exist_ok=True)
    (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/o\n/.github/ @org/o\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")


def test_strict_fails_when_the_committed_policy_is_weaker_than_its_predecessor(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY.replace("required_approvals: 1", "required_approvals: 3")
               + "allow_self_approval: false\n")
    (git_repo / ".decisions" / "config.yaml").write_text(READY + "allow_self_approval: true\n", encoding="utf-8")
    git(git_repo, "commit", "-q", "-am", "tidy config")
    code, out = doctor_strict(capsys)
    assert code == 1 and "weaker than" in out and "required_approvals" in out and "allow_self_approval" in out


def test_strict_fails_when_the_working_policy_is_weaker_than_the_committed_one(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY.replace("required_approvals: 1", "required_approvals: 3"))
    (git_repo / ".decisions" / "config.yaml").write_text(READY, encoding="utf-8")       # not committed yet
    code, out = doctor_strict(capsys)
    assert code == 1 and "weaker than" in out


def test_strict_does_not_complain_when_the_policy_only_got_stricter(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY)
    (git_repo / ".decisions" / "config.yaml").write_text(
        READY.replace("required_approvals: 1", "required_approvals: 2"), encoding="utf-8")
    git(git_repo, "commit", "-q", "-am", "tighten")
    code, out = doctor_strict(capsys)
    assert "weaker than" not in out


def test_strict_fails_when_head_is_unsigned_and_signing_is_required(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY)
    code, out = doctor_strict(capsys)
    assert code == 1 and "HEAD commit is not signed" in out
    data = json.loads(doctor_strict(capsys, "--json")[1])
    assert any("HEAD commit is not signed" in item for item in data["strict_failures"])


def test_doctor_does_not_warn_forever_about_commit_as_me(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY)
    # what `decigraph commit --as-me` leaves: its subject, with the author and the committer being the same person
    git(git_repo, "commit", "-q", "--allow-empty", "-m", "Record 1 decision event(s) by asha@example.com")
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    warnings = " ".join(json.loads(capsys.readouterr().out)["warnings"])
    assert "shared-checkout helper" not in warnings


def test_doctor_still_warns_when_the_helper_authored_commits_as_someone_else(git_repo, monkeypatch, capsys):
    ready_repo(git_repo, monkeypatch, READY)
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ben", "GIT_AUTHOR_EMAIL": "ben@example.com"}
    subprocess.run(["git", "-C", str(git_repo), "commit", "-q", "--allow-empty", "-m",
                    "Record 1 decision event(s) by ben@example.com"], check=True, env=env, capture_output=True)
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    warnings = " ".join(json.loads(capsys.readouterr().out)["warnings"])
    assert "shared-checkout helper" in warnings


# ------------------------------------------------------------------ anchors across honest merges

def test_anchor_survives_an_honest_merge_of_an_older_branch(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    commit(git_repo, "init")
    git(git_repo, "checkout", "-q", "-b", "slow")
    DecisionService(git_repo).propose(Decision(title="Slow one", summary="S", scope=Scope(paths=["src/a"])), actor=ASHA)
    commit(git_repo, "slow")
    git(git_repo, "checkout", "-q", "main")
    DecisionService(git_repo).propose(Decision(title="Fast one", summary="S", scope=Scope(paths=["src/b"])), actor=BEN)
    commit(git_repo, "fast")
    capsys.readouterr()
    assert main(["anchor"]) in (0, None)
    pin = capsys.readouterr().out.strip()
    assert "@" in pin and anchor.parse(pin)[0] == 1
    git(git_repo, "merge", "-q", "--no-ff", "-m", "merge slow", "slow")
    capsys.readouterr()
    code = main(["anchor", "--verify", pin])
    out = capsys.readouterr().out
    assert code in (0, None), out
    assert "ancestor" in out and "nothing was edited" in out


def test_anchor_still_fails_when_history_was_rewritten(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    commit(git_repo, "init")
    DecisionService(git_repo).propose(Decision(title="One", summary="S", scope=Scope(paths=["src/a"])), actor=ASHA)
    commit(git_repo, "one")
    capsys.readouterr()
    main(["anchor"])
    pin = capsys.readouterr().out.strip()
    git(git_repo, "reset", "-q", "--hard", "HEAD~1")                       # history rewritten: the pinned commit is gone
    DecisionService(git_repo).propose(Decision(title="Other", summary="S", scope=Scope(paths=["src/z"])), actor=ASHA)
    commit(git_repo, "other")
    git(git_repo, "reflog", "expire", "--expire=now", "--all")
    git(git_repo, "gc", "-q", "--prune=now")
    capsys.readouterr()
    code = main(["anchor", "--verify", pin])
    out = capsys.readouterr().out
    assert code == 1 and "does not match" in out and "rewritten" in out


def test_anchor_still_detects_an_edited_event_even_with_the_commit_in_history(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    commit(git_repo, "init")
    DecisionService(git_repo).propose(Decision(title="One", summary="S", scope=Scope(paths=["src/a"])), actor=ASHA)
    commit(git_repo, "one")
    capsys.readouterr()
    main(["anchor"])
    pin = capsys.readouterr().out.strip()
    event = next((git_repo / ".decisions" / "journal").glob("*.json"))
    event.write_text(event.read_text().replace('"note": ""', '"note": "edited"'), encoding="utf-8")
    commit(git_repo, "edit")
    capsys.readouterr()
    assert main(["anchor", "--verify", pin]) == 1
    assert "does not match" in capsys.readouterr().out


def test_anchor_text_with_and_without_a_commit_parses():
    assert anchor.parse(anchor.format_anchor(3, "a" * 64)) == (3, "a" * 64)
    assert anchor.parse(anchor.format_anchor(3, "a" * 64) + "@" + "b" * 40) == (3, "a" * 64)
    assert anchor.pinned_commit(anchor.format_anchor(3, "a" * 64) + "@" + "b" * 40) == "b" * 40
    assert anchor.pinned_commit(anchor.format_anchor(3, "a" * 64)) is None

"""Z4 (H27, H28, H36): doctor inspects the signing settings; a real GnuPG round trip on a stock runner."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from decigraph import review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git, git_bash, git_bash_path, gpg_path
from test_authorship_identity import commit, make_project

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "import-signing-keys.sh"
ASHA = Actor.human("asha@example.com", name="Asha Rao")
needs_gpg = pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg not installed")


def doctor(repo, capsys):
    assert main(["doctor", "--root", str(repo)]) == 0
    return capsys.readouterr().out


# ------------------------------------------------------------------ doctor: settings

def test_doctor_warns_that_trusted_committers_is_only_an_email_without_signing(git_repo, capsys):
    make_project(git_repo, "trusted_committers:\n  - bot@example.com\n")
    out = doctor(git_repo, capsys)
    assert "trusted_committers" in out and "only an e-mail" in out and "require_signed_commits" in out


def test_doctor_does_not_give_that_warning_when_signing_is_required(git_repo, capsys):
    make_project(git_repo, "trusted_committers:\n  - bot@example.com\nrequire_signed_commits: true\n"
                           "signing_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n")
    out = doctor(git_repo, capsys)
    assert "only an e-mail" not in out


def test_doctor_says_when_signing_is_off(git_repo, capsys):
    make_project(git_repo)
    out = doctor(git_repo, capsys)
    assert "require_signed_commits: false" in out


def test_doctor_says_signing_keys_is_missing_when_signing_is_required(git_repo, capsys):
    make_project(git_repo, "require_signed_commits: true\n")
    out = doctor(git_repo, capsys)
    assert "signing_keys is empty" in out


def test_doctor_names_approvers_without_a_signing_key(git_repo, capsys):
    make_project(git_repo, "require_signed_commits: true\napprovers:\n  - asha@example.com\n  - ben@example.com\n"
                           "signing_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n")
    out = doctor(git_repo, capsys)
    assert "ben@example.com" in out and "no signing key" in out
    assert "asha@example.com has no signing key" not in out


def test_doctor_reports_the_signing_data_in_json(git_repo, capsys):
    make_project(git_repo, "require_signed_commits: true\n")
    assert main(["doctor", "--root", str(git_repo), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["signing"]["require_signed_commits"] is True
    assert data["signing"]["head_signature"] == "N"


def test_doctor_explains_an_unsigned_head(git_repo, capsys):
    make_project(git_repo, "require_signed_commits: true\nsigning_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n")
    out = doctor(git_repo, capsys)
    assert "HEAD commit is not signed" in out


# ------------------------------------------------------------------ real GnuPG on a stock runner

def _gpg(home, *args):
    result = subprocess.run(["gpg", "--homedir", gpg_path(home), "--batch", "--yes", "--no-tty",
                             "--pinentry-mode", "loopback", *args], capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=90)
    assert result.returncode == 0, result.stderr
    return result


def _kill_agent(home):
    subprocess.run(["gpgconf", "--homedir", gpg_path(home), "--kill", "all"], capture_output=True, timeout=30)
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture
def gpg_world(git_repo, monkeypatch):
    """Asha's key signs her commit; a second, empty keyring plays the stock CI runner."""
    author_home = Path(tempfile.mkdtemp(prefix="dg-a-", dir="/tmp" if Path("/tmp").is_dir() else None))
    runner_home = Path(tempfile.mkdtemp(prefix="dg-r-", dir="/tmp" if Path("/tmp").is_dir() else None))
    _gpg(author_home, "--passphrase=", "--quick-generate-key", "Asha Rao <asha@example.com>",
         "ed25519", "sign", "never")
    listing = _gpg(author_home, "--list-keys", "--with-colons").stdout
    fingerprint = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:"))
    public = _gpg(author_home, "--armor", "--export", "asha@example.com").stdout
    keys = git_repo / ".decisions" / "keys"
    keys.mkdir(parents=True)
    (keys / "asha.asc").write_text(public, encoding="utf-8")
    git(git_repo, "config", "user.signingkey", fingerprint)
    git(git_repo, "config", "gpg.program", Path(shutil.which("gpg")).as_posix())
    git(git_repo, "config", "gpg.format", "openpgp")       # the machine's global config may say ssh
    monkeypatch.setenv("GNUPGHOME", gpg_path(author_home))
    service, pg = make_project(
        git_repo, f"require_signed_commits: true\nsigning_keys:\n  asha@example.com: [{fingerprint.lower()}]\n")
    service.comment(pg.id, actor=ASHA, text="signed work")
    git(git_repo, "add", "-A")
    git(git_repo, "-c", "commit.gpgsign=true", "commit", "-q", "-S", "-m", "signed")
    monkeypatch.setenv("GNUPGHOME", gpg_path(runner_home))      # from here on: the stock runner
    yield git_repo, fingerprint, runner_home
    _kill_agent(author_home)
    _kill_agent(runner_home)


def codes(report):
    return sorted({(f.code, f.level) for f in report.findings if f.code in ("commit_unsigned", "signer_mismatch")})


def run_script(repo, *args):
    return subprocess.run([git_bash(), git_bash_path(SCRIPT), *args], cwd=repo, capture_output=True, text=True, timeout=90)


@needs_gpg
def test_a_stock_runner_cannot_verify_a_genuinely_signed_commit_until_keys_are_imported(gpg_world, capsys):
    repo, fingerprint, _ = gpg_world
    assert codes(review.review(repo, "main", "HEAD")) == [("commit_unsigned", "error")]   # git says E: no public key
    out = doctor(repo, capsys)
    assert "cannot be checked" in out and "import-signing-keys" in out


@needs_gpg
def test_importing_keys_without_trust_is_still_not_good(gpg_world, capsys):
    repo, fingerprint, home = gpg_world
    _gpg(home, "--import", str(repo / ".decisions" / "keys" / "asha.asc"))
    assert codes(review.review(repo, "main", "HEAD")) == [("commit_unsigned", "error")]   # git says U
    out = doctor(repo, capsys)
    assert "not trusted" in out and "ownertrust" in out


@needs_gpg
def test_the_import_script_makes_a_signed_commit_pass_review(gpg_world, capsys):
    repo, fingerprint, home = gpg_world
    done = run_script(repo, "main", ".decisions/keys")
    assert done.returncode == 0, done.stderr
    assert fingerprint[-16:].lower() in (done.stdout + done.stderr).lower()
    assert codes(review.review(repo, "main", "HEAD")) == []
    assert "HEAD commit has a good signature" in doctor(repo, capsys)


@needs_gpg
def test_the_script_reads_keys_from_the_base_branch_not_the_pull_request(gpg_world):
    repo, fingerprint, home = gpg_world
    mallory = Path(tempfile.mkdtemp(prefix="dg-m-", dir="/tmp" if Path("/tmp").is_dir() else None))
    try:
        _gpg(mallory, "--passphrase=", "--quick-generate-key", "Mallory <m@evil.test>", "ed25519", "sign", "never")
        (repo / ".decisions" / "keys" / "mallory.asc").write_text(
            _gpg(mallory, "--armor", "--export", "m@evil.test").stdout, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "pr adds a key")
        assert run_script(repo, "main", ".decisions/keys").returncode == 0
        listing = _gpg(home, "--list-keys").stdout
        assert "asha@example.com" in listing and "m@evil.test" not in listing
    finally:
        _kill_agent(mallory)


def test_the_script_fails_clearly_without_arguments_or_keys(git_repo):
    make_project(git_repo)
    assert run_script(git_repo).returncode != 0
    done = run_script(git_repo, "main", ".decisions/keys")
    assert done.returncode != 0 and "no public keys" in (done.stdout + done.stderr)


# ------------------------------------------------------------------ the Action input and docs

def test_the_action_has_an_input_that_runs_the_import_script():
    action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    assert "signing-keys-dir" in action["inputs"] and action["inputs"]["signing-keys-dir"]["default"] == ""
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "import-signing-keys.sh" in text and "SIGNING_KEYS_DIR" in text
    assert SCRIPT.exists()


def test_ci_signing_doc_covers_the_recipes():
    text = (ROOT / "docs" / "ci-signing.md").read_text(encoding="utf-8")
    for needle in ("signing-keys-dir", "ownertrust", "signer_mismatch", "merge_group", "noreply", "web-flow",
                   "rebase --exec", "author_aliases", "trusted_committers", "squash"):
        assert needle in text, needle
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/ci-signing.md" in readme and "Signed commits are not tested end to end" not in readme


# ------------------------------------------------------------------ clearer signer_mismatch

def test_signer_mismatch_message_gives_next_steps(git_repo, monkeypatch):
    from decigraph import authorship
    service, pg = make_project(git_repo, "require_signed_commits: true\nsigning_keys:\n"
                                         "  asha@example.com: [AAAA1111AAAA1111]\n")
    service.comment(pg.id, actor=ASHA, text="mine")
    commit(git_repo)
    monkeypatch.setattr(authorship, "_signature_status", lambda root, sha: "G")
    monkeypatch.setattr(authorship, "_signature_identity",
                        lambda root, sha: {"b5690eeebb952194", "github <noreply@github.com>", "noreply@github.com"})
    report = review.review(git_repo, "main", "HEAD")
    message = next(f.message for f in report.findings if f.code == "signer_mismatch")
    assert "rebase --exec" in message and "docs/ci-signing.md" in message
    assert "GitHub" in message and "web" in message

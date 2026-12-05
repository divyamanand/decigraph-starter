"""AC4 (H60): `doctor --strict`, the rollout checklist and the init template ask for explicit `approvers`."""
import json
from pathlib import Path

from decigraph.cli import main
from conftest import git

ROOT = Path(__file__).resolve().parent.parent
READY = ("verify_approvals: true\nrequire_signed_commits: true\napprovers: [asha@example.com]\n"
         "identities:\n  asha@example.com: asha-rao\nsigning_keys:\n  asha@example.com: ABCD1234ABCD1234ABCD1234ABCD1234ABCD1234\n")


def prepare(repo, monkeypatch, config):
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (repo / ".github").mkdir(exist_ok=True)
    (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n/.github/ @org/owners\n", encoding="utf-8")


def strict(capsys, *extra):
    capsys.readouterr()
    code = main(["doctor", "--strict", *extra])
    return code, capsys.readouterr().out


def test_strict_lists_empty_approvers_as_missing(git_repo, monkeypatch, capsys):
    prepare(git_repo, monkeypatch, READY.replace("approvers: [asha@example.com]\n", ""))
    code, out = strict(capsys)
    assert code == 1 and "1 item(s) missing" in out
    assert "approvers is not set" in out and "any e-mail address" in out


def test_strict_json_carries_the_approvers_item(git_repo, monkeypatch, capsys):
    prepare(git_repo, monkeypatch, READY.replace("approvers: [asha@example.com]\n", ""))
    code, out = strict(capsys, "--json")
    assert code == 1 and any("approvers" in item for item in json.loads(out)["strict_failures"])


def test_strict_passes_with_explicit_approvers(git_repo, monkeypatch, capsys):
    prepare(git_repo, monkeypatch, READY)
    code, out = strict(capsys)
    assert code == 0 and "ready" in out


def test_plain_doctor_still_exits_zero_without_approvers(git_repo, monkeypatch, capsys):
    prepare(git_repo, monkeypatch, "")
    capsys.readouterr()
    assert main(["doctor"]) == 0


def test_checklist_requires_explicit_approvers():
    text = (ROOT / "docs" / "rollout-checklist.md").read_text(encoding="utf-8")
    assert "`approvers`" in text and "any e-mail" in text


def test_init_template_tells_why_approvers_matters(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    text = (git_repo / ".decisions" / "config.yaml").read_text(encoding="utf-8")
    assert "# approvers:" in text and "doctor --strict" in text and "any e-mail" in text

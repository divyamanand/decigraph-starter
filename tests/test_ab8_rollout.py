"""AB8 (H55): `decigraph doctor --strict` is a readiness gate; docs/rollout-checklist.md is the one-page rollout list."""
import json
import re
from pathlib import Path

import pytest

from decigraph import DecisionService
from decigraph.cli import main
from conftest import git

ROOT = Path(__file__).resolve().parent.parent
READY = ("verify_approvals: true\nrequire_signed_commits: true\napprovers: [asha@example.com]\n"
         "identities:\n  asha@example.com: asha-rao\nsigning_keys:\n  asha@example.com: ABCD1234ABCD1234ABCD1234ABCD1234ABCD1234\n")


def set_up(repo, monkeypatch, *, config="", codeowners=True, driver=True):
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    if codeowners:
        (repo / ".github").mkdir(exist_ok=True)
        (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n/.github/ @org/owners\n", encoding="utf-8")
    if not driver:
        git(repo, "config", "--unset", "merge.decigraph.driver")


def run(capsys, *args):
    capsys.readouterr()
    code = main(["doctor", *args])
    return code, capsys.readouterr().out


def test_default_doctor_still_exits_zero_when_everything_is_missing(git_repo, monkeypatch, capsys):
    set_up(git_repo, monkeypatch, codeowners=False, driver=False)
    code, out = run(capsys)
    assert code == 0 and "Strict check" not in out


def test_strict_fails_and_lists_every_missing_item(git_repo, monkeypatch, capsys):
    set_up(git_repo, monkeypatch, codeowners=False, driver=False)
    code, out = run(capsys, "--strict")
    assert code == 1
    for needle in ("verify_approvals is off", "require_signed_commits is off", "CODEOWNERS does not cover .decisions/",
                   "merge driver is not installed", "approvers is not set"):
        assert needle in out, out
    assert "5 item(s) missing" in out


def test_strict_json_carries_the_failures(git_repo, monkeypatch, capsys):
    set_up(git_repo, monkeypatch, codeowners=False, driver=False)
    code, out = run(capsys, "--strict", "--json")
    data = json.loads(out)
    assert code == 1 and len(data["strict_failures"]) == 5 and data["strict"] is True


@pytest.mark.parametrize("missing,config,codeowners,driver", [
    ("verify_approvals", READY.replace("verify_approvals: true", "verify_approvals: false"), True, True),
    ("require_signed_commits", READY.replace("require_signed_commits: true", "require_signed_commits: false"), True, True),
    ("CODEOWNERS", READY, False, True),
    ("merge driver", READY, True, False),
])
def test_strict_names_exactly_the_one_missing_item(git_repo, monkeypatch, capsys, missing, config, codeowners, driver):
    set_up(git_repo, monkeypatch, config=config, codeowners=codeowners, driver=driver)
    code, out = run(capsys, "--strict")
    assert code == 1 and "1 item(s) missing" in out and missing in out


def test_strict_passes_when_all_four_are_in_place(git_repo, monkeypatch, capsys):
    set_up(git_repo, monkeypatch, config=READY)
    code, out = run(capsys, "--strict")
    assert code == 0 and "ready" in out


def test_fix_then_strict_installs_the_merge_driver(git_repo, monkeypatch, capsys):
    set_up(git_repo, monkeypatch, config=READY, driver=False)
    assert main(["doctor", "--fix", "--strict"]) == 0


# ------------------------------------------------------------------ the checklist

CHECKLIST = ROOT / "docs" / "rollout-checklist.md"


def test_checklist_exists_is_one_page_and_covers_every_item():
    text = CHECKLIST.read_text(encoding="utf-8")
    assert 20 <= len(text.splitlines()) <= 90, "one page"
    for needle in ("required check", "branch protection", "Code Owner", ".decisions/", ".github/", "verify_approvals",
                   "identities", "require_signed_commits", "signing_keys", "ci-signing.md", "squash", "rebase",
                   "merge queue", "author_aliases", "noreply", "decigraph doctor --fix", "third approver",
                   "triage rota", "doctor --strict", "agent", "own key", "undetected"):
        assert needle in text, needle
    assert re.search(r"must NOT share", text), "agents must not share the user's identity"


def test_readme_and_pm_guide_link_to_the_checklist():
    for relative in ("README.md", "docs/pm-guide.md"):
        assert "rollout-checklist.md" in (ROOT / relative).read_text(encoding="utf-8"), relative


def test_checklist_commands_are_real_and_doctor_help_mentions_strict():
    from decigraph.cli import build_parser
    commands = {name for action in build_parser()._actions if getattr(action, "choices", None) for name in action.choices}
    used = set(re.findall(r"decigraph ([a-z]+)", CHECKLIST.read_text(encoding="utf-8")))
    assert used and used <= commands, sorted(used - commands)
    assert "--strict" in (ROOT / "README.md").read_text(encoding="utf-8")

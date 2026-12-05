"""Policy diagnostics (doctor / validate / review), the fresh-clone strict item, `commit` with an unknown proposer,
GitHub error messages and stuck-proposal reporting."""
import json
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, Scope, codeowners, doctor, review
from decigraph.approvals_check import ApprovalClaim, PlatformInfo, check_approvals
from decigraph.cli import main
from decigraph.platform_github import ApproverReport, PlatformError
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git
from forge import write_event, hash_of
from test_platform_github import Stub, TOKEN, HEAD, review as gh_review, run as gh_run

ASHA = Actor.human("asha@example.com", name="Asha Rao")

LISTED = ("approvers: [asha@example.com, ben@example.com]\n"
          "path_approvers:\n  - path: src/db\n    approvers: [asha@example.com, cara@example.com]\n")


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


# ------------------------------------------------ path_approvers entry not in approvers

def test_doctor_warns_about_a_path_approver_who_is_not_an_approver(git_repo):
    data = doctor.inspect(git_repo, False, DecisionPolicy.parse(LISTED), [])
    hits = [w for w in data["warnings"] if "cara@example.com" in w and "approvers" in w]
    assert hits and "path_approver_not_listed" in hits[0]


def test_validate_warns_about_a_path_approver_who_is_not_an_approver(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    write_config(git_repo, LISTED)
    capsys.readouterr()
    main(["validate", "--json"])
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert any(i["code"] == "path_approver_not_listed" and i["severity"] == "warning" for i in issues)


def test_review_of_the_config_pr_makes_it_an_error(git_repo):
    write_config(git_repo, "approvers: [asha@example.com, ben@example.com]\n")
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, LISTED)
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "path_approver_not_listed"]
    assert found and found[0].level == "error" and found[0].new and "cara@example.com" in found[0].message
    assert report.failed("errors")


# ------------------------------------------------ approver without an identities login

IDLESS = "verify_approvals: true\napprovers: [asha@example.com, ben@example.com]\nidentities:\n  asha@example.com: asha-gh\n"


def test_doctor_validate_and_strict_flag_an_approver_without_a_login(git_repo, monkeypatch, capsys):
    data = doctor.inspect(git_repo, True, DecisionPolicy.parse(IDLESS), [])
    assert any("approver_without_identity" in w and "ben@example.com" in w for w in data["warnings"])
    ready = {**data, "signing": {"require_signed_commits": True}, "merge_driver": "installed", "codeowners": "present",
             "github_dir_owned": True, "approvers_set": True}
    assert any("ben@example.com" in item and "identities" in item for item in doctor.strict_failures(ready))
    monkeypatch.chdir(git_repo)
    assert main(["init"]) in (0, None)
    write_config(git_repo, IDLESS)
    capsys.readouterr()
    main(["validate", "--json"])
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert any(i["code"] == "approver_without_identity" and i["severity"] == "warning" for i in issues)


def test_no_identity_warning_when_verify_approvals_is_off(git_repo):
    policy = DecisionPolicy.parse(IDLESS.replace("verify_approvals: true\n", ""))
    data = doctor.inspect(git_repo, False, policy, [])
    assert not any("approver_without_identity" in w for w in data["warnings"])


# ------------------------------------------------ a policy PR that narrows rules under proposals in flight

WIDE = ("required_approvals: 2\nallow_self_approval: false\n"
        "approvers: [asha@example.com, ben@example.com, cara@example.com]\n"
        "path_approvers:\n  - path: src/db\n    approvers: [asha@example.com, ben@example.com, cara@example.com]\n")
NARROW = WIDE.replace("  - path: src/db\n    approvers: [asha@example.com, ben@example.com, cara@example.com]",
                      "  - path: src/db\n    approvers: [asha@example.com]")


def test_narrowing_path_rules_lists_the_proposals_it_strands(git_repo):
    write_config(git_repo, WIDE)
    service = DecisionService(git_repo)
    stranded = service.propose(Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"])),
                               actor=Actor.human("dan@example.com")).decisions[0]
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, NARROW)
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "policy_narrows_in_flight"]
    assert found and found[0].level == "warning" and found[0].new
    assert stranded.id in found[0].decision_ids and "Cache db rows" in found[0].message


def test_widening_or_unchanged_rules_strand_nothing(git_repo):
    write_config(git_repo, WIDE)
    DecisionService(git_repo).propose(Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"])),
                                      actor=Actor.human("dan@example.com"))
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / "x.txt").write_text("x\n", encoding="utf-8")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code == "policy_narrows_in_flight"]


# ------------------------------------------------ fresh clone and doctor --strict

READY = ("verify_approvals: true\nrequire_signed_commits: true\napprovers: [asha@example.com]\n"
         "identities:\n  asha@example.com: asha-rao\nsigning_keys:\n  asha@example.com: ABCD1234ABCD1234ABCD1234ABCD1234ABCD1234\n")


def test_fresh_clone_strict_names_only_the_per_clone_item_and_fix_clears_it(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    write_config(git_repo, READY)
    (git_repo / ".github").mkdir(exist_ok=True)
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n/.github/ @org/owners\n", encoding="utf-8")
    git(git_repo, "config", "--unset-all", "merge.decigraph.driver")           # what a fresh clone looks like
    capsys.readouterr()
    code = main(["doctor", "--strict", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 1 and len(data["strict_failures"]) == 1
    assert data["strict_per_clone"] == data["strict_failures"]
    assert "decigraph doctor --fix" in data["strict_failures"][0] and "this clone" in data["strict_failures"][0]
    code = main(["doctor", "--strict"])
    assert code == 1 and "once in each clone" in capsys.readouterr().out
    assert main(["doctor", "--fix", "--strict"]) == 0


def test_checklist_says_strict_needs_fix_in_a_fresh_clone():
    text = (Path(__file__).resolve().parent.parent / "docs" / "rollout-checklist.md").read_text(encoding="utf-8")
    assert "doctor --fix" in text and "fresh clone" in text


# ------------------------------------------------ policy-only weakening: the supported route

def test_a_weakening_pr_is_never_passed_by_codeowner_approval_and_says_so(git_repo):
    write_config(git_repo, "required_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n")
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @asha-gh\n", encoding="utf-8")
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, "required_approvals: 1\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n")
    commit(git_repo)
    stub = Stub()
    try:
        stub.pages[1] = (200, [gh_review("asha-gh", "APPROVED")], {})
        result = review.review(git_repo, "main", "HEAD", platform=PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url))
    finally:
        stub.close()
    weak = [f for f in result.findings if f.code == "policy_weakened"]
    assert weak and weak[0].level == "error"
    assert "never passes on approval alone" in weak[0].message and "administrator" in weak[0].message


# ------------------------------------------------ decigraph commit with an unknown proposer

def decision_file(repo, pg):
    return repo / ".decisions" / "decisions" / f"{pg.id}.md"


def test_commit_commits_the_others_and_names_the_unknown_proposer(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = DecisionService(git_repo)
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(git_repo, "start")
    service.comment(pg.id, actor=ASHA, text="asha note")
    write_event(git_repo, pg.id, after_hash=hash_of(decision_file(git_repo, pg)),
                actor=Actor.human("ceo@x.com", name="The CEO"), action="comment")
    before = git(git_repo, "rev-parse", "HEAD")
    capsys.readouterr()
    code = main(["commit", "--dry-run", "--json"])
    dry = json.loads(capsys.readouterr().out)
    assert code == 0 and git(git_repo, "rev-parse", "HEAD") == before and dry["held"]
    code = main(["commit", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and git(git_repo, "rev-parse", "HEAD") != before
    assert [c["author"] for c in data["commits"]] == ["Asha Rao <asha@example.com>"]
    held = data["held"]
    assert [h["person"] for h in held] == ["ceo@x.com"] and held[0]["files"]
    assert "author_aliases" in held[0]["fix"] and "git commit --author" in held[0]["fix"] and "ceo@x.com" in held[0]["fix"]
    assert main(["commit"]) == 1
    assert "ceo@x.com" in capsys.readouterr().err


def test_commit_with_only_unknown_proposers_still_refuses(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = DecisionService(git_repo)
    (git_repo / ".decisions").mkdir(exist_ok=True)
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(git_repo, "start")
    write_event(git_repo, pg.id, after_hash=hash_of(decision_file(git_repo, pg)),
                actor=Actor.human("ceo@x.com", name="The CEO"), action="comment")
    capsys.readouterr()
    assert main(["commit"]) == 1
    assert "ceo@x.com" in capsys.readouterr().err


# ------------------------------------------------ 403 and not-a-CODEOWNER messages

def test_403_says_what_github_answered_and_the_fix():
    stub = Stub()
    try:
        stub.pages[1] = (403, {"message": "Resource not accessible by integration"},
                         {"X-Accepted-GitHub-Permissions": "pull_requests=read"})
        with pytest.raises(PlatformError) as caught:
            gh_run(stub)
    finally:
        stub.close()
    text = str(caught.value)
    assert "HTTP 403" in text and "pull_requests=read" in text and "pull-requests: read" in text
    assert TOKEN not in text


def test_not_a_codeowner_message_names_who_is_and_the_fix():
    policy = DecisionPolicy.parse("identities:\n  asha@example.com: asha-gh\n")
    owners = codeowners.parse("/.decisions/ @bob-gh\n")
    claim = ApprovalClaim(decision_id="d1", title="T", email="asha@example.com")
    out = check_approvals([claim], policy, ApproverReport(approvers=("asha-gh",), head_sha=HEAD), owners)
    message = next(f.message for f in out if f.code == "approver_not_code_owner")
    assert "@bob-gh" in message and "GitHub shows a current approval by asha-gh" in message and "Fix:" in message


# ------------------------------------------------ stuck proposals are shown once, with the retire command

STUCK = ("required_approvals: 2\nallow_self_approval: false\npath_approvers:\n  - path: src/db\n"
         "    approvers: [asha@example.com, ben@example.com]\n")


def test_a_stuck_proposal_is_one_info_line_with_the_retire_command_not_a_new_warning(git_repo):
    write_config(git_repo, STUCK)
    stuck = DecisionService(git_repo).propose(
        Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / "unrelated.txt").write_text("x\n", encoding="utf-8")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    warned = [f for f in report.findings if f.code == "quorum_unreachable" and f.decision_ids and f.level == "warning"]
    assert not warned and not report.failed("warnings")
    notes = [f for f in report.findings if f.code == "stuck_proposal"]
    assert len(notes) == 1 and notes[0].level == "info" and stuck.id in notes[0].decision_ids
    assert f"decigraph reject {stuck.id}" in notes[0].message


def test_a_proposal_that_this_pr_makes_stuck_is_still_a_new_warning_with_the_command(git_repo):
    write_config(git_repo, STUCK)
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    stuck = DecisionService(git_repo).propose(
        Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "quorum_unreachable" and f.decision_ids]
    assert found and found[0].new and f"decigraph reject {stuck.id}" in found[0].message

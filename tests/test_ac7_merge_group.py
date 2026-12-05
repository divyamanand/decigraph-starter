"""AC7 (H63): merge_group + verify_approvals has one defined behaviour: the queue run skips the GitHub approval check
with an explicit `verification_skipped_merge_group` info (the pull_request run already verified approvals); everything
else is still checked. doctor warns about the combinations that leave approvals unverified."""
from pathlib import Path

import pytest
from conftest import git

from decigraph import review
from decigraph.cli import main

ROOT = Path(__file__).resolve().parent.parent
POLICY = ("verify_approvals: true\napprovers: [asha@example.com]\nallow_self_approval: true\n"
          "identities:\n  asha@example.com: asha-gh\n")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def queue(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text(POLICY, encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "gh-readonly-queue")
    commit(git_repo, "queued")
    return git_repo


def codes(report):
    return sorted((f.code, f.level) for f in report.findings if f.code.startswith("verification"))


def test_a_normal_ci_review_without_a_pull_request_is_still_an_error(queue):
    assert codes(review.review(queue, "main", "HEAD")) == [("verification_skipped", "error")]


def test_a_merge_group_review_skips_approvals_with_an_explicit_info(queue):
    report = review.review(queue, "main", "HEAD", merge_group=True)
    assert codes(report) == [("verification_skipped_merge_group", "info")]
    assert not report.failed("tamper") and not report.failed("errors")
    message = next(f.message for f in report.findings if f.code == "verification_skipped_merge_group")
    assert "pull_request" in message and "required" in message


def test_a_merge_group_review_still_catches_a_weakened_policy(queue):
    (queue / ".decisions" / "config.yaml").write_text(POLICY.replace("verify_approvals: true", "verify_approvals: false"),
                                                      encoding="utf-8")
    commit(queue, "weaken")
    report = review.review(queue, "main", "HEAD", merge_group=True)
    assert ("policy_weakened", "error") in [(f.code, f.level) for f in report.findings] and report.failed("tamper")


def test_cli_flag_and_github_event_name_both_select_merge_group(queue, monkeypatch, capsys):
    monkeypatch.chdir(queue)
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "tamper"]) == 1
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "tamper", "--merge-group"]) == 0
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    capsys.readouterr()
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "tamper"]) == 0
    out = capsys.readouterr().out
    assert "Not checked here" in out and "merge-queue" in out


def workflow(repo, on, name="decigraph.yml", body="uses: acme/decigraph@" + "a" * 40):
    folder = repo / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f"on: {on}\njobs:\n  d:\n    timeout-minutes: 5\n    concurrency: x\n    steps:\n      - {body}\n",
                               encoding="utf-8")


def doctor_warnings(repo, monkeypatch, capsys):
    import json
    monkeypatch.chdir(repo)
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    return json.loads(capsys.readouterr().out)["warnings"]


def test_doctor_warns_when_only_the_queue_runs_the_check(queue, monkeypatch, capsys):
    workflow(queue, "[merge_group]")
    warnings = doctor_warnings(queue, monkeypatch, capsys)
    assert any("merge_group" in w and "never verified" in w for w in warnings), warnings


def test_doctor_notes_that_the_queue_run_does_not_verify_approvals(queue, monkeypatch, capsys):
    workflow(queue, "[pull_request, merge_group]")
    warnings = doctor_warnings(queue, monkeypatch, capsys)
    assert any("merge_group" in w and "not re-verified" in w for w in warnings), warnings


def test_doctor_is_quiet_without_a_merge_queue(queue, monkeypatch, capsys):
    workflow(queue, "[pull_request]")
    assert not [w for w in doctor_warnings(queue, monkeypatch, capsys) if "merge_group" in w]


def test_docs_describe_the_same_behaviour():
    for relative in ("README.md", "docs/ci-signing.md", "docs/rollout-checklist.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "verification_skipped_merge_group" in text, relative

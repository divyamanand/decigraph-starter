"""AC7 (H63): a team CODEOWNERS entry can onboard an approver, through the GitHub team API or `codeowner_teams`."""
import json

import pytest
from conftest import git
from test_platform_github import HEAD, TOKEN, Stub, review as gh_review

from decigraph import review
from decigraph.approvals_check import PlatformInfo
from decigraph.cli import main

BASE = ("required_approvals: 1\napprovers: [asha@example.com]\nallow_self_approval: true\n"
        "identities:\n  asha@example.com: asha-gh\n")
TEAM = "codeowner_teams:\n  '@pay/owners': [asha-gh, carla-gh]\n"
OWNERS = "/.decisions/ @pay/owners\n/.github/ @pay/owners\n"
WIDER = BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def found(report):
    return sorted((f.code, f.level) for f in report.findings if f.code.startswith("policy_"))


@pytest.fixture
def stub():
    s = Stub()
    s.routes["/orgs/pay/teams/owners/members"] = (403, {"message": "Resource not accessible"}, {})
    yield s
    s.close()


def start(repo, base_config):
    write_config(repo, base_config)
    (repo / ".github").mkdir()
    (repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")


def platform_review(repo, stub, reviews):
    stub.pages[1] = (200, reviews, {})
    return review.review(repo, "main", "HEAD", platform=PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url))


def test_team_owner_with_codeowner_teams_onboards_an_approver(git_repo, stub):
    start(git_repo, BASE + TEAM)
    write_config(git_repo, WIDER + TEAM)
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("carla-gh", "APPROVED")])
    assert found(report) == [("policy_change_approved", "info")], report.findings


def test_team_owner_resolved_by_the_api_needs_no_codeowner_teams(git_repo, stub):
    start(git_repo, BASE)
    stub.routes["/orgs/pay/teams/owners/members"] = (200, [{"login": "Carla-GH"}], {})
    write_config(git_repo, WIDER)
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("carla-gh", "APPROVED")])
    assert found(report) == [("policy_change_approved", "info")], report.findings


def test_unresolvable_team_still_fails_and_says_how_to_fix_it(git_repo, stub):
    start(git_repo, BASE)
    write_config(git_repo, WIDER)
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("carla-gh", "APPROVED")])
    assert found(report) == [("policy_weakened", "error")]
    message = next(f.message for f in report.findings if f.code == "policy_weakened")
    assert "@pay/owners" in message and "codeowner_teams" in message


def test_an_approval_by_a_non_member_does_not_count(git_repo, stub):
    start(git_repo, BASE + TEAM)
    write_config(git_repo, WIDER + TEAM)
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("mallory-gh", "APPROVED")])
    assert found(report) == [("policy_weakened", "error")]


def test_adding_yourself_to_the_team_in_the_same_pull_request_does_not_count(git_repo, stub):
    start(git_repo, BASE + TEAM)
    write_config(git_repo, WIDER + TEAM.replace("carla-gh]", "carla-gh, mallory-gh]"))
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("mallory-gh", "APPROVED")])
    assert ("policy_weakened", "error") in found(report) and ("policy_change_approved", "info") not in found(report)


def test_widening_a_team_is_onboarding_not_a_free_change(git_repo):
    start(git_repo, BASE + TEAM)
    write_config(git_repo, BASE + TEAM.replace("carla-gh]", "carla-gh, mallory-gh]"))
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert found(report) == [("policy_changed", "warning")]


def test_invalid_team_names_are_a_config_error():
    from decigraph.service.errors import InvalidConfig
    from decigraph.service.policy import DecisionPolicy
    with pytest.raises(InvalidConfig):
        DecisionPolicy.parse("codeowner_teams:\n  pay-owners: [asha-gh]\n")
    with pytest.raises(InvalidConfig):
        DecisionPolicy.parse("codeowner_teams:\n  '@pay/owners': [not a login]\n")
    assert DecisionPolicy.parse(TEAM).codeowner_teams == {"@pay/owners": ["asha-gh", "carla-gh"]}


@pytest.mark.parametrize("listed,expect_error", [(True, False), (False, True)])
def test_decision_approvals_by_a_listed_team_member_count_when_the_api_cannot_read_the_team(git_repo, stub, listed,
                                                                                             expect_error):
    from decigraph import Decision, DecisionService
    from decigraph.service import Actor
    config = ("approvers: [asha@example.com, ben@example.com]\nrequired_approvals: 1\nverify_approvals: true\n"
              "identities:\n  asha@example.com: asha-gh\n  ben@example.com: ben-gh\n"
              + ("codeowner_teams:\n  '@pay/owners': [asha-gh]\n" if listed else ""))
    start(git_repo, config)
    service = DecisionService(git_repo)
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=Actor.human("ben@example.com")).decisions[0]
    service.approve(decision.id, actor=Actor.human("asha@example.com"))
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    bad = [f for f in report.findings if f.code in ("team_unresolved", "approver_not_code_owner",
                                                    "quorum_not_verified", "approval_unverified")]
    assert bool(bad) is expect_error, report.findings


def test_doctor_warns_when_a_team_owner_cannot_be_resolved(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    write_config(git_repo, BASE)
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    warnings = json.loads(capsys.readouterr().out)["warnings"]
    assert any("@pay/owners" in w and "codeowner_teams" in w for w in warnings), warnings


def test_doctor_is_quiet_when_codeowner_teams_lists_the_team(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    write_config(git_repo, BASE + TEAM)
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    assert not any("codeowner_teams" in w for w in json.loads(capsys.readouterr().out)["warnings"])

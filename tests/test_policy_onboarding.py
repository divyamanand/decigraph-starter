"""X6: strengthening the policy is info; adding approvers or identities has a working, owner-approved path."""
import pytest
from decigraph import review
from decigraph.approvals_check import PlatformInfo
from decigraph.service.policy import DecisionPolicy
from conftest import git
from test_platform_github import Stub, TOKEN, HEAD, review as gh_review

BASE = ("required_approvals: 1\napprovers: [asha@example.com]\nallow_self_approval: true\n"
        "identities:\n  asha@example.com: asha-gh\n")
OWNERS = "/.decisions/ @asha-gh\n"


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
    yield s
    s.close()


@pytest.fixture
def onboarding(git_repo):
    write_config(git_repo, BASE)
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo


def platform_review(repo, stub, reviews):
    stub.pages[1] = (200, reviews, {})
    return review.review(repo, "main", "HEAD", platform=PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url))


def test_strengthening_is_info_and_passes_every_tier(onboarding):
    # (A second required approval with a single approver would be a strengthening that nobody can satisfy:
    # that is reported as quorum_unreachable, see test_y4_quorum_unreachable.py.)
    write_config(onboarding, BASE + "required_triage: true\nverify_approvals: true\nrequire_signed_commits: true\nallow_agent_accept: false\n")
    commit(onboarding)
    report = review.review(onboarding, "main", "HEAD")
    assert found(report) == [("policy_strengthened", "info")]
    for tier in ("errors", "conflicts", "warnings", "tamper"):
        assert not report.failed(tier)


def test_adding_an_approver_without_owner_approval_is_still_an_error(onboarding):
    write_config(onboarding, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    commit(onboarding)
    report = review.review(onboarding, "main", "HEAD")
    assert found(report) == [("policy_weakened", "error")]
    assert "CODEOWNER" in next(f.message for f in report.findings if f.code == "policy_weakened")


def test_adding_an_approver_with_a_verified_code_owner_approval_passes(onboarding, stub):
    write_config(onboarding, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    commit(onboarding)
    report = platform_review(onboarding, stub, [gh_review("asha-gh", "APPROVED")])
    assert found(report) == [("policy_change_approved", "info")]
    assert not report.failed("tamper") and not report.failed("warnings")


def test_an_approval_by_someone_who_is_not_a_code_owner_does_not_count(onboarding, stub):
    write_config(onboarding, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    commit(onboarding)
    report = platform_review(onboarding, stub, [gh_review("mallory-gh", "APPROVED")])
    assert found(report) == [("policy_weakened", "error")]


def test_a_stale_owner_approval_does_not_count(onboarding, stub):
    from test_platform_github import OLD
    write_config(onboarding, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    commit(onboarding)
    report = platform_review(onboarding, stub, [gh_review("asha-gh", "APPROVED", commit=OLD)])
    assert found(report) == [("policy_weakened", "error")]


def test_platform_failure_fails_closed(onboarding, stub):
    write_config(onboarding, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    commit(onboarding)
    stub.pages[1] = (500, {}, {})
    report = review.review(onboarding, "main", "HEAD", platform=PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url))
    assert found(report) == [("policy_weakened", "error")]


def test_adding_an_identity_needs_owner_approval_too(onboarding, stub):
    write_config(onboarding, BASE + "  ben@example.com: ben-gh\n")
    commit(onboarding)
    assert found(review.review(onboarding, "main", "HEAD")) == [("policy_changed", "warning")]
    approved = platform_review(onboarding, stub, [gh_review("asha-gh", "APPROVED")])
    assert found(approved) == [("policy_change_approved", "info")]


def test_owner_approval_never_excuses_a_hard_weakening(git_repo, stub):
    write_config(git_repo, BASE + "verify_approvals: true\n")
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, BASE)                                       # verify_approvals turned off
    commit(git_repo)
    report = platform_review(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    assert found(report) == [("policy_weakened", "error")]


def test_the_two_step_recipe_works_end_to_end(git_repo, stub):
    """Step 1 tightens the rules (info). Step 2, on the new base, adds a person with a code owner's approval."""
    write_config(git_repo, BASE)
    (git_repo / ".github").mkdir()
    (git_repo / ".github" / "CODEOWNERS").write_text(OWNERS, encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "step1")
    write_config(git_repo, BASE + "verify_approvals: true\n")
    commit(git_repo, "turn verification on")
    step1 = review.review(git_repo, "main", "HEAD")
    assert found(step1) == [("policy_strengthened", "info")] and not step1.failed("tamper")
    git(git_repo, "checkout", "-q", "main")
    git(git_repo, "merge", "-q", "--ff-only", "step1")
    git(git_repo, "checkout", "-q", "-b", "step2")
    write_config(git_repo, BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]")
                 + "  ben@example.com: ben-gh\nverify_approvals: true\n")
    commit(git_repo, "add ben")
    assert review.review(git_repo, "main", "HEAD").failed("tamper")                 # no owner approval yet
    report = platform_review(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    assert found(report) == [("policy_change_approved", "info")]
    assert not report.failed("tamper")


def test_policy_helpers():
    old = DecisionPolicy.parse(BASE)
    wider = DecisionPolicy.parse(BASE.replace("[asha@example.com]", "[asha@example.com, ben@example.com]"))
    assert old.hard_weakenings(wider) == [] and old.onboarding_changes(wider)
    assert not old.strengthening_only(wider)
    assert old.strengthening_only(DecisionPolicy.parse(BASE + "verify_approvals: true\n"))
    assert not old.strengthening_only(DecisionPolicy.parse(BASE + "trusted_committers: [bot@x.test]\n"))

"""Journal approvals are compared with GitHub's current approvers (test plan ID-01..ID-10)."""
import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.approvals_check import PlatformInfo
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from test_platform_github import Stub, TOKEN, HEAD, OLD, review as gh_review

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
AGENT = Actor.agent("claude-code", on_behalf_of="asha@example.com")

IDENTITIES = ("identities:\n  asha@example.com: asha-gh\n  ben@example.com: ben-gh\n"
              "  cara@example.com: cara-gh\n")


def config(quorum=1, self_approval="true", identities=IDENTITIES, verify="true"):
    return (f"required_approvals: {quorum}\nallow_self_approval: {self_approval}\n"
            f"verify_approvals: {verify}\n{identities}")


def commit(repo, message="change", actor=None):
    """Commit as the person behind ``actor`` (every person's events go in their own commit)."""
    git(repo, "add", "-A")
    who = None
    if actor is not None:
        email = actor.id if actor.kind == "human" else actor.on_behalf_of
        who = (email.split("@")[0], email)
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=who)


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def codes(report):
    return sorted(f.code for f in report.findings if f.level == "error")


@pytest.fixture
def stub():
    s = Stub()
    yield s
    s.close()


def start(repo, text):
    write_config(repo, text)
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")


def propose(repo, proposer=CARA):
    return DecisionService(repo).propose(
        Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=proposer).decisions[0]


def check(repo, stub, reviews=None, **kwargs):
    if reviews is not None:
        stub.pages[1] = (200, reviews, {})
    info = PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url)
    return review.review(repo, "main", "HEAD", platform=info, **kwargs)


def accepted_by(repo, *actors, proposer=CARA):
    d = propose(repo, proposer)
    commit(repo, "propose", proposer)
    service = DecisionService(repo)
    for actor in actors:
        service.approve(d.id, actor=actor)
        commit(repo, "approve", actor)
    return d


def land_on_main(repo, owners_text, location="CODEOWNERS"):
    """Add a CODEOWNERS file to main, then branch again."""
    git(repo, "checkout", "-q", "main")
    path = repo / location
    path.parent.mkdir(exist_ok=True)
    path.write_text(owners_text, encoding="utf-8")
    commit(repo, "owners")
    git(repo, "checkout", "-q", "-b", "feature2")


def test_id01_matching_approval_passes(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    assert codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])) == []


def test_id02_no_github_approval_is_unverified(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    report = check(git_repo, stub, [])
    assert "approval_unverified" in codes(report)
    assert "asha@example.com" in " ".join(f.message for f in report.findings)
    assert report.failed("errors")


def test_id03_approval_by_someone_else_does_not_count(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    assert "approval_unverified" in codes(check(git_repo, stub, [gh_review("ben-gh", "APPROVED")]))


def test_id04_stale_approval_does_not_count(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    report = check(git_repo, stub, [gh_review("asha-gh", "APPROVED", commit=OLD)])
    errors = [f for f in report.findings if f.code == "approval_unverified"]
    assert errors and "stale" in errors[0].message


def test_id05_quorum_two_with_one_github_approver(git_repo, stub):
    start(git_repo, config(quorum=2))
    accepted_by(git_repo, ASHA, BEN)
    report = check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    assert codes(report) == ["approval_unverified", "quorum_not_verified"]
    assert "ben@example.com" in " ".join(f.message for f in report.findings)


def test_quorum_two_with_both_verified_passes(git_repo, stub):
    start(git_repo, config(quorum=2))
    accepted_by(git_repo, ASHA, BEN)
    assert codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED", rid=1),
                                        gh_review("ben-gh", "APPROVED", rid=2)])) == []


def test_id06_approver_not_a_code_owner(git_repo, stub):
    start(git_repo, config())
    land_on_main(git_repo, "/.decisions/ @ben-gh\n")
    accepted_by(git_repo, ASHA)
    assert "approver_not_code_owner" in codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


def test_code_owner_approver_passes(git_repo, stub):
    start(git_repo, config())
    land_on_main(git_repo, "/.decisions/ @ASHA-gh\n", ".github/CODEOWNERS")
    accepted_by(git_repo, ASHA)
    assert codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])) == []


def test_team_only_owner_cannot_be_verified_and_fails_closed(git_repo, stub):
    start(git_repo, config())
    land_on_main(git_repo, "/.decisions/ @acme/reviewers\n")
    accepted_by(git_repo, ASHA)
    assert "approver_not_code_owner" in codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


def test_codeowners_is_read_from_the_base_not_the_branch(git_repo, stub):
    start(git_repo, config())
    (git_repo / "CODEOWNERS").write_text("/.decisions/ @ben-gh\n", encoding="utf-8")   # only the branch has it
    accepted_by(git_repo, ASHA)
    assert codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])) == []


def test_id07_self_approval_is_an_error_even_if_github_approves(git_repo, stub):
    start(git_repo, config(self_approval="false"))
    write_config(git_repo, config(self_approval="true"))      # forge: relax while acting
    accepted_by(git_repo, ASHA, proposer=ASHA)
    write_config(git_repo, config(self_approval="false"))
    commit(git_repo, "restore")
    assert "self_approval" in codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


def test_agent_proposal_for_the_same_person_counts_as_self_approval(git_repo, stub):
    start(git_repo, config(self_approval="false"))
    write_config(git_repo, config(self_approval="true"))
    accepted_by(git_repo, ASHA, proposer=AGENT)
    write_config(git_repo, config(self_approval="false"))
    commit(git_repo, "restore")
    assert "self_approval" in codes(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


def test_id08_pagination_finds_an_approval_on_page_two(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    stub.pages[1] = (200, [gh_review("zed", "COMMENTED", rid=i) for i in range(1, 4)],
                     {"Link": '<{base}/repos/o/r/pulls/7/reviews?per_page=100&page=2>; rel="next"'})
    stub.pages[2] = (200, [gh_review("asha-gh", "APPROVED", rid=9)], {})
    assert codes(check(git_repo, stub)) == []


@pytest.mark.parametrize("status,headers", [
    (403, {}), (404, {}), (401, {}), (500, {}),
    (429, {"Retry-After": "30"}), (403, {"x-ratelimit-remaining": "0"}),
])
def test_id09_platform_failure_fails_closed(git_repo, stub, status, headers):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    stub.pages[1] = (status, {"message": "nope"}, headers)
    report = check(git_repo, stub)
    assert codes(report) == ["platform_unavailable"]
    assert TOKEN not in " ".join(f.message for f in report.findings)
    assert report.failed("errors")


def test_id10_unmapped_email_is_an_error(git_repo, stub):
    start(git_repo, config(identities="identities:\n  ben@example.com: ben-gh\n"))
    accepted_by(git_repo, ASHA)
    report = check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    assert "identity_unmapped" in codes(report)
    assert "asha@example.com" in " ".join(f.message for f in report.findings)


def test_without_verify_approvals_review_is_unchanged(git_repo, stub):
    start(git_repo, config(verify="false"))
    accepted_by(git_repo, ASHA)
    stub.pages[1] = (500, {}, {})
    assert codes(check(git_repo, stub)) == []
    assert stub.requests == []                       # GitHub is not even asked


def test_verify_approvals_is_read_from_the_base_config(git_repo, stub):
    start(git_repo, config())
    write_config(git_repo, config(verify="false"))   # the branch turns it off
    accepted_by(git_repo, ASHA)
    found = codes(check(git_repo, stub, []))
    assert "policy_weakened" in found and "approval_unverified" in found


def test_approvals_already_on_the_base_are_not_rechecked(git_repo, stub):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    git(git_repo, "checkout", "-q", "main")
    git(git_repo, "merge", "-q", "--ff-only", "feature")
    git(git_repo, "checkout", "-q", "-b", "feature2")
    (git_repo / "x.txt").write_text("x", encoding="utf-8")
    commit(git_repo, "unrelated")
    assert codes(check(git_repo, stub, [])) == []


def test_cli_reads_token_from_env_and_never_prints_it(git_repo, stub, monkeypatch, capsys):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    stub.pages[1] = (200, [], {})
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.chdir(git_repo)
    rc = main(["review", "--base", "main", "--head", "HEAD", "--github-repo", "o/r", "--pr", "7",
               "--github-head-sha", HEAD, "--github-api-url", stub.url, "--format", "json"])
    out = capsys.readouterr()
    assert rc == 1 and TOKEN not in out.out + out.err
    assert "approval_unverified" in out.out
    assert stub.requests[0][1] == f"Bearer {TOKEN}"


def test_cli_without_token_fails_closed(git_repo, stub, monkeypatch, capsys):
    start(git_repo, config())
    accepted_by(git_repo, ASHA)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.chdir(git_repo)
    rc = main(["review", "--base", "main", "--head", "HEAD", "--github-repo", "o/r", "--pr", "7",
               "--github-head-sha", HEAD, "--github-api-url", stub.url, "--format", "json"])
    assert rc == 1 and "platform_unavailable" in capsys.readouterr().out


def test_cli_repo_without_pr_is_a_usage_error(git_repo, monkeypatch, capsys):
    start(git_repo, config())
    monkeypatch.chdir(git_repo)
    assert main(["review", "--base", "main", "--github-repo", "o/r"]) == 1
    assert "--pr" in capsys.readouterr().err


def test_self_approval_is_reported_once_keeping_the_specific_finding():
    from decigraph.approvals_check import dedupe_self_approval
    from decigraph.review import Finding
    findings = [
        Finding("policy_violation", "error", "'T': Asha Rao approved their own proposal (rules ...)", ("dec_1",)),
        Finding("policy_violation", "error", "'T': accepted with 0 of 2 approvals the project requires", ("dec_1",)),
        Finding("self_approval", "error", "'T': asha@example.com approved their own proposal", ("dec_1",)),
        Finding("policy_violation", "error", "'U': Ben approved their own proposal (rules ...)", ("dec_2",)),
    ]
    kept = [(f.code, f.decision_ids) for f in dedupe_self_approval(findings)]
    assert kept == [("policy_violation", ("dec_1",)), ("self_approval", ("dec_1",)), ("policy_violation", ("dec_2",))]
    assert "own proposal" not in dedupe_self_approval(findings)[0].message


def test_review_reports_one_self_approval_not_two(git_repo, stub):
    start(git_repo, config(self_approval="false"))
    write_config(git_repo, config(self_approval="true"))      # forge: relax while acting
    accepted_by(git_repo, ASHA, proposer=ASHA)
    write_config(git_repo, config(self_approval="false"))
    commit(git_repo, "restore")
    report = check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    own = [f for f in report.findings if f.code == "self_approval"
           or (f.code == "policy_violation" and "own proposal" in f.message)]
    assert [f.code for f in own] == ["self_approval"]

"""X18 replay in review, X18b, X9 verification_skipped, X9b teams, X10b warnings, X3 deletion."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.approvals_check import PlatformInfo
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import PolicyViolation
from conftest import git
from test_platform_github import Stub, TOKEN, HEAD, review as gh_review

BILL = Actor.human("bill@example.com")
ORD = Actor.human("ord@example.com")
LEAD = Actor.human("lead@example.com")
OTHER = Actor.human("other@example.com")
PROPOSER = Actor.human("prop@example.com")

RULES = """path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com, lead@example.com]
  - path: services/orders/**
    approvers: [ord@example.com, lead@example.com]
component_paths:
  billing: [services/billing]
lead_approvers: [lead@example.com]
"""


def commit(repo, message="change", who=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=(who.split("@")[0], who) if who else None)


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def errors(report):
    return [f.code for f in report.findings if f.level == "error"]


def propose(service, title, *paths, components=()):
    return service.propose(
        Decision(title=title, summary="S", scope=Scope(paths=list(paths), components=list(components))),
        actor=PROPOSER).decisions[0]


@pytest.fixture
def base(git_repo):
    """main: path rules in force, an accepted orders decision, a proposed billing and a proposed orders decision."""
    write_config(git_repo, "")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    orders = propose(service, "Orders use sagas", "services/orders/api")
    service.accept(orders.id, actor=LEAD)
    billing = propose(service, "Billing uses cents", "services/billing/api")
    other = propose(service, "Orders queue", "services/orders/q")
    write_config(git_repo, RULES)
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, orders, billing, other


def forge(repo, act):
    """Strip the rules, act as a non-owner through the service, restore the rules byte for byte."""
    write_config(repo, "")
    act(DecisionService(repo))
    write_config(repo, RULES)
    commit(repo, "forged")


def violations(report):
    return [f for f in report.findings if f.code == "policy_violation" and "path_approvers" in f.message]


def test_baseline_honest_actions_pass(base):
    repo, orders, billing, _ = base
    write_config(repo, "")
    DecisionService(repo).accept(billing.id, actor=BILL)
    write_config(repo, RULES)
    commit(repo)
    assert "policy_violation" not in errors(review.review(repo, "main", "HEAD"))


@pytest.mark.parametrize("action", ["accept", "approve", "reject", "deprecate", "supersede"])
def test_review_replays_each_deciding_event_against_base_path_approvers(base, action):
    repo, orders, billing, other = base

    def act(s):
        if action == "accept":
            s.accept(other.id, actor=BILL)                    # bill owns billing, not orders
        elif action == "approve":
            s.approve(other.id, actor=BILL)
        elif action == "reject":
            s.reject(other.id, actor=BILL, reason="r")
        elif action == "deprecate":
            s.deprecate(orders.id, actor=BILL, reason="r")
        else:
            s.supersede(orders.id, Decision(title="Orders use cron", summary="S",
                                            scope=Scope(paths=["services/orders/api"])), actor=BILL)

    forge(repo, act)
    report = review.review(repo, "main", "HEAD")
    assert violations(report) and report.failed("errors")


def test_confirm_is_replayed(base):
    repo, orders, billing, other = base
    write_config(repo, "")
    s = DecisionService(repo)
    s.accept(other.id, actor=Actor.agent("bot", on_behalf_of="ord@example.com"))
    write_config(repo, RULES)
    commit(repo, "agent accepted properly")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "feature")
    git(repo, "checkout", "-q", "-b", "f2")
    forge(repo, lambda svc: svc.confirm(other.id, actor=BILL))
    assert violations(review.review(repo, "main", "HEAD"))


@pytest.mark.parametrize("scope_path", ["services//orders/./x", "services/./orders//x", "services/*/x",
                                        "./services/orders/x"])
def test_unnormalised_or_glob_scope_cannot_dodge_the_rules(base, scope_path):
    repo, *_ = base

    def act(s):
        d = propose(s, "Sneaky", scope_path)
        s.accept(d.id, actor=BILL)

    forge(repo, act)
    assert violations(review.review(repo, "main", "HEAD"))


def test_component_only_scope_is_governed_in_review(base):
    repo, *_ = base

    def act(s):
        d = propose(s, "Billing component rule", components=["billing"])
        s.accept(d.id, actor=ORD)                              # orders owner on a billing-mapped component

    forge(repo, act)
    assert violations(review.review(repo, "main", "HEAD"))


def test_unmapped_component_needs_a_lead_in_review(base):
    repo, *_ = base

    def act(s):
        d = propose(s, "Mystery component rule", components=["mystery"])
        s.accept(d.id, actor=BILL)

    forge(repo, act)
    assert violations(review.review(repo, "main", "HEAD"))


def test_amend_rescope_of_an_accepted_decision_is_replayed(base):
    repo, orders, *_ = base
    forge(repo, lambda s: s.amend(orders.id, actor=BILL, scope=Scope(paths=["services/billing/api"])))
    assert violations(review.review(repo, "main", "HEAD"))


def test_honest_rescope_by_an_owner_passes(base):
    repo, orders, *_ = base
    write_config(repo, "")
    DecisionService(repo).amend(orders.id, actor=ORD, scope=Scope(paths=["services/orders/api", "services/orders/x"]))
    write_config(repo, RULES)
    commit(repo)
    assert "policy_violation" not in errors(review.review(repo, "main", "HEAD"))


def test_service_enforces_rescope_of_an_accepted_decision(base):
    repo, orders, *_ = base
    with pytest.raises(PolicyViolation):
        DecisionService(repo).amend(orders.id, actor=BILL, scope=Scope(paths=["services/billing/api"]))
    out = DecisionService(repo).amend(orders.id, actor=LEAD,
                                      scope=Scope(paths=["services/orders/api", "services/orders/x"]))
    assert out.decisions[0].scope.paths[-1] == "services/orders/x"


def test_service_enforces_component_only_scope(base):
    repo, *_ = base
    s = DecisionService(repo)
    d = propose(s, "Billing component", components=["billing"])
    with pytest.raises(PolicyViolation):
        s.accept(d.id, actor=ORD)
    assert s.accept(d.id, actor=BILL).decisions[0].status == "accepted"


# ---------------------------------------------------------------- X10b in review / validate / doctor

def start_plain(repo, config):
    write_config(repo, config)
    DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    commit(repo, "start")
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / "x").write_text("x")
    commit(repo)


def test_review_warns_about_empty_approvers_with_two_approvals(git_repo):
    start_plain(git_repo, "required_approvals: 2\n")
    found = [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "approvers_empty"]
    assert found and found[0].level == "warning"


def test_review_does_not_warn_with_a_list(git_repo):
    start_plain(git_repo, "required_approvals: 2\napprovers: [a@x.io, b@x.io]\n")
    assert not [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "approvers_empty"]


def test_validate_and_doctor_warn_about_empty_approvers(git_repo, monkeypatch, capsys):
    write_config(git_repo, "required_approvals: 2\n")
    DecisionService(git_repo)
    monkeypatch.chdir(git_repo)
    main(["validate", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert any(i.get("code") == "approvers_empty" for i in out["issues"])
    main(["doctor", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert any("approvers" in w for w in data["warnings"])


# ---------------------------------------------------------------- X9

IDENT = "identities:\n  asha@example.com: asha-gh\n  ben@example.com: ben-gh\n"


def verified_repo(repo, extra=""):
    write_config(repo, f"verify_approvals: true\n{IDENT}{extra}")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    commit(repo, "start")
    git(repo, "checkout", "-q", "-b", "feature")


def test_verify_approvals_without_platform_info_is_an_error(git_repo):
    verified_repo(git_repo)
    (git_repo / "x").write_text("x")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    skipped = [f for f in report.findings if f.code == "verification_skipped"]
    assert skipped and skipped[0].level == "error" and report.failed("errors")


def test_verify_approvals_off_does_not_complain_about_missing_platform(git_repo):
    start_plain(git_repo, "")
    assert "verification_skipped" not in [f.code for f in review.review(git_repo, "main", "HEAD").findings]


def test_cli_review_reports_verification_skipped(git_repo, monkeypatch, capsys):
    verified_repo(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    rc = main(["review", "--base", "main", "--head", "HEAD", "--format", "json"])
    assert rc == 1 and "verification_skipped" in capsys.readouterr().out


def test_missing_token_message_names_the_token(git_repo, monkeypatch, capsys):
    verified_repo(git_repo)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.chdir(git_repo)
    rc = main(["review", "--base", "main", "--head", "HEAD", "--github-repo", "o/r", "--pr", "7",
               "--github-head-sha", HEAD, "--format", "json"])
    out = capsys.readouterr().out
    assert rc == 1 and "GITHUB_TOKEN" in out and "platform_unavailable" in out


# ---------------------------------------------------------------- X9b / X18b

@pytest.fixture
def stub():
    s = Stub()
    yield s
    s.close()


def land_codeowners(repo, text):
    git(repo, "checkout", "-q", "main")
    (repo / "CODEOWNERS").write_text(text, encoding="utf-8")
    commit(repo, "owners")
    git(repo, "checkout", "-q", "-b", "feature2")


def approve_on_branch(repo, scope="src/db"):
    s = DecisionService(repo)
    d = s.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=[scope])),
                  actor=Actor.human("cara@example.com")).decisions[0]
    commit(repo, "propose", "cara@example.com")
    s.approve(d.id, actor=Actor.human("asha@example.com"))
    commit(repo, "approve", "asha@example.com")
    return d


def check(repo, stub, reviews):
    stub.pages[1] = (200, reviews, {})
    return review.review(repo, "main", "HEAD", platform=PlatformInfo("o/r", 7, TOKEN, HEAD, api_url=stub.url))


def test_team_owner_is_resolved_through_the_teams_api(git_repo, stub):
    verified_repo(git_repo)
    land_codeowners(git_repo, "/.decisions/ @acme/reviewers\n")
    approve_on_branch(git_repo)
    stub.routes["/orgs/acme/teams/reviewers/members"] = (200, [{"login": "Asha-GH"}, {"login": "other"}], {})
    report = check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])
    assert errors(report) == []
    assert any(p.startswith("/orgs/acme/teams/reviewers/members") for p, _ in stub.requests)


def test_team_member_lookup_failure_fails_closed(git_repo, stub):
    verified_repo(git_repo)
    land_codeowners(git_repo, "/.decisions/ @acme/reviewers\n")
    approve_on_branch(git_repo)
    stub.routes["/orgs/acme/teams/reviewers/members"] = (404, {}, {})
    found = errors(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))
    assert "team_unresolved" in found and "approver_not_code_owner" in found


def test_team_without_membership_is_not_an_owner(git_repo, stub):
    verified_repo(git_repo)
    land_codeowners(git_repo, "/.decisions/ @acme/reviewers\n")
    approve_on_branch(git_repo)
    stub.routes["/orgs/acme/teams/reviewers/members"] = (200, [{"login": "someone-else"}], {})
    assert "approver_not_code_owner" in errors(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


PA = "path_approvers:\n  - path: src/db/**\n    approvers: [asha@example.com]\n"


def test_path_approver_who_approved_the_pr_replaces_directory_codeowners(git_repo, stub):
    verified_repo(git_repo, PA)
    land_codeowners(git_repo, "/.decisions/ @ben-gh\n")        # asha is NOT a .decisions owner
    approve_on_branch(git_repo)
    assert errors(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")])) == []


def test_path_approver_still_needs_the_github_approval(git_repo, stub):
    verified_repo(git_repo, PA)
    land_codeowners(git_repo, "/.decisions/ @ben-gh\n")
    approve_on_branch(git_repo)
    assert "approval_unverified" in errors(check(git_repo, stub, []))


def test_decisions_outside_path_rules_still_need_the_directory_owner(git_repo, stub):
    verified_repo(git_repo, PA)
    land_codeowners(git_repo, "/.decisions/ @ben-gh\n")
    approve_on_branch(git_repo, scope="docs")                  # not under the rule
    assert "approver_not_code_owner" in errors(check(git_repo, stub, [gh_review("asha-gh", "APPROVED")]))


# ---------------------------------------------------------------- X3

def test_deleting_the_decisions_folder_is_an_error(git_repo, monkeypatch):
    write_config(git_repo, "")
    s = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    d = propose(s, "Keep me", "src")
    s.accept(d.id, actor=OTHER)
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    git(git_repo, "rm", "-r", "-q", ".decisions")
    commit(git_repo, "delete")
    report = review.review(git_repo, "main", "HEAD")
    assert "decisions_removed" in errors(report) and report.failed("tamper")
    monkeypatch.chdir(git_repo)
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "tamper"]) == 1


# ---------------------------------------------------------------- H14: local preflight

def test_local_review_reports_skipped_verification_as_info(git_repo, monkeypatch, capsys):
    verified_repo(git_repo)
    (git_repo / "x").write_text("x")
    commit(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    for extra in (["--local"], []):                      # explicit, and implied off CI
        rc = main(["review", "--base", "main", "--head", "HEAD", "--format", "json", *extra])
        out = capsys.readouterr().out
        assert rc == 0 and "verification_skipped_local" in out and '"code": "verification_skipped"' not in out
    report = review.review(git_repo, "main", "HEAD", local=True)
    assert [(f.code, f.level) for f in report.findings if f.code.startswith("verification_")] == \
        [("verification_skipped_local", "info")]
    assert not report.failed("tamper")


def test_ci_never_downgrades_the_skip(git_repo, monkeypatch, capsys):
    verified_repo(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json", "--local"]) == 1
    assert '"code": "verification_skipped"' in capsys.readouterr().out

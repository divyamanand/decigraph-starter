"""Wave 14 B5: deprecate/reject --query shows what it matched and needs --yes/--dry-run beyond 3."""
import json

import pytest

from decigraph import DecisionService
from decigraph.cli import main
from decigraph.schema import DecisionQuery

ASHA = "human:asha@example.com"
CARA = "human:cara@example.com"


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    assert main(["init"]) in (0, None)
    return git_repo


def cli(monkeypatch, capsys, who, *args):
    monkeypatch.setenv("DECIGRAPH_ACTOR", who)
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def make(monkeypatch, capsys, titles, accept=True):
    for index, title in enumerate(titles):
        code, out, err = cli(monkeypatch, capsys, ASHA, "propose", "--title", title, "--summary", f"{title}.",
                             "--path", f"ops/refunds/r{index}.md")
        assert code == 0, err


REFUNDS = ["Refunds under 50 EUR are approved automatically", "Refunds over 200 EUR need manager approval",
           "Refunds are paid to the original payment method", "Damaged item refunds do not require return",
           "Refunds for digital goods are not given"]


def setup_refunds(repo, monkeypatch, capsys, accept):
    make(monkeypatch, capsys, REFUNDS)
    if accept:
        ids = [d.id for d in DecisionService(repo).list(DecisionQuery(limit=1000))]
        assert cli(monkeypatch, capsys, CARA, "accept", *ids)[0] == 0


def statuses(repo):
    return {d.title: d.status for d in DecisionService(repo).list(DecisionQuery(limit=1000))}


@pytest.mark.parametrize("verb", ["deprecate", "reject"])
def test_query_over_three_matches_needs_yes_and_names_the_matches(repo, monkeypatch, capsys, verb):
    setup_refunds(repo, monkeypatch, capsys, accept=(verb == "deprecate"))
    code, out, err = cli(monkeypatch, capsys, CARA, verb, "--query", "Refunds", "--reason", "retired")
    assert code != 0
    text = out + err
    for title in REFUNDS:
        assert title in text
    assert f"decigraph {verb} --query" in text and "--yes" in text and "--dry-run" in text
    assert set(statuses(repo).values()) == {"accepted" if verb == "deprecate" else "proposed"}


def test_dry_run_lists_and_writes_nothing(repo, monkeypatch, capsys):
    setup_refunds(repo, monkeypatch, capsys, accept=True)
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--query", "Refunds", "--reason", "x", "--dry-run")
    assert code == 0, err
    assert all(title in out for title in REFUNDS) and "Would deprecate 5" in out
    assert set(statuses(repo).values()) == {"accepted"}


def test_yes_goes_ahead_and_prints_titles(repo, monkeypatch, capsys):
    setup_refunds(repo, monkeypatch, capsys, accept=True)
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--query", "Refunds", "--reason", "x", "--yes")
    assert code == 0, err
    assert set(statuses(repo).values()) == {"deprecated"}
    assert all(title in out for title in REFUNDS)


def test_three_or_fewer_matches_still_go_through_and_list_titles(repo, monkeypatch, capsys):
    setup_refunds(repo, monkeypatch, capsys, accept=True)
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--query", "digital goods", "--reason", "x")
    assert code == 0, err
    assert "Refunds for digital goods are not given" in out
    assert list(statuses(repo).values()).count("deprecated") == 1


# ------------------------------------------------------------------ show / status for a demoted decision

def test_show_and_status_say_how_many_more_approvals_a_demoted_decision_needs(repo, monkeypatch, capsys):
    cli(monkeypatch, capsys, ASHA, "propose", "--title", "Orders ship within 3 business days",
        "--summary", "Standard delivery takes 3 business days.", "--path", "ops/sla")
    did = [d.id for d in DecisionService(repo).list(DecisionQuery(limit=10))][0]
    assert cli(monkeypatch, capsys, CARA, "accept", did)[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "correct", did, "--summary",
                         "Standard delivery takes 5 business days.", "--reason", "fix")
    assert DecisionService(repo).get(did).status == "proposed", (out, err)
    code, out, err = cli(monkeypatch, capsys, ASHA, "show", did)
    assert "approvals: 1 of 2" in out and "needs 1 more" in out
    code, out, err = cli(monkeypatch, capsys, ASHA, "status")
    assert "1 of 2 approvals" in out


# ------------------------------------------------------------------ a sponsor's triage waiver says why it is ignored

def test_sponsor_waiver_says_the_agent_proposed_on_their_behalf(repo):
    from decigraph import Decision, Scope
    from decigraph.service import Actor
    (repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    service = DecisionService(repo)
    helper = Actor.agent("helper", on_behalf_of="dave@example.com")
    dave = Actor.human("dave@example.com", name="Dave")
    pair = []
    for title, summary in (("EU tenants stored in eu-west-1", "EU tenant data lives in eu-west-1."),
                           ("US tenants stored in us-east-1", "US tenant data lives in us-east-1.")):
        made = service.propose(Decision(title=title, summary=summary, scope=Scope(paths=["backend/regions.py"])),
                               actor=helper).decisions[0]
        service.accept(made.id, actor=Actor.human("cara@example.com"))
        pair.append(made)
    warned = service.link(pair[0].id, "related_to", pair[1].id, actor=dave, note="independent: other tenants").warnings
    assert [w.code for w in warned] == ["waiver_not_counted"]
    assert "on whose behalf agent:helper proposed" in warned[0].message and "sponsor" in warned[0].message


def test_review_says_why_an_existing_waiver_is_ignored(repo):
    from conftest import git
    from decigraph import Decision, Scope, review
    from decigraph.service import Actor
    (repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "branch", "-M", "main")
    git(repo, "checkout", "-q", "-b", "feature")
    service = DecisionService(repo)
    helper = Actor.agent("helper", on_behalf_of="dave@example.com")
    dave = Actor.human("dave@example.com", name="Dave")
    pair = []
    for title, summary in (("EU tenants stored in eu-west-1", "EU tenant data lives in eu-west-1."),
                           ("US tenants stored in us-east-1", "US tenant data lives in us-east-1.")):
        made = service.propose(Decision(title=title, summary=summary, scope=Scope(paths=["backend/regions.py"])),
                               actor=helper).decisions[0]
        service.accept(made.id, actor=Actor.human("cara@example.com"))
        pair.append(made)
    service.link(pair[0].id, "related_to", pair[1].id, actor=dave, note="independent: other tenants")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feature")
    report = review.review(repo, "main", "HEAD")
    triage = [f for f in report.findings if f.code == "triage_required"]
    assert triage, [f.code for f in report.findings]
    assert "already linked" in triage[0].message and "does NOT count" in triage[0].message
    assert "sponsor" in triage[0].message


# ------------------------------------------------------------------ legacy Deprecated / Superseded imports

def test_legacy_deprecated_and_superseded_imports_can_be_retired_as_deprecated(repo, monkeypatch, capsys):
    batch = repo / "legacy.json"
    batch.write_text(json.dumps([
        {"id": "ADR-0001", "title": "Use CVS for source control", "summary": "S.", "status": "Deprecated"},
        {"id": "ADR-0002", "title": "Use SVN for source control", "summary": "S.", "status": "Superseded"},
        {"id": "ADR-0003", "title": "Use Git for source control", "summary": "S.", "status": "Accepted"}]), encoding="utf-8")
    assert cli(monkeypatch, capsys, CARA, "import", str(batch))[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--tag", "legacy-status:deprecated",
                         "--reason", "legacy status: deprecated", "--json")
    assert code == 0, (out, err)
    assert json.loads(out)["done"] == 1
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--tag", "legacy-status:superseded",
                         "--reason", "legacy status: superseded by ADR-0003", "--json")
    assert code == 0, (out, err)
    assert json.loads(out)["done"] == 1
    found = statuses(repo)
    assert found["Use CVS for source control"] == "deprecated" and found["Use SVN for source control"] == "deprecated"
    assert found["Use Git for source control"] == "proposed"          # nothing was accepted by the import
    # an agent still cannot retire them: the human gate is unchanged
    code, out, err = cli(monkeypatch, capsys, "agent:bot", "deprecate", "--tag", "legacy-status:accepted", "--reason", "x")
    assert code != 0
    assert statuses(repo)["Use Git for source control"] == "proposed"


# ------------------------------------------------------------------ the team-lookup 403 blames the right thing

def test_team_lookup_403_does_not_blame_the_pull_request_permission():
    from test_platform_github import Stub
    from decigraph.platform_github import PlatformError, fetch_approvers, fetch_team_members
    stub = Stub()
    try:
        stub.routes["/orgs/pay/teams/owners/members"] = (403, {"message": "Resource not accessible"}, {})
        stub.routes["/repos/o/r/pulls/7/reviews"] = (403, {"message": "Resource not accessible"}, {})
        with pytest.raises(PlatformError) as team:
            fetch_team_members("pay", "owners", "tok", api_url=stub.url)
        with pytest.raises(PlatformError) as pull:
            fetch_approvers("o/r", 7, "tok", "a" * 40, api_url=stub.url)
    finally:
        stub.close()
    assert "read this pull request" not in str(team.value)
    assert "members of the team" in str(team.value) and "codeowner_teams" in str(team.value)
    assert "read this pull request" in str(pull.value)


# ------------------------------------------------------------------ doctor --strict and placeholder signing keys

READY = ("verify_approvals: true\nrequire_signed_commits: true\napprovers: [asha@example.com]\n"
         "identities:\n  asha@example.com: asha-rao\nsigning_keys:\n  asha@example.com: '{key}'\n")


def doctor_strict(repo, monkeypatch, capsys, key):
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    (repo / ".decisions" / "config.yaml").write_text(READY.format(key=key), encoding="utf-8")
    (repo / ".github").mkdir(exist_ok=True)
    (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @org/owners\n/.github/ @org/owners\n", encoding="utf-8")
    capsys.readouterr()
    code = main(["doctor", "--strict", "--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("key", ["REPLACE_ME", "your-key-fingerprint", "TODO", "<fingerprint>",
                                 "0000000000000000000000000000000000000000", "xxxxxxxxxxxxxxxx"])
def test_strict_fails_on_a_placeholder_signing_fingerprint(git_repo, monkeypatch, capsys, key):
    code, data = doctor_strict(git_repo, monkeypatch, capsys, key)
    assert code == 1
    assert any("placeholder" in item and "asha@example.com" in item for item in data["strict_failures"])


def test_strict_accepts_a_real_looking_fingerprint_or_signer_email(git_repo, monkeypatch, capsys):
    code, data = doctor_strict(git_repo, monkeypatch, capsys, "3AA5C34371567BD2E2D3A1D2B9A1C5D3F6E7A8B9")
    assert not any("placeholder" in item for item in data["strict_failures"])
    code, data = doctor_strict(git_repo, monkeypatch, capsys, "asha@users.noreply.example.com")
    assert not any("placeholder" in item for item in data["strict_failures"])


# ------------------------------------------------------------------ docs say what the code does

def _read(relative):
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / relative).read_text(encoding="utf-8")


def test_docs_cover_forks_roles_the_shared_checkout_and_honest_recall():
    readme, guide, checklist = _read("README.md"), _read("docs/pm-guide.md"), _read("docs/rollout-checklist.md")
    assert "Pull requests from forks" in readme and "pull_request_target" in readme and "read-only" in readme
    assert "Who does what" in checklist and "Product manager" in checklist and "REPLACE_ME" in checklist
    assert "shared checkout trap" in guide.lower() and "git checkout" in guide
    assert "28-64%" in guide and "28-64%" in readme and "about three contradictions in four" not in guide
    assert "--yes" in guide and "--dry-run" in guide and "legacy-status:deprecated" in guide

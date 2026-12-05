"""Wave 15 AF5: the env-actor tripwire (DECIGRAPH_ACTOR from an agent shell) and triage/policy friction."""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from test_authorship_identity import commit, make_project

ASHA = "human:asha@example.com"
BEN = Actor.human("ben@example.com", name="Ben Okoro")
ASHA_ACTOR = Actor.human("asha@example.com", name="Asha Rao")


def cli(monkeypatch, capsys, who, *args, agent=False):
    monkeypatch.setenv("DECIGRAPH_ACTOR", who)
    if agent:
        monkeypatch.setenv("CLAUDECODE", "1")
    else:
        monkeypatch.delenv("CLAUDECODE", raising=False)
        monkeypatch.delenv("CURSOR_AGENT", raising=False)
        monkeypatch.delenv("DECIGRAPH_AGENT", raising=False)
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def events(repo, action=None):
    found = [json.loads(p.read_text()) for p in sorted((repo / ".decisions" / "journal").glob("*.json"))]
    return [e for e in found if action is None or e["action"] == action]


@pytest.fixture
def repo(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert cli(monkeypatch, capsys, ASHA, "init")[0] == 0
    return git_repo


# ------------------------------------------------------------------ H83: the env-actor marker

def test_decigraph_actor_in_an_agent_shell_marks_the_event(repo, monkeypatch, capsys):
    code, out, err = cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
                         "--path", "src/cache", agent=True)
    assert code == 0, err
    note = events(repo, "propose")[-1]["note"]
    assert "[env-actor]" in note


def test_decigraph_actor_in_a_normal_shell_is_not_marked(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache")[0] == 0
    assert all("[env-actor]" not in e["note"] for e in events(repo))


def test_an_agent_actor_is_not_marked(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, "agent:bot", "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    assert all("[env-actor]" not in e["note"] for e in events(repo))


def test_review_reports_actor_env_override_as_a_warning(git_repo, monkeypatch):
    service, pg = make_project(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    monkeypatch.setenv("CLAUDECODE", "1")
    service.comment(pg.id, actor=ASHA_ACTOR, text="looks fine")
    commit(git_repo, "comment", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "actor_env_override"]
    assert len(found) == 1 and found[0].level == "warning"
    assert "asha@example.com" in found[0].message and "DECIGRAPH_ACTOR" in found[0].message
    assert report.failed("warnings") and not report.failed("errors")


def test_review_without_the_marker_has_no_env_override(git_repo, monkeypatch):
    service, pg = make_project(git_repo)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    service.comment(pg.id, actor=ASHA_ACTOR, text="looks fine")
    commit(git_repo, "comment", author=("Asha Rao", "asha@example.com"))
    assert [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "actor_env_override"] == []


def test_decigraph_commit_refuses_to_author_an_env_actor_event_as_the_named_person(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    code, out, err = cli(monkeypatch, capsys, ASHA, "commit")
    assert code != 0
    assert "--allow-env-actor" in (out + err) and "asha@example.com" in (out + err)
    assert git(repo, "status", "--porcelain").strip()          # nothing was committed


def test_decigraph_commit_allows_it_with_the_flag(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    code, out, err = cli(monkeypatch, capsys, ASHA, "commit", "--allow-env-actor")
    assert code == 0, err


# ------------------------------------------------------------------ H84: friction

import datetime as _dt

from decigraph import candidates
from decigraph.service.errors import PolicyViolation

CARA = Actor.human("cara@example.com", name="Cara")
DAVE = Actor.human("dave@example.com", name="Dave")
ALICE = Actor.human("alice@example.com", name="Alice")
BOB = Actor.human("bob@example.com", name="Bob")


def accepted(title, summary, paths=(), tags=(), rationale=""):
    return Decision(title=title, summary=summary, rationale=rationale, scope=Scope(paths=list(paths), tags=list(tags)),
                    status="accepted", decided_by="human:a@x.io", decided_at=_dt.datetime.now(_dt.timezone.utc))


def proposed(title, summary, paths=(), tags=()):
    return Decision(title=title, summary=summary, scope=Scope(paths=list(paths), tags=list(tags)))


def test_a_single_shared_domain_word_is_not_a_candidate_conflict():
    new = proposed("Drop tenant_id index on events", "Events table loses tenant_id index.", ["backend/tenancy/models.py"])
    for title, summary in (("Tenant isolation uses row-level security", "All tenant data is protected by RLS policies."),
                           ("Tenant quotas are enforced per plan", "Each tenant has plan quotas."),
                           ("Tenant names are unique", "Names are unique per region.")):
        assert candidates.pair_reasons(new, accepted(title, summary, ["backend/tenancy"])) == []


def test_a_real_replacement_on_a_shared_choice_is_still_a_candidate():
    new = proposed("Drop Redis for sessions", "Sessions no longer use Redis.", ["src/cache"])
    old = accepted("Use Redis for sessions", "Session storage uses Redis.", ["src/cache"])
    assert candidates.pair_reasons(new, old)


def test_opposite_words_that_only_sit_beside_a_shared_domain_word_are_not_a_conflict():
    new = proposed("Reconcile ledger against settlement files nightly",
                   "A nightly job reconciles ledger totals with settlement batch files.", ["src/ledger", "src/settlement"])
    old = accepted("Settlement cut-off at 16:00 CET", "Payments submitted after 16:00 CET are settled next business day.",
                   ["src/settlement"], ["settlement"],
                   rationale="Matches the TARGET2 / SEPA instant cut-off agreed with the clearing bank.")
    assert candidates.pair_reasons(new, old) == []


def test_opposite_choices_named_in_the_titles_still_count():
    new = proposed("Settle payments immediately", "Each payment settles at once.", ["src/settlement"])
    old = accepted("Settle payments in batch", "Payments settle in a nightly batch.", ["src/settlement"])
    assert candidates.pair_reasons(new, old)


def triage_repo(git_repo, config="required_triage: true\n"):
    git(git_repo, "branch", "-M", "main")
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    return DecisionService(git_repo)


def star_base(git_repo, service):
    old_ids = []
    for database in ("PostgreSQL", "MongoDB", "MySQL", "Cassandra"):
        d = service.propose(Decision(title=f"Use {database} for orders", summary=f"Orders live in {database}.",
                                     scope=Scope(paths=["src/orders"])), actor=BEN).decisions[0]
        service.accept(d.id, actor=ALICE)
        old_ids.append(d.id)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    new = service.propose(Decision(title="Use DynamoDB for orders", summary="Orders live in DynamoDB.",
                                   scope=Scope(paths=["src/orders"])), actor=BEN).decisions[0]
    service.accept(new.id, actor=CARA)
    return new, old_ids


def test_one_decision_against_many_same_path_decisions_is_one_triage_item(git_repo):
    service = triage_repo(git_repo)
    new, old_ids = star_base(git_repo, service)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    triage = [f for f in report.findings if f.code == "triage_required"]
    assert len(triage) == 1, [f.message for f in triage]
    assert triage[0].level == "error" and set(triage[0].decision_ids) == {new.id, *old_ids}
    assert f"decigraph triage waive --around {new.id}" in triage[0].message
    for old in old_ids:
        assert old[:12] in triage[0].message


def test_the_cluster_waive_command_settles_every_pair(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = triage_repo(git_repo)
    new, old_ids = star_base(git_repo, service)
    code, out, err = cli(monkeypatch, capsys, "human:dave@example.com", "triage", "waive", "--around", new.id,
                         "--ids", new.id, *old_ids, "-m", "independent: different tenants")
    assert code == 0, err
    assert "4 candidate pair" in out
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    assert [f for f in report.findings if f.code in ("triage_required", "candidate_conflict")] == []


def test_a_dropped_approver_may_reject_their_own_proposal(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text(
        "approvers: [alice@example.com, dave@example.com]\n", encoding="utf-8")
    mine = service.propose(Decision(title="Billing adds Chargebee", summary="S.", scope=Scope(paths=["src/billing"])),
                           actor=CARA).decisions[0]
    other = service.propose(Decision(title="Billing adds Stripe", summary="S.", scope=Scope(paths=["src/billing"])),
                            actor=BEN).decisions[0]
    assert service.reject(mine.id, actor=CARA, reason="duplicate").decisions[0].status == "rejected"
    with pytest.raises(PolicyViolation):
        service.reject(other.id, actor=CARA, reason="not mine")


def test_review_lets_a_dropped_approver_withdraw_their_own_proposal(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text(
        "approvers: [alice@example.com, dave@example.com]\n", encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    mine = service.propose(Decision(title="Billing adds Chargebee", summary="S.", scope=Scope(paths=["src/billing"])),
                           actor=CARA).decisions[0]
    commit(git_repo, "start", author=("Cara", "cara@example.com"))
    git(git_repo, "branch", "-M", "main")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.reject(mine.id, actor=CARA, reason="duplicate")
    commit(git_repo, "withdraw", author=("Cara", "cara@example.com"))
    assert [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "policy_violation"] == []


def test_a_tag_only_reject_message_names_the_tag_only_rule():
    from decigraph.service.policy import DecisionPolicy
    policy = DecisionPolicy.model_validate({"path_approvers": [
        {"path": "src/crypto/**", "approvers": ["carla@example.com"]},
        {"path": "src/ledger/**", "approvers": ["carla@example.com", "ben@example.com"]}]})
    with pytest.raises(PolicyViolation) as caught:
        policy.check_scope("reject", Actor.human("ben@example.com"), Scope(tags=["payments"]))
    text = str(caught.value)
    assert "no path" in text and "lead_approvers" in text and "every" in text
    assert "touches src/crypto" not in text


def bulk_world(git_repo, config):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    for i in range(6):
        service.propose(Decision(title=f"Adopt convention {i} for module m{i}", summary=f"Convention {i}",
                                 scope=Scope(paths=[f"src/mod{i}"])), actor=CARA)
    commit(git_repo, "proposals", author=("Cara", "cara@example.com"))
    git(git_repo, "branch", "-M", "main")
    git(git_repo, "checkout", "-q", "-b", "feature")


def test_a_normal_quorum_of_bulk_acceptors_draws_no_bulk_action(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    bulk_world(git_repo, "required_approvals: 3\napprovers: [alice@example.com, bob@example.com, dave@example.com]\n")
    for who in ("alice", "bob", "dave"):
        assert cli(monkeypatch, capsys, f"human:{who}@example.com", "accept", "--all-ready")[0] == 0
    commit(git_repo, "accepts")
    report = review.review(git_repo, "main", "HEAD")
    assert [f for f in report.findings if f.code == "bulk_action"] == []


def test_one_person_bulk_accepting_alone_still_draws_bulk_action(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    bulk_world(git_repo, "allow_self_approval: true\n")
    assert cli(monkeypatch, capsys, "human:alice@example.com", "accept", "--all-ready")[0] == 0
    commit(git_repo, "accepts")
    assert [f.count for f in review.review(git_repo, "main", "HEAD").findings if f.code == "bulk_action"] == [6]


def test_tightening_to_exactly_n_approvers_without_self_approval_warns_policy_makes_unratifiable(git_repo):
    service = DecisionService(git_repo)
    loose = ("required_approvals: 2\napprovers: [alice@example.com, bob@example.com, dave@example.com]\n"
             "allow_self_approval: false\n")
    (git_repo / ".decisions" / "config.yaml").write_text(loose, encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    stuck = service.propose(Decision(title="Billing adds Chargebee for enterprise invoicing", summary="S.",
                                     scope=Scope(paths=["backend/billing"])), actor=BOB).decisions[0]
    commit(git_repo, "start")
    git(git_repo, "branch", "-M", "main")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions" / "config.yaml").write_text(loose.replace("required_approvals: 2", "required_approvals: 3"),
                                                          encoding="utf-8")
    commit(git_repo, "tighten")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "policy_makes_unratifiable"]
    assert len(found) == 1 and found[0].level == "warning" and stuck.id in found[0].decision_ids
    assert "Billing adds Chargebee" in found[0].message and "bob@example.com" in found[0].message
    assert "add" in found[0].message.lower() and "approver" in found[0].message
    assert report.failed("warnings") and not report.failed("errors")


def test_a_templated_import_caps_cross_path_candidate_warnings_to_a_summary(git_repo):
    service = triage_repo(git_repo, "")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    for i in range(80):
        d = service.propose(Decision(title=f"Reporting job {i} exports to bucket reports-{i}",
                                     summary=f"Report {i} goes to bucket reports-{i}.",
                                     scope=Scope(paths=[f"jobs/report{i}"])), actor=BEN).decisions[0]
        service.accept(d.id, actor=ALICE)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    cross = [f for f in report.findings if f.code == "cross_path_candidate"]
    assert len(cross) <= 51, len(cross)

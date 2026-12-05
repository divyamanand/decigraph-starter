"""Wave 13 AD6: status filters, multi-id reject/deprecate, 'Under discussion', bulk accept beyond 1,000, one triage item
per cluster of near-duplicate pairs from one import, whoami explains why it says agent."""
import json

import pytest
from conftest import git

from decigraph import DecisionService, Decision, Scope, review
from decigraph.schema import DecisionQuery
from decigraph import cli as cli_module
from decigraph.cli import main
from decigraph.service import Actor

ASHA = "human:asha@example.com"
CARA = "human:cara@example.com"
BOT = "agent:bot"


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


def propose(monkeypatch, capsys, who, title, *extra):
    code, out, err = cli(monkeypatch, capsys, who, "propose", "--title", title, "--summary", f"{title}.", *extra)
    assert code == 0, err


def by_title(repo, *names):
    found = {d.title: d.id for d in DecisionService(repo).list(DecisionQuery(limit=100_000))}
    return [found[name] for name in names]


def write_batch(repo, items, name="legacy.json"):
    path = repo / name
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def status(monkeypatch, capsys, who, *args):
    code, out, err = cli(monkeypatch, capsys, who, "status", "--json", *args)
    assert code == 0, err
    return json.loads(out)


def titles(data):
    return sorted(item["title"] for item in data["proposed"])


@pytest.fixture
def mixed(repo, monkeypatch, capsys):
    propose(monkeypatch, capsys, ASHA, "Use Redis for the cache", "--path", "src/cache", "--tag", "payments")
    propose(monkeypatch, capsys, ASHA, "Use Kafka for events", "--path", "src/events")
    propose(monkeypatch, capsys, BOT, "Use Vault for secrets", "--path", "src/secrets")
    batch = write_batch(repo, [
        {"id": "ADR-0001", "title": "Archive invoices to cold storage", "summary": "S.", "status": "Accepted"},
        {"id": "ADR-0002", "title": "Rotate certificates yearly", "summary": "S.", "status": "Rejected"}])
    assert cli(monkeypatch, capsys, CARA, "import", str(batch))[0] == 0
    return repo


# ------------------------------------------------------------------ status filters

def test_status_filters_by_tag_and_path(mixed, monkeypatch, capsys):
    assert titles(status(monkeypatch, capsys, ASHA, "--tag", "payments")) == ["Use Redis for the cache"]
    assert titles(status(monkeypatch, capsys, ASHA, "--path", "src/events")) == ["Use Kafka for events"]


def test_status_legacy_and_no_legacy(mixed, monkeypatch, capsys):
    legacy = titles(status(monkeypatch, capsys, ASHA, "--legacy"))
    assert legacy == ["Archive invoices to cold storage", "Rotate certificates yearly"]
    native = titles(status(monkeypatch, capsys, ASHA, "--no-legacy"))
    assert native == ["Use Kafka for events", "Use Redis for the cache", "Use Vault for secrets"]


def test_status_mine_and_limit_and_the_compact_per_proposer_line(mixed, monkeypatch, capsys):
    assert titles(status(monkeypatch, capsys, ASHA, "--mine")) == ["Use Kafka for events", "Use Redis for the cache"]
    code, out, _ = cli(monkeypatch, capsys, ASHA, "status", "--limit", "2")
    assert code == 0
    assert "Proposed by: " in out and "asha@example.com 2" in out and "cara@example.com 2" in out and "bot 1" in out
    assert "showing 2 of 5" in out.lower()
    data = status(monkeypatch, capsys, ASHA, "--limit", "2")
    assert len(data["proposed"]) == 2 and data["proposed_total"] == 5


def test_status_filters_leave_the_overall_counts_alone(mixed, monkeypatch, capsys):
    data = status(monkeypatch, capsys, ASHA, "--tag", "payments")
    assert data["counts"]["proposed"] == 5


# ------------------------------------------------------------------ reject / deprecate several

def test_reject_takes_several_ids_and_reports_the_one_it_cannot(mixed, monkeypatch, capsys):
    kafka, redis, vault = by_title(mixed, "Use Kafka for events", "Use Redis for the cache", "Use Vault for secrets")
    assert cli(monkeypatch, capsys, CARA, "accept", vault)[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "reject", kafka, redis, vault, "--reason", "not now", "--json")
    assert code == 0, err
    data = json.loads(out)
    assert data["done"] == 2 and data["skipped"] == 1
    assert "accepted" in data["skipped_decisions"][0]["reason"]
    service = DecisionService(mixed)
    assert service.get(kafka).status == "rejected" and service.get(redis).status == "rejected"
    assert service.get(vault).status == "accepted"


def test_reject_from_import_and_by_tag_and_query(mixed, monkeypatch, capsys):
    code, out, err = cli(monkeypatch, capsys, CARA, "reject", "--tag", "legacy-status:rejected", "--reason", "legacy", "--json")
    assert code == 0, err
    assert json.loads(out)["done"] == 1
    code, out, err = cli(monkeypatch, capsys, CARA, "reject", "--query", "Kafka", "-m", "no", "--json")
    assert code == 0 and json.loads(out)["done"] == 1
    batch = mixed / "legacy.json"
    code, out, err = cli(monkeypatch, capsys, CARA, "reject", "--from-import", str(batch), "--reason", "old", "--json")
    assert code == 0 and json.loads(out)["done"] == 1             # the Accepted-legacy one; the other is already rejected


def test_deprecate_takes_several_accepted_ids_and_a_tag(mixed, monkeypatch, capsys):
    ids = by_title(mixed, "Use Kafka for events", "Use Redis for the cache", "Use Vault for secrets")
    assert cli(monkeypatch, capsys, CARA, "accept", *ids)[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", ids[0], ids[1], "--reason", "retired", "--json")
    assert code == 0, err
    assert json.loads(out)["done"] == 2
    code, out, err = cli(monkeypatch, capsys, CARA, "deprecate", "--tag", "payments", "--reason", "x", "--json")
    assert code == 1 and "No decisions matched" in out        # already deprecated: nothing left to retire
    code, out, err = cli(monkeypatch, capsys, ASHA, "deprecate", "--reason", "x")
    assert code == 1 and "give a decision id" in err.lower()


def test_an_agent_cannot_reject_in_bulk(mixed, monkeypatch, capsys):
    ids = by_title(mixed, "Use Kafka for events", "Use Redis for the cache")
    code, out, err = cli(monkeypatch, capsys, BOT, "reject", *ids, "--reason", "x")
    assert code == 1 and "only a human" in err.lower()
    assert DecisionService(mixed).get(ids[0]).status == "proposed"


def test_a_single_id_still_prints_the_old_line(mixed, monkeypatch, capsys):
    code, out, err = cli(monkeypatch, capsys, CARA, "reject", *by_title(mixed, "Use Kafka for events"), "--reason", "x")
    assert code == 0 and out.startswith("Rejected.")


# ------------------------------------------------------------------ 'Under discussion'

def test_under_discussion_is_kept_whole_in_the_tag_and_the_skip_message(repo, monkeypatch, capsys):
    docs = repo / "docs" / "rfc"
    docs.mkdir(parents=True)
    (docs / "rfc-0023.md").write_text("# RFC 23: Archive invoices\n\nStatus: Under discussion\n\n## Summary\n\nIdea.\n",
                                      encoding="utf-8")
    (docs / "rfc-0024.md").write_text("# RFC 24: Localize emails\n\nStatus: Accepted (2021-03-01)\n\n## Summary\n\nDo.\n",
                                      encoding="utf-8")
    assert cli(monkeypatch, capsys, ASHA, "import", str(docs))[0] == 0
    service = DecisionService(repo)
    assert "legacy-status:under-discussion" in service.get("RFC-23").scope.tags
    assert "legacy-status:accepted" in service.get("RFC-24").scope.tags
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--json")
    reason = json.loads(out)["skipped_decisions"][0]["reason"]
    assert "under discussion" in reason and "was under:" not in reason


# ------------------------------------------------------------------ bulk accept beyond 1,000

def test_bulk_accept_checks_conflicts_beyond_a_thousand_decisions(repo, monkeypatch, capsys):
    service = DecisionService(repo)
    keep = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL.",
                                    scope=Scope(paths=["src/orders"])), actor=Actor.human("asha@example.com")).decisions[0]
    service.accept(keep.id, actor=Actor.human("cara@example.com"))
    items = [{"title": f"Decision number {n} for area {n % 7}", "summary": f"We choose approach {n}.",
              "scope": {"paths": [f"src/a{n % 7}/m{n}/"]}} for n in range(1100)]
    items.append({"title": "Use MongoDB for orders", "summary": "Orders live in MongoDB.", "scope": {"paths": ["src/orders"]}})
    assert cli(monkeypatch, capsys, ASHA, "import", str(write_batch(repo, items, "bulk.json")))[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert data["done"] == 1100 and data["skipped"] == 1, data["skipped_decisions"]
    assert "may conflict" in data["skipped_decisions"][0]["reason"]
    assert "not_checked_for_conflicts" not in data


def test_when_a_cap_does_apply_the_output_gives_the_command_to_continue_in_batches(repo, monkeypatch, capsys):
    monkeypatch.setattr(cli_module, "CONFLICT_CHECK_MAX", 3)
    items = [{"title": f"Decision number {n} for area {n}", "summary": f"We choose approach {n}.",
              "scope": {"paths": [f"src/a{n}/"]}} for n in range(6)]
    assert cli(monkeypatch, capsys, ASHA, "import", str(write_batch(repo, items, "bulk.json")))[0] == 0
    code, out, err = cli(monkeypatch, capsys, CARA, "accept", "--all-ready")
    assert "Not checked for conflicts: 6" in out
    assert "decigraph accept --query" in out and "decigraph review" in out


# ------------------------------------------------------------------ one triage item per cluster

def test_a_cluster_of_near_duplicate_pairs_from_one_change_is_one_review_item(git_repo):
    git(git_repo, "branch", "-M", "main")
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(git_repo)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    asha, cara = Actor.human("asha@example.com", name="Asha"), Actor.human("cara@example.com", name="Cara")
    ids = []
    for database in ("PostgreSQL", "MongoDB", "MySQL", "Cassandra", "DynamoDB"):
        decision = service.propose(Decision(title=f"Use {database} for orders", summary=f"Orders live in {database}.",
                                            scope=Scope(paths=["src/orders"])), actor=asha).decisions[0]
        service.accept(decision.id, actor=cara)
        ids.append(decision.id)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    triage = [f for f in report.findings if f.code == "triage_required"]
    assert len(triage) == 1, [f.message for f in triage]
    assert triage[0].level == "error" and "5 decisions" in triage[0].message and "pairs" in triage[0].message
    assert "decigraph triage waive --ids" in triage[0].message
    assert set(triage[0].decision_ids) == set(ids)


def test_waiving_the_cluster_with_ids_settles_it(git_repo, monkeypatch, capsys):
    git(git_repo, "branch", "-M", "main")
    monkeypatch.chdir(git_repo)
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(git_repo)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    asha, cara = Actor.human("asha@example.com", name="Asha"), Actor.human("cara@example.com", name="Cara")
    ids = []
    for database in ("PostgreSQL", "MongoDB", "MySQL", "Cassandra", "DynamoDB"):
        decision = service.propose(Decision(title=f"Use {database} for orders", summary=f"Orders live in {database}.",
                                            scope=Scope(paths=["src/orders"])), actor=asha).decisions[0]
        service.accept(decision.id, actor=cara)
        ids.append(decision.id)
    code, out, err = cli(monkeypatch, capsys, "human:ben@example.com", "triage", "waive", "--ids", *ids,
                         "-m", "independent: different tenants")
    assert code == 0, err
    assert "Waived triage for 10 candidate pair(s)" in out
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    assert [f for f in report.findings if f.code in ("triage_required", "candidate_conflict")] == []


def test_a_small_flood_and_a_single_pair_stay_pairs(git_repo):
    git(git_repo, "branch", "-M", "main")
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(git_repo)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    asha, cara = Actor.human("asha@example.com", name="Asha"), Actor.human("cara@example.com", name="Cara")
    for database in ("PostgreSQL", "MongoDB"):
        decision = service.propose(Decision(title=f"Use {database} for orders", summary=f"Orders live in {database}.",
                                            scope=Scope(paths=["src/orders"])), actor=asha).decisions[0]
        service.accept(decision.id, actor=cara)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "feature")
    report = review.review(git_repo, "main", "HEAD")
    triage = [f for f in report.findings if f.code == "triage_required"]
    assert len(triage) == 1 and "decisions look alike" not in triage[0].message


# ------------------------------------------------------------------ whoami

def test_whoami_explains_why_it_says_agent_and_how_to_run_as_a_person(repo, monkeypatch, capsys):
    monkeypatch.delenv("DECIGRAPH_ACTOR", raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")
    git(repo, "config", "user.email", "asha@example.com")
    capsys.readouterr()
    assert (main(["whoami"]) or 0) == 0
    out = capsys.readouterr().out
    assert out.startswith("agent:claude-code")
    assert "CLAUDECODE" in out and "env -u CLAUDECODE" in out and "DECIGRAPH_ACTOR" in out
    assert (main(["whoami", "--json"]) or 0) == 0
    data = json.loads(capsys.readouterr().out)
    assert "CLAUDECODE" in data["why"]


def test_whoami_for_a_person_says_where_the_identity_comes_from(repo, monkeypatch, capsys):
    monkeypatch.delenv("DECIGRAPH_ACTOR", raising=False)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv("CURSOR_AGENT", raising=False)
    monkeypatch.delenv("DECIGRAPH_AGENT", raising=False)
    git(repo, "config", "user.email", "asha@example.com")
    capsys.readouterr()
    assert (main(["whoami"]) or 0) == 0
    out = capsys.readouterr().out
    assert out.startswith("human:asha@example.com") and "git config user.email" in out

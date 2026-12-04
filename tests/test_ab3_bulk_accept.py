"""H50 (AB3): bulk accept/approve (each decision judged on its own), legacy ADR status kept and respected, readable ids."""
import json
import time

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction, PolicyViolation

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
BOT = Actor.agent("bot")


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    return git_repo


def cli(monkeypatch, capsys, who, *args):
    monkeypatch.setenv("DECIGRAPH_ACTOR", who)
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def write_batch(repo, items, name="legacy.json"):
    path = repo / name
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def legacy_items():
    return [
        {"id": "ADR-0001", "title": "Use PostgreSQL for orders", "summary": "Orders live in PostgreSQL.",
         "status": "Accepted", "date": "2021-01-02", "deciders": ["lee@old.example", "kim@old.example"]},
        {"id": "ADR-0002", "title": "Use Kafka for events", "summary": "Events go through Kafka.", "status": "Rejected"},
        {"id": "ADR-0003", "title": "Use Redis for sessions", "summary": "Sessions in Redis.", "status": "Superseded",
         "supersedes": []},
        {"id": "ADR-0004", "title": "Use Vault for secrets", "summary": "Secrets in Vault.", "status": "Deprecated"},
        {"id": "ADR-0005", "title": "Use S3 for uploads", "summary": "Uploads in S3."},
    ]


# ------------------------------------------------------------------ (2) legacy status is structured

def test_import_keeps_the_legacy_status_as_a_filterable_tag_and_the_deciders_in_the_legacy_line(repo, monkeypatch, capsys):
    batch = write_batch(repo, legacy_items())
    assert cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))[0] == 0
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "list", "--tag", "legacy-status:accepted", "--json")
    titles = [d["title"] for d in json.loads(out)["decisions"]]
    assert titles == ["Use PostgreSQL for orders"]
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "list", "--tag", "legacy-status:rejected", "--json")
    assert [d["title"] for d in json.loads(out)["decisions"]] == ["Use Kafka for events"]
    first = DecisionService(repo).get("ADR-1")
    assert "legacy: " in first.context and "status=Accepted" in first.context
    assert "deciders=lee@old.example,kim@old.example" in first.context and first.status == "proposed"


# ------------------------------------------------------------------ (1) bulk accept

def test_accept_all_ready_skips_dead_legacy_adrs_and_says_so(repo, monkeypatch, capsys):
    batch = write_batch(repo, legacy_items())
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert code == 0 and data["done"] == 2 and data["skipped"] == 3
    assert all("legacy status" in item["reason"] for item in data["skipped_decisions"])
    service = DecisionService(repo)
    assert {d.title for d in service.list() if d.status == "accepted"} == {"Use PostgreSQL for orders", "Use S3 for uploads"}
    assert {d.title for d in service.list() if d.status == "proposed"} == {
        "Use Kafka for events", "Use Redis for sessions", "Use Vault for secrets"}


def test_include_legacy_takes_them_too_and_explicit_ids_are_never_filtered(repo, monkeypatch, capsys):
    batch = write_batch(repo, legacy_items())
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "ADR-2", "ADR-3", "--json")
    assert json.loads(out)["done"] == 2                    # named by hand: the person decided
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--from-import", str(batch), "--include-legacy", "--json")
    data = json.loads(out)
    assert data["done"] == 3 and {d["reason"][:12] for d in data["skipped_decisions"]} == {"Cannot accep"}


def test_from_import_and_tag_and_query_select_and_skip_legacy(repo, monkeypatch, capsys):
    items = legacy_items()
    items[4]["scope"] = {"tags": ["storage"]}
    batch = write_batch(repo, items)
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--tag", "storage", "--json")
    assert json.loads(out)["done"] == 1
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--query", "Kafka", "--json")
    data = json.loads(out)                                   # the only match is a Rejected legacy ADR
    assert code == 1 and data["done"] == 0 and "legacy status was rejected" in data["skipped_decisions"][0]["reason"]
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--from-import", str(batch), "--json")
    data = json.loads(out)
    assert data["done"] == 1 and data["skipped"] == 4        # PostgreSQL accepted; S3 already accepted; 3 legacy dead


def test_the_proposer_cannot_bulk_accept_their_own_proposals_when_self_approval_is_off(repo, monkeypatch, capsys):
    (repo / ".decisions" / "config.yaml").write_text("allow_self_approval: false\n", encoding="utf-8")
    service = DecisionService(repo)
    mine = [service.propose(Decision(title=f"Mine number {n}", summary="S"), actor=ASHA).decisions[0] for n in range(3)]
    theirs = service.propose(Decision(title="Cara's own choice", summary="S"), actor=CARA).decisions[0]
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert data["done"] == 1 and data["skipped"] == 3 and all("approve their own" in s["reason"] for s in data["skipped_decisions"])
    assert service.get(theirs.id).status == "accepted" and all(service.get(m.id).status == "proposed" for m in mine)


def test_path_approvers_are_checked_per_decision_and_never_all_or_nothing(repo, monkeypatch, capsys):
    (repo / ".decisions" / "config.yaml").write_text(
        "path_approvers:\n  - path: services/billing/**\n    approvers: [bill@example.com]\n", encoding="utf-8")
    service = DecisionService(repo)
    billing = service.propose(Decision(title="Bill in cents", summary="S", scope=Scope(paths=["services/billing/x"])),
                              actor=BEN).decisions[0]
    other = service.propose(Decision(title="Use gzip for logs", summary="S", scope=Scope(paths=["tools/logs"])),
                            actor=BEN).decisions[0]
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", billing.id, other.id, "--json")
    data = json.loads(out)
    assert data["done"] == 1 and data["skipped"] == 1 and data["skipped_decisions"][0]["id"] == billing.id
    assert service.get(other.id).status == "accepted" and service.get(billing.id).status == "proposed"
    code, out, _ = cli(monkeypatch, capsys, "human:bill@example.com", "accept", billing.id, "--json")
    assert service.get(billing.id).status == "accepted"


def test_an_agent_cannot_bulk_accept(repo):
    service = DecisionService(repo)
    one = service.propose(Decision(title="One more choice", summary="S"), actor=ASHA).decisions[0]
    with pytest.raises(PolicyViolation):
        service.sign_off_many("accept", [one.id], actor=BOT)


def test_approve_in_bulk_counts_toward_required_approvals_and_skips_a_repeat(repo, monkeypatch, capsys):
    (repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    service = DecisionService(repo)
    ids = [service.propose(Decision(title=f"Choice number {n}", summary="S"), actor=ASHA).decisions[0].id for n in range(4)]
    cli(monkeypatch, capsys, "human:cara@example.com", "approve", *ids[:2])
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "approve", *ids, "--json")
    data = json.loads(out)
    assert data["done"] == 2 and data["skipped"] == 2 and "already approved" in data["skipped_decisions"][0]["reason"]
    code, out, _ = cli(monkeypatch, capsys, "human:ben@example.com", "approve", "--all-ready", "--json")
    assert json.loads(out)["accepted"] == 4 and all(service.get(i).status == "accepted" for i in ids)


def test_bulk_accept_is_journaled_per_decision_and_review_is_clean(repo, monkeypatch, capsys):
    git(repo, "branch", "-M", "main")
    service = DecisionService(repo)
    ids = [service.propose(Decision(title=f"Distinct choice {word}", summary=f"About {word}"), actor=ASHA).decisions[0].id
           for word in ("alpha", "bravo", "charlie")]
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=A", "-c", "user.email=asha@example.com", "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", *ids)
    assert code == 0 and "3 decision(s)" in out
    events = [e for e in service.journal.list_all() if e.action == "accept"]
    assert len(events) == 3 and {e.decision_ids[0] for e in events} == set(ids)
    assert all(e.prev_hash is not None for e in events)       # chained after each decision's propose event
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=Cara Diaz", "-c", "user.email=cara@example.com", "commit", "-q", "-m", "accept")
    report = review.review(repo, "main", "HEAD")
    assert [f.code for f in report.findings if f.level == "error"] == []


def test_nothing_chosen_is_a_usage_error_and_expected_revision_needs_one_id(repo, monkeypatch, capsys):
    code, _, err = cli(monkeypatch, capsys, "human:cara@example.com", "accept")
    assert code == 1 and "--all-ready" in err
    DecisionService(repo).propose(Decision(title="Just one choice", summary="S"), actor=ASHA)
    code, _, err = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--all-ready", "--expected-revision", "1")
    assert code == 1 and "single id" in err


def test_a_single_id_still_behaves_as_before(repo, monkeypatch, capsys):
    one = DecisionService(repo).propose(Decision(title="Single choice", summary="S"), actor=ASHA).decisions[0]
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", one.id)
    assert code == 0 and "Recorded." in out


# ------------------------------------------------------------------ (2) supersedes / deciders

def test_import_supersedes_creates_a_journaled_edge_and_unresolved_ones_warn(repo, monkeypatch, capsys):
    items = [
        {"id": "ADR-0001", "title": "Use MySQL for orders", "summary": "MySQL.", "status": "superseded"},
        {"id": "ADR-0002", "title": "Use PostgreSQL for billing records", "summary": "PostgreSQL.", "supersedes": "ADR-1"},
        {"id": "ADR-0003", "title": "Use gzip for log archives", "summary": "gzip.", "supersedes": ["ADR-0099"]},
    ]
    batch = write_batch(repo, items)
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    assert code == 0 and "1 supersedes link" in out and "ADR-0099" in out
    service = DecisionService(repo)
    new, old = service.get("ADR-2"), service.get("ADR-1")
    edges = service.related(new.id, relation="supersedes")
    assert [r.decision.id for r in edges] == [old.id] and edges[0].direction == "outgoing"
    event = [e for e in service.history(new.id) if e.action == "propose"][0]
    assert [c.kind for c in event.changes] == ["decision", "edge"] and event.edge_ids
    assert old.status == "proposed" and "supersedes=ADR-1" in new.context
    assert service.validate(check_files=True, check_integrity=True).errors == []


def test_supersedes_cycle_in_a_batch_is_refused(repo, monkeypatch, capsys):
    items = [{"id": "ADR-1", "title": "Choice about caches", "summary": "S", "supersedes": "ADR-2"},
             {"id": "ADR-2", "title": "Choice about queues", "summary": "S", "supersedes": "ADR-1"}]
    code, out, err = cli(monkeypatch, capsys, "human:asha@example.com", "import", str(write_batch(repo, items)))
    assert code == 1 and "cycle" in err


# ------------------------------------------------------------------ (3) readable ids

@pytest.mark.parametrize("spelling", ["ADR-0007", "ADR-7", "adr-007", "Adr_7", "adr 7", "ADR7"])
def test_readable_ids_resolve_whatever_the_spelling(repo, monkeypatch, capsys, spelling):
    batch = write_batch(repo, [{"id": "ADR-0007", "title": "Use Avro for events", "summary": "Avro."}])
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "show", spelling, "--json")
    assert code == 0 and json.loads(out)["decision"]["title"] == "Use Avro for events"
    assert "id:ADR-0007" in json.loads(out)["decision"]["scope"]["tags"]


def test_readable_ids_work_for_approve_accept_link_and_log(repo, monkeypatch, capsys):
    batch = write_batch(repo, [{"id": "ADR-7", "title": "Use Avro for events", "summary": "Avro."},
                               {"id": "ADR-8", "title": "Use Parquet for archives", "summary": "Parquet."}])
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    assert cli(monkeypatch, capsys, "human:cara@example.com", "accept", "adr-0007")[0] == 0
    assert cli(monkeypatch, capsys, "human:cara@example.com", "approve", "ADR-8")[0] == 0
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "link", "ADR-0007", "related_to", "ADR-0008",
                       "-m", "independent: different formats")
    assert code == 0
    assert cli(monkeypatch, capsys, "human:cara@example.com", "log", "ADR-7")[0] == 0


def test_an_id_tag_on_an_ordinary_proposal_is_an_alias_too(repo, monkeypatch, capsys):
    service = DecisionService(repo)
    made = service.propose(Decision(title="Hand written record", summary="S", scope=Scope(tags=["id:ADR-0042"])), actor=ASHA).decisions[0]
    code, out, _ = cli(monkeypatch, capsys, "human:asha@example.com", "show", "adr-42", "--json")
    assert code == 0 and json.loads(out)["decision"]["id"] == made.id
    assert cli(monkeypatch, capsys, "human:cara@example.com", "accept", "ADR-42")[0] == 0


def test_an_ambiguous_readable_id_is_reported_not_guessed(repo, monkeypatch, capsys):
    batch = write_batch(repo, [{"id": "ADR-7", "title": "Use Avro for events", "summary": "Avro."},
                               {"id": "ADR-0007", "title": "Use Parquet for archives", "summary": "Parquet."}])
    cli(monkeypatch, capsys, "human:asha@example.com", "import", str(batch))
    code, _, err = cli(monkeypatch, capsys, "human:asha@example.com", "show", "adr-7")
    assert code == 1 and "ambiguous" in err and "ADR-7" in err and "ADR-0007" in err
    assert cli(monkeypatch, capsys, "human:asha@example.com", "show", "ADR-0007")[0] == 1   # also matches both spellings
    # the exact generated id still works
    from decigraph.importer import readable_to_id
    assert cli(monkeypatch, capsys, "human:asha@example.com", "show", readable_to_id("ADR-0007"))[0] == 0


def test_an_unknown_readable_id_is_not_found(repo, monkeypatch, capsys):
    code, _, err = cli(monkeypatch, capsys, "human:asha@example.com", "show", "ADR-99")
    assert code == 1 and "does not exist" in err


# ------------------------------------------------------------------ speed

def test_seven_hundred_accepts_take_a_few_seconds(repo, monkeypatch, capsys):
    service = DecisionService(repo)
    service.propose_many([Decision(title=f"Decision number {n} about module m{n}", summary=f"Summary {n}",
                                   scope=Scope(paths=[f"src/m{n}"])) for n in range(700)], actor=ASHA)
    started = time.monotonic()
    code, out, _ = cli(monkeypatch, capsys, "human:cara@example.com", "accept", "--all-ready", "--json")
    elapsed = time.monotonic() - started
    assert code == 0 and json.loads(out)["done"] == 700
    assert elapsed < 20, f"700 accepts took {elapsed:.1f}s (was 3m25s one by one)"
    assert len([e for e in service.journal.list_all() if e.action == "accept"]) == 700

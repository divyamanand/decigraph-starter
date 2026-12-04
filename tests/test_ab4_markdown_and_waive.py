"""H51 (AB4): Markdown ADR reader (Nygard/adr-tools, MADR 2, MADR 3 with front matter) and fast `triage waive`."""
import json
import random
import time

import pytest

from decigraph import Decision, DecisionService, Scope, importer, overlap
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")

NYGARD_2 = """# 2. Use MySQL for orders

Date: 2015-06-01

## Status

Superseded by [3. Use PostgreSQL for orders](0003-use-postgresql-for-orders.md)

## Context

Orders need a relational store.

## Decision

We will use MySQL for the orders tables.

## Consequences

Operations know MySQL well.
"""

NYGARD_3 = """# 3. Use PostgreSQL for orders

Date: 2016-02-12

## Status

Accepted

Supersedes [2. Use MySQL for orders](0002-use-mysql-for-orders.md)

## Context

MySQL could not give us transactional DDL.

We also need JSON columns.

## Decision

We will use PostgreSQL for the orders tables.

## Consequences

- Migrations become transactional.
- The team must learn `psql`.
"""

MADR_2 = """# Use Plain JUnit5 for advanced test assertions

* Status: accepted
* Deciders: Alice, Bob
* Date: 2018-11-22

Technical Story: [description | ticket/issue URL]

## Context and Problem Statement

How to write readable tests?

## Decision Drivers

* readability
* IDE support

## Considered Options

* JUnit5
* AssertJ
* Hamcrest

## Decision Outcome

Chosen option: "AssertJ", because it gives the most readable failure messages.

### Positive Consequences

* Tests read like sentences.

### Negative Consequences

* One more dependency.

## Pros and Cons of the Options

### JUnit5

* Good, because it is built in.
"""

MADR_3 = """---
status: "superseded by ADR-0005"
date: 2023-04-01
decision-makers: Lee, Kim
---
# Use REST for the public API

## Context and Problem Statement

Clients need a stable public API.

## Considered Options

* REST
* GraphQL

## Decision Outcome

Chosen option: "REST", because every client library supports it.

### Consequences

* Good, because it is cacheable.
* Bad, because clients over-fetch.
"""


def md_folder(tmp_path):
    folder = tmp_path / "adr"
    folder.mkdir()
    (folder / "0002-use-mysql-for-orders.md").write_text(NYGARD_2, encoding="utf-8")
    (folder / "0003-use-postgresql-for-orders.md").write_text(NYGARD_3, encoding="utf-8")
    (folder / "madr-junit.md").write_text(MADR_2, encoding="utf-8")
    (folder / "0004-use-rest.md").write_text(MADR_3, encoding="utf-8")
    (folder / "README.md").write_text("# Architecture decisions\n\nSee the files below.\n", encoding="utf-8")
    (folder / "template.md").write_text("# [short title of solved problem and solution]\n\n* Status: proposed\n", encoding="utf-8")
    return folder


# ------------------------------------------------------------------ reader, per template style

def test_nygard_adr_tools_style():
    item = importer.markdown_item(NYGARD_3, "0003-use-postgresql-for-orders")
    assert item["id"] == "ADR-0003" and item["title"] == "Use PostgreSQL for orders"
    assert item["status"] == "accepted" and item["date"] == "2016-02-12" and item["supersedes"] == ["ADR-0002"]
    assert item["summary"] == "We will use PostgreSQL for the orders tables."
    assert item["context"].startswith("MySQL could not") and "JSON columns" in item["context"]
    assert item["consequences"] == ["Migrations become transactional.", "The team must learn psql."]
    old = importer.markdown_item(NYGARD_2, "0002-use-mysql-for-orders")
    assert old["status"] == "superseded" and old["superseded_by"] == ["ADR-0003"] and old["id"] == "ADR-0002"


def test_madr_2_bullet_style():
    item = importer.markdown_item(MADR_2, "madr-junit")
    assert item["title"] == "Use Plain JUnit5 for advanced test assertions" and item["id"] == "md-madr-junit"
    assert item["status"] == "accepted" and item["deciders"] == "Alice, Bob" and item["date"] == "2018-11-22"
    assert item["summary"].startswith('Chosen option: "AssertJ"')
    assert "How to write readable tests?" in item["context"] and "readability" in item["context"]
    assert [a["name"] for a in item["alternatives"]] == ["JUnit5", "Hamcrest"]       # the chosen option is not an alternative
    assert item["consequences"] == ["Tests read like sentences.", "One more dependency."]
    assert "Good, because it is built in." in item["rationale"]


def test_madr_3_front_matter_style_takes_the_number_from_the_file_name():
    item = importer.markdown_item(MADR_3, "0004-use-rest")
    assert item["id"] == "ADR-0004" and item["status"] == "superseded" and item["superseded_by"] == ["ADR-0005"]
    assert item["deciders"] == "Lee, Kim" and item["date"] == "2023-04-01"
    assert item["summary"].startswith('Chosen option: "REST"')
    assert item["consequences"] == ["Good, because it is cacheable.", "Bad, because clients over-fetch."]


def test_status_line_and_non_adr_files():
    plain = importer.markdown_item("# ADR-12: Use Terraform\n\nStatus: Proposed\n\n## Decision\n\nUse Terraform.\n", "x")
    assert plain["id"] == "ADR-0012" and plain["title"] == "Use Terraform" and plain["status"] == "proposed"
    assert importer.markdown_item("# Architecture decisions\n\nSee below.\n", "README") is None
    assert importer.markdown_item("# Title\n\n* Status: proposed\n", "adr-template") is None
    assert importer.markdown_item("no heading at all\n\n## Status\n\nAccepted\n", "x") is None


# ------------------------------------------------------------------ import into the same record as the JSON path

def test_import_of_a_markdown_folder_proposes_everything_and_keeps_the_legacy_status(tmp_path, git_repo, monkeypatch, capsys):
    folder = md_folder(tmp_path)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    capsys.readouterr()
    assert main(["import", str(folder), "--json"]) in (0, None)
    data = json.loads(capsys.readouterr().out)
    assert data["proposed"] == 4 and data["supersedes_links"] >= 1
    assert sorted(data["skipped_files"]) == ["README.md", "template.md"]
    service = DecisionService(git_repo)
    decisions = service.list()
    assert len(decisions) == 4 and all(d.status == "proposed" and d.approvals == [] for d in decisions)
    pg = service.get("ADR-3")
    assert "legacy-status:accepted" in pg.scope.tags and "id:ADR-0003" in pg.scope.tags
    assert "status=accepted" in pg.context and "date=2016-02-12" in pg.context
    assert "legacy-status:superseded" in service.get("adr-2").scope.tags
    assert "deciders=Lee, Kim" in service.get("ADR-4").context
    edges = service.related(pg.id, relation="supersedes")
    assert [r.decision.id for r in edges] == [service.get("ADR-2").id]
    assert service.validate(check_files=True, check_integrity=True).errors == []
    # ADR-4 says "superseded by ADR-0005", which is not in the folder: a warning, not an error
    assert "ADR-0005" in json.dumps(data["warnings"])


def test_same_record_as_the_json_path(tmp_path, git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    main(["init"])
    single = tmp_path / "one.md"
    single.write_text(NYGARD_3.replace("Supersedes [2. Use MySQL for orders](0002-use-mysql-for-orders.md)", ""), encoding="utf-8")
    as_json = tmp_path / "one.json"
    as_json.write_text(json.dumps([importer.markdown_item(single.read_text(encoding="utf-8"), "one")]), encoding="utf-8")
    assert main(["import", str(single)]) in (0, None)
    markdown = DecisionService(git_repo).get("ADR-3")
    assert main(["import", str(as_json), "--skip-existing"]) in (0, None)           # same id: nothing new
    assert len(DecisionService(git_repo).list()) == 1
    assert markdown.status == "proposed" and markdown.title == "Use PostgreSQL for orders"


def test_a_markdown_file_that_is_not_an_adr_is_an_error_when_named_directly(tmp_path, git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    main(["init"])
    readme = tmp_path / "README.md"
    readme.write_text("# Notes\n\nNothing here.\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["import", str(readme)]) == 1
    assert "not an ADR" in capsys.readouterr().err


def test_markdown_batch_can_drive_accept_and_triage_from_import(tmp_path, git_repo, monkeypatch, capsys):
    folder = md_folder(tmp_path)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    main(["init"])
    main(["import", str(folder)])
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    capsys.readouterr()
    assert main(["accept", "--from-import", str(folder), "--json"]) in (0, None)
    data = json.loads(capsys.readouterr().out)
    assert data["done"] == 2 and data["skipped"] == 2        # PostgreSQL + JUnit accepted; the two superseded ones skipped


# ------------------------------------------------------------------ the overlap index changes speed, never answers

def random_decisions(count, seed):
    rng = random.Random(seed)
    words = ["use", "redis", "kafka", "postgres", "cache", "orders", "billing", "queue", "events", "search", "for", "the"]
    areas = ["src/a", "src/a/b", "src/c", "src/*/x", "**/*.py", "src/c/d.py", "docs", "."]
    out = []
    for n in range(count):
        out.append(Decision(
            title=" ".join(rng.choice(words) for _ in range(rng.randint(2, 6))) + f" {n % 7}",
            summary="s", status=rng.choice(["accepted", "proposed", "superseded", "rejected"]),
            decided_by="x", decided_at="2026-01-01T00:00:00+00:00",
            scope=Scope(paths=[rng.choice(areas) for _ in range(rng.randint(0, 2))],
                        components=[rng.choice(["api", "Web", "db"])] if rng.random() < 0.3 else [])))
    return out


@pytest.mark.parametrize("seed", range(5))
def test_indexed_find_overlaps_equals_the_plain_scan(seed):
    decisions = random_decisions(120, seed)
    index = overlap.OverlapIndex(decisions)
    for probe in random_decisions(30, seed + 100):
        plain = overlap.find_overlaps(decisions, probe.scope.paths, probe.title, components=probe.scope.components)
        fast = overlap.find_overlaps(decisions, probe.scope.paths, probe.title, components=probe.scope.components,
                                     index=index)
        key = lambda r: ([(o.decision.id, o.reason) for o in r.overlaps],
                         [(d.decision.id, d.kind, d.similarity) for d in r.duplicates],
                         [(d.decision.id, d.kind) for d in r.superseded])
        assert key(plain) == key(fast)


# ------------------------------------------------------------------ triage waive speed

def test_triage_waive_of_twelve_hundred_proposals_takes_seconds(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    main(["init"])
    service = DecisionService(git_repo)
    techs = ["PostgreSQL", "MongoDB", "Redis", "Kafka"]
    service.propose_many([Decision(title=f"Use {techs[n % 4]} for area{n // 4} storage", summary=f"We use it for area{n // 4}.",
                                   scope=Scope(paths=[f"src/area{n // 4}"])) for n in range(1200)], actor=ASHA)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    capsys.readouterr()
    started = time.monotonic()
    code = main(["triage", "waive", "--query", "storage", "-m", "independent: legacy ADRs", "--json"])
    elapsed = time.monotonic() - started
    data = json.loads(capsys.readouterr().out)
    assert code in (0, None) and data["waived_pairs"] == 1800 and data["decisions"] == 1200
    assert elapsed < 12, f"triage waive took {elapsed:.1f}s (was ~20s)"
    # one journaled event; the pairs are still one edge file each (documented), each counted on its own
    assert len(list((git_repo / ".decisions" / "graph" / "edges").glob("edge_*.json"))) == 1800
    events = [e for e in service.journal.list_all() if e.note.startswith(service.BULK_WAIVER_MARK)]
    assert len(events) == 1 and len(events[0].edge_ids) == 1800

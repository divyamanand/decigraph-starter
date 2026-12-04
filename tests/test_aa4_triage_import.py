"""H41/H43 (AA4): a human waiver supersedes a non-counting edge; ADR boilerplate is not a shared subject; one bulk
waiver event for an import batch; import ignores status/approvals and documents its schema."""
import json

import pytest
from conftest import git
from test_y3_scope_and_triage import ASHA, BOT, Project, commit

from decigraph import Decision, Scope, review
from decigraph.cli import main
from decigraph.service import Actor

CARA = Actor.human("cara@example.com", name="Cara Diaz")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


# ------------------------------------------------------------------ (1) replace a non-counting edge

@pytest.mark.parametrize("first_linker", [BOT, ASHA])
def test_a_third_persons_waiver_replaces_a_non_counting_edge(project, first_linker):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=first_linker, note="independent: nope")
    assert [f.code for f in project.findings("triage_required")] == ["triage_required"]
    result = project.service.link(second.id, "related_to", first.id, actor=CARA, note="independent: different context")
    assert result.event is not None                         # not "Nothing to change."
    assert "replaces a non-counting link" in result.event.note
    assert project.findings("triage_required") == []
    # the journal keeps both events: the replacement is auditable
    events = [e for e in project.service.history(second.id) if e.action == "link"]
    assert len(events) == 2 and events[-1].actor.id == "cara@example.com"
    report = review.review(project.repo, "main", "HEAD")
    errors = [f for f in report.findings if f.level == "error" and f.code != "actor_commit_mismatch"]
    assert not errors, [(f.code, f.message) for f in errors]


def test_relinking_with_a_counting_edge_is_still_nothing_to_change(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=CARA, note="independent: ok")
    again = project.service.link(second.id, "related_to", first.id, actor=BEN, note="independent: ok")
    assert again.event is None


def test_the_proposer_cannot_replace_it_either(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=BOT, note="independent: x")
    again = project.service.link(second.id, "related_to", first.id, actor=ASHA, note="independent: y")
    assert again.event is None or any(w.code == "waiver_not_counted" for w in again.warnings)
    assert [f.code for f in project.findings("triage_required")] == ["triage_required"]


# ------------------------------------------------------------------ (2a) ADR prefixes and templated headings

def _adr(title, tool, what, status="Accepted"):
    return Decision(
        title=title, summary=f"We will use {tool} for {what}.",
        context=f"Status: {status}\n\n## Context\nWe need something for {what}.\n\n## Decision\nWe will use {tool}.\n\n"
                f"## Consequences\nWe must operate {tool}.",
        rationale="## Status\nAccepted\n## Context\n## Decision\n## Consequences", scope=Scope(paths=["docs/adr"]))


def _flagged(left, right):
    from decigraph import candidates
    return candidates.heuristic_checker([left], [right.model_copy(update={"status": "accepted"})], set())


@pytest.mark.parametrize("style", ["ADR-{n:03d} {what}", "ADR {n:04d}: {what}", "RFC-{n} {what}", "adr_{n:02d} - {what}"])
def test_adr_prefixes_and_template_headings_are_not_shared_subjects(style):
    data = [("Postgres", "orders"), ("Kafka", "events"), ("Redis", "sessions"), ("Terraform", "infrastructure")]
    decisions = [_adr(style.format(n=i + 1, what=what), tool, what) for i, (tool, what) in enumerate(data)]
    for i, left in enumerate(decisions):
        for right in decisions[i + 1:]:
            assert _flagged(left, right) == [], (left.title, right.title)


TOOLS = ["PostgreSQL", "MongoDB", "MySQL", "Cassandra"]


def _flood(project):
    project.add("Use Redis for caching", paths=["src/cache"])
    project.branch()
    return [project.add(f"Use {tool} for orders", paths=["src/orders"]) for tool in TOOLS]


def test_a_bulk_waiver_is_one_event_one_info_finding_and_binds_only_those_pairs(project):
    batch = _flood(project)
    assert len(project.findings("triage_required")) == 6                       # 4 decisions, 6 pairs
    result = project.service.waive_candidate_pairs([d.id for d in batch], actor=CARA, note="independent: legacy ADR import")
    assert result.event is not None and len(result.edges) == 6
    found = project.findings("triage_required", "bulk_triage_waiver")
    assert [f.code for f in found] == ["bulk_triage_waiver"] and found[0].level == "info" and found[0].count == 6
    # a pair that appears later still needs triage
    project.add("Use DynamoDB for orders", paths=["src/orders"])
    assert len(project.findings("triage_required")) == 4


def test_a_bulk_waiver_is_human_only_and_skips_pairs_the_waiver_proposed(project):
    from decigraph.service.errors import PolicyViolation
    batch = _flood(project)
    with pytest.raises(PolicyViolation):
        project.service.waive_candidate_pairs([d.id for d in batch], actor=BOT, note="independent: x")
    result = project.service.waive_candidate_pairs([d.id for d in batch], actor=ASHA, note="independent: x")
    assert result.event is None or not result.edges                            # the proposer cannot waive their own pairs
    assert len(project.findings("triage_required")) == 6


def test_a_bulk_waiver_needs_a_reason(project):
    from decigraph.service.errors import InvalidAction
    batch = _flood(project)
    with pytest.raises(InvalidAction):
        project.service.waive_candidate_pairs([d.id for d in batch], actor=CARA, note="  ")


def test_a_bulk_waiver_replaces_non_counting_edges_in_the_batch(project):
    batch = _flood(project)
    project.service.link(batch[0].id, "related_to", batch[1].id, actor=BOT, note="independent: bot says so")
    result = project.service.waive_candidate_pairs([d.id for d in batch], actor=CARA, note="independent: ok")
    assert len(result.edges) == 6
    assert project.findings("triage_required") == []


def test_cli_triage_waive_from_import_batch(project, monkeypatch, capsys):
    project.add("Use Redis for caching", paths=["src/cache"])
    project.branch()
    items = [{"title": f"Use {tool} for orders", "summary": "S", "scope": {"paths": ["src/orders"]}} for tool in TOOLS]
    batch = project.repo / "batch.json"
    batch.write_text(json.dumps(items), encoding="utf-8")
    monkeypatch.chdir(project.repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["import", str(batch)]) in (0, None)
    for decision in project.service.list():
        if decision.status == "proposed":
            project.service.accept(decision.id, actor=ASHA)
    assert len(project.findings("triage_required")) == 6
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    capsys.readouterr()
    code = main(["triage", "waive", "--from-import", str(batch), "-m", "independent: legacy import"])
    out = capsys.readouterr().out
    assert code in (0, None) and "6" in out
    found = project.findings("triage_required", "bulk_triage_waiver")
    assert [f.code for f in found] == ["bulk_triage_waiver"]


# ------------------------------------------------------------------ (3) import

def _run_import(project, monkeypatch, capsys, items, *flags):
    batch = project.repo / "legacy.json"
    batch.write_text(json.dumps(items), encoding="utf-8")
    monkeypatch.chdir(project.repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    capsys.readouterr()
    code = main(["import", str(batch), *flags])
    return code, capsys.readouterr()


def test_legacy_accepted_status_imports_as_proposed_and_keeps_the_original_author_and_date(project, monkeypatch, capsys):
    items = [{"id": "ADR-007", "title": "Use Kafka for events", "summary": "Events go through Kafka.",
              "status": "accepted", "author": "dana@old.example", "date": "2021-03-04",
              "approvals": [{"by": "human:lee@old.example"}], "decided_by": "lee@old.example"}]
    code, out = _run_import(project, monkeypatch, capsys, items)
    assert code in (0, None), out
    [decision] = project.service.list()
    assert decision.status == "proposed" and decision.approvals == [] and decision.decided_by is None
    assert decision.id.startswith("dec_") and len(decision.id) == 36
    assert "legacy:" in decision.context
    for part in ("id=ADR-007", "status=accepted", "author=dana@old.example", "date=2021-03-04", "lee@old.example"):
        assert part in decision.context, decision.context


def test_readable_ids_generate_stable_dec_ids_so_skip_existing_works(project, monkeypatch, capsys):
    items = [{"id": "ADR-001", "title": "Use Kafka for events", "summary": "S"}]
    _run_import(project, monkeypatch, capsys, items)
    first = project.service.list()[0].id
    code, out = _run_import(project, monkeypatch, capsys, items, "--skip-existing")
    assert code in (0, None) and [d.id for d in project.service.list()] == [first]


def test_unknown_field_error_lists_the_valid_fields(project, monkeypatch, capsys):
    code, out = _run_import(project, monkeypatch, capsys, [{"title": "Use Kafka", "summary": "S", "tittle2": "x"}])
    err = out.err
    assert code not in (0, None)
    assert "tittle2" in err and "Valid fields" in err and "title" in err and "scope" in err and "status" in err


def test_missing_summary_error_lists_the_valid_fields(project, monkeypatch, capsys):
    code, out = _run_import(project, monkeypatch, capsys, [{"title": "Use Kafka for events"}])
    assert code not in (0, None) and "Valid fields" in out.err


def test_import_help_documents_the_schema(capsys):
    with pytest.raises(SystemExit):
        main(["import", "--help"])
    out = capsys.readouterr().out
    for word in ("required: title, summary", "optional:", "id", "scope", "ignored", "legacy:", "proposed"):
        assert word in out


def test_real_conflicts_between_adr_documents_are_still_found():
    left = _adr("ADR-001 Use PostgreSQL for orders", "PostgreSQL", "orders")
    right = _adr("ADR-002 Use MongoDB for orders", "MongoDB", "orders")
    assert [f.code for f in _flagged(left, right)] == ["candidate_conflict"]

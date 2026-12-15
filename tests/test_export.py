import json
from decigraph import Alternative, Decision, DecisionService, Scope, export
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


def build(tmp_path):
    service = DecisionService(tmp_path)
    old = service.propose(Decision(title="Use MySQL", summary="First store"), actor=ASHA).decisions[0]
    service.accept(old.id, actor=ASHA)
    new = service.supersede(old.id, Decision(
        title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL.", context="MySQL hit JSON limits.",
        rationale="it handles JSON and partitioning well.", consequences=["Run a migration"],
        alternatives=[Alternative(name="Stay on MySQL", description="Keep things as they are", rejected_reason="JSON support is weak")],
        scope=Scope(paths=["src/db"])), actor=ASHA, note="scaling").decisions[0]
    service.comment(new.id, actor=BEN, text="Mind the connection pool")
    return service, old, new


def test_madr_export_follows_the_template(tmp_path):
    service, old, new = build(tmp_path)
    files = export.export_madr(service, tmp_path / "adr")
    assert [f.name for f in files] == ["0001-use-mysql.md", "0002-use-postgresql-for-orders.md"]
    text = files[1].read_text(encoding="utf-8")
    assert text.startswith('---\nstatus: "accepted"\ndate: ')
    assert 'decision-makers: ["Asha Rao"]' in text and 'consulted: ["Ben Okoro"]' in text
    for part in ("# Use PostgreSQL for orders", "## Context and Problem Statement\n\nMySQL hit JSON limits.",
                 "## Considered Options\n\n* Use PostgreSQL for orders\n* Stay on MySQL",
                 'Chosen option: "Use PostgreSQL for orders", because it handles JSON and partitioning well.',
                 "### Consequences\n\n* Run a migration", "### Stay on MySQL", "* Bad, because JSON support is weak",
                 f"* DeciGraph ID: {new.id}", "* Applies to: src/db", f"* Supersedes: Use MySQL ({old.id})"):
        assert part in text
    assert 'status: "superseded"' in files[0].read_text(encoding="utf-8")


def test_graph_payload_has_nodes_links_people_and_history(tmp_path):
    service, old, new = build(tmp_path)
    data = export.graph_payload(service)
    assert [n["title"] for n in data["nodes"]] == ["Use MySQL", "Use PostgreSQL for orders"]
    node = data["nodes"][1]
    assert [e["action"] for e in node["history"]] == ["supersede", "comment"]
    assert {p["name"]: p["roles"] for p in node["people"]} == {"Asha Rao": ["decider"], "Ben Okoro": ["commenter"]}
    assert data["edges"] == [{"id": data["edges"][0]["id"], "source": new.id, "target": old.id, "relation": "supersedes",
                              "directed": True, "note": "scaling", "created_by": "human:asha@example.com"}]
    assert [i["code"] for i in data["issues"]] == ["scope_path_missing"]
    json.dumps(data)


def test_html_export_embeds_the_data_safely(tmp_path):
    service, old, new = build(tmp_path)
    service.comment(new.id, actor=BEN, text="</script><script>alert(1)</script>")
    html = export.to_html(service)
    assert "/*__DECIGRAPH_DATA__*/null" not in html and "Use PostgreSQL for orders" in html
    assert "</script><script>alert(1)" not in html


def test_graph_impact_export_has_same_core_witness(tmp_path):
    service, old, new = build(tmp_path)
    dependent = service.propose(Decision(title="Consumer", summary="Uses the database"), actor=ASHA).decisions[0]
    service.link(dependent.id, "depends_on", new.id, actor=ASHA)
    result = export.graph_payload(service, impact_id=new.id)
    assert result["impact"] == service.impact(new.id).to_json()
    assert result["impact"]["dependency_next_hop"][dependent.id] == new.id
    assert "impact" not in export.graph_payload(service)
    assert "Decision impact" in export.to_html(service, result)


def test_export_uses_one_snapshot_and_excludes_concurrent_writer(tmp_path, monkeypatch):
    from threading import Event, Thread
    service = DecisionService(tmp_path)
    proposed = service.propose(Decision(title='Example', summary='s'), actor=ASHA).decisions[0]
    original = service._load
    started, finished = Event(), Event()
    def writer():
        started.set()
        DecisionService(tmp_path).accept(proposed.id, actor=BEN)
        finished.set()
    thread = Thread(target=writer)
    calls = []
    def load():
        calls.append(1)
        snapshot = original()
        thread.start()
        assert started.wait(5)
        assert not finished.wait(.1), 'writer crossed the locked snapshot boundary'
        return snapshot
    monkeypatch.setattr(service, '_load', load)
    try:
        data = export.graph_payload(service, impact_id=proposed.id)
    finally:
        thread.join(timeout=5)
    assert finished.is_set() and calls == [1]
    assert data['nodes'][0]['status'] == data['impact']['statuses'][proposed.id] == 'proposed'
    assert [e['action'] for e in data['nodes'][0]['history']] == ['propose']
    assert DecisionService(tmp_path).get(proposed.id).status == 'accepted'


def test_export_surfaces_journal_mismatch(tmp_path):
    service, _, new = build(tmp_path)
    path = service.decisions.path_for(new.id)
    path.write_text(path.read_text(encoding='utf-8').replace('Use PostgreSQL for orders', 'Forbid PostgreSQL for orders'),
                    encoding='utf-8')
    data = export.graph_payload(service, impact_id=new.id)
    assert any(i['code'] == 'journal_mismatch' and i['decision_ids'] == [new.id] for i in data['issues'])

from types import SimpleNamespace as Record

from decigraph.graph.review_impact import review_impact


def record(status="accepted", text="same", paths=()):
    return Record(status=status, text_digest=lambda: text,
                  scope=Record(paths=list(paths), components=[]))


def edge(source, target, relation="depends_on"):
    return Record(source_id=source, target_id=target, relation=relation)


def test_retiring_dependency_flags_direct_and_transitive_dependents():
    before = {"db": record(paths=["src/db"]), "api": record(), "app": record(), "other": record()}
    after = {**before, "db": record("superseded", paths=["src/db"])}
    edges = {"e1": edge("api", "db"), "e2": edge("app", "api")}
    result = review_impact(before, edges, after, edges)
    assert result.changed_subjects == ["db"]
    assert result.dependent_revalidation == ["api", "app"]
    assert result.path("app", after=True) == ["app", "api", "db"]
    assert result.unavailable_dependencies == [
        {"decision_id": "api", "target_id": "db", "edge_id": "e1", "target_status": "superseded"}]
    assert result.potentially_affected_paths == ["src/db"]


def test_removed_links_use_before_snapshot_not_a_union():
    before = {"a": record(), "b": record(), "c": record()}
    after = {**before, "a": record(text="changed")}
    previous = {"e1": edge("b", "a")}
    current = {"e2": edge("c", "b")}
    result = review_impact(before, previous, after, current)
    assert result.changed_subjects == ["a", "b", "c"]
    assert result.path("c", after=False) == ["c"]
    assert result.path("c", after=True) == ["c"]


def test_conflict_is_not_transitively_propagated():
    records = {name: record() for name in "abc"}
    before = {"dep": edge("c", "a")}
    after = {**before, "conflict": edge("a", "b", "conflicts_with")}
    result = review_impact(records, before, records, after)
    assert result.changed_subjects == []
    assert result.dependent_revalidation == []
    assert result.conflict_revalidation == ["a", "b"]


def test_removed_subject_with_dangling_edge():
    before = {"a": record(), "b": record(), "c": record()}
    after = {"b": before["b"], "c": before["c"]}
    edges = {"e1": edge("b", "a"), "e2": edge("c", "b")}
    result = review_impact(before, edges, after, edges)
    assert result.path("c", after=False) == ["c", "b", "a"]
    assert result.path("c", after=True) is None
    assert result.unavailable_dependencies[0]["target_status"] == "missing"


def test_no_semantic_change_and_long_chain():
    unchanged = {"a": record()}
    assert review_impact(unchanged, {}, unchanged, {}).changed_subjects == []
    ids = [f"{n:05d}" for n in range(10000)]
    before = {n: record() for n in ids}
    after = {**before, ids[-1]: record(text="changed")}
    edges = {a: edge(a, b) for a, b in zip(ids, ids[1:])}
    result = review_impact(before, edges, after, edges)
    assert len(result.dependent_revalidation) == len(ids) - 1
    assert result.path(ids[0], after=True) == ids


def test_unchanged_conflict_is_revalidated_when_a_subject_changes():
    before = {"a": record(), "b": record(paths=["src/b"]), "c": record()}
    after = {**before, "a": record(text="changed")}
    edges = {"conflict": edge("a", "b", "conflicts_with"), "dependent": edge("c", "b")}
    result = review_impact(before, edges, after, edges)
    assert result.changed_subjects == ["a"]
    assert result.conflict_revalidation == ["a", "b"]
    assert result.dependent_revalidation == []
    assert result.potentially_affected_paths == ["src/b"]


def test_acceptance_rechecks_existing_retired_prerequisite():
    before = {'a': record('proposed'), 'b': record('deprecated')}
    after = {**before, 'a': record('accepted')}
    edges = {'dep': edge('a', 'b')}
    assert review_impact(before, edges, after, edges).unavailable_dependencies == [
        {'decision_id': 'a', 'target_id': 'b', 'edge_id': 'dep', 'target_status': 'deprecated'}]


def test_show_all_includes_every_impact_row_even_with_few_findings():
    from decigraph.review import ReviewReport, to_markdown

    before = {name: record() for name in ("store", "api", "batch", "web")}
    after = {**before, "store": record("deprecated")}
    links = {name: edge(name, "store") for name in ("api", "batch", "web")}
    report = ReviewReport("main", "HEAD", impact=review_impact(before, links, after, links))
    assert to_markdown(report, max_rows=1).count("Revalidate explicit dependency:") == 1
    full = to_markdown(report, show_all=True)
    assert full.count("Revalidate explicit dependency:") == 3
    assert "more; use --format json" not in full

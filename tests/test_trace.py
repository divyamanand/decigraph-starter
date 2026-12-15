"""From a line of code to the decisions behind it."""
from decigraph import Decision, DecisionService, Scope, serialize, trace
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = ("Ben Okoro", "ben@example.com")


def accepted(service, title, **scope):
    d = service.propose(Decision(title=title, summary="S", scope=Scope(**scope)), actor=ASHA).decisions[0]
    return service.accept(d.id, actor=ASHA).decisions[0]


def commit(repo, message, author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, author=author)
    return git(repo, "rev-parse", "HEAD").strip()


def test_lines_map_to_decisions_through_commit_trailers(git_repo):
    service = DecisionService(git_repo)
    store, retry, idem = (accepted(service, t) for t in ("Use PostgreSQL", "Retry with backoff", "Idempotency keys"))
    layer = accepted(service, "Layered architecture", paths=["src"])
    (git_repo / "src").mkdir()
    target = git_repo / "src" / "pay.py"
    target.write_text("import db\n\n\ndef pay():\n    pass\n", encoding="utf-8")
    first = commit(git_repo, f"Add payments\n\nDecision: {store.id}")
    target.write_text("import db\n\n\ndef pay():\n    retry()\n    key()\n", encoding="utf-8")
    second = commit(git_repo, f"Harden payments\n\nDecision: {retry.short_id}\nDecision: {idem.short_id} (see thread)", author=BEN)

    found = trace.trace_file(service, "src/pay.py")
    assert found.tracked and [a.decision.id for a in found.file_decisions] == [layer.id]
    assert [(s.start, s.end, s.commit, s.decision_ids) for s in found.segments] == [
        (1, 4, first, [store.id]), (5, 6, second, [retry.id, idem.id])]
    assert (found.at_line(5).author, found.at_line(5).email) == BEN
    line = serialize.line_trace(found, 6)
    assert [d["title"] for d in line["line_decisions"]] == ["Retry with backoff", "Idempotency keys"]
    assert [d["title"] for d in line["file_decisions"]] == ["Layered architecture"]
    assert line["commit"]["summary"] == "Harden payments"
    assert trace.trace_file(service, git_repo / "src" / "pay.py").path == "src/pay.py"      # absolute paths work


def test_recorded_implementation_commits_count_too(git_repo):
    service = DecisionService(git_repo)
    d = accepted(service, "Use PostgreSQL")
    (git_repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    sha = commit(git_repo, "No trailer here")
    assert trace.trace_file(service, "a.py").segments[0].decision_ids == []
    service.implement(d.id, actor=ASHA, commits=[sha[:10]])
    assert trace.trace_file(service, "a.py").segments[0].decision_ids == [d.id]


def test_unknown_reference_uncommitted_lines_and_untracked_files(git_repo):
    service = DecisionService(git_repo)
    d = accepted(service, "Use PostgreSQL", paths=["new.py"])
    (git_repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    commit(git_repo, "Add a\n\nDecision: dec_deadbeef")
    found = trace.trace_file(service, "a.py")
    assert (found.segments[0].decision_ids, found.segments[0].unresolved) == ([], ["dec_deadbeef"])
    (git_repo / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    edited = serialize.line_trace(trace.trace_file(service, "a.py"), 2)
    assert edited["commit"]["commit"] is None and edited["line_decisions"] == []
    (git_repo / "new.py").write_text("z = 3\n", encoding="utf-8")
    fresh = trace.trace_file(service, "new.py")
    assert not fresh.tracked and fresh.segments == [] and [a.decision.id for a in fresh.file_decisions] == [d.id]
    assert serialize.file_trace(fresh)["segments"] == []


def test_preloaded_trace_does_not_fingerprint_path_index(git_repo, monkeypatch):
    from decigraph import path_index
    service = DecisionService(git_repo)
    decision = accepted(service, "Database", paths=["src/db"])
    def unexpected_scan(*args):
        raise AssertionError("A preloaded trace must not scan the path index")
    monkeypatch.setattr(path_index, "fingerprint", unexpected_scan)
    result = trace.trace_file(service, "src/db/file.py")
    assert [item.decision.id for item in result.file_decisions] == [decision.id]

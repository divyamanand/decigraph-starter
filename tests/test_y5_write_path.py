"""H15: a write reads only what it touches (journal head index, metadata index, incremental cache saves)."""
import json
import shutil

import pytest

from decigraph import Decision, DecisionService, Scope, index_cache, journal_index, meta_index
from decigraph.repositories import filesystem, markdown
from decigraph.service import Actor
from scale_repo import generate

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


@pytest.fixture
def repo(tmp_path):
    ids = generate(tmp_path, 120, commit=False)
    return tmp_path, ids


def scan_heads(service, ids):
    return {i: service.journal.scan_previous_hash(i) for i in ids}


def index_heads(service, ids):
    return {i: service.journal.previous_hash(i) for i in ids}


def test_head_index_answers_exactly_what_the_scan_answers(repo):
    root, ids = repo
    service = DecisionService(root)
    assert index_heads(service, ids) == scan_heads(service, ids) and None not in index_heads(service, ids).values()
    assert service.journal.previous_hash("dec_" + "0" * 32) is None
    service.comment(ids[1], actor=ASHA, text="a note")                      # a new event is picked up without a rescan
    assert index_heads(service, ids) == scan_heads(service, ids)


def test_a_head_that_does_not_check_out_falls_back_to_the_scan(repo):
    root, ids = repo
    service = DecisionService(root)
    index_heads(service, ids)
    state = journal_index.for_directory(service.journal.storage_dir)
    file = state.file
    raw = json.loads(file.read_text(encoding="utf-8"))
    names = sorted(raw["files"])
    raw["heads"][ids[0]] = names[-1]                                         # another decision's event
    raw["heads"][ids[1]] = "20260101T000000000000Z_missing.json"             # a file that is not there
    file.write_text(json.dumps(raw), encoding="utf-8")
    assert index_heads(service, ids) == scan_heads(service, ids)
    file.write_text("{ not json", encoding="utf-8")
    assert index_heads(service, ids) == scan_heads(service, ids)


def test_a_rewritten_or_removed_event_file_makes_the_index_rebuild(repo):
    root, ids = repo
    service = DecisionService(root)
    index_heads(service, ids)
    journal = service.journal.storage_dir
    newest = sorted(journal.glob("*.json"))[-1]
    victim = json.loads(newest.read_text(encoding="utf-8"))["decision_ids"][0]
    newest.unlink()
    assert service.journal.previous_hash(victim) == service.journal.scan_previous_hash(victim)
    other = sorted(journal.glob("*.json"))[-1]
    other.write_text(other.read_text(encoding="utf-8").replace('"action": "accept"', '"action": "propose"'), encoding="utf-8")
    assert index_heads(service, ids) == scan_heads(service, ids)


def test_no_cache_gives_the_same_chain(repo, monkeypatch):
    root, ids = repo
    service = DecisionService(root)
    cached = index_heads(service, ids)
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", "1")
    assert index_heads(service, ids) == cached


class Counter:
    def __init__(self, monkeypatch):
        self.parsed = 0
        original = markdown.parse_markdown

        def counting(text):
            self.parsed += 1
            return original(text)
        for module in (markdown, filesystem):
            monkeypatch.setattr(module, "parse_markdown", counting)


def test_writes_parse_only_the_decisions_they_touch(repo, monkeypatch):
    root, ids = repo
    service = DecisionService(root)
    first = service.propose(Decision(title="Warm up the indexes", summary="s", scope=Scope(paths=["src/zzz/"])), actor=ASHA)
    counter = Counter(monkeypatch)
    monkeypatch.setattr(DecisionService, "_load", lambda self: pytest.fail("a write must not load every decision"))
    service = DecisionService(root)
    target = service.propose(Decision(title="Another choice entirely", summary="s", scope=Scope(paths=["src/yyy/"])),
                             actor=ASHA).decisions[0]
    service.comment(target.id, actor=BEN, text="hello")
    service.accept(target.id, actor=BEN)
    service.amend(first.decisions[0].id, actor=ASHA, summary="reworded")
    assert counter.parsed <= 8, counter.parsed                              # the touched files (and the new ones), not 120


def test_the_overlap_hint_after_a_propose_does_not_read_every_decision(repo, monkeypatch):
    root, ids = repo
    service = DecisionService(root)
    saved = service.propose(Decision(title="Billing change", summary="s", scope=Scope(paths=["src/billing/mod1/"])),
                            actor=ASHA).decisions[0]
    service.overlaps_for(saved)                                               # warm
    counter = Counter(monkeypatch)
    monkeypatch.setattr(DecisionService, "_load", lambda self: pytest.fail("must not load every decision"))
    report = DecisionService(root).overlaps_for(saved)
    assert report.overlaps and counter.parsed <= 12, counter.parsed
    monkeypatch.undo()
    full = DecisionService(root)
    decisions, _ = full._load()
    from decigraph import overlap
    expected = overlap.find_overlaps(decisions, saved.scope.paths, saved.title, components=saved.scope.components,
                                     exclude_id=saved.id, new=saved, limit=overlap.MAX_OVERLAPS)
    assert [(o.decision.id, o.reason, o.why) for o in report.overlaps] == [(o.decision.id, o.reason, o.why) for o in expected.overlaps]
    assert [d.decision.id for d in report.duplicates] == [d.decision.id for d in expected.duplicates]


def test_an_unreadable_file_still_blocks_a_write_and_is_named(repo):
    from decigraph.service import RepositoryUnreadable
    root, ids = repo
    service = DecisionService(root)
    service.propose(Decision(title="Warm up the indexes", summary="s"), actor=ASHA)
    bad = service.decisions.path_for("dec_" + "1" * 32)
    bad.write_text("<<<<<<< HEAD\n", encoding="utf-8")
    with pytest.raises(RepositoryUnreadable) as info:
        service.propose(Decision(title="Blocked by the bad file", summary="s"), actor=ASHA)
    assert info.value.paths == [bad]
    bad.unlink()
    service.propose(Decision(title="Fine again", summary="s"), actor=ASHA)


def test_graph_index_after_incremental_writes_equals_a_full_rebuild(repo):
    root, ids = repo
    service = DecisionService(root)
    saved = service.propose(Decision(title="Index me", summary="s", scope=Scope(paths=["src/x/"])), actor=ASHA).decisions[0]
    service.link(saved.id, "related_to", ids[2], actor=ASHA)
    service.accept(saved.id, actor=BEN)
    path = root / ".decisions" / "graph" / "index" / "graph.json"
    def content():
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("generated_at", None)
        return data
    incremental = content()
    service._builder.build()
    assert content() == incremental and len(incremental["nodes"]) == 121


# ------------------------------------------------------------------ the parse cache saves incrementally

def test_cache_saves_append_instead_of_rewriting(tmp_path, monkeypatch):
    monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path / "c"))
    index_cache.reset()
    texts = [markdown.render_markdown(Decision(title=f"Choice {n}", summary="s")) for n in range(4)]
    for text in texts[:3]:
        index_cache.parse_decision(tmp_path, text)
    index_cache.flush(tmp_path)
    file = index_cache.open_cache(tmp_path, "decision").path
    before = file.read_bytes()
    index_cache.parse_decision(tmp_path, texts[3])
    index_cache.flush(tmp_path)
    after = file.read_bytes()
    assert after.startswith(before) and after.count(b"\n") == before.count(b"\n") + 1
    index_cache.reset()
    assert index_cache.open_cache(tmp_path, "decision").misses == 0
    for text in texts:
        index_cache.parse_decision(tmp_path, text)
    assert index_cache.open_cache(tmp_path, "decision").misses == 0         # every entry survived the appends


def test_a_torn_cache_line_only_costs_a_reparse(tmp_path, monkeypatch):
    monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path / "c"))
    index_cache.reset()
    texts = [markdown.render_markdown(Decision(title=f"Choice {n}", summary="s")) for n in range(3)]
    for text in texts:
        index_cache.parse_decision(tmp_path, text)
    index_cache.flush(tmp_path)
    file = index_cache.open_cache(tmp_path, "decision").path
    lines = file.read_text(encoding="utf-8").splitlines()
    file.write_text("\n".join([lines[0], lines[1], lines[2][:40], lines[3]]) + "\n", encoding="utf-8")
    index_cache.reset()
    for text in texts:
        index_cache.parse_decision(tmp_path, text)
    assert index_cache.open_cache(tmp_path, "decision").misses == 1


def test_stale_entries_are_dropped_only_when_enough_are_dead(tmp_path, monkeypatch):
    monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path / "c"))
    index_cache.reset()
    texts = [markdown.render_markdown(Decision(title=f"Choice {n}", summary="s")) for n in range(8)]
    for text in texts:
        index_cache.parse_decision(tmp_path, text)
    index_cache.flush(tmp_path)
    index_cache.reset()
    index_cache.parse_decision(tmp_path, texts[0])                           # 7 of 8 now unused
    index_cache.flush(tmp_path, prune=True)
    index_cache.reset()
    cache = index_cache.open_cache(tmp_path, "decision")
    assert len(cache.entries) == 1

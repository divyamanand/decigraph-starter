"""Optimized cache serialization preserves the streaming format and atomic updates."""
import io
import json

import pytest

from decigraph import journal_index, meta_index


@pytest.mark.parametrize("kind", ["meta", "journal"])
def test_cache_encoding_and_failed_replacement(tmp_path, monkeypatch, kind):
    def new_index():
        if kind == "journal":
            return journal_index.JournalIndex(tmp_path, tmp_path)
        return meta_index.MetaIndex(tmp_path, tmp_path)

    index = new_index()
    if kind == "journal":
        index.files = {"例.json": "8:4"}
        index.recorded = {"a": ["例.json", "hash"]}
        index.heads = {"a": "例.json"}
    else:
        index.rows = {"a": meta_index.Row("1:2", "a", title="βeta 🪐", paths=["a/b"]),
                      "b": meta_index.Row("2:3", "b", bad=True)}
    index._save()
    original = index.file.read_text(encoding="utf-8")
    stream = io.StringIO()
    json.dump(json.loads(original), stream, separators=(",", ":"), ensure_ascii=kind == "journal")
    assert original == stream.getvalue()
    restored = new_index()
    restored._load()
    if kind == "journal":
        assert (restored.files, restored.heads, restored.recorded) == (index.files, index.heads, index.recorded)
        index.files.clear()
    else:
        assert restored.rows == index.rows
        index.rows.clear()

    def fail(*args):
        raise OSError("simulated failed cache replacement")

    with monkeypatch.context() as patch:
        patch.setattr("os.replace", fail)
        index._save()
    assert index.file.read_text(encoding="utf-8") == original
    assert not list(index.file.parent.glob(".*.tmp"))

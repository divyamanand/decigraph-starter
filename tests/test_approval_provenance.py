"""Phase 1.1 C-01: approvals must be evidence of the actual approved content."""
import json
import subprocess

import pytest

from conftest import git
from decigraph import DecisionService, review
from decigraph.cli import main
from decigraph.integrity import content_hash
from decigraph.repositories.markdown import parse_markdown, render_markdown
from test_aa1_merge_repair import ASHA, BEA, CAL, CONFIG, on_branch, setup_repo


def commit_as(root, message, actor):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message, author=(actor.name, actor.id))


def rewrite_output(root, identifier, actions):
    """Rewrite the current file and only the new output events, leaving prior votes intact."""
    path = DecisionService(root).decisions.path_for(identifier)
    decision = parse_markdown(path.read_text(encoding="utf-8"))
    changed = decision.model_copy(update={"title": "Forbid Redis for caching"})
    changed.approvals = [s.model_copy(update={"content_hash": changed.text_digest()}) for s in changed.approvals]
    text = render_markdown(changed)
    path.write_text(text, encoding="utf-8", newline="\n")
    for path in (root / ".decisions" / "journal").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["event_id"] not in actions:
            continue
        for change in data["changes"]:
            if change["record_id"] == identifier:
                change["after_hash"] = content_hash(text)
                # The author of the new vote can change their own evidence as well.
                if change.get("vote"):
                    change["vote"]["digest"] = changed.text_digest()
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def assert_rejected(root, identifier, tmp_path, base="main"):
    report = review.review(root, base, "HEAD")
    assert any(f.code == "accepted_without_quorum" and identifier in f.decision_ids for f in report.findings), report.findings
    clone = tmp_path / (root.name + "-fresh")
    subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True, capture_output=True)
    result = review.verify_worktree(clone)
    assert any(i.code == "accepted_without_quorum" and identifier in i.decision_ids for i in result.issues), result.issues


@pytest.mark.parametrize("legacy_first_vote", [False, True])
def test_linear_vote_cannot_be_rebound_to_new_text(git_repo, monkeypatch, legacy_first_vote):
    root = git_repo
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-18T10:05:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-18T10:05:00Z")
    _, identifier = setup_repo(root, monkeypatch, config=CONFIG)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-20T11:00:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-20T11:00:00Z")
    one = on_branch(root, "one", 0)
    first = one.approve(identifier, actor=BEA).event
    if legacy_first_vote:
        path = one.journal.path_for(first)
        data = json.loads(path.read_text(encoding="utf-8"))
        for change in data["changes"]:
            change.pop("vote", None)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit_as(root, "first approval", BEA)
    second = one.approve(identifier, actor=CAL).event
    rewrite_output(root, identifier, {second.event_id})
    commit_as(root, "second approval and changed text", CAL)
    assert_rejected(root, identifier, root.parent, base="HEAD~1")


def test_merge_repair_cannot_rebind_two_earlier_votes(git_repo, monkeypatch):
    root = git_repo
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-18T10:05:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-18T10:05:00Z")
    _, identifier = setup_repo(root, monkeypatch, config=CONFIG)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-20T11:00:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-20T11:00:00Z")
    for name, actor, offset in [("one", BEA, 0), ("two", CAL, 30)]:
        one = on_branch(root, name, offset)
        one.approve(identifier, actor=actor)
        commit_as(root, name, actor)
    git(root, "merge", "-q", "--no-edit", "one")
    assert main(["repair"]) == 0
    merges = {e.event_id for e in DecisionService(root).history(identifier) if e.action == "merge"}
    assert merges
    rewrite_output(root, identifier, merges)
    commit_as(root, "rewritten merge output", ASHA)
    assert_rejected(root, identifier, root.parent)


def test_legacy_vote_with_exact_historical_record_still_counts(git_repo, monkeypatch):
    root = git_repo
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-18T10:05:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-18T10:05:00Z")
    _, identifier = setup_repo(root, monkeypatch, config=CONFIG)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-20T11:00:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-20T11:00:00Z")
    one = on_branch(root, "one", 0)
    first = one.approve(identifier, actor=BEA).event
    path = one.journal.path_for(first)
    data = json.loads(path.read_text(encoding="utf-8"))
    for change in data["changes"]:
        change.pop("vote", None)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit_as(root, "legacy first approval", BEA)
    one.approve(identifier, actor=CAL)
    commit_as(root, "second approval", CAL)
    clone = root.parent / (root.name + "-fresh")
    subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True, capture_output=True)
    assert not [i for i in review.verify_worktree(clone).issues if i.level == "error"]
    assert not [f for f in review.review(root, "main", "HEAD").findings if f.level == "error"]

"""X5: forked chains are info; `decigraph repair` re-links them; review and verify agree on merged trees."""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
BEN_GIT = ("Ben Okoro", "ben@example.com")


def commit(repo, message, author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def codes(report, *wanted):
    return sorted((f.code, f.level) for f in report.findings if f.code in wanted)


GRAPH = ("hash_mismatch", "chain_broken", "chain_forked", "relink_unjustified", "unjournaled_change",
         "policy_violation", "event_out_of_order")


def merged_after_accept_vs_reject(repo, keep):
    """main has Asha's accept; the PR branch has Ben's (newer) reject; merge main into the PR and keep a side.

    keep="reject" keeps the PR branch's file (the newest event wins: consistent); keep="accept" keeps main's
    file (the older event: the merged file matches no newest event).
    """
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = DecisionService(repo).propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                                       actor=ASHA).decisions[0]
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "side")
    DecisionService(repo).accept(pg.id, actor=ASHA)
    commit(repo, "accept")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "side")
    git(repo, "checkout", "-q", "-b", "pr", "HEAD~1")
    DecisionService(repo).reject(pg.id, actor=BEN, reason="no")
    commit(repo, "reject", author=BEN_GIT)
    merge = subprocess.run(["git", "-C", str(repo), "merge", "main", "-m", "merge main"], capture_output=True, text=True)
    assert merge.returncode != 0, "the two decisions must conflict in git"
    git(repo, "checkout", "--ours" if keep == "reject" else "--theirs", f".decisions/decisions/{pg.id}.md")
    commit(repo, "resolve")
    return pg


def verify_codes(repo):
    return sorted((i.code, i.level) for i in review.verify_worktree(repo).issues if i.code in GRAPH)


def test_chain_forked_is_info_in_review_and_verify(git_repo):
    merged_after_accept_vs_reject(git_repo, "reject")
    assert verify_codes(git_repo) == [("chain_forked", "info")]
    report = review.review(git_repo, "main", "HEAD")
    assert codes(report, *GRAPH) == [("chain_forked", "info")]
    for tier in ("errors", "conflicts", "warnings", "tamper"):
        assert not report.failed(tier)


def test_review_and_verify_agree_when_the_merge_kept_the_older_side(git_repo):
    merged_after_accept_vs_reject(git_repo, "accept")
    assert ("hash_mismatch", "error") in verify_codes(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert ("hash_mismatch", "error") in codes(report, *GRAPH)       # review used to pass this silently
    assert report.failed("errors")


def test_repair_relinks_and_both_checks_pass(git_repo, monkeypatch, capsys):
    pg = merged_after_accept_vs_reject(git_repo, "accept")
    monkeypatch.chdir(git_repo)
    keep = ["--keep-over-rejection", pg.id]          # keeping the accepted file over Ben's reject must be named
    assert main(["repair"]) == 1                     # plain repair refuses to reverse a person's reject silently
    assert "--keep-over-rejection" in capsys.readouterr().out
    assert main(["repair", "--dry-run"]) == 0        # a dry run only prints the plan (the refusal)
    assert "refuse" in capsys.readouterr().out
    assert main(["repair", "--dry-run", *keep]) == 0
    assert "relink" in capsys.readouterr().out.lower()
    assert ("hash_mismatch", "error") in verify_codes(git_repo)                  # dry run changed nothing
    assert main(["repair", *keep]) == 0
    assert verify_codes(git_repo) == []                                            # the relink settled the fork
    commit(git_repo, "repair")
    report = review.review(git_repo, "main", "HEAD")
    assert [c for c in codes(report, *GRAPH) if c[1] == "error"] == []
    assert not report.failed("errors")
    text = (git_repo / ".decisions" / "decisions" / f"{pg.id}.md").read_text(encoding="utf-8")
    assert "status: accepted" in text                                              # the kept side stays
    assert main(["repair"]) == 0 and "nothing to repair" in capsys.readouterr().out.lower()


def test_repair_refuses_a_hand_edited_file(git_repo, monkeypatch, capsys):
    pg = merged_after_accept_vs_reject(git_repo, "reject")
    path = git_repo / ".decisions" / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use PostgreSQL always"), encoding="utf-8")
    monkeypatch.chdir(git_repo)
    before = sorted(p.name for p in (git_repo / ".decisions" / "journal").iterdir())
    assert main(["repair"]) == 1
    assert "matches none" in capsys.readouterr().err
    assert sorted(p.name for p in (git_repo / ".decisions" / "journal").iterdir()) == before


def test_repair_refuses_an_unforked_decision(git_repo, monkeypatch, capsys):
    (git_repo / ".decisions").mkdir()
    pg = DecisionService(git_repo).propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "base")
    path = git_repo / ".decisions" / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use Mongo"), encoding="utf-8")
    monkeypatch.chdir(git_repo)
    assert main(["repair"]) == 1
    assert "not forked" in capsys.readouterr().err


def test_repair_that_decides_between_accept_and_reject_is_for_people_only(git_repo, monkeypatch, capsys):
    merged_after_accept_vs_reject(git_repo, "accept")
    monkeypatch.chdir(git_repo)
    named = next((git_repo / ".decisions" / "decisions").glob("dec_*.md")).stem
    assert main(["repair", "--as-agent", "bot1", "--keep-over-rejection", named]) == 1
    assert "human" in capsys.readouterr().err.lower()
    assert ("hash_mismatch", "error") in verify_codes(git_repo)


def test_a_hand_written_relink_on_an_unforked_decision_is_an_error(git_repo):
    (git_repo / ".decisions").mkdir()
    pg = DecisionService(git_repo).propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    path = git_repo / ".decisions" / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use Mongo"), encoding="utf-8")
    write_event(git_repo, pg.id, after_hash=hash_of(path), action="relink", actor=ASHA,
                before_status="proposed", after_status="proposed")
    commit(git_repo, "bless")
    report = review.review(git_repo, "main", "HEAD")
    assert ("relink_unjustified", "error") in codes(report, *GRAPH)
    assert ("relink_unjustified", "error") in verify_codes(git_repo)


def test_a_relink_naming_a_file_no_branch_wrote_is_an_error(git_repo, monkeypatch):
    pg = merged_after_accept_vs_reject(git_repo, "reject")
    path = git_repo / ".decisions" / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use PostgreSQL always"), encoding="utf-8")
    # A forger bypasses the service and chooses a specific sibling explicitly.
    journal = DecisionService(git_repo).journal
    parent = next(e for e in journal.list_all() if e.action == "reject")
    write_event(git_repo, pg.id, after_hash=hash_of(path), action="relink", actor=ASHA,
                prev_hash=hash_of(journal.path_for(parent)),
                before_status="rejected", after_status="rejected")
    commit(git_repo, "forged repair")
    assert ("relink_unjustified", "error") in codes(review.review(git_repo, "main", "HEAD"), *GRAPH)


def test_repair_rejects_stale_plan_without_writing(git_repo):
    from decigraph import repair
    from decigraph.service.errors import InvalidAction
    from decigraph.service.policy import DecisionPolicy

    pg = merged_after_accept_vs_reject(git_repo, "accept")
    items = repair.plan(git_repo, keep_over_rejection=(pg.id,))
    assert any(item.action == "relink" for item in items)
    base = git_repo / ".decisions"
    before = {p.name: p.read_bytes() for p in (base / "journal").glob("*.json")}
    path = base / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Unjournaled change"),
                    encoding="utf-8")
    with pytest.raises(InvalidAction, match="stale"):
        repair.apply(git_repo, items, ASHA, DecisionPolicy.load(base))
    assert {p.name: p.read_bytes() for p in (base / "journal").glob("*.json")} == before


def test_repair_rejects_duplicate_plan_items_without_writing(git_repo):
    from decigraph import repair
    from decigraph.service.errors import InvalidAction
    from decigraph.service.policy import DecisionPolicy

    pg = merged_after_accept_vs_reject(git_repo, "accept")
    items = repair.plan(git_repo, keep_over_rejection=(pg.id,))
    item = next(item for item in items if item.action == "relink")
    base = git_repo / ".decisions"
    before = {p.name: p.read_bytes() for p in (base / "journal").glob("*.json")}
    with pytest.raises(InvalidAction, match="duplicate"):
        repair.apply(git_repo, [item, item], ASHA, DecisionPolicy.load(base))
    assert {p.name: p.read_bytes() for p in (base / "journal").glob("*.json")} == before


@pytest.mark.parametrize("backward_clock", [False, True])
def test_repair_joins_exact_tips_and_allows_later_write(git_repo, backward_clock):
    from decigraph import repair
    from decigraph.integrity import file_hash
    from decigraph.service.errors import InvalidAction
    from decigraph.service.policy import DecisionPolicy

    pg = merged_after_accept_vs_reject(git_repo, "accept")
    svc = DecisionService(git_repo)
    with pytest.raises(InvalidAction, match="ambiguous"):
        svc.journal.previous_hash(pg.id)
    base = git_repo / ".decisions"
    items = repair.plan(git_repo, keep_over_rejection=(pg.id,))
    item = next(item for item in items if item.action == "relink")
    # Derive the expected frontier from raw event bytes, independently of the
    # production graph and regardless of timestamps.
    rows = [(file_hash(p), json.loads(p.read_text(encoding="utf-8")))
            for p in (base / "journal").glob("*.json")]
    hashes = {digest for digest, event in rows if event["decision_ids"] == [pg.id]}
    followed = {event["prev_hash"] for _, event in rows if event["prev_hash"]}
    expected = hashes - followed
    assert len(expected) == 2
    stamp = min(event.timestamp for event in svc.journal.list_all()) - timedelta(hours=1) if backward_clock else None
    [joined] = repair.apply(git_repo, items, ASHA, DecisionPolicy.load(base), now=stamp)
    if stamp is not None:
        assert joined.timestamp == stamp
    assert set(joined.join_parents) == expected
    assert joined.prev_hash in expected
    joined_hash = file_hash(svc.journal.path_for(joined))
    assert svc.journal.previous_hash(pg.id) == joined_hash
    assert svc.journal.scan_previous_hash(pg.id) == joined_hash
    comment = svc.comment(pg.id, actor=ASHA, text="After repair").event
    assert comment.prev_hash == joined_hash
    assert review.verify_worktree(git_repo).ok
    assert repair.plan(git_repo, acknowledge=True) == []


def test_forged_join_cannot_authorize_next_event(git_repo):
    from decigraph.integrity import file_hash
    from decigraph.service.errors import InvalidAction
    from decigraph.service.journal import JournalEvent, RecordChange, serialize_event

    pg = merged_after_accept_vs_reject(git_repo, "accept")
    svc = DecisionService(git_repo)
    rows = [(file_hash(svc.journal.path_for(event)), event) for event in svc.journal.list_all()]
    accepted = next((digest, event) for digest, event in rows if event.action == "accept")
    rejected = next((digest, event) for digest, event in rows if event.action == "reject")
    change = next(c for c in accepted[1].changes if c.record_id == pg.id)
    forged = JournalEvent(schema_version="1.2", timestamp=datetime.now(timezone.utc),
                          actor=ASHA, action="relink", decision_ids=[pg.id],
                          join_parents=tuple(sorted((accepted[0], rejected[0]))),
                          prev_hash=rejected[0],
                          changes=[RecordChange(record_id=pg.id, kind="decision", change="updated",
                                               after_hash=change.after_hash, after_revision=change.after_revision,
                                               after_status=change.after_status)])
    svc.journal.path_for(forged).write_text(serialize_event(forged), encoding="utf-8")
    with pytest.raises(InvalidAction, match="selected parent"):
        svc.journal.previous_hash(pg.id)
    assert not review.verify_worktree(git_repo).ok


def test_two_fork_repair_rolls_back_all_joins_on_second_write_failure(git_repo, monkeypatch):
    from decigraph import repair
    from decigraph.service import unit_of_work
    from decigraph.service.policy import DecisionPolicy

    svc = DecisionService(git_repo)
    (svc.base_dir / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    identifiers = [svc.propose(Decision(title=title, summary="S"), actor=ASHA).decisions[0].id
                   for title in ("First fork", "Second fork")]
    commit(git_repo, "base for batch repair")
    git(git_repo, "checkout", "-q", "-b", "branch-a")
    for identifier in identifiers:
        DecisionService(git_repo).comment(identifier, actor=ASHA, text="First branch")
    commit(git_repo, "branch A")
    git(git_repo, "checkout", "-q", "-b", "branch-b", "main")
    for identifier in identifiers:
        DecisionService(git_repo).comment(identifier, actor=ASHA, text="Second branch")
    commit(git_repo, "branch B")
    git(git_repo, "merge", "-q", "--no-edit", "branch-a")
    plan = repair.plan(git_repo, acknowledge=True)
    assert {item.decision_id for item in plan} == set(identifiers)
    assert all(item.action == "relink" for item in plan)
    base = svc.base_dir
    def snapshot():
        return {p.relative_to(base): p.read_bytes()
                for directory in ("journal", "decisions", "graph/edges")
                for p in (base / directory).glob("*") if p.is_file()}
    before = snapshot()
    real_replace = unit_of_work.os.replace
    calls = 0
    def failing_replace(source, target):
        nonlocal calls
        from pathlib import Path
        target_path = Path(target)
        if target_path.parent == svc.journal.storage_dir and target_path.suffix == ".json":
            calls += 1
            if calls == 2:
                raise OSError("injected second join failure")
        return real_replace(source, target)
    with monkeypatch.context() as patch:
        patch.setattr(unit_of_work.os, "replace", failing_replace)
        with pytest.raises(OSError, match="injected second join failure"):
            repair.apply(git_repo, plan, ASHA, DecisionPolicy.load(base))
    assert calls == 2
    assert snapshot() == before
    assert repair.plan(git_repo, acknowledge=True) == plan
    events = repair.apply(git_repo, plan, ASHA, DecisionPolicy.load(base))
    assert len(events) == 2
    assert review.verify_worktree(git_repo).ok

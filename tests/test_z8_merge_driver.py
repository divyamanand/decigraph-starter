"""Z8 (H33): the Git merge driver merges identical-id edge files and implementation blocks losslessly."""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, merge_driver, repair, review as review_module, verify
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git, merge_driver_command

SRC = str(Path(__file__).resolve().parents[1] / "src")
ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEA = Actor.human("bea@example.com", name="Bea Lee")


@pytest.fixture
def repo(git_repo, monkeypatch):
    """A repository on main with decisions A (accepted) and B, the merge driver installed, committed."""
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "config", "merge.decigraph.driver", merge_driver_command())
    ticks = count()
    start = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    service = DecisionService(git_repo, clock=lambda: start + timedelta(minutes=next(ticks)))
    a = service.propose(Decision(title="Use PostgreSQL for storage", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use Redis for caching", summary="S"), actor=ASHA).decisions[0]
    service.accept(a.id, actor=BEA)
    service.accept(b.id, actor=BEA)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "branch", "-M", "main")
    return git_repo, a.id, b.id


def work(root, branch, actor, commit, note, minutes):
    """On a new branch from main: link A to B and record an implementation commit."""
    git(root, "checkout", "-q", "-b", branch, "main")
    ticks = count(minutes)
    start = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
    return DecisionService(root, clock=lambda: start + timedelta(minutes=next(ticks)))


def two_branches(repo):
    root, a, b = repo
    one = work(root, "one", ASHA, "c1", "n1", 0)
    one.link(a, "related_to", b, actor=ASHA, note="from one")
    one.implement(a, actor=ASHA, commits=["c1111111"], pull_requests=["#1"], notes="work on one")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "one")
    two = work(root, "two", BEA, "c2", "n2", 30)
    two.link(a, "related_to", b, actor=BEA, note="from two")
    two.implement(a, actor=BEA, commits=["c2222222"], pull_requests=["#2"], status="implemented", notes="work on two")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "two")
    return root, a, b


def test_without_the_driver_the_same_link_and_implement_conflict(repo):
    root, a, b = two_branches(repo)
    git(root, "config", "--unset", "merge.decigraph.driver")
    with pytest.raises(subprocess.CalledProcessError):
        git(root, "merge", "one")


def test_merge_keeps_both_implementations_and_verify_is_clean_after_repair(repo):
    root, a, b = two_branches(repo)
    git(root, "merge", "-q", "--no-edit", "one")                      # no conflict: the driver merged both files
    assert git(root, "status", "--porcelain", "--untracked-files=no").strip() == ""
    service = DecisionService(root)
    implementation = service.get(a).implementation
    assert implementation.commits == ["c1111111", "c2222222"] and implementation.pull_requests == ["#1", "#2"]
    assert implementation.status == "implemented" and "work on one" in implementation.notes and "work on two" in implementation.notes
    edges = list((root / ".decisions" / "graph" / "edges").glob("edge_*.json"))
    assert len(edges) == 1                                              # one relationship, nothing lost
    assert "from one" in edges[0].read_text(encoding="utf-8") and "from two" in edges[0].read_text(encoding="utf-8")
    before = review_module.verify_worktree(root)
    assert [i.code for i in before.errors] == ["hash_mismatch"]          # the merged file matches no single event yet
    plan = repair.plan(root)
    assert [item.action for item in plan] == ["merge"]
    assert main(["repair"]) == 0
    after = review_module.verify_worktree(root)
    assert after.ok and not [i for i in after.issues if i.level in ("error", "warning")], after.issues
    journal = service.journal.list_all()
    implements = [e for e in journal if e.action == "implement" and e.decision_ids[0] == a]
    merges = [e for e in journal if e.action == "merge"]
    assert len(implements) == 2 and len(merges) == 1                    # one explicit join, both contributions
    from decigraph.integrity import file_hash
    assert set(merges[0].join_parents) == {file_hash(service.journal.path_for(e)) for e in implements}
    assert service.validate().is_valid
    assert repair.plan(root) == []


def test_repair_is_idempotent_and_the_merge_is_reviewable(repo):
    root, a, b = two_branches(repo)
    git(root, "merge", "-q", "--no-edit", "one")
    assert main(["repair"]) == 0
    assert main(["repair"]) == 0
    report = review_module.review(root, "one")
    # (the test commits everything as Asha, so the unrelated actor/commit check is left out)
    problems = [f for f in report.findings if f.level in ("error", "conflict") and f.code != "actor_commit_mismatch"]
    assert not problems, [f.message for f in problems]


def test_a_merge_event_that_names_other_hashes_is_unjustified(repo):
    root, a, b = two_branches(repo)
    git(root, "merge", "-q", "--no-edit", "one")
    assert main(["repair"]) == 0
    for path in (root / ".decisions" / "journal").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["action"] == "merge":
            data["note"] = "merged by the git merge driver: sha256:" + "0" * 64 + " + sha256:" + "1" * 64
            path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            break
    codes = [i.code for i in review_module.verify_worktree(root).issues]
    assert "merge_unjustified" in codes


def test_hand_edited_merge_result_is_still_refused_by_repair(repo):
    root, a, b = two_branches(repo)
    git(root, "merge", "-q", "--no-edit", "one")
    path = root / ".decisions" / "decisions" / f"{a}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("c2222222", "cbadbad0"), encoding="utf-8")
    assert [item.action for item in repair.plan(root)] == ["refuse"]


def test_real_disagreements_still_conflict(repo):
    root, a, b = repo
    one = work(root, "one", ASHA, "", "", 0)
    one.implement(a, actor=ASHA, commits=["c1111111"])
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "one")
    two = work(root, "two", BEA, "", "", 30)
    two.deprecate(a, actor=BEA, reason="not needed")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "two")
    with pytest.raises(subprocess.CalledProcessError):                  # status vs implementation: a person must choose
        git(root, "merge", "one")


# ------------------------------------------------------------------ the merge functions

def decision_text(**implementation):
    from decigraph.repositories.markdown import render_markdown
    return render_markdown(Decision(id="dec_" + "b" * 32, title="Use PostgreSQL", summary="S",
                                    created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                                    updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                                    implementation=implementation))


def test_decision_merge_is_a_commutative_union():
    left = decision_text(commits=["b2", "a1"], pull_requests=["#9"], status="in_progress", notes="left")
    right = decision_text(commits=["c3", "a1"], status="blocked", notes="right")
    merged = merge_driver.merge_decisions(left, right)
    assert merged == merge_driver.merge_decisions(right, left)
    from decigraph.repositories.markdown import parse_markdown
    parsed = parse_markdown(merged)
    assert parsed.implementation.commits == ["a1", "b2", "c3"] and parsed.implementation.pull_requests == ["#9"]
    assert parsed.implementation.status == "in_progress" and parsed.implementation.notes == "left\n\nright"
    assert parsed.revision == 2


def test_decision_merge_keeps_exact_bytes_when_one_side_has_everything():
    full = decision_text(commits=["a1", "b2"], status="in_progress")
    part = decision_text(commits=["a1"], status="in_progress")
    assert merge_driver.merge_decisions(full, part) == full == merge_driver.merge_decisions(part, full)


def test_decision_merge_refuses_other_differences():
    from decigraph.repositories.markdown import parse_markdown, render_markdown
    other = parse_markdown(decision_text(commits=["a1"])).model_copy(update={"title": "Use MySQL"})
    assert merge_driver.merge_decisions(decision_text(commits=["a1"]), render_markdown(other)) is None


def test_edge_merge_keeps_earliest_creation_and_both_notes():
    from decigraph.graph.models import Edge
    from decigraph.graph.repository import serialize_edge
    first = Edge(source_id="dec_" + "a" * 32, relation="depends_on", target_id="dec_" + "b" * 32, note="one",
                 created_by="human:a@x", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    second = first.model_copy(update={"note": "two", "created_by": "human:b@x",
                                      "created_at": datetime(2026, 1, 2, tzinfo=timezone.utc)})
    merged = merge_driver.merge_edges(serialize_edge(second), serialize_edge(first))
    assert merged == merge_driver.merge_edges(serialize_edge(first), serialize_edge(second))
    data = json.loads(merged)
    assert data["created_by"] == "human:a@x" and data["note"] == "one\n\ntwo"
    other = first.model_copy(update={"target_id": "dec_" + "c" * 32, "edge_id": "edge_" + "0" * 32})
    assert merge_driver.merge_edges(serialize_edge(first), serialize_edge(other)) is None


# ------------------------------------------------------------------ installation

def test_init_installs_the_attributes_and_the_git_config(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    text = (git_repo / ".decisions" / ".gitattributes").read_text(encoding="utf-8")
    assert text.startswith("* text eol=lf") and all(line in text for line in merge_driver.ATTRIBUTE_LINES)
    assert "merge-driver" in git(git_repo, "config", "--get", "merge.decigraph.driver")


def test_doctor_fix_installs_on_an_existing_repository(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    main(["init"])
    git(git_repo, "config", "--unset", "merge.decigraph.driver")
    (git_repo / ".decisions" / ".gitattributes").write_text("* text eol=lf\n", encoding="utf-8")
    capsys.readouterr()
    main(["doctor"])
    assert "not installed" in capsys.readouterr().out
    main(["doctor", "--fix"])
    out = capsys.readouterr().out
    assert "Fixed" in out and "installed" in out
    assert merge_driver.installed(git_repo) == {"attributes": True, "git_config": True}
    main(["doctor", "--fix"])                                            # idempotent
    assert (git_repo / ".decisions" / ".gitattributes").read_text(encoding="utf-8").count("merge=decigraph") == 2


def test_the_driver_command_exits_nonzero_on_a_real_conflict(tmp_path, repo):
    base = tmp_path / "base"
    ours, theirs = tmp_path / "ours", tmp_path / "theirs"
    base.write_text(decision_text(), encoding="utf-8")
    ours.write_text(decision_text(commits=["a1"]), encoding="utf-8")
    theirs.write_text(decision_text().replace("Use PostgreSQL", "Use MySQL"), encoding="utf-8")
    assert merge_driver.run(str(base), str(ours), str(theirs), ".decisions/decisions/dec_" + "b" * 32 + ".md") == 1


def test_merge_preserves_opposing_notes_and_deduplicates_whole_entries():
    from decigraph.repositories.markdown import parse_markdown
    yes, no = decision_text(notes="ready"), decision_text(notes="not ready")
    merged = merge_driver.merge_decisions(yes, no)
    assert merged == merge_driver.merge_decisions(no, yes)
    assert parse_markdown(merged).implementation.notes == "not ready\n\nready"
    assert merge_driver.merge_decisions(merged, yes) == merged


@pytest.mark.parametrize("field", ["parents", "earlier", "combined"])
def test_driver_discards_malformed_previous_note(tmp_path, field):
    base = tmp_path / ".decisions"
    notes = base / merge_driver.NOTES_DIR
    notes.mkdir(parents=True)
    first, second, result = ["sha256:" + c * 64 for c in "abc"]
    old = {"result": first, "parents": [second], field: [{}]}
    (notes / "dec_x.json").write_text(json.dumps(old), encoding="utf-8")
    merge_driver._leave_note(Path(".decisions/decisions/dec_x.md"), result, [first, second], tmp_path)
    assert merge_driver.read_note(base, "dec_x")["parents"] == [first, second]

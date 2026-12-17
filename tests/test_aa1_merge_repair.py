"""AA1 (H38): merge/repair family. Hashless leaves, N-way merges, approval union, lasting dropped-change notes."""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, repair, review as review_module
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git, merge_driver_command

SRC = str(Path(__file__).resolve().parents[1] / "src")
ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEA = Actor.human("bea@example.com", name="Bea Lee")
CAL = Actor.human("cal@example.com", name="Cal Ong")


def setup_repo(git_repo, monkeypatch, config=""):
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "config", "merge.decigraph.driver", merge_driver_command())
    if config:
        (git_repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    ticks = count()
    start = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    service = DecisionService(git_repo, clock=lambda: start + timedelta(minutes=next(ticks)))
    a = service.propose(Decision(title="Use PostgreSQL for storage", summary="S"), actor=ASHA).decisions[0]
    p = service.propose(Decision(title="Use Redis for caching", summary="S"), actor=ASHA).decisions[0]
    if not config:
        service.accept(a.id, actor=BEA)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "base")
    git(git_repo, "branch", "-M", "main")
    return a.id, p.id


@pytest.fixture
def repo(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch)
    return git_repo, a, p


def on_branch(root, name, offset):
    git(root, "checkout", "-q", "-b", name, "main")
    ticks = count(offset)
    start = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
    return DecisionService(root, clock=lambda: start + timedelta(minutes=next(ticks)))


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def review_problems(root):
    """Review of the committed merge (the test commits everything as one person, so that unrelated check is left out)."""
    commit(root, "repair")
    report = review_module.review(root, "main", "HEAD")
    return [(f.code, f.message) for f in report.findings if f.level in ("error", "conflict") and f.code != "actor_commit_mismatch"]


def real_problems(root):
    result = review_module.verify_worktree(root)
    return [(i.code, i.level) for i in result.issues if i.level in ("error", "warning")]


# ------------------------------------------------------------------ (a) hashless leaves

@pytest.mark.parametrize("second_comments", [True, False])
def test_implement_plus_comment_on_both_branches_merges_and_repairs(repo, second_comments):
    root, a, _ = repo
    one = on_branch(root, "one", 0)
    one.implement(a, actor=ASHA, commits=["c1111111"])
    one.comment(a, actor=ASHA, text="started on one")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.implement(a, actor=BEA, commits=["c2222222"], status="implemented")
    if second_comments:
        two.comment(a, actor=BEA, text="finished on two")
    commit(root, "two")
    git(root, "merge", "-q", "--no-edit", "one")
    assert ("hash_mismatch", "error") in real_problems(root)
    plan = repair.plan(root)
    assert [item.action for item in plan] == ["merge"], [(i.action, i.reason) for i in plan]
    assert main(["repair"]) == 0
    assert real_problems(root) == []
    comments = [e for e in DecisionService(root).journal.list_all() if e.action == "comment"]
    assert len(comments) == (2 if second_comments else 1)          # nothing erased from the journal
    assert repair.plan(root) == []


def test_comment_after_amend_on_one_side_relinks(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch)
    root = git_repo
    one = on_branch(root, "one", 0)
    one.amend(p, actor=ASHA, summary="Use Redis for caching sessions")
    one.comment(p, actor=ASHA, text="why: sessions")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.amend(p, actor=BEA, summary="Use Redis for caching pages")
    commit(root, "two")
    assert subprocess.run(["git", "-C", str(root), "merge", "one"], capture_output=True).returncode != 0
    git(root, "checkout", "--theirs", f".decisions/decisions/{p}.md")       # keep branch one's file
    commit(root, "resolve")
    plan = repair.plan(root)
    assert [item.action for item in plan] == ["relink"], [(i.action, i.reason) for i in plan]
    assert len(plan[0].dropped) == 1


# ------------------------------------------------------------------ (d) dropped changes stay visible

def test_dropped_amend_stays_visible_after_repair(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch)
    root = git_repo
    one = on_branch(root, "one", 0)
    one.amend(p, actor=ASHA, summary="Use Redis for caching sessions")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.amend(p, actor=BEA, summary="Use Redis for caching pages")
    commit(root, "two")
    assert subprocess.run(["git", "-C", str(root), "merge", "one"], capture_output=True).returncode != 0
    git(root, "checkout", "--theirs", f".decisions/decisions/{p}.md")        # keep branch one's (older) file, drop two's amend
    commit(root, "resolve")
    assert main(["repair"]) == 0
    result = review_module.verify_worktree(root)
    assert result.ok
    lasting = [i for i in result.issues if i.code == "merge_dropped_change_recorded"]
    assert lasting and lasting[0].level == "info" and "amend" in lasting[0].message
    relink = [e for e in DecisionService(root).journal.list_all() if e.action == "relink"][0]
    assert "dropped" in relink.note and "amend" in relink.note
    commit(root, "repair")
    report = review_module.review(root, "main", "HEAD")
    assert any(f.code == "merge_dropped_change_recorded" for f in report.findings)


# ------------------------------------------------------------------ (b) N-way merges

def three_branches(root, a):
    for name, actor, commit_id, offset in (("ba", ASHA, "c1111111", 0), ("bb", BEA, "c2222222", 20),
                                           ("bc", CAL, "c3333333", 40)):
        svc = on_branch(root, name, offset)
        svc.implement(a, actor=actor, commits=[commit_id])
        commit(root, name)
    git(root, "checkout", "-q", "ba")


def test_third_branch_after_repairing_two_is_clean(repo):
    root, a, _ = repo
    three_branches(root, a)
    git(root, "merge", "-q", "--no-edit", "bb")
    assert main(["repair"]) == 0
    git(root, "merge", "-q", "--no-edit", "bc")
    assert ("hash_mismatch", "error") in real_problems(root)
    assert main(["repair"]) == 0
    assert real_problems(root) == []
    implementation = DecisionService(root).get(a).implementation
    assert implementation.commits == ["c1111111", "c2222222", "c3333333"]
    assert not review_problems(root)
    assert repair.plan(root) == []


def test_all_three_merged_then_one_repair(repo):
    root, a, _ = repo
    three_branches(root, a)
    git(root, "merge", "-q", "--no-edit", "bb")
    git(root, "merge", "-q", "--no-edit", "bc")
    plan = repair.plan(root)
    assert [item.action for item in plan] == ["merge"] and len(plan[0].parents) == 3
    assert main(["repair"]) == 0
    assert real_problems(root) == []
    assert repair.plan(root) == []


def forge_merge_notes(root, how_many=1):
    done = 0
    for path in sorted((root / ".decisions" / "journal").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["action"] == "merge":
            data["note"] = "merged by the git merge driver: sha256:" + "0" * 64 + " + sha256:" + "1" * 64
            path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            done += 1
            if done == how_many:
                return


def test_forged_merge_event_still_fails_in_an_n_way_history(repo):
    root, a, _ = repo
    three_branches(root, a)
    git(root, "merge", "-q", "--no-edit", "bb")
    git(root, "merge", "-q", "--no-edit", "bc")
    assert main(["repair"]) == 0
    forge_merge_notes(root)
    assert "merge_unjustified" in [i.code for i in review_module.verify_worktree(root).issues]


def test_a_later_merge_cannot_lean_on_a_forged_merge(repo):
    """A merge may rely on an earlier merge's file hash only when that earlier merge is itself justified."""
    root, a, _ = repo
    three_branches(root, a)
    git(root, "merge", "-q", "--no-edit", "bb")
    assert main(["repair"]) == 0
    git(root, "merge", "-q", "--no-edit", "bc")
    assert main(["repair"]) == 0
    # Forge only the original join, leaving the later join untouched.
    journal = DecisionService(root).journal
    merges = [event for event in journal.list_all() if event.action == "merge"]
    assert len(merges) == 2
    first = journal.path_for(merges[0])
    data = json.loads(first.read_text(encoding="utf-8"))
    data["note"] = "merged by the git merge driver: sha256:" + "0" * 64 + " + sha256:" + "1" * 64
    first.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    issues = [i for i in review_module.verify_worktree(root).issues if i.code == "merge_unjustified"]
    assert any(merges[0].event_id in i.message for i in issues)
    assert any(merges[1].event_id in i.message for i in issues)


# ------------------------------------------------------------------ (c) approve/approve

CONFIG = ("required_approvals: 2\napprovers:\n  - bea@example.com\n  - cal@example.com\n  - asha@example.com\n"
          "allow_self_approval: false\n")


@pytest.fixture
def quorum_repo(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch, config=CONFIG)
    return git_repo, a, p


def approve_on_both(root, p):
    one = on_branch(root, "one", 0)
    one.approve(p, actor=BEA)
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.approve(p, actor=CAL)
    commit(root, "two")


def test_two_approvals_on_two_branches_are_unioned(quorum_repo):
    root, a, p = quorum_repo
    approve_on_both(root, p)
    git(root, "merge", "-q", "--no-edit", "one")                     # the driver merges, no conflict
    decision = DecisionService(root).get(p)
    assert sorted(s.by for s in decision.approvals) == ["human:bea@example.com", "human:cal@example.com"]
    assert decision.status == "accepted" and decision.decided_by and decision.approval.mode == "human"
    assert main(["repair"]) == 0
    assert real_problems(root) == []
    assert not review_problems(root)


def test_two_of_three_approvals_union_stays_proposed(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch, config=CONFIG.replace("required_approvals: 2", "required_approvals: 3"))
    root = git_repo
    one = on_branch(root, "one", 0)
    one.approve(p, actor=BEA)
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.approve(p, actor=CAL)
    commit(root, "two")
    git(root, "merge", "-q", "--no-edit", "one")
    decision = DecisionService(root).get(p)
    assert len(decision.approvals) == 2 and decision.status == "proposed"      # 2 of 3: not accepted
    assert main(["repair"]) == 0
    assert real_problems(root) == []


def test_a_hand_added_approval_with_no_journal_event_still_fails(quorum_repo):
    root, a, p = quorum_repo
    approve_on_both(root, p)
    git(root, "merge", "-q", "--no-edit", "one")
    assert main(["repair"]) == 0
    path = root / ".decisions" / "decisions" / f"{p}.md"
    text = path.read_text(encoding="utf-8")
    assert "cal@example.com" in text
    path.write_text(text.replace("cal@example.com", "dan@example.com"), encoding="utf-8")
    codes = [i.code for i in review_module.verify_worktree(root).issues if i.level == "error"]
    assert "hash_mismatch" in codes


def test_forged_second_approval_is_refused_by_the_quorum_check(quorum_repo):
    """A file written accepted with two approvals when the journal has one approve event fails quorum."""
    root, a, p = quorum_repo
    one = on_branch(root, "one", 0)
    one.approve(p, actor=BEA)
    commit(root, "one")
    path = root / ".decisions" / "decisions" / f"{p}.md"
    from decigraph.repositories.markdown import parse_markdown, render_markdown
    decision = parse_markdown(path.read_text(encoding="utf-8"))
    extra = decision.approvals[0].model_copy(update={"by": "human:dan@example.com"})
    forged = type(decision).model_validate({
        **decision.model_dump(mode="python"), "status": "accepted", "decided_by": "human:dan@example.com",
        "decided_at": decision.updated_at, "approval": {"mode": "human"},
        "approvals": [*decision.approvals, extra]})
    path.write_text(render_markdown(forged), encoding="utf-8")
    codes = [i.code for i in review_module.verify_worktree(root).issues if i.level == "error"]
    assert "hash_mismatch" in codes


def test_octopus_merge_of_three_branches_then_one_repair(repo):
    root, a, _ = repo
    three_branches(root, a)
    result = subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "bb", "bc"], capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip("the octopus strategy does not run merge drivers for this case: " + result.stdout[-200:])
    assert main(["repair"]) == 0
    assert real_problems(root) == []


def test_driver_leaves_approval_disagreements_to_git():
    from decigraph import merge_driver
    from decigraph.repositories.markdown import render_markdown
    from decigraph.schema import Signoff
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def text(*people, status="proposed", mode="human"):
        approvals = [Signoff(by=f"human:{p}", at=at + timedelta(minutes=i)) for i, p in enumerate(people)]
        decided = ({"decided_by": f"human:{people[-1]}", "decided_at": at, "approval": {"mode": mode}}
                   if status == "accepted" else {})
        return render_markdown(Decision(id="dec_" + "c" * 32, title="Use Redis", summary="S", created_at=at,
                                        updated_at=at, status=status, approvals=approvals, **decided))

    base = text("a@x")
    both = merge_driver.merge_decisions(text("a@x", "b@x"), text("a@x", "c@x"), base, 4)
    assert both is not None and "status: proposed" in both              # 3 of 4 needed: stays proposed
    assert merge_driver.merge_decisions(text("a@x", "c@x"), text("a@x", "b@x"), base, 4) == both
    accepted = merge_driver.merge_decisions(text("a@x", "b@x"), text("a@x", "c@x"), base, 3)
    assert accepted is not None and "status: accepted" in accepted
    assert merge_driver.merge_decisions(text("b@x"), text("a@x", "c@x"), base, 3) is None      # a withdrawn approval
    assert merge_driver.merge_decisions(text("a@x", status="accepted", mode="agent"), text("a@x", "c@x"), base, 1) is None
    assert merge_driver.merge_decisions(text("a@x", "b@x"), text("a@x", "c@x"), base, None) is None

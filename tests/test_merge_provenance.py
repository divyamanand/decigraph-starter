"""Phase 1.1 A1 and C-02 controls on real committed branch histories."""
import json
import subprocess
from datetime import date

from conftest import git
from decigraph import DecisionService, review, verify
from decigraph.cli import main
from decigraph.integrity import content_hash, file_hash
from test_aa1_merge_repair import ASHA, BEA, CAL, CONFIG, on_branch, setup_repo


def clone_and_check(root, identifier):
    clone = root.parent / (root.name + "-fresh")
    subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True, capture_output=True)
    issues = review.verify_worktree(clone).issues
    assert any(i.code == "merge_unjustified" and identifier in i.decision_ids for i in issues), issues
    assert any(i.code == "merge_dropped_change" and identifier in i.decision_ids and "approve" in i.message
               for i in issues), issues
    report = review.review(root, "main", "HEAD")
    assert any(f.code == "merge_unjustified" and identifier in f.decision_ids for f in report.findings), report.findings
    assert report.failed("tamper")


def test_fresh_clone_rejects_circular_parentage_and_keeps_loss_diagnostic(git_repo, monkeypatch):
    root = git_repo
    _, identifier = setup_repo(root, monkeypatch, config=CONFIG)
    common = on_branch(root, "common", 0)
    first = common.amend(identifier, actor=ASHA, summary="First revision").event
    second = common.amend(identifier, actor=ASHA, summary="Second revision").event
    git(root, "add", "-A")
    git(root, "commit", "-qm", "common proposal amendments")
    git(root, "branch", "vote")
    git(root, "checkout", "-q", "vote")
    vote = common.approve(identifier, actor=BEA).event
    git(root, "add", "-A")
    git(root, "commit", "-qm", "approve", author=(BEA.name, BEA.id))
    git(root, "checkout", "-q", "common")
    common.amend(identifier, actor=ASHA, review_by=date(2027, 1, 1))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "review date")
    git(root, "config", "merge.decigraph.driver", "false")
    assert subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "vote"], capture_output=True).returncode != 0
    git(root, "checkout", "--ours", f".decisions/decisions/{identifier}.md")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "keep review date")
    control = review.verify_worktree(root).issues
    assert any(i.code == "merge_dropped_change" and "approve" in i.message for i in control), control
    path = common.journal.path_for(second)
    original = file_hash(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["action"] = "merge"
    raw["note"] = verify.merge_note([first.changes[0].after_hash, vote.changes[0].after_hash])
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    forged = file_hash(path)
    for child in common.journal.storage_dir.glob("*.json"):
        raw = json.loads(child.read_text(encoding="utf-8"))
        if raw.get("prev_hash") == original:
            raw["prev_hash"] = forged
            child.write_text(json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "forge causal proof")
    clone_and_check(root, identifier)


def test_merge_cannot_claim_union_while_recording_one_input_unchanged(git_repo, monkeypatch):
    root = git_repo
    _, identifier = setup_repo(root, monkeypatch, config=CONFIG.replace("required_approvals: 2", "required_approvals: 3"))
    for name, actor, offset in [("one", BEA, 0), ("two", CAL, 30)]:
        service = on_branch(root, name, offset)
        service.approve(identifier, actor=actor)
        git(root, "add", "-A")
        git(root, "commit", "-qm", name, author=(actor.name, actor.id))
    path = service.decisions.path_for(identifier)
    chosen = path.read_text(encoding="utf-8")
    git(root, "merge", "-q", "--no-edit", "one")
    assert main(["repair"]) == 0
    path.write_text(chosen, encoding="utf-8")
    for event_path in service.journal.storage_dir.glob("*.json"):
        raw = json.loads(event_path.read_text(encoding="utf-8"))
        if raw["action"] == "merge":
            raw["changes"][0]["after_hash"] = content_hash(chosen)
            event_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "claim union but keep only one input")
    clone_and_check(root, identifier)

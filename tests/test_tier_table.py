"""X4: the README tier table must describe what the --fail-on tiers really do."""
import re
from pathlib import Path

from conftest import git
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.review import Finding, ReviewReport
from decigraph.service import Actor

ROOT = Path(__file__).resolve().parent.parent

# The level each documented finding code is emitted at (exercised by real reviews in the other tests).
EMITTED_LEVEL = {
    "accepted_decisions_conflict": "conflict", "candidate_conflict": "warning",
    "hash_mismatch": "error", "chain_broken": "error", "journal_modified": "error", "journal_deleted": "error",
    "unjournaled_change": "error", "decision_removed": "error", "policy_weakened": "error",
    "approval_unverified": "error", "actor_commit_mismatch": "error", "commit_unsigned": "error", "signer_mismatch": "error",
    "conflict_link_removed": "warning", "policy_changed": "warning", "legacy_event_added": "warning",
    "actor_unchecked": "warning", "event_timestamp_skew": "warning",
    "chain_forked": "info", "merge_dropped_change_recorded": "info", "event_recorded_earlier": "info", "conflict_link_unlinked": "info", "quorum_unreachable": "warning", "stuck_proposal": "info", "policy_strengthened": "info", "policy_change_approved": "info",
    "unconfirmed_agent_decision": "warning", "schema_migrated": "info",
    "unjournaled_edge": "error", "edge_file_missing": "error", "governance_file_removed": "error", "edge_hash_mismatch": "error", "edge_actor_mismatch": "error",
    "correction_needs_second_approver": "error", "correction_too_large": "error",
    "correction_meaning_may_change": "warning", "decision_corrected": "info",
}


def report(*findings):
    return ReviewReport(base="main", head="HEAD", findings=list(findings))


def readme_rows():
    text = (ROOT / "README.md").read_text()
    start = text.index("| It reports | Fails the check (tiers that fail) |")
    rows = []
    for line in text[start:].splitlines()[2:]:
        if not line.startswith("|"):
            break
        report_cell, fails_cell = [cell.strip() for cell in line.strip("|").split("|", 1)]
        codes = re.findall(r"`([a-z]+(?:_[a-z]+)+)`", report_cell)
        tiers = set(re.findall(r"`(never|errors|conflicts|warnings|tamper)`", fails_cell))
        rows.append((report_cell, codes, tiers))
    return rows


def test_readme_tier_table_matches_actual_behaviour():
    seen = set()
    for _, codes, tiers in readme_rows():
        for code in codes:
            assert code in EMITTED_LEVEL, f"README lists {code}, which this test does not know"
            seen.add(code)
            for tier in review.FAIL_LEVELS:
                actual = report(Finding(code, EMITTED_LEVEL[code], "x")).failed(tier)
                assert actual == (tier in tiers), \
                    f"README says {code} {'fails' if tier in tiers else 'passes'} under {tier}; code says otherwise"
    assert review.TAMPER_WARNING_CODES <= seen, "every tamper warning code must appear in the README table"


def test_tamper_tier_includes_conflicts_and_every_error():
    assert report(Finding("accepted_decisions_conflict", "conflict", "x")).failed("tamper")
    assert not report(Finding("accepted_decisions_conflict", "conflict", "x", new=False)).failed("tamper")
    assert report(Finding("anything", "error", "x")).failed("tamper")
    assert not report(Finding("chain_forked", "info", "x")).failed("tamper")
    assert "chain_forked" not in review.TAMPER_WARNING_CODES


def test_a_real_new_conflict_fails_review_at_tamper(git_repo, monkeypatch):
    asha, ben = Actor.human("asha@example.com"), Actor.human("ben@example.com")
    monkeypatch.chdir(git_repo)
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=asha).decisions[0]
    service.accept(pg.id, actor=asha)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    mongo = service.propose(Decision(title="Use MongoDB", summary="S", scope=Scope(paths=["src/db"])), actor=ben).decisions[0]
    service.accept(mongo.id, actor=ben)
    service.link(mongo.id, "conflicts_with", pg.id, actor=ben)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "mongo", author=("Ben", "ben@example.com"))
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "tamper"]) == 1
    assert main(["review", "--base", "main", "--head", "HEAD", "--fail-on", "errors"]) == 0

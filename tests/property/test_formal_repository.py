"""Integration contract: decision storage, approval binding and pinned repository snapshots."""
import hashlib
import json

import pytest
from pydantic import ValidationError

from decigraph import Decision, DecisionService
from decigraph.formal_model import DecisionFormalization
from decigraph.formal_repository import read_committed_snapshot, snapshot_from_decisions
from decigraph.formal_solver import CompileError, verify_constraints
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction
from conftest import git, repo_snapshot

from .test_formal_constraints import num, op, var


def formal(value=1, *, sort="int", coverage="complete"):
    return DecisionFormalization.model_validate({
        "coverage": coverage,
        "symbols": [{"name": "app.x", "sort": sort}],
        "constraints": [{
            "id": "limit", "description": "Selected limit", "source_statement": f"x = {value}",
            "kind": "requirement", "scope": "app", "formalization": "reviewed",
            "expression": op("eq", var("app.x"), num(value)),
        }],
    })


def proposal(title, value=1):
    return Decision(title=title, summary="Selected configuration", formalization=formal(value))


def accepted(service, title, value=1):
    created = service.propose(proposal(title, value), actor=Actor.human("asha@example.com")).decisions[0]
    return service.accept(created.id, actor=Actor.human("bob@example.com")).decisions[0]


def test_formal_legacy_text_digest_and_round_trip():
    legacy = Decision(schema_version="1.4", title="Existing decision", summary="Existing summary")
    payload = {"title": legacy.title, "summary": legacy.summary, "context": "", "rationale": "",
               "alternatives": [], "consequences": []}
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    assert legacy.text_digest() == "sha256:" + hashlib.sha256(encoded).hexdigest()
    assert "formalization" not in legacy.to_frontmatter()
    item = proposal("Formal decision")
    assert parse_markdown(render_markdown(item)) == item
    assert "Formal assertions (approval-bound)" in render_markdown(item)
    different = Decision.model_validate({**item.model_dump(), "formalization": formal(2)})
    assert item.text_digest() != different.text_digest()
    assert item.text_digest() == Decision.model_validate({**item.model_dump(), "revision": 99}).text_digest()


def test_formal_proposal_amend_resets_votes_and_accepted_content_is_fixed(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    person = Actor.human("asha@example.com")
    bob = Actor.human("bob@example.com")
    carol = Actor.human("carol@example.com")
    item = service.propose(proposal("Formal policy"), actor=person).decisions[0]
    voted = service.approve(item.id, actor=bob).decisions[0]
    assert voted.status == "proposed"
    assert voted.approvals[0].content_hash == item.text_digest()
    amended = service.amend(item.id, actor=person, formalization=formal(2)).decisions[0]
    assert not amended.approvals
    assert amended.text_digest() != voted.text_digest()
    service.approve(item.id, actor=bob)
    final = service.approve(item.id, actor=carol).decisions[0]
    assert final.status == "accepted"
    assert all(s.content_hash == final.text_digest() for s in final.approvals)
    before = repo_snapshot(git_repo)
    with pytest.raises(InvalidAction, match="accepted"):
        service.amend(item.id, actor=person, formalization=formal(3))
    with pytest.raises(InvalidAction, match="correct"):
        service.correct(item.id, actor=person, reason="not a wording edit", formalization=formal(3))
    assert repo_snapshot(git_repo) == before


def test_formal_projection_global_symbols_and_effective_lifecycle(git_repo):
    service = DecisionService(git_repo)
    a, b = accepted(service, "First requirement", 1), accepted(service, "Second requirement", 2)
    service.propose(proposal("Unaccepted requirement", 3), actor=Actor.human("asha@example.com"))
    snapshot = snapshot_from_decisions(service.list())
    assert len(snapshot.symbols) == 1
    assert {d.decision_id for d in snapshot.decisions} == {a.id, b.id}
    assert {c.id for c in snapshot.constraints} == {a.id + ".limit", b.id + ".limit"}
    assert {c.decision_id: c.revision for c in snapshot.constraints} == {a.id: a.revision, b.id: b.revision}
    assert verify_constraints(snapshot)["status"] == "UNSAT"
    service.deprecate(b.id, actor=Actor.human("bob@example.com"), reason="Replaced")
    remaining = snapshot_from_decisions(service.list())
    assert verify_constraints(remaining)["status"] == "SAT"
    legacy = service.propose(Decision(title="Legacy decision", summary="No encoding"),
                             actor=Actor.human("asha@example.com")).decisions[0]
    service.accept(legacy.id, actor=Actor.human("bob@example.com"))
    assert verify_constraints(snapshot_from_decisions(service.list()))["coverage"] == "incomplete"


def test_formal_local_and_shared_declarations_are_not_silently_inferred(git_repo):
    data = formal().model_dump(mode="json")
    data["symbols"] = []
    with pytest.raises(ValidationError, match="declare referenced symbol"):
        DecisionFormalization.model_validate(data)
    service = DecisionService(git_repo)
    accepted(service, "Integer requirement")
    item = service.propose(Decision(title="Rational requirement", summary="Other declaration",
                                    formalization=formal(sort="rational")),
                           actor=Actor.human("asha@example.com")).decisions[0]
    service.accept(item.id, actor=Actor.human("bob@example.com"))
    with pytest.raises(CompileError, match="inconsistent shared symbol"):
        snapshot_from_decisions(service.list())


def test_formal_committed_snapshot_pins_revision_and_refuses_tamper(git_repo, capsys):
    from decigraph.cli import main
    service = DecisionService(git_repo)
    record = accepted(service, "Committed formal decision", 1)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Record approved formal decision")
    ref = git(git_repo, "rev-parse", "HEAD").strip()
    original = repo_snapshot(git_repo)
    committed = read_committed_snapshot(git_repo, ref)
    assert committed.commit == ref
    assert committed.snapshot.constraints[0].revision == record.revision
    assert committed.provenance()["external_authorization"] == "not_established"
    assert verify_constraints(committed.snapshot)["status"] == "SAT"
    assert main(["verify-constraints", "--root", str(git_repo), "--ref", ref, "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["provenance"]["commit"] == ref and result["authoritative"] is False
    assert repo_snapshot(git_repo) == original
    path = git_repo / ".decisions" / "decisions" / f"{record.id}.md"
    changed = Decision.model_validate({**record.model_dump(), "formalization": formal(2)})
    path.write_text(render_markdown(changed), encoding="utf-8")
    assert read_committed_snapshot(git_repo, ref).snapshot == committed.snapshot
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Unjournaled edit")
    with pytest.raises(CompileError, match="integrity failed"):
        read_committed_snapshot(git_repo, "HEAD")


def test_formal_repository_scenarios_keep_global_conflicts_and_graph_impact(git_repo, capsys):
    from decigraph.formal_scenarios import simulate_repository
    from decigraph.cli import main
    service = DecisionService(git_repo)
    first = accepted(service, "First effective constraint", 1)
    peer = accepted(service, "Second effective constraint", 1)
    dependent = service.propose(Decision(title="Dependent record", summary="Depends on first"),
                                actor=Actor.human("asha@example.com")).decisions[0]
    service.link(dependent.id, "depends_on", first.id, actor=Actor.human("asha@example.com"))
    candidate = service.propose(proposal("Replacement proposal", 2),
                                actor=Actor.human("asha@example.com")).decisions[0]
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Effective decisions and proposed replacement")
    ref = git(git_repo, "rev-parse", "HEAD").strip()
    before = repo_snapshot(git_repo)
    changed = simulate_repository(git_repo, ref, first.id, formalization=formal(2))
    assert changed["base"]["status"] == "SAT"
    assert changed["proposed"]["status"] == "UNSAT"
    assert changed["comparison_complete"]
    assert {first.id, peer.id} == set(changed["new_conflicts"][0]["decision_ids"])
    assert dependent.id in changed["graph_impact"]["downstream_dependents"]
    assert {first.id, peer.id, dependent.id} <= set(changed["affected_decision_ids"])
    assert changed["proposed"]["coverage"] == "incomplete"
    assert changed["scenario"]["authorization_granted"] is False
    assert changed["provenance"]["commit"] == ref
    assert all(c["revision"] == first.revision + 1
               for c in changed["new_conflicts"][0]["constraints"] if c["decision_id"] == first.id)

    removed = simulate_repository(git_repo, ref, first.id, operation="remove")
    assert removed["proposed"]["status"] == "SAT"
    assert removed["graph_impact"]["invalidated_explicit_requirements"][0]["decision_id"] == dependent.id

    admitted = simulate_repository(git_repo, ref, candidate.id, operation="accept")
    assert admitted["proposed"]["status"] == "UNSAT"
    assert admitted["scenario"]["hypothetical_statuses"] == {candidate.id: "accepted"}
    assert candidate.id in admitted["formal_conflict_decision_ids"]
    assert admitted["proposed"]["coverage"] == "incomplete"

    replaced = simulate_repository(git_repo, ref, first.id, operation="supersede",
                                   replacement_id=candidate.id)
    assert replaced["proposed"]["status"] == "UNSAT"
    assert set(replaced["new_conflicts"][0]["decision_ids"]) == {candidate.id, peer.id}
    assert replaced["scenario"]["hypothetical_statuses"] == {first.id: "superseded",
                                                            candidate.id: "accepted"}
    assert replaced["graph_impact"]["supersession"]["approval_required"]
    assert not replaced["authoritative"]

    assert main(["simulate-constraints", "--root", str(git_repo), "--ref", ref,
                 "--decision", candidate.id, "--operation", "accept", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["proposed"]["status"] == "UNSAT"
    with pytest.raises(CompileError, match="only a proposal"):
        simulate_repository(git_repo, ref, first.id, operation="accept")
    with pytest.raises(CompileError, match="replacement"):
        simulate_repository(git_repo, ref, first.id, operation="supersede")
    assert repo_snapshot(git_repo) == before
    assert git(git_repo, "rev-parse", "HEAD").strip() == ref


def test_formal_repository_existing_and_resolved_conflict(git_repo):
    from decigraph.formal_scenarios import simulate_repository
    service = DecisionService(git_repo)
    a = accepted(service, "First constraint", 1)
    b = accepted(service, "Second constraint", 2)
    c = accepted(service, "Third constraint", 1)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Already inconsistent repository")
    before = repo_snapshot(git_repo)
    result = simulate_repository(git_repo, "HEAD", a.id, operation="remove")
    assert result["base"]["status"] == result["proposed"]["status"] == "UNSAT"
    assert result["comparison_complete"]
    assert {frozenset(core["decision_ids"]) for core in result["existing_conflicts"]} == {frozenset((b.id, c.id))}
    assert {frozenset(core["decision_ids"]) for core in result["resolved_conflicts"]} == {frozenset((a.id, b.id))}
    assert not result["new_conflicts"]
    assert repo_snapshot(git_repo) == before


def test_formal_dotted_local_identifier():
    data = formal().model_dump(mode="json")
    data["constraints"][0]["id"] = "limits.primary"
    item = DecisionFormalization.model_validate(data)
    assert item.constraints[0].bind("dec_" + "a" * 32, 1).id.endswith(".limits.primary")


def test_formal_review_and_graph_are_advisory_and_attributed(git_repo):
    from decigraph import review, export
    service = DecisionService(git_repo)
    actor = Actor.human("asha@example.com")
    def record(title, value):
        created = service.propose(proposal(title, value), actor=actor).decisions[0]
        return service.accept(created.id, actor=actor).decisions[0]
    first = record("First formal limit", 1)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Base formal record")
    base = git(git_repo, "rev-parse", "HEAD").strip()
    git(git_repo, "checkout", "-qb", "feature")
    second = record("Second formal limit", 2)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Inconsistent formal record")
    head = git(git_repo, "rev-parse", "HEAD").strip()
    before = repo_snapshot(git_repo)
    report = review.review(git_repo, base, head)
    assert not report.failed("conflicts"), [f.message for f in report.findings]
    assert report.formal["base"]["status"] == "SAT"
    assert report.formal["proposed"]["status"] == "UNSAT"
    assert {first.id, second.id} == set(report.formal["new_conflicts"][0]["decision_ids"])
    assert review.to_json(report)["formal"] == report.formal
    assert "Formal verification (advisory)" in review.to_markdown(report)
    assert "New minimal conflict sets: 1" in review.to_markdown(report)
    payload = export.graph_payload(service)
    assert payload["formal"]["status"] == "UNSAT"
    assert set(payload["formal"]["decision_ids"]) == {first.id, second.id}
    assert not payload["edges"]
    html = export.to_html(service, payload)
    assert "formal-conflict" in html and "Attributed assertions" in html
    assert repo_snapshot(git_repo) == before


def test_formal_review_refuses_invalid_or_incomplete_history(git_repo):
    from decigraph import review
    from decigraph.formal_reporting import review_formal, graph_formal
    service = DecisionService(git_repo)
    first = accepted(service, "First requirement", 1)
    before = review.State(decisions={first.id: first})
    after = review.State(decisions={first.id: first}, unreadable=["broken.md"])
    assert review_formal(before, after, [])["status"] == "UNKNOWN"
    assert review_formal(before, before, [], shallow=True)["status"] == "UNKNOWN"
    assert review_formal(before, before, [review.Finding("example", "error", "Invalid")])["status"] == "UNKNOWN"
    assert graph_formal([first], integrity_errors=True)["status"] == "UNKNOWN"
    assert graph_formal([Decision(title="No constraints", summary="Plain record")]) is None


def test_formal_historical_landing_lookup_stays_at_pinned_ref(git_repo):
    from decigraph import review
    service = DecisionService(git_repo)
    a = accepted(service, "Earlier formal record")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "First snapshot")
    first_ref = git(git_repo, "rev-parse", "HEAD").strip()
    b = accepted(service, "Later formal record")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Later snapshot")
    old = review._landing_times(git_repo, ".decisions", ref=first_ref)
    new = review._landing_times(git_repo, ".decisions", ref="HEAD")
    assert old and set(old) < set(new)
    pinned = read_committed_snapshot(git_repo, first_ref)
    assert {c.decision_id for c in pinned.snapshot.constraints} == {a.id}
    assert b.id not in pinned.decision_hashes
    assert pinned.provenance()["historical_policy_replay"] in ("checked", "checked_with_warnings")


def test_formal_shallow_history_is_not_reported_as_checked(git_repo, tmp_path):
    import subprocess
    service = DecisionService(git_repo)
    accepted(service, "Shallow history decision")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Decision")
    git(git_repo, "commit", "--allow-empty", "-qm", "Later commit")
    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", git_repo.as_uri(), str(clone)], check=True)
    assert git(clone, "rev-parse", "--is-shallow-repository").strip() == "true"
    with pytest.raises(CompileError, match="shallow"):
        read_committed_snapshot(clone)


def test_formal_review_reports_unknown_in_shallow_clone_with_merge_base(git_repo, tmp_path):
    import subprocess
    from decigraph import review
    service = DecisionService(git_repo)
    accepted(service, "Shallow review decision")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Decision")
    git(git_repo, "commit", "--allow-empty", "-qm", "Later commit")
    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", git_repo.as_uri(), str(clone)], check=True)
    report = review.review(clone, "HEAD", "HEAD")
    assert not report.shallow  # A merge base exists despite truncated ancestry.
    assert report.formal["status"] == "UNKNOWN"
    assert report.formal["coverage"] == "incomplete"


def test_formal_bulk_import_and_agent_paths_preserve_approval_binding(git_repo):
    from decigraph.service.errors import PolicyViolation

    service = DecisionService(git_repo)
    author = Actor.human("author@example.com")
    reviewer = Actor.human("reviewer@example.com")
    bot = Actor.agent("bot", on_behalf_of="author@example.com")
    original = accepted(service, "Source approval")
    forged = Decision.model_validate({**original.model_dump(), "id": proposal("New id").id,
                                      "formalization": formal(2)})
    imported = service.propose_many([forged], actor=author).decisions[0]
    assert imported.status == "proposed" and not imported.approvals and imported.approval is None
    with pytest.raises(PolicyViolation):
        service.sign_off_many("accept", [imported.id], actor=bot)
    result = service.sign_off_many("accept", [imported.id], actor=reviewer)
    assert len(result.decisions) == 1
    final = result.decisions[0]
    assert final.status == "accepted"
    assert final.approvals[0].content_hash == final.text_digest() != original.text_digest()
    assert snapshot_from_decisions([final]).decisions[0].coverage == "complete"


def test_formal_merge_refuses_divergent_constraints_and_stale_votes(git_repo):
    from decigraph.merge_driver import merge_decisions

    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    author = Actor.human("author@example.com")
    item = service.propose(proposal("Merge policy"), actor=author).decisions[0]
    base = render_markdown(item)
    voted = service.approve(item.id, actor=Actor.human("bob@example.com")).decisions[0]
    amended = service.amend(item.id, actor=author, formalization=formal(2)).decisions[0]
    assert merge_decisions(render_markdown(voted), render_markdown(amended), base, required=2) is None


def test_formal_duplicate_identity_and_corrupt_committed_journal_fail_closed(git_repo):
    service = DecisionService(git_repo)
    item = accepted(service, "Integrity policy")
    with pytest.raises(CompileError, match="duplicate decision identity"):
        snapshot_from_decisions([item, item])
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Valid formal record")
    valid_ref = git(git_repo, "rev-parse", "HEAD").strip()
    journal = next((git_repo / ".decisions" / "journal").glob("*.json"))
    journal.write_text("{invalid json", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Corrupt journal")
    with pytest.raises(CompileError, match="unreadable"):
        read_committed_snapshot(git_repo)
    assert read_committed_snapshot(git_repo, valid_ref).commit == valid_ref


def test_formal_supersession_requires_approved_replacement_and_changes_projection(git_repo):
    from decigraph.service.errors import PolicyViolation

    service = DecisionService(git_repo)
    old = accepted(service, "Original policy", 1)
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    author = Actor.human("author@example.com")
    before = repo_snapshot(git_repo)
    with pytest.raises(PolicyViolation):
        service.supersede(old.id, proposal("Replacement policy", 2), actor=author)
    assert repo_snapshot(git_repo) == before
    replacement = service.propose(proposal("Replacement policy", 2), actor=author).decisions[0]
    service.approve(replacement.id, actor=Actor.human("bob@example.com"))
    with pytest.raises(InvalidAction):
        service.supersede(old.id, replacement.id, actor=author)
    service.approve(replacement.id, actor=Actor.human("carol@example.com"))
    service.supersede(old.id, replacement.id, actor=author)
    snapshot = snapshot_from_decisions(service.list())
    assert {d.decision_id for d in snapshot.decisions} == {replacement.id}
    assert {c.decision_id for c in snapshot.constraints} == {replacement.id}


def test_formal_committed_snapshot_rejects_duplicate_journal_event(git_repo):
    service = DecisionService(git_repo)
    accepted(service, "Duplicate event policy")
    journal_dir = git_repo / ".decisions" / "journal"
    source = next(journal_dir.glob("*.json"))
    (journal_dir / "duplicate.json").write_bytes(source.read_bytes())
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "Duplicate journal event")
    with pytest.raises(CompileError, match="duplicate"):
        read_committed_snapshot(git_repo)

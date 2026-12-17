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
    assert main(["--root", str(git_repo), "verify-constraints", "--ref", ref, "--json"]) == 0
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

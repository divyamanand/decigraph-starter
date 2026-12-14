"""V1: `decigraph validate` checks every accepted decision against the policy and its own journal."""
import json
from datetime import datetime, timezone

import pytest
from decigraph import Decision, DecisionService, Scope
from decigraph.cli import main
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.service import Actor
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BOT = Actor.agent("bot", on_behalf_of="asha@example.com")
NOW = datetime.now(timezone.utc)


def validate(capsys):
    code = main(["validate", "--json"])
    out = capsys.readouterr().out
    return code, json.loads(out)


def codes(data):
    return [issue["code"] for issue in data["verify"]["issues"]]


def config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


@pytest.fixture
def svc(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    return git_repo, DecisionService(git_repo)


def propose(service, title="Use PostgreSQL", actor=ASHA):
    return service.propose(Decision(title=title, summary="S", scope=Scope(paths=["src/db"])), actor=actor).decisions[0]


def rewrite(service, decision, **fields):
    """Hand-edit a decision file; returns the new file path."""
    path = service.decisions.path_for(decision.id)
    current = parse_markdown(path.read_text(encoding="utf-8"))
    path.write_text(render_markdown(Decision.model_validate({**current.model_dump(), **fields})), encoding="utf-8")
    return path


def signoffs(*people):
    return [{"by": person.label(), "name": person.name, "at": NOW} for person in people]


def test_legitimate_accepts_validate_clean(svc, capsys):
    repo, service = svc
    config(repo, "required_approvals: 2\nallow_self_approval: true\napprovers: [asha@example.com, ben@example.com]\n")
    service = DecisionService(repo)
    two = propose(service)
    service.approve(two.id, actor=ASHA)
    service.approve(two.id, actor=BEN)
    code, data = validate(capsys)
    assert code == 0 and data["valid"] and data["quorum"]["checked"] == 1


def test_agent_accept_is_unconfirmed_not_an_error(svc, capsys):
    repo, service = svc
    decision = propose(service, actor=BOT)
    service.accept(decision.id, actor=BOT)
    code, data = validate(capsys)
    assert code == 0 and data["quorum"] == {"checked": 1, "unverified": 0, "unconfirmed": 1, "grandfathered": 0}
    service.confirm(decision.id, actor=ASHA)
    code, data = validate(capsys)
    assert code == 0 and data["quorum"]["unconfirmed"] == 0


def test_hand_flip_with_fake_approvals_and_matching_hash_fails(svc, capsys):
    """A forger who also writes a journal event with the right hash is still caught by the quorum check."""
    repo, service = svc
    config(repo, "required_approvals: 2\nallow_agent_accept: false\n")
    service = DecisionService(repo)
    decision = propose(service)
    path = rewrite(service, decision, status="accepted", decided_by=ASHA.label(), decided_at=NOW,
                   approval={"mode": "human"}, approvals=signoffs(ASHA, BEN))
    write_event(repo, decision.id, after_hash=hash_of(path), action="amend", before_status="proposed",
                after_status="accepted")
    code, data = validate(capsys)
    assert code == 1 and not data["valid"]
    assert "accepted_without_quorum" in codes(data)
    assert "hash_mismatch" not in codes(data)


def test_hand_flip_without_any_journal_event_for_it_fails(svc, capsys):
    repo, service = svc
    decision = propose(service)
    rewrite(service, decision, status="accepted", decided_by=ASHA.label(), decided_at=NOW,
            approval={"mode": "human"}, approvals=signoffs(ASHA))
    code, data = validate(capsys)
    assert code == 1
    assert {"hash_mismatch", "accepted_without_quorum"} <= set(codes(data))


def test_forged_approve_event_pair_with_wrong_hashes_fails(svc, capsys):
    repo, service = svc
    config(repo, "required_approvals: 2\nallow_agent_accept: false\n")
    service = DecisionService(repo)
    decision = propose(service)
    rewrite(service, decision, status="accepted", decided_by=BEN.label(), decided_at=NOW,
            approval={"mode": "human"}, approvals=signoffs(ASHA, BEN))
    bogus = "sha256:" + "0" * 64
    write_event(repo, decision.id, after_hash=bogus, action="approve", actor=ASHA,
                before_status="proposed", after_status="proposed")
    write_event(repo, decision.id, after_hash=bogus, action="approve", actor=BEN,
                before_status="proposed", after_status="accepted")
    code, data = validate(capsys)
    assert code == 1 and not data["valid"] and "hash_mismatch" in codes(data)


def test_approvals_in_file_but_not_journalled_is_below_quorum(svc, capsys):
    repo, service = svc
    config(repo, "required_approvals: 2\nallow_agent_accept: false\n")
    service = DecisionService(repo)
    decision = propose(service)
    genuine = service.approve(decision.id, actor=ASHA).decisions[0].approvals[0]  # exact journalled vote
    path = rewrite(service, decision, status="accepted", decided_by=BEN.label(), decided_at=NOW,
                   approval={"mode": "human"}, approvals=[genuine.model_dump(mode="python"), *signoffs(BEN)])
    write_event(repo, decision.id, after_hash=hash_of(path), action="amend", before_status="proposed",
                after_status="accepted")
    code, data = validate(capsys)
    assert code == 1
    issue = next(i for i in data["verify"]["issues"] if i["code"] == "accepted_without_quorum")
    assert "1 verified human approval" in issue["message"] and "requires 2" in issue["message"]


def test_missing_metadata_is_reported(svc, capsys):
    repo, service = svc
    decision = propose(service)
    service.accept(decision.id, actor=ASHA)
    path = service.decisions.path_for(decision.id)
    text = path.read_text(encoding="utf-8")
    assert "decided_by:" in text
    # The model refuses accepted without decided_by, so build the file from a dict and strip the field.
    lines = [line for line in text.splitlines() if not line.startswith("decided_by:")]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    code, data = validate(capsys)
    assert code == 1  # unreadable (model refuses) or missing metadata: either way not valid


def test_agent_accept_forged_when_policy_forbids_agents(svc, capsys):
    repo, service = svc
    decision = propose(service)
    service.accept(decision.id, actor=BOT)
    config(repo, "allow_agent_accept: false\n")
    code, data = validate(capsys)
    assert code == 1 and "accepted_without_quorum" in codes(data)


def test_forged_confirmation_without_journal_event_fails(svc, capsys):
    repo, service = svc
    decision = propose(service, actor=BOT)
    service.accept(decision.id, actor=BOT)
    path = rewrite(service, decision, approval={"mode": "agent", "confirmed_by": BEN.label(), "confirmed_at": NOW})
    write_event(repo, decision.id, after_hash=hash_of(path), action="amend")
    code, data = validate(capsys)
    assert code == 1 and "accepted_without_quorum" in codes(data)


def test_legacy_decisions_are_exempt_and_counted_unverified(svc, capsys):
    repo, service = svc
    decision = propose(service)
    service.accept(decision.id, actor=ASHA)
    journal = repo / ".decisions" / "journal"
    for event in journal.glob("*.json"):
        data = json.loads(event.read_text(encoding="utf-8"))
        data["schema_version"] = "1.0"
        data.pop("prev_hash", None)
        for change in data["changes"]:
            change.pop("after_hash", None)
        event.write_text(json.dumps(data), encoding="utf-8")
    config(repo, "required_approvals: 3\n")        # a quorum the legacy decision could never show
    code, data = validate(capsys)
    assert code == 0 and data["quorum"] == {"checked": 0, "unverified": 1, "unconfirmed": 0, "grandfathered": 0}


def test_decision_with_no_events_is_exempt(svc, capsys):
    repo, service = svc
    decision = propose(service)
    service.accept(decision.id, actor=ASHA)
    for event in (repo / ".decisions" / "journal").glob("*.json"):
        event.unlink()
    code, data = validate(capsys)
    assert data["quorum"]["unverified"] == 1 and "accepted_without_quorum" not in codes(data)


def test_accepted_without_approval_record_is_missing_metadata(svc, capsys):
    repo, service = svc
    decision = propose(service)
    service.accept(decision.id, actor=ASHA)
    path = rewrite(service, decision, approval=None)
    write_event(repo, decision.id, after_hash=hash_of(path), action="amend")
    code, data = validate(capsys)
    assert code == 1 and "accepted_missing_metadata" in codes(data)

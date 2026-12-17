from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from decigraph.schema import Approval, Decision, DecisionStatus, SCHEMA_VERSION
from conftest import decision

def test_decision_has_stable_decigraph_id():
    item = decision("Use PostgreSQL")
    assert item.id.startswith("dec_") and len(item.id) == 36

def test_decision_schema_v14():
    assert decision("A valid title").schema_version == "1.5"
    assert SCHEMA_VERSION == "1.5"


def test_schema_13_and_14_payloads_load_with_or_without_proposed_for():
    for version in ("1.3", "1.4", "1.5"):
        plain = Decision.model_validate({"schema_version": version, "title": "A record", "summary": "S"})
        assert plain.schema_version == "1.5" and plain.proposed_for is None
        with_for = Decision.model_validate({"schema_version": version, "title": "A record", "summary": "S",
                                            "proposed_for": "asha"})
        assert with_for.proposed_for == "asha"


def test_proposed_for_round_trips_and_is_written_as_14():
    from decigraph.repositories.markdown import parse_markdown, render_markdown
    item = Decision.model_validate({"title": "A record", "summary": "S", "proposed_for": "asha"})
    text = render_markdown(item)
    assert "schema_version: '1.5'" in text and "proposed_for: asha" in text
    assert parse_markdown(text) == item

def test_schema_11_payload_loads_and_is_upgraded():
    item = Decision.model_validate({"schema_version": "1.1", "title": "Old record", "summary": "S"})
    assert item.schema_version == "1.5" and item.approval is None and item.approvals == []

def test_schema_12_payload_loads_and_is_upgraded():
    item = Decision.model_validate({"schema_version": "1.2", "title": "Old record", "summary": "S"})
    assert item.schema_version == "1.5"

def test_schema_10_payload_is_rejected():
    with pytest.raises(ValidationError):
        Decision.model_validate({"schema_version": "1.0", "title": "Old record", "summary": "S"})

def test_agent_approval_confirmation_fields_go_together():
    now = datetime.now(timezone.utc)
    Approval(mode="agent")
    Approval(mode="agent", confirmed_by="human:divyam", confirmed_at=now)
    with pytest.raises(ValidationError):
        Approval(mode="agent", confirmed_by="human:divyam")
    with pytest.raises(ValidationError):
        Approval(mode="human", confirmed_by="human:divyam", confirmed_at=now)
    with pytest.raises(ValidationError):
        Approval(mode="agent", confirmed_by="human:divyam", confirmed_at=datetime(2026, 1, 1))

def test_decision_records_do_not_embed_relationships():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", relationships=[])

def test_accepted_decision_requires_decision_metadata():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", status="accepted")

def test_accepted_decision_with_metadata_is_valid():
    item = decision("Use PostgreSQL", status=DecisionStatus.ACCEPTED)
    assert item.status == DecisionStatus.ACCEPTED

def test_timezone_naive_timestamps_are_rejected():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", created_at=datetime(2026, 1, 1))

def test_duplicate_scope_values_are_removed():
    item = decision("Use PostgreSQL", components=["payments", "payments"])
    assert item.scope.components == ["payments"]

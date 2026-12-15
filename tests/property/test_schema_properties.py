from hypothesis import given
import pytest
from pydantic import ValidationError
from decigraph.schema import Decision
from decigraph.repositories.markdown import render_markdown, parse_markdown
from .strategies import decisions, invalid_ids

@given(decisions())
def test_record_roundtrips(record):
    assert Decision.model_validate_json(record.model_dump_json()) == record
    assert parse_markdown(render_markdown(record)) == record

@given(invalid_ids)
def test_invalid_decision_ids(identifier):
    with pytest.raises(ValidationError):
        Decision(id=identifier, title="Valid title", summary="S")

from hypothesis import strategies as st

@given(decisions(), st.sampled_from(["unknown_status","path_escape","revision_zero","extra","missing_decider","bad_timestamp"]))
def test_malformed_decisions_rejected(record,kind):
    data=record.model_dump(mode="json")
    if kind=="unknown_status": data["status"]="unknown"
    elif kind=="path_escape": data["scope"]["paths"]=["../private"]
    elif kind=="revision_zero": data["revision"]=0
    elif kind=="extra": data["unexpected"]=True
    elif kind=="missing_decider":
        data.update(status="accepted",decided_by=None)
    else: data["created_at"]="2026-01-01T00:00:00"
    with pytest.raises(ValidationError):
        Decision.model_validate(data)

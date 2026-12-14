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

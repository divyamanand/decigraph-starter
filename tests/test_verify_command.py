"""A8: `decigraph verify` checks the whole history of the working tree; validate runs it too."""
import json

import pytest
from decigraph.cli import main
from decigraph.repositories.markdown import parse_markdown
from forge import write_event
from test_clean_workflows import build_feature_branch, cli  # noqa: F401  (fixture and builder)


def run(capsys, *args):
    code = main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def verify_json(capsys, *extra):
    code, out, _ = run(capsys, "verify", "--json", *extra)
    return code, json.loads(out)


def journal(repo):
    return sorted((repo / ".decisions" / "journal").glob("*.json"))


def decisions(repo):
    return sorted((repo / ".decisions" / "decisions").glob("*.md"))


@pytest.fixture
def repo(cli, capsys):
    build_feature_branch(cli)
    capsys.readouterr()
    return cli.repo


def test_untouched_history_verifies_with_zero_findings(repo, capsys):
    code, data = verify_json(capsys)
    assert code == 0 and data["ok"] and data["issues"] == []
    assert data["records"] == data["records_verified"] > 0 and data["records_unverified"] == 0
    code, out, _ = run(capsys, "verify")
    assert code == 0 and out.startswith("verify: ok")


def test_hand_edited_decision_fails(repo, capsys):
    path = decisions(repo)[0]
    original = parse_markdown(path.read_text(encoding="utf-8"))
    path.write_text(path.read_text(encoding="utf-8").replace("title:", "title: X", 1), encoding="utf-8")
    code, data = verify_json(capsys)
    codes = {i["code"] for i in data["issues"]}
    # Which decision sorts first is random. Every accepted human vote also loses its text provenance.
    expected = {"hash_mismatch"}
    if original.approvals:
        expected.add("approval_hash_mismatch")
        if original.status == "accepted":
            expected.update({"approval_provenance_missing", "accepted_without_quorum"})
    assert code == 1 and codes == expected
    assert all(i["decision_ids"] == [path.stem] for i in data["issues"])


def test_rewritten_after_hash_in_a_journal_event_fails(repo, capsys):
    event = next(p for p in reversed(journal(repo)) if json.loads(p.read_text(encoding="utf-8"))["changes"])
    data = json.loads(event.read_text(encoding="utf-8"))
    for change in data["changes"]:
        if change.get("after_hash"):
            change["after_hash"] = "sha256:" + "f" * 64
    event.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    code, result = verify_json(capsys)
    assert code == 1 and "hash_mismatch" in {i["code"] for i in result["issues"]}


def test_removed_and_inserted_events_break_the_chain(repo, capsys):
    journal(repo)[-3].unlink()
    code, data = verify_json(capsys)
    assert code == 1 and "chain_broken" in {i["code"] for i in data["issues"]}


def test_deleted_decision_file_fails(repo, capsys):
    decisions(repo)[0].unlink()
    code, data = verify_json(capsys)
    assert code == 1 and "decision_missing" in {i["code"] for i in data["issues"]}


def test_unparseable_event_fails(repo, capsys):
    journal(repo)[0].write_text("{not json", encoding="utf-8")
    code, data = verify_json(capsys)
    assert code == 1 and "unreadable_record" in {i["code"] for i in data["issues"]}


def test_legacy_events_are_unverified_not_failures(repo, capsys):
    for path in journal(repo):
        data = json.loads(path.read_text(encoding="utf-8"))
        data["schema_version"] = "1.0"
        data["prev_hash"] = None
        # Represent actual schema 1.0 bytes, not an invalid hybrid of schemas.
        data.pop("stream_parents", None)
        data.pop("join_parents", None)
        for change in data["changes"]:
            change.pop("after_hash", None)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    from decigraph import journal_witness
    journal_witness.forget(repo)       # the rewrite above stands in for a migration; the old witness no longer applies
    code, data = verify_json(capsys)
    assert code == 0 and data["ok"]
    assert data["events_unverified"] == data["events"] > 0 and data["records_verified"] == 0
    assert data["records_unverified"] == data["records"]


def test_validate_runs_verify_and_prints_its_summary(repo, capsys):
    code, out, _ = run(capsys, "validate")
    assert code == 0 and "verify: ok" in out
    path = decisions(repo)[0]
    path.write_text(path.read_text(encoding="utf-8").replace("title:", "title: X", 1), encoding="utf-8")
    code, out, _ = run(capsys, "validate")
    assert code == 1 and "verify: FAILED" in out and "hash_mismatch" in out
    code, out, _ = run(capsys, "validate", "--json")
    data = json.loads(out)
    assert code == 1 and data["verify"]["ok"] is False


def test_forged_event_written_by_hand_is_caught_by_verify(repo, capsys):
    path = decisions(repo)[0]
    path.write_text(path.read_text(encoding="utf-8").replace("title:", "title: X", 1), encoding="utf-8")
    write_event(repo, path.stem, after_hash="sha256:" + "0" * 64)
    code, data = verify_json(capsys)
    assert code == 1 and "hash_mismatch" in {i["code"] for i in data["issues"]}

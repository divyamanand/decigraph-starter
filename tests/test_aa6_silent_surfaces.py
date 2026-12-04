"""AA6 (H44, H45): silent surfaces. Meta files, duplicate config keys, the newest journal event, path case."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, doctor, meta_files, review
from decigraph.service import Actor
from decigraph.service.errors import InvalidConfig, InvalidAction, PolicyViolation
from decigraph.service.policy import DecisionPolicy
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def base(git_repo):
    """main: init-style meta files and one proposed decision; then a feature branch."""
    service = DecisionService(git_repo)
    folder = git_repo / ".decisions"
    (folder / ".gitignore").write_text(meta_files.IGNORE_TEXT, encoding="utf-8")
    (folder / ".gitattributes").write_text(meta_files.ATTRIBUTES_TEXT, encoding="utf-8")
    service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service


def error_codes(report):
    return [f.code for f in report.findings if f.level == "error" and f.new]


# ------------------------------------------------------------- (1) meta files

@pytest.mark.parametrize("name,text", [
    (".gitignore", meta_files.IGNORE_TEXT + "journal/*.json\n"),
    (".gitignore", meta_files.IGNORE_TEXT + "decisions/\n"),
    (".gitattributes", meta_files.ATTRIBUTES_TEXT + "journal/*.json merge=ours\n"),
    (".gitattributes", "* text eol=lf\n"),
])
def test_review_flags_a_changed_meta_file(base, name, text):
    repo, _ = base
    (repo / ".decisions" / name).write_text(text, encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert "decision_meta_file_changed" in error_codes(report)
    finding = next(f for f in report.findings if f.code == "decision_meta_file_changed")
    assert name in finding.message and finding.path == f".decisions/{name}"
    assert report.failed("errors")


def test_review_flags_a_deleted_meta_file(base):
    repo, _ = base
    (repo / ".decisions" / ".gitattributes").unlink()
    commit(repo)
    assert "decision_meta_file_changed" in error_codes(review.review(repo, "main", "HEAD"))


def test_review_accepts_a_meta_file_that_equals_what_init_writes(base):
    repo, _ = base
    (repo / ".decisions" / ".gitignore").write_text("# header\n.lock\n\ngraph/index/\n*.tmp\n", encoding="utf-8")
    commit(repo)
    assert "decision_meta_file_changed" not in [f.code for f in review.review(repo, "main", "HEAD").findings]


def test_review_restoring_a_broken_meta_file_is_fine(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("journal/*.json\n", encoding="utf-8")
    service.propose(Decision(title="Title", summary="S", scope=Scope(paths=["src"])), actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions" / ".gitignore").write_text(meta_files.IGNORE_TEXT, encoding="utf-8")
    commit(git_repo)
    assert "decision_meta_file_changed" not in [f.code for f in review.review(git_repo, "main", "HEAD").findings]


def test_verify_and_doctor_flag_ignore_rules_that_hide_records(base):
    repo, _ = base
    (repo / ".decisions" / ".gitignore").write_text(meta_files.IGNORE_TEXT + "journal/*.json\n", encoding="utf-8")
    result = review.verify_worktree(repo)
    assert "decision_meta_file_changed" in {issue.code for issue in result.errors}
    data = doctor.inspect(repo, False, DecisionPolicy(), [])
    assert any("journal" in w and "ignore" in w.lower() for w in data["warnings"])


def test_verify_and_doctor_are_quiet_with_the_init_rules(base):
    repo, _ = base
    assert review.verify_worktree(repo).ok
    data = doctor.inspect(repo, False, DecisionPolicy(), [])
    assert not any("ignore" in w.lower() for w in data["warnings"])


# --------------------------------------------------- (2) duplicate config keys

DUPLICATE = "required_approvals: 2\nallow_agent_accept: false\nrequired_approvals: 1\n"


def test_duplicate_top_level_key_is_a_config_error():
    with pytest.raises(InvalidConfig, match="duplicate"):
        DecisionPolicy.parse(DUPLICATE)


def test_duplicate_nested_key_is_a_config_error():
    text = "path_approvers:\n  - path: a\n    approvers: [a@x.io]\n    path: b\n"
    with pytest.raises(InvalidConfig, match="duplicate"):
        DecisionPolicy.parse(text)


def test_duplicate_key_in_the_file_stops_the_service(git_repo):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / "config.yaml").write_text(DUPLICATE, encoding="utf-8")
    with pytest.raises(InvalidConfig):
        DecisionService(git_repo).propose(Decision(title="Title", summary="S"), actor=ASHA)


def test_review_reports_duplicate_keys_as_unusable_config(base):
    repo, _ = base
    (repo / ".decisions" / "config.yaml").write_text(DUPLICATE, encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    finding = next(f for f in report.findings if f.code == "policy_invalid")
    assert "cannot be used" in finding.message and "duplicate" in finding.message


def test_verify_reports_unusable_config(base):
    repo, _ = base
    (repo / ".decisions" / "config.yaml").write_text(DUPLICATE, encoding="utf-8")
    assert "policy_invalid" in {issue.code for issue in review.verify_worktree(repo).errors}


# --------------------------------------------- (3) newest journal event edited

def newest_event(repo):
    return sorted((repo / ".decisions" / "journal").glob("*.json"))[-1]


@pytest.mark.parametrize("field,value", [("note", "forged note"), ("action", "confirm")])
def test_editing_the_newest_journal_event_in_place_fails_verify(base, field, value):
    repo, service = base
    d = service.propose(Decision(title="Newest", summary="S", scope=Scope(paths=["src/n"])), actor=BEN).decisions[0]
    service.accept(d.id, actor=ASHA)
    assert review.verify_worktree(repo).ok
    path = newest_event(repo)
    data = json.loads(path.read_text(encoding="utf-8"))
    data[field] = value
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = review.verify_worktree(repo)
    assert "journal_event_edited" in {issue.code for issue in result.errors}


def test_events_written_normally_never_trip_the_witness(base):
    repo, service = base
    d = service.propose(Decision(title="Second", summary="S", scope=Scope(paths=["src/x"])), actor=BEN).decisions[0]
    service.approve(d.id, actor=ASHA)
    service.amend(d.id, actor=ASHA, scope=Scope(paths=["src/y"]))
    assert review.verify_worktree(repo).ok


# ------------------------------------------------------ (4) case-insensitive

RULES = "path_approvers:\n  - path: services/billing/**\n    approvers: [bill@example.com]\n"
BILL = Actor.human("bill@example.com")


@pytest.mark.parametrize("path", ["Services/Billing/api.py", "SERVICES/billing/x/y.py", "services/BILLING"])
def test_path_rule_matches_regardless_of_case(path):
    policy = DecisionPolicy.parse(RULES)
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", ASHA, Scope(paths=[path]))
    policy.check_scope("accept", BILL, Scope(paths=[path]))


def test_rule_written_in_another_case_still_governs():
    policy = DecisionPolicy.parse("path_approvers:\n  - path: Services/Billing/**\n    approvers: [bill@example.com]\n")
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", ASHA, Scope(paths=["services/billing/a.py"]))


def test_component_paths_and_names_match_regardless_of_case():
    policy = DecisionPolicy.parse(RULES + "component_paths:\n  Billing: [Services/Billing]\n")
    with pytest.raises(PolicyViolation):
        policy.check_scope("accept", ASHA, Scope(components=["billing"]))
    policy.check_scope("accept", BILL, Scope(components=["BILLING"]))


def test_scope_that_differs_only_in_case_from_a_tracked_path_is_rejected(git_repo):
    (git_repo / "services" / "billing").mkdir(parents=True)
    (git_repo / "services" / "billing" / "api.py").write_text("x", encoding="utf-8")
    commit(git_repo, "code")
    service = DecisionService(git_repo)
    with pytest.raises(InvalidAction, match="differs only in letter case"):
        service.propose(Decision(title="Title", summary="S", scope=Scope(paths=["Services/Billing"])), actor=ASHA)
    with pytest.raises(InvalidAction, match="services/billing"):
        service.propose(Decision(title="Title", summary="S", scope=Scope(paths=["services/Billing/api.py"])), actor=ASHA)
    ok = service.propose(Decision(title="Title", summary="S", scope=Scope(paths=["services/billing"])), actor=ASHA)
    assert ok.decisions


def test_amending_scope_to_a_case_variant_is_rejected(git_repo):
    (git_repo / "services" / "billing").mkdir(parents=True)
    (git_repo / "services" / "billing" / "api.py").write_text("x", encoding="utf-8")
    commit(git_repo, "code")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Title", summary="S", scope=Scope(paths=["services/billing"])), actor=ASHA).decisions[0]
    with pytest.raises(InvalidAction, match="letter case"):
        service.amend(d.id, actor=ASHA, scope=Scope(paths=["Services/billing"]))

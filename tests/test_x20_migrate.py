"""X20.3: `decigraph migrate` journals what it rewrites; review treats a pure schema migration as info."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.integrity import content_hash
from decigraph.migrate import migrate
from decigraph.service import Actor
from decigraph.service.policy import PolicyViolation
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def codes(report, code):
    return [f for f in report.findings if f.code == code]


def downgrade(path, version="1.3"):
    text = path.read_text(encoding="utf-8")
    assert "schema_version: '1.4'" in text
    path.write_text(text.replace("schema_version: '1.4'", f"schema_version: '{version}'", 1), encoding="utf-8")


def journal_names(repo):
    return sorted(p.name for p in (repo / ".decisions" / "journal").glob("*.json"))


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    accepted = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                               actor=ASHA).decisions[0]
    service.accept(accepted.id, actor=ASHA)
    commit(git_repo, "Start")
    return git_repo, service, accepted


def test_migrate_appends_a_journaled_event_per_record_and_keeps_the_chain(project):
    repo, service, accepted = project
    path = service.decisions.path_for(accepted.id)
    downgrade(path)
    before = journal_names(repo)
    result = migrate(repo, actor=ASHA)
    assert result.migrated == [accepted.id]
    added = sorted(set(journal_names(repo)) - set(before))
    assert len(added) == 1
    event = json.loads((repo / ".decisions" / "journal" / added[0]).read_text(encoding="utf-8"))
    assert event["action"] == "migrate" and event["decision_ids"] == [accepted.id]
    assert event["changes"][0]["after_hash"] == content_hash(path.read_bytes())
    assert event["prev_hash"]
    assert review.verify_worktree(repo).ok


def test_migrate_event_does_not_make_the_migrator_a_participant(project):
    repo, service, accepted = project
    downgrade(service.decisions.path_for(accepted.id))
    migrate(repo, actor=Actor.human("zed@example.com"))
    assert "human:zed@example.com" not in [p.label for p in service.participants(accepted.id)]


def test_migrate_dry_run_writes_no_event(project):
    repo, service, accepted = project
    downgrade(service.decisions.path_for(accepted.id))
    before = journal_names(repo)
    result = migrate(repo, dry_run=True)
    assert result.would_migrate == [accepted.id] and journal_names(repo) == before


def test_migrate_refuses_an_actor_the_policy_does_not_allow(project):
    repo, service, accepted = project
    (repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com]\n", encoding="utf-8")
    path = service.decisions.path_for(accepted.id)
    downgrade(path)
    snapshot, before = path.read_bytes(), journal_names(repo)
    with pytest.raises(PolicyViolation):
        migrate(repo, actor=Actor.human("mallory@example.com"))
    assert path.read_bytes() == snapshot and journal_names(repo) == before


def _base_with_old_schema(repo, service, accepted):
    downgrade(service.decisions.path_for(accepted.id))
    commit(repo, "old schema on base")
    git(repo, "checkout", "-q", "-b", "migration")


def test_review_treats_a_pure_migration_as_info_not_error(project):
    repo, service, accepted = project
    _base_with_old_schema(repo, service, accepted)
    migrate(repo, actor=ASHA)
    commit(repo, "migrate")
    report = review.review(repo, "main", "HEAD")
    assert not [f for f in report.findings if f.level == "error"], report.findings
    assert [f.level for f in codes(report, "schema_migrated")] == ["info"]
    assert not report.failed("errors")


def test_a_migrate_event_cannot_launder_a_text_change(project):
    repo, service, accepted = project
    git(repo, "checkout", "-q", "-b", "evil")
    path = service.decisions.path_for(accepted.id)
    path.write_text(path.read_text(encoding="utf-8").replace("title: Use PostgreSQL", "title: Use Oracle"),
                    encoding="utf-8")
    write_event(repo, accepted.id, after_hash=hash_of(path), action="migrate")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert report.failed("errors")
    assert codes(report, "accepted_content_changed") or codes(report, "migrate_not_pure")


def test_a_migrate_event_by_a_non_approver_is_a_policy_violation(project):
    repo, service, accepted = project
    (repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com]\n", encoding="utf-8")
    commit(repo, "policy")
    _base_with_old_schema(repo, service, accepted)
    migrate(repo, actor=ASHA)
    for name in journal_names(repo):
        file = repo / ".decisions" / "journal" / name
        data = json.loads(file.read_text(encoding="utf-8"))
        if data["action"] == "migrate":
            data["actor"]["id"] = "mallory@example.com"
            file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    commit(repo, "migrate")
    report = review.review(repo, "main", "HEAD")
    assert codes(report, "policy_violation") and report.failed("errors")

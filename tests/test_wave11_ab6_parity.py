"""H53 (AB6): whole-tree verify/validate see what review sees, and review reports removed governance files."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
DEV = Actor.human("dev@example.com", name="Dev")

GITIGNORE = "graph/index/\n.lock\n"


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def init(repo, config="", extra=None):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    if extra:
        extra(repo)
    return service


def verify_codes(repo):
    result = review.verify_worktree(repo)
    return {(i.code, i.level) for i in result.issues}, result


def cli_run(capsys, *args):
    code = main(list(args))
    out = capsys.readouterr()
    return code, out.out + out.err


# ------------------------------------------------------------------ (1) hand-deleted edge file

def test_hand_deleted_edge_file_is_an_error_in_verify_and_validate(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = init(git_repo)
    a = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S"), actor=ASHA).decisions[0]
    service.link(a.id, "conflicts_with", b.id, actor=ASHA)
    commit(git_repo, "start")
    assert ("edge_file_missing", "error") not in verify_codes(git_repo)[0]
    edge_file = next((git_repo / ".decisions" / "graph" / "edges").glob("*.json"))
    edge_file.unlink()
    codes, result = verify_codes(git_repo)
    assert ("edge_file_missing", "error") in codes and not result.ok
    code, out = cli_run(capsys, "verify")
    assert code == 1 and "edge_file_missing" in out
    code, out = cli_run(capsys, "validate")
    assert code == 1 and "edge_file_missing" in out


def test_edge_removed_by_unlink_is_not_missing(git_repo):
    service = init(git_repo)
    a = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S"), actor=ASHA).decisions[0]
    service.link(a.id, "related_to", b.id, actor=ASHA, note="independent: different data")
    service.unlink(a.id, "related_to", b.id, actor=ASHA)
    assert not [c for c in verify_codes(git_repo)[0] if c[0] == "edge_file_missing"]


# ------------------------------------------------------------------ (2) approvers / path_approvers replay

PATHS = "path_approvers:\n  - path: src/pay/**\n    approvers: [cara@example.com]\n"


def loosen_use_restore(repo, config, actor):
    """The base config is strict; the branch loosens it locally, decides with it, and restores it before committing."""
    service = init(repo, config)
    proposal = service.propose(Decision(title="Use Stripe", summary="S", scope=Scope(paths=["src/pay"])),
                               actor=ASHA).decisions[0]
    commit(repo, "start")
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / ".decisions" / "config.yaml").write_text("", encoding="utf-8")
    DecisionService(repo).accept(proposal.id, actor=actor)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    commit(repo, "accept under a loosened config, then restore it")
    return proposal


def test_path_approvers_violation_replayed_against_the_config_of_its_day(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    loosen_use_restore(git_repo, PATHS, DEV)
    codes, result = verify_codes(git_repo)
    assert ("policy_violation", "error") in codes and not result.ok
    assert "as committed when the event was written" in next(i.message for i in result.issues if i.code == "policy_violation")
    code, out = cli_run(capsys, "validate")
    assert code == 1 and "policy_violation" in out
    # and review (the base branch's rules) says the same
    assert any(f.code == "policy_violation" for f in review.review(git_repo, "main", "HEAD").findings)


def test_approvers_violation_replayed(git_repo):
    loosen_use_restore(git_repo, "approvers: [asha@example.com, cara@example.com]\n", DEV)
    assert ("policy_violation", "error") in verify_codes(git_repo)[0]


def test_listed_approver_passes_the_replay(git_repo):
    loosen_use_restore(git_repo, PATHS, CARA)
    assert not [c for c in verify_codes(git_repo)[0] if c[0] == "policy_violation"]


def test_without_config_history_the_replay_uses_the_current_config_and_only_warns(git_repo):
    service = init(git_repo, PATHS)                           # config never committed: no history
    proposal = service.propose(Decision(title="Use Stripe", summary="S", scope=Scope(paths=["src/pay"])),
                               actor=ASHA).decisions[0]
    service.accept(proposal.id, actor=CARA)
    git(git_repo, "add", "-A")
    (git_repo / ".decisions" / "config.yaml").write_text(
        "path_approvers:\n  - path: src/pay/**\n    approvers: [dev@example.com]\n", encoding="utf-8")
    codes, result = verify_codes(git_repo)
    assert ("policy_violation", "warning") in codes and ("policy_violation", "error") not in codes
    assert "current" in next(i.message for i in result.issues if i.code == "policy_violation")
    assert result.ok


# ------------------------------------------------------------------ (3) second agent id accepts its principal's proposal

def second_agent(repo, commit_config=True):
    config = "allow_self_approval: false\nallow_agent_accept: true\n"
    service = init(repo, config)
    a = Actor.agent("agent-a", on_behalf_of="asha@example.com")
    b = Actor.agent("agent-b", on_behalf_of="asha@example.com")
    proposal = service.propose(Decision(title="Use Redis", summary="S"), actor=a).decisions[0]
    if commit_config:
        commit(repo, "start")
    (repo / ".decisions" / "config.yaml").write_text("allow_self_approval: true\nallow_agent_accept: true\n", encoding="utf-8")
    DecisionService(repo).accept(proposal.id, actor=b)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    if commit_config:
        commit(repo, "agent-b accepts what agent-a proposed")


def test_second_agent_id_self_accept_is_an_error_in_verify_and_validate(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    second_agent(git_repo)
    codes, result = verify_codes(git_repo)
    assert ("policy_violation", "error") in codes
    assert "own proposal" in next(i.message for i in result.issues if i.code == "policy_violation")
    code, out = cli_run(capsys, "validate")
    assert code == 1 and "own proposal" in out


def test_second_agent_id_self_accept_is_an_error_even_without_history(git_repo):
    second_agent(git_repo, commit_config=False)
    assert ("policy_violation", "error") in verify_codes(git_repo)[0]


def test_self_approval_allowed_by_the_config_of_its_day_passes(git_repo):
    service = init(git_repo, "allow_self_approval: true\nallow_agent_accept: true\n")
    proposal = service.propose(Decision(title="Use Redis", summary="S"),
                               actor=Actor.agent("agent-a", on_behalf_of="asha@example.com")).decisions[0]
    service.accept(proposal.id, actor=Actor.agent("agent-b", on_behalf_of="asha@example.com"))
    commit(git_repo, "start")
    assert not [c for c in verify_codes(git_repo)[0] if c[0] == "policy_violation"]


# ------------------------------------------------------------------ (4) governance files removed

WORKFLOW = "name: Decision review\non: pull_request\njobs:\n  review:\n    runs-on: ubuntu-latest\n    steps:\n      - run: decigraph review --base origin/main\n"


def governed(repo, config=""):
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "decisions.yml").write_text(WORKFLOW, encoding="utf-8")
    (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @owners\n/.github/ @owners\n", encoding="utf-8")
    service = init(repo, config)
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(repo, "start")
    git(repo, "checkout", "-q", "-b", "feature")


def removed(repo):
    return [f for f in review.review(repo, "main", "HEAD").findings if f.code == "governance_file_removed"]


def test_removed_codeowners_entry_is_reported(git_repo):
    governed(git_repo)
    (git_repo / ".github" / "CODEOWNERS").write_text("/.github/ @owners\n", encoding="utf-8")
    commit(git_repo)
    found = removed(git_repo)
    assert len(found) == 1 and found[0].level == "error" and "CODEOWNERS" in found[0].message


def test_emptied_codeowners_entry_and_deleted_file_are_reported(git_repo):
    governed(git_repo)
    (git_repo / ".github" / "CODEOWNERS").write_text("/.decisions/\n", encoding="utf-8")
    commit(git_repo)
    assert len(removed(git_repo)) == 1
    (git_repo / ".github" / "CODEOWNERS").unlink()
    commit(git_repo)
    assert len(removed(git_repo)) == 1


def test_removed_review_workflow_is_reported(git_repo):
    governed(git_repo)
    (git_repo / ".github" / "workflows" / "decisions.yml").unlink()
    commit(git_repo)
    found = removed(git_repo)
    assert len(found) == 1 and "decigraph review" in found[0].message


def test_workflow_rewritten_to_not_run_review_is_reported_but_other_edits_are_not(git_repo):
    governed(git_repo)
    path = git_repo / ".github" / "workflows" / "decisions.yml"
    path.write_text(WORKFLOW.replace("on: pull_request", "on: [pull_request, merge_group]"), encoding="utf-8")
    commit(git_repo)
    assert removed(git_repo) == []
    path.write_text("name: nothing\non: push\njobs: {}\n", encoding="utf-8")
    commit(git_repo)
    assert len(removed(git_repo)) == 1


def test_removed_identities_map_is_reported(git_repo):
    governed(git_repo, "identities: {asha@example.com: asha-gh}\n")
    (git_repo / ".decisions" / "config.yaml").write_text("", encoding="utf-8")
    commit(git_repo)
    found = removed(git_repo)
    assert len(found) == 1 and "identities" in found[0].message


def test_nothing_is_reported_when_the_base_had_none_of_them(git_repo):
    service = init(git_repo)
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA)
    commit(git_repo)
    assert removed(git_repo) == []


def test_governance_removal_fails_the_tamper_tier(git_repo):
    governed(git_repo)
    (git_repo / ".github" / "workflows" / "decisions.yml").unlink()
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert any(f.code == "governance_file_removed" and f.level == "error" for f in report.findings)

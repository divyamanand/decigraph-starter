"""A wording-only `correct` keeps grandfathering; a backdated self-approved accept is an error in verify/validate;
`decigraph commit` puts the policy files in the first commit."""
from datetime import timedelta

from conftest import git
from test_ac4_policy_grandfathering import ASHA, BEN, NOW, clocked, codes, commit, config, validate

from decigraph import Decision, Scope, review
from decigraph.cli import main
from decigraph.service import Actor

CARA = Actor.human("cara@example.com", name="Cara Diaz")
LOOSE = ("required_approvals: 2\nallow_self_approval: false\n"
         "approvers: [asha@example.com, ben@example.com, cara@example.com]\n")
TIGHT3 = "required_approvals: 3\nallow_self_approval: false\napprovers: [asha@example.com, ben@example.com]\n"


def accepted_then_tightened(repo):
    config(repo, LOOSE)
    commit(repo, "init", when=NOW - timedelta(days=9))
    service = clocked(repo, NOW - timedelta(days=5))
    decision = service.propose(Decision(title="Orders live in PostgreSLQ", summary="Orders live in PostgreSLQ.",
                                        scope=Scope(paths=["src/a.py"])), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=BEN)
    service.approve(decision.id, actor=CARA)
    commit(repo, "decision", when=NOW - timedelta(days=5))
    config(repo, TIGHT3)
    commit(repo, "tighten", when=NOW - timedelta(days=1))
    git(repo, "branch", "base")
    return decision


def test_wording_only_correct_after_tightening_keeps_the_old_standing(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    decision = accepted_then_tightened(git_repo)
    service = clocked(git_repo, NOW - timedelta(hours=5))
    service.correct(decision.id, actor=BEN, reason="typo", title="Orders live in PostgreSQL",
                    summary="Orders live in PostgreSQL.")
    assert service.get(decision.id).status == "accepted"
    commit(git_repo, "correct")
    code, data = validate(capsys)
    assert "accepted_without_quorum" not in codes(data), data["verify"]["issues"]
    assert main(["verify"]) == 0
    report = review.review(git_repo, "base", "HEAD")
    assert not [f for f in report.findings if f.code == "accepted_without_quorum"], report.findings


def test_meaning_changing_correct_after_tightening_is_still_a_new_accept(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    decision = accepted_then_tightened(git_repo)
    service = clocked(git_repo, NOW - timedelta(hours=5))
    service.correct(decision.id, actor=BEN, reason="meaning", summary="Orders live in MySQL.")
    assert service.get(decision.id).status == "proposed"


def test_backdated_self_approved_accept_is_an_error_in_validate(git_repo, monkeypatch, capsys):
    """The policy forbids self-approval and is committed; events dated before it but committed after it are backdated."""
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "policy", when=NOW - timedelta(days=3))
    config(git_repo, "allow_self_approval: true\n")             # the forger loosens the rules locally...
    service = clocked(git_repo, NOW - timedelta(days=8))        # ...and backdates before the committed policy
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=ASHA)
    config(git_repo, "allow_self_approval: false\n")           # ...then restores the committed text
    commit(git_repo, "events landed now")                       # committed today, after the policy
    code, data = validate(capsys)
    levels = {i["level"] for i in data["verify"]["issues"]
              if i["code"] == "policy_violation" and "own proposal" in i["message"]}
    assert levels == {"error"}, data["verify"]["issues"]
    assert code != 0 and main(["verify"]) != 0


def test_old_self_approval_committed_before_any_policy_stays_a_warning(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = clocked(git_repo, NOW - timedelta(days=8))
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=ASHA)
    commit(git_repo, "accept", when=NOW - timedelta(days=8))
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "policy", when=NOW - timedelta(days=3))
    code, data = validate(capsys)
    levels = {i["level"] for i in data["verify"]["issues"] if i["code"] == "policy_violation"}
    assert code == 0 and levels <= {"warning"}, data["verify"]["issues"]


def test_decigraph_commit_includes_the_policy_files_in_the_first_commit(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    main(["init"])
    clocked(git_repo, NOW - timedelta(hours=1)).propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    capsys.readouterr()
    assert main(["commit"]) == 0
    tracked = git(git_repo, "ls-files").split()
    assert ".decisions/config.yaml" in tracked and ".decisions/.gitattributes" in tracked, tracked
    assert git(git_repo, "status", "--porcelain").strip() == ""

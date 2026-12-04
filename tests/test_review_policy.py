"""Review judges a change by the BASE branch's policy, and reports a pull request that weakens it."""
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
AGENT = Actor.agent("claude-code", on_behalf_of="asha@example.com")

APPROVERS = "[asha@example.com, ben@example.com, cara@example.com]"
STRICT = ("allow_agent_accept: false\nrequired_approvals: 2\n"
          f"approvers: {APPROVERS}\nallow_self_approval: false\nverify_approvals: true\n")


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def codes(report, level=None):
    return [f.code for f in report.findings if (level is None or f.level == level) and f.code != "verification_skipped"]


@pytest.fixture
def strict(git_repo):
    """main: a strict policy and one properly accepted decision; then a feature branch."""
    write_config(git_repo, STRICT)
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    d = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    service.approve(d.id, actor=BEN)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service


def test_round_one_repro_relaxing_policy_then_agent_accepts_a_contradiction(strict):
    repo, service = strict
    write_config(repo, "allow_agent_accept: true\nrequired_approvals: 1\nallow_self_approval: true\n")
    rogue = service.propose(Decision(title="Use MongoDB", summary="S", scope=Scope(paths=["src/db"])), actor=AGENT).decisions[0]
    service.accept(rogue.id, actor=AGENT)
    commit(repo, "relax and sneak in")
    report = review.review(repo, "main", "HEAD")
    weakened = [f for f in report.findings if f.code == "policy_weakened"]
    assert weakened and all(f.level == "error" and f.new for f in weakened)
    text = " ".join(f.message for f in weakened)
    for key in ("required_approvals", "allow_agent_accept", "allow_self_approval", "approvers", "verify_approvals"):
        assert key in text
    assert "policy_violation" in codes(report, "error")          # the agent accept is judged by the base rules
    assert report.failed("conflicts") and report.failed("errors") and not report.failed("never")


@pytest.mark.parametrize("head", [
    STRICT.replace("required_approvals: 2", "required_approvals: 1"),
    STRICT.replace(f"approvers: {APPROVERS}", "approvers: []"),
    STRICT.replace("cara@example.com]", "cara@example.com, eve@example.com]"),
    STRICT.replace("allow_self_approval: false", "allow_self_approval: true"),
    STRICT.replace("allow_agent_accept: false", "allow_agent_accept: true"),
    STRICT.replace("verify_approvals: true", "verify_approvals: false"),
    STRICT.replace("verify_approvals: true\n", ""),
])
def test_each_weakening_alone_is_an_error(strict, head):
    repo, _ = strict
    write_config(repo, head)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert codes(report, "error") == ["policy_weakened"]
    assert report.failed("conflicts") and report.failed("errors")


def test_deleting_the_config_is_a_weakening(strict):
    repo, _ = strict
    (repo / ".decisions" / "config.yaml").unlink()
    commit(repo)
    assert "policy_weakened" in codes(review.review(repo, "main", "HEAD"), "error")


def test_working_tree_is_judged_too(strict):
    repo, _ = strict
    write_config(repo, "required_approvals: 1\n")
    assert "policy_weakened" in codes(review.review(repo, "main"), "error")


def test_legitimate_tightening_is_info_only(git_repo):
    write_config(git_repo, "allow_agent_accept: true\nrequired_approvals: 1\napprovers: []\nallow_self_approval: true\n")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, "allow_agent_accept: false\nrequired_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com]\n"
                           "allow_self_approval: false\nverify_approvals: true\n")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert codes(report) == ["policy_strengthened"] and report.findings[0].level == "info"
    assert not report.failed("conflicts") and not report.failed("errors")


def test_unchanged_config_and_comment_only_edits_report_nothing(strict):
    repo, _ = strict
    write_config(repo, "# a note\n" + STRICT)
    commit(repo)
    assert [f for f in review.review(repo, "main", "HEAD").findings if f.code != "verification_skipped"] == []


def test_new_repository_has_no_base_config_so_head_is_the_base(git_repo):
    (git_repo / "README.md").write_text("x\n", encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    DecisionService(git_repo)
    write_config(git_repo, "allow_agent_accept: true\nrequired_approvals: 1\n")
    commit(git_repo)
    assert [f.code for f in review.review(git_repo, "main", "HEAD").findings] == ["policy_bootstrap"]


def test_invalid_head_config_is_an_error(strict):
    repo, _ = strict
    write_config(repo, "required_approvals: lots\n")
    commit(repo)
    assert "policy_invalid" in codes(review.review(repo, "main", "HEAD"), "error")


def test_quorum_and_self_approval_come_from_the_base_not_the_branch(strict):
    repo, service = strict
    write_config(repo, "required_approvals: 1\nallow_self_approval: true\n")
    lone = service.propose(Decision(title="Use Redis", summary="S"), actor=ASHA).decisions[0]
    service.accept(lone.id, actor=ASHA)            # one approval, by the proposer
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    violations = [f for f in report.findings if f.code == "policy_violation"]
    assert violations and {f.level for f in violations} == {"error"}
    text = " ".join(f.message for f in violations)
    assert "2 approvals" in text and "own proposal" in text and "Use Redis" in text


def test_a_change_that_follows_the_base_policy_has_no_violation(strict):
    repo, service = strict
    d = service.propose(Decision(title="Use Redis", summary="S"), actor=CARA).decisions[0]
    commit(repo, "cara", author=("Cara Diaz", "cara@example.com"))
    service.approve(d.id, actor=ASHA)
    commit(repo, "asha")
    service.approve(d.id, actor=BEN)
    commit(repo, "ben", author=("Ben Okoro", "ben@example.com"))
    assert [f for f in review.review(repo, "main", "HEAD").findings if f.code != "verification_skipped"] == []


def test_review_reads_base_config_not_a_hand_edit_in_the_working_tree(strict):
    repo, service = strict
    write_config(repo, "allow_agent_accept: true\nrequired_approvals: 1\n")      # uncommitted relaxation
    rogue = service.propose(Decision(title="Use MongoDB", summary="S"), actor=AGENT).decisions[0]
    service.accept(rogue.id, actor=AGENT)
    report = review.review(repo, "main")
    assert {"policy_weakened", "policy_violation"} <= set(codes(report, "error"))


# ---- init default

def test_init_defaults_agent_accept_off_for_new_repositories_only(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    config = git_repo / ".decisions" / "config.yaml"
    assert "allow_agent_accept: false" in config.read_text(encoding="utf-8")
    config.write_text("allow_agent_accept: true\nrequired_approvals: 1\n", encoding="utf-8")
    assert main(["init"]) == 0                                   # an existing repository keeps its settings
    assert "allow_agent_accept: true" in config.read_text(encoding="utf-8")


def test_init_can_opt_in_to_agent_accept(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init", "--allow-agent-accept"]) == 0
    assert "allow_agent_accept: true" in (git_repo / ".decisions" / "config.yaml").read_text(encoding="utf-8")

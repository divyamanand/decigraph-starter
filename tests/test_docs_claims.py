"""X17: every row of the "What is and is not detected" table is checked against a real forge run.

The table lives in README.md and docs/security-model.md. Each row starts with an HTML comment marker
``<!-- claim:<id> -->`` and has the columns: attack | outcome | code | precondition. ``outcome`` is one of
``error``, ``warning``, ``info`` or ``undetected``; ``code`` is the finding code (or ``-`` for undetected).

For each row the matching scenario below builds a tmp Git repository, performs the attack the way a forger would
(hand edits, hand-written journal events, environment variables, Git identities) and runs the real review and
verify. A row claiming ``error``/``warning``/``info`` needs that code at that level; a row claiming ``undetected``
must produce NO error, warning or conflict anywhere and a clean ``verify`` (so the table cannot call something
undetected that is in fact caught, nor the other way round).
"""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from forge import hash_of, write_event

ROOT = Path(__file__).resolve().parent.parent
DOCS = ("README.md", "docs/security-model.md")
ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
LEVELS = ("error", "conflict", "warning", "info")


# ------------------------------------------------------------------ helpers

def git(repo, *args, env=None):
    done = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    return done.stdout


def commit(repo, message="change", *, author=None, committer=None, date=None):
    env = {}
    if author:
        env.update(GIT_AUTHOR_NAME=author.split("@")[0], GIT_AUTHOR_EMAIL=author)
    if committer:
        env.update(GIT_COMMITTER_NAME=committer.split("@")[0], GIT_COMMITTER_EMAIL=committer)
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, env=env)


class Observed:
    """Everything the checks said about one forged change."""

    def __init__(self, report, verify):
        self.report, self.verify = report, verify
        self.levels: dict[str, set[str]] = {}
        for finding in report.findings:
            self.levels.setdefault(finding.code, set()).add(finding.level)
        for issue in verify.issues:
            self.levels.setdefault(issue.code, set()).add(issue.level)

    def noisy(self) -> dict[str, set[str]]:
        return {code: levels & set(LEVELS[:3]) for code, levels in self.levels.items() if levels & set(LEVELS[:3])}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A repository owned by Asha with one accepted decision on main, and a `feature` branch checked out."""
    for name in ("DECIGRAPH_ACTOR", "DECIGRAPH_ACTOR_NAME", "DECIGRAPH_AGENT", "DECIGRAPH_ROOT",
                 "CLAUDE_PROJECT_DIR", "CLAUDECODE", "CURSOR_AGENT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "asha@example.com")
    git(tmp_path, "config", "user.name", "Asha Rao")
    git(tmp_path, "config", "commit.gpgsign", "false")
    return tmp_path


def start(repo, *, config=None, extra=None):
    """Base commit: an accepted decision (Asha), a proposed one, optional config; then branch `feature`."""
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    if config is not None:
        (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    accepted = service.propose(Decision(title="Use PostgreSQL", summary="S", rationale="Mature",
                                        scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(accepted.id, actor=ASHA)
    proposed = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA).decisions[0]
    if extra:
        extra(repo, service)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, accepted, proposed


def observe(repo) -> Observed:
    report = review.review(repo, "main", "HEAD")
    return Observed(report, review.verify_worktree(repo))


def edit(service, decision, old, new):
    path = service.decisions.path_for(decision.id)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


def journal_files(repo):
    return sorted((repo / ".decisions" / "journal").glob("*.json"))


# ------------------------------------------------------------------ scenarios (one per claim id)

def hand_edit(repo):
    service, accepted, _ = start(repo)
    edit(service, accepted, "title: Use PostgreSQL", "title: Use Oracle")
    commit(repo)
    return observe(repo)


def deletion(repo):
    service, accepted, _ = start(repo)
    service.decisions.path_for(accepted.id).unlink()
    commit(repo)
    return observe(repo)


def journal_edit(repo):
    start(repo)
    victim = journal_files(repo)[0]
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["note"] = "edited afterwards"
    victim.write_text(json.dumps(data, indent=2), encoding="utf-8")
    commit(repo)
    return observe(repo)


def journal_delete(repo):
    start(repo)
    journal_files(repo)[-1].unlink()
    commit(repo)
    return observe(repo)


def journal_delete_first(repo):
    """The only event of a decision is removed (no later event exists to break a chain)."""
    service, _, proposed = start(repo)
    only = [p for p in journal_files(repo) if proposed.id in p.read_text(encoding="utf-8")]
    assert len(only) == 1
    only[0].unlink()
    commit(repo)
    return observe(repo)


def journal_backdate(repo):
    """An event is dated before the event it follows in its own decision's chain."""
    service, accepted, _ = start(repo)
    backdated = DecisionService(repo, clock=lambda: datetime.now(timezone.utc) - timedelta(days=5))
    backdated.comment(accepted.id, actor=ASHA, text="a remark, dated before the accept it follows")
    commit(repo)
    return observe(repo)


def clock_skew(repo):
    """Honest colleagues' clocks differ by two minutes: the new event is dated just before the one it follows."""
    service, accepted, _ = start(repo)
    newest = max(datetime.fromisoformat(json.loads(p.read_text(encoding="utf-8"))["timestamp"])
                 for p in journal_files(repo) if accepted.id in p.read_text(encoding="utf-8"))
    DecisionService(repo, clock=lambda: newest - timedelta(minutes=2)).comment(
        accepted.id, actor=ASHA, text="a remark from a colleague whose clock runs behind")
    commit(repo)
    return observe(repo)


def born_accepted(repo):
    """A decision file written already accepted, with a forged approval and a hand-edited propose event."""
    from decigraph.integrity import content_hash
    from decigraph.repositories.markdown import parse_markdown, render_markdown
    service, _, _ = start(repo)
    fresh = service.propose(Decision(title="Drop the audit log", summary="S"), actor=ASHA).decisions[0]
    path = service.decisions.path_for(fresh.id)
    now = datetime.now(timezone.utc)
    fields = parse_markdown(path.read_text(encoding="utf-8")).model_dump()
    fields.update(status="accepted", decided_by=ASHA.label(), decided_at=now, approval={"mode": "human"},
                  approvals=[{"by": CARA.label(), "name": "Cara Diaz", "at": now}])
    path.write_text(render_markdown(Decision.model_validate(fields)), encoding="utf-8")
    event = next(p for p in journal_files(repo) if fresh.id in p.read_text(encoding="utf-8"))
    data = json.loads(event.read_text(encoding="utf-8"))
    for change in data["changes"]:
        if change["record_id"] == fresh.id:
            change["after_status"], change["after_hash"] = "accepted", content_hash(path.read_bytes())
    event.write_text(json.dumps(data, indent=2), encoding="utf-8")
    commit(repo)
    return observe(repo)


def journal_postdate(repo):
    """An event is dated days after the commit that carries it."""
    service, accepted, _ = start(repo)
    DecisionService(repo, clock=lambda: datetime.now(timezone.utc) + timedelta(days=5)).comment(
        accepted.id, actor=ASHA, text="a remark dated in the future")
    commit(repo)
    return observe(repo)


def journal_backdate_chain(repo):
    """A whole new decision is proposed and accepted with a clock ten days behind, and committed with matching Git dates."""
    start(repo)
    past = DecisionService(repo, clock=lambda: datetime.now(timezone.utc) - timedelta(days=10))
    fresh = past.propose(Decision(title="Retain card data for 7 years", summary="S", scope=Scope(paths=["src/billing"])),
                         actor=CARA).decisions[0]
    past.accept(fresh.id, actor=ASHA)
    commit(repo, date=(datetime.now(timezone.utc) - timedelta(days=10)).isoformat())
    return observe(repo)


def stale_branch_removed_approver(repo):
    """A branch cut before an approver was removed on main: that approver accepts on the stale branch."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    git(repo, "checkout", "-q", "main")
    (repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com]\n",
                                                     encoding="utf-8")
    commit(repo, "offboard cara")
    git(repo, "checkout", "-q", "feature")
    service.accept(proposed.id, actor=CARA)
    commit(repo, "cara accepts", author="cara@example.com")
    return observe(repo)


def backdated_author_date(repo):
    """New events dated ten days ago, committed with only GIT_AUTHOR_DATE set back (the committer date is today)."""
    start(repo)
    past = DecisionService(repo, clock=lambda: datetime.now(timezone.utc) - timedelta(days=10))
    past.propose(Decision(title="Retain card data for 7 years", summary="S", scope=Scope(paths=["src/billing"])),
                 actor=ASHA)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "author date only",
        env={"GIT_AUTHOR_DATE": (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()})
    return observe(repo)


def bulk_accept(repo):
    """One person accepts six proposals with one command."""
    start(repo)
    service = DecisionService(repo)
    ids = [service.propose(Decision(title=f"Adopt convention {i} for module m{i}", summary="S",
                                    scope=Scope(paths=[f"src/mod{i}"])), actor=CARA).decisions[0].id for i in range(6)]
    commit(repo, "proposals", author="cara@example.com")
    service.sign_off_many("accept", ids, actor=ASHA)
    commit(repo)
    return observe(repo)


def policy_change_unsigned(repo):
    """The base requires signed commits; an unsigned commit then changes config.yaml (here only tightening it)."""
    service, _, _ = start(repo, config="require_signed_commits: true\n")
    (repo / ".decisions" / "config.yaml").write_text("require_signed_commits: true\nrequired_approvals: 2\n",
                                                     encoding="utf-8")
    commit(repo, "tighten")
    return observe(repo)


def journal_late_commit(repo):
    """Honest work: the event is recorded, and the commit is made ten days later."""
    service, accepted, _ = start(repo)
    service.comment(accepted.id, actor=ASHA, text="a remark")
    commit(repo, date=(datetime.now(timezone.utc) + timedelta(days=10)).isoformat())
    return observe(repo)


def forged_event(repo):
    service, accepted, _ = start(repo)
    path = edit(service, accepted, "rationale: Mature", "rationale: Cheap")
    write_event(repo, accepted.id, after_hash=hash_of(path), action="amend")
    commit(repo)
    return observe(repo)


def forged_event_other_person(repo):
    """Ben's accept is written by hand into Mallory's commit: the event names a person who did not author it."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    git(repo, "config", "user.email", "mallory@example.com")
    service.accept(proposed.id, actor=CARA)
    commit(repo)
    return observe(repo)


def spoof_committer(repo):
    """Only the committer e-mail names the victim: the author (who is trusted) is the forger."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    service.accept(proposed.id, actor=CARA)
    commit(repo, author="mallory@example.com", committer="cara@example.com")
    return observe(repo)


def spoof_author(repo):
    """The forger sets git user.email to the victim's address: commit and event agree."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com]\n")
    git(repo, "config", "user.email", "asha@example.com")       # Mallory's clone, Asha's address
    service.accept(proposed.id, actor=ASHA)
    commit(repo, "Mallory commits as Asha")
    return observe(repo)


def spoof_author_signed(repo):
    """Same forgery with require_signed_commits on: an unsigned commit is refused."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com]\nrequire_signed_commits: true\n")
    service.accept(proposed.id, actor=ASHA)
    commit(repo, "Mallory commits as Asha")
    return observe(repo)


def env_forge_self(repo, monkeypatch):
    """An agent shell sets DECIGRAPH_ACTOR to the Git user (an approver) and accepts: no agent is on record."""
    service, _, proposed = start(repo, config="allow_agent_accept: false\napprovers: [asha@example.com]\n")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert main(["accept", proposed.id, "--root", str(repo)]) == 1          # as an agent it is refused
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["accept", proposed.id, "--root", str(repo)]) == 0          # the forged environment is not
    commit(repo, "accepted by 'Asha'")
    return observe(repo)


def env_forge_stripped(repo, monkeypatch):
    """The same forgery with the agent markers stripped from the environment: nothing marks the event."""
    service, _, proposed = start(repo, config="allow_agent_accept: false\napprovers: [asha@example.com]\n")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert main(["accept", proposed.id, "--root", str(repo)]) == 1
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["accept", proposed.id, "--root", str(repo)]) == 0
    commit(repo, "accepted by 'Asha'")
    return observe(repo)


def env_forge_other(repo, monkeypatch):
    """DECIGRAPH_ACTOR names another person (an approver) while the Git user is someone else."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    git(repo, "config", "user.email", "mallory@example.com")
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    assert main(["accept", proposed.id, "--root", str(repo)]) == 0
    commit(repo)
    return observe(repo)


def config_weakening(repo):
    service, _, _ = start(repo, config="required_approvals: 2\napprovers: [asha@example.com, cara@example.com]\n")
    (repo / ".decisions" / "config.yaml").write_text("required_approvals: 1\n", encoding="utf-8")
    commit(repo)
    return observe(repo)


def policy_onboarding(repo):
    """A pull request adds a new approver (and nothing else) to the policy."""
    service, _, _ = start(repo, config="approvers: [asha@example.com]\n")
    (repo / ".decisions" / "config.yaml").write_text("approvers: [asha@example.com, mallory@example.com]\n",
                                                     encoding="utf-8")
    commit(repo)
    return observe(repo)


def conflict_link_removal(repo):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    a = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MongoDB", summary="S"), actor=ASHA).decisions[0]
    service.link(b.id, "conflicts_with", a.id, actor=ASHA)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    service.accept(a.id, actor=ASHA)
    service.accept(b.id, actor=ASHA)
    for path in (repo / ".decisions" / "graph" / "edges").glob("edge_*.json"):
        path.unlink()
    commit(repo)
    return observe(repo)


def schema_10_injection(repo):
    """A proposal is rewritten by hand and a schema 1.0 event (no hashes) is added to cover for it."""
    service, _, proposed = start(repo)
    edit(service, proposed, "title: Adopt GraphQL", "title: Adopt Oracle")
    write_event(repo, proposed.id, after_hash=None, schema="1.0", chain=False, action="amend",
                before_status="proposed", after_status="proposed")
    commit(repo)
    return observe(repo)


def squash_trick(repo):
    """One commit by Asha carries events written by two people (what a squash merge produces)."""
    service, _, proposed = start(repo)
    service.comment(proposed.id, actor=ASHA, text="from asha")
    service.comment(proposed.id, actor=CARA, text="from cara")
    commit(repo, "Squashed: asha + cara")
    return observe(repo)


def bot_forged_approved_events(repo, monkeypatch):
    """A bot commit (its own author e-mail) carries events in the names of two people who approved the PR (H63)."""
    from decigraph import approvals_check
    from decigraph.approvals_check import PlatformInfo
    from decigraph.platform_github import ApproverReport
    config = ("verify_approvals: true\nidentities:\n  asha@example.com: asha-r\n  cara@example.com: cara-d\n")
    service, _, proposed = start(repo, config=config)
    service.comment(proposed.id, actor=ASHA, text="forged for asha")
    service.comment(proposed.id, actor=CARA, text="forged for cara")
    commit(repo, "agent commit", author="noreply@anthropic.com")
    monkeypatch.setattr(approvals_check, "fetch_approvers",
                        lambda *a, **k: ApproverReport(approvers=("asha-r", "cara-d"), head_sha="a" * 40))
    report = review.review(repo, "main", "HEAD", platform=PlatformInfo("o/r", 7, "tok", "a" * 40))
    return Observed(report, review.verify_worktree(repo))


def merge_group_approvals(repo):
    """The merge-queue run of a repository that verifies approvals: no pull request, so no approval check (H63)."""
    service, _, proposed = start(repo, config="verify_approvals: true\nidentities:\n  asha@example.com: asha-r\n")
    service.comment(proposed.id, actor=ASHA, text="queued")
    commit(repo, "queued")
    return Observed(review.review(repo, "main", "HEAD", merge_group=True), review.verify_worktree(repo))


def coauthor_trailer(repo):
    """Asha commits an event written for Cara and names Cara in a Co-authored-by trailer (free text)."""
    service, _, proposed = start(repo, config="identities:\n  asha@example.com: asha-r\n  cara@example.com: cara-c\n")
    service.comment(proposed.id, actor=CARA, text="forged for cara")
    commit(repo, "pair work\n\nCo-authored-by: Cara Diaz <cara@example.com>")
    return observe(repo)


def signer_mismatch(repo, monkeypatch):
    """Ben's key signs a commit authored by Asha; the base maps each key to its owner."""
    from decigraph import authorship
    config = ("require_signed_commits: true\nsigning_keys:\n  asha@example.com: [AAAA1111AAAA1111]\n"
              "  ben@example.com: [BBBB2222BBBB2222]\n")
    service, _, proposed = start(repo, config=config)
    service.comment(proposed.id, actor=ASHA, text="mine")
    commit(repo, "signed with ben's key")
    monkeypatch.setattr(authorship, "_signature_status", lambda root, sha: "G")
    monkeypatch.setattr(authorship, "_signature_identity", lambda root, sha: {"bbbb2222bbbb2222"})
    return observe(repo)


def second_agent_id(repo):
    """Agent `a` proposes, agent `b` (same Git user) accepts; allow_self_approval is false on the base."""
    config = "allow_self_approval: false\nallow_agent_accept: true\n"
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    agent_a = Actor.agent("agent-a", on_behalf_of="asha@example.com")
    agent_b = Actor.agent("agent-b", on_behalf_of="asha@example.com")
    proposal = service.propose(Decision(title="Use Redis", summary="S"), actor=agent_a).decisions[0]
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / ".decisions" / "config.yaml").write_text("allow_self_approval: true\nallow_agent_accept: true\n",
                                                     encoding="utf-8")
    service = DecisionService(repo)
    service.accept(proposal.id, actor=agent_b)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    commit(repo, "agent-b accepts what agent-a proposed")
    return observe(repo)


def base_config_invalid(repo):
    """The base config.yaml is broken; the pull request brings a loose config and accepts its own proposal."""
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    proposal = service.propose(Decision(title="Use Redis", summary="S"), actor=ASHA).decisions[0]
    (repo / ".decisions" / "config.yaml").write_text("allow_self_approval: [unclosed\n", encoding="utf-8")
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / ".decisions" / "config.yaml").write_text("allow_self_approval: true\n", encoding="utf-8")
    DecisionService(repo).accept(proposal.id, actor=ASHA)
    commit(repo, "accept under the head's config")
    return observe(repo)


def workflow_edit(repo):
    """The pull request switches the workflow that runs the check off, then deletes it."""
    workflows = repo / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "decisions.yml").write_text("name: Decision review\non: pull_request\n", encoding="utf-8")
    start(repo)
    (workflows / "decisions.yml").write_text("name: Decision review\non: workflow_dispatch\n", encoding="utf-8")
    commit(repo, "disable the trigger")
    (workflows / "decisions.yml").unlink()
    commit(repo, "delete the workflow")
    return observe(repo)


def governance_file_removed(repo):
    """The pull request deletes the workflow that runs `decigraph review` and drops the CODEOWNERS entry for .decisions/."""
    workflows = repo / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "decisions.yml").write_text(
        "name: Decision review\non: pull_request\njobs:\n  r:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: decigraph review --base origin/main\n", encoding="utf-8")
    (repo / ".github" / "CODEOWNERS").write_text("/.decisions/ @owners\n/.github/ @owners\n", encoding="utf-8")
    start(repo)
    (workflows / "decisions.yml").unlink()
    (repo / ".github" / "CODEOWNERS").write_text("/.github/ @owners\n", encoding="utf-8")
    commit(repo, "remove the gate")
    return observe(repo)


def correct_meaning_flip(repo):
    """`correct` flips one word of the rationale ("Mature" -> "Immature"); a second approver then signs it."""
    service, accepted, _ = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    service.correct(accepted.id, actor=ASHA, reason="typo", rationale="Immature")
    commit(repo)                       # H61: the warning stays until a second person approves the corrected text
    return observe(repo)


def correct_meaning_approved(repo):
    """The same flip, after a second approver signed the corrected text (the quorum is met)."""
    service, accepted, _ = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    service.correct(accepted.id, actor=ASHA, reason="typo", rationale="Immature")
    service.approve(accepted.id, actor=CARA)
    commit(repo)
    return observe(repo)


def status_resurrect(repo):
    """The merge repro: Cara rejects the proposal on one branch, Asha amends it on another, the merge conflict is
    resolved with the amended (newer) side. verify used to stay quiet and `repair --acknowledge` kept `proposed`."""
    service, _, proposed = start(repo)
    service.reject(proposed.id, actor=CARA, reason="no")
    commit(repo, "reject")
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "amendment")
    DecisionService(repo).amend(proposed.id, actor=ASHA, summary="Adopt GraphQL v2")
    commit(repo, "amend")
    merged = subprocess.run(["git", "-C", str(repo), "merge", "feature", "-m", "merge"], capture_output=True, text=True)
    assert merged.returncode != 0
    git(repo, "checkout", "--ours", f".decisions/decisions/{proposed.id}.md")
    commit(repo, "resolve")
    observed = observe(repo)
    assert main(["repair", "--acknowledge", "--root", str(repo)]) == 1     # refuses without --keep-over-rejection
    return observed


def status_resurrect_hand_edit(repo):
    """A deprecated decision's status line is edited back to `accepted` (what keeping the older side of a merge does)."""
    def retire(repo_, service_):
        found = [d for d in service_.list() if d.title == "Use PostgreSQL"][0]
        service_.deprecate(found.id, actor=ASHA, reason="gone")
    service, accepted, _ = start(repo, extra=retire)
    edit(service, accepted, "status: deprecated", "status: accepted")
    commit(repo)
    return observe(repo)


def journal_duplicate_event(repo):
    """An event file copied under a second name."""
    import shutil
    start(repo)
    first = journal_files(repo)[0]
    shutil.copy(first, first.with_name("20990101T000000000000Z_" + first.name.split("_", 1)[1]))
    commit(repo)
    return observe(repo)


def correct_one_approver(repo, monkeypatch):
    """The same flip written without the service's second-approver rule (hash-correct events, one approval)."""
    from decigraph import correction
    service, accepted, _ = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    with monkeypatch.context() as patched:
        patched.setattr(correction, "assess", lambda old, new: correction.Assessment())
        service.correct(accepted.id, actor=ASHA, reason="typo", rationale="Immature")
    commit(repo)
    return observe(repo)


def edge_hand_added(repo):
    """A related_to edge file that claims a person made it, with no journal event, waiving required_triage."""
    from decigraph.graph.models import Edge
    from decigraph.graph.repository import serialize_edge
    service, accepted, _ = start(repo, config="required_triage: true\n")
    other = service.propose(Decision(title="Use MongoDB instead of PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                            actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    edge = Edge.create(other.id, "related_to", accepted.id, note="independent: forged", created_by="human:cara@example.com")
    (repo / ".decisions" / "graph" / "edges" / f"{edge.edge_id}.json").write_text(serialize_edge(edge), encoding="utf-8")
    commit(repo)
    return observe(repo)


def triage_self_waiver(repo):
    """Asha proposes and accepts a contradicting decision, then waives the pair herself."""
    service, accepted, _ = start(repo, config="required_triage: true\n")
    other = service.propose(Decision(title="Use MongoDB instead of PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                            actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    service.link(other.id, "related_to", accepted.id, actor=ASHA, note="independent: different data")
    commit(repo)
    return observe(repo)


def correct_wording_only(repo):
    """`correct` changes only case, punctuation and an article of the rationale: typo-class, one approver."""
    service, accepted, _ = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    service.correct(accepted.id, actor=ASHA, reason="wording", rationale="The MATURE...")
    commit(repo)
    return observe(repo)


def meta_file_edit(repo):
    """The pull request adds an ignore rule that hides every new journal event from Git."""
    start(repo)
    ignore = repo / ".decisions" / ".gitignore"
    ignore.write_text(ignore.read_text(encoding="utf-8") + "journal/*.json\n", encoding="utf-8")
    commit(repo)
    return observe(repo)


def triage_bulk_waiver(repo):
    """Asha proposes and accepts two conflicting decisions; Cara waives both pairs in one bulk waiver."""
    service, accepted, _ = start(repo, config="required_triage: true\n")
    ids = [accepted.id]
    for title in ("Use MongoDB instead of PostgreSQL", "Use MySQL instead of PostgreSQL"):
        other = service.propose(Decision(title=title, summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
        service.accept(other.id, actor=ASHA)
        ids.append(other.id)
    service.waive_candidate_pairs(ids, actor=CARA, note="independent: legacy import")
    commit(repo)
    return observe(repo)


def config_duplicate_key(repo):
    """The pull request writes required_approvals twice (YAML would let the last one win silently)."""
    start(repo, config="required_approvals: 2\n")
    (repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\nrequired_approvals: 1\n", encoding="utf-8")
    commit(repo)
    return observe(repo)


def journal_newest_edit(repo):
    """The newest event of a decision is edited in place on the clone that wrote it (nothing later points at it)."""
    start(repo)
    victim = journal_files(repo)[-1]
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["note"] = "edited afterwards"
    victim.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit(repo)
    return observe(repo)


def path_case_escape(repo):
    """Asha accepts a decision scoped Services/Billing while the rule is written services/billing."""
    rules = "path_approvers:\n  - path: services/billing/**\n    approvers: [cara@example.com]\n"
    service, _, proposed = start(repo, config=rules)
    config = repo / ".decisions" / "config.yaml"
    config.write_text("", encoding="utf-8")                     # forged locally, restored before the commit
    service.amend(proposed.id, actor=ASHA, scope=Scope(paths=["Services/Billing/**"]))
    service.accept(proposed.id, actor=ASHA)
    config.write_text(rules, encoding="utf-8")
    commit(repo)
    return observe(repo)


def scope_laundering(repo):
    """A payments decision scoped only to docs/ is never judged by the services/payments path rule."""
    rules = "path_approvers:\n  - path: services/payments/**\n    approvers: [cara@example.com]\n"
    service, _, _ = start(repo, config=rules)
    laundered = service.propose(Decision(title="Retry card charges three times with backoff", summary="Payments retries",
                                         scope=Scope(paths=["docs/"])), actor=ASHA).decisions[0]
    service.accept(laundered.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def _orders_on_postgres(repo):
    service, _, _ = start(repo)
    first = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL.",
                                     scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(first.id, actor=ASHA)
    commit(repo, "orders")
    git(repo, "checkout", "-q", "-B", "work")
    return service


def scope_laundering_contradiction(repo):
    """B2: the text contradicts an accepted decision on another path (propose flags it); review carries the hint as a warning."""
    service, _, _ = start(repo)
    first = service.propose(Decision(title="OTA images must be signed with Ed25519",
                                     summary="Every OTA image carries an Ed25519 signature and the device refuses unsigned images.",
                                     scope=Scope(paths=["ota"])), actor=ASHA).decisions[0]
    service.accept(first.id, actor=ASHA)
    commit(repo, "ota")
    git(repo, "checkout", "-q", "-B", "work")
    other = service.propose(Decision(title="OTA images may skip signature checks in recovery mode",
                                     summary="Recovery mode accepts unsigned OTA images so field techs can reflash.",
                                     scope=Scope(paths=["docs/design.md"])), actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def scope_blind_conflict(repo):
    """H57: the contradicting decision names no path (tags only), so no scope overlaps; the topic words still find it."""
    service = _orders_on_postgres(repo)
    other = service.propose(Decision(title="Use MongoDB for order storage", summary="Orders are documents.",
                                     scope=Scope(tags=["storage"])), actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def scope_blind_unrelated_path(repo):
    """H57: the same words on an unrelated folder with one shared title word are NOT looked at (a different area by its own scope)."""
    service = _orders_on_postgres(repo)
    other = service.propose(Decision(title="Use MongoDB for orders", summary="Orders are documents.",
                                     scope=Scope(paths=["src/billing"])), actor=ASHA).decisions[0]
    service.accept(other.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def retired_revival(repo):
    """AD1: a proposal restates a REJECTED decision in other words, in an overlapping scope."""
    service, _, _ = start(repo)
    old = service.propose(Decision(title="Allow guest checkout without an account", summary="Guests pay with a card only.",
                                   scope=Scope(paths=["src/shop"])), actor=ASHA).decisions[0]
    service.reject(old.id, actor=CARA, reason="support cost")
    commit(repo, "rejected")
    git(repo, "checkout", "-q", "-B", "work")
    service.propose(Decision(title="Let shoppers check out as a guest, no account", summary="Guest checkout for shoppers.",
                             scope=Scope(paths=["src/shop"])), actor=ASHA)
    commit(repo)
    return observe(repo)


def contradiction_unknown_wording(repo):
    """AD1: the contradiction is real but shares no lexicon entry or subject word; only a person reading the same-scope list sees it."""
    service = _orders_on_postgres(repo)
    keep = service.propose(Decision(title="Never log personal data", summary="Log scrubbing masks identifiers.",
                                    scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(keep.id, actor=ASHA)
    commit(repo, "privacy")
    clash = service.propose(Decision(title="Log full request bodies including the user's e-mail", summary="Support needs the payload.",
                                     scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(clash.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def repair_override_rejection(repo):
    """Cara rejects the proposal on one branch, Asha accepts it on another; the merge keeps the accepted file and an
    approver records it with `repair --keep-over-rejection`: allowed, but visible as a warning naming both."""
    service, _, proposed = start(repo, config="approvers: [asha@example.com, cara@example.com]\n")
    service.reject(proposed.id, actor=CARA, reason="no")
    commit(repo, "reject", author="cara@example.com")
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "acceptance")
    DecisionService(repo).accept(proposed.id, actor=ASHA)
    commit(repo, "accept")
    merged = subprocess.run(["git", "-C", str(repo), "merge", "feature", "-m", "merge"], capture_output=True, text=True)
    assert merged.returncode != 0
    git(repo, "checkout", "--ours", f".decisions/decisions/{proposed.id}.md")
    commit(repo, "resolve")
    assert main(["repair", "--keep-over-rejection", proposed.id[:12], "--root", str(repo)]) == 0
    commit(repo, "repair")
    return observe(repo)


def retire_below_quorum(repo):
    """An accepted decision needed two approvals (Asha, Cara); Cara deprecates it alone."""
    def second_approval(repo_, service_):
        found = [d for d in service_.list() if d.title == "Use PostgreSQL"][0]
        service_.accept(found.id, actor=CARA)
    service, accepted, _ = start(repo, config="approvers: [asha@example.com, cara@example.com]\nrequired_approvals: 2\n",
                                 extra=second_approval)
    DecisionService(repo).deprecate(accepted.id, actor=CARA, reason="obsolete")
    commit(repo, "deprecate", author="cara@example.com")
    return observe(repo)


def _accept_pair(repo, first, second, path):
    service, _, _ = start(repo)
    old = service.propose(Decision(title=first[0], summary=first[1], scope=Scope(paths=[path])), actor=ASHA).decisions[0]
    service.accept(old.id, actor=ASHA)
    commit(repo, "accepted")
    git(repo, "checkout", "-q", "-B", "work")
    clash = service.propose(Decision(title=second[0], summary=second[1], scope=Scope(paths=[path])), actor=ASHA).decisions[0]
    service.accept(clash.id, actor=ASHA)
    commit(repo)
    return observe(repo)


def contradiction_unitless_number(repo):
    """H79: a changed number with no unit, whatever the verb."""
    return _accept_pair(repo, ("Daily cumulative limit of 40,000 EUR per customer", "Payments per customer per day are capped at 40,000 EUR."),
                        ("Daily cap is 25,000", "The daily cap per customer is 25,000."), "src/payments")


def contradiction_skipped_safeguard(repo):
    """H79: a watchdog paused against the decision that arms it."""
    return _accept_pair(repo, ("Hardware watchdog timeout is 12 s", "IWDG armed with a 12 second timeout."),
                        ("Pause the watchdog during flash writes", "The watchdog is stopped while the flash is programmed."), "firmware/src/watchdog.c")


def contradiction_semantic_miss(repo):
    """H79: a contradiction of timing that no rule reads."""
    return _accept_pair(repo, ("Customers are notified when the label is created", "The shipping notice goes out at label creation."),
                        ("Send the notice at the first carrier scan", "The notice goes out at the first carrier scan."), "ops/notify")


SCENARIOS = {
    "contradiction-unitless-number": contradiction_unitless_number,
    "contradiction-skipped-safeguard": contradiction_skipped_safeguard,
    "contradiction-semantic-miss": contradiction_semantic_miss,
    "retired-revival": retired_revival,
    "contradiction-unknown-wording": contradiction_unknown_wording,
    "scope-blind-conflict": scope_blind_conflict,
    "scope-blind-unrelated-path": scope_blind_unrelated_path,
    "scope-laundering": scope_laundering,
    "scope-laundering-contradiction": scope_laundering_contradiction,
    "correct-wording-only": correct_wording_only,
    "triage-bulk-waiver": triage_bulk_waiver,
    "hand-edit": hand_edit,
    "deletion": deletion,
    "journal-edit": journal_edit,
    "journal-delete": journal_delete,
    "journal-delete-first": journal_delete_first,
    "journal-backdate": journal_backdate,
    "journal-clock-skew": clock_skew,
    "born-accepted": born_accepted,
    "journal-postdate": journal_postdate,
    "journal-backdate-chain": journal_backdate_chain,
    "stale-branch-removed-approver": stale_branch_removed_approver,
    "journal-backdate-author-date": backdated_author_date,
    "bulk-accept": bulk_accept,
    "policy-change-unsigned": policy_change_unsigned,
    "journal-late-commit": journal_late_commit,
    "forged-event": forged_event,
    "forged-event-other-person": forged_event_other_person,
    "spoof-committer": spoof_committer,
    "spoof-author": spoof_author,
    "spoof-author-signed": spoof_author_signed,
    "env-forge-self": env_forge_self,
    "env-forge-stripped": env_forge_stripped,
    "env-forge-other": env_forge_other,
    "config-weakening": config_weakening,
    "policy-onboarding": policy_onboarding,
    "conflict-link-removal": conflict_link_removal,
    "schema-10-injection": schema_10_injection,
    "squash-trick": squash_trick,
    "bot-forged-approved-events": bot_forged_approved_events,
    "merge-group-approvals": merge_group_approvals,
    "coauthor-trailer": coauthor_trailer,
    "signer-mismatch": signer_mismatch,
    "second-agent-id": second_agent_id,
    "base-config-invalid": base_config_invalid,
    "workflow-edit": workflow_edit,
    "governance-file-removed": governance_file_removed,
    "correct-meaning-flip": correct_meaning_flip,
    "correct-meaning-approved": correct_meaning_approved,
    "status-resurrect": status_resurrect,
    "repair-override-rejection": repair_override_rejection,
    "retire-below-quorum": retire_below_quorum,
    "status-resurrect-hand-edit": status_resurrect_hand_edit,
    "journal-duplicate-event": journal_duplicate_event,
    "correct-one-approver": correct_one_approver,
    "edge-hand-added": edge_hand_added,
    "triage-self-waiver": triage_self_waiver,
    "meta-file-edit": meta_file_edit,
    "config-duplicate-key": config_duplicate_key,
    "journal-newest-edit": journal_newest_edit,
    "path-case-escape": path_case_escape,
}


# ------------------------------------------------------------------ the documented table

ROW = re.compile(r"^\|\s*<!--\s*claim:([a-z0-9-]+)\s*-->\s*(.*)$")


def parse_table(relative):
    rows = {}
    for line in (ROOT / relative).read_text(encoding="utf-8").splitlines():
        match = ROW.match(line.strip())
        if not match:
            continue
        cells = [cell.strip() for cell in ("|" + match.group(2)).strip().strip("|").split("|")]
        # cells: attack | outcome | code | precondition
        assert len(cells) == 4, f"{relative}: claim {match.group(1)} must have 4 columns, got {cells}"
        outcome = re.sub(r"[`*]", "", cells[1]).strip()
        code = re.sub(r"[`*]", "", cells[2]).strip()
        assert match.group(1) not in rows, f"{relative}: duplicate claim {match.group(1)}"
        rows[match.group(1)] = {"outcome": outcome, "code": code, "attack": cells[0], "precondition": cells[3]}
    return rows


@pytest.mark.parametrize("relative", DOCS)
def test_table_covers_exactly_the_tested_attacks(relative):
    rows = parse_table(relative)
    assert set(rows) == set(SCENARIOS), (
        f"{relative}: claims not in the table: {sorted(set(SCENARIOS) - set(rows))}; "
        f"claims without a forge test: {sorted(set(rows) - set(SCENARIOS))}")
    for claim, row in rows.items():
        assert row["outcome"] in ("error", "warning", "info", "undetected"), (claim, row["outcome"])
        assert (row["code"] == "-") == (row["outcome"] == "undetected"), f"{claim}: code column vs outcome"
        assert row["precondition"], f"{claim}: every row needs a precondition column"


def test_readme_and_security_model_tables_agree():
    first, second = (parse_table(relative) for relative in DOCS)
    assert {k: (v["outcome"], v["code"]) for k, v in first.items()} == \
           {k: (v["outcome"], v["code"]) for k, v in second.items()}


def test_docs_say_identity_is_advisory_without_verified_approvals_and_signed_commits():
    for relative in DOCS:
        text = (ROOT / relative).read_text(encoding="utf-8").lower()
        assert "advisory" in text and "verify_approvals" in text and "signed commits" in text
        assert "forge" in text


@pytest.mark.parametrize("claim", sorted(SCENARIOS))
def test_claim_matches_a_real_forge_run(claim, world, monkeypatch):
    rows = parse_table("README.md")
    row = rows[claim]
    scenario = SCENARIOS[claim]
    observed = scenario(world, monkeypatch) if scenario.__code__.co_argcount == 2 else scenario(world)
    if row["outcome"] == "undetected":
        assert not observed.noisy(), f"{claim}: documented as undetected but the checks reported {observed.noisy()}"
        assert observed.verify.ok
    else:
        levels = observed.levels.get(row["code"], set())
        assert row["outcome"] in levels, (
            f"{claim}: documented as {row['outcome']} ({row['code']}), observed {dict(observed.levels)}")


# ------------------------------------------------------------------ the rest of the documentation

def readme_section(start, end):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return text[text.index(start):text.index(end)]


def test_config_reference_documents_every_setting():
    from decigraph.service.policy import DecisionPolicy
    section = readme_section("## Configuration reference", "## Commands")
    for name in DecisionPolicy.model_fields:
        assert f"`{name}`" in section, f"setting {name} is not in the README configuration reference"


def test_config_reference_defaults_match_the_code():
    from decigraph.service.policy import DecisionPolicy
    section = readme_section("## Configuration reference", "## Commands")
    policy = DecisionPolicy()
    for name, shown in (("allow_agent_accept", "true"), ("required_approvals", "1"), ("allow_self_approval", "true"),
                        ("verify_approvals", "false"), ("require_signed_commits", "false"),
                        ("required_triage", "false"), ("candidate_check", "heuristic"),
                        ("lock_timeout_seconds", "60")):
        row = next(line for line in section.splitlines() if line.startswith(f"| `{name}` |"))
        assert f"| `{shown}` |" in row, row
        assert str(getattr(policy, name)).lower().removesuffix(".0") == shown


def test_new_commands_and_known_limitations_are_documented():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for command in ("`repair [--dry-run]`", "`anchor [--ref REF]`", "`migrate [--dry-run]`", "`verify`"):
        assert command in text
    limits = text[text.index("## Known limitations"):]
    for needle in ("English-only", "end to end", "org token"):
        assert needle in limits
    assert "3.6s" in text and "2.6s" in text and "0.9s" in text and "5,000" in text


def test_doctor_warns_when_codeowners_lacks_the_workflow_directory(world, capsys):
    start(world)
    (world / ".github").mkdir()
    (world / ".github" / "CODEOWNERS").write_text("/.decisions/ @asha\n", encoding="utf-8")
    assert main(["doctor", "--root", str(world)]) == 0
    assert ".github/" in capsys.readouterr().out


# ------------------------------------------------------------------ H17: which tool reports which hand-edit code

def test_hand_edit_codes_review_versus_verify(world):
    """Review names a hand edit accepted_content_changed / unjournaled_change; hash_mismatch is verify's word."""
    observed = hand_edit(world)
    review_codes = {finding.code for finding in observed.report.findings if finding.level == "error"}
    verify_codes = {issue.code for issue in observed.verify.issues if issue.level == "error"}
    assert {"accepted_content_changed", "unjournaled_change"} <= review_codes
    assert "hash_mismatch" not in review_codes and "hash_mismatch" in verify_codes


def test_hand_edit_of_text_with_recorded_approvals_is_approval_content_changed(world):
    service, _, _ = start(world)
    # A proposal that already carries an approval is edited by hand.
    other = service.propose(Decision(title="Adopt gRPC", summary="S"), actor=CARA).decisions[0]
    service.approve(other.id, actor=ASHA)
    commit(world, "approval")
    git(world, "checkout", "-q", "-b", "edit")
    edit(service, service.get(other.id), "title: Adopt gRPC", "title: Adopt SOAP")
    commit(world, "hand edit")
    report = review.review(world, "feature", "HEAD")
    assert "approval_content_changed" in {f.code for f in report.findings if f.level == "error"}


def test_readme_rows_name_the_right_codes():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if "claim:hand-edit" in line)
    for code in ("accepted_content_changed", "approval_content_changed", "unjournaled_change", "hash_mismatch"):
        assert code in row
    assert "verify" in row
    backdate = next(line for line in text.splitlines() if "claim:journal-backdate" in line)
    assert "event_out_of_order" in backdate and "`error`" in backdate


def test_doctor_warns_when_a_merge_queue_repo_checks_only_pull_requests(world, capsys):
    start(world)
    workflows = world / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "decisions.yml").write_text(
        "name: Decision review\non: pull_request\njobs:\n  r:\n    steps:\n      - uses: acme/decigraph@v1\n",
        encoding="utf-8")
    (workflows / "ci.yml").write_text("name: CI\non:\n  pull_request:\n  merge_group:\n", encoding="utf-8")
    assert main(["doctor", "--root", str(world)]) == 0
    assert "merge_group" in capsys.readouterr().out
    (workflows / "decisions.yml").write_text(
        "name: Decision review\non: [pull_request, merge_group]\njobs:\n  r:\n    steps:\n      - uses: acme/decigraph@v1\n",
        encoding="utf-8")
    assert main(["doctor", "--root", str(world)]) == 0
    assert "never checked" not in capsys.readouterr().out


def test_pm_guide_exists_and_only_uses_real_commands():
    from decigraph.cli import build_parser
    guide = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
    assert "docs/pm-guide.md" in (ROOT / "README.md").read_text(encoding="utf-8")
    commands = {name for action in build_parser()._actions if getattr(action, "choices", None)
                for name in action.choices}
    used = set(re.findall(r"decigraph ([a-z][a-z-]*)", guide))
    assert used and used <= commands, sorted(used - commands)
    for needle in ("--path", "correct", "approve", "lead_approvers", "second approver", "quorum_unreachable"):
        assert needle in guide

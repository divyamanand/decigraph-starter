"""AB7 (H54): messages, docs examples and small behaviours found in round 6."""
import re
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from decigraph import Decision, DecisionService, Scope, correction, review
from decigraph import repair as repair_module
from decigraph import reachability
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction
from decigraph.service.policy import DecisionPolicy
from conftest import git

ROOT = Path(__file__).resolve().parent.parent
SRC = str(ROOT / "src")
ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
CI_VARS = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "JENKINS_URL", "TF_BUILD")


def config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def base_commit(repo):
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")


# ------------------------------------------------------------------ (1) pm-guide examples really work

def _guide_section(number):
    text = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
    match = re.search(rf"^## {number}\. .*?(?=^## )", text, re.S | re.M)
    assert match, number
    return match.group(0)


def _bash_commands(section):
    commands = []
    for block in re.findall(r"```bash\n(.*?)```", section, re.S):
        joined = block.replace("\\\n", " ")
        commands += [line.strip() for line in joined.splitlines() if line.strip().startswith("decigraph ")]
    return commands


def test_guide_correct_example_is_a_true_typo_and_does_what_the_guide_says(git_repo, monkeypatch, capsys):
    section = _guide_section(5)
    quoted = re.search(r"committed as `([^`]+)`", section)
    assert quoted, "the guide must say which text the example corrects"
    old = quoted.group(1)
    [command] = [c for c in _bash_commands(section) if c.startswith("decigraph correct")]
    words = shlex.split(command)[1:]
    value = words[words.index("--value") + 1]
    # the guide's own sizing rules: a typo keeps the one-approver flow
    a = correction.assess(Decision(title="Title", summary=old, scope=Scope(paths=["a"])),
                          Decision(title="Title", summary=value, scope=Scope(paths=["a"])))
    assert a.signals == () and not a.guarded and not a.refused, a
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    config(git_repo, "approvers: [asha@example.com, ben@example.com]\n")
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL for orders", summary=old, scope=Scope(paths=["src/orders"])),
                        actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    capsys.readouterr()
    words[words.index("dec_3fa9c1d2")] = d.id
    assert main(words) == 0, capsys.readouterr()
    after = DecisionService(git_repo).get(d.id)
    assert after.status == "accepted" and after.summary == value


def test_guide_propose_example_runs(git_repo, monkeypatch, capsys):
    [command] = [c for c in _bash_commands(_guide_section(3)) if c.startswith("decigraph propose")]
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(shlex.split(command)[1:]) == 0
    [decision] = DecisionService(git_repo).list()
    assert decision.scope.paths == ["src/orders"]


# ------------------------------------------------------------------ (2) CI detection

def _verify_repo(repo):
    config(repo, "approvers: [asha@example.com]\nverify_approvals: true\nidentities:\n  asha@example.com: asha-rao\n")
    service = DecisionService(repo)
    base_commit(repo)
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(repo, "propose")


@pytest.mark.parametrize("variable", CI_VARS)
def test_any_ci_variable_makes_verification_skipped_an_error(git_repo, monkeypatch, capsys, variable):
    for name in CI_VARS:
        monkeypatch.delenv(name, raising=False)
    _verify_repo(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv(variable, "true")
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json"]) == 1
    out = capsys.readouterr().out
    assert "verification_skipped" in out and "verification_skipped_local" not in out
    # CI never downgrades the skip, not even with --local
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json", "--local"]) == 1
    assert '"code": "verification_skipped"' in capsys.readouterr().out


def test_no_ci_variable_stays_a_local_preflight(git_repo, monkeypatch, capsys):
    for name in CI_VARS:
        monkeypatch.delenv(name, raising=False)
    _verify_repo(git_repo)
    monkeypatch.chdir(git_repo)
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json"]) == 0
    assert "verification_skipped_local" in capsys.readouterr().out


def test_ci_rule_is_documented_exactly():
    text = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
    assert all(name in text for name in CI_VARS) and "--local" in text


# ------------------------------------------------------------------ (3) repair names what the merge combined

def _two_branches(git_repo, monkeypatch, cfg, work_one, work_two):
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "config", "merge.decigraph.driver", f"{sys.executable} -m decigraph merge-driver %O %A %B %P")
    config(git_repo, cfg)
    ticks = count()
    start = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    service = DecisionService(git_repo, clock=lambda: start + timedelta(minutes=next(ticks)))
    p = service.propose(Decision(title="Use Redis for caching", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "base")
    git(git_repo, "branch", "-M", "main")
    for name, offset, work in (("one", 0, work_one), ("two", 30, work_two)):
        git(git_repo, "checkout", "-q", "-b", name, "main")
        ticks = count(offset)
        branch = DecisionService(git_repo, clock=lambda t=ticks: datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
                                 + timedelta(minutes=next(t)))
        work(branch, p.id)
        commit(git_repo, name)
    git(git_repo, "merge", "-q", "--no-edit", "one")
    return p.id


QUORUM = "required_approvals: 2\napprovers: [ben@example.com, cara@example.com, asha@example.com]\nallow_self_approval: false\n"


def test_repair_names_approvals(git_repo, monkeypatch):
    _two_branches(git_repo, monkeypatch, QUORUM, lambda s, p: s.approve(p, actor=BEN), lambda s, p: s.approve(p, actor=CARA))
    [item] = repair_module.plan(git_repo)
    assert item.action == "merge" and "approvals" in item.reason and "implementation" not in item.reason


def test_repair_names_implementation_records(git_repo, monkeypatch):
    _two_branches(git_repo, monkeypatch, "", lambda s, p: s.implement(p, actor=ASHA, commits=["c1111111"]),
                  lambda s, p: s.implement(p, actor=BEN, commits=["c2222222"]))
    [item] = repair_module.plan(git_repo)
    assert item.action == "merge" and "implementation records" in item.reason and "approvals" not in item.reason


def test_repair_names_both(git_repo, monkeypatch):
    def one(s, p):
        s.approve(p, actor=BEN)
        s.implement(p, actor=BEN, commits=["c1111111"])

    def two(s, p):
        s.approve(p, actor=CARA)
        s.implement(p, actor=CARA, commits=["c2222222"])
    _two_branches(git_repo, monkeypatch, QUORUM, one, two)
    [item] = repair_module.plan(git_repo)
    assert item.action == "merge" and "approvals" in item.reason and "implementation records" in item.reason


# ------------------------------------------------------------------ (4) case error names the full path

def test_case_mismatch_names_the_full_tracked_path(git_repo):
    (git_repo / "docs" / "guides").mkdir(parents=True)
    (git_repo / "docs" / "guides" / "a.md").write_text("x", encoding="utf-8")
    commit(git_repo, "files")
    service = DecisionService(git_repo)
    with pytest.raises(InvalidAction) as caught:
        service.propose(Decision(title="Guides", summary="S", scope=Scope(paths=["Docs/guides"])), actor=ASHA)
    text = str(caught.value)
    assert "Use 'docs/guides'" in text and "Use 'docs'" not in text


# ------------------------------------------------------------------ (5) missing --reason

@pytest.mark.parametrize("command", ["reject", "deprecate", "correct"])
def test_missing_reason_is_a_decigraph_message(git_repo, monkeypatch, capsys, command):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    extra = ["--summary", "Fixed"] if command == "correct" else []
    capsys.readouterr()
    assert main([command, d.id, *extra]) == 1
    err = capsys.readouterr().err
    assert '--reason "why" is required' in err and "usage:" not in err


# ------------------------------------------------------------------ (6) triage text

def test_candidate_texts_do_not_say_ignore_this_and_triage_says_it_blocks():
    from decigraph import candidates
    text = Path(candidates.__file__).read_text(encoding="utf-8")
    assert "ignore this" not in text
    item = candidates.CandidateFinding(candidates.CONFLICT_CODE, "warning", "x", ("a", "b"))
    triage = candidates._as_triage(item)
    assert "blocks" in triage.message and "ignore" not in triage.message.lower()


def test_candidate_warning_says_it_blocks_when_required_triage_is_on(git_repo):
    config(git_repo, "required_triage: true\n")
    service = DecisionService(git_repo)
    old = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL",
                                   scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(old.id, actor=ASHA)
    base_commit(git_repo)
    service.propose(Decision(title="Do not use PostgreSQL for orders", summary="Orders must not live in PostgreSQL",
                             scope=Scope(paths=["src/orders"])), actor=ASHA)
    commit(git_repo, "propose")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code in ("triage_required", "candidate_conflict")]
    assert found
    for f in found:
        assert "ignore" not in f.message.lower()
    assert any(f.code == "triage_required" and "blocks" in f.message for f in found)


# ------------------------------------------------------------------ (7) unparsable accepted file

def test_unparsable_accepted_file_is_reported_as_unreadable_not_deleted(git_repo):
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(d.id, actor=ASHA)
    base_commit(git_repo)
    service.decisions.path_for(d.id).write_text("---\nid: [unclosed\n---\nbody\n", encoding="utf-8")
    commit(git_repo, "break")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "decision_removed"]
    assert found and all(f.level == "error" for f in found)
    assert "deleted" not in found[0].message and "cannot be read" in found[0].message
    assert re.search(r"expected|while parsing|yaml|invalid|valid", found[0].message, re.I)


# ------------------------------------------------------------------ (8) repair after a refusal

def test_repair_prints_no_recorded_line_after_a_refusal(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    service = DecisionService(git_repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(d.id, actor=ASHA)
    path = service.decisions.path_for(d.id)
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use Oracle", 1), encoding="utf-8")
    capsys.readouterr()
    assert main(["repair"]) == 1
    captured = capsys.readouterr()
    assert "refuse" in captured.out
    assert "Recorded" not in captured.out and "then commit" not in captured.out


# ------------------------------------------------------------------ (9) chain_forked once; no-op link reason

def test_chain_forked_is_shown_once_per_decision_and_says_how_to_settle_it(git_repo, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "config", "merge.decigraph.driver", f"{sys.executable} -m decigraph merge-driver %O %A %B %P")
    clock = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    p = DecisionService(git_repo, clock=lambda: clock).propose(
        Decision(title="Use Redis for caching", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "base")
    git(git_repo, "branch", "-M", "main")
    for index, name in enumerate(("one", "two", "three")):
        git(git_repo, "checkout", "-q", "-b", name, "main")
        when = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc) + timedelta(minutes=30 * index)
        DecisionService(git_repo, clock=lambda w=when: w).implement(p.id, actor=ASHA, commits=[f"c{index}{index}{index}1111"])
        commit(git_repo, name)
    git(git_repo, "checkout", "-q", "one")
    for name in ("two", "three"):
        subprocess.run(["git", "-C", str(git_repo), "merge", "-q", "--no-edit", name], capture_output=True)
    issues = [i for i in review.verify_worktree(git_repo).issues if i.code == "chain_forked"]
    assert len(issues) == 1, [i.message for i in issues]
    assert "repair --acknowledge" in issues[0].message


def test_noop_link_states_who_and_whether_it_counts(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    service = DecisionService(git_repo)
    a = service.propose(Decision(title="Use PostgreSQL for orders", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use Redis for sessions", summary="S"), actor=BEN).decisions[0]
    assert main(["link", a.id, "related_to", b.id, "-m", "independent: other area"]) == 0
    capsys.readouterr()
    assert main(["link", a.id, "related_to", b.id, "-m", "independent: other area"]) == 0
    out = capsys.readouterr().out
    assert "Nothing to change" in out
    assert "Already linked by asha@example.com, which does not count as a triage waiver" in out
    assert "proposed" in out


# ------------------------------------------------------------------ (10) quorum_unreachable for a small path pool

PATH_POOL = ("required_approvals: 2\nallow_self_approval: false\npath_approvers:\n  - path: src/db\n"
             "    approvers: [asha@example.com, ben@example.com]\n")


def test_two_person_path_rule_warns_at_policy_level_only_without_self_approval():
    """H64 (supersedes the H54 wording): doctor and the checklist promise a warning for exactly required_approvals people."""
    policy = DecisionPolicy.parse(PATH_POOL)
    problems = reachability.policy_problems(policy)
    assert len(problems) == 1 and "exactly 2 eligible approvers" in problems[0] and "src/db" in problems[0]
    assert reachability.policy_problems(DecisionPolicy.parse(PATH_POOL.replace("allow_self_approval: false", "allow_self_approval: true"))) == []


def test_it_warns_only_for_decisions_a_pool_member_proposed_and_names_who_can_propose():
    policy = DecisionPolicy.parse(PATH_POOL)
    by_member = Decision(title="Cache db rows", summary="S", scope=Scope(paths=["src/db"]),
                         proposed_by="human:asha@example.com")
    by_other = Decision(title="Shard db", summary="S", scope=Scope(paths=["src/db"]),
                        proposed_by="human:cara@example.com")
    elsewhere = Decision(title="Style ui", summary="S", scope=Scope(paths=["src/ui"]),
                         proposed_by="human:asha@example.com")
    found = reachability.decision_problems(policy, [by_member, by_other, elsewhere])
    assert [d.title for d, _ in found] == ["Cache db rows"]
    text = found[0][1]
    assert "src/db" in text and "cara" not in text and "anyone other than" in text
    assert "asha@example.com" in text and "ben@example.com" in text


def test_a_pool_smaller_than_required_still_warns_in_policy():
    policy = DecisionPolicy.parse("required_approvals: 2\npath_approvers:\n  - path: src/db\n"
                                  "    approvers: [asha@example.com]\n")
    assert any("src/db" in p for p in reachability.policy_problems(policy))


# ------------------------------------------------------------------ (11) approvers is empty: not introduced here

def test_approvers_empty_warning_is_not_new_when_the_base_has_it(git_repo):
    config(git_repo, "required_approvals: 2\nallow_self_approval: true\n")
    service = DecisionService(git_repo)
    base_commit(git_repo)
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(git_repo, "propose")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "approvers_empty"]
    assert found and all(f.new is False for f in found)


# ------------------------------------------------------------------ (12) overlap info lines collapse

def test_overlap_info_lines_collapse_beyond_ten_per_folder(git_repo):
    service = DecisionService(git_repo)
    for index in range(13):
        d = service.propose(Decision(title=f"Docs rule number {index} xq{index}", summary=f"Rule {index}",
                                     scope=Scope(paths=["docs/guides"])), actor=ASHA).decisions[0]
        service.accept(d.id, actor=ASHA)
    base_commit(git_repo)
    new = service.propose(Decision(title="Another docs rule zzz", summary="Something else", scope=Scope(paths=["docs/guides"])),
                          actor=ASHA).decisions[0]
    service.accept(new.id, actor=ASHA)
    commit(git_repo, "new")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "accepted_scope_overlap"]
    assert len(found) == 11 and all(f.level == "info" for f in found)
    [more] = [f for f in found if "and 3 more" in f.message]
    assert "docs/guides" in more.message


# ------------------------------------------------------------------ (13) prepositions and conjunctions

OLD = "Refund requests are processed asynchronously via a queue"


def _d(summary):
    return Decision(title="Title", summary=summary, scope=Scope(paths=["a"]))


@pytest.mark.parametrize("new", [
    "Refund requests are processed asynchronously via a queue in it",
    "Refund requests are processed asynchronously via a queue for this",
    "Refund requests are processed asynchronously via a queue with that",
    "Refund requests are processed asynchronously via a queue and it",
    "Refund requests are processed asynchronously via queue",
    "Refund requests processed asynchronously via a queue as this",
    "Refund requests are processed asynchronously via a queue from it",
    "Refund requests are processed asynchronously via a queue by this",
    "Refund requests are processed asynchronously via a queue on or at to but",
])
def test_added_or_removed_prepositions_and_conjunctions_are_typo_class(new):
    a = correction.assess(_d(OLD), _d(new))
    assert a.signals == () and not a.guarded, a


def test_content_words_still_guard():
    a = correction.assess(_d(OLD), _d(OLD + " reliably"))
    assert a.guarded


# ------------------------------------------------------------------ (14) link supersedes for a proposed replacement

def test_link_supersedes_a_proposed_replacement_onto_an_accepted_decision(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    service = DecisionService(git_repo)
    old = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL",
                                   scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(old.id, actor=ASHA)
    base_commit(git_repo)
    new = service.propose(Decision(title="Use PostgreSQL and a cache for orders", summary="Orders live in PostgreSQL with a cache",
                                   scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    capsys.readouterr()
    assert main(["link", new.id, "supersedes", old.id, "-m", "replaces the single store"]) == 0
    assert service.get(old.id).status == "accepted"          # takes effect when the replacement is accepted
    commit(git_repo, "link")
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code in ("triage_required", "candidate_conflict")]
    assert not [f for f in report.findings if f.level in ("error", "conflict")], [(f.code, f.message) for f in report.findings]
    # the replacement is accepted, then the old decision is retired by the supersede step
    service = DecisionService(git_repo)
    accepted = service.accept(new.id, actor=ASHA)
    assert any(w.code == "supersede_pending" and "decigraph supersede" in w.message for w in accepted.warnings)
    capsys.readouterr()
    assert main(["supersede", old.id, "--with", new.id]) == 0
    assert DecisionService(git_repo).get(old.id).status == "superseded"
    commit(git_repo, "supersede")
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.level in ("error", "conflict")], [(f.code, f.message) for f in report.findings]
    assert not review.verify_worktree(git_repo).issues or all(
        i.level == "info" for i in review.verify_worktree(git_repo).issues)


def test_link_supersedes_between_two_accepted_decisions_still_points_to_supersede(git_repo):
    service = DecisionService(git_repo)
    a = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    b = service.propose(Decision(title="Use MySQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(a.id, actor=ASHA)
    service.accept(b.id, actor=ASHA)
    with pytest.raises(InvalidAction) as caught:
        service.link(a.id, "supersedes", b.id, actor=ASHA)
    assert "supersede" in str(caught.value)


# ------------------------------------------------------------------ (15) init writes commented optional keys

def test_init_config_has_no_uncommented_optional_keys(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    path = git_repo / ".decisions" / "config.yaml"
    text = path.read_text(encoding="utf-8")
    live = {line.split(":")[0] for line in text.splitlines() if line and not line.startswith(("#", " "))}
    assert live == {"allow_agent_accept", "required_triage"}, live        # H64: required_approvals is commented out at its default
    assert "# required_approvals: 1" in text
    for key in ("approvers", "allow_self_approval", "verify_approvals", "candidate_check"):
        assert f"# {key}:" in text
    default = DecisionPolicy.load(git_repo / ".decisions")
    assert default == DecisionPolicy(allow_agent_accept=False, required_approvals=1, required_triage=True)
    # appending the optional keys must not make a duplicate key
    path.write_text(text + "approvers: [asha@example.com]\nallow_self_approval: false\nverify_approvals: true\n",
                    encoding="utf-8")
    policy = DecisionPolicy.load(git_repo / ".decisions")
    assert policy.approvers == ["asha@example.com"] and policy.allow_self_approval is False


def test_init_flags_still_shape_the_config(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    assert main(["init", "--required-approvals", "2", "--allow-agent-accept"]) == 0
    policy = DecisionPolicy.load(git_repo / ".decisions")
    assert policy.required_approvals == 2 and policy.allow_agent_accept is True


# ------------------------------------------------------------------ (16) scope laundering is documented

def test_scope_laundering_is_documented():
    for relative in ("README.md", "docs/security-model.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "claim:scope-laundering" in text, relative
        assert "self-declared" in text and "component_paths" in text, relative

"""The pull-request review: what changed, what conflicts, what governs the changed code."""
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
AGENT = Actor.agent("claude-code", on_behalf_of="ben@example.com")


def accepted(service, title, actor=ASHA, **scope):
    d = service.propose(Decision(title=title, summary="S", scope=Scope(**scope)), actor=actor).decisions[0]
    return service.accept(d.id, actor=actor).decisions[0]


BEN_GIT = ("Ben Okoro", "ben@example.com")     # events by Ben must be committed by Ben (A7)


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


@pytest.fixture
def project(git_repo):
    """main: two accepted decisions and one source file."""
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = accepted(service, "Use PostgreSQL", paths=["src/db"])
    rest = accepted(service, "REST for public APIs", paths=["src/api"])
    (git_repo / "src" / "db").mkdir(parents=True)
    (git_repo / "src" / "db" / "orders.py").write_text("x = 1\n", encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg, rest


def codes(report, level=None):
    return [f.code for f in report.findings if level is None or f.level == level]


def test_clean_change_passes_and_says_so(project):
    repo, service, pg, rest = project
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    report = review.review(repo, "main")
    assert report.findings == [] and report.changes == [] and report.governed == []
    assert not report.failed("warnings")
    text = review.to_markdown(report)
    assert text.startswith(review.MARKER) and "**Passed**" in text and "No decision changes" in text


def test_new_conflict_between_accepted_decisions_fails_the_review(project):
    repo, service, pg, rest = project
    mongo = accepted(service, "Use MongoDB for orders", actor=BEN, paths=["src/db"])
    service.link(mongo.id, "conflicts_with", pg.id, actor=BEN, note="two stores for the same data")
    commit(repo, "Add MongoDB decision", author=BEN_GIT)
    report = review.review(repo, "main", "HEAD")
    conflict = next(f for f in report.findings if f.level == "conflict")
    assert conflict.code == "accepted_decisions_conflict" and conflict.new
    assert set(conflict.decision_ids) == {mongo.id, pg.id}
    assert report.failed("conflicts") and not report.failed("errors") and not report.failed("never")
    assert "accepted_scope_overlap" not in codes(report)                # the conflicting pair is not also listed as an overlap
    assert [(c.change, c.decision.id, c.after_status, c.by) for c in report.changes] == [("added", mongo.id, "accepted", "Ben Okoro")]
    assert len(report.edges_added) == 1
    text = review.to_markdown(report)
    assert "**Failed**" in text and "### Conflicting decisions" in text
    assert "Use MongoDB for orders" in text and "Use PostgreSQL" in text and "| yes |" in text
    annotations = review.to_annotations(report)
    assert annotations.startswith("::error file=.decisions/decisions/") and "accepted_decisions_conflict" in annotations

    # Once merged, the same conflict is still shown but no longer fails unrelated changes.
    git(repo, "checkout", "-q", "main"); git(repo, "merge", "-q", "feature"); git(repo, "checkout", "-q", "-b", "next")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    later = review.review(repo, "main")
    assert [(f.level, f.new) for f in later.findings] == [("conflict", False)] and not later.failed("warnings")
    assert "| no |" in review.to_markdown(later, show_existing=True) and review.to_annotations(later) == ""
    folded = review.to_markdown(later)
    assert "pre-existing" in folded and "| no |" not in folded      # folded by default: not this change's noise


def test_two_valid_branches_that_form_a_cycle_when_merged(project):
    repo, service, pg, rest = project
    service.link(pg.id, "depends_on", rest.id, actor=ASHA)
    commit(repo, "pg depends on rest")
    git(repo, "checkout", "-q", "main"); git(repo, "checkout", "-q", "-b", "other")
    DecisionService(repo).link(rest.id, "depends_on", pg.id, actor=BEN)
    commit(repo, "rest depends on pg", author=BEN_GIT)
    assert not review.review(repo, "main", "HEAD").failed("warnings")      # each branch is fine alone
    git(repo, "merge", "-q", "feature", "-m", "merge")                    # Git merges cleanly: separate files
    report = review.review(repo, "main", "HEAD")
    cycle = next(f for f in report.findings if f.level == "error")
    assert cycle.code == "depends_on_cycle" and cycle.new and report.failed("errors")
    assert "'Use PostgreSQL'" in cycle.message and "->" in cycle.message


def test_unconfirmed_agent_decisions_and_proposals_are_called_out(project):
    repo, service, pg, rest = project
    by_agent = accepted(service, "Cache product pages", actor=AGENT)
    pending = service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=AGENT).decisions[0]
    report = review.review(repo, "main")                                  # uncommitted working tree
    assert report.head == "working tree"
    assert codes(report, "warning") == ["unconfirmed_agent_decision"] and codes(report, "info") == ["awaiting_decision"]
    assert not report.failed("conflicts") and report.failed("warnings")
    assert [c.by for c in report.changes] == ["claude-code (for ben@example.com)"] * 2
    text = review.to_markdown(report)
    assert "accepted by an AI agent" in text and "### Waiting for a person" in text and "Adopt GraphQL" in text
    service.confirm(by_agent.id, actor=ASHA)
    assert codes(review.review(repo, "main"), "warning") == []


def test_hand_edits_deletions_and_conflict_markers_are_reported(project):
    repo, service, pg, rest = project
    pg_file = service.decisions.path_for(pg.id)
    pg_file.write_text(pg_file.read_text(encoding="utf-8").replace("title: Use PostgreSQL", "title: Use Postgres 17"), encoding="utf-8")
    service.decisions.path_for(rest.id).unlink()
    report = review.review(repo, "main")
    assert codes(report, "warning") == [] and codes(report, "error") == ["accepted_content_changed", "accepted_without_quorum", "approval_content_changed",
                                                               "approval_provenance_missing", "decision_removed", "unjournaled_change"]
    assert {c.change for c in report.changes} == {"changed", "removed"}
    assert next(f for f in report.findings if f.code == "unjournaled_change").path.endswith(pg.id + ".md")

    pg_file.write_text("<<<<<<< HEAD\n" + pg_file.read_text(encoding="utf-8") + "=======\n>>>>>>> other\n", encoding="utf-8")
    broken = review.review(repo, "main")
    unreadable = next(f for f in broken.findings if f.code == "unreadable_record")
    assert unreadable.level == "error" and unreadable.path == f".decisions/decisions/{pg.id}.md" and broken.failed("errors")
    assert f"file=.decisions/decisions/{pg.id}.md" in review.to_annotations(broken)


def test_changed_code_is_matched_to_the_decisions_that_govern_it(project):
    repo, service, pg, rest = project
    (repo / "src" / "db" / "orders.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "src" / "api").mkdir()
    (repo / "src" / "api" / "new.py").write_text("y = 1\n", encoding="utf-8")       # untracked
    (repo / "docs.md").write_text("d\n", encoding="utf-8")
    report = review.review(repo, "main")
    assert [(name, [d.id for d in ds]) for name, ds in report.governed] == [
        ("src/api/new.py", [rest.id]), ("src/db/orders.py", [pg.id])]
    assert "### Decisions governing the changed files" in review.to_markdown(report)
    commit(repo, "code")
    assert [name for name, _ in review.review(repo, "main", "HEAD").governed] == ["src/api/new.py", "src/db/orders.py"]
    data = review.to_json(report)
    assert data["failed"] is False and data["governed"][1]["decisions"][0]["title"] == "Use PostgreSQL"


def test_state_at_reads_committed_records(project):
    repo, service, pg, rest = project
    state = review.state_at(repo, "main")
    assert set(state.decisions) == {pg.id, rest.id} and len(state.events) == 4 and state.unreadable == []
    assert review.state_at(repo, "main", directory="nothing-here").decisions == {}
    assert review.worktree_state(repo / "missing").decisions == {}


def test_agent_cannot_unlink_conflict_so_removal_never_vanishes_silently(project):
    from decigraph.service import PolicyViolation
    repo, service, pg, rest = project
    mongo = accepted(service, "Use MongoDB for orders", actor=BEN, paths=["src/db"])
    service.link(mongo.id, "conflicts_with", pg.id, actor=BEN)
    commit(repo, "Add MongoDB with conflict", author=BEN_GIT)
    git(repo, "checkout", "-q", "-B", "main")           # the conflict is now part of base
    git(repo, "checkout", "-q", "-b", "cleanup")
    with pytest.raises(PolicyViolation, match="conflicts_with"):
        service.unlink(mongo.id, "conflicts_with", pg.id, actor=AGENT)
    assert review.review(repo, "main").edges_removed == []
    service.unlink(mongo.id, "conflicts_with", pg.id, actor=BEN)     # a person may
    commit(repo, "Remove conflict link", author=BEN_GIT)
    report = review.review(repo, "main", "HEAD")
    removed = [f for f in report.findings if f.code == "conflict_link_removed"]
    assert len(removed) == 1 and removed[0].level == "warning"
    assert set(removed[0].decision_ids) == {mongo.id, pg.id}
    assert "accepted_decisions_conflict" not in codes(report) and report.failed("warnings")
    assert not report.failed("conflicts")


def test_pr_review_reports_impact_of_retired_dependency(project):
    repo, service, pg, rest = project
    git(repo, "checkout", "-q", "main")
    service.link(rest.id, "depends_on", pg.id, actor=ASHA)
    commit(repo, "Record dependency")
    git(repo, "checkout", "-q", "-b", "impact")
    replacement = accepted(service, "Replacement database", paths=["src/db"])
    service.supersede(pg.id, replacement.id, actor=ASHA)
    report = review.review(repo, "main")
    assert rest.id in report.impact.dependent_revalidation
    assert report.impact.path(rest.id, after=True) == [rest.id, pg.id]
    assert report.impact.unavailable_dependencies[0]["target_status"] == "superseded"
    assert "Decision impact" in review.to_markdown(report)
    assert rest.id in review.to_json(report)["impact"]["dependent_revalidation"]


def test_pr_review_detects_new_cycle_despite_existing_cycle(project):
    from decigraph import Edge
    repo, service, pg, rest = project
    git(repo, "checkout", "-q", "main")
    a = accepted(service, "First independent choice")
    b = accepted(service, "Second independent choice")
    for source, target in ((pg, rest), (rest, pg)):
        service.edges.create(Edge.create(source.id, "depends_on", target.id))
    commit(repo, "Existing invalid cycle")
    git(repo, "checkout", "-q", "-b", "new-cycle")
    for source, target in ((a, b), (b, a)):
        service.edges.create(Edge.create(source.id, "depends_on", target.id))
    report = review.review(repo, "main")
    cycles = [finding for finding in report.findings if finding.code == "depends_on_cycle"]
    assert len(cycles) == 2
    assert {frozenset(finding.decision_ids) for finding in cycles if finding.new} == {frozenset((a.id, b.id))}
    assert report.failed("errors")


def test_pr_review_detects_new_cycle_edge_within_existing_component(project):
    from decigraph import Edge
    repo, service, pg, rest = project
    git(repo, "checkout", "-q", "main")
    third = accepted(service, "Third choice")
    for source, target in ((pg, rest), (rest, third), (third, pg)):
        service.edges.create(Edge.create(source.id, "depends_on", target.id))
    commit(repo, "Existing cyclic component")
    git(repo, "checkout", "-q", "-b", "new-chord")
    service.edges.create(Edge.create(pg.id, "depends_on", third.id))
    report = review.review(repo, "main")
    cycles = [finding for finding in report.findings if finding.code == "depends_on_cycle"]
    assert len(cycles) == 1 and cycles[0].new
    assert "newly cyclic edges" in cycles[0].message

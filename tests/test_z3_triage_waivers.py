"""H25 / H26 (round 4 r1 r2 r3 r4 r6): who may waive required_triage, and edge files that nobody journaled.

A triage waiver (related_to with a note, depends_on, any link that is not conflicts_with or supersedes) counts only
when a HUMAN who is neither the proposer of either decision (nor acts for one) made it, judged by the actor recorded in
the journal event that created the edge. `decigraph link` says so when it will not count. Edge files are checked
against the journal: no creating event, another actor, or another hash is an error in review and verify."""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.graph.models import Edge
from decigraph.graph.repository import serialize_edge
from decigraph.service import Actor
from forge import hash_of

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
BOT = Actor.agent("rogue", on_behalf_of="cara@example.com")
TRIAGE = ("triage_required", "candidate_conflict")


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


class Project:
    def __init__(self, repo):
        self.repo = repo
        (repo / ".decisions").mkdir(exist_ok=True)
        (repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
        self.service = DecisionService(repo)
        (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
        self.first = self.add("Use PostgreSQL for orders", ASHA)
        commit(repo, "base")
        git(repo, "checkout", "-q", "-b", "feature")
        # Proposed by Ben, accepted by Asha: Asha (accepted a proposal about this path) and Ben are involved.
        self.second = self.add("Use MongoDB for orders", BEN, accept_by=ASHA)

    def add(self, title, proposer, accept_by=None):
        decision = self.service.propose(Decision(title=title, summary="S", scope=Scope(paths=["src/orders"])),
                                        actor=proposer).decisions[0]
        self.service.accept(decision.id, actor=accept_by or proposer)
        return decision

    def link(self, relation, actor, note="independent: different context"):
        return self.service.link(self.second.id, relation, self.first.id, actor=actor, note=note)

    def codes(self, *wanted):
        commit(self.repo, "feature")
        report = review.review(self.repo, "main", "HEAD")
        return [f.code for f in report.findings if f.code in (wanted or TRIAGE)]


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


# ------------------------------------------------------------------ H25: who may waive

def test_r3_an_agent_cannot_waive_with_depends_on(project):
    project.link("depends_on", BOT, note="uses its worker")
    assert project.codes() == ["triage_required"]


def test_an_agent_cannot_waive_with_related_to(project):
    project.link("related_to", BOT)
    assert project.codes() == ["triage_required"]


def test_r6_the_proposer_cannot_waive_their_own_conflict(project):
    project.link("related_to", BEN)                       # Ben proposed the new decision
    assert project.codes() == ["triage_required"]


def test_the_proposer_of_the_older_decision_cannot_waive_either(project):
    project.link("related_to", ASHA)                      # Asha proposed the accepted one
    assert project.codes() == ["triage_required"]


def test_the_proposer_cannot_waive_with_depends_on_either(project):
    project.link("depends_on", BEN, note="")
    assert project.codes() == ["triage_required"]


def test_a_person_who_proposed_neither_can_waive(project):
    project.link("related_to", CARA)
    assert project.codes() == []


def test_a_person_who_proposed_neither_can_waive_with_depends_on(project):
    project.link("depends_on", CARA, note="")
    assert project.codes() == []


def test_an_agent_acting_for_the_proposer_does_not_make_the_proposer_a_waiver_either(project):
    project.link("related_to", Actor.agent("helper", on_behalf_of="ben@example.com"))
    assert project.codes() == ["triage_required"]


def test_conflicts_with_still_settles_the_pair_for_anyone(project):
    project.link("conflicts_with", BOT, note="")
    assert project.codes() == []


def test_an_edge_created_by_a_human_label_but_an_agent_event_does_not_waive(project):
    """Judged by the recorded actor: the file says human, the journal event says agent."""
    project.link("related_to", BOT)
    (path,) = list((project.repo / ".decisions" / "graph" / "edges").glob("edge_*.json"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["created_by"] = "human:cara@example.com"
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    codes = project.codes("triage_required", "edge_actor_mismatch", "edge_hash_mismatch")
    assert "triage_required" in codes and "edge_hash_mismatch" in codes


# ------------------------------------------------------------------ H25: `link` is honest

def test_service_link_warns_when_the_link_will_not_waive(project):
    warned = project.link("related_to", BEN).warnings
    assert [w.code for w in warned] == ["waiver_not_counted"]
    assert "proposed" in warned[0].message
    agent = project.link("depends_on", BOT, note="x").warnings
    assert [w.code for w in agent] == ["waiver_not_counted"] and "agent" in agent[0].message


def test_service_link_is_quiet_when_it_waives(project):
    assert project.link("related_to", CARA).warnings == []


def test_service_link_is_quiet_when_there_is_nothing_to_waive(git_repo):
    git(git_repo, "branch", "-M", "main")
    p = Project(git_repo)
    other = p.add("Add a billing page", ASHA)
    result = p.service.link(other.id, "depends_on", p.first.id, actor=BOT, note="builds on it")
    assert result.warnings == []


def test_r6_cli_link_does_not_say_linked_when_the_waiver_is_ignored(project, monkeypatch, capsys):
    monkeypatch.chdir(project.repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:ben@example.com")
    assert main(["link", project.second.id, "related_to", project.first.id, "-m", "independent: x"]) == 0
    out = capsys.readouterr().out
    assert "Linked." not in out and "does NOT count as a triage waiver" in out and "proposed" in out


def test_cli_link_by_an_agent_says_so(project, monkeypatch, capsys):
    monkeypatch.chdir(project.repo)
    monkeypatch.setenv("DECIGRAPH_AGENT", "rogue")
    assert main(["link", project.second.id, "depends_on", project.first.id, "-m", "uses its worker"]) == 0
    out = capsys.readouterr().out
    assert "Linked." not in out and "does NOT count as a triage waiver" in out and "agent" in out


def test_cli_link_that_waives_says_linked(project, monkeypatch, capsys):
    monkeypatch.chdir(project.repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    assert main(["link", project.second.id, "related_to", project.first.id, "-m", "independent: x"]) == 0
    assert "Linked." in capsys.readouterr().out


# ------------------------------------------------------------------ H26: edge files are checked

def hand_edge(project, created_by="human:cara@example.com", note="independent: forged"):
    edge = Edge.create(project.second.id, "related_to", project.first.id, note=note, created_by=created_by)
    path = project.repo / ".decisions" / "graph" / "edges" / f"{edge.edge_id}.json"
    path.write_text(serialize_edge(edge), encoding="utf-8")
    return edge, path


def test_r2_a_hand_added_edge_with_a_human_created_by_does_not_clear_triage(project):
    hand_edge(project)
    codes = project.codes("triage_required", "unjournaled_edge")
    assert codes.count("triage_required") == 1 and "unjournaled_edge" in codes


def test_r2_review_fails_on_an_unjournaled_edge(project):
    hand_edge(project)
    commit(project.repo)
    report = review.review(project.repo, "main", "HEAD")
    assert [f.level for f in report.findings if f.code == "unjournaled_edge"] == ["error"]
    assert report.failed("errors")


def test_r2_verify_reports_an_unjournaled_edge(project):
    hand_edge(project)
    result = review.verify_worktree(project.repo)
    assert not result.ok and [i.code for i in result.errors if i.code == "unjournaled_edge"]


def test_verify_is_clean_for_edges_the_service_wrote(project):
    project.link("related_to", CARA)
    assert review.verify_worktree(project.repo).ok


def test_an_edge_whose_created_by_differs_from_the_journaled_actor_is_an_error(project):
    project.link("related_to", BEN)                       # journaled as Ben
    (path,) = list((project.repo / ".decisions" / "graph" / "edges").glob("edge_*.json"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["created_by"] = "human:cara@example.com"         # the file now claims Cara (a valid waiver)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # make the journal's hash agree with the new bytes, as a forger who rewrites his own event would
    events = sorted((project.repo / ".decisions" / "journal").glob("*.json"))
    for event_path in events:
        event = json.loads(event_path.read_text(encoding="utf-8"))
        for change in event["changes"]:
            if change["kind"] == "edge":
                change["after_hash"] = hash_of(path)
                event_path.write_text(json.dumps(event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    codes = project.codes("triage_required", "edge_actor_mismatch", "edge_hash_mismatch", "hash_mismatch")
    assert "edge_actor_mismatch" in codes and "triage_required" in codes
    assert not review.verify_worktree(project.repo).ok


def test_an_edge_file_edited_after_it_was_journaled_is_an_error(project):
    project.link("related_to", CARA)
    (path,) = list((project.repo / ".decisions" / "graph" / "edges").glob("edge_*.json"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["note"] = "independent: edited later"
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert "edge_hash_mismatch" in project.codes("edge_hash_mismatch")
    assert [i.code for i in review.verify_worktree(project.repo).errors if i.code == "edge_hash_mismatch"]


def test_a_normal_link_raises_no_edge_finding(project):
    project.link("related_to", CARA)
    assert project.codes("unjournaled_edge", "edge_actor_mismatch", "edge_hash_mismatch") == []

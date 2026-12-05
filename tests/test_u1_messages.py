"""U1: status grouping, clearer errors, quieter scope notes (findings F16, F17, F18)."""
import re
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction, NotFound, PolicyViolation
from conftest import git
from test_cli import cli, propose  # noqa: F401  (fixture reuse)

ASHA = Actor.human("asha@example.com", name="Asha Rao")
AGENT = Actor.agent("builder")


# ----------------------------------------------------------------------- F16

def test_status_groups_proposals_by_author_and_caps_each_group(cli):
    cli("init")
    for n in range(13):
        cli("propose", "--title", f"Agent idea {n:02d}", "--summary", "S", "--as-agent", "bot1")
    cli("propose", "--title", "Other agent idea", "--summary", "S", "--as-agent", "bot2")
    cli("propose", "--title", "Human idea", "--summary", "S")
    out = cli("status")
    assert "Human idea" in out and "Other agent idea" in out
    assert "agent:bot1 (13)" in out and "agent:bot2 (1)" in out
    shown = [line for line in out.splitlines() if "Agent idea" in line]
    assert len(shown) == 10
    assert "... and 3 more (use `decigraph list --status proposed --by agent:bot1`)" in out
    assert "... and" not in out.split("agent:bot2 (1)")[1]
    data = cli.json("status")
    assert len(data["proposed"]) == 15                      # JSON keeps its shape: nothing is capped
    assert data["proposed_by_author"] == {"human:asha@example.com": 1, "agent:bot1": 13, "agent:bot2": 1}


def test_list_filters_by_author_and_tag(cli):
    cli("init")
    cli("propose", "--title", "Human idea", "--summary", "S", "--tag", "db")
    cli("propose", "--title", "Bot idea", "--summary", "S", "--tag", "db", "--as-agent", "bot1")
    cli("propose", "--title", "Bot other", "--summary", "S", "--as-agent", "bot1")
    titles = lambda *a: sorted(d["title"] for d in cli.json("list", *a)["decisions"])
    assert titles("--by", "agent:bot1") == ["Bot idea", "Bot other"]
    assert titles("--by", "bot1") == ["Bot idea", "Bot other"]
    assert titles("--by", "human:asha@example.com") == ["Human idea"]
    assert titles("--by", "bot1", "--tag", "db") == ["Bot idea"]
    assert titles("--status", "proposed", "--by", "bot1") == ["Bot idea", "Bot other"]


# ----------------------------------------------------------------------- F17

def test_cli_validation_errors_name_the_field_and_the_limit(cli):
    cli("init")
    err = cli("propose", "--title", "ab", "--summary", "S", expect=1)
    assert err.strip() == "error: title must be at least 3 characters"
    err = cli("propose", "--title", "x" * 300, "--summary", "S", expect=1)
    assert "title must be at most 240 characters" in err and "pydantic" not in err


def test_short_or_ambiguous_prefix_gets_a_specific_message(service):
    first = service.propose(Decision(title="First one", summary="S"), actor=ASHA).decisions[0]
    with pytest.raises(InvalidAction, match=r"id prefix too short \(need 4\+ characters after dec_\) or ambiguous: .*matches"):
        service.get("dec_" + first.id[4:6])
    with pytest.raises(NotFound, match="does not exist"):
        service.get("dec_ffff")


def test_not_found_wins_over_permission(service, tmp_path):
    (tmp_path / ".decisions" / "config.yaml").write_text("approvers: [boss@example.com]\n", encoding="utf-8")
    real = service.propose(Decision(title="Real one", summary="S"), actor=ASHA).decisions[0]
    with pytest.raises(NotFound, match="Decision 'dec_ffffffff' does not exist"):
        service.approve("dec_ffffffff", actor=ASHA)
    with pytest.raises(NotFound, match="does not exist"):
        service.approve("dec_ffffffff", actor=AGENT)
    with pytest.raises(PolicyViolation):                      # existing decision: permission still applies
        service.approve(real.id, actor=ASHA)


def _break_accepted(service):
    d = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.accept(d.id, actor=ASHA)
    path = service.decisions.path_for(d.id)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^decided_by:.*\n", "", text, flags=re.M)
    text = re.sub(r"^decided_at:.*\n", "", text, flags=re.M)
    path.write_text(text, encoding="utf-8")
    return d, path


def test_accepted_without_decider_is_named_not_blamed_on_merge_markers(cli):
    cli("init")
    _break_accepted(DecisionService(cli.repo))
    out = cli("validate", expect=1)
    assert "accepted but missing decided_by/decided_at" in out
    assert "merge conflict" not in out


def test_review_names_the_real_reason_and_only_mentions_markers_when_present(git_repo):
    service = DecisionService(git_repo)
    (git_repo / "a.txt").write_text("x", encoding="utf-8")
    git(git_repo, "add", "-A"); git(git_repo, "commit", "-q", "-m", "start")
    d, path = _break_accepted(service)
    report = review.review(git_repo, "main")
    message = next(f for f in report.findings if f.code == "unreadable_record").message
    assert "accepted but missing decided_by/decided_at" in message and "merge conflict" not in message
    path.write_text("<<<<<<< HEAD\n" + path.read_text(encoding="utf-8") + "=======\n>>>>>>> o\n", encoding="utf-8")
    message = next(f for f in review.review(git_repo, "main").findings if f.code == "unreadable_record").message
    assert "merge conflict markers" in message


def test_review_header_describes_the_comparison(git_repo):
    service = DecisionService(git_repo)
    service.propose(Decision(title="Base decision", summary="S"), actor=ASHA)
    git(git_repo, "add", "-A"); git(git_repo, "commit", "-q", "-m", "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.propose(Decision(title="Feature decision", summary="S"), actor=ASHA)
    git(git_repo, "add", "-A"); git(git_repo, "commit", "-q", "-m", "feature")
    git(git_repo, "checkout", "-q", "main")
    git(git_repo, "commit", "-q", "--allow-empty", "-m", "main moves on")
    git(git_repo, "checkout", "-q", "feature")
    committed = review.to_markdown(review.review(git_repo, "main", "feature"))
    assert re.search(r"Compared `main` \(merge base `[0-9a-f]{8}`\) with `feature`\.", committed)
    tree = review.to_markdown(review.review(git_repo, "main"))
    assert "with the working tree" in tree and "`working tree`" not in tree


# ----------------------------------------------------------------------- F18

def test_missing_scope_path_is_a_note_for_proposals_and_a_warning_for_accepted(service):
    proposed = service.propose(Decision(title="Plan the API", summary="S", scope=Scope(paths=["src/new_api"])),
                               actor=ASHA).decisions[0]
    accepted = service.propose(Decision(title="Use REST", summary="S", scope=Scope(paths=["src/gone"])),
                               actor=ASHA).decisions[0]
    service.accept(accepted.id, actor=ASHA)
    issues = {i.decision_ids[0]: i for i in service.validate(check_files=True).issues if i.code == "scope_path_missing"}
    assert issues[proposed.id].severity == "info" and issues[accepted.id].severity == "warning"
    assert [w.decision_ids[0] for w in service.validate(check_files=True).warnings] == [accepted.id]


def test_validate_output_counts_notes_apart_from_warnings(cli):
    cli("init")
    propose(cli, "Plan the API", "--path", "src/new_api")
    out = cli("validate", "--strict")                          # a note must not fail --strict
    assert "info" in out and "scope_path_missing" in out
    assert "0 errors, 0 warnings, 1 note" in out
    data = cli.json("validate", "--strict")
    assert data["counts"] == {"errors": 0, "warnings": 0, "notes": 1}
    short = propose(cli, "Accepted API", "--path", "src/gone")
    cli("accept", short)
    assert "0 errors, 1 warning, 1 note" in cli("validate")
    cli("validate", "--strict", expect=1)

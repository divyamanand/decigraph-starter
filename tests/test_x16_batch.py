"""X16: anchor, rename-scope warning, supersede scope check, review noise, decigraph-mcp --root, validate/verify."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, anchor, review
from decigraph.cli import main
from decigraph.service import Actor, InvalidAction
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args, expect=0):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured.out or captured.err
    run.repo = git_repo
    return run


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def accepted(service, title, *paths, components=()):
    decision = service.propose(Decision(title=title, summary="S", scope=Scope(paths=list(paths), components=list(components))),
                               actor=ASHA).decisions[0]
    return service.accept(decision.id, actor=ASHA).decisions[0]


# ------------------------------------------------------------------ anchor

def test_anchor_prints_and_verifies_a_journal_head(cli):
    cli("init")
    cli("propose", "--title", "Use PostgreSQL", "--summary", "S")
    printed = cli("anchor").strip()
    assert printed.startswith("decigraph-anchor:v1:1:")
    data = json.loads(cli("anchor", "--json"))
    assert data["anchor"] == printed and data["events"] == 1
    assert "matches" in cli("anchor", "--verify", printed)
    cli("propose", "--title", "Use Redis for cache", "--summary", "S")
    assert "matches" in cli("anchor", "--verify", printed)          # history only grew: the pinned prefix is intact
    assert cli("anchor").strip() != printed


def test_anchor_detects_rewritten_and_deleted_history(cli):
    cli("init")
    cli("propose", "--title", "Use PostgreSQL", "--summary", "S")
    cli("propose", "--title", "Use Redis for cache", "--summary", "S")
    pinned = cli("anchor").strip()
    events = sorted((cli.repo / ".decisions" / "journal").glob("*.json"))
    original = events[0].read_text(encoding="utf-8")
    forged = json.loads(original)
    forged["note"] = "rewritten"
    events[0].write_text(json.dumps(forged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert "does not match" in cli("anchor", "--verify", pinned, expect=1)
    events[0].write_text(original, encoding="utf-8")
    assert "matches" in cli("anchor", "--verify", pinned)
    events[1].unlink()
    assert "does not match" in cli("anchor", "--verify", pinned, expect=1)
    assert "not a decigraph anchor" in cli("anchor", "--verify", "garbage", expect=1)


def test_anchor_digest_function_is_order_stable():
    one = anchor.digest(["a", "b", "c"])
    assert one == anchor.digest(["a", "b", "c"]) and one != anchor.digest(["a", "c", "b"])
    assert anchor.parse(anchor.format_anchor(3, one)) == (3, one)
    with pytest.raises(ValueError):
        anchor.parse("decigraph-anchor:v2:1:abc")


# ------------------------------------------------------------------ rename scope

def test_review_warns_when_a_rename_leaves_a_scope_behind(git_repo):
    git(git_repo, "branch", "-M", "main")
    (git_repo / "src").mkdir()
    (git_repo / "src" / "orders.py").write_text("x = 1\n", encoding="utf-8")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    accepted(service, "Orders use PostgreSQL", "src/orders.py")
    accepted(service, "Source is typed", "src")
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / "lib").mkdir()
    git(git_repo, "mv", "src/orders.py", "lib/orders.py")
    commit(git_repo, "rename")
    found = [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "scope_path_renamed"]
    assert len(found) == 2 and {f.level for f in found} == {"warning"}      # the file scope and the folder scope
    exact = next(f for f in found if "Orders use PostgreSQL" in f.message)
    assert "src/orders.py" in exact.message and "lib/orders.py" in exact.message and "decigraph amend" in exact.message


def test_rename_inside_a_covered_folder_is_not_flagged(git_repo):
    git(git_repo, "branch", "-M", "main")
    (git_repo / "src").mkdir()
    (git_repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    accepted(service, "Source is typed", "src")
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    git(git_repo, "mv", "src/a.py", "src/b.py")
    commit(git_repo, "rename")
    assert not [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "scope_path_renamed"]


# ------------------------------------------------------------------ supersede scope

def test_supersede_warns_about_an_unrelated_scope(git_repo):
    service = DecisionService(git_repo)
    old = accepted(service, "Use PostgreSQL for orders", "src/orders")
    other = accepted(service, "Use Redis for the web cache", "src/web")
    result = service.supersede(old.id, other.id, actor=ASHA)
    assert [w.code for w in result.warnings] == ["supersede_scope_mismatch"]
    assert "src/web" in result.warnings[0].message and "src/orders" in result.warnings[0].message
    fine_old = accepted(service, "Use MySQL for billing", "src/billing")
    related = accepted(service, "Use MariaDB for billing", "src/billing/store")
    assert service.supersede(fine_old.id, related.id, actor=ASHA).warnings == []
    unscoped = accepted(service, "Use Kafka for events")
    assert service.supersede(unscoped.id, Decision(title="Use Pulsar for events", summary="S",
                                                   scope=Scope(paths=["src/events"])), actor=ASHA).warnings == []


def test_supersede_cli_prints_the_warning(cli):
    cli("init")
    cli("propose", "--title", "Use PostgreSQL for orders", "--summary", "S", "--path", "src/orders")
    first = json.loads(cli("list", "--json"))["decisions"][0]["short_id"]
    cli("accept", first)
    data = json.loads(cli("supersede", first, "--title", "Use MongoDB for orders", "--summary", "S",
                          "--path", "src/web", "--json"))
    assert [w["code"] for w in data["warnings"]] == ["supersede_scope_mismatch"]


def test_review_warns_about_a_supersede_between_unrelated_scopes(git_repo):
    git(git_repo, "branch", "-M", "main")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    old = accepted(service, "Use PostgreSQL for orders", "src/orders")
    new = accepted(service, "Use Redis for the web cache", "src/web")
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.supersede(old.id, new.id, actor=ASHA)
    commit(git_repo, "supersede")
    found = [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "supersede_scope_mismatch"]
    assert len(found) == 1 and found[0].level == "warning"


# ------------------------------------------------------------------ review noise

def test_review_markdown_folds_pre_existing_problems(git_repo):
    git(git_repo, "branch", "-M", "main")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    a = accepted(service, "Use PostgreSQL for orders", "src/orders")
    b = accepted(service, "Use MongoDB for orders", "src/orders")
    service.link(a.id, "conflicts_with", b.id, actor=ASHA)
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feature")
    accepted(service, "Use structured logging", "src/web")
    commit(git_repo, "feature")
    report = review.review(git_repo, "main", "HEAD")
    markdown = review.to_markdown(report)
    assert "pre-existing" in markdown and "<details>" in markdown
    assert "### Conflicting decisions" not in markdown.split("<details>")[0]
    assert "Passed" in markdown
    assert "### Conflicting decisions" in review.to_markdown(report, show_existing=True).split("<details>")[0]
    assert any(f.level == "conflict" and not f.new for f in report.findings)    # still in the JSON


# ------------------------------------------------------------------ decigraph-mcp --root

def test_mcp_server_accepts_root(tmp_path, monkeypatch):
    pytest.importorskip("fastmcp")
    from decigraph import mcp_server
    monkeypatch.delenv("DECIGRAPH_ROOT", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    mcp_server.parse_agent_id(["--root", str(tmp_path), "--agent-id", "bot"])
    assert mcp_server._root() == tmp_path.resolve()


# ------------------------------------------------------------------ validate vs verify

@pytest.mark.parametrize("tamper", ["edit", "delete_event", "delete_decision"])
def test_validate_and_verify_agree_on_tampering(cli, tamper, capsys):
    cli("init")
    cli("propose", "--title", "Use PostgreSQL", "--summary", "S")
    cli("propose", "--title", "Use Redis for cache", "--summary", "S")
    first = json.loads(cli("list", "--json"))["decisions"][0]["short_id"]
    cli("accept", first)
    base = cli.repo / ".decisions"
    if tamper == "edit":
        path = next((base / "decisions").glob("*.md"))
        path.write_text(path.read_text(encoding="utf-8").replace("Use ", "Never use ", 1), encoding="utf-8")
    elif tamper == "delete_event":
        sorted((base / "journal").glob("*.json"))[-1].unlink()
    else:
        next((base / "decisions").glob("*.md")).unlink()
    verify_code = main(["verify"])
    validate_code = main(["validate"])
    capsys.readouterr()
    assert verify_code == 1 and validate_code == 1


def test_service_validate_includes_integrity_when_asked(cli):
    cli("init")
    cli("propose", "--title", "Use PostgreSQL", "--summary", "S")
    path = next((cli.repo / ".decisions" / "decisions").glob("*.md"))
    path.write_text(path.read_text(encoding="utf-8").replace("Use ", "Never use ", 1), encoding="utf-8")
    service = DecisionService(cli.repo)
    report = service.validate(check_files=True, check_integrity=True)
    assert not report.is_valid and any(i.code == "hash_mismatch" for i in report.issues)
    assert service.validate(check_files=True).is_valid          # default unchanged for library callers

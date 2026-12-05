"""AD1 (round 8): the mitigation that does not depend on contradiction recall.

`decigraph accept` lists the other ACCEPTED decisions that cover the same path, component or topic ("Read these before signing"),
`--json` carries them, a bulk accept lists them per decision, the review comment lists them for every decision accepted in the change
(capped, with a count beyond the cap), and a re-proposal of a rejected or superseded decision is called out as reviving a retired one.
"""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, candidates, overlap, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    assert main(["init"]) in (0, None)
    git(git_repo, "branch", "-M", "main")
    return git_repo


def add(service, title, *, paths=("src/web",), components=(), accept=True, summary="S"):
    decision = service.propose(Decision(title=title, summary=summary, scope=Scope(paths=list(paths), components=list(components))),
                               actor=ASHA).decisions[0]
    if accept:
        service.accept(decision.id, actor=CARA)
    return decision


def cli(capsys, *args):
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def test_accept_lists_the_accepted_decisions_that_cover_the_same_path(repo, capsys):
    service = DecisionService(repo)
    first = add(service, "Sessions live in Memcached")
    second = add(service, "Cookies are HttpOnly")
    add(service, "Billing exports are nightly", paths=["src/billing"])
    new = add(service, "Session cache entries expire after an hour", accept=False)
    code, out, _ = cli(capsys, "accept", new.id)
    assert code == 0
    assert "Read these now" in out and "ALREADY recorded" in out
    assert "Sessions live in Memcached" in out and "Cookies are HttpOnly" in out
    assert "Billing exports are nightly" not in out


def test_accept_json_carries_the_same_list(repo, capsys):
    service = DecisionService(repo)
    first = add(service, "Sessions live in Memcached")
    new = add(service, "Session cache entries expire after an hour", accept=False)
    code, out, _ = cli(capsys, "accept", new.id, "--json")
    data = json.loads(out)
    assert code == 0
    assert [item["id"] for item in data["read_before_signing"]] == [first.id]
    assert data["read_before_signing"][0]["title"] == "Sessions live in Memcached" and data["read_before_signing"][0]["why"]
    assert data["read_before_signing_total"] == 1


def test_accept_lists_a_topic_neighbour_in_another_folder(repo, capsys):
    service = DecisionService(repo)
    other = add(service, "Retry policy for webhook deliveries", paths=["src/hooks"])
    new = add(service, "Webhook delivery retry limit", paths=["src/queue"], accept=False)
    code, out, _ = cli(capsys, "accept", new.id, "--json")
    data = json.loads(out)
    assert [item["id"] for item in data["read_before_signing"]] == [other.id]
    assert "topic" in data["read_before_signing"][0]["why"]


def test_accept_with_nothing_covering_it_prints_no_list(repo, capsys):
    service = DecisionService(repo)
    add(service, "Billing exports are nightly", paths=["src/billing"])
    new = add(service, "Session cache entries expire after an hour", accept=False)
    code, out, _ = cli(capsys, "accept", new.id, "--json")
    data = json.loads(out)
    assert data["read_before_signing"] == [] and data["read_before_signing_total"] == 0
    code, out, _ = cli(capsys, "accept", add(service, "Cookies are HttpOnly for web", paths=["src/other"], accept=False).id)
    assert "Read these now" not in out


def test_the_list_is_capped_and_the_rest_is_counted(repo, capsys):
    service = DecisionService(repo)
    for n in range(8):
        add(service, f"Web rule number {n} about cookies")
    new = add(service, "Session cache entries expire after an hour", accept=False)
    code, out, _ = cli(capsys, "accept", new.id, "--json")
    data = json.loads(out)
    assert len(data["read_before_signing"]) == candidates.COVER_CAP == 5
    assert data["read_before_signing_total"] == 8
    code, out, _ = cli(capsys, "accept", add(service, "Another web rule", accept=False).id)
    assert "and 4 more" in out or "and 9 more" in out


def test_bulk_accept_lists_covering_decisions_for_each_decision(repo, capsys):
    service = DecisionService(repo)
    first = add(service, "Sessions live in Memcached")
    one = add(service, "Session cache entries expire after an hour", accept=False)
    two = add(service, "Billing exports are nightly", paths=["src/billing"], accept=False)
    code, out, _ = cli(capsys, "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert data["done"] == 2
    by_id = {row["id"]: row for row in data["read_before_signing"]}
    assert [item["id"] for item in by_id[one.id]["covering"]] == [first.id]
    assert two.id not in by_id
    code, out, _ = cli(capsys, "accept", "--all-ready")
    assert code in (0, 1)


def test_bulk_accept_text_names_the_titles(repo, capsys):
    service = DecisionService(repo)
    add(service, "Sessions live in Memcached")
    add(service, "Session cache entries expire after an hour", accept=False)
    add(service, "Cookies are HttpOnly", accept=False)
    code, out, _ = cli(capsys, "accept", "--all-ready")
    assert "Read these now" in out and "ALREADY recorded" in out and "Sessions live in Memcached" in out


# ---------------------------------------------------------------- the pull request comment
def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def test_the_review_comment_lists_covering_accepted_decisions_for_each_new_accepted_decision(repo):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    for n in range(7):
        add(service, f"Web rule number {n} about cookies")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    add(service, "Session cache entries expire after an hour")
    commit(repo, "feature")
    report = review.review(repo, "main", "HEAD")
    text = review.to_markdown(report)
    assert "Read these before approving" in text
    assert "Session cache entries expire after an hour" in text
    assert "Web rule number" in text and "and 2 more" in text           # five listed, two beyond the cap
    data = review.to_json(report)
    row = next(item for item in data["covering"] if item["title"] == "Session cache entries expire after an hour")
    assert row["total"] == 7 and len(row["covered_by"]) == 5


def test_the_review_comment_lists_them_even_when_the_candidate_check_is_off(repo):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text("candidate_check: off\n", encoding="utf-8")
    add(service, "Sessions live in Memcached")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    add(service, "Session cache entries expire after an hour")
    commit(repo, "feature")
    text = review.to_markdown(review.review(repo, "main", "HEAD"))
    assert "Read these before approving" in text and "Sessions live in Memcached" in text


# ---------------------------------------------------------------- a re-proposal of a retired decision
def retire(service, decision, how):
    if how == "rejected":
        service.reject(decision.id, actor=CARA, reason="not wanted")
    elif how == "deprecated":
        service.deprecate(decision.id, actor=CARA, reason="gone")


def revive_findings(repo, new_title, new_summary="S", paths=("src/shop",)):
    service = DecisionService(repo)
    add(service, new_title, paths=list(paths), accept=False, summary=new_summary)
    commit(repo, "feature")
    return [f for f in review.review(repo, "main", "HEAD").findings if f.code == "revives_retired_decision"]


def test_re_proposing_a_rejected_decision_is_called_out(repo):
    service = DecisionService(repo)
    old = add(service, "Allow guest checkout without an account", paths=["src/shop"], accept=False)
    retire(service, old, "rejected")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    found = revive_findings(repo, "Let shoppers check out as a guest, no account", "Guest checkout for shoppers without an account.")
    assert len(found) == 1 and found[0].level == "warning"
    assert "revives a retired decision" in found[0].message and "rejected" in found[0].message
    assert old.short_id in found[0].message


def test_re_proposing_a_superseded_decision_with_other_words_is_called_out(repo):
    service = DecisionService(repo)
    old = add(service, "Use Memcached for session cache", paths=["src/web"])
    new = add(service, "Use Redis for session cache", paths=["src/web"])
    service.supersede(old.id, new.id, actor=CARA)
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    found = revive_findings(repo, "Cache user sessions in Memcached", "Sessions are kept in a Memcached cluster.", paths=("src/web",))
    assert len(found) == 1 and "superseded" in found[0].message


def test_a_proposal_that_agrees_with_the_rejection_is_not_a_revival(repo):
    service = DecisionService(repo)
    old = add(service, "Allow guest checkout without an account", paths=["src/shop"], accept=False)
    retire(service, old, "rejected")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    assert revive_findings(repo, "Do not allow guest checkout without an account") == []


def test_an_unrelated_proposal_in_the_same_folder_is_not_a_revival(repo):
    service = DecisionService(repo)
    old = add(service, "Allow guest checkout without an account", paths=["src/shop"], accept=False)
    retire(service, old, "rejected")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    assert revive_findings(repo, "Invoices are emailed as PDF") == []


def test_propose_says_it_revives_a_rejected_decision(repo, capsys):
    service = DecisionService(repo)
    old = add(service, "Allow guest checkout without an account", paths=["src/shop"], accept=False)
    retire(service, old, "rejected")
    code, out, _ = cli(capsys, "propose", "--title", "Allow guest checkout without an account", "--summary", "S",
                       "--path", "src/shop", "--json")
    data = json.loads(out)
    assert any(item["id"] == old.id and item["status"] == "rejected" for item in data["retired_matches"])
    code, out, _ = cli(capsys, "propose", "--title", "Allow guest checkout without an account again", "--summary", "S",
                       "--path", "src/shop")
    assert "revives a retired decision" in out and "rejected" in out

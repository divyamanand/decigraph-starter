"""Wave 15 AF2 (H80): ONE revival detector for propose and review, reject-reason classes, no false revival on an unrelated topic,
paraphrase recall on a held-out set (af2_corpus.py)."""
import json

import af2_corpus as corpus
import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, candidates, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
PATH = "src/orders"


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:cara@example.com")
    assert main(["init"]) in (0, None)
    git(git_repo, "branch", "-M", "main")
    return git_repo


def cli(capsys, *args):
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def add(service, title, summary, path=PATH):
    return service.propose(Decision(title=title, summary=summary, scope=Scope(paths=[path])), actor=ASHA).decisions[0]


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def pair(item):
    return item[0], item[1], item[2], item[3]


def retire_and_branch(repo, service, title, summary, how="reject", path=PATH):
    old = add(service, title, summary, path)
    service.reject(old.id, actor=CARA, reason="no")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    return old


def propose_ids(service, decision):
    return {found.decision.id for found in service.overlaps_for(decision).superseded}


def review_ids(repo, decision):
    commit(repo, "feature")
    found = review.review(repo, "main", "HEAD").findings
    return {i for f in found if f.code == "revives_retired_decision" and decision.short_id in f.message
            for i in f.decision_ids if i != decision.id}


# ------------------------------------------------------------------ one detector for propose and review
PARITY = [
    ("Adopt gRPC between services", "Internal services speak gRPC.", "Adopt gRPC between internal services",
     "Services communicate over gRPC with protobuf."),
    ("Use Kafka for order events", "Order events are published to Kafka.", "Stream order events through Kafka topics", "Order events go onto Kafka."),
    ("Allow guest checkout without an account", "Shoppers may check out as guests.", "Allow guest checkout without an account again", "S"),
    ("Use Memcached for session cache", "Sessions live in Memcached.", "Cache user sessions in Memcached", "Sessions are kept in a Memcached cluster."),
]


@pytest.mark.parametrize("old_title,old_summary,new_title,new_summary", PARITY)
def test_propose_and_review_name_the_same_retired_decision(repo, old_title, old_summary, new_title, new_summary):
    service = DecisionService(repo)
    old = retire_and_branch(repo, service, old_title, old_summary)
    new = add(service, new_title, new_summary)
    said_at_propose = propose_ids(service, new)
    said_in_review = review_ids(repo, new)
    assert said_at_propose == said_in_review == {old.id}, (said_at_propose, said_in_review)


def test_both_paths_stay_quiet_on_an_unrelated_proposal(repo):
    service = DecisionService(repo)
    retire_and_branch(repo, service, "Adopt gRPC between services", "Internal services speak gRPC.")
    new = add(service, "Invoices are emailed as PDF", "Customers get a PDF.")
    assert propose_ids(service, new) == set() == review_ids(repo, new)


# ------------------------------------------------------------------ reject classes
def reject_cli(capsys, *args):
    return cli(capsys, "reject", *args)


def test_reject_duplicate_of_records_the_class_in_the_note(repo, capsys):
    service = DecisionService(repo)
    real = add(service, "Billing: enterprise invoices go through Chargebee", "Invoices via Chargebee.", "src/billing")
    stuck = add(service, "Billing adds Chargebee for enterprise invoicing", "Chargebee for invoices.", "src/billing")
    code, out, err = reject_cli(capsys, stuck.id, "--duplicate-of", real.id, "--reason", "same idea, other wording")
    assert code == 0, err
    note = [e.note for e in service.journal.list_all() if e.action == "reject"][-1]
    assert note.startswith("[class: duplicate]") and "same idea, other wording" in note and real.short_id in note


def test_reject_withdrawn_records_the_class_and_needs_no_reason(repo, capsys):
    service = DecisionService(repo)
    stuck = add(service, "Billing adds Chargebee for enterprise invoicing", "Chargebee for invoices.", "src/billing")
    code, out, err = reject_cli(capsys, stuck.id, "--withdrawn")
    assert code == 0, err
    note = [e.note for e in service.journal.list_all() if e.action == "reject"][-1]
    assert note.startswith("[class: withdrawn]")


def test_reject_without_a_class_is_a_merits_rejection_and_the_reason_stays_free_text(repo, capsys):
    service = DecisionService(repo)
    item = add(service, "Use Kafka for order events", "Order events are published to Kafka.")
    code, out, err = reject_cli(capsys, item.id, "--reason", "too heavy for us")
    assert code == 0, err
    note = [e.note for e in service.journal.list_all() if e.action == "reject"][-1]
    assert note == "too heavy for us" and candidates.retire_class(note) == "merits"


def test_reject_class_flags_exclude_each_other_and_a_duplicate_target_must_exist(repo, capsys):
    service = DecisionService(repo)
    item = add(service, "Use Kafka for order events", "Order events are published to Kafka.")
    code, _, err = reject_cli(capsys, item.id, "--withdrawn", "--duplicate-of", item.id)
    assert code != 0 and "only one" in err
    code, _, err = reject_cli(capsys, item.id, "--duplicate-of", "dec_00000000000000000000000000000000")
    assert code != 0 and "not found" in err.lower()
    code, _, err = reject_cli(capsys, item.id, "--duplicate-of", item.id)
    assert code != 0 and "itself" in err


@pytest.mark.parametrize("flags", [("--duplicate-of", "DUP"), ("--withdrawn",)])
def test_a_duplicate_or_withdrawn_rejection_is_not_a_retired_decision_for_revival(repo, capsys, flags):
    service = DecisionService(repo)
    twin = add(service, "Billing: enterprise invoices go through Chargebee", "Invoices via Chargebee.", "src/billing")
    stuck = add(service, "Billing adds Chargebee for enterprise invoicing", "Chargebee handles enterprise invoices.", "src/billing")
    args = [twin.id if a == "DUP" else a for a in flags]
    code, _, err = reject_cli(capsys, stuck.id, *args, "--reason", "stuck at 2 of 3")
    assert code == 0, err
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    new = add(service, "Enterprise invoicing: Chargebee", "Enterprise invoices go through Chargebee.", "src/billing")
    assert propose_ids(service, new) == set()
    assert review_ids(repo, new) == set()


def test_a_merits_rejection_still_counts_as_retired(repo, capsys):
    service = DecisionService(repo)
    stuck = add(service, "Billing adds Chargebee for enterprise invoicing", "Chargebee handles enterprise invoices.", "src/billing")
    code, _, err = reject_cli(capsys, stuck.id, "--reason", "we do not want Chargebee")
    assert code == 0, err
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "feature")
    new = add(service, "Billing: add Chargebee for enterprise invoicing", "Chargebee handles enterprise invoices.", "src/billing")
    assert propose_ids(service, new) == {stuck.id} == review_ids(repo, new)


def test_a_duplicate_rejection_does_not_hide_the_survivor_from_read_these(repo, capsys):
    """The covering list at accept time also skips a duplicate/withdrawn rejection."""
    service = DecisionService(repo)
    twin = add(service, "Billing: enterprise invoices go through Chargebee", "Invoices via Chargebee.", "src/billing")
    stuck = add(service, "Billing adds Chargebee for enterprise invoicing", "Chargebee handles enterprise invoices.", "src/billing")
    reject_cli(capsys, stuck.id, "--duplicate-of", twin.id)
    new = add(service, "Enterprise invoicing: Chargebee", "Enterprise invoices go through Chargebee.", "src/billing")
    code, out, _ = cli(capsys, "accept", new.id, "--json", "--yes")
    assert "RETIRED" not in out


# ------------------------------------------------------------------ an unrelated topic sharing a domain word
def test_refund_who_pays_is_not_a_revival_of_a_refund_threshold(repo):
    service = DecisionService(repo)
    retire_and_branch(repo, service, "Refunds up to 500 euros are paid without manager approval", "Small refunds skip approval.",
                      "ops/refunds")
    new = add(service, "Refunds above 1000 euros are paid by the finance team", "Large refunds go to finance.", "ops/refunds")
    assert propose_ids(service, new) == set() == review_ids(repo, new)


def test_a_different_cap_in_another_unit_is_not_a_revival(repo):
    service = DecisionService(repo)
    retire_and_branch(repo, service, "Payments up to 50,000 EUR per transaction are allowed", "Single payments may reach 50,000 EUR.",
                      "src/payments")
    new = add(service, "Daily cumulative limit of 40,000 EUR per customer", "A customer may send 40,000 EUR per day in total.",
              "src/payments")
    assert propose_ids(service, new) == set() == review_ids(repo, new)


# ------------------------------------------------------------------ recall on wording the lexicon never saw
def _hits(rows):
    def D(t, s):
        return Decision(title=t, summary=s, scope=Scope(paths=["src/x"]))
    return [candidates.is_revival(D(r[2], r[3]), D(r[0], r[1])) for r in rows]


def test_held_out_paraphrase_recall():
    """HELD_OUT_2 was written after HELD_OUT had been looked at and before the folding table existed: the honest number."""
    for rows, floor in ((corpus.HELD_OUT_2, 0.8), (corpus.HELD_OUT, 0.85)):
        hits = _hits(rows)
        missed = [row[2] for row, hit in zip(rows, hits) if not hit]
        assert sum(hits) / len(hits) >= floor, missed


def test_tuning_set_recall():
    hits = _hits(corpus.TUNING)
    missed = [row[2] for row, hit in zip(corpus.TUNING, hits) if not hit]
    assert sum(hits) / len(hits) >= 0.65, missed     # known misses: in-memory store for Redis, "Postgres again", RPC via protobuf


def test_same_domain_other_topic_stays_quiet():
    for rows in (corpus.NEGATIVES, corpus.NEGATIVES_2):
        hits = _hits(rows)
        fired = [row[2] for row, hit in zip(rows, hits) if hit]
        assert fired == []

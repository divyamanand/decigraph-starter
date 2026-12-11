"""Recall on the semantic wording round-10 reviewers used (finding H79): spelled-out numbers, a changed number without a unit,
absolute against conditional wording, a skipped safeguard, path-less proposals, and a decision awaiting its second approval.

Fixtures:

* ``contradiction_h79_tuning.json``: the reproductions named by the round-10 reviewers (r1 java bank, r2 embedded IoT, r4 OSS
  foundation, r6 SOX auditor, r7 ops PM) in their own wording, 40 rows. The unmodified detector flagged 4 of 40. All of it is tuned
  on; three rows are still missed and are listed in ``TUNING_STILL_MISSED`` (a 5 minute reporting period against a 60 s wake
  interval, free returns for all against a restocking fee, a notice at the first carrier scan against one at label creation).
* ``contradiction_h79_heldout.json``: 48 contradicting and 40 consistent pairs written BEFORE any lexicon or rule change of this
  work. The unmodified detector caught 28 of 48 (58%) and flagged 1 of the 40 consistent pairs. THE AUTHOR SAW ITS MISSES while
  building the rules (the safeguard and absolute-wording rules were written with those subjects in mind), so it is reported but is
  NOT an independent measurement: the numbers it gives are an upper bound.
* ``contradiction_h79_sealed.json``: 48 contradicting and 40 consistent pairs in new domains and new wording (health, games, travel,
  energy, schools, retail), written after the first held-out set was seen and BEFORE any further rule change. It was re-measured after each later change (36 to 37 of 48 as a side effect of false-positive fixes driven by other fixtures) but no rule was chosen from it. The
  unmodified detector caught 25 of 48 (52%) and flagged 2 of the 40 consistent pairs (``n28`` and ``n32``); the final detector caught
  37 of 48 (77%) with the same two flagged pairs. This is the number to quote; reviewers measured 28-64% on their own wording and a
  person reading the covering list is the control, not this detector.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, Scope, candidates, overlap, semantic
from decigraph.schema import Signoff

FIXTURES = Path(__file__).parent / "fixtures"
TUNING = json.loads((FIXTURES / "contradiction_h79_tuning.json").read_text(encoding="utf-8"))["contradicting"]
HELD = json.loads((FIXTURES / "contradiction_h79_heldout.json").read_text(encoding="utf-8"))
SEALED = json.loads((FIXTURES / "contradiction_h79_sealed.json").read_text(encoding="utf-8"))
OLD_NEGATIVE_FILES = ["contradiction_corpus.json", "contradiction_h49_sealed.json", "contradiction_h58_tuning.json",
                      "contradiction_h58_heldout.json", "contradiction_h65_tuning.json", "contradiction_h65_heldout.json"]
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

TUNING_STILL_MISSED = {"r2-five-minutes", "r7-free-returns", "r7-notice-scan"}
TUNING_BEFORE = 4               # of 40, the unmodified detector
HELD_BEFORE, SEALED_BEFORE = 28, 25
SEALED_FLAGGED_BEFORE = {"n28", "n32"}
HELD_FLAGGED_BEFORE = {"n32"}
OLD_NEGATIVES_FLAGGED_BEFORE = {"h58_heldout:dc-5", "h65_heldout:c-35"}      # of 576 consistent pairs


def make(item, accepted=False):
    extra = {"decided_by": "human:asha", "decided_at": T0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], rationale=item.get("rationale", ""),
                    status="accepted" if accepted else "proposed",
                    scope=Scope(paths=item.get("paths", ["src"]), tags=item.get("tags", [])),
                    created_at=T0 + timedelta(hours=0 if accepted else 1), **extra)


def review(accepted, new):
    return candidates.heuristic_checker([new], [accepted, new], set())


def propose(accepted, new):
    return overlap.find_overlaps([accepted], new.scope.paths, new.title, components=new.scope.components, new=new)


def hinted(report):
    return {found.decision.id for found in overlap.accepted_first(report)}


def pair(title_a, summary_a, title_b, summary_b, path="firmware/src/watchdog.c"):
    return (make({"title": title_a, "summary": summary_a, "paths": [path]}, True),
            make({"title": title_b, "summary": summary_b, "paths": [path]}))


# ---- the reproductions of the round-10 reviewers ------------------------------------------------------------------------------

@pytest.mark.parametrize("row", [
    pytest.param(row, id=row["id"], marks=pytest.mark.xfail(
        reason="known miss, listed in the docstring", strict=True, raises=AssertionError))
    if row["id"] in TUNING_STILL_MISSED else pytest.param(row, id=row["id"])
    for row in TUNING
])
def test_every_reviewer_reproduction_is_flagged_in_review(row):
    # Run known misses too: an unexpected pass must remove the stale xfail.
    assert review(make(row["accepted"], True), make(row["new"])), row["new"]["title"]


@pytest.mark.parametrize("row", TUNING, ids=lambda row: row["id"])
def test_propose_hints_name_what_review_flags(row):
    """One detector: whatever review flags for the pair, propose lists, with the same accepted decision."""
    accepted, new = make(row["accepted"], True), make(row["new"])
    assert (accepted.id in hinted(propose(accepted, new))) == bool(review(accepted, new)), row["id"]


@pytest.mark.parametrize("row", TUNING, ids=lambda row: row["id"])
def test_a_contradiction_is_never_labelled_a_repeat(row):
    accepted, new = make(row["accepted"], True), make(row["new"])
    assert not any(" repeats accepted " in finding.message for finding in review(accepted, new))
    assert not any("REPEAT of an accepted decision" in line for line in overlap.to_lines(propose(accepted, new)))


def test_tuning_recall_rose_from_the_baseline():
    caught = [row["id"] for row in TUNING if review(make(row["accepted"], True), make(row["new"]))]
    assert len(caught) >= 37 > TUNING_BEFORE, caught
    assert set(row["id"] for row in TUNING) - set(caught) <= TUNING_STILL_MISSED


# ---- held-out sets ---------------------------------------------------------------------------------------------------------------

def _caught(data):
    return [row["id"] for row in data["contradicting"] if review(make(row["accepted"], True), make(row["new"]))]


def _flagged(data):
    return {row["id"] for row in data["consistent"]
            if review(make(row["a"], True), make(row["b"])) or review(make(row["b"], True), make(row["a"]))}


def test_sealed_held_out_recall_rose_and_nothing_new_is_flagged():
    caught = _caught(SEALED)
    assert len(SEALED["contradicting"]) == 48 and len(SEALED["consistent"]) == 40
    assert len(caught) >= 37 > SEALED_BEFORE, (len(caught), "of 48")
    print("sealed held-out recall", len(caught), "of 48; missed", sorted(set(r["id"] for r in SEALED["contradicting"]) - set(caught)))
    assert _flagged(SEALED) <= SEALED_FLAGGED_BEFORE, _flagged(SEALED)


def test_first_held_out_recall_is_reported_and_did_not_fall():
    caught = _caught(HELD)
    assert len(HELD["contradicting"]) == 48 and len(HELD["consistent"]) == 40
    assert len(caught) >= 46 > HELD_BEFORE, (len(caught), "of 48")
    assert _flagged(HELD) <= HELD_FLAGGED_BEFORE, _flagged(HELD)


def test_false_positives_on_every_old_consistent_pair_stay_under_one_percent():
    total, flagged = 0, set()
    for name in OLD_NEGATIVE_FILES:
        for row in json.loads((FIXTURES / name).read_text(encoding="utf-8")).get("consistent", []):
            total += 1
            if review(make(row["a"], True), make(row["b"])) or review(make(row["b"], True), make(row["a"])):
                flagged.add(f"{name.split('_', 1)[1][:-5]}:{row['id']}")
    assert total >= 570
    assert len(flagged) / total < 0.01, (len(flagged), total, sorted(flagged))
    assert flagged <= OLD_NEGATIVES_FLAGGED_BEFORE, sorted(flagged - OLD_NEGATIVES_FLAGGED_BEFORE)


# ---- spelled-out numbers -----------------------------------------------------------------------------------------------------------

def test_spelled_out_numbers_become_digits():
    assert semantic.spelled_to_digits("keep it for forty-five minutes") == "keep it for 45 minutes"
    assert semantic.spelled_to_digits("two hundred and fifty requests") == "250 requests"
    assert semantic.spelled_to_digits("every half an hour") == "every 30 minutes"
    assert semantic.spelled_to_digits("a hundred items") == "100 items"
    assert semantic.spelled_to_digits("one two") == "one two"


def test_seven_years_against_ten_years():
    accepted, new = pair("Audit log retention of 10 years", "Entries are retained for 10 years.",
                         "Audit log retention of seven years", "Entries are retained for seven years.")
    assert review(accepted, new) and accepted.id in hinted(propose(accepted, new))


def test_two_minutes_and_120_seconds_are_the_same_value():
    accepted, new = pair("MQTT keepalive is 120 s", "Keepalive interval 120 seconds.", "Keepalive of two minutes for the broker link", "The client pings every two minutes.")
    assert not [f for f in review(accepted, new) if "different" in f.message]
    other = make({"title": "MQTT keepalive is ninety seconds", "summary": "Keepalive interval ninety seconds.", "paths": ["src/x"]})
    assert review(accepted, other)


# ---- a changed number without a unit -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old, new", [
    (("Daily cumulative limit of 40,000 EUR per customer", "Payments per customer per day are capped at 40,000 EUR."),
     ("Daily cap is 25,000", "The daily cap per customer is 25,000.")),
    (("Free shipping threshold is 50", "Orders of 50 or more ship free."), ("Free shipping starts at 80", "Free shipping starts at 80.")),
    (("Reorder alert is raised at 15", "The reorder alert threshold is 15 units."), ("Raise the alert when stock hits 5", "The alert fires when stock hits 5 units.")),
])
def test_a_changed_number_without_a_unit_is_flagged_whatever_the_verb(old, new):
    accepted, proposal = pair(*old, *new)
    assert review(accepted, proposal), new
    assert accepted.id in hinted(propose(accepted, proposal))


@pytest.mark.parametrize("old, new", [
    (("Reporting job 7 exports to bucket reports-7", "Report 7 goes to bucket reports-7."), ("Reporting job 12 exports to bucket reports-12", "Report 12 goes to bucket reports-12.")),
    (("Sensor calibration table 5-5 stored in flash page 55", "Coefficients set 5-5 are kept in flash page 55."),
     ("Sensor calibration table 4-4 stored in flash page 44", "Coefficients set 4-4 are kept in flash page 44.")),
    (("Agent 3 decision 1 about module m3x1", "Agent 3 chooses option 1 for m3x1."), ("Agent 4 decision 5 about module m4x5", "Agent 4 chooses option 5 for m4x5.")),
])
def test_numbers_that_only_number_things_are_not_values(old, new):
    accepted, proposal = pair(*old, *new)
    assert semantic.semantic_reasons(proposal, accepted) == [] and semantic.semantic_reasons(accepted, proposal) == []


def test_the_same_number_in_other_words_is_not_a_change():
    accepted, proposal = pair("Free shipping threshold is 75", "Orders of 75 EUR or more ship free.",
                              "Free shipping begins at 75", "Shipping is free once the basket reaches 75 EUR.")
    assert not [f for f in review(accepted, proposal) if "different number" in f.message]


def test_a_rule_for_another_audience_is_not_a_changed_number():
    accepted, proposal = pair("Delivery is free above 60 EUR", "Baskets under 60 EUR pay a delivery fee.",
                              "Delivery is free for members above 40 EUR", "Members get a lower threshold.")
    assert not review(accepted, proposal)


# ---- absolute against conditional ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old, new", [
    (("Free shipping on orders over 50 EUR", "Orders above 50 EUR ship free."), ("Free delivery on every order", "All orders ship free.")),
    (("Pickers work in batches of 20 orders", "Warehouse pickers collect orders in batches of 20."), ("Pickers handle one order at a time", "Orders are picked one at a time.")),
    (("Refunds are capped at 200 EUR per ticket", "Agents cannot refund more than 200 EUR on one ticket."), ("Refunds are uncapped", "Agents may refund any amount.")),
    (("Orders placed before noon ship the same day", "Late orders go out the next working day."), ("All orders ship the following working day only", "Nothing ships on the day it is ordered.")),
])
def test_absolute_wording_against_a_condition_is_flagged(old, new):
    accepted, proposal = pair(*old, *new)
    assert review(accepted, proposal), new
    assert accepted.id in hinted(propose(accepted, proposal))


@pytest.mark.parametrize("old, new", [
    (("Workers heartbeat every 10 seconds", "Each worker pings the supervisor."), ("Leases expire after 30 seconds", "A lease that is not renewed is dropped.")),
    (("Deploy to production on weekdays only", "No deploys at the weekend."), ("Deploys are announced in the release channel", "Every deploy is posted to chat.")),
    (("Delivery is free above 60 EUR", "Baskets under 60 EUR pay a delivery fee."), ("Delivery fees are shown before payment", "The fee is part of the basket summary.")),
])
def test_an_every_interval_or_an_unrelated_sentence_is_not_a_universal_rule(old, new):
    accepted, proposal = pair(*old, *new)
    assert not review(accepted, proposal)


# ---- a skipped safeguard ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old, new", [
    (("Hardware watchdog timeout is 12 s", "IWDG armed with a 12 second timeout."), ("Pause the watchdog during flash writes", "The watchdog is stopped while the flash is programmed.")),
    (("Database connections use TLS", "Clients refuse an unencrypted database connection."), ("Allow plaintext database connections inside the VPC", "The VPC is trusted.")),
    (("Order creation is idempotent via request id", "A repeated request id returns the first order."), ("Process repeated order requests independently", "No dedup of order requests.")),
    (("Deploys require a canary stage", "Every release goes to 5 percent first."), ("Disable the canary stage for hotfixes", "Hotfixes go to all traffic.")),
    (("OTA images must be signed with Ed25519", "The bootloader verifies a signature."), ("Recovery mode may skip signature checks", "Any image is accepted in recovery.")),
    (("Use TLS 1.3 minimum on gateway", "Gateway rejects TLS older than 1.3."), ("TLS 1.1 for legacy partners", "Legacy partners may connect with TLS 1.1.")),
])
def test_skipping_a_named_safeguard_is_flagged(old, new):
    accepted, proposal = pair(*old, *new)
    assert review(accepted, proposal), new
    assert accepted.id in hinted(propose(accepted, proposal))


@pytest.mark.parametrize("sentence, family, expected", [
    pytest.param("never disable the watchdog", "watchdog", "on",
                 marks=pytest.mark.xfail(strict=True, raises=AssertionError,
                                         reason="negated disabling verb is interpreted as off")),
    pytest.param("do not bypass authentication", "authentication", "on",
                 marks=pytest.mark.xfail(strict=True, raises=AssertionError,
                                         reason="negated bypass verb is interpreted as off")),
    ("disable the watchdog", "watchdog", "off"),
    ("bypass authentication", "authentication", "off"),
    ("keep the watchdog enabled", "watchdog", "on"),
    ("disable the watchdog and require authentication", "authentication", "on"),
    pytest.param("require authentication and disable the watchdog", "authentication", "on",
                 marks=pytest.mark.xfail(strict=True, raises=AssertionError,
                                         reason="disabling verb leaks across safeguard clauses")),
])
def test_safeguard_stance_respects_prohibited_disabling(sentence, family, expected):
    """A prohibition on disabling a safeguard is not a disabled safeguard."""
    assert semantic._family_stance([sentence], family) == expected


def test_requiring_the_safeguard_the_accepted_decision_requires_is_not_flagged():
    accepted, proposal = pair("Deploys require a canary stage", "Every release goes to 5 percent first.",
                              "Canary stages may be extended on request", "The owner can hold at 5 percent longer.")
    assert not review(accepted, proposal)


def test_a_tls_version_without_a_minimum_is_not_a_conflict():
    accepted, proposal = pair("Use TLS 1.3 for public endpoints", "Public endpoints negotiate TLS 1.3.",
                              "Allow TLS 1.2 for legacy partner connections", "Partners that cannot do 1.3 connect with TLS 1.2.")
    assert not review(accepted, proposal)


# ---- a decision that names no path ---------------------------------------------------------------------------------------------------

def test_a_tag_only_proposal_is_compared_by_the_words_of_its_text():
    accepted = make({"title": "Use SQLite for the local store", "summary": "Use SQLite as the default local store.", "paths": ["src/flowkit/store.py"]}, True)
    new = make({"title": "Drop SQLite for local persistence", "summary": "Use LMDB for local persistence.", "paths": [], "tags": ["storage"]})
    assert review(accepted, new)
    assert accepted.id in hinted(propose(accepted, new))


def test_a_tag_only_proposal_finds_a_limit_through_synonyms():
    accepted = make({"title": "Per-transaction limit of 10,000 EUR for retail payments",
                     "summary": "Retail payments above 10,000 EUR are rejected.", "paths": ["src/payments/LimitPolicy.java"]}, True)
    new = make({"title": "No cap on transfer value", "summary": "Customers may transfer any amount in one payment.", "paths": [], "tags": ["limits"]})
    assert review(accepted, new)
    assert accepted.id in hinted(propose(accepted, new))


def test_a_tag_only_proposal_with_nothing_in_common_is_not_compared():
    accepted = make({"title": "Per-transaction limit of 10,000 EUR for retail payments", "summary": "Retail payments above 10,000 EUR are rejected.",
                     "paths": ["src/payments"]}, True)
    new = make({"title": "Rename the onboarding page", "summary": "Use the product name in the heading.", "paths": [], "tags": ["web"]})
    assert not review(accepted, new)


# ---- a decision awaiting its second approval ----------------------------------------------------------------------------------------

def _awaiting(title, summary, path="src/limits"):
    decision = make({"title": title, "summary": summary, "paths": [path]})
    decision.approvals = [Signoff(by="human:ben", at=T0, note="")]
    return decision


def test_propose_hints_a_decision_that_correct_sent_back_to_proposed():
    waiting = _awaiting("Daily cap is 25,000", "The daily cap per customer is 25,000.")
    new = make({"title": "Daily cap is 40,000", "summary": "The daily cap per customer is 40,000.", "paths": ["src/limits"]})
    report = overlap.find_overlaps([waiting], new.scope.paths, new.title, new=new)
    assert overlap.accepted_first(report) == [] and [f.decision.id for f in overlap.awaiting_first(report)] == [waiting.id]
    lines = "\n".join(overlap.to_lines(report))
    assert "contradicts a decision awaiting its second approval" in lines, lines
    payload = overlap.to_json(report)
    assert [row["id"] for row in payload["awaiting_approval_conflicts"]] == [waiting.id]
    assert payload["awaiting_approval_conflicts"][0]["awaiting"] == "awaiting its second approval"


def test_a_proposed_decision_with_no_approval_is_not_called_awaiting():
    plain = make({"title": "Daily cap is 25,000", "summary": "The daily cap per customer is 25,000.", "paths": ["src/limits"]})
    new = make({"title": "Daily cap is 40,000", "summary": "The daily cap per customer is 40,000.", "paths": ["src/limits"]})
    report = overlap.find_overlaps([plain], new.scope.paths, new.title, new=new)
    assert overlap.awaiting_first(report) == []
    assert "awaiting" not in "\n".join(overlap.to_lines(report))


def test_a_waiting_decision_in_another_scope_is_found_through_its_topic_words():
    waiting = _awaiting("Daily cap is 25,000", "The daily cap per customer is 25,000.", path="src/other")
    new = make({"title": "Daily cap is 40,000", "summary": "The daily cap per customer is 40,000.", "paths": ["src/limits"]})
    report = overlap.find_overlaps([waiting], new.scope.paths, new.title, new=new)
    assert [f.decision.id for f in overlap.awaiting_first(report)] == [waiting.id]

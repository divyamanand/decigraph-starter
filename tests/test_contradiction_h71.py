"""Recall on the wording reviewers actually used (round 9), and the labels and hints that go with it.

Fixtures:

* ``contradiction_h71_tuning.json``: the reproductions named by the round-9 reviewers (a rationale that reuses the accepted decision's word,
  QoS 0 vs 1, 2.8 V vs 3.3 V, 30 s vs 8 s, light vs deep sleep, RSA vs Ed25519, 7 vs 90 days, Paddle vs Stripe, Webpack vs Vite, a shared
  API key vs mTLS, tenant id in the body, per-IP vs per-tenant, annual billed monthly, 3 vs 5 business days ...) in their own wording.
  All of it is tuned on.
* ``contradiction_h71_heldout.json``: 48 contradicting and 40 consistent pairs, written BEFORE any lexicon or rule change of this work, in
  the same classes with subjects nobody tuned on (numbers, levels, modes, vendors, scopes). The unmodified detector caught 36 of the 48
  (75.0%) and flagged none of the 40 consistent pairs. It is measured here once more after the work and was never used to decide what to
  add. Reviewers measured 28-64% on their own wording; a person reading the covering list is the control, not this detector.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, Scope, candidates, overlap
from decigraph.schema import Alternative

FIXTURES = Path(__file__).parent / "fixtures"
TUNING = json.loads((FIXTURES / "contradiction_h71_tuning.json").read_text(encoding="utf-8"))["contradicting"]
HELD = json.loads((FIXTURES / "contradiction_h71_heldout.json").read_text(encoding="utf-8"))
OLD_NEGATIVE_FILES = ["contradiction_corpus.json", "contradiction_h49_sealed.json", "contradiction_h58_tuning.json",
                      "contradiction_h58_heldout.json", "contradiction_h65_tuning.json", "contradiction_h65_heldout.json"]
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

HELD_BEFORE = 36                    # caught by the unmodified detector, of 48
OLD_NEGATIVES_FLAGGED_BEFORE = {"h58_heldout:dc-5", "h65_heldout:c-35"}      # of 616 consistent pairs
REPEAT_ROWS = {"repeat-summary"}    # rows of the tuning fixture that REPEAT an accepted decision


def make(item, accepted=False):
    extra = {"decided_by": "human:asha", "decided_at": T0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], rationale=item.get("rationale", ""),
                    status="accepted" if accepted else "proposed", scope=Scope(paths=item.get("paths", ["src"])),
                    created_at=T0 + timedelta(hours=0 if accepted else 1),
                    alternatives=[Alternative(name=a["name"], rejected_reason=a.get("rejected_reason", ""))
                                  for a in item.get("alternatives", [])], **extra)


def review(accepted, new):
    return candidates.heuristic_checker([new], [accepted, new], set())


def propose(accepted, new):
    report = overlap.find_overlaps([accepted], new.scope.paths, new.title, components=new.scope.components, new=new)
    return report


def hinted(report):
    return {found.decision.id for found in overlap.accepted_first(report)}


# ---- R9-OSS-1: a rationale that reuses the accepted decision's word must not silence the check -------------------------------

def test_a_rationale_that_reuses_the_accepted_word_does_not_silence_the_check():
    accepted = make({"title": "Retry failed HTTP requests three times with exponential backoff",
                     "summary": "Network client retries up to 3 times with backoff.",
                     "rationale": "Because Retry failed HTTP requests three times with exponential backoff.", "paths": ["src/net"]}, True)
    with_rationale = make({"title": "Never retry HTTP requests", "summary": "Fail immediately and surface the error.",
                           "rationale": "Retries amplify load.", "paths": ["src/net"]})
    without = make({"title": "Never retry HTTP requests", "summary": "Fail immediately and surface the error.", "paths": ["src/net"]})
    assert review(accepted, without), "the no-rationale form was already caught"
    assert review(accepted, with_rationale), "R9-OSS-1: the rationale mentions 'Retries' and silenced the check"
    assert accepted.id in hinted(propose(accepted, with_rationale))


def test_the_rationale_still_counts_when_title_and_summary_say_nothing_about_the_subject():
    accepted = make({"title": "Use PostgreSQL for orders", "summary": "Orders live in PostgreSQL.", "paths": ["src/orders"]}, True)
    new = make({"title": "Orders storage", "summary": "Decided after the spike.", "rationale": "We use MongoDB for orders.",
                "paths": ["src/orders"]})
    assert review(accepted, new)


# ---- tuned classes (reviewer wording) --------------------------------------------------------------------------------------

TUNING_STILL_MISSED: set[str] = set()      # filled in from the measurement after the work


@pytest.mark.parametrize("row", TUNING, ids=lambda row: row["id"])
def test_every_reviewer_reproduction_is_flagged_in_review(row):
    if row["id"] in TUNING_STILL_MISSED:
        pytest.xfail("known miss, listed in the docstring of the contradiction module")
    assert review(make(row["accepted"], True), make(row["new"])), row["new"]["title"]


@pytest.mark.parametrize("row", TUNING, ids=lambda row: row["id"])
def test_propose_hints_name_what_review_flags(row):
    """One detector: whatever review flags for the pair, propose lists the same accepted decision, with a reason."""
    accepted, new = make(row["accepted"], True), make(row["new"])
    flagged_in_review = bool(review(accepted, new))
    hinted_at_propose = accepted.id in hinted(propose(accepted, new))
    assert hinted_at_propose == flagged_in_review, (row["id"], flagged_in_review, hinted_at_propose)


@pytest.mark.parametrize("row", TUNING, ids=lambda row: row["id"])
def test_a_contradiction_is_never_labelled_a_repeat(row):
    accepted, new = make(row["accepted"], True), make(row["new"])
    findings = review(accepted, new)
    lines = overlap.to_lines(propose(accepted, new))
    repeat_in_review = any(" repeats accepted " in finding.message for finding in findings)
    repeat_in_propose = any("REPEAT of an accepted decision" in line for line in lines)
    if row["id"] in REPEAT_ROWS:
        assert repeat_in_review and repeat_in_propose, (findings, lines)
    else:
        assert not repeat_in_review and not repeat_in_propose, (findings, lines)


def test_qos_and_voltage_say_which_value_differs():
    rows = {row["id"]: row for row in TUNING}
    for key, left, right in (("iot-qos", "QoS 1", "QoS 0"), ("iot-volt", "3.3 V", "2.8 V")):
        row = rows[key]
        finding = review(make(row["accepted"], True), make(row["new"]))[0].message
        assert "may conflict" in finding and left.lower() in finding.lower() and right.lower() in finding.lower(), finding


# ---- repeat detection when the title differs ---------------------------------------------------------------------------------

def test_a_repeat_with_a_different_title_and_the_same_summary_is_called_a_repeat():
    row = next(row for row in TUNING if row["id"] == "repeat-summary")
    accepted, new = make(row["accepted"], True), make(row["new"])
    messages = [finding.message for finding in review(accepted, new)]
    assert messages and " repeats accepted " in messages[0] and "summar" in messages[0]
    lines = "\n".join(overlap.to_lines(propose(accepted, new)))
    assert "REPEAT of an accepted decision" in lines and "summar" in lines


def test_the_same_summary_with_a_different_number_is_not_a_repeat():
    accepted = make({"title": "Trial length", "summary": "New tenants get a trial that lasts 14 days and then convert to the free plan automatically.",
                     "paths": ["billing"]}, True)
    new = make({"title": "Trial period", "summary": "New tenants get a trial that lasts 30 days and then convert to the free plan automatically.",
                "paths": ["billing"]})
    messages = [finding.message for finding in review(accepted, new)]
    assert messages and " repeats accepted " not in messages[0]


def test_independent_decisions_with_boilerplate_summaries_are_not_summary_repeats():
    template = "Chosen option: Option A, because it is simpler."
    accepted = make({"title": "Adopt cache policy", "summary": template, "paths": ["src/cli"]}, True)
    new = make({"title": "Adopt queue naming", "summary": template, "paths": ["src/cli"]})
    assert not any("summar" in finding.message for finding in review(accepted, new))


# ---- the right partner --------------------------------------------------------------------------------------------------------

def test_the_hint_names_the_right_partner_and_the_right_reason():
    voucher = make({"title": "Late deliveries get an automatic 10 percent voucher",
                    "summary": "When a parcel misses its SLA date the customer automatically receives a 10 percent voucher.",
                    "paths": ["ops/sla"]}, True)
    sla = make({"title": "Standard delivery SLA is 3 business days",
                "summary": "Standard delivery orders must be delivered within 3 business days of dispatch.", "paths": ["ops/sla"]}, True)
    new = make({"title": "No compensation for late parcels", "summary": "Late parcels do not get vouchers; customers may contact support.",
                "paths": ["ops/sla"]})
    report = overlap.find_overlaps([voucher, sla], new.scope.paths, new.title, new=new)
    first = overlap.accepted_first(report)
    assert [found.decision.id for found in first] == [voucher.id], [found.decision.title for found in first]
    assert "late" in first[0].why.lower() and "opposite polarity" in first[0].why
    findings = candidates.heuristic_checker([new], [voucher, sla, new], set())
    assert [finding.decision_ids[1] for finding in findings] == [voucher.id]


# ---- held-out: written before the work; reported, not tuned on -----------------------------------------------------------------

def test_held_out_recall_is_reported_and_did_not_fall():
    caught = [row["id"] for row in HELD["contradicting"] if review(make(row["accepted"], True), make(row["new"]))]
    assert len(HELD["contradicting"]) == 48 and len(HELD["consistent"]) == 40
    assert len(caught) >= HELD_BEFORE, (len(caught), "of 48")
    missed = [row["id"] for row in HELD["contradicting"] if row["id"] not in caught]
    print("held-out recall", len(caught), "of 48; missed", missed)


def test_held_out_consistent_pairs_are_not_flagged():
    flagged = [row["id"] for row in HELD["consistent"]
               if review(make(row["a"], True), make(row["b"])) or review(make(row["b"], True), make(row["a"]))]
    assert len(flagged) <= 1, flagged


def test_false_positives_on_every_old_consistent_pair_stay_under_one_percent():
    total, flagged = 0, set()
    for name in OLD_NEGATIVE_FILES:
        for row in json.loads((FIXTURES / name).read_text(encoding="utf-8")).get("consistent", []):
            total += 1
            if review(make(row["a"], True), make(row["b"])) or review(make(row["b"], True), make(row["a"])):
                flagged.add(f"{name.split('_', 1)[1][:-5]}:{row['id']}")
    assert total >= 570
    assert len(flagged) / total < 0.01, (len(flagged), total, sorted(flagged))
    assert len(flagged - OLD_NEGATIVES_FLAGGED_BEFORE) <= 2, sorted(flagged - OLD_NEGATIVES_FLAGGED_BEFORE)

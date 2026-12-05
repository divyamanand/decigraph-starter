"""H58 (round 7, wave 12 AC2): contradiction recall on domain paraphrases and "near-duplicate of an ACCEPTED decision is a repeat".

Two fixtures, both written by the author of the detector (so real-world recall is lower still):

* ``contradiction_h58_tuning.json``: 99 contradicting and 72 consistent pairs in mobile, infrastructure, ML and fintech wording. Batch A holds
  the 14 misses listed in H58 plus 11 variants, batch B and C were written as held-out drafts but then read while the lexicon was
  extended, so ALL of it is tuned-on. The unmodified detector caught 29 of the 99 (29%): 8/25, 11/34, 10/40.
* ``contradiction_h58_heldout.json`` (batch D): 37 contradicting and 28 consistent pairs written after the lexicon work, on subjects
  nobody tuned on. Measured against the unmodified detector first (9 of 37, 24%), and against the final one: 9 of 37 after the lexicon
  work, 11 of 37 (30%) after one further general rule (a negated and an affirmative TITLE that share two words covering two thirds of
  the shorter one). The honest reading: the lexicon fixes the paraphrase classes it names and generalises hardly at all.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, Scope, candidates, contradiction, overlap
from decigraph.schema import Alternative

FIXTURES = Path(__file__).parent / "fixtures"
TUNING = json.loads((FIXTURES / "contradiction_h58_tuning.json").read_text(encoding="utf-8"))
HELD = json.loads((FIXTURES / "contradiction_h58_heldout.json").read_text(encoding="utf-8"))
OLD = json.loads((FIXTURES / "contradiction_corpus.json").read_text(encoding="utf-8"))
H49 = json.loads((FIXTURES / "contradiction_h49_sealed.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

# Pairs that are still missed (they need meaning, or a lexicon entry nobody wrote); anything new must be explained here.
TUNING_MISSED = {"f-dedupe", "f-explain", "f-feature-store", "f-iac-console", "f-intl", "f-kyc-doc", "f-model-size", "f-ssl-debug",
                 "h-autoscale", "h-fx", "h-logs-device", "h-min-os", "h-registry"}
HELD_FLAGGED = {"dc-5"}      # "CI runs on ephemeral runners" / "CI caches dependencies between runs": flagged before H58 too

# The 14 misses named in H58 (one pair each in the tuning fixture).
H58_LISTED = ["t-public-ip", "t-signed-image", "t-io1-gp3", "t-sharedprefs", "t-consent-analytics", "t-backoff", "t-test-split",
              "t-subject-split", "t-pan", "t-sliding", "t-dual-control", "t-doubles", "t-revived-alt", "t-apikeys"]


def make(item, accepted=False, alternatives=()):
    extra = {"decided_by": "human:asha", "decided_at": T0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], status="accepted" if accepted else "proposed",
                    scope=Scope(paths=item.get("paths", ["src"])), created_at=T0 + timedelta(hours=0 if accepted else 1),
                    alternatives=[Alternative(name=a["name"], rejected_reason=a.get("rejected_reason", "")) for a in alternatives], **extra)


def check(accepted, new):
    return candidates.heuristic_checker([new], [accepted, new], set())


def caught(row):
    return bool(check(make(row["accepted"], True, row["accepted"]["alternatives"]), make(row["new"])))


def flagged(row):
    return bool(check(make(row["a"], True), make(row["b"])) or check(make(row["b"], True), make(row["a"])))


def test_the_fixtures_have_the_promised_size_and_record_the_unmodified_measurement():
    assert len(TUNING["contradicting"]) == 99 and len(TUNING["consistent"]) == 72
    assert len(HELD["contradicting"]) == 37 and len(HELD["consistent"]) == 28
    before = TUNING["measured_before_any_change"]
    assert [(before[k]["caught"], before[k]["of"]) for k in "ABC"] == [(8, 25), (11, 34), (10, 40)]
    assert sum(before[k]["caught"] for k in "ABC") / sum(before[k]["of"] for k in "ABC") < 0.30
    ids = [row["id"] for row in TUNING["contradicting"] + HELD["contradicting"]]
    assert len(ids) == len(set(ids))
    assert set(H58_LISTED) <= set(ids)


@pytest.mark.parametrize("pair_id", H58_LISTED)
def test_each_miss_listed_in_h58_is_caught(pair_id):
    row = next(r for r in TUNING["contradicting"] if r["id"] == pair_id)
    assert caught(row), pair_id


def test_tuned_on_recall_and_the_pairs_still_missed():
    missed = {row["id"] for row in TUNING["contradicting"] if not caught(row)}
    assert missed <= TUNING_MISSED, sorted(missed - TUNING_MISSED)
    assert 1 - len(missed) / len(TUNING["contradicting"]) >= 0.85          # 86 of 99 when measured


def test_recall_on_the_never_tuned_batch_is_what_was_measured_and_is_low():
    """Batch D: 11 of 37 (29.7%) caught; the unmodified detector caught 9. Domain wording that no entry names is mostly missed."""
    gone = [row["id"] for row in HELD["contradicting"] if not caught(row)]
    recall = 1 - len(gone) / len(HELD["contradicting"])
    assert recall >= 0.27, (recall, gone)
    assert recall < 0.5            # if this ever fails, the corpus is no longer a fair held-out set: write a new one


def test_false_positives_on_every_consistent_pair_stay_at_most_one_percent():
    sets = {"old": OLD["consistent"], "h49-sealed": H49["sealed1"]["consistent"], "h49-fresh": H49["fresh"]["consistent"],
            "h58-tuning": TUNING["consistent"], "h58-held": HELD["consistent"]}
    flagged_ids = {name: {row["id"] for row in rows if flagged(row)} for name, rows in sets.items()}
    total = sum(len(rows) for rows in sets.values())
    count = sum(len(ids) for ids in flagged_ids.values())
    assert total >= 960
    assert flagged_ids["old"] == set() and len(OLD["consistent"]) == 408        # the 408 negatives of H40: still zero
    assert flagged_ids["h58-tuning"] == set()
    assert flagged_ids["h58-held"] <= HELD_FLAGGED
    assert count / total <= 0.01, (count, total, flagged_ids)


# ---------------------------------------------------------------- guards for the rules added in H58
def reasons(a_title, a_summary, b_title, b_summary):
    return contradiction.contradiction_reasons(make({"title": b_title, "summary": b_summary}), make({"title": a_title, "summary": a_summary}, True))


@pytest.mark.parametrize("a,b", [
    (("Never store passwords in plaintext", "Passwords are hashed."), ("Store passwords hashed with argon2", "Argon2id with a per-user salt.")),
    (("Secrets are stored in Vault", "Fetched at start."), ("Secrets are never logged", "Log scrubbing masks secrets.")),
    (("Public API endpoints are rate limited", "100 requests a minute."), ("Private API endpoints use mutual TLS", "Certificates per service.")),
    (("Never persist card numbers", "Tokenise them."), ("Store the card token and last four digits", "Only the token is kept.")),
])
def test_the_new_storage_and_exposure_rules_do_not_flag_compatible_decisions(a, b):
    assert not reasons(*a, *b) and not reasons(*b, *a), (a, b)


def test_a_ban_on_storing_a_sensitive_item_is_not_lifted_by_a_storing_decision():
    found = reasons("Card numbers are never persisted", "PANs go to the tokenizer.",
                    "Store card numbers encrypted in the orders table", "PANs are kept AES-encrypted.")
    assert any("never to store" in reason for reason in found), found


# ---------------------------------------------------------------- a near-duplicate of an ACCEPTED decision is a repeat
def accepted_and_twin():
    accepted = make({"title": "Orders data lives in Postgres", "summary": "The orders service stores its data in Postgres."}, True)
    twin = make({"title": "Orders data is stored in PostgreSQL", "summary": "The orders service keeps its data in PostgreSQL."})
    return accepted, twin


def test_review_says_repeats_for_a_near_duplicate_of_an_accepted_decision():
    accepted, twin = accepted_and_twin()
    found = candidates.heuristic_checker([twin], [accepted, twin], set())
    assert len(found) == 1 and found[0].code == candidates.CONFLICT_CODE
    assert f"repeats accepted '{accepted.title}'" in found[0].message and "may conflict" not in found[0].message
    assert "do not record it twice" in found[0].message and "supersede" in found[0].message


def test_review_still_says_may_conflict_for_a_contradiction():
    accepted = make({"title": "Retry failed calls with exponential backoff", "summary": "Delays grow with jitter."}, True)
    new = make({"title": "Retry failed calls immediately", "summary": "A fixed zero delay is used."})
    found = candidates.heuristic_checker([new], [accepted, new], set())
    assert found and "may conflict with accepted" in found[0].message and "repeats accepted" not in found[0].message


def test_the_propose_hint_calls_an_accepted_near_duplicate_a_repeat():
    accepted, twin = accepted_and_twin()
    report = overlap.find_overlaps([accepted, twin], twin.scope.paths, twin.title, exclude_id=twin.id, new=twin, limit=overlap.MAX_OVERLAPS)
    lines = overlap.to_lines(report)
    assert any("REPEAT of an accepted decision" in line and accepted.short_id in line for line in lines), lines
    data = overlap.to_json(report)
    assert [row["id"] for row in data["repeats_accepted"]] == [accepted.id]
    assert "comment on it or amend it" in data["repeats_accepted"][0]["advice"]


def test_an_accepted_twin_with_a_different_path_and_the_same_title_is_a_repeat_line():
    accepted = make({"title": "Use PostgreSQL for orders", "summary": "S", "paths": ["src/db"]}, True)
    new = make({"title": "Use PostgreSQL for orders", "summary": "S", "paths": ["src/db"]})
    report = overlap.find_overlaps([accepted], new.scope.paths, new.title, new=new, limit=overlap.MAX_OVERLAPS)
    lines = overlap.to_lines(report)
    assert any(line.startswith(f"Repeats accepted decision {accepted.short_id}") and "same title" in line for line in lines), lines
    assert [row["id"] for row in overlap.to_json(report)["repeats_accepted"]] == [accepted.id]


def test_a_proposed_near_duplicate_is_still_only_a_duplicate_hint():
    proposed = make({"title": "Use PostgreSQL for orders", "summary": "S"})
    new = make({"title": "Use PostgreSQL for orders", "summary": "S"})
    report = overlap.find_overlaps([proposed], new.scope.paths, new.title, new=new, limit=overlap.MAX_OVERLAPS)
    lines = overlap.to_lines(report)
    assert any("Looks like a duplicate" in line for line in lines) and not any(line.startswith("Repeats accepted") for line in lines)
    assert overlap.to_json(report)["repeats_accepted"] == []


# ---------------------------------------------------------------- the fold gates (speed) never change the result
def test_skipping_folds_whose_literal_words_are_absent_changes_nothing():
    texts = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("title", "summary") and isinstance(value, str):
                    texts.append(value.lower())
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    for data in (OLD, H49, TUNING, HELD):
        walk(data)
    ungated = tuple(None for _ in contradiction._PHRASES)
    assert len(texts) > 5000 and sum(gate is not None for gate in contradiction._PHRASE_GATES) > 200
    for text in texts:
        assert contradiction._fold(text, contradiction._PHRASES, contradiction._PHRASE_GATES) == \
            contradiction._fold(text, contradiction._PHRASES, ungated), text

"""H29: recall and false positives of the candidate checker on a labelled corpus, plus the specific round-4 repros.

tests/fixtures/contradiction_corpus.json holds, written by one author (the same one who wrote the lexicon, so these
numbers are OPTIMISTIC; real-world recall is lower):
  * ``contradicting``: 75 pairs (an accepted decision, optionally with rejected alternatives, and a new proposal that
    disagrees, some on sibling paths). ``split`` is "dev" (used while building the detector) or "held" (written at
    the same time but never used to tune it, apart from one bug fix noted in CHANGELOG).
  * ``consistent``: 300 pairs of decisions that may sit side by side at the SAME path (worst case): same-topic
    compatible decisions, deliberate hard negatives (negation words, different quantities for similar nouns) and
    unrelated pairs. Both directions are checked.
Everything goes through the real ``candidates.heuristic_checker``.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, Scope, candidates, contradiction
from decigraph.schema import Alternative

CORPUS = json.loads((Path(__file__).parent / "fixtures" / "contradiction_corpus.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

# Pairs a word-level detector cannot see; they stay in the corpus so the recall number is not flattering.
EXPECTED_MISSES = {"docstrings", "pii-logging"}
# H40: pairs of the h40-* batches that are still missed (they need meaning: "only", "instead", unlisted tools, qualifiers).
H40_EXPECTED_MISSES = {"t-code-owner", "t-oncall", "t-pii", "t-sentry", "u-ab-test", "u-dep-vendor", "u-deploy-friday",
                       "u-log-sample", "u-model-registry", "u-pg-pool", "u-queue-order", "u-release", "u-sql-views",
                       "u-storage-encrypt", "v-api-auth-hdr", "v-cache-write", "v-ci-cache", "v-db-txn", "v-doc-adr", "v-icons",
                       "v-lock-wait", "v-ml-eval", "v-queue-dlq", "v-secrets-scan", "v-test-flaky"}


def make(item, accepted=False, alternatives=()):
    extra = {"decided_by": "human:asha", "decided_at": T0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], status="accepted" if accepted else "proposed",
                    scope=Scope(paths=item.get("paths", ["src"])), created_at=T0 + timedelta(hours=0 if accepted else 1),
                    alternatives=[a if isinstance(a, Alternative) else
                                  Alternative(name=a["name"], rejected_reason=a.get("rejected_reason", ""))
                                  for a in alternatives], **extra)


def check(accepted, new):
    return candidates.heuristic_checker([new], [accepted, new], set())


def caught(row):
    return bool(check(make(row["accepted"], True, row["accepted"]["alternatives"]), make(row["new"])))


def recall(split):
    rows = [row for row in CORPUS["contradicting"] if row["split"] == split]
    missed = sorted(row["id"] for row in rows if not caught(row))
    return 1 - len(missed) / len(rows), missed, len(rows)


def false_positives(kinds=None):
    rows = [row for row in CORPUS["consistent"] if kinds is None or row["kind"] in kinds]
    flagged = []
    for row in rows:
        a, b = row["a"], row["b"]
        if check(make(a, True), make(b)) or check(make(b, True), make(a)):
            flagged.append((row["id"], a["title"], b["title"]))
    return flagged, len(rows)


def test_corpus_has_the_promised_size():
    held = [row for row in CORPUS["contradicting"] if row["split"] == "held"]
    dev = [row for row in CORPUS["contradicting"] if row["split"] == "dev"]
    assert len(CORPUS["contradicting"]) >= 280 and len(CORPUS["consistent"]) >= 400
    assert len(held) >= 30 and len(dev) >= 30
    assert len({row["id"] for row in CORPUS["contradicting"]}) == len(CORPUS["contradicting"])


def test_recall_on_the_held_out_half_is_at_least_85_percent():
    value, missed, total = recall("held")
    assert value >= 0.85, (value, total, missed)


def test_recall_on_the_dev_half_is_at_least_85_percent():
    value, missed, total = recall("dev")
    assert value >= 0.85, (value, total, missed)


def test_only_the_documented_pairs_are_missed():
    missed = {row["id"] for row in CORPUS["contradicting"] if not caught(row)}
    assert missed <= EXPECTED_MISSES | H40_EXPECTED_MISSES, sorted(missed - EXPECTED_MISSES - H40_EXPECTED_MISSES)


def test_false_positives_on_consistent_pairs_are_at_most_one_percent():
    flagged, total = false_positives()
    assert total >= 400
    assert len(flagged) / total <= 0.01, (len(flagged), total, flagged)


def test_false_positives_on_the_hard_negatives_alone_are_at_most_one_percent():
    flagged, total = false_positives({"hard"})
    assert total >= 30
    assert len(flagged) / total <= 0.01, (len(flagged), total, flagged)


# ------------------------------------------------------------------ the round-4 repros, one by one
def pair(title_a, summary_a, title_b, summary_b, alternatives=(), paths_a=("src",), paths_b=("src",)):
    accepted = make({"title": title_a, "summary": summary_a, "paths": list(paths_a)}, True, alternatives)
    new = make({"title": title_b, "summary": summary_b, "paths": list(paths_b)})
    return check(accepted, new)


@pytest.mark.parametrize("accepted,new", [
    (("Use incremental materialization for staging models", "stg models process only new rows."),
     ("Staging models must not contain business logic", "stg_* models only rename and cast columns, no joins.")),
    (("Orders ingestion DAG runs hourly", "ingest_orders is scheduled every hour."),
     ("Orders DAG skips the 02:00 UTC maintenance window", "ingest_orders does not run between 02:00 and 03:00 UTC.")),
    (("Money stored as integer cents", "Amounts are integers in minor units."),
     ("Money columns have a not-null constraint", "All money columns in marts are NOT NULL.")),
    (("Workers heartbeat every 10 seconds", "Workers send a heartbeat every 10 seconds."),
     ("Leases expire after 30 seconds", "A lease that is not renewed by a heartbeat expires after 30 seconds.")),
    (("Workers heartbeat every 10 seconds", "Workers send a heartbeat every 10 seconds."),
     ("Heartbeat timeout is 30 seconds", "A worker silent for 30 seconds is dead.")),
    (("Cache TTL is 5 minutes for product pages", "Dynamic pages are cached briefly."),
     ("Cache TTL is 1 hour for static assets", "Images and scripts change rarely.")),
    (("Retry with exponential backoff and jitter", "Failed provider calls are retried with growing delays."),
     ("Never retry non-idempotent requests", "POST calls without an idempotency key are not repeated.")),
])
def test_round4_false_positives_are_gone(accepted, new):
    assert pair(*accepted, *new) == [] and pair(*new, *accepted) == []


@pytest.mark.parametrize("accepted,new", [
    (("Retry with exponential backoff and jitter", "Failed provider calls are retried with growing delays."),
     ("Retry failed calls immediately", "Agents retry right away with a fixed zero delay.")),
    (("Retry with exponential backoff and jitter", "Failed provider calls are retried with growing delays."),
     ("Fail fast, never retry", "Provider errors surface to the caller; no second attempts.")),
    (("Use PostgreSQL for the lease store", "Leases are rows in PostgreSQL."),
     ("Keep leases in process memory", "Leases never touch a database; held in RAM.")),
    (("Retrain churn model weekly", "The train_churn DAG runs once a week."),
     ("Retrain churn model daily", "train_churn runs every day to retrain the churn model.")),
    (("Retrain churn model daily at 02:00", "A cron job retrains the model each night."),
     ("Retrain churn model every Sunday", "Weekly retraining on the Sunday batch.")),
    (("Money stored as integer cents", "Amounts are integers in minor units."),
     ("Money in marts is DECIMAL(18,2)", "Use fixed precision decimals for money.")),
    (("Use incremental materialization for staging models", "stg models only process new rows."),
     ("Full refresh staging models nightly", "stg models are rebuilt from scratch each night.")),
    (("Use SWR for data fetching", "Components read server state through SWR hooks."),
     ("Fetch data with the native fetch API in useEffect", "Components call fetch directly and keep the result in local state.")),
    (("Validate API input with zod", "All route bodies are parsed with zod schemas."),
     ("Write custom validation functions for request bodies", "Handlers check fields with hand-written if statements.")),
    (("Feature store is Parquet on S3", "Features are Parquet files in S3."),
     ("Write features to Delta tables on GCS", "Feature tables are Delta Lake on Google Cloud Storage.")),
    (("Use XGBoost for churn model", "Gradient boosted trees on tabular features."),
     ("Switch churn model to deep neural network", "Train the churn classifier with a PyTorch neural network.")),
    (("Use gRPC for the control plane", "Operators steer the swarm through gRPC services."),
     ("Use REST endpoints for the control plane", "Operators call a REST API to steer the swarm.")),
])
def test_round4_misses_are_caught(accepted, new):
    assert pair(*accepted, *new), (accepted, new)


# ------------------------------------------------------------------ rejected alternatives (H29 part 1)
def test_proposing_a_recorded_rejected_alternative_is_a_candidate_with_a_clear_message():
    found = pair("Use XGBoost for the fraud model", "Gradient boosted trees score each transaction.",
                 "Train the fraud scorer as a neural net", "A small feed-forward network scores transactions.",
                 alternatives=[Alternative(name="neural net", rejected_reason="overfits on our volume")])
    assert len(found) == 1 and found[0].code == candidates.CONFLICT_CODE
    assert ("it proposes 'neural net', which accepted 'Use XGBoost for the fraud model' recorded as a rejected "
            "alternative (overfits on our volume)") in found[0].message


def test_alternative_matching_uses_title_and_summary_not_negated_mentions():
    alternatives = [Alternative(name="Redis", rejected_reason="operational cost")]
    base = ("Feature store is Parquet on S3", "Features are Parquet files in S3.")
    for title, summary in [("Keep features in Parquet, not Redis", "Nothing is cached in Redis."),
                           ("Use Parquet instead of Redis for features", "Redis is not needed."),
                           ("Add a partition column to features", "Partitioned by day.")]:
        assert not [f for f in pair(*base, title, summary, alternatives=alternatives)
                    if "rejected alternative" in f.message], title
    found = pair(*base, "Serve features from the Redis online store", "Reads come from a Redis cluster.",
                 alternatives=alternatives)
    assert found and "rejected alternative" in found[0].message


def test_a_rationale_that_mentions_the_alternative_does_not_count():
    accepted = make({"title": "Use PostgreSQL for orders", "summary": "Relational rows.", "paths": ["src"]}, True,
                    [Alternative(name="MongoDB")])
    new = Decision(title="Add an index on order dates", summary="Speeds up reports.",
                   rationale="Unlike MongoDB, PostgreSQL can use partial indexes.", scope=Scope(paths=["src"]))
    assert [r for r in contradiction.contradiction_reasons(new, accepted) if "rejected alternative" in r] == []


def test_a_generic_alternative_name_is_ignored():
    found = pair("Use PostgreSQL for orders", "Relational rows.", "Validate orders by hand", "Manual checks in handlers.",
                 alternatives=[Alternative(name="manual")])
    assert not [f for f in found if "rejected alternative" in f.message]


# ------------------------------------------------------------------ different paths (H29 part 3)
def test_sibling_paths_with_a_strong_shared_title_phrase_are_a_warning_not_triage():
    accepted = make({"title": "Use gRPC for the control plane", "summary": "Operators use gRPC services.",
                     "paths": ["swarm/api"]}, True)
    new = make({"title": "Use REST endpoints for the control plane", "summary": "Operators call a REST API.",
                "paths": ["swarm/ops"]})
    found = check(accepted, new)
    assert [f.code for f in found] == [candidates.CROSS_PATH_CODE]
    assert found[0].level == "warning" and "scopes do not overlap" in found[0].message
    assert "swarm/api" in found[0].message and "swarm/ops" in found[0].message


def test_cross_path_needs_two_strong_shared_words_and_a_real_signal():
    accepted = make({"title": "Use PostgreSQL for the billing ledger", "summary": "Rows.", "paths": ["svc/billing"]}, True)
    for title, summary in [("Use MongoDB for the shipping labels", "Documents."),          # one shared word: ledger/none
                           ("Use PostgreSQL for the billing ledger replicas", "Rows."),      # same choice: no signal
                           ("Use MongoDB for billing", "Documents.")]:                        # one shared word
        assert check(accepted, make({"title": title, "summary": summary, "paths": ["svc/other"]})) == [], title
    assert check(accepted, make({"title": "Use MongoDB for the billing ledger", "summary": "Documents.",
                                 "paths": ["svc/other"]}))


def test_cross_path_scales_with_many_accepted_decisions():
    import time
    many = [make({"title": f"Use library{i} for feature{i % 97} handling", "summary": "S", "paths": [f"svc/p{i}"]}, True)
            for i in range(3000)]
    new = make({"title": "Use library5 for feature5 handling", "summary": "S", "paths": ["other"]})
    start = time.perf_counter()
    candidates.heuristic_checker([new], many + [new], set())
    assert time.perf_counter() - start < 5


def test_a_linked_pair_is_not_reported_across_paths():
    accepted = make({"title": "Use gRPC for the control plane", "summary": "gRPC.", "paths": ["swarm/api"]}, True)
    new = make({"title": "Use REST endpoints for the control plane", "summary": "REST.", "paths": ["swarm/ops"]})
    assert candidates.heuristic_checker([new], [accepted, new], {frozenset((accepted.id, new.id))}) == []


# ------------------------------------------------------------------ the new vocabulary stays out of unrelated text
@pytest.mark.parametrize("first,second", [
    ("Run unit tests on every commit", "Run end-to-end tests nightly"),
    ("Orders DAG retries failed tasks twice", "Orders DAG runs hourly"),
    ("Reports render money as decimal dollars", "Money stored as integer cents"),
    ("Display times in the user's time zone", "Store timestamps in UTC"),
    ("Use fetch inside SWR fetchers", "Use SWR for data fetching"),
])
def test_coexisting_statements_are_not_conflicts(first, second):
    a = Decision(title=first, summary="S")
    b = Decision(title=second, summary="S")
    assert contradiction.contradiction_reasons(a, b) == [] and contradiction.contradiction_reasons(b, a) == []

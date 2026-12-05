"""H49 (round 6): contradiction recall misses, false positives, and the propose-time hint list.

tests/fixtures/contradiction_h49_sealed.json holds two batches written by ONE author who also read the detector (so the
numbers are optimistic; real-world recall and false-positive rates are worse):

* ``sealed1`` was measured against the UNMODIFIED detector before any change (113 of 141 caught, 19 of 330 consistent pairs
  flagged); the detector was then tuned on it, so it is a tuned-on batch now.
* ``fresh`` was written after the tuning and measured once; nothing was changed to improve it (57 of 64 caught; 4 of 130
  consistent pairs flagged; the unmodified detector caught 50 of 64). The assertions on it are exactly what was measured.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from decigraph import Decision, Scope, candidates, contradiction, overlap
from decigraph.cli import main
from decigraph.service.policy import DecisionPolicy

FIXTURES = Path(__file__).parent / "fixtures"
H49 = json.loads((FIXTURES / "contradiction_h49_sealed.json").read_text(encoding="utf-8"))
OLD = json.loads((FIXTURES / "contradiction_corpus.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

# The only pairs of each batch that stay unflagged / flagged; anything new must be explained, not added silently.
SEALED1_MISSED = {"alias-pg-billing"}                       # three shared words only: below the duplicate threshold
SEALED1_FLAGGED = {"sc-cache-two", "hn-nums-2"}              # TTL next to explicit invalidation; "Avatar uploads" vs "Video uploads"
FRESH_MISSED = {"b-codec-backups", "b-deploy-canary", "b-test-net", "b-ledger", "b-fe-data", "b-sib-1", "b-session"}
FRESH_FLAGGED = {"c-same13", "c-same19", "c-same50", "c-same54"}


def make(item, accepted=False):
    extra = {"decided_by": "human:asha", "decided_at": T0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], status="accepted" if accepted else "proposed",
                    scope=Scope(paths=item.get("paths", ["src"])), created_at=T0 + timedelta(hours=0 if accepted else 1), **extra)


def check(accepted, new):
    return candidates.heuristic_checker([new], [accepted, new], set())


def caught(row):
    return bool(check(make(row["accepted"], True), make(row["new"])))


def flagged(row):
    a, b = row["a"], row["b"]
    return bool(check(make(a, True), make(b)) or check(make(b, True), make(a)))


def missed(batch):
    return {row["id"] for row in batch["contradicting"] if not caught(row)}


def flagged_ids(batch):
    return {row["id"] for row in batch["consistent"] if flagged(row)}


def test_the_batches_have_the_promised_size_and_record_the_unmodified_measurement():
    sealed, fresh = H49["sealed1"], H49["fresh"]
    assert len(sealed["contradicting"]) >= 120 and len(sealed["consistent"]) >= 300
    assert len(fresh["contradicting"]) >= 60 and len(fresh["consistent"]) >= 120
    ids = [row["id"] for row in sealed["contradicting"] + fresh["contradicting"]]
    assert len(ids) == len(set(ids))
    before = H49["measured_before_any_change"]["sealed1"]
    assert (before["caught"], before["of"]) == (113, 141) and (before["flagged_consistent"], before["of_consistent"]) == (19, 330)
    assert before["caught"] / before["of"] < 0.85            # the unmodified detector, which is what this unit started from


def test_recall_on_the_fresh_batch_written_after_the_tuning_is_what_was_measured():
    batch = H49["fresh"]
    gone = missed(batch)
    recall = 1 - len(gone) / len(batch["contradicting"])
    assert gone <= FRESH_MISSED, sorted(gone - FRESH_MISSED)
    assert recall >= 0.89, (recall, sorted(gone))            # 57 of 64 when measured; the unmodified detector: 50 of 64 (78.1%)
    assert recall >= 0.70


def test_the_tuned_on_batch_is_caught_except_the_documented_pair():
    gone = missed(H49["sealed1"])
    assert gone <= SEALED1_MISSED, sorted(gone - SEALED1_MISSED)


def test_false_positives_on_all_consistent_pairs_are_at_most_one_percent():
    old = [row for row in OLD["consistent"]]
    old_flagged = {row["id"] for row in old if flagged(row)}
    sealed_flagged, fresh_flagged = flagged_ids(H49["sealed1"]), flagged_ids(H49["fresh"])
    total = len(old) + len(H49["sealed1"]["consistent"]) + len(H49["fresh"]["consistent"])
    count = len(old_flagged) + len(sealed_flagged) + len(fresh_flagged)
    assert total >= 700
    assert old_flagged == set()
    assert sealed_flagged <= SEALED1_FLAGGED, sorted(sealed_flagged - SEALED1_FLAGGED)
    assert fresh_flagged <= FRESH_FLAGGED, sorted(fresh_flagged - FRESH_FLAGGED)
    assert count / total <= 0.01, (count, total)


def test_the_fresh_batch_alone_has_a_false_positive_rate_that_is_not_hidden_by_the_pooling():
    """On pairs nobody tuned on, 4 of 130 (3.1%) were flagged: expect a few percent of consistent same-path pairs in the wild."""
    assert len(flagged_ids(H49["fresh"])) / len(H49["fresh"]["consistent"]) <= 0.04


# ------------------------------------------------------------------ the round-6 misses, one by one
def pair(accepted_title, accepted_summary, new_title, new_summary, accepted_paths=("src",), new_paths=("src",)):
    return check(make({"title": accepted_title, "summary": accepted_summary, "paths": list(accepted_paths)}, True),
                 make({"title": new_title, "summary": new_summary, "paths": list(new_paths)}))


MISSES = [
    ("clock time", ("Nightly backup runs at 03:30 UTC", "The backup job starts at 03:30 UTC."),
     ("Run the nightly backup at 02:00 UTC", "The backup job starts at 02:00 UTC.")),
    ("cron", ("Billing export cron is '0 4 * * *'", "Invoice export runs from cron 0 4 * * *."),
     ("Billing export cron is '0 2 * * *'", "Invoice export runs from cron 0 2 * * *.")),
    ("hourly vs 30 min", ("Inventory sync runs hourly", "Stock is pulled once an hour."),
     ("Inventory sync runs every 30 minutes", "Stock is pulled every 30 minutes.")),
    ("retention", ("Audit logs are retained for 3 years", "Kept three years."), ("Audit logs are retained for 7 years", "Kept seven years.")),
    ("delivery", ("Payment events are delivered exactly-once", "Exactly-once to the ledger."),
     ("Payment events are delivered at-least-once", "At-least-once; the ledger deduplicates.")),
    ("codec", ("Kafka topics use zstd compression", "zstd."), ("Kafka topics use snappy compression", "snappy.")),
    ("codec gzip", ("Exports are compressed with gzip", "gz files."), ("Exports are compressed with zstd", "zst files.")),
    ("store swap", ("Session state lives in DynamoDB", "DynamoDB table."), ("Session state lives in Redis", "Redis keys.")),
    ("sqlite", ("Integration tests use SQLite", "In-file."), ("Integration tests use Postgres", "A container.")),
    ("schema policy", ("Event schemas must be backward-compatible", "Only optional fields may be added."),
     ("Event schemas can change without restrictions", "Producers change them freely.")),
    ("validation gate", ("Marts build regardless of validation results", "Checks report but do not stop marts from building."),
     ("Great Expectations failures block mart builds", "A failing suite stops the marts.")),
    ("jwt vs opaque", ("Authenticate clients with JWT access tokens", "Signed JWTs."),
     ("Use opaque session IDs stored server-side", "The server looks the session up.")),
    ("blue-green vs rolling", ("Production deploys are blue-green", "Two stacks."), ("Production deploys are rolling updates", "Pods are replaced in place.")),
    ("offline vs staging", ("Tests run offline using recorded fixtures", "No network call."),
     ("Integration tests call the staging network", "Tests run against live staging APIs.")),
    ("docs repo vs wiki", ("Documentation lives in the repo next to the code", "Markdown in docs/."),
     ("Documentation lives in the company wiki", "Maintained in Confluence.")),
    ("worm vs editable", ("The audit log is append-only (WORM)", "Never changed."),
     ("Audit entries are editable by administrators", "Admins can edit entries.")),
    ("single vs double entry", ("The ledger uses single-entry bookkeeping", "One signed row."),
     ("The ledger uses double-entry bookkeeping", "Balanced debit and credit.")),
    ("auto vs maker-checker", ("Payments under $10,000 are auto-approved", "No human review."),
     ("All payments require maker-checker approval", "A second person approves.")),
    ("router", ("Routing uses React Router", "Client routes."), ("Routing uses Wouter", "Client routes.")),
    ("mobx", ("Client state is managed with Redux Toolkit", "Slices."), ("Client state is managed with MobX", "Observables.")),
    ("vanilla-extract", ("Component styling uses styled-components", "CSS-in-JS."), ("Component styling uses vanilla-extract", "Typed styles.")),
    ("sass bem", ("Use Tailwind for styling", "Utility classes."), ("Styles are written in Sass with BEM naming", "Sass files.")),
    ("tanstack only", ("Server state is fetched with TanStack Query only", "No other data layer."),
     ("API data is stored in Redux", "Fetched API data is kept in Redux slices.")),
    ("utility-first", ("Use Tailwind CSS utility classes", "Utilities."), ("Avoid utility-first CSS", "Write semantic styles.")),
    ("token lifetime", ("Access tokens expire after 24 hours", "24 hours."), ("Access tokens expire after 15 minutes", "15 minutes.")),
    ("eu residency", ("Customer data stays in EU regions", "EU only."), ("Customer data is stored in us-east-1", "us-east-1.")),
    ("rest vs grpc sibling", ("Internal service APIs are REST over JSON", "REST."), ("Internal service APIs use gRPC", "gRPC."),
     ("services/orders",), ("services/payments",)),
    ("alias postgres", ("Orders data lives in Postgres", "The orders service stores its data in Postgres."),
     ("Orders data is stored in PostgreSQL", "The orders service keeps its data in PostgreSQL.")),
    ("alias k8s", ("Run services on k8s", "Deployed to k8s clusters."), ("Services run on Kubernetes", "Deployed to Kubernetes clusters.")),
    ("alias es", ("Search is served from ES", "An ES cluster serves product search."), ("Search runs on Elasticsearch", "An Elasticsearch cluster serves product search.")),
]


@pytest.mark.parametrize("row", MISSES, ids=[row[0] for row in MISSES])
def test_round_6_miss_is_caught(row):
    name, accepted, new, *paths = row
    accepted_paths, new_paths = paths if paths else (("src",), ("src",))
    assert pair(*accepted, *new, accepted_paths, new_paths), name


NOT_FLAGGED = [
    ("retry webhooks 3 vs refunds 5", ("Retry failed webhooks 3 times", "Deliveries are retried three times."),
     ("Retry failed refunds 5 times", "Refund submissions are retried five times.")),
    ("css variables mention tailwind", ("Component styling uses CSS Modules", "Scoped module files."),
     ("Design tokens exported as CSS variables", "Tokens become custom properties; the Tailwind config reads them too.")),
    ("tailwind in passing", ("Styling uses Sass with BEM", "Sass partials."),
     ("Design tokens are exported as CSS variables", "A build step writes :root variables; Tailwind can reference them in passing.")),
    ("dagster experiments", ("Pipelines are orchestrated with Airflow", "DAGs."),
     ("Pipeline failures page the data on-call", "Alerts from Dagster experiments are ignored; production alerts page.")),
    ("spark in notebooks", ("Transformations are written in dbt", "SQL models."),
     ("Notebook outputs are not committed", "Notebooks that use Spark for exploration are cleared before commit.")),
    ("numbered adr titles", ("ADR-012: Logging format", "Status: accepted. Services log structured JSON."),
     ("ADR-013: Branch naming", "Status: accepted. Branches are type/ticket.")),
    ("numbered decision titles", ("Decision 14: Date format", "Context: dates. Decision: use ISO 8601."),
     ("Decision 15: Dependency updates", "Context: drift. Decision: bump weekly.")),
    ("numbered standards", ("Standard 12 - Error handling", "Return typed errors."), ("Standard 13 - Naming", "Use snake_case.")),
    ("access vs refresh token lifetime", ("Access tokens expire after 24 hours", "Lifetime is 24 hours."),
     ("Refresh tokens expire after 30 days", "Lifetime is 30 days.")),
    ("tiers", ("Metrics are retained for 15 days", "Full resolution."), ("Downsampled metrics are retained for 13 months", "Rollups.")),
    ("frontend vs backend runner", ("Frontend tests use Vitest", "Vitest."), ("Backend tests use pytest", "pytest.")),
    ("build artifacts are not residency data", ("Store customer data in the EU", "EU."), ("Store build artifacts in us-east-1", "us-east-1.")),
    ("staff vs customer mfa", ("Staff accounts require MFA", "Required."), ("Customer accounts offer optional MFA", "Customers opt in.")),
    ("non-idempotent vs idempotent retries", ("Do not retry non-idempotent requests", "POSTs are not retried."),
     ("Retry idempotent GET requests up to 3 times", "GETs are retried three times.")),
    ("another subject, same template", ("Orders data lives in Postgres", "The orders service stores its data in Postgres."),
     ("Billing data lives in PostgreSQL", "The billing service stores its data in PostgreSQL.")),
    ("a code is not a rival choice", ("Money is stored as integer cents", "Minor units."),
     ("Currency is stored as an ISO 4217 code", "A currency column holds the code.")),
    ("reporting vs orders ORM", ("Do not use ORMs in the reporting service", "Hand written SQL."),
     ("Use SQLAlchemy in the orders service", "Orders use SQLAlchemy.")),
]


@pytest.mark.parametrize("row", NOT_FLAGGED, ids=[row[0] for row in NOT_FLAGGED])
def test_round_6_false_positive_is_not_flagged(row):
    name, accepted, new = row
    assert not pair(*accepted, *new), name
    assert not pair(*new, *accepted), name


def test_weakened_signals_still_catch_the_real_thing():
    # the guards above must not swallow the genuine case next to each false positive
    assert pair("Retry failed jobs 3 times", "Three retries.", "Retry failed jobs 10 times", "Ten retries.")
    assert pair("Use Tailwind for styling", "Utilities.", "Use CSS Modules for styling", "Scoped files.")
    assert pair("Production log level is info", "Info.", "Production log level is debug", "Debug.")
    assert pair("Access tokens expire after 24 hours", "24 h.", "Access tokens expire after 15 minutes", "15 min.")


# ------------------------------------------------------------------ mechanisms
def test_aliases_fold_to_one_canonical_token():
    for alias, canonical in (("pg", "postgresql"), ("postgres", "postgresql"), ("k8s", "kubernetes"), ("js", "javascript"),
                             ("ts", "typescript"), ("mongo", "mongodb"), ("es", "elasticsearch")):
        assert contradiction._tokens(f"We use {alias} here") == ["we", "use", canonical, "here"], alias
        assert contradiction.canonical_word(alias) == canonical


def test_clock_times_and_cron_expressions_are_compared_as_values():
    quantities = contradiction._quantities("Backups run at 03:30 UTC. Another one at 4am. Cron 0 4 * * *.")
    clocks = sorted(value for kind, value, *_ in quantities if kind == "clock")
    assert clocks == [210.0, 240.0, 240.0]
    window = [value for kind, value, *_ in contradiction._quantities("Maintenance between 02:00 and 04:00") if kind == "clock"]
    assert window == [120.0 * 2000 + 240.0]
    assert any(kind == "cron" for kind, *_ in contradiction._quantities("Rebuild with '0 3 1 * *' monthly"))
    assert not any(kind in ("clock", "cron") for kind, *_ in contradiction._quantities("Numbers 1 2 3 4 5 are not a schedule"))


def test_numbered_titles_are_stripped_before_comparing():
    for title in ("Decision 14: Date format", "Standard 12 - Date format", "Policy 3.1: Date format", "Runbook 7. Date format"):
        assert contradiction.strip_title_prefix(title) == "Date format", title
    assert contradiction.strip_title_prefix("Rule 4") == "Rule 4"                 # nothing else would be left
    assert contradiction.strip_title_prefix("Retry failed jobs 3 times") == "Retry failed jobs 3 times"


def test_near_duplicate_titles_fold_technology_spellings():
    existing = Decision(title="Use Postgres for orders storage", summary="S", status="accepted", decided_by="human:a", decided_at=T0,
                        scope=Scope(paths=["src"]))
    found = overlap.find_overlaps([existing], ["docs"], "Use PostgreSQL for orders storage")
    assert [d.kind for d in found.duplicates] == ["near"] and found.duplicates[0].similarity == 1.0
    assert overlap.near_tokens("Pg for k8s") == ("postgresql", "for", "kubernetes")


# ------------------------------------------------------------------ cross-path: same title, other technology, sibling folders
def test_a_title_that_differs_only_in_its_technology_is_found_across_sibling_paths():
    accepted = make({"title": "Public API for partners uses REST", "summary": "REST.", "paths": ["apps/partners"]}, True)
    new = make({"title": "Public API for partners uses GraphQL", "summary": "GraphQL.", "paths": ["apps/partner-portal"]})
    found = candidates.heuristic_checker([new], [accepted, new], set())
    # H57: the folder names share "partner" and the title says so too, so the scopes cannot tell them apart: a candidate_conflict
    # (triage_required under required_triage), no longer only the cross-path warning. Unrelated folder names stay a warning.
    assert [f.code for f in found] == [candidates.CONFLICT_CODE]
    other = make({"title": "Public API for partners uses GraphQL", "summary": "GraphQL.", "paths": ["apps/vendors"]})
    assert [f.code for f in candidates.heuristic_checker([other], [accepted, other], set())] == [candidates.CROSS_PATH_CODE]


# ------------------------------------------------------------------ the propose-time hint list
def decision(title, summary, paths, status="proposed", offset=0):
    extra = {"decided_by": "human:a", "decided_at": T0} if status == "accepted" else {}
    return Decision(title=title, summary=summary, status=status, scope=Scope(paths=paths),
                    created_at=T0 + timedelta(hours=offset), **extra)


def test_an_accepted_contradiction_comes_before_proposed_ones_and_is_never_pushed_out_by_the_cap():
    accepted = decision("Orders data lives in Postgres", "The orders service stores its data in Postgres.", ["src"], "accepted")
    proposed = [decision(f"Orders data is held in PostgreSQL variant {i}", "The orders service keeps its data in PostgreSQL.",
                         ["src/db"], offset=i + 1) for i in range(12)]
    new = decision("Orders data is stored in PostgreSQL", "The orders service keeps its data in PostgreSQL.", ["src/db/models.py"], offset=50)
    report = overlap.find_overlaps([accepted, *proposed, new], new.scope.paths, new.title, exclude_id=new.id, new=new, limit=overlap.MAX_OVERLAPS)
    assert report.overlaps[0].decision.id == accepted.id and report.overlaps[0].reasons
    lines = overlap.to_lines(report)
    assert lines[0] == "Accepted decisions this proposal may contradict or repeat:"
    assert "accepted" in lines[1] and accepted.short_id in lines[1] and "<-" in lines[1]
    assert overlap.to_json(report)["accepted_conflicts"][0]["id"] == accepted.id


def test_an_accepted_near_duplicate_in_another_scope_is_listed_first_with_its_reason():
    accepted = decision("Orders data lives in Postgres", "The orders service stores its data in Postgres.", ["src/db"], "accepted")
    twin = decision("Orders data is stored in PostgreSQL", "The orders service keeps its data in PostgreSQL.", ["services/orders"], offset=5)
    other = decision("Use Redis for sessions", "Sessions are in Redis.", ["src/db"], "accepted")
    report = overlap.find_overlaps([accepted, other, twin], twin.scope.paths, twin.title, exclude_id=twin.id, new=twin,
                                   limit=overlap.MAX_OVERLAPS)
    assert [found.decision.id for found in report.elsewhere] == [accepted.id]
    lines = overlap.to_lines(report)
    assert lines[0].startswith("Accepted decisions this proposal may contradict or repeat")
    assert accepted.short_id in lines[1] and "near-duplicate" in lines[1] and "[another scope]" in lines[1]
    assert overlap.to_json(report)["accepted_conflicts"][0]["reasons"]


def test_without_a_proposal_the_topic_neighbours_are_only_candidates_to_read():
    accepted = decision("Orders data lives in Postgres", "x", ["src/db"], "accepted")
    found = overlap.find_overlaps([accepted], ["services/orders"], "Orders data is stored in PostgreSQL", exclude_id="other")
    assert [(d.decision.id, d.kind) for d in found.duplicates] == [(accepted.id, "topic")]
    assert not overlap.find_overlaps([accepted], ["services/orders"], "Orders data is stored in PostgreSQL", exclude_id="other",
                                     topics=False).duplicates


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == 0, captured.err or captured.out
        return captured.out
    return run


def test_cli_propose_shows_the_accepted_near_duplicate_of_another_scope_first(cli):
    cli("init")
    data = json.loads(cli("propose", "--title", "Orders data lives in Postgres", "--summary", "The orders service stores its data in Postgres.",
                          "--path", "src/db", "--json"))
    first = data["decisions"][0]["short_id"]
    cli("accept", first)
    cli("propose", "--title", "Orders data is stored in PostgreSQL", "--summary", "The orders service keeps its data in PostgreSQL.",
        "--path", "src/db")
    out = cli("propose", "--title", "Orders data is stored in PostgreSQL", "--summary", "The orders service keeps its data in PostgreSQL.",
              "--path", "services/orders")
    lines = out.splitlines()
    assert lines[0] == "Proposed."
    assert lines[2] == "Accepted decisions this proposal may contradict or repeat:"
    assert first in lines[3] and "[another scope]" in lines[3]
    as_json = json.loads(cli("propose", "--title", "Orders data is stored in PostgreSQL", "--summary",
                             "The orders service keeps its data in PostgreSQL.", "--path", "services/billing", "--json"))
    assert as_json["accepted_conflicts"][0]["short_id"] == first


# ------------------------------------------------------------------ speed
def test_the_candidate_search_over_2000_decisions_stays_fast_with_the_new_signals():
    import time
    pool = [Decision(title=f"Use library{i} for feature{i % 97} handling", summary="S", status="accepted", decided_by="human:a",
                     decided_at=T0, created_at=T0, updated_at=T0, scope=Scope(paths=[f"src/area{i % 40}/mod{i}"])) for i in range(2000)]
    new = [Decision(title=f"Use other{n} for feature{n} handling", summary="Instead of library5.", scope=Scope(paths=["src"])) for n in range(3)]
    after = SimpleNamespace(decisions={d.id: d for d in [*pool, *new]}, edges={})
    before = SimpleNamespace(decisions={d.id: d for d in pool}, edges={})
    started = time.perf_counter()
    found = candidates.review_findings(DecisionPolicy(), before, after)
    assert time.perf_counter() - started < 3.5 and found

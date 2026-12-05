"""AD1 (round 8): contradiction recall on natural domain wording, measured on a held-out set written first.

Two fixtures:

* ``contradiction_h65_tuning.json``: the reproductions named in the review finding (anyhow vs thiserror, SCD Type 1 'overwrites', 'do not
  retry', SwiftUI vs UIKit, 'skip encryption for backups', opt-in vs default-on ...) rebuilt in natural wording, plus variants of the same
  classes. 45 contradicting and 28 consistent pairs. The unmodified detector caught 21 of the 45 (46.7%). All of it is tuned-on.
* ``contradiction_h65_heldout.json``: 46 contradicting and 40 consistent pairs, written BEFORE any lexicon or rule change, in the same
  classes but with technologies and subjects nobody tuned on. The unmodified detector caught 32 of the 46 (69.6%) and flagged 1 of the 40
  consistent pairs. It was measured once more after the work and never used to decide what to add.

The honest reading is in the numbers at the bottom of this file's assertions: the lexicon covers the classes it names; real-world recall is
lower, which is why accepting a decision also lists the accepted decisions that cover the same scope (see test_accept_listing.py).
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decigraph import Decision, Scope, candidates, contradiction
from decigraph.schema import Alternative

FIXTURES = Path(__file__).parent / "fixtures"
TUNING = json.loads((FIXTURES / "contradiction_h65_tuning.json").read_text(encoding="utf-8"))
HELD = json.loads((FIXTURES / "contradiction_h65_heldout.json").read_text(encoding="utf-8"))
OLD = json.loads((FIXTURES / "contradiction_corpus.json").read_text(encoding="utf-8"))
H49 = json.loads((FIXTURES / "contradiction_h49_sealed.json").read_text(encoding="utf-8"))
H58T = json.loads((FIXTURES / "contradiction_h58_tuning.json").read_text(encoding="utf-8"))
H58H = json.loads((FIXTURES / "contradiction_h58_heldout.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

TUNING_STILL_MISSED: set[str] = set()      # filled in from the measurement after the work
HELD_BEFORE = 32                           # caught by the unmodified detector, of 46
HELD_FLAGGED_BEFORE = {"c-35"}             # consistent pairs the unmodified detector already flagged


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


def test_the_fixtures_have_the_promised_size():
    assert len(TUNING["contradicting"]) == 45 and len(TUNING["consistent"]) == 28
    assert len(HELD["contradicting"]) == 46 and len(HELD["consistent"]) == 40
    ids = [r["id"] for r in TUNING["contradicting"] + HELD["contradicting"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("row", [r for r in TUNING["contradicting"] if r["id"].startswith("r")], ids=lambda r: r["id"])
def test_each_reproduction_named_in_the_finding_is_caught(row):
    assert caught(row), row["id"]


def test_tuned_on_recall():
    missed = {r["id"] for r in TUNING["contradicting"] if not caught(r)}
    assert missed <= TUNING_STILL_MISSED, sorted(missed - TUNING_STILL_MISSED)
    assert 1 - len(missed) / len(TUNING["contradicting"]) >= 0.95


def test_held_out_recall_never_regresses_and_is_what_was_measured():
    gone = [r["id"] for r in HELD["contradicting"] if not caught(r)]
    assert len(HELD["contradicting"]) - len(gone) >= HELD_BEFORE, gone      # the unmodified detector caught 32


def test_held_out_numbers_are_the_ones_reported():
    """Measured once after the work, never used to choose what to add: 35 of 46 (76.1%) against 32 of 46 (69.6%) for the unmodified detector. The H79 rules (semantic.py) raised it to 38 of 46; the floor stays at the round-8 figure."""
    gone = [r["id"] for r in HELD["contradicting"] if not caught(r)]
    assert 46 - len(gone) >= 35, gone
    assert set(gone) <= {"x-vue", "n-mfa", "n-plain", "n-log", "n-validate", "n-snap", "o-news", "o-telemetry", "o-feature", "m-incr", "m-retain"}     # H79 caught n-mfa, n-log and n-validate


def test_false_positives_on_every_consistent_pair_stay_below_one_percent():
    sets = {"old": OLD["consistent"], "h49-sealed": H49["sealed1"]["consistent"], "h49-fresh": H49["fresh"]["consistent"],
            "h58-tuning": H58T["consistent"], "h58-held": H58H["consistent"], "h65-tuning": TUNING["consistent"], "h65-held": HELD["consistent"]}
    flagged_ids = {name: sorted(r["id"] for r in rows if flagged(r)) for name, rows in sets.items()}
    total = sum(len(rows) for rows in sets.values())
    count = sum(len(ids) for ids in flagged_ids.values())
    assert total >= 1000
    assert flagged_ids["old"] == [] and flagged_ids["h65-tuning"] == []
    assert set(flagged_ids["h65-held"]) <= HELD_FLAGGED_BEFORE            # the one pair the unmodified detector flagged too
    assert count / total < 0.01, (count, total, flagged_ids)


# ---------------------------------------------------------------- the stated reason names the words that conflict
def reasons(a_title, a_summary, b_title, b_summary):
    return contradiction.contradiction_reasons(make({"title": b_title, "summary": b_summary}), make({"title": a_title, "summary": a_summary}, True))


def test_a_noun_called_blocks_is_not_a_synchronous_choice():
    """The reviewer's repro: `unsafe` against `tokio` was reported as 'asynchronous vs synchronous' because "unsafe blocks" read as blocking."""
    assert not any("synchronous" in r for r in reasons("Unsafe blocks are allowed in the transport layer", "Needed for zero-copy buffers.",
                                                      "Adopt tokio for the transport layer", "Async runtime for all network code."))
    assert not any("synchronous" in r for r in reasons("Code blocks in the docs use fenced syntax", "Markdown fences.",
                                                      "Documentation examples run async", "Async examples."))


def test_an_opposite_choice_reason_names_the_words_on_each_side():
    found = reasons("Handlers are synchronous", "Blocking calls are fine.", "Handlers are asynchronous", "Use async def everywhere.")
    assert any("asynchronous vs synchronous" in r and "'async" in r and "vs '" in r for r in found), found
    assert any("blocking" in r for r in found), found


@pytest.mark.parametrize("old,new", [
    (("Library crates define errors with thiserror", "Typed enums."), ("Use anyhow for error handling in library crates", "One error type.")),
    (("Logging uses env_logger", "RUST_LOG."), ("Logging uses tracing", "Spans.")),
    (("The iOS app uses SwiftUI", "Declarative."), ("Build iOS screens with UIKit", "Storyboards.")),
    (("Failed jobs are retried automatically", "Five attempts."), ("Do not retry failed jobs", "Report the failure.")),
    (("Retry failed calls three times", "Backoff."), ("Retries are set to zero for the payments client", "Fail fast.")),
    (("Always roll back a failed deploy", "Revert."), ("Never rollback a failed deploy", "Fix forward only.")),
    (("Backups are encrypted with a managed key", "SSE."), ("Skip encryption for backups", "Plain archives.")),
    (("Login requires a password and a second factor", "TOTP."), ("Login is password only", "No second factor.")),
    (("Data is encrypted with AES-256", "GCM."), ("Encrypt data with 3DES", "Partner compatibility.")),
    (("Traffic is encrypted in transit and at rest", "TLS and disk."), ("Encrypt in transit only", "At-rest encryption is dropped.")),
    (("Cookie analytics are opt-in", "A banner asks first."), ("Cookie analytics are on by default", "Visitors can switch them off.")),
    (("Settings are stored locally on the device", "No server copy."), ("Settings are stored on the server", "A profile per user.")),
    (("Users can create unlimited projects", "No cap."), ("Users are limited to 3 projects", "Three per user.")),
    (("Customer dimension keeps history as SCD Type 2", "New row per change."), ("Customer dimension overwrites the old value", "In place.")),
])
def test_the_classes_named_in_the_finding_are_caught_both_ways(old, new):
    assert reasons(*old, *new) and reasons(*new, *old), (old, new)


@pytest.mark.parametrize("old,new", [
    (("Library crates define errors with thiserror", "Typed enums."), ("Binaries use anyhow in main", "Context chains.")),
    (("The renderer targets DX12 on Windows", "Path."), ("The renderer targets Metal on macOS", "Path.")),
    (("Staging models are views", "Cheap."), ("Marts are tables", "Fast.")),
    (("Customer dimension keeps history as SCD Type 2", "Rows."), ("The orders fact table is append only", "History is rows.")),
    (("Drafts are stored on the device", "Local."), ("Published documents are stored on the server", "Source of truth.")),
    (("Free plan: 5 workspaces", "Per account."), ("Team plan: 50 workspaces", "Per account.")),
    (("Retry failed calls three times", "Backoff."), ("Retries add random jitter", "Full jitter.")),
])
def test_compatible_decisions_in_the_same_classes_are_not_flagged(old, new):
    assert not reasons(*old, *new) and not reasons(*new, *old), (old, new)

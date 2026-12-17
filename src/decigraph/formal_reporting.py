"""Advisory formal diagnostics for already captured review/viewer records.

Never changes governance findings, graph edges, or approval authority.
"""
from __future__ import annotations

from decigraph.formal_repository import snapshot_from_decisions
from decigraph.formal_worker import run_isolated


def _enabled(records):
    return any(d.status == "accepted" and d.formalization is not None for d in records)


def _unavailable(reason, source):
    return {"status": "UNKNOWN", "coverage": "incomplete", "reason": reason,
            "authoritative": False, "source": source}


def review_formal(before, after, findings, *, shallow=False):
    old, new = list(before.decisions.values()), list(after.decisions.values())
    if not (_enabled(old) or _enabled(new)):
        return None
    source = "captured_review_records"
    if shallow or before.unreadable or after.unreadable or before.conflicted or after.conflicted:
        return _unavailable("incomplete history or unreadable records", source)
    if any(f.level == "error" for f in findings):
        return _unavailable("existing governance or integrity errors prevent formal comparison", source)
    try:
        base, proposed = snapshot_from_decisions(old), snapshot_from_decisions(new)
        result = run_isolated("simulate", base.model_dump_json(),
                              proposed_json=proposed.model_dump_json())
    except (ValueError, OSError) as exc:
        return _unavailable(str(exc)[:500], source)
    return {**result, "source": source, "authoritative": False}


def graph_formal(records, *, integrity_errors=False):
    records = list(records)
    if not _enabled(records):
        return None
    source = "captured_worktree_records"
    if integrity_errors:
        return _unavailable("graph or journal integrity problems", source)
    try:
        snapshot = snapshot_from_decisions(records)
        result = run_isolated("verify", snapshot.model_dump_json())
    except (ValueError, OSError) as exc:
        return _unavailable(str(exc)[:500], source)
    return {**result, "source": source, "authoritative": False}


def markdown_lines(report, *, row_cap=50):
    # Only fixed labels, validated identifiers and enum-like solver statuses
    # go into Markdown. Arbitrary source statements remain in structured JSON.
    lines = ["### Formal verification (advisory)", "",
             "Formal checks do not grant approval or change the review verdict.", ""]
    if "base" not in report:
        return lines + ["Formal comparison unavailable (UNKNOWN). Inspect JSON for details.", ""]
    for name, label in (("base", "Base"), ("proposed", "Proposed")):
        item = report[name]
        lines.append(f"- {label}: {item['status']} (coverage: {item['coverage']})")
    lines += ["", "Conflict enumeration: " + ("complete" if report["comparison_complete"] else
               "incomplete; absence of a listed conflict is not proof of consistency."), ""]
    for key, label in (("new_conflicts", "New"), ("existing_conflicts", "Existing"),
                       ("resolved_conflicts", "Resolved")):
        cores = report[key]
        lines.append(f"- {label} minimal conflict sets: {len(cores)}")
        for core in cores[:row_cap]:
            identifiers = ", ".join(core["constraint_ids"])
            lines.append("  - " + identifiers)
        if len(cores) > row_cap:
            lines.append("  - Additional sets available in JSON.")
    return lines + [""]

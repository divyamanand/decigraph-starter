"""Exports: MADR files, a JSON graph, and a self-contained HTML graph viewer."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

from decigraph import serialize
from decigraph.graph.merge import MergeAnalyzer
from decigraph.graph.impact import analyze_impact
from decigraph.graph.relationships import relationship_spec
from decigraph.graph.validation import ValidationIssue
from decigraph.schema import Decision
from decigraph.service.results import RelatedDecision
from decigraph.service.service import DecisionService

_SLUG = re.compile(r"[^a-z0-9]+")
_DATA_SLOT = "/*__DECIGRAPH_DATA__*/null"


def graph_payload(service: DecisionService, *, impact_id: str | None = None) -> dict[str, Any]:
    """Everything a viewer needs: decisions, links, people, history and open problems."""
    # Capture records, history and trust diagnostics under the cooperating writers' lock.
    with service._lock:
        decisions, edges = service._load()
        events = service.journal.list_all()
        report = service._validate_snapshot(decisions, edges, check_files=True)
        identifiers = {decision.id for decision in decisions}
        bad = service.journal.mismatched({identifier: digest for identifier, digest in service.decisions.read_hashes.items()
                                          if identifier in identifiers})
        report.issues.extend(ValidationIssue(
            "journal_mismatch", "warning",
            f"decision {identifier[:12]} does not match its journal: run `decigraph verify`; do not rely on its text until it is checked",
            (identifier,)) for identifier in sorted(bad))
    by_decision: dict[str, list] = {decision.id: [] for decision in decisions}
    for event in events:
        for identifier in event.decision_ids:
            if identifier in by_decision:
                by_decision[identifier].append(event)
    # Overlapping scope is normal (several decisions govern one file); only real conflicts are shown.
    findings = [item for item in MergeAnalyzer().analyze(decisions, edges, overlaps=False).findings
                if item.code == "accepted_decisions_conflict"]
    names = service.known_names(events)
    nodes = []
    for decision in sorted(decisions, key=lambda item: item.created_at):
        node = serialize.full(decision)
        node["needs_human_confirmation"] = serialize.brief(decision)["needs_human_confirmation"]
        node["people"] = [serialize.participant(person) for person in service.people(by_decision[decision.id], names)]
        node["history"] = [serialize.event(event) for event in by_decision[decision.id]]
        nodes.append(node)
    impact = None
    if impact_id is not None:
        subject = service._require(decisions, impact_id)
        impact = analyze_impact(decisions, edges, subject.id).to_json()
    from decigraph.formal_reporting import graph_formal
    formal = graph_formal(decisions, integrity_errors=bool(bad or report.errors))
    return {
        **({"formal": formal} if formal is not None else {}),
        **({"impact": impact} if impact is not None else {}),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repository": service.repository_root.name,
        "nodes": nodes,
        "edges": [{"id": edge.edge_id, "source": edge.source_id, "target": edge.target_id,
                   "relation": edge.relation.value,
                   "directed": relationship_spec(edge.relation).directionality == "directed",
                   "note": edge.note, "created_by": edge.created_by}
                  for edge in edges],
        "issues": [serialize.issue(item) for item in [*report.issues, *findings]],
    }


def to_html(service: DecisionService, payload: dict[str, Any] | None = None) -> str:
    """One HTML file with the graph data embedded; opens in any browser, no server."""
    template = resources.files("decigraph").joinpath("assets/graph.html").read_text(encoding="utf-8")
    # Decision text is untrusted: no character that could end or confuse the script element may appear raw.
    data = json.dumps(payload or graph_payload(service), ensure_ascii=False)
    for char in ("<", ">", "&", chr(0x2028), chr(0x2029)):
        data = data.replace(char, "\\" + "u%04x" % ord(char))
    return template.replace(_DATA_SLOT, data)


def slug(title: str) -> str:
    return _SLUG.sub("-", title.lower()).strip("-")[:60] or "decision"


def _decision_makers(decision: Decision) -> list[str]:
    makers = [signoff.name or signoff.by.partition(":")[2] for signoff in decision.approvals]
    signed = {signoff.by for signoff in decision.approvals}
    if decision.decided_by and decision.decided_by not in signed:
        makers.append(decision.decided_by.partition(":")[2] or decision.decided_by)
    return list(dict.fromkeys(makers))


def to_madr(decision: Decision, related: list[RelatedDecision] = (), consulted: list[str] = ()) -> str:
    """One decision in MADR 4.0 layout."""
    makers = _decision_makers(decision)
    when = (decision.decided_at or decision.created_at).date().isoformat()
    lines = ["---", f'status: "{decision.status}"', f"date: {when}"]
    if makers:
        lines.append("decision-makers: [" + ", ".join(json.dumps(person) for person in makers) + "]")
    if consulted:
        lines.append("consulted: [" + ", ".join(json.dumps(person) for person in consulted) + "]")
    lines += ["---", "", f"# {decision.title}", "", "## Context and Problem Statement", "",
              decision.context or decision.summary, "", "## Considered Options", "", f"* {decision.title}"]
    lines += [f"* {option.name}" for option in decision.alternatives]
    reason = decision.rationale or decision.summary
    lines += ["", "## Decision Outcome", "", f'Chosen option: "{decision.title}", because {reason}']
    if decision.consequences:
        lines += ["", "### Consequences", ""] + [f"* {consequence}" for consequence in decision.consequences]
    if decision.alternatives:
        lines += ["", "## Pros and Cons of the Options"]
        for option in decision.alternatives:
            lines += ["", f"### {option.name}", ""]
            if option.description:
                lines += [option.description, ""]
            if option.rejected_reason:
                lines.append(f"* Bad, because {option.rejected_reason}")
    lines += ["", "## More Information", "", f"* DeciGraph ID: {decision.id} (revision {decision.revision})"]
    if decision.scope.paths:
        lines.append("* Applies to: " + ", ".join(decision.scope.paths))
    for item in related:
        lines.append(f"* {item.label.replace('_', ' ').capitalize()}: {item.decision.title} ({item.decision.id})")
    return "\n".join(lines).rstrip() + "\n"


def export_madr(service: DecisionService, out_dir: str | Path) -> list[Path]:
    """Write every decision as NNNN-title.md, numbered in the order they were created."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    decisions, _ = service._load()
    written = []
    for number, decision in enumerate(sorted(decisions, key=lambda item: (item.created_at, item.id)), start=1):
        consulted = [person.name or person.id for person in service.participants(decision.id)
                     if "commenter" in person.roles]
        path = out / f"{number:04d}-{slug(decision.title)}.md"
        path.write_text(to_madr(decision, service.related(decision.id), consulted), encoding="utf-8", newline="\n")
        written.append(path)
    return written

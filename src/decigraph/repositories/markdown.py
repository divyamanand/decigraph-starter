"""Markdown + YAML-frontmatter codec for Decision records."""

from __future__ import annotations

from decigraph.repositories.errors import SchemaTooNew
from decigraph.schema import SCHEMA_VERSION, Decision, is_newer_schema

import json

import yaml


_FRONTMATTER = "---"
# libyaml when installed (about ten times faster, same results for safe documents), else pure Python.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def render_markdown(decision: Decision) -> str:
    """Render a decision record. YAML frontmatter is the canonical data source."""
    frontmatter = yaml.safe_dump(
        decision.to_frontmatter(),
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=100,
    ).rstrip()

    lines = [
        _FRONTMATTER,
        frontmatter,
        _FRONTMATTER,
        "",
        f"# {decision.title}",
        "",
        f"**Status:** `{decision.status}`  ",
        f"**Decision ID:** `{decision.id}`  ",
        f"**Revision:** `{decision.revision}`",
        "",
        "## Summary",
        "",
        decision.summary,
        "",
        "## Context",
        "",
        decision.context or "_No context recorded._",
        "",
        "## Rationale",
        "",
        decision.rationale or "_No rationale recorded._",
        "",
        "## Alternatives considered",
        "",
    ]
    if decision.alternatives:
        for alternative in decision.alternatives:
            lines.extend([f"### {alternative.name}", "", alternative.description or "_No description._"])
            if alternative.rejected_reason:
                lines.extend(["", f"**Why not selected:** {alternative.rejected_reason}"])
            lines.append("")
    else:
        lines.extend(["_No alternatives recorded._", ""])

    lines.extend(["## Consequences", ""])
    if decision.consequences:
        lines.extend(f"- {consequence}" for consequence in decision.consequences)
    else:
        lines.append("_No consequences recorded._")
    if decision.formalization is not None:
        formal = decision.formalization.canonical_content()
        lines.extend(["", "## Formal assertions (approval-bound)", "",
                      f"Declared coverage: {formal[\"coverage\"]}", "", "```json",
                      json.dumps(formal, ensure_ascii=True, indent=2, sort_keys=True), "```"])
    lines.extend(["", "## Scope", ""])
    lines.append(f"- Components: {', '.join(decision.scope.components) or '—'}")
    lines.append(f"- Paths: {', '.join(decision.scope.paths) or '—'}")
    lines.append(f"- Tags: {', '.join(decision.scope.tags) or '—'}")
    lines.extend(["", "## People", ""])
    lines.append(f"- Proposed by: {decision.proposed_by or '—'}")
    for signoff in decision.approvals:
        lines.append(f"- Approved by: {signoff.name or signoff.by} on {signoff.at.date().isoformat()}")
    if decision.decided_by:
        lines.append(f"- Decided by: {decision.decided_by}")
    if decision.approval is not None and decision.approval.mode == "agent":
        lines.append(f"- Confirmed by: {decision.approval.confirmed_by or 'not yet confirmed by a person'}")
    if decision.review_by is not None:
        lines.append(f"- Review by: {decision.review_by.isoformat()}")
    lines.extend(["", "---", "_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._", ""])
    return "\n".join(lines)


def parse_markdown(content: str) -> Decision:
    """Parse the canonical YAML frontmatter; rendered Markdown is informational."""
    # Git may check files out with Windows line endings (core.autocrlf).
    content = content.replace("\r\n", "\n")
    if not content.startswith(f"{_FRONTMATTER}\n"):
        raise ValueError("missing YAML frontmatter opening delimiter")
    _, remainder = content.split("\n", 1)
    if f"\n{_FRONTMATTER}\n" not in remainder:
        raise ValueError("missing YAML frontmatter closing delimiter")
    yaml_text, _body = remainder.split(f"\n{_FRONTMATTER}\n", 1)
    payload = yaml.load(yaml_text, Loader=_YAML_LOADER)
    if not isinstance(payload, dict):
        raise ValueError("YAML frontmatter must contain a mapping")
    if is_newer_schema(payload.get("schema_version")):
        raise SchemaTooNew(
            f"this record uses decision schema {payload['schema_version']}, but this decigraph only understands "
            f"up to {SCHEMA_VERSION}. Upgrade decigraph (pip install --upgrade decigraph) before reading or "
            "changing this repository; nothing was written.")
    return Decision.model_validate(payload)

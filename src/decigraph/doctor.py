"""`decigraph doctor`: an informational look at how much of the gate is switched on. Never fails."""
from __future__ import annotations

import json
import re
from importlib import metadata
from pathlib import Path

from decigraph import __version__, codeowners, gitio

RECOMMENDED_CODEOWNERS = "/.decisions/ @your-org/decision-owners"
RECOMMENDED_GITHUB_OWNERS = "/.github/ @your-org/decision-owners"
CODEOWNERS_ADVICE = (
    "Recommended: require review from people you trust for decision records and for the workflow that checks "
    "them. Add these lines to .github/CODEOWNERS (text only; DeciGraph does not write the file):\n"
    f"  {RECOMMENDED_CODEOWNERS}\n"
    f"  {RECOMMENDED_GITHUB_OWNERS}\n"
    "then turn on branch protection with 'Require review from Code Owners' and require the DeciGraph check."
)


def _editable() -> bool:
    try:
        text = metadata.distribution("decigraph-core").read_text("direct_url.json")
        return bool(text and json.loads(text).get("dir_info", {}).get("editable"))
    except (metadata.PackageNotFoundError, ValueError):
        return False


_PINNED = re.compile(r"^(?:[0-9a-f]{40}|v?\d+\.\d+\.\d+)$")
_USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.M)


def _workflow_warnings(root: Path, owners: codeowners.CodeOwners) -> list[str]:
    """Gaps around the gate itself: who may edit .github/, and whether the workflow is bounded and pinned."""
    warnings = []
    covered = owners.status == "present" and bool(owners.owners_for(".github/")) \
        and bool(owners.owners_for(".github/workflows/x.yml"))
    if not covered:
        warnings.append(
            "CODEOWNERS does not cover .github/ (and so the workflow that runs the check): a pull request can edit "
            "the workflow to disable the gate. Add '/.github/ @your-org/decision-owners' to CODEOWNERS and require "
            "review from Code Owners in branch protection.")
    workflows = root / ".github" / "workflows"
    files = sorted(workflows.glob("*.y*ml")) if workflows.is_dir() else []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "decigraph" not in text.lower():
            continue
        name = f".github/workflows/{path.name}"
        if "timeout-minutes" not in text:
            warnings.append(f"{name}: no timeout-minutes on the job; add one (for example 10) so a hung run cannot stall merges.")
        if "concurrency" not in text:
            warnings.append(f"{name}: no concurrency group; add one with cancel-in-progress so stale runs do not queue up.")
        loose = [ref for ref in _USES.findall(text) if "@" in ref and not ref.startswith("./")
                 and not _PINNED.match(ref.rsplit("@", 1)[1])]
        if loose:
            warnings.append(f"{name}: actions not pinned to an exact release or commit SHA: {', '.join(sorted(set(loose)))}. "
                            "A moving tag can change what runs your gate.")
    return warnings


def inspect(root: Path, verify_approvals: bool, policy=None) -> dict:
    owners = codeowners.load(root)
    covered = owners.status == "present" and bool(owners.owners_for(codeowners.DECISIONS_DIR))
    try:
        shallow = gitio.run(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    except gitio.GitError:
        shallow = None
    return {
        "codeowners": "present" if covered else "absent",
        "codeowners_source": owners.source,
        "verify_approvals": verify_approvals,
        "recommended_fail_on": "tamper",
        "shallow_clone": shallow,
        "version": __version__,
        "editable_install": _editable(),
        "warnings": _workflow_warnings(Path(root), owners) + (policy.config_warnings() if policy is not None else []),
    }


def to_text(data: dict) -> str:
    lines = [
        f"CODEOWNERS covers .decisions/: {data['codeowners']}"
        + (f" ({data['codeowners_source']})" if data["codeowners_source"] and data["codeowners"] == "present" else ""),
        f"verify_approvals in .decisions/config.yaml: {str(data['verify_approvals']).lower()}"
        + ("" if data["verify_approvals"] else "  (approvals are not checked against GitHub)"),
        "Recommended fail-on for the Action: tamper (errors plus tampering warnings; the Action default)",
        "This clone is shallow: " + {True: "yes (review needs full history; the Action fetches it)",
                             False: "no", None: "unknown"}[data["shallow_clone"]],
        f"DeciGraph version: {data['version']}" + (" (editable install: runs from a source checkout)"
                                                    if data["editable_install"] else ""),
    ]
    if data["warnings"]:
        lines += ["", "Warnings:"] + [f"  - {warning}" for warning in data["warnings"]]
    if data["codeowners"] == "absent":
        lines += ["", CODEOWNERS_ADVICE]
    return "\n".join(lines)

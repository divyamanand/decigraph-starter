"""`decigraph doctor`: an informational look at how much of the gate is switched on. Never fails."""
from __future__ import annotations

import json
from importlib import metadata
from pathlib import Path

from decigraph import __version__, codeowners, gitio

RECOMMENDED_CODEOWNERS = "/.decisions/ @your-org/decision-owners"
CODEOWNERS_ADVICE = (
    "Recommended: require review from people you trust for decision records. Add this line to "
    ".github/CODEOWNERS (text only; DeciGraph does not write the file):\n"
    f"  {RECOMMENDED_CODEOWNERS}\n"
    "then turn on branch protection with 'Require review from Code Owners' and require the DeciGraph check."
)


def _editable() -> bool:
    try:
        text = metadata.distribution("decigraph-core").read_text("direct_url.json")
        return bool(text and json.loads(text).get("dir_info", {}).get("editable"))
    except (metadata.PackageNotFoundError, ValueError):
        return False


def inspect(root: Path, verify_approvals: bool) -> dict:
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
    if data["codeowners"] == "absent":
        lines += ["", CODEOWNERS_ADVICE]
    return "\n".join(lines)

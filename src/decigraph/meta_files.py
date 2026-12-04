"""``.decisions/.gitignore`` and ``.decisions/.gitattributes``: the two files that decide what Git stores and merges.

``decigraph init`` (and ``doctor --fix``) write exactly the content below. Anything else is a silent surface (H44):
an ignore rule such as ``journal/*.json`` makes new journal events vanish from the pull request, and a changed
attributes file switches off or redirects the merge driver. Review therefore flags any change to either file that
does not leave it with the canonical rules (``decision_meta_file_changed``), and verify/doctor flag ignore rules that
would hide a record file.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

IGNORE_TEXT = "graph/index/\n.lock\n*.tmp\n"
# Records are compared byte for byte across machines; keep Git from rewriting their line endings.
ATTRIBUTES_BASE = "* text eol=lf\n"
MERGE_LINES = ("decisions/dec_*.md merge=decigraph", "graph/edges/edge_*.json merge=decigraph")
ATTRIBUTES_TEXT = ATTRIBUTES_BASE + "\n".join(MERGE_LINES) + "\n"

CANONICAL = {".gitignore": IGNORE_TEXT, ".gitattributes": ATTRIBUTES_TEXT}


def _rules(text: str) -> frozenset[str]:
    return frozenset(line.strip() for line in text.replace("\r\n", "\n").splitlines()
                     if line.strip() and not line.strip().startswith("#"))


def is_canonical(name: str, text: str | None) -> bool:
    """True when the file holds exactly the rules init writes (order, blank lines and comments do not matter)."""
    return text is not None and _rules(text) == _rules(CANONICAL[name])


_PROBES = (("journal", "journal/20260101T000000000000Z_" + "0" * 32 + ".json"),
           ("decisions", "decisions/dec_" + "0" * 32 + ".md"),
           ("edges", "graph/edges/edge_" + "0" * 32 + ".json"))


def hidden_record_kinds(root: str | Path, directory: str = ".decisions") -> list[str]:
    """Which kinds of record file (journal, decisions, edges) Git's ignore rules would hide; [] when none or no Git."""
    root = Path(root)
    if not (root / ".git").exists():
        return []
    hidden = []
    for kind, relative in _PROBES:
        probe = f"{directory.strip('/')}/{relative}"
        try:
            done = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--no-index", probe],
                                  capture_output=True, text=True)
        except OSError:
            return []
        if done.returncode == 0:
            hidden.append(kind)
    return hidden


def hidden_message(kinds: list[str], directory: str = ".decisions") -> str:
    return (f"Git ignore rules would hide {', '.join(kinds)} files under {directory}/: new records would not appear "
            f"in a pull request or be committed. Restore {directory}/.gitignore to what `decigraph init` writes "
            "(graph/index/, .lock, *.tmp).")

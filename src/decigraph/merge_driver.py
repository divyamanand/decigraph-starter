"""``decigraph merge-driver``: a Git merge driver for decision and edge files (H33).

Two branches that make the same link, or record different commits against the same decision, change the same file
and Git reports add/add or content conflicts that nobody can resolve by hand without losing a record. The driver
merges those two cases losslessly and leaves every other conflict to Git:

* edge files with the same id (the id is a digest of source, relation and target): the same relationship, so the
  result keeps the earlier ``created_at``/``created_by`` and joins differing notes;
* decision files whose two versions differ only in ``implementation`` (and its ``revision``/``updated_at``): the
  result is the union of the commits and pull requests, the furthest status and both notes. Lists are sorted so the
  result is the same whichever side is "ours";
* proposed decisions that two branches each approved (H38): the result is the union of the approvals (each is backed
  by its own journal event on its branch). It is accepted when the union reaches the project's required number of
  approvals. A side that removed an approval the base had, an agent accept or any other disagreement is left to Git.

Anything else (a title edited on one branch and accepted on the other, say) is a real disagreement: the driver exits
1 and Git leaves the usual conflict. Installed by ``decigraph init`` and ``decigraph doctor --fix`` (``.gitattributes``
plus ``git config merge.decigraph.driver``). After such a merge the decision file matches no single journal event, so
run ``decigraph repair``: it recognises the driver's result (the driver leaves a local note under
``graph/index/merges/``) and records two ``merge`` journal events, one chained to each branch's event.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from decigraph.graph.models import Edge
from decigraph.graph.repository import serialize_edge
from decigraph.integrity import content_hash
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.schema import Decision

DRIVER_NAME = "decigraph"
DRIVER_COMMAND = "decigraph merge-driver %O %A %B %P"
ATTRIBUTE_LINES = ("decisions/dec_*.md merge=decigraph", "graph/edges/edge_*.json merge=decigraph")
NOTES_DIR = "graph/index/merges"
_STATUS_RANK = {"not_started": 0, "blocked": 1, "in_progress": 2, "implemented": 3}
_VOLATILE = {"implementation", "revision", "updated_at"}
_APPROVAL_FIELDS = {"approvals", "status", "decided_by", "decided_at", "approval"}


def _join_notes(a: str, b: str) -> str:
    a, b = a.strip(), b.strip()
    # Deduplicate complete entries only. "not ready" does not include a
    # separate contribution saying "ready".
    if not b or f"\n\n{b}\n\n" in f"\n\n{a}\n\n":
        return a
    if not a or f"\n\n{a}\n\n" in f"\n\n{b}\n\n":
        return b
    return "\n\n".join(sorted((a, b)))


def merge_edges(ours: str, theirs: str) -> str | None:
    """Same relationship on both sides: keep the earliest creation, join the notes. None when they are not the same edge."""
    try:
        left, right = Edge.model_validate(json.loads(ours)), Edge.model_validate(json.loads(theirs))
    except Exception:
        return None
    if left.edge_id != right.edge_id:
        return None
    first, second = sorted((left, right), key=lambda e: (e.created_at is None, e.created_at and e.created_at.timestamp(),
                                                         e.created_by or ""))
    merged = first.model_copy(update={"note": _join_notes(first.note, second.note)})
    return serialize_edge(merged)


def _union_approvals(left: Decision, right: Decision, base: Decision | None, required: int | None) -> dict | None:
    """The approval-related fields of the merged decision, or None when the two sides disagree about more than approvals."""
    if required is None or any(side.status not in ("proposed", "accepted") for side in (left, right)):
        return None
    for side in (left, right):
        if side.status == "accepted" and (side.approval is None or side.approval.mode != "human"):
            return None                                   # an agent's accept is a different decision: a person chooses
    if base is not None:
        kept = {signoff.by.lower() for signoff in base.approvals}
        for side in (left, right):
            if not kept <= {signoff.by.lower() for signoff in side.approvals}:
                return None                               # one side withdrew an approval: not ours to undo
    by_person: dict[str, object] = {}
    for signoff in sorted((*left.approvals, *right.approvals), key=lambda item: (item.at, item.by)):
        by_person.setdefault(signoff.by.lower(), signoff)
    union = sorted(by_person.values(), key=lambda item: (item.at, item.by))
    accepted_sides = [side for side in (left, right) if side.status == "accepted"]
    threshold = max(required, 2 if base is not None and base.approvals else 1)
    update: dict = {"approvals": [signoff.model_dump(mode="python") for signoff in union]}
    if accepted_sides:
        winner = max(accepted_sides, key=lambda side: (side.decided_at, side.decided_by or ""))
        update.update(status="accepted", decided_by=winner.decided_by, decided_at=winner.decided_at,
                      approval=winner.approval.model_dump(mode="python"))
    elif len(union) >= threshold:
        update.update(status="accepted", decided_by=union[-1].by, decided_at=union[-1].at, approval={"mode": "human"})
    else:
        update.update(status="proposed", decided_by=None, decided_at=None, approval=None)
    return update


def merge_decisions(ours: str, theirs: str, base: str | None = None, required: int | None = None) -> str | None:
    """Union of the implementation records (and of approvals) when nothing else differs; None when the sides really disagree.

    ``base`` is the common ancestor's text and ``required`` the project's required_approvals; approvals are only
    merged when ``required`` is known (the driver reads it from config.yaml).
    """
    try:
        left, right = parse_markdown(ours), parse_markdown(theirs)
    except Exception:
        return None
    if left.id != right.id:
        return None
    approvals_differ = any(getattr(left, name) != getattr(right, name) for name in _APPROVAL_FIELDS)
    ignored = _VOLATILE | _APPROVAL_FIELDS if approvals_differ else _VOLATILE
    if left.model_dump(mode="json", exclude=ignored) != right.model_dump(mode="json", exclude=ignored):
        return None
    extra: dict = {}
    if approvals_differ:
        try:
            parsed_base = parse_markdown(base) if base and base.strip() else None
        except Exception:
            parsed_base = None
        found = _union_approvals(left, right, parsed_base, required)
        if found is None:
            return None
        extra = found
    a, b = left.implementation, right.implementation
    status = max((a.status, b.status), key=lambda value: _STATUS_RANK[getattr(value, "value", value)])
    implementation = {
        "status": status,
        "commits": sorted(set(a.commits) | set(b.commits)),
        "pull_requests": sorted(set(a.pull_requests) | set(b.pull_requests)),
        "notes": _join_notes(a.notes, b.notes),
    }
    payload = left.model_dump(mode="python")
    merged = Decision.model_validate({**payload, **extra, "implementation": implementation,
                                      "updated_at": max(left.updated_at, right.updated_at),
                                      "revision": max(left.revision, right.revision)})
    text = render_markdown(merged)
    for side, original in ((left, ours), (right, theirs)):
        if text == render_markdown(side):                 # one side already holds everything: keep its exact bytes
            return original
    bumped = Decision.model_validate({**merged.model_dump(mode="python"), "revision": max(left.revision, right.revision) + 1})
    return render_markdown(bumped)


def combined_kinds(ours: str, theirs: str) -> list[str]:
    """What a decision merge combined: "approvals" and/or "implementation records" (for the repair message)."""
    try:
        left, right = parse_markdown(ours), parse_markdown(theirs)
    except Exception:
        return []
    kinds = []
    if any(getattr(left, name) != getattr(right, name) for name in _APPROVAL_FIELDS):
        kinds.append("approvals")
    if left.implementation != right.implementation:
        kinds.append("implementation records")
    return kinds


def merge_text(path: str, ours: str, theirs: str, base: str | None = None, required: int | None = None) -> str | None:
    name = path.replace("\\", "/")
    if "/graph/edges/" in "/" + name and name.endswith(".json"):
        return merge_edges(ours, theirs)
    if name.endswith(".md"):
        return merge_decisions(ours, theirs, base, required)
    return None


def conflict_block(ours: str, theirs: str) -> str:
    """Both versions, whole, between git conflict markers (whole-file because the sides may not merge line by line)."""
    left = ours if ours.endswith("\n") or not ours else ours + "\n"
    right = theirs if theirs.endswith("\n") or not theirs else theirs + "\n"
    return f"<<<<<<< ours\n{left}=======\n{right}>>>>>>> theirs\n"


def run(base_file: str, ours_file: str, theirs_file: str, path: str, cwd: Path | None = None) -> int:
    """Git calls this as ``decigraph merge-driver %O %A %B %P``: write the merge into ours_file, exit 0, or exit 1."""
    ours = Path(ours_file).read_text(encoding="utf-8")
    theirs = Path(theirs_file).read_text(encoding="utf-8")
    try:
        base = Path(base_file).read_text(encoding="utf-8")
    except OSError:
        base = None
    is_decision = Path(path).name.startswith("dec_")
    merged = merge_text(path, ours, theirs, base, _required_approvals(path, cwd) if is_decision else None)
    if merged is None:
        # Git keeps whatever the driver left in %A as the conflicted file. Left as it was it would look like a clean
        # "ours" and `git add -A` would silently keep one side, so write both sides between real conflict markers.
        Path(ours_file).write_text(conflict_block(ours, theirs), encoding="utf-8", newline="\n")
        return 1
    Path(ours_file).write_text(merged, encoding="utf-8", newline="\n")
    if merged != ours and merged != theirs and is_decision:
        _leave_note(Path(path), content_hash(merged), [content_hash(ours), content_hash(theirs)], cwd,
                    combined_kinds(ours, theirs))
    return 0


def _required_approvals(path: str, cwd: Path | None) -> int | None:
    from decigraph.service.policy import DecisionPolicy
    try:
        return DecisionPolicy.load(((cwd or Path.cwd()) / path).parent.parent).required_approvals
    except Exception:
        return None


def _leave_note(path: Path, result: str, parents: list[str], cwd: Path | None, combined: list[str] | None = None) -> None:
    """Local (git-ignored) evidence for ``decigraph repair``: which file versions this result was merged from.

    Merging a third branch into a merge nobody has repaired yet extends the earlier note: the parents are the
    versions the journal's events wrote, however many merges produced the file.
    """
    try:
        base_dir = (cwd or Path.cwd()) / path.parent.parent
        (base_dir / NOTES_DIR).mkdir(parents=True, exist_ok=True)
        earlier = read_note(base_dir, path.stem) or {}
        flattened: set[str] = set()
        for parent in parents:
            if earlier.get("result") == parent and earlier.get("parents"):
                flattened.update(earlier["parents"])
            else:
                flattened.add(parent)
        stages = [parent for parent in parents if earlier.get("result") == parent and earlier.get("parents")]
        kinds = sorted({*(combined or ()), *(earlier.get("combined") or ())}) if stages or combined else []
        (base_dir / NOTES_DIR / f"{path.stem}.json").write_text(
            json.dumps({"result": result, "parents": sorted(flattened), "combined": kinds,
                        "earlier": sorted({*stages, *(earlier.get("earlier") or ())} if stages else ())},
                       indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_note(base_dir: Path, decision_id: str) -> dict | None:
    try:
        payload = json.loads((Path(base_dir) / NOTES_DIR / f"{decision_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not note_parent_hashes(payload):
        return None
    combined = payload.get("combined", [])
    if not isinstance(combined, list) or not all(isinstance(kind, str) for kind in combined):
        return None
    return payload


def note_parent_hashes(note: dict) -> list[str]:
    """Untrusted local note candidates, including previously repaired intermediate versions."""
    result = set()
    for key in ("parents", "earlier"):
        values = note.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", v)
                                               for v in values):
            return []
        result.update(values)
    return sorted(result)


def unrepaired_parents(base_dir: Path, decision_hashes: dict[str, str]) -> dict[str, list[str]]:
    """decision id -> file hashes the driver's local note says the current file was merged from (note result == file)."""
    found: dict[str, list[str]] = {}
    notes = Path(base_dir) / NOTES_DIR
    if not notes.is_dir():
        return found
    for decision_id, current in decision_hashes.items():
        note = read_note(base_dir, decision_id)
        if note and note.get("result") == current and note.get("parents"):
            found[decision_id] = note_parent_hashes(note)
    return found


# ------------------------------------------------------------------ installation

def _git_config(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), "config", *args], capture_output=True, text=True)


def attributes_missing(attributes: Path) -> list[str]:
    try:
        have = {line.strip() for line in attributes.read_text(encoding="utf-8").splitlines()}
    except OSError:
        have = set()
    return [line for line in ATTRIBUTE_LINES if line not in have]


def installed(root: Path, directory: str = ".decisions") -> dict:
    configured = _git_config(root, "--get", f"merge.{DRIVER_NAME}.driver")
    return {"attributes": not attributes_missing(Path(root) / directory / ".gitattributes"),
            "git_config": configured.returncode == 0 and "merge-driver" in configured.stdout}


def command_on_path(root: Path) -> dict | None:
    """The program the configured merge driver runs and whether it resolves on PATH (None: no driver configured)."""
    import shlex
    import shutil
    configured = _git_config(root, "--get", f"merge.{DRIVER_NAME}.driver")
    if configured.returncode != 0 or not configured.stdout.strip():
        return None
    try:
        words = shlex.split(configured.stdout.strip())
    except ValueError:
        words = configured.stdout.split()
    program = words[0] if words else ""
    return {"command": configured.stdout.strip(), "program": program, "resolves": bool(program) and shutil.which(program) is not None}


def install(root: Path, directory: str = ".decisions", command: str = DRIVER_COMMAND) -> list[str]:
    """Add the .gitattributes lines and the (local) git config; returns what it changed."""
    root, done = Path(root), []
    attributes = root / directory / ".gitattributes"
    missing = attributes_missing(attributes)
    if missing:
        existing = attributes.read_text(encoding="utf-8") if attributes.exists() else ""
        if existing and not existing.endswith("\n"):
            existing += "\n"
        attributes.parent.mkdir(parents=True, exist_ok=True)
        attributes.write_text(existing + "\n".join(missing) + "\n", encoding="utf-8", newline="\n")
        done.append(f"added merge rules to {directory}/.gitattributes")
    if (root / ".git").exists() and not installed(root, directory)["git_config"]:
        if _git_config(root, f"merge.{DRIVER_NAME}.driver", command).returncode == 0:
            _git_config(root, f"merge.{DRIVER_NAME}.name", "DeciGraph decision and edge merge")
            done.append(f"set git config merge.{DRIVER_NAME}.driver (this clone only; other clones run `decigraph doctor --fix`)")
    return done

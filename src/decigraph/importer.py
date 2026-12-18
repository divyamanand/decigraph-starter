"""Reading import files (``decigraph import``, ``propose --from-json`` with a list) into proposals (H43, H50, H51).

An import never carries a decision's status or approvals over: everything arrives as ``proposed`` and people approve it
in review. Legacy fields (``status: accepted``, ``decided_by``, ``approvals``, author, date, ...) are accepted so that
exports of other tools load unchanged, but they are IGNORED as facts; what they said is kept as one ``legacy:`` line at
the end of the decision's ``context`` for the record. Ids may be readable ("ADR-007"): a real ``dec_`` id is generated
from them (the same input always gives the same id, so re-importing with ``--skip-existing`` is safe), and the readable
id is kept as an ``id:ADR-007`` tag so ``show ADR-7`` finds it again (H50). A legacy status is also kept as a structured
``legacy-status:<value>`` tag, so ``list --tag legacy-status:rejected`` works and bulk accept can skip those (H50).

A folder or file of Markdown ADRs (MADR, Nygard / adr-tools) is read into the same records (H51, ``markdown_item``).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from decigraph.schema import DECISION_ID_PATTERN, Decision

FIELDS_REQUIRED = ("title", "summary")
FIELDS_OPTIONAL = ("id", "context", "rationale", "alternatives", "consequences", "scope", "review_by", "sources",
                   "implementation", "formalization")
VALID_FIELDS = FIELDS_REQUIRED + FIELDS_OPTIONAL
# Accepted but never trusted: recorded in the legacy line, then dropped.
LEGACY_FIELDS = ("status", "approvals", "approval", "decided_by", "decided_at", "proposed_by", "proposed_for",
                 "revision", "author", "date", "created_at", "updated_at", "schema_version", "deciders",
                 "superseded_by")
# Acted on, not ignored: "supersedes": ["ADR-3", ...] becomes a journaled supersedes edge from this decision.
LINK_FIELDS = ("supersedes",)
_LEGACY_LABEL = {"proposed_by": "author", "author": "author", "created_at": "date", "date": "date",
                 "status": "status", "decided_by": "decided_by", "decided_at": "decided_at", "approvals": "approvals",
                 "deciders": "deciders", "superseded_by": "superseded_by", "supersedes": "supersedes"}
# Legacy statuses that mean "this was not (or is no longer) the live decision": bulk accept skips them by default.
DEAD_LEGACY_STATUSES = frozenset({"not-accepted", "rejected", "deprecated", "superseded", "obsolete", "withdrawn", "retired",
                                  "declined", "abandoned", "replaced"})
# H62: legacy statuses that mean "not decided yet": bulk accept skips these too (an unfinished RFC is not a decision).
UNDECIDED_LEGACY_STATUSES = frozenset({"draft", "proposed", "proposal", "pending", "wip", "open", "idea", "under",
                                       "in", "review", "discussion", "under-discussion", "in-review", "in-progress",
                                       "rfc", "wip", "new", "in-discussion", "under-review", "work-in-progress", "on-hold",
                                       "to-be-decided", "needs-review", "needs-discussion"})
# Statuses of more than one word that must stay whole ("Under discussion" is not "under").
_MULTI_WORD_STATUS = re.compile(r"(?:under|in)[ -]+(?:discussion|review|progress)\b|work[ -]+in[ -]+progress\b|on[ -]+hold\b|"
                                r"to[ -]+be[ -]+decided\b|needs?[ -]+(?:review|discussion)\b|not[ -]+accepted\b", re.IGNORECASE)
LEGACY_TAG = "legacy-status:"
ALIAS_TAG = "id:"


def schema_help() -> str:
    """The import JSON schema, for ``decigraph import --help`` and the error messages."""
    return (
        "Input: a JSON file holding a list of objects (or one object), a Markdown ADR (.md), or a folder of such files.\n"
        f"  required: {', '.join(FIELDS_REQUIRED)}\n"
        f"  optional: {', '.join(FIELDS_OPTIONAL)}\n"
        "    id            a dec_<32 hex> id, or any readable id such as \"ADR-007\" (a dec_ id is generated from it)\n"
        "    scope         {\"paths\": [...], \"components\": [...], \"tags\": [...], \"repository\": \"...\"}\n"
        "                  (no paths or components: the existing files/folders the text names are used; the rest are listed)\n"
        "    alternatives  [{\"name\": ..., \"description\": ..., \"rejected_reason\": ...}]\n"
        "    consequences  [\"text\", ...]    sources [{\"kind\": \"document\", \"title\": ..., \"url\": ...}]\n"
        "    review_by     YYYY-MM-DD\n"
        "    supersedes    \"ADR-3\" or [\"ADR-3\", ...]: a journaled supersedes edge from this decision to those\n"
        "                  (looked up in the batch and in the repository; one that cannot be found is a warning)\n"
        f"  accepted but ignored: {', '.join(LEGACY_FIELDS)}\n"
        "    Everything is imported as proposed. What these fields said is kept as a `legacy:` line at the end of\n"
        "    the decision's context (original status, author, date, deciders, approvers), and the legacy status also\n"
        "    as a `legacy-status:<value>` tag. A readable id is kept as an `id:ADR-007` tag (show/approve/accept/link\n"
        "    accept ADR-7, adr-0007 and the like). `decigraph accept --all-ready/--from-import` skip legacy\n"
        "    Rejected/Deprecated/Superseded ADRs and undecided Draft/Proposed ones unless --include-legacy.\n"
        "    Retire them with `decigraph reject --tag legacy-status:rejected` or `decigraph deprecate --tag\n"
        "    legacy-status:deprecated` (also legacy-status:superseded), each with --reason.\n"
        "  Markdown (MADR, Nygard / adr-tools): the first # heading is the title (an `N.` or `ADR-N` prefix is the\n"
        "    number); Status from front matter, a `* Status:` bullet, a `Status:` line or a `## Status` section;\n"
        "    Context, Decision (or Decision Outcome), Consequences, Considered Options sections; Date and Deciders\n"
        "    lines; `Supersedes ADR-n` and `Superseded by ADR-n` lines. Files that are not ADRs (README, templates)\n"
        "    are skipped and listed.")


def readable_to_id(reference: str) -> str:
    return "dec_" + hashlib.sha256(reference.strip().encode("utf-8")).hexdigest()[:32]


# ------------------------------------------------------------------ readable ids (H50)

_READABLE = re.compile(r"^\s*([A-Za-z][A-Za-z]*)[\s_\-:#]*0*(\d+)\s*$")


def readable_key(reference: object) -> tuple[str, int] | None:
    """("ADR", 7) for "ADR-0007", "adr 7", "ADR_7", "Adr-007"; None when the text is not prefix + number."""
    match = _READABLE.match(reference) if isinstance(reference, str) else None
    return (match.group(1).upper(), int(match.group(2))) if match else None


def readable_spellings(key: tuple[str, int]) -> list[str]:
    """Plausible original spellings of a readable id (case, separator, zero padding)."""
    prefix, number = key
    found: list[str] = []
    for word in dict.fromkeys((prefix, prefix.lower(), prefix.capitalize())):
        for separator in ("-", "_", " ", ""):
            for width in range(0, 7):
                found.append(f"{word}{separator}{number:0{width}d}" if width else f"{word}{separator}{number}")
    return list(dict.fromkeys(found))


def alias_candidates(key: tuple[str, int]) -> set[str]:
    """The generated dec_ ids an import could have given to any spelling of this readable id."""
    return {readable_to_id(spelling) for spelling in readable_spellings(key)}


def tag_alias_key(tag: str) -> tuple[str, int] | None:
    return readable_key(tag[len(ALIAS_TAG):]) if tag.startswith(ALIAS_TAG) else None


def alias_of(decision) -> str | None:
    """The readable id an import recorded on a decision (``id:ADR-0007`` tag), or None."""
    for tag in decision.scope.tags:
        if tag.startswith(ALIAS_TAG) and tag[len(ALIAS_TAG):].strip():
            return tag[len(ALIAS_TAG):].strip()
    return None


def legacy_status_slug(value: object) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", str(value).strip().lower()).strip("-")


def legacy_status_of(decision) -> str | None:
    """The legacy status an import recorded on a decision (``legacy-status:<value>`` tag), or None."""
    for tag in decision.scope.tags:
        if tag.startswith(LEGACY_TAG):
            return tag[len(LEGACY_TAG):]
    return None


def legacy_skip_reason(decision) -> str | None:
    """Why bulk accept leaves a decision alone because of the legacy status it was imported with, or None."""
    legacy = legacy_status_of(decision)
    shown = (legacy or "").replace("-", " ")
    if legacy in DEAD_LEGACY_STATUSES:
        return (f"its legacy status was {shown}: not accepted by default "
                "(use --include-legacy to accept it anyway, or `decigraph reject` it)")
    if legacy in UNDECIDED_LEGACY_STATUSES:
        return (f"its legacy status was {shown}: it was never decided, so it is not accepted by default "
                "(use --include-legacy to accept it anyway)")
    return None


def supersedes_of(item: dict, where: str = "") -> list[str]:
    """The ``supersedes`` references of an import entry (a string or a list of strings)."""
    value = item.get("supersedes")
    if value in (None, "", []):
        return []
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list) or not all(isinstance(entry, str) and entry.strip() for entry in values):
        raise ValueError(f"{where}: supersedes must be a readable id such as \"ADR-3\" or a list of them")
    return [entry.strip() for entry in values]


def superseded_by_of(item: dict) -> list[str]:
    value = item.get("superseded_by")
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [entry.strip() for entry in values if isinstance(entry, str) and entry.strip()]


# ------------------------------------------------------------------ JSON entries

def _legacy_line(item: dict, readable: str | None) -> str:
    parts: list[str] = []
    if readable:
        parts.append(f"id={readable}")
    seen: set[str] = set()
    for key in ("status", "proposed_by", "author", "created_at", "date", "decided_by", "decided_at", "approvals",
                "deciders", "superseded_by", "supersedes"):
        value = item.get(key)
        label = _LEGACY_LABEL[key]
        if value in (None, "", []) or label in seen:
            continue
        if key == "approvals" and isinstance(value, list):
            value = ",".join(str(entry.get("by", entry)) if isinstance(entry, dict) else str(entry) for entry in value)
        elif isinstance(value, list):
            value = ",".join(str(entry) for entry in value)
        seen.add(label)
        parts.append(f"{label}={value}")
    return "legacy: " + "; ".join(parts) if parts else ""


def decision_from_item(item: object, where: str, position: int) -> Decision:
    """One import entry as a proposal-ready Decision (CliError-style ValueError with the valid fields on trouble)."""
    from decigraph.diagnose import describe_validation_error
    prefix = f"{where}: item {position}"
    if not isinstance(item, dict):
        raise ValueError(f"{prefix} is not an object with at least title and summary. Valid fields: "
                         f"{', '.join(VALID_FIELDS)}")
    unknown = sorted(set(item) - set(VALID_FIELDS) - set(LEGACY_FIELDS) - set(LINK_FIELDS))
    if unknown:
        raise ValueError(f"{prefix}: unknown field(s) {', '.join(repr(name) for name in unknown)}. Valid fields: "
                         f"{', '.join(VALID_FIELDS)} (ignored legacy fields: {', '.join(LEGACY_FIELDS)}; "
                         "link field: supersedes). See `decigraph import --help`.")
    data = {key: value for key, value in item.items() if key in VALID_FIELDS}
    readable = None
    given = data.get("id")
    if isinstance(given, str) and not DECISION_ID_PATTERN.fullmatch(given.strip()):
        if not given.strip():
            raise ValueError(f"{prefix}: id is empty; leave it out to get a generated one")
        readable = given.strip()
        data["id"] = readable_to_id(readable)
    supersedes_of(item, prefix)                                       # validates the shape
    legacy = _legacy_line(item, readable)
    extra_tags = [ALIAS_TAG + readable] if readable else []
    status = item.get("status")
    if isinstance(status, str) and legacy_status_slug(status):
        extra_tags.append(LEGACY_TAG + legacy_status_slug(status))
    if extra_tags:
        scope = data.get("scope") or {}
        if isinstance(scope, dict):
            data["scope"] = {**scope, "tags": [*(scope.get("tags") or []), *extra_tags]}
    if legacy and isinstance(data.get("context", ""), str):
        data["context"] = ((data.get("context") or "").rstrip() + "\n\n" + legacy).strip()
    try:
        return Decision.model_validate(data)
    except ValueError as error:
        reason = describe_validation_error(error) if hasattr(error, "errors") else str(error)
        raise ValueError(f"{prefix}: {reason}. Valid fields: {', '.join(VALID_FIELDS)} "
                         "(see `decigraph import --help`)") from None


def parse_items(items: list, where: str) -> tuple[list[Decision], list[tuple[str, str]]]:
    """Decisions plus the supersedes pairs (superseding reference, superseded reference) the entries name."""
    decisions: list[Decision] = []
    pairs: list[tuple[str, str]] = []
    for position, item in enumerate(items, 1):
        decision = decision_from_item(item, where, position)
        decisions.append(decision)
        pairs += [(decision.id, ref) for ref in supersedes_of(item, f"{where}: item {position}")]
        pairs += [(ref, decision.id) for ref in superseded_by_of(item)]
    return decisions, pairs


# ------------------------------------------------------------------ batches (files and folders)

def batch_files(source: str | Path) -> list[Path]:
    """The .json and .md files of an import file or folder (sorted)."""
    source = Path(source)
    if source.is_dir():
        return sorted(path for path in source.rglob("*") if path.is_file() and path.suffix.lower() in (".json", ".md"))
    return [source]


def read_file(path: Path) -> tuple[list, str | None]:
    """(raw entries, why the file was skipped) of one import file: a JSON list/object, or one Markdown ADR."""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".md":
        item = markdown_item(text, path.stem)
        return ([item], None) if item is not None else ([], "not an ADR (no title with a status, context or decision)")
    payload = json.loads(text)
    return (payload if isinstance(payload, list) else [payload]), None


def read_batch(source: str | Path) -> list[tuple[str, dict]]:
    """Every raw entry of an import file or folder, with the file it came from."""
    entries: list[tuple[str, dict]] = []
    for path in batch_files(source):
        for item in read_file(path)[0]:
            if isinstance(item, dict):
                entries.append((str(path), item))
    return entries


def batch_references(source: str | Path) -> tuple[list[str], list[str]]:
    """(decision ids, titles) named by an import batch; a readable id maps to its generated dec_ id."""
    ids: list[str] = []
    titles: list[str] = []
    for _, item in read_batch(source):
        given = item.get("id")
        if isinstance(given, str) and given.strip():
            ids.append(given.strip() if DECISION_ID_PATTERN.fullmatch(given.strip()) else readable_to_id(given))
        elif isinstance(item.get("title"), str):
            titles.append(item["title"].strip())
    return ids, titles


# ------------------------------------------------------------------ Markdown ADRs (H51)

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LABEL = re.compile(
    r"^\s*(?:[*+\-]\s+)?[*_]*(status|date|deciders?|decision[- ]makers?|supersedes|superseded[- ]by|"
    r"technical story)[*_]*\s*[:：]\s*[*_]*\s*(.*?)\s*$", re.IGNORECASE)
_TITLE_NUMBER = re.compile(r"^(?:ADR[-\s_]*)?0*(\d+)\s*[.:)\-–—]\s*(.*)$", re.IGNORECASE)
_ADR_TITLE_NUMBER = re.compile(r"^(ADR|RFC)[-\s_]*0*(\d+)\s*[:.\-–—]?\s*(.*)$", re.IGNORECASE)
_STEM_NUMBER = re.compile(r"^(?:(adr|rfc)[-_ ]*)?0*(\d+)(?:[-_. ]|$)", re.IGNORECASE)
_REF_PATTERNS = (re.compile(r"ADR[-\s_]*0*(\d+)", re.IGNORECASE), re.compile(r"\[\s*0*(\d+)\s*[.:)\]]"),
                 re.compile(r"(?<![\w/])(?:\.{0,2}/)?(?:[\w.-]+/)*0*(\d{1,5})[-_][\w.-]*\.md"),
                 re.compile(r"^\s*[#\s]*0*(\d{1,5})\s*$"))
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_ALT_SECTIONS = ("considered options", "options considered", "alternatives considered", "alternatives")
_TEMPLATE_TITLE = re.compile(r"short title|\[.*(?:title|short).*\]|^template$|decision title", re.IGNORECASE)


def _plain(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    return re.sub(r"[*_`]+", "", text).strip()


def _adr_id(number: int, prefix: str = "ADR") -> str:
    return f"{prefix.upper()}-{number:04d}"


def _references(text: str) -> list[str]:
    numbers: list[int] = []
    for pattern in _REF_PATTERNS:
        for match in pattern.finditer(text):
            number = int(match.group(1))
            if number not in numbers:
                numbers.append(number)
    return [_adr_id(number) for number in numbers]


def _front_matter(lines: list[str]) -> tuple[dict, list[str]]:
    if lines and lines[0].strip() == "---":
        for end in range(1, len(lines)):
            if lines[end].strip() in ("---", "..."):
                try:
                    import yaml
                    loaded = yaml.safe_load("\n".join(lines[1:end]))
                except Exception:
                    loaded = None
                return (loaded if isinstance(loaded, dict) else {}), lines[end + 1:]
    return {}, lines


def _bullets(text: str) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^\s*(?:[*+\-]|\d+[.)])\s+(.*\S)\s*$", line)
        if match:
            items.append(match.group(1).strip())
        elif items and line.startswith((" ", "\t")) and line.strip():
            items[-1] += " " + line.strip()
    return items


def _paragraphs(text: str) -> list[str]:
    return [block.strip() for block in re.split(r"\n\s*\n", text.strip()) if block.strip()]


def markdown_item(text: str, stem: str = "") -> dict | None:
    """A Markdown ADR (MADR 2/3, Nygard / adr-tools, Status-line templates) as an import entry, or None for a
    file that is not an ADR (no title, or a template / README without status, context or decision)."""
    fm, lines = _front_matter(text.replace("\r\n", "\n").split("\n"))
    # Split into a preamble and flat sections, ignoring headings inside fenced code.
    title_raw: str | None = None
    preamble: list[str] = []
    sections: list[tuple[str, list[str], int]] = []
    fenced = False
    for line in lines:
        if _FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else _HEADING.match(line)
        if heading and len(heading.group(1)) == 1 and title_raw is None and not sections:
            title_raw = heading.group(2).strip()
            continue
        if heading and len(heading.group(1)) >= 2 and title_raw is not None:
            sections.append((heading.group(2).strip(), [], len(heading.group(1))))
            continue
        (sections[-1][1] if sections else preamble).append(line)
    if title_raw is None:
        title_raw = str(fm["title"]).strip() if fm.get("title") else None
    if not title_raw:
        return None
    named = {name.lower(): "\n".join(body).strip() for name, body, _ in sections}

    def section(*needles: str, exclude: tuple[str, ...] = ()) -> str:
        found = [body for name, body in named.items()
                 if any(needle in name for needle in needles) and not any(word in name for word in exclude) and body]
        return "\n\n".join(found)

    # Metadata lines: bullets or plain lines in the preamble (and the Status section for supersedes lines).
    meta: dict[str, str] = {}
    status_section = named.get("status", "")
    for line in [*preamble, *status_section.splitlines()]:
        match = _LABEL.match(line)
        if match:
            label = match.group(1).lower()
            meta.setdefault("deciders" if label.startswith(("decider", "decision")) else label.replace(" ", "_"),
                            match.group(2))
    for key, value in fm.items():
        label = re.sub(r"[- ]+", "_", str(key).lower())
        if label in ("decision_makers", "deciders", "decision_maker") and value:
            meta.setdefault("deciders", ", ".join(str(v) for v in value) if isinstance(value, list) else str(value))
        elif label in ("status", "date") and value is not None:
            meta.setdefault(label, str(value))
    # Status: the metadata value, else the first line of a ## Status section.
    status_text = meta.get("status", "")
    if not status_text and status_section:
        for line in status_section.splitlines():
            if line.strip() and not _LABEL.match(line):
                status_text = line.strip()
                break
    status_plain = _plain(status_text)
    status_word = _MULTI_WORD_STATUS.match(status_plain) or re.match(r"[A-Za-z]+", status_plain)
    status = re.sub(r"\s+", " ", status_word.group(0).lower()) if status_word else ""

    supersedes: list[str] = []
    superseded_by: list[str] = []
    for line in [*preamble, *status_section.splitlines(), status_text]:
        match = re.match(r"^\s*(?:[*+\-]\s+)?[*_]*(supersedes|superseded[- ]by)[*_]*\s*[:：]?\s*(.*)$", _plain_keep(line),
                         re.IGNORECASE)
        if match:
            target = supersedes if match.group(1).lower() == "supersedes" else superseded_by
            target += [ref for ref in _references(line) if ref not in target]
    if not status and superseded_by:
        status = "superseded"
    if status == "superseded" and not superseded_by:
        superseded_by = []
    # Number and title.
    title = _plain(title_raw)
    number: int | None = None
    prefix = "ADR"
    match = _ADR_TITLE_NUMBER.match(title)
    if match and match.group(3).strip():
        prefix, number, title = match.group(1), int(match.group(2)), match.group(3).strip()
    elif (match := _TITLE_NUMBER.match(title)) and match.group(2).strip():
        number, title = int(match.group(1)), match.group(2).strip()
    elif (stem_match := _STEM_NUMBER.match(stem)) is not None:
        prefix, number = stem_match.group(1) or "ADR", int(stem_match.group(2))
    title = title.strip(" #")
    if not title or _TEMPLATE_TITLE.search(title) or "template" in stem.lower():
        return None

    context = section("context", "problem statement", "background")
    drivers = section("decision driver")
    decision = section("decision outcome", "decision", "outcome", exclude=("driver", "consequence"))
    consequences_text = section("consequence")
    options = section(*_MD_ALT_SECTIONS)
    pros_cons_parts: list[str] = []
    consumed: set[str] = set()                      # sub-headings of "Pros and Cons of the Options" (one per option)
    for position, (name, body, level) in enumerate(sections):
        if "pros and cons" in name.lower():
            pros_cons_parts.append("\n".join(body).strip())
            for sub_name, sub_body, sub_level in sections[position + 1:]:
                if sub_level <= level:
                    break
                consumed.add(sub_name.lower())
                pros_cons_parts.append(f"{sub_name}:\n" + "\n".join(sub_body).strip())
    pros_cons = "\n\n".join(part for part in pros_cons_parts if part.strip())
    rationale = section("rationale", "justification", "reasoning")
    known = ("context", "problem statement", "background", "decision", "outcome", "consequence", "status", *_MD_ALT_SECTIONS,
             "pros and cons", "rationale", "justification", "reasoning")
    other = [f"{name}:\n{body}" for name, body in named.items()
             if body and name not in consumed and not any(word in name.lower() for word in known)]
    if not (status or context or decision or consequences_text):
        return None
    if drivers:
        context = (context + "\n\nDecision drivers:\n" + drivers).strip()
    if other:
        context = (context + "\n\n" + "\n\n".join(other)).strip()
    if pros_cons:
        rationale = (rationale + "\n\n" + pros_cons).strip()
    # Summary: the decision, else the context's first paragraph, else the title.
    summary = decision or (_paragraphs(context)[0] if context else "") or title
    summary = summary.strip()
    if len(summary) > 2000:
        rationale = (rationale + "\n\nDecision (continued):\n" + summary[1900:]).strip()
        summary = summary[:1900].rstrip() + " ..."
    chosen = re.search(r'[Cc]hosen option:?\s*[*"]*([^",*\n]+)', decision or "")
    chosen_name = chosen.group(1).strip().lower() if chosen else ""
    alternatives = [{"name": _plain(option)[:200]} for option in _bullets(options)
                    if _plain(option) and _plain(option)[:200].lower() != chosen_name]
    consequences = _bullets(consequences_text) or ([consequences_text.strip()] if consequences_text.strip() else [])
    item: dict = {"title": title, "summary": summary, "id": _adr_id(number, prefix) if number is not None else f"md-{stem}"}
    if context:
        item["context"] = context
    if rationale:
        item["rationale"] = rationale
    if consequences:
        item["consequences"] = [_plain(entry) if len(entry) < 400 else entry for entry in consequences]
    if alternatives:
        item["alternatives"] = alternatives
    if status:
        item["status"] = status
    if meta.get("date"):
        item["date"] = _plain(meta["date"])
    if meta.get("deciders"):
        item["deciders"] = _plain(meta["deciders"])
    if supersedes:
        item["supersedes"] = supersedes
    if superseded_by:
        item["superseded_by"] = superseded_by
    return item


def _plain_keep(line: str) -> str:
    """A line with markdown emphasis removed but link text kept (for matching 'Supersedes ...' prefixes)."""
    return re.sub(r"[*_`]+", "", line)


# ------------------------------------------------------------------ inferred scope (H57)

_PATH_TOKEN = re.compile(r"(?<![\w./:@~-])((?:[A-Za-z0-9_.@+-]+/)*[A-Za-z0-9_@+-][A-Za-z0-9_.@+-]*/?)(?![\w@-])")
MAX_INFERRED_PATHS = 6


def infer_paths(text: str, root: Path | str) -> list[str]:
    """Paths of EXISTING files and folders of the repository that ``text`` names (``src/orders/store.py``, ``src/orders/``).

    A token counts only when it looks like a path (a ``/`` inside it, or a file name with an extension) and exists under
    ``root``; URLs, absolute and parent-relative paths, and ``.git``/``.decisions`` never do. At most ``MAX_INFERRED_PATHS``,
    in the order of first mention (a folder replaces files inside it that were found earlier).
    """
    root = Path(root)
    found: list[str] = []
    for match in _PATH_TOKEN.finditer(text or ""):
        token = match.group(1).rstrip(".,;:")
        folder = token.endswith("/")
        token = token.rstrip("/")
        if not token or token.startswith(("/", "../")) or ".." in token.split("/") or "//" in token:
            continue
        if "/" not in token and not re.search(r"\.[A-Za-z0-9]{1,6}$", token):
            continue
        if token.split("/", 1)[0] in (".git", ".decisions", "node_modules"):
            continue
        try:
            target = root / token
            if not target.exists() or (folder and not target.is_dir()):
                continue
            target.resolve().relative_to(root.resolve())
        except (OSError, ValueError):
            continue
        if token not in found:
            found.append(token)
        if len(found) >= MAX_INFERRED_PATHS:
            break
    return found


def with_inferred_scope(decisions: list[Decision], root: Path | str) -> tuple[list[Decision], int]:
    """The decisions with no path or component scope, given the existing paths their text names (H57).

    Returns (decisions, how many got a scope). A decision that already names a path or component is left alone.
    """
    result: list[Decision] = []
    inferred = 0
    for decision in decisions:
        if decision.scope.paths or decision.scope.components:
            result.append(decision)
            continue
        text = "\n".join([decision.title, decision.summary, decision.context, decision.rationale, *decision.consequences])
        found = infer_paths(text, root)
        if found:
            inferred += 1
            decision = decision.model_copy(update={"scope": decision.scope.model_copy(update={"paths": found})})
        result.append(decision)
    return result, inferred

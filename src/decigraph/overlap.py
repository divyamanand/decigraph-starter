"""Propose-time feedback: which decisions already govern the same code, and which look like duplicates.

Everything here is pure, deterministic and standard-library only. It is information for the
person or agent proposing, never a block.

Duplicate rules (on titles only):

* exact: the titles are equal after lower-casing and dropping punctuation and extra whitespace
  ("Use  PostgreSQL!" == "use postgresql").
* near: the sets of title tokens (lower-case alphanumeric words) have a Jaccard similarity of at
  least ``NEAR_DUPLICATE_THRESHOLD`` (0.8). No stop-word removal or stemming, so the same inputs
  always give the same answer.

Scope rules: two scopes overlap when any pair of their path patterns overlaps (one covers the other
by file, folder prefix or glob; two globs overlap when the literal folders before their first glob
segment are nested) or when they share a component name (case-insensitive).
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

from decigraph import paths as scope_paths
from decigraph.schema import Decision

NEAR_DUPLICATE_THRESHOLD = 0.8
MAX_OVERLAPS = 8          # `propose` lists at most this many same-scope decisions, most relevant first
LIVE_STATUSES = ("accepted", "proposed")
RETIRED_STATUSES = ("superseded", "rejected", "deprecated")
_WORD = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=65536)
def title_tokens(title: str) -> tuple[str, ...]:
    from decigraph import contradiction
    return tuple(_WORD.findall(contradiction.strip_title_prefix(title).lower()))


@lru_cache(maxsize=65536)
def _token_set(title: str) -> frozenset[str]:
    """Index key set: the folded technology spellings the near-duplicate score compares."""
    return frozenset(near_tokens(title))


@lru_cache(maxsize=65536)
def near_tokens(title: str) -> tuple[str, ...]:
    """Title tokens with spellings of one technology folded ("Pg", "Postgres", "PostgreSQL"), for near-duplicate scoring."""
    from decigraph import contradiction
    return tuple(contradiction.canonical_word(word) for word in title_tokens(title))


@lru_cache(maxsize=65536)
def normalise_title(title: str) -> str:
    """Case, whitespace and punctuation-insensitive form of a title."""
    return " ".join(title_tokens(title))


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    first, second = set(left), set(right)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def _literal_prefix(pattern: str) -> list[str]:
    parts: list[str] = []
    for segment in scope_paths.normalize(pattern).split("/"):
        if scope_paths.is_glob(segment):
            break
        parts.append(segment)
    return parts


@lru_cache(maxsize=262144)
def paths_overlap(left: str, right: str) -> bool:
    """True when some file could fall under both scope patterns."""
    if not (scope_paths.is_glob(left) or scope_paths.is_glob(right)):
        # plain folders and files (the common case, and the hot loop at thousands of decisions): string checks only
        first, second = scope_paths.normalize(left), scope_paths.normalize(right)
        return (first == second or first.startswith(second + "/") or second.startswith(first + "/")
                or first in scope_paths._WHOLE_REPOSITORY or second in scope_paths._WHOLE_REPOSITORY)
    if scope_paths.covers(left, right) or scope_paths.covers(right, left):
        return True
    if scope_paths.is_glob(left) and scope_paths.is_glob(right):
        first, second = _literal_prefix(left), _literal_prefix(right)
        shorter = min(len(first), len(second))
        return first[:shorter] == second[:shorter]
    return False


def scopes_overlap(paths: Iterable[str], components: Iterable[str],
                   other_paths: Iterable[str], other_components: Iterable[str]) -> str | None:
    """The first reason two scopes overlap ("path src/db" / "component api"), or None."""
    other_list = list(other_paths)
    for mine in paths:
        for theirs in other_list:
            if paths_overlap(mine, theirs):
                return f"path {theirs}"
    shared = {item.lower() for item in components} & {item.lower() for item in other_components}
    if shared:
        return f"component {sorted(shared)[0]}"
    return None


def _is_file(path: str) -> bool:
    last = scope_paths.normalize(path).rsplit("/", 1)[-1]
    return "." in last.lstrip(".")


def nested_only(paths: Iterable[str], components: Iterable[str],
                other_paths: Iterable[str], other_components: Iterable[str]) -> bool:
    """True when two scopes overlap ONLY because one folder lies strictly inside the other.

    Such decisions govern different sub-areas ("api/public" inside "api"): a different technology choice
    in the child folder is not a conflict with the parent's choice (GraphQL for api/public next to gRPC
    for api). Not nested-only: a shared component, the same path, a glob, or a child that is a file
    ("src/orders/store.py" under "src/orders"), because then both decisions govern the very same thing.
    """
    if {item.lower() for item in components} & {item.lower() for item in other_components}:
        return False
    other_list = list(other_paths)
    nested = False
    for mine in paths:
        for theirs in other_list:
            if not paths_overlap(mine, theirs):
                continue
            first, second = scope_paths.normalize(mine), scope_paths.normalize(theirs)
            if first == second or scope_paths.is_glob(first) or scope_paths.is_glob(second):
                return False
            child = second if scope_paths.covers(first, second) else first
            if _is_file(child):
                return False
            nested = True
    return nested


def supersede_scope_mismatch(old: Decision, new: Decision) -> bool:
    """True when both decisions have a scope and the two scopes share no path or component."""
    old_scoped = bool(old.scope.paths or old.scope.components)
    new_scoped = bool(new.scope.paths or new.scope.components)
    if not (old_scoped and new_scoped):
        return False
    return scopes_overlap(old.scope.paths, old.scope.components, new.scope.paths, new.scope.components) is None


def scope_less(decision) -> bool:
    """H57: no path and no component (tags only, or nothing): the decision names no place, so it may apply anywhere."""
    return not decision.scope.paths and not decision.scope.components


# Folder and file words that name a layer or a kind of place, not a subject ("src/orders" and "services/orders-v2" share "order").
_GENERIC_PATH_WORDS = frozenset("""src lib libs app apps source sources services service svc packages package pkg internal cmd bin
test tests spec specs doc docs api apis core common shared util utils helper helpers web server client public private main index
module modules component components base default config configs script scripts tool tools build dist vendor""".split())
_PATH_EXTENSIONS = frozenset("py js ts tsx jsx go rs java kt rb php cs cpp c h md json yaml yml toml sql sh tf".split())
_PATH_WORD = re.compile(r"[a-z]+")


@lru_cache(maxsize=16384)
def _scope_name_tokens(paths: tuple[str, ...], components: tuple[str, ...]) -> frozenset[str]:
    from decigraph import contradiction
    found: set[str] = set()
    for text in (*paths, *components):
        for segment in scope_paths.normalize(text).lower().split("/"):
            if scope_paths.is_glob(segment):
                continue
            pieces = segment.split(".")
            if len(pieces) > 1 and pieces[-1] in _PATH_EXTENSIONS:
                pieces = pieces[:-1]
            for word in _PATH_WORD.findall(" ".join(pieces)):
                if len(word) > 2 and word not in _GENERIC_PATH_WORDS and word not in _PATH_EXTENSIONS:
                    found.add(contradiction.title_stem(word))
    return frozenset(found)


def scope_name_tokens(decision) -> frozenset[str]:
    """Stemmed subject words in a decision's folder, file and component names ("services/orders-v2" -> {"order"})."""
    return _scope_name_tokens(tuple(decision.scope.paths), tuple(decision.scope.components))


def lost_paths(old: Iterable[str], new: Iterable[str]) -> list[str]:
    """Old scope patterns that no pattern of the new scope covers any more."""
    kept = list(new)
    return [pattern for pattern in old if not any(scope_paths.covers(candidate, pattern) for candidate in kept)]


def _prefix_parts(pattern: str) -> list[str]:
    """Literal leading segments of a scope pattern; a whole-repository pattern has none."""
    wanted = scope_paths.normalize(pattern)
    if wanted in scope_paths._WHOLE_REPOSITORY:
        return []
    return _literal_prefix(pattern)


class OverlapIndex:
    """Candidate lookup for ``find_overlaps`` over a fixed list of decisions (scales a bulk check from O(n^2) to O(n)).

    The pool it returns is always a SUPERSET of what the exact checks would accept, and ``find_overlaps`` still
    runs the exact checks on it, so results are identical to scanning everything:

    * scope: two path patterns can overlap only when their literal leading folders are in a prefix relation
      (one is the start of the other); a shared component name is a direct hit;
    * titles: Jaccard >= t between sets A and B needs |A and B| >= ceil(t*|A|), so one of any
      |A|-ceil(t*|A|)+1 tokens of A must be in B (pigeonhole): the rarest ones are looked up.
    """

    def __init__(self, decisions: Iterable[Decision]) -> None:
        self.items: dict[str, Decision] = {}
        self._superseded: list[Decision] = []
        self._exact: dict[str, set[str]] = {}       # literal prefix -> ids whose pattern has exactly that prefix
        self._under: dict[str, set[str]] = {}       # every prefix of a pattern's literal prefix -> ids
        self._components: dict[str, set[str]] = {}
        self._postings: dict[str, set[str]] = {}
        for item in decisions:
            if item.id in self.items:
                continue
            self.items[item.id] = item
            if item.status in RETIRED_STATUSES:
                self._superseded.append(item)
                continue
            if item.status not in LIVE_STATUSES:
                continue
            for pattern in item.scope.paths:
                parts = _prefix_parts(pattern)
                self._exact.setdefault("/".join(parts), set()).add(item.id)
                for depth in range(len(parts) + 1):
                    self._under.setdefault("/".join(parts[:depth]), set()).add(item.id)
            for component in item.scope.components:
                self._components.setdefault(component.lower(), set()).add(item.id)
            for token in _token_set(item.title):
                self._postings.setdefault(token, set()).add(item.id)

    def pool(self, paths: Iterable[str], components: Iterable[str], tokens: tuple[str, ...],
             threshold: float) -> tuple[list[Decision], set[str]]:
        """(decisions worth examining, ids among them whose scope might overlap)."""
        ids: set[str] = set()
        for pattern in paths:
            parts = _prefix_parts(pattern)
            for depth in range(len(parts) + 1):
                ids |= self._exact.get("/".join(parts[:depth]), set())
            ids |= self._under.get("/".join(parts), set())
        for component in components:
            ids |= self._components.get(component.lower(), set())
        near = set(ids)
        unique = set(tokens)
        if unique:
            need = max(1, math.ceil(threshold * len(unique) - 1e-9))
            ranked = sorted(unique, key=lambda word: (len(self._postings.get(word, ())), word))
            for word in ranked[:len(unique) - need + 1]:
                ids |= self._postings.get(word, set())
        return [self.items[i] for i in ids] + self._superseded, near


@dataclass(frozen=True)
class Overlap:
    decision: Decision
    reason: str
    why: str = ""           # ranking signal: what makes it relevant to the new decision (empty = scope only)
    reasons: tuple[str, ...] = ()   # every contradiction/duplicate signal behind ``why``


_WEAK_TOPIC = frozenset("""service services api apis data model models system systems app application layer module component
components feature features support handle manage management process processing default global shared common internal
external public private core base main general new old""".split())
MAX_TOPIC_NEIGHBOURS = 12


@lru_cache(maxsize=16384)
def _topic_words(title: str) -> tuple[frozenset[str], frozenset[str]]:
    """(topic words, technology names) of a title: stems without filler, the weak words above and sides of known choices."""
    from decigraph import contradiction
    weak = {contradiction.title_stem(w) for w in _WEAK_TOPIC}
    stems = contradiction.title_stems(title)
    choices = frozenset(word for word in stems if word in contradiction.CHOICE_STEMS)
    return frozenset(word for word in stems if word not in choices and word not in weak and len(word) > 2), choices


def _topic_neighbours(decisions: list[Decision], title: str, skip: set[str], new: Decision | None = None) -> list[Decision]:
    """Accepted decisions outside the scope that share a topic word and one more word (topic or technology name) with ``title``.

    H57: ONE shared topic word is enough when the scopes cannot tell the two apart: the proposal or the accepted decision has
    no path or component (tags only, or nothing), or their folder/file names share a subject word ("src/orders", "services/orders-v2").
    """
    from decigraph import semantic
    topic, choices = _topic_words(title)
    # H79: the same neighbours review finds (candidates._TopicIndex): topic words of the text for a decision that names no path,
    # and the safeguard a title names (watchdog, signature check, TLS ...)
    keys = semantic.topic_keys(new.title, new.summary or "") if new is not None and scope_less(new) else frozenset()
    families = semantic.title_families(new.title) if new is not None else frozenset()
    if not topic and not keys and not families:
        return []
    names = scope_name_tokens(new) if new is not None else frozenset()
    ranked = []
    for item in decisions:
        if item.id in skip or not (item.status == "accepted" or (item.status == "proposed" and (new is None or is_awaiting(item)))):
            continue
        other_topic, other_choices = _topic_words(item.title)
        shared_topic = len(topic & other_topic)
        loose = bool(new is not None and shared_topic and (scope_less(new) or scope_less(item) or names & scope_name_tokens(item) & topic))
        if shared_topic and (loose or shared_topic + len(choices & other_choices) >= 2):
            ranked.append((item.status != "accepted", -shared_topic, item.id, item))
        elif (families and families & semantic.title_families(item.title)) \
                or (keys and len(keys & semantic.topic_keys(item.title, item.summary or "")) >= semantic.TEXT_NEIGHBOUR_SHARED):
            ranked.append((item.status != "accepted", 0, item.id, item))
    ranked.sort(key=lambda row: row[:3])
    return [row[3] for row in ranked[:MAX_TOPIC_NEIGHBOURS]]


@dataclass(frozen=True)
class Duplicate:
    decision: Decision
    kind: str       # "exact" or "near"
    similarity: float


@dataclass(frozen=True)
class OverlapReport:
    overlaps: list[Overlap]
    duplicates: list[Duplicate]
    superseded: list[Duplicate] = field(default_factory=list)   # superseded decisions the new title repeats
    total_overlaps: int = 0                                     # before the cap
    # H49: ACCEPTED decisions in another scope whose wording repeats or contradicts the proposal ("Orders data lives in Postgres"
    # in src/db, "Orders data is stored in PostgreSQL" proposed for services/orders); only filled when ``new`` is given.
    elsewhere: list[Overlap] = field(default_factory=list)


def _revives(new: Decision, earlier: Decision) -> bool:
    from decigraph import candidates
    return candidates.is_revival(new, earlier)


def find_overlaps(decisions: Iterable[Decision], scope_paths_: Iterable[str], title: str, *,
                  components: Iterable[str] = (), exclude_id: str | None = None,
                  threshold: float = NEAR_DUPLICATE_THRESHOLD, new: Decision | None = None,
                  limit: int | None = None, index: "OverlapIndex | None" = None, topics: bool | None = None,
                  topic_for: Decision | None = None, skip_retired: "frozenset[str] | set[str]" = frozenset()) -> OverlapReport:
    """Accepted and proposed decisions whose scope overlaps, and those whose title duplicates ``title``.

    Overlaps are listed accepted first, then proposed, each by id. Duplicates are exact first, then
    by falling similarity. Duplicates need no scope overlap: the same title anywhere is worth a look.

    With ``new`` (the decision being proposed) the overlaps are RANKED by relevance instead: those whose
    wording contradicts or repeats ``new`` first, then accepted before proposed, then by shared title
    words; ``limit`` caps the list (``total_overlaps`` keeps the uncapped count). Superseded decisions
    whose title ``new`` repeats are reported in ``superseded``. With ``new`` the ACCEPTED decisions of
    other scopes that share the topic and whose wording repeats or contradicts it are in ``elsewhere``;
    without ``new`` (``topics`` on, the default when ``exclude_id`` is given) the same neighbours are
    returned as ``Duplicate(kind="topic")`` so a caller can read them first. ``topics=False`` turns it off.

    ``index`` (an ``OverlapIndex`` built over the same ``decisions``) only narrows which decisions are examined; the
    answer is the same as without it (topic neighbours are looked up in the pool only, so use ``topics=False`` with it).
    """
    wanted_paths, wanted_components = list(scope_paths_), list(components)
    tokens, normal = title_tokens(title), normalise_title(title)
    near_new = near_tokens(title)
    near_set = _token_set(title)
    near: set[str] | None = None
    if index is not None:
        decisions, near = index.pool(wanted_paths, wanted_components, near_new, threshold)
    overlaps: list[Overlap] = []
    duplicates: list[Duplicate] = []
    superseded: list[Duplicate] = []
    decisions = list(decisions)
    revived: set[str] | None = None
    if new is not None:
        # AF2: with the proposal itself, the retired decisions it brings back come from THE detector review uses
        # (``candidates.revived_decisions``), so propose and review always name the same ones.
        from decigraph import candidates
        retired_pool = [item for item in decisions if item.status in RETIRED_STATUSES and item.id != exclude_id]
        revived = {item.id for item in candidates.revived_decisions(
            new, retired_pool, candidates._retired_postings(retired_pool), skip=skip_retired)} if retired_pool else set()
    for item in decisions:
        if item.id == exclude_id:
            continue
        if item.status in RETIRED_STATUSES and tokens:
            if item.id in skip_retired:
                continue
            from decigraph import contradiction
            score = max(jaccard(tokens, title_tokens(item.title)),
                        jaccard(contradiction.title_stems(title), contradiction.title_stems(item.title)))
            if revived is not None:
                if item.id in revived:
                    exact = normalise_title(item.title) == normal
                    superseded.append(Duplicate(item, "exact" if exact else "near" if score >= threshold else "paraphrase",
                                                round(score, 2)))
            elif normalise_title(item.title) == normal or score >= threshold:
                superseded.append(Duplicate(item, "exact" if normalise_title(item.title) == normal else "near",
                                            round(score, 2)))
            continue
        if item.status not in LIVE_STATUSES:
            continue
        reason = (scopes_overlap(wanted_paths, wanted_components, item.scope.paths, item.scope.components)
                  if near is None or item.id in near else None)
        if reason:
            overlaps.append(Overlap(item, reason))
        if tokens:
            if normalise_title(item.title) == normal:
                duplicates.append(Duplicate(item, "exact", 1.0))
            else:
                other = _token_set(item.title)
                shared = len(near_set & other) if near_set and other else 0
                score = shared / (len(near_set) + len(other) - shared) if shared else 0.0
                if score >= threshold:
                    duplicates.append(Duplicate(item, "near", round(score, 2)))
    overlaps.sort(key=lambda found: (found.decision.status != "accepted", found.decision.id))
    elsewhere: list[Overlap] = []
    if tokens and (topics if topics is not None else (new is not None or exclude_id is not None)):
        taken = {found.decision.id for found in overlaps} | {found.decision.id for found in duplicates}
        neighbours = _topic_neighbours([item for item in decisions if item.id != exclude_id], title, taken, new or topic_for)
        if new is None:
            duplicates.extend(Duplicate(item, "topic", 0.0) for item in neighbours)   # candidates to read, not a verdict
        else:
            from decigraph import candidates
            for item in neighbours:
                signals = candidates.pair_reasons(new, item)
                if signals:
                    elsewhere.append(Overlap(item, "another scope", "may contradict or repeat it: " + signals[0], tuple(signals)))
    duplicates.sort(key=lambda found: (found.kind != "exact", found.decision.status != "accepted", -found.similarity, found.decision.id))
    superseded.sort(key=lambda found: (found.kind != "exact", -found.similarity, found.decision.id))
    total = len(overlaps)
    if new is not None:
        overlaps = _rank(overlaps, new, {found.decision.id: found.kind for found in duplicates})
    if limit is not None:
        overlaps = overlaps[:limit]
    return OverlapReport(overlaps, duplicates, superseded, total, elsewhere)


def _rank(overlaps: list[Overlap], new: Decision, duplicates: "dict[str, str] | None" = None) -> list[Overlap]:
    from decigraph import candidates
    wanted = set(title_tokens(new.title))
    ranked = []
    for found in overlaps:
        nested = nested_only(new.scope.paths, new.scope.components,
                             found.decision.scope.paths, found.decision.scope.components)
        kind = (duplicates or {}).get(found.decision.id)
        signals = candidates.pair_reasons(new, found.decision, nested, kind if kind in ("exact", "near") else None)
        similarity = jaccard(wanted, title_tokens(found.decision.title))
        ranked.append((bool(signals), nested, found.decision.status == "accepted", similarity, found.decision.id,
                       Overlap(found.decision, found.reason, "may contradict or repeat it: " + signals[0] if signals else "",
                tuple(signals))))
    # Contradicting first; then decisions that govern the same thing before ones merely nested inside a broad scope
    # (so a `src/` proposal is not flooded by every sub-folder decision); accepted before proposed; similar titles.
    # H49: an ACCEPTED decision that contradicts or repeats the proposal comes before any proposed one, nested or not.
    ranked.sort(key=lambda row: (not row[0], not (row[0] and row[2]), row[1], not row[2], -row[3], row[4]))
    return [row[5] for row in ranked]


def duplicate_pairs(decisions: list[Decision]) -> list[tuple[Decision, Decision]]:
    """(decision, accepted twin) pairs: same normalised title as an accepted decision with an overlapping scope.

    Between two accepted decisions only the newer one is reported, so each pair appears once.
    """
    # Group the accepted decisions by normalised title once, so only same-title decisions are ever compared.
    normal = {id(item): normalise_title(item.title) for item in decisions}
    accepted_by_title: dict[str, list[Decision]] = {}
    for twin in decisions:
        if twin.status == "accepted":
            accepted_by_title.setdefault(normal[id(twin)], []).append(twin)
    pairs = []
    for item in decisions:
        title = normal[id(item)]
        if item.status not in LIVE_STATUSES or not title:
            continue
        for twin in accepted_by_title.get(title, ()):
            if twin.id == item.id:
                continue
            if item.status == "accepted" and (item.created_at, item.id) < (twin.created_at, twin.id):
                continue
            if scopes_overlap(item.scope.paths, item.scope.components, twin.scope.paths, twin.scope.components):
                pairs.append((item, twin))
    return pairs


def to_json(report: OverlapReport) -> dict:
    """The shape shared by the CLI --json output and the MCP propose tool."""
    def brief(item: Decision) -> dict:
        return {"id": item.id, "short_id": item.short_id, "title": item.title, "status": item.status}
    return {
        "overlaps": [{**brief(found.decision), "reason": found.reason, "why": found.why}
                     for found in report.overlaps],
        "overlaps_total": report.total_overlaps or len(report.overlaps),
        "superseded_matches": [{**brief(found.decision), "kind": found.kind, "similarity": found.similarity,
                                "advice": "this decision was superseded; check why before proposing it again"}
                               for found in report.superseded if found.decision.status == "superseded"],
        # AD1: a proposal that revives a REJECTED, SUPERSEDED or DEPRECATED decision (same title, or the same topic in other words)
        "retired_matches": [{**brief(found.decision), "kind": found.kind, "similarity": found.similarity,
                             "advice": f"revives a retired decision ({found.decision.status}): read why with `decigraph show "
                                       f"{found.decision.short_id}` before proposing it again"}
                            for found in report.superseded],
        "candidate_conflicts": [{**brief(found.decision), "reasons": list(found.reasons)}
                                for found in report.overlaps if found.reasons],
        # H49: ACCEPTED decisions that repeat or contradict the proposal, in scope or not, with the reason; look here first
        "accepted_conflicts": [{**brief(found.decision), "reason": found.reason, "reasons": list(found.reasons)}
                               for found in accepted_first(report)],
        # H58: ACCEPTED decisions the proposal merely repeats (near-duplicate wording): already recorded, do not record it twice
        "repeats_accepted": [{**brief(found.decision), "reasons": list(found.reasons),
                              "advice": f"repeats accepted {found.decision.short_id}: comment on it or amend it instead of "
                                        "proposing it again; supersede it only if the choice changes"}
                             for found in accepted_first(report) if repeats(found)]
                            + [{**brief(found.decision), "reasons": [f"near-duplicate title ({found.similarity})"],
                                "advice": f"repeats accepted {found.decision.short_id}: comment on it or amend it instead of "
                                          "proposing it again; supersede it only if the choice changes"}
                               for found in report.duplicates if found.decision.status == "accepted" and found.kind in ("exact", "near")
                               and found.decision.id not in {o.decision.id for o in accepted_first(report) if repeats(o)}],
        # H79: decisions awaiting an approval (a `correct` sent them back to proposed) that the proposal may contradict
        "awaiting_approval_conflicts": [{**brief(found.decision), "reasons": list(found.reasons), "awaiting": awaiting_label(found.decision),
                                         "advice": f"contradicts a decision {awaiting_label(found.decision)}: it constrains nothing yet, "
                                                   "but accepting both would leave two opposite choices"}
                                        for found in awaiting_first(report)],
        "candidate_conflict_advice": "if one of these contradicts your proposal run `decigraph link <yours> "
                                     "conflicts_with <other>` (or supersede it); if it is independent, a person "
                                     "links them related_to with a note starting 'independent:'.",
        "duplicates": [{**brief(found.decision), "kind": found.kind, "similarity": found.similarity,
                        "advice": f"looks like a duplicate of {found.decision.short_id}; consider supersede or comment"}
                       for found in report.duplicates],
    }


_REPEAT_PREFIXES = ("duplicate or near-duplicate", "the titles are", "the titles restate", "the summaries say the same")


def is_repeat_reason(reason: str) -> bool:
    """True for the signals that say a decision REPEATS another (same words), not that it contradicts it."""
    return reason.startswith(_REPEAT_PREFIXES)


def repeats(found: Overlap) -> bool:
    return bool(found.reasons) and all(is_repeat_reason(reason) for reason in found.reasons)


def is_awaiting(decision) -> bool:
    """A proposed decision that already carries an approval: a second person has still to approve it (a decision that `correct`
    sent back to proposed, or one that needs more approvals than it has). It constrains nothing yet, but a proposal that
    contradicts it should say so (H79)."""
    return getattr(decision, "status", "") == "proposed" and bool(getattr(decision, "approvals", None))


def accepted_first(report: OverlapReport) -> list[Overlap]:
    """The ACCEPTED decisions whose wording repeats or contradicts the proposal (same scope first, then other scopes)."""
    return [found for found in report.overlaps if found.reasons and found.decision.status == "accepted"] \
        + [found for found in report.elsewhere if found.decision.status == "accepted"]


def awaiting_first(report: OverlapReport) -> list[Overlap]:
    """Decisions awaiting an approval whose wording contradicts the proposal (never a bare repeat: they are not accepted yet)."""
    return [found for found in (*report.overlaps, *report.elsewhere)
            if found.reasons and is_awaiting(found.decision) and not repeats(found)]


def awaiting_label(decision) -> str:
    count = len(getattr(decision, "approvals", None) or ())
    return "awaiting its second approval" if count == 1 else f"awaiting more approvals ({count} so far)"


def to_lines(report: OverlapReport) -> list[str]:
    """Human text for the CLI: accepted decisions that repeat or contradict the proposal first, then the governing ones."""
    lines = []
    first = accepted_first(report)
    if first:
        lines.append("Accepted decisions this proposal may contradict or repeat:")
        lines += [f"  {found.decision.short_id}  {found.decision.status:<9}  {found.decision.title}  <- "
                  + ("REPEAT of an accepted decision (do not record it twice): " + found.why if repeats(found) else found.why)
                  + ("" if found.reason == "another scope" else f"  (scope: {found.reason})")
                  + ("  [another scope]" if found.reason == "another scope" else "") for found in first]
    waiting = awaiting_first(report)
    if waiting:
        lines.append("Decisions awaiting approval that this proposal may contradict (they constrain nothing yet):")
        lines += [f"  {found.decision.short_id}  {found.decision.status:<9}  {found.decision.title}  <- contradicts a decision "
                  f"{awaiting_label(found.decision)}: {found.why}"
                  + ("  [another scope]" if found.reason == "another scope" else f"  (scope: {found.reason})") for found in waiting]
    listed = {found.decision.id for found in first} | {found.decision.id for found in waiting}
    rest = [found for found in report.overlaps if found.decision.id not in listed]
    if rest:
        lines.append("Decisions already covering the same scope:")
        lines += [f"  {found.decision.short_id}  {found.decision.status:<9}  {found.decision.title}"
                  + (f"  <- {found.why}" if found.why else "") for found in rest]
    if report.overlaps:
        hidden = (report.total_overlaps or len(report.overlaps)) - len(report.overlaps)
        if hidden > 0:
            lines.append(f"  ... and {hidden} more; `decigraph why <path>` lists them all")
    for found in report.superseded:
        lines.append(f"This revives a retired decision: {found.decision.short_id} ({found.decision.title!r}) was "
                     f"{found.decision.status}. Check why (`decigraph show {found.decision.short_id}`) before proposing it again.")
    for found in report.duplicates:
        if found.decision.status == "accepted" and found.kind in ("exact", "near"):
            lines.append(f"Repeats accepted decision {found.decision.short_id} ({found.decision.title!r}) "
                         f"({'same title' if found.kind == 'exact' else 'near-duplicate'}): it is already recorded, so comment on "
                         "or amend it instead of proposing it again; supersede it only if the choice changes.")
            continue
        lines.append(f"Looks like a {'duplicate' if found.kind == 'exact' else 'near-duplicate'} of "
                     f"{found.decision.short_id} ({found.decision.title!r}); consider supersede or comment.")
    return lines

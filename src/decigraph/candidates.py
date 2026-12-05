"""Candidate conflicts at review time: new decisions that may contradict or repeat an accepted one.

``decigraph review`` calls :func:`review_findings` once. For each decision that is NEW in the change or
NEWLY ACCEPTED by it, the accepted decisions whose scope overlaps (``overlap.find_overlaps``) are
compared with it. Pure, deterministic, standard library only: no LLM, no network.

Findings
--------
``duplicate_decision`` (error): the new decision is accepted in this change, has the same title as an
    accepted decision (case, punctuation and spacing ignored) and the scopes overlap.
``candidate_conflict`` (warning): scopes overlap AND at least one rule below fires. Humans decide; the
    message names the commands: ``decigraph link A conflicts_with B``, or supersede.

Rules (a pair may fire several; they are listed in one message)
---------------------------------------------------------------
duplicate  titles are exact or near duplicates (Jaccard >= 0.8 on title words, see overlap.py). For a
           decision that is only proposed, an exact duplicate is a warning, not an error.
replacement  the new decision's own text (title, summary, context, rationale; NOT its alternatives) holds
           replacement language -- instead of, replace(s/d), rather than, no longer, not use, switch from,
           drop, deprecate -- and, in the same sentence AFTER that phrase, a word from the SUBJECT of the
           accepted decision's title. The subject is the title without filler words and choice verbs and,
           for "Use X for Y" shaped titles, only the X part. ("Use Zustand ... instead of Redux Toolkit"
           against "Adopt Redux Toolkit for global state".)
same-slot  both titles read "<choice verb> X for Y" (use, adopt, choose, select, standardise, prefer, pick,
           introduce), the purposes Y are alike (Jaccard >= 2/3) and the choices X share no word:
           "Use PostgreSQL for orders" against "Use MongoDB for orders".

contradiction  see ``decigraph.contradiction``: negation/polarity, antonym pairs (sync/async, enable/disable,
           keep/replace, true/false ...), different members of one technology category, different numbers for one
           subject, near-duplicate wording. Recall on the author-written fixtures is 13 of 13 (tests/
           test_contradiction_fixture.py), 32 of 33 (tests/test_contradiction_h9.py, 2 false positives in 1,824
           unrelated pairs) and, on tests/test_contradiction_recall.py + test_contradiction_h40.py (290 contradicting pairs,
           408 consistent pairs, 0 false positives), 264 of 290 with 70 of 81 on the held-out split; the pairs written
           before H40 tuning and never tuned on (h40-sealed4) are caught 33 of 44 (75%; the pre-H40 detector 64%). The
           fixtures were written by the same author as the lexicon, so expect lower recall in the wild (round-5
           reviewers measured 40-60% on their own probes before H40). What is still missed is listed in the contradiction module docstring.

rejected alternative  the new decision's title or summary picks (not negated, not "instead of") something that the
           accepted decision recorded under its ``alternatives``. Message: "it proposes 'X', which accepted 'Y' recorded as a
           rejected alternative (reason)". Known noise: the alternative was rejected for another layer.

``cross_path_candidate`` (warning, never ``triage_required``): the scopes do NOT overlap, but the titles of a new and an
    accepted decision share at least two strong topic words (not technology names, not generic words) OR are the same words
    once the technology names are removed ("Public API for partners uses REST" / "... uses GraphQL", H49) and the pair
    fires a category, antonym, value or rejected-alternative signal. Found through an index of title words, so it costs
    little at thousands of decisions; at most five per decision. Polarity and duplicate signals are not used across paths.

H57 (scope-agnostic topical pass): when the new or the accepted decision has NO path and no component (tags only, nothing, an
    imported ADR), or the folder/file names of the two scopes share a word that is also a shared title topic word
    ("services/orders-v2" / "src/orders"), ONE shared strong title word is enough and every rule above applies as for
    overlapping scopes: ``candidate_conflict`` (``triage_required`` under required_triage). Measured: false positives on the
    408 + 330 + 130 consistent pairs with no scope are 0, 2, 3 (one path: 0, 2, 4); recall 240 of 290 (one path 264).

``revives_retired_decision`` (warning): a new decision repeats a REJECTED, SUPERSEDED or DEPRECATED decision (the same title, or
    the same topic in other words in an overlapping scope), so a retired choice is coming back. Read why it was retired.
``triage_required`` (error): with ``required_triage: true`` in config.yaml every ``candidate_conflict`` becomes
    this error until the pair is linked (conflicts_with, supersedes, depends_on, or a related_to/depends_on waiver by a person who proposed neither decision).
    Turning required_triage off is a policy weakening.

Already linked pairs are skipped: the graph already knows. A link settles a pair when it is conflicts_with,
supersedes (new -> old, so a superseding decision never needs triage against the one it supersedes), depends_on,
or any other link (related_to with a note "independent: why", depends_on) made by a HUMAN who proposed neither decision
and does not act for either proposer, judged by the actor of the journal event that created the edge (H25). Links by
agents, by a proposer, with no journal event, or whose file differs from the journaled one (H26) are ignored here (the
service lets them be recorded and says so, review does not let them waive), so the pair stays a candidate/triage_required.
Pairs are reported once, from the newer decision.

Scope rule (H21)
----------------
Scopes must overlap for any finding. When they overlap ONLY because one folder lies strictly inside the other
(``overlap.nested_only``: "api/public" inside "api", no shared component, no glob, the child is not a file),
the two decisions govern different sub-areas, so the "same purpose, different choice" rule and the "different
member of one technology category" signal are not applied: GraphQL for api/public next to gRPC for api (and
api/orders ...) is not a conflict (round-3 r6). They stay candidates when the scopes are the same path, share a
component, are globs, or the child is a file ("src/orders/store.py" under "src/orders"); negation/polarity,
antonym, value and duplicate signals apply to nested scopes as before. Sibling folders never overlap.

Opt-in for existing repositories: ``decigraph init`` writes ``required_triage: true`` and
``candidate_check: heuristic`` into a NEW config.yaml. A repository initialised earlier keeps whatever it has
(``required_triage`` defaults to false); add the two lines to ``.decisions/config.yaml`` to opt in.

Known false positives / misses (heuristic, hence a warning)
-----------------------------------------------------------
* replacement fires on any sentence like "... instead of Redis" when the other decision is about Redis,
  even if the new decision only describes a different layer; the words are matched, not understood.
* same-slot fires for two alternatives that are meant to coexist ("Use Redis for session cache" and
  "Use Memcached for session cache" on one path).
* Misses: contradictions with no shared words ("keep data in SQL" vs "go document-oriented"), titles not
  shaped "Use X for Y", other languages, negation placed in the other decision's text only.
Measured on tests/test_candidates.py: 0 of 12 unrelated-but-overlapping pairs flagged, every repro found;
that corpus is small and written by the rule author, so expect roughly one warning in ten to be noise on
real projects. Treat the warning as a prompt to look, never as proof.

Plugging in a stronger check
----------------------------
``config.yaml`` ``candidate_check: heuristic`` (default) or ``off``. A checker is any callable
``(decisions_to_check, accepted, linked_pairs) -> list[CandidateFinding]`` registered with
:func:`register_checker`, so CI can later add an embedding or LLM based one without touching review.py.
Only "heuristic" and "off" exist today, and config.yaml accepts only those two.
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Iterable

from decigraph import contradiction, overlap, semantic
from decigraph.schema import Decision

CONFLICT_CODE = "candidate_conflict"
DUPLICATE_CODE = "duplicate_decision"
TRIAGE_CODE = "triage_required"
REVIVES_CODE = "revives_retired_decision"
CROSS_PATH_CODE = "cross_path_candidate"
# Different paths (the scopes do not overlap), but the TITLES share this many strong words: a restated choice in a
# sibling folder is still the same topic ("Use gRPC for the control plane" in swarm/api, "REST endpoints for the control
# plane" in swarm/ops). Warning only, never triage_required: the scopes say they are separate.
CROSS_PATH_MIN_SHARED = 2
CROSS_PATH_MAX_PER_DECISION = 5
_TOPICAL_EXAMINED = 60                # topic neighbours looked at per decision (one shared word each is a wide net)
_CROSS_PATH_MAX_POSTINGS = 40          # a title word used by more accepted decisions than this is not a topic
_CROSS_PATH_SIGNALS = ("different ", "opposite choices", "it proposes")   # kept for callers; review also carries polarity (H72)
_WEAK_TITLE_WORDS = frozenset("""service services api apis data model models system systems app application layer module
component components feature features support handle manage management process processing default global shared common
internal external public private core base main general new old""".split())

_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE_END = re.compile(r"[.;!?\n]+")
_REPLACEMENT = re.compile(
    r"\b(?:instead of|replac(?:e|es|ed|ing)|rather than|no longer|not use|switch(?:es|ed|ing)? from|"
    r"drop(?:s|ped|ping)?|deprecat(?:e|es|ed|ing))\b")
_CHOICE_VERBS = frozenset({"use", "adopt", "choose", "select", "standardise", "standardize", "prefer", "pick",
                           "introduce"})
_SPLITTERS = frozenset({"for", "as", "in", "to", "on", "over"})
_FILLER = frozenset("""a an the and or of for to in on at by with from as is are be been we it its this that these
those our all any use using used adopt adopting choose select standardise standardize prefer pick introduce
than not no longer instead""".split())
SAME_SLOT_PURPOSE_SIMILARITY = 2 / 3
# H62: a new decision is compared in full with at most this many accepted decisions of overlapping scope (the most alike by
# title words, plus every title duplicate); in a repository with thousands of decisions in one folder or component the
# all-pairs comparison made review take minutes. The pairs left out are counted in one info finding.
MAX_COMPARED_PER_DECISION = 12
COMPARE_CAPPED_CODE = "candidate_compare_capped"


@dataclass(frozen=True)
class CandidateFinding:
    code: str
    level: str                      # "error" or "warning"
    message: str
    decision_ids: tuple[str, ...]


Checker = Callable[[list[Decision], list[Decision], set[frozenset[str]]], list[CandidateFinding]]


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _subject_and_purpose(title: str) -> tuple[set[str], set[str]] | None:
    """('X', 'Y') words of a 'Use X for Y' title, or None when the title has no such shape."""
    words = _words(title)
    if not words or words[0] not in _CHOICE_VERBS:
        return None
    rest = words[1:]
    cut = next((i for i, word in enumerate(rest) if word in _SPLITTERS), None)
    if cut is None:
        return None
    subject = {word for word in rest[:cut] if word not in _FILLER}
    purpose = {word for word in rest[cut + 1:] if word not in _FILLER}
    return (subject, purpose) if subject and purpose else None


def subject_words(title: str) -> set[str]:
    """Words naming what the decision chose: the X of 'Use X for Y', else every non-filler title word."""
    title = contradiction.strip_title_prefix(title)
    shaped = _subject_and_purpose(title)
    return shaped[0] if shaped else {word for word in _words(title) if word not in _FILLER}


def _decision_text(decision: Decision) -> str:
    return ". ".join([decision.title, decision.summary, decision.context, decision.rationale])


def replacement_hits(text: str, subject: set[str], other_text: str = "") -> set[str]:
    """Subject words that follow replacement language inside one sentence of ``text``.

    A statement limited with "for X" ("do not use async handlers for CPU-bound work") is skipped when ``other_text`` (the
    other decision) never mentions X: it limits itself to something the other decision does not cover (H40).
    """
    hits: set[str] = set()
    other_words = {contradiction.title_stem(w) for w in _words(other_text)}
    for sentence in _SENTENCE_END.split(text.lower()):
        for match in _REPLACEMENT.finditer(sentence):
            tail = sentence[match.end():]
            found = subject & set(_words(tail))
            if found and other_text and " for " in tail:
                limit = {contradiction.title_stem(w) for w in _words(tail.rsplit(" for ", 1)[1]) if w not in _FILLER and len(w) > 1}
                if limit and not (limit & other_words):
                    continue
            hits |= found
    return hits


def _same_slot(left: str, right: str) -> bool:
    first, second = _subject_and_purpose(left), _subject_and_purpose(right)
    if not first or not second:
        return False
    return (overlap.jaccard(first[1], second[1]) >= SAME_SLOT_PURPOSE_SIMILARITY
            and not ({contradiction.family(w) for w in first[0]} & {contradiction.family(w) for w in second[0]}))


@lru_cache(maxsize=65536)
def _title_set(title: str) -> frozenset[str]:
    return frozenset(contradiction.title_stems(title))


def _most_alike(overlaps: list, new: Decision, duplicates: dict) -> list:
    """The overlaps to compare in full: all of them up to the cap, else the closest by shared title words."""
    if len(overlaps) <= MAX_COMPARED_PER_DECISION:
        return overlaps
    mine = _title_set(new.title)
    ranked = sorted(overlaps, key=lambda found: (found.decision.id not in duplicates,
                                                 -len(mine & _title_set(found.decision.title)), found.decision.id))
    return ranked[:MAX_COMPARED_PER_DECISION]


def _pair(left: Decision, right: Decision) -> frozenset[str]:
    return frozenset((left.id, right.id))


@lru_cache(maxsize=65536)
def _strong_title_words(title: str) -> frozenset[str]:
    """Title words that name a topic: no filler, no technology choice, no side of an opposite pair, nothing generic."""
    weak = contradiction.CHOICE_STEMS | {contradiction.title_stem(w) for w in _WEAK_TITLE_WORDS}
    return frozenset(word for word in contradiction.title_stems(title) if word not in weak and len(word) > 2)


def _title_skeleton(title: str) -> frozenset[str]:
    """Title words without technology choices, opposite-pair sides and negations ("Public API for partners uses REST")."""
    return frozenset(word for word in contradiction.title_stems(title) if word not in contradiction.CHOICE_STEMS)


class _TopicIndex:
    """Accepted decisions by strong title word, so a new decision finds topic neighbours without scanning them all."""

    def __init__(self, accepted: list[Decision]) -> None:
        self._accepted = accepted
        self._text: "dict[str, list[Decision]] | None" = None
        self._families: dict[str, list[Decision]] = {}
        self.words: dict[str, list[Decision]] = {}
        self.strong: dict[str, frozenset[str]] = {}
        self.skeleton: dict[frozenset[str], list[Decision]] = {}
        for item in accepted:
            strong = _strong_title_words(item.title)
            self.strong[item.id] = strong
            for word in strong:
                self.words.setdefault(word, []).append(item)
            shape = _title_skeleton(item.title)
            if len(shape) >= 2:
                self.skeleton.setdefault(shape, []).append(item)

    def _channels(self) -> "tuple[dict[str, list[Decision]], dict[str, list[Decision]]]":
        """H79: accepted decisions by topic word of title AND summary (synonyms folded) and by safeguard named in the title;
        built on first use, so a review without a path-less decision pays nothing."""
        if self._text is None:
            self._text, self._families = {}, {}
            for item in self._accepted:
                for word in semantic.topic_keys(item.title, item.summary or ""):
                    self._text.setdefault(word, []).append(item)
                for family in semantic.title_families(item.title):
                    self._families.setdefault(family, []).append(item)
        return self._text, self._families

    def neighbours(self, new: Decision, skip: set[str], min_shared: int = CROSS_PATH_MIN_SHARED,
                   limit: int = CROSS_PATH_MAX_PER_DECISION * 3) -> list[tuple[Decision, list[str], int]]:
        mine = _strong_title_words(new.title)
        counts: dict[str, int] = {}
        found: dict[str, Decision] = {}
        text_words, family_postings = self._channels()
        extra: dict[str, int] = {}
        for family in semantic.title_families(new.title):       # H79: "Recovery mode may skip signature checks" / "OTA images must be signed"
            for item in family_postings.get(family, ())[:_CROSS_PATH_MAX_POSTINGS]:
                if item.id != new.id and item.id not in skip:
                    extra[item.id] = CROSS_PATH_MIN_SHARED
                    found[item.id] = item
        if overlap.scope_less(new):                              # H79: a tag-only proposal is compared by the words of its text
            shared_text: dict[str, int] = {}
            for word in semantic.topic_keys(new.title, new.summary or ""):
                postings = text_words.get(word, ())
                if len(postings) > _CROSS_PATH_MAX_POSTINGS:
                    continue
                for item in postings:
                    if item.id != new.id and item.id not in skip:
                        shared_text[item.id] = shared_text.get(item.id, 0) + 1
                        found[item.id] = item
            for identifier, count in shared_text.items():
                if count >= semantic.TEXT_NEIGHBOUR_SHARED:
                    extra[identifier] = max(extra.get(identifier, 0), CROSS_PATH_MIN_SHARED)
        for word in mine:
            postings = self.words.get(word, ())
            if len(postings) > _CROSS_PATH_MAX_POSTINGS:
                continue
            for item in postings:
                if item.id != new.id and item.id not in skip:
                    counts[item.id] = counts.get(item.id, 0) + 1
                    found[item.id] = item
        # H49: the same title with only the technology swapped ("Internal service APIs are REST" / "... use gRPC") shares
        # words that are all generic, so the words above never meet it; the title WITHOUT its choices is the topic.
        shape = _title_skeleton(new.title)
        if len(shape) >= 2:
            for item in self.skeleton.get(shape, ())[:_CROSS_PATH_MAX_POSTINGS]:
                if item.id != new.id and item.id not in skip:
                    counts[item.id] = max(counts.get(item.id, 0), CROSS_PATH_MIN_SHARED)
                    found[item.id] = item
        for identifier, count in extra.items():
            counts[identifier] = max(counts.get(identifier, 0), count)
        ranked = sorted((identifier for identifier, count in counts.items() if count >= min_shared),
                        key=lambda identifier: (-counts[identifier], identifier))
        topic_new = semantic.topic_keys(new.title, new.summary or "")
        return [(found[i], sorted(mine & self.strong[i]) or sorted(topic_new & semantic.topic_keys(found[i].title, found[i].summary or ""))[:3]
                 or sorted(semantic.title_families(new.title) & semantic.title_families(found[i].title)), counts[i])
                for i in ranked[:limit]]


def _pair_reasons(new: Decision, other: Decision, text: str, duplicate: str | None, nested: bool = False) -> list[str]:
    """Every rule that fires for ``new`` against the accepted ``other`` (``duplicate``: "exact", "near" or None)."""
    reasons: list[str] = []
    if duplicate is not None:
        reasons.append("the titles are " + ("identical" if duplicate == "exact" else "near duplicates"))
    hits = replacement_hits(text, subject_words(other.title), _decision_text(other))
    if hits and not _domain_word_only(new, other, hits):
        reasons.append("its text uses replacement or negation language about " + ", ".join(sorted(hits)))
    # Folder strictly inside folder (api/public in api): different sub-areas, so a different technology
    # choice is not a conflict. Same path, glob, shared component or a file child still are.
    if not nested and _same_slot(new.title, other.title):
        reasons.append("both choose something for the same purpose, but different things")
    reasons.extend(contradiction.contradiction_reasons(new, other, categories=not nested))
    return reasons


def _domain_word_only(new: Decision, other: Decision, hits: set[str]) -> bool:
    """H84: the only link is ONE shared domain word that is not a technology choice ("tenant", "settlement").

    "Drop tenant_id index on events" says nothing about "Tenant quotas are enforced per plan": the two titles share
    one topic word and nothing else, and the word is not a thing one chooses between (Redis, REST). Opposite
    polarity, numbers and choices are judged by their own signals, never by this one.
    """
    if len(hits) != 1:
        return False
    word = next(iter(hits))
    if contradiction.title_stem(word) in contradiction.CHOICE_STEMS or word in contradiction.CHOICE_STEMS:
        return False
    shared = _title_set(new.title) & _title_set(other.title)
    return len(shared) == 1 and (word in shared or contradiction.title_stem(word) in shared)


def pair_reasons(new: Decision, other: Decision, nested: bool = False, duplicate: str | None = None) -> list[str]:
    """The ONE detector: why ``new`` may contradict or repeat the accepted ``other``.

    Review (``heuristic_checker``) and the propose-time hints (``overlap.find_overlaps``) both call it, so a pair that review
    will flag is a pair propose lists, with the same reasons (H71).
    """
    return _pair_reasons(new, other, _decision_text(new), duplicate, nested)


def heuristic_checker(to_check: list[Decision], accepted: list[Decision],
                      linked: set[frozenset[str]], coverage: "dict[str, Covering] | None" = None) -> list[CandidateFinding]:
    findings: list[CandidateFinding] = []
    seen: set[frozenset[str]] = set()
    left_out = 0
    topics = _TopicIndex([item for item in accepted if item.status == "accepted"])
    pool = overlap.OverlapIndex(accepted) if len(accepted) >= 30 else None     # bulk checks: not all-pairs
    # Newest first, so that a pair of two new decisions is reported from the newer one.
    for new in sorted(to_check, key=lambda item: (item.created_at, item.id), reverse=True):
        report = overlap.find_overlaps(accepted, new.scope.paths, new.title, components=new.scope.components,
                                       exclude_id=new.id, index=pool, topics=False)
        duplicates = {found.decision.id: found for found in report.duplicates}
        text = _decision_text(new)
        overlapping = {found.decision.id for found in report.overlaps}
        compared = _most_alike(report.overlaps, new, duplicates)
        left_out += len(report.overlaps) - len(compared)
        if coverage is not None and new.status == "accepted":      # AD1: the overlaps are already found; reuse them
            scanned = report.overlaps[:COVER_SCAN]       # the same cap covering_accepted applies: a repository-wide scope matches everything
            coverage[new.id] = _cover_entry(new, scanned, topics, COVER_CAP, len(report.overlaps) <= COVER_SCAN)
        for found in compared:
            other = found.decision
            key = _pair(new, other)
            if key in linked or key in seen or other.status != "accepted":
                continue
            duplicate = duplicates.get(other.id)
            nested = overlap.nested_only(new.scope.paths, new.scope.components,
                                         other.scope.paths, other.scope.components)
            reasons = _pair_reasons(new, other, text, duplicate.kind if duplicate is not None else None, nested)
            if not reasons:
                continue
            seen.add(key)
            if duplicate is not None and duplicate.kind == "exact" and new.status == "accepted":
                findings.append(CandidateFinding(
                    DUPLICATE_CODE, "error",
                    f"'{new.title}' is accepted in this change but an accepted decision with the same title "
                    f"already covers overlapping scope ({other.short_id}, {found.reason}). Supersede or deprecate "
                    f"{other.short_id} instead of recording the decision twice.", (new.id, other.id)))
                continue
            if all(overlap.is_repeat_reason(reason) for reason in reasons):
                # H58: a near-duplicate of an ACCEPTED decision is a repeat, not a "may conflict": say so
                findings.append(CandidateFinding(
                    CONFLICT_CODE, "warning",
                    f"'{new.title}' repeats accepted '{other.title}' ({other.short_id}): " + "; ".join(reasons)
                    + f"; scopes overlap ({found.reason}). The decision is already recorded, so do not record it twice: "
                    f"comment on {other.short_id} or amend it; if this changes the choice, supersede it; if it is "
                    f"really a different decision, `decigraph link {new.short_id} related_to {other.short_id} -m "
                    "\"independent: why\"` (a person who proposed neither decision; with required_triage on, this pair "
                    "blocks the merge as triage_required until someone does).", (new.id, other.id)))
                continue
            findings.append(CandidateFinding(
                CONFLICT_CODE, "warning",
                f"'{new.title}' may conflict with accepted '{other.title}' ({other.short_id}): "
                + "; ".join(reasons) + f"; scopes overlap ({found.reason}). If they conflict, run "
                f"`decigraph link {new.short_id} conflicts_with {other.short_id}`; if one replaces the other, "
                "supersede it. If they are unrelated, a person who proposed neither decision records that with "
                f"`decigraph link {new.short_id} related_to {other.short_id} -m \"independent: why\"` (with "
                "required_triage on, this pair blocks the merge as triage_required until someone does).",
                (new.id, other.id)))
        findings.extend(_cross_path_findings(new, topics, overlapping, linked, seen))
    if left_out:
        findings.append(CandidateFinding(
            COMPARE_CAPPED_CODE, "info",
            f"{left_out} candidate pair(s) were not compared in full: a decision is checked against the "
            f"{MAX_COMPARED_PER_DECISION} accepted decisions of overlapping scope whose titles are most alike (and every "
            "title duplicate). Split very large folders or components into smaller scopes to have every pair compared.", ()))
    return findings


def _cross_path_findings(new: Decision, topics: _TopicIndex, overlapping: set[str], linked: set[frozenset[str]],
                         seen: set[frozenset[str]]) -> list[CandidateFinding]:
    """Topic neighbours outside the overlapping scope (H29, H49, H57).

    * the new or the accepted decision names NO path or component (tags only, nothing: an imported ADR), or the folder and
      file names of the two scopes share a subject word ("src/orders" / "services/orders-v2"): the scope cannot say they are
      apart, so ONE shared title topic word is enough and every rule of an overlapping pair applies -> ``candidate_conflict``
      (``triage_required`` under required_triage);
    * otherwise two strong shared title words and a category/antonym/value/rejected-alternative signal ->
      ``cross_path_candidate`` (warning only).
    """
    found: list[CandidateFinding] = []
    text = _decision_text(new)
    names = overlap.scope_name_tokens(new)
    for other, shared, count in topics.neighbours(new, overlapping, min_shared=1, limit=_TOPICAL_EXAMINED):
        key = _pair(new, other)
        if key in linked or key in seen:
            continue
        blind = overlap.scope_less(new) or overlap.scope_less(other)
        linked_names = names & overlap.scope_name_tokens(other) & set(shared)
        named = bool(linked_names) and not blind
        if blind or named:
            if overlap.normalise_title(new.title) == overlap.normalise_title(other.title):
                kind = "exact"
            else:
                kind = "near" if overlap.jaccard(overlap.near_tokens(new.title), overlap.near_tokens(other.title)) >= overlap.NEAR_DUPLICATE_THRESHOLD else None
            reasons = _pair_reasons(new, other, text, kind)
            if not reasons:
                continue
            seen.add(key)
            why = ("one of them names no path or component, so its scope cannot tell them apart" if blind
                   else "their folder names share " + ", ".join(sorted(linked_names)))
            found.append(CandidateFinding(
                CONFLICT_CODE, "warning",
                f"'{new.title}' ({_paths(new)}) may conflict with accepted '{other.title}' ({other.short_id}, {_paths(other)}): "
                + "; ".join(reasons) + f"; the scopes do not overlap, but the titles share {', '.join(shared)} and {why}. If they "
                f"conflict, run `decigraph link {new.short_id} conflicts_with {other.short_id}`; if one replaces the other, "
                "supersede it. If they are unrelated, a person who proposed neither decision records that with "
                f"`decigraph link {new.short_id} related_to {other.short_id} -m \"independent: why\"` (with "
                "required_triage on, this pair blocks the merge as triage_required until someone does).", (new.id, other.id)))
        elif count >= CROSS_PATH_MIN_SHARED:
            # Parity with propose (H72): every CONTRADICTION signal propose prints for another scope (polarity included) is carried into
            # review; a plain repeat across paths stays quiet (tests/test_contradiction_recall.py). So a contradiction that was flagged at propose time cannot go silent at review time because the path differs.
            reasons = [reason for reason in contradiction.contradiction_reasons(new, other) if not overlap.is_repeat_reason(reason)]
            if not reasons:
                continue
            seen.add(key)
            found.append(CandidateFinding(
                CROSS_PATH_CODE, "warning",
                f"'{new.title}' ({_paths(new)}) may conflict with accepted '{other.title}' ({other.short_id}, {_paths(other)}): "
                + "; ".join(reasons) + f". The scopes do not overlap, but the titles share {', '.join(shared)}. If they "
                f"conflict, run `decigraph link {new.short_id} conflicts_with {other.short_id}` (or supersede); if they "
                "govern different things, no action is needed (this warning never blocks a merge).", (new.id, other.id)))
        else:
            continue
        if len(found) >= CROSS_PATH_MAX_PER_DECISION:
            break
    return found


def _paths(decision: Decision) -> str:
    shown = list(decision.scope.paths[:2]) + list(decision.scope.components[:1])
    return "paths " + ", ".join(shown) if shown else "no path"


def _off_checker(to_check, accepted, linked) -> list[CandidateFinding]:
    return []


CHECKERS: dict[str, Checker] = {"heuristic": heuristic_checker, "off": _off_checker}


def register_checker(name: str, checker: Checker) -> None:
    """Add a checker CI can select with ``candidate_check: <name>`` (config.yaml must allow the name)."""
    CHECKERS[name] = checker


def review_findings(policy, before, after, coverage: "dict[str, Covering] | None" = None) -> list[CandidateFinding]:
    """The review call site. ``before`` and ``after`` are review States (``.decisions``, ``.edges``).

    ``coverage`` (filled in) gets, for each decision accepted in this change, the other accepted decisions covering its scope or
    topic; that listing does not depend on the candidate check, so it is also made when the check is off.
    """
    checker = CHECKERS.get(getattr(policy, "candidate_check", "heuristic"))
    to_check = [item for item in after.decisions.values()
                if item.status in overlap.LIVE_STATUSES
                and (item.id not in before.decisions
                     or (item.status == "accepted" and before.decisions[item.id].status != "accepted"))]
    if checker is None or checker is _off_checker or not to_check:
        if coverage is not None and to_check:
            coverage.update(covering_accepted([i for i in to_check if i.status == "accepted"],
                                              [i for i in after.decisions.values() if i.status == "accepted"],
                                              retired=after.decisions.values(),
                                              skip=not_on_merits(getattr(after, "events", None) or [])))
        return []
    triage = bool(getattr(policy, "required_triage", False))
    accepted = [item for item in after.decisions.values() if item.status == "accepted"]
    events = list(getattr(after, "events", None) or [])
    hashes = getattr(after, "edge_hashes", None)
    latest = _latest_edge_events(events)
    linked = {_pair_of(edge) for edge in after.edges.values()
              if _resolves(edge, after.decisions, events, hashes, latest)}
    if checker is heuristic_checker:
        found = checker(to_check, accepted, linked, coverage)
    else:
        found = checker(to_check, accepted, linked)
        if coverage is not None:
            coverage.update(covering_accepted([i for i in to_check if i.status == "accepted"], accepted))
    if triage:
        ignored = _ignored_waivers(after, events, hashes, latest) if found else {}
        found = [_as_triage(item, ignored.get(frozenset(item.decision_ids))) for item in found]
    if checker is heuristic_checker:
        found += retired_findings(to_check, list(after.decisions.values()), linked, not_on_merits(events))
    if coverage is not None:
        with_retired(coverage, [i for i in to_check if i.status == "accepted"], after.decisions.values(), not_on_merits(events))
    return found


def is_proposer(decision: Decision, actor) -> bool:
    """Is the actor, or the person the actor acts for, the proposer of the decision?"""
    proposer = (decision.proposed_by or "").lower()
    principal = (decision.proposed_for or "").lower()
    if not principal and proposer.startswith("human:"):
        principal = proposer[len("human:"):]
    return proposer == actor.label() or (bool(principal) and principal == actor.principal())


def waiver_problem(relation: str, note: str, actor, decisions) -> str | None:
    """Why a link does NOT count as a triage waiver, or None when it does (or is no waiver at all).

    conflicts_with and supersedes escalate rather than waive, so any actor may record them. Every other link
    (related_to with a note, depends_on, ...) says "these two do not clash" and so needs a HUMAN who proposed neither
    decision (nor acts for either proposer), judged by the actor the journal recorded (``actor`` is None when no
    journal event backs the link).
    """
    if relation in ("conflicts_with", "supersedes"):
        return None
    if actor is None:
        return "no journal event records who made this link"
    if actor.kind != "human":
        return f"it was made by an agent ({actor.label()}); only a person can waive triage"
    if relation == "related_to" and not (note or "").strip():
        return "a related_to waiver needs a note (\"independent: why\")"
    for decision in decisions:
        if decision is not None and is_proposer(decision, actor):
            if (decision.proposed_by or "").lower() != actor.label():
                return (f"it was made by {actor.display()}, on whose behalf {decision.proposed_by} proposed "
                        f"'{decision.title}' (a sponsor counts as the proposer); someone who sponsored neither "
                        "decision has to waive the pair")
            return (f"it was made by {actor.display()}, who proposed '{decision.title}'; someone who proposed "
                    "neither decision has to waive the pair")
    return None


def pair_is_candidate(left: Decision, right: Decision) -> bool:
    """Would the candidate check flag these two as a possible conflict (whatever their status)?"""
    first, second = (left, right) if (left.created_at, left.id) >= (right.created_at, right.id) else (right, left)
    accepted = [second.model_copy(update={"status": "accepted"})]
    return bool(heuristic_checker([first], accepted, set()))


def _latest_edge_events(events) -> dict:
    """The newest event touching each edge, in one pass (a bulk waiver makes thousands of edges)."""
    latest: dict = {}
    for event in events:
        for change in event.changes:
            if change.kind == "edge":
                known = latest.get(change.record_id)
                if known is None or (event.timestamp, event.event_id) > (known.timestamp, known.event_id):
                    latest[change.record_id] = event
    return latest


def _creating_event(events, edge_id: str, latest=None):
    if latest is not None:
        return latest.get(edge_id)
    touching = [event for event in events
                if any(c.kind == "edge" and c.record_id == edge_id for c in event.changes)]
    return max(touching, key=lambda event: (event.timestamp, event.event_id), default=None)


def _resolves(edge, decisions=None, events=None, edge_hashes=None, latest=None) -> bool:
    """Does this link settle a candidate pair? conflicts_with and supersedes always do; every other link is a WAIVER
    and counts only when ``waiver_problem`` finds nothing wrong with the journaled actor (H25) and the edge file is
    the one that event wrote (H26)."""
    return _ignored_reason(edge, decisions, events, edge_hashes, latest) is None


def _ignored_reason(edge, decisions=None, events=None, edge_hashes=None, latest=None) -> str | None:
    """None when the link settles its pair, else why it does not."""
    relation = edge.relation.value
    if relation in ("conflicts_with", "supersedes"):
        return None
    event = _creating_event(events or [], edge.edge_id, latest)
    change = next((c for c in event.changes if c.kind == "edge" and c.record_id == edge.edge_id), None) if event else None
    if change is None or change.change == "deleted":
        return "no journal event records who made this link"
    if change.after_hash is not None and edge_hashes and edge_hashes.get(edge.edge_id) not in (None, change.after_hash):
        return "the link file does not match what the journal recorded"
    if edge.created_by is not None and edge.created_by.lower() != event.actor.label():
        return "the link file names a different person than the journal event"
    decisions = decisions or {}
    ends = (decisions.get(edge.source_id), decisions.get(edge.target_id))
    return waiver_problem(relation, edge.note, event.actor, ends)


def _ignored_waivers(after, events, hashes, latest) -> dict[frozenset[str], str]:
    """pair -> why an existing link between them does not settle it (a person who looked at the pair and linked it
    should be told, not left to guess)."""
    found: dict[frozenset[str], str] = {}
    for edge in after.edges.values():
        why = _ignored_reason(edge, after.decisions, events, hashes, latest)
        if why:
            found.setdefault(_pair_of(edge), why)
    return found


def _as_triage(item: CandidateFinding, ignored: str | None = None) -> CandidateFinding:
    """Under required_triage an unresolved candidate conflict is an error until the pair is linked."""
    if item.code != CONFLICT_CODE:
        return item
    already = (f" The pair is already linked, but that link does NOT count as a triage waiver: {ignored}." if ignored else "")
    return CandidateFinding(
        TRIAGE_CODE, "error",
        "required_triage is on, so this pair blocks the merge until it is triaged: " + item.message + already
        + " Resolve it with a link (conflicts_with, supersedes, or `decigraph link A related_to B -m \"independent: why\"`).",
        item.decision_ids)


RETIRED_STATUSES = ("rejected", "superseded", "deprecated")
REVIVE_MIN_SHARED = 2          # strong title words a paraphrase must share with the retired decision
REVIVE_PER_DECISION = 3
_RETIRED_POSTINGS_MAX = 60


_LEADING_NEGATIONS = frozenset(contradiction.NEGATIONS) | {"stop", "ban", "forbid", "disable"}


def _negated_title(title: str) -> bool:
    """The title opens with a negation ("Do not allow ...", "Never ..."); a "without" later on is a qualifier."""
    return bool(set(contradiction._tokens(contradiction._normalise(title))[:3]) & _LEADING_NEGATIONS)


REVIVE_MIN_SHARED_TEXT = 3     # topic words (title + summary) a paraphrase with other title words must share
REVIVE_SAME_SUMMARY = 0.8      # summaries this alike (and at least two topic words long) are the same decision in other words
_TRAILING_DOUBLE = re.compile(r"(.)\1$")


def _loose(word: str) -> str:
    """logg/log, lin/line, formatt/format: the stemmer is crude, so fold a doubled last letter and a trailing e."""
    return _TRAILING_DOUBLE.sub(r"\1", word).rstrip("e") or word


# AF2: other words for one thing, folded to a shared word BEFORE the stemmer so a paraphrase ("2FA" for "two-factor login", "message
# bus" for Kafka, "toggles" for "feature flags") shares topic words with the retired decision. Revival only: the contradiction
# lexicon is untouched. A name that stands for a wider idea ("redis" is an in-memory store) keeps its own word AND adds the idea.
_REVIVAL_FOLD = tuple((re.compile(pattern), replacement) for pattern, replacement in (
    (r"\b(?:two|2|multi)[- ]?factors?(?:[- ](?:authentication|auth))?\b|\b2fa\b|\bmfa\b|\bsecond factor\b", " twofactor "),
    (r"\bfeature[- ](?:flags?|toggles?)\b|\btoggles?\b", " featureflag "),
    (r"\bmono[- ]?repos?\b|\b(?:single|one) (?:git )?repositor(?:y|ies)\b", " monorepo "),
    (r"\brate[- ]?limit\w*\b|\bthrottl\w*\b", " ratelimit "),
    (r"\b(?:message|event) (?:bus|broker|backbone)\b|\bevent[- ]stream\w*\b|\bdurable log\b|\bcommit log\b|\bpub/?sub\b",
     " eventstream "),
    (r"\bkafka\b", " kafka eventstream "),
    (r"\bin[- ]memory (?:key[- ]value )?(?:store|cache|database|data store)\b", " inmemorystore "),
    (r"\bredis\b", " redis inmemorystore "),
    (r"\b(?:protobuf|protocol buffers?)\b", " protobuf rpc grpc "),
    (r"\bgrpc\b", " grpc rpc "),
    (r"\bcheck[- ]?outs?\b", " checkout "),
    (r"\b(?:log|sign)[- ]?(?:in|on)\b|\blogins?\b|\bsign[- ]?ins?\b|\bauthenticat\w*\b", " login "),
    (r"\boauth[- ]?2\b", " oauth2 "),
    (r"\bsemantic versioning\b|\bsem[- ]?ver\b", " semver "),
    (r"\b(?:catalogue|catalogues)\b", " catalog "),
    (r"\be-mail\w*\b|\bemail\w*\b", " mail "),
    (r"\b(?:erased|removed|purged|deleted)\b|\bsoft[- ]delete\w*\b", " delete "),
    (r"\b(?:rotat\w+|replac\w+|swap\w*|renew\w*)\b(?= (?:\w+ ){0,3}(?:every|each|per)\b)|\b(?:rotat\w+|swap\w*|renew\w*)\b", " rotate "),
    (r"\b(?:adopt|choose|select|pick|standardi[sz]e on|go with|power|powered by)\b", " use "),
    (r"\b(?:persist|persisted|keep|keeps|kept|save|saved|hold|holds|held|put|stored)\b", " store "),
    (r"\b(?:quarterly)\b", " every 90 days "),
    (r"\b(?:docker )?k8s\b", " kubernetes "),
    (r"\bmongo\b", " mongodb "),
    (r"\b(?:dynamo)\b", " dynamodb "),
    (r"\b(?:postgres|pg)\b", " postgresql "),
    (r"\b(?:json web tokens?)\b", " jwt "),
    (r"\b(?:content delivery network)\b", " cdn "),
    (r"\b(?:code review|peer review|reviewed)\b|\bpull request\b", " review "),
))


@lru_cache(maxsize=65536)
def _fold(text: str) -> str:
    text = text.lower()
    for pattern, replacement in _REVIVAL_FOLD:
        text = pattern.sub(replacement, text)
    return text


@lru_cache(maxsize=65536)
def _text_words(text: str) -> frozenset[str]:
    """Topic words of a free text (a summary): stems without filler or generic words, technology names KEPT (JSON is the topic of
    a logging decision), folded by ``_loose`` and by ``_fold`` (other words for the same thing)."""
    weak = {contradiction.title_stem(w) for w in _WEAK_TITLE_WORDS}
    return frozenset(_loose(word) for word in contradiction.title_stems(_fold(text)) if word not in weak and len(word) > 2)


@lru_cache(maxsize=65536)
def _revival_strong(title: str) -> frozenset[str]:
    """``_strong_title_words`` of the folded title: the words a paraphrase has to share."""
    return _strong_title_words(_fold(title))


_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")


@lru_cache(maxsize=65536)
def _numbers(text: str) -> frozenset[str]:
    return frozenset(match.group(0).replace(",", "").rstrip(".") for match in _NUMBER.finditer(text))


@lru_cache(maxsize=65536)
def _revival_words(title: str, summary: str) -> frozenset[str]:
    return _text_words(title) | _text_words(summary)


def revival_words(decision: Decision) -> frozenset[str]:
    return _revival_words(decision.title, getattr(decision, "summary", "") or "")


_CONCEPT_TOKENS = ("twofactor featureflag monorepo ratelimit eventstream inmemorystore rpc grpc protobuf checkout oauth2 semver delete "
                   "rotate mongodb kubernetes postgresql dynamodb jwt cdn").split()
_CHOICE_WORDS = frozenset(contradiction._MEMBER_STEMS) | {contradiction.title_stem(word) for word in _CONCEPT_TOKENS}


@lru_cache(maxsize=65536)
def _choice_stems(title: str) -> frozenset[str]:
    """The technology or choice words of a (folded) title: what was actually chosen or dropped ("Elasticsearch", "RabbitMQ")."""
    return frozenset(word for word in contradiction.title_stems(_fold(title)) if word in _CHOICE_WORDS)


@lru_cache(maxsize=65536)
def _all_stems(title: str, summary: str) -> frozenset[str]:
    return frozenset(contradiction.title_stems(_fold(title + ". " + summary)))


def _choice_dropped(new: Decision, earlier: Decision) -> bool:
    """The retired decision names a choice and the new one never mentions it (same topic words, another subject: "Elasticsearch for
    product search" retired, "Product search shows 20 items" proposed)."""
    chosen = _choice_stems(earlier.title)
    return bool(chosen) and not chosen & _all_stems(new.title, getattr(new, "summary", "") or "")


def is_revival(new: Decision, earlier: Decision, shared: int | None = None) -> bool:
    """Does ``new`` bring back the retired decision ``earlier``: its title again, or the same topic in other words (an overlapping
    scope, at least two strong title words in common, the same stance, and nothing that contradicts it)."""
    if new.id == earlier.id:
        return False
    tokens, theirs = _title_set(new.title), _title_set(earlier.title)
    if _negated_title(new.title) != _negated_title(earlier.title):
        return False                # a proposal that says the opposite of a retired one agrees with the retirement
    first, second = _numbers(new.title + " " + (getattr(new, "summary", "") or "")), _numbers(
        earlier.title + " " + (getattr(earlier, "summary", "") or ""))
    different_value = bool(first and second and not first & second)    # "50,000 per transaction" vs "40,000 per day": another rule
    if overlap.normalise_title(new.title) == overlap.normalise_title(earlier.title):
        return True
    if not different_value and (overlap.jaccard(tokens, theirs) >= overlap.NEAR_DUPLICATE_THRESHOLD or (tokens and tokens == theirs)
                                or max(overlap.jaccard(overlap.title_tokens(new.title), overlap.title_tokens(earlier.title)),
                                       overlap.jaccard(tokens, theirs)) >= overlap.NEAR_DUPLICATE_THRESHOLD):
        return True                 # the same title (also what propose called a near-duplicate): one detector for both
    if different_value or _choice_dropped(new, earlier):
        return False
    mine, other = _revival_strong(new.title), _revival_strong(earlier.title)
    common = len(mine & other) if shared is None else shared
    smaller = min(len(mine), len(other)) or 1
    corroborated = common >= 3 or common / smaller >= 0.75 or len(revival_words(new) & revival_words(earlier)) >= REVIVE_MIN_SHARED_TEXT
    if common < REVIVE_MIN_SHARED or (common / smaller < 0.5 and common < 3) or not corroborated:   # two shared words alone are noise (R9 r7)
        # H73: other title words, same topic: the summary says the same thing, or title + summary share most of their topic words
        mine_text, other_text = _text_words(getattr(new, "summary", "") or ""), _text_words(getattr(earlier, "summary", "") or "")
        same_summary = len(mine_text) >= 2 and len(other_text) >= 2 and overlap.jaccard(mine_text, other_text) >= REVIVE_SAME_SUMMARY
        mine_all, other_all = revival_words(new), revival_words(earlier)
        together = len(mine_all & other_all)
        # the same named choice (PostgreSQL, Kafka, a concept like two-factor) about the same subject word is enough with one word less
        same_choice = (len(mine & other) >= 1 and together >= REVIVE_MIN_SHARED_TEXT - 1
                       and bool(_choice_stems(earlier.title) & _all_stems(new.title, getattr(new, "summary", "") or "")))
        if not (same_summary or ((together >= REVIVE_MIN_SHARED_TEXT or same_choice)
                                 and together / (min(len(mine_all), len(other_all)) or 1) >= 0.6)):
            return False
    if not (overlap.scope_less(new) or overlap.scope_less(earlier)
            or overlap.scopes_overlap(new.scope.paths, new.scope.components, earlier.scope.paths, earlier.scope.components)):
        return False
    return all(overlap.is_repeat_reason(reason) for reason in contradiction.contradiction_reasons(new, earlier))     # not a contradiction


def _retired_postings(old: list[Decision]) -> dict[str, list[Decision]]:
    postings: dict[str, list[Decision]] = {}
    for item in old:
        for word in revival_words(item) | _revival_strong(item.title):
            postings.setdefault(word, []).append(item)
    return postings


_CLASS_NOTE = re.compile(r"^\s*\[class:\s*(duplicate|withdrawn|merits)\s*\]", re.IGNORECASE)
NOT_ON_MERITS = ("duplicate", "withdrawn")


def retire_class(note: str) -> str:
    """The class a ``reject`` note records: ``[class: duplicate]`` / ``[class: withdrawn]`` (set by ``reject --duplicate-of ID`` /
    ``--withdrawn``), else ``merits`` (a plain free-text reason)."""
    found = _CLASS_NOTE.match(note or "")
    return found.group(1).lower() if found else "merits"


def not_on_merits(events: Iterable) -> frozenset[str]:
    """Ids of decisions whose (latest) rejection was a duplicate or a withdrawal: nobody decided against the IDEA, so a later
    proposal of the same thing is not a revival of a retired choice."""
    latest: dict[str, str] = {}
    for event in events:
        if event.action == "reject" and event.decision_ids:
            latest[event.decision_ids[0]] = retire_class(event.note)
    return frozenset(identifier for identifier, kind in latest.items() if kind in NOT_ON_MERITS)


def _revival_counts(new, old, postings) -> "tuple[dict[str, int], dict[str, Decision]]":
    """Retired decisions sharing topic words with ``new`` (id -> number of shared words) and the decisions themselves."""
    mine = revival_words(new) | _revival_strong(new.title)
    tokens = _title_set(new.title)
    counts: dict[str, int] = {}
    found: dict[str, Decision] = {}
    for word in mine:
        posting = postings.get(word, ())
        if len(posting) > _RETIRED_POSTINGS_MAX:
            continue
        for item in posting:
            counts[item.id] = counts.get(item.id, 0) + 1
            found[item.id] = item
    for item in old:        # an exact or near-identical title needs no shared strong word (every word may be generic)
        if item.id not in found and len(old) <= _RETIRED_POSTINGS_MAX and tokens and tokens == _title_set(item.title):
            counts[item.id], found[item.id] = REVIVE_MIN_SHARED, item
    return counts, found


def revival_candidate_ids(new, old, limit: int = 30) -> list[str]:
    """Ids of the retired decisions (``old``: anything with id, title and summary) that share enough words with ``new`` to be worth
    reading in full; ``revived_decisions`` then decides. A cheap pre-selection from the metadata index for ``propose``."""
    counts, _ = _revival_counts(new, old, _retired_postings(old))
    return sorted(counts, key=lambda i: (-counts[i], i))[:limit]


def revived_decisions(new: Decision, old: list[Decision], postings: dict[str, list[Decision]],
                      linked: "set[frozenset[str]] | frozenset" = frozenset(), limit: int = REVIVE_PER_DECISION,
                      skip: "frozenset[str] | set[str]" = frozenset()) -> list[Decision]:
    """The retired decisions ``new`` brings back, most alike first (found through the words index, not by scanning ``old``).
    This is THE revival detector: ``propose`` and ``review`` both call it. ``skip`` names rejections that were no decision against
    the idea (duplicate, withdrawn)."""
    counts, found = _revival_counts(new, old, postings)
    result: list[Decision] = []
    for identifier in sorted(counts, key=lambda i: (-counts[i], i)):
        earlier = found[identifier]
        if earlier.id == new.id or frozenset((new.id, earlier.id)) in linked or len(result) >= limit or earlier.id in skip:
            continue
        if is_revival(new, earlier):
            result.append(earlier)
    return result


def retired_findings(to_check: list[Decision], everything: list[Decision],
                     linked: set[frozenset[str]], skip: "frozenset[str]" = frozenset()) -> list[CandidateFinding]:
    """New decisions that revive a RETIRED one (rejected, superseded, deprecated): its title again, or the same topic in
    other words (title and summary) in an overlapping scope. The retired decision is looked up through its topic words,
    so the cost does not grow with the number of retired decisions."""
    old = [item for item in everything if item.status in RETIRED_STATUSES]
    if not old:
        return []
    postings = _retired_postings(old)
    findings = []
    for new in sorted(to_check, key=lambda item: (item.created_at, item.id)):
        for earlier in revived_decisions(new, old, postings, linked, skip=skip):
            how = {"rejected": "was rejected", "superseded": "was superseded", "deprecated": "was deprecated"}[earlier.status]
            findings.append(CandidateFinding(
                REVIVES_CODE, "warning",
                f"'{new.title}' revives a retired decision: '{earlier.title}' ({earlier.short_id}) {how}. "
                f"Read why (`decigraph show {earlier.short_id}`) before bringing the choice back; if the situation changed, say so "
                f"in the new decision and link it (`decigraph link {new.short_id} related_to {earlier.short_id} -m \"why now\"`).",
                (new.id, earlier.id)))
    return findings


# ---------------------------------------------------------------- "read these before signing" (AD1)
# Contradiction detection is a word-level heuristic and misses most real wording (see contradiction.py). This does not depend on it:
# for a decision being accepted it names the OTHER accepted decisions that cover the same path, component or topic, so a person reads them.
COVER_CAP = 5            # lines per decision; the rest is a count
COVER_SCAN = 300         # scope candidates examined per decision (a repository-wide scope matches everything)


@dataclass(frozen=True)
class Covering:
    decision: Decision
    covered_by: tuple[tuple[Decision, str], ...]       # (accepted decision, why it is listed), at most COVER_CAP
    total: int                                        # every accepted decision found, before the cap
    complete: bool = True                             # False when the scan stopped early (total is then "at least")


def _rank_by_topic(new: Decision, rows: dict[str, list], cap: int) -> list[list]:
    """The ``cap`` covering rows that share most of the NEW decision's wording, rare words counting more: in a folder with 36
    decisions that all say "refund", the one that says "original payment method" is the one that matters. Title and summary
    words are used (technology names too); a word every row has carries no weight. Rows sharing no word keep the scope order."""
    mine = revival_words(new)
    common: dict[str, frozenset[str]] = {}
    frequency: dict[str, int] = {}
    for key, row in rows.items():
        found = revival_words(row[0]) & mine
        if found:
            common[key] = found
            for word in found:
                frequency[word] = frequency.get(word, 0) + 1
    size = len(rows) + 1
    weight = {word: math.log(size / (1 + count)) + 0.5 for word, count in frequency.items()}

    def order(row: list) -> tuple:
        found = common.get(row[0].id)
        score = round(sum(weight[word] for word in found), 3) if found else 0.0
        return (-score, row[3], not row[1].startswith("same scope"), -row[2], row[0].short_id)

    return heapq.nsmallest(cap, rows.values(), key=order)


def _cover_entry(new: Decision, scope_hits, topics: "_TopicIndex | None", cap: int, complete: bool = True) -> Covering:
    mine = _strong_title_words(new.title)
    rows: dict[str, list] = {}
    for found in scope_hits:
        other = found.decision
        if other.id == new.id or other.status != "accepted":
            continue
        nested = overlap.nested_only(new.scope.paths, new.scope.components, other.scope.paths, other.scope.components)
        shared = len(mine & _strong_title_words(other.title))
        rows[other.id] = [other, f"same scope ({found.reason})", shared, nested]
    if topics is not None:
        for other, words, _count in topics.neighbours(new, set(rows), min_shared=1 if overlap.scope_less(new) else CROSS_PATH_MIN_SHARED, limit=cap * 4):
            if other.id != new.id and other.status == "accepted":
                rows[other.id] = [other, "same topic (" + ", ".join(words[:3]) + ")", len(words), False]
    ranked = _rank_by_topic(new, rows, cap)
    return Covering(new, tuple((row[0], row[1]) for row in ranked), len(rows), complete)


def retired_rows(new: Decision, old: list[Decision], postings: dict[str, list[Decision]],
                 skip: "frozenset[str]" = frozenset()) -> list[tuple[Decision, str]]:
    return [(earlier, f"RETIRED, {earlier.status}: the same topic was dropped before; read why with `decigraph show {earlier.short_id}`")
            for earlier in revived_decisions(new, old, postings, skip=skip)]


def with_retired(entries: dict[str, Covering], targets: list[Decision], everything: Iterable[Decision],
                 skip: "frozenset[str]" = frozenset()) -> None:
    """Put the retired decisions a target revives at the top of its covering list, marked as retired (``entries`` is updated)."""
    old = [item for item in everything if item.status in RETIRED_STATUSES]
    if not old:
        return
    postings = _retired_postings(old)
    for new in targets:
        extra = retired_rows(new, old, postings, skip)
        if not extra:
            continue
        entry = entries.get(new.id) or Covering(new, (), 0, True)
        entries[new.id] = Covering(new, tuple(extra) + entry.covered_by, entry.total + len(extra), entry.complete)


def covering_accepted(targets: list[Decision], accepted: list[Decision], cap: int = COVER_CAP,
                      retired: Iterable[Decision] = (), skip: "frozenset[str]" = frozenset()) -> dict[str, Covering]:
    """For each target the other accepted decisions that cover its path, component or topic (one pass over an index), ranked by
    how much wording they share with the target; with ``retired`` also the rejected/deprecated/superseded decisions it revives."""
    pool = overlap.OverlapIndex(accepted)
    topics = _TopicIndex([item for item in accepted if item.status == "accepted"])
    result: dict[str, Covering] = {}
    for new in targets:
        _, near = pool.pool(new.scope.paths, new.scope.components, (), 1.0)
        hits, complete = [], True
        for identifier in sorted(near):
            other = pool.items[identifier]
            if other.id == new.id or other.status != "accepted":
                continue
            if len(hits) >= COVER_SCAN:
                complete = False
                break
            reason = overlap.scopes_overlap(new.scope.paths, new.scope.components, other.scope.paths, other.scope.components)
            if reason:
                hits.append(overlap.Overlap(other, reason))
        result[new.id] = _cover_entry(new, hits, topics, cap, complete)
    retired = list(retired)
    if retired:
        with_retired(result, targets, retired, skip)
    return result


def cover_lines(entry: Covering, indent: str = "  ") -> list[str]:
    lines = [f"{indent}{other.short_id}  {other.title}  ({why})" for other, why in entry.covered_by]
    if entry.total > len(entry.covered_by):
        more = entry.total - len(entry.covered_by)
        lines.append(f"{indent}... and {more}{'' if entry.complete else '+'} more (`decigraph why <path>` lists them all)")
    return lines


def cover_json(entry: Covering) -> list[dict]:
    return [{"id": other.id, "short_id": other.short_id, "title": other.title, "why": why} for other, why in entry.covered_by]


def _pair_of(edge) -> frozenset[str]:
    return frozenset((edge.source_id, edge.target_id))


def pairs(findings: Iterable[CandidateFinding]) -> set[frozenset[str]]:
    return {frozenset(item.decision_ids) for item in findings}

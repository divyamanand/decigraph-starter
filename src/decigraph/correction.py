"""Typo and wording corrections of accepted decisions (``decigraph correct``).

An accepted decision's text is fixed; the one exception is a journaled ``correct`` event written by a person
the policy lets decide on it. The event's note carries a binding to the exact change:

    <reason> [correct fields=summary,title old=sha256:... new=sha256:...]

``old`` and ``new`` are ``Decision.text_digest()`` before and after. ``decigraph review`` accepts a text change
on an accepted decision only when a chain of such events leads from the base's digest to the head's digest.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

CORRECTABLE_FIELDS = ("title", "summary", "rationale", "context")
_BINDING = re.compile(r"\[correct fields=([a-z,]+) old=(sha256:[0-9a-f]{64}) new=(sha256:[0-9a-f]{64})\]\s*$")


def binding_note(reason: str, fields: list[str], old_digest: str, new_digest: str) -> str:
    return f"{reason.strip()} [correct fields={','.join(sorted(fields))} old={old_digest} new={new_digest}]"


def parse_binding(note: str) -> tuple[frozenset[str], str, str] | None:
    """(fields, old digest, new digest) from a correct event's note, or None when the note carries no binding."""
    match = _BINDING.search(note or "")
    if match is None:
        return None
    fields = frozenset(match.group(1).split(","))
    if not fields <= set(CORRECTABLE_FIELDS):
        return None
    return fields, match.group(2), match.group(3)


# ---------------------------------------------------------------------------------------------------------------
# Guardrails (H24). A correction is for typos. Its size and what it changes decide how much friction it gets:
#   * pure typo     (small, no meaning signal)      one approver, as before; review shows old and new text
#   * guarded       (larger than TYPO_FRACTION, or a meaning signal)
#                                                    the decision goes back to proposed and a SECOND person must
#                                                    approve; review warns (inside --fail-on tamper)
#   * refused       (more than REFUSE_FRACTION of a field rewritten)
#                                                    `correct` refuses and says to supersede; review errors
# Size is a normalised edit distance per changed field: characters inserted, deleted or replaced / length of the
# longer text (difflib opcodes, so deterministic). Up to ABSOLUTE_TYPO_CHARS changed characters always count as small.
# ---------------------------------------------------------------------------------------------------------------
TYPO_FRACTION = 0.10
REFUSE_FRACTION = 0.50
ABSOLUTE_TYPO_CHARS = 3
_WORD = re.compile(r"[A-Za-z0-9_']+|[^\sA-Za-z0-9_']")
# H42: words that carry no decision content; adding or removing them (or changing case, punctuation, whitespace)
# is typo-class.
# H54: prepositions and conjunctions count too (in, on, at, to, for, with, by, from, and, or, but, as, that, this, it).
_STOPWORDS = frozenset({"the", "a", "an", "is", "are", "was", "were", "be", "been", "of",
                        "in", "on", "at", "to", "for", "with", "by", "from", "and", "or", "but", "as",
                        "that", "this", "it"})
# H66: swapping one joining word for another (and/or, in/at, to/from, before/after, with/without, if/unless) changes
# what the sentence says; only ADDING or REMOVING stopwords is wording.
_JOINING = frozenset({"and", "or", "in", "at", "on", "to", "from", "before", "after", "with", "without", "if",
                      "unless", "for", "by", "but", "into", "onto", "over", "under", "until", "while", "than"})
_CORE = re.compile(r"[A-Za-z0-9_']+")
_NEGATIONS = frozenset({"not", "no", "never", "without", "cannot", "dont", "doesnt", "wont", "isnt", "arent",
                        "nor", "neither", "none", "nothing", "nobody", "forbid", "forbidden", "disallow"})
_NEGATING_PREFIXES = ("non", "dis", "anti", "mis", "un", "in", "im", "il", "ir", "de", "a")


@dataclass(frozen=True)
class FieldChange:
    name: str
    old: str
    new: str
    fraction: float                 # characters changed / longer text, 0..1 (case, punctuation, stopwords ignored)
    raw_fraction: float = 0.0       # the same on the exact text


@dataclass(frozen=True)
class Assessment:
    changes: tuple[FieldChange, ...] = ()
    signals: tuple[str, ...] = ()   # reasons the meaning may have changed (empty for a plain typo fix)

    @property
    def fraction(self) -> float:
        return max((change.fraction for change in self.changes), default=0.0)

    @property
    def changed_chars(self) -> int:
        return max((round(change.fraction * max(len(change.old), len(change.new))) for change in self.changes),
                   default=0)

    @property
    def small(self) -> bool:
        return all(change.fraction <= TYPO_FRACTION
                   or round(change.fraction * max(len(change.old), len(change.new))) <= ABSOLUTE_TYPO_CHARS
                   for change in self.changes)

    @property
    def refused(self) -> bool:
        return any(change.fraction > REFUSE_FRACTION
                   and round(change.fraction * max(len(change.old), len(change.new))) > ABSOLUTE_TYPO_CHARS
                   for change in self.changes)

    @property
    def guarded(self) -> bool:
        """Needs a second approver: not a plain typo fix."""
        return bool(self.signals) or not self.small or self.refused

    def describe(self) -> str:
        parts = [f"{change.name} {change.fraction:.0%}" for change in self.changes]
        return "changed text: " + ", ".join(parts) if parts else "no text change"

    def triggers(self) -> list[str]:
        """Exactly which rule(s) made this a guarded or refused change (empty for a typo-class edit)."""
        found = list(self.signals)
        for change in self.changes:
            chars = round(change.fraction * max(len(change.old), len(change.new)))
            if change.fraction > TYPO_FRACTION and chars > ABSOLUTE_TYPO_CHARS:
                found.append(f"{change.name}: {change.fraction:.0%} of the text changed (typo limit "
                             f"{TYPO_FRACTION:.0%} or {ABSOLUTE_TYPO_CHARS} characters)")
        return found


def core_words(text: str, drop_stopwords: bool = True) -> list[str]:
    """Lower-cased words: case, punctuation and whitespace dropped, and (by default) article/stopwords too."""
    words = [w.lower() for w in _CORE.findall(text or "")]
    return [w for w in words if w not in _STOPWORDS] if drop_stopwords else words


def edit_fraction(old: str, new: str) -> float:
    """Normalised edit distance: characters inserted, deleted or replaced, divided by the longer length."""
    if old == new:
        return 0.0
    longest = max(len(old), len(new)) or 1
    changed = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            changed += max(i2 - i1, j2 - j1)
    return min(1.0, changed / longest)


def _osa(first: str, second: str) -> int:
    """Edit distance counting an adjacent swap as one edit."""
    rows = [[0] * (len(second) + 1) for _ in range(len(first) + 1)]
    for i in range(len(first) + 1):
        rows[i][0] = i
    for j in range(len(second) + 1):
        rows[0][j] = j
    for i in range(1, len(first) + 1):
        for j in range(1, len(second) + 1):
            cost = first[i - 1] != second[j - 1]
            rows[i][j] = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and first[i - 1] == second[j - 2] and first[i - 2] == second[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[-1][-1]


def _negation_flip(first: str, second: str) -> bool:
    """One word is the other with a negating prefix (sync/async, able/unable, like/dislike)."""
    short, long_ = sorted((first, second), key=len)
    return any(long_ == prefix + short for prefix in _NEGATING_PREFIXES) and len(short) >= 3


def _subsequence(short: str, long_: str) -> bool:
    letters = iter(long_)
    return all(char in letters for char in short)


def is_abbreviation(first: str, second: str) -> bool:
    """One word is a plain abbreviation of the other (val/validation, cfg/config, db/database, auth/authentication).

    The short word is a prefix of the long one, or its letters appear in order starting with the same letter; the
    long word is at least three letters and 1.8 times longer (so fast/faster is a different word). Stopwords, negations and words with digits never count, so
    ``no``/``normal`` or ``sync``/``async`` are not abbreviations.
    """
    short, long_ = sorted((first.lower(), second.lower()), key=len)
    if (len(short) < 2 or len(long_) < len(short) + 3 or len(long_) < 1.8 * len(short) or short == long_
            or any(char.isdigit() for char in short + long_)
            or short in _STOPWORDS or long_ in _STOPWORDS
            or short.replace("'", "") in _NEGATIONS or long_.replace("'", "") in _NEGATIONS
            or _negation_flip(short, long_)):
        return False
    if long_.startswith(short):
        return len(short) >= 3 or len(long_) >= 6
    return short[0] == long_[0] and _subsequence(short, long_) and (len(short) >= 3 or len(long_) >= 6)


def _typo_like(first: str, second: str) -> bool:
    a, b = first.lower(), second.lower()
    if a == b:
        return True
    if any(char.isdigit() for char in a + b) or _negation_flip(a, b):
        return False
    if is_abbreviation(a, b):
        return True
    longest = max(len(a), len(b))
    distance = _osa(a, b)
    return longest >= 3 and (distance <= 1 or (longest >= 8 and distance <= 2))


def _word_signals(old: str, new: str) -> list[str]:
    old_words, new_words = core_words(old, False), core_words(new, False)
    signals: list[str] = []
    added = removed = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old_words, new_words, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        gone, came = old_words[i1:i2], new_words[j1:j2]
        swapped = ([f"a joining word was swapped ({a} -> {b})" for a, b in zip(gone, came)
                    if a.lower() != b.lower() and a.lower() in _JOINING and b.lower() in _JOINING]
                   if tag == "replace" and len(gone) == len(came) else [])
        signals += swapped
        if not (tag == "replace" and len(gone) == len(came)):
            gone, came = [w for w in gone if w not in _STOPWORDS], [w for w in came if w not in _STOPWORDS]
            if not gone and not came:
                continue                    # only articles/stopwords were added or removed
            tag = "replace" if gone and came else tag
        pairs = list(zip(gone, came)) if tag == "replace" and len(gone) == len(came) else []
        for left, right in pairs:
            if left in _STOPWORDS and right in _STOPWORDS:
                continue
            if left.lower() in _JOINING and right.lower() in _JOINING:
                continue            # reported above as a swapped joining word
            if any(ch.isdigit() for ch in left + right):
                signals.append(f"a number changed ({left} -> {right})")
            elif _negation_flip(left.lower(), right.lower()):
                signals.append(f"a word was negated or un-negated ({left} -> {right})")
            elif not _typo_like(left, right):
                signals.append(f"a word was replaced by a different word ({left} -> {right})")
        if not pairs:
            added += len(came)
            removed += len(gone)
            for word in gone + came:
                if any(ch.isdigit() for ch in word):
                    signals.append(f"a number was added or removed ({word})")
        for word in gone + came:
            if word.lower().replace("'", "") in _NEGATIONS:
                signals.append(f"a negation was added or removed ({word})")
        if tag in ("insert", "delete"):
            signals.append(f"a content word was {'added' if tag == 'insert' else 'removed'} "
                           f"({' '.join(gone + came)})")
    if added + removed > 2:
        signals.append(f"{added} word(s) added and {removed} removed")
    return list(dict.fromkeys(signals))


def _folded(before: str, after: str, drop_stopwords: bool) -> tuple[str, str]:
    """The core words of both texts, with each abbreviation expanded (or shortened) to match the other side, so a
    ``val`` -> ``validation`` edit is not counted as seven rewritten characters."""
    old_words, new_words = core_words(before, drop_stopwords), core_words(after, drop_stopwords)
    folded = list(old_words)
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old_words, new_words, autojunk=False).get_opcodes():
        if tag == "replace" and i2 - i1 == j2 - j1:
            for offset in range(i2 - i1):
                if is_abbreviation(old_words[i1 + offset], new_words[j1 + offset]):
                    folded[i1 + offset] = new_words[j1 + offset]
    return " ".join(folded), " ".join(new_words)


def assess(old, new) -> Assessment:
    """Size and meaning signals of the change from decision ``old`` to ``new`` (title, summary, rationale, context)."""
    changes: list[FieldChange] = []
    signals: list[str] = []
    for name in CORRECTABLE_FIELDS:
        before, after = getattr(old, name) or "", getattr(new, name) or ""
        if before == after:
            continue
        fraction = min(edit_fraction(*_folded(before, after, True)), edit_fraction(*_folded(before, after, False)))
        changes.append(FieldChange(name, before, after, fraction, edit_fraction(before, after)))
        signals += [f"{name}: {item}" for item in _word_signals(before, after)]
    return Assessment(tuple(changes), tuple(signals))


def advice_to_supersede(assessment: Assessment) -> str:
    big = [f"{c.name} ({c.fraction:.0%} rewritten)" for c in assessment.changes
           if c.fraction > REFUSE_FRACTION and round(c.fraction * max(len(c.old), len(c.new))) > ABSOLUTE_TYPO_CHARS]
    return (f"Refused: this is too large to be a correction: {', '.join(big) or assessment.describe()}; more than "
            f"{REFUSE_FRACTION:.0%} of a field is rewritten (case, punctuation and articles are not counted). "
            "Corrections are for typos and wording. To proceed, supersede the decision with a new one "
            "(decigraph supersede).")

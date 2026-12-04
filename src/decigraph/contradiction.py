"""Deterministic contradiction signals between two decisions' wording (no LLM, no network, standard library).

``contradiction_reasons(new, other)`` returns human-readable reasons why two decisions look as if they
disagree; an empty list means "no signal". It is a word-level heuristic. It is a prompt for a person to
triage (``decigraph link A conflicts_with B``, supersede, or link as related with a note), never proof.

Signals (a pair may fire several)
---------------------------------
polarity    One sentence is negated (never, not, no, without, avoid, reject ...) and a sentence of the other
            decision is not, and they share at least two content words covering half of the shorter one:
            "Always validate request payloads" / "Never validate request payloads in handlers".
            "instead of / rather than X" and "replace X with Y" negate X.
antonym     The two decisions take opposite sides of a known pair (sync/async, enable/disable, keep/replace,
            automatic/manual, tabs/spaces, float/integer cents, monolith/microservices, real/mock ...) AND
            share a content word (the entity). A negation flips the side: "do not use async" is the
            synchronous side. The pairs are in ``ANTONYMS``.
category    Both pick a different member of the same technology category (PostgreSQL vs MongoDB, REST vs
            GraphQL, Redux vs Zustand ...; ``CATEGORIES``) and share a content word (the entity, e.g.
            "orders"). Members that are negated or follow "instead of" do not count as chosen.
duplicate   The title+summary wording is a near duplicate (Jaccard >= ``DUPLICATE_WORDING``).

What is still missed
--------------------
* Contradictions with no shared vocabulary or lexicon entry ("never log personal data" vs "log full
  request bodies including the user's e-mail"): this needs meaning, not words.
* Technology names or opposites not in the lexicons; other languages than English.
* Numeric or threshold disagreements ("timeout 30s" vs "timeout 5s").
* Coexisting choices read as conflicts (Postgres for orders, SQLite for tests of orders) and other noise:
  expect warnings that a person dismisses. Measured on tests/test_contradiction_fixture.py.
"""
from __future__ import annotations

import re
from itertools import product

_WORD = re.compile(r"[a-z0-9#+]+")
_SENTENCE = re.compile(r"[.;!?\n]+")
_CONTRACTION = re.compile(r"\b(?:don't|doesn't|didn't|won't|can't|cannot|isn't|aren't|shouldn't|mustn't|never)\b")
_AFTER_MARKER = re.compile(r"\b(?:instead of|rather than)\b")
_REPLACE_WITH = re.compile(r"\b(?:replac(?:e|es|ed|ing)|switch(?:es|ed|ing)? from|migrat(?:e|es|ed|ing) from|"
                           r"mov(?:e|es|ed|ing) away from)\b(.*?)\b(?:with|to)\b")

DUPLICATE_WORDING = 0.6
MIN_DUPLICATE_SHARED = 4

NEGATIONS = frozenset("""never not no none nor neither without avoid avoids avoided dont doesnt didnt wont cant
cannot isnt arent shouldnt mustnt reject rejects rejected stop""".split())
GENERIC = frozenset("""a an the and or of for to in on at by with from as is are be been being was were we it its
this that these those our all any each every use uses using used adopt adopts adopted choose select standardise
standardize prefer pick introduce than instead into onto per via when while will would should shall must can may
do does did has have had new only also then so if but one two more most other another across within over under
decision decisions team project code system always we're up out go goes going via both such same""".split())


def _stem(word: str) -> str:
    word = word.strip("'")
    for suffix, replacement in (("ations", "at"), ("ation", "at"), ("ies", "y"), ("ing", ""), ("ed", ""),
                                ("ly", ""), ("es", ""), ("s", "")):
        if len(word) > len(suffix) + 2 and word.endswith(suffix) and not (suffix == "s" and word.endswith("ss")):
            word = word[:-len(suffix)] + replacement
            break
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return word


def _same(first: str, second: str) -> bool:
    if first == second:
        return True
    shorter, longer = sorted((first, second), key=len)
    if len(shorter) < 5:
        return False
    prefix = 0
    for left, right in zip(shorter, longer):
        if left != right:
            break
        prefix += 1
    return prefix >= len(shorter) - 1


# Opposite sides. Each side is a set of words (stemmed when loaded).
ANTONYMS: tuple[tuple[str, frozenset[str], frozenset[str]], ...] = tuple(
    (name, frozenset(_stem(w) for w in left.split()), frozenset(_stem(w) for w in right.split()))
    for name, left, right in (
        ("asynchronous vs synchronous", "async asynchronous await nonblocking", "sync synchronous blocking"),
        ("enable vs disable", "enable activate", "disable deactivate off"),
        ("add vs remove", "add", "remove delete"),
        ("allow vs forbid", "allow permit", "forbid ban prohibit disallow deny"),
        ("keep vs replace", "keep retain preserve stay maintain", "replace migrate switch abandon deprecate"),
        ("automatic vs manual", "automatic automatically auto automate automated", "manual manually hand"),
        ("monolith vs microservices", "monolith monolithic", "microservice microservices"),
        ("required vs optional", "require required mandatory", "optional skip"),
        ("include vs exclude", "include", "exclude"),
        ("soft vs hard", "soft", "hard"),
        ("mutable vs immutable", "mutable", "immutable"),
        ("eager vs lazy", "eager eagerly", "lazy lazily"),
        ("tabs vs spaces", "tab", "space"),
        ("floating point vs integer cents", "float floating double", "integer cent decimal bigint"),
        ("SQL vs NoSQL", "sql relational", "nosql"),
        ("real vs mocked", "real actual genuine", "mock fake stub stubbed"),
        ("centralised vs distributed", "centralized centralised", "distributed decentralized decentralised"),
    ))

_ALIASES = {"postgres": "postgresql", "mongo": "mongodb", "restful": "rest", "k8s": "kubernetes",
            "golang": "go", "memcache": "memcached", "vue.js": "vue", "react.js": "react"}
CATEGORIES: dict[str, frozenset[str]] = {
    name: frozenset(members.split()) for name, members in {
        "database": "postgresql mysql mariadb mongodb sqlite dynamodb cassandra cockroachdb couchdb oracle",
        "cache": "redis memcached varnish",
        "message queue": "kafka rabbitmq sqs nats pulsar",
        "client state library": "redux zustand mobx recoil jotai ngrx vuex pinia",
        "frontend framework": "react vue angular svelte",
        "API style": "rest graphql grpc soap trpc",
        "web framework": "flask django fastapi express fastify koa",
        "test runner": "pytest unittest jest mocha vitest jasmine",
        "language": "python java kotlin rust typescript javascript ruby scala golang",
        "ORM": "sqlalchemy hibernate prisma typeorm sequelize",
        "infrastructure tool": "terraform pulumi cloudformation ansible",
        "orchestrator": "kubernetes nomad ecs",
        "linter": "pylint flake8 ruff eslint",
        "package manager": "npm yarn pnpm pip poetry pipenv",
        "versioning scheme": "semver calver",
        "serialisation format": "json yaml toml xml protobuf msgpack avro",
        "cloud": "aws gcp azure",
    }.items()}
_MEMBER_CATEGORY = {member: name for name, members in CATEGORIES.items() for member in members}


def _tokens(text: str) -> list[str]:
    text = _CONTRACTION.sub(lambda m: "not" if m.group(0) != "never" else "never", text.lower().replace("’", "'"))
    words = _WORD.findall(text.replace("async/await", "async await"))
    return [_ALIASES.get(w, w) for w in words]


class Segment:
    """A run of words with one polarity."""
    __slots__ = ("words", "negated", "content", "members")

    def __init__(self, words: list[str], negated: bool) -> None:
        self.negated = negated
        self.words = [w for w in words if w not in NEGATIONS]
        self.content = {_stem(w) for w in self.words if w not in GENERIC and len(w) > 1}
        self.members = {w for w in self.words if w in _MEMBER_CATEGORY}


def segments(text: str) -> list[Segment]:
    result: list[Segment] = []
    for sentence in _SENTENCE.split(text.lower()):
        if not sentence.strip():
            continue
        words = _tokens(sentence)
        negated = any(w in NEGATIONS for w in words)
        replaced = _REPLACE_WITH.search(sentence)
        if replaced:
            before, dropped = sentence[:replaced.start()], replaced.group(1)
            rest = sentence[replaced.end():]
            result.append(Segment(_tokens(dropped), True))
            result.append(Segment(_tokens(before + " " + rest), negated))
            continue
        marker = _AFTER_MARKER.search(sentence)
        if marker:
            result.append(Segment(_tokens(sentence[:marker.start()]), negated))
            result.append(Segment(_tokens(sentence[marker.end():]), True))
            continue
        result.append(Segment(words, negated))
    return [s for s in result if s.content]


def claim_text(decision) -> str:
    return ". ".join(part for part in (decision.title, decision.summary, getattr(decision, "rationale", "")) if part)


def _entities(first: set[str], second: set[str], exclude: set[str]) -> list[str]:
    shared = []
    for a, b in product(sorted(first), sorted(second)):
        if _same(a, b) and a not in exclude and b not in exclude and a not in shared:
            shared.append(a)
    return shared


def _stance(segs: list[Segment]) -> dict[str, dict[str, set[str]]]:
    """For each antonym pair: which side(s) the text takes, as {pair: {"left"/"right": {words}}}; negation flips."""
    taken: dict[str, dict[str, set[str]]] = {}
    for segment in segs:
        stems = {_stem(w) for w in segment.words}
        for name, left, right in ANTONYMS:
            for side, words, other in (("left", left, right), ("right", right, left)):
                hit = stems & words
                if hit:
                    effective = ("right" if side == "left" else "left") if segment.negated else side
                    taken.setdefault(name, {}).setdefault(effective, set()).update(hit)
    return taken


def contradiction_reasons(new, other) -> list[str]:
    """Why ``new`` and ``other`` (Decision-like objects) look contradictory or repeated; [] when no signal."""
    first, second = segments(claim_text(new)), segments(claim_text(other))
    if not first or not second:
        return []
    reasons: list[str] = []
    lexicon_words = {w for _, l, r in ANTONYMS for w in l | r}
    member_stems = {_stem(m) for m in _MEMBER_CATEGORY}
    all_first = set().union(*(s.content for s in first))
    all_second = set().union(*(s.content for s in second))

    # polarity
    for a, b in product(first, second):
        if a.negated == b.negated:
            continue
        shared = _entities(a.content, b.content, set())
        smaller = min(len(a.content), len(b.content))
        technology = any(_stem(s) in member_stems or s in member_stems for s in shared)
        if shared and ((len(shared) >= 2 and len(shared) / smaller >= 0.5) or (technology and len(shared) == smaller)):
            reasons.append("one says to do it and the other not to (opposite polarity on "
                           + ", ".join(shared[:4]) + ")")
            break

    # antonym pairs
    stance_a, stance_b = _stance(first), _stance(second)
    for name in stance_a.keys() & stance_b.keys():
        a, b = stance_a[name], stance_b[name]
        if (a.keys() == {"left"} and b.keys() == {"right"}) or (a.keys() == {"right"} and b.keys() == {"left"}):
            entities = _entities(all_first, all_second, lexicon_words | member_stems)
            if entities:
                reasons.append(f"opposite choices ({name}) about {', '.join(entities[:3])}")

    # technology categories
    members_a = {m for s in first if not s.negated for m in s.members}
    members_b = {m for s in second if not s.negated for m in s.members}
    for category in CATEGORIES:
        chosen_a = {m for m in members_a if _MEMBER_CATEGORY[m] == category}
        chosen_b = {m for m in members_b if _MEMBER_CATEGORY[m] == category}
        if chosen_a and chosen_b and not (chosen_a & chosen_b):
            entities = _entities(all_first, all_second, member_stems | lexicon_words)
            if entities:
                reasons.append(f"different {category} for the same thing: {', '.join(sorted(chosen_a))} "
                               f"vs {', '.join(sorted(chosen_b))} (about {', '.join(entities[:3])})")

    # near-duplicate wording
    if all_first and all_second:
        score = len(all_first & all_second) / len(all_first | all_second)
        if score >= DUPLICATE_WORDING and len(all_first & all_second) >= MIN_DUPLICATE_SHARED:
            reasons.append(f"near-duplicate wording ({round(score * 100)}% of the same words)")
    return reasons


def title_stems(title: str) -> set[str]:
    """Stemmed content words of a title (plural, tense and -ing/-ed forms fold together)."""
    return {_stem(w) for w in _tokens(title) if w not in GENERIC and w not in NEGATIONS and len(w) > 1}

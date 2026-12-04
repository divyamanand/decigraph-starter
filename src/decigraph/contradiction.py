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
value       Same subject, different number: durations, sizes and counts are normalised to one unit
            ("90 days" = "three months" = "a quarter" != "two years"/"730 days"; "30s" != "5s";
            "10 MB" != "100 MB"; "3 times" != "10 times") and compared when the sentences share the subject
            (a word next to the number and at least two content words overall).
duplicate   The title+summary wording is a near duplicate (Jaccard >= ``DUPLICATE_WORDING``). Two decisions that
            repeat each other, negated sentences included, are reported ONLY as a duplicate, never as polarity.

How the lexicon works
---------------------
* ``_PHRASES`` folds multi-word names and paraphrases to one token before anything else ("css modules",
  "styled-components", "embedded single-file engine" -> sqlite, "AMQP broker" -> rabbitmq, "in process memory"
  / "LRU" -> inmemory, "by hand" -> manual, "server-side rendering" -> ssr ...).
* ``_ALIASES`` folds single words to one synonym (inventory = stock, password = secret, worker/background/task
  = job, price/currency/amount = money, kept/retention = retain ...), so the shared-subject test sees them.
* ``CATEGORIES`` lists mutually exclusive choices (datastores, queues, styling, validation, auth storage,
  caching, orchestration, protocols, id schemes, pagination, rendering ...). Two decisions that pick different
  members need a shared subject word, or (``CATEGORY_TOPICS``) a topic word in both, or the category is
  ``IMPLICIT_TOPIC`` (the members themselves name the topic: styling, branching, delivery semantics, rendering).
  A few members count only in context (Redis is a queue only next to queue/job words: ``CONTEXT_MEMBERS``).
* ``ANTONYMS`` also covers boolean flips (True/False, enable/disable), pin vs float versions, secrets from
  connections vs config, BFF-mediated vs direct calls, eventual vs strong consistency, monorepo vs polyrepo.
* Negation scope: "X not Y" and "use X instead of Y" take X and negate only Y; "do not X" negates the sentence;
  a sentence that starts with drop/remove/retire/sunset does not choose what it names.

What is still missed
--------------------
* Contradictions with no shared vocabulary or lexicon entry ("never log personal data" vs "log full
  request bodies including the user's e-mail"): this needs meaning, not words.
* Technology names or opposites not in the lexicons; other languages than English.
* Thresholds stated as ranges or comparators against a different unit family, formulas, percentages of an
  unnamed base; numbers in words above twelve other than the tens (the table is in ``_NUMBER_WORDS``).
* Subjects that are only related by meaning ("inside the EU" vs "us-east-1"; the fixture pairs "never log personal data" and
  "weekdays only" are caught only by chance through shared words): tests/test_contradiction_h9.py keeps the EU
  pair as KNOWN_MISSES (32 of 33 caught; 3 false positives in 1,824 unrelated pairs).
* Choices in categories that are not listed, and synonyms that are not in ``_PHRASES``/``_ALIASES``.
* Coexisting choices read as conflicts (Postgres for orders, SQLite for tests of orders) and other noise:
  expect warnings that a person dismisses. Measured on tests/test_contradiction_fixture.py and tests/test_contradiction_h9.py (32 of 33 paraphrases caught; the miss is "keep data inside the EU" vs "us-east-1").
"""
from __future__ import annotations

import re
from functools import lru_cache
from itertools import product

_WORD = re.compile(r"[a-z0-9#+]+")
_SENTENCE = re.compile(r"[.;!?\n]+")
_CONTRACTION = re.compile(r"\b(?:don't|doesn't|didn't|won't|can't|cannot|isn't|aren't|shouldn't|mustn't|never)\b")
_AFTER_MARKER = re.compile(r"\b(?:instead of|rather than)\b")
_REPLACE_WITH = re.compile(r"\b(?:replac(?:e|es|ed|ing)|switch(?:es|ed|ing)? from|migrat(?:e|es|ed|ing) from|"
                           r"mov(?:e|es|ed|ing) away from)\b(.*?)\b(?:with|to)\b")

DUPLICATE_WORDING = 0.6
MIN_DUPLICATE_SHARED = 4
TWIN_SIMILARITY = 0.8          # two sentences this alike repeat each other: not a polarity conflict

NEGATIONS = frozenset("""never not no none nor neither without avoid avoids avoided dont doesnt didnt wont cant
cannot isnt arent shouldnt mustnt reject rejects rejected stop""".split())
DROP_VERBS = frozenset("drop dropping remove removing retire retiring sunset abandon abandoning".split())
GENERIC = frozenset("""a an the and or of for to in on at by with from as is are be been being was were we it its
this that these those our all any each every use uses using used adopt adopts adopted choose select standardise
standardize prefer pick introduce than instead into onto per via when while will would should shall must can may
do does did has have had new only also then so if but one two more most other another across within over under
decision decisions team project code system always we're up out go goes going via both such same set sets""".split())

# Multi-word names and paraphrases folded to one token (applied to lower-case text, in this order).
_PHRASES: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p), r) for p, r in (
    (r"(\d)\.(\d)", r"\1p\2"),
    (r"\bcss[- ]modules?\b", " cssmodules "),
    (r"\bstyled[- ]components?\b", " styledcomponents "),
    (r"\bcss[- ]in[- ]js\b", " cssinjs "),
    (r"\btailwind(?:[- ]?css)?\b", " tailwind "),
    (r"\b(?:react|tanstack)[- ]query\b", " reactquery "),
    (r"\bapollo client\b", " apollo "),
    (r"\bsession[- ]?storage\b", " sessionstorage "),
    (r"\b(?:window\.)?local[- ]?storage\b|\bbrowser(?:'s)? (?:persistent )?(?:key-value )?storage\b", " localstorage "),
    (r"\bhttp-?only\b", " "),
    (r"\bcookies?\b", " cookie "),
    (r"\bserver[- ]side sessions?\b|\bsession store\b|\bserver sessions?\b", " serversession "),
    (r"\bstateless (?:jwt|tokens?)\b|\bjson web tokens?\b", " jwt "),
    (r"\bin[- ]process memory\b|\bprocess memory\b|\bin[- ]memory\b|\bin[- ]process\b|\binside the process\b|\blocal lru\b|\blru\b|"
     r"\bper[- ]pod cache\b|\blocal cache\b|\bprocess[- ]local\b", " inmemory "),
    (r"\bsku availability\b|\bavailability\b", " count "),
    (r"\bembedded (?:single[- ]file |file[- ]based )?(?:database|db|engine|sql database)\b|"
     r"\bsingle[- ]file (?:database|db|engine)\b|\bfile[- ]based (?:database|db)\b|\bsqlite3\b", " sqlite "),
    (r"\bdocument[- ](?:oriented )?(?:database|db|store)s?\b|\bnosql\b|\bjson documents\b", " documentdb "),
    (r"\brelational (?:database|db|server|tables?)\b", " relationaldb "),
    (r"\bamqp(?: 0-9-1)?\b", " rabbitmq "),
    (r"\bby hand\b|\bhand[- ](?:rolled|written)\b|\bmanually\b|\bad[- ]hoc (?:checks?|validation)\b", " manual "),
    (r"\bschema librar(?:y|ies)\b", " schemalib "),
    (r"\bat[- ]least[- ]once\b", " atleastonce "),
    (r"\bat[- ]most[- ]once\b", " atmostonce "),
    (r"\bexactly[- ]once\b", " exactlyonce "),
    (r"\btrunk[- ]based(?: development)?\b", " trunk "),
    (r"\bgit[- ]?flow\b|\blong[- ]lived (?:release |feature )?branches\b", " gitflow "),
    (r"\bserver[- ]side render\w*|\brender\w* (?:\w+ ){0,3}on the server\b|\bssr\b", " ssr "),
    (r"\bclient[- ]side(?:[- ]only)? render\w*|\brender\w* (?:\w+ ){0,2}client[- ]side\b|\brender\w* in the browser\b|"
     r"\bcsr\b", " csr "),
    (r"\bplain[- ]?text\b|\bhuman[- ]readable\b", " plaintext "),
    (r"\bauto[- ]?increment\w*|\bserial integer\w*|\bbigserial\b|\bsequential integer\w*", " autoincrement "),
    (r"\buuid\w*", " uuid "),
    (r"\boffset(?: and limit)?\b|\blimit/offset\b|\bpage numbers?\b", " offset "),
    (r"\bcursors?\b|\bkeyset\b", " cursor "),
    (r"\blocal (?:disk|filesystem|file system)\b", " localdisk "),
    (r"\bobject storage\b|\bblob storage\b|\bs3\b|\bgcs\b", " objectstorage "),
    (r"\bmono[- ]?repos?\b", " monorepo "),
    (r"\bpoly[- ]?repos?\b|\bmulti[- ]?repos?\b|\bseparate repositor(?:y|ies)\b", " polyrepo "),
    (r"\bevent loop\b", " asyncio "),
    (r"\bthreads?\b|\bthreaded\b|\bmultithread\w*", " threads "),
    (r"\bdocker[- ]compose\b", " dockercompose "),
    (r"\bturn(?:ed|s|ing)? on\b|\bswitch(?:ed|es|ing)? on\b", " enable "),
    (r"\bturn(?:ed|s|ing)? off\b|\bswitch(?:ed|es|ing)? off\b", " disable "),
))

_ALIASES = {"postgres": "postgresql", "mongo": "mongodb", "restful": "rest", "k8s": "kubernetes",
            "golang": "go", "memcache": "memcached", "vue.js": "vue", "react.js": "react",
            # synonyms, so that two phrasings of one subject share a word
            "inventory": "stock", "counts": "count", "levels": "count", "quantities": "count", "quantity": "count",
            "worker": "job", "workers": "job", "background": "job", "task": "job", "tasks": "job", "jobs": "job",
            "password": "secret", "passwords": "secret", "credential": "secret", "credentials": "secret",
            "secrets": "secret", "apikey": "secret", "price": "money", "prices": "money", "currency": "money",
            "amount": "money", "amounts": "money", "dollars": "money", "cost": "money", "costs": "money",
            "kept": "retain", "keep": "retain", "keeps": "retain", "retention": "retain", "retained": "retain",
            "fetch": "call", "fetches": "call", "fetching": "call", "calls": "call", "upstream": "service",
            "enabled": "enable", "enables": "enable", "disabled": "disable", "disables": "disable"}

# name -> (members, topic words). Members are single tokens after _PHRASES/_ALIASES.
_CATEGORY_DATA: dict[str, tuple[str, str]] = {
    "database": ("postgresql mysql mariadb mongodb sqlite dynamodb cassandra cockroachdb couchdb oracle documentdb "
                 "relationaldb", ""),
    "cache": ("redis memcached varnish", ""),
    "message queue": ("kafka rabbitmq sqs nats pulsar celery sidekiq bullmq activemq resque redis", ""),
    "client state library": ("redux zustand mobx recoil jotai ngrx vuex pinia", ""),
    "data fetching library": ("reactquery swr apollo urql", ""),
    "frontend framework": ("react vue angular svelte", ""),
    "API style": ("rest graphql grpc soap trpc", ""),
    "web framework": ("flask django fastapi express fastify koa", ""),
    "test runner": ("pytest unittest jest mocha vitest jasmine", ""),
    "language": ("python java kotlin rust typescript javascript ruby scala golang", ""),
    "ORM": ("sqlalchemy hibernate prisma typeorm sequelize", ""),
    "infrastructure tool": ("terraform pulumi cloudformation ansible", ""),
    "orchestrator": ("kubernetes nomad ecs dockercompose", ""),
    "linter": ("pylint flake8 ruff eslint", ""),
    "package manager": ("npm yarn pnpm pip poetry pipenv", ""),
    "versioning scheme": ("semver calver", ""),
    "serialisation format": ("json yaml toml xml protobuf msgpack avro plaintext", ""),
    "cloud": ("aws gcp azure", ""),
    "styling approach": ("cssmodules styledcomponents emotion tailwind sass scss less cssinjs vanillaextract", ""),
    "validation approach": ("zod yup joi ajv pydantic marshmallow cerberus voluptuous valibot schemalib manual",
                            "validate validation input payload schema"),
    "auth credential storage": ("cookie localstorage sessionstorage", "session token jwt auth authentication login"),
    "auth mechanism": ("serversession jwt", "auth authentication session token login"),
    "id scheme": ("uuid ulid autoincrement snowflake", "id ids key keys identifier"),
    "pagination style": ("cursor offset", "page paging paginate pagination list endpoint"),
    "rendering strategy": ("ssr csr ssg", ""),
    "branching model": ("trunk gitflow", ""),
    "delivery semantics": ("atleastonce atmostonce exactlyonce", ""),
    "concurrency model": ("threads asyncio gevent multiprocessing", "concurrency request handler"),
    "file storage": ("localdisk objectstorage", "upload file files"),
}
# Categories whose members themselves name the topic: two different picks conflict without a shared word.
IMPLICIT_TOPIC = frozenset({"styling approach", "rendering strategy", "branching model", "delivery semantics"})
# A member counts for a category only when one of these words is in the same sentence.
CONTEXT_MEMBERS: dict[tuple[str, str], frozenset[str]] = {
    ("message queue", "redis"): frozenset("queue queues job enqueue enqueued broker".split()),
    ("validation approach", "manual"): frozenset("validate validates validation validating check checks payload "
                                                 "payloads input schema".split()),
}
CATEGORIES: dict[str, frozenset[str]] = {name: frozenset(members.split()) for name, (members, _) in _CATEGORY_DATA.items()}
CATEGORY_TOPICS: dict[str, frozenset[str]] = {name: frozenset(topic.split()) for name, (_, topic) in _CATEGORY_DATA.items()}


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
    if len(shorter) < 5 or len(longer) - len(shorter) > 3:
        return False
    prefix = 0
    for left, right in zip(shorter, longer):
        if left != right:
            break
        prefix += 1
    return prefix >= len(shorter) - 1


# Opposite sides. Each side is a set of words (stemmed when loaded). The optional fourth item names words (stems)
# that BOTH decisions must share, for pairs whose sides are common words.
_ANTONYM_DATA: tuple[tuple, ...] = (
    ("asynchronous vs synchronous", "async asynchronous await nonblocking", "sync synchronous blocking"),
    ("enable vs disable", "enable activate true", "disable deactivate off false"),
    ("add vs remove", "add", "remove delete"),
    ("allow vs forbid", "allow permit", "forbid ban prohibit disallow deny"),
    ("keep vs replace", "keep retain preserve stay maintain", "replace migrate switch abandon deprecate"),
    ("automatic vs manual", "automatic automatically auto automate automated", "manual"),
    ("monolith vs microservices", "monolith monolithic", "microservice microservices"),
    ("required vs optional", "require required mandatory", "optional skip"),
    ("include vs exclude", "include", "exclude"),
    ("soft vs hard", "soft", "hard"),
    ("mutable vs immutable", "mutable", "immutable"),
    ("eager vs lazy", "eager eagerly", "lazy lazily"),
    ("tabs vs spaces", "tab", "space"),
    ("floating point vs integer cents", "float floating double ieee binary", "integer cent decimal bigint"),
    ("SQL vs NoSQL", "sql relational", "nosql"),
    ("real vs mocked", "real actual genuine", "mock fake stub stubbed"),
    ("centralised vs distributed", "centralized centralised", "distributed decentralized decentralised"),
    ("pinned vs floating versions", "pin pinned lock locked exact", "float floating unpinned latest caret tilde wildcard"),
    ("secrets from connections vs config", "connection vault keychain keyring",
     "config configuration plaintext hardcode hardcoded inline", {"secret"}),
    ("mediated vs direct calls", "bff gateway proxy intermediary", "direct directly"),
    ("eventual vs strong consistency", "eventual eventually", "strong strongly strict linearizable"),
    ("monorepo vs polyrepo", "monorepo", "polyrepo"),
)
ANTONYMS: tuple[tuple[str, frozenset[str], frozenset[str], frozenset[str]], ...] = tuple(
    (item[0], frozenset(_stem(w) for w in item[1].split()), frozenset(_stem(w) for w in item[2].split()),
     frozenset(_stem(w) for w in (item[3] if len(item) > 3 else ())))
    for item in _ANTONYM_DATA)
_MEMBER_CATEGORIES: dict[str, tuple[str, ...]] = {}
for _name, _members in CATEGORIES.items():
    for _member in _members:
        _MEMBER_CATEGORIES[_member] = _MEMBER_CATEGORIES.get(_member, ()) + (_name,)


def _normalise(text: str) -> str:
    text = text.lower().replace("’", "'")
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    return text


def _tokens(text: str) -> list[str]:
    text = _CONTRACTION.sub(lambda m: "not" if m.group(0) != "never" else "never", text.lower().replace("’", "'"))
    words = _WORD.findall(text.replace("async/await", "async await"))
    return [_ALIASES.get(w, w) for w in words]


class Segment:
    """A run of words with one polarity."""
    __slots__ = ("words", "negated", "dropped", "content", "members")

    def __init__(self, words: list[str], negated: bool, dropped: bool = False) -> None:
        self.negated = negated
        self.dropped = dropped
        self.words = [w for w in words if w not in NEGATIONS]
        self.content = {_stem(w) for w in self.words if w not in GENERIC and len(w) > 1}
        stems = {_stem(w) for w in self.words}
        self.members = set()
        for word in self.words:
            for category in _MEMBER_CATEGORIES.get(word, ()):
                context = CONTEXT_MEMBERS.get((category, word))
                if context is None or stems & {_stem(c) for c in context}:
                    self.members.add((category, word))


_LEXICON_STEMS = frozenset(w for _, l, r, _ in ANTONYMS for w in l | r)
_MEMBER_STEMS = frozenset(_stem(m) for m in _MEMBER_CATEGORIES)
_QUANTITY_FILLER_STEMS = frozen_FILLER_STEMS if False else None


def _has_member(words: list[str]) -> bool:
    """True when the words name a choice: a category member or a side of an antonym pair."""
    return any(w in _MEMBER_CATEGORIES or _stem(w) in _LEXICON_STEMS for w in words)


def segments(text: str) -> list[Segment]:
    return list(_segments(text))


@lru_cache(maxsize=16384)
def _segments(text: str) -> tuple[Segment, ...]:
    result: list[Segment] = []
    for sentence in _SENTENCE.split(_normalise(text)):
        if not sentence.strip():
            continue
        words = _tokens(sentence)
        negated = any(w in NEGATIONS for w in words)
        dropped = bool(words) and words[0] in DROP_VERBS
        replaced = _REPLACE_WITH.search(sentence)
        if replaced:
            before, dropped_text = sentence[:replaced.start()], replaced.group(1)
            rest = sentence[replaced.end():]
            result.append(Segment(_tokens(dropped_text), True))
            result.append(Segment(_tokens(before + " " + rest), negated))
            continue
        marker = _AFTER_MARKER.search(sentence)
        if marker:
            result.append(Segment(_tokens(sentence[:marker.start()]), negated))
            result.append(Segment(_tokens(sentence[marker.end():]), True))
            continue
        # "X not Y" / "X, not Y": the choice before "not" stands, only what follows it is negated.
        index = next((i for i, w in enumerate(words) if w in ("not", "never")), None)
        if index and negated and _has_member(words[:index]) and _has_member(words[index + 1:]) \
                and sum(1 for w in words if w in NEGATIONS) == 1:
            result.append(Segment(words[:index], False))
            result.append(Segment(words[index + 1:], True))
            continue
        result.append(Segment(words, negated, dropped))
    return tuple(s for s in result if s.content)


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
        for name, left, right, _ in ANTONYMS:
            for side, words, other in (("left", left, right), ("right", right, left)):
                hit = stems & words
                if hit:
                    effective = ("right" if side == "left" else "left") if segment.negated else side
                    taken.setdefault(name, {}).setdefault(effective, set()).update(hit)
    return taken


# ---------------------------------------------------------------- numbers
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
                 "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
_UNITS: dict[str, tuple[str, float]] = {}
for _names, _kind, _factor in (
        ("ms millisecond milliseconds", "time", 0.001), ("s sec secs second seconds", "time", 1.0),
        ("min mins minute minutes", "time", 60.0), ("h hr hrs hour hours", "time", 3600.0),
        ("d day days", "time", 86400.0), ("w week weeks", "time", 604800.0),
        ("month months", "time", 2592000.0), ("quarter quarters", "time", 7776000.0),
        ("y yr yrs year years", "time", 31536000.0),
        ("kb kib", "size", 1024.0), ("mb mib", "size", 1024.0 ** 2), ("gb gib", "size", 1024.0 ** 3),
        ("tb tib", "size", 1024.0 ** 4),
        ("% percent", "percent", 1.0), ("time times", "count:time", 1.0), ("retry retries", "count:retry", 1.0),
        ("attempt attempts", "count:attempt", 1.0), ("replica replicas", "count:replica", 1.0),
        ("instance instances", "count:instance", 1.0), ("item items", "count:item", 1.0),
        ("row rows", "count:row", 1.0), ("line lines", "count:line", 1.0), ("request requests", "count:request", 1.0)):
    for _unit in _names.split():
        _UNITS[_unit] = (_kind, _factor)
_QUANTITY = re.compile(r"(?<![\w.])(\d[\d,]*(?:p\d+)?|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
                       + r")[\s-]*(" + "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
                       + r")(?![\w])")
_LOWER_BOUND = frozenset("least minimum min over above more".split())
_UPPER_BOUND = frozenset("most under below less max maximum".split())
_QUANTITY_FILLER = GENERIC | frozenset(_UNITS) | frozenset(_NUMBER_WORDS) | frozenset(
    "up around about exactly roughly approximately after before every within".split())


@lru_cache(maxsize=16384)
def _quantities(text: str) -> tuple[tuple[str, float, frozenset[str], str], ...]:
    """(kind, value in base units, subject stems near the number, "lower"/"upper"/"") for each quantity."""
    found = []
    for sentence in _SENTENCE.split(_normalise(text)):
        for match in _QUANTITY.finditer(sentence):
            raw, unit = match.group(1), match.group(2)
            number = float(_NUMBER_WORDS[raw]) if raw in _NUMBER_WORDS else float(raw.replace(",", "").replace("p", "."))
            if raw in ("a", "an") and unit not in ("year", "quarter", "month", "week", "day", "hour", "minute", "second"):
                continue
            kind, factor = _UNITS[unit]
            left = _tokens(sentence[:match.start()])[-4:]
            right = _tokens(sentence[match.end():])[:4]
            bound = "lower" if set(left[-2:]) & _LOWER_BOUND else "upper" if set(left[-2:]) & _UPPER_BOUND else ""
            subject = {_stem(w) for w in left + right if w not in _QUANTITY_FILLER and w not in NEGATIONS
                       and not w.isdigit() and len(w) > 1}
            found.append((kind, number * factor, frozenset(subject), bound))
    return tuple(found)


_FILLER_STEMS = frozenset(_stem(w) for w in _QUANTITY_FILLER)


def _value_disagreements(new_text: str, other_text: str, shared_total: int) -> list[str]:
    reasons: list[str] = []
    if shared_total < 2:
        return reasons
    for (kind_a, value_a, subject_a, bound_a), (kind_b, value_b, subject_b, bound_b) in product(
            _quantities(new_text), _quantities(other_text)):
        if kind_a != kind_b or {bound_a, bound_b} == {"lower", "upper"}:
            continue
        if abs(value_a - value_b) <= 0.01 * max(value_a, value_b):
            continue
        shared = _entities(subject_a, subject_b, set())
        if shared:
            reasons.append(f"different {kind_a.split(':')[0]} value for the same thing ({', '.join(shared[:3])})")
            break
    return reasons


def _twin(segment: Segment, pool: list[Segment]) -> bool:
    """Another sentence of the same polarity that says (almost) the same."""
    return any(other.negated == segment.negated
               and len(other.content & segment.content) / len(other.content | segment.content) >= TWIN_SIMILARITY
               for other in pool)


def contradiction_reasons(new, other, *, categories: bool = True) -> list[str]:
    """Why ``new`` and ``other`` (Decision-like objects) look contradictory or repeated; [] when no signal.

    ``categories=False`` leaves out the "different member of one technology category" signal (the candidate
    checker does that for decisions that govern different sub-areas of one path, see candidates.py).
    """
    first, second = segments(claim_text(new)), segments(claim_text(other))
    if not first or not second:
        return []
    reasons: list[str] = []
    lexicon_words, member_stems = _LEXICON_STEMS, _MEMBER_STEMS
    all_first = set().union(*(s.content for s in first))
    all_second = set().union(*(s.content for s in second))

    # polarity
    for a, b in product(first, second):
        if a.negated == b.negated:
            continue
        if _twin(a, second) and _twin(b, first):
            continue            # both decisions say both things: they repeat each other, they do not disagree
        shared = _entities(a.content, b.content, set())
        smaller = min(len(a.content), len(b.content))
        technology = any(_stem(s) in member_stems or s in member_stems for s in shared)
        if shared and ((len(shared) >= 2 and len(shared) / smaller >= 0.5) or (technology and len(shared) == smaller)):
            reasons.append("one says to do it and the other not to (opposite polarity on "
                           + ", ".join(shared[:4]) + ")")
            break

    # antonym pairs
    stance_a, stance_b = _stance(first), _stance(second)
    for name, _left, _right, must_share in ANTONYMS:
        if name not in stance_a or name not in stance_b:
            continue
        a, b = stance_a[name], stance_b[name]
        if (a.keys() == {"left"} and b.keys() == {"right"}) or (a.keys() == {"right"} and b.keys() == {"left"}):
            entities = _entities(all_first, all_second, lexicon_words | member_stems)
            if must_share and not any(_same(e, m) for e in entities for m in must_share):
                continue
            if entities:
                reasons.append(f"opposite choices ({name}) about {', '.join(entities[:3])}")

    # technology categories
    if categories:
        text_a, text_b = {_stem(w) for s in first for w in s.words}, {_stem(w) for s in second for w in s.words}
        for category in CATEGORIES:
            chosen_a = {m for s in first if not (s.negated or s.dropped) for c, m in s.members if c == category}
            chosen_b = {m for s in second if not (s.negated or s.dropped) for c, m in s.members if c == category}
            if chosen_a and chosen_b and not (chosen_a & chosen_b):
                entities = _entities(all_first, all_second, member_stems | lexicon_words)
                topic = {_stem(t) for t in CATEGORY_TOPICS[category]}
                if entities or category in IMPLICIT_TOPIC or (topic & text_a and topic & text_b):
                    about = f" (about {', '.join(entities[:3])})" if entities else ""
                    reasons.append(f"different {category} for the same thing: {', '.join(sorted(chosen_a))} "
                                   f"vs {', '.join(sorted(chosen_b))}{about}")

    # same subject, different number
    shared_total = len(_entities(all_first, all_second, _FILLER_STEMS))
    reasons.extend(_value_disagreements(claim_text(new), claim_text(other), shared_total))

    # near-duplicate wording
    if all_first and all_second:
        score = len(all_first & all_second) / len(all_first | all_second)
        if score >= DUPLICATE_WORDING and len(all_first & all_second) >= MIN_DUPLICATE_SHARED:
            reasons.append(f"duplicate or near-duplicate wording ({round(score * 100)}% of the same words)")
    return reasons


def title_stems(title: str) -> set[str]:
    """Stemmed content words of a title (plural, tense and -ing/-ed forms fold together)."""
    return {_stem(w) for w in _tokens(title) if w not in GENERIC and w not in NEGATIONS and len(w) > 1}

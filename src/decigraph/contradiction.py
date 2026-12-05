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
alternative A new decision's title/summary picks something an accepted decision recorded as a REJECTED alternative
            (``rejected_alternative_reasons``); negated and "instead of" mentions do not count.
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
* H29 false-positive guards: a negation inside a condition or relative clause ("a lease that is not renewed") is not a
  rule; two sentences that share some words but each add words the other lacks (and share less than 75% of the smaller
  one, or fewer words than they differ by) talk about different objects, so neither polarity nor a number
  disagreement is reported; an "every N" interval is never compared with an "after N" deadline; sentences that only
  present a value ("reports render money as decimal dollars") do not take a storage side; the schedule category
  (hourly/daily/weekly/monthly/each commit) needs two shared content words and the same object.
* H40 generalisations (instead of word lists where a rule fits): a negating prefix on a known verb is a negation
  ("uncompressed" = "not compressed"); "never updated", "append-only" and "insert-only" are one token (immutable rows) and
  do not negate the storage word beside them; "remove/drop retries" is "never retry"; "to avoid ..." purpose clauses are
  cut so they do not negate the action; "X without Y" negates only Y; "for X" limits a statement, and two statements limited
  to different things do not disagree; members of one family
  (``FAMILIES``: XGBoost/LightGBM/CatBoost are all gradient boosting) never conflict with each other; the general verb
  antonyms (add/remove, allow/forbid, include/exclude, keep/replace, required/optional) need an object shared by the SAME
  pair of sentences, not any shared word of the two texts; old vs new qualifiers ("legacy" / "new") are different objects;
  schedule words ("nightly", "hourly") are intervals and are compared with "every 15 minutes"; "Python 3.11" vs "Python 3.9"
  compares versions of the same product; counts of reviewers/approvals/connections are compared like other counts; two titles
  with the same action and preposition but a different complement ("Hash files with SHA-256" / "with MD5") are a conflict
  unless the complement is an environment word; two titles that are the same words with one negated are a conflict.
* Negation scope: "X not Y" and "use X instead of Y" take X and negate only Y; "do not X" negates the sentence;
  a sentence that starts with drop/remove/retire/sunset does not choose what it names.

* H49 (round 6): clock times ("03:30", "at 4am") and cron expressions are values of one kind and are compared with
  the other numbers; abbreviations fold to one canonical name before anything else (``_ALIASES``: Pg/Postgres/PostgreSQL,
  k8s, JS, TS, Mongo, ES); phrases fold to one token for delivery semantics, release strategy, tests offline vs a live
  network, docs in the repo vs a wiki, append-only vs editable rows, maker-checker vs auto-approve, blocking vs advisory
  gates, backward-compatible vs unrestricted schemas, opaque sessions vs JWT, TanStack Query as the only data layer.
  False-positive guards: a technology named in passing ("the Tailwind config", "Dagster experiments", ``_INCIDENTAL_*``) is
  not a choice; decisions about different parts (``_LEVELS``: frontend/backend, unit/integration, staff/customer, web/s2s)
  do not disagree on a choice or a number; two sentences that are the same except for ONE swapped noun are about different
  objects; a downsampled/archived/hot/cold tier is not the full-resolution value; titles whose only difference is a plain
  noun do not "restate each other" when both carry a number, and a duplicate whose subject differs ("Orders data lives in
  Postgres" / "Billing data lives in PostgreSQL") is not a duplicate; build artifacts and telemetry are not residency data;
  a code or name ("an ISO 4217 code") is not a rival choice for "integer cents"; numbered templates ("Decision 14:",
  "Standard 12 -", "Policy 3.1:") are stripped from titles like ADR numbers.

* H58 (round 7): domain paraphrases (mobile, infrastructure, ML, fintech) fold to one token per concept ("H58" blocks in
  ``_PHRASES``) and join ``CATEGORIES``/``ANTONYMS`` (exposure, signing, volume types, client secret storage, consent vs launch,
  seeds, thresholds, split kinds, fit scope, rounding, saga vs 2PC, WebView, availability zones, offline-first, double entry ...).
  Two rules: a ban on storing a SENSITIVE item (card, PAN, secret, ...) is not lifted by a sentence that stores it
  (``_sensitive_storage``), and a negated and an affirmative title sharing two words covering two thirds of the shorter read as
  opposite polarity. Measured in tests/test_contradiction_h58.py: tuned-on 86 of 99 (unmodified detector 29), never-tuned 11 of 37
  (unmodified 9): the lexicon covers what it names and little else.

* AD1 (round 8): the classes the last review found missed, as folds in ``_PHRASES`` and entries in ``CATEGORIES``/``ANTONYMS``: technology swaps
  (thiserror/anyhow, env_logger/tracing, SwiftUI/UIKit, Compose/XML views, DX12/Vulkan/Metal, AES/3DES, generics/trait objects), skipping or
  disabling a safeguard ("skip encryption", "disable MFA", "password only", "retries set to zero") is a negation of that safeguard, "unlimited" and
  "forever" are very large numbers, opt-in vs on by default, stored on the device vs on the server, encryption at rest vs in transit only, views vs
  tables, SCD type 1 vs 2 (history vs overwrite), "roll back" vs "fix forward". An "opposite choices" reason names the words that put each side where
  it is, so a wrong reason ("unsafe blocks" read as blocking) shows. Written first (tests/fixtures/contradiction_h65_heldout.json, 46 contradicting and 40
  consistent pairs, never tuned on): 32 of 46 before, 35 of 46 after, 1 of 40 consistent flagged before and after. The reproductions
  (tests/fixtures/contradiction_h65_tuning.json): 21 of 45 before, 45 of 45 after. The held-out gain is small: the lexicon fixes the classes it names.
  The control that does not depend on any of this is a person reading the accepted decisions that cover the same scope (candidates.covering_accepted).

What is still missed
--------------------
* Contradictions with no shared vocabulary or lexicon entry ("never log personal data" vs "log full
  request bodies including the user's e-mail"): this needs meaning, not words.
* Technology names or opposites not in the lexicons; other languages than English.
* Thresholds stated as ranges or comparators against a different unit family, formulas, percentages of an
  unnamed base; numbers in words above twelve other than the tens (the table is in ``_NUMBER_WORDS``).
* Subjects that are only related by meaning ("never log personal data" vs "log full request bodies"; "only X" vs "X and Y";
  "MD5" vs "SHA-256" is a lexicon entry, "a wiki" vs "ADRs in the repository" is not). Measured on the labelled corpus
  (tests/fixtures/contradiction_corpus.json, 215 contradicting pairs of H40 plus 75 older; 408 consistent pairs):
  the pre-H40 detector caught 121 of the 215 H40 pairs (56%; round-5 reviewers measured 40-60% on their own probes); after
  H40, 191 of 215 (89%) are caught, but 171 of the 215 sit in batches used to tune the lexicon. The only pairs never tuned on (batch
  h40-sealed4, 44 pairs, written before the change) went from 28 (64%) to 33 (75%). Real-world recall is lower still: the
  author of the fixture also wrote the lexicon and every pair is a short, clean, two-sentence decision. 0 false positives in
  408 consistent pairs (the corpus is one author's idea of "consistent" too).
* H49: tests/fixtures/contradiction_h49_sealed.json. Written and measured against the UNMODIFIED detector first: 113 of 141
  contradicting pairs (80.1%) and 19 of 330 consistent pairs flagged (5.8%). Tuned on afterwards: 140 of 141 and 2 of 330. A
  fresh batch written after the tuning and measured once: 57 of 64 (89.1%, the unmodified detector 50 of 64) and 4 of 130
  consistent pairs flagged (3.1%). Still missed there: three-word duplicates, "canary" vs "all at once" without the shared noun,
  "hermetic" tests vs "live staging", single- vs double-entry in other words, a data layer described without "only", session
  cookies vs persistence. Still flagged: internal vs public APIs and staging vs production that pick different tools, a TTL next
  to explicit invalidation. Real-world recall is lower and the false-positive rate on consistent same-path pairs is a few percent.
* Choices in categories that are not listed, and synonyms that are not in ``_PHRASES``/``_ALIASES``.
* Coexisting choices read as conflicts (Postgres for orders, SQLite for tests of orders) and other noise:
  expect warnings that a person dismisses. Measured on tests/test_contradiction_fixture.py, tests/test_contradiction_h9.py and tests/test_contradiction_recall.py.
"""
from __future__ import annotations

import re
import zlib
from functools import lru_cache
from itertools import product

_WORD = re.compile(r"[a-z0-9#+]+")
_SENTENCE = re.compile(r"[.;!?\n]+")
_CONTRACTION = re.compile(r"\b(?:don't|doesn't|didn't|won't|can't|cannot|isn't|aren't|shouldn't|mustn't|never)\b")
_COMMA_NEGATION = re.compile(r",\s*(?:and |but |or )?(?=(?:never|not|no|without|don't|doesn't|won't|cannot)\b)")
_AFTER_MARKER = re.compile(r"\b(?:instead of|rather than)\b")
_REPLACE_WITH = re.compile(r"\b(?:replac(?:e|es|ed|ing)|switch(?:es|ed|ing)? from|migrat(?:e|es|ed|ing) from|"
                           r"mov(?:e|es|ed|ing) away from)\b(.*?)\b(?:with|to)\b")

DUPLICATE_WORDING = 0.6
MIN_DUPLICATE_SHARED = 4
TITLE_RESTATEMENT = 0.6        # two titles with this share of their content words (and TITLE_RESTATEMENT_SHARED of
TITLE_RESTATEMENT_SHARED = 3   # them in common) say the same thing twice
TWIN_SIMILARITY = 0.8          # two sentences this alike repeat each other: not a polarity conflict

NEGATIONS = frozenset("""never not no none nothing nor neither without avoid avoids avoided dont doesnt didnt wont cant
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
    # ---- H71 (round 9): the classes reviewers found missed in their own wording (modes, scopes, safeguards, vendors, cadence)
    (r"\bmutual tls\b|\bmtls\b|\b(?:client|device) certificates?\b|\bclient[- ]cert\b", " mtlsauth "),
    (r"\b(?:shared|static|hard-?coded|long[- ]lived) (?:api[- ]?)?(?:keys?|tokens?|secrets?)\b|\bapi[- ]?keys?\b", " apikeyauth "),
    (r"\b3-?d[- ]?secure\b|\b3ds2?\b|\bthree[- ]d[- ]secure\b", " threeds "),
    (r"\brow[- ]level security\b|\brls\b", " rls "),
    # skipping a named safeguard is its own token (a relative clause "that bypasses RLS" must not read as a rule)
    (r"\b(?:skip|skips|skipped|skipping|omit\w*|bypass\w*|disabl\w*|turn(?:s|ed|ing)? off|switch\w* off|drop\w*|without)\s+(?:the\s+|all\s+|any\s+|a\s+)?(?:\w+\s+){0,2}?rls\b", " norls "),
    (r"\b(?:skip|skips|skipped|skipping|omit\w*|bypass\w*|disabl\w*|turn(?:s|ed|ing)? off|switch\w* off|drop\w*|without)\s+(?:the\s+|all\s+|any\s+|a\s+)?(?:\w+\s+){0,2}?threeds\b|"
     r"\bnever (?:see|sees|get|gets|face|faces|show|shows|trigger\w*)\s+(?:a |an |the )?threeds\b|\bno threeds\b", " nothreeds "),
    (r"\b(?:single|one|sole)\s+(?!reviewer)\w+\s+(?:sign[- ]?offs?|approvals?)\b|\b(?:single|sole)\s+sign[- ]?offs?\b", " 1 approval "),
    (r"\b(?:in|from|via|inside) (?:the |a |each )?(?:request |json |http )?(?:body|payload)\b", " requestbody "),
    (r"\b(?:authenticated|verified|logged[- ]in|current) (?:user )?sessions?\b|\bfrom the sessions?\b|\bsession[- ]derived\b", " fromsession "),
    (r"\b(?:per|by|for each|keyed by|based on)[- ](?:client |source |remote )?ip(?: address(?:es)?)?\b|\bip[- ]based\b", " byip "),
    (r"\bper[- ](?:tenant|account|customer|user|token|api key|organi[sz]ation)\b|\b(?:tenant|account|user)[- ]based\b", " bytenant "),
    (r"\b(?:without|no) (?:a |any |an )?(?:recorded |recording a |recording the |recording )?reasons?\b|\bno reason (?:is )?(?:recorded|required|given|needed)\b|"
     r"\bnot (?:record\w*|log\w*) (?:a |the )?reasons?\b", " noreason "),
    (r"\b(?:with|including|and|plus) (?:a |the |their )?(?:recorded |logged )?reasons?\b|\breasons? (?:is |are )?(?:required|recorded|logged|mandatory)\b", " withreason "),
    (r"\bsplit (?:shipments?|orders?|parcels?|an order|the order|deliver\w+)\b|\bsplit[- ]shipments?\b|\bpartial shipments?\b|"
     r"\bship(?:s|ped|ping)? in (?:two|2|multiple|several) (?:parcels|shipments|packages)\b", " splitship "),
    (r"\b(?:ship|ships|shipped)\s+complete\b|\b(?:single|one) warehouse\b|\bfrom a single\b", " singleship "),
    (r"\b(?:at most|no more than|not more than|only) once (?:per|a|every) \w+\b|\bonce per (?:minute|hour|second|day)\b", " throttled "),
    (r"\b(?:every|each) (?:single )?(?:sample|reading|event|measurement)\b[^.;!?\n]{0,40}\b(?:immediately|right away|at once)\b|"
     r"\b(?:written|write|writes|flush\w*|persist\w*) (?:\w+ ){0,2}(?:immediately|right away|every sample|each sample|every reading)\b", " immediatewrite "),
    (r"\b(?:cannot|can ?not|can't|may not|must not|never) (?:be )?(?:change[ds]?|modif(?:y|ied)|edit(?:ed)?|alter(?:ed)?)\b|\bimmutable\b|"
     r"\bfixed (?:at|once|after|for)\b", " immutable "),
    (r"\b(?:chosen|picked|selected|resolved|determined|decided|set|specified|supplied|passed) (?:\w+ ){0,3}?(?:per|on each|for each|for every|on every) requests?\b|"
     r"\b(?:per|on each|for each|for every|on every) request (?:from|via|using|in) (?:a |the )?(?:header|parameter|cookie)\b", " perrequest "),
    (r"\bstore credit\b|\bcredit notes?\b|\bwallet credit\b", " storecredit "),
    (r"\b(?:original|same) (?:payment )?(?:method|card|instrument)\b|\bback to the (?:card|original)\b", " originalpay "),
    (r"\b(?:only|just|solely|exclusively) (?:by |via |through |over )?e-?mail\b|\be-?mail[- ]only\b|\bsms (?:is |are )?(?:switched|turned) off\b|"
     r"\bno sms\b|\bwithout sms\b|\bsms (?:is |are )?(?:disabled|dropped|removed)\b", " emailonly "),
    (r"\b(?:lowest|cheapest|least expensive)(?: \w+){0,2}? (?:price|cost|quote|rate)\b|\bcheapest\b|\blowest[- ](?:price|cost)\b", " cheapest "),
    (r"\bfastest\b|\bquickest\b|\bshortest (?:transit|delivery|lead) time\b", " fastest "),
    (r"\bhibernate(?:'s)? (?:auto[- ]?)?ddl\b|\bhbm2ddl\b|\bauto[- ]?ddl\b|\blet hibernate (?:create|update|manage|generate)\b[^.;!?\n]{0,20}\bschema\b|"
     r"\bhibernate (?:creates?|updates?|generates?) (?:the |our )?(?:schema|tables)\b", " autoddl "),
    (r"\bno re-?attempts?\b|\bwithout re-?attempts?\b|\bre-?attempts? (?:are )?(?:disabled|not (?:made|allowed))\b", " noretry "),
    (r"\b(?:no|without(?: any)?|never|not|disable[sd]?)\s+(?:automatic(?:ally)?\s+)?(?:re-?runs?|re-?execut\w+|re-?submi\w+|re-?tr(?:y|ies)|run(?:ning)? (?:\w+ )?again)\b", " noretry "),
    (r"\bre-?attempts?\b|\bre-tr(?:y|ies)\b|\bre-?runs?\b|\bre-?execut(?:e|es|ed|ing|ion)\b|\bre-?submi\w+|\brun(?:s|ning)? (?:\w+ )?again\b|\btried again\b|\btry again\b", " retry "),
    (r"\b(?:up[- ]?front|in advance|paid in full)\b", " upfront "),
    (r"\b((?:annual|yearly)\b[^.;!?\n]{0,40}?\b(?:billed|charged|paid|invoiced|collected)(?: in)? )(?:monthly|per month|every month|each month)\b", r"\1 instalment "),
    # ---- H58 (round 7): domain paraphrases (mobile, infrastructure, ML, fintech) folded to one token per concept
    # "public API" / "private endpoint" name an interface's visibility, not network exposure
    (r"\b(?:public|private)(?= (?:apis?|endpoints?|methods?|interfaces?|class(?:es)?|functions?|keys?|repo\w*|packages?|fields?|docs?|documentation|types?|sdks?)\b)", " visibility "),
    (r"\boffline[- ]first\b|\bworks? offline\b|\blocal[- ]first\b", " offlinefirst "),
    (r"\b(?:requires?|needs?) (?:a |an )?(?:network|internet|data|server) (?:connection|access)\b|\bfails? offline\b|\bonline[- ]only\b|"
     r"\balways online\b", " onlineonly "),
    (r"\bnon[- ]?root\b|\bunprivileged\b|\brootless\b|\bwithout root\b", " nonroot "),
    (r"\b(?:as|with|using) (?:the )?root(?: user| privileges?)?\b|\broot user\b|\bprivileged (?:mode|containers?)\b", " rootuser "),
    (r"\b(?:block|blocks|blocked|disable|disables|deny|denies|prevent\w*|forbid\w*) (?:\w+ ){0,2}public\b", " private "),
    (r"\b(?:direct )?ssh (?:is |are )?(?:disabled|blocked|closed|not (?:allowed|permitted))\b|\b(?:no|disable\w*|block\w*|close\w*) (?:direct )?ssh\b",
     " sshclosed "),
    (r"\b(?:open|allow\w*|enable\w*|expos\w*|permit\w*)\b[^.;!?\n]{0,25}\b(?:ssh|port 22)\b|\b(?:ssh|port 22) (?:is |are )?(?:allowed|open|enabled|permitted)\b",
     " sshopen "),
    (r"\bauto[- ]?scal\w*|\bscales? (?:the )?\w+ on\b|\b(?:replicas|pods|instances) (?:are )?added when\b|\bhpa\b|\bhorizontal pod autoscaler\b", " autoscale "),
    (r"\bfixed (?:number|count|size)\b|\bexactly (?:\w+ )?(?:replicas|instances|pods|nodes)\b|\bstatic(?:ally)? (?:sized|replica)\w*", " fixedsize "),
    (r"\bpublic(?:ly)?[- ]?(?:readable|accessible|reachable|facing|available)\b|\bworld[- ]?(?:readable|accessible)\b|\bpublicly\b|"
     r"\bpublic\b(?!\s+(?:apis?|endpoints?|methods?|interfaces?|class(?:es)?|functions?|keys?|repo\w*|packages?|fields?|docs?|documentation|types?|sdks?))|\banonymous(?:ly)? (?:access|read|fetch)\w*|\bexpos\w* (?:\w+ ){0,3}(?:to|on) the internet\b", " public "),
    (r"\bprivate(?:[- ]only)?\b(?!\s+(?:apis?|endpoints?|methods?|interfaces?|class(?:es)?|functions?|keys?|repo\w*|packages?|fields?|docs?|documentation|types?|sdks?))|\binternal[- ]only\b|\bvpc[- ]only\b", " private "),
    (r"\b(?:secrets?|credentials?) (?:manager|store|vault)\b|\bkey vault\b|\bparameter store\b|\bsecrets? (?:are |is )?(?:fetched|read|pulled|loaded) "
     r"(?:from|at)\b", " vault "),
    (r"\benv(?:ironment)?[- ](?:vars?|variables?)\b|\bplain env\b", " envvars "),
    (r"\bfixed (?:random )?seeds?\b|\bpinned seeds?\b|\bseeds? (?:are |is )?(?:fixed|pinned|set)\b|\bdeterministic seeds?\b", " fixedseed "),
    (r"\brandom seeds?\b|\bseeds? (?:are |is )?(?:unset|random|drawn at random|not set)\b|\bunset seeds?\b|\bseeds? unset\b|"
     r"\bleave the (?:random )?seed unset\b", " randomseed "),
    (r"\bdefault (?:\w+ )?(?:threshold|cutoff)\b|\b(?:threshold|cutoff)s? (?:stays?|remains?|is|at) (?:at )?(?:the )?(?:default )?0p5\b|"
     r"\b0p5 (?:threshold|cutoff)\b|\bthe default (?:0p5 )?cutoff\b", " defaultthreshold "),
    (r"\b(?:choose|pick|select|tune|optimi[sz]e)s? (?:\w+ ){0,4}(?:threshold|cutoff)\b|\b(?:threshold|cutoff)s? (?:is |are )?(?:chosen|picked|selected|tuned|"
     r"optimi[sz]ed)\b|\b(?:cutoff|threshold) (?:that )?maximi[sz]es\b", " tunedthreshold "),
    (r"\bgroup(?:ed)? (?:k[- ]?fold|split|cross[- ]validation)\b|\bsplit (?:\w+ ){0,2}by (?:subject|patient|user|customer|account|group|household)\b|"
     r"\bsame (?:patient|subject|user|customer|account) (?:\w+ ){0,3}same (?:fold|split)\b", " groupsplit "),
    (r"\bshuffl\w+ (?:and )?(?:then )?split\w*|\brandom\w* (?:(?:row|record|sample)[- ]level )?(?:\w+ ){0,3}split\w*\b", " randomsplit "),
    (r"\b(?:fit|fitted|fitting|learn|learned)\w* (?:\w+ ){0,3}(?:on|in|inside|within) (?:each |the |a )?(?:training|train)\b[^.;!?\n]{0,25}\bonly\b|"
     r"\b(?:training|train)[- ](?:fold|set|split|data)s? only\b|\bonly (?:on |in )?(?:the )?(?:training|train) (?:fold|set|split|data)s?\b", " trainonly "),
    (r"\b(?:fit|fitted|fitting|standardi[sz]e|normali[sz]e|scale)\w* (?:\w+ ){0,3}(?:the |whole |full |entire )*(?:whole|full|entire|complete) "
     r"(?:dataset|data set|data)\b|\bbefore (?:the |any )?(?:train[- ]?test )?split\w*\b|\b(?:whole|full|entire) dataset first\b", " fulldata "),
    (r"\b(?:test|holdout|hold[- ]out|held[- ]out) (?:split|set|data)s? (?:is |are )?(?:touched|scored|used|read|evaluated) (?:only )?(?:once|a single time)\b|"
     r"\b(?:touch|score|evaluate|use|read)s? (?:the |on the )?(?:test|holdout|hold[- ]out|held[- ]out) (?:split|set|data)s? (?:only )?once\b|"
     r"\bonly (?:scored |touched |used )?(?:once|after model selection|for the final)\b", " testonce "),
    (r"\b(?:tun\w+|select\w*|pick\w*|choos\w*|optimi[sz]\w*|scor\w*) (?:\w+ ){0,5}(?:against|on|using|with|by) (?:the |a )?(?:test|holdout|hold[- ]out|"
     r"held[- ]out) (?:split|set|data)s?\b", " testtuning "),
    (r"\bbanker'?s?[- ]rounding\b|\bhalf[- ](?:to[- ])?even\b|\bround(?:ing)? half[- ]even\b", " halfeven "),
    (r"\bhalf[- ]up\b|\bround(?:ing)? half up\b|\bround(?:ed|s)? up\b", " halfup "),
    (r"\bsagas?\b|\bcompensat\w+ (?:transactions?|actions?|steps?)\b|\bcompensates? failures?\b", " saga "),
    (r"\btwo[- ]phase commit\b|\b2pc\b|\bdistributed transactions?\b|\bxa transactions?\b", " twophasecommit "),
    (r"\bweb[- ]?views?\b|\bhybrid (?:app|shell)\b|\bhosted (?:web )?pages?\b|\bin[- ]app browser\b", " webview "),
    (r"\bnatively\b|\bnative (?:ui|screens?|views?|code|apps?|swift|kotlin)\b|\bnative swift\b|\bswift or kotlin\b", " nativemobile "),
    (r"\bswiftui\b", " nativemobile swiftui "),
    (r"\bjetpack compose\b", " nativemobile jetpackcompose "),
    (r"\bkey ?chain\b|\bkey ?store\b|\bencrypted (?:preferences|storage|store)\b|\bsecure enclave\b", " keystorage "),
    (r"\bshared ?preferences\b|\buser ?defaults\b|\basync ?storage\b|\bplain (?:preferences|prefs)\b|\bnsuserdefaults\b", " plainprefs "),
    (r"\b(?:no|never|not|without)\b[^.;!?\n]{0,40}\bbefore (?:the |a )?(?:user |customer )?(?:gives? |has |is |have )?(?:given |granted )?consent\w*|"
     r"\buntil (?:the )?(?:user |consent )[^.;!?\n]{0,25}(?:accept|consent|agree|grant)\w*|\bafter (?:the )?(?:user )?consent\w*|"
     r"\bonly (?:with|after|once) (?:the )?(?:user'?s? )?consent\b", " afterconsent "),
    (r"\b(?:at|on) (?:app |application )?(?:launch|startup|start|first open|first run)\b|\bapplication\.oncreate\b|\bapp ?delegate\b|"
     r"\bwhen the app (?:starts|launches|opens)\b", " atlaunch "),
    (r"\bface id\b|\btouch id\b|\bfingerprints?\b|\bbiometric\w*\b|\bface unlock\b", " biometric "),
    (r"\b(?:4|6|four|six)[- ]digit pin\b|\bpin code\b|\bpin only\b|\bpasscodes?\b|\b(?:with|by|via) (?:a |the )?pin\b", " pincode "),
    # "rejects any image without a signature" REQUIRES one: fold it before the negation ("without") is read
    (r"\b(?:rejects?|blocks?|denies|refuses?|fails?) ([^.;!?\n]{0,40}?)\bwithout\b", r" require \1 with "),
    (r"\bunsigned\b|\bsignatures? (?:are |is )?optional\b|\bunverified (?:images?|artifacts?|packages?)\b", " unsigned "),
    (r"\b(?:cosign|sigstore|notary)\b|\bsignatures?\b|\bsigned\b", " signed "),
    (r"\b(?:io1|io2)\b|\bprovisioned[- ]iops\b", " provisionediops "),
    (r"\bgp[23]\b|\bgeneral[- ]purpose (?:ssd |volumes? )?\b", " generalssd "),
    (r"\bst1\b|\bsc1\b|\bhdd\b|\bthroughput[- ]optimi[sz]ed\b", " hddvolume "),
    (r"\bnvme\b|\binstance[- ]store\b|\blocal ssd\b", " nvmevolume "),
    (r"\bmulti[- ]az\b|\b(?:multiple|several|two|three|2|3) (?:availability )?zones\b|\bacross (?:\w+ )?(?:availability )?zones\b|\bsecond zone\b|\bzone[- ]redundan\w+", " multiaz "),
    (r"\bsingle[- ](?:availability[- ])?(?:az|zone)\b|\b(?:one|1) (?:availability )?zone\b|\bsingle az\b", " singleaz "),
    (r"\bremote (?:locked )?(?:backend|state)\b|\bstate (?:lives |is stored |stored )?in (?:an? )?(?:s3|gcs|remote|locked)\b|\bstate locking\b|\bdynamodb locking\b",
     " remotestate "),
    (r"\b(?:class[- ]weights?|weights? the (?:minority|rare) class|cost[- ]sensitive)\b", " classweights "),
    (r"\bsmote\b|\boversampl\w+|\bsynthetic (?:minority )?(?:examples?|samples?)\b|\bundersampl\w+", " resampling "),
    (r"\bdrift (?:alerts?|monitor\w*|detect\w*|triggers?|signals?)\b|\btriggered by (?:the )?drift\b|\bwhen (?:\w+ )?drift\b|\bevent[- ]driven retrain\w*|"
     r"\bonly when [^.;!?\n]{0,20}\bfire", " drifttrigger "),
    (r"\bdouble[- ]entry\b|\bdebit and (?:a )?(?:matching )?credit\b|\bdebits? and credits?\b", " doubleentry "),
    (r"\bsingle[- ]entry\b|\b(?:running |single )balance (?:column|field|value)\b|\bbalances? (?:column|field) (?:per|on) (?:the )?account\b|"
     r"\bupdated in place\b|\brunning balance\b", " singleentry "),
    (r"\bpurg\w+ (?:\w+ ){0,3}(?:audit|ledger|journal|history)\b|\b(?:delet|eras|remov|truncat|purg)\w* (?:\w+ ){0,3}(?:audit|ledger|journal) "
     r"(?:entries|rows|records)\b(?! (?:after|older|past|beyond))|\b(?:audit|ledger) (?:entries|rows|records) (?:can be |may be )?(?:deleted|purged|erased)\b|"
     r"\bpurge audit\b", " mutable "),
    (r"\bon (?:their|his|her|its) own\b|\bsingle (?:operator|approver|person|agent|reviewer|staff)\b|\b(?:one|1) (?:operator|approver|person|agent|reviewer|"
     r"staff member|support agent)\b|\bunilateral\w*|\bwithout (?:a |any )?second\b", " automatic "),
    (r"\b(?:two|2) (?:approvals?|approvers?|reviewers?|people|staff|persons?)\b|\btwo[- ]key\b|\bcounter[- ]?sign\w*|\bsecond approver\b", " manual "),
    (r"\bin the background\b|\bbackground (?:sync|work|refresh|fetch|task|job)s?\b|\bperiodic(?:ally)?\b|\bscheduled (?:sync|worker|refresh)\b", " bgwork "),
    (r"\b(?:when|once) the (?:user )?opens? the app\b|\bon (?:app )?foreground\b|\bforeground\b|\bon (?:app )?(?:open|launch|start)\b", " foreground "),
    # H58 second pass: wording families seen in a held-out draft (it is a tuned-on batch from here on)
    (r"\b(?:second|another|other|secondary|disaster[- ]recovery|dr|additional) regions?\b|\bcross[- ]region\b", " multiregion "),
    (r"\b(?:only )?(?:in|to|within) the (?:primary|single|one|same|home) region\b|\bprimary region only\b|\bnever leave(?:s)? the region\b", " singleregion "),
    (r"\bdead[- ]letter\w*|\bdlq\b|\bpark(?:ed|s)? (?:\w+ )?(?:for|until) (?:review|inspection)\b", " deadletter "),
    (r"\b(?:drop|discard|delete|ignore|throw away)s? (?:\w+ ){0,3}(?:messages?|events?|jobs?)\b|\bworker discards\b|\bthe worker discards\b", " discardfailed "),
    (r"\bcontinuous(?:ly)?\b|\breal[- ]time stream\w*", " automatic "),
    (r"\ballow(?:s|ed)? all (?:outbound|egress|inbound|ingress|traffic)\b|\bany host\b|\bany destination\b|\ball outbound\b", " wildcard "),
    (r"\bfollows? (?:the )?(?:system|device|os|user'?s?) (?:theme|setting|settings|preference|preferences|appearance)\b|\bswitch(?:es)? with the (?:device|system)\b", " followsystem "),
    (r"\bregardless of (?:the )?(?:device|system|os|user)\b|\bfixed to (?:light|dark)\b|\balways (?:uses? )?(?:the )?(?:light|dark)\b|\bnever follows?\b", " fixedappearance "),
    (r"\buniversal links?\b|\bapp links?\b|\bassociated domains?\b|\bhttps links? open the app\b", " universallink "),
    (r"\bcustom (?:url )?schemes?\b|\b[a-z][a-z0-9]+:// ?(?:links?|urls?)?", " customscheme "),
    (r"\bopt[- ]?in\b|\bwith (?:the )?user'?s? (?:consent|opt[- ]?in|permission)\b|\bonly if the user agrees\b|\bunless the user agrees\b", " optin "),
    (r"\bwithout (?:asking|prompting|permission|consent)\b|\bsilently\b|\bon every (?:crash|launch|event|start)\b|\bautomatically on every\b|"
     r"\b(?:send|upload|collect)s? [^.;!?\n]{0,40}\bautomatically\b", " automatic "),
    (r"\bwhen (?:a |the )?feature needs? (?:it|them)\b|\bat the point of use\b|\bjust[- ]in[- ]time\b|\bwhen (?:it is )?needed\b|\bin[- ]context\b", " justintime "),
    (r"\bfirst (?:launch|open|run|start)\b", " atlaunch "),
    (r"\bjson files?\b|\bflat files?\b|\bplist\b", " jsonfiles "),
    (r"\b(?:in[- ])?(?:memory|ram)[- ]only\b|\bonly in (?:memory|ram)\b", " nodisk inmemory "),
    (r"\bforce(?:s|d)?\b|\bforcing\b", " require "),
    (r"\bsingle[- ]activity\b|\bone activity(?! per)\b|\bone window\b", " singleactivity "),
    (r"\bactivity per screen\b|\bone activity per\b|\b(?:each|every) screen (?:is|has) (?:its own|an?) activity\b|\bmultiple activities\b", " multiactivity "),
    (r"\bidfa\b|\bgaid\b|\badvertis\w+ (?:identifier|id)\b|\bad id\b", " advertisingid "),
    (r"\b(?:resettable|random|app[- ]scoped) (?:install|instance|app) ids?\b|\binstall ids?\b|\binstance ids?\b", " installid "),
    (r"\bpost[- ]event\b|\bafter the (?:event|decision|outcome|prediction)\b|\bfields? recorded after\b|\bfuture (?:data|values?|information)\b|\blabel leak\w*", " futuredata "),
    (r"\bavailable at (?:prediction|inference|serving|request|decision) time\b|\bat prediction time\b|\bknown at (?:prediction|decision) time\b", " predictiontime "),
    (r"\bdedup\w*|\bduplicates? (?:are |is )?removed\b|\bremov\w* (?:\w+ ){0,2}duplicat\w+|\bnear[- ]duplicates? (?:are )?removed\b", " dedupe "),
    (r"\b(?:leave|keep|retain)s? (?:\w+ ){0,2}duplicat\w+|\bduplicates? (?:are |is )?(?:kept|retained|fine|ok|reflect)\b", " keepduplicates "),
    (r"\bshadow(?:[- ]mode| deploy\w*)?\b|\bdark[- ]launch\b", " shadow "),
    (r"\b(?:replac\w+|switch\w*|cut[- ]?over|promot\w+) (?:\w+ ){0,6}(?:immediately|at once|the moment|right away)\b|\bimmediately (?:\w+ ){0,3}(?:live|production)\b", " bigbang "),
    (r"\bhuman (?:annotat\w+|label\w*)\b|\bannotators?\b|\bmanual(?:ly)? label\w*|\bhuman[- ]in[- ]the[- ]loop\b", " manual "),
    (r"\bautomatic(?:ally)? (?:generat\w+|label\w*)\b|\bself[- ]training\b|\bpseudo[- ]?label\w*|\bgenerate\w* (?:\w+ ){0,3}automatically\b", " automatic "),
    (r"\bgpus?\b|\ba100s?\b|\bh100s?\b|\bcuda\b", " gpu "),
    (r"\bcpus?\b|\bcpu[- ]only\b", " cpu "),
    (r"\boriginal (?:payment )?(?:method|card|account|instrument|source)\b|\bsame (?:card|account|method|instrument)\b", " originalmethod "),
    (r"\b(?:a )?different (?:\w+ ){0,2}(?:account|card|method|destination)\b|\bany account\b|\bany destination\b", " otherdestination "),
    (r"\blet(?:s|ting)? (?:them|it|these|those) (?:through|pass)\b|\bflag\w* (?:\w+ ){0,4}(?:but|and) (?:let|allow|approve)\b|\bapproved and reviewed afterwards\b", " nonblocking "),
    # ---- H49: paraphrases folded to one token (round-6 misses), before any other fold can consume their words
    (r"\bvanilla[- ]extract\b", " vanillaextract "),
    (r"\breact[- ]router(?:[- ]dom)?\b|\breach[- ]router\b", " reactrouter "),
    (r"\btanstack[- ]router\b", " tanstackrouter "),
    (r"\breact[- ]hook[- ]form\b", " reacthookform "),
    (r"\bend[- ]to[- ]end\b", " e2e "),
    (r"\bservice[- ]to[- ]service\b|\bmachine[- ]to[- ]machine\b|\binternal calls?\b", " s2s "),
    (r"\bunit[- ](?:tests?|testing|suites?)\b", " unittests tests "),
    (r"\bnon[- ]idempotent\b", " nonidempotent "),
    (r"\b(?:(?:tanstack|react)[- ]query[^.;!?\n]*\bonly\b|only (?:with |via |using )?(?:tanstack|react)[- ]query\b)", r" reactqueryonly \g<0> "),
    (r"\b(?:api|server|fetched|remote|backend) (?:state |data )?(?:is |are )?(?:stored|kept|held|managed|lives?) in "
     r"(?:redux|zustand|mobx|the store)\b", r" apidatainstore \g<0> "),
    (r"\brolling (?:updates?|deploy\w*|releases?|upgrades?|restarts?)\b|\brolling\b", " rolling "),
    (r"\b(?:all|every) (?:the )?(?:instances?|nodes?|servers?|pods?|hosts?|replicas?)\b[^.;!?\n]{0,25}"
     r"\b(?:at once|single step|simultaneous\w*)\b|\bbig[- ]bang\b", " bigbang "),
    (r"\boffline\b|\bno (?:test |tests )?(?:makes? )?(?:a )?network calls?\b|\b(?:must |do |does )?not (?:touch|use|call|hit|access) "
     r"(?:the )?(?:network|internet)\b|\bnetwork access is (?:blocked|disabled)\b|\bwithout (?:the |any )?(?:network|internet)\b|"
     r"\brecorded (?:fixtures|responses|cassettes)\b", " offline "),
    (r"\b(?:live|real|shared) (?:staging )?(?:apis?|services?|network|endpoints?)\b|\bstaging (?:network|apis?|environment|services?)\b|"
     r"\b(?:hit|hits|call|calls) (?:the )?(?:staging|live|real)\b|\bover the network\b", " livenetwork "),
    (r"\b(?:in|inside|within) (?:the |our |a )?(?:repo|repository|source tree)\b|\bnext to (?:the )?(?:code|source)\b|"
     r"\bversioned with (?:the )?code\b|\bmarkdown(?: files?)? in docs\b|\bdocs?/", " repodocs "),
    (r"\bwiki\b|\bconfluence\b|\bnotion\b|\bgoogle docs?\b|\bsharepoint\b", " wiki "),
    (r"\bworm\b", " immutable "),
    (r"\beditable\b|\b(?:can|may|could) (?:also )?be (?:edited|updated|modified|changed|overwritten|rewritten|amended)\b|"
     r"\b(?:edit|update|modify|amend)\w* (?:\w+ ){0,2}(?:in place|directly)\b|"
     r"\b(?:admins?|administrators?|finance|users?|staff|operators?) (?:can|may) (?:edit|update|modify|amend)\b", " mutable "),
    (r"\bopaque (?:session |access |bearer )?(?:ids?|tokens?|identifiers?|handles?)\b|\bserver[- ]side (?:session|lookup|state)\b|"
     r"\blooked up (?:in|on) (?:the )?(?:server|redis|database)\b", " serversession "),
    (r"\bmaker[- ]?checker\b|\bfour[- ]eyes\b|\btwo[- ]person (?:rule|approval|review)\b|\bdual (?:control|approval)\b|"
     r"\bsecond (?:person|reviewer|approver)(?: must)? (?:approv\w*|review\w*|sign\w*)\b", " manual "),
    (r"\bauto[- ]?approv\w*|\bapproved (?:automatically|by the system)\b|\breleased automatically\b", " automatic "),
    (r"\bregardless of\b|\birrespective of\b|\bwarnings? only\b|\badvisory\b|\binformational\b|\bnon[- ]?blocking\b|"
     r"\bpipeline continues\b|\b(?:(?:do|does|will|would|should) not|never) (?:stop|block|halt|prevent|fail)(?=\s+(?:\w+\s+){0,3}"
     r"(?:from (?:build\w*|run\w*|merg\w*|deploy\w*|releas\w*)|the (?:pipeline|build|run|release|merge)|merges|deploy\w*|"
     r"releas\w*|builds?|pipeline\w*))", " nonblocking "),
    (r"\b(?:block|decline|reject)(?:s|ed|ing)? (?:\w+ ){0,2}(?:transactions?|payments?|requests? above)\b|\bblock(?:s|ed|ing)? (?:the |all |any )?(?:merge|merges|pull|pr|prs|deploy\w*|releas\w*|build\w*|pipeline\w*|mart\w*|"
     r"run\w*|promotion\w*|rollout\w*|publish\w*|load\w*|job\w*|ci)\b|"
     r"\b(?:fail|fails|failed|stops?|halts?|breaks?) the (?:pipeline|build|run|job|deploy\w*|release)\b", " blocking "),
    (r"\bwithout (?:any )?(?:restrictions?|limits?|constraints?|checks?)\b|\bfreely\b|\bnot (?:be )?checked for compatibility\b|"
     r"\bno compatibility (?:checks?|rules?|guarantees?)\b|\bunrestricted\b|\bat will\b", " unrestricted "),
    (r"\bnever (?:be )?(?:made|introduced|shipped|released|allowed|permitted)\b", " forbid "),
    (r"\b(?:in )?the same (?:deploy\w*|release|rollout|commit|pull request|change)\b|\btogether with\b", " together "),
    (r"\b(?:in )?a later (?:release|deploy\w*)\b|\b(?:subsequent|separate|next) (?:release|deploy\w*)\b", " later "),
    (r"(?:\.env\b|\b(?:env|environment|dotenv)[- ]files?\b)", " dotenv "),
    (r"\bnot[- ]null(?:able)?\b|\bnon[- ]null(?:able)?\b", " nonnull "),
    (r"\braw sql\b|\bplain sql\b|\bhand[- ]?(?:written|rolled) sql\b|\bsql strings?\b", " rawsql "),
    (r"\bcss[- ]modules?\b", " cssmodules "),
    (r"\bstyled[- ]components?\b", " styledcomponents "),
    (r"\bcss[- ]in[- ]js\b", " cssinjs "),
    (r"\btailwind(?:[- ]?css)?\b|\butility[- ](?:first|class(?:es)?)\b", " tailwind "),
    (r"\b(?:react|tanstack)[- ]query\b", " reactquery "),
    (r"\bapollo client\b", " apollo "),
    (r"\bsession[- ]?storage\b", " sessionstorage "),
    (r"\b(?:window\.)?local[- ]?storage\b|\bbrowser(?:'s)? (?:persistent )?(?:key-value )?storage\b", " localstorage "),
    (r"\bhttp-?only\b", " "),
    (r"\bcookies?\b", " cookie "),
    (r"\bserver[- ]side sessions?\b|\bsession store\b|\bserver sessions?\b", " serversession "),
    (r"\bstateless (?:jwts?|tokens?)\b|\bjson web tokens?\b|\bjwts\b", " jwt "),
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
    # retry policy (H29): "never retry" and "fail fast" are one side, "right away" is the other
    (r"\b(?:never|do(?:es)? not|will not|should not|must not|won't|don't) retry(?=\s+(?:non|unsafe|on|when|if|for|after|unless|beyond|past|more|"
     r"forever|indefinitely|post|put|4xx|5xx|client|until|only|with))\b", " retryguard "),
    (r"\b(?:never|do(?:es)? not|will not|should not|must not|won't|don't) retry\b|\bno retr(?:y|ies)\b|\bwithout retr(?:y|ies)\b|"
     r"\bno (?:second |further |more |additional )?attempts?\b|\bfail[- ]fast\b|\bnot (?:be )?retried\b", " noretry "),
    (r"\bright away\b|\bat once\b|\bzero[- ]delay\b|\bno delay\b|\bimmediate(?:ly)?\b|\binstant(?:ly)?\b", " immediately "),
    (r"\bback[- ]?off\b|\bexponential(?:ly)?\b|\bjitter\w*\b|\bgrowing delays?\b", " backoff "),
    # state held in memory vs persisted
    (r"\bram\b|\bmemory[- ]only\b|\bheld in memory\b|\bvolatile\b", " inmemory "),
    # data / ML
    (r"\bneural[- ]net(?:work)?s?\b|\bdeep[- ](?:neural|learning)\b|\bfeed[- ]?forward (?:net|network)s?\b", " neuralnet "),
    (r"\bgradient[- ]boost\w*(?: (?:decision )?trees?)?\b|\bboosted trees?\b|\bgbdt\b|\bgbm\b", " gbdt "),
    (r"\brandom[- ]forests?\b", " randomforest "),
    (r"\blogistic regression\b", " logreg "),
    (r"\bdelta (?:lake|tables?|format)\b", " delta "),
    (r"\bapache iceberg\b|\biceberg\b", " iceberg "),
    (r"\bweights (?:and|&) biases\b|\bw&b\b|\bwandb\b", " wandb "),
    (r"\bfull[- ]refresh\w*\b|\bfull[- ](?:load|reload|rebuild)s?\b|\bfrom scratch\b|\btruncate[- ]and[- ](?:re)?load\b", " fullrefresh "),
    (r"\bnative fetch\b|\bplain fetch\b|\braw fetch\b|\bbare fetch\b|\bfetch api\b|\bwindow\.fetch\b|\baxios\b|\buse ?effect\b", " plainfetch "),
    (r"\bgolang\b|\b(in|with|using|use|to|for) go\b(?! to\b| ahead| live| through)", r" \1 golang "),
    (r"\blocal time(?: ?zones?)?\b|\bwall[- ]clock\b|\buser'?s? (?:local )?time ?zones?\b", " localtime "),
    (r"\bblue[- ]green\b", " bluegreen "),
    (r"\bcanary\b|\bcanaries\b", " canary "),
    (r"\bmonetary\b", " money "),
    (r"\bdecimals?\b|\bfixed[- ]precision\b|\bnumeric\(", " decimal "),
    (r"\bturn(?:ed|s|ing)? on\b|\bswitch(?:ed|es|ing)? on\b", " enable "),
    (r"\bturn(?:ed|s|ing)? off\b|\bswitch(?:ed|es|ing)? off\b", " disable "),
    # ---- H40: morphology and paraphrase folds, so that one concept is one token before any lexicon runs
    # negating prefixes on known verbs ("uncompressed" = "not compressed"), and "never updated" = immutable rows
    (r"\bun(compressed|encrypted|cached|indexed|sharded|authenticated|validated|paginated|batched|deduplicated)\b",
     r" not \1 "),
    (r"\bappend[- ]only\b|\binsert[- ]only\b|\bwrite[- ]once\b|\b(?:never|not|no longer) (?:be )?(?:updat|modif|mutat|chang|overwritt?|edit)\w*",
     " immutable "),
    (r"\btime[sd]? out\b|\btime-?outs?\b", " timeout "),
    (r"\bargon2\w*", " argon2 "),
    (r"\bulids?\b", " ulid "),
    # retry: removing retries is "never retry"; a constant delay is the "no backoff" side
    (r"\b(?:remove|drop|disable|eliminate|delete|get rid of|stop doing|do away with)\s+(?:all\s+|the\s+|any\s+)?(?:automatic\s+)?"
     r"retr(?:y|ies|ying)\b", " noretry "),
    (r"\bconstant (?:retry )?(?:delay|interval|wait)s?\b|\bfixed (?:retry )?(?:delay|interval|wait)s?\b|"
     r"\bflat (?:delay|interval)\b|\blinear (?:delay|backoff)\b|\bno backoff\b|\bwithout (?:exponential )?backoff\b", " constantdelay "),
    # disk
    (r"\b(?:never |not |no )(?:write|writes|written|persist|persists|save|saves)\s+(?:anything\s+|state\s+|data\s+|files?\s+)?(?:to|on|onto) "
     r"(?:the )?(?:local )?(?:disk|filesystem|file system)\b|\bdiskless\b|\bno (?:local )?disk\b|\bread[- ]only (?:file ?system|root)\b|"
     r"\bdoes not touch (?:the )?disk\b", " nodisk "),
    (r"\bon[- ]disk\b|\b(?:write|writes|written|persist|persists|save|saves|cached?) (?:\w+ ){0,3}(?:to|on) (?:the )?(?:local )?disk\b|"
     r"\bdisk[- ](?:backed|cache|based)\b|\bfile ?system cache\b|\bcached? on (?:local )?disk\b", " ondisk "),
    # in-process state vs shared stores, inline vs queued work
    (r"\bin[- ]line\b|\bin the request (?:handler|path|cycle|thread)\b|\bwithin the request\b|\binside the (?:request )?handler\b", " inline "),
    (r"\b(background (?:worker|job|task|process)s?|(?:work|job|task) queues?|enqueue[sd]?|queued (?:job|task|work)s?|deferred work)\b",
     r" \1 deferred "),
    # automation vs a person: "promoted by CI" is automatic, "a human approves" is manual
    (r"\b(?:promot|deploy|releas|merg|publish)\w* (?:automatically )?(?:by|via|through|from) (?:the )?(?:ci|pipeline|bot)\b|"
     r"\bautomatic on merge\b|\bpipeline promotes\b|\bwithout (?:any |further |additional )?(?:human )?(?:approval|review|sign[- ]?off)\b|\bno approval\b",
     " automatic "),
    (r"\b(?:a )?(?:human|person|engineer|operator|manager|dba)s? (?:approves?|signs? off|applies)\b|"
     r"\bmanual (?:gate|approval|step|review|sign[- ]?off)s?\b|\b(?:needs?|requires?) (?:\w+ ){0,2}?(?:approval|sign[- ]?off)\b",
     " manual "),
    # transport security
    (r"\bplain[- ]?http\b|\bhttp only\b|\bunencrypted\b|\bclear[- ]?text\b|\bwithout (?:tls|ssl|encryption)\b|\binsecure http\b|\bnot encrypted\b",
     " insecurehttp "),
    (r"\bhttps\b|\bmtls\b|\bssl\b|\bencrypted\b|\bencryption\b", " securehttp "),
    # libraries and platforms
    (r"\bnative[- ]tls\b|\bopenssl\b|\blibssl\b", " openssl "),
    (r"\bglib[- ]?c\b|\bgnu libc\b", " glibc "),
    (r"\basync[- ]std\b", " asyncstd "),
    (r"\bray[- ]?tune\b|\bray\.tune\b", " raytune "),
    (r"\brestructured[- ]?text\b|\brst\b", " restructuredtext "),
    (r"\bmark[- ]?down\b", " markdown "),
    (r"\brfc[- ]?(?:7807|9457)\b|\bproblem[- ]details?\b|\bproblem\+json\b|\bapplication/problem\b", " rfc7807 "),
    (r"\bk[- ]?fold\b|\b\d+[- ]fold\b|\bcross[- ]validation\b|\bshuffled (?:\w+ )?splits?\b|\brandom (?:train[/ -]?test )?splits?\b",
     " randomsplit "),
    (r"\btemporal (?:split|validation|holdout)s?\b|\btime[- ](?:based|ordered) (?:split|validation)s?\b|\bchronological (?:split|order)\b|"
     r"\bout[- ]of[- ]time\b|\bwalk[- ]forward\b|\bsplit by (?:time|date)\b|\btrain on the past\b|\btime[- ]series split\b", " temporalsplit "),
    (r"\b(?:latest|most recent|current|newest) snapshots?\b", " latestsnapshot "),
    (r"\bpoint[- ]in[- ]time\b|\bas[- ]of (?:join|timestamp|the label)s?\b|\btime[- ]travel\b", " pointintime "),
    (r"\bgithub actions?\b", " githubactions "),
    (r"\bgitlab[- ]ci\b", " gitlabci "),
    (r"\bcontinuous integration\b|\bci/cd\b", " ci "),
    (r"\bamazon ses\b|\bsimple email service\b", " ses "),
    (r"\bopen[- ]?id connect\b|\boidc\b|\boauth ?2?(?:\.0)?\b|\boauth2\b", " oauth "),
    (r"\bapi[- ]keys?\b|\bstatic keys?\b|\bbasic auth\b", " apikeyauth "),
    (r"\bmerge commits?\b", " mergecommit "),
    (r"\bsquash(?:ed|es|ing)?(?: (?:and )?merg\w*)?\b", " squash "),
    (r"\brebase(?:s|d)?(?: (?:and|then) merge)?\b|\bfast[- ]forward(?: only)?\b", " rebasemerge "),
    (r"\bhelm(?: charts?)?\b", " helm "),
    (r"\bkustomize\w*\b", " kustomize "),
    (r"\bsnake[ _-]?case\b", " snakecase "),
    (r"\bcamel[ _-]?case\b", " camelcase "),
    (r"\bpascal[ _-]?case\b", " pascalcase "),
    (r"\bkebab[ _-]?case\b", " kebabcase "),
    (r"\biso[- ]?8601\b|\brfc[- ]?3339\b", " iso8601 "),
    (r"\bepoch(?: milli(?:second)?s| seconds| time)?\b|\bunix (?:time|timestamps?)\b", " epoch "),
    (r"\bserver[- ]sent events?\b|\bsse\b", " sse "),
    (r"\bweb[- ]?sockets?\b", " websocket "),
    (r"\blong[- ]poll\w*|\bpolling\b|\bpolls?\b", " longpolling "),
    (r"\breact[- ]native\b", " reactnative "),
    (r"\bnatively\b|\bnative (?:ios|android|mobile|apps?|clients?)\b|\bswift (?:and|&) kotlin\b|\bkotlin (?:and|&) swift\b", " nativemobile "),
    (r"\bdebian[- ]slim\b", " debian "),
    (r"\bself[- ]hosted\b|\bon[- ]prem(?:ises?)?\b|\bin[- ]house\b", " selfhosted "),
    (r"\bmulti[- ]region\w*|\bmultiple regions\b|\bactive[- ]active\b|\bseveral regions\b", " multiregion "),
    (r"\bsingle[- ]region\b|\bone region\b|\bonly (?:to|in) (?:the )?[a-z]{2}-[a-z]+-\d\b", " singleregion "),
    (r"\b(?:commit|push)\w* (?:directly|straight) (?:to|into) (?:main|master|trunk)\b|\bdirectly (?:to|on) (?:main|master)\b", " directmain "),
    (r"\bpull[- ]requests?\b|\bfeature branch\w*|\bmerge requests?\b", " pullrequest "),
    (r"\borigin servers?\b|\bserve\w* (?:\w+ )?directly from (?:the )?origin\b", " nocdn "),
    (r"\bany origin\b|\ball origins\b|\bwildcard\b|\bacao: \*", " wildcard "),
    (r"\ballow[- ]?list\w*|\bwhitelist\w*|\bown domains\b", " allowlist "),
    (r"\bencrypt(?:s|ing)?\b", " securehttp "),
    (r"\bsha[- ]?(1|224|256|384|512)\b", r" sha\1 "),
    (r"\bsingle sign[- ]on\b|\bsso\b|\bidentity provider\b|\bidp\b|\bcompany login\b", " sso "),
    (r"\blocal (?:user ?names?|accounts?|logins?|passwords?)\b|\busername and password\b|\bown passwords?\b", " localaccount "),
    (r"\breact[- ]context\b|\bcontext api\b", " reactcontext "),
    (r"\bcron ?jobs?\b", " cronjob "),
    (r"\bin parallel\b|\bparalleli[sz]\w*|\bconcurrently\b", " parallel "),
    (r"\bserially\b|\bone after another\b|\bsequentially\b", " serial "),
    (r"\bpre[- ]?(?:started|warmed|provisioned)\b|\bwarm (?:pool|standby|instances?)\b|\bwarm\b", " warm "),
    (r"\bcold[- ]start\w*|\bon[- ]demand\b|\bcold\b", " cold "),
    (r"\bin the url(?: path)?\b|\burl path\b|\bpath prefix\b|/v\d\b", " urlpath "),
    (r"\breal[- ]?time\b|\bat request time\b|\bper[- ]request\b|\bon each request\b|\bin the request path\b", " online "),
    (r"\bpre[- ]?(?:comput|calculat|aggregat)\w*|\bmaterializ\w*|\bnightly batch\b", " precomputed "),
    (r"\b(?:in order |so as )?to (?:avoid|prevent)\b[^.;!?\n]*", " "),
    (r"\bstop(?:s|ped)?\s+(?=immediately|at once|right away|instantly|abruptly)", " halt "),
    (r"\bbranch(?:es)?\b", " pullrequest "),
    (r"\bi/o\b", " io "),
    (r"\bshut ?down\b|\bsigterm\b|\bterminat(?:e|es|ed|ion|ing)\b", " shutdown "),
    (r"\bfull[- ]text search\b", " postgresfts "),
    (r"\bshared (?:schema|table|database)\b|\bone schema\b|\bsingle schema\b|\btenant_id\b", " shared "),
    (r"\b(?:inside|within|in|across|only in|stays? in) (?:the )?(?:eu|european union|europe)\b|\beu[- ](?:only|regions?|region)\b|\beu-[a-z]+-\d\b|"
     r"\b(?:frankfurt|ireland|gdpr)\b", " euregion "),
    (r"\bus-(?:east|west)-\d\b|\bvirginia\b|\boregon\b|\bohio\b|\bunited states\b|\bnorth america\b|\bin the (?:us|usa)\b", " usregion "),
    # ---- AD1 (round 8): wording classes the review found missed. Each fold turns a paraphrase into a token a category or an antonym pair names.
    # "skip / omit / bypass / turn off X" is "not X"; "disable X" is "not X" only for a safeguard (the enable/disable pair keeps its own word)
    (r"\b(?:skip|skips|skipped|skipping|omit|omits|omitted|omitting|bypass|bypasses|bypassed|bypassing|forgo|forgoes|forgoing|"
     r"disable|disables|disabled|disabling|drop|drops|dropped|dropping|remove|removes|removed|removing|"
     r"(?:turn|turns|turned|turning|switch|switches|switched|switching) off)(?=\s+(?:the\s+|all\s+|any\s+|our\s+)?(?:\w+\s+){0,2}"
     r"(?:securehttp|mfa|audit\w*|log\w*|scan\w*|sign\w*|validat\w*|backups?|checksums?|monitor\w*|alerts?|verif\w*|authenticat\w*|auth|"
     r"rate[- ]limit\w*|csrf|captcha|tls|retries|retry)\b)", " not "),
    # multi-factor and its absence
    (r"\bpassword[- ]only\b|\bpasswords? (?:alone|only)\b|\bsingle[- ]factor\b|\bone[- ]factor\b|\bno (?:second|2nd|additional|extra) factor\b|"
     r"\bwithout (?:a |any )?(?:second|2nd|extra) factor\b", " not mfa "),
    (r"\bmfa\b|\b2fa\b|\btwo[- ]factor\b|\bmulti[- ]?factor\b|\b(?:second|2nd) factor\b", " mfa "),
    # retries set to zero
    (r"\bretr(?:y|ies) (?:are |is )?(?:set |limited |capped )?(?:to |at )?(?:zero|0)\b|\b(?:zero|0) retr(?:y|ies)\b|\bretr(?:y|ies) (?:are |is )?disabled\b|"
     r"\b(?:max|maximum) retr(?:y|ies) (?:of |is |= ?)?(?:zero|0)\b", " noretry "),
    # roll back / roll forward
    (r"\broll(?:s|ed|ing)? ?back\b|\brollbacks?\b", " rollback "),
    (r"\bfix(?:es|ed|ing)? forward\b|\broll(?:s|ed|ing)? forward\b|\bforward[- ]only\b", " norollback "),
    (r"\bearnable\b|\bearned\b|\bearns?\b|\bearning\b", " earn "),
    # SCD types and history vs overwrite
    (r"\bscd[- ]?(?:type[- ]?)?(?:2|two|ii)\b|\btype[- ]?(?:2|two) (?:scd|slowly changing)\b|\bfull history\b|\bkeeps? (?:the )?(?:change )?history\b|"
     r"\bhistory rows?\b|\bvalidity dates?\b|\beffective[- ]dat\w+\b|\bnew row (?:for|per|on|with) (?:each|every) change\b", " scdhistory "),
    (r"\bscd[- ]?(?:type[- ]?)?(?:1|one|i)\b|\btype[- ]?(?:1|one) (?:scd|slowly changing)\b|\boverwrit\w+ (?:the |any )?(?:old|previous|existing|changed|"
     r"prior|current)? ?(?:value|values|attributes?|rows?|records?|data)\b|\boverwrites?\b(?= changed)|\bno history\b|\bwithout history\b|\bloses? history\b",
     " scdoverwrite "),
    # views vs tables, rebuilt completely
    (r"\bmateriali[sz]\w*(?: \w+){0,2} (?:as )?views?\b|\b(?:as|are|is) (?:plain |simple |lightweight )?views?\b|\bplain views?\b", " matview "),
    (r"\bmateriali[sz]\w*(?: \w+){0,2} (?:as )?tables?\b|\b(?:as|are|is) (?:persisted |physical )?tables?\b|\bmateriali[sz]\w+\b", " mattable "),
    (r"\b(?:rebuil[dt]|recomput\w+|reload\w*|reprocess\w*|recreat\w+)(?: \w+){0,4} (?:completely|entirely|fully|from scratch|in full)\b|"
     r"\b(?:completely|entirely|fully) (?:rebuil[dt]|reloaded|recomputed)\b|\bfull (?:reload|rebuild)s?\b|\btruncate[- ]and[- ]reload\b", " fullrefresh "),
    # opt-in vs on by default
    (r"\b(?:on|enabled|enrolled|opted[- ]in|subscribed|ticked|checked|selected) by default\b|\bdefault[- ](?:on|enabled)\b|\bopt[- ]?out\b|"
     r"\bautomatically (?:enrolled|subscribed|opted)\b|\bpre[- ]?(?:ticked|checked|selected)\b|\bturned on by default\b", " defaulton "),
    # where state is stored
    (r"\b(?:stor\w*|kept|keep|keeps|saved?|saves|persist\w*|held|hold|lives?|stay|stays)(?: \w+){0,2} (?:locally|on[- ]device|on the device|in the browser|"
     r"on the phone|on the client|device[- ]only)\b|\b(?:local|device)[- ]only\b", " ondevice "),
    (r"\b(?:stor\w*|kept|keep|keeps|saved?|saves|persist\w*|held|hold|lives?|sync\w*)(?: \w+){0,2} (?:on|to|in|with) (?:the |our )?(?:server|backend|cloud)\b|"
     r"\bserver[- ]side\b|\bserver copy\b|\bbackend profile\b|\bsynced? (?:to|with) (?:the )?(?:server|backend|cloud)\b", " onserver "),
    # encryption scope
    (r"\bin[- ]transit only\b|\btransit only\b|\b(?:no|dropped?|drop|remove\w*|skip\w*|without|not)\s+(?:the\s+)?(?:at[- ]rest|disk|storage)\s+(?:securehttp|encryption)\b|"
     r"\bat[- ]rest\s+(?:securehttp|encryption)\s+(?:is\s+|are\s+)?(?:dropped|removed|skipped|disabled)\b", " transitonly "),
    (r"\bat[- ]rest\b", " atrest "),
    # ciphers
    (r"\b3des\b|\btriple[- ]des\b|\btdes\b|\bdes\b", " tripledes "),
    (r"\baes[- ]?(?:\d+|gcm|cbc|ctr)?\b", " aes "),
    # Rust and Apple/Android UI specifics
    (r"\benv[_ -]logger\b", " envlogger "),
    (r"\btrait objects?\b|\bdyn(?:amic)? dispatch\b|\bbox<dyn\b|\bdyn\b", " dyndispatch "),
    (r"\bgenerics?\b|\bmonomorphi[sz]\w*|\bstatic dispatch\b", " staticdispatch "),
    (r"\buikit\b|\bstoryboards?\b|\bview controllers?\b", " nativemobile uikit "),
    (r"\bxml (?:layouts?|views?)\b|\bandroid views?\b|\bfragments?\b", " nativemobile androidviews "),
    (r"\bcheck(?:s|ed|ing)?[- ]out\b", " checkout "),
    (r"\b(prefer\w*|favou?r\w*)((?:\s+\w+){1,3}?)\s+over\b", r" \1\2 rather than"),
    (r"\b(securehttp|mfa|audit\w*|logging|scan\w*|validation|backups?|verification|authentication|monitoring)\s+(?:is|are)\s+(?:removed|dropped|disabled|skipped|turned off|switched off)\b", r" not \1 "),
    (r"\b(unsafe|code|catch|try|finally|critical|config|yaml|json|markdown|text|build) blocks?\b", r" \1 section "),
))


def _required_literals(parsed) -> "tuple[str, ...] | None":
    """Literal strings of which at least one MUST occur in any text the parsed pattern matches (None: unknown).

    Used to skip a fold without running its regex (H58 added ~70 folds; most texts contain none of their words)."""
    from re import _constants as const        # noqa: PLC0415  (private, so every use is guarded by the caller's try/except)
    best: "tuple[str, ...] | None" = None

    def consider(candidate):
        nonlocal best
        if candidate and (best is None or min(map(len, candidate)) > min(map(len, best))):
            best = tuple(candidate)

    run: list[str] = []

    def flush():
        if len(run) >= 3:
            consider(("".join(run),))
        run.clear()

    for op, arg in parsed:
        if op == const.LITERAL:
            run.append(chr(arg))
            continue
        flush()
        if op == const.SUBPATTERN:
            consider(_required_literals(arg[-1]))
        elif op == const.BRANCH:
            options = [_required_literals(branch) for branch in arg[1]]
            if all(options):
                consider(tuple(key for option in options for key in option))
        elif op in (const.MAX_REPEAT, const.MIN_REPEAT) and arg[0] >= 1:
            consider(_required_literals(arg[2]))
    flush()
    return best


def _gate(pattern: "re.Pattern") -> "tuple[str, ...] | None":
    try:
        from re import _parser           # noqa: PLC0415
        keys = _required_literals(_parser.parse(pattern.pattern))
    except Exception:       # a different Python: no gate, every fold simply runs
        return None
    return tuple(keys) if keys and min(map(len, keys)) >= 3 else None


_PHRASE_GATES: tuple["tuple[str, ...] | None", ...] = tuple(_gate(pattern) for pattern, _ in _PHRASES)


def _fold(text: str, phrases, gates) -> str:
    for (pattern, replacement), keys in zip(phrases, gates):
        if keys is None:
            text = pattern.sub(replacement, text)
            continue
        for key in keys:                # no generator: this loop runs ~260 times per text
            if key in text:
                text = pattern.sub(replacement, text)
                break
    return text


# Schedule words (H29): folded to one token each for the "schedule" category, NOT for the number check.
_SCHEDULE_PHRASES: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p), r) for p, r in (
    (r"\bevery (?:single )?hour\b|\beach hour\b|\bonce (?:a|per|an|each) hour\b|\bhourly\b", " hourly "),
    (r"\bevery (?:single )?(?:day|night)\b|\beach (?:day|night)\b|\bonce (?:a|per|each) (?:day|night)\b|\bdaily\b|"
     r"\bnightly\b|\bat midnight\b", " daily "),
    (r"\bevery (?:single )?week\b|\beach week\b|\bonce (?:a|per|each) week\b|\bweekly\b|\bbi-?weekly\b|"
     r"\bevery (?:sunday|monday|tuesday|wednesday|thursday|friday|saturday)s?\b|\bon (?:sundays|mondays|tuesdays|wednesdays|"
     r"thursdays|fridays|saturdays)\b|\bevery (?:7|seven) days\b|\bsunday batch\b", " weekly "),
    (r"\bevery (?:single )?month\b|\beach month\b|\bonce (?:a|per|each) month\b|\bmonthly\b", " monthly "),
    (r"\b(?:on|per|for) (?:every|each) (?:commit|push)\b|\bevery (?:commit|push)\b|\bper (?:commit|push)\b", " eachcommit "),
))

_ALIASES = {"postgres": "postgresql", "mongo": "mongodb", "restful": "rest", "k8s": "kubernetes",
            # H49: abbreviations fold to the canonical name, so "Pg"/"Postgres"/"PostgreSQL" are one word
            "pg": "postgresql", "pgsql": "postgresql", "psql": "postgresql", "kube": "kubernetes", "js": "javascript",
            "ts": "typescript", "es": "elasticsearch", "mongod": "mongodb", "node.js": "nodejs",
            "memcache": "memcached", "vue.js": "vue", "react.js": "react",
            # synonyms, so that two phrasings of one subject share a word
            "inventory": "stock", "counts": "count", "levels": "count", "quantities": "count", "quantity": "count",
            "worker": "job", "workers": "job", "background": "job", "task": "job", "tasks": "job", "jobs": "job",
            "password": "secret", "passwords": "secret", "credential": "secret", "credentials": "secret",
            "secrets": "secret", "apikey": "secret", "price": "money", "prices": "money", "currency": "money",
            "amount": "money", "amounts": "money", "dollars": "money", "cost": "money", "costs": "money",
            "kept": "retain", "keep": "retain", "keeps": "retain", "retention": "retain", "retained": "retain",
            "voucher": "compensation", "vouchers": "compensation", "coupon": "compensation", "coupons": "compensation",
            "parcel": "delivery", "parcels": "delivery",
            "fetch": "call", "fetches": "call", "fetching": "call", "calls": "call", "upstream": "service",
            "enabled": "enable", "enables": "enable", "disabled": "disable", "disables": "disable",
            # H40
            "email": "mail", "emails": "mail", "mails": "mail", "docs": "documentation", "doc": "documentation",
            "expire": "lifetime", "expires": "lifetime", "expired": "lifetime", "expiry": "lifetime", "expiration": "lifetime",
            "lasts": "lifetime", "lifespan": "lifetime", "ttl": "lifetime",
            "tenants": "tenant", "reports": "report", "dashboards": "dashboard"}

# Spellings of one technology name (H49): propose-time duplicate detection compares titles with these folded.
TECH_ALIASES = {w: _ALIASES[w] for w in ("postgres", "pg", "pgsql", "psql", "mongo", "mongod", "k8s", "kube", "js", "ts", "es",
                                         "memcache", "restful")}


def canonical_word(word: str) -> str:
    return TECH_ALIASES.get(word, word)


# name -> (members, topic words). Members are single tokens after _PHRASES/_ALIASES.
_CATEGORY_DATA: dict[str, tuple[str, str]] = {
    "database": ("postgresql mysql mariadb mongodb sqlite lmdb rocksdb leveldb duckdb dynamodb cassandra cockroachdb couchdb oracle documentdb "
                 "relationaldb", ""),
    "cache": ("redis memcached varnish", ""),
    "message queue": ("kafka rabbitmq sqs nats pulsar celery sidekiq bullmq activemq resque redis", ""),
    "client state library": ("redux zustand mobx recoil jotai ngrx vuex pinia reactcontext", ""),
    "data fetching library": ("reactquery swr apollo urql plainfetch", ""),
    "frontend framework": ("react vue angular svelte", ""),
    "API style": ("rest graphql grpc soap trpc", ""),
    "web framework": ("flask django fastapi express fastify koa", ""),
    "test runner": ("pytest unittest jest mocha vitest jasmine", ""),
    "language": ("python java kotlin rust typescript javascript ruby scala golang", ""),
    "ORM": ("sqlalchemy hibernate prisma typeorm sequelize rawsql", ""),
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
    "auth mechanism": ("serversession jwt apikeyauth", "auth authentication session token login"),
    "id scheme": ("uuid ulid autoincrement snowflake", "id ids key keys identifier"),
    "pagination style": ("cursor offset", "page paging paginate pagination list endpoint"),
    "rendering strategy": ("ssr csr ssg", ""),
    "branching model": ("trunk gitflow", ""),
    "delivery semantics": ("atleastonce atmostonce exactlyonce", ""),
    "concurrency model": ("threads asyncio gevent multiprocessing", "concurrency request handler"),
    "file storage": ("localdisk objectstorage", "upload file files"),
    # data / ML (H29)
    "ML model family": ("xgboost lightgbm catboost gbdt neuralnet randomforest logreg", ""),
    "table format": ("parquet delta iceberg hudi orc", ""),
    "vector store": ("pgvector pinecone qdrant weaviate faiss milvus chroma", ""),
    "experiment tracker": ("mlflow wandb neptune comet", ""),
    "pipeline scheduler": ("airflow dagster prefect cron luigi cronjob", ""),
    "password hashing": ("argon2 bcrypt scrypt pbkdf2", ""),
    "release strategy": ("bluegreen canary rolling bigbang shadow", ""),
    # H49
    "router library": ("reactrouter wouter tanstackrouter", "routing router route routes"),
    "form library": ("reacthookform formik", "form forms"),
    "documentation location": ("repodocs wiki", ""),
    "schedule": ("hourly daily weekly monthly eachcommit", ""),
    # H40: more mutually exclusive choices, by area
    "TLS library": ("openssl rustls boringssl gnutls libressl", ""),
    "C library": ("glibc musl uclibc", ""),
    "argument parser": ("clap structopt argh docopt argparse typer manual", "arg args argument arguments argv cli flags parsing parser parse"),
    "async runtime": ("tokio asyncstd smol", ""),
    "hyperparameter tuner": ("raytune optuna hyperopt", ""),
    "distributed compute": ("dask spark flink ray", ""),
    "markup language": ("restructuredtext markdown asciidoc", "documentation readme write written format"),
    "documentation site generator": ("mkdocs docusaurus sphinx jekyll hugo gitbook", ""),
    "error format": ("plaintext rfc7807", "error errors failure failures response responses"),
    "validation split": ("randomsplit temporalsplit groupsplit", ""),
    "training data join": ("latestsnapshot pointintime", ""),
    "data warehouse": ("snowflake bigquery redshift databricks synapse clickhouse", ""),
    "transformation tool": ("dbt spark dataform sqlmesh", "transform transformation transformations"),
    "CI service": ("jenkins githubactions circleci gitlabci travis buildkite teamcity", "ci pipeline pipelines build builds"),
    "manifest tool": ("helm kustomize jsonnet", ""),
    "metrics backend": ("prometheus datadog statsd newrelic influxdb graphite", "metric metrics"),
    "log backend": ("elasticsearch loki splunk papertrail graylog", "log logs logging"),
    "search engine": ("elasticsearch opensearch solr meilisearch typesense algolia postgresfts", "search"),
    "API authentication": ("oauth apikeyauth mtls mtlsauth saml", "authenticate authentication auth login"),
    "merge strategy": ("squash mergecommit rebasemerge", ""),
    "hash function": ("md5 sha1 sha256 sha512 blake2", "hash hashes hashing checksum checksums digest"),
    "data integration style": ("etl elt", "pipeline pipelines load transform"),
    "e-mail provider": ("ses sendgrid mailgun postmark sparkpost", "mail"),
    "timestamp format": ("iso8601 epoch", "date dates timestamp timestamps time"),
    "realtime transport": ("sse websocket longpolling", "live push update updates chat realtime"),
    "mobile approach": ("nativemobile reactnative flutter ionic xamarin webview", "mobile app apps screen screens checkout"),
    "dataframe library": ("pandas polars modin vaex", ""),
    "container base image": ("alpine debian ubuntu distroless busybox", "image images container base"),
    "frontend bundler": ("webpack vite rollup esbuild parcel", "bundle bundler build frontend"),
    "shipping carrier": ("dhl ups fedex usps dpd gls postnl royalmail", "carrier carriers shipping shipment parcel parcels freight courier"),
    "payment provider": ("stripe paddle adyen braintree paypal square mollie", "billing payment payments subscription subscriptions invoice invoices checkout"),
    "email provider": ("sendgrid postmark mailgun sparkpost", "email mail transactional notification notifications"),
    "schema migration approach": ("flyway liquibase alembic autoddl", "schema migration migrations ddl tables database"),
    "naming case": ("snakecase camelcase pascalcase kebabcase", "name names field fields key keys column columns"),
    # H58 (round 7)
    "deep link mechanism": ("universallink customscheme", ""),
    "analytics identifier": ("advertisingid installid", "analytics event events"),
    "compute hardware": ("gpu cpu", ""),
    "local persistence": ("sqlite jsonfiles", "offline local"),
    "block volume type": ("provisionediops generalssd hddvolume nvmevolume", "volume volumes storage disk disks"),
    "client secret storage": ("keystorage plainprefs", "token tokens secret session login auth"),
    "rounding mode": ("halfeven halfup", ""),
    "distributed transaction approach": ("saga twophasecommit", ""),
    "imbalance handling": ("classweights resampling", "imbalance imbalanced minority class"),
    "data region": ("euregion usregion", "data customer customers warehouse events stored processed processing host hosted hosting residency storage"),
    # AD1 (round 8)
    "Rust error crate": ("thiserror anyhow eyre snafu", ""),
    "Rust logging crate": ("envlogger tracing slog log4rs", ""),
    "Apple UI framework": ("swiftui uikit appkit", ""),
    "Android UI toolkit": ("jetpackcompose androidviews", ""),
    "symmetric cipher": ("aes tripledes rc4 blowfish chacha20", ""),
    "graphics API": ("dx12 vulkan metal opengl directx", ""),
    "build tool": ("gradle bazel maven buck pants", "build builds"),
    "configuration management": ("ansible chef puppet saltstack", ""),
    "database access crate": ("sqlx diesel seaorm", ""),
    "dimension history": ("scdhistory scdoverwrite", ""),
    "model materialization": ("matview mattable", ""),
}
# Categories whose members themselves name the topic: two different picks conflict without a shared word.
IMPLICIT_TOPIC = frozenset({"deep link mechanism", "rounding mode", "distributed transaction approach", "styling approach", "rendering strategy", "branching model", "delivery semantics",
                            "password hashing", "table format", "TLS library", "C library", "async runtime", "Rust error crate", "Rust logging crate",
                            "Apple UI framework", "Android UI toolkit", "symmetric cipher", "graphics API", "configuration management",
                            "database access crate",
                            "hyperparameter tuner", "documentation site generator", "validation split",
                            "training data join", "merge strategy"})
# Categories whose members are common words or whose topic is the thing scheduled: two decisions must share at least
# this many content words (and say nearly the same thing apart from the choice) before two different members conflict.
MIN_ENTITIES: dict[str, int] = {"schedule": 2, "compute hardware": 2}
STRICT_COVERAGE = frozenset({"schedule", "ORM"})
# A member counts for a category only when one of these words is in the same sentence.
CONTEXT_MEMBERS: dict[tuple[str, str], frozenset[str]] = {
    ("message queue", "redis"): frozenset("queue queues job enqueue enqueued broker".split()),
    ("pipeline scheduler", "cron"): frozenset("pipeline pipelines schedule scheduled scheduling run runs job jobs crontab "
                                              "dag dags".split()),
    ("id scheme", "snowflake"): frozenset("id ids key keys identifier twitter".split()),
    ("data warehouse", "snowflake"): frozenset("warehouse analytics sql tables data lake bi".split()),
    ("documentation location", "repodocs"): frozenset("documentation readme markdown adr adrs runbook runbooks notes architecture".split()),
    ("documentation location", "wiki"): frozenset("documentation readme markdown adr adrs runbook runbooks notes architecture".split()),
    ("argument parser", "manual"): frozenset("arg args argument arguments argv cli flags parse parsing parser".split()),
    ("distributed compute", "ray"): frozenset("distributed cluster training compute dataframe dataframes".split()),
    ("validation approach", "manual"): frozenset("validate validates validation validating check checks payload "
                                                 "payloads input schema".split()),
}
# Members of one category that are the same kind of thing: picking two of them is not a disagreement (H40).
FAMILIES: dict[str, str] = {"xgboost": "gbdt", "lightgbm": "gbdt", "catboost": "gbdt", "canary": "progressive",
                            "rolling": "progressive"}   # H49: a canary is usually a rolling release
CATEGORIES: dict[str, frozenset[str]] = {name: frozenset(members.split()) for name, (members, _) in _CATEGORY_DATA.items()}
CATEGORY_TOPICS: dict[str, frozenset[str]] = {name: frozenset(topic.split()) for name, (_, topic) in _CATEGORY_DATA.items()}


@lru_cache(maxsize=65536)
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
    ("asynchronous vs synchronous", "async asynchronous asynchronously await nonblocking", "sync synchronous synchronously blocking"),
    ("enable vs disable", "enable activate true", "disable deactivate off false"),
    ("add vs remove", "add", "remove delete"),
    ("allow vs forbid", "allow permit", "forbid forbidden ban banned prohibit prohibited disallow disallowed deny denied block blocked refuse refused"),
    ("keep vs replace", "keep retain preserve stay maintain", "replace migrate switch abandon deprecate"),
    ("automatic vs manual", "automatic automatically auto automate automated", "manual"),
    ("monolith vs microservices", "monolith monolithic", "microservice microservices", (), True),
    ("required vs optional", "require required mandatory", "optional skip"),
    ("include vs exclude", "include", "exclude remove strip scrub redact"),
    ("soft vs hard", "soft", "hard"),
    ("mutable vs immutable", "mutable perrequest", "immutable"),
    ("3-D Secure required vs skipped", "threeds", "nothreeds", (), True),
    ("identity from the session vs from the request payload", "fromsession", "requestbody"),
    ("rate limit keyed by IP vs by tenant", "byip", "bytenant", (), True),
    ("reason recorded vs not", "withreason", "noreason", (), True),
    ("split shipments vs complete from one warehouse", "splitship", "singleship", (), True),
    ("row level security on vs bypassed", "rls", "norls", (), True),
    ("refund as store credit vs to the original payment method", "storecredit", "originalpay", (), True),
    ("cheapest vs fastest", "cheapest", "fastest", (), True),
    ("sms and email vs email only", "sms", "emailonly", (), True),
    ("writes throttled vs immediate", "throttled", "immediatewrite"),
    ("billed upfront vs in instalments", "upfront", "instalment installment", (), True),
    ("eager vs lazy", "eager eagerly", "lazy lazily"),
    ("tabs vs spaces", "tab", "space"),
    ("floating point vs integer cents", "float floating double ieee binary", "integer cent decimal bigint"),
    ("SQL vs NoSQL", "sql relational", "nosql"),
    ("real vs mocked", "real actual genuine", "mock fake stub stubbed"),
    ("centralised vs distributed", "centralized centralised", "distributed decentralized decentralised"),
    ("pinned vs floating versions", "pin pinned lock locked exact", "float floating unpinned latest caret tilde wildcard"),
    ("secrets from connections vs config", "connection vault keychain keyring",
     "config configuration plaintext hardcode hardcoded inline dotenv env envvars", {"secret"}),
    ("mediated vs direct calls", "bff gateway proxy intermediary", "direct directly"),
    ("eventual vs strong consistency", "eventual eventually", "strong strongly strict linearizable"),
    ("monorepo vs polyrepo", "monorepo", "polyrepo"),
    # H29: retry timing and policy, state in memory vs persisted, decimals vs integer cents, refresh style, time zones.
    # The fifth item says the pair names its own topic (no shared entity word needed).
    ("retry immediately vs with backoff", "immediately constantdelay", "backoff", {"retry", "retri", "noretry"}),
    ("retry vs never retry", "retry retries retri backoff", "noretry", {"retry", "retri", "noretry"}, True),
    ("in memory vs persisted", "inmemory ephemeral",
     "persist persisted persistent persistence durable database postgresql mysql mariadb mongodb dynamodb cassandra sqlite "
     "disk documentdb relationaldb redis memcached shared"),
    ("decimal vs integer cents", "decimal numeric", "cent integer bigint", {"money"}),
    ("incremental vs full refresh", "incremental increment", "fullrefresh"),
    ("UTC vs local time", "utc", "localtime", {"timestamp", "time", "date", "schedule", "cron", "job"}),
    ("not-null vs nullable", "nonnull", "nullable null"),
    # H40. Pairs whose sides are common words name the words that must stand in the same sentence (fourth item);
    # the fifth item says the sides themselves name the topic.
    ("no disk vs disk", "nodisk", "ondisk", (), True),
    ("inline vs queued work", "inline", "deferred", ()),
    ("immediate vs batched", "immediately online", "batch batched batching digest precomputed", ()),
    ("parallel vs serial", "parallel", "serial", ()),
    ("warm vs cold start", "warm", "cold", ()),
    ("URL path vs header", "urlpath", "header", {"version", "versioning", "api"}),
    ("SSO vs local accounts", "sso", "localaccount", ()),
    ("secure vs plain transport", "securehttp", "insecurehttp", ()),
    ("CDN vs origin", "cdn", "nocdn", ()),
    ("replicas vs primary reads", "replica", "primary", {"read"}),
    ("single vs multi region", "singleregion", "multiregion", (), True),
    ("hosted vs self-hosted", "hosted saas managed openai", "local locally selfhosted", ()),
    ("graceful vs abrupt shutdown", "graceful gracefully drain finish finishes complete", "immediately abrupt abruptly kill killed",
     {"shutdown"}),
    ("any origin vs allow-list", "wildcard", "restrict restricted allowlist deny denied", {"cors", "origin", "outbound", "egress", "inbound", "ingress", "traffic"}),
    ("time-based expiry vs invalidation", "lifetime", "invalidate invalidation purge", {"cache"}),
    ("isolated vs shared tenancy", "separate dedicated isolated isolate", "shared share sharing",
     {"tenant", "customer", "schema", "database"}),
    ("direct commits vs pull requests", "directmain", "pullrequest", (), True),
    # H58 (round 7): domain paraphrases. The fifth item says the sides themselves name the topic.
    ("private vs public exposure", "private", "public", ()),
    ("SSH closed vs open", "sshclosed", "sshopen", (), True),
    ("autoscaled vs fixed size", "autoscale", "fixedsize", ()),
    ("non-root vs root", "nonroot", "rootuser", ()),
    ("signed vs unsigned", "signed", "unsigned", ()),
    ("fixed vs random seed", "fixedseed", "randomseed", (), True),
    ("default vs tuned threshold", "defaultthreshold", "tunedthreshold", (), True),
    ("fit on training data only vs on all data", "trainonly", "fulldata", (), True),
    ("test set touched once vs used for tuning", "testonce", "testtuning", (), True),
    ("offline-first vs online-only", "offlinefirst", "onlineonly", (), True),
    ("single vs multi availability zone", "singleaz", "multiaz", (), True),
    ("remote vs in-repository state", "remotestate", "repodocs", {"state", "tfstate", "terraform"}),
    ("double vs single entry", "doubleentry", "singleentry", (), True),
    ("biometric vs PIN", "biometric", "pincode", ()),
    ("background vs foreground sync", "bgwork", "foreground", {"sync", "refresh", "fetch", "update", "notification"}),
    ("scheduled vs drift-triggered retraining", "monthly weekly daily hourly eachcommit", "drifttrigger", {"retrain", "retraining"}),
    ("before consent vs at launch", "afterconsent justintime", "atlaunch", (), True),
    ("dead-letter vs discard", "deadletter", "discardfailed", (), True),
    ("follow the system vs fixed appearance", "followsystem", "fixedappearance", (), True),
    ("opt-in vs automatic collection", "optin", "automatic", {"crash", "report", "reports", "analytics", "telemetry", "data", "event", "events"}),
    ("single vs many activities", "singleactivity", "multiactivity", (), True),
    ("prediction-time data vs future data", "predictiontime", "futuredata", (), True),
    ("deduplicate vs keep duplicates", "dedupe", "keepduplicates", (), True),
    ("original vs another refund destination", "originalmethod", "otherdestination", (), True),
    ("before vs after", "before prior", "after afterwards afterward", ()),
    # H49
    ("TanStack Query only vs API data in an app store", "reactqueryonly", "apidatainstore", ()),
    ("offline vs live-network tests", "offline", "livenetwork", {"test"}),
    ("blocking vs non-blocking", "blocking", "nonblocking", ()),
    ("backward-compatible vs unrestricted schemas", "backward backwards compatible", "unrestricted",
     {"schema", "event", "api", "contract", "message"}),
    ("changes in the same release vs a later one", "together", "later", {"migration", "migrate", "destructive", "ship", "drop", "column"}),
    # AD1 (round 8)
    ("static vs dynamic dispatch", "staticdispatch", "dyndispatch", (), True),
    ("rollback vs fix forward", "rollback", "norollback", (), True),
    ("opt-in vs on by default", "optin", "defaulton", (), True),
    ("stored on the device vs on the server", "ondevice", "onserver", (), True),
    ("encryption at rest vs in transit only", "atrest", "transitonly", (), True),
    ("encrypted vs plaintext", "securehttp", "plaintext unencrypted", {"column", "data", "field", "backup", "token", "store", "stored"}),
    ("history kept vs overwritten", "scdhistory", "scdoverwrite", (), True),
)
ANTONYMS: tuple[tuple[str, frozenset[str], frozenset[str], frozenset[str], bool], ...] = tuple(
    (item[0], frozenset(_stem(w) for w in item[1].split()), frozenset(_stem(w) for w in item[2].split()),
     frozenset(_stem(w) for w in (item[3] if len(item) > 3 else ())), bool(len(item) > 4 and item[4]))
    for item in _ANTONYM_DATA)
_MEMBER_CATEGORIES: dict[str, tuple[str, ...]] = {}
for _name, _members in CATEGORIES.items():
    for _member in _members:
        _MEMBER_CATEGORIES[_member] = _MEMBER_CATEGORIES.get(_member, ()) + (_name,)


@lru_cache(maxsize=32768)
def _normalise(text: str, schedule: bool = True) -> str:
    if schedule:        # the schedule folds run on the output of the general folds: reuse that (it is cached) instead of repeating it
        text = _normalise(text, False)
        for pattern, replacement in _SCHEDULE_PHRASES:
            text = pattern.sub(replacement, text)
        return text
    text = text.lower().replace("\u2019", "'")
    return _fold(text, _PHRASES, _PHRASE_GATES)


def _tokens(text: str) -> list[str]:
    text = _CONTRACTION.sub(lambda m: "not" if m.group(0) != "never" else "never", text.lower().replace("’", "'"))
    words = _WORD.findall(text.replace("async/await", "async await"))
    return [_ALIASES.get(w, w) for w in words]


def _scope(words: list[str]) -> frozenset[str]:
    """Stems after the last "for" of a sentence: what the statement is limited to ("... for CPU-bound work")."""
    if "for" not in words[1:]:
        return frozenset()
    tail = words[len(words) - words[::-1].index("for"):]
    return frozenset(_stem(w) for w in tail if w not in GENERIC and len(w) > 1 and not w[0].isnumeric())


def _scoped_apart(first: "Segment", second: "Segment") -> bool:
    """Both statements are limited ("for X", "for Y") to different things."""
    return bool(first.scope and second.scope and not _entities(set(first.scope), set(second.scope), set()))


# H49: a technology named in passing is not a choice: "the Tailwind config reads the tokens", "Dagster experiments are ignored"
_INCIDENTAL_AFTER = frozenset("config configs configuration plugin plugins preset presets theme themes experiment experiments".split())
_INCIDENTAL_SENTENCE = frozenset(_stem(w) for w in "passing incidentally experiment experiments experimental prototype prototypes "
                                 "sandbox notebook notebooks exploration exploratory exempt ignored".split())


_NOT_PERSONAL_DATA = frozenset(_stem(w) for w in "telemetry artifact artifacts build builds cdn asset assets anonymised anonymized "
                               "aggregated".split())


class Segment:
    """A run of words with one polarity."""
    __slots__ = ("words", "negated", "dropped", "content", "members", "scope")

    def __init__(self, words: list[str], negated: bool, dropped: bool = False) -> None:
        self.negated = negated
        self.dropped = dropped
        self.words = [w for w in words if w not in NEGATIONS]
        self.content = {_stem(w) for w in self.words if w not in GENERIC and len(w) > 1 and not w[0].isdigit()}
        stems = {_stem(w) for w in self.words}
        self.scope = _scope(self.words)
        self.members = set()
        incidental_sentence = bool(stems & _INCIDENTAL_SENTENCE)
        for position, word in enumerate(self.words):
            following = self.words[position + 1] if position + 1 < len(self.words) else ""
            if incidental_sentence or following in _INCIDENTAL_AFTER:
                continue            # H49: "the Tailwind config reads them", "Dagster experiments": a passing mention is no choice
            for category in _MEMBER_CATEGORIES.get(word, ()):
                if category == "data region" and stems & _NOT_PERSONAL_DATA:
                    continue        # H49: build artifacts, anonymised telemetry or CDN assets are not residency-bound data
                context = CONTEXT_MEMBERS.get((category, word))
                if context is None or stems & {_stem(c) for c in context}:
                    self.members.add((category, word))


_LEXICON_STEMS = frozenset(w for _, l, r, _, _ in ANTONYMS for w in l | r)
# H49: words that say WHICH part a decision governs; two decisions naming different ones do not disagree on a choice
_LEVELS = frozenset(_stem(w) for w in "binary binaries library libraries windows macos linux apple s2s web unittests integration e2e smoke contract frontend backend mobile ios android staff employee "
                    "employees customer customers vendor vendors marketing".split())
_PLATFORMS = frozenset(_stem(w) for w in "ios android windows macos linux apple web".split())     # AD1: Metal on Apple, Vulkan on Android
# Pairs about how something is STORED: a sentence about showing it ("reports render money as decimal dollars") is not a side.
_STORAGE_PAIRS = frozenset({"decimal vs integer cents", "UTC vs local time", "floating point vs integer cents"})
_PRESENTATION = frozenset(_stem(w) for w in "display displays displayed render renders rendered show shows shown format "
                          "formats formatted print prints report reports ui view views chart charts dashboard label".split())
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
        negated = any(w in NEGATIONS for w in words) and not _conditional_negation(words)
        dropped = bool(words) and words[0] in DROP_VERBS
        comma = _COMMA_NEGATION.search(sentence)
        if comma and negated and not any(w in NEGATIONS for w in _tokens(sentence[:comma.start()])):
            # "Operators run migrations by hand, never at startup": the choice before the comma stands, the rest is negated.
            result.append(Segment(_tokens(sentence[:comma.start()]), False))
            result.append(Segment(_tokens(sentence[comma.end():]), True))
            continue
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
        index = next((i for i, w in enumerate(words) if w in ("not", "never", "without")), None)
        if index and negated and sum(1 for w in words if w in NEGATIONS) == 1 and (
                (_has_member(words[:index]) and _has_member(words[index + 1:]))
                # "Ship without feature flags": the action stands, only what follows "without" is negated (H40)
                or (words[index] == "without" and len([w for w in words[:index] if w not in GENERIC]) >= 1
                    and len([w for w in words[index + 1:] if w not in GENERIC]) >= 2)):
            result.append(Segment(words[:index], False))
            result.append(Segment(words[index + 1:], True))
            continue
        result.append(Segment(words, negated, dropped))
    return tuple(s for s in result if s.content)


_CONDITIONAL = frozenset("that which who whom whose if unless when whenever until once where whether because since "
                         "while lest".split())


def _conditional_negation(words: list[str]) -> bool:
    """True when the only negation sits in a condition or relative clause ("a lease that is not renewed ...",
    "if the call does not return ..."): the sentence is then not itself a "do not" rule."""
    negations = [i for i, w in enumerate(words) if w in NEGATIONS]
    return bool(negations) and all(any(w in _CONDITIONAL for w in words[max(0, i - 4):i]) for i in negations)


# H41: ADR / RFC style numbering ("ADR-007", "ADR 0007:", "rfc_12 -") and the headings of the common decision templates
# (Status, Context, Decision, Consequences, ...) say nothing about WHAT was decided, so they never count as shared words.
_DOC_PREFIX = re.compile(r"\b(?:adr|rfc|dep|pep|kep|bep|tep|madr)[\s_#-]*\d+[a-z]?\b[\s:.)-]*", re.I)
_STATUS_LINE = re.compile(r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?status(?:\*\*)?[ \t]*:?[ \t]*[^\n]*$")
_STATUS_INLINE = re.compile(r"(?i)\bstatus\s*:\s*(?:accepted|proposed|rejected|deprecated|superseded|draft|approved|"
                            r"decided|implemented|open|closed)\b\.?")
_TEMPLATE_HEADING = re.compile(r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?(?:status|context|decision|consequences|"
                               r"decision drivers|considered options|deciders|date|context and problem statement|"
                               r"decision outcome|pros and cons)(?:\*\*)?[ \t]*:?(?:[ \t]+|$)")
_TEMPLATE_INLINE = re.compile(r"(?i)\b(?:status|context|decision|consequences)\s*:")


# H49: the same for other numbered templates at the start of a title ("Decision 14: ...", "Standard 12 - ...", "Policy 3.1: ...")
_NUMBERED_PREFIX = re.compile(r"^\s*(?:decision|standard|runbook|policy|guideline|principle|rule|proposal|spec|design|story|item|std|req|"
                              r"requirement|control|section|chapter|ticket|issue|task|epic)[\s_#-]*\d+(?:\.\d+)*[a-z]?[\s:.)\u2013\u2014-]+", re.I)


def strip_title_prefix(title: str) -> str:
    """The title without an ADR-/RFC-style number prefix (unchanged when nothing else would be left)."""
    stripped = _NUMBERED_PREFIX.sub("", _DOC_PREFIX.sub("", title or "")).strip()
    return stripped if stripped else title


def strip_boilerplate(text: str) -> str:
    """Text without template headings and status lines: only what was actually written about the decision remains."""
    text = _STATUS_LINE.sub("", text or "")
    text = _STATUS_INLINE.sub("", text)
    text = _TEMPLATE_HEADING.sub("", text)
    return _TEMPLATE_INLINE.sub("", text)


def claim_text(decision) -> str:
    return _claim_text(decision.title, decision.summary, getattr(decision, "rationale", "") or "")


@lru_cache(maxsize=65536)
def _claim_text(title: str, summary: str, rationale: str) -> str:
    parts = (strip_title_prefix(title), strip_boilerplate(summary), strip_boilerplate(rationale))
    return ". ".join(part for part in parts if part and part.strip())


def _entities(first: set[str], second: set[str], exclude: set[str]) -> list[str]:
    shared = []
    for a, b in product(sorted(first), sorted(second)):
        if _same(a, b) and a not in exclude and b not in exclude and a not in shared:
            shared.append(a)
    return shared


# General verbs: two sentences take opposite sides only when the SAME sentence pair shares an object ("Allow Word documents" /
# "FAQ pages are not allowed" do not: different objects that happen to share a word elsewhere in the two texts).
SENTENCE_LEVEL = frozenset({"history kept vs overwritten", "stored on the device vs on the server", "encrypted vs plaintext", "opt-in vs on by default", "before vs after", "add vs remove", "allow vs forbid", "include vs exclude", "keep vs replace", "required vs optional",
                            "blocking vs non-blocking"})
OBJECT_CHECKED = frozenset({"retry vs never retry"})
# H71: skipping a safeguard "for returning customers" / "for reporting queries" is a contradiction of "for all payments" / "on every table":
# the carve-out limits the statement, but it still disagrees with the blanket rule
_CARVE_OUTS = frozenset({"3-D Secure required vs skipped", "row level security on vs bypassed"})
# which requests a rule is about: "do not retry non-idempotent requests" / "retry idempotent GET requests" do not disagree
_REQUEST_QUALIFIERS = frozenset(_stem(w) for w in "idempotent nonidempotent unsafe safe 4xx 5xx get post put patch delete read write "
                                "transient permanent timeout timeouts".split())
_CODE_WORDS = frozenset(_stem(w) for w in "iso rfc code codes name names id ids identifier identifiers standard".split())
_ACTORS = frozenset(_stem(w) for w in "bot bots human humans person people user users engineer engineers developer developers "
                    "admin admins owner owners reviewer reviewers agent agents".split())
_WEEKDAYS = frozenset("monday tuesday wednesday thursday friday saturday sunday weekday weekdays weekend".split())
SENTENCE_MIN_SHARED = {"blocking vs non-blocking": 2, "before vs after": 2}      # H49: shared words the two sentences need
_OLD_WORDS = frozenset(_stem(w) for w in "legacy old deprecated previous obsolete".split())
_NEW_WORDS = frozenset(_stem(w) for w in "new next replacement modern v2 additional another second".split())


def _stance(segs: list[Segment], where: dict | None = None) -> dict[str, dict[str, set[str]]]:
    """For each antonym pair: which side(s) the text takes, as {pair: {"left"/"right": {words}}}; negation flips.
    ``where`` (optional) collects the segments that take each side."""
    taken: dict[str, dict[str, set[str]]] = {}
    for segment in segs:
        stems = {_stem(w) for w in segment.words}
        for name, left, right, must_share, _ in ANTONYMS:
            if must_share and not stems & must_share:
                continue            # the side word must stand in a sentence that names the subject (retry, secret ...)
            if name in _STORAGE_PAIRS and stems & _PRESENTATION:
                continue
            for side, words, other in (("left", left, right), ("right", right, left)):
                hit = stems & words
                if hit:
                    effective = ("right" if side == "left" else "left") if segment.negated else side
                    taken.setdefault(name, {}).setdefault(effective, set()).update(hit)
                    if where is not None:
                        where.setdefault(name, {}).setdefault(effective, []).append(segment)
    return taken


_STANCE_CACHE: dict[tuple, tuple[dict, dict, object]] = {}
_STANCE_CACHE_MAX = 20000


def _claim_stance(decision, segs: list[Segment], where: dict) -> dict[str, dict[str, set[str]]]:
    """Cached per decision text: a review compares each decision with a dozen others, and the stance of one decision
    does not change between those pairs (the caller only reads the result)."""
    key = (decision.title, getattr(decision, "summary", ""), getattr(decision, "rationale", ""))
    hit = _STANCE_CACHE.get(key)
    if hit is None or (segs and hit[2] is not segs[0]):      # the stored segments are the ones this call compares by identity
        mine: dict = {}
        hit = (_claim_stance_uncached(decision, segs, mine), mine, segs[0] if segs else None)
        if len(_STANCE_CACHE) >= _STANCE_CACHE_MAX:
            _STANCE_CACHE.clear()
        _STANCE_CACHE[key] = hit
    where.update(hit[1])
    return hit[0]


def _claim_stance_uncached(decision, segs: list[Segment], where: dict) -> dict[str, dict[str, set[str]]]:
    """The antonym stance of a decision, with its title and summary ahead of its rationale (H71).

    A rationale explains the choice and often names the thing it rejects ("Never retry HTTP requests" / "Retries amplify load"):
    its words must not give the decision the OPPOSITE side of a pair whose side the title and summary already take. For a
    pair the title and summary say nothing about, the rationale still counts.
    """
    rationale = getattr(decision, "rationale", "") or ""
    core_text = _claim_text(decision.title, decision.summary, "")
    if not strip_boilerplate(rationale).strip() or core_text == claim_text(decision):
        return _stance(segs, where)
    count = len(segments(core_text))
    core, extra = segs[:count], segs[count:]
    if not extra or [seg.words for seg in core] != [seg.words for seg in segments(core_text)]:
        return _stance(segs, where)
    taken_core = _stance(core, where)
    taken_rationale = _stance(extra, where_extra := {})
    taken = dict(taken_core)
    for name, sides in taken_rationale.items():
        if name not in taken_core:
            taken[name] = sides
            where[name] = where_extra[name]
    return taken


def _same_sentence_object(first_segments: list[Segment], second_segments: list[Segment], minimum: int = 1) -> bool:
    """Some sentence of each side shares a non-lexicon word and they are not about different objects."""
    for a, b in product(first_segments, second_segments):
        ca, cb = a.content - _LEXICON_STEMS - _MEMBER_STEMS - _UNIT_STEMS, b.content - _LEXICON_STEMS - _MEMBER_STEMS - _UNIT_STEMS
        shared = _entities(ca, cb, set())
        wa, wb = {_stem(w) for w in a.words}, {_stem(w) for w in b.words}
        if len(shared) >= minimum and not _scoped_apart(a, b) and not ((wa & _OLD_WORDS and wb & _NEW_WORDS) or (wb & _OLD_WORDS and wa & _NEW_WORDS)):
            return True
    return False


# ---------------------------------------------------------------- numbers
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "single": 1, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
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
        ("row rows", "count:row", 1.0), ("line lines", "count:line", 1.0), ("request requests", "count:request", 1.0),
        ("connection connections", "count:connection", 1.0), ("character characters char chars", "count:char", 1.0),
        ("reviewer reviewers approval approvals approver approvers review reviews maintainer maintainers", "count:review", 1.0),
        ("trial trials", "count:trial", 1.0), ("project projects", "count:project", 1.0), ("workspace workspaces", "count:workspace", 1.0),
        ("seat seats", "count:seat", 1.0), ("device devices", "count:device", 1.0), ("member members", "count:member", 1.0),
        # H71: physical quantities of firmware and hardware wording ("2.8 V" / "3.3 V", "16 MHz", "30 mA", "20 kg")
        ("v volt volts", "voltage", 1.0), ("mv millivolt millivolts", "voltage", 0.001),
        ("hz", "frequency", 1.0), ("khz", "frequency", 1e3), ("mhz", "frequency", 1e6), ("ghz", "frequency", 1e9),
        ("ma milliamp milliamps", "current", 0.001), ("amp amps ampere amperes", "current", 1.0),
        ("mw milliwatt milliwatts", "power", 0.001), ("watt watts", "power", 1.0), ("kw kilowatt kilowatts", "power", 1e3),
        ("kg kilo kilos kilogram kilograms", "mass", 1.0)):
    for _unit in _names.split():
        _UNITS[_unit] = (_kind, _factor)
_QUANTITY = re.compile(r"(?<![\w.])(\d[\d,]*(?:p\d+)?|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
                       + r")[\s-]*(?:(?:business|working|calendar|full|whole)[\s-]+)?(" + "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
                       + r")(?![\w])")
_LOWER_BOUND = frozenset("least minimum min over above more".split())
_UPPER_BOUND = frozenset("most under below less max maximum".split())
_QUANTITY_FILLER = GENERIC | frozenset(_UNITS) | frozenset(_NUMBER_WORDS) | _LOWER_BOUND | _UPPER_BOUND | frozenset(
    "up around about exactly roughly approximately after before every within return returns returned returning "
    "last lasts once single".split())
_INTERVAL_WORDS = frozenset("every each per once".split())
_SCHEDULE_PERIODS = {"hourly": 3600.0, "daily": 86400.0, "weekly": 604800.0, "monthly": 2592000.0}
_CLOCK = re.compile(r"(?<![\w:.])(?:([01]?\d|2[0-4]):([0-5]\d)(?:\s*(am|pm))?|(1[0-2]|[1-9])\s*(am|pm))(?![\w:])")
_CRON = re.compile(r"(?<![\w*/,-])([\d*/,-]+)\s+([\d*/,-]+)\s+([\d*/,-]+)\s+([\d*/,-]+|[a-z]{3})\s+([\d*/,a-z-]+)(?![\w*])")
_VERSIONED = ("python java node nodejs ruby php go golang rust kotlin scala typescript react vue angular django rails spring "
              "postgres postgresql mysql mariadb mongodb redis kafka kubernetes terraform ubuntu debian alpine android ios "
              "swift dotnet elasticsearch airflow spark pandas numpy")
_VERSION = re.compile(r"(?<![\w.])(" + "|".join(_VERSIONED.split()) + r")\s+v?(\d+(?:p\d+)*)(?![\w])")


# AD1: "unlimited projects" and "retain events forever" are very large numbers, so "3 projects" / "13 months" can disagree with them
_INFINITE = re.compile(r"\bunlimited\b|\bforever\b|\bindefinitely\b|\bnever (?:expires?|expired|deleted|purged|removed)\b|\bno expiry\b")


def _infinite(match: "re.Match") -> str:
    return " 1000000000 " if match.group(0) == "unlimited" else " 1000000000 years "


@lru_cache(maxsize=16384)
def _quantities(text: str) -> tuple[tuple[str, float, frozenset[str], str, str, frozenset[str]], ...]:
    """(kind, value in base units, subject stems near the number, "lower"/"upper"/"", "interval"/"", the sentence's
    content stems) for each quantity."""
    found = []
    for sentence in _SENTENCE.split(_INFINITE.sub(_infinite, _normalise(text, schedule=False))):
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
                       and not w[0].isdigit() and len(w) > 1}
            if kind.startswith("count:"):
                subject.add(kind.split(":")[1])
            role = "interval" if left and left[-1] in _INTERVAL_WORDS else ""
            sentence_words = frozenset(_stem(w) for w in _tokens(sentence)
                                       if w not in _QUANTITY_FILLER and w not in NEGATIONS and not w[0].isdigit() and len(w) > 1)
            if kind.startswith("count:"):
                sentence_words = sentence_words | {kind.split(":")[1]}
            found.append((kind, number * factor, frozenset(subject), bound, role, sentence_words))
    # H40: a schedule word is an interval too ("nightly" = every 1 day), so "every 15 minutes" / "nightly" disagree
    for sentence in _SENTENCE.split(_normalise(text, schedule=True)):
        tokens = _tokens(sentence)
        for index, word in enumerate(tokens):
            if word not in _SCHEDULE_PERIODS:
                continue
            near = tokens[max(0, index - 4):index] + tokens[index + 1:index + 5]
            subject = {_stem(w) for w in near if _content(w)}
            words = frozenset(_stem(w) for w in tokens if _content(w))
            found.append(("time", _SCHEDULE_PERIODS[word], frozenset(subject), "", "interval", words))
    # H49: clock times ("03:30", "at 4am") and cron expressions are values of one kind: "02:00" and "03:30" disagree
    for sentence in _SENTENCE.split(_normalise(text, schedule=False)):
        clocks = []
        for match in _CLOCK.finditer(sentence):
            if match.group(1) is not None:
                hour, minute, meridiem = int(match.group(1)), int(match.group(2)), match.group(3)
            else:
                hour, minute, meridiem = int(match.group(4)), 0, match.group(5)
            if meridiem:
                hour = hour % 12 + (12 if meridiem == "pm" else 0)
            if hour <= 24 and minute < 60:
                clocks.append((match.start(), match.end(), hour * 60 + minute))
        for match in _CRON.finditer(sentence):
            fields = match.groups()
            if not re.search(r"[*/]", match.group(0)):
                continue            # five plain numbers are not a schedule
            if fields[0].isdigit() and fields[1].isdigit() and set(fields[2:]) == {"*"}:
                clocks.append((match.start(), match.end(), int(fields[1]) * 60 + int(fields[0])))
            else:
                value = float(zlib.crc32(" ".join(fields).encode()) % 1000003 + 1)
                left = _tokens(sentence[:match.start()])[-4:]
                right = _tokens(sentence[match.end():])[:4]
                subject = {_stem(w) for w in left + right if _content(w)}
                words = frozenset(_stem(w) for w in _tokens(sentence) if _content(w))
                found.append(("cron", value, frozenset(subject), "", "", words))
        if not clocks:
            continue
        clocks.sort()
        first_start, last_end = clocks[0][0], clocks[-1][1]
        left = _tokens(sentence[:first_start])[-4:]
        right = _tokens(sentence[last_end:])[:4]
        subject = {_stem(w) for w in left + right if _content(w)}
        words = frozenset(_stem(w) for w in _tokens(sentence) if _content(w))
        if len(clocks) == 1:
            found.append(("clock", float(clocks[0][2]), frozenset(subject), "", "", words))
        else:       # a window ("between 02:00 and 04:00") is compared as one value
            found.append(("clock", float(clocks[0][2] * 2000 + clocks[-1][2]), frozenset(subject), "", "window", words))
    # H40: "Python 3.11" / "Python 3.9": a product name followed by a version number
    for sentence in _SENTENCE.split(_normalise(text, schedule=False)):
        for match in _VERSION.finditer(sentence):
            name, raw = match.group(1), match.group(2)
            number = float(raw.replace("p", "."))
            left = _tokens(sentence[:match.start()])[-3:]
            right = _tokens(sentence[match.end():])[:3]
            subject = {_stem(w) for w in left + right + [name] if _content(w)}
            words = frozenset(_stem(w) for w in _tokens(sentence) if _content(w))
            found.append((f"version:{name}", number, frozenset(subject), "", "", words))
    return tuple(found)


# H71: a number that labels a LEVEL or MODE rather than measures something ("QoS 1", "isolation level 2", "tier 3", "RAID 5")
_LABELLED = re.compile(r"(?<![\w.])(qos|level|tier|mode|phase|stage|generation|raid|severity|priority|class|grade|ring)[\s-]*(\d+)(?![\w])")
_BUSINESS_WORDS = frozenset("business working calendar".split())


@lru_cache(maxsize=16384)
def _mentions(text: str) -> tuple[tuple[str, float, str, str], ...]:
    """(kind, value, shown, bound) for each number of the text that carries a unit, a level label or a clock time."""
    found = []
    normal = _normalise(text, schedule=False)
    for sentence in _SENTENCE.split(_INFINITE.sub(_infinite, normal)):
        for match in _QUANTITY.finditer(sentence):
            raw, unit = match.group(1), match.group(2)
            if raw in ("a", "an") and unit not in ("year", "quarter", "month", "week", "day", "hour", "minute", "second"):
                continue
            number = float(_NUMBER_WORDS[raw]) if raw in _NUMBER_WORDS else float(raw.replace(",", "").replace("p", "."))
            kind, factor = _UNITS[unit]
            left = _tokens(sentence[:match.start()])[-2:]
            bound = "lower" if set(left) & _LOWER_BOUND else "upper" if set(left) & _UPPER_BOUND else ""
            found.append((kind.split(":")[0] if kind.startswith("count:") else kind, number * factor,
                          match.group(0).strip().replace("p", ".", 1) if raw[0].isdigit() and "p" in raw else match.group(0).strip(), bound))
        for match in _LABELLED.finditer(sentence):
            found.append((f"level:{match.group(1)}", float(match.group(2)), f"{match.group(1)} {match.group(2)}", ""))
    for sentence in _SENTENCE.split(_normalise(text, schedule=False)):
        for match in _CLOCK.finditer(sentence):
            if match.group(1) is not None:
                hour, minute, meridiem = int(match.group(1)), int(match.group(2)), match.group(3)
            else:
                hour, minute, meridiem = int(match.group(4)), 0, match.group(5)
            if meridiem:
                hour = hour % 12 + (12 if meridiem == "pm" else 0)
            if hour <= 24 and minute < 60:
                found.append(("clock", float(hour * 60 + minute), f"{hour:02d}:{minute:02d}", ""))
    return tuple(found)


def _core_stems(decision) -> frozenset[str]:
    words = _tokens(_normalise(_claim_text(decision.title, decision.summary, ""), schedule=False))
    return frozenset(_stem(w) for w in words if _content(w) and w not in GENERIC and w not in _BUSINESS_WORDS) - _UNIT_STEMS


def _decision_value_reasons(new, other) -> list[str]:
    """Two decisions about the same thing that state a different value of one kind, however they are worded (H71).

    ``_value_disagreements`` compares numbers sentence by sentence and needs the two sentences to share the words around the
    number; people reword ("Standard delivery SLA is 3 business days" / "Offer 5 business day delivery for standard orders"). Here
    the decisions as a whole must be about the same thing (three shared content words, half of the shorter text) and each side must
    state ONE value of the kind in its title and summary; the two values differ.
    """
    mentions_a, mentions_b = _mentions(_claim_text(new.title, new.summary, "")), _mentions(_claim_text(other.title, other.summary, ""))
    if not mentions_a or not mentions_b:
        return []
    kinds = {m[0] for m in mentions_a} & {m[0] for m in mentions_b}
    if not kinds:
        return []
    stems_a, stems_b = _core_stems(new), _core_stems(other)
    shared = {w for w in stems_a if any(_same(w, x) for x in stems_b)}
    if len(shared) < 3 or len(shared) / (min(len(stems_a), len(stems_b)) or 1) < 0.35:
        return []
    if not title_stems(new.title) & title_stems(other.title) and not any(
            _same(x, y) for x in title_stems(new.title) for y in title_stems(other.title)):
        return []
    if _slot_swap(new.title, other.title):
        return []
    only_a = {w for w in stems_a if not any(_same(w, x) for x in stems_b)}
    only_b = {w for w in stems_b if not any(_same(w, x) for x in stems_a)}
    if len(only_a) == 1 and len(only_b) == 1 and not (only_a | only_b) & CHOICE_STEMS:
        return []           # the same wording with ONE noun swapped ("exports 3 times" / "imports 6 times"): another object
    levels_a, levels_b = _levels(claim_text(new)), _levels(claim_text(other))
    if levels_a and levels_b and not levels_a & levels_b:
        return []
    if (stems_a ^ stems_b) & _TIERS:
        return []
    reasons = []
    for kind in sorted(kinds):
        values_a = {m[1] for m in mentions_a if m[0] == kind}
        values_b = {m[1] for m in mentions_b if m[0] == kind}
        if len(values_a) != 1 or len(values_b) != 1:
            continue
        value_a, value_b = next(iter(values_a)), next(iter(values_b))
        bound_a = "lower" if any(m[3] == "lower" for m in mentions_a if m[0] == kind) else "upper" if any(m[3] == "upper" for m in mentions_a if m[0] == kind) else ""
        bound_b = "lower" if any(m[3] == "lower" for m in mentions_b if m[0] == kind) else "upper" if any(m[3] == "upper" for m in mentions_b if m[0] == kind) else ""
        shown_a = next(m[2] for m in mentions_a if m[0] == kind)
        shown_b = next(m[2] for m in mentions_b if m[0] == kind)
        if {bound_a, bound_b} == {"lower", "upper"} or abs(value_a - value_b) <= 0.01 * max(value_a, value_b):
            continue
        what = kind.split(":")[-1] if kind.startswith("level:") else kind
        reasons.append(f"different {what} value for the same thing ('{shown_a}' vs '{shown_b}'; {', '.join(sorted(shared)[:3])})")
    return reasons


def _content(word: str) -> bool:
    return word not in _QUANTITY_FILLER and word not in NEGATIONS and word not in _SCHEDULE_PERIODS \
        and not word[0].isnumeric() and len(word) > 1


_FILLER_STEMS = frozenset(_stem(w) for w in _QUANTITY_FILLER)
_COUNT_UNIT_STEMS = frozenset(_stem(u) for u, (kind, _) in _UNITS.items() if kind.startswith("count:") and kind != "count:time")
# verbs that only say "this value applies" (keep / delete / expire ...): they do not make two sentences about different things
_NEUTRAL_VERBS = frozenset(_stem(w) for w in """keep kept retain retention retained store stored delete deleted purge purged expire expires
expired remove removed discard discarded archive archived last lasts lifetime live lives older allow allowed accept accepts limit limited
capped cap maximum minimum use used set sets target targets run runs running stay stays need needed require required
requires enough suffice suffices sufficient""".split())
# Nouns that are also units of a count ("two reviewers", "20 connections") stay entities: "require approval" / "no approval" disagree.
_COUNTED_NOUNS = frozenset(_stem(w) for w in "connection connections character characters char chars reviewer reviewers approval "
                           "approvals approver approvers review reviews trial trials".split())
_UNIT_STEMS = (frozenset(_stem(w) for w in set(_UNITS) | set(_NUMBER_WORDS)) | frozenset(
    _stem(w) for w in "second minute hour day week month year time times".split())) - _COUNTED_NOUNS


# H49: "downsampled metrics for 13 months" and "metrics for 15 days at full resolution" are different tiers, not one value
_TIERS = frozenset(_stem(w) for w in "free paid team enterprise starter pro premium basic downsampled downsample rollup rollups archive archived archival cold hot tier tiered aggregate "
                   "aggregated compacted summary summaries".split())


@lru_cache(maxsize=16384)
def _slot_swap(title_a: str, title_b: str) -> bool:
    """The two titles are the same words except one that was swapped in the same place ("Retry failed exports" /
    "Retry failed imports", "Access tokens expire ..." / "Refresh tokens expire ..."): another object, not another value."""
    def words(title: str) -> list[str]:
        return [_stem(w) for w in _tokens(_normalise(strip_title_prefix(title))) if not w[0].isdigit() and w not in _NUMBER_WORDS and w not in _UNITS
                and w not in _SCHEDULE_PERIODS and w not in _INTERVAL_WORDS and w not in _QUANTITY_FILLER
                and _stem(w) not in _NEUTRAL_VERBS]
    one, two = words(title_a), words(title_b)
    only_one = [i for i, w in enumerate(one) if not any(_same(w, x) for x in two)]
    only_two = [i for i, w in enumerate(two) if not any(_same(w, x) for x in one)]
    if len(only_one) != 1 or len(only_two) != 1:
        return False
    i, j = only_one[0], only_two[0]
    left = i > 0 and j > 0 and _same(one[i - 1], two[j - 1])
    right = i + 1 < len(one) and j + 1 < len(two) and _same(one[i + 1], two[j + 1])
    return (left or right) and len(one) > 2 and len(two) > 2


def _value_disagreements(new_text: str, other_text: str, shared_total: int, titles_apart: bool = False,
                         title_a: frozenset = frozenset(), title_b: frozenset = frozenset()) -> list[str]:
    reasons: list[str] = []
    if shared_total < 2 or titles_apart:
        return reasons
    quantities_a, quantities_b = _quantities(new_text), _quantities(other_text)
    for (kind_a, value_a, subject_a, bound_a, role_a, words_a), (kind_b, value_b, subject_b, bound_b, role_b, words_b) in product(
            quantities_a, quantities_b):
        if kind_a != kind_b or {bound_a, bound_b} == {"lower", "upper"}:
            continue
        if (words_a ^ words_b) & _TIERS:
            continue
        exempt = _NEUTRAL_VERBS | _UNIT_STEMS | _FILLER_STEMS | _WEEKDAYS
        plain_x, plain_y = set(words_a) - exempt, set(words_b) - exempt
        only_x = {w for w in plain_x if not any(_same(w, y) for y in plain_y)}
        only_y = {w for w in plain_y if not any(_same(w, x) for x in plain_x)}
        if len(only_x) == 1 and len(only_y) == 1 and len(plain_x) - 1 >= 2 and not (only_x | only_y) & CHOICE_STEMS:
            continue            # H49: the same sentence with one noun swapped ("Export jobs ... 3 times" / "Import jobs ... 6 times")
        if role_a != role_b:
            continue            # "heartbeat every 10 seconds" is an interval, "expire after 30 seconds" a deadline
        plain_a, plain_b = set(words_a) - _NEUTRAL_VERBS, set(words_b) - _NEUTRAL_VERBS
        # H49: a sentence with nothing but "lifetime is 24 hours" is about what its decision's title names
        plain_a, plain_b = (plain_a - _UNIT_STEMS or set(title_a) - _FILLER_STEMS), (plain_b - _UNIT_STEMS or set(title_b) - _FILLER_STEMS)
        if _different_objects(plain_a, plain_b, len(_entities(plain_a, plain_b, set()))):
            continue            # same number word, different thing ("cache TTL 5 minutes for pages" / "1 hour for assets")
        if abs(value_a - value_b) <= 0.01 * max(value_a, value_b):
            continue
        shared = _entities(subject_a, subject_b, set())
        if shared:
            reasons.append(f"different {kind_a.split(':')[0]} value for the same thing ({', '.join(shared[:3])})")
            break
    return reasons


# Capabilities that are switched on or off ("shard", "cache", "retry" ...): a negated and an affirmative sentence that share one of
# them and one more word disagree even when they add different details.
_ANCHORS = frozenset(_stem(w) for w in """shard cache retry async compress encrypt index validate paginate persist batch mock lock
parallel trace replicate deduplicate transaction deploy sync semicolon rotate""".split())
_FRAME_PREPS = frozenset("with in on using via through as by at from".split())
_ENVIRONMENT = frozenset(_stem(w) for w in """production staging prod dev development test tests testing ci local localhost
cloud memory the-cloud main master branch repo repository""".split())


def _frame(segment: Segment):
    """(head, preposition, complement) of a title like "Hash files with SHA-256", or None."""
    words = segment.words
    for index, word in enumerate(words):
        if word in _FRAME_PREPS and index >= 2:
            head = {_stem(w) for w in words[:index] if w not in GENERIC and len(w) > 1}
            complement = {_stem(w) for w in words[index + 1:] if w not in GENERIC and len(w) > 1 and not w[0].isnumeric()}
            return head, word, complement
    return None


def _frame_difference(first: Segment, second: Segment) -> str:
    if first.negated != second.negated or first.dropped or second.dropped:
        return ""
    one, two = _frame(first), _frame(second)
    if not one or not two or one[1] != two[1]:
        return ""
    (head_a, prep, comp_a), (head_b, _, comp_b) = one, two
    if not head_a or not head_b or len(head_a & head_b) / len(head_a | head_b) < 0.75 or len(head_a | head_b) < 2:
        return ""
    if not comp_a or not comp_b or len(comp_a) > 4 or len(comp_b) > 4 or _entities(comp_a, comp_b, set()):
        return ""
    if comp_a & _ENVIRONMENT or comp_b & _ENVIRONMENT:
        return ""
    if comp_a <= _CODE_WORDS or comp_b <= _CODE_WORDS:
        return ""           # H49: "as integer cents" / "as an ISO 4217 code": a code or name is not a rival choice
    return f"the same action with a different choice ({prep} {', '.join(sorted(comp_a)[:2])} vs {', '.join(sorted(comp_b)[:2])})"


def _same_object_pair(first: list[Segment], second: list[Segment], category: str) -> bool:
    """Some sentence of each side picks a member of ``category`` and the two sentences are about the same object."""
    members = {_stem(m) for m, cats in _MEMBER_CATEGORIES.items() if category in cats}
    minimum = MIN_ENTITIES.get(category, 1)
    for a, b in product(first, second):
        if a.negated or b.negated or not ({c for c, _ in a.members} & {category} and {c for c, _ in b.members} & {category}):
            continue
        ca = {w for w in a.content - _UNIT_STEMS if w not in members}
        cb = {w for w in b.content - _UNIT_STEMS if w not in members}
        shared = _entities(ca, cb, set())
        if len(shared) >= minimum and not _different_objects(ca, cb, len(shared)):
            return True
    return False


def _different_objects(first: set[str], second: set[str], shared: int, coverage: float = 0.75) -> bool:
    """Each side has words the other lacks and they share less than ``coverage`` of the smaller side: the two
    sentences are about different things that happen to use some of the same words."""
    only_first = {w for w in first if not any(_same(w, x) for x in second)}
    only_second = {w for w in second if not any(_same(w, x) for x in first)}
    smaller = min(len(first), len(second)) or 1
    return bool(only_first and only_second and (shared / smaller < coverage or len(only_first) + len(only_second) >= shared))


def _twin(segment: Segment, pool: list[Segment]) -> bool:
    """Another sentence of the same polarity that says (almost) the same."""
    return any(other.negated == segment.negated
               and len(other.content & segment.content) / len(other.content | segment.content) >= TWIN_SIMILARITY
               for other in pool)


@lru_cache(maxsize=16384)
def _has_number(text: str) -> bool:
    return bool(_QUANTITY.search(_normalise(text, schedule=False)))


@lru_cache(maxsize=16384)
def _lead_stems(title: str) -> list[str]:
    return [_stem(w) for w in _tokens(_normalise(strip_title_prefix(title))) if w not in GENERIC and len(w) > 1][:1]


def _leads(title: str, words: frozenset[str] | set[str]) -> bool:
    """The words (stems) that differ stand at the start of the title: its subject, not its value."""
    lead = _lead_stems(title)
    return all(any(_same(w, x) for x in lead) for w in words)


@lru_cache(maxsize=16384)
def _title_stems(title: str) -> frozenset[str]:
    return frozenset(_stem(w) for w in _tokens(title))


@lru_cache(maxsize=16384)
def _folded_title_stems(title: str) -> frozenset[str]:
    return frozenset(_stem(w) for w in _tokens(_normalise(strip_title_prefix(title))) if w not in GENERIC and w not in NEGATIONS and len(w) > 1)


@lru_cache(maxsize=16384)
def _levels(text: str) -> frozenset[str]:
    return frozenset(_stem(w) for s in _segments(text) for w in s.words) & _LEVELS


@lru_cache(maxsize=16384)
def _title_objects(title: str) -> frozenset[str]:
    return frozenset({_stem(w) for w in _tokens(strip_title_prefix(title)) if _content(w)} - _NEUTRAL_VERBS - _UNIT_STEMS)


# H58: "Card numbers are never persisted" / "Store card numbers encrypted in the orders table": the other words differ, so the
# general polarity rule reads two different objects, but a ban on storing a SENSITIVE item is not lifted by a storing sentence.
_SENSITIVE = frozenset(_stem(w) for w in "card pan cvv cvc ssn passport secret iban".split())
_STORE_VERBS = frozenset(_stem(w) for w in "store stored storing persist persisted save saved keep retain retained write written".split())
_NOT_THE_SAME_ITEM = frozenset(_stem(w) for w in "plaintext hash hashed tokenise tokenised tokenize tokenized mask masked redact redacted "
                               "insecurehttp truncated last4 derived metadata token tokens digit digits four".split())


def _sensitive_storage(negated: "Segment", plain: "Segment") -> bool:
    if not negated.negated or plain.negated:
        return False
    stems_n, stems_p = {_stem(w) for w in negated.words}, {_stem(w) for w in plain.words}
    if not (stems_n & _STORE_VERBS and stems_p & _STORE_VERBS):
        return False
    if not negated.content & plain.content & _SENSITIVE:
        return False
    return not (stems_n & _NOT_THE_SAME_ITEM or stems_p & _NOT_THE_SAME_ITEM)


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
        if _sensitive_storage(a, b) or _sensitive_storage(b, a):
            reasons.append("one says never to store it and the other stores it (opposite polarity on "
                           + ", ".join(sorted(a.content & b.content & _SENSITIVE)[:3]) + ")")
            break
        shared = _entities(a.content - _UNIT_STEMS, b.content - _UNIT_STEMS, set())
        smaller = min(len(a.content - _UNIT_STEMS), len(b.content - _UNIT_STEMS)) or 1
        technology = any(_stem(s) in member_stems or s in member_stems for s in shared)
        if shared and ((len(shared) >= 2 and len(shared) / smaller >= 0.5) or (technology and len(shared) == smaller)):
            anchored = any(_stem(w) in _ANCHORS or w in _ANCHORS for w in shared) and len(shared) >= 3
            if (not anchored and _different_objects(a.content - _UNIT_STEMS, b.content - _UNIT_STEMS, len(shared))) \
                    or _scoped_apart(a, b):
                continue        # "do not cache checkout pages" / "cache product pages": same verb, other objects
            reasons.append("one says to do it and the other not to (opposite polarity on "
                           + ", ".join(shared[:4]) + ")")
            break

    # the two titles say the same words, one of them negated ("Always use semicolons" / "Never use semicolons")
    if not any(r.startswith("one says") for r in reasons):
        head_a, head_b = first[0], second[0]
        if head_a.negated != head_b.negated and head_a.content and head_b.content \
                and (len(head_a.content & head_b.content) / len(head_a.content | head_b.content) >= 0.75
                     or (len(head_a.content & head_b.content) >= 2
                         and len(head_a.content & head_b.content) / min(len(head_a.content), len(head_b.content)) >= 0.67)) \
                and not _scoped_apart(head_a, head_b) and not _twin(head_a, second[1:]) and not _twin(head_b, first[1:]):
            reasons.append("one says to do it and the other not to (opposite polarity on "
                           + ", ".join(sorted(head_a.content & head_b.content)[:4]) + ")")

    # H49: decisions that govern different parts ("frontend" / "backend", "unit" / "integration", "staff" / "customer")
    # or different things named in the title do not disagree on a choice or a number
    levels_a, levels_b = _levels(claim_text(new)), _levels(claim_text(other))
    apart = bool(levels_a and levels_b and not levels_a & levels_b) \
        or bool(levels_a & _PLATFORMS and levels_b & _PLATFORMS and not levels_a & levels_b & _PLATFORMS)
    object_a, object_b = _title_objects(new.title), _title_objects(other.title)
    titles_apart = False

    # same action, different complement ("Hash files with SHA-256" / "Hash files with MD5")
    frame = "" if apart else _frame_difference(first[0], second[0])
    if frame:
        reasons.append(frame)

    # antonym pairs
    where_a: dict = {}
    where_b: dict = {}
    stance_a, stance_b = _claim_stance(new, first, where_a), _claim_stance(other, second, where_b)
    for name, _left, _right, must_share, implicit in ANTONYMS:
        if apart or name not in stance_a or name not in stance_b:
            continue
        a, b = stance_a[name], stance_b[name]
        if (a.keys() == {"left"} and b.keys() == {"right"}) or (a.keys() == {"right"} and b.keys() == {"left"}):
            entities = _entities(all_first, all_second, lexicon_words | member_stems)
            taking_a = [g for side in where_a[name].values() for g in side]
            taking_b = [g for side in where_b[name].values() for g in side]
            if first[0] in taking_a and second[0] in taking_b and name not in _CARVE_OUTS and _scoped_apart(first[0], second[0]):
                continue        # "do not use async for CPU-bound work" / "handlers are async for I/O": limited to different things
            if name in OBJECT_CHECKED:
                qual_a = {_stem(w) for g in taking_a for w in g.words} & _REQUEST_QUALIFIERS
                qual_b = {_stem(w) for g in taking_b for w in g.words} & _REQUEST_QUALIFIERS
                if (qual_a or qual_b) and qual_a != qual_b:
                    continue        # H49: different kinds of request
            if name in SENTENCE_LEVEL:
                entities = entities if _same_sentence_object(
                    [g for side in where_a[name].values() for g in side], [g for side in where_b[name].values() for g in side],
                    SENTENCE_MIN_SHARED.get(name, 1)) else []
                if not entities:
                    continue
            if entities or must_share or implicit:      # a pair that names its own subject needs no shared entity word
                # AD1: say which words put each decision on its side, so a wrong reason ("blocks" is a noun here) is visible
                side_a, side_b = (_left, _right) if "left" in a else (_right, _left)
                words_a = sorted({w for g in taking_a for w in g.words if _stem(w) in side_a})[:3]
                words_b = sorted({w for g in taking_b for w in g.words if _stem(w) in side_b})[:3]
                because = f": '{', '.join(words_a)}' vs '{', '.join(words_b)}'" if words_a and words_b else ""
                reasons.append(f"opposite choices ({name}{because})" + (f" about {', '.join(entities[:3])}" if entities else ""))

    # technology categories
    if categories and not apart:
        text_a, text_b = {_stem(w) for s in first for w in s.words}, {_stem(w) for s in second for w in s.words}
        for category in CATEGORIES:
            if category == "data region" and (_title_stems(new.title) | _title_stems(other.title)) & _NOT_PERSONAL_DATA:
                continue        # H49: "Store build artifacts in us-east-1" is not about where personal data lives
            chosen_a = {FAMILIES.get(m, m) for s in first if not (s.negated or s.dropped) for c, m in s.members if c == category}
            chosen_b = {FAMILIES.get(m, m) for s in second if not (s.negated or s.dropped) for c, m in s.members if c == category}
            if chosen_a and chosen_b and not (chosen_a & chosen_b):
                entities = _entities(all_first, all_second, member_stems | lexicon_words)
                topic = {_stem(t) for t in CATEGORY_TOPICS[category]}
                if category in STRICT_COVERAGE and not _same_object_pair(first, second, category):
                    continue
                if len(entities) >= MIN_ENTITIES.get(category, 1) and entities or category in IMPLICIT_TOPIC \
                        or (topic & text_a and topic & text_b):
                    about = f" (about {', '.join(entities[:3])})" if entities else ""
                    reasons.append(f"different {category} for the same thing: {', '.join(sorted(chosen_a))} "
                                   f"vs {', '.join(sorted(chosen_b))}{about}")

    # same subject, different number
    shared_total = len(_entities(all_first, all_second, _FILLER_STEMS - _COUNT_UNIT_STEMS))
    reasons.extend(_value_disagreements(claim_text(new), claim_text(other), shared_total, titles_apart, object_a, object_b))
    if not apart and not any(r.startswith("different ") and " value " in r for r in reasons):
        reasons.extend(_decision_value_reasons(new, other))

    # near-duplicate wording
    if all_first and all_second:
        score = len(all_first & all_second) / len(all_first | all_second)
        folded_a, folded_b = _folded_title_stems(new.title), _folded_title_stems(other.title)
        extra_a = {w for w in folded_a if not any(_same(w, x) for x in folded_b)}
        extra_b = {w for w in folded_b if not any(_same(w, x) for x in folded_a)}
        # H49: "Orders data lives in Postgres" / "Billing data lives in PostgreSQL": same template, another subject
        other_subject = bool(extra_a and extra_b and not (extra_a | extra_b) & (CHOICE_STEMS | _ACTORS)
                             and _leads(new.title, extra_a) and _leads(other.title, extra_b)
                             and not any(_same(w, x) for w in extra_a for x in all_second)
                             and not any(_same(w, x) for w in extra_b for x in all_first))
        if score >= DUPLICATE_WORDING and len(all_first & all_second) >= MIN_DUPLICATE_SHARED and not other_subject:
            reasons.append(f"duplicate or near-duplicate wording ({round(score * 100)}% of the same words)")
    if not any(r.startswith("duplicate") for r in reasons):
        title_a, title_b = title_stems(new.title), title_stems(other.title)
        common = {x for x in title_a if any(_same(x, y) for y in title_b)}
        # H49: each side adds a plain noun the other lacks ("webhooks" / "refunds"): another object, so a looser overlap is no restatement
        folded_a, folded_b = _folded_title_stems(new.title), _folded_title_stems(other.title)
        extra_a = {w for w in folded_a if not any(_same(w, x) for x in folded_b)}
        extra_b = {w for w in folded_b if not any(_same(w, x) for x in folded_a)}
        swapped = bool(extra_a and extra_b and not (extra_a | extra_b) & (CHOICE_STEMS | _ACTORS)
                       and ((_has_number(new.title) and _has_number(other.title))
                            or (_leads(new.title, extra_a) and _leads(other.title, extra_b))))
        if len(common) >= TITLE_RESTATEMENT_SHARED and len(common) / len(title_a | title_b) >= (0.75 if swapped else TITLE_RESTATEMENT):
            reasons.append(f"the titles restate each other ({', '.join(sorted(common)[:4])})")
    reasons.extend(rejected_alternative_reasons(new, other))
    if not any(r.startswith(("duplicate", "the titles")) for r in reasons):
        reasons.extend(_summary_repeat_reasons(new, other))
    if categories:
        from decigraph import semantic          # H79: spelled-out and unit-less numbers, absolute wording, skipped safeguards
        reasons.extend(reason for reason in semantic.semantic_reasons(new, other) if reason not in reasons)
    return reasons


SUMMARY_REPEAT = 0.85           # H71: two summaries with this share of the same words (and enough of them) repeat each other
SUMMARY_REPEAT_MIN_WORDS = 7    # a boilerplate summary ("Chosen option: Option A, because it is simpler.") is shorter than this


@lru_cache(maxsize=16384)
def _summary_words(summary: str) -> tuple[frozenset[str], frozenset[str]]:
    """(content stems, numbers) of a summary, template headings and status lines removed."""
    text = _normalise(strip_boilerplate(summary), schedule=False)
    words = _tokens(text)
    return (frozenset(_stem(w) for w in words if w not in GENERIC and w not in NEGATIONS and len(w) > 1 and not w[0].isdigit()),
            frozenset(w for w in words if w[0].isdigit()))


def _summary_repeat_reasons(new, other) -> list[str]:
    """The summaries are (nearly) the same words although the titles differ: the same decision recorded twice (H71).

    Two summaries that differ by a number or a negation are NOT repeats (they disagree): the numbers must match and the
    negation words must be the same. Short summaries are ignored (templates repeat them across unrelated decisions).
    """
    words_a, numbers_a = _summary_words(new.summary or "")
    words_b, numbers_b = _summary_words(other.summary or "")
    if len(words_a) < SUMMARY_REPEAT_MIN_WORDS or len(words_b) < SUMMARY_REPEAT_MIN_WORDS or numbers_a != numbers_b:
        return []
    negated = lambda text: sorted(w for w in _tokens(text) if w in NEGATIONS)       # noqa: E731
    if negated(strip_boilerplate(new.summary or "")) != negated(strip_boilerplate(other.summary or "")):
        return []
    score = len(words_a & words_b) / len(words_a | words_b)
    if score < SUMMARY_REPEAT:
        return []
    return [f"the summaries say the same thing ({round(score * 100)}% of the same words)"]


_WEAK_ALTERNATIVES = frozenset("manual custom none nothing status quo existing current default other others".split())


def rejected_alternative_reasons(new, other) -> list[str]:
    """``new`` picks something that accepted ``other`` recorded as a REJECTED alternative (its ``alternatives``).

    Only the title and summary of ``new`` count (its rationale often says "unlike X"), only a sentence that is not
    negated and not "instead of X" / "drop X" chooses, and every content word of the alternative's name must appear in
    that one sentence (so "Redis" matches "a Redis online store" and "neural net" matches "a deep neural network").
    """
    alternatives = getattr(other, "alternatives", None) or []
    if not alternatives:
        return []
    chosen = [seg for seg in segments(". ".join(part for part in (new.title, new.summary) if part))
              if not (seg.negated or seg.dropped)]
    own = {_stem(w) for seg in segments(other.title) for w in seg.words}
    own_rejections = {" ".join(sorted(_alternative_stems(a.name))) for a in (getattr(new, "alternatives", None) or [])}
    reasons = []
    for alternative in alternatives:
        wanted = _alternative_stems(alternative.name)
        if not wanted or wanted <= own or " ".join(sorted(wanted)) in own_rejections:
            continue
        if len(wanted) == 1 and next(iter(wanted)) in _WEAK_ALTERNATIVES:
            continue
        for segment in chosen:
            stems = {_stem(w) for w in segment.words}
            if all(any(_same(w, s) for s in stems) for w in wanted):
                why = f" ({alternative.rejected_reason.strip()})" if getattr(alternative, "rejected_reason", "").strip() else ""
                reasons.append(f"it proposes '{alternative.name}', which accepted '{other.title}' recorded as a rejected "
                               f"alternative{why}")
                break
    return reasons


def _alternative_stems(name: str) -> set[str]:
    words = _tokens(_normalise(name))
    return {_stem(w) for w in words if w not in GENERIC and w not in NEGATIONS and len(w) > 1}


CHOICE_STEMS = frozenset(_stem(w) for w in set(_MEMBER_CATEGORIES) | set(_LEXICON_STEMS) | set(NEGATIONS))


def family(word: str) -> str:
    """The family of a technology name ("xgboost" and "lightgbm" are both gradient boosting); the word itself otherwise."""
    return FAMILIES.get(word.lower(), word)


def title_stem(word: str) -> str:
    return _stem(_ALIASES.get(word, word))


def title_stems(title: str) -> set[str]:
    """Stemmed content words of a title (plural, tense and -ing/-ed forms fold together)."""
    return {_stem(w) for w in _tokens(strip_title_prefix(title)) if w not in GENERIC and w not in NEGATIONS and len(w) > 1}

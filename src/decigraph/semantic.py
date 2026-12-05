"""Recall for contradictions the keyword lexicon cannot see (round-10 finding H79).

``contradiction.contradiction_reasons`` finds a pair that disagrees on a named technology, an antonym pair, or a number WITH a
unit. Reviewers measured 28-64% on their own wording; what was missed falls into a few classes, each handled here by one rule
that works on a small per-decision profile (cached, so a decision is read once however many pairs it is in):

* a changed number on the same subject WITHOUT a unit ("limit 40,000" / "cap is 25,000", "starts at 80" / "threshold is 50",
  "stock hits 5" / "alert at 15"), whatever verb carries it; numbers that only number things ("job 7", "page 55", "5-5",
  "reports-7") are not values;
* absolute or universal wording against a conditional rule ("free delivery on every order" / "free above 50 EUR", "no cap" /
  "capped at N", "one order at a time" / "batches of 20", "next working day only" / "same-day dispatch", "uncapped");
* a named safeguard skipped, paused or disabled against the decision that requires it (watchdog, signature check, TLS,
  deduplication / idempotency, canary stage, review, virus scan, rate limit, certificate pinning, brown-out detector ...);
* a few semantic reversals the antonym table does not hold (stay awake / deep sleep, single slot / A-B slots, overwrite in
  place / append only, server side / in the browser, vault / environment files, a TLS version below the accepted minimum);
* a decision that asks to raise, lift or lower a limit ("let customers spend more per day") against the accepted decision that
  sets it with a number.

Every rule needs the two decisions to share subject words (the scopes of the two have already been matched by the caller, and a
file or folder name they share counts as one), and two decisions that are about different audiences (guests / members) are left
alone. These rules are tuned on ``tests/fixtures/contradiction_h79_tuning.json`` and measured once on the held-out set written
before them (``contradiction_h79_heldout.json``); they are a cheap net, not a proof: a person reading the covering list at accept
time is the control.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from decigraph import contradiction

_SENTENCE = re.compile(r"[.;!?\n]+")
_NUMBER = re.compile(r"(?<![\w.#/:-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w/:]|-\d|\.\d)")
_WORD = re.compile(r"[a-z][a-z0-9]*")

# --- spelled-out numbers --------------------------------------------------------------------------------------------------------
_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
         "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SMALL = "|".join(sorted({*_ONES, *_TENS}, key=len, reverse=True))
_COMPOUND = re.compile(r"\b(?:(" + "|".join(_ONES) + r")\s+(hundred|thousand)(?:\s+and)?(?:\s+(" + _SMALL + r")(?:[\s-]+(" + "|".join(_ONES) + r"))?)?"
                       r"|(" + "|".join(_TENS) + r")[\s-]+(" + "|".join(_ONES) + r")|a\s+(hundred|thousand))\b")
_HALF = re.compile(r"\bhalf an? (hour|day|minute|week)\b|\bhalf-(hour|day)\b")
_HALF_VALUE = {"hour": "30 minutes", "day": "12 hours", "minute": "30 seconds", "week": "84 hours"}


def spelled_to_digits(text: str) -> str:
    """"forty-five minutes" -> "45 minutes", "two hundred and fifty" -> "250", "half an hour" -> "30 minutes"."""
    def convert(match: "re.Match") -> str:
        lead, scale, tail, ones, tens, tens_ones, article = match.groups()
        if tens:
            return str(_TENS[tens] + _ONES[tens_ones])
        if article:
            return "100" if article == "hundred" else "1000"
        value = _ONES[lead] * (100 if scale == "hundred" else 1000)
        if tail:
            value += _TENS.get(tail, _ONES.get(tail, 0)) + (_ONES[ones] if ones else 0)
        return str(value)
    text = _COMPOUND.sub(convert, text)
    return _HALF.sub(lambda m: _HALF_VALUE[m.group(1) or m.group(2)], text)


# --- vocabulary -------------------------------------------------------------------------------------------------------------------
_CANON = {"cap": "limit", "capped": "limit", "ceiling": "limit", "maximum": "limit", "max": "limit", "quota": "limit",
          "limits": "limit", "limited": "limit", "threshold": "limit", "transfer": "payment", "transaction": "payment",
          "payments": "payment", "daily": "day", "weekly": "week", "monthly": "month", "hourly": "hour", "nightly": "night",
          "spend": "payment", "send": "payment", "customers": "customer", "clients": "customer", "client": "customer",
          "stock": "stock", "inventory": "stock", "entries": "entry", "rows": "row", "postings": "posting", "booking": "posting",
          "bookings": "posting", "records": "entry", "record": "entry"}
_FILLER = frozenset("""a an the and or of for to in on at by with from as is are be been being was were we it its this that these those
not no do does did should must may can will would shall per each every all any only also than then so if when once while after before
up down over under above below more less most least new old use used uses using make makes made let lets allow allows allowed
set sets get gets via into out off one two three four five six seven eight nine ten there their they them our your you i""".split())


def _stems(text: str) -> frozenset[str]:
    out = set()
    for word in _WORD.findall(text):
        if word in _FILLER or len(word) < 3:
            continue
        word = _CANON.get(word, word)
        out.add(_CANON.get(contradiction._stem(word), contradiction._stem(word)))
    return frozenset(out)


# audiences: two decisions about different audiences ("guests" / "members") do not contradict each other on a number
_AUDIENCES = frozenset(contradiction._stem(w) for w in """guest guests member members admin admins administrator administrators employee
employees staff partner partners trusted legacy internal external premium paid enterprise express standard hotfix
hotfixes mobile web ios android anonymous verified returning retail business corporate public private production prod staging dev
development test sandbox""".split())

# --- numbers without a unit -------------------------------------------------------------------------------------------------------
_IDENTIFIER_BEFORE = frozenset("""version v job table page agent decision module rule item id no number port slot sprint adr rfc ipv qos level
tier mode phase stage step python java node tls ssl http oauth row column line chapter section figure ticket issue pr bug case
step track team set gen generation release build revision rev checkpoint wave round unit lot batch bucket shard partition""".split())
_CUE_BEFORE = frozenset("""at to is are was be of above over under below exceeds exceed exceeding hits hit reaches reach reached than least most
past beyond after within cap capped limit limits threshold minimum maximum max min up upto around about only hold holds size sized
count equals set starts start begins begin raise raised lower lowered increase increased decrease decreased from reaching falls
drops drop below until exactly roughly approximately score""".split())
_CURRENCY = frozenset(contradiction._stem(w) for w in "eur euro euros usd dollar dollars gbp pound pounds chf jpy cent cents sek nok dkk".split())
_ORDINAL = re.compile(r"^(?:st|nd|rd|th)\b")
_YEAR = range(1900, 2101)


def _unit_words() -> frozenset[str]:
    return frozenset(contradiction._UNITS)


_UNITS = _unit_words()


@lru_cache(maxsize=32768)
def _bare_numbers(text: str) -> frozenset[float]:
    """The numbers of ``text`` that state a value but carry no unit the quantity rules know ("limit 40,000", "starts at 80")."""
    values = set()
    for sentence in _SENTENCE.split(text):
        for match in _NUMBER.finditer(sentence):
            raw = match.group(1)
            if _ORDINAL.match(sentence[match.end():]) or sentence[match.end():match.end() + 2] == "x ":
                continue
            after = _WORD.findall(sentence[match.end():match.end() + 18])
            if after and after[0] in _UNITS:
                continue                # "5 minutes", "30 items": the quantity rules compare those
            if sentence[match.end():match.end() + 1] in ("%", ":"):
                continue
            before = _WORD.findall(sentence[max(0, match.start() - 40):match.start()])[-3:]
            if not before:
                continue
            if before[-1] in _IDENTIFIER_BEFORE:
                continue
            if not (set(before[-2:]) & _CUE_BEFORE):
                continue
            value = float(raw.replace(",", ""))
            if "," not in raw and value == int(value) and int(value) in _YEAR:
                continue
            values.add(value)
    return frozenset(values)


# --- absolute / conditional wording -----------------------------------------------------------------------------------------------
_LIMITLESS = re.compile(r"\bno (?:rate |size |daily |monthly |upper |hard |spending |transfer )?(?:cap|caps|limit|limits|limiting|maximum|ceiling|quota|"
                        r"restriction|restrictions|minimum|threshold)\b|\buncapped\b|\bunlimited\b|\bunrestricted\b|\bwithout (?:a |any )?"
                        r"(?:cap|limit|limits|minimum|threshold|restriction)\b|\bany (?:amount|size|value|number)\b|\bwhatever the\b|"
                        r"\bno (?:minimum|maximum)\b|\bregardless of\b|\bno rate limit\w*\b|\bexempt\b|\bexempted\b")
_LIMITED = re.compile(r"\b(?:cap|caps|capped|limit|limits|limited|maximum|ceiling|quota|threshold|up to|at most|no more than|at least|"
                      r"minimum|not exceed\w*|exceed\w*|above|over|below|under|only)\b")
_UNIVERSAL = re.compile(r"\b(?:every (?!\d|(?:other |single )?(?:hour|day|night|week|month|year|minute|second|sec|ms|\d))\w+|all (?!of the \w+ing)\w+|any(?:one|body)?|everyone|everybody|whatever|everything)\b")
_CONDITIONAL = re.compile(r"\b(?:above|over|under|below|at least|at most|up to|more than|less than|exceed\w*|only|minimum|maximum|"
                          r"threshold|unless|except)\b")
_BOUND = re.compile(r"\b(?:above|over|under|below|at least|at most|up to|more than|less than|exceed\w*|minimum|maximum|capped|cap of|limit of|limited to|from \d+)\b")
_ONE_AT_A_TIME = re.compile(r"\bone (?:\w+ )?at a time\b|\bone[- ]by[- ]one\b|\bsequential(?:ly)?\b|\bsingle (?:\w+ )?per (?:cycle|run|call|request)\b|"
                            r"\ba single (?:job|order|item|message|request|record|file)\b|\bone (?:job|order|item|message|request|record) per\b")
_BATCHED = re.compile(r"\bbatch(?:es|ed|ing)?\b|\bbulk\b|\bin groups\b|\bparallel\b|\bconcurrent(?:ly)?\b|\b\d+ (?:\w+ )?at a time\b")
_SAME_DAY = re.compile(r"\bsame[- ]day\b|\bsame business day\b|\bon the day\b|\bsame working day\b|\btoday\b|\bsame day\b")
_NEXT_DAY = re.compile(r"\bnext (?:working |business )?day\b|\bfollowing (?:working |business )?day\b|\bnext morning\b|\bnext working\b|"
                       r"\bday after\b|\bnext business\b")

# --- safeguards -------------------------------------------------------------------------------------------------------------------
_OFF = r"(?:skip\w*|disabl\w+|paus\w+|bypass\w*|turn(?:s|ed|ing)? off|switch(?:es|ed|ing)? off|stop\w*|drop\w*|remov\w+|without|no longer|ignor\w+|omit\w*|exempt\w*|deactivat\w+|suspend\w*|not needed|unneeded|no need|not required|off|lift\w*|relax\w*)"
_FAMILIES = {
    "watchdog": r"watchdog\w*|iwdg",
    "signature check": r"signatures?|signed|signing|checksum\w*|crc|integrity checks?",
    "encryption": r"tls|ssl|https|mtls|encrypt\w*|cipher\w*",
    "certificate pinning": r"pinning|pinned|certificate (?:check|validation|verification)\w*",
    "deduplication": r"idempoten\w*|dedup\w*|de-dup\w*|duplicate (?:protection|detection|handling)|duplicate (?:request|charge|order|payment|message|delivery)\w*",
    "canary stage": r"canar\w+|staged rollouts?|gradual rollouts?",
    "review": r"(?:code )?reviews?|approvals?|approver|sign-?off|four[- ]eyes",
    "virus scan": r"virus\w*|antivirus|malware|anti-virus",
    "audit trail": r"audit\w*",
    "rate limit": r"rate[- ]limit\w*|throttl\w+",
    "brown-out detector": r"brown[- ]?out|\bbor\b",
    "authentication": r"authenticat\w+|\bmfa\b|\b2fa\b|two[- ]factor",
    "validation": r"validat\w+|sanitis\w+|sanitiz\w+",
    "backup": r"backups?",
    "rollback": r"roll[- ]?backs?",
    "secrets vault": r"\bvault\b|\bkms\b|secrets? manager|\bhsm\b",
    "screening": r"screen\w*|watch-?lists?|sanctions?|\bpep\b",
}
_FAMILY_RX = {name: re.compile(r"\b(?:" + body + r")\b") for name, body in _FAMILIES.items()}
_OFF_RX = re.compile(r"\b" + _OFF + r"\b")
_IMPLIED_OFF = {
    "encryption": re.compile(r"\bplain[- ]?text\b|\bunencrypted\b|\bclear[- ]?text\b|\bclear text\b|\binsecure\b|\bhttp only\b|\bnot encrypted\b|\bno (?:tls|ssl|encryption)\b"),
    "signature check": re.compile(r"\bunsigned\b|\bunverified\b|\bwithout (?:a )?signature\b|\bno signature\b|\bunauthenticated\b|\bwithout verif\w+"),
    "authentication": re.compile(r"\bunauthenticated\b|\banonymous(?:ly)?\b|\bno (?:auth\w*|login|password)\b|\bwithout (?:auth\w*|login)\b"),
    "deduplication": re.compile(r"\b(?:handled|processed|treated|run|runs|executed) (?:on its own|on their own|independently|separately)\b|\bindependent(?:ly)?\b|\bwith no dedup\w*|\bno dedup\w*|\bdo not dedup\w*|\bnot dedup\w*|\bnon-?idempotent\b|\bnot idempotent\b|\bevery (?:request|call|delivery) creates\b"),
}


def _family_words(text: str, name: str) -> frozenset[str]:
    return frozenset(contradiction._stem(w) for m in _FAMILY_RX[name].finditer(text) for w in _WORD.findall(m.group(0)))


def _family_stance(sentences: list[str], name: str) -> str:
    """"on" when a sentence names the safeguard without skipping it, "off" when it is skipped, "" when it is not mentioned."""
    regex = _FAMILY_RX[name]
    implied = _IMPLIED_OFF.get(name)
    on = off = False
    for sentence in sentences:
        hit = regex.search(sentence)
        marker = implied.search(sentence) if implied else None
        if not hit and not marker:
            continue
        if marker:
            off = True
            continue
        before = _WORD.findall(sentence[max(0, hit.start() - 40):hit.start()])[-4:]       # a skipping word has to stand NEXT to the safeguard
        after = _WORD.findall(sentence[hit.end():hit.end() + 30])[:3]
        if _OFF_RX.search(" ".join(before + after)) or set(before[-2:]) & {"not", "no", "never"}:
            off = True
        else:
            on = True
    return "off" if off and not on else "on" if on else ""


# --- opposite pairs ---------------------------------------------------------------------------------------------------------------
_OPPOSITES: tuple[tuple[str, re.Pattern, re.Pattern], ...] = tuple((name, re.compile(left), re.compile(right)) for name, left, right in (
    ("deep sleep vs staying awake", r"\bdeep[- ]sleep\b|\bsleeps?\b|\bsleeping\b|\bpower[- ]?down\b|\blow[- ]power mode\b",
     r"\bstay(?:s|ing)? (?:awake|powered|active|on)\b|\bkeep\w* (?:\w+ )?(?:awake|powered|active|on)\b|\balways[- ]on\b|\bnever sleeps?\b|\bactive mode\b|\bstay in active\b|\bwithout sleeping\b"),
    ("two slots vs one slot", r"\ba/b\b|\bdual[- ](?:bank|slot|image|partition)\b|\btwo (?:slots|banks|partitions|images)\b|\bredundant (?:slot|bank|image|copy)\b|\bwith (?:automatic )?rollback\b",
     r"\bsingle[- ](?:slot|bank|image|partition|copy)\b|\bone (?:application |firmware )?(?:slot|bank|partition|image)\b|\bin place\b|\bover the one\b|\boverwrit\w+ the (?:running|existing|single)\b"),
    ("append only vs editing in place", r"\bappend[- ]only\b|\bimmutable\b|\breversing entr\w+|\bnever (?:update|updates|updated|edit|edited|delete|deleted)\b|\bwrite[- ]once\b|\bnever (?:update|delete) \w+ rows\b",
     r"\bin place\b|\boverwrit\w+\b|\bedit(?:s|ing)? (?:\w+ )?rows?\b|\bupdate(?:s|d)? (?:\w+ )?rows? (?:directly|in place)\b|\bcan edit\b|\bmay (?:edit|update|correct)\b|\bcorrect\w* (?:entr\w+|rows?|posting\w*) (?:after|directly)\b|\b(?:edit|update)s? the row\b|\bdirectly (?:update|edit)\w*"),
    ("server side vs client side", r"\bserver[- ]side\b|\bon the server\b|\bserver evaluat\w+|\bevaluated? (?:on|by) the server\b",
     r"\bclient[- ]side\b|\bin the browser\b|\bon the client\b|\bin the app\b|\bin the (?:web )?client\b|\bbrowser[- ]side\b"),
    ("secrets vault vs files", r"\bvault\b|\bkms\b|\bsecrets? manager\b|\bhsm\b",
     r"\benv(?:ironment)? files?\b|\.env\b|\bplain (?:config|text)\b|\bin (?:the )?(?:config|code|repo|repository|source)\b|\bhard[- ]?cod\w+\b|\bcommitted\b"),
    ("fed from a task vs from an interrupt", r"\b(?:fed|kicked|serviced|refreshed)\b(?: \w+){0,2} (?:from|by|in) the (?:\w+ )?task\b|\bonly from the (?:\w+ )?task\b",
     r"\b(?:fed|kicked|serviced|refreshed)\b(?: \w+){0,3} (?:interrupt|isr)\b|\bfrom (?:an? )?(?:timer )?(?:interrupt|isr)\b"),
    ("refund without return vs return first", r"\bwithout (?:a |any )?(?:return|sending (?:it|them|the \w+) back)\b|\bno returns? (?:needed|required)\b|\bkeep the (?:item|goods)\b",
     r"\b(?:ship|send|post)\w* (?:the |it |them )?(?:\w+ )?(?:items? )?back\b|\bmust return\b|\breturn the (?:item|goods)\b|\bbefore (?:a |the |any )?refund\b"),
    ("keep vs purge", r"\bimmutable\b|\bwrite[- ]once\b|\bnever (?:purge|delete)\w*",
     r"\bpurg\w+\b|\bdelete\w* (?:\w+ )?older\b|\bdrop old\b"),
))

_TLS_VERSION = re.compile(r"\b(?:tls|ssl)[\s-]*v?(1\.[0-3]|1|2|3)\b")
_TLS_MINIMUM = re.compile(r"\b(?:tls|ssl)[\s-]*v?(1\.[0-3])\+?\s*(?:minimum|or (?:newer|later|higher|above)|and (?:newer|above))|"
                          r"\b(?:minimum|at least|older than|earlier than|below|lower than)\s+(?:of\s+)?(?:tls|ssl)?[\s-]*v?(1\.[0-3])\b|"
                          r"\b(?:tls|ssl)[\s-]*v?(1\.[0-3])\+")


@dataclass(frozen=True)
class Profile:
    stems: frozenset[str]
    title_stems: frozenset[str]
    bare: frozenset[float]
    limitless: bool
    limited: bool
    limit_numbers: frozenset[float]
    universal: bool
    conditional: bool
    bounded: bool
    one_at_a_time: bool
    batched: bool
    same_day: bool
    next_day: bool
    safe: tuple[tuple[str, str], ...]
    safe_words: frozenset[str]
    opposites: tuple[tuple[str, str], ...]
    tls_versions: frozenset[float]
    tls_minimum: float
    audiences: frozenset[str]
    relax: bool
    tighten: bool


_RELAX = re.compile(r"\b(?:raise|raising|lift|lifting|increase|increasing|loosen\w*|relax\w*|more|higher|larger|bigger|extend\w*|expand\w*|"
                    r"allow(?:ing)? (?:more|larger|bigger|higher|big)|let\w* (?:\w+ )?(?:spend|send|transfer|pay)(?: \w+)? more)\b")
_TIGHTEN = re.compile(r"\b(?:lower|lowering|reduce|reducing|cut|tighten\w*|decrease|decreasing|less|fewer|smaller|shrink\w*)\b")


# "non-idempotent requests", "idempotent GET requests": the kind of request a rule is about, not a deduplication safeguard
_QUALIFIER = re.compile(r"\bnon-?idempotent\b|\bidempotent (?:get|put|head|delete|options|methods?|requests?|verbs?|calls?)\b|\bsafe (?:methods?|requests?)\b")


@lru_cache(maxsize=32768)
def _profile(title: str, summary: str) -> Profile:
    claim = contradiction._claim_text(title, summary, "")
    text = _QUALIFIER.sub(" ", spelled_to_digits(claim.lower().replace("’", "'")))
    sentences = [s for s in _SENTENCE.split(text) if s.strip()]
    title_text = spelled_to_digits(contradiction.strip_title_prefix(title).lower())
    safe = tuple((name, stance) for name in _FAMILIES if (stance := _family_stance(sentences, name)))
    opposites = []
    for name, left, right in _OPPOSITES:
        has_left = bool(left.search(text))
        has_right = bool(right.search(left.sub(" ", text)))        # a phrase that names the left side cannot also name the right
        if has_left != has_right:
            opposites.append((name, "L" if has_left else "R"))
    versions = frozenset(float(m.group(1)) if "." in m.group(1) else float(m.group(1)) for m in _TLS_VERSION.finditer(text))
    limit_numbers = frozenset(_bare_numbers(text))
    return Profile(
        stems=_stems(text), title_stems=_stems(title_text), bare=_bare_numbers(text),
        limitless=bool(_LIMITLESS.search(text)), limited=bool(_LIMITED.search(text) and (limit_numbers or _QUANT.search(text))),
        limit_numbers=limit_numbers, universal=bool(_UNIVERSAL.search(title_text)),
        conditional=bool(_CONDITIONAL.search(text) and (_QUANT.search(text) or limit_numbers or re.search(r"\bonly\b", text))),
        bounded=bool(_BOUND.search(text) and _QUANT.search(text)),
        one_at_a_time=bool(_ONE_AT_A_TIME.search(text)), batched=bool(_BATCHED.search(text)),
        same_day=bool(_SAME_DAY.search(text)), next_day=bool(_NEXT_DAY.search(text)),
        tls_minimum=max((float(g) for m in _TLS_MINIMUM.finditer(text) for g in m.groups() if g), default=0.0),
        safe=safe, safe_words=frozenset().union(*(_family_words(text, name) for name, _ in safe)) if safe else frozenset(),
        opposites=tuple(opposites), tls_versions=versions,
        audiences=frozenset(w for w in (contradiction._stem(x) for x in _WORD.findall(text)) if w in _AUDIENCES),
        relax=bool(_RELAX.search(title_text)), tighten=bool(_TIGHTEN.search(title_text)))


_QUANT = re.compile(r"\d")


_WEAK = frozenset(contradiction._stem(w) for w in """service services api apis data model models system systems app application layer module
component components feature features support handle manage management process processing default global shared common internal external
public private core base main general rule rules decision policy policies strategy approach standard use using""".split())


@lru_cache(maxsize=65536)
def topic_keys(title: str, summary: str) -> frozenset[str]:
    """Topic words of a title and summary, synonyms folded ("cap" = "limit", "transfer" = "payment"): how a decision that names no
    path finds the accepted decisions it may contradict (two shared words)."""
    return _stems(contradiction._claim_text(title, summary, "").lower()) - _WEAK


TEXT_NEIGHBOUR_SHARED = 2


@lru_cache(maxsize=65536)
def title_families(title: str) -> frozenset[str]:
    """The safeguards a title names (watchdog, signature check, TLS ...): two titles about one safeguard are neighbours."""
    lowered = title.lower()
    return frozenset(name for name, regex in _FAMILY_RX.items() if regex.search(lowered))


def _profile_of(decision) -> Profile:
    return _profile(decision.title, decision.summary or "")


def _scope_words(decision) -> frozenset[str]:
    from decigraph import overlap
    return overlap.scope_name_tokens(decision)


# words every decision log is full of: they say a text is about a decision, not what it decides
_META = frozenset(contradiction._stem(w) for w in """decision decisions proposal proposals propose proposed accept accepted accepts reject rejected supersede
superseded deprecate deprecated change changes changed other others word words person people thing things item items entry entries""".split())


def _shared(first: Profile, second: Profile, hints: frozenset[str] = frozenset(), exclude: frozenset[str] = frozenset()) -> list[str]:
    return sorted(((first.stems & second.stems) | hints) - exclude - _META)


def _different_audiences(first: Profile, second: Profile) -> bool:
    return bool(first.audiences - second.audiences) and bool(second.audiences - first.audiences)


def _show(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:g}"


def semantic_reasons(new, other) -> list[str]:
    """Why ``new`` and ``other`` may disagree in a way the lexicon rules do not see; [] when nothing fires.

    Both are Decision-like objects (title, summary, scope). Cheap: set operations over two cached profiles.
    """
    first, second = _profile_of(new), _profile_of(other)
    if not first.stems or not second.stems:
        return []
    hints = frozenset()
    shared = first.stems & second.stems
    scope_hint = frozenset()
    if len(shared) < 3:             # a file or folder name both scopes carry is one more shared subject word
        scope_hint = frozenset(_scope_words(new) & _scope_words(other))
        hints = scope_hint & (first.stems | second.stems)
    reasons: list[str] = []
    apart = _different_audiences(first, second)

    # a changed number without a unit
    if not apart and first.audiences == second.audiences and first.bare and second.bare and not (first.bare & second.bare):
        subject = _shared(first, second, hints, contradiction._UNIT_STEMS | _CURRENCY)      # "per minute" is not a subject: "login attempts" / "search requests"
        if len(subject) >= 2:
            reasons.append(f"different number for the same thing ('{_show(max(first.bare))}' vs '{_show(max(second.bare))}'; "
                           + ", ".join(subject[:3]) + ")")

    # absolute wording against a rule that sets a condition or a limit
    if not apart:
        subject = _shared(first, second, hints)
        for a, b, who in ((first, second, "new"), (second, first, "other")):
            if len(subject) >= 2 and a.limitless and b.limited and not b.limitless:
                reasons.append("one removes the limit the other sets (" + ", ".join(subject[:3]) + ")")
                break
            if len(subject) >= 2 and a.universal and not a.conditional and b.conditional and not b.universal \
                    and len(a.title_stems & b.title_stems) >= 2:
                reasons.append("one applies to everything, the other only under a condition (" + ", ".join(subject[:3]) + ")")
                break
        if not any(r.startswith("one ") for r in reasons):
            if (first.one_at_a_time and second.batched and not second.one_at_a_time) \
                    or (second.one_at_a_time and first.batched and not first.one_at_a_time):
                if len(subject) >= 1 + (0 if hints else 1):
                    reasons.append("one handles items one at a time, the other in batches (" + ", ".join(subject[:3]) + ")")
            elif (first.same_day and not first.next_day and second.next_day and not second.same_day) \
                    or (second.same_day and not second.next_day and first.next_day and not first.same_day):
                if len(subject) >= 1:
                    reasons.append("one acts the same day, the other the next day (" + ", ".join(subject[:3]) + ")")

    # a skipped, paused or disabled safeguard against the decision that has it
    own = dict(first.safe)
    theirs = dict(second.safe)
    for name in own.keys() & theirs.keys():
        if own[name] != theirs[name] and not apart:
            subject = _shared(first, second, hints, first.safe_words | second.safe_words)
            if subject or scope_hint:
                off, on = ("one", "the other") if own[name] == "off" else ("the other", "one")
                reasons.append(f"{off} skips or disables {name}, which {on} relies on (" + ", ".join((subject or sorted(scope_hint))[:3]) + ")")
                break

    # opposite designs the antonym table does not hold
    mine, yours = dict(first.opposites), dict(second.opposites)
    for name in mine.keys() & yours.keys():
        if mine[name] != yours[name] and not apart:
            subject = _shared(first, second, hints)
            if subject or scope_hint:
                reasons.append(f"opposite choices ({name}) about " + ", ".join((subject or sorted(scope_hint))[:3]))
                break

    # a TLS version below the accepted one
    for a, b in ((first, second), (second, first)):
        if a.tls_minimum and b.tls_versions and min(b.tls_versions) < a.tls_minimum and not apart:
            reasons.append(f"allows TLS {min(b.tls_versions):g}, below the accepted minimum of TLS {a.tls_minimum:g}" if b is second
                           else f"sets a minimum of TLS {a.tls_minimum:g}, above the TLS {min(b.tls_versions):g} the other allows")
            break

    # ask to raise or lower a limit another decision sets
    if not apart and not reasons:
        for a, b in ((first, second), (second, first)):
            if (a.relax or a.tighten) and b.limited and not a.bare and not a.limitless and b.limit_numbers:
                subject = _shared(first, second, hints, frozenset({"limit", "more", "customer"}) if False else frozenset())
                if len(subject) >= 3 and (a.relax or a.tighten):
                    reasons.append("one asks to change the limit the other sets (" + ", ".join(subject[:3]) + ")")
                    break
    return reasons

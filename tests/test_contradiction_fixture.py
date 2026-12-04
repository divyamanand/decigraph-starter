"""X8: measured recall and false-positive rate of the deterministic contradiction detector.

PAIRS are paraphrased contradictions written as a reviewer would write them (an accepted decision and a
new one that disagrees, with different wording). UNRELATED are decisions that share a code area but not
a topic. The detector is a heuristic: the test pins the measured numbers so a regression is visible and
documents what is still missed (KNOWN_MISSES).
"""
from itertools import combinations

import pytest

from decigraph import Decision, contradiction

# (accepted decision, new decision that contradicts it)
PAIRS = {
    "db-engine": (("Use PostgreSQL for order storage", "Orders are stored in PostgreSQL tables."),
                  ("Orders go into MongoDB documents", "We persist each order as a MongoDB document.")),
    "async": (("All request handlers are asynchronous", "Handlers use async/await end to end."),
              ("Keep request handlers synchronous", "We do not use async in the request path; handlers block.")),
    "money": (("Store money as integer cents", "Never use floating point for prices; amounts are integer cents."),
              ("Prices are stored as floats", "Price columns use floating point numbers for simplicity.")),
    "indent": (("Use tabs for indentation", "All source files indent with tabs."),
               ("Indent code with spaces", "Four spaces per indentation level.")),
    "keep-redux": (("Replace Redux with Zustand", "Global state moves to Zustand."),
                   ("Keep Redux Toolkit for global state", "Zustand is rejected; we stay on Redux Toolkit.")),
    "validate": (("Always validate input at the API boundary", "Every request payload is validated by the handler."),
                 ("Never validate request payloads in handlers", "Validation is done upstream by the gateway.")),
    "flags": (("Enable feature flags for all releases", "New features ship behind flags."),
              ("Disable feature flags in production", "Production runs with flags switched off.")),
    "architecture": (("Deploy as a single monolith", "One deployable unit for the whole backend."),
                     ("Split the backend into microservices", "Each domain becomes its own service.")),
    "api-style": (("Use REST for public APIs", "Public endpoints are REST resources."),
                  ("Public APIs will be GraphQL", "Clients query one GraphQL endpoint.")),
    "sessions": (("Cache user sessions in Redis", "Session lookups hit Redis first."),
                 ("Do not cache user sessions", "Sessions are read from the database on every request.")),
    "migrations": (("Run migrations automatically on startup", "The app applies pending migrations when it boots."),
                   ("Apply migrations manually", "Operators run migrations by hand, never at startup.")),
    "tests-db": (("Tests must hit a real database", "No mocks for persistence in tests."),
                 ("Mock the database in unit tests", "Persistence is faked with in-memory stubs.")),
    # Semantic contradictions with no shared vocabulary: out of reach of a word-level detector.
    "data-residency": (("Keep customer data inside the EU", "Storage and processing stay in European regions."),
                       ("Host the analytics warehouse in us-east-1", "Events are shipped to Virginia for processing.")),
}
KNOWN_MISSES: set = set()   # data-residency is caught since H40 (region lexicon)

UNRELATED = [
    ("Use structured JSON logging", "Log lines are JSON objects with a request id."),
    ("Rotate API keys every 90 days", "Keys older than 90 days are revoked by a scheduled job."),
    ("Require code review for database migrations", "A second engineer approves every schema change."),
    ("Never commit secrets", "Secrets live in the vault; pre-commit scans for keys."),
    ("Always run linters before merging", "CI blocks a merge when ruff reports errors."),
    ("Use semantic commit messages", "Commits start with feat, fix or chore."),
    ("Pin container base images by digest", "Dockerfiles reference sha256 digests."),
    ("Adopt trunk-based development", "Short-lived branches merge to main daily."),
    ("Document public functions with docstrings", "Every exported function has a docstring."),
    ("Set a 30 second timeout on outbound HTTP calls", "Clients use a shared session with timeouts."),
    ("Use UTC for all stored timestamps", "Convert to local time only at display."),
    ("Name test files after the module they test", "test_orders.py covers orders.py."),
    ("Limit pull requests to 400 changed lines", "Larger changes are split."),
    ("Use Terraform for infrastructure", "Cloud resources are declared in Terraform modules."),
    ("Run end-to-end tests nightly", "A scheduled pipeline runs the browser suite."),
    ("Prefer composition over inheritance", "Share behaviour through small collaborators."),
    ("Support the latest two Python versions", "CI tests on 3.12 and 3.13."),
    ("Expose Prometheus metrics on /metrics", "Every service publishes request latency histograms."),
    ("Use feature branches named after tickets", "Branch names look like ABC-123-short-title."),
    ("Keep functions under 50 lines", "Long functions are split into helpers."),
    ("Store uploads in object storage", "User files go to S3-compatible buckets."),
    ("Send transactional email through a provider", "Mail is queued and delivered by the provider."),
    ("Review dependencies monthly", "Dependabot pull requests are merged on the first Monday."),
    ("Write ADRs for cross-team changes", "Decisions touching several teams get a short ADR."),
]


def make(title, summary):
    return Decision(title=title, summary=summary)


def caught(name):
    first, second = PAIRS[name]
    a, b = make(*first), make(*second)
    return bool(contradiction.contradiction_reasons(b, a)) or bool(contradiction.contradiction_reasons(a, b))


def test_recall_on_paraphrased_contradictions():
    results = {name: caught(name) for name in PAIRS}
    hits = {name for name, ok in results.items() if ok}
    missed = set(PAIRS) - hits
    assert len(hits) >= 9, f"missed: {sorted(missed)}"
    assert missed <= KNOWN_MISSES, f"unexpected misses: {sorted(missed - KNOWN_MISSES)}"
    assert len([n for n in hits if n not in KNOWN_MISSES]) / (len(PAIRS) - len(KNOWN_MISSES)) == 1.0


def test_core_ten_meets_the_seven_of_ten_bar():
    core = [name for name in PAIRS if name not in KNOWN_MISSES][:10]
    assert len(core) == 10 and sum(caught(name) for name in core) >= 7


def test_false_positives_on_unrelated_decisions_stay_low():
    decisions = [make(*item) for item in UNRELATED]
    pairs = list(combinations(decisions, 2))
    # decisions from different contradiction pairs are unrelated too: first of one against first of another
    firsts = [make(*pair[0]) for pair in PAIRS.values()]
    seconds = [make(*pair[1]) for pair in PAIRS.values()]
    cross = [(x, y) for i, x in enumerate(firsts) for j, y in enumerate(seconds) if i != j]
    flagged = [(x.title, y.title) for x, y in pairs + cross if contradiction.contradiction_reasons(x, y)]
    total = len(pairs) + len(cross)
    assert total >= 400
    assert len(flagged) / total <= 0.02, flagged


def test_reasons_explain_themselves():
    reasons = contradiction.contradiction_reasons(make(*PAIRS["async"][1]), make(*PAIRS["async"][0]))
    assert reasons and all(isinstance(r, str) and r for r in reasons)
    assert any("synchronous" in r.lower() or "async" in r.lower() for r in reasons)


def test_unrelated_negation_is_not_a_contradiction():
    a = make("Never commit secrets", "Secrets live in the vault.")
    b = make("Always run linters", "CI runs ruff on every push.")
    assert contradiction.contradiction_reasons(a, b) == []


@pytest.mark.parametrize("first,second", [
    (("Use Redis for caching", "S"), ("Use PostgreSQL for orders", "S")),
    (("Use tabs in Makefiles", "S"), ("Use spaces in Python", "S")),
])
def test_different_slots_are_not_contradictions(first, second):
    assert contradiction.contradiction_reasons(make(*first), make(*second)) == []

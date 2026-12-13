"""Build demo repositories with a believable history of decisions, people and code.

    python demo/build_demo.py [target-folder]

Creates two Git repositories under the target folder (default: ../decigraph-demos):

* shop-api  - three people and an AI agent, a superseded decision, an agent decision
              waiting for confirmation, an overdue review, and a feature branch whose
              decision conflicts with one on main.
* notes-web - a stricter team: two approvals needed, agents may only propose.

Everything in them is made up. Re-running replaces the folders it created before.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from decigraph import Alternative, Decision, DecisionService, Scope
from decigraph.service import Actor

MARKER = ".decigraph-demo"
ASHA = Actor.human("asha@shop.example", name="Asha Rao")
BEN = Actor.human("ben@shop.example", name="Ben Okoro")
CHEN = Actor.human("chen@shop.example", name="Chen Wei")
AGENT = Actor.agent("claude-code", on_behalf_of="ben@shop.example")
START = datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now

    def day(self, number: int, hour: int = 10) -> None:
        self.now = START + timedelta(days=number, hours=hour - 9)


class Repo:
    def __init__(self, root: Path, clock: Clock) -> None:
        self.root, self.clock = root, clock

    def git(self, *args: str, who: Actor | None = None) -> str:
        env = dict(os.environ)
        if who is not None:
            stamp = self.clock().isoformat()
            env.update(GIT_AUTHOR_NAME=who.name or who.id, GIT_AUTHOR_EMAIL=who.id, GIT_AUTHOR_DATE=stamp,
                       GIT_COMMITTER_NAME=who.name or who.id, GIT_COMMITTER_EMAIL=who.id, GIT_COMMITTER_DATE=stamp)
        done = subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True, env=env)
        return done.stdout.strip()

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text.lstrip("\n"), encoding="utf-8", newline="\n")

    def commit(self, who: Actor, message: str, *decisions: Decision) -> str:
        if decisions:
            message += "\n\n" + "\n".join(f"Decision: {decision.short_id}" for decision in decisions)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, who=who)
        return self.git("rev-parse", "HEAD")


def fresh(target: Path) -> None:
    if target.exists():
        if not (target / MARKER).exists():
            sys.exit(f"{target} exists and was not created by this script; choose another folder")
        shutil.rmtree(target)
    target.mkdir(parents=True)
    (target / MARKER).write_text("Created by decigraph demo/build_demo.py. Safe to delete.\n", encoding="utf-8")


def start(target: Path, config: str) -> tuple[Repo, DecisionService, Clock]:
    fresh(target)
    clock = Clock()
    repo = Repo(target, clock)
    repo.git("init", "-q", "-b", "main")
    repo.git("config", "user.name", "Ben Okoro")
    repo.git("config", "user.email", "ben@shop.example")
    repo.git("config", "commit.gpgsign", "false")
    service = DecisionService(target, clock=clock)
    (service.base_dir / "config.yaml").write_text(config, encoding="utf-8")
    (service.base_dir / ".gitignore").write_text("graph/index/\n.lock\n*.tmp\n", encoding="utf-8")
    (service.base_dir / ".gitattributes").write_text("* text eol=lf\n", encoding="utf-8")
    return repo, service, clock


def decided(service: DecisionService, by: Actor, approver: Actor, **fields) -> Decision:
    proposed = service.propose(Decision(**fields), actor=by).decisions[0]
    return service.accept(proposed.id, actor=approver).decisions[0]


def build_shop(target: Path) -> None:
    repo, service, clock = start(target, "allow_agent_accept: true\nrequired_approvals: 1\napprovers: []\nallow_self_approval: true\n")
    repo.write("README.md", """
# shop-api (demo)

A made-up shop backend used to demonstrate DeciGraph. Try:

    decigraph status
    decigraph why src/shop/payments.py:14
    decigraph graph
    decigraph review --base main        # on the feature/carts-in-redis branch
""")
    repo.write(".gitignore", "__pycache__/\n" + MARKER + "\n")
    repo.write("src/shop/__init__.py", "")
    repo.write("src/shop/db.py", '''
"""Database access for the shop."""
import sqlite3


def connect(path="shop.db"):
    return sqlite3.connect(path)
''')
    sqlite = decided(
        service, ASHA, ASHA, title="Store orders in SQLite", summary="Orders are kept in a local SQLite file.",
        context="We needed something working in the first week.", rationale="Zero setup for a prototype.",
        scope=Scope(paths=["src/shop/db.py"], tags=["database"]))
    repo.commit(ASHA, "Start the shop API with a SQLite store", sqlite)

    clock.day(6)
    rest = decided(
        service, BEN, ASHA, title="REST with JSON for the public API",
        summary="Public endpoints are REST resources that speak JSON.",
        context="Partners integrate with plain HTTP clients.", rationale="Every partner can call it without a special client.",
        alternatives=[Alternative(name="gRPC", rejected_reason="Partners cannot use it from browsers")],
        consequences=["Versioning goes in the URL: /v1/..."],
        scope=Scope(paths=["src/shop/api"], components=["api"], tags=["api"]))
    repo.write("src/shop/api/__init__.py", "")
    repo.write("src/shop/api/routes.py", '''
"""Public REST routes."""
from shop import orders


def get_order(order_id):
    return {"order": orders.load(order_id)}


def create_order(payload):
    return {"order": orders.create(payload)}, 201
''')
    repo.write("src/shop/orders.py", '''
"""Orders."""
from shop import db


def load(order_id):
    row = db.connect().execute("select * from orders where id = ?", (order_id,)).fetchone()
    return row


def create(payload):
    connection = db.connect()
    connection.execute("insert into orders (customer, total) values (?, ?)", (payload["customer"], payload["total"]))
    connection.commit()
    return payload
''')
    repo.commit(BEN, "Add order routes", rest)

    clock.day(20)
    postgres = service.supersede(sqlite.id, Decision(
        title="Use PostgreSQL for orders and payments",
        summary="Orders and payments live in PostgreSQL; SQLite is gone.",
        context="Two API servers could not share one SQLite file, and we lost writes under load.",
        rationale="PostgreSQL gives us real transactions across servers and the team already runs it.",
        alternatives=[Alternative(name="MySQL", rejected_reason="No one on the team has run it in production"),
                      Alternative(name="MongoDB", rejected_reason="Payments need multi-row transactions")],
        consequences=["Every environment needs a PostgreSQL instance", "Schema changes go through migrations"],
        scope=Scope(paths=["src/shop/db.py", "src/shop/orders.py", "src/shop/payments.py"], components=["storage"],
                    tags=["database"])), actor=ASHA, note="SQLite cannot be shared by two servers").decisions[0]
    service.comment(postgres.id, actor=CHEN, text="Agreed. Please keep the connection pool under 20 per server.")
    repo.write("src/shop/db.py", '''
"""Database access for the shop."""
import os

import psycopg


def connect():
    return psycopg.connect(os.environ["SHOP_DATABASE_URL"])
''')
    repo.commit(ASHA, "Move the store to PostgreSQL", postgres)

    clock.day(27)
    idempotent = service.propose(Decision(
        title="Payments are idempotent by request key",
        summary="Every payment request carries a key; repeating a request never charges twice.",
        context="A partner retried a timed-out request and the customer was charged twice.",
        rationale="A unique key per request lets the database reject the duplicate.",
        consequences=["Clients must send an Idempotency-Key header"],
        scope=Scope(paths=["src/shop/payments.py"], components=["payments"], tags=["payments"])), actor=CHEN).decisions[0]
    service.link(idempotent.id, "depends_on", postgres.id, actor=CHEN, note="relies on a unique constraint")
    idempotent = service.accept(idempotent.id, actor=ASHA, note="Yes, after last week's incident").decisions[0]
    repo.write("src/shop/payments.py", '''
"""Payments."""
from shop import db


def charge(order_id, amount, request_key):
    connection = db.connect()
    seen = connection.execute("select 1 from payments where request_key = %s", (request_key,)).fetchone()
    if seen:
        return {"status": "already charged"}
    connection.execute("insert into payments (order_id, amount, request_key) values (%s, %s, %s)",
                       (order_id, amount, request_key))
    connection.commit()
    return {"status": "charged"}
''')
    repo.commit(CHEN, "Make payments idempotent", idempotent)

    clock.day(34)
    retry = service.propose(Decision(
        title="Retry payment provider calls with backoff",
        summary="Calls to the payment provider are retried up to three times with exponential backoff.",
        context="The provider returns 503 for a few seconds during its deploys.",
        rationale="Short outages should not fail a checkout; idempotency keys make retries safe.",
        alternatives=[Alternative(name="Fail fast and let the client retry", rejected_reason="Mobile clients give up")],
        scope=Scope(paths=["src/shop/payments.py"], components=["payments"], tags=["payments", "resilience"])),
        actor=AGENT).decisions[0]
    service.link(retry.id, "depends_on", idempotent.id, actor=AGENT, note="retries are only safe with request keys")
    retry = service.accept(retry.id, actor=AGENT, note="Ben asked me to go ahead").decisions[0]
    repo.write("src/shop/payments.py", '''
"""Payments."""
import time

from shop import db


def charge(order_id, amount, request_key):
    connection = db.connect()
    seen = connection.execute("select 1 from payments where request_key = %s", (request_key,)).fetchone()
    if seen:
        return {"status": "already charged"}
    for attempt in range(3):
        if call_provider(order_id, amount, request_key):
            break
        time.sleep(2 ** attempt)
    else:
        return {"status": "provider unavailable"}
    connection.execute("insert into payments (order_id, amount, request_key) values (%s, %s, %s)",
                       (order_id, amount, request_key))
    connection.commit()
    return {"status": "charged"}


def call_provider(order_id, amount, request_key):
    return True
''')
    sha = repo.commit(BEN, "Retry the payment provider", retry)
    service.implement(retry.id, actor=AGENT, commits=[sha[:12]], status="implemented")

    clock.day(41)
    cache = decided(
        service, BEN, CHEN, title="Redis is a cache only",
        summary="Product pages are cached in Redis. Nothing in Redis is the only copy of business data.",
        context="Product pages were slow, and Redis was already available.",
        rationale="A cache can be lost without losing data, so Redis needs no backups or failover.",
        consequences=["Anything in Redis must be rebuildable from PostgreSQL"],
        scope=Scope(paths=["src/shop/cache.py"], components=["storage"], tags=["cache", "redis"]),
        review_by=date(2026, 11, 1))
    service.link(cache.id, "related_to", postgres.id, actor=BEN)
    repo.write("src/shop/cache.py", '''
"""Read-through cache for product pages."""
import redis

client = redis.Redis()


def product_page(product_id, render):
    cached = client.get(f"product:{product_id}")
    if cached:
        return cached
    page = render(product_id)
    client.setex(f"product:{product_id}", 300, page)
    return page
''')
    repo.commit(BEN, "Cache product pages", cache)

    clock.day(48)
    nosql = service.propose(Decision(
        title="Keep carts in DynamoDB", summary="Shopping carts move to DynamoDB.",
        rationale="Carts are simple key-value data.", scope=Scope(tags=["carts"])), actor=CHEN).decisions[0]
    service.reject(nosql.id, actor=ASHA, reason="A second database to run is not worth it for carts")
    graphql = service.propose(Decision(
        title="Offer GraphQL next to REST", summary="Add a GraphQL endpoint for the mobile app.",
        context="The mobile app makes six REST calls to draw one screen.",
        rationale="One round trip per screen.", scope=Scope(paths=["src/shop/api"], components=["api"], tags=["api"])),
        actor=AGENT).decisions[0]
    service.link(graphql.id, "related_to", rest.id, actor=AGENT)
    service.comment(graphql.id, actor=ASHA, text="Not convinced yet. Can a /v1/screens endpoint do the same?")
    service.implement(rest.id, actor=BEN, status="implemented")
    repo.commit(BEN, "Record cart and GraphQL discussions")

    # A feature branch whose decision contradicts one on main: the pull-request check reports it.
    clock.day(55)
    repo.git("checkout", "-q", "-b", "feature/carts-in-redis")
    carts = decided(
        service, CHEN, CHEN, title="Carts live in Redis",
        summary="Shopping carts are stored only in Redis, with a 30-day expiry.",
        context="Carts are read on every page and PostgreSQL was the bottleneck.",
        rationale="Redis is fast and carts are short-lived.",
        scope=Scope(paths=["src/shop/cache.py", "src/shop/carts.py"], components=["storage"], tags=["carts", "redis"]))
    service.link(carts.id, "conflicts_with", cache.id, actor=CHEN,
                 note="Carts would be business data that exists only in Redis")
    repo.write("src/shop/carts.py", '''
"""Shopping carts."""
from shop.cache import client


def add(cart_id, item):
    client.rpush(f"cart:{cart_id}", item)
    client.expire(f"cart:{cart_id}", 30 * 24 * 3600)
''')
    repo.write("src/shop/cache.py", (target / "src/shop/cache.py").read_text(encoding="utf-8")
               + "\n\ndef cart_client():\n    return client\n")
    repo.commit(CHEN, "Store carts in Redis", carts)
    repo.git("checkout", "-q", "main")


def build_notes(target: Path) -> None:
    repo, service, clock = start(target, "allow_agent_accept: false\nrequired_approvals: 2\napprovers: []\nallow_self_approval: false\n")
    repo.write("README.md", "# notes-web (demo)\n\nA made-up notes app. This team needs two approvals per decision,\n"
                            "people cannot approve their own proposals, and agents may only propose.\n")
    repo.write(".gitignore", "node_modules/\n" + MARKER + "\n")
    repo.write("src/editor/index.js", "export function mount(el) {\n  el.contentEditable = true;\n}\n")
    repo.write("src/sync/index.js", "export function push(note) {\n  return fetch('/notes', { method: 'POST', body: JSON.stringify(note) });\n}\n")

    def quorum(by: Actor, first: Actor, second: Actor, **fields) -> Decision:
        proposed = service.propose(Decision(**fields), actor=by).decisions[0]
        service.approve(proposed.id, actor=first)
        return service.accept(proposed.id, actor=second).decisions[0]

    markdown = quorum(ASHA, BEN, CHEN, title="Notes are stored as Markdown",
                      summary="A note's source of truth is Markdown text.",
                      rationale="Users can export and read their notes anywhere.",
                      alternatives=[Alternative(name="A rich-text JSON document", rejected_reason="Locks users into our editor")],
                      scope=Scope(paths=["src/editor"], tags=["format"]))
    repo.commit(ASHA, "Start the editor", markdown)
    clock.day(9)
    offline = quorum(BEN, ASHA, CHEN, title="The app works offline first",
                     summary="Every action works without a connection and syncs later.",
                     rationale="People take notes on trains and planes.",
                     scope=Scope(paths=["src/sync", "src/editor"], tags=["sync"]))
    service.link(offline.id, "depends_on", markdown.id, actor=BEN, note="plain text merges well")
    repo.commit(BEN, "Add sync", offline)
    clock.day(16)
    crdt = service.propose(Decision(
        title="Merge edits with a CRDT", summary="Concurrent edits are merged with a text CRDT instead of last-write-wins.",
        context="Two devices editing one note offline currently lose one side's changes.",
        rationale="A CRDT merges both sides without a server round trip.",
        alternatives=[Alternative(name="Last write wins", rejected_reason="Silently loses text")],
        scope=Scope(paths=["src/sync"], tags=["sync"])), actor=Actor.agent("claude-code", on_behalf_of="chen@shop.example")).decisions[0]
    service.link(crdt.id, "depends_on", offline.id, actor=CHEN)
    repo.commit(CHEN, "Propose CRDT merging")
    service.approve(crdt.id, actor=BEN, note="Worth it; the bug reports keep coming")
    repo.commit(BEN, "Approve CRDT merging")


def main() -> None:
    base = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "decigraph-demos").resolve()
    build_shop(base / "shop-api")
    build_notes(base / "notes-web")
    print(f"Built {base / 'shop-api'}\nBuilt {base / 'notes-web'}")


if __name__ == "__main__":
    main()

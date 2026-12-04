"""GitHub reviews client, against a local stub server (no real network)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from decigraph.platform_github import ApproverReport, PlatformError, fetch_approvers

TOKEN = "ghp_SUPERSECRET123"
HEAD = "a" * 40
OLD = "b" * 40


def review(login, state, commit=HEAD, rid=1):
    return {"id": rid, "user": {"login": login}, "state": state, "commit_id": commit}


class Stub:
    def __init__(self):
        self.pages = {}      # page number -> (status, body bytes/obj, headers)
        self.routes = {}     # request path (no query) -> (status, body, headers); wins over pages
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                parsed = urlparse(self.path)
                page = int(parse_qs(parsed.query).get("page", ["1"])[0])
                stub.requests.append((self.path, self.headers.get("Authorization")))
                status, body, headers = stub.routes.get(parsed.path) or stub.pages.get(page, (200, [], {}))
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v.replace("{base}", stub.url))
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub():
    s = Stub()
    yield s
    s.close()


def run(stub, reviews=None):
    if reviews is not None:
        stub.pages[1] = (200, reviews, {})
    return fetch_approvers("o/r", 7, TOKEN, HEAD, api_url=stub.url)


def test_basic_approval_and_auth_header(stub):
    report = run(stub, [review("alice", "APPROVED")])
    assert isinstance(report, ApproverReport)
    assert report.approvers == ("alice",)
    path, auth = stub.requests[0]
    assert path.startswith("/repos/o/r/pulls/7/reviews") and "per_page=100" in path
    assert auth == f"Bearer {TOKEN}"


def test_no_approvals_is_an_empty_report_not_an_error(stub):
    assert run(stub, [review("alice", "COMMENTED")]).approvers == ()


def test_pagination_past_100_reviews(stub):
    page1 = [review(f"u{i}", "COMMENTED", rid=i) for i in range(100)]
    page2 = [review("late", "APPROVED", rid=200)]
    stub.pages[1] = (200, page1, {"Link": '<{base}/repos/o/r/pulls/7/reviews?per_page=100&page=2>; rel="next"'})
    stub.pages[2] = (200, page2, {})
    assert run(stub).approvers == ("late",)
    assert len(stub.requests) == 2


def test_last_review_per_reviewer_wins_across_pages(stub):
    stub.pages[1] = (200, [review("al", "APPROVED", rid=1)],
                     {"Link": '<{base}/x?page=2>; rel="next", <{base}/x?page=9>; rel="last"'})
    stub.pages[2] = (200, [review("al", "CHANGES_REQUESTED", rid=2)], {})
    assert run(stub).approvers == ()


def test_stale_commit_does_not_count(stub):
    report = run(stub, [review("al", "APPROVED", commit=OLD), review("bo", "APPROVED")])
    assert report.approvers == ("bo",)
    assert report.stale == ("al",)


def test_dismissed_does_not_count(stub):
    assert run(stub, [review("al", "APPROVED"), review("al", "DISMISSED", rid=2)]).approvers == ()


def test_reapproval_after_changes_requested_counts(stub):
    reviews = [review("al", "CHANGES_REQUESTED"), review("al", "APPROVED", rid=2)]
    assert run(stub, reviews).approvers == ("al",)


def test_comment_after_approval_does_not_revoke(stub):
    assert run(stub, [review("al", "APPROVED"), review("al", "COMMENTED", rid=2)]).approvers == ("al",)


def test_changes_requested_supersedes_approval(stub):
    assert run(stub, [review("al", "APPROVED"), review("al", "CHANGES_REQUESTED", rid=2)]).approvers == ()


def test_reviewer_logins_case_insensitive(stub):
    reviews = [review("Al", "APPROVED"), review("al", "CHANGES_REQUESTED", rid=2)]
    assert run(stub, reviews).approvers == ()


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_http_errors_fail_closed(stub, status):
    stub.pages[1] = (status, {"message": "nope"}, {})
    with pytest.raises(PlatformError) as e:
        run(stub)
    assert str(status) in str(e.value)


@pytest.mark.parametrize("status,headers", [
    (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"}),
    (429, {"Retry-After": "30"}),
    (403, {"Retry-After": "30"}),
])
def test_rate_limit_fails_closed(stub, status, headers):
    stub.pages[1] = (status, {"message": "rate"}, headers)
    with pytest.raises(PlatformError, match="(?i)rate limit"):
        run(stub)


@pytest.mark.parametrize("body", [b"not json", b'{"a": 1}', b'[1, 2]', b'[{"state": "APPROVED"}]'])
def test_malformed_json_fails_closed(stub, body):
    stub.pages[1] = (200, body, {})
    with pytest.raises(PlatformError):
        run(stub)


def test_network_error_fails_closed():
    with pytest.raises(PlatformError, match="(?i)network"):
        fetch_approvers("o/r", 1, TOKEN, HEAD, api_url="http://127.0.0.1:1", timeout=2)


def test_next_link_to_other_host_is_refused(stub):
    stub.pages[1] = (200, [], {"Link": '<http://evil.example/x?page=2>; rel="next"'})
    with pytest.raises(PlatformError):
        run(stub)
    assert len(stub.requests) == 1


def test_endless_pagination_is_bounded(stub):
    stub.pages[1] = (200, [], {"Link": '<{base}/x?page=1>; rel="next"'})
    with pytest.raises(PlatformError, match="(?i)pages"):
        run(stub)


@pytest.mark.parametrize("bad", [dict(repo="nope"), dict(pr_number=0), dict(token=""), dict(head_sha="")])
def test_bad_arguments_rejected(bad):
    args = dict(repo="o/r", pr_number=1, token=TOKEN, head_sha=HEAD)
    args.update(bad)
    with pytest.raises(PlatformError):
        fetch_approvers(api_url="http://127.0.0.1:1", **args)


def test_token_never_in_errors_or_repr(stub):
    for status in (401, 403, 404):
        stub.pages[1] = (status, {"message": f"bad {TOKEN}"}, {})
        with pytest.raises(PlatformError) as e:
            run(stub)
        assert TOKEN not in str(e.value) and TOKEN not in repr(e.value)
    stub.pages[1] = (200, f"garbage {TOKEN}".encode(), {})
    with pytest.raises(PlatformError) as e:
        run(stub)
    assert TOKEN not in str(e.value) and TOKEN not in repr(e.value)
    with pytest.raises(PlatformError) as e:
        fetch_approvers("o/r", 1, TOKEN, HEAD, api_url="http://127.0.0.1:1", timeout=2)
    assert TOKEN not in str(e.value) and TOKEN not in repr(e.value)
    assert TOKEN not in repr(run(stub, [review("al", "APPROVED")]))

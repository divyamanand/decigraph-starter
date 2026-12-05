"""GitHub pull-request reviews client (stdlib only).

Recorded decision: stale and dismissed approvals do NOT count. Only a reviewer's
latest decisive review (APPROVED / CHANGES_REQUESTED / DISMISSED) is considered,
and an approval counts only when it was made on the PR's current head commit.

The client fails closed: any problem raises PlatformError, never an empty pass.
The token is sent only in the Authorization header, only to the configured API
origin, and never appears in messages or reprs. Response bodies are not quoted.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_API_URL = "https://api.github.com"
MAX_PAGES = 100  # 10,000 reviews; GitHub caps far below this
_DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}


class PlatformError(Exception):
    """The platform could not give a trustworthy answer."""


@dataclass(frozen=True)
class ApproverReport:
    """Reviewers whose current approval counts, and those whose approval is stale."""
    approvers: tuple[str, ...]
    stale: tuple[str, ...] = ()
    head_sha: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme.lower(), parts.netloc.lower()


def _next_link(header: str | None) -> str | None:
    for part in (header or "").split(","):
        match = re.match(r'\s*<([^>]*)>\s*;(.*)', part)
        if match and re.search(r'rel\s*=\s*"?(?:[^",;]*\s)?next(?:\s[^",;]*)?"?', match.group(2)):
            return match.group(1)
    return None


def _get(url: str, token: str, timeout: float, team: bool = False) -> tuple[object, str | None]:
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "decigraph",
    })
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read()
            link = response.headers.get("Link")
    except urllib.error.HTTPError as error:
        raise _http_failure(error, team) from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = getattr(error, "reason", error)
        raise PlatformError(f"network error talking to the GitHub API: {type(reason).__name__}") from None
    try:
        return json.loads(raw.decode("utf-8")), link
    except (ValueError, UnicodeDecodeError):
        raise PlatformError("GitHub API returned malformed JSON") from None


def _http_failure(error: urllib.error.HTTPError, team: bool = False) -> PlatformError:
    status, headers = error.code, error.headers
    if status == 429 or (status == 403 and (
            headers.get("x-ratelimit-remaining") == "0" or headers.get("Retry-After") is not None)):
        wait = headers.get("Retry-After")
        hint = f"; retry after {wait}s" if wait else ""
        return PlatformError(f"GitHub API rate limit hit (HTTP {status}){hint}")
    meaning = {
        401: "the token was rejected",
        403: ("the token cannot read the members of the team" if team
              else "the token lacks permission to read this pull request"),
        404: ("team not found, or the token cannot see it" if team
              else "repository or pull request not found, or the token cannot see it"),
    }.get(status, "unexpected response")
    extra = ""
    if status == 403 and team:
        extra = (". The default Actions token cannot read an organisation's teams (the pull-request permission is not the "
                 "problem). Fix: pass a token that may read the team (a fine-grained token with organisation Members: "
                 "read, or a classic one with read:org) as the Action's github-token input, or list the team's members "
                 "under codeowner_teams in the base config.yaml, or name people instead of the team in CODEOWNERS")
    elif status == 403:
        needs = headers.get("X-Accepted-GitHub-Permissions")
        extra = (f". GitHub answered that it needs: {needs[:120]}" if needs else "") + (
            ". Fix: give the workflow (or job) `permissions: pull-requests: read` (and `contents: read`); for a pull request from a fork pass a token "
            "that has pull-requests: read as the Action's github-token input; with SSO "
            "enforced, authorise the token for the organisation")
    return PlatformError(f"GitHub API error: HTTP {status} ({meaning}){extra}")


def _parse(reviews: list, head_sha: str) -> ApproverReport:
    latest: dict[str, tuple[str, str]] = {}
    for item in reviews:
        if not isinstance(item, dict):
            raise PlatformError("GitHub API returned an unexpected review entry")
        user, state = item.get("user"), item.get("state")
        if not isinstance(state, str):
            raise PlatformError("GitHub API returned a review without a state")
        if state not in _DECISIVE:
            continue  # COMMENTED / PENDING never change an approval
        if "user" in item and user is None:
            continue  # deleted account: cannot be attributed, so cannot count
        login = user.get("login") if isinstance(user, dict) else None
        if not isinstance(login, str) or not login:
            raise PlatformError("GitHub API returned a review without a reviewer")
        commit = item.get("commit_id")
        latest[login.lower()] = (login, state, commit if isinstance(commit, str) else "")
    approvers, stale = [], []
    for login, state, commit in latest.values():
        if state != "APPROVED":
            continue
        (approvers if commit == head_sha else stale).append(login)
    return ApproverReport(tuple(sorted(approvers, key=str.lower)), tuple(sorted(stale, key=str.lower)), head_sha)


def fetch_approvers(repo: str, pr_number: int, token: str, head_sha: str,
                    api_url: str = DEFAULT_API_URL, timeout: float = 30) -> ApproverReport:
    """Who currently approves `repo`#`pr_number` at `head_sha`? Raises PlatformError on any doubt."""
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise PlatformError("repo must look like 'owner/name'")
    if not isinstance(pr_number, int) or isinstance(pr_number, bool) or pr_number < 1:
        raise PlatformError("pr_number must be a positive integer")
    if not token:
        raise PlatformError("a GitHub token is required")
    if not head_sha:
        raise PlatformError("head_sha is required to judge whether approvals are stale")
    base = api_url.rstrip("/")
    reviews = _get_all(f"{base}/repos/{repo}/pulls/{pr_number}/reviews?per_page=100", base, token, timeout)
    return _parse(reviews, head_sha)


def _get_all(first_url: str, base: str, token: str, timeout: float, team: bool = False) -> list:
    """Every item of a paginated list endpoint; never follows a link to another host."""
    url: str | None = first_url
    items: list = []
    for _ in range(MAX_PAGES):
        if _origin(url) != _origin(base):
            raise PlatformError("GitHub pagination pointed at a different host; refusing to send the token there")
        page, link = _get(url, token, timeout, team)
        if not isinstance(page, list):
            raise PlatformError("GitHub API returned an unexpected response shape")
        items.extend(page)
        url = _next_link(link)
        if url is None:
            return items
    raise PlatformError(f"GitHub list exceeded {MAX_PAGES} pages; refusing to guess")


def fetch_team_members(org: str, team: str, token: str, api_url: str = DEFAULT_API_URL,
                       timeout: float = 30) -> frozenset[str]:
    """Lowercased logins of the members of `org`/`team`. Raises PlatformError on any doubt (fails closed).

    Needs a token that may read the organisation's teams; the default Actions token cannot, so a team owner
    in CODEOWNERS only verifies when the workflow supplies such a token (see the README).
    """
    if not re.fullmatch(r"[\w.-]+", org or "") or not re.fullmatch(r"[\w.-]+", team or ""):
        raise PlatformError("team must look like '@org/team'")
    if not token:
        raise PlatformError("a GitHub token is required")
    base = api_url.rstrip("/")
    members = _get_all(f"{base}/orgs/{org}/teams/{team}/members?per_page=100", base, token, timeout, team=True)
    logins = set()
    for member in members:
        login = member.get("login") if isinstance(member, dict) else None
        if not isinstance(login, str) or not login:
            raise PlatformError("GitHub API returned a team member without a login")
        logins.add(login.lower())
    return frozenset(logins)

"""action.yml hands the pull request, repository and token to `decigraph review` for verified approvals."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "action.yml").read_text()
ACTION = yaml.safe_load(TEXT)
STEP = next(step for step in ACTION["runs"]["steps"] if step.get("id") == "review")
SCRIPT = STEP["run"]


def test_review_step_receives_pr_context_through_env():
    env = STEP["env"]
    assert env["GITHUB_TOKEN"] == "${{ inputs.github-token }}"
    assert env["EVENT_NAME"] == "${{ github.event_name }}"
    assert env["REPOSITORY"] == "${{ github.repository }}"
    assert env["PR_NUMBER"] == "${{ github.event.pull_request.number }}"
    assert env["PR_HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"


def test_options_are_passed_only_for_pull_request_events():
    # The options are added inside an `if` on the event name, never unconditionally.
    match = re.search(r'if \[ "\$EVENT_NAME" = "pull_request" \][^\n]*\n(?P<body>.*?)\n\s*fi\b', SCRIPT, re.S)
    assert match, "the options must be guarded by an event-name check"
    body = match.group("body")
    assert '--github-repo "$REPOSITORY"' in body and '--pr "$PR_NUMBER"' in body
    assert '--github-head-sha "$PR_HEAD_SHA"' in body
    outside = SCRIPT.replace(body, "")
    assert "--github-repo" not in outside and "--pr " not in outside
    assert '"${platform[@]}"' in SCRIPT or '"${extra[@]}"' in SCRIPT


def test_token_is_never_echoed_or_put_on_a_command_line():
    for step in ACTION["runs"]["steps"]:
        script = step.get("run", "")
        assert "set -x" not in script and "xtrace" not in script
        for line in script.splitlines():
            if re.search(r"\b(echo|printf)\b", line):
                assert "GITHUB_TOKEN" not in line and "GH_TOKEN" not in line and "inputs.github-token" not in line
    assert "inputs.github-token" not in SCRIPT and "--token" not in SCRIPT
    assert TEXT.count("${{ inputs.github-token }}") == 2  # review env and comment env only


def test_installs_only_from_action_path():
    installs = [s["run"] for s in ACTION["runs"]["steps"] if "pip install" in s.get("run", "")]
    assert installs and all("$GITHUB_ACTION_PATH" in run and "http" not in run for run in installs)


def test_fail_on_default_documented():
    spec = ACTION["inputs"]["fail-on"]
    assert spec["default"] == "tamper" and "tamper" in spec["description"]


def test_readme_documents_pull_requests_read():
    readme = (ROOT / "README.md").read_text()
    assert "pull-requests: read" in readme
    assert "verify_approvals" in readme

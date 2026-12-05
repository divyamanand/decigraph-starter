"""AF6: onboarding documentation claims (fork workflow, signing vs outside contributors, merge queue, codeowner_teams
bootstrap, conflicts_with, shared-checkout trap, GNUPGHOME, legacy statuses). Each claim is a phrase that must be in the
one place a reader looks, and the contradictions the round 10 reviewers found must be gone."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
PM = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
CHECKLIST = (ROOT / "docs" / "rollout-checklist.md").read_text(encoding="utf-8")
SIGNING = (ROOT / "docs" / "ci-signing.md").read_text(encoding="utf-8")
MODEL = (ROOT / "docs" / "security-model.md").read_text(encoding="utf-8")


def section(text: str, heading: str, level: str = "##") -> str:
    start = text.index(heading)
    nxt = re.search(rf"\n{level} (?!#)", text[start + len(heading):])
    return text[start:start + len(heading) + (nxt.start() if nxt else len(text))]


def test_the_sample_workflow_triggers_on_merge_group():
    block = section(README, "## GitHub Action").split("```yaml", 1)[1].split("```", 1)[0]
    on = block.split("permissions:")[0]
    assert "pull_request" in on and "merge_group" in on


def test_merge_queue_docs_are_one_consistent_story():
    queue = section(README, "### Merge queue and squash merges", "###")
    assert "must" in queue and "required" in queue and "merge_group" in queue
    for name, text in (("README", README), ("pm-guide", PM), ("checklist", CHECKLIST), ("security-model", MODEL)):
        assert "bot step" not in text, f"{name} still suggests a queue bot step that runs repair"
    assert "two pull requests" in PM and "re-queue" in PM
    assert "decigraph repair" in PM.split("two pull requests", 1)[1][:700]
    assert "merge_group" in CHECKLIST and "must" in CHECKLIST.split("merge_group", 1)[1][:400]


def test_fork_workflow_for_contributors_and_maintainers():
    forks = section(README, "### Pull requests from forks", "###")
    for phrase in ("pipx install", "decigraph doctor --fix", "decigraph commit", "Allow edits by maintainers",
                   "Do not squash", "first-time contributor", "Approve and run", "never accept your own"):
        assert phrase in forks, phrase
    assert "maintainer" in forks and "triage" in forks and "link" in forks
    assert "Pull requests from forks" in CHECKLIST and "Allow edits by maintainers" in CHECKLIST
    assert "Do not squash" in CHECKLIST or "No squash" in CHECKLIST


def test_signed_commits_block_outside_contributors_and_the_docs_say_so():
    forks = section(README, "### Pull requests from forks", "###")
    assert "require_signed_commits" in forks and "outside contributor" in forks
    assert "signing_keys" in forks and "trusted_committers" in forks
    assert "outside contributors" in CHECKLIST.split("## 2.", 1)[1].split("require_signed_commits", 1)[1][:900]
    assert "outside contributor" in SIGNING.lower()


def test_codeowner_teams_bootstrap_has_a_first_step():
    teams = PM.split("**CODEOWNERS with a team.**", 1)[1].split("\n\n", 1)[0]
    assert "first step" in teams and "individual" in teams and "logins" in teams
    assert "then" in teams and "codeowner_teams" in teams


def test_conflicts_with_is_a_temporary_marker():
    link = section(PM, "## 4. Approve")
    assert "temporary marker" in link
    assert "accepted_decisions_conflict" in link and "supersede" in link
    rows = [line for line in section(PM, "## 6. What fails the check").splitlines() if line.startswith("| `accepted_decisions_conflict`")]
    assert len(rows) == 1 and "validate" in rows[0] and "warning" in rows[0]


def test_shared_checkout_trap_is_near_the_top_of_the_pm_guide():
    assert PM.index("shared checkout trap") < PM.index("## 1. Install")
    assert PM.count("## The shared checkout trap") == 0 and PM.count("shared checkout trap") >= 1
    assert "decigraph commit" in PM[:PM.index("## 1. Install")]


def test_stale_fork_branch_warning_is_documented_once():
    rows = [line for line in section(PM, "## 6. What fails the check").splitlines() if line.startswith("| `base_policy_moved_on`")]
    assert len(rows) == 1 and "merge" in rows[0]
    assert "base_policy_moved_on" in section(README, "### Checking before you push", "###")


def test_gnupghome_path_length_is_documented():
    assert "GNUPGHOME" in SIGNING and "gpg-agent" in SIGNING and "short" in SIGNING.split("GNUPGHOME", 1)[1][:600]


def test_legacy_obsolete_and_withdrawn_statuses_are_documented():
    assert "Obsolete" in PM and "Withdrawn" in PM
    assert "decigraph deprecate --tag legacy-status:obsolete" in PM or "legacy-status:obsolete" in PM


def test_small_command_behaviour_is_documented():
    assert "needs no `--reason`" in PM
    assert "once a day" in PM and "once a day" in README
    assert "stored as the commit" in README

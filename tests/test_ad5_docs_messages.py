"""Wave 13 AD5: documentation and message fixes (pm-guide table, rollout checklist, policy_strengthened visible,
per-PR approval, repeated --path, decigraph-mcp without the extra)."""
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from conftest import git

from decigraph import review
from decigraph.cli import main

ROOT = Path(__file__).resolve().parent.parent
PM_GUIDE = (ROOT / "docs" / "pm-guide.md").read_text(encoding="utf-8")
CHECKLIST = (ROOT / "docs" / "rollout-checklist.md").read_text(encoding="utf-8")


def section6_rows():
    start = PM_GUIDE.index("## 6. What fails the check")
    end = PM_GUIDE.index("\n## 7.")
    return [line for line in PM_GUIDE[start:end].splitlines() if line.startswith("| `")]


def test_pm_guide_section_6_has_one_row_per_finding_code():
    seen = Counter()
    for row in section6_rows():
        first_cell = row.split("|")[1]
        for code in re.findall(r"`([a-z_]+)`", first_cell):
            seen[code] += 1
    repeated = {code: count for code, count in seen.items() if count > 1}
    assert not repeated, f"codes listed in more than one row of the table: {repeated}"
    assert "candidate_conflict" in seen and "triage_required" in seen


def test_no_internal_ticket_ids_in_user_docs():
    pattern = re.compile(r"\bH\d{2}\b|\b(?:AA|AB|AC|AD)\d\b")
    for name in ("README.md", "docs/pm-guide.md", "docs/security-model.md", "docs/rollout-checklist.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        found = [(number, line[:80]) for number, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
        assert not found, f"{name} leaks internal ticket ids: {found}"


def test_the_wording_only_sentence_is_not_repeated():
    assert PM_GUIDE.count("case, punctuation") == 1


def test_import_advice_does_not_contradict_itself():
    # one paragraph says "do not loop accept over list --status proposed"; the other must not tell you to do it
    assert "Accept them in batches with `decigraph list --status proposed`" not in PM_GUIDE
    assert "Do not loop `decigraph accept` over `list --status proposed`" in PM_GUIDE


def test_rollout_checklist_step_two_matches_what_review_does():
    start = CHECKLIST.index("## 2. Make identity real")
    section = CHECKLIST[start:CHECKLIST.index("## 3.")]
    assert "policy_strengthened" in section
    assert "stay red" not in section and "tamper-tier" not in section
    assert "policy_weakened" in section                       # loosening is the error


def test_pm_guide_explains_policy_codes_in_one_row_each():
    rows = [row for row in section6_rows() if "policy_" in row.split("|")[1]]
    codes = {code for row in rows for code in re.findall(r"`(policy_[a-z_]+)`", row.split("|")[1])}
    assert {"policy_weakened", "policy_changed", "policy_strengthened"} <= codes


def test_pm_guide_says_approval_is_per_pull_request_not_per_decision():
    assert "per pull request, not per decision" in PM_GUIDE
    paragraph = PM_GUIDE[PM_GUIDE.index("per pull request, not per decision"):][:900]
    assert "agent" in paragraph


def test_pm_guide_documents_repeating_path():
    assert "repeat `--path`" in PM_GUIDE.lower() or "repeat the flag" in PM_GUIDE.lower()


def test_two_paths_after_one_flag_get_a_hint_not_a_bare_argparse_error(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    capsys.readouterr()
    with pytest.raises(SystemExit) as stop:
        main(["propose", "--title", "Use two stores", "--summary", "Sum.", "--path", "src/a", "src/b"])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "--path" in err and "repeat" in err.lower() and "--path src/a --path src/b" in err


def test_a_repeated_path_flag_still_works(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    assert main(["init"]) in (0, None)
    assert (main(["propose", "--title", "Use two stores", "--summary", "Sum.", "--path", "src/a", "--path", "src/b"]) or 0) == 0


def write_config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")


def test_policy_strengthened_is_one_visible_line_in_the_pull_request_comment(git_repo):
    write_config(git_repo, "required_approvals: 1\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "start")
    git(git_repo, "branch", "-M", "main")
    git(git_repo, "checkout", "-q", "-b", "feature")
    write_config(git_repo, "required_approvals: 2\napprovers: [asha@example.com, ben@example.com]\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "tighten")
    report = review.review(git_repo, "main", "HEAD")
    text = review.to_markdown(report)
    lines = [line for line in text.splitlines() if "stricter rules" in line]
    assert len(lines) == 1, text
    assert "Passed" in text and "tightened" in lines[0].lower()


def test_decigraph_mcp_without_the_extra_prints_one_line_with_the_install_command():
    code = ("import sys; sys.modules['fastmcp'] = None\n"
            "from decigraph.mcp_cli import main\n"
            "raise SystemExit(main([]))")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                          env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"})
    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    assert len(lines) == 1 and 'decigraph-core[mcp]' in lines[0] and "fastmcp" in lines[0]


def test_the_console_script_points_at_the_launcher_that_checks_the_extra():
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'decigraph-mcp = "decigraph.mcp_cli:main"' in toml

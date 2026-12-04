"""H15: the pull-request comment stays small however many findings there are; --json stays complete."""
from decigraph import Decision, review
from decigraph.review import DecisionChange, Finding, ReviewReport


def big_report(problems=200, overlaps=40, added=120) -> ReviewReport:
    report = ReviewReport(base="main", head="HEAD")
    ids = []
    for n in range(added):
        decision = Decision(title=f"Decision number {n}", summary="s")
        ids.append(decision.id)
        report.titles[decision.id] = decision.title
        report.changes.append(DecisionChange(decision, "added", None, "proposed", "asha@example.com"))
    for n in range(problems):
        code = ("candidate_conflict", "duplicate_decision", "supersede_scope_mismatch")[n % 3]
        report.findings.append(Finding(code, "warning", f"problem {n} about {code}", (ids[n % added],)))
    for n in range(overlaps):
        report.findings.append(Finding("accepted_scope_overlap", "info", f"overlap {n}", (ids[n], ids[(n + 1) % added])))
    return report


def test_markdown_comment_is_capped_with_a_count_per_code():
    report = big_report()
    text = review.to_markdown(report)
    assert text.count("| warning |") == review.MAX_ROWS
    assert "… 150 more problems" in text and "candidate_conflict: 50" in text and "--show-all" in text
    assert "… 70 more changes (70 added)" in text
    assert "… 35 more pairs of decisions share code (40 in total)" in text
    assert len(text) < 30_000 and "{" not in text.split("### Problems")[0]


def test_show_all_lists_everything_and_json_is_always_complete():
    report = big_report()
    full = review.to_markdown(report, show_all=True)
    assert full.count("| warning |") == 200 and "more problems" not in full and "more pairs" not in full
    assert len(review.to_json(report)["findings"]) == 240 and len(review.to_json(report)["changes"]) == 120


def test_a_small_report_is_unchanged():
    report = big_report(problems=3, overlaps=2, added=4)
    text = review.to_markdown(report)
    assert "more" not in text.replace("Compared", "") and text.count("| warning |") == 3


def test_cli_show_all_flag_is_accepted():
    from decigraph.cli import build_parser
    assert build_parser().parse_args(["review", "--base", "main", "--show-all"]).show_all is True

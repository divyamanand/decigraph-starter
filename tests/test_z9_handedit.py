"""Z9 (H37): hand-edit errors say what to do instead: `correct`, `amend`, `supersede`, and what `repair` is for."""
from decigraph import review
from test_docs_claims import start, edit, commit, git
from decigraph.service import Actor


def messages(report, code):
    return [f.message for f in report.findings if f.code == code]


def test_accepted_content_changed_names_correct_and_supersede(git_repo):
    service, accepted, _ = start(git_repo)
    edit(service, accepted, "title: Use PostgreSQL", "title: Use Oracle")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    text = " ".join(messages(report, "accepted_content_changed"))
    assert "decigraph correct" in text and "supersede" in text


def test_review_unjournaled_change_names_correct_and_repair(git_repo):
    service, accepted, proposed = start(git_repo)
    edit(service, accepted, "title: Use PostgreSQL", "title: Use Oracle")
    edit(service, proposed, "title: Adopt GraphQL", "title: Adopt gRPC")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = messages(report, "unjournaled_change")
    assert found
    assert all("decigraph correct" in m and "decigraph amend" in m and "repair" in m and "merge" in m for m in found), found


def test_verify_hash_mismatch_names_correct_and_says_repair_is_for_merges(git_repo):
    service, accepted, _ = start(git_repo)
    edit(service, accepted, "title: Use PostgreSQL", "title: Use Oracle")
    commit(git_repo)
    issues = review.verify_worktree(git_repo).issues
    text = " ".join(i.message for i in issues if i.code == "hash_mismatch")
    assert "decigraph correct" in text and "decigraph repair" in text and "merge" in text

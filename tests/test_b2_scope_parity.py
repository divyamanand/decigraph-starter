"""Wave 14 B2: scope laundering parity (propose and review agree), retired revival on paraphrases, bulk/single accept screens."""
import pytest
from conftest import git
from test_y3_scope_and_triage import ASHA, Project

from decigraph import Decision, Scope, candidates, overlap


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


LAUNDER_OLD = ("OTA images must be signed with Ed25519",
               "Every OTA image carries an Ed25519 signature and the device refuses unsigned images.")
LAUNDER_NEW = ("OTA images may skip signature checks in recovery mode",
               "Recovery mode accepts unsigned OTA images so field techs can reflash.")


def test_launder_cross_path_contradiction_that_propose_flags_is_not_silent_in_review(project):
    project.add(LAUNDER_OLD[0], paths=["ota"], summary=LAUNDER_OLD[1])
    project.branch()
    project.add(LAUNDER_NEW[0], paths=["docs/design.md"], summary=LAUNDER_NEW[1])
    codes = [f.code for f in project.findings("triage_required", "candidate_conflict", "cross_path_candidate")]
    assert codes and set(codes) <= {"cross_path_candidate", "triage_required"}, codes


# ------------------------------------------------------------------ H73: retired revival on paraphrases
RETIRED = ("Log in JSON format", "All services log JSON lines.")
PARAPHRASES = [
    ("Adopt JSON-formatted logging", "All services log JSON lines."),                        # identical summary
    ("Structured logging everywhere", "Every service emits structured JSON log records, one per line."),
    ("Services write their logs as JSON", "Each service logs one JSON line per event."),
    ("Emit JSON log lines from every service", "Logs are JSON, one line per record."),
    ("Make logging JSON-based", "All services log in JSON format, a line each."),
]


def _revives(project, retire, new_title, new_summary, path="src/api"):
    old = project.add(RETIRED[0], paths=[path], summary=RETIRED[1], accept=False)
    (project.service.reject if retire == "rejected" else project.service.deprecate)(old.id, actor=ASHA, reason="no")
    project.branch()
    project.add(new_title, paths=[path], summary=new_summary)
    return [f for f in project.findings("revives_retired_decision")]


@pytest.mark.parametrize("retire", ["rejected", "deprecated"])
@pytest.mark.parametrize("title,summary", PARAPHRASES)
def test_a_paraphrase_of_a_retired_decision_in_the_same_scope_is_flagged(project, retire, title, summary):
    assert _revives(project, retire, title, summary), (title, retire)


def test_an_unrelated_decision_sharing_two_words_with_a_retired_one_stays_quiet(project):
    old = project.add("Damaged goods must be sent back before refund", paths=["ops/refunds"],
                      summary="The customer returns damaged goods first.", accept=False)
    project.service.reject(old.id, actor=ASHA, reason="no")
    project.branch()
    project.add("Refunds go back in the same currency", paths=["ops/refunds"], summary="Refunds use the payment currency.")
    assert project.findings("revives_retired_decision") == []


def test_a_paraphrase_with_an_identical_summary_in_the_same_scope_is_flagged(project):
    assert _revives(project, "rejected", *PARAPHRASES[0], path="src/api") != []


# ------------------------------------------------------------------ "Read these before signing": retired decisions and ranking
def _covering(project, title, summary, paths):
    from decigraph import review
    project.branch()
    project.add(title, paths=paths, summary=summary)
    from test_y3_scope_and_triage import commit
    commit(project.repo, "feature")
    return review.review(project.repo, "main", "HEAD").covering


def test_read_these_lists_a_revived_rejected_decision_marked_as_retired(project):
    old = project.add(RETIRED[0], paths=["src/api"], summary=RETIRED[1], accept=False)
    project.service.reject(old.id, actor=ASHA, reason="no")
    covering = _covering(project, *PARAPHRASES[0], ["src/api"])
    rows = [(d.id, why) for entry in covering for d, why in entry.covered_by]
    assert any(i == old.id and why.startswith("RETIRED, rejected") for i, why in rows), rows


def test_the_contradicted_decision_is_in_the_first_five_when_the_path_holds_36(project):
    for n in range(35):
        project.add(f"Refund rule {n} for {['cards', 'vouchers', 'wallets', 'coupons', 'gifts'][n % 5]} batch {n}",
                    paths=["ops/refunds"], summary=f"Refund handling number {n} follows the ops checklist.")
    project.add("Refunds are paid to the original payment method", paths=["ops/refunds"],
                summary="Money goes back to the card or account the customer used originally.")
    covering = _covering(project, "Refunds are issued as store credit", "Customers receive store credit instead of money on the card or account they originally used.",
                         ["ops/refunds"])
    titles = [d.title for entry in covering for d, _ in entry.covered_by][:5]
    assert "Refunds are paid to the original payment method" in titles, titles


# ------------------------------------------------------------------ CLI: single accept screen, order of the list, bulk messages
import json
import sys

from decigraph import DecisionQuery, DecisionService
from decigraph.cli import main
from decigraph.service import Actor

CARA = Actor.human("cara@example.com", name="Cara")
CARA_ID = "human:cara@example.com"


@pytest.fixture
def cli_repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", CARA_ID)
    assert main(["init"]) in (0, None)
    return git_repo


def _add(service, title, *, summary="S", paths=("src/orders",), accept=True):
    decision = service.propose(Decision(title=title, summary=summary, scope=Scope(paths=list(paths))), actor=ASHA).decisions[0]
    if accept:
        service.accept(decision.id, actor=CARA)
    return decision


def _cli(capsys, *args):
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def test_a_single_accept_runs_the_conflict_screen_a_bulk_accept_runs(cli_repo, capsys):
    service = DecisionService(cli_repo)
    _add(service, "Use PostgreSQL for orders", summary="Orders live in PostgreSQL.")
    clash = _add(service, "Use MongoDB for orders", summary="Orders are documents.", accept=False)
    code, out, err = _cli(capsys, "accept", clash.id)
    assert code != 0 and "Use PostgreSQL for orders" in err + out and "include-conflicts" in err + out
    assert service.get(clash.id).status == "proposed"
    code, out, err = _cli(capsys, "accept", clash.id, "--include-conflicts")
    assert code == 0 and service.get(clash.id).status == "accepted"


def test_a_single_accept_of_an_unrelated_decision_is_not_screened_out(cli_repo, capsys):
    service = DecisionService(cli_repo)
    _add(service, "Use PostgreSQL for orders", summary="Orders live in PostgreSQL.")
    fine = _add(service, "Log in JSON", summary="Structured logs.", paths=("src/log",), accept=False)
    assert _cli(capsys, "accept", fine.id)[0] == 0


def test_the_list_comes_before_the_accept_when_a_person_is_at_the_terminal(cli_repo, capsys, monkeypatch):
    service = DecisionService(cli_repo)
    _add(service, "Sessions live in Memcached", paths=("src/web",))
    new = _add(service, "Session cache entries expire after an hour", paths=("src/web",), accept=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    code, out, err = _cli(capsys, "accept", new.id)
    assert code != 0 and "Sessions live in Memcached" in out and "before you accept" in out
    assert service.get(new.id).status == "proposed"               # nothing was recorded after the answer n
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    code, out, _ = _cli(capsys, "accept", new.id)
    assert code == 0 and service.get(new.id).status == "accepted"
    other = _add(service, "Session cookies are HttpOnly", paths=("src/web",), accept=False)
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("--yes must not ask"))
    code, out, _ = _cli(capsys, "accept", other.id, "--yes")
    assert code == 0 and "ALREADY recorded" in out


def test_without_a_terminal_the_heading_says_the_accept_is_already_recorded(cli_repo, capsys):
    service = DecisionService(cli_repo)
    _add(service, "Sessions live in Memcached", paths=("src/web",))
    new = _add(service, "Session cache entries expire after an hour", paths=("src/web",), accept=False)
    code, out, _ = _cli(capsys, "accept", new.id)
    assert code == 0 and "ALREADY recorded" in out and "before signing" not in out


def test_the_cli_list_marks_a_retired_decision_as_retired(cli_repo, capsys):
    service = DecisionService(cli_repo)
    old = _add(service, RETIRED[0], summary=RETIRED[1], paths=("src/api",), accept=False)
    service.reject(old.id, actor=ASHA, reason="no")
    new = _add(service, PARAPHRASES[0][0], summary=PARAPHRASES[0][1], paths=("src/api",), accept=False)
    code, out, _ = _cli(capsys, "accept", new.id)
    assert "RETIRED, rejected" in out and RETIRED[0] in out


def _clash_batch(service, count):
    for n in range(count):
        _add(service, f"Use PostgreSQL for ledger{n}", summary=f"Ledger {n} lives in PostgreSQL.", paths=(f"src/l{n}",))
    return [_add(service, f"Use MongoDB for ledger{n}", summary=f"Ledger {n} is documents.", paths=(f"src/l{n}",), accept=False)
            for n in range(count)]


def test_bulk_skip_messages_name_both_decisions_and_have_no_placeholder(cli_repo, capsys):
    service = DecisionService(cli_repo)
    _clash_batch(service, 3)
    code, out, _ = _cli(capsys, "accept", "--all-ready")
    assert "<other>" not in out and "<id>" not in out
    for line in out.splitlines():
        assert line.count("`") % 2 == 0, line
    assert "Use MongoDB for ledger0" in out and "Use PostgreSQL for ledger0" in out


def test_bulk_json_names_the_partner_of_every_held_decision_and_text_names_ten(cli_repo, capsys):
    service = DecisionService(cli_repo)
    _clash_batch(service, 12)
    code, out, _ = _cli(capsys, "accept", "--all-ready", "--json")
    held = json.loads(out)["skipped_decisions"]
    assert len(held) == 12 and all(item["partners"][0]["title"].startswith("Use PostgreSQL for ledger") for item in held)
    code, out, _ = _cli(capsys, "accept", "--all-ready")
    assert code != 0 and out.count(" may conflict with 'Use PostgreSQL for ledger") == 10 and "2 more held pairs" in out

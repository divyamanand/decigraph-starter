"""`decigraph doctor`: an informational look at how much of the gate is switched on. Fails only with --strict."""
from __future__ import annotations

import json
import re
from importlib import metadata
from pathlib import Path

from decigraph import __version__, codeowners, gitio, reachability

RECOMMENDED_CODEOWNERS = "/.decisions/ @your-org/decision-owners"
RECOMMENDED_GITHUB_OWNERS = "/.github/ @your-org/decision-owners"
CODEOWNERS_ADVICE = (
    "Recommended: require review from people you trust for decision records and for the workflow that checks "
    "them. Add these lines to .github/CODEOWNERS (text only; DeciGraph does not write the file):\n"
    f"  {RECOMMENDED_CODEOWNERS}\n"
    f"  {RECOMMENDED_GITHUB_OWNERS}\n"
    "then turn on branch protection with 'Require review from Code Owners' and require the DeciGraph check."
)


def _team_warnings(owners: codeowners.CodeOwners, policy) -> list[str]:
    """H63: a team owner can only approve a policy change or a decision when its members are known."""
    if owners.status != "present":
        return []
    teams = sorted({owner.lower() for path in (codeowners.DECISIONS_DIR, ".decisions/config.yaml")
                    for owner in owners.owners_for(path) if owner.startswith("@") and "/" in owner})
    missing = [team for team in teams if team not in policy.codeowner_teams]
    if not missing:
        return []
    return [f"CODEOWNERS names the team {', '.join(missing)} for .decisions/. DeciGraph can only expand a team when "
            "the review has a token that may read the organisation's teams (the default Actions token cannot); without "
            "that, no team member can approve a policy change (policy_change_approved never fires) or count as a "
            "decision approver. Give the Action such a token, or list the members under codeowner_teams in "
            ".decisions/config.yaml (for example '@org/team': [github-login, ...])."]


def _merge_group_warnings(root: Path, policy) -> list[str]:
    """H63: with verify_approvals, a merge_group run cannot check approvals (it has no pull request)."""
    if policy is None or not policy.verify_approvals:
        return []
    folder = root / ".github" / "workflows"
    warnings = []
    for path in sorted(folder.glob("*.y*ml")) if folder.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lowered = text.lower()
        if "decigraph" not in lowered or "merge_group" not in lowered:
            continue
        name = f".github/workflows/{path.name}"
        if "pull_request" not in lowered:
            warnings.append(
                f"{name}: the DeciGraph check runs on merge_group only, and verify_approvals is on: a queue run has no "
                "pull request, so approvals are never verified against GitHub reviews. Add a pull_request trigger and "
                "make that run the required check (docs/ci-signing.md).")
        else:
            warnings.append(
                f"{name}: runs on merge_group with verify_approvals on. The queue run skips the GitHub approval check "
                "(info verification_skipped_merge_group): approvals are not re-verified there, only in each "
                "pull_request run, so that run must stay a required check (docs/ci-signing.md).")
    return warnings


def _agent_author_warnings(root: Path, policy) -> list[str]:
    """H63: commits by an agent's own e-mail (noreply@anthropic.com, x[bot]@...) that no alias or trusted entry maps."""
    from decigraph import authorship
    try:
        log = gitio.run(root, "log", "-n", "300", "--format=%aE")
    except gitio.GitError:
        return []
    found = sorted({line.strip().lower() for line in log.splitlines() if line.strip()
                    and authorship.looks_like_agent(line)
                    and not policy.is_alias_mapped(line) and not policy.is_trusted_committer(line)})
    if not found:
        return []
    return [f"Recent commits are authored by {', '.join(found)}, which looks like an agent, bot or noreply address that "
            "author_aliases and trusted_committers do not list. Review reports every decision event in such a commit as "
            "actor_commit_mismatch. Onboard it in a policy-only pull request a CODEOWNER approves: map it to the person "
            "it acts for (author_aliases: {<address>: <person e-mail>}), or list a bot under trusted_committers with "
            "require_signed_commits (docs/ci-signing.md)."]


def _editable() -> bool:
    """True only for a real editable install: pip's record says so AND the code is not inside site-packages (H64: a
    regular install from a local folder was reported as editable)."""
    if "site-packages" in Path(__file__).resolve().parts or "dist-packages" in Path(__file__).resolve().parts:
        return False
    try:
        text = metadata.distribution("decigraph-core").read_text("direct_url.json")
        return bool(text and json.loads(text).get("dir_info", {}).get("editable"))
    except (metadata.PackageNotFoundError, ValueError):
        return False


_PINNED = re.compile(r"^(?:[0-9a-f]{40}|v?\d+\.\d+\.\d+)$")
_USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.M)


def _workflow_warnings(root: Path, owners: codeowners.CodeOwners) -> list[str]:
    """Gaps around the gate itself: who may edit .github/, and whether the workflow is bounded and pinned."""
    warnings = []
    covered = owners.status == "present" and bool(owners.owners_for(".github/")) \
        and bool(owners.owners_for(".github/workflows/x.yml"))
    if not covered:
        warnings.append(
            "CODEOWNERS does not cover .github/ (and so the workflow that runs the check): a pull request can edit "
            "the workflow to disable the gate. Add '/.github/ @your-org/decision-owners' to CODEOWNERS and require "
            "review from Code Owners in branch protection.")
    workflows = root / ".github" / "workflows"
    files = sorted(workflows.glob("*.y*ml")) if workflows.is_dir() else []
    texts = {}
    for path in files:
        try:
            texts[path] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    uses_merge_queue = any("merge_group" in text for text in texts.values())
    for path, text in texts.items():
        if "decigraph" not in text.lower():
            continue
        name = f".github/workflows/{path.name}"
        if uses_merge_queue and "merge_group" not in text:
            warnings.append(
                f"{name}: other workflows run on merge_group (this repository uses a merge queue) but the DeciGraph "
                "check triggers only on pull_request, so the merge-queue commit is never checked. Add a merge_group "
                "trigger (see the README, 'Merge queue and squash merges').")
        if "timeout-minutes" not in text:
            warnings.append(f"{name}: no timeout-minutes on the job; add one (for example 10) so a hung run cannot stall merges.")
        if "concurrency" not in text:
            warnings.append(f"{name}: no concurrency group; add one with cancel-in-progress so stale runs do not queue up.")
        loose = [ref for ref in _USES.findall(text) if "@" in ref and not ref.startswith("./")
                 and not _PINNED.match(ref.rsplit("@", 1)[1])]
        if loose:
            warnings.append(f"{name}: actions not pinned to an exact release or commit SHA: {', '.join(sorted(set(loose)))}. "
                            "A moving tag can change what runs your gate.")
    return warnings


_HEAD_SIGNATURE_HINTS = {
    "G": "HEAD commit has a good signature (git trusts the key).",
    "N": "HEAD commit is not signed. Sign commits that add journal events (git commit -S, or commit.gpgsign true).",
    "E": ("HEAD commit's signature cannot be checked: git has no public key for it (or gpg is missing). On a CI "
          "runner import the signers' public keys from the base branch: Action input signing-keys-dir, or "
          "scripts/import-signing-keys.sh (docs/ci-signing.md)."),
    "U": ("HEAD commit is signed by a key that is not trusted (git reports U; only G counts). Give the imported key "
          "ownertrust (gpg --import-ownertrust, 'FINGERPRINT:6:'); scripts/import-signing-keys.sh does it."),
    "B": "HEAD commit has a BAD signature: the commit was altered after signing, or the signature is forged.",
    "X": "HEAD commit's signature has expired.", "Y": "HEAD commit was signed with a key that has expired.",
    "R": "HEAD commit was signed with a revoked key.",
}


def _helper_in_use(root: Path) -> bool:
    """Do recent commits look like `decigraph commit` output (its message, or author differing from committer)?"""
    try:
        log = gitio.run(root, "log", "-n", "300", "--format=%aE\x1f%cE\x1f%s")
    except gitio.GitError:
        return False
    for line in log.splitlines():
        author, _, rest = line.partition("\x1f")
        committer, _, subject = rest.partition("\x1f")
        # The subject alone is not evidence: `commit --as-me` uses it too, and those commits are the author's own
        # and correctly signed. Only a commit made for someone else (author differs from committer) is the trap.
        if author and committer and author.lower() != committer.lower() and "decision event" in subject:
            return True
    return False


_PLACEHOLDER_WORDS = ("replace", "todo", "tbd", "your", "fingerprint", "changeme", "placeholder", "example", "<", ">",
                      "fixme", "insert", "xxxx", "deadbeef", "12345678", "abcdef")


def placeholder_signing_keys(signing_keys: dict) -> list[str]:
    """``person: value`` for each signing_keys entry that is plainly a stand-in (a word, <...>, zeros or one repeated
    character) rather than a key fingerprint, key id or signer e-mail."""
    found = []
    for person, values in sorted(signing_keys.items()):
        for value in values:
            text = str(value).strip().lower()
            if "@" in text:
                bare = text.split("@", 1)[0]
                fake = any(word in bare for word in ("replace", "todo", "your", "changeme", "placeholder", "<", ">"))
            else:
                fake = len(set(text)) <= 2 or any(word in text for word in _PLACEHOLDER_WORDS)
            if fake:
                found.append(f"{person}: {value}")
    return found


def _signing(root: Path, policy) -> tuple[dict, list[str]]:
    """What the signing settings are, what they leave open, and (when signing is required) what git says about HEAD."""
    required = bool(policy.require_signed_commits)
    keyed = set(policy.signing_keys)
    info = {"require_signed_commits": required, "signing_keys": sorted(keyed),
            "trusted_committers": list(policy.trusted_committers), "head_signature": None,
            "placeholder_keys": placeholder_signing_keys(policy.signing_keys)}
    warnings: list[str] = []
    if policy.trusted_committers and not required:
        warnings.append(
            "trusted_committers (" + ", ".join(policy.trusted_committers) + ") is only an e-mail string unless "
            "signing is required: anyone can set git config user.email to it and then carry events of any person. "
            "Turn on require_signed_commits (and signing_keys) so a trusted entry also needs a good signature.")
    if required:
        if not policy.signing_keys:
            warnings.append(
                "require_signed_commits is on but signing_keys is empty: any good signature counts, by whichever "
                "key, so a commit signed with one person's key can still carry another person's events. Map each "
                "person's key fingerprint under signing_keys (see docs/ci-signing.md).")
        else:
            decisive = sorted({*policy.approvers, *policy.lead_approvers} - keyed)
            if decisive:
                warnings.append(
                    "signing_keys lists no key for " + ", ".join(f"{who} (no signing key)" for who in decisive)
                    + ": their commits fail with signer_mismatch.")
            if policy.trusted_committers:
                warnings.append(
                    "trusted_committers skip the signing_keys check (their commits still need a good signature, "
                    "by any trusted key): " + ", ".join(policy.trusted_committers) + ".")
        if policy.signing_keys and _helper_in_use(root):
            warnings.append(
                "The shared-checkout helper (`decigraph commit`) is in use here, but require_signed_commits and "
                "signing_keys are on: it commits as each person and signs with YOUR key, so review judges those "
                "commits signer_mismatch (or commit_unsigned). `decigraph commit` now refuses under this policy "
                "(use --as-me for your own events). Supported routes: each person commits and signs their own events, "
                "or a bot listed under trusted_committers makes and signs the commits.")
        try:
            status = gitio.run(root, "log", "-1", "--format=%G?", "HEAD").strip() or "N"
        except gitio.GitError:
            status = None
        info["head_signature"] = status
        if status == "G":
            info["head_note"] = _HEAD_SIGNATURE_HINTS["G"]
        elif status is not None:
            warnings.append(_HEAD_SIGNATURE_HINTS.get(status, f"git reports signature status {status!r} for HEAD."))
    return info, warnings


def _policy_weakened(root: Path, policy) -> list[str]:
    """How the policy in force is weaker than the committed policy it replaced (empty when it is not).

    An uncommitted edit is compared with HEAD's config.yaml; a committed one with the config.yaml before the newest
    commit that touched it. Only the hard loosenings count (fewer approvals, self-approval on, signing or
    verify_approvals off, ...): an admin-merged weakening is exactly what no pull request check records."""
    from decigraph.service.policy import CONFIG_FILENAME, DecisionPolicy
    relative = f".decisions/{CONFIG_FILENAME}"
    try:
        current = (root / relative).read_text(encoding="utf-8")
    except OSError:
        return []

    def committed(ref: str) -> str | None:
        try:
            return gitio.run(root, "show", f"{ref}:./{relative}")
        except gitio.GitError:
            return None

    head_text = committed("HEAD")
    if head_text is None:
        return []
    if head_text != current:
        before = head_text
    else:
        try:
            last = gitio.run(root, "log", "-1", "--format=%H", "--", relative).strip()
        except gitio.GitError:
            return []
        before = committed(f"{last}^") if last else None
    if before is None:
        return []
    try:
        return DecisionPolicy.parse(before).hard_weakenings(DecisionPolicy.parse(current))
    except Exception:       # an unreadable config is reported elsewhere
        return []


def _signing_lines(signing: dict) -> list[str]:
    if not signing:
        return []
    required = signing["require_signed_commits"]
    lines = [f"require_signed_commits: {str(required).lower()}"
             + ("" if required else "  (commit authorship is advisory; see docs/ci-signing.md)")]
    if required:
        lines.append("signing_keys for: " + (", ".join(signing["signing_keys"]) or "nobody (the signer is not bound to the author)"))
        if signing.get("head_note"):
            lines.append(signing["head_note"])
    return lines


def inspect(root: Path, verify_approvals: bool, policy=None, decisions=None) -> dict:
    owners = codeowners.load(root)
    covered = owners.status == "present" and bool(owners.owners_for(codeowners.DECISIONS_DIR))
    try:
        shallow = gitio.run(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    except gitio.GitError:
        shallow = None
    warnings = _workflow_warnings(Path(root), owners)
    from decigraph import meta_files
    hidden = meta_files.hidden_record_kinds(root)
    if hidden:
        warnings.append(meta_files.hidden_message(hidden))
    signing: dict = {}
    if policy is not None:
        signing, signing_warnings = _signing(Path(root), policy)
        warnings += signing_warnings
        warnings += [f"{code}: {text}" for code, text in policy.diagnostics()] + reachability.policy_problems(policy)
        warnings += _team_warnings(owners, policy)
        warnings += _merge_group_warnings(Path(root), policy)
        warnings += _agent_author_warnings(Path(root), policy)
        warnings += [text for _, text in reachability.decision_problems(policy, list(decisions or []))]
    from decigraph import merge_driver
    driver = merge_driver.installed(Path(root))
    command = merge_driver.command_on_path(Path(root))
    if command is not None and not command["resolves"]:
        warnings.append(
            f"The git merge driver runs '{command['program']}', which is not on PATH here, so git cannot run it and "
            "decision files conflict on parallel branches. Fix: put decigraph on PATH (pipx install decigraph-core, or "
            "activate the virtualenv that has it), or point git at the full path: "
            "git config merge.decigraph.driver '/full/path/to/decigraph merge-driver %O %A %B %P'.")
    return {
        "merge_driver_command": command,
        "merge_driver": "installed" if all(driver.values()) else "missing",
        "codeowners": "present" if covered else "absent",
        "codeowners_source": owners.source,
        "github_dir_owned": owners.status == "present" and bool(owners.owners_for(".github/"))
        and bool(owners.owners_for(".github/workflows/x.yml")),
        "verify_approvals": verify_approvals,
        "approvers_set": None if policy is None else bool(policy.approvers),
        "approvers_without_identity": [] if policy is None or not policy.verify_approvals else sorted(
            {entry.strip().lower() for entry in policy.approvers} - {key.strip().lower() for key in policy.identities}),
        "policy_weaker_than_committed": [] if policy is None else _policy_weakened(Path(root), policy),
        "recommended_fail_on": "tamper",
        "shallow_clone": shallow,
        "signing": signing,
        "version": __version__,
        "editable_install": _editable(),
        "warnings": warnings,
    }


def strict_failures(data: dict) -> list[str]:
    """H55: the machine-checkable rollout items that are missing (empty when the repository is ready).

    ``doctor --strict`` exits non-zero when this is not empty; plain ``doctor`` ignores it.
    """
    missing = []
    if not data.get("verify_approvals"):
        missing.append("verify_approvals is off: approvals are not checked against GitHub reviews "
                       "(set verify_approvals: true and map identities in .decisions/config.yaml)")
    if not (data.get("signing") or {}).get("require_signed_commits"):
        missing.append("require_signed_commits is off: commit authorship is advisory "
                       "(set require_signed_commits: true and signing_keys; see docs/ci-signing.md)")
    if (data.get("signing") or {}).get("placeholder_keys"):
        missing.append("signing_keys holds placeholder values, not key fingerprints (" + "; ".join(data["signing"]["placeholder_keys"])
                       + "): nobody's commits can match them. Put each person's real fingerprint (gpg --list-keys "
                         "--with-colons, lowercase, no spaces) or signer e-mail; see docs/ci-signing.md")
    signing = data.get("signing") or {}
    if signing.get("require_signed_commits") and signing.get("head_signature") not in (None, "G"):
        missing.append(_HEAD_SIGNATURE_HINTS.get(signing["head_signature"],
                                                 f"git reports signature status {signing['head_signature']!r} for HEAD.")
                       + " (require_signed_commits is on, so the commit that carries this configuration must be signed)")
    if data.get("policy_weaker_than_committed"):
        missing.append("the approval rules are weaker than the committed ones they replaced: "
                       + "; ".join(data["policy_weaker_than_committed"])
                       + ". A weakening merged by an administrator leaves no DeciGraph record. Restore the stricter "
                         "rules, or change the file once more in a reviewed commit so this check compares against the new base")
    if data.get("codeowners") != "present":
        missing.append("CODEOWNERS does not cover .decisions/: add '/.decisions/ @your-org/decision-owners' to "
                       ".github/CODEOWNERS and require Code Owner review in branch protection")
    if data.get("approvers_set") is False:
        missing.append("approvers is not set: any e-mail address counts as a person who may approve or accept "
                       "(list the people in approvers: [...] in .decisions/config.yaml; "
                       "decisions accepted before that change keep standing)")
    if data.get("codeowners") == "present" and not data.get("github_dir_owned", True):
        missing.append("CODEOWNERS covers .decisions/ but not .github/: whoever can edit the workflow can switch the "
                       "gate off. Add '/.github/ @your-org/decision-owners' to .github/CODEOWNERS")
    if data.get("approvers_without_identity"):
        missing.append("verify_approvals is on but " + ", ".join(data["approvers_without_identity"])
                       + " has no GitHub login under identities, so their approvals can never be verified "
                         "(add identities: {<e-mail>: <github-login>} in .decisions/config.yaml)")
    if data.get("merge_driver") != "installed":
        missing.append(PER_CLONE_ITEM)
    return missing


# The one rollout item that belongs to a clone, not to the repository: git config is never cloned.
PER_CLONE_ITEM = ("the Git merge driver is not installed in this clone (a per-clone setting, not part of the repository): "
                  "run `decigraph doctor --fix` once in each clone, then check again with `decigraph doctor --strict`")


def per_clone_failures(failures: list[str]) -> list[str]:
    return [item for item in failures if item == PER_CLONE_ITEM]


def to_text(data: dict) -> str:
    lines = [
        f"CODEOWNERS covers .decisions/: {data['codeowners']}"
        + (f" ({data['codeowners_source']})" if data["codeowners_source"] and data["codeowners"] == "present" else ""),
        f"verify_approvals in .decisions/config.yaml: {str(data['verify_approvals']).lower()}"
        + ("" if data["verify_approvals"] else "  (approvals are not checked against GitHub)"),
        *_signing_lines(data.get("signing") or {}),
        "Recommended fail-on for the Action: tamper (errors plus tampering warnings; the Action default)",
        "This clone is shallow: " + {True: "yes (review needs full history; the Action fetches it)",
                             False: "no", None: "unknown"}[data["shallow_clone"]],
        "Git merge driver for parallel branches: " + ("installed" if data["merge_driver"] == "installed"
                                                      else "not installed (run `decigraph doctor --fix`)")
        + (f"; its command '{data['merge_driver_command']['program']}' "
           + ("is on PATH" if data["merge_driver_command"]["resolves"] else "is NOT on PATH (see warnings)")
           if data.get("merge_driver_command") else ""),
        f"DeciGraph version: {data['version']}" + (" (editable install: runs from a source checkout)"
                                                    if data["editable_install"] else " (regular install)"),
    ]
    if data["warnings"]:
        lines += ["", "Warnings:"] + [f"  - {warning}" for warning in data["warnings"]]
    if data["codeowners"] == "absent":
        lines += ["", CODEOWNERS_ADVICE]
    if data.get("strict") is not None:
        failures = data.get("strict_failures") or []
        lines += ["", "Strict check: " + ("ready (all machine-checkable rollout items are in place)" if not failures
                                           else f"NOT ready, {len(failures)} item(s) missing:")]
        lines += [f"  - {item}" for item in failures]
        if failures and set(failures) == set(per_clone_failures(failures)):
            lines.append("Only the per-clone item is missing: the repository itself is ready. Run `decigraph doctor --fix` "
                         "once in each clone (a fresh clone always needs it).")
    return "\n".join(lines)

# Signed commits in CI, rebases, web edits, squash and merge queues

This page is for repositories that set `require_signed_commits: true` (and usually `signing_keys`) in
`.decisions/config.yaml`. Run `decigraph doctor` first: it lists what is missing (no `signing_keys`, approvers
without a key, a `trusted_committers` entry that is only an e-mail string) and what `git` says about the signature of
`HEAD` (`G` good, `U` signed by an untrusted key, `E` cannot be checked, `N` unsigned).

## Why a stock runner fails, and the fix

A GitHub-hosted runner has an empty GnuPG keyring. `git log --format=%G?` then says `E` (no public key), and DeciGraph
reports `commit_unsigned` for a commit that was signed correctly. Importing the public key is not enough either: git
says `U` for a key with unknown trust, and only `G` counts. The key has to be imported **and** given ownertrust.

1. Export each signer's public key and commit it **on the base branch** (for example `.decisions/keys/asha.asc`):
   `gpg --armor --export asha@example.com > .decisions/keys/asha.asc`.
2. List each key's fingerprint under `signing_keys` in `.decisions/config.yaml` (lowercase, no spaces).
3. Give the Action the directory:

```yaml
- uses: <owner>/decigraph@<pinned release or commit SHA>
  with:
    signing-keys-dir: .decisions/keys
```

The input runs `scripts/import-signing-keys.sh origin/<base> .decisions/keys` before the review. The script reads the
keys from the **base ref** with `git show`, never from the checked-out files, so a pull request cannot add the key that
vouches for itself; changes to the key directory are policy changes that a CODEOWNER should review (`/.decisions/` in
CODEOWNERS covers it). For another CI system run the same script yourself, or do the two steps by hand:

```sh
git show origin/main:.decisions/keys/asha.asc | gpg --import
echo "<primary key fingerprint>:6:" | gpg --import-ownertrust
```

This is tested end to end with real GnuPG (`tests/test_z4_signing.py`): a signed commit is `commit_unsigned` on an
empty keyring, still refused after a plain import (`U`), and passes after the script runs. SSH-signed commits need
`gpg.format ssh` and `gpg.ssh.allowedSignersFile` pointing at a file you take from the base branch; that path is not
covered by the script or its tests.

## `signer_mismatch` after a rebase, amend or web edit

With `signing_keys`, the key that signed a commit must be one of its **author's** keys. Common honest causes:

- **The author rebased or amended with a different key, or a maintainer rebased the author's branch.** A rebase re-creates
  each commit and signs it with whoever ran it. Remedy: the author re-signs their own commits:
  `git rebase --exec 'git commit --amend --no-edit -S' origin/main`, then `git push --force-with-lease`. A maintainer's
  rebase cannot be made to pass this way (their key is not the author's); ask the author, or have an owner list the
  maintainer under `trusted_committers` **and** require signing (a trusted entry still needs a good signature).
- **The commit was made or merged in the GitHub web UI.** GitHub signs those commits with its `web-flow` key (key id
  `B5690EEEBB952194`; fetch the public key from `https://github.com/web-flow.gpg` and compare the fingerprint with
  GitHub's documentation yourself). Either redo the change locally and sign it with your own key, or have an owner add
  that key id to the author's `signing_keys` in a policy-only pull request. Trade-off: it then speaks for every commit
  GitHub authored as that person, including API commits made with their token.
- **The author has a second key.** Add it to `signing_keys` on the base branch.

The `signer_mismatch` message in the pull request comment names the signer it saw and repeats these steps.

## A long `GNUPGHOME` breaks gpg-agent

`gpg-agent` talks over a Unix socket inside `GNUPGHOME`, and a socket path is limited to about 100 characters. A CI keyring
under a deep path (a long workspace directory, a nested temp folder) makes the agent fail with "can't connect to the
gpg-agent", after which every commit is reported `commit_unsigned` (`E`) although it was signed correctly. Keep
`GNUPGHOME` short (for example `export GNUPGHOME=$(mktemp -d /tmp/gh.XXXXXX)`, `chmod 700` it) before running
`scripts/import-signing-keys.sh`.

## Outside contributors under `require_signed_commits`

A contributor from a fork whose key is not listed under `signing_keys` cannot add a decision event: the commit fails
`commit_unsigned` or `signer_mismatch`, by design. Routes: a maintainer records the proposal under their own signed
identity from an issue; an owner adds the contributor's key (a policy pull request a CODEOWNER approves, then
`signing-keys-dir` carries the public key); or a signing bot under `trusted_committers` re-records it. Pull requests with
no `.decisions/` change are not affected. See "Pull requests from forks" in the README.

## Squash merges, `merge_group` and noreply authors

- **Squash merge.** One squashed commit has one author, so events written by several people become
  `actor_commit_mismatch`, and GitHub signs the squash commit with `web-flow`. Prefer "Rebase and merge" or "Create a
  merge commit" for branches that carry decision events. If you must squash, map each person under
  `author_aliases`/`signing_keys` and make one commit per person, or have an owner approve a `trusted_committers` bot
  that does the squash and set `require_signed_commits` so the bot's e-mail alone is not enough. Review checks the
  commits of the pull request (before the merge), so the squash commit itself is only checked by a `merge_group` run.
- **Agent and noreply authors.** An agent that commits as `noreply@anthropic.com` (or any address no `author_aliases`/`trusted_committers` entry lists) has every event it carries judged `actor_commit_mismatch`, and a named person's `verify_approvals` approval does not excuse it. Map the address to the person it acts for, in a policy-only pull request a CODEOWNER approves: `author_aliases: {"noreply@anthropic.com": "you@example.com"}`; or list a bot under `trusted_committers` with `require_signed_commits`. `decigraph doctor` warns about such authors in recent history.
- **Noreply authors.** GitHub's "keep my e-mail private" authors commits as `<id>+<login>@users.noreply.github.com`.
  Map it in `.decisions/config.yaml` on the base branch: `author_aliases: {"12345+ben@users.noreply.github.com":
  "ben@example.com"}`. Without that, every event by Ben is `actor_commit_mismatch`.
- **Merge queue (`merge_group`).** A `merge_group` run has no pull request number, so with `verify_approvals: true`
  the review cannot ask GitHub for approvals. The Action runs it with `--merge-group` (the CLI also reads
  `GITHUB_EVENT_NAME=merge_group` in CI): it reports `verification_skipped_merge_group` (info, not an error) and still
  checks hashes, chains, signing, policy and quorum on the queue commit. Approvals were verified by each queued pull
  request's own `pull_request` run, so keep that run the check that branch protection requires; if the queue is the
  only run, approvals are never verified (`doctor` warns). Alternatively run only `decigraph verify` in the queue:

```yaml
on: [pull_request, merge_group]
jobs:
  decisions:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@<pinned>
        with: {fetch-depth: 0}
      - if: github.event_name == 'pull_request'
        uses: <owner>/decigraph@<pinned>
        with: {signing-keys-dir: .decisions/keys}
      - if: github.event_name == 'merge_group'
        run: pip install <decigraph package> && decigraph verify   # hashes, chains, policy; no approvals
```

`decigraph doctor` warns when other workflows use `merge_group` and the DeciGraph workflow does not. When the DeciGraph job is a required check and a merge queue is on, the workflow must trigger on `merge_group`, or queue entries wait for a check that never reports.

## What this does not give you

`trusted_committers` is an e-mail match. Without `require_signed_commits` anyone who can set `git config user.email`
can pose as a trusted committer, which is why `doctor` warns about it. Signed commits prove a key signed the commit;
`signing_keys` (reviewed on the base branch) says whose key it is. Neither stops a person who holds a valid key from
committing events for themselves that they should not have written; that is what approvals and CODEOWNERS are for.

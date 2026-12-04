# DeciGraph

Git for decisions. DeciGraph records engineering decisions next to the code they govern: what was decided, why, which options were rejected, who was involved, and which files and lines it drives. People and AI coding agents share one record, and the record is plain files in your repository.

| You want to | Use |
|---|---|
| Ask "why is this line like this?" | `decigraph why src/app.py:42`, or hover the line in VS Code |
| Stop your coding agent re-deciding settled questions | The Claude Code plugin (or the MCP server with any agent) |
| Know who proposed, approved and confirmed a decision | `decigraph show`, `decigraph who` |
| Catch two decisions that contradict each other before merge | The GitHub Action |
| See how decisions depend on each other | `decigraph graph`, or the graph panel in VS Code |

## Install

Python 3.11 or newer and Git are required. The package is not on PyPI yet, so install from this repository:

```bash
uv tool install "decigraph-core[mcp] @ git+https://github.com/Hemlata009/decigraph-starter"
# or: pipx install "decigraph-core[mcp] @ git+https://github.com/Hemlata009/decigraph-starter"
```

This gives you the `decigraph` command and the `decigraph-mcp` server.

## Five-minute tour

```bash
cd your-repo
decigraph init

decigraph propose --title "Use PostgreSQL for orders" \
  --summary "Orders live in PostgreSQL." \
  --rationale "We need transactions across servers." \
  --alternative "MongoDB::Payments need multi-row transactions" \
  --path src/orders

decigraph accept dec_3fa9c1d2          # any unique prefix of the ID works
git add .decisions && git commit -m "Record the orders store decision"
```

Carry out the decision and name it in the commit:

```bash
git commit -m "Move orders to PostgreSQL" -m "Decision: dec_3fa9c1d2"
decigraph why src/orders/db.py:12
```

```text
src/orders/db.py:12
  Last changed by 4c1d2e9a (Asha Rao, 2026-11-20 10:02): Move orders to PostgreSQL
  Decisions behind this line:
    dec_3fa9c1d2  accepted    Use PostgreSQL for orders
  Decisions covering this file:
    dec_3fa9c1d2  accepted    Use PostgreSQL for orders  [src/orders]
```

To try it on ready-made data, build the demo repositories: `python demo/build_demo.py` (see [Demo repositories](#demo-repositories)).

## Concepts

| Concept | Meaning |
|---|---|
| Decision | One Markdown file in `.decisions/decisions/`: title, summary, context, rationale, rejected alternatives, consequences, scope |
| Scope | The files, folders or globs a decision governs (`src/orders`, `**/migrations`), plus components and tags |
| Status | `proposed` → `accepted` or `rejected`; an accepted decision can later be `superseded` or `deprecated` |
| Link | `depends_on`, `supersedes` (both must stay free of loops), `conflicts_with`, `related_to`; one JSON file each |
| Journal | One file per action in `.decisions/journal/`: who did what, when. Hash-chained and checked by the pull-request review, so edits and deletions are detected (not prevented) |
| Person | Identified by `git config user.email` |
| Agent | An AI coding agent; always recorded as acting on behalf of the Git user |

### Who may do what

| Action | Person | Agent |
|---|---|---|
| `propose`, `amend` a proposal, `comment`, `link`, `unlink`, `implement` | yes | yes |
| `unlink` a `conflicts_with` link when either decision is accepted | yes | no |
| `amend` the scope or review date of an accepted decision | yes | no |
| `accept`, `supersede` | yes | only if `allow_agent_accept` is on and one approval is enough |
| `approve`, `reject`, `deprecate`, `confirm` | yes | no |

When `approvers` is set, an agent may accept only while acting for one of them. A decision accepted by an agent is marked as such and reported until a person runs `decigraph confirm`. A command run inside an agent's shell (Claude Code, Cursor) acts as that agent, so an agent cannot approve its own work through the command line. On one machine this boundary is advisory. The pull-request check detects what it can see, and it blocks a merge only with the controls in [Making it a real gate](#making-it-a-real-gate).

### Security model: who is "the agent"?

Identity is worked out on the machine running the command, from things the caller controls, so it is **advisory** unless approvals are verified against GitHub (for example by a required review on the pull request). DeciGraph does not enforce more than this:

- By default the actor is the Git user (`git config user.email`), a person.
- If an agent's shell is detected, the actor is that agent acting for the Git user. Detection reads these environment variables: `DECIGRAPH_AGENT` (any value is used as the agent id), `CLAUDECODE` (agent id `claude-code`), `CURSOR_AGENT` (`cursor`). Other agent runtimes that set `AI_AGENT` or similar markers are not detected unless they also set `DECIGRAPH_AGENT`.
- `DECIGRAPH_ACTOR=human:<id>` or `agent:<id>` overrides detection (meant for CI and scripts). Nothing checks it: anyone who can set environment variables, unset the markers above, or change `git config user.email` can act as a person or as a different agent.
- The principal of an actor is the person it counts as: a human is itself, an agent is the Git user it acts for. With `allow_self_approval: false`, a proposal cannot be accepted or approved by anyone with the same principal as its proposer, so `agent-a` proposing and `agent-b` (same Git user) accepting is refused, as is that Git user approving it. This only holds while the Git user is who they say they are.
- Agents cannot remove a `conflicts_with` link on an accepted decision, and the pull-request review reports a removed conflict link between two accepted decisions as a warning (`conflict_link_removed`).

A person editing the files by hand or committing from another machine bypasses all of this; the pull-request check reports what it can see, and branch protection with required reviews is what actually gates a merge. The full threat model is in [docs/security-model.md](docs/security-model.md).

The text of an accepted decision cannot be edited. To change what was decided, supersede it; the old decision stays in history. Editing a proposal drops approvals already given, because people signed the earlier text.

### Team rules: `.decisions/config.yaml`

```yaml
allow_agent_accept: true    # may an agent accept on its own (flagged until confirmed)?
required_approvals: 2       # people who must approve before a proposal is accepted
approvers: []               # Git e-mails allowed to decide; empty means everyone
allow_self_approval: true   # may people approve their own proposals?
verify_approvals: false     # count an approval only when the platform confirms it
```

`decigraph init` writes `allow_agent_accept: false` for **new** repositories (use `init --allow-agent-accept` to opt in). Repositories that already have a `config.yaml` keep their settings; `init` never rewrites it.

`decigraph review` judges a change by the rules on the **base** branch (the merge-base), not the rules in the pull request. A pull request that weakens them (fewer `required_approvals`, wider or emptied `approvers`, `allow_self_approval` or `allow_agent_accept` turned on, `verify_approvals` turned off) fails with `policy_weakened`. Tightening (more approvals, `verify_approvals` on, `require_signed_commits` on, fewer approvers) is `policy_strengthened`, info only. Widening who may decide (adding an approver or a `path_approvers` entry, or adding `identities`, `author_aliases` or `trusted_committers`) is the **onboarding path**: it fails (`policy_weakened` for approvers, `policy_changed` warning for identities) until a CODEOWNER of `.decisions/config.yaml` has approved the pull request on GitHub (run the check with `--github-repo`, `--pr` and a token, as the Action does); then it is `policy_change_approved`, info. A recipe that works: (1) in one pull request turn `verify_approvals: true` on and add `/.decisions/ @owner` to CODEOWNERS (tightening, passes); (2) after it merges, add the new person in a policy-only pull request that an owner approves. Owner approval never excuses a hard loosening (fewer approvals, `verify_approvals` off, ...). Other changes to the file are a `policy_changed` warning.

**Who wrote an event.** `review` ties each new journal event to the commit that added it and trusts only the commit **author**; the committer e-mail is ignored because anyone can set it. Map extra author e-mails (GitHub noreply addresses, second addresses) with `author_aliases: {12345+ben@users.noreply.github.com: ben@example.com}`, rewrite old addresses with `.mailmap`, name co-authors with `Co-authored-by:` trailers, and list bots whose commits may carry anyone's events under `trusted_committers`. A squash of several people's events gives one finding per commit (info when every person is mapped). `require_signed_commits: true` makes every commit that adds an event need a good signature (`commit_unsigned`, error; only trusted-key signatures count). An event dated outside its commit's author and committer dates (plus a day) is `event_timestamp_skew`. All of these come from the base branch's config.

**After merging two branches that changed one decision**, the journal chain is forked (`chain_forked`, info). If the merge kept the side whose event is not the newest, `verify` and `review` both report `hash_mismatch`; run `decigraph repair` (`--dry-run` first), which records a journaled `relink` event. It only works when the file is byte-identical to one of the branches' versions, and choosing between an accept and a reject needs a person on the approvers list. A hand edit is refused. Deciding actions that the base rules would not have allowed are reported as `policy_violation`. A repository with no config on the base is treated as new: the head's config is the base.

## Commands

| Command | Does |
|---|---|
| `init` | Start recording decisions in this repository |
| `propose`, `amend` | Create or edit a proposal |
| `accept`, `approve`, `reject`, `confirm`, `deprecate` | Decide (people only, except `accept` where allowed). `confirm --all` confirms every waiting agent decision |
| `supersede OLD --with NEW` | Replace an accepted decision |
| `link A depends_on B`, `unlink` | Relate decisions |
| `comment`, `implement` | Add a remark; attach commits and pull requests |
| `list`, `search`, `show` | Find and read decisions |
| `log`, `who` | History of actions; everyone involved in a decision |
| `why PATH[:LINE]` | Decisions behind a file or a line |
| `status` | What needs your attention |
| `validate` | Check the graph: loops, dangling links, overdue reviews, missing paths |
| `review --base main` | What the pull-request check would report |
| `graph` | Open the decision graph in a browser |
| `export madr\|json\|html` | Export as MADR files, JSON or a standalone HTML page |
| `mcp` | Run the MCP server |

Every command takes `--json` for scripts and `--root` to point at another repository.

## Claude Code plugin

```text
/plugin install decigraph --marketplace Hemlata009/decigraph-starter
```

The plugin needs [uv](https://docs.astral.sh/uv/) on your PATH; it runs the server and hooks from the plugin's own copy of this package.

| Part | What it does |
|---|---|
| MCP server | Tools to look up, propose, link and supersede decisions. There is no tool to approve, reject or confirm |
| `decisions` skill | Tells the agent when to look decisions up and when to record one |
| `decide` skill | `/decigraph:decide` records the decision just made in the conversation |
| Session-start hook | Lists the accepted decisions at the start of each session |
| Pre-edit hook | Before the agent edits a file, shows it the accepted decisions that govern that file (once per file per session) |

Other agents can use the MCP server directly: run `decigraph-mcp` (stdio) from the repository folder.

| Tool | Purpose |
|---|---|
| `decisions_for_path` | What governs a file or one line |
| `search_decisions`, `get_decision`, `decision_overview` | Find and read |
| `propose_decision`, `amend_decision`, `supersede_decision` | Record |
| `accept_decision` | Accept as an agent, where the project allows it |
| `link_decisions`, `unlink_decisions`, `comment_on_decision`, `record_implementation` | Relate and annotate |
| `review_changes` | Preview the pull-request check |

## VS Code extension

Build and install it from `vscode/`:

```bash
cd vscode && npm ci && npm run package
code --install-extension decigraph.vsix
```

| Feature | Where |
|---|---|
| The decision behind the current line | End of the line, like inline blame |
| Decision, author and date on hover | Lines marked with a coloured edge |
| "N decisions govern this file" | Top of each file |
| Decisions grouped by what needs you first, with Accept, Reject and Confirm | Decisions view in the activity bar |
| Decision graph with people and history | **DeciGraph: Show Decision Graph** |

The extension calls the `decigraph` command line. If it is not on your PATH, set **DeciGraph: Command** in Settings.

## GitHub Action

```yaml
# .github/workflows/decisions.yml
name: Decision review
on: pull_request
permissions:
  contents: read
  pull-requests: write   # post the comment; pull-requests: read is enough for verify_approvals alone
concurrency:
  group: decision-review-${{ github.ref }}
  cancel-in-progress: true
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      # Pin to an exact release (or, better, a full commit SHA) so a moved tag cannot change your gate.
      - uses: actions/checkout@v4.2.2
      - uses: Hemlata009/decigraph-starter@v1.0.0
        # with:
        #   fail-on: tamper   # the default; see "Making it a real gate"
```

On each pull request it reviews the merged result and posts one comment, updated in place. The job needs `pull-requests: write` to post the comment; if you turn on `verify_approvals`, the token also needs `pull-requests: read` to read reviews (`write` already includes it).

| It reports | Fails the check (tiers that fail) |
|---|---|
| A new conflict between two accepted decisions (`accepted_decisions_conflict`) | `conflicts`, `warnings`, `tamper` |
| A new graph error: a dependency loop, a dangling link, a record with merge-conflict markers | `errors`, `conflicts`, `warnings`, `tamper` |
| Tampering errors: `hash_mismatch`, `chain_broken`, `journal_modified`, `journal_deleted`, `unjournaled_change` on an accepted decision, `decision_removed`, `policy_weakened`, `approval_unverified`, `actor_commit_mismatch`, `commit_unsigned` | `errors`, `conflicts`, `warnings`, `tamper` |
| Tampering warnings: `conflict_link_removed`, `policy_changed`, `legacy_event_added`, `actor_unchecked`, `event_timestamp_skew` | `warnings`, `tamper` |
| A decision accepted by an agent and not confirmed (`unconfirmed_agent_decision`), a candidate conflict (`candidate_conflict`) | `warnings` |
| Informational: `chain_forked` (two branches changed one decision; `decigraph repair` re-links it), `policy_strengthened`, `policy_change_approved` | none |
| Which accepted decisions govern the files the pull request changes | none |
| Problems that already exist on the base branch | none |

Two branches can each be valid and still form a loop once merged; the check runs on the merge result, so it catches that. Inputs: `base`, `fail-on`, `comment`, `python-version`, `github-token`.

`fail-on` values: `never`, `errors`, `conflicts`, `warnings`, and `tamper` (every error, every new conflict, and the tampering warnings listed above, but not ordinary agent-unconfirmed warnings). The **Action defaults to `tamper`**; the **CLI (`decigraph review`) keeps `conflicts`** so existing scripts do not start failing after an upgrade. The tier is defined by one explicit list of finding codes in `src/decigraph/review.py`.

### Making it a real gate

The check is a gate only for what it verifies, and only when the platform enforces it. It verifies: content hashes of every decision and journal event, the journal's hash chain, that the journal is append-only against the base branch, that accepted decisions change only through journaled actions, the policy on the **base** branch (a pull request cannot loosen its own rules), and, with `verify_approvals: true`, that each person's approval maps to a GitHub account that really approved the pull request.

It does **not** stop: a repository admin who disables or bypasses branch protection, a determined author with admin rights (they can edit the policy, the workflow and the protection rules), or edits that never reach a pull request (local-only edits on a clone are simply not checked until pushed). Detecting is not preventing; the merge is blocked only by the settings below.

1. **CODEOWNERS for `.decisions/` and for `.github/`.** Add both lines to `.github/CODEOWNERS`:
   `/.decisions/ @your-org/decision-owners` and `/.github/ @your-org/decision-owners` (the second covers the workflow file itself).
   A pull request runs the workflow from its own branch, so anyone who can change `.github/workflows/decisions.yml` in a pull request can switch the gate off for that pull request; only a Code Owner review of `.github/` stops that.
2. **Branch protection** on the default branch: require pull requests, require review from Code Owners (this is what makes the `.github/` line bite), require the DeciGraph check to pass, and include administrators.
3. **Signed commits** recommended (require signed commits in branch protection), so authorship of a record is harder to forge.
4. **`verify_approvals: true`** in `.decisions/config.yaml`, with an `identities` map from Git e-mail to GitHub login. Because the policy is read from the base branch, turning it on takes effect after that change merges.
5. **`fail-on: tamper`** (the Action default). Do not set `never` on a protected branch.

`decigraph doctor` reports which of these are in place and warns when CODEOWNERS does not cover `.github/`, when the workflow has no `timeout-minutes` or `concurrency`, or when actions are not pinned (informational; it always exits 0).

**The Action never passes silently.** It runs `decigraph review` whenever the base branch has `.decisions/`; a pull request that deletes the folder fails with `decisions_removed`. With `verify_approvals: true`, a review that is not given the pull request and token fails with `verification_skipped` (run it on `pull_request`, as the sample does).

**Per-path ownership.** `path_approvers` limits who may accept, approve, reject, deprecate, supersede or confirm a decision whose scope touches a path, and who may re-scope an accepted one. `review` replays every such event in the pull request against the **base** `path_approvers`. Scope paths are normalised (`a//b`, `./`) and globs count if they can reach a governed path. A decision scoped only by component is mapped through `component_paths` (component to paths); one that cannot be placed (tags only, an unmapped component) needs a `lead_approvers` person, or, when none is configured, someone listed for every rule:

```yaml
path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com]
component_paths:
  billing: [services/billing]
lead_approvers: [lead@example.com]
```

With `verify_approvals`, a person listed in `path_approvers` for a decision's paths who approved the pull request on GitHub (via `identities`) counts as verified for that decision; the whole-folder CODEOWNERS check for `.decisions/` then does not apply to it.

**Teams in CODEOWNERS.** An `@org/team` owner of `.decisions/` is resolved through the GitHub teams API, which needs a token that can read the organisation's teams (the default `GITHUB_TOKEN` cannot; pass a fine-grained token or app token as `github-token`). If the team cannot be read, the check fails closed with `team_unresolved`. The simple recipe that needs no extra token is to list people in CODEOWNERS instead of a team, or to use `path_approvers` with `identities`.

**Empty `approvers`.** With `approvers: []` and `required_approvals` above 1, anyone can approve, so one person with two e-mail addresses meets the quorum. `decigraph validate`, `doctor` and `review` warn (`approvers_empty`); list the approvers.

**Cross-clone caveat.** The write lock (`.decisions/.lock`) is a local file, so it serialises writers on one machine only. Two clones are not coordinated while they work. Merges are still safe: every record is its own file with a unique ID, so independent actions do not touch the same file, and the review checks the merged result.

### Versioning and the `v1` tag

The Action installs DeciGraph from its own checkout (`$GITHUB_ACTION_PATH`), so the ref you pin is the code that runs; nothing is installed from `main` or from a package index. `@v1` is a moving tag: it always points at the newest `1.x.y` release, so you get fixes without editing your workflow. To pin exactly, use an immutable release tag such as `@v1.0.0` or a full commit SHA.

Maintainers move `v1` only when releasing a compatible `1.x.y`: tag the release commit (`v1.0.0`, `v1.1.0`, ...), then repoint `v1` at it (`git tag -f v1 <release-commit>` and `git push --force origin v1`). The version number comes from `pyproject.toml` alone, and `decigraph --version` reports it. A breaking change gets a new major tag (`v2`); `v1` stays where it is.

## Tracing a line to a decision

| Source | How it is recorded |
|---|---|
| Commit trailer | `Decision: dec_3fa9c1d2` in the commit message (several lines allowed) |
| Listed commit | `decigraph implement dec_3fa9c1d2 --commit <hash>`, for commits that already exist |
| Scope | The decision's paths cover the file (file level, not line level) |

Line-level results come from `git blame`, so they follow the committed file. If your team squash-merges, keep the trailers in the squashed message.

## Files

```text
.decisions/
├── config.yaml               team rules
├── decisions/dec_<id>.md     one decision each (YAML front matter is the data)
├── graph/edges/edge_<id>.json one link each
├── graph/index/              generated cache, ignored by Git
└── journal/<time>_<id>.json  one file per action
```

Commit everything except `graph/index/`. One file per record means two branches rarely touch the same file.

## Python API

```python
from pathlib import Path
from decigraph import Decision, DecisionService, Scope
from decigraph.service import Actor

service = DecisionService(Path.cwd())
asha = Actor.human("asha@example.com", name="Asha Rao")
saved = service.propose(Decision(title="Use PostgreSQL", summary="Primary store.",
                                 scope=Scope(paths=["src/db"])), actor=asha).decisions[0]
service.accept(saved.id, actor=asha)
print([item.decision.title for item in service.applicable("src/db/orders.py")])
```

Every write is checked against the graph rules first, writes all of its files or none, and adds a journal entry. Errors subclass `ServiceError`.

## Demo repositories

```bash
python demo/build_demo.py ~/decigraph-demos
```

| Repository | Shows |
|---|---|
| `shop-api` | Three people and an agent, a superseded decision, an agent decision awaiting confirmation, an overdue review, and a branch (`feature/carts-in-redis`) whose decision conflicts with one on `main` |
| `notes-web` | A stricter team: two approvals, no self-approval, agents may only propose |

## Development

| Check | Command |
|---|---|
| Python tests | `pip install -e ".[dev]" && pytest` |
| Graph viewer (Playwright) | `cd e2e && npm ci && npx playwright test` |
| VS Code extension | `cd vscode && npm ci && npm test` |

This repository records its own decisions in `.decisions/`; run `decigraph graph` to browse them. Earlier decisions are in [docs/decisions.md](docs/decisions.md).

## Limits

| Limit | Detail |
|---|---|
| Contradictions are not detected automatically | Someone (a person or the agent) links two decisions with `conflicts_with`. Overlapping scope is reported only as a hint |
| Search is keyword-based | Ranked word-prefix matching; no semantic search |
| Person/agent separation is advisory on one machine | An agent that strips its environment markers could act as the Git user; review the journal in pull requests |
| Power loss during a write | A multi-file write is rolled back on error, but a power cut mid-write can leave a partial state; `decigraph validate` reports most such states |
| Schema 1.0 records | Not readable; versions 1.1 to 1.3 are upgraded to 1.4 when next written, or all at once by `decigraph migrate` |

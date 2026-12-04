# Changelog

All notable changes to DeciGraph are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). What counts as a breaking
change is defined in [docs/semver-policy.md](docs/semver-policy.md).

## [Unreleased]

## [1.0.0] - 2026-11-22

First stable release.

### Added
- Decision files with schema versions 1.1 to 1.3 (1.3 is written; older files are upgraded in memory),
  including the `approval` field.
- Decision Service Layer: checked proposals, accept, reject, deprecate, confirm, link, unlink and an
  atomic supersede, all-or-nothing file writes, and an append-only journal (journal schema 1.0).
- Approval policy: required approvals per decision, agents may only propose when configured, and only
  humans may reject or deprecate.
- Discussion notes, comments, implementation records, people and identity (`whoami`, `--as-agent`).
- Tracing from code to decisions (`why PATH[:LINE]`), validation (`validate`, `status`), and export.
- Review of decision changes between two commits (`review`) with Markdown, GitHub and JSON output.
- Command line interface (`decigraph`) with `--json` output and the exit codes 0 (success),
  1 (failure) and 2 (usage error).
- MCP server (`decigraph-mcp`) with the tools `decisions_for_path`, `search_decisions`, `get_decision`,
  `decision_overview`, `review_changes`, `propose_decision`, `accept_decision`, `supersede_decision`,
  `amend_decision`, `link_decisions`, `unlink_decisions`, `record_implementation` and
  `comment_on_decision`.
- Graph viewer, demo repositories and the Claude Code plugin (hooks and skills).
- VS Code extension.
- GitHub Action (`action.yml`) with the inputs `base`, `fail-on`, `comment`, `python-version` and
  `github-token`, the output `result`, and an in-place pull request comment.
- Continuous integration, README and this project's own recorded decisions.

### Fixed
- Safer rollback, index failure handling and clock skew in the service layer.
- Defects found by an independent review of the first build.

[Unreleased]: https://github.com/decigraph/decigraph/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/decigraph/decigraph/releases/tag/v1.0.0

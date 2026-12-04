# Versioning and compatibility policy

DeciGraph follows [Semantic Versioning 2.0.0](https://semver.org/). Given `MAJOR.MINOR.PATCH`:

- **PATCH**: bug fixes only; no change to anything listed below.
- **MINOR**: backwards-compatible additions and deprecations.
- **MAJOR**: anything listed as breaking below.

Every release has a section in [CHANGELOG.md](../CHANGELOG.md); `decigraph.release_check.check_release`
verifies that the section exists and that the version increases.

## What counts as breaking

### CLI flags and exit codes
Breaking: removing or renaming a command, alias or flag; changing a flag's meaning, type or default
in a way that changes results; changing an exit code (0 success, 1 failure, 2 usage error) or the
condition that produces it; removing or renaming a key in `--json` output.
Not breaking: new commands, new optional flags, new keys in `--json` output, wording of
human-readable text.

### Decision file schema versions
Files carry a `schema_version`. Breaking: dropping a version from the readable set; making an
optional field required; changing the meaning of a field; a new schema version that the previous
release of the same major cannot be expected to cope with, unless it is introduced in a MAJOR
release. Within a major, new schema versions may only add optional fields, and every schema version
read before is still read (older files are upgraded in memory). A new optional field always comes with a
new schema version (for example 1.4 added no field but versioned the `proposed_for` field introduced in 1.3), because
older tools reject unknown keys; they then refuse the newer version with an upgrade message instead.

### Journal schema versions
The journal is append-only. Breaking: changing the journal schema version, or the meaning or order of
existing entries, so that existing journals can no longer be read. A MINOR release may add optional
entry fields only; a change that needs a new journal schema version is a MAJOR change unless the old
version stays readable.

### GitHub Action inputs and outputs
Breaking: removing or renaming an input or output, changing an input's default so results change,
changing the values of `result` (`passed`, `failed`). Not breaking: new optional inputs and outputs.

### MCP tool names
Breaking: removing or renaming a tool, removing or renaming a parameter, making an optional parameter
required, removing or renaming a key in a tool's result. Not breaking: new tools, new optional
parameters, new result keys, changes to tool description text.

## Deprecation window
A deprecated feature keeps working, and is listed in the changelog under **Deprecated**, for at least
**two MINOR releases and 90 days**, whichever is longer, before a MAJOR release may remove it. The CLI
prints a warning to stderr (never stdout, never changing the exit code). Security fixes may shorten the
window; such cases are called out in the changelog.

## The `v1` tag and `vX.Y.Z` tags
- `vX.Y.Z` tags are immutable and mark one release each.
- `v1` is a moving tag that always points at the newest `v1.Y.Z` release. It never moves to another
  major, and never to a pre-release.
- Use `uses: ...@v1` to receive compatible updates automatically; pin `@v1.Y.Z` (or a commit SHA)
  for reproducible runs. The same applies to `v2` and later after a major release.

## Upgrading across versions
- Within a major, upgrade directly to any later MINOR or PATCH; no intermediate steps are needed.
- Across a major, first upgrade to the last release of the previous major, resolve every deprecation
  warning, then move to the new major. Release notes for a major describe any migration.
- Decision files and journals written by any release of the previous major stay readable by the next
  major's first release.
- Support: only the latest MINOR of the current major receives fixes; the last MINOR of the previous
  major receives security fixes for 6 months after a new major is released.
- Downgrading is not supported once a file has been rewritten at a newer schema version.

from pathlib import Path

import pytest

from decigraph.release_check import check_release

GOOD = """# Changelog

## [Unreleased]

## [1.1.0] - 2026-12-01
### Added
- Thing.

## [1.0.0] - 2026-11-22
### Added
- First release.
"""


def test_passes_for_current_version_with_section():
    assert check_release(GOOD, "1.1.0") == []


def test_first_release_has_no_previous_entry():
    assert check_release(GOOD, "1.0.0") == []


def test_missing_section():
    problems = check_release(GOOD, "1.2.0")
    assert any("no section" in p and "1.2.0" in p for p in problems)


def test_invalid_semver():
    for bad in ("1.0", "v1.0.0", "1.0.0.0", "01.0.0", "latest", ""):
        problems = check_release(GOOD, bad)
        assert any("not valid semantic version" in p for p in problems), bad


def test_prerelease_and_build_are_valid():
    text = GOOD.replace("## [Unreleased]", "## [Unreleased]\n\n## [1.2.0-rc.1] - 2026-12-02")
    assert check_release(text, "1.2.0-rc.1") == []
    assert check_release(text.replace("1.2.0-rc.1", "1.2.0+build.5"), "1.2.0+build.5") == []


def test_prerelease_is_lower_than_release():
    text = "## [1.0.0-rc.1] - 2026-01-01\n\n## [1.0.0] - 2026-02-01\n"
    # 1.0.0 > 1.0.0-rc.1 would be fine; the reverse order is not.
    assert check_release("## [1.0.0] - 2026-02-01\n\n## [1.0.0-rc.1] - 2026-01-01\n", "1.0.0") == []
    assert any("not greater" in p for p in check_release(text, "1.0.0-rc.1"))


def test_not_greater_than_previous():
    text = "## [Unreleased]\n\n## [1.0.0] - 2026-12-01\n\n## [1.1.0] - 2026-11-01\n"
    assert any("not greater" in p for p in check_release(text, "1.0.0"))


def test_equal_to_previous():
    text = "## [1.0.0] - 2026-12-01\n\n## [1.0.0] - 2026-11-01\n"
    assert any("not greater" in p for p in check_release(text, "1.0.0"))


def test_numeric_comparison_not_lexical():
    text = "## [1.10.0] - 2026-12-01\n\n## [1.9.0] - 2026-11-01\n"
    assert check_release(text, "1.10.0") == []


def test_empty_changelog():
    assert check_release("", "1.0.0")


def test_repo_changelog_passes_for_current_version():
    import tomllib

    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    text = (root / "CHANGELOG.md").read_text()
    assert check_release(text, version) == []
    assert "## [Unreleased]" in text
    assert (root / "docs" / "semver-policy.md").is_file()

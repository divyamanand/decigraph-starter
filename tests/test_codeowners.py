from decigraph import codeowners
from decigraph.codeowners import CodeOwners, load, parse


def owners(text, path):
    return parse(text).owners_for(path)


def test_last_matching_pattern_wins():
    text = "* @everyone\n*.py @py\nsrc/a.py @alice\n"
    assert owners(text, "src/a.py") == ["@alice"]
    assert owners(text, "src/b.py") == ["@py"]
    assert owners(text, "README.md") == ["@everyone"]


def test_comments_blank_lines_and_inline_comments():
    text = "# header\n\n*.md @docs  # trailing comment\n   # indented comment\n"
    assert owners(text, "a.md") == ["@docs"]
    assert owners(text, "a.py") == []


def test_multiple_owners_users_teams_emails():
    text = "* @alice @org/team dev@example.com\n"
    assert owners(text, "x") == ["@alice", "@org/team", "dev@example.com"]


def test_no_match_returns_empty():
    assert owners("src/ @a\n", "docs/x.md") == []


def test_leading_slash_is_anchored():
    text = "/build.gradle @root\n"
    assert owners(text, "build.gradle") == ["@root"]
    assert owners(text, "sub/build.gradle") == []


def test_unanchored_name_matches_at_any_depth():
    assert owners("build.gradle @x\n", "a/b/build.gradle") == ["@x"]


def test_slash_in_middle_is_anchored():
    text = "docs/api.md @x\n"
    assert owners(text, "docs/api.md") == ["@x"]
    assert owners(text, "other/docs/api.md") == []


def test_trailing_slash_is_directory_at_any_depth():
    text = "docs/ @d\nlogs/ @l\n"
    assert owners(text, "docs/a/b.md") == ["@d"]
    assert owners(text, "x/logs/a.txt") == ["@l"]
    assert owners(text, "docs") == []          # a file named docs is not the dir
    assert owners(text, "mydocs/a.md") == []


def test_anchored_directory():
    text = "/docs/ @d\n"
    assert owners(text, "docs/a.md") == ["@d"]
    assert owners(text, "x/docs/a.md") == []


def test_directory_without_slash_covers_contents():
    assert owners("/src @s\n", "src/deep/a.py") == ["@s"]


def test_star_stays_in_segment():
    text = "docs/*.md @d\n"
    assert owners(text, "docs/a.md") == ["@d"]
    assert owners(text, "docs/sub/a.md") == []


def test_star_extension_any_depth():
    assert owners("*.js @j\n", "a/b/c.js") == ["@j"]


def test_double_star_variants():
    text = "**/logs @l\n/src/**/gen.py @g\n/out/** @o\n"
    assert owners(text, "logs/a") == ["@l"]
    assert owners(text, "a/b/logs/a") == ["@l"]
    assert owners(text, "src/gen.py") == ["@g"]
    assert owners(text, "src/a/b/gen.py") == ["@g"]
    assert owners(text, "out/a/b") == ["@o"]


def test_question_mark():
    text = "/a?.txt @q\n"
    assert owners(text, "ab.txt") == ["@q"]
    assert owners(text, "a/.txt") == []
    assert owners(text, "abc.txt") == []


def test_pattern_without_owners_resets_ownership():
    text = "* @everyone\n/vendor/\n"
    assert owners(text, "vendor/x.go") == []
    assert owners(text, "main.go") == ["@everyone"]
    assert owners("/vendor/ \n* @e\n", "vendor/x") == ["@e"]


def test_crlf_file():
    text = "# c\r\n* @a\r\n/docs/ @b @org/t\r\n"
    assert owners(text, "docs/x") == ["@b", "@org/t"]
    assert owners(text, "x") == ["@a"]


def test_path_normalisation():
    text = "/src/ @s\n"
    assert owners(text, "./src/a.py") == ["@s"]
    assert owners(text, "/src/a.py") == ["@s"]
    assert owners(text, "src\\a.py") == ["@s"]


def test_missing_file_is_absent(tmp_path):
    co = load(tmp_path)
    assert co.status == "absent"
    assert co.source is None
    assert co.owners_for("anything") == []
    assert decisions_owners_of(tmp_path) == []


def decisions_owners_of(root):
    return codeowners.decisions_owners(root)


def test_location_precedence(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / ".github").mkdir()
    (tmp_path / "docs" / "CODEOWNERS").write_text("* @docs\n")
    assert load(tmp_path).source == "docs/CODEOWNERS"
    (tmp_path / "CODEOWNERS").write_text("* @root\n")
    assert load(tmp_path).owners_for("x") == ["@root"]
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @gh\n")
    co = load(tmp_path)
    assert co.status == "present"
    assert co.source == ".github/CODEOWNERS"
    assert co.owners_for("x") == ["@gh"]


def test_decisions_owners(tmp_path):
    (tmp_path / "CODEOWNERS").write_text("* @all\n/.decisions/ @arch @org/leads\n")
    assert codeowners.decisions_owners(tmp_path) == ["@arch", "@org/leads"]


def test_decisions_owners_falls_back_to_wildcard(tmp_path):
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @all\n")
    assert codeowners.decisions_owners(tmp_path) == ["@all"]


def test_returns_fresh_list():
    co = parse("* @a\n")
    co.owners_for("x").append("@evil")
    assert co.owners_for("x") == ["@a"]


def test_is_codeowners_type():
    assert isinstance(parse(""), CodeOwners)
    assert parse("").status == "present"

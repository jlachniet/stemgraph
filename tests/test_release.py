import pytest

from release import ReleaseError, add_section, notes, section, set_version

CHANGELOG = """# Changelog

## 0.2.0 - 2026-02-01

- Faster builds.
- Fixed a crash.

## 0.1.0 - 2026-01-01

- Initial release.
"""


def test_set_version_changes_only_the_version():
    source = 'APP_NAME = "stemgraph"\nVERSION = "0.1.0"  # the one place\n'
    assert set_version(source, "0.2.0") == 'APP_NAME = "stemgraph"\nVERSION = "0.2.0"  # the one place\n'


def test_a_version_must_be_three_numbers():
    with pytest.raises(ReleaseError):
        set_version('VERSION = "0.1.0"\n', "0.2")
    with pytest.raises(ReleaseError):
        add_section(CHANGELOG, "v0.3.0", "2026-03-01")


def test_a_new_version_gets_an_empty_section_on_top():
    new = add_section(CHANGELOG, "0.3.0", "2026-03-01")
    assert new == CHANGELOG.replace("## 0.2.0", "## 0.3.0 - 2026-03-01\n\n## 0.2.0")


def test_the_first_version_goes_under_the_title():
    assert add_section("# Changelog\n", "0.1.0", "2026-01-01") == "# Changelog\n\n## 0.1.0 - 2026-01-01\n"


def test_an_existing_section_only_gets_a_new_date():
    assert add_section(CHANGELOG, "0.1.0", "2026-01-05") == CHANGELOG.replace("2026-01-01", "2026-01-05")


def test_a_version_older_than_the_newest_is_refused():
    with pytest.raises(ReleaseError, match="newer"):
        add_section(CHANGELOG, "0.1.5", "2026-03-01")


def test_a_section_is_the_text_under_its_heading():
    assert section(CHANGELOG, "0.2.0") == "- Faster builds.\n- Fixed a crash."
    assert section(CHANGELOG, "0.1.0") == "- Initial release."


def test_a_missing_section_or_one_without_bullets_is_refused():
    with pytest.raises(ReleaseError, match="no section"):
        section(CHANGELOG, "0.3.0")
    with pytest.raises(ReleaseError, match="no bullets"):
        section(add_section(CHANGELOG, "0.3.0", "2026-03-01"), "0.3.0")


def test_notes_are_for_the_apps_version_only():
    assert notes("v0.2.0", CHANGELOG, "0.2.0") == "- Faster builds.\n- Fixed a crash."
    with pytest.raises(ReleaseError, match="doesn't match"):
        notes("v0.1.0", CHANGELOG, "0.2.0")

"""Prepares and tags a release, and writes its notes for CI. See "Releasing" in AGENTS.md. Run from anywhere:

    python packaging/release.py prepare X.Y.Z   # set the version and add its section to CHANGELOG.md
    python packaging/release.py tag             # tag the pushed release commit, which makes CI publish it
    python packaging/release.py notes TAG       # print the tag's release notes (CI does this)
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from strings import app_text  # noqa: E402

APP_TEXT = ROOT / "src" / "strings" / "app_text.py"
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION = re.compile(r"\d+\.\d+\.\d+")
VERSION_LINE = re.compile(r'^VERSION = "[^"]*"', re.MULTILINE)
HEADING = re.compile(r"^## (\d+\.\d+\.\d+) - \d{4}-\d{2}-\d{2}$", re.MULTILINE)


class ReleaseError(Exception):
    """A release step can't go ahead; the message says why."""


def parse_version(version: str) -> tuple[int, ...]:
    if not VERSION.fullmatch(version):
        raise ReleaseError(f"{version!r} isn't a version like 1.2.3")
    return tuple(int(part) for part in version.split("."))


def set_version(source: str, version: str) -> str:
    """app_text.py's source with VERSION set to `version`."""
    parse_version(version)
    new, count = VERSION_LINE.subn(f'VERSION = "{version}"', source)
    if count != 1:
        raise ReleaseError("app_text.py doesn't define VERSION exactly once")
    return new


def versions(changelog: str) -> list[str]:
    """The versions the changelog has sections for, as they appear."""
    return [heading.group(1) for heading in HEADING.finditer(changelog)]


def add_section(changelog: str, version: str, date: str) -> str:
    """The changelog with a section for `version` dated `date`: a new, empty one above the others, or the existing
    one with its date changed. A new version must be newer than every version already in it."""
    parse_version(version)
    if version in versions(changelog):
        return HEADING.sub(lambda m: f"## {version} - {date}" if m.group(1) == version else m.group(0), changelog)
    newest = max(versions(changelog), key=parse_version, default=None)
    if newest and parse_version(version) <= parse_version(newest):
        raise ReleaseError(f"{version} isn't newer than {newest}, the newest version in CHANGELOG.md")
    headings = list(HEADING.finditer(changelog))
    if not headings:
        return f"{changelog.rstrip()}\n\n## {version} - {date}\n"
    start = headings[0].start()
    return f"{changelog[:start]}## {version} - {date}\n\n{changelog[start:]}"


def section(changelog: str, version: str) -> str:
    """The body of the changelog's section for `version`, which must have at least one bullet."""
    match = next((m for m in HEADING.finditer(changelog) if m.group(1) == version), None)
    if not match:
        raise ReleaseError(f"CHANGELOG.md has no section for {version}")
    following = HEADING.search(changelog, match.end())
    body = changelog[match.end():following.start() if following else len(changelog)].strip()
    if not re.search(r"^- ", body, re.MULTILINE):
        raise ReleaseError(f"CHANGELOG.md's section for {version} has no bullets yet")
    return body


def notes(tag: str, changelog: str, version: str) -> str:
    """The release notes for `tag`, which must be the app's version."""
    if tag != f"v{version}":
        raise ReleaseError(f"the tag {tag} doesn't match the app's version, {version}")
    return section(changelog, version)


def git(*args: str) -> str:
    return subprocess.run(args, cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def rewrite(path: Path, change: Callable[[str], str]) -> None:
    """Apply `change` to a text file, keeping its line endings."""
    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    path.write_text(change(text.replace("\r\n", "\n")), encoding="utf-8", newline=newline)


def commits_since_last_release() -> list[str]:
    try:
        last = git("git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    except subprocess.CalledProcessError:  # no release yet
        return git("git", "log", "--format=%s").splitlines()
    return git("git", "log", "--format=%s", f"{last}..HEAD").splitlines()


def prepare(version: str) -> None:
    changelog = CHANGELOG.read_text(encoding="utf-8")
    new_changelog = add_section(changelog, version, datetime.date.today().isoformat())  # checks before any writing
    new_source = set_version(APP_TEXT.read_text(encoding="utf-8"), version)
    rewrite(APP_TEXT, lambda _: new_source)
    rewrite(CHANGELOG, lambda _: new_changelog)
    print(f"Set the version to {version} and dated its section in CHANGELOG.md.")
    if version not in versions(changelog):
        print("Write its bullets: what changed for users. The commits since the last release:")
        for subject in commits_since_last_release():
            print(f"  {subject}")


def tag() -> None:
    version = app_text.VERSION
    section(CHANGELOG.read_text(encoding="utf-8"), version)
    if git("git", "status", "--porcelain"):
        raise ReleaseError("there are uncommitted changes: commit the release first")
    git("git", "fetch", "origin", "main")
    head = git("git", "rev-parse", "HEAD")
    if head != git("git", "rev-parse", "origin/main"):
        raise ReleaseError("HEAD isn't origin/main: push the release commit to main first")
    runs = json.loads(git("gh", "run", "list", "--commit", head, "--workflow", "CI", "--json", "conclusion"))
    if not any(run["conclusion"] == "success" for run in runs):
        raise ReleaseError("CI hasn't passed on this commit yet")
    name = f"v{version}"
    git("git", "tag", "--annotate", name, "--message", f"stemgraph {version}")
    git("git", "push", "origin", name)
    print(f"Pushed {name}. CI will publish the release when it has built the installer.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("version")
    commands.add_parser("tag")
    commands.add_parser("notes").add_argument("tag")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.version)
        elif args.command == "tag":
            tag()
        else:
            print(notes(args.tag, CHANGELOG.read_text(encoding="utf-8"), app_text.VERSION))
    except ReleaseError as error:
        sys.exit(f"Can't go ahead: {error}.")
    except subprocess.CalledProcessError as error:
        sys.exit(f"{' '.join(error.cmd)} failed:\n{error.stderr.strip()}")


if __name__ == "__main__":
    main()

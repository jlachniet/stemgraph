# AGENTS.md

Follow [design.md](docs/design.md) when working on the UI.

## Python style

All Python code, tests included, follows the [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html), with these exceptions:

- Lines may be up to 120 characters (ruff enforces this).
- Names may be imported from modules (`from document.graph import Graph`), not only modules themselves.
- Docstrings may be plain prose; `Args:`/`Returns:`/`Raises:` sections are optional.

Two things matter most here, because getting them wrong makes the code hard to edit by hand:

- **Keep files and functions short.** No file may be longer than 250 lines; pylint fails on any that is. This limit is the project's own, not the guide's. When a file nears it, split it by responsibility into modules (or a package) whose names say what they hold. Don't get under the limit by cramming code together, and never disable the check. Keep functions to about 40 lines, as the guide suggests ([3.18](https://google.github.io/styleguide/pyguide.html#318-function-length)).
- **Comments say what and why, not how.** A docstring says what a function, class or module does or is for. A comment explains what the code can't: a reason, a constraint, a non-obvious consequence. Never narrate the code step by step or restate it in words ([3.8](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings): "never describe the code"). If code needs a walkthrough, rename or restructure it instead.

Code that goes together lives in a package: `src` holds `alignment`, `building`, `canvas`, `document`, `dsp`, `mvsep`, `strings` and `ui`, and only the entry point and a few app-wide modules sit at its root. Put a new module in the package its code belongs to, and its tests in the matching folder of `tests`, with fixtures they share in that folder's `conftest.py` and other shared helpers in its `*_helpers.py`.

When three or more modules in a package share a name prefix (`scene_menus`, `scene_undo`, `scene_wires`), make the prefix a subpackage and drop it from their names (`canvas/scene/menus.py`). Do the same when a split leaves one module and its offshoots, and in `tests`. Two caveats come from pytest, which imports each test file by its bare name: every test file needs a name that's unique across `tests`, and no test folder may be called `build` or `dist`, which pytest skips.

Before finishing, run `ruff check .` and `pylint src tests`; both must pass.

While working, run only the tests the change affects: a test file, a folder, or `-k` for a few tests. Run the full suite once, when you expect the task to be done, and fix anything it finds.

## No backwards compatibility with unpublished formats

stemgraph only has to read data written by a published release. Commits between releases are not releases, so nothing they wrote has to keep working. This applies to everything stemgraph saves: project files, clipboard data, settings, and files in its data folder (MVSEP result and alignment caches, catalogs).

- **Until 0.1.0 is published there is no backwards compatibility code at all.** `VERSION` in [app_text.py](src/strings/app_text.py) already reads 0.1.0, but that doesn't count: a version is published when it's released, not when the string changes. Until then, when you change what saved data looks like or means, just change it:
  - don't keep a reader for an older layout;
  - don't convert or "fix up" old values on load;
  - don't fill in defaults for fields that older files lacked;
  - don't bump the project file's `VERSION` (in [project.py](src/document/project.py));
  - don't write tests for old formats;
  - don't write comments about how things "used to" be stored.

  If a change breaks existing local files, say so in your reply instead.
- **From 0.1.0 on, only the latest published release's formats are supported.** Files written by intermediate commits are still not supported. Once a format change since the last release has been handled, change it again freely until the next release.

This holds even when compatibility code seems kind, or when you know of local files in an older format. If supporting old data looks truly necessary, ask first.

## User-facing text

Text the user sees (labels, tooltips, messages, log lines, installer text) should be written or reviewed by a human
when possible. When you add or change such text, keep it short and plain, and point it out in your reply so the user
can review the wording, or ask them for it. This is a guideline, not a hard rule, and it doesn't apply to trivial
text such as "OK", "Cancel", a format name or a number with its unit.

## Test corpus

Test audio is published as the [`test-corpus-v1`](https://github.com/jlachniet/stemgraph/releases/tag/test-corpus-v1)
release. Unpack its zips into `tests/corpus/` (gitignored). The songs keep their own licenses.

## Building the Windows installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install --id JRSoftware.InnoSetup -e --scope user`)
and the build requirements (`pip install -r requirements-build.txt`), then run `python packaging/build.py`. It writes
the app folder to `dist/stemgraph/` and the installer to `dist/stemgraph-<version>-windows-x64-setup.exe`.

CI ([ci.yml](.github/workflows/ci.yml)) lints and tests every push and pull request. Every push to `main` that passes
also builds the installer, which can be downloaded from that run's page for 14 days. Pushing a version tag publishes
its installer as a release (see below).

## Releasing

[release.py](packaging/release.py) and CI do the work; the steps around them are:

1. Run `python packaging/release.py prepare X.Y.Z`. It sets `VERSION` in [app_text.py](src/strings/app_text.py), adds
   a dated `## X.Y.Z` section to [CHANGELOG.md](CHANGELOG.md), and prints the commits since the last release.
2. Write that section's bullets: what changed for users, not refactors, tests or CI. They're user-facing text, so the
   user writes or approves the final wording.
3. Commit as "Release X.Y.Z" and push to `main` (only when the user asks: see their git rules).
4. When CI has passed, download that run's installer artifact and test it on the test VM
   (`D:\VMs\stemgraph-test\setup\test-installer.ps1`), then install it by hand and try a build.
5. Run `python packaging/release.py tag`. It checks the commit is the pushed, CI-tested release, then pushes the tag
   `vX.Y.Z`. CI builds the installer again from the tag and publishes the GitHub release, with the changelog section
   as its notes, marked as a pre-release while the version is 0.x.

Never delete or move a published tag or release: fix a bad release with a new patch release.

## Credits

When adding a dependency, asset, algorithm or anything else that needs crediting, add it to the third-party credits in the About window (`THIRD_PARTY_SOFTWARE` or `THIRD_PARTY_PAPERS` in [app_text.py](src/strings/app_text.py), which also says how to format and order them, with its links in [about.py](src/ui/panels/about.py)).

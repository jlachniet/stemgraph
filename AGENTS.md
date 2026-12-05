# AGENTS.md

Follow [design.md](docs/design.md) when working on the UI.

## No backwards compatibility with unpublished formats

stemgraph only has to read data written by a published release. Commits between releases are not releases, so nothing they wrote has to keep working. This applies to everything stemgraph saves: project files, clipboard data, settings, and files in its data folder (separation and alignment caches, catalogs).

- **Until 0.1.0 is published there is no backwards compatibility code at all.** `strings.VERSION` already reads 0.1.0, but that doesn't count: a version is published when it's released, not when the string changes. Until then, when you change what saved data looks like or means, just change it:
  - don't keep a reader for an older layout;
  - don't convert or "fix up" old values on load;
  - don't fill in defaults for fields that older files lacked;
  - don't bump the project file's `VERSION` (in [project.py](src/project.py));
  - don't write tests for old formats;
  - don't write comments about how things "used to" be stored.

  If a change breaks existing local files, say so in your reply instead.
- **From 0.1.0 on, only the latest published release's formats are supported.** Files written by intermediate commits are still not supported. Once a format change since the last release has been handled, change it again freely until the next release.

This holds even when compatibility code seems kind, or when you know of local files in an older format. If supporting old data looks truly necessary, ask first.

## Credits

When adding a dependency, asset, algorithm or anything else that needs crediting, add it to the third-party credits in the About window (`THIRD_PARTY_SOFTWARE` or `THIRD_PARTY_PAPERS` in [strings.py](src/strings.py), which also says how to format and order them, with its links in [welcome.py](src/welcome.py)).

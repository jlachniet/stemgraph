# stemgraph

Licensed under the [GNU General Public License v3.0](LICENSE).

## Test corpus

Test audio is published as the [`test-corpus-v1`](https://github.com/jlachniet/stemgraph/releases/tag/test-corpus-v1)
release. Unpack its zips into `tests/corpus/` (gitignored). The songs keep their own licenses.

## Building the Windows installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install --id JRSoftware.InnoSetup -e --scope user`)
and the build requirements (`pip install -r requirements-build.txt`), then run `python packaging/build.py`. It writes
the app folder to `dist/stemgraph/` and the installer to `dist/stemgraph-<version>-windows-x64-setup.exe`.

CI ([ci.yml](.github/workflows/ci.yml)) lints and tests every push and pull request. Every push to `main` that passes
also builds the installer, which can be downloaded from that run's page for 14 days.

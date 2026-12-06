"""What the Windows installer, uninstaller and the exe's file properties show. Read by packaging/build.py, not by the
app. No Qt."""

PUBLISHER = "Julian Lachniet"  # Settings > Apps, the installer, and the exe's Company field
COPYRIGHT = "© 2026 Julian Lachniet"  # the exe's Copyright field, as in app_text.CREDITS
PROJECT_TYPE_NAME = "stemgraph Project"  # Explorer's name for .sgp files: Title Case, like Windows' own file types
# The welcome page's text above "Click Next to continue..." in place of Inno Setup's, which also says to close all other
# applications; [name/ver] is Inno Setup's placeholder for "stemgraph version <version>"
WELCOME = "This will install [name/ver] on your computer."
# Asked by the uninstaller, Yes/No with No the default
DELETE_DATA_PROMPT = "Do you want to remove stemgraph's settings, cache and saved MVSEP API key from this computer?"

"""Per-user settings, kept between runs."""

from PySide6.QtCore import QSettings

from document.field_values import SETTINGS
from document.graph import Graph
from separation.store.store import DEFAULT_LIMIT, LIMITS

LAST_AUDIO_DIR_KEY = "last_audio_dir"  # QSettings key: folder the file picker last chose from
NEW_PROJECT_KEY = "new_project/{name}"  # QSettings key: a project-wide setting new projects start with
CACHE_LIMIT_KEY = "separation_cache_limit"  # QSettings key: the size limit of saved MVSEP results, in bytes


def app_settings() -> QSettings:
    """Per-user settings, kept in an INI file rather than the registry.

    On Windows: %APPDATA%\\stemgraph\\stemgraph.ini
    """
    return QSettings(QSettings.IniFormat, QSettings.UserScope, "stemgraph", "stemgraph")


def new_project_setting(name: str) -> str:
    """The value of the project-wide setting `name` (see graph.SETTINGS) that new projects start with, chosen in
    Settings: "" for its default, as is anything in the settings file that isn't one of its choices."""
    value = app_settings().value(NEW_PROJECT_KEY.format(name=name), "")
    return value if value in (choice[0] for choice in SETTINGS[name]) else ""


def set_new_project_setting(name: str, value: str) -> None:
    """Choose the value new projects start with; the default ("") is kept by leaving it out of the file."""
    if value:
        app_settings().setValue(NEW_PROJECT_KEY.format(name=name), value)
    else:
        app_settings().remove(NEW_PROJECT_KEY.format(name=name))


def cache_limit() -> int:
    """The size limit of the saved MVSEP results, chosen in Settings (see separations.LIMITS): 0 for none."""
    value = app_settings().value(CACHE_LIMIT_KEY, "")
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return limit if limit in LIMITS else DEFAULT_LIMIT


def set_cache_limit(limit: int) -> None:
    if limit == DEFAULT_LIMIT:
        app_settings().remove(CACHE_LIMIT_KEY)
    else:
        app_settings().setValue(CACHE_LIMIT_KEY, str(limit))


def new_graph() -> Graph:
    """An empty project, with the project-wide settings chosen for new projects in Settings."""
    graph = Graph()
    for name in SETTINGS:
        if value := new_project_setting(name):
            graph.set_setting(name, value)
    return graph

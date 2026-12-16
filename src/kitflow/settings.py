"""Locations of user-owned KitFlow configuration."""

import os
from pathlib import Path


def config_directory() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kitflow"


def box_path() -> Path:
    return config_directory()


# The first choice is the default. Keys are independent of project configuration.
OPTIONS = {
    "interface.language": ("en", "ru", "uk"),
    "interface.theme": ("dark", "light"),
    "interface.accent": ("green", "blue", "purple", "orange", "cyan", "mono"),
    "interface.show_hints": (True, False),
    "interface.show_description": (True, False),
    "diff.layout": ("auto", "horizontal", "vertical"),
    "diff.line_numbers": (True, False),
    "diff.word_highlight": (True, False),
    "diff.context": (3, 5, 10, 0),
    "update.auto_refresh_box": (True, False),
    "update.show_summary": (True, False),
    "update.show_unchanged": (False, True),
    "init.select_recommended": (True, False),
    "backup.enabled": (True, False),
    "backup.limit": (5, 10, 20, 1),
}


def defaults() -> dict:
    return {key: values[0] for key, values in OPTIONS.items()}


prefs = defaults()


def settings_path() -> Path:
    return config_directory() / "kitflow.toml"


def parse_settings(content: bytes) -> dict:
    import tomlkit

    from kitflow.catalog import KitFlowError
    from kitflow.i18n import tr

    values = defaults()
    path = settings_path()
    try:
        data = tomlkit.parse(content.decode()).unwrap()
    except ValueError as error:
        raise KitFlowError(f"{tr('Invalid settings file')}: {path}: {error}") from error
    for key, choices in OPTIONS.items():
        section, name = key.split(".")
        group = data.get(section, {})
        if not isinstance(group, dict):
            raise KitFlowError(f"{path}: " + tr("{value0} must be a table", value0=section))
        value = group.get(name, choices[0])
        if type(value) is not type(choices[0]) or value not in choices:
            raise KitFlowError(f"{path}: {key}. {tr('Allowed values')}: {choices}")
        values[key] = value
    return values


def load_settings() -> None:
    path = settings_path()
    prefs.update(parse_settings(path.read_bytes()) if path.exists() else defaults())


def save_settings(values: dict) -> None:
    import tomlkit

    from kitflow.catalog import KitFlowError
    from kitflow.engine import atomic_write
    from kitflow.i18n import tr

    path = settings_path()
    if path.is_symlink():
        raise KitFlowError(tr("Edit the linked settings file directly: {value1}", value1=path))
    path.parent.mkdir(parents=True, exist_ok=True)
    data = tomlkit.parse(path.read_text()) if path.exists() else tomlkit.document()
    if "selection" in data or "state" in data:
        raise KitFlowError(tr("Project configuration: {value1}", value1=path))
    for key, value in values.items():
        section, name = key.split(".")
        if section not in data:
            data[section] = {}
        data[section][name] = value
    atomic_write(path, tomlkit.dumps(data).encode(), 0o600)
    prefs.update(values)

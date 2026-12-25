"""Portable selections. Keep ownership checksums and source paths local to each project."""

import os
import re
import tomllib
from pathlib import Path

import tomlkit

from kitflow.catalog import KitFlowError
from kitflow.engine import CONFIG, atomic_write, parse_config, read_file
from kitflow.i18n import tr
from kitflow.locking import directory_lock
from kitflow.settings import config_directory

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


def directory() -> Path:
    folder = config_directory().with_name("kitflow-profiles")
    if folder.is_symlink():
        raise KitFlowError(tr("Symbolic links are not managed: {value1}", value1=folder))
    return folder


def names():
    return sorted(
        path.stem
        for path in directory().glob("*.toml")
        if NAME.fullmatch(path.stem) and path.is_file() and not path.is_symlink()
    )


def path_for(name):
    if not name or not NAME.fullmatch(name):
        raise KitFlowError(tr("Invalid profile name"))
    return directory() / f"{name}.toml"


def selection_for_profile(root, content):
    selection = parse_config(root, content)["selection"]
    for component in selection["components"]:
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", component):
            raise KitFlowError(tr("Invalid component ID: {value1}", value1=component))
    return {key: [str(x) for x in selection.get(key, [])] for key in ("components", "excluded")}


def save(root, name, replace=False):
    path = path_for(name)
    snapshot = read_file(root / CONFIG)
    if snapshot is None:
        raise KitFlowError(tr("Run kitflow init first"))
    data = selection_for_profile(root, snapshot)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with directory_lock(path.parent, tr("Another KitFlow command is saving a profile")):
        if path.is_symlink() or (os.path.lexists(path) and not replace):
            raise KitFlowError(tr("Profile exists: {name}", name=name))
        atomic_write(path, tomlkit.dumps({"schema": 1, "selection": data}).encode(), 0o600)
    return path


def load(name):
    path = path_for(name)
    content = read_file(path)
    if content is None:
        raise KitFlowError(tr("Profile not found: {name}", name=name))
    try:
        data = tomllib.loads(content.decode())
    except ValueError as error:
        raise KitFlowError(tr("Invalid profile: {name}", name=name)) from error
    if (
        set(data) != {"schema", "selection"}
        or not isinstance(data["selection"], dict)
        or "components" not in data["selection"]
    ):
        raise KitFlowError(tr("Invalid profile: {name}", name=name))
    return selection_for_profile(path.parent, content)

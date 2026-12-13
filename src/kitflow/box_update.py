"""Replace the standard box snapshot while preserving user overrides."""

import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from kitflow.box_layout import layer_paths, locked_box, validate_links
from kitflow.catalog import KitFlowError
from kitflow.check import configuration_issues
from kitflow.i18n import tr
from kitflow.source import seed_box


def snapshot(root: Path) -> dict[str, bytes | str]:
    if not root.exists():
        return {}
    result = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if ".DS_Store" in Path(name).parts:
            continue
        if path.is_symlink():
            result[name] = os.readlink(path)
        elif path.is_file():
            result[name] = path.read_bytes()
        elif not path.is_dir():
            raise KitFlowError(tr("Not a regular box entry: {value1}", value1=path))
    return result


def refresh_box(
    destination: Path,
    review: Callable[[dict[str, bytes | str], dict[str, bytes | str]], bool],
) -> int:
    if destination.is_symlink() or not destination.is_dir():
        raise KitFlowError(tr("Initialize a real box directory with kitflow before updating it"))
    with locked_box(destination):
        personal, standard = layer_paths(destination)
        if personal == destination or standard is None:
            raise KitFlowError(
                tr("Expected standard/ and personal/ in {value1}", value1=destination)
            )
        validate_links(personal)
        validate_links(standard)
        if standard.is_symlink():
            raise KitFlowError(
                tr("Cannot refresh a linked standard box: {value1}", value1=standard)
            )
        if personal.resolve().is_relative_to(
            standard.resolve()
        ) or standard.resolve().is_relative_to(personal.resolve()):
            raise KitFlowError(
                tr("Standard and personal Box directories overlap: {value1}", value1=personal)
            )
        with tempfile.TemporaryDirectory(prefix=".box-refresh-", dir=destination.parent) as folder:
            staging = Path(folder)
            incoming = staging / "incoming"
            seed_box(incoming)
            validate_links(incoming)
            validate_update(destination, incoming)
            before = snapshot(standard)
            after = snapshot(incoming)
            count = sum(
                before.get(name) != after.get(name) for name in before.keys() | after.keys()
            )
            user_before = snapshot_user(destination)
            if not count or not review(before, after):
                return 0
            if standard.is_symlink() or snapshot(standard) != before:
                raise KitFlowError(tr("Standard box changed during review; retry"))
            validate_links(personal)
            validate_links(standard)
            validate_update(destination, incoming)
            if snapshot_user(destination) != user_before:
                raise KitFlowError(tr("User box changed during update; retry"))
            backup = staging / "previous"
            standard.rename(backup)
            try:
                incoming.rename(standard)
                try:
                    validate_links(personal)
                    validate_links(standard)
                except BaseException:
                    standard.rename(incoming)
                    raise
            except BaseException:
                backup.rename(standard)
                raise
            return count


def snapshot_user(root: Path) -> dict[str, bytes | str]:
    personal = root / "personal"
    result = snapshot(personal)
    if personal.is_symlink():
        result["."] = os.readlink(personal)
    return result


def validate_update(destination: Path, incoming: Path):
    issues = configuration_issues(destination, destination, standard=incoming)
    if issues:
        raise KitFlowError(
            tr("Invalid standard box update:")
            + "\n"
            + "\n".join(f"{path}: {message}" for path, message in issues)
        )

"""Replace the standard box snapshot while preserving user overrides."""

import hashlib
import os
import shutil
import tempfile
import tomllib
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from kitflow.box_layout import layer_paths, locked_box, validate_links
from kitflow.catalog import KitFlowError
from kitflow.check import configuration_issues
from kitflow.i18n import tr
from kitflow.layers import SECTIONS, rows_by_id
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


def describe_changes(destination, before, after):
    def rules(data):
        raw = data.get("kitflow-box.toml", b"")
        try:
            data = tomllib.loads(raw.decode()) if isinstance(raw, bytes) else {}
            return {section: rows_by_id(data, section) for section in SECTIONS}
        except ValueError, KitFlowError:
            # A damaged old layer can still be replaced. Report only file changes.
            return None

    old, new = rules(before), rules(after)
    personal = snapshot_user(destination)
    overrides = rules(personal)
    for section in SECTIONS:
        if old is None or new is None or overrides is None:
            break
        previous, incoming, local = old[section], new[section], overrides[section]
        for key in sorted(previous.keys() | incoming.keys()):
            if previous.get(key) == incoming.get(key):
                continue
            sign = "+" if key not in previous else "-" if key not in incoming else "~"
            yield f"{sign} {section}.{key}" + (" · personal" if key in local else "")
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) != after.get(name):
            sign = "+" if name not in before else "-" if name not in after else "~"
            yield f"{sign} {name}" + (
                " · personal" if name in personal and name != "kitflow-box.toml" else ""
            )


def fingerprint(files):
    digest = hashlib.sha256()
    for name, value in sorted(files.items()):
        digest.update(os.fsencode(name) + b"\0")
        digest.update(b"L" if isinstance(value, str) else b"F")
        digest.update(hashlib.sha256(os.fsencode(value)).digest())
    return digest.hexdigest()


def previous_versions(path):
    if not os.path.lexists(path):
        return None
    invalid = KitFlowError(tr("Invalid previous Box: {path}", path=path))
    if (
        not path.is_dir()
        or path.is_symlink()
        or {p.name for p in path.iterdir()} != {"standard", "versions"}
        or (path / "versions").is_symlink()
        or not (path / "versions").is_file()
        or (path / "standard").is_symlink()
        or not (path / "standard").is_dir()
    ):
        raise invalid
    versions = (path / "versions").read_text().splitlines()
    if len(versions) != 2 or versions[0] != fingerprint(snapshot(path / "standard")):
        raise invalid
    return versions


def refresh_box(
    destination: Path,
    review: Callable[[dict[str, bytes | str], dict[str, bytes | str]], bool],
    *,
    rollback=False,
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
            previous = destination / ".kitflow-previous"
            versions = previous_versions(previous)
            if personal.resolve().is_relative_to(previous.resolve()):
                raise KitFlowError(tr("Invalid previous Box: {path}", path=previous))
            if rollback:
                if not versions:
                    raise KitFlowError(tr("No previous standard Box"))
                if versions[1] != fingerprint(snapshot(standard)):
                    raise KitFlowError(tr("Standard box changed during review; retry"))
                shutil.copytree(previous / "standard", incoming, symlinks=True)
            else:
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
            if versions != previous_versions(previous) or snapshot(incoming) != after:
                raise KitFlowError(tr("Standard box changed during review; retry"))
            archive = staging / "archive"
            archive.mkdir(mode=0o700)
            (archive / "versions").write_text(f"{fingerprint(before)}\n{fingerprint(after)}\n")
            # Revert successful renames in reverse order if either publication fails.
            with ExitStack() as undo:

                def move(src, dst):
                    src.rename(dst)
                    undo.callback(dst.rename, src)

                move(standard, archive / "standard")
                move(incoming, standard)
                if versions:
                    move(previous, staging / "retired")
                move(archive, previous)
                validate_links(personal)
                validate_links(standard)
                undo.pop_all()
            return count


def snapshot_user(root: Path) -> dict[str, bytes | str]:
    personal = root / "personal"
    result = snapshot(personal)
    if personal.is_symlink():
        result["."] = os.readlink(personal)
    return result


def validate_update(destination: Path, incoming: Path):
    issues = configuration_issues(destination, standard=incoming)
    if issues:
        raise KitFlowError(
            tr("Invalid standard box update:")
            + "\n"
            + "\n".join(f"{path}: {message}" for path, message in issues)
        )

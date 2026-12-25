"""Private per-project snapshots. Restore only the latest intact transition."""

import base64
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from kitflow.catalog import KitFlowError, safe_path
from kitflow.engine import (
    CONFIG,
    RollbackError,
    atomic_write,
    digest,
    project_lock,
    read_entry,
    write_files,
)
from kitflow.i18n import tr
from kitflow.settings import prefs


def directory(root: Path):
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return state / "kitflow" / "history" / digest(os.fsencode(root.resolve()))


def entries(root):
    folder = directory(root)
    if folder.is_symlink():
        raise KitFlowError(tr("Invalid backup path"))
    return sorted(
        (
            path
            for path in folder.glob("*.json")
            if path.stem.isdigit()
            and len(path.stem) == 19
            and not path.is_symlink()
            and path.is_file()
        ),
        reverse=True,
    )


def fingerprint(value):
    return None if value is None else digest(value)


def discard(path, items=None):
    folder = path.with_suffix(".files")
    if folder.is_dir() and not folder.is_symlink():
        if items is None:
            try:
                items = json.loads(path.read_bytes())
            except ValueError:
                items = {}
        if isinstance(items, dict):
            for name, row in items.items():
                if isinstance(row, dict) and "payload" in row:
                    payload_file(path, name).unlink(missing_ok=True)
        if not any(folder.iterdir()):
            folder.rmdir()
    path.unlink(missing_ok=True)


def payload_file(path, name):
    return path.with_suffix(".files") / digest(os.fsencode(name))


@contextmanager
def backup(root, snapshots, writes):
    items = {}
    if prefs["backup.enabled"]:
        for name, after in writes.items():
            before = snapshots.get(name)
            if before == after or Path(name).name == ".env":
                continue
            items[name] = {
                "expected": fingerprint(after),
                "file": isinstance(before, bytes),
                "after_mode": (
                    (root / name).lstat().st_mode & 0o777 if isinstance(before, bytes) else 0o644
                )
                if isinstance(after, bytes)
                else None,
                "value": None if isinstance(before, bytes) else before,
                **({"payload": digest(before)} if isinstance(before, bytes) else {}),
                "mode": (root / name).lstat().st_mode & 0o777 if before is not None else None,
            }
    if not items:
        yield
        return
    folder = directory(root)
    if (
        not folder.is_absolute()
        or folder.resolve().is_relative_to(root.resolve())
        or folder.is_symlink()
    ):
        raise KitFlowError(tr("Choose an XDG_STATE_HOME outside the project"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / f"{time.time_ns()}.json"
    payloads = path.with_suffix(".files")
    if any(row["file"] for row in items.values()):
        payloads.mkdir(mode=0o700)
    try:
        for name, row in items.items():
            if row["file"]:
                atomic_write(payload_file(path, name), snapshots[name], 0o600)
        atomic_write(path, json.dumps(items).encode(), 0o600)
        yield
    except RollbackError as error:
        # A normal undo checks every entry against its post-write state.
        remaining = {name: row for name, row in items.items() if name in error.failed_paths}
        try:
            if remaining:
                atomic_write(path, json.dumps(remaining).encode(), 0o600)
                for name, row in items.items():
                    if row["file"] and name not in remaining:
                        payload_file(path, name).unlink(missing_ok=True)
            else:
                discard(path, items)
        except OSError as cleanup:
            raise error from cleanup
        raise
    except BaseException:
        discard(path, items)
        raise
    for old in entries(root)[int(prefs["backup.limit"]) :]:
        discard(old)


def read_snapshot(root, path, *, preview=None, metadata=False):
    if path.is_symlink() or path.parent != directory(root) or path.parent.is_symlink():
        raise KitFlowError(tr("Invalid backup path"))
    try:
        return decode_snapshot(
            root, json.loads(path.read_bytes() if preview is None else preview), path, metadata
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise KitFlowError(tr("Invalid backup")) from error


def decode_snapshot(root, items, path, metadata):
    if not isinstance(items, dict) or not items:
        raise KitFlowError(tr("Invalid backup"))
    writes, modes = {}, {}
    for name, row in items.items():
        if not isinstance(row, dict) or type(row.get("file")) is not bool or "expected" not in row:
            raise KitFlowError(tr("Invalid backup"))
        expected = row["expected"]
        if expected is not None and (not isinstance(expected, str) or len(expected) != 64):
            raise KitFlowError(tr("Invalid backup"))
        if name != CONFIG:
            safe_path(root, name, allow_link=True)
        if Path(name).name == ".env":
            raise KitFlowError(tr("Invalid backup entry"))
        if row["file"] and "payload" in row:
            payload = payload_file(path, name)
            if payload.parent.is_symlink() or payload.is_symlink() or not payload.is_file():
                raise KitFlowError(tr("Invalid backup"))
            writes[name] = b"" if metadata else payload.read_bytes()
            if not metadata and digest(writes[name]) != row["payload"]:
                raise KitFlowError(tr("Invalid backup"))
        else:
            # Snapshots created before external payloads used inline base64.
            writes[name] = (
                base64.b64decode(row["value"], validate=True) if row["file"] else row["value"]
            )
        modes[name] = row["mode"]
        if writes[name] is not None and (
            not isinstance(writes[name], (str, bytes))
            or type(modes[name]) is not int
            or not 0 <= modes[name] <= 0o777
        ):
            raise KitFlowError(tr("Invalid backup"))
        if name in (CONFIG, "mise.toml") and isinstance(writes[name], str):
            raise KitFlowError(tr("Invalid backup"))
    return items, writes, modes


def restore(root, path, preview):
    with project_lock(root):
        if entries(root)[:1] != [path] or path.read_bytes() != preview:
            raise KitFlowError(tr("History changed. Review the latest backup again."))
        items, writes, modes = read_snapshot(root, path, preview=preview)
        snapshots = {name: read_entry(root / name) for name in items}
        for name, value in snapshots.items():
            mode = (root / name).lstat().st_mode & 0o777 if isinstance(value, bytes) else None
            if fingerprint(value) != items[name]["expected"] or mode != items[name].get(
                "after_mode"
            ):
                raise KitFlowError(f"{tr('File changed since backup')}: {name}")
        write_files(root, snapshots, writes, modes)
        discard(path, items)

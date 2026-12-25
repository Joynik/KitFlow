"""Read-only planning and guarded, rollback-capable application."""

import hashlib
import os
import tempfile
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal

import tomlkit

from kitflow import file_blocks, manifests, mise
from kitflow.catalog import Artifact, Catalog, KitFlowError, safe_path
from kitflow.i18n import tr
from kitflow.locking import directory_lock
from kitflow.project_config import CONFIG, parse_config


def digest(content: bytes | str) -> str:
    value = b"symlink\0" + os.fsencode(content) if isinstance(content, str) else content
    return hashlib.sha256(value).hexdigest()


def read_file(path: Path) -> bytes | None:
    if path.is_symlink():
        raise KitFlowError(tr("Symbolic links are not managed: {value1}", value1=path.name))
    if path.exists():
        if not path.is_file():
            raise KitFlowError(tr("Expected a file: {value1}", value1=path))
        return path.read_bytes()
    return None


def read_entry(path: Path) -> bytes | str | None:
    """Read a file or the literal link target, never the target contents."""
    return os.readlink(path) if path.is_symlink() else read_file(path)


def load_config(root: Path) -> dict:
    return parse_config(root, read_file(root / CONFIG))


@dataclass
class Change:
    artifact: Artifact
    before: bytes | str | None
    after: bytes | str | None
    operation: str
    conflict: bool = False
    reason: str = ""
    decision: str = "apply"
    state_baseline: bytes | str | None = None
    setting_keys: tuple[tuple[str, ...], ...] = ()


@dataclass
class Plan:
    root: Path
    document: dict
    selected: list[str]
    changes: list[Change] = field(default_factory=list)
    snapshots: dict[str, bytes | str | None] = field(default_factory=dict)
    box_version: int | None = None
    retiring_mise: set[str] = field(default_factory=set)
    desired: dict[str, Artifact] = field(default_factory=dict)
    validation: dict[str, tuple[str, str | None]] = field(default_factory=dict)


def resolve_file_directories(
    root: Path, artifacts: dict[str, Artifact], mise_snapshot: bytes | None
) -> dict[str, Artifact]:
    desired = dict(artifacts)
    variables = mise.parse((mise_snapshot or b"").decode()).get("vars", {})
    targets = set()
    for identity, artifact in desired.items():
        if artifact.directory_var and artifact.directory_var in variables:
            directory = variables[artifact.directory_var]
            if not isinstance(directory, str) or "{" in directory:
                raise KitFlowError(
                    tr(
                        "{value0} must be a literal project directory",
                        value0=artifact.directory_var,
                    )
                )
            # Directory variables relocate the entire relative path. The Tauri manifest
            # already includes its default package directory in the catalog.
            relative = Path(artifact.path)
            if identity == "tauri-rust-manifest":
                relative = Path(relative.name)
            path = root / directory / relative
            if not path.is_relative_to(root):
                raise KitFlowError(
                    tr("{value0} must point inside the project", value0=artifact.directory_var)
                )
            artifact = desired[identity] = replace(artifact, path=path.relative_to(root).as_posix())
        if artifact.kind in {"file", "block", "symlink"}:
            if artifact.path in targets:
                raise KitFlowError(tr("Duplicate file target: {value1}", value1=artifact.path))
            targets.add(artifact.path)
    return desired


def has_alternative(result: Plan, path: Path, alternatives: tuple[str, ...]) -> bool:
    for alternative in alternatives:
        name, _, key = alternative.partition("#")
        sibling = path.with_name(name)
        if not key or sibling.is_symlink():
            if os.path.lexists(sibling):
                return True
            result.snapshots[sibling.relative_to(result.root).as_posix()] = None
            continue
        relative = sibling.relative_to(result.root).as_posix()
        if relative not in result.snapshots:
            result.snapshots[relative] = read_file(sibling)
        content = result.snapshots[relative]
        if isinstance(content, bytes) and manifests.has_json_key(content, key):
            return True
    return False


def is_excluded(artifact: Artifact, excluded: set[str], paths: set[str]) -> bool:
    name = artifact.exclusion_key
    if artifact.kind not in {"file", "symlink", "block"}:
        return name in excluded
    if name not in excluded:
        return False
    return artifact.path in paths or not any(PurePosixPath(path).name == name for path in paths)


def plan_candidates(
    catalog: Catalog, records: dict, desired: dict[str, Artifact], *, reset: bool
) -> dict[str, Artifact]:
    creation_only = {
        row["id"]
        for row in getattr(catalog, "data", {}).get("files", [])
        if row.get("mode") == "once"
    }
    creation_only.update(identity for identity, artifact in desired.items() if artifact.once)
    block_ids = {
        row["id"]
        for row in getattr(catalog, "data", {}).get("files", [])
        if row.get("mode") == "block"
    }
    for identity, record in records.items():
        if identity.split("/", 1)[0] in creation_only:
            record["once"] = True
    candidates = dict(desired)
    for identity, record in records.items():
        if reset and identity not in desired:
            continue
        if identity not in candidates:
            candidates[identity] = Artifact(
                identity,
                record["path"],
                b"",
                record.get("once", False),
                "block" if identity in block_ids else record.get("kind", "file"),
                record.get("key", ""),
            )
        elif record["path"] != candidates[identity].path and not candidates[identity].directory_var:
            raise KitFlowError(
                tr("Template path changed for {value1}; detach or remove it first", value1=identity)
            )
    return candidates


def scope_exclusions(result: Plan, candidates: dict[str, Artifact], excluded: set[str]) -> set[str]:
    state = result.document.setdefault("state", {})
    excluded_paths = {
        path for path in state.get("excluded_paths", []) if PurePosixPath(path).name in excluded
    }
    scoped_names = {PurePosixPath(path).name for path in excluded_paths}
    for artifact in candidates.values():
        if artifact.kind not in {"file", "symlink", "block"}:
            continue
        name = artifact.exclusion_key
        if ({artifact.id, artifact.path} - {name}).intersection(excluded):
            raise KitFlowError(tr("Use the file name {name} in selection.excluded.", name=name))
        if name in excluded and name not in scoped_names:
            excluded_paths.add(artifact.path)
    if excluded_paths or "excluded_paths" in state:
        state["excluded_paths"] = sorted(excluded_paths)
    result.document.setdefault("selection", {})["excluded"] = sorted(excluded)
    return excluded_paths


def plan_file_change(
    result: Plan,
    artifact: Artifact,
    target: Artifact | None,
    path: Path,
    current: bytes | str | None,
    record: dict | None,
    *,
    reset: bool,
) -> None:
    if target and current is None and has_alternative(result, path, target.alternatives):
        return
    if target and target.additions is not None:
        if isinstance(current, str):
            return
        assert isinstance(target.content, bytes)
        content = target.content if current is None else current
        if target.additions:
            content = manifests.render_manifest(target.path, content, target.additions)
        if current != content:
            result.changes.append(
                Change(artifact, current, content, "create" if current is None else "update")
            )
        return
    if artifact.once and not reset:
        if current is None and target and (not record or artifact.directory_var):
            result.changes.append(Change(artifact, None, target.content, "create"))
        return
    if target and current == target.content:
        if (
            not record
            or record.get("sha256") != digest(current)
            or record.get("kind", "file") != target.kind
        ):
            result.changes.append(Change(artifact, current, target.content, "adopt"))
        return
    if not target and current is None:
        result.changes.append(Change(artifact, None, None, "forget"))
        return
    conflict = (
        not reset
        and artifact.kind != "block"
        and current is not None
        and (
            not record
            or digest(current) != record.get("sha256")
            or isinstance(current, str) != (record.get("kind", "file") == "symlink")
        )
    )
    operation = "delete" if not target else "create" if current is None else "update"
    if artifact.kind == "block" and not target:
        operation = "remove-block"
    result.changes.append(
        Change(
            artifact,
            current,
            target.content if target else None,
            operation,
            conflict,
            "Locally modified or existing user file" if conflict else "",
            "pending" if conflict else "apply",
        )
    )


def desktop_directory(result: Plan, snapshot: bytes | None, desired: dict[str, Artifact]):
    """Plan a directory switch before resolving any artifact against the new path."""
    previous = set(result.document.get("selection", {}).get("components", []))
    if ("tauri" in previous) == ("tauri" in result.selected) or "rust" not in result.selected:
        return snapshot
    state = result.document.get("state", {})
    if ["vars", "rust_directory"] not in state.get("seeded_mise_keys", []):
        return snapshot
    old = "src-tauri" if "tauri" in previous else "."
    current = mise.entry_table(mise.parse((snapshot or b"").decode()), "vars")
    if current.get("rust_directory") != old:
        return snapshot
    identity = "defaults.rust-tauri" if "tauri" in result.selected else "defaults.rust"
    target = desired.get(identity)
    if not target or not isinstance(target.content, bytes):
        return snapshot
    directory = mise.parse(target.content.decode()).get("vars", {}).get("rust_directory")
    if not isinstance(directory, str) or directory == old:
        return snapshot
    replacement = tomlkit.dumps({"vars": {"rust_directory": directory}}).encode()
    if identity not in state.get("artifacts", {}):
        missing = mise.missing_defaults((snapshot or b"").decode(), target.content)
        replacement = mise.add_defaults(replacement.decode(), missing).encode()
    before = tomlkit.dumps({"vars": {"rust_directory": old}}).encode()
    result.changes.append(
        Change(
            target,
            before,
            replacement,
            "reset-defaults",
            reason=tr("Switch Rust directory from {old} to {new}", old=old, new=directory),
            state_baseline=target.content,
        )
    )
    return mise.reset_defaults((snapshot or b"").decode(), replacement).encode()


def departing_environment(catalog, result, records):
    """Only switch an unchanged, seeded literal from a retiring settings rule."""
    previous = set(result.document.get("selection", {}).get("components", []))
    if not previous - set(result.selected):
        return {}
    tracked = {tuple(key) for key in result.document.get("state", {}).get("seeded_mise_keys", [])}
    old = {}
    for row in getattr(catalog, "data", {}).get("defaults", []):
        name = "defaults." + row["id"]
        if name in result.desired or name not in records or not catalog.enabled(row, previous):
            continue
        env = mise.parse(catalog.template(row["template"]).decode()).get("env", {})
        for key, value in env.items():
            if ("env", key) in tracked and isinstance(value, str) and "{" not in value:
                old.setdefault(key, value)
    return old


def plan_defaults(result, artifact, target, record, reset, departing):
    snapshot = result.snapshots["mise.toml"]
    assert not isinstance(snapshot, str)
    text = (snapshot or b"").decode()
    if reset and target:
        if not any(c.operation == "reset-defaults" for c in result.changes):
            content = mise.effective_defaults(result.desired.values())
            result.changes.append(Change(artifact, None, content, "reset-defaults"))
    elif target and not record:
        if any(change.artifact is target for change in result.changes):
            return
        assert isinstance(target.content, bytes)
        content = mise.missing_defaults(text, target.content)
        operation = "create" if content else "adopt"
        if departing:
            current = mise.parse(text).get("env", {})
            incoming = mise.parse(target.content.decode()).get("env", {})
            switched = {
                key: incoming[key]
                for key, old in departing.items()
                if current.get(key) == old and key in incoming and incoming[key] != old
            }
            if switched:
                content = mise.reset_defaults(
                    content.decode(), tomlkit.dumps({"env": switched}).encode()
                ).encode()
                operation = "reset-defaults"
                for key in switched:
                    departing.pop(key)
        result.changes.append(
            Change(artifact, None, content, operation, reason="Seed missing user settings")
        )
    elif not target and record:
        result.changes.append(Change(artifact, None, None, "forget"))


def plan(
    root: Path,
    catalog: Catalog,
    selected: list[str],
    document: dict,
    *,
    reset: bool = False,
    config_snapshot: bytes | None | Literal[False] = False,
    reclaim_mise: frozenset[str] = frozenset(),
) -> Plan:
    root = root.resolve()
    selected = catalog.resolve(selected)
    result = Plan(root, deepcopy(document), selected)
    result.snapshots[CONFIG] = (
        read_file(root / CONFIG) if config_snapshot is False else config_snapshot
    )
    if result.snapshots[CONFIG] is None and not reset and catalog.version:
        result.box_version = catalog.version
        if catalog.required_migration:
            result.document["migrated_box_version"] = catalog.required_migration
    records = result.document.get("state", {}).get("artifacts", {})
    excluded = set(document.get("selection", {}).get("excluded", []))
    desired = catalog.render(selected)
    if any(artifact.directory_var for artifact in desired.values()):
        snapshot = read_file(root / "mise.toml")
        result.snapshots["mise.toml"] = snapshot
        if not reset:
            snapshot = desktop_directory(result, snapshot, desired)
        desired = resolve_file_directories(root, desired, snapshot)
    result.desired = desired
    if reset and any(artifact.template is not None for artifact in desired.values()):
        from kitflow.check import validation_policy

        result.validation = validation_policy(catalog, desired)
    result.retiring_mise = {
        identity
        for identity, record in records.items()
        if record.get("kind") in {"task", "env"} and identity not in desired
    }
    candidates = plan_candidates(catalog, records, desired, reset=reset)
    desired_paths = {
        item.path for item in desired.values() if item.kind in {"file", "symlink", "block"}
    }
    excluded_paths = scope_exclusions(result, candidates, excluded)
    departing = departing_environment(catalog, result, records) if not reset else {}
    mise_data = None
    spans = {}
    for identity, artifact in candidates.items():
        if identity not in desired and artifact.path in desired_paths:
            # A replacement ID now owns this path. Retire only the previous record.
            result.changes.append(Change(artifact, None, None, "forget"))
            continue
        if reset and artifact.is_dotenv:
            continue
        if is_excluded(artifact, excluded, excluded_paths) and (
            not reset or artifact.kind in {"task", "env"}
        ):
            continue
        if identity in {"gpui-starter", "gpui-component-starter"}:
            # A starter is never an update or reset target, even after manual deletion.
            if reset or result.snapshots[CONFIG] is not None or not artifact.directory_var:
                continue
            starter = safe_path(root, artifact.path, allow_link=True)
            package = starter.parent.parent / "Cargo.toml"
            if starter.parent.exists() or os.path.lexists(package):
                continue
            result.snapshots[package.relative_to(root).as_posix()] = None
        if artifact.is_dotenv:
            path = safe_path(root, artifact.path, allow_link=True)
            if (
                identity in desired
                and identity not in records
                and not (path.exists() or path.is_symlink())
            ):
                result.snapshots[artifact.path] = None
                result.changes.append(
                    Change(replace(artifact, once=True), None, artifact.content, "create")
                )
            continue
        path = safe_path(root, artifact.path, allow_link=artifact.kind in {"file", "symlink"})
        if artifact.path not in result.snapshots:
            result.snapshots[artifact.path] = read_entry(path)
        current_file = result.snapshots[artifact.path]
        current = current_file
        record = records.get(identity)
        target = desired.get(identity)
        if artifact.kind == "block":
            assert not isinstance(current_file, str)
            owned = file_blocks.span(current_file) if current_file is not None else None
            if owned is None and (current_file is not None or record):
                result.changes.append(
                    Change(
                        artifact,
                        None,
                        None,
                        "detach",
                        reason="Missing or damaged KitFlow markers; file left unchanged",
                    )
                )
                continue
            current = owned[2] if owned else None
        if artifact.kind == "defaults":
            plan_defaults(result, artifact, target, record, reset, departing)
            continue
        if artifact.kind in {"task", "env"}:
            assert not isinstance(current_file, str)
            text = (current_file or b"").decode()
            if mise_data is None:
                mise_data = mise.parse(text)
                spans = mise.blocks(text)
            span = spans.get(identity)
            if span:
                mise.validate_span(text, artifact, span)
                current = span[2].encode()
            else:
                current = None
                if target and identity in reclaim_mise:
                    if mise.collision(mise_data, artifact):
                        result.changes.append(
                            Change(
                                artifact,
                                mise.unmanaged_content(text, artifact),
                                target.content,
                                "reclaim",
                                reason="Restore KitFlow management",
                            )
                        )
                        continue
                    record = None
                if record or mise.collision(mise_data, artifact):
                    result.changes.append(
                        Change(
                            artifact,
                            None,
                            None,
                            "detach",
                            reason="User-owned mise entry or removed markers",
                        )
                    )
                    continue
        plan_file_change(result, artifact, target, path, current, record, reset=reset)
    removed_components = set(document.get("selection", {}).get("components", [])) - set(selected)
    if not reset and (removed_components or result.retiring_mise):
        active_keys = set()
        for artifact in desired.values():
            if artifact.kind == "defaults":
                assert isinstance(artifact.content, bytes)
                active_keys.update(mise.setting_keys(mise.parse(artifact.content.decode())))
            elif artifact.kind == "env":
                active_keys.add(("env", artifact.key))
        seeded_keys = map(tuple, document.get("state", {}).get("seeded_mise_keys", []))
        obsolete = tuple(
            sorted(
                key
                for key in seeded_keys
                if not any(
                    key[: len(active)] == active or active[: len(key)] == key
                    for active in active_keys
                )
            )
        )
        if obsolete:
            if "mise.toml" not in result.snapshots:
                result.snapshots["mise.toml"] = read_file(root / "mise.toml")
            artifact = Artifact("defaults.cleanup", "mise.toml", b"", True, "defaults")
            result.changes.append(
                Change(
                    artifact,
                    None,
                    None,
                    "cleanup-settings",
                    reason=tr("Remove if departing mise entries are removed: ")
                    + ", ".join(".".join(key) for key in obsolete),
                    setting_keys=obsolete,
                )
            )
    return result


def render_writes(result: Plan):
    """Render selected changes and track only settings added by KitFlow."""
    writes: dict[str, bytes | str | None] = {}
    state = result.document.get("state", {})
    seeded_keys = set(map(tuple, state.get("seeded_mise_keys", [])))
    snapshot = result.snapshots.get("mise.toml")
    assert not isinstance(snapshot, str)
    original = (snapshot or b"").decode()
    text = original
    edits: list[tuple[Artifact, bytes | None]] = []
    retained_mise = {
        change.decision
        for change in result.changes
        if change.artifact.id in result.retiring_mise
        and (change.decision in {"skip", "keep"} or change.operation == "detach")
    }
    for change in result.changes:
        if change.decision in {"skip", "keep"} or change.operation in {"detach", "forget", "adopt"}:
            continue
        artifact = change.artifact
        if artifact.kind in {"file", "symlink"}:
            writes[artifact.path] = change.after
        elif artifact.kind == "block":
            before = result.snapshots.get(artifact.path)
            assert not isinstance(before, str)
            assert not isinstance(change.after, str)
            writes[artifact.path] = file_blocks.replace(before, change.after)
        elif artifact.kind in {"task", "env"} and change.operation != "reclaim":
            assert not isinstance(change.after, str)
            edits.append((artifact, change.after))
        else:
            # Defaults and ownership changes must see all preceding edits.
            text = mise.replace_many(text, edits)
            edits.clear()
            if change.operation == "cleanup-settings":
                if retained_mise != {"skip"}:
                    seeded_keys.difference_update(change.setting_keys)
                if retained_mise:
                    continue
            if artifact.kind == "defaults":
                before_keys = mise.setting_keys(mise.parse(text))
                text = update_mise(text, change)
                seeded_keys.update(mise.setting_keys(mise.parse(text)) - before_keys)
            else:
                text = update_mise(text, change)
    text = mise.replace_many(text, edits)
    if text != original:
        mise.parse(text)
        writes["mise.toml"] = text.encode()
    return writes, seeded_keys


def preview_files(result: Plan) -> dict[str, tuple[bytes | str | None, bytes | str | None]]:
    """Render the exact selected-file candidates without writing anything."""
    after, _ = render_writes(result)
    return {
        name: (result.snapshots.get(name), content)
        for name, content in after.items()
        if result.snapshots.get(name) != content
    }


def update_mise(text: str, change: Change) -> str:
    assert isinstance(change.after, bytes) or change.after is None
    if change.operation == "reclaim":
        assert change.after is not None
        return mise.reclaim(text, change.artifact, change.after)
    if change.artifact.kind == "defaults":
        if change.operation == "cleanup-settings":
            return mise.remove_defaults(text, change.setting_keys)
        assert change.after is not None
        if change.operation == "reset-defaults":
            return mise.reset_defaults(text, change.after)
        return mise.add_defaults(text, change.after)
    return mise.replace(text, change.artifact, change.after)


def atomic_write(path: Path, content: bytes | str, mode: int | None = None):
    descriptor, temporary = tempfile.mkstemp(prefix=".kitflow-", dir=path.parent)
    try:
        if isinstance(content, str):
            os.close(descriptor)
            Path(temporary).unlink()
            os.symlink(content, temporary)
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            default_mode = 0o600 if path.name == ".env" else 0o644
            os.chmod(temporary, mode if mode is not None else default_mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply(result: Plan, source: dict):
    with project_lock(result.root):
        return _apply(result, source)


def project_lock(root: Path):
    return directory_lock(root, tr("Another KitFlow command is updating this project"))


def project_state(result: Plan, source: dict, seeded_keys):
    document = deepcopy(result.document)
    document["schema"] = 1
    selection = document.setdefault("selection", {})
    selection["components"] = result.selected
    excluded = set(selection.get("excluded", []))
    state = document.setdefault("state", {})
    excluded_paths = set(state.get("excluded_paths", []))
    records = state.setdefault("artifacts", {})
    document["source"] = source
    for change in result.changes:
        artifact = change.artifact
        if change.decision == "skip":
            continue
        if change.operation == "cleanup-settings" or artifact.id in {
            "gpui-starter",
            "gpui-component-starter",
        }:
            continue
        if change.decision == "keep" or change.operation == "detach":
            excluded.add(artifact.exclusion_key)
            if artifact.kind in {"file", "symlink", "block"}:
                excluded_paths.add(artifact.path)
            records.pop(artifact.id, None)
            continue
        if change.operation == "forget":
            records.pop(artifact.id, None)
            continue
        excluded_paths.discard(artifact.path)
        if not any(PurePosixPath(path).name == artifact.exclusion_key for path in excluded_paths):
            excluded.discard(artifact.exclusion_key)
        if change.after is None:
            records.pop(artifact.id, None)
        else:
            records[artifact.id] = {
                "path": artifact.path,
                "kind": artifact.kind,
                "key": artifact.key,
                "sha256": digest(
                    change.after if change.state_baseline is None else change.state_baseline
                ),
                "once": artifact.once,
            }
    selection["excluded"] = sorted(excluded)
    if excluded_paths or "excluded_paths" in state:
        state["excluded_paths"] = sorted(excluded_paths)
    if result.box_version is not None and all(
        change.decision != "skip" for change in result.changes
    ):
        document["box_version"] = result.box_version
    if seeded_keys or "seeded_mise_keys" in state:
        state["seeded_mise_keys"] = [list(key) for key in sorted(seeded_keys)]
    return tomlkit.dumps(document).encode()


def _apply(result: Plan, source: dict):
    if any(change.decision == "pending" for change in result.changes):
        raise KitFlowError(
            tr("Resolve conflicts before applying; --yes does not overwrite conflicts")
        )
    writes, seeded_keys = render_writes(result)
    config = project_state(result, source, seeded_keys)
    if config != result.snapshots.get(CONFIG):
        writes[CONFIG] = config
    for name, before in result.snapshots.items():
        path = (
            result.root / CONFIG
            if name == CONFIG
            else safe_path(result.root, name, allow_link=name != "mise.toml")
        )
        if read_entry(path) != before:
            raise KitFlowError(
                tr("{value0} changed after planning; run the command again", value0=name)
            )
    from kitflow.history import backup

    with backup(result.root, result.snapshots, writes):
        write_files(result.root, result.snapshots, writes)
    return sum(
        name != CONFIG and result.snapshots.get(name) != after for name, after in writes.items()
    )


class RollbackError(KitFlowError):
    def __init__(self, cause, failures):
        self.failed_paths = set(failures)
        details = ", ".join(f"{name}: {error}" for name, error in failures.items())
        super().__init__(
            tr("Write failed ({cause}). Could not restore: {details}", cause=cause, details=details)
        )


def write_files(root, snapshots, writes, restore_modes=None):
    changed = []
    directories = []
    modes = {}
    try:
        for name, content in writes.items():
            path = (
                root / CONFIG
                if name == CONFIG
                else safe_path(root, name, allow_link=name != "mise.toml")
            )
            missing = []
            parent = path.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                parent.mkdir()
                directories.append(parent)
            modes[name] = (
                path.stat().st_mode & 0o777 if not path.is_symlink() and path.exists() else None
            )
            if content is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, content, (restore_modes or modes)[name])
            changed.append(name)
    except BaseException as cause:
        failures = {}
        for name in reversed(changed):
            try:
                path = root / name
                before = snapshots.get(name)
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, before, modes[name])
            except Exception as error:
                failures[name] = error
        for directory in reversed(directories):
            try:
                directory.rmdir()
            except OSError as error:
                failures[str(directory.relative_to(root))] = error
        if failures:
            raise RollbackError(cause, failures) from cause
        raise

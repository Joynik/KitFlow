"""Validate project selections, ownership records and schema before planning."""

import re
from pathlib import Path

import tomlkit

from kitflow import mise
from kitflow.catalog import KitFlowError, known_fields, safe_path
from kitflow.i18n import tr

CONFIG = "kitflow.toml"


def parse_config(root: Path, content: bytes | None) -> dict:
    if content is None:
        return {"schema": 1, "selection": {"components": [], "excluded": []}, "state": {}}
    try:
        document = tomlkit.parse(content.decode())
        known_fields(
            document,
            {"schema", "box_version", "migrated_box_version", "selection", "source", "state"},
            "project",
        )
        schema = document.get("schema")
        if not isinstance(schema, int) or isinstance(schema, bool) or schema != 1:
            raise KitFlowError(tr("Unsupported kitflow.toml schema"))
        for name in ("box_version", "migrated_box_version"):
            version = document.get(name, 0)
            if not isinstance(version, int) or isinstance(version, bool) or version < 0:
                raise KitFlowError(tr("{value0} must be a nonnegative integer", value0=name))
        selection = document["selection"]
        known_fields(selection, {"components", "excluded"}, "selection")
        for name in ("components", "excluded"):
            value = selection.get(name, [])
            if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                raise KitFlowError(tr("selection.{value1} must be an array", value1=name))
            if len(value) != len(set(value)):
                raise KitFlowError(tr("selection.{value1} contains duplicate IDs", value1=name))
        selection.setdefault("components", [])
        for section in ("source", "state"):
            if not isinstance(document.get(section, {}), dict):
                raise KitFlowError(tr("{value0} must be a table", value0=section))
        state = document.get("state", {})
        known_fields(state, {"artifacts", "seeded_mise_keys", "excluded_paths"}, "state")
        excluded_paths = state.get("excluded_paths", [])
        if not isinstance(excluded_paths, list) or any(
            not isinstance(path, str) for path in excluded_paths
        ):
            raise KitFlowError(tr("Invalid state.excluded_paths"))
        for path in excluded_paths:
            safe_path(root, path, allow_link=True)
        records = state.get("artifacts", {})
        seeded = state.get("seeded_mise_keys", [])
        if not isinstance(seeded, list) or any(
            not isinstance(key, list)
            or len(key) < 2
            or key[0] not in mise.DEFAULT_SECTIONS
            or any(not isinstance(part, str) for part in key)
            for key in seeded
        ):
            raise KitFlowError(tr("Invalid state.seeded_mise_keys"))
        if not isinstance(records, dict):
            raise KitFlowError(tr("state.artifacts must be a table"))
        for identity, record in records.items():
            known_fields(
                record, {"path", "kind", "key", "sha256", "once"}, f"state.artifacts.{identity}"
            )
            if not isinstance(record.get("path"), str):
                raise KitFlowError(tr("Invalid state record: {value1}", value1=identity))
            kind = record.get("kind", "file")
            if kind not in {"file", "symlink", "block", "task", "env", "defaults"}:
                raise KitFlowError(tr("Invalid artifact kind: {value1}", value1=identity))
            if kind in {"task", "env", "defaults"} and record["path"] != "mise.toml":
                raise KitFlowError(tr("Task and environment state must target mise.toml"))
            if kind in {"file", "symlink", "block"} and record["path"] == "mise.toml":
                raise KitFlowError(tr("mise.toml cannot be managed as a whole file"))
            if not isinstance(record.get("key"), str):
                raise KitFlowError(tr("Invalid key in state record: {value1}", value1=identity))
            checksum = record.get("sha256")
            if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
                raise KitFlowError(tr("Invalid sha256 in state record: {value1}", value1=identity))
            if "once" in record and not isinstance(record["once"], bool):
                raise KitFlowError(tr("Invalid once in state record: {value1}", value1=identity))
            safe_path(root, record["path"], allow_link=kind in {"file", "symlink", "block"})
        for value in document.get("source", {}).values():
            if not isinstance(value, str):
                raise KitFlowError(tr("Source settings must be strings"))
        return document
    except (ValueError, KeyError, TypeError) as error:
        raise KitFlowError(tr("Invalid kitflow.toml: {value1}", value1=error)) from error

"""Combine standard definitions with explicit user overrides."""

import re
import tomllib
from pathlib import Path

from kitflow.catalog import CURRENT_SCHEMA, KitFlowError, safe_path
from kitflow.i18n import tr

SECTIONS = ("components", "files", "tasks", "env", "defaults", "steps")


def read_data(root: Path) -> dict:
    path = safe_path(root, "kitflow-box.toml", allow_link=True)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if type(data.get("schema")) is not int or data["schema"] != CURRENT_SCHEMA:
        raise KitFlowError(
            tr(
                "{path}: unsupported catalog schema. Use schema {current} and explicit IDs.",
                path=path,
                current=CURRENT_SCHEMA,
            )
        )
    return data


def rows_by_id(data: dict, section: str) -> dict[str, dict]:
    rows = data.get(section, [])
    if not isinstance(rows, list):
        raise KitFlowError(tr("{value0} must be an array of tables", value0=section))
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise KitFlowError(tr("{value0} entries must be tables", value0=section))
        identity = row.get("id")
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", identity):
            raise KitFlowError(tr("Invalid {value1} ID: {value3}", value1=section, value3=identity))
        if identity in result:
            raise KitFlowError(
                tr("Duplicate {value1} ID: {value3}", value1=section, value3=identity)
            )
        result[identity] = row
    return result


def disabled_ids(data: dict) -> dict[str, list[str]]:
    disabled = data.get("disabled", {})
    if not isinstance(disabled, dict) or set(disabled) - set(SECTIONS):
        raise KitFlowError(tr("disabled accepts components, files, tasks, env, defaults and steps"))
    for section, values in disabled.items():
        if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
            raise KitFlowError(tr("disabled.{value1} must be an array of IDs", value1=section))
        if len(values) != len(set(values)):
            raise KitFlowError(tr("disabled.{value1} contains duplicate IDs", value1=section))
    return disabled


def load_data(root: Path, standard: Path | None) -> tuple[dict, list[tuple[Path, dict]]]:
    sources = []
    if standard is not None:
        sources.append((standard, read_data(standard)))
    sources.append((root, read_data(root)))
    combined = {"schema": CURRENT_SCHEMA}
    disabled = {}
    for _, data in sources:
        for section, values in disabled_ids(data).items():
            disabled.setdefault(section, set()).update(values)
    for section in SECTIONS:
        rows = {}
        for _, data in sources:
            rows.update(rows_by_id(data, section))
        for identity in disabled.get(section, set()):
            if identity not in rows:
                raise KitFlowError(
                    tr("Unknown disabled {value1} ID: {value3}", value1=section, value3=identity)
                )
            del rows[identity]
        combined[section] = list(rows.values())
    combined["disabled"] = {key: sorted(values) for key, values in disabled.items()}
    return combined, sources

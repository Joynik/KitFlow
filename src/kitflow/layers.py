"""Combine standard definitions with explicit user overrides."""

import re
import tomllib
from pathlib import Path

from kitflow.catalog import KitFlowError, safe_path
from kitflow.i18n import tr

SECTIONS = ("components", "files", "tasks", "env", "defaults", "steps")


def read_data(root: Path) -> dict:
    path = safe_path(root, "kitflow-box.toml", allow_link=True)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if type(data.get("schema")) is not int or data["schema"] not in {1, 2, 3, 4}:
        raise KitFlowError(
            tr("{value0}: unsupported catalog schema; expected 1, 2, 3 or 4", value0=path)
        )
    # Old profile exclusions no longer affect component-based project selections.
    if data["schema"] < 3 and isinstance(data.get("disabled"), dict):
        data["disabled"].pop("profiles", None)
    return data


def rows_by_id(data: dict, section: str) -> dict[str, dict]:
    rows = data.get(section, [])
    if not isinstance(rows, list):
        raise KitFlowError(tr("{value0} must be an array of tables", value0=section))
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise KitFlowError(tr("{value0} entries must be tables", value0=section))
        # Legacy task fragments remain addressable by their template stem.
        identity = row.get("id")
        if identity is None and section == "tasks":
            identity = Path(row.get("template", "")).stem
        if identity is None and section == "env":
            identity = row.get("name")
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
    combined = {"schema": max(data["schema"] for _, data in sources)}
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

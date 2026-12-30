"""Read-only diagnostics and provenance for a resolved project plan."""

import difflib
import json
import os
import shutil
import sys

from kitflow import history
from kitflow.box_layout import validate_box_links
from kitflow.catalog import KitFlowError
from kitflow.check import configuration_issues
from kitflow.engine import is_excluded
from kitflow.i18n import tr
from kitflow.settings import prefs


def emit(data):
    sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")


def diff_text(content: bytes | str | None) -> str:
    if isinstance(content, str):
        return f"{tr('symlink')} -> {content}\n"
    return (content or b"").decode(errors="replace")


def difference(change):
    artifact = change.artifact
    if artifact.kind == "block" or artifact.is_dotenv:
        return ""
    return "".join(
        difflib.unified_diff(
            diff_text(change.before).splitlines(keepends=True),
            diff_text(change.after).splitlines(keepends=True),
            fromfile=f"current/{artifact.path}",
            tofile=f"catalog/{artifact.path}",
        )
    )


def report_plan(result, catalog, with_diff):
    changes = []
    for change in result.changes:
        row = {
            "id": change.artifact.id,
            "path": change.artifact.path,
            "operation": change.operation,
            "conflict": change.conflict,
            "kind": change.artifact.kind,
        }
        if with_diff:
            row["diff"] = difference(change)
        changes.append(row)
    emit(
        {
            "project": str(result.root),
            "components": list(result.selected),
            "box_version": catalog.version,
            "project_version": result.document.get("box_version", 0),
            "changes": changes,
        }
    )


def contributors(catalog, item, chosen):
    """Report active rules, including layered templates, in composition order."""
    for section, prefix in (
        ("files", ""),
        ("tasks", "task."),
        ("env", "env."),
        ("defaults", "defaults."),
    ):
        for row in catalog.data.get(section, []):
            key = row["name"] if section in {"tasks", "env"} else row["id"]
            if prefix + key != item.id.partition("/")[0] or not catalog.enabled(row, chosen):
                continue
            yield row
            for part in [*row.get("fragments", []), *row.get("additions", [])]:
                if catalog.enabled(part, chosen):
                    yield part
            if row.get("mise_defaults"):
                for source in [*catalog.data["defaults"], *catalog.data["env"]]:
                    if catalog.enabled(source, chosen):
                        yield source


def explain(catalog, result, target, console):
    matches = [a for a in result.desired.values() if target in (a.id, a.path)]
    if not matches:
        raise KitFlowError(tr("No matching file or block: {target}", target=target))
    excluded = set(result.document["selection"].get("excluded", []))
    paths = set(result.document.get("state", {}).get("excluded_paths", []))
    changes = {c.artifact.id: c for c in result.changes}
    chosen = set(result.selected)
    for item in matches:
        change = changes.get(item.id)
        user = (
            item.is_dotenv
            or is_excluded(item, excluded, paths)
            or (change and change.operation == "detach")
        )
        owner = (
            tr("User")
            if user
            else tr("Creation-only")
            if item.once
            else tr("Partial")
            if item.kind == "block"
            else "KitFlow"
        )
        status = (
            tr("Conflict")
            if change and change.conflict
            else tr(change.operation if change else "unchanged")
        )
        console.print(f"{item.path} · {item.id} · {owner} · {status}", markup=False)
        for row in contributors(catalog, item, chosen):
            conditions = [
                *row.get("when", []),
                *(x for x in row.get("when_any", []) if x in chosen),
            ]
            sources = [
                catalog.source_path(row[key], allow_link=True)
                for key in ("preamble", "template")
                if key in row
            ]
            if item.template and "/" in item.id:
                sources = [item.template]
            parts = [row.get("id", ""), ", ".join(conditions), *(str(path) for path in sources)]
            console.print("  └─ " + " · ".join(filter(None, parts)), markup=False)


TOOLS = {
    "python": ("uv",),
    "dart": ("dart",),
    "flutter": ("flutter",),
    "rust": ("cargo",),
    "swift": ("swift",),
    "bun": ("bun",),
    "vscode-extension": ("npm",),
    "sqlite": ("sqlite3",),
    "postgresql": ("psql", "pg_dump"),
    **{name: (name,) for name in ("ruff", "ty", "mypy", "rumdl", "swiftlint", "docker")},
}


def project_tools(root, components, variables, issues):
    def check_path(base, key):
        value = variables.get(key, ".")
        if not isinstance(value, str) or "{" in value or "$" in value:
            return None
        path = base / value
        if not path.is_dir():
            issues.append((path, tr("Project directory does not exist: {value1}", value1=key)))
            return None
        return path

    if "python" in components and (project := check_path(root, "project_root")):
        check_path(project, "python_source")
    if "dart" in components and (package := check_path(root, "dart_directory")):
        manifest = package / "pubspec.yaml"
        if not manifest.is_file():
            issues.append((manifest, tr("Set vars.dart_directory to the folder with pubspec.yaml")))
    for key in ("javascript_directory", "rust_directory", "swift_directory"):
        if key in variables:
            check_path(root, key)

    for component in components:
        if component == "gpui":
            yield "rustc"
            if sys.platform == "darwin":
                yield from ("xcodebuild", "xcrun", "plutil", "codesign")
            elif sys.platform.startswith(("linux", "freebsd")):
                yield "pkg-config"
        if component == "sqlite" and variables.get("sqlite_mode") == "remote":
            continue
        if (
            component in ("postgresql", "sqlite")
            and variables.get("database_execution_mode") == "docker"
        ):
            yield "docker"
        elif component == "swift" and variables.get("swift_backend") == "xcode":
            yield "xcodebuild"
        else:
            yield from TOOLS.get(component, ())


def doctor(box, root, console):
    tools = {"mise"}

    def inspect_tools(components, variables, problems):
        tools.update(project_tools(root, components, variables, problems))

    issues: list[tuple[object, str]] = [
        *configuration_issues(box, root, inspect_project=inspect_tools)
    ]
    try:
        validate_box_links(box)
        if not os.access(root, os.R_OK | os.W_OK | os.X_OK):
            issues.append((root, tr("Check directory permissions")))
        folder = history.directory(root)
        if prefs["backup.enabled"]:
            parent = next(p for p in (folder, *folder.parents) if p.exists())
            if (
                not folder.is_absolute()
                or folder.resolve().is_relative_to(root)
                or not parent.is_dir()
                or not os.access(parent, os.W_OK | os.X_OK)
            ):
                issues.append((folder, tr("Invalid backup path")))
        entries = history.entries(root)
        console.print(f"{tr('History')}: {folder} · {len(entries)}", markup=False)
        for path in entries:
            try:
                history.read_snapshot(root, path)
            except KitFlowError, OSError:
                issues.append((path, tr("Invalid backup")))
    except (KitFlowError, OSError) as error:
        issues.append((root, str(error)))
    for tool in sorted(tools):
        location = shutil.which(tool)
        if location:
            console.print(f"{tool} · {location}", markup=False)
        else:
            issues.append((tool, tr("Missing from PATH")))
    return issues

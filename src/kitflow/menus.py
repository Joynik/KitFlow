"""Interactive menus. Decisions are returned to the same guarded project planner."""

from copy import deepcopy
from datetime import datetime
from pathlib import Path

from kitflow import history
from kitflow.catalog import KitFlowError, safe_path
from kitflow.engine import CONFIG, Change, is_excluded, plan, read_entry, resolve_file_directories
from kitflow.i18n import tr
from kitflow.settings import prefs


def description(title, details):
    return tr(title) + "\n  " + tr(details)


def version_label(previous, current):
    return f"{previous} → {current}" if previous != current else str(current)


def update_options():
    return [
        ("files", description("Update project", "Update managed files and resolve conflicts.")),
        (
            "review",
            description("Choose changes manually", "Compare files and select individual edits."),
        ),
        ("setup", description("Change setup", "Add or remove project components.")),
        ("ownership", description("Manage files", "Choose what KitFlow manages.")),
        ("exit", tr("Exit")),
    ]


def summary(result):
    counts = {}
    for change in result.changes:
        key = change.decision if change.decision in ("skip", "keep") else change.operation
        counts[key] = counts.get(key, 0) + 1
    parts = [f"{tr(key)} {count}" for key, count in counts.items()]
    conflicts = sum(c.conflict and c.decision == "pending" for c in result.changes)
    if conflicts:
        parts.append(f"{tr('Conflicts')} {conflicts}")
    if prefs["update.show_unchanged"]:
        paths = {c.artifact.path for c in result.changes}
        unchanged = set(result.snapshots) - paths - {"kitflow.toml"}
        parts.append(f"{tr('Unchanged')} {len(unchanged)}")
    return " · ".join(parts) or tr("No files need updating.")


def origins(catalog):
    sources = {}
    for row in catalog.data.get("files", []):
        for identity, _, source in catalog.file_templates(row):
            if source is None:
                continue
            standard = catalog.standard
            if standard and source.is_relative_to(standard):
                sources[identity] = (f"standard/{source.relative_to(standard)}", None)
            elif standard and source.is_relative_to(catalog.root):
                name = str(source.relative_to(catalog.root))
                alternate = safe_path(standard, name, allow_link=True)
                sources[identity] = (
                    f"personal/{name}",
                    alternate if alternate.is_file() or alternate.is_symlink() else None,
                )
            else:
                sources[identity] = (str(source), None)
    return sources


class FileRows(list):
    """Keep filter and cursor state while opening nested file actions."""

    def __init__(self):
        super().__init__()
        self.filter_index = 0
        self.term = ""
        self.scroll = 0
        self.details = {}


def manage(result, catalog, choose, compare):
    from kitflow.tui import Comparison

    document = result.document
    excluded = set(document["selection"].get("excluded", []))
    paths = set(document.get("state", {}).get("excluded_paths", []))
    artifacts = catalog.render(result.selected)
    if any(a.directory_var for a in artifacts.values()):
        artifacts = resolve_file_directories(
            result.root, artifacts, result.snapshots.get("mise.toml")
        )
    sources = origins(catalog)
    options = FileRows()
    changes = {c.artifact.id: c for c in result.changes}
    detached = {key for key, c in changes.items() if c.operation == "detach"}
    for key, item in artifacts.items():
        if item.kind == "defaults" or item.path == ".env":
            continue
        owned = key in detached or is_excluded(item, excluded, paths)
        state = (
            "User"
            if owned
            else "Creation-only"
            if item.once
            else "Partial"
            if item.kind == "block"
            else "KitFlow"
        )
        change = changes.get(key)
        status = (
            "Conflict"
            if change and change.conflict
            else change.operation
            if change
            else "unchanged"
        )
        component = item.key or key
        origin = sources.get(key, ("", None))[0]
        options.append((key, item.path))
        options.details[key] = (component, state, status, origin)
    if not options:
        return None
    selected = options[0][0]
    while True:
        selected = choose(tr("Manage files"), options, selected)
        if selected is None:
            return None
        item = artifacts[selected]
        owned = selected in detached or is_excluded(item, excluded, paths)
        origin, alternate = sources.get(selected, ("", None))
        actions = []
        if item.kind in ("file", "symlink"):
            actions.append(
                (
                    "compare",
                    description(
                        "Project vs. Box",
                        "Compare the project file with the version KitFlow would apply.",
                    ),
                )
            )
        if alternate:
            actions.append(
                (
                    "standard",
                    description(
                        "Personal vs. standard Box",
                        "Compare the personal template with the standard template. The project file is not included.",
                    ),
                )
            )
        if not item.once and selected not in detached:
            toggle = "Restore KitFlow management" if owned else "Keep as user-owned"
            hint = (
                "Return this artifact to KitFlow. Review differences before applying."
                if owned
                else "Stop managing this item until you return it in Manage files."
            )
            actions.append(("toggle", description(toggle, hint)))
        action = "back"
        heading = f"{tr('Manage files')} › {item.path} › {selected}"
        while True:
            action = choose(heading + "\n" + origin, actions + [("back", tr("Back"))], action)
            if action == "compare":
                path = safe_path(result.root, item.path, allow_link=True)
                Comparison(heading, read_entry(path), item.content).run()
            elif action == "standard" and alternate:
                Comparison(heading, item.content, read_entry(alternate), standard=True).run()
            elif action == "toggle":
                candidate = ownership_plan(result, catalog, item, owned)
                title = (
                    heading
                    + " › "
                    + tr("Restore KitFlow management" if owned else "Keep as user-owned")
                )
                if owned:
                    for change in candidate.changes:
                        if item.kind != "block":
                            compare(title, change)
                        change.decision = "apply"
                if (
                    choose(title, [("apply", tr("Apply plan")), ("cancel", tr("Cancel"))], "cancel")
                    == "apply"
                ):
                    return candidate
            else:
                break


def ownership_plan(result, catalog, item, resume):
    """Keep the preview intact when a user cancels the confirmation."""
    if not resume:
        result = deepcopy(result)
        result.changes = [Change(item, None, None, "detach", decision="keep")]
        return result
    document = deepcopy(result.document)
    paths = set(document.get("state", {}).get("excluded_paths", []))
    paths.discard(item.path)
    excluded = set(document["selection"].get("excluded", []))
    if not any(Path(p).name == item.exclusion_key for p in paths):
        excluded.discard(item.exclusion_key)
    document["selection"]["excluded"] = sorted(excluded)
    document.setdefault("state", {})["excluded_paths"] = sorted(paths)
    candidate = plan(
        result.root,
        catalog,
        result.selected,
        document,
        config_snapshot=result.snapshots[CONFIG],
        reclaim_mise=frozenset({item.id}),
    )
    candidate.changes = [c for c in candidate.changes if c.artifact.id == item.id]
    candidate.retiring_mise.clear()
    if any(c.operation == "detach" for c in candidate.changes):
        raise KitFlowError(tr("Restore the missing KitFlow markers first"))
    return candidate


def show_history(root, undo, choose, console, interactive):
    from kitflow.tui import Comparison

    paths = history.entries(root)
    if not paths:
        console.print(tr("No backups."))
        return 0
    options = []
    for path in paths:
        stamp = datetime.fromtimestamp(int(path.stem) / 1e9).strftime("%Y-%m-%d %H:%M:%S")
        items, _, _ = history.read_snapshot(root, path)
        options.append((path.name, f"{stamp} · {tr('Files')}: {len(items)}"))
    if not interactive:
        if undo:
            raise KitFlowError(tr("Run interactively to restore files"))
        for _, label in options:
            console.print(label)
        return 0
    selected = paths[0].name
    while True:
        if not undo:
            selected = choose(tr("History"), options + [("exit", tr("Back"))], selected)
            if selected in (None, "exit"):
                return 0
        path = next(p for p in paths if p.name == selected)
        preview = path.read_bytes()
        _, writes, _ = history.read_snapshot(root, path)
        actions = [(f"file:{name}", name) for name in writes]
        if path == paths[0]:
            actions.append(("restore", tr("Undo latest change")))
        answer = actions[0][0]
        while True:
            answer = choose(
                tr("History") + " › " + tr("Compare"), actions + [("exit", tr("Back"))], answer
            )
            if answer in (None, "exit"):
                break
            if answer == "restore":
                if (
                    choose(
                        tr("Undo latest change") + "?",
                        [("restore", tr("Restore")), ("exit", tr("Cancel"))],
                        "exit",
                    )
                    == "restore"
                ):
                    history.restore(root, path, preview)
                    console.print(tr("Configuration saved."))
                    return 0
                continue
            name = answer.removeprefix("file:")
            Comparison(name, read_entry(root / name), writes[name]).run()
        if undo:
            return 0


def inspect_plan(result, choose):
    from kitflow.tui import Comparison

    options = []
    for i, change in enumerate(result.changes):
        item = change.artifact
        label = change.operation if change.decision == "apply" else change.decision
        options.append((str(i), f"{tr(label)}  ·  {item.path}  ·  {item.id}"))
    selected = "back"
    while True:
        selected = choose(tr("Not saved yet"), options + [("back", tr("Back"))], selected)
        if selected in (None, "back"):
            return
        change = result.changes[int(selected)]
        if change.artifact.kind == "block" or change.artifact.path == ".env":
            continue
        Comparison(change.artifact.path, change.before, change.after).run()

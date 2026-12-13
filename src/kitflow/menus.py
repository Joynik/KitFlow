"""Interactive menus. Decisions are returned to the same guarded project planner."""

from datetime import datetime
from pathlib import Path

from kitflow import history
from kitflow.catalog import KitFlowError, safe_path
from kitflow.engine import Change, is_excluded, read_entry, resolve_file_directories
from kitflow.i18n import tr
from kitflow.settings import prefs


def description(title, details):
    return tr(title) + "\n  " + tr(details)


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


def manage(result, catalog, choose):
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
    options = []
    detached = {c.artifact.id for c in result.changes if c.operation == "detach"}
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
        change = next((c for c in result.changes if c.artifact.id == key), None)
        status = tr(
            "Conflict"
            if change and change.conflict
            else change.operation
            if change
            else "unchanged"
        )
        options.append((key, f"{item.path}  ·  {key}  ·  {tr(state)}  ·  {status}"))
    if not options:
        return None
    selected = options[0][0]
    while True:
        selected = choose(tr("Manage files"), options + [("!back", tr("Back"))], selected)
        if selected in (None, "!back"):
            return None
        item = artifacts[selected]
        owned = selected in detached or is_excluded(item, excluded, paths)
        origin, alternate = sources.get(selected, ("", None))
        actions = []
        if item.kind in ("file", "symlink"):
            actions.append(("compare", tr("Compare")))
        if alternate:
            actions.append(("standard", tr("Compare with standard")))
        if not item.once and selected not in detached:
            actions.append(("toggle", tr("Resume management" if owned else "Keep as user-owned")))
        action = choose(
            f"{item.path} · {selected}\n{origin}", actions + [("back", tr("Back"))], "back"
        )
        if action == "compare":
            path = safe_path(result.root, item.path, allow_link=True)
            Comparison(item.path, read_entry(path), item.content).run()
        if action == "standard" and alternate:
            Comparison(origin, item.content, read_entry(alternate), standard=True).run()
        if action != "toggle":
            continue
        if owned:
            paths.discard(item.path)
            if not any(Path(p).name == item.exclusion_key for p in paths):
                excluded.discard(item.exclusion_key)
            document["selection"]["excluded"] = sorted(excluded)
            document.setdefault("state", {})["excluded_paths"] = sorted(paths)
            return item, True
        result.changes = [Change(item, None, None, "detach", decision="keep")]
        return item, False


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
    selected = (
        paths[0].name
        if undo
        else choose(tr("History"), options + [("exit", tr("Exit"))], options[0][0])
    )
    if selected in (None, "exit"):
        return 0
    path = next(p for p in paths if p.name == selected)
    preview = path.read_bytes()
    _, writes, _ = history.read_snapshot(root, path)
    actions = [(f"file:{name}", name) for name in writes]
    if path == paths[0]:
        actions.append(("restore", tr("Undo latest change")))
    while True:
        answer = choose(
            tr("History") + " · " + tr("Compare"), actions + [("exit", tr("Exit"))], actions[0][0]
        )
        if answer in (None, "exit"):
            return 0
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
        name = answer.removeprefix("file:")
        Comparison(name, read_entry(root / name), writes[name]).run()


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

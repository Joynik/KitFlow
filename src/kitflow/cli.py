"""KitFlow command line entry point."""

import argparse
import difflib
import sys
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from kitflow import menus
from kitflow.box_layout import validate_box_links
from kitflow.box_migrations import BASELINE, plan_migrations, require_supported_migration
from kitflow.box_update import refresh_box
from kitflow.catalog import Catalog, KitFlowError
from kitflow.check import configuration_issues
from kitflow.engine import CONFIG, Plan, apply, atomic_write, parse_config, plan, read_file
from kitflow.i18n import MenuText, tr
from kitflow.settings import box_path, config_directory, load_settings, prefs
from kitflow.source import load_box, read_instructions, settings_only

console = Console(highlight=False)


class LocalParser(argparse.ArgumentParser):
    def format_usage(self):
        return super().format_usage().replace("usage: ", tr("usage: "), 1)

    def format_help(self):
        text = super().format_help().replace("usage: ", tr("usage: "), 1)
        for title in ("positional arguments", "options"):
            text = text.replace("\n" + title + ":", "\n" + tr(title) + ":")
        return text

    def error(self, message):
        if prefs["interface.language"] == "en":
            super().error(message)
        for part in (
            "argument command",
            "ambiguous option",
            "could match",
            "ignored explicit argument",
            "argument ",
            "invalid choice",
            "choose from",
            "unrecognized arguments",
            "expected one argument",
        ):
            message = message.replace(part, tr(part), 1)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {tr('Error')}: {message}\n")


def parser() -> argparse.ArgumentParser:
    result = LocalParser(description=tr("KitFlow — project standards over mise"), add_help=False)
    result.add_argument("--help", "-h", action="help", help=tr("show this help message and exit"))
    result.add_argument(
        "--version",
        "-v",
        action="version",
        help=tr("show program's version number and exit"),
        version="KitFlow 0.23.2",
    )
    result.add_argument(
        "--instruction",
        "-i",
        action="store_true",
        help=tr("Read the usage guide in the terminal (works offline)"),
    )
    result.add_argument(
        "command",
        nargs="?",
        choices=[
            "init",
            "update",
            "status",
            "diff",
            "config",
            "check",
            "refresh",
            "show",
            "settings",
            "history",
            "undo",
        ],
        help=tr("Action to perform; omit to prepare your local box"),
    )
    result.add_argument("show_kind", nargs="?", metavar="KIND", help=argparse.SUPPRESS)
    result.add_argument("show_target", nargs="?", metavar="TARGET", help=argparse.SUPPRESS)
    result.epilog = (
        tr("Commands")
        + ":\n"
        + "\n".join(
            [
                "  settings " + tr("Configure language, appearance and backups"),
                "  history " + tr("List project backups"),
                "  undo    " + tr("Review and restore the latest backup"),
                "  init    " + tr("Choose or change project components and apply the plan"),
                "  update  "
                + tr(
                    "Update project files, review individual changes, or change the project setup"
                ),
                "  status  " + tr("List pending changes without applying them"),
                "  diff    " + tr("Show proposed file differences without applying them"),
                "  config  " + tr("Show the local box location without creating it"),
                "  check   " + tr("Validate the box and connected project without changing files"),
                "  refresh " + tr("Download and replace only the standard box in standard/"),
                "  show    "
                + tr("Print generated content: show task NAME, show file PATH, show defaults"),
                "          "
                + tr("List available names with show tasks, show files or show components"),
            ]
        )
    )
    result.epilog += "\n\n" + tr(
        "Without a command, open the menu in a terminal or prepare the local Box."
    )
    result.formatter_class = argparse.RawDescriptionHelpFormatter
    result.add_argument(
        "--project",
        "-p",
        type=Path,
        default=Path.cwd(),
        help=tr("Target project directory (default: current directory)"),
    )
    result.add_argument(
        "--box", "-b", type=Path, help=tr("Use another box directory for this command only")
    )
    result.add_argument("--catalog", dest="box", type=Path, help=argparse.SUPPRESS)
    result.add_argument(
        "--components",
        "-c",
        metavar="IDS",
        help=tr("Complete component selection for init or show, e.g. python,ruff"),
    )
    result.add_argument(
        "--manage",
        "-m",
        action="append",
        default=[],
        metavar="ID",
        help=tr(
            "Let KitFlow manage an excluded file or block again; repeat for multiple IDs (init only)"
        ),
    )
    result.add_argument(
        "--yes", "-y", action="store_true", help=tr("Confirm plan; never overwrite conflicts")
    )
    return result


def choose_action(title: str, options: list[tuple[str, str]], default: str) -> str | None:
    from kitflow.tui import ActionMenu, FileBrowser

    if isinstance(options, menus.FileRows):
        return FileBrowser(options, default).run()

    return ActionMenu(title, options, default).run()


def diff_text(content: bytes | str | None) -> str:
    if isinstance(content, str):
        return f"{tr('symlink')} -> {content}\n"
    return (content or b"").decode(errors="replace")


def show_diff(change):
    if change.artifact.kind == "block" or change.artifact.path == ".env":
        return

    before = diff_text(change.before).splitlines(keepends=True)
    after = diff_text(change.after).splitlines(keepends=True)
    difference = "".join(
        difflib.unified_diff(
            before,
            after,
            fromfile=f"current/{change.artifact.path}",
            tofile=f"catalog/{change.artifact.path}",
        )
    )
    if difference:
        console.print(Syntax(difference, "diff", word_wrap=True))


def show_plan(result: Plan) -> None:
    if not result.changes:
        console.print(tr("No files need updating."))
        return
    table = Table(title="KitFlow · " + tr("Review plan"), expand=True)
    table.add_column(tr("Action"), width=12)
    table.add_column(tr("File / block"))
    table.add_column(tr("Status"))
    for change in result.changes:
        table.add_row(
            tr(change.operation),
            f"{change.artifact.path} · {change.artifact.id}",
            tr("Conflict") if change.conflict else tr(change.reason) or tr("Ready"),
        )
    console.print(table)


def brew_version() -> bytes | None:
    compiled = globals().get("__compiled__")
    if compiled is None:
        return None
    marker = Path(compiled.python_runtime_dir) / ".kitflow-homebrew"
    return marker.read_bytes() if marker.is_file() else None


def record_refresh(root: Path, version: bytes) -> None:
    try:
        atomic_write(root / ".homebrew-version", version)
    except OSError as error:
        console.print(tr("Could not record Homebrew upgrade: {error}", error=error), markup=False)


def load_for_command(args: argparse.Namespace) -> tuple[Catalog, dict]:
    check_links = args.command == "update"
    if args.box or args.command not in (None, "init", "update") or hasattr(args, "menu_action"):
        return load_box(args.box, check_links=check_links)
    version = brew_version()
    root = box_path()
    if (
        not prefs["update.auto_refresh_box"]
        or not version
        or root.is_symlink()
        or (root / "standard").is_symlink()
    ):
        return load_box(None, check_links=check_links)
    stamp = root / ".homebrew-version"
    if stamp.is_file() and not stamp.is_symlink() and stamp.read_bytes() == version:
        return load_box(None, check_links=check_links)
    if root.exists() and not settings_only(root):
        console.print(tr("Homebrew updated KitFlow. Refreshing the standard Box…"))
        try:
            refresh_box(root, lambda *_: True)
        except (KitFlowError, OSError, UnicodeError) as error:
            console.print(
                tr(
                    "Box refresh failed: {error}. Using local Box. Retry with kitflow refresh.",
                    error=error,
                ),
                style="yellow",
                markup=False,
            )
            return load_box(None, check_links=check_links)
    result = load_box(None, check_links=check_links)
    record_refresh(root, version)
    return result


def interactive_menu(args: argparse.Namespace) -> int:
    """Rebuild the plan after each action, including after settings and Box changes."""
    from kitflow.tui import Report

    root = args.project.resolve()
    selected = None
    notice = ""
    catalog, _ = load_for_command(args)
    while True:
        snapshot = read_file(root / CONFIG)
        connected = snapshot is not None
        if args.command and not connected:
            raise KitFlowError(tr("Run kitflow init first"))
        title = f"KitFlow · {root.name} · Box "
        options: list[tuple[str, str]] = []
        if connected:
            document = parse_config(root, snapshot)
            applied = document.get("box_version", 0)
            title += menus.version_label(applied, catalog.version)
            try:
                preview = plan(
                    root,
                    catalog,
                    document["selection"]["components"],
                    document,
                    config_snapshot=snapshot,
                )
            except KitFlowError as error:
                title += "\n" + str(error)
                options = [("setup", tr("Change setup"))]
            else:
                pending = bool(
                    preview.changes
                    or applied < catalog.version
                    or catalog.required_migration
                    > max(BASELINE, document.get("migrated_box_version", 0))
                )
                options = menus.update_options()[:-1]
                if not pending:
                    options[0] = (
                        "current",
                        options[0][1].splitlines()[0] + " · " + tr("Project is up to date"),
                    )
                elif prefs["update.show_summary"]:
                    title += "\n" + menus.summary(preview)
                    if any(c.conflict for c in preview.changes):
                        title += " · " + tr("Local changes")
        else:
            title += str(catalog.version)
            options.append(
                ("init", menus.description("Set up project", "Add or remove project components."))
            )
        if not args.command:
            if connected:
                options.append(("history", menus.description("History", "List project backups")))
            if not args.box:
                options.append(
                    (
                        "refresh",
                        menus.description(
                            "Refresh standard Box",
                            "Download templates from GitHub without changing the project.",
                        ),
                    )
                )
            options.extend(
                [
                    (
                        "settings",
                        menus.description("Settings", "Configure language, appearance and backups"),
                    ),
                    (
                        "check",
                        menus.description(
                            "Check configuration",
                            "Check the Box and project without making changes.",
                        ),
                    ),
                    ("help", menus.description("Help", "Read the offline guide.")),
                ]
            )
        options.append(("exit", menus.description("Exit", "Close KitFlow.")))
        keys = [key for key, _ in options if key != "current"]
        selected = choose_action(
            title + ("\n" + notice if notice else ""),
            options,
            selected if selected and selected in keys else keys[0],
        )
        if not selected or selected == "exit":
            return 0
        if selected.startswith("redraw:"):
            selected = selected.removeprefix("redraw:")
            notice = ""
            continue
        notice = ""
        if selected == "help":
            Report(tr("Help"), read_instructions(args.box)).run()
            continue
        child = argparse.Namespace(**vars(args))
        child.command = (
            "update" if selected in ("ownership", "review", "files", "setup") else selected
        )
        child.menu_action = selected
        if selected in ("history", "settings"):
            child.box = None
        try:
            with console.capture() as capture:
                status = run(child)
            output = Text.from_ansi(capture.get()).plain.strip()
            if selected == "refresh":
                catalog, _ = load_box(args.box)
                notice = output.replace("\n", " ")
                continue
            if selected == "check" or status:
                Report(tr("Check configuration"), output).run()
            elif output:
                notice = output.splitlines()[-1]
        except (KitFlowError, OSError, UnicodeError) as error:
            Report(tr("Error"), str(error)).run()


def run(args: argparse.Namespace) -> int:
    if args.command == "show":
        from kitflow.preview import preview

        if args.instruction or args.manage or args.yes:
            raise KitFlowError(tr("show accepts --box, --project and --components"))
        root = args.project.resolve()
        box = args.box.resolve() if args.box else box_path()
        content = preview(root, box, args.components, args.show_kind, args.show_target)
        sys.stdout.buffer.write(content)
        return 0
    if args.show_kind is not None:
        raise KitFlowError(tr("Extra arguments are only supported by show"))
    if args.command in ("settings", "history", "undo"):
        if args.instruction or args.components is not None or args.manage or args.yes or args.box:
            raise KitFlowError(tr("Unexpected command options"))
        if args.command == "settings":
            from kitflow.tui import SettingsApp

            if not sys.stdin.isatty():
                raise KitFlowError(tr("Run settings interactively"))
            SettingsApp().run()
            return 0
        return menus.show_history(
            args.project.resolve(),
            args.command == "undo",
            choose_action,
            console,
            sys.stdin.isatty(),
        )
    if args.command == "refresh":
        if args.instruction or args.components is not None or args.manage:
            raise KitFlowError(tr("refresh does not accept project actions"))
        destination = args.box.absolute() if args.box else box_path()

        count = refresh_box(destination, lambda *_: True)
        catalog = Catalog(destination)
        if not args.box and (version := brew_version()):
            record_refresh(destination, version)
        console.print(f"{tr('Standard Box version')}: {catalog.version}")
        console.print(
            tr(
                "Standard box files changed: {count}. User overrides and projects were preserved.",
                count=count,
            )
        )
        return 0
    if args.instruction:
        if args.command or args.components is not None or args.manage or args.yes:
            raise KitFlowError(tr("Use --instruction without a command or project actions"))
        console.print(Markdown(read_instructions(args.box)))
        return 0
    if args.command == "check":
        if args.components is not None or args.manage or args.yes:
            raise KitFlowError(tr("check accepts --box and --project, without project actions"))
        box = args.box.resolve() if args.box else box_path()
        root = args.project.resolve()
        console.print(f"{tr('Checking box')}: {box}", markup=False)
        connected = (root / CONFIG).exists() or (root / CONFIG).is_symlink()
        console.print(
            f"{tr('Checking project')}: {root}"
            if connected
            else tr("Project has no kitflow.toml; project checks skipped."),
            markup=False,
        )
        issues = configuration_issues(box, root)
        for path, message in issues:
            console.print(f"{path}: {message}", style="red", markup=False)
        if issues:
            console.print(tr("Check failed: {count} issue(s).", count=len(issues)), style="red")
            return 2
        console.print(tr("Configuration checks passed."), style="green")
        return 0
    if args.command == "config":
        if args.box or args.components is not None or args.manage or args.yes:
            raise KitFlowError(
                tr("config displays the user configuration location; it accepts no options")
            )
        console.print(f"{tr('Configuration')}: {config_directory()}", markup=False)
        console.print(f"{tr('Local box')}: {box_path()}", markup=False)
        return 0
    if args.command is None:
        if args.components is not None or args.manage or args.yes:
            raise KitFlowError(tr("Use init to select project components or apply a plan"))
        if sys.stdin.isatty() and sys.stdout.isatty():
            return interactive_menu(args)
        catalog, _ = load_for_command(args)
        console.print(
            tr("Box ready: {path} (version {version})", path=catalog.root, version=catalog.version),
            markup=False,
        )
        console.print(
            tr("Run kitflow refresh to refresh standard/. Run kitflow init in a project.")
        )
        return 0
    return run_project(args)


def project_inputs(args: argparse.Namespace) -> tuple[Path, bytes | None]:
    root = args.project.resolve()
    if not root.is_dir():
        raise KitFlowError(tr("Project directory does not exist: {value1}", value1=root))
    if root == config_directory().resolve() and args.command in ("init", "update"):
        raise KitFlowError(tr("Project commands cannot target the KitFlow settings directory"))
    config_snapshot = read_file(root / CONFIG)
    exists = config_snapshot is not None
    command = args.command
    if command != "init" and not exists:
        raise KitFlowError(tr("Run kitflow init first"))
    if args.components is not None and command != "init":
        raise KitFlowError(tr("--components is available only for init"))
    if args.manage and command != "init":
        raise KitFlowError(tr("--manage is available only for init"))
    if (
        command == "init"
        and args.components is None
        and not args.manage
        and (not sys.stdin.isatty() or args.yes)
    ):
        raise KitFlowError(tr("Use --components for non-interactive init"))
    return root, config_snapshot


def run_project(args: argparse.Namespace) -> int:
    root, config_snapshot = project_inputs(args)
    exists = config_snapshot is not None
    command = args.command
    if (
        command == "update"
        and not args.yes
        and sys.stdin.isatty()
        and sys.stdout.isatty()
        and not hasattr(args, "menu_action")
    ):
        return interactive_menu(args)
    document = parse_config(root, config_snapshot)
    catalog, source = load_for_command(args)
    if command in {"init", "update"}:
        require_supported_migration(catalog.required_migration)
    applied_version = document.get("box_version", 0)
    cancelled = tr("Cancelled. No files were changed.")
    if command in {"init", "update"} and exists:
        if catalog.version and catalog.version < applied_version:
            raise KitFlowError(
                tr("Project uses Box {value1}; refresh the local Box first", value1=applied_version)
            )
        previous = document.get("migrated_box_version", 0)
        migration = plan_migrations(root, document, config_snapshot, catalog.required_migration)
        if migration is not None:
            target = migration.document["migrated_box_version"]
            console.print(f"{tr('Box migration')}: {previous} → {target}")
            console.print(
                tr("Requires confirmation. The migration remains applied if you exit later.")
            )
            if migration.changes:
                show_plan(migration)
            if not args.yes:
                if not sys.stdin.isatty():
                    raise KitFlowError(tr("Use --yes to confirm a non-interactive Box migration"))
                if (
                    choose_action(
                        "Apply Box migration?",
                        [("apply", "Apply migration"), ("cancel", "Cancel")],
                        "cancel",
                    )
                    != "apply"
                ):
                    console.print(tr("Cancelled. No files were changed."))
                    return 0
            validate_box_links(args.box or box_path())
            apply(migration, source)
            config_snapshot = read_file(root / CONFIG)
            document = parse_config(root, config_snapshot)
            console.print(tr("Box migration applied."))
            cancelled = tr("Cancelled. The Box migration remains applied.")
    if command == "update" and catalog.version > applied_version:
        console.print(f"{tr('Project Box')}: {applied_version} → {catalog.version}")
    action = "files"
    if command == "update" and not args.yes and sys.stdin.isatty():
        action = getattr(args, "menu_action", None)
        if action is None or action == "ownership":
            preview_plan = plan(
                root,
                catalog,
                document["selection"]["components"],
                document,
                config_snapshot=config_snapshot,
            )
        if action is None:
            title = f"{tr('Update project')} · {root.name} · Box {menus.version_label(applied_version, catalog.version)}"
            if prefs["update.show_summary"]:
                title += "\n" + menus.summary(preview_plan)
            action = choose_action(title, menus.update_options(), "files")
        if action == "ownership":

            def compare(title, change):
                if hasattr(args, "menu_action"):
                    from kitflow.tui import Comparison

                    Comparison(title, change.before, change.after).run()
                else:
                    show_diff(change)

            candidate = menus.manage(preview_plan, catalog, choose_action, compare)
            if candidate is not None:
                validate_box_links(args.box or box_path())
                apply(candidate, source)
                console.print(tr("Configuration saved."))
            return 0
        if action in (None, "exit"):
            console.print(cancelled)
            return 0
    if action == "review":
        return review_changes(args, root, catalog, document, config_snapshot, source, cancelled)
    configure = (
        command == "init" and args.components is None and not args.manage
    ) or action == "setup"
    result = configure_project(args, root, catalog, document, config_snapshot, configure)
    if result is None:
        console.print(cancelled)
        return 0
    if catalog.version and command in {"init", "update"}:
        result.box_version = catalog.version
    console.print(f"{tr('Project')}: {root}", markup=False)
    console.print(f"Box: {catalog.root}", markup=False)
    show_plan(result)
    if command == "diff":
        for change in result.changes:
            show_diff(change)
        return 1 if result.changes else 0
    if command == "status":
        return 1 if result.changes else 0
    if command == "update" and not configure and not result.changes:
        validate_box_links(args.box or box_path())
        apply(result, source)
        return 0
    status = resolve_conflicts(args, result, document, catalog)
    if status is not None:
        return status
    if not args.yes and not confirm_plan(result, interactive=hasattr(args, "menu_action")):
        console.print(cancelled)
        return 0
    if command == "update":
        validate_box_links(args.box or box_path())
    count = apply(result, source)
    if hasattr(args, "menu_action") and count:
        console.print(tr("Updated files: {count}", count=count))
    else:
        console.print(tr("Configuration saved."), style="green")
    return 0


def configure_project(
    args: argparse.Namespace,
    root: Path,
    catalog: Catalog,
    document: dict,
    config_snapshot: bytes | None,
    configure: bool,
) -> Plan | None:
    command = args.command
    selection = document["selection"]
    selected = list(selection.get("components", []))
    excluded = list(selection.get("excluded", []))
    previously_excluded = set(excluded)
    if args.manage:
        unknown = set(args.manage) - set(excluded)
        if unknown:
            raise KitFlowError(tr("Not excluded: {value1}", value1=", ".join(sorted(unknown))))
        excluded = [x for x in excluded if x not in args.manage]
    if command == "init" and args.components is not None:
        selected = [x.strip() for x in args.components.split(",") if x.strip()]
    if configure:
        from kitflow.tui import Configurator

        wizard = Configurator(catalog, selected, excluded, existing=config_snapshot is not None)
        wizard.project = root.name

        def preview_selection(chosen):
            from copy import deepcopy

            preview_document = deepcopy(document)
            preview_document["selection"]["excluded"] = sorted(wizard.model.excluded)
            return menus.summary(
                plan(
                    root,
                    catalog,
                    chosen,
                    preview_document,
                    config_snapshot=config_snapshot,
                    reclaim_mise=frozenset(previously_excluded - wizard.model.excluded),
                )
            )

        wizard.plan_summary = preview_selection
        chosen = wizard.run()
        if chosen is None:
            return None
        selected, excluded = chosen.components, chosen.excluded
    selection["excluded"] = excluded
    return plan(
        root,
        catalog,
        selected,
        document,
        config_snapshot=config_snapshot,
        reclaim_mise=frozenset(previously_excluded.difference(excluded)),
    )


def review_changes(
    args: argparse.Namespace,
    root: Path,
    catalog: Catalog,
    document: dict,
    config_snapshot: bytes | None,
    source: dict,
    cancelled: str,
) -> int:
    from kitflow.reset import reset_files, select_reset
    from kitflow.tui import ResetFiles

    result = plan(
        root,
        catalog,
        document["selection"]["components"],
        document,
        reset=True,
        config_snapshot=config_snapshot,
    )
    candidates = reset_files(result)
    if not candidates:
        console.print(tr("No file changes to review."))
        return 0
    review = ResetFiles(candidates)
    review.origins = menus.origins(catalog)
    selected_files = review.run()
    if not selected_files:
        console.print(cancelled)
        return 0
    select_reset(result, candidates, selected_files)
    if args.command == "update":
        validate_box_links(args.box or box_path())
    apply(result, source)
    console.print(f"{tr('Files updated')}: {len(selected_files)}.")
    return 0


def resolve_conflicts(
    args: argparse.Namespace, result: Plan, document: dict, catalog: Catalog
) -> int | None:
    origins = None
    for change in result.changes:
        if not change.conflict:
            continue
        if args.yes or not sys.stdin.isatty():
            show_diff(change)
            console.print(tr("Conflicts remain. Run interactively; no files were changed."))
            return 2
        from kitflow.tui import ConflictView

        if origins is None:
            origins = menus.origins(catalog)
        origin, alternate = origins.get(change.artifact.id, ("", None))
        view = ConflictView(
            change.artifact.path + (" · " + origin if origin else ""),
            diff_text(change.before) or tr("(empty file)"),
            tr("(file removed)")
            if change.after is None
            else diff_text(change.after) or tr("(empty file)"),
            deleting=change.after is None,
        )
        view.skip_transfers = args.command == "init" and change.artifact.id not in document.get(
            "state", {}
        ).get("artifacts", {})
        view.alternate = alternate
        answer = view.run()
        if answer in (None, "quit"):
            return 0
        change.decision = {"replace": "apply", "skip": "skip", "keep": "keep"}[answer]
        if view.skip_transfers and answer == "skip":
            change.decision = "keep"
    return None


def confirm_plan(result: Plan, *, interactive: bool) -> bool:
    if not sys.stdin.isatty():
        raise KitFlowError(tr("Use --yes to confirm a non-interactive plan"))
    reclaimed = [change for change in result.changes if change.operation == "reclaim"]
    actions = [("apply", "Apply plan"), ("cancel", "Cancel")]
    if reclaimed:
        actions.insert(1, ("review", "Review returned mise blocks"))
    if result.changes:
        actions.append(("inspect", "Inspect plan"))
    title = MenuText(
        lambda: (
            tr("Apply this plan?")
            + ("\n" + menus.summary(result) if prefs["update.show_summary"] else "")
        )
    )
    answer = choose_action(title, actions, "cancel")
    while answer == "inspect":
        menus.inspect_plan(result, choose_action)
        answer = choose_action(title, actions, "cancel")
    if answer == "review":
        for change in reclaimed:
            if interactive:
                from kitflow.tui import Comparison

                Comparison(change.artifact.id, change.before, change.after).run()
            else:
                console.print(change.artifact.id, markup=False)
                show_diff(change)
        answer = choose_action(
            title, [(key, label) for key, label in actions if key in {"apply", "cancel"}], "cancel"
        )
    return answer == "apply"


def main() -> int:
    try:
        load_settings()
        return run(parser().parse_intermixed_args())
    except (KitFlowError, OSError, UnicodeError) as error:
        console.print(f"{tr('Error')}: {tr(str(error))}", style="red", markup=False)
        return 2
    except KeyboardInterrupt, EOFError:
        console.print(tr("Cancelled."))
        return 130

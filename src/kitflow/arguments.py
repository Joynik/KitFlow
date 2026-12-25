"""Command line options and localized usage."""

import argparse
from pathlib import Path

from kitflow.i18n import tr
from kitflow.settings import prefs


class LocalParser(argparse.ArgumentParser):
    def format_usage(self):
        return super().format_usage().replace("usage: ", tr("usage: "), 1)

    def format_help(self):
        text = super().format_help().replace("usage: ", tr("usage: "), 1)
        for title in ("positional arguments", "options"):
            text = text.replace("\n" + title + ":", "\n" + tr(title) + ":")
        return text

    def error(self, message):
        import sys

        if "--json" in sys.argv[1:]:
            from kitflow.inspection import emit

            emit({"error": message})
            self.exit(2)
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
        version="KitFlow 0.25.1",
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
            "profile",
            "why",
            "doctor",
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
                "  why FILE        " + tr("Explain a generated file or mise block"),
                "  doctor          " + tr("Inspect tools, paths and backups"),
                "  profile list, profile save NAME, profile apply NAME\n                  "
                + tr("List, save or apply a selection profile"),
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
    result.add_argument(
        "--dry-run", action="store_true", help=tr("Preview changes without applying them")
    )
    result.add_argument(
        "--json", action="store_true", help=tr("Print status, diff or check as JSON")
    )
    result.add_argument(
        "--rollback", action="store_true", help=tr("Restore the previous standard Box")
    )
    return result

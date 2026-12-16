"""Public terminal screens and project menus."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Label,
    ListItem,
    ListView,
    Static,
)

from kitflow.comparisons import Comparison, ConflictView, ResetFiles
from kitflow.controls import CONTROLS_CSS, Find, LocalFooter, Preferences
from kitflow.i18n import menu_text, tr
from kitflow.navigator import Configurator, Selection
from kitflow.settings import prefs
from kitflow.terminal import Components, KitFlowApp, SettingsApp

__all__ = [
    "ActionMenu",
    "Comparison",
    "Components",
    "Configurator",
    "ConflictView",
    "FileBrowser",
    "Preferences",
    "Report",
    "ResetFiles",
    "Selection",
    "SettingsApp",
]


class Report(KitFlowApp[None]):
    HELP = "Scroll to read. Esc returns to the menu."
    CSS = """
    Screen {align: center middle;}
    #report {width: 94%; height: 92%; border: round $accent; padding: 1 2;}
    """
    BINDINGS = [
        Binding("left", "close", "Back", priority=True),
        Binding("escape", "close", show=False),
    ]

    def __init__(self, title, content):
        super().__init__()
        self.heading = title
        self.content = content

    def compose(self) -> ComposeResult:
        with Vertical(id="report"):
            yield Static(self.heading, markup=False)
            with VerticalScroll():
                yield Static(self.content, markup=False)
        yield LocalFooter()

    def action_close(self) -> None:
        self.exit()


class FileBrowser(KitFlowApp[str | None]):
    SEARCHABLE = True
    CSS = (
        CONTROLS_CSS
        + """
    Screen {align: center middle;}
    #browser {width: 96%; height: 95%; border: round $accent; padding: 0 1;}
    #filetable {height: 1fr;}
    #origin {height: auto; max-height: 3;}
    #browser Button {height: 3;}
    """
    )
    BINDINGS = [
        Binding("left", "back", "Back", priority=True),
        Binding("escape", "back", show=False),
        Binding("tab", "filter", "Filter", priority=True),
    ]
    HELP = "Enter opens file actions. Tab changes the filter. Use / to search and submit an empty search to clear it."
    filters = ("All files", "Changes", "Conflicts", "KitFlow", "User")

    def __init__(self, rows, selected):
        super().__init__()
        self.rows = rows
        self.selected = selected
        self.visible_keys = []
        self.paths = dict(rows)
        self.layout_width = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="browser"):
            yield Static("", id="heading", markup=False)
            yield DataTable(id="filetable", cursor_type="row", zebra_stripes=True)
            yield Static("", id="origin", markup=False)
            yield Button(tr("Back"), id="back")
        yield LocalFooter()

    def on_mount(self) -> None:
        self.populate()
        self.query_one(DataTable).focus()

    async def preferences_saved(self, saved: bool | None) -> None:
        await super().preferences_saved(saved)
        if saved:
            self.populate()

    def on_resize(self, event: Resize) -> None:
        if (
            self.layout_width
            and event.size.width != self.layout_width
            and not isinstance(self.screen, ModalScreen)
        ):
            self.rows.scroll = self.query_one(DataTable).scroll_y
            self.populate(event.size.width)

    def populate(self, width=None):
        table = self.query_one(DataTable)
        self.layout_width = width or self.size.width
        headers = [Text(tr(name)) for name in ("File", "Component", "Management", "Status")]
        widths = [label.cell_len for label in headers]
        cells = []
        term = self.rows.term.casefold()
        self.visible_keys = []
        for key, path in self.rows:
            component, owner, status, origin = self.rows.details[key]
            if not (
                True,
                status != "unchanged",
                status == "Conflict",
                owner != "User",
                owner == "User",
            )[self.rows.filter_index]:
                continue
            if (
                term
                and term
                not in " ".join([key, path, component, origin, tr(owner), tr(status)]).casefold()
            ):
                continue
            style = (
                "bold red" if status == "Conflict" else "yellow" if status != "unchanged" else "dim"
            )
            if key.startswith("task."):
                component = tr("Task") + " · " + component
            elif key.startswith("env."):
                component = tr("Variable") + " · " + component
            row = (Text(path), Text(component), Text(tr(owner)), Text(tr(status), style=style))
            for index, cell in enumerate(row):
                widths[index] = max(widths[index], cell.cell_len)
            cells.append(row)
            self.visible_keys.append(key)

        # Set final widths before the first paint. DataTable otherwise measures rows on idle.
        # Reserve the browser border, padding, scrollbar and two spaces per column.
        available = int(self.layout_width * 0.96) - 14 - sum(widths[2:])
        if sum(widths[:2]) > available:
            widths[0] = max(
                headers[0].cell_len, min(widths[0], max(available // 2, available - widths[1]))
            )
            widths[1] = max(headers[1].cell_len, min(widths[1], available - widths[0]))
        with self.batch_update():
            table.clear(columns=True)
            for label, width in zip(headers, widths, strict=True):
                table.add_column(label, width=width)
            for key, row in zip(self.visible_keys, cells, strict=True):
                for index in (0, 1):
                    row[index].truncate(widths[index], overflow="ellipsis")
                table.add_row(*row, key=key)
        heading = f"KitFlow › {tr('Manage files')} · {tr(self.filters[self.rows.filter_index])} ({len(self.visible_keys)})"
        if self.rows.term:
            heading += " · /" + self.rows.term
        self.query_one("#heading", Static).update(heading)
        if self.selected in self.visible_keys:
            table.move_cursor(row=self.visible_keys.index(self.selected), animate=False)
            self.call_after_refresh(table.scroll_to, y=self.rows.scroll, animate=False)
        self.show_origin()

    @on(DataTable.RowHighlighted)
    def show_origin(self) -> None:
        index = self.query_one(DataTable).cursor_row
        text = tr("No matches")
        if index < len(self.visible_keys):
            self.selected = self.visible_keys[index]
            _, owner, _, origin = self.rows.details[self.selected]
            text = self.paths[self.selected] + "   ID · " + self.selected
            if origin:
                text += "   " + tr("Source") + " · " + origin
            if owner == "Partial":
                text += "\n" + tr("KitFlow manages only the marked block.")
        self.query_one("#origin", Static).update(text)

    def action_filter(self) -> None:
        self.rows.filter_index = (self.rows.filter_index + 1) % len(self.filters)
        self.rows.scroll = 0
        self.selected = None
        self.populate()

    def action_find_item(self) -> None:
        def search(term):
            if term is not None:
                self.rows.term = term
                self.rows.scroll = 0
                self.selected = None
                self.populate()

        self.push_screen(Find(), search)

    @on(DataTable.RowSelected)
    def select_row(self, event):
        self.rows.scroll = self.query_one(DataTable).scroll_y
        self.exit(str(event.row_key.value))

    @on(Button.Pressed, "#back")
    async def action_back(self) -> None:
        self.exit(None)


class ActionList(ListView):
    """Fit the action rows to the space left by the title and hints."""

    def on_resize(self, event: Resize) -> None:
        self.fit_rows(event.size.height)

    def fit_rows(self, height: int) -> None:
        count = len(self.children)
        padded = height >= 3 * count
        spaced = not padded and height >= 2 * count - 1
        self.set_class(padded, "padded")
        self.set_class(spaced, "spaced")
        self.set_class(padded and height >= 3 * count + len(self.query(".section")), "grouped")


class ActionMenu(KitFlowApp[str | None]):
    SEARCHABLE = True

    def guide_text(self) -> str:
        index = self.query_one("#actions", ListView).index or 0
        text = (
            self.options[index][1]
            + "\n"
            + (
                tr("↑/↓ Choose · Enter Select · Esc Exit")
                if self.root_menu
                else tr("↑↓ Choose · Enter Select · ←/Esc Back")
            )
        )
        return text

    async def update_labels(self, previous: str) -> None:
        self.translate_menu()
        self.query_one("#title", Static).update(self.heading)
        for widget, (_, label) in zip(self.query("#actions Label"), self.options, strict=True):
            assert isinstance(widget, Label)
            widget.update(self.option_label(label))
        if self.root_menu and previous != self.language:
            self.exit("redraw:" + self.options[self.query_one("#actions", ListView).index or 0][0])
            return
        self.show_keys()
        self.highlight()

    """Choose an action with arrows, Enter or the mouse."""

    CSS = (
        CONTROLS_CSS
        + """
    Screen { align: center middle; background: $background; color: $foreground; }
    #menu { width: 78%; height: 86%; max-width: 116; border: round $accent; padding: 1 2; }
    #menu.compact { width: 98%; height: 100%; padding: 0 1; }
    #menu.compact #title {margin-bottom: 0; max-height: 3;}
    #menu.compact #description {min-height: 2; max-height: 3;}
    #menu.history { width: 90%; height: 90%; max-width: 140; }
    #title { height: auto; max-height: 5; margin-bottom: 1; text-style: bold; }
    #actions { height: 1fr; background: transparent; }
    #actions ListItem { height: auto; background: transparent; }
    #actions ListItem Label { width: 1fr; padding: 0 1; }
    #actions ListItem:disabled Label { color: $text-muted; text-style: dim; }
    #actions ListItem.-hovered Label { background: $block-hover-background; }
    #actions ListItem.-highlight Label { background: $panel; color: $accent; text-style: bold; }
    #actions.padded ListItem Label { padding: 1; }
    #actions.spaced ListItem { margin-top: 1; }
    #actions.spaced ListItem:first-child { margin-top: 0; }
    #actions.grouped ListItem.section { border-top: solid $panel; }
    #description { height: auto; min-height: 3; max-height: 4; border-top: solid $accent; }
    #keys { height: auto; max-height: 2; color: $foreground; }
    """
    )
    BINDINGS = [
        Binding("left", "parent_menu", show=False, priority=True),
        Binding("escape", "cancel", "Exit"),
        Binding("q,й", "leave", show=False),
    ]

    def __init__(self, title: str, options: list[tuple[str, str]], default: str):
        super().__init__()
        self.source_title = title
        self.source_options = options
        self.default = default
        self.translate_menu()

    def translate_menu(self) -> None:
        self.heading = menu_text(self.source_title)
        self.options = [
            (key, label if key.startswith("file:") else menu_text(label))
            for key, label in self.source_options
        ]

    @staticmethod
    def option_label(label):
        return Text(label.partition("\n")[0])

    def action_parent_menu(self) -> None:
        if not self.root_menu:
            self.action_cancel()

    def action_leave(self) -> None:
        if self.root_menu:
            self.exit(None)

    @property
    def root_menu(self) -> bool:
        return self.heading.startswith("KitFlow · ") and any(
            key == "exit" for key, _ in self.options
        )

    def on_resize(self, event: Resize) -> None:
        if not isinstance(self.screen, ModalScreen) and self.query("#actions"):
            self.spacing()

    def spacing(self) -> None:
        self.query_one("#menu").set_class(self.size.width < 80 or self.size.height < 22, "compact")

    @on(ListView.Highlighted, "#actions")
    def highlight(self) -> None:
        index = self.query_one("#actions", ListView).index
        if index is not None:
            self.query_one("#description", Static).update(
                self.options[index][1].partition("\n")[2].strip()
            )

    def compose(self) -> ComposeResult:
        with Vertical(
            id="menu", classes="history" if self.heading.startswith(tr("History")) else ""
        ):
            yield Static(self.heading, id="title", markup=False)
            yield ActionList(
                *(
                    ListItem(
                        Label(self.option_label(label), markup=False),
                        disabled=key == "current",
                        classes="section"
                        if self.root_menu and key in {"setup", "history", "exit"}
                        else "",
                    )
                    for key, label in self.options
                ),
                id="actions",
            )
            yield Static("", id="description", markup=False)
            yield Static("", id="keys", markup=False)

    def show_keys(self) -> None:
        self.query_one("#description").display = bool(
            prefs["interface.show_description"] and any("\n" in label for _, label in self.options)
        )
        keys = self.query_one("#keys", Static)
        keys.display = bool(prefs["interface.show_hints"])
        keys.update(
            (
                tr("↑/↓ Choose · Enter Select · Esc Exit")
                if self.root_menu
                else tr("↑↓ Choose · Enter Select · ←/Esc Back")
            )
            + " · ? "
            + tr("Help")
            + " · F2 "
            + tr("Settings")
        )

    def on_mount(self) -> None:
        self.show_keys()
        actions = self.query_one(ListView)
        keys = [key for key, _ in self.options]
        fallback = next((key for key in ("cancel", "back", "exit") if key in keys), None)
        selected = self.default if self.default in keys and self.default != "current" else fallback
        actions.index = (
            keys.index(selected)
            if selected
            else next((i for i, key in enumerate(keys) if key != "current"), None)
        )
        actions.focus()
        self.spacing()
        # Reserve row padding before the first mouse hit test. Resize refines the budget.
        compact = self.query_one("#menu").has_class("compact")
        height = self.size.height - 3 if compact else int(self.size.height * 0.86) - 6
        if self.query_one("#description").display:
            height -= 3
        if self.query_one("#keys").display:
            height -= 1
        self.query_one(ActionList).fit_rows(height)

    @on(ListView.Selected)
    def select_action(self, event: ListView.Selected):
        if event.list_view.index is not None:
            key = self.options[event.list_view.index][0]
            if key != "current":
                self.exit(key)

    def action_cancel(self) -> None:
        self.exit(None)

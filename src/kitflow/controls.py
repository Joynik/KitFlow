"""Shared terminal controls, themes and settings dialogs."""

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Button, Footer, Input, Label, ListItem, ListView, Static

from kitflow.catalog import KitFlowError
from kitflow.i18n import tr
from kitflow.settings import OPTIONS, defaults, parse_settings, prefs, save_settings, settings_path

CONTROLS_CSS = """
* {
    scrollbar-color: $accent;
    scrollbar-color-hover: $accent;
    scrollbar-color-active: $accent;
    scrollbar-background: $background;
    scrollbar-background-hover: $background;
    scrollbar-background-active: $background;
    scrollbar-corner-color: $background;
    scrollbar-size: 1 1;
}
Button {
    height: 3;
    min-width: 10;
    margin-left: 1;
    padding: 0 1;
    background: $surface;
    color: $foreground;
    border: round $accent;
}
Button:hover { background: $panel; border: round $accent; }
Button:focus { border: round $accent; text-style: bold; }
Button.-primary {
    background: $panel;
    color: $accent;
    border: round $accent;
    text-style: bold;
}
Button.-primary:hover { background: $panel; }
Button.-primary:focus { border: round $accent; }
Button:disabled, Button:disabled:hover {
    background: $background;
    color: $text-muted;
    border: round $panel;
    text-style: dim;
}
Footer { background: $surface; }
Components > .selection-list--button-selected,
Components > .selection-list--button-selected-highlighted {
    color: $background; background: $accent; text-style: bold;
}
"""


ACCENTS = {
    "green": "#50fa7b",
    "blue": "#60a5fa",
    "purple": "#c084fc",
    "orange": "#fb923c",
    "cyan": "#22d3ee",
    "mono": "#dddddd",
}


def palette(values: dict) -> Theme:
    dark = values["interface.theme"] == "dark"
    key = values["interface.accent"]
    color = (
        ACCENTS[key]
        if dark
        else dict(
            zip(
                ACCENTS,
                ["#146636", "#174da0", "#732fa1", "#a44705", "#016970", "#222222"],
                strict=True,
            )
        )[key]
    )
    return Theme(
        name=f"kitflow-{key}-{dark}",
        dark=dark,
        primary=color,
        accent=color,
        background=("#111714" if key == "green" else "#14161b") if dark else "#fafafa",
        foreground="#e4eee6" if dark else "#18202a",
        surface="#232831" if dark else "#e4eaf1",
        panel="#394353" if dark else "#ccd6e2",
        variables={"block-cursor-background": "#394353" if dark else "#ccd6e2"},
    )


class LocalFooter(Footer):
    @staticmethod
    def translate_key(key):
        key.description = tr(key.description)

    def compose(self) -> ComposeResult:
        for widget in super().compose():
            if isinstance(getattr(widget, "description", None), str):
                self.translate_key(widget)
            yield widget


class Confirmation(ModalScreen[bool]):
    CSS = """
    Confirmation { align: center middle; }
    #confirm { width: 64; max-width: 96%; height: auto; border: round $accent; padding: 1; background: $background; }
    #confirm Horizontal { height: 3; }
    """
    BINDINGS = [Binding("escape", "cancel")]

    def __init__(self, names=None):
        super().__init__()
        self.names = names

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Static(
                (tr("Also disable these components?") + "\n" + self.names)
                if self.names is not None
                else tr("Discard unsaved changes?"),
                markup=False,
            )
            with Horizontal():
                yield Button(tr("Cancel"), id="reject")
                yield Button(tr("Continue"), id="accept")

    def action_cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed)
    def decide(self, event):
        event.stop()
        self.dismiss(event.button.id == "accept")


class Preferences(ModalScreen[bool]):
    CSS = """
    Preferences { align: center middle; }
    #preferences { width: 82%; min-width: 60; max-width: 100%; height: 90%; padding: 0 1; background: $background; border: round $accent; }
    #preferences ListView { height: 1fr; max-height: 100%; }
    #preferences ListItem { height: auto; padding: 0; }
    #preferences ListItem Label {width: 1fr;}
    #preferences Horizontal { height: 3; }
    #preferences Button { width: 1fr; min-width: 1; margin: 0; }
    """
    BINDINGS = [
        Binding("escape", "discard"),
        Binding("left", "cycle(-1)"),
        Binding("right", "cycle(1)"),
    ]

    def __init__(self) -> None:
        super().__init__()
        path = settings_path()
        self.snapshot = path.read_bytes() if path.exists() else None
        self.values = parse_settings(self.snapshot) if self.snapshot is not None else prefs.copy()
        self.original = self.values.copy()

    def compose(self) -> ComposeResult:
        with Vertical(id="preferences"):
            yield Label("", id="settingTitle")
            yield ListView(*(ListItem(Label("", markup=False)) for _ in OPTIONS), id="choices")
            with Horizontal():
                for key in ("defaults", "discard", "save"):
                    yield Button("", id=key)

    def on_mount(self) -> None:
        self.preview()
        self.query_one(ListView).focus()

    def preview(self) -> None:
        theme = palette(self.values)
        self.app.register_theme(theme)
        self.app.theme = theme.name
        language = prefs["interface.language"]
        prefs["interface.language"] = self.values["interface.language"]
        try:
            self.query_one("#settingTitle", Label).update(
                tr("Settings") + " · " + tr("↑↓ Select · ← → Change · Enter Change")
            )
            labels = [
                "Language",
                "Theme",
                "Accent",
                "Keyboard hints",
                "Descriptions",
                "Diff layout",
                "Line numbers",
                "Highlight words",
                "Context lines",
                "Refresh Box after Brew upgrade",
                "Show summary",
                "Show unchanged",
                "Select recommendations",
                "Backups",
                "Backup limit",
            ]
            for row, key, label in zip(self.query("ListItem Label"), OPTIONS, labels, strict=True):
                value = str(self.values[key])
                display = {"en": "English", "ru": "Русский", "uk": "Українська"}.get(
                    value, tr(value)
                )
                assert isinstance(row, Label)
                row.update(f"{tr(label):32} ‹ {display} ›")
            for button, name in zip(
                self.query(Button), ("Defaults", "Cancel", "Save"), strict=True
            ):
                button.label = tr(name)
        finally:
            prefs["interface.language"] = language

    def action_cycle(self, direction=1):
        index = self.query_one(ListView).index or 0
        key = list(OPTIONS)[index]
        choices = OPTIONS[key]
        self.values[key] = choices[(choices.index(self.values[key]) + direction) % len(choices)]
        self.preview()

    @on(ListView.Selected)
    def change(self, event):
        event.stop()
        self.action_cycle()

    def action_discard(self) -> None:
        if self.values != self.original:
            self.app.push_screen(Confirmation(), self.finish_discard)
        else:
            self.finish_discard(True)

    def finish_discard(self, confirmed):
        if not confirmed:
            return
        self.app.theme = palette(prefs).name
        self.dismiss(False)

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        if event.button.id == "save":
            try:
                if (
                    settings_path().read_bytes() if settings_path().is_file() else None
                ) != self.snapshot:
                    raise KitFlowError(tr("Settings changed on disk. Reopen settings."))
                save_settings(self.values)
            except (KitFlowError, OSError) as error:
                self.notify(str(error), severity="error")
                return
            self.dismiss(True)
        elif event.button.id == "defaults":
            self.values = defaults()
            self.preview()
        else:
            self.action_discard()


class Find(ModalScreen[str | None]):
    CSS = "Find { align: center middle; } Find Input {width: 70%;}"
    BINDINGS = [Binding("escape", "close")]

    def compose(self) -> ComposeResult:
        yield Input(placeholder=tr("Search"))

    def action_close(self) -> None:
        self.dismiss(None)

    @on(Input.Submitted)
    def submitted(self, event):
        self.dismiss(event.value)

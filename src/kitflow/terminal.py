"""Shared keyboard actions and preferences for terminal screens."""

from __future__ import annotations

from textual import on
from textual.app import App
from textual.binding import Binding
from textual.events import Mount
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Footer,
    Label,
    ListView,
    SelectionList,
)

from kitflow.catalog import KitFlowError
from kitflow.controls import Find, Preferences, palette
from kitflow.i18n import tr
from kitflow.settings import prefs


class KitFlowApp[Result](App[Result]):
    ENABLE_COMMAND_PALETTE = False
    SEARCHABLE = False
    BINDINGS = [
        Binding("question_mark", "guide", "Help"),
        Binding("f1", "guide", show=False),
        Binding("f2", "preferences", "Settings"),
        Binding("slash", "find_item", "Search"),
    ]
    HELP = "↑/↓ Choose · Enter Select · Esc Exit"

    def __init__(self) -> None:
        super().__init__()
        theme = palette(prefs)
        self.register_theme(theme)
        self.theme = theme.name
        self.language = str(prefs["interface.language"])

    @on(Mount)
    def configure_footer(self) -> None:
        for footer in self.query(Footer):
            footer.display = bool(prefs["interface.show_hints"])

    def action_guide(self) -> None:
        text = self.guide_text()
        self.notify(text, title=tr("Help"), timeout=9)

    def guide_text(self) -> str:
        return tr(self.HELP or "")

    def action_preferences(self) -> None:
        if not isinstance(self.screen, ModalScreen):
            try:
                dialog = Preferences()
            except (KitFlowError, OSError) as error:
                self.notify(str(error), severity="error")
                return
            self.push_screen(dialog, self.preferences_saved)

    async def preferences_saved(self, saved: bool | None) -> None:
        if not saved:
            return
        previous = self.language
        self.language = str(prefs["interface.language"])
        names = {
            "back": "Back",
            "cancel": "Cancel",
            "quit": "Back",
            "close": "Back",
            "review": "Review file",
            "skip": "Skip once",
            "keep": "Keep as user-owned",
        }
        for button in self.query(Button):
            if button.id in names:
                button.label = tr(names[button.id])
        for footer in self.query(Footer):
            footer.display = bool(prefs["interface.show_hints"])
            footer.refresh(recompose=True)
        await self.update_labels(previous)

    async def update_labels(self, previous: str) -> None:
        """Refresh content that belongs to a particular screen."""

    def check_action(self, action, parameters):
        if isinstance(self.screen, ModalScreen):
            return False
        if action == "find_item":
            return self.SEARCHABLE
        return super().check_action(action, parameters)

    def action_find_item(self) -> None:
        def find(term):
            if not term:
                return
            for choices in self.query(SelectionList):
                if not choices.is_on_screen:
                    continue
                for i in range(choices.option_count):
                    option = choices.get_option_at_index(i)
                    if not option.disabled and term.casefold() in str(option.prompt).casefold():
                        choices.highlighted = i
                        choices.focus()
                        return
            for menu in self.query(ListView):
                for i, label in enumerate(menu.query(Label)):
                    if not label.is_disabled and term.casefold() in str(label.content).casefold():
                        menu.index = i
                        menu.focus()
                        return
            self.notify(tr("No matches"))

        self.push_screen(Find(), find)


class SettingsApp(KitFlowApp[bool]):
    def on_mount(self) -> None:
        try:
            dialog = Preferences()
        except (KitFlowError, OSError) as error:
            self.exit(False)
            raise KitFlowError(str(error)) from error
        self.push_screen(dialog, self.exit)


class Components(SelectionList[str]):
    BINDINGS = [Binding("enter", "select", "Select", show=False)]

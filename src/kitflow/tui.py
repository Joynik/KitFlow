"""Keyboard and mouse component selector; no disk writes in the UI."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import DescendantFocus, Resize
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Input,
    Label,
    ListItem,
    ListView,
    SelectionList,
    Static,
)
from textual.widgets.selection_list import Selection as Choice

from kitflow.catalog import Catalog, KitFlowError
from kitflow.i18n import messages, tr
from kitflow.reset import Edit, ResetFile
from kitflow.settings import OPTIONS, defaults, prefs, save_settings, settings_path
from kitflow.wizard import Step, Wizard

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
    color: $foreground;
    border: round $accent;
    text-style: none;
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


def palette(values):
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

    def compose(self):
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

    def compose(self):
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

    def action_cancel(self):
        self.dismiss(False)

    @on(Button.Pressed)
    def decide(self, event):
        event.stop()
        self.dismiss(event.button.id == "accept")


class Preferences(ModalScreen[bool]):
    CSS = """
    Preferences { align: center middle; }
    #preferences { width: 82%; min-width: 62; max-width: 100%; height: 90%; padding: 0 1; background: $background; border: round $accent; }
    #preferences ListView { height: 1fr; max-height: 100%; }
    #preferences ListItem { height: 1; padding: 0; }
    #preferences Horizontal { height: 3; }
    """
    BINDINGS = [
        Binding("escape", "discard"),
        Binding("left", "cycle(-1)"),
        Binding("right", "cycle(1)"),
    ]

    def __init__(self):
        super().__init__()
        self.values = prefs.copy()
        self.snapshot = settings_path().read_bytes() if settings_path().is_file() else None

    def compose(self):
        with Vertical(id="preferences"):
            yield Label("", id="settingTitle")
            yield ListView(*(ListItem(Label("", markup=False)) for _ in OPTIONS), id="choices")
            with Horizontal():
                for key in ("defaults", "discard", "save"):
                    yield Button("", id=key)

    def on_mount(self):
        self.preview()
        self.query_one(ListView).focus()

    def preview(self):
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
                self.query(Button), ("Defaults", tr("Cancel"), "Save"), strict=True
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

    def action_discard(self):
        if self.values != prefs:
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

    def compose(self):
        yield Input(placeholder=tr("Search"))

    def action_close(self):
        self.dismiss(None)

    @on(Input.Submitted)
    def submitted(self, event):
        self.dismiss(event.value)


class KitFlowApp[Result](App[Result]):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("question_mark", "guide", "Help"),
        Binding("f1", "guide", show=False),
        Binding("f2", "preferences", "Settings"),
        Binding("slash", "find_item", "Search"),
    ]
    HELP = "↑/↓ Choose · Enter Select · Esc Exit"

    def __init__(self):
        super().__init__()
        theme = palette(prefs)
        self.register_theme(theme)
        self.theme = theme.name
        self.language = str(prefs["interface.language"])

    def on_mount(self):
        for footer in self.query(Footer):
            footer.display = bool(prefs["interface.show_hints"])

    def action_guide(self):
        text = tr(self.HELP or "")
        if isinstance(self, DiffView):
            text += "\n" + tr("N next · P previous · V layout · F5 standard · F6 context")
        if isinstance(self, ActionMenu):
            index = self.query_one("#actions", ListView).index or 0
            text = (
                self.options[index][1]
                + "\n"
                + (
                    tr("↑/↓ Choose · Enter Select · Esc Exit")
                    if self.root_menu
                    else tr("↑↓ Choose · Enter Select · Esc Back")
                )
            )
        self.notify(text, title=tr("Help"), timeout=9)

    def action_preferences(self):
        if not isinstance(self.screen, ModalScreen):
            self.push_screen(Preferences(), self.preferences_saved)

    async def preferences_saved(self, saved):
        if not saved:
            return
        previous = self.language
        self.language = str(prefs["interface.language"])
        old = {value: key for key, value in messages(previous).items()}

        def translate_label(text):
            return tr(old.get(text, text))

        for button in self.query(Button):
            button.label = translate_label(str(button.label))
        if isinstance(self, ActionMenu):
            self.options = [
                (
                    key,
                    "\n  ".join(translate_label(line.strip()) for line in label.splitlines())
                    if not key.startswith("file:")
                    else label,
                )
                for key, label in self.options
            ]
            title, sep, rest = self.heading.partition(" · ")
            self.heading = translate_label(title) + sep + rest
            self.query_one("#title", Static).update(self.heading)
            for widget, (_, label) in zip(self.query("#actions Label"), self.options, strict=True):
                assert isinstance(widget, Label)
                widget.update(self.option_label(label))
            if self.root_menu and previous != self.language:
                self.exit(
                    "redraw:" + self.options[self.query_one("#actions", ListView).index or 0][0]
                )
                return
            self.show_keys()
            self.highlight()
        if isinstance(self, DiffView):
            for label in self.query(".pane Label"):
                assert isinstance(label, Label)
                label.update(translate_label(str(label.content)))
            if isinstance(self, ConflictView):
                self.heading = tr("Resolve conflict") + " · " + self.heading.partition(" · ")[2]
                self.query_one("#title", Static).update(self.heading)
                self.query_one("#consequence", Static).update(
                    translate_label(str(self.query_one("#consequence", Static).content))
                )
            if isinstance(self, ResetFiles):
                if not self.current_file:
                    self.query_one("#title", Static).update(tr("Review and update files"))
                files = self.query_one("#files", Components)
                for i, name in enumerate(self.candidates):
                    files.replace_option_prompt_at_index(i, self.file_prompt(name))
                count = sum(map(len, self.selected.values()))
                self.query_one("#replace", Button).label = tr("Apply selected") + (
                    f" ({count})" if count else ""
                )
            self.set_layout(self.size.width)
        for footer in self.query(Footer):
            footer.display = bool(prefs["interface.show_hints"])
            footer.refresh(recompose=True)
        if isinstance(self, Configurator):
            self.query_one("#brand", Static).update(
                tr("kitflow / project setup") + " · " + self.project
            )
            self.query_one("#back", Button).label = tr("Back")
            self.query_one("#cancel", Button).label = tr("Cancel")
            await self.refresh_step(self.query_one("#components", Components).highlighted or 0)
        if isinstance(self, DiffView) and hasattr(self, "pair"):
            self.show_diff(*self.pair)

    def check_action(self, action, parameters):
        if isinstance(self.screen, ModalScreen):
            return False
        if action == "find_item":
            return isinstance(self, (ActionMenu, Configurator, ResetFiles, FileBrowser))
        return super().check_action(action, parameters)

    def action_find_item(self):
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
                    if term.casefold() in str(label.content).casefold():
                        menu.index = i
                        menu.focus()
                        return
            self.notify(tr("No matches"))

        self.push_screen(Find(), find)


class SettingsApp(KitFlowApp[bool]):
    def on_mount(self):
        self.push_screen(Preferences(), self.exit)


@dataclass
class Selection:
    components: list[str]
    excluded: list[str]


class Components(SelectionList[str]):
    BINDINGS = [Binding("enter", "select", "Select", show=False)]


class Configurator(KitFlowApp[Selection | None]):
    HELP = "Space selects. → continues. ← goes back. Ctrl+S reviews the selection."
    """Navigator: one conditional step at a time, with a persistent step list."""

    TITLE = "KitFlow"
    CSS = (
        CONTROLS_CSS
        + """
    Screen { background: $background; color: $foreground; }
    #brand { height: 3; padding: 1 3 0 3; color: $accent; }
    #body { height: 1fr; padding: 1 3; }
    #steps { width: 30; margin-right: 3; background: transparent; border-right: solid $accent; }
    #steps ListItem { height: 3; padding: 1 1 0 1; }
    #steps ListItem.-highlight { background: $panel; color: $accent; }
    #right { width: 1fr; }
    #question { height: 2; text-style: bold; }
    #hint { height: auto; max-height: 4; margin-bottom: 1; color: $foreground; }
    #components { height: 1fr; border: none; background: transparent; padding: 0; }
    #details { height: auto; max-height: 6; overflow-y: auto; color: $foreground; }
    #review { height: 1fr; overflow-y: auto; }
    #summary { height: 2; padding: 0 3; color: $foreground; }
    #buttons { height: 3; padding: 0 3; align-horizontal: right; }
    """
    )
    BINDINGS = [
        Binding("left", "previous", "Back", priority=True),
        Binding("right", "next", "Next", priority=True),
        Binding("tab", "focus_buttons", "Actions", priority=True),
        Binding("ctrl+s", "review", "Review plan"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self, catalog: Catalog, selected: list[str], excluded: list[str], *, existing=False
    ):
        super().__init__()
        self.project = ""
        self.plan_summary = None
        self.catalog = catalog
        self.model = Wizard(catalog, selected, excluded, existing=existing)
        self.original = (self.model.chosen.copy(), self.model.excluded.copy())
        self.steps = self.model.steps()
        self.position = 0
        self.refreshing = False

    @property
    def step(self) -> Step:
        return self.steps[self.position]

    def compose(self) -> ComposeResult:
        yield Static(
            tr("kitflow / project setup") + (" · " + self.project if self.project else ""),
            id="brand",
        )
        with Horizontal(id="body"):
            yield ListView(id="steps")
            with Vertical(id="right"):
                yield Static("", id="question", markup=False)
                yield Static("", id="hint", markup=False)
                yield Components(id="components")
                yield Static("", id="review", markup=False)
                yield Static("", id="details", markup=False)
        yield Static("", id="summary", markup=False)
        with Horizontal(id="buttons"):
            yield Button(tr("Cancel"), id="cancel")
            yield Button(tr("Back"), id="back")
            yield Button(tr("Next"), variant="primary", id="next")
        yield LocalFooter()

    def on_resize(self, event: Resize):
        for steps in self.query("#steps"):
            steps.display = event.size.width >= 76
        for details in self.query("#details"):
            details.styles.max_height = 3 if event.size.height < 26 else 6
        for brand in self.query("#brand"):
            brand.display = event.size.height >= 22

    async def on_mount(self):
        await self.refresh_step()
        self.query_one("#components").focus()

    async def refresh_step(self, highlighted=0):
        self.refreshing = True
        try:
            self.model.enter(self.step)
            current = self.step.id
            self.steps = self.model.steps()
            self.position = next(
                (i for i, step in enumerate(self.steps) if step.id == current),
                min(self.position, len(self.steps) - 1),
            )
            navigation = self.query_one("#steps", ListView)
            await navigation.clear()
            await navigation.extend(
                ListItem(
                    Label(
                        Text(
                            f"{'✓' if i < self.position else '›' if i == self.position else '·'} {tr(step.label)}"
                        )
                    )
                )
                for i, step in enumerate(self.steps)
            )
            navigation.index = self.position
            choices = self.query_one("#components", Components)
            with choices.prevent(SelectionList.SelectionToggled, SelectionList.SelectedChanged):
                choices.clear_options()
                if self.step.id == "ownership":
                    choices.add_options(self.ownership_choices())
                else:
                    choices.add_options(
                        (
                            Text(
                                tr(self.catalog.components[x].label)
                                + (
                                    "  · " + tr("recommended")
                                    if self.model.rows[x].get("recommended")
                                    else ""
                                )
                            ),
                            x,
                            x in self.model.chosen,
                        )
                        for x in self.model.choices(self.step)
                    )
            if choices.option_count:
                index = min(highlighted, choices.option_count - 1)
                if choices.get_option_at_index(index).disabled:
                    index += 1
                choices.highlighted = index
            reviewing = self.step.id == "review"
            choices.display = not reviewing
            self.query_one("#review").display = reviewing
            self.query_one("#details").display = not reviewing and bool(
                prefs["interface.show_description"]
            )
            self.query_one("#question", Static).update(tr(self.step.label))
            self.query_one("#hint", Static).update(
                tr(self.step.description)
                or tr(
                    "Review the selection. No files have been changed."
                    if reviewing
                    else "Enter toggles a choice. Right continues; Left goes back. All recommendations are optional."
                )
            )
            if reviewing:
                summary = self.selection_summary()
                if self.plan_summary and prefs["update.show_summary"]:
                    try:
                        summary += "\n\n" + self.plan_summary(sorted(self.model.chosen))
                    except KitFlowError as error:
                        summary += "\n\n" + str(error)
                self.query_one("#review", Static).update(summary)
            self.query_one("#summary", Static).update(
                tr(
                    "Step {n}/{total} · {count} components selected",
                    n=self.position + 1,
                    total=len(self.steps),
                    count=len(self.model.chosen),
                )
            )
            self.query_one("#back", Button).disabled = self.position == 0
            self.query_one("#next", Button).label = tr("Review files") if reviewing else tr("Next")
            self.query_one("#details", Static).update("")
        finally:
            self.refreshing = False

    def ownership_choices(self) -> list[Choice[str]]:
        excluded = self.model.excluded
        groups: dict[str, list[tuple[str, str]]] = {
            "Files": [],
            "Mise tasks": [],
            "Mise environment variables": [],
        }
        for identity in excluded:
            if identity.startswith("task."):
                groups["Mise tasks"].append((identity, identity))
            elif identity.startswith("env."):
                groups["Mise environment variables"].append((identity, identity))
            else:
                groups["Files"].append((PurePosixPath(identity).name, identity))
        return [
            choice
            for group, entries in groups.items()
            if entries
            for choice in [
                Choice(Text(tr(group), style="bold"), f"heading:{group}", disabled=True),
                *(
                    Choice(Text(label), f"restore:{identity}")
                    for label, identity in sorted(entries)
                ),
            ]
        ]

    def selection_summary(self) -> str:
        groups: dict[str, list[str]] = {}
        for identity, component in self.catalog.components.items():
            if identity in self.model.chosen:
                groups.setdefault(tr(component.category), []).append(tr(component.label))
        return "\n\n".join(f"{name}\n  {', '.join(items)}" for name, items in groups.items()) or tr(
            "No optional components selected."
        )

    @on(ListView.Selected, "#steps")
    async def choose_step(self, event: ListView.Selected):
        if self.refreshing:
            return
        target = event.list_view.index
        if target is not None:
            if target > self.position + 1:
                self.notify(tr("Use Next to review each step. You can revisit previous steps."))
                event.list_view.index = self.position
                return
            self.position = target
            await self.refresh_step()
            self.focus_current()

    def focus_current(self):
        self.query_one("#next" if self.step.id == "review" else "#components").focus()

    @on(SelectionList.SelectionHighlighted, "#components")
    def describe(self, event: SelectionList.SelectionHighlighted):
        if self.refreshing:
            return
        identity = event.selection.value
        if identity.startswith("heading:"):
            return
        if identity.startswith("restore:"):
            description = tr("Return this artifact to KitFlow. Review differences before applying.")
        else:
            component = self.catalog.components[identity]
            description = tr(component.description)
            items = [
                row.get("path", row.get("name", ""))
                for section in ("files", "tasks")
                for row in self.catalog.data.get(section, [])
                if identity in row.get("when", []) + row.get("when_any", [])
            ]
            if items:
                description += "\n" + tr("Changes") + ": " + ", ".join(dict.fromkeys(items))
            parents = [
                tr(self.catalog.components[key].label)
                for key in sorted(self.model.chosen)
                if identity in self.catalog.components[key].requires
            ]
            if parents:
                description += "\n" + tr("Required by") + ": " + ", ".join(parents)
            if component.requires:
                description += (
                    "\n"
                    + tr("Requires")
                    + ": "
                    + ", ".join(tr(self.catalog.components[x].label) for x in component.requires)
                )
        self.query_one("#details", Static).update(description)

    @on(SelectionList.SelectionToggled, "#components")
    async def toggle_component(self, event: SelectionList.SelectionToggled):
        if self.refreshing:
            return
        highlighted = self.query_one("#components", Components).highlighted or 0
        identity = event.selection.value
        if identity.startswith("restore:"):
            self.model.excluded.discard(identity.removeprefix("restore:"))
        else:
            previous = self.model.chosen.copy(), self.model.seen.copy()
            try:
                added, removed = self.model.toggle(identity)
            except KitFlowError as error:
                self.notify(str(error), severity="error")
            else:
                dependencies = added - {identity}
                dependents = removed - {identity}
                if dependencies:
                    self.notify(tr("Dependencies added") + ": " + ", ".join(sorted(dependencies)))
                if dependents:

                    async def confirm(accepted):
                        if not accepted:
                            self.model.chosen, self.model.seen = previous
                        await self.refresh_step(highlighted)
                        self.focus_current()

                    names = ", ".join(
                        tr(self.catalog.components[key].label) for key in sorted(dependents)
                    )
                    self.push_screen(Confirmation(names), confirm)
                    return
        await self.refresh_step(highlighted)
        self.focus_current()

    @on(Button.Pressed, "#back")
    async def action_previous(self):
        self.position = max(0, self.position - 1)
        await self.refresh_step()
        self.focus_current()

    @on(Button.Pressed, "#next")
    async def action_next(self):
        if self.step.id == "review":
            self.exit(
                Selection(
                    self.catalog.resolve(sorted(self.model.chosen)), sorted(self.model.excluded)
                )
            )
            return
        self.position += 1
        await self.refresh_step()
        self.focus_current()

    async def action_review(self):
        self.position = len(self.steps) - 1
        await self.refresh_step()
        self.focus_current()

    def action_focus_buttons(self):
        actions = [self.query_one(f"#{x}", Button) for x in ("next", "back", "cancel")]
        actions = [button for button in actions if not button.disabled]
        index = (
            next((i for i, button in enumerate(actions) if button is self.focused), -1) + 1
        ) % len(actions)
        actions[index].focus()

    @on(Button.Pressed, "#cancel")
    def action_cancel(self):
        if self.original != (self.model.chosen, self.model.excluded):
            self.push_screen(Confirmation(), lambda ok: self.exit(None) if ok else None)
        else:
            self.exit(None)


class Report(KitFlowApp[None]):
    HELP = "Scroll to read. Esc returns to the menu."
    CSS = """
    Screen {align: center middle;}
    #report {width: 94%; height: 92%; border: round $accent; padding: 1 2;}
    """
    BINDINGS = [Binding("escape", "close", "Back")]

    def __init__(self, title, content):
        super().__init__()
        self.heading = title
        self.content = content

    def compose(self):
        with Vertical(id="report"):
            yield Static(self.heading, markup=False)
            with VerticalScroll():
                yield Static(self.content, markup=False)
        yield LocalFooter()

    def action_close(self):
        self.exit()


class FileBrowser(KitFlowApp[str | None]):
    CSS = """
    Screen {align: center middle;}
    #browser {width: 96%; height: 95%; border: round $accent; padding: 0 1;}
    #filetable {height: 1fr;}
    #origin {height: auto; max-height: 3;}
    #browser Button {height: 3;}
    """
    BINDINGS = [
        Binding("escape", "back", "Back"),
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

    def compose(self):
        with Vertical(id="browser"):
            yield Static("", id="heading", markup=False)
            yield DataTable(id="filetable", cursor_type="row", zebra_stripes=True)
            yield Static("", id="origin", markup=False)
            yield Button(tr("Back"), id="back")
        yield LocalFooter()

    def on_mount(self):
        super().on_mount()
        self.populate()
        self.query_one(DataTable).focus()

    async def preferences_saved(self, saved):
        await super().preferences_saved(saved)
        if saved:
            self.populate()

    def on_resize(self, event: Resize):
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
    def show_origin(self):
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

    def action_filter(self):
        self.rows.filter_index = (self.rows.filter_index + 1) % len(self.filters)
        self.rows.scroll = 0
        self.selected = None
        self.populate()

    def action_find_item(self):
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
    def action_back(self):
        self.exit(None)


class ActionMenu(KitFlowApp[str | None]):
    """Choose an action with arrows, Enter or the mouse."""

    CSS = (
        CONTROLS_CSS
        + """
    Screen { align: center middle; background: $background; color: $foreground; }
    #menu { width: 78%; height: 86%; max-width: 116; border: round $accent; padding: 1 2; }
    #menu.history { width: 90%; height: 90%; max-width: 140; }
    #title { height: auto; max-height: 5; margin-bottom: 1; text-style: bold; }
    #actions { height: 1fr; background: transparent; }
    #actions ListItem { height: auto; padding: 0 1; }
    #actions ListItem Label { width: 1fr; }
    #actions ListItem:disabled Label { color: $text-muted; text-style: dim; }
    ListItem.-highlight { background: $panel; color: $accent; text-style: bold; }
    #actions.spaced ListItem { margin-bottom: 1; }
    #description { height: auto; min-height: 3; max-height: 4; border-top: solid $accent; }
    #keys { height: auto; max-height: 2; color: $foreground; }
    """
    )
    BINDINGS = [Binding("escape", "cancel", "Exit"), Binding("q,й", "leave", show=False)]

    def __init__(self, title: str, options: list[tuple[str, str]], default: str):
        super().__init__()
        self.heading, self.options, self.default = (
            tr(title),
            [(k, tr(v)) for k, v in options],
            default,
        )

    @staticmethod
    def option_label(label):
        return Text(label.partition("\n")[0])

    def action_leave(self):
        if self.root_menu:
            self.exit(None)

    @property
    def root_menu(self):
        return self.heading.startswith("KitFlow · ") and any(
            key == "exit" for key, _ in self.options
        )

    def on_resize(self, event: Resize):
        if not isinstance(self.screen, ModalScreen) and self.query("#actions"):
            self.spacing()

    def spacing(self):
        actions = self.query_one("#actions", ListView)
        actions.set_class(int(self.size.height * 0.86) >= 13 + 2 * len(self.options), "spaced")

    @on(ListView.Highlighted, "#actions")
    def highlight(self):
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
            yield ListView(
                *(
                    ListItem(
                        Label(self.option_label(label), markup=False), disabled=key == "current"
                    )
                    for key, label in self.options
                ),
                id="actions",
            )
            yield Static("", id="description", markup=False)
            yield Static("", id="keys", markup=False)

    def show_keys(self):
        self.query_one("#description").display = bool(
            prefs["interface.show_description"] and any("\n" in label for _, label in self.options)
        )
        keys = self.query_one("#keys", Static)
        keys.display = bool(prefs["interface.show_hints"])
        keys.update(
            (
                tr("↑/↓ Choose · Enter Select · Esc Exit")
                if self.root_menu
                else tr("↑↓ Choose · Enter Select · Esc Back")
            )
            + " · ? "
            + tr("Help")
            + " · F2 "
            + tr("Settings")
        )

    def on_mount(self):
        self.show_keys()
        actions = self.query_one(ListView)
        actions.index = next(
            i for i, (value, _) in enumerate(self.options) if value == self.default
        )
        actions.focus()
        self.spacing()

    @on(ListView.Selected)
    def select_action(self, event: ListView.Selected):
        if event.list_view.index is not None:
            key = self.options[event.list_view.index][0]
            if key != "current":
                self.exit(key)

    def action_cancel(self):
        self.exit(None)


class SyncedPane(VerticalScroll):
    def watch_scroll_y(self, old_value, new_value):
        super().watch_scroll_y(old_value, new_value)
        if not isinstance(self.screen, ModalScreen) and self.query("#actions"):
            for other in self.screen.query(SyncedPane):
                if (
                    other is not self
                    and other.max_scroll_y == self.max_scroll_y
                    and other.scroll_y != new_value
                ):
                    other.scroll_to(y=new_value, animate=False, immediate=True)


class DiffView[Result](KitFlowApp[Result]):
    offsets = (0, 0)
    personal = ""
    alternate: Path | None = None
    standard = False
    BINDINGS = [
        Binding("n", "jump(1)", "Next change"),
        Binding("f3,т", "jump(1)", show=False),
        Binding("p", "jump(-1)", "Previous change"),
        Binding("shift+f3,з", "jump(-1)", show=False),
        Binding("v", "layout_toggle", "Layout"),
        Binding("f4,м", "layout_toggle", show=False),
        Binding("f5", "standard_view", "Standard"),
        Binding("f6", "compact", "Context"),
    ]
    compact = False

    def check_action(self, action, parameters):
        if isinstance(self.screen, ModalScreen):
            return False
        if action == "standard_view":
            return bool(self.alternate)
        if action in {"jump", "compact", "layout_toggle"} and isinstance(self, ResetFiles):
            return self.current_file is not None
        return super().check_action(action, parameters)

    def action_jump(self, increment):
        if isinstance(self, ResetFiles) and self.current_file and len(self.positions) <= 1:
            edits = self.query_one("#edits", Components)
            if edits.option_count:
                edits.highlighted = ((edits.highlighted or 0) + increment) % edits.option_count
            return
        if not getattr(self, "positions", None):
            return
        self.position = (self.position + increment) % len(self.positions)
        for pane in self.query(SyncedPane):
            pane.scroll_to(y=max(0, self.positions[self.position] - 2), animate=False)

    def action_layout_toggle(self):
        self.query_one("#panes").toggle_class("stacked")

    def action_compact(self):
        self.compact = not self.compact
        if hasattr(self, "pair"):
            self.show_diff(*self.pair)

    def action_standard_view(self):
        if not self.alternate:
            self.notify(tr("No matches"))
            return
        from kitflow.engine import read_entry
        from kitflow.reset import display

        if not self.standard:
            self.original = self.pair
            self.original_offsets = self.offsets
            self.offsets = (0, 0)
            self.show_diff(self.personal, display(read_entry(self.alternate)))
        else:
            self.offsets = self.original_offsets
            self.show_diff(*self.original)
        self.standard = not self.standard
        labels = list(self.query(".pane Label"))
        for label, text in zip(
            labels,
            ("Personal", "Standard")
            if self.standard
            else ("Current project", "Proposed by KitFlow"),
            strict=True,
        ):
            assert isinstance(label, Label)
            label.update(tr(text))
        for entries in self.query("#edits"):
            entries.disabled = self.standard
        for button in self.query("#buttons Button"):
            if button.id in ("keep", "replace", "skip"):
                button.disabled = self.standard or (
                    button.id == "replace" and hasattr(self, "selected") and not self.selected
                )

    CSS = (
        CONTROLS_CSS
        + """
    Screen { background: $background; color: $foreground; padding: 0 2; }
    #title { height: 2; text-style: bold; }
    #overview, #diff { height: 1fr; }
    #files { height: 1fr; }
    #edits { height: auto; min-height: 2; max-height: 8; }
    #panes { height: 1fr; layout: horizontal; }
    #panes.stacked { layout: vertical; }
    .pane { width: 1fr; height: 1fr; overflow: auto auto; border: round $accent; padding: 0 1; }
    #panes.stacked .pane { width: 100%; }
    .pane Label { text-style: bold; color: $accent; }
    .pane Static { width: auto; min-width: 100%; }
    #buttons { height: 3; align-horizontal: right; }
    """
    )

    def panes(self) -> ComposeResult:
        with Horizontal(id="panes"):
            with SyncedPane(classes="pane"):
                yield Label(tr("Current project"))
                yield Static("", id="before", markup=False)
            with SyncedPane(classes="pane"):
                yield Label(tr("Proposed by KitFlow"))
                yield Static("", id="after", markup=False)

    def on_resize(self, event: Resize):
        self.set_layout(event.size.width)

    def set_layout(self, width):
        panes = self.query("#panes")
        if panes:
            panes.first().set_class(
                prefs["diff.layout"] == "vertical"
                or (prefs["diff.layout"] == "auto" and width < 88),
                "stacked",
            )

    def show_diff(self, current: str, proposed: str):
        self.pair = (current, proposed)
        old, new = current.splitlines(keepends=True), proposed.splitlines(keepends=True)
        before, after = Text(no_wrap=True), Text(no_wrap=True)
        self.positions = []
        self.position = 0
        height = 0
        context = int(prefs["diff.context"])
        for tag, i, j, start, end in SequenceMatcher(
            None, old, new, autojunk=max(len(old), len(new)) > 1500
        ).get_opcodes():
            changed = tag != "equal"
            if changed:
                self.positions.append(height)
            for offset in range(max(j - i, end - start)):
                if self.compact and not changed and context <= offset < j - i - context:
                    if offset == context:
                        before.append("…\n", "dim")
                        after.append("…\n", "dim")
                        height += 1
                    continue
                left = old[i + offset] if i + offset < j else None
                right = new[start + offset] if start + offset < end else None
                height += 1
                for panel, line, other, num, sign, color in (
                    (before, left, right, i + offset, "−", "#ff9c9d on #352022"),
                    (after, right, left, start + offset, "+", "#92e6a6 on #193626"),
                ):
                    if line is None:
                        panel.append("\n")
                        continue
                    if prefs["diff.line_numbers"]:
                        offset_line = self.offsets[0 if panel is before else 1]
                        panel.append(f"{num + offset_line + 1:4} ", "dim")
                    panel.append(sign + " " if changed else "  ", color if changed else "")
                    text = line.rstrip("\r\n")
                    if (
                        changed
                        and other
                        and prefs["diff.word_highlight"]
                        and len(line) + len(other) < 2000
                    ):
                        for op, lo, hi, _, _ in SequenceMatcher(
                            None, text, other.rstrip("\r\n")
                        ).get_opcodes():
                            panel.append(
                                text[lo:hi], color if op == "equal" else "bold reverse " + color
                            )
                    else:
                        panel.append(text, color if changed else "")
                    if changed and not line.endswith("\n"):
                        panel.append(" ⏎×", "dim")
                    panel.append("\n")
        for identifier, content in (("#before", before), ("#after", after)):
            panel = self.query_one(identifier, Static)
            panel.update(content or Text("∅", style="dim"))
            if isinstance(panel.parent, VerticalScroll):
                self.call_after_refresh(
                    panel.parent.scroll_to,
                    x=0,
                    y=max(0, (self.positions or [0])[0] - 3),
                    animate=False,
                )


class Comparison(DiffView[None]):
    BINDINGS = [Binding("escape", "close", "Back")]

    def __init__(self, title, current, proposed, *, standard=False):
        from kitflow.reset import display

        super().__init__()
        self.heading = title
        self.pair = tuple(
            display(x) if x else tr("Missing" if x is None else "Empty file")
            for x in (current, proposed)
        )
        self.standard = standard

    def compose(self):
        yield Static(self.heading, id="title", markup=False)
        yield from self.panes()
        yield Button(tr("Back"), id="close")
        yield LocalFooter()

    def on_mount(self):
        self.show_diff(*self.pair)
        if self.standard:
            for label, title in zip(self.query(Label), ("Personal", "Standard"), strict=True):
                assert isinstance(label, Label)
                label.update(tr(title))

    @on(Button.Pressed)
    def action_close(self):
        self.exit(None)


class ConflictView(DiffView[str | None]):
    HELP = "Apply the Box version, skip once or take ownership."
    CSS = """
    #title { height: auto; }
    #buttons { layout: grid; grid-size: 4 1; }
    #buttons Button { width: 1fr; }
    #buttons.narrow { grid-size: 2 2; height: 6; }
    #consequence { height: auto; max-height: 2; }
    """
    BINDINGS = [Binding("escape", "cancel", "Back")]

    def __init__(self, path: str, current: str, proposed: str, *, deleting: bool):
        super().__init__()
        self.heading = tr("Resolve conflict") + f" · {path}"
        self.current = current
        self.personal = self.proposed = proposed
        self.deleting = deleting
        self.skip_transfers = False

    def compose(self) -> ComposeResult:
        yield Static(self.heading, id="title", markup=False)
        yield from self.panes()
        yield Static("", id="consequence", markup=False)
        with Horizontal(id="buttons"):
            yield Button(tr("Back"), id="quit")
            if not self.skip_transfers:
                yield Button(tr("Skip once"), id="skip")
            yield Button(tr("Keep as user-owned"), id="keep")
            yield Button(
                tr("Delete file") if self.deleting else tr("Use Box version"),
                id="replace",
                variant="primary",
            )
        yield LocalFooter()

    def on_mount(self):
        self.show_diff(self.current, self.proposed)
        self.query_one("#quit" if self.skip_transfers else "#skip", Button).focus()

    def on_resize(self, event: Resize):
        buttons = self.query("#buttons")
        if buttons:
            buttons.first().set_class(event.size.width < 96, "narrow")

    def on_descendant_focus(self, event: DescendantFocus):
        hint = {
            "skip": "Keep this file and ask again next time.",
            "keep": "Stop managing this item until you return it in Manage files.",
            "replace": "Accept the proposed change after plan confirmation.",
            "quit": "Exit without changes",
        }.get(event.widget.id or "")
        if hint and self.query("#consequence"):
            self.query_one("#consequence", Static).update(tr(hint))

    @on(Button.Pressed)
    def decide(self, event: Button.Pressed):
        self.exit(event.button.id)

    def action_cancel(self):
        self.exit(None)


class ResetFiles(DiffView[dict[str, set[int]] | None]):
    HELP = "Space selects. Return to files to apply. Esc cancels."
    BINDINGS = [
        Binding("right", "expand", "Review file", priority=True),
        Binding("left", "collapse", "Back to files", priority=True),
        Binding("enter", "enter", "Review / toggle", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, candidates: dict[str, ResetFile]):
        super().__init__()
        self.origins = {}
        self.candidates = candidates
        self.selected: dict[str, set[int]] = {}
        self.current_file: str | None = None

    def compose(self) -> ComposeResult:
        yield Static(tr("Review and update files"), id="title", markup=False)
        with Vertical(id="overview"):
            yield Components(
                *((self.file_prompt(name), name, False) for name in self.candidates), id="files"
            )
        with Vertical(id="diff"):
            yield Components(id="edits")
            yield from self.panes()
        with Horizontal(id="buttons"):
            yield Button(tr("Review file"), id="review")
            yield Button(tr("Back"), id="back")
            yield Button(tr("Cancel"), id="cancel")
            yield Button(tr("Apply selected"), id="replace", variant="primary", disabled=True)
        yield LocalFooter()

    def on_mount(self):
        self.action_collapse()

    def file_prompt(self, name: str) -> Text:
        total = len(self.candidates[name].edits)
        count = len(self.selected.get(name, ()))
        label = Text(name)
        if name != "mise.toml" and any(
            change.artifact.once for change in self.candidates[name].changes
        ):
            label.append("  " + tr("Creation-only"), style="italic")
        label.append(f"  {count}/{total} " + tr("selected"), style="dim")
        return label

    def record(self, name: str, selected: set[int]):
        if selected:
            self.selected[name] = selected
        else:
            self.selected.pop(name, None)
        files = self.query_one("#files", Components)
        if len(selected) == len(self.candidates[name].edits):
            files.select(name)
        else:
            files.deselect(name)
        index = list(self.candidates).index(name)
        files.replace_option_prompt_at_index(index, self.file_prompt(name))
        count = sum(map(len, self.selected.values()))
        button = self.query_one("#replace", Button)
        button.disabled = self.standard or count == 0
        button.label = tr("Apply selected") + f" ({count})" if count else tr("Apply selected")

    @on(SelectionList.SelectionToggled, "#files")
    def file_toggled(self, event: SelectionList.SelectionToggled):
        name = str(event.selection.value)
        checked = name in self.query_one("#files", Components).selected
        self.record(name, set(range(len(self.candidates[name].edits))) if checked else set())

    @on(SelectionList.SelectionToggled, "#edits")
    def edit_toggled(self):
        if self.current_file is not None:
            self.record(
                self.current_file,
                {int(value) for value in self.query_one("#edits", Components).selected},
            )

    def action_enter(self):
        if self.standard and self.focused is self.query_one("#edits"):
            return
        if self.focused is self.query_one("#files"):
            self.action_expand()
        elif self.focused is self.query_one("#edits"):
            self.query_one("#edits", Components).action_select()
        elif isinstance(self.focused, Button):
            self.focused.press()

    @on(Button.Pressed, "#review")
    def action_expand(self):
        if self.current_file is not None:
            return
        choices = self.query_one("#files", Components)
        if choices.highlighted is None:
            return
        name = choices.get_option_at_index(choices.highlighted).value
        self.current_file = name
        self.refresh_bindings()
        from kitflow.reset import display

        change = self.candidates[name].changes[0] if self.candidates[name].changes else None
        origin, self.alternate = (
            self.origins.get(change.artifact.id, ("", None)) if change else ("", None)
        )
        self.refresh_bindings()
        self.personal = display(change.after) if change else ""
        self.query_one("#title", Static).update(Text(name + (" · " + origin if origin else "")))
        self.query_one("#overview").display = False
        self.query_one("#diff").display = True
        self.query_one("#review").display = False
        self.query_one("#back").display = True
        entries = self.query_one("#edits", Components)
        entries.clear_options()
        entries.add_options(
            (Text(edit.label), str(index), index in self.selected.get(name, ()))
            for index, edit in enumerate(self.candidates[name].edits)
        )
        entries.highlighted = 0
        entries.focus()
        self.show_edit(self.candidates[name].edits[0])

    @on(SelectionList.SelectionHighlighted, "#edits")
    def edit_highlighted(self, event: SelectionList.SelectionHighlighted):
        if self.current_file is not None:
            self.show_edit(self.candidates[self.current_file].edits[int(event.selection.value)])

    def show_edit(self, edit: Edit):
        if self.standard:
            self.action_standard_view()
        self.offsets = edit.offsets
        self.show_diff(edit.before, edit.after)

    @on(Button.Pressed, "#back")
    def action_collapse(self):
        if self.standard:
            self.action_standard_view()
        self.alternate = None
        self.current_file = None
        self.refresh_bindings()
        self.query_one("#title", Static).update(tr("Review and update files"))
        self.query_one("#overview").display = True
        self.query_one("#diff").display = False
        self.query_one("#review").display = True
        self.query_one("#back").display = False
        self.query_one("#files").focus()

    @on(Button.Pressed, "#replace")
    def replace_selected(self):
        if self.selected and not self.standard:
            self.exit(self.selected)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self):
        if self.current_file:
            self.action_collapse()
        elif self.selected:
            self.push_screen(Confirmation(), lambda ok: self.exit(None) if ok else None)
        else:
            self.exit(None)

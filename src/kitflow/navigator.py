"""Project setup and selection review."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Label,
    ListItem,
    ListView,
    SelectionList,
    Static,
)
from textual.widgets.selection_list import Selection as Choice

from kitflow.catalog import Catalog, KitFlowError
from kitflow.controls import CONTROLS_CSS, Confirmation, LocalFooter
from kitflow.i18n import tr
from kitflow.settings import prefs
from kitflow.terminal import Components, KitFlowApp
from kitflow.wizard import Step, Wizard


@dataclass
class Selection:
    components: list[str]
    excluded: list[str]


class Configurator(KitFlowApp[Selection | None]):
    SEARCHABLE = True

    async def update_labels(self, previous: str) -> None:
        self.query_one("#brand", Static).update(
            tr("kitflow / project setup") + (" · " + self.project if self.project else "")
        )
        await self.refresh_step(self.query_one("#components", Components).highlighted or 0)

    HELP = "Space selects. → continues. ← goes back. Ctrl+S reviews the selection."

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
    #review { height: 1fr; }
    #review:focus { border-left: solid $accent; padding-left: 1; }
    #body.medium { padding: 0 1; }
    #body.medium #steps {width: 23; margin-right: 1;}
    #body.small {padding: 0 1;}
    #body.small #question {height: 1;}
    #body.small #hint {margin-bottom: 0; max-height: 2;}
    #summary.small { height: 1; padding: 0 1; }
    #buttons.small { padding: 0; }
    #buttons.small Button {margin: 0; min-width: 1; width: 1fr;}
    #buttons.small #next {width: 2fr;}
    #summary { height: 2; padding: 0 3; color: $foreground; }
    #buttons { height: 3; padding: 0 3; align-horizontal: right; }
    #buttons Button {width: auto;}
    #buttons #next {min-width: 20;}
    """
    )
    BINDINGS = [
        Binding("left", "previous", "Back", priority=True),
        Binding("right", "next", "Next", priority=True),
        Binding("tab", "focus_buttons", "Actions", priority=True),
        Binding("shift+tab", "focus_buttons(-1)", show=False, priority=True),
        Binding("ctrl+s", "review", "Review plan"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self, catalog: Catalog, selected: list[str], excluded: list[str], *, existing=False
    ):
        super().__init__()
        self.project = ""
        self.plan_summary: Callable[[list[str]], str] | None = None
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
            markup=False,
        )
        with Horizontal(id="body"):
            yield ListView(id="steps")
            with Vertical(id="right"):
                yield Static("", id="question", markup=False)
                yield Static("", id="hint", markup=False)
                yield Components(id="components")
                with VerticalScroll(id="review"):
                    yield Static("", id="review_text", markup=False)
                yield Static("", id="details", markup=False)
        yield Static("", id="summary", markup=False)
        with Horizontal(id="buttons"):
            yield Button(tr("Cancel"), id="cancel")
            yield Button(tr("Back"), id="back")
            yield Button(tr("Next"), variant="primary", id="next")
        yield LocalFooter()

    def on_resize(self, event: Resize) -> None:
        compact = event.size.width < 80 or event.size.height < 22
        for widget in self.query("#body, #summary, #buttons"):
            widget.set_class(compact, "small")
        for body in self.query("#body"):
            body.set_class(not compact and event.size.width < 110, "medium")
        for steps in self.query("#steps"):
            steps.display = not compact
        for details in self.query("#details"):
            details.styles.max_height = 2 if compact else 3 if event.size.height < 26 else 6
        for brand in self.query("#brand"):
            brand.display = event.size.height >= 22

    async def on_mount(self) -> None:
        await self.refresh_step()
        self.query_one("#components").focus()

    async def refresh_step(self, highlighted: int = 0) -> None:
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
            labels = list(navigation.query(Label))
            titles = [
                Text(
                    f"{'✓' if i < self.position else '›' if i == self.position else '·'} {tr(step.label)}"
                )
                for i, step in enumerate(self.steps)
            ]
            if len(labels) == len(titles):
                for label, title in zip(labels, titles, strict=True):
                    label.update(title)
            else:
                await navigation.clear()
                await navigation.extend(ListItem(Label(title)) for title in titles)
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
                        summary += "\n\n" + await self.preview_summary()
                    except KitFlowError as error:
                        summary += "\n\n" + str(error)
                self.query_one("#review_text", Static).update(summary)
                self.query_one("#review").scroll_home(animate=False)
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

    async def preview_summary(self) -> str:
        """Keep fast previews quiet and show progress for slow filesystem reads."""
        assert self.plan_summary is not None
        task = asyncio.create_task(asyncio.to_thread(self.plan_summary, sorted(self.model.chosen)))
        try:
            _, pending = await asyncio.wait({task}, timeout=0.25)
            if pending:
                self.query_one("#review_text", Static).update(tr("Preparing the plan…"))
            return await task
        finally:
            task.cancel()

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

    def focus_current(self) -> None:
        self.query_one("#review" if self.step.id == "review" else "#components").focus()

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
    async def action_previous(self) -> None:
        self.position = max(0, self.position - 1)
        await self.refresh_step()
        self.focus_current()

    @on(Button.Pressed, "#next")
    async def action_next(self) -> None:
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

    async def on_key(self, event):
        if (
            event.key == "enter"
            and not isinstance(self.screen, ModalScreen)
            and self.focused is self.query_one("#review")
        ):
            event.stop()
            await self.action_next()

    async def action_review(self) -> None:
        self.position = len(self.steps) - 1
        await self.refresh_step()
        self.focus_current()

    def action_focus_buttons(self, direction: int = 1) -> None:
        content = self.query_one("#review" if self.step.id == "review" else "#components")
        actions = [
            content,
            *(self.query_one(f"#{key}", Button) for key in ("next", "back", "cancel")),
        ]
        actions = [widget for widget in actions if not widget.disabled]
        index = next((i for i, widget in enumerate(actions) if widget is self.focused), -1)
        actions[(index + direction) % len(actions)].focus()

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        if self.original != (self.model.chosen, self.model.excluded):
            self.push_screen(Confirmation(), lambda ok: self.exit(None) if ok else None)
        else:
            self.exit(None)

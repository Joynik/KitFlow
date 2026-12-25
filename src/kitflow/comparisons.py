"""Compare project and Box files and review individual edits."""

from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import DescendantFocus, Resize
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Label,
    SelectionList,
    Static,
)

from kitflow.controls import CONTROLS_CSS, Confirmation, LocalFooter
from kitflow.i18n import MenuText, tr
from kitflow.reset import Edit, ResetFile, line_matcher
from kitflow.settings import prefs
from kitflow.terminal import Components, KitFlowApp


class SyncedPane(VerticalScroll):
    def watch_scroll_y(self, old_value, new_value):
        super().watch_scroll_y(old_value, new_value)
        if self.is_mounted and not isinstance(self.screen, ModalScreen):
            for other in self.screen.query(SyncedPane):
                if (
                    other is not self
                    and other.max_scroll_y == self.max_scroll_y
                    and other.scroll_y != new_value
                ):
                    other.scroll_to(y=new_value, animate=False, immediate=True)


class DiffView[Result](KitFlowApp[Result]):
    def guide_text(self) -> str:
        return (
            super().guide_text()
            + "\n"
            + tr("N next · P previous · V layout · F5 standard · F6 context")
        )

    async def update_labels(self, previous: str) -> None:
        self.update_pane_titles()
        self.set_layout(self.size.width)
        if hasattr(self, "pair"):
            self.show_diff(*self.pair)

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

    def action_layout_toggle(self) -> None:
        self.query_one("#panes").toggle_class("stacked")

    def action_compact(self) -> None:
        self.compact = not self.compact
        if hasattr(self, "pair"):
            self.show_diff(*self.pair)

    def update_pane_titles(self) -> None:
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

    def action_standard_view(self) -> None:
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
        self.update_pane_titles()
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
    #panes.short .pane { border: none; padding: 0; }
    #edits.short {max-height: 3;}
    #buttons.short Button {height: 1; border: none; padding: 0; margin: 0;}
    #buttons.short Button:focus {background: $accent; color: $background;}
    #buttons.short {height: 1;}
    #buttons #replace {width: 1fr; min-width: 1;}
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

    def on_resize(self, event: Resize) -> None:
        self.set_layout(event.size.width)
        for panel in self.query("#panes, #buttons, #edits"):
            panel.set_class(event.size.height < 22, "short")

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
        for tag, i, j, start, end in line_matcher(old, new).get_opcodes():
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
    async def update_labels(self, previous: str) -> None:
        await super().update_labels(previous)
        if isinstance(self.heading, MenuText):
            self.query_one("#title", Static).update(self.heading.render())

    BINDINGS = [
        Binding("left", "close", "Back", priority=True),
        Binding("escape", "close", show=False),
    ]

    def __init__(self, title, current, proposed, *, standard=False):
        from kitflow.reset import display

        super().__init__()
        self.heading = title
        self.pair = tuple(
            display(x) if x else tr("Missing" if x is None else "Empty file")
            for x in (current, proposed)
        )
        self.standard = standard

    def compose(self) -> ComposeResult:
        yield Static(
            self.heading.render() if isinstance(self.heading, MenuText) else self.heading,
            id="title",
            markup=False,
        )
        yield from self.panes()
        yield Button(tr("Back"), id="close")
        yield LocalFooter()

    def on_mount(self) -> None:
        self.show_diff(*self.pair)
        self.update_pane_titles()

    @on(Button.Pressed)
    def action_close(self) -> None:
        self.exit(None)


class ConflictView(DiffView[str | None]):
    hint = ""

    async def update_labels(self, previous: str) -> None:
        await super().update_labels(previous)
        self.query_one("#title", Static).update(tr("Resolve conflict") + " · " + self.path)
        self.query_one("#replace", Button).label = (
            tr("Delete file") if self.deleting else tr("Use Box version")
        )
        self.query_one("#consequence", Static).update(tr(self.hint))

    HELP = "Apply the Box version, skip once or take ownership."
    CSS = (
        DiffView.CSS
        + """
    #title { height: auto; max-height: 2; }
    #buttons { layout: grid; grid-size: 4 1; }
    #buttons Button { width: 1fr; }
    #buttons.narrow { grid-size: 2 2; height: 6; }
    #buttons.narrow.short {height: 2;}
    #consequence { height: auto; max-height: 2; }
    """
    )
    BINDINGS = [
        Binding("left", "cancel", "Back", priority=True),
        Binding("escape", "cancel", show=False),
    ]

    def __init__(self, path: str, current: str, proposed: str, *, deleting: bool):
        super().__init__()
        self.path = path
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

    def on_mount(self) -> None:
        self.show_diff(self.current, self.proposed)
        self.query_one("#quit" if self.skip_transfers else "#skip", Button).focus()

    def on_resize(self, event: Resize) -> None:
        super().on_resize(event)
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
            self.hint = hint
            self.query_one("#consequence", Static).update(tr(hint))

    @on(Button.Pressed)
    def decide(self, event: Button.Pressed):
        self.exit(event.button.id)

    def action_cancel(self) -> None:
        self.exit(None)


class ResetFiles(DiffView[dict[str, set[int]] | None]):
    SEARCHABLE = True

    async def update_labels(self, previous: str) -> None:
        await super().update_labels(previous)
        if not self.current_file:
            self.query_one("#title", Static).update(tr("Review and update files"))
        files = self.query_one("#files", Components)
        for i, name in enumerate(self.candidates):
            files.replace_option_prompt_at_index(i, self.file_prompt(name))
        count = sum(map(len, self.selected.values()))
        self.query_one("#replace", Button).label = tr("Apply selected") + (
            f" ({count})" if count else ""
        )

    HELP = "Space selects. Return to files to apply. Esc cancels."
    BINDINGS = [
        Binding("right", "expand", "Review file", priority=True),
        Binding("left", "cancel", "Back", priority=True),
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

    def on_mount(self) -> None:
        self.action_collapse()

    def file_prompt(self, name: str) -> Text:
        total = self.candidates[name].edit_count
        count = len(self.selected.get(name, ()))
        label = Text(name)
        if name != "mise.toml" and any(
            change.artifact.once for change in self.candidates[name].changes
        ):
            label.append("  " + tr("Creation-only"), style="italic")
        if total is not None:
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
    def edit_toggled(self) -> None:
        if self.current_file is not None:
            self.record(
                self.current_file,
                {int(value) for value in self.query_one("#edits", Components).selected},
            )

    def action_enter(self) -> None:
        if self.standard and self.focused is self.query_one("#edits"):
            return
        if self.focused is self.query_one("#files"):
            self.action_expand()
        elif self.focused is self.query_one("#edits"):
            self.query_one("#edits", Components).action_select()
        elif isinstance(self.focused, Button):
            self.focused.press()

    @on(Button.Pressed, "#review")
    def action_expand(self) -> None:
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
        choices.replace_option_prompt_at_index(choices.highlighted, self.file_prompt(name))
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
    def action_collapse(self) -> None:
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
    def replace_selected(self) -> None:
        if self.selected and not self.standard:
            self.exit(self.selected)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        if self.current_file:
            self.action_collapse()
        elif self.selected:
            self.push_screen(Confirmation(), lambda ok: self.exit(None) if ok else None)
        else:
            self.exit(None)

from pathlib import Path

import pytest

from kitflow.catalog import Catalog
from kitflow.menus import FileRows, update_options
from kitflow.reset import Edit, ResetFile
from kitflow.tui import (
    ActionMenu,
    Comparison,
    Configurator,
    ConflictView,
    FileBrowser,
    Report,
    ResetFiles,
)

pytestmark = pytest.mark.asyncio


async def test_left_returns_from_diff_then_leaves_file_list():
    app = ResetFiles({"notes": ResetFile([], [Edit("Edit", "old", "new")])})
    async with app.run_test() as pilot:
        await pilot.press("right", "left")
        assert app.is_running
        assert app.focused is app.query_one("#files")
        await pilot.press("left")
        assert not app.is_running
    assert app.return_value is None


async def test_left_requires_confirmation_to_discard_selected_changes():
    app = ResetFiles({"notes": ResetFile([], [Edit("Edit", "old", "new")])})
    async with app.run_test() as pilot:
        await pilot.press("space", "left")
        assert app.screen.query("#confirm")
        await pilot.click("#reject")
        assert app.selected == {"notes": {0}}
        await pilot.press("left")
        await pilot.click("#accept")
        assert not app.is_running
    assert app.return_value is None


@pytest.mark.parametrize("screen", ["menu", "report", "comparison", "conflict", "files", "setup"])
async def test_left_leaves_child_screen(screen):
    rows = FileRows()
    rows.append(("one", "a.txt"))
    rows.details = {"one": ("a", "User", "unchanged", "")}
    app = {
        "menu": lambda: ActionMenu("File actions", [("compare", "Compare")], "compare"),
        "report": lambda: Report("Check", "Report"),
        "comparison": lambda: Comparison("File", b"old", b"new"),
        "conflict": lambda: ConflictView("File", "old", "new", deleting=False),
        "files": lambda: FileBrowser(rows, "one"),
        "setup": lambda: Configurator(
            Catalog(Path(__file__).parent / "fixtures/catalog"), ["python"], [], existing=True
        ),
    }[screen]()
    async with app.run_test() as pilot:
        await pilot.press("left")
        assert not app.is_running
    assert app.return_value is None


async def test_left_keeps_root_menu_open():
    app = ActionMenu("KitFlow · example", update_options(), "review")
    async with app.run_test() as pilot:
        await pilot.press("left")
        assert app.is_running
        await pilot.press("enter")
    assert app.return_value == "review"

"""Keep command output, diagnostics, offline help and catalog translations in sync."""

import ast
import subprocess
import sys
import tomllib
from pathlib import Path
from string import Formatter

import pytest

from kitflow import cli, settings, source
from kitflow.catalog import Catalog, KitFlowError
from kitflow.i18n import messages, tr
from kitflow.tui import Configurator, SettingsApp

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/kitflow"


@pytest.fixture(autouse=True)
def restore_language():
    old = settings.prefs.copy()
    yield
    settings.prefs.update(old)


def fields(text):
    return sorted(key for _, key, _, _ in Formatter().parse(text) if key is not None)


def test_complete_translations():
    ru, uk = messages("ru"), messages("uk")
    assert ru.keys() == uk.keys()
    for english in ru:
        assert ru[english].strip()
        assert uk[english].strip()
        assert fields(english) == fields(ru[english]) == fields(uk[english]), english
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            match node.func.id:
                case "tr":
                    arg = node.args[0]
                case "Binding" if len(node.args) >= 3:
                    arg = node.args[2]
                case _:
                    continue
            if isinstance(arg, ast.Constant):
                assert arg.value in ru, (path, node.lineno, arg.value)
    box = tomllib.loads((ROOT / "box/kitflow-box.toml").read_text())
    for row in box["steps"] + box["components"]:
        if desc := row.get("description"):
            assert desc in ru
        if "categories" in row:
            assert row["label"] in ru
        else:
            assert row["category"] in ru


@pytest.mark.parametrize(
    ("language", "title", "error", "version"),
    [
        ("ru", "Руководство KitFlow", "Неизвестный компонент", "показать версию"),
        ("uk", "Посібник KitFlow", "Невідомий компонент", "показати версію"),
    ],
)
def test_offline_command_output(language, title, error, version, tmp_path):
    settings.save_settings({**settings.defaults(), "interface.language": language})

    def invoke(*args, code=0):
        proc = subprocess.run(
            [sys.executable, "-m", "kitflow", *args], cwd=tmp_path, capture_output=True, text=True
        )
        assert proc.returncode == code, proc.stdout + proc.stderr
        return proc.stdout + proc.stderr

    assert version in invoke("-h")
    assert title in invoke("-i")
    assert not (settings.box_path() / "standard").exists()
    assert "invalid choice" not in invoke("bad", code=2)
    assert error in invoke("init", "-b", str(ROOT / "box"), "-c", "unknown", "-y", code=2)
    assert not (tmp_path / "kitflow.toml").exists()
    standard = settings.box_path() / "standard"
    standard.mkdir()
    (standard / "INSTRUCTION.md").write_text("Cached English guide")
    assert title in source.read_instructions()
    personal = settings.box_path() / "personal"
    personal.mkdir()
    (personal / "INSTRUCTION.md").write_text("User guide")
    assert source.read_instructions() == "User guide"
    (personal / f"INSTRUCTION.{language}.md").write_text("Specific override")
    assert source.read_instructions() == "Specific override"


@pytest.mark.parametrize("language", ["ru", "uk"])
def test_guides_and_settings_are_usable(language):
    settings.prefs["interface.language"] = language
    guide = source.bundled_guide(language)
    for command in ("history", "undo", "settings", "show", "refresh", "init", "update"):
        assert command in guide
    path = settings.settings_path()
    path.parent.mkdir(parents=True)
    path.write_text(guide.split("```toml\n")[1].split("```")[0])
    settings.load_settings()
    assert settings.prefs == {**settings.defaults(), "interface.language": language}
    with pytest.raises(KitFlowError, match=tr("Unknown component: {value1}", value1="missing")):
        Catalog(ROOT / "box").resolve(["missing"])


@pytest.mark.asyncio
async def test_settings_preserve_concurrent_edits():
    app = SettingsApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        settings.save_settings({**settings.defaults(), "interface.language": "uk"})
        before = settings.settings_path().read_bytes()
        await pilot.click("#save")
        assert settings.settings_path().read_bytes() == before
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_f2_language_switch_from_wizard():
    from textual.widgets import Static

    app = Configurator(Catalog(ROOT / "box"), [], [])
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "right", "right")
        await pilot.click("#save")
        assert "Мови" in str(app.query_one("#question", Static).content)
        await pilot.press("escape")


def test_settings_directory_cannot_be_initialized():
    settings.save_settings(settings.defaults())
    path = settings.settings_path()
    before = path.read_bytes()
    args = cli.parser().parse_args(
        ["init", "-p", str(path.parent), "-b", str(ROOT / "box"), "-c", "python", "-y"]
    )
    with pytest.raises(KitFlowError, match="settings directory"):
        cli.run(args)
    assert path.read_bytes() == before


@pytest.mark.asyncio
async def test_f2_in_review_keeps_selection_and_focus():
    from textual.widgets import Button

    from kitflow.reset import Edit, ResetFile
    from kitflow.tui import ResetFiles

    app = ResetFiles({"example": ResetFile([], [Edit("Replace", "before", "after")])})
    async with app.run_test(size=(90, 27)) as pilot:
        await pilot.press("right", "f2", "right", "enter")
        await pilot.click("#save")
        assert app.current_file == "example"
        assert not app.selected
        assert str(app.query_one("#back", Button).label) == "Назад"
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_f2_in_update_refreshes_labels():
    from textual.widgets import Label

    from kitflow import menus
    from kitflow.tui import ActionMenu

    app = ActionMenu("Update project · my-app", menus.update_options(), "files")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "right")
        await pilot.click("#save")
        assert "Обновить проект" in str(app.query_one("#actions Label", Label).content)
        await pilot.press("escape")

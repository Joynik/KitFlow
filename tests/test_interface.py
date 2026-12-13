import shutil
from pathlib import Path

import pytest
from textual.widgets import Label, Static

from kitflow import cli, history, settings, source
from kitflow.catalog import Catalog, KitFlowError
from kitflow.i18n import messages, tr
from kitflow.tui import ActionMenu, Configurator, ConflictView, Preferences, SettingsApp

BOX = Path(__file__).parent / "fixtures/catalog"


@pytest.fixture(autouse=True)
def preferences():
    before = settings.prefs.copy()
    yield
    settings.prefs.update(before)


@pytest.mark.asyncio
async def test_languages_and_save_before_first_download(monkeypatch):
    assert messages("ru").keys() == messages("uk").keys()
    app = SettingsApp()
    async with app.run_test(size=(74, 24)) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, Preferences)
        await pilot.press("right")
        assert "Настройки" in str(app.screen.query_one("#settingTitle", Label).content)
        await pilot.press("right", "down", "right")
        assert "Налаштування" in str(app.screen.query_one("#settingTitle", Label).content)
        await pilot.click("#save")
    settings.load_settings()
    assert settings.prefs["interface.theme"] == "light"
    assert tr("Settings") == "Налаштування"
    assert "Вибрати компоненти" in cli.parser().format_help()
    monkeypatch.setattr(source, "seed_box", lambda path: shutil.copytree(BOX, path))
    source.load_box()
    assert settings.settings_path().is_file()
    assert (settings.box_path() / "standard").is_dir()


@pytest.mark.asyncio
async def test_wizard_settings_cancel_and_search():
    settings.prefs["interface.language"] = "ru"
    app = Configurator(Catalog(BOX), [], [])
    async with app.run_test(size=(80, 24)) as pilot:
        assert "Языки" in str(app.query_one("#question", Static).content)
        await pilot.press("f2", "right", "escape")
        assert tr("Settings") == "Настройки"
        await pilot.press("slash", "p", "y", "enter")
        assert app.query_one("#components").has_focus
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_compare_standard_and_layout(tmp_path):
    app = ConflictView("example", "abc\n", "xyz\n", deleting=False)
    app.alternate = tmp_path / "original"
    app.alternate.write_text("standard\n")
    async with app.run_test(size=(100, 28)) as pilot:
        await pilot.press("f5")
        assert app.query_one("#replace").disabled
        assert "standard" in str(app.query_one("#after", Static).content)
        await pilot.press("f5", "f4", "f6", "f3")
        assert app.query_one("#panes").has_class("stacked")
        assert not app.query_one("#replace").disabled
        await pilot.press("escape")


def run(root, *args):
    return cli.run(cli.parser().parse_args([*args, "-p", str(root), "-b", str(BOX)]))


def test_history_rollback_guards_and_permissions(tmp_path):
    run(tmp_path, "init", "-c", "ruff", "-y")
    path = tmp_path / "ruff.toml"
    data = path.read_bytes()
    path.chmod(0o640)
    run(tmp_path, "init", "-c", "python", "-y")
    latest = history.entries(tmp_path)[0]
    assert latest.stat().st_mode & 0o777 == 0o600
    path.write_text("new content")
    with pytest.raises(KitFlowError, match="changed since"):
        history.restore(tmp_path, latest, latest.read_bytes())
    path.unlink()
    history.restore(tmp_path, latest, latest.read_bytes())
    assert path.read_bytes() == data
    assert path.stat().st_mode & 0o777 == 0o640
    assert len(history.entries(tmp_path)) == 1


def test_ownership_roundtrip(tmp_path, monkeypatch):
    run(tmp_path, "init", "-c", "ruff", "-y")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    config = tmp_path / "kitflow.toml"
    for user in (True, False):
        actions = iter(["ownership", "ruff", "toggle", "apply"])
        monkeypatch.setattr(cli, "choose_action", lambda *_, actions=actions: next(actions))
        assert run(tmp_path, "update") == 0
        assert ('excluded = ["ruff.toml"]' in config.read_text()) == user


@pytest.mark.asyncio
async def test_settings_from_menu():
    app = ActionMenu("Menu", [("ok", "OK")], "ok")
    async with app.run_test() as pilot:
        await pilot.press("f2", "right")
        await pilot.click("#save")
        await pilot.press("enter")
    assert app.return_value == "ok"
    assert tr("Settings") == "Настройки"


def test_backup_limit_disabled_and_no_env(tmp_path):
    settings.prefs["backup.limit"] = 1
    with history.backup(tmp_path, {}, {"example": b"one", ".env": b"secret"}):
        pass
    with history.backup(tmp_path, {}, {"other": b"second", ".env": b"secret"}):
        pass
    copies = history.entries(tmp_path)
    assert len(copies) == 1
    assert ".env" not in copies[0].read_text()
    settings.prefs["backup.enabled"] = False
    with history.backup(tmp_path, {}, {"third": b"3"}):
        pass
    assert history.entries(tmp_path) == copies


def test_settings_and_personal_origin(monkeypatch):
    from kitflow.menus import origins

    settings.save_settings(
        {**settings.defaults(), "interface.language": "uk", "update.auto_upgrade_box": False}
    )
    root = settings.box_path()
    shutil.copytree(BOX, root / "standard")
    source.prepare_user_directories(root / "personal")
    (root / "personal/templates/ruff.toml").write_text("custom")
    monkeypatch.setattr(cli, "brew_version", lambda: b"2.0.0")
    monkeypatch.setattr(cli, "refresh_box", lambda *_: pytest.fail("disabled"))
    catalog, _ = cli.load_for_command(cli.parser().parse_args(["init"]))
    assert origins(catalog)["ruff"] == (
        "personal/templates/ruff.toml",
        root / "standard/templates/ruff.toml",
    )


@pytest.mark.asyncio
async def test_dependency_cancel():
    app = Configurator(Catalog(BOX), ["django", "ruff"], [], existing=True)
    async with app.run_test(size=(70, 24)) as pilot:
        previous = app.model.chosen.copy()
        await pilot.press("enter", "escape")
        assert app.model.chosen == previous
        await pilot.press("escape")


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "ru", "uk"])
async def test_update_actions_fit_terminal(lang):
    from textual.widgets import ListView

    from kitflow.menus import update_options

    settings.prefs["interface.language"] = lang
    app = ActionMenu(
        tr("Update project") + " · Box 14 → 16\n" + tr("Changes"), update_options(), "files"
    )
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.query_one(ListView).max_scroll_y == 0
        await pilot.press("escape")


def test_undo_refuses_mode_change_and_invalid_history(tmp_path):
    run(tmp_path, "init", "-c", "ruff", "-y")
    copy = history.entries(tmp_path)[0]
    data = copy.read_bytes()
    path = tmp_path / "ruff.toml"
    path.chmod(0o600)
    with pytest.raises(KitFlowError, match="changed since"):
        history.restore(tmp_path, copy, data)
    assert path.is_file()
    assert copy.read_bytes() == data
    copy.write_text('{"ruff.toml":{"file":false,"value":null,"mode":null}}')
    with pytest.raises(KitFlowError, match="Invalid backup"):
        history.restore(tmp_path, copy, copy.read_bytes())
    assert path.is_file()


def test_history_cli_restores_newest_only(tmp_path, monkeypatch):
    run(tmp_path, "init", "-c", "python", "-y")
    first = (tmp_path / "kitflow.toml").read_bytes()
    run(tmp_path, "init", "-c", "ruff", "-y")
    actions = iter(["restore", "restore"])
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "choose_action", lambda *_: next(actions))
    assert cli.run(cli.parser().parse_args(["undo", "-p", str(tmp_path)])) == 0
    assert (tmp_path / "kitflow.toml").read_bytes() == first
    assert not (tmp_path / "ruff.toml").exists()
    assert len(history.entries(tmp_path)) == 1

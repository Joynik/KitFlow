import shutil
from pathlib import Path
from unittest.mock import patch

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
        await pilot.click("#accept")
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

        def choose(_title, options, _default, actions=actions, user=user):
            if "toggle" in dict(options):
                labels = dict(options)
                assert labels["compare"].startswith("Project vs. Box\n")
                expected = "Keep as user-owned" if user else "Restore KitFlow management"
                assert labels["toggle"].startswith(expected + "\n")
            return next(actions)

        monkeypatch.setattr(cli, "choose_action", choose)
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
        {**settings.defaults(), "interface.language": "uk", "update.auto_refresh_box": False}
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


def test_refresh_is_the_only_box_command():
    parser = cli.parser()
    assert parser.parse_args(["refresh"]).command == "refresh"
    assert "upgrade" not in parser.format_help()
    with pytest.raises(SystemExit):
        parser.parse_args(["upgrade"])


@pytest.mark.parametrize("command", [[], ["update"]])
def test_return_to_root_after_file_browser(tmp_path, monkeypatch, command):
    run(tmp_path, "init", "-c", "ruff", "-y")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    steps = iter(["ownership", None, "exit"])
    defaults = []

    def choose(title, options, default):
        if title.startswith("KitFlow"):
            assert "→" not in title
            assert dict(options)["current"] == "Update project · Project is up to date"
            defaults.append(default)
        return next(steps)

    monkeypatch.setattr(cli, "choose_action", choose)
    assert run(tmp_path, *command) == 0
    assert defaults == ["review", "ownership"]


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(66, 20), (136, 38)])
async def test_file_filters_search_and_return(size):
    from textual.widgets import DataTable

    from kitflow.menus import FileRows
    from kitflow.tui import FileBrowser

    rows = FileRows()
    rows.extend([("one", "a.txt"), ("two", "b.txt")])
    rows.details = {
        "one": ("a", "User", "unchanged", ""),
        "two": ("b", "KitFlow", "Conflict", "personal/b"),
    }
    app = FileBrowser(rows, "one")
    async with app.run_test(size=size) as pilot:
        table = app.query_one(DataTable)
        assert table.row_count == 2
        await pilot.press("tab")
        assert table.row_count == 1
        await pilot.press("slash", "b", "enter")
        assert rows.term == "b"
        await pilot.press("enter")
    assert app.return_value == "two"
    app = FileBrowser(rows, "two")
    async with app.run_test(size=size) as pilot:
        assert app.query_one(DataTable).row_count == 1
        assert "personal/b" in str(app.query_one("#origin", Static).content)
        await pilot.click("#back")
        assert not app.is_running
    assert app.return_value is None


@pytest.mark.asyncio
async def test_description_and_root_exit():
    from kitflow.menus import update_options

    app = ActionMenu("KitFlow · example", update_options(), "files")
    async with app.run_test() as pilot:
        await pilot.press("down")
        assert "Compare files" in str(app.query_one("#description", Static).content)
        with patch.object(app, "notify", wraps=app.notify) as notification:
            await pilot.press("question_mark")
        notification.assert_called_once()
        assert notification.call_args.kwargs["title"] == "Help"
        assert "Compare files and select individual edits." in notification.call_args.args[0]
        assert app.is_running
        await pilot.press("q")
        assert not app.is_running
    assert app.return_value is None


def test_same_revision_still_detects_local_changes(tmp_path, monkeypatch):
    box = tmp_path / "box"
    shutil.copytree(BOX, box)
    (box / ".version").write_text("16\n")
    args = ["-b", str(box), "-p", str(tmp_path)]
    assert cli.run(cli.parser().parse_args(["init", "-c", "ruff", "-y", *args])) == 0
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    screens = []

    def choose(title, options, _default):
        screens.append((title, dict(options)))
        return "exit"

    monkeypatch.setattr(cli, "choose_action", choose)
    for value in (None, "line-length = 91\n"):
        if value:
            (tmp_path / "ruff.toml").write_text(value)
        assert cli.run(cli.parser().parse_args(["update", *args])) == 0
    assert "current" in screens[0][1]
    assert "files" in screens[1][1]
    assert "Conflicts" in screens[1][0]
    assert all("Box 16" in title and "→" not in title for title, _ in screens)


def test_cancel_file_ownership_returns_to_actions(tmp_path, monkeypatch):
    run(tmp_path, "init", "-c", "ruff", "-y")
    before = (tmp_path / "kitflow.toml").read_bytes()
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    answers = iter(["ownership", "ruff", "toggle", "cancel", "back", None])
    defaults = []

    def choose(_title, _options, default):
        defaults.append(default)
        return next(answers)

    monkeypatch.setattr(cli, "choose_action", choose)
    assert run(tmp_path, "update") == 0
    assert defaults[-2:] == ["toggle", "ruff"]
    assert before == (tmp_path / "kitflow.toml").read_bytes()


@pytest.mark.asyncio
async def test_file_table_widths_are_ready_on_mount_and_resize():
    from textual.widgets import DataTable

    from kitflow.menus import FileRows
    from kitflow.tui import FileBrowser

    settings.prefs["interface.language"] = "ru"
    rows = FileRows()
    for i in range(27):
        key = f"task.{i}"
        rows.append((key, "long-directory/long-file-name.toml"))
        rows.details[key] = ("build-package", "Creation-only", "unchanged", "")
    app = FileBrowser(rows, "task.10")
    async with app.run_test(size=(156, 42)) as pilot:
        table = app.query_one(DataTable)
        columns = list(table.columns.values())
        assert all(not column.auto_width for column in columns)
        assert columns[0].width == len(rows[0][1])
        assert columns[2].width >= len("Создаётся один раз")
        await pilot.resize_terminal(74, 32)
        await pilot.pause()
        assert list(table.columns.values())[0].width < columns[0].width
        assert table.cursor_row == 10
        await pilot.resize_terminal(156, 42)
        await pilot.pause()
        assert list(table.columns.values())[0].width == columns[0].width


@pytest.mark.asyncio
async def test_current_update_is_muted_and_skipped():
    app = ActionMenu(
        "KitFlow · test",
        [("current", "Update project · Project is up to date"), ("exit", "Exit")],
        "exit",
    )
    async with app.run_test() as pilot:
        muted = app.query_one("#actions ListItem:disabled Label", Label)
        assert muted.styles.text_style.dim
        await pilot.press("up", "enter")
    assert app.return_value == "exit"


@pytest.mark.asyncio
async def test_open_settings_reads_recent_external_changes():
    settings.save_settings(settings.defaults())
    app = ActionMenu("Menu", [("ok", "OK")], "ok")
    async with app.run_test() as pilot:
        settings.settings_path().write_text("[backup]\nenabled = false\n")
        await pilot.press("f2", "right")
        await pilot.click("#save")
        await pilot.press("enter")
    settings.load_settings()
    assert settings.prefs["backup.enabled"] is False
    assert settings.prefs["interface.language"] == "ru"


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "ru", "uk"])
@pytest.mark.parametrize("size", [(60, 16), (80, 24), (120, 36)])
async def test_wizard_review_keyboard_and_layout(lang, size):
    from textual.widgets import Button

    settings.prefs["interface.language"] = lang
    settings.prefs["interface.theme"] = "light" if size[0] == 80 else "dark"
    app = Configurator(Catalog(BOX), [], [])
    app.plan_summary = lambda _: "\n".join(f"item {i}" for i in range(40))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        assert app.query_one("#components").size.height >= 3
        assert app.query_one("#steps").display == (size[0] >= 80)
        await pilot.press("tab", "shift+tab")
        assert app.focused is app.query_one("#components")
        await pilot.press("shift+tab")
        assert app.focused is app.query_one("#cancel")
        await pilot.press("tab", "ctrl+s", "end")
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        review = app.query_one("#review")
        assert app.focused is review
        assert review.scroll_y == review.max_scroll_y > 0
        button = app.query_one("#next", Button)
        assert button.size.width >= len(str(button.label))
        await pilot.press("home")
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        assert review.scroll_y == 0
        await pilot.press("enter")
    assert app.return_value is not None


@pytest.mark.asyncio
async def test_language_switch_preserves_file_name_and_refreshes_breadcrumb():
    from kitflow.i18n import MenuText
    from kitflow.menus import description

    settings.prefs["interface.language"] = "ru"
    title = MenuText(lambda: tr("Manage files") + " › Назад › AGENTS.md")
    app = ActionMenu(
        title,
        [("compare", description("Project vs. Box", "Review file")), ("back", "Back")],
        "compare",
    )
    async with app.run_test() as pilot:
        await pilot.press("f2", "right")
        await pilot.click("#save")
        await pilot.pause()
        assert app.heading == tr("Manage files") + " › Назад › AGENTS.md"
        assert settings.prefs["interface.language"] == "uk"
        assert app.options[0][1].startswith(tr("Project vs. Box"))
        assert app.options[1][1] == tr("Back")
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_diff_panes_scroll_together():
    from kitflow.comparisons import SyncedPane

    lines = "\n".join(str(i) for i in range(90))
    app = ConflictView("example", lines, lines.replace("17", "changed"), deleting=False)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        left, right = app.query(SyncedPane)
        left.scroll_to(y=12, animate=False)
        await pilot.pause()
        assert left.scroll_y == right.scroll_y == 12
        right.scroll_to(y=3, animate=False)
        await pilot.pause()
        assert left.scroll_y == right.scroll_y == 3


@pytest.mark.asyncio
async def test_confirmation_missing_default_uses_cancel():
    app = ActionMenu("Apply this plan?", [("apply", "Apply plan"), ("cancel", "Cancel")], "missing")
    async with app.run_test() as pilot:
        await pilot.press("enter")
    assert app.return_value == "cancel"


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "ru", "uk"])
async def test_compact_conflict_keeps_both_versions_and_actions_visible(lang):
    from textual.widgets import Button

    settings.prefs["interface.language"] = lang
    app = ConflictView("example", "old", "new", deleting=False)
    async with app.run_test(size=(60, 16)) as pilot:
        await pilot.pause()
        assert app.query_one("#panes").has_class("stacked")
        for widget in [app.query_one("#before"), app.query_one("#after"), *app.query(Button)]:
            assert widget.region.height >= 1
            assert 0 <= widget.region.y < widget.region.bottom <= 16
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_action_highlight_excludes_divider_and_adapts_to_height():
    from kitflow.menus import update_options

    app = ActionMenu("KitFlow · example", update_options(), "exit")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        rows = list(app.query("#actions ListItem"))
        label = rows[-1].query_one(Label)
        assert label.region.height == 3
        assert label.region.y == rows[-1].region.y + 1
        assert rows[-1].styles.background.a == 0
        assert label.styles.background.a > 0
        await pilot.press("up")
        assert label.styles.background.a == 0
        await pilot.resize_terminal(80, 24)
        await pilot.pause()
        assert rows[1].region.y > rows[0].region.bottom
        await pilot.resize_terminal(60, 16)
        await pilot.pause()
        assert label.region.height == 1
        await pilot.press("down", "enter")
    assert app.return_value == "exit"


def test_update_left_returns_to_manual_review_without_writes(tmp_path, monkeypatch):
    import asyncio

    from kitflow.tui import ResetFiles

    assert run(tmp_path, "init", "-c", "ruff", "-y") == 0
    (tmp_path / "ruff.toml").write_text("# local edits\n")
    before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    defaults = []

    def choose(title, _options, default):
        assert title.startswith("KitFlow")
        defaults.append(default)
        return "review" if len(defaults) == 1 else "exit"

    async def leave(app):
        async with app.run_test() as pilot:
            await pilot.press("left")
            assert not app.is_running
        return app.return_value

    monkeypatch.setattr(cli, "choose_action", choose)
    monkeypatch.setattr(ResetFiles, "run", lambda app: asyncio.run(leave(app)))
    assert run(tmp_path, "update") == 0
    assert len(defaults) == 2
    assert defaults[-1] == "review"
    assert {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == before

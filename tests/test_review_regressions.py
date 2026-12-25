"""Regression scenarios for data integrity, ownership and planning."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from kitflow import cli, history, menus, mise, reset
from kitflow.catalog import Catalog, KitFlowError
from kitflow.check import configuration_issues
from kitflow.engine import apply, load_config, plan, preview_files

BOX = Path(__file__).resolve().parents[1] / "box"
FIXTURE = Path(__file__).parent / "fixtures/catalog"


@pytest.fixture
def local(tmp_path):
    return Path(shutil.copytree(FIXTURE, tmp_path / "box"))


def invoke(root, box, *args):
    return cli.run(cli.parser().parse_args([*args, "-p", str(root), "-b", str(box)]))


@pytest.mark.skipif(not shutil.which("sqlite3"), reason="SQLite CLI not installed")
@pytest.mark.parametrize("action", ["prepare", "restore", "prepare-journal"])
def test_sqlite_rejects_incomplete_input_or_existing_journal(tmp_path, action):
    sql = tmp_path / "init.sql"
    target = tmp_path / "app.db"
    journal = tmp_path / "app.db-journal"
    if action == "prepare-journal":
        journal.write_bytes(b"pending")
        sql.write_text("CREATE TABLE sample(x);\n")
    elif action == "restore":
        target.write_bytes(b"original")
        journal.write_bytes(b"pending")
        sql.write_text("CREATE TABLE restored(x);\n")
    else:
        sql.write_text("BEGIN; CREATE TABLE sample(x);\n")
    result = subprocess.run(
        ["/bin/sh", "-eu", BOX / f"tasks/sqlite-{action.split('-')[0]}.sh"],
        env={
            "PATH": os.environ["PATH"],
            "SQLITE_DATABASE_PATH": str(target),
            "SQLITE_INIT_SQL": str(sql),
            "usage_file": str(sql),
        },
        capture_output=True,
    )
    assert result.returncode != 0
    if action == "restore":
        assert target.read_bytes() == b"original"
        assert journal.read_bytes() == b"pending"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".kitflow-*"))


def test_directory_dotenv_is_never_reviewed_or_overwritten(tmp_path, local, capsys):
    (local / "templates/.env").write_text("EXAMPLE=1")
    with (local / "kitflow-box.toml").open("a") as f:
        f.write('[[files]]\nid="nested"\npath="app"\ntemplate="templates"\n')
    (tmp_path / "app").mkdir()
    env = tmp_path / "app/.env"
    env.write_text("SYNTHETIC_SENTINEL")
    code = invoke(tmp_path, local, "init", "-c", "", "-y")
    assert "SYNTHETIC_SENTINEL" not in capsys.readouterr().out
    assert code == 0
    q = plan(tmp_path, Catalog(local), [], load_config(tmp_path), reset=True)
    assert "app/.env" not in reset.reset_files(q)
    assert env.read_text() == "SYNTHETIC_SENTINEL"


def test_retiring_task_does_not_move_user_keys(tmp_path):
    path = tmp_path / "mise.toml"
    path.write_text('[tasks.mine]\nrun = "mine"\n')
    cat = Catalog(FIXTURE)
    apply(plan(tmp_path, cat, ["ruff"], {}), {})
    marker = "# kitflow:end task.lint\n"
    path.write_text(path.read_text().replace(marker, marker + 'dir = "backend"\n'))
    assert mise.parse(path.read_text())["tasks"]["lint"]["dir"] == "backend"
    before = path.read_bytes()
    with pytest.raises(KitFlowError, match="task.lint"):
        apply(plan(tmp_path, cat, ["python"], load_config(tmp_path)), {})
    assert path.read_bytes() == before


def test_partial_json_edit_rejected_before_apply(tmp_path):
    selected = ["vscode-extension"]
    cat = Catalog(BOX)
    apply(plan(tmp_path, cat, selected, {}), {})
    name = ".vscode/launch.json"
    path = tmp_path / name
    original = (
        path.read_text()
        .replace(
            '"configurations": [',
            '"configurations": [\n    {\n      "name": "Group",\n      "nested": [',
        )
        .replace("  ]\n}", "      ]\n    }\n  ]\n}")
    )
    json.loads(original)
    path.write_text(original)
    q = plan(tmp_path, cat, selected, load_config(tmp_path), reset=True)
    files = reset.reset_files(q)
    assert len(files[name].edits) == 2
    with pytest.raises(KitFlowError, match="invalid JSON"):
        reset.select_reset(q, files, {name: {0}})
    assert path.read_text() == original


@pytest.mark.parametrize(
    "selected",
    [["tauri"], ["granian", "flask"], ["nuxt"], ["granian", "django"], ["gunicorn", "fastapi"]],
)
def test_new_project_does_not_offer_wrong_defaults(tmp_path, selected):
    cat = Catalog(BOX)
    apply(plan(tmp_path, cat, selected, {}), {})
    q = plan(tmp_path, cat, selected, load_config(tmp_path), reset=True)
    assert "mise.toml" not in preview_files(q)


@pytest.mark.parametrize(("old", "new"), [("sqlite", "postgresql"), ("postgresql", "sqlite")])
def test_switch_test_database(tmp_path, old, new):
    cat = Catalog(BOX)
    for name in (old, new):
        apply(plan(tmp_path, cat, ["pytest", "test-" + name], load_config(tmp_path)), {})
        data = mise.parse((tmp_path / "mise.toml").read_text())
        assert data["env"]["TEST_DATABASE_BACKEND"] == name


def test_undo_ignores_invalid_older_copy(tmp_path):
    for val in [b"first", b"second"]:
        f = tmp_path / "data"
        with history.backup(
            tmp_path, {"data": f.read_bytes() if f.exists() else None}, {"data": val}
        ):
            f.write_bytes(val)
    latest, old = history.entries(tmp_path)
    old.write_bytes(b"{")
    menus.show_history(tmp_path, True, lambda *_: "restore", cli.console, True)
    assert f.read_bytes() == b"first"
    assert not latest.exists()
    assert old.exists()


def test_missing_components_uses_empty_selection(tmp_path, capsys):
    (tmp_path / "kitflow.toml").write_text("schema=1\n[selection]\n")
    assert invoke(tmp_path, FIXTURE, "show", "files") == 0
    assert "README.md" in capsys.readouterr().out


def test_alternative_created_after_preview(tmp_path):
    q = plan(tmp_path, Catalog(BOX), ["knip"], {})
    (tmp_path / "knip.ts").write_text("export default {}")
    with pytest.raises(KitFlowError, match="knip.ts"):
        apply(q, {})
    assert not (tmp_path / "knip.json").exists()


def test_reconfigure_checks_broken_links(tmp_path, local):
    invoke(tmp_path, local, "init", "-c", "python", "-y")
    (local / "broken").symlink_to("missing")
    with pytest.raises(KitFlowError, match="broken"):
        invoke(tmp_path, local, "init", "-c", "ruff", "-y")
    assert not (tmp_path / "ruff.toml").exists()


@pytest.mark.parametrize("kind", ["json", "dotenv", "dotenv-shared"])
def test_invalid_composed_outputs(local, kind):
    with (local / "kitflow-box.toml").open("a") as f:
        f.write('[[files]]\nid="custom"\nfragments=[{template="piece"}]\n')
        if kind == "json":
            f.write('path="a.json"\n')
            (local / "piece").write_text('{"x":}')
        else:
            f.write(
                'path=".env.example"\nformat="dotenv"\nmise_defaults=true\n[[defaults]]\nid="example"\ntemplate="vars"\n'
            )
            (local / "piece").write_text("ABC=2")
            if kind == "dotenv-shared":
                f.write('[[defaults]]\nid="shared"\ntemplate="shared"\n')
                (local / "shared").write_text('[vars]\nshared="1"\n')
                (local / "vars").write_text('[env]\nABC="{{ vars.shared }}"\n')
            else:
                (local / "vars").write_text('[env]\nABC="1"\n')
    assert configuration_issues(local)


@pytest.mark.parametrize("command", ["check", "diff", "status"])
def test_incompatible_box_is_reported(tmp_path, local, command):
    invoke(tmp_path, local, "init", "-c", "", "-y")
    (local / ".migration").write_text("999")
    if command == "check":
        assert invoke(tmp_path, local, command) == 2
    else:
        with pytest.raises(KitFlowError, match="upgrade KitFlow"):
            invoke(tmp_path, local, command)


def test_noop_keeps_config_inode(tmp_path):
    invoke(tmp_path, FIXTURE, "init", "-c", "ruff", "-y")
    p = tmp_path / "kitflow.toml"
    before = p.stat()
    assert invoke(tmp_path, FIXTURE, "update", "-y") == 0
    assert os.path.samestat(p.stat(), before)

"""Exercise scripted inspection and safe project workflows."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from kitflow import box_update, cli, history, settings, source
from kitflow.catalog import KitFlowError
from kitflow.engine import load_config

BOX = Path(__file__).parent / "fixtures/catalog"


def run(root, *args, box=BOX):
    args = [*args, "-p", str(root)]
    if box:
        args += ["-b", str(box)]
    return cli.run(cli.parser().parse_intermixed_args(args))


def test_preview_and_machine_output(tmp_path, capsys):
    assert run(tmp_path, "init", "-c", "ruff", "--dry-run") == 0
    assert "ruff.toml" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
    run(tmp_path, "init", "-c", "ruff", "-y")
    f = tmp_path / "ruff.toml"
    f.write_text("line-length = 200\n")
    before = (tmp_path / "kitflow.toml").read_bytes()
    assert run(tmp_path, "update", "--dry-run") == 1
    assert run(tmp_path, "init", "-c", "python", "--dry-run") == 1
    assert f.read_text() == "line-length = 200\n"
    assert (tmp_path / "kitflow.toml").read_bytes() == before
    capsys.readouterr()
    for cmd in ("status", "diff"):
        assert run(tmp_path, cmd, "--json") == 1
        row = json.loads(capsys.readouterr().out)["changes"][0]
        assert row["path"] == "ruff.toml"
        assert row["conflict"]
        if cmd == "diff":
            assert "-line-length = 200" in row["diff"]
        else:
            assert "diff" not in row
    assert run(tmp_path, "check", "--json") == 0
    assert json.loads(capsys.readouterr().out)["issues"] == []
    f.write_text("invalid = [")
    assert run(tmp_path, "check", "--json") == 2
    assert json.loads(capsys.readouterr().out)["issues"]


def test_json_error_without_network(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["kitflow", "status", "--json", "-p", str(tmp_path)])
    assert cli.main() == 2
    assert "error" in json.loads(capsys.readouterr().out)
    monkeypatch.setattr(source, "initialize_box", lambda *_: pytest.fail("download"))
    with pytest.raises(KitFlowError):
        run(tmp_path, "init", "-c", "ruff", "--dry-run", box=None)


def test_why_explains_composition_and_ownership(tmp_path, capsys):
    run(tmp_path, "init", "-c", "ruff,django", "-y")
    capsys.readouterr()
    assert run(tmp_path, "why", "task.lint") == 0
    output = capsys.readouterr().out
    assert "ruff.sh" in output
    assert "django.sh" in output
    assert "KitFlow" in output
    assert "task.lint" in output
    (tmp_path / "ruff.toml").write_text("line-length=130\n")
    assert run(tmp_path, "why", "ruff.toml") == 0
    assert "Conflict" in capsys.readouterr().out
    assert run(tmp_path, "why", "mise.toml") == 0
    assert "env.PYTHONUNBUFFERED" in capsys.readouterr().out
    with pytest.raises(KitFlowError):
        run(tmp_path, "why", "unknown")


def test_profile_roundtrip_and_restrictions(tmp_path, capsys):
    first = tmp_path / "first"
    first.mkdir()
    second = tmp_path / "second"
    second.mkdir()
    run(first, "init", "-c", "ruff", "-y")
    config = first / "kitflow.toml"
    config.write_text(config.read_text().replace("excluded = []", 'excluded = ["ruff.toml"]'))
    assert run(first, "profile", "save", "backend", box=None) == 0
    with pytest.raises(KitFlowError):
        run(first, "profile", "save", "backend", box=None)
    with pytest.raises(KitFlowError):
        run(first, "profile", "save", "../outside", box=None)
    capsys.readouterr()
    assert run(second, "profile", "list", box=None) == 0
    assert "backend" in capsys.readouterr().out
    assert run(second, "profile", "apply", "backend", "--dry-run") == 0
    assert not list(second.iterdir())
    assert run(second, "profile", "apply", "backend", "-y") == 0
    assert load_config(second)["selection"] == load_config(first)["selection"]
    assert not (second / "ruff.toml").exists()
    assert not settings.box_path().exists()


def test_doctor_reports_missing_tools_without_running_them(tmp_path, monkeypatch, capsys):
    run(tmp_path, "init", "-c", "ruff", "-y")
    capsys.readouterr()
    monkeypatch.setenv("PATH", "")
    assert run(tmp_path, "doctor") == 2
    text = capsys.readouterr().out
    assert "mise" in text
    assert "ruff" in text
    assert not settings.box_path().exists()


def test_refresh_preview_and_rollback(tmp_path, monkeypatch, capsys):
    root = tmp_path / "local"
    incoming = tmp_path / "incoming"
    shutil.copytree(BOX, root / "standard")
    source.prepare_user_directories(root / "personal")
    shutil.copytree(BOX, incoming)
    path = root / "standard/templates/ruff.toml"
    old = path.read_bytes()
    (incoming / "templates/ruff.toml").write_text("line-length=150\n")
    (root / "personal/templates/ruff.toml").write_text("line-length=160\n")
    with (incoming / "kitflow-box.toml").open("a") as f:
        f.write('[[components]]\nid="extra"\nlabel="Extra"\ncategory="Tools"\n')
    monkeypatch.setattr(box_update, "seed_box", lambda dst: shutil.copytree(incoming, dst))
    before = box_update.snapshot(root)
    assert run(tmp_path, "refresh", "--dry-run", box=root) == 0
    output = capsys.readouterr().out
    assert "extra" in output
    assert "templates/ruff.toml" in output
    assert "personal" in output
    assert box_update.snapshot(root) == before
    assert run(tmp_path, "refresh", box=root) == 0
    assert path.read_bytes() != old
    monkeypatch.setattr(box_update, "seed_box", lambda *_: pytest.fail("download"))
    assert run(tmp_path, "refresh", "--rollback", "--dry-run", box=root) == 0
    assert path.read_bytes() != old
    assert run(tmp_path, "refresh", "--rollback", box=root) == 0
    assert path.read_bytes() == old
    assert (root / "personal/templates/ruff.toml").read_text() == "line-length=160\n"


def test_large_backup_checks_external_payload(tmp_path):
    path = tmp_path / "data"
    before = b"x" * 1024 * 1024
    path.write_bytes(before)
    with history.backup(tmp_path, {"data": before}, {"data": b"new"}):
        path.write_bytes(b"new")
    copy = history.entries(tmp_path)[0]
    assert copy.stat().st_size < 1024
    assert history.read_snapshot(tmp_path, copy)[1]["data"] == before
    payload = next(copy.with_suffix(".files").iterdir())
    payload.write_bytes(b"changed")
    with pytest.raises(KitFlowError, match="Invalid backup"):
        history.restore(tmp_path, copy, copy.read_bytes())
    assert path.read_bytes() == b"new"


def test_old_inline_history_can_be_restored(tmp_path):
    folder = history.directory(tmp_path)
    folder.mkdir(parents=True)
    item = folder / "1798209728458853000.json"
    item.write_text('{"old":{"file":true,"value":"b2xk","expected":null,"mode":384}}')
    history.restore(tmp_path, item, item.read_bytes())
    assert (tmp_path / "old").read_bytes() == b"old"
    assert (tmp_path / "old").stat().st_mode & 0o777 == 0o600


def test_apply_profile_respects_project_exclusions_and_conflicts(tmp_path):
    first = tmp_path / "first"
    first.mkdir()
    run(first, "init", "-c", "ruff", "-y")
    run(first, "profile", "save", "sample", box=None)
    path = settings.config_directory().with_name("kitflow-profiles") / "sample.toml"
    assert "state" not in path.read_text()
    assert str(first) not in path.read_text()
    second = tmp_path / "second"
    second.mkdir()
    custom = second / "ruff.toml"
    custom.write_text("line-length=91\n")
    assert run(second, "profile", "apply", "sample", "-y") == 2
    assert not (second / "kitflow.toml").exists()
    (second / "kitflow.toml").write_text(
        'schema=1\n[selection]\ncomponents=[]\nexcluded=["ruff.toml"]\n'
    )
    assert run(second, "profile", "apply", "sample", "-y") == 0
    assert load_config(second)["selection"]["excluded"] == ["ruff.toml"]
    assert custom.read_text() == "line-length=91\n"


def test_rollback_refuses_changed_files_and_preserves_previous(tmp_path, monkeypatch):
    root = tmp_path / "local"
    shutil.copytree(BOX, root / "standard")
    source.prepare_user_directories(root / "personal")

    def seed(dst):
        shutil.copytree(BOX, dst)
        (dst / "new").write_text("new")

    monkeypatch.setattr(box_update, "seed_box", seed)
    with pytest.raises(KitFlowError, match="No previous"):
        run(tmp_path, "refresh", "--rollback", box=root)
    run(tmp_path, "refresh", box=root)
    (root / "standard/new").write_text("local changes")
    before = box_update.snapshot(root)
    with pytest.raises(KitFlowError, match="changed"):
        run(tmp_path, "refresh", "--rollback", box=root)
    assert box_update.snapshot(root) == before


def test_refresh_archive_failure_keeps_both_versions(tmp_path, monkeypatch):
    root = tmp_path / "local"
    shutil.copytree(BOX, root / "standard")
    source.prepare_user_directories(root / "personal")

    def seed(dst):
        shutil.copytree(BOX, dst)
        (dst / "new").write_text("new")

    monkeypatch.setattr(box_update, "seed_box", seed)
    run(tmp_path, "refresh", box=root)
    before = box_update.snapshot(root)
    original = Path.rename

    def fail(path, dst):
        if path.name == "archive":
            raise OSError("cannot publish")
        return original(path, dst)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="cannot publish"):
        run(tmp_path, "refresh", "--rollback", box=root)
    assert box_update.snapshot(root) == before


def test_dry_run_stops_before_required_migration(tmp_path, monkeypatch):
    from kitflow import box_migrations

    local = Path(shutil.copytree(BOX, tmp_path / "local"))
    run(tmp_path, "init", "-c", "ruff", "-y", box=local)
    (local / ".migration").write_text("2")
    monkeypatch.setitem(box_migrations.MIGRATIONS, 2, lambda *_: None)
    before = box_update.snapshot(tmp_path)
    assert run(tmp_path, "update", "--dry-run", "-y", box=local) == 1
    assert box_update.snapshot(tmp_path) == before


def test_manual_reset_honors_jsonc_policy(tmp_path):
    from kitflow import reset
    from kitflow.catalog import Catalog
    from kitflow.engine import apply, plan

    catalog = Catalog(Path(__file__).parents[1] / "box")
    selected = ["typescript", "vscode-extension"]
    apply(plan(tmp_path, catalog, selected, {}), {})
    file = tmp_path / "tsconfig.json"
    before = file.read_bytes()
    file.write_text('{"local": true}')
    q = plan(tmp_path, catalog, selected, load_config(tmp_path), reset=True)
    choices = reset.reset_files(q)
    reset.select_reset(q, choices, {"tsconfig.json": {0}})
    apply(q, {})
    assert file.read_bytes() == before


@pytest.mark.parametrize("source", ["user", "edited"])
def test_switch_keeps_custom_backend(tmp_path, source):
    box = Path(__file__).parents[1] / "box"
    f = tmp_path / "mise.toml"
    if source == "user":
        f.write_text('[env]\nTEST_DATABASE_BACKEND="sqlite"\n')
    run(tmp_path, "init", "-c", "pytest,test-sqlite", "-y", box=box)
    if source == "edited":
        f.write_text(
            f.read_text().replace(
                'TEST_DATABASE_BACKEND = "sqlite"', 'TEST_DATABASE_BACKEND = "custom"'
            )
        )
    run(tmp_path, "init", "-c", "pytest,test-postgresql", "-y", box=box)
    from kitflow.mise import parse

    assert parse(f.read_text())["env"]["TEST_DATABASE_BACKEND"] == (
        "sqlite" if source == "user" else "custom"
    )


def test_cleanup_only_discards_managed_payloads(tmp_path):
    path = tmp_path / "data"
    path.write_bytes(b"old")
    with history.backup(tmp_path, {"data": b"old"}, {"data": b"new"}):
        path.write_bytes(b"new")
    manifest = history.entries(tmp_path)[0]
    folder = manifest.with_suffix(".files")
    extra = folder / "notes"
    extra.write_bytes(b"user")
    history.restore(tmp_path, manifest, manifest.read_bytes())
    assert path.read_bytes() == b"old"
    assert list(folder.iterdir()) == [extra]
    assert extra.read_bytes() == b"user"


def test_profile_does_not_split_invalid_ids(tmp_path):
    from kitflow import profiles

    folder = profiles.directory()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bad.toml").write_text('schema=1\n[selection]\ncomponents=["python,ruff"]\n')
    target = tmp_path / "project"
    target.mkdir()
    with pytest.raises(KitFlowError, match="Invalid component ID"):
        run(target, "profile", "apply", "bad", "-y")
    assert not list(target.iterdir())


def test_doctor_checks_static_directories(tmp_path, capsys):
    run(tmp_path, "init", "-c", "ruff", "-y")
    path = tmp_path / "mise.toml"
    path.write_text('[vars]\nproject_root = "absent"\n' + path.read_text())
    capsys.readouterr()
    assert run(tmp_path, "doctor") == 2
    assert "absent" in capsys.readouterr().out


def test_refresh_preview_handles_invalid_old_rules(tmp_path):
    before = {"kitflow-box.toml": b"[bad"}
    after = {"kitflow-box.toml": b'schema=1\n[[steps]]\nid="add"'}
    assert "~ kitflow-box.toml" in list(box_update.describe_changes(tmp_path, before, after))


def test_version_only_change_and_incompatible_rollback(tmp_path, capsys):
    local = Path(shutil.copytree(BOX, tmp_path / "local"))
    version = local / ".version"
    version.write_text("2\n")
    run(tmp_path, "init", "-c", "ruff", "-y", box=local)
    capsys.readouterr()
    version.write_text("3\n")
    for command in ("status", "diff"):
        assert run(tmp_path, command, "--json", box=local) == 1
        report = json.loads(capsys.readouterr().out)
        assert report["project_version"] == 2
        assert report["box_version"] == 3
        assert report["changes"] == []
    version.write_text("1\n")
    assert run(tmp_path, "check", "--json", box=local) == 2
    assert "Project uses Box 2" in json.loads(capsys.readouterr().out)["issues"][0]["message"]


def test_doctor_handles_invalid_mise_encoding(tmp_path, capsys):
    run(tmp_path, "init", "-c", "ruff", "-y")
    capsys.readouterr()
    (tmp_path / "mise.toml").write_bytes(b"\xff\xff")
    assert run(tmp_path, "doctor") == 2
    assert "mise.toml" in capsys.readouterr().out


def test_json_diff_hides_nested_environment(tmp_path, capsys):
    local = Path(shutil.copytree(BOX, tmp_path / "local"))
    (local / "templates/.env").write_text("SECRET=hidden-in-diff\n")
    run(tmp_path, "init", "-c", "ruff", "-y", box=local)
    with (local / "kitflow-box.toml").open("a") as f:
        f.write('[[files]]\nid="private"\npath="app/.env"\ntemplate="templates/.env"\n')
    capsys.readouterr()
    assert run(tmp_path, "diff", "--json", box=local) == 1
    data = capsys.readouterr().out
    assert "hidden-in-diff" not in data
    assert json.loads(data)["changes"][0]["diff"] == ""

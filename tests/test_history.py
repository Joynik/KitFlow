"""Check that rejected restores leave both project and backup intact."""

import pytest

from kitflow import history
from kitflow.catalog import KitFlowError


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "notes"
    path.write_bytes(b"before")
    with history.backup(tmp_path, {"notes": b"before"}, {"notes": b"after"}):
        path.write_bytes(b"after")
    return history.entries(tmp_path)[0]


@pytest.mark.parametrize("change", ["edited", "superseded"])
def test_restore_rejects_stale_preview(tmp_path, saved, change):
    preview = saved.read_bytes()
    if change == "edited":
        saved.write_bytes(preview + b"\n")
    else:
        newer = saved.with_name(f"{int(saved.stem) + 1}.json")
        newer.write_bytes(preview)
    backups = {p: p.read_bytes() for p in history.entries(tmp_path)}
    with pytest.raises(KitFlowError, match="History changed"):
        history.restore(tmp_path, saved, preview)
    assert (tmp_path / "notes").read_bytes() == b"after"
    assert {p: p.read_bytes() for p in history.entries(tmp_path)} == backups


@pytest.mark.parametrize(
    "broken",
    [
        b"{",
        b"{}",
        b'{"notes":{"file":true,"expected":"short"}}',
        b'{"notes":{"file":true,"expected":null,"value":"!","mode":420}}',
        b'{"notes":{"file":false,"expected":null,"value":"target","mode":512}}',
        b'{".env":{"file":false,"expected":null,"value":null,"mode":null}}',
        b'{"mise.toml":{"file":false,"expected":null,"value":"link","mode":420}}',
    ],
)
def test_invalid_backup_preserves_files(tmp_path, saved, broken):
    saved.write_bytes(broken)
    with pytest.raises(KitFlowError, match="Invalid backup"):
        history.restore(tmp_path, saved, broken)
    assert (tmp_path / "notes").read_bytes() == b"after"
    assert saved.read_bytes() == broken
    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / "mise.toml").exists()


def test_reject_backup_inside_project(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    with (
        pytest.raises(KitFlowError, match="outside the project"),
        history.backup(tmp_path, {}, {"notes": b"after"}),
    ):
        pytest.fail("Writes must not begin")
    assert not state.exists()


def test_reject_snapshot_outside_history(tmp_path, saved):
    outside = tmp_path / "copy.json"
    outside.write_bytes(saved.read_bytes())
    with pytest.raises(KitFlowError, match="Invalid backup path"):
        history.read_snapshot(tmp_path, outside)
    assert outside.read_bytes() == saved.read_bytes()

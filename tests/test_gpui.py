"""Check desktop settings without opening windows or touching real projects."""

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from kitflow import cli, inspection, manifests
from kitflow.catalog import Catalog, KitFlowError
from kitflow.check import configuration_issues
from kitflow.engine import apply, load_config, plan, preview_files
from kitflow.wizard import Wizard

BOX = Path(__file__).resolve().parents[1] / "box"


@pytest.fixture(scope="module")
def catalog():
    return Catalog(BOX)


def configure(root, catalog, names):
    result = plan(root, catalog, names, load_config(root))
    apply(result, {})
    return tomllib.loads((root / "mise.toml").read_text())


def test_desktop_choices_and_dependencies(catalog):
    assert catalog.resolve(["gpui"]) == ["rust", "gpui"]
    with pytest.raises(KitFlowError, match="conflicts"):
        catalog.resolve(["tauri", "gpui"])
    wizard = Wizard(catalog, ["rust"], [])

    def options():
        return {choice for step in wizard.steps() for choice in wizard.choices(step)}

    assert {"gpui", "tauri"} <= options()
    assert "gpui-component" not in options()
    wizard.toggle("gpui")
    assert {"gpui-component", "gpui-starter", "gpui-inspector", "gpui-test-support"} <= options()
    wizard.toggle("gpui-component")
    wizard.toggle("tauri")
    assert wizard.chosen == {"rust", "javascript", "bun", "tauri"}
    wizard.toggle("gpui")
    assert "tauri" not in wizard.chosen
    assert "gpui" in wizard.chosen


def test_gpui_settings_only_and_second_plan(tmp_path, catalog):
    settings = configure(tmp_path, catalog, ["gpui"])
    assert settings["vars"]["rust_directory"] == "."
    assert {"app:build", "start", "app:bundle", "app:doctor", "build", "typecheck"} <= settings[
        "tasks"
    ].keys()
    assert "test" not in settings["tasks"]
    assert not (tmp_path / "package.json").exists()
    assert not (tmp_path / "src").exists()
    manifest = tomllib.loads((tmp_path / "Cargo.toml").read_text())
    assert set(manifest["dependencies"]) == {"gpui", "gpui_platform"}
    assert "font-kit" in manifest["dependencies"]["gpui_platform"]["features"]
    assert not preview_files(plan(tmp_path, catalog, ["gpui"], load_config(tmp_path)))
    assert not configuration_issues(BOX, tmp_path)


@pytest.mark.parametrize("component", [True, False])
def test_new_example_is_optional_and_never_replaces_source(tmp_path, catalog, component):
    (tmp_path / "mise.toml").write_text('[vars]\nrust_directory="rust app"\n')
    selected = ["gpui-starter", "gpui-inspector", "gpui-test-support", "rust-tests"]
    if component:
        selected.append("gpui-component")
    settings = configure(tmp_path, catalog, selected)
    assert "test" in settings["tasks"]
    base = tmp_path / "rust app"
    main = base / "src/main.rs"
    assert ("gpui_component::init" in main.read_text()) is component
    assert not (base / "main.rs").exists()
    deps = tomllib.loads((base / "Cargo.toml").read_text())["dependencies"]
    assert ("gpui-component" in deps) is component
    assert {"inspector", "test-support"} <= set(deps["gpui_platform"]["features"])
    main.write_text("fn main() { /* mine */ }\n")
    configure(tmp_path, catalog, selected)
    assert "mine" in main.read_text()
    assert "rust app/src/main.rs" not in preview_files(
        plan(tmp_path, catalog, selected, load_config(tmp_path), reset=True)
    )
    main.unlink()
    configure(tmp_path, catalog, selected)
    assert not main.exists()


def test_existing_crate_does_not_gain_an_entry_point(tmp_path, catalog):
    (tmp_path / "Cargo.toml").write_text('[package]\nname="lib"\nversion="0.1.0"\n')
    configure(tmp_path, catalog, ["gpui-starter"])
    assert not (tmp_path / "src/main.rs").exists()


@pytest.mark.parametrize(("first", "second"), [("tauri", "gpui"), ("gpui", "tauri")])
def test_switch_updates_only_automatic_paths(tmp_path, catalog, first, second):
    paths = {"gpui": "Cargo.toml", "tauri": "src-tauri/Cargo.toml"}
    roots = {"gpui": ".", "tauri": "src-tauri"}
    configure(tmp_path, catalog, [first])
    old = tmp_path / paths[first]
    before = old.read_bytes()
    source = old.parent / "src/main.rs"
    source.parent.mkdir()
    source.write_text("fn main() {}")
    changed = configure(tmp_path, catalog, [second])
    assert changed["vars"]["rust_directory"] == roots[second]
    assert old.read_bytes() == before
    assert source.read_text() == "fn main() {}"
    assert not (tmp_path / roots[second] / "src/main.rs").exists()
    assert (tmp_path / paths[second]).exists()
    assert ("tauri dev" in changed["tasks"]["start"]["run"]) is (second == "tauri")
    assert ("app:bundle" in changed["tasks"]) is (second == "gpui")
    assert not preview_files(plan(tmp_path, catalog, [second], load_config(tmp_path)))
    again = configure(tmp_path, catalog, [first])
    assert again["vars"]["rust_directory"] == roots[first]


@pytest.mark.parametrize("custom", ["apps/desktop", "src-tauri"])
def test_switch_keeps_preexisting_path(tmp_path, catalog, custom):
    (tmp_path / "mise.toml").write_text(f'[vars]\nrust_directory="{custom}"\n')
    configure(tmp_path, catalog, ["tauri"])
    m = configure(tmp_path, catalog, ["gpui"])
    assert m["vars"]["rust_directory"] == custom
    assert not (tmp_path / "Cargo.toml").exists()
    assert "gpui_platform" in (tmp_path / custom / "Cargo.toml").read_text()


def test_switch_preserves_edited_directory(tmp_path, catalog):
    configure(tmp_path, catalog, ["gpui"])
    path = tmp_path / "mise.toml"
    path.write_text(path.read_text().replace('rust_directory = "."', 'rust_directory = "custom"'))
    assert configure(tmp_path, catalog, ["tauri"])["vars"]["rust_directory"] == "custom"
    assert (tmp_path / "custom/Cargo.toml").is_file()


def test_virtual_workspace_needs_member_path(tmp_path, catalog):
    manifest = tmp_path / "Cargo.toml"
    original = '[workspace]\nmembers=["app"]\n'
    manifest.write_text(original)
    with pytest.raises(KitFlowError, match="rust_directory"):
        configure(tmp_path, catalog, ["gpui"])
    assert not (tmp_path / "kitflow.toml").exists()
    (tmp_path / "mise.toml").write_text('[vars]\nrust_directory="app"\n')
    configure(tmp_path, catalog, ["gpui"])
    assert manifest.read_text() == original
    assert "gpui_platform" in (tmp_path / "app/Cargo.toml").read_text()


@pytest.mark.parametrize(
    "source", ["workspace=true", 'path="../platform"', 'git="https://example.org/gpui"']
)
def test_cargo_feature_merge_preserves_sources(source):
    original = f'[dependencies]\ngpui_platform={{{source}, features=["custom"]}} # keep\n'.encode()
    patch = b'[dependencies]\ngpui_platform={version="0.3.0",features=["font-kit"]}\n'
    output = manifests.render_manifest("Cargo.toml", original, (patch,))
    assert b"# keep" in output
    entry = tomllib.loads(output.decode())["dependencies"]["gpui_platform"]
    assert "version" not in entry
    assert entry["features"] == ["custom", "font-kit"]
    assert manifests.render_manifest("Cargo.toml", output, (patch,)) == output


def test_desktop_choices_do_not_remove_needed_dependencies(catalog):
    assert cli.desktop_cleanup(catalog, ["rust", "gpui", "javascript", "bun"]) == {
        "bun",
        "javascript",
    }
    assert not cli.desktop_cleanup(catalog, ["rust", "gpui", "javascript", "bun", "bun-tests"])
    assert cli.desktop_cleanup(catalog, ["rust", "gpui", "javascript", "bun", "typescript"]) == {
        "bun"
    }


def test_gpui_doctor_reports_host_prerequisites(tmp_path, monkeypatch):
    monkeypatch.setattr(inspection.sys, "platform", "darwin")
    issues = []
    tools = set(inspection.project_tools(tmp_path, ["gpui", "rust"], {}, issues))
    assert {"cargo", "rustc", "xcrun", "xcodebuild"} <= tools


def test_gpui_commands_respect_binary_and_directory(tmp_path, catalog):
    (tmp_path / "mise.toml").write_text('[vars]\nrust_directory="ui app"\nrust_binary="my-app"\n')
    tasks = configure(tmp_path, catalog, ["gpui"])["tasks"]
    cargo = tmp_path / "cargo"
    cargo.write_text(
        f"#!{sys.executable}\nimport sys,os,json\nprint(json.dumps([os.getcwd(),*sys.argv[1:]]))\n"
    )
    cargo.chmod(0o755)
    for task, verb in (("start", "run"), ("app:build", "build")):
        result = subprocess.run(
            ["/bin/sh", "-c", tasks[task]["run"]],
            capture_output=True,
            text=True,
            check=True,
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "PROJECT_RUST_DIRECTORY": str(tmp_path / "ui app"),
                "RUST_BINARY": "my-app",
            },
        )
        cwd, command, *args = json.loads(result.stdout)
        assert Path(cwd).resolve() == (tmp_path / "ui app").resolve()
        assert command == verb
        assert args[args.index("--bin") + 1] == "my-app"
        assert ("--release" in args) is (verb == "build")


def test_starter_is_clean_after_init_and_never_created_during_switch(tmp_path, catalog):
    configure(tmp_path, catalog, ["gpui-starter"])
    state = load_config(tmp_path)
    assert not plan(tmp_path, catalog, ["gpui-starter"], state).changes
    source = tmp_path / "src/main.rs"
    source.unlink()
    configure(tmp_path, catalog, ["tauri"])
    configure(tmp_path, catalog, ["gpui-starter"])
    assert not source.exists()


def test_switch_preview_no_duplicates_or_writes(tmp_path, catalog):
    configure(tmp_path, catalog, ["gpui"])
    before = (tmp_path / "mise.toml").read_bytes()
    planned = plan(tmp_path, catalog, ["tauri"], load_config(tmp_path))
    assert (
        len([change for change in planned.changes if change.artifact.id == "defaults.rust-tauri"])
        == 1
    )
    assert "src-tauri/Cargo.toml" in preview_files(planned)
    assert not (tmp_path / "src-tauri").exists()
    assert (tmp_path / "mise.toml").read_bytes() == before


def test_explicit_rename_does_not_create_duplicate_cargo_dependency():
    source = b'[dependencies]\nui={package="gpui", path="vendor/gpui"}\n'
    result = manifests.render_manifest("Cargo.toml", source, (b'[dependencies]\ngpui="0.3.0"\n',))
    assert result == source


def test_string_version_is_preserved_when_adding_cargo_features():
    source = b'[dependencies]\ngpui_platform = "=0.3.0" # keep version\n'
    patch = b'[dependencies]\ngpui_platform={version="0.3.0",features=["font-kit"]}\n'
    result = manifests.render_manifest("Cargo.toml", source, (patch,))
    assert b"# keep version" in result
    assert tomllib.loads(result.decode())["dependencies"]["gpui_platform"] == {
        "version": "=0.3.0",
        "features": ["font-kit"],
    }


@pytest.mark.parametrize("answer", ["cancel", "keep", "remove"])
def test_setup_prompts_before_dropping_unused_tools(tmp_path, catalog, monkeypatch, answer):
    from kitflow import tui
    from kitflow.navigator import Selection

    configure(tmp_path, catalog, ["tauri"])
    config = tmp_path / "kitflow.toml"
    before = config.read_bytes()
    monkeypatch.setattr(
        tui.Configurator, "run", lambda self: Selection(["javascript", "bun", "rust", "gpui"], [])
    )

    def choose(title, options, default):
        assert [key for key, _ in options] == ["keep", "remove", "cancel"]
        assert default == "keep"
        assert "Bun" in title
        return answer

    monkeypatch.setattr(cli, "choose_action", choose)
    args = cli.parser().parse_args(["init"])
    result = cli.configure_project(args, tmp_path, catalog, load_config(tmp_path), before, True)
    assert config.read_bytes() == before
    if answer == "cancel":
        assert result is None
    else:
        assert result
        assert ("bun" in result.selected) is (answer == "keep")
        assert ("javascript" in result.selected) is (answer == "keep")


@pytest.mark.skipif(sys.platform != "darwin", reason="Native macOS application packaging")
def test_bundle_uses_cargo_output_and_protects_foreign_apps(tmp_path, catalog):
    import plistlib
    import shutil

    tasks = configure(tmp_path, catalog, ["gpui"])["tasks"]
    executable = tmp_path / "target/release/custom"
    executable.parent.mkdir(parents=True)
    shutil.copyfile("/usr/bin/true", executable)
    executable.chmod(0o755)
    cargo = tmp_path / "cargo"
    cargo.write_text(
        f'#!{sys.executable}\nimport json\nprint(json.dumps({{"reason":"compiler-artifact","target":{{"kind":["bin"]}},"executable":{str(executable)!r}}},separators=(",",":")))\n'
    )
    cargo.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PROJECT_RUST_DIRECTORY": str(tmp_path),
        "GPUI_APP_NAME": "Test & Demo",
        "GPUI_BUNDLE_ID": "local.test",
        "GPUI_APP_VERSION": "2.3.4",
        "GPUI_ICON": "",
    }

    def bundle():
        return subprocess.run(
            ["/bin/sh", "-c", tasks["app:bundle"]["run"]], env=env, capture_output=True, text=True
        )

    app = executable.parent / "Test & Demo.app"
    app.mkdir()
    sentinel = app / "custom"
    sentinel.write_bytes(b"untouched")
    assert bundle().returncode == 2
    assert sentinel.read_bytes() == b"untouched"
    app.rename(tmp_path / "private")
    for _ in range(2):
        result = bundle()
        assert result.returncode == 0, result.stderr
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        assert info["CFBundleExecutable"] == "custom"
        assert info["CFBundleVersion"] == "2.3.4"
        assert info["CFBundleName"] == "Test & Demo"
        assert info["CFBundleIdentifier"] == "local.test"
        assert (app / "Contents/MacOS/custom").is_file()
    # An interrupt between renames must not remove the last working bundle.
    move = tmp_path / "mv"
    move.write_text(
        '#!/bin/sh\n/bin/mv "$@" || exit 1\ncase "$2" in */previous.app) kill -TERM "$PPID";; esac\n'
    )
    move.chmod(0o755)
    assert bundle().returncode != 0
    assert (app / "Contents/MacOS/custom").is_file()
    env["GPUI_APP_NAME"] = "../escape"
    assert bundle().returncode == 2
    assert not (tmp_path / "target/escape.app").exists()

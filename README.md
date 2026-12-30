# KitFlow

KitFlow is a Python CLI for starting projects and maintaining configuration standards. Select
components in a keyboard and mouse-driven interface, review the plan, and apply templates. The first
use downloads an example box. Run `kitflow refresh` to refresh the standard box; project commands
use your local files.

## Install with Homebrew

```bash
brew install joynik/tap/kitflow
```

After a Homebrew upgrade, the next `kitflow`, `kitflow init` or `kitflow update` refreshes the
standard Box automatically. This preserves personal overrides and leaves project updates to you.

Run `kitflow settings` to choose English (default), Russian or Ukrainian, adjust the theme and
configure backups. Run `kitflow` for the interactive menu. Use `kitflow history` to inspect previous
changes and `kitflow undo` to review the latest backup before restoring it. See the
[settings and backup guide](src/kitflow/INSTRUCTION.md#personal-settings).

## Install from source

Requires Python 3.14 and uv:

```bash
uv tool install .
```

## Example

```bash
kitflow
kitflow init
kitflow update --dry-run
kitflow why task.lint
kitflow doctor
kitflow update
kitflow -i
```

Use `status --json`, `diff --json` and `check --json` in scripts. Save a selection with
`kitflow profile save backend`. Preview it in another project with
`kitflow profile apply backend --dry-run`. See
[previews, profiles and diagnostics](src/kitflow/INSTRUCTION.md#previews-profiles-and-diagnostics)
for exit codes and Box rollback.

From this checkout, test unpublished templates with
`uv run kitflow init --project /path/to/project --box ./box`. See
[the user instructions](src/kitflow/INSTRUCTION.md) and [the box format](docs/CATALOG.md).

## Dart and Flutter

Choose **Dart** under Languages. Add **Flutter** for a Flutter project. KitFlow uses the existing
`pubspec.yaml` and leaves source files untouched. See
[setup and build targets](src/kitflow/INSTRUCTION.md#dart-and-flutter).

## Rust desktop applications

Select Rust and choose Tauri or GPUI. To try a GPUI Component window in an empty directory:

```bash
kitflow init -c gpui-component,gpui-starter -y
mise run app:doctor
mise run start
```

For an existing project, use **Change setup** to keep unrelated selections. See
[desktop settings and macOS bundles](src/kitflow/INSTRUCTION.md#rust-desktop-applications).

## Develop and build

```bash
uv sync
uv run pytest -q
ruff check src tests scripts
ruff format --check src tests scripts
ty check src tests scripts
uv build
uv run --group build python scripts/build_standalone.py
```

`uv build` creates Python package distributions. The build script uses Nuitka standalone and creates
a platform-specific directory and installation archive in `dist/`. It requires a C compiler; Linux
standalone builds also require `patchelf`. Build separately on each target operating system and
architecture. The standalone application includes its runtime and dependencies, but no box
templates.

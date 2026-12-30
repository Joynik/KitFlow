# Using KitFlow

KitFlow generates project configuration and composes tasks for mise. Install the tools separately.

```text
Prepare the box → Choose project components → Configure mise → Run tasks → Review updates
```

## Box setup

Run `kitflow` once. It downloads the standard Box to `~/.config/kitflow/standard/` and creates
`personal/` alongside it. With `XDG_CONFIG_HOME` set, the root is `$XDG_CONFIG_HOME/kitflow`.

Copy `standard/templates/ruff.toml` to `personal/templates/ruff.toml` to customize Ruff. Use
`personal/kitflow-box.toml` to add, replace or disable rules. See the
[catalog reference](https://github.com/Joynik/KitFlow/blob/main/docs/CATALOG.md).

You can point `personal/` at a directory in your Obsidian vault with a symbolic link. Move your
personal Box into the vault first, then create the link at its former location. KitFlow can also
read a linked `standard/` directory. Keep `standard/` as an ordinary directory for
`kitflow refresh`.

`kitflow refresh` replaces only the downloaded standard Box. Both `update` and `refresh` stop and
identify any inaccessible Box link.

## Personal settings

Run `kitflow settings` before or after the first Box download. F2 opens the same settings from a
menu. Use Up/Down to select a setting and Left/Right to change it. Preview the language and colors
before saving. **Defaults** resets the preview. Escape asks before discarding changes. Reopen a menu
to refresh all its labels. English is the fallback for untranslated content. The offline guide
follows the interface language. To override it, add `INSTRUCTION.ru.md`, `INSTRUCTION.uk.md` or
`INSTRUCTION.en.md` in `personal/`. A personal `INSTRUCTION.md` takes priority over bundled guides
for all other languages.

Settings live in `$XDG_CONFIG_HOME/kitflow/kitflow.toml` (normally
`~/.config/kitflow/kitflow.toml`). The project file with the same name tracks components and
ownership separately. All personal settings are optional.

```toml
[interface]
language = "en" # en, ru, uk
theme = "dark" # dark, light
accent = "green" # green, blue, purple, orange, cyan, mono
show_hints = true
show_description = true

[diff]
layout = "auto" # auto, horizontal, vertical
line_numbers = true
word_highlight = true
context = 3 # surrounding lines in compact mode: 0, 3, 5, 10

[update]
auto_refresh_box = true
show_summary = true
show_unchanged = false

[init]
select_recommended = true

[backup]
enabled = true
limit = 5 # 1, 5, 10, 20
```

In an interactive terminal, `kitflow` opens the main menu. ? shows help. Press / and enter a search
term to jump to a matching component, menu item or file. Direct commands remain available for
scripts. Use `kitflow -i` to read this guide offline.

## History and undo

By default KitFlow stores up to five sets of changed project files in
`$XDG_STATE_HOME/kitflow/history/` (normally `~/.local/state/kitflow/history/`). Keep this directory
outside the project. Backups are private to your account but unencrypted. They can include
confidential project data. KitFlow excludes files named `.env`. Disabling backups leaves existing
copies in place.

Keep each new JSON snapshot together with its matching `.files` directory, if present. KitFlow
checks file contents against recorded hashes before restoring. It also reads older inline backups.
Older versions cannot restore the new format.

Run `kitflow history` to browse snapshots or `kitflow undo` to open the latest one. Select a file to
compare it with its previous version. Confirm **Undo latest change** to restore the latest set and
remove that snapshot. KitFlow stops if affected file contents or permissions changed since the
operation. Undo can remove files created by KitFlow. It leaves `.env` and empty directories in
place. A Box migration and a later update are separate operations. History is specific to the
absolute project path.

## Project setup and updates

Run `kitflow init` in the project. Choose one or more languages, then the applicable frameworks,
platforms and tools. A framework is optional. The wizard adds required dependencies, selects
recommendations when their steps open and lets you deselect them. Existing selections keep earlier
deselections; new choices can introduce recommendations.

- Use Up/Down to move and Enter/Space to toggle. Right advances; Left returns. Mouse clicks work.
- Tab and Shift+Tab cycle through the content and actions. Ctrl+S opens the review. Scroll with the
  arrows, Page Up, Page Down, Home or End. Choose **Review files** to inspect and confirm the plan.
  Escape cancels.
- KitFlow saves resolved components and ownership checksums in `kitflow.toml`. Keep its state
  tables. Edit the selection with `init`, **Change setup**, or by editing the component list and
  running `update`.

The standard Box has a numbered revision. `kitflow refresh` downloads it without changing projects.
`kitflow update` applies local templates to the project. Confirm required migrations separately.
Confirmed migrations remain applied if you cancel the next step.

KitFlow shows a version transition only when the revisions differ. Changes to personal templates or
local files can require an update even at the same revision. When there is nothing to apply,
automatic updates are disabled in the menu. Manual review remains available.

Use Esc to return one level and Q to leave the root menu. In **Manage files**, press Tab to cycle
through all entries, changes, conflicts, KitFlow and user ownership. Press / to filter rows by text.
Submit an empty query to clear it. Enter opens actions for the highlighted row.

Use schema 4 in `kitflow-box.toml` and assign each task fragment and environment entry a unique ID
in its section. Store file names in `selection.excluded`. Keep the project schema at 1.

`kitflow update` offers:

| Action | Result |
| --- | --- |
| **Update project** | Apply box changes for the saved selection. Show a plan when there are changes |
| **Choose changes manually** | Compare versions and choose individual changes or whole files |
| **Change setup** | Open the wizard with the current selection |
| **Manage files** | Compare individual files and change who manages a file or mise entry |
| **Exit** | Cancel remaining changes. Confirmed migrations stay applied |

In **Choose changes manually**, all boxes start unchecked. Creation-only files are marked.

1. Use Enter or Right to review a file. Use Space on the file list to select the whole file.
2. Move through edits with Up/Down. Compare current and proposed content side by side, or stacked in
   a narrow terminal. Use Space or Enter to select an edit; Left returns to files.
3. Choose **Apply selected** to confirm. Escape returns to files, then asks before discarding
   selections. KitFlow validates the resulting TOML and JSON and checks that files still match the
   version you reviewed.

Text files offer groups of changed lines. Binary files and links are selected as whole entries. For
`mise.toml`, select a managed task, environment entry or box-defined setting. Detached tasks and
settings outside the box defaults are preserved. Skipped changes can be reviewed later.

Press N or P to move through changes, V to switch the layout and F6 to collapse unchanged lines. For
a personal file template with a standard counterpart, F5 switches between the project comparison and
a read-only comparison of both templates. The title identifies the template path for directly
sourced files. Generated files can combine multiple sources. Use **Inspect plan** before confirming
a regular update to revisit individual entries.

### Ownership and conflicts

Ordinary updates delete unchanged files from removed components after confirmation. Modified files
require a decision. **Update project** compares the current file with the proposed version. Red
highlights removed lines and green highlights added lines. Choose **Use Box version** or
**Delete file** to accept the proposal, **Skip once** to defer, **Keep as user-owned** to stop
management, or **Back** to cancel the plan. Confirm the plan to save decisions. During initial
setup, KitFlow adopts identical files. For untracked conflicts, choose who will manage the file or
exit.

- **Creation-only files** such as `README.md` and `pyproject.toml` are created when absent. Ordinary
  updates preserve them. Language manifests also accept missing dependency and configuration entries
  for selected tools. KitFlow keeps existing values and leaves these entries in place if you later
  deselect the tool.
- **Ignore files** (`.gitignore`, `.dockerignore`, `.vscodeignore`) update only inside `# <kitflow>`
  / `# </kitflow>`. Put personal rules inside `# <user>` / `# </user>`. Missing or damaged KitFlow
  markers leave the file untouched. To opt in an existing file, add an empty KitFlow block above
  your rules, then restore management with `init -m .gitignore` if excluded. If an existing
  extension manifest has a `files` list, remove it before packaging with `.vscodeignore`. Move any
  packaging rules you still need into the user block.
- **`mise.toml`** uses marked tasks and environment entries. Remove both markers to take ownership
  of an entry. Ordinary updates preserve vars, env and settings. Deselecting a component removes
  keys KitFlow added for it, even after edits, unless another selected component needs them. Keys
  without ownership records stay in place unless a confirmed migration covers them. If you skip
  removing a departing mise task, its settings stay until you remove the task.
- **Environment files** are optional. In **Environments**, select **Create .env.example** to
  generate an example from the selected mise defaults and application fragments. To configure the
  project through `.env`, run `mise run env:local` once and edit the copy. Leave **Create .env**
  unchecked for this workflow. Select it to start with an empty local file instead. KitFlow
  preserves an existing `.env`. Edit custom fragments in your box under `templates/gitignore/`,
  `templates/dockerignore/`, `templates/vscodeignore/` or `templates/env/`.

## Run and configure mise tasks

Run `mise run help` to list the tasks your project actually has. Shared tasks combine fragments from
the selected components.

| Task | Purpose |
| --- | --- |
| `check` | Run lint, format, type and configured migration or schema checks without fixes |
| `check-unused`, `check-deps` | Report potentially unused code or dependency issues for selected tools |
| `lint`, `lint-fix` | Report lint problems or apply supported fixes |
| `format-check`, `format` | Check formatting or rewrite files |
| `typecheck`, `test` | Check types or run selected test runners |
| `verify` | Run configured checks, application checks and tests in order |
| `build`, `build-release` | Build selected components or optimized native output |
| `frontend:dev`, `frontend:run`, `backend:run` | Start the selected application or preview |

Run a task as `mise run TASK`. Checks stop on failure and may write normal tool caches or outputs.
Aggregate checks call the existing tasks, including user overrides. Tool prerequisites still apply:
Clippy fixes require a clean working tree. Django and djLint use uv, which may sync the environment.
djLint scans `templates/` by default. Initial `[settings]` sets `task.quiet = true` to hide command
echoes while keeping tool output. Add it manually to an older project if desired.

The standard Box sets `task_config.shell = "sh -o errexit -c"` for its POSIX shell tasks. New
projects receive it during init. Existing projects can accept the missing setting in
**Choose changes manually**. KitFlow preserves a shell already set in the project.

Install the project's development dependencies before running its optional code and dependency
checks. For a uv project, run `uv sync`; for a Bun project, run `bun install`. For Cargo Machete,
run `mise run install-cargo-machete` once to install its executable under the Rust project's
`target/` directory. These checks report findings without applying fixes.

Change runtime defaults in `mise.toml` and keep secrets or local overrides in `.env`. User settings
are seeded once. For nested apps, set `javascript_directory`, `rust_directory` or `swift_directory`
under `[vars]` relative to the project root, for example `rust_directory = "src-tauri"`.

### Python paths and builds

```toml
[vars]
project_root = "."
python_source = "src"
python_tests = "tests"
```

`project_root` is relative to `mise.toml` and sets the Python directory for tests and builds.
`python_source` and `python_tests` are relative to that root. All three accept absolute paths. Use
`PROJECT_ROOT`, `PYTHON_SOURCE` or `PYTHON_TESTS` for environment overrides. Rename legacy vars
manually. Choose test runners separately from languages.

**Python package** uses `uv build` and requires a build backend in `pyproject.toml`.
**Nuitka standalone** needs Nuitka in the project environment and a C compiler. It uses
`uv run --no-sync`. Set `python_entrypoint` (default `main.py`) and `python_build_directory`
(default `dist`) relative to `project_root`. Set application-specific compilation options in the
entry point. Leave both build options unchecked to omit Python builds.

### Application servers and builds

- **Python servers.** The wizard offers Granian, Gunicorn, Uvicorn or Gunicorn + Uvicorn for Django,
  Granian or Uvicorn for FastAPI, and Granian or Gunicorn for Flask. Set `python_app` to
  `module:object` using the interface your server expects. In the combined Django mode, use the ASGI
  entry point. `dev` uses Uvicorn and `run` uses Gunicorn with the `uvicorn-worker` package.
- **Reload exclusions.** For Granian and Uvicorn-based development, set `server_reload_ignore_dirs`
  and `server_reload_ignore_patterns` in mise `[vars]`, one entry per line. Override them in `.env`
  with `SERVER_RELOAD_IGNORE_DIRS` and `SERVER_RELOAD_IGNORE_PATTERNS`. Granian needs
  `granian[reload]` and takes directory names and regular expressions. Uvicorn needs `watchfiles`
  (included in `uvicorn[standard]`) and takes existing directories relative to `python_source` or
  absolute paths, plus glob patterns. Gunicorn's built-in reload has no exclusions.
- **Run modes.** `dev` enables reload; `run` does not. Set `build_before_run = "true"` to build
  first. Use `server_host_default` and `server_port_default`, or override them with `SERVER_HOST`
  and `SERVER_PORT`. Django also has `django:runserver`. FastAPI's `app-check` imports the app and
  generates OpenAPI; application startup is separate.
- **Migrations.** Django supplies its own tasks. For SQLAlchemy, select Alembic and configure its
  environment and `alembic_config`. Use `db:makemigrations NAME`, `db:migrate` and `db:check`.
- **Frontend.** Set `javascript_build_script` to a package script (default `build`). Vite keeps
  earlier terminal output and adds `frontend:build` and `frontend:preview`. Tauri adds `start` and
  `app:build`; configure its frontend hooks in the Tauri configuration.
- **Swift.** Set `swift_backend` to `swiftpm` or `xcode`. Xcode needs `xcode_project`,
  `xcode_scheme`, and `xcode_destination`. Build and test use the chosen backend. SwiftLint is
  optional.
- **Translations.** Set target locales in `i18n_languages`, excluding `i18n_source_language`. Run
  `mise run translations`. Babel needs an extraction mapping; package scripts use `i18n_script`.

Django and FastAPI applications must read their framework environment examples explicitly. For
Flask, use `app.config.from_prefixed_env()` or an equivalent loader. Uncomment examples you intend
to use.

### Dart and Flutter

Open a package with `pubspec.yaml`. For a new app, first use `dart create my_app` or
`flutter create my_app` and enter `my_app`. Select **Dart**, then optionally **Flutter**. Select
**Dart and Flutter tests** to include tests in `verify`. KitFlow leaves the SDK project files
intact. An existing `.gitignore` without KitFlow markers stays user-owned.

For a new KitFlow setup, choose one of the following commands. The `-c` option replaces the
selection.

```bash
kitflow init -c dart,dart-tests -y
kitflow init -c flutter,dart-tests -y
```

Run `mise run pub:get` before `mise run verify`. Analysis runs once in `lint`. Use `pub:outdated` to
inspect package updates. Only `format` and `lint-fix` apply formatting and analyzer fixes. Set
`[vars].dart_directory` to the package directory relative to `mise.toml`. Use `start` to run the
app. With Tauri or GPUI, use `dart:run` or `flutter:run` instead.

- **Dart.** `build` compiles the only `bin/*.dart` file into `build/`. Set `dart_entrypoint` for a
  different path or multiple files. Without this setting, `start` uses `dart run`.
- **Flutter.** `build` uses `lib/main.dart` and targets `web` by default. Set `dart_entrypoint` and
  `flutter_build_target` in `[vars]`. Other targets are `apk`, `appbundle`, `ios`, `ipa`, `macos`,
  `linux` and `windows`. Use `flutter:doctor` and `flutter:devices` to check the host and device.
  Set `flutter_device` for launch and `flutter_flavor` for platforms with configured flavors. Select
  **Flutter translations** to run `mise run translations` on a project configured for
  `flutter gen-l10n` with ARB files.

### Rust desktop applications

Select **Rust**, then **GPUI** or **Tauri**. To switch an existing project, choose **Change setup**.
KitFlow changes settings and tasks. It leaves application sources in place. It changes the Rust
directory between `.` and `src-tauri` only when it previously set that value and it is unchanged.
Review the proposed path before applying. When leaving Tauri, the wizard offers to deselect Bun and
JavaScript if nothing else requires them. The default keeps them. Manifest additions remain.

**GPUI** adds `gpui` and `gpui_platform` to the Rust package. Set `[vars].rust_directory` in
`mise.toml` to a package directory for a virtual Cargo workspace. Set `rust_binary` when the package
has multiple executables. Check any existing dependency versions for compatibility. GPUI Component
adds the styled controls library. Inspector and Test support enable the corresponding platform
features. Select the Cargo test runner separately.

For an empty directory, try the commands below. The CLI replaces the complete selection.
**Starter window** is optional. It creates `src/main.rs` once, only if the project has no
`kitflow.toml`, Rust package manifest or source directory. It never rewrites a previous entry point.

```bash
kitflow init -c gpui-component,gpui-starter,rust-tests --dry-run
kitflow init -c gpui-component,gpui-starter,rust-tests -y
mise run app:doctor
mise run start
mise run app:build
mise run app:bundle
```

Use [GPUI's platform instructions](https://gpui.rs/docs/installation/) for prerequisites.
`kitflow doctor` checks paths. `app:doctor` runs tool checks. On macOS install the Metal Toolchain
under Xcode Settings → Components. `app:build` creates a release binary. The last command is
macOS-only. It stages and signs a local `.app` beside the executable using an ad hoc signature. It
does not notarize or publish. Configure `gpui_app_name`, `gpui_bundle_id`, `gpui_app_version` and
`gpui_icon` (an optional `.icns` path relative to the Rust package) in `[vars]`. Rebuilding replaces
a KitFlow-generated bundle for the same binary. Keep custom resources outside the bundle.

### Databases and Docker

Use `db:backup FILE` and `db:restore FILE` for SQLite or PostgreSQL. Defaults are
`database_backup_file` and `database_restore_file`. Backups refuse to overwrite existing files.
**Stop application writes before restoring and use trusted SQL.** Restore replaces data. SQLite uses
a temporary database for preparation and restore. Both operations stop on a pending `-journal`,
`-wal` or `-shm` file, empty output or an open transaction. Let SQLite finish recovery before
retrying. PostgreSQL restores in a transaction.

- **SQLite.** With `SQLITE_MODE="local"`, set `SQLITE_DATABASE_PATH` to an absolute path or a path
  relative to mise.toml. `db:prepare` creates a new file and accepts initial SQL via
  `SQLITE_INIT_SQL`. With `SQLITE_MODE="remote"`, configure your application driver to read
  `SQLITE_REMOTE_URL` and, when required, `SQLITE_REMOTE_AUTH_TOKEN`. Use the provider's tools for
  initialization, backup and restore. KitFlow's SQLite file tasks stop in remote mode.
- **PostgreSQL.** Set `PGHOST`, `PGPORT`, `PGDATABASE` and `PGUSER`. Keep passwords in `.pgpass` or
  local environment settings.
- **Docker.** Set `DOCKER_SOURCE="deployment"` to find `compose.yml` in that folder. A relative
  `COMPOSE_FILE` is resolved inside `DOCKER_SOURCE`. An absolute path selects a file directly.
  `COMPOSE_ENV_FILE` defaults to `.env` next to mise.toml. Set
  `COMPOSE_WRAPPER="deployment/compose.sh"` to pass Compose subcommands to your own shell script.
  Tasks include `docker:build`, `docker:check`, `docker:up`, `docker:status`, `docker:logs` and
  `docker:down`. Down preserves volumes. Use `docker:db:backup FILE`, `docker:db:restore FILE`, or
  `--docker` on the ordinary database task. `DATABASE_EXECUTION_MODE` selects `native` or `docker`.
  Set `database_docker_service` and, for SQLite, `SQLITE_CONTAINER_PATH`. The running container
  needs the database client and its connection settings. SQLite restore also needs a POSIX shell in
  the container.

### Test databases

After selecting a Python test runner, choose SQLite or PostgreSQL under **Test database**. Leave
both unselected to use the test runner's existing configuration. SQLite defaults to `:memory:`. Set
`TEST_SQLITE_DATABASE_PATH` for a separate file. For PostgreSQL, set `TEST_DATABASE_URL` in `.env`
with a dedicated database and a user restricted to that database. The test task checks these values
before invoking the runners. Configure your fixtures or test settings to read them. For Django, set
`DJANGO_TEST_SETTINGS_MODULE` to a dedicated module that reads `TEST_DATABASE_BACKEND` and the
corresponding test connection settings.

**Prisma ORM** is available under **Data access** with JavaScript/TypeScript and PostgreSQL or
SQLite. Install Prisma 7 and its runtime dependencies separately. Tasks use `bunx --no-install`.
Edit the creation-only `prisma.config.ts` and `prisma/schema.prisma`, and set `DATABASE_URL` in
`.env`. Keep it consistent with SQLite paths or PostgreSQL `PG*` settings used for backups. For
nested apps, move the initial files and set `prisma_config`, `prisma_schema_path` and
`prisma_migrations_path`.

- `prisma:validate` checks the schema offline and is included in `check`; `prisma:generate` builds
  the client.
- `prisma:makemigrations NAME` uses `--create-only`. Review the SQL. Prisma may require a shadow
  database or interactive drift resolution. `prisma:migrate` deploys committed migrations.
- `prisma:status` checks migration status; `prisma:format` formats the schema. Tasks preserve
  diagnostics and never automatically accept data loss or reset the database.

## Previews, profiles and diagnostics

```bash
kitflow init -c python,ruff --dry-run
kitflow update --dry-run
kitflow why task.lint
kitflow profile save backend
kitflow profile list
kitflow profile apply backend -p ../other --dry-run
kitflow refresh --dry-run
kitflow refresh --rollback --dry-run
```

Project previews use the local Box and leave the project unchanged. A conflict or a required
migration returns 1. The preview stops at the migration. A successful preview returns 0. Run
`kitflow why PATH` or pass a block ID to see active rules, templates, ownership and conflicts.

Use `kitflow status --json` or `kitflow diff --json` for versions, components and changes. A newer
Box alone counts as a pending change. Diffs omit protected `.env` files and managed ignore blocks.
Other diffs can contain private data. `kitflow check --json` lists issues by path. Errors return 2.

`kitflow doctor` also checks common tools on PATH, literal project directories, permissions and
backups. It never runs tools or evaluates mise expressions. Check runtime overrides separately.

Profiles store only component and exclusion lists in `$XDG_CONFIG_HOME/kitflow-profiles/` (default
`~/.config/kitflow-profiles/`). Use `profile save NAME -y` to replace a profile. Applying replaces
the selection and keeps exclusions from both projects. Omit `--dry-run` to review and confirm the
plan. Use `-y` to confirm without interaction. Conflicts still stop the operation.

`refresh --dry-run` downloads and checks a temporary Box. It lists added (+), removed (-) and
changed (~) rules and files. A personal override carries the label `personal`. A refresh that
changes files keeps one previous standard layer in `.kitflow-previous/`. Run
`kitflow refresh --rollback` to swap the two local versions without downloading. Manual changes to
either version block rollback. Projects and personal files stay unchanged. Refresh again before
updating a project that already uses a newer Box.

## Command reference

| Command | Purpose |
| --- | --- |
| `kitflow` | Prepare the local Box and open the menu in a terminal |
| `kitflow settings` | Set the language, appearance and personal preferences |
| `kitflow history` | Browse project backups |
| `kitflow undo` | Review and restore the latest project backup |
| `kitflow refresh` | Refresh the standard box |
| `kitflow init` | Choose or change project components |
| `kitflow update` | Apply updates, review individual edits or change setup |
| `kitflow status` / `kitflow diff` | List pending changes / show proposed differences |
| `kitflow config` | Show configuration paths without creating the box |
| `kitflow why PATH` | Explain a generated file or block |
| `kitflow doctor` | Inspect project paths, tools and backups |
| `kitflow profile` | Use `list`, `save NAME` or `apply NAME` |
| `kitflow check` | Validate the box and connected project |
| `kitflow show` | Print what the local Box generates for the selected components |
| `kitflow -i` / `-h` / `-v` | Read the offline guide / show help / show the version |

- `--project/-p PATH` targets another project. `--box/-b PATH` selects a box containing
  `kitflow-box.toml` for one command. Pass it each time you want that box.
- `init --components/-c IDS` supplies the complete comma-separated selection. Dependencies are added
  and omitted components are removed. Example: `kitflow init -c python,ruff,ty -y`.
- Use `show files`, `show tasks` and `show components` to discover names. Then run
  `kitflow show file pytest.ini`, `kitflow show file .env.example`, `kitflow show task docker:up` or
  `kitflow show defaults`. Pass the complete hypothetical selection with `--components` to preview
  an addition or removal. Show reads the local Box and the saved selection without reading project
  values from `.env` or changing files.
- `--yes/-y` confirms the plan, including pending migrations. `update -y` keeps the saved selection.
  Conflicts stop unattended updates.
- In **User-owned files and blocks**, the setup wizard groups files, mise tasks and environment
  variables. File names omit directories. KitFlow tracks the paths internally.
- Select a user-owned mise block to restore KitFlow management. Apply the plan directly or choose
  **Review returned mise blocks** first. Applying restores the markers and uses the Box content.
- `init --manage/-m ID` restores management. Use the full file name without directories or the mise
  block ID, such as `task.lint`. Repeat it for multiple entries.

`kitflow check -b /path/to/box -p /path/to/project` validates definitions, dependencies, paths,
templates, wizard steps, TOML/JSON syntax and mise ownership blocks. It reports paths and reasons,
returns 0 for valid configurations or 2 for errors, and performs no writes, downloads or task runs.
It cannot validate tool-specific behavior. `status` and `diff` return 0 when current, 1 when changes
are pending and 2 on error.

To upgrade KitFlow, run `brew update` and `brew upgrade joynik/tap/kitflow`. The next `kitflow`,
`kitflow init` or `kitflow update` refreshes the standard Box once per Homebrew version. KitFlow
skips custom `--box` paths and linked standard directories. If the download fails, KitFlow warns
you, uses the local Box and retries on the next eligible run. Run `kitflow refresh` to retry
immediately. Your user-box `INSTRUCTION.md` takes priority when you run `kitflow -i`.

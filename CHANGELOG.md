# Changelog

## Unreleased

## 0.28.0 — 2026-12-30

### Added

- Choose Dart or Flutter to configure package management, analysis, formatting, tests, application
  launch and builds. Flutter also supports device selection and localization generation.
- Check the SDK and package path with `kitflow doctor`. Managed Git and Docker ignore rules exclude
  generated files and keep the package lockfile visible.

## 0.27.0 — 2026-12-25

### Added

- Select GPUI alongside other desktop frameworks. Configure Cargo, GPUI Component, the inspector and
  testing APIs. Choose a starter window separately in a new project.
- Run, diagnose and build GPUI applications. Create a local macOS app bundle with an optional icon.

### Fixed

- Switch between Tauri and GPUI without redirecting the new manifest to the previous default
  directory. Keep custom paths and offer to deselect unused frontend tools.
- Keep nested paths under configured directories. Preserve Cargo dependency sources, versions and
  features. Reject dependency additions to a virtual workspace root.

## 0.26.0 — 2026-12-25

### Added

- Preview project changes with `--dry-run`. Export status, diff and check results with `--json`.
- Trace file and task sources with `why`, inspect the local environment with `doctor` and reuse
  component selections with `profile`.
- Preview a standard Box refresh or restore the previous local standard layer.

### Changed

- Speed up large directory templates and avoid rewriting unchanged project state.
- Compute manual edits on demand and speed up comparisons of large repetitive files.
- Keep file contents beside history manifests. Verify them on restore and read older inline backups.

### Fixed

- Stop SQLite preparation and restore on outstanding journals or incomplete transactions.
- Protect nested `.env` files and prevent settings from changing TOML tables after task removal.
- Check manual JSON and TOML edits, composed templates, migration support and Box links.
- Respect defaults in priority order and update unchanged, seeded test database settings on
  switches.
- Handle missing selection lists and detect alternative files created during review.

## 0.25.1 — 2026-12-23

### Fixed

- Continue rolling back other files after a restore failure. When backups are enabled, retain
  unrestored entries for a later undo.
- Report invalid task and environment tables in mise.toml without a traceback.
- Preserve blank lines after managed mise blocks and respect skipped and retained changes in
  previews.

### Changed

- Apply consecutive mise task and environment changes in batches.

## 0.25.0 — 2026-12-16

### Changed

- Press Left to return one level in the update menu. KitFlow asks before discarding selected edits.
- Give menu actions more space when the terminal allows it. Keep section dividers outside the
  selection highlight.
- The standard Agent instructions component now creates only `AGENTS.md`. To keep managing
  `TOOLS.md` and `STANDARDS.md`, add their rules and templates to Personal before updating projects.
  Otherwise updates can delete unchanged managed copies. Existing creation-only `PROJECT.md` files
  stay in place during ordinary updates.

## 0.24.0 — 2026-12-16

### Changed

- Adapt the setup wizard and menus to smaller terminals. Cycle between actions and content with Tab
  and Shift+Tab. Show progress for slow plan previews.

### Fixed

- Synchronize scrolling in file comparisons and keep conflict actions visible in short terminals.
- Keep Cancel available after reviewing returned mise blocks.
- Scroll long plans with the keyboard and show the full review button label.
- Read current settings when opening the dialog and refresh translated menu titles after saving.

## 0.23.2 — 2026-12-13

### Fixed

- Size file columns before the first render and avoid rebuilding the table on height-only resizes.
- Explain file comparisons and ownership changes. Dim the unavailable update action and show why it
  is unavailable.

## 0.23.1 — 2026-12-13

### Fixed

- Prevent Box refresh from treating user settings in `kitflow.toml` as project configuration.

## 0.23.0 — 2026-12-13

### Changed

- Replace `kitflow upgrade` with `kitflow refresh` and rename the setting to
  `update.auto_refresh_box`.
- Require Box schema 4, explicit IDs for task fragments and environment entries, and file names for
  file exclusions.
- Return to the parent menu after actions. Show one description at a time and disable updates when
  the project is current.
- Browse files in a searchable table with ownership and status filters. Use ? for help and N, P and
  V in comparisons.

## 0.22.0 — 2026-12-13

### Added

- Choose English (default), Russian or Ukrainian for menus, command help and offline instructions.
- Open settings with F2 to customize colors, recommendations, diff display and backup retention.
- Review project history and undo the latest KitFlow change from a local backup.
- Search files and control ownership of individual files and mise blocks.

### Changed

- Compare conflicting files side by side before applying the Box version, skipping the update or
  taking ownership.
- Refresh the managed standard Box on the first interactive launch, init or update after a Homebrew
  upgrade. Preserve personal overrides and linked Boxes.
- Ask for confirmation before removing dependencies during reconfiguration.

## 0.21.7 — 2026-12-12

### Fixed

- Remove temporary SQLite rollback journals after native and Docker restores.

## 0.21.6 — 2026-12-12

### Fixed

- Refuse SQLite restores that produce an empty file or leave a transaction open.
- Preserve files when another Box entry takes over the same path.
- Ignore headers and management markers inside multiline TOML strings and handle consecutive managed
  environment entries correctly.
- Reuse parsed mise settings and management markers when planning task and environment changes.

### Security

- Restrict newly created `.env` files to their owner in KitFlow and the Box `env:local` task.

## 0.21.5 — 2026-12-12

### Fixed

- Reject older Box versions and apply pending Box migrations when reconfiguring with `kitflow init`.
- Preserve existing `.env` files even when a personal Box declares them as managed.
- Report errors that prevent KitFlow from applying planned changes to `mise.toml`.
- Use consistent double quotes for generated mise environment settings.

## 0.21.4 — 2026-12-11

### Fixed

- Set the POSIX shell for generated mise tasks in new and existing projects while preserving
  existing shell choices.
- Bundle the offline instructions in Python packages built with `uv_build`.

## 0.21.3 — 2026-12-11

### Fixed

- Set the POSIX shell for generated mise tasks in new and existing projects while preserving
  existing shell choices.

## 0.21.2 — 2026-11-24

### Fixed

- Include identical mise task fragments only once when multiple components select them.

## 0.21.1 — 2026-11-21

### Fixed

- Restore excluded mise blocks from Change setup, with an optional diff before applying the plan.

## 0.21.0 — 2026-11-21

### Added

- Configure JSONC validation or skip syntax checks for individual templates with `validation.toml`.

## 0.20.1 — 2026-11-20

### Fixed

- Verify relative links in standalone release archives using templates with existing link targets.

## 0.20.0 — 2026-11-20

### Changed

- Store downloaded Box files in `standard/` and overrides in `personal/`.
- Read linked Box directories and stop updates when a Box link target is unavailable.

## 0.19.1 — 2026-11-19

### Fixed

- Show the SQLite modes and Docker service name examples next to their defaults in `.env.example`.

## 0.19.0 — 2026-11-19

### Added

- Preview generated tasks, files and defaults with the read-only `kitflow show` command.
- Configure a Docker source directory and an optional Compose wrapper.
- Configure remote SQLite connections and separate SQLite or PostgreSQL test databases.

## 0.18.1 — 2026-11-19

### Fixed

- Double-quote text and lists in generated environment examples while keeping numbers unquoted.

## 0.18.0 — 2026-11-19

### Added

- Offer Gunicorn with Uvicorn workers for Django ASGI.
- Configure development reload exclusions for Granian and Uvicorn.

### Changed

- Filter Python server choices by framework in the setup wizard.
- Generate `.env.example` from selected mise defaults and application-specific fragments.

## 0.17.0 — 2026-11-18

### Changed

- Make `.env.example` and `.env` independent opt-in choices in the setup wizard.

### Fixed

- Exclude `knip.json` from VS Code extension packages when Knip is selected.

## 0.16.0 — 2026-11-18

### Changed

- Use `kitflow upgrade` to refresh the standard Box.

### Removed

- Retire the initial Box 0 to 1 project migration.

## 0.15.1 — 2026-11-18

### Changed

- Record excluded files by full file name and keep mise block names for excluded tasks.
- Group user-owned files, mise tasks and environment variables in the setup wizard.

### Fixed

- Report the correct CLI version.
- Correct dependency declarations for the KitFlow project.

## 0.15.0 — 2026-11-18

### Added

- Add optional unused-code and dependency checks with project-local tooling.
- Create missing JavaScript and Rust manifests and add selected check settings without replacing
  existing manifest values.
- Track standard Box revisions and migrate older project settings before updating files.

### Fixed

- Preserve settings for mise tasks kept during an update and detect concurrent file edits.
- Offer VS Code extension packaging when a supported bundler is selected.

## 0.14.1 — 2026-11-18

### Fixed

- Accept tracked mise keys when checking a project created by KitFlow.

## 0.14.0 — 2026-11-18

### Changed

- Remove tracked mise settings when deselecting the last component that needs them.

### Fixed

- Exclude Node dependencies, Bun lockfiles and rumdl files from VS Code extension packages.

## 0.13.3 — 2026-11-18

### Fixed

- Keep new mise settings outside managed task blocks when changing project setup.

- Compose `.vscodeignore` from the selected components, including agent instructions and tests.

## 0.13.2 — 2026-11-18

### Fixed

- Generate `.vscodeignore` for VS Code extensions. Preserve personal rules in marked `.vscodeignore`
  and `.dockerignore` files during updates.
- Show checks before build tools so Bun-based VS Code extension builds appear on the first pass.

## 0.13.1 — 2026-11-18

### Fixed

- Use green focus borders, row highlights and selection markers throughout the setup and update
  menus.

## 0.13.0 — 2026-11-18

### Added

- Review file changes side by side from the update menu and select individual text changes, mise
  tasks or settings.

### Changed

- Match terminal buttons and scrollbars to the green palette.

### Removed

- Use the update menu to review changes. The `update --reset` shortcut has been removed.

## 0.12.0 — 2026-11-18

### Added

- Set up a desktop VS Code extension from the Frameworks and Platform step. Choose Bun or esbuild
  for bundling, with optional extension tests and local VSIX packaging. Upgrade KitFlow to 0.12.0
  before refreshing the standard box to use these templates.

## 0.11.0 — 2026-11-17

### Added

- Select files to restore from box defaults with `update --reset`, optional diff previews and all
  checkboxes initially unchecked. Reset initial mise settings while keeping other user entries.

### Fixed

- Download the standard box as one archive instead of requesting each file separately.
- Normalize generated Python root and source paths and explain path variables with short comments.

## 0.10.0 — 2026-11-17

### Added

- Manage `.gitignore` with separate KitFlow and user blocks. Automatically replace only the KitFlow
  region without conflicts or diffs; preserve existing files with missing or damaged markers.
- Select Python package or Nuitka standalone builds, or leave Python builds disabled.
- Configure Python project and test directories independently from source checks.

### Changed

- Seed quiet mise task output for new settings without suppressing program diagnostics.
- Name Python paths `project_root`, `python_source` and `python_tests`, with matching environment
  overrides. Resolve relative source and test paths from the Python project root. Existing mise
  vars/env remain user-owned and must be renamed manually.

### Fixed

- Create `pyproject.toml` once and preserve it during updates and component removal, including
  projects that previously managed the file.
- Run pytest and unittest from the Python project directory instead of the source directory.

## 0.9.1 — 2026-11-17

### Added

- Add selectable Prisma ORM 7 with creation-only config and schema examples, explicit client and
  migration tasks, and schema validation in `check`.
- Add framework-specific, server, Rust and Prisma environment examples.
- Generate baseline mypy, pytest, rustfmt, SwiftLint and Swift formatter configurations for selected
  components.
- Add editable agent ignore fragments and conditional database, SQLite and test exclusions for
  Docker builds.

### Changed

- Rename database execution and SQLite parameters without legacy aliases. Resolve SQLite database
  paths from `.env` relative to the project root or accept absolute paths. Separate SQLite initial
  settings from shared database operations. Existing projects must manually rename `DATABASE_TARGET`
  to `DATABASE_EXECUTION_MODE`, `DATABASE_SQLITE_PATH` to `SQLITE_DATABASE_PATH`,
  `DATABASE_INIT_SQL` to `SQLITE_INIT_SQL`, and `DATABASE_DOCKER_SQLITE_PATH` to
  `SQLITE_CONTAINER_PATH`, plus their corresponding mise vars.

### Fixed

- Initialize user boxes with the current catalog schema. Warn during project and standard box
  updates when a user catalog needs a manual schema update, without rewriting the catalog.

## 0.9.0 — 2026-11-17

### Added

- Assemble managed text files from ordered, conditional UTF-8 fragments, with optional dotenv
  duplicate-variable checks.
- Add Docker-only `.dockerignore` and selectable mypy type checks with concise diagnostics.

### Changed

- Build `.gitignore` and `.env.example` from the selected components using standard box schema 4.
  `.env.example` now receives managed updates with conflict protection; `.env` remains user-owned.

## 0.8.1 — 2026-11-16

### Changed

- Choose update actions, conflict handling and plan confirmation from keyboard and mouse menus.
- Make selected components brighter in the setup wizard.

### Fixed

- Report when no project files need updating without an empty plan or confirmation.

## 0.8.0 — 2026-11-16

### Added

- Configure projects with a conditional Navigator wizard. Separate languages, frameworks, servers,
  databases, infrastructure and tools; preselect optional recommendations while preserving existing
  project choices. Define steps and visibility in the box.
- Add Flask, Next.js, Vue, Nuxt, Svelte, SvelteKit, Astro, Axum and Actix Web to the standard box,
  with framework dependencies, frontend script tasks and Rust backend run tasks.

### Changed

- Interactive `update` offers file updates or reconfiguration through the wizard. `update -y`
  continues to apply the saved selection without opening a menu.
- Use standard box schema 3 for wizard definitions. Legacy schema 1 and 2 catalogs remain readable.

### Removed

- Remove setup profiles and `--profile/-r`. Existing projects retain their resolved components; old
  local profile files are left untouched and ignored.

## 0.7.1 — 2026-11-16

### Fixed

- Exclude Finder `.DS_Store` metadata from standard box downloads, directory templates and box
  comparisons.

### Changed

- Apply `kitflow box update` without displaying differences or requesting confirmation.

## 0.7.0 — 2026-11-16

### Added

- Generate user-owned mise settings once, with configurable project directories, server defaults and
  `.env` overrides. Add task descriptions, arguments, aliases and alternative component conditions.
- Add default task help, selectable Granian/Gunicorn/Uvicorn dev and run modes, independent test
  runners, SwiftPM/Xcode, Alembic, translations and composed debug/release builds.
- Add SQL backups and restores for SQLite and PostgreSQL, locally or through Compose, with overwrite
  protection, SQLite staging and PostgreSQL transaction rollback.
- Compose `mise check` from selected lint, format and type checks, including Django migration
  checks.
- Add lint fixes, Markdown and Django HTML formatting checks, Django tests, Rust documentation tests
  and Vite preview tasks to the standard box.

### Changed

- Use concise diagnostics for standard quality tasks while preserving warnings and failures.
- Run Django management commands through `uv run python manage.py`.
- Upgrade the standard box to schema 2. Upgrade KitFlow before refreshing the standard box; schema 1
  user boxes remain supported.

### Fixed

- Show an immediate download notice during initial box setup and `kitflow box update`.

## 0.6.0 — 2026-11-15

### Added

- Standard box updates through `kitflow box update`, with a separate `default/` layer, user
  overrides, stable fragment IDs and explicit disabled entries. Existing flat boxes remain usable.
- Add a Tauri + React desktop profile with Rust, JavaScript, TypeScript, Vite, SQLite and Bun.
- Compose Rust and native Bun linting, type checks, formatting and tests, with Tauri development and
  build tasks. Rust tasks support root workspaces and the standard `src-tauri` layout.

## 0.5.0 — 2026-11-13

### Added

- Choose one local profile from `profiles/*.toml` during `init`, with actions to review the plan or
  customize the selection. Use `--profile/-r` for setup without the menu.
- Validate profile fields, dependencies and conflicts with `kitflow check`. Projects save the final
  selection, so profile edits do not change existing projects during `update`.
- Include Python, Django and Django + Docker example profiles in standard box setup and refresh.

## 0.4.0 — 2026-11-13

### Added

- Preserve relative symbolic links as links without traversing or validating target contents, with
  conflict protection and safe removal. Absolute links are rejected.
- Use directory templates, including hidden files and nested directories, with per-file updates,
  conflict protection and TOML/JSON validation. Personal files are preserved.

### Fixed

- Show `--help, -h` in the same long-option-first order as other CLI options.

## 0.3.0 — 2026-11-13

### Added

- Validate the box and connected project with `kitflow check`, including schema fields,
  dependencies, template availability, TOML/JSON syntax and managed mise blocks. Checks work offline
  without writes.

### Changed

- Navigate the component selector with arrow keys: Right enters components, Left returns to
  categories, and Tab focuses the action buttons. The selector starts with categories focused.

## 0.2.0 — 2026-11-13

### Fixed

- Prevent the standalone component selector from crashing while inspecting Textual event
  annotations.

### Added

- Support `-v` as a short alias for `--version`.
- Describe commands in help and add `-p`, `-b`, `-c` and `-m` shortcuts.
- Read the concise English usage guide offline with `--instruction` or `-i`.
- Include `INSTRUCTION.md` when preparing a new user box.
- Offer to refresh the standard box on repeated startup, with per-file differences and confirmation
  while preserving personal files.

### Changed

- Running `kitflow` without a command prepares the box without configuring a project. Use `init` to
  create or change project selections.
- Use `--box` instead of `--catalog` to select a box for one command. The old option remains
  accepted for compatibility.

## 0.1.0 — 2026-11-10

### Changed

- Store the local box directly in `~/.config/kitflow`, without a nested `box/` directory.
- The box manifest is named `kitflow-box.toml`.
- The first use installs the example `box/` in the user configuration directory once.
- Project operations use user-owned local templates without GitHub synchronization or a remote
  cache.
- Repeating `init` edits the existing selection; `update` applies it. The separate `change` command
  was removed.
- The example uses generic instructions and excludes tool-specific skills and graph tasks.

### Added

- Automatic Homebrew formula updates after release publication.
- GitHub checks and native build workflows for macOS ARM64 and Linux ARM64/x86_64, with checksums
  and draft releases.
- Empty document creation without template files using `empty = true` and `mode = "once"`.
- English CLI, interface, example Box and user documentation.
- Interactive component selection with keyboard and mouse support.
- Declarative templates and composed mise tasks from a local box.
- Project initialization, reconfiguration, update plans, status and file differences.
- Local edit protection, persistent ownership exclusions and guarded component removal.
- A local catalog override for development without user-box initialization.

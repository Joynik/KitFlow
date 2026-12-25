"""Declarative components and deterministic template composition."""

import json
import os
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath

from kitflow.i18n import tr

CURRENT_SCHEMA = 4


class KitFlowError(Exception):
    """An actionable configuration or safety error."""


def known_fields(value, allowed: set[str], location: str):
    if not isinstance(value, dict):
        raise KitFlowError(tr("{value0} must be a table", value0=location))
    unknown = set(value) - allowed
    if unknown:
        raise KitFlowError(
            tr(
                "Unknown fields in {value1}: {value3}",
                value1=location,
                value3=", ".join(sorted(unknown)),
            )
        )


def safe_path(root: Path, name: str, *, allow_link: bool = False) -> Path:
    parts = PurePosixPath(name).parts
    if (
        not parts
        or name.startswith("/")
        or ".." in parts
        or "\\" in name
        or str(PurePosixPath(name)) != name
    ):
        raise KitFlowError(tr("Unsafe path: {value1}", value1=repr(name)))
    if parts[0] in {".git", ".venv"} or name == "kitflow.toml":
        raise KitFlowError(tr("Reserved path: {value1}", value1=name))
    path = root.joinpath(*parts)
    for parent in list(path.parents) if allow_link else [path, *path.parents]:
        if parent == root:
            break
        if parent.is_symlink():
            raise KitFlowError(tr("Symbolic links are not managed: {value1}", value1=name))
    resolved = path.parent.resolve() if allow_link else path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise KitFlowError(tr("Path escapes root: {value1}", value1=name))
    return path


def box_number(root: Path, name: str) -> int:
    path = safe_path(root, name)
    if not path.exists():
        return 0
    if not path.is_file():
        raise KitFlowError(tr("Box {value1} must be a regular file", value1=name))
    value = path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,17}", value):
        raise KitFlowError(tr("Box {value1} must contain a positive integer", value1=name))
    return int(value)


@dataclass(frozen=True)
class Component:
    id: str
    label: str
    category: str
    description: str
    requires: tuple[str, ...]
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class Artifact:
    id: str
    path: str
    content: bytes | str
    once: bool = False
    kind: str = "file"
    key: str = ""
    additions: tuple[bytes, ...] | None = None
    directory_var: str = ""
    alternatives: tuple[str, ...] = ()
    template: Path | None = None

    @property
    def is_dotenv(self) -> bool:
        return PurePosixPath(self.path).name == ".env"

    @property
    def exclusion_key(self) -> str:
        return (
            PurePosixPath(self.path).name if self.kind in {"file", "symlink", "block"} else self.id
        )


class Catalog:
    def __init__(self, root: Path, *, standard: Path | None = None, strict=False):
        from kitflow.box_layout import layer_paths, resolve_layer

        personal, installed = layer_paths(root)
        self.standard = standard if standard is not None else installed
        if self.standard is not None:
            self.standard = resolve_layer(self.standard)
        self.root = resolve_layer(personal)
        version_root = self.standard or self.root
        self.version = box_number(version_root, ".version")
        self.required_migration = box_number(version_root, ".migration")
        try:
            from kitflow.layers import load_data, validate_fields

            self.data, self.sources = load_data(self.root, self.standard)
            if strict:
                validate_fields(self.sources)
            for _, data in self.sources:
                self.validate(data)
            self.components = {}
            for row in self.data.get("components", []):
                identity = row["id"]
                if not re.fullmatch(r"[a-z][a-z0-9_-]*", identity):
                    raise KitFlowError(tr("Invalid component ID: {value1}", value1=identity))
                if identity in self.components:
                    raise KitFlowError(tr("Duplicate component: {value1}", value1=identity))
                self.components[identity] = Component(
                    identity,
                    row["label"],
                    row["category"],
                    row.get("description", ""),
                    tuple(row.get("requires", [])),
                    tuple(row.get("conflicts", [])),
                )
            if not self.components:
                raise KitFlowError(tr("Catalog has no components"))
            for component in self.components.values():
                for other in (*component.requires, *component.conflicts):
                    if other not in self.components:
                        raise KitFlowError(
                            tr("Unknown dependency or conflict: {value1}", value1=other)
                        )
            for identity in self.components:
                self.resolve([identity])
            from kitflow.wizard import validate_wizard

            validate_wizard(self)
            for section in ("files", "tasks"):
                for row in self.data.get(section, []):
                    self.enabled(row, set(self.components))
                    if "when_not" in row:
                        if section == "files":
                            list(self.file_templates(row))
                        else:
                            self.template(row["template"])
                    for addition in row.get("additions", []):
                        self.enabled(addition, set(self.components))
                        from kitflow.manifests import render_manifest

                        empty = b"{}" if row["path"].endswith(".json") else b""
                        render_manifest(row["path"], empty, (self.template(addition["template"]),))
            self.render(list(self.components), check_conflicts=False)
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise KitFlowError(tr("Invalid catalog: {value1}", value1=error)) from error

    def validate(self, data: dict):
        required = {
            "components": ("id", "label", "category"),
            "files": ("id", "path"),
            "tasks": ("name", "template"),
            "env": ("name", "value"),
            "defaults": ("id", "template"),
        }
        for section, fields in required.items():
            rows = data.get(section, [])
            if not isinstance(rows, list):
                raise KitFlowError(tr("{value0} must be an array of tables", value0=section))
            for row in rows:
                if not isinstance(row, dict) or any(
                    not isinstance(row.get(k), str) for k in fields
                ):
                    raise KitFlowError(
                        tr(
                            "{value0} entries require string fields: {value2}",
                            value0=section,
                            value2=", ".join(fields),
                        )
                    )
                for name in ("requires", "conflicts", "when", "when_any", "when_not"):
                    value = row.get(name, [])
                    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                        raise KitFlowError(
                            tr(
                                "{value0}.{value2} must be an array of component IDs",
                                value0=section,
                                value2=name,
                            )
                        )
                if (
                    section == "defaults"
                    and "example_section" in row
                    and (
                        not isinstance(row["example_section"], str)
                        or not row["example_section"].strip()
                        or len(row["example_section"].splitlines()) != 1
                        or row["example_section"] != row["example_section"].strip()
                    )
                ):
                    raise KitFlowError(tr("example_section requires a single-line title"))
                if (
                    section == "tasks"
                    and "preamble" in row
                    and not isinstance(row["preamble"], str)
                ):
                    raise KitFlowError(tr("Task preamble requires a template path"))
                if section == "files" and row.get("mode", "managed") not in {
                    "managed",
                    "once",
                    "block",
                }:
                    raise KitFlowError(tr("File mode must be managed, once or block"))
                if section == "files":
                    if "mise_defaults" in row and (
                        not isinstance(row["mise_defaults"], bool)
                        or row.get("format") != "dotenv"
                        or "fragments" not in row
                    ):
                        raise KitFlowError(tr("mise_defaults requires dotenv fragments"))
                    alternatives = row.get("alternatives", [])
                    if (
                        not isinstance(alternatives, list)
                        or any(
                            not isinstance(name, str)
                            or not re.fullmatch(r"[a-zA-Z0-9_.-]+(?:#[a-zA-Z0-9_-]+)?", name)
                            or name.partition("#")[0] in {".", ".."}
                            for name in alternatives
                        )
                        or (alternatives and row.get("mode") != "once")
                    ):
                        raise KitFlowError(
                            tr("File alternatives require creation-only sibling names")
                        )
                    if "directory_var" in row and (
                        not isinstance(row["directory_var"], str)
                        or not re.fullmatch(r"[a-z][a-z0-9_]*", row["directory_var"])
                        or row.get("mode") != "once"
                        or "template" not in row
                    ):
                        raise KitFlowError(
                            tr(
                                "directory_var requires a named variable and a creation-only template"
                            )
                        )
                    if "additions" in row:
                        additions = row["additions"]
                        if (
                            row.get("mode") != "once"
                            or not row["path"].endswith((".json", ".toml"))
                            or "template" not in row
                            or not isinstance(additions, list)
                            or any(
                                not isinstance(entry, dict)
                                or set(entry) - {"template", "when", "when_any", "when_not"}
                                or not isinstance(entry.get("template"), str)
                                for entry in additions
                            )
                        ):
                            raise KitFlowError(
                                tr(
                                    "Manifest additions require a creation-only JSON or TOML template and conditional templates"
                                )
                            )
                    sources = sum(key in row for key in ("template", "empty", "fragments"))
                    if sources != 1:
                        raise KitFlowError(
                            tr("Files require exactly one of template, empty or fragments")
                        )
                    if "fragments" in row:
                        fragments = row["fragments"]
                        if not isinstance(fragments, list) or not fragments:
                            raise KitFlowError(tr("File fragments must be a nonempty array"))
                        if row.get("format") not in {None, "dotenv"}:
                            raise KitFlowError(tr("Composed file format must be dotenv or omitted"))
                        for fragment in fragments:
                            if not isinstance(fragment, dict) or set(fragment) - {
                                "template",
                                "when",
                                "when_any",
                            }:
                                raise KitFlowError(
                                    tr("File fragments accept template, when and when_any")
                                )
                            if not isinstance(fragment.get("template"), str):
                                raise KitFlowError(tr("File fragments require a template"))
                            for key in ("when", "when_any"):
                                values = fragment.get(key, [])
                                if not isinstance(values, list) or any(
                                    not isinstance(x, str) for x in values
                                ):
                                    raise KitFlowError(
                                        tr("Fragment conditions must be arrays of component IDs")
                                    )
                        continue
                    if "format" in row:
                        raise KitFlowError(tr("File format requires fragments"))
                    if row.get("empty") is True:
                        if "template" in row or row.get("mode") != "once":
                            raise KitFlowError(tr("Empty files require mode once and no template"))
                    elif not isinstance(row.get("template"), str):
                        raise KitFlowError(tr("Files require a template or empty = true"))

    def resolve(self, selected: list[str], *, check_conflicts: bool = True) -> list[str]:
        resolved: set[str] = set()
        visiting: set[str] = set()

        def visit(identity: str):
            if identity not in self.components:
                raise KitFlowError(tr("Unknown component: {value1}", value1=identity))
            if identity in visiting:
                raise KitFlowError(tr("Dependency cycle: {value1}", value1=identity))
            if identity in resolved:
                return
            visiting.add(identity)
            for dependency in self.components[identity].requires:
                visit(dependency)
            visiting.remove(identity)
            resolved.add(identity)

        for identity in selected:
            visit(identity)
        if check_conflicts:
            for identity in resolved:
                collisions = resolved.intersection(self.components[identity].conflicts)
                if collisions:
                    raise KitFlowError(
                        tr(
                            "{value0} conflicts with {value2}",
                            value0=identity,
                            value2=", ".join(sorted(collisions)),
                        )
                    )
        return [identity for identity in self.components if identity in resolved]

    def enabled(self, row: dict, selected: set[str]) -> bool:
        required = row.get("when", [])
        if not isinstance(required, list) or any(x not in self.components for x in required):
            raise KitFlowError(tr("Artifact conditions must reference known components"))
        alternatives = row.get("when_any", [])
        if not isinstance(alternatives, list) or any(
            x not in self.components for x in alternatives
        ):
            raise KitFlowError(tr("Artifact alternatives must reference known components"))
        excluded = row.get("when_not", [])
        if not isinstance(excluded, list) or any(x not in self.components for x in excluded):
            raise KitFlowError(tr("Artifact exclusions must reference known components"))
        return (
            set(required).issubset(selected)
            and (not alternatives or bool(set(alternatives) & selected))
            and not selected.intersection(excluded)
        )

    def source_path(self, name: str, *, allow_link: bool = False) -> Path:
        user = safe_path(self.root, name, allow_link=allow_link)
        if user.exists() or user.is_symlink() or self.standard is None:
            return user
        # A user file shadows a standard directory and everything below it.
        for parent in user.parents:
            if parent == self.root:
                break
            if parent.exists() and not parent.is_dir():
                return user
        return safe_path(self.standard, name, allow_link=allow_link)

    def source_entries(self, name: str) -> dict[str, Path]:
        entries = {}
        user = safe_path(self.root, name)
        if user.exists() and not user.is_dir():
            raise KitFlowError(tr("Not a directory: {value1}", value1=user))
        if self.standard is not None:
            directory = safe_path(self.standard, name, allow_link=True)
            if directory.is_dir() and not directory.is_symlink():
                entries.update((entry.name, entry) for entry in directory.iterdir())
            elif directory.exists() and not user.is_dir():
                raise KitFlowError(tr("Not a directory: {value1}", value1=directory))
        if user.exists():
            entries.update((entry.name, entry) for entry in user.iterdir())
        return dict(sorted(entries.items()))

    def template(self, name: str) -> bytes:
        return self.source_path(name, allow_link=True).read_bytes()

    @staticmethod
    def link_target(path: Path) -> str:
        target = os.readlink(path)
        if Path(target).is_absolute():
            raise KitFlowError(
                tr("Only relative symbolic links are supported: {value1}", value1=path)
            )
        return target

    def file_templates(self, row: dict) -> list[tuple[str, str, Path | None]]:
        """Expand a directory into stable file IDs, including hidden entries."""
        if row.get("empty") is True or "fragments" in row:
            return [(row["id"], row["path"], None)]
        source = self.source_path(row["template"], allow_link=True)
        if source.is_symlink():
            self.link_target(source)
            return [(row["id"], row["path"], source)]
        if not source.is_dir():
            if not source.is_file():
                raise KitFlowError(tr("Template is not a regular file: {value1}", value1=source))
            return [(row["id"], row["path"], source)]
        result = []

        def visit(name: str, relative: str = ""):
            for entry_name in self.source_entries(name):
                if entry_name == ".DS_Store":
                    continue
                child_name = f"{name}/{entry_name}"
                entry = self.source_path(child_name, allow_link=True)
                child = f"{relative}/{entry_name}" if relative else entry_name
                if entry.is_symlink():
                    self.link_target(entry)
                elif entry.is_dir():
                    visit(child_name, child)
                    continue
                elif not entry.is_file():
                    raise KitFlowError(tr("Template is not a regular file: {value1}", value1=entry))
                result.append((f"{row['id']}/{child}", f"{row['path']}/{child}", entry))

        visit(row["template"])
        return result

    def compose_file(
        self,
        row: dict,
        chosen: set[str],
        *,
        examples: tuple[str, ...] = (),
        check_duplicates=True,
        pieces=None,
    ) -> bytes:
        parts = []
        for fragment in row["fragments"]:
            if not self.enabled(fragment, chosen):
                continue
            raw = (
                pieces[fragment["template"]]
                if pieces is not None
                else self.template(fragment["template"])
            )
            text = raw.decode("utf-8").strip("\r\n")
            if text:
                parts.append(text)
        parts.extend(examples)
        if row.get("format") == "dotenv" and check_duplicates:
            variables = set()
            for text in parts:
                for line in text.splitlines():
                    match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                    if match:
                        name = match[1]
                        if name in variables:
                            raise KitFlowError(
                                tr(
                                    "Duplicate environment variable {value1} in {value3}",
                                    value1=name,
                                    value3=row["path"],
                                )
                            )
                        variables.add(name)
        return ("\n\n".join(parts) + "\n" if parts else "").encode("utf-8")

    def render(self, selected: list[str], *, check_conflicts: bool = True) -> dict[str, Artifact]:
        from kitflow.mise import dotenv_examples, missing_defaults

        chosen = set(self.resolve(selected, check_conflicts=check_conflicts))
        # Only cache within this render. The next plan must observe template edits.
        template = cache(self.template)
        defaults = [
            (row, template(row["template"]))
            for row in self.data.get("defaults", [])
            if self.enabled(row, chosen)
        ]
        env_rows = [row for row in self.data.get("env", []) if self.enabled(row, chosen)]
        result = {}
        paths: set[PurePosixPath] = set()
        parents: set[PurePosixPath] = set()
        file_ids = set()
        for row in self.data.get("files", []):
            if not self.enabled(row, chosen):
                continue
            if (
                row.get("mode") == "block"
                and "template" in row
                and self.source_path(row["template"], allow_link=True).is_dir()
            ):
                raise KitFlowError(tr("Block mode does not support directory templates"))
            identity, path = row["id"], row["path"]
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", identity) or identity in file_ids:
                raise KitFlowError(tr("Invalid or duplicate file ID: {value1}", value1=identity))
            file_ids.add(identity)
            safe_path(self.root, path, allow_link=True)
            if path == "mise.toml":
                raise KitFlowError(tr("Duplicate or reserved file target: {value1}", value1=path))
            for file_id, target, source in self.file_templates(row):
                safe_path(self.root, target, allow_link=True)
                location = PurePosixPath(target)
                if (
                    target == "mise.toml"
                    or location in paths
                    or location in parents
                    or not paths.isdisjoint(location.parents)
                ):
                    raise KitFlowError(
                        tr("Duplicate or reserved file target: {value1}", value1=target)
                    )
                paths.add(location)
                parents.update(location.parents)
                is_link = source is not None and source.is_symlink()
                kind = "symlink" if is_link else "file"
                content = (
                    self.compose_file(
                        row,
                        chosen,
                        examples=dotenv_examples(defaults, env_rows)
                        if row.get("mise_defaults")
                        else (),
                        check_duplicates=check_conflicts,
                    )
                    if "fragments" in row
                    else b""
                )
                if source is not None:
                    content = self.link_target(source) if is_link else source.read_bytes()
                if row.get("mode") == "block":
                    from kitflow import file_blocks

                    if is_link or file_id != identity:
                        raise KitFlowError(
                            tr("Block mode requires one regular text file, not a directory or link")
                        )
                    assert isinstance(content, bytes)
                    content = content.rstrip(b"\r\n") + b"\n" if content else b""
                    file_blocks.wrap(content)
                    kind = "block"
                if ("directory_var" in row or row.get("alternatives")) and (
                    is_link or file_id != identity
                ):
                    raise KitFlowError(
                        tr("Directory variables and alternatives require one regular file")
                    )
                additions = None
                if "additions" in row:
                    if is_link or file_id != identity:
                        raise KitFlowError(tr("Manifest additions require one regular file"))
                    additions = tuple(
                        template(entry["template"])
                        for entry in row["additions"]
                        if self.enabled(entry, chosen)
                    )
                result[file_id] = Artifact(
                    file_id,
                    target,
                    content,
                    row.get("mode") == "once",
                    kind=kind,
                    additions=additions,
                    directory_var=row.get("directory_var", ""),
                    alternatives=tuple(row.get("alternatives", [])),
                    template=source,
                )
        for row, content in defaults:
            missing_defaults("", content)
            identity = f"defaults.{row['id']}"
            result[identity] = Artifact(identity, "mise.toml", content, True, "defaults")
        tasks: dict[str, list[str]] = {}
        metadata: dict[str, dict] = {}
        for row in self.data.get("tasks", []):
            if self.enabled(row, chosen):
                fragment = template(row["template"]).decode().strip()
                if "preamble" in row:
                    fragment = template(row["preamble"]).decode().strip() + "\n" + fragment
                directory = row.get("directory_env")
                if directory is not None:
                    if not isinstance(directory, str) or not re.fullmatch(
                        r"[A-Za-z_][A-Za-z0-9_]*", directory
                    ):
                        raise KitFlowError(tr("directory_env must be an environment variable name"))
                    fragment = (
                        f'(\ncd "${{{directory}:?Set {directory} in mise.toml}}"\n{fragment}\n)'
                    )
                tasks.setdefault(row["name"], []).append(fragment)
                options = metadata.setdefault(row["name"], {})
                for key in ("description", "alias", "usage", "hide", "quiet"):
                    if key not in row:
                        continue
                    value = row[key]
                    expected = bool if key in {"hide", "quiet"} else str
                    if type(value) is not expected:
                        raise KitFlowError(
                            tr(
                                "tasks.{value1} must be {value3}",
                                value1=key,
                                value3=expected.__name__,
                            )
                        )
                    if key in options and options[key] != value:
                        raise KitFlowError(
                            tr(
                                "Conflicting task metadata: {value1}.{value3}",
                                value1=row["name"],
                                value3=key,
                            )
                        )
                    options[key] = value
        for name, fragments in tasks.items():
            if not re.fullmatch(r"[a-zA-Z0-9_:-]+", name):
                raise KitFlowError(tr("Invalid task name: {value1}", value1=name))
            script = "set -eu\n" + "\n".join(dict.fromkeys(fragments)) + "\n"
            if "'''" in script:
                raise KitFlowError(tr("Triple single quote in task: {value1}", value1=name))
            options = "".join(
                f"{key} = {json.dumps(value)}\n" for key, value in metadata[name].items()
            )
            content = f"[tasks.\"{name}\"]\n{options}run = '''\n{script}'''\n"
            identity = f"task.{name}"
            result[identity] = Artifact(
                identity, "mise.toml", content.encode(), kind="task", key=name
            )
        for row in env_rows:
            name = row["name"]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise KitFlowError(tr("Invalid environment key: {value1}", value1=name))
            identity = f"env.{name}"
            if identity in result:
                raise KitFlowError(tr("Duplicate environment key: {value1}", value1=name))
            result[identity] = Artifact(
                identity,
                "mise.toml",
                f"{name} = {json.dumps(row['value'])}\n".encode(),
                kind="env",
                key=name,
            )
        return result

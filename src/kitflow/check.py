"""Read-only validation of box definitions and connected project configuration."""

import itertools
import json
import re
import tomllib
from dataclasses import replace
from pathlib import Path

from kitflow import mise
from kitflow.box_layout import layer_paths
from kitflow.box_migrations import require_project_version, require_supported_migration
from kitflow.catalog import Artifact, Catalog, KitFlowError, known_fields, safe_path
from kitflow.engine import (
    CONFIG,
    is_excluded,
    load_config,
    plan,
    preview_files,
    read_file,
    resolve_file_directories,
)
from kitflow.i18n import tr


def validate_box(root: Path, *, standard: Path | None = None) -> Catalog:
    return Catalog(root, standard=standard, strict=True)


def load_validation_rules(root: Path) -> dict[str, str]:
    path = safe_path(root, "validation.toml")
    content = read_file(path)
    if content is None:
        return {}
    data = tomllib.loads(content.decode("utf-8"))
    known_fields(data, {"files"}, str(path))
    rules = data.get("files", {})
    if not isinstance(rules, dict):
        raise KitFlowError(tr("[files] must be a table"))
    for name, mode in rules.items():
        safe_path(root, name, allow_link=True)
        if mode not in ("jsonc", "skip"):
            raise KitFlowError(
                tr("Invalid validation mode for {value1}: expected jsonc or skip", value1=name)
            )
    return rules


def template_mode(path: Path, layers: tuple[Path, ...], rules: dict[str, str]) -> str | None:
    for layer in layers:
        if path.is_relative_to(layer):
            return rules.get(path.relative_to(layer).as_posix())
    return None


JSON_STRING = r'"(?:[^"\\]|\\.)*"'
JSONC_COMMENTS = re.compile(rf"{JSON_STRING}|//[^\r\n]*|/\*[\s\S]*?\*/")
JSONC_TRAILING_COMMA = re.compile(rf'{JSON_STRING}|(?<=[\w"\]}}])[ \t\r\n]*,(?=[ \t\r\n]*[\]}}])')


def jsonc_as_json(text: str) -> str:
    # Replace comments with whitespace to preserve token boundaries and error positions.
    text = JSONC_COMMENTS.sub(
        lambda match: re.sub(r"[^\r\n]", " ", match[0]) if match[0].startswith("/") else match[0],
        text,
    )
    # A trailing comma can follow a value, but cannot be the first item.
    return JSONC_TRAILING_COMMA.sub(
        lambda match: match[0][:-1] + " " if match[0].endswith(",") else match[0], text
    )


def validate_syntax(path: Path, suffix: str | None = None, mode: str | None = None):
    if mode == "skip":
        return
    suffix = suffix or path.suffix.lower()
    if (mode != "jsonc" and suffix not in {".toml", ".json"}) or not path.exists():
        return
    content = read_file(path)
    if content is not None:
        validate_content(content, suffix, mode)


def validate_content(content: bytes, suffix: str, mode: str | None):
    if mode == "skip":
        return
    if mode == "jsonc":
        json.loads(jsonc_as_json(content.decode()))
    elif suffix == ".toml":
        tomllib.loads(content.decode())
    elif suffix == ".json":
        json.loads(content.decode())


def validation_policy(catalog: Catalog, artifacts):
    layers = tuple(p for p in (catalog.standard, catalog.root) if p is not None)
    rules = {}
    for layer in layers:
        rules.update(load_validation_rules(layer))
    return {a.path: file_policy(a, layers, rules) for a in artifacts.values() if a.kind == "file"}


def file_policy(artifact, layers, rules):
    template = artifact.template
    suffix = Path(artifact.path).suffix.lower()
    mode = None
    if template is not None:
        mode = template_mode(template, layers, rules)
        if template.suffix.lower() in {".toml", ".json"}:
            suffix = template.suffix.lower()
    return suffix, mode


def check_composition(catalog: Catalog, row: dict):
    """Check compatible pairs without rereading the same templates for every selection."""
    suffix = Path(row["path"]).suffix.lower()
    fragments = row["fragments"]
    pieces = {f["template"]: catalog.template(f["template"]) for f in fragments}
    if row.get("format") != "dotenv" and suffix not in {".toml", ".json"}:
        for piece in pieces.values():
            piece.decode()
        return
    defaults = []
    env = []
    if row.get("mise_defaults"):
        names = {
            match[1]
            for piece in pieces.values()
            for match in re.finditer(
                r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", piece.decode(), re.MULTILINE
            )
        }
        # A fallback can come from a separate defaults file. Retain Box ordering.
        referenced = set()
        candidates_by_rule = []
        for rule in catalog.data["defaults"]:
            content = catalog.template(rule["template"])
            data = mise.parse(content.decode())
            environment = mise.entry_table(data, "env")
            matching = names.intersection(environment)
            for name in matching:
                value = environment[name]
                if isinstance(value, str):
                    referenced.update(re.findall(r"\bvars\.([A-Za-z_][A-Za-z0-9_]*)", value))
            candidates_by_rule.append((rule, content, matching, mise.entry_table(data, "vars")))
        defaults = [
            (rule, content)
            for rule, content, matching, variables in candidates_by_rule
            if matching or referenced.intersection(variables)
        ]
        env = [rule for rule in catalog.data["env"] if rule["name"] in names]
    candidates = [*fragments, *(rule for rule, _ in defaults), *env]
    choices = [
        [*rule.get("when", []), *([option] if option else [])]
        for rule in candidates
        for option in rule.get("when_any", []) or [None]
    ]
    seen = set()
    for left, right in itertools.combinations_with_replacement([[], *choices], 2):
        for option in row.get("when_any", []) or [None]:
            try:
                chosen = frozenset(
                    catalog.resolve(
                        [*row.get("when", []), *left, *right, *([option] if option else [])]
                    )
                )
            except KitFlowError:
                continue
            if chosen in seen or not catalog.enabled(row, set(chosen)):
                continue
            seen.add(chosen)
            selected = set(chosen)
            examples = mise.dotenv_examples(
                [(r, c) for r, c in defaults if catalog.enabled(r, selected)],
                [r for r in env if catalog.enabled(r, selected)],
            )
            content = catalog.compose_file(row, selected, examples=examples, pieces=pieces)
            validate_content(content, suffix, None)


def configuration_issues(
    box: Path,
    project: Path | None = None,
    *,
    standard: Path | None = None,
    check_standard: bool = True,
    inspect_project=None,
) -> list[tuple[Path, str]]:
    issues = []
    personal, installed = layer_paths(box)
    default = standard if standard is not None else installed
    if check_standard and default is not None and default.is_dir():
        directory = default.resolve()
        issues.extend(configuration_issues(directory, check_standard=False))
    catalog = None
    errors = (KitFlowError, OSError, ValueError, TypeError)
    layers = tuple(layer.resolve() for layer in (default, personal) if layer is not None)
    rules = {}
    for layer in layers:
        try:
            rules.update(load_validation_rules(layer))
        except errors as error:
            issues.append((layer / "validation.toml", str(error)))
    try:
        catalog = validate_box(box, standard=standard)
        require_supported_migration(catalog.required_migration)
    except errors as error:
        issues.append((box / "kitflow-box.toml", str(error)))
    if catalog is not None:
        checked = set()
        for row in catalog.data.get("files", []):
            if "fragments" in row:
                try:
                    check_composition(catalog, row)
                except errors as error:
                    issues.append((box / "kitflow-box.toml", f"{row['path']}: {error}"))
                continue
            if row.get("empty") is True:
                continue
            for _, output, target in catalog.file_templates(row):
                if target is None or target.is_symlink():
                    continue
                suffix = Path(output).suffix.lower()
                if target.suffix.lower() in {".toml", ".json"}:
                    suffix = target.suffix.lower()
                if (target, suffix) in checked:
                    continue
                checked.add((target, suffix))
                try:
                    validate_syntax(target, suffix, template_mode(target, layers, rules))
                except errors as error:
                    issues.append((target, str(error)))
    if project is None:
        return issues
    issues.extend(project_issues(project, catalog, layers, rules, inspect_project))
    return list(dict.fromkeys(issues))


def project_issues(
    project: Path,
    catalog: Catalog | None,
    layers: tuple[Path, ...],
    rules: dict[str, str],
    inspect_project=None,
) -> list[tuple[Path, str]]:
    issues = []
    errors = (KitFlowError, OSError, ValueError, TypeError)
    if not project.is_dir():
        issues.append((project, tr("Project directory does not exist")))
        return issues
    if not (project / CONFIG).exists() and not (project / CONFIG).is_symlink():
        return issues
    document = None
    project_plan = None
    try:
        document = load_config(project)
        if catalog is not None:
            require_project_version(catalog.version, document.get("box_version", 0))
            project_plan = plan(
                project, catalog, document["selection"].get("components", []), document
            )
    except errors as error:
        issues.append((project / CONFIG, str(error)))
    if document is not None and catalog is not None:
        try:
            artifacts = (
                project_plan.desired
                if project_plan
                else catalog.render(document["selection"].get("components", []))
            )
            if not project_plan and any(artifact.directory_var for artifact in artifacts.values()):
                artifacts = resolve_file_directories(
                    project.resolve(), artifacts, read_file(project / "mise.toml")
                )
        except errors:
            artifacts = {}
        excluded = set(document["selection"].get("excluded", []))
        excluded_paths = set(document.get("state", {}).get("excluded_paths", []))
        for artifact in artifacts.values():
            if artifact.kind != "file" or is_excluded(artifact, excluded, excluded_paths):
                continue
            try:
                suffix, mode = file_policy(artifact, layers, rules)
                validate_syntax(safe_path(project, artifact.path), suffix, mode)
            except errors as error:
                issues.append((project / artifact.path, str(error)))
    path = project / "mise.toml"
    try:
        if project_plan is not None:
            changes = [
                change for change in project_plan.changes if change.artifact.path == "mise.toml"
            ]
            if updated := preview_files(replace(project_plan, changes=changes)).get("mise.toml"):
                assert isinstance(updated[1], bytes)
                mise.parse(updated[1].decode())
        content = read_file(path)
        data = {}
        if content is not None:
            text = content.decode("utf-8")
            data = mise.parse(text)
            for identity, span in mise.blocks(text).items():
                prefix, _, key = identity.partition(".")
                if prefix not in {"task", "env"} or not key:
                    raise KitFlowError(tr("Unknown managed block ID: {value1}", value1=identity))
                mise.validate_span(
                    text, Artifact(identity, "mise.toml", b"", kind=prefix, key=key), span
                )
        if inspect_project and project_plan:
            inspect_project(project_plan.selected, mise.entry_table(data, "vars"), issues)
    except errors as error:
        issues.append((path, str(error)))
    return list(dict.fromkeys(issues))

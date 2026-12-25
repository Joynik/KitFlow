"""Replace explicitly owned TOML spans without reformatting user content."""

import json
import re
import tomllib

from kitflow.catalog import Artifact, KitFlowError
from kitflow.i18n import tr

MARKER = re.compile(r"^# kitflow:(begin|end) ([A-Za-z0-9_.:-]+)[ \t]*\r?$", re.MULTILINE)
DEFAULT_SECTIONS = ("vars", "env", "settings", "task_config")
HEADER = re.compile(r"^[ \t]*\[.*\][ \t]*(?:#.*)?\r?$", re.MULTILINE)
NEXT_ENTRY = re.compile(r"(?:[ \t]*(?:#[^\n]*)?\r?\n)*[ \t]*([^\s#])")
TOKENS = re.compile(
    r"""#[^\n]*"""
    r"""|'''(?s:.*?)'{3,5}"""
    r'|"""(?:[^"\\]++|\\[\s\S]|"(?!""))*"{3,5}'
    r"""|'[^'\n]*'"""
    r'|"(?:[^"\\\n]++|\\.)*"'
)


def structural_text(text: str) -> str:
    """Hide multiline values while retaining all offsets into the original TOML."""

    def mask(match: re.Match[str]) -> str:
        token = match[0]
        return "x" * len(token) if "\n" in token else token

    return TOKENS.sub(mask, text)


def blocks(text: str) -> dict[str, tuple[int, int, str]]:
    result = {}
    opened = None
    for match in MARKER.finditer(structural_text(text)):
        direction, identity = match.groups()
        if direction == "begin":
            if opened or identity in result:
                raise KitFlowError(tr("Overlapping or duplicate KitFlow markers in mise.toml"))
            opened = (identity, match.start(), match.end())
        else:
            if not opened or opened[0] != identity:
                raise KitFlowError(
                    tr("Unpaired KitFlow markers; remove both markers to detach a block")
                )
            end = match.end()
            if end < len(text) and text[end] == "\n":
                end += 1
            result[identity] = (opened[1], end, text[opened[2] : match.start()].lstrip("\n"))
            opened = None
    if opened:
        raise KitFlowError(tr("Unpaired KitFlow markers; remove both markers to detach a block"))
    return result


def parse(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise KitFlowError(tr("Invalid mise.toml: {value1}", value1=error)) from error


def dotenv_examples(defaults: list[tuple[dict, bytes]], env_rows: list[dict]) -> tuple[str, ...]:
    """Render public Box defaults in the same order used to seed mise."""
    import tomlkit
    from tomlkit.items import InlineTable, Table

    documents = [(row, tomlkit.parse(content.decode())) for row, content in defaults]
    variables = {}
    for _, document in documents:
        for name, value in document.unwrap().get("vars", {}).items():
            variables.setdefault(name, value)

    groups: dict[str, list[str]] = {}
    seen = {"PYTHONUNBUFFERED"}

    def add(section: str, name: str, value: object, comment: str = ""):
        if name in seen or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            return
        seen.add(name)
        if isinstance(value, (bool, list)):
            value = json.dumps(value, ensure_ascii=False)
        if not isinstance(value, (str, int, float)):
            return
        text = (
            json.dumps(value, ensure_ascii=False).replace("$", r"\$")
            if isinstance(value, str)
            else str(value)
        )
        suffix = f" {comment}" if comment else ""
        groups.setdefault(section, []).append(f"{name}={text}{suffix}")

    for row, document in documents:
        section = row.get("example_section", row["id"].replace("-", " ").capitalize())
        environment = document.get("env")
        if not isinstance(environment, (Table, InlineTable)):
            continue
        for name, value in environment.unwrap().items():
            if isinstance(value, str) and ("{{" in value or "{%" in value):
                # Export the configured fallback, without evaluating paths or the local environment.
                match = re.search(r"\bvars\.([A-Za-z_][A-Za-z0-9_]*)", value)
                if not match or match[1] not in variables:
                    continue
                value = variables[match[1]]
            add(section, name, value, environment.item(name).trivia.comment)
    for row in env_rows:
        add("Environment", row["name"], row["value"])
    return tuple("\n".join([f"# {section}", *entries]) for section, entries in groups.items())


def entry_table(data: dict, section: str) -> dict:
    table = data.get(section, {})
    if not isinstance(table, dict):
        raise KitFlowError(tr("Mise section {section} must be a table", section=section))
    return table


def validate_span(text: str, artifact: Artifact, span: tuple[int, int, str]):
    payload = parse(span[2])
    if artifact.kind == "task":
        if set(payload) != {"tasks"} or set(entry_table(payload, "tasks")) != {artifact.key}:
            raise KitFlowError(
                tr("Task markers must wrap exactly task {value1}", value1=artifact.key)
            )
    else:
        if set(payload) != {artifact.key}:
            raise KitFlowError(
                tr("Environment markers must wrap exactly {value1}", value1=artifact.key)
            )
        headers = list(HEADER.finditer(structural_text(text[: span[0]])))
        if not headers or not re.fullmatch(r"\[env\][ \t]*(?:#.*)?", headers[-1].group().strip()):
            raise KitFlowError(tr("Managed environment entries must be inside a plain [env] table"))


def replace(text: str, artifact: Artifact, content: bytes | None) -> str:
    return replace_many(text, [(artifact, content)])


def replace_many(text: str, edits: list[tuple[Artifact, bytes | None]]) -> str:
    """Apply distinct managed entries against one snapshot, retaining insertion order."""
    if not edits:
        return text
    owned = blocks(text)
    replacements = []
    tasks = []
    env = []
    env_position = 0
    for artifact, content in edits:
        wrapped = ""
        if content is not None:
            wrapped = (
                f"# kitflow:begin {artifact.id}\n{content.decode().rstrip()}\n"
                f"# kitflow:end {artifact.id}\n"
            )
        span = owned.get(artifact.id)
        if span:
            validate_span(text, artifact, span)
            if artifact.kind == "task" and content is None:
                # A key below the closing marker still belongs to the preceding TOML table.
                entry = NEXT_ENTRY.match(text, span[1])
                if entry and entry[1] != "[":
                    raise KitFlowError(
                        tr(
                            "Move settings inside the markers before removing {task}",
                            task=artifact.id,
                        )
                    )
            replacements.append((span[0], span[1], wrapped))
        elif wrapped and artifact.kind == "task":
            tasks.append(wrapped)
        elif wrapped:
            if not env:
                env_position = len(tasks)
            env.append(wrapped)

    if env:
        # Each new entry goes directly below [env], ahead of previous insertions.
        entries = "".join(reversed(env))
        match = re.search(r"^\[env\][ \t]*(?:#.*)?(?:\r?\n|$)", structural_text(text), re.MULTILINE)
        if match:
            offset = match.end()
            prefix = "" if text[offset - 1] == "\n" else "\n"
            replacements.append((offset, offset, prefix + entries))
        else:
            if "env" in parse(text):
                raise KitFlowError(
                    tr("Use a plain [env] table before adding managed environment entries")
                )
            tasks.insert(env_position, "[env]\n" + entries)

    parts = []
    cursor = 0
    for start, end, value in sorted(replacements):
        parts.extend((text[cursor:start], value))
        cursor = end
    parts.append(text[cursor:])
    result = "".join(parts)
    if tasks:
        result += ("\n" if result else "") + "\n".join(tasks)
    return result


def collision(data: dict, artifact: Artifact) -> bool:
    section = "tasks" if artifact.kind == "task" else "env"
    return artifact.key in entry_table(data, section)


def unmanaged_content(text: str, artifact: Artifact) -> bytes:
    import tomlkit

    section = "tasks" if artifact.kind == "task" else "env"
    entry = {artifact.key: parse(text)[section][artifact.key]}
    return tomlkit.dumps({section: entry} if artifact.kind == "task" else entry).encode()


def reclaim(text: str, artifact: Artifact, content: bytes) -> str:
    import tomlkit
    from tomlkit.items import InlineTable

    section = "tasks" if artifact.kind == "task" else "env"
    protected, headers = protect_task_boundaries(text)
    document = tomlkit.parse(protected)
    table = document[section]
    del table[artifact.key]
    if isinstance(table, InlineTable):
        expanded = tomlkit.table()
        expanded.update(table)
        document[section] = expanded
    remaining = restore_task_boundaries(text, tomlkit.dumps(document), headers)
    updated = replace(remaining, artifact, content)
    parse(updated)
    validate_span(updated, artifact, blocks(updated)[artifact.id])
    return updated


def missing_defaults(text: str, content: bytes) -> bytes:
    """Return only absent user settings, preserving every existing value."""
    import tomlkit

    incoming = tomlkit.parse(content.decode())
    if set(incoming).difference(DEFAULT_SECTIONS):
        raise KitFlowError(
            tr("Mise defaults may contain only {value1}", value1=", ".join(DEFAULT_SECTIONS))
        )
    current = parse(text)
    for section, value in incoming.items():
        if not isinstance(value, dict) or (
            section in current and not isinstance(current[section], dict)
        ):
            raise KitFlowError(tr("Mise defaults require a {value1} table", value1=section))

    def missing(source, existing):
        result = tomlkit.table()
        for name, value in source.items():
            if name not in existing:
                result[name] = value
            elif isinstance(value, dict) and isinstance(existing[name], dict):
                nested = missing(value, existing[name])
                if nested:
                    result[name] = nested
        return result

    return tomlkit.dumps(missing(incoming, current)).encode()


def effective_defaults(artifacts) -> bytes:
    """Specific rules precede general fallbacks, including in manual review."""
    text = ""
    for artifact in artifacts:
        if artifact.kind == "defaults":
            text = add_defaults(text, artifact.content)
    return text.encode()


def add_defaults(text: str, content: bytes) -> str:
    return reset_defaults(text, missing_defaults(text, content))


def setting_keys(data: dict) -> set[tuple[str, ...]]:
    def leaves(table, prefix):
        for name, value in table.items():
            path = (*prefix, name)
            if isinstance(value, dict):
                yield from leaves(value, path)
            else:
                yield path

    return {
        path
        for section in DEFAULT_SECTIONS
        if isinstance(data.get(section), dict)
        for path in leaves(data[section], (section,))
    }


def remove_defaults(text: str, keys: tuple[tuple[str, ...], ...]) -> str:
    import tomlkit

    document = tomlkit.parse(text)
    present = setting_keys(document)
    for *parents, name in keys:
        if (*parents, name) not in present:
            continue
        table = document
        for parent in parents:
            table = table[parent]
        del table[name]
    result = tomlkit.dumps(document)
    protect_blocks(text, result)
    return result


def protect_blocks(before: str, after: str):
    if {key: span[2] for key, span in blocks(before).items()} != {
        key: span[2] for key, span in blocks(after).items()
    }:
        raise KitFlowError(tr("Mise defaults cannot change managed task or environment blocks"))


def protect_task_boundaries(text: str, source: str = "") -> tuple[str, list[str]]:
    owned = blocks(text)
    separator = "_kitflow_task_boundary"
    while separator in text or separator in source:
        separator += "_"
    # TOMLKit attaches comments before a task header to the preceding table.
    # A temporary header keeps the task's opening marker out of that table.
    protected = text
    headers = []
    for identity, (start, _, _) in reversed(list(owned.items())):
        if identity.startswith("task."):
            header = f"[{separator}_{len(headers)}]\n"
            headers.append(header)
            protected = protected[:start] + header + protected[start:]
    return protected, headers


def restore_task_boundaries(text: str, result: str, headers: list[str]) -> str:
    for header in headers:
        result = result.replace(header, "")
    protect_blocks(text, result)
    return result


def reset_defaults(text: str, content: bytes) -> str:
    """Reset only keys defined by the current box, retaining other user settings."""
    import tomlkit

    source = content.decode()
    protected, headers = protect_task_boundaries(text, source)
    document = tomlkit.parse(protected)
    incoming = tomlkit.parse(source)

    def merge(target, source):
        for name, value in source.items():
            if isinstance(value, dict) and isinstance(target.get(name), dict):
                merge(target[name], value)
            elif (
                name not in target or type(target[name]) is not type(value) or target[name] != value
            ):
                target[name] = value

    merge(document, incoming)
    return restore_task_boundaries(text, tomlkit.dumps(document), headers)

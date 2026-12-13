"""Download the example box; project operations read local files."""

import fcntl
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from importlib.resources import files
from pathlib import Path

import certifi

from kitflow.box_layout import layer_paths, validate_box_links
from kitflow.catalog import CURRENT_SCHEMA, Catalog, KitFlowError, safe_path
from kitflow.i18n import tr
from kitflow.settings import box_path, prefs

MAX_FILE_BYTES = 2 * 1024 * 1024


DEFAULT_REPOSITORY = "Joynik/KitFlow"


def standard_box_archive() -> bytes:
    repository = f"https://api.github.com/repos/{DEFAULT_REPOSITORY}"
    revisions = json.loads(fetch(f"{repository}/commits?sha=main&path=box%2F.version&per_page=1"))
    if not isinstance(revisions, list):
        raise KitFlowError(tr("Invalid standard Box revision response"))
    if not revisions:
        return fetch(f"{repository}/tarball/main")
    latest = revisions[0]
    revision = latest.get("sha") if isinstance(latest, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise KitFlowError(tr("Invalid standard Box revision commit"))
    return fetch(f"{repository}/tarball/{revision}")


def read_instructions(local: Path | None = None) -> str:
    """Prefer user instructions; fall back to the bundled usage guide offline."""
    root = local if local is not None else box_path()
    personal, standard = layer_paths(root)
    language = prefs["interface.language"]
    for directory in (personal, standard):
        if directory is None:
            continue
        localized = directory / f"INSTRUCTION.{language}.md"
        if localized.is_file():
            return localized.read_text(encoding="utf-8")
        instruction = directory / "INSTRUCTION.md"
        if instruction.is_file() and (directory == personal or language == "en"):
            return instruction.read_text(encoding="utf-8")
    return bundled_guide(language)


def bundled_guide(language):
    if language in ("ru", "uk"):
        from kitflow.i18n import locale_directory

        return (locale_directory() / f"INSTRUCTION.{language}.md").read_text(encoding="utf-8")
    compiled = globals().get("__compiled__")
    if compiled is not None:
        # A package data directory named kitflow would collide with the executable.
        return (Path(compiled.python_runtime_dir) / "INSTRUCTION.md").read_text(encoding="utf-8")
    return files("kitflow").joinpath("INSTRUCTION.md").read_text(encoding="utf-8")


def fetch(url: str) -> bytes:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "api.github.com":
        raise KitFlowError(tr("Catalog requests must use https://api.github.com"))
    headers = {"User-Agent": "KitFlow/0.1", "Accept": "application/vnd.github+json"}
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    context = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or certifi.where())
    limit = 32 * 1024 * 1024 if "/tarball/" in parsed.path else MAX_FILE_BYTES
    with urllib.request.urlopen(request, timeout=15, context=context) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise KitFlowError(tr("GitHub download exceeds size limit"))
    return data


def github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    executable = shutil.which("gh")
    if executable:
        try:
            result = subprocess.run(
                [executable, "auth", "token", "--hostname", "github.com"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                return result.stdout.strip() or None
        except OSError, subprocess.TimeoutExpired:
            pass
    return None


def extract_box(content: bytes, destination: Path):
    """Read only box entries; never let archive extraction follow links."""
    total = 0
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        for index, member in enumerate(archive):
            if index >= 10000:
                raise KitFlowError(tr("Standard box archive contains too many entries"))
            parts = member.name.split("/")
            if len(parts) < 3 or parts[1] != "box":
                continue
            relative = "/".join(parts[2:]).rstrip("/")
            if not relative or ".DS_Store" in Path(relative).parts:
                continue
            target = safe_path(destination, relative)
            if relative in seen:
                raise KitFlowError(tr("Duplicate standard box entry: {value1}", value1=relative))
            seen.add(relative)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile() and not member.issym():
                raise KitFlowError(tr("Unsupported standard box entry: {value1}", value1=relative))
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.issym():
                if relative == "kitflow-box.toml" or Path(member.linkname).is_absolute():
                    raise KitFlowError(
                        tr(
                            "Only relative template symbolic links are supported: {value1}",
                            value1=relative,
                        )
                    )
                target.symlink_to(member.linkname)
            else:
                total += member.size
                if member.size > MAX_FILE_BYTES or total > 64 * 1024 * 1024:
                    raise KitFlowError(tr("Standard box contents exceed size limit"))
                stream = archive.extractfile(member)
                if stream is None:
                    raise KitFlowError(
                        tr("Cannot read standard box entry: {value1}", value1=relative)
                    )
                with stream:
                    target.write_bytes(stream.read())


def seed_box(destination: Path):
    """Install the initial box without replacing any existing user directory."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(destination.parent, os.O_RDONLY)
    staging = None
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise KitFlowError(tr("Another KitFlow command is preparing the user box")) from error
        if destination.exists() or destination.is_symlink():
            return
        staging = Path(tempfile.mkdtemp(prefix=".box-download-", dir=destination.parent))
        print(tr("Downloading standard box…"), file=sys.stderr, flush=True)
        extract_box(standard_box_archive(), staging)
        if not (staging / "INSTRUCTION.md").exists():
            (staging / "INSTRUCTION.md").write_text(bundled_guide("en"), encoding="utf-8")
        Catalog(staging)
        staging.rename(destination)
        staging = None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise KitFlowError(
            tr(
                "Cannot prepare the initial box: {value1}. Retry online or use --box PATH.",
                value1=error,
            )
        ) from error
    except (ValueError, TypeError, tarfile.TarError) as error:
        raise KitFlowError(tr("Invalid initial box: {value1}", value1=error)) from error
    finally:
        if staging is not None:
            shutil.rmtree(staging)
        os.close(descriptor)


def prepare_user_directories(destination: Path):
    destination.mkdir(exist_ok=True)
    for name in ("tasks", "templates"):
        directory = safe_path(destination, name)
        directory.mkdir(exist_ok=True)
    manifest = safe_path(destination, "kitflow-box.toml")
    if not manifest.exists():
        with manifest.open("x", encoding="utf-8") as stream:
            stream.write(
                f"# User overrides for the standard box in standard/.\nschema = {CURRENT_SCHEMA}\n"
            )


def initialize_box(destination: Path):
    """Publish the complete initial layout only after the standard download succeeds."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".box-initialize-", dir=destination.parent) as folder:
        staging = Path(folder) / "box"
        staging.mkdir()
        seed_box(staging / "standard")
        prepare_user_directories(staging / "personal")
        Catalog(staging)
        if destination.exists() or destination.is_symlink():
            raise KitFlowError(tr("The box appeared during initialization; retry"))
        staging.rename(destination)


def settings_only(root: Path) -> bool:
    return (
        root.is_dir()
        and not root.is_symlink()
        and {p.name for p in root.iterdir()} == {"kitflow.toml"}
        and not (root / "kitflow.toml").is_symlink()
    )


def load_box(local: Path | None = None, *, check_links: bool = False) -> tuple[Catalog, dict]:
    if local is not None:
        if check_links:
            validate_box_links(local)
        return Catalog(local), {"local": str(local.resolve())}
    destination = box_path()
    if not destination.exists() and not destination.is_symlink():
        initialize_box(destination)
    elif settings_only(destination):
        with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
            staged = Path(folder) / "initial"
            initialize_box(staged)
            if not settings_only(destination):
                raise KitFlowError(tr("Box changed during initialization"))
            (staged / "personal").rename(destination / "personal")
            try:
                (staged / "standard").rename(destination / "standard")
            except BaseException:
                (destination / "personal").rename(staged / "personal")
                raise
    if check_links:
        validate_box_links(destination)
    personal, standard = layer_paths(destination)
    if personal == destination or standard is None:
        raise KitFlowError(tr("Expected standard/ and personal/ in {value1}", value1=destination))
    return Catalog(destination), {"kind": "user-box"}

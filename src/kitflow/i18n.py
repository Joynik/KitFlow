"""Translate interface text, keeping paths, user content and identifiers verbatim."""

import tomllib
from functools import cache
from pathlib import Path

from kitflow.settings import prefs


@cache
def messages(language: str):
    if language == "en":
        return {}
    return tomllib.loads((locale_directory() / f"{language}.toml").read_text(encoding="utf-8"))


def locale_directory():
    compiled = globals().get("__compiled__")
    folder = Path(compiled.python_runtime_dir) if compiled else Path(__file__).parent
    return folder / "locales"


def tr(text: str, **values) -> str:
    translated = messages(str(prefs["interface.language"])).get(text, text)
    return translated.format(**values) if values else translated

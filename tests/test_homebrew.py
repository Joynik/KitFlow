"""Validate release inputs before writing public installation metadata."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "update_homebrew", Path(__file__).parents[1] / "scripts/update_homebrew.py"
)
assert spec
assert spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def release_data():
    names = [f"kitflow-0.1.0-{platform}.tar.gz" for platform in module.PLATFORMS]
    root = "https://github.com/Joynik/KitFlow"
    release = {
        "tag_name": "0.1.0",
        "html_url": f"{root}/releases/tag/0.1.0",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": name,
                "browser_download_url": f"{root}/releases/download/0.1.0/{name}",
                "state": "uploaded",
                "digest": "sha256:" + str(index) * 64,
            }
            for index, name in enumerate(names)
        ],
    }
    return release


def test_formula_preserves_standalone_runtime_and_platform_checksums():
    release = release_data()
    result = module.formula(release)
    lines = [line.strip() for line in result.splitlines()]
    for asset in release["assets"]:
        checksum = asset["digest"].removeprefix("sha256:")
        url_line = lines.index(f'url "{asset["browser_download_url"]}"')
        assert lines[url_line + 1] == f'sha256 "{checksum}"'
    assert "macos-x86_64" not in result
    assert "depends_on arch: :arm64" in result
    assert 'libexec.install Dir["*"]' in result
    assert '(libexec/".kitflow-homebrew").write version.to_s' in result
    assert 'bin.install_symlink libexec/"kitflow"' in result


@pytest.mark.parametrize(
    "invalid", ["draft", "missing", "invalid_digest", "missing_digest", "repository"]
)
def test_formula_rejects_incomplete_or_untrusted_release(invalid):
    release = release_data()
    if invalid == "draft":
        release["draft"] = True
    elif invalid == "missing":
        release["assets"].pop()
    elif invalid == "invalid_digest":
        release["assets"][0]["digest"] = "sha256:123"
    elif invalid == "missing_digest":
        del release["assets"][0]["digest"]
    else:
        release["html_url"] = "https://example.com/releases/tag/0.1.0"
    with pytest.raises((ValueError, KeyError)):
        module.formula(release)

rustc --version
cargo --version
case "$(uname -s)" in
    Darwin)
        xcodebuild -version
        xcrun --no-cache --sdk macosx metal --version
        xcrun --no-cache --sdk macosx --find metallib
        ;;
    Linux|FreeBSD)
        command -v pkg-config
        if [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
            echo "No Wayland or X11 display. A graphical session is needed to open a window." >&2
        fi
        ;;
esac
cargo metadata --manifest-path Cargo.toml --format-version 1 --no-deps --offline >/dev/null
echo "GPUI toolchain and Cargo manifest checked."

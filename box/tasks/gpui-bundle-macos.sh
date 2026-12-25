[ "$(uname -s)" = Darwin ] || { echo "app:bundle requires macOS" >&2; exit 2; }
if [ -n "${GPUI_ICON:-}" ]; then
    [ -f "$GPUI_ICON" ] || { echo "Set gpui_icon to an existing .icns file" >&2; exit 2; }
    case "$GPUI_ICON" in *.icns) ;; *) echo "Expected an .icns icon" >&2; exit 2 ;; esac
fi
log=$(mktemp)
stage=
cleanup() {
    trap "" INT TERM HUP
    rm -f "$log"
    if [ -n "$stage" ]; then
        if [ -d "$stage/previous.app" ] && [ -d "$stage/new.app" ]; then
            if [ -e "$app" ] || [ -L "$app" ] || ! mv "$stage/previous.app" "$app"; then
                echo "Previous application retained at $stage/previous.app" >&2
                return 1
            fi
        fi
        rm -rf "$stage"
    fi
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
# Read Cargo's actual output path, including workspaces and custom target directories.
build_gpui --message-format=json-render-diagnostics > "$log"
exe=
while IFS= read -r line; do
    case "$line" in
        *'"reason":"compiler-artifact"'*'"kind":["bin"]'*'"executable":"'*)
            [ -z "$exe" ] || { echo "Select one binary with vars.rust_binary" >&2; exit 2; }
            exe=$(printf '%s' "$line" | plutil -extract executable raw -o - -)
            ;;
    esac
done < "$log"
[ -n "$exe" ] && [ -f "$exe" ] && [ -x "$exe" ] || { echo "No application binary built" >&2; exit 2; }
binary=$(basename "$exe")
name=${GPUI_APP_NAME:-$binary}
case "$name" in .*|*/*|-*) echo "Invalid application name" >&2; exit 2 ;; esac
identifier=${GPUI_BUNDLE_ID:-local.$(printf '%s' "$binary" | LC_ALL=C tr -c 'A-Za-z0-9.-' '-')}
case "$identifier" in .*|*.|*..*|*[!A-Za-z0-9.-]*) echo "Invalid bundle identifier" >&2; exit 2 ;; esac
version=${GPUI_APP_VERSION:-0.1.0}
case "$version" in .*|*.|*..*|*[!0-9.]*) echo "Use a numeric application version" >&2; exit 2 ;; esac
folder=$(dirname "$exe")
app="$folder/$name.app"
stage=$(mktemp -d "$folder/.kitflow-bundle.XXXXXX")
contents="$stage/new.app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources"
cp "$exe" "$contents/MacOS/$binary"
printf '%s\n' "$binary" > "$contents/Resources/.kitflow-bundle"
plist="$contents/Info.plist"
plutil -create xml1 "$plist"
plutil -insert CFBundlePackageType -string APPL "$plist"
plutil -insert CFBundleName -string "$name" "$plist"
plutil -insert CFBundleExecutable -string "$binary" "$plist"
plutil -insert CFBundleIdentifier -string "$identifier" "$plist"
plutil -insert CFBundleShortVersionString -string "$version" "$plist"
plutil -insert CFBundleVersion -string "$version" "$plist"
if [ -n "${GPUI_ICON:-}" ]; then
    cp "$GPUI_ICON" "$contents/Resources/AppIcon.icns"
    plutil -insert CFBundleIconFile -string AppIcon.icns "$plist"
fi
codesign --force --sign - "$stage/new.app"
codesign --verify "$stage/new.app"
if [ -e "$app" ] || [ -L "$app" ]; then
    if [ -L "$app" ] || [ ! -f "$app/Contents/Resources/.kitflow-bundle" ] ||
        [ "$(cat "$app/Contents/Resources/.kitflow-bundle")" != "$binary" ]; then
        echo "Refusing to replace an unrecognized application: $app" >&2
        exit 2
    fi
    mv "$app" "$stage/previous.app"
fi
mv "$stage/new.app" "$app"
printf '%s\n' "$app"

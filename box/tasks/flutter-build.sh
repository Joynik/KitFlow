platform=${FLUTTER_BUILD_TARGET:-web}
case "$platform" in
    apk|appbundle|ios|ipa|macos|linux|windows|web) ;;
    *) echo "Invalid vars.flutter_build_target: $platform" >&2; exit 2 ;;
esac
set -- build "$platform" --release --no-pub --target "${DART_ENTRYPOINT:-lib/main.dart}"
if [ -n "${FLUTTER_FLAVOR:-}" ]; then set -- "$@" --flavor "$FLUTTER_FLAVOR"; fi
flutter "$@"

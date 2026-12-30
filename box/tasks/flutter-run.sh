set -- run --no-pub --target "${DART_ENTRYPOINT:-lib/main.dart}"
if [ -n "${FLUTTER_DEVICE:-}" ]; then set -- "$@" --device-id "$FLUTTER_DEVICE"; fi
if [ -n "${FLUTTER_FLAVOR:-}" ]; then set -- "$@" --flavor "$FLUTTER_FLAVOR"; fi
flutter "$@"

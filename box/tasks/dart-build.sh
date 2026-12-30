entry=${DART_ENTRYPOINT:-}
if [ -z "$entry" ]; then
    set -- bin/*.dart
    if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
        echo "Set vars.dart_entrypoint to the Dart file to compile" >&2
        exit 2
    fi
    entry=$1
fi
[ -f "$entry" ] || { echo "Missing Dart entry point: $entry" >&2; exit 2; }
name=${entry##*/}
mkdir -p build
dart compile exe "$entry" -o "build/${name%.dart}"

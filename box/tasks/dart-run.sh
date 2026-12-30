if [ -n "${DART_ENTRYPOINT:-}" ]; then
    dart run "$DART_ENTRYPOINT"
else
    dart run
fi

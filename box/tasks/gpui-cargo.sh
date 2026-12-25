build_gpui() {
    if [ -n "${RUST_BINARY:-}" ]; then
        set -- --bin "$RUST_BINARY" "$@"
    fi
    cargo build --manifest-path Cargo.toml --release "$@"
}

case "${SQLITE_MODE:-local}" in
    local) ;;
    remote) echo "This task requires a local SQLite file; use the remote service's database tools." >&2; exit 2 ;;
    *) echo "SQLITE_MODE must be local or remote." >&2; exit 2 ;;
esac
[ "${DATABASE_EXECUTION_MODE:-native}" = native ] || { echo "Prepare SQLite in the container explicitly" >&2; exit 2; }
: "${SQLITE_DATABASE_PATH:?Set vars.sqlite_database_path}"
check_target() {
    [ ! -e "$SQLITE_DATABASE_PATH" ] && [ ! -L "$SQLITE_DATABASE_PATH" ] || { echo "SQLite database already exists" >&2; exit 2; }
    for suffix in -wal -shm -journal; do
        if [ -e "$SQLITE_DATABASE_PATH$suffix" ] || [ -L "$SQLITE_DATABASE_PATH$suffix" ]; then
            echo "Stop the SQLite application and finish journal recovery before replacing the database" >&2
            exit 2
        fi
    done
}
check_target
mkdir -p "$(dirname "$SQLITE_DATABASE_PATH")"
temporary=$(mktemp "$(dirname "$SQLITE_DATABASE_PATH")/.kitflow-prepare.XXXXXX")
trap 'rm -f "$temporary" "$temporary-journal" "$temporary-wal" "$temporary-shm"' EXIT
trap "exit 1" HUP INT TERM
if [ -n "${SQLITE_INIT_SQL:-}" ]; then
    [ -f "$SQLITE_INIT_SQL" ] || { echo "Initialization SQL does not exist: $SQLITE_INIT_SQL" >&2; exit 2; }
    sqlite3 -bail "$temporary" ".read /dev/stdin" "BEGIN; ROLLBACK;" < "$SQLITE_INIT_SQL"
else
    sqlite3 -bail "$temporary" 'PRAGMA user_version=0;'
fi
[ -s "$temporary" ] && [ "$(sqlite3 -readonly "$temporary" 'PRAGMA integrity_check;')" = ok ] || { echo "Invalid or empty SQLite database" >&2; exit 1; }
check_target
ln "$temporary" "$SQLITE_DATABASE_PATH"

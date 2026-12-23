#!/usr/bin/env bash
# Run as an unprivileged backup account on Linux with PostgreSQL 16 client/server tools.
set -euo pipefail
umask 077
: "${PGSERVICE:?set the backup service name}"
: "${BACKUP_DIR:?set an absolute private archive directory}"
[[ "$BACKUP_DIR" = /* && -d "$BACKUP_DIR" && -O "$BACKUP_DIR" ]] || exit 2
exec 9>"$BACKUP_DIR/.backup.lock"
flock -n 9 || exit 3
stage=$(mktemp -d "$BACKUP_DIR/.check.XXXXXXXX")
cleanup() {
    if [[ -f "$stage/db/postmaster.pid" ]]; then
        pg_ctl -D "$stage/db" -m fast -w stop >/dev/null || return 1
    fi
    rm -rf -- "$stage"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
archive="$BACKUP_DIR/twiggy-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump -w -Fc --no-acl -f "$stage/data.dump"
# Restore with no inherited source connection settings, using a private Unix socket.
env -i PATH="$PATH" HOME="$stage" LC_ALL=C bash -eu -o pipefail -s -- "$stage" <<'RESTORE'
dir=$1
cd "$dir"
[[ "$dir" =~ ^/[A-Za-z0-9_./-]+$ && ${#dir} -lt 88 ]] || exit 2
initdb -D db -U verifier --auth-local=trust --auth-host=reject -E UTF8 >/dev/null
pg_ctl -D db -l server.log -o "-c listen_addresses='' -k $dir -p 55432" -w start >/dev/null
export PGHOST="$dir" PGPORT=55432 PGUSER=verifier PGDATABASE=postgres
pg_restore --exit-on-error --no-owner --no-acl --dbname=postgres data.dump
psql -X -v ON_ERROR_STOP=1 -Atc 'SELECT count(*) FROM public.alembic_version' | grep -qx 1
psql -X -v ON_ERROR_STOP=1 -c 'SELECT 1 FROM public.users, public.orders LIMIT 0' >/dev/null
pg_ctl -D db -m fast -w stop >/dev/null
RESTORE
mv -n "$stage/data.dump" "$archive"
[[ ! -e "$stage/data.dump" ]]
printf 'backup_verified %s\n' "${archive##*/}"

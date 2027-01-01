#!/usr/bin/env bash
# One dated backup of the database and the uploaded files; old ones are removed.
#
#   bash scripts/backup.sh
#
# Daily from root's cron (docs/deployment.md, Backups):
#   30 3 * * * cd /srv/kloudchat && bash scripts/backup.sh >> /var/log/kloudchat-backup.log 2>&1
#
# From the environment, else .env:
#   KCHAT_BACKUP_DIR        where they go (default data/backups)
#   KCHAT_BACKUP_KEEP_DAYS  days each is kept (default 14)
#
# <dir>/<date>T<time>/db.dump  pg_dump custom format
# <dir>/<date>T<time>/files/   every upload; unchanged files are hard links to the backup before
#
# A failed run exits non-zero, leaves no dated directory and removes no earlier backup.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
umask 077
# shellcheck source=scripts/lib/env.sh
. scripts/lib/env.sh

setting() {
  local value=${!1:-}
  [ -n "$value" ] || value=$(_kchat_env_get "$1" || true)
  printf '%s' "${value:-$2}"
}

fail() { echo "backup failed: $*" >&2; exit 1; }

dir=$(setting KCHAT_BACKUP_DIR data/backups)
keep=$(setting KCHAT_BACKUP_KEEP_DAYS 14)
db_user=$(setting KCHAT_DB_USER kchat)
[[ $keep =~ ^[1-9][0-9]{0,4}$ ]] || fail "KCHAT_BACKUP_KEEP_DAYS must be a number of days, 1 or more"
command -v rsync >/dev/null || fail "rsync is not installed"
[ -d data/files ] || fail "data/files not found in $PWD"

mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
exec 9>"$dir/.lock"
flock -n 9 || fail "another backup is running"

backups() {
  find "$dir" -mindepth 1 -maxdepth 1 -type d \
    -name '20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]' -printf '%f\n' | sort
}

rm -rf "$dir"/.partial-*
name=$(date +%FT%H%M%S)
part="$dir/.partial-$name"
trap 'rm -rf "$part"' EXIT
mkdir -p "$part/files"

# The database first: a file added meanwhile is an extra one, not a missing one.
docker compose exec -T db pg_dump -U "$db_user" -Fc kchat > "$part/db.dump" || fail "pg_dump"
docker compose exec -T db pg_restore -f /dev/null < "$part/db.dump" || fail "the dump does not read back"

last=$(backups | tail -n 1)
link=()
[ -z "$last" ] || link=(--link-dest="$dir/$last/files")
code=0
rsync -a "${link[@]}" data/files/ "$part/files/" || code=$?
# 24: a file deleted while copying
[ "$code" = 0 ] || [ "$code" = 24 ] || fail "rsync exited with $code"

mv "$part" "$dir/$name"

oldest=$(date -d "$keep days ago" +%FT%H%M%S)
while read -r old; do
  if [[ $old < $oldest ]]; then
    rm -rf "${dir:?}/$old"
    echo "removed $old"
  fi
done < <(backups)

echo "backed up to $dir/$name (database $(du -h "$dir/$name/db.dump" | cut -f1), $(find "$dir/$name/files" -type f | wc -l) files)"

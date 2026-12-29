#!/usr/bin/env bash
# build.sh TASK DESTDIR -> DESTDIR/repo (branch main, base commit + one feature commit)
set -euo pipefail
task=${1:?task}; dest=${2:?destdir}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
src=$here/src/$task
[ -d "$src" ] || { echo "unknown task $task" >&2; exit 2; }
[ -e "$dest/repo" ] && { echo "$dest/repo exists" >&2; exit 2; }
umask 022
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null TZ=UTC LC_ALL=C
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
mkdir -p "$dest/repo"; cd "$dest/repo"
git init -q -b main --template= .
git config user.name dev; git config user.email dev@example.com
git config commit.gpgsign false; git config core.autocrlf false
step() { # dir message date
  (cd "$1" && find . -type f -not -path '*/__pycache__/*' -print0 | sort -z) | while IFS= read -r -d '' f; do
    mkdir -p "$(dirname "$f")"; cat "$1/$f" > "$f"; chmod 644 "$f"
  done
  git add -A
  GIT_AUTHOR_DATE="$3" GIT_COMMITTER_DATE="$3" git commit -q -F "$2"
}
step "$src/base" "$src/base.msg" "2025-03-03T09:12:00+00:00"
step "$src/head" "$src/head.msg" "2025-03-06T15:40:00+00:00"

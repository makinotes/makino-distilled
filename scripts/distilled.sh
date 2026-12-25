#!/usr/bin/env bash
# Distilled terminal client entry point. Everything runs in distilled.py; without
# Python 3 only today's brief is available, fetched with curl. Works with bash 3.2.
set -u

DIR="$(cd "$(dirname "$0")" && pwd)"
for p in python3 python; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 6))' 2>/dev/null; then
    exec "$p" -I "$DIR/distilled.py" "$@"
  fi
done

BASE="${DISTILLED_BASE:-https://ai.makinote.cn}"
OUT_DIR="${DISTILLED_DIR:-$HOME/distilled}"
args=()
for a in "$@"; do [ "$a" = "--auto" ] || args+=("$a"); done
if [ "${#args[@]}" -gt 0 ] && [ "${args[0]}" != "today" ]; then
  echo "This command needs Python 3. Without it only today's brief works: /makino-distilled" >&2
  exit 1
fi

fetch() { # url dest
  local n
  for n in 1 2; do
    curl -fsS --connect-timeout 6 --max-time 20 "$1" -o "$2" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}

mkdir -p "$OUT_DIR" 2>/dev/null || { echo "Cannot create $OUT_DIR. Set DISTILLED_DIR to a writable folder." >&2; exit 1; }
TMP="$(mktemp "${TMPDIR:-/tmp}/distilled.XXXXXX")" || exit 1
trap 'rm -f "$TMP"' EXIT
fetch "$BASE/skill/manifest.json?c=skill" "$TMP" || { echo "Data unavailable. Check that you can reach https://ai.makinote.cn, then retry." >&2; exit 2; }
if grep -q '"status": *"off"' "$TMP"; then
  echo "Distilled 暂停对 skill 提供数据。网页版：https://ai.makinote.cn" >&2
  exit 3
fi
EDITION="$(grep -o '"edition": *"[0-9-]*"' "$TMP" | grep -o '[0-9][0-9-]*')"
fetch "$BASE/skill/v1/today.md?c=skill" "$TMP" || { echo "Data unavailable. Retry in a few minutes." >&2; exit 2; }
head -1 "$TMP" | grep -q '^DISTILLED' || { echo "Data unavailable (unexpected content)." >&2; exit 2; }
FILE="$OUT_DIR/distilled-${EDITION:-latest}.md"
cp "$TMP" "$FILE"
cat "$TMP"
printf '\nSaved to %s\n' "$FILE"

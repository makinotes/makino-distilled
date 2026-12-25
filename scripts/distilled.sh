#!/usr/bin/env bash
# Distilled terminal client.
#   distilled.sh            fetch the daily digest, save it, print the entity index
#   distilled.sh all        fetch and save the digest, print only the saved path
#   distilled.sh <entity>   render one entity with all its articles
# Works with the bash 3.2 that ships with macOS.
set -u

BASE="https://ai.makinote.cn"
REMOTE_SKILL="https://raw.githubusercontent.com/makinotes/makino-distilled/main/SKILL.md"
SKILL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR="${DISTILLED_DIR:-$HOME/distilled}"
ARG="$(printf '%s' "${*:-}" | sed 's/^ *//; s/ *$//')"

die() {
  printf '%s\n' "$@" >&2
  exit 1
}

unavailable() {
  die "Data unavailable ($1). Possible causes:" \
    "- Network: check that you can reach https://ai.makinote.cn" \
    "- Update window: data refreshes once a day around 06:45 Beijing time; retry in a few minutes" \
    "- Pipeline issue: open https://ai.makinote.cn to see whether the website is working"
}

fetch() { # url dest; retries TLS and connection drops too, which curl --retry skips
  local n
  for n in 1 2 3; do
    curl -fsS --connect-timeout 10 --max-time 60 "$1" -o "$2" 2>/dev/null && return 0
    [ "$n" -lt 3 ] && sleep 2
  done
  return 1
}

skill_version() { # file -> 4.4.0
  grep -m1 '^version:' "$1" 2>/dev/null | tr -dc '0-9.'
}

ver_gt() { # succeeds when $1 > $2
  local IFS=.
  local a b i x y
  a=($1)
  b=($2)
  for i in 0 1 2; do
    x=${a[i]:-0}
    y=${b[i]:-0}
    [ "$x" -gt "$y" ] 2>/dev/null && return 0
    [ "$x" -lt "$y" ] 2>/dev/null && return 1
  done
  return 1
}

update_notice() { # silent on any failure
  local remote localv remotev
  remote="$TMP.remote"
  curl -fsS --max-time 5 "$REMOTE_SKILL" -o "$remote" 2>/dev/null || return 0
  localv="$(skill_version "$SKILL_DIR/SKILL.md")"
  remotev="$(skill_version "$remote")"
  if [ -n "$localv" ] && [ -n "$remotev" ] && ver_gt "$remotev" "$localv"; then
    printf '[UPDATE] Distilled v%s available (you have v%s). Run: git -C "%s" pull\n\n' \
      "$remotev" "$localv" "$SKILL_DIR"
  fi
}

mkdir -p "$OUT_DIR" 2>/dev/null || die "Cannot create $OUT_DIR. Set DISTILLED_DIR to a writable folder."
TMP="$(mktemp "${TMPDIR:-/tmp}/distilled.XXXXXX")" || die "Cannot create a temp file."
trap 'rm -f "$TMP" "$TMP.remote" "$TMP.update"' EXIT

update_notice >"$TMP.update" &
UPDATE_PID=$!

if [ -n "$ARG" ] && [ "$ARG" != "all" ]; then
  PY=""
  for p in python3 python; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info[0] < 3)' 2>/dev/null; then
      PY="$p"
      break
    fi
  done
  [ -n "$PY" ] || die "Entity detail needs Python 3. The full digest (/makino-distilled) works without it."
  fetch "$BASE/lists/watchlist.json?c=skill" "$TMP" || unavailable "download failed"
  wait "$UPDATE_PID"
  cat "$TMP.update"
  "$PY" -I "$SKILL_DIR/scripts/render_entity.py" "$TMP" "$OUT_DIR" "$ARG"
  exit $?
fi

fetch "$BASE/distilled-latest.md?c=skill" "$TMP" || unavailable "download failed"
head -1 "$TMP" | grep -q '^DISTILLED' || unavailable "unexpected content"

# Name the file after the data date ("data from MM-DD"), not the local clock.
MD="$(grep -m1 -o 'data from [0-9][0-9]-[0-9][0-9]' "$TMP" | grep -o '[0-9][0-9]-[0-9][0-9]$')"
YEAR="$(TZ=Asia/Shanghai date +%Y)"
if [ -n "$MD" ]; then
  [[ "$MD" > "$(TZ=Asia/Shanghai date +%m-%d)" ]] && YEAR=$((YEAR - 1))
  DAY="$YEAR-$MD"
else
  DAY="$(TZ=Asia/Shanghai date +%Y-%m-%d)"
fi
FILE="$OUT_DIR/distilled-$DAY.md"
cp "$TMP" "$FILE" || die "Cannot write $FILE"

wait "$UPDATE_PID"
cat "$TMP.update"

if [ "$ARG" = "all" ]; then
  printf 'Saved to %s\n' "$FILE"
  exit 0
fi

awk '/^━━━/ { exit } { print }' "$TMP"
awk '/^◆/ { print; if ((getline line) > 0) print line; print "" }' "$TMP"
cat <<EOF
Saved to ${FILE}（完整摘要：每个主题分数最高的 3 篇，含链接）
单个实体看全部文章：/makino-distilled <名称>，例如 /makino-distilled claude
全文贴进对话：/makino-distilled all
使用问题或建议 → GitHub issue，或公众号「马奇诺」后台留言
EOF

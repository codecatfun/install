#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
unset api_key
api_key="${CODECAT_SETUP_KEY:-}"
unset CODECAT_SETUP_KEY
[ -z "${SUDO_USER:-}" ] || { echo '请以普通用户运行。' >&2; exit 1; }
node_ready() {
  local version
  version="$(node -v 2>/dev/null)" && command -v npm >/dev/null &&
    [[ "$version" =~ ^v([0-9]+)\.([0-9]+)\. ]] &&
    { [ "${BASH_REMATCH[1]}" -gt 24 ] || { [ "${BASH_REMATCH[1]}" -eq 24 ] && [ "${BASH_REMATCH[2]}" -ge 9 ]; }; }
}
node_ready || { echo '需要 Node.js 24.9+ 和 npm：https://nodejs.org/' >&2; exit 1; }
script="$(dirname "${BASH_SOURCE[0]}")/deepseek-harness.cjs"
if [ -n "$api_key" ]; then
  case "$api_key" in *[!A-Za-z0-9._-]*) echo 'API Key 为空或包含非法字符。' >&2; exit 1;; esac
  printf '%s\n' "$api_key" | node "$script" web --key-stdin
else
  node "$script" web
fi

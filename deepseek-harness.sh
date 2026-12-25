#!/usr/bin/env bash
set -euo pipefail
umask 077
[ -z "${SUDO_USER:-}" ] || { echo '请以普通用户运行。' >&2; exit 1; }
node_ready() {
  local version
  version="$(node -v 2>/dev/null)" && command -v npm >/dev/null &&
    [[ "$version" =~ ^v([0-9]+)\.([0-9]+)\. ]] &&
    { [ "${BASH_REMATCH[1]}" -gt 24 ] || { [ "${BASH_REMATCH[1]}" -eq 24 ] && [ "${BASH_REMATCH[2]}" -ge 9 ]; }; }
}
node_ready || { echo '需要 Node.js 24.9+ 和 npm：https://nodejs.org/' >&2; exit 1; }
script="$(dirname "${BASH_SOURCE[0]}")/deepseek-harness.cjs"
node "$script" web

#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
unset api_key
api_key="${CODECAT_SETUP_KEY:-}"
unset CODECAT_SETUP_KEY
app=''
for candidate in "$HOME/Applications/DeepSeek Harness.app" "/Applications/DeepSeek Harness.app"; do
  if [ -x "$candidate/Contents/MacOS/DeepSeek Harness" ]; then
    app="$candidate/Contents/MacOS/DeepSeek Harness"
    break
  fi
done
[ -n "$app" ] || { echo '请先安装 DeepSeek Harness 桌面应用：https://www.deepseek.com/en/harness/' >&2; exit 1; }
script="$(dirname "${BASH_SOURCE[0]}")/deepseek-harness.cjs"
if [ -n "$api_key" ]; then
  case "$api_key" in *[!A-Za-z0-9._-]*) echo 'API Key 为空或包含非法字符。' >&2; exit 1;; esac
  printf '%s\n' "$api_key" | ELECTRON_RUN_AS_NODE=1 "$app" "$script" desktop --key-stdin
else
  ELECTRON_RUN_AS_NODE=1 "$app" "$script" desktop
fi

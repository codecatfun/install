#!/usr/bin/env bash
set -euo pipefail
umask 077
app=''
for candidate in "$HOME/Applications/DeepSeek Harness.app" "/Applications/DeepSeek Harness.app"; do
  if [ -x "$candidate/Contents/MacOS/DeepSeek Harness" ]; then
    app="$candidate/Contents/MacOS/DeepSeek Harness"
    break
  fi
done
[ -n "$app" ] || { echo '请先安装 DeepSeek Harness 桌面应用：https://www.deepseek.com/en/harness/' >&2; exit 1; }
script="$(dirname "${BASH_SOURCE[0]}")/deepseek-harness.cjs"
ELECTRON_RUN_AS_NODE=1 "$app" "$script" desktop

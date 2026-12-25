#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
unset api_key
api_key="${CODECAT_SETUP_KEY:-}"
unset CODECAT_SETUP_KEY
if [ -n "${SUDO_USER:-}" ]; then echo '请以普通用户运行。' >&2; exit 1; fi
config="$HOME/.codex/config.toml"
if [ -L "$config" ] || { [ -e "$config" ] && [ ! -f "$config" ]; }; then
  echo 'config.toml 须为普通文件，原配置未修改。' >&2
  exit 1
fi
if [ -f "$config" ]; then
  echo '脚本会备份旧 config.toml，再写入 Codecat 配置。原有 MCP、其他供应商等设置保留在备份中。'
fi
read_codecat_key() (
  tty_mode="$(stty -g <&3)" || exit 1
  trap 'stty "$tty_mode" <&3' EXIT
  trap 'printf "\n" >&3; exit 130' INT
  trap 'exit 1' HUP TERM
  stty -echo -echonl -icanon min 1 time 0 <&3 || exit 1
  printf '请输入 Codecat API Key: ' >&3
  key=''
  while IFS= read -r -n 1 char <&3; do
    case "$char" in
      ''|$'\r') printf '\n' >&3; printf '%s' "$key"; exit ;;
      $'\004') printf '\n' >&3; exit 1 ;;
      $'\010'|$'\177') if [ -n "$key" ]; then key="${key%?}"; printf '\b \b' >&3; fi ;;
      *) key="$key$char"; printf '*' >&3 ;;
    esac
  done
  exit 1
)
if [ -z "$api_key" ]; then
  exec 3<>/dev/tty || { echo '需要交互终端。' >&2; exit 1; }
  api_key="$(read_codecat_key)"
fi
case "$api_key" in ''|*[!A-Za-z0-9._-]*) echo 'API Key 为空或包含非法字符。' >&2; exit 1;; esac
mkdir -p "$(dirname "$config")"
if [ -f "$config" ]; then
  backup="$(mktemp "$config.bak.XXXXXXXX")"
  if ! cat "$config" > "$backup"; then
    rm -f "$backup"
    echo '备份失败，原配置未修改。' >&2
    exit 1
  fi
  printf '旧配置已备份到 %s\n' "$backup"
fi
temp="$(mktemp "$config.tmp.XXXXXXXX")"
trap 'rm -f "$temp"' EXIT
printf '%s\n' 'model_provider = "codecat"' 'model = "gpt-6.2-sol"' 'model_context_window = 270000' '' \
  '[model_providers.codecat]' 'name = "Codecat"' 'base_url = "https://api.catgw.com/v1"' \
  'wire_api = "responses"' 'requires_openai_auth = false' \
  "experimental_bearer_token = \"$api_key\"" > "$temp"
mv -f "$temp" "$config"
trap - EXIT
unset api_key
echo '已保存 Codecat 配置；重启 Codex 后生效。'
if ! codex --version >/dev/null 2>&1 && [ -x "${CODEX_INSTALL_DIR:-$HOME/.local/bin}/codex" ]; then
  export PATH="${CODEX_INSTALL_DIR:-$HOME/.local/bin}:$PATH"
fi
if ! codex --version >/dev/null 2>&1; then
  echo '未检测到 CLI，如需使用请自行安装：https://developers.openai.com/codex/cli/'
fi

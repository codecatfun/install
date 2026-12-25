#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
unset api_key
api_key="${CODECAT_SETUP_KEY:-}"
unset CODECAT_SETUP_KEY
if [ -n "${SUDO_USER:-}" ]; then echo '请以普通用户运行。' >&2; exit 1; fi
config="$HOME/.claude/settings.json"
if [ -e "$config" ] || [ -L "$config" ]; then
  python=''
  for candidate in python3 python3.15 python3.14 python3.13 python3.12 python3.11 python; do
    if "$candidate" -I -c 'import json' >/dev/null 2>&1; then
      python="$candidate"
      break
    fi
  done
  if [ -z "$python" ]; then
    echo '合并配置需要 Python 3，请先安装：https://www.python.org/downloads/' >&2
    exit 1
  fi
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
if [ -e "$config" ] || [ -L "$config" ]; then
CODECAT_KEY="$api_key" "$python" -I - <<'PY'
import json, os, pathlib, tempfile
path = pathlib.Path.home() / '.claude/settings.json'
old = path.read_text() if path.exists() else '{}'
data = json.loads(old)
if not isinstance(data, dict) or not isinstance(data.get('env', {}), dict):
    raise SystemExit('现有 settings.json 或 env 不是对象，未修改文件。')
data.setdefault('env', {}).update(ANTHROPIC_BASE_URL='https://api.catgw.com', ANTHROPIC_AUTH_TOKEN=os.environ['CODECAT_KEY'], ANTHROPIC_MODEL='claude-opus-5-5')
path.parent.mkdir(parents=True, exist_ok=True)
if path.exists():
    fd, backup = tempfile.mkstemp(prefix=path.name + '.bak.', dir=path.parent)
    with os.fdopen(fd, 'w') as f: f.write(old)
fd, temp = tempfile.mkstemp(prefix=path.name + '.tmp.', dir=path.parent)
with os.fdopen(fd, 'w') as f: json.dump(data, f, ensure_ascii=False, indent=2)
os.replace(temp, path)
PY
else
  mkdir -p "$(dirname "$config")"
  temp="$(mktemp "$config.tmp.XXXXXXXX")"
  printf '{\n  "env": {\n    "ANTHROPIC_BASE_URL": "https://api.catgw.com",\n    "ANTHROPIC_AUTH_TOKEN": "%s",\n    "ANTHROPIC_MODEL": "claude-opus-5-5"\n  }\n}\n' "$api_key" > "$temp"
  mv -f "$temp" "$config"
fi
unset api_key
echo '已保存 Codecat 配置并保留其他设置；重启 Claude Code 后生效。'
if ! claude --version >/dev/null 2>&1 && [ -x "$HOME/.local/bin/claude" ]; then
  export PATH="$HOME/.local/bin:$PATH"
fi
if ! claude --version >/dev/null 2>&1; then
  echo '未检测到 CLI，如需使用请自行安装：https://code.claude.com/docs/zh-CN/setup'
fi

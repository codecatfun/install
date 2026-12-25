#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
if [ -n "${SUDO_USER:-}" ]; then echo '请以普通用户运行。' >&2; exit 1; fi
exec 3<>/dev/tty || { echo '需要交互终端。' >&2; exit 1; }
command -v openclaw >/dev/null || { echo '请先安装客户端：https://docs.openclaw.ai/install' >&2; exit 1; }
command -v python3 >/dev/null || { echo '请先安装 Python 3：https://www.python.org/downloads/' >&2; exit 1; }
printf 'Codecat 通道：1) Claude 2) OpenAI / Codex [1]: ' >&3
read -r channel <&3
case "${channel:-1}" in 1|2) ;; *) echo '无效选择。' >&2; exit 1;; esac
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
api_key="$(read_codecat_key)"
case "$api_key" in ''|*[!A-Za-z0-9._-]*) echo 'API Key 为空或包含非法字符。' >&2; exit 1;; esac
config_path="$(NO_COLOR=1 openclaw config file)" || { echo '无法获取 OpenClaw 配置文件路径。' >&2; exit 1; }
[ -n "$config_path" ] || { echo '无法获取 OpenClaw 配置文件路径。' >&2; exit 1; }
CODECAT_PATH="$config_path" CODECAT_KEY="$api_key" CODECAT_CHANNEL="${channel:-1}" python3 -I - <<'PY'
import json, os, pathlib, tempfile
lines = os.environ['CODECAT_PATH'].strip().splitlines()
if not lines: raise SystemExit('无法获取 OpenClaw 配置文件路径。')
config_path = lines[-1]
if config_path.startswith('$OPENCLAW_HOME/') and os.environ.get('OPENCLAW_HOME'):
    config_path = str(pathlib.Path(os.environ['OPENCLAW_HOME']).expanduser().absolute() / config_path.split('/', 1)[1])
path = pathlib.Path(config_path).expanduser()
if not path.is_absolute() or path.is_symlink() or (path.exists() and not path.is_file()):
    raise SystemExit('OpenClaw 配置路径须指向普通文件。')
old = path.read_text() if path.exists() else '{}'
try: data = json.loads(old)
except ValueError: raise SystemExit('现有配置需要标准 JSON；JSON5 请使用 OpenClaw 官方配置工具，未修改文件。')
if not isinstance(data, dict): raise SystemExit('现有配置不是对象，未修改文件。')
claude = os.environ['CODECAT_CHANNEL'] == '1'
provider = 'codecat-claude' if claude else 'codecat-codex'
model = 'claude-opus-5-5' if claude else 'gpt-6.1-sol'
providers = data.setdefault('models', {}).setdefault('providers', {})
entry = providers.setdefault(provider, {})
entry.update(baseUrl='https://api.catgw.com' + ('' if claude else '/v1'), apiKey=os.environ['CODECAT_KEY'], api='anthropic-messages' if claude else 'openai-responses')
models = entry.setdefault('models', [])
if not any(m.get('id') == model for m in models): models.append(dict(id=model, name=model))
defaults = data.setdefault('agents', {}).setdefault('defaults', {})
if isinstance(defaults.get('model'), str): defaults['model'] = {}
defaults.setdefault('model', {})['primary'] = provider + '/' + model
path.parent.mkdir(parents=True, exist_ok=True)
if path.exists():
    fd, backup = tempfile.mkstemp(prefix=path.name + '.bak.', dir=path.parent)
    with os.fdopen(fd, 'w') as f: f.write(old)
fd, temp = tempfile.mkstemp(prefix=path.name + '.tmp.', dir=path.parent)
with os.fdopen(fd, 'w') as f: json.dump(data, f, ensure_ascii=False, indent=2)
os.replace(temp, path)
print('已保存 Codecat 提供商；运行 openclaw chat 开始，未启动网关或模型请求。')
PY
unset api_key

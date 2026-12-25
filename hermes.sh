#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
if [ -n "${SUDO_USER:-}" ]; then echo '请以普通用户运行。' >&2; exit 1; fi
exec 3<>/dev/tty || { echo '需要交互终端。' >&2; exit 1; }
export PATH="$HOME/.local/bin:$HOME/.hermes/bin:$PATH"
command -v hermes >/dev/null || { echo '请先安装客户端：https://hermesagent.com/docs/getting-started/installation' >&2; exit 1; }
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
python_bin=''
for candidate in "$HOME/.hermes/hermes-agent/venv/bin/python" "$HOME/.hermes/hermes-agent/.venv/bin/python" "$HOME/.hermes"/installs/*/environments/*/bin/python python3; do
  if "$candidate" -I -c 'import yaml' >/dev/null 2>&1; then python_bin="$candidate"; break; fi
done
[ -n "$python_bin" ] || { echo '需要 Python 3 和 PyYAML，请使用 Hermes 官方虚拟环境或安装 PyYAML。' >&2; exit 1; }
CODECAT_KEY="$api_key" CODECAT_CHANNEL="${channel:-1}" "$python_bin" -I - <<'PY'
import os, pathlib, tempfile, yaml
path = pathlib.Path.home() / '.hermes/config.yaml'
old = path.read_text() if path.exists() else ''
data = yaml.safe_load(old) or {}
if not isinstance(data, dict): raise SystemExit('现有配置不是 YAML 对象，未修改文件。')
claude = os.environ['CODECAT_CHANNEL'] == '1'
provider = 'codecat-claude' if claude else 'codecat-codex'
model = 'claude-opus-5-5' if claude else 'gpt-6.1-sol'
selection = data.setdefault('model', {})
for stale in ['base_url', 'api_key', 'api_mode']: selection.pop(stale, None)
selection.update(default=model, provider=provider)
entry = data.setdefault('providers', {}).setdefault(provider, {})
entry.update(api_mode='anthropic_messages' if claude else 'codex_responses', transport='anthropic_messages' if claude else 'codex_responses', base_url='https://api.catgw.com' + ('' if claude else '/v1'), api_key=os.environ['CODECAT_KEY'], default_model=model)
models = entry.setdefault('models', [])
if model not in models: models.append(model)
path.parent.mkdir(parents=True, exist_ok=True)
if path.exists():
    fd, backup = tempfile.mkstemp(prefix=path.name + '.bak.', dir=path.parent)
    with os.fdopen(fd, 'w') as f: f.write(old)
fd, temp = tempfile.mkstemp(prefix=path.name + '.tmp.', dir=path.parent)
with os.fdopen(fd, 'w') as f: yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
os.replace(temp, path)
print('已保存 Codecat 提供商；运行 hermes 开始，未发起模型请求。')
PY
unset api_key

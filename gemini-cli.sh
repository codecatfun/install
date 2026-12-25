#!/usr/bin/env bash
# Configure the official Gemini CLI to use Codecat by default.
set +x
set -euo pipefail
umask 077
unset api_key
api_key="${CODECAT_SETUP_KEY:-}"
unset CODECAT_SETUP_KEY
if [ -n "${SUDO_USER:-}" ]; then echo '请以普通用户运行。' >&2; exit 1; fi
model="${CODECAT_INSTALL_MODEL:-gemini-4-neon}"
if ! (export LC_ALL=C; [[ "$model" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]); then
  echo 'CODECAT_INSTALL_MODEL 包含非法字符。' >&2; exit 1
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
node_ready() {
  local version
  version="$(node -v 2>/dev/null)" && [[ "$version" =~ ^v([0-9]+)\. ]] && [ "${BASH_REMATCH[1]}" -ge 20 ]
}
client_ready() {
  (cd "$HOME" && gemini --version </dev/null >/dev/null 2>&1)
}
root="$HOME/.local/share/codecat/gemini"
original_path="$PATH"
if [ -x "$root/node/bin/node" ]; then export PATH="$root/node/bin:$PATH"; fi
if [ -x "$root/cli/bin/gemini" ]; then export PATH="$root/cli/bin:$PATH"; fi
node_ready || { echo '需要 Node.js 20+：https://nodejs.org/' >&2; exit 1; }
client_ready || { echo '请先安装 Gemini CLI：https://geminicli.com/docs/get-started/installation/' >&2; exit 1; }
if [ -z "$api_key" ]; then
  exec 3<>/dev/tty || { echo '需要交互终端。' >&2; exit 1; }
  api_key="$(read_codecat_key)"
fi
case "$api_key" in ''|*[!A-Za-z0-9._-]*) echo 'API Key 为空或包含非法字符。' >&2; exit 1;; esac

CODECAT_INSTALL_KEY="$api_key" CODECAT_INSTALL_MODEL="$model" node --input-type=commonjs - <<'JS'
const fs = require('node:fs');
const path = require('node:path');
const { homedir } = require('node:os');
const { randomUUID } = require('node:crypto');
const directory = path.join(process.env.GEMINI_CLI_HOME || homedir(), '.gemini');
const settings = path.join(directory, 'settings.json');
const envFile = path.join(directory, '.env');

function read(file) {
  try {
    if (!fs.lstatSync(file).isFile()) throw new Error('配置路径须指向普通文件。');
    return fs.readFileSync(file, 'utf8');
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
}
function object(value) {
  if (value === undefined) return {};
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('现有 Gemini 设置格式有误，未修改文件。');
  }
  return value;
}
function write(file, before, after) {
  if (before === after) return;
  const suffix = randomUUID();
  const temp = `${file}.tmp.${suffix}`;
  try {
    if (before !== undefined) fs.writeFileSync(`${file}.bak.${suffix}`, before, { mode: 0o600, flag: 'wx' });
    fs.writeFileSync(temp, after, { mode: 0o600, flag: 'wx' });
    fs.renameSync(temp, file);
  } finally {
    fs.rmSync(temp, { force: true });
  }
}
try {
  const before = read(settings);
  const envBefore = read(envFile);
  let parsed;
  try { parsed = JSON.parse((before ?? '{}').replace(/^\uFEFF/, '')); }
  catch { throw new Error('现有 Gemini settings.json 无法解析，未修改文件。'); }
  const config = object(parsed);
  config.security = object(config.security);
  config.security.auth = object(config.security.auth);
  const auth = config.security.auth;
  if (auth.enforcedType && auth.enforcedType !== 'gemini-api-key') throw new Error('现有设置强制使用其他认证方式，未修改文件。');
  const settingsAfter = auth.selectedType === 'gemini-api-key' ? before : (() => {
    auth.selectedType = 'gemini-api-key';
    return JSON.stringify(config, null, 2) + '\n';
  })();
  const lines = (envBefore ?? '').split(/\r?\n/);
  const keep = lines.filter(line => !/^\s*(?:export\s+)?(?:GEMINI_API_KEY|GOOGLE_GEMINI_BASE_URL|GEMINI_MODEL)\s*=/.test(line));
  while (keep.at(-1) === '') keep.pop();
  keep.push(`GEMINI_API_KEY=${process.env.CODECAT_INSTALL_KEY}`, 'GOOGLE_GEMINI_BASE_URL=https://api.catgw.com', `GEMINI_MODEL=${process.env.CODECAT_INSTALL_MODEL}`);
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  write(envFile, envBefore, keep.join('\n') + '\n');
  fs.chmodSync(envFile, 0o600);
  write(settings, before, settingsAfter);
} catch (error) {
  process.stderr.write((error.code ? '保存 Gemini 配置失败，请检查目录权限。' : error.message) + '\n');
  process.exitCode = 1;
}
JS
unset api_key
if [ "$PATH" = "$original_path" ]; then
  echo '已将 Codecat 设为默认连接。运行 gemini 开始使用。'
else
  printf '已将 Codecat 设为默认连接。请运行以下命令启动：\nPATH=%q:"$PATH" gemini\n' "${PATH%:"$original_path"}"
fi

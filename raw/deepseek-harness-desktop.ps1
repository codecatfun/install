& {
$ErrorActionPreference = 'Stop'
$Directories = @(
  "$env:LOCALAPPDATA\Programs\DeepSeek Harness",
  "$env:ProgramFiles\DeepSeek Harness"
)
$Directories += Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
  Where-Object { $_.DisplayName -eq 'DeepSeek Harness' -and $_.InstallLocation } |
  Select-Object -ExpandProperty InstallLocation
$App = $null
foreach ($Directory in $Directories) {
  if (-not $Directory) { continue }
  $Candidate = Join-Path $Directory 'DeepSeek Harness.exe'
  if ((Test-Path -LiteralPath $Candidate -PathType Leaf) -and
      (Test-Path -LiteralPath (Join-Path $Directory 'resources\app.asar') -PathType Leaf)) {
    $App = $Candidate
    break
  }
}
if (-not $App) { throw '未找到 DeepSeek Harness 桌面应用，请先安装：https://www.deepseek.com/en/harness/' }
$Work = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()))
try {
$Script = Join-Path $Work.FullName 'deepseek-harness.cjs'
$Source = @'
#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const tty = require('node:tty');
const { randomUUID } = require('node:crypto');
const { createRequire } = require('node:module');
const { spawnSync } = require('node:child_process');

const windows = process.platform === 'win32';
const packageName = '@deepseek-ai/dsh';
const providerId = 'codecat';

function npm(args, capture, cwd) {
  const options = { cwd, encoding: 'utf8', stdio: capture ? 'pipe' : 'inherit' };
  // npm.cmd needs cmd.exe on Windows. Only fixed installer arguments form this command.
  const result = windows
    ? spawnSync(`npm.cmd ${args.join(' ')}`, { ...options, shell: true })
    : spawnSync('npm', args, options);
  if (result.status !== 0) throw new Error('npm 命令失败，请检查 Node.js、npm 和全局安装权限。');
  return result.stdout?.trim();
}

function readKey() {
  return new Promise((resolve, reject) => {
    // A piped installer takes stdin, so on Unix read the key from its controlling terminal.
    const separate = !process.stdin.isTTY;
    if (separate && windows) throw new Error('请先下载脚本，再从 PowerShell 运行。');
    const input = separate ? new tty.ReadStream(fs.openSync('/dev/tty', 'r')) : process.stdin;
    const priorRaw = input.isRaw;
    input.setRawMode(true);
    process.stderr.write('请输入 Codecat API Key: ');
    input.setEncoding('utf8');
    let key = '';
    const onData = (chunk) => {
      for (const ch of chunk) {
        if (ch === '\r' || ch === '\n') return finish(null, key);
        if (ch === '\x03' || ch === '\x04') return finish(new Error('已取消。'));
        if (ch === '\x7f' || ch === '\b') {
          if (key) {
            key = key.slice(0, -1);
            process.stderr.write('\b \b');
          }
        } else {
          key += ch;
          process.stderr.write('*');
        }
      }
    };
    function finish(error, value) {
      input.removeListener('data', onData);
      input.setRawMode(priorRaw);
      input.pause();
      if (separate) input.destroy();
      process.stderr.write('\n');
      if (error) reject(error);
      else resolve(value);
    }
    input.on('data', onData);
    input.resume();
  });
}

function readExisting(file) {
  try {
    if (!fs.lstatSync(file).isFile()) throw new Error('请先检查配置路径，它并非普通文件。');
    return fs.readFileSync(file, 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT') return undefined;
    throw error;
  }
}

function writePrivate(file, content) {
  const fd = fs.openSync(file, 'wx', 0o600);
  try {
    if (windows) {
      const acl = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', [
        '$ErrorActionPreference = "Stop"',
        '$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User',
        '$acl = New-Object System.Security.AccessControl.FileSecurity',
        '$acl.SetOwner($sid)',
        '$acl.SetAccessRuleProtection($true, $false)',
        '$rule = New-Object System.Security.AccessControl.FileSystemAccessRule($sid, "FullControl", "Allow")',
        '$acl.AddAccessRule($rule)',
        'Set-Acl -LiteralPath $env:CODECAT_INSTALL_FILE -AclObject $acl',
      ].join('; ')], { env: { ...process.env, CODECAT_INSTALL_FILE: file } });
      if (acl.status !== 0) throw new Error('无法限制配置文件的访问权限。');
    }
    fs.writeFileSync(fd, content, 'utf8');
  } catch (error) {
    fs.closeSync(fd);
    fs.rmSync(file, { force: true });
    throw error;
  }
  fs.closeSync(fd);
}

async function main() {
  const [profileName = 'web', source, ...extraArgs] = process.argv.slice(2);
  if (!['web', 'desktop'].includes(profileName) || (source !== undefined && source !== '--key-stdin') || extraArgs.length) throw new Error('请选择 web 或 desktop。');
  const desktop = profileName === 'desktop';
  const credential = desktop ? 'CODECAT_DESKTOP_API_KEY' : 'CODECAT_API_KEY';
  const [major, minor] = process.versions.node.split('.').map(Number);
  if (!desktop && (major < 24 || (major === 24 && minor < 9))) throw new Error('Node.js 版本不符合 Harness 网页版要求。');
  if (process.env.SUDO_USER) throw new Error('请以普通用户运行。');

  const home = os.homedir();
  const override = process.env.DSH_HOME;
  const root = path.resolve(!override?.trim() ? path.join(home, '.dsh') :
    override === '~' ? home : /^~[\\/]/.test(override) ? path.join(home, override.slice(2)) : override);
  if (fs.existsSync(path.join(root, 'settings.yaml'))) {
    throw new Error('发现旧版 settings.yaml。请先用新版 DeepSeek Harness 完成配置迁移，再运行脚本。');
  }
  const profile = path.join(root, 'profiles', profileName);
  const manifest = path.join(profile, 'package.json');
  if (desktop && !fs.existsSync(manifest)) {
    throw new Error('未找到 Harness 桌面配置。请先启动桌面应用一次，再退出并重试。');
  }

  if (desktop && !process.resourcesPath) throw new Error('请通过 Codecat 桌面版脚本运行。');
  console.log(`正在配置 DeepSeek Harness ${desktop ? '桌面版' : '网页版'}。`);
  let installed, packageFile, yaml;
  if (desktop) {
    try {
      yaml = require(path.join(process.resourcesPath, 'app.asar', 'dsh', 'node_modules', 'yaml'));
    } catch {
      throw new Error('当前桌面应用缺少配置解析器，请更新应用或使用手动添加。');
    }
  } else {
    packageFile = path.join(npm(['root', '-g'], true), packageName, 'package.json');
    if (!fs.existsSync(packageFile)) {
      throw new Error('请先安装 Harness CLI：https://www.deepseek.com/en/harness/');
    }
    const packageRequire = createRequire(packageFile);
    installed = packageRequire(packageFile);
    const [, dshMajor, dshMinor, dshPatch, prerelease] = installed.version.match(/^(\d+)\.(\d+)\.(\d+)(?:-([^+]+))?/) || [];
    const minimumRC = !prerelease || (/^rc\.\d+$/.test(prerelease) && Number(prerelease.slice(3)) >= 5);
    if (!(Number(dshMajor) > 0 || Number(dshMinor) > 2 ||
        (Number(dshMinor) === 2 && (Number(dshPatch) > 2 || (Number(dshPatch) === 2 && minimumRC))))) {
      throw new Error('请先升级 DeepSeek Harness：https://www.deepseek.com/en/harness/');
    }
    yaml = packageRequire('yaml');
  }
  let key;
  if (source === '--key-stdin' || (desktop && windows && !process.stdin.isTTY)) {
    // Keep the key out of the installer arguments and npm's environment.
    process.stdin.setEncoding('utf8');
    key = '';
    for await (const chunk of process.stdin) key += chunk;
    key = key.replace(/\r?\n$/, '');
  } else {
    key = await readKey();
  }
  if (!key || /[^A-Za-z0-9._-]/.test(key)) throw new Error('API Key 为空或包含非法字符。');

  const yamlParse = (old, fallback, type, label) => {
    const doc = yaml.parseDocument(old?.trim() ? old : fallback);
    if (doc.errors.length || !type(doc.contents)) throw new Error(`现有 ${label} 格式有误，配置未修改。`);
    return doc;
  };

  console.log('正在合并 Codecat 配置。');
  const configFile = path.join(profile, 'cordis.patch.yml');
  const credentialFile = path.join(root, '.credentials.yaml');
  const oldCredentials = readExisting(credentialFile);
  const credentials = yamlParse(oldCredentials, 'version: 1\nrefs: {}\n', yaml.isMap, '密钥文件');
  const isCredential = (pair) => yaml.isScalar(pair.key) && typeof pair.key.value === 'string' &&
    /^[A-Za-z_][A-Za-z0-9_]*$/.test(pair.key.value) &&
    yaml.isScalar(pair.value) && typeof pair.value.value === 'string' && pair.value.value.length > 0;
  if (!credentials.has('version')) {
    // Current Harness uses a versioned store. Move recognized legacy references intact.
    if (!credentials.contents.items.every(isCredential)) throw new Error('旧版密钥文件格式有误，配置未修改。');
    const legacy = credentials.contents.items.splice(0);
    credentials.set('version', 1);
    credentials.set('refs', credentials.createNode({}));
    credentials.get('refs', true).items.push(...legacy);
  }
  if (credentials.get('version') !== 1) throw new Error('无法识别 DeepSeek Harness 的密钥文件版本，配置未修改。');
  if (!credentials.has('refs')) credentials.set('refs', credentials.createNode({}));
  const refs = credentials.get('refs', true);
  if (!yaml.isMap(refs) || !refs.items.every(isCredential)) throw new Error('现有密钥条目格式有误，配置未修改。');
  refs.flow = false;
  refs.set(credential, credentials.createNode(key));

  const oldConfig = readExisting(configFile);
  const config = yamlParse(oldConfig, '[]', yaml.isSeq, '模型配置');
  config.contents.flow = false;
  const rowIds = (doc) => doc.contents.items.filter((item) => yaml.isMap(item) && item.get('id') === 'llm-pi-ai');
  const homePatch = readExisting(path.join(root, 'cordis.patch.yml'));
  if (homePatch?.trim() && rowIds(yamlParse(homePatch, '[]', yaml.isSeq, '全局配置')).length) {
    throw new Error('全局配置已覆盖模型提供商，请使用手动接入保留现有设置。');
  }
  const rows = rowIds(config);
  if (rows.length > 1 || (rows.length === 1 && rows[0].has('disabled'))) {
    throw new Error('模型配置包含特殊的模型提供商设置，请使用手动接入。');
  }
  let row = rows[0];
  if (!row) {
    row = config.createNode({ id: 'llm-pi-ai', config: { providers: {} } });
    config.contents.items.push(row);
  }
  const rowConfig = row.get('config', true);
  if (!yaml.isMap(rowConfig) || (rowConfig.has('providers') && !yaml.isMap(rowConfig.get('providers', true)))) {
    throw new Error('现有模型提供商配置格式有误，配置未修改。');
  }
  const provider = rowConfig.getIn(['providers', providerId], true);
  const baseURL = 'https://api.catgw.com/v1';
  if (provider) {
    const knownURLs = ['https://api.catgw.com', baseURL, 'https://api.codecat.fun', 'https://api.codecat.fun/v1'];
    if (!yaml.isMap(provider) || !knownURLs.includes(provider.get('baseURL'))) {
      throw new Error('已有其他服务商使用 codecat 标识，请使用手动接入。');
    }
    provider.set('baseURL', baseURL);
    provider.set('apiKeyEnv', credential);
  } else {
    if (!rowConfig.has('providers')) rowConfig.set('providers', config.createNode({}));
    const models = ['deepseek-flash', 'deepseek-v4-pro'];
    if (!desktop) models.push('deepseek-flash-economy');
    rowConfig.get('providers', true).set(providerId, config.createNode({
      displayName: 'Codecat',
      baseURL,
      api: 'openai-completions',
      apiKeyEnv: credential,
      compat: { supportsDeveloperRole: false, maxTokensField: 'max_tokens', thinkingFormat: 'deepseek' },
      models: models.map((id) => ({
        id,
        reasoningEfforts: { off: null, high: 'high', max: 'max' },
      })),
    }));
  }

  if (!desktop && !fs.existsSync(manifest)) {
    if (oldConfig !== undefined) throw new Error('现有网页配置缺少 profile 清单，请先运行 dsh web 检查配置。');
    const result = spawnSync(process.execPath, [path.resolve(path.dirname(packageFile), installed.bin.dsh), 'web', '--dump-default-config'], {
      env: { ...process.env, DSH_HOME: root }, stdio: 'ignore',
    });
    if (result.status !== 0) throw new Error('DeepSeek Harness 初始化网页配置失败。');
  }

  credentials.contents.flow = false;
  const id = randomUUID();
  const changes = [[credentialFile, oldCredentials, String(credentials)],
    [configFile, oldConfig ?? readExisting(configFile), String(config)]]
    .filter(([, old, next]) => old !== next);
  try {
    for (const [file, old, next] of changes) {
      writePrivate(`${file}.tmp.${id}`, next);
      if (old !== undefined) writePrivate(`${file}.bak.${id}`, old);
    }
    if (changes.some(([file, old]) => readExisting(file) !== old)) {
      throw new Error('运行期间配置发生了变化，请退出 DeepSeek Harness 后重试。');
    }
    const written = [];
    try {
      for (const [file, old] of changes) {
        fs.renameSync(`${file}.tmp.${id}`, file);
        written.push([file, old]);
      }
    } catch (error) {
      for (const [file, old] of written.reverse()) {
        if (old === undefined) fs.rmSync(file);
        else fs.renameSync(`${file}.bak.${id}`, file);
      }
      throw error;
    }
  } finally {
    for (const [file] of changes) fs.rmSync(`${file}.tmp.${id}`, { force: true });
  }

  console.log(desktop
    ? '已保存 Codecat 提供商。重新打开 Harness 桌面应用，在新会话中选择 Codecat 模型。'
    : '已保存 Codecat 提供商。运行 dsh web，在模型选择器里选用密钥分组支持的 Codecat 模型。');
}

main().catch((error) => {
  // Do not print raw parser errors: they can quote credential-file contents.
  console.error(error.code ? '安装或配置写入失败，请检查终端、npm 或配置目录权限。' : error.message);
  process.exitCode = 1;
});
'@
[IO.File]::WriteAllText($Script, $Source)
$OldRunAsNode = $env:ELECTRON_RUN_AS_NODE
try {
  $ApiKey = Get-Variable -Name CodecatSetupKey -ValueOnly -ErrorAction SilentlyContinue
  if ($null -eq $ApiKey) {
    $SecureKey = Read-Host '请输入 Codecat API Key' -AsSecureString
    $ApiKey = (New-Object System.Net.NetworkCredential('', $SecureKey)).Password
  }
  if ($ApiKey -notmatch '^[A-Za-z0-9._-]+\z') { throw 'API Key 为空或包含非法字符。' }
  $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
  $env:ELECTRON_RUN_AS_NODE = '1'
  $ApiKey | & $App $Script desktop --key-stdin | Out-Host
  if ($LASTEXITCODE -ne 0) { throw 'DeepSeek Harness desktop setup failed.' }
} finally {
  $ApiKey = $null
  $env:ELECTRON_RUN_AS_NODE = $OldRunAsNode
}
} finally { Remove-Item -LiteralPath $Work.FullName -Recurse -Force }
}

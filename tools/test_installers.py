"""Isolated installer tests; no package installs or model calls.

Failure modes: blank/injected key; malformed existing config; installation failure;
lost unrelated config; backup collision; leaked key/permissions; repeated config;
macOS Bash 3.2 compatibility; incorrect API root or provider protocol.
"""
import json
import os
import pathlib
import pty
import re
import select
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT
HARNESS_APP = pathlib.Path('/Applications/DeepSeek Harness.app/Contents/MacOS/DeepSeek Harness')
WORK = None
PWSH = pathlib.Path(shutil.which('pwsh') or 'pwsh')
KEY = 'sk-codecat-test-key'
GATEWAY = 'https://api.catgw.com'
# Hermes needs PyYAML. Installers run Python with -I, so it has to be installed in the
# interpreter (a local venv), not injected via PYTHONPATH.
TEST_PYTHON = os.sys.executable


def run(script, inputs, home, fail=False, cwd=None, node_version='v22.20.0', missing_client=False, piped=False, old_python=False):
    bins = home / 'bin'
    bins.mkdir(exist_ok=True)
    for name in ['node', 'npm', 'codex', 'claude', 'gemini', 'openclaw', 'hermes', 'curl', 'uv']:
        body = '#!/bin/sh\n'
        body += 'if [ -n "${CODECAT_SETUP_KEY:-}" ]; then touch "$HOME/key-leak"; exit 49; fi\n'
        if pathlib.Path(script).name == 'deepseek-harness-desktop.sh' and name in ('node', 'npm'):
            body += f'touch "$HOME/{name}-called"; exit 47\n'
        elif name == 'node':
            body += f'if [ "$1" = -v ] && [ ! -f "$HOME/node-installed" ]; then echo {node_version}; else exec "{shutil.which("node")}" "$@"; fi\n'
        elif name == 'npm':
            body += 'exit 42\n' if fail else 'exit 0\n'
        elif name in ('curl', 'uv'):
            body += 'touch "$HOME/download-attempt"; exit 45\n'
        elif name == 'openclaw':
            body += 'printf "%s\\n" "$HOME/.openclaw/openclaw.json"\n'
        else:
            body += 'exit 0\n'
        path = bins / name
        path.write_text(body)
        path.chmod(0o755)
    if fail or missing_client:
        (bins / script.split('.')[0].replace('claude-code', 'claude')).unlink(missing_ok=True)
    child, fd = pty.fork()
    if child == 0:
        env = dict(os.environ, HOME=str(home), PATH=f'{bins}:/usr/bin:/bin:/usr/sbin:/sbin', SHELL='/bin/bash')
        # Explicitly use the reviewed Python runtime, while all client commands are mocks.
        (bins / 'python3').unlink(missing_ok=True)
        (bins / 'python3').write_text('#!/bin/sh\ntouch "$HOME/python-probed"\nexit 1\n' if old_python else f'#!/bin/sh\nexec "{TEST_PYTHON}" "$@"\n')
        (bins / 'python3').chmod(0o755)
        env.pop('SUDO_USER', None)
        env.pop('CODECAT_SETUP_KEY', None)
        env.pop('DSH_HOME', None)
        env.pop('NVM_DIR', None)
        env.pop('XDG_CONFIG_HOME', None)
        if cwd:
            os.chdir(cwd)
        if piped:
            with (SCRIPTS / script).open('rb') as source:
                os.dup2(source.fileno(), 0)
            os.execve('/bin/bash', ['bash'], env)
        os.execve('/bin/bash', ['bash', str(SCRIPTS / script)], env)
    output = bytearray()
    answers = iter(inputs)
    deadline = time.time() + 15
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], .1)
        if ready:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            output.extend(data)
            if b': ' in data or '：'.encode() in data:
                try:
                    os.write(fd, next(answers).encode() + b'\n')
                except StopIteration:
                    pass
        pid, status = os.waitpid(child, os.WNOHANG)
        if pid:
            os.close(fd)
            return os.waitstatus_to_exitcode(status), output.decode(errors='replace')
    else:
        os.kill(child, 9)
    _, status = os.waitpid(child, 0)
    os.close(fd)
    return os.waitstatus_to_exitcode(status), output.decode(errors='replace')


class Installers(unittest.TestCase):
    def test_prefilled_without_terminal(self):
        cases = [('claude-code', '.claude/settings.json'), ('codex', '.codex/config.toml'),
                 ('gemini-cli', '.gemini/.env')]
        for prefix in ('', 'raw/'):
            for suffix in ('', '-desktop'):
                cases.append((prefix + 'deepseek-harness' + suffix, 'received'))
        for ext in ('sh', 'ps1'):
            for name, target in cases:
                with self.subTest(name=name, ext=ext), tempfile.TemporaryDirectory() as tmp:
                    home = pathlib.Path(tmp)
                    bins = home / 'bin'
                    bins.mkdir()
                    desktop = name.endswith('-desktop')
                    app = home / ('Programs/DeepSeek Harness/DeepSeek Harness.exe' if ext == 'ps1' else
                                  'Applications/DeepSeek Harness.app/Contents/MacOS/DeepSeek Harness')
                    app.parent.mkdir(parents=True)
                    (app.parent / 'resources').mkdir()
                    (app.parent / 'resources/app.asar').touch()
                    guard = '''#!/bin/sh
if [ -n "$CODECAT_SETUP_KEY$api_key$CodecatSetupKey" ]; then touch "$HOME/leak"; exit 49; fi
'''
                    for cli in ('gemini', 'claude', 'codex', 'npm', 'npm.cmd'):
                        (bins / cli).write_text(guard + 'exit 0\n')
                    runtime = guard + 'if [ "$1" = -v ]; then echo v24.22.1; exit; fi\n'
                    if target == 'received':
                        profile = 'desktop' if desktop else 'web'
                        runtime += f'[ "$#" = 3 ] && [ "$2" = {profile} ] && [ "$3" = --key-stdin ] || exit 50\ncat > "$HOME/received"\n'
                    else:
                        runtime += f'exec "{shutil.which("node")}" "$@"\n'
                    for exe in (app, bins / 'node', bins / 'node.exe'):
                        exe.write_text(runtime)
                    for exe in [app, *bins.iterdir()]:
                        exe.chmod(0o755)
                    env = dict(HOME=tmp, LOCALAPPDATA=tmp, ProgramFiles=tmp, PATH=f'{bins}:/usr/bin:/bin',
                               CODECAT_INSTALL_MODEL='env-model', CODECAT_TEST_SCRIPT=str(SCRIPTS / f'{name}.{ext}'))
                    if ext == 'sh':
                        env.update(CODECAT_SETUP_KEY=KEY, api_key='')
                        cmd = ['/bin/bash', env['CODECAT_TEST_SCRIPT']]
                    else:
                        cmd = [PWSH, '-NoProfile', '-NonInteractive', '-Command',
                               f"$CodecatSetupKey='{KEY}'; $CodecatSetupModel='local-model'; & $env:CODECAT_TEST_SCRIPT"]
                    result = subprocess.run(cmd, env=env, input='', capture_output=True, text=True, start_new_session=True)
                    output = result.stdout + result.stderr
                    self.assertFalse((home / 'leak').exists())
                    self.assertEqual(result.returncode, 0, output)
                    self.assertNotIn(KEY, output)
                    content = (home / target).read_text()
                    self.assertIn(KEY, content)
                    if ext == 'sh':
                        env['CODECAT_SETUP_KEY'] = KEY + '\r'
                        invalid = subprocess.run(cmd, env=env, input='', capture_output=True, text=True, start_new_session=True)
                        self.assertNotEqual(invalid.returncode, 0)
                        self.assertNotIn(KEY, invalid.stdout + invalid.stderr)
                        self.assertEqual((home / target).read_text(), content)
                    if name == 'gemini-cli':
                        self.assertIn('GEMINI_MODEL=' + ('local-model' if ext == 'ps1' else 'env-model'), content)
                        if ext == 'ps1':
                            cmd[-1] = cmd[-1].replace("$CodecatSetupModel='local-model';", '')
                            subprocess.run(cmd, env=env, check=True, capture_output=True)
                            self.assertIn('GEMINI_MODEL=env-model', (home / target).read_text())

    def test_local_tools_only(self):
        for file in SCRIPTS.iterdir():
            if file.suffix in ('.sh', '.ps1', '.cjs'):
                with self.subTest(file=file.name):
                    text = file.read_text()
                    self.assertIsNone(re.search(r'(?i)\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iex|winget|Bypass)\b|npm\s+install|npm\(\[.install|/install/', text), file.name)

    def test_piped_key_prompt_masks_paste_and_erase(self):
        for name, choices, config in [
            ('claude-code', [], '.claude/settings.json'),
            ('codex', [], '.codex/config.toml'),
            ('gemini-cli', [], '.gemini/.env'),
            ('hermes', ['1'], '.hermes/config.yaml'),
            ('openclaw', ['1'], '.openclaw/openclaw.json'),
        ]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                status, output = run(f'{name}.sh', [*choices, KEY + 'x\x7f'], home, piped=True)
                self.assertEqual(status, 0, output)
                self.assertIn('*' * (len(KEY) + 1) + '\b \b', output)
                self.assertNotIn(KEY, output)
                self.assertIn(KEY, (home / config).read_text())
                self.assertNotIn(KEY + 'x', (home / config).read_text())

    def test_missing_harness_never_requests_key(self):
        with tempfile.TemporaryDirectory() as directory:
            status, output = run('deepseek-harness.sh', [], pathlib.Path(directory), node_version='v24.22.1')
            self.assertNotEqual(status, 0)
            self.assertIn('https://www.deepseek.com', output)
            self.assertNotIn('请输入 Codecat API Key', output)

    def test_standalone_harness(self):
        for edition in ('deepseek-harness', 'deepseek-harness-desktop'):
            for ext in ('sh', 'ps1'):
                script = SCRIPTS / 'raw' / f'{edition}.{ext}'
                self.assertIn((SCRIPTS / 'deepseek-harness.cjs').read_text().strip(), script.read_text())
                self.assertNotRegex(script.read_text(), r'(?i)\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iex|Bypass)\b')
        with tempfile.TemporaryDirectory() as directory:
            status, output = run('raw/deepseek-harness.sh', [], pathlib.Path(directory), node_version='v24.22.1', piped=True)
            self.assertNotEqual(status, 0)
            self.assertIn('https://www.deepseek.com', output)

    @unittest.skipUnless(HARNESS_APP.is_file(), 'requires the installed macOS app runtime')
    def test_harness_desktop_configures_without_system_node_or_npm(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            home = pathlib.Path(directory)
            profile = home / '.dsh/profiles/desktop'
            profile.mkdir(parents=True)
            (profile / 'package.json').write_text('{}')
            config = profile / 'cordis.patch.yml'
            original = '- id: llm-pi-ai\n  config:\n    providers:\n      existing: { displayName: Existing }\n'
            config.write_text(original)
            web = profile.with_name('web') / 'cordis.patch.yml'
            web.parent.mkdir()
            web.write_text('[]\n')
            credentials = home / '.dsh/.credentials.yaml'
            credentials.write_text('version: 1\nrefs:\n  EXISTING_API_KEY: mock\n')

            status, output = run('raw/deepseek-harness-desktop.sh', [KEY + 'x\x7f'], home, piped=True)
            self.assertEqual(status, 0, output)
            self.assertIn('*' * (len(KEY) + 1) + '\b \b', output)
            self.assertNotIn(KEY, output)
            self.assertFalse((home / 'node-called').exists())
            self.assertFalse((home / 'npm-called').exists())
            self.assertEqual(web.read_text(), '[]\n')
            self.assertIn('displayName: Existing', config.read_text())
            self.assertIn('apiKeyEnv: CODECAT_DESKTOP_API_KEY', config.read_text())
            self.assertNotIn(KEY, config.read_text())
            self.assertIn(f'CODECAT_DESKTOP_API_KEY: {KEY}\n', credentials.read_text())
            self.assertIn('EXISTING_API_KEY: mock', credentials.read_text())
            self.assertEqual(next(profile.glob('cordis.patch.yml.bak.*')).read_text(), original)

            status, output = run('deepseek-harness-desktop.sh', [KEY + '-new'], home)
            self.assertEqual(status, 0, output)
            self.assertNotIn(KEY, output)
            self.assertFalse((home / 'key-leak').exists())
            self.assertIn(f'CODECAT_DESKTOP_API_KEY: {KEY}-new\n', credentials.read_text())
            self.assertIn('EXISTING_API_KEY: mock', credentials.read_text())

    def test_harness_web_needs_local_runtime(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            home = pathlib.Path(directory)
            status, output = run('deepseek-harness.sh', [], home, node_version='v22.20.0')
            self.assertNotEqual(status, 0, output)
            self.assertIn('https://nodejs.org/', output)
            self.assertNotIn('请输入 Codecat API Key', output)
            self.assertFalse((home / 'download-attempt').exists())

    def test_syntax(self):
        for name in ['codex', 'claude-code', 'openclaw', 'hermes', 'deepseek-harness', 'deepseek-harness-desktop', 'gemini-cli']:
            subprocess.run(['/bin/bash', '-n', SCRIPTS / f'{name}.sh'], check=True)
        pwsh = PWSH
        for name in ['codex', 'claude-code', 'openclaw', 'deepseek-harness', 'deepseek-harness-desktop', 'gemini-cli']:
            env = dict(os.environ, CODECAT_TEST_SCRIPT=str(SCRIPTS / f'{name}.ps1'))
            subprocess.run([pwsh, '-NoProfile', '-Command', '$tokens=$null; $errors=$null; [System.Management.Automation.Language.Parser]::ParseFile($env:CODECAT_TEST_SCRIPT,[ref]$tokens,[ref]$errors) | Out-Null; if ($errors.Count) { $errors; exit 1 }'], env=env, check=True)

    def test_configs_keep_settings_and_backup(self):
        for name, folder, filename, original in [
            ('claude-code', '.claude', 'settings.json', '{"permissions":{"allow":["Read"]},"env":{"KEEP":"yes"}}'),
            ('openclaw', '.openclaw', 'openclaw.json', '{"channels":{"keep":{}},"models":{"providers":{"keep":{"baseUrl":"keep"}}}}'),
            ('hermes', '.hermes', 'config.yaml', 'tools:\n  keep: true\nproviders:\n  keep:\n    base_url: keep\n'),
        ]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                path = home / folder / filename
                path.parent.mkdir()
                path.write_text(original)
                answers = [KEY] if name == 'claude-code' else ['2', KEY]
                status, output = run(f'{name}.sh', answers, home)
                self.assertEqual(status, 0, output)
                self.assertNotIn(KEY, output)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                backups = list(path.parent.glob(filename + '.bak.*'))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_text(), original)
                content = path.read_text()
                self.assertIn('keep', content.lower())
                if name == 'claude-code':
                    self.assertEqual(json.loads(content)['env']['ANTHROPIC_BASE_URL'], GATEWAY)
                elif name == 'openclaw':
                    self.assertEqual(json.loads(content)['models']['providers']['codecat-codex']['baseUrl'], f'{GATEWAY}/v1')
                else:
                    self.assertRegex(content, rf'(?m)^\s+base_url: {re.escape(GATEWAY)}/v1$')
                self.assertIn(KEY, content)
                self.assertNotIn('spiderai', content)
                if name != 'hermes':
                    json.loads(content)
                status, output = run(f'{name}.sh', answers, home)
                self.assertEqual(status, 0, output)
                self.assertEqual(len(list(path.parent.glob(filename + '.bak.*'))), 2)

    def test_failed_install_does_not_write_config(self):
        for name in ['openclaw', 'hermes']:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                answers = ['2', KEY] if name != 'claude-code' else [KEY]
                status, _ = run(f'{name}.sh', answers, home, fail=True)
                self.assertNotEqual(status, 0)
                self.assertFalse(any(home.glob('.*/*.tmp.*')))

    def test_first_run_writes_config_without_python_and_can_skip_cli(self):
        for name, config in [('codex', '.codex/config.toml'), ('claude-code', '.claude/settings.json')]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                status, output = run(f'{name}.sh', [KEY], home, missing_client=True, old_python=True)
                self.assertEqual(status, 0, output)
                self.assertIn(KEY, (home / config).read_text())
                self.assertIn('https://', output)
                self.assertNotIn(KEY, output)
                self.assertFalse((home / 'download-attempt').exists())
                self.assertFalse((home / 'python-probed').exists())

    def test_missing_python_stops_before_merge(self):
        for name, config, original in [
            ('claude-code', '.claude/settings.json', '{"env":{"KEEP":"yes"}}'),
        ]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                path = home / config
                path.parent.mkdir()
                path.write_text(original)
                status, output = run(f'{name}.sh', [], home, old_python=True)
                self.assertNotEqual(status, 0, output)
                self.assertNotIn('请输入 Codecat API Key', output)
                self.assertEqual(path.read_text(), original)
                self.assertFalse((home / 'download-attempt').exists())
                self.assertIn('python.org', output)

    def test_codex_backs_up_and_replaces_without_python(self):
        pwsh = PWSH
        command = '''
function Read-Host([string]$Prompt,[switch]$AsSecureString) {
  if ($AsSecureString) { return ConvertTo-SecureString $env:CODECAT_TEST_KEY -AsPlainText -Force }
  throw "Unexpected prompt: $Prompt"
}
& $env:CODECAT_TEST_SCRIPT
'''
        for shell in ('sh', 'ps1'):
            with self.subTest(shell=shell), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                bins = home / 'bin'
                bins.mkdir()
                for exe, body in [('python3', 'touch "$HOME/python-probed"; exit 1'), ('codex', 'echo verified')]:
                    (bins / exe).write_text(f'#!/bin/sh\n{body}\n')
                    (bins / exe).chmod(0o755)
                config = home / '.codex/config.toml'
                config.parent.mkdir()
                original = b'\xef\xbb\xbf' + '[mcp_servers.keep]\r\ncommand="保留"\r\n['.encode()
                config.write_bytes(original)
                env = dict(os.environ, HOME=str(home), PATH=f'{bins}:/usr/bin:/bin',
                           CODECAT_TEST_KEY=KEY, CODECAT_TEST_SCRIPT=str(SCRIPTS / 'codex.ps1'))
                def invoke():
                    if shell == 'sh':
                        return run('codex.sh', [KEY], home, old_python=True, piped=True)
                    result = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', command],
                                            env=env, capture_output=True, text=True, timeout=20)
                    return result.returncode, result.stdout + result.stderr

                status, output = invoke()
                self.assertEqual(status, 0, output)
                self.assertNotIn(KEY, output)
                self.assertFalse((home / 'python-probed').exists())
                backup, = config.parent.glob('config.toml.bak.*')
                self.assertIn(str(backup), output)
                self.assertEqual(backup.read_bytes(), original)
                self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
                self.assertEqual(config.stat().st_mode & 0o777, 0o600)
                data = tomllib.loads(config.read_text())
                self.assertNotIn('mcp_servers', data)
                self.assertEqual(data['model_providers']['codecat']['experimental_bearer_token'], KEY)
                self.assertEqual(invoke()[0], 0)
                self.assertEqual(backup.read_bytes(), original)
                self.assertEqual(len(list(config.parent.glob('config.toml.bak.*'))), 2)
                config.write_bytes(original)
                config.chmod(0)
                try:
                    if os.geteuid() != 0:
                        self.assertNotEqual(invoke()[0], 0)
                finally:
                    config.chmod(0o600)
                self.assertEqual(config.read_bytes(), original)
                self.assertEqual(len(list(config.parent.glob('config.toml.bak.*'))), 2)

    def test_openclaw_missing_shows_guide(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            home = pathlib.Path(directory)
            status, output = run('openclaw.sh', ['2', KEY], home, missing_client=True)
            self.assertNotEqual(status, 0)
            self.assertIn('https://docs.openclaw.ai/', output)
            self.assertFalse((home / '.openclaw/openclaw.json').exists())

    def test_gemini_default_connection(self):
        pwsh = PWSH
        for platform in ('sh', 'ps1'):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                gemini_home = home / '.gemini'
                gemini_home.mkdir()
                config = gemini_home / 'settings.json'
                envfile = gemini_home / '.env'
                previous = '{"security":{"auth":{"selectedType":"oauth-personal"}},"general":{"vimMode":true}}'
                config.write_text(previous)
                envfile.write_text('KEEP=unchanged\nGEMINI_API_KEY=sk-old-key\n')

                def invoke():
                    if platform == 'sh':
                        return run('gemini-cli.sh', [KEY], home)
                    bins = home / 'bin'
                    bins.mkdir(exist_ok=True)
                    (bins / 'gemini').write_text('#!/bin/sh\nexit 0\n')
                    (bins / 'gemini').chmod(0o755)
                    env = dict(os.environ, HOME=str(home), PATH=f'{bins}:/usr/bin:/bin', CODECAT_TEST_KEY=KEY,
                               CODECAT_TEST_SCRIPT=str(SCRIPTS / 'gemini-cli.ps1'))
                    result = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command',
                        'function Read-Host([string]$Prompt,[switch]$AsSecureString) { ConvertTo-SecureString $env:CODECAT_TEST_KEY -AsPlainText -Force }; & $env:CODECAT_TEST_SCRIPT'],
                        env=env, capture_output=True, text=True)
                    return result.returncode, result.stdout + result.stderr

                status, output = invoke()
                self.assertEqual(status, 0, output)
                self.assertNotIn(KEY, output)
                self.assertEqual(json.loads(config.read_text())['security']['auth']['selectedType'], 'gemini-api-key')
                self.assertTrue(json.loads(config.read_text())['general']['vimMode'])
                self.assertEqual(next(gemini_home.glob('settings.json.bak.*')).read_text(), previous)
                self.assertIn('KEEP=unchanged', envfile.read_text())
                self.assertIn(f'GEMINI_API_KEY={KEY}', envfile.read_text())
                self.assertIn(f'GOOGLE_GEMINI_BASE_URL={GATEWAY}', envfile.read_text().splitlines())
                self.assertEqual(envfile.stat().st_mode & 0o777, 0o600)
                self.assertEqual(len(list(gemini_home.glob('.env.bak.*'))), 1)
                self.assertEqual(invoke()[0], 0)
                self.assertEqual(len(list(gemini_home.glob('.env.bak.*'))), 1)
                self.assertFalse((gemini_home / 'codecat').exists())

    def test_malformed_config_is_preserved(self):
        for name, folder, filename in [('claude-code', '.claude', 'settings.json'), ('openclaw', '.openclaw', 'openclaw.json'), ('hermes', '.hermes', 'config.yaml')]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                path = home / folder / filename
                path.parent.mkdir()
                path.write_text('[')
                answers = [KEY] if name in ('codex', 'claude-code') else ['1', KEY]
                status, _ = run(f'{name}.sh', answers, home)
                self.assertNotEqual(status, 0)
                self.assertEqual(path.read_text(), '[')

    def test_empty_key_fails_without_config(self):
        for name in ['codex', 'claude-code', 'openclaw', 'hermes']:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                status, _ = run(f'{name}.sh', [''] if name in ('codex', 'claude-code') else ['1', ''], home)
                self.assertNotEqual(status, 0)
                self.assertFalse(any(p.name in ['config.toml', 'settings.json', 'openclaw.json', 'config.yaml'] for p in home.rglob('*')))

    def test_python_ignores_modules_in_current_directory(self):
        # curl|bash is often run inside an untrusted checkout; a planted stdlib name must not load.
        for name in ['codex', 'claude-code', 'openclaw', 'hermes']:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                repo = home / 'untrusted-repo'
                repo.mkdir()
                marker = home / 'hijacked'
                for module in ['tempfile', 'json', 'os', 'pathlib', 'shutil']:
                    (repo / f'{module}.py').write_text(f'open({str(marker)!r}, "w").write(__import__("sys").argv[0])\n')
                inputs = [KEY] if name in ('codex', 'claude-code') else ['1', KEY]
                status, output = run(f'{name}.sh', inputs, home, cwd=repo)
                self.assertEqual(status, 0, output)
                self.assertFalse(marker.exists(), 'installer imported a module from the current directory')

    def test_powershell_runtime(self):
        pwsh = PWSH
        self.assertTrue(pwsh.exists(), 'Download the official PowerShell runtime first')
        for name, folder, filename, original in [
            ('claude-code', '.claude', 'settings.json', '{"env":{"KEEP":"yes"},"permissions":{"allow":["Read"]}}'),
            ('openclaw', '.openclaw', 'openclaw.json', '{"models":{"providers":{"keep":{"baseUrl":"keep"}}},"agents":{"defaults":{"model":{"fallbacks":["keep/model"]}}}}'),
        ]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=WORK) as directory:
                home = pathlib.Path(directory)
                path = home / folder / filename
                path.parent.mkdir()
                path.write_text(original)
                inputs = ['2', KEY] if name == 'openclaw' else [KEY]
                command = '''
$ErrorActionPreference = 'Stop'
$global:codecatTestAnswers = @(ConvertFrom-Json $env:CODECAT_TEST_INPUT)
$global:codecatTestIndex = 0
function Read-Host([string]$Prompt, [switch]$AsSecureString) {
  $answer = $global:codecatTestAnswers[$global:codecatTestIndex++]
  if ($AsSecureString) { return ConvertTo-SecureString $answer -AsPlainText -Force }
  return $answer
}
& $env:CODECAT_TEST_SCRIPT
'''
                # Claude checks the CLI before writing; provide a harmless local executable.
                bins = home / 'bin'
                bins.mkdir()
                (bins / 'claude').write_text('#!/bin/sh\nexit 0\n')
                (bins / 'claude').chmod(0o755)
                (bins / 'openclaw').write_text('#!/bin/sh\nprintf "%s\\n" "$HOME/.openclaw/openclaw.json"\n')
                (bins / 'openclaw').chmod(0o755)
                (bins / 'python3').write_text(f'#!/bin/sh\nexec "{TEST_PYTHON}" "$@"\n'); (bins / 'python3').chmod(0o755)
                env = dict(os.environ, HOME=str(home), PATH=f'{bins}:/usr/bin:/bin', CODECAT_TEST_INPUT=json.dumps(inputs), CODECAT_TEST_SCRIPT=str(SCRIPTS / f'{name}.ps1'))
                result = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', command], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn(KEY, result.stdout + result.stderr)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(len(list(path.parent.glob(filename + '.bak.*'))), 1)
                content = path.read_text()
                self.assertIn('keep', content.lower())
                data = json.loads(content)
                if name == 'openclaw':
                    entry = data['models']['providers']['codecat-codex']
                    self.assertEqual(entry['baseUrl'], f'{GATEWAY}/v1')
                    self.assertEqual(entry['api'], 'openai-responses')
                    self.assertEqual(entry['apiKey'], KEY)
                    self.assertEqual(data['agents']['defaults']['model']['fallbacks'], ['keep/model'])
                    repeated = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', command], env=env, capture_output=True, text=True)
                    self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
                    self.assertEqual(len(json.loads(path.read_text())['models']['providers']['codecat-codex']['models']), 1)
                else:
                    self.assertEqual(data['env']['ANTHROPIC_BASE_URL'], GATEWAY)
                # Invalid existing config must fail without replacing it.
                path.write_text('[')
                failed = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', command], env=env, capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(path.read_text(), '[')
                self.assertNotIn(KEY, failed.stdout + failed.stderr)
                (bins / 'claude').unlink()
                (bins / 'openclaw').unlink()
                if name != 'openclaw':
                    continue
                (bins / 'node').write_text('#!/bin/sh\necho v24.22.1\n')
                (bins / 'npm').write_text('#!/bin/sh\nexit 42\n')
                (bins / 'node').chmod(0o755)
                (bins / 'npm').chmod(0o755)
                failed = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', command], env=env, capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn('https://docs.openclaw.ai/install', failed.stdout + failed.stderr)
                self.assertEqual(path.read_text(), '[')


if __name__ == '__main__':
    unittest.main()

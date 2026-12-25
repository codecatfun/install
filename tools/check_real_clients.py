"""Use installed clients with isolated configs and a loopback API, without paid calls."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from test_installers import run, KEY, WORK, GATEWAY

MARKER = 'CODECAT_MOCK_OK'


class API(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'data': []}).encode())

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.server.paths.append(self.path)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        if '/responses' in self.path:
            assert self.headers.get('Authorization') == 'Bearer ' + KEY
            item = {'id': 'msg_mock', 'type': 'message', 'role': 'assistant', 'status': 'completed', 'content': [{'type': 'output_text', 'text': MARKER, 'annotations': []}]}
            response = {'id': 'resp_mock', 'object': 'response', 'created_at': 1, 'status': 'completed', 'model': 'gpt-6.1-sol', 'output': [item], 'usage': {'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2}}
            events = [{'type': 'response.created', 'response': {**response, 'status': 'in_progress', 'output': []}},
                      {'type': 'response.output_item.added', 'output_index': 0, 'item': {**item, 'status': 'in_progress', 'content': []}},
                      {'type': 'response.output_text.delta', 'item_id': item['id'], 'output_index': 0, 'content_index': 0, 'delta': MARKER},
                      {'type': 'response.output_item.done', 'output_index': 0, 'item': item},
                      {'type': 'response.completed', 'response': response}]
        elif '/messages' in self.path:
            assert self.headers.get('x-api-key') == KEY or self.headers.get('Authorization') == 'Bearer ' + KEY
            events = [
                {'type': 'message_start', 'message': {'id': 'msg_mock', 'type': 'message', 'role': 'assistant', 'model': 'claude-opus-5-5', 'content': [], 'stop_reason': None, 'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}},
                {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
                {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': MARKER}},
                {'type': 'content_block_stop', 'index': 0},
                {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None}, 'usage': {'output_tokens': 1}},
                {'type': 'message_stop'},
            ]
        else:
            events = []
        for event in events:
            self.wfile.write(('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n').encode())
        self.wfile.flush()


api = ThreadingHTTPServer(('127.0.0.1', 0), API)
api.daemon_threads = True
api.paths = []
threading.Thread(target=api.serve_forever, daemon=True).start()
try:
    for name in ['codex', 'claude-code', 'openclaw', 'hermes']:
        binary = shutil.which('claude' if name == 'claude-code' else name)
        if not binary:
            raise RuntimeError('Installed client unavailable: ' + name)
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            home = Path(directory)
            answers = [KEY] if name in ('codex', 'claude-code') else ['2', KEY]
            status, output = run(name + '.sh', answers, home)
            assert status == 0, output
            env = {'PATH': os.environ['PATH'], 'HOME': str(home), 'TERM': 'dumb', 'CODEX_HOME': str(home / '.codex'),
                   'CLAUDE_CONFIG_DIR': str(home / '.claude'), 'OPENCLAW_STATE_DIR': str(home / '.openclaw'),
                   'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1', 'DISABLE_AUTOUPDATER': '1', 'NO_COLOR': '1'}
            base = f'http://127.0.0.1:{api.server_port}'
            if name == 'codex':
                path = home / '.codex/config.toml'
                path.write_text(path.read_text().replace(GATEWAY, base))
                config = tomllib.loads(path.read_text())
                if config['model_providers'][config['model_provider']]['base_url'] != base + '/v1':
                    raise RuntimeError('Codex endpoint must be loopback')
                args = [binary, 'exec', '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only', 'Reply with ' + MARKER]
            elif name == 'claude-code':
                path = home / '.claude/settings.json'
                path.write_text(path.read_text().replace(GATEWAY, base))
                if json.loads(path.read_text())['env']['ANTHROPIC_BASE_URL'] != base:
                    raise RuntimeError('Claude endpoint must be loopback')
                args = [binary, '-p', '--no-session-persistence', '--tools', '']
            elif name == 'openclaw':
                args = [binary, 'config', 'validate']
            else:
                python = Path.home() / '.hermes/hermes-agent/venv/bin/python'
                args = [str(python), '-c', 'import yaml; from pathlib import Path; from hermes_cli.providers import resolve_user_provider; d=yaml.safe_load((Path.home()/".hermes/config.yaml").read_text()); p=resolve_user_provider(d["model"]["provider"],d["providers"]); assert p.transport=="codex_responses"; assert p.base_url=="https://api.catgw.com/v1"; print("provider configuration accepted")']
            result = subprocess.run(args, env=env, cwd=home, input='Reply with ' + MARKER if name == 'claude-code' else None, capture_output=True, text=True, timeout=35)
            if result.returncode != 0 or (name in ('codex', 'claude-code') and MARKER not in result.stdout):
                raise RuntimeError(name + ': ' + (result.stdout + result.stderr).replace(KEY, '[redacted]'))
            print('PASS real client', name, 'config/schema' if name in ('openclaw', 'hermes') else 'loopback API response', flush=True)
    print('Loopback paths:', api.paths)
finally:
    api.shutdown()
    api.server_close()

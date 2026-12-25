"""Run both published image CLIs against a local API; never use a real key."""
import base64
from email.parser import BytesParser
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.environ.get('CODECAT_TEST_SKILL', ROOT / 'skill/image-gen'))
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=')
KEY = 'test-image-secret'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.requests.append((self.path, self.headers, body))
        scenario = self.server.scenario
        self.send_response(401 if scenario == 'http-error' else 200)
        self.send_header('Content-Type', 'application/json' if scenario in ('json', 'http-error') else 'text/event-stream')
        self.end_headers()
        if scenario == 'disconnect':
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        if scenario == 'stall':
            self.wfile.flush()
            time.sleep(3)
            return
        if scenario == 'heartbeat':
            try:
                for _ in range(12):
                    self.wfile.write(b': heartbeat\n\n')
                    self.wfile.flush()
                    time.sleep(.25)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if scenario == 'http-error':
            self.wfile.write(json.dumps({'error': 'invalid key ' + KEY}).encode())
        elif scenario == 'json':
            self.wfile.write(json.dumps({'data': [{'b64_json': base64.b64encode(PNG).decode()}]}).encode())
        elif scenario == 'stream-error':
            self.wfile.write(b'data: {"type":"error","error":{"message":"bad model"}}\n\n')
        elif scenario == 'response-result':
            self.wfile.write(('data: ' + json.dumps({'type': 'response.image_generation_call.completed', 'result': base64.b64encode(PNG).decode()}) + '\n\n').encode())
        else:
            prefix = 'image_edit' if scenario == 'edit-stream' else 'image_generation'
            events = [{'type': prefix + '.partial_image', 'b64_json': 'cGFydGlhbA=='}]
            events += [{'type': prefix + '.completed', 'b64_json': base64.b64encode(PNG + bytes([i])).decode()} for i in range(2 if scenario == 'multi' else 1)]
            data = ''.join('data: ' + json.dumps(event) + '\r\n\r\n' for event in events) + 'data: [DONE]\r\n\r\n'
            for i in range(0, len(data), 13):
                self.wfile.write(data[i:i + 13].encode())
                self.wfile.flush()


class ImageSkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.api.daemon_threads = True
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.api.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.cwd = Path(self.work.name)
        self.env = {k: v for k, v in os.environ.items() if k not in ('IMAGE_GEN_API_KEY', 'OPENAI_API_KEY', 'IMAGE_GEN_ENV_FILE', 'IMAGE_GEN_MODEL', 'XDG_CONFIG_HOME')}
        self.env.update(HOME=str(self.cwd), USERPROFILE=str(self.cwd), APPDATA=str(self.cwd), IMAGE_GEN_API_KEY=KEY)
        self.api.requests = []
        self.api.scenario = 'sse'

    def run_cli(self, runtime, *args, key=True, base=None, extra_env=None):
        script = SKILL / ('scripts/node/image-gen.js' if runtime == 'node' else 'scripts/python/image_gen.py')
        env = {**self.env, **(extra_env or {})}
        if not key:
            env.pop('IMAGE_GEN_API_KEY', None)
        return subprocess.run([runtime, str(script), '--base-url', base or self.base + '/v1', '--out', str(self.cwd / 'result.png'), *args], cwd=self.cwd, env=env, capture_output=True, text=True, timeout=6)

    def test_streamed_text_and_json_edit(self):
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                result = self.run_cli(runtime, '--prompt', 'a cat')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.cwd / 'result.png').read_bytes(), PNG + b'\0')
                path, headers, body = self.api.requests[-1]
                self.assertEqual(path, '/v1/images/generations')
                self.assertEqual(headers['Authorization'], 'Bearer ' + KEY)
                fields = json.loads(body)
                self.assertTrue(fields['stream'])
                self.assertEqual(fields['model'], 'gpt-image-2.6-sunburst')
                self.assertEqual(fields['quality'], 'auto')
                self.assertNotIn('background', fields)
                self.assertNotIn('output_format', fields)
                self.api.scenario = 'json'
                ref = self.cwd / 'input.png'
                ref.write_bytes(PNG)
                result = self.run_cli(runtime, '--mode', 'image-prompt', '--prompt', 'edit', '--image', str(ref), '--image', str(ref), '--model', 'grok-imagine-image')
                self.assertEqual(result.returncode, 0, result.stderr)
                path, headers, body = self.api.requests[-1]
                self.assertEqual(path, '/v1/images/edits')
                self.assertIn('multipart/form-data;', headers['Content-Type'])
                self.assertEqual(body.count(PNG), 2)
                self.assertNotIn(b'name="quality"', body)
                self.assertNotIn(b'name="background"', body)
                self.assertNotIn(b'name="output_format"', body)
                self.assertEqual((self.cwd / 'result.png').read_bytes(), PNG)
                self.api.scenario = 'sse'

    def test_transparent_seedream(self):
        ref = self.cwd / 'input.png'
        ref.write_bytes(PNG)
        for runtime in ('node', 'python3'):
            for mode, model in (('text', ''), ('image-prompt', 'seedream-5-5'), ('image', 'doubao-seedream-5-5-261028')):
                with self.subTest(runtime=runtime, mode=mode):
                    args = ['--mode', mode, '--transparent']
                    if model:
                        args.extend(['--model', model])
                    if mode != 'image':
                        args.extend(['--prompt', 'cat'])
                    if mode != 'text':
                        args.extend(['--image', str(ref)])
                    result = self.run_cli(runtime, *args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    path, headers, body = self.api.requests[-1]
                    self.assertEqual(headers['Accept'], 'text/event-stream')
                    if mode == 'text':
                        self.assertEqual(path, '/v1/images/generations')
                        fields = json.loads(body)
                        self.assertIs(fields['stream'], True)
                    else:
                        self.assertEqual(path, '/v1/images/edits')
                        mime = BytesParser().parsebytes(f"Content-Type: {headers['Content-Type']}\r\n\r\n".encode() + body)
                        fields = {p.get_param('name', header='content-disposition'): p.get_payload(decode=True)
                                  for p in mime.get_payload()}
                        self.assertEqual(fields.pop('image'), PNG)
                        fields = {k: v.decode() for k, v in fields.items()}
                        self.assertEqual(fields['stream'], 'true')
                    self.assertTrue(fields['prompt'])
                    self.assertEqual(fields['background'], 'transparent')
                    self.assertEqual(fields['output_format'], 'png')
                    self.assertEqual(fields['response_format'], 'b64_json')
                    self.assertEqual(fields['model'], model or 'seedream-5-5')
                    self.assertNotIn('quality', fields)

    def test_transparency_is_opt_in_and_seedream_only(self):
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                result = self.run_cli(runtime, '--prompt', 'cat', extra_env={'IMAGE_GEN_MODEL': 'seedream-5-5'})
                self.assertEqual(result.returncode, 0, result.stderr)
                fields = json.loads(self.api.requests[-1][2])
                self.assertEqual(fields['model'], 'seedream-5-5')
                self.assertNotIn('background', fields)
                self.assertNotIn('output_format', fields)
                self.api.requests = []
                result = self.run_cli(runtime, '--prompt', 'cat', '--transparent', '--model', 'gpt-image-2.6-sunburst')
                self.assertEqual(self.api.requests, [])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(result.stderr)['code'], 'invalid_argument')

    def test_all_streamed_images_are_saved(self):
        self.api.scenario = 'multi'
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'two cats', '--n', '2')
            self.assertEqual(result.returncode, 0, result.stderr)
            paths = json.loads(result.stdout)['paths']
            self.assertEqual(len(paths), 2)
            self.assertEqual([Path(p).read_bytes() for p in paths], [PNG + b'\0', PNG + b'\1'])

    def test_http_and_stream_errors_do_not_retry_or_leak_key(self):
        for runtime in ('node', 'python3'):
            for scenario in ('http-error', 'stream-error'):
                with self.subTest(runtime=runtime, scenario=scenario):
                    self.api.scenario = scenario
                    self.api.requests = []
                    result = self.run_cli(runtime, '--prompt', 'cat', '--fallback-base-url', self.base)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(len(self.api.requests), 1)
                    self.assertNotIn(KEY, result.stderr)
                    self.assertEqual(json.loads(result.stderr)['code'], 'api_http_error' if scenario == 'http-error' else 'api_stream_error')

    def test_response_body_timeout(self):
        self.api.scenario = 'stall'
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                started = time.monotonic()
                result = self.run_cli(runtime, '--prompt', 'cat', '--timeout', '1')
                self.assertNotEqual(result.returncode, 0)
                self.assertLess(time.monotonic() - started, 2.5)

    def test_heartbeat_does_not_extend_timeout(self):
        self.api.scenario = 'heartbeat'
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                started = time.monotonic()
                result = self.run_cli(runtime, '--prompt', 'cat', '--timeout', '1')
                self.assertLess(time.monotonic() - started, 2)
                self.assertEqual(json.loads(result.stderr)['code'], 'request_timeout')

    def test_responses_image_result(self):
        self.api.scenario = 'response-result'
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                result = self.run_cli(runtime, '--prompt', 'cat')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.cwd / 'result.png').read_bytes(), PNG)

    def test_edit_stream_skips_previews(self):
        self.api.scenario = 'edit-stream'
        ref = self.cwd / 'input.png'
        ref.write_bytes(PNG)
        for runtime in ('node', 'python3'):
            with self.subTest(runtime=runtime):
                result = self.run_cli(runtime, '--mode', 'image', '--image', str(ref))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.cwd / 'result.png').read_bytes(), PNG + b'\0')

    def test_no_implicit_fallback(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'cat', '--timeout', '1', base=f'http://127.0.0.1:{port}')
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('fallback', result.stderr)
            self.assertNotIn('备用', result.stderr)

    def test_dotenv_priority_and_missing_key(self):
        (self.cwd / '.config/codecat').mkdir(parents=True)
        (self.cwd / '.config/codecat/.env').write_text('IMAGE_GEN_API_KEY=user-key\n')
        (self.cwd / '.env').write_text('IMAGE_GEN_API_KEY=project-key\n')
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'cat', key=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.api.requests[-1][1]['Authorization'], 'Bearer project-key')
        # A real OpenAI key in a project .env must never be sent to the gateway.
        (self.cwd / '.env').write_text('OPENAI_API_KEY=sk-proj-real-openai\n')
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'cat', key=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.api.requests[-1][1]['Authorization'], 'Bearer user-key')
        (self.cwd / '.config/codecat/.env').unlink()
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'cat', key=False,
                                  extra_env={'OPENAI_API_KEY': 'sk-proj-real-openai'})
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stderr)['code'], 'missing_api_key')
            self.assertFalse(any('sk-proj-real-openai' in r[1].get('Authorization', '') for r in self.api.requests))
        (self.cwd / '.env').unlink()
        for runtime in ('node', 'python3'):
            result = self.run_cli(runtime, '--prompt', 'cat', key=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stderr)['code'], 'missing_api_key')


if __name__ == '__main__':
    unittest.main(verbosity=2)

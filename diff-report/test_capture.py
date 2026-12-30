"""capture 그물(이슈 #731) — run 은 늘, shot 은 Playwright 모듈이 있을 때만 돈다."""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).parent
CAPTURE = HERE / 'capture'
PW = os.environ.get('PLAYWRIGHT_MODULE') or os.path.expanduser(
    '~/git/EdgeSquare/tests/e2e/node_modules/playwright')


def _cap(*args, env=None):
    return subprocess.run([sys.executable, str(CAPTURE), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})


def _read(p):
    return json.loads(p.read_text(encoding='utf-8'))


def test_run_records_command_exit_and_output(tmp_path):
    out = tmp_path / 'o.json'
    r = _cap('run', '--out', str(out), '--cwd', str(tmp_path), '--', 'echo hi; echo err >&2; exit 3')
    assert r.returncode == 0, r.stderr          # 실패한 명령도 기록은 성공이다
    d = _read(out)
    assert d['cmd'] == 'echo hi; echo err >&2; exit 3' and d['exit'] == 3
    assert d['output'] == 'hi\nerr\n' and d['cwd'] == str(tmp_path) and d['head'] is None
    assert d['truncated'] is False and d['at']
    assert f'exit=3 → {out}' in r.stdout


def test_run_joins_several_words_with_quoting(tmp_path):
    out = tmp_path / 'o.json'
    _cap('run', '--out', str(out), '--', 'printf', '%s|', 'a b', 'c')
    d = _read(out)
    assert d['output'] == 'a b|c|' and d['cmd'] == "printf '%s|' 'a b' c"


def test_run_truncates_at_64kb(tmp_path):
    out = tmp_path / 'o.json'
    _cap('run', '--out', str(out), '--', 'head -c 70000 /dev/zero | tr "\\0" x')
    d = _read(out)
    assert d['truncated'] is True and d['output'].startswith('x' * 100)
    assert '64KB 에서 잘랐다' in d['output'] and len(d['output'].encode()) < 64 * 1024 + 200


def test_run_head_in_a_git_repo(tmp_path):
    repo = tmp_path / 'r'
    repo.mkdir()
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    for args in (['init', '-q'], ['commit', '-q', '--allow-empty', '-m', 'c']):
        subprocess.run(['git', '-C', str(repo), *args], check=True, env=env)
    head = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True).stdout.strip()
    out = tmp_path / 'o.json'
    _cap('run', '--out', str(out), '--cwd', str(repo), '--', 'true')
    assert _read(out)['head'] == head


def test_run_without_command_is_a_usage_error(tmp_path):
    assert _cap('run', '--out', str(tmp_path / 'o.json')).returncode == 2


def test_shot_without_playwright_exits_2(tmp_path):
    r = _cap('shot', '--url', 'http://127.0.0.1:9/', '--out', str(tmp_path / 's.png'),
             env={'PLAYWRIGHT_MODULE': str(tmp_path / 'none')})
    assert r.returncode == 2 and 'PLAYWRIGHT_MODULE' in r.stderr


@pytest.fixture()
def page_url(tmp_path):
    (tmp_path / 'index.html').write_text(
        '<html><body style="margin:0"><div id="box" style="width:200px;height:50px;'
        'background:#36c">b</div><div style="height:2000px"></div></body></html>', encoding='utf-8')

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(tmp_path), **k)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}/index.html'
    srv.shutdown()


@pytest.mark.skipif(not os.path.isdir(PW), reason='Playwright 모듈 없음')
def test_shot_viewport_full_page_and_element(tmp_path, page_url):
    from PIL import Image
    full, box = tmp_path / 'full.png', tmp_path / 'box.png'
    r = _cap('shot', '--url', page_url, '--out', str(full), '--width', '390', '--full-page')
    assert r.returncode == 0, r.stderr
    r = _cap('shot', '--url', page_url, '--out', str(box), '--selector', '#box', '--wait-for', '#box')
    assert r.returncode == 0, r.stderr
    assert Image.open(full).size == (390, 2050) and Image.open(box).size == (200, 50)


@pytest.mark.skipif(not os.path.isdir(PW), reason='Playwright 모듈 없음')
def test_shot_fallback_viewport_when_selector_is_missing(tmp_path, page_url):
    """--fallback-viewport(이슈 #1181) — 없는 선택자는 뷰포트로 대신 찍고 3, 있는 선택자는 그 자리와 0.
    빼면 종전대로 실패(0 도 3 도 아니다)."""
    from PIL import Image
    miss, hit, bare = tmp_path / 'miss.png', tmp_path / 'hit.png', tmp_path / 'bare.png'
    r = _cap('shot', '--url', page_url, '--out', str(miss), '--width', '400', '--height', '300',
             '--selector', '#nope', '--selector-timeout', '800', '--fallback-viewport')
    assert r.returncode == 3, r.stderr
    assert '선택자가 안 보여' in r.stderr and Image.open(miss).size == (400, 300)
    r = _cap('shot', '--url', page_url, '--out', str(hit), '--selector', '#box',
             '--selector-timeout', '800', '--fallback-viewport')
    assert r.returncode == 0, r.stderr
    assert Image.open(hit).size == (200, 50)
    r = _cap('shot', '--url', page_url, '--out', str(bare), '--selector', '#nope',
             '--selector-timeout', '800')
    assert r.returncode not in (0, 3) and not bare.exists()


def _tracked_repo(tmp_path):
    repo = tmp_path / 'src'
    repo.mkdir()
    (repo / 'a.md').write_text('문구\n')
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    for args in (['init', '-q', '-b', 'main'], ['add', '.'], ['commit', '-qm', 'c0']):
        subprocess.run(['git', '-C', str(repo), *args], check=True, env=env, capture_output=True)
    return repo


@pytest.mark.parametrize('side, warned', [('after', True), ('before', True), ('check/1', False)])
def test_run_warns_when_session_evidence_reads_repo_source(tmp_path, side, warned):
    """세션 증거 자리(before/·after/)에서만 경고하고, 종료 코드와 기록은 그대로다(#1063)."""
    repo = _tracked_repo(tmp_path)
    out = tmp_path / 'proof' / side / 'x.json'
    r = _cap('run', '--out', str(out), '--cwd', str(repo), '--', 'cat a.md')
    assert r.returncode == 0 and _read(out)['output'] == '문구\n'
    assert ('WARNING' in r.stderr and '거절 5' in r.stderr) is warned


def test_run_does_not_warn_on_behaviour_evidence(tmp_path):
    repo = _tracked_repo(tmp_path)
    out = tmp_path / 'proof' / 'after' / 'x.json'
    r = _cap('run', '--out', str(out), '--cwd', str(repo), '--', 'echo ok')
    assert r.returncode == 0 and 'WARNING' not in r.stderr


# ── 직접 주소의 문(이슈 #20757) ──────────────────────────────────────────────

def _capture_module():
    loader = importlib.machinery.SourceFileLoader('capture_cli', str(CAPTURE))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('capture_cli', loader))
    loader.exec_module(mod)
    return mod


def test_shot_cookie_only_for_the_console_origin(tmp_path, monkeypatch):
    import config
    cap = _capture_module()
    token = tmp_path / 'token'
    token.write_text('door-capture-token\n')
    monkeypatch.setattr(config, 'TOKEN_PATH', str(token))
    monkeypatch.setattr(config, 'OPS_SVC_BASE', 'https://console.test:8097')
    monkeypatch.setattr(config, 'own_console', lambda url: True)
    got = cap.door_cookie('https://console.test:8097/issues?q=1')
    assert got['url'] == 'https://console.test:8097/' and got['value'].startswith('wds_') and got['secure']
    assert got['name'] == f'wd_dev_{config.CONSOLE_PORT}'
    for other in ('https://console.test:8100/', 'http://console.test:8097/', 'https://elsewhere.test:8097/', 'file:///tmp/x.html'):
        assert cap.door_cookie(other) is None, other
    monkeypatch.setattr(config, 'own_console', lambda url: False)          # env 로 남의 서버를 가리킨다
    assert cap.door_cookie('https://console.test:8097/') is None
    monkeypatch.setattr(config, 'own_console', lambda url: True)
    token.unlink()
    assert cap.door_cookie('https://console.test:8097/') is None


def test_shot_hands_the_cookie_over_stdin_only(tmp_path, monkeypatch):
    cap = _capture_module()
    seen = {}

    def node(argv, **kw):
        seen.update(argv=argv, **kw)
        Path(json.loads(argv[2])['out']).write_bytes(b'png')
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(cap, 'door_cookie', lambda url: {'name': 'wd_dev_1', 'value': 'wds_secret'})
    monkeypatch.setattr(cap.subprocess, 'run', node)
    monkeypatch.setattr(cap.shutil, 'which', lambda _n: '/usr/bin/node')
    monkeypatch.setenv('PLAYWRIGHT_MODULE', str(tmp_path))
    assert cap.main(['shot', '--url', 'https://console.test/', '--out', str(tmp_path / 'a.png')]) == 0
    assert 'wds_secret' not in ' '.join(seen['argv']) and json.loads(seen['input'])['value'] == 'wds_secret'
    assert json.loads(seen['argv'][2])['cookieStdin'] is True


@pytest.mark.skipif(not os.path.isdir(PW), reason='Playwright 모듈 없음')
def test_shot_plants_the_cookie_in_the_browser(tmp_path):
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get('Cookie') or '')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(b'<p>ok</p>')

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{srv.server_address[1]}/'
    spec = {'module': PW, 'url': url, 'out': str(tmp_path / 'a.png'), 'width': 400, 'height': 300, 'cookieStdin': True}
    try:
        r = subprocess.run(['node', str(CAPTURE.parent / 'capture.mjs'), json.dumps(spec)], text=True, timeout=60,
                           input=json.dumps({'name': 'wd_dev_1', 'value': 'wds_x', 'url': url}))
    finally:
        srv.shutdown()
    assert r.returncode == 0 and seen[0] == 'wd_dev_1=wds_x'


# ── 구글 글꼴의 사본(이슈 #20845) ──────────────────────────────────────────

FONTS_JS = """
import fs from 'node:fs';
import path from 'node:path';
import { cacheFonts } from %s;
const dir = process.env.WATCHDOG_FONT_CACHE, calls = [], out = {};
let down = false, status = 200;
globalThis.fetch = async (url) => { calls.push(url); if (down) throw new Error('offline');
  await new Promise((r) => setTimeout(r, 30));
  return new Response(`body-${calls.length}`, { status, headers: { 'content-type': 'text/css' } }); };
let handler; await cacheFonts({ route: async (_re, h) => { handler = h; } });
const ask = async (url, ua = 'A') => { let got = 'network';
  await handler({ request: () => ({ url: () => url, method: () => 'GET', headers: () => ({ 'user-agent': ua }) }),
    fulfill: async (a) => { got = `${a.status} ${a.body}`; }, continue: async () => {} }); return got; };
const age = (ext, days) => { for (const n of fs.readdirSync(dir)) if (n.endsWith(ext)) { const t = Date.now() / 1000 - days * 86400; fs.utimesSync(path.join(dir, n), t, t); } };
const CSS = 'https://fonts.googleapis.com/css2?family=X', FONT = 'https://fonts.gstatic.com/s/x.woff2';
out.together = await Promise.all([ask(FONT), ask(FONT), ask(FONT)]); out.again = await ask(FONT); out.fontCalls = calls.length;
out.css = [await ask(CSS), await ask(CSS), await ask(CSS, 'B')];
age('.css', 2); out.renewed = await ask(CSS);
age('.css', 2); down = true; out.stale = await ask(CSS); out.gone = await ask(FONT + '?new');
down = false; status = 500; out.staleOn500 = await ask(CSS); out.passes500 = await ask(FONT + '?bad');
status = 200; age('.font', 40); await ask(FONT + '?third'); out.fonts = fs.readdirSync(dir).filter((n) => n.endsWith('.font')).length;
out.left = fs.readdirSync(dir).filter((n) => n.endsWith('.tmp')).length;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which('node'), reason='node 없음')
def test_font_copy_is_fetched_once_and_survives_offline(tmp_path):
    js = tmp_path / 'fonts.mjs'
    js.write_text(FONTS_JS % json.dumps((CAPTURE.parent / 'fontcache.mjs').as_uri()))
    r = subprocess.run(['node', str(js)], capture_output=True, text=True, timeout=60,
                       env={**os.environ, 'WATCHDOG_FONT_CACHE': str(tmp_path / 'c')})
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got['together'] == ['200 body-1'] * 3 and got['again'] == '200 body-1' and got['fontCalls'] == 1
    assert got['css'] == ['200 body-2', '200 body-2', '200 body-3']            # 브라우저마다 따로 둔다
    assert got['renewed'] == '200 body-4'                                      # 하루가 지난 스타일시트는 새로 받는다
    assert got['stale'] == got['staleOn500'] == '200 body-4'                   # 못 받으면 묵은 것을 준다
    assert got['gone'] == 'network' and got['passes500'].startswith('500 ')    # 사본이 없으면 전과 같은 길로 진다
    assert got['fonts'] == 1 and got['left'] == 0                              # 오래 안 쓴 사본은 지운다


@pytest.mark.skipif(not os.path.isdir(PW), reason='Playwright 모듈 없음')
@pytest.mark.parametrize('what', ['shot', 'look'])
def test_capture_asks_the_font_copy(tmp_path, page_url, what):
    """글꼴 요청이 브라우저가 아니라 사본 길로 간다 — node 의 fetch 를 대역으로 갈아, 그 스타일시트가 와야만 글이 보이는 쪽을 두 번 연다."""
    (tmp_path / 'index.html').write_text('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Wd+Test+Only">'
                                         '<body style="visibility:hidden"><p id="x" style="font-size:40px">icon</p>')
    fake, calls = tmp_path / 'fake.mjs', tmp_path / 'calls'
    fake.write_text("import fs from 'node:fs'; globalThis.fetch = async (u) => { fs.appendFileSync(%s, u + '\\n');"
                    " return new Response('#x{visibility:visible}', { headers: { 'content-type': 'text/css' } }); };" % json.dumps(str(calls)))
    env = {'WATCHDOG_FONT_CACHE': str(tmp_path / 'c'), 'PLAYWRIGHT_MODULE': PW, 'NODE_OPTIONS': f'--import={fake.as_uri()}'}
    more = ['--selector', '#x', '--selector-timeout', '8000', '--out', str(tmp_path / 'a.png')] if what == 'shot' else []
    for _ in range(2):
        r = _cap(what, '--url', page_url, *more, env=env)
        assert r.returncode == 0 and (what == 'shot' or r.stdout.startswith('보인다')), r.stdout + r.stderr
    assert calls.read_text().splitlines() == ['https://fonts.googleapis.com/css2?family=Wd+Test+Only']

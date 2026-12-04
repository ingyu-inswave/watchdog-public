"""capture 그물(이슈 #731) — run 은 늘, shot 은 Playwright 모듈이 있을 때만 돈다."""
import http.server
import json
import os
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

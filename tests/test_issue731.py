"""이슈 #731 — 착수 기준 찍기 한 줄(발사 프롬프트)과 관제소 감사 로그의 headless 표시."""
import threading
import urllib.error
import urllib.request

import pytest

import console
import issues
import tracker

BASELINE = '손대기 전에 비교 기준(전 상태)을 찍어 둬라 — 방법은 watchdog:session-report 스킬 ⓪'


def _row():
    conn = tracker.connect()
    iid = tracker.create(conn, '제목', body='본문', size='M')
    row = tracker.get(conn, iid)
    conn.close()
    return row


def test_do_mode_prompt_asks_for_the_baseline_first():
    """일반 작업만 — 설계·조사 갈래는 코드를 고치지 않는 판이라 넣지 않는다(spec §5.4)."""
    row = _row()
    assert BASELINE in issues.session_prompt(row)
    for mode in ('design', 'probe'):
        assert BASELINE not in issues.session_prompt(row, mode), mode


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(console, '_read_token', lambda: 'tok')
    monkeypatch.setattr(console, 'OPS_LOG', str(tmp_path / 'ops.log'))
    srv = console.ThreadingHTTPServer(('127.0.0.1', 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}', tmp_path / 'ops.log'
    srv.shutdown()


def _get(url, ua):
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': ua}), timeout=10).read()
    except urllib.error.HTTPError:
        pass


def test_headless_requests_are_marked_at_line_end(live):
    """열람률 측정(기준선 views.py)이 독립 확인자·캡처 도우미의 접근을 빼려면 표시가
    있어야 한다. 줄 머리 모양은 그대로다 — 측정 스크립트가 머리부터 re.match 한다."""
    base, log = live
    _get(f'{base}/issues', 'Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/147.0.7727.15 Safari/537.36')
    _get(f'{base}/issues', 'Mozilla/5.0 (Linux; Android 14) Chrome/140.0 Mobile Safari/537.36')
    lines = log.read_text(encoding='utf-8').splitlines()
    assert len(lines) == 2, lines
    assert lines[0].endswith(' ua=headless') and ' GET /issues hdr_token=N -> ' in lines[0]
    assert not lines[1].endswith(' ua=headless')

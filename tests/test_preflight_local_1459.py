"""이슈 #1459 — 자동 발사 경로에서 로컬 주소(localhost·127.0.0.1) tcp 프리플라이트 실패는 경고로 낮춘다.

발견 경위: #1454 머지 뒤 다음 판 #1455 가 안 떴다. #1455 본문의 `http://localhost:28080/esq/` 는 교육 PC 의
내장 Tomcat 주소를 인용한 예시인데, 자동 발사(머지 재개)의 프리플라이트가 이것을 필요 자원으로 두드려
`launch-blocked` 로 사슬을 세웠다.

고른 규칙(결정 로그 2026-11-04, 3안): 추출은 그대로 두고(로컬 자원에 `local` 표식), 자동 발사(`_auto_launch`)만
로컬 실패를 경고(이슈 로그·반환 줄)로 낮춰 발사를 진행한다. 로컬 아닌 실패가 하나라도 섞이면 종전대로 막고,
수동 발사 화면(`_preflight_page`)은 로컬 실패에도 그대로 멈춘다.
"""
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import issues
import preflight
import tracker

# #1455 본문에서 로컬 주소가 나온 두 줄 그대로(나머지 줄의 외부 주소는 이 시험이 두드리지 않게 뺐다).
BODY_1455 = (
    "   - 포트·contextPath 는 자산 `kit/dev-env/INSTALL-NOTE.txt` 의 \"Ports this set listens on: "
    "Tomcat {port} … console is at http://localhost:{port}/esq/\" 에서 읽어 메일에 채운다.\n"
    "- 교육 PC 에서는 설치 뒤 `agent-cfg.cmd set \"SSEClient.Url=http://localhost:{port}/esq\"`"
    "(사용자 지시: localhost·내장 Tomcat 포트·contextPath).\n"
)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _closed_port():
    """지금 아무도 안 듣는 로컬 포트 — 묶었다가 바로 놓는다."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ── 추출·두드리기: 로컬 표식 ─────────────────────────────────────────────

def test_localhost_url_is_still_extracted_with_local_mark():
    """1안(추출에서 빼기)은 기각 — 자원은 그대로 뽑히고 표식만 붙는다."""
    res = preflight.extract_resources(BODY_1455.format(port=28080))
    assert res == [{"kind": "tcp", "label": "localhost:28080", "host": "localhost",
                    "port": 28080, "local": True}]


def test_loopback_ipport_gets_local_mark_and_remote_does_not(monkeypatch):
    # 시험 환경의 관제소 주소(OPS_SVC_BASE)가 127.0.0.1 이라 「관제소 자신」 제외에 먼저 걸린다 — 그 규칙을 끄고 잰다.
    monkeypatch.setattr(preflight, "_own_host", lambda: "")
    res = preflight.extract_resources("127.0.0.1:18097 와 192.0.2.10:8080 를 본다")
    assert {r["label"]: r.get("local") for r in res} == {"127.0.0.1:18097": True, "192.0.2.10:8080": None}


def test_probe_carries_local_mark_and_local_only():
    port = _closed_port()
    results = preflight.probe(preflight.extract_resources(f"http://localhost:{port}/esq/"))
    assert len(results) == 1 and results[0]["ok"] is False and results[0]["local"] is True
    assert preflight.local_only(results) is True


def test_local_only_is_false_when_mixed_or_clean():
    loc = {"label": "localhost:1", "ok": False, "detail": "refused", "local": True}
    remote = {"label": "192.0.2.10:80", "ok": False, "detail": "timed out"}
    assert preflight.local_only([loc, remote]) is False
    assert preflight.local_only([{"label": "x", "ok": True, "detail": "도달", "local": True}]) is False
    assert preflight.local_only([]) is False


# ── 자동 발사: 로컬만 실패면 진행, 섞이면 차단 ───────────────────────────

def test_auto_launch_proceeds_on_1455_body_with_closed_localhost(conn, _isolate_dispatch_run_claude):
    """재현 본문(#1455 의 로컬 주소 두 줄) — 그 포트가 닫힌 머신에서도 자동 발사가 뜬다. 프리플라이트는 진짜로 두드린다."""
    port = _closed_port()
    iid = tracker.create(conn, "후속", body=BODY_1455.format(port=port), size="M")
    line = issues._auto_launch(conn, iid, {}, why="머지 재개")
    assert line.startswith("launched"), line
    assert f"프리플라이트 경고(로컬 주소, 발사는 진행): localhost:{port}" in line
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith(f"[프리플라이트 경고] localhost:{port}") for t in logs), logs
    assert not any("[프리플라이트 차단]" in t for t in logs)
    assert len(_isolate_dispatch_run_claude) == 1


def test_auto_launch_still_blocks_when_remote_failure_is_mixed_in(conn, monkeypatch):
    loc = {"label": "localhost:28080", "ok": False, "detail": "refused", "local": True}
    remote = {"label": "192.0.2.99:80", "ok": False, "detail": "timed out"}
    monkeypatch.setattr(preflight, "check_body", lambda b: ([loc, remote], preflight.summary([loc, remote])))
    iid = tracker.create(conn, "후속", body="x", size="M")
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launch-blocked") and "192.0.2.99:80" in line
    assert any("[프리플라이트 차단]" in e["text"] for e in tracker.logs(conn, iid))


def test_auto_launch_has_no_warning_tail_when_preflight_is_clean(conn, monkeypatch, _isolate_dispatch_run_claude):
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    iid = tracker.create(conn, "후속", body="x", size="M")
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launched") and "프리플라이트 경고" not in line


# ── 수동 발사 화면은 그대로 멈춘다 ─────────────────────────────────────

def test_manual_preflight_page_still_stops_on_local_failure(conn):
    port = _closed_port()
    iid = tracker.create(conn, "이슈", body=f"슬롯 http://localhost:{port}/esq/ 를 띄운 채로 확인", size="M")
    page = issues._preflight_page(iid, tracker.get(conn, iid), {"token": ["T"]})
    assert "도달성 검사 실패" in page and f"localhost:{port}" in page

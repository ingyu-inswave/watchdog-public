"""홈(오늘 화면) 머리의 알림 경고 띠(이슈 #1108, 결정 1103.11) — 홈은 google 플러그인 화면이다.

띠 판정과 사유 저장 본체는 핵심 `tests/test_sink_banner.py` 가 잰다. 여기는 홈이 같은 조각을 맨
머리(빠른등록보다 위)에 싣는지와 정상일 때 안 싣는지만 본다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import notify  # noqa: E402
from helpers import _REAL_SINK_HEALTH  # noqa: E402


def _page(monkeypatch, health):
    import today
    monkeypatch.setattr(notify, "sink_health", lambda conn, now=None: health)
    return today.render_today_page("tok")


def test_banner_when_no_sink(monkeypatch):
    html = _page(monkeypatch, {"why": "no_sink", "count": 0, "first": "discord: 웹훅 파일이 없다"})
    assert html.count('class="alert sinkband"') == 1
    assert "알림을 보낼 곳이 없다" in html and 'href="/notifications">알림 설정 보기' in html
    # 맨 머리 — 빠른등록 폼보다 앞이다.
    assert html.index("sinkband") < html.index("<form")


def test_banner_when_recent_send_failed(monkeypatch):
    html = _page(monkeypatch, {"why": "send_failed", "count": 2, "first": "ntfy: 발송 실패"})
    assert "알림 발송이 실패하고 있다" in html and "2건" in html and "ntfy: 발송 실패" in html


def test_no_banner_when_healthy(monkeypatch):
    assert "sinkband" not in _page(monkeypatch, None)


def test_home_uses_real_health_with_open_connection(monkeypatch):
    """홈이 연 연결을 진짜 `sink_health` 에 넘긴다 — 발송처가 정상이면 띠가 없다."""
    import today
    monkeypatch.setattr(notify, "sink_health", _REAL_SINK_HEALTH)
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    monkeypatch.setattr(notify, "_SINKS", {"a": lambda n: True})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "a")
    assert "sinkband" not in today.render_today_page("tok")
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ghost")
    assert "등록 안 된 발송처: ghost" in today.render_today_page("tok")

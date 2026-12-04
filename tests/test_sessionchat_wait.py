# tests/test_sessionchat_wait.py
"""바뀔 때까지 기다리는 조각 요청(이슈 #2112 Task 9) — `wait=1` 은 0.2초마다 도장을 다시 재고 달라지면 곧바로 답한다."""
import threading
import time
import urllib.error
import urllib.request

import pytest

import console
import issues
import sessionchat
import sessionchat_data as sd
import tracker
import transcript
import transcript_data as td
import ui
from helpers import LiveConsole


@pytest.fixture(autouse=True)
def asks(monkeypatch):
    """`live_agents` 를 세는 대역으로 — 진짜 `claude agents` 를 안 부른다. `gate` 를 비우면 조회가 거기서 선다.
    요청 밖 갱신 스레드의 상태를 비우고, 끝에 그 스레드가 끝나기를 기다린다(다음 시험으로 스레드를 흘리지 않는다)."""
    st = {"calls": 0, "now": 0, "most": 0, "gate": threading.Event()}
    st["gate"].set()
    lock = threading.Lock()

    def live(force=False):
        with lock:
            st["calls"] += 1
            st["now"] += 1
            st["most"] = max(st["most"], st["now"])
        st["gate"].wait(5)
        with lock:
            st["now"] -= 1
        return {}
    monkeypatch.setattr(console, "live_agents", live)
    for k, v in (("t", None), ("at", None), ("again", False)):
        monkeypatch.setitem(console._agents_bg, k, v)
    yield st
    st["gate"].set()
    _settle()


def _settle(secs=3.0):
    end = time.monotonic() + secs
    while console._agents_bg["t"] is not None and time.monotonic() < end:
        time.sleep(0.01)
    assert console._agents_bg["t"] is None


class Clock:
    t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_wait_returns_on_change_and_304_after_budget():
    c, seen = Clock(), iter(["busy|a", "busy|a", "busy|b"])
    assert sessionchat.wait_fragment(lambda: next(seen), lambda: (200, "F"), stamp_in="busy|a",
                                     clock=c, sleep=c.sleep) == (200, "F") and abs(c.t - 0.4) < 1e-9
    c2 = Clock()
    assert sessionchat.wait_fragment(lambda: "idle|x", lambda: (200, "F"), stamp_in="idle|x",
                                     clock=c2, sleep=c2.sleep) == (304, "") and c2.t >= sessionchat.WAIT_BUDGET_S


def test_wait_asks_agents_once_on_busy_to_idle():
    c, calls, seq = Clock(), [], iter(["busy|a", "idle|a", "idle|b"])
    sessionchat.wait_fragment(lambda: next(seq), lambda: (200, "F"), stamp_in="busy|a",
                              on_idle=lambda: calls.append(1), clock=c, sleep=c.sleep)
    assert calls == [1]


def _route(monkeypatch, reg):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_registry_or_none", lambda: (reg(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (None, None))
    monkeypatch.setattr(console, "_agents_or_none", lambda: (_ for _ in ()).throw(AssertionError("asked")))
    conn = tracker.connect()
    try:
        return sd.issue_with_session(conn)
    finally:
        conn.close()


def test_route_waits_then_answers_when_the_registry_moves(monkeypatch):
    # 상한 3초(R30) — 경과에 Timer·회차 0.2초·렌더·HTTP 왕복이 다 들어 부하일 게이트에서 1.5초는 흔들린다. 예산 20초보다
    # 훨씬 작아 「바뀌면 곧 답한다」는 그대로 잰다. 하한 0.4 는 「기다렸다」를 잰다(Timer 가 t0 전에 뜬다).
    state = {"st": "idle"}
    iid = _route(monkeypatch, lambda: [sd.reg(status=state["st"])])
    with LiveConsole() as lc:
        st = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")[1].split('data-stamp="')[1].split('"')[0]
        threading.Timer(0.5, lambda: state.update(st="busy")).start()
        t0 = time.monotonic()
        code, html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp={st}&wait=1")
    assert code == 200 and 0.4 < time.monotonic() - t0 < 3.0 and 'data-block="busy"' in html


def test_route_over_the_cap_answers_now_with_wait_off(monkeypatch):
    # 자리가 다 찼으면 stamp 와 상관없이 곧바로 200 + data-wait="0" — 304 로는 「내려가라」를 못 싣는다.
    iid = _route(monkeypatch, lambda: [sd.reg(status="busy")])
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(console, "_WAIT_SLOTS", slots)
    with LiveConsole() as lc:
        t0 = time.monotonic()
        code, html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp=x&wait=1")
    assert code == 200 and time.monotonic() - t0 < 5.0 and 'data-wait="0"' in html
    # 남이 잡은 자리는 그대로다 — 못 잡은 요청은 놓지도 않는다(BoundedSemaphore 라 놓으면 ValueError 였다)
    assert not slots.acquire(blocking=False)
    slots.release()


def test_route_releases_the_slot_on_every_path(monkeypatch):
    # 자리 하나짜리 — 바뀐 답(200)과 렌더 중 예외 뒤에도 다음 요청이 자리를 잡는다(data-wait="1").
    iid = _route(monkeypatch, lambda: [sd.reg(status="busy")])
    monkeypatch.setattr(console, "_WAIT_SLOTS", threading.BoundedSemaphore(1))
    real = sessionchat.render_fragment
    boom = {"on": True}

    def render(*a, **kw):
        if boom["on"]:
            boom["on"] = False
            raise RuntimeError("터짐")
        return real(*a, **kw)
    monkeypatch.setattr(sessionchat, "render_fragment", render)
    with LiveConsole() as lc:
        try:                           # 500 은 직접 받아 닫는다 — `lc.get` 은 HTTPError 를 안 닫아 ResourceWarning 을 남긴다
            urllib.request.urlopen(lc.base + f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp=x&wait=1", timeout=10).close()
            code0 = 200
        except urllib.error.HTTPError as e:
            with e:
                code0 = e.code
        code, html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp=x&wait=1")
    assert code0 == 500 and code == 200 and 'data-wait="1"' in html


def test_route_passes_the_terminal_address_in_both_branches(monkeypatch):
    # R18 — 라우트가 ttyd 주소를 넘겨야 「나를 기다림」 지금 줄의 [답하기] 단추가 그려진다.
    iid = _route(monkeypatch, lambda: [sd.reg(status="waiting")])
    monkeypatch.setattr(console, "ttyd_base", lambda: "https://t")
    term = ui.esc(issues.resume_href("https://t", sd.BG))
    assert term
    with LiveConsole() as lc:
        waited = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")
        monkeypatch.setattr(console, "_agents_or_none", lambda: (None, ""))
        plain = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}")
    for code, html in (waited, plain):
        assert code == 200 and 'data-block="wait"' in html and f'href="{term}"' in html and "답하기</a>" in html


def test_route_reads_a_30s_old_row_and_refreshes_once(monkeypatch, tmp_path, asks):
    # R23 — 30초 된 행도 60초 지평 안이라 그 state(blocked)로 「글로 물음」을 그리고, 8초보다 낡았으니 요청 밖 갱신이 한 번 돈다.
    iid = _route(monkeypatch, lambda: [sd.reg(status="idle")])
    sd.rows_file(tmp_path, monkeypatch, [td.answer("A 와 B 중 어느 쪽?")])
    ages = []

    def peek(max_age=None):
        ages.append(max_age)
        return sd.live(status="idle", state="blocked"), 30
    monkeypatch.setattr(console, "peek_agents", peek)
    with LiveConsole() as lc:
        code, html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")
    _settle()
    assert code == 200 and 'data-block="ask"' in html and 'data-asked="1"' in html
    assert set(ages) == {60} and asks["calls"] == 1


def test_refresh_keeps_the_cache(monkeypatch, asks):
    # R23 — 갱신은 캐시를 비우지 않는다: 읽는 쪽은 조회가 도는 동안에도 옛 행을 본다.
    monkeypatch.setattr(console, "invalidate_agents", lambda: (_ for _ in ()).throw(AssertionError("비웠다")))
    console._agents_refresh_bg()
    _settle()
    assert asks["calls"] == 1


def test_refresh_runs_one_thread_at_a_time(asks):
    asks["gate"].clear()
    console._agents_refresh_bg(min_gap=8)
    first = console._agents_bg["t"]
    console._agents_refresh_bg(min_gap=8)          # 낡은 캐시가 또 부른다 — 도는 스레드가 있으니 아무것도 안 한다
    assert console._agents_bg["t"] is first and first is not None
    console._agents_refresh_bg()                   # 도는 중의 busy→idle — 끝난 뒤 같은 스레드가 한 번 더 묻는다
    asks["gate"].set()
    _settle()
    assert asks["calls"] == 2 and asks["most"] == 1
    console._agents_refresh_bg(min_gap=8)          # 방금 띄웠다 — 8초 안의 낡은 캐시 부름은 새로 묻지 않는다
    _settle()
    assert asks["calls"] == 2


class _CountingSlots:
    """`_WAIT_SLOTS` 대역 — 자리를 잡으려 한 횟수를 센다."""

    def __init__(self):
        self.acquired = 0

    def acquire(self, blocking=True):
        self.acquired += 1
        return True

    def release(self):
        pass


def test_route_rejects_a_bad_sid_before_a_slot(monkeypatch):
    # T9 — `sid=*` 는 자리를 잡고 projects 전체 glob 과 `_PATH_MEMO["*"]` 를 만든 뒤에야 404 였다. 자리 앞에서 거른다.
    iid = _route(monkeypatch, lambda: [sd.reg(status="busy")])
    slots = _CountingSlots()
    monkeypatch.setattr(console, "_WAIT_SLOTS", slots)
    monkeypatch.delitem(transcript._PATH_MEMO, "*", raising=False)
    with LiveConsole() as lc:
        code, _html = lc.get(f"/issues/{iid}/sessionchat?sid=*&wait=1")
        # 자리 하나짜리를 미리 잡아 둬도 같다
        full = threading.BoundedSemaphore(1)
        full.acquire()
        monkeypatch.setattr(console, "_WAIT_SLOTS", full)
        code_full, _h = lc.get(f"/issues/{iid}/sessionchat?sid=*&wait=1")
    assert (code, code_full) == (404, 404) and slots.acquired == 0 and "*" not in transcript._PATH_MEMO


def test_route_answers_304_after_the_budget(monkeypatch):
    # 변이 W4 — 같은 도장이면 예산이 지난 뒤 304. `wait_fragment` 의 `budget` 기본값은 정의 때 묶여 모듈 상수를 바꿔도
    # 안 따라온다 — 기본값 자리를 직접 바꾼다.
    monkeypatch.setattr(sessionchat, "WAIT_BUDGET_S", 0.3)
    monkeypatch.setitem(sessionchat.wait_fragment.__kwdefaults__, "budget", 0.3)
    iid = _route(monkeypatch, lambda: [sd.reg(status="idle")])
    with LiveConsole() as lc:
        st = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")[1].split('data-stamp="')[1].split('"')[0]
        t0 = time.monotonic()
        code, html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp={st}&wait=1")
    assert code == 304 and html == "" and 0.25 < time.monotonic() - t0 < 5.0


def test_refresh_start_failure_does_not_block_the_next(monkeypatch, asks):
    # T9 — `t.start()` 가 예외를 내면 `_agents_bg["t"]` 가 남아 재기동까지 새로고침이 막혔다.
    real = threading.Thread.start
    boom = {"n": 0}

    def start(self):
        if boom["n"] == 0:
            boom["n"] = 1
            raise RuntimeError("can't start new thread")
        return real(self)
    monkeypatch.setattr(threading.Thread, "start", start)
    with pytest.raises(RuntimeError):
        console._agents_refresh_bg()
    assert console._agents_bg["t"] is None
    console._agents_refresh_bg()
    _settle()
    assert asks["calls"] == 1


def test_route_refreshes_at_once_when_the_cache_is_empty_but_stays_throttled(monkeypatch, asks):
    # T9 「바깥 invalidate」 — 깨우기 끝의 `invalidate_agents` 가 비운 캐시(None)는 8초를 기다리지 않고 곧바로 다시 묻는다.
    # 단 조회가 계속 실패해 캐시가 비어 있는 동안 0.2초 회차마다 `claude agents` 를 묻지는 않는다(R1: min_gap 바닥).
    iid = _route(monkeypatch, lambda: [sd.reg(status="idle")])        # peek_agents 는 늘 (None, None)
    monkeypatch.setitem(sessionchat.wait_fragment.__kwdefaults__, "budget", 0.8)      # 회차 4~5번
    with LiveConsole() as lc:
        st = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")[1].split('data-stamp="')[1].split('"')[0]
        _settle()
        assert asks["calls"] == 1                                       # 첫 회차는 곧바로 물었다
        code, _html = lc.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&stamp={st}&wait=1")
    _settle()
    assert code == 304 and asks["calls"] == 1                           # 같은 도장으로 여러 회차 도는 동안 더 안 물었다

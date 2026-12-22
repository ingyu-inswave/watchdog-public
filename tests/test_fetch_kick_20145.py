"""목록을 낼 때 `git fetch` 걸기(이슈 #20145 판 2 작업 8, 판단 48·설계 4.5).

「지금」이 걸던 받기를 이슈 목록이 건다 — push 저장소마다 마지막 받기가 5분을 넘었으면(또는 받은 적이 없으면) 뒤에서
받는다. 받기 하나가 목록을 막지 않고, 미리 짓기 프로세스(`_draw_target`)는 걸지 않는다(받은 기록은 콘솔 메모리에 있다)."""
import time

import pytest

import console
import fetchstate
import merge_queue
from helpers import LiveConsole


@pytest.fixture
def ages(monkeypatch):
    """저장소 셋 a·b·c 의 마지막 받기 나이(초) — b 는 5분을 넘고 c 는 받은 적이 없다. 건 저장소를 모은다."""
    table = {"a": 30, "b": 400, "c": None}
    kicked = []
    monkeypatch.setattr(merge_queue, "push_repos", lambda: list(table))
    monkeypatch.setattr(fetchstate, "_path", lambda k: f"/nowhere/{k}")
    monkeypatch.setattr(fetchstate, "age_sec", lambda k, path: table[k])
    monkeypatch.setattr(fetchstate, "kick", kicked.append)
    return table, kicked


def test_kicks_only_repos_older_than_five_minutes(ages):
    _table, kicked = ages
    console._kick_stale_fetch()
    assert kicked == ["b", "c"]
    assert console.FETCH_STALE_S == 300


def test_kick_failure_does_not_raise(ages, monkeypatch):
    """한 저장소의 나이 읽기·걸기가 던져도 목록은 그대로 가고, 다음 저장소는 여전히 건다."""
    _table, kicked = ages

    def age(k, path):
        if k == "a":
            raise OSError("읽기 실패")
        return 400

    def kick(k):
        if k == "b":
            raise RuntimeError("걸기 실패")
        kicked.append(k)

    monkeypatch.setattr(fetchstate, "age_sec", age)
    monkeypatch.setattr(fetchstate, "kick", kick)
    console._kick_stale_fetch()
    assert kicked == ["c"]


@pytest.fixture
def lc(monkeypatch):
    """소켓 콘솔 — 세션 갱신 걸기 막음, 받기 걸기 횟수를 센다."""
    calls = []
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(console, "_kick_stale_fetch", lambda: calls.append(time.time()))
    with LiveConsole() as c:
        yield c, calls


def test_flow_fragment_route_kicks(lc):
    c, calls = lc
    s, _body = c.get("/issues/flow")
    assert s == 200
    assert len(calls) == 1


def test_issues_page_route_kicks(lc):
    """맨 `/issues`(차례별)도 건다 — 쪽을 처음 열 때 받기가 30초 조각을 기다리지 않는다."""
    c, calls = lc
    s, _body = c.get("/issues")
    assert s == 200
    assert len(calls) == 1


def test_issues_state_list_does_not_kick(lc):
    """없앤 상태별 목록의 옛 주소는 302 한 번이다(이슈 #20619) — 그리지 않으니 받기도 걸지 않는다."""
    c, calls = lc
    s, loc, _body = c.get_raw("/issues?view=list")
    assert (s, loc) == (302, "/issues?t=work")
    assert calls == []


def test_prebuild_draw_does_not_kick(monkeypatch):
    calls = []
    monkeypatch.setattr(console, "_kick_stale_fetch", lambda: calls.append(1))
    monkeypatch.setattr(fetchstate, "kick", lambda k: calls.append(k))
    code, body = console._draw_target("issues", "/issues", {"token": "", "agents": None}, {})
    assert code == 200 and body
    assert calls == []

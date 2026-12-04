"""무인 계정 풀 Task 9 — 팀 콘솔 `/infra/claude` 화면(`pool_page`, 이슈 #1163).

풀 소진 띠는 실행기와 같은 판정(`pool.pick`·`pool.earliest_reset`)으로 서고, 켜고 끄기 단추는 관리자에게만 보이며,
콘솔이 끈 표시(`off` 칸)가 맥박보다 먼저 「꺼 둠」으로 보인다. 개인 모드는 이 모듈이 경로를 받지 않는다.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import console
import pool_page
from test_pool_console import Who, _beat, _executor, _line, _stored, team  # noqa: F401 — 팀 모드 콘솔 픽스처를 같이 쓴다

NOW = dt.datetime(2026, 10, 21, 3, 0, tzinfo=dt.timezone.utc)


def _at(hours):
    return (NOW + dt.timedelta(hours=hours)).isoformat()


def _acct(name, five, seven, state, r5=1.0, r7=30.0, **kw):
    a = {"name": name, "five_hour": five, "seven_day": seven, "resets": {"five_hour": _at(r5), "seven_day": _at(r7)},
         "read_at": NOW.isoformat(), "running": 0, "last_pick_at": None, "state": state, "off": False}
    a.update(kw)
    return a


def _data(*accts, online=True):
    return {"executors": [{"id": "ex1", "name": "team-143", "online": online, "accounts": list(accts)}],
            "five_hour_max": 80.0, "seven_day_max": 90.0}


def test_exhausted_band_names_earliest_reset():
    body = pool_page.render(_data(_acct("a", 85.0, 10.0, "near", r5=0.5), _acct("b", 10.0, 95.0, "near", r5=2.0)),
                            now=NOW.timestamp())
    # 가장 이른 재설정 = a 의 5시간 창(03:30 UTC = 12:30 KST)
    assert "풀 소진, 가장 이른 재설정 10-21 12:30" in body


def test_no_band_while_an_account_can_be_picked():
    body = pool_page.render(_data(_acct("a", 85.0, 10.0, "near"), _acct("b", 10.0, 20.0, "ok")), now=NOW.timestamp())
    assert "풀 소진" not in body
    assert "쓸 수 있음 1" in body


def test_offline_executor_has_no_band():
    body = pool_page.render(_data(_acct("a", 85.0, 10.0, "near"), online=False), now=NOW.timestamp())
    assert "풀 소진" not in body and "꺼짐" in body


def test_console_off_mark_wins_over_beat_state():
    """관리자가 막 끈 계정 — 맥박은 아직 `ok` 를 싣고 있어도 화면은 「꺼 둠」·「켜기」다. 끈 계정은 고를 후보가 아니라
    나머지가 모두 문턱을 넘었으면 소진 띠가 선다."""
    body = pool_page.render(_data(_acct("a", 10.0, 10.0, "ok", off=True), _acct("b", 85.0, 10.0, "near")),
                            admin=True, now=NOW.timestamp())
    assert "꺼 둠" in body and 'data-on="1"' in body
    assert "풀 소진" in body


def test_shell_off_account_has_guidance_not_button():
    """셸(`executor account off`)에서 끈 계정 — 콘솔 끔(`off` 칸)이 아니니 화면 단추로는 못 켠다. 죽은 「켜기」 대신
    셸 명령 한 줄을 보인다. 콘솔에서 끈 계정은 지금처럼 「켜기」가 듣는다(양 상태)."""
    shell = pool_page.render(_data(_acct("edge01", 10.0, 10.0, "off", off=False)), admin=True, now=NOW.timestamp())
    assert "data-pool=" not in shell
    assert "셸에서 꺼 둠" in shell and "executor account on edge01" in shell
    console_off = pool_page.render(_data(_acct("edge01", 10.0, 10.0, "off", off=True)), admin=True, now=NOW.timestamp())
    assert 'data-on="1"' in console_off and "셸에서 꺼 둠" not in console_off
    # 관리자가 아니면 안내 줄도 안 보인다 — 켜고 끄기 자체가 관리자 몫이다
    assert "셸에서 꺼 둠" not in pool_page.render(_data(_acct("edge01", 10.0, 10.0, "off", off=False)),
                                                admin=False, now=NOW.timestamp())


def test_just_turned_on_from_console_is_not_called_shell_off_only():
    """콘솔 끔을 「켜기」로 푼 직후 — 콘솔 끔 칸은 거짓이 됐지만 맥박 줄은 아직 `state: off`. 화면은 셸 끔과 가르지
    못하니 안내 글이 「방금 켰다면 곧 풀린다」도 함께 말해야 한다(셸 끔이라고만 단정하지 않는다)."""
    before = pool_page.render(_data(_acct("edge01", 10.0, 10.0, "off", off=True)), admin=True, now=NOW.timestamp())
    assert 'data-on="1"' in before
    after = pool_page.render(_data(_acct("edge01", 10.0, 10.0, "off", off=False)), admin=True, now=NOW.timestamp())
    assert "방금 화면에서 켰다면 1분 안에 풀린다" in after and "executor account on edge01" in after
    # 다음 맥박이 켜짐을 실어 오면 안내는 사라지고 「끄기」 단추가 돌아온다
    later = pool_page.render(_data(_acct("edge01", 10.0, 10.0, "ok", off=False)), admin=True, now=NOW.timestamp())
    assert "셸에서 꺼 둠" not in later and 'data-on="0"' in later


def test_toggle_buttons_are_admin_only():
    data = _data(_acct("a", 10.0, 10.0, "ok"), _acct("b", 10.0, 10.0, "login"))
    assert "data-pool" not in pool_page.render(data, admin=False, now=NOW.timestamp())
    admin = pool_page.render(data, admin=True, now=NOW.timestamp())
    assert admin.count("data-pool=") == 2 and "/api/team/pool/ex1/a" in admin


def test_threshold_tick_and_add_guide():
    body = pool_page.render(_data(_acct("a", 10.0, 10.0, "ok")), now=NOW.timestamp())
    assert 'left:80%' in body and 'left:90%' in body
    assert "watchdog executor account add &lt;이름&gt;" in body


def test_team_console_serves_page(team):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01"), _line("edge03", five=85.0, state="near")]})
    member = Who(team, "bo", "member")
    status, _h, text = team.request("GET", "/infra/claude", member.cookie)
    assert status == 200 and "edge01" in text and "edge03" in text and "data-pool=" not in text
    admin = Who(team, "ada", "admin")
    status, _h, text = team.request("GET", "/infra/claude", admin.cookie)
    assert status == 200 and text.count("data-pool=") == 2


def test_team_console_page_needs_login(team):
    status, headers, _text = team.request("GET", "/infra/claude", {})
    assert status == 302 and "/login" in dict(headers).get("location", "")


def test_personal_mode_does_not_route_here(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(pool_page, "page", lambda: pytest.fail("개인 모드에서 팀 화면을 불렀다"))
    from helpers import LiveConsole
    with LiveConsole() as lc:
        status, _h, _text = lc.request("GET", "/infra/claude", {})
    assert status == 404                     # 개인 플러그인이 꺼진 시험 자리 — 옛 사슬의 404 그대로
    assert console.pool_page is pool_page


def test_text_in_numeric_cells_does_not_break_page(team):
    """고장 난 실행기가 수치 칸(`five_hour`·`seven_day`·`running`)에 글이나 무한·NaN 을 실어도 팀 화면 전체가 500 이
    되지 않는다 — 콘솔이 받을 때 수가 아닌 값을 None 으로 적는다."""
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01", five="80%", seven=True, running="2"),
                                   _line("edge03", five=float("nan"), seven=float("inf"), running=float("nan")),
                                   _line("edge04", five=12.5, seven=30, running=1),
                                   _line("edge05", five=10 ** 400, seven="x", running=-(10 ** 400))]})
    stored = _stored(eid)
    for name in ("edge01", "edge03", "edge05"):
        assert (stored[name]["five_hour"], stored[name]["seven_day"], stored[name]["running"]) == (None, None, None)
    assert (stored["edge04"]["five_hour"], stored["edge04"]["seven_day"], stored["edge04"]["running"]) == (12.5, 30, 1)
    admin = Who(team, "ada", "admin")
    status, _h, text = team.request("GET", "/infra/claude", admin.cookie)
    assert status == 200 and "edge01" in text and "edge03" in text and "edge05" in text

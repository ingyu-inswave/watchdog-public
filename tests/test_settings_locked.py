"""팀이 잠근 칸의 저장(이슈 #20575 task 4) — `settings_page.handle_save` 가 잠긴 칸만 거절하고 나머지는 쓴다.

- 전체 폼(`_changed` 있음·없음): 잠긴 칸만 `bad`·`v_<칸>` 로 돌려보내고 `done` 은 쓴 칸 수다. 보낸 값이 지금 듣는 값과 같으면 거절이 아니다.
- 스크립트 없는 전체 폼은 지금 듣는 값과 다른 칸만 쓴다(시안 12절).
- 바로 남기기(`_live`)는 잠겼으면 409 이고 아무것도 안 쓴다. 표식 없는 부분 POST 는 잠긴 칸을 409 와 글로 거절하고 나머지는 쓴다.
"""
import json
import os
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _lock(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES(?,?,'2026-12-20T10:00:00')",
                 (defaults.TEAM_PREFIX + key, json.dumps({"value": value, "mode": "lock", "by": "a", "at": "t", "seq": 1})))
    conn.commit()


def _row(conn, key):
    r = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def _query(loc):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query), loc


def test_changed_list_refuses_only_the_locked_cell(conn):
    _lock(conn, "launch.model", "opus")
    form = _f(token="T", _form="settings", _changed="launch_model,launch_ctx_max,merge_auto",
              launch_model="sonnet", launch_ctx_max="50", merge_auto="1")
    code, body, loc = settings_page.handle_save(form)
    q, _ = _query(loc)
    assert code == 200 and body == "" and loc.startswith("/settings?") and loc.endswith("#set-launch_model")
    assert q["bad"] == ["launch_model"] and q["v_launch_model"] == ["sonnet"]
    assert _row(conn, "launch.model") is None and _row(conn, "team.own.launch.model") is None
    assert _row(conn, "launch.ctx_max") == "50" and _row(conn, "merge.auto") == "1"        # 나머지는 쓴다
    assert q["done"] == ["2"]                                                              # 거절하고도 쓴 칸 수를 싣는다(#20575 판단 34) — 저장 줄이 「저장했다 2건」을 말한다


def test_locked_cell_sent_with_the_value_in_force_is_not_a_refusal(conn):
    _lock(conn, "launch.model", "opus")
    form = _f(token="T", _form="settings", _changed="launch_model,launch_ctx_max", launch_model="opus", launch_ctx_max="50")
    code, body, loc = settings_page.handle_save(form)
    assert (code, body, loc) == (200, "", "/settings?done=1")                              # 쓴 칸 수는 하나
    assert _row(conn, "launch.model") is None and _row(conn, "launch.ctx_max") == "50"


def test_locked_bool_and_person_cells_are_refused_too(conn):
    _lock(conn, "merge.auto", "0")
    _lock(conn, "launch.pace", "mid")
    form = _f(token="T", _form="settings", _changed="merge_auto,launch_pace", merge_auto="1", launch_pace="stop")
    code, _b, loc = settings_page.handle_save(form)
    q, _ = _query(loc)
    assert code == 200 and sorted(q["bad"]) == ["launch_pace", "merge_auto"]
    assert q["v_merge_auto"] == ["1"] and q["v_launch_pace"] == ["stop"]
    assert _row(conn, "merge.auto") is None and _row(conn, "launch.pace") is None


def test_full_form_without_changed_writes_only_differing_cells_and_skips_locked(conn):
    _lock(conn, "launch.model", "opus")
    vals = defaults.load(conn)
    form = {"_form": ["settings"], "token": ["T"]}
    for s in defaults.SPECS:
        if s.kind == "bool":
            if vals[s.key]:
                form[defaults.form_name(s.key)] = ["1"]
        elif s.kind != "secret":
            form[defaults.form_name(s.key)] = [str(vals[s.key])]
    form["launch_model"] = ["sonnet"]                       # 잠긴 칸을 바꿔 보낸다
    form["launch_ctx_max"] = ["50"]
    code, _b, loc = settings_page.handle_save(form)
    q, _ = _query(loc)
    assert q["bad"] == ["launch_model"]
    assert _row(conn, "launch.model") is None and _row(conn, "launch.ctx_max") == "50"
    others = {r[0] for r in conn.execute("SELECT key FROM setting WHERE key LIKE 'team.own.%'")}
    assert others == {"team.own.launch.ctx_max"}            # 안 바꾼 칸은 내 값 표지도 안 남는다


def test_full_form_without_script_does_not_refuse_locked_cells_it_did_not_send(conn):
    """잠긴 칸은 화면이 글로만 보여 스크립트 없는 전체 폼에 안 실린다 — 「켬」으로 잠긴 칸을 「끔」으로 바꾸려 한 것이 아니다."""
    for s in defaults.SPECS:
        if s.kind == "bool" and s.group not in settings_page.LIVE_GROUPS:
            _lock(conn, s.key, "1")
    _lock(conn, "launch.model", "opus")
    form = {"_form": ["settings"], "token": ["T"], "launch_ctx_max": ["50"]}
    code, _b, loc = settings_page.handle_save(form)
    q, _ = _query(loc)
    assert code == 200 and "bad" not in q and _row(conn, "launch.ctx_max") == "50"
    # 반대쪽 — 스크립트가 바뀐 칸으로 적은 켬·끔 칸은 폼에 없으면 「끔」이라 그대로 거절한다
    _c, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="merge_auto"))
    assert _query(loc)[0]["bad"] == ["merge_auto"]


def test_live_post_with_a_locked_cell_is_409_and_writes_nothing(conn):
    _lock(conn, "view.fz_desk", "18")
    assert settings_page.handle_save(_f(token="T", _live="1", view_fz_desk="12", view_fz_phone="12")) == (409, "팀이 잠갔다", "")
    assert _row(conn, "view.fz_desk") is None and _row(conn, "view.fz_phone") is None       # 안 잠긴 칸도 안 쓴다
    assert settings_page.handle_save(_f(token="T", _live="1", view_fz_desk="18")) == (204, "", "")   # 같은 값이면 쓸 것 없이 받는다
    assert settings_page.handle_save(_f(token="T", _live="1", view_fz_phone="12")) == (204, "", "")
    assert _row(conn, "view.fz_phone") == "12"


def test_partial_post_refuses_the_locked_cell_with_409_and_saves_the_rest(conn):
    _lock(conn, "launch.model", "opus")
    code, body, loc = settings_page.handle_save(_f(token="T", launch_model="sonnet", launch_ctx_max="50"))
    assert code == 409 and loc == "" and "팀이 잠갔다" in body and "launch_model" in body
    assert _row(conn, "launch.model") is None and _row(conn, "launch.ctx_max") == "50"
    assert settings_page.handle_save(_f(token="T", launch_ctx_max="25")) == (200, "", "/settings")      # 잠기지 않았으면 종전 그대로

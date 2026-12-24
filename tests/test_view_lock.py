"""팀이 잠근 보기 값(이슈 #20575 작업 7, 시안 12절) — 뿌리 속성·머리 인라인·`web/view.js` 가 잠긴 키의 기기 값을 쓰지 않는다.

잠기면 서버 값이 기기 사본 `wd.view` 보다 앞서고, 사본의 그 키 값은 지워지지 않아 풀린 뒤 내 값이 돌아온다.
아무것도 안 잠겼으면 문서 뿌리 속성과 머리 인라인 결과는 종전과 글자 하나까지 같다."""
import json
import pathlib

import pytest

import defaults
import people
import tracker
import ui
import view
from test_view import _boot, SERVER as BOOT_SERVER, TALK
from test_view_js import _run, SERVER as JS_SERVER

ROOT = pathlib.Path(__file__).resolve().parent.parent
T0 = "2026-12-20T10:00:00"


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        for k in view.KEYS + view.TEAM_LOCK_KEYS:
            people.pref_clear(c, k, None)
        yield c
    finally:
        for k in view.KEYS + view.TEAM_LOCK_KEYS:
            people.pref_clear(c, k, None)
            c.execute("DELETE FROM setting WHERE key=?", (defaults.TEAM_PREFIX + k,))
        c.commit()
        c.close()


def _team(conn, key, value, mode, at=T0):
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES(?,?,?)",
                 (defaults.TEAM_PREFIX + key, json.dumps({"value": value, "mode": mode, "by": "a", "at": at, "seq": 1}), at))
    conn.commit()


# ── 서버 — 뿌리 속성 ──────────────────────────────────────────────────────────

def test_root_attrs_unlocked_is_byte_identical():
    """안 잠겼으면 속성이 하나도 안 는다 — 종전 문자열 그대로."""
    st = view.factory()
    assert view.root_attrs(st) == (' data-theme="default" data-fz-desk="14" data-fz-phone="14" data-talk-gap="3" data-talk-font="pretendard" data-view-at="" data-view-unset="'
                                   'view.theme view.fz_desk view.fz_phone view.talk_gap view.talk_font" data-view-save="' + ui.url("/settings/save") + '"')
    old = {k: v for k, v in st.items() if k not in ("lock", "team_lock", "raw")}      # 잠금 칸이 없는 옛 dict 도 같다
    assert view.root_attrs(old) == view.root_attrs(st)


def test_root_attrs_locked_keys():
    st = dict(view.factory(), lock=("view.theme", "view.fz_phone"), team_lock=("chat.phone_slot",))
    a = view.root_attrs(st)
    assert ' data-view-lock="view.theme view.fz_phone"' in a and ' data-team-lock="chat.phone_slot"' in a
    assert a.startswith(view.root_attrs(view.factory()))                  # 새 속성은 뒤에만 붙는다
    assert 'data-view-lock' not in view.root_attrs(dict(view.factory(), team_lock=("chat.phone_slot",)))
    assert 'data-team-lock' not in view.root_attrs(dict(view.factory(), lock=("view.theme",)))
    assert 'x.y' not in view.root_attrs(dict(view.factory(), lock=("x.y",), team_lock=("x.y",)))     # 모르는 키는 안 싣는다


def test_state_team_lock_and_at_moves_on_lift(conn):
    assert view.state(conn, None)["team_lock"] == ()
    _team(conn, "chat.phone_slot", "chat", "lock")
    assert view.state(conn, None)["team_lock"] == ("chat.phone_slot",)
    _team(conn, "chat.phone_slot", "", "")                                  # 풀림 — 표지
    assert view.state(conn, None)["team_lock"] == ()
    # 보기 키: 잠그면 사본 시각이, 풀면 표지 시각이 `at` — 풀린 때도 앞으로 간다(기기 사본이 아닌 서버 값이 다시 이기게)
    _team(conn, "view.theme", "term-dark", "lock", at="2026-12-20T11:00:00")
    assert view.state(conn, None)["at"] == "2026-12-20T11:00:00"
    _team(conn, "view.theme", "", "", at="2026-12-20T12:00:00")
    st = view.state(conn, None)
    assert st["lock"] == () and st["at"] == "2026-12-20T12:00:00"


def test_lock_link_points_at_the_setting():
    h = view.lock_link("launch.pace", "x")
    assert view.LOCK_SAY == "팀이 잠갔다 — 설정에서 보기"
    assert h == f'<a class="tlock x" data-tlock="launch.pace" href="{ui.url("/settings?at=launch.pace")}">팀이 잠갔다 — 설정에서 보기</a>'


@pytest.mark.parametrize("f", ["web/view.js", "web/phoneslot.js", "web/navpick.js"])
def test_lock_sentence_is_one_text(f):
    """한 줄의 글이 서버와 스크립트에서 같다(시안 12절 — 새 문장은 이것 하나)."""
    src = (ROOT / f).read_text()
    if f == "web/navpick.js":
        return                                    # 고르개는 부르는 쪽이 준 글을 그린다(`o.lock.text`)
    assert view.LOCK_SAY in src


# ── 머리 인라인 ───────────────────────────────────────────────────────────────

def _copy(theme="term-hc", fz=20, pending="[]", at="2026-12-11T20:00:00", srv="2026-12-11T20:00:00"):
    return ("store['wd.view'] = JSON.stringify({theme:%r, fz_desk:%d, fz_phone:%d, pending:%s, at:%r, srv:%r})"
            % (theme, fz, fz, pending, at, srv))


def test_boot_unlocked_is_unchanged_shape():
    r = _boot(_copy())
    assert "L" not in r["boot"] and "D" not in r["boot"]
    assert r["boot"]["v"] == {"theme": "term-hc", "fz_desk": 20, "fz_phone": 20, **TALK}


def test_boot_locked_key_beats_device_copy_even_when_copy_is_newer():
    """기기 사본이 서버보다 늦어도(`fr` 거짓 — 모든 키가 기기 값) 잠긴 키는 서버 값이다. 사본은 안 쓴다."""
    r = _boot(_copy(), dict(BOOT_SERVER, **{"data-view-lock": "view.theme view.fz_desk"}))
    assert r["boot"]["v"] == {"theme": "term-dark", "fz_desk": 16, "fz_phone": 20, **TALK}
    assert r["a"]["data-theme"] == "term-dark" and r["st"]["--fz"] == "16px"
    assert r["writes"] == 0
    assert r["boot"]["L"] == ["theme", "fz_desk"] and r["boot"]["D"] == {"theme": "term-hc", "fz_desk": 20, "fz_phone": 20, **TALK}


def test_boot_locked_key_keeps_device_value_in_the_copy_when_server_is_newer():
    """서버가 새것이라 사본을 덮을 때도 잠긴 키는 기기 값 그대로 둔다 — 풀리면 내 값이 돌아온다."""
    r = _boot(_copy(at="2026-12-11T18:00:00", srv="2026-12-11T18:00:00"), dict(BOOT_SERVER, **{"data-view-lock": "view.fz_phone"}))
    assert r["boot"]["v"] == {"theme": "term-dark", "fz_desk": 16, "fz_phone": 12, **TALK}
    assert r["store"]["fz_phone"] == 20                                      # 기기 값 보존
    assert r["store"]["theme"] == "term-dark" and r["store"]["fz_desk"] == 16 and r["store"]["srv"] == "2026-12-11T19:00:00"


def test_boot_locked_key_is_not_pending():
    """못 남긴 키 목록에 있어도 잠긴 키는 뺀다 — 잠긴 키로 서버에 쓰지 않는다."""
    r = _boot(_copy(pending="['theme','fz_desk']", srv="2026-12-11T18:00:00", at="2026-12-11T20:00:00"),
              dict(BOOT_SERVER, **{"data-view-lock": "view.theme"}))
    assert r["boot"]["P"] == ["fz_desk"] and r["boot"]["v"]["theme"] == "term-dark" and r["boot"]["v"]["fz_desk"] == 20
    assert r["ds"]["viewPending"] == "1"
    r = _boot(_copy(pending="['theme']", srv="2026-12-11T18:00:00", at="2026-12-11T20:00:00"),
              dict(BOOT_SERVER, **{"data-view-lock": "view.theme"}))
    assert r["boot"]["P"] == [] and "viewPending" not in r["ds"]


def test_boot_without_copy_and_unknown_lock_name():
    r = _boot("", dict(BOOT_SERVER, **{"data-view-lock": "view.theme view.nope"}))
    assert r["boot"]["v"]["theme"] == "term-dark" and r["boot"]["L"] == ["theme"]


# ── web/view.js ───────────────────────────────────────────────────────────────

LOCKED = {"data-view-lock": "view.theme view.fz_desk"}


def test_js_locked_keys_are_never_put_or_posted():
    r = _run("wdView.setTheme('term-light'); wdView.pickTheme('term-light'); wdView.setKey('view.fz_desk', 18); wdView.setFz(18); wdView.step(1);"
             " wdView.bump(1); wdView.setKey('view.fz_phone', 16)", attrs=LOCKED)
    assert [c["body"] for c in r["calls"]] == [c["body"] for c in r["calls"] if "view_fz_phone=16" in c["body"]]   # 보낸 것은 안 잠긴 키 하나
    assert len(r["calls"]) == 1
    assert r["a"]["data-theme"] == "default"
    assert r["got"]["theme"] == "default" and r["got"]["fz_desk"] == 14 and r["got"]["fz_phone"] == 16
    assert r["got"]["lock"] == {"theme": True, "fz": True, "gap": False, "font": False}
    assert not any("/keys/used" in c["url"] for c in r["calls"])              # 테마를 고른 날도 안 적는다


def test_js_got_lock_follows_phone_form():
    r = _run("", attrs={"data-view-lock": "view.fz_phone"})
    assert r["got"]["lock"] == {"theme": False, "fz": False, "gap": False, "font": False}                  # 데스크톱 꼴이라 폰 크기 잠금은 지금 손잡이가 아니다
    r = _run("phone = true; flip('(max-width:1179px) and (pointer:coarse)'); wdView.setFz(18)", attrs={"data-view-lock": "view.fz_phone"})
    assert r["got"]["lock"]["fz"] is True and r["calls"] == []


def test_js_save_keeps_device_value_of_locked_key():
    """잠긴 키의 기기 값은 안 잠긴 키를 바꿔 사본을 다시 써도 그대로 남는다."""
    pre = ("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:12, pending:[], at:'2026-12-11T20:00:00',"
           " srv:'2026-12-11T20:00:00'})")
    r = _run("wdView.setKey('view.fz_phone', 16)", pre=pre,
             attrs=dict(JS_SERVER, **{"data-view-lock": "view.theme", "data-view-at": "2026-12-11T19:00:00"}))
    assert r["got"]["theme"] == "default" and r["a"]["data-theme"] == "default"
    assert r["store"]["theme"] == "term-hc" and r["store"]["fz_desk"] == 20 and r["store"]["fz_phone"] == 16


def test_js_other_window_cannot_move_locked_key():
    r = _run("fWin.__fire('storage', {key: 'wd.view', newValue: JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:[], at:'2026-12-11T21:00:00', srv:'x'})})",
             pre="fWin.__fire = function(t, e){ (wl[t] || []).forEach(function(f){ f(e); }); }", attrs={"data-view-lock": "view.theme"})
    assert r["got"]["theme"] == "default" and r["got"]["fz_desk"] == 20


def test_js_old_talk_value_does_not_move_into_locked_key():
    r = _run("", pre="store['talk:theme'] = 'term-hc'; store['talk:fz'] = '20'",
             attrs={"data-view-unset": "view.theme view.fz_desk view.fz_phone", "data-view-lock": "view.theme"})
    assert r["got"]["theme"] == "default" and r["got"]["fz_desk"] == 20
    assert [c["body"] for c in r["calls"]] == [c["body"] for c in r["calls"] if "view_theme" not in c["body"]]

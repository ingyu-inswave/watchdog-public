"""＋ 서랍 칸 차례(`talkdrawer`, 이슈 #20071 결정 29·36·37·38, 12절 22·23) — 읽기 관대·쓰기 엄격·그리기 차례·저장 POST·서랍 그리기.

DB·토큰은 conftest 가 임시로 돌린다."""
import html
import json
import re

import pytest

import config
import console
import people
import talk_data as tk
import talkdrawer
import talkview
import tracker
import ui
from helpers import LiveConsole

TILES = talkdrawer.TILES


def _put(conn, raw):
    people.pref_set(conn, talkdrawer.KEY, None, raw)


def _raw(conn):
    return people.pref_get(conn, talkdrawer.KEY, None, None)


def test_load_tolerant():
    conn = tracker.connect()
    assert talkdrawer.load(conn) == []                       # 행 없음
    for bad in ("{", '{"a":1}', "3", '"pic"', "null"):
        _put(conn, bad)
        assert talkdrawer.load(conn) == [], bad
    _put(conn, '["last", 3, "last", "gone"]')
    assert talkdrawer.load(conn) == ["last", "gone"]         # 글자 아닌 칸은 버리고, 겹침은 앞 것, 모르는 열쇠는 남긴다


def test_order_tolerates_broken_pref():
    assert talkdrawer.order([], TILES) == list(TILES)
    assert talkdrawer.order([], (k for k in TILES)) == list(TILES)       # 한 번만 도는 반복자도 칸을 잃지 않는다
    assert TILES == ("pic", "cam", "file", "sid", "fz", "info", "menu", "find", "list", "last", "wake", "screen", "when", "ask", "to", "vtalk") and talkdrawer.EDIT == "edit"


def test_order_rule():
    assert talkdrawer.order(["last", "gone", "menu", "pic"], TILES) == \
        ["last", "menu", "pic", "cam", "file", "sid", "fz", "info", "find", "list", "wake", "screen", "when", "ask", "to", "vtalk"]
    # 칸 묶음을 좁히면 그 안에서만 — 모르는 열쇠와 묶음 밖 칸은 그리지 않는다
    assert talkdrawer.order(["last", "pic"], ("pic", "cam")) == ["pic", "cam"]


@pytest.mark.parametrize("raw,why", [
    ('["pic","pic"]', "겹친"), ('["pic",""]', "빈 칸"), ('["pic","edit"]', "붙박이"), ('["pic","gone"]', "모르는 칸"),
    ('{"a":1}', "배열"), ('"pic"', "배열"), ("[", "JSON"), ("", "JSON"), ('["pic",3]', "글자여야"),
])
def test_save_strict(raw, why):
    conn = tracker.connect()
    _put(conn, '["cam"]')
    code, msg = talkdrawer.save(conn, raw)
    assert code == 400 and why in msg and "\n" not in msg
    assert _raw(conn) == '["cam"]'


def test_save_takes_a_tile_we_took_away():
    """배포 전에 열어 둔 화면은 걷은 「음성 메시지」 칸(#20870)을 실어 저장한다 — 저장값에 없던 사람도 거절되지 않고, 새 화면은 그리지 않는다."""
    conn = tracker.connect()
    assert talkdrawer.save(conn, '["voice","pic"]') == (200, "ok")
    assert "voice" not in talkdrawer.order(talkdrawer.load(conn), talkdrawer.TILES)


def test_save_keeps_unknown_saved_keys():
    conn = tracker.connect()
    _put(conn, '["gone","pic"]')
    assert talkdrawer.save(conn, '["pic","gone","cam"]') == (200, "ok")
    assert talkdrawer.load(conn) == ["pic", "gone", "cam"]
    assert talkdrawer.save(conn, "[]") == (200, "ok") and talkdrawer.load(conn) == []
    # 저장값에서 빠진 모르는 열쇠는 다시 받지 않는다
    assert talkdrawer.save(conn, '["gone"]')[0] == 400


# ── 라우트 POST /talk/drawer ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _stored():
    conn = tracker.connect()
    try:
        return _raw(conn)
    finally:
        conn.close()


def test_post_without_token_403(live):
    code, _loc, body = live.post("/talk/drawer", {"order": '["last"]'})
    assert code == 403 and "토큰 불일치" in body and _stored() is None
    code, _loc, body = live.post("/talk/drawer", {"order": '["last"]'}, token="bad")
    assert code == 403 and "토큰 불일치" in body and _stored() is None


def test_post_saves(live):
    code, _loc, body = live.post("/talk/drawer", {"order": '["last","pic"]'}, token="tok")
    assert (code, body.strip()) == (200, "ok") and json.loads(_stored()) == ["last", "pic"]
    code, _loc, body = live.post("/talk/drawer", {"order": '["last","last"]'}, token="tok")
    assert code == 400 and "겹친" in body and json.loads(_stored()) == ["last", "pic"]


# ── 서랍 그리기(`talkview._drawer_html`) ─────────────────────────────────────────────────────────────

def _drawer(saved, mine=2, off=""):
    return talkview._drawer_html(7, None, off, saved=saved, mine=mine)


def _keys(h):
    return re.findall(r' data-d="([a-z]+)"', h)


def test_drawer_html_order_and_edit_last():
    h = _drawer(["last"])
    assert _keys(h) == ["last", "pic", "cam", "file", "sid", "fz", "info", "menu", "find", "list", "wake", "screen", "when", "ask", "to", "edit"]
    names = {k: re.search(r'data-d="' + k + r'"[^>]*>.*?<span>([^<]+)</span>', h, re.S).group(1) for k in _keys(h)}
    assert names == {"pic": "사진", "cam": "카메라", "file": "파일", "sid": "받는 세션", "fz": "글자 크기", "info": "이슈 정보",
                     "menu": "메뉴", "find": "대화에서 찾기", "list": "내 글 목록", "last": "마지막 내 글", "wake": "화면 켜 두기", "screen": "화면 보내기", "when": "보내는 때", "ask": "여기서 묻기", "to": "다른 대화로",
                     "edit": "순서 바꾸기"}
    assert ('<button type="button" class="tk-dt" data-d="menu" aria-haspopup="menu" aria-expanded="false" '
            f'aria-controls="tk-menu">{ui.icon("more_horiz")}<span>메뉴</span></button>') in h
    assert f'data-d="list" data-act="mine-list">{ui.icon("person_search")}<span>내 글 목록</span>' in h
    # 이 대화에서 찾기(이슈 #20301 판단 16) — 「메뉴」 바로 뒤, 누르면 찾기 판(`web/talkfind.js`)
    assert (f'<button type="button" class="tk-dt" data-d="find" data-act="find" aria-haspopup="dialog">{ui.icon("find_in_page")}'
            '<span>대화에서 찾기</span></button>') in h
    assert f'data-d="last" data-act="mine-last">{ui.icon("person")}<span>마지막 내 글</span>' in h
    assert f'data-d="edit" data-act="drawer-edit">{ui.icon("drag_indicator")}<span>순서 바꾸기</span>' in h
    # 있는 여섯 칸의 동작·꼴은 그대로(#2395) — 파일 셋은 label + input, 받는 세션은 시트, 글자 크기는 뜬 칸, 이슈 정보는 링크
    assert len(re.findall(r'<label class="tk-dt" data-d="(?:pic|cam|file)">', h)) == 3
    assert 'data-d="sid" data-act="sheet"' in h and 'data-d="fz" data-fzopen' in h and '<a class="tk-dt" data-d="info" data-face-go href="/issues/7#info">' in h
    box = re.search(r'<div class="tk-drawer"[^>]*>', h).group(0)
    assert json.loads(html.unescape(re.search(r'data-order="([^"]*)"', box).group(1))) == ["last"]
    assert 'data-save="/talk/drawer"' in box and 'data-dflt="pic,cam,file,sid,fz,info,menu,find,list,last,wake,screen,when,ask,to"' in box
    assert 'id="tk-drawer-7"' in box and box.endswith(" hidden>")


def _hidden(h):
    """숨은 칸 — 「화면 켜 두기」(이슈 #20125)는 늘 숨어 나가고 손가락 폰에서 `web/talkwake.js` 가 세우니 뺀다."""
    got = re.findall(r' data-d="([a-z]+)"[^>]* hidden>', h)
    assert "wake" in got
    return sorted(k for k in got if k != "wake")


def test_mine_tiles_hidden_without_mine():
    """내 글이 없으면(`mine == 0`) 두 칸은 저장값 자리 그대로 그리되 `hidden` 이다(결정 38 — 칸이 안 서고 빈자리 없이 당겨진다).
    첫 글을 보내면(새로 읽지 않는다) `web/talkmine.js` 가 조각 뿌리 `data-mine` 을 보고 그 칸을 다시 세운다 — 칸이 DOM 에 있어야 한다."""
    h = _drawer(["last", "pic", "gone"], mine=0)
    assert _keys(h) == ["last", "pic", "cam", "file", "sid", "fz", "info", "menu", "find", "list", "wake", "screen", "when", "ask", "to", "edit"]
    assert _hidden(h) == ["last", "list"]
    assert _hidden(_drawer(["last", "pic", "gone"], mine=1)) == []
    raw = html.unescape(re.search(r'data-order="([^"]*)"', h).group(1))
    assert json.loads(raw) == ["last", "pic", "gone"]          # 원본은 그대로 — JS 가 저장할 때 보존한다


def test_wake_tile_waits_for_the_script():
    """「화면 켜 두기」(이슈 #20125)는 서버가 켜짐이라고 말하지 않는다 — 잡혔는지는 브라우저만 안다. 눌러도 서랍이 안 닫힌다(`data-dkeep`)."""
    h = _drawer([])
    assert (f'data-d="wake" data-dkeep role="switch" aria-checked="false" hidden>{ui.icon("bedtime_off")}'
            '<span>화면 켜 두기</span><span class="tk-dn"></span></button>') in h
    assert "data-dkeep" in ui.SESSIONCHAT_JS and h.count("data-dkeep") == 1
    assert "'[data-d=sid] .tk-dn'" in ui.SESSIONCHAT_JS and "'.tk-dn'" not in ui.SESSIONCHAT_JS   # 회차 덧글이 이 칸의 상태 글을 덮지 않는다


def test_drawer_save_url_has_the_base(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog/c/alice")
    assert 'data-save="/watchdog/c/alice/talk/drawer"' in _drawer([])


def test_page_draws_the_drawer_from_the_saved_order(monkeypatch):
    """`render_page` 가 같은 연결에서 저장값과 내 글 수를 읽어 서랍을 그린다 — 내 글이 없는 이슈는 두 칸이 숨는다."""
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "서랍", size="S")
    _put(conn, '["info","last"]')
    conn.commit()
    code, page = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    drawer = page[page.index('<div class="tk-drawer"'):]
    drawer = drawer[:drawer.index("</form>")]
    assert _keys(drawer) == ["info", "last", "pic", "cam", "file", "sid", "fz", "menu", "find", "list", "wake", "screen", "when", "ask", "to", "edit"]
    assert _hidden(drawer) == ["last", "list"]
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.chat(conn, iid, 10, sid, "c0000000a", "글")
    code, page = talkview.render_page("tok", iid, agents={}, registry=None)
    drawer = page[page.index('<div class="tk-drawer"'):]
    drawer = drawer[:drawer.index("</form>")]
    assert _keys(drawer) == ["info", "last", "pic", "cam", "file", "sid", "fz", "menu", "find", "list", "wake", "screen", "when", "ask", "to", "edit"]
    assert _hidden(drawer) == []


def test_secretary_row_closes_the_drawer_after_the_fixed_tile():
    """이슈 #20111 결정 4·5 — 대화 면 서랍은 붙박이 「순서 바꾸기」 뒤에 칸 열쇠 없는 맨 아래 줄이 하나 선다(다른 이슈는 「조수」, 조수·
    임시 조수는 돌아가기 줄). 저장 차례와 칸 열쇠 표는 그대로다. 대화 면 밖 서랍(`role` 없음)에는 없다."""
    plain = talkview._drawer_html(7, None, "", role="")
    sec = talkview._drawer_html(7, None, "", role="sec")
    bare = talkview._drawer_html(7, None, "")
    assert plain.endswith(talkview._srow_html("") + "</div>") and sec.endswith(talkview._srow_html("sec") + "</div>")
    assert "tk-srow" not in bare
    assert _keys(plain) == _keys(sec) == _keys(bare)


def test_drawer_new_tile_goes_last():
    """저장해 둔 차례는 안 바뀌고 새 칸 「다른 대화로」(#20705)·「음성 메시지」(#20347)는 끝에 붙는다."""
    saved = ["ask", "when", "screen", "wake", "last", "list", "find", "menu", "info", "fz", "sid", "file", "cam", "pic"]
    assert talkdrawer.order(saved, TILES) == saved + ["to", "vtalk"]

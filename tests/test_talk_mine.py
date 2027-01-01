"""내 글 목록 GET(`talkmine`, 이슈 #20071 결정 13·14·16, 12절 3~10) — 항목 꼴·거둔 글 빼기·회차와 보관 지남·판 표시·
조각 뿌리 속성·라우트.

시각은 지금 기준 상대값이다(`talk_data.loc`·`z`) — 절대 날짜를 박지 않는다."""
import json
import re

import pytest

import commits
import config
import console
import fieldstart
import issue_file
import sessionchat_data as sd
import talk_data as tk
import talkflow
import talkmine
import talkpair
import talkview
import tracker
import transcript_data as td
from helpers import LiveConsole

KEYS = {"mid", "n", "sid8", "created", "text", "files", "who", "key", "gone", "round_at", "a"}


def _items(conn, iid):
    return talkmine.items(conn, iid, threads=talkflow.threads(conn, iid, agents={}, registry=[]))


def _version(conn, iid):
    """세션이 없는 등록부로 잰 판 표시 — 목록 GET 과 흐름 조각이 이 꼴이다(이슈 #20883)."""
    ths = talkflow.threads(conn, iid, agents={}, registry=[])
    return talkmine.version(conn, iid, pair=talkpair.last(conn, iid, ths, registry=[]))


def _two(conn, tmp_path, monkeypatch, *, tags=""):
    """기록 있는 회차 하나에 글 두 건(둘째는 그림 한 장) → (이슈, sid, 그림 fid)."""
    iid = tracker.create(conn, "내 글", size="S", tags=tags)
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(5))])
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    tk.chat(conn, iid, 10, sid, "c0000000a", "첫 글")
    tk.chat(conn, iid, 20, sid, "c0000000b", "둘째 글", fids=[fid])
    return iid, sid, fid


def test_items_fields(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid, fid = _two(conn, tmp_path, monkeypatch)
    got = _items(conn, iid)
    assert [x["mid"] for x in got] == ["c0000000a", "c0000000b"]          # id 오름차순(화면이 뒤집는다)
    for x in got:
        assert set(x) == KEYS
        assert x["key"] == "m:" + x["mid"] and x["who"] == "내 글"
        assert x["n"] == 1 and x["sid8"] == sid[:8] and x["gone"] is False and x["round_at"] == tk.loc(0)
    assert got[0]["created"] == tk.loc(10) and got[0]["text"] == "첫 글" and got[0]["files"] == []
    assert got[1]["files"] == [{"id": fid, "name": "a.png", "img": True}]
    assert got[1]["files"][0]["img"] is True


def test_key_is_the_data_k_the_flow_draws(tmp_path, monkeypatch):
    """`key` 는 흐름이 그 글 줄에 단 `data-k` 다 — 기록 있는 회차의 글은 말풍선 `m:<mid>`, 기록이 없는(보관 지난) 회차의 글은
    말풍선이 안 서고 그 `[대화]` 로그가 이력 줄로 남으니 그 이력 열쇠. 로그도 없는 글은 흐름에 없어 `m:<mid>` 그대로."""
    conn = tracker.connect()
    iid = tracker.create(conn, "열쇠", size="S")
    s1, _b1 = tk.session(conn, iid, 0, n=1)                               # 기록 없음 — 보관 지남
    s2, _b2 = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("일", "p2", ts=tk.z(101)), td.answer("답", ts=tk.z(105))])
    tk.chat(conn, iid, 10, s1, "c0000000a", "옛 글")
    lid = tk.log(conn, iid, 10, "[대화] 세션 x ← 글 2자, 이미지 0장 (c0000000a, socket)", src="web")
    tk.chat(conn, iid, 20, s1, "c0000000c", "로그 없는 옛 글")
    tk.chat(conn, iid, 110, s2, "c0000000b", "새 글")
    keys = {x["mid"]: x["key"] for x in _items(conn, iid)}
    assert keys == {"c0000000a": f"h:log:{lid}", "c0000000c": "m:c0000000c", "c0000000b": "m:c0000000b"}
    _code, h = talkview.render_flow(conn, iid, sid=s2, frm=tk.loc(0), token="t", agents={}, registry=[])
    drawn = set(re.findall(r'data-k="([^"]*)"', h))
    assert {f"h:log:{lid}", "m:c0000000b"} <= drawn and "m:c0000000c" not in drawn


def test_withdrawn_and_other_issue_excluded(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid, _fid = _two(conn, tmp_path, monkeypatch)
    cid = tk.chat(conn, iid, 30, sid, "c0000000d", "거둔 글")
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE id=?", (cid,))
    other = tracker.create(conn, "다른 이슈", size="S")
    tk.chat(conn, other, 40, sid, "c0000000e", "남의 글")
    conn.commit()
    got = _items(conn, iid)
    assert [x["mid"] for x in got] == ["c0000000a", "c0000000b"]
    assert talkmine.count(conn, iid) == 2 and talkmine.count(conn, other) == 1


def test_round_and_gone(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "회차", size="S")
    s1, _b1 = tk.session(conn, iid, 0, n=1)                               # 기록 없음 — seam expired
    s2, _b2 = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("일", "p2", ts=tk.z(101))])
    tk.chat(conn, iid, 10, s1, "c0000000a", "첫 회차 글")
    tk.chat(conn, iid, 110, s2, "c0000000b", "둘째 회차 글")
    tk.chat(conn, iid, 120, sd.SID2, "c0000000c", "실에 없는 sid 글")
    a, b, c = _items(conn, iid)
    assert (a["n"], a["gone"], a["round_at"], a["sid8"]) == (1, True, tk.loc(0), s1[:8])
    assert (b["n"], b["gone"], b["round_at"]) == (2, False, tk.loc(100))
    assert (c["n"], c["gone"], c["round_at"], c["sid8"]) == (None, False, None, sd.SID2[:8])


def test_who_forward(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "현장", size="S", tags=fieldstart.FIELD_TAG)
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1))])
    tk.log(conn, iid, 100, "현장 메모 한 줄", src="web")
    tk.chat(conn, iid, 100, sid, "c0000000a", "현장 메모 한 줄")
    (a,) = _items(conn, iid)
    assert a["who"] == talkflow.WHO_FORWARD
    plain = tracker.create(conn, "보통", size="S")                       # 기술지원 이슈가 아니면 짝 5 가 안 돈다
    s2, _b2 = tk.session(conn, plain, 0, n=2)
    tk.chat(conn, plain, 110, s2, "c0000000b", "[화면 마킹] 여기")
    (b,) = _items(conn, plain)
    assert b["who"] == talkflow.WHO_MARK


def test_empty_text_row(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "그림만", size="S")
    sid, _bg = tk.session(conn, iid, 0, n=1)
    fid = issue_file.save(conn, iid, "doc.txt", b"plain text")
    tk.chat(conn, iid, 10, sid, "c0000000a", "", fids=[fid])
    (x,) = _items(conn, iid)
    assert x["text"] == "" and x["files"] == [{"id": fid, "name": "doc.txt", "img": False}]


def test_version_and_304(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid, _fid = _two(conn, tmp_path, monkeypatch)
    v = _version(conn, iid)
    assert v.startswith("2:") and v == talkmine.version(conn, iid) + "|anone::0:0"
    code, body = talkmine.render(conn, iid, v_in="", agents={}, registry=[])
    assert code == 200 and json.loads(body)["v"] == v and len(json.loads(body)["items"]) == 2
    assert talkmine.render(conn, iid, v_in=v, agents={}, registry=[]) == (304, "")
    cid = tk.chat(conn, iid, 30, sid, "c0000000c", "셋째 글")
    v2 = _version(conn, iid)
    assert v2 != v and v2.startswith("3:")
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE id=?", (cid,))
    conn.commit()
    assert _version(conn, iid) not in (v2, "")
    empty = tracker.create(conn, "빈 이슈", size="S")
    assert _version(conn, empty) == "0::" and talkmine.count(conn, empty) == 0


def test_missing_issue_404():
    conn = tracker.connect()
    assert talkmine.render(conn, 987654, v_in="", agents={}, registry=[]) == (404, "")


def test_frag_carries_mine_attrs(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid, _fid = _two(conn, tmp_path, monkeypatch)
    code, h = talkview.render_flow(conn, iid, sid=sid, token="t", agents={}, registry=[])
    root = re.match(r'<div class="sc-frag"[^>]*>', h)[0]
    assert code == 200 and 'data-mine="2"' in root
    assert f'data-mine-v="{_version(conn, iid)}"' in root


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)


def test_route_get_mine(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid, _fid = _two(conn, tmp_path, monkeypatch)
    assert console.parse_issue_path(f"/issues/{iid}/talk/mine") == (iid, "talk/mine")
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*), MAX(id) FROM {t}").fetchone()
                         for t in ("issue_session_chat", "issue_log"))
    before = snap()
    with LiveConsole() as c:
        code, hdrs, body = c.request("GET", f"/issues/{iid}/talk/mine")
        v = json.loads(body)["v"]
        code2, _h2, body2 = c.request("GET", f"/issues/{iid}/talk/mine?v={v}")
        code3, _h3, _b3 = c.request("GET", "/issues/987654/talk/mine")
    assert code == 200 and hdrs["content-type"] == "application/json; charset=utf-8"
    assert [x["mid"] for x in json.loads(body)["items"]] == ["c0000000a", "c0000000b"]
    assert code2 == 304 and body2 == "" and code3 == 404
    assert snap() == before                                                # 아무것도 쓰지 않는다
    # 사외 길 — 페이지 뿌리 `data-flow` 가 접두를 단다(JS 는 끝 `/flow` 를 `/mine` 으로 바꿔 이 주소를 짓는다)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    _code, page = talkview.render_page("t", iid, agents={}, registry=[])
    assert f'data-flow="/watchdog/issues/{iid}/talk/flow"' in page


def test_page_has_the_nav_slot_and_the_wide_buttons(tmp_path, monkeypatch):
    """Task 4 — 바닥 칸에 경고 줄·오가기 줄 그릇(작성 폼 바로 앞, JS 가 채운다), 넓은 창 모델 줄 오른쪽 「내 글 목록」·「마지막 내 글」
    (`.sc-subslot` 과 한 줄 `.tk-subrow`), 페이지 JS 는 ⋮ 메뉴 뒤에 `TALKMINE_JS`. 내 글이 0 이면 넓은 창 단추 묶음은 `hidden`."""
    import ui
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid, _sid, _fid = _two(conn, tmp_path, monkeypatch)
    _code, page = talkview.render_page("t", iid, agents={}, registry=[])
    dock = page[page.index('<div class="sc-dockwrap">'):]
    row = dock[dock.index('<div class="tk-subrow">'):dock.index('<button type="button" class="sc-unfold"')]
    assert row.startswith('<div class="tk-subrow"><div class="sc-subslot"></div><div class="tk-mined">')
    assert ('<button type="button" class="btn ghost" data-act="mine-list">' + ui.icon("person_search") + '<span>내 글 목록</span></button>'
            in row)
    assert ('<button type="button" class="btn ghost" data-act="mine-last">' + ui.icon("person") + '<span>마지막 내 글</span></button>'
            in row)
    nav = '<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" role="group" aria-label="내 글" hidden></div>'
    # 찾은 곳 오가기 줄(이슈 #20301 판단 24)이 바로 뒤 — 같은 자리를 한 번에 하나만 빌린다
    assert nav + '<div class="tk-fnav" role="toolbar" aria-label="찾은 곳 오가기" hidden></div><form ' in dock
    assert page.index(f"<script>{ui.TALKMENU_JS}</script>") < page.index(f"<script>{ui.TALKMINE_JS}</script>")
    empty = tracker.create(conn, "글 없음", size="S")
    _code, page0 = talkview.render_page("t", empty, agents={}, registry=[])
    assert '<div class="tk-mined" hidden>' in page0


def test_drop_messages_are_not_listed_as_mine(conn):
    """빼라는 글(`via='drop'`, 받아 두는 동안은 `relay`/`drop`)은 내가 쓴 글이 아니다 — 수(`count`)와 목록이 같다(이슈 #20705)."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c0000000a", "socket", "내 글", [])
    tracker.add_session_chat(conn, iid, sd.SID, "c0000000b", "socket", "빼라는 글", [], via="drop")
    tracker.add_session_chat(conn, iid, "", "c0000000c", "socket", "받아 둔 빼라는 글", [], state="held", via="relay", reason="drop")
    got = talkmine.items(conn, iid, threads=talkflow.threads(conn, iid, agents={}, registry=[]))
    assert [x["mid"] for x in got] == ["c0000000a"] and talkmine.count(conn, iid) == len(got)

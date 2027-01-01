"""「어디에 넣을까」(`share_page`, 이슈 #20652) — 묶음의 차례와 겹침, 줄 수, 찾기, 자리 확인, 보낸 기록, 두 몸."""
import datetime as dt
import json
import re

import pytest

import auth
import console
import defaults
import migrate
import plugin_registry
import share_page as sp
import tracker
import ui
from helpers import LiveConsole

NOW = dt.datetime(2026, 12, 23, 15, 0, 0)


def _at(**ago):
    return (NOW - dt.timedelta(**ago)).isoformat(timespec="seconds")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, title, *, tags="", said=None, **cols):
    iid = tracker.create(conn, title, tags=tags, size="S")
    cols = {"created": _at(days=60), "updated": _at(days=30), **cols}
    conn.execute(f"UPDATE issue SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), iid))
    if said:
        _say(conn, iid, said)
    conn.commit()
    return iid


def _say(conn, iid, at, state="sent"):
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state) VALUES(?,?,?,?,?,?,?)",
                 (iid, "s", f"m{iid}{at}", "socket", "글", at, state))
    conn.commit()


def _chat(conn, title, at, *, archived=""):
    iid = _issue(conn, title, kind=tracker.CHAT_KIND, created=at)
    conn.execute("INSERT INTO plain_chat(issue_id,created,archived_at) VALUES(?,?,?)", (iid, at, archived))
    conn.commit()
    return iid


def _dec(conn, iid, title, at, *, deferred=False):
    did = tracker.add_decision(conn, iid, title=title, body="", options=["가", "나"])
    did = did if isinstance(did, int) else did["id"]
    conn.execute("UPDATE issue_decision SET created=?, deferred_at=? WHERE id=?", (at, at if deferred else None, did))
    conn.commit()
    return tracker.get_decision(conn, did)


def _share(conn, iid, *ats):
    conn.executemany("INSERT INTO share_log(issue_id,at) VALUES(?,?)", [(iid, a) for a in ats])
    conn.commit()


def _tos(rows):
    return [r["to"] for r in rows]


# ── 차례 ────────────────────────────────────────────────────────────────────


def test_recent_orders_by_my_last_message_not_by_session_move(conn):
    a = _issue(conn, "먼저 말한 것", said=_at(hours=5), updated=_at(minutes=1))
    b = _issue(conn, "나중에 말한 것", said=_at(hours=1), updated=_at(days=9))
    _issue(conn, "말한 적 없는 것", updated=_at(minutes=1))
    assert _tos(sp.recent(conn, 5)) == [str(b), str(a)]


def test_recent_skips_unsent_archived_and_temp_and_counts_chat_and_field_creation(conn):
    kept = _issue(conn, "예약만 한 것")
    _say(conn, kept, _at(minutes=1), state="sched")
    _issue(conn, "[임시 조수] 잠깐", tags="임시조수", said=_at(minutes=2))
    _chat(conn, "보관한 대화", _at(minutes=3), archived=_at(minutes=1))
    fld = _issue(conn, "[기술지원] 2026-12-23 어느 은행", tags="기술지원", created=_at(minutes=4), state="done")
    chat = _chat(conn, "그냥 묻기", _at(minutes=5))
    done = _issue(conn, "끝난 것", said=_at(minutes=6), state="done")
    got = sp.recent(conn, 9)
    assert _tos(got) == [str(fld), str(chat), str(done)]
    assert [r["sub"] for r in got] == [f"기술지원 · #{fld} · 끝남", "대화", f"#{done} · 끝남"]
    assert [r["t"] for r in got][0] == "2026-12-23 어느 은행"
    assert [r["go"] for r in got] == [f"/issues/{fld}/talk", f"/talk/{chat}", f"/issues/{done}/talk"]


def test_promoted_chat_counts_as_issue(conn):
    iid = _chat(conn, "이슈가 된 대화", _at(minutes=5))
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (iid,))
    conn.execute("UPDATE plain_chat SET promoted_at=? WHERE issue_id=?", (_at(minutes=1), iid))
    assert sp.recent(conn, 3)[0]["sub"] == f"#{iid}"


def test_fields_are_all_open_field_issues_newest_first(conn):
    old = _issue(conn, "[기술지원] 하나", tags="기술지원", created=_at(days=3))
    new = _issue(conn, "[기술지원] 둘", tags="repo:x,기술지원", created=_at(days=5), said=_at(hours=1))
    _issue(conn, "[기술지원] 닫음", tags="기술지원", created=_at(days=1), state="done")
    assert _tos(sp.fields(conn)) == [str(new), str(old)]


def test_often_halves_every_three_days_and_drops_after_fourteen(conn):
    fresh, many, gone = (_issue(conn, t) for t in ("방금 한 번", "지난주 세 번", "보름 전 열 번"))
    _share(conn, fresh, _at(hours=1))
    _share(conn, many, *[_at(days=6)] * 3)                      # 3 × 1/4 = 0.75 < 1
    _share(conn, gone, *[_at(days=15)] * 10)
    assert _tos(sp.often(conn, NOW, 3)) == [str(fresh), str(many)]
    _share(conn, many, *[_at(days=6)] * 2)                      # 5 × 1/4 = 1.25 > 1
    assert _tos(sp.often(conn, NOW, 3)) == [str(many), str(fresh)]
    assert _tos(sp.often(conn, NOW, 1)) == [str(many)]
    assert sp.often(conn, NOW, 0) == []


def test_often_leaves_out_secretary_temp_archived_and_missing(conn):
    for iid in (_issue(conn, "[조수] 관제소", tags="조수"), _issue(conn, "[임시 조수] 잠깐", tags="임시조수"),
                _chat(conn, "보관", _at(days=1), archived=_at(hours=1)), 999999):
        _share(conn, iid, _at(hours=1))
    assert sp.often(conn, NOW, 3) == []


def test_decisions_newest_first_without_deferred_or_answered(conn):
    iid = _issue(conn, "[기술지원] 결정이 있는 일", tags="기술지원")
    a, b = _dec(conn, iid, "먼저 물은 것", _at(hours=3)), _dec(conn, iid, "새로 물은 것", _at(hours=1))
    late = _dec(conn, iid, "미룬 것", _at(minutes=5), deferred=True)
    done = _dec(conn, iid, "답한 것", _at(minutes=1))
    tracker.answer_decision(conn, done["id"], answer="가", by="user")
    got = sp.decisions(conn)
    assert _tos(got) == [f"{iid}.{b['seq']}", f"{iid}.{a['seq']}"]
    assert got[0]["sub"] == f"{iid}.{b['seq']} · 결정이 있는 일" and got[0]["go"] == f"/issues/{iid}/talk#dec-{b['id']}"
    assert f"{iid}.{late['seq']}" in _tos(sp.decisions(conn, deferred=True))


def test_secretary_is_the_one_i_wrote_to_last(conn):
    a = _issue(conn, "[조수] 관제소", tags="조수,repo:a")
    assert sp.secretary(conn)["label"] == "조수에 넣기"
    b = _issue(conn, "[조수] 어디", tags="조수,repo:b", said=_at(hours=2))
    assert (sp.secretary(conn)["to"], sp.secretary(conn)["label"]) == (str(b), "어디 조수에 넣기")
    _say(conn, a, _at(hours=1))
    assert (sp.secretary(conn)["to"], sp.secretary(conn)["go"]) == (str(a), f"/secretary/{a}")
    conn.execute("UPDATE issue SET state='done' WHERE id IN (?,?)", (a, b))
    assert sp.secretary(conn) is None


# ── 한 벌 — 겹침과 줄 수 ─────────────────────────────────────────────────────


def _set(conn, **kw):
    for k, v in kw.items():
        defaults.put(conn, f"share.{k}", str(v))


@pytest.fixture
def full(conn):
    """대화 열, 기술지원 둘, 조수 둘. 돌려주는 것은 `{이름: 번호}`."""
    ids = {f"t{i}": _issue(conn, f"대화 {i}", said=_at(hours=i + 1)) for i in range(10)}
    ids["f0"] = _issue(conn, "[기술지원] 가", tags="기술지원", said=_at(minutes=5))
    ids["f1"] = _issue(conn, "[기술지원] 나", tags="기술지원", said=_at(minutes=6))
    ids["s0"] = _issue(conn, "[조수] 관제소", tags="조수,repo:a", said=_at(minutes=1))
    ids["s1"] = _issue(conn, "[조수] 다른 곳", tags="조수,repo:b", said=_at(minutes=2))
    return ids


def test_first_puts_each_talk_in_one_group_only(conn, full):
    _share(conn, full["f0"], _at(hours=1), _at(hours=2))
    _share(conn, full["t0"], _at(hours=1))
    got = sp.first(conn, NOW)
    assert _tos(got["often"]) == [str(full["f0"]), str(full["t0"])]
    assert _tos(got["fields"]) == [str(full["f1"])]
    assert _tos(got["talks"]) == [str(full["s1"]), str(full["t1"])]          # 합쳐 네 줄(3 + 1). 바닥의 조수는 되풀이하지 않는다
    assert got["sec"]["to"] == str(full["s0"])


@pytest.mark.parametrize("recent,often,shared,want", [(3, 2, 0, 3), (3, 2, 1, 3), (3, 2, 2, 2), (3, 3, 3, 1), (8, 3, 3, 6), (5, 0, 3, 5)])
def test_line_counts_follow_the_settings(conn, full, recent, often, shared, want):
    _set(conn, recent=recent, often=often)
    for i in range(shared):
        _share(conn, full[f"t{i}"], _at(hours=1))
    got = sp.first(conn, NOW)
    assert (len(got["often"]), len(got["talks"])) == (min(often, shared), want)


def test_settings_are_person_numbers_with_factory_values():
    for key, values, factory, out in (("share.recent", (3, 5, 8), 3, "2"), ("share.often", (0, 2, 3), 2, "4")):
        s = defaults.spec(key)
        assert (defaults.choices(key), s.default, s.scope, s.group) == (values, factory, "person", "ui")
        assert not defaults.accepts(key, out)
    assert defaults.spec("share.recent").label == "공유 화면 — 최근 대화 줄 수"
    assert defaults.spec("share.often").label == "공유 화면 — 자주 공유한 곳 줄 수"


# ── 찾기 ────────────────────────────────────────────────────────────────────


def test_find_order(conn):
    done = _issue(conn, "은행 끝난 것", state="done", updated=_at(minutes=1))
    live = _issue(conn, "은행 열린 것", updated=_at(days=2))
    mine = _issue(conn, "은행 내가 말한 것", state="done", said=_at(days=20))
    chat = _chat(conn, "은행 대화", _at(days=30), archived=_at(days=3))
    d = _dec(conn, live, "은행에 묻는다", _at(hours=1), deferred=True)
    tracker.project_create(conn, "bank", "은행 차세대")
    got = sp.find(conn, "은행")
    assert got[0]["k"] == "prj" and _tos(got[1:]) == [f"{live}.{d['seq']}", str(mine), str(chat), str(live), str(done)]
    assert [r["sub"] for r in got[2:4]] == [f"#{mine} · 끝남", "대화 · 보관"]
    got = sp.find(conn, f"#{done}")
    assert _tos(got)[0] == str(done)
    assert _tos(sp.find(conn, f"{live}.{d['seq']}")) == [f"{live}.{d['seq']}"]
    assert _tos(sp.find(conn, "은행 열린")) == [f"{live}.{d['seq']}", str(live)]          # 결정은 이슈 이름으로도 맞는다
    assert sp.find(conn, "없는말") == []


def test_find_caps_at_thirty_and_blank_gives_ten_recents(conn):
    for i in range(35):
        _issue(conn, f"많은 것 {i}", said=_at(hours=i + 1))
    assert len(sp.find(conn, "많은")) == 30
    assert len(sp.find(conn, " ")) == 10


def test_moved_number_folds_into_the_team_number(conn):
    old = _issue(conn, "올린 일", said=_at(hours=1))
    new = _issue(conn, "올린 일")
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    _share(conn, old, _at(hours=1))
    assert _tos(sp.find(conn, "올린 일")) == [str(new)] and _tos(sp.find(conn, str(old)))[0] == str(new)
    assert _tos(sp.recent(conn, 3)) == [str(new)] == _tos(sp.often(conn, NOW, 2))      # 옛 번호에 남은 때와 기록을 새 번호가 잇는다
    assert sp.check(conn, str(old)) == (200, {"ok": False, "why": sp.TALK_SHUT})


def test_find_rows_offer_files_only_where_there_is_a_file_card(conn):
    iid, chat = _issue(conn, "같은 말 이슈"), _chat(conn, "같은 말 대화", _at(days=1))
    d = _dec(conn, iid, "같은 말 결정", _at(hours=1))
    tracker.project_create(conn, "same", "같은 말 <일>")
    html = sp.find_html(sp.find(conn, "같은 말"), "같은 말", NOW)
    assert re.findall(r'data-att="([^"]+)" data-go="([^"]+)"', html) == [("file:p:same", "/projects/same"), (f"file:{iid}", f"/issues/{iid}#files")]
    assert re.findall(r'data-to="([^"]+)"', html) == [f"{iid}.{d['seq']}", str(chat), str(iid)]
    assert "<mark>같은</mark> <mark>말</mark> &lt;일&gt;" in html and "<일>" not in html


# ── 자리 확인과 보낸 기록 ──────────────────────────────────────────────────────


def test_check_says_why_a_place_is_shut(conn):
    iid = _issue(conn, "보통", state="done")
    temp = _issue(conn, "[임시 조수] 끝", tags="임시조수", state="done")
    chat = _chat(conn, "대화", _at(days=1))
    d = _dec(conn, iid, "물음", _at(hours=1))
    addr = f"{iid}.{d['seq']}"
    tracker.project_create(conn, "pk", "프로젝트")
    ok = (200, {"ok": True})
    for to in ("newtalk", "newissue", str(iid), str(chat), addr, f"file:{iid}", "file:p:pk"):
        assert sp.check(conn, to) == ok, to
    tracker.answer_decision(conn, d["id"], answer="가", by="user")
    assert sp.check(conn, addr)[1] == {"ok": False, "why": "방금 답이 나갔다. 다른 곳을 고른다"}
    for to in (str(temp), "999999"):
        assert sp.check(conn, to)[1] == {"ok": False, "why": "끝난 대화라 글을 받지 않는다. 다른 곳을 고른다"}
    for to in ("file:999999", f"file:{chat}", "file:p:없음"):
        assert sp.check(conn, to)[1]["ok"] is False
    for to in ("", "0", "-1", "x", "1.x", "file:", "٣"):
        assert sp.check(conn, to)[0] == 400, to


def test_sent_writes_one_row_and_drops_old_ones(conn):
    iid = _issue(conn, "보낸 곳")
    old = (dt.datetime.now() - dt.timedelta(days=91)).isoformat(timespec="seconds")
    _share(conn, iid, old)
    assert sp.sent(conn, json.dumps({"to": str(iid)}).encode()) == (200, {"ok": True})
    rows = conn.execute("SELECT issue_id, at FROM share_log").fetchall()
    assert len(rows) == 1 and rows[0][0] == iid and rows[0][1] > old
    for body in (b"", b"[]", b"{", b'{"to": 1}', b'{"to": "1.2"}', b'{"to": "999999"}'):
        assert sp.sent(conn, body)[0] == 400, body
    tracker.delete(conn, iid)
    assert conn.execute("SELECT COUNT(*) FROM share_log").fetchone()[0] == 0


# ── 화면과 라우트 ─────────────────────────────────────────────────────────────


def _get(path):
    with LiveConsole() as lc:
        return lc.request("GET", path)


def test_page_shows_only_the_notice_without_script(conn, full):
    code, hdr, html = _get("/app/share")
    assert code == 200 and "no-store" in hdr["cache-control"]
    assert re.findall(r'<main class="sh" data-sh="(\w+)"( hidden)?>', html) == [
        ("noapp", ""), ("pick", " hidden"), ("refused", " hidden"), ("gone", " hidden"), ("sending", " hidden"), ("done", " hidden")]
    assert "관제소 앱에서 여는 화면이다" in html and "첫 화면으로" in html
    assert "<nav" not in html and 'class="drawer"' not in html and "panel-" not in html
    for part in ("share", "secwin", "appbridge", "typing"):
        assert re.search(rf'<script src="/assets/{part}[^"]*\.js"', html), part
    assert "관제소 조수에 넣기" in html and html.count('<button type="button" class="sh-btn pri"') == 1
    assert [html.index(t) for t in ("진행 중인 기술지원", "최근 대화", "새로 시작")] == sorted(
        html.index(t) for t in ("진행 중인 기술지원", "최근 대화", "새로 시작"))


def test_first_list_for_a_new_user_has_no_empty_groups(conn):
    html = sp.render_list(None, NOW)[1]
    assert re.findall(r'<h2 class="sh-gh">([^<]+)', html) == ["새로 시작"]
    assert "대화 찾기" in html and "다른 대화 찾기" not in html
    assert sp.render_page("t", NOW).count('<button type="button" class="sh-btn pri"') == 0


def test_decisions_past_three_wait_behind_a_button(conn):
    iid = _issue(conn, "물음 많은 일")
    for i in range(5):
        _dec(conn, iid, f"물음 {i}", _at(hours=i + 1))
    html = sp.render_list(None, NOW)[1]
    assert len(re.findall(r'data-k="dec"[^>]* data-late hidden>', html)) == 2 and "2건 더 보기" in html


def test_times_are_clock_today_and_date_before():
    assert [sp._when(a, NOW) for a in ("2026-12-23T09:05:00", "2026-12-22T23:59:00", "2025-12-23T09:05:00")] == ["09:05", "12-22", "2025-12-23"]


def test_list_route_tells_first_from_find(conn, full):
    assert "새로 시작" in _get("/app/share/list")[2]
    blank = _get("/app/share/list?q=")[2]
    assert "최근 대화" in blank and "새로 시작" not in blank and "data-att" in blank
    code, _, html = _get("/app/share/list?q=%3Cx%3E")
    assert code == 200 and "「&lt;x&gt;」에 맞는 대화나 결정이 없다" in html and "새로 시작" in html


def test_unreadable_list_keeps_new_buttons(monkeypatch):
    import sqlite3

    def boom(*a, **k):
        raise sqlite3.OperationalError("잠김")
    monkeypatch.setattr(sp.tracker, "connect", boom)
    code, html = sp.render_list(None, NOW)
    assert code == 500 and "목록을 읽지 못했다" in html and 'data-to="newtalk"' in html
    assert "목록을 읽지 못했다" in sp.render_page("t", NOW)


def test_ok_and_sent_routes(conn, monkeypatch):
    iid = _issue(conn, "보낸 곳")
    monkeypatch.setattr(auth, "header_ok", lambda h: h.get("X-Watchdog-Token") == "tk")
    body = json.dumps({"to": str(iid)}).encode()
    with LiveConsole() as lc:
        code, hdr, text = lc.request("GET", f"/app/share/ok?to={iid}")
        assert (code, json.loads(text)) == (200, {"ok": True}) and hdr["content-type"].startswith("application/json")
        assert lc.request("GET", "/app/share/ok")[0] == 400
        assert lc.request("POST", "/app/share/sent", {}, body)[0] == 403
        assert conn.execute("SELECT COUNT(*) FROM share_log").fetchone()[0] == 0
        assert lc.request("POST", "/app/share/sent", {"X-Watchdog-Token": "tk"}, body)[0] == 200
        assert lc.request("GET", "/app/share/file/" + "a" * 32 + "/0")[0] == 404
    assert conn.execute("SELECT issue_id FROM share_log").fetchone()[0] == iid


def test_log_has_no_key_and_no_query(monkeypatch, tmp_path):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    for p in ("/app/share/file/" + "ab" * 16 + "/0?x=1", "/app/share/list?q=%EB%B9%84%EB%B0%80", "/app/share"):
        console._log("GET", p, False, 404)
    text = log.read_text()
    assert "abab" not in text and "q=" not in text and "GET /app/share/file/<key> " in text and "GET /app/share " in text


# ── 사진을 받는 곳(이슈 #20792) ─────────────────────────────────────────────


class _Photos:
    """가짜 `photo_note` — 줄에 이스케이프할 글이 든다."""

    @staticmethod
    def rows(at):
        return [{"to": "meet:m1", "ic": "mic", "t": "<은행> 회의", "sub": "회의록 · M7", "tm": "14:05"}]

    @staticmethod
    def find(q):
        return [{"to": "meet:m1", "ic": "mic", "t": "은행 <회의>", "sub": "회의록 · M7", "tm": "14:05"}]


@pytest.fixture
def photos(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "photo_note", _Photos)


def test_without_a_photo_taker_the_screen_is_as_before(monkeypatch, conn):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "photo_note", raising=False)
    assert sp._pair() == ('<h2 class="sh-gh">새로 시작</h2><div class="sh-new">'
                          f'<button type="button" class="sh-btn" data-to="newtalk" data-go="/talk#new">{ui.icon("add_comment")}새 대화</button>'
                          f'<button type="button" class="sh-btn" data-to="newissue">{ui.icon("note_add")}새 이슈</button></div>')
    assert sp.find_html([], "x", NOW) == '<p class="sh-zero" role="status">「x」에 맞는 대화나 결정이 없다</p>' + sp._pair()
    html = _get("/app/share")[2]
    assert not any(w in html for w in ("data-photo", "photosend", "새 메모", "회의록"))
    assert "회의록" not in _get("/app/share/list?q=x&meet=1")[2]
    assert _get("/app/share/meets?at=2027-01-04T15:00:00")[::2] == (200, "")


def test_with_a_photo_taker_the_memo_waits_hidden_and_the_sender_loads(photos):
    html = _get("/app/share")[2]
    assert '<div id="share" data-token=' in html and " data-photo>" in html
    assert re.search(r'data-to="memo" data-k="memo" hidden>.*?새 메모</button><button[^>]*data-to="newtalk"', html)
    assert html.index('src="/assets/photosend.') < html.index('src="/assets/share.')
    assert "새 메모" in _get("/app/share/list")[2]


def test_meeting_rows_have_no_address_and_are_escaped(photos):
    code, hdr, html = _get("/app/share/meets?at=2027-01-04T15:00:00")
    assert code == 200 and html.startswith('<h2 class="sh-gh">회의</h2><button type="button" class="sh-row" data-to="meet:m1" data-k="meet">')
    assert "&lt;은행&gt; 회의" in html and "<은행>" not in html and "data-go" not in html


def test_found_meetings_stand_after_the_exact_number_only_when_asked(photos, conn):
    iid = _issue(conn, "은행 열린 것", said=_at(days=1))
    d = _dec(conn, iid, "은행에 묻는다", _at(hours=1))
    rows = sp.find(conn, str(iid), _Photos.find(""))
    assert _tos(rows)[:2] == [str(iid), "meet:m1"]
    assert _tos(sp.find(conn, "은행", _Photos.find(""))) == ["meet:m1", f"{iid}.{d['seq']}", str(iid)]
    with_meet, without = _get("/app/share/list?q=%EC%9D%80%ED%96%89&meet=1")[2], _get("/app/share/list?q=%EC%9D%80%ED%96%89")[2]
    assert 'data-to="meet:m1"' in with_meet and "<mark>은행</mark> &lt;회의&gt;" in with_meet and "meet:m1" not in without


def test_nothing_found_names_meeting_records_when_they_were_searched():
    assert "「x」에 맞는 대화나 회의록이 없다" in sp.find_html([], "x", NOW, True, True)
    assert "「x」에 맞는 대화나 결정이 없다" in sp.find_html([], "x", NOW, True, False)

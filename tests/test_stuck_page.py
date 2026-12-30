"""막힌 이슈 화면(`stuck_page`·`console`, 이슈 #20795) — 쪽 `/issues/stuck`, 목록 조각 `/issues/stuck/list`, 알림이 읽는 `/issues/stuck.json`.

무엇이 어느 묶음에 서는지와 까닭 문장은 `tests/test_stucksheet.py` 가 잰다. 여기는 그 답이 화면의 글과 폼으로 옮겨지는 것만 본다. 제목은
지어낸 것만 쓴다."""
import datetime as dt
import json
import re
import time
import urllib.parse

import pytest

import auth
import cache
import flow_view
import issues
import keytable
import sessionlist
import stages
import stuck_page
import stucksheet as ss
import tracker
import ui
from helpers import LiveConsole, new_issue

NOW = dt.datetime(2026, 5, 12, 7, 30)
MENU = [("/issues", "이슈", "sync"), ("/decisions", "결정", "call_split")]


def _ctx(iid, **more):
    """`next_view._launch_btn` 이 읽는 재료 — 진단이 주는 것과 같은 칸이다."""
    opts = {"model": "opus", "effort": "high", "ctx_max": 70, "skip_perms": False, "notify": True, "perm_mode": "", "mode": "do", "round": 2}
    return {"iid": iid, "opts": opts, "rounds": [1], "pf_seen": "unreach", "pick": None, "launch_form": "", **more}


def _item(iid=7, title="베란다 화분 물 주기", why="오늘 09:30 예약이지만 그때 안 뜬다.", behind=(), act=None, ctx=None, href=None):
    return ss.Item(iid, title, href or f"/issues/{iid}", "짧은 까닭", why, behind, act, ctx)


UNDEP = ss.Act("undep", "앞 이슈 빼기", "누르면 예약대로 09:30 에 뜬다", dep=8)
LAUNCH = ss.Act("launch", "띄우기", "누르면 2회차가 뜬다")
MERGE = ss.Act("link", "머지에서 보기", "큐 40 에서 다시 돌리거나 거둔다", "/merge#mq40")


def _draw(me=(), auto=(), asks=0, since="", until=""):
    return stuck_page.render_sheet(ss.Sheet(tuple(me), tuple(auto), asks, since, until), "TOK", NOW)


def _form(html, path):
    """그 주소로 내는 폼 하나의 (여는 태그, {칸: 값}, 속)."""
    (tag, body), = re.findall(rf'(<form [^>]*action="{path}"[^>]*>)(.*?)</form>', html, re.S)
    return tag, dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', body)), body


@pytest.fixture()
def lc():
    with LiveConsole() as c:
        yield c


# ── 낡은 세션 목록 ───────────────────────────────────────────────────────────

def test_an_old_list_is_said_instead_of_now():
    chip = sessionlist.stale_note(300, "")
    h = stuck_page.render_sheet(ss.Sheet((_item(),), (), 0, "", "", chip), "TOK", NOW)
    assert "지금 기준" not in h and "data-sk-old" in h
    assert re.search(r'<p class="sk-sub"><span title="[^"]*목록 갱신이 끝나지 않았다[^"]*">세션 목록 5분 전 값 · 새로고침 중</span> · 내가 풀 것 1 ·', h)
    empty = stuck_page.render_sheet(ss.Sheet((), (), 0, "", "", chip), "TOK", NOW)
    assert "세션 목록 5분 전 값" in empty and "data-sk-old" in empty and stuck_page.NONE in empty


def test_a_fresh_list_says_nothing_about_its_age():
    h = _draw([_item()])
    assert "지금 기준" in h and "data-sk-old" not in h and "세션 목록" not in h
    kept = stuck_page.render_sheet(ss.Sheet((_item(),), (), 0, "", "", sessionlist.KEPT), "TOK", NOW)
    assert "지금 기준" in kept and "data-sk-old" in kept and "data-pending" not in kept      # 비운 뒤 쥔 옛 목록 — 말은 없이 다시 받는다


@pytest.mark.parametrize("old", [True, False])
def test_fragment_says_the_list_was_past_its_limit(lc, conn, monkeypatch, old):
    """만료 직후의 목록은 칩이 없다(60초 전). 그래도 뒤에서 다시 모으는 중이니 화면이 한 번 더 받게 표시한다."""
    monkeypatch.setattr(sessionlist, "list_old", lambda: old)
    monkeypatch.setattr(stuck_page, "_read", lambda: ss.Sheet((_item(),), (), 0, "", ""))
    assert ("data-sk-old" in stuck_page.render_list("TOK")) is old


def test_list_old_reads_the_list_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    assert sessionlist.list_old()
    cache.save("sl-list-0", [[], [], 0])
    assert not sessionlist.list_old()
    real = time.time()
    monkeypatch.setattr(cache.time, "time", lambda: real + sessionlist.LIST_TTL_S + 1)
    assert sessionlist.list_old()


# ── 목록 ─────────────────────────────────────────────────────────────────────

def test_both_groups_stand_with_their_sentences():
    h = _draw([_item(behind=(9, 10, 11))], [_item(12, "창고 선반 달기", "머지에서 졌다. 오늘 18:30 에 세션이 떠서 이어 고친다.", (13,), LAUNCH, _ctx(12))],
              until="2026-05-12T18:30")
    me, auto = h[h.index('aria-label="내가 풀 것"'):h.index('aria-label="저절로 풀릴 것"')], h[h.index('aria-label="저절로 풀릴 것"'):]
    assert "내가 풀 것 <span>1</span>" in me and "#7</b>" in me and "오늘 09:30 예약이지만 그때 안 뜬다." in me
    assert "뒤에서 #9 외 2건이 함께 기다린다" in me and "창고 선반 달기" not in me
    assert "<details" in auto and "<details open" not in auto and "<summary" in auto
    assert "저절로 풀릴 것 <span>1</span>" in auto and "오늘 18:30 까지" in auto and "이어 고친다." in auto
    assert "뒤에서 #13 이 함께 기다린다" in auto
    assert "지금 기준 · 내가 풀 것 1 · 저절로 풀릴 것 1" in h


def test_undep_form_carries_its_fields_and_what_to_say():
    tag, fields, body = _form(_draw([_item(act=UNDEP)]), "/issues/7/dep")
    assert fields == {"token": "TOK", "op": "del", "dep_id": "8", "back": "/issues/stuck"}
    assert 'method="post"' in tag and "앞 이슈 빼기</button>" in body and 'type="submit"' in body
    assert 'data-said="앞 이슈 #8 을 뺐다. 예약대로 09:30 에 뜬다" data-did="앞 이슈 #8 을 뺐다"' in tag and 'data-undone="앞 이슈 #8 을 다시 넣었다"' in tag


def test_launch_form_is_the_issue_heads_own_button():
    h = _draw([_item(act=LAUNCH, ctx=_ctx(7))], [_item(12, act=ss.Act("launch", "지금 띄우기", "누르면 2회차가 뜬다"), ctx=_ctx(12))])
    tag, fields, body = _form(h, "/issues/7/session")
    assert fields["pf_seen"] == "unreach" and fields["back"] == "/issues/stuck" and fields["quick"] == "1" and fields["token"] == "TOK"
    assert "data-launch" in tag and 'data-round="2"' in tag and 'class="btn sm"' in body
    assert "누르면 2회차가 뜬다" in h
    _tag, _fields, body = _form(h, "/issues/12/session")
    assert "ghost" in body and "지금 띄우기" in body           # 저절로 풀릴 것은 약한 단추다


def test_link_acts_and_a_line_without_a_number():
    h = _draw([_item(act=MERGE), _item(None, "w1 에 안 닿는다", "", act=ss.Act("link", "옮길지 고르기", href="/infra/pc"), href="/infra/pc")])
    assert re.search(r'<a class="btn sm" href="/merge#mq40">머지에서 보기</a>', h) and "큐 40 에서 다시 돌리거나 거둔다" in h
    assert "#None" not in h and re.search(r'<a [^>]*href="/infra/pc"[^>]*>w1 에 안 닿는다</a>', h)


def test_unknown_reason_has_only_the_link_to_the_issue():
    h = _draw([_item(why="까닭을 못 읽었다.", act=ss.Act("link", "이슈 열기", href="/issues/7"))])
    assert "<form" not in h and "까닭을 못 읽었다." in h and 'href="/issues/7' in h


def test_the_last_line_is_the_decisions():
    h = _draw([_item(act=MERGE)], asks=6, since="2026-05-11T22:29:03")
    assert h.index("답할 결정 6건") > h.index("머지에서 보기")
    assert "가장 오래된 것은 어제 22:29 부터 기다린다." in h and re.search(r'href="/decisions">답하러 가기</a>', h)
    assert "내가 풀 것 <span>1</span>" in h                    # 결정은 이슈로 세지 않는다
    only = _draw(asks=2)
    assert "답할 결정 2건" in only and "부터 기다린다" not in only and "막힌 이슈가 없다" not in only


def test_an_empty_sheet_is_one_line():
    h = _draw()
    assert "막힌 이슈가 없다" in h and "<section" not in h and "내가 풀 것" not in h


def test_titles_and_reasons_are_escaped():
    h = _draw([_item(title="<b>굵게</b>", why="파일 자리 「<x>」가 없다.", act=UNDEP)])
    assert "<b>굵게" not in h and "&lt;b&gt;굵게" in h and "「&lt;x&gt;」" in h


def test_rows_answer_the_shared_row_keys():
    """j·k 가 걷는 행이고 Enter 는 이슈를 연다 — 첫 `data-nav-main` 이 띄우기 단추면 Enter 가 세션을 띄운다."""
    h = _draw([_item(act=LAUNCH, ctx=_ctx(7))], asks=1)
    rows = h.split("data-nav-item")[1:]
    assert len(rows) == 2 and 'data-key="stuck-7"' in rows[0]
    assert rows[0].index("data-nav-main") < rows[0].index("<form") and re.search(r"<a [^>]*data-nav-main", rows[0])


# ── 주소 ─────────────────────────────────────────────────────────────────────

def test_page_stands_without_waiting_for_the_sheet(lc, conn, monkeypatch):
    monkeypatch.setattr(ss, "sheet", lambda *a, **k: pytest.fail("쪽은 목록을 기다리지 않는다"))
    code, h = lc.get("/issues/stuck")
    assert code == 200 and "<title>관제소 · 막힌 이슈</title>" in h and 'data-frag="/issues/stuck/list"' in h
    assert ui.STUCK_JS_URL in h and ui.STUCK_CSS_URL in h
    assert 'data-fresh="issues decisions perms"' in re.search(r"<body[^>]*>", h)[0]         # 다른 화면에서 바꾼 것을 듣는다
    assert re.search(r'<div data-sk-list="/issues/stuck/list"><div class="card frag-wait"', h)    # 스크립트가 이 자리만 다시 받는다


def test_the_open_group_does_not_hold_the_list_back():
    """폼 든 접이가 펴져 있으면 `web/fresh.js` 가 바쁜 화면으로 보고 다시 받지 않는다 — 스크립트가 편 채로 되살리니 막을 까닭이 없다."""
    assert "<details data-fresh-ok>" in _draw(auto=[_item(12, act=LAUNCH, ctx=_ctx(12))])


def test_fragment_draws_the_real_sheet(lc, conn, monkeypatch):
    monkeypatch.setattr(ss, "_rows", lambda c, now: ({g: [] for g in ("me", "resv", "fresh", "run")}, set(), ""))
    a, b = new_issue(conn, "뒤 이슈"), new_issue(conn, "앞 이슈")
    row = _item(a, "뒤 이슈", act=UNDEP._replace(dep=b))
    monkeypatch.setattr(ss, "sheet", lambda c, now=None: ss.Sheet((row,), (), 0, "", ""))
    assert tracker.add_dep(conn, a, b) is None
    code, h = lc.get("/issues/stuck/list")
    assert code == 200 and "<html" not in h and h.startswith('<div class="sk"')
    _tag, fields, _body = _form(h, f"/issues/{a}/dep")
    code, _loc = _post(lc, f"/issues/{a}/dep", fields)
    assert code == 302 and tracker.open_blockers_map(conn, [a]).get(a, []) == []             # 그린 폼이 정말 선행을 뺀다
    code, _loc = _post(lc, f"/issues/{a}/dep", {**fields, "op": "add"})
    assert code == 302 and tracker.open_blockers_map(conn, [a])[a] == [b]


def _post(lc, path, fields):
    import http.client
    c = http.client.HTTPConnection(lc.base.removeprefix("http://"), timeout=10)
    c.request("POST", path, urllib.parse.urlencode({**fields, "token": auth.page_token()}), {"Content-Type": "application/x-www-form-urlencoded"})
    r = c.getresponse()
    r.read()
    return r.status, r.getheader("Location")


def test_unread_offers_to_read_again(lc, conn, monkeypatch):
    def unread(*_a, **_k):
        raise ss.Unread("세션 목록이 아직 없다(pending)")
    monkeypatch.setattr(ss, "sheet", unread)
    code, h = lc.get("/issues/stuck/list")
    assert code == 200 and "세션 상태를 아직 못 읽었다" in h and "다시 읽기</a>" in h and "막힌 이슈가 없다" not in h
    monkeypatch.setattr(stuck_page, "_fresh_list", lambda: True)
    code, body = lc.get("/issues/stuck.json")
    assert code == 503 and json.loads(body)["error"].startswith("세션 목록이 아직 없다")


def test_a_broken_sheet_is_not_an_empty_one(lc, conn, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("고장")
    monkeypatch.setattr(ss, "sheet", broken)
    code, h = lc.get("/issues/stuck/list")
    assert code == 200 and "막힌 이슈를 못 읽었다" in h and "다시 읽기</a>" in h and "막힌 이슈가 없다" not in h
    monkeypatch.setattr(stuck_page, "_fresh_list", lambda: True)
    code, body = lc.get("/issues/stuck.json")
    assert code == 500 and json.loads(body)["error"]


def test_json_is_what_the_notice_reads(lc, conn, monkeypatch):
    monkeypatch.setattr(ss, "sheet", lambda *a, **k: ss.Sheet((_item(),), (_item(12),), 3, "", ""))
    monkeypatch.setattr(stuck_page, "_fresh_list", lambda: True)
    code, body = lc.get("/issues/stuck.json")
    assert code == 200 and json.loads(body) == {"me": [{"iid": 7, "short": "짧은 까닭"}], "asks": 3, "auto": 1}


# ── 아침에 묻는 때의 목록 ────────────────────────────────────────────────────

class Lists:
    """세션 목록 캐시의 대역 — 시계는 `sleep` 이 밀고, 모으기 하나는 `took` 초 걸린다."""

    def __init__(self, started, running=None, took=3.0, fails=False):
        self.now, self.at, self.run, self.took, self.fails = 1000.0, started, running, took, fails
        self.kicks, self.broke = [], False

    def clock(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.run is not None and self.now >= self.run + self.took:
            self.at, self.broke, self.run = (self.at if self.fails else self.run), self.fails, None

    def started(self):
        return self.at

    def busy(self):
        return self.run is not None

    def failed(self):
        return self.broke

    def refresh(self):
        self.kicks.append(self.now)
        self.run = self.now if self.run is None else self.run

    def wait(self):
        return stuck_page._fresh_list(self, clock=self.clock, sleep=self.sleep)


@pytest.mark.parametrize("started", [None, 0.0, 999.0])
def test_the_notice_never_judges_on_an_old_list(started):
    """밤새 아무도 안 열었으면 목록이 몇 시간 전 것이거나 없다 — 물은 뒤에 모으기 시작한 것만 쓴다."""
    x = Lists(started)
    assert x.wait() and x.at >= 1000.0 and x.kicks == [1000.0]


def test_a_collection_already_running_started_too_early():
    x = Lists(500.0, running=998.0)
    assert x.wait() and x.at > 1000.0 and len(x.kicks) == 1 and x.kicks[0] >= 1001.0


@pytest.mark.parametrize("lists", [Lists(500.0, took=60.0), Lists(500.0, running=999.0, took=29.0)])
def test_no_fresh_list_in_time(lists):
    assert not lists.wait() and 30.0 <= lists.now - 1000.0 < 31.0          # tick 의 60초 안에서 판정할 몫을 남긴다


def test_a_slow_collection_is_worth_waiting_for():
    assert Lists(500.0, took=25.0).wait()          # 바쁠 때의 모으기


def test_a_failed_collection_is_not_asked_again_and_again():
    x = Lists(500.0, fails=True)
    assert not x.wait() and len(x.kicks) == 1 and x.now - 1000.0 < 4.0


def test_json_is_503_without_a_fresh_list_and_the_fragment_does_not_wait(lc, conn, monkeypatch):
    monkeypatch.setattr(stuck_page, "_fresh_list", lambda: False)
    monkeypatch.setattr(ss, "sheet", lambda *a, **k: ss.Sheet((_item(),), (), 0, "", ""))
    code, body = lc.get("/issues/stuck.json")
    assert code == 503 and "세션 목록" in json.loads(body)["error"]
    assert "베란다 화분" in lc.get("/issues/stuck/list")[1]


def test_waiting_holds_nothing_others_need(lc, conn, monkeypatch):
    """기다리는 동안 DB 를 안 열고, 다른 요청이 답을 받고 쓰기도 된다."""
    import threading
    waiting, go, opened, got = threading.Event(), threading.Event(), [], []

    def wait():
        waiting.set()
        return go.wait(20)
    real = tracker.connect
    monkeypatch.setattr(stuck_page, "_fresh_list", wait)
    monkeypatch.setattr(stuck_page, "_read", lambda: opened.append(go.is_set()) or ss.Sheet((), (), 0, "", ""))
    t = threading.Thread(target=lambda: got.append(lc.get("/issues/stuck.json")))
    t.start()
    try:
        assert waiting.wait(20) and not opened
        assert lc.get("/issues/stuck")[0] == 200
        c = real()
        assert new_issue(c, "기다리는 사이 만든 이슈")
        c.close()
        assert not got
    finally:
        go.set()
        t.join(20)
    assert got[0][0] == 200 and opened == [True]


def test_near_addresses_are_not_this_screen(lc, conn):
    assert lc.get("/issues/stuckx")[0] == 404 and lc.get("/issues/stuck/x")[0] == 404


# ── 닿는 길 ──────────────────────────────────────────────────────────────────

def test_more_menu_and_here_cells_lead_to_it():
    for view in ("turn", "made", "chains"):
        assert re.search(r'<a class="mi" href="/issues/stuck"[^>]*>막힌 이슈</a>', flow_view.toolbar(view)), view
    for tab in ("work", "mine", "done"):
        acts = flow_view.view_acts("turn", "", tab=tab)
        assert ("막힌 이슈", "/issues/stuck") in [(a[1], a[3]) for a in acts]
        ui._check_acts(acts)                                  # 여덟 칸을 안 넘고 아이콘이 안 겹친다


def test_stage_and_back():
    s = stages.of("/issues/stuck", MENU)
    assert (s.level, s.parent, s.kind, s.name) == (2, "/issues", "stuck", "막힌 이슈")
    assert issues.safe_back("/issues/stuck") == "/issues/stuck"


def test_key_list_names_the_way_to_the_button():
    (k,) = [k for k in keytable.ROWS if k.where == "막힌 이슈"]
    assert k.keys == ("Tab",) and k.when == ".sk-r"

"""할 일 한 화면(`/todos`, 이슈 #2145)의 조각 `GET /todos/next?part=top|rep` — 다섯 갈래(답 기다림·머지 실패·멈춤·
계정·안 본 리포트)와 머지 큐 정지 행. 재료는 `next_action.collect` 를 고정 재료로 바꿔 넣는다(`tests/test_next_view.py`
픽스처 관용)."""
import json
import re
import sqlite3
import threading
import time

import pytest

import console
import next_action as na
import next_view as nv
import recent
import todos
import tracker
from helpers import LiveConsole
from test_flow import NOW
from test_next_view import _ask, _fail, _rep, _stall

TOKEN = "todos-frag-token"


@pytest.fixture(autouse=True)
def _fresh():
    todos._FRAG.clear()
    yield
    todos._FRAG.clear()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


class _Clock:
    """`time.monotonic` 대역 — 조각의 2초 재사용·15분 수명을 손으로 넘긴다."""
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "monotonic", c)
    return c


def _facts(hits=(), loose=(), sess="ok"):
    by = {}
    for h in hits:
        by.setdefault(h["iid"], []).append(h)
    return {"hits": by, "loose": list(loose), "sess": sess, "at": NOW, "note": ""}


def _acct(name="claude_fin_02"):
    return {"kind": "acct", "iid": None, "name": name, "href": "/infra/claude"}


def _feed(monkeypatch, facts):
    calls = []

    def collect(conn, **kw):
        calls.append(kw)
        if isinstance(facts, Exception):
            raise facts
        return facts
    monkeypatch.setattr(na, "collect", collect)
    return calls


def _counts(h):
    m = re.search(r"data-counts='([^']*)'", h)
    return json.loads(m.group(1))


def _row(h, key):
    at = h.index(f'data-key="{key}"')
    start = h.rindex("<div", 0, at)
    nxt = h.find('<div class="rp-row rp-2 td-row"', at)
    return h[start:nxt if nxt >= 0 else len(h)]


# ── 위 자리 ─────────────────────────────────────────────────────────────────

def test_fragment_top_kinds_and_counts(monkeypatch, clock):
    _feed(monkeypatch, _facts([_ask(1318), _fail(1320)], [_acct()]))
    h = todos.render_fragment("T", part="top")
    assert h.startswith('<div class="td-frag" data-part="top" data-src="/todos/next?part=top"')
    assert 'id="td-ask"' in h and 'id="td-fail"' in h and 'id="td-acct"' in h
    assert 'id="td-stall"' not in h and 'id="td-rep"' not in h          # 0건 묶음은 없다, 안 본 리포트는 아래 자리
    assert _counts(h) == {"ask": 1, "fail": 1, "stall": 0, "acct": 1, "rep": 0}
    assert "data-refetch" not in h
    assert h.index('id="td-ask"') < h.index('id="td-fail"') < h.index('id="td-acct"')


def test_fragment_ask_row_material(monkeypatch, clock):
    _feed(monkeypatch, _facts([_ask(1318), _ask(1261, "reply", q="", word="세션 물음")]))
    h = todos.render_fragment("T", part="top")
    row = _row(h, "ask-1318")
    assert "<b>「4회차 감사 표의 제안 75건 등록 여부」</b> 이슈 1318" in row           # 물은 말이 앞머리(판단 25)
    assert 'href="/issues/1318#idec"' in row and "call_split" in row and "16분째" in row
    assert 'class="rp-info"' in row and "결정 1건 · 16분째 · 세션 abcd1234" in row
    row = _row(h, "ask-1261")
    assert "<b>세션 물음</b> 이슈 1261" in row and "terminal" not in row and 'target="_blank"' not in row
    assert 'href="/issues/1261"' in row and "열기" in row           # 웹 터미널 「답하기」 대신 세션을 보는 화면(#2395)
    assert "세션 물음·권한 요청·결정 — 답해야 세션이 간다" in h


def test_fragment_pending_never_empty(monkeypatch, clock):
    _feed(monkeypatch, _facts(sess="pending"))
    h = todos.render_fragment("T", part="top")
    assert 'data-refetch="/todos/next?part=top"' in h
    assert "세션 상태를 모으는 중 — 답 기다림·멈춤은 몇 초 뒤 이 자리에 선다" in h
    assert 'data-giveup="세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다"' in h
    c = _counts(h)
    assert c["ask"] is None and c["stall"] is None and c["fail"] == 0


def test_fragment_rep_actions(monkeypatch, clock):
    _feed(monkeypatch, _facts([_rep(1315, rid=1207)]))
    h = todos.render_fragment("T", part="rep")
    assert h.startswith('<div class="td-frag" data-part="rep" data-src="/todos/next?part=rep"')
    assert 'id="td-rep"' in h and 'id="td-ask"' not in h
    row = _row(h, "rep-1315")
    assert 'href="/issues/1315/report/1207"' in row and "리포트 열기" in row
    assert 'data-sw="seen"' in row and 'data-swipe-l="seen"' in row
    assert 'action="/issues/1315/seen"' in row and 'name="back" value="todos"' in row
    assert "<b>1차 구현</b> 판정 한 문장" in row
    assert row.index("봤음") < row.index("리포트 열기")                      # 보조 왼쪽, 주 동작 맨 오른쪽(판단 11)
    assert "최근 24시간 리포트 가운데 그 뒤로 이슈를 안 연 것 — 새것 먼저" in h


def test_fragment_rep_empty_is_bare_root(monkeypatch, clock):
    _feed(monkeypatch, _facts([_ask(1)]))
    h = todos.render_fragment("T", part="rep")
    assert h == '<div class="td-frag" data-part="rep" data-src="/todos/next?part=rep"></div>'


def test_fragment_merge_halt_row(monkeypatch, clock):
    _feed(monkeypatch, _facts([_fail(1320)]))
    monkeypatch.setattr(recent, "merge_signal", lambda conn: (0, ["claude"]))
    h = todos.render_fragment("T", part="top")
    assert "<b>머지 큐 정지</b> claude" in h and 'href="/merge"' in h
    sec = h[h.index('id="td-fail"'):]
    assert sec.index("머지 큐 정지") < sec.index('data-key="fail-1320"')       # 정지 행이 맨 위
    assert _counts(h)["fail"] == 1                                              # 정지 행은 수에 넣지 않는다
    assert 'data-halt="claude"' in h


def test_fragment_halt_without_failures_still_draws_group(monkeypatch, clock):
    _feed(monkeypatch, _facts())
    monkeypatch.setattr(recent, "merge_signal", lambda conn: (0, ["claude", "edgesquare"]))
    h = todos.render_fragment("T", part="top")
    assert 'id="td-fail"' in h and "<b>머지 큐 정지</b> claude · edgesquare" in h
    assert _counts(h)["fail"] == 0


def test_fragment_actions_back_to_todos(monkeypatch, clock):
    monkeypatch.setattr(nv.gatelog, "exists", lambda rid: True)
    _feed(monkeypatch, _facts([_fail(1320), _stall(890, "cut"), _stall(893, "next", 180)]))
    h = todos.render_fragment("T", part="top")
    row = _row(h, "fail-1320")
    retry = row[row.index('action="/merge/1074/retry"'):]
    assert 'name="back" value="todos"' in retry[:retry.index("</form>")]
    dismiss = row[row.index('action="/merge/1074/dismiss"'):]
    assert 'name="back" value="todos"' in dismiss[:dismiss.index("</form>")]
    assert 'href="/merge/1074/log"' in row
    row = _row(h, "stall-890")
    assert 'action="/sessions/launch"' in row and 'name="back" value="todos"' in row
    assert 'action="/issues/890/archive"' in row and 'name="back" value="/todos"' in row     # 이슈 폼은 경로 back
    assert 'value="/"' not in row                                                         # 옛 「지금」 화면(`/`)으로 안 간다
    assert 'data-swipe-l="archive"' in row and 'data-swipe-r="resume"' in row
    assert row.count('data-sw="archive"') == 1 and row.count('data-sw="resume"') == 1
    row = _row(h, "stall-893")
    assert row.count('action="/issues/893/state"') == 2 and 'data-swipe-l="park"' in row


def test_fragment_stale_and_expired(monkeypatch, clock):
    _feed(monkeypatch, _facts([_ask(1318)], [_acct()]))
    first = todos.render_fragment("T", part="top")
    assert 'data-key="ask-1318"' in first and "nx-stale" not in first
    clock.t += 3                                                   # 2초 재사용을 넘긴다
    _feed(monkeypatch, sqlite3.OperationalError("database is locked"))
    h = todos.render_fragment("T", part="top")
    assert "nx-stale" in h and 'data-key="ask-1318"' in h and 'data-refetch="/todos/next?part=top"' in h
    assert "답 기다림·머지 실패·멈춤·계정·안 본 리포트를 새로 읽지 못했다. 그 다섯은 15:00 에 읽은 값이다" in h
    assert 'title="OperationalError: database is locked"' in h
    rep = todos.render_fragment("T", part="rep")
    assert 'data-refetch="/todos/next?part=rep"' in rep
    clock.t += 16 * 60
    h = todos.render_fragment("T", part="top")
    assert 'class="alert"' in h and 'data-key="ask-1318"' not in h and "nx-stale" not in h
    assert 'data-refetch="/todos/next?part=top"' in h and "database is locked" in h


def test_fragment_reuses_collect_for_two_seconds(monkeypatch, clock):
    calls = _feed(monkeypatch, _facts([_rep(1315)]))
    todos.render_fragment("T", part="top")
    todos.render_fragment("T", part="rep")
    assert len(calls) == 1                                        # 두 자리가 한 번 모은 것을 나눠 쓴다
    clock.t += 2.5
    todos.render_fragment("T", part="rep")
    assert len(calls) == 2


def test_fragment_deferred_decisions_footer(monkeypatch, clock, conn):
    iid = tracker.create(conn, "분류", size="S")
    did = tracker.add_decision(conn, iid, title="1단계 분류 검토", body="본문", options=["가", "나"])
    conn.execute("UPDATE issue_decision SET deferred_at='2026-10-14T10:00:00' WHERE id=?", (did,))
    conn.commit()
    _feed(monkeypatch, _facts([_ask(1318)]))
    h = todos.render_fragment("T", part="top")
    foot = h[h.index('id="td-ask"'):]
    assert '밀어 둔 결정 <span class="num">1</span>건' in foot and "「1단계 분류 검토」" in foot
    assert f'href="/decisions?d={did}"' in foot and "수에 넣지 않는다" in foot


def _dfr(h):
    m = re.search(r"data-dfr='([^']*)'", h)
    return json.loads(m.group(1)) if m else None


def test_fragment_deferred_footer_keeps_decision_of_issue_not_drawn_as_ask(monkeypatch, clock, conn):
    """답 기다림 행에 서지 않은 이슈의 밀어 둔 결정은 종전대로 끝 줄과 접어 둠 목록(`data-dfr`)에 남는다(판단 14)."""
    iid = tracker.create(conn, "분류", size="S")
    did = tracker.add_decision(conn, iid, title="1단계 분류 검토", body="본문", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    _feed(monkeypatch, _facts([_ask(1318)]))
    h = todos.render_fragment("T", part="top")
    assert _dfr(h) == [did]


def _give(h):
    m = re.search(r"data-give='([^']*)'", h.split(">", 1)[0])
    return m and json.loads(m.group(1))


def test_fragment_top_carries_the_delegate_ids(monkeypatch, clock, conn):
    """위 조각의 뿌리가 맡길 거리에 선 이슈를 싣는다(이슈 #20619) — 「지금」 갈래에 든 이슈는 그 화면에 없으니 빠지고, 상위가 열린 하위도 없다.
    세션 경계는 이 조각이 모은 흐름의 것을 쓴다(흐름을 또 모으지 않는다)."""
    import flow
    monkeypatch.setattr(flow, "collect", lambda *a, **k: 1 / 0)
    a, b = tracker.create(conn, "맡길 것", size="S"), tracker.create(conn, "도는 것", size="S")
    tracker.create(conn, "하위", size="S", parent_id=a)
    _feed(monkeypatch, {**_facts(), "now_of": {b: "run"}})
    assert _give(todos.render_fragment("T", part="top")) == [a]
    assert _give(todos.render_fragment("T", part="rep")) is None


def test_fragment_stands_without_the_delegate_ids(monkeypatch, clock):
    """맡길 거리를 못 세도 다섯 갈래는 선다 — 뿌리에 목록이 없으면 스크립트는 수 없는 링크를 둔다."""
    import delegate_model
    monkeypatch.setattr(delegate_model, "shown_ids", lambda *a, **k: 1 / 0)
    _feed(monkeypatch, _facts([_ask(1318)]))
    h = todos.render_fragment("T", part="top")
    assert _give(h) is None and 'data-key="ask-1318"' in h and "data-refetch" not in h


@pytest.fixture
def real_collect(monkeypatch):
    """진짜 `next_action.collect` 길 — 세션 목록은 빈 채로 다 모았다(ok), 머지 큐 기준 확인은 끈다."""
    import merge_queue
    import sessionlist
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    merge_queue._IN_BASE_MEMO.clear()


def test_fragment_deferred_only_issue_is_a_footer_not_an_ask_row(real_collect, clock, conn):
    """밀어 둔 결정만 열린 이슈(#1745 꼴)는 옛 「지금」 카드처럼 답 기다림 행으로 서지 않는다 — 밀어 둔 결정이 16일째 맨 위를
    가렸다. 그 결정은 접어 둠(골격 링크가 읽는 data-dfr)에 남는다."""
    iid = tracker.create(conn, "분류", size="S")
    did = tracker.add_decision(conn, iid, title="1단계 분류 검토", body="본문", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    h = todos.render_fragment("T", part="top")
    assert _counts(h)["ask"] == 0 and f'data-key="ask-{iid}"' not in h
    assert _dfr(h) == [did]                       # 다른 답 기다림 행이 있을 때의 끝 줄은 아래 시험이 본다


def test_fragment_collects_the_flow_once(real_collect, clock, conn, monkeypatch):
    """진짜 길 — 조각 하나가 흐름을 한 번만 모으고, 실은 목록은 맡길 거리 화면과 같다(이슈 #20619)."""
    import delegate_model
    import flow
    a = tracker.create(conn, "맡길 것", size="S")
    tracker.create(conn, "하위", size="S", parent_id=a)
    real, calls = flow.collect, []
    monkeypatch.setattr(flow, "collect", lambda *x, **k: calls.append(1) or real(*x, **k))
    got = _give(todos.render_fragment("T", part="top"))
    assert len(calls) == 1 and got == sorted(delegate_model.shown_ids(conn)) == [a]


def test_fragment_open_plus_deferred_on_one_issue_stays_one_ask_row(real_collect, clock, conn):
    iid = tracker.create(conn, "둘 달린 이슈", size="S")
    tracker.add_decision(conn, iid, title="지금 고를 것", body="b", options=["가", "나"])
    did = tracker.add_decision(conn, iid, title="밀어 둔 것", body="b", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    h = todos.render_fragment("T", part="top")
    assert _counts(h)["ask"] == 1 and len(re.findall(r'<div class="rp-row rp-2 td-row"[^>]*data-kind="ask"', h)) == 1 and f'data-key="ask-{iid}"' in h
    assert "밀어 둔 결정" not in h and _dfr(h) == []


def test_fragment_deferred_on_issue_outside_ask_rows_stays_in_footer(real_collect, clock, conn):
    """답 기다림 행이 아닌 이슈(흐름 밖 아이디어)의 밀어 둔 결정은 끝 줄과 접어 둠에 남는다 — 다른 이슈가 답 기다림 행이다."""
    a = tracker.create(conn, "답할 이슈", size="S")
    tracker.add_decision(conn, a, title="고를 것", body="b", options=["가", "나"])
    idea = tracker.create(conn, "아이디어", kind="idea")
    did = tracker.add_decision(conn, idea, title="나중에 볼 것", body="b", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    h = todos.render_fragment("T", part="top")
    assert _counts(h)["ask"] == 1 and f'data-key="ask-{a}"' in h and f'data-key="ask-{idea}"' not in h
    foot = h[h.index('id="td-ask"'):]
    assert '밀어 둔 결정 <span class="num">1</span>건' in foot and "「나중에 볼 것」" in foot
    assert _dfr(h) == [did]


def test_fragment_stall_time_title_follows_source(monkeypatch, clock):
    """멈춤 행 시간 칸 title 은 기준 시각의 출처를 따른다 — 세션 기록이 없으면(`stall_src="issue"`) 이슈 마지막 변경이다."""
    s = _stall(890, "cut")
    i = _stall(891, None, 3 * 1440)
    i["row"].update(stall_src="issue", stall_at="2026-10-11T08:30:00")
    _feed(monkeypatch, _facts([s, i]))
    h = todos.render_fragment("T", part="top")
    assert 'title="마지막 세션 10-02 09:00"' in _row(h, "stall-890")
    row = _row(h, "stall-891")
    assert 'title="이슈 마지막 변경 10-11 08:30"' in row and "마지막 세션" not in row


def test_fragment_session_failed_refetches_with_giveup(monkeypatch, clock):
    """세션 상태를 못 읽었으면(failed) 빈 화면이 아니라 경고 줄이고, 다시 받는다(룰링 R8 · 시안 12절 3)."""
    _feed(monkeypatch, _facts([_fail(1320)], sess="failed"))
    h = todos.render_fragment("T", part="top")
    assert 'data-refetch="/todos/next?part=top"' in h
    assert 'data-giveup="세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다"' in h
    assert "세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다 — 몇 초 뒤 다시 읽는다" in h
    assert 'id="td-ask"' in h and "세는 중" in h and 'data-key="fail-1320"' in h
    c = _counts(h)
    assert c["ask"] is None and c["stall"] is None


def test_fragment_issue_with_failure_and_ask_stands_in_fail_row(monkeypatch, clock):
    """머지 실패와 답 기다림이 함께 걸린 이슈는 머지 실패 행에 선다(#2349 답 2349.2 의 3 — 머지 실패가 앞 갈래).
    답 기다림은 그 행의 「그 밖에」로 가고, 머지 실패 수는 행 수와 같아 「앞 갈래 행에 함께」 줄이 없다."""
    _feed(monkeypatch, _facts([_ask(1318), _fail(1318)]))
    h = todos.render_fragment("T", part="top")
    assert _counts(h)["fail"] == 1 and 'data-key="fail-1318"' in h and 'data-key="ask-1318"' not in h
    sec = h[h.index('id="td-fail"'):]
    assert '<span class="td-n num">1</span>' in sec
    assert "앞 갈래 행에 함께 있다" not in h
    assert "<dd>답 기다림</dd>" in _row(h, "fail-1318")


def test_fragment_fail_count_matches_fail_rows_under_new_order(monkeypatch, clock):
    _feed(monkeypatch, _facts([_ask(1318), _fail(1318), _fail(1320)]))
    h = todos.render_fragment("T", part="top")
    sec = h[h.index('id="td-fail"'):]
    assert '<span class="td-n num">2</span>' in sec
    assert 'data-key="fail-1318"' in sec and 'data-key="fail-1320"' in sec
    assert "앞 갈래 행에 함께 있다" not in h


def test_fragment_no_line_when_rows_match_count(monkeypatch, clock):
    _feed(monkeypatch, _facts([_fail(1320)]))
    h = todos.render_fragment("T", part="top")
    assert "앞 갈래 행에 함께 있다" not in h


def test_fragment_concurrent_parts_gather_once(monkeypatch):
    """두 자리(top·rep)가 동시에 와도 한 번만 모은다 — 콘솔은 스레드 서버다."""
    calls = []
    facts = _facts([_ask(1318), _rep(1315)])

    def slow_gather(kw, now):
        calls.append(1)
        time.sleep(0.3)
        return {"card": na.card(facts), "halted": [], "deferred": []}
    monkeypatch.setattr(todos, "_gather", slow_gather)
    out = {}

    def run(part):
        out[part] = todos.render_fragment("T", part=part)
    ts = [threading.Thread(target=run, args=(p,)) for p in ("top", "rep")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(calls) == 1
    assert 'data-key="ask-1318"' in out["top"] and 'data-key="rep-1315"' in out["rep"]


def test_fragment_loose_session_link_escaped(monkeypatch, clock):
    _feed(monkeypatch, _facts([], [_ask(None, "reply", bg="", bg8='x"<y', dec_iid=None, q="")]))
    h = todos.render_fragment("T", part="top")
    assert 'href="/sessions?s=x&quot;&lt;y"' in h and 'x"<y' not in h


# ── 라우트 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def test_fragment_route_parts(lc):
    code, body = lc.get("/todos/next?part=rep")
    assert code == 200 and body.lstrip().startswith('<div class="td-frag" data-part="rep"')
    code, body = lc.get("/todos/next?part=zzz")
    assert code == 200 and body.lstrip().startswith('<div class="td-frag" data-part="top"')

"""「지금」 손댈 것 절(이슈 #2349 Task 6, 설계 #2280 판단 5·6·8·21~23·27·30~35·40·43·47·49·50·55·56·60·69·72~74·76) —
갈래 여덟의 행·꼬리·판 줄, 머리 수·기준 시각 단추, 갈래마다 처음 3행과 「더 보기」, 결정 행의 판, 밀어 둔 결정 접힘,
빈·모으는 중·못 읽음. 재료 `m` 은 손으로 지은 dict(`next_action.decide` 결과 꼴)다 — `gather` 는 DB 로 한 번 잰다."""
import re

import pytest

import config
import gatelog
import icon_scan
import next_action as na
import now_list
import now_model
import sessionlist
import tracker
from test_decision_panel import SEED, _row
from test_flow import NOW

ISSUE7 = {"id": 7, "title": "빌드 확인 화면", "tags": ""}


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(gatelog, "exists", lambda rid: False)


def _d(hit):
    d = na.decide([hit])
    d["iid"] = hit.get("iid")
    return d


def _warn(seq=0, text="머지 큐 정지 — claude", href="/merge"):
    return {"kind": "warn", "iid": None, "text": text, "href": href, "seq": seq}


def _fail(iid, **kw):
    h = {"kind": "fail", "iid": iid, "title": f"이슈 {iid}", "rid": 1074, "repo": "claude", "repo_label": "claude",
         "base": "main", "branch": "worktree-i1318", "at": "2026-10-14T13:21:00", "detail": "게이트 종료코드 1",
         "closed": False, "wait_min": 99, "in_base": False}
    h.update(kw)
    return h


def _stall(iid, stall="cut", stall_min=12 * 1440):
    r = {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": "abcd1234",
         "stall_min": stall_min, "stall_src": "round", "stall_at": "2026-10-02T09:00:00", "member_ids": [iid]}
    return {"kind": "stall", "iid": iid, "title": r["title"], "wait_min": stall_min, "row": r}


def _ask(iid, act="answer", **kw):
    h = {"kind": "ask", "iid": iid, "title": f"이슈 {iid}", "free": False, "bg": "abcd1234", "bg8": "abcd1234",
         "act": act, "dec_iid": iid if act == "answer" else None, "word": "결정 1건" if act == "answer" else "세션 물음",
         "wait_min": 16, "q": "", "also": [], "row": {"session": {"group": "wait"}}}
    h.update(kw)
    return h


def _appr(iid, rid=88):
    return {"kind": "appr", "iid": iid, "title": f"이슈 {iid}", "rid": rid, "repo_label": "claude",
            "at": "2026-10-14T09:05:00", "wait_min": 30}


def _acct(name="claude_fin_02", why="relogin", p5=None, p7=None, switch_href=""):
    return {"kind": "acct", "iid": None, "name": name, "href": "/infra/claude", "why": why, "p5": p5, "p7": p7,
            "switch_href": switch_href}


def _rep(iid, rid=50):
    return {"kind": "rep", "iid": iid, "title": f"이슈 {iid}", "rid": rid, "rtitle": "1차 구현", "verdict": "",
            "at": "2026-10-14T13:10:00", "closed": False}


def _m(hits=(), *, sess="ok", dec=None, deferred=(), chains=None):
    rows = {k: [] for k in na.LANES}
    for h in hits:
        rows[h["kind"]].append(_d(h))
    known = sess == "ok"
    counts = {k: (len(rows[k]) if known or k not in na.SESSION_KINDS else None) for k in na.LANES}
    card = {"rows": rows, "counts": counts, "sess": sess, "at": NOW, "note": ""}
    return {"card": card, "dec": dec or {}, "deferred": list(deferred), "chains": chains or {}, "at": NOW}


def _dec(iid=7, rows=None, live=True, wait_tag=False):
    return {iid: {"rows": rows if rows is not None else [_row(SEED)], "issue": dict(ISSUE7, id=iid), "prior": {},
                  "live": live, "wait_tag": wait_tag}}


def _render(m, **kw):
    kw.setdefault("token", "T")
    return now_list.render(m, **kw)


def _rows(h):
    """행마다 (여는 태그, 행 html) — 다음 `.rp-row` 앞까지."""
    starts = [m.start() for m in re.finditer(r'<div class="rp-row ', h)]
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(h)
        out.append((h[s:h.index(">", s) + 1], h[s:e]))
    return out


def _strip_hidden(row):
    """행 html 에서 숨은 `.rp-acts`·`.rp-info` 를 걷는다(그 둘은 판의 몫이다)."""
    row = re.sub(r'<div hidden><form[^>]*data-sw="resume".*?</form></div>', "", row, flags=re.S)      # 오른쪽 밀기가 보낼 폼
    for cls in ("rp-acts", "rp-info"):
        while f'<div class="{cls}" hidden>' in row:
            s = row.index(f'<div class="{cls}" hidden>')
            depth, i = 0, s
            while True:
                o, c = row.find("<div", i), row.find("</div>", i)
                if o != -1 and o < c:
                    depth += 1
                    i = o + 4
                else:
                    depth -= 1
                    i = c + 6
                    if depth == 0:
                        break
            row = row[:s] + row[i:]
    return row


def test_section_head_count_and_refresh():
    m = _m([_fail(1), _stall(2), _appr(3), _rep(4), _rep(5, rid=51)])
    h = _render(m)
    assert h.startswith('<div class="nw-todo" data-src="/now/next">')
    assert 'nw-cnt">5<' in h and "data-nw-refresh" in h and f'{NOW.strftime("%H:%M")} 기준' in h
    assert "refresh" in h and "data-refetch" not in h


def test_kind_order_follows_lanes():
    m = _m([_rep(9), _acct(), _appr(8), _ask(7, "reply"), _stall(6), _fail(5), _warn()])
    kinds = re.findall(r'class="rp-row [^"]*"[^>]*data-kind="([a-z]+)"', _render(m))
    assert kinds == [k for k in na.LANES]


def test_rows_have_no_visible_buttons():
    m = _m([_warn(), _fail(1), _stall(2), _ask(3, "reply"), _ask(7), _appr(4), _acct(switch_href="/confirm?name=x&acct=y"),
            _rep(5)], dec=_dec(7))
    rows = _rows(_render(m))
    assert len(rows) == 8
    for _tag, row in rows:
        vis = _strip_hidden(row)
        assert "<button" not in vis and "<form" not in vis and "<a " not in vis, vis


def test_per_kind_three_then_more():
    h = _render(_m([_rep(i, rid=i) for i in range(1, 6)]))
    tags = [t for t, _ in _rows(h)]
    assert [(" hidden" in t) for t in tags] == [False, False, False, True, True]
    assert 'data-more="rep"' in h and "안 본 리포트 2건 더 보기" in h
    assert 'nw-cnt">5<' in h                                      # 숨은 행도 수에 든다(판단 55)


def test_decision_row_uses_panel_and_full():
    h = _render(_m([_ask(7)], dec=_dec(7)))
    (tag, row), = _rows(h)
    assert "data-rp-full" in tag and "data-rp-keep" in tag and 'data-kind="ask"' in tag
    info = row[row.index('<div class="rp-info" hidden>'):]
    assert '<form class="dp"' in info
    acts = row[row.index('<div class="rp-acts" hidden>'):row.index('<div class="rp-info" hidden>')]
    for s in ("data-dp-go", "밀어 두기", "결정 화면에서 보기", "이슈 열기"):
        assert s in acts, s
    tail = re.search(r'<div class="rp-tail">(.*?)</div>', row).group(1)
    assert 'st-warn">결정<' in tail and "물음 2" in tail and "세션이 답을 기다린다" in tail and "16분째" in tail
    assert "contact_support" in row


def test_report_row_swipe_and_seen_line():
    (tag, row), = _rows(_render(_m([_rep(1315, rid=1207)])))
    assert 'data-swipe-l="seen"' in tag
    seen = re.search(r'<form[^>]*data-seen="1315"[^>]*>.*?</form>', row, re.S).group(0)
    assert 'data-sw="seen"' in seen and 'name="back" value="now"' in seen and "봤음 — 왼쪽으로 밀어도 된다" in seen
    assert 'action="/issues/1315/seen"' in seen
    assert 'href="/issues/1315/report/1207"' in row and "리포트 열기" in row
    assert re.search(r'<b class="nw-k st-acc">안 본 리포트</b>', row)


def test_stall_row_keeps_swipes_and_lines():
    (tag, row), = _rows(_render(_m([_stall(890, "cut")])))
    assert 'data-swipe-l="archive"' in tag and 'data-swipe-r="resume"' in tag
    assert row.count('data-sw="archive"') == 1 and row.count('data-sw="resume"') == 1
    acts = row[row.index('<div class="rp-acts" hidden>'):row.index('data-sw="resume"')]
    assert re.findall(r"</span> ([^<]+)</(?:button|a)>", acts) == ["보관", "보류로", "이슈 열기"] and "data-rp-primary" not in row
    assert "pause_circle" in row and "data-rp-full" in tag
    assert 'data-rp-src="/issues/890/diag?on=now" data-rp-iid="890"' in row      # 진단은 누를 때 받는다
    tail = re.search(r'<div class="rp-tail">(.*?)</div>', row).group(1)
    assert 'st-bad">멈춤<' in tail and "마지막 세션 10-02 09:00" in tail and "<b" in tail   # 7일 넘으면 굵게
    (tag, row), = _rows(_render(_m([_stall(893, "next", 3 * 60)])))
    assert 'data-swipe-l="archive"' in tag and "대기로" not in row and "닫기" not in row


def test_fail_row_confirm_and_danger(monkeypatch):
    (tag, row), = _rows(_render(_m([_fail(1318)])))
    retry = re.search(r'<form[^>]*action="/merge/1074/retry"[^>]*>', row).group(0)
    assert "onsubmit=" in retry and "다시 올린다" in retry
    assert 'name="back" value="now-retry"' in row
    dismiss = re.search(r'<form[^>]*action="/merge/1074/dismiss"[^>]*>', row).group(0)
    assert "data-rp-danger" in dismiss and 'value="now-dismiss"' in row
    assert "/merge/1074/log" not in row
    tail = re.search(r'<div class="rp-tail">(.*?)</div>', row).group(1)
    assert 'st-bad">머지 실패<' in tail and "claude" in tail and "게이트 종료코드 1" in tail
    monkeypatch.setattr(gatelog, "exists", lambda rid: True)
    (tag, row), = _rows(_render(_m([_fail(1318)])))
    assert 'href="/merge/1074/log"' in row and "manage_search" in row and "게이트 로그" in row


def test_account_rows_relogin_and_limit():
    h = _render(_m([_acct("a_relogin"), _acct("b_limit", "limit", 82, 40, "/confirm?name=claude-switch&acct=b")]))
    (t1, r1), (t2, r2) = _rows(h)
    assert 'st-bad">재로그인 필요<' in r1 and "이 계정으로 전환" not in r1
    tail = re.search(r'<div class="rp-tail">(.*?)</div>', r2).group(1)
    assert 'st-warn">한도 문턱<' in tail and "5시간 82% · 7일 40%" in tail
    assert 'href="/confirm?name=claude-switch&amp;acct=b"' in r2 and "이 계정으로 전환" in r2
    assert 'href="/infra/claude"' in r1 and "data_usage" in r1


def test_account_switch_href_is_prefixed(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    h = _render(_m([_acct("b", "limit", 82, 40, "/confirm?name=claude-switch&acct=b")]))
    assert 'href="/wd/confirm?name=claude-switch&amp;acct=b"' in h and 'data-src="/wd/now/next"' in h


def test_warn_appr_and_session_ask_rows():
    h = _render(_m([_warn(), _appr(12, rid=88), _ask(3, "reply")]))
    (tw, rw), (ta, ra), (tp, rp) = _rows(h)
    assert 'st-bad">경고<' in rw and 'href="/merge"' in rw and "arrow_right_alt" in rw and "이슈 열기" not in rw
    assert 'st-warn">세션 물음<' in ra and "터미널" not in ra and 'target="_blank"' not in ra   # 웹 터미널 단추는 걷었다(#2395)
    assert 'href="/issues/3/talk#s-abcd1234"' in ra and "forum" in ra
    assert 'action="/merge/88/approve"' in rp and 'name="back" value="now"' in rp and 'href="/merge"' in rp
    assert 'st-warn">승인 대기<' in rp and "09:05 등록" in rp


def test_deferred_fold_not_counted():
    dfr = [{"iid": 21, "issue": {"id": 21, "title": "가"}, "rows": [_row(SEED, did=31, issue_id=21, deferred_at="x")],
            "prior": {}},
           {"iid": 22, "issue": {"id": 22, "title": "나"}, "rows": [_row(SEED, did=32, issue_id=22, deferred_at="x")],
            "prior": {}}]
    h = _render(_m([_rep(1)], deferred=dfr))
    assert 'nw-cnt">1<' in h
    fold = h[h.index('<details class="nw-fold">'):]
    summ = re.search(r"<summary[^>]*>(.*?)</summary>", fold).group(1)
    assert "밀어 둔 결정 2 — #21" in summ and "외 1" in summ and "snooze" in summ
    assert fold.count('class="rp-row ') == 2 and "되올리기" in fold and 'st-mute">밀어 둔 결정<' in fold


def test_empty_state():
    h = _render(_m([]))
    assert "지금 손댈 것이 없다 — 답할 물음, 실패한 머지, 멈춘 일, 막힌 계정, 안 본 리포트 모두 없다." in h
    assert "맡길 거리 고르기" in h and 'href="/delegate"' in h and "outbox" in h
    assert "data-refetch" not in h and 'nw-cnt">0<' in h


def test_pending_and_stale():
    h = _render(_m([_rep(1)], sess="pending"))
    assert 'data-refetch="/now/next"' in h and "data-giveup=" in h and "세션 상태를 모으는 중" in h
    assert "지금 손댈 것이 없다" not in h
    h = _render(_m([], sess="failed"))
    assert "세션 상태를 못 읽었다" in h and "지금 손댈 것이 없다" not in h and "data-refetch" not in h
    h = _render(_m([_rep(1)]), stale_err="OperationalError: database is locked")
    assert "nx-stale" in h and "다시 받기" in h and 'data-refetch="/now/next"' in h


def test_icons_literal():
    m = _m([_warn(), _fail(1), _stall(2), _ask(3, "reply"), _ask(7), _appr(4), _acct(why="limit", switch_href="/x"),
            _rep(5)] + [_rep(i, rid=i) for i in range(10, 14)], dec=_dec(7))
    h = _render(m)
    have = icon_scan.manifest_names()
    used = set(icon_scan.RE_MARKUP.findall(h))
    assert used and not sorted(n for n in used if n not in have)


def test_gather_reads_db(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    try:
        a = tracker.create(conn, "리포트 판", size="S")
        tracker.add_report(conn, a, "판", 1)
        m = now_list.gather(conn)
    finally:
        conn.close()
    assert [d["iid"] for d in m["card"]["rows"]["rep"]] == [a]
    assert set(m["card"]["rows"]) == set(na.LANES) and m["dec"] == {} and m["deferred"] == []
    assert f'data-iid="{a}"' in now_list.render(m, token="T")


def test_gather_skips_answer_row_without_issue(monkeypatch):
    """리뷰 Minor — 답하기 행에 결정 이슈가 없으면(`dec_iid`·`iid` 둘 다 None) `pending_decisions` 를 부르지 않고 건너뛴다."""
    hit = {"kind": "ask", "iid": None, "dec_iid": None}
    monkeypatch.setattr(na, "card", lambda facts: {"rows": {"ask": [{"hit": hit, "action": {"kind": "answer"}}]}, "at": ""})
    monkeypatch.setattr(na, "now_facts", lambda conn, **kw: {})

    def boom(conn, iid):
        raise AssertionError(f"pending_decisions({iid!r})")
    monkeypatch.setattr(na, "pending_decisions", boom)
    conn = tracker.connect()
    try:
        assert now_list.gather(conn)["dec"] == {}
    finally:
        conn.close()


def test_ask_row_word_counts_parked_decisions_left_off_the_board(monkeypatch):
    """이슈 #20056 판단 35 — 지금 화면 판은 밀어 둔 결정을 싣지 않는다. 그래도 세션은 그것까지 답해야 뜨니 수를 따로 재어 꼬리와
    판 낱말이 같이 말한다. 남은 하나의 기본값은 지금처럼 미리 고른다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "밀어 둔 것이 섞인 판", size="S")
        for t, park in (("열린 것", False), ("밀어 둔 것", True)):
            did = tracker.add_decision(conn, iid, title=t, body="b", options=["가", "나"], default_opt=1)
            if park:
                tracker.defer_decision(conn, did, True)
        tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
        hit = {"kind": "ask", "iid": iid, "dec_iid": iid, "title": "밀어 둔 것이 섞인 판"}
        monkeypatch.setattr(na, "now_facts", lambda conn, **kw: {})
        monkeypatch.setattr(na, "card", lambda facts: {"rows": {"ask": [{"hit": hit, "action": {"kind": "answer"}}]}, "at": ""})
        dm = now_list.gather(conn)["dec"][iid]
    finally:
        conn.close()
    assert [r["title"] for r in dm["rows"]] == ["열린 것"] and dm["parked"] == 1
    h = now_list._decision({"hit": hit}, "T", dm, False)
    assert h.count("밀어 둔 1건도 답해야 이어 뜬다") == 2 and h.count(" checked") == 1 and "data-dp-all" not in h


def test_problems_matches_side():
    conn = tracker.connect()
    try:
        assert now_model.problems(conn, None) == now_model.side(conn, None)["problems"]
    finally:
        conn.close()

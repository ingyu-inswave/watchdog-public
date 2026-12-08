"""다음 할 일 판정(이슈 #1327, 시안 decisions.md) — 갈래 순서·한 이슈 한 행·갈래 수, 머지 실패 해소 규칙(결정 8),
안 본 리포트 세는 규칙(결정 6, B3~B5), 「봤음」과 되돌리기(결정 28), 열람으로 세는 GET(B4), 물은 말(결정 30)."""
import datetime as dt

import pytest

import merge_queue
import next_action as na
import plugin_registry
import sessionlist
import tracker
from test_flow import NOW, _issue, _rows, _sess


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _no_sessions(monkeypatch):
    """세션 목록은 빈 채로 다 모았다(ok) — 세션 갈래가 없는 DB 판정만 잰다. 바꿔 끼우는 시험은 제 몸에서 덮는다."""
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    merge_queue._IN_BASE_MEMO.clear()


def _mk(c, title, **kw):
    kw.setdefault("size", "S")
    return tracker.create(c, title, **kw)


def _report(c, iid, title, created, verdict=""):
    rid = tracker.add_report(c, iid, title, 10, verdict)
    c.execute("UPDATE issue_report SET created=? WHERE id=?", (created, rid))
    c.commit()
    return rid


def _req(c, iid, state, *, branch="b", base="develop", repo="edge", detail="게이트 종료코드 1",
         at="2026-10-14T14:00:00"):
    cur = c.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", (iid, repo, branch, base, "초록", state, detail, at, at))
    c.commit()
    return cur.lastrowid


def _iso(**kw):
    return (NOW - dt.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")


# ── 판정 하나(decide) ─────────────────────────────────────────────────────

def test_decide_picks_by_order_and_names_the_rest():
    hits = [{"kind": "rep", "iid": 1}, {"kind": "stall", "iid": 1}, {"kind": "fail", "iid": 1}]
    d = na.decide(hits)
    assert d["kind"] == "fail" and d["name"] == "머지 실패" and d["also"] == ["멈춤", "안 본 리포트"]
    assert d["action"] == {"kind": "retry", "label": "재시도"}


def test_decide_ask_beats_everything_and_keeps_its_own_also_first():
    d = na.decide([{"kind": "rep", "iid": 2}, {"kind": "ask", "iid": 2, "act": "reply", "also": ["결정 2건"]}])
    assert d["kind"] == "ask" and d["also"] == ["결정 2건", "안 본 리포트"] and d["action"]["label"] == "답하기"


def test_decide_empty_is_none_and_action_names():
    assert na.decide([]) is None and na.decide(None) is None
    assert na.decide([{"kind": "stall"}])["action"]["label"] == "띄우기"
    for row in ({"stall": "cut"}, {"stall": "none", "rerun": True}):
        assert na.decide([{"kind": "stall", "row": row}])["action"]["label"] == "다시 띄우기"
    assert na.decide([{"kind": "rep"}])["action"]["label"] == "리포트 열기"
    assert na.decide([{"kind": "acct"}])["action"]["label"] == "계정 화면"
    assert na.decide([{"kind": "ask", "act": "answer"}])["action"] == {"kind": "answer", "label": "답하기"}


def test_order_fail_stall_before_ask():
    """갈래 차례(#2349 답 2349.2 의 3) — 머지 실패·멈춤이 답 기다림보다 앞선다. 지금 화면의 판정 차례 `LANES` 는 그 앞뒤에
    경고·승인 대기를 끼운다(판단 72)."""
    assert na.ORDER == ("fail", "stall", "ask", "acct", "rep")
    assert [na.NAMES[k] for k in na.ORDER] == ["머지 실패", "멈춤", "답 기다림", "계정", "안 본 리포트"]
    assert na.LANES == ("warn", "fail", "stall", "ask", "appr", "acct", "rep")
    d = na.decide([{"kind": "ask", "iid": 1}, {"kind": "fail", "iid": 1}])
    assert d["kind"] == "fail" and d["also"] == ["답 기다림"]


def test_decide_appr_after_ask():
    d = na.decide([{"kind": "appr", "iid": 1}, {"kind": "ask", "iid": 1}])
    assert d["kind"] == "ask" and d["also"] == ["승인 대기"]
    one = na.decide([{"kind": "appr", "iid": 1}])
    assert one["kind"] == "appr" and one["action"] == {"kind": "approve", "label": "머지 승인"}
    assert na.decide([{"kind": "warn", "iid": None}])["action"] == {"kind": "open", "label": "그 화면 열기"}


def test_card_lanes_rows_and_sort():
    hits = {1: [{"kind": "appr", "iid": 1, "at": "2026-10-14T12:00:00"}],
            2: [{"kind": "appr", "iid": 2, "at": "2026-10-14T08:00:00"}]}
    loose = [{"kind": "warn", "iid": None, "text": "둘", "href": "/b", "seq": 1},
             {"kind": "warn", "iid": None, "text": "하나", "href": "/a", "seq": 0}]
    c = na.card(dict(_facts(hits, loose=loose), lanes=na.LANES))
    assert tuple(c["rows"]) == na.LANES and tuple(c["counts"]) == na.LANES
    assert [d["hit"]["text"] for d in c["rows"]["warn"]] == ["하나", "둘"]     # 들어온 차례
    assert [d["iid"] for d in c["rows"]["appr"]] == [2, 1]                    # 오래된 것 먼저
    assert c["counts"]["warn"] == 2 and c["counts"]["appr"] == 2


def test_card_without_now_inputs_never_has_warn_or_appr_lanes():
    """R1 — 경고·승인 대기 갈래는 부르는 쪽이 그 후보를 줄 때만 선다. 할 일·알림 묶음·이슈 머리 줄처럼 `collect` 만
    부르는 쪽의 카드 갈래·수 열쇠는 `ORDER` 그대로다."""
    c = na.card(_facts({1: [{"kind": "rep", "iid": 1, "at": "x"}]}))
    assert tuple(c["rows"]) == na.ORDER and tuple(c["counts"]) == na.ORDER
    assert "warn" not in c["rows"] and "appr" not in c["counts"]


def test_collect_alone_gives_no_warn_or_appr_but_now_facts_does(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    a = _mk(conn, "승인 기다리는 이슈")
    _req(conn, a, "waiting")
    plain = na.card(na.collect(conn))
    assert tuple(plain["rows"]) == na.ORDER
    assert all(h["kind"] not in ("warn", "appr") for hs in na.collect(conn)["hits"].values() for h in hs)
    assert na.for_issue(conn, a)["next"] is None
    nowc = na.card(na.now_facts(conn, problems=[("머지 큐 정지 — edge", "/merge")]))
    assert tuple(nowc["rows"]) == na.LANES
    assert [d["iid"] for d in nowc["rows"]["appr"]] == [a]
    assert [d["hit"]["href"] for d in nowc["rows"]["warn"]] == ["/merge"]


def test_warn_hits_shape():
    (h,) = na.warn_hits([("머지 큐 정지 — edge", "/merge")])
    assert h == {"kind": "warn", "iid": None, "text": "머지 큐 정지 — edge", "href": "/merge", "seq": 0}


def test_appr_hits_from_waiting_requests(conn):
    a = _mk(conn, "승인 대기")
    rid = _req(conn, a, "waiting", at="2026-10-14T13:00:00")
    _req(conn, 99999, "waiting")                                       # 지워진 이슈의 요청 — 빠진다
    _req(conn, a, "merged", branch="old")
    (h,) = na.appr_hits(conn, NOW)
    assert (h["kind"], h["iid"], h["rid"], h["title"], h["at"]) == ("appr", a, rid, "승인 대기", "2026-10-14T13:00:00")
    assert h["repo_label"] == merge_queue._repo_label("edge") and h["wait_min"] is not None


def test_account_hits_carry_limit_fields(monkeypatch):
    monkeypatch.setitem(plugin_registry.FRAGMENTS, na.FRAG_SLOT, [
        ("x", lambda: [{"name": "edge04", "href": "/infra/claude", "why": "limit", "p5": 82, "p7": 40,
                        "switch_href": "/confirm?name=claude-switch&acct=edge04"}]),
        ("y", lambda: [{"name": "edge02"}, {"name": "edge03", "why": "lost?"}])])
    got = {h["name"]: h for h in na.account_hits()}
    assert (got["edge04"]["why"], got["edge04"]["p5"], got["edge04"]["p7"]) == ("limit", 82, 40)
    assert got["edge04"]["switch_href"] == "/confirm?name=claude-switch&acct=edge04"
    assert (got["edge02"]["why"], got["edge02"]["p5"], got["edge02"]["p7"], got["edge02"]["switch_href"]) == \
        ("relogin", None, None, "")
    assert got["edge03"]["why"] == "relogin"                          # 모르는 갈래는 재로그인


def test_notification_kinds_fold_into_branches():
    assert {k: na.NOTIFICATION_KIND[k] for k in ("decision", "blocked", "merge_fail", "report_done")} == \
        {"decision": "ask", "blocked": "ask", "merge_fail": "fail", "report_done": "rep"}


# ── 카드(한 이슈 한 행, 갈래 수) ────────────────────────────────────────────

def _facts(hits, loose=(), sess="ok"):
    return {"hits": hits, "loose": list(loose), "sess": sess, "at": NOW, "note": ""}


def test_card_one_row_per_issue_and_counts_by_row():
    hits = {1318: [{"kind": "rep", "iid": 1318, "at": "2026-10-14T10:00:00"},
                   {"kind": "fail", "iid": 1318, "at": "2026-10-14T11:00:00"}],
            1315: [{"kind": "rep", "iid": 1315, "at": "2026-10-14T09:00:00"}]}
    c = na.card(_facts(hits, loose=[{"kind": "acct", "iid": None, "name": "fin_02"}]))
    assert [d["iid"] for d in c["rows"]["fail"]] == [1318] and c["rows"]["fail"][0]["also"] == ["안 본 리포트"]
    assert [d["iid"] for d in c["rows"]["rep"]] == [1315]
    assert c["counts"] == {"ask": 0, "fail": 1, "stall": 0, "acct": 1, "rep": 1}


def test_card_session_branches_unknown_while_pending():
    c = na.card(_facts({1: [{"kind": "rep", "iid": 1, "at": "x"}]}, sess="pending"))
    assert c["counts"]["ask"] is None and c["counts"]["stall"] is None and c["counts"]["rep"] == 1
    assert na.ask_count_known(c) is None


def test_card_sorts_within_branch():
    hits = {i: [h] for i, h in enumerate([
        {"kind": "ask", "iid": 0, "wait_min": 5}, {"kind": "ask", "iid": 1, "wait_min": None},
        {"kind": "ask", "iid": 2, "wait_min": 40},
        {"kind": "fail", "iid": 3, "at": "2026-10-14T12:00:00"}, {"kind": "fail", "iid": 4, "at": "2026-10-14T08:00:00"},
        {"kind": "rep", "iid": 5, "at": "2026-10-14T08:00:00", "rid": 1},
        {"kind": "rep", "iid": 6, "at": "2026-10-14T12:00:00", "rid": 2}])}
    c = na.card(_facts(hits, loose=[{"kind": "acct", "iid": None, "name": "b"}, {"kind": "acct", "iid": None, "name": "a"}]))
    assert [d["iid"] for d in c["rows"]["ask"]] == [2, 0, 1]            # 오래 기다린 것 먼저, 모름은 끝
    assert [d["iid"] for d in c["rows"]["fail"]] == [4, 3]               # 오래된 실패 먼저
    assert [d["iid"] for d in c["rows"]["rep"]] == [6, 5]                # 새 리포트 먼저
    assert [d["hit"]["name"] for d in c["rows"]["acct"]] == ["a", "b"]


# ── 머지 실패(결정 8) ─────────────────────────────────────────────────────

def _r(rid, state, *, branch="b", base="develop", repo="edge"):
    return {"id": rid, "issue_id": 1, "repo": repo, "branch": branch, "base": base, "state": state}


def test_open_failures_drops_ones_with_any_later_request():
    rows = [_r(1, "failed"), _r(2, "canceled"), _r(3, "failed", branch="c"), _r(4, "failed", base="main"),
            _r(5, "failed", repo="claude")]
    got = merge_queue.open_failures(rows, in_base=lambda r: False)
    assert [r["id"] for r in got] == [3, 4, 5]                           # 1 은 뒤 요청(2, 취소)이 있다


def test_open_failures_drops_branch_already_in_base_but_keeps_unknown():
    rows = [_r(1, "failed", branch="a"), _r(2, "failed", branch="b"), _r(3, "failed", branch="c")]
    verdict = {"a": True, "b": False, "c": None}
    assert [r["id"] for r in merge_queue.open_failures(rows, in_base=lambda r: verdict[r["branch"]])] == [2, 3]


def test_branch_in_base_reads_git_once_and_folds_errors(monkeypatch):
    calls = []

    def fake_git(path, *args, timeout=60):
        calls.append(args)
        return (0 if args[-2] == "inb" else 1 if args[-2] == "out" else 128), ""
    monkeypatch.setattr(merge_queue, "_git", fake_git)
    monkeypatch.setattr(merge_queue.config, "merge_repo", lambda k, fresh=False: {"path": "/x", "base": "develop"})
    row = {"id": 9, "repo": "edge", "branch": "inb", "base": "develop"}
    assert merge_queue.branch_in_base(row) is True and merge_queue.branch_in_base(row) is True and len(calls) == 1
    assert merge_queue.branch_in_base(dict(row, id=10, branch="out")) is False
    assert merge_queue.branch_in_base(dict(row, id=11, branch="gone")) is None
    assert calls[0][:2] == ("merge-base", "--is-ancestor")


def test_merge_fail_hits_one_per_issue_latest_and_carry_fields(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    a = _mk(conn, "닫힌 이슈")
    tracker.update(conn, a, state="done")
    _req(conn, a, "failed", branch="x")
    late = _req(conn, a, "failed", branch="y", detail="게이트 종료코드 1\n둘째 줄")
    (h,) = na.merge_fail_hits(conn, NOW)
    assert (h["iid"], h["rid"], h["branch"], h["detail"], h["closed"], h["in_base"]) == (a, late, "y", "게이트 종료코드 1",
                                                                                       True, False)


# ── 안 본 리포트(결정 6, B3~B5) ──────────────────────────────────────────

def test_unseen_reports_window_latest_per_issue_and_seen_rule(conn):
    me = na.reader(conn)
    a, b, c_ = _mk(conn, "a"), _mk(conn, "b"), _mk(conn, "c")
    _report(conn, a, "옛 판", _iso(hours=30))                            # 창 밖
    _report(conn, b, "1차", _iso(hours=5))
    newest_b = _report(conn, b, "2차", _iso(hours=2))                    # 이슈별 최신만
    _report(conn, c_, "판", _iso(hours=3))
    tracker.seen_set(conn, c_, me, _iso(hours=1))                        # 리포트 뒤에 열었다 → 본 것
    got = na.report_hits(conn, NOW, me)
    assert [(h["iid"], h["rid"]) for h in got] == [(b, newest_b)]
    tracker.seen_set(conn, b, me, _iso(hours=4))                         # 리포트 앞에 연 것은 안 본 것
    assert [h["iid"] for h in na.report_hits(conn, NOW, me)] == [b]


def test_seen_override_lets_the_landing_line_keep_its_report(conn):
    me = na.reader(conn)
    a = _mk(conn, "a")
    _report(conn, a, "판", _iso(hours=1))
    tracker.seen_set(conn, a, me, _iso(minutes=1))
    assert na.report_hits(conn, NOW, me, iid=a) == []
    assert len(na.report_hits(conn, NOW, me, iid=a, seen_override="")) == 1          # 이 쪽을 열기 전엔 연 적 없다
    assert na.report_hits(conn, NOW, me, iid=a, seen_override=_iso(minutes=2)) == []


def test_mark_seen_returns_prev_and_undo_restores(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    assert na.mark_seen(conn, a) == {"prev": None}
    first = tracker.seen_get(conn, a, me)
    assert first is not None
    assert na.undo_seen(conn, a, "") and tracker.seen_get(conn, a, me) is None       # 연 적 없음으로 되돌린다
    tracker.seen_set(conn, a, me, "2026-10-01T09:00:00")
    got = na.mark_seen(conn, a)
    assert got["prev"] == "2026-10-01T09:00:00"
    na.undo_seen(conn, a, got["prev"])
    assert tracker.seen_get(conn, a, me) == "2026-10-01T09:00:00"


def test_record_view_keeps_later_time_and_skips_unknown_issue(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    tracker.seen_set(conn, a, me, "2999-01-01T00:00:00")
    na.record_view(conn, a)
    assert tracker.seen_get(conn, a, me) == "2999-01-01T00:00:00"
    assert na.record_view(conn, 999999) is None and tracker.seen_get(conn, 999999, me) is None


def _unseen_same_as_old_write(conn, me, iid, at):
    """옛 동작(열람마다 `at` 을 적던 것)으로 셌을 때와 지금 DB 로 셌을 때 안 본 리포트 판정이 같은가."""
    now_db = [r["id"] for r in tracker.unseen_reports(conn, me, "", iid=iid)]
    old = [r["id"] for r in tracker.unseen_reports(conn, me, "", iid=iid, seen_override=at)]
    return now_db == old


def test_seen_mark_skips_write_without_newer_report(conn):
    """#20060 작업 1 — 리포트가 없으면 두 번째 열람은 쓰지 않는다(`data_version` 을 올리지 않는다), 판정은 같다."""
    a = _mk(conn, "a")
    me = na.reader(conn)
    assert tracker.seen_mark(conn, a, me, at="2026-12-08T09:00:00") is None            # prev None 이면 쓴다
    assert tracker.seen_get(conn, a, me) == "2026-12-08T09:00:00"
    before = conn.total_changes
    assert tracker.seen_mark(conn, a, me, at="2026-12-08T10:00:00") == "2026-12-08T09:00:00"
    assert conn.total_changes == before and tracker.seen_get(conn, a, me) == "2026-12-08T09:00:00"
    assert _unseen_same_as_old_write(conn, me, a, "2026-12-08T10:00:00")


def test_seen_mark_skips_write_when_reports_are_older_than_prev(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    _report(conn, a, "판", "2026-12-08T08:00:00")
    tracker.seen_set(conn, a, me, "2026-12-08T09:00:00")
    before = conn.total_changes
    tracker.seen_mark(conn, a, me, at="2026-12-08T10:00:00")
    assert conn.total_changes == before and tracker.seen_get(conn, a, me) == "2026-12-08T09:00:00"
    assert tracker.unseen_reports(conn, me, "", iid=a) == []
    assert _unseen_same_as_old_write(conn, me, a, "2026-12-08T10:00:00")


def test_seen_mark_writes_when_newer_report_exists(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    tracker.seen_set(conn, a, me, "2026-12-08T09:00:00")
    _report(conn, a, "판", "2026-12-08T09:30:00")
    assert len(tracker.unseen_reports(conn, me, "", iid=a)) == 1
    before = conn.total_changes
    assert tracker.seen_mark(conn, a, me, at="2026-12-08T10:00:00") == "2026-12-08T09:00:00"
    assert conn.total_changes > before and tracker.seen_get(conn, a, me) == "2026-12-08T10:00:00"
    assert tracker.unseen_reports(conn, me, "", iid=a) == []
    assert _unseen_same_as_old_write(conn, me, a, "2026-12-08T10:00:00")


def test_seen_mark_writes_when_never_seen_even_with_report(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    _report(conn, a, "판", "2026-12-08T08:00:00")
    before = conn.total_changes
    assert tracker.seen_mark(conn, a, me, at="2026-12-08T10:00:00") is None
    assert conn.total_changes > before and tracker.seen_get(conn, a, me) == "2026-12-08T10:00:00"
    assert _unseen_same_as_old_write(conn, me, a, "2026-12-08T10:00:00")


def test_issue_delete_drops_seen_rows(conn):
    a = _mk(conn, "a")
    na.record_view(conn, a)
    tracker.delete(conn, a)
    assert conn.execute("SELECT COUNT(*) FROM issue_seen").fetchone()[0] == 0


def test_human_get_skips_token_header_and_headless():
    assert na.human_get({}, "Mozilla/5.0") is True
    assert na.human_get({"X-Watchdog-Token": "t"}, "Mozilla/5.0") is False
    assert na.human_get({}, "Mozilla/5.0 HeadlessChrome/120") is False


def test_human_get_skips_script_fetches_by_fetch_dest():
    """fetch 는 리다이렉트를 따라가도 `Sec-Fetch-Dest: empty` 다(이슈 #1229 I3) — 문서·틀 이동만 열람, 머리 없음은 종전대로."""
    ua = "Mozilla/5.0"
    assert na.human_get({"Sec-Fetch-Dest": "empty"}, ua) is False
    assert na.human_get({"Sec-Fetch-Dest": "script"}, ua) is False
    for dest in ("document", "iframe", "Document"):
        assert na.human_get({"Sec-Fetch-Dest": dest}, ua) is True, dest
    assert na.human_get({}, ua) is True and na.human_get(None, ua) is True


# ── 답 기다림 후보와 물은 말(결정 30, B8) ─────────────────────────────────

def test_ask_hit_decision_uses_title_more_and_oldest_age(conn):
    a = _mk(conn, "결정 이슈")
    tracker.add_decision(conn, a, title="4회차 감사 표의 제안 등록 여부", body="b", at=_iso(minutes=30))
    tracker.add_decision(conn, a, title="둘째", body="b", at=_iso(minutes=5))
    (r,) = _rows([_issue(a, "doing")], [], [], {a: 2})
    h = na.ask_hit(conn, r, NOW)
    assert (h["act"], h["word"], h["wait_min"], h["q"]) == ("answer", "결정 2건", 30, "4회차 감사 표의 제안 등록 여부 외 1건")
    assert h["also"] == []


def test_ask_hit_skips_issue_whose_open_decisions_are_all_parked(conn):
    """밀어 둔 결정만 열린 이슈는 답하기 후보가 아니다(실례 1745.9 — 16일째 「다음 할 일」 맨 위를 가렸다).
    일부만 밀어 뒀으면 남은 결정만 센다 — 수·물은 말·기다린 시간 모두."""
    a = _mk(conn, "밀어 둔 것만")
    d = tracker.add_decision(conn, a, title="밀어 둔 결정", body="b", at=_iso(minutes=60))
    tracker.defer_decision(conn, d, True)
    (r,) = _rows([_issue(a, "doing")], [], [], {a: 1})
    assert r["now"] == "ask"                     # 흐름 행은 종전대로 센다 — 거르는 것은 후보 쪽이다
    assert na.ask_hit(conn, r, NOW) is None
    b = _mk(conn, "섞임")
    p = tracker.add_decision(conn, b, title="밀어 둔 옛 결정", body="b", at=_iso(minutes=90))
    tracker.defer_decision(conn, p, True)
    tracker.add_decision(conn, b, title="새 결정", body="b", at=_iso(minutes=10))
    (r,) = _rows([_issue(b, "doing")], [], [], {b: 2})
    h = na.ask_hit(conn, r, NOW)
    assert (h["word"], h["wait_min"], h["q"]) == ("결정 1건", 10, "새 결정")


def test_ask_hit_answered_decision_left_on_session_row_is_none(conn):
    """답한 결정이 세션 행의 「결정 대기」 10초 동안 「결정 1건」으로 되살아나지 않는다(이슈 #20004 설계 2.4)."""
    a = _mk(conn, "답한 결정만")
    d = tracker.add_decision(conn, a, title="고를 것", body="b", options=["A", "B"])
    tracker.answer_decision(conn, d, answer="A", answer_opt=1, by="user")
    (r,) = _rows([_issue(a, "doing")], [_sess(a, "wait", "decision")], [], {})
    assert r["action"]["kind"] == "answer" and int(r.get("decisions") or 0) == 0
    assert na.ask_hit(conn, r, NOW) is None


def test_ask_hit_session_with_decision_folds_into_one_row(conn):
    a = _mk(conn, "a")
    (r,) = _rows([_issue(a, "doing")], [_sess(a, "wait", "blocked", wait_min=12, detail="빌드 대기 중")], [], {a: 1})
    h = na.ask_hit(conn, r, NOW)
    assert (h["act"], h["word"], h["wait_min"], h["q"], h["also"]) == ("open", "막힘", 12, "빌드 대기 중", ["결정 1건"])


def test_asked_text_reads_card_question_and_last_sentence(monkeypatch, conn):
    rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "어느 쪽으로 갈까요? 둘째 문장."}]}}]
    monkeypatch.setattr(na, "_transcript_rows", lambda sid: rows)
    r = {"kind": "ask", "session": {"sid": "s"}, "action": {}}
    assert na.asked_text(conn, r, "reply", "세션 물음") == "어느 쪽으로 갈까요?"
    card = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": {"questions": [{"question": "범위는?\n자세히"}]}}]}}]
    monkeypatch.setattr(na, "_transcript_rows", lambda sid: card)
    assert na.asked_text(conn, dict(r, kind="card"), "reply", "질문 카드") == "범위는?"
    assert na.asked_text(conn, dict(r, kind="perm"), "reply", "권한 요청") == "AskUserQuestion"
    assert na.asked_text(conn, dict(r, kind="held"), "reply", "x") == ""


def test_asked_text_never_raises(monkeypatch, conn):
    def boom(sid):
        raise OSError("x")
    monkeypatch.setattr(na, "_transcript_rows", boom)
    assert na.asked_text(conn, {"kind": "ask", "session": {"sid": "s"}, "action": {}}, "reply", "w") == ""


# ── 모으기(collect)와 이슈 하나(for_issue) ────────────────────────────────

def test_collect_merges_branches_and_accounts(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    monkeypatch.setitem(plugin_registry.FRAGMENTS, na.FRAG_SLOT,
                        [("x", lambda: [{"name": "fin_02", "href": "/infra/claude"}])])
    a, b = _mk(conn, "실패와 리포트"), _mk(conn, "리포트만")
    _req(conn, a, "failed")
    _report(conn, a, "판", tracker._now())
    _report(conn, b, "판", tracker._now())
    c = na.card(na.collect(conn))
    assert c["counts"] == {"ask": 0, "fail": 1, "stall": 0, "acct": 1, "rep": 1}
    assert c["rows"]["fail"][0]["also"] == ["안 본 리포트"] and c["rows"]["rep"][0]["iid"] == b


def test_fail_count_and_row_when_an_issue_has_both_a_failure_and_a_decision(conn, monkeypatch):
    """열린 결정과 실패한 머지가 함께인 이슈는 머지 실패 행에 선다(#2349 답 2349.2 의 3 — 머지 실패가 답 기다림보다 앞선다).
    머지 실패 수는 `merge_fail_issues` 로 센다."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    a = _mk(conn, "결정과 실패")
    tracker.add_decision(conn, a, title="고를 것", body="b", at=_iso(minutes=5))
    _req(conn, a, "failed")
    c = na.card(na.collect(conn))
    assert [d["iid"] for d in c["rows"]["fail"]] == [a] and c["rows"]["ask"] == []
    assert c["rows"]["fail"][0]["kinds"] == ["fail", "ask"] and "답 기다림" in c["rows"]["fail"][0]["also"]
    assert c["counts"]["fail"] == 1
    assert na.merge_fail_issues(conn, NOW) == 1


def test_collect_leaves_parked_only_issue_out_of_ask_but_keeps_its_merge_failure(conn, monkeypatch):
    """밀어 둔 결정만 열린 이슈는 답 기다림 행이 아니다 — 같은 이슈의 머지 실패는 제 갈래 행으로 선다."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    a = _mk(conn, "밀어 둔 결정과 실패")
    tracker.defer_decision(conn, tracker.add_decision(conn, a, title="나중", body="b", at=_iso(minutes=5)), True)
    _req(conn, a, "failed")
    c = na.card(na.collect(conn))
    assert c["counts"]["ask"] == 0 and c["rows"]["ask"] == []
    assert [d["iid"] for d in c["rows"]["fail"]] == [a]
    assert na.for_issue(conn, a)["next"]["kind"] == "fail"


def test_collect_pending_sessions_still_gives_db_branches(conn, monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))
    a = _mk(conn, "a")
    _report(conn, a, "판", tracker._now())
    c = na.card(na.collect(conn))
    assert c["sess"] == "pending" and c["counts"]["rep"] == 1 and c["counts"]["ask"] is None


def test_for_issue_line_before_and_after_view(conn):
    a = _mk(conn, "리포트 이슈")
    _report(conn, a, "1차 구현", tracker._now(), verdict="한 문장")
    got = na.for_issue(conn, a)
    assert got["next"]["kind"] == "rep" and got["next"]["hit"]["rtitle"] == "1차 구현" and got["sess"] == "ok"
    na.record_view(conn, a)
    assert na.for_issue(conn, a)["next"] is None
    assert na.for_issue(conn, a, seen_override="")["next"]["kind"] == "rep"
    assert na.for_issue(conn, 999999) is None


def test_for_issue_pending_sessions(conn, monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))
    a = _mk(conn, "a")
    got = na.for_issue(conn, a)
    assert got["sess"] == "pending" and got["next"] is None


def test_valid_since():
    assert na.valid_since("2026-10-27T19:50:30") == "2026-10-27T19:50:30"
    assert na.valid_since("2026-10-27") is None and na.valid_since("x' OR 1") is None and na.valid_since(None) is None

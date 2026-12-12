"""오늘 머지 큐 정지 집계 한 줄(이슈 #20102) — `merge_halts` 와 `/merge` 「오늘 끝남」 머리 아래 줄.

그물의 축: ① 정지로 세는 행은 워커가 줄을 세우는 규칙(게이트 빨강·따라 받기 충돌)뿐 — 머지 충돌·경합은 안 센다
② 같은 저장소의 겹치는 정지 구간은 합쳐 분을 센다, 다음 머지가 없으면 지금까지 ③ 시간 초과 진 시험·레인 타임아웃은
「부하」, 발행 검사 적중은 행마다 「발행 검사」 하나 ④ 오늘 아닌 행은 빠진다 ⑤ 정지 0이면 줄이 없다 ⑥ 화면에 선다.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import gatelog
import merge_halts
import merge_queue
import merge_worker
import tracker

NOW = dt.datetime(2026, 12, 8, 15, 0, 0)
RED = "[claude-test] 판정 : RED\n"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_page_memos(monkeypatch):
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})


_SEQ = [0]


def _row(conn, state, end, *, detail="", gate_ok=None, repo=None, timeout=0):
    """끝난 행 하나 — `end` 는 `HH:MM` (오늘) 또는 ISO 전체. 진행 표에 끝난 시각과 게이트 결과를 적는다."""
    _SEQ[0] += 1
    iid = tracker.create(conn, f"이슈 {_SEQ[0]}", size="M")
    rid = tracker.merge_req_create(conn, iid, f"i-{_SEQ[0]}", "초록", repo=repo)
    stamp = end if "T" in end else f"2026-12-08T{end}:00"
    conn.execute("UPDATE merge_request SET state=?, detail=?, updated=? WHERE id=?", (state, detail, stamp, rid))
    conn.commit()
    tracker.merge_progress_set(conn, rid, finished_at=stamp, gate_ok=gate_ok, gate_timeout=timeout)
    return rid


def _logs(d):
    return lambda rid: d.get(rid)


def _red(conn, end, **kw):
    return _row(conn, "failed", end, detail="게이트 종료코드 1", gate_ok=0, **kw)


def test_overlapping_reds_merge_into_one_span_and_open_red_runs_to_now(conn):
    a = _red(conn, "10:00")
    b = _red(conn, "10:06")                     # 정지 중 또 빨강 — 횟수만 는다
    _row(conn, "merged", "10:20", gate_ok=1)
    c = _red(conn, "14:30")                     # 뒤 머지가 없다 — 지금(15:00)까지
    logs = {a: "[claude-test] pytest 진 테스트 · FAILED tests/test_a.py::test_x - AssertionError\n" + RED,
            b: "[claude-test] pytest 진 테스트 · FAILED tests/test_a.py::test_x - AssertionError\n" + RED,
            c: "[claude-test] pytest 진 테스트 · FAILED tests/test_b.py::test_y\n" + RED}
    s = merge_halts.today_halts(conn, NOW, _logs(logs))
    assert s["n"] == 3
    assert s["minutes"] == 20 + 30
    assert s["causes"] == [("test_a.py::test_x", 2), ("test_b.py::test_y", 1)]
    assert s["load"] == 0


def test_spans_are_per_repo(conn):
    """다른 저장소의 머지는 이 저장소 정지를 끝내지 않는다."""
    import config
    other = next(k for k in config.MERGE_REPOS if k != config.MERGE_REPO_DEFAULT)
    _red(conn, "10:00")
    _row(conn, "merged", "10:10", gate_ok=1, repo=other)
    _row(conn, "merged", "10:40", gate_ok=1)
    s = merge_halts.today_halts(conn, NOW, _logs({}))
    assert (s["n"], s["minutes"]) == (1, 40)


def test_red_of_a_repo_that_keeps_going_is_not_a_halt(conn):
    """짧은 점검으로 머지하는 저장소의 빨강(이슈 #20121)은 게이트 빨강이고 로그도 RED 지만 줄을 세우지 않았다."""
    a = _row(conn, "failed", "10:00", detail="게이트 종료코드 1 — 짧은 점검" + merge_worker.NO_HALT_TAIL, gate_ok=0)
    assert merge_halts.today_halts(conn, NOW, _logs({a: RED}))["n"] == 0
    _red(conn, "11:00")
    assert merge_halts.today_halts(conn, NOW, _logs({a: RED}))["n"] == 1


def test_timeout_counts_as_load_and_pubgate_once_per_row(conn):
    a = _red(conn, "11:00")
    b = _red(conn, "12:00")
    _row(conn, "merged", "12:10", gate_ok=1)
    logs = {a: ("[claude-test] pytest : 실패 · rc=1 · x\n"
                "[claude-test] pytest 진 테스트 · FAILED tests/test_r.py::test_slow - TimeoutErr...\n"
                "[claude-test] pytest 진 테스트 · FAILED tests/test_p.py::test_pw - playwright Timeout 30000ms exceeded\n"
                "[claude-test] pytest 진 테스트 · FAILED tests/test_b.py::test_real - Asse...\n"
                "[claude-test] pubgate : 실패 · 비밀 0 · 리터럴 0 · 고객사 2 in 49.96s\n"
                "[claude-test] pubgate 적중 · customer · tests/x.py:51\n"
                "[claude-test] pubgate 적중 · customer · tests/x.py:79\n" + RED),
            b: "[claude-test] pytest : 실패 · pytest 타임아웃(900초)\n" + RED}
    s = merge_halts.today_halts(conn, NOW, _logs(logs))
    assert s["n"] == 2
    assert s["load"] == 3                        # 시간 초과 진 시험 둘 + 레인 타임아웃 하나
    assert dict(s["causes"]) == {"test_b.py::test_real": 1, "발행 검사": 1}


def test_lane_failure_without_test_lines_counts_the_lane(conn):
    a = _red(conn, "11:00")
    _row(conn, "merged", "11:05", gate_ok=1)
    logs = {a: "[claude-test] plugin-hooks : 실패 · 1/3 파일 rc=2\n" + RED}
    assert merge_halts.today_halts(conn, NOW, _logs(logs))["causes"] == [("plugin-hooks", 1)]


def test_top_three_causes(conn):
    logs = {}
    for i, names in enumerate((["a", "b", "c", "d"], ["a", "b", "c"], ["a", "b"], ["a"])):
        rid = _red(conn, f"1{i}:00")
        logs[rid] = "".join(f"[claude-test] pytest 진 테스트 · FAILED tests/test_{n}.py::t - E\n" for n in names) + RED
    s = merge_halts.today_halts(conn, NOW, _logs(logs))
    assert s["causes"] == [("test_a.py::t", 4), ("test_b.py::t", 3), ("test_c.py::t", 2)]


def test_non_halting_failures_and_other_days_are_not_counted(conn):
    _row(conn, "failed", "10:00", detail="충돌: main 와 머지 실패 — abort 했다")
    _row(conn, "failed", "10:10", detail="충돌: 게이트 중 충돌", gate_ok=0)
    _row(conn, "failed", "10:20", detail=merge_worker._HOLDS_PREFIX + " — x")
    _row(conn, "failed", "10:30", detail="예상 못 한 오류 — boom")
    _row(conn, "canceled", "10:40", detail="사람이 내림 — 게이트 종료코드 1", gate_ok=0)
    _red(conn, "2026-12-07T23:50:00")            # 어제 끝난 빨강
    s = merge_halts.today_halts(conn, NOW, _logs({}))
    assert s["n"] == 0
    assert merge_halts.halt_line(s) == ""


def test_sync_conflict_and_red_verdict_in_log_count(conn):
    a = _row(conn, "failed", "10:00", detail=f"{merge_worker.SYNC_HALT}: upstream/main 를 main 에 merge 하지 못했다")
    b = _row(conn, "failed", "11:00", detail="게이트 종료코드 1")       # 진행 표에 게이트 결과가 없어도 로그 판정
    _row(conn, "merged", "11:30", gate_ok=1)
    s = merge_halts.today_halts(conn, NOW, _logs({b: RED}))
    assert s["n"] == 2
    assert dict(s["causes"]) == {merge_worker.SYNC_HALT: 1, merge_halts.UNKNOWN: 1}
    assert a


def test_gate_timeout_without_lines_is_load(conn):
    _row(conn, "failed", "10:00", detail="게이트 타임아웃(1200초)", gate_ok=0, timeout=1)
    s = merge_halts.today_halts(conn, NOW, _logs({}))
    assert (s["n"], s["causes"], s["load"]) == (1, [], 1)
    assert merge_halts.halt_line(s) == "오늘 정지(지난 것) — edge 1번 · 300분(부하 1), 지금은 풀림"


def test_gradle_failed_lines_name_the_test():
    log = ("> Task :webapp-manager:test FAILED\n"
           "docs-src 브랜드 게이트 검증 > 고객용 문서는 브랜드 게이트를 갖는다 FAILED\n"
           "BUILD FAILED in 9m 47s\n  FAILED 행 : 1\n")
    assert merge_halts.causes(log) == (["고객용 문서는 브랜드 게이트를 갖는다"], 0)


def test_halt_line_text():
    by = {"watchdog": {"n": 11, "minutes": 184,
                       "causes": [("test_base_path.py::t", 5), ("발행 검사", 2), ("x.py::y", 1)], "load": 2}}
    s = {"n": 11, "minutes": 184, "causes": by["watchdog"]["causes"], "load": 2, "by": by}
    assert merge_halts.halt_line(s, labels={"watchdog": "관제소"}) == (
        "오늘 정지(지난 것) — 관제소 11번 · 184분(원인 test_base_path.py::t 5 · 발행 검사 2 · x.py::y 1 · 부하 2), 지금은 풀림")
    assert merge_halts.halt_line({"n": 0, "minutes": 0, "causes": [], "load": 0, "by": {}}) == ""


# ── 화면 ────────────────────────────────────────────────────────────────────────

def _done_sec(html):
    i = html.index('data-sec="done"')
    return html[i:html.index("</section>", i)]


def test_page_shows_line_under_done_head(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "gate"))
    now = dt.datetime.now().replace(microsecond=0)
    start = (now - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S")
    end = (now - dt.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
    if start[:10] != now.strftime("%Y-%m-%d"):
        pytest.skip("자정 30분 안 — 오늘 행을 못 만든다")
    rid = _red(conn, start)
    _row(conn, "merged", end, gate_ok=1)
    gatelog.write(rid, "[claude-test] pytest 진 테스트 · FAILED tests/test_q.py::test_<b> - E\n" + RED)
    sec = _done_sec(merge_queue.render_page("T"))
    assert ('<p class="mq-halts">오늘 정지(지난 것) — EdgeSquare 1번 · 20분(원인 test_q.py::test_&lt;b&gt; 1), '
            '지금은 풀림 · 다른 1줄은 0번</p>') in sec
    assert sec.index("mq-sec-h") < sec.index("mq-halts") < sec.index("mq-list")
    assert 'class="mq-halts"' not in merge_queue.render_page("T", show_all=True)


def test_page_without_halts_has_no_line(conn):
    _row(conn, "merged", dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), gate_ok=1)
    assert 'class="mq-halts"' not in merge_queue.render_page("T")


def test_halt_count_failure_does_not_break_page(conn, monkeypatch):
    _row(conn, "merged", dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), gate_ok=1)

    def boom(*_a, **_k):
        raise RuntimeError("x")
    monkeypatch.setattr(merge_halts, "today_halts", boom)
    html = merge_queue.render_page("T")
    assert 'data-sec="done"' in html and 'class="mq-halts"' not in html


# ── 줄마다(이슈 #20179 판 3 작업 4) ─────────────────────────────────────────────

def _two_lanes():
    import config
    other = next(k for k in config.MERGE_REPOS if k != config.MERGE_REPO_DEFAULT)
    return config.MERGE_REPO_DEFAULT, other


def test_by_lane_counts_minutes_causes_and_sums_to_total(conn):
    """두 줄에 섞인 정지 — 줄마다 수·분·원인·부하를 가르고, 줄 합이 지금 셈(합)과 같다. 오늘 머지도 줄마다 센다."""
    edge, other = _two_lanes()
    a = _red(conn, "10:00")
    b = _red(conn, "10:30", repo=other)
    _row(conn, "merged", "10:20", gate_ok=1)                 # edge 정지 a 를 끝낸다(20분)
    c = _red(conn, "11:00")
    _row(conn, "merged", "11:39", gate_ok=1)                 # edge 정지 c 39분
    _row(conn, "merged", "11:00", gate_ok=1, repo=other)     # other 정지 b 30분
    _row(conn, "merged", "2026-12-07T23:00:00", gate_ok=1)   # 어제 머지 — 오늘 머지에 안 든다
    logs = {a: "[claude-test] pytest 진 테스트 · FAILED tests/test_a.py::test_x - E\n" + RED,
            b: "[claude-test] pytest : 실패 · pytest 타임아웃(900초)\n" + RED,
            c: "[claude-test] pytest 진 테스트 · FAILED tests/test_a.py::test_x - E\n"
               "[claude-test] pytest 진 테스트 · FAILED tests/test_c.py::test_z - E\n" + RED}
    s = merge_halts.today_halts(conn, NOW, _logs(logs))
    assert (s["n"], s["minutes"], s["load"]) == (3, 20 + 39 + 30, 1)
    assert s["by"][edge] == {"n": 2, "minutes": 59, "causes": [("test_a.py::test_x", 2), ("test_c.py::test_z", 1)],
                             "load": 0}
    assert s["by"][other] == {"n": 1, "minutes": 30, "causes": [], "load": 1}
    assert sum(v["n"] for v in s["by"].values()) == s["n"]
    assert sum(v["minutes"] for v in s["by"].values()) == s["minutes"]
    assert sum(v["load"] for v in s["by"].values()) == s["load"]
    assert s["merged"] == {edge: 2, other: 1}


def test_by_lane_is_empty_without_halts(conn):
    _row(conn, "merged", "10:00", gate_ok=1)
    s = merge_halts.today_halts(conn, NOW, _logs({}))
    assert s["n"] == 0 and s["by"] == {}
    assert s["merged"] == {_two_lanes()[0]: 1}


def test_memo_does_not_reread_finished_logs_and_stays_bounded(conn):
    """기억한 끝난 행은 게이트 로그를 다시 안 읽는다 — 4초 조각이 줄 표를 다시 그린다. 오늘 실패 밖 id 는 버린다."""
    a = _red(conn, "10:00")
    b = _red(conn, "11:00")
    _row(conn, "merged", "11:30", gate_ok=1)
    reads = []
    logs = {a: "[claude-test] pytest 진 테스트 · FAILED tests/test_a.py::test_x - E\n" + RED, b: RED}

    def reader(rid):
        reads.append(rid)
        return logs.get(rid)
    memo = {999999: ("2026-12-07T10:00:00", "옛 행", (True, [], 0))}
    first = merge_halts.today_halts(conn, NOW, reader, memo=memo)
    assert sorted(reads) == sorted([a, b])
    second = merge_halts.today_halts(conn, NOW, reader, memo=memo)
    assert sorted(reads) == sorted([a, b])                 # 두 번째는 로그를 안 읽는다
    assert first == second
    assert set(memo) == {a, b}                              # 오늘 실패 밖 id 는 버렸다
    # 같은 번호가 다른 행이 되면(끝난 시각이 바뀌면) 기억을 쓰지 않고 다시 읽는다
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", ("2026-12-08T12:00:00", a))
    conn.commit()
    tracker.merge_progress_set(conn, a, finished_at="2026-12-08T12:00:00")
    merge_halts.today_halts(conn, NOW, reader, memo=memo)
    assert reads.count(a) == 2 and reads.count(b) == 1


def test_memo_skips_rows_without_log(conn):
    """로그가 아직 없는 행(None)은 기억하지 않는다 — 나중에 로그가 생기면 판정이 바뀔 수 있다."""
    a = _row(conn, "failed", "10:00", detail="게이트 종료코드 1")
    memo = {}
    assert merge_halts.today_halts(conn, NOW, _logs({}), memo=memo)["n"] == 0
    assert a not in memo
    assert merge_halts.today_halts(conn, NOW, _logs({a: RED}), memo=memo)["n"] == 1


def _today_red(conn, ago_start=30, ago_end=10, **kw):
    now = dt.datetime.now().replace(microsecond=0)
    start = (now - dt.timedelta(minutes=ago_start)).strftime("%Y-%m-%dT%H:%M:%S")
    if start[:10] != now.strftime("%Y-%m-%d"):
        pytest.skip("자정 30분 안 — 오늘 행을 못 만든다")
    rid = _red(conn, start, **kw)
    _row(conn, "merged", (now - dt.timedelta(minutes=ago_end)).strftime("%Y-%m-%dT%H:%M:%S"), gate_ok=1, **kw)
    return rid, now


def test_queue_facts_carries_lane_today_and_reuses_memo(conn, tmp_path, monkeypatch):
    """줄 표 4초 조각(`queue_facts`)이 거듭 돌아도 끝난 실패 행의 게이트 로그는 한 번만 읽는다(`_HALT_MEMO`)."""
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "gate"))
    monkeypatch.setattr(merge_queue, "_HALT_MEMO", {})
    rid, now = _today_red(conn)
    gatelog.write(rid, RED)
    reads = []
    real = gatelog.read
    monkeypatch.setattr(gatelog, "read", lambda r: reads.append(r) or real(r))
    f1 = merge_queue.queue_facts(conn, now)
    f2 = merge_queue.queue_facts(conn, now)
    assert reads == [rid]
    import config
    edge = config.MERGE_REPO_DEFAULT
    assert f1["today"][edge] == f2["today"][edge] == {"merged": 1, "halts": 1, "minutes": 20}
    assert all(f1["today"][k] == {"merged": 0, "halts": 0, "minutes": 0} for k in config.MERGE_REPOS if k != edge)
    assert f1["halts_today"]["n"] == 1


def test_page_line_says_still_halted_for_a_lane_that_is_halted_now(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "gate"))
    monkeypatch.setattr(merge_queue, "_HALT_MEMO", {})
    import config
    rid, _now = _today_red(conn)
    gatelog.write(rid, RED)
    tracker.setting_set(conn, merge_worker.halt_key(config.MERGE_REPO_DEFAULT), "게이트 red — 큐 9 다시 빨강")
    sec = _done_sec(merge_queue.render_page("T"))
    assert ('<p class="mq-halts">오늘 정지(지난 것) — EdgeSquare 1번 · 20분(원인 게이트 빨강 1), 지금도 정지 · '
            '다른 1줄은 0번</p>') in sec


_LBL = {"edge": "EdgeSquare", "claude": "claude-home", "watchdog": "관제소", "edge-vapid": "VAPID"}


def _sum(by):
    return {"n": sum(v["n"] for v in by.values()), "minutes": sum(v["minutes"] for v in by.values()),
            "causes": [], "load": sum(v["load"] for v in by.values()), "by": by}


def test_halt_line_one_lane():
    by = {"watchdog": {"n": 2, "minutes": 39, "causes": [("test_a.py::t", 1), ("발행 검사", 1)], "load": 0}}
    assert merge_halts.halt_line(_sum(by), labels=_LBL) == (
        "오늘 정지(지난 것) — 관제소 2번 · 39분(원인 test_a.py::t 1 · 발행 검사 1), 지금은 풀림 · 다른 3줄은 0번")


def test_halt_line_two_lanes_and_still_halted():
    by = {"watchdog": {"n": 2, "minutes": 39, "causes": [("test_a.py::t", 2)], "load": 0},
          "edge": {"n": 1, "minutes": 5, "causes": [], "load": 1}}
    assert merge_halts.halt_line(_sum(by), halted={"edge"}, labels=_LBL) == (
        "오늘 정지(지난 것) — EdgeSquare 1번 · 5분(부하 1), 지금도 정지 · "
        "관제소 2번 · 39분(원인 test_a.py::t 2), 지금은 풀림 · 다른 2줄은 0번")


def test_halt_line_all_lanes_halted_has_no_rest_and_zero_is_empty():
    by = {"edge": {"n": 1, "minutes": 5, "causes": [("x.py::y", 1)], "load": 0}}
    assert merge_halts.halt_line(_sum(by), halted=("edge",), labels={"edge": "EdgeSquare"}) == (
        "오늘 정지(지난 것) — EdgeSquare 1번 · 5분(원인 x.py::y 1), 지금도 정지")
    assert merge_halts.halt_line(_sum(by)) == "오늘 정지(지난 것) — edge 1번 · 5분(원인 x.py::y 1), 지금은 풀림"
    assert merge_halts.halt_line(_sum({})) == ""
    bare = {"edge": {"n": 1, "minutes": 5, "causes": [], "load": 0}}
    assert merge_halts.halt_line(_sum(bare)) == "오늘 정지(지난 것) — edge 1번 · 5분, 지금은 풀림"
    assert merge_halts.halt_line(None) == ""


def test_halt_line_only_one_lane():
    """보는 저장소를 고르면 그 줄 조각만 — 「다른 N줄은 0번」 없이, 그 줄에 정지가 없으면 빈 글(이슈 #20179 판단 62)."""
    by = {"watchdog": {"n": 2, "minutes": 39, "causes": [("test_a.py::t", 2)], "load": 0},
          "edge": {"n": 1, "minutes": 5, "causes": [], "load": 1}}
    assert merge_halts.halt_line(_sum(by), halted={"edge"}, labels=_LBL, only="watchdog") == (
        "오늘 정지(지난 것) — 관제소 2번 · 39분(원인 test_a.py::t 2), 지금은 풀림")
    assert merge_halts.halt_line(_sum(by), halted={"edge"}, labels=_LBL, only="edge") == (
        "오늘 정지(지난 것) — EdgeSquare 1번 · 5분(부하 1), 지금도 정지")
    assert merge_halts.halt_line(_sum(by), labels=_LBL, only="claude") == ""
    assert merge_halts.halt_line(_sum(by), only="edge") == "오늘 정지(지난 것) — edge 1번 · 5분(부하 1), 지금은 풀림"

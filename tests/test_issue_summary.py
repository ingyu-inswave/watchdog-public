"""요약설명(이슈 #552) — 저장·입력 묶음·호출·낡음·카드·라우트 그물.

라이브 sonnet 호출은 여기서 안 든다(계획·라이브 확인 단계에서 1회씩 실측).
여기 그물은 "두 번 눌러도 한 판인가 / 묵은 running 을 풀어 주는가 / 빈 인자가
원격 셸에서 살아남는가 / 실패가 화면에서 사라지지 않는가 / 요약 본문이 esc
되는가 / 토큰 없이 못 여는가" 다."""
import datetime
import json
import os
import sqlite3
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import defaults
import driver
import helpers
import tracker

# 과제 1 의 저장 계층은 시계를 안 읽는다 — now·cutoff 를 둘 다 주입하므로 절대
# 날짜여도 달력 도달일에 뒤집히지 않는다.
NOW = "2026-09-15T10:00:00"
CUT = "2026-09-15T09:55:00"
GONE = "중단됨 — 콘솔 재시작 추정"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _start(conn, iid, now=NOW, cutoff=CUT):
    return tracker.summary_start(conn, iid, "sonnet", now=now, cutoff=cutoff,
                                 abandoned=GONE)


def test_summary_start_opens_running_row(conn):
    iid = tracker.create(conn, "요약 대상", size="M")
    sid = _start(conn, iid)
    rows = tracker.summaries_for(conn, iid)
    assert [r["id"] for r in rows] == [sid]
    r = rows[0]
    assert (r["state"], r["model"], r["started"], r["finished"]) == (
        "running", "sonnet", NOW, None)
    assert (r["body"], r["error"], r["basis"]) == ("", "", "{}")


def test_summary_start_refuses_while_alive_including_boundary(conn):
    """살아 있는 running 이 있으면 새 판을 안 연다. 경계(started == cutoff)도
    살아 있는 쪽이다 — 300초째 누른 버튼이 두 번째 판을 열면 안 된다."""
    iid = tracker.create(conn, "두 번 누름", size="M")
    sid = _start(conn, iid, now="2026-09-15T10:00:00", cutoff="2026-09-15T09:55:00")
    assert _start(conn, iid, now="2026-09-15T10:05:00",
                  cutoff="2026-09-15T10:00:00") is None
    assert [r["id"] for r in tracker.summaries_for(conn, iid)] == [sid]


def test_summary_start_closes_abandoned_and_reopens(conn):
    """콘솔 재시작으로 스레드가 죽어 묶인 running 은 error 로 닫고 새 판을 연다 —
    안 풀면 그 이슈의 버튼이 영원히 막힌다."""
    iid = tracker.create(conn, "묵은 판", size="M")
    old = _start(conn, iid, now="2026-09-15T10:00:00", cutoff="2026-09-15T09:55:00")
    new = _start(conn, iid, now="2026-09-15T10:05:01", cutoff="2026-09-15T10:00:01")
    assert new is not None and new != old
    rows = {r["id"]: r for r in tracker.summaries_for(conn, iid)}
    assert (rows[old]["state"], rows[old]["error"], rows[old]["finished"]) == (
        "error", GONE, "2026-09-15T10:05:01")
    assert rows[new]["state"] == "running"


def test_summary_start_scoped_to_issue(conn):
    a, b = tracker.create(conn, "A", size="M"), tracker.create(conn, "B", size="M")
    assert _start(conn, a) is not None
    assert _start(conn, b) is not None      # 남의 이슈의 running 은 상관없다


def test_summary_start_single_winner_under_concurrency():
    """폰에서 두 번 탭하면 요청이 콘솔의 다른 스레드로 겹친다(ThreadingHTTPServer).
    조회와 삽입이 한 문장이라 몇 개가 겹쳐도 running 은 하나다."""
    c0 = tracker.connect()
    iid = tracker.create(c0, "경합", size="M")
    c0.close()
    barrier = threading.Barrier(8)
    got, errors = [], []

    def worker():
        c = tracker.connect()
        try:
            barrier.wait()
            got.append(_start(c, iid))
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    assert len([g for g in got if g is not None]) == 1
    c = tracker.connect()
    try:
        assert len(tracker.summaries_for(c, iid)) == 1
    finally:
        c.close()


def test_summary_finish_closes_only_running(conn):
    iid = tracker.create(conn, "닫기", size="M")
    sid = _start(conn, iid)
    assert tracker.summary_finish(
        conn, sid, state="done", body="### 무엇을\n요약", basis={"logs": 2},
        cost_usd=0.02, duration_ms=1500, now="2026-09-15T10:00:30") is True
    r = tracker.summaries_for(conn, iid)[0]
    assert (r["state"], r["body"], r["finished"]) == (
        "done", "### 무엇을\n요약", "2026-09-15T10:00:30")
    assert json.loads(r["basis"]) == {"logs": 2}
    assert (r["cost_usd"], r["duration_ms"]) == (0.02, 1500)
    # 이미 닫힌 행을 늦게 끝난 스레드가 덮지 못한다.
    assert tracker.summary_finish(conn, sid, state="error", error="늦은 실패") is False
    assert tracker.summaries_for(conn, iid)[0]["state"] == "done"


def test_summary_finish_rejects_unknown_state(conn):
    iid = tracker.create(conn, "상태", size="M")
    sid = _start(conn, iid)
    with pytest.raises(ValueError):
        tracker.summary_finish(conn, sid, state="running")


def test_summaries_for_newest_first_and_scoped(conn):
    a, b = tracker.create(conn, "A", size="M"), tracker.create(conn, "B", size="M")
    s1 = _start(conn, a)
    tracker.summary_finish(conn, s1, state="error", error="x")
    s2 = _start(conn, a)
    _start(conn, b)
    assert [r["id"] for r in tracker.summaries_for(conn, a)] == [s2, s1]


def test_issue_delete_keeps_summaries_like_logs(conn):
    """spec §2.4 — 삭제·병합 경로가 issue_log 를 지우면 요약도 같은 자리에서
    지운다. 계획 시점 grep: `tracker.delete` 는 issue_log 를 남기고 병합 롤백도
    그 delete 를 탄다 → 요약도 남긴다. 누가 delete 에 로그 청소를 넣는 날 이
    테스트가 요약의 운명도 함께 정하게 만든다."""
    iid = tracker.create(conn, "지울 이슈", size="M")
    tracker.add_log(conn, iid, "로그 한 줄")
    _start(conn, iid)
    assert tracker.delete(conn, iid) is True
    logs_left = conn.execute(
        "SELECT COUNT(*) FROM issue_log WHERE issue_id=?", (iid,)).fetchone()[0]
    sums_left = conn.execute(
        "SELECT COUNT(*) FROM issue_summary WHERE issue_id=?", (iid,)).fetchone()[0]
    assert (logs_left, sums_left) == (1, 1)


def test_merge_reqs_for_scoped_and_ordered(conn):
    a, b = tracker.create(conn, "A", size="M"), tracker.create(conn, "B", size="M")
    m1 = tracker.merge_req_create(conn, a, "i552-one", "pytest 초록", repo="claude")
    tracker.merge_req_create(conn, b, "i552-two", "pytest 초록", repo="claude")
    m3 = tracker.merge_req_create(conn, a, "i552-three", "pytest 초록", repo="claude")
    assert [r["id"] for r in tracker.merge_reqs_for(conn, a)] == [m1, m3]


def test_dependents_of_is_reverse_of_deps_of(conn):
    a, b = tracker.create(conn, "선행", size="M"), tracker.create(conn, "후행", size="M")
    assert tracker.add_dep(conn, b, a) is None
    assert [r["id"] for r in tracker.deps_of(conn, b)] == [a]
    assert [(r["id"], r["title"], r["state"])
            for r in tracker.dependents_of(conn, a)] == [(b, "후행", "open")]
    assert tracker.dependents_of(conn, b) == []


# ── 과제 2: argv · 출력 파서 · 표시 상태 ─────────────────────────────────
import shlex  # noqa: E402

import claude_run  # noqa: E402
import issue_summary  # noqa: E402
from config import CLAUDE_BIN  # noqa: E402


def _words(argv):
    """원격 셸이 받는 대로 쪼갠다 — ssh 는 SSH 뒤 인자를 공백으로 이어 원격 셸에 준다."""
    assert argv[:len(claude_run.SSH)] == claude_run.SSH
    assert len(argv) == len(claude_run.SSH) + 1, "원격 명령은 문자열 하나여야 한다"
    return shlex.split(argv[-1])


def _after(words, flag):
    return words[words.index(flag) + 1]


def test_argv_keeps_empty_isolation_args_through_remote_shell():
    """빈 인자가 원격 셸에서 살아남아야 한다. 계획 실측: 인용 없이 ssh 에 넘기면
    두 빈 칸이 사라져 --setting-sources 가 --tools 를 값으로 삼킨다."""
    w = _words(issue_summary.build_argv("sonnet"))
    assert _after(w, "--setting-sources") == ""
    assert _after(w, "--tools") == ""


def test_argv_carries_isolation_and_limits():
    w = _words(issue_summary.build_argv("sonnet"))
    assert w[0] == CLAUDE_BIN and w[1] == "-p"
    assert _after(w, "--model") == "sonnet"
    assert _after(w, "--output-format") == "json"
    assert "--no-session-persistence" in w
    assert _after(w, "--max-budget-usd") == "0.50"
    # 여러 줄·따옴표가 든 시스템 프롬프트가 원격에서 한 인자로 온전히 도착한다.
    assert _after(w, "--system-prompt") == issue_summary.SYSTEM_PROMPT


def test_argv_leaves_claude_bin_tilde_unquoted():
    """`~` 는 원격 셸이 풀어야 한다 — 인용하면 `'~/.local/bin/claude'` 라는 없는 파일이다."""
    assert issue_summary.build_argv("sonnet")[-1].startswith(CLAUDE_BIN + " ")


def test_argv_model_allowlist():
    for m in claude_run.SHORT_MODELS:
        assert _after(_words(issue_summary.build_argv(m)), "--model") == m
    for bad in ("", "gpt", "sonnet; rm -rf ~", None):
        with pytest.raises(ValueError):
            issue_summary.build_argv(bad)


def test_factory_argv_is_unchanged():
    """새 칸을 안 건드린 관제소의 argv — 글자까지 고정한다."""
    argv = issue_summary.build_argv("sonnet", "-")
    assert _words(argv) == [CLAUDE_BIN, "-p", "--model", "sonnet", "--output-format", "json", "--no-session-persistence",
                            "--setting-sources", "", "--tools", "", "--max-budget-usd", "0.50",
                            "--system-prompt", issue_summary.SYSTEM_PROMPT]
    assert argv[:-1] == claude_run.SSH and argv == issue_summary.build_argv("sonnet")
    assert issue_summary.build_argv("sonnet", "") == argv


def test_argv_carries_chosen_model_and_effort():
    for model, usd in (("haiku", "0.50"), ("opus", "1"), ("fable", "2")):
        w = _words(issue_summary.build_argv(model, "max"))
        assert (_after(w, "--model"), _after(w, "--effort"), _after(w, "--max-budget-usd")) == (model, "max", usd)
    with pytest.raises(ValueError):
        issue_summary.build_argv("sonnet", "extreme")


_OK = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "### 무엇을\n요약 본문\n", "total_cost_usd": 0.018953,
                  "duration_ms": 1452}, ensure_ascii=False)


def test_parse_output_success():
    assert issue_summary.parse_output(0, _OK, "") == {
        "state": "done", "body": "### 무엇을\n요약 본문", "error": "",
        "cost_usd": 0.018953, "duration_ms": 1452}


def test_parse_output_nonzero_rc_is_error_even_with_json():
    out = json.dumps({"is_error": False, "result": "부분 결과", "total_cost_usd": 0.01})
    r = issue_summary.parse_output(1, out, "ssh: connect refused")
    assert r["state"] == "error" and r["body"] == ""
    assert "종료코드 1" in r["error"] and "ssh: connect refused" in r["error"]
    assert r["cost_usd"] == 0.01          # 실패여도 쓴 돈은 남긴다


def test_parse_output_is_error_flag():
    out = json.dumps({"is_error": True, "subtype": "error_max_budget_usd",
                      "result": "Budget exceeded"})
    r = issue_summary.parse_output(0, out, "")
    assert r["state"] == "error" and "Budget exceeded" in r["error"]


def test_parse_output_missing_or_blank_result():
    for obj in ({"is_error": False}, {"is_error": False, "result": "  \n"},
                {"is_error": False, "result": 3}):
        r = issue_summary.parse_output(0, json.dumps(obj), "")
        assert r["state"] == "error" and "result" in r["error"], obj


def test_parse_output_not_json():
    for out in ("", "Error: not logged in", "[1, 2]"):
        r = issue_summary.parse_output(0, out, "꼬리")
        assert r["state"] == "error" and "JSON" in r["error"] and "꼬리" in r["error"], out


def test_parse_output_timeout():
    r = issue_summary.parse_output(None, "", "partial")
    assert r["state"] == "error" and "180초" in r["error"] and "partial" in r["error"]


def test_parse_output_stderr_tail_is_capped():
    r = issue_summary.parse_output(2, "", "x" * 5000 + "끝")
    assert r["error"].endswith("끝")
    assert r["error"].count("x") == 1999          # 꼬리 2,000자 = x 1,999 + 「끝」


def test_display_state_alive_window_boundary():
    """시작 뒤 300초까지는 도는 중, 301초부터 「중단됨」이다."""
    row = {"state": "running", "started": "2026-09-15T10:00:00"}
    assert issue_summary.display_state(row, now="2026-09-15T10:05:00") == "running"
    assert issue_summary.display_state(row, now="2026-09-15T10:05:01") == "abandoned"
    for st in ("done", "error"):
        assert issue_summary.display_state(
            {"state": st, "started": "2026-09-15T10:00:00"},
            now="2026-09-15T11:00:00") == st


# ── 과제 3: 입력 묶음 · 내용 지문 · 낡음 ────────────────────────────────

def _snap(**over):
    """순수 함수용 최소 스냅샷 — `snapshot()` 이 내는 키 전부."""
    s = {"issue": {"id": 7, "title": "제목", "body": "본문", "state": "open",
                   "prio": "normal", "tags": "", "due": None, "promised": None,
                   "created": "2026-09-01T10:00:00", "updated": "2026-09-02T10:00:00",
                   "parent_id": None},
         "projects": [], "logs": [], "decisions": [], "reports": [], "files": [],
         "commits": [], "merges": [], "sessions": [], "parent": None,
         "children": [], "deps": [], "dependents": []}
    s.update(over)
    return s


def _log(i, text):
    return {"id": i, "at": f"2026-09-01T10:{i // 60:02d}:{i % 60:02d}", "text": text}


def test_section_order_follows_spec():
    """spec §2.3 의 절 순서 — 머리 글자는 spec 에서 손으로 옮긴 값이다."""
    text, _ = issue_summary.summary_input(_snap())
    heads = ("## 메타", "## 본문", "## 결정 로그(시간순)", "## 결정(질문·상태·답)",
             "## 리포트", "## 첨부", "## 커밋", "## 머지 요청", "## 세션", "## 계보")
    pos = [text.index(h + "\n") for h in heads]
    assert pos == sorted(pos) and pos[0] == 0


def test_meta_section_lists_fields_and_project_branch():
    s = _snap(projects=[{"name": "관제소", "branch": "i552-summary"},
                        {"name": "EdgeSquare", "branch": ""}])
    s["issue"].update(tags="관제소,요약", due="2026-09-20", promised="2026-09-18",
                      prio="high")
    meta = issue_summary.summary_input(s)[0].split("\n\n", 1)[0]
    for want in ("#7", "제목", "열림", "높음", "관제소,요약", "2026-09-20",
                 "2026-09-18", "2026-09-01T10:00:00", "2026-09-02T10:00:00",
                 "관제소 (브랜치 i552-summary)", "EdgeSquare"):
        assert want in meta, want


def test_input_carries_record_from_db(conn):
    """실제 트래커 조작으로 채운 이슈 한 건 — 절마다 사실 하나씩이 묶음에 실린다."""
    parent = tracker.create(conn, "부모 이슈", size="M")
    iid = tracker.create(conn, "요약할 이슈", body="요건 본문", parent_id=parent, size="M")
    child = tracker.create(conn, "후속 이슈", parent_id=iid, size="M")
    dep = tracker.create(conn, "선행 이슈", size="M")
    later = tracker.create(conn, "후행 이슈", size="M")
    assert tracker.add_dep(conn, iid, dep) is None
    assert tracker.add_dep(conn, later, iid) is None
    tracker.add_log(conn, iid, "첫 로그")
    tracker.add_log(conn, iid, "둘째 로그")
    did = tracker.add_decision(conn, iid, title="어느 쪽?", body="", options=("A", "B"))
    tracker.answer_decision(conn, did, answer="A 로 간다", answer_opt=0, by="me")
    tracker.add_report(conn, iid, "1차 결과", 100)
    tracker.add_file(conn, iid, "증적.txt", 10)
    tracker.commit_add(conn, iid, "0c8a7f72f0c8a7f72f", subject="[#552] 설계")
    tracker.merge_req_create(conn, iid, "i552-summary", "pytest 초록", repo="claude")
    tracker.add_session(conn, iid, "subexec-1-summary", bg_id="deadbeef")
    text, basis = issue_summary.summary_input(issue_summary.snapshot(conn, iid))
    for want in ("요건 본문", "첫 로그", "둘째 로그", "어느 쪽?", "A 로 간다",
                 "1차 결과", "증적.txt", "0c8a7f72f [#552] 설계",
                 "claude:i552-summary → waiting", "subexec-1-summary · 발사",
                 f"부모: #{parent} 부모 이슈", f"후속: #{child} 후속 이슈",
                 f"선행: #{dep} 선행 이슈", f"후행: #{later} 후행 이슈"):
        assert want in text, want
    assert text.index("첫 로그") < text.index("둘째 로그")          # 시간순
    assert (basis["logs"], basis["reports"], basis["commits"], basis["decisions"]) == (2, 1, 1, 1)
    assert basis["truncated_logs"] == 0 and basis["chars"] == len(text)


def test_snapshot_none_for_missing_issue(conn):
    assert issue_summary.snapshot(conn, 424242) is None


def test_truncation_drops_oldest_logs_first():
    logs = [_log(i, f"로그{i:04d} " + "가" * 90) for i in range(1, 1001)]   # 약 12만 자
    text, basis = issue_summary.summary_input(_snap(logs=logs))
    n = basis["truncated_logs"]
    assert 0 < n < 1000
    assert len(text) <= 60_000
    assert "로그1000 " in text and "로그0001 " not in text      # 새것이 남고 옛것이 빠진다
    assert f"오래된 로그 {n}건을 뺐다" in text
    assert text.startswith("## 메타\n") and "- 제목: 제목" in text
    assert "## 본문\n본문\n" in text


def test_truncation_cuts_body_tail_after_logs_are_gone():
    logs = [_log(i, f"로그{i} " + "나" * 50) for i in range(1, 11)]
    s = _snap(logs=logs)
    # 끝 표식은 절단 표식 문구(「본문 꼬리를 잘랐다」)와 겹치지 않는 낱말이어야 한다 —
    # 「꼬리」로 두면 잘렸어도 표식 문구가 그 낱말을 들고 있어 늘 실패한다(실행 중 실측).
    s["issue"]["body"] = "머리" + "다" * 100_000 + "끝표식"
    text, basis = issue_summary.summary_input(s)
    assert basis["truncated_logs"] == 10
    assert len(text) == 60_000
    assert "머리" in text and "끝표식" not in text
    assert "본문 꼬리를 잘랐다" in text and "(남은 로그 없음)" in text


def test_truncation_last_resort_keeps_cap_and_meta():
    decs = [{"id": i, "seq": i, "title": "결" * 200, "state": "open",
             "answer": "", "answer_opt": None} for i in range(1, 400)]   # 결정 절만 8만 자
    text, _ = issue_summary.summary_input(_snap(decisions=decs))
    assert len(text) == 60_000
    assert text.startswith("## 메타\n") and text.rstrip().endswith("뒷부분을 잘랐다)")


def test_small_input_is_not_truncated():
    text, basis = issue_summary.summary_input(_snap(logs=[_log(1, "하나")]))
    assert basis["truncated_logs"] == 0
    assert "잘랐다" not in text and "뺐다" not in text


def _basis_now(conn, iid):
    return issue_summary.content_basis(issue_summary.snapshot(conn, iid))


def test_stale_ignores_updated_and_ordering_changes(conn):
    """낡음은 내용 축만 본다. 계획 시점 grep: 태그·상태 전이는 `updated` 를 올리지만
    내용은 그대로다 — 순서·고정·태그·상태·`updated` 만 바뀌면 낡음이 아니다."""
    iid = tracker.create(conn, "순서만 바뀜", body="본문", size="M")
    old = _basis_now(conn, iid)
    tracker.reorder(conn, [iid])
    tracker.set_pinned(conn, iid, True)
    tracker.update(conn, iid, tags="관제소,wait:push")
    tracker.update(conn, iid, state="doing")
    conn.execute("UPDATE issue SET updated='2099-01-01T00:00:00' WHERE id=?", (iid,))
    conn.commit()
    assert issue_summary.stale_axes(old, _basis_now(conn, iid)) == []


def test_stale_detects_log_add_edit_delete(conn):
    iid = tracker.create(conn, "로그", size="M")
    lid = tracker.add_log(conn, iid, "처음")
    old = _basis_now(conn, iid)
    tracker.add_log(conn, iid, "추가")
    assert issue_summary.stale_axes(old, _basis_now(conn, iid)) == ["로그 +1"]
    old = _basis_now(conn, iid)
    tracker.log_update(conn, iid, lid, "고침")          # 건수는 같다 — 해시만 잡는다
    assert issue_summary.stale_axes(old, _basis_now(conn, iid)) == ["로그 변경"]
    old = _basis_now(conn, iid)
    tracker.log_delete(conn, iid, lid)
    assert issue_summary.stale_axes(old, _basis_now(conn, iid)) == ["로그 -1"]


def test_stale_detects_body_report_commit_decision(conn):
    iid = tracker.create(conn, "내용", body="처음 본문", size="M")
    did = tracker.add_decision(conn, iid, title="고를 것", body="")
    old = _basis_now(conn, iid)
    tracker.update(conn, iid, body="바뀐 본문")
    tracker.add_report(conn, iid, "결과", 10)
    tracker.commit_add(conn, iid, "abcdef1234567", subject="커밋")
    tracker.answer_decision(conn, did, answer="이쪽", by="me")
    assert issue_summary.stale_axes(old, _basis_now(conn, iid)) == [
        "본문·제목 변경", "리포트 +1", "커밋 +1", "결정 변경"]


def test_stale_when_basis_missing_keys():
    """판정할 수 없는 요약(깨진·옛 basis)을 신선하다고 말하지 않는다."""
    assert issue_summary.stale_axes({}, issue_summary.content_basis(_snap())) == [
        "본문·제목 변경", "로그 변경", "리포트 변경", "커밋 변경", "결정 변경"]


# ── 과제 4: 실행 ─────────────────────────────────────────────────────────
import subprocess  # noqa: E402

from helpers import _REAL_SUMMARY_SPAWN  # noqa: E402


def _ago(sec):
    """지금에서 sec 초 전(로컬 ISO 초) — 시계를 읽는 코드에 절대 날짜를 주지 않는다."""
    return (datetime.datetime.now()
            - datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")


def test_request_opens_row_and_spawns(conn, _isolate_issue_summary):
    iid = tracker.create(conn, "요약 요청", size="M")
    sid, why = issue_summary.request(iid)
    assert why == "" and sid is not None
    assert _isolate_issue_summary == [(sid, iid, "sonnet")]
    assert tracker.summaries_for(conn, iid)[0]["state"] == "running"


def test_request_missing_issue(_isolate_issue_summary):
    assert issue_summary.request(424242) == (None, "missing")
    assert _isolate_issue_summary == []


def test_request_busy_while_alive(conn, _isolate_issue_summary):
    iid = tracker.create(conn, "연타", size="M")
    first, _ = issue_summary.request(iid)
    assert issue_summary.request(iid) == (None, "busy")
    assert [c[0] for c in _isolate_issue_summary] == [first]


def test_request_reopens_after_alive_window(conn, _isolate_issue_summary):
    iid = tracker.create(conn, "재시작 뒤", size="M")
    old, _ = issue_summary.request(iid, now=_ago(301))
    new, why = issue_summary.request(iid)
    assert why == "" and new != old
    rows = {r["id"]: r for r in tracker.summaries_for(conn, iid)}
    assert (rows[old]["state"], rows[old]["error"]) == (
        "error", "중단됨 — 콘솔 재시작 추정")


def test_request_closes_row_when_thread_cannot_start(conn, monkeypatch):
    iid = tracker.create(conn, "스레드 실패", size="M")

    def boom(sid, iid_, model):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(issue_summary, "_spawn", boom)
    assert issue_summary.request(iid) == (None, "spawn")
    r = tracker.summaries_for(conn, iid)[0]
    assert r["state"] == "error" and "can't start new thread" in r["error"]


def test_request_rejects_unknown_model_before_opening_row(conn, _isolate_issue_summary):
    iid = tracker.create(conn, "모델", size="M")
    with pytest.raises(ValueError):
        issue_summary.request(iid, model="gpt")
    assert tracker.summaries_for(conn, iid) == [] and _isolate_issue_summary == []


def test_settings_pick_model_on_request_and_effort_on_call(conn, _isolate_issue_summary):
    iid = tracker.create(conn, "고른 모델", size="M")
    defaults.put(conn, "brief.model", "opus")
    sid = _open(iid)
    assert _isolate_issue_summary[-1][-1] == "opus" and tracker.summaries_for(conn, iid)[0]["model"] == "opus"
    defaults.put(conn, "brief.effort", "max")
    seen = {}

    def fake(argv, stdin_text):
        seen["argv"] = argv
        return 0, _OK, ""
    issue_summary.run_job(sid, iid, "opus", run=fake)
    assert seen["argv"] == issue_summary.build_argv("opus", "max")


def test_unreadable_settings_fall_back_to_factory(conn, _isolate_issue_summary, monkeypatch):
    real = defaults.get

    def get(c, key, user=None):
        if key.startswith("brief."):
            raise sqlite3.OperationalError("database is locked")
        return real(c, key, user)
    monkeypatch.setattr(defaults, "get", get)
    iid = tracker.create(conn, "못 읽는 설정", size="M")
    sid = _open(iid)
    seen = {}

    def fake(argv, stdin_text):
        seen["argv"] = argv
        return 0, _OK, ""
    issue_summary.run_job(sid, iid, "sonnet", run=fake)
    assert seen["argv"] == issue_summary.build_argv("sonnet")
    assert tracker.summaries_for(conn, iid)[0]["state"] == "done"


def _open(iid):
    sid, why = issue_summary.request(iid)
    assert why == ""
    return sid


def test_run_job_success_records_body_basis_cost(conn):
    # 표식 낱말은 시스템 프롬프트와 겹치지 않아야 한다 — 프롬프트가 「요건」·「결정
    # 로그」를 들고 있어, 그 낱말로 "argv 엔 없다" 를 재면 늘 실패한다(실행 중 실측).
    iid = tracker.create(conn, "성공할 요약", body="본문표식QX7", size="M")
    tracker.add_log(conn, iid, "로그표식QX7")
    sid = _open(iid)
    seen = {}

    def fake(argv, stdin_text):
        seen["argv"], seen["stdin"] = argv, stdin_text
        return 0, _OK, ""
    issue_summary.run_job(sid, iid, "sonnet", run=fake)
    assert seen["argv"] == issue_summary.build_argv("sonnet")
    assert "본문표식QX7" in seen["stdin"] and "로그표식QX7" in seen["stdin"]  # 입력은 stdin
    joined = " ".join(seen["argv"])
    assert "본문표식QX7" not in joined and "로그표식QX7" not in joined        # argv 엔 없다
    r = tracker.summaries_for(conn, iid)[0]
    assert (r["state"], r["body"], r["cost_usd"], r["duration_ms"]) == (
        "done", "### 무엇을\n요약 본문", 0.018953, 1452)
    b = json.loads(r["basis"])
    assert b["logs"] == 1 and b["chars"] == len(seen["stdin"]) and r["finished"]


def test_run_job_records_parser_error(conn):
    iid = tracker.create(conn, "실패할 요약", size="M")
    sid = _open(iid)
    issue_summary.run_job(sid, iid, "sonnet", run=lambda a, s: (1, "", "Not logged in"))
    r = tracker.summaries_for(conn, iid)[0]
    assert r["state"] == "error" and "Not logged in" in r["error"]


def test_run_job_timeout_decodes_partial_stderr(conn):
    """계획 실측: `subprocess.run(encoding=…)` 이어도 TimeoutExpired.stderr 는 bytes 다."""
    iid = tracker.create(conn, "상한", size="M")
    sid = _open(iid)

    def slow(argv, stdin_text):
        raise subprocess.TimeoutExpired(argv, 180, output=b"",
                                        stderr="느린 꼬리".encode())
    issue_summary.run_job(sid, iid, "sonnet", run=slow)
    r = tracker.summaries_for(conn, iid)[0]
    assert r["state"] == "error" and "180초" in r["error"] and "느린 꼬리" in r["error"]


def test_run_job_never_leaves_running_on_crash(conn):
    iid = tracker.create(conn, "터짐", size="M")
    sid = _open(iid)

    def crash(argv, stdin_text):
        raise OSError("ssh 를 못 찾았다")
    issue_summary.run_job(sid, iid, "sonnet", run=crash)
    r = tracker.summaries_for(conn, iid)[0]
    assert r["state"] == "error" and "ssh 를 못 찾았다" in r["error"]


def test_run_job_issue_vanished(conn):
    iid = tracker.create(conn, "사라짐", size="M")
    sid = _open(iid)
    tracker.delete(conn, iid)
    issue_summary.run_job(sid, iid, "sonnet",
                          run=lambda a, s: pytest.fail("부르면 안 된다"))
    r = tracker.summaries_for(conn, iid)[0]
    assert r["id"] == sid and r["state"] == "error" and "사라졌다" in r["error"]


def test_summary_job_leaves_issue_log_and_updated_alone(conn):
    """요약이 로그를 쓰거나 updated 를 올리면 자기 자신을 낡게 만든다."""
    iid = tracker.create(conn, "자기 자신을 낡게 하지 않는다", size="M")
    tracker.add_log(conn, iid, "기존 로그")
    before = (tracker.get(conn, iid)["updated"],
              [l["id"] for l in tracker.logs(conn, iid)])
    sid = _open(iid)
    issue_summary.run_job(sid, iid, "sonnet", run=lambda a, s: (0, _OK, ""))
    assert (tracker.get(conn, iid)["updated"],
            [l["id"] for l in tracker.logs(conn, iid)]) == before
    r = tracker.summaries_for(conn, iid)[0]
    cur = issue_summary.content_basis(issue_summary.snapshot(conn, iid))
    assert issue_summary.stale_axes(json.loads(r["basis"]), cur) == []


def test_real_spawn_runs_job_on_daemon_thread(monkeypatch):
    got, done = {}, threading.Event()

    def fake_job(sid, iid, model):
        got.update(sid=sid, iid=iid, model=model,
                   daemon=threading.current_thread().daemon)
        done.set()
    monkeypatch.setattr(issue_summary, "run_job", fake_job)
    _REAL_SUMMARY_SPAWN(11, 22, "sonnet")
    assert done.wait(5)
    assert got == {"sid": 11, "iid": 22, "model": "sonnet", "daemon": True}


def test_handle_status_vocabulary(conn):
    iid = tracker.create(conn, "상태", size="M")
    code, text = issue_summary.handle_status(iid)
    assert code == 200 and json.loads(text)["state"] == "none"
    sid, _ = issue_summary.request(iid, now=_ago(10))
    assert json.loads(issue_summary.handle_status(iid)[1])["state"] == "running"
    tracker.summary_finish(conn, sid, state="done", body="요약")
    j = json.loads(issue_summary.handle_status(iid)[1])
    assert j["state"] == "done" and j["id"] == sid and "body" not in j
    old = tracker.create(conn, "묵은 상태", size="M")
    issue_summary.request(old, now=_ago(301))
    assert json.loads(issue_summary.handle_status(old)[1])["state"] == "abandoned"
    assert issue_summary.handle_status(424242)[0] == 404


# ── 과제 5: 카드 · 상세 배치 · API ──────────────────────────────────────
import issues  # noqa: E402


def _card(conn, iid, now=None):
    return issue_summary.render_card(
        "TOK", iid, "/issues", f"/issues/{iid}", tracker.summaries_for(conn, iid),
        issue_summary.snapshot(conn, iid), now=now)


def _done(conn, iid, body="### 무엇을\n요약 본문", basis=None, cost=0.0123, dur=21400):
    sid, why = issue_summary.request(iid)
    assert why == ""
    if basis is None:
        basis = issue_summary.summary_input(issue_summary.snapshot(conn, iid))[1]
    tracker.summary_finish(conn, sid, state="done", body=body, basis=basis,
                           cost_usd=cost, duration_ms=dur)
    return sid


def test_card_names_the_chosen_model_and_drops_the_time_estimate_when_changed(conn):
    iid = tracker.create(conn, "요약 안내", size="M")
    html = _card(conn, iid)
    assert "Sonnet 모델이 읽고" in html and "30초 안팎" in html
    defaults.put(conn, "brief.model", "opus")
    html = _card(conn, iid)
    assert "Opus 모델이 읽고" in html and "Sonnet" not in html and "30초 안팎" not in html
    defaults.put(conn, "brief.model", "sonnet")
    defaults.put(conn, "brief.effort", "max")
    html = _card(conn, iid)
    assert "Sonnet 모델이 읽고" in html and "30초 안팎" not in html and "모델과 effort 에 따라" in html


def test_card_none_state_offers_start_form_with_token_and_back(conn):
    iid = tracker.create(conn, "요약 없음", size="M")
    html = _card(conn, iid)
    assert html.startswith('<details class="id-msum" id="summary"><summary>')
    assert "전 기록을 읽고 복기용 요약을 쓴다 · 계정 사용량 씀" in html.split("</summary>")[0]
    assert f'action="/issues/{iid}/summary" method="post"' in html
    assert 'name="token" value="TOK"' in html and 'name="back" value="/issues"' in html
    assert "<script>" not in html


def test_card_running_polls_status_json_and_offers_refresh(conn):
    iid = tracker.create(conn, "요약 중", size="M")
    issue_summary.request(iid)
    html = _card(conn, iid)
    assert "요약 중 — 시작 " in html
    assert f"/issues/{iid}/summary?format=json" in html and "setTimeout" in html
    assert f'href="/issues/{iid}#summary"' in html
    assert f'action="/issues/{iid}/summary"' not in html      # 도는 동안엔 버튼이 없다


def test_card_poller_only_while_running(conn):
    """폴러는 'running' 이 아니면 새로고침한다 — 다른 상태의 카드에 폴러가 실리면
    새로고침이 끝없이 돈다."""
    a = tracker.create(conn, "끝남", size="M")
    _done(conn, a)
    b = tracker.create(conn, "실패", size="M")
    sid, _ = issue_summary.request(b)
    tracker.summary_finish(conn, sid, state="error", error="rc=1")
    c = tracker.create(conn, "묵음", size="M")
    issue_summary.request(c, now=_ago(301))
    for iid in (a, b, c):
        assert "summary?format=json" not in _card(conn, iid), iid


def test_card_error_renders_without_any_done_row(conn):
    """#477 교훈 — 기능이 자기 실패를 숨기면 안 된다. done 행이 하나도 없어도
    실패 카드는 선다."""
    iid = tracker.create(conn, "첫 요약부터 실패", size="M")
    sid, _ = issue_summary.request(iid)
    tracker.summary_finish(conn, sid, state="error",
                           error="claude 종료코드 1\nNot logged in")
    html = _card(conn, iid)
    assert 'class="alert"' in html and "Not logged in" in html
    assert "다시 시도" in html and f'action="/issues/{iid}/summary"' in html


def test_card_abandoned_running_shows_as_error_with_retry(conn):
    iid = tracker.create(conn, "콘솔 재시작", size="M")
    issue_summary.request(iid, now=_ago(301))
    html = _card(conn, iid)
    assert "중단됨 — 콘솔 재시작 추정" in html and "다시 시도" in html


def test_card_error_after_done_keeps_old_summary_in_history(conn):
    iid = tracker.create(conn, "두 번째 실패", size="M")
    _done(conn, iid, body="첫 요약 본문")
    sid, _ = issue_summary.request(iid)
    tracker.summary_finish(conn, sid, state="error", error="budget")
    html = _card(conn, iid)
    assert 'class="alert"' in html and "이전 요약 1건" in html and "첫 요약 본문" in html


def test_card_done_renders_markdown_meta_and_rerun(conn):
    iid = tracker.create(conn, "끝난 요약", size="M")
    tracker.add_log(conn, iid, "로그")
    _done(conn, iid, body="### 무엇을\n- 항목")
    html = _card(conn, iid)
    assert '<div class="md">' in html and "<h5>무엇을</h5>" in html and "<li>" in html
    assert "sonnet" in html and "근거 로그 1 · 리포트 0 · 커밋 0 · 결정 0" in html
    assert "$0.012" in html and "21.4초" in html
    assert "다시 요약" in html and "낡음" not in html


def test_card_escapes_summary_body_script(conn):
    iid = tracker.create(conn, "스크립트", size="M")
    _done(conn, iid, body="옛 요약 <script>old()</script>")
    _done(conn, iid, body="### 무엇을\n<script>evil()</script>")
    html = _card(conn, iid)
    assert "<script>evil()" not in html and "&lt;script&gt;evil()" in html
    assert "<script>old()" not in html and "&lt;script&gt;old()" in html  # 이력도


def test_card_stale_pill_names_changed_axes(conn):
    iid = tracker.create(conn, "낡을 요약", size="M")
    _done(conn, iid)
    assert "낡음" not in _card(conn, iid)
    tracker.add_log(conn, iid, "요약 뒤 로그")
    tracker.add_report(conn, iid, "요약 뒤 리포트", 1)
    html = _card(conn, iid)
    assert 'class="pill warn"' in html
    assert "낡음 — 요약 뒤 로그 +1 · 리포트 +1" in html


def test_card_truncated_logs_are_announced(conn):
    iid = tracker.create(conn, "많은 로그", size="M")
    _done(conn, iid, basis={"logs": 900, "truncated_logs": 412})
    assert "오래된 로그 412건 제외" in _card(conn, iid)


def test_detail_places_summary_in_the_head_more_panel(conn):
    """머리의 ⋯ 안이고 본문 열에는 없다(이슈 #2309). 위치는 제목 글자가 아니라 **한 번만 나오는 마크업**으로 잰다(#477 교훈 —
    셸 내비에 비슷한 낱말이 이미 있다)."""
    iid = tracker.create(conn, "배치", size="M")
    code, html = issues.render_issue_detail("TOK", iid)
    assert code == 200
    assert html.count('id="summary"') == 1
    assert html.index('<div class="id-mpanel">') < html.index('<details class="id-msum" id="summary">') < html.index('class="id-tail"')
    assert html.count("<!--/bodycard--></div>") == 1 and html.index('id="summary"') < html.index('<div class="id-main">')


def test_detail_shows_error_card_from_db(conn):
    iid = tracker.create(conn, "상세 실패", size="M")
    sid, _ = issue_summary.request(iid)
    tracker.summary_finish(conn, sid, state="error", error="rc=255 ssh 실패")
    assert "rc=255 ssh 실패" in issues.render_issue_detail("TOK", iid)[1]


def test_api_show_summary_field(conn):
    iid = tracker.create(conn, "API", size="M")
    code, text = issues.handle_api_show(iid)
    assert code == 200 and json.loads(text)["summary"] is None
    sid, _ = issue_summary.request(iid)
    tracker.summary_finish(conn, sid, state="error", error="x")
    assert json.loads(issues.handle_api_show(iid)[1])["summary"] is None  # done 만 싣는다
    _done(conn, iid, body="요약 본문")
    s = json.loads(issues.handle_api_show(iid)[1])["summary"]
    assert (s["body"], s["model"], s["stale"]) == ("요약 본문", "sonnet", False)
    assert s["finished"]
    tracker.add_log(conn, iid, "요약 뒤")
    assert json.loads(issues.handle_api_show(iid)[1])["summary"]["stale"] is True


# ── 과제 6: 라우트 ───────────────────────────────────────────────────────
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402

import console  # noqa: E402


def test_parse_issue_path_accepts_summary():
    assert console.parse_issue_path("/issues/552/summary") == (552, "summary")
    assert console.parse_issue_path("/issues/552/summary/x") == (None, "")


@pytest.fixture
def live(tmp_path, monkeypatch):
    """do_GET·do_POST 의 인라인 분기(토큰 검사·쿼리 해석)는 핸들러 단위 테스트가
    못 닿는다 — 실기동 서버로 지나간다(test_issue_close 의 live 와 같은 처방)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def _post(base, path, fields):
    req = urllib.request.Request(
        base + path, data=urllib.parse.urlencode(fields).encode(), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
            return r.status, r.headers.get("Location", ""), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), e.read().decode()


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read().decode()


def test_live_post_without_or_wrong_token_is_403_and_opens_nothing(
        live, conn, _isolate_issue_summary):
    iid = tracker.create(conn, "토큰 없음", size="M")
    for fields in ({"back": "/issues"}, {"token": "nope", "back": "/issues"}):
        assert _post(live, f"/issues/{iid}/summary", fields)[0] == 403, fields
    assert tracker.summaries_for(conn, iid) == [] and _isolate_issue_summary == []


def test_live_post_with_token_redirects_to_card_and_opens_row(
        live, conn, _isolate_issue_summary):
    iid = tracker.create(conn, "원래 제목", body="원래 본문", size="M")
    code, loc, _ = _post(live, f"/issues/{iid}/summary",
                         {"token": "tok", "back": "/issues"})
    assert (code, loc) == (302, f"/issues/{iid}#summary")
    rows = tracker.summaries_for(conn, iid)
    assert [r["state"] for r in rows] == ["running"]
    assert _isolate_issue_summary == [(rows[0]["id"], iid, "sonnet")]
    row = tracker.get(conn, iid)            # catch-all(handle_update)로 새지 않았다
    assert (row["title"], row["body"]) == ("원래 제목", "원래 본문")


def test_live_post_keeps_back_in_redirect(live, conn):
    iid = tracker.create(conn, "back", size="M")
    code, loc, _ = _post(live, f"/issues/{iid}/summary",
                         {"token": "tok", "back": "/decisions"})
    assert (code, loc) == (302, f"/issues/{iid}?back=/decisions#summary")


def test_live_post_unknown_issue_is_404(live):
    assert _post(live, "/issues/424242/summary", {"token": "tok"})[0] == 404


def test_live_get_status_json(live, conn):
    iid = tracker.create(conn, "상태 JSON", size="M")
    code, ctype, body = _get(live, f"/issues/{iid}/summary?format=json")
    assert code == 200 and ctype.startswith("application/json")
    assert json.loads(body)["state"] == "none"
    issue_summary.request(iid)
    assert json.loads(_get(live, f"/issues/{iid}/summary?format=json")[2])[
        "state"] == "running"


def test_live_get_summary_without_format_is_404(live, conn):
    iid = tracker.create(conn, "HTML 없음", size="M")
    assert _get(live, f"/issues/{iid}/summary")[0] == 404


@pytest.mark.parametrize("effort,limit", [("-", 180), ("medium", 180), ("high", 360), ("max", 360)])
def test_time_limit_follows_the_effort(conn, monkeypatch, effort, limit):
    """오래 생각하는 effort 는 시한이 두 배고, 그동안은 「중단됨」으로 읽히지 않는다."""
    iid = tracker.create(conn, "시한", size="M")
    defaults.put(conn, "brief.effort", effort)
    seen = []

    def run(argv, text, limit=None):
        seen.append(limit)
        raise subprocess.TimeoutExpired(argv, limit, output=b"", stderr=b"")
    monkeypatch.setattr(issue_summary, "_run", run)
    sid = tracker.summary_start(conn, iid, "sonnet", now="2026-12-23T10:00:00", cutoff="2026-12-23T09:00:00", abandoned="x")
    row = {"state": "running", "started": "2026-12-23T10:00:00"}
    assert issue_summary.display_state(row, f"2026-12-23T10:{(limit + 60) // 60:02d}:00") == "running"
    assert issue_summary.display_state(row, f"2026-12-23T10:{(limit + 180) // 60:02d}:00") == "abandoned"
    issue_summary.run_job(sid, iid, "sonnet")
    assert seen == [limit]
    assert f"{limit}초 상한을 넘겨" in conn.execute("SELECT error FROM issue_summary WHERE id=?", (sid,)).fetchone()[0]


# ── Claude 가 아닌 구동기로 요약한다(이슈 #20643) ──
@pytest.fixture
def api(conn, monkeypatch, tmp_path):
    """새 세션이 가짜 구동기로 가는 관제소. `_run` 은 conftest 가 막아 Claude 를 부르면 진다."""
    fake = helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", "api")
    return fake


def test_api_summary_records_the_model_it_called(conn, api, monkeypatch):
    monkeypatch.setenv("FAKEDRV_SHORT", "### 무엇을\n요약 본문")
    iid = tracker.create(conn, "API 요약", size="M")
    sid = _open(iid)
    issue_summary.run_job(sid, iid, "sonnet")
    text = issue_summary.summary_input(issue_summary.snapshot(conn, iid))[0]
    assert api.shorts == ({"system": issue_summary.SYSTEM_PROMPT, "text": text, "what": "summary", "model": "fake-small",
                           "effort": None, "timeout": 180},)
    r = tracker.summaries_for(conn, iid)[0]
    assert (r["state"], r["body"], r["model"], r["cost_usd"], r["duration_ms"]) == (
        "done", "### 무엇을\n요약 본문", "fake-small", 0.001, 7)
    html = _card(conn, iid)
    assert "fake-small" in html and "sonnet" not in html.lower()


def test_api_summary_with_unknown_cost_does_not_say_zero(conn, api, monkeypatch):
    monkeypatch.setattr(api, "short", lambda *a, **k: driver.Short("요약", "", "", None, None), raising=False)
    iid = tracker.create(conn, "금액 모름", size="M")
    issue_summary.run_job(_open(iid), iid, "sonnet")
    assert tracker.summaries_for(conn, iid)[0]["cost_usd"] is None
    assert "$" not in _card(conn, iid)


@pytest.mark.parametrize("fail, word, cost", [("short", "답이 길어 잘렸다", 0.002), ("short-stop", "잔액이 없다(402)", None)])
def test_api_summary_failure_is_an_error_row(conn, api, monkeypatch, fail, word, cost):
    monkeypatch.setenv("FAKEDRV_FAIL", fail)
    iid = tracker.create(conn, "질 요약", size="M")
    issue_summary.run_job(_open(iid), iid, "sonnet")
    r = tracker.summaries_for(conn, iid)[0]
    assert (r["state"], r["error"], r["cost_usd"], r["model"]) == ("error", word, cost, "fake-small")
    assert word in _card(conn, iid)


def test_missing_driver_is_an_error_row_in_its_own_words(conn):
    defaults.put(conn, "driver.on", "api")          # 플러그인은 꺼져 있다
    with pytest.raises(driver.Refused) as why:
        driver.pick(conn)
    iid = tracker.create(conn, "구동기 없음", size="M")
    assert str(why.value) in _card(conn, iid)
    calls = []
    issue_summary.run_job(_open(iid), iid, "sonnet", run=lambda a, s: calls.append(a) or (0, _OK, ""))
    r = tracker.summaries_for(conn, iid)[0]
    assert (r["state"], r["error"]) == ("error", str(why.value)) and calls == []


def test_card_names_the_api_model_before_the_first_call(conn, api):
    html = _card(conn, tracker.create(conn, "요약 안내", size="M"))
    assert "fake-small 모델이 읽고" in html and "Sonnet" not in html and "계정 사용량" not in html
    assert "30초 안팎" not in html and "API 금액" in html.split("</summary>")[0]


def test_claude_call_is_unchanged_with_an_api_driver_on(conn, api):
    """API 구동기를 켜 두고 Claude 로 띄우는 관제소 — 명령과 넣는 글을 글자까지 고정한다."""
    defaults.put(conn, "driver.on", "both")
    iid = tracker.create(conn, "Claude 요약", body="본문", size="M")
    seen = []
    issue_summary.run_job(_open(iid), iid, "haiku", run=lambda a, s: seen.append((a, s)) or (0, _OK, ""))
    ((argv, text),) = seen
    assert argv[:-1] == claude_run.SSH and shlex.split(argv[-1]) == [
        CLAUDE_BIN, "-p", "--model", "haiku", "--output-format", "json", "--no-session-persistence", "--setting-sources", "",
        "--tools", "", "--max-budget-usd", "0.50", "--system-prompt", issue_summary.SYSTEM_PROMPT]
    assert text == issue_summary.summary_input(issue_summary.snapshot(conn, iid))[0]
    assert api.shorts == () and tracker.summaries_for(conn, iid)[0]["model"] == "haiku"

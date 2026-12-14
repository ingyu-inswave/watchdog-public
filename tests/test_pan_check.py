"""이슈 #1779 판 3 D7 — 매일 판 장부 점검(`pan_check`). 08:30 `remind` 가 마감 요약 다음에 부르고, 멈춘 것만 폰 한
건으로 묶는다. 항목(a~k)마다 걸리는 경우와 안 걸리는 경우를 한 쌍씩 잰다. 시각은 행을 뒤로 돌려(`_age`) 재고, 산 세션은
`live` 로 넘겨 레지스트리를 읽지 않는다."""
import datetime
import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch
import gitlog
import issue_docs
import issues
import next_view
import notify
import pan_check
import pan_ledger
import remind
import sessguard
import tracker
from config import OPS_SVC_BASE
from helpers import notices_to_phone

COND = "현장에서 한 주 돈 뒤"


def _ledger(s1="상태: 진행", s2=""):
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
            f"### 판 1/2 — 앞 판\n크기: M\n{s1}\n\n"
            f"### 판 2/2 — 뒤 판\n크기: M\n{s2}\n<!-- 이정표:끝 -->\n")


def _ts(days=0, hours=0):
    """지금에서 days 일·hours 시간 앞 시각(`tracker._now()` 꼴)."""
    d = datetime.datetime.now() - datetime.timedelta(days=days, hours=hours)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _day(delta):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


def _issue(conn, body="", *, title="트랙", state="open", tags="", session=False, parent_id=None):
    iid = tracker.create(conn, title, size="L", body=body, tags=tags, parent_id=parent_id)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if session:
        tracker.add_session(conn, iid, "t", bg_id=f"b{iid:07d}")
    return iid


def _age(conn, iid, days):
    """이 이슈의 시각(생성·갱신·로그·세션·닫힘)을 모두 days 일 앞으로 돌린다."""
    at = _ts(days)
    conn.execute("UPDATE issue SET created=?, updated=?, done_at=CASE WHEN done_at IS NULL THEN NULL ELSE ? END"
                 " WHERE id=?", (at, at, at, iid))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (at, iid))
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (at, iid))
    conn.commit()


def _log(conn, iid, text, days=0):
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_ts(days), lid))
    conn.commit()
    return lid


def _ids(found, key):
    return [x["id"] for x in found[key]]


def _why(found, key, iid):
    return next(x["why"] for x in found[key] if x["id"] == iid)


def _check(conn, *, live=frozenset(), doc_texts=None):
    return pan_check.candidates(conn, live=set(live), doc_texts=doc_texts if doc_texts is not None else {})


# ── 쓰는 쪽과 같은 글자 ────────────────────────────────────────────────

def test_heads_match_the_writers():
    """점검이 세는 로그 머리는 쓰는 쪽의 글자 그대로다 — 한쪽만 바뀌면 점검이 조용히 0 건을 센다."""
    assert pan_check.BACKSTOP_TAG == issues.BACKSTOP_TAG
    assert pan_check.SELF_RESUME_TAG == batch.SELF_RESUME_TAG
    src = inspect.getsource(batch)
    assert f"{pan_check.PUSH_OFF_TAG} 연속" in src
    assert pan_check.DECISION_WAIT_HEAD in src
    assert set(k for k, _ in pan_check.ITEMS) == set("abcdefghijkl")
    assert "pan_check" in notify.KINDS and "pan_check" not in notify.NOTICE_KINDS
    # f 의 사슬 백스톱 줄 머리 — 자동 발사 길이 띄우지 못한 줄의 머리(`next_view.AUTO_MISS_HEADS`)와 같은 이슈 깨우기 두 머리.
    assert set(next_view.AUTO_MISS_HEADS) <= set(pan_check.LAUNCH_MISS_HEADS)
    assert {batch.SELF_RESUME_TAG, batch.WAKE_TAG} <= set(pan_check.LAUNCH_MISS_HEADS)


# ── a. 멈춘 트랙 ──────────────────────────────────────────────────────

def test_a_stalled_track(conn):
    iid = _issue(conn, _ledger(), session=True)
    _log(conn, iid, "일했다")
    _age(conn, iid, 2)
    found = _check(conn)
    assert _ids(found, "a") == [iid]
    assert "판 1" in _why(found, "a", iid)


def test_a_stall_threshold_is_one_day(conn):
    """문턱 `STALL_DAYS` 의 양쪽 — 12시간 전 움직임은 아직이고 36시간 전은 멈춤이다."""
    inside = _issue(conn, _ledger(), session=True)
    _age(conn, inside, 0.5)
    past = _issue(conn, _ledger(), session=True)
    _age(conn, past, 1.5)
    assert _ids(_check(conn), "a") == [past]


def test_a_track_with_live_session_is_fine(conn):
    iid = _issue(conn, _ledger(), session=True)
    _age(conn, iid, 2)
    assert _ids(_check(conn, live={iid}), "a") == []


def test_a_recent_log_wait_tag_or_open_merge_is_fine(conn):
    recent = _issue(conn, _ledger(), session=True)
    _age(conn, recent, 2)
    _log(conn, recent, "방금 일했다")                     # 마지막 로그가 하루 안
    waiting = _issue(conn, _ledger(), tags="wait:push", session=True)
    _age(conn, waiting, 2)
    queued = _issue(conn, _ledger(), session=True)
    assert tracker.merge_req_create(conn, queued, "i9-b", "초록")
    _age(conn, queued, 2)
    on_hold = _issue(conn, _ledger(), state="hold", session=True)
    _age(conn, on_hold, 2)
    done_pans = _issue(conn, _ledger("상태: 안 함 1.1", "상태: 안 함 1.2"), session=True)
    _age(conn, done_pans, 2)
    assert _ids(_check(conn), "a") == []


def test_a_skips_a_reserved_issue(conn):
    """이슈 #20018 — 남은 판이 모두 기다림이면 그날까지 안 움직이는 것이 맞다. 할 판이 섞여 있으면 여전히 멈춤이고, 지난 날짜는
    b 가 맡는다."""
    resv = _issue(conn, _ledger("상태: 안 함 1.1", f"상태: 기다림 {_day(6)} — {COND}"), state="doing", session=True)
    late = _issue(conn, _ledger("상태: 안 함 1.1", f"상태: 기다림 {_day(-1)} — {COND}"), state="doing", session=True)
    mixed = _issue(conn, _ledger("", f"상태: 기다림 {_day(6)} — {COND}"), state="doing", session=True)
    for i in (resv, late, mixed):
        _age(conn, i, 2)
    found = _check(conn)
    assert _ids(found, "a") == [mixed] and _ids(found, "b") == [late]


def test_a_skips_an_issue_reserved_in_its_row(conn):
    """할 판이 여럿이라 이슈 행에 적은 예약도 같다 — 앞날이면 조용하고, 지난 날짜는 b 가 맡는다."""
    resv, late, stall = (_issue(conn, _ledger("", ""), state="doing", session=True) for _ in range(3))
    assert tracker.resv_set(conn, resv, _day(6), "") and tracker.resv_set(conn, late, _day(-1), "")
    for i in (resv, late, stall):
        _age(conn, i, 2)
    found = _check(conn)
    assert _ids(found, "a") == [stall] and _ids(found, "b") == [late]


def test_a_registry_unreadable_skips_a(conn, monkeypatch):
    iid = _issue(conn, _ledger(), session=True)
    _age(conn, iid, 2)

    def _boom(*a, **k):
        raise sessguard.RegistryError("폴더가 없다")
    monkeypatch.setattr(sessguard, "registry_rows", _boom)
    found = pan_check.candidates(conn, doc_texts={})
    assert [x["id"] for x in found["a"]] == [None]
    assert "레지스트리" in found["a"][0]["why"] and "폴더가 없다" in found["a"][0]["why"]


def test_a_reads_registry_when_live_not_given(conn, monkeypatch):
    live = _issue(conn, _ledger(), session=True)
    dead = _issue(conn, _ledger(), session=True)
    _age(conn, live, 2)
    _age(conn, dead, 2)
    rows = [{"sid": "s", "bg": f"b{live:07d}", "pid": 1, "status": "idle", "status_at": 0, "sock": ""}]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: rows)
    assert _ids(pan_check.candidates(conn, doc_texts={}), "a") == [dead]


# ── b. 깨우지 못한 기다림 ─────────────────────────────────────────────

@pytest.mark.parametrize("tail", ["error: RuntimeError: x", "세션 확인 실패, 띄우지 않음: 폴더를 못 읽음"])
def test_b_wait_date_passed_without_wake(conn, tail):
    day = _day(-1)
    iid = _issue(conn, _ledger("상태: 진행", f"상태: 기다림 {day} — {COND}"))
    # 깨우다 예외가 난 줄도, 레지스트리를 못 읽은 날의 줄(판 3 Task 16-4)도 깨운 것이 아니다 — 그 판·날짜는 여전히
    # 「깨움 없음」이다.
    _log(conn, iid, f"{pan_ledger.WAKE_FAIL_TAG} 판 2 {day} — {tail}")
    found = _check(conn)
    assert _ids(found, "b") == [iid]
    assert f"판 2 {day}" in _why(found, "b", iid) and "깨움 없음" in _why(found, "b", iid)


def test_b_woken_but_date_unchanged(conn):
    day = _day(-2)
    iid = _issue(conn, _ledger("상태: 진행", f"상태: 기다림 {day} — {COND}"), state="hold")
    # 막힌 깨움(`: <사유>` 꼬리)도 깨운 것이다.
    _log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {day} — blocked: 산 세션이 있다")
    found = _check(conn)
    assert _ids(found, "b") == [iid]
    assert "깨웠는데 날짜 그대로" in _why(found, "b", iid)


def test_b_row_reservation_passed(conn):
    """장부 없이 적은 날짜도 지나면 올린다. 장부가 예약이면 장부가 이기므로 행의 옛 날짜는 안 올린다."""
    missed, woken, ahead, both = (_issue(conn) for _ in range(4))
    for i, n in ((missed, -1), (woken, -1), (ahead, 0), (both, -1)):
        assert tracker.resv_set(conn, i, _day(n), COND)
    assert tracker.resv_woke(conn, woken, _day(-1), "blocked: 저장소가 잠겼다")
    conn.execute("UPDATE issue SET body=? WHERE id=?", (_ledger("상태: 안 함 1.1", f"상태: 기다림 {_day(6)} — {COND}"), both))
    conn.commit()
    found = _check(conn)
    assert _ids(found, "b") == [missed, woken]
    assert _why(found, "b", missed) == f"{_day(-1)} 깨움 없음" and _why(found, "b", woken) == f"{_day(-1)} 깨웠는데 안 떴다"


def test_b_leaves_a_pan_that_waits_for_the_booked_day(conn):
    """사람이 잡은 날짜가 기다림 판보다 앞서면 그 판은 일부러 안 깨운 것이다. 예약이 끝났거나 이미 깨운 판은 종전대로 올린다."""
    body = _ledger("", f"상태: 기다림 {_day(-2)} — {COND}")
    ahead, late, failed, woken = (_issue(conn, body) for _ in range(4))
    for i, n in ((ahead, 4), (late, -1), (failed, -1), (woken, 4)):
        assert tracker.resv_set(conn, i, _day(n), COND)
    assert tracker.resv_woke(conn, failed, _day(-1), "backstop")
    _log(conn, woken, f"{pan_ledger.WAKE_TAG} 판 2 {_day(-2)} — launched")
    found = _check(conn)
    assert _ids(found, "b") == [late, failed, woken] and _why(found, "b", late) == f"{_day(-1)} 깨움 없음"
    assert _why(found, "b", failed) == f"판 2 {_day(-2)} 깨움 없음 · {_day(-1)} 깨웠는데 안 떴다"
    assert _why(found, "b", woken) == f"판 2 {_day(-2)} 깨웠는데 날짜 그대로"


def test_b_wait_date_today_or_later_is_fine(conn):
    _issue(conn, _ledger("상태: 진행", f"상태: 기다림 {_day(0)} — {COND}"))
    _issue(conn, _ledger("상태: 진행", f"상태: 기다림 {_day(3)} — {COND}"))
    closed = _issue(conn, _ledger("상태: 진행", f"상태: 기다림 {_day(-1)} — {COND}"), state="done")
    _age(conn, closed, 3)
    assert _ids(_check(conn), "b") == []


# ── c. 오래된 wait:merge ─────────────────────────────────────────────

def test_c_old_wait_merge(conn):
    iid = _issue(conn, "판 장부 없는 일반 이슈", tags="wait:merge")
    _age(conn, iid, 3)
    assert _ids(_check(conn), "c") == [iid]


def test_c_fresh_wait_merge_is_fine(conn):
    fresh = _issue(conn, tags="wait:merge")
    _age(conn, fresh, 1)
    closed = _issue(conn, tags="wait:merge", state="done")
    _age(conn, closed, 5)
    assert _ids(_check(conn), "c") == []


# ── d. 꺼진 push 재개 ────────────────────────────────────────────────

def test_d_push_resume_off(conn):
    iid = _issue(conn, session=True)
    _age(conn, iid, 2)
    _log(conn, iid, f"{pan_check.PUSH_OFF_TAG} 연속 3회 발사 실패 — `wait:push` 를 뗐다.", days=1)
    assert _ids(_check(conn), "d") == [iid]


def test_d_h_same_second_session_counts_as_after(conn):
    """끈 줄·대기 줄과 같은 초에 뜬 세션은 「뒤」다 — 사슬 판정(chain_state B1·B2)과 같은 잣대(#1955)."""
    off = _issue(conn)
    _log(conn, off, f"{pan_check.PUSH_OFF_TAG} 껐다", days=2)
    stamp = conn.execute("SELECT at FROM issue_log WHERE issue_id=?", (off,)).fetchone()[0]
    sid = tracker.add_session(conn, off, "t", bg_id="dddd1111")
    conn.execute("UPDATE issue_session SET created=? WHERE id=?", (stamp, sid))
    conn.commit()
    assert pan_check.session_after(conn, off, stamp)
    assert off not in _ids(_check(conn), "d")


def test_chain_state_uses_pan_check_session_after():
    import chain_state
    assert not hasattr(chain_state, "_session_after")
    assert "pan_check.session_after" in open(chain_state.__file__, encoding="utf-8").read()


def test_d_push_resumed_after_off_is_fine(conn):
    relaunched = _issue(conn)
    _log(conn, relaunched, f"{pan_check.PUSH_OFF_TAG} 껐다", days=2)
    tracker.add_session(conn, relaunched, "t", bg_id="cccc1111")      # 끈 뒤 세션이 떴다
    rewaited = _issue(conn, tags="wait:push")
    _log(conn, rewaited, f"{pan_check.PUSH_OFF_TAG} 껐다", days=2)
    assert _ids(_check(conn), "d") == []


# ── e. hold:no-launch 이틀 넘게 ──────────────────────────────────────

def test_e_old_no_launch(conn):
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _age(conn, iid, 3)
    assert _ids(_check(conn), "e") == [iid]


def test_e_no_launch_threshold_is_two_days(conn):
    """문턱 `NO_LAUNCH_DAYS` 의 양쪽 — 하루 반 전 갱신은 아직이고 이틀 반 전은 올린다."""
    inside = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _age(conn, inside, 1.5)
    past = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _age(conn, past, 2.5)
    assert _ids(_check(conn), "e") == [past]


def test_e_fresh_no_launch_is_fine(conn):
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _age(conn, iid, 1)
    assert _ids(_check(conn), "e") == []


# ── f. 백스톱에 걸림 ─────────────────────────────────────────────────

def test_f_backstop_since_yesterday(conn):
    a = _issue(conn)
    _log(conn, a, f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 5회 — 발사 안 함(발사는 관제소에서)", days=0)
    b = _issue(conn, state="done")
    _log(conn, b, "[머지 재개 실패] launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12)")
    found = _check(conn)
    assert _ids(found, "f") == [a, b]
    assert "회차 5회" in _why(found, "f", a)


def test_f_old_or_quoted_backstop_is_fine(conn):
    old = _issue(conn)
    _log(conn, old, f"{issues.BACKSTOP_TAG} 회차 5회", days=2)
    quoted = _issue(conn)
    _log(conn, quoted, f"세션 메모 — {issues.BACKSTOP_TAG} 를 봤다")   # 머리가 아니다
    assert _ids(_check(conn), "f") == []


def test_f_chain_backstop_only_on_launch_result_heads(conn):
    """사슬 백스톱 말(「폭주 백스톱」)은 자동 발사 길이 결과 줄을 실은 머리에서만 센다. 인계문 전문을 싣는 `[잔여 본문]`
    이 그 말을 인용해도 폰이 울리지 않는다."""
    skipped = "launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12), 발사는 관제소에서"
    real = []
    for text in (f"[머지 재개 실패] #1 머지 완료(abc1234) — {skipped} (태그 유지, 발사는 관제소에서)",
                 f"[발사 실패] {skipped} — 사람 차례",
                 f"{batch.SELF_RESUME_TAG} 판 2 끝남 abc1234567 · blocked — {skipped}",
                 f"{batch.WAKE_TAG} 판 2 2026-12-09 — blocked: {skipped}"):
        iid = _issue(conn)
        _log(conn, iid, text)
        real.append(iid)
    quoted = _issue(conn)
    _log(conn, quoted, f"[잔여 본문] 회차 3 — 어제 {skipped} 을 봤다. 폭주 백스톱 문턱을 다시 재라")
    assert _ids(_check(conn), "f") == real


# ── g. 게이트 밖 길로 닫혔는데 판이 남음 ──────────────────────────────

def test_g_closed_with_pans_left(conn):
    iid = _issue(conn, _ledger("상태: 진행"), state="done")
    found = _check(conn)
    assert _ids(found, "g") == [iid]
    assert "판 1" in _why(found, "g", iid) and "판 2" in _why(found, "g", iid)


def test_g_closed_with_all_pans_done_or_long_ago_is_fine(conn):
    _issue(conn, _ledger("상태: 안 함 1.1", "상태: 안 함 1.2"), state="done")
    old = _issue(conn, _ledger("상태: 진행"), state="done")
    _age(conn, old, 2)
    # 상태 줄이 없는 옛 펼친 구획 — 쪼개기 자식이 판을 맡았다(닫기 문지기와 같은 잣대).
    split = _issue(conn, _ledger("", ""), state="done")
    tracker.create(conn, "자식", size="S", parent_id=split, src=("child", f"#{split} 쪼갬"))
    assert _ids(_check(conn), "g") == []


# ── h. 결정 재개 대기 하루 넘게 ──────────────────────────────────────

def test_h_decision_resume_waiting(conn):
    iid = _issue(conn, session=True)
    _age(conn, iid, 3)
    tracker.add_decision(conn, iid, title="[결정 필요] 무엇을", body="")
    _log(conn, iid, f"{pan_check.DECISION_WAIT_HEAD} 1건 — 답을 기다린다", days=2)
    assert _ids(_check(conn), "h") == [iid]


def test_h_session_after_wait_or_answered_is_fine(conn):
    resumed = _issue(conn)
    tracker.add_decision(conn, resumed, title="[결정 필요] 무엇을", body="")
    _log(conn, resumed, f"{pan_check.DECISION_WAIT_HEAD} 1건 — 답을 기다린다", days=2)
    tracker.add_session(conn, resumed, "t", bg_id="dddd1111")
    fresh = _issue(conn)
    tracker.add_decision(conn, fresh, title="[결정 필요] 무엇을", body="")
    _log(conn, fresh, f"{pan_check.DECISION_WAIT_HEAD} 1건 — 답을 기다린다", days=0)
    no_open = _issue(conn)
    _log(conn, no_open, f"{pan_check.DECISION_WAIT_HEAD} 1건 — 답을 기다린다", days=2)
    assert _ids(_check(conn), "h") == []


# ── i. 문서엔 판 목록, 이슈엔 장부 없음 ───────────────────────────────

def test_i_doc_has_ledger_issue_has_none(conn):
    iid = _issue(conn, "장부 없는 본문")
    closed = _issue(conn, "장부 없는 본문", state="done")
    _age(conn, closed, 5)
    found = _check(conn, doc_texts={iid: ["# 계획\n", _ledger()], closed: [_ledger()]})
    assert _ids(found, "i") == [iid, closed]


def test_i_issue_with_ledger_or_fenced_example_is_fine(conn):
    has = _issue(conn, _ledger())
    fenced = _issue(conn, "장부 없는 본문")
    old = _issue(conn, "장부 없는 본문", state="done")
    _age(conn, old, 8)
    example = "예시:\n```\n" + _ledger() + "```\n"
    found = _check(conn, doc_texts={has: [_ledger()], fenced: [example], old: [_ledger()]})
    assert _ids(found, "i") == []


def test_i_reads_spec_and_plan_at_base_when_not_given(conn, monkeypatch):
    iid = _issue(conn, "장부 없는 본문")
    no_commit = _issue(conn, "장부 없는 본문")                  # 커밋이 없으면 문서를 찾지 않는다
    tracker.commit_add(conn, iid, "abcdef1234", "[#1] 계획")
    seen_collect, shows = [], []

    def _collect(i, recorded, found, note):
        seen_collect.append((i, found, note))
        return ([{"repo": "r1", "path": "specs/x.md", "kind": issue_docs.KIND_SPEC},
                 {"repo": "r1", "path": "plans/y.md", "kind": issue_docs.KIND_PLAN},
                 {"repo": "r1", "path": "web/z.html", "kind": issue_docs.KIND_MOCK},
                 {"repo": "gone", "path": "plans/w.md", "kind": issue_docs.KIND_PLAN}], "")

    def _run(path, *args, timeout=None):
        shows.append((path, args))
        if args[1] == "main:specs/x.md":
            return 128, "", "fatal: path does not exist"     # 기준 브랜치에 없다 — 건너뛴다
        return 0, _ledger(), ""
    monkeypatch.setattr(issue_docs, "collect", _collect)
    monkeypatch.setattr(gitlog, "_run", _run)
    monkeypatch.setitem(pan_check.config.MERGE_REPOS, "r1", {"path": "/repo/r1", "base": "main", "label": "r1"})
    found = pan_check.candidates(conn, live=set())
    assert _ids(found, "i") == [iid]
    assert seen_collect == [(iid, [], "")] and no_commit not in _ids(found, "i")
    assert [a for _p, a in shows] == [("show", "main:specs/x.md"), ("show", "main:plans/y.md")]


# ── j. 부모가 닫혔는데 세션이 한 번도 없는 자식 ──────────────────────

def test_j_child_of_closed_parent_without_session(conn):
    parent = _issue(conn, title="부모")
    child = _issue(conn, title="자식", parent_id=parent)
    tracker.update(conn, parent, state="done")
    found = _check(conn)
    assert _ids(found, "j") == [child]
    assert f"#{parent}" in _why(found, "j", child)


def test_j_child_with_session_or_open_parent_is_fine(conn):
    parent = _issue(conn, title="부모")
    _issue(conn, title="세션 있는 자식", parent_id=parent, session=True)
    tracker.update(conn, parent, state="done")
    open_parent = _issue(conn, title="열린 부모")
    _issue(conn, title="자식", parent_id=open_parent)
    assert _ids(_check(conn), "j") == []


# ── k. 장부 이상 ─────────────────────────────────────────────────────

def test_k_two_progress_pans(conn):
    iid = _issue(conn, _ledger("상태: 진행", "상태: 진행"))
    found = _check(conn)
    assert _ids(found, "k") == [iid]
    assert "진행" in _why(found, "k", iid)


def test_k_one_progress_pan_is_fine(conn):
    _issue(conn, _ledger("상태: 진행", ""))
    assert _ids(_check(conn), "k") == []


def test_k_cannot_write_done_and_failed_delivery(conn):
    a = _issue(conn, _ledger())
    _log(conn, a, f"{pan_ledger.LOG_TAG} 판 3 끝남을 못 씀 — 판 3 이 장부에 없다 (머지 abcdef1234)")
    b = _issue(conn, _ledger())
    _log(conn, b, f"{batch.SELF_RESUME_TAG} 산 세션 aaaa1111 전달 실패: 연결 거절")
    old = _issue(conn, _ledger())
    _log(conn, old, f"{pan_ledger.LOG_TAG} 판 1 끝남을 못 씀 — 본문을 바꾸지 못했다 (머지 abcdef1234)", days=2)
    delivered = _issue(conn, _ledger())
    _log(conn, delivered, f"{batch.SELF_RESUME_TAG} 산 세션 aaaa1111 에 전했다")
    assert _ids(_check(conn), "k") == [a, b]


def test_k_pan_less_landing_behind_progress_pan(conn):
    iid = _issue(conn, _ledger("상태: 진행"))
    _log(conn, iid, f"{pan_ledger.LOG_TAG} 판 1: 손대지 않음 → 진행", days=3)
    rid = tracker.merge_req_create(conn, iid, "i1-b", "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", "abcdef1234 머지 완료")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(2), rid))
    conn.commit()
    found = _check(conn)
    assert _ids(found, "k") == [iid]
    assert "판 번호 없는 머지" in _why(found, "k", iid)


def test_k_pan_less_landing_before_progress_or_with_pan_landing_is_fine(conn):
    # 판 번호 없는 머지(설계서)가 진행을 적기 전에 착지했다.
    before = _issue(conn, _ledger("상태: 진행"))
    rid = tracker.merge_req_create(conn, before, "i1-b", "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", "abcdef1234 머지 완료")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(3), rid))
    _log(conn, before, f"{pan_ledger.LOG_TAG} 판 1: 손대지 않음 → 진행", days=2)
    # 판 번호 없는 머지 뒤로 판 1 의 머지가 착지했다.
    landed = _issue(conn, _ledger("상태: 진행"))
    _log(conn, landed, f"{pan_ledger.LOG_TAG} 판 1: 손대지 않음 → 진행", days=4)
    r1 = tracker.merge_req_create(conn, landed, "i2-b", "초록")
    assert tracker.merge_req_mark(conn, r1, "merged", "abcdef1234 머지 완료")
    r2 = tracker.merge_req_create(conn, landed, "i2-c", "초록", pan=1)
    assert tracker.merge_req_mark(conn, r2, "merged", "bcdef12345 머지 완료")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(3), r1))
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(2), r2))
    # 하루가 안 지났다.
    fresh = _issue(conn, _ledger("상태: 진행"))
    _log(conn, fresh, f"{pan_ledger.LOG_TAG} 판 1: 손대지 않음 → 진행", days=3)
    r3 = tracker.merge_req_create(conn, fresh, "i3-b", "초록")
    assert tracker.merge_req_mark(conn, r3, "merged", "abcdef1234 머지 완료")
    conn.commit()
    assert _ids(_check(conn), "k") == []


def test_k_ledger_log_without_ledger(conn):
    iid = _issue(conn, "장부를 손으로 지운 본문")
    _log(conn, iid, f"{pan_ledger.LOG_TAG} 판 1: 진행 → 끝남 abcdef1234", days=3)
    closed = _issue(conn, "장부 없음", state="done")
    _log(conn, closed, f"{pan_ledger.LOG_TAG} 판 1: 진행 → 끝남 abcdef1234")
    _age(conn, closed, 4)
    found = _check(conn)
    assert _ids(found, "k") == [iid, closed]
    assert "장부가 없다" in _why(found, "k", iid)


def test_k_ledger_log_with_ledger_or_long_closed_is_fine(conn):
    has = _issue(conn, _ledger("상태: 진행"))
    _log(conn, has, f"{pan_ledger.LOG_TAG} 판 1: 손대지 않음 → 진행")
    old = _issue(conn, "장부 없음", state="done")
    _log(conn, old, f"{pan_ledger.LOG_TAG} 판 1: 진행 → 끝남 abcdef1234")
    _age(conn, old, 8)
    assert _ids(_check(conn), "k") == []


def test_one_issue_once_per_item_with_reasons_joined(conn):
    iid = _issue(conn, _ledger("상태: 진행", "상태: 진행"))
    _log(conn, iid, f"{pan_ledger.LOG_TAG} 판 3 끝남을 못 씀 — 판 3 이 장부에 없다 (머지 abcdef1234)")
    found = _check(conn)
    assert _ids(found, "k") == [iid]
    why = _why(found, "k", iid)
    assert "진행" in why and "끝남을 못 씀" in why


# ── 보관 중인 이슈(#712) ─────────────────────────────────────────────

def _archive(conn, iid, until):
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (until, iid))
    conn.commit()


@pytest.mark.parametrize("delta, shown", [(1, False), (0, True), (-3, True)])      # 날짜는 시험이 돌 때 센다(#20138)
def test_archived_issue_is_left_out_until_its_day(conn, delta, shown):
    """보관 중(`archived_until > 오늘`)인 이슈는 어느 항목에도 안 오른다 — 그 날짜 당일부터는 다시 오른다
    (`tracker.archive_visible` 과 같은 경계). 열린 이슈 a, 로그 창 f(닫힌 이슈도 센다), 자식 질의 j, 닫힌 이슈 g 넷으로 잰다."""
    stalled = _issue(conn, _ledger(), session=True)
    _age(conn, stalled, 2)
    backstop = _issue(conn, state="done")
    _log(conn, backstop, f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 5회")
    orphan_parent = _issue(conn, title="부모")
    orphan = _issue(conn, title="자식", parent_id=orphan_parent)
    tracker.update(conn, orphan_parent, state="done")
    closed_left = _issue(conn, _ledger("상태: 진행"), state="done")       # 닫힌 이슈 쪽 질의(g)
    for iid in (stalled, backstop, orphan, closed_left):
        _archive(conn, iid, _day(delta))
    found = _check(conn)
    assert (_ids(found, "a"), _ids(found, "f"), _ids(found, "j"), _ids(found, "g")) == \
        (([stalled], [backstop], [orphan], [closed_left]) if shown else ([], [], [], []))


# ── digest·run ───────────────────────────────────────────────────────

def test_digest_none_when_empty():
    assert pan_check.digest({k: [] for k, _ in pan_check.ITEMS}, OPS_SVC_BASE) is None
    assert pan_check.digest({}, OPS_SVC_BASE) is None


def test_digest_caps_titles_and_counts_rest():
    found = {k: [] for k, _ in pan_check.ITEMS}
    found["a"] = [{"id": i, "title": f"제목{i}", "why": "w"} for i in range(1, 8)]
    found["j"] = [{"id": 40, "title": "자식", "why": "w"}]
    title, body = pan_check.digest(found, "https://h:1")
    assert title == "판 장부 점검 — 멈춘 것 8건"
    lines = body.split("\n")
    assert lines[0] == "a. 멈춘 트랙 7건 — #1 제목1, #2 제목2, #3 제목3, #4 제목4, #5 제목5 외 2건"
    assert remind.MAX_TITLES == 5
    assert lines[1] == "j. 부모가 닫혔는데 세션이 한 번도 없는 자식 1건 — #40 자식"
    assert lines[-1] == "https://h:1/issues"
    assert len(lines) == 3


def test_digest_title_counts_distinct_issues():
    """제목의 건수는 서로 다른 이슈 수다 — 두 항목에 걸린 이슈는 한 번 센다. 건너뛴 행(id None)은 세지 않는다."""
    found = {k: [] for k, _ in pan_check.ITEMS}
    found["a"] = [{"id": None, "title": "", "why": "레지스트리를 못 읽어 건너뛰었다: x"}]
    found["e"] = [{"id": 2, "title": "둘", "why": "w"}, {"id": 3, "title": "셋", "why": "w"}]
    found["j"] = [{"id": 2, "title": "둘", "why": "w"}]
    found["k"] = [{"id": 2, "title": "둘", "why": "w"}, {"id": 9, "title": "아홉", "why": "w"}]
    title, body = pan_check.digest(found, "https://h:1")
    assert title == "판 장부 점검 — 멈춘 것 3건"
    assert "e. hold:no-launch 이틀 넘게 2건 — #2 둘, #3 셋" in body.split("\n")


def test_digest_reports_skipped_item_without_counting_it():
    found = {"a": [{"id": None, "title": "", "why": "레지스트리를 못 읽어 건너뛰었다: x"}]}
    title, body = pan_check.digest(found, "https://h:1")
    assert title == "판 장부 점검 — 멈춘 것 0건"
    assert body.split("\n")[0] == "a. 멈춘 트랙 — 레지스트리를 못 읽어 건너뛰었다: x"


def test_run_sends_pan_check_kind_once_a_day(conn, monkeypatch):
    iid = _issue(conn, tags="wait:merge")
    _age(conn, iid, 3)
    calls = []

    def _emit(kind, title, **kw):
        calls.append((kind, title, kw))
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", _emit)
    now = tracker._now()
    assert pan_check.run(conn, now, live=set(), doc_texts={}) is True
    (kind, title, kw), = calls
    assert kind == "pan_check" and title == "판 장부 점검 — 멈춘 것 1건"
    assert kw["dedup"] == f"pan_check:{now[:10]}" and kw["conn"] is conn
    assert kw["url"] == f"{OPS_SVC_BASE}/issues"
    assert f"#{iid} 트랙" in kw["body"]


def test_run_dedups_on_the_real_ledger(conn, monkeypatch):
    """진짜 원장으로 — 같은 날 두 번째는 dedup 으로 막힌다."""
    iid = _issue(conn, tags="wait:merge")
    _age(conn, iid, 3)
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    notices_to_phone()      # `pan_check` 는 기록 갈래다(#20415 판 2 — 공장값 알림함만)
    # 원장 시각은 conftest 가 고정한 낮(`notify._now`)이라 조용시간에 안 걸린다.
    assert pan_check.run(conn, live=set(), doc_texts={}) is True
    assert pan_check.run(conn, live=set(), doc_texts={}) is False
    rows = conn.execute("SELECT kind, sent, gate FROM notification WHERE kind='pan_check' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("pan_check", 1, ""), ("pan_check", 0, "dedup")]


def test_run_sends_nothing_when_empty(conn, monkeypatch):
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: pytest.fail("비었는데 보냈다"))
    assert pan_check.run(conn, live=set(), doc_texts={}) is False


# ── l. 끊긴 꼬리 ──────────────────────────────────────────────────────

def _b2(conn, *, state="open", tags="", session_age_h=3, merged_age_h=1):
    """머지는 착지(merged)했는데 이슈는 열린 채 — 세션보다 머지 갱신이 나중이다(spec 5.1 B2)."""
    iid = _issue(conn, state=state, tags=tags)
    tracker.add_session(conn, iid, "t", bg_id=f"b{iid:07d}")
    at = _ts(hours=session_age_h)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (at, iid))
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록")
    tracker.merge_req_mark(conn, rid, "merged")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(hours=merged_age_h), rid))
    conn.commit()
    return iid, rid


def test_items_has_l_last():
    assert pan_check.ITEMS[-1] == ("l", "끊긴 꼬리")


def test_l_broken_tail_listed(conn):
    iid, rid = _b2(conn)
    ok = _issue(conn, title="멀쩡")                    # 아직 안 띄운 이슈는 끊김이 아니다
    found = _check(conn)
    assert _ids(found, "l") == [iid]
    assert found["l"][0]["title"] == "트랙"
    assert str(rid) in _why(found, "l", iid)
    assert ok not in _ids(found, "l")


def test_l_why_is_the_broken_why_from_kind_of(conn):
    import chain_state
    iid, _rid = _b2(conn)
    want = chain_state.kind_of(conn, tracker.get(conn, iid), live=set())["broken"]["why"]
    assert _why(_check(conn), "l", iid) == want


def test_l_keeps_a_finished_ledger_left_open(conn):
    """판이 다 끝난 장부 이슈의 갈래는 닫을 차례로 바뀌었지만(이슈 #20018) 머지 뒤 안 닫힌 것은 종전대로 올린다."""
    iid, rid = _b2(conn)
    tracker.update(conn, iid, body=_ledger("상태: 안 함 1.1", "상태: 안 함 1.2"))
    assert _ids(_check(conn), "l") == [iid] and str(rid) in _why(_check(conn), "l", iid)
    calm = _issue(conn, _ledger("상태: 안 함 1.1", "상태: 안 함 1.2"))
    assert calm not in _ids(_check(conn), "l")


def test_l_skips_live_session(conn):
    iid, _rid = _b2(conn)
    assert _ids(_check(conn, live={iid}), "l") == []


def test_l_skips_archived(conn):
    iid, _rid = _b2(conn)
    _archive(conn, iid, _day(5))
    assert _ids(_check(conn), "l") == []


def test_l_wait_push_tag_beats_b2(conn):
    """wait:push 태그가 있으면 B2 보다 먼저 「기다림」이라 끊김으로 올리지 않는다(kind_of 순서)."""
    iid, _rid = _b2(conn, tags="wait:push")
    assert _ids(_check(conn), "l") == []


def test_l_closed_issue_is_not_listed(conn):
    iid, _rid = _b2(conn, state="done")
    assert _ids(_check(conn), "l") == []


def test_l_counted_with_other_items_in_one_issue_title(conn):
    """같은 이슈가 c 와 l 에 함께 걸려도 제목 건수는 서로 다른 이슈 수다."""
    iid, _rid = _b2(conn)
    found = {"c": [{"id": iid, "title": "트랙", "why": "갱신"}], "l": [{"id": iid, "title": "트랙", "why": "머지"}]}
    title, body = pan_check.digest(found, OPS_SVC_BASE)
    assert "1건" in title and "l. 끊긴 꼬리 1건" in body and "c. 오래된 wait:merge 1건" in body


def test_l_registry_failure_reason_row(conn, monkeypatch):
    iid, _rid = _b2(conn)

    def _boom(*a, **k):
        raise sessguard.RegistryError("폴더가 없다")
    monkeypatch.setattr(sessguard, "registry_rows", _boom)
    found = pan_check.candidates(conn, doc_texts={})
    assert [x["id"] for x in found["l"]] == [None]
    assert "레지스트리" in found["l"][0]["why"]
    assert found["l"][0]["title"] == ""
    title, body = pan_check.digest(found, OPS_SVC_BASE)
    assert "l. 끊긴 꼬리 — " in body and "레지스트리" in body


def test_l_reads_registry_once_when_live_not_given(conn, monkeypatch):
    live = _b2(conn)[0]
    dead = _b2(conn)[0]
    calls = []
    rows = [{"sid": "s", "bg": f"b{live:07d}", "pid": 1, "status": "idle", "status_at": 0, "sock": ""}]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: calls.append(1) or rows)
    assert _ids(pan_check.candidates(conn, doc_texts={}), "l") == [dead]
    assert len(calls) == 1


def test_l_without_candidates_does_not_read_registry(conn, monkeypatch):
    """열린 이슈가 없으면 레지스트리를 읽을 까닭이 없다 — 읽기 실패로 빈 날에 사유 줄이 뜨지 않는다."""
    def _boom(*a, **k):
        raise sessguard.RegistryError("x")
    monkeypatch.setattr(sessguard, "registry_rows", _boom)
    assert pan_check.candidates(conn, doc_texts={})["l"] == []


def _fresh(code):
    """새 해석기에서 code 를 돈다(-I — 환경·현재 폴더를 안 본다). 관제소 디렉터리는 sys.path 에 직접 넣는다."""
    import subprocess
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); " + code, here],
                          capture_output=True, text=True)


def test_pan_check_import_does_not_load_chain_state():
    """chain_state 가 pan_check 를 머리에서 import 하므로, pan_check 는 chain_state 를 candidates 안에서만 싣는다."""
    r = _fresh("import sys, pan_check; print('chain_state' in sys.modules)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "False"


def test_chain_cli_import_does_not_load_judgement_modules():
    """`bin/chain` 은 JSON 을 글로 바꿀 뿐이다 — 판정 모듈과 그 무거운 이웃을 싣지 않는다(#1955 기동 +55ms)."""
    r = _fresh("import sys, chain_cli; print(sorted(m for m in ('chain_state', 'tracker', 'sessguard', 'sessionlist', "
               "'pan_check', 'workledger') if m in sys.modules))")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_chain_state_import_still_works_and_loads_pan_check():
    r = _fresh("import sys, chain_state; print('pan_check' in sys.modules)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "True"

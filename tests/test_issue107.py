"""이슈 #107 — 이슈 처리 자동화: 차단을 앞으로 당기고 결정을 잃지 않게.

그물의 축은 넷이다: ① 상류 지침 주입(부모 사슬의 미응답 결정이 발사
프롬프트에 닿는가) ② 결정 승계 게이트(미응답 결정이 닫기와 함께 증발하지
않는가) ③ 결정 알림(생성 즉시 + 조용시간에 막힌 알림 야간 정지 깨우기,
이슈 #404 Task 10 — 옛 4h 재알림 폐기) ④ push 재개(wait:push 대기 이슈가
push 감지로 자동 발사되는가). 각 게이트는 변이 방향(응답 있는 결정 →
정상 통과)까지 함께 잰다.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import dispatch
import issues
import notify
import pan_ledger
import preflight
from helpers import capture_notes, notices_to_phone
import said
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _today_at(hhmm):
    """오늘의 그 시각. **절대 날짜를 박지 않는다** — 달력이 도달하면 게이트가
    빨개진다. 조용시간(기본 22:00~07:30) 밖 시각을 주입해, 그물이 밤에 돌아도
    거짓 RED 를 내지 않게 한다(`tests/test_decisions.py` 의 헬퍼와 같은 모양)."""
    h, m = hhmm.split(":")
    return datetime.datetime.now().replace(
        hour=int(h), minute=int(m), second=0,
        microsecond=0).isoformat(timespec="seconds")


NOON = "12:00"        # 어떤 조용시간 설정에도 안 걸리는 낮 시각


def _report(conn, iid):
    conn.execute(
        "INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
        (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    conn.commit()


# ── tracker: 사슬 걷기·응답 판정 ────────────────────────────────────────

def test_ancestor_ids_walks_up_nearest_first(conn):
    a = tracker.create(conn, "뿌리", size="M")
    b = tracker.create(conn, "중간", parent_id=a, size="M")
    c = tracker.create(conn, "말단", parent_id=b, size="M")
    assert tracker.ancestor_ids(conn, c) == [b, a]
    assert tracker.ancestor_ids(conn, a) == []


def test_ancestor_ids_stops_on_cycle(conn):
    a = tracker.create(conn, "a", size="M")
    b = tracker.create(conn, "b", parent_id=a, size="M")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.commit()
    assert tracker.ancestor_ids(conn, b) == [a]      # 무한루프 없이 멈춘다


def test_is_user_reply_convention_for_backfill():
    """백필(decisions.backfill·이슈 #404) 전용 관례 — 런타임 판정에는 더는
    안 쓰지만(양방향 오탐 실증, #385·#304), 옛 로그를 결정 행으로 옮길 때는
    여전히 이 규칙으로 "그때 사람이 답했는가"를 추정한다."""
    assert tracker.is_user_reply("처리방향 A안으로")
    assert tracker.is_user_reply("무태그 지시도 응답이다")
    assert not tracker.is_user_reply("[완료] 끝")
    assert not tracker.is_user_reply("[기본값 적용] X → Y")
    assert not tracker.is_user_reply("  ")


def test_unanswered_decisions_reads_decision_state(conn):
    """판정 원천은 `issue_decision.state` 다(이슈 #404) — 응답된 결정만
    빠지고, 그 뒤에 무슨 로그가 오든(세션 로그 포함) 무관하다. 옛 판정은
    "그 결정 로그 뒤에 대괄호로 안 시작하는 로그가 있는가" 였다."""
    iid = tracker.create(conn, "이슈", size="M")
    a = tracker.add_decision(conn, iid, title="A or B", body="A or B?")
    b = tracker.add_decision(conn, iid, title="C or D", body="C or D?")
    tracker.answer_decision(conn, a, answer="A", by="user")
    tracker.add_log(conn, iid, "[완료] 세션 로그는 응답이 아니다")
    out = tracker.unanswered_decisions(conn, iid)
    assert [r["id"] for r in out] == [b]
    assert [e["text"] for e in out] == ["C or D?"]


def test_unanswered_decisions_oldest_first(conn):
    iid = tracker.create(conn, "이슈", size="M")
    a = tracker.add_decision(conn, iid, title="첫째", body="첫째")
    b = tracker.add_decision(conn, iid, title="둘째", body="둘째")
    out = tracker.unanswered_decisions(conn, iid)
    assert [r["id"] for r in out] == [a, b]
    assert [r["seq"] for r in out] == [1, 2]


def test_upstream_guidance_picks_only_decisions_and_directions(conn):
    a = tracker.create(conn, "부모", size="M")
    b = tracker.create(conn, "자식", parent_id=a, size="M")
    # 처리방향이 먼저, 결정이 나중 — 나중 결정은 그 처리방향으로 응답되지
    # 않는다(응답 판정은 issue_decision.state 뿐, 로그 순서와 무관).
    tracker.add_log(conn, a, "처리방향 접속 정보는 192.0.2.43")
    issues.handle_log(a, _form(text="[결정 필요] 세트 신원?", back=""))
    tracker.add_log(conn, a, "[완료] 판 닫음")           # 잡음 — 안 실린다
    out = tracker.upstream_guidance(conn, b)
    texts = [e["text"] for e in out]
    assert "[결정 필요] 세트 신원?" in texts
    assert "처리방향 접속 정보는 192.0.2.43" in texts
    assert "[완료] 판 닫음" not in texts
    assert all(e["issue_id"] == a for e in out)


def test_upstream_guidance_excludes_answered_decisions(conn):
    a = tracker.create(conn, "부모", size="M")
    b = tracker.create(conn, "자식", parent_id=a, size="M")
    issues.handle_log(a, _form(text="[결정 필요] 답 받은 결정", back=""))
    did = tracker.decisions(conn, a)[0]["id"]
    tracker.answer_decision(conn, did, answer="그렇게 하자", by="user")
    tracker.add_log(conn, a, "처리방향 그렇게 하자")
    out = tracker.upstream_guidance(conn, b)
    # 응답된 결정 자체는 빠지고, 응답(처리방향)은 지침으로 남는다
    assert [e["text"] for e in out] == ["처리방향 그렇게 하자"]


# ── issues: 발사 프롬프트 상류 지침 절 ──────────────────────────────────

def test_session_prompt_without_ancestors_has_no_upstream_block(conn):
    iid = tracker.create(conn, "혼자 이슈", body="본문", size="M")
    p = issues.session_prompt(tracker.get(conn, iid))
    assert "상류 지침" not in p


def test_session_prompt_injects_upstream_block(conn):
    a = tracker.create(conn, "부모", size="M")
    issues.handle_log(a, _form(text="[결정 필요] 미응답 결정", back=""))
    b = tracker.create(conn, "자식", parent_id=a, size="M")
    p = issues.session_prompt(tracker.get(conn, b))
    assert "상류 지침" in p
    assert f"- #{a} " in p and "미응답 결정" in p


def test_upstream_block_caps_entries(conn):
    a = tracker.create(conn, "부모", size="M")
    for i in range(issues.PROMPT_UPSTREAM_MAX + 3):
        issues.handle_log(a, _form(text=f"[결정 필요] 결정 {i}", back=""))
    b = tracker.create(conn, "자식", parent_id=a, size="M")
    blk = issues._upstream_block(b)
    assert "(외 3건 — 부모 이슈 페이지 참조)" in blk


# ── issues: 결정 승계 게이트(닫기) ──────────────────────────────────────

def test_close_refused_when_decision_unanswered_and_no_followup(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text="[결정 필요] 세트 신원?", back=""))
    code, text = issues.handle_close_api(iid, "끝")
    assert code == 409
    assert "--drop-decisions" in text and "issue-followup" in text
    assert tracker.get(conn, iid)["state"] != "done"   # 닫히지 않았다


def test_close_carries_decisions_to_open_followup(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text="[결정 필요] 세트 신원?", back=""))
    orig_did = tracker.decisions(conn, iid)[0]["id"]
    orig_title = tracker.get_decision(conn, orig_did)["title"]
    kid = tracker.create(conn, "후속", parent_id=iid, size="M")
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200 and f"decisions-carried: 1건 → #{kid}" in text
    assert tracker.get(conn, iid)["state"] == "done"
    kid_logs = [e["text"] for e in tracker.logs(conn, kid)]
    assert any(t.startswith("[결정 필요] ") and "이월" in t and "세트 신원?" in t
               for t in kid_logs)
    par_logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith("[결정 이월]") for t in par_logs)
    # Task 11 — "로그 복제"가 아니라 "행 이동": 원본은 carried 로 닫히고
    # 자식에 새 열린 행이 생긴다. carried_from/carried_to 로 서로를 가리켜야
    # 대기함이 원본과 사본을 별개 질문으로 안 보인다.
    moved = tracker.unanswered_decisions(conn, kid)
    assert len(moved) == 1
    assert moved[0]["title"] == orig_title
    assert moved[0]["carried_from"] == orig_did
    orig = tracker.get_decision(conn, orig_did)
    assert orig["state"] == "carried"
    assert orig["carried_to"] == moved[0]["id"]


def test_close_passes_when_decision_answered(conn):
    """변이 방향 — 응답 있는 결정은 게이트에 안 걸린다."""
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text="[결정 필요] A or B?", back=""))
    did = tracker.decisions(conn, iid)[0]["id"]
    tracker.answer_decision(conn, did, answer="A", by="user")
    said.mark(conn, iid, f"dec-{did}", "그대로", line="A 로 했다")      # 글로 적은 답은 처리도 남겨야 닫힌다(이슈 #20836)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200 and "decisions-carried" not in text
    assert tracker.get(conn, iid)["state"] == "done"


def test_close_drop_decisions_escape_leaves_log(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text="[결정 필요] 더는 유효하지 않은 결정",
                                 back=""))
    did = tracker.decisions(conn, iid)[0]["id"]
    code, _text = issues.handle_close_api(iid, "끝",
                                          drop_decisions="대상이 폐기됨",
                                          end="완료")
    assert code == 200 and tracker.get(conn, iid)["state"] == "done"
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith("[결정 폐기] 대상이 폐기됨") for t in logs)
    # 최종 리뷰 finding 1 — 로그만이 아니라 행도 dropped 로 전이한다(spec
    # §3.2). 안 그러면 닫힌 이슈가 /decisions 대기함·홈 배지에 계속 뜬다.
    assert tracker.get_decision(conn, did)["state"] == "dropped"


def test_close_retry_on_done_issue_skips_decision_gate(conn):
    """멱등 재시도 계약 — done 이슈 재호출은 게이트를 안 탄다(리포트 게이트와
    같은 원칙)."""
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    tracker.update(conn, iid, state="done")
    tracker.add_log(conn, iid, "[결정 필요] 닫힌 뒤 남은 결정")
    code, _ = issues.handle_close_api(iid, "재시도")
    assert code == 200


# ── issues: 결정 로그 생성 즉시 폰 알림 ─────────────────────────────────

def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def test_handle_log_decision_publishes_note(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    sent = capture_notes(monkeypatch)
    issues.handle_log(iid, _form(text="[결정 필요] A or B?", back=""))
    assert len(sent) == 1
    # 딥링크(이슈 #404 Task 3) — 알림은 이슈 화면이 아니라 이 로그 한 줄이
    # 만든 결정 행을 직접 가리킨다(옛 계약은 /issues/{iid} 였다).
    did = tracker.decisions(conn, iid)[0]["id"]
    assert f"/decisions?d={did}" in json.dumps(sent[0])
    assert sent[0]["title"].startswith("답 필요 · ") and "A or B?" in sent[0]["body"]   # 꼴 손질(판 3) 뒤엔 제목은 `답 필요 · #N …`, 요지(결정 제목)는 본문 몫
    assert "→ 결정 카드" in sent[0]["body"]


def test_handle_log_plain_text_no_note(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    sent = capture_notes(monkeypatch)
    issues.handle_log(iid, _form(text="그냥 메모", back=""))
    assert sent == []
    assert [e["text"] for e in tracker.logs(conn, iid)] == ["그냥 메모"]


# ── batch: 결정 야간 정지 깨우기(이슈 #404 Task 10 — 옛 4h 재알림 폐기,
#    옛 4h 주기 재알림 함수·상수 자리를 대신한다) ──────────────────────

def test_wake_quiet_decisions_once_per_decision(conn, monkeypatch):
    """결정 하나엔 하루 한 번만 — 실제로 도달했으면 `notified_at` 이 박혀
    두 번째 tick 은 그 행을 아예 안 본다(옛 `session_event` 가림 자리를
    `notified_at` 자체가 대신한다)."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_decision(conn, iid, title="오래된 미응답", body="b")
    sent = capture_notes(monkeypatch)
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 1
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 0   # 1회만
    assert len(sent) == 1


def test_wake_quiet_decisions_skips_answered(conn, monkeypatch):
    """이미 답한 결정은 `state='open'` 조회에서 애초에 빠진다."""
    b = tracker.create(conn, "응답됨", size="M")
    did = tracker.add_decision(conn, b, title="답 받음", body="b")
    tracker.answer_decision(conn, did, answer="그렇게", by="user")
    sent = capture_notes(monkeypatch)
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 0 and sent == []


def test_wake_quiet_decisions_caps_backfilled(conn, monkeypatch):
    """무조건 제외는 종착지를 없애 결정 13건이 9~17일 멈췄다(이슈 #659).
    이제 하루 `STALE_DECISION_WAKE_PER_DAY` 건으로 나눠 깨워, 무더기 확정은
    여전히 막으면서 모든 결정이 결국 기한에 오른다.

    예전엔 백필로 옮겨 온 옛 결정을 깨우지 않았다(이슈 #440 라이브 실측).
    `decisions.backfill` 은 `notified_at` 을 일부러 비워 둔다 — 박으면 옛
    결정이 1시간 뒤 `apply_decision_defaults` 로 무더기 확정되기 때문이다.
    옛 설계는 그 방어를 위해 백필 결정을 무조건 제외했는데, 그 결과 13건이
    네 레인 모두에서 빠져 9~17일 멈췄다. 새 설계는 상한을 도입해 하루 3건만
    깨우므로 무더기 확정 방지(한 tick 에 많이 깨어나지 않음)를 유지하면서도
    모든 결정이 결국 기한에 도달한다(매일 일부가 진행).

    최종 리뷰 finding 4: 예전 버전은 백필 1건만 만들어 묵은⇒1, 실시간⇒1
    을 쟀다 — `_decision_is_backfilled` 를 항상 False 로 바꿔도 초록이라
    이름(caps_backfilled)이 약속하는 상한을 실제로 건드리지 못했다. 지금은
    `STALE_DECISION_WAKE_PER_DAY + 1` 건을 만들어 상한 건수만 깨는지 재고,
    분류(백필 vs 실시간)도 짝으로 다시 잰다."""
    iid = tracker.create(conn, "이슈", size="M")

    def _backfilled(n):
        lid = tracker.add_log(conn, iid, f"옛 [결정 필요] 로그 {n}")
        did = tracker.add_decision(conn, iid, log_id=lid, title=f"옛 결정 {n}",
                                   body="b")
        # 로그는 어제, 결정 행은 오늘 — 백필이 남기는 시차다.
        conn.execute("UPDATE issue_log SET at=? WHERE id=?",
                     ("2026-09-07T10:00:00", lid))
        conn.execute("UPDATE issue_decision SET created=? WHERE id=?",
                     ("2026-09-08T19:45:33", did))
        conn.commit()
        return did

    stale_ids = [_backfilled(n)
                for n in range(batch.STALE_DECISION_WAKE_PER_DAY + 1)]
    sent = capture_notes(monkeypatch)
    woken = batch.wake_quiet_decisions(now=_today_at(NOON))
    stale_woken = sum(1 for d in stale_ids
                      if tracker.get_decision(conn, d)["notified_at"])
    assert woken == batch.STALE_DECISION_WAKE_PER_DAY
    assert stale_woken == batch.STALE_DECISION_WAKE_PER_DAY
    # 같은 이슈의 결정이라 폰엔 첫 건만 간다 — 나머지는 몰림(`burst`)이고 몰림은 「알렸다」로 쳐서
    # 깨운 건수·`notified_at` 은 상한 그대로다(이슈 #1231). 몰림이 False 였다면 둘째부터 영영 못 깬다.
    assert len(sent) == 1
    assert [r[0] for r in conn.execute(
        "SELECT gate FROM notification WHERE kind='decision' ORDER BY id")] \
        == [""] + ["burst"] * (batch.STALE_DECISION_WAKE_PER_DAY - 1)

    # 짝 — 로그와 같은 순간에 생긴 실시간 결정은 상한과 무관하게 즉시
    # 깨운다(상한이 백필에만 걸린다는 분류를 다시 잰다).
    lid2 = tracker.add_log(conn, iid, "새 [결정 필요] 로그")
    did2 = tracker.add_decision(conn, iid, log_id=lid2, title="새 결정", body="b")
    at2 = conn.execute("SELECT at FROM issue_log WHERE id=?",
                       (lid2,)).fetchone()["at"]
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (at2, did2))
    conn.commit()
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 1
    assert tracker.get_decision(conn, did2)["notified_at"]
    assert len(sent) == 1                   # 같은 이슈 10분 안이라 이것도 몰림


def test_wake_quiet_decisions_publish_failure_retries(conn, monkeypatch):
    """발행이 실패하면(ntfy 불통) `notified_at` 을 안 박는다 — 다음 tick 이
    같은 행을 다시 시도한다."""
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="ntfy 불통", body="b")
    capture_notes(monkeypatch, ok=False)
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 0
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")
    capture_notes(monkeypatch)
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 1   # 다음 tick 재시도


# ── batch: push 재개 ────────────────────────────────────────────────────

@pytest.fixture
def push_state(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))


def test_resume_first_run_only_baselines(conn, push_state, monkeypatch):
    iid = tracker.create(conn, "대기", tags="wait:push", size="M")
    called = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: called.append(a) or "launched · x")
    n, _ = batch.resume_on_push(tip="aaa1111")
    assert n == 0 and called == []               # 기준선만 — 소급 발사 없음
    assert tracker.get(conn, iid)["tags"] == "wait:push"


def test_resume_launches_tagged_open_issues_on_tip_change(conn, push_state,
                                                          monkeypatch):
    tagged = tracker.create(conn, "대기", tags="ci,wait:push,repo:edge", size="M")   # 저장소를 정한 대기(이슈 #20179 판 2)
    plain = tracker.create(conn, "무관", size="M")
    done = tracker.create(conn, "끝난 대기", tags="wait:push", size="M")
    tracker.update(conn, done, state="done")
    launched = []
    monkeypatch.setattr(
        issues, "_auto_launch",
        lambda c, iid, last, **kw: launched.append((iid, kw))
        or "launched · ab12cd34 (push 재개)")
    capture_notes(monkeypatch)
    batch.resume_on_push(tip="aaa1111")                    # 기준선
    n, summary = batch.resume_on_push(tip="bbb2222")       # tip 변화 → 재개
    assert n == 1 and [x[0] for x in launched] == [tagged]
    assert f"#{tagged}" in summary
    row = tracker.get(conn, tagged)
    assert row["tags"] == "ci,repo:edge"                   # 1회성 표식 제거
    assert any("[push 재개]" in e["text"] for e in tracker.logs(conn, tagged))
    assert tracker.get(conn, plain)["tags"] == ""
    # 같은 tip 재호출 — 아무것도 안 뜬다
    launched.clear()
    n, _ = batch.resume_on_push(tip="bbb2222")
    assert n == 0 and launched == []


def test_resume_failed_launch_keeps_tag_and_tells_truth(conn, push_state,
                                                        monkeypatch):
    """양 상태 매트릭스(독립 리뷰 Important) — 발사가 안 된 갈래에서 태그가
    살아남고 로그가 사실만 말하는가. 반대 갈래(성공 → 태그 제거)는
    test_resume_launches_tagged_open_issues_on_tip_change 가 잰다."""
    iid = tracker.create(conn, "대기", tags="wait:push,repo:edge", size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, i, last, **kw:
                        "launch-blocked: 프리플라이트 실패 — x")
    capture_notes(monkeypatch)
    batch.resume_on_push(tip="aaa1111")
    n, summary = batch.resume_on_push(tip="bbb2222")
    assert n == 0
    assert tracker.get(conn, iid)["tags"] == "wait:push,repo:edge"   # 태그 유지
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith("[push 재개 실패]") for t in logs)
    assert not any(t.startswith("[push 재개]") and "자동 발사" in t
                   for t in logs)                          # 거짓 성공 로그 없음
    # 자원 복구 후 다음 push — 태그가 남아 있으니 다시 시도된다
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, i, last, **kw: "launched · ab12cd34 (push 재개)")
    n2, _ = batch.resume_on_push(tip="ccc3333")
    assert n2 == 1 and tracker.get(conn, iid)["tags"] == "repo:edge"


def test_resume_caps_launches(conn, push_state, monkeypatch):
    ids = [tracker.create(conn, f"대기{i}", tags="wait:push,repo:edge", size="M") for i in range(5)]
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: launched.append(iid)
                        or "launched · x (push 재개)")
    capture_notes(monkeypatch)
    batch.resume_on_push(tip="aaa1111")
    n, summary = batch.resume_on_push(tip="bbb2222")
    assert n == batch.PUSH_RESUME_MAX
    assert launched == ids[:batch.PUSH_RESUME_MAX]
    for over in ids[batch.PUSH_RESUME_MAX:]:
        assert tracker.get(conn, over)["tags"] == "wait:push,repo:edge"   # 태그 유지
    assert "상한" in summary


# ── preflight: 자원 추출·두드리기(이슈 #107 5항 a층) ────────────────────

def test_extract_resources_patterns():
    body = ("빌드 서버 ssh esq@192.0.2.43 로 접속, ES 는 "
            "http://192.0.2.42:9200 확인, 캐시 192.0.2.9:6379 두드리고 "
            "체크아웃은 ~/git/EdgeSquare 다. 메일은 user@example.com 으로.")
    res = preflight.extract_resources(body)
    labels = [r["label"] for r in res]
    assert "ssh 192.0.2.43 (22)" in labels
    assert "192.0.2.42:9200" in labels
    assert "192.0.2.9:6379" in labels
    assert "~/git/EdgeSquare" in labels
    # 메일 주소는 ssh 대상이 아니다 — 22 포트 검사로 둔갑하면 무관한 실패가
    # 발사를 막는다
    assert not any("example.com" in x for x in labels)


def test_extract_resources_ssh_port_option_not_host():
    """`ssh -p 2222 host` 의 2222(옵션 값)를 호스트로 오인하지 않는다(독립
    리뷰 Minor) — 틀린 검사는 발사를 막지만, 없는 검사는 종전과 같다."""
    res = preflight.extract_resources("ssh -p 2222 build.internal 로 접속")
    assert not any(r.get("host") == "2222" for r in res)


def test_extract_resources_skips_own_console_host():
    import urllib.parse
    res = preflight.extract_resources(f"이슈: {config.OPS_SVC_BASE}/issues/1")
    assert res == []
    # 옛 http origin(같은 호스트, 스킴만 다르다)도 자기 자신이다.
    old = "http://" + urllib.parse.urlsplit(config.OPS_SVC_BASE).netloc
    assert preflight.extract_resources(f"이슈: {old}/issues/1") == []


def test_extract_resources_dedup_and_cap():
    body = " ".join(f"192.0.2.{i}:80" for i in range(20)) + " 192.0.2.1:80"
    res = preflight.extract_resources(body)
    assert len(res) == preflight.RESOURCE_MAX


def test_probe_tcp_and_path(tmp_path):
    import socket as _s
    srv = _s.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        results = preflight.probe([
            {"kind": "tcp", "label": f"127.0.0.1:{port}",
             "host": "127.0.0.1", "port": port},
            {"kind": "path", "label": str(tmp_path), "path": str(tmp_path)},
            {"kind": "path", "label": "없는 경로",
             "path": str(tmp_path / "no-such-dir" / "x")},
        ], timeout=2)
    finally:
        srv.close()
    assert [r["ok"] for r in results] == [True, True, False]
    assert preflight.summary(results) != ""      # 실패 1건이 요약에 남는다


# ── issues: 이정표 구획(이슈 #107 5항 b층) ──────────────────────────────

def test_apply_milestone_appends_then_replaces():
    b1 = issues.apply_milestone("원래 본문", "1차 계획")
    assert b1.startswith("원래 본문") and "1차 계획" in b1
    assert issues.has_milestone(b1)
    b2 = issues.apply_milestone(b1 + "꼬리 텍스트", "2차 계획")
    assert "2차 계획" in b2 and "1차 계획" not in b2
    assert b2.startswith("원래 본문") and b2.rstrip().endswith("꼬리 텍스트")


def test_milestone_api_updates_body_and_notifies(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    sent = capture_notes(monkeypatch)
    code, text = issues.handle_milestone_api(iid, "## 착수 계획\n- 1단계")
    assert code == 200 and f"#{iid}" in text
    row = tracker.get(conn, iid)
    assert issues.has_milestone(row["body"]) and "1단계" in row["body"]
    assert any("[이정표]" in e["text"] for e in tracker.logs(conn, iid))
    assert len(sent) == 1
    assert issues.handle_milestone_api(iid, "  ")[0] == 400
    assert issues.handle_milestone_api(999999, "x")[0] == 404


LEDGER_TEXT = ("## 판 장부\n크기: L\n판수: 3\n\n### 판 1/3 — 장부\n크기: M\n\n"
               "### 판 2/3 — 이어 가기\n크기: M\n\n### 판 3/3 — 점검\n크기: M")


def _emits(monkeypatch):
    """`notify.emit` 대역 — 진짜 알림은 보내지 않고 (종류, 제목, 본문)을 모은다."""
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, body="", **kw: got.append((kind, title, body)))
    return got


def test_milestone_reregister_keeps_status_lines(conn, monkeypatch):
    """장부 다시 등록(이슈 #1779) — 상태 줄 없는 같은 글로 다시 등록해도 판 1 의 끝남이 남고 로그가 센다."""
    _emits(monkeypatch)
    iid = tracker.create(conn, "트랙", body="본문", size="L")
    assert issues.handle_milestone_api(iid, LEDGER_TEXT)[0] == 200
    assert tracker.logs(conn, iid)[0]["text"] == "[이정표] 판 짜기 갱신"       # 처음엔 옮길 것이 없다
    rid = tracker.merge_req_create(conn, iid, "i1-a", "green")
    tracker.merge_req_mark(conn, rid, "merged", "52811040e8")
    assert pan_ledger.apply(conn, iid, 1, "끝남 52811040e8")[0] == 200
    assert issues.handle_milestone_api(iid, LEDGER_TEXT)[0] == 200
    pans = {p.k: p for p in pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])}
    assert (pans[1].state, pans[1].sha) == ("끝남", "52811040e8")
    assert pans[2].state == "" and pans[3].state == ""
    assert tracker.logs(conn, iid)[0]["text"] == "[이정표] 판 짜기 갱신 — 상태 줄 1개 보존"


def test_milestone_notice_has_no_split_advice(conn, monkeypatch):
    """판수 2 이상 등록도 「분할」을 권하지 않는다 — 같은 이슈에서 판마다 머지로 잇는다(이슈 #1779)."""
    got = _emits(monkeypatch)
    iid = tracker.create(conn, "트랙", body="본문", size="L")
    one = tracker.create(conn, "한 판", body="본문", size="S")
    issues.handle_milestone_api(iid, LEDGER_TEXT)
    issues.handle_milestone_api(one, "크기: S\n판수: 1\n근거: 작다\n\n착수 계획: 바로")
    assert got == [
        ("plan_ready", f"🗺 판 짜기 완료: #{iid} 트랙",
         "판 3개 장부가 붙었다 — 같은 이슈에서 판마다 머지로 잇는다. 이슈를 열어 계획을 확인하고 발사해라"),
        ("plan_ready", f"🗺 판 짜기 완료: #{one} 한 판", "발사 가능하다 — 이슈를 열어 계획을 확인하고 발사해라")]
    assert not any("분할" in t + b for _k, t, b in got)


def test_preflight_page_blocks_on_failure_and_offers_force(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", body="ssh 192.0.2.99 확인", size="M")
    row = tracker.get(conn, iid)
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "ssh 192.0.2.99 (22)", "ok": False, "detail": "timed out"}],
        "ssh 192.0.2.99 (22): timed out"))
    page = issues._preflight_page(iid, row, {"token": ["T"], "model": ["opus"]})
    assert "도달성 검사 실패" in page and "그래도 띄우기" in page
    assert 'name="pf_force" value="1"' in page
    assert "milestone-launch" in page            # 이정표 산출 버튼 동반


def test_preflight_page_passes_when_green_and_milestone_present(conn,
                                                                monkeypatch):
    iid = tracker.create(conn, "이슈",
                         body=issues.apply_milestone("본문", "계획"), size="M")
    row = tracker.get(conn, iid)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    assert issues._preflight_page(iid, row, {}) == ""


def test_preflight_page_passes_when_scope_present(conn, monkeypatch):
    """합격선(`issue-scope`)이 붙은 이슈는 판 짜기를 권하지 않는다(이슈 #1283) — 이번 판이
    이미 닫혔다. #1216 은 합격선을 붙이고 띄웠는데 이정표 마커만 봐서 이 카드에 멈췄다."""
    iid = tracker.create(conn, "이슈",
                         body=issues.apply_scope("본문", "X 까지, Y 는 밖"), size="M")
    row = tracker.get(conn, iid)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    assert issues._preflight_page(iid, row, {}) == ""


def test_preflight_page_scope_does_not_hide_reachability_failure(conn, monkeypatch):
    """합격선이 지우는 것은 판 짜기 카드뿐이다 — 도달성 실패는 그대로 멈춘다."""
    iid = tracker.create(conn, "이슈", body=issues.apply_scope("ssh 192.0.2.99", "X"), size="M")
    row = tracker.get(conn, iid)
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "ssh 192.0.2.99 (22)", "ok": False, "detail": "timed out"}], "timed out"))
    page = issues._preflight_page(iid, row, {"token": ["T"]})
    assert "도달성 검사 실패" in page and "판 짜기가 안 됐다" not in page


def test_preflight_page_empty_body_passes(conn, monkeypatch):
    """본문 없는 이슈는 이정표를 권하지 않는다 — 계획 재료가 없다."""
    iid = tracker.create(conn, "빠른 등록 이슈", size="M")
    row = tracker.get(conn, iid)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    assert issues._preflight_page(iid, row, {}) == ""


def test_session_launch_interstitial_before_dispatch(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", body="ssh 192.0.2.99 확인", size="M")
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "x", "ok": False, "detail": "no route"}], "x: no route"))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("발사 전에 막혀야 한다"))
    code, body, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert code == 200 and "도달성 검사 실패" in body and loc == ""


def test_auto_launch_blocked_by_preflight(conn, monkeypatch):
    parent = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", body="ssh 192.0.2.99", parent_id=parent, size="M")
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "x", "ok": False, "detail": "no route"}], "x: no route"))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("차단돼야 한다"))
    capture_notes(monkeypatch)
    line = issues._auto_launch(conn, kid, {})
    assert line.startswith("launch-blocked")
    assert any("[프리플라이트 차단]" in e["text"]
               for e in tracker.logs(conn, kid))


def test_auto_launch_preflight_block_alerts_once_a_day(conn, monkeypatch):
    """같은 이슈의 프리플라이트 차단은 하루 한 번만 폰에 간다(이슈 #1231) — 재개 루프가 같은 막힘을
    tick 마다 다시 일으키면 같은 알림이 줄줄이 울린다. 둘째 행은 원장에 `dedup` 으로 남는다."""
    parent = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", body="ssh 192.0.2.99", parent_id=parent, size="M")
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "x", "ok": False, "detail": "no route"}], "x: no route"))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("차단돼야 한다"))
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # `launch_blocked` 는 기록 갈래다(#20415 판 2 — 공장값 알림함만)
    monkeypatch.setattr(notify, "_now", lambda: _today_at(NOON))     # 밤에 돌아도 조용시간에 안 걸리게
    assert issues._auto_launch(conn, kid, {}).startswith("launch-blocked")
    assert issues._auto_launch(conn, kid, {}).startswith("launch-blocked")
    assert len(sent) == 1
    rows = conn.execute("SELECT gate, dedup FROM notification WHERE kind='launch_blocked' ORDER BY id").fetchall()
    assert [r["gate"] for r in rows] == ["", "dedup"]
    assert rows[0]["dedup"] == f"preflight_block:{kid}:{tracker._now()[:10]}"


def _block_relaunch(monkeypatch):
    import sessguard
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda *a, **kw: (False, "산 세션이 있다"))


def _block_preflight(monkeypatch):
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        [{"label": "x", "ok": False, "detail": "no route"}], "x: no route"))


def _block_launch_place(monkeypatch):
    import repos
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))

    def _refuse(*a, **kw):
        raise repos.NoLaunchRepo("등록 저장소가 없다")
    monkeypatch.setattr(dispatch, "launch_place", _refuse)


@pytest.mark.parametrize("block", [_block_relaunch, _block_preflight, _block_launch_place],
                         ids=["relaunch", "preflight", "launch_place"])
def test_launch_block_daily_dedup_counts_only_delivered(conn, monkeypatch, block):
    """하루 1건은 **폰에 닿은** 것만 센다(이슈 #1231 최종 리뷰 I1) — 01:00 조용시간에 막힌 시도가 dedup 을
    먹으면 그날 07:35·10:00 의 차단은 모두 `dedup` 이 되어 배너가 끝내 안 온다."""
    parent = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", body="ssh 192.0.2.99", parent_id=parent, size="M")
    block(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail("차단돼야 한다"))
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # `launch_blocked` 는 기록 갈래다(#20415 판 2 — 공장값 알림함만)
    for hhmm in ("01:00", "07:35", "10:00"):
        monkeypatch.setattr(notify, "_now", lambda hhmm=hhmm: _today_at(hhmm))
        assert issues._auto_launch(conn, kid, {}).startswith("launch-blocked")
    assert len(sent) == 1
    rows = conn.execute("SELECT gate, sent FROM notification WHERE kind='launch_blocked' ORDER BY id").fetchall()
    assert [(r["gate"], r["sent"]) for r in rows] == [("quiet", 0), ("", 1), ("dedup", 0)]


# ── console: 신규 액션 라우팅(허용목록 등재 — 라이브 스모크에서 잡힌 구멍) ──

def test_parse_issue_path_accepts_new_actions():
    """parse_issue_path 의 액션 허용목록이 첫 관문이다 — 여기 없으면 raw
    분기(is_*_call)도 폼 elif 도 영영 안 불린다(배포 스모크 403 실측).
    핸들러 직접 호출 테스트는 이 구멍을 못 본다."""
    import console
    assert console.parse_issue_path("/issues/7/milestone") == (7, "milestone")
    assert console.parse_issue_path("/issues/7/merge-request") == \
        (7, "merge-request")
    assert console.parse_issue_path("/issues/7/milestone-launch") == \
        (7, "milestone-launch")
    assert console.is_milestone_call("/issues/7/milestone")
    assert console.is_merge_request_call("/issues/7/merge-request")


# ── issues: 후속 등록 --wait-push ───────────────────────────────────────

def test_handoff_wait_push_tags_and_skips_launch(conn, monkeypatch):
    iid = tracker.create(conn, "부모", size="M")
    # 부모의 최근 발사 옵션이 auto_next=1 이어도 wait_push 면 발사하지 않는다
    tracker.add_session(conn, iid, "i1x1", bg_id="deadbeef", auto_next=1)
    monkeypatch.setattr(
        issues, "_auto_launch",
        lambda *a, **kw: pytest.fail("wait_push 인데 발사됐다"))
    code, text = issues.handle_handoff_api(iid, "push 후 확인", "본문",
                                           wait_push="1")
    assert code == 200 and "wait:push" in text
    new_id = int(text.splitlines()[0].split("#")[1].split(" ")[0])
    assert "wait:push" in tracker.get(conn, new_id)["tags"].split(",")


def test_wake_quiet_decisions_gated_push_does_not_stamp_or_spin(conn, monkeypatch):
    """**막힘은 실패가 아니다**(독립 리뷰 I1) — 다만 이슈 #404 Ruling R9 가
    옛 설계를 뒤집는다. 옛 4h 주기 재알림 함수는 막혔을 때 `decision_remind`
    이벤트를 남겨 재시도를 영구히 끊었는데, 그 설계 자체가 R9 의 결함이었다
    — 최초 알림이 조용시간에 막힌 결정은 `notified_at` 이 영영 안 박혀
    되짚을 길이 없었다. `wake_quiet_decisions` 는 거꾸로, 막히면 아무것도
    안 박는다(`notified_at` 그대로 비어 있다) — 그래서 다음 tick 이 다시
    시도한다. 여기서 '스핀하지 않는다'는 한 호출이 같은 행을 여러 번
    건드리지 않는다는 뜻이지, tick 간 재시도 자체를 막는다는 뜻이 아니다
    (그건 이제 의도된 동작이다 — 그렇지 않으면 결정이 영영 안 깨어난다)."""
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="음소거", body="b")
    monkeypatch.setattr(notify, "_dispatch",
                        lambda n: pytest.fail("막혔는데 발송하면 안 된다"))
    tracker.setting_set(conn, "notify.mute_kinds", "decision")

    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 0   # 실제로 안 갔다
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")

    # 다음 tick 도 (여전히 막혀 있으니) 0건이지만, 다시 *시도*는 한다 —
    # 게이트 행이 하나 더 쌓이는 게 그 증거다(옛 설계처럼 영구 침묵하지
    # 않는다).
    assert batch.wake_quiet_decisions(now=_today_at(NOON)) == 0
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")
    gates = [r["gate"] for r in conn.execute(
        "SELECT gate FROM notification ORDER BY id")]
    assert gates == ["mute", "mute"]

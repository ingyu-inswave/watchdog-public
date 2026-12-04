"""팀 콘솔 P5 최종 리뷰 고침(이슈 #1161) — 상태 기계의 세 틈.

- I-1: 확인 불가가 된 `submit_after` 가 그 실행기의 개인 큐를 영영 세우지 않는다 — 다시 돌려도 해가 없으므로(7.3 「그냥
  끝낸다」) 확인 불가 몫이 곧바로 `cancelled` 로 푼다. 풀리지 않은 채 남았으면(몫이 실패) 주인이 개인 큐 풀기로 푼다.
- I-2: 일반 취소 `POST /api/work/<id>/cancel` 은 머지 계열 일곱을 받지 않는다 — 예약을 쥔 제출의 게이트를 거두면 그
  저장소 착지가 모두 서고, 확인 불가 `merge_land`·`merge_local` 의 풀기 처리를 건너뛴다.
- I-3: 콘솔은 게이트가 실제로 돈 선언(실행기가 결과에 싣는 `origin/<base>` 원문)으로 표식을 재고 사본을 갈아 끼운다 —
  묶을 때 찍은 사본에 `[submit]` 이 없어도 초록을 빨강으로 뒤집지 않고, 다음 게이트 기한도 그 선언의 것이다.

리뷰가 남긴 탐침 셋(`final-review.md` 부록)을 고친 뒤의 기대값으로 옮겼다.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import auth  # noqa: E402
import executor_api  # noqa: E402
import merge_queue  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402
from test_team_queue import M1, MANIFEST, MARKS_TAIL, _issue, _receive, _report_gate, _world, c  # noqa: E402,F401
from test_team_queue_land import FAR, M2, _green, _prepare_sub, _reserve, ext  # noqa: E402,F401

# 묶을 때 찍은 사본 — `[submit]` 이 아직 없다(Task 16 의 선언 커밋 전).
OLD_MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]
marks = ["개인 게이트 : 초록"]
"""


def _session(uid, eid):
    return auth.Principal(uid, "member", "session", executor_id=eid)


def _submit_after(c, w, who):
    uid, eid = who
    sid = _receive(c, who)
    return work.enqueue(c, "submit_after", {"submission": sid, "repo": "r1", "base": "develop", "landed": M1},
                        executor_id=eid, requested_by=str(uid))


# ── I-1 ─────────────────────────────────────────────────────────────────────

def test_uncertain_submit_after_resolves_itself_and_frees_personal_queue(c, ext):
    """재기 때 실행기가 `uncertain` 을 보고해도(장부에 「시작」만) 따라잡기는 곧바로 cancelled 로 풀리고, 그 실행기의
    개인 큐 일(`merge_local`)이 다시 나간다. 늦게 닿은 진짜 결과는 기록 몫으로 받는다(두 번 돌지 않는다)."""
    w = _world(c)
    a_uid, ea = w["a"]
    wid = _submit_after(c, w, w["a"])
    assert [r["id"] for r in work.lease(c, ea, free=0)] == [wid]
    work.report(c, ea, wid, "uncertain", {})
    row = work._get(c, wid)
    assert row["state"] == "cancelled"
    assert json.loads(row["result"]) == {"cancelled_by": team_queue.SUBMIT_AFTER_AUTO_CLEAR, "settled": "auto"}
    nxt = work.enqueue(c, "merge_local", {"request": 1, "repo": "r1"}, executor_id=ea, requested_by=str(a_uid))
    assert [r["id"] for r in work.lease(c, ea, free=0, gate_free=1)] == [nxt]
    seen = []
    c_rec = work._RECORDS["submit_after"]
    work._RECORDS["submit_after"] = lambda conn, r, s, res: (seen.append((r["id"], s, res)), c_rec(conn, r, s, res))
    work.report(c, ea, wid, "done", {"fast_forwarded": M1})
    assert work._get(c, wid)["state"] == "done" and seen and seen[0][:2] == (wid, "done")


def test_uncertain_submit_after_by_lease_expiry_resolves_itself(c, ext):
    """임대 끝(`work.expire`)으로 확인 불가가 돼도 같다 — 실행기가 영영 안 돌아와도 개인 큐가 서지 않는다."""
    w = _world(c)
    _a_uid, ea = w["a"]
    wid = _submit_after(c, w, w["a"])
    work.lease(c, ea, free=0)
    work.expire(c, executor_id=ea, now=FAR)
    assert work._get(c, wid)["state"] == "cancelled"
    assert work._count(c, ea, work.PERSONAL_LOCK_KINDS, ("leased", "started", "uncertain")) == 0


def test_stuck_uncertain_submit_after_is_shown_and_cleared_by_owner(c, ext):
    """확인 불가 몫이 못 풀고 남은 `submit_after`(몫 실패의 뒷길)는 개인 큐 풀기 종류다 — `clear_uncertain` 이 풀고
    주인 알림, 라우트 `work_uncertain_clear` 는 409 가 아니다."""
    w = _world(c)
    a_uid, ea = w["a"]
    wid = _submit_after(c, w, w["a"])
    c.execute("UPDATE work SET state='uncertain', lease_until=? WHERE id=?", (FAR, wid))
    c.commit()
    assert "submit_after" in team_queue.PERSONAL_UNCERTAIN_KINDS
    code, _b, loc = merge_queue.handle_team_post("work_uncertain_clear", wid,
                                                 auth.Principal(a_uid, "member", "cookie"))
    assert (code, loc) == (200, "/merge")
    assert work._get(c, wid)["state"] == "cancelled"
    assert ("notify", "uncertain_cleared", None) in ext


# ── I-2 ─────────────────────────────────────────────────────────────────────

def test_generic_cancel_refuses_reserved_gate_and_repo_keeps_landing(c, ext):
    """리뷰 탐침 — 예약을 쥔 제출의 줄 선 게이트를 제출자 세션 토큰이 일반 취소로 거두지 못한다(409). 게이트는 줄에
    그대로라 꺼진 PC 규칙(`release_stale_reservations`)이 예약을 풀고, 다른 제출의 착지가 나간다."""
    w = _world(c)
    a_uid, ea = w["a"]
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    gid = _reserve(c, w, w["a"], sa)
    code, obj = executor_api.cancel_request(f"/api/work/{gid}/cancel", _session(a_uid, ea))
    assert code == 409 and "/merge/submissions/<n>/cancel" in obj["error"]
    assert work._get(c, gid)["state"] == "queued"
    assert team_queue.release_stale_reservations(c, now=FAR) == [sa]
    _green(c, w, w["b"], sb, M2)
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", sb)


def test_generic_cancel_refuses_every_merge_kind_even_for_admin(c, ext):
    """일곱 종류 모두, 관리자(`executor.any`)도 — 풀기·취소는 `/merge` 의 손잡이 몫. 발사 일은 그대로 취소된다."""
    w = _world(c)
    a_uid, ea = w["a"]
    admin = auth.Principal(int(c.execute("SELECT user_id FROM executor WHERE id=?", (w["hub"],)).fetchone()[0]),
                           "admin", "cookie")
    for kind in work.MERGE_KINDS:
        wid = work.enqueue(c, kind, {"repo": "r1"}, executor_id=ea, requested_by=str(a_uid))
        for who in (_session(a_uid, ea), admin):
            code, obj = executor_api.cancel_request(f"/api/work/{wid}/cancel", who)
            assert code == 409 and kind in obj["error"], (kind, who.via, code)
        assert work._get(c, wid)["state"] == "queued"
    lid = work.enqueue(c, "launch", {"prompt": "p"}, executor_id=ea, requested_by=str(a_uid))
    assert executor_api.cancel_request(f"/api/work/{lid}/cancel", _session(a_uid, ea))[0] == 200


def test_generic_cancel_cannot_bypass_land_uncertain(c, ext):
    """확인 불가 `merge_land` 는 일반 취소로 못 푼다 — 관리자 풀기(`clear_uncertain`)만 제출을 failed 로 내리고 큐를
    다시 돌린다(일반 취소가 풀면 제출이 그 착지 일을 가리킨 채 남아 그 저장소가 선다)."""
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["a"], sa)
    wid, _k, _p = _issue(c, w["hub"])
    work.expire(c, executor_id=w["hub"], now=FAR)
    admin_uid = int(c.execute("SELECT user_id FROM executor WHERE id=?", (w["hub"],)).fetchone()[0])
    code, _obj = executor_api.cancel_request(f"/api/work/{wid}/cancel", auth.Principal(admin_uid, "admin", "cookie"))
    assert code == 409 and work._get(c, wid)["state"] == "uncertain"
    assert team_queue.clear_uncertain(c, wid, "ada")
    assert tracker.sub_get(c, sa)["state"] == "failed"
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


# ── I-3 ─────────────────────────────────────────────────────────────────────

def _gate_result(sha=M1, tail=MARKS_TAIL, text=MANIFEST, msha="2" * 40):
    return {"verdict": "green", "sha": sha, "tail": tail, "secs": 30, "where": "local",
            "manifest": {"sha": msha, "text": text}}


def test_console_judges_with_the_declaration_the_gate_ran(c, ext):
    """리뷰 탐침 — 묶을 때 찍은 사본에 `[submit]` 이 없어도(기한 1200, 표식 `[gate]`) 실행기가 실은 선언(`[submit]`)
    으로 재서 초록이고, 사본이 그 선언으로 바뀌어 다음 기한이 그 timeout 이다."""
    w = _world(c, text=OLD_MANIFEST)
    _a_uid, ea = w["a"]
    sa = _receive(c, w["a"])
    assert team_queue._deadline(c, tracker.sub_get(c, sa)) == repos.SUBMIT_TIMEOUT_FALLBACK
    gid = _prepare_sub(c, w, sa)
    assert [r["id"] for r in work.lease(c, ea, free=0, gate_free=1)] == [gid]
    work.report(c, ea, gid, "done", _gate_result())
    s = tracker.sub_get(c, sa)
    assert s["state"] == "running" and s["gated_at"], s["detail"]
    er = c.execute("SELECT manifest_sha, manifest_ok FROM executor_repo WHERE executor_id=? AND repo_key='r1'",
                   (ea,)).fetchone()
    assert tuple(er) == ("2" * 40, 1)
    assert team_queue._deadline(c, s) == 4000                    # MANIFEST 의 [submit] timeout


def test_console_marks_from_gate_declaration_red_when_marks_missing(c, ext):
    """같은 길의 대조 — 실행기가 실은 선언의 표식이 꼬리에 없으면 빨강이다(거짓 초록 쪽으로 틀리지 않는다)."""
    w = _world(c, text=OLD_MANIFEST)
    _a_uid, ea = w["a"]
    sa = _receive(c, w["a"])
    gid = _prepare_sub(c, w, sa)
    work.lease(c, ea, free=0, gate_free=1)
    work.report(c, ea, gid, "done", _gate_result(tail="...\n개인 게이트 : 초록\n"))
    s = tracker.sub_get(c, sa)
    assert s["state"] == "failed" and "판정 : 초록" in s["detail"]


def test_broken_gate_declaration_is_infra_not_red(c, ext):
    """실행기가 실은 원문이 지금 규칙에 맞지 않으면 인프라(보류 뒤 같은 M 으로 다시) — 빨강이 아니고 사본도 그대로다."""
    w = _world(c)
    _a_uid, ea = w["a"]
    sa = _receive(c, w["a"])
    gid = _prepare_sub(c, w, sa)
    work.lease(c, ea, free=0, gate_free=1)
    work.report(c, ea, gid, "done", _gate_result(text="schema = 1\n[repo]\n"))
    s = tracker.sub_get(c, sa)
    assert s["state"] == "running" and s["detail"].startswith("보류(1/") and "지금 규칙" in s["detail"]
    assert s["work_id"] != gid and work._get(c, s["work_id"])["kind"] == "gate"
    er = c.execute("SELECT manifest_sha FROM executor_repo WHERE executor_id=? AND repo_key='r1'", (ea,)).fetchone()
    assert er[0] == "1" * 40


def test_result_without_declaration_uses_copy(c, ext):
    """앞 판 실행기(결과에 `manifest` 없음)는 지금처럼 사본으로 잰다."""
    w = _world(c)
    _a_uid, ea = w["a"]
    sa = _receive(c, w["a"])
    gid = _prepare_sub(c, w, sa)
    _report_gate(c, ea, gid, "green")
    assert tracker.sub_get(c, sa)["gated_at"]

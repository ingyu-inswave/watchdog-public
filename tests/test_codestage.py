"""끝남 뒤 단계 순수 셈(이슈 #2415 작업 1) — `codestage` 를 손으로 만든 머지 행·`RepoFacts` 로 잰다.

DB·git·파일은 열지 않는다 — 재료 모으기는 `codestage_facts` 몫이고 그 시험은 `test_codestage_facts.py` 다."""
import os
import re
from datetime import datetime

import codestage as cs

NOW = datetime(2026, 12, 5, 21, 18)          # 토요일
MON = datetime(2026, 12, 7, 10, 0)           # 월요일

LABELS = {"watchdog": "관제소", "edge": "EdgeSquare", "claude": "claude-home"}
SPECS = {"watchdog": {"deploy": {"cmd": ["bin/deploy-console"]}, "push": {"how": "direct"}},
         "edge": {"push": {"how": "batch"}},
         "claude": {"push": {"how": "direct"}}}
BASES = {"watchdog": "main", "edge": "develop", "claude": "main"}

A1 = "aaaaaa1"
C1 = "ccccccc1"
E1, E2 = "eeeeee1", "eeeeee2"


def _req(id, iid, repo, state, sha="", created="2026-12-05T20:00:00", updated="2026-12-05T21:08:00",
         branch="b", detail=None):
    if detail is None:
        detail = f"{sha} 머지 완료" if state == "merged" and sha else ""
    return {"id": id, "issue_id": iid, "repo": repo, "branch": branch, "base": BASES[repo], "state": state,
            "detail": detail, "created": created, "updated": updated}


def _gate(**over):
    g = {"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "", "next": "", "repair_next": ""}
    g.update(over)
    return g


def _rf(key, **over):
    gate = over.get("gate")
    rf = {"key": key, "label": LABELS[key], "base": BASES[key],
          "steps": cs.steps_of(SPECS[key], gate["name"] if gate else ""),
          "push_how": (SPECS[key].get("push") or {}).get("how", ""),
          "err": "", "landed": {}, "pre": frozenset(),
          "deploy": {"running": False, "pending": False, "logs": {}} if key == "watchdog" else None,
          "gate": None, "push_next": "", "progress": {}}
    rf.update(over)
    return rf


def _kwd(item):
    return item["k"], item["word"]


# ── 단계 표 도출(4절) ──

def test_steps_of_rules():
    assert cs.steps_of({"deploy": {"cmd": ["x"]}, "push": {"how": "direct"}}) == ("머지 게이트", "배포", "배포 확인")
    assert cs.steps_of({"push": {"how": "batch"}}, "배치 게이트") == ("머지 게이트", "배치 게이트", "push")
    assert cs.steps_of({}) == ("머지 게이트",)
    assert cs.steps_of(None) == ("머지 게이트",)


def test_steps_of_push_without_gate():
    assert cs.steps_of({"push": {"how": "batch"}}) == ("머지 게이트", "push")


# ── 머지 전 상태 ──

def test_judge_queue_states():
    rf = _rf("edge")
    it = cs.judge(_req(2114, 2401, "edge", "approved"), rf, NOW)
    assert _kwd(it) == ("wait", "머지 차례")
    assert it["det"] == "EdgeSquare 큐 2114 차례 기다림"
    assert it["done"] == 0
    it = cs.judge(_req(2114, 2401, "edge", "waiting"), rf, NOW)
    assert _kwd(it) == ("me", "승인 대기")
    assert it["det"].endswith("— 머지 큐에서 승인")
    it = cs.judge(_req(2114, 2401, "edge", "failed", detail="게이트 종료코드 1 — test 레인"), rf, NOW)
    assert _kwd(it) == ("fail", "머지 실패")
    assert it["fix"] == "merge"
    assert it["det"] == "EdgeSquare 큐 2114 게이트 시험 실패"
    assert cs.judge(_req(2114, 2401, "edge", "canceled"), rf, NOW) is None


def test_judge_running_on_an_unreachable_home_is_unknown():
    """집이 안 닿으면 돌던 머지가 아직 도는지 모른다 — 단계도 시작 시각도 안 말한다(이슈 #20676)."""
    rf = _rf("watchdog", lost="w1 이 25초째 닿지 않는다 · 마지막 값",
             progress={7: {"stage": "test", "idx": 2, "total": 5, "start_hm": "18:18", "remote": False}})
    it = cs.judge(_req(7, 1, "watchdog", "running"), rf, NOW)
    assert _kwd(it) == ("wait", "모름")
    assert it["det"] == "관제소 큐 7 모름 — w1 이 25초째 닿지 않는다 · 마지막 값" and "18:18" not in str(it["steps"])


def test_judge_running_uses_progress():
    rf = _rf("watchdog", progress={7: {"stage": "test", "idx": 2, "total": 5, "start_hm": "18:18", "remote": False}})
    it = cs.judge(_req(7, 1, "watchdog", "running"), rf, NOW)
    assert _kwd(it) == ("run", "머지 게이트")
    assert it["det"] == "관제소 test 2/5 · 18:18 시작"
    rf = _rf("edge", progress={7: {"stage": "", "idx": 0, "total": 0, "start_hm": "18:18", "remote": True}})
    assert cs.judge(_req(7, 1, "edge", "running"), rf, NOW)["det"] == "EdgeSquare 원격 게이트 · 18:18 시작"
    assert cs.judge(_req(7, 1, "watchdog", "running"), _rf("watchdog"), NOW)["det"] == "관제소 준비"


# ── 머지 뒤 — 배포 저장소(판단 14 차례) ──

def test_deploy_repo_stages():
    req = _req(2192, 2403, "watchdog", "merged", A1)
    it = cs.judge(req, _rf("watchdog", landed={A1: "2026-12-05T21:08:16"}), NOW)
    assert (it["k"], it["word"], it["det"]) == ("ok", "쓸 수 있음", "관제소 21:08 배포")
    assert it["done"] == 3
    assert it["at"] == "2026-12-05T21:08:16"
    assert [s[1] for s in it["steps"]] == ["머지 게이트", "배포", "배포 확인"]

    dep = {"running": True, "pending": False, "logs": {}}
    it = cs.judge(req, _rf("watchdog", pre=frozenset({A1}), deploy=dep), NOW)
    assert _kwd(it) == ("run", "배포 중")
    assert it["det"] == "관제소 21:08 머지 · 배포 도는 중"

    dep = {"running": False, "pending": True, "logs": {}}
    it = cs.judge(req, _rf("watchdog", pre=frozenset({A1}), deploy=dep), NOW)
    assert (it["k"], it["word"], it["det"]) == ("fail", "배포 확인 실패", "관제소 재시작 뒤 확인 못 지남")
    assert it["fix"] == "deploy"

    logs = {2403: [("2026-12-05T20:00:00", "[배포] watchdog — rc=0 · 앞 머지"),
                   ("2026-12-05T21:08:30", "[배포 실패] watchdog — rc=1 · 드리프트")]}
    dep = {"running": False, "pending": False, "logs": logs}
    it = cs.judge(req, _rf("watchdog", pre=frozenset({A1}), deploy=dep), NOW)
    assert (it["k"], it["word"], it["det"]) == ("fail", "배포 실패", "관제소 복사 전에 멈춤 · 상주 콘솔은 앞 코드")
    assert it["fix"] == "deploy"
    assert any("드리프트" in s[2] for s in it["steps"])

    it = cs.judge(req, _rf("watchdog", pre=frozenset({A1})), NOW)
    assert (it["k"], it["word"], it["det"]) == ("wait", "배포 전", "관제소 21:08 머지 · 이 패스 끝에 배포")


def test_rolled_back_deploy_is_its_own_stage():
    """되돌린 자리에도 미완 표식은 남는다 — 그것만 보면 멀쩡히 뜬 앞 배포를 「멈췄을 수 있다」고 말한다."""
    req = _req(2192, 2403, "watchdog", "merged", A1)
    line = "[배포 되돌림] watchdog — rc=5 · 되돌림: /infra — 직전 배포로 돌려놓았다"
    logs = {2403: [("2026-12-05T20:00:00", "[배포 실패] watchdog — rc=1 · 앞 머지"), ("2026-12-05T21:08:30", line)]}
    for left in (True, False):
        rf = _rf("watchdog", pre=frozenset({A1}), deploy={"running": False, "pending": left, "bad": left, "logs": logs})
        it = cs.judge(req, rf, NOW)
        assert (it["k"], it["word"], it["det"]) == ("fail", "되돌림", "관제소 상주 콘솔은 앞 배포다")
        assert (it["done"], it["fix"]) == (1, "back")
        assert [s[:2] for s in it["steps"]] == [("ok", "머지 게이트"), ("fail", "배포"), ("wait", "배포 확인")]
        assert line in it["steps"][1][2] and it["steps"][1][3] == "2026-12-05T21:08:30"
    rs = cs.repo_stage(rf, [req], NOW, lambda r: False)
    assert (rs["k"], rs["word"], rs["det"]) == ("fail", "되돌림 · 1건 멈춤", "상주 콘솔은 앞 배포다")
    rf["deploy"]["running"] = True                               # 다음 배포가 도는 중이다
    assert _kwd(cs.judge(req, rf, NOW)) == ("run", "배포 중")
    it = cs.judge(req, _rf("watchdog", landed={A1: ""}, deploy=dict(rf["deploy"], running=False)), NOW)
    assert (it["k"], it["word"], it["det"]) == ("ok", "쓸 수 있음", "관제소 배포")


def _after_rollback(*lines, bad=True):
    """되돌린 자리(미완 표식과 `.bad`)에서 본 머지 하나. `bad` 가 거짓이면 그 뒤의 배포가 파일을 옮긴 자리다."""
    logs = {2403: [("2026-12-05T21:08:30", ln) for ln in lines]}
    rf = _rf("watchdog", pre=frozenset({A1}), deploy={"running": False, "pending": True, "bad": bad, "logs": logs})
    return cs.judge(_req(2192, 2403, "watchdog", "merged", A1), rf, NOW)


def test_merge_after_a_rollback_is_waiting_not_failed():
    """표식은 앞 머지의 배포가 남긴 것이다 — 이 머지는 아직 배포되지 않았다."""
    it = _after_rollback()
    assert (it["k"], it["word"], it["det"]) == ("wait", "배포 전", "관제소 21:08 머지 · 이 패스 끝에 배포")


def test_deploy_that_stopped_before_copying_says_so_after_a_rollback():
    it = _after_rollback("[배포 실패] watchdog — rc=1 · 실패: 유닛이 저장소와 다르다")
    assert (it["word"], it["det"], it["fix"]) == ("배포 실패", "관제소 복사 전에 멈춤 · 상주 콘솔은 앞 코드", "deploy")


def test_failed_rollback_is_not_told_as_stopped_before_copying():
    """되돌리기가 지거나 워커가 끊은 배포도 `.bad` 를 남긴다 — 콘솔이 멈췄을 수 있다."""
    for said in ("rc=1 · 실패: 직전 배포로 되돌렸는데도 /infra 가 000 — https://x/infra", "rc=1 · 실패: 되돌리지 못했다(/x) — 직전 배포는 /x.prev 에 있다",
                 "rc=1 · 실패: 직전 배포로 되돌렸지만 재시작이 실패했다", "rc=124 · 시간 초과(600초) — bin/d", "rc=-9 · 출력 없음"):
        it = _after_rollback(f"[배포 실패] watchdog — {said}")
        assert (it["k"], it["word"], it["fix"]) == ("fail", "배포 확인 실패", "deploy"), said
        assert "멈췄을 수 있다" in it["steps"][-1][2] and said in it["steps"][-1][2]


def test_failed_rollback_lines_are_the_ones_the_script_prints():
    with open(os.path.join(os.path.dirname(cs.__file__), "bin", "deploy-console"), encoding="utf-8") as f:
        text = f.read()
    body = text[text.index("_rb_back() {"):text.index("_rb_end() {")]
    said = re.findall(r'echo "(실패: [^"]+)"', body)
    assert len(said) >= 5 and all(cs._BACK_FAILED.search(s) for s in said), said
    before = re.findall(r'echo "(실패: [^"]+)"', text[:text.index("_rb_back() {")])
    assert any("되돌릴 사본" in s for s in before) and not any(cs._BACK_FAILED.search(s) for s in before)


def test_later_deploy_that_left_the_new_console_up_ends_the_rollback():
    """다음 배포가 파일을 옮기면 `.bad` 가 없어진다. 그 콘솔이 떴고 308 확인만 졌으면 상주 콘솔은 앞 배포가 아니다."""
    it = _after_rollback("[배포 되돌림] watchdog — rc=5 · 되돌림: /infra — 직전 배포로 돌려놓았다", bad=False)
    assert (it["word"], it["det"]) == ("배포 확인 실패", "관제소 재시작 뒤 확인 못 지남")


def test_deploy_fail_line_of_other_repo_is_ignored():
    req = _req(2192, 2403, "watchdog", "merged", A1)
    logs = {2403: [("2026-12-05T21:08:30", "[배포 실패] claude — rc=1 · 남의 저장소")]}
    dep = {"running": False, "pending": False, "logs": logs}
    it = cs.judge(req, _rf("watchdog", pre=frozenset({A1}), deploy=dep), NOW)
    assert _kwd(it) == ("wait", "배포 전")


# ── 머지 뒤 — push 저장소 ──

def test_push_direct_repo():
    req = _req(9, 2386, "claude", "merged", C1, updated="2026-12-05T18:40:00")
    it = cs.judge(req, _rf("claude", landed={C1: "2026-12-05T18:44:02"}), NOW)
    assert (it["k"], it["word"], it["det"]) == ("ok", "쓸 수 있음", "claude-home 18:44 push")
    assert it["done"] == 2
    it = cs.judge(req, _rf("claude", pre=frozenset({C1})), NOW)
    assert (it["k"], it["word"], it["det"]) == ("wait", "push 대기", "claude-home 머지 직후 자동 push")


def test_push_batch_repo_without_gate_answer():
    req = _req(9, 2401, "edge", "merged", E1)
    rf = _rf("edge", pre=frozenset({E1}))
    assert rf["steps"] == ("머지 게이트", "push")
    it = cs.judge(req, rf, NOW)
    assert (it["k"], it["word"], it["det"]) == ("wait", "push 대기", "EdgeSquare")
    assert it["done"] == 1
    assert "배치 게이트" not in "".join(s[1] + s[2] for s in it["steps"])


def test_edge_gate_cover_and_wait():
    req = _req(2114, 2401, "edge", "merged", E1, updated="2026-12-04T17:45:00")
    cov = {E1: {"start": "2026-12-04T17:20:02", "finish": "2026-12-04T18:00:36", "ok": True, "failed_lanes": []}}
    it = cs.judge(req, _rf("edge", pre=frozenset({E1}), gate=_gate(cover=cov), push_next="2026-12-07T07:00:00"), NOW)
    assert (it["k"], it["word"], it["det"]) == ("wait", "push 대기", "EdgeSquare 월 07:00 push 예정")
    assert it["done"] == 2

    cov = {E1: {"start": "2026-12-04T17:20:02", "finish": "2026-12-04T18:00:36", "ok": False,
                "failed_lanes": ["it-vendor"]}}
    rf = _rf("edge", pre=frozenset({E1}), gate=_gate(cover=cov, repair_next="2026-12-07T08:20:00"))
    it = cs.judge(req, rf, NOW)
    assert (it["k"], it["word"], it["det"]) == ("fail", "배치 게이트 실패", "EdgeSquare it-vendor 시험 · 월 08:20 자동 수리")
    assert it["fix"] == "gate"
    assert it["fix_at"] == "2026-12-07T08:20:00"

    cov = {E1: {"start": "2026-12-04T17:20:02", "finish": "2026-12-04T18:00:36", "ok": False, "failed_lanes": []}}
    it = cs.judge(req, _rf("edge", pre=frozenset({E1}), gate=_gate(cover=cov)), NOW)
    assert "레인 모름" in it["det"]

    req2 = _req(2185, 2407, "edge", "merged", E1, updated="2026-12-05T17:00:00")
    rf = _rf("edge", pre=frozenset({E1}), gate=_gate(running_since="2026-12-05T17:20:00"),
             push_next="2026-12-05T18:00:00")
    it = cs.judge(req2, rf, NOW)
    assert (it["k"], it["word"]) == ("run", "배치 게이트 도는 중")
    assert it["det"].startswith("EdgeSquare 17:20 시작 · ")

    req3 = _req(2185, 2407, "edge", "merged", E1, updated="2026-12-05T18:30:00")
    rf = _rf("edge", pre=frozenset({E1}), gate=_gate(next="2026-12-07T06:20:00", last_start="2026-12-05T17:20:00"),
             push_next="2026-12-07T07:00:00")
    it = cs.judge(req3, rf, NOW)
    assert (it["k"], it["word"], it["det"]) == ("wait", "배치 게이트 대기",
                                               "EdgeSquare 월 07:00 push 예정(시험 06:20) · 주말 쉼")
    # 도는 회차가 이 머지보다 먼저 시작했으면 그 회차에 안 든다 — 대기
    rf = _rf("edge", pre=frozenset({E1}), gate=_gate(running_since="2026-12-05T17:20:00", next="2026-12-07T06:20:00"),
             push_next="2026-12-07T07:00:00")
    assert cs.judge(req3, rf, NOW)["word"] == "배치 게이트 대기"


def test_gate_cover_ok_none_is_unknown_not_running():
    """리뷰 반영 2 — 플러그인의 `ok=None` 은 「판정 못 함」(필수 레인을 못 읽었다)이다. summary.json 은 레인이 다 끝난 뒤에야
    적히니 든 회차는 늘 끝난 회차다 — 「도는 중」은 `running_since`(R7)만 말한다."""
    req = _req(2185, 2407, "edge", "merged", E1, updated="2026-12-05T17:00:00")
    cov = {E1: {"start": "2026-12-05T17:20:00", "finish": "2026-12-05T18:00:00", "ok": None, "failed_lanes": []}}
    it = cs.judge(req, _rf("edge", pre=frozenset({E1}), gate=_gate(cover=cov), push_next="2026-12-07T07:00:00"), NOW)
    assert _kwd(it) == ("none", "단계 모름")
    assert it["det"] == "EdgeSquare 배치 게이트 판정을 못 읽었다"
    # 반대 방향 — 든 회차가 없고 도는 회차가 머지 뒤 시작했으면 여전히 도는 중
    rf = _rf("edge", pre=frozenset({E1}), gate=_gate(running_since="2026-12-05T17:20:00"))
    assert cs.judge(req, rf, NOW)["k"] == "run"


def test_wait_tail_without_next_time():
    req = _req(2185, 2407, "edge", "merged", E1, updated="2026-12-05T18:30:00")
    it = cs.judge(req, _rf("edge", pre=frozenset({E1}), gate=_gate()), NOW)
    assert (it["word"], it["det"]) == ("배치 게이트 대기", "EdgeSquare")
    cov = {E1: {"start": "2026-12-05T18:40:00", "finish": "2026-12-05T19:00:00", "ok": True, "failed_lanes": []}}
    it = cs.judge(req, _rf("edge", pre=frozenset({E1}), gate=_gate(cover=cov)), NOW)
    assert (it["word"], it["det"]) == ("push 대기", "EdgeSquare")
    for s in it["steps"]:
        assert "None" not in s[2] and "예정" not in s[2]


def test_merged_without_sha_is_unknown():
    req = _req(2192, 2403, "watchdog", "merged", detail="타임아웃 — 머지 뒤 확인")
    assert _kwd(cs.judge(req, _rf("watchdog", landed={A1: "x"}), NOW)) == ("none", "단계 모름")
    req = _req(2192, 2403, "watchdog", "merged", A1)
    assert _kwd(cs.judge(req, _rf("watchdog"), NOW)) == ("none", "단계 모름")
    it = cs.judge(req, _rf("watchdog", landed={A1: "2026-12-05T21:08:16"},
                           err="배포 표를 못 쟀다 — 다음 갱신에 다시 잰다"), NOW)
    assert _kwd(it) == ("none", "단계 모름")
    assert it["det"] == "관제소 배포 표를 못 쟀다 — 다음 갱신에 다시 잰다"


def test_merge_only_repo_is_usable_on_merge():
    rf = _rf("claude", steps=cs.steps_of({}), push_how="")
    it = cs.judge(_req(3, 1, "claude", "merged", C1), rf, NOW)
    assert (it["k"], it["word"], it["det"]) == ("ok", "쓸 수 있음", "claude-home 21:08 머지")


# ── 이슈 접기(R14·R12·R16·R23·판단 11) ──

def test_issue_items_latest_per_repo_r14():
    facts = {"watchdog": _rf("watchdog", pre=frozenset({A1}))}
    reqs = [_req(2191, 1, "watchdog", "failed"), _req(2192, 1, "watchdog", "running")]
    items = cs.issue_items(reqs, facts, NOW)
    assert len(items) == 1 and items[0]["rid"] == 2192 and items[0]["k"] == "run"

    reqs = [_req(2190, 1, "watchdog", "merged", A1), _req(2192, 1, "watchdog", "running")]
    items = cs.issue_items(reqs, facts, NOW)
    assert [i["rid"] for i in items] == [2192]

    logs = {1: [("2026-12-05T21:09:00", "[배포 실패] watchdog — rc=1 · 드리프트")]}
    facts_f = {"watchdog": _rf("watchdog", pre=frozenset({A1}),
                               deploy={"running": False, "pending": False, "logs": logs})}
    items = cs.issue_items(reqs, facts_f, NOW)
    assert [(i["rid"], i["k"]) for i in items] == [(2190, "fail")]

    reqs = [_req(2190, 1, "watchdog", "merged", A1), _req(2193, 1, "watchdog", "canceled")]
    assert [i["rid"] for i in cs.issue_items(reqs, facts, NOW)] == [2190]

    # 25건이면 id 큰 20건만 — 가장 이른 5건(배포 실패한 머지)은 안 본다
    old = [_req(100 + i, 1, "watchdog", "merged", A1) for i in range(5)]
    new = [_req(200 + i, 1, "watchdog", "approved") for i in range(20)]
    items = cs.issue_items(old + new, facts_f, NOW)
    assert [(i["rid"], i["k"]) for i in items] == [(219, "wait")]


def test_issue_items_follow_registration_order():
    facts = {"edge": _rf("edge"), "claude": _rf("claude"), "watchdog": _rf("watchdog")}
    reqs = [_req(1, 1, "watchdog", "approved"), _req(2, 1, "claude", "approved"), _req(3, 1, "edge", "approved")]
    assert [i["repo"] for i in cs.issue_items(reqs, facts, NOW)] == ["edge", "claude", "watchdog"]


def test_issue_stage_no_request_r12_r16_r23():
    st = cs.issue_stage({"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:00:00"}, [], {}, NOW)
    assert (st["k"], st["word"], st["none"]) == ("ok", "코드 변경 없음", True)
    assert st["det"] == "" and st["worst"] is None
    st = cs.issue_stage({"state": "done", "end_kind": "인계", "done_at": "x"}, [], {}, NOW, handoff="#2403")
    assert (st["k"], st["word"], st["det"]) == ("none", "#2403 으로 넘김", "코드는 그 이슈에서 착지")
    st = cs.issue_stage({"state": "done", "end_kind": "인계", "done_at": "x"}, [], {}, NOW)
    assert st["word"] == "다른 이슈로 넘김"
    meta = {"state": "open", "end_kind": "", "done_at": None}
    st = cs.issue_stage(meta, [], {}, NOW, flow={"bucket": "me", "layer": "", "live": False})
    assert (st["k"], st["word"], st["det"]) == ("me", "머지 요청 전", "닫거나 다음 회차를 정할 차례")
    st = cs.issue_stage(meta, [], {}, NOW, flow={"bucket": "done", "layer": "round", "live": False})
    assert (st["k"], st["word"]) == ("me", "머지 요청 전")
    st = cs.issue_stage(meta, [], {}, NOW, flow={"bucket": "me", "layer": "", "live": True})
    assert (st["k"], st["word"], st["det"]) == ("run", "도는 중", "세션 진행 중")
    st = cs.issue_stage(meta, [], {}, NOW)
    assert (st["k"], st["word"]) == ("me", "머지 요청 전")


def test_issue_stage_multi_repo_det():
    meta = {"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:50:00"}
    facts = {"claude": _rf("claude", landed={C1: "2026-12-05T18:44:02"},
                           progress={11: {"stage": "pytest", "idx": 1, "total": 3, "start_hm": "18:42",
                                          "remote": False}}),
             "watchdog": _rf("watchdog", landed={A1: "2026-12-05T18:41:00"})}
    reqs = [_req(10, 2386, "watchdog", "merged", A1), _req(11, 2386, "claude", "running")]
    st = cs.issue_stage(meta, reqs, facts, NOW)
    assert st["k"] == "run"
    assert st["det"].startswith("claude-home pytest 1/3 · 18:42 시작")
    assert st["det"].endswith(" · 관제소 쓸 수 있음")
    assert st["worst"]["repo"] == "claude"

    reqs = [_req(10, 2386, "watchdog", "merged", A1), _req(11, 2386, "claude", "merged", C1)]
    st = cs.issue_stage(meta, reqs, facts, NOW)
    assert (st["k"], st["word"]) == ("ok", "쓸 수 있음")
    assert st["det"] == "claude-home 18:44 push · 관제소 18:41 배포"     # 등록 차례(facts 차례)


def test_issue_stage_multi_repo_det_registration_order():
    meta = {"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:50:00"}
    facts = {"watchdog": _rf("watchdog", landed={A1: "2026-12-05T18:41:00"}),
             "claude": _rf("claude", landed={C1: "2026-12-05T18:44:02"})}
    reqs = [_req(10, 2386, "watchdog", "merged", A1), _req(11, 2386, "claude", "merged", C1)]
    assert cs.issue_stage(meta, reqs, facts, NOW)["det"] == "관제소 18:41 배포 · claude-home 18:44 push"


# ── 저장소 행 접기(R15) ──

def _never(_r):
    return False


def test_repo_stage_title_order_r15():
    rf = _rf("edge")
    fail = _req(2100, 2390, "edge", "failed", detail="게이트 종료코드 1", branch="x")
    rs = cs.repo_stage(rf, [fail], NOW, _never)
    assert (rs["k"], rs["word"]) == ("fail", "머지 실패 1")
    assert rs["det"].startswith("#2390 큐 2100")
    later = _req(2101, 2390, "edge", "approved", branch="x")
    rs = cs.repo_stage(rf, [later, fail], NOW, _never)
    assert (rs["k"], rs["det"]) == ("ok", "머지 기록 없음 · 머지 차례 1")
    assert rs["fails"] == []
    rs = cs.repo_stage(rf, [fail], NOW, lambda r: r["id"] == 2100)
    assert rs["fails"] == []

    rs = cs.repo_stage(rf, [_req(2102, 2391, "edge", "waiting")], NOW, _never)
    assert (rs["k"], rs["word"]) == ("me", "승인 대기 1")

    # 머지 뒤 실패(배포 실패) 하나 + 끝 단계 전 둘 = 3건 멈춤
    logs = {1: [("2026-12-05T21:09:00", "[배포 실패] watchdog — rc=1 · 드리프트")]}
    shas = ("aaaaaa1", "aaaaaa2", "aaaaaa3")
    rfw = _rf("watchdog", pre=frozenset(shas), deploy={"running": False, "pending": False, "logs": logs})
    reqs = [_req(30 + i, 1 + i, "watchdog", "merged", s) for i, s in enumerate(shas)]
    rs = cs.repo_stage(rfw, reqs, NOW, _never)
    assert (rs["k"], rs["word"]) == ("fail", "배포 실패 · 3건 멈춤")
    assert len(rs["notyet"]) == 3

    # 끝 단계 전 둘(7일 안) — 가장 덜 간 Item 의 낱말, 8일 전 머지는 안 셈
    rfe = _rf("edge", pre=frozenset({E1, E2, "eeeeee3"}), gate=_gate(next="2026-12-07T06:20:00"),
              push_next="2026-12-07T07:00:00")
    reqs = [_req(2114, 2401, "edge", "merged", E1, updated="2026-12-04T17:45:00"),
            _req(2115, 2402, "edge", "merged", E2, updated="2026-12-05T18:30:00"),
            _req(2000, 2300, "edge", "merged", "eeeeee3", updated="2026-11-27T10:00:00")]
    rs = cs.repo_stage(rfe, reqs, NOW, _never)
    assert (rs["k"], rs["word"]) == ("wait", "배치 게이트 대기 2건")
    assert rs["det"].startswith("월 07:00 push 예정")

    # 아무것도 없음 — 마지막 ok
    rfw = _rf("watchdog", landed={A1: "2026-12-05T21:08:16", "aaaaaa0": "2026-12-05T20:00:00"})
    reqs = [_req(2192, 2403, "watchdog", "merged", A1), _req(2180, 2390, "watchdog", "merged", "aaaaaa0")]
    rs = cs.repo_stage(rfw, reqs, NOW, _never)
    assert (rs["k"], rs["word"], rs["det"]) == ("ok", "쓸 수 있음", "21:08 배포 · 큐 2192(#2403)까지")
    assert rs["top"]["rid"] == 2192

    rs = cs.repo_stage(_rf("claude"), [], NOW, _never)
    assert (rs["k"], rs["det"]) == ("ok", "머지 기록 없음")
    assert rs["steps"] == ("머지 게이트", "push")

    rfw = _rf("watchdog", landed={A1: "2026-12-05T21:08:16"})
    reqs = [_req(2193, 2404, "watchdog", "running"), _req(2192, 2403, "watchdog", "merged", A1)]
    rs = cs.repo_stage(rfw, reqs, NOW, _never)
    assert rs["det"].endswith(" · 머지 게이트 1")
    assert [i["rid"] for i in rs["run"]] == [2193]


def test_repo_stage_unmeasured_repo_is_unknown():
    rfw = _rf("watchdog", err="배포 표를 못 쟀다 — 다음 갱신에 다시 잰다")
    rs = cs.repo_stage(rfw, [_req(2192, 2403, "watchdog", "merged", A1)], NOW, _never)
    assert rs["k"] == "none"
    assert "쓸 수 있음" not in rs["word"]
    assert "배포 표를 못 쟀다" in rs["det"]


# ── 절 머리 수(판단 10) ──

def test_tally_r10():
    def st(k, fix="", fix_at=""):
        return {"k": k, "worst": {"fix": fix, "fix_at": fix_at} if k != "me" else None}
    stages = [st("fail", "gate", "2026-12-07T08:20:00"), st("fail", "merge"), st("me"), st("run"), st("wait"),
              st("none"), st("ok")]
    assert cs.tally(stages) == (5, 2)
    assert cs.tally([]) == (0, 0)
    # 리뷰 반영 4 — 자동 수리 시각이 없는 배치 게이트 실패는 손댈 것에 든다(판단 10: 빼는 것은 수리가 잡힌 실패뿐)
    assert cs.tally([st("fail", "gate")]) == (1, 1)


# ── 시각 글(판단 28·29) ──

def test_time_words():
    assert cs.when("2026-12-05T21:08:16", NOW) == "21:08"
    assert cs.when("2026-12-04T08:20:00", NOW) == "금 08:20"
    assert cs.when_long("2026-12-07T07:00:00", NOW) == "12-07(월) 07:00"
    assert cs.when_long("2026-12-05T07:00:00", NOW) == "07:00"
    assert cs.weekend_note(NOW, "2026-12-07T06:20:00") == " · 주말 쉼"
    assert cs.weekend_note(NOW, "2026-12-05T23:00:00") == ""
    assert cs.weekend_note(MON, "2026-12-08T06:20:00") == ""
    assert cs.weekend_note(NOW, "") == ""
    assert cs.hm("2026-12-05T21:08:16") == "21:08"
    assert cs.hm("") == "" and cs.when("", NOW) == "" and cs.when("bad", NOW) == ""


# ── 배치 게이트가 시험 줄에서 기다림(이슈 #20631·#2669) ─────────────────────────────────

def test_running_gate_says_what_it_waits_for():
    before = _req(2185, 2407, "edge", "merged", E1, updated="2026-12-05T17:00:00")
    after = dict(before, updated="2026-12-05T18:30:00")

    def judge(req, waiting):
        return cs.judge(req, _rf("edge", pre=frozenset({E1}), push_next="2026-12-07T07:00:00", gate=_gate(
            running_since="2026-12-05T17:20:00", next="2026-12-07T06:20:00", waiting=waiting)), NOW)
    it = judge(before, "시험 줄 1번째 · 3분째")
    assert (it["k"], it["word"], it["det"]) == ("run", "배치 게이트 도는 중", "EdgeSquare 배치 게이트가 시험 줄 1번째 · 3분째")
    assert any("시험 줄 1번째 · 3분째" in s[2] for s in it["steps"] if s[1] == "배치 게이트")
    assert judge(before, "")["det"] == "EdgeSquare 17:20 시작 · 월 07:00 push 예정"
    assert judge(after, "시험 줄 1번째 · 3분째") == judge(after, "")

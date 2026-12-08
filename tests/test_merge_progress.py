"""머지 진행 모델(이슈 #1328) — 고정 시각으로 띠·「지금」 줄·로그 보기 자료를 잰다.

그물의 축: ① 게이트 보통 = 머지된 게이트만의 최근 20건 가운데 값, 5건 미만은 씨앗(로그 추정), 건너뜀·시한·폴백 제외
② 단계별 보통은 번호 단계 모두 5건 이상일 때만 ③ 보이는 창(머지됨 30분, 실패는 새 요청까지, 취소는 없음)
④ 도는 띠의 경과·n/N·이 단계·예상 끝(분 반올림)·늦음·시한 ⑤ 기다리는 띠의 앞 건·시작 예상·앞 건 늦음
⑥ 시작 전 단계 목록(지난 머지 → 기본값 → 셋) ⑦ 단계 자료 없음 ⑧ 로그 조각(ANSI 지움·위치·되감기) ⑨ 낱말이 흐름 화면과 같다.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import flow  # noqa: E402
import gate_stages as gs  # noqa: E402
import gatelog  # noqa: E402
import merge_progress as mp  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402

T0 = dt.datetime(2026, 10, 27, 19, 0, 0)
CLAUDE = ("준비", "짧은점검", "pytest", "plugin-edgesquare", "plugin-personal", "plugin-hooks", "diff-report", "올리기")


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _req(conn, iid, repo="claude", state="merged", created=None, updated=None, detail="", branch=None):
    branch = branch or f"i{iid}-b{conn.execute('SELECT COUNT(*) FROM merge_request').fetchone()[0]}"
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    assert rid, branch
    created = created or T0
    conn.execute("UPDATE merge_request SET state=?, detail=?, created=?, updated=? WHERE id=?",
                 (state, detail, iso(created), iso(updated or created), rid))
    conn.commit()
    return rid


def _done_run(conn, rid, picked, total, stages=None, **extra):
    """머지된 한 번 — 집음 picked, 끝 picked+total. stages 는 [(이름, 걸린 초)] 이고 차례로 붙는다."""
    tracker.merge_progress_reset(conn, rid, iso(picked))
    fields = dict(gate_start_at=iso(picked + dt.timedelta(seconds=5)),
                  gate_end_at=iso(picked + dt.timedelta(seconds=total - 3)),
                  finished_at=iso(picked + dt.timedelta(seconds=total)), gate_ok=1, gate_profile="claude",
                  gate_where="local")
    fields.update(extra)
    tracker.merge_progress_set(conn, rid, **fields)
    t = picked
    for seq, (name, took) in enumerate(stages or ()):
        tracker.merge_stage_put(conn, rid, name, seq=seq if name != "올리기" else 1000,
                                lane=int(name == "laptop-run"), started_at=iso(t),
                                ended_at=iso(t + dt.timedelta(seconds=took)), result="done")
        if name != "laptop-run":
            t += dt.timedelta(seconds=took)


def _claude_stages(scale=1):
    return [("준비", 5), ("pytest", 90 * scale), ("plugin-edgesquare", 7), ("plugin-personal", 14),
            ("hooks", 3), ("diff-report", 30), ("laptop-run", 140), ("올리기", 3)]


def _history(conn, n, iid=900, totals=None, **extra):
    ids = []
    for i in range(n):
        picked = T0 - dt.timedelta(hours=5) + dt.timedelta(minutes=10 * i)
        total = (totals or [150 + i for _ in range(n)])[i]
        rid = _req(conn, iid + i, created=picked, updated=picked + dt.timedelta(seconds=total))
        _done_run(conn, rid, picked, total, _claude_stages(), **extra)
        ids.append(rid)
    return ids


def test_words_are_the_flow_words():
    assert mp.WORD["waiting"] == flow._ARC_WORD[("등록", "w")]
    assert mp.WORD["approved"] == flow._ARC_WORD[("등록", "r")]
    assert mp.GATE_BUDGET_SEC == merge_worker.GATE_TIMEOUT_SEC == 1200


def test_normal_is_median_of_merged_gates_or_seed(conn):
    n = mp.repo_normal(conn, "claude")
    assert (n["sec"], n["seed"], n["n"], n["equal_width"]) == (346.2, True, 0, True)
    assert mp.repo_normal(conn, "watchdog")["sec"] == 148.8
    assert mp.repo_normal(conn, "edge")["sec"] == 565.5
    assert mp.repo_normal(conn, "other")["sec"] is None
    _history(conn, 4)
    assert mp.repo_normal(conn, "claude")["seed"] is True, "4건은 씨앗을 버리지 않는다"
    _history(conn, 1, iid=950, totals=[300])
    n = mp.repo_normal(conn, "claude")
    assert (n["seed"], n["n"]) == (False, 5)
    assert n["sec"] == 152.0, "가운데 값(150·151·152·153·300)"
    assert n["stages"]["pytest"] == 90.0 and n["stages"]["laptop-run"] == 140.0 and not n["equal_width"]


def test_normal_excludes_skipped_timeout_fallback_and_red(conn):
    _history(conn, 4)
    for i, extra in enumerate(({"gate_skipped": 1}, {"gate_timeout": 1}, {"gate_note": "fallback"},
                               {"gate_ok": 0})):
        _history(conn, 1, iid=960 + i, totals=[999], **extra)
    red = _req(conn, 970, state="failed")
    _done_run(conn, red, T0, 999, _claude_stages())
    n = mp.repo_normal(conn, "claude")
    assert n["seed"] is True and n["n"] == 4


def test_normal_window_is_last_20(conn):
    _history(conn, 5, iid=800, totals=[1000] * 5)
    _history(conn, 20, iid=820, totals=[100] * 20)
    assert mp.repo_normal(conn, "claude")["sec"] == 100.0


def test_stage_normals_need_five_for_every_numbered_stage(conn):
    ids = _history(conn, 5)
    conn.execute("DELETE FROM merge_stage WHERE mr_id=? AND name='hooks'", (ids[0],))
    conn.commit()
    n = mp.repo_normal(conn, "claude")
    assert n["stages"] is None and n["equal_width"] is True


def test_repo_normal_lists_the_recent_runs(conn, monkeypatch):
    """`recent` — 보통을 셈한 최근 20번의 집음→끝 목록(오래된 것 먼저, #2413 판 3). 이미 든 값이라 질의를 더하지 않는다."""
    ids = _history(conn, 7, totals=[100 + 10 * i for i in range(7)])
    _history(conn, 1, iid=990, totals=[999], gate_skipped=1)
    n = mp.repo_normal(conn, "claude")
    assert len(n["recent"]) == 7
    assert [x["sec"] for x in n["recent"]] == [100.0, 110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
    first = n["recent"][0]
    assert first["id"] == min(ids)
    picked = T0 - dt.timedelta(hours=5)
    assert first["start"] == iso(picked) and first["end"] == iso(picked + dt.timedelta(seconds=100))
    calls = {"prog": 0, "stg": 0}
    real_p, real_s = tracker.merge_progress_map, tracker.merge_stages_map

    def cp(c, ids_):
        calls["prog"] += 1
        return real_p(c, ids_)

    def cs(c, ids_):
        calls["stg"] += 1
        return real_s(c, ids_)
    plan = mp.stage_plan(conn, "claude")
    monkeypatch.setattr(tracker, "merge_progress_map", cp)
    monkeypatch.setattr(tracker, "merge_stages_map", cs)
    mp.repo_normal(conn, "claude", plan)
    assert calls == {"prog": 1, "stg": 1}, calls


def test_repo_normal_recent_is_the_last_20(conn):
    _history(conn, 25, iid=700)
    n = mp.repo_normal(conn, "claude")
    assert len(n["recent"]) == 20
    assert [x["sec"] for x in n["recent"]] == [float(150 + i) for i in range(5, 25)]


def test_stage_plan_default_follows_the_repo_gate_command(conn, monkeypatch):
    """기본 단계 목록은 저장소 키가 아니라 그 저장소의 게이트 명령 갈래(`gate_stages.profile_of`)로 고른다 — claude-home
    은 1단계부터 `scripts/claude-home-test` 를 부르므로 그 갈래(claude-home)의 목록이 맞다. 키로 고르면 옛 claude-test
    목록을 그린다(이슈 #2294 판 A 작업 4)."""
    import config
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate", ["scripts/claude-home-test"])
    plan = mp.stage_plan(conn, "claude")
    assert plan["names"] == gs.DEFAULT_STAGES["claude-home"] and plan["lanes"] == gs.DEFAULT_LANES["claude-home"]
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate", ["bin/claude-test"])
    assert mp.stage_plan(conn, "claude")["names"] == gs.DEFAULT_STAGES["claude"]


def test_stage_plan_last_merged_then_default_then_generic(conn):
    assert mp.stage_plan(conn, "claude")["names"] == CLAUDE
    assert mp.stage_plan(conn, "claude")["lanes"] == ("pubgate",)
    assert mp.stage_plan(conn, "edge")["names"] == ("준비", "빌드", "warInitBuild", "test", "jsTest", "올리기")
    assert mp.stage_plan(conn, "other")["names"] == ("준비", "게이트", "올리기")
    rid = _req(conn, 10)
    _done_run(conn, rid, T0, 100, [("준비", 1), ("pytest", 50), ("plugin-a-b", 5), ("올리기", 1)])
    plan = mp.stage_plan(conn, "claude")
    assert plan["names"] == ("준비", "pytest", "plugin-a-b", "올리기") and plan["source"] == "last_merged"


def _running(conn, iid, picked, done=(), cur=None, gate_start=None, repo="claude", **pfields):
    rid = _req(conn, iid, repo=repo, state="running", created=picked - dt.timedelta(minutes=1), updated=picked)
    tracker.merge_progress_reset(conn, rid, iso(picked))
    gs_ = gate_start or picked + dt.timedelta(seconds=5)
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(gs_), gate_where="local", gate_profile=repo, **pfields)
    tracker.merge_stage_put(conn, rid, "준비", seq=0, started_at=iso(picked), ended_at=iso(gs_), result="done")
    t = gs_
    for seq, (name, took) in enumerate(done, 1):
        tracker.merge_stage_put(conn, rid, name, seq=seq, started_at=iso(t),
                                ended_at=iso(t + dt.timedelta(seconds=took)), result="done")
        t += dt.timedelta(seconds=took)
    if cur:
        tracker.merge_stage_put(conn, rid, cur, seq=len(done) + 1, started_at=iso(t), result="run")
    tracker.merge_stage_put(conn, rid, "laptop-run", seq=50, lane=1, started_at=iso(gs_), result="run")
    return rid, t


def test_running_band(conn):
    _history(conn, 5)                                   # 보통 152초, 단계 보통 있음
    picked = T0
    rid, cur_start = _running(conn, 1318, picked, done=[("pytest", 85)], cur="plugin-edgesquare")
    now = picked + dt.timedelta(seconds=100)
    b = mp.band(conn, rid, now)
    assert (b["state"], b["word"], b["kind"]) == ("running", "게이트 도는 중", "run")
    assert b["elapsed_sec"] == 100 and b["start_hm"] == "19:00" and not b["start_estimated"]
    assert (b["idx"], b["total"]) == (3, 7)
    assert b["current"] == {"name": "plugin-edgesquare", "n": 3, "elapsed_sec": 10,
                            "started_epoch": b["current"]["started_epoch"], "normal_sec": 7.0}
    assert [s["state"] for s in b["stages"]] == ["done", "done", "run", "todo", "todo", "todo", "todo"]
    assert b["lanes"][0]["name"] == "laptop-run" and b["lanes"][0]["state"] == "run"
    assert b["expect_end_at"] == "2026-10-27T19:02:32" and b["expect_end_hm"] == "19:03", "분 반올림"
    assert b["late_sec"] is None
    assert b["deadline_at"] == "2026-10-27T19:20:05" and b["deadline_hm"] == "19:20"
    late = mp.band(conn, rid, picked + dt.timedelta(seconds=200))
    assert late["late_sec"] == 48, "보통보다 n 늦음"
    assert b["normal"]["seed"] is False and b["stage_source"] == "events"


def test_running_without_progress_uses_updated_and_three_boxes(conn):
    rid = _req(conn, 5, state="running", created=T0, updated=T0 + dt.timedelta(seconds=30))
    b = mp.band(conn, rid, T0 + dt.timedelta(seconds=90))
    assert b["start_estimated"] and b["elapsed_sec"] == 60 and b["start_at"] == "2026-10-27T19:00:30"
    assert b["no_stage_data"] and [s["name"] for s in b["stages"]] == ["준비", "게이트", "올리기"]
    assert [s["state"] for s in b["stages"]] == ["done", "run", "todo"]
    assert b["normal"]["seed"] and b["expect_end_hm"] == "19:06"       # 19:00:30 + claude 씨앗 346.2초


def test_remote_running_is_batch_with_three_boxes(conn):
    rid = _req(conn, 6, state="running", created=T0, updated=T0)
    tracker.merge_progress_reset(conn, rid, iso(T0))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(T0 + dt.timedelta(seconds=4)), gate_where="remote")
    tracker.merge_stage_put(conn, rid, "준비", seq=0, started_at=iso(T0), ended_at=iso(T0), result="done")
    b = mp.band(conn, rid, T0 + dt.timedelta(seconds=20))
    assert b["remote_batch"] and b["no_stage_data"]
    assert [s["state"] for s in b["stages"]] == ["done", "run", "todo"]


def test_waiting_estimates_from_ahead(conn):
    _history(conn, 5)                                   # claude 보통 152초
    picked = T0
    run_rid, _ = _running(conn, 1314, picked, done=[("pytest", 60)], cur="plugin-edgesquare")
    a1 = _req(conn, 1315, state="approved", created=T0, updated=T0)
    a2 = _req(conn, 1316, state="approved", created=T0, updated=T0)
    w = _req(conn, 1317, state="waiting", created=T0, updated=T0)
    now = picked + dt.timedelta(seconds=100)
    b1 = mp.band(conn, a1, now)
    assert (b1["word"], b1["kind"], b1["ahead_n"]) == ("자동 차례", "queue", 1)
    assert b1["ahead"] == {"rid": run_rid, "issue": 1314, "repo": "claude", "state": "running",
                           "stage": "plugin-edgesquare", "late": False}
    assert b1["expect_start_at"] == "2026-10-27T19:02:32" and b1["expect_start_hm"] == "19:03"
    assert b1["expect_end_at"] == "2026-10-27T19:05:04"
    assert [s["state"] for s in b1["stages"]] == ["todo"] * 7, "시작 전 — 지난 머지의 단계 목록"
    b2 = mp.band(conn, a2, now)
    assert b2["ahead_n"] == 2 and b2["expect_start_at"] == "2026-10-27T19:05:04"
    bw = mp.band(conn, w, now)
    assert bw["word"] == "승인 대기" and bw["ahead_n"] == 3
    # 앞 건이 보통보다 늦으면 시작 시각 모름
    late = mp.band(conn, a1, picked + dt.timedelta(seconds=400))
    assert late["start_unknown"] and late["expect_start_at"] is None and late["ahead"]["late"]


def test_waiting_with_nothing_ahead_starts_now(conn):
    a = _req(conn, 1, repo="edge", state="approved", created=T0, updated=T0)
    b = mp.band(conn, a, T0 + dt.timedelta(seconds=10))
    assert b["ahead_n"] == 0 and b["ahead"] is None and b["expect_start_at"] == "2026-10-27T19:00:10"
    assert [s["name"] for s in b["stages"]] == ["준비", "빌드", "warInitBuild", "test", "jsTest", "올리기"]


def test_merged_band_and_visibility(conn):
    rid = _req(conn, 1318, created=T0 - dt.timedelta(minutes=14), updated=T0 + dt.timedelta(seconds=160))
    _done_run(conn, rid, T0, 160, _claude_stages())
    end = T0 + dt.timedelta(seconds=160)
    b = mp.band(conn, rid, end)
    assert (b["word"], b["finished_hm"], b["gate_sec"], b["run_sec"]) == ("머지됨", "19:02", 152, 160)
    assert b["total_sec"] == 14 * 60 + 160 and not b["skipped"] and b["idx"] == b["total"] == 7
    assert all(s["state"] == "done" for s in b["stages"])
    assert [x["rid"] for x in mp.issue_bands(conn, 1318, end + dt.timedelta(minutes=29))] == [rid]
    assert mp.issue_bands(conn, 1318, end + dt.timedelta(minutes=31)) == [], "머지됨은 30분 뒤 사라진다"


def test_failed_stays_until_newer_request_and_cancel_hides(conn):
    f = _req(conn, 1318, state="failed", created=T0, updated=T0, detail="게이트 종료코드 1")
    much_later = T0 + dt.timedelta(days=3)
    assert [x["rid"] for x in mp.issue_bands(conn, 1318, much_later)] == [f]
    new = _req(conn, 1318, state="approved", created=T0 + dt.timedelta(minutes=5),
               updated=T0 + dt.timedelta(minutes=5), branch="i1318-again")
    assert [x["rid"] for x in mp.issue_bands(conn, 1318, much_later)] == [new]
    conn.execute("UPDATE merge_request SET state='canceled' WHERE id=?", (new,))
    conn.commit()
    assert mp.issue_bands(conn, 1318, much_later) == []


def test_two_repos_stack_with_repo_name(conn):
    e = _req(conn, 1300, repo="edge", created=T0, updated=T0)
    c = _req(conn, 1300, repo="claude", created=T0, updated=T0)
    bands = mp.issue_bands(conn, 1300, T0 + dt.timedelta(minutes=1))
    assert [b["rid"] for b in bands] == [c, e] and all(b["show_repo"] for b in bands)
    assert all(b["next"] == [] for b in bands)


def test_failure_kinds_and_prep_failure(conn):
    conflict = _req(conn, 1, state="failed", detail="충돌: main 와 머지 실패 — abort 했다: CONFLICT (content)")
    tracker.merge_progress_reset(conn, conflict, iso(T0))
    tracker.merge_stage_put(conn, conflict, "준비", seq=0, started_at=iso(T0), ended_at=iso(T0), result="fail")
    b = mp.band(conn, conflict, T0)
    assert b["fail"]["stage"] == "준비" and b["fail"]["kind"] == "빨강"
    assert b["fail"]["line"].startswith("충돌: main 와 머지 실패")
    hold = _req(conn, 2, state="failed", detail=f"{merge_worker._HOLDS_PREFIX} — 원격 끊김")
    assert mp.band(conn, hold, T0)["fail"]["kind"] == "보류"
    old = _req(conn, 3, state="failed", detail="게이트 종료코드 1")
    b = mp.band(conn, old, T0)
    assert b["fail"]["stage"] is None and b["no_stage_data"], "기록 없는 옛 실패 — 단계 모름"
    assert [s["state"] for s in b["stages"]] == ["close"] * 3


def test_now_bands_order_and_more(conn):
    _history(conn, 5)
    iid_run, iid_ap, iid_ok = (tracker.create(conn, f"이슈 {k}", size="M") for k in range(3))
    run_rid, _ = _running(conn, iid_run, T0, done=[("pytest", 10)], cur="hooks")
    ap = _req(conn, iid_ap, state="approved", created=T0, updated=T0)
    iid_open = tracker.create(conn, "열린 이슈", size="M")
    fail = _req(conn, iid_open, state="failed", created=T0, updated=T0, detail="게이트 종료코드 1")
    iid_done = tracker.create(conn, "닫힌 이슈", size="M")
    tracker.update(conn, iid_done, state="done")
    _req(conn, iid_done, state="failed", created=T0, updated=T0)
    ok = _req(conn, iid_ok, state="merged", created=T0, updated=T0 + dt.timedelta(minutes=1))
    out = mp.now_bands(conn, T0 + dt.timedelta(minutes=2))
    assert [b["rid"] for b in out["rows"]] == [run_rid, ap, fail] and out["more"] == 1
    assert ok not in [b["rid"] for b in out["rows"]]
    assert mp.now_bands(conn, T0 + dt.timedelta(minutes=2), cap=10)["rows"][-1]["rid"] == ok


def test_now_bands_reads_latest_per_issue_repo_and_merged_window(conn):
    """후보 고르기를 SQL 로 옮겨도(이슈 #2142) 판정이 같다 — (이슈, 저장소)마다 가장 최근 요청만 보고, 그 최근 것이
    띠 밖 상태(취소)면 옛 실패도 안 선다. 저장소가 다르면 따로 본다. 머지됨은 30분 안만."""
    a = tracker.create(conn, "취소로 덮인 실패", size="M")
    _req(conn, a, state="failed", created=T0, updated=T0)
    _req(conn, a, state="canceled", created=T0, updated=T0)
    b = tracker.create(conn, "저장소 둘", size="M")
    b_claude = _req(conn, b, repo="claude", state="failed", created=T0, updated=T0)
    _req(conn, b, repo="edge", state="merged", created=T0, updated=T0 - dt.timedelta(minutes=40))
    c = tracker.create(conn, "머지됨 창", size="M")
    _req(conn, c, repo="claude", state="failed", created=T0, updated=T0)
    in_win = _req(conn, c, repo="claude", state="merged", created=T0, updated=T0 - dt.timedelta(minutes=29))
    _done_run(conn, in_win, T0 - dt.timedelta(minutes=30), 60)
    out = mp.now_bands(conn, T0, cap=10)
    rids = [r["rid"] for r in out["rows"]]
    assert rids == [b_claude, in_win] and out["more"] == 0
    assert mp.now_bands(conn, T0 + dt.timedelta(minutes=2), cap=10)["rows"][-1]["rid"] == b_claude


def test_gate_view_and_read_chunk(conn):
    rid = _req(conn, 7, repo="edge", state="running", created=T0, updated=T0)
    tracker.merge_progress_reset(conn, rid, iso(T0))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(T0), gate_where="local", gate_profile="edge")
    tracker.merge_stage_put(conn, rid, "빌드", seq=1, started_at=iso(T0), result="run", log_offset=0)
    gatelog.write(rid, "> Task :a\n\x1b[33m노란\x1b[39m 줄\n반쯤")
    v = mp.gate_view(conn, rid, T0 + dt.timedelta(seconds=5))
    assert v["running"] and not v["final"] and not v["remote_batch"] and v["has_log"]
    assert [s["name"] for s in v["stages"]] == ["준비", "빌드", "warInitBuild", "test", "jsTest", "올리기"]
    assert v["stages"][1]["offset"] == 0 and v["stages"][1]["state"] == "run"
    assert v["verdict"] == {"present": False, "offset": None} and not v["no_stage_split"]
    c = mp.read_chunk(rid, 0)
    assert c["text"] == "> Task :a\n노란 줄\n", "도는 동안은 마지막 줄바꿈까지, 색 부호는 지운다"
    assert c["end"] == len("> Task :a\n\x1b[33m노란\x1b[39m 줄\n".encode())
    assert mp.read_chunk(rid, c["end"])["text"] == ""
    assert mp.read_chunk(rid, c["end"], final=True)["text"] == "반쯤"
    r = mp.read_chunk(rid, 10 ** 6)
    assert r["reset"] and r["start"] == 0
    assert mp.read_chunk(99999, 0)["missing"]
    assert mp.gate_view(conn, 99999) is None


def test_next_pans_ride_along(conn):
    iid = tracker.create(conn, "본 판", size="M")
    nxt = tracker.create(conn, "다음 판", size="M", parent_id=iid, tags="wait:merge")
    _req(conn, iid, state="approved", created=T0, updated=T0)
    bands = mp.issue_bands(conn, iid, T0)
    assert bands[0]["next"] == [{"id": nxt, "title": "다음 판", "auto": True}]
    assert mp.next_pans(conn, iid) == bands[0]["next"]


def test_band_screen_link_is_the_gate_page_even_before_a_log(conn):
    """결정 20 — 화면 링크는 `/merge/<id>/gate`. 평문 `/log` 는 API `log` 칸·`bin/merge-status` 만 쓴다.
    게이트 로그 보기는 로그가 아직 없어도 선다(차례 전 안내) — 그래서 주소는 늘 있다."""
    rid = _req(conn, 1318, state="approved", created=T0, updated=T0)
    b = mp.band(conn, rid, T0)
    assert b["gate_href"] == f"/merge/{rid}/gate"
    assert "log_href" not in b


def test_running_band_deadline_follows_repo_budget(conn, monkeypatch):
    """시한 표시는 저장소 선언 `[gate] timeout` 을 따른다(이슈 #1456) — 1200 고정이면 edge 를 8분 일찍 끊는다고 말한다."""
    _history(conn, 5)
    rid, _ = _running(conn, 1318, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    monkeypatch.setattr(merge_worker, "repo_gate_budget", lambda key: 1680)
    b = mp.band(conn, rid, T0 + dt.timedelta(seconds=100))
    assert b["deadline_at"] == "2026-10-27T19:28:05" and b["gate_budget_min"] == 28


# ── 머지 큐 판 1 재료(이슈 #2413 작업 1) ───────────────────────────────────────

def test_live_bands_share_one_context(conn, monkeypatch):
    """살아 있는 행 전부의 띠를 `_Ctx` 하나로 — 단계 목록은 저장소마다 한 번만 센다."""
    _history(conn, 5)
    run_rid, _ = _running(conn, 1318, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    a1 = _req(conn, 1400, state="approved", created=T0, updated=T0)
    a2 = _req(conn, 1401, state="approved", created=T0, updated=T0)
    calls = []
    real = mp.stage_plan

    def counting(c, repo):
        calls.append(repo)
        return real(c, repo)
    monkeypatch.setattr(mp, "stage_plan", counting)
    now = T0 + dt.timedelta(seconds=100)
    out = mp.live_bands(conn, now, repos=("claude", "edge"))
    assert set(out["bands"]) == {run_rid, a1, a2}
    assert out["bands"][run_rid]["current"]["name"] == "plugin-edgesquare"
    assert out["bands"][a1]["expect_start_hm"] is not None
    assert set(out["normals"]) == {"claude", "edge"}
    assert len(calls) <= 2, calls
    monkeypatch.setattr(mp, "stage_plan", real)
    one = mp.band(conn, run_rid, now)
    got = out["bands"][run_rid]
    assert (got["idx"], got["total"], got["expect_end_hm"]) == (one["idx"], one["total"], one["expect_end_hm"])
    assert got["next"] == []



def test_live_bands_reads_facts_once(conn, monkeypatch):
    """차례 행의 앞 건 셈도 `_Ctx.facts` 기억을 탄다 — 살아 있는 행의 진행·단계 질의가 각 한 번(판 1 리뷰 Minor ①).
    저장소 보통(`repo_normal`·`stage_plan`)도 같은 함수를 부르므로 살아 있는 id 를 담은 부름만 센다."""
    _history(conn, 5)
    run_rid, _ = _running(conn, 1318, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    queued = [_req(conn, 1400 + i, state="approved", created=T0, updated=T0) for i in range(3)]
    now = T0 + dt.timedelta(seconds=100)
    want = {rid: mp.band(conn, rid, now)["expect_start_hm"] for rid in queued}
    live = {run_rid, *queued}
    calls = {"prog": 0, "stg": 0}
    real_p, real_s = tracker.merge_progress_map, tracker.merge_stages_map

    def cp(c, ids):
        ids = list(ids)
        calls["prog"] += bool(live & {int(i) for i in ids})
        return real_p(c, ids)

    def cs(c, ids):
        ids = list(ids)
        calls["stg"] += bool(live & {int(i) for i in ids})
        return real_s(c, ids)
    monkeypatch.setattr(tracker, "merge_progress_map", cp)
    monkeypatch.setattr(tracker, "merge_stages_map", cs)
    out = mp.live_bands(conn, now, repos=("claude",))
    assert calls == {"prog": 1, "stg": 1}, calls
    assert {rid: out["bands"][rid]["expect_start_hm"] for rid in queued} == want

def test_fail_briefs_stage_kind_without_log(conn, monkeypatch):
    """실패 단계·종류만 — 게이트 로그는 읽지 않는다."""
    red = _req(conn, 1, state="failed", detail="게이트 종료코드 1")
    tracker.merge_progress_reset(conn, red, iso(T0))
    tracker.merge_progress_set(conn, red, gate_start_at=iso(T0), gate_end_at=iso(T0), gate_ok=0)
    tracker.merge_stage_put(conn, red, "준비", seq=0, started_at=iso(T0), ended_at=iso(T0), result="done")
    tracker.merge_stage_put(conn, red, "pytest", seq=1, started_at=iso(T0), ended_at=iso(T0), result="fail")
    tout = _req(conn, 2, state="failed", detail="게이트 타임아웃 — 1200초")
    prep = _req(conn, 3, state="failed", detail="충돌")
    tracker.merge_progress_reset(conn, prep, iso(T0))
    upl = _req(conn, 4, state="failed", detail="push 실패")
    tracker.merge_progress_reset(conn, upl, iso(T0))
    tracker.merge_progress_set(conn, upl, gate_start_at=iso(T0), gate_end_at=iso(T0), gate_ok=1)
    rows = [tracker.merge_req(conn, r) for r in (red, tout, prep, upl)]
    # 비교 기준(_fail_info)은 로그를 읽어도 되는 길이라 먼저 잰다
    info = {r["id"]: mp.band(conn, r["id"], T0)["fail"] for r in rows}

    def boom(*a, **k):
        raise AssertionError("게이트 로그를 읽었다")
    monkeypatch.setattr(gatelog, "read", boom)
    out = mp.fail_briefs(conn, rows)
    assert out[red] == {"stage": "pytest", "kind": mp.FAIL_KIND_RED}
    assert out[tout]["kind"] == mp.FAIL_KIND_TIMEOUT
    assert out[prep]["stage"] == gs.PREP
    assert out[upl]["stage"] == gs.UPLOAD
    for rid in (red, tout):
        assert out[rid]["kind"] == info[rid]["kind"]
    assert mp.fail_briefs(conn, []) == {}

"""이슈 스카이라인 재생 모형(`skyline_replay.py`, 이슈 #20328 판 3) — 끝 = 지금, 표지, 되돌이, 칸 폭 최대, 시간 띠.

시각은 모두 `NOW` 에서 뺀 분이다(픽스처 절대 날짜 금지). 꾸밈 도우미는 판 2 시험(`test_skyline_model.py` 머리)을 쓴다."""
import datetime as dt
import math

import pytest

import issuestage
import skyline_model as sm
import skyline_replay as sr
import stagelog
import tracker
from test_skyline_model import NOW, ago, issue, stage

H = 60      # 분


@pytest.fixture
def c(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    yield conn
    conn.close()


def started(c, iid, ago_min):
    c.execute("UPDATE issue SET started_at = ? WHERE id = ?", (ago(ago_min), iid))
    c.commit()


def sev(c, iid, ago_min, kind, detail=""):
    c.execute("INSERT INTO session_event(at, kind, issue_id, detail) VALUES(?,?,?,?)", (ago(ago_min), kind, iid, detail))
    c.commit()


def decision(c, iid, seq, made_ago, answered_ago=None):
    c.execute("INSERT INTO issue_decision(issue_id, seq, title, created, state, answered_at) VALUES(?,?,?,?,?,?)",
              (iid, seq, "d", ago(made_ago), "answered" if answered_ago is not None else "open",
               ago(answered_ago) if answered_ago is not None else None))
    c.commit()


def close(c, iid, ago_min, to=issuestage.ENDED, frm="구현"):
    c.execute("UPDATE issue SET state = 'done', done_at = ? WHERE id = ?", (ago(ago_min), iid))
    c.commit()
    stage(c, iid, ago_min, to, frm, kind="close")


def worker(c, cur_stage="구현", in_min=30 * H, start_min=40 * H):
    """진행 이슈 — 창(24시간) 앞에 띄웠고 지금 단계에 `in_min` 분 전에 들어왔다."""
    iid = issue(c)
    started(c, iid, start_min)
    stage(c, iid, in_min, cur_stage, "설계" if cur_stage != "설계" else None)
    return iid


def run(c, live=(), window_h=24):
    m = sm.build(c, NOW, set(live), window_h=window_h)
    return m, sr.build(c, NOW, m, window_h=window_h)


def assert_end_is_now(c, m, rp):
    """`init` 에 `events` 를 덮은 끝이 지금 모형과 이슈마다 같다 — 지도·단계 밖 진행은 그 행, 시작 전 칸은 start, 나머지는 grp None."""
    end = sr.apply(rp["init"], rp["events"])
    start = {r[0] for r in c.execute("SELECT id, state, tags FROM issue_task") if sm.is_start(r[1], sm._tags(r[2]))}
    cur = stagelog.current(c)
    for b in m["issues"].values():
        got = end[str(b["id"])]
        assert {k: got[k] for k in sr.FIELDS if k != "acc"} == {k: b[k] for k in sr.FIELDS if k != "acc"}, b["id"]
        assert (got["acc"] != "rec") == b["approx"], b["id"]      # 점선 추정 윤곽도 끝 = 지금
    for iid in start:
        got = end[str(iid)]
        assert got["grp"] == "start" and got["prob"] is None and got["since"] == (cur[iid]["at"] if iid in cur else None), iid
        assert (got["acc"] != "rec") == (not (iid in cur and cur[iid]["acc"] == "rec")), iid
    for k, s in end.items():
        if k not in m["issues"] and int(k) not in start:
            assert s["grp"] is None, k
    return end


# ── 끝 = 지금 ───────────────────────────────────────────────────────
def test_end_is_now_without_snap_when_records_agree(c):
    a = worker(c, in_min=10 * H)                     # 창 안에 구현으로 — 세션이 지금 붙어 있다
    sev(c, a, 2 * H, "launch")
    decision(c, a, 1, 5 * H, answered_ago=4 * H)
    b = issue(c, state="open")                       # 시작 전 칸
    stage(c, b, 50 * H, issuestage.NOT_YET)
    d = worker(c, in_min=30 * H)                     # 창 안에 닫힘
    close(c, d, 3 * H)
    m, rp = run(c, live={a})
    assert not [e for e in rp["events"] if e["est"]]
    end = assert_end_is_now(c, m, rp)
    assert end[str(a)]["grp"] == "session" and end[str(a)]["since"] == ago(10 * H)
    assert end[str(b)]["grp"] == "start" and end[str(d)]["grp"] is None
    assert rp["t0"] == ago(24 * H) and rp["t1"] == m["now"] and rp["first"] == ago(10 * H)


def test_end_snaps_to_now_when_record_and_verdict_differ(c):
    a = worker(c)                                    # 세션 사건이 없는데 지금 산 세션 목록에 있다
    e = issue(c, state="open")                       # 열림인데 띄운 적이 있다 — 재생은 진행으로 보다가 끝에 시작 전으로
    started(c, e, 30 * H)
    f = issue(c)                                     # 진행인데 띄운 때가 없다 — 재생은 시작 전으로 보다가 끝에 멈춤으로
    stage(c, f, 3 * H, "머지", None)
    g = issue(c, state="done", done_ago=60 * H)      # 창 앞에 닫혔다 — 재생에 안 든다
    m, rp = run(c, live={a})
    snaps = {e["id"]: e for e in rp["events"] if e["est"]}
    assert set(snaps) == {a, e, f}
    assert all(s["k"] == "snap" and s["at"] == m["now"] and s["why"] == sr.SNAP_WHY for s in snaps.values())
    assert snaps[a]["set"] == {"grp": "session"} and snaps[e]["set"] == {"grp": "start"} and snaps[f]["set"] == {"grp": "idle"}
    assert rp["events"][-3:] == sorted(snaps.values(), key=lambda s: s["id"])    # 맞춤은 맨 끝
    assert str(g) not in rp["init"]
    assert_end_is_now(c, m, rp)


# ── 표지 ────────────────────────────────────────────────────────────
def test_markers_decision_session_close_and_unchanged_marker_dropped(c):
    a = worker(c)
    decision(c, a, 1, 5 * H, answered_ago=4 * H)
    sev(c, a, 3 * H, "launch")
    sev(c, a, 2 * H, "attach")                       # 이미 일하는 중 — 바뀐 것이 없어 안 실린다
    c.execute("UPDATE issue SET state = 'done', done_at = ? WHERE id = ?", (ago(1 * H), a))
    c.commit()
    m, rp = run(c)
    assert rp["init"][str(a)]["grp"] == "idle" and rp["init"][str(a)]["prob"] is None
    evs = [(e["at"], e["k"], e["set"]) for e in rp["events"] if e["id"] == a]
    assert evs == [(ago(5 * H), "dec_on", {"grp": "wait", "prob": "me"}),     # 열린 결정 = 기다림, 사람 답
                   (ago(4 * H), "dec_off", {"grp": "idle", "prob": None}),
                   (ago(3 * H), "sess_on", {"grp": "session"}),
                   (ago(1 * H), "close", {"grp": None})]
    assert_end_is_now(c, m, rp)


def test_deferred_decision_leaves_me_but_still_waits(c):
    a = worker(c)
    c.execute("INSERT INTO issue_decision(issue_id, seq, title, created, deferred_at) VALUES(?,?,?,?,?)",
              (a, 1, "d", ago(5 * H), ago(4 * H)))
    c.commit()
    m, rp = run(c)
    evs = [(e["k"], e["set"]) for e in rp["events"] if e["id"] == a]
    assert evs == [("dec_on", {"grp": "wait", "prob": "me"}), ("dec_off", {"prob": None})]
    assert m["issues"][str(a)]["grp"] == "wait" and m["issues"][str(a)]["prob"] is None
    assert_end_is_now(c, m, rp)


def test_decision_closed_without_answer_time_ends_at_next_question(c):
    a = worker(c)
    c.execute("INSERT INTO issue_decision(issue_id, seq, title, created, state) VALUES(?,?,?,?,?)", (a, 1, "d", ago(5 * H), "dropped"))
    c.commit()
    decision(c, a, 2, 3 * H, answered_ago=2 * H)                # 거둔 결정 1 은 결정 2 물음 때 닫힌 것으로 본다
    m, rp = run(c)
    assert [(e["at"], e["set"].get("prob", "-")) for e in rp["events"] if e["id"] == a] == [(ago(5 * H), "me"), (ago(2 * H), None)]
    assert not [e for e in rp["events"] if e["est"]]
    assert_end_is_now(c, m, rp)


def test_initial_state_takes_markers_and_stage_before_window(c):
    a = worker(c, in_min=30 * H)
    stage(c, a, 28 * H, "구현", "구현", kind="merged")         # 창 앞 되돌이 줄 — 들어온 때를 안 바꾼다
    sev(c, a, 26 * H, "launch")
    sev(c, a, 25 * H, "conflict_merge_wait")                  # 충돌 기다림은 세션도 세운다(`stagereplay._SESS_OFF`)
    m, rp = run(c, live={a})
    st0 = rp["init"][str(a)]
    assert (st0["lane"], st0["stage"], st0["since"], st0["grp"], st0["prob"]) == ("구현", "구현", ago(30 * H), "idle", "conflict")
    assert st0["repo"] == sm.OTHER_REPO and st0["title"] == "x" and st0["acc"] == "rec"
    assert_end_is_now(c, m, rp)


# ── 되돌이 ──────────────────────────────────────────────────────────
def test_loop_rows_pulse_without_moving(c):
    a = worker(c, "머지", in_min=30 * H)
    stage(c, a, 5 * H, "머지", "머지", kind="merged")
    stage(c, a, 3 * H, "머지", "머지", kind="red")
    m, rp = run(c)
    loops = [e for e in rp["events"] if e["id"] == a and e["loop"]]
    assert [(e["loop"], e["k"]) for e in loops] == [("merged", "merged"), ("red", "red")]
    assert all("lane" not in e["set"] and "since" not in e["set"] for e in loops)
    assert loops[0]["set"] == {} and loops[1]["set"] == {"prob": "red"}
    end = sr.apply(rp["init"], rp["events"], until=ago(1 * H))
    assert end[str(a)]["since"] == ago(30 * H) and end[str(a)]["lane"] == "머지"
    assert rp["band"]["reds"] == [ago(3 * H)]


def test_stage_row_sets_lane_stage_since_acc(c):
    a = worker(c, "설계", in_min=30 * H)
    stage(c, a, 6 * H, "구현 (판 1/2)", "설계", kind="pan_start", acc="approx")
    m, rp = run(c)
    ev = next(e for e in rp["events"] if e["id"] == a)
    assert ev["set"] == {"lane": "구현", "stage": "구현 (판 1/2)", "since": ago(6 * H), "acc": "approx"}
    assert ev["k"] == "pan_start" and ev["loop"] is None and ev["est"] is False


def test_apply_until_stops_at_time():
    init = {"1": {"grp": "idle", "lane": "구현"}}
    evs = [{"at": "2026-01-01T01:00:00", "id": 1, "set": {"grp": "session"}},
           {"at": "2026-01-01T02:00:00", "id": 1, "set": {"lane": "머지"}}]
    assert sr.apply(init, evs, until="2026-01-01T01:30:00")["1"] == {"grp": "session", "lane": "구현"}
    assert sr.apply(init, evs)["1"] == {"grp": "session", "lane": "머지"}
    assert init["1"] == {"grp": "idle", "lane": "구현"}          # 처음 상태는 안 바꾼다


# ── 칸 폭 최대 ──────────────────────────────────────────────────────
def test_maxn_counts_peak_in_window(c):
    ids = [worker(c, "설계", in_min=30 * H) for _ in range(3)]
    for n, iid in enumerate(ids):
        stage(c, iid, (12 - n) * H, "구현", "설계")             # 셋이 구현에 섰다가
    for iid in ids[:2]:
        stage(c, iid, 5 * H, "머지", "구현")                    # 둘이 같은 때 떠난다
    m, rp = run(c)
    assert rp["maxn"]["구현"] == 3 and rp["maxn"]["머지"] == 2 and rp["maxn"]["설계"] == 3
    assert set(rp["maxn"]) == set(sm.COLS) and rp["maxn"]["내보내기"] == 0
    assert all(rp["maxn"][s["k"]] >= s["n"] for s in m["stages"])


def test_maxn_same_time_leave_and_arrive_is_not_double_counted():
    init = {"1": {"lane": "구현", "grp": "idle"}, "2": {"lane": "설계", "grp": "idle"}}
    evs = [{"at": "t", "id": 2, "set": {"lane": "구현"}}, {"at": "t", "id": 1, "set": {"lane": "머지"}}]
    assert sr._maxn(init, evs)["구현"] == 1


# ── 시간 띠 ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("window_h", [6, 24])
def test_band_bins_rec_approx_and_reds(c, window_h):
    a = worker(c, "설계", in_min=30 * H)
    stage(c, a, window_h * H - 10, "구현", "설계", acc="rec")         # 첫 칸
    stage(c, a, 20, "머지", "구현", kind="mr", acc="approx")          # 마지막 칸
    stage(c, a, 10, "머지", "머지", kind="red")
    m, rp = run(c, window_h=window_h)
    bins = rp["band"]["bins"]
    assert rp["band"]["min"] == 30 and len(bins) == math.ceil(window_h * 2)
    assert bins[0] == [1, 0] and bins[-1] == [0, 1] and sum(map(sum, bins)) == 2
    assert rp["band"]["reds"] == [ago(10)]


def test_cached_reuses_same_now_and_window(c, monkeypatch):
    worker(c)
    m = sm.build(c, NOW, set())
    calls = []
    real = sr.build
    monkeypatch.setattr(sr, "build", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    monkeypatch.setattr(sr, "_cache", {})
    one = sr.cached(c, NOW, m)
    assert sr.cached(c, NOW, m) is one and len(calls) == 1
    sr.cached(c, NOW, m, window_h=6)
    sr.cached(c, NOW + dt.timedelta(seconds=1), m)
    assert len(calls) == 3

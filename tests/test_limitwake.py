"""한도로 선 세션 깨우기(이슈 #20275 설계 5.6) — 판정(`pick`)·상태 파일·`run` 흐름은 가짜 부수효과로, 수집(`collect_live`)은 가짜 기록·레지스트리로 잰다."""
import datetime
import json
import os
import time

import pytest

import acctroom
import limitwake
import tracker
import transcript_data as td

NOW = time.mktime((2026, 12, 11, 12, 0, 0, 0, 0, -1))      # 지역 시각 정오 — 「오늘」 경계에서 멀다
DAY = 86400


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def cand(sid="s1", *, kind="issue", live=True, issue_id=7, job_key="", cwd="/w", uuid="u1", at=NOW - 3600, bg=None):
    bg = bg or sid[:8]
    return {"sid": sid, "bg": bg, "kind": kind, "issue_id": issue_id if kind == "issue" else None, "job_key": job_key,
            "live": {"bg": bg, "sid": sid, "sock": f"/tmp/{sid}.sock", "status": "idle"} if live else None,
            "cwd": cwd, "hit": {"window": "weekly", "resets": "Oct 5, 2pm (Asia/Seoul)", "uuid": uuid, "at": iso(at)}}


def room(weekly=50, session=30, *, switch_pct=95, switched_at=0, name="a1", error=False):
    acctroom.publish([{"name": name, "weekly_pct": weekly, "resets_at": None, "active": True, "session_pct": session,
                       "error": error}],
                     now=NOW, switch_pct=switch_pct, switched_at=switched_at)


def setting(conn, **kv):
    for k, v in kv.items():
        tracker.setting_set(conn, k.replace("__", "."), v)


def fx_at(tmp_path, name, cands, **kw):
    """같은 시험 안에서 상태 파일이 따로인 둘째 대역."""
    (tmp_path / name).mkdir()
    return Fx(tmp_path / name, cands, **kw)


class Fx:
    """부수효과 대역 — 불린 것을 차례로 적는다."""

    def __init__(self, tmp_path, cands, *, held=False, refuse="", resume_ok=True):
        self.cands, self.held, self.refuse, self.resume_ok = cands, held, refuse, resume_ok
        self.state = str(tmp_path / "limit-wake.json")
        self.collected = 0
        self.posts, self.resumes, self.logs, self.notes = [], [], [], []

    def collect(self, conn):
        self.collected += 1
        return list(self.cands)

    def post_live(self, live, text):
        self.posts.append((live["sid"], text))
        return self.held

    def resume(self, sid, text, cwd, issue_id=None):
        self.resumes.append((sid, text, cwd, issue_id))
        return (self.resume_ok, "ok" if self.resume_ok else "boom")

    def check_wake(self, conn, bg):
        return self.refuse

    def log_issue(self, conn, iid, line):
        self.logs.append((iid, line))

    def notify(self, kind, title, body):
        self.notes.append((kind, title, body))

    def run(self, conn, *, now=NOW, **kw):
        return limitwake.run(conn, now=now, collect=self.collect, post_live=self.post_live, resume=self.resume,
                             check_wake=self.check_wake, log_issue=self.log_issue, notify=self.notify,
                             state_path=self.state, **kw)

    def saved(self):
        with open(self.state, encoding="utf-8") as f:
            return json.load(f)["woken"]


# ---- 순수 판정 -----------------------------------------------------------------

def test_threshold_prefers_switch_pct_then_floor():
    assert limitwake.threshold({"switch_pct": 95}, 90) == 95
    assert limitwake.threshold({"switch_pct": 0}, 90) == 90
    assert limitwake.threshold({}, 90) == 90
    assert limitwake.threshold({"switch_pct": 0}, 0) == 0


def test_has_room_needs_both_windows_below():
    assert limitwake.has_room({"weekly": 50, "session": 30}, 95)
    assert not limitwake.has_room({"weekly": 95, "session": 30}, 95)         # 경계는 여유 아님
    assert not limitwake.has_room({"weekly": 50, "session": 96}, 95)
    assert not limitwake.has_room({"weekly": 50, "session": 30}, 0)           # 기준 0 = 끔
    assert not limitwake.has_room({"weekly": None, "session": 30}, 95)        # 주간을 모르면 통과 아님
    assert limitwake.has_room({"weekly": 50, "session": None}, 95)            # 5시간을 모르면 주간만 본다
    assert not limitwake.has_room({"weekly": 99, "session": None}, 95)


def _pick(cands, **kw):
    args = {"state": {"woken": []}, "mode": "any", "switched_at": 0, "batch_on": True, "skip_jobs": frozenset(),
            "now": NOW} | kw
    return limitwake.pick(cands, **args)


def test_pick_live_first_and_dead_limited_per_tick():
    cs = [cand(f"d{i}", live=False, issue_id=i) for i in range(7)] + [cand("l1"), cand("l2")]
    picked, skipped = _pick(cs)
    assert [c["sid"] for c in picked][:2] == ["l1", "l2"]
    assert [c["sid"] for c in picked][2:] == [f"d{i}" for i in range(5)]
    assert [(c["sid"], why) for c, why in skipped] == [("d5", "later"), ("d6", "later")]


def test_pick_batch_filters():
    cs = [cand("b1", kind="batch", job_key="plain"), cand("b2", kind="batch", job_key="marked")]
    picked, skipped = _pick(cs, skip_jobs={"marked"})
    assert [c["sid"] for c in picked] == ["b1"] and [(c["sid"], w) for c, w in skipped] == [("b2", "marked")]
    picked, skipped = _pick(cs, batch_on=False)
    assert picked == [] and {w for _, w in skipped} == {"batch_off"}


def test_pick_after_switch_needs_a_switch_and_an_older_line():
    cs = [cand("old", at=NOW - 7200), cand("new", at=NOW - 60)]
    assert _pick(cs, mode="after_switch", switched_at=0)[0] == []
    picked, _ = _pick(cs, mode="after_switch", switched_at=int(NOW - 600))
    assert [c["sid"] for c in picked] == ["old"]
    assert [c["sid"] for c in _pick(cs, mode="any")[0]] == ["old", "new"]


def test_pick_skips_old_limit_and_woken_line():
    state = {"woken": [{"sid": "s1", "uuid": "u1", "at": int(NOW - 600)}]}
    picked, skipped = _pick([cand("s1"), cand("s2", at=NOW - 8 * DAY)], state=state)
    assert picked == [] and {w for _, w in skipped} == {"done", "old"}


def test_pick_unreadable_time_is_not_old_but_not_after_switch():
    c = cand()
    c["hit"]["at"] = ""
    assert _pick([c])[0] == [c]
    assert _pick([c], mode="after_switch", switched_at=int(NOW))[0] == []


# ---- 상태 파일 -----------------------------------------------------------------

def test_state_prunes_after_8_days(tmp_path):
    path = str(tmp_path / "w.json")
    limitwake.save_state(path, {"woken": [{"sid": "a", "uuid": "1", "at": int(NOW - 9 * DAY)},
                                          {"sid": "b", "uuid": "2", "at": int(NOW - 7 * DAY)}]})
    assert [w["sid"] for w in limitwake.load_state(path, NOW)["woken"]] == ["b"]
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]


def test_state_missing_or_broken_reads_empty(tmp_path):
    path = str(tmp_path / "w.json")
    assert limitwake.load_state(path, NOW) == {"woken": []}
    with open(path, "w", encoding="utf-8") as f:
        f.write("{깨짐")
    assert limitwake.load_state(path, NOW) == {"woken": []}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"woken": [{"sid": "a"}, "x", {"sid": "b", "uuid": "1", "at": int(NOW)}]}, f)
    assert [w["sid"] for w in limitwake.load_state(path, NOW)["woken"]] == ["b"]


def test_state_path_is_isolated(tmp_path):
    import config
    assert config.LIMIT_WAKE_PATH.startswith(str(tmp_path))


# ---- run -----------------------------------------------------------------------

def test_no_room_does_nothing(conn, tmp_path):
    room(weekly=96, session=10, switch_pct=95)
    fx = Fx(tmp_path, [cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0 and fx.posts == [] and fx.notes == []


def test_no_snapshot_does_nothing(conn, tmp_path):
    fx = Fx(tmp_path, [cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0


def test_session_window_also_blocks(conn, tmp_path):
    room(weekly=10, session=96, switch_pct=95)
    fx = Fx(tmp_path, [cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0


def test_floor_is_the_threshold_when_autoswitch_is_off(conn, tmp_path):
    room(weekly=91, session=10, switch_pct=0)         # 자동 전환 꺼짐 → 기준은 launch.acct_floor(공장값 90)
    fx = Fx(tmp_path, [cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0
    room(weekly=89, session=10, switch_pct=0)
    assert fx.run(conn)[0] == 1


def test_mode_off_does_nothing(conn, tmp_path):
    room()
    setting(conn, launch__limit_wake="off")
    fx = Fx(tmp_path, [cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0 and fx.posts == []


def test_live_issue_session_gets_one_post_and_issue_log(conn, tmp_path):
    room(weekly=42)
    fx = Fx(tmp_path, [cand("s1", issue_id=7, bg="bg000001")])
    n, summary = fx.run(conn)
    assert n == 1 and summary.startswith("한도로 선 세션 1개를 깨웠다(산 세션 1 · 이어 띄움 0 · 승인 창에 걸림 0 · 실패 0 · 다음으로 미룸 0)")
    (sid, text), = fx.posts
    assert sid == "s1"
    assert text == ("[관제소] 계정 한도로 멈췄던 세션을 깨운다 — 지금 이 머신 로그인은 a1(주간 42%)이다. "
                    "멈춘 자리에서 이어라.")
    assert fx.logs == [(7, "[한도 깨우기] 산 세션에 글 — 세션 bg000001, 이 머신 로그인 a1")]
    assert fx.resumes == []
    (kind, title, body), = fx.notes
    assert kind == "limit_wake" and title == "한도로 선 세션 1개를 깨웠다" and "산 세션 1" in body
    assert [(w["sid"], w["uuid"]) for w in fx.saved()] == [("s1", "u1")]


def test_held_post_counts_as_held(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand()], held=True)
    n, summary = fx.run(conn)
    assert n == 1 and "승인 창에 걸림 1" in summary and "산 세션 0" in summary
    assert fx.logs[0][1].startswith("[한도 깨우기] 승인 창에 걸림 — 세션 ")


def test_dead_issue_session_resumes_after_check_wake(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False, issue_id=7, cwd="/work/x", bg="bg000001")])
    n, summary = fx.run(conn)
    assert n == 1 and "이어 띄움 1" in summary
    (sid, text, cwd, iid), = fx.resumes
    assert (sid, cwd, iid) == ("s1", "/work/x", 7) and text.startswith("[관제소] 계정 한도로 멈췄던 세션을 깨운다")
    assert fx.posts == [] and fx.logs == [(7, "[한도 깨우기] 이어 띄움 — 세션 bg000001, 이 머신 로그인 a1")]


def test_check_wake_refusal_counts_failed(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False), cand("s2")], refuse="조정 이슈다")
    n, summary = fx.run(conn)
    assert fx.resumes == [] and n == 1 and "실패 1" in summary         # s2 는 산 세션이라 check_wake 를 안 지난다
    assert (7, "[한도 깨우기] 실패: 조정 이슈다 — 세션 s1, 이 머신 로그인 a1") in fx.logs


def test_resume_failure_counts_failed_and_is_retried_next_tick(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False), cand("s2")], resume_ok=False)
    n, summary = fx.run(conn)
    assert n == 1 and "실패 1" in summary and any("실패: boom" in line for _, line in fx.logs)
    fx.run(conn)
    assert len(fx.resumes) == 2            # 실패한 줄은 「깨운 줄」이 아니라 다음 tick 에 다시 시도한다
    fx.run(conn)
    assert len(fx.resumes) == 3
    fx.run(conn)                           # 하루 3번(실패 포함)이면 상한 — 더는 시도하지 않는다
    assert len(fx.resumes) == 3 and any(line.startswith("[한도 깨우기 상한]") for _, line in fx.logs)
    fx.logs.clear()
    fx.run(conn)
    assert fx.logs == []                   # 상한 줄은 한 번만


def test_post_live_exception_counts_failed(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1"), cand("s2")])

    def boom(live, text):
        if live["sid"] == "s1":
            raise OSError("소켓 없음")
        return False
    fx.post_live = boom
    n, summary = fx.run(conn)
    assert n == 1 and "산 세션 1" in summary and "실패 1" in summary
    assert any("실패: 소켓 없음" in line for _, line in fx.logs)


def test_batch_session_woken_without_issue_log(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("b1", kind="batch", job_key="plain"), cand("b2", kind="batch", job_key="plain", live=False)])
    n, summary = fx.run(conn)
    assert n == 2 and fx.logs == [] and [r[3] for r in fx.resumes] == [None]


def test_batch_session_skipped_when_job_marked_or_batch_off(conn, tmp_path):
    room()
    marked = [cand("p1", kind="batch", job_key="push"), cand("p2", kind="batch", job_key="push", live=False),
              cand("s1")]
    fx = Fx(tmp_path, marked)
    n, summary = fx.run(conn, skip_jobs={"push"})
    assert n == 1 and [p[0] for p in fx.posts] == ["s1"] and fx.resumes == []
    (kind, title, body), = fx.notes
    assert "깨우지 않은 push 세션 1" in body                            # 표지로 뺀 산 세션만 센다
    setting(conn, launch__limit_wake_batch="0")
    fx = fx_at(tmp_path, "b", marked)
    n, summary = fx.run(conn, skip_jobs={"push"})
    assert n == 1 and [p[0] for p in fx.posts] == ["s1"]
    (kind, title, body), = fx.notes
    assert "push" not in body


def test_after_switch_only_wakes_sessions_stopped_before_switch(conn, tmp_path):
    room(switched_at=int(NOW - 600))
    setting(conn, launch__limit_wake="after_switch")
    fx = Fx(tmp_path, [cand("before", at=NOW - 3600), cand("after", at=NOW - 60)])
    n, _ = fx.run(conn)
    assert n == 1 and [p[0] for p in fx.posts] == ["before"]
    room(switched_at=0)
    fx2 = fx_at(tmp_path, "x", [cand("before")])
    assert fx2.run(conn) == (0, "") and fx2.posts == []


def test_same_limit_line_not_woken_twice(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", uuid="u1")])
    assert fx.run(conn)[0] == 1
    assert fx.run(conn) == (0, "") and len(fx.posts) == 1 and len(fx.notes) == 1


def test_new_limit_line_same_session_wakes_again(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", uuid="u1")])
    fx.run(conn)
    fx.cands = [cand("s1", uuid="u2")]
    assert fx.run(conn)[0] == 1 and len(fx.posts) == 2
    assert [w["uuid"] for w in fx.saved()] == ["u1", "u2"]


def test_daily_cap_three_logs_cap_line(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", uuid="u1")])
    limitwake.save_state(fx.state, {"woken": [{"sid": "s1", "uuid": f"o{i}", "at": int(NOW - 600 * (i + 1))}
                                              for i in range(3)]})
    assert fx.run(conn) == (0, "") and fx.posts == []
    assert fx.logs == [(7, "[한도 깨우기 상한] 오늘 3번 깨웠다 — 사람이 본다")]
    fx.run(conn)
    assert len(fx.logs) == 1               # 다음 tick 에 같은 줄이 또 쌓이지 않는다
    # 어제 깨운 것은 오늘 몫이 아니다
    fx2 = fx_at(tmp_path, "d", [cand("s1", uuid="u9")])
    limitwake.save_state(fx2.state, {"woken": [{"sid": "s1", "uuid": f"o{i}", "at": int(NOW - 30 * 3600 - i)}
                                               for i in range(3)]})
    assert fx2.run(conn)[0] == 1


def test_resume_quota_five_per_tick(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand(f"d{i}", live=False, issue_id=i + 1, uuid=f"u{i}") for i in range(7)])
    n, summary = fx.run(conn)
    assert len(fx.resumes) == 5 and n == 5 and "다음으로 미룸 2" in fx.notes[0][2]
    assert fx.run(conn)[0] == 2            # 다음 tick 이 남은 둘을 한다
    assert len(fx.resumes) == 7


def test_old_limit_over_7_days_skipped(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False, at=NOW - 7 * DAY - 60)])
    assert fx.run(conn) == (0, "") and fx.resumes == []


def test_missing_cwd_counts_failed_and_continues(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False, cwd=""), cand("s2", live=False, cwd="/w2", issue_id=8)])
    n, summary = fx.run(conn)
    assert n == 1 and "이어 띄움 1" in summary and "실패 1" in summary
    assert [r[0] for r in fx.resumes] == ["s2"]
    assert fx.logs[0][1].startswith("[한도 깨우기] 실패: ")


def test_cwdless_dead_sessions_do_not_hog_the_quota(conn, tmp_path):
    room()
    cs = [cand(f"x{i}", live=False, cwd="", issue_id=i + 1, uuid=f"x{i}") for i in range(6)]
    cs += [cand("ok", live=False, issue_id=50, uuid="ok")]
    fx = Fx(tmp_path, cs)
    n, _ = fx.run(conn)
    assert [r[0] for r in fx.resumes] == ["ok"] and n == 1


def test_nothing_woken_means_no_notification(conn, tmp_path):
    room()
    fx = Fx(tmp_path, [cand("s1", live=False, cwd="")])
    assert fx.run(conn) == (0, "") and fx.notes == []



# ---- 로그인 끊김(이슈 #20290, 설계서 4.3) ----------------------------------------

def login_cand(sid="g1", *, at=NOW - 3600, uuid="L1", **kw):
    c = cand(sid, at=at, uuid=uuid, **kw)
    c["hit"] = {"why": "login", "uuid": uuid, "at": iso(at)}
    return c


def test_login_wakes_after_switch(conn, tmp_path):
    room(switched_at=int(NOW - 600))                   # 끊긴 뒤(1시간 전) 로그인이 바뀌었다, 활성 행 error 없음
    fx = Fx(tmp_path, [login_cand()])
    assert fx.run(conn)[0] == 1 and [p[0] for p in fx.posts] == ["g1"]


def test_login_wakes_after_switch_even_without_room(conn, tmp_path):
    """여유 문턱은 한도 갈래만 — 로그인 갈래는 바뀌었고 error 가 없으면 깨운다(여유 없으면 한도 글로 다시 서고 한도 갈래가 맡는다)."""
    room(weekly=99, switched_at=int(NOW - 600))
    fx = Fx(tmp_path, [login_cand(), cand("lim")])
    assert fx.run(conn)[0] == 1 and [p[0] for p in fx.posts] == ["g1"]


def test_login_same_account_skips(conn, tmp_path):
    room(switched_at=int(NOW - 7200))                  # 끊기기(1시간 전) 전에 바뀐 것뿐 — 같은 계정 그대로
    picked, skipped = limitwake.pick([login_cand()], state={"woken": []}, mode="any", switched_at=int(NOW - 7200),
                                     batch_on=True, skip_jobs=set(), now=NOW)
    assert picked == [] and [w for _, w in skipped] == ["before_switch"]
    fx = Fx(tmp_path, [login_cand()])
    assert fx.run(conn) == (0, "") and fx.posts == []


def test_login_active_error_skips(conn, tmp_path):
    room(switched_at=int(NOW - 600), error=True)       # 바뀐 계정도 재로그인 표시 — 헛 깨우기
    fx = Fx(tmp_path, [login_cand()])
    assert fx.run(conn) == (0, "") and fx.posts == []
    picked, skipped = limitwake.pick([login_cand()], state={"woken": []}, mode="any", switched_at=int(NOW - 600),
                                     batch_on=True, skip_jobs=set(), now=NOW, active_error=True)
    assert picked == [] and [w for _, w in skipped] == ["login_error"]


def test_login_off_never(conn, tmp_path):
    room(switched_at=int(NOW - 600))
    setting(conn, launch__limit_wake="off")
    fx = Fx(tmp_path, [login_cand()])
    assert fx.run(conn) == (0, "") and fx.collected == 0 and fx.posts == []


def test_login_mode_any_still_needs_switch(conn, tmp_path):
    room(switched_at=0)                                # any 여도 로그인 갈래는 전환이 있어야 깨운다
    fx = Fx(tmp_path, [login_cand(), cand("lim")])
    n, _ = fx.run(conn)
    assert n == 1 and [p[0] for p in fx.posts] == ["lim"]


def test_login_text(conn, tmp_path):
    assert limitwake.LOGIN_WAKE_TEXT == limitwake.WAKE_TEXT.replace("계정 한도로 멈췄던", "로그인이 끊겨 멈췄던")
    assert "로그인이 끊겨 멈췄던" in limitwake.LOGIN_WAKE_TEXT
    room(switched_at=int(NOW - 600))
    fx = Fx(tmp_path, [login_cand(), cand("lim", at=NOW - 3600)])
    fx.run(conn)
    texts = dict(fx.posts)
    assert texts["g1"].startswith("[관제소] 로그인이 끊겨 멈췄던") and texts["lim"].startswith("[관제소] 계정 한도로 멈췄던")


def test_run_calls_card_not_notify(conn, tmp_path):
    room()
    got = []
    fx = Fx(tmp_path, [cand("s1"), cand("s2", live=False, cwd="")])
    n, summary = fx.run(conn, card=got.append)
    assert n == 1 and summary and fx.notes == []
    assert len(got) == 1
    r = got[0]
    assert {k: r[k] for k in ("woken", "live", "resume", "held", "failed", "later", "cap", "marked_live", "acct")} == {
        "woken": 1, "live": 1, "resume": 0, "held": 0, "failed": 1, "later": 0, "cap": [], "marked_live": 0, "acct": "a1"}
    assert r["failed_sids"] == ["s2"]


def test_run_card_gets_cap_only_tick(conn, tmp_path):
    """깨운 것 없이 상한만 걸린 tick 도 카드에 넘긴다(차례 2 의 「내 손이 필요」) — 알림 경로는 지금처럼 조용하다."""
    room()
    got = []
    fx = Fx(tmp_path, [cand("s1", uuid="u1")])
    limitwake.save_state(fx.state, {"woken": [{"sid": "s1", "uuid": f"o{i}", "at": int(NOW - 600 * (i + 1))}
                                              for i in range(3)]})
    assert fx.run(conn, card=got.append) == (0, "")
    assert len(got) == 1 and got[0]["cap"] == ["s1"] and got[0]["woken"] == 0
    assert fx.run(conn, card=got.append) == (0, "") and len(got) == 1      # 다음 tick 엔 같은 상한을 또 넘기지 않는다


# ---- 수집 ----------------------------------------------------------------------

LIMIT_TEXT = "You've hit your weekly limit · resets Oct 5, 2pm (Asia/Seoul)"


def limit_row(uuid="u-1", ts="2026-12-11T01:00:00.000Z"):
    r = td.answer(LIMIT_TEXT, ts=ts)
    r.update({"isApiErrorMessage": True, "error": "rate_limit", "uuid": uuid})
    return r


@pytest.fixture
def projects(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(root))

    def write(sid, rows, age=0):
        d = root / "proj"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{sid}.jsonl"
        p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        t = time.time() - age
        os.utime(p, (t, t))
        return p
    return write


def _reg(sid, bg, *, kind="bg", status="idle", sock=True):
    return {"sid": sid, "bg": bg, "status": status, "kind": kind, "sock": f"/tmp/{bg}.sock" if sock else "", "cwd": "/reg"}


def _agent(sid, bg, cwd="/ag"):
    return {"id": bg, "sid": sid, "cwd": cwd, "kind": "bg"}


def _collect(conn, *, reg=(), agents=(), runs=None, catalog=None, live=None):
    return limitwake.collect_live(
        conn, registry=lambda: list(reg), agents_all=lambda: list(agents),
        batch_runs=(lambda c, key: (runs or {}).get(key, ())), catalog=catalog or {},
        live_of=live or (lambda c, iid, only: None), now=time.time())


def _bind(conn, title, sid, bg="", created=None):
    iid = tracker.create(conn, title, size="M")
    tracker.add_session(conn, iid, "", claude_sid=sid, bg_id=bg)
    if created:
        conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (created, iid))
        conn.commit()
    return iid


def test_skip_jobs_of_reads_the_catalog_flag():
    cat = {"a": {"action": "session"}, "b": {"action": "session", "limit_wake": False},
           "c": {"action": "session", "limit_wake": True}}
    assert limitwake.skip_jobs_of(cat) == {"b"}


def test_a_dead_session_costs_no_second_look_without_another_pc(conn, projects, monkeypatch):
    """자리와 빼 두기는 다른 PC 가 있을 때만 다시 본다 — 한 PC 구성은 세션마다의 SQL 이 앞 그대로다."""
    sids = [f"{i}{i}{i}{i}{i}{i}{i}{i}-aaaa" for i in (1, 2)]
    for sid in sids:
        projects(sid, [td.user("시작"), limit_row("D")])
        _bind(conn, sid, sid, sid[:8])
    asked, real = [], limitwake.launchgate.block
    monkeypatch.setattr(limitwake.launchgate, "block", lambda c, row, **k: asked.append(k.get("skip")) or real(c, row, **k))
    got = _collect(conn, agents=[_agent(s, s[:8]) for s in sids])
    assert len(got) == 2 and asked == [("room",)] * 2
    for may in (lambda: True, lambda: (_ for _ in ()).throw(limitwake.sessguard.RegistryError("못 읽었다"))):
        monkeypatch.setattr(limitwake.sessguard, "may_block", may)
        asked.clear()
        _collect(conn, agents=[_agent(s, s[:8]) for s in sids])
        assert asked.count(None) == asked.count(("room",)) == 2


def test_collect_issue_sessions_live_and_dead(conn, projects):
    sid_l, sid_d, sid_ok = "11111111-aaaa", "22222222-bbbb", "33333333-cccc"
    projects(sid_l, [td.user("시작"), limit_row("L")])
    projects(sid_d, [td.user("시작"), limit_row("D")])
    projects(sid_ok, [td.user("시작"), td.answer("일하는 중")])
    i_l, i_d = _bind(conn, "산", sid_l, "11111111"), _bind(conn, "꺼짐", sid_d, "22222222")
    _bind(conn, "정상", sid_ok, "33333333")
    seen = []

    def live(c, iid, only):
        seen.append((iid, only))
        return {"bg": "11111111", "sid": sid_l, "sock": "/s", "status": "idle"} if iid == i_l else None
    got = {c["sid"]: c for c in _collect(conn, agents=[_agent(sid_d, "22222222", "/dead/cwd")], live=live)}
    assert set(got) == {sid_l, sid_d}
    assert got[sid_l]["kind"] == "issue" and got[sid_l]["issue_id"] == i_l and got[sid_l]["live"]["sock"] == "/s"
    assert got[sid_d]["live"] is None and got[sid_d]["cwd"] == "/dead/cwd" and got[sid_d]["issue_id"] == i_d
    assert got[sid_d]["hit"]["uuid"] == "D" and got[sid_d]["bg"] == "22222222"
    assert (i_l, {sid_l, "11111111"}) in seen



def test_collect_login_cut_session_is_a_candidate(conn, projects):
    """로그인 끊김 줄로 선 세션도 후보다 — `hit["why"] == "login"`(이슈 #20290)."""
    sid = "44444444-dddd"
    r = td.answer("Please run /login · API Error: 401", ts="2026-12-11T01:00:00.000Z")
    r.update({"isApiErrorMessage": True, "uuid": "G"})
    projects(sid, [td.user("시작"), r])
    _bind(conn, "끊김", sid, "44444444")
    got = _collect(conn, agents=[_agent(sid, "44444444")])
    assert [c["sid"] for c in got] == [sid] and got[0]["hit"]["why"] == "login" and got[0]["hit"]["uuid"] == "G"

def test_collect_skips_interactive_busy_old_and_recordless(conn, projects):
    ids = {n: f"{n}0000000-xxxx" for n in "abcde"}
    for n in "abcd":
        projects(ids[n], [td.user("시작"), limit_row(n)], age=(9 * DAY if n == "d" else 0))
    for n in "abcde":
        _bind(conn, n, ids[n], ids[n][:8])
    reg = [_reg(ids["a"], ids["a"][:8], kind="interactive"), _reg(ids["b"], ids["b"][:8], status="busy")]
    live = lambda c, iid, only: ({"bg": ids["b"][:8], "sid": ids["b"], "sock": "/s", "status": "busy"}
                                 if only & {ids["b"]} else None)                              # noqa: E731
    got = _collect(conn, reg=reg, agents=[_agent(ids["c"], ids["c"][:8])], live=live)
    assert [c["sid"] for c in got] == [ids["c"]]       # a 사람 터미널 · b 일하는 중 · d 7일 밖 · e 기록 없음


def test_collect_dead_session_without_agent_row_has_empty_cwd(conn, projects):
    projects("44444444-dd", [td.user("시작"), limit_row()])
    _bind(conn, "x", "44444444-dd", "44444444")
    (c,) = _collect(conn)
    assert c["cwd"] == "" and c["live"] is None


def test_collect_batch_sessions_use_registry_socket_and_catalog_key(conn, projects):
    sid = "55555555-ee"
    projects(sid, [td.user("시작"), limit_row("B")])
    cat = {"daily": {"action": "session"}, "cmd": {"action": "command"}, "marked": {"action": "session", "limit_wake": False}}
    got = _collect(conn, reg=[_reg(sid, "55555555")], agents=[_agent(sid, "55555555")],
                   runs={"daily": ["55555555"], "cmd": ["55555555"]}, catalog=cat)
    (c,) = got
    assert c["kind"] == "batch" and c["issue_id"] is None and c["job_key"] == "daily"
    assert c["live"] == {"bg": "55555555", "sid": sid, "sock": "/tmp/55555555.sock", "status": "idle"}
    # 꺼진 배치 세션은 레지스트리에 없고 cwd 는 agents 행에서 온다
    (c,) = _collect(conn, agents=[_agent(sid, "55555555", "/b/cwd")], runs={"daily": ["55555555"]}, catalog=cat)
    assert c["live"] is None and c["cwd"] == "/b/cwd"
    # 표지 잡이 띄운 세션은 후보로 올라와 pick 이 「표지」로 가른다
    (c,) = _collect(conn, agents=[_agent(sid, "55555555")], runs={"marked": ["55555555"]}, catalog=cat)
    assert c["job_key"] == "marked"


def test_collect_batch_launch_wins_over_issue_binding(conn, projects):
    """배치가 띄운 세션이 이슈에도 붙어 있어도 잡 표지를 피해 가지 않는다."""
    sid = "66666666-ff"
    projects(sid, [td.user("시작"), limit_row()])
    _bind(conn, "붙음", sid, "66666666")
    cat = {"push": {"action": "session", "limit_wake": False}}
    got = _collect(conn, agents=[_agent(sid, "66666666")], runs={"push": ["66666666"]}, catalog=cat)
    assert [(c["kind"], c["job_key"]) for c in got] == [("batch", "push")]


def test_collect_survives_agents_failure_for_live_sessions(conn, projects):
    sid_l, sid_d = "77777777-gg", "88888888-hh"
    projects(sid_l, [td.user("시작"), limit_row("L")])
    projects(sid_d, [td.user("시작"), limit_row("D")])
    _bind(conn, "산", sid_l, "77777777")
    _bind(conn, "꺼짐", sid_d, "88888888")

    def boom():
        raise RuntimeError("agents --all 조회 실패")
    live = lambda c, iid, only: ({"bg": "77777777", "sid": sid_l, "sock": "/s", "status": "idle"}
                                 if sid_l in only else None)                                   # noqa: E731
    got = limitwake.collect_live(conn, registry=lambda: [], agents_all=boom, batch_runs=lambda c, k: (),
                                 catalog={}, live_of=live, now=time.time())
    assert [c["sid"] for c in got] == [sid_l]          # cwd 를 못 아는 꺼진 세션은 이번엔 건너뛴다(실패로 세지 않는다)


# ---- 배치 tick 연결 ------------------------------------------------------------

def test_batch_tick_calls_limitwake_before_acct_resume():
    """한도 깨우기는 계정 여유 재개(`resume_on_acct`) 바로 앞이다 — 깨우기가 먼저 돌고, 같은 try/except·print 꼴을 쓴다."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "batch.py"), encoding="utf-8").read()
    main = src[src.index("_now_arg = sys.argv[1]"):]
    wake, acct = main.index("limit_wake(_now_arg)"), main.index("resume_on_acct(_now_arg")
    assert wake < acct
    between = main[wake:acct]
    assert "[batch] limit-wake: " in between and "[batch] limit-wake 실패" in between
    assert between.count("try:") == 1                              # 둘 사이에 다른 tick 블록이 끼지 않는다


def test_batch_limit_wake_wires_run(conn, monkeypatch, tmp_path):
    """`batch.limit_wake` 는 연결만 한다 — 상태 파일·push 표지 잡·`resume_claude` 를 `limitwake.run` 에 넘긴다."""
    import batch
    import config
    import dispatch
    seen = {}

    def fake_run(c, **kw):
        seen.update(kw)
        return 2, "요약"
    monkeypatch.setattr(limitwake, "run", fake_run)
    assert batch.limit_wake(NOW) == (2, "요약")
    assert seen["now"] == NOW and seen["state_path"] == config.LIMIT_WAKE_PATH
    assert seen["resume"] is dispatch.resume_claude
    assert seen["skip_jobs"] == limitwake.skip_jobs_of(batch.CATALOG)
    for k in ("collect", "post_live", "check_wake", "log_issue", "notify"):
        assert callable(seen[k])


def test_batch_limit_wake_check_wake_passes_resume_true(monkeypatch):
    """꺼진 세션을 이어 깨우는 것이라 `coord.check_wake` 에 `resume=True` 로 묻는다."""
    import batch
    import coord
    seen = {}
    monkeypatch.setattr(coord, "check_wake", lambda c, bg, *, resume: seen.update(bg=bg, resume=resume) or "")
    got = {}
    monkeypatch.setattr(limitwake, "run", lambda c, **kw: got.update(kw) or (0, ""))
    batch.limit_wake(NOW)
    assert got["check_wake"]("conn", "bg1") == "" and seen == {"bg": "bg1", "resume": True}


def _stopped_issue(conn, projects, n, **fields):
    sid = f"{n}0000000-yyyy"
    projects(sid, [td.user("시작"), limit_row(n)])
    iid = _bind(conn, n, sid, sid[:8])
    if fields:
        assert tracker.update(conn, iid, **fields)
    return sid


def test_collect_drops_sessions_of_done_held_or_marked_issues(conn, projects):
    """닫힌 이슈·사람이 보류한 이슈·사람이 띄울 판(표식)인 이슈의 세션은 깨우지 않는다 — 열린 이슈의 것만."""
    ok = _stopped_issue(conn, projects, "a")
    _stopped_issue(conn, projects, "b", state="done")
    _stopped_issue(conn, projects, "c", state="hold")
    _stopped_issue(conn, projects, "d", tags=tracker.NO_LAUNCH_TAG)
    agents = [_agent(f"{n}0000000-yyyy", f"{n}0000000") for n in "abcd"]
    got = _collect(conn, agents=agents)
    assert [c["sid"] for c in got] == [ok]


def test_collect_drops_live_sessions_of_closed_issue_too(conn, projects):
    sid = _stopped_issue(conn, projects, "e", state="done")
    live = lambda c, iid, only: {"bg": sid[:8], "sid": sid, "sock": "/s", "status": "idle"}   # noqa: E731
    assert _collect(conn, live=live) == []


def test_collect_batch_sessions_ignore_issue_state(conn, projects):
    """배치 세션은 이슈가 없다 — 이슈 상태 걸러내기는 이슈 세션만 건드린다."""
    sid = "f0000000-yyyy"
    projects(sid, [td.user("시작"), limit_row("f")])
    cat = {"plain": {"action": "session"}}
    got = _collect(conn, agents=[_agent(sid, "f0000000")], catalog=cat, runs={"plain": ["f0000000"]})
    assert [c["kind"] for c in got] == ["batch"]


# ---- 최종 리뷰 고침(I2·I3·M1) --------------------------------------------------

def test_collect_skips_session_superseded_by_newer_issue_session(conn, projects):
    """이슈에 더 새 세션(발사·붙임 묶음)이 있으면 옛 세션은 깨우지 않는다 — 산 세션이든 꺼진 세션이든(최종 리뷰 I2)."""
    old, new = "a1000000-zzzz", "b1000000-zzzz"
    projects(old, [td.user("시작"), limit_row("old")])
    projects(new, [td.user("시작"), td.answer("마쳤다")])
    iid = _bind(conn, "넘겨받음", old, old[:8])
    tracker.add_session(conn, iid, "", claude_sid=new, bg_id=new[:8])
    agents = [_agent(old, old[:8]), _agent(new, new[:8])]
    assert _collect(conn, agents=agents) == []
    live = lambda c, iid, only: ({"bg": old[:8], "sid": old, "sock": "/s", "status": "idle"}          # noqa: E731
                                 if old in only else None)
    assert _collect(conn, agents=agents, live=live) == []


def test_collect_newest_session_of_issue_still_wakes(conn, projects):
    """새 세션이 한도로 섰으면 그것은 깨운다 — 옛 세션만 빠진다."""
    old, new = "a2000000-zzzz", "b2000000-zzzz"
    projects(old, [td.user("시작"), limit_row("old")])
    projects(new, [td.user("시작"), limit_row("new")])
    iid = _bind(conn, "새 세션도 섬", old, old[:8])
    tracker.add_session(conn, iid, "", claude_sid=new, bg_id=new[:8])
    got = _collect(conn, agents=[_agent(old, old[:8]), _agent(new, new[:8])])
    assert [c["sid"] for c in got] == [new]


def test_collect_reads_no_transcript_for_filtered_issue_sessions(conn, projects, monkeypatch):
    """닫힌·보류·표식 이슈와 넘겨받은 옛 세션은 기록(꼬리 512KB)을 읽기 전에 거른다(최종 리뷰 I3)."""
    import transcript
    read = []
    real = transcript.tail_rows

    def counting(path, *a, **k):
        read.append(os.path.basename(str(path)))
        return real(path, *a, **k)
    monkeypatch.setattr(transcript, "tail_rows", counting)
    ok = _stopped_issue(conn, projects, "a")
    _stopped_issue(conn, projects, "b", state="done")
    _stopped_issue(conn, projects, "c", state="hold")
    _stopped_issue(conn, projects, "d", tags=tracker.NO_LAUNCH_TAG)
    old, new = "e0000000-yyyy", "f0000000-yyyy"
    projects(old, [td.user("시작"), limit_row("e")])
    projects(new, [td.user("시작"), td.answer("마쳤다")])
    iid = _bind(conn, "넘겨받음", old, old[:8])
    tracker.add_session(conn, iid, "", claude_sid=new, bg_id=new[:8])
    agents = [_agent(f"{n}0000000-yyyy", f"{n}0000000") for n in "abcdef"]
    got = _collect(conn, agents=agents)
    assert [c["sid"] for c in got] == [ok]
    assert sorted(read) == sorted([f"{ok}.jsonl", f"{new}.jsonl"])


def test_collect_does_not_call_agents_when_registry_answers(conn, projects):
    """산 세션만 있고 등록부가 답하면 `agents --all` 을 부르지 않는다(최종 리뷰 I3 — tick 마다 서브프로세스 하나)."""
    sid = "c3000000-zzzz"
    projects(sid, [td.user("시작"), limit_row("L")])
    _bind(conn, "산", sid, sid[:8])
    calls = []

    def agents():
        calls.append(1)
        return []
    live = lambda c, iid, only: {"bg": sid[:8], "sid": sid, "sock": "/s", "status": "idle"}   # noqa: E731
    got = limitwake.collect_live(conn, registry=lambda: [_reg(sid, sid[:8])], agents_all=agents,
                                 batch_runs=lambda c, k: (), catalog={}, live_of=live, now=time.time())
    assert [c["sid"] for c in got] == [sid] and calls == []


def test_session_limit_not_woken_when_five_hour_use_unknown(conn, tmp_path):
    """5시간 사용을 모르면(옛 꼴 스냅숏) 5시간 한도로 선 세션은 깨우지 않는다 — 주간 한도로 선 것만(최종 리뷰 M1)."""
    room(session=None)
    weekly = cand("s1")
    five = cand("s2")
    five["hit"] = dict(five["hit"], window="session")
    fx = Fx(tmp_path, [weekly, five])
    assert fx.run(conn)[0] == 1
    assert [s for s, _ in fx.posts] == ["s1"]
    room(session=30)                                     # 5시간을 알면 둘 다
    fx2 = fx_at(tmp_path, "b", [weekly, five])
    assert fx2.run(conn)[0] == 2


def test_collect_moved_session_belongs_to_its_newest_issue_even_when_closed(conn, projects):
    """세션이 열린 이슈에서 닫힌 이슈로 옮겨 갔으면 깨우지 않는다 — 거르기를 기록 읽기 앞으로 당겨도 「가장 새 이슈 행」이 이긴다."""
    sid = "d4000000-zzzz"
    projects(sid, [td.user("시작"), limit_row("m")])
    _bind(conn, "옛 이슈(열림)", sid, sid[:8], created="2026-12-10T09:00:00")
    iid = tracker.create(conn, "새 이슈(닫힘)", size="M")
    tracker.add_session(conn, iid, "", claude_sid=sid, bg_id=sid[:8])
    assert tracker.update(conn, iid, state="done")
    assert _collect(conn, agents=[_agent(sid, sid[:8])]) == []

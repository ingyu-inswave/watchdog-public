"""이슈 스카이라인 모형(`skyline_model.py`, 이슈 #20328 판 2) — 기준선·병목·머리 수·문제 차례·되돌이 낱말·빈 화면.

시각은 모두 `NOW` 에서 뺀 분이다(픽스처 절대 날짜 금지). 진짜 표(`tracker.connect`)에 줄을 넣고 `build` 를 부른다."""
import datetime as dt

import pytest

import issuestage
import skyline_model as sm
import tracker

NOW = dt.datetime.now().replace(microsecond=0)
FMT = "%Y-%m-%dT%H:%M:%S"


def ago(minutes):
    return (NOW - dt.timedelta(minutes=minutes)).strftime(FMT)


@pytest.fixture
def c(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    yield conn
    conn.close()


def issue(c, tags="", state="doing", done_ago=None, title="x"):
    cur = c.execute("INSERT INTO issue(title, body, state, tags, created, updated, done_at) VALUES(?,?,?,?,?,?,?)",
                    (title, "", state, tags, ago(100000), ago(100000), ago(done_ago) if done_ago is not None else None))
    c.commit()
    return cur.lastrowid


def stage(c, iid, ago_min, to, frm=None, kind="stage", acc="rec"):
    """단계 줄 하나. `frm=None` 이면 첫 줄, `frm == to` 면 되돌이 줄."""
    c.execute("INSERT INTO issue_stage_log(issue_id, at, from_stage, to_stage, kind, acc, by, noted) VALUES(?,?,?,?,?,?,?,?)",
              (iid, ago(ago_min), frm, to, kind, acc, "test", ago(ago_min)))
    c.commit()


def closed(c, chain, done_ago=60):
    """닫힌 이슈 하나 — chain = [(단계, 그 단계에 머문 분)…], 마지막 단계 뒤는 끝남. 닫힘은 done_ago 분 전."""
    iid = issue(c, state="done", done_ago=done_ago)
    t = done_ago + sum(m for _s, m in chain)
    prev = None
    for st, m in chain:
        stage(c, iid, t, st, prev)
        prev, t = st, t - m
    stage(c, iid, done_ago, issuestage.ENDED, prev)
    return iid


def doing(c, cur_stage, in_min, tags=""):
    """진행 이슈 하나 — 지금 단계에 in_min 분 전에 들어왔다."""
    iid = issue(c, tags=tags)
    if cur_stage:
        stage(c, iid, in_min, cur_stage, "설계" if cur_stage != "설계" else None)
    return iid


def build(c, live=(), **kw):
    return sm.build(c, NOW, set(live), **kw)


def by_k(m):
    return {s["k"]: s for s in m["stages"]}


# ── 기준선 ──────────────────────────────────────────────────────────
def test_pct_is_nearest_rank_and_empty_is_none():
    assert sm.pct([], 0.85) is None
    assert sm.pct([5], 0.85) == 5
    assert sm.pct([100, 10, 40, 20, 30], 0.85) == 40       # round(0.85 * 4) = 3 번째
    assert sm.pct([100, 10, 40, 20, 30], 0.95) == 100
    assert sm.pct([100, 10, 40, 20, 30], 0.75) == 40


def test_baseline_is_percentile_of_closed_dwell_per_stage(c):
    for d in (10, 20, 30, 40, 100):
        closed(c, [("구현", d), ("머지", d * 2)])
    m = build(c)
    st = by_k(m)
    assert st["구현"]["base"] == 40 and st["머지"]["base"] == 80      # 85% 백분위
    assert st["설계"]["base"] is None and st["구현"]["base_txt"] == "40분"
    assert by_k(build(c, base_pct=95))["구현"]["base"] == 100
    assert by_k(build(c, base_pct=75))["구현"]["base"] == 40


def test_baseline_counts_only_issues_closed_within_base_days(c):
    closed(c, [("구현", 500)], done_ago=60)
    closed(c, [("구현", 5)], done_ago=3 * 1440)
    assert by_k(build(c, base_days=2))["구현"]["base"] == 500       # 3일 전 닫힘은 2일 창 밖
    assert by_k(build(c, base_days=7))["구현"]["base"] == 500       # 두 값의 85% 백분위(가까운 순위)
    assert sorted(sm.dwell_spans(c, NOW - dt.timedelta(days=7))["구현"]) == [5, 500]


def test_baseline_last_stage_ends_at_close_not_at_an_ended_line(c):
    """닫힘이 단계를 끝남으로 안 바꾼 이슈(리뷰 Important 2) — 마지막 단계(쓸 수 있음)는 닫힌 때에서 끝나 기준선에 든다. 닫힌 뒤에 든
    단계는 음수라 빠지고, 끝남 줄이 있는 이슈는 종전대로 끝남 줄에서 끊긴다."""
    a = issue(c, state="done", done_ago=60)
    stage(c, a, 360, "구현")
    stage(c, a, 300, issuestage.USABLE, "구현")       # 쓸 수 있음 240분 머물고 닫힘(끝남 줄 없음)
    b = issue(c, state="done", done_ago=60)
    stage(c, b, 200, "머지")
    stage(c, b, 30, issuestage.USABLE, "머지")        # 닫힌 뒤에 쓸 수 있음 — 빠진다
    closed(c, [(issuestage.USABLE, 90)])
    sp = sm.dwell_spans(c, NOW - dt.timedelta(days=7))
    assert sorted(sp[issuestage.USABLE]) == [90, 240]
    assert sp["구현"] == [60] and sp["머지"] == [170]


def test_baseline_ignores_no_stage_issues(c):
    iid = closed(c, [("구현", 900)])
    c.execute("UPDATE issue SET tags = ? WHERE id = ?", (issuestage.FIELD_TAG, iid))
    c.commit()
    assert sm.dwell_spans(c, NOW - dt.timedelta(days=14))["구현"] == []


def test_over_is_dwell_past_baseline_and_rounded_text(c):
    for d in (60, 60, 60):
        closed(c, [("구현", d)])
    a = doing(c, "구현", 61)
    b = doing(c, "구현", 59)
    m = build(c)
    assert m["issues"][str(a)]["over"] is True and m["issues"][str(b)]["over"] is False
    assert by_k(m)["구현"]["over"] == 1
    assert sm.dur_round(47) == "47분" and sm.dur_round(21 * 60) == "21시간" and sm.dur_round(3 * 1440) == "3일"


# ── 병목 ────────────────────────────────────────────────────────────
def test_usable_stage_is_excluded_from_bottleneck(c):
    for _ in range(3):
        closed(c, [(issuestage.USABLE, 10), ("구현", 30)])
    for _ in range(3):
        doing(c, issuestage.USABLE, 500)           # 쓸 수 있음 3건이 기준선 넘음
    impl = doing(c, "구현", 500)
    m = build(c)
    assert by_k(m)[issuestage.USABLE]["over"] == 3 and by_k(m)["구현"]["over"] == 1
    assert m["bottleneck"] == "구현"
    assert [s["k"] for s in m["stages"] if s["bn"]] == ["구현"]
    assert str(impl) in m["issues"]


def test_only_usable_over_means_no_bottleneck(c):
    closed(c, [(issuestage.USABLE, 10)])
    doing(c, issuestage.USABLE, 500)
    m = build(c)
    assert by_k(m)[issuestage.USABLE]["over"] == 1
    assert m["bottleneck"] is None and not any(s["bn"] for s in m["stages"])


def test_bottleneck_prefers_more_over_then_more_buildings(c):
    for st in ("설계", "구현"):
        closed(c, [(st, 10)])
    doing(c, "설계", 500)
    doing(c, "구현", 500)
    doing(c, "구현", 600)
    assert build(c)["bottleneck"] == "구현"


# ── 머리 수 ─────────────────────────────────────────────────────────
def test_head_counts_session_wait_idle_and_repos(c):
    s1 = doing(c, "구현", 10, "repo:edge")
    s2 = doing(c, "머지", 10, "repo:edge,wait:x")      # 산 세션이 앞 갈래 — 기다림 태그가 있어도 일하는 중
    doing(c, "구현", 10, "repo:claude,hold:x")
    w2 = doing(c, "설계", 10)
    c.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?,?,?,?)", (w2, 1, "d", ago(5)))
    w3 = doing(c, "설계", 10, "repo:edge")
    c.execute("UPDATE issue SET resv_at = ? WHERE id = ?", (ago(-30), w3))
    doing(c, "구현", 10, "repo:edge")
    doing(c, None, 0)
    issue(c, state="open")                           # 열린(진행 아님) 이슈는 머리에 안 센다
    c.commit()
    h = build(c, live={s1, s2})["head"]
    assert h["total"] == 7 and h["session"] == 2 and h["wait"] == 3 and h["idle"] == 2
    assert h["session"] + h["wait"] + h["idle"] == h["total"]
    assert dict(h["repos"]) == {"edge": 4, "claude": 1, "기타": 2}
    assert [r[0] for r in h["repos"]] == ["edge", "기타", "claude"]          # 많은 차례
    assert h["sess_known"] is True
    assert sm._waits(["wait:a"], None, None, False) == "태그"


def test_waits_reason_order():
    assert sm._waits([], "x", "y", True) == "예약"
    assert sm._waits([], None, "y", True) == "기다림 표식"
    assert sm._waits([], None, None, True) == "열린 결정"
    assert sm._waits([], None, None, False) == ""


def test_live_none_means_unknown_and_nobody_is_working(c):
    iid = doing(c, "구현", 10)
    m = sm.build(c, NOW, None)
    assert m["head"]["sess_known"] is False and m["head"]["session"] == 0 and m["head"]["idle"] == 1
    assert m["issues"][str(iid)]["grp"] == "idle"


def test_start_column_counts_not_yet_and_new(c):
    a = issue(c, state="open")
    stage(c, a, 10, issuestage.NOT_YET)
    issue(c, state="open")                                     # 기록 없음 = 시작 전
    issue(c, state="open", tags=issuestage.FIELD_TAG)          # 단계 없는 이슈는 뺀다
    r = issue(c, state="open")                                 # 다시 연 이슈 — 기록이 쓸 수 있음이어도 상태가 열림이면 시작 전
    stage(c, r, 30, issuestage.USABLE)
    c.execute("UPDATE issue SET created = ? WHERE id = ?", (ago(10), a))
    c.commit()
    s = build(c)["start"]
    assert s["n"] == 3 and s["new"] == 1


# ── 문제 표지 ───────────────────────────────────────────────────────
def _red(c, iid):
    c.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES(?,?,?,?,?)",
              (iid, "b", "failed", ago(5), ago(5)))


def _me(c, iid):
    c.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?,?,?,?)", (iid, 1, "d", ago(5)))


def _limit(c, iid):
    c.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", (iid, ago(5), "[계정 여유 대기] 한도"))


def _conflict(c, iid):
    c.execute("INSERT INTO session_event(at, kind, issue_id) VALUES(?,?,?)", (ago(5), "conflict_merge_wait", iid))


def test_problem_shape_priority_red_me_limit_conflict(c):
    ids = {}
    for name, makers in {"red": (_red, _me, _limit, _conflict), "me": (_me, _limit, _conflict), "limit": (_limit, _conflict),
                         "conflict": (_conflict,)}.items():
        ids[name] = doing(c, "구현", 30)
        for f in makers:
            f(c, ids[name])
    clean = doing(c, "구현", 30)
    c.commit()
    m = build(c)
    for name, iid in ids.items():
        assert m["issues"][str(iid)]["prob"] == name, name
    assert m["issues"][str(clean)]["prob"] is None
    assert sm.PROBS == ("red", "me", "limit", "conflict")
    assert m["probs"]["red"] == [ids["red"]] and m["probs"]["conflict"] == [ids["conflict"]]


def test_problem_clears_when_latest_state_changed(c):
    a = doing(c, "구현", 30)
    c.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES(?,?,?,?,?)", (a, "b", "failed", ago(9), ago(9)))
    c.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES(?,?,?,?,?)", (a, "b", "merged", ago(3), ago(3)))
    c.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", (a, ago(9), "[계정 여유 대기] x"))
    c.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", (a, ago(3), "[계정 여유 재개] x"))
    c.execute("INSERT INTO session_event(at, kind, issue_id) VALUES(?,?,?)", (ago(9), "conflict_merge_wait", a))
    c.execute("INSERT INTO session_event(at, kind, issue_id) VALUES(?,?,?)", (ago(3), "self_merge_woken", a))
    c.commit()
    assert build(c)["issues"][str(a)]["prob"] is None


def test_next_word_follows_problem_then_group():
    assert sm.next_word("idle", "me", "") == "답하기"
    assert sm.next_word("session", "red", "") == "머지 큐 보기" == sm.next_word("wait", "conflict", "")
    assert sm.next_word("session", "limit", "") == "계정 보기"
    assert sm.next_word("idle", None, "") == "다시 띄우거나 닫기"
    assert sm.next_word("wait", None, "태그") == "기다림 까닭: 태그"
    assert sm.next_word("session", None, "") == "세션 보기"


# ── 되돌이 낱말 ─────────────────────────────────────────────────────
def test_loop_words_only_implementation_says_pan():
    c3 = {"merged": 2, "red": 1, "reopen": 1}
    assert sm.loop_words("구현", c3) == [("p", "판 다녀옴 2회"), ("r", "판 빨강 1회"), ("p", "다시 엶 1회")]
    for k in ("설계", "머지", "내보내기", issuestage.USABLE):
        words = [w for _f, w in sm.loop_words(k, c3)]
        assert words == ["착지 2회", "빨강 1회", "다시 엶 1회"], k
        assert not any("판" in w for w in words)
    assert sm.loop_words("구현", None) == [] and sm.loop_words("머지", {"red": 0, "merged": 0, "reopen": 0}) == []


def test_build_loops_count_window_and_merged_loop_is_neutral(c):
    a = doing(c, "머지", 30)
    stage(c, a, 20, "머지", "머지", kind="merged")
    stage(c, a, 15, "머지", "머지", kind="merged")
    stage(c, a, 10, "구현", "구현", kind="red")
    stage(c, a, 2000, "머지", "머지", kind="red")        # 창(24시간) 밖
    m = build(c)
    assert [w for _f, w in by_k(m)["머지"]["loops"]] == ["착지 2회"]
    assert [w for _f, w in by_k(m)["구현"]["loops"]] == ["판 빨강 1회"]
    assert by_k(m)["설계"]["loops"] == []
    assert m["issues"][str(a)]["red_n"] == 1


# ── 칸·차례·단계 밖·축 ──────────────────────────────────────────────
def test_lane_of_and_off_lane(c):
    assert sm.lane_of("구현 2/4판") == "구현" and sm.lane_of(issuestage.ENDED) == issuestage.USABLE
    assert sm.lane_of(issuestage.NOT_YET) is None and sm.lane_of(issuestage.UNKNOWN) is None and sm.lane_of("") is None
    a = doing(c, None, 0)                       # 기록 없음
    b = doing(c, issuestage.UNKNOWN, 5)
    d = doing(c, "구현", 5)
    m = build(c)
    assert sorted(m["off"]) == sorted([a, b]) and m["issues"][str(d)]["lane"] == "구현"
    assert m["issues"][str(a)]["stage"] == "단계 없음" and m["issues"][str(a)]["dwell"] is None
    assert m["issues"][str(a)]["since"] is None and m["issues"][str(d)]["since"] == ago(5)      # 들어온 때(재생 맞춤의 정답)
    assert sm.is_start("open", []) and not sm.is_start("doing", []) and not sm.is_start("open", [issuestage.FIELD_TAG])


def test_stage_ids_are_oldest_first_and_approx_flag(c):
    young = doing(c, "구현", 10)
    old = doing(c, "구현", 900)
    guessed = doing(c, "구현", 5)
    c.execute("UPDATE issue_stage_log SET acc = 'est' WHERE issue_id = ?", (guessed,))
    c.commit()
    m = build(c)
    assert by_k(m)["구현"]["ids"] == [old, young, guessed]
    assert m["issues"][str(guessed)]["approx"] is True and m["issues"][str(old)]["approx"] is False


def test_axis_top_picks_first_tick_that_fits():
    assert sm.axis_top(0) == 1440 and sm.axis_top(1440) == 1440 and sm.axis_top(1441) == 10080
    assert sm.axis_top(10 ** 9) == sm.AXIS_TOPS[-1]


def test_axis_grows_with_oldest_building(c):
    doing(c, "구현", 3 * 1440)
    ax = build(c)["axis"]
    assert ax["hi"] == 10080 and ax["lo"] == 5
    assert [t[0] for t in ax["ticks"]] == [5, 60, 1440, 10080]


# ── 빈 화면 ─────────────────────────────────────────────────────────
def test_empty_state(c):
    m = build(c)
    assert m["head"]["total"] == 0 and m["head"]["repos"] == [] and m["head"]["sess_known"] is True
    assert [s["k"] for s in m["stages"]] == list(sm.COLS)
    assert all(s["n"] == 0 and s["ids"] == [] and s["base"] is None and not s["bn"] for s in m["stages"])
    assert m["bottleneck"] is None and m["issues"] == {} and m["off"] == []
    assert m["start"] == {"n": 0, "new": 0}
    assert m["axis"]["hi"] == 1440 and m["probs"] == {k: [] for k in sm.PROBS}
    assert m["now"] == NOW.strftime(FMT) and m["win_h"] == 24

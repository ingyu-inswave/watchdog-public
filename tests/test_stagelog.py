"""stagelog — 단계 바뀜 기록 표와 일꾼(이슈 #20328 덩어리 ①, 설계서 2.2~2.6).

시각은 오늘 기준 상대 값이다(픽스처 절대 날짜 금지). 일꾼은 `now` 를 받아 시계를 안 읽는다."""
import datetime as dt

import stagelog
import tracker

NOW = dt.datetime.now().replace(microsecond=0)


def t(minutes):
    """NOW 에서 분 뒤의 시각 글."""
    return (NOW + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")


def _conn(tmp_path):
    return tracker.connect(str(tmp_path / "t.db"))


def _issue(c, created, tags="", done_at=None, state="doing", body=""):
    cur = c.execute("INSERT INTO issue(title, body, state, tags, created, updated, done_at) VALUES(?,?,?,?,?,?,?)",
                    ("x", body, state, tags, created, created, done_at))
    c.commit()
    return cur.lastrowid


def _ev(c, iid, at, kind, detail=""):
    cur = c.execute("INSERT INTO session_event(at, kind, issue_id, detail) VALUES(?,?,?,?)", (at, kind, iid, detail))
    c.commit()
    return cur.lastrowid


def _log(c, iid, at, text):
    cur = c.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", (iid, at, text))
    c.commit()
    return cur.lastrowid


def _mr(c, iid, created, state="waiting", updated=None, finished_at=None, pan=0):
    cur = c.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated, pan) VALUES(?,?,?,?,?,?)",
                    (iid, "b", state, created, updated or created, pan))
    if finished_at:
        c.execute("INSERT INTO merge_progress(mr_id, finished_at, updated) VALUES(?,?,?)", (cur.lastrowid, finished_at,
                                                                                            finished_at))
    c.commit()
    return cur.lastrowid


def _rows(c, iid=None):
    q = "SELECT * FROM issue_stage_log" + (" WHERE issue_id=?" if iid else "") + " ORDER BY at, id"
    return [dict(r) for r in c.execute(q, (iid,) if iid else ())]


def _observe(c, staged, now):
    n = stagelog.observe(c, staged, now)
    c.commit()
    return n


def _scan(c, now):
    n = stagelog.scan_loops(c, now)
    c.commit()
    return n


def test_table_and_indexes(tmp_path):
    c = _conn(tmp_path)
    cols = [r["name"] for r in c.execute("PRAGMA table_info(issue_stage_log)")]
    assert cols == ["id", "issue_id", "at", "from_stage", "to_stage", "kind", "ref", "acc", "pans_left", "by", "noted"]
    idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='issue_stage_log'")}
    assert {"idx_stage_log_issue", "idx_stage_log_at", "idx_stage_log_ref"} <= idx


def test_first_row_then_same_stage_writes_nothing(tmp_path):
    """첫 줄은 from NULL, 까닭은 만듦(기록·만든 시각). 같은 단계면 다시 안 쓴다."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    assert _observe(c, {iid: ("시작 전", None)}, t(0)) == 1
    assert _observe(c, {iid: ("시작 전", None)}, t(1)) == 0
    (r,) = _rows(c)
    assert (r["from_stage"], r["to_stage"], r["kind"], r["ref"], r["acc"], r["at"], r["by"]) == \
        (None, "시작 전", "create", f"issue:{iid}", "rec", t(-60), "sweep")


def test_change_takes_cause_event(tmp_path):
    """바뀌면 마지막 줄 뒤 사건 중 뒤 단계가 맞는 가장 늦은 것 — 머지 등록이면 `mr`·`merge_request:<id>`·기록·그 시각."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _observe(c, {iid: ("시작 전", None)}, t(-50))
    _ev(c, iid, t(-40), "launch")
    rid = _mr(c, iid, t(-10))
    assert _observe(c, {iid: ("머지", None)}, t(0)) == 1
    r = _rows(c)[-1]
    assert (r["from_stage"], r["to_stage"], r["kind"], r["ref"], r["acc"], r["at"]) == \
        ("시작 전", "머지", "mr", f"merge_request:{rid}", "rec", t(-10))


def test_launch_cause_is_approx(tmp_path):
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _observe(c, {iid: ("시작 전", None)}, t(-50))
    sid = _ev(c, iid, t(-40), "auto_launch")
    _observe(c, {iid: ("설계", None)}, t(0))
    r = _rows(c)[-1]
    assert (r["kind"], r["ref"], r["acc"], r["at"]) == ("launch", f"session_event:{sid}", "approx", t(-40))


def test_no_cause_is_snap(tmp_path):
    """까닭 사건이 없으면 `snap` — at 은 센 시각, 추정, ref 없음."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _observe(c, {iid: ("시작 전", None)}, t(-50))
    _observe(c, {iid: ("단계 모름", None)}, t(0))
    r = _rows(c)[-1]
    assert (r["kind"], r["ref"], r["acc"], r["at"], r["from_stage"]) == ("snap", None, "approx", t(0), "시작 전")


def test_used_cause_not_picked_twice(tmp_path):
    """이미 까닭으로 쓴 사건은 다시 고르지 않는다 — 머지 → 구현 → 머지 에 새 등록이 없으면 두 번째는 snap."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _mr(c, iid, t(-30))
    _observe(c, {iid: ("머지", None)}, t(-20))
    _observe(c, {iid: ("구현", None)}, t(-10))
    _observe(c, {iid: ("머지", None)}, t(0))
    assert [r["kind"] for r in _rows(c)] == ["mr", "snap", "snap"]


def test_pans_left_written(tmp_path):
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _observe(c, {iid: ("구현", 2)}, t(0))
    assert _rows(c)[-1]["pans_left"] == 2


def test_red_loop_row_waits_for_lag_and_is_written_once(tmp_path):
    """단계가 그대로인 빨강은 되돌이 줄(from = to). `LAG_S` 안의 사건은 아직 안 쓰고, 두 번 돌아도 한 줄."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _mr(c, iid, t(-30), state="failed")
    _observe(c, {iid: ("머지", None)}, t(-20))
    lid = _log(c, iid, t(-1), "[머지 실패] 큐 1 · 게이트 빨강")
    assert _scan(c, t(0)) == 0                          # 1분 전 — 늦춤(2분) 안
    assert _scan(c, t(3)) == 1
    assert _scan(c, t(4)) == 0
    r = _rows(c)[-1]
    assert (r["from_stage"], r["to_stage"], r["kind"], r["ref"], r["acc"], r["at"]) == \
        ("머지", "머지", "red", f"issue_log:{lid}", "rec", t(-1))


def test_red_used_as_cause_is_not_loop(tmp_path):
    """빨강이 단계 바뀜의 까닭으로 쓰였으면 되돌이 줄을 따로 안 쓴다(유일 색인)."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-60))
    _observe(c, {iid: ("구현", None)}, t(-50))
    _log(c, iid, t(-10), "[머지 실패] 큐 1")
    _observe(c, {iid: ("머지", None)}, t(-9))
    assert _rows(c)[-1]["kind"] == "red"
    assert _scan(c, t(0)) == 0
    assert len(_rows(c)) == 2


def test_merged_and_reopen_loops(tmp_path):
    """다음 판 착지(merge_progress.finished_at)와 다시 엶도 단계 그대로면 되돌이 줄. 첫 줄 앞 사건은 건너뛴다."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-120))
    other = _issue(c, t(-120))
    _mr(c, other, t(-100), state="merged", finished_at=t(-90))      # 줄이 하나도 없는 이슈 — 건너뜀
    _observe(c, {iid: ("구현", 2)}, t(-60))
    rid = _mr(c, iid, t(-40), state="merged", finished_at=t(-30), pan=1)
    sid = _ev(c, iid, t(-20), "reopen")
    assert _scan(c, t(0)) == 2
    got = [(r["kind"], r["ref"], r["from_stage"], r["to_stage"], r["acc"], r["pans_left"]) for r in _rows(c, iid)[1:]]
    assert got == [("merged", f"merge_request:{rid}", "구현", "구현", "rec", 2),
                   ("reopen", f"session_event:{sid}", "구현", "구현", "approx", 2)]
    assert _rows(c, other) == []
    assert _scan(c, t(1)) == 0


def test_readers(tmp_path):
    """`current` 는 들어온 줄(되돌이 줄은 들어온 때를 안 바꾼다), `window` 는 처음 상태와 뒤 줄, `loop_counts` 는 되돌이 수."""
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    b = _issue(c, t(-300))
    _observe(c, {a: ("시작 전", None), b: ("시작 전", None)}, t(-290))
    _mr(c, a, t(-100), state="failed")
    _observe(c, {a: ("머지", None)}, t(-90))
    _log(c, a, t(-50), "[머지 실패] 큐 1")
    _scan(c, t(0))
    cur = stagelog.current(c)
    assert cur[a] == {"stage": "머지", "at": t(-100), "acc": "rec", "kind": "mr"}
    assert cur[b]["stage"] == "시작 전"
    assert set(stagelog.current(c, [b])) == {b}
    assert stagelog.current(c, before=t(-95))[a]["at"] == t(-100)          # 창 시작 앞 들어온 때 — 뒤 줄은 안 본다
    assert stagelog.current(c, before=t(-200))[a]["stage"] == "시작 전"
    first, after = stagelog.window(c, t(-95))
    assert (first[a]["to_stage"], first[a]["kind"]) == ("머지", "mr") and "rn" not in first[a]
    assert first[b]["to_stage"] == "시작 전"
    assert [(r["kind"], r["at"]) for r in after] == [("red", t(-50))]
    first, after = stagelog.window(c, t(-200))
    assert first[a]["kind"] == "create" and [r["kind"] for r in after] == ["mr", "red"]
    assert stagelog.loop_counts(c, t(-95)) == {"머지": {"red": 1, "merged": 0, "reopen": 0}}
    assert stagelog.loop_counts(c, t(-10)) == {}


def test_backfill_once_and_reconcile_at_last_source_event(tmp_path):
    """복원은 한 번만(두 번째 0). 굴린 끝 단계가 센 단계와 다르면 맞춤 줄 — at 은 그 이슈 마지막 원천 사건 시각."""
    c = _conn(tmp_path)
    a = _issue(c, t(-3000))
    _ev(c, a, t(-2900), "launch")
    _ev(c, a, t(-2800), "report")                                   # 마지막 원천 사건(세션 섬)
    old = _issue(c, t(-60 * 24 * 40), state="done", done_at=t(-60 * 24 * 35))   # 창 앞에 닫힘 — 안 굴린다
    tagged = _issue(c, t(-100), tags="기술지원")                     # 단계 열 없음 — 안 굴린다
    n = stagelog.backfill(c, t(0), {a: ("단계 모름", None)})
    c.commit()
    rows = _rows(c)
    assert {r["issue_id"] for r in rows} == {a}
    assert [(r["from_stage"], r["to_stage"], r["kind"], r["by"], r["acc"]) for r in rows] == [
        (None, "시작 전", "create", "backfill", "approx"), ("시작 전", "설계", "launch", "backfill", "approx"),
        ("설계", "단계 모름", "snap", "backfill", "approx")]
    assert rows[-1]["at"] == t(-2800)
    assert n == 3
    assert tracker.setting_get(c, stagelog.DONE_KEY) == f"{t(0)} 3"
    assert stagelog.backfill(c, t(1), {a: ("단계 모름", None)}) == 0
    assert old and tagged


def test_backfill_sets_cursors_so_old_red_is_not_rescanned(tmp_path):
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    _mr(c, a, t(-200), state="failed")
    _log(c, a, t(-190), "[머지 실패] 큐 1")
    stagelog.backfill(c, t(-100), {})
    c.commit()
    before = len(_rows(c))
    assert [r["kind"] for r in _rows(c)] == ["create", "mr", "red"]   # 빨강 되돌이는 복원이 적었다
    assert _scan(c, t(0)) == 0
    assert len(_rows(c)) == before


def test_sweep_backfills_once_then_observes(tmp_path, monkeypatch):
    """일꾼 회차 — 단계 세기를 대역으로 갈아 잰다. 첫 회차는 복원, 둘째 회차는 복원 0."""
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    staged = {a: ("시작 전", None)}
    monkeypatch.setattr(stagelog, "_staged", lambda conn, now=None: staged)
    got = stagelog.sweep(c, t(0))
    assert got == {"backfill": 1, "observe": 0, "loops": 0}
    _ev(c, a, t(1), "launch")
    staged[a] = ("설계", None)
    got = stagelog.sweep(c, t(2))
    assert got == {"backfill": 0, "observe": 1, "loops": 0}
    assert not c.in_transaction
    assert [r["by"] for r in _rows(c)] == ["backfill", "sweep"]


def test_sweep_rolls_back_on_error(tmp_path, monkeypatch):
    c = _conn(tmp_path)
    a = _issue(c, t(-300))

    def boom(conn, now, **kw):
        raise RuntimeError("x")
    monkeypatch.setattr(stagelog, "scan_loops", boom)
    try:
        stagelog.sweep(c, t(0), staged={a: ("시작 전", None)})
    except RuntimeError:
        pass
    assert _rows(c) == []
    assert tracker.setting_get(c, stagelog.DONE_KEY) == ""


def test_pans_left_from_facts():
    import pan_ledger
    pans = [pan_ledger.Pan(1, 3, "a", state="끝남"), pan_ledger.Pan(2, 3, "b", state="진행"),
            pan_ledger.Pan(3, 3, "c", state="안 함")]
    assert stagelog._pans_left({"pans": pans, "reqs": []}) == 1
    assert stagelog._pans_left({"pans": pans, "reqs": [{"state": "merged", "pan": 2}]}) == 0
    assert stagelog._pans_left({"pans": None}) is None


def test_dry_run_prints_counts_and_writes_nothing(tmp_path, monkeypatch, capsys):
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    _ev(c, a, t(-200), "launch")
    c.close()
    monkeypatch.setattr(stagelog, "_staged", lambda conn, now=None: {})
    stagelog.main(["backfill", "--dry-run", "--db", str(tmp_path / "t.db"), "--now", t(0)])
    out = capsys.readouterr().out
    assert "이슈 1 · 줄 2" in out and "create 1" in out and "launch 1" in out
    c = _conn(tmp_path)
    assert _rows(c) == [] and tracker.setting_get(c, stagelog.DONE_KEY) == ""


def test_sweep_skips_while_session_list_pending(tmp_path, monkeypatch):
    """세션 목록을 모으는 중이면(산 세션이 비어 판정이 흔들린다) 그 회차는 아무것도 안 쓴다 — 복원도 미룬다."""
    c = _conn(tmp_path)
    _issue(c, t(-300))
    monkeypatch.setattr(stagelog, "_staged", lambda conn, now=None: None)
    assert stagelog.sweep(c, t(0)) == {"skipped": "sess_not_ok"}
    assert _rows(c) == [] and tracker.setting_get(c, stagelog.DONE_KEY) == ""


def test_console_main_starts_the_stage_log(monkeypatch, _no_console_threads):
    """콘솔이 뜰 때 일꾼 스레드를 건다(설계서 2.4 — 쓰는 곳은 이 스레드 하나). 시험에서는 autouse 대역이 이름만 센다."""
    import helpers
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "stage-log" in _no_console_threads
    monkeypatch.setattr(stagelog, "start_thread", lambda: "th")
    assert helpers._REAL_STAGE_LOG() == "th"


# ── 빨강은 시각 창으로 훑는다(번호 두 범위·바꿔 달기) ──────────────────────────────────────────────

def _log_at_id(c, lid, iid, at, text):
    c.execute("INSERT INTO issue_log(id, issue_id, at, text) VALUES(?,?,?,?)", (lid, iid, at, text))
    c.commit()


def test_team_range_red_below_old_ids_still_writes_loop_row(tmp_path):
    """개인 번호(1천만 위)로 난 빨강을 훑은 뒤, 서버 번호(작은 번호)의 빨강이 새로 와도 — 번호 커서 아래라도 — 되돌이 줄이 선다."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-120))
    _mr(c, iid, t(-60), state="failed")
    _observe(c, {iid: ("머지", None)}, t(-50))
    _log_at_id(c, 10_000_100, iid, t(-30), "[머지 실패] 큐 1")
    assert _scan(c, t(0)) == 1
    _log_at_id(c, 7, iid, t(-10), "[머지 실패] 큐 2 · 서버 번호로 받은 줄")
    assert _scan(c, t(3)) == 1
    assert [r["ref"] for r in _rows(c, iid) if r["kind"] == "red"] == ["issue_log:10000100", "issue_log:7"]


def test_renumber_keeps_ref_and_makes_no_second_loop_row(tmp_path):
    """개인 번호로 쓴 되돌이 줄의 ref 를 서버 번호로 바꿔 달면(`teampush.renumber_log` 몫) 다음 훑기가 같은 로그를 새 사건으로 안 본다."""
    import teampush
    c = _conn(tmp_path)
    iid = _issue(c, t(-120))
    _mr(c, iid, t(-60), state="failed")
    _observe(c, {iid: ("머지", None)}, t(-50))
    _log_at_id(c, 10_000_200, iid, t(-30), "[머지 실패] 큐 1")
    assert _scan(c, t(0)) == 1
    c.execute("UPDATE issue_log SET id=9 WHERE id=10000200")
    teampush._renumber_stage_ref(c, 10_000_200, 9)
    c.commit()
    (red,) = [r for r in _rows(c, iid) if r["kind"] == "red"]
    assert red["ref"] == "issue_log:9" and red["from_stage"] == red["to_stage"] == "머지"
    assert _scan(c, t(5)) == 0
    assert len([r for r in _rows(c, iid) if r["kind"] == "red"]) == 1


def test_red_older_than_lookback_is_not_scanned(tmp_path):
    """창(`LOOKBACK_S`) 앞의 빨강은 안 훑는다 — 일꾼이 그만큼 서 있었던 드문 경우의 한계."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-3000))
    _observe(c, {iid: ("머지", None)}, t(-2900))
    _log(c, iid, t(-60 * 7), "[머지 실패] 큐 1")
    assert _scan(c, t(0)) == 0


# ── 깜박임 거르기 ───────────────────────────────────────────────────────────────────────────────────

def test_one_pass_flicker_writes_nothing(tmp_path):
    """한 회차만 다른 단계로 읽히고 돌아오면 아무것도 안 쓴다 — 머문 시간이 안 깨진다."""
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    pend = {}
    stagelog.sweep(c, t(0), staged={a: ("시작 전", None)}, pending=pend)          # 첫 줄 — 확인 기다림
    stagelog.sweep(c, t(1), staged={a: ("시작 전", None)}, pending=pend)
    n0 = len(_rows(c))
    stagelog.sweep(c, t(2), staged={a: ("단계 모름", None)}, pending=pend)
    assert pend == {a: ("단계 모름", stagelog._iso(t(2)))}
    got = stagelog.sweep(c, t(3), staged={a: ("시작 전", None)}, pending=pend)
    assert got["observe"] == 0 and pend == {} and len(_rows(c)) == n0
    assert stagelog.current(c)[a]["stage"] == "시작 전"


def test_two_consecutive_passes_write_one_row_at_first_seen(tmp_path):
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    pend = {}
    stagelog.sweep(c, t(0), staged={a: ("시작 전", None)}, pending=pend)
    stagelog.sweep(c, t(1), staged={a: ("시작 전", None)}, pending=pend)
    assert stagelog.sweep(c, t(2), staged={a: ("단계 모름", None)}, pending=pend)["observe"] == 0
    assert stagelog.sweep(c, t(3), staged={a: ("단계 모름", None)}, pending=pend)["observe"] == 1
    r = _rows(c, a)[-1]
    assert (r["from_stage"], r["to_stage"], r["kind"], r["at"]) == ("시작 전", "단계 모름", "snap", t(2))
    assert pend == {}
    assert stagelog.sweep(c, t(4), staged={a: ("단계 모름", None)}, pending=pend)["observe"] == 0


def test_different_new_stage_restarts_confirmation(tmp_path):
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    pend = {}
    stagelog.sweep(c, t(0), staged={a: ("시작 전", None)}, pending=pend)
    stagelog.sweep(c, t(1), staged={a: ("시작 전", None)}, pending=pend)
    stagelog.sweep(c, t(2), staged={a: ("설계", None)}, pending=pend)
    stagelog.sweep(c, t(3), staged={a: ("구현", None)}, pending=pend)
    assert pend == {a: ("구현", stagelog._iso(t(3)))} and [r["to_stage"] for r in _rows(c, a)] == ["시작 전"]


def test_loop_row_waits_while_stage_change_is_pending(tmp_path):
    """바뀜이 확인을 기다리는 이슈의 빨강은 되돌이 줄로 안 쓴다 — 곧 쓸 단계 바뀜의 까닭이어야 한다."""
    c = _conn(tmp_path)
    iid = _issue(c, t(-120))
    pend = {}
    stagelog.sweep(c, t(-50), staged={iid: ("구현", None)}, pending=pend)
    stagelog.sweep(c, t(-49), staged={iid: ("구현", None)}, pending=pend)
    lid = _log(c, iid, t(-10), "[머지 실패] 큐 1")
    assert stagelog.sweep(c, t(0), staged={iid: ("머지", None)}, pending=pend)["loops"] == 0
    got = stagelog.sweep(c, t(1), staged={iid: ("머지", None)}, pending=pend)
    assert got["observe"] == 1 and got["loops"] == 0
    r = _rows(c, iid)[-1]
    assert (r["kind"], r["ref"], r["to_stage"]) == ("red", f"issue_log:{lid}", "머지")


def test_sweep_takes_now_after_counting(tmp_path, monkeypatch):
    """`now` 는 단계를 센 뒤에 잡는다 — 세는 동안 들어온 사건이 센 단계에 안 든 채 now 앞에 놓이지 않게."""
    c = _conn(tmp_path)
    a = _issue(c, t(-300))
    order = []

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            order.append("now")
            return cls(NOW.year, NOW.month, NOW.day, NOW.hour, NOW.minute, NOW.second)

    def counted(conn, now=None):
        order.append("count")
        return {a: ("시작 전", None)}
    monkeypatch.setattr(stagelog, "_staged", counted)
    monkeypatch.setattr(stagelog.dt, "datetime", Clock)
    stagelog.sweep(c)
    assert order == ["count", "now"]


# ── 세션 목록 상태·실제 `_staged` ────────────────────────────────────────────────────────────────────

def _real_staged_env(monkeypatch, note=""):
    import sessguard
    import sessionlist as sl
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), note))
    return sl


def test_real_staged_counts_the_issue_list_rows(monkeypatch):
    """실제 `_staged` 가 이슈 목록 재료로 센다 — flow API 가 바뀌면 일꾼이 조용히 죽는 대신 이 시험이 빨개진다."""
    from helpers import new_issue
    _real_staged_env(monkeypatch)
    c = tracker.connect()
    try:
        iid = new_issue(c, "단계 셈")
        c.commit()
        got = stagelog._staged(c)
    finally:
        c.close()
    assert got is not None and iid in got
    word, left = got[iid]
    assert isinstance(word, str) and word and left is None


def test_staged_skips_when_session_list_pending_or_failed(monkeypatch):
    """세션 목록이 `ok` 가 아니면(모으는 중·잇달아 실패) 그 회차는 세지 않는다."""
    from helpers import new_issue
    sl = _real_staged_env(monkeypatch)
    c = tracker.connect()
    try:
        new_issue(c, "단계 셈")
        c.commit()
        for note in (sl.PENDING, f"<div>{sl.PENDING_FAIL_TITLE}</div>"):
            _real_staged_env(monkeypatch, note)
            assert stagelog._staged(c) is None
        _real_staged_env(monkeypatch, "")
        assert stagelog._staged(c) is not None
    finally:
        c.close()


# ── 낌새 문 ─────────────────────────────────────────────────────────────────────────────────────────

class _Gate:
    """`Worker` 시험 도구 — 낌새와 시계를 손으로 쥐고, 센 횟수를 센다."""

    def __init__(self, tmp_path, monkeypatch):
        self.c = _conn(tmp_path)
        self.a = _issue(self.c, t(-300))
        self.mark, self.clock, self.counts, self.word = ("m", 0), [1000.0], 0, "시작 전"
        monkeypatch.setattr(stagelog, "_staged", self._staged)
        self.w = stagelog.Worker(mark=lambda conn: self.mark, clock=lambda: self.clock[0])

    def _staged(self, conn, now=None):
        self.counts += 1
        return None if self.word is None else {self.a: (self.word, None)}

    def once(self, advance=60):
        self.clock[0] += advance
        return self.w.once(self.c, t(0))


def test_worker_gate_counts_only_on_a_sign_or_force(tmp_path, monkeypatch):
    g = _Gate(tmp_path, monkeypatch)
    assert "idle" not in g.once() and g.counts == 1                  # 첫 회차는 센다
    assert g.once() == {"idle": True} and g.counts == 1               # 낌새 같고 FORCE_S 안 — 쉰다
    assert stagelog.last_ok == g.clock[0]
    g.mark = ("m", 1)
    assert "idle" not in g.once() and g.counts == 2                  # 낌새가 달라졌다
    assert g.once() == {"idle": True}
    g.clock[0] += stagelog.FORCE_S
    assert "idle" not in g.once(0) and g.counts == 3                 # FORCE_S 가 지났다
    g.mark = None
    g.once()
    g.once()
    assert g.counts == 5                                              # 낌새를 모르면 늘 센다


def test_worker_counts_again_while_a_change_awaits_confirmation(tmp_path, monkeypatch):
    g = _Gate(tmp_path, monkeypatch)
    g.once()                                                          # 첫 회차는 복원이 첫 줄을 쓴다
    g.word = "단계 모름"
    g.mark = ("m", 1)
    g.once()
    assert g.w.pending and g.counts == 2
    g.once()                                                          # 낌새는 그대로여도 확인하러 센다
    assert g.counts == 3 and not g.w.pending
    assert [r["to_stage"] for r in _rows(g.c, g.a)] == ["시작 전", "단계 모름"]
    assert g.once() == {"idle": True}


def test_worker_retries_after_skip_and_after_error(tmp_path, monkeypatch):
    g = _Gate(tmp_path, monkeypatch)
    g.word = None                                                     # 세션 목록이 `ok` 가 아니다
    assert g.once() == {"skipped": "sess_not_ok"} and g.counts == 1
    assert g.once() == {"skipped": "sess_not_ok"} and g.counts == 2   # 낌새가 같아도 다시 본다
    g.word = "시작 전"
    assert "skipped" not in g.once() and g.counts == 3
    assert g.once() == {"idle": True}
    monkeypatch.setattr(stagelog, "sweep", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    g.mark = ("m", 9)
    try:
        g.once()
    except RuntimeError:
        pass
    monkeypatch.undo()
    assert g.w.retry is True


def test_dry_run_refuses_without_db(capsys):
    import pytest
    with pytest.raises(SystemExit):
        stagelog.main(["backfill", "--dry-run"])
    assert "--db" in capsys.readouterr().err

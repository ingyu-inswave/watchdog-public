"""세션 목록 — 회차·세대·묶음 판정(이슈 #1024 spec 5.2·5.3·7절)."""
import datetime as dt
import json
import os

import pytest
from helpers import write_session
from transcript_data import lines, tool_use

import claude_run
import sessguard
import sessionlist as sl
import tracker

NOW = dt.datetime(2026, 10, 12, 15, 0, 0)          # KST naive
SID = "aaaaaaaa-1111-4222-8333-444444444444"
BG = SID[:8]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _sess(conn, iid, bg, created, origin="launch", sid="", attached_at=""):
    conn.execute(
        "INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
        " VALUES (?,?,?,?,?,?,?)", (iid, f"i{iid}", sid, created, bg, origin, attached_at))
    conn.commit()


def _sig(**kw):
    base = dict(live=True, open_decisions=(), block="busy", block_min=0, tempo="active", detail="",
                relaunch=False, sub_wait=False, quiet_min=1, machine_wait="")
    base.update(kw)
    return sl.Signals(**base)


# ── 시각대 ──
def test_utc_to_kst_full_string():
    assert sl.utc_to_kst("2026-10-11T23:30:00.000Z") == dt.datetime(2026, 10, 12, 8, 30)
    assert sl.utc_to_kst("") is None and sl.utc_to_kst("깨짐") is None
    assert sl.kst("2026-10-12T08:30:00") == dt.datetime(2026, 10, 12, 8, 30)


# ── 회차·세대 ──
@pytest.mark.parametrize("origins,want", [
    (["launch", "inherit", "inherit"], [(1, 1), (2, 2), (3, 3)]),            # #987 꼴
    (["launch", "launch", "launch"], [(1, 1), (2, 1), (3, 1)]),              # #1004 꼴
    (["attach"] + ["inherit"] * 6, [(n, n) for n in range(1, 8)]),           # #1013 꼴
    (["commit"] * 6, [(n, 1) for n in range(1, 7)]),                         # #1003 꼴 — commit 행을 빼지 않는다
])
def test_rounds_and_generations(conn, origins, want):
    iid = tracker.create(conn, "회차", size="M")
    for k, o in enumerate(origins):
        _sess(conn, iid, f"b{k:07d}", f"2026-10-0{k + 1}T09:00:00", origin=o)
    assert [(r.n, r.gen) for r in sl.rounds_of(conn, iid)] == want


def test_round_belongs_only_to_primary_issue(conn):
    a = tracker.create(conn, "주 이슈", size="M")
    b = tracker.create(conn, "나중에 붙은 이슈", size="M")
    _sess(conn, a, "cccccccc", "2026-10-01T09:00:00", attached_at="")
    _sess(conn, b, "cccccccc", "2026-10-01T09:00:00", origin="attach", attached_at="2026-10-01T10:00:00")
    assert [r.bg for r in sl.rounds_of(conn, a)] == ["cccccccc"]
    assert sl.rounds_of(conn, b) == []


def test_round_windows(conn):
    iid = tracker.create(conn, "창", size="M")
    _sess(conn, iid, "b0000001", "2026-10-01T09:00:00")
    _sess(conn, iid, "b0000002", "2026-10-02T09:00:00")
    r1, r2 = sl.rounds_of(conn, iid)
    assert (r1.start, r1.end, r2.end) == ("2026-10-01T09:00:00", "2026-10-02T09:00:00", "")


# ── 판정(순수) ──
@pytest.mark.parametrize("kw,want", [
    (dict(open_decisions=((1, "2026-10-12T14:00:00"),)), ("wait", "decision")),
    (dict(live=None, open_decisions=((1, "x"),)), ("wait", "decision")),
    (dict(live=None), ("unknown", "registry")),
    (dict(block="card"), ("wait", "card")),
    (dict(block="perm"), ("wait", "perm")),
    (dict(block="ask"), ("wait", "ask")),
    (dict(block="held"), ("wait", "held")),
    (dict(tempo="blocked"), ("wait", "blocked")),
    (dict(block=None), ("unknown", "transcript")),
    (dict(tempo=sl.JOB_BROKEN), ("work", "job")),
    (dict(sub_wait=True, quiet_min=40), ("work", "sub")),           # 둘 다면 하위 작업이 앞선다
    (dict(quiet_min=16), ("work", "quiet")),
    (dict(quiet_min=15), ("work", "working")),                      # 15분 「넘게」
    (dict(tempo="", quiet_min=None), ("work", "working")),          # 잡 폴더 없음(대화형)은 정상
    (dict(live=False, block="", relaunch=True), ("wait", "relaunch")),           # 끝난 모양을 모르면 끊김
    # 끝난 모양 세 갈래(이슈 #1117, spec 1113 §4.1) — 다음 회차 후보 가운데 끊김만 나를 기다림이다
    (dict(live=False, block="", relaunch=True, ended="cut"), ("wait", "relaunch")),
    (dict(live=False, block="", relaunch=True, ended="done"), ("ended", "next")),
    (dict(live=False, block="", relaunch=True, ended="stopped"), ("ended", "stopped")),
    (dict(live=False, block="", relaunch=True, ended="stopped", last_state="blocked"), ("ended", "stopped")),
    (dict(live=False, block="", ended="done"), ("ended", "done")),               # 후보가 아니면 그대로 끝남
    (dict(live=False, block="", machine_wait="wait:merge"), ("ended", "machine")),
    (dict(live=False, block=""), ("ended", "done")),
])
def test_verdict_table(kw, want):
    assert tuple(sl.verdict(_sig(**kw))) == want


# ── 신호 모으기 ──
def _registry(tmp_path, monkeypatch, sid=SID, status="busy"):
    root = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    write_session(root, sid, pid=4242, status=status, proc_start="100")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)


def _transcript(rows, sid=SID):
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{sid}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines(rows))


def _job(bg, state=None, timeline_at=None, raw=None, timeline_state="working"):
    d = os.path.join(claude_run.JOBS_DIR, bg)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        f.write(raw if raw is not None else json.dumps(state or {}))
    if timeline_at:
        with open(os.path.join(d, "timeline.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"at": timeline_at, "state": timeline_state, "detail": "d"}) + "\n")


def _collect(conn, iid, **kw):
    rnd = sl.rounds_of(conn, iid)[-1]
    try:
        reg = sessguard.registry_rows()
    except sessguard.RegistryError:
        reg = None
    return sl.collect(conn, rnd, registry=kw.pop("registry", reg), now=NOW,
                      issue=tracker.get(conn, iid), issue_live=kw.pop("issue_live", False),
                      latest=True, **kw)


def test_open_card_with_agents_working_waits(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "카드", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _registry(tmp_path, monkeypatch)
    _job(BG, {"state": "working", "tempo": "active"})          # agents 가 working 이라 말하는 상태
    _transcript([tool_use("AskUserQuestion", "toolu_X", {"questions": []}, ts="2026-10-12T05:40:00.000Z")])
    assert sl.verdict(_collect(conn, iid)) == ("wait", "card")


def test_sub_agent_and_quiet_from_job(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "하위", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _registry(tmp_path, monkeypatch)
    _transcript([tool_use("Bash", "t", ts="2026-10-12T05:00:00.000Z")])
    _job(BG, {"tempo": "active", "inFlight": {"kinds": ["local_agent"]}}, timeline_at="2026-10-12T05:30:00.000Z")
    s = _collect(conn, iid)
    assert s.sub_wait and s.quiet_min == 30 and sl.verdict(s) == ("work", "sub")


def test_broken_job_state(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "깨진 잡", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _registry(tmp_path, monkeypatch)
    _transcript([tool_use("Bash", "t", ts="2026-10-12T05:59:00.000Z")])
    _job(BG, raw="{깨짐")
    assert sl.verdict(_collect(conn, iid)) == ("work", "job")


def test_transcript_unreadable_is_not_working(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "기록 없음", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _registry(tmp_path, monkeypatch)
    assert sl.verdict(_collect(conn, iid)) == ("unknown", "transcript")


def test_registry_error_is_unknown_not_ended(conn):
    iid = tracker.create(conn, "못 물어봄", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    assert sl.verdict(_collect(conn, iid, registry=None)) == ("unknown", "registry")
    tracker.add_decision(conn, iid, title="물음", body="", at="2026-10-12T14:30:00")
    assert sl.verdict(_collect(conn, iid, registry=None)) == ("wait", "decision")


def test_decision_outside_round_window_does_not_count(conn):
    iid = tracker.create(conn, "창 밖 결정", size="M")
    tracker.add_decision(conn, iid, title="앞 회차 전", body="", at="2026-10-12T13:00:00")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    assert _collect(conn, iid, registry=[]).open_decisions == ()


def test_relaunch_wait_only_latest_open_and_no_wait_tag(conn):
    iid = tracker.create(conn, "멈춤", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    assert sl.verdict(_collect(conn, iid, registry=[])) == ("wait", "relaunch")
    assert sl.verdict(_collect(conn, iid, registry=[], issue_live=True)) == ("ended", "done")
    conn.execute("UPDATE issue SET tags='wait:merge' WHERE id=?", (iid,)); conn.commit()
    assert sl.verdict(_collect(conn, iid, registry=[])) == ("ended", "machine")
    conn.execute("UPDATE issue SET tags='', state='done' WHERE id=?", (iid,)); conn.commit()
    assert sl.verdict(_collect(conn, iid, registry=[])) == ("ended", "done")


def test_bucket_bgs_does_not_call_agents(conn):
    iid = tracker.create(conn, "오늘", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _job(BG, {"tempo": "blocked"})
    v = sl.bucket_bgs(conn, {BG: SID, "dddddddd": ""}, now=NOW)   # conftest 가 dispatch.agents 를 던지게 막았다
    assert v[BG] == ("wait", "blocked") and v["dddddddd"].group == "unknown"


def test_agents_blocked_without_signal_is_not_waiting(conn):
    """agents state 는 묶음 근거가 아니다 — blocked 라도 근거가 없으면 「입력 기다림」이 아니다."""
    import recent
    agents = {"eeeeeeee": {"id": "eeeeeeee", "state": "blocked", "name": "근거 없음", "sid": ""}}
    assert recent.blocked_session_rows(conn, agents) == []
    assert [s["bg"] for s in recent.working_session_rows(conn, agents)] == ["eeeeeeee"]


def test_card_open_agents_working_waits_on_today_and_recent(conn, tmp_path, monkeypatch):
    import recent
    import today
    iid = tracker.create(conn, "카드 열린 이슈", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _transcript([tool_use("AskUserQuestion", "toolu_Y", {"questions": []}, ts="2026-10-12T05:40:00.000Z")])
    agents = {BG: {"id": BG, "state": "working", "name": "x", "sid": SID, "startedAt": ""}}
    assert [b for b, _i, _t in recent.blocked_session_rows(conn, agents)] == [BG]
    assert recent.working_session_rows(conn, agents) == []
    assert "입력 기다림 1건" in recent.now_card(agents, conn=conn)
    assert "카드 열린 이슈" in today.waiting_card(agents, conn=conn)


# ── 끝난 시각(spec 4.2) — 목록 속도(spec 6.4): mangru 시각이 있으면 대화 기록을 열지 않는다 ──
def _ended_rnd(sid=SID):
    return sl.Round(1, 1, 1, sid[:8], sid, "launch", "2026-10-12T09:00:00", "2026-10-12T10:00:00")


def test_ended_at_uses_mangru_time_without_reading_transcript(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("mangru 시각이 있는데 대화 기록을 읽었다")
    monkeypatch.setattr(sl.transcript, "path_for", boom)
    monkeypatch.setattr(sl.transcript, "tail_rows", boom)
    got = sl.ended_at(_ended_rnd(), {"last_activity_at": "2026-10-12T02:30:00Z"})
    assert got == dt.datetime(2026, 10, 12, 11, 30)


def test_ended_at_falls_back_to_transcript_when_mangru_has_no_time(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path))
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / f"{SID}.jsonl").write_text(lines([
        {"type": "user", "timestamp": "2026-10-12T03:15:00.000Z",
         "message": {"role": "user", "content": "x"}}]), encoding="utf-8")
    assert sl.ended_at(_ended_rnd(), {"last_activity_at": None}) == dt.datetime(2026, 10, 12, 12, 15)
    assert sl.ended_at(_ended_rnd(), None) == dt.datetime(2026, 10, 12, 12, 15)


def test_ended_at_falls_back_to_round_end_without_any_time(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path))
    assert sl.ended_at(_ended_rnd(), {}) == dt.datetime(2026, 10, 12, 10, 0)


def test_unreadable_transcript_is_tagged_not_working_on_today(conn):
    """spec 7 두 상태 — 도는 세션의 대화 기록을 못 읽으면 「대화 기록 못 읽음」 꼬리표를 달고, 「일하는 중」으로
    단정하지 않는다. 오늘 화면 관제 카드·`/recent` 「지금 진행」 카드의 행 고르기는 그대로다."""
    import recent
    import today
    iid = tracker.create(conn, "기록 못 읽는 이슈", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)          # 대화 기록 파일 없음
    ok_sid = "ffffffff-1111-4222-8333-444444444444"
    _transcript([tool_use("Bash", "t", ts="2026-10-12T05:59:00.000Z")], sid=ok_sid)
    agents = {BG: {"id": BG, "state": "working", "name": "x", "sid": SID, "startedAt": ""},
              "ffffffff": {"id": "ffffffff", "state": "working", "name": "읽힘", "sid": ok_sid, "startedAt": ""}}
    rows = recent.working_session_rows(conn, agents)
    assert [(s["bg"], s["unread"]) for s in rows] == [(BG, True), ("ffffffff", False)]
    frag = today.render_sessions_fragment(agents)
    now = recent.now_card(agents, conn=conn)
    for html in (frag, now):
        assert html.count("대화 기록 못 읽음") == 1


def test_unreadable_transcript_is_unknown_on_sessions_list(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "기록 못 읽음", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _registry(tmp_path, monkeypatch)
    rows, _notes = sl.list_rows(conn, now=NOW)
    (r,) = rows
    assert (r["group"], r["status"]) == ("unknown", "대화 기록 못 읽음")
    html = sl.render_list(rows, more_hidden=0)
    assert "상태 모름 <b>1</b>" in html and "sl-pulse" not in html and "일하는 중" not in html


def test_now_card_buckets_sessions_once(conn, monkeypatch):
    """`/recent` 「지금 진행」 카드는 도는 세션 묶음 판정을 한 번만 한다 — 두 행 목록이 나눠 쓴다."""
    import recent
    calls = []
    real = sl.bucket_bgs
    monkeypatch.setattr(sl, "bucket_bgs", lambda *a, **k: calls.append(1) or real(*a, **k))
    agents = {BG: {"id": BG, "state": "working", "name": "x", "sid": SID, "startedAt": ""}}
    recent.now_card(agents, conn=conn)
    assert len(calls) == 1


def test_decision_at_next_round_start_belongs_to_next_round(conn):
    """회차 창은 [시작, 다음 회차 시작) — 다음 회차가 시작한 그 초에 물은 결정은 다음 회차 것이다
    (앞 회차를 「나를 기다림」에 세우지 않는다). sessionsteps._in_round 도 같은 반열림 창이다."""
    import sessionsteps
    iid = tracker.create(conn, "경계", size="M")
    _sess(conn, iid, "11111111", "2026-10-12T13:00:00")
    _sess(conn, iid, "22222222", "2026-10-12T14:00:00")
    tracker.add_decision(conn, iid, title="경계 물음", body="", at="2026-10-12T14:00:00")
    r1, r2 = sl.rounds_of(conn, iid)
    sig = lambda r: sl.collect(conn, r, registry=[], now=NOW, issue=tracker.get(conn, iid),  # noqa: E731
                               issue_live=False, latest=r is r2)
    assert sig(r1).open_decisions == ()
    assert len(sig(r2).open_decisions) == 1
    assert not sessionsteps._in_round(r1, "2026-10-12T14:00:00") and sessionsteps._in_round(r2, "2026-10-12T14:00:00")


def test_generation_chain_resets_on_launch(conn):
    """세대 사슬은 launch 에서 끊긴다 — inherit, launch, inherit 의 마지막은 2세대다(3 이 아니다)."""
    iid = tracker.create(conn, "세대 끊김", size="M")
    for k, o in enumerate(["inherit", "launch", "inherit"]):
        _sess(conn, iid, f"c{k:07d}", f"2026-10-0{k + 1}T09:00:00", origin=o)
    gens = [r.gen for r in sl.rounds_of(conn, iid)]
    assert gens[1] == 1 and gens[-1] == 2


# ── 이슈 #1031 — 배치 세션은 회차가 아니다 ──
def _batch(conn, detail, key="edge-push"):
    conn.execute("INSERT OR IGNORE INTO batch_job(key, name, created, updated) VALUES (?, ?, '', '')", (key, key))
    jid = conn.execute("SELECT id FROM batch_job WHERE key=?", (key,)).fetchone()[0]
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (?, '2026-10-12T07:30:00', ?)", (jid, detail))
    conn.commit()


def test_batch_launched_reads_launch_detail_with_manual_prefixes(conn):
    _batch(conn, "세션 0ecc4f37 발사")
    _batch(conn, "[수동] 세션 11111111 발사")
    _batch(conn, "[수동·머지큐] 세션 22222222 발사")
    _batch(conn, "발사 실패: ssh 출력 … 세션 33333333 발사 …")      # 실패 상세에 섞인 꼴은 아니다
    assert [tracker.batch_launched(conn, b) for b in ("0ecc4f37", "11111111", "22222222")] == [True] * 3
    assert not tracker.batch_launched(conn, "33333333")
    assert not tracker.batch_launched(conn, "44444444")
    assert not tracker.batch_launched(conn, "%")                    # LIKE 와일드카드는 bg 꼴이 아니다


def test_rounds_skip_commit_rows_of_batch_sessions(conn):
    """#438 꼴 — edge-push 배치가 남긴 commit 출처 행 40개가 회차로 셌다. 배치가 띄운 세션은 뺀다."""
    iid = tracker.create(conn, "배치가 커밋하는 이슈", size="M")
    conn.execute("UPDATE issue SET created='2026-09-01T09:00:00' WHERE id=?", (iid,))   # 발사보다 먼저 있던 이슈
    _sess(conn, iid, "b0000001", "2026-10-01T07:30:00", origin="commit")
    _sess(conn, iid, "a0000001", "2026-10-02T10:00:00", origin="launch")
    _sess(conn, iid, "b0000002", "2026-10-03T07:30:00", origin="commit")
    _sess(conn, iid, "c0000001", "2026-10-04T17:00:00", origin="commit")      # 사람이 띄운 세션의 커밋
    _batch(conn, "세션 b0000001 발사")
    _batch(conn, "[수동] 세션 b0000002 발사")
    _batch(conn, "세션 a0000001 발사")                    # launch 출처는 배치 기록과 대조하지 않는다
    rounds = sl.rounds_of(conn, iid)
    assert [(r.n, r.bg) for r in rounds] == [(1, "a0000001"), (2, "c0000001")]
    assert rounds[0].end == "2026-10-04T17:00:00"          # 회차 창은 남은 회차끼리 잇는다


def test_commit_only_issue_without_batch_still_counts_rounds(conn):
    """#1003 꼴 — commit 출처 6행, 배치 기록 없음 → 6회차 그대로."""
    iid = tracker.create(conn, "커밋만", size="M")
    for k in range(6):
        _sess(conn, iid, f"d{k:07d}", f"2026-10-0{k + 1}T09:00:00", origin="commit")
    _batch(conn, "세션 0ecc4f37 발사")
    assert len(sl.rounds_of(conn, iid)) == 6


def test_batch_launched_filters_by_job_key(conn):
    _batch(conn, "세션 0ecc4f37 발사", key="edge-push")
    _batch(conn, "세션 11111111 발사", key="edge-push-repair")
    assert tracker.batch_launched(conn, "0ecc4f37", keys=("edge-push",))
    assert not tracker.batch_launched(conn, "11111111", keys=("edge-push",))
    assert tracker.batch_launched(conn, "11111111")                 # 키를 안 주면 잡을 가리지 않는다


def test_repair_batch_session_is_the_round_of_its_own_issue(conn):
    """#993 꼴 — 수리 배치(edge-push-repair)가 이슈를 만들고 그 일을 하게 띄운 세션의 commit 행은 그 이슈의
    유일한 회차다. 빼면 열린 이슈가 목록에서 사라지고 띄우기가 404 다(리뷰 Important). 빼는 것은 남의 이슈에
    커밋을 덧붙이기만 하는 잡(`ATTACH_ONLY_JOBS`)뿐이다."""
    iid = tracker.create(conn, "배치 게이트 빨강", size="S")
    _sess(conn, iid, "e0000001", "2026-10-08T13:50:00", origin="commit")
    _batch(conn, "세션 e0000001 발사", key="edge-push-repair")
    rounds = sl.rounds_of(conn, iid)
    assert [(r.n, r.bg) for r in rounds] == [(1, "e0000001")]
    assert set(sl.ATTACH_ONLY_JOBS) == {"edge-push", "edge-push-check"}


def test_issue_made_by_an_attach_job_session_keeps_its_round(conn):
    """#978 꼴 — edge-push-repair 가 갈라지기 전 edge-push 세션은 게이트가 빨개지면 이슈를 직접 만들고 고쳤다.
    그 이슈는 발사 뒤에 생겼으니 덧붙임이 아니다 — 회차로 센다(재리뷰 Minor). 발사 전부터 있던 #438 꼴은 뺀다."""
    old = tracker.create(conn, "발사 전부터 있던 이슈", size="M")
    conn.execute("UPDATE issue SET created='2026-10-01T09:00:00' WHERE id=?", (old,))
    made = tracker.create(conn, "배치 세션이 만든 이슈", size="S")
    conn.execute("UPDATE issue SET created='2026-10-12T07:40:00' WHERE id=?", (made,))
    _sess(conn, old, "f0000001", "2026-10-12T07:50:00", origin="commit")
    _sess(conn, made, "f0000002", "2026-10-12T07:55:00", origin="commit")
    _batch(conn, "세션 f0000001 발사")                      # at 2026-10-12T07:30:00
    _batch(conn, "세션 f0000002 발사")
    assert sl.rounds_of(conn, old) == []
    assert [r.bg for r in sl.rounds_of(conn, made)] == ["f0000002"]


def test_attach_row_first_does_not_steal_primary_issue(conn):
    """#816 꼴 — edge-push 세션이 먼저 #438 에 덧붙고(첫 행) 그 뒤 이슈를 만들어 고쳤다. 주 이슈는 덧붙임 행을
    건너뛴 둘째 이슈다 — 아니면 그 세션은 어느 이슈의 회차도 아니게 된다(재리뷰 Minor)."""
    old = tracker.create(conn, "#438 꼴", size="M")
    conn.execute("UPDATE issue SET created='2026-09-01T09:00:00' WHERE id=?", (old,))
    made = tracker.create(conn, "#816 꼴", size="S")
    conn.execute("UPDATE issue SET created='2026-10-12T07:40:00' WHERE id=?", (made,))
    _sess(conn, old, "f0000003", "2026-10-12T07:30:00", origin="commit", attached_at="2026-10-12T07:31:00")
    _sess(conn, made, "f0000003", "2026-10-12T07:30:00", origin="commit", attached_at="2026-10-12T07:45:00")
    _batch(conn, "세션 f0000003 발사")
    assert sl.primary_issue(conn, "f0000003") == made
    assert [r.bg for r in sl.rounds_of(conn, made)] == ["f0000003"]
    rnd, issue = sl.round_of_bg(conn, "f0000003")
    assert rnd.iid == made and issue["id"] == made


# ── 이슈 #1031 — `/recent` 속도: 묶음 판정은 10초 기억 ──
def test_bucket_bgs_memoizes_verdict_for_ten_seconds(conn, monkeypatch):
    iid = tracker.create(conn, "기억", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    calls = []
    monkeypatch.setattr(sl, "_block_of", lambda sid, **k: calls.append(sid) or ("busy", 0))
    clock = [1000.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: clock[0])
    first = sl.bucket_bgs(conn, {BG: SID})
    again = sl.bucket_bgs(conn, {BG: SID})
    assert first == again and len(calls) == 1               # 두 번째는 대화 기록을 다시 읽지 않는다
    clock[0] += sl.BUCKET_TTL_S
    sl.bucket_bgs(conn, {BG: SID})
    assert len(calls) == 2                                   # 10초가 지나면 다시 판정한다
    sl.bucket_bgs(conn, {BG: "다른-sid"})
    assert len(calls) == 3                                   # 키는 (bg, sid)


def test_bucket_bgs_with_now_bypasses_memo(conn, monkeypatch):
    iid = tracker.create(conn, "시험 시각", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    calls = []
    monkeypatch.setattr(sl, "_block_of", lambda sid, **k: calls.append(sid) or ("busy", 0))
    sl.bucket_bgs(conn, {BG: SID})
    sl.bucket_bgs(conn, {BG: SID}, now=NOW)
    sl.bucket_bgs(conn, {BG: SID}, now=NOW)
    assert len(calls) == 3


def test_answer_forgets_bucket_verdicts(conn):
    """결정에 답하면 묶음 판정 기억을 비운다 — 답한 뒤 10초 동안 「나를 기다림」이 남지 않게(리뷰 Minor)."""
    import decisions
    import issues
    iid = tracker.create(conn, "답 기억", size="S")
    t = "[결정 필요] 질문 — 1) A 2) B · 기본값: 1"
    did = issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    sl._BUCKET_MEMO[("bg", "sid")] = (0.0, None)
    code, _msg, _back = decisions.handle_answer(did, {"opt": ["1"]})
    assert code == 200 and sl._BUCKET_MEMO == {}
    sl._BUCKET_MEMO[("bg", "sid")] = (0.0, None)
    code, _msg, _back = decisions.handle_reopen(did, {})        # 되돌림도 같은 까닭으로 비운다
    assert code == 200 and sl._BUCKET_MEMO == {}


# ── 이슈 #1117 — 회차가 어떻게 끝났나(spec 1113 §4.1 세 갈래) ──
def test_timeline_last_returns_time_and_state():
    _job("e0000001", {"state": "stopped"}, timeline_at="2026-10-12T05:00:00.000Z", timeline_state="blocked")
    assert sl.timeline_last("e0000001") == ("2026-10-12T05:00:00.000Z", "blocked")
    assert sl.timeline_last("e0000002") == ("", "")                    # 잡 폴더 없음


@pytest.mark.parametrize("job,timeline_state,want", [
    ({"state": "done", "updatedAt": "2026-10-12T04:00:00.000Z"}, "done", ("done", ("ended", "next"))),
    ({"state": "stopped", "updatedAt": "2026-10-10T04:00:00.000Z"}, "working", ("stopped", ("ended", "stopped"))),
    ({"state": "stopped", "updatedAt": "2026-10-10T04:00:00.000Z"}, "blocked", ("stopped", ("ended", "stopped"))),
    ({"state": "working", "updatedAt": "2026-10-12T04:00:00.000Z"}, "working", ("cut", ("wait", "relaunch"))),
    (None, None, ("cut", ("wait", "relaunch"))),                          # 잡 폴더 없음
    ("{깨짐", None, ("cut", ("wait", "relaunch"))),                         # 잡 상태 못 읽음
])
def test_ended_shape_from_job_state(conn, job, timeline_state, want):
    iid = tracker.create(conn, "끝난 모양", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    if isinstance(job, str):
        _job(BG, raw=job)
    elif job is not None:
        _job(BG, job, timeline_at="2026-10-12T04:00:00.000Z", timeline_state=timeline_state)
    s = _collect(conn, iid, registry=[])
    assert (s.ended, tuple(sl.verdict(s))) == want
    if job is not None and not isinstance(job, str):
        # 타임라인 꼬리는 세운 회차만 읽는다(물음으로 끝났나) — 정상 종료·끊김은 열지 않는다
        assert s.last_state == (timeline_state if job["state"] == "stopped" else "")
        assert s.job_at == sl.utc_to_kst(job["updatedAt"])


def test_live_session_has_no_ended_shape_but_keeps_job_state(conn, tmp_path, monkeypatch):
    """산 세션은 끝난 모양이 없다 — 턴이 끝났는지(잡 state done)는 `job` 칸으로 따로 낸다(R2)."""
    iid = tracker.create(conn, "턴 끝", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    _registry(tmp_path, monkeypatch, status="idle")
    _transcript([tool_use("Bash", "t", ts="2026-10-12T05:00:00.000Z")])
    _job(BG, {"state": "done", "tempo": "idle", "updatedAt": "2026-10-12T05:00:00.000Z"},
         timeline_at="2026-10-12T05:00:00.000Z", timeline_state="done")
    s = _collect(conn, iid)
    assert (s.ended, s.job, tuple(sl.verdict(s))) == ("", "done", ("work", "quiet"))


def test_stopped_or_done_round_is_not_waiting_on_sessions_list(conn):
    """`/sessions` 「나를 기다림」에는 끊긴 회차만 선다 — 정상 종료와 세움은 끝난 세션이다(f1)."""
    done = tracker.create(conn, "정상 종료", size="M")
    stop = tracker.create(conn, "세움", size="M")
    cut = tracker.create(conn, "끊김", size="M")
    _sess(conn, done, "d0000001", "2026-10-12T09:00:00")
    _sess(conn, stop, "d0000002", "2026-10-12T09:00:00")
    _sess(conn, cut, "d0000003", "2026-10-12T09:00:00")
    _job("d0000001", {"state": "done", "updatedAt": "2026-10-12T03:00:00.000Z", "detail": "판 끝"},
         timeline_at="2026-10-12T03:00:00.000Z", timeline_state="done")
    _job("d0000002", {"state": "stopped", "updatedAt": "2026-10-12T03:00:00.000Z"},
         timeline_at="2026-10-12T03:00:00.000Z", timeline_state="blocked")
    rows, _ = sl.list_rows(conn, now=NOW)
    by = {r["iid"]: r for r in rows}
    assert (by[done]["group"], by[done]["kind"], by[done]["ended"]) == ("ended", "next", "done")
    assert (by[stop]["group"], by[stop]["kind"], by[stop]["ended"], by[stop]["last_state"]) == \
        ("ended", "stopped", "stopped", "blocked")
    assert (by[cut]["group"], by[cut]["kind"], by[cut]["ended"]) == ("wait", "relaunch", "cut")
    assert by[done]["detail"] == "판 끝" and by[done]["job_at"] == "2026-10-12T12:00:00"
    html = sl.render_list(rows, more_hidden=0)
    assert "나를 기다림 <b>1</b>" in html and "끝난 세션 <b>2</b>" in html


def test_latest_round_of_open_issue_survives_three_day_window_for_flow_only(conn):
    """3일 칼은 열린 이슈의 최신 회차를 자르지 않는다(f1) — 흐름이 14일 후보 창 안에서 쓴다. `/sessions` 는
    그 행을 그리지 않고 「더 보기」 수에 센다(그 화면은 지금처럼 3일만)."""
    iid = tracker.create(conn, "6일 전 정상 종료", size="M")
    closed = tracker.create(conn, "닫힌 이슈의 옛 회차", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (closed,))
    conn.commit()
    _sess(conn, iid, "e0000001", "2026-10-06T09:00:00")
    _sess(conn, closed, "e0000002", "2026-10-06T09:00:00")
    for bg in ("e0000001", "e0000002"):
        _job(bg, {"state": "done", "updatedAt": "2026-10-06T03:00:00.000Z"},
             timeline_at="2026-10-06T03:00:00.000Z", timeline_state="done")
    rows, _n, hidden = sl.list_rows_with_hidden(conn, now=NOW)
    assert [(r["iid"], r["flow_only"]) for r in rows] == [(iid, True)]
    assert hidden == 2                                                    # 그 화면에선 둘 다 「더 보기」 몫
    assert 'data-key="e0000001"' not in sl.render_list(rows, more_hidden=hidden)
    more, _ = sl.list_rows(conn, now=NOW, more=True)
    assert sorted(r["iid"] for r in more) == sorted([iid, closed]) and not any(r["flow_only"] for r in more)


def test_handle_launch_takes_every_next_round_candidate(conn, monkeypatch):
    """⋯ 메뉴 「다음 회차 띄우기」와 세션 목록 펼침의 「다시 띄우기」는 정상 종료·세움 회차에도 `/sessions/launch` 로
    간다 — 서버 게이트도 셋(끊김·세움·정상 종료)을 받는다. 흐름 대기 행의 「띄우기」는 상세의 발사 폼으로 간다."""
    import issues
    iid = tracker.create(conn, "띄울 회차", size="M")
    _sess(conn, iid, "f0000009", "2026-10-12T09:00:00")
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    launched = []
    # 판정 뒤에는 머리 줄 한 번 누름과 같은 길이다(이슈 #1487) — 그 길이 받은 이슈만 센다
    monkeypatch.setattr(issues, "_quick_launch", lambda c, i, *a, **k: launched.append(i)
                        or (200, f"/issues/{i}", issues.LaunchResult("ok", bg="bbbbbbbb")))
    for state in ("done", "stopped", "working"):
        _job("f0000009", {"state": state, "updatedAt": "2026-10-12T03:00:00.000Z"})
        assert sl.handle_launch({"iid": [str(iid)], "back": ["flow"]})[2] == "/issues", state
    assert launched == [iid] * 3
    conn.execute("UPDATE issue SET tags='wait:merge' WHERE id=?", (iid,))
    conn.commit()
    # 대기 꼬리표는 여전히 막는다 — 글자 한 줄 대신 그 이슈 머리 줄로 간다
    assert sl.handle_launch({"iid": [str(iid)]})[:3:2] == (409, f"/issues/{iid}?look=notnext#launch")


B1_LINE = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음 (자원 복구 후 발사는 관제소에서)"


def test_wait_tag_with_chain_broken_is_next_round_and_launches(conn, monkeypatch):
    """#1653 꼴(이슈 #1969) — 대기 꼬리표가 남았어도 사슬 판정이 끊김(B1: 자동 발사가 막힌 뒤 아무도 안 띄움)이면 다음 회차
    후보다. 세션 목록·흐름의 판정이 끊김(나를 기다림)이 되고 `/sessions/launch` 가 대기 꼬리표만으로 거절하지 않는다.
    막힘 줄 뒤에 세션이 떴으면(끊김이 아니면) 종전대로 기계 대기다."""
    import issues
    iid = tracker.create(conn, "끊긴 대기", size="M")
    _sess(conn, iid, "f0000010", "2026-10-12T09:00:00")
    conn.execute("UPDATE issue SET state='doing', tags='wait:merge,wait:decision' WHERE id=?", (iid,))
    conn.commit()
    assert sl.verdict(_collect(conn, iid, registry=[])) == ("ended", "machine")     # 막힘 줄 전 — 기계 대기
    tracker.add_log(conn, iid, B1_LINE)
    sig = _collect(conn, iid, registry=[])
    assert sig.machine_wait == "wait:merge" and sig.relaunch
    assert sl.verdict(sig) == ("wait", "relaunch")
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    launched = []
    monkeypatch.setattr(issues, "_quick_launch", lambda c, i, *a, **k: launched.append(i)
                        or (200, f"/issues/{i}", issues.LaunchResult("ok", bg="bbbbbbbb")))
    assert sl.handle_launch({"iid": [str(iid)], "back": ["flow"]})[2] == "/issues"
    assert launched == [iid]
    # 막힘 줄 뒤 세션이 떴다 — 끊김이 아니라 기계 대기로 돌아간다
    _sess(conn, iid, "f0000011", "2099-01-01T00:00:00")
    assert sl.verdict(_collect(conn, iid, registry=[])) == ("ended", "machine")


def test_handle_launch_refuses_done_round_while_another_round_lives(conn, monkeypatch):
    """정상 종료 회차라도 같은 이슈의 다른 회차가 살아 있으면 다음 회차 후보가 아니다 — 409(산 세션은 하나)이고
    그 이슈 머리 줄로 간다(`look=notnext`, 이슈 #1487)."""
    import issues
    iid = tracker.create(conn, "산 회차 있음", size="M")
    _sess(conn, iid, "a0000001", "2026-10-12T08:00:00")
    _sess(conn, iid, "a0000002", "2026-10-12T09:00:00")
    _job("a0000002", {"state": "done", "updatedAt": "2026-10-12T03:00:00.000Z"})
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda: [{"sid": "", "bg": "a0000001", "pid": 1, "status": "busy", "sock": ""}])
    monkeypatch.setattr(issues, "_quick_launch", lambda *a, **k: pytest.fail("산 회차가 있는데 띄웠다"))
    code, _msg, loc = sl.handle_launch({"iid": [str(iid)], "back": ["flow"]})
    assert (code, loc) == (409, f"/issues/{iid}?look=notnext#launch")

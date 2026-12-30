"""끝난 세션 자동 정리(batch.sweep_finished) — 배치가 띄운 세션을 사람이 매번
손으로 닫지 않게 하는 tick 편승.

이 판이 지키는 것은 하나다: **사람이 아직 안 본 세션을 죽이지 않는다.** 그래서
그물의 축도 그 세 겹을 그대로 잰다.

① **유예는 시각이지 tick 수가 아니다** — 조회·박제가 실패한 tick 이 끼어도,
   사람이 배치를 손으로 한 번 더 돌려도 유예가 짧아지지 않는가.
② **붙어 있으면 안 죽인다** — `cc-<id8>` tmux 창구가 열린 세션은 `agents --json`
   에서 여전히 `done` 이다(2026-08-24 실측). 상태만 보는 구현은 여기서 red.
③ **사람이 살려 두라 한 것은 안 죽인다** — `--keep-session` 표식.

더해 화이트리스트 판정(working·blocked·모르는 상태·대화형은 어떤 경우에도 대상이
아니다)과 실패 격리(조회 실패는 아무것도 안 멈춘다, 한 건의 종료 실패가 나머지를
막지 않는다)를 잰다. 각 게이트는 변이 방향(정상 대상은 실제로 멈추는가)까지 함께
잰다 — 안 그러면 "아무것도 안 멈추는 구현"이 그물 전체를 초록으로 통과한다.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import claude_run
import console
import dispatch
import tracker

T0 = "2026-08-24T13:00:00"          # 처음 done 으로 보이는 시각
T_EARLY = "2026-08-24T13:10:00"     # +10분 — 유예(15분) 안
T_LATE = "2026-08-24T13:20:00"      # +20분 — 유예 지남
T_MUCH_LATER = "2026-08-24T15:00:00"


def _agent(bg_id, state="done", kind="background", name=""):
    return {"id": bg_id, "sid": f"{bg_id}-x", "name": name or bg_id,
            "kind": kind, "cwd": "~", "state": state, "status": ""}


@pytest.fixture
def sweep_state(tmp_path, monkeypatch):
    """박제·표식 자리를 임시 경로로. `batch` 는 config 값을 모듈 전역에
    바인딩하므로 패치 대상은 `batch.SWEEP_*` 다(config 를 고쳐도 안 먹는다)."""
    path = str(tmp_path / "sweep-state.json")
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", path)
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    return path


@pytest.fixture
def stops(monkeypatch):
    """멈춘 id 를 모으는 스텁. 기본은 전부 성공."""
    seen = []
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: (seen.append(bg), (True, "stopped"))[1])
    return seen


@pytest.fixture
def no_tmux(monkeypatch):
    """붙어 있는 창구가 하나도 없는 상태(대부분의 tick)."""
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: [])


# 패치 전 진짜 구현 — 화이트리스트 **자체**를 재는 테스트가 이걸로 되돌린다
# (conftest 의 `_REAL_AGENTS` 와 같은 관례·같은 이유).
_REAL_OWNED = tracker.owned_bg_ids


@pytest.fixture(autouse=True)
def owned_all(monkeypatch):
    """기본은 '보이는 세션 전부 관제소 것'. 범위(화이트리스트)를 재는 테스트는
    자기 몸에서 이걸 덮는다 — 그렇게 해야 나머지 축(유예·가드·실패 격리)이
    화이트리스트에 가려지지 않는다."""
    monkeypatch.setattr(tracker, "owned_bg_ids",
                        lambda conn, days=7: {"aaaaaaaa", "bbbbbbbb",
                                              "cccccccc", "dddddddd",
                                              "eeeeeeee", "ffffffff"})


def _agents(monkeypatch, rows):
    monkeypatch.setattr(dispatch, "agents", lambda: rows)


def _seen(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["seen"]


# ── 유예는 시각이다 ─────────────────────────────────────────────────────

def test_first_sighting_only_records_the_clock(sweep_state, stops, no_tmux,
                                               monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    n, _ = batch.sweep_finished(T0)
    assert n == 0 and stops == []            # 소급 정리 없음
    assert _seen(sweep_state) == {"aaaaaaaa": T0}


def test_inside_the_grace_nothing_is_stopped(sweep_state, stops, no_tmux,
                                             monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    n, _ = batch.sweep_finished(T_EARLY)
    assert n == 0 and stops == []
    assert _seen(sweep_state) == {"aaaaaaaa": T0}   # 처음 본 시각은 안 밀린다


def test_after_the_grace_it_is_stopped(sweep_state, stops, no_tmux,
                                       monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    n, summary = batch.sweep_finished(T_LATE)
    assert n == 1 and stops == ["aaaaaaaa"] and "aaaaaaaa" in summary


def test_going_back_to_work_restarts_the_grace(sweep_state, stops, no_tmux,
                                               monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    _agents(monkeypatch, [_agent("aaaaaaaa", state="working")])
    batch.sweep_finished(T_EARLY)
    assert _seen(sweep_state) == {}          # 박제에서 빠진다
    # 다시 끝나도 그 시점부터 유예를 새로 센다
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T_LATE)
    assert stops == []
    assert _seen(sweep_state) == {"aaaaaaaa": T_LATE}


def test_a_failed_tick_does_not_shorten_the_grace(sweep_state, stops, no_tmux,
                                                  monkeypatch):
    """독립 리뷰 I1 — 옛 판(tick 수 세기)이 조용히 깨지던 자리.

    박제는 '직전 tick' 이 아니라 '마지막으로 성공한 tick' 이다. 옛 판은 그 둘을
    같게 읽어, 조회 실패가 한 번 끼면 **박제 직후 10초짜리 유예**로도 세션을
    멈출 수 있었다. 시각으로 재면 실패 tick 이 몇 개 끼든 유예는 실제 경과
    시간이다.

    실패 tick 이 그 사이의 재작업 자체를 **가리는** 잔여 갈래는 이 축이 아니라
    attach 가드가 받는다 — 사람이 말을 거는 유일한 경로가 `cc-<id8>` 창구이고
    (한 줄 보내기는 2026-08-14 에 없앴다), 그 창구가 열려 있는 한 안 멈춘다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)                 # 박제: {aaaaaaaa: T0}

    def _boom():
        raise RuntimeError("ssh 불통")
    monkeypatch.setattr(dispatch, "agents", _boom)
    for _ in range(3):
        batch.sweep_finished(T_EARLY)        # 실패 tick — 박제 그대로
    assert _seen(sweep_state) == {"aaaaaaaa": T0}

    _agents(monkeypatch, [_agent("aaaaaaaa")])
    assert batch.sweep_finished(T_EARLY)[0] == 0   # 유예는 여전히 안 지났다
    assert stops == []


def test_an_extra_manual_run_cannot_expire_the_grace(sweep_state, stops,
                                                     no_tmux, monkeypatch):
    """독립 리뷰 I3 — `batch.py <ISO시각>` 을 손으로 돌려도 시계는 그대로다.

    tick 수를 세던 옛 판은 수동 실행 한 번이 곧 '유예 한 칸 소진'이라, 배치를
    시험하는 행동이 세션을 죽였다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    for _ in range(5):                       # 사람이 다섯 번 더 돌려도
        batch.sweep_finished(T_EARLY)
    assert stops == []


def test_a_corrupt_timestamp_folds_toward_more_grace(sweep_state, stops,
                                                     no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    with open(sweep_state, "w", encoding="utf-8") as f:
        json.dump({"seen": {"aaaaaaaa": "그런 시각 없음"}}, f)
    n, _ = batch.sweep_finished(T_MUCH_LATER)
    assert n == 0 and stops == []            # 안 죽이는 쪽으로 접는다
    assert _seen(sweep_state) == {"aaaaaaaa": T_MUCH_LATER}


@pytest.mark.parametrize("junk", ["[]", "null", '"x"', "3"])
def test_a_snapshot_that_is_not_an_object_does_not_kill_the_sweep(
        sweep_state, stops, no_tmux, monkeypatch, junk):
    """독립 리뷰 Minor — `.get` 이 AttributeError 를 던지면 `__main__` 의 포괄
    except 가 삼켜 sweep 이 영구히 죽는다(저널 한 줄뿐)."""
    with open(sweep_state, "w", encoding="utf-8") as f:
        f.write(junk)
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    n, _ = batch.sweep_finished(T0)          # 예외 없이 기준선부터
    assert n == 0 and _seen(sweep_state) == {"aaaaaaaa": T0}


# ── 붙어 있으면 안 죽인다 ───────────────────────────────────────────────

def test_an_attached_session_is_never_stopped(sweep_state, stops, monkeypatch):
    """C1 — 붙어 있어도 `agents --json` 은 `done` 그대로다(실측). 창구를 안 보는
    구현은 사람이 결과를 읽는 중에 터미널을 밑에서 없앤다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    monkeypatch.setattr(dispatch, "tmux_sessions",
                        lambda: [{"name": "cc-aaaaaaaa", "created": "1",
                                  "attached": True}])
    batch.sweep_finished(T0)
    n, _ = batch.sweep_finished(T_MUCH_LATER)
    assert n == 0 and stops == []
    # 창구가 열린 동안에도 시계는 흐른다 — 닫는 순간부터 새로 세지 않는다
    assert _seen(sweep_state) == {"aaaaaaaa": T0}


def test_a_detached_but_open_window_still_protects(sweep_state, stops,
                                                   monkeypatch):
    """창구가 있는데 지금 붙어 있지 않은 상태(폰을 잠그고 자리를 비웠다) — 잠시
    떼었다 돌아오는 중일 수 있으므로 `attached` 값은 안 따진다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    monkeypatch.setattr(dispatch, "tmux_sessions",
                        lambda: [{"name": "cc-aaaaaaaa", "created": "1",
                                  "attached": False}])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_closing_the_window_lets_the_sweep_through(sweep_state, stops,
                                                   monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    monkeypatch.setattr(dispatch, "tmux_sessions",
                        lambda: [{"name": "cc-aaaaaaaa", "created": "1",
                                  "attached": True}])
    batch.sweep_finished(T0)
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: [])
    assert batch.sweep_finished(T_LATE)[0] == 1 and stops == ["aaaaaaaa"]


def test_unrelated_tmux_sessions_protect_nothing(sweep_state, stops,
                                                 monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    monkeypatch.setattr(dispatch, "tmux_sessions",
                        lambda: [{"name": "hub", "created": "1",
                                  "attached": True},
                                 {"name": "cc-bbbbbbbb", "created": "1",
                                  "attached": True}])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_LATE)[0] == 1 and stops == ["aaaaaaaa"]


def test_tmux_query_failure_stops_nothing(sweep_state, stops, monkeypatch):
    """fail-closed — 창구 목록을 못 보면 '아무도 안 붙어 있다'와 '못 물어봤다'가
    같은 그림이 된다. 그 자리에서 접는 쪽이 싸다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])

    def _boom():
        raise RuntimeError("tmux 불통")
    monkeypatch.setattr(dispatch, "tmux_sessions", _boom)
    n, summary = batch.sweep_finished(T_MUCH_LATER)
    assert n == 0 and stops == [] and "tmux 조회 실패" in summary


def test_attached_ids_reads_only_the_hub_term_window_name():
    rows = [{"name": "cc-1234abcd"}, {"name": "hub"}, {"name": "cc-XYZ"},
            {"name": "cc-1234abcd-2"}, {"name": ""}]
    assert claude_run.attached_ids(rows) == {"1234abcd"}


# ── 사람이 살려 두라 한 것 ──────────────────────────────────────────────

def test_a_keep_marker_survives_the_sweep(sweep_state, stops, no_tmux,
                                          monkeypatch):
    """I2 — `bin/issue-close --keep-session` 의 계약은 "정리를 아예 안 한다" 다.
    무인 경로가 그걸 덮으면 CLI 도움말이 지키지 못하는 약속을 하게 된다."""
    os.makedirs(batch.SWEEP_KEEP_DIR, exist_ok=True)
    with open(os.path.join(batch.SWEEP_KEEP_DIR, "aaaaaaaa"), "w"):
        pass
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_keep_markers_of_dead_sessions_are_pruned(sweep_state, stops, no_tmux,
                                                  monkeypatch):
    """id8 은 uuid 앞 8자라 재사용이 원리적으로 가능하다 — 표식을 안 지우면
    엉뚱한 새 세션이 불사가 된다."""
    os.makedirs(batch.SWEEP_KEEP_DIR, exist_ok=True)
    for name in ("aaaaaaaa", "deadbeef"):
        with open(os.path.join(batch.SWEEP_KEEP_DIR, name), "w"):
            pass
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    assert sorted(os.listdir(batch.SWEEP_KEEP_DIR)) == ["aaaaaaaa"]


def test_a_keep_column_survives_the_sweep(sweep_state, stops, no_tmux, monkeypatch):
    """열린 결정 4(이슈 #1159) — `--keep-session` 은 이제 세션 행의 `keep` 칸을 켠다. 옛 표식 파일과 똑같이
    지킨다(옛 파일은 한 판 동안 함께 읽는다 — 위 `test_a_keep_marker_survives_the_sweep`)."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "살려 둠", size="M")
        tracker.add_session(conn, iid, "t", "", "aaaaaaaa")
        conn.execute("UPDATE issue_session SET keep=1 WHERE issue_id=?", (iid,))
        conn.commit()
    finally:
        conn.close()
    _agents(monkeypatch, [_agent("aaaaaaaa"), _agent("bbbbbbbb")])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 1 and stops == ["bbbbbbbb"]


# ── 범위: 15분 유예는 관제소를 경유해 뜬 세션만 ─────────────────────────

def test_a_session_we_did_not_launch_outlives_the_short_grace(sweep_state, stops, no_tmux,
                                                              monkeypatch):
    """사람이 터미널에서 직접 띄운 `claude --bg` 는 15분 유예를 안 탄다(하루 유예는
    `test_session_sweep_quiet.py`)."""
    monkeypatch.setattr(tracker, "owned_bg_ids",
                        lambda conn, days=7: {"aaaaaaaa"})
    _agents(monkeypatch, [_agent("aaaaaaaa"), _agent("bbbbbbbb")])
    batch.sweep_finished(T0)
    n, _ = batch.sweep_finished(T_LATE)
    assert n == 1 and stops == ["aaaaaaaa"]
    # 직접 띄운 세션의 시계는 다른 칸(`free`)이다
    assert sorted(_seen(sweep_state)) == ["aaaaaaaa"]


def test_the_whitelist_covers_both_launch_paths(monkeypatch):
    """배치 발사분(batch_run)과 이슈 발사분(issue_session) 둘 다 대상이다 —
    한쪽만 걷으면 "이슈에서 발사하고 끝난 세션은 영영 안 닫힌다"."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈 발사", size="M")
        tracker.add_session(conn, iid, "cc-bbbbbbbb", bg_id="bbbbbbbb")
        jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect", "배치")
        sid = tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
        tracker.batch_mark_run(conn, jid, sid, "slot", True,
                               tracker.LAUNCH_DETAIL_FMT.format(bg="aaaaaaaa"))
        owned = tracker.owned_bg_ids(conn)
    finally:
        conn.close()
    assert owned == {"aaaaaaaa", "bbbbbbbb"}     # 두 경로 모두


def test_the_launch_summary_and_its_parser_stay_in_sync(monkeypatch):
    """`_launch` 가 쓰는 요약과 `owned_bg_ids` 가 읽는 꼴이 같은 상수에서
    나오는가 — 갈리면 증상이 "아무것도 안 정리된다" 라 눈에 안 띈다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    out = "backgrounded · abcd1234 · 이름"
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **kw: ("label", 0, out))
    ok, detail, consume = batch._launch({"id": 1, "key": "k",
                                         "catalog_key": "cut-gate-effect"},
                                        {"dow": "0", "at": "09:00"})
    assert ok and consume
    conn = tracker.connect()
    try:
        jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect", "배치")
        sid = tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
        tracker.batch_mark_run(conn, jid, sid, "slot", True, detail)
        assert "abcd1234" in tracker.owned_bg_ids(conn)
    finally:
        conn.close()


def test_stale_launch_history_falls_outside_the_window(monkeypatch):
    """창을 두는 이유는 id 재사용이다 — 이 표들은 발사 이력을 영구 보관하므로,
    창이 없으면 반년 전 배치 세션과 같은 id 로 뜬 남의 세션이 대상이 된다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    conn = tracker.connect()
    try:
        jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect", "배치")
        sid = tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
        tracker.batch_mark_run(conn, jid, sid, "slot", True,
                               tracker.LAUNCH_DETAIL_FMT.format(bg="aaaaaaaa"))
        conn.execute("UPDATE batch_run SET at='2026-01-01T09:00:00'")
        conn.commit()
        assert tracker.owned_bg_ids(conn) == set()
        assert tracker.owned_bg_ids(conn, days=400) == {"aaaaaaaa"}
    finally:
        conn.close()


def test_whitelist_query_failure_stops_nothing(sweep_state, stops, no_tmux,
                                               monkeypatch):
    """화이트리스트를 못 읽으면 '우리 것' 을 가릴 수 없다 — 그 상태로 도는 것은
    범위를 조용히 전역으로 넓히는 것과 같다(fail-closed)."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)

    def _boom(conn, days=7):
        raise RuntimeError("DB 잠김")
    monkeypatch.setattr(tracker, "owned_bg_ids", _boom)
    n, summary = batch.sweep_finished(T_LATE)
    assert n == 0 and stops == [] and "발사 이력 조회 실패" in summary


# ── 원장: 모든 발사 경로가 한 자리에 남는가 ─────────────────────────────

def _fake_ssh(monkeypatch, out, rc=0):
    class _R:
        stdout, stderr, returncode = out, "", rc
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **kw: _R())


def test_every_launch_path_lands_in_the_ledger(monkeypatch):
    """**이 테스트가 커버리지 계약이다.** 발사 경로는 넷이고(배치·이슈·콘솔
    `/claude-run`·머지 리페어) 전부 `dispatch.run_claude` 를
    지난다 — 기록을 거기 한 자리에 두면 빠뜨린 경로가 생길 수 없다.

    경로마다 기록을 심던 판에서는 콘솔·머지 리페어와 당시 있던 ntfy 길 세 경로가 실제로
    누락돼, 그 세션들이 자동 정리에서 영구히 빠졌다(독립 리뷰 2차 Critical).
    증상이 "조용히 쌓인다" 라 어떤 테스트도 그걸 겨냥하지 않았다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    _fake_ssh(monkeypatch, "backgrounded · 1a2b3c4d · 이름")
    monkeypatch.setattr(dispatch, "run_claude",
                        __import__("helpers")._REAL_RUN_CLAUDE)
    name, rc, out = dispatch.run_claude("프롬프트", 1, display="batch-weekly-report")
    assert rc == 0 and "1a2b3c4d" in out
    conn = tracker.connect()
    try:
        assert "1a2b3c4d" in tracker.owned_bg_ids(conn)
        row = conn.execute("SELECT via FROM bg_launch WHERE bg_id='1a2b3c4d'"
                           ).fetchone()
        assert row["via"] == name        # 어느 발사였는지도 남는다
    finally:
        conn.close()


def test_a_failed_launch_leaves_no_ledger_row(monkeypatch):
    """rc≠0 이면 세션이 안 떴다 — 원장에 남기면 뜬 적 없는 id 가 owned 가 된다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    _fake_ssh(monkeypatch, "backgrounded · 2b3c4d5e · 이름", rc=2)
    monkeypatch.setattr(dispatch, "run_claude",
                        __import__("helpers")._REAL_RUN_CLAUDE)
    dispatch.run_claude("프롬프트", 1)
    conn = tracker.connect()
    try:
        assert "2b3c4d5e" not in tracker.owned_bg_ids(conn)
    finally:
        conn.close()


def test_a_once_launch_leaves_no_ledger_row(monkeypatch):
    """once(`claude -p`)는 bg 세션이 아니라 id 가 안 실려 온다 — 정리 대상도
    아니므로 원장이 비는 게 맞다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    _fake_ssh(monkeypatch, "(once 실행 출력, id 없음)")
    monkeypatch.setattr(dispatch, "run_claude",
                        __import__("helpers")._REAL_RUN_CLAUDE)
    dispatch.run_claude("프롬프트", 1, once=True)
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM bg_launch"
                            ).fetchone()["c"] == 0
    finally:
        conn.close()


def test_a_ledger_write_failure_does_not_fail_the_launch(monkeypatch, capsys):
    """세션은 이미 떴다 — 기록 실패로 발사를 실패라 말하면 호출부가 한 번 더
    띄운다. 대신 저널에 한 줄은 남긴다(안 남기면 '왜 안 닫혔나' 가 미궁)."""
    _fake_ssh(monkeypatch, "backgrounded · 3c4d5e6f · 이름")
    monkeypatch.setattr(dispatch, "run_claude",
                        __import__("helpers")._REAL_RUN_CLAUDE)

    def _boom(*a, **kw):
        raise RuntimeError("DB 잠김")
    monkeypatch.setattr(tracker, "bg_launch_add", _boom)
    _name, rc, out = dispatch.run_claude("프롬프트", 1)
    assert rc == 0 and "3c4d5e6f" in out
    assert "발사 원장 기록 실패" in capsys.readouterr().err


def test_the_ledger_rejects_a_value_that_is_not_a_bg_id():
    """이 값은 나중에 세션을 **멈추는** 판정에 쓰인다 — 경계에서 좁힌다."""
    conn = tracker.connect()
    try:
        assert tracker.bg_launch_add(conn, "1a2b3c4d")
        for junk in ("", "ZZZZZZZZ", "1a2b3c4", "1a2b3c4d5", "-flag123",
                     "1A2B3C4D"):
            assert not tracker.bg_launch_add(conn, junk), junk
        assert conn.execute("SELECT COUNT(*) c FROM bg_launch"
                            ).fetchone()["c"] == 1
    finally:
        conn.close()


def test_a_failure_detail_cannot_masquerade_as_a_launch(monkeypatch):
    """발사 **실패** 상세엔 원격 ssh 출력이 그대로 실린다 — 거기 우연히 같은 꼴이
    섞여도 owned 로 읽히면 안 된다(독립 리뷰 2차 Minor: 줄 앵커)."""
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    conn = tracker.connect()
    try:
        jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect", "배치")
        sid = tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
        tracker.batch_mark_run(conn, jid, sid, "slot", False,
                               "발사 실패 rc=1: ssh: 세션 4d5e6f70 발사 어쩌고")
        assert tracker.owned_bg_ids(conn) == set()
    finally:
        conn.close()


# ── 등록부가 아직 바쁘다고 말하는 세션(이슈 #20720) ─────────────────────

@pytest.mark.parametrize("status", ["busy", "", "모르는 값"])
def test_a_done_session_whose_process_is_not_quiet_is_not_stopped(sweep_state, stops, no_tmux,
                                                                  monkeypatch, status):
    """잡 상태는 글을 받고도 몇 초 늦게 바뀐다 — 등록부의 `status` 가 쉬는 중이 아니면 안 끈다."""
    _agents(monkeypatch, [dict(_agent("aaaaaaaa"), pid="4242", status=status)])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []
    assert _seen(sweep_state) == {}


@pytest.mark.parametrize("status", ["idle", "waiting", "shell"])
def test_a_done_session_whose_process_is_quiet_is_stopped(sweep_state, stops, no_tmux,
                                                          monkeypatch, status):
    _agents(monkeypatch, [dict(_agent("aaaaaaaa"), pid="4242", status=status)])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_LATE)[0] == 1 and stops == ["aaaaaaaa"]


def test_a_done_session_that_became_busy_before_the_stop_is_skipped(sweep_state, stops, no_tmux,
                                                                    monkeypatch):
    """고른 뒤 멈추기 직전에 다시 읽는다 — 앞의 것을 끄는 사이 둘째가 글을 받아 등록부만 `busy` 가 됐다."""
    rows = [dict(_agent("aaaaaaaa"), pid="11", status="idle"),
            dict(_agent("bbbbbbbb"), pid="22", status="idle")]
    _agents(monkeypatch, rows)
    batch.sweep_finished(T0)
    state = {"rows": [dict(r) for r in rows]}

    def agents():
        return [dict(r) for r in state["rows"]]

    def stop(bg):
        stops.append(bg)
        if bg == "aaaaaaaa":
            state["rows"][1]["status"] = "busy"
        return True, "stopped"
    monkeypatch.setattr(dispatch, "agents", agents)
    monkeypatch.setattr(dispatch, "stop_session", stop)
    assert batch.sweep_finished(T_LATE)[0] == 1 and stops == ["aaaaaaaa"]


# ── 화이트리스트 판정 ───────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["working", "blocked", "", "starting"])
def test_never_stops_a_session_that_is_not_done(sweep_state, stops, no_tmux,
                                                monkeypatch, state):
    _agents(monkeypatch, [_agent("bbbbbbbb", state=state)])
    batch.sweep_finished(T0)
    n, _ = batch.sweep_finished(T_MUCH_LATER)
    assert n == 0 and stops == []
    # 박제에도 안 실린다 — 실리면 다음 tick 이 그 id 의 시계를 재기 시작한다
    assert _seen(sweep_state) == {}


def test_never_stops_an_interactive_session(sweep_state, stops, no_tmux,
                                            monkeypatch):
    _agents(monkeypatch, [_agent("cccccccc", kind="interactive")])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_verdict_is_the_same_function_the_screen_counts_with():
    """화면(`console._finished`)과 tick 이 같은 판정을 봐야 '보인 것'과
    '지워지는 것'이 갈리지 않는다 — 위임이 끊기면 여기서 red."""
    rows = [_agent("dddddddd"), _agent("eeeeeeee", state="working"),
            _agent("ffffffff", kind="interactive")]
    assert console._finished({a["id"]: a for a in rows}) == \
        claude_run.finished(rows) == [rows[0]]


# ── 실패 격리 ───────────────────────────────────────────────────────────

def test_query_failure_stops_nothing_and_keeps_the_snapshot(sweep_state, stops,
                                                            no_tmux,
                                                            monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)

    def _boom():
        raise RuntimeError("ssh 불통")
    monkeypatch.setattr(dispatch, "agents", _boom)
    n, summary = batch.sweep_finished(T_LATE)
    assert n == 0 and stops == [] and "조회 실패" in summary
    # 낡은 박제를 빈 목록으로 덮지 않는다 — 못 물어본 tick 은 없었던 셈이다
    assert _seen(sweep_state) == {"aaaaaaaa": T0}


def test_one_stop_failure_does_not_block_the_rest(sweep_state, no_tmux,
                                                  monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa"), _agent("bbbbbbbb")])
    batch.sweep_finished(T0)
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: (False, "No job matching")
                        if bg == "aaaaaaaa" else (True, "stopped"))
    n, summary = batch.sweep_finished(T_LATE)
    assert n == 1 and "실패 1건" in summary and "aaaaaaaa" in summary
    # 실패분은 박제에 남아 다음 tick 이 다시 시도한다
    assert sorted(_seen(sweep_state)) == ["aaaaaaaa", "bbbbbbbb"]


def test_stop_exception_is_counted_as_a_failure(sweep_state, no_tmux,
                                                monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)

    def _boom(bg):
        raise OSError("타임아웃")
    monkeypatch.setattr(dispatch, "stop_session", _boom)
    n, summary = batch.sweep_finished(T_LATE)
    assert n == 0 and "실패 1건" in summary


# ── 기록 ────────────────────────────────────────────────────────────────

def test_a_sweep_leaves_a_cleanup_event(sweep_state, stops, no_tmux,
                                        monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    conn = tracker.connect()
    try:
        evs = [dict(r) for r in conn.execute(
            "SELECT kind, detail FROM session_event WHERE kind='cleanup'")]
    finally:
        conn.close()
    assert len(evs) == 1 and "aaaaaaaa" in evs[0]["detail"]
    assert "자동" in evs[0]["detail"]        # 사람이 누른 정리와 갈린다


def test_a_quiet_tick_writes_no_event(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa", state="working")])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    conn = tracker.connect()
    try:
        assert conn.execute(
            "SELECT COUNT(*) c FROM session_event "
            "WHERE kind='cleanup'").fetchone()["c"] == 0
    finally:
        conn.close()


# ── 닫힌 이슈의 막힌 기록(이슈 #20158) ───────────────────────────────────
# 턴 도중 죽은 지난 회차는 `blocked`·pid 없음으로 목록에 남고, 사람이 fleet 화면에서 열면 처음 cwd 에서 되살아난다.
# 연결된 이슈가 모두 닫혔으면 유예 없이 멈춘다. 7일 창(`owned`)은 보지 않는다 — 이슈 연결 줄이 소유의 근거다.

def _blocked(bg_id, pid="", state="blocked"):
    a = _agent(bg_id, state=state)
    a["pid"] = pid
    return a


def _link(bg_by_state):
    """{bg_id: [이슈 상태, …]} — 상태마다 이슈를 하나씩 만들어 그 bg id 를 붙인다."""
    conn = tracker.connect()
    try:
        for bg, states in bg_by_state.items():
            for st in states:
                iid = tracker.create(conn, f"이슈 {bg} {st}", size="M")
                tracker.add_session(conn, iid, f"cc-{bg}", bg_id=bg)
                conn.execute("UPDATE issue SET state=? WHERE id=?", (st, iid))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def owned_none(monkeypatch):
    """7일 창 밖 — `owned` 에 아무것도 없어도 닫힌 이슈의 막힌 기록은 고른다."""
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda conn, days=7: set())


def test_a_blocked_record_of_a_closed_issue_is_stopped_at_once(sweep_state, stops, no_tmux,
                                                                owned_none, monkeypatch):
    _link({"aaaaaaaa": ["done"], "bbbbbbbb": ["done", "done"]})
    _agents(monkeypatch, [_blocked("aaaaaaaa"), _blocked("bbbbbbbb")])
    n, summary = batch.sweep_finished(T0)           # 유예 없음 — 첫 tick 에 멈춘다
    assert n == 2 and sorted(stops) == ["aaaaaaaa", "bbbbbbbb"]
    # 15분 유예의 박제에는 안 실린다(그 시계는 done 몫이다)
    assert _seen(sweep_state) == {}
    conn = tracker.connect()
    try:
        evs = [r["detail"] for r in conn.execute("SELECT detail FROM session_event WHERE kind='cleanup'")]
    finally:
        conn.close()
    assert len(evs) == 1 and "닫힌 이슈" in evs[0] and "aaaaaaaa" in evs[0] and "bbbbbbbb" in evs[0]


@pytest.mark.parametrize("states", [["open"], ["doing"], ["hold"], ["done", "open"], []])
def test_an_open_or_mixed_or_unlinked_issue_keeps_its_record(sweep_state, stops, no_tmux,
                                                             owned_none, monkeypatch, states):
    """하나라도 열린 이슈에 걸렸거나 아무 이슈에도 안 걸렸으면 손대지 않는다."""
    _link({"aaaaaaaa": states})
    _agents(monkeypatch, [_blocked("aaaaaaaa")])
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_a_live_session_of_a_closed_issue_is_not_stopped(sweep_state, stops, no_tmux,
                                                         owned_none, monkeypatch):
    """pid 가 있으면 사람이 이미 열어 살린 세션이다 — 끄지 않는다(화면은 '끝남' 으로만 보인다)."""
    _link({"aaaaaaaa": ["done"]})
    _agents(monkeypatch, [_blocked("aaaaaaaa", pid="4242")])
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


@pytest.mark.parametrize("state", ["failed", "working", "stopped", ""])
def test_only_blocked_records_are_targets(sweep_state, stops, no_tmux, owned_none, monkeypatch, state):
    """`failed` 는 `stop` 뒤에도 `failed` 로 남아 매 tick 다시 고르게 된다(2026-12-09 실측) — 고르지 않는다."""
    _link({"aaaaaaaa": ["done"]})
    _agents(monkeypatch, [_blocked("aaaaaaaa", state=state)])
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_an_attached_blocked_record_is_not_stopped(sweep_state, stops, owned_none, monkeypatch):
    _link({"aaaaaaaa": ["done"]})
    monkeypatch.setattr(dispatch, "tmux_sessions",
                        lambda: [{"name": "cc-aaaaaaaa", "created": "0", "attached": False}])
    _agents(monkeypatch, [_blocked("aaaaaaaa")])
    assert batch.sweep_finished(T_MUCH_LATER)[0] == 0 and stops == []


def test_a_kept_blocked_record_is_not_stopped(sweep_state, stops, no_tmux, owned_none, monkeypatch):
    """살려 둠 칸은 창 없이 읽는다 — 닫힌 이슈의 묵은 회차는 7일 창 밖에 있기 쉽다. 옛 표식 파일도 지킨다."""
    _link({"aaaaaaaa": ["done"], "bbbbbbbb": ["done"], "cccccccc": ["done"]})
    conn = tracker.connect()
    try:
        conn.execute("UPDATE issue_session SET keep=1, created='2020-01-01T00:00:00' WHERE bg_id='aaaaaaaa'")
        conn.commit()
    finally:
        conn.close()
    os.makedirs(batch.SWEEP_KEEP_DIR, exist_ok=True)
    with open(os.path.join(batch.SWEEP_KEEP_DIR, "cccccccc"), "w"):
        pass
    _agents(monkeypatch, [_blocked("aaaaaaaa"), _blocked("bbbbbbbb"), _blocked("cccccccc")])
    assert batch.sweep_finished(T0)[0] == 1 and stops == ["bbbbbbbb"]


def test_sweep_closed_targets_is_pure():
    rows = [_blocked("aaaaaaaa"), _blocked("bbbbbbbb", pid="1"), _blocked("cccccccc", state="failed"),
            _blocked("dddddddd"), _blocked("eeeeeeee"), dict(_blocked("ffffffff"), kind="interactive")]
    closed = {"aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd", "ffffffff"}
    assert batch.sweep_closed_targets(rows, closed, attached={"dddddddd"}) == ["aaaaaaaa"]
    assert batch.sweep_closed_targets(rows, closed, keep={"aaaaaaaa"}) == ["dddddddd"]


def test_closed_bg_ids_needs_every_linked_issue_done():
    _link({"aaaaaaaa": ["done"], "bbbbbbbb": ["done", "open"], "cccccccc": ["hold"]})
    conn = tracker.connect()
    try:
        got = tracker.closed_bg_ids(conn, ["aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd", ""])
        assert tracker.closed_bg_ids(conn, []) == set()
    finally:
        conn.close()
    assert got == {"aaaaaaaa"}


def test_a_record_reopened_between_pick_and_stop_is_not_stopped(sweep_state, stops, no_tmux,
                                                                 owned_none, monkeypatch):
    """고른 뒤 멈추기 전에 사람이 열어 pid 가 섰으면 끄지 않는다(독립 리뷰 Minor) — 멈추기 직전에 목록을 다시 읽는다.
    다시 읽기가 실패해도 끄지 않는다."""
    _link({"aaaaaaaa": ["done"]})
    seen = iter([[_blocked("aaaaaaaa")], [_blocked("aaaaaaaa", pid="4242")]])
    monkeypatch.setattr(dispatch, "agents", lambda: next(seen))
    assert batch.sweep_finished(T0)[0] == 0 and stops == []

    def broken():
        raise RuntimeError("agents 조회 실패")
    calls = iter([lambda: [_blocked("aaaaaaaa")], broken])
    monkeypatch.setattr(dispatch, "agents", lambda: next(calls)())
    assert batch.sweep_finished(T0)[0] == 0 and stops == []


# ── 배경 명령의 결과를 기다리는 세션(이슈 #20818) ───────────────────────
#
# 2026-12-29 #20797 의 세션이 전체 시험을 배경으로 걸고 턴을 마쳤는데, 정리가 `state: done` 만 보고 껐다. 시험은 줄에 남아 돌았고
# 결과를 읽을 세션이 없었다.

T_HOURS = "2026-08-24T18:50:00"      # T0 + 5시간 50분 — 공장값 6시간 안
T_CAP = "2026-08-24T19:00:00"        # T0 + 6시간


def _job(bg_id, tasks=1, updated="2026-08-24T03:59:00.000Z", state="done", **flight):
    """그 세션(442968ea)이 남긴 `state.json` 꼴."""
    d = os.path.join(claude_run.JOBS_DIR, bg_id)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        json.dump({"state": state, "tempo": "idle", "updatedAt": updated,
                   "inFlight": {"tasks": tasks, "queued": 0, "kinds": ["local_bash"] if tasks else [], "drainableMonitors": 0,
                                **flight},
                   "fan": [{"id": "bmj5b9hyh", "kind": "shell", "label": "bin/pc-run claude-test", "startedAt": 1798544389784}]}, f)


def _issue(bg_id, state="open"):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "시험을 기다리는 이슈", size="S")
        tracker.add_session(conn, iid, f"cc-{bg_id}", bg_id=bg_id)
        conn.execute("UPDATE issue SET state=? WHERE id=?", (state, iid))
        conn.commit()
        return iid
    finally:
        conn.close()


def _logs(iid):
    conn = tracker.connect()
    try:
        return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    finally:
        conn.close()


def test_a_session_waiting_for_a_background_command_is_kept(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa"), _agent("bbbbbbbb")])
    _issue("aaaaaaaa")
    _job("aaaaaaaa")
    _job("bbbbbbbb", tasks=0)
    for at in (T0, T_LATE, T_MUCH_LATER, T_HOURS):
        batch.sweep_finished(at)
    assert stops == ["bbbbbbbb"] * 3         # 도는 명령이 없는 세션은 지금처럼 꺼진다


def test_a_never_ending_command_is_cut_at_the_cap_and_the_issue_says_so(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    iid = _issue("aaaaaaaa")
    _job("aaaaaaaa")
    batch.sweep_finished(T0)
    batch.sweep_finished(T_HOURS)
    assert stops == [] and _logs(iid) == []
    n, _ = batch.sweep_finished(T_CAP)
    assert n == 1 and stops == ["aaaaaaaa"]
    assert len(_logs(iid)) == 1 and "aaaaaaaa" in _logs(iid)[0] and "6시간" in _logs(iid)[0]


def test_the_cap_is_a_setting(sweep_state, stops, no_tmux, monkeypatch):
    conn = tracker.connect()
    tracker.setting_set(conn, "sweep.wait_hours", "2")
    conn.close()
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    _job("aaaaaaaa")
    batch.sweep_finished(T0)
    batch.sweep_finished(T_MUCH_LATER)       # T0 + 2시간
    assert stops == ["aaaaaaaa"]


def test_a_closed_issue_session_is_stopped_even_with_a_running_command(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    iid = _issue("aaaaaaaa", state="done")
    _job("aaaaaaaa")
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert stops == ["aaaaaaaa"] and _logs(iid) == []


def test_finishing_the_wait_starts_the_grace_anew(sweep_state, stops, no_tmux, monkeypatch):
    """명령이 끝나 세션이 깨어 일하고 다시 마친 일이 tick 사이에 다 지나가도, 결과를 읽을 유예는 처음부터 센다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    _job("aaaaaaaa")
    batch.sweep_finished(T0)
    batch.sweep_finished(T_MUCH_LATER)
    _job("aaaaaaaa", tasks=0, updated="2026-08-24T06:05:00.000Z")
    batch.sweep_finished("2026-08-24T15:10:00")
    assert stops == []
    batch.sweep_finished("2026-08-24T15:20:00")
    assert stops == []
    batch.sweep_finished("2026-08-24T15:30:00")
    assert stops == ["aaaaaaaa"]


def test_a_new_wait_gets_its_own_cap(sweep_state, stops, no_tmux, monkeypatch):
    """첫 명령이 끝나 깨어난 세션이 tick 사이에 새 명령을 걸고 다시 마치면 상한도 새로 센다."""
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    _job("aaaaaaaa")
    batch.sweep_finished(T0)
    _job("aaaaaaaa", updated="2026-08-24T09:45:00.000Z")
    batch.sweep_finished(T_HOURS)
    batch.sweep_finished(T_CAP)
    assert stops == []


def test_an_unreadable_job_file_waits_until_the_cap(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    _job("aaaaaaaa")
    with open(os.path.join(claude_run.JOBS_DIR, "aaaaaaaa", "state.json"), "w") as f:
        f.write("{")
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert stops == []
    batch.sweep_finished(T_CAP)
    assert stops == ["aaaaaaaa"]


def test_a_waiting_session_that_woke_before_the_stop_is_left(sweep_state, stops, no_tmux, monkeypatch):
    """상한에 닿아 골랐어도, 앞선 멈춤들을 지나는 사이 명령이 끝나 깨어났으면 끄지 않는다."""
    _agents(monkeypatch, [_agent("aaaaaaaa"), _agent("bbbbbbbb")])
    _job("aaaaaaaa")
    _job("bbbbbbbb")
    batch.sweep_finished(T0)

    def stop(bg):
        stops.append(bg)
        _job("bbbbbbbb", tasks=0, state="working", updated="2026-08-24T10:00:01.000Z")
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    batch.sweep_finished(T_CAP)
    assert stops == ["aaaaaaaa"]


def test_keep_and_attach_still_win_over_the_cap(sweep_state, stops, no_tmux, monkeypatch):
    _agents(monkeypatch, [_agent("aaaaaaaa")])
    _job("aaaaaaaa")
    monkeypatch.setattr(claude_run, "attached_ids", lambda rows: {"aaaaaaaa"})
    batch.sweep_finished(T0)
    batch.sweep_finished(T_CAP)
    assert stops == []

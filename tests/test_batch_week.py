"""「내가 할 일」 매주 하는 일의 초안 작업 — 배치 발사 쪽(이슈 #20152 판 3 작업 5).

이슈가 쥔 주기 session 작업은 발사 전 문(`_week_gate`)을 지나고, 뜨면 첫머리 한 줄이 붙고 발사 표식이 찍힌다.
어느 이슈도 안 쥔 작업과 머지 뒤 작업은 지금과 바이트 그대로다(가드 시험 — 처음부터 통과하는 것이 정상이다).
날짜는 `tracker.today_str`(작업이 도는 날)과 `run_due` 의 `now` 로 넣는다. 이름은 모두 지어낸 것이다."""
import pytest

import batch
import mineweek
import tracker
from helpers import new_issue
from test_repo_jobs import _job, _manifest, _register

THU = "2026-12-10"              # 목요일 — 기한
THU_RUN = "2026-12-10T08:31:00"  # 목요일 작업 시각 직후
NEXT_THU = "2026-12-17"

WEEKLY = """\
    [[jobs]]
    key = "weekly"
    name = "주간보고 초안"
    action = "session"
    prompt = "주간보고 초안을 쓴다"
    when = [{ dow = "thu", at = "08:30" }, { dow = "thu", at = "18:00" }]
    """
AFTER = """\
    [[on.merge]]
    key = "review"
    action = "session"
    prompt = "머지된 것을 훑어라"
    """


@pytest.fixture
def seen(monkeypatch):
    """`run_claude` 대역 — 보낸 글을 모으고 세션 번호를 돌려준다."""
    got = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, **kw: got.append((payload, kw)) or ("l", 0, "backgrounded · abcdef12 · x"))
    return got


@pytest.fixture
def conn_w(conn, tmp_path, monkeypatch):
    """저장소 `rk` 에 매주 작업(스케줄 둘)과 머지 뒤 작업을 선언해 등록하고 `weekly` 를 켠다. 작업이 도는 날은 목요일이다."""
    monkeypatch.setattr(tracker, "today_str", lambda: THU)
    # `run_due` 를 08:31 과 18:01 에 두 번 부르면 그 사이의 매시 50분 잡이 돌 차례다 — 진짜 유닛을 띄우지 않게 한다(이슈 #20710)
    monkeypatch.setitem(batch.RUNNERS, "usage_scan", lambda: (True, "스텁"))
    _register(conn, tmp_path, _manifest(WEEKLY, AFTER))
    batch.sync_repo_jobs(conn, "2026-12-09T01:00:00")
    tracker.batch_set_enabled(conn, _job(conn, "repo.rk.weekly")["id"], True)
    return conn


def _weekly(conn, *, due=THU, days="목", job="repo.rk.weekly", **rep):
    iid = new_issue(conn, "주간 보고 올리기", owner="me", due=due)
    tracker.repeat_put(conn, iid, days=days, job=job, **rep)
    return iid


def _runs(conn, key="repo.rk.weekly"):
    jid = _job(conn, key)["id"]
    return [dict(r) for r in conn.execute("SELECT at, ok, detail FROM batch_run WHERE job_id=? ORDER BY id", (jid,))]


def _sched(conn, at, key="repo.rk.weekly"):
    return next(s for s in tracker.batch_schedules(conn, _job(conn, key)["id"]) if s["at"] == at)


def test_week_gate_launches_with_prefix(conn_w, seen):
    iid = _weekly(conn_w)
    batch.run_due(THU_RUN)
    (payload, _kw), = seen
    lines = payload.split("\n")
    assert lines[0] == mineweek.prefix_line(iid, THU)                    # `{wd_bin}` 은 실행기가 채운다
    assert lines[1] == batch._prefix_line(_sched(conn_w, "08:30"))
    assert lines[2] == "" and payload.endswith("주간보고 초안을 쓴다")
    rep = tracker.repeat_get(conn_w, iid)
    assert rep["draft_due"] == THU and rep["draft_at"]


def test_week_gate_already_launched(conn_w, seen):
    iid = _weekly(conn_w)
    batch.run_due(THU_RUN)
    batch.run_due("2026-12-10T18:01:00")
    assert len(seen) == 1
    last = _runs(conn_w)[-1]
    assert last["ok"] == 1 and last["detail"] == f"게이트 — 발사 안 함: #{iid} 의 12/10(목) 차례로 이미 띄웠다"


def test_week_gate_finished_early(conn_w, seen):
    iid = _weekly(conn_w, due=NEXT_THU)
    batch.run_due(THU_RUN)
    assert not seen
    last = _runs(conn_w)[-1]
    assert last["ok"] == 1 and f"#{iid} 의 이번 차례(12/10(목))는 이미 끝냈다 — 다음은 12/17(목)" in last["detail"]


def test_week_gate_overdue_blocks_next_week(conn_w, seen, monkeypatch):
    iid = _weekly(conn_w, due=THU)
    monkeypatch.setattr(tracker, "today_str", lambda: NEXT_THU)
    batch.run_due("2026-12-17T08:31:00")
    assert not seen
    assert f"#{iid} 의 지난 차례(12/10(목))를 아직 안 끝냈다" in _runs(conn_w)[-1]["detail"]


def test_week_gate_waits_for_round_day_when_job_runs_then(conn_w, seen, monkeypatch):
    """작업이 차례 날(목)에도 돌면 앞선 날(수)의 회차는 안 띄운다 — 문은 켜진 스케줄의 요일을 받는다(최종 리뷰 고침)."""
    jid = _job(conn_w, "repo.rk.weekly")["id"]
    tracker.batch_sched_add(conn_w, jid, "2", "08:30")
    iid = _weekly(conn_w)
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-09")
    batch.run_due("2026-12-09T08:31:00")
    assert not seen
    last = _runs(conn_w)[-1]
    assert last["ok"] == 1 and last["detail"] == f"게이트 — 발사 안 함: #{iid} 의 차례(12/10(목))는 아직이다"


def test_week_gate_eve_when_job_skips_round_day(conn_w, seen, monkeypatch):
    """차례 날(목)에 안 도는 작업은 하루 전(수)에 띄운다 — 반대쪽 회귀 막이."""
    jid = _job(conn_w, "repo.rk.weekly")["id"]
    for s in tracker.batch_schedules(conn_w, jid):
        tracker.batch_sched_delete(conn_w, s["id"])
    tracker.batch_sched_add(conn_w, jid, "2", "08:30")
    iid = _weekly(conn_w)
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-09")
    batch.run_due("2026-12-09T08:31:00")
    (payload, _kw), = seen
    assert payload.split("\n")[0] == mineweek.prefix_line(iid, THU)
    assert tracker.repeat_get(conn_w, iid)["draft_due"] == THU


def test_week_gate_closed(conn_w, seen):
    iid = _weekly(conn_w)
    tracker.update(conn_w, iid, state="done")
    batch.run_due(THU_RUN)
    assert not seen
    assert f"#{iid} 이 닫혀 있다" in _runs(conn_w)[-1]["detail"]


def test_manual_run_counts_as_this_round(conn_w, seen, monkeypatch):
    """08:30 몫이 이미 뜬 뒤(차례가 아닐 때) 누른 「지금 실행」 — 첫 줄은 사람이 눌렀다고 말하고, 이번 차례 표식의 때를
    새로 찍는다. 화면처럼 `now` 없이 부르므로 시계(`tracker._now`)를 박는다 — 안 박으면 목요일 08:30 뒤에 진다(#20491)."""
    iid = _weekly(conn_w)
    batch.run_due(THU_RUN)
    seen.clear()
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-10T09:00:00")
    ok, _detail = batch.run_one(_job(conn_w, "repo.rk.weekly")["id"])
    assert ok is True
    (payload, _kw), = seen
    assert payload.split("\n")[0].startswith(f"이 세션은 관제소 이슈 #{iid} 의 12/10(목) 차례 초안을 만든다.")
    assert payload.split("\n")[1] == batch._manual_prefix_line()
    rep = tracker.repeat_get(conn_w, iid)
    assert rep["draft_due"] == THU and rep["draft_at"] == "2026-12-10T09:00:00"


def test_manual_run_while_due_takes_the_schedule_line(conn_w, seen, monkeypatch):
    """차례일 때(목 08:31, 08:30 몫이 아직 안 떴다) 누른 「지금 실행」은 그 스케줄 몫으로 돈다 — 첫 줄이 스케줄 줄이고
    슬롯을 채워 다음 tick 이 또 띄우지 않는다(`run_one`·`_fire` 주석의 약속). 손으로 눌렀다는 것은 이력의 `[수동] ` 이 남긴다."""
    iid = _weekly(conn_w)
    monkeypatch.setattr(tracker, "_now", lambda: THU_RUN)
    ok, _detail = batch.run_one(_job(conn_w, "repo.rk.weekly")["id"])
    assert ok is True
    (payload, _kw), = seen
    lines = payload.split("\n")
    assert lines[0] == mineweek.prefix_line(iid, THU)
    assert lines[1] == batch._prefix_line(_sched(conn_w, "08:30"))
    assert _runs(conn_w)[-1]["detail"].startswith("[수동] ")
    batch.run_due("2026-12-10T08:40:00")
    assert len(seen) == 1


def test_unlinked_job_unchanged(conn_w, seen):
    """가드 시험 — 어느 이슈도 안 쥔 작업은 보낸 글이 지금과 같다(처음부터 통과)."""
    batch.run_due(THU_RUN)
    (payload, _kw), = seen
    assert payload == batch.prompt_pieces.fill(f"{batch._prefix_line(_sched(conn_w, '08:30'))}\n\n주간보고 초안을 쓴다")


def test_failed_launch_leaves_no_mark(conn_w, monkeypatch, seen):
    iid = _weekly(conn_w)
    real = batch.dispatch.run_claude
    monkeypatch.setattr(batch.dispatch, "run_claude", lambda payload, **kw: ("l", 1, "boom"))
    batch.run_due(THU_RUN)
    rep = tracker.repeat_get(conn_w, iid)
    assert not rep["draft_due"] and not rep["draft_at"]
    # 슬롯이 되돌려져 다음 tick 이 다시 한다 — 그때 표식이 찍힌다.
    monkeypatch.setattr(batch.dispatch, "run_claude", real)
    batch.run_due("2026-12-10T08:41:00")
    assert len(seen) == 1 and tracker.repeat_get(conn_w, iid)["draft_due"] == THU


def test_draft_runs_reads_bg(conn_w, seen):
    iid = _weekly(conn_w)
    batch.run_due(THU_RUN)
    rep = tracker.repeat_get(conn_w, iid)
    runs = batch.draft_runs(conn_w, "repo.rk.weekly", "2026-12-10T00:00:00")
    assert runs and runs[0]["bg"] == "abcdef12" and runs[0]["ok"] is True
    assert runs[0]["first"] == "세션 abcdef12 발사"
    # 이력 시각이 표식의 때 이상이어야 `draft_state` 가 이 발사를 이번 차례의 것으로 센다.
    assert mineweek._stamp(runs[0]["at"]) >= mineweek._stamp(rep["draft_at"])
    # `since` 보다 앞선 이력은 빠지고, 없는 작업은 빈 목록이다.
    assert batch.draft_runs(conn_w, "repo.rk.weekly", "2099-01-01T00:00:00") == []
    assert batch.draft_runs(conn_w, "repo.rk.nope", "2026-12-10T00:00:00") == []


def test_merge_trigger_jobs_ignored(conn_w, seen):
    """가드 시험 — `on.merge` session 작업 키를 손으로 반복 줄에 넣어도 머지 훅 발사 글이 그대로다(처음부터 통과)."""
    iid = _weekly(conn_w, job="repo.rk.review")
    batch.sync_repo_jobs(conn_w, "2026-12-10T01:00:00")
    job = _job(conn_w, "repo.rk.review")
    tracker.batch_set_enabled(conn_w, job["id"], True)
    sched = {"dow": "*", "at": "09:00"}
    ok, _detail, _burn = batch._launch(job, sched, prefix="머지 뒤 작업이다.")
    assert ok is True
    (payload, _kw), = seen
    assert payload == "머지 뒤 작업이다.\n\n머지된 것을 훑어라"
    assert not tracker.repeat_get(conn_w, iid)["draft_due"]

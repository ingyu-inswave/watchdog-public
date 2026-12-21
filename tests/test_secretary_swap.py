"""조수 낮 교체(이슈 #20568 판 2 작업 1) — `secretary.swap_pass`·`run_swap`, 배치 잡 `secretary-swap` 과 10분 tick, 설정 둘.

산 조수는 진짜 등록부 파일과 진짜 기록 파일로 세운다(`helpers.write_session` 의 `status_at`·`started_at`). 판정은 진짜 가드다. 시각은 늘
`NOW`(고정 epoch)를 넘긴다 — 지금 시각에 기대지 않는다.
"""
import json
import os
import time

import batch
import bgtasks
import defaults
import helpers
import pytest
import secretary
import sessguard
import tracker
import transcript
from test_secretary import _body, _issue
from test_secretary_renew import OLD, OTHER, ROWS, _chat, _logs

NOW = 1_800_000_000.0                       # 시험의 「지금」 — 날짜·시각에 기대지 않으려고 고정한다
AT, IDLE = 100_000, 30                      # 공장값
FIRST = 70_000                              # 그 세대의 첫 요청
SOCK = "/s"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    monkeypatch.setattr(transcript, "watch_delivery", lambda mark, text: "")     # 받는 쪽 기록을 기다리지 않는다
    c = tracker.connect()
    yield c
    c.close()


class Sent(list):
    """글을 넣는 자리의 대역 — `(소켓, 글)` 을 쌓는다."""

    def __call__(self, sock, text):
        self.append((sock, text))

    def __bool__(self):                       # 빈 대역도 「준 것」이다 — `post or 기본` 이 진짜 소켓으로 새지 않게
        return True


def _row(ctx, text="x"):
    return {"type": "assistant", "uuid": f"u{ctx}", "timestamp": "2027-01-15T00:00:00.000Z",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}],
                        "usage": {"input_tokens": 1, "cache_creation_input_tokens": ctx - 1, "cache_read_input_tokens": 0}}}


def _live(conn, tmp_path, *, bg=OLD, key=None, first=FIRST, ctx=148_000, quiet_min=34, status="idle", sock=SOCK,
          tail=(), started=1_000, pid=4242, state="doing"):
    """산 조수 하나 → (이슈 번호, sid). 기록은 첫 요청 `first` 와 마지막 `ctx`, 등록부는 `quiet_min` 분 전부터 `status`."""
    iid = _issue(conn, body=_body(*ROWS), **({"key": key} if key else {}))["id"]
    tracker.add_session(conn, iid, "a", "", bg)
    tracker.update(conn, iid, state=state)
    sid = f"{bg}-1111-4222-8333-444444444444"
    helpers.write_session(str(tmp_path / "sessions"), sid, pid=pid, status=status, sock=sock,
                          status_at=int((NOW - quiet_min * 60) * 1000), started_at=started)
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "uuid": "u0", "timestamp": "2027-01-15T00:00:00.000Z", "message": {"role": "user", "content": "시작"}},
            _row(first), _row(110_000), _row(ctx), *tail]
    (proj / f"{sid}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return iid, sid


def _swap(conn, sent=None, **kw):
    sent = Sent() if sent is None else sent
    return secretary.swap_pass(conn, now=NOW, post=sent, **kw), sent


# ── 시킨다 ────────────────────────────────────────────────────────────────


def test_a_quiet_big_secretary_is_told_to_swap(conn, tmp_path):
    iid, _sid = _live(conn, tmp_path)
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (1, 0), lines
    assert [s for s, _t in sent] == [SOCK] and "맥락 148k · 34분 조용" in lines[0]
    assert sent[0][1].startswith(secretary.SWAP_HEAD) and "secretary-ledger" in sent[0][1]
    assert "--day" not in sent[0][1].replace("`--day` 는 붙이지 않는다", "")            # 낮에 「끝」 행을 지우지 않는다
    assert _logs(conn, iid, secretary.SWAP_HEAD) == [f"{secretary.SWAP_HEAD} 세션 {OLD} 에 원장 갱신과 교체를 시켰다 — 맥락 148k · 34분 조용"]
    assert _logs(conn, iid, secretary.RENEW_HEAD) == []


def test_the_day_text_differs_from_the_dawn_text_only_by_head_and_day_flag():
    dawn, day = secretary.renew_text(7, OLD), secretary.renew_text(7, OLD, day=False)
    assert dawn.startswith(secretary.RENEW_HEAD) and "--day` 로 보낸다" in dawn
    assert day.startswith(secretary.SWAP_HEAD) and "--file <원장.md>` 로 보낸다" in day and "--day` 로" not in day
    assert secretary.renew_text(7, OLD, day=True) == dawn
    assert all("답 내용을 대화 글로 쓴다" in t for t in (dawn, day))       # 원장에만 적은 답은 사람이 못 본다(실물에서 한 번 그랬다)


# ── 경계 ──────────────────────────────────────────────────────────────────


def test_context_exactly_at_the_threshold_is_told(conn, tmp_path):
    _live(conn, tmp_path, ctx=AT)
    (n, _bad, _lines), sent = _swap(conn)
    assert n == 1 and len(sent) == 1


def test_context_just_under_the_threshold_is_not(conn, tmp_path):
    _live(conn, tmp_path, ctx=AT - 1)
    (n, _bad, lines), sent = _swap(conn)
    assert n == 0 and sent == [] and "맥락 99k(문턱 100k)" in lines[0]


def test_exactly_the_quiet_minutes_is_told(conn, tmp_path):
    _live(conn, tmp_path, quiet_min=IDLE)
    assert _swap(conn)[0][0] == 1


def test_one_second_short_of_the_quiet_minutes_is_not(conn, tmp_path):
    _live(conn, tmp_path, quiet_min=IDLE - 1 / 60)
    (n, _bad, lines), sent = _swap(conn)
    assert n == 0 and sent == [] and "분 조용하다(30분부터)" in lines[0]


def test_settings_move_the_lines(conn, tmp_path):
    _live(conn, tmp_path, ctx=148_000, quiet_min=20)
    assert _swap(conn)[0][0] == 0
    tracker.setting_set(conn, "secretary.swap_idle", "15")
    assert _swap(conn)[0][0] == 1


# ── 시키지 않는다(까닭마다 하나) ──────────────────────────────────────────

def _plain(**kw):
    """바꾼 값만 다른 산 조수."""
    return lambda conn, tmp_path, monkeypatch: _live(conn, tmp_path, **kw) and None


def _hold(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    tracker.update(conn, iid, state="hold")


def _lease(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    sessguard.open_lease(conn, iid, "relay", OLD, "0f0f0f0f")


def _terminal(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path)
    real = sessguard.registry_rows
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{**r, "kind": "interactive"} for r in real(*a, **k)])


def _unknown_rest(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path, quiet_min=0)
    real = sessguard.registry_rows
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{**r, "status_at": 0} for r in real(*a, **k)])


def _no_ctx(conn, tmp_path, monkeypatch):
    _, sid = _live(conn, tmp_path)
    os.remove(transcript.path_for(sid))


def _limit(conn, tmp_path, monkeypatch):
    limit = {"type": "assistant", "uuid": "lim", "isApiErrorMessage": True, "timestamp": "2027-01-15T01:00:00.000Z",
             "message": {"role": "assistant", "content": [{"type": "text", "text": "You've hit your session limit · resets 7:20pm (Asia/Seoul)"}]}}
    _live(conn, tmp_path, tail=(limit,))


def _bg_tasks(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path)
    monkeypatch.setattr(bgtasks, "running", lambda path, at: {"items": [{"id": "b1"}], "ends": {}, "subs": []})


def _subagent(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path)
    monkeypatch.setattr(bgtasks, "running", lambda path, at: {"items": [], "ends": {}, "subs": [{"id": "a1"}]})


def _bg_unreadable(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path)
    monkeypatch.setattr(bgtasks, "running", lambda path, at: None)


def _human_text(conn, tmp_path, monkeypatch):
    iid, sid = _live(conn, tmp_path)
    _chat(conn, iid, sid, "after", int(NOW) - 3600)


def _told_before(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    tracker.add_log(conn, iid, f"{secretary.SWAP_HEAD} 세션 {OLD} 에 못 시켰다 — 글을 못 넣었다")


def _daily_cap(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 600))
    for n in range(secretary.SWAP_PER_DAY):
        tracker.add_log(conn, iid, f"{secretary.SWAP_HEAD} 세션 {n:08x} 에 원장 갱신과 교체를 시켰다", at=at)


@pytest.mark.parametrize("setup,reason", [
    (_hold, "사람이 보류했다"),
    (_lease, "세대를 바꾸는 중이다"),
    (_terminal, "사람 터미널에 켜져 있다"),
    (_plain(status="busy"), "일하는 중이다"),
    (_unknown_rest, "쉰 때를 모른다"),
    (_plain(quiet_min=5), "5분 조용하다(30분부터)"),
    (_no_ctx, "맥락을 못 읽었다"),
    (_plain(ctx=62_000, first=50_000), "맥락 62k(문턱 100k)"),
    (_plain(ctx=101_000, first=82_000), "갓 뜬 세대다(첫 요청 82k, 지금 101k)"),
    (_limit, "한도나 로그인 끊김으로 서 있다"),
    (_bg_tasks, "배경 작업이 돈다"),
    (_subagent, "배경 작업이 돈다"),
    (_bg_unreadable, "배경 작업을 못 읽었다"),
    (_human_text, "사람이 보낸 글이 먼저다"),
    (_told_before, "이 세대엔 이미 시켰다"),
    (_daily_cap, "오늘 상한(6번)"),
])
def test_each_reason_keeps_the_secretary_alone(conn, tmp_path, monkeypatch, setup, reason):
    """까닭마다 하나 — 글 0, 이력 0(tick), 줄에는 까닭이 선다."""
    setup(conn, tmp_path, monkeypatch)
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 0) and sent == [] and any(reason in ln for ln in lines), lines
    batch.ensure_catalog_jobs(conn)
    assert batch.secretary_swap_tick(NOW) == (0, "")
    job = tracker.batch_job_by_key(conn, "secretary-swap")
    assert conn.execute("SELECT COUNT(*) FROM batch_run WHERE job_id=?", (job["id"],)).fetchone()[0] == 0


def test_a_stopped_secretary_is_left_to_the_dawn_swap(conn, tmp_path):
    iid = _issue(conn, body=_body(*ROWS))["id"]
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.update(conn, iid, state="doing")
    (n, _bad, lines), sent = _swap(conn)
    assert n == 0 and sent == [] and "꺼져 있다" in lines[0]


def _dawn(conn, minutes, *, enabled=1):
    """새벽 교체 잡의 스케줄을 `NOW` 에서 `minutes` 분 뒤로 옮긴다."""
    batch.ensure_catalog_jobs(conn)
    job = tracker.batch_job_by_key(conn, "secretary-renew")
    conn.execute("UPDATE batch_schedule SET dow='*', at=? WHERE job_id=?",
                 (time.strftime("%H:%M", time.localtime(NOW + minutes * 60)), job["id"]))
    conn.execute("UPDATE batch_job SET enabled=? WHERE id=?", (enabled, job["id"]))
    conn.commit()


@pytest.mark.parametrize("minutes,told", [(31, 1), (30, 0), (1, 0), (-5, 0), (-10, 1)])
def test_the_dawn_swap_nearby_goes_first(conn, tmp_path, minutes, told):
    _live(conn, tmp_path)
    _dawn(conn, minutes)
    (n, _bad, lines), sent = _swap(conn)
    assert n == len(sent) == told and (told or "곧 새벽 교체다" in lines[0]), lines


def test_a_dawn_job_that_is_off_does_not_hold_the_day_swap(conn, tmp_path):
    _live(conn, tmp_path)
    _dawn(conn, 10, enabled=0)
    assert _swap(conn)[0][0] == 1


@pytest.mark.parametrize("ago,bg,told", [(10, OLD, 0), (31, OLD, 1), (10, OTHER, 1)])
def test_a_generation_just_told_at_dawn_is_left_alone(conn, tmp_path, ago, bg, told):
    iid, _ = _live(conn, tmp_path)
    tracker.add_log(conn, iid, f"{secretary.RENEW_HEAD} 세션 {bg} 에 원장 갱신과 교체를 시켰다",
                    at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - ago * 60)))
    (n, _bad, lines), sent = _swap(conn)
    assert n == len(sent) == told and (told or "방금 새벽 교체를 시켰다" in lines[0]), lines


# ── 세대마다 한 번 ────────────────────────────────────────────────────────


def test_the_same_generation_is_told_only_once(conn, tmp_path):
    iid, _ = _live(conn, tmp_path)
    sent = Sent()
    assert _swap(conn, sent)[0][0] == 1
    (n, _bad, lines), _ = _swap(conn, sent)
    assert n == 0 and len(sent) == 1 and "이미 시켰다" in lines[0]
    assert len(_logs(conn, iid, secretary.SWAP_HEAD)) == 1


def test_a_failed_delivery_is_not_retried_for_that_generation(conn, tmp_path):
    iid, _ = _live(conn, tmp_path, sock="")
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 1) and sent == [] and "수신 소켓이 없다" in lines[0]
    assert _logs(conn, iid, secretary.SWAP_HEAD) == [
        f"{secretary.SWAP_HEAD} 세션 {OLD} 에 못 시켰다 — 조수(세션 {OLD})에 글을 못 넣었다 — 수신 소켓이 없다"]
    helpers.write_session(str(tmp_path / "sessions"), f"{OLD}-1111-4222-8333-444444444444", pid=4242, status="idle", sock=SOCK,
                          status_at=int((NOW - 2040) * 1000), started_at=1_000)      # 소켓이 돌아와도
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 0) and sent == [] and "이미 시켰다" in lines[0]


def test_a_text_held_for_approval_is_a_failure_and_not_repeated(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    monkeypatch.setattr(transcript, "watch_delivery", lambda mark, text: "held")
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 1) and len(sent) == 1 and "낮 글이 조수" in lines[0] and "승인 창" in lines[0]
    assert _logs(conn, iid, secretary.SWAP_HEAD)[0].startswith(f"{secretary.SWAP_HEAD} 세션 {OLD} 에 못 시켰다")
    assert _swap(conn, sent)[0][:2] == (0, 0) and len(sent) == 1


def test_a_new_generation_is_a_new_chance(conn, tmp_path):
    iid, _ = _live(conn, tmp_path)
    sent = Sent()
    _swap(conn, sent)
    os.remove(tmp_path / "sessions" / "4242.json")                                # 옛 세대는 사라졌다
    tracker.add_session(conn, iid, "b", "", OTHER)
    sid = f"{OTHER}-1111-4222-8333-444444444444"
    helpers.write_session(str(tmp_path / "sessions"), sid, pid=4343, status="idle", sock="/s2", status_at=int((NOW - 3000) * 1000), started_at=2_000)
    (tmp_path / "projects" / "p" / f"{sid}.jsonl").write_text("\n".join(json.dumps(r) for r in (_row(60_000), _row(130_000))) + "\n", encoding="utf-8")
    (n, _bad, _lines), _ = _swap(conn, sent)
    assert n == 1 and [s for s, _t in sent] == [SOCK, "/s2"]


def test_the_daily_cap_counts_failures_too(conn, tmp_path):
    iid, _ = _live(conn, tmp_path)
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 600))
    for n in range(secretary.SWAP_PER_DAY - 1):
        tracker.add_log(conn, iid, f"{secretary.SWAP_HEAD} 세션 {n:08x} 에 못 시켰다 — x", at=at)
    assert _swap(conn)[0][0] == 1                                                 # 상한 바로 밑이면 시킨다


def test_yesterdays_swaps_do_not_count_against_today(conn, tmp_path):
    iid, _ = _live(conn, tmp_path)
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 86400))
    for n in range(secretary.SWAP_PER_DAY + 2):
        tracker.add_log(conn, iid, f"{secretary.SWAP_HEAD} 세션 {n:08x} 에 원장 갱신과 교체를 시켰다", at=at)
    assert _swap(conn)[0][0] == 1


# ── 끄기 ──────────────────────────────────────────────────────────────────


def test_swap_at_zero_does_nothing(conn, tmp_path):
    _live(conn, tmp_path)
    tracker.setting_set(conn, "secretary.swap_at", "0")
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 0) and sent == [] and lines == ["설정에서 낮 교체를 껐다"]


def test_no_secretary_says_what_the_dawn_job_says(conn):
    assert secretary.run_swap() == (True, "열린 조수 이슈가 없다 — 할 일이 없다") == secretary.run_batch()


def test_the_job_off_or_its_schedule_off_does_nothing(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path)
    monkeypatch.setattr(secretary.dispatch, "post_chat", sent := Sent())
    assert batch.secretary_swap_tick(NOW) == (0, "")                              # 아직 안 심은 잡
    batch.ensure_catalog_jobs(conn)
    job = tracker.batch_job_by_key(conn, "secretary-swap")
    conn.execute("UPDATE batch_job SET enabled=0 WHERE id=?", (job["id"],))
    conn.commit()
    assert batch.secretary_swap_tick(NOW) == (0, "") and sent == []
    conn.execute("UPDATE batch_job SET enabled=1 WHERE id=?", (job["id"],))
    conn.execute("UPDATE batch_schedule SET enabled=0 WHERE job_id=?", (job["id"],))
    conn.commit()
    assert batch.secretary_swap_tick(NOW) == (0, "") and sent == []


# ── 배치 ──────────────────────────────────────────────────────────────────


def test_catalog_job_is_a_command_with_its_own_runner():
    item = batch.CATALOG["secretary-swap"]
    assert (item["action"], item["seed"], item.get("seed_enabled", True)) == ("command", [("*", "13:30")], True)
    assert batch.RUNNERS[item["run"]] is secretary.run_swap
    assert batch.CATALOG["secretary-renew"]["seed"] == [("*", "04:30")]


def test_tick_leaves_one_history_line_for_a_swap(conn, tmp_path, monkeypatch):
    iid, _ = _live(conn, tmp_path)
    monkeypatch.setattr(secretary.dispatch, "post_chat", sent := Sent())
    batch.ensure_catalog_jobs(conn)
    n, summary = batch.secretary_swap_tick(NOW)
    job = tracker.batch_job_by_key(conn, "secretary-swap")
    runs = conn.execute("SELECT ok, detail FROM batch_run WHERE job_id=?", (job["id"],)).fetchall()
    assert n == 1 and len(sent) == 1 and len(runs) == 1 and runs[0]["ok"] == 1
    assert runs[0]["detail"] == f"[10분 차례] {summary}" and f"#{iid} " in summary
    assert batch.secretary_swap_tick(NOW) == (0, "")                              # 같은 세대는 이력을 또 남기지 않는다
    assert conn.execute("SELECT COUNT(*) FROM batch_run WHERE job_id=?", (job["id"],)).fetchone()[0] == 1


def test_the_batch_tick_calls_it_between_wake_and_limit_wake():
    """`python3 batch.py` 로만 도는 블록이라 import 로는 안 돈다 — 부르는 줄이 지워지면 낮 교체가 조용히 안 돈다."""
    with open(batch.__file__, encoding="utf-8") as f:
        src = f.read()
    main = src[src.index('if __name__ == "__main__":\n    # 실패가 있으면'):]
    assert main.index("= wake_tick(_now_arg)") < main.index("= secretary_swap_tick(_now_arg)") < main.index("= limit_wake(_now_arg)")


def test_tick_without_a_time_uses_the_present(conn, monkeypatch):
    """배치 tick 은 시각을 안 주거나(None) 날짜 글을 준다 — 둘 다 지금으로 본다."""
    batch.ensure_catalog_jobs(conn)
    seen = []
    monkeypatch.setattr(secretary, "swap_pass", lambda conn, *, now, quiet: seen.append(now) or (0, 0, []))
    for arg in (None, "2027-01-15T17:00:00"):
        assert batch.secretary_swap_tick(arg) == (0, "")
    assert len(seen) == 2 and all(abs(t - time.time()) < 60 for t in seen)


def test_tick_records_a_failure_as_a_failed_run(conn, tmp_path):
    _live(conn, tmp_path, sock="")
    batch.ensure_catalog_jobs(conn)
    n, summary = batch.secretary_swap_tick(NOW)
    job = tracker.batch_job_by_key(conn, "secretary-swap")
    run = conn.execute("SELECT ok, detail FROM batch_run WHERE job_id=?", (job["id"],)).fetchone()
    assert n == 0 and run["ok"] == 0 and run["detail"] == f"[10분 차례] {summary}" and "수신 소켓이 없다" in summary
    assert batch.secretary_swap_tick(NOW) == (0, "")                              # 못 한 세대도 다시 시키지 않는다
    assert conn.execute("SELECT COUNT(*) FROM batch_run WHERE job_id=?", (job["id"],)).fetchone()[0] == 1


def test_run_now_answers_every_secretary_with_a_line(conn, tmp_path, monkeypatch):
    _live(conn, tmp_path, key="aa", bg=OLD, quiet_min=5)
    _live(conn, tmp_path, key="bb", bg=OTHER, pid=4343)
    monkeypatch.setattr(secretary.dispatch, "post_chat", Sent())
    ok, line = secretary.run_swap(now=NOW)
    assert ok and line.count("; ") == 1 and "5분 조용하다" in line and "교체를 시켰다" in line


# ── 한 조수의 탈 ──────────────────────────────────────────────────────────


def test_one_secretary_failing_does_not_stop_the_other(conn, tmp_path, monkeypatch):
    a, _ = _live(conn, tmp_path, key="aa", bg=OLD)
    b, _ = _live(conn, tmp_path, key="bb", bg=OTHER, pid=4343)
    real = secretary._swap_why

    def why(conn, row, **kw):
        if row["id"] == a:
            raise tracker.sqlite3.OperationalError("database is locked")
        return real(conn, row, **kw)
    monkeypatch.setattr(secretary, "_swap_why", why)
    (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (1, 1) and len(sent) == 1 and any("database is locked" in ln for ln in lines)
    assert len(_logs(conn, b, secretary.SWAP_HEAD)) == 1 and _logs(conn, a, secretary.SWAP_HEAD) == []     # 탈난 쪽은 다음 tick 이 다시 본다


def test_a_lock_held_elsewhere_ends_the_pass_without_telling(conn, tmp_path):
    _live(conn, tmp_path)
    with open(f"{tracker.DB_PATH}.secretary-swap.lock", "a", encoding="utf-8") as f:
        secretary.fcntl.flock(f, secretary.fcntl.LOCK_EX)
        (n, bad, lines), sent = _swap(conn)
    assert (n, bad) == (0, 0) and sent == [] and lines == ["다른 회차가 보는 중이다"]
    assert _swap(conn)[0][0] == 1                                                 # 놓은 뒤에는 본다


# ── 설정 ──────────────────────────────────────────────────────────────────


def test_the_two_settings_and_their_card():
    assert ("secretary", "조수") in defaults.GROUPS
    assert defaults.keys("secretary") == ("secretary.swap_at", "secretary.swap_idle")
    assert defaults.factory("secretary") == {"secretary.swap_at": "100000", "secretary.swap_idle": 30}
    assert defaults.choices("secretary.swap_at") == ("0", "80000", "100000", "120000", "150000", "200000")
    assert defaults.coerce("secretary.swap_at", "123456") == "100000" and defaults.coerce("secretary.swap_at", "0") == "0"
    assert defaults.coerce("secretary.swap_idle", "46") == 30 and defaults.coerce("secretary.swap_idle", "45") == 45
    assert defaults.coerce("secretary.swap_idle", "10") == 10 and defaults.coerce("secretary.swap_idle", "9") == 30


# ── 기록 도우미 ───────────────────────────────────────────────────────────


def test_first_ctx_stops_at_the_first_value(tmp_path):
    p = tmp_path / "t.jsonl"
    synthetic = {**_row(5), "message": {**_row(5)["message"], "model": transcript.SYNTHETIC}}
    p.write_text("\n".join(["깨진 줄", json.dumps({"type": "user"}), json.dumps(synthetic), json.dumps(_row(82_000)), json.dumps(_row(9))]) + "\n",
                 encoding="utf-8")
    assert transcript.first_ctx(str(p)) == 82_000
    assert transcript.first_ctx(str(tmp_path / "없다.jsonl")) is None
    (tmp_path / "e.jsonl").write_text(json.dumps({"type": "user"}) + "\n", encoding="utf-8")
    assert transcript.first_ctx(str(tmp_path / "e.jsonl")) is None
    assert transcript.ctx_of(_row(148_000)) == 148_000 and transcript.ctx_of is transcript._ctx_of

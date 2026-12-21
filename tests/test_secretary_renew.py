"""조수 새벽 교체(이슈 #20111 판 2) — 배치 잡 `secretary-renew`, 하루 접기(`secretary-ledger --day`), 꺼진 조수의 줄."""
import datetime
import json
import runpy

import batch
import console
import flow
import helpers
import issues
import peersock
import pytest
import secretary
import secretary_ledger
import sessguard
import sessionchat
import sessionctl
import tracker
import transcript
import work
from test_secretary import BG, _body, _issue, _ok_launch, places, reg  # noqa: F401 — 픽스처

OLD = "0d0d0d0d"
ROWS = ("| 12-08 17:36 | 로그 정리 | 진행 | — | 남은 두 곳을 본다 |", "| 12-08 18:02 | 메뉴 글자 | 넘김 | #20115 | 닫히면 알린다 |",
        "| 12-08 19:05 | 머지 큐 상태 | 끝 | — | — |", "| 12-08 19:30 | \\| 끝 \\| 글자 | 끝 | — | — |")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _secretary(conn, *rows, bg=OLD):
    iid = _issue(conn, body=_body(*rows))["id"]
    tracker.add_session(conn, iid, "a", "", bg)
    tracker.update(conn, iid, state="doing")
    return iid


def _status(monkeypatch, status, sock="/s"):
    """산 세션의 등록부 상태와 소켓을 바꾼다."""
    real = sessguard.registry_rows
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda *a, **k: [{**r, "status": status, "sock": sock} for r in real(*a, **k)])
    return real


def _logs(conn, iid, head):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(head)]


def _renew(conn, calls=None, sent=None, **kw):
    sent = [] if sent is None else sent
    return secretary.renew(conn, launch=_ok_launch([] if calls is None else calls), post=lambda sock, text: sent.append((sock, text)), **kw)


def _jobs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='secretary_renew' ORDER BY id")]


# ── 배치 ────────────────────────────────────────────────────────────────


def test_catalog_job_runs_the_renewal(conn, monkeypatch):
    item = batch.CATALOG["secretary-renew"]
    assert (item["action"], item["seed"], item.get("seed_enabled", True)) == ("command", [("*", "04:30")], True)
    assert batch.RUNNERS[item["run"]] is secretary.run_batch
    batch.ensure_catalog_jobs(conn)
    assert tracker.batch_job_by_key(conn, "secretary-renew")["enabled"]
    (ok, line), state, _ = batch.run_plugin_job({"job": "secretary-renew"})
    assert ok and state == "done" and "할 일이 없다" in line                  # 조수를 안 쓰는 관제소 — 이슈를 만들지 않는다
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0


# ── 저장소마다 조수(이슈 #20243 작업 3) ────────────────────────────────────

OTHER = "0e0e0e0e"


def _keyed(conn, key, bg, *rows, tags=None):
    """열쇠 `key` 의 조수 이슈와 그 세대 `bg`. `tags` 를 주면 그 태그 그대로(빈 열쇠 옛 조수)."""
    iid = _issue(conn, body=_body(*(rows or ROWS)), key=key, tags=tags)["id"]
    if bg:
        tracker.add_session(conn, iid, "a", "", bg)
    tracker.update(conn, iid, state="doing")
    return iid


def _each(monkeypatch, **status):
    """산 세션마다 등록부 상태를 따로 준다(`bg=상태`), 소켓은 `/s/<bg>`."""
    real = sessguard.registry_rows
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda *a, **k: [{**r, "status": status.get(r["bg"], "idle"), "sock": f"/s/{r['bg']}"} for r in real(*a, **k)])


def _sent(monkeypatch):
    sent = []
    monkeypatch.setattr(secretary.dispatch, "post_chat", lambda sock, text: sent.append((sock, text)))
    return sent


def test_batch_renews_each_open_secretary(conn, places, reg, monkeypatch):  # noqa: F811
    a, b = _keyed(conn, "aa", OLD), _keyed(conn, "bb", OTHER)
    reg(OLD, OTHER)
    _each(monkeypatch)
    sent = _sent(monkeypatch)
    ok, line = secretary.run_batch()
    assert ok and sorted(s for s, _t in sent) == [f"/s/{OLD}", f"/s/{OTHER}"]
    assert f"#{a} " in line and f"#{b} " in line and "; " in line
    for iid, bg in ((a, OLD), (b, OTHER)):
        assert _logs(conn, iid, secretary.RENEW_HEAD) == [f"{secretary.RENEW_HEAD} 세션 {bg} 에 원장 갱신과 교체를 시켰다"]


def test_batch_skips_repo_without_secretary(conn, places, reg, monkeypatch):  # noqa: F811
    places("bb")
    _keyed(conn, "aa", OLD)
    reg(OLD)
    _each(monkeypatch)
    sent = _sent(monkeypatch)
    assert secretary.run_batch()[0] and len(sent) == 1
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1          # bb 조수를 만들지 않는다


def test_busy_one_is_queued_alone(conn, places, reg, monkeypatch):  # noqa: F811
    a, _b = _keyed(conn, "aa", OLD), _keyed(conn, "bb", OTHER)
    reg(OLD, OTHER)
    _each(monkeypatch, **{OLD: "busy"})
    sent = _sent(monkeypatch)
    ok, line = secretary.run_batch()
    assert ok and [s for s, _t in sent] == [f"/s/{OTHER}"] and "일하는 중" in line
    job, = _jobs(conn)
    assert job["issue_id"] == a and json.loads(job["payload"])["iid"] == a and json.loads(job["payload"])["bg"] == OLD
    secretary.run_batch()
    assert len(_jobs(conn)) == 1                                                  # 같은 조수 몫 대기 일은 하나다


def test_keyless_secretary_without_session_fails_alone(conn, places, reg, monkeypatch):  # noqa: F811
    old = _keyed(conn, "", "", tags=secretary_ledger.TAG)
    b, calls = _keyed(conn, "bb", OTHER), []
    reg(OTHER)
    _each(monkeypatch)
    sent = _sent(monkeypatch)
    monkeypatch.setattr(issues, "_launch_core", _ok_launch(calls))
    ok, line = secretary.run_batch()
    assert not ok and [s for s, _t in sent] == [f"/s/{OTHER}"] and calls == []
    assert f"#{old} 조수를 띄우지 못했다" in line and len(_logs(conn, b, secretary.RENEW_HEAD)) == 1


def test_one_secretary_error_does_not_stop_the_rest(conn, places, reg, monkeypatch):  # noqa: F811
    a, b = _keyed(conn, "aa", OLD), _keyed(conn, "bb", OTHER)
    reg(OLD, OTHER)
    _each(monkeypatch)
    sent, real = _sent(monkeypatch), secretary.renew

    def first_locked(c, iid=None, **kw):
        if iid == a:
            raise secretary.sqlite3.OperationalError("database is locked")
        return real(c, iid=iid, **kw)
    monkeypatch.setattr(secretary, "renew", first_locked)
    ok, line = secretary.run_batch()
    assert not ok and f"#{a} 새벽 교체 오류 — database is locked" in line and f"#{b} " in line
    assert [s for s, _t in sent] == [f"/s/{OTHER}"] and len(_logs(conn, b, secretary.RENEW_HEAD)) == 1


def test_run_renew_reads_old_payload(conn, places, reg, monkeypatch):  # noqa: F811
    _a, b = _keyed(conn, "aa", OTHER), _keyed(conn, "bb", OLD)
    reg(OLD, OTHER)
    _each(monkeypatch)
    sent = _sent(monkeypatch)
    jid = work.enqueue(conn, secretary.RENEW_KIND, {"bg": OLD, "give_up": work._now(60)}, executor_id=work.LOCAL_EXECUTOR,
                       not_before=work._now())                                   # 판 1 앞에 넣은 옛 대기 일 — 이슈 번호가 없다
    assert work.run_queued(conn) == [jid] and _jobs(conn)[0]["state"] == "done"
    assert [s for s, _t in sent] == [f"/s/{OLD}"] and len(_logs(conn, b, secretary.RENEW_HEAD)) == 1


def test_renew_one_issue_only(conn, places, reg, monkeypatch):  # noqa: F811
    a = _keyed(conn, "aa", OLD)
    reg(OLD)
    _each(monkeypatch)
    sent = _sent(monkeypatch)
    plain = _issue(conn, key="bb", tags="관제소")["id"]
    assert secretary.renew(conn, iid=plain) == ("ok", f"#{plain} 은 열린 조수가 아니다 — 할 일이 없다", "") and sent == []
    assert secretary.renew(conn, iid=a)[0] == "ok" and len(sent) == 1


# ── 산 조수 ──────────────────────────────────────────────────────────────


def test_idle_secretary_is_told_once_and_the_text_is_not_a_human_one(conn, places, reg, monkeypatch):  # noqa: F811
    iid, calls, sent = _secretary(conn, *ROWS), [], []
    reg(OLD)
    _status(monkeypatch, "idle")
    how, line, bg = _renew(conn, calls, sent)
    assert (how, bg, calls) == ("ok", OLD, []) and OLD in line
    (sock, text), = sent
    assert sock == "/s" and f"secretary-ledger {iid} --file <원장.md> --day" in text and f"handoff-relay --ledger {iid}" in text
    assert text.startswith(secretary.RENEW_HEAD) and "{wd_bin}" in text       # 자리표시는 실행기가 채운다
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0
    assert len(_logs(conn, iid, secretary.RENEW_HEAD)) == 1
    assert "| 끝 |" in tracker.get(conn, iid)["body"]                         # 산 조수의 원장은 조수가 접는다


def test_busy_secretary_is_told_after_the_turn(conn, places, reg, monkeypatch):  # noqa: F811
    iid, sent = _secretary(conn, *ROWS), []
    reg(OLD)
    real = _status(monkeypatch, "busy")
    monkeypatch.setattr(secretary.dispatch, "post_chat", lambda sock, text: sent.append(text))
    assert secretary.run_batch()[0] and secretary.run_batch()[0]
    job, = _jobs(conn)                                                       # 두 번 눌러도 일은 하나다
    assert work.run_queued(conn) == [job["id"]] and sent == [] and _jobs(conn)[0]["state"] == "queued"
    monkeypatch.setattr(sessguard, "registry_rows", real)
    _status(monkeypatch, "idle")
    assert work.run_queued(conn, now=work._now(60)) == [job["id"]]
    assert len(sent) == 1 and _jobs(conn)[0]["state"] == "done" and len(_logs(conn, iid, secretary.RENEW_HEAD)) == 1


def test_waiting_ends_when_replaced_or_too_late(conn, places, reg, monkeypatch):  # noqa: F811
    iid, sent = _secretary(conn, *ROWS), []
    monkeypatch.setattr(secretary.dispatch, "post_chat", lambda sock, text: sent.append(text))
    reg(OLD)
    _status(monkeypatch, "busy")
    (ok, why), state, _ = secretary.run_renew({"bg": OLD, "give_up": work._now(-1)})
    assert not ok and state == "failed" and _logs(conn, iid, secretary.RENEW_HEAD) == [f"{secretary.RENEW_HEAD} 못 했다 — {why}"]
    tracker.add_session(conn, iid, "b", "", BG)
    reg(BG)                                                                   # 그 사이 조수가 스스로 넘겼다
    (ok, why), state, _ = secretary.run_renew({"bg": OLD, "give_up": work._now(60)})
    assert ok and state == "done" and "이미 다음 세대로" in why and sent == []


def _chat(conn, iid, sid, state, updated):
    conn.execute("INSERT INTO issue_session_chat (issue_id, sid, mid, mode, text, created, state, updated) VALUES (?,?,?,?,?,?,?,?)",
                 (iid, sid, f"m{state}{updated}", "after", "다음 부탁", updated, state, updated))
    conn.commit()


@pytest.mark.parametrize("state,ago,first", [("after", 3600, True), ("sent", 3, True), ("sent", 60, False), ("failed", 3600, False)])
def test_a_waiting_human_text_goes_before_the_dawn_text(conn, places, reg, monkeypatch, state, ago, first):  # noqa: F811
    iid, sent = _secretary(conn, *ROWS), []
    reg(OLD)
    _status(monkeypatch, "idle")
    _chat(conn, iid, sessguard.live_bound(conn, iid, sessguard.registry_rows())[0]["sid"], state, work._now(-ago))
    assert _renew(conn, None, sent)[0] == ("busy" if first else "ok") and len(sent) == (0 if first else 1)


def test_the_dawn_text_holds_back_a_human_text_and_clears_a_stop(conn, places, reg, monkeypatch):  # noqa: F811
    iid, freed = _secretary(conn, *ROWS), []
    reg(OLD)
    _status(monkeypatch, "idle")
    sid = sessguard.live_bound(conn, iid, sessguard.registry_rows())[0]["sid"]
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    monkeypatch.setattr(sessionctl, "release", lambda c, x: freed.append(x))
    assert _renew(conn)[0] == "ok" and freed == [sid]
    assert sessionchat._after_recent(sid, secretary.time.monotonic())         # 뒤따르는 「끝난 뒤 보내기」가 다음 턴을 기다린다


def test_a_text_held_for_approval_is_a_failure(conn, places, reg, monkeypatch):  # noqa: F811
    iid, seen = _secretary(conn, *ROWS), []
    reg(OLD)
    _status(monkeypatch, "idle")
    monkeypatch.setattr(transcript, "watch_delivery", lambda mark, text: seen.append(text) or "held")
    how, line, _ = _renew(conn)
    assert how == "fail" and "승인 창" in line and _logs(conn, iid, secretary.RENEW_HEAD) == []
    assert "{wd_bin}" not in seen[0]                                          # 받는 쪽 기록에는 채운 글이 선다


def test_a_db_error_is_tried_again_until_the_deadline(conn, places, reg, monkeypatch):  # noqa: F811
    iid = _secretary(conn, *ROWS)

    def locked(*a, **k):
        raise secretary.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(secretary, "renew", locked)
    assert secretary.run_renew({"bg": OLD, "give_up": work._now(60)})[1] == "held"
    assert secretary.run_renew({"bg": OLD, "give_up": work._now(-1)})[1] == "failed"
    assert len(_logs(conn, iid, secretary.RENEW_HEAD)) == 1


def test_a_waiting_renewal_survives_a_console_restart(conn, places, reg, monkeypatch):  # noqa: F811
    _secretary(conn, *ROWS)
    reg(OLD)
    _status(monkeypatch, "busy")
    secretary.run_batch()
    conn.execute("UPDATE work SET state='started', lease_until=?", (work._now(-5),))     # 처리 도중 콘솔이 꺼졌다
    conn.commit()
    assert work.run_queued(conn) == [_jobs(conn)[0]["id"]] and _jobs(conn)[0]["state"] == "queued"


def test_no_second_handover_while_one_is_open(conn, places, reg, monkeypatch):  # noqa: F811
    iid, calls, sent = _secretary(conn), [], []
    tracker.attach_session(conn, iid, BG, {}, origin="inherit")
    sessguard.open_lease(conn, iid, "relay", OLD, BG)
    reg(OLD, BG)
    how, line, _ = _renew(conn, calls, sent)
    assert how == "ok" and "바꾸는 중" in line and calls == sent == []


def test_guest_or_unreachable_secretary_is_a_failure(conn, places, reg, monkeypatch):  # noqa: F811
    iid, calls = _secretary(conn), []
    reg(OLD)
    _status(monkeypatch, "idle", sock="")
    assert _renew(conn, calls)[0] == "fail"
    _status(monkeypatch, "idle")

    def broken(sock, text):
        raise peersock.PeerError("연결 실패")
    assert secretary.renew(conn, post=broken)[:2] == ("fail", f"#{iid} 조수(세션 {OLD})에 글을 못 넣었다 — 연결 실패")
    tracker.attach_session(conn, iid, BG, {}, origin="attach")
    reg(BG)
    assert _renew(conn, calls)[0] == "fail" and calls == []                   # 붙기만 한 세션에 시키지도, 그 위에 띄우지도 않는다
    assert _logs(conn, iid, secretary.RENEW_HEAD) == []


# ── 꺼진 조수 ─────────────────────────────────────────────────────────────


def test_a_gone_secretary_starts_from_the_folded_ledger(conn, places, reg):  # noqa: F811
    iid, calls = _secretary(conn, *ROWS), []
    how, line, bg = _renew(conn, calls)
    assert (how, bg) == ("ok", BG) and f"세션 {BG}" in line
    (got, _opts, prompt), = calls
    assert got == iid and "로그 정리" in prompt and "조수 2세대" in prompt
    table = secretary_ledger.section(tracker.get(conn, iid)["body"])
    assert table == "\n".join([secretary_ledger.EMPTY, *ROWS[:2]]) and "머지 큐 상태" not in prompt.rsplit("## 조수 원장", 1)[1]
    day, = _logs(conn, iid, secretary_ledger.DAY_HEAD)
    assert day.endswith("끝 2 · 넘김 1 · 열린 일 2") and _logs(conn, iid, secretary_ledger.LOG_HEAD) == []


def test_a_secretary_missed_by_the_first_look_is_not_folded(conn, places, reg, monkeypatch):  # noqa: F811
    iid, calls = _secretary(conn, *ROWS), []
    reg(OLD)
    real, n = sessguard.check_start, []
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: n.append(1) or (sessguard.Verdict(True) if len(n) == 1 else real(*a, **k)))
    before = tracker.get(conn, iid)["body"]
    how, _line, bg = _renew(conn, calls)
    assert (how, bg, calls) == ("busy", OLD, []) and len(n) > 1                # 「띄웠다」로 끝내지 않고 다시 본다
    assert tracker.get(conn, iid)["body"] == before and _logs(conn, iid, secretary_ledger.DAY_HEAD) == []


def test_a_broken_table_is_left_alone_and_still_starts(conn, places, reg):  # noqa: F811
    iid, calls = _secretary(conn, "| 깨진 | 행 |"), []
    before = tracker.get(conn, iid)["body"]
    assert _renew(conn, calls)[0] == "ok" and len(calls) == 1
    assert tracker.get(conn, iid)["body"] == before and _logs(conn, iid, secretary_ledger.DAY_HEAD) == []


@pytest.mark.parametrize("change", [{"state": "hold"}, {"archived_until": "2999-01-01"},
                                    {"tags": f"{secretary_ledger.TAG},{tracker.NO_LAUNCH_TAG}"}, {"state": "done"}])
def test_a_secretary_put_away_by_a_person_is_not_started(conn, places, reg, change):  # noqa: F811
    iid, calls = _secretary(conn, *ROWS), []
    conn.execute(f"UPDATE issue SET {', '.join(f'{k}=?' for k in change)} WHERE id=?", (*change.values(), iid))
    conn.commit()
    assert _renew(conn, calls)[0] == "ok" and calls == [] and _logs(conn, iid, secretary_ledger.DAY_HEAD) == []


def test_open_cards_do_not_hold_the_new_generation(conn, places, reg):  # noqa: F811
    iid, calls = _secretary(conn, *ROWS), []
    tracker.add_log(conn, iid, "[결정 필요] 옛 로그 지우기 — 디스크가 찼다 — 1) 지운다 — 사라진다 2) 둔다 — 그대로다 · 기본값(답 없으면): 없음 — 기다린다")
    assert _renew(conn, calls)[0] == "ok" and len(calls) == 1


def test_launch_failure_is_a_failure(conn, places, reg):  # noqa: F811
    iid = _secretary(conn, *ROWS)
    how, line, _ = secretary.renew(conn, launch=lambda *a: issues.LaunchResult("fail", reason="ssh 실패"))
    assert how == "fail" and f"#{iid}" in line and "ssh 실패" in line
    assert _renew(conn)[0] == "ok" and len(_logs(conn, iid, secretary_ledger.DAY_HEAD)) == 1   # 다시 돌려도 하루는 한 줄이다


# ── 하루 접기 ─────────────────────────────────────────────────────────────


def test_day_flag_counts_and_drops_done_rows(conn):
    iid = _secretary(conn)
    text = "\n".join([secretary_ledger.EMPTY, *ROWS])
    code, said = issues.handle_secretary_ledger_api(iid, text, day=True)
    day, = _logs(conn, iid, secretary_ledger.DAY_HEAD)
    assert code == 200 and day in said and day.endswith("끝 2 · 넘김 1 · 열린 일 2")
    assert secretary_ledger.section(tracker.get(conn, iid)["body"]) == "\n".join([secretary_ledger.EMPTY, *ROWS[:2]])
    assert len(_logs(conn, iid, secretary_ledger.LOG_HEAD)) == 1              # 교체 허가가 보는 「갱신」 줄도 남는다
    assert issues.handle_secretary_ledger_api(iid, text)[0] == 200            # 낮의 갱신은 「끝」 행을 그대로 둔다
    assert "머지 큐 상태" in tracker.get(conn, iid)["body"] and len(_logs(conn, iid, secretary_ledger.DAY_HEAD)) == 1


def test_folding_the_same_day_again_counts_only_new_done_rows(conn):
    iid = _secretary(conn)

    def fold(*rows):
        return issues.handle_secretary_ledger_api(iid, "\n".join([secretary_ledger.EMPTY, *rows]), day=True)
    fold(*ROWS)
    assert "이미 접었다" in fold(*ROWS[:2])[1] and len(_logs(conn, iid, secretary_ledger.DAY_HEAD)) == 1
    fold(*ROWS[:3])                                                           # 접은 뒤 하나가 더 끝났다
    assert sorted(x.split(" 끝 ")[1][0] for x in _logs(conn, iid, secretary_ledger.DAY_HEAD)) == ["1", "2"]
    conn.execute("UPDATE issue_log SET text='[조수 하루] 00-00 끝 1 · 넘김 0 · 열린 일 0' WHERE text LIKE '[조수 하루]%'")
    conn.commit()
    fold(*ROWS[:2])                                                           # 날이 바뀌면 0 이어도 남긴다
    assert len(_logs(conn, iid, secretary_ledger.DAY_HEAD)) == 3


@pytest.mark.parametrize("at,day", [((2026, 12, 9, 4, 30), "12-08"), ((2026, 12, 9, 12, 0), "12-09"), ((2027, 1, 1, 4, 30), "12-31")])
def test_day_before_noon_is_yesterday(at, day):
    assert secretary_ledger.day_line([], datetime.datetime(*at)) == f"[조수 하루] {day} 끝 0 · 넘김 0 · 열린 일 0"


def test_cli_day_flag_reaches_the_console(conn, tmp_path, monkeypatch):
    iid, path = _secretary(conn), tmp_path / "l.md"
    path.write_text("\n".join([secretary_ledger.EMPTY, *ROWS]), encoding="utf-8")
    cli = runpy.run_path(f"{issues.os.path.dirname(issues.__file__)}/bin/secretary-ledger")
    assert cli["parse_args"](["x", "7", "--file", "a"]) == (7, "a", False)
    for bad in (["x", "7", "--file", "a", "--dya"], ["x", "7", "--day", "a"], ["x", "7", "--file", "a", "--day", "b"]):
        with pytest.raises(SystemExit):
            cli["parse_args"](bad)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with helpers.LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        cli["main"](["x", str(iid), "--file", str(path)])
        assert "머지 큐 상태" in path.read_text(encoding="utf-8")              # 낮의 갱신은 파일을 안 건드린다
        cli["main"](["x", str(iid), "--file", str(path), "--day"])
        assert path.read_text(encoding="utf-8") == "\n".join([secretary_ledger.EMPTY, *ROWS[:2]]) + "\n"
        for again in ([], ["--day"]):                                         # 넘기기가 거절돼 같은 파일을 다시 보낸다
            cli["main"](["x", str(iid), "--file", str(path), *again])
    assert len(_logs(conn, iid, secretary_ledger.DAY_HEAD)) == 1 and "머지 큐 상태" not in tracker.get(conn, iid)["body"]


def test_guide_tells_every_way_of_changing():
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        guide = f.read()
    part = guide.split("### 교체")[1]
    assert secretary.RENEW_HEAD in part and "--day" in part and secretary_ledger.DAY_HEAD in part
    assert part.count(f"`{secretary.SWAP_HEAD}`") == 2 and "250K" in part      # 바꾸는 때 하나, 「사람 말이 아니다」 하나


# ── 꺼진 조수의 줄 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("tags,now", [(secretary_ledger.TAG, ""), ("관제소", "stall")])
def test_a_gone_secretary_is_not_a_stall(tags, now):
    issue = {"id": 1, "title": "t", "state": "doing", "tags": tags, "_members": [], "_turn": {"kind": "idle"}}
    row = flow._row_for_issue(json.loads(json.dumps(issue)), None, [], 0, superseded=lambda r: False,
                              now=datetime.datetime(2026, 12, 8, 12), round_start=None, report_id=None, blockers=[])
    assert row["now"] == now

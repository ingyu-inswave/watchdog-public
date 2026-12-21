"""조수 대화에서 임시 조수에게 보내기(이슈 #20111 판 3 작업 2) — `when=temp`·넘기기(`tempsec.give`)·폴백·재기동 복구·기다리는 글
주기·조수에게 넘기기·닫힌 임시 조수 409·첨부 복사·대화 줄 그리기·조수의 안 읽은 말 셈.

지키는 것: 같은 맡기기는 임시 조수 하나 · 셋이 찼거나 못 띄우면 글은 조수 차례(`after`) · 떴는지 모르면 넘기지 않는다 · 콘솔이
다시 떠도 「띄우는 중」 글이 묻히지 않는다 · 닫힌 임시 조수로 온 글은 깨우지 않는다. 진짜 세션은 띄우지 않는다 — 발사 알맹이
(`issues._launch_core`)는 `fake_launch` 가, 넘기기 스레드(`tempsec._spawn`)는 루트 conftest 가 막는다."""
import io
import json
import re
import urllib.parse
import urllib.request

import pytest

import console
import issue_file
import issues
import repos
import secretary
import secretary_ledger
import sessionacts
import sessguard
import sessionchat
import sessionchat_data as sd
import talkflow
import talkview
import tempsec
import tracker
import work
import helpers
from helpers import LiveConsole

ONCE = "0123456789abcdef0123"
CHILD_BG = "0a1b2c3d"


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


@pytest.fixture
def fake_launch(monkeypatch):
    """발사 알맹이 대역 — `st["kind"]` 가 `ok` 면 자식에 세션 행을 붙이고 떴다고 답한다. `fail` 이면 `st["maybe"]` 대로."""
    st = {"kind": "ok", "maybe": False, "calls": []}

    def core(conn, iid, row, opts, prompt):
        st["calls"].append((iid, opts, prompt))
        if st["kind"] == "ok":
            tracker.add_session(conn, iid, f"i{iid}x1", claude_sid="", bg_id=CHILD_BG)
            return issues.LaunchResult("ok", bg=CHILD_BG)
        return issues.LaunchResult("fail", code=502, reason="폴더 신뢰를 못 받았다", maybe=st["maybe"])
    monkeypatch.setattr(issues, "_launch_core", core)
    return st


def _sec(conn):
    """조수 이슈 + 조수 세션 하나(sd.SID / sd.BG)."""
    iid = tracker.create(conn, secretary.title_for(conn, repos.NO_REPO), body="조수 본문", tags=repos.with_tag(secretary_ledger.TAG, repos.NO_REPO), owner="me", size="S")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sd.SID, bg_id=sd.BG)
    return iid


def _temp_child(conn, sec, text="열린 임시 조수"):
    with tempsec.lock():
        return tempsec.create_child(conn, sec, text, [])


class _Env:
    """조수 세션의 등록부 행(`lookup`)과 소켓 — 기본은 일하는 중이라 `temp` 가 임시 조수 길로, `after` 가 들고 있는 글로 간다.
    `status=None` 이면 등록부에 없다, `status="broken"` 이면 등록부를 못 읽는다."""

    def __init__(self, status="busy"):
        self.status = status
        self.posts = []

    def lookup(self, sid):
        if self.status == "broken":
            raise sessionchat.peersock.RegistryError("등록부 읽기 실패")
        if self.status is None:
            return None
        return {"pid": 4242, "sock": "/tmp/i20111-none.sock", "status": self.status, "cwd": "/tmp", "name": "t"}

    def post(self, sock, text, **kw):
        self.posts.append((sock, text))


def _Busy(_tmp_path=None):
    return _Env("busy")


def _resume(sid, prompt, cwd):
    raise AssertionError("깨우지 않는다")


def _send(conn, iid, when="temp", text="타워 디스크 봐 줘", *, sid=None, once=ONCE, files=(), env=None):
    form = {"text": [text], "when": [when]}
    if sid:
        form["sid"] = [sid]
    if once:
        form["once"] = [once]
    env = env or _Env()
    return sessionchat.send(conn, iid, form, list(files), agents=sd.live(), agents_err="",
                            agents_all=lambda: ([], ""), resume=_resume, now=sd.NOW, lookup=env.lookup, post=env.post,
                            sock_exists=lambda p: True)


def _chat(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


def _jobs(conn, kind):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


def _temps(conn):
    return [r for r in conn.execute("SELECT * FROM issue WHERE instr(tags, ?)", (secretary_ledger.TEMP_TAG,))]


# ── 보내기(`when=temp`) ──────────────────────────────────────────────────


def test_temp_only_on_secretary_issue(conn, _no_temp_give_thread):
    plain = sd.issue_with_session(conn)
    code, obj = _send(conn, plain, sid=sd.SID)
    assert (code, obj["error"]) == (400, sessionchat.TEMP_ONLY_SECRETARY)
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0
    assert _no_temp_give_thread == [] and _jobs(conn, tempsec.GIVE_KIND) == []
    sec = _sec(conn)
    assert _send(conn, sec, once="not-hex")[0] == 400                                   # 열쇠 꼴


def test_temp_row_then_given(conn, fake_launch, _no_temp_give_thread):
    sec = _sec(conn)
    code, obj = _send(conn, sec)                       # 받는 세션 없이 — 고르기 목록의 맡기는 칸
    assert (code, obj["state"]) == (200, "temp") and obj["mid"].startswith("c")
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["sid"], row["once"], row["child_id"]) == ("temp", sd.SID, ONCE, None)
    assert _no_temp_give_thread == [obj["chat_id"]]                                    # 스레드 하나
    (job,) = _jobs(conn, tempsec.GIVE_KIND)                                            # 재기동 복구용 대기 일 하나
    assert json.loads(job["payload"]) == {"chat_id": obj["chat_id"]} and job["not_before"]
    log = conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1", (sec,)).fetchone()[0]
    assert log.endswith(f"({obj['mid']}, 임시 조수에게 보내기)")
    assert tempsec.give(conn, obj["chat_id"]) == "given"
    row = _chat(conn, obj["chat_id"])
    (child,) = _temps(conn)
    assert (row["state"], row["child_id"]) == ("given", child["id"])
    assert (child["parent_id"], child["title"], child["body"]) == (sec, "[임시 조수] 타워 디스크 봐 줘", "타워 디스크 봐 줘")
    assert [c[0] for c in fake_launch["calls"]] == [child["id"]]
    assert fake_launch["calls"][0][1]["mode"] == tempsec.MODE


def test_temp_once_key_launches_one(conn, fake_launch, _no_temp_give_thread):
    sec = _sec(conn)
    _c, first = _send(conn, sec)
    _c, again = _send(conn, sec)
    assert (again["mid"], again["chat_id"], again["again"]) == (first["mid"], first["chat_id"], True)
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 1
    assert _no_temp_give_thread == [first["chat_id"]]
    # 스레드와 대기 일이 같은 행을 둘 다 집어도 하나만 띄운다
    assert tempsec.give(conn, first["chat_id"]) == "given"
    val, state, result = tempsec.run_give({"chat_id": first["chat_id"]})
    assert (state, result) == ("done", {"state": "given"})
    assert len(_temps(conn)) == 1 and len(fake_launch["calls"]) == 1
    # 같은 열쇠의 답은 지금 상태다
    assert _send(conn, sec)[1]["state"] == "given"


def test_temp_full_falls_back_to_after(conn, fake_launch, _no_temp_give_thread):
    sec = _sec(conn)
    for n in range(tempsec.CAP):
        _temp_child(conn, sec, f"열린 것 {n}")
    _c, obj = _send(conn, sec)
    assert tempsec.give(conn, obj["chat_id"]) == "after"
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["reason"], row["child_id"]) == ("after", "temp_full", None)
    (job,) = _jobs(conn, sessionchat.AFTER_KIND)
    p = json.loads(job["payload"])
    assert (p["iid"], p["sid"], p["chat_id"], p["mid"]) == (sec, sd.SID, obj["chat_id"], obj["mid"])
    assert "타워 디스크 봐 줘" in p["body"] and len(_temps(conn)) == tempsec.CAP and fake_launch["calls"] == []


def test_temp_fail_closes_child_and_falls_back(conn, fake_launch, _no_temp_give_thread):
    fake_launch["kind"] = "fail"
    sec = _sec(conn)
    _c, obj = _send(conn, sec)
    assert tempsec.give(conn, obj["chat_id"]) == "after"
    row = _chat(conn, obj["chat_id"])
    (child,) = _temps(conn)
    assert (row["state"], row["reason"], row["child_id"]) == ("after", "temp_fail", child["id"])
    assert (child["state"], child["end_kind"]) == ("done", "절단")
    assert any("폴더 신뢰를 못 받았다" in e["text"] for e in tracker.logs(conn, child["id"]))
    assert len(_jobs(conn, sessionchat.AFTER_KIND)) == 1
    assert tempsec.open_rows(conn) == []                                                # 못 띄운 것은 셋에 안 든다


def test_temp_maybe_is_unsure(conn, fake_launch, _no_temp_give_thread):
    fake_launch.update(kind="fail", maybe=True)
    sec = _sec(conn)
    _c, obj = _send(conn, sec)
    assert tempsec.give(conn, obj["chat_id"]) == "unsure"
    row = _chat(conn, obj["chat_id"])
    (child,) = _temps(conn)
    assert (row["state"], row["child_id"], child["state"]) == ("unsure", child["id"], "open")
    assert _jobs(conn, sessionchat.AFTER_KIND) == []                                    # 겹치지 않게 넘기지 않았다


# ── 고른 때 다시 잰다(시안 결정 29) ───────────────────────────────────────────


def test_temp_when_secretary_idle_is_read_now(conn, _no_temp_give_thread):
    """조수가 그새 쉬면 임시 조수를 띄우지 않고 바로 넘긴다 — 같은 열쇠로 또 오면 그 글의 답이다(두 번 안 간다)."""
    sec = _sec(conn)
    env = _Env("idle")
    code, obj = _send(conn, sec, env=env)
    assert (code, obj["state"], obj["temp"]) == (200, "sent", "idle")
    assert len(env.posts) == 1 and "타워 디스크 봐 줘" in env.posts[0][1]
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["once"]) == ("sent", ONCE)
    assert _no_temp_give_thread == [] and _jobs(conn, tempsec.GIVE_KIND) == [] and _temps(conn) == []
    _c, again = _send(conn, sec, env=env)
    assert (again["mid"], again["again"]) == (obj["mid"], True) and len(env.posts) == 1


def test_temp_when_full_goes_to_secretary_queue(conn, _no_temp_give_thread):
    """일하는 중인데 임시 조수 셋이 찼으면 결정 32 처럼 조수 차례 — 행 `after/temp_full`, 끝난 뒤 보내기 일 하나."""
    sec = _sec(conn)
    for n in range(tempsec.CAP):
        _temp_child(conn, sec, f"열린 것 {n}")
    env = _Env("busy")
    code, obj = _send(conn, sec, env=env)
    assert (code, obj["state"], obj["temp"]) == (200, "after", "temp_full") and env.posts == []
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["reason"], row["once"]) == ("after", "temp_full", ONCE)
    assert [json.loads(j["payload"])["chat_id"] for j in _jobs(conn, sessionchat.AFTER_KIND)] == [obj["chat_id"]]
    assert _no_temp_give_thread == [] and len(_temps(conn)) == tempsec.CAP
    assert sessionchat.TEMP_GLOSS["fail"] in _gloss("after", "temp_full", sec=False)


@pytest.mark.parametrize("status,why", [(None, "gone"), ("broken", "unknown")])
def test_temp_without_live_secretary_takes_the_plain_path(conn, _no_temp_give_thread, status, why):
    """산 조수 세션이 없거나 등록부를 못 읽으면 임시 조수를 띄우지 않고 보통 보내기 길이다(F5 — 없으면 깨우고, 모르면 「못 물어봤다」)."""
    sec = _sec(conn)
    code, obj = _send(conn, sec, env=_Env(status))
    assert obj["temp"] == why and code in (409, 502)              # 시험의 전체 목록(`agents_all`)이 비어 깨우지는 못한다
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0
    assert _no_temp_give_thread == [] and _temps(conn) == []


def test_names_come_from_one_constant():
    """화면 이름은 `secretary_ledger.NAME` 하나에서 온다(전역 제약 1) — 조수·임시 조수·머리 글자가 다 그 값을 따른다."""
    n, t = secretary_ledger.NAME, secretary_ledger.TEMP_NAME
    assert (secretary.NAME, tempsec.NAME, sessionchat.SEC_NAME, sessionchat.TEMP_NAME) == (n, t, n, t) and t == "임시 " + n
    assert tempsec.TITLE_HEAD == f"[{t}] " and secretary.RESULT_HEAD == f"[{t} 결과]"
    assert sessionchat.WHEN_TAG["temp"].startswith(t) and sessionacts.NO_WITHDRAW_TEMP.startswith(t)
    assert all(t in sessionchat.TEMP_GLOSS[k] for k in ("temp", "fail", "unsure"))
    assert tempsec.FULL_TEXT.startswith(t)


# ── 재기동 복구 ─────────────────────────────────────────────────────────


def _temp_row(conn, sec, child=None):
    cid = tracker.add_session_chat(conn, sec, sd.SID, sessionchat.new_mid(), "socket", "남은 글", [], state="temp")
    if child is not None:
        tracker.set_session_chat_state(conn, cid, "temp", child_id=child)
    return cid


def test_recover_temp_without_child(conn):
    sec = _sec(conn)
    cid = _temp_row(conn, sec)
    assert tempsec.recover(conn) == 1
    row = _chat(conn, cid)
    assert (row["state"], row["reason"]) == ("after", "temp_fail")
    assert [json.loads(j["payload"])["chat_id"] for j in _jobs(conn, sessionchat.AFTER_KIND)] == [cid]
    assert tempsec.recover(conn) == 0


def test_recover_temp_with_session(conn):
    sec = _sec(conn)
    child = _temp_child(conn, sec)
    tracker.add_session(conn, child, f"i{child}x1", bg_id=CHILD_BG)
    cid = _temp_row(conn, sec, child)
    tempsec.recover(conn)
    assert _chat(conn, cid)["state"] == "given" and _jobs(conn, sessionchat.AFTER_KIND) == []


def test_recover_temp_without_session(conn):
    sec = _sec(conn)
    cid = _temp_row(conn, sec, _temp_child(conn, sec))
    tempsec.recover(conn)
    assert _chat(conn, cid)["state"] == "unsure"


def test_console_start_recovers_before_queue(conn, monkeypatch):
    """콘솔이 뜰 때(`_temp_recover`) 복구가 돌고, `main` 은 대기 일 고리와 서버보다 먼저 부른다."""
    import inspect
    sec = _sec(conn)
    cid = _temp_row(conn, sec)
    assert console._temp_recover() == 1 and _chat(conn, cid)["state"] == "after"
    src = inspect.getsource(console.main)
    assert src.index("_temp_recover()") < src.index("_local_queue()") < src.index("serve_forever")


def test_queue_loop_runs_sweep(monkeypatch):
    """대기 일 고리 한 회차가 대기 일과 임시 조수 쓸기를 둘 다 돈다 — 앞이 실패해도 쓸기는 돈다."""
    calls = []

    def boom(conn):
        calls.append("run")
        raise RuntimeError("대기 일 실패")
    monkeypatch.setattr(console.work, "run_queued", boom)
    monkeypatch.setattr(console.tempsec, "sweep", lambda conn: calls.append("sweep"))
    waits = []

    def wait(sec):
        waits.append(sec)
        if len(waits) > 1:
            raise SystemExit
    with pytest.raises(SystemExit):
        console._local_queue_loop(wait=wait, interval=0)
    assert calls == ["run", "sweep"]


def test_temp_give_is_a_requeued_kind(conn):
    """`temp_give` 는 닫힌 일 종류이고, 콘솔 재기동 뒤 임대가 지난 것은 다시 줄에 선다."""
    assert tempsec.GIVE_KIND in work.KINDS and work.PRIORITY[tempsec.GIVE_KIND] == 0
    wid = work.enqueue(conn, tempsec.GIVE_KIND, {"chat_id": 1}, executor_id=work.LOCAL_EXECUTOR, not_before=work._now())
    conn.execute("UPDATE work SET state='started', lease_until=? WHERE id=?", ("2000-01-01T00:00:00", wid))
    conn.commit()
    work._requeue_stale_stops(conn, work._now())
    assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "queued"


# ── 기다리는 글 주기·조수에게 넘기기 ─────────────────────────────────────────


def test_give_waiting_after_row(conn, tmp_path, fake_launch, _no_temp_give_thread):
    sec = _sec(conn)
    env = _Busy(tmp_path)
    _c, obj = _send(conn, sec, when="after", sid=sd.SID, once="", env=env)
    assert obj["state"] == "after" and env.posts == []
    code, got = tempsec.give_waiting(conn, sec, obj["mid"])
    assert (code, got["state"], got["mid"]) == (200, "temp", obj["mid"])
    assert _no_temp_give_thread == [obj["chat_id"]]
    assert tempsec.give(conn, obj["chat_id"]) == "given"
    # 남은 끝난 뒤 보내기 일은 행이 `after` 가 아니라 아무것도 안 넘긴다
    p = json.loads(_jobs(conn, sessionchat.AFTER_KIND)[0]["payload"])
    assert sessionchat.run_after(p, registry=lambda broken=None: [], post=env.post)[1] == "done" and env.posts == []
    # 들고 있는 글이 아니면 409, 조수 이슈가 아니면 404
    assert tempsec.give_waiting(conn, sec, obj["mid"])[0] == 409
    assert tempsec.give_waiting(conn, sd.issue_with_session(conn), obj["mid"])[0] == 404


def test_give_waiting_refuses_when_full_or_fallback(conn, tmp_path, _no_temp_give_thread):
    sec = _sec(conn)
    env = _Busy(tmp_path)
    _c, obj = _send(conn, sec, when="after", sid=sd.SID, once="", env=env)
    for n in range(tempsec.CAP):
        _temp_child(conn, sec, f"열린 것 {n}")
    code, got = tempsec.give_waiting(conn, sec, obj["mid"])
    assert (code, got["full"], got["error"]) == (409, 1, tempsec.FULL_TEXT)
    assert _chat(conn, obj["chat_id"])["state"] == "after" and _no_temp_give_thread == []
    tracker.set_session_chat_state(conn, obj["chat_id"], "after", reason="temp_fail")
    assert tempsec.give_waiting(conn, sec, obj["mid"])[0] == 409


def test_pass_unsure_closes_child(conn, fake_launch, _no_temp_give_thread):
    fake_launch.update(kind="fail", maybe=True)
    sec = _sec(conn)
    _c, obj = _send(conn, sec)
    tempsec.give(conn, obj["chat_id"])
    child = _chat(conn, obj["chat_id"])["child_id"]
    tracker.add_session(conn, child, f"i{child}x1", bg_id=CHILD_BG)          # 늦게 떴다
    tracker.add_decision(conn, child, title="어느 쪽?", body="고르기", options=["가", "나"])
    stopped = []
    reg = [{**sd.reg(sid="99999999-2222-4333-8444-555555555555", bg=CHILD_BG), "name": f"#{child} x"}]
    code, got = tempsec.pass_back(conn, sec, obj["mid"], stop=lambda bg: stopped.append(bg) or (True, ""),
                                  registry=lambda: reg)
    assert (code, got["state"]) == (200, "after") and stopped == [CHILD_BG]
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["reason"]) == ("after", "temp_pass")
    c = tracker.get(conn, child)
    assert (c["state"], c["end_kind"]) == ("done", "절단") and tempsec.open_rows(conn) == []
    assert tracker.unanswered_decisions(conn, child) == [] and [r["state"] for r in tracker.decisions(conn, child)] == ["dropped"]
    assert len(_jobs(conn, sessionchat.AFTER_KIND)) == 1
    assert tempsec.pass_back(conn, sec, obj["mid"])[0] == 409                        # 이제 떴는지 모르는 글이 아니다


def test_pass_refuses_when_registry_unreadable(conn, fake_launch, _no_temp_give_thread):
    import sessguard
    fake_launch.update(kind="fail", maybe=True)
    sec = _sec(conn)
    _c, obj = _send(conn, sec)
    tempsec.give(conn, obj["chat_id"])

    def broken():
        raise sessguard.RegistryError("읽기 실패")
    assert tempsec.pass_back(conn, sec, obj["mid"], registry=broken)[0] == 503
    assert _chat(conn, obj["chat_id"])["state"] == "unsure"


def test_withdraw_refuses_temp_rows(conn, _no_temp_give_thread):
    sec = _sec(conn)
    _c, obj = _send(conn, sec)
    got = sessionacts.act(conn, sec, "withdraw", {"sid": [sd.SID], "mid": [obj["mid"]]}, agents=sd.live(), agents_err="",
                          agents_all=lambda: ([], ""), registry=[], resume=_resume, tail=lambda path: [], now=sd.NOW)
    assert got == (409, {"error": sessionacts.NO_WITHDRAW_TEMP, "state": "temp"})


# ── 닫힌 임시 조수 ───────────────────────────────────────────────────────


def test_send_to_closed_temp_refused(conn, _no_temp_give_thread):
    sec = _sec(conn)
    child = _temp_child(conn, sec)
    tracker.add_session(conn, child, f"i{child}x1", claude_sid=sd.SID, bg_id=sd.BG)
    tracker.update(conn, child, state="done", end_kind="완료")
    for when in ("now", "after", "temp"):
        code, obj = _send(conn, child, when=when, sid=sd.SID, once="")
        assert (code, obj["closed"], obj["sec"]) == (409, 1, sec)
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0


# ── 첨부 복사 ──────────────────────────────────────────────────────────


def test_files_copied_to_child(conn, fake_launch, _no_temp_give_thread):
    sec = _sec(conn)
    files = [{"name": "img", "filename": "disk.png", "data": sd.PNG},
             {"name": "img", "filename": "df.txt", "data": b"/dev/sda1 98%\n"}]
    _c, obj = _send(conn, sec, text="", files=files)
    row = _chat(conn, obj["chat_id"])
    assert len(row["fids"].split(",")) == 2
    assert tempsec.give(conn, obj["chat_id"]) == "given"
    (child,) = _temps(conn)
    assert child["title"] == "[임시 조수] 파일 2개"
    got = {f["name"]: issue_file.read(conn, child["id"], f["id"]) for f in tracker.files_for(conn, child["id"])}
    src = {f["name"]: issue_file.read(conn, sec, f["id"]) for f in tracker.files_for(conn, sec)}
    assert got == src and len(got) == 2
    prompt = fake_launch["calls"][0][2]
    assert all(re.search(rf"/issues/{child['id']}/file/{f['id']}(/small)?'", prompt) for f in tracker.files_for(conn, child["id"]))


# ── 대화 줄 그리기 ───────────────────────────────────────────────────────


def _flow(conn, iid):
    return talkflow.build(conn, iid, registry=())


def test_flow_draws_given_and_result_lines(conn, fake_launch, _no_temp_give_thread):
    assert (talkflow.TEMP_RESULT_HEAD, talkflow.TEMP_FOLD_HEAD, talkflow.TEMP_LOST_HEAD) == (
        tempsec.RESULT_HEAD, tempsec.FOLD_HEAD, tempsec.LOST_HEAD)
    assert talkflow.TEMP_TITLE_HEAD == tempsec.TITLE_HEAD
    sec = _sec(conn)
    other = tracker.create(conn, "보통 후속", parent_id=sec, size="S")
    _c, obj = _send(conn, sec, text="타워 디스크 봐 줘")
    tempsec.give(conn, obj["chat_id"])
    child = _chat(conn, obj["chat_id"])["child_id"]
    stamp = lambda: talkview.flow_stamp(conn, sec, sid=sd.SID, frm="", before="", session="", registry=[], agents={},  # noqa: E731
                                        memo={})
    before = stamp()
    tracker.add_log(conn, sec, f"{tempsec.RESULT_HEAD} #{child} 디스크 정리했다, #{other} 에 남겼다 #999999")
    assert stamp() != before                                                           # 결과 줄이 304 에 묻히지 않는다
    f = _flow(conn, sec)
    hist = [it["ev"] for it in f["items"] if it["kind"] == "hist"]
    kids = [ev["row"]["id"] for ev in hist if ev["kind"] == "child"]
    assert kids == [other]                                                             # 임시 조수 자식은 「후속 등록」 줄이 아니다
    (res,) = [ev for ev in hist if ev.get("temp")]
    assert res["temp"]["child"] == child and res["temp"]["ask"] == "타워 디스크 봐 줘"
    icon, tone, html = talkview._hist_parts(sec, res)
    first, second = html.split('<div class="sub">')
    assert first.startswith("<div>디스크 정리했다") and f'/issues/{other}"' in first and "/issues/999999" not in first
    assert f'/secretary/{child}"' in second and "타워 디스크 봐 줘" in second and tone == "ok"
    # 접음·끊김은 정한 글이 첫 줄이다
    for head, word in ((tempsec.FOLD_HEAD, "임시 조수에게 맡긴 부탁을 접었다"), (tempsec.LOST_HEAD, "임시 조수가 결과 없이 끝났다")):
        t = talkflow.temp_line(conn, f"{head} #{child} 사람이 부탁을 접었다")
        assert (t["first"], t["ask"]) == (word, "타워 디스크 봐 줘")
    assert talkflow.temp_line(conn, "[임시 조수 늦은 세션] #1 끔") is None
    # 준 글은 사다리 자리에 「임시 조수에게 줌」과 그 대화 링크
    lad = sessionchat.transcript.ladders([], [_chat(conn, obj["chat_id"])], alive=True)[obj["mid"]]
    assert (lad["st"], lad["child"]) == ("given", child)
    html = sessionchat._ladder_html(lad, None, "", False, mid=obj["mid"])
    assert "임시 조수에게 줌" in html and f"/secretary/{child}" in html


def _gloss(state, reason="", child=None, sec=True, full=False):
    c = {"id": 1, "mid": "c00000001", "mode": "socket", "created": "2026-12-09T10:00:00", "updated": "2026-12-09T10:00:00",
         "state": state, "reason": reason, "child_id": child}
    lad = sessionchat.transcript.ladders([], [c], alive=True)["c00000001"]
    if state == "after" and sec:
        lad["sec"], lad["full"] = True, full
    return sessionchat._ladder_html(lad, None, "", False, mid="c00000001")


def test_temp_chat_links_carry_one_prefix_under_a_base_path():
    """「그 대화 열기」·「#n 대화 열기」 링크는 접두가 한 번만 붙는다 — 사외 길(`/wd`)에서 `/wd/wd/…` 로 깨지던 자리(작업 3 리뷰)."""
    import config
    config.set_request_base("/wd")
    try:
        unsure = sessionchat._temp_gloss({"ctx": "unsure", "child": 5}, "m1")
        given = sessionchat._given_html({"child": 5})
    finally:
        config.set_request_base(None)
    for html in (unsure, given):
        assert 'href="/wd/secretary/5"' in html and "/wd/wd/" not in html


def test_gloss_words_and_buttons():
    t = _gloss("temp")
    assert sessionchat.TEMP_GLOSS["temp"] in t and "data-act" not in t
    u = _gloss("unsure", child=42)
    assert sessionchat.TEMP_GLOSS["unsure"] in u and "/secretary/42" in u and 'data-act="pass"' in u
    a = _gloss("after")
    assert sessionchat.TEMP_GLOSS["after"] in a and 'data-act="withdraw"' in a and 'data-act="give"' in a
    assert 'data-act="give"' not in _gloss("after", full=True)
    for why in ("temp_fail", "temp_full"):
        g = _gloss("after", why, sec=False)
        assert sessionchat.TEMP_GLOSS["fail"] in g and 'data-act="withdraw"' in g and 'data-act="give"' not in g
    p = _gloss("after", "temp_pass")
    assert sessionchat.TEMP_GLOSS["after"] in p and 'data-act="give"' not in p and "temp_pass" not in p
    plain = _gloss("after", sec=False)                                                 # 다른 이슈 대화는 그대로
    assert "관제소가 들고 있다 — 이 턴이 끝나면 넘긴다" in plain and 'data-act="give"' not in plain


def test_session_view_marks_secretary_after_rows(conn, tmp_path, _no_temp_give_thread):
    sec = _sec(conn)
    env = _Busy(tmp_path)
    _c, obj = _send(conn, sec, when="after", sid=sd.SID, once="", env=env)
    v = sessionchat.session_view(conn, sec, sd.SID, agents=sd.live(), registry=[], tail=lambda p: [], full=False)
    assert (v["lads"][obj["mid"]]["sec"], v["lads"][obj["mid"]]["full"]) == (True, False)
    plain = sd.issue_with_session(conn, claude_sid="22222222-2222-4333-8444-555555555555", bg="bbbb2222")
    _c, o2 = _send(conn, plain, when="after", sid="22222222-2222-4333-8444-555555555555", once="", env=env)
    v2 = sessionchat.session_view(conn, plain, "22222222-2222-4333-8444-555555555555",
                                  agents=sd.live(sid="22222222-2222-4333-8444-555555555555", bg="bbbb2222"),
                                  registry=[], tail=lambda p: [], full=False)
    assert "sec" not in v2["lads"][o2["mid"]]


# ── 조수의 안 읽은 말 ────────────────────────────────────────────────────


def test_secretary_texts_ignore_temp_rows(conn):
    sec = _sec(conn)
    for state in sessionchat.TEMP_STATES:
        tracker.add_session_chat(conn, sec, sd.SID, sessionchat.new_mid(), "socket", f"{state} 글", [], state=state)
    assert secretary._texts(conn, sec, sd.BG)[0] == 0
    assert secretary._human_first(conn, sd.SID) is False                              # 방금 쓴 행이어도 조수 몫이 아니다
    tracker.add_session_chat(conn, sec, sd.SID, sessionchat.new_mid(), "socket", "차례 글", [], state="after",
                             reason="temp_fail")
    assert secretary._texts(conn, sec, sd.BG)[0] == 1 and secretary._human_first(conn, sd.SID) is True


# ── 라우트(진짜 소켓 위의 콘솔) ─────────────────────────────────────────────


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    with LiveConsole() as lc:
        yield lc


def _multipart(fields):
    b = "----I20111T2"
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    buf.write(f"--{b}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={b}"


def _post_json(lc, path, body, ctype):
    req = urllib.request.Request(lc.base + path, data=body, method="POST",
                                 headers={"Content-Type": ctype, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_routes_send_temp_give_and_pass(conn, live, fake_launch, monkeypatch, tmp_path):
    monkeypatch.setattr(tempsec, "_spawn", lambda cid: tempsec._give_thread(cid, tracker.DB_PATH))   # 넘기기를 요청 안에서
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "reg"))                       # 일하는 조수 세션 하나
    helpers.write_session(str(tmp_path / "reg"), sd.SID, status="busy", sock=str(tmp_path / "s.sock"))
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    sec = _sec(conn)
    body, ctype = _multipart({"token": "tok", "when": "temp", "text": "타워 디스크 봐 줘", "once": ONCE})
    code, obj = _post_json(live, f"/issues/{sec}/sessionchat", body, ctype)
    assert (code, obj["state"]) == (200, "temp")
    assert _chat(conn, obj["chat_id"])["state"] == "given"
    # 토큰 없이는 403, 들고 있는 글이 아니면 409
    form = lambda **kw: (urllib.parse.urlencode(kw).encode(), "application/x-www-form-urlencoded")  # noqa: E731
    assert _post_json(live, f"/secretary/{sec}/give", *form(mid=obj["mid"]))[0] == 403
    assert _post_json(live, f"/secretary/{sec}/give", *form(token="tok", mid=obj["mid"]))[0] == 409
    assert _post_json(live, f"/secretary/{sec}/pass", *form(token="tok", mid=obj["mid"]))[0] == 409
    # 떴는지 모르는 글을 조수에게 넘긴다
    fake_launch.update(kind="fail", maybe=True)
    body, ctype = _multipart({"token": "tok", "when": "temp", "text": "둘째 부탁", "once": "f" * 16})
    _code, o2 = _post_json(live, f"/issues/{sec}/sessionchat", body, ctype)
    assert _chat(conn, o2["chat_id"])["state"] == "unsure"
    monkeypatch.setattr(tempsec.sessguard, "registry_rows", lambda: [])
    code, got = _post_json(live, f"/secretary/{sec}/pass", *form(token="tok", mid=o2["mid"]))
    assert (code, got["state"]) == (200, "after")
    assert _chat(conn, o2["chat_id"])["reason"] == "temp_pass"

"""못 띄운 대화와 계정 여유를 기다리는 대화(이슈 #20544 판 1 Task 11) — 여유 글, 맡기기·거두기·고치기, 여유가 돌아오면 띄우기, 폴더 바꾸기,
기록이 지워진 대화에서 새로 시작, 멈춘 대화에 여유 없이 보낸 예약 글.

세션은 띄우지 않는다 — `dispatch.run_claude` 대역이 받은 발사문을 본다."""
import datetime as dt
import inspect
import json
import multiprocessing
import os
import subprocess
import time
import urllib.parse
import urllib.request

import pytest

import acctroom
import batch
import chatsched
import config
import console
import dispatch
import issues
import launchgate
import plainchat
import plainlist
import sessguard
import talkview
import test_plain_launch as L
import tracker
import transcript
from helpers import LiveConsole

PNG, conn, runs = L.PNG, L.conn, L.runs       # 픽스처 둘과 그림 바이트를 같이 쓴다
NOW = dt.datetime(2026, 12, 17, 13, 22, 0)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import teampromote
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))
    monkeypatch.setattr(transcript, "_NAMES_MEMO", {})
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])


def _room(pct, reset=None, name="fin03"):
    """활성 계정의 이번 주 쓴 양 — 기준의 공장값은 90 이다."""
    acctroom.publish([{"name": name, "weekly_pct": pct, "active": True,
                       "resets_at": reset and reset.astimezone().isoformat()}])


def _later():
    return dt.datetime.now() + dt.timedelta(hours=3)


def _held(text="타워 서버 디스크 사용량이 높아. 진단해줘.", nonce="nonce-0001", **fields):
    _room(98, _later())
    code, obj = L._new(text, nonce=nonce, hold="1", **fields)
    assert (code, obj.get("held")) == (200, True), obj
    return obj["id"]


def _op(iid, op, files=(), **fields):
    form = {k: v if isinstance(v, list) else [v] for k, v in fields.items()}
    return plainchat.handle_op(iid, op, form, [{"name": "files", "filename": n, "data": d} for n, d in files])


def _shown(conn, **kw):
    page = plainlist.build(conn, scope=None, agents={}, **kw)
    return {r.id: r for _n, rs in page.groups for r in rs}


# ── 계정 여유 글 ────────────────────────────────────────────────────────────

def test_room_says_when_it_starts_at_the_latest(conn, monkeypatch):
    at = dt.datetime.now().replace(hour=23, minute=50, second=0, microsecond=0)
    if at <= dt.datetime.now():
        at += dt.timedelta(days=1)
    _room(98, at)
    day = "오늘" if at.date() == dt.date.today() else "내일"
    r = plainchat.room(conn)
    assert (r["ok"], r["at"], r["reset"], r["used"], r["floor"], r["name"]) == (False, f"{day} 23:50", f"{day} 23:50", 98, 90, "fin03")
    assert r["new"] == f"지금 보내면 늦어도 {day} 23:50 에 시작한다" and r["send"] == f"지금 보내면 늦어도 {day} 23:50 에 읽는다"
    assert (r["label"], r["head"]) == ("여유가 돌아오면 보내기", "계정 여유 없음")


@pytest.mark.parametrize("reset, at", [
    (dt.datetime(2026, 12, 17, 16, 0), "오늘 16:00"), (dt.datetime(2026, 12, 17, 15, 43), "오늘 15:50"),
    (dt.datetime(2026, 12, 17, 15, 59, 59), "오늘 16:00"), (dt.datetime(2026, 12, 18, 8, 0), "내일 08:00"),
    (dt.datetime(2026, 12, 17, 23, 55), "내일 00:00"), (dt.datetime(2026, 12, 20, 8, 0), "12-20(일) 08:00")])
def test_latest_start_is_the_tick_after_the_reset(reset, at):
    """배치는 10분마다 본다 — 초기화 시각을 그대로 적으면 「늦어도」가 거짓이 된다."""
    assert plainchat._when(plainchat._next_tick(reset), NOW) == at


def test_room_is_ok_when_there_is_room_or_nobody_knows(conn):
    assert plainchat.room(conn)["state"] == "unknown" and plainchat.room(conn)["ok"]
    _room(27, _later())
    r = plainchat.room(conn)
    assert (r["ok"], r["state"], r["at"], r["new"], r["label"]) == (True, "room", "", "", "보내기")
    _room(98)                                                    # 초기화 시각을 모른다
    assert plainchat.room(conn)["new"] == "지금 보내면 쓴 양이 90% 밑이 될 때 시작한다"


# ── 맡기기와 띄우기 ─────────────────────────────────────────────────────────

def test_hold_keeps_the_text_and_launches_nothing(conn, runs):
    iid = _held(files=[("a.png", PNG)])
    row = plainchat.get(conn, iid)
    assert runs == [] and row["hold_at"] and not row["turn"] and len(tracker.files_for(conn, iid)) == 1
    assert L._new(nonce="nonce-0001", hold="1")[1] == {"ok": True, "id": iid, "loc": f"/talk/{iid}", "held": True}      # 두 번 눌렀다
    cell = _shown(conn)[iid]
    assert (cell.state, cell.can_archive, cell.arch_note, cell.can_place) == ("hold", False, "글을 거둔 뒤에", True)
    assert cell.sub.startswith("늦어도 ") and cell.sub.endswith(" 에 시작")


def test_hold_with_room_back_already_just_starts(conn, runs):
    _room(27)
    code, obj = L._new(hold="1")
    assert code == 200 and "held" not in obj and len(runs) == 1 and not plainchat.get(conn, obj["id"])["hold_at"]


def test_start_held_waits_for_room_then_launches_once(conn, runs):
    iid = _held()
    assert plainchat.start_held(conn) == 0 and runs == []
    os.remove(config.ACCT_ROOM_PATH)                             # 쓴 양을 못 읽는다 — 여유가 돌아왔다고 하지 않는다
    assert plainchat.start_held(conn) == 0 and runs == []
    _room(10)
    assert plainchat.start_held(conn) == 1 and plainchat.start_held(conn) == 0
    assert len(runs) == 1 and "진단해줘" in runs[0]["prompt"] and not plainchat.get(conn, iid)["hold_at"]


def test_a_chat_does_not_wait_for_an_account_whose_usage_is_never_read(conn, runs, monkeypatch):
    """갈 PC 가 관제소가 모르는 계정으로 로그인해 있다(이슈 #20676) — 읽힐 날이 없으니 맡긴 글을 띄우고, 멈춘 대화에 보낸 글도 바로 보낸다."""
    iid = _held()
    os.remove(config.ACCT_ROOM_PATH)
    assert plainchat._wait_facts(plainchat.room(conn, iid=iid))[0] == "쓴 양이 읽히면 시작한다" and plainchat.room_wait(conn, iid, False, 0) > 0
    monkeypatch.setattr(plainchat.launchgate.acctroom, "strange", lambda pc, **k: True)
    assert "10분 안에" in plainchat._wait_facts(plainchat.room(conn, iid=iid))[0] and plainchat.room_wait(conn, iid, False, 0) == 0
    assert plainchat.start_held(conn) == 1 and len(runs) == 1


def test_failed_held_launch_is_an_ordinary_failure_not_a_retry(conn, runs):
    iid = _held()
    _room(10)
    runs.rc, runs.out = 1, "boom"
    assert plainchat.start_held(conn) == 0 and plainchat.start_held(conn) == 0
    row = plainchat.get(conn, iid)
    assert len(runs) == 1 and (row["fail_kind"], row["hold_at"]) == ("glitch", "")


def test_one_bad_row_does_not_stop_the_others(conn, runs, monkeypatch):
    a, b = _held(nonce="nonce-0001"), _held(nonce="nonce-0002")
    _room(10)
    real = plainchat._set

    def boom(c, iid, **cols):
        if iid == a:
            raise OSError("디스크")
        return real(c, iid, **cols)
    monkeypatch.setattr(plainchat, "_set", boom)
    assert plainchat.start_held(conn) == 1 and len(runs) == 1 and not plainchat.get(conn, b)["hold_at"]


def test_a_tick_starts_at_most_three(conn, runs):
    for i in range(4):
        _held(nonce=f"nonce-000{i}")
    _room(10)
    assert (plainchat.start_held(conn), plainchat.start_held(conn)) == (3, 1)


def _child(db, log, gate, rc):
    """다른 프로세스의 tick — 발사 대역은 한 줄을 적고 잠깐 머문다(겹칠 틈)."""
    tracker.DB_PATH = db

    def run(prompt, seq, **kw):
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{os.getpid()}\n")
        time.sleep(0.3)
        return "x", rc, L.OK_OUT if rc == 0 else "boom"
    dispatch.run_claude, dispatch.agents = run, lambda: []
    launchgate.room_state = lambda conn, now=None, pc="", **kw: launchgate.Room("room", 1, "fin03", 90, None)
    c = tracker.connect()
    gate.wait()
    plainchat.start_held(c)
    c.close()


@pytest.mark.parametrize("rc", [0, 1])
def test_two_processes_launch_a_held_chat_once(conn, runs, tmp_path, rc):
    iid, log = _held(), tmp_path / "runs.txt"
    ctx = multiprocessing.get_context("fork")
    gate = ctx.Barrier(2)
    ps = [ctx.Process(target=_child, args=(tracker.DB_PATH, str(log), gate, rc)) for _ in range(2)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(60)
    assert [p.exitcode for p in ps] == [0, 0]
    assert len(log.read_text().split()) == 1
    row = plainchat.get(conn, iid)
    assert (row["hold_at"], row["fail_kind"]) == ("", "glitch" if rc else "")


def test_batch_tick_starts_held_chats(conn, runs):
    batch.ensure_catalog_seed(conn)             # 잡 「판 깨우기」가 심겨 있어야 띄운다(이력과 끄는 자리가 그 잡이다)
    _held()
    _room(10)
    assert batch.start_held_chats() == 1 and len(runs) == 1
    main = inspect.getsource(batch).split('if __name__ == "__main__":')[-1]
    assert main.index("resume_on_acct(_now_arg") < main.index("start_held_chats()")


# ── 거두기·고치기·지금 시작하기 ─────────────────────────────────────────────

def test_recall_gives_the_text_back_and_takes_the_row_away(conn, runs):
    iid = _held(files=[("a.png", PNG)])
    code, got = _op(iid, "recall")
    f = tracker.files_for(conn, iid)[0]
    assert code == 200 and got["text"].endswith("진단해줘.") and got["repo"] == "none" and got["undo_sec"] == 10
    assert got["files"] == [{"id": f["id"], "name": "a.png", "img": True}]
    assert iid not in _shown(conn) and iid in _shown(conn, arch=True)
    _room(10)
    assert plainchat.start_held(conn) == 0 and runs == []
    assert _op(iid, "recall")[0] == 409


def test_recall_can_be_undone_for_ten_seconds(conn, runs):
    iid = _held()
    _op(iid, "recall")
    assert _op(iid, "unrecall")[0] == 200
    assert plainchat.get(conn, iid)["hold_at"] and iid in _shown(conn)
    plainchat.recall(conn, iid)
    with pytest.raises(plainchat.Refused):
        plainchat.unrecall(conn, iid, now=dt.datetime.now() + dt.timedelta(seconds=11))


def test_resending_a_recalled_text_reuses_its_number_and_files(conn, runs):
    iid = _held(files=[("a.png", PNG), ("b.png", PNG)], model="opus", effort="high")
    got = _op(iid, "recall")[1]
    assert (got["model"], got["effort"]) == ("opus", "high")
    keep = next(str(f["id"]) for f in got["files"] if f["name"] == "b.png")
    code, obj = L._new("서버 로그부터 봐 줘", nonce="nonce-0009", **{"from": str(iid), "fids": keep, "repo": "none"})
    assert code == 200 and obj["id"] == iid and [f["name"] for f in tracker.files_for(conn, iid)] == ["b.png"]
    assert len(runs) == 1 and runs[0]["prompt"].startswith("서버 로그부터") and "b.png" in runs[0]["prompt"]
    row = plainchat.get(conn, iid)
    assert (row["title"], row["body"], row["archived_at"], row["recalled_at"]) == ("서버 로그부터 봐 줘", "서버 로그부터 봐 줘", "", "")
    assert not tracker.get(conn, iid)["launch_model"]            # 이번에는 안 골랐다 — 설정 값으로 뜬다
    assert _op(iid, "unrecall")[0] == 409                        # 다시 보냈다 — 되돌리면 두 번 간다
    assert L._new("x", nonce="nonce-0010", **{"from": str(iid)})[0] == 409 and len(L._chats(conn)) == 1


def test_edit_changes_the_waiting_text_and_its_own_name(conn, runs):
    iid = _held()
    assert _op(iid, "edit", text="메모리부터 봐 줘")[0] == 200
    row = plainchat.get(conn, iid)
    assert (row["body"], row["issue_body"], row["title"]) == ("메모리부터 봐 줘",) * 3
    plainchat.rename(conn, iid, "서버 점검")
    _op(iid, "edit", text="디스크부터 봐 줘")
    assert plainchat.get(conn, iid)["title"] == "서버 점검"           # 사람이 지은 이름은 둔다
    assert _op(iid, "edit", text=" ")[0] == 400
    assert _op(iid, "edit", text="가" * plainchat.TEXT_MAX)[0] == 413


def test_text_added_while_waiting_goes_with_the_first(conn, runs):
    iid = _held("디스크 봐 줘")
    assert _op(iid, "add", text="로그도", files=[("a.png", PNG)])[0] == 200
    assert _op(iid, "add", text="")[0] == 400
    _room(10)
    plainchat.start_held(conn)
    assert runs[0]["prompt"].startswith("디스크 봐 줘\n\n로그도") and "a.png" in runs[0]["prompt"]
    assert _op(iid, "add", text="더")[0] == _op(iid, "edit", text="더")[0] == 409 and len(runs) == 1


def test_startnow_does_not_look_at_the_room(conn, runs):
    iid = _held()
    assert _op(iid, "startnow") == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"})
    assert len(runs) == 1 and not plainchat.get(conn, iid)["hold_at"]
    _op(iid, "startnow")
    assert len(runs) == 1


def test_a_waiting_chat_is_not_archived_or_made_an_issue(conn, runs):
    iid = _held()
    assert _op(iid, "archive")[0] == 409 and _op(iid, "promote", title="일")[0] == 409
    assert plainchat.get(conn, iid)["kind"] == "chat"


# ── 못 띄움 ─────────────────────────────────────────────────────────────────

def _failed(conn, runs, out="boom"):
    runs.rc, runs.out = 1, out
    iid = L._new()[1]["id"]
    runs.rc, runs.out = 0, L.OK_OUT
    return iid


def test_failure_cards_put_the_right_button_first(conn, runs):
    iid = _failed(conn, runs, "Error: Workspace not trusted")
    card = plainchat.start_card(conn, iid)
    assert card["kind"] == "trust" and [(a["op"], a["label"], a["pri"]) for a in card["actions"]] == [
        ("place", "폴더 바꾸기", True), ("retry", "다시 띄우기", False)]
    assert card["title"] == "이 폴더에서는 아직 세션이 안 뜬다" and "폴더를 믿는다고" in card["help"]
    assert card["foot"] == "이 대화는 아직 시작하지 않았다. 시작되면 여기서 이어 쓴다"
    plainchat._set(conn, iid, fail_kind="glitch", fail_text="rc=1")
    card = plainchat.start_card(conn, iid)
    assert [(a["op"], a["pri"]) for a in card["actions"]] == [("retry", True), ("place", False)]
    assert "두 번 가지 않는다" in card["body"] and card["why"] == "rc=1"
    assert _shown(conn)[iid].can_place


def test_retry_in_the_chat_launches_the_same_text(conn, runs):
    iid = _failed(conn, runs)
    runs.rc, runs.out = 1, "또"
    code, obj = _op(iid, "retry")
    assert code == 200 and (obj["ok"], obj["fail_kind"], obj["loc"]) == (False, "glitch", f"/talk/{iid}")
    runs.rc, runs.out = 0, L.OK_OUT
    assert _op(iid, "retry")[1]["ok"] and len(runs) == 3 and runs[2]["prompt"] == runs[0]["prompt"]
    assert plainchat.start_card(conn, iid) is None


@pytest.fixture
def stopped(monkeypatch):
    got = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: got.append(bg) or (True, ""))
    return got


def test_place_moves_the_folder_and_starts_there(conn, runs, stopped, monkeypatch):
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: key != "edge")
    iid = _failed(conn, runs)
    assert _op(iid, "place", repo="edge")[0] == 409 and _op(iid, "place", repo="../x")[0] == 400
    assert plainchat.get(conn, iid)["tags"] == "repo:none"
    cwd = []
    monkeypatch.setattr(issues, "_launch_core", lambda c, i, issue, *a: cwd.append(issue["tags"]) or issues.LaunchResult("ok", bg="b"))
    assert _op(iid, "place", repo="wd")[1]["ok"] and cwd == ["repo:wd"] and stopped == []


def test_place_never_attaches_the_session_of_the_old_folder(conn, runs, stopped, monkeypatch):
    """기록하지 못한 옛 세션이 아직 산 목록에 있어도 그것을 붙이지 않고 끈다."""
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: True)
    iid = _failed(conn, runs)
    plainchat._set(conn, iid, fail_bg="0ldbeef0")
    monkeypatch.setattr(dispatch, "agents", lambda: [L._live_row(conn, iid, bg="0ldbeef0", sid="0ldbeef0-1111-4222-8333-944455556666")])
    n = len(runs)
    assert _op(iid, "place", repo="none")[1]["ok"] and stopped == ["0ldbeef0"] and len(runs) == n + 1
    assert [s["bg_id"] for s in tracker.sessions_for(conn, iid)] == ["deadbeef"] and not plainchat.get(conn, iid)["fail_bg"]


def test_place_of_a_waiting_chat_only_moves_it(conn, runs, monkeypatch):
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: True)
    iid = _held()
    assert _op(iid, "place", repo="wd") == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}", "repo": "wd", "held": True,
                                                 "place": talkview.plain_place(conn, tracker.get(conn, iid))})
    assert runs == [] and plainchat.get(conn, iid)["tags"] == "repo:wd"


def test_place_is_refused_once_started(conn, runs):
    iid = L._new()[1]["id"]
    assert _op(iid, "place", repo="none")[0] == 409


# ── 기록이 지워진 대화 ──────────────────────────────────────────────────────

def _gone(conn, runs):
    iid = L._new()[1]["id"]
    plainchat._set(conn, iid, turn="done", turn_at=plainchat._ts())
    for table, col in (("issue_session", "issue_id"), ("plain_chat", "issue_id"), ("issue", "id")):
        conn.execute(f"UPDATE {table} SET created='2026-10-01T09:00:00' WHERE {col}=?", (iid,))
    conn.commit()
    return iid


def test_expired_chat_restarts_under_the_same_number(conn, runs):
    iid = _gone(conn, runs)
    card = plainchat.start_card(conn, iid)
    assert (card["kind"], card["title"]) == ("gone", "보관 기간이 지나 대화가 없다")
    assert [(a["op"], a["label"]) for a in card["actions"]] == [("restart", "같은 폴더에서 새로 시작")]
    assert not plainchat.restarted(conn, iid) and _op(iid, "restart", text="")[0] == 400
    code, obj = _op(iid, "restart", text="이어서 봐 줘")
    assert (code, obj) == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"}) and len(L._chats(conn)) == 1
    assert len(runs) == 2 and runs[1]["prompt"].startswith("이어서 봐 줘") and len(tracker.sessions_for(conn, iid)) == 2
    assert plainchat.restarted(conn, iid) and _op(iid, "restart", text="또")[0] == 409 and len(runs) == 2


def test_add_sent_twice_with_one_key_adds_once(conn, runs):
    """답이 유실돼 사람이 다시 누른 덧붙이기(같은 `nonce`)는 글과 파일을 두 번 붙이지 않고 앞 답을 준다 — 다른 열쇠(고친 글)면 새로 붙는다."""
    iid = _held("디스크 봐 줘")
    first = _op(iid, "add", text="로그도", files=[("a.png", PNG)], nonce="add-nonce-1")
    assert first[0] == 200 and _op(iid, "add", text="로그도", files=[("a.png", PNG)], nonce="add-nonce-1") == first
    assert plainchat.get(conn, iid)["body"] == "디스크 봐 줘\n\n로그도" and len(tracker.files_for(conn, iid)) == 1
    assert _op(iid, "add", text="더", nonce="add-nonce-2")[0] == 200 and plainchat.get(conn, iid)["body"].endswith("로그도\n\n더")
    assert _op(iid, "add", text="열쇠 없음")[0] == 200 and plainchat.get(conn, iid)["body"].endswith("더\n\n열쇠 없음")      # 옛 화면은 열쇠가 없다
    assert _op(iid, "add", text="틀린 열쇠", nonce="a b")[0] == 200


def test_a_refused_add_is_not_remembered(conn, runs):
    """거절된 요청은 열쇠를 남기지 않는다 — 그 뒤 같은 열쇠로 다시 보내면 정상으로 평가된다."""
    iid = _held("디스크 봐 줘")
    assert _op(iid, "add", text="", nonce="add-nonce-3")[0] == 400
    assert _op(iid, "add", text="이제 글이 있다", nonce="add-nonce-3")[0] == 200 and plainchat.get(conn, iid)["body"].endswith("이제 글이 있다")


def test_restart_sent_twice_with_one_key_starts_once(conn, runs):
    iid = _gone(conn, runs)
    first = _op(iid, "restart", text="이어서 봐 줘", nonce="restart-nonce-1")
    assert first[0] == 200 and len(runs) == 2
    assert _op(iid, "restart", text="이어서 봐 줘", nonce="restart-nonce-1") == first and len(runs) == 2         # 앞 답을 그대로, 다시 안 띄운다
    assert _op(iid, "restart", text="이어서 봐 줘", nonce="restart-nonce-2")[0] == 409 and len(runs) == 2         # 다른 열쇠는 이미 시작했다


def test_restart_can_wait_for_room_and_be_recalled(conn, runs):
    iid = _gone(conn, runs)
    _room(98, _later())
    assert _op(iid, "restart", text="이어서", hold="1")[1]["held"] and len(runs) == 1
    assert _op(iid, "recall")[1]["text"] == "이어서" and iid in _shown(conn)       # 앞 대화가 있던 줄이라 목록에 남는다
    assert plainchat.start_card(conn, iid)["kind"] == "gone" and _op(iid, "unrecall")[0] == 200
    _room(10)
    assert plainchat.start_held(conn) == 1 and runs[1]["prompt"].startswith("이어서")


def test_files_sent_on_a_second_boundary_still_go_with_the_text(conn, runs, monkeypatch):
    """`time.strftime` 은 초가 바뀐 직후 잠깐 앞 초를 준다 — 대화를 만든 때와 첨부를 적은 때를 다른 시계로 적으면 첨부가 대화보다 먼저
    생긴 것이 되어 말없이 빠진다. 두 시계를 1초 벌려 놓고 새 대화, 새로 시작, 거두기, 덧붙이기를 본다."""
    class Ahead(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz) + dt.timedelta(seconds=1)
    monkeypatch.setattr(plainchat, "dt", type("dt", (), {"datetime": Ahead, "timedelta": dt.timedelta, "timezone": dt.timezone, "date": dt.date}))
    f = [("a.log", b"x")]
    L._new(files=f, nonce="nonce-0003")
    assert "첨부 파일 1개" in runs[-1]["prompt"]
    iid = _gone(conn, runs)
    assert _op(iid, "restart", files=f, text="이어서 봐 줘")[0] == 200 and "첨부 파일 1개" in runs[-1]["prompt"]
    held = _held(nonce="nonce-0002", files=f)
    assert plainchat._files(conn, held, plainchat.get(conn, held)["created"])
    assert _op(held, "add", files=[("b.log", b"y")], text="이것도")[0] == 200
    assert [x["name"] for x in _op(held, "recall")[1]["files"]] == ["a.log", "b.log"]


def test_restart_is_only_for_an_expired_chat(conn, runs, monkeypatch):
    iid = L._new()[1]["id"]
    monkeypatch.setattr(transcript, "sid_names", lambda *a, **k: {L.SID: "x"})
    conn.execute("UPDATE issue_session SET claude_sid=? WHERE issue_id=?", (L.SID, iid))
    conn.commit()
    plainchat._set(conn, iid, turn="done")
    assert _op(iid, "restart", text="새로")[0] == 409 and len(runs) == 1


def test_failure_never_shows_the_text_or_the_command(conn, runs):
    iid = _held("비밀 계획을 봐 줘")
    _room(10)
    runs.out = subprocess.TimeoutExpired(["claude", "--bg", "비밀 계획을 봐 줘"], 20)
    plainchat.start_held(conn)
    card = plainchat.start_card(conn, iid)
    assert "비밀" not in card["why"] and "--bg" not in card["why"] and all("비밀" not in str(dict(l)) for l in tracker.logs(conn, iid))


# ── 이름 길이 ───────────────────────────────────────────────────────────────

def test_name_length_limit(conn, runs):
    iid = L._new()[1]["id"]
    assert _op(iid, "rename", title="가" * plainchat.NAME_MAX)[0] == 200
    code, obj = _op(iid, "rename", title="가" * (plainchat.NAME_MAX + 1))
    assert code == 400 and "80자" in obj["error"]


# ── 멈춘 대화에 여유 없이 보낸 글(판단 38) ──────────────────────────────────

def _sched(conn, iid, *, deps, limit=lambda *a: False):
    code, obj = chatsched.keep(conn, iid, {"when": ["sched"], "due": ["room"], "text": ["이어서 봐 줘"]}, [], agents={}, agents_err="")
    assert code == 200, obj
    p = {"iid": iid, "chat_id": obj["chat_id"], "due": obj["due"], "try": 1}
    return chatsched.run_sched(p, deps=deps, limit=limit, notify_fail=lambda *a: None)


@pytest.fixture
def stopped_chat(conn, runs, monkeypatch):
    iid = L._new()[1]["id"]
    plainchat._set(conn, iid, turn="done", turn_at=plainchat._ts())
    sent = []
    monkeypatch.setattr(chatsched, "pick_sid", lambda *a, **k: (L.SID, ""))
    monkeypatch.setattr(chatsched, "deliver", lambda db, i, row, sid, d, **k: sent.append(row["text"]) or (200, {"state": "waking"}))
    return iid, sent


def _deps(agents=None, registry=()):
    return chatsched.Deps(agents or {}, "", None, list(registry), None, None, None, None, None, None, None)


def test_room_reservation_of_a_stopped_chat_waits_for_room(conn, stopped_chat):
    iid, sent = stopped_chat
    _room(98, dt.datetime.now() + dt.timedelta(minutes=3))
    _v, end, res = _sched(conn, iid, deps=_deps())
    assert end == "held" and sent == [] and 30 <= res["retry_sec"] <= chatsched.LIMIT_RETRY_SEC
    cell = _shown(conn)[iid]
    assert (cell.state, cell.arch_note) == ("hold", "글을 거둔 뒤에") and cell.sub.endswith(" 에 읽는다")
    assert _op(iid, "archive")[0] == 409
    _room(10)
    assert _sched(conn, iid, deps=_deps())[1] == "done" and len(sent) == 1


def test_room_reservation_goes_in_at_once_when_the_session_is_up(conn, stopped_chat):
    iid, sent = stopped_chat
    _room(98, _later())
    live = {"deadbeef": {"id": "deadbeef", "sid": L.SID, "pid": 7}}
    assert _sched(conn, iid, deps=chatsched.Deps(live, "", None, None, None, None, None, None, None, None, None))[1] == "done"
    assert len(sent) == 1


def test_issue_room_reservation_is_as_before(conn, stopped_chat):
    iid, sent = stopped_chat
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (iid,))
    conn.commit()
    _room(98, _later())
    assert _sched(conn, iid, deps=_deps())[1] == "done" and len(sent) == 1


# ── 길 ──────────────────────────────────────────────────────────────────────

def test_routes(conn, runs, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    cleared = []
    monkeypatch.setattr(console, "invalidate_agents", lambda: cleared.append(1))
    iid = _held()
    for op in ("retry", "place", "recall", "unrecall", "startnow", "edit"):
        assert console.POST_ROUTES.resolve("POST", f"/talk/{iid}/{op}").body == "form"
    for op in ("add", "restart"):
        assert console.POST_ROUTES.resolve("POST", f"/talk/{iid}/{op}").body == "multipart"
    with LiveConsole() as c:
        code, obj = L._post(c.base, {"token": "tok", "text": "로그도"}, [("a.png", PNG)], path=f"/talk/{iid}/add")
        assert code == 200 and obj["ok"] and not cleared, obj
        assert L._post(c.base, {"token": "x", "text": "로그도"}, path=f"/talk/{iid}/add")[0] == 403
        assert L._post(c.base, {"token": "tok"}, path=f"/talk/{iid}/add", ctype="text/plain")[0] == 400
        data = urllib.parse.urlencode({"token": "tok"}).encode()
        with urllib.request.urlopen(f"{c.base}/talk/{iid}/startnow", data=data, timeout=20) as r:
            assert json.loads(r.read())["ok"] and cleared          # 이어 여는 대화 면이 묵은 세션 목록으로 그리지 않게
    assert plainchat.get(conn, iid)["body"].endswith("\n\n로그도") and len(tracker.files_for(conn, iid)) == 1 and len(runs) == 1


# ── 수리 1 — 이름이 같은 다른 대화의 세션을 끄거나 붙이지 않는다 ──────────────

TEXT = "배포 로그 좀 봐 줘"               # `L._new` 의 기본 글 — 이름이 같다


def _agents(monkeypatch, *rows):
    monkeypatch.setattr(dispatch, "agents", lambda: list(rows))


def _inflight(conn, nonce="nonce-A0001"):
    """같은 글로 연 다른 대화 A — 띄우는 중이고 아직 세션 행이 없다(이름이 B 와 같다)."""
    a, _m = plainchat.create(conn, TEXT, repo="none", nonce=nonce)
    plainchat._set(conn, a, turn="work", turn_at=plainchat._ts())
    return a


def test_place_stops_only_the_session_this_chat_recorded(conn, runs, stopped, monkeypatch):
    """이름으로만 찾은 세션은 이 대화의 것이어도 끄지 않는다 — 폴더는 그대로이고, 「다시 띄우기」가 그것을 이어 받는다."""
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: True)
    iid = _failed(conn, runs)
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, iid, bg="aaaaaaaa", sid="aaaaaaaa-1111-4222-8333-944455556666"))
    code, obj = _op(iid, "place", repo="wd")
    assert code == 409 and obj["error"] == plainchat.LOST_TEXT and stopped == [] and len(runs) == n
    row = plainchat.get(conn, iid)
    assert (row["fail_kind"], row["tags"]) == ("glitch", "repo:none")           # 아무것도 안 바뀌었다
    assert plainchat.start(conn, iid)["ok"] and len(runs) == n                   # 늦게 뜬 자기 세션을 이어 받는다 — 두 번 뜨지 않는다
    assert [s["bg_id"] for s in tracker.sessions_for(conn, iid)] == ["aaaaaaaa"]


def test_place_never_stops_another_chats_inflight_session(conn, runs, stopped, monkeypatch):
    """같은 글로 연 다른 대화 A 가 막 띄운 세션(기록 전, 이름이 같다)을 B 의 폴더 바꾸기가 끄지 않는다."""
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: True)
    b = _failed(conn, runs)
    a = _inflight(conn)
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, a, bg="aaaaaaaa", sid="aaaaaaaa-1111-4222-8333-944455556666"))
    code, obj = _op(b, "place", repo="wd")
    assert code == 409 and obj["error"] == plainchat.AMBIG_TEXT and stopped == [] and len(runs) == n
    assert plainchat.get(conn, b)["tags"] == "repo:none" and not tracker.sessions_for(conn, a)


def test_retry_never_attaches_another_chats_inflight_session(conn, runs, monkeypatch):
    b = _failed(conn, runs)
    a = _inflight(conn)
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, a, bg="aaaaaaaa"))
    res = plainchat.start(conn, b)
    assert not res["ok"] and res["fail_kind"] == "glitch" and res["error"] == plainchat.AMBIG_TEXT
    assert not tracker.sessions_for(conn, b) and not tracker.sessions_for(conn, a) and len(runs) == n      # 붙이지도 새로 띄우지도 않았다
    _agents(monkeypatch)                                           # 그 세션이 사라지면 새로 띄운다
    plainchat._set(conn, a, turn="", fail_kind="glitch")
    assert plainchat.start(conn, b)["ok"] and len(runs) == n + 1


def test_a_session_another_chat_recorded_as_its_launch_is_not_ours(conn, runs, monkeypatch):
    """다른 대화의 발사 기록(`fail_bg`)이 가리키는 세션은 이름이 같아도 그 대화의 것이다 — 붙이지 않고 이 대화는 새로 띄운다."""
    b = _failed(conn, runs)
    a = L._new(TEXT, nonce="nonce-A0002")[1]["id"]
    plainchat._set(conn, a, fail_kind="glitch", fail_bg="aaaaaaaa", turn="")
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (a,))
    conn.commit()
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, b, bg="aaaaaaaa"))
    assert plainchat.start(conn, b)["ok"] and len(runs) == n + 1
    assert [s["bg_id"] for s in tracker.sessions_for(conn, b)] == ["deadbeef"]


def test_a_chat_with_its_session_recorded_does_not_block_ours(conn, runs, monkeypatch):
    """같은 이름의 다른 대화가 이미 세션을 붙였으면 그 발사는 끝난 것이라, 기록 없는 이 세션은 이 대화의 것이다."""
    b = _failed(conn, runs)
    other = L._new(TEXT, nonce="nonce-A0003")[1]["id"]
    assert tracker.sessions_for(conn, other)
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, b, bg="aaaaaaaa"), L._live_row(conn, other, bg="deadbeef", sid=tracker.sessions_for(conn, other)[0]["claude_sid"] or "x"))
    assert plainchat.start(conn, b)["ok"] and len(runs) == n
    assert [s["bg_id"] for s in tracker.sessions_for(conn, b)] == ["aaaaaaaa"]


def test_two_unrecorded_sessions_of_one_name_are_not_guessed(conn, runs, stopped, monkeypatch):
    b = _failed(conn, runs)
    n = len(runs)
    _agents(monkeypatch, L._live_row(conn, b, bg="aaaaaaaa"), L._live_row(conn, b, bg="bbbbbbbb", late=5))
    assert plainchat.start(conn, b)["error"] == plainchat.AMBIG_TEXT and not tracker.sessions_for(conn, b) and len(runs) == n
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, issue=None: True)
    assert _op(b, "place", repo="wd")[0] == 409 and stopped == []


# ── 수리 1 — 배치가 띄운 대화는 이력을 남기고 잡 「판 깨우기」가 끈다 ─────────

def _pan_wake_runs(conn):
    job = tracker.batch_job_by_key(conn, "pan-wake")
    return [(r["ok"], r["detail"]) for r in tracker.batch_runs(conn, limit=20, job_id=job["id"])]


def test_batch_launch_of_a_held_chat_leaves_a_run_row(conn, runs):
    batch.ensure_catalog_seed(conn)
    iid = _held()
    _room(10)
    assert batch.start_held_chats() == 1
    assert _pan_wake_runs(conn) == [(1, f"[대화] #{iid} launched")]
    assert batch.start_held_chats() == 0 and len(_pan_wake_runs(conn)) == 1        # 띄운 것이 없는 점검은 줄을 안 남긴다


def test_batch_launch_failure_is_a_run_row_too(conn, runs):
    batch.ensure_catalog_seed(conn)
    iid = _held()
    _room(10)
    runs.rc, runs.out = 1, "boom"
    assert batch.start_held_chats() == 0
    assert _pan_wake_runs(conn) == [(0, f"[대화] #{iid} launch-failed: glitch")] and "boom" not in str(_pan_wake_runs(conn))


def test_switching_the_wake_job_off_keeps_held_chats_waiting(conn, runs):
    batch.ensure_catalog_seed(conn)
    iid = _held()
    _room(10)
    job = tracker.batch_job_by_key(conn, "pan-wake")
    conn.execute("UPDATE batch_job SET enabled=0 WHERE id=?", (job["id"],))
    conn.commit()
    assert batch.start_held_chats() == 0 and runs == [] and plainchat.get(conn, iid)["hold_at"]
    assert _pan_wake_runs(conn) == []
    card = plainchat.start_card(conn, iid)
    assert card["title"] == "배치가 꺼져 있어 저절로는 시작하지 않는다" and _shown(conn)[iid].sub == "배치가 꺼져 있어 시작하지 않는다"
    assert _op(iid, "startnow")[1]["ok"] and len(runs) == 1                         # 사람이 누르는 길은 그대로다


# ── 수리 1 — 첨부 ───────────────────────────────────────────────────────────

def test_resending_without_a_fids_field_keeps_every_attachment(conn, runs):
    iid = _held(files=[("a.png", PNG), ("b.png", PNG)])
    _op(iid, "recall")
    code, obj = L._new("서버 로그부터 봐 줘", nonce="nonce-0009", **{"from": str(iid), "repo": "none"})
    assert code == 200 and sorted(f["name"] for f in tracker.files_for(conn, iid)) == ["a.png", "b.png"]


def test_an_explicit_empty_fids_drops_them(conn, runs):
    iid = _held(files=[("a.png", PNG)])
    _op(iid, "recall")
    code, obj = L._new("서버 로그부터 봐 줘", nonce="nonce-0009", **{"from": str(iid), "fids": "", "repo": "none"})
    assert code == 200 and tracker.files_for(conn, iid) == []


def test_hidden_old_attachments_do_not_count_toward_the_limit(conn, runs):
    iid = _gone(conn, runs)
    old = [("o%d.txt" % i, b"x") for i in range(3)]
    plainchat._save_files(conn, iid, old)
    conn.execute("UPDATE issue_file SET created='2026-10-01T09:00:00' WHERE issue_id=?", (iid,))
    conn.commit()
    _room(98, _later())
    assert _op(iid, "restart", text="이어서", hold="1")[1]["held"]
    top = plainchat.issue_file.MAX_UPLOAD_FILES
    assert _op(iid, "add", text="", files=[("n%d.txt" % i, b"y") for i in range(top)])[0] == 200
    assert _op(iid, "add", text="", files=[("z.txt", b"y")])[0] == 400

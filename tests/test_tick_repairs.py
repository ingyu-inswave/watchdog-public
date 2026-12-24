"""막힌 자동 수리와 권한 요청에 걸린 배치 세션의 폰 알림(이슈 #20277) — `tick.check_repairs`.

지키는 것: 막힘마다 한 번이고 풀렸다 다시 막히면 또 한 번 · 누르면 그 잡 줄 · 등록부를 못 읽으면 그대로 · 조용시간에 막힌 것은 끝난 뒤 간다 ·
권한 요청 알림과 `mainfix` 알림, 「세션 막힘」과 겹치지 않는다 · 풀리면 폰에서 내린다. 시각은 오늘 자정 기준 상대값이다(절대 날짜 금지)."""
import datetime as dt
import json

import pytest

import autorepair
import batch
import config
import notify
import permask
import retract
import sessionlist
import tick
import tracker
import transcript
from helpers import capture_notes, fake_job, write_job_state

NOON = dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
NIGHT = NOON.replace(hour=3)
MORNING = NOON.replace(hour=7, minute=30)
BG = "aaaaaaaa"
SID = BG + "-1"
MAIN = "/merge?repo=watchdog#main-watchdog"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(batch, "_ensure_plugin_jobs", lambda: None)
    monkeypatch.setattr(batch, "_limit_stopped", lambda sid: False)
    fake_job(monkeypatch, "fix", {"name": "수리", "action": "session", "owner": "rk", "repair_tag": "CI", "follows": "lead",
                                 "payload": "x", "seed": []})
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def live(monkeypatch):
    """등록부 대역 — `live.rows` 를 None 으로 두면 못 읽은 것이다."""
    class Live:
        rows = []
    box = Live()
    monkeypatch.setattr(autorepair, "read_live", lambda: box.rows)
    return box


def row(at, bg=BG, name="batch-fix", status="waiting", waiting_for="permission prompt", mins=5):
    ms = int((at - dt.timedelta(minutes=mins)).timestamp() * 1000)
    return {"bg": bg, "sid": bg + "-1", "name": name, "status": status, "waiting_for": waiting_for, "started_at": ms,
            "status_at": ms, "spare": False}


def issue(conn, tags="repo:watchdog", title="빨강", at=NOON):
    iid = tracker.create(conn, title, tags=f"{tags},{tracker.REPAIR_TAG}", size="S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", ((at - dt.timedelta(hours=1)).isoformat(), iid))
    conn.commit()
    return iid


def bind(conn, iid, bg=BG, at=NOON - dt.timedelta(minutes=30)):
    """세션 행의 뜬 시각도 시험 시계로 둔다 — 실제 시각이면 자정~11시에 이슈(11:00)보다 먼저 떠 「안 뜸」으로 읽힌다."""
    tracker.add_session(conn, iid, "x", claude_sid=bg + "-1", bg_id=bg, notify=1)
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id=? AND issue_id=?", (at.isoformat(timespec="seconds"), bg, iid))
    conn.commit()


def job(conn):
    return tracker.batch_job_create(conn, "fix", "fix", "수리", enabled=True)


def run(conn, at):
    return tick.check_repairs(conn, now=at.isoformat())


def mins(n):
    return dt.timedelta(minutes=n)


def ledger(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM notification ORDER BY id")]


def ask(conn, at, **kw):
    """권한 요청 행 하나 — 승인 화면 알림까지 낸 것이면 `told`."""
    told, state = kw.pop("told", True), kw.pop("state", "pending")
    rid = conn.execute(
        "INSERT INTO perm_ask(key_hash,created_at,expires_at,session_id,seen_at,state) VALUES('k',?,?,?,?,?)",
        (permask._stamp(at - mins(5)), permask._stamp(at + mins(600)), SID, permask._stamp(at), state)).lastrowid
    conn.execute("INSERT INTO notification(at,kind,title,dedup,sent) VALUES(?,'perm_ask','t',?,?)",
                 (permask._stamp(at - mins(5)), f"perm_ask:{rid}", int(told)))
    conn.commit()
    return rid


# ── 막힘마다 한 번 ────────────────────────────────────────────────────

def test_stuck_line_is_told_once_and_opens_its_place(conn, sent, live):
    iid = issue(conn)
    assert len(run(conn, NOON)) == 1
    assert run(conn, NOON + mins(5)) == [] and run(conn, NOON + mins(90)) == []
    note, = sent
    assert note["url"] == config.OPS_SVC_BASE + MAIN
    assert (note["kind"], note["lane"], note["prio"]) == ("blocked", "alert", 4)
    assert f"#{iid}" in note["title"] and "수리 세션이 안 뜸" in note["body"]
    assert ledger(conn)[0]["issue_id"] == iid


def test_reopened_red_waits_for_its_turn_without_a_note(conn, sent, live):
    """닫힌 뒤 재발해 수리 잡이 곧 뜰 차례면 조용하다 — 지난 회차의 발사를 세면 거짓 막힘이 울린다."""
    jid = job(conn)
    iid = issue(conn, tags="CI,repo:rk")
    bind(conn, iid)
    conn.execute("UPDATE issue_session SET created=?", ((NOON - mins(50)).isoformat(),))
    tracker.add_log(conn, iid, "[재발 — 닫힌 뒤] 게이트 run 1", at=(NOON - mins(5)).isoformat())
    conn.commit()
    assert run(conn, NOON) == [] and run(conn, NOON + mins(5)) == [] and sent == []


def test_stuck_again_after_recovery_is_told_again(conn, sent, live):
    iid = issue(conn)
    run(conn, NOON)
    tracker.update(conn, iid, state="hold")
    assert run(conn, NOON + mins(5)) == []
    tracker.update(conn, iid, state="open")
    run(conn, NOON + mins(10))
    run(conn, NOON + mins(15))
    assert len(sent) == 2


def test_line_that_is_not_stuck_is_silent(conn, sent, live):
    tracker.add_decision(conn, issue(conn), title="물음", body="")
    iid = issue(conn)
    bind(conn, iid)
    live.rows = [row(NOON, name="x", status="busy", waiting_for="")]
    assert run(conn, NOON) == [] and sent == []


def test_stuck_for_another_reason_is_the_same_stuck(conn, sent, live):
    iid = issue(conn)
    bind(conn, iid)
    live.rows = [row(NOON, name="x", status="idle", waiting_for="", mins=90)]
    run(conn, NOON)
    live.rows = []
    run(conn, NOON + mins(5))
    run(conn, NOON + mins(10))
    assert len(sent) == 1


def test_session_gone_is_told_on_the_second_look(conn, sent, live):
    """막 띄운 세션과 이어 띄우는 사이의 세션은 등록부에 잠깐 없다."""
    bind(conn, issue(conn))
    assert run(conn, NOON) == []
    run(conn, NOON + mins(5))
    assert "수리 세션이 끝났는데" in sent[0]["body"]


def test_unread_registry_neither_clears_nor_sends(conn, sent, live):
    iid = issue(conn)
    live.rows = None
    assert run(conn, NOON) == [] and retract.repairs_stuck(conn) is None
    live.rows = []
    run(conn, NOON + mins(5))
    had = retract.repairs_stuck(conn)
    assert list(had) == [f"i{iid}"]
    live.rows = None
    run(conn, NOON + mins(10))
    assert retract.repairs_stuck(conn) == had
    live.rows = []
    run(conn, NOON + mins(15))
    assert len(sent) == 1


# ── 배치 세션 ─────────────────────────────────────────────────────────

def test_batch_session_without_an_issue(conn, sent, live):
    jid = job(conn)
    live.rows = [row(NOON)]
    run(conn, NOON)
    run(conn, NOON + mins(5))
    note, = sent
    assert note["url"] == f"{config.OPS_SVC_BASE}/batch?job={jid}#job-{jid}"
    assert "배치 세션: 수리" in note["title"] and "권한 요청" in note["body"]


def test_just_asked_waits_for_the_next_look(conn, sent, live):
    job(conn)
    live.rows = [row(NOON, mins=0)]
    assert run(conn, NOON) == []
    run(conn, NOON + mins(5))
    assert run(conn, NOON + mins(5)) == []
    live.rows = [row(NOON + mins(5))]
    run(conn, NOON + mins(5))
    assert len(sent) == 1


def asked(at, mins=5, **kw):
    """글로 묻고 멈춘 배치 세션 — 등록부에는 `idle`, 잡 상태에만 물음이 남는다."""
    write_job_state(BG, {"state": "blocked", "tempo": "blocked"})
    return row(at, status="idle", waiting_for="", mins=mins, **kw)


def test_batch_session_that_asked_in_text_is_told_once(conn, sent, live):
    """이슈에 안 묶여 결정 알림도 「세션 막힘」도 못 받는다 — 여기서 안 알리면 아무도 모른다."""
    jid = job(conn)
    live.rows = [asked(NOON, mins=0)]
    assert run(conn, NOON) == []
    live.rows = [asked(NOON)]
    run(conn, NOON + mins(5))
    run(conn, NOON + mins(300))
    note, = sent
    assert note["url"] == f"{config.OPS_SVC_BASE}/batch?job={jid}#job-{jid}"
    assert note["lane"] == "ask" and note["title"] == "답 필요 · 배치 세션: 수리" and "답을 기다린다" in note["body"]
    live.rows = [row(NOON)]                                     # 답한 뒤 권한 요청에 걸리면 다른 막힘이다
    run(conn, NOON + mins(305))
    assert len(sent) == 2 and sent[1]["lane"] == "alert" and "권한 요청" in sent[1]["body"]


@pytest.mark.parametrize("say,lane,words", [("끝냈다. 이대로 지울까요?", "ask", "이대로 지울까요?"), ("정리를 끝냈다.", "result", "묻지 않고 멈췄다")])
def test_batch_session_note_says_what_it_asked(conn, sent, live, tmp_path, monkeypatch, say, lane, words):
    """물은 문장을 싣고, 묻지 않았으면 소리 없는 갈래다(이슈 #20698) — 이슈에 안 묶여 다른 그물이 없으니 빼지는 않는다."""
    f = tmp_path / "t.jsonl"
    f.write_text(json.dumps({"type": "assistant", "timestamp": "2026-12-09T00:18:30.000Z", "message": {"content": [{"type": "text", "text": say}]}}) + "\n")
    monkeypatch.setattr(transcript, "path_for", lambda _sid: str(f))
    job(conn)
    live.rows = [asked(NOON)]
    run(conn, NOON)
    note, = sent
    assert note["lane"] == lane and words in note["body"]


def test_repair_session_that_asked_in_text(conn, sent, live):
    """수리 잡의 세션은 이슈에 안 묶인다 — 이슈가 있어도 글 물음은 여기서 알린다. 결정으로 물었거나 머지를 기다리면 아니다."""
    job(conn)
    iid = issue(conn, tags="CI,repo:rk")
    live.rows = [asked(NOON)]
    did = tracker.add_decision(conn, iid, title="물음", body="")
    assert run(conn, NOON) == []
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (did,))
    rid = conn.execute("INSERT INTO merge_request(issue_id,branch,base,green,state,created,updated)"
                       " VALUES(?,'b','main','g','approved','','')", (iid,)).lastrowid
    conn.commit()
    assert run(conn, NOON) == []
    conn.execute("UPDATE merge_request SET state='canceled' WHERE id=?", (rid,))
    conn.commit()
    run(conn, NOON)
    assert len(sent) == 1 and sent[0]["lane"] == "ask"


def test_bound_session_that_asked_in_text_is_left_to_session_blocked(conn, sent, live):
    job(conn)
    bind(conn, tracker.create(conn, "사람 이슈", size="S"))
    live.rows = [asked(NOON)]
    assert run(conn, NOON) == [] and sent == []


def test_batch_session_on_a_question_card_is_silent(conn, sent, live):
    """질문 카드는 승인 화면 알림(`perm_ask`)이 맡는다."""
    job(conn)
    live.rows = [row(NOON, waiting_for="dialog open")]
    assert run(conn, NOON) == [] and sent == []


def test_one_session_for_two_issues_is_one_note(conn, sent, live):
    jid = job(conn)
    issue(conn, tags="CI,repo:rk")
    issue(conn, tags="CI,repo:rk")
    live.rows = [row(NOON)]
    run(conn, NOON)
    note, = sent
    assert note["url"].endswith(f"#job-{jid}")


def test_issue_made_while_the_session_waits_is_the_same_stuck(conn, sent, live):
    job(conn)
    live.rows = [row(NOON)]
    run(conn, NOON)
    iid = issue(conn, tags="CI,repo:rk")
    live.rows = [row(NOON + mins(5), mins=10)]
    run(conn, NOON + mins(5))
    assert len(sent) == 1 and list(retract.repairs_stuck(conn)) == [f"i{iid}"]


# ── 조용시간과 실패 ───────────────────────────────────────────────────

def test_quiet_hours_hold_it_until_the_morning(conn, sent, live):
    issue(conn, at=NIGHT)
    assert run(conn, NIGHT) == [] and ledger(conn) == []
    run(conn, MORNING)
    assert len(sent) == 1
    run(conn, MORNING + mins(5))
    assert len(sent) == 1


def test_failed_send_is_tried_again_later(conn, monkeypatch, live):
    sent = capture_notes(monkeypatch, ok=False)
    issue(conn)
    run(conn, NOON)
    run(conn, NOON + mins(5))
    assert len(sent) == 1
    run(conn, NOON + mins(30))
    assert len(sent) == 2


def test_muted_kind_leaves_one_row(conn, sent, live, monkeypatch):
    pref = notify.load_pref(conn)
    monkeypatch.setattr(notify, "load_pref", lambda c, user=None: dict(pref, deliver={"blocked": "off"}))
    issue(conn)
    run(conn, NOON)
    run(conn, NOON + mins(5))
    assert sent == [] and [r["gate"] for r in ledger(conn)] == ["mute"]


# ── 겹침 ──────────────────────────────────────────────────────────────

def test_open_permission_request_is_left_to_its_own_note(conn, sent, live):
    job(conn)
    rid = ask(conn, NOON, told=False)
    live.rows = [row(NOON)]
    assert run(conn, NOON) == [] and sent == []
    conn.execute("UPDATE perm_ask SET state='expired' WHERE id=?", (rid,))      # 폰에 못 가고 닫힌 요청이다
    conn.commit()
    run(conn, NOON)
    assert len(sent) == 1


@pytest.mark.parametrize("state", ["expired", "allow"])
def test_request_already_told_for_this_wait(conn, sent, live, state):
    job(conn)
    ask(conn, NOON, state=state)
    live.rows = [row(NOON)]
    assert run(conn, NOON) == []
    later = NOON + mins(60)                     # 앞 요청과 상관없는 새 기다림
    live.rows = [row(later)]
    run(conn, later)
    assert len(sent) == 1


def mainfix_told(conn, iid, at, **kw):
    notify.emit_detail("report_ask", "수리 세션을 못 띄웠다", url=config.OPS_SVC_BASE + MAIN, prio=4, issue_id=iid,
                       now=at.isoformat(), conn=conn, **kw)


def test_mainfix_note_is_not_repeated(conn, sent, live):
    iid = issue(conn)
    mainfix_told(conn, iid, NOON - mins(50))
    assert run(conn, NOON) == [] and len(sent) == 1
    bind(conn, iid)                             # 사람이 띄운 세션이 끝난 것은 새 막힘이다
    live.rows = [row(NOON, name="x", status="busy", waiting_for="")]
    run(conn, NOON + mins(5))
    live.rows = []
    run(conn, NOON + mins(10))
    run(conn, NOON + mins(15))
    assert len(sent) == 2


def test_another_session_report_does_not_count_as_told(conn, sent, live):
    iid = issue(conn)
    notify.emit_detail("report_ask", "봐 달라", url=f"{config.OPS_SVC_BASE}/issues/{iid}", issue_id=iid,
                       now=(NOON - mins(50)).isoformat(), conn=conn)
    run(conn, NOON)
    assert len(sent) == 2


def test_mainfix_note_held_at_night_comes_once_in_the_morning(conn, sent, live):
    iid = issue(conn, at=NIGHT)
    mainfix_told(conn, iid, NIGHT)
    assert [r["gate"] for r in ledger(conn)] == ["quiet"]
    tracker.setting_set(conn, "notify.quiet_last", "1")
    run(conn, MORNING)
    digest = []
    tick.check_quiet_release(conn, now=MORNING.isoformat(), emit_fn=lambda **kw: digest.append(kw))
    assert len(sent) == 1 and digest == []


def test_morning_digest_still_counts_other_reports(conn, live):
    mainfix_told(conn, None, NIGHT)
    tracker.setting_set(conn, "notify.quiet_last", "1")
    digest = []
    tick.check_quiet_release(conn, now=MORNING.isoformat(), emit_fn=lambda **kw: digest.append(kw))
    assert [d["title"] for d in digest] == ["밤사이 1건"]


def test_session_blocked_note_leaves_permission_waits_of_repairs(conn, live, tmp_path, monkeypatch):
    """자동 수리 세션의 권한 요청은 「세션 막힘」을 내지 않는다. 물음으로 바뀌면 그때 낸다."""
    monkeypatch.setattr(sessionlist, "context_for", lambda c, bg: None)
    iid = issue(conn)
    bind(conn, iid)
    got = []

    def agents():
        tick.check_agents(lambda: [{"id": BG, "state": "blocked"}], str(tmp_path / "s.json"), tick._notify_targets,
                          emit_fn=lambda **kw: got.append(kw) or True, stop_fn=tick._stops)
    live.rows = [row(NOON, name="x")]
    agents()
    live.rows = None                            # 모르면 미룬다
    agents()
    assert got == []
    live.rows = [row(NOON, name="x", waiting_for="dialog open")]
    agents()
    assert [g["dedup"] for g in got] == [f"blocked:{BG}"]


def test_session_blocked_note_of_a_persons_issue_is_untouched(conn, live):
    iid = tracker.create(conn, "사람 일", tags="repo:watchdog", size="S")
    bind(conn, iid)
    live.rows = None
    assert tick._repair_perm_waits(conn, [BG]) == set()


def test_stops_survive_a_broken_repair_look(conn, monkeypatch, capsys):
    bind(conn, issue(conn))

    def boom():
        raise RuntimeError("등록부 고장")
    monkeypatch.setattr(autorepair, "read_live", boom)
    assert tick._repair_perm_waits(conn, [BG]) == set()
    assert "등록부 고장" in capsys.readouterr().err


# ── 거두기 ────────────────────────────────────────────────────────────

def test_note_is_taken_down_when_the_line_recovers(conn, sent, live, monkeypatch):
    gone = []
    monkeypatch.setattr(retract, "_clearers", lambda: [("x", lambda seq: gone.append(seq) or True)])
    tracker.setting_set(conn, retract.FROM_KEY, "0")
    iid = issue(conn)
    run(conn, NOON)
    retract.sweep(conn, now=(NOON + mins(1)).isoformat(), agents_state={})
    assert gone == []
    tracker.update(conn, iid, state="done")
    run(conn, NOON + mins(5))
    retract.sweep(conn, now=(NOON + mins(5)).isoformat(), agents_state={})
    assert gone == [sent[0]["seq"]]


def test_unreadable_table_takes_nothing_down(conn):
    row = {"kind": "blocked", "dedup": f"{retract.REPAIR_HEAD}i1:x", "issue_id": 1}
    for raw, done in (("", False), ("깨짐", False), ("[]", False), ("{}", True)):
        tracker.setting_set(conn, retract.REPAIR_KEY, raw)
        assert retract.resolved(conn, row, NOON.isoformat(), {}) is done

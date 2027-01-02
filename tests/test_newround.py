"""이어 띄울 수 없는 대화에서 보낸 글이 새 회차를 띄운다(이슈 #20808) — 판정·보내기·띄우기·화면.

실제 사고: 닫힌 이슈 #2679 의 마지막 회차는 머지 수리라 세션 번호가 비어 있었고 워크트리는 지워졌다. 글 칸은 「보낼 세션이 없다」로 잠겼고
「세션 띄우기」는 단추가 없는 자리로 가는 링크였다."""
import datetime
import json
import os
import pathlib
import re
from html import unescape

import pytest

import chatsched
import forcerelay
import issues
import newround
import sessionchat
import sessionchat_data as sd
import talk_data as tk
import talkacts
import talkflow
import talkview
import tracker
import transcript
import transcript_data as td


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def spawned(monkeypatch):
    got = []
    monkeypatch.setattr(forcerelay, "_spawn", got.append)
    return got


def _issue(conn, tmp_path, monkeypatch, *, done=True, cwd="/gone/wt", blank_sid=True, record=True):
    """회차 하나인 이슈 → (번호, 세션 번호, bg). `blank_sid` 면 회차 행의 세션 번호가 비었다(머지 수리)."""
    iid = tracker.create(conn, "끝난 일", size="S")
    sid, bg = tk.session(conn, iid, 0, n=1)
    if record:
        tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p0", ts=tk.z(1)), td.answer("끝", ts=tk.z(5))])
    else:
        monkeypatch.setattr(transcript, "look_fresh", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "home_cwd", lambda s: cwd)
    transcript._CWDS.clear()
    transcript._BG_SIDS.clear()
    if blank_sid:
        conn.execute("UPDATE issue_session SET claude_sid='' WHERE issue_id=?", (iid,))
        conn.commit()
    if done:
        tracker.update(conn, iid, state="done")
    return iid, sid, bg


def _need(conn, iid, registry=()):
    ths = talkflow.threads(conn, iid, agents={}, registry=list(registry))
    return newround.need(conn, iid, tracker.get(conn, iid), ths[-1] if ths else None, threads=ths, registry=list(registry))


def _send(conn, iid, sid, text="이어서 물어볼 것이 있다", **kw):
    a = dict(agents={}, agents_err="", agents_all=lambda: ([], ""), resume=lambda *a, **k: pytest.fail("이어 띄우지 않는다"),
             lookup=lambda s: None, post=lambda *a, **k: pytest.fail("소켓에 안 보낸다"), registry=lambda: [])
    a.update(kw)
    return sessionchat.send(conn, iid, {"sid": [sid], "text": [text]}, [], **a)


def _attrs(h):
    return {k: unescape(v) for k, v in re.findall(r' (data-[a-z-]+)="([^"]*)"', re.match(r'<div class="sc-frag"[^>]*>', h)[0])}


# ── 세션 번호가 빈 회차 ────────────────────────────────────────────────────

def test_blank_sid_is_found_by_record_name(conn, tmp_path, monkeypatch):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    assert [s for s, _r in sessionchat.issue_sids(tracker.sessions_for(conn, iid), {})] == [sid]
    assert sessionchat._check_sid(conn, iid, sid, {}, "")[1] is None


# ── 판정 ──────────────────────────────────────────────────────────────────

def test_need_when_folder_is_gone(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch)
    nd = _need(conn, iid)
    assert (nd.n_old, nd.n, nd.shut, nd.done) == (1, 2, "", True)
    assert nd.note() == "1회차는 작업 폴더가 지워져 이어 띄울 수 없다. 보내면 2회차가 새로 뜨고 이슈가 진행으로 바뀐다"


def test_open_issue_does_not_speak_of_state(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch, done=False)
    assert _need(conn, iid).note().endswith("보내면 2회차가 새로 뜬다")


def test_no_need_when_folder_is_there(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch, cwd=str(tmp_path))
    assert _need(conn, iid) is None


def test_no_need_when_alive(conn, tmp_path, monkeypatch):
    iid, sid, bg = _issue(conn, tmp_path, monkeypatch)
    assert _need(conn, iid, [sd.reg(sid, bg)]) is None


def test_need_when_never_launched_only_if_closed(conn):
    iid = tracker.create(conn, "띄운 적 없다", size="S")
    assert _need(conn, iid) is None
    tracker.update(conn, iid, state="done")
    assert _need(conn, iid).note() == "이 이슈는 세션을 띄운 적이 없다. 보내면 1회차가 새로 뜨고 이슈가 진행으로 바뀐다"


def test_shut_says_what_to_press(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE issue SET tags='조정' WHERE id=?", (iid,))
    conn.commit()
    assert _need(conn, iid).shut == newround.SHUT_COORD


# ── 보내기 ────────────────────────────────────────────────────────────────

def test_send_parks_and_launches(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    code, obj = _send(conn, iid, sid)
    assert (code, obj["state"], obj["parked"], obj["round"]) == (200, "held", 1, 2)
    assert [r["text"] for r in tracker.parked_chats(conn, iid)] == ["이어서 물어볼 것이 있다"]
    row = tracker.relay_row(conn, iid)
    assert (row["state"], row["d"]["round"], row["d"]["n_new"]) == ("launching", 1, 2) and spawned == [row["id"]]
    # 뜨는 중에 보낸 글은 또 띄우지 않고 받아 둔다
    code, obj = _send(conn, iid, sid, "하나 더")
    assert (code, obj["parked"]) == (200, 1) and len(spawned) == 1
    assert len(tracker.parked_chats(conn, iid)) == 2


def test_send_without_any_round(conn, spawned):
    iid = tracker.create(conn, "띄운 적 없다", size="S")
    assert _send(conn, iid, "")[0] == 400
    tracker.update(conn, iid, state="done")
    code, obj = _send(conn, iid, "")
    assert (code, obj["round"]) == (200, 1) and len(spawned) == 1
    assert _send(conn, iid, "", "둘째")[0] == 200 and len(spawned) == 1


def test_send_refused_writes_nothing(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    monkeypatch.setattr(newround.driver, "refusal", lambda *a: "모델을 못 물었다")
    code, obj = _send(conn, iid, sid)
    assert code == 409 and obj["error"] == "모델을 못 물었다" and "mid" not in obj
    assert not spawned and not tracker.parked_chats(conn, iid) and tracker.relay_row(conn, iid) is None


def test_mark_send_does_not_launch(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    assert _send(conn, iid, sid, wake_async=False)[0] == 409 and not spawned


# ── 띄우기 ────────────────────────────────────────────────────────────────

NEW = "bbbbbbbb-1111-4222-8333-944455556666"


def _deps(conn, seen, *, res=None):
    def launch(c, iid, row, opts, prompt):
        seen["prompt"] = prompt
        if res is None:
            tracker.add_session(c, iid, "2회", NEW, "bbbbbbbb")
        return res or issues.LaunchResult("ok", bg="bbbbbbbb")
    return forcerelay.Deps(registry=lambda: [{"sid": NEW, "bg": "bbbbbbbb", "sock": "/s/b", "status": "idle", "pid": 1, "cwd": ""}],
                           launch=launch, post=lambda sock, body: seen.setdefault("posts", []).append((sock, body)),
                           sock_exists=lambda s: True, sleep=lambda s: None)


def test_run_launches_and_hands_over(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    _send(conn, iid, sid)
    seen = {}
    assert forcerelay.run(spawned[0], deps=_deps(conn, seen), conn=conn) == "done"
    assert "그 글이 먼저다" in seen["prompt"] and "에 닫혔고" in seen["prompt"] and f"session-tail {sid}" in seen["prompt"]
    assert len(seen["posts"]) == 1 and "이어서 물어볼 것이 있다" in seen["posts"][0][1]
    assert not tracker.parked_chats(conn, iid) and tracker.relay_row(conn, iid)["state"] == "done"


def test_failed_launch_keeps_text_and_offers_retry(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    _send(conn, iid, sid)
    seen = {}
    bad = issues.LaunchResult("fail", code=502, reason="ssh 가 끊겼다")
    assert forcerelay.run(spawned[0], deps=_deps(conn, seen, res=bad), conn=conn) == "failed"
    assert len(tracker.parked_chats(conn, iid)) == 1
    fr = forcerelay.stage_of(conn, iid)
    h = talkview.frelay_now_html(fr)
    assert "2회차를 못 띄웠다" in h and "ssh 가 끊겼다" in h and 'data-act="relaunch"' in h and "회차는 껐다" not in h
    assert talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=[], now=None) == "next"
    assert newround.retry(conn, iid) is True and len(spawned) == 2
    assert tracker.relay_row(conn, iid)["state"] == "launching"


# ── 화면 ──────────────────────────────────────────────────────────────────

def _flow(iid, conn):
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert code == 200
    return h


def test_flow_opens_the_box(conn, tmp_path, monkeypatch):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    h = _flow(iid, conn)
    a = _attrs(h)
    assert (a["data-lock"], a["data-sid"], a["data-ph"]) == ("", sid, "보내면 2회차를 띄운다")
    assert a["data-round"].startswith("1회차는 작업 폴더가 지워져")
    assert "정보 면에서 세션을 띄운다" not in h


def test_flow_shut_has_reason(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch)
    monkeypatch.setattr(newround.driver, "refusal", lambda *a: "모델을 못 물었다")
    a = _attrs(_flow(iid, conn))
    assert a["data-lock"] == "shut" and a["data-lock-why"].endswith("모델을 못 물었다")


def test_page_has_no_dead_link(conn, tmp_path, monkeypatch):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch)
    code, h = talkview.render_page("t", iid, agents={}, registry=[])
    form = h[h.index('class="sc-form"'):]
    form = form[:form.index("</form>")]
    assert code == 200 and "#launch" not in form and "<textarea" in form and " disabled" not in form.split("<textarea")[1].split(">")[0]
    assert "보내면 2회차가 새로 뜨고 이슈가 진행으로 바뀐다" in form


# ── 겹침과 남은 줄(머지 전 리뷰) ──────────────────────────────────────────

def test_second_text_during_lookup_is_parked(conn, tmp_path, monkeypatch, spawned):
    """끝난 세션 목록을 묻는 몇 초 사이에 앞 글이 새 회차를 띄우기 시작했다 — 「작업 폴더가 없다」로 튕기지 않고 받아 둔다."""
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)

    def slow():
        if not spawned:
            assert _send(conn, iid, sid, "첫 글")[0] == 200
        return [], ""
    code, obj = _send(conn, iid, sid, "둘째 글", agents_all=slow)
    assert (code, obj["parked"]) == (200, 1) and len(spawned) == 1
    assert [r["text"] for r in tracker.parked_chats(conn, iid)] == ["첫 글", "둘째 글"]


def test_text_during_another_launch_waits_for_it(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch, done=False)
    monkeypatch.setattr(issues, "_LAUNCHING", {iid})
    assert _send(conn, iid, sid)[0] == 200 and not spawned
    assert len(tracker.parked_chats(conn, iid)) == 1 and tracker.relay_row(conn, iid) is None


@pytest.mark.parametrize("held", ["누름", "산 세션"])
def test_run_yields_to_another_launch(conn, tmp_path, monkeypatch, spawned, held):
    """표식을 세운 뒤 띄우기 앞에 다른 띄우기가 먼저 잡았다 — 세션이 둘 뜨지 않고 글은 남는다."""
    iid, sid, bg = _issue(conn, tmp_path, monkeypatch, done=False)
    _send(conn, iid, sid)
    if held == "누름":
        monkeypatch.setattr(issues, "_LAUNCHING", {iid})
    else:
        monkeypatch.setattr(issues.sessguard, "registry_rows", lambda: [sd.reg(sid, bg)])
    seen = {}
    assert forcerelay.run(spawned[0], deps=_deps(conn, seen), conn=conn) == "failed"
    assert "prompt" not in seen and len(tracker.parked_chats(conn, iid)) == 1


def test_failed_row_without_text_offers_nothing(conn, tmp_path, monkeypatch, spawned):
    """회차가 떠서 글을 받은 뒤 콘솔이 다시 떠 실패로 적힌 줄 — 다시 띄울 것이 없다."""
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    _send(conn, iid, sid)
    tracker.relay_set(conn, spawned[0], "failed", fail="launch", why="콘솔이 다시 떴다")
    assert forcerelay.stage_of(conn, iid)["st"] == "failed"
    conn.execute("UPDATE issue_session_chat SET state='sent' WHERE issue_id=?", (iid,))
    conn.commit()
    assert not tracker.parked_chats(conn, iid) and forcerelay.stage_of(conn, iid) is None
    assert newround.retry(conn, iid) is None and len(spawned) == 1
    assert talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=[], now=datetime.datetime.now()) == ""


def test_withdrawn_before_launch_does_not_launch(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    _send(conn, iid, sid)
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE issue_id=?", (iid,))
    conn.commit()
    seen = {}
    assert forcerelay.run(spawned[0], deps=_deps(conn, seen), conn=conn) == "done" and "prompt" not in seen


# ── 보내기로만 보낸다 ──────────────────────────────────────────────────────

def test_when_menu_and_voice_fold(conn, tmp_path, monkeypatch, spawned):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch)
    assert _attrs(_flow(iid, conn))["data-nowhen"] == "1"
    _send(conn, iid, sid)
    assert _attrs(_flow(iid, conn))["data-nowhen"] == "1"          # 뜨는 중


@pytest.mark.parametrize("done, want", [(True, "1"), (False, None)])
def test_when_menu_on_resumable(conn, tmp_path, monkeypatch, done, want):
    iid, _sid, _bg = _issue(conn, tmp_path, monkeypatch, cwd=str(tmp_path), done=done)
    assert _attrs(_flow(iid, conn)).get("data-nowhen") == want


@pytest.mark.parametrize("done", [True, False])
def test_fire_now_says_what_to_press(conn, tmp_path, monkeypatch, spawned, done):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch, done=done, blank_sid=False)
    cid = tracker.add_session_chat(conn, iid, sid, "ckeep0001", "socket", "적어 둔 글", [], state="kept")
    row = tracker.session_chat_row(conn, iid, cid)
    d = chatsched.Deps({}, "", lambda: ([], ""), [], None, lambda s: None, None, lambda s: True, None, None, None)
    code, obj = chatsched.fire_now(conn, iid, row, d, now=0, limit=lambda *a: False)
    assert code == 409 and chatsched.TAKE_OUT in obj["error"] and not spawned
    assert tracker.session_chat_row(conn, iid, cid)["state"] == "kept"


# ── 다른 PC 에서 돈 회차 ───────────────────────────────────────────────────

@pytest.fixture
def far(monkeypatch):
    away = {}
    monkeypatch.setattr(newround.sessguard, "home_pc", lambda *a, **k: "w1")
    monkeypatch.setattr(newround.sessguard, "away_why", lambda pc: away.get(pc, ""))
    return away


def test_far_round_without_record(conn, tmp_path, monkeypatch, far):
    iid, sid, bg = _issue(conn, tmp_path, monkeypatch, record=False, blank_sid=False)
    conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00' WHERE issue_id=?", (iid,))
    conn.commit()
    monkeypatch.setattr(transcript, "path_for", lambda s: None)
    assert newround.NO_RECORD in _need(conn, iid).note()
    far["w1"] = "w1 이 닿지 않는다"
    assert _need(conn, iid) is None                                # 살아 있을 수 있다 — 까닭은 `away` 잠금이 말한다


def test_far_folder_is_known_after_a_failed_resume(conn, tmp_path, monkeypatch, far):
    iid, sid, _bg = _issue(conn, tmp_path, monkeypatch, blank_sid=False)
    assert _need(conn, iid) is None                                # 그 PC 의 폴더는 여기서 못 본다
    cid = tracker.add_session_chat(conn, iid, sid, "cfar00001", "resume", "글", [], state="waking")
    tracker.set_session_chat_state(conn, cid, "failed", reason="이어 띄우기 실패: subexec-claude-run: line 102: cd: /w/gone: No such file or directory",
                                   only_from="waking")
    assert newround.NO_FOLDER in _need(conn, iid).note()


# ── 기록 파일이 없는 까닭(이슈 #20914) ─────────────────────────────────────────────

DAY = 86400
PAST, LOST = "1회차는 대화 기록의 보관 기간이 지나 이어 띄울 수 없다", "1회차는 대화 기록 파일을 찾지 못해 이어 띄울 수 없다"


def _ago(sec):
    return (datetime.datetime.now() - datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")


def _lost(conn, ago, *, tags="", **row):
    """기록 파일이 없고 `ago` 초 전에 뜬 회차 하나인 열린 이슈 → (번호, 세션 번호, bg)."""
    iid = tracker.create(conn, "기록이 없는 일", size="S", tags=tags)
    sid, bg = tk.session(conn, iid, 0, n=1)
    row = {"created": _ago(ago), **row}
    conn.execute(f"UPDATE issue_session SET {','.join(k + '=?' for k in row)} WHERE issue_id=?", (*row.values(), iid))
    conn.commit()
    return iid, sid, bg


def _job(bg, ago):
    at = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    f = pathlib.Path(os.environ["WATCHDOG_CLAUDE_JOBS"]) / bg / "state.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"state": "done", "tempo": "idle", "updatedAt": at}))
    return f


def test_a_session_that_ended_hours_ago_is_not_past_keeping(conn):
    iid, _sid, _bg = _lost(conn, 5 * 3600)
    assert _need(conn, iid).why == LOST
    h = _flow(iid, conn)
    assert "이 회차의 기록 파일을 찾지 못했다" in h and "보관 기간" not in h


def test_past_keeping_is_said_when_it_is_past(conn):
    iid, _sid, bg = _lost(conn, 40 * DAY)
    _job(bg, 39 * DAY)
    assert _need(conn, iid).why == PAST
    assert "이 회차 대화는 보관 기간이 지나 없다" in _flow(iid, conn)


@pytest.mark.parametrize("what", ["잡", "깨진 잡", "보낸 글", "붙인 때", "다른 PC", "다른 구동기"])
def test_an_old_start_alone_does_not_make_it_past(conn, what):
    """오래전에 떴어도 어제까지 움직였거나 이 PC 의 기간을 따르지 않는 세션이면 기간 탓이라 하지 않는다."""
    row = {"붙인 때": {"attached_at": _ago(DAY)}, "다른 PC": {"pc": "far"}, "다른 구동기": {"driver": "opencode"}}.get(what, {})
    iid, sid, bg = _lost(conn, 40 * DAY, **row)
    if what == "잡":
        _job(bg, DAY)
    if what == "깨진 잡":
        _job(bg, 39 * DAY).write_text("{")
    if what == "보낸 글":
        cid = tk.chat(conn, iid, 0, sid, "m1", "어제 보낸 글")
        conn.execute("UPDATE issue_session_chat SET updated=? WHERE id=?", (_ago(DAY), cid))
        conn.commit()
    assert talkflow.threads(conn, iid, agents={}, registry=[])[0]["past"] is False


@pytest.mark.parametrize("text,past", [('{"cleanupPeriodDays": 90}', False), ('{"cleanupPeriodDays": 7}', True), ("{}", True),
                                       ('{"cleanupPeriodDays": "x"}', False), ("{", False)])
def test_keeping_days_come_from_the_settings(conn, text, past):
    """Claude Code 설정의 날 수를 따르고, 못 읽으면 지났다고 하지 않는다."""
    p = pathlib.Path(transcript.projects_root()).parent / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    iid, _sid, _bg = _lost(conn, 40 * DAY)
    assert talkflow.threads(conn, iid, agents={}, registry=[])[0]["past"] is past


# ── 꺼진 조수 대화의 「조수 시작」(이슈 #20914) ─────────────────────────────────────────

def _start_button(iid):
    _code, page = talkview.render_page("t", iid, agents={}, registry=[])
    m = re.search(r'<button [^>]*data-act="sec-start"[^>]*>', page)
    return m and m[0]


@pytest.mark.parametrize("tags", ["조수,repo:sample", "조수,repo:none", "조수"])
def test_open_secretary_gets_a_start_button(conn, tags):
    iid, _sid, _bg = _lost(conn, 5 * 3600, tags=tags)
    nd = _need(conn, iid)
    assert nd.start and nd.note() == LOST + ". 「조수 시작」을 누르면 이 대화에 새 세션이 뜬다"
    a = _attrs(_flow(iid, conn))
    assert (a["data-lock"], a["data-sec-start"], a["data-lock-why"]) == ("shut", "1", nd.note())
    assert " hidden" not in _start_button(iid)


def test_closed_or_replaced_secretary_has_no_start(conn):
    iid, _sid, _bg = _lost(conn, 5 * 3600, tags="조수,repo:sample")
    new = tracker.create(conn, "새 조수", size="S", tags="조수,repo:sample")
    nd = _need(conn, iid)
    assert not nd.start and nd.shut == f"이 저장소의 조수는 #{new} 이다 — 새 부탁은 그 조수에게 보낸다"
    tracker.update(conn, iid, state="done")
    nd = _need(conn, iid)
    assert not nd.start and nd.shut == newround.SHUT_SEC
    assert "data-sec-start" not in _attrs(_flow(iid, conn)) and " hidden" in _start_button(iid)


def test_ordinary_issue_has_no_start_button(conn):
    assert _start_button(_lost(conn, 5 * 3600)[0]) is None

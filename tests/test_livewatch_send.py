"""이 일 지켜보기(이슈 #20791) — 폰으로 보내기와 거두기, 끝의 울림, 앱 끝점 `/api/app/watch`. 팀 서버는 루프백 가짜다."""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

import appdoor
import applink
import apppush
import console
import fcm
import livewatch
import notify
import tracker
from livewatch import Facts, Worker, face
from test_apppush import BASE, TEAM, _ms, _phone, _Screen, _site, _stand, _tags, team  # noqa: F401 — 고정구
from test_livewatch_facts import Lists, issue, iso, seal

NOW = dt.datetime.now().replace(microsecond=0)
WATCH = "wd.watch"
ROOT = pathlib.Path(__file__).resolve().parent.parent
DOWN = (503, {"error": "no_key"})


@pytest.fixture(autouse=True)
def clean(conn):
    """조용한 시간 없음. 폰은 결정 수를 이미 받았다(안 그러면 첫 쓸기가 수만 실은 거두기를 따로 보낸다). 스레드에 남긴 부탁은 시험마다 비운다."""
    for k in ("notify.quiet_from", "notify.quiet_to"):
        tracker.setting_set(conn, k, "00:00")
    tracker.setting_set(conn, apppush.DEC_SENT_KEY, "0")

    def wipe():
        livewatch._DOWN.clear()
        livewatch._AGAIN.clear()
        livewatch._ASKED.clear()
    wipe()
    yield
    wipe()


@pytest.fixture
def phone(conn, team):
    pid, key = _phone(conn, team.url, "p1")
    return pid, key


def docs(team, key, permit="p1"):
    return [json.loads(apppush.unseal(key, b["s"])) for _p, b in team.got if b["permit"] == permit]


def put(f, *, ring=False, wid=12, only=None, since=None, until=None):
    return apppush.watch(face(f), wid=wid, iid=f.issue_id, since=since or iso(NOW), until=until or iso(NOW + dt.timedelta(hours=12)),
                         ring=ring, only=only)


BUILD = Facts(7, "보내기 단추", "build", 2, event="커밋", event_at=NOW)


def worker(iid, f=BUILD, **kw):
    """진짜 보내기를 꽂은 `Worker`. `w.f` 를 바꾸면 다음 회차의 재료가 바뀐다."""
    w = Worker(livewatch._phones, mark=lambda c: w.f, facts=lambda c, i, n: livewatch.dataclasses.replace(w.f, issue_id=i),
               lists=Lists(), **kw)
    w.f = f
    return w


# ── 글의 꼴 ─────────────────────────────────────────────────────────────

def test_note_has_every_contract_field(team, phone):
    assert put(BUILD) is True
    (doc,), (_path, sent) = docs(team, phone[1]), team.got[0]
    assert doc.pop("at")
    assert doc == {
        "v": 1, "op": "note", "tag": WATCH, "title": "구현 중 · 확인, 머지 남음", "body": f"{NOW:%H:%M} 커밋 · #7 보내기 단추",
        "url": "/issues/7/talk", "ring": False, "acts": [], "close": [],
        "live": {"id": 12, "since": _ms(iso(NOW)), "step": 2, "tone": "on", "chip": "구현", "until": _ms(iso(NOW + dt.timedelta(hours=12))),
                 "ends": False, "pub": "구현 중 · 확인, 머지 남음", "act": "stop", "act_t": "그만 지켜보기", "word": "구현 중"}}
    assert sent["high"] is True             # 폰이 자고 있어도 닿는다


def test_answer_button_stays_even_when_it_opens_the_same_talk(team, phone):
    put(livewatch.dataclasses.replace(BUILD, mood="ask", event="질문", ask_url="/issues/7/talk"))
    put(livewatch.dataclasses.replace(BUILD, mood="landed", report=31))
    ask, end = docs(team, phone[1])
    assert ask["acts"] == [{"t": "답하기", "u": "/issues/7/talk"}] and ask["live"]["tone"] == "ask"
    assert end["acts"] == [{"t": "리포트 보기", "u": "/issues/7/report/31"}]
    assert (end["live"]["ends"], end["live"]["step"], end["live"]["chip"], end["live"]["act"]) == (True, 5, "", "")


def test_long_title_keeps_live(team, phone):
    put(livewatch.dataclasses.replace(BUILD, title="가나다라" * 1000, mood="ask", ask_url="/decisions?d=3"))
    doc, = docs(team, phone[1])
    assert len(apppush._plain(doc)) <= apppush.PLAIN_MAX and doc["body"].endswith("…")
    assert doc["live"]["chip"] == "답 필요" and len(doc["live"]) == 11


def test_addresses_go_through_outside_links(team, phone, monkeypatch):
    """「도메인으로 열기」의 바꾸기를 다른 알림처럼 지난다."""
    seen = []
    monkeypatch.setattr(notify, "outside_links", lambda note: seen.append((note["url"], [a["url"] for a in note["actions"]])) or note)
    put(livewatch.dataclasses.replace(BUILD, mood="ask", ask_url="/decisions?d=3"))
    assert seen == [(f"{BASE}/issues/7/talk", [f"{BASE}/decisions?d=3"])]


def test_no_phone_or_no_server_is_not_sent(conn, team):
    assert put(BUILD) is False
    _phone(conn, team.url, "p1")
    team.answers["p1"] = DOWN
    assert put(BUILD) is False


def test_copy_console_sends_nothing(conn, monkeypatch):
    """운영 DB 의 사본은 진짜 팀 서버로도, 폰에 직접으로도 안 보낸다."""
    monkeypatch.setattr(apppush, "_post", lambda *a: pytest.fail("보냈다"))
    monkeypatch.setattr(apppush, "_direct", lambda *a: pytest.fail("보냈다"))
    monkeypatch.setattr(apppush.teamapi, "is_copy", lambda *a: True)
    _phone(conn, TEAM, "p1", "fcm-addr")
    assert put(BUILD) is False


def test_only_goes_to_one_phone(conn, team, phone):
    _pid2, key2 = _phone(conn, team.url, "p2")
    assert put(BUILD, only=phone[0]) is True
    assert len(docs(team, phone[1])) == 1 and docs(team, key2, "p2") == []


# ── 거두기 ──────────────────────────────────────────────────────────────

def test_clear_takes_the_note_down(conn, team, phone):
    put(BUILD)
    assert _tags(conn) == {WATCH: 0}
    apppush.watch_clear()
    last = docs(team, phone[1])[-1]
    assert last["op"] == "clear" and [c[0] for c in last["close"]] == [WATCH]
    assert _Screen(phone[1]).feed(*team.got) == {} and _tags(conn) == {}


def test_clear_is_sent_again_to_a_phone_that_missed_it(conn, team, phone):
    _pid2, key2 = _phone(conn, team.url, "p2")
    put(BUILD)
    team.answers["p2"] = (429, {})                  # 한 폰만 못 받았다
    apppush.watch_clear()
    assert _tags(conn) == {WATCH: 1}
    del team.answers["p2"]
    apppush.flush()                                 # 다음 쓸기
    got = [g for g in team.got if g[1]["permit"] == "p2"]
    assert _Screen(key2).feed(*got[:1]) and _Screen(key2).feed(got[0], got[-1]) == {}
    assert _tags(conn) == {}


def sent_to(team, permit):
    return len([g for g in team.got if g[1]["permit"] == permit])


def test_clear_is_sent_again_only_to_the_phone_that_missed_it(conn, team, phone):
    """못 닿은 폰 하나 때문에 이미 거둔 폰을 쓸기마다 깨우지 않는다."""
    _phone(conn, team.url, "p2")
    put(BUILD)
    team.answers["p2"] = (429, {})
    apppush.watch_clear()
    assert (sent_to(team, "p1"), sent_to(team, "p2")) == (2, 2)
    apppush.flush()
    apppush.flush()
    assert (sent_to(team, "p1"), sent_to(team, "p2")) == (2, 4) and _tags(conn) == {WATCH: 1}
    _stand(conn, "n7", closing=1)                   # 다른 표지는 그대로 모두에게 간다
    apppush.flush()
    assert (sent_to(team, "p1"), sent_to(team, "p2")) == (3, 6)
    assert docs(team, phone[1])[-1]["close"] == ["n7"] and _tags(conn) == {WATCH: 1}
    team.answers["p2"] = (401, {})                  # 다시 해도 안 될 폰이 됐다
    apppush.flush()
    assert (sent_to(team, "p1"), sent_to(team, "p2")) == (3, 7) and _tags(conn) == {}


def test_clear_remembers_who_missed_it_across_processes(conn, team, phone):
    """쓸기는 5분마다 새로 뜨는 `tick.py` 도 한다 — 남은 폰을 메모리에 두면 이미 거둔 폰이 5분마다 다시 깨어난다."""
    _phone(conn, team.url, "p2")
    put(BUILD)
    team.answers["p2"] = (429, {})
    apppush.watch_clear()
    code = "import apppush, teamapi; teamapi.is_copy = lambda *a: False; apppush.flush()"
    for _ in range(2):
        subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT, env={**os.environ, "WATCHDOG_TRACKER_DB": str(tracker.DB_PATH)}, timeout=60)
    assert (sent_to(team, "p1"), sent_to(team, "p2")) == (2, 4) and _tags(conn) == {WATCH: 1}


def kept(team, permit="p1"):
    """그 폰에 간 글마다의 (보관 초, 겹치는 표지)."""
    return [(b.get("ttl"), b.get("fold")) for _p, b in team.got if b["permit"] == permit]


def test_watch_messages_replace_each_other_on_a_sleeping_phone(conn, team, phone):
    """도는 글은 한 시간만, 끝과 거두기는 하루 맡긴다. 셋의 표지가 같아 꺼진 폰에는 마지막 것만 남는다."""
    fold = "wd-watch-" + applink.console_id(conn)
    put(BUILD)
    put(livewatch.dataclasses.replace(BUILD, mood="landed"), ring=True)
    apppush.watch_clear()
    assert kept(team) == [(3600, fold), (86400, fold), (86400, fold)]
    assert fcm.FOLD_RE.fullmatch(fold)
    assert apppush.WATCH_KEEP_SEC > livewatch.ALIVE_SEC            # 살아 있다는 다음 글이 오기 전에 사라지면 꺼진 폰에 아무것도 안 남는다


def test_other_messages_never_carry_the_fold(conn, team, phone):
    """지켜보기를 거두는 김에 다른 표지를 함께 실으면, 뒤따른 지켜보기의 글이 그 거두기까지 지운다."""
    put(BUILD)
    _stand(conn, "n7", closing=1)
    apppush.watch_clear()
    apppush.send_note({"kind": "work_done", "title": "끝", "seq": "n8", "mode": "quiet"})
    closes = [(d["close"], k) for d, k in zip(docs(team, phone[1]), kept(team)) if d["op"] == "clear"]
    assert [([c if isinstance(c, str) else c[0] for c in close], bool(k[1])) for close, k in closes] == [([WATCH], True), (["n7"], False)]
    assert kept(team)[-1] == (None, None) and _tags(conn) == {"n8": 0}


def test_late_clear_does_not_replace_a_newer_watch(conn, team, phone):
    """앞 일을 거두는 글은 새로 지켜보는 동안 안 나간다 — 꺼진 폰에 맡긴 새 글을 지운다. 새 글이 앞 장을 덮는다."""
    iid, _wid, _w = on(conn, team)
    team.answers["p1"] = DOWN
    livewatch.stop(conn, iid=iid, why="page", now=NOW)
    livewatch._take_down(conn)
    assert _tags(conn) == {WATCH: 1}
    del team.answers["p1"]
    livewatch.start(conn, issue(conn, "다른 일"), NOW)
    n = len(team.got)
    apppush.flush()
    assert not [d for d in docs(team, phone[1])[n:] if d["close"]] and _tags(conn) == {WATCH: 1}
    livewatch.stop(conn, iid=livewatch.current(conn)["issue_id"], why="page", now=NOW)
    livewatch._take_down(conn)
    assert _tags(conn) == {}


@pytest.mark.parametrize("sinks,goes", [("app", True), ("ntfy", False)])
def test_nothing_goes_once_the_app_sink_is_off(conn, team, phone, monkeypatch, sinks, goes):
    """켠 뒤에 발송처에서 앱을 빼면 지켜보기의 글도 멎는다."""
    iid, _wid, w = on(conn)
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: [sinks])
    assert w.once(conn, NOW) == ("sent" if goes else "same") and len(team.got) == int(goes)


def test_the_card_comes_down_when_the_work_ends_with_the_app_sink_off(conn, team, phone, monkeypatch):
    """발송처에서 앱을 뺀 채 일이 끝나면 끝난 글은 못 가도 서 있던 장은 거둔다 — 안 거두면 끝난 일이 도는 것처럼 남는다."""
    iid, _wid, w = on(conn, team)
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["ntfy"])
    assert end(conn, iid, w, NOW) == ""
    last = docs(team, phone[1])[-1]
    assert last["op"] == "clear" and [t for t, _at in last["close"]] == [WATCH] and _tags(conn) == {}


def test_clear_of_a_later_note_goes_to_all(conn, team, phone):
    """못 거둔 폰의 기록은 그 장의 것이다 — 그 뒤에 선 장을 거둘 때는 모두에게 간다."""
    _phone(conn, team.url, "p2")
    put(BUILD)
    team.answers["p2"] = (429, {})
    apppush.watch_clear()
    time.sleep(0.002)
    put(BUILD)
    apppush.watch_clear()
    assert sent_to(team, "p1") == 4 and _Screen(phone[1]).feed(*[g for g in team.got if g[1]["permit"] == "p1"]) == {}


def test_clear_left_for_an_unlinked_phone_ends(conn, team, phone):
    """못 받은 폰이 연결을 끊었으면 다른 폰에 되풀이하지 않고, 한 시간이 지나면 행도 지운다."""
    pid2, _key2 = _phone(conn, team.url, "p2")
    old = iso(NOW - dt.timedelta(hours=2))
    _stand(conn, WATCH, at=old, closing=1)
    tracker.setting_set(conn, apppush.WATCH_LEFT_KEY, f"{old} {pid2}")
    applink.off(conn, pid2)
    apppush.flush()
    assert _tags(conn) == {} and all(d["close"] == [] for d in docs(team, phone[1]))      # 결정 수만 실은 거두기는 간다


def test_clear_does_not_repeat_for_ever(conn, team, phone):
    """한 시간이 넘었거나 다시 해도 안 될 폰(거두어진 허가증)이면 그만 보낸다."""
    _phone(conn, team.url, "p2")
    put(BUILD)
    team.answers["p2"] = (401, {})
    apppush.watch_clear()
    assert _tags(conn) == {}
    _stand(conn, WATCH, at=iso(NOW - dt.timedelta(hours=2)), closing=1)
    team.answers["p2"] = (429, {})
    apppush.flush()
    assert _tags(conn) == {}


def test_sweep_leaves_a_standing_watch(conn, team, phone):
    """이슈 화면을 열거나 결정이 없어도 지켜보는 알림은 선다."""
    iid = issue(conn)
    livewatch.start(conn, iid, NOW)
    put(livewatch.dataclasses.replace(BUILD, issue_id=iid))
    conn.execute("INSERT INTO issue_seen(issue_id, user_id, seen_at) VALUES(?,1,?)", (iid, iso(NOW + dt.timedelta(minutes=5))))
    conn.commit()
    apppush.flush()
    assert _tags(conn) == {WATCH: 0}


def on(conn, team=None):
    """한 이슈를 지켜보고 첫 글을 보낸 상태 → (이슈, 지켜보기 번호, 회차)."""
    iid = issue(conn)
    wid = livewatch.start(conn, iid, NOW)["id"]
    w = worker(iid)
    if team:
        assert w.once(conn, NOW) == "sent"
    return iid, wid, w


@pytest.mark.parametrize("how", ["page", "phone", "undo"])
def test_every_way_of_stopping_takes_it_down(conn, team, phone, how):
    iid, wid, _w = on(conn, team)
    if how == "page":
        livewatch.stop(conn, iid=iid, why="page", now=NOW)
    elif how == "phone":
        livewatch.phone_act(conn, phone[0], {"act": "off", "id": wid})
    else:
        assert livewatch.undo(conn, iid, NOW) == {"id": 0, "on": 0}
    assert _tags(conn) == {WATCH: 1} and len(team.got) == 1          # 부른 쪽은 보내기를 안 기다린다
    livewatch._take_down(conn)
    assert _Screen(phone[1]).feed(*team.got) == {} and _tags(conn) == {}


def test_swap_covers_instead_of_clearing(conn, team, phone):
    iid, _wid, _w = on(conn, team)
    other = issue(conn, "다른 일")
    livewatch.start(conn, other, NOW)
    livewatch._take_down(conn)
    assert _tags(conn) == {WATCH: 0} and len(team.got) == 1
    livewatch.stop(conn, iid=other, why="page", now=NOW)
    livewatch.undo(conn, other, NOW)                                # 되살아났으면 거두지 않는다
    livewatch._take_down(conn)
    assert len(team.got) == 1


def test_stopping_an_ended_watch_leaves_the_end_note(conn, team, phone):
    iid, wid, w = on(conn, team)
    w.f = livewatch.dataclasses.replace(BUILD, mood="landed")
    assert w.once(conn, NOW + dt.timedelta(minutes=1)) == "end"
    assert livewatch.phone_act(conn, phone[0], {"act": "off", "id": wid}) == (200, {"ok": True})
    livewatch._take_down(conn)
    assert _tags(conn) == {WATCH: 0}


# ── 끝의 울림 ───────────────────────────────────────────────────────────

def end(conn, iid, w, now):
    w.f = livewatch.dataclasses.replace(BUILD, mood="landed")
    assert w.once(conn, now) == "end"
    return conn.execute("SELECT rang_at FROM live_watch WHERE issue_id=?", (iid,)).fetchone()[0]


def test_end_rings_and_is_remembered(conn, team, phone):
    iid, _wid, w = on(conn, team)
    assert end(conn, iid, w, NOW) == iso(NOW)
    assert [d["ring"] for d in docs(team, phone[1])] == [False, True]
    assert livewatch.rang(conn, iid, NOW + dt.timedelta(minutes=9))
    assert not livewatch.rang(conn, iid, NOW + dt.timedelta(minutes=10)) and not livewatch.rang(conn, iid + 1, NOW)


@pytest.mark.parametrize("case", ["quiet_hours", "setting", "unsent"])
def test_end_without_a_ring_is_not_remembered(conn, team, phone, case):
    iid, _wid, w = on(conn, team)
    if case == "quiet_hours":
        tracker.setting_set(conn, "notify.quiet_from", f"{NOW - dt.timedelta(minutes=5):%H:%M}")
        tracker.setting_set(conn, "notify.quiet_to", f"{NOW + dt.timedelta(minutes=5):%H:%M}")
    elif case == "setting":
        tracker.setting_set(conn, "watch.end_ring", "quiet")
    else:
        team.answers["p1"] = DOWN
    assert end(conn, iid, w, NOW) == "" and not livewatch.rang(conn, iid, NOW)
    if case != "unsent":
        assert docs(team, phone[1])[-1]["ring"] is False


@pytest.mark.parametrize("kind,minutes,mode", [("work_done", 3, "quiet"), ("report_done", 3, "quiet"), ("chain_done", 3, "quiet"),
                                               ("work_done", 11, "sound"), ("merge_fail", 3, "sound")])
def test_same_end_does_not_ring_twice(conn, monkeypatch, kind, minutes, mode):
    iid = issue(conn)
    livewatch.start(conn, iid, NOW)
    conn.execute("UPDATE live_watch SET state='done', rang_at=? WHERE issue_id=?", (iso(NOW), iid))
    conn.commit()
    tracker.setting_set(conn, "notify.deliver", f"{kind}=sound")
    got = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: got.append(note) or True)
    monkeypatch.setattr(notify, "deliver_of", lambda *a, **k: "sound")
    assert notify.emit_detail(kind, f"#{iid} 끝", issue_id=iid, now=iso(NOW + dt.timedelta(minutes=minutes))) == (True, "")
    assert [n["mode"] for n in got] == [mode]                       # 알림은 간다


@pytest.fixture
def told(conn, monkeypatch):
    """끝남 알림을 진짜 `emit_detail` 로 보낸다. 발송처는 대역이고 `told.ok` 가 거짓이면 못 보낸다."""
    def go(iid, *, kind="work_done", mode="sound", minutes=0):
        tracker.setting_set(conn, "notify.deliver", f"{kind}={mode}")
        go.modes.clear()
        monkeypatch.setattr(notify, "_dispatch", lambda note: go.modes.append(note["mode"]) or go.ok)
        return notify.emit_detail(kind, f"#{iid} 끝", issue_id=iid, now=iso(NOW - dt.timedelta(minutes=minutes)))
    go.ok, go.modes = True, []
    return go


@pytest.mark.parametrize("kw,rings", [
    ({}, False), ({"kind": "report_done"}, True), ({"kind": "chain_done", "mode": "banner"}, False), ({"minutes": 9}, False),
    ({"mode": "quiet"}, True),                              # 조용히 간 것은 아무도 못 들었다 — 공장값이 이것이다
    ({"mode": "inbox"}, True), ({"mode": "off"}, True), ({"minutes": 10}, True), ({"kind": "merge_fail"}, True)])
def test_end_is_silent_only_after_the_same_news_rang(conn, team, phone, told, kw, rings):
    """이슈를 닫으면 끝남 알림이 그 자리에서 먼저 가고 지켜보기의 끝은 다음 회차에 온다."""
    iid, _wid, w = on(conn, team)
    told(iid, **kw)
    assert end(conn, iid, w, NOW) == (iso(NOW) if rings else "")
    last = docs(team, phone[1])[-1]
    assert last["ring"] is rings and last["live"]["ends"] is True          # 소리만 빠지고 글은 간다


def test_end_rings_when_the_earlier_alert_did_not_arrive(conn, team, phone, told):
    iid, _wid, w = on(conn, team)
    told.ok = False
    assert told(iid)[0] is False
    assert end(conn, iid, w, NOW) == iso(NOW)


def test_end_rings_after_an_alert_of_another_issue(conn, team, phone, told):
    iid, _wid, w = on(conn, team)
    told(issue(conn, "다른 일"))
    assert end(conn, iid, w, NOW) == iso(NOW)


def test_end_is_silent_after_the_old_number_rang(conn, team, phone, told):
    """팀 이슈로 올라가 번호가 바뀌었어도 옛 번호로 울린 것은 같은 소식이다."""
    iid, _wid, w = on(conn, team)
    told(iid)
    new = issue(conn, "팀 이슈")
    seal(conn, iid, new)
    assert end(conn, new, w, NOW) == ""


@pytest.mark.parametrize("first", ["alert", "watch"])
def test_closing_rings_once_in_either_order(conn, team, phone, told, first):
    iid, _wid, w = on(conn, team)
    if first == "alert":
        told(iid)
        rang = end(conn, iid, w, NOW)
        assert told.modes == ["sound"] and rang == ""
    else:
        assert end(conn, iid, w, NOW) == iso(NOW)
        told(iid)
        assert told.modes == ["quiet"]


# ── 앱 끝점 ─────────────────────────────────────────────────────────────

def test_off_is_idempotent_and_never_stops_another(conn):
    iid, wid, _w = on(conn)
    assert livewatch.phone_act(conn, 1, {"act": "off", "id": wid + 9}) == (200, {"ok": True})
    assert livewatch.of_issue(conn, iid)                            # 남의 번호로는 안 꺼진다
    for _ in range(2):
        assert livewatch.phone_act(conn, 1, {"act": "off", "id": wid}) == (200, {"ok": True})
    row = conn.execute("SELECT state, why FROM live_watch").fetchone()
    assert tuple(row) == ("off", "phone")


def test_more_revives_only_a_timed_out_watch(conn):
    iid, wid, _w = on(conn)
    conn.execute("UPDATE live_watch SET state='over'")
    conn.commit()
    assert livewatch.phone_act(conn, 1, {"act": "more", "id": wid + 9}) == (409, {"error": "gone"})
    for _ in range(2):                                              # 답을 잃은 폰이 다시 눌러도 성공이다
        assert livewatch.phone_act(conn, 1, {"act": "more", "id": wid}) == (200, {"ok": True})
    livewatch.stop(conn, wid=wid, why="page", now=NOW)
    assert livewatch.phone_act(conn, 1, {"act": "more", "id": wid}) == (409, {"error": "gone"})


def test_drawn_is_kept_per_phone(conn):
    _iid, wid, _w = on(conn)
    act = lambda pid, **kw: livewatch.phone_act(conn, pid, {"act": "drawn", "id": wid, "bar": True, "blocked": False, **kw})  # noqa: E731
    assert act(1) == act(2, bar=False, blocked=True) == act(3, id=wid + 9) == (200, {"ok": True})
    act(1, bar=False)
    rows = [tuple(r) for r in conn.execute("SELECT phone_id, watch_id, bar, blocked FROM live_drawn ORDER BY phone_id")]
    assert rows == [(1, wid, 0, 0), (2, wid, 0, 1)]                 # 없는 번호는 안 적는다


@pytest.mark.parametrize("data", [
    {}, {"act": "off"}, {"act": "off", "id": "12"}, {"act": "off", "id": True}, {"act": "off", "id": 0}, {"act": "off", "id": 2 ** 70},
    {"act": "on", "id": 1}, {"act": ["off"], "id": 1}, {"act": "again", "id": "1"}, {"act": "drawn", "id": 1, "bar": 1, "blocked": False},
    {"act": "drawn", "id": 1, "bar": True}])
def test_bad_bodies(conn, data):
    assert livewatch.phone_act(conn, 1, data) == (400, {"error": "input"})


def test_again_answers_one_phone_silently(conn, team, phone):
    _pid2, key2 = _phone(conn, team.url, "p2")
    _iid, wid, w = on(conn, team)
    before = dict(livewatch.current(conn))
    assert livewatch.phone_act(conn, phone[0], {"act": "again", "id": wid}) == (200, {"ok": True, "on": True})
    assert len(docs(team, phone[1])) == 1                           # 답은 보내기를 안 기다린다
    assert w.once(conn, NOW + dt.timedelta(seconds=20)) == "same"
    mine = docs(team, phone[1])
    assert len(mine) == 2 and mine[1]["live"] == mine[0]["live"] and mine[1]["ring"] is False
    assert len(docs(team, key2, "p2")) == 1 and dict(livewatch.current(conn)) == before
    w.once(conn, NOW + dt.timedelta(seconds=40))
    assert len(docs(team, phone[1])) == 2                           # 한 번만
    livewatch.stop(conn, wid=wid, why="page", now=NOW)
    livewatch._take_down(conn)                                      # 늦게 선 그 장도 거둔다
    assert _Screen(phone[1]).feed(*[g for g in team.got if g[1]["permit"] == "p1"]) == {}


def test_again_repeated_within_ten_seconds_is_ignored(conn, team, phone):
    """폰이 되풀이해 청해도 답만 하고 보내지 않는다. 다른 폰의 청은 그대로 받는다."""
    pid2, key2 = _phone(conn, team.url, "p2")
    _iid, _wid, w = on(conn, team)
    ask = lambda pid=phone[0]: livewatch.phone_act(conn, pid, {"act": "again"})  # noqa: E731
    assert ask() == (200, {"ok": True, "on": True})
    w.once(conn, NOW + dt.timedelta(seconds=1))
    assert ask() == (200, {"ok": True, "on": True}) and ask(pid2)[0] == 200
    w.once(conn, NOW + dt.timedelta(seconds=2))
    assert len(docs(team, phone[1])) == 2 and len(docs(team, key2, "p2")) == 2
    livewatch._ASKED[phone[0]] -= livewatch.AGAIN_GAP_SEC           # 10초가 지났다
    ask()
    w.once(conn, NOW + dt.timedelta(seconds=12))
    assert len(docs(team, phone[1])) == 3


@pytest.mark.parametrize("back", [True, False])
def test_again_that_failed_is_tried_once_more(conn, team, phone, back):
    _iid, _wid, w = on(conn, team)
    team.answers["p1"] = (429, {})
    livewatch.phone_act(conn, phone[0], {"act": "again"})
    sec = lambda n: w.once(conn, NOW + dt.timedelta(seconds=n))  # noqa: E731
    sec(10)
    assert len(docs(team, phone[1])) == 2
    sec(30)
    assert len(docs(team, phone[1])) == 2                           # 1분은 쉰다
    if back:
        del team.answers["p1"]
    sec(10 + livewatch.RETRY_SEC)
    assert len(docs(team, phone[1])) == 3
    sec(20 + 2 * livewatch.RETRY_SEC)
    assert len(docs(team, phone[1])) == 3                           # 한 번만


def test_again_without_a_watch(conn, phone):
    assert livewatch.phone_act(conn, phone[0], {"act": "again"}) == (200, {"ok": True, "on": False})
    assert not livewatch._AGAIN


def test_door(conn):
    iid, wid, _w = on(conn)
    tok = applink.link(conn, applink.new_code(), "폰")["token"]
    call = lambda data, t=tok: appdoor.handle(conn, "/api/app/watch", {applink.TOKEN_HEADER: t}, json.dumps(data).encode())  # noqa: E731
    assert call({"act": "off", "id": wid}, "wdp_x")[0] == 401
    assert call({"act": "off", "id": "x"})[1]["error"] == "input"
    code, obj = call({"act": "more", "id": wid})
    assert code == 200                                              # 이미 켜져 있다
    assert call({"act": "off", "id": wid}) == (200, {"ok": True})
    code, obj = call({"act": "more", "id": wid})
    assert (code, obj["error"]) == (409, "gone") and obj["message"]


def test_door_is_not_a_human_press():
    assert console._human_press("/api/app/watch", {}) is False


# ── 옛 앱의 밀어 치우기 ─────────────────────────────────────────────────

def swipe(conn, tok, at, how="close"):
    items = [{"tag": WATCH, "how": how, "at": at.replace(microsecond=0).astimezone().isoformat()}]     # 옛 앱은 초까지만 적는다
    assert appdoor.handle(conn, "/api/app/seen", {applink.TOKEN_HEADER: tok}, json.dumps({"items": items}).encode()) == (200, {})
    return tuple(conn.execute("SELECT state, why FROM live_watch ORDER BY id DESC LIMIT 1").fetchone())


@pytest.fixture
def tok(conn):
    return applink.link(conn, applink.new_code(), "폰")["token"]


def drew(conn, tok, wid):
    """새 앱이 그렸다고 알렸다."""
    pid = applink.who(conn, tok)["id"]
    assert livewatch.phone_act(conn, pid, {"act": "drawn", "id": wid, "bar": True, "blocked": False})[0] == 200


@pytest.mark.parametrize("how,seconds,stops", [("close", 30, True), ("close", -30, False), ("click", 30, False)])
def test_swipe_stops(conn, team, phone, tok, how, seconds, stops):
    on(conn, team)
    assert swipe(conn, tok, dt.datetime.now() + dt.timedelta(seconds=seconds), how) == (("off", "swipe") if stops else ("on", ""))


def test_swipe_between_round_start_and_note_is_old(conn, team, phone, tok):
    """회차가 시작한 뒤, 글을 짓기 전에 치운 것은 앞 이슈의 글이다. 재료를 세느라 그 사이가 몇 초다."""
    iid = issue(conn)
    livewatch.start(conn, iid, NOW)
    w = worker(iid)
    real, began = w._send, dt.datetime.now().replace(microsecond=0)

    def slow(*a, **kw):
        time.sleep(1.2)
        return real(*a, **kw)
    w._send = slow
    assert w.once(conn, began) == "sent"
    assert swipe(conn, tok, began + dt.timedelta(seconds=1)) == ("on", "")
    assert swipe(conn, tok, dt.datetime.now() + dt.timedelta(seconds=2)) == ("off", "swipe")


def test_ended_card_swiped_on_a_new_app_leaves_the_newer_watch(conn, team, phone, tok):
    """새 앱은 도는 글을 치운 것을 `off` 로 알린다. `seen` 으로 오는 것은 끝난 글뿐이라 새 지켜보기를 끄지 않는다."""
    iid, wid, w = on(conn, team)
    drew(conn, tok, wid)
    w.f = livewatch.dataclasses.replace(BUILD, mood="landed", step=4)
    assert w.once(conn, NOW + dt.timedelta(seconds=5)) == "end"
    other = issue(conn, "다른 일")
    livewatch.start(conn, other, NOW)
    assert worker(other).once(conn, NOW + dt.timedelta(seconds=6)) == "sent"
    assert swipe(conn, tok, dt.datetime.now() + dt.timedelta(seconds=30)) == ("on", "")
    assert livewatch.of_issue(conn, other)


def test_old_app_swipe_stops_even_when_another_phone_is_new(conn, team, phone, tok):
    _iid, wid, _w = on(conn, team)
    drew(conn, applink.link(conn, applink.new_code(), "새 폰")["token"], wid)
    assert swipe(conn, tok, dt.datetime.now() + dt.timedelta(seconds=30)) == ("off", "swipe")


def test_swipe_before_the_first_note_is_old(conn, tok):
    """막 바꿔 켠 이슈의 글이 아직 안 나갔으면 치운 것은 앞 이슈의 글이다."""
    on(conn)
    _stand(conn, WATCH, at=iso(NOW - dt.timedelta(minutes=5)))
    assert swipe(conn, tok, NOW) == ("on", "")

"""권한 요청의 폰 알림(이슈 #20002·#20020) — 조용시간에 온 요청, 답 없는 요청 다시 알리기(`tick.check_perm_asks`), 밤사이 묶음.

지키는 것: 조용시간 요청은 `wait` 참·3일 마감·아침 승인 성공 · 옛 훅(`watch` 표지 없음)의 요청은 30분이고 조용시간이면 그 끝 + 30분 · 음소거여도 닫지 않는다 · 이슈에 안 붙은 질문 카드는 바로 닫는다 ·
다시 알림은 요청마다 한 번이고(거둬졌으면 거둘 때마다 한 번 더) 때는 둘(첫 알림이 폰에 없다, 닿은 지 30분) · 마감 알림과 나란히 안 낸다 · 조용시간·음소거·낮 묶음에는 원장 행도 안 남는다 · 발송
실패가 회차마다 행을 쌓지 않는다 · 맥박 끊김·닫힘은 안 알린다 · 제 알림이 나가는 요청은 밤사이 건수에서 빠진다 · 훅 timeout 이
상한보다 길다. 시각은 오늘 자정 기준 상대값이다(절대 날짜 금지).
"""
import datetime
import json
import os

import pytest

import config
import console  # noqa: F401 — 공유 토큰 원천을 묶는다
import notify
import permask
import retract
import sessionchat_data as sd
import tick
import tracker
from helpers import capture_notes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
NIGHT = DAY.replace(hour=3, minute=20, second=39)
MORNING = DAY.replace(hour=7, minute=30)
NOON = DAY.replace(hour=12)
FIELDS = {"session_id": sd.SID, "session_name": "probe", "tool_name": "Bash",
          "tool_input": {"command": "git status --short | head; git reset --hard main"}, "watch": 1}
OLD = {k: v for k, v in FIELDS.items() if k != "watch"}     # 돌고 있는 세션이 이미 실은 옛 훅의 본문


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _at(monkeypatch, when):
    monkeypatch.setattr(notify, "_now", lambda: when.isoformat())
    monkeypatch.setattr(permask, "_now", lambda: when)


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


def _make(conn, fields=FIELDS):
    code, obj = permask.api_create(conn, json.dumps(fields).encode())
    assert code == 200
    return obj


def _tick(conn, when, *, beat=True):
    """그 시각의 `check_perm_asks` 한 번 — `beat` 면 열린 요청마다 훅이 방금 물었다."""
    if beat:
        conn.execute("UPDATE perm_ask SET seen_at=? WHERE state='pending'", (permask._stamp(when),))
        conn.commit()
    return tick.check_perm_asks(conn, now=permask._stamp(when))


def _release(conn, when=MORNING):
    """조용시간이 막 끝난 회차의 밤사이 묶음 → 낸 것들."""
    tracker.setting_set(conn, "notify.quiet_last", "1")
    out = []
    tick.check_quiet_release(conn, now=permask._stamp(when), emit_fn=lambda **kw: out.append(kw))
    return out


def _ledger(conn, rid):
    return [tuple(r) for r in conn.execute("SELECT sent, gate FROM notification WHERE dedup=? ORDER BY id",
                                           (f"perm_ask_again:{rid}",))]


def _min(n):
    return datetime.timedelta(minutes=n)


# ── 조용시간에 온 요청 ─────────────────────────────────────────────────────

def test_quiet_request_stays_open_until_the_morning(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    obj = _make(conn)
    assert obj["notified"] is False and obj["wait"] is True
    assert obj["ttl_sec"] == permask.MAX_TTL_SEC
    assert obj["expires_at"] == permask._stamp(NIGHT + datetime.timedelta(seconds=permask.MAX_TTL_SEC))
    assert sent == []                                                          # 폰에는 안 갔다
    gate = conn.execute("SELECT gate FROM notification WHERE dedup=?", (f"perm_ask:{obj['id']}",)).fetchone()[0]
    assert gate == "quiet"
    _at(monkeypatch, DAY.replace(hour=9, minute=40))                           # 훅이 밤새 묻고 있었다
    assert permask.api_state(conn, obj["id"])[1]["state"] == "pending"
    assert permask.answer(conn, obj["key"], "allow") == (True, "")


def test_muted_request_stays_open(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    tracker.setting_set(conn, "notify.mute_kinds", "perm_ask")
    obj = _make(conn)
    assert obj["wait"] is True and permask.get(conn, obj["id"], now=NIGHT)["state"] == "pending"


def test_unattached_card_still_closes_when_the_phone_was_quiet(conn, sent, monkeypatch):
    """질문 카드는 마감 deny 로 턴을 끝내는 길이 따로 있다 — 이슈에 안 붙은 카드는 폰에 안 갔으면 바로 닫힌다."""
    _at(monkeypatch, NIGHT)
    card = dict(FIELDS, tool_name="AskUserQuestion", can_answer=True,
                tool_input={"questions": [{"question": "A?", "header": "h", "options": []}]})
    obj = _make(conn, card)
    assert obj["wait"] is False and permask.get(conn, obj["id"], now=NIGHT)["state"] == "expired"


# ── 옛 훅이 만든 요청 ─────────────────────────────────────────────────────

def test_old_hook_request_lives_thirty_minutes(conn, sent, monkeypatch):
    """옛 훅은 끝난 요청을 안 닫고 맥박을 잇는다 — 마감이 짧아야 끝난 요청이 화면에 오래 안 남는다."""
    _at(monkeypatch, NOON)
    obj = _make(conn, OLD)
    assert (obj["wait"], obj["notified"], obj["ttl_sec"]) == (True, True, permask.TTL_SEC)
    for m in range(1, 30):
        assert _tick(conn, NOON + _min(m)) == []
    _at(monkeypatch, NOON + _min(30))
    assert _tick(conn, NOON + _min(30)) == [] and len(sent) == 1               # 다시 알림이 마감 알림과 겹치지 않는다
    assert permask.api_state(conn, obj["id"])[1]["state"] == "expired"
    permask.expire(conn, obj["id"])
    assert [n["title"] for n in sent] == ["답 필요 · 권한 요청: probe", "답 필요 · 권한 요청 마감 지남: probe"]


def test_old_hook_quiet_request_lives_until_after_the_quiet_hours(conn, sent, monkeypatch):
    """이슈 #20002 — 조용시간에 막힌 요청은 조용시간 끝 + 30분까지 열려 있고, 끝나면 폰에 간다."""
    end = notify._hm(notify.load_pref(conn)["quiet_to"], 0)
    wake = DAY + _min(end)
    night = wake - _min(250)
    _at(monkeypatch, night)
    obj = _make(conn, OLD)
    assert (obj["wait"], obj["notified"], sent) == (True, False, [])
    assert obj["expires_at"] == permask._stamp(wake + _min(30)) and obj["ttl_sec"] == 280 * 60
    assert _tick(conn, wake - _min(5)) == []
    assert len(_tick(conn, wake)) == 1 and len(sent) == 1
    assert _tick(conn, wake + _min(5)) == []
    assert permask.answer(conn, obj["key"], "allow", now=wake + _min(5)) == (True, "")


def test_old_hook_quiet_deadline_is_capped(conn, sent, monkeypatch):
    tracker.setting_set(conn, "notify.quiet_from", "20:00")
    tracker.setting_set(conn, "notify.quiet_to", "19:00")
    _at(monkeypatch, DAY.replace(hour=1))
    assert _make(conn, OLD)["ttl_sec"] == permask.OLD_TTL_SEC
    assert permask.quiet_deadline(conn, DAY.replace(hour=19, minute=30)) is None


def test_old_hook_request_that_did_not_reach_the_phone_closes(conn, sent, monkeypatch):
    """조용시간 말고 다른 까닭(음소거·발송 실패)이면 옛 동작 그대로 바로 닫고 터미널 창으로 넘긴다."""
    _at(monkeypatch, NOON)
    monkeypatch.setattr(notify, "_dispatch", lambda n: False)
    failed = _make(conn, OLD)
    tracker.setting_set(conn, "notify.mute_kinds", "perm_ask")
    for obj in (failed, _make(conn, OLD)):
        assert obj["wait"] is False and permask.get(conn, obj["id"], now=NOON)["state"] == "expired"


def test_no_reminder_right_before_the_deadline(conn, sent, monkeypatch):
    """조용시간이 끝난 뒤 tick 이 늦게 돌았다 — 마감이 5분 안이면 마감 알림만 간다. 6분 남았으면 낸다."""
    _at(monkeypatch, NIGHT)
    obj = _make(conn, OLD)
    end = datetime.datetime.strptime(obj["expires_at"], permask.STAMP)
    assert _tick(conn, end - _min(5)) == [] and sent == []
    assert len(_tick(conn, end - _min(6))) == 1


# ── 다시 알림 ─────────────────────────────────────────────────────────────

def test_again_after_thirty_minutes_and_only_once(conn, sent, monkeypatch):
    _at(monkeypatch, NOON)
    obj = _make(conn)
    assert len(sent) == 1
    for m in (1, 5, 29):
        assert _tick(conn, NOON + _min(m)) == []
    assert len(_tick(conn, NOON + _min(30))) == 1
    n = sent[-1]
    url = config.console_url(config.OPS_SVC_BASE, f"/perm/{obj['key']}")
    assert (n["kind"], n["title"], n["url"], n["prio"]) == ("perm_ask", "답 필요 · 권한 요청 — 30분째 답 없음: probe", url, 4)
    assert n["body"] == FIELDS["tool_input"]["command"] + "\n→ 권한 요청"      # 꼴 손질(판 3) — 갈 곳 줄
    assert n["actions"] == [{"action": "view", "label": "열기", "url": url}]
    for m in (35, 60, 61, 300):
        assert _tick(conn, NOON + _min(m)) == []
    assert len(sent) == 2 and _ledger(conn, obj["id"]) == [(1, "")]


def test_request_that_never_reached_the_phone_goes_out_when_quiet_ends(conn, sent, monkeypatch):
    """밤새 시도하지 않는다 — 조용시간에는 원장 행도 안 남고, 끝난 첫 회차에 바로 간다."""
    _at(monkeypatch, NIGHT)
    obj = _make(conn)
    when = NIGHT
    while when < MORNING:
        assert _tick(conn, when) == []
        when += _min(5)
    assert sent == [] and _ledger(conn, obj["id"]) == []
    assert len(_tick(conn, MORNING)) == 1
    assert [n["title"] for n in sent] == ["답 필요 · 권한 요청 — 4시간 9분째 답 없음: probe"]
    for m in range(5, 30, 5):
        assert _tick(conn, MORNING + _min(m)) == []
    assert _ledger(conn, obj["id"]) == []                                      # 아침 것은 첫 알림이다 — 다시 알림은 아직이다
    assert len(_tick(conn, MORNING + _min(30))) == 1 and len(sent) == 2        # 닿은 지 30분에 한 번 더(합격선 3)
    for m in range(35, 300, 5):
        assert _tick(conn, MORNING + _min(m)) == []
    assert _ledger(conn, obj["id"]) == [(1, "")] and all("/perm/" in n["url"] for n in sent)


def test_failed_first_notification_is_resent_soon(conn, sent, monkeypatch):
    _at(monkeypatch, NOON)
    monkeypatch.setattr(notify, "_dispatch", lambda n: False)
    obj = _make(conn)
    assert obj["notified"] is False and obj["wait"] is True
    notes = capture_notes(monkeypatch)
    assert _tick(conn, NOON + datetime.timedelta(seconds=30)) == []           # 첫 알림이 아직 나가는 중일 수 있다
    assert len(_tick(conn, NOON + _min(5))) == 1 and len(notes) == 1


def test_failed_resends_do_not_pile_up_rows(conn, monkeypatch):
    """발송처가 죽었거나 없으면 30분에 한 번만 다시 한다 — 살아나면 간다."""
    _at(monkeypatch, NOON)
    monkeypatch.setattr(notify, "_dispatch", lambda n: False)
    obj = _make(conn)
    for m in range(5, 125, 5):
        _tick(conn, NOON + _min(m))
    def rows():
        return [tuple(r) for r in conn.execute("SELECT sent, gate FROM notification WHERE dedup=? ORDER BY id", (f"perm_ask:{obj['id']}",))]
    assert rows() == [(0, "")] * 5 and _ledger(conn, obj["id"]) == []          # 만들 때와 5·35·65·95분
    notes = capture_notes(monkeypatch)
    _tick(conn, NOON + _min(125))
    assert len(notes) == 1 and rows()[-1] == (1, "")


@pytest.mark.parametrize("key,value", [("notify.mute_kinds", "perm_ask"), ("notify.deliver", "perm_ask=off"),
                                       ("notify.deliver", "perm_ask=digest"), ("notify.min_prio", "5"),
                                       ("notify.lane.ask", "inbox")])
def test_blocked_kind_writes_no_rows(conn, sent, monkeypatch, key, value):
    """사람이 이 종류를 막아 두었으면 시도하지 않는다 — 회차마다 막힌 행이 쌓이지 않는다."""
    _at(monkeypatch, NOON)
    tracker.setting_set(conn, key, value)
    obj = _make(conn)
    for m in range(5, 125, 5):
        assert _tick(conn, NOON + _min(m)) == []
    assert sent == [] and _ledger(conn, obj["id"]) == []


def test_stale_and_closed_requests_are_skipped(conn, sent, monkeypatch):
    _at(monkeypatch, NOON)
    stale, answered, closed = _make(conn), _make(conn), _make(conn)
    permask.answer(conn, answered["key"], "allow")
    permask.close_terminal(conn, closed["id"], "denied")
    del sent[:]
    assert _tick(conn, NOON + _min(40), beat=False) == [] and sent == []       # 맥박이 끊겼다
    assert len(_tick(conn, NOON + _min(45))) == 1                               # 돌아왔다
    assert _ledger(conn, stale["id"]) == [(1, "")] and len(sent) == 1


def test_retracted_first_notification_is_sent_again_when_the_hook_returns(conn, sent, monkeypatch):
    """콘솔이 5분 넘게 쉬어 첫 알림이 거둬졌다 — 훅이 돌아오면 30분을 안 기다리고 한 번 더 낸다."""
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None: ["fake"])
    monkeypatch.setitem(notify._CLEARERS, "fake", lambda seq: True)
    tracker.setting_set(conn, retract.FROM_KEY, "0")
    _at(monkeypatch, NOON)
    obj = _make(conn)
    assert retract.sweep(conn, now=permask._stamp(NOON + _min(4)), agents_state={}) == []
    assert len(retract.sweep(conn, now=permask._stamp(NOON + _min(6)), agents_state={})) == 1
    assert len(_tick(conn, NOON + _min(10))) == 1 and len(sent) == 2
    permask.close_terminal(conn, obj["id"])                                     # 끝나면 다시 알림도 거둔다
    assert len(retract.sweep(conn, now=permask._stamp(NOON + _min(11)), agents_state={})) == 1


def test_retracted_reminder_is_sent_once_per_retraction(conn, sent, monkeypatch):
    """다시 알림까지 간 뒤 콘솔이 5분 넘게 쉬어 둘 다 거둬졌다 — 맥박이 돌아오면 한 번 내고, 또 거둬지기 전에는 더 안 낸다."""
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None: ["fake"])
    monkeypatch.setitem(notify._CLEARERS, "fake", lambda seq: True)
    tracker.setting_set(conn, retract.FROM_KEY, "0")
    _at(monkeypatch, NOON)
    obj = _make(conn)
    assert len(_tick(conn, NOON + _min(30))) == 1 and len(sent) == 2
    when = NOON + _min(31)
    for n, cleared in ((3, 2), (4, 1)):                                        # 쉼 두 번 — 거둔 만큼이 아니라 쉴 때마다 하나다
        when += _min(6)
        assert len(retract.sweep(conn, now=permask._stamp(when), agents_state={})) == cleared
        assert _tick(conn, when, beat=False) == []                              # 아직 맥박이 없다
        when += _min(5)
        assert len(_tick(conn, when)) == 1 and len(sent) == n
        for _ in range(20):
            when += _min(5)
            assert _tick(conn, when) == []
            assert retract.sweep(conn, now=permask._stamp(when), agents_state={}) == []
    assert len(_ledger(conn, obj["id"])) == 3 and len(sent) == 4


def test_again_without_a_ledger_row_opens_the_session(conn, sent, monkeypatch):
    """첫 알림의 원장 행이 없으면 키를 모른다 — 승인 화면 대신 그 세션을 보는 자리를 연다."""
    _at(monkeypatch, NOON)
    _make(conn)
    conn.execute("DELETE FROM notification")
    conn.commit()
    _tick(conn, NOON + _min(5))
    assert sent[-1]["url"] == config.console_url(config.OPS_SVC_BASE, f"/sessions?s={sd.SID[:8]}")


# ── 밤사이 묶음 ───────────────────────────────────────────────────────────

def test_open_requests_are_left_out_of_the_morning_digest(conn, sent, monkeypatch):
    """같은 회차에 제 알림이 나가는 요청은 건수에 안 든다 — 그것뿐이면 묶음도 없다."""
    _at(monkeypatch, NIGHT)
    _make(conn)
    assert len(_tick(conn, MORNING)) == 1 and len(sent) == 1
    assert _release(conn) == []
    conn.execute("INSERT INTO notification(at,kind,title,gate) VALUES(?,'batch','밤 일','quiet')",
                 (permask._stamp(NIGHT),))
    conn.commit()
    assert [(e["title"], e["body"]) for e in _release(conn)] == [("밤사이 1건", "조용시간에 막힌 알림이 있다")]


def test_closed_or_muted_requests_count_in_the_morning_digest(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    done, _open = _make(conn), _make(conn)
    permask.answer(conn, done["key"], "deny", now=NIGHT)
    conn.execute("UPDATE perm_ask SET seen_at=? WHERE state='pending'", (permask._stamp(MORNING),))
    conn.commit()
    assert [e["title"] for e in _release(conn)] == ["밤사이 1건"]              # 밤에 답한 것만
    tracker.setting_set(conn, "notify.mute_kinds", "perm_ask")                  # 제 알림이 못 나간다
    assert [e["title"] for e in _release(conn)] == ["밤사이 2건"]


def test_hook_waits_longer_than_the_server_cap():
    """훅 timeout(`hooks.json`) > 훅 상한(`PERM_ASK_MAX_SEC` 기본) > 서버 상한(`MAX_TTL_SEC`) — 거꾸로면 훅이 마감 전에
    끊겨 터미널 창으로 떨어진다. Claude Code 는 훅 timeout 을 2^31ms 로만 묶는다."""
    with open(os.path.join(ROOT, "claude-plugin", "hooks", "hooks.json"), encoding="utf-8") as f:
        hooks = json.load(f)["hooks"]["PermissionRequest"][0]["hooks"][0]
    with open(os.path.join(ROOT, "claude-plugin", "hooks", "perm-ask.py"), encoding="utf-8") as f:
        src = f.read()
    cap = float(src.split('_env_sec("PERM_ASK_MAX_SEC", ')[1].split(")")[0])
    assert 2 ** 31 / 1000 > hooks["timeout"] > cap > permask.MAX_TTL_SEC

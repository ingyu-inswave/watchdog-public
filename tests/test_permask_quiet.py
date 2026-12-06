"""조용시간 권한 창(이슈 #20002) — 조용시간에 생긴 권한 요청은 닫지 않고 조용시간 끝 + 30분까지 열어 두고, 조용시간이
끝날 때 밤사이 묶음이 열린 요청을 이슈 번호와 명령 한 줄로 싣는다.

지키는 것: 조용시간 요청은 `wait` 참·늘린 마감·아침 승인 성공 · 마감 뒤 답은 실패하고 만료 알림 제목이 늘린 마감을 말한다 ·
조용시간 밖·음소거는 지금 그대로 · 질문 카드는 늘리지 않는다 · 자정 넘김과 상한 · 묶음 본문 줄 · 훅 timeout 이 상한보다 길다.
시각은 오늘 자정 기준 상대값이다(절대 날짜 금지).
"""
import datetime
import json
import os

import pytest

import console  # noqa: F401 — 공유 토큰 원천을 묶는다
import notify
import permask
import sessionchat_data as sd
import tick
import tracker
from helpers import capture_notes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
NIGHT = DAY.replace(hour=3, minute=20, second=39)
FIELDS = {"session_id": sd.SID, "session_name": "probe", "tool_name": "Bash",
          "tool_input": {"command": "git status --short | head; git reset --hard main"}}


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


def test_quiet_request_stays_open_until_after_quiet(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    assert code == 200 and obj["notified"] is False and obj["wait"] is True
    assert obj["expires_at"] == permask._stamp(DAY.replace(hour=8))           # 07:30 + 30분
    assert obj["ttl_sec"] == int((DAY.replace(hour=8) - NIGHT).total_seconds())
    assert sent == []                                                          # 폰에는 안 갔다
    gate = conn.execute("SELECT gate FROM notification WHERE dedup=?", (f"perm_ask:{obj['id']}",)).fetchone()[0]
    assert gate == "quiet"
    morning = DAY.replace(hour=7, minute=40)
    assert permask.get(conn, obj["id"], now=morning)["state"] == "pending"
    assert permask.answer(conn, obj["key"], "allow", now=morning) == (True, "")
    assert permask.get(conn, obj["id"], now=morning)["state"] == "allow"


def test_quiet_request_expires_after_the_extended_deadline(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    _code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    late = DAY.replace(hour=8, minute=0, second=1)
    assert permask.answer(conn, obj["key"], "allow", now=late) == (False, "expired")
    _at(monkeypatch, DAY.replace(hour=9))                                       # 조용시간 밖 — 만료 알림은 폰에 간다
    assert permask.expire(conn, obj["id"], now=late)[0] == "expired"
    assert sent[-1]["title"] == "권한 창 마감(08:00) 지나 터미널로 넘김: probe"


def test_daytime_request_keeps_thirty_minutes(conn, sent, monkeypatch):
    noon = DAY.replace(hour=12)
    _at(monkeypatch, noon)
    _code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    assert obj["notified"] is True and obj["ttl_sec"] == permask.TTL_SEC
    assert obj["expires_at"] == permask._stamp(noon + datetime.timedelta(seconds=permask.TTL_SEC))
    permask.expire(conn, obj["id"], now=noon + datetime.timedelta(minutes=31))
    assert sent[-1]["title"] == "권한 창 30분 지나 터미널로 넘김: probe"


def test_muted_request_still_closes_at_night(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    tracker.setting_set(conn, "notify.mute_kinds", "perm_ask")
    _code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    assert obj["wait"] is False and permask.get(conn, obj["id"], now=NIGHT)["state"] == "expired"


def test_quiet_card_is_not_extended(conn, sent, monkeypatch):
    """질문 카드는 마감 deny 로 턴을 끝내는 길이 따로 있어 늘리지 않는다 — 이슈에 안 붙은 카드는 지금처럼 바로 닫힌다."""
    _at(monkeypatch, NIGHT)
    card = dict(FIELDS, tool_name="AskUserQuestion", can_answer=True,
                tool_input={"questions": [{"question": "A?", "header": "h", "options": []}]})
    _code, obj = permask.api_create(conn, json.dumps(card).encode())
    assert obj["wait"] is False and permask.get(conn, obj["id"], now=NIGHT)["state"] == "expired"


def test_quiet_deadline_crosses_midnight_and_is_capped(conn):
    eve = DAY.replace(hour=23, minute=10)
    assert permask.quiet_deadline(conn, eve) == DAY.replace(hour=8) + datetime.timedelta(days=1)
    assert permask.quiet_deadline(conn, DAY.replace(hour=12)) is None
    tracker.setting_set(conn, "notify.quiet_from", "08:00")
    tracker.setting_set(conn, "notify.quiet_to", "07:59")                     # 거의 하루 내내 조용 — 상한에 걸린다
    at = DAY.replace(hour=9)
    assert permask.quiet_deadline(conn, at) == at + datetime.timedelta(seconds=permask.MAX_TTL_SEC)
    tracker.setting_set(conn, "notify.quiet_to", "08:00")                     # 같은 값 = 조용시간 없음
    assert permask.quiet_deadline(conn, at) is None


def test_morning_digest_lists_open_requests(conn, sent, monkeypatch):
    iid = sd.issue_with_session(conn)
    _at(monkeypatch, NIGHT)
    permask.api_create(conn, json.dumps(FIELDS).encode())
    other = dict(FIELDS, session_id="ffffffff-0000-0000-0000-000000000000", session_name="밤세션",
                 tool_name="Write", tool_input={"file_path": "/x", "content": "y"})
    permask.api_create(conn, json.dumps(other).encode())
    tracker.setting_set(conn, "notify.quiet_last", "1")
    emitted = []
    tick.check_quiet_release(conn, now=permask._stamp(DAY.replace(hour=7, minute=30)),
                             emit_fn=lambda **kw: emitted.append(kw))
    assert len(emitted) == 1
    assert emitted[0]["body"].split("\n") == [
        "조용시간에 막힌 알림이 있다",
        f"권한 창 #{iid}: git status --short | head; git reset --hard main",
        "권한 창 밤세션: Write"]


def test_morning_digest_skips_answered_requests(conn, sent, monkeypatch):
    _at(monkeypatch, NIGHT)
    _code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    permask.answer(conn, obj["key"], "deny", now=NIGHT)
    tracker.setting_set(conn, "notify.quiet_last", "1")
    emitted = []
    tick.check_quiet_release(conn, now=permask._stamp(DAY.replace(hour=7, minute=30)),
                             emit_fn=lambda **kw: emitted.append(kw))
    assert emitted[0]["body"] == "조용시간에 막힌 알림이 있다"


def test_hook_waits_longer_than_the_server_cap():
    """훅 timeout(`hooks.json`) > 훅 상한(`PERM_ASK_MAX_SEC` 기본) > 서버 상한(`MAX_TTL_SEC`) — 거꾸로면 훅이 늘린 마감 전에
    끊겨 터미널 창으로 떨어진다."""
    with open(os.path.join(ROOT, "claude-plugin", "hooks", "hooks.json"), encoding="utf-8") as f:
        hooks = json.load(f)["hooks"]["PermissionRequest"][0]["hooks"][0]
    with open(os.path.join(ROOT, "claude-plugin", "hooks", "perm-ask.py"), encoding="utf-8") as f:
        src = f.read()
    cap = float(src.split('_env_sec("PERM_ASK_MAX_SEC", ')[1].split(")")[0])
    assert hooks["timeout"] > cap > permask.MAX_TTL_SEC

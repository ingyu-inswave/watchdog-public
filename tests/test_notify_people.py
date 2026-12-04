"""팀 콘솔 P3 Task 9 — 알림의 사람: 받는 사람 고르기·사람별 발송·사람마다 읽음·사람마다 조용한 시간(이슈 #1157).

룰링 R22: 팀 모드 알림 목록은 **공유**다 — 알림 한 건이 원장 한 행이고, 받는 사람은 발송만 가른다. 사람별 결과는
그 한 행의 `sent`·`gate`·`send_error` 에 접히고, 읽음만 `notification_read` 로 사람마다 갈린다.

Discord 는 가짜 `urlopen` 으로만 부른다(진짜 소켓 0). 모드와 DB 는 시험마다 임시로 돌린다.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import batch
import config
import notifications
import notify
import people
import sinks
import tick
import tracker
from helpers import _REAL_SINK_HEALTH

HOOK_A = "https://discord.com/api/webhooks/111/aaaaSECRETaaaa"
HOOK_B = "https://discord.com/api/webhooks/222/bbbbSECRETbbbb"
NOON = "2026-10-19T12:00:00"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def sent(monkeypatch):
    """진짜 `sinks.discord_send` 가 가짜 `urlopen` 으로 돈다 — [(웹훅 주소, 본문 content)] 를 모은다."""
    calls = []
    real = sinks.discord_send

    class _Resp:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=5):
        calls.append((req.full_url, json.loads(req.data.decode())["content"]))
        return _Resp()

    monkeypatch.setattr(sinks, "discord_send", lambda note, **kw: real(note, urlopen=fake_urlopen, **kw))
    return calls


@pytest.fixture
def banner(monkeypatch):
    """루트 conftest 가 「정상」으로 덮은 경고 띠 판정을 진짜로 되돌린다."""
    monkeypatch.setattr(notify, "sink_health", _REAL_SINK_HEALTH)


def _person(conn, login, role="member", hook=""):
    uid = people.add(conn, login, role=role)
    if hook:
        people.pref_set(conn, "notify.discord_webhook", uid, hook)
    return uid


def _issue(conn, owner_user=None):
    iid = tracker.create(conn, "알림 시험", size="M")
    if owner_user is not None:
        conn.execute("UPDATE issue SET owner_user=? WHERE id=?", (owner_user, iid))
        conn.commit()
    return iid


def _session(conn, iid, uid):
    conn.execute("INSERT INTO issue_session(issue_id,tmux,created,user_id) VALUES(?,?,?,?)",
                 (iid, "t", tracker._now(), uid))
    conn.commit()


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM notification ORDER BY id")]


def _emit(conn, **kw):
    kw.setdefault("now", NOON)
    return notify.emit_detail("batch", "시험", body="본문", prio=3, conn=conn, **kw)


# ── 받는 사람 ───────────────────────────────────────────────────────────────

def test_routed_goes_only_to_the_session_launcher_and_their_webhook(conn, sent):
    admin = _person(conn, "ada", "admin", HOOK_A)
    launcher = _person(conn, "mia", "member", HOOK_B)
    iid = _issue(conn)
    _session(conn, iid, launcher)
    ok, gate = _emit(conn, issue_id=iid)
    assert (ok, gate) == (True, "")
    rows = _rows(conn)
    assert [(r["user_id"], r["sent"]) for r in rows] == [(launcher, 1)]
    assert [u for u, _c in sent] == [HOOK_B]                 # 관리자 웹훅으로는 안 간다
    assert admin not in {r["user_id"] for r in rows}


def test_routed_uses_the_last_session_and_ignores_older_ones(conn, sent):
    a, b = _person(conn, "ann", hook=HOOK_A), _person(conn, "bob", hook=HOOK_B)
    iid = _issue(conn)
    _session(conn, iid, a)
    _session(conn, iid, b)
    _emit(conn, issue_id=iid)
    assert [r["user_id"] for r in _rows(conn)] == [b]


def test_routed_falls_back_to_owner_then_to_admins(conn, sent):
    admin = _person(conn, "ada", "admin", HOOK_A)
    owner = _person(conn, "own", hook=HOOK_B)
    iid = _issue(conn, owner_user=owner)
    _emit(conn, issue_id=iid)                                # 세션 없음 → 담당 사람
    assert [r["user_id"] for r in _rows(conn)] == [owner]
    iid2 = _issue(conn)
    _emit(conn, issue_id=iid2, dedup="x")                    # 둘 다 없음 → 관리자 전원
    assert [r["user_id"] for r in _rows(conn)][1:] == [admin]


def test_last_session_without_a_person_falls_through_to_owner(conn, sent):
    """마지막 세션에 사람이 없으면(옛 행·손으로 붙인 세션) 앞선 세션의 사람을 끌어오지 않고 다음 규칙으로 간다."""
    a, owner = _person(conn, "ann", hook=HOOK_A), _person(conn, "own", hook=HOOK_B)
    iid = _issue(conn, owner_user=owner)
    _session(conn, iid, a)
    _session(conn, iid, None)
    _emit(conn, issue_id=iid)
    assert [r["user_id"] for r in _rows(conn)] == [owner]


def test_disabled_launcher_is_skipped(conn, sent):
    gone, owner = _person(conn, "gone", hook=HOOK_A), _person(conn, "own", hook=HOOK_B)
    people.set_disabled(conn, gone, True)
    iid = _issue(conn, owner_user=owner)
    _session(conn, iid, gone)
    _emit(conn, issue_id=iid)
    assert [r["user_id"] for r in _rows(conn)] == [owner]


def test_notice_without_issue_goes_to_every_admin_in_one_row(conn, sent):
    _person(conn, "ada", "admin", HOOK_A)
    _person(conn, "adb", "admin", HOOK_B)
    _person(conn, "mia", "member", "https://discord.com/api/webhooks/333/cccc")
    ok, _ = _emit(conn)
    assert ok is True
    (row,) = _rows(conn)                                     # 알림 한 건 = 한 행
    assert row["user_id"] is None and row["sent"] == 1 and row["send_error"] == ""   # 받는 사람이 여럿이면 NULL
    assert sorted(u for u, _c in sent) == sorted([HOOK_A, HOOK_B])


def test_route_all_reaches_every_enabled_person_but_not_claude_or_disabled(conn, sent):
    admin, m1, m2 = _person(conn, "ada", "admin"), _person(conn, "mia"), _person(conn, "bob")
    people.set_disabled(conn, m2, True)
    tracker.setting_set(conn, "notify.route", "all")
    iid = _issue(conn)
    _emit(conn, issue_id=iid)
    got = set(notify.recipients(conn, iid))
    assert got == {admin, m1}
    (row,) = _rows(conn)
    assert row["user_id"] is None and "발송처 없음: ada, mia" == row["send_error"]
    assert people.claude_user(conn)["id"] not in got
    assert people.personal_user(conn)["id"] not in got       # 팀 모드에서 개인 사람은 꺼져 있다


def test_unknown_route_value_means_routed(conn, sent):
    admin = _person(conn, "ada", "admin")
    _person(conn, "mia")
    tracker.setting_set(conn, "notify.route", "everyone")
    _emit(conn)
    assert [r["user_id"] for r in _rows(conn)] == [admin]


# ── 사람별 발송 ─────────────────────────────────────────────────────────────

def test_person_without_webhook_leaves_a_ledger_reason_and_nothing_is_sent(conn, sent):
    admin = _person(conn, "ada", "admin")                    # 웹훅 없음
    ok, gate = _emit(conn)
    assert (ok, gate) == (True, "")                          # 알림함에 기록됐다 = 알렸다(아무도 push 는 못 받았다)
    (row,) = _rows(conn)
    assert row["user_id"] == admin and row["sent"] == 0 and row["gate"] == ""
    assert row["send_error"] == f"{notify.NO_WEBHOOK}: ada"
    assert sent == []


def test_one_delivery_is_enough_for_ok(conn, sent):
    _person(conn, "ada", "admin", HOOK_A)
    _person(conn, "adb", "admin")                            # 웹훅 없음
    ok, _ = _emit(conn)
    assert ok is True
    (row,) = _rows(conn)
    assert row["sent"] == 1 and row["send_error"] == f"{notify.NO_WEBHOOK}: adb"   # 한 사람이라도 받았으면 sent, 못 받은 사람은 적힌다


def test_failed_delivery_records_a_reason_without_the_webhook_address(conn, monkeypatch, banner):
    _person(conn, "ada", "admin", HOOK_A)

    def boom(req, timeout=5):
        raise OSError(f"연결 실패 {req.full_url}")
    real = sinks.discord_send
    monkeypatch.setattr(sinks, "discord_send", lambda note, **kw: real(note, urlopen=boom, **kw))
    ok, _ = _emit(conn)
    assert ok is False
    (row,) = _rows(conn)
    assert row["sent"] == 0 and row["send_error"] == f"{notify.SEND_FAILED}: ada"
    assert "SECRET" not in row["send_error"] and "webhooks" not in row["send_error"]
    assert notify.sink_health(conn, now=NOON)["why"] == "send_failed"      # 실제로 못 보낸 것은 띠가 선다


def test_failed_and_missing_and_gated_are_all_listed_in_one_line(conn, monkeypatch):
    ok_p = _person(conn, "ok", "admin", HOOK_A)
    _person(conn, "bad", "admin", HOOK_B)
    _person(conn, "nohook", "admin")
    quiet = _person(conn, "sleepy", "admin", "https://discord.com/api/webhooks/9/zzzz")
    people.pref_set(conn, "notify.quiet_from", quiet, "11:00")
    people.pref_set(conn, "notify.quiet_to", quiet, "13:00")

    class _Resp:
        status = 204
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=5):
        if "222" in req.full_url:
            raise OSError("boom")
        return _Resp()
    real = sinks.discord_send
    monkeypatch.setattr(sinks, "discord_send", lambda note, **kw: real(note, urlopen=urlopen, **kw))
    ok, gate = _emit(conn)
    assert (ok, gate) == (True, "")
    (row,) = _rows(conn)
    assert row["sent"] == 1 and row["gate"] == ""
    assert row["send_error"] == "발송 실패: bad; 발송처 없음: nohook; 조용시간: sleepy"
    assert ok_p                                                          # (받은 사람은 적히지 않는다)


def test_no_team_channel_and_no_ntfy_in_team_mode(conn, sent, monkeypatch):
    """팀 모드는 켠 발송처 목록(`WATCHDOG_NOTIFY_SINKS`)도 팀 채널 파일도 안 본다 — 사람 웹훅뿐이다."""
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "discord,ntfy")
    monkeypatch.setattr(sinks, "read_webhook", lambda path=None: "https://discord.com/api/webhooks/9/team")
    monkeypatch.setattr(notify, "_dispatch", lambda note: pytest.fail("팀 모드가 개인 발송 길을 탔다"))
    _person(conn, "ada", "admin", HOOK_A)
    _emit(conn)
    assert [u for u, _c in sent] == [HOOK_A]


def test_sink_health_banner_ignores_missing_webhooks_in_team_mode(conn, banner):
    _person(conn, "ada", "admin")
    _emit(conn)
    assert notify.sink_health(conn, now=NOON) is None
    # 조용한 시간에 막힌 것도 고장이 아니다
    a = _person(conn, "bob", "admin", HOOK_B)
    people.pref_set(conn, "notify.quiet_from", a, "11:00")
    people.pref_set(conn, "notify.quiet_to", a, "13:00")
    _emit(conn, dedup="q1", to=[a])
    assert notify.sink_health(conn, now=NOON) is None


# ── 사람마다 거르기 ─────────────────────────────────────────────────────────

def test_gates_are_judged_per_recipient_and_folded_into_one_row(conn, sent):
    a = _person(conn, "ann", "admin", HOOK_A)
    b = _person(conn, "bob", "admin", HOOK_B)
    people.pref_set(conn, "notify.quiet_from", a, "11:00")    # NOON 은 A 의 조용한 시간 안
    people.pref_set(conn, "notify.quiet_to", a, "13:00")
    ok, _ = _emit(conn)
    assert ok is True
    (row,) = _rows(conn)
    assert row["gate"] == "" and row["sent"] == 1 and row["send_error"] == "조용시간: ann"
    assert row["user_id"] is None
    assert [u for u, _c in sent] == [HOOK_B]                  # A 의 웹훅으로는 안 간다


def test_every_recipient_gated_returns_the_gate(conn, sent):
    a = _person(conn, "ann", "admin", HOOK_A)
    people.pref_set(conn, "notify.mute_kinds", a, "batch")
    assert _emit(conn) == (False, "mute")
    assert sent == []


def test_dedup_is_per_event_not_per_person(conn, sent):
    a, b = _person(conn, "ann", "admin", HOOK_A), _person(conn, "bob", "admin", HOOK_B)
    _emit(conn, dedup="k1", to=[a])
    assert _emit(conn, dedup="k1", to=[a, b]) == (False, "dedup")      # 같은 사건은 B 에게도 다시 안 간다
    rows = _rows(conn)
    assert [(r["gate"], r["sent"]) for r in rows] == [("", 1)]        # 두 번째는 행도 안 만든다
    assert [u for u, _c in sent] == [HOOK_A]


def test_to_overrides_the_route(conn, sent):
    _person(conn, "ada", "admin", HOOK_A)
    mia = _person(conn, "mia", hook=HOOK_B)
    _emit(conn, to=[mia])
    assert [r["user_id"] for r in _rows(conn)] == [mia]


def test_no_recipient_is_recorded_not_dropped(conn, sent):
    people.set_disabled(conn, people.personal_user(conn)["id"], True)
    ok, _ = _emit(conn)                                       # 관리자 0명
    assert ok is True                                         # 기록은 됐다
    (row,) = _rows(conn)
    assert row["user_id"] is None and row["send_error"] == notify.NO_RECIPIENT


# ── 팀 모드 dedup 은 기록 기준(리뷰 I1) ──────────────────────────────────────

def test_same_dedup_key_three_times_without_a_webhook_is_one_row(conn, sent):
    """웹훅 없음은 지원되는 상태다 — 같은 사건을 틱마다 다시 쌓으면 모두가 보는 목록이 넘친다."""
    _person(conn, "ada", "admin")
    results = [_emit(conn, dedup="blocked:bg1", now=f"2026-10-19T12:0{i}:00") for i in range(3)]
    assert results == [(True, ""), (False, "dedup"), (False, "dedup")]
    (row,) = _rows(conn)
    assert row["send_error"] == f"{notify.NO_WEBHOOK}: ada" and row["gate"] == ""


def test_no_recipient_event_is_also_recorded_once(conn, sent):
    people.set_disabled(conn, people.personal_user(conn)["id"], True)
    for i in range(3):
        _emit(conn, dedup="k", now=f"2026-10-19T12:0{i}:00")
    assert len(_rows(conn)) == 1


def test_a_real_send_failure_stays_retryable(conn, monkeypatch):
    """웹훅이 있는데 아무도 못 받은 행은 기록돼 있어도 이미 알린 것이 아니다 — 같은 키로 다시 시도한다."""
    _person(conn, "ada", "admin", HOOK_A)
    real = sinks.discord_send
    state = {"up": False}

    class _Resp:
        status = 204
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=5):
        if not state["up"]:
            raise OSError("down")
        return _Resp()
    monkeypatch.setattr(sinks, "discord_send", lambda note, **kw: real(note, urlopen=urlopen, **kw))
    assert _emit(conn, dedup="k", now="2026-10-19T12:00:00") == (False, "")
    state["up"] = True
    assert _emit(conn, dedup="k", now="2026-10-19T12:05:00") == (True, "")      # 되살아나면 간다
    assert [r["sent"] for r in _rows(conn)] == [0, 1]
    assert _emit(conn, dedup="k", now="2026-10-19T12:10:00") == (False, "dedup")


def test_repeated_event_does_not_inflate_the_quiet_digest_count(conn):
    a = _person(conn, "ann", "admin")                         # 조용한 시간 안 · 웹훅 없음
    _person(conn, "bob", "admin")                             # 깨어 있음 · 웹훅 없음
    people.pref_set(conn, "notify.quiet_from", a, "11:00")
    people.pref_set(conn, "notify.quiet_to", a, "13:00")
    for i in range(5):
        _emit(conn, dedup="k", now=f"2026-10-19T12:0{i}:00")
    assert len(_rows(conn)) == 1
    assert notify.held_for(conn, a, "조용시간", "2026-10-19T00:00:00") == 1


def test_wake_three_runs_leave_one_decision_row_without_webhooks(conn):
    _person(conn, "ada", "admin")
    iid = tracker.create(conn, "결정", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    for hhmm in ("12:00", "12:05", "12:10"):
        batch.wake_quiet_decisions(now=_today_at(hhmm))
    rows = [r for r in _rows(conn) if r["kind"] == "decision"]
    assert len(rows) == 1
    assert tracker.get_decision(conn, did)["notified_at"]      # 알림함에 기록된 것도 「알렸다」다


def test_personal_mode_dedup_is_unchanged(monkeypatch):
    """개인 모드는 그대로 — 막힌(게이트) 두 번째 시도도 dedup 행으로 남는다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    c = tracker.connect()
    try:
        assert notify.emit_detail("batch", "x", conn=c, now=NOON, dedup="k") == (True, "")
        assert notify.emit_detail("batch", "x", conn=c, now=NOON, dedup="k") == (False, "dedup")
        assert [r["gate"] for r in _rows(c)] == ["", "dedup"]
    finally:
        c.close()


def test_user_id_is_the_recipient_only_when_exactly_one(conn, sent):
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    _emit(conn, to=[a])
    _emit(conn, to=[a, b])
    _emit(conn, to=[])
    assert [r["user_id"] for r in _rows(conn)] == [a, None, None]


def test_screen_shows_who_missed_it_in_team_mode_only(conn, monkeypatch):
    a = _person(conn, "ann", "admin")
    notify.emit_detail("watch_fail", "고장", conn=conn, now=NOON, to=[a])         # 웹훅 없음 → "발송처 없음: ann"
    monkeypatch.setattr(auth, "acting_user", lambda: a)
    assert "발송처 없음: ann" in notifications.render_page("T")
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert "발송처 없음: ann" not in notifications.render_page("T")             # 개인 모드 화면은 종전 그대로


# ── 개인 모드는 그대로 ──────────────────────────────────────────────────────

def test_personal_mode_emit_is_unchanged(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    seen = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: (seen.append(note), True)[1])
    monkeypatch.setattr(notify, "_dispatch_person", lambda *a: pytest.fail("개인 모드가 사람별 발송을 탔다"))
    c = tracker.connect()
    try:
        ok, gate = notify.emit_detail("batch", "시험", conn=c, now=NOON, to=[1, 2])   # to 는 무시된다
        (row,) = _rows(c)
    finally:
        c.close()
    assert (ok, gate) == (True, "") and len(seen) == 1
    assert row["user_id"] is None and row["sent"] == 1


# ── 사람마다 읽음 ───────────────────────────────────────────────────────────

def test_reading_is_per_person(conn):
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    tracker.setting_set(conn, "notify.route", "all")
    notify.emit_detail("watch_fail", "고장", conn=conn, now=NOON)     # 요구 — 사람마다 한 행
    assert notify.unread_count(conn, user=a) == 1 and notify.unread_count(conn, user=b) == 1
    (row_a,) = notify.recent(conn, user=a)
    assert notify.mark_read(conn, row_a["id"], a) is True
    assert notify.mark_read(conn, row_a["id"], a) is False            # 두 번째는 변화 없음
    assert notify.unread_count(conn, user=a) == 0
    assert notify.unread_count(conn, user=b) == 1                    # B 의 셈은 그대로
    assert [r["is_read"] for r in notify.recent(conn, user=a)] == [1]
    assert [r["is_read"] for r in notify.recent(conn, user=b)] == [0]


def test_the_list_is_shared_and_only_read_state_differs(conn):
    """R22 — 받는 사람이 누구든 목록·종류별 건수는 모두에게 같다. 읽음만 사람마다 갈린다."""
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    notify.emit_detail("watch_fail", "둘 다", conn=conn, now=NOON, to=[a, b])
    notify.emit_detail("watch_fail", "A 몫", conn=conn, now=NOON, to=[a])
    assert sorted(r["title"] for r in notify.recent(conn, user=b)) == ["A 몫", "둘 다"]
    assert sorted(r["title"] for r in notify.recent(conn, user=a)) == ["A 몫", "둘 다"]
    assert dict(conn.execute("SELECT kind, COUNT(*) FROM notification GROUP BY kind").fetchall()) == {"watch_fail": 2}
    assert notify.unread_count(conn, user=a) == 2 and notify.unread_count(conn, user=b) == 2
    # B 는 A 몫으로 간 알림도 읽음으로 적을 수 있다 — 읽음은 (알림, 사람) 쌍이다
    mine = conn.execute("SELECT id FROM notification WHERE title='A 몫'").fetchone()[0]
    assert notify.mark_read(conn, mine, b) is True
    assert notify.unread_count(conn, user=b) == 1 and notify.unread_count(conn, user=a) == 2
    # 받는 사람이 없는 옛 행(NULL)도 같은 공유 목록이다
    conn.execute("INSERT INTO notification(at,kind,title) VALUES(?,?,?)", (NOON, "blocked", "공용"))
    conn.commit()
    shared = conn.execute("SELECT id FROM notification WHERE title='공용'").fetchone()[0]
    assert notify.mark_read(conn, shared, a) is True
    assert notify.unread_count(conn, user=a) == 2 and notify.unread_count(conn, user=b) == 2


def test_mark_all_read_is_per_person(conn):
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    tracker.setting_set(conn, "notify.route", "all")
    for i in range(3):
        notify.emit_detail("watch_fail", f"고장 {i}", conn=conn, now=NOON)
    assert notify.mark_all_read(conn, a) == 3
    assert notify.unread_count(conn, user=a) == 0 and notify.unread_count(conn, user=b) == 3


def test_prune_drops_read_rows_of_deleted_notifications(conn):
    a = _person(conn, "ann", "admin")
    notify.emit_detail("watch_fail", "옛", conn=conn, now="2026-01-01T00:00:00", to=[a])
    nid = notify.recent(conn, user=a)[0]["id"]
    notify.mark_read(conn, nid, a)
    assert notify.prune(conn, now=NOON) == 1
    assert conn.execute("SELECT COUNT(*) FROM notification_read").fetchone()[0] == 0


def test_page_handlers_use_the_request_person(conn, monkeypatch):
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    tracker.setting_set(conn, "notify.route", "all")
    notify.emit_detail("watch_fail", "고장", conn=conn, now=NOON)
    auth.bind(auth.Principal(a, "admin", "cookie", csrf="x"))
    try:
        assert "미확인 요구 1건" in notifications.render_page("T")
        assert notifications.handle_read({"all": ["1"]})[2] == "/notifications"
        assert "미확인 요구" not in notifications.render_page("T")
        auth.bind(auth.Principal(b, "admin", "cookie", csrf="x"))
        assert "미확인 요구 1건" in notifications.render_page("T")        # A 가 읽어도 B 는 그대로
        # 거르기 저장은 그 사람 몫
        notifications.handle_pref({"quiet_from": ["23:30"], "min_prio": ["4"], "mute": ["batch"]})
    finally:
        auth.clear()
    assert people.pref_get(conn, "notify.quiet_from", b) == "23:30"
    assert people.pref_get(conn, "notify.min_prio", b) == "4"
    assert people.pref_get(conn, "notify.mute_kinds", b) == "batch"
    assert people.pref_get(conn, "notify.quiet_from", a) == ""
    assert tracker.setting_get(conn, "notify.quiet_from") == ""            # 공용 표는 안 건드린다


# ── 개인 모드 읽음 옮기기 ───────────────────────────────────────────────────

def test_personal_read_at_moves_to_notification_read_once(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    for i in range(5):
        c.execute("INSERT INTO notification(at,kind,title,read_at) VALUES(?,?,?,?)",
                  (NOON, "blocked", f"n{i}", NOON if i < 2 else None))
    # 옮기기 전 상태로 되돌린다 — 표식과 읽음 행을 지운다(옛 DB 가 처음 이 코드를 만난 모양)
    c.execute("DELETE FROM notification_read")
    c.execute("DELETE FROM setting WHERE key=?", (tracker.NOTIFICATION_READ_MARKER,))
    c.commit()
    before = c.execute("SELECT COUNT(*) FROM notification WHERE read_at IS NULL").fetchone()[0]
    c.close()
    c = tracker.connect()                                 # 첫 시작
    try:
        assert notify.unread_count(c) == before == 3
        me = people.personal_user(c)["id"]
        got = c.execute("SELECT notification_id, user_id, at FROM notification_read ORDER BY 1").fetchall()
        assert [(r[1], r[2]) for r in got] == [(me, NOON)] * 2
        assert c.execute("SELECT COUNT(*) FROM notification WHERE read_at IS NOT NULL").fetchone()[0] == 2
        # 옮긴 뒤 새로 읽은 것은 `notification_read` 에만 적힌다 — `read_at` 은 쓰지 않는다
        nid = c.execute("SELECT id FROM notification WHERE title='n3'").fetchone()[0]
        assert notify.mark_read(c, nid) is True
        assert c.execute("SELECT read_at FROM notification WHERE id=?", (nid,)).fetchone()[0] is None
    finally:
        c.close()
    c = tracker.connect()                                 # 두 번째 시작 — 다시 옮기지 않는다
    try:
        c.execute("UPDATE notification SET read_at=? WHERE title='n4'", (NOON,))   # 옛 코드가 읽음으로 쳤다 해도
        c.commit()
        c.close()
        c = tracker.connect()
        assert notify.unread_count(c) == 2                    # 표식이 선 뒤라 `read_at` 은 안 본다
    finally:
        c.close()


def test_personal_unread_count_and_list_match_before_and_after(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    try:
        for kind in ("watch_fail", "merge", "blocked"):
            notify.emit_detail(kind, f"{kind} 알림", conn=c, now=NOON)
        assert notify.unread_count(c) == 2 and notify.unread_count(c, notice=True) == 1
        first = notify.recent(c, notice=False)[0]
        assert first["is_read"] == 0
        notify.mark_read(c, first["id"])
        assert notify.unread_count(c) == 1
        assert notify.mark_all_read(c) == 2                    # 안 읽은 둘(요구 하나·통지 하나)
        assert notify.unread_count(c) == 0 and notify.unread_count(c, notice=True) == 0
    finally:
        c.close()


# ── 사람마다 조용한 시간 ────────────────────────────────────────────────────

def _quiet_row(conn, *logins, err_word="조용시간"):
    """조용한 시간 때문에 `logins` 가 못 받은 알림 한 행(공유 목록의 한 건)."""
    conn.execute("INSERT INTO notification(at,kind,title,send_error) VALUES(?,?,?,?)",
                 ("2026-10-19T03:00:00", "batch", "밤", f"{err_word}: " + ", ".join(logins)))
    conn.commit()


def test_quiet_release_per_person(conn):
    """A 는 조용한 시간이 막 끝났고 B 는 아직 안이다(또는 이미 평시) — 묶음은 A 에게만, A 의 몫 건수로."""
    a, b, c = (_person(conn, "ann", "admin"), _person(conn, "bob", "admin"), _person(conn, "cyd"))
    people.pref_set(conn, "notify.quiet_from", a, "22:00")
    people.pref_set(conn, "notify.quiet_to", a, "07:30")
    people.pref_set(conn, "notify.quiet_last", a, "1")        # 밤사이 조용했다 → 이제 아침
    people.pref_set(conn, "notify.quiet_from", b, "07:00")    # B 는 08:00 에도 조용한 시간 안
    people.pref_set(conn, "notify.quiet_to", b, "09:00")
    people.pref_set(conn, "notify.quiet_last", b, "1")
    people.pref_set(conn, "notify.quiet_last", c, "0")        # C 는 평시 그대로
    for login, n in (("ann", 2), ("bob", 5), ("cyd", 2)):
        for _ in range(n):
            _quiet_row(conn, login)
    _quiet_row(conn, "bob", "ann")                              # 한 행에 둘이 같이 걸린 알림 — A 의 몫에도 든다
    _quiet_row(conn, "annie")                                   # 이름이 접두로 겹치는 남(annie)은 A 의 몫이 아니다
    _quiet_row(conn, "ann", err_word="발송처 없음")             # 조용한 시간 때문이 아닌 것도 아니다
    emitted = []
    tick.check_quiet_release(conn, now="2026-10-19T08:00:00", emit_fn=lambda **kw: emitted.append(kw))
    assert [(e["to"], e["title"]) for e in emitted] == [([a], "밤사이 3건")]
    assert people.pref_get(conn, "notify.quiet_last", a) == "0"
    assert people.pref_get(conn, "notify.quiet_last", b) == "1"        # B 는 여전히 조용 — 표식 그대로
    assert tracker.setting_get(conn, "notify.quiet_last") == ""        # 공용 표를 쓰지 않는다


def test_quiet_release_team_entry_marks_only_that_person(conn):
    a, b = _person(conn, "ann", "admin"), _person(conn, "bob", "admin")
    people.pref_set(conn, "notify.quiet_from", a, "22:00")
    people.pref_set(conn, "notify.quiet_to", a, "07:30")
    people.pref_set(conn, "notify.quiet_from", b, "01:00")
    people.pref_set(conn, "notify.quiet_to", b, "02:00")
    emitted = []
    tick.check_quiet_release(conn, now="2026-10-19T23:00:00", emit_fn=lambda **kw: emitted.append(kw))
    assert emitted == []
    assert people.pref_get(conn, "notify.quiet_last", a) == "1"
    assert people.pref_get(conn, "notify.quiet_last", b, "0") == "0"


def test_quiet_release_digest_reaches_only_its_person_through_the_real_emit(conn, sent):
    a = _person(conn, "ann", "admin", HOOK_A)
    _person(conn, "bob", "admin", HOOK_B)
    people.pref_set(conn, "notify.quiet_last", a, "1")
    _quiet_row(conn, "ann")
    tick.check_quiet_release(conn, now="2026-10-19T08:00:00", emit_fn=lambda **kw: notify.emit(conn=conn, **kw))
    assert [u for u, _c in sent] == [HOOK_A]
    assert "밤사이 1건" in sent[0][1]


def _today_at(hhmm):
    h, m = hhmm.split(":")
    return datetime.datetime.now().replace(hour=int(h), minute=int(m), second=0, microsecond=0
                                           ).isoformat(timespec="seconds")


def test_wake_quiet_decisions_holds_off_only_when_every_recipient_is_asleep(conn, sent):
    asleep = _person(conn, "zzz", "admin", HOOK_B)
    awake = _person(conn, "yyy", "admin", HOOK_A)
    people.pref_set(conn, "notify.quiet_from", asleep, "11:00")
    people.pref_set(conn, "notify.quiet_to", asleep, "13:00")
    iid = tracker.create(conn, "결정", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    n = batch.wake_quiet_decisions(now=_today_at("12:00"))      # 진짜 emit — 깨어 있는 사람이 있어 민다
    assert n == 1 and tracker.get_decision(conn, did)["notified_at"]
    assert [u for u, _c in sent] == [HOOK_A]                    # 자는 사람에게는 안 간다
    (row,) = _rows(conn)
    assert row["sent"] == 1 and row["send_error"] == "조용시간: zzz"      # 그러나 그 한 행에 적혀 남는다
    since = "2000-01-01T00:00:00"
    assert notify.held_for(conn, asleep, "조용시간", since) == 1       # 깨면 밤사이 묶음에 잡힌다
    assert notify.held_for(conn, awake, "조용시간", since) == 0
    # 받을 사람이 모두 조용하면 아예 안 민다
    people.pref_set(conn, "notify.quiet_from", awake, "11:00")
    people.pref_set(conn, "notify.quiet_to", awake, "13:00")
    iid2 = tracker.create(conn, "결정 둘", size="M")
    tracker.add_decision(conn, iid2, title="t2", body="b", options=["가", "나"])
    calls = []
    assert batch.wake_quiet_decisions(now=_today_at("12:00"),
                                      emit_fn=lambda *a, **k: (calls.append(k), (True, ""))[1]) == 0
    assert calls == []


def test_wake_quiet_decisions_personal_mode_is_unchanged(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    try:
        iid = tracker.create(c, "결정", size="M")
        tracker.add_decision(c, iid, title="t", body="b", options=["가", "나"])
        kws = []
        n = batch.wake_quiet_decisions(now=_today_at("12:00"),
                                       emit_fn=lambda kind, title, **kw: (kws.append(kw), (True, ""))[1])
        assert n == 1 and "to" not in kws[0]                  # 개인 모드는 `to` 를 넘기지 않는다
        tracker.setting_set(c, "notify.quiet_from", "11:00")
        tracker.setting_set(c, "notify.quiet_to", "13:00")
        assert batch.wake_quiet_decisions(now=_today_at("12:00"), emit_fn=lambda *a, **k: (True, "")) == 0
    finally:
        c.close()

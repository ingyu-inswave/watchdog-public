"""웹 푸시 발송처(이슈 #2406 W3) — note → 서버 몸통의 꼴, 반환값, 관측 로그."""
import datetime
import inspect
import json
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # wpfake
import wpfake  # noqa: E402
import wppage  # noqa: E402
import wpsend  # noqa: E402

BASE = "https://wd.example.com:8097"


def _note(**kw):
    n = {"kind": "decision", "title": "🧭 결정 필요: #1 제목", "body": "본문", "url": f"{BASE}/decisions?d=7",
         "prio": 4, "tags": ["compass"], "seq": "n123"}
    n.update(kw)
    return n


def test_build_basic_fields():
    b = wpsend.build(_note())
    assert b == {"notification": {"title": "🧭 결정 필요: #1 제목", "body": "본문", "tag": "n123",
                                  "url": f"{BASE}/decisions?d=7"},
                 "ttl": 86400, "urgency": "high"}


def test_build_trims_and_cleans_text():
    b = wpsend.build(_note(title="  ", body="첫 줄\n둘째\t줄\x00", seq=None))
    n = b["notification"]
    assert n["title"] == "관제소" and n["body"] == "첫 줄 둘째 줄"
    assert "tag" not in n
    long = wpsend.build(_note(title="가" * 300, body="b" * 2500))["notification"]
    assert len(long["title"]) == 200 and len(long["body"]) <= 2000
    # 빈 본문은 제목을 한 번 더(공백만은 서버가 거절)
    assert wpsend.build(_note(body="   "))["notification"]["body"] == "🧭 결정 필요: #1 제목"


def test_build_fits_payload_bytes_for_korean_body():
    b = wpsend.build(_note(body="한" * 2000, title="제" * 200))
    n = b["notification"]
    assert n["body"].endswith("…")
    assert wpsend._plain_bytes(n, []) <= wpsend.PAYLOAD_MAX - wpsend.PAYLOAD_MARGIN


def test_build_urgency_by_prio():
    assert [wpsend.build(_note(prio=p))["urgency"] for p in (5, 4, 3, 2, 1, None)] == \
        ["high", "high", "normal", "low", "low", "normal"]


def test_build_url_only_absolute_http():
    for bad in ("/decisions?d=7", "javascript:alert(1)", "ftp://x/y", "https://" + "a" * 1100, ""):
        assert "url" not in wpsend.build(_note(url=bad))["notification"], bad


def test_build_url_escapes_what_the_server_refuses():
    """서버는 `java.net.URI` 로 잰다 — 빈칸·`|`·`{}` 가 든 주소는 알림 전체를 400 으로 만든다."""
    def url(u):
        return wpsend.build(_note(url=u))["notification"].get("url")
    assert url("https://x.example/a b|c?q={1}&r=100%&s=%20") == "https://x.example/a%20b%7Cc?q=%7B1%7D&r=100%25&s=%20"
    assert url("https://x.example/a\\b") == "https://x.example/a%5Cb"
    assert url("https://me@x.example/") is None


def test_build_actions_view_only_minus_note_url_max_two():
    acts = [{"action": "view", "label": "A 고른다 — 길게 " + "x" * 80, "url": f"{BASE}/decisions?d=7&o=1"},
            {"action": "http", "label": "복구", "url": f"{BASE}/op?name=x", "headers": {"X-Watchdog-Token": "t"}},
            {"action": "view", "label": "B", "url": "/relative"},
            {"action": "view", "label": "결정 열기", "url": f"{BASE}/decisions?d=7"},
            {"action": "view", "label": "C", "url": f"{BASE}/decisions?d=7&o=2"},
            {"action": "view", "label": "D", "url": f"{BASE}/decisions?d=7&o=3"}]
    n = wpsend.build(_note(actions=acts))["notification"]
    assert n["actions"] == [{"action": "a1", "title": ("A 고른다 — 길게 " + "x" * 80)[:64], "url": f"{BASE}/decisions?d=7&o=1"},
                            {"action": "a2", "title": "C", "url": f"{BASE}/decisions?d=7&o=2"}]
    assert "X-Watchdog-Token" not in json.dumps(n)
    assert "actions" not in wpsend.build(_note(actions=[]))["notification"]
    only_same = [{"action": "view", "label": "열기", "url": f"{BASE}/decisions?d=7"}]
    assert "actions" not in wpsend.build(_note(actions=only_same))["notification"]


def test_build_close_tags_filtered_and_capped():
    tags = [f"n{i}" for i in range(30)] + ["bad tag", ""]
    b = wpsend.build(_note(), tags)
    assert b["closeTags"] == [f"n{i}" for i in range(20)]
    assert "closeTags" not in wpsend.build(_note(), [])


def test_send_note_return_values(monkeypatch, tmp_path, capsys):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "981", "candidateCount": 2})
        assert wpsend.send_note(_note()) is True
        s = f.seen[-1]
        assert (s["method"], s["path"]) == ("POST", "/send")
        assert s["body"]["edgeAppId"] == "Edge.Test" and s["body"]["webAppId"] == "watchdog-web"
        assert s["body"]["notification"]["tag"] == "i123"       # 갈래 없는 시험 알림은 할 일 표지가 아니다(이슈 #20139)
        assert s["headers"]["x-esq-api-token"] == wpfake.FAKE_TOKEN
        f.answers[("POST", "/send")] = (200, {"eventId": "982", "candidateCount": 0})
        assert wpsend.send_note(_note()) is False         # 받을 기기 0대 — 아무에게도 안 닿았다
        for st, code in ((409, "WEB_APP_AMBIGUOUS"), (429, "RATE_LIMITED"), (413, "PAYLOAD_TOO_LARGE"),
                         (503, "MESSAGING_EVENT_ID_UNAVAILABLE")):
            f.answers[("POST", "/send")] = (st, {"code": code})
            assert wpsend.send_note(_note()) is False
    err = capsys.readouterr().err
    assert "eventId=981" in err and "HTTP 429 RATE_LIMITED" in err
    assert wpfake.FAKE_TOKEN not in err
    assert wpsend.send_note(_note()) is False             # 서버가 닫혔다 — 연결 실패
    wpfake.no_env(monkeypatch)
    assert wpsend.send_note(_note()) is False             # 설정 없음


def test_test_route_reports_event_id(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "42", "candidateCount": 1})
        code, body, _ = wppage.test("/webpush/test", {})
        sent = f.seen[-1]["body"]["notification"]
    assert (code, json.loads(body)) == (200, {"ok": True, "code": "", "eventId": "42", "candidateCount": 1})
    assert sent["url"].endswith("/notifications") and sent["url"].startswith(("http://", "https://"))


def test_test_route_uses_the_same_address_as_real_notes(monkeypatch, tmp_path):
    """시험 알림의 주소 — 「도메인으로 열기」가 켜져 있으면 도메인 주소, 꺼져 있으면 직접 주소. 실제 알림과 같은 바꾸기를 거친다."""
    import config
    import teamapi
    import tracker
    monkeypatch.setattr(config, "OPS_SVC_BASE", BASE)
    monkeypatch.setattr(teamapi, "url", lambda: "https://h.example/watchdog")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "42", "candidateCount": 1})

        def sent():
            assert wppage.test("/webpush/test", {})[0] == 200
            return f.seen[-1]["body"]["notification"]["url"]
        assert sent() == f"{BASE}/notifications"
        conn = tracker.connect()
        try:
            for k, v in (("relay.enabled", "1"), ("relay.owner_login", "Alice")):
                tracker.setting_set(conn, k, v)
        finally:
            conn.close()
        assert sent() == "https://h.example/watchdog/c/alice/notifications"


def test_record_event_fixed_fields_and_cut(tmp_path):
    p = tmp_path / "ev.log"
    assert wpsend.record_event({"type": ["push"], "eventId": ["9"], "tag": ["n1"], "closed": ["2"],
                                "maxActions": ["2"], "extra": ["x"], "token": ["secret"]}, path=str(p))
    assert wpsend.record_event({"type": ["click"], "action": ["a" * 300 + "\n"], "eventId": ["9"]}, path=str(p))
    assert not wpsend.record_event({"type": ["evil"]}, path=str(p))
    rows = [json.loads(x) for x in p.read_text().splitlines()]
    assert len(rows) == 2
    assert set(rows[0]) == {"at", "type", "eventId", "tag", "action", "closed", "maxActions"}
    assert (rows[0]["closed"], rows[0]["maxActions"]) == (2, 2) and "secret" not in p.read_text()
    assert len(rows[1]["action"]) == 100 and rows[1]["closed"] is None


def test_record_event_open_and_phone_time(tmp_path):
    """`open`(앱 열 때 거두기)도 남고, 폰이 겪은 때 `t`(ms)는 `phoneAt` 으로 — 꼴이 아니면 칸이 없다."""
    p = tmp_path / "ev.log"
    ms = 1796600000000
    assert wpsend.record_event({"type": ["open"], "tag": ["n1"], "action": ["n1,n2"], "closed": ["1"], "t": [str(ms)]}, path=str(p))
    assert wpsend.record_event({"type": ["push"], "t": ["12x"]}, path=str(p))
    a, b = [json.loads(x) for x in p.read_text().splitlines()]
    assert (a["type"], a["tag"], a["action"], a["closed"]) == ("open", "n1", "n1,n2", 1)
    assert a["phoneAt"] == datetime.datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds") and "phoneAt" not in b


def test_record_event_halves_when_over_cap(tmp_path, monkeypatch):
    p = tmp_path / "ev.log"
    monkeypatch.setattr(wpsend, "EVENTS_MAX", 2000)
    for i in range(60):
        wpsend.record_event({"type": ["push"], "eventId": [str(i)]}, path=str(p))
    text = p.read_text()
    assert len(text.encode()) <= 2000
    rows = [json.loads(x) for x in text.splitlines()]           # 줄이 깨지지 않았다
    assert rows[-1]["eventId"] == "59" and rows[0]["eventId"] != "0"


def test_event_route_rejects_long_query(monkeypatch, tmp_path):
    monkeypatch.setattr(wpsend, "EVENTS_PATH", str(tmp_path / "ev.log"))
    code, body, _ct, _h = wppage.event("/webpush/event", {"type": ["push"], "eventId": ["x" * 5000]})
    assert code == 413
    assert wppage.event("/webpush/event", {"type": ["push"]})[0] == 200
    assert wppage.event("/webpush/event", {"type": ["nope"]})[0] == 400


# ── 갈래별 발송·맨 위 카드(이슈 #20072 Task 5) ────────────────────────────────

import notify  # noqa: E402
import retract  # noqa: E402
import tracker  # noqa: E402
import wpcard  # noqa: E402
from helpers import notices_to_phone  # noqa: E402

_REAL_DISPATCH = notify._dispatch       # 모듈을 읽을 때 쥔 진짜 — 루트 conftest 가 시험마다 막는다
OK = (200, {"eventId": "1", "candidateCount": 1})


def _today(hh, mm):
    """오늘 날짜의 그 시각(시험이 도는 날 기준 — 절대 날짜를 적지 않는다)."""
    return datetime.datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)


def _row(kind, title="t", *, at=None, sent=1, dedup="", issue_id=None, prio=3):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, retract.FROM_KEY, "0")
        cur = conn.execute("INSERT INTO notification(at,kind,title,prio,issue_id,dedup,sent,gate) VALUES(?,?,?,?,?,?,?,?)",
                           (at or datetime.datetime.now().replace(microsecond=0).isoformat(), kind, title, prio,
                            issue_id, dedup, sent, ""))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _quiet(start="22:00", end="07:30"):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.quiet_from", start)
        tracker.setting_set(conn, "notify.quiet_to", end)
    finally:
        conn.close()


def _card_state(tmp_path):
    return json.loads((tmp_path / "webpush-card.json").read_text(encoding="utf-8"))


def _sends(f):
    return [s["body"] for s in f.seen if (s["method"], s["path"]) == ("POST", "/send")]



def test_strip_glyphs_is_the_card_function():
    assert wpsend.strip_glyphs is wpcard.strip_glyphs
    assert wpsend.strip_glyphs("🚨 머지 실패: #12 br", "merge_fail") == "머지 실패: #12 br"
    assert wpsend.TAG_RE.fullmatch("wd.talk.123")


def test_send_note_todo_prefix_and_tag(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        note = _note(kind="blocked", title="⛔ 막힘: x", prio=3, seq="n5", cls="todo", slot="n5")
        assert wpsend.send_note(note) is True
        n = _sends(f)[-1]
    assert n["notification"]["title"] == "할 일 · 막힘: x"
    assert n["notification"]["tag"] == "n5" and n["urgency"] == "high"
    assert note["title"] == "⛔ 막힘: x"         # 다른 발송처가 받는 note 는 그대로


def test_send_note_todo_replaces_same_target(monkeypatch, tmp_path):
    """같은 대상의 다시 알림 — 앞 장(나간 행)의 표지를 거둘 표지로 실어 바꿔 낀다(판단 13). 다른 대상·거둔 행은 안 싣는다.
    권한 요청은 카드로 묶여(이슈 #20176) 막힘으로 잰다."""
    old = _row("blocked", "막힘: x", issue_id=12)
    other = _row("blocked", "막힘: y", issue_id=13)
    new = _row("blocked", "막힘: x 또", issue_id=12, sent=0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="blocked", seq=f"n{new}", cls="todo", slot=f"n{new}", issue_id=12))
        b = _sends(f)[-1]
    assert b["closeTags"] == [f"n{old}"] and f"n{other}" not in b["closeTags"]


def test_send_note_reply(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="#7 세션: 고쳤다", prio=3, seq="n9", cls="reply",
                                      slot="wd.talk.7"))
        b = _sends(f)[-1]
    assert b["notification"]["tag"] == "wd.talk.7" and b["urgency"] == "high"
    assert b["notification"]["title"] == "#7 세션: 고쳤다"
    assert "wd.talk.7" in _card_state(tmp_path)["talk"]


def test_plain_chat_reply_card_is_tracked_and_closed_like_an_issue_one(monkeypatch, tmp_path):
    """대화(이슈 #20544)의 답 카드는 표지가 `wd.chat.<번호>` 다 — 이슈 답 카드(`wd.talk.<이슈>`)와 같이 떠 있는 표지로 적히고 본 때 닫힌다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="답이다", prio=3, seq="n9", cls="reply", slot="wd.chat.7"))
        assert _sends(f)[-1]["notification"]["tag"] == "wd.chat.7"
        assert "wd.chat.7" in _card_state(tmp_path)["talk"]
        wpsend.mark_seen(talk="7")
    assert "wd.chat.7" not in _card_state(tmp_path)["talk"]
    assert wpsend.TALK_TAG.fullmatch("wd.chat.7") and not wpsend.TALK_TAG.fullmatch("wd.chat.x")


def _emit_through_webpush(monkeypatch, f, **kw):
    """`emit_detail` → 진짜 `_dispatch` → 웹 푸시(와 note 를 적기만 하는 둘째 발송처). (나간 알림, 둘째 발송처가 받은 note)."""
    others = []
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "webpush,discord")
    monkeypatch.setitem(notify._SINKS, "webpush", wpsend.send_note)
    monkeypatch.setitem(notify._SINKS, "discord", lambda n: others.append(n) or True)
    _quiet("00:00", "00:00")
    now = datetime.datetime.now().isoformat(timespec="seconds")         # 루트 conftest 가 묶은 시각 대신 대화 글과 같은 시계
    assert notify.emit_detail("other", "#7 세션: 고쳤다", issue_id=7, now=now, **kw) == (True, "")
    return _sends(f)[-1]["notification"], others[-1]


def _chat_to(iid):
    conn = tracker.connect()
    try:
        tracker.add_session_chat(conn, iid, "s", "m", "session", "봐 줘", [])
    finally:
        conn.close()


def test_reply_without_url_opens_the_talk_screen(monkeypatch, tmp_path):
    """주소 없이 낸 답은 대화 화면에서 그 글의 답을 연다(판단 23, 이슈 #20883) — 사내·접두·사외 주소 모두. 다른 발송처도 같은 주소를 받는다."""
    import config
    _chat_to(7)
    out = "https://out.example/watchdog/c/alice"
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        for base, pair, want in ((BASE, None, BASE), (BASE + "/wd", None, BASE + "/wd"), (BASE + "/wd/", None, BASE + "/wd"),
                                 (BASE + "/wd", (BASE + "/wd", out), out)):
            monkeypatch.setattr(config, "OPS_SVC_BASE", base)
            monkeypatch.setattr(notify, "_outside_pair", lambda p=pair: p)
            n, other = _emit_through_webpush(monkeypatch, f)
            conn = tracker.connect()
            conn.execute("DELETE FROM notification")         # 몰림에 안 걸리게
            conn.commit()
            conn.close()
            assert n["tag"] == "wd.talk.7" and n["url"] == want + "/issues/7/talk#a-m"
            assert other["url"] == n["url"]


def test_reply_keeps_the_url_the_caller_gave(monkeypatch, tmp_path):
    """부른 쪽이 준 주소는 안 바꾼다 — 기본값과 글자까지 같은 이슈 화면 주소여도."""
    import config
    monkeypatch.setattr(config, "OPS_SVC_BASE", BASE)
    _chat_to(7)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        n, _ = _emit_through_webpush(monkeypatch, f, url=f"{BASE}/issues/7")
        assert n["tag"] == "wd.talk.7" and n["url"] == f"{BASE}/issues/7"


def test_loud_without_url_still_opens_the_issue(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "OPS_SVC_BASE", BASE)
    conn = tracker.connect()
    tracker.setting_set(conn, "notify.deliver", "other=sound")
    conn.close()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        n, _ = _emit_through_webpush(monkeypatch, f)
        assert n["tag"].startswith("i") and n["url"] == f"{BASE}/issues/7"


def test_send_note_loud_keeps_its_own_sheet(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="batch", title="🔔 배치 늦음", prio=4, seq="n3", cls="loud", slot="i3"))
        b = _sends(f)[-1]
    assert (b["notification"]["title"], b["notification"]["tag"], b["urgency"]) == ("배치 늦음", "i3", "normal")


def test_check_info_go_as_quiet_sheet(monkeypatch, tmp_path):
    """확인할 것·소식은 맨 위 카드에 안 접히고 제 낱장(표지 `i<id>`)이다 — 주소에 `wds=0`, 긴급도 normal, 카드(wd.status) 발송 없음."""
    nid = _row("other", "📝 회의록 정리 끝", sent=0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        for cls in ("info", "check"):
            assert wpsend.send_note(_note(kind="other", title="📝 회의록 정리 끝", prio=3, seq=f"n{nid}", cls=cls,
                                          slot=f"i{nid}", url=f"{BASE}/notifications#n{nid}")) is True
        sent = _sends(f)
    assert len(sent) == 2 and all(s["notification"]["tag"] == f"i{nid}" for s in sent)
    for s in sent:
        assert s["notification"]["url"] == f"{BASE}/notifications?wds=0#n{nid}"
        assert s["urgency"] == "normal" and not s["notification"]["title"].startswith("할 일 · ")
    assert wpsend.STATUS_TAG not in [s["notification"]["tag"] for s in sent]


def test_quiet_mode_sends_quiet_sheet(monkeypatch, tmp_path):
    """갈래가 조용히(`mode=quiet`)면 주소에 `wds=0`, 긴급도 normal, 표지는 제 낱장 그대로."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="📝 보고서", prio=3, seq="n9", cls="check", mode="quiet",
                                      slot="i9", url=f"{BASE}/reports/3")) is True
        b = _sends(f)[-1]
    assert b["notification"]["tag"] == "i9" and b["notification"]["url"] == f"{BASE}/reports/3?wds=0"
    assert b["urgency"] == "normal"


def test_quiet_mode_todo_keeps_slot_and_head(monkeypatch, tmp_path):
    """할 일도 조용히면 울리지 않지만 머리 「할 일 · 」과 표지 `n<id>` 는 갈래 그대로다(맨 위 카드가 `n<id>` 를 센다)."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="blocked", title="⛔ 막힘: x", prio=3, seq="n12", cls="todo", mode="quiet",
                                      slot="n12", url=f"{BASE}/issues/4")) is True
        b = _sends(f)[-1]
    n = b["notification"]
    assert n["tag"] == "n12" and n["title"] == wpsend.TODO_HEAD + "막힘: x"
    assert n["url"] == f"{BASE}/issues/4?wds=0" and b["urgency"] == "normal"


def test_quiet_mode_todo_closes_previous_sheet_of_same_target(monkeypatch, tmp_path):
    """할 일 note 가 조용히(`mode=quiet`)여도 같은 대상의 앞 장은 거둔다(`same_target`) — 울림과 바꿔 끼움은 따로다."""
    old = _row("blocked", "막힘: x", issue_id=12)
    new = _row("blocked", "막힘: x 또", issue_id=12, sent=0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="blocked", seq=f"n{new}", cls="todo", mode="quiet", slot=f"n{new}", issue_id=12))
        b = _sends(f)[-1]
    assert b["closeTags"] == [f"n{old}"] and b["urgency"] == "normal"


def test_mode_without_cls_turns_n_seq_into_i_seq(monkeypatch, tmp_path):
    """`mode` 만 있고 `cls` 가 없는 note 의 `n<id>` 표지도 `i<id>` 로 간다(갈래 없는 시험 알림과 같은 규칙)."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        for mode in ("quiet", "sound"):
            assert wpsend.send_note(_note(seq="n31", mode=mode, url=f"{BASE}/notifications#n31")) is True
        sent = _sends(f)
    assert [s["notification"]["tag"] for s in sent[-2:]] == ["i31", "i31"]


def test_quiet_mode_reply_keeps_talk_mark(monkeypatch, tmp_path):
    """조용한 답 카드도 답 카드 표지 기록(`talk`)을 남긴다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="답", prio=3, seq="wd.talk.5", cls="reply", mode="quiet",
                                      slot="wd.talk.5", url=f"{BASE}/issues/5")) is True
        b = _sends(f)[-1]
    assert b["notification"]["url"].endswith("?wds=0") and b["urgency"] == "normal"
    assert "wd.talk.5" in _card_state(tmp_path)["talk"]


def test_sound_mode_rings_even_for_check_class(monkeypatch, tmp_path):
    """갈래가 소리(`mode=sound`)면 확인할 것 갈래여도 `wds` 없이 high 로 울린다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="ci", title="CI", prio=3, seq="n7", cls="check", mode="sound",
                                      slot="i7", url=f"{BASE}/reports/3")) is True
        b = _sends(f)[-1]
    assert b["notification"]["tag"] == "i7" and b["notification"]["url"] == f"{BASE}/reports/3"
    assert b["urgency"] == "high"


def test_banner_mode_rings_info_class(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="소식", prio=3, seq="n8", cls="info", mode="banner",
                                      slot="i8", url=f"{BASE}/reports/3"))
        b = _sends(f)[-1]
    assert "wds" not in b["notification"]["url"] and b["urgency"] == "high"


def test_decision_sheet_silent_when_ask_lane_quiet(monkeypatch, tmp_path):
    """답 필요 갈래가 조용히면 간격이 지났어도 결정 장이 울리지 않고 울린 때(`last_ring`)도 안 바뀐다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(seq="n40", cls="todo", mode="quiet", slot="wd.dec.77",
                                      url=f"{BASE}/decisions?d=5")) is True
        b = _sends(f)[-1]
    assert b["notification"]["url"] == f"{BASE}/decisions?d=5&wds=0" and b["urgency"] == "normal"
    assert wpsend._card_read()["last_ring"] == ""
    assert "77" in wpsend._card_read()["dec_sheets"]


def test_decision_sheet_sound_mode_still_rings_once_per_gap(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(seq="n40", cls="todo", mode="sound", slot="wd.dec.77", url=f"{BASE}/decisions?d=5"))
        b = _sends(f)[-1]
    assert b["urgency"] == "high" and "wds" not in b["notification"]["url"]
    assert wpsend._card_read()["last_ring"] != ""


def test_no_mode_falls_back_to_pan1_class_routing(monkeypatch, tmp_path):
    """`mode` 키가 없는 옛 note·시험 알림은 판 1 의 갈래 분기 그대로다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="소식", prio=3, seq="n8", cls="info", slot="i8",
                                      url=f"{BASE}/reports/3"))
        assert wpsend.send_note(_note(kind="blocked", title="막힘", prio=3, seq="n6", cls="todo", slot="n6",
                                      url=f"{BASE}/issues/4"))
        info, todo = _sends(f)
    assert info["notification"]["url"] == f"{BASE}/reports/3?wds=0" and info["urgency"] == "normal"
    assert "wds" not in todo["notification"]["url"] and todo["urgency"] == "high"


def test_perm_ask_own_sheet(monkeypatch, tmp_path):
    """권한 요청도 제 낱장 — 표지 `n<id>`, 주소 그대로, 바로 울린다(긴급도 high). 카드에 안 묶인다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="perm_ask", title="🔐 권한 요청: a", prio=4, seq="n12", cls="todo", slot="n12",
                                      url=f"{BASE}/perm/abc")) is True
        n = _sends(f)[-1]
    assert n["notification"]["tag"] == "n12" and n["notification"]["url"] == f"{BASE}/perm/abc"
    assert n["urgency"] == "high" and n["notification"]["title"].startswith("할 일 · ")


def test_decision_sheet_per_issue(monkeypatch, tmp_path):
    """결정은 이슈마다 한 장(표지 `wd.dec.<이슈>`) — 주소의 쿼리를 지키고, 단추는 앞 두 보기만 싣는다."""
    acts = [{"action": "view", "label": f"보기{i}", "url": f"{BASE}/decisions?d=5&a={i}"} for i in (1, 2, 3)]
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="decision", seq="n40", cls="todo", slot="wd.dec.77",
                                      url=f"{BASE}/decisions?d=5", actions=acts)) is True
        n = _sends(f)[-1]["notification"]
    assert n["tag"] == "wd.dec.77" and n["url"].startswith(f"{BASE}/decisions?d=5")
    assert [a["action"] for a in n["actions"]] == ["a1", "a2"]


def test_decision_sheets_ring_once_per_gap(monkeypatch, tmp_path):
    """결정 장은 간격(`RING_GAP_MIN`)에 한 번만 울린다 — 같은 때 둘째 장은 주소 `wds=0`·긴급도 normal, 간격 뒤 셋째는 다시 울린다."""
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        _clock(monkeypatch, t)
        for iid in (77, 78):
            assert wpsend.send_note(_note(seq=f"n{iid}", cls="todo", slot=f"wd.dec.{iid}", url=f"{BASE}/decisions?d={iid}"))
        _clock(monkeypatch, t + datetime.timedelta(minutes=wpsend.RING_GAP_MIN + 1))
        assert wpsend.send_note(_note(seq="n79", cls="todo", slot="wd.dec.79", url=f"{BASE}/decisions?d=79"))
        first, second, third = _sends(f)
    assert "wds" not in first["notification"]["url"] and first["urgency"] == "high"
    assert second["notification"]["url"] == f"{BASE}/decisions?d=78&wds=0" and second["urgency"] == "normal"
    assert "wds" not in third["notification"]["url"] and third["urgency"] == "high"
    assert _card_state(tmp_path)["last_ring"] == (t + datetime.timedelta(minutes=wpsend.RING_GAP_MIN + 1)).isoformat(timespec="seconds")


def test_decision_sheet_failure_keeps_ring_state(monkeypatch, tmp_path):
    """못 보낸(또는 받을 기기가 없는) 결정 장은 False 이고 울린 때를 적지 않는다 — 다음 장이 울릴 차례를 잃지 않는다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (500, {"code": "X"})
        assert wpsend.send_note(_note(seq="n40", cls="todo", slot="wd.dec.77")) is False
    assert wpsend._card_read()["last_ring"] == ""


def test_no_bundle_or_fold_left():
    assert not hasattr(wpsend, "BUNDLE_KINDS") and not hasattr(wpsend, "_bundle")
    assert "fold" not in inspect.signature(wpsend.push_card).parameters


def test_with_query_joins():
    assert wpsend.with_query("https://h/decisions?d=5#x", wds="0") == "https://h/decisions?d=5&wds=0#x"
    assert wpsend.with_query("https://h/a#x", wds="0") == "https://h/a?wds=0#x"
    assert wpsend.with_query("", wds="0") == ""


def test_info_row_through_dispatch_is_marked_sent_and_not_folded_into_the_card(monkeypatch, tmp_path):
    """끝에서 끝 — `_dispatch` 를 지나 조용한 낱장으로 나간 소식 행은 원장 sent=1 이 되고, 카드에는 접히지 않는다(카드는 할 일 요약만)."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
        monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "webpush")
        monkeypatch.setitem(notify._SINKS, "webpush", wpsend.send_note)
        _quiet("00:00", "00:00")          # 조용시간 없음 — 시험이 밤에 돌아도 게이트에 안 막히게
        notices_to_phone()                # 주소 없는 `other` 는 기록 갈래 — 공장값 알림함만이면 안 나간다(#20415 판 2)
        now = datetime.datetime.now().replace(microsecond=0)
        pushed, gate = notify.emit_detail("other", "회의록 정리 끝", now=(now - datetime.timedelta(minutes=1)).isoformat())
        assert (pushed, gate) == (True, "")
        conn = tracker.connect()
        try:
            row = conn.execute("SELECT sent FROM notification WHERE title='회의록 정리 끝'").fetchone()
        finally:
            conn.close()
        assert row["sent"] == 1
        assert _sends(f)[-1]["notification"]["tag"].startswith("i") and "wds=0" in _sends(f)[-1]["notification"]["url"]
        assert wpsend.push_card(force=True, now=now) is True
        assert "회의록 정리 끝" not in _sends(f)[-1]["notification"]["body"]


def test_push_card_skips_unchanged_within_hour(monkeypatch, tmp_path):
    _quiet()
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=t) is True
        assert _sends(f)[-1]["notification"]["body"] == "확인 12:00"
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=30)) is False
        assert len(_sends(f)) == 1
        wpsend.clear("n77")                                      # 거둘 표지가 있으면 보낸다
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=35)) is True
        assert _sends(f)[-1]["closeTags"] == ["n77"]


def test_push_card_resends_after_hour(monkeypatch, tmp_path):
    _quiet()
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=t)
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=wpsend.CARD_REFRESH_MIN + 1)) is True
        assert _sends(f)[-1]["notification"]["body"] == "확인 13:01"
        _row("blocked", "막힘", dedup="blocked:a", at=(t + datetime.timedelta(minutes=70)).isoformat())
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=75)) is True     # 글이 바뀌면 바로
        assert _sends(f)[-1]["notification"]["title"] == "할 일 1건 · 막힘 1"


def test_push_card_in_quiet_only_on_change(monkeypatch, tmp_path):
    _quiet()
    t = _today(23, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=t)
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=wpsend.CARD_REFRESH_MIN + 30)) is False
        assert len(_sends(f)) == 1


def test_push_card_quiet_suffix_before_quiet(monkeypatch, tmp_path):
    _quiet()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=_today(21, 50))
        assert _sends(f)[-1]["notification"]["body"] == "확인 21:50"
        assert wpsend.push_card(now=_today(21, 57)) is True       # 다음 tick 이 조용시간 — 바뀐 것이 없어도 보낸다
        assert _sends(f)[-1]["notification"]["body"] == "확인 21:57 · 조용시간 — 07:30 에 다시 센다"


def test_card_url_query(monkeypatch, tmp_path):
    """안 본 할 일이 둘 이상이어도 결정이 없으면 카드는 알림함으로 — 단추는 첫 할 일(갈래 차례 첫 Item)·알림함. 결정이 있으면 결정 대기함이다."""
    old = (datetime.datetime.now() - datetime.timedelta(minutes=3)).replace(microsecond=0).isoformat()
    _row("perm_ask", "권한 요청: a", dedup="perm_ask:1", at=old)
    newer = _row("perm_ask", "권한 요청: b", dedup="perm_ask:2")      # 같은 갈래는 늦은 것이 위 — 첫 할 일은 이쪽
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        b = _sends(f)[-1]
    assert b["notification"]["url"] == f"{BASE_OF()}/notifications?wdc=new&wdn=2"
    assert b["notification"]["tag"] == wpsend.STATUS_TAG and b["urgency"] == "normal"
    assert [(a["title"], a["url"]) for a in b["notification"]["actions"]] == [
        ("첫 할 일", f"{BASE_OF()}/notifications#n{newer}"), ("알림함", f"{BASE_OF()}/notifications")]
    assert _card_state(tmp_path)["last_state"] == "new"


def BASE_OF():
    import config
    return config.OPS_SVC_BASE.rstrip("/")


def test_card_url_joins_query(monkeypatch, tmp_path):
    """안 본 결정 한 이슈 — 카드를 누르면 그 이슈의 가장 늦은 열린 결정으로(주소 끝 쿼리가 `d=` 뒤에 이어 붙는다)."""
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, retract.FROM_KEY, "0")
        iid = conn.execute("INSERT INTO issue(title, created, updated) VALUES('가','2000-01-01','2000-01-01')").lastrowid
        now = datetime.datetime.now().replace(microsecond=0).isoformat()
        for seq in (1, 2):
            conn.execute("INSERT INTO issue_decision(issue_id,seq,title,created) VALUES(?,?,?,?)", (iid, seq, "d", now))
        want = conn.execute("SELECT MAX(id) FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        n = _sends(f)[-1]["notification"]
    assert n["url"] == f"{BASE_OF()}/decisions?d={want}&wdc=new&wdn=2"
    assert [(a["title"], a["url"]) for a in n["actions"]] == [("알림함", f"{BASE_OF()}/notifications")]


def test_card_single_unseen_goes_to_it(monkeypatch, tmp_path):
    """안 본 할 일 하나 — 카드를 누르면 그 할 일의 자리, 단추는 알림함 하나."""
    nid = _row("perm_ask", "권한 요청: a", dedup="perm_ask:1")
    _row("other", "회의록 정리 끝")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        n = _sends(f)[-1]["notification"]
    assert n["url"] == f"{BASE_OF()}/notifications?wdc=new&wdn=1#n{nid}"
    assert [(a["title"], a["url"]) for a in n["actions"]] == [("알림함", f"{BASE_OF()}/notifications")]


def test_card_unknown_keeps_last_count_time(monkeypatch, tmp_path):
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=t)
        monkeypatch.setattr(wpcard, "count", lambda *a, **kw: None)
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=5))
        n = _sends(f)[-1]["notification"]
    assert n["title"] == "할 일 수 확인 못 함" and n["url"].endswith("/notifications?wdc=unknown&wdn=0")
    assert "actions" not in n
    assert n["body"] == "관제소를 열어 보기 — 마지막으로 센 때 12:00"


def test_push_card_without_config_does_nothing(monkeypatch, tmp_path):
    wpfake.no_env(monkeypatch)
    monkeypatch.setenv("WATCHDOG_WEBPUSH_CARD", str(tmp_path / "card.json"))
    assert wpsend.push_card(force=True) is False
    assert not (tmp_path / "card.json").exists()


def test_build_cuts_card_parts_from_the_back():
    """판단 19 — 예산을 넘으면 확인 시각 → 본 할 일 → 소식 → 확인할 것 차례로 조각째 뗀다. 안 본 할 일은 남는다."""
    parts = [("todo", "#1 막힘"), ("check", "확인할 것 1건: " + "가" * 900), ("info", "소식 1건: " + "나" * 600),
             ("seen", "본 할 일 2건 남음"), ("time", "확인 12:00")]
    note = {"title": "할 일 1건 · 막힘 1", "body": " — ".join(t for _, t in parts), "parts": parts, "prio": 3,
            "seq": wpsend.STATUS_TAG}
    n = wpsend.build(note)["notification"]
    assert n["body"] == "#1 막힘 — 확인할 것 1건: " + "가" * 900
    small = dict(note, parts=parts[:1] + parts[3:], body="#1 막힘 — 본 할 일 2건 남음 — 확인 12:00")
    assert wpsend.build(small)["notification"]["body"] == small["body"]


def test_record_event_close(monkeypatch, tmp_path):
    p = tmp_path / "ev.log"
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(p))
    now = datetime.datetime.now().replace(microsecond=0)
    old = now - datetime.timedelta(days=retract.WINDOW_DAYS + 1)
    assert wpsend.record_event({"type": ["close"], "tag": ["n5"]}, now=now)
    assert wpsend.record_event({"type": ["click"], "tag": ["n6"]}, now=now)
    assert wpsend.record_event({"type": ["push"], "tag": ["n7"]}, now=now)
    assert wpsend.record_event({"type": ["close"], "tag": [wpsend.STATUS_TAG]}, now=now)
    assert wpsend.record_event({"type": ["close"], "tag": ["n8"]}, now=old)
    assert set(wpsend.dismissed(now)) == {"n5", "n6"}


def test_dismissed_returns_latest_time(monkeypatch, tmp_path):
    """같은 표지를 여러 번 치웠으면 가장 늦은 때를 돌려준다 — `wd.dec.<이슈>` 표지도 받는다."""
    p = tmp_path / "ev.log"
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(p))
    now = datetime.datetime.now().replace(microsecond=0)
    t1, t2 = now - datetime.timedelta(minutes=30), now - datetime.timedelta(minutes=10)
    assert wpsend.record_event({"type": ["click"], "tag": ["n5"]}, now=t2)
    assert wpsend.record_event({"type": ["close"], "tag": ["n5"]}, now=t1)
    assert wpsend.record_event({"type": ["click"], "tag": ["wd.dec.77"]}, now=t1)
    assert wpsend.record_event({"type": ["click"], "tag": ["wd.dec.x"]}, now=t1)
    assert wpsend.dismissed(now) == {"n5": t2.isoformat(timespec="seconds"), "wd.dec.77": t1.isoformat(timespec="seconds")}


def test_dismissed_prefers_the_phone_time(monkeypatch, tmp_path):
    """폰이 겪은 때(`phoneAt`)가 있으면 받은 때(`at`)보다 그것을 쓴다 — 기록이 밀려 오면 `at` 은 한참 늦다."""
    p = tmp_path / "ev.log"
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(p))
    now = datetime.datetime.now().replace(microsecond=0)
    phone, got = now - datetime.timedelta(minutes=40), now - datetime.timedelta(minutes=5)
    p.write_text(json.dumps({"type": "close", "tag": "wd.dec.77", "at": got.isoformat(timespec="seconds"),
                             "phoneAt": phone.isoformat(timespec="seconds")}) + "\n"
                 + json.dumps({"type": "close", "tag": "n5", "at": got.isoformat(timespec="seconds")}) + "\n", encoding="utf-8")
    assert wpsend.dismissed(now) == {"wd.dec.77": phone.isoformat(timespec="seconds"), "n5": got.isoformat(timespec="seconds")}


def test_push_card_quiet_tail_when_tick_skips_the_window(monkeypatch, tmp_path):
    """타이머가 밀려 조용시간 앞 5분 창을 건너뛰어도(21:54 → 22:01) 조용시간 첫 tick 이 꼬리 카드를 한 번 쓴다(판단 11)."""
    _quiet()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=_today(21, 54))
        assert _sends(f)[-1]["notification"]["body"] == "확인 21:54"
        assert wpsend.push_card(now=_today(22, 1)) is True
        assert _sends(f)[-1]["notification"]["body"] == "확인 22:01 · 조용시간 — 07:30 에 다시 센다"
        assert wpsend.push_card(now=_today(22, 6)) is False         # 꼬리 카드가 이미 섰다 — 글이 바뀔 때만
        assert len(_sends(f)) == 2


def test_card_links_follow_outside_mode(monkeypatch, tmp_path):
    """사외 링크 모드면 카드 주소와 「알림함」 단추도 사외 주소다 — 낱장이 `_dispatch` 에서 받는 것과 같은 바꾸기."""
    import config
    out = "https://out.example/watchdog/c/alice"
    monkeypatch.setattr(notify, "_outside_pair", lambda: (config.OPS_SVC_BASE, out))
    nid = _row("perm_ask", "권한 요청: a", dedup="perm_ask:1")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        n = _sends(f)[-1]["notification"]
    assert n["url"] == f"{out}/notifications?wdc=new&wdn=1#n{nid}"
    assert [a["url"] for a in n["actions"]] == [out + "/notifications"]


def test_unknown_card_in_quiet_goes_out_once(monkeypatch, tmp_path):
    """조용시간 안에서 셈이 계속 실패하면 못 셈 카드는 한 번만 — tick 마다 다시 쓰지 않는다. 셈이 돌아오면 꼬리 카드를 쓴다."""
    _quiet()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        real = wpcard.count
        monkeypatch.setattr(wpcard, "count", lambda *a, **kw: None)
        assert wpsend.push_card(now=_today(23, 0)) is True
        assert _sends(f)[-1]["notification"]["title"] == "할 일 수 확인 못 함"
        assert wpsend.push_card(now=_today(23, 5)) is False
        assert wpsend.push_card(now=_today(23, 10)) is False
        assert len(_sends(f)) == 1
        monkeypatch.setattr(wpcard, "count", real)
        assert wpsend.push_card(now=_today(23, 15)) is True
        assert _sends(f)[-1]["notification"]["body"] == "확인 23:15 · 조용시간 — 07:30 에 다시 센다"
        assert _card_state(tmp_path)["last_quiet"] == "1"
        assert wpsend.push_card(now=_today(23, 20)) is False


# ── 모든 알림은 제 낱장(이슈 #20415) ──

def _clock(monkeypatch, t):
    """`wpsend._now_dt()` 의 지금을 `t` 로 — 시각을 준 호출은 그대로 읽는다."""
    monkeypatch.setattr(wpsend, "_now_dt", lambda now=None: _REAL_NOW(t if now is None else now))


_REAL_NOW = wpsend._now_dt


def test_acct_card_is_its_own_sheet_and_rings_only_for_acct_limit(monkeypatch, tmp_path):
    """한도 알림 카드(이슈 #20290) — 표지 `wd.acct` 는 갈래가 확인할 것·소식이어도 맨 위 카드에 접지 않고 제 낱장을 고쳐 쓴다.
    소리 차례(`acct_limit` + 소리 표지 `wd.sound`)만 주소 쿼리 `wds=1`(서비스 워커가 소리와 renotify 를 켠다), 조각 앞에 끼운다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="acct_limit", title="모든 계정 한도 — 00:00 에 관제소가 깨운다", prio=4,
                                      url=f"{BASE}/issues#wf-g-lim", seq="n8", cls="check", slot="wd.acct",
                                      tags=["wd.sound"]))
        assert wpsend.send_note(_note(kind="limit_wake", title="계정 한도 — 곧 다른 계정으로 이어 간다", prio=3,
                                      url=f"{BASE}/issues#wf-g-lim", seq="n9", cls="info", slot="wd.acct"))
        sent = _sends(f)
    assert [s["notification"]["tag"] for s in sent] == ["wd.acct", "wd.acct"]
    assert sent[0]["notification"]["url"] == f"{BASE}/issues?wds=1#wf-g-lim"
    assert sent[1]["notification"]["url"] == f"{BASE}/issues#wf-g-lim"
    assert not sent[0]["notification"]["title"].startswith("할 일 · ")


def test_acct_card_silent_acct_limit_and_switch_fail(monkeypatch, tmp_path):
    """리뷰 I4 — 울린 판의 조용한 고쳐 쓰기는 소리 표지 없는 `acct_limit`: 제 낱장을 갈아 끼우되 `wds=1` 이 없다(서비스 워커가
    조용히 띄운다, `test_webpush_sw.test_acct_card_sounds_and_renotifies_only_with_wds`). 판 없이 플러그인이 낸 자동 전환 실패
    `acct_switch_fail` 은 요구라 늘 울린다."""
    import notify
    assert wpsend.ACCT_SOUND_TAG == notify.ACCT_SOUND_TAG
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="acct_limit", title="계정 한도 — 1개 다시 돎", prio=3, tags=[],
                                      url=f"{BASE}/issues#wf-g-lim", seq="n10", cls="todo", slot="wd.acct"))
        assert wpsend.send_note(_note(kind="acct_switch_fail", title="자동 전환 실패", prio=4, tags=[],
                                      url=f"{BASE}/infra/claude", seq="n11", cls="todo", slot="wd.acct"))
        sent = _sends(f)
    assert [s["notification"]["tag"] for s in sent] == ["wd.acct", "wd.acct"]
    assert sent[0]["notification"]["url"] == f"{BASE}/issues#wf-g-lim"
    assert sent[1]["notification"]["url"] == f"{BASE}/infra/claude?wds=1"


def test_shaped_note_keeps_title_and_flattens_second_line(monkeypatch, tmp_path):
    """꼴이 손질된 note(`shaped`)는 그림 글자 떼기·「할 일 · 」 머리 없이 제목 그대로, 둘째 줄은 서버 규칙대로 공백으로 펴 싣는다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        note = _note(kind="blocked", title="이상 · x", body="요지\n→ 머지 요청", prio=3, seq="n5", cls="todo",
                     slot="n5", shaped=True)
        assert wpsend.send_note(note) is True
        n = _sends(f)[-1]
    assert n["notification"]["title"] == "이상 · x"
    assert n["notification"]["body"] == "요지 → 머지 요청"


def test_db_alarm_reaches_the_server_with_a_broken_db(monkeypatch, tmp_path):
    """DB 가 깨졌다는 알림은 그 DB 없이 나가야 한다(이슈 #1837) — 원장·카드가 다 못 읽혀도 서버에 닿는다."""
    import notify
    import tracker
    path = tmp_path / "t.db"
    path.write_bytes(b"not a database at all" * 400)
    monkeypatch.setattr(tracker, "DB_PATH", str(path))
    for k in ("QUEUE", "CARD", "EVENTS"):
        monkeypatch.setenv("WATCHDOG_WEBPUSH_" + k, str(tmp_path / k))
    got = []
    monkeypatch.setattr(wpsend, "send", lambda note, c=None, extra_close=(): got.append(note) or {
        "ok": True, "status": 200, "code": "", "eventId": "e", "candidateCount": 1})
    monkeypatch.setattr(notify, "_dispatch", lambda note: wpsend.send_note(note))
    assert notify.emit_detail("watch_fail", "🔴 관제소 DB 깨짐", body="file is not a database", prio=5) == (True, "")
    assert len(got) == 1 and got[0]["urgency"] == "high"

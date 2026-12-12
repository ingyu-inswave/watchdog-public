"""웹 푸시 발송처(이슈 #2406 W3) — note → 서버 몸통의 꼴, 반환값, 관측 로그."""
import datetime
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
    assert sent["url"].endswith("/") and sent["url"].startswith(("http://", "https://"))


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
        assert sent() == f"{BASE}/"
        conn = tracker.connect()
        try:
            for k, v in (("relay.enabled", "1"), ("relay.owner_login", "Alice")):
                tracker.setting_set(conn, k, v)
        finally:
            conn.close()
        assert sent() == "https://h.example/watchdog/c/alice/"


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
    """주소 없이 낸 답은 대화 화면을 연다(판단 23) — 사내·접두·사외 주소 모두. 다른 발송처가 받는 주소는 이슈 화면 그대로다."""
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
            assert n["tag"] == "wd.talk.7" and n["url"] == want + "/issues/7/talk"
            assert other["url"] == want + "/issues/7"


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


def test_send_note_info_sends_card_not_sheet(monkeypatch, tmp_path):
    nid = _row("other", "📝 회의록 정리 끝", sent=0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.send_note(_note(kind="other", title="📝 회의록 정리 끝", prio=3, seq=f"n{nid}", cls="info",
                                      slot=f"i{nid}")) is True
        sent = _sends(f)
    assert len(sent) == 1
    n = sent[0]["notification"]
    assert n["tag"] == wpsend.STATUS_TAG and not n["title"].startswith("할 일 · ")
    assert "소식 1건: 회의록 정리 끝" in n["body"]          # 낱장 대신 카드가 그 행을 접힌 줄로 싣는다
    assert sent[0]["urgency"] == "normal"


def test_info_row_through_dispatch_is_marked_sent_and_stays_on_the_card(monkeypatch, tmp_path):
    """끝에서 끝 — `_dispatch` 를 지나 카드로 나간 소식 행은 원장 sent=1 이 되고, 다음 카드도 그 행을 원장에서 읽어 싣는다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
        monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "webpush")
        monkeypatch.setitem(notify._SINKS, "webpush", wpsend.send_note)
        _quiet("00:00", "00:00")          # 조용시간 없음 — 시험이 밤에 돌아도 게이트에 안 막히게
        now = datetime.datetime.now().replace(microsecond=0)
        pushed, gate = notify.emit_detail("other", "회의록 정리 끝", now=(now - datetime.timedelta(minutes=1)).isoformat())
        assert (pushed, gate) == (True, "")
        conn = tracker.connect()
        try:
            row = conn.execute("SELECT sent FROM notification WHERE title='회의록 정리 끝'").fetchone()
        finally:
            conn.close()
        assert row["sent"] == 1
        assert "소식 1건: 회의록 정리 끝" in _sends(f)[-1]["notification"]["body"]
        assert wpsend.push_card(force=True, now=now) is True
        assert "소식 1건: 회의록 정리 끝" in _sends(f)[-1]["notification"]["body"]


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
    _row("perm_ask", "권한 요청: a", dedup="perm_ask:1")
    _row("perm_ask", "권한 요청: b", dedup="perm_ask:2")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        b = _sends(f)[-1]
    assert b["notification"]["url"].endswith("/?wdc=new&wdn=2")
    assert b["notification"]["tag"] == wpsend.STATUS_TAG and b["urgency"] == "normal"
    assert "actions" not in b["notification"]
    assert _card_state(tmp_path)["last_state"] == "new"


def test_card_fold_has_notifications_button(monkeypatch, tmp_path):
    _row("perm_ask", "권한 요청: a", dedup="perm_ask:1")
    _row("other", "회의록 정리 끝")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        n = _sends(f)[-1]["notification"]
    assert [(a["title"], a["url"].rsplit("/", 1)[-1]) for a in n["actions"]] == [("알림 화면 열기", "notifications")]


def test_card_unknown_keeps_last_count_time(monkeypatch, tmp_path):
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(now=t)
        monkeypatch.setattr(wpcard, "count", lambda *a, **kw: None)
        assert wpsend.push_card(now=t + datetime.timedelta(minutes=5))
        n = _sends(f)[-1]["notification"]
    assert n["title"] == "할 일 수 확인 못 함" and n["url"].endswith("/?wdc=unknown&wdn=0")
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
    assert wpsend.dismissed(now) == {"n5", "n6"}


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
    """사외 링크 모드면 카드 주소와 「알림 화면 열기」 단추도 사외 주소다 — 낱장이 `_dispatch` 에서 받는 것과 같은 바꾸기."""
    import config
    out = "https://out.example/watchdog/c/alice"
    monkeypatch.setattr(notify, "_outside_pair", lambda: (config.OPS_SVC_BASE, out))
    _row("perm_ask", "권한 요청: a", dedup="perm_ask:1")
    _row("other", "회의록 정리 끝")
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        assert wpsend.push_card(force=True)
        n = _sends(f)[-1]["notification"]
    assert n["url"] == out + "/?wdc=new&wdn=1"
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


# ── 결정·권한 요청 묶기(이슈 #20176) ──

def _decision(iid, created):
    conn = tracker.connect()
    try:
        seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
        conn.execute("INSERT INTO issue_decision(issue_id,seq,title,created) VALUES(?,?,?,?)",
                     (iid, seq, "고를 것", created.isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()


def _bundled(kind, iid, at, dedup=""):
    """원장 행(아직 안 나간)과 그 note — `_dispatch` 가 발송처에 넘기는 꼴."""
    nid = _row(kind, f"{kind} {iid}", at=at.isoformat(), sent=0, issue_id=iid, dedup=dedup)
    return nid, _note(kind=kind, title=f"{kind} {iid}", prio=4, seq=f"n{nid}", cls="todo", slot=f"n{nid}", issue_id=iid)


def _mark_sent(nid):
    conn = tracker.connect()
    try:
        conn.execute("UPDATE notification SET sent=1 WHERE id=?", (nid,))
        conn.commit()
    finally:
        conn.close()


def _clock(monkeypatch, t):
    """`wpsend._now_dt()` 의 지금을 `t` 로 — 시각을 준 호출은 그대로 읽는다."""
    monkeypatch.setattr(wpsend, "_now_dt", lambda now=None: _REAL_NOW(t if now is None else now))


_REAL_NOW = wpsend._now_dt


def _rings(body):
    return "wds=1" in body["notification"]["url"]


def test_decision_goes_to_the_card_not_a_sheet_and_rings_once_per_gap(monkeypatch, tmp_path):
    """결정은 낱장 없이 맨 위 카드만 바꾼다. 첫 결정은 울리고, 간격 안의 둘째는 소리 없이 숫자만 바뀌며 간격 뒤 tick 이 한 번 울린다."""
    _quiet("00:00", "00:00")
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        _clock(monkeypatch, t)
        _decision(501, t)
        nid, note = _bundled("decision", 501, t)
        assert wpsend.send_note(note) is True
        _mark_sent(nid)
        b = _sends(f)[-1]
        assert b["notification"]["tag"] == wpsend.STATUS_TAG and _rings(b) and b["urgency"] == "high"
        assert b["notification"]["title"].startswith("할 일 1건 · 결정 1")
        t2 = t + datetime.timedelta(minutes=5)
        _clock(monkeypatch, t2)
        _decision(502, t2)
        nid2, note2 = _bundled("decision", 502, t2)
        assert wpsend.send_note(note2) is True
        b = _sends(f)[-1]
        assert b["notification"]["tag"] == wpsend.STATUS_TAG and not _rings(b) and b["urgency"] == "normal"
        assert b["notification"]["title"].startswith("할 일 2건 · 결정 2")
        assert _card_state(tmp_path)["ring_due"] == "1"
        n = len(_sends(f))
        _clock(monkeypatch, t + datetime.timedelta(minutes=10))
        wpsend.flush()                                   # 간격 안 tick — 울리지 않는다
        assert all(not _rings(x) for x in _sends(f)[n:])
        _clock(monkeypatch, t + datetime.timedelta(minutes=16))
        wpsend.flush()                                   # 간격 뒤 tick — 한 번 울린다
        assert _rings(_sends(f)[-1])
        assert _card_state(tmp_path)["ring_due"] == ""
        n = len(_sends(f))
        _clock(monkeypatch, t + datetime.timedelta(minutes=40))
        wpsend.flush()                                   # 더 울릴 것이 없다
        assert all(not _rings(x) for x in _sends(f)[n:])
    assert all(x["notification"]["tag"] == wpsend.STATUS_TAG for x in _sends(f))      # 낱장은 한 장도 없다


def test_perm_ask_rings_at_once_and_is_counted_before_it_is_marked_sent(monkeypatch, tmp_path):
    """권한 요청은 간격 없이 바로 울린다. 아직 sent=0 인 그 행도 카드가 센다."""
    _quiet("00:00", "00:00")
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        _clock(monkeypatch, t)
        nid, note = _bundled("perm_ask", 601, t, dedup="perm_ask:1")
        assert wpsend.send_note(note) is True
        _mark_sent(nid)
        t2 = t + datetime.timedelta(minutes=2)
        _clock(monkeypatch, t2)
        _, note2 = _bundled("perm_ask", 602, t2, dedup="perm_ask:2")
        assert wpsend.send_note(note2) is True
        b = _sends(f)[-1]
    assert _rings(b) and b["notification"]["title"].startswith("할 일 2건 · 권한 요청 2")
    assert _card_state(tmp_path)["ring_due"] == ""


def test_seen_console_drops_the_pending_ring(monkeypatch, tmp_path):
    """간격 안에 와서 못 울린 결정이 있어도 사람이 관제소를 보면 간격 뒤에 울리지 않는다."""
    _quiet("00:00", "00:00")
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        for i, m in ((701, 0), (702, 3)):
            ti = t + datetime.timedelta(minutes=m)
            _clock(monkeypatch, ti)
            _decision(i, ti)
            nid, note = _bundled("decision", i, ti)
            assert wpsend.send_note(note)
            _mark_sent(nid)
        assert _card_state(tmp_path)["ring_due"] == "1"
        wpsend.mark_seen(now=t + datetime.timedelta(minutes=5))
        assert _card_state(tmp_path)["ring_due"] == ""
        n = len(_sends(f))
        _clock(monkeypatch, t + datetime.timedelta(minutes=20))
        wpsend.flush()
        assert all(not _rings(x) for x in _sends(f)[n:])


def test_first_bundled_card_closes_old_sheets_once(monkeypatch, tmp_path):
    """묶기 전에 나간 결정·권한 요청 낱장은 처음 묶어 보내는 카드가 거둔다. 다음 카드는 다시 싣지 않는다. 다른 할 일 낱장은 그대로."""
    _quiet("00:00", "00:00")
    t = _today(12, 0)
    hour_ago = (t - datetime.timedelta(hours=1)).isoformat()
    old_d = _row("decision", "옛 결정", at=hour_ago, issue_id=801)
    old_p = _row("perm_ask", "옛 권한", at=hour_ago, dedup="perm_ask:9")
    old_b = _row("blocked", "막힘", at=hour_ago, issue_id=802)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = OK
        _clock(monkeypatch, t)
        _decision(803, t)
        nid, note = _bundled("decision", 803, t)
        assert wpsend.send_note(note)
        _mark_sent(nid)
        first = _sends(f)[-1].get("closeTags") or []
        t2 = t + datetime.timedelta(minutes=1)
        _clock(monkeypatch, t2)
        _decision(804, t2)
        _, note2 = _bundled("decision", 804, t2)
        assert wpsend.send_note(note2)
        second = _sends(f)[-1].get("closeTags") or []
    assert set(first) == {f"n{old_d}", f"n{old_p}"} and f"n{old_b}" not in first
    assert f"n{nid}" not in second and f"n{old_d}" not in second


def test_bundled_card_failure_returns_false(monkeypatch, tmp_path):
    """카드가 안 나가면 False — 원장 행이 sent=1 이 안 된다. 묶기 전 낱장 거두기도 다음 카드로 미룬다."""
    t = _today(12, 0)
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (500, {"code": "X"})
        _clock(monkeypatch, t)
        _decision(901, t)
        _, note = _bundled("decision", 901, t)
        assert wpsend.send_note(note) is False
    assert not (tmp_path / "webpush-card.json").exists() or _card_state(tmp_path).get("bundle_from", "") == ""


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

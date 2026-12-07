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
        assert s["body"]["notification"]["tag"] == "n123"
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

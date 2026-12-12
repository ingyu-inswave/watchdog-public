"""사본 콘솔(`tests/live/flow_copy_console.py`)은 실제 웹 푸시 서버로 보내지 않고 라이브 카드 상태 파일도 만지지 않는다(이슈 #20132).

`notify.emit` 을 막아도 맨 위 카드(`wpsend.push_card`)는 본 때와 쓸기 끝에서 바로 나간다. 사본의 건수로 지은 카드가 폰에 섰다.
`console.py` 를 사본 DB 로 바로 띄운 콘솔도 같다(이슈 #20140) — 그쪽은 플러그인이 DB 자리로 가른다."""
import json
import os
import subprocess
import sys
import urllib.request

import pytest
import teamapi
import tracker
import wpapi
import wpfake
import wppage
import wpsend

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(os.path.dirname(_PLUGIN))
_COPY_CONSOLE = os.path.join(_ROOT, "tests", "live", "flow_copy_console.py")

_RUN = """
import json, os, runpy, sys, types
root, plugin, db = sys.argv[1:4]
def main():
    sys.path.insert(0, plugin)
    import wpapi, wpsend
    wpapi.send = lambda *a, **k: sys.exit("보냈다")
    wpsend.mark_seen()
    wpsend.flush()
    print(json.dumps({"on": wpsend._configured(),
                      "env": {k: os.environ.get("WATCHDOG_WEBPUSH_" + k) for k in ("CARD", "QUEUE", "EVENTS")}}))
sys.modules["console"] = types.SimpleNamespace(main=main)
sys.argv = ["flow_copy_console.py", "8399", db]
runpy.run_path(os.path.join(root, "tests", "live", "flow_copy_console.py"), run_name="__main__")
"""


# 발행 트리는 tests/live 를 싣지 않는다 — 사본 콘솔이 없으면 이 시험은 뜻이 없다(이슈 #2379·#20175). 나머지 셋은 발행본에서도 돈다
@pytest.mark.skipif(not os.path.exists(_COPY_CONSOLE), reason="tests/live/flow_copy_console.py 없음(발행 트리)")
def test_copy_console_neither_sends_nor_touches_live_state(tmp_path):
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "webpush-token").write_text("fake-webpush-token-for-tests")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_WEBPUSH_", "COPY_"))}
    env.update(HOME=str(home), COPY_RUN_ROOT=str(tmp_path / "run"), WATCHDOG_WEBPUSH_SERVER="http://192.0.2.1/push",
               WATCHDOG_WEBPUSH_EDGE_APP_ID="a", WATCHDOG_WEBPUSH_WEB_APP_ID="w")
    p = subprocess.run([sys.executable, "-c", _RUN, _ROOT, _PLUGIN, str(tmp_path / "copy.db")],
                       capture_output=True, text=True, timeout=60, env=env, cwd=_ROOT)
    assert p.returncode == 0, p.stderr
    o = json.loads(p.stdout.strip().splitlines()[-1])
    assert o["on"] is False
    assert all(v and v.startswith(str(tmp_path / "run")) for v in o["env"].values()), o
    assert not [n for n in os.listdir(home / ".watchdog") if n.startswith("webpush-") and n != "webpush-token"]


@pytest.fixture
def outside(monkeypatch, tmp_path):
    """루프백이 아닌 서버 주소로 나가는 요청을 가짜 서버가 프록시로 받아 센다. 상태 파일은 env 없이 운영 자리(`home`)를 가리킨다."""
    home = tmp_path / "live"
    home.mkdir()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, "http://192.0.2.1/push")
        proxy = urllib.request.ProxyHandler({"http": f.url.rsplit("/", 1)[0]})
        monkeypatch.setattr(wpapi, "_OPENER", urllib.request.build_opener(proxy, wpapi._NoRedirect()))
        for key, attr, name in (("CARD", "CARD_PATH", "webpush-card.json"), ("QUEUE", "QUEUE_PATH", "webpush-close.json"),
                                ("EVENTS", "EVENTS_PATH", "webpush-events.log")):
            monkeypatch.delenv("WATCHDOG_WEBPUSH_" + key)
            monkeypatch.setattr(wpsend, attr, str(home / name))
        (home / "webpush-card.json").write_text(json.dumps({"last_state": "new", "talk": {"wd.talk.7": "2026-12-09T09:00:00"}}))
        (home / "webpush-close.json").write_text('["n1"]')
        f.answers.update({("POST", "/send"): (200, {"eventId": "1", "candidateCount": 1}),
                          ("GET", "/vapid-key"): (200, {"publicKey": "k"}),
                          ("PUT", "/subscriptions"): (200, {"created": True}), ("DELETE", "/subscriptions"): (204, None)})
        f.home = home
        yield f


def _live_files(f):
    return {p.name: p.read_text() for p in f.home.iterdir()}


def _everything():
    """웹 푸시 서버를 부르거나 상태 파일을 쓰는 길을 모두 한 번씩."""
    sub = json.dumps({"endpoint": "https://push.example/x", "keys": {"p256dh": "a", "auth": "b"}})
    wpsend.mark_seen(talk="7")
    wpsend.flush()
    sent = [wpsend.send_note({"title": "t", "body": "b", "seq": s, "slot": s, "cls": c, "prio": 3})
            for s, c in (("n5", "todo"), ("wd.talk.9", "reply"), ("n6", "info"), ("n7", None))]
    cleared = wpsend.clear("n9")
    wpsend.record_event({"type": ["click"], "tag": ["n1"]})
    wppage.key("/webpush/key", {})
    wppage.subscribe("/webpush/subscribe", {"device": ["abcd1234"], "sub": [sub]})
    wppage.test("/webpush/test", {})
    wppage.unsubscribe("/webpush/unsubscribe", {"device": ["abcd1234"]})
    return sent, cleared


def test_copy_db_never_calls_the_server_nor_writes_live_state(outside):
    before = _live_files(outside)
    sent, cleared = _everything()
    assert outside.seen == []
    assert sent == [False] * 4 and cleared is True           # 안 나간 알림은 「보냈다」가 아니고, 거둘 것은 없다(`clear`)
    assert _live_files(outside) == before
    assert os.path.exists(tracker.DB_PATH + ".webpush-events.log")       # 관측은 사본 DB 옆에 남는다
    assert "사본 DB" in wppage.page("/webpush", {})[1]


def test_live_db_still_sends_and_writes_live_state(outside, monkeypatch):
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)
    sent, cleared = _everything()
    assert sent == [True] * 4 and cleared is True
    assert {(r["method"], r["path"]) for r in outside.seen} == set(outside.answers)
    assert json.loads(_live_files(outside)["webpush-card.json"])["seen_at"]
    assert '"n1"' in _live_files(outside)["webpush-events.log"]
    assert not os.path.exists(tracker.DB_PATH + ".webpush-events.log")
    assert "사본 DB" not in wppage.page("/webpush", {})[1]


def test_copy_db_with_loopback_server_sends_but_keeps_its_own_state(outside, monkeypatch):
    """시험 서버(루프백)로는 사본도 보낸다(`teamapi.is_copy` 와 같은 잣대). 그래도 운영 자리 상태 파일은 안 쓴다."""
    monkeypatch.setenv("WATCHDOG_WEBPUSH_SERVER", outside.url)
    before = _live_files(outside)
    sent, _ = _everything()
    assert sent == [True] * 4 and outside.seen
    assert _live_files(outside) == before
    with open(tracker.DB_PATH + ".webpush-card.json", encoding="utf-8") as f:
        assert json.load(f)["seen_at"]

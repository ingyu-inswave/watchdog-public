"""알림 링크 사외 주소 바꾸기(이슈 #2294 판 F 작업 9) — `notify.outside_note` 와 `_dispatch` 의 한 자리."""
import json
import os
import subprocess
import sys

import pytest

import defaults
import notify
import relay_client
import teamapi
import tracker
from helpers import _REAL_DISPATCH

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B, O = "https://tower:8097", "https://h/watchdog/c/alice"
TEAM = "https://h/watchdog"


@pytest.fixture
def conn():
    """콘솔 DB(테스트마다 임시 — 루트 conftest 가 `tracker.DB_PATH` 를 돌린다)를 여는 명시 fixture."""
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _set(conn, **kv):
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)


def _note():
    return {"kind": "done", "title": "t", "url": B + "/issues/12",
            "actions": [{"action": "view", "label": "열기", "url": B + "/merge"},
                        {"action": "http", "label": "재시작", "url": B + "/op?name=x",
                         "headers": {"X-Watchdog-Token": "t"}}]}


def _dispatch_sent(monkeypatch, note):
    """진짜 `_dispatch` 로 보내고 발송처가 받은 note 를 돌려준다."""
    got = []
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "_SINKS", {"cap": lambda n: got.append(n) or True})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "cap")
    monkeypatch.setattr(notify.config, "OPS_SVC_BASE", B)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    assert notify._dispatch(note) is True
    assert len(got) == 1
    return got[0]


def test_outside_note_rewrites_url_and_view_only():
    n = {"url": B + "/issues/12", "actions": [{"action": "view", "url": B + "/merge"},
         {"action": "http", "url": B + "/op?name=x", "headers": {"X-Watchdog-Token": "t"}},
         {"action": "view", "url": "https://github.com/x"}]}
    got = notify.outside_note(n, base=B, outside=O)
    assert got["url"] == O + "/issues/12"
    assert [a["url"] for a in got["actions"]] == [O + "/merge", B + "/op?name=x", "https://github.com/x"]
    assert got["actions"][1]["headers"] == {"X-Watchdog-Token": "t"}
    assert n["url"] == B + "/issues/12" and n["actions"][0]["url"] == B + "/merge"   # 원본은 그대로(사본을 낸다)


def test_prefix_boundary():
    """`base` 와 글자만 이어지는 다른 주소(포트 80970)는 바꾸지 않는다. 정확히 `base` 와 `?`·`#` 꼴은 바꾼다."""
    n = {"url": B + "0/x", "actions": [{"action": "view", "url": B + "0"}]}
    got = notify.outside_note(n, base=B, outside=O)
    assert got["url"] == B + "0/x" and got["actions"][0]["url"] == B + "0"
    for u in (B, B + "/", B + "?a=1", B + "#h", B + "/x?y=1#z"):
        assert notify.outside_note({"url": u}, base=B, outside=O)["url"] == O + u[len(B):], u
    assert notify.outside_note({"url": ""}, base=B, outside=O) == {"url": ""}
    assert notify.outside_note({"title": "t"}, base=B, outside=O) == {"title": "t"}
    assert notify.outside_note({"url": B + "/a", "actions": None}, base=B + "/", outside=O + "/")["url"] == O + "/a"


def test_outside_note_local_port_goes_offsite(https_console_base):
    """이 머신 포트(관제소 호스트의 다른 포트)는 `<사외>/offsite/<스킴>/<호스트:포트>/…` 로 — url 과 view 단추만, http 단추는
    그대로(이슈 #20059 판 3, 설계 4.3). 관제소 주소 아래는 지금처럼 `<사외>/…`."""
    base = https_console_base
    app = "http://192.0.2.8:8104"
    n = {"url": app + "/a", "actions": [{"action": "view", "url": app + "/b"}, {"action": "http", "url": app + "/c"},
                                        {"action": "view", "url": base + "/issues/3"}]}
    got = notify.outside_note(n, base=base, outside=O)
    assert got["url"] == O + "/offsite/http/192.0.2.8:8104/a"
    assert [a["url"] for a in got["actions"]] == [O + "/offsite/http/192.0.2.8:8104/b", app + "/c", O + "/issues/3"]
    # 관제소 포트·판정 밖 호스트는 새 꼴로 가지 않는다
    for keep in ("http://other.example:8104/x", "https://192.0.2.8:80971/x"):
        assert notify.outside_note({"url": keep}, base=base, outside=O)["url"] == keep


def test_direct_or_switch_off_unchanged(monkeypatch, conn):
    for kv in ({},                                                                       # 아무것도 안 만짐
               {"relay.links": "direct", "relay.enabled": "1", "relay.owner_login": "Alice"},
               {"relay.links": "outside", "relay.enabled": "0", "relay.owner_login": "Alice"},
               {"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": ""}):   # 주인이 비면 사외 주소가 안 선다
        for k in ("relay.links", "relay.enabled", "relay.owner_login"):
            tracker.setting_set(conn, k, "")
        _set(conn, **kv)
        sent = _dispatch_sent(monkeypatch, _note())
        assert sent == _note(), kv


def test_outside_when_on_and_switch_on(monkeypatch, conn):
    _set(conn, **{"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": "Alice"})
    note = _note()
    sent = _dispatch_sent(monkeypatch, note)
    assert sent["url"] == TEAM + "/c/alice/issues/12"
    assert sent["actions"][0]["url"] == TEAM + "/c/alice/merge"
    assert sent["actions"][1]["url"] == B + "/op?name=x"
    assert note == _note(), "호출자의 note 는 그대로여야 한다(실패 사유 키만 거기 적는다)"


def test_failure_reason_lands_on_callers_note(monkeypatch, conn):
    _set(conn, **{"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": "alice"})
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "_SINKS", {"cap": lambda n: False})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "cap")
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    note = _note()
    assert notify._dispatch(note) is False
    assert note.get(notify.ERR_KEY), "사본이 아니라 호출자의 note 에 사유가 적혀야 한다"


def test_outside_in_other_process(tmp_path):
    """별도 프로세스(`bin/notify`·batch 꼴)가 같은 DB·사이트 설정만 보고 같은 사외 주소를 낸다 — 스레드 메모리에 기대지 않는다."""
    db = str(tmp_path / "t.db")
    site = tmp_path / "site.toml"
    site.write_text(f'[team]\nurl = "{TEAM}"\n')
    c = tracker.connect(db)
    try:
        _set(c, **{"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": "Alice"})
    finally:
        c.close()
    code = ("import json, notify\n"
            "got = []\n"
            "notify._SINKS['cap'] = lambda n: got.append(n) or True\n"
            "notify._dispatch({'kind': 'done', 'title': 't', 'url': 'https://tower:8097/issues/12',"
            " 'actions': [{'action': 'view', 'url': 'https://tower:8097/merge'}]})\n"
            "print(json.dumps(got))\n")
    env = dict(os.environ, WATCHDOG_TRACKER_DB=db, WATCHDOG_SITE=str(site), WATCHDOG_OPS=B,
               WATCHDOG_NOTIFY_SINKS="cap", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], cwd=WD, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got[0]["url"] == TEAM + "/c/alice/issues/12"
    assert got[0]["actions"][0]["url"] == TEAM + "/c/alice/merge"


def test_relay_links_spec():
    assert notify.LINKS_KEY == "relay.links"
    s = defaults.spec("relay.links")
    assert [v for v, _l in s.options] == ["direct", "outside"] and s.default == "direct"
    assert defaults.factory()["relay.links"] == "direct"
    assert defaults.accepts("relay.links", "outside") and not defaults.accepts("relay.links", "both")
    names = set(defaults.keys())
    assert relay_client.K_ENABLED not in names and relay_client.K_OWNER not in names


def test_outside_links_is_the_dispatch_rewrite(monkeypatch, conn):
    """`outside_links` — `_dispatch` 와 같은 바꾸기를 발송처가 스스로 짓는 note(웹 푸시 맨 위 카드)에도. 꺼져 있으면 그대로."""
    monkeypatch.setattr(notify.config, "OPS_SVC_BASE", B)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    assert notify.outside_links(_note()) == _note()
    _set(conn, **{"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": "Alice"})
    note = _note()
    got = notify.outside_links(note)
    assert got["url"] == TEAM + "/c/alice/issues/12" and got["actions"][0]["url"] == TEAM + "/c/alice/merge"
    assert note == _note()


def test_outside_pair_opens_settings_once(monkeypatch, conn):
    """알림 한 건이 콘솔 DB 를 한 번만 연다(이슈 #20014) — 예전엔 링크 키·스위치·주인을 따로 세 번 열었다."""
    import sqlite3
    _set(conn, **{"relay.links": "outside", "relay.enabled": "1", "relay.owner_login": "Alice"})
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    opens, real = [], sqlite3.connect

    def counting(*a, **k):
        opens.append(a[0] if a else k.get("database"))
        return real(*a, **k)
    monkeypatch.setattr(sqlite3, "connect", counting)
    assert notify._outside_pair()[1] == TEAM + "/c/alice"
    assert len(opens) == 1, opens


def test_switch_value_judged_by_public_function():
    """스위치 켜짐 판정은 공개 함수 하나다 — `notify` 가 `relay_client` 의 사설 이름을 읽지 않는다(이슈 #20014)."""
    assert [relay_client.is_on(v) for v in ("1", " On ", "yes", "TRUE")] == [True] * 4
    assert [relay_client.is_on(v) for v in ("", "0", "off", None)] == [False] * 4
    with open(os.path.join(WD, "notify.py"), encoding="utf-8") as f:
        assert "relay_client._" not in f.read()
    assert relay_client.K_ENABLED == notify.RELAY_ENABLED_KEY and relay_client.K_OWNER == notify.RELAY_OWNER_KEY

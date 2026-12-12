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


def test_switch_off_unchanged(monkeypatch, conn):
    for kv in ({},                                                                       # 아무것도 안 만짐
               {"relay.enabled": "0", "relay.owner_login": "Alice"},                     # 스위치 끔
               {"relay.enabled": "1", "relay.owner_login": ""}):                         # 주인이 비면 사외 주소가 안 선다
        for k in ("relay.enabled", "relay.owner_login"):
            tracker.setting_set(conn, k, "")
        _set(conn, **kv)
        sent = _dispatch_sent(monkeypatch, _note())
        assert sent == _note(), kv


def test_old_links_row_is_ignored(monkeypatch, conn):
    """DB 에 `relay.links=direct` 행이 남아 있어도(이주 없음) 스위치가 켜져 있으면 도메인이다 — 아무도 그 행을 읽지 않는다."""
    _set(conn, **{"relay.links": "direct", "relay.enabled": "1", "relay.owner_login": "Alice"})
    sent = _dispatch_sent(monkeypatch, _note())
    assert sent["url"] == TEAM + "/c/alice/issues/12"


def test_outside_when_on_and_switch_on(monkeypatch, conn):
    _set(conn, **{"relay.enabled": "1", "relay.owner_login": "Alice"})
    note = _note()
    sent = _dispatch_sent(monkeypatch, note)
    assert sent["url"] == TEAM + "/c/alice/issues/12"
    assert sent["actions"][0]["url"] == TEAM + "/c/alice/merge"
    assert sent["actions"][1]["url"] == B + "/op?name=x"
    assert note == _note(), "호출자의 note 는 그대로여야 한다(실패 사유 키만 거기 적는다)"


def test_failure_reason_lands_on_callers_note(monkeypatch, conn):
    _set(conn, **{"relay.enabled": "1", "relay.owner_login": "alice"})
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
        _set(c, **{"relay.enabled": "1", "relay.owner_login": "Alice"})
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


def test_relay_links_spec_is_gone():
    assert not hasattr(notify, "LINKS_KEY")
    assert "relay.links" not in set(defaults.keys()) and "relay.links" not in defaults.factory()
    names = set(defaults.keys())
    assert relay_client.K_ENABLED not in names and relay_client.K_OWNER not in names


def test_outside_links_is_the_dispatch_rewrite(monkeypatch, conn):
    """`outside_links` — `_dispatch` 와 같은 바꾸기를 발송처가 스스로 짓는 note(웹 푸시 맨 위 카드)에도. 꺼져 있으면 그대로."""
    monkeypatch.setattr(notify.config, "OPS_SVC_BASE", B)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    assert notify.outside_links(_note()) == _note()
    _set(conn, **{"relay.enabled": "1", "relay.owner_login": "Alice"})
    note = _note()
    got = notify.outside_links(note)
    assert got["url"] == TEAM + "/c/alice/issues/12" and got["actions"][0]["url"] == TEAM + "/c/alice/merge"
    assert note == _note()


def test_outside_pair_opens_settings_once(monkeypatch, conn):
    """알림 한 건이 콘솔 DB 를 한 번만 연다(이슈 #20014) — 예전엔 링크 키·스위치·주인을 따로 세 번 열었다."""
    import sqlite3
    _set(conn, **{"relay.enabled": "1", "relay.owner_login": "Alice"})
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


# ── 링크 물러서기(이슈 #20219 판 3) — 칸 `relay.reach` 로 도메인·사내·직접을 고른다 ──

LAN = "https://192.0.2.7/watchdog"


def _reach_on(conn, reach, lan=LAN):
    """스위치 켬·주인 alice·`team.lan_url` 에 `relay.reach` 칸(`None` 이면 안 둠)을 둔다."""
    _set(conn, **{"relay.enabled": "1", "relay.owner_login": "Alice", notify.RELAY_LAN_KEY: lan or ""})
    if reach is not None:
        _set(conn, **{notify.RELAY_REACH_KEY: reach})


@pytest.mark.parametrize("reach, want", [
    (None, "domain"),                                   # 칸 없음 — 지금 그대로
    ('{"rung": "domain", "since": "t"}', "domain"),
    ('{"rung": "lan", "since": "t"}', "lan"),
    ('{"rung": "direct", "since": "t"}', "direct"),
    ("not json", "domain"), ('{"rung": "moon"}', "domain"),
    ('["lan"]', "domain"), ('{"rung": ["lan"]}', "domain"),
])
def test_reach_picks_the_link(monkeypatch, conn, reach, want):
    _reach_on(conn, reach)
    sent = _dispatch_sent(monkeypatch, _note())
    base = {"domain": TEAM + "/c/alice", "lan": LAN + "/c/alice", "direct": B}[want]
    assert sent["url"] == base + "/issues/12"
    assert sent["actions"][0]["url"] == base + "/merge"
    assert sent["actions"][1]["url"] == B + "/op?name=x"       # http 단추는 어느 단이든 그대로


def test_lan_rung_without_lan_url_falls_back_to_domain(monkeypatch, conn):
    """칸이 lan 인데 사내 주소(`team.lan_url`)가 없거나 꼴이 틀리면 도메인 — 직접으로 떨어지지도, 깨지지도 않는다."""
    for lan in ("", "not a url", "https://192.0.2.7/x?q=1"):
        _reach_on(conn, '{"rung": "lan", "since": "t"}', lan=lan)
        sent = _dispatch_sent(monkeypatch, _note())
        assert sent["url"] == TEAM + "/c/alice/issues/12", lan


def test_domain_base_ignores_reach(monkeypatch, conn):
    """`domain_base()` 는 칸이 lan·direct 여도 늘 도메인 주소다 — 설치기가 처리기에 `--domain` 으로 박는다."""
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    for reach in (None, '{"rung": "lan", "since": "t"}', '{"rung": "direct", "since": "t"}'):
        _reach_on(conn, reach)
        assert notify.domain_base() == TEAM + "/c/alice", reach
    _reach_on(conn, '{"rung": "lan", "since": "t"}')
    assert notify._outside_pair(reach=False)[1] == TEAM + "/c/alice"
    assert notify._outside_pair()[1] == LAN + "/c/alice"


def test_reach_rung_off_switch_stays_unchanged(monkeypatch, conn):
    """스위치가 꺼져 있으면 칸이 무엇이든 그대로(직접) — 칸은 스위치 뒤의 고르기다."""
    _set(conn, **{"relay.enabled": "0", "relay.owner_login": "Alice", notify.RELAY_LAN_KEY: LAN,
                  notify.RELAY_REACH_KEY: '{"rung": "lan", "since": "t"}'})
    assert _dispatch_sent(monkeypatch, _note()) == _note()

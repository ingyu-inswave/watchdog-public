"""세션 목록·끄기 단추·「끝난 세션 정리」 단추의 벌 가르기(이슈 #20204 판 3 작업 3).

한 계정에 관제소가 여러 벌이면 `claude agents`·등록부는 모든 벌의 세션을 함께 보인다. 끄기 단추와 정리 단추는
이 벌의 세션(`instowner.is_mine`)만 다룬다 — 다른 벌 원장의 세션은 행으로 서되 단추가 없다. 산 세션 만들기는
`test_free_session_stop` 의 `_live`·`_rows`·`_post` 를 쓴다. 다른 벌 원장은 `instowner.foreign_owned` 를 대역으로
갈거나(①~⑤), 임시 HOME 의 벌 목록과 가짜 DB 로 진짜 경로를 탄다(통합·⑥). 진짜 `~/.watchdog`·`~/.config/watchdog`
에 닿지 않는다."""
import pytest
from helpers import _REAL_FOREIGN_OWNED
from test_free_session_stop import NOW, _live, _post, _rows

import config
import console
import dispatch
import sessguard
import sessionlist as sl
import instowner
import tracker

MINE = "aaaa2005"       # 이 벌 원장에 있는 세션(_post 가 다루는 BG 와 같은 id)
HAND = "cccc3333"       # 어느 원장에도 없는 세션 — 손으로 띄웠다
OTHER = "bbbb4444"      # 다른 벌 원장에 있는 세션


@pytest.fixture(autouse=True)
def _pids(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _ledger(conn, *ids):
    for bg in ids:
        conn.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES (?,?,?)", (bg, tracker._now(), "test"))
    conn.commit()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """벌 목록 없는 임시 HOME — 기본 벌만 있는 계정."""
    h = tmp_path / "home"
    (h / ".watchdog").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    monkeypatch.setattr(instowner, "foreign_owned", _REAL_FOREIGN_OWNED)   # 루트 conftest 대역을 걷는다 — 임시 HOME 이라 안전
    return h


def _foreign(monkeypatch, ids):
    def fake(days=7, home=None):
        if isinstance(ids, Exception):
            raise ids
        return set(ids)
    monkeypatch.setattr(instowner, "foreign_owned", fake)


def _stops(conn):
    return {r["key"]: bool(r["stop"]) for r in _rows(conn)}


def _three():
    _live(MINE, pid=4001)
    _live(HAND, pid=4002)
    _live(OTHER, pid=4003)


# ── ① 기본 벌 목록 ──

def test_default_instance_list_hides_stop_on_other_instance_session(conn, monkeypatch):
    _ledger(conn, MINE)
    _foreign(monkeypatch, {OTHER})
    _three()
    assert _stops(conn) == {MINE: True, HAND: True, OTHER: False}


def test_other_instance_row_still_reads_as_finished(conn, monkeypatch):
    """단추만 뺀다 — 마치고 쉬는 다른 벌 세션을 「일하는 중」으로 바꿔 읽지 않는다(목록에서 숨기기는 판 밖)."""
    _foreign(monkeypatch, {OTHER})
    _live(OTHER, pid=4003)
    [r] = _rows(conn)
    assert (r["key"], r["kind"], r["stop"]) == (OTHER, "rest", False)
    assert sl.stop_form(r, "t") == ""


def test_expanded_fragment_has_no_stop_for_other_instance(monkeypatch):
    _foreign(monkeypatch, {OTHER})
    _live(OTHER, pid=4003)
    assert "/sessions/stop" not in sl.render_steps_fragment({"s": [OTHER]}, token="tok", now=NOW)


# ── ② 끄기 서버 ──

def test_stop_refuses_other_instance_session(conn, monkeypatch):
    _foreign(monkeypatch, {MINE})          # _post 의 BG(=MINE)가 다른 벌 원장에 있다
    _live(MINE)
    code, body, loc, stopped, _d = _post(monkeypatch, seen="rest", back="flow")
    assert (code, loc, stopped) == (403, "", []) and "다른 관제소 벌이 띄운 세션" in body and MINE in body


def test_named_instance_refuses_hand_session_with_its_own_words(conn, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    _foreign(monkeypatch, set())
    _live(MINE)                            # 어느 원장에도 없다 — 손으로 띄운 세션
    code, body, loc, stopped, _d = _post(monkeypatch, seen="rest", back="flow")
    assert (code, loc, stopped) == (403, "", []) and "손으로 띄운 세션은 기본 관제소가 다룬다" in body


# ── ③ 이름 있는 벌 목록 ──

def test_named_instance_list_offers_stop_only_on_its_ledger(conn, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    _ledger(conn, MINE)
    _foreign(monkeypatch, {OTHER})
    _three()
    assert _stops(conn) == {MINE: True, HAND: False, OTHER: False}


def test_named_instance_stops_its_own_session(conn, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    _ledger(conn, MINE)
    _foreign(monkeypatch, set())
    _live(MINE)
    assert _post(monkeypatch, seen="rest", back="flow")[:4] == (200, "", "/issues", [MINE])


# ── ④ 정리 단추 ──

def _cleanup(monkeypatch):
    rows = {b: {"id": b, "sid": "", "name": "", "kind": "background", "cwd": "", "state": "done", "status": ""}
            for b in (MINE, HAND, OTHER)}
    monkeypatch.setattr(console, "live_agents", lambda force=False: rows)
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (stopped.append(bg), (True, "stopped"))[1])
    code, _body, loc = console.handle_sessions_cleanup({})
    assert (code, loc) == (200, "/sessions?view=rounds")
    return sorted(stopped)


def test_cleanup_spares_other_instance_sessions(conn, monkeypatch):
    _ledger(conn, MINE)
    _foreign(monkeypatch, {OTHER})
    assert _cleanup(monkeypatch) == sorted([MINE, HAND])


def test_named_instance_cleanup_spares_hand_sessions(conn, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    _ledger(conn, MINE)
    _foreign(monkeypatch, {OTHER})
    assert _cleanup(monkeypatch) == [MINE]


# ── ⑤ 다른 벌 원장을 못 읽음 ──

def test_unreadable_peers_leave_only_own_ledger_buttons(conn, monkeypatch):
    _ledger(conn, MINE)
    _foreign(monkeypatch, instowner.OwnerError("깨진 벌 목록"))
    _three()
    assert _stops(conn) == {MINE: True, HAND: False, OTHER: False}
    assert _cleanup(monkeypatch) == [MINE]


def test_unreadable_peers_refuse_stop_outside_own_ledger(conn, monkeypatch):
    _foreign(monkeypatch, instowner.OwnerError("깨진 벌 목록"))
    _live(MINE)
    code, body, _loc, stopped, _d = _post(monkeypatch, seen="rest", back="flow")
    assert (code, stopped) == (403, []) and "못 읽" in body


# ── ⑥ 벌 목록 없는 기본 벌 — 지금과 같다(진짜 instowner 경로) ──

def test_no_instance_list_keeps_every_button(conn, monkeypatch, home):
    _three()
    assert _stops(conn) == {MINE: True, HAND: True, OTHER: True}
    assert _cleanup(monkeypatch) == sorted([MINE, HAND, OTHER])


def test_no_instance_list_stop_works_as_before(monkeypatch, home):
    _live(MINE)
    assert _post(monkeypatch, seen="rest", back="flow")[:4] == (200, "", "/issues", [MINE])


# ── 통합 — 벌 목록과 다른 벌 DB 를 진짜로 읽는다 ──

def test_real_peer_ledger_removes_the_button(conn, monkeypatch, home, tmp_path):
    pub = tmp_path / "pub-root"
    pub.mkdir()
    lst = home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text(config.instances.dump({"pub": {"root": str(pub), "deploy_dir": str(tmp_path / "pub-dep"),
                                                   "port": 8098}}), encoding="utf-8")
    peer = tracker.connect(str(pub / "tracker.db"))
    _ledger(peer, OTHER)
    peer.close()
    _three()
    assert _stops(conn) == {MINE: True, HAND: True, OTHER: False}

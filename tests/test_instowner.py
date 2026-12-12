"""세션 소속 판정 `instowner.py`(이슈 #20204 판 3 작업 1).

임시 HOME 에 벌 목록(`pub` → `<tmp>/pub-root`)과 기본 뿌리 site.toml 을 두고, 기본 뿌리·pub 뿌리의 가짜
`tracker.db` 둘을 `tracker.connect(path)` 로 만든 뒤 `bg_launch` 행을 넣는다. 진짜 `~/.watchdog`·
`~/.config/watchdog` 에 닿지 않는다."""
import os

import pytest
from helpers import _REAL_FOREIGN_OWNED

import config
import instowner
import tracker


def _db(path, ids):
    conn = tracker.connect(str(path))
    try:
        for bg in ids:
            conn.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES (?,?,?)", (bg, tracker._now(), "test"))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    """기본 뿌리(`<home>/.watchdog`, 원장 aaaa1111)와 pub 뿌리(`<tmp>/pub-root`, 원장 bbbb2222)."""
    home = tmp_path / "home"
    dflt = home / ".watchdog"
    dflt.mkdir(parents=True)
    (dflt / "site.toml").write_text("[console]\nport = 8097\n", encoding="utf-8")
    pub = tmp_path / "pub-root"
    pub.mkdir()
    lst = home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text(config.instances.dump({"pub": {"root": str(pub), "deploy_dir": str(tmp_path / "pub-dep"),
                                                   "port": 8098}}), encoding="utf-8")
    _db(dflt / "tracker.db", ["aaaa1111"])
    _db(pub / "tracker.db", ["bbbb2222"])
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    monkeypatch.setattr(instowner, "foreign_owned", _REAL_FOREIGN_OWNED)   # 루트 conftest 대역을 걷는다 — 임시 HOME 이라 안전
    return {"home": home, "dflt": dflt, "pub": pub, "list": lst}


# ---------- ①② 다른 벌 원장 ----------

def test_default_instance_sees_only_pub_ledger(world):
    assert instowner.peer_roots() == [("pub", str(world["pub"]))]
    assert instowner.foreign_owned() == {"bbbb2222"}


def test_home_argument_matches_env(world):
    assert instowner.foreign_owned(home=str(world["home"])) == {"bbbb2222"}


def test_named_instance_sees_only_default_ledger(world, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(world["pub"]))
    assert instowner.peer_roots() == [("", str(world["dflt"]))]
    assert instowner.foreign_owned() == {"aaaa1111"}


def test_no_list_means_no_peers(world):
    world["list"].unlink()
    assert instowner.peer_roots() == []
    assert instowner.foreign_owned() == set()


def test_days_window_applies(world):
    conn = tracker.connect(str(world["pub"] / "tracker.db"))
    conn.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES ('old00000', '2000-01-01T00:00:00', 'test')")
    conn.commit()
    conn.close()
    assert instowner.foreign_owned(days=7) == {"bbbb2222"}


def test_peer_kept_session_stays_foreign_past_the_window(world):
    """다른 벌이 살려 둔 세션은 원장 창(7일) 밖이어도 남의 것이다 — 기본 벌 하루 정리가 끄지 않게."""
    conn = tracker.connect(str(world["pub"] / "tracker.db"))
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, keep) "
                 "VALUES (1, 't', '2000-01-01T00:00:00', 'kept0000', 1)")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, keep) "
                 "VALUES (1, 't', '2000-01-01T00:00:00', 'gone0000', 0)")
    conn.commit()
    conn.close()
    assert instowner.foreign_owned(days=7) == {"bbbb2222", "kept0000"}


# ---------- ③ 파일 없음 ----------

def test_missing_peer_db_is_empty(world):
    (world["pub"] / "tracker.db").unlink()
    assert instowner.foreign_owned() == set()
    assert not (world["pub"] / "tracker.db").exists()


def test_missing_peer_root_is_empty(world):
    for p in world["pub"].iterdir():
        p.unlink()
    world["pub"].rmdir()
    assert instowner.foreign_owned() == set()
    assert not world["pub"].exists()


# ---------- ④ 못 읽으면 OwnerError ----------

def test_broken_peer_db_raises(world):
    (world["pub"] / "tracker.db").write_bytes(b"not a sqlite database at all, just bytes" * 10)
    with pytest.raises(instowner.OwnerError) as ei:
        instowner.foreign_owned()
    assert str(world["pub"] / "tracker.db") in str(ei.value)


def test_broken_list_raises(world):
    world["list"].write_text("[pub\nroot = ", encoding="utf-8")
    with pytest.raises(instowner.OwnerError):
        instowner.peer_roots()
    with pytest.raises(instowner.OwnerError):
        instowner.foreign_owned()


def test_broken_default_site_raises(world):
    (world["dflt"] / "site.toml").write_text("[console\n", encoding="utf-8")
    with pytest.raises(instowner.OwnerError):
        instowner.peer_roots()


# ---------- ⑤ 읽기 전용 — 곁 파일을 만들지 않는다 ----------

def test_reading_peer_db_leaves_no_side_files(world):
    pub_db = world["pub"] / "tracker.db"
    assert not os.path.exists(f"{pub_db}-wal") and not os.path.exists(f"{pub_db}-shm")
    before = sorted(os.listdir(world["pub"]))
    assert instowner.foreign_owned() == {"bbbb2222"}
    assert sorted(os.listdir(world["pub"])) == before


def test_reading_peer_db_with_open_writer(world):
    """쓰는 연결이 열려 있어 `-wal` 이 있으면 `mode=ro` 로 읽는다 — 아직 체크포인트 안 된 행도 보인다."""
    conn = tracker.connect(str(world["pub"] / "tracker.db"))
    try:
        conn.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES (?,?,?)", ("cccc3333", tracker._now(), "t"))
        conn.commit()
        assert os.path.exists(str(world["pub"] / "tracker.db") + "-wal")
        assert instowner.foreign_owned() == {"bbbb2222", "cccc3333"}
    finally:
        conn.close()


# ---------- ⑥ is_mine 표 ----------

OWN = {"own00001"}
FOREIGN = {"for00001"}


@pytest.mark.parametrize("bg, foreign, default, want", [
    # 이 벌 원장 — 늘 내 것
    ("own00001", FOREIGN, True, True),
    ("own00001", FOREIGN, False, True),
    ("own00001", None, True, True),
    ("own00001", None, False, True),
    # 다른 벌 원장 — 늘 남의 것
    ("for00001", FOREIGN, True, False),
    ("for00001", FOREIGN, False, False),
    ("for00001", None, True, False),
    ("for00001", None, False, False),
    # 손으로 띄운 세션 — 기본 벌만, 다른 벌 원장을 못 읽었으면 아무도 아니다
    ("hand0001", FOREIGN, True, True),
    ("hand0001", FOREIGN, False, False),
    ("hand0001", None, True, False),
    ("hand0001", None, False, False),
])
def test_is_mine_table(bg, foreign, default, want):
    assert instowner.is_mine(bg, OWN, foreign, default=default) is want


@pytest.mark.parametrize("inst, hand", [("", True), ("pub", False)])
def test_mine_filter_uses_config_instance(monkeypatch, inst, hand):
    monkeypatch.setattr(config, "INSTANCE", inst)
    f = instowner.mine_filter(OWN, FOREIGN)
    assert f("own00001") is True
    assert f("for00001") is False
    assert f("hand0001") is hand


def test_mine_filter_foreign_unknown_default_instance(monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "")
    f = instowner.mine_filter(OWN, None)
    assert f("own00001") is True
    assert f("hand0001") is False


def test_unreadable_peer_root_raises_not_empty(world, monkeypatch):
    """DB 자리를 못 보면(권한 거부) 빈 집합이 아니라 `OwnerError` 다 — 못 본 것을 「없다」로 접으면 남의 세션을 끈다."""
    real = os.stat

    def stat(p, *a, **k):
        if str(p).startswith(str(world["pub"])):
            raise PermissionError(13, "Permission denied", str(p))
        return real(p, *a, **k)
    monkeypatch.setattr(instowner.os, "stat", stat)
    with pytest.raises(instowner.OwnerError):
        instowner.foreign_owned()

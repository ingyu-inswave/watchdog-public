import time

import pytest
import tracker
import pcs

NOW = 1_765_335_600.0                       # 2026-12-10 정오 언저리(epoch)
LATER = NOW + 3600


def _stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


BASE = {"name": "pc-a", "ssh": "user@pc-a.example", "slots": "2", "jobs": "run", "session_slots": "0",
        "on_mode": "always", "rank": "2", "only_on_net": "", "wd_dir": ""}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_add_get_rows_sorted_by_rank_then_name(conn):
    pcs.add(conn, pcs.validate({**BASE, "name": "b", "rank": "5"}), NOW)
    pcs.add(conn, pcs.validate({**BASE, "name": "a", "rank": "5"}), NOW)
    pcs.add(conn, pcs.validate({**BASE, "name": "z", "rank": "1"}), NOW)
    assert [r["name"] for r in pcs.rows(conn)] == ["z", "a", "b"]
    assert pcs.get(conn, "a")["ssh"] == "user@pc-a.example" and pcs.get(conn, "nope") is None


def test_add_existing_name_is_refused(conn):
    pcs.add(conn, pcs.validate(BASE), NOW)
    with pytest.raises(pcs.Refused):
        pcs.add(conn, pcs.validate(BASE), NOW)
    assert len(pcs.rows(conn)) == 1


@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "a b", "u@-h", "@h", "h;rm", "h$(x)", "", "u@h@h", "h\n"])
def test_ssh_target_refuses_option_shapes(bad):
    with pytest.raises(pcs.Refused):
        pcs.validate({**BASE, "ssh": bad})


@pytest.mark.parametrize("field,bad", [("slots", "2.5"), ("slots", "65"), ("slots", "-1"), ("slots", " 3"),
                                       ("slots", "3\n"), ("rank", "0"), ("rank", "1000"), ("jobs", "all"),
                                       ("on_mode", "on"), ("name", "PC"), ("name", "-a"), ("name", "a" * 25),
                                       ("only_on_net", "192.0.2.0/33"), ("only_on_net", "::1/128"),
                                       ("wd_dir", "rel/x"), ("wd_dir", "/opt/a b"), ("wd_dir", "/")])
def test_validate_refuses(field, bad):
    with pytest.raises(pcs.Refused):
        pcs.validate({**BASE, field: bad})


@pytest.mark.parametrize("name", ["hub", "origin"])
def test_the_words_for_the_hub_and_github_are_not_a_far_pcs_name(name):
    with pytest.raises(pcs.Refused, match="이름으로 못 쓴다"):
        pcs.validate({**BASE, "name": name})
    assert pcs.validate({**BASE, "name": name, "ssh": "local"})["name"] == name      # 관제소 PC 의 행은 그 이름이어도 고칠 수 있다


def test_validate_refuses_session_slots_out_of_range():
    with pytest.raises(pcs.Refused):
        pcs.validate({**BASE, "jobs": "session", "session_slots": "65"})
    assert pcs.validate({**BASE, "jobs": "session", "session_slots": "25"})["session_slots"] == 25      # 작업자 넷에 산 세션 100


def test_validate_normalizes():
    v = pcs.validate({**BASE, "ssh": "local", "only_on_net": "198.51.100.7/22", "only_on_power": "1",
                      "wd_dir": "/opt/watchdog"})
    assert v["ssh"] == "local" and v["only_on_net"] == "198.51.100.0/22" and v["only_on_power"] == 1
    assert v["wd_dir"] == "/opt/watchdog"
    assert pcs.validate({**BASE, "jobs": "run", "session_slots": "3"})["session_slots"] == 0
    assert pcs.validate({**BASE, "jobs": "session", "session_slots": "3"})["session_slots"] == 3
    assert pcs.validate(BASE)["only_on_power"] == 0
    assert pcs.validate({**BASE, "only_on_power": "on"})["only_on_power"] == 0


def test_update_delete(conn):
    pcs.add(conn, pcs.validate(BASE), NOW)
    assert pcs.update(conn, "pc-a", pcs.validate({**BASE, "slots": "4"}), LATER)
    r = pcs.get(conn, "pc-a")
    assert r["slots"] == 4 and r["created"] == _stamp(NOW) and r["updated"] == _stamp(LATER)
    assert not pcs.update(conn, "nope", pcs.validate(BASE), NOW)
    assert pcs.delete(conn, "pc-a") and not pcs.delete(conn, "pc-a")


def test_update_keeps_off_columns(conn):
    pcs.add(conn, pcs.validate(BASE), NOW)
    pcs.set_off(conn, "pc-a", pcs.OFF_UNTIL_ON, "화면", NOW)
    pcs.update(conn, "pc-a", pcs.validate({**BASE, "slots": "4"}), LATER)
    r = pcs.get(conn, "pc-a")
    assert (r["off_until"], r["off_by"], r["off_at"]) == (pcs.OFF_UNTIL_ON, "화면", _stamp(NOW))


def test_off_on_and_parse_for(conn):
    pcs.add(conn, pcs.validate(BASE), NOW)
    assert pcs.parse_for("3h", NOW) == int(NOW) + 3 * 3600
    assert pcs.parse_for("30m", NOW) == int(NOW) + 1800
    assert pcs.parse_for("1m", NOW) == int(NOW) + 60
    assert pcs.parse_for("168h", NOW) == int(NOW) + 7 * 24 * 3600
    assert pcs.parse_for("until_on", NOW) == pcs.OFF_UNTIL_ON
    t = pcs.parse_for("today", NOW)
    assert t > NOW and t - NOW <= 25 * 3600 and time.localtime(t)[3:6] == (0, 0, 0)
    for bad in ("0m", "8d", "169h", "10081m", "x", "", "3H ", "-3h", "3h\n"):
        with pytest.raises(pcs.Refused):
            pcs.parse_for(bad, NOW)
    assert pcs.set_off(conn, "pc-a", int(NOW) + 60, "화면", NOW)
    r = pcs.get(conn, "pc-a")
    assert (r["off_until"], r["off_by"], r["off_at"]) == (int(NOW) + 60, "화면", _stamp(NOW)) and pcs.is_off(r, NOW)
    assert not pcs.is_off(r, NOW + 61)
    assert pcs.set_on(conn, "pc-a", NOW) and pcs.get(conn, "pc-a")["off_until"] == 0
    assert not pcs.is_off(pcs.get(conn, "pc-a"), NOW)
    assert not pcs.set_on(conn, "nope", NOW)
    assert not pcs.set_off(conn, "nope", 1, "화면", NOW)
    assert pcs.set_off(conn, "pc-a", pcs.OFF_UNTIL_ON, "화면", NOW)
    assert pcs.is_off(pcs.get(conn, "pc-a"), NOW + 10 ** 9)


# ── 트래픽 한도 칸(이슈 #20768) ────────────────────────────────────────────────

def _caps(form):
    v = pcs.validate(form)
    return v["net_cap_gb"], v["net_hour_gb"], v["net_over"]


def test_validate_leaves_the_traffic_caps_off_when_blank():
    """칸이 없거나 비었거나 `0`(저장된 값을 되보낸 것)이면 제한 없음이다."""
    assert _caps(BASE) == (0, 0, "hold")
    assert _caps({**BASE, "net_cap_gb": "", "net_hour_gb": "0", "net_over": ""}) == (0, 0, "hold")
    assert _caps({**BASE, "net_cap_gb": "20", "net_hour_gb": "100000", "net_over": "alert"}) == (20, 100000, "alert")


@pytest.mark.parametrize("field,bad", [("net_cap_gb", "100001"), ("net_cap_gb", "-1"), ("net_cap_gb", "1.5"), ("net_hour_gb", "100001"),
                                       ("net_hour_gb", "-1"), ("net_hour_gb", "1.5"), ("net_over", "stop")])
def test_validate_refuses_a_bad_traffic_cap(field, bad):
    with pytest.raises(pcs.Refused):
        pcs.validate({**BASE, field: bad})


def test_update_without_the_cap_columns_keeps_them(conn):
    """칸 사전을 직접 넘기는 부른 쪽이 있다 — `add` 는 빠진 칸에 공장값을 채우고 `update` 는 있는 칸만 고친다."""
    old = {k: v for k, v in pcs.validate(BASE).items() if not k.startswith("net_")}
    pcs.add(conn, old, NOW)
    r = pcs.get(conn, "pc-a")
    assert (r["net_cap_gb"], r["net_hour_gb"], r["net_over"]) == (0, 0, "hold")
    pcs.update(conn, "pc-a", pcs.validate({**BASE, "net_cap_gb": "20", "net_hour_gb": "5", "net_over": "alert"}), NOW)
    assert pcs.update(conn, "pc-a", {**old, "slots": 4}, LATER)
    r = pcs.get(conn, "pc-a")
    assert (r["slots"], r["net_cap_gb"], r["net_hour_gb"], r["net_over"]) == (4, 20, 5, "alert")


def test_old_table_gets_the_cap_columns_with_no_limit(conn):
    pcs.add(conn, pcs.validate(BASE), NOW)
    for col in ("net_cap_gb", "net_hour_gb", "net_over"):
        conn.execute(f"ALTER TABLE pc DROP COLUMN {col}")
    conn.commit()
    new = tracker.connect()
    try:
        r = pcs.get(new, "pc-a")
        assert (r["net_cap_gb"], r["net_hour_gb"], r["net_over"]) == (0, 0, "hold")
        cols = [c["name"] for c in new.execute("PRAGMA table_info(pc)")]
        assert cols[-4:] == ["leaving", "net_cap_gb", "net_hour_gb", "net_over"]
    finally:
        new.close()

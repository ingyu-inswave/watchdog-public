import re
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
    for col in ("net_cap_gb", "net_hour_gb", "net_over", "net_max_mbps"):
        conn.execute(f"ALTER TABLE pc DROP COLUMN {col}")
    conn.commit()
    new = tracker.connect()
    try:
        r = pcs.get(new, "pc-a")
        assert (r["net_cap_gb"], r["net_hour_gb"], r["net_over"]) == (0, 0, "hold")
        cols = [c["name"] for c in new.execute("PRAGMA table_info(pc)")]
        assert cols[-5:] == ["leaving", "net_cap_gb", "net_hour_gb", "net_over", "net_max_mbps"]
        assert r["net_max_mbps"] == 0
    finally:
        new.close()


# ── 최대 속도 칸(이슈 #20768) ─────────────────────────────────────────────────

@pytest.mark.parametrize("text,want", [("", 0), ("0", 0), ("1", 1), ("100000", 100000)])
def test_validate_reads_the_max_speed(text, want):
    assert pcs.validate(BASE)["net_max_mbps"] == 0
    assert pcs.validate({**BASE, "net_max_mbps": text})["net_max_mbps"] == want


@pytest.mark.parametrize("bad", ["100001", "-1", "1.5", "20M"])
def test_validate_refuses_a_bad_max_speed(bad):
    with pytest.raises(pcs.Refused, match="최대 속도"):
        pcs.validate({**BASE, "net_max_mbps": bad})


def test_hub_net_max_writes_every_local_row(conn):
    pcs.add(conn, pcs.validate({**BASE, "name": "tower", "ssh": "local"}), NOW)
    pcs.add(conn, pcs.validate(BASE), NOW)
    assert pcs.hub_net_max(conn, 20, LATER) == "tower"
    assert [(r["name"], r["net_max_mbps"]) for r in pcs.rows(conn)] == [("pc-a", 0), ("tower", 20)]
    assert pcs.get(conn, "tower")["slots"] == 2 and pcs.hub_net_max(conn, 0, LATER) == "tower" and pcs.get(conn, "tower")["net_max_mbps"] == 0


@pytest.mark.parametrize("host,name", [("Build_Box.example", "build-box"), ("", "console"), ("___", "console")])
def test_hub_net_max_makes_the_row_from_the_form_defaults(conn, monkeypatch, host, name):
    monkeypatch.setattr(pcs.socket, "gethostname", lambda: host)
    pcs.add(conn, pcs.validate({**BASE, "rank": "7"}), NOW)
    assert pcs.hub_net_max(conn, 50, LATER) == name
    r = pcs.get(conn, name)
    assert (r["ssh"], r["slots"], r["jobs"], r["session_slots"], r["on_mode"], r["rank"], r["net_max_mbps"]) == ("local", 1, "run", 0, "always", 8, 50)


def test_hub_net_max_does_not_take_a_far_pcs_name(conn, monkeypatch):
    monkeypatch.setattr(pcs.socket, "gethostname", lambda: "pc-a")
    pcs.add(conn, pcs.validate(BASE), NOW)
    assert pcs.hub_net_max(conn, 50, NOW) == "pc-a-2"
    assert pcs.get(conn, "pc-a")["net_max_mbps"] == 0


@pytest.mark.parametrize("why", ["planted", "worker"])
def test_a_made_hub_row_keeps_taking_sessions(conn, why):
    """행이 없던 관제소 PC 는 세션을 받고 있었다 — 옮겨 심은 뒤나 세션 작업자가 있으면 「무거운 실행만」으로 만들지 않는다."""
    if why == "planted":
        import pcpick
        tracker.setting_set(conn, pcpick.PLANTED, "1")
    else:
        pcs.add(conn, pcs.validate({**BASE, "jobs": "session", "session_slots": "1"}), NOW)
    name = pcs.hub_net_max(conn, 50, NOW)
    assert pcs.get(conn, name)["jobs"] == "session"


@pytest.mark.parametrize("bad", [-1, 100001, "20", True])
def test_hub_net_max_refuses_a_bad_value(conn, bad):
    with pytest.raises(pcs.Refused):
        pcs.hub_net_max(conn, bad, NOW)
    assert not pcs.rows(conn)


def _nm(**kw):
    return {"set": 20, "by": "tower", "unit": True, "ver": 1, "on": 20, "why": "", "what": "", **kw}


def _sample(net=..., version=12):
    return {"version": version, "net_max": _nm() if net is ... else net}


FAR = {"name": "lap", "ssh": "user@lap.example", "net_max_mbps": 20}
HERE = {"name": "tower", "ssh": "local", "net_max_mbps": 20}


def _view(row, sample):
    return pcs.net_max_view(row, sample, "/opt/wd")


def test_max_speed_view_says_nothing_when_unset_and_not_applied():
    row = {**FAR, "net_max_mbps": 0}
    for sample in (None, _sample(None), _sample(_nm(on=0, set=0)), _sample(version=11, net=None), _sample("garbage")):
        assert _view(row, sample) is None
    assert _view({"name": "x", "ssh": "local"}, None) is None


def test_max_speed_view_on_and_unseen():
    assert _view(FAR, _sample()) == {"state": "on", "mbps": 20, "text": "최대 속도 20 Mbps", "why": "", "cmd": "", "on": ""}
    for sample in (None, _sample(None), _sample("garbage"), _sample(_nm(on="20")), _sample(_nm(unit=1)), _sample(_nm(why="boom"))):
        v = _view(FAR, sample)
        assert (v["state"], v["text"], v["why"], v["cmd"]) == ("unseen", "최대 속도 20 Mbps · 안 쟀음", "", "")


@pytest.mark.parametrize("net,why,cmd", [
    (_nm(unit=False, why="none", on=0, set=0), "속도를 묶는 관리자 프로그램이 이 PC 에 없다. 이 PC 에서 아래 명령을 한 번 친다", "sudo python3 ~/.local/share/watchdog-pc/pcagent.py net-max-install"),
    (_nm(why="stopped", on=0), "속도를 묶는 관리자 프로그램이 멈췄다. 이 PC 에서 아래 명령으로 다시 띄운다", "sudo systemctl restart watchdog-netmax"),
    (_nm(set=50, on=50), "값을 보내는 중", ""),
    (_nm(why="other", what="eth0", on=0), "다른 프로그램의 제한이 걸린 장치가 있어 비켰다: eth0. 그 제한을 걷으면 저절로 걸린다. 무엇인지는 이 PC 에서 아래 명령으로 본다", "tc qdisc show"),
    (_nm(why="error", what="tc 가 졌다", on=0), "거는 데 실패했다: tc 가 졌다. 30초마다 다시 해 본다. 되풀이되면 이 PC 에서 아래 명령으로 기록을 본다", "sudo journalctl -u watchdog-netmax -n 20"),
    (_nm(on=0), "거는 중", "")])
def test_max_speed_view_says_why_it_is_not_applied(net, why, cmd):
    v = _view(FAR, _sample(net))
    assert (v["state"], v["text"], v["why"], v["cmd"], v["on"]) == ("wait", "최대 속도 20 Mbps · 아직 안 걸림", why, cmd, "lap" if cmd else "")


def test_max_speed_view_commands_for_this_machine_and_an_old_program():
    v = _view(HERE, _sample(_nm(unit=False, on=0)))
    assert (v["cmd"], v["on"]) == ("sudo python3 /opt/wd/pcagent.py net-max-install", pcs.HUB)
    v = _view(FAR, _sample(None, version=11))
    assert (v["state"], v["cmd"], v["on"]) == ("wait", "scp /opt/wd/pcagent.py user@lap.example:.local/share/watchdog-pc/pcagent.py", pcs.HUB)
    assert v["why"] == "PC 쪽 프로그램이 옛것이라 못 건다. 관제소 PC 에서 다시 복사한다"


def test_max_speed_view_shows_a_limit_left_after_clearing(monkeypatch):
    monkeypatch.setattr(pcs, "net_max_owner", lambda: "tower")
    row = {**FAR, "net_max_mbps": 0}
    v = _view(row, _sample(_nm(by="other")))
    assert (v["state"], v["text"]) == ("left", "최대 속도 20 Mbps · 다른 관제소가 정함") and v["why"].startswith("other 의 값이라")
    v = _view(row, _sample())
    assert (v["state"], v["mbps"], v["text"]) == ("left", 20, "최대 속도 20 Mbps · 비웠는데 아직 걸려 있음")
    assert v["why"] == "곧 걷힌다"
    assert _view(row, _sample(_nm(set=0)))["why"] == "걷는 중"
    v = _view(row, _sample(_nm(set=0, why="stopped")))
    assert (v["why"], v["cmd"]) == ("속도를 묶는 관리자 프로그램이 멈췄다. 이 PC 에서 아래 명령으로 다시 띄운다", "sudo systemctl restart watchdog-netmax")


def test_normalize_keeps_only_a_well_formed_max_speed():
    assert pcs.normalize({"net_max": _nm()})["net_max"] == _nm()
    assert pcs.normalize({"net_max": _nm(by="a\x1b[31m", what="x" * 999)})["net_max"]["by"] == "a[31m"
    assert len(pcs.normalize({"net_max": _nm(what="x" * 999)})["net_max"]["what"]) == 200
    for bad in (None, [], {}, _nm(set=True), _nm(on=-1), _nm(on=10 ** 30), _nm(by=None)):
        assert pcs.normalize({"net_max": bad})["net_max"] is None


@pytest.mark.parametrize("want,net,version,due", [
    (20, _nm(), 12, None), (20, _nm(set=0, by="", on=0), 12, 20), (20, _nm(set=50), 12, 20), (20, _nm(by="other"), 12, 20),
    (0, _nm(), 12, 0), (0, _nm(by="other"), 12, None), (0, _nm(set=0, by="", on=0), 12, None), (0, _nm(by=""), 12, 0),
    (20, None, 12, None), (20, _nm(set=0), 11, None), (0, _nm(), 11, None)])
def test_max_speed_due(want, net, version, due):
    assert pcs.net_max_due({"net_max_mbps": want}, _sample(net, version), "tower") == due
    assert pcs.net_max_due({"net_max_mbps": want}, None, "tower") is None


def test_the_console_name_is_cut_to_what_the_pc_takes(monkeypatch):
    monkeypatch.setattr(pcs.owner, "mine", lambda: (0, "내 PC (1)" + "a" * 200))
    name = pcs.net_max_owner()
    assert re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", name) and name.endswith("aaa")


def test_list_and_check_say_the_max_speed():
    row = {**pcs.validate({**BASE, "net_max_mbps": "20"}), "off_until": 0, "off_by": "", "off_at": ""}
    st = {"kind": "ok", "err": "", "at": NOW, "last_ok_at": NOW, "traffic": None, "hist": [],
          "sample": pcs.normalize({"version": 12, "net_max": _nm()})}
    lines = pcs.list_lines(pcs.board([row], {"pc-a": st}, NOW), NOW)
    assert "최대 속도 20 Mbps  무거운 실행만" in lines[1]
    assert lines[1].startswith("pc-a  ") and "안 쟀음" not in lines[1]
    gone = pcs.list_lines(pcs.board([row], {}, NOW), NOW)[1]
    assert gone.endswith("  최대 속도 20 Mbps · 안 쟀음") and "안 받는다" in gone

    def line(r, net):
        got = pcs.check_items(r, pcs.Reply("ok", {"version": 12, "net_max": net}, ""), None, key_path="/k", pub_key="PUB", wd_dir="/opt/wd")
        return [i for i in got if i["key"] == "net-max"]
    assert [(i["level"], i["text"], i["cmd"]) for i in line(row, _nm())] == [("ok", "최대 속도 20 Mbps", "")]
    [i] = line(row, _nm(unit=False, on=0))
    assert (i["level"], i["on"]) == ("notice", "pc-a") and i["cmd"].endswith("net-max-install") and "아직 안 걸림 — 속도를 묶는 관리자 프로그램이 이 PC 에 없다" in i["text"]
    assert not line({**row, "net_max_mbps": 0}, _nm(on=0, set=0))
    assert line({**row, "net_max_mbps": 0}, _nm())[0]["level"] == "notice"

"""붙을 PC 목록·검증·ssh 인자·원격 데스크톱 주소·연 기록과 설정 넷(이슈 #20898)."""
import contextlib
import time

import pytest

import config
import defaults
import pcs
import termhosts
import tracker

NOW = 1_798_761_600.0
BASE = {"name": "box", "kind": "linux", "host": "192.0.2.10", "port": "", "user": "", "memo": ""}
PC = {"name": "alpha", "ssh": "user@alpha.example", "slots": "1", "jobs": "run", "session_slots": "0",
      "on_mode": "always", "rank": "1", "only_on_net": "", "wd_dir": ""}


@pytest.fixture
def conn():
    with contextlib.closing(tracker.connect()) as c:
        yield c


def add_pc(conn, **kw):
    pcs.add(conn, pcs.validate({**PC, **kw}), NOW)


def entry(name, ssh, host=None, rank=1):
    """판(`pcs.board`)의 줄에서 `places` 가 읽는 칸만."""
    return {"name": name, "ssh": ssh, "rank": rank, "sample": None if host is None else {"host": host}}


# ---- 검증 ----

@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "a b", "a;b", "$(x)", "a'b", "", "h\n", "\nh", "a|b", "a`b`",
                                 "-h", "u@-h", "@h", "u@", "u@h@h", "u v@h", "h ", "a&b", "a>b", "a\x00b"])
def test_address_refuses_anything_outside_the_allow_list(bad):
    with pytest.raises(termhosts.Refused) as e:
        termhosts.validate({**BASE, "host": bad})
    assert e.value.field == "host"
    assert isinstance(e.value, ValueError)


@pytest.mark.parametrize("bad", ["-x", "a b", "a;b", "$(x)", "a'b", "u\n"])
def test_user_refuses(bad):
    with pytest.raises(termhosts.Refused) as e:
        termhosts.validate({**BASE, "user": bad})
    assert e.value.field == "user"


def test_user_at_address_is_split():
    v = termhosts.validate({**BASE, "host": "user@box.example"})
    assert (v["user"], v["host"]) == ("user", "box.example")
    assert termhosts.validate({**BASE, "host": "user@box", "user": "user"})["user"] == "user"
    with pytest.raises(termhosts.Refused):
        termhosts.validate({**BASE, "host": "user@box", "user": "other"})


@pytest.mark.parametrize("kind,port", [("linux", 22), ("windows", 3389)])
def test_empty_port_takes_the_kind_default(kind, port):
    assert termhosts.validate({**BASE, "kind": kind})["port"] == port


@pytest.mark.parametrize("bad", ["0", "65536", "-1", "2.5", " 22", "22\n", "abc", "9" * 5000])
def test_port_refuses(bad):
    with pytest.raises(termhosts.Refused) as e:
        termhosts.validate({**BASE, "port": bad})
    assert e.value.field == "port"


@pytest.mark.parametrize("field,bad", [("name", ""), ("name", "PC"), ("name", "-a"), ("name", "a" * 25), ("name", "a\n"),
                                       ("kind", ""), ("kind", "pc"), ("kind", "mac"), ("memo", "a\nb"), ("memo", "a" * 201)])
def test_validate_refuses_other_fields(field, bad):
    with pytest.raises(termhosts.Refused) as e:
        termhosts.validate({**BASE, field: bad})
    assert e.value.field == field


def test_validate_accepts_a_parsed_form_and_keeps_only_its_cells():
    v = termhosts.validate({k: [w] for k, w in {**BASE, "memo": "서재", "junk": "x"}.items()})
    assert v == {"name": "box", "kind": "linux", "host": "192.0.2.10", "port": 22, "user": "", "memo": "서재"}


# ---- 저장 ----

def test_save_adds_in_order_edits_and_deletes(conn):
    termhosts.save(conn, {**BASE, "name": "z"}, NOW)
    termhosts.save(conn, {**BASE, "name": "a"}, NOW)
    assert [r["name"] for r in termhosts.links(conn)] == ["z", "a"]
    termhosts.save(conn, {**BASE, "name": "z", "old": "z", "host": "192.0.2.99", "port": "2222"}, NOW)
    first = termhosts.links(conn)[0]
    assert (first["name"], first["host"], first["port"]) == ("z", "192.0.2.99", 2222)
    assert termhosts.delete(conn, "z") is True and termhosts.delete(conn, "z") is False
    assert [r["name"] for r in termhosts.links(conn)] == ["a"]


def test_save_refuses_taken_names_and_missing_rows(conn):
    termhosts.save(conn, BASE, NOW)
    for form in (BASE, {**BASE, "old": "other", "name": "other"}, {**BASE, "old": "box", "name": "renamed"}):
        with pytest.raises(termhosts.Refused) as e:
            termhosts.save(conn, form, NOW)
        assert e.value.field == "name"
    assert len(termhosts.links(conn)) == 1


def test_registered_pc_name_is_refused_on_both_sides(conn):
    add_pc(conn, name="alpha")
    with pytest.raises(termhosts.Refused) as e:
        termhosts.save(conn, {**BASE, "name": "alpha"}, NOW)
    assert e.value.field == "name"
    termhosts.save(conn, {**BASE, "name": "nas"}, NOW)
    with pytest.raises(pcs.Refused):
        add_pc(conn, name="nas", ssh="u@nas")
    assert [r["name"] for r in pcs.rows(conn)] == ["alpha"]


def test_the_register_form_refuses_a_link_name_before_any_side_effect(conn):
    """`_hub_row` 가 세션 PC 를 더할 때 관제소 행을 심는다 — 이름 거절은 그 앞이어야 한다."""
    termhosts.save(conn, {**BASE, "name": "nas"}, NOW)
    form = {**PC, "name": "nas", "ssh": "u@nas", "jobs": "session", "session_slots": "1"}
    code, why = pcs.handle_form("add", form, by="t", now=NOW)
    assert code == 400 and "nas" in why
    assert pcs.rows(conn) == []


def test_the_hub_row_made_by_install_skips_link_names(conn, monkeypatch):
    monkeypatch.setattr(pcs.socket, "gethostname", lambda: "nas.local")
    termhosts.save(conn, {**BASE, "name": "nas"}, NOW)
    assert pcs.hub_net_max(conn, 10, NOW) == "nas-2"


# ---- 목록 ----

def test_places_lists_board_first_then_links(conn):
    termhosts.save(conn, {**BASE, "name": "nas", "user": "user", "memo": "m"}, NOW)
    termhosts.save(conn, {**BASE, "name": "win", "kind": "windows"}, NOW)
    got = termhosts.places(conn, [entry("beta", "local", "box-gamma"), entry("alpha", "user@alpha.example", "box-beta", 2)])
    assert [(p["name"], p["kind"], p["target"]) for p in got] == [
        ("beta", "pc", "local"), ("alpha", "pc", "user@alpha.example"), ("nas", "linux", "user@192.0.2.10"), ("win", "windows", "192.0.2.10")]
    nas = got[2]
    assert (nas["host"], nas["port"], nas["user"], nas["memo"], nas["not_name"]) == ("192.0.2.10", 22, "user", "m", "")


def test_a_host_name_holding_another_pc_name_says_it_is_not_that_pc(conn):
    got = {p["name"]: p for p in termhosts.places(conn, [entry("beta", "local", "box-gamma"), entry("alpha", "u@alpha", "box-beta", 2)])}
    assert got["alpha"]["not_name"] == "beta" and got["beta"]["not_name"] == ""
    assert termhosts.label(got["alpha"]) == "호스트 box-beta · beta 아님"
    assert termhosts.label(got["beta"]) == "호스트 box-gamma"


def test_links_count_as_other_names_and_parts_split_on_dots(conn):
    termhosts.save(conn, {**BASE, "name": "nas"}, NOW)
    alpha = termhosts.places(conn, [entry("alpha", "u@alpha", "NAS.home")])[0]
    assert alpha["not_name"] == "nas"


def test_a_dashed_pc_name_is_compared_with_the_whole_host_name(conn):
    got = termhosts.places(conn, [entry("alpha", "u@alpha", "box-beta.home"), entry("box-beta", "u@b", "box-gamma", 2)])
    assert got[0]["not_name"] == "box-beta" and got[1]["not_name"] == ""


def test_a_link_row_written_as_a_registered_pc_is_not_listed(conn):
    conn.execute("INSERT INTO pc_link(name,kind,host,port,user,memo,rank,created,updated) VALUES('x','pc','local',0,'','',1,'','')")
    assert termhosts.places(conn, []) == []


def test_without_a_sample_the_ssh_address_stands_and_nothing_is_denied(conn):
    got = termhosts.places(conn, [entry("beta", "local"), entry("alpha", "user@box-beta"), entry("gamma", "u@gamma", "bad name;x")])
    assert got[0]["host"] and got[0]["target"] == "local"          # 이 PC 는 제 이름을 안다
    assert (got[1]["host"], got[1]["not_name"]) == ("box-beta", "")
    assert termhosts.label(got[1]) == "box-beta"
    assert got[2]["host"] == "gamma" and termhosts.label(got[2]) == ""       # 꼴이 아닌 호스트 이름은 안 쓴다


def test_label_of_a_link_is_its_address(conn):
    termhosts.save(conn, {**BASE, "name": "nas", "user": "u", "port": "2222"}, NOW)
    termhosts.save(conn, {**BASE, "name": "win", "kind": "windows"}, NOW)
    termhosts.save(conn, {**BASE, "name": "bare", "host": "bare"}, NOW)
    assert [termhosts.label(p) for p in termhosts.places(conn, [])] == ["u@192.0.2.10:2222", "192.0.2.10:3389", ""]


def test_the_real_board_carries_the_host_name():
    sample = pcs.normalize({"ok": True, "version": 1, "at": NOW, "host": "box-beta"})
    assert sample["host"] == "box-beta"
    assert pcs.normalize({"ok": True, "version": 1, "at": NOW, "host": 5})["host"] is None


# ---- ssh 인자 ----

def place(kind="linux", target="u@h", port=22, **kw):
    return {"name": "x", "kind": kind, "target": target, "host": "h", "port": port, "user": "", "memo": "", "not_name": "", **kw}


def test_argv_local_is_the_login_shell():
    argv = termhosts.argv(place("pc", "local", 0))
    assert argv[1:] == ["-l"] and argv[0].startswith("/")


def test_argv_remote_uses_the_pc_ssh_binary(monkeypatch):
    monkeypatch.setattr(config, "PC_SSH_BIN", "/x/pc-ssh")
    assert termhosts.argv(place("pc", "user@alpha", 0)) == ["/x/pc-ssh", "-tt", "-o", "ConnectTimeout=15", "--", "user@alpha"]
    assert termhosts.argv(place()) == ["/x/pc-ssh", "-tt", "-o", "ConnectTimeout=15", "--", "u@h"]
    assert termhosts.argv(place(port=2222)) == ["/x/pc-ssh", "-tt", "-o", "ConnectTimeout=15", "-p", "2222", "--", "u@h"]
    assert config.PC_SSH_KEY not in termhosts.argv(place("pc", "user@alpha", 0))


@pytest.mark.parametrize("target", ["-oProxyCommand=x", "a b", "a;b", "$(x)", "a'b", "", "h\n", "u@-h"])
def test_argv_refuses_a_bad_target_from_the_table(target):
    for kind in ("pc", "linux"):
        with pytest.raises(termhosts.Refused):
            termhosts.argv(place(kind, target))


def test_argv_refuses_a_bad_port_a_windows_pc_and_a_link_named_local(monkeypatch):
    monkeypatch.setattr(config, "PC_SSH_BIN", "/x/pc-ssh")
    for bad in (place(port=70000), place(port="22;x"), place("windows", "h", 3389)):
        with pytest.raises(termhosts.Refused):
            termhosts.argv(bad)
    assert termhosts.argv(place("linux", "local")) == ["/x/pc-ssh", "-tt", "-o", "ConnectTimeout=15", "--", "local"]      # 더한 줄의 local 은 이 PC 가 아니다


# ---- 원격 데스크톱 ----

def test_rdp_forms_with_and_without_a_user():
    p = place("windows", "kim@192.0.2.5", 3389, host="192.0.2.5", user="kim")
    assert termhosts.rdp(p) == {"remmina": "rdp://kim@192.0.2.5:3389",
                                "ms": "rdp://full%20address=s%3A192.0.2.5%3A3389&username=s%3Akim",
                                "addr": "192.0.2.5:3389"}
    p = place("windows", "winbox", 3390, host="winbox")
    assert termhosts.rdp(p) == {"remmina": "rdp://winbox:3390", "ms": "rdp://full%20address=s%3Awinbox%3A3390",
                                "addr": "winbox:3390"}


@pytest.mark.parametrize("bad", [dict(host="a&b"), dict(user="a&b"), dict(port="x"), dict(kind="linux")])
def test_rdp_refuses(bad):
    with pytest.raises(termhosts.Refused):
        termhosts.rdp({**place("windows", "h", 3389), **bad})


# ---- 연 기록 ----

def test_log_open_close_and_rows_of_thirty_days(conn):
    old = termhosts.log_open(conn, place(), "d1", "Chrome · Linux", "direct", NOW - 31 * 86400)
    new = termhosts.log_open(conn, place(name="alpha"), "d2", "폰", "domain", NOW)
    assert new > old
    termhosts.log_close(conn, new, "user", NOW + 60)
    termhosts.log_close(conn, new, "keep", NOW + 600)          # 먼저 적은 까닭이 남는다
    rows = termhosts.log_rows(conn, NOW)
    assert [r["id"] for r in rows] == [new]
    r = rows[0]
    assert (r["pc"], r["dev"], r["dev_label"], r["way"], r["why"]) == ("alpha", "d2", "폰", "domain", "user")
    assert r["closed"] == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW + 60))
    assert [r["id"] for r in termhosts.log_rows(conn, NOW, days=40)] == [new, old]


# ---- 설정 ----

TERM = {"term.on": False, "term.domain": True, "term.keep_min": "30", "term.idle_min": "60"}


def test_the_four_settings_factory_values_and_choices(conn):
    specs = {s.key: s for s in defaults.SPECS if s.group == "term"}
    assert set(specs) == set(TERM)
    assert {k: defaults.get(conn, k) for k in TERM} == TERM
    assert [v for v, _ in specs["term.keep_min"].options] == ["1", "10", "30", "120"]
    assert [v for v, _ in specs["term.idle_min"].options] == ["30", "60", "240", "0"]
    assert dict(defaults.GROUPS)["term"] == "PC 에 붙기"


def test_the_team_cannot_turn_it_on(conn):
    assert set(TERM) <= defaults.LOCAL_ONLY
    tracker.setting_set(conn, defaults.TEAM_PREFIX + "term.on", '{"value": "1", "mode": "lock"}')
    assert defaults.get(conn, "term.on") is False and not defaults.is_locked(conn, "term.on")

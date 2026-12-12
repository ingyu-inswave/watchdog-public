"""DB 작업대 연결 파일·비밀번호 파일(이슈 #20183 Task 3) — 늘 임시 폴더에서 돈다."""
import json
import os
import stat
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dbb_store as st  # noqa: E402
import fileview  # noqa: E402

SECRET = "s3" + "cret-dbb"
CRED = "Pass" + "word"


@pytest.fixture
def d(tmp_path, monkeypatch):
    p = str(tmp_path / "dbb")
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", p)
    return p


def _fields(**kw):
    f = {"id": "", "name": "운영 DB", "engine": "postgresql", "host": "db.example", "port": "",
         "database": "app", "user": "scott", "secret": "", "clear_secret": "", "options": "",
         "url_mode": "", "url": "", "repo": ""}
    f.update(kw)
    return f


def _save(d, repos=frozenset(), **kw):
    return st.save_conn(_fields(**kw), repos=repos, d=d)


def _files(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_base_dir_env_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "x"))
    assert st.base_dir() == str(tmp_path / "x")
    monkeypatch.delenv("WATCHDOG_DBBENCH_DIR")
    assert st.base_dir().endswith(os.path.join(".watchdog", "dbbench"))


def test_dir_0700_and_files_0600(d):
    _save(d, secret=SECRET)
    assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    for n in (st.CONNS, st.SECRETS):
        assert stat.S_IMODE(os.stat(os.path.join(d, n)).st_mode) == 0o600


def test_open_dir_is_narrowed(d):
    os.makedirs(d, mode=0o755)
    os.chmod(d, 0o755)
    _save(d)
    assert stat.S_IMODE(os.stat(d).st_mode) == 0o700


def test_list_and_save_have_no_secret_field(d):
    row = _save(d, secret=SECRET)
    assert SECRET not in json.dumps(row)
    assert SECRET not in json.dumps(st.list_conns(d))
    assert row["has_secret"] is True
    assert st.list_conns(d)[0]["id"] == row["id"]
    with open(os.path.join(d, st.CONNS), "rb") as f:
        assert SECRET.encode() not in f.read()
    assert st.secret_of(row["id"], d) == SECRET


def test_blank_secret_keeps_and_clear_removes(d):
    cid = _save(d, secret=SECRET)["id"]
    _save(d, id=cid, name="이름 바꿈", secret="")
    assert st.secret_of(cid, d) == SECRET
    assert st.get_conn(cid, d)["name"] == "이름 바꿈"
    row = _save(d, id=cid, secret="", clear_secret="1")
    assert st.secret_of(cid, d) == ""
    assert row["has_secret"] is False and st.has_secret(cid, d) is False


def test_secret_file_name_is_a_secret_shape(d):
    assert fileview.is_secret(os.path.join(d, st.SECRETS), None)


@pytest.mark.parametrize("kw", [
    {"options": "ssl=true\n" + CRED + "=x"},
    {"options": "user" + CRED + "=x"},
    {"url_mode": "1", "url": "jdbc:postgresql://u" + ":" + "x@h/db"},
])
def test_credentials_in_options_or_url_are_refused(d, kw):
    with pytest.raises(st.StoreError):
        _save(d, **kw)
    assert not os.path.exists(os.path.join(d, st.CONNS))


def test_url_must_match_engine(d):
    with pytest.raises(st.StoreError):
        _save(d, engine="mysql", url_mode="1", url="jdbc:postgresql://h/db")
    row = _save(d, engine="mysql", url_mode="1", url="jdbc:mysql://h/db")
    assert row["effective_url"] == "jdbc:mysql://h/db"


def test_repo_key_checked(d):
    with pytest.raises(st.StoreError):
        _save(d, repos={"edge"}, repo="nope")
    assert _save(d, repos={"edge"}, repo="")["repo"] == ""
    assert _save(d, repos={"edge"}, repo="edge")["repo"] == "edge"


def test_port_defaults_and_bounds(d):
    assert _save(d, engine="oracle", port="")["port"] == 1521
    assert _save(d, engine="mssql", port="1444")["port"] == 1444
    for bad in ("0", "70000", "x"):
        with pytest.raises(st.StoreError):
            _save(d, port=bad)


def test_host_and_name_and_engine_rules(d):
    for bad in ("", "a/b", "a@b", "a;b", "a?b", "a#b", "a b"):
        with pytest.raises(st.StoreError):
            _save(d, host=bad)
    for bad in ("", "x" * 101):
        with pytest.raises(st.StoreError):
            _save(d, name=bad)
    with pytest.raises(st.StoreError):
        _save(d, engine="sqlite")
    assert _save(d, name="x" * 100)["name"] == "x" * 100


def test_database_cannot_smuggle_url_parts(d):
    for bad in ("db?x=1", "db;x=1", "db#", "d@b", "d b"):
        with pytest.raises(st.StoreError):
            _save(d, database=bad)


def test_unknown_id_is_refused(d):
    with pytest.raises(st.StoreError):
        _save(d, id="cnope")


def test_new_id_shape_and_effective_url(d):
    row = _save(d)
    assert row["id"].startswith("c") and len(row["id"]) == 13
    assert row["effective_url"] == "jdbc:postgresql://db.example:5432/app"
    assert row["url_mode"] is False


def test_delete_removes_row_and_secret(d):
    cid = _save(d, secret=SECRET)["id"]
    assert st.delete_conn(cid, d) is True
    assert st.get_conn(cid, d) is None
    assert st.secret_of(cid, d) == ""
    assert st.delete_conn(cid, d) is False


def test_scrub_masks_secret():
    assert st.scrub("login failed for s3cret-dbb", "s3cret-dbb") == "login failed for ***"
    assert st.scrub("그대로", "") == "그대로"


def test_parse_options():
    assert st.parse_options("# 메모\n\nssl = true\n a=b=c \n") == {"ssl": "true", "a": "b=c"}
    with pytest.raises(st.StoreError) as e:
        st.parse_options("a=b\n" + SECRET)
    assert SECRET not in str(e.value) and "2번째" in str(e.value)


def test_bridge_conn_carries_props_and_secret(d):
    row = _save(d, options="ssl=true\nloginTimeout=5")
    got = st.bridge_conn(st.get_conn(row["id"], d), "x")
    assert got == {"url": st.effective_url(row), "user": "scott", "secret": "x",
                   "props": {"ssl": "true", "loginTimeout": "5"}, "engine": "postgresql"}


def test_broken_file_is_not_overwritten(d):
    os.makedirs(d, mode=0o700)
    p = os.path.join(d, st.CONNS)
    with open(p, "wb") as f:
        f.write(b"{")
    with pytest.raises(st.StoreError):
        _save(d)
    with open(p, "rb") as f:
        assert f.read() == b"{"


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_multi_queries_option_is_refused(d, engine):
    for key in ("allowMultiQueries", "ALLOWMULTIQUERIES"):
        with pytest.raises(st.StoreError):
            _save(d, engine=engine, options=f"{key}=false")
    assert not os.path.exists(os.path.join(d, st.CONNS))
    # 다른 엔진은 이 키를 막지 않는다(그 드라이버엔 없는 속성이다)
    assert _save(d, engine="postgresql", options="allowMultiQueries=true")["id"]


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_multi_queries_in_direct_url_is_refused(d, engine):
    prefix = {"mysql": "jdbc:mysql:", "mariadb": "jdbc:mariadb:"}[engine]
    with pytest.raises(st.StoreError):
        _save(d, engine=engine, url_mode="1", url=prefix + "//h/db?AllowMultiQueries=true")
    assert not os.path.exists(os.path.join(d, st.CONNS))


@pytest.mark.parametrize("name", ["allowMulti%51ueries", "%61llowMultiQueries", "allow%254dultiQueries"])
def test_multi_queries_percent_encoded_url_is_refused(d, name):
    with pytest.raises(st.StoreError):
        _save(d, engine="mysql", url_mode="1", url="jdbc:mysql://h/db?" + name + "=true")
    assert not os.path.exists(os.path.join(d, st.CONNS))


def test_write_failure_removes_temp_file(d, monkeypatch):
    os.makedirs(d, mode=0o700)
    monkeypatch.setattr(st.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        _save(d, secret=SECRET)
    assert _files(d) == []


@pytest.mark.parametrize("ssh", ["esq@jump.example", "u_1.x@h-2.example:2222", "a@203.0.113.5"])
def test_ssh_good_shapes_round_trip(d, ssh):
    row = _save(d, ssh=ssh)
    assert row["ssh"] == ssh and st.list_conns(d)[0]["ssh"] == ssh
    assert st.get_conn(row["id"], d)["ssh"] == ssh


@pytest.mark.parametrize("ssh", ["-oProxyCommand=x@h", "u@-h", "uh", "u@h:abc", "u @h", "u@h:0", "u@h:70000", "u@h/x"])
def test_ssh_bad_shapes_refused(d, ssh):
    with pytest.raises(st.StoreError, match="사람@호스트"):
        _save(d, ssh=ssh)


def test_ssh_with_url_mode_refused(d):
    with pytest.raises(st.StoreError, match="함께 쓸 수 없다"):
        _save(d, url_mode="1", url="jdbc:postgresql://h:5432/app", ssh="esq@jump.example")


def test_old_row_without_ssh_reads_blank(d):
    row = _save(d)
    with open(os.path.join(d, st.CONNS), encoding="utf-8") as f:
        rows = json.load(f)
    for r in rows:
        r.pop("ssh", None)
    with open(os.path.join(d, st.CONNS), "w", encoding="utf-8") as f:
        json.dump(rows, f)
    assert st.list_conns(d)[0]["ssh"] == ""
    assert st.public_row(st.get_conn(row["id"], d), has_secret=False)["ssh"] == ""


def test_blank_ssh_is_direct(d):
    row = _save(d, ssh="  ")
    assert row["ssh"] == "" and "db.example" in row["effective_url"]

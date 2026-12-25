"""비밀값 보관(이슈 #20726) — `secretstore`. 값은 모두 `FAKE-` 로 시작하는 가짜다."""
import os
import stat
import subprocess
import time

import pytest

import secretstore
import wdhome

NOW = 1_800_000_000
VALUE = 'FAKE-비밀 "따옴표" \'홑\' $x\\y\n둘째 줄\n'


@pytest.fixture
def root(tmp_path):
    return str(tmp_path / "store")


def _put(root, value=VALUE, keep="8h", now=NOW):
    slot = secretstore.new_slot()
    secretstore.put(root, slot, value, keep, now=now)
    return slot


def _files(root, slot):
    return sorted(n for n in os.listdir(root) if n.startswith(slot))


def test_put_take_roundtrip(root):
    slot = _put(root)
    assert secretstore.take(root, slot, "psql", now=NOW + 1) == VALUE
    assert secretstore.info(root, slot, now=NOW + 2)["keep"] == "8h"
    assert secretstore.slots(root) == [slot]


def test_put_again_replaces_value_and_uses(root):
    slot = _put(root)
    secretstore.take(root, slot, "psql", now=NOW + 1)
    got = secretstore.put(root, slot, "FAKE-new", "1h", now=NOW + 2)
    assert got == {"at": NOW + 2, "until": NOW + 2 + 3600, "keep": "1h", "uses": []}
    assert secretstore.take(root, slot, "psql", now=NOW + 3) == "FAKE-new"


def test_one_file_does_not_show_the_value(root):
    value = "FAKE-plain-secret-0123456789"
    slot = _put(root, value)
    assert _files(root, slot) == [f"{slot}.a", f"{slot}.b", f"{slot}.json"]
    for n in os.listdir(root):
        with open(os.path.join(root, n), "rb") as f:
            assert value.encode() not in f.read()


def test_modes(root):
    old = os.umask(0)
    try:
        slot = _put(root)
        secretstore.take(root, slot, "psql", now=NOW + 1)
        work = secretstore.workdir(root)
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(root).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(work).st_mode) == 0o700
    for n in os.listdir(root):
        p = os.path.join(root, n)
        if os.path.isfile(p):
            assert stat.S_IMODE(os.stat(p).st_mode) == 0o600, n


def test_expiry(root):
    slot = _put(root)
    assert secretstore.info(root, slot, now=NOW + 28799)
    assert secretstore.info(root, slot, now=NOW + 28801) is None
    assert _files(root, slot) == []
    slot = _put(root)
    assert secretstore.take(root, slot, "psql", now=NOW + 28801) is None
    assert _files(root, slot) == []
    slot = _put(root, keep="close")
    assert secretstore.take(root, slot, "psql", now=NOW + secretstore.MAX_SEC - 1) == VALUE
    assert secretstore.info(root, slot, now=NOW + secretstore.MAX_SEC + 1) is None


def test_once_is_gone_after_take(root):
    slot = _put(root, keep="once")
    assert secretstore.take(root, slot, "psql", now=NOW + 1) == VALUE
    assert secretstore.take(root, slot, "psql", now=NOW + 2) is None
    assert _files(root, slot) == []


def test_uses_keep_time_and_first_word(root):
    slot = _put(root)
    secretstore.take(root, slot, "psql -h FAKE-host", now=NOW + 5)
    assert secretstore.info(root, slot, now=NOW + 6)["uses"] == [{"at": NOW + 5, "cmd": "psql"}]
    for i in range(60):
        secretstore.take(root, slot, "curl", now=NOW + 10 + i)
    uses = secretstore.info(root, slot, now=NOW + 100)["uses"]
    assert len(uses) == 50 and uses[-1] == {"at": NOW + 69, "cmd": "curl"}


def test_drop(root):
    slot = _put(root)
    assert secretstore.drop(root, slot) is True
    assert secretstore.drop(root, slot) is False
    assert _files(root, slot) == []


def test_missing_root_is_empty_and_not_created(root):
    slot = secretstore.new_slot()
    assert secretstore.info(root, slot) is None
    assert secretstore.take(root, slot, "psql") is None
    assert secretstore.drop(root, slot) is False
    assert secretstore.slots(root) == []
    assert secretstore.sweep_work(root) == 0
    assert not os.path.exists(root)


def test_bad_slot_and_keep_are_refused(root):
    with pytest.raises(ValueError):
        secretstore.put(root, "../x", "FAKE-abcd", "8h")
    with pytest.raises(ValueError) as e:
        secretstore.put(root, secretstore.new_slot(), "FAKE-abcd", "forever")
    assert "FAKE" not in str(e.value)


def test_clean():
    assert secretstore.clean("a\r\nb") == "a\nb\n"
    assert secretstore.clean("a\rb\n\n\n") == "a\nb\n"
    assert secretstore.clean("abcd\n") == "abcd"
    assert secretstore.clean("abcd\r\n") == "abcd"
    assert secretstore.clean("x" * 8192) == "x" * 8192
    for bad in ("FQZ", "Q" * 8193, "FQZ\0FQZ", "FQZJ\udcff"):
        with pytest.raises(ValueError) as e:
            secretstore.clean(bad)
        assert type(e.value) is ValueError          # UnicodeEncodeError 는 글자와 자리를 싣는다
        assert e.value.__context__ is None
        assert "FQ" not in str(e.value) and "QQ" not in str(e.value) and "8193" not in str(e.value)


def test_root_differs_per_db_and_refuses_live_in_pytest(tmp_path, monkeypatch):
    monkeypatch.setenv(secretstore.DIR_ENV, str(tmp_path / "given"))
    assert secretstore.root(str(tmp_path / "a.db")) == str(tmp_path / "given")
    monkeypatch.delenv(secretstore.DIR_ENV)
    with pytest.raises(wdhome.LiveStateInTest):
        secretstore.root(str(tmp_path / "a.db"))

    # 자리 계산만 따로 잰다 — 글자를 만들 뿐 파일에 닿지 않는다.
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "home"))
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    run.chmod(0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    a = secretstore._place(str(tmp_path / "a.db"))
    b = secretstore._place(str(tmp_path / "b.db"))
    assert a != b and os.path.dirname(a) == str(run / "watchdog-secret")
    assert len(os.path.basename(a)) == 12
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "home2"))
    assert secretstore._place(str(tmp_path / "a.db")) != a
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "home"))
    run.chmod(0o755)                                  # 남이 볼 수 있는 자리는 쓰지 않는다
    fallback = str(tmp_path / "home" / "secret-in" / os.path.basename(a))
    assert secretstore._place(str(tmp_path / "a.db")) == fallback
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert secretstore._place(str(tmp_path / "a.db")) == fallback


def test_half_written_is_absent(root):
    slot = _put(root)
    os.remove(os.path.join(root, f"{slot}.json"))
    assert secretstore.info(root, slot, now=NOW + 1) is None
    assert secretstore.take(root, slot, "psql", now=NOW + 1) is None
    assert secretstore.slots(root) == []
    assert _files(root, slot) == []                   # 끊긴 조각은 다시 켤 때까지 남기지 않는다


def test_sweep_work_removes_dead_pid_only(root):
    mine = secretstore.workdir(root)
    dead = os.path.join(root, "run-999999999-x")
    os.mkdir(dead)
    with open(os.path.join(dead, "key"), "w") as f:
        f.write("FAKE-key")
    assert secretstore.sweep_work(root) == 1
    assert os.path.isdir(mine) and not os.path.exists(dead)


def test_corrupted_piece_is_dropped_without_an_exception(root):
    """디코드 예외는 값 전체를 `.object` 에 싣고 다닌다 — 던지지 않고 없는 값으로 친다."""
    slot = _put(root, "FAKE-corrupt-me")
    with open(os.path.join(root, f"{slot}.b"), "rb") as f:
        mix = f.read()
    with open(os.path.join(root, f"{slot}.a"), "wb") as f:
        f.write(bytes(x ^ 0xFF for x in mix))        # XOR 하면 UTF-8 이 아닌 0xff 만 나온다
    assert secretstore.take(root, slot, "psql", now=NOW + 1) is None
    assert _files(root, slot) == []


def test_workdir_clears_what_a_killed_run_left(root):
    dead = subprocess.Popen(["true"])
    dead.wait()
    left = os.path.join(root, f"run-{dead.pid}-x")
    mine = secretstore.workdir(root)
    os.mkdir(left)
    other = secretstore.workdir(root)
    assert not os.path.exists(left) and os.path.isdir(mine) and os.path.isdir(other)


def test_sweep_work_removes_old_folder_even_if_pid_is_alive(root):
    """pid 가 다시 쓰이면 죽은 열쇠 파일이 남는다 — 최장 보관을 넘긴 것은 지운다."""
    fresh, old = secretstore.workdir(root), secretstore.workdir(root)
    then = time.time() - secretstore.MAX_SEC - 60
    os.utime(old, (then, then))
    assert secretstore.sweep_work(root) == 1
    assert os.path.isdir(fresh) and not os.path.exists(old)


def test_new_parent_is_private_and_existing_parent_is_left_alone(tmp_path):
    mask = os.umask(0)
    try:
        made = tmp_path / "watchdog-secret"
        _put(str(made / "key"))
        kept = tmp_path / "kept"
        kept.mkdir()
        kept.chmod(0o755)
        _put(str(kept / "key"))
    finally:
        os.umask(mask)
    assert stat.S_IMODE(made.stat().st_mode) == 0o700
    assert stat.S_IMODE(kept.stat().st_mode) == 0o755

"""세션 파일(`ar_state`)과 그것을 읽는 등록부(이슈 #20637) — 파일 하나가 깨져도 나머지를 센다."""
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ar_helpers  # noqa: E402
import driver  # noqa: E402
import sessguard  # noqa: E402


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(driver, "_SAID", set())
    yield ar_helpers.api_driver(monkeypatch, tmp_path)


def put(**cells):
    """이 프로세스가 감독인 산 세션 하나."""
    import ar_state
    sid = str(uuid.uuid4())
    ar_state.make_folder()
    ar_state.create({"sid": sid, "name": "가", "cwd": "/", "model": "lab/small", "phase": "up", "pid": os.getppid(),
                     "proc_start": ar_state.proc_start(os.getppid()), "end": "done", "status": "idle", "status_at": 1, "started_at": 2,
                     "asks": {}, "oc": "", "notes": [], "branches": [], "fetch_why": "", "kept": "", "note": "", **cells})
    return sid


def spoil(sid, text):
    import ar_state
    with open(ar_state.path(sid, ".json"), "w", encoding="utf-8") as f:
        f.write(text)


BROKEN = {
    "empty": lambda s: "", "half": lambda s: json.dumps(s)[:40], "not_dict": lambda s: "[1]", "null": lambda s: "null",
    "no_phase": lambda s: json.dumps({k: v for k, v in s.items() if k != "phase"}),
    "no_asks": lambda s: json.dumps({k: v for k, v in s.items() if k != "asks"}),
    "pid_text": lambda s: json.dumps({**s, "pid": "12"}), "started_text": lambda s: json.dumps({**s, "started_at": "2026-12-23"}),
    "name_null": lambda s: json.dumps({**s, "name": None}),
}


@pytest.mark.parametrize("how", BROKEN)
def test_one_broken_file_does_not_hide_the_others(api, how, capsys):
    import ar_state
    good, bad = put(), put()
    spoil(bad, BROKEN[how](ar_state.read(bad)))
    for _ in range(2):
        assert [r["sid"] for r in sessguard.registry_rows()] == [good]
    assert [r["sid"] for r in driver.live_rows(ended=True)] == [good]
    err = capsys.readouterr().err
    assert err.count(bad) == 1 and "산 세션은 하나" in err      # 한 번만 말하고, 무엇을 못 보는지 말한다
    # 다른 세션의 주인을 묻는 일은 이 파일을 안 거친다
    assert driver.owner(str(uuid.uuid4())) is None and driver.owner("deadbeef") is None and driver.owner(good).NAME == "api"
    # 그 세션 자신을 물으면 「모른다」다. Claude 몫(None)으로 접지 않는다
    if how not in ("no_asks", "pid_text", "started_text", "name_null"):
        with pytest.raises(driver.DriverError):
            driver.owner(bad)
    os.unlink(ar_state.path(bad, ".json"))


def test_healthy_files_say_nothing(api, capsys):
    a, b = put(started_at=5), put(phase="boot")
    assert [r["sid"] for r in driver.live_rows(ended=True)] == [a] and b != a
    assert capsys.readouterr().err == ""


def test_unreadable_folder_still_raises(api, monkeypatch):
    import ar_state
    put()
    real = os.listdir

    def no(p="."):
        if str(p) == ar_state.folder():
            raise PermissionError(13, "거절", p)
        return real(p)
    monkeypatch.setattr(os, "listdir", no)
    with pytest.raises(sessguard.RegistryError):
        sessguard.registry_rows()


@pytest.mark.parametrize("code, raises", [(24, True), (23, True), (13, False), (5, False)])
def test_running_out_of_handles_is_not_a_broken_file(api, monkeypatch, code, raises):
    """파일 번호가 모자란 것은 모든 파일이 못 읽히는 일이라 「산 세션이 없다」로 접지 않는다."""
    import ar_state
    bad, good = sorted((put(), put()))
    real = ar_state.read

    def read(sid):
        if sid == bad:
            raise OSError(code, "x")
        return real(sid)
    monkeypatch.setattr(ar_state, "read", read)
    if raises:
        with pytest.raises(sessguard.RegistryError):
            sessguard.registry_rows()
    else:
        assert [r["sid"] for r in sessguard.registry_rows()] == [good]


def test_session_file_reaches_the_disk_before_its_name(api, monkeypatch):
    import ar_state
    seen, sync, rename = [], os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (seen.append(os.fstat(fd).st_size), sync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append(b), rename(a, b))[1])
    sid = put()
    p = ar_state.path(sid, ".json")
    assert seen == [os.path.getsize(p), p] and seen[0] > 0

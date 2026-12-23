"""팀 서버의 폰 앱 파일(`server/appfile.py`, 이슈 #20594 판 5) — 올리기의 거절, 앞 판 하나, 되돌리기 뒤의 번호, 동시 쓰기, 셸 명령."""
import hashlib
import io
import json
import os
import stat
import subprocess
import sys

import pytest

import state_backup
import tracker

from server import appfile

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def apk(tag, size=5000):
    return (appfile.MAGIC + tag.encode() + os.urandom(16)).ljust(size, b".")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def put(code, data=None, *, version=None, note="", digest=None):
    data = apk(str(code)) if data is None else data
    return appfile.put(io.BytesIO(data), version or f"0.{code}", code, digest or sha(data), note)


def names():
    return sorted(n for n in os.listdir(appfile.app_dir()) if n != ".lock")


def code_now():
    info = appfile.current()
    return info and info["code"]


# ── 올리기와 읽기 ─────────────────────────────────────────────────────

def test_nothing_uploaded_is_none():
    assert appfile.current() is None
    assert not os.path.exists(appfile.app_dir())            # 읽기는 폴더를 만들지 않는다


def test_put_then_current():
    data = apk("a")
    info = appfile.put(io.BytesIO(data), "0.4.1", 6, sha(data).upper(), " 알림이 안 오던 것을 고쳤다 ")
    assert info == appfile.current()
    assert {k: info[k] for k in ("version", "code", "sha256", "bytes", "note")} == {
        "version": "0.4.1", "code": 6, "sha256": sha(data), "bytes": len(data), "note": "알림이 안 오던 것을 고쳤다"}
    assert info["path"] == os.path.join(os.path.dirname(tracker.DB_PATH), "app", "6.apk")
    assert open(info["path"], "rb").read() == data and len(info["at"]) == 19
    raw = json.load(open(appfile.state_path(), encoding="utf-8"))
    assert (raw["code"], raw["prev"], raw["top"]) == (6, None, 6)


def test_modes_are_private():
    old = os.umask(0)
    try:
        put(1)
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(appfile.app_dir()).st_mode) == 0o700
    for name in os.listdir(appfile.app_dir()):
        assert stat.S_IMODE(os.stat(os.path.join(appfile.app_dir(), name)).st_mode) == 0o600, name


def test_current_is_read_every_time():
    put(1)
    assert code_now() == 1
    put(2)
    assert code_now() == 2


def test_current_none_when_file_is_missing_or_another_size():
    info = put(1)
    with open(info["path"], "ab") as f:
        f.write(b"x")
    assert appfile.current() is None
    os.remove(info["path"])
    assert appfile.current() is None
    os.mkdir(info["path"])
    assert appfile.current() is None


@pytest.mark.parametrize("change", [
    {"version": "1"}, {"version": "../1.2"}, {"version": 3}, {"code": "6"}, {"code": True}, {"code": 0}, {"code": None},
    {"sha256": "x"}, {"bytes": "9"}, {"bytes": True}, {"at": None}, {"note": "a\nb"}, {"note": 5}])
def test_current_none_when_a_field_is_malformed(change):
    put(6)
    raw = json.load(open(appfile.state_path(), encoding="utf-8"))
    with open(appfile.state_path(), "w", encoding="utf-8") as f:
        json.dump({**raw, **change}, f)
    assert appfile.current() is None


@pytest.mark.parametrize("text", ["", "{", "[]", "null", "3", '"글"', "[" * 100000, '{"code": 6}'])
def test_malformed_state_reads_as_none_and_refuses_writes(text):
    put(6)
    with open(appfile.state_path(), "w", encoding="utf-8") as f:
        f.write(text)
    assert appfile.current() is None
    assert appfile.status()["broken"]
    for work in (lambda: put(7), appfile.back):             # 모르는 채 덮으면 여태 올린 가장 큰 번호를 잃는다
        with pytest.raises(appfile.Refused, match="release.json"):
            work()
    assert open(appfile.state_path(), encoding="utf-8").read() == text


def test_hand_written_state_without_prev_and_top():
    data = apk("h")
    os.makedirs(appfile.app_dir())
    with open(appfile.path_for(4), "wb") as f:
        f.write(data)
    with open(appfile.state_path(), "w", encoding="utf-8") as f:
        json.dump({"version": "0.4", "code": 4, "sha256": sha(data), "bytes": len(data), "at": "t"}, f)
    assert code_now() == 4 and appfile.current()["note"] == ""
    with pytest.raises(appfile.Refused):
        put(4)
    assert put(5)["code"] == 5 and names() == ["4.apk", "5.apk", "release.json"]


# ── 거절 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw", [
    {"version": "1"}, {"version": "1.2.3.4.5"}, {"version": "1.2a"}, {"version": "v1.2"}, {"version": "1.2\n"},
    {"version": "１.２"}, {"code": 0}, {"code": -1}, {"code": True}, {"code": "7"}, {"code": 2 ** 31},
    {"sha256": "0" * 63}, {"sha256": "g" * 64}, {"sha256": None},
    {"note": "a\nb"}, {"note": "a\tb"}, {"note": "a\x1b[1mb"}, {"note": "a\u2028b"}, {"note": "a\udc80"}, {"note": "가" * 201}])
def test_bad_fields_are_refused_before_reading(kw):
    data = apk("a")

    class Untouched:
        def read(self, n):
            raise AssertionError("꼴이 틀리면 본문을 읽지 않는다")

    args = {"version": "0.7", "code": 7, "sha256": sha(data), "note": "", **kw}
    with pytest.raises(appfile.Refused):
        appfile.put(Untouched(), **args)
    assert appfile.current() is None


@pytest.mark.parametrize("version", ["1.2", "0.4.1", "1.2.3.4"])
def test_good_versions(version):
    assert put(1, version=version, note="가" * 200)["version"] == version


@pytest.mark.parametrize("code", [5, 6])
def test_lower_or_same_code_is_refused_before_reading(code):
    put(6)

    class Untouched:
        def read(self, n):
            raise AssertionError("번호가 낮으면 본문을 읽지 않는다")

    with pytest.raises(appfile.Refused, match="6"):
        appfile.put(Untouched(), "0.9", code, "0" * 64, "")
    assert code_now() == 6


@pytest.mark.parametrize("data", [b"", b"PK", b"PK\x05\x06" + b"." * 100, b"<html>" * 20])
def test_not_an_apk_is_refused(data):
    put(1)
    with pytest.raises(appfile.Refused):
        put(2, data)
    assert code_now() == 1 and names() == ["1.apk", "release.json"]


def test_wrong_sha_and_cut_upload_are_refused():
    put(1)
    data = apk("b")
    for sent in (data[:-1], data + b"x"):
        with pytest.raises(appfile.Refused, match="sha256"):
            put(2, sent, digest=sha(data))
    assert code_now() == 1 and names() == ["1.apk", "release.json"]


def test_too_big_stops_at_the_cap(monkeypatch):
    monkeypatch.setattr(appfile, "MAX_BYTES", 3000)
    monkeypatch.setattr(appfile, "PIECE", 1000)
    data = apk("c", 3000)
    assert put(1, data)["bytes"] == 3000                    # 상한까지는 받는다
    src = io.BytesIO(apk("d", 50000))
    with pytest.raises(appfile.Refused, match="상한"):
        appfile.put(src, "0.2", 2, "0" * 64)
    assert src.tell() == 4000                               # 넘은 조각에서 멈췄다 — 끝까지 읽지 않는다
    assert names() == ["1.apk", "release.json"]


def test_reads_in_pieces_even_when_short():
    data = apk("s", 3 * appfile.PIECE + 7)
    asked = []

    class Slow(io.BytesIO):
        def read(self, n=-1):
            asked.append(n)
            return super().read(min(n, 3) if len(asked) < 4 else n)      # 첫 글자 넷도 나뉘어 온다

    assert appfile.put(Slow(data), "0.1", 1, sha(data))["bytes"] == len(data)
    assert set(asked) == {appfile.PIECE}


def test_a_failed_stream_leaves_nothing():
    put(1)

    class Broken:
        n = 0

        def read(self, n):
            self.n += 1
            if self.n == 1:
                return apk("e")
            raise OSError("끊겼다")

    with pytest.raises(OSError):
        appfile.put(Broken(), "0.2", 2, "0" * 64)
    assert code_now() == 1 and names() == ["1.apk", "release.json"]


def test_state_write_failure_keeps_the_current_version(monkeypatch):
    put(1)
    real = os.replace

    def fail(src, dst):
        if dst == appfile.state_path():
            raise OSError("디스크가 찼다")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        put(2)
    monkeypatch.setattr(os, "replace", real)
    assert code_now() == 1 and names() == ["1.apk", "release.json"]
    assert put(2)["code"] == 2                              # 실패한 번호는 다시 올릴 수 있다


# ── 앞 판과 되돌리기 ──────────────────────────────────────────────────

def test_keeps_exactly_one_previous():
    for code in (1, 2, 3):
        put(code)
    assert names() == ["2.apk", "3.apk", "release.json"]
    st = appfile.status()
    assert (st["current"]["code"], st["prev"]["code"], st["top"], st["broken"]) == (3, 2, 3, False)


def test_leftovers_are_swept_and_strangers_are_kept():
    put(1)
    d = appfile.app_dir()
    for name in (".up-dead", ".release-dead", "99.apk", "0.apk", "메모.txt"):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"x")
    put(2)
    assert names() == ["1.apk", "2.apk", "release.json", "메모.txt"]


def test_back_then_put_needs_more_than_the_highest_code_ever():
    first = put(6, note="첫 판")
    put(8)
    info = appfile.back()
    assert info == appfile.current() == first               # 올린 때와 바뀐 것도 그 판의 것이다
    assert names() == ["6.apk", "release.json"]
    for code in (7, 8):                                     # 8 을 깐 폰은 7 도 8 도 덮어 깔지 못한다
        with pytest.raises(appfile.Refused, match="8"):
            put(code)
    assert code_now() == 6
    put(9)
    assert names() == ["6.apk", "9.apk", "release.json"]
    assert appfile.back()["code"] == 6
    with pytest.raises(appfile.Refused, match="9"):
        put(9)


def test_back_twice_does_not_bring_the_withdrawn_one_back():
    put(1)
    put(2)
    appfile.back()
    with pytest.raises(appfile.Refused, match="앞 판이 없다"):
        appfile.back()
    assert code_now() == 1


def test_back_without_a_previous_file():
    with pytest.raises(appfile.Refused):
        appfile.back()
    put(1)
    put(2)
    os.remove(appfile.path_for(1))
    with pytest.raises(appfile.Refused):
        appfile.back()
    assert code_now() == 2 and appfile.status()["prev"] is None


def test_put_over_a_lost_current_keeps_the_good_previous():
    put(1)
    put(2)
    os.remove(appfile.path_for(2))
    put(3)
    assert names() == ["1.apk", "3.apk", "release.json"] and appfile.back()["code"] == 1


# ── 동시 쓰기 ─────────────────────────────────────────────────────────

def test_put_and_back_do_not_interleave():
    put(1)
    put(2)
    data = apk("f")
    seen = []

    class During(io.BytesIO):
        def read(self, n=-1):
            if not seen:
                for work in (lambda: put(4), appfile.back):
                    with pytest.raises(appfile.Refused, match="돌고 있다"):
                        work()
                seen.append(code_now())                     # 읽기는 막히지 않고 옛 판이다
            return super().read(n)

    appfile.put(During(data), "0.3", 3, sha(data))
    assert seen == [2] and code_now() == 3
    assert put(4)["code"] == 4                              # 잠금이 풀렸다


def test_open_download_survives_two_more_puts():
    data = apk("g")
    with open(put(1, data)["path"], "rb") as f:
        put(2)
        put(3)
        assert not os.path.exists(appfile.path_for(1)) and f.read() == data


def test_not_in_the_server_backup():
    paths = [p for _k, _n, p, _t in state_backup.server_sources()]
    assert not any(appfile.app_dir() == p or appfile.app_dir().startswith(p + "/") for p in paths)


# ── 셸 명령 ───────────────────────────────────────────────────────────

def test_cli_round_trip(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["HOME"] = str(tmp_path)

    def run(*args, data=b""):
        p = subprocess.run([sys.executable, os.path.join(WD, "bin", "watchdog-server"), "app", *args], input=data,
                           capture_output=True, env=env, timeout=120)
        return p.returncode, p.stdout.decode(), p.stderr.decode()

    def cli_put(code, data, *, digest=None, note=""):
        return run("put", "--version", f"0.{code}", "--code", str(code), "--sha256", digest or sha(data), "--note", note, data=data)

    assert run("show") == (0, "아직 올린 앱이 없다\n", "")
    assert run("back")[0] == 1
    a, b = apk("1"), apk("2")
    rc, out, err = cli_put(6, a, note="첫 판")
    assert rc == 0 and "0.6" in out and "첫 판" in out, err
    folder = tmp_path / ".watchdog-server" / "app"
    assert (folder / "6.apk").read_bytes() == a
    rc, _out, err = cli_put(7, b, digest="0" * 64)
    assert rc == 1 and err.startswith("실패: ") and "sha256" in err and "Traceback" not in err
    assert cli_put(7, b)[0] == 0
    rc, out, _err = run("show")
    assert rc == 0 and "지금 판: 0.7" in out and "앞 판: 0.6" in out and sha(b) in out and "8 부터" in out
    assert "0.6" in run("back")[1]
    assert cli_put(7, b)[0] == 1
    (folder / "6.apk").unlink()
    rc, out, err = run("show")
    assert rc == 1 and "release.json" in err and "8 부터" in out
    assert not (tmp_path / ".watchdog-server" / "tracker.db").exists()      # DB 를 열지 않는다

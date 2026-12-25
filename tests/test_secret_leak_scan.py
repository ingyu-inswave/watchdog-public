"""새는 자리 하네스의 스캐너(`tests/live/secret_leak_scan.py`, 이슈 #20726). 스캐너가 눈이 멀면 하네스의 0 건이 거짓이 된다."""
import base64
import gzip
import importlib.util
import io
import os
import sqlite3
import tarfile

import pytest

_SCAN = os.path.join(os.path.dirname(__file__), "live", "secret_leak_scan.py")
if not os.path.isfile(_SCAN):
    pytest.skip("발행 트리는 tests/live 를 싣지 않는다", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("secret_leak_scan", _SCAN)
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

VALUE = "FAKE-9d2c@!' x/y+z"


@pytest.fixture
def run(tmp_path, capsys):
    """(종료 코드, 출력) — 값 파일과 양성 표본을 붙여 부른다."""
    value = tmp_path / "value"
    value.write_text(VALUE)
    planted = tmp_path / "planted"
    planted.write_bytes(base64.b64encode(VALUE.encode()))

    def go(*places, positive=planted):
        code = scan.main(["scan", "--value-file", str(value), "--positive", str(positive), *map(str, places)])
        out = capsys.readouterr().out
        assert VALUE not in out and base64.b64encode(VALUE.encode()).decode() not in out
        return code, out
    return go


def _row(out, name):
    return next(line for line in out.splitlines() if line.startswith(f"| {name} |")).split("|")[3].strip()


def test_clean_place_is_zero(tmp_path, run):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "f").write_text("아무것도 없다")
    code, out = run(f"빈 곳={tmp_path / 'd'}")
    assert code == 0 and _row(out, "빈 곳") == "0"


@pytest.mark.parametrize("data", [
    VALUE.encode(),
    b"Basic " + base64.b64encode(b"user:" + VALUE.encode()),
    VALUE.encode().hex().encode(),
    VALUE.encode("utf-16-le"),
], ids=["원문", "base64", "16진", "utf16"])
def test_finds_forms_in_files(tmp_path, run, data):
    (tmp_path / "log").write_bytes(b"head\n" + data + b"\ntail\n")
    code, out = run(f"로그={tmp_path / 'log'}")
    assert code == 1 and _row(out, "로그") == "1"


@pytest.mark.parametrize("line", [
    b"GET /x?k=FAKE-9d2c%40!%27%20x%2Fy%2Bz HTTP/1.1",        # 브라우저 주소 — `!` 는 두고 `'` 는 바꾼다
    b"k=FAKE-9d2c%40!%27+x/y%2Bz",
], ids=["주소", "폼"])
def test_finds_mixed_percent_encoding(tmp_path, run, line):
    (tmp_path / "log").write_bytes(line)
    code, out = run(f"로그={tmp_path / 'log'}")
    assert code == 1 and _row(out, "로그") == "1"


def test_finds_multiline_value_with_crlf(tmp_path, capsys):
    value = tmp_path / "value"
    value.write_text("FAKE-line-one\nFAKE-line-two\n")
    log = tmp_path / "log"
    log.write_bytes(b"FAKE-line-one\r\nFAKE-line-two\r\n")
    assert scan.main(["scan", "--value-file", str(value), "--positive", str(value), str(log)]) == 1
    assert "FAKE" not in capsys.readouterr().out


def test_sqlite_cell_split_over_pages(tmp_path):
    # 긴 값은 넘침 쪽에 잘려 적혀 파일 바이트에는 이어져 있지 않다 — 칸 값으로 읽어야 잡힌다
    value = "FAKE-" + "".join(f"{i:05d}" for i in range(1500))
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t(v)")
    conn.execute("INSERT INTO t VALUES(?)", (value,))
    conn.commit()
    conn.close()
    pats = scan.patterns(value)
    assert not scan.hits(db.read_bytes(), pats)
    assert scan.scan("db", str(db), [pats]).total == 1


def _wal_db(path):
    """값이 아직 WAL 에만 있는 DB — 연결을 연 채로 돌려준다."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t(v)")
    conn.execute("INSERT INTO t VALUES(?)", (VALUE,))
    conn.commit()
    return conn


def test_finds_value_only_in_wal(tmp_path, run):
    db = tmp_path / "t.db"
    conn = _wal_db(db)
    try:
        assert VALUE.encode() not in db.read_bytes()
        code, out = run(f"DB={db}")
    finally:
        conn.close()
    assert code == 1 and "t.db-wal" in out


def test_looks_inside_gzip_and_tar_gz(tmp_path, run):
    (tmp_path / "one.gz").write_bytes(gzip.compress(f"x {VALUE} y".encode()))
    inner = tmp_path / "in.db"
    conn = sqlite3.connect(inner)
    conn.execute("CREATE TABLE t(v)")
    conn.execute("INSERT INTO t VALUES(?)", (VALUE,))
    conn.commit()
    conn.close()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        tar.add(inner, arcname="backup/in.db")
    (tmp_path / "all.tar.gz").write_bytes(gzip.compress(packed.getvalue()))
    inner.unlink()
    for name in ("one.gz", "all.tar.gz"):
        code, out = run(f"백업={tmp_path / name}")
        assert code == 1, name
        assert int(_row(out, "백업")) >= 1


def test_value_in_file_name_is_counted_and_hidden(tmp_path, run):
    d = tmp_path / "d"
    d.mkdir()
    name = base64.urlsafe_b64encode(VALUE.encode()).decode()
    (d / name).write_text("x")
    code, out = run(f"이름={d}")
    assert code == 1 and name not in out and "[가림: 값1]" in out


def test_missing_and_unreadable_are_not_measured(tmp_path, run):
    (tmp_path / "bad.gz").write_bytes(b"\x1f\x8b\x08\x00broken")
    code, out = run(f"없는 곳={tmp_path / 'nope'}", f"깨진 곳={tmp_path / 'bad.gz'}")
    assert code == 3
    assert _row(out, "없는 곳").startswith("못 잼") and _row(out, "깨진 곳").startswith("못 잼")


def test_fails_when_positive_sample_is_not_found(tmp_path, run):
    blank = tmp_path / "blank"
    blank.write_text("표본이 비었다")
    (tmp_path / "log").write_text("x")
    code, out = run(tmp_path / "log", positive=blank)
    assert code == 2 and "양성 표본을 못 찾았다" in out


def test_positive_sample_is_required(tmp_path):
    value = tmp_path / "value"
    value.write_text(VALUE)
    with pytest.raises(SystemExit) as e:
        scan.main(["scan", "--value-file", str(value), str(tmp_path)])
    assert e.value.code == 2

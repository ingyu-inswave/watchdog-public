import os

import pytest

import talkflow
import talk_data as tk
import transcript
import transcript_data as td


def _th(n, sec, seam="launch", path="/x"):
    return {"n": n, "at": tk.loc(sec), "ms": tk.ms(sec), "seam": seam, "path": path, "sid8": f"{n:08x}"}


def test_window_starts_at_last_session_and_older_skips_expired_runs():
    th = [_th(1, 0), _th(2, 100, "expired", None), _th(3, 200, "expired", None), _th(4, 300)]
    w = talkflow.window(th, tk.loc(-50))
    assert w["start"] == tk.loc(300) and [t["n"] for t in w["in"]] == [4]
    w2 = talkflow.window(th, tk.loc(-50), frm=w["start"])
    assert w2["next"] == tk.loc(0) and [t["n"] for t in w2["folded"]] == [2, 3]
    w3 = talkflow.window(th, tk.loc(-50), frm=tk.loc(0))
    assert w3["next"] == tk.loc(-50) and not w3["first"]
    assert talkflow.window(th, tk.loc(-50), frm=tk.loc(-50))["first"] is True


def test_parse_cursors_reject_junk():
    assert talkflow.parse_from("s:abcd1234") == "s:abcd1234" and talkflow.parse_from("../x") == ""
    assert talkflow.parse_before("abcd1234:10,abcd1234:5,zz:1,ffffffff:7") == {"abcd1234": 5, "ffffffff": 7}


def test_read_cap_cuts_and_reports_range(tmp_path):
    rows = [td.answer("가" * 2000, ts=tk.z(i)) for i in range(4000)]          # 약 24MB
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines(rows))
    got, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False)
    assert cut is not None and 0 < cut["offset"] < os.path.getsize(p)
    assert cut["first_ms"] == transcript._ms(got[0]["timestamp"]) > tk.ms(0)
    assert os.path.getsize(p) - cut["offset"] <= talkflow.READ_CAP
    full, cut2 = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=True)
    assert cut2 is None and len(full) == 4000


def test_stale_before_cursor_falls_back(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines([td.answer("a", ts=tk.z(1)), td.answer("b", ts=tk.z(2))]))
    got, _ = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False, start=10 ** 9)
    assert [r["timestamp"] for r in got] == [tk.z(1), tk.z(2)]


# --- 사전 점검 판정 C6·C10 과 경계 ---

def test_cut_offset_fed_back_as_cursor_reads_the_earlier_part(tmp_path):
    """C6 — 커서는 잘린 자리다. 그 앞 8MB 부터 끝까지 읽으니 첫 행이 앞서고, 또 잘리면 새 자리가 더 작다."""
    rows = [td.answer("가" * 2000, ts=tk.z(i)) for i in range(4000)]          # 약 24MB
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines(rows))
    got, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False)
    got2, cut2 = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False, start=cut["offset"])
    assert transcript._ms(got2[0]["timestamp"]) < transcript._ms(got[0]["timestamp"])
    assert got2[-1]["timestamp"] == tk.z(3999)                                 # 끝까지 읽는다
    assert cut2 is not None and cut2["offset"] < cut["offset"]
    assert cut2["first_ms"] == transcript._ms(got2[0]["timestamp"])
    assert cut["offset"] - cut2["offset"] <= talkflow.READ_CAP               # 상한은 새로 읽는 앞쪽 몫에만
    got3, cut3 = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False, start=cut2["offset"])
    assert cut3 is None and len(got3) == 4000                                 # 0 바이트에 닿으면 접힘 없음


def test_full_read_keeps_rows_before_since(tmp_path):
    """C10 — 마지막 세션은 기록 전부를 읽는다(`since_ms` 로 거르지 않는다)."""
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines([td.answer("old", ts=tk.z(-100)), td.answer("new", ts=tk.z(10))]))
    full, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=True)
    assert [r["timestamp"] for r in full] == [tk.z(-100), tk.z(10)] and cut is None
    part, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False)
    assert [r["timestamp"] for r in part] == [tk.z(10)] and cut is None


def test_tail_read_stops_once_it_passes_since_and_drops_partial_line(tmp_path):
    """끝에서 STEP 씩 넓히다 창 시작 앞 행을 만나면 멈춘다 — 상한 전이라 접힘이 없고, 잘린 첫 줄은 버린다."""
    rows = [td.answer("나" * 1000, ts=tk.z(i)) for i in range(1000)]          # 약 3MB
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines(rows))
    got, cut = talkflow.read_rows(str(p), since_ms=tk.ms(900), full=False)
    assert cut is None and [r["timestamp"] for r in got] == [tk.z(i) for i in range(900, 1000)]
    got, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False, cap=talkflow.STEP)
    assert cut is not None and all(r["message"]["content"][1]["text"] == "나" * 1000 for r in got)
    assert cut["first_ms"] == transcript._ms(got[0]["timestamp"])


def test_read_starting_on_a_line_boundary_keeps_that_line(tmp_path):
    """읽기 시작이 줄 머리에 딱 떨어지면 그 줄은 잘린 줄이 아니다."""
    one = td.lines([td.answer("x", ts=tk.z(1))]).encode()
    p = tmp_path / "s.jsonl"
    p.write_bytes(one + td.lines([td.answer("y", ts=tk.z(2)), td.answer("z", ts=tk.z(3))]).encode())
    size = os.path.getsize(p)
    got, cut = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=False, cap=size - len(one))
    assert [r["timestamp"] for r in got] == [tk.z(2), tk.z(3)]
    assert cut == {"offset": len(one), "first_ms": tk.ms(2)}


def test_missing_file_reads_nothing(tmp_path):
    assert talkflow.read_rows(str(tmp_path / "none.jsonl"), since_ms=0, full=True) == ([], None)


def test_read_cache_follows_file_changes(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines([td.answer("a", ts=tk.z(1))]))
    got, _ = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=True)
    with open(p, "a") as f:
        f.write(td.lines([td.answer("b", ts=tk.z(2))]))
    got2, _ = talkflow.read_rows(str(p), since_ms=tk.ms(0), full=True)
    assert len(got) == 1 and len(got2) == 2


def test_window_takes_overlapping_older_session_by_transcript_mtime(tmp_path):
    """겹쳐 돈 앞 세션 — 시작은 창 앞이지만 기록이 창 시작 뒤에도 쓰였다. 기록을 못 읽으면 겹침이 아니다."""
    p = tmp_path / "a.jsonl"
    p.write_text("{}\n")
    os.utime(p, (tk.T0 + 400, tk.T0 + 400))
    th = [_th(1, 0, path=str(p)), _th(2, 100, path=str(tmp_path / "gone.jsonl")), _th(3, 300)]
    w = talkflow.window(th, tk.loc(-50))
    assert [t["n"] for t in w["in"]] == [1, 3] and w["next"] == tk.loc(100)


def test_window_session_and_from_session_cursor():
    th = [_th(1, 0), _th(2, 100), _th(3, 300)]
    w = talkflow.window(th, tk.loc(-50), session="00000002")
    assert w["start"] == tk.loc(100) and [t["n"] for t in w["in"]] == [2] and w["next"] == tk.loc(0)
    with pytest.raises(KeyError):
        talkflow.window(th, tk.loc(-50), session="deadbeef")
    w = talkflow.window(th, tk.loc(-50), frm="s:00000002")
    assert w["start"] == tk.loc(100) and [t["n"] for t in w["in"]] == [2, 3]


def test_window_without_threads_starts_at_issue_creation():
    w = talkflow.window([], tk.loc(-50))
    assert w == {"start": tk.loc(-50), "next": None, "first": True, "in": [], "folded": []}


def test_window_folds_expired_runs_back_to_issue_creation():
    th = [_th(1, 0, "expired", None), _th(2, 300)]
    w = talkflow.window(th, tk.loc(-50))
    assert w["next"] == tk.loc(-50) and [t["n"] for t in w["folded"]] == [1]


def test_parse_before_keeps_at_most_before_max_sessions():
    raw = ",".join(f"{i:08x}:{i}" for i in range(talkflow.BEFORE_MAX + 3))
    got = talkflow.parse_before(raw)
    assert len(got) == talkflow.BEFORE_MAX and "00000000" in got
    assert talkflow.parse_before("") == {} and talkflow.parse_before("ABCD1234:1") == {}
    assert talkflow.parse_from("2026-12-02T10:00:00") == "2026-12-02T10:00:00"
    assert talkflow.parse_from("2026-12-02T10:00") == "" and talkflow.parse_from("s:abcd123") == ""


def test_read_cache_keeps_a_byte_budget(tmp_path, monkeypatch):
    """캐시는 읽은 바이트 합을 예산 안에 둔다 — 넘으면 오래 안 쓴 것부터 버리고, 혼자 넘는 읽기는 두지 않는다."""
    import collections
    monkeypatch.setattr(talkflow, "_cache", collections.OrderedDict())
    monkeypatch.setattr(talkflow, "_cache_bytes", 0)
    a, b, c = tmp_path / "a.jsonl", tmp_path / "b.jsonl", tmp_path / "c.jsonl"
    a.write_text(td.lines([td.answer("a", ts=tk.z(1))]))
    b.write_text(td.lines([td.answer("b", ts=tk.z(2))]))
    c.write_text(td.lines([td.answer("c" * 500, ts=tk.z(3))]))
    sa, sb = os.path.getsize(a), os.path.getsize(b)
    monkeypatch.setattr(talkflow, "_CACHE_BYTES", sa + sb - 1)
    assert os.path.getsize(c) > talkflow._CACHE_BYTES
    talkflow.read_rows(str(a), since_ms=0, full=True)
    talkflow.read_rows(str(b), since_ms=0, full=True)
    assert [k[0] for k in talkflow._cache] == [str(b)] and talkflow._cache_bytes == sb
    got, _ = talkflow.read_rows(str(c), since_ms=0, full=True)
    assert len(got) == 1 and [k[0] for k in talkflow._cache] == [str(b)] and talkflow._cache_bytes == sb

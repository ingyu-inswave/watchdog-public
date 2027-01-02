"""말을 놓친 자리를 가리는 기록(이슈 #20871) — 숫자만 남고, 소리는 허락한 통화 하나에서만 남는다."""
import json
import os
import stat
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
import call_trace  # noqa: E402
from test_call_room import Q, Call  # noqa: E402


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    return tmp_path


def _rows(home):
    return [json.loads(ln) for ln in (home / "call-trace.jsonl").read_text(encoding="utf-8").splitlines()]


def test_a_call_leaves_numbers_and_never_words(home):
    t = call_trace.Trace("c1", 7, "폰", {"echoCancellation": True, "label": "마이크" * 40, "at": "ear", "몰래": "글"}, clock=lambda: 5.0)
    c = Call(trace=t)
    c.ev("level", db=[-60, -50, -30, -20], voiced=1.2)
    c.hear(Q)
    c.ev("voice", on=True)
    c.ev("voice", on=False)                                       # 글이 안 나온 말
    c.act("end")
    row, = _rows(home)
    assert row["why"] == "user" and row["iid"] == 7 and set(row["mic"]) == {"echoCancellation", "label", "at"} and row["mic"]["at"] == "ear" and len(row["mic"]["label"]) == 60
    kinds = [r[1] for r in row["rows"]]
    assert kinds.count("voice") == 4 and kinds.count("end") == 1 and [r[2] for r in row["rows"] if r[1] == "end"] == [{"chars": len(Q), "mine": True}]
    assert [0, "level", {"db": [-60, -50, -30, -20], "voiced": 1.2}] in row["rows"]
    raw = (home / "call-trace.jsonl").read_text(encoding="utf-8")
    assert "어디까지" not in raw and "듣고" not in raw
    assert not (home / "call-keep").exists() and stat.S_IMODE((home / "call-trace.jsonl").stat().st_mode) == 0o600


def test_lost_and_late_pieces_are_counted(home):
    c = Call(trace=call_trace.Trace("c1", 7, "폰"))
    for seq in (1, 2, 5):
        c.r._post("up", c.r.cid, seq, b"x")
    c.pass_(1.5)
    c.r._post("up", c.r.cid, 3, b"x")
    c.r.pump()
    c.act("end")
    rows = [r[1:] for r in _rows(home)[0]["rows"]]
    assert ["skip", {"n": 2}] in rows and ["late", {"seq": 3}] in rows


def test_only_the_newest_calls_stay(home, monkeypatch):
    monkeypatch.setattr(call_trace, "KEEP", 3)
    for n in range(5):
        call_trace.Trace(f"c{n}", n + 1, "폰").close("user")
    assert [r["call"] for r in _rows(home)] == ["c2", "c3", "c4"]


def test_sound_is_kept_for_the_one_allowed_call_only(home):
    def run(name, iid):
        t = call_trace.Trace(name, iid, "폰")
        t.part(1, b"abc")
        t.part(2, b"")
        t.close("user")
    run("a", 7)
    assert not (home / "call-keep").exists()                      # 허락이 없으면 자리도 안 만든다
    assert call_trace.main(["--keep-next", "7"]) == 0
    run("b", 8)                                                   # 다른 이슈의 통화는 표식을 안 쓴다
    run("c", 7)
    run("d", 7)
    kept = home / "call-keep" / "c.parts"
    assert os.listdir(home / "call-keep") == ["c.parts"] and [p[1:] for p in call_trace.parts(kept)] == [(1, b"abc"), (2, b"")]
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert call_trace.main(["--drop"]) == 0 and os.listdir(home / "call-keep") == []


def test_an_old_allowance_is_not_used(home):
    call_trace.main(["--keep-next", "7"])
    flag = home / "call-keep" / "next"
    os.utime(flag, (1, 1))
    t = call_trace.Trace("a", 7, "폰")
    t.part(1, b"abc")
    t.close("user")
    assert os.listdir(home / "call-keep") == []


def test_a_late_close_writes_where_the_call_began(home, tmp_path, monkeypatch):
    t = call_trace.Trace("c1", 7, "폰")
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "other"))
    (tmp_path / "other").mkdir()
    t.close("user")
    assert (home / "call-trace.jsonl").exists() and not (tmp_path / "other" / "call-trace.jsonl").exists()

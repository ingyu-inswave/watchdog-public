"""outpulse.py — 대화 기록에서 새로 붙은 줄만 읽어 출력량과 움직임을 내는 셈(이슈 #20699)."""
import datetime
import os
import re

import pytest

import outpulse
import transcript
import transcript_data as td
from transcript_data import T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = "2026-09-30"


def at(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def said(mid, out, ts=T(1)):
    row = td.answer("말", ts=ts, usage={"input_tokens": 3, "output_tokens": out})
    row["message"]["id"] = mid
    return row


def add(path, rows):
    with open(path, "a", encoding="utf-8") as f:
        f.write(td.lines(rows))


@pytest.fixture
def log(tmp_path, monkeypatch):
    """빈 기록 하나. 기억은 시험마다 새로 시작한다."""
    path = tmp_path / f"{td.SID}.jsonl"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(path) if path.exists() else None)
    monkeypatch.setattr(outpulse, "_SEEN", {})
    return path


def look(now=T(59)):
    return outpulse.facts(td.SID, at(now))


# ── 출력 셈 ──

def test_same_message_counted_once(log):
    add(log, [said("m1", 10, T(1)), said("m1", 10, T(2)), said("m1", 25, T(3))])
    f = look()
    assert f.out == 25 and sum(f.bars) == 25
    assert f.last == at(T(3)) and f.first == at(T(1)) and f.moved == at(T(3))


def test_a_message_that_grows_between_two_reads_adds_only_the_rest(log):
    add(log, [said("m1", 10)])
    assert look().out == 10
    add(log, [said("m1", 25), said("m2", 5)])
    assert look().out == 30


def test_only_new_bytes_are_read(log):
    add(log, [said("m1", 10), said("m2", 20)])
    look()
    before = outpulse.reads()
    look()
    assert outpulse.reads() == before
    more = [said("m3", 5)]
    add(log, more)
    assert look().out == 35
    assert outpulse.reads() - before == len(td.lines(more).encode())


def test_an_unchanged_file_is_not_opened(log, monkeypatch):
    add(log, [said("m1", 10)])
    with open(log, "a", encoding="utf-8") as f:
        f.write('{"type": "assis')                 # 쓰다 만 끝 조각이 남아 있어도 그대로면 다시 열지 않는다
    look()

    def no_open(*a, **k):
        raise AssertionError("안 바뀐 기록을 열었다")
    monkeypatch.setattr(outpulse, "open", no_open, raising=False)
    assert look().out == 10


def test_half_written_tail_waits(log):
    whole = td.lines([said("m2", 7)])
    add(log, [said("m1", 10)])
    with open(log, "a", encoding="utf-8") as f:
        f.write(whole[:40])
    assert look().out == 10
    with open(log, "a", encoding="utf-8") as f:
        f.write(whole[40:])
    assert look().out == 17
    assert look().out == 17


def test_shrunk_file_starts_over(log):
    add(log, [said("m1", 10), said("m2", 20), td.tool_use("Bash", "b", ts=T(4))])
    assert look().out == 30
    log.write_text(td.lines([said("m9", 4)]), encoding="utf-8")
    f = look()
    assert (f.out, sum(f.bars), f.tools) == (4, 4, ())


def test_replaced_inode_starts_over(log, tmp_path):
    add(log, [said("m1", 10)])
    assert look().out == 10
    new = tmp_path / "new"
    new.write_text(td.lines([said("m8", 1), said("m9", 2), said("m10", 3)]), encoding="utf-8")
    os.replace(new, log)
    assert look().out == 6


def test_a_broken_row_does_not_stop_or_repeat_the_count(log):
    with open(log, "a", encoding="utf-8") as f:
        f.write('{"type": "assistant", "message": "글"}\n[1]\n{깨짐\n')
    add(log, [said("m1", 10), dict(said("m2", 5), timestamp=None)])
    assert look().out == 15
    assert look().out == 15


def test_bars_split_by_line_time(log):
    now = "2026-10-01T00:02:30.000Z"
    add(log, [said("old", 100, f"{DAY}T23:51:30.000Z"), said("a", 1, f"{DAY}T23:58:10.000Z"),
              said("b", 2, "2026-10-01T00:01:50.000Z")])
    f = look(now)
    assert len(f.bars) == 10 and f.out == 103
    assert f.bars == (0, 0, 0, 0, 0, 1, 0, 0, 2, 0)
    add(log, [said("late", 4, f"{DAY}T23:59:40.000Z")])          # 늦게 쓰인 3분 전 줄은 지금 칸이 아니라 제 칸이다
    assert look(now).bars == (0, 0, 0, 0, 0, 1, 4, 0, 2, 0)
    assert look("2026-10-01T00:03:01.000Z").bars == (0, 0, 0, 0, 1, 4, 0, 2, 0, 0)
    f = look("2026-10-01T00:30:00.000Z")
    assert f.bars == (0,) * 10 and f.out == 107
    add(log, [said("old", 130, f"{DAY}T23:51:30.000Z")])        # 창 밖으로 나간 메시지가 커져도 더 커진 만큼만 센다
    f = look("2026-10-01T00:30:00.000Z")
    assert f.bars == (0,) * 10 and f.out == 137


def test_a_usage_of_another_shape_is_skipped(log):
    add(log, [dict(said("a", 1), message={"id": "a", "usage": "?"}), said("b", 2)])
    assert look().out == 2


def test_subagents_add_up(log, tmp_path):
    add(log, [said("m1", 10, T(1))])
    td.subagent(tmp_path, td.SID, "a1", [said("s1", 20, T(5))], finished=True)
    live = td.subagent(tmp_path, td.SID, "a2", [said("s2", 30, T(9)), td.tool_use("Bash", "b", ts=T(10))])
    f = look()
    assert f.out == 60 and f.bars[-1] == 60
    assert f.subs == ((at(T(10)), (("Bash", at(T(10))),)),)
    assert f.last == at(T(9)) and f.moved == at(T(1)) and f.tools == ()
    add(live, [dict(td.tool_result("b", ts=T(20)), isSidechain=True), dict(said("s3", 5, T(21)), isSidechain=True)])
    f = look()
    assert f.out == 65 and f.subs == ((at(T(21)), ()),)


def test_a_subagent_without_its_log_yet_moved_when_it_was_launched(log, tmp_path):
    add(log, [said("m1", 10)])
    jp = td.subagent(tmp_path, td.SID, "a1", [])
    os.remove(jp)
    os.utime(jp[:-len(".jsonl")] + ".meta.json", (1790734802, 1790734802))
    assert look().subs == ((1790734802, ()),)


# ── 도구와 턴이 transcript 와 같은 답을 내나 ──

BASH = td.tool_use("Bash", "b", ts=T(3))
READ = td.tool_use("Read", "r", ts=T(4))
ESC = {"type": "user", "timestamp": T(5), "uuid": "esc",
       "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}}
P1, P2 = td.turn_user("일", "p1", ts=T(1)), td.turn_user("다음", "p2", ts=T(6))
MINE = td.HEAD + "\n글"
GAWK = {"type": "user", "timestamp": T(5), "uuid": "bo", "promptId": "p1", "turnPromptId": "p1b",
        "message": {"role": "user", "content": "<bash-stdout>ok</bash-stdout>"}}
FAKE = td.answer("No response requested.", ts=T(7), model=transcript.SYNTHETIC)

CASES = {
    "나중 도구가 먼저 끝남": [P1, BASH, READ, td.tool_result("r", ts=T(5))],
    "모두 끝남": [P1, BASH, READ, td.tool_result("r", ts=T(5)), td.tool_result("b", ts=T(6))],
    "결과 줄이 먼저 쓰임": [P1, td.tool_result("b", ts=T(3)), BASH, READ],
    "턴이 닫힘": [P1, BASH, td.tool_result("b", ts=T(4)), td.answer("끝", ts=T(5)), td.turn_end(ts=T(6))],
    "Esc 로 끊김": [P1, BASH, ESC],
    "끊긴 뒤 새 턴": [P1, BASH, ESC, P2, td.tool_use("Read", "r", ts=T(8))],
    "다른 프롬프트에 밀림": [P1, BASH, P2, td.tool_use("Read", "r", ts=T(8))],
    "같은 프롬프트로 갈린 턴": [P1, BASH, GAWK, READ],
    "갈린 턴이 닫힘": [P1, BASH, GAWK, READ, td.turn_end(ts=T(9))],
    "프로세스가 끝남": [P1, BASH, td.cost_state(), td.cost_state()],
    "프로세스가 끝난 뒤 이어 띄움": [P1, BASH, td.cost_state(), td.tool_result("b", ts=T(7)), FAKE, P2,
                          td.tool_use("Read", "r", ts=T(8))],
    "끝난 프로세스의 턴에 붙은 도구": [P1, BASH, td.cost_state(), READ],
    "닫힌 뒤 큐 글이 읽힘": [P1, td.turn_end(ts=T(3)), td.queued(MINE, ts=T(5))],
    "닫힌 뒤 읽은 큐 글이 또 나옴": [P1, td.queued(MINE, ts=T(2)), td.turn_end(ts=T(3)),
                          td.queue_op("remove", MINE, ts=T(5), reason="absorbed_mid_turn")],
    "닫힌 뒤 도중에 삼킨 글": [P1, td.turn_end(ts=T(3)), td.queue_op("remove", MINE, ts=T(5), reason="absorbed_mid_turn")],
    "닫힌 뒤 다른 세션 글": [P1, td.turn_end(ts=T(3)), td.queued("글", ts=T(5))],
    "닫힌 뒤 기록만 남는 알림": [P1, td.turn_end(ts=T(3)), *td.recorded_note("p1", ts=T(5))],
    "닫힌 뒤 구동기 말": [P1, td.turn_end(ts=T(3)), td.driver_note("말", ts=T(5))],
    "구동기 말로 시작": [td.driver_note("말", ts=T(5))],
    "턴 없는 도구": [BASH],
    "부속 줄": [P1, dict(BASH, isSidechain=True)],
}


@pytest.mark.parametrize("rows", CASES.values(), ids=CASES.keys())
def test_open_tools_match_transcript(log, rows):
    """한 줄씩 붙이며 매번 견준다 — 이어 센 답이 통째로 읽은 답과 같아야 한다."""
    for n in range(1, len(rows) + 1):
        add(log, rows[n - 1:n])
        want, f = transcript.signal(rows[:n], []), look()
        assert [name for name, _t0 in f.tools] == [t["name"] for t in want["tools"]], n
        assert [t0 * 1000 for _name, t0 in f.tools] == [t["t0"] for t in want["tools"]], n
        assert (f.ended and f.ended * 1000, f.moved and f.moved * 1000) == (want["ended"], want["row"]), n


# ── 없는 기록과 버리기 ──

def test_missing_file_is_none(log, monkeypatch):
    log.unlink()
    assert look() is None
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(log))      # 자리를 찾은 뒤에 사라졌다
    assert look() is None


def test_a_log_nobody_asked_for_two_days_is_forgotten(log, tmp_path, monkeypatch):
    add(log, [said("m1", 10)])
    look()
    other = tmp_path / "other.jsonl"
    other.write_text(td.lines([said("x", 1)]), encoding="utf-8")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(other))
    outpulse.facts("other", at(T(59)) + 47 * 3600)
    assert set(outpulse._SEEN) == {str(log), str(other)}
    third = tmp_path / "third.jsonl"
    third.write_text("", encoding="utf-8")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(third))
    outpulse.facts("third", at(T(59)) + 49 * 3600)
    assert set(outpulse._SEEN) == {str(other), str(third)}


# ── 판정 ──

NOW = 1_790_000_000.0


def F(**kw):
    base = dict(out=0, bars=(0,) * 10, last=None, moved=None, first=None, ended=None, tools=(), subs=())
    return outpulse.Facts(**{**base, **kw})


def ago(s):
    return NOW - s


def tool(name, s):
    return (name, ago(s))


NONE = ("", None)
JUDGE = [
    # 1. 쉬는 세션과 기계를 기다리는 세션은 말하지 않는다
    *[(k, F(moved=ago(9000), tools=(tool("Bash", 9000),)), NONE) for k in ("idle", "merge", "push")],
    # 2. 본 기록의 도구
    ("working", F(moved=ago(59), tools=(tool("Bash", 59),)), NONE),
    ("working", F(moved=ago(61), tools=(tool("Bash", 61),)), ("tool", ago(61))),
    ("working", F(moved=ago(599), tools=(tool("Bash", 599),)), ("tool", ago(599))),
    ("working", F(moved=ago(601), tools=(tool("Bash", 601),)), ("quiet", ago(601))),
    ("working", F(moved=ago(119), tools=(tool("Read", 119),)), ("tool", ago(119))),
    ("working", F(moved=ago(121), tools=(tool("Read", 121),)), ("quiet", ago(121))),
    ("working", F(moved=ago(5), tools=(tool("Bash", 300), tool("Read", 5))), ("tool", ago(300))),
    ("working", F(moved=ago(90), tools=(tool("Agent", 90),)), ("tool", ago(90))),          # 하위 기록이 없으면 여느 도구다
    ("working", F(moved=ago(90), tools=(tool("Bash", 90),), subs=((ago(1), ()),)), ("tool", ago(90))),
    # 3. 하위 작업
    ("working", F(moved=ago(900), tools=(tool("Agent", 900),), subs=((ago(179), ()),)), NONE),
    ("working", F(moved=ago(900), tools=(tool("TaskOutput", 900),), subs=((ago(181), ()),)), ("quiet", ago(181))),
    ("working", F(moved=ago(900), subs=((ago(500), ()), (ago(181), ()))), ("quiet", ago(181))),
    ("working", F(moved=ago(900), subs=((ago(500), ()), (ago(179), ()))), NONE),
    ("working", F(moved=ago(900), subs=((ago(599), (tool("Bash", 599),)),)), NONE),
    ("working", F(moved=ago(900), subs=((ago(601), (tool("Bash", 601),)),)), ("quiet", ago(601))),
    ("working", F(moved=ago(900), ended=ago(900), subs=((ago(10), ()),)), NONE),
    # 3-1. 열린 턴에서는 본 세션의 움직임도 친다 — 끊긴 하위 작업은 끝났다는 표시가 없어 계속 남는다
    ("working", F(moved=ago(5), subs=((ago(7200), ()),)), NONE),
    ("working", F(moved=ago(179), subs=((ago(7200), ()),)), NONE),
    ("working", F(moved=ago(181), subs=((ago(7200), ()),)), ("quiet", ago(181))),
    ("working", F(moved=ago(200), subs=((ago(7200), ()),)), ("quiet", ago(200))),
    # 3-2. 닫힌 턴에서는 턴이 닫힌 뒤에도 움직였거나 도구가 도는 하위 작업만 기다리는 것이다
    ("working", F(moved=ago(59), ended=ago(59), subs=((ago(7200), ()),)), NONE),
    ("working", F(moved=ago(200), ended=ago(200), subs=((ago(7200), ()),)), ("tool", ago(200))),
    ("working", F(moved=ago(1801), ended=ago(1801), subs=((ago(7200), ()),)), ("quiet", ago(1801))),
    ("working", F(moved=ago(900), ended=ago(900), subs=((ago(179), ()),)), NONE),
    ("working", F(moved=ago(900), ended=ago(900), subs=((ago(200), ()),)), ("quiet", ago(200))),
    ("working", F(moved=ago(200), ended=ago(200), subs=((ago(200), ()),)), ("quiet", ago(200))),
    ("working", F(moved=ago(300), ended=ago(300), subs=((ago(599), (tool("Bash", 599),)),)), NONE),
    ("working", F(moved=ago(300), ended=ago(300), subs=((ago(601), (tool("Bash", 601),)),)), ("tool", ago(300))),
    # 4. 턴을 닫고 백그라운드 명령을 기다린다
    ("working", F(moved=ago(59), ended=ago(59)), NONE),
    ("working", F(moved=ago(61), ended=ago(61)), ("tool", ago(61))),
    ("working", F(moved=ago(1799), ended=ago(1799)), ("tool", ago(1799))),
    ("working", F(moved=ago(1801), ended=ago(1801)), ("quiet", ago(1801))),
    # 5. 도는 것이 없다
    ("working", F(moved=ago(179)), NONE),
    ("working", F(moved=ago(181)), ("quiet", ago(181))),
    ("working", F(), NONE),
]


@pytest.mark.parametrize("kind,f,want", JUDGE)
def test_judge_table(kind, f, want):
    assert outpulse.judge(f, kind=kind, now=NOW, quiet_s=180) == want


@pytest.mark.parametrize("f,want", [
    # 턴을 마치고 쉰다 — 도는 명령이 없으니 「명령 n분째」가 아니다. 끊긴 채 남은 하위 작업 기록도 안 친다
    (F(moved=ago(179), ended=ago(179)), NONE),
    (F(moved=ago(181), ended=ago(181)), ("quiet", ago(181))),
    (F(moved=ago(1801), ended=ago(1801)), ("quiet", ago(1801))),
    (F(moved=ago(300), ended=ago(300), subs=((ago(10), (tool("Bash", 10),)),)), ("quiet", ago(300))),
    # 목록 캐시가 늦어 새 턴이 이미 열렸으면 기록이 이긴다
    (F(moved=ago(61), tools=(tool("Bash", 61),)), ("tool", ago(61))),
    (F(moved=ago(5)), NONE),
])
def test_judge_when_nothing_is_awaited(f, want):
    assert outpulse.judge(f, kind="working", now=NOW, quiet_s=180, halt=True) == want


def test_limits_match_busy_js():
    with open(os.path.join(ROOT, "web", "busy.js"), encoding="utf-8") as f:
        body = re.search(r"var LIM = \{(.*?)\};", f.read(), re.S).group(1)
    ms = {k: float(v) for k, v in re.findall(r"\b(\w+): ([\d.]+e\d+)", body)}
    assert {"Bash": ms["bash"] / 1000, "tool": ms["tool"] / 1000, "bg": ms["bg"] / 1000} == outpulse.LIM

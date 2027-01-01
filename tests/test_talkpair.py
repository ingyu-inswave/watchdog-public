"""talkpair — 내 글과 답을 잇는 순수 함수와 기록 읽기(이슈 #20883, 계획 1.1·1.2). 행은 실제 세션 기록 꼴의 dict 로 지어
`transcript.turns` 를 함께 지난다."""
import json
import os
import subprocess
import sys

import pytest

import sessionchat
import talkpair
import transcript

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M1, M2, M3 = "c0000000a", "c0000000b", "c0000000c"
LONG = "답입니다. " + "가" * 300          # 160자를 넘는 글
WAIT = "시험의 결과를 기다립니다."
BIG = "본문 " + "나" * 500


class Log:
    """기록 한 벌 — 행마다 1초씩 는다."""

    def __init__(self):
        self.rows, self.n, self.prompt = [], 0, 0

    def _row(self, type_, uuid=None, **kw):
        self.n += 1
        r = {"type": type_, "uuid": uuid or f"u{self.n}", "isSidechain": False,
             "timestamp": f"2027-01-01T00:{self.n // 60:02d}:{self.n % 60:02d}.000Z", **kw}
        self.rows.append(r)
        return r

    def _user(self, content, origin=None, **kw):
        self.prompt += 1
        if origin:
            kw["origin"] = {"kind": origin}
        return self._row("user", message={"role": "user", "content": content},
                         promptId=f"p{self.prompt}", turnPromptId=f"tp{self.prompt}", **kw)

    def mine(self, mid, origin="peer"):
        return self._user(self.wrapped(mid), origin)

    def wrapped(self, mid):
        return f"{transcript.PEER_HEAD}\n[관제소 이슈 #1 대화 {mid} · 사용자가 보냄 · 2027-01-01 09:00]\n\n물음"

    def absorbed(self, mid):
        """도는 턴에 끼어든 내 글."""
        return self._row("attachment", attachment={"type": "queued_command", "prompt": self.wrapped(mid),
                                                   "origin": {"kind": "peer"}})

    def note_turn(self):
        """배경 작업 끝 알림이 여는 턴."""
        return self._user("<task-notification>\n<task-id>b1</task-id>\n</task-notification>", "task-notification")

    def say(self, *texts, uuid=None):
        return self._row("assistant", uuid, message={"role": "assistant",
                                                     "content": [{"type": "text", "text": t} for t in texts]})

    def tool(self, tid="t1", output="ok"):
        self._row("assistant", message={"role": "assistant", "content": [
            {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "ls"}}]})
        return self._row("user", message={"role": "user", "content": [
            {"tool_use_id": tid, "type": "tool_result", "content": output}]},
            toolUseResult={"stdout": output}, promptId=f"p{self.prompt}")

    def end(self):
        return self._row("system", subtype="turn_duration", durationMs=1000)

    def interrupt(self):
        return self._row("user", message={"role": "user", "content": [
            {"type": "text", "text": transcript.INTERRUPT_HEAD + " by user]"}]}, promptId=f"p{self.prompt}")

    def proc_end(self):
        return self._row(transcript.PROCESS_END)

    def driver(self, text):
        return self._row("system", subtype=transcript.DRIVER_NOTE, content=text)


def link(log, short=160, bg_tail=0, ended=False):
    return talkpair.link(transcript.turns(log.rows), short=short, bg_tail=bg_tail, ended=ended)


def one(log, **kw):
    got = link(log, **kw)
    assert len(got) == 1, got
    return got[0]


def seen(g):
    return g["st"], g["e"] and g["e"]["text"]


def asked(*texts, mid=M1):
    """내 글 → 세션 글들 → 턴 끝."""
    log = Log()
    log.mine(mid)
    for t in texts:
        log.say(t)
    log.end()
    return log


def notified(log, *texts):
    """알림 턴 하나(글들 → 턴 끝)."""
    log.note_turn()
    for t in texts:
        log.say(t)
    log.end()
    return log


def test_group_shape_oldest_first():
    log = asked(LONG)
    log.mine(M2)
    log.say(LONG + " 둘")
    log.end()
    got = link(log)
    assert [g["mids"] for g in got] == [[M1], [M2]]
    g = got[0]
    assert set(g) == {"mids", "st", "e", "at", "between", "after", "akey", "held"}
    assert (g["st"], g["e"]["t"], g["at"], g["akey"]) == ("ans", "say", g["e"]["ts"], g["e"]["uuid"])


def test_no_mine_no_group():
    log = Log()
    log._user("발사 글", "human")
    log.say(LONG)
    log.end()
    assert link(log) == []


# ── 정상 끝 ────────────────────────────────────────────────────────────────

def test_interrupted_end_is_not_normal():
    log = Log()
    log.mine(M1)
    log.say(LONG)
    log.interrupt()
    assert seen(one(log)) == ("none", None)


def test_note_end_is_not_normal():
    log = Log()
    log.driver("구동기가 한 말")                        # 창이 여기서 시작하면 항목 없는 꼬리 턴(`end.note`)
    turns = transcript.turns(log.rows)
    assert turns[0]["end"]["note"] and not talkpair._normal(turns[0])


def test_turn_without_end_is_not_normal():
    log = Log()
    log.mine(M1)
    log.say(LONG)
    assert seen(one(log)) == ("wait", None)


# ── 묶기 ──────────────────────────────────────────────────────────────────

def test_two_mines_in_one_turn_are_one_group():
    log = Log()
    log.mine(M1)
    log.say("보겠습니다.")
    log.absorbed(M2)
    log.say(LONG)
    log.end()
    g = one(log)
    assert g["mids"] == [M1, M2] and seen(g) == ("ans", LONG)


def test_mines_across_cut_turn_are_one_group():
    log = Log()
    log.mine(M1)
    log.say("보겠습니다.")
    log.interrupt()
    log.mine(M2)
    log.say(LONG)
    log.end()
    assert one(log)["mids"] == [M1, M2]


def test_normal_end_between_splits():
    log = asked("네.")
    log.mine(M2)
    log.say("예.")
    log.end()
    assert [(g["mids"], seen(g)) for g in link(log)] == [([M1], ("ans", "네.")), ([M2], ("ans", "예."))]


# ── 찾는 범위 ──────────────────────────────────────────────────────────────

def test_say_before_last_mine_is_not_answer():
    log = Log()
    log.mine(M1)
    log.say(BIG)
    log.absorbed(M2)
    log.say("네.")
    log.end()
    assert seen(one(log)) == ("ans", "네.")


def test_end_without_say_goes_to_next_normal_end():
    log = Log()
    log.mine(M1)
    log.say("앞 글")
    log.absorbed(M2)
    log.end()
    notified(log, LONG)
    assert seen(one(log)) == ("ans", LONG)


def test_next_group_say_is_not_taken():
    log = Log()
    log.mine(M1)
    log.end()                       # 글 없이 끝났다
    log.mine(M2)
    log.say(LONG)
    log.end()
    assert [seen(g) for g in link(log)] == [("none", None), ("ans", LONG)]


# ── 답 고르기 ──────────────────────────────────────────────────────────────

def test_long_end_text_is_answer_even_with_background():
    assert seen(one(asked(BIG, LONG), bg_tail=2)) == ("ans", LONG)


def test_short_boundary_is_exclusive():
    text = "다" * 10
    log = asked(text)
    assert seen(one(log, short=10, bg_tail=1)) == ("hold", text)
    assert seen(one(log, short=9, bg_tail=1)) == ("ans", text)


def test_longest_big_say_of_same_turn():
    bigger = BIG + "더"
    g = one(asked(BIG, bigger, "위에 적었습니다."))
    assert seen(g) == ("ans", bigger) and g["between"] and g["after"] == 1


def test_say_under_400_is_not_big():
    assert seen(one(asked("라" * 399, "네."))) == ("ans", "네.")
    assert seen(one(asked("라" * 400, "네."))) == ("ans", "라" * 400)


def test_background_left_holds_when_next_turn_is_notification():
    log = notified(asked(WAIT), "아직입니다.")
    g = one(log, bg_tail=1)
    assert seen(g) == ("hold", WAIT) and (g["between"], g["after"]) == (False, 1)


def test_idle_session_without_background_is_not_still_working():
    """도는 작업 없이 마지막 턴이 끝났으면 「일을 이어 가는 중」이 아니라 「짧은 답」이다. 턴이 아직 돌면 이어 가는 중이다."""
    log = notified(asked(WAIT), "끝났다. 초록이다.")
    assert seen(one(log)) == ("short", WAIT)
    log._user("<task-notification>\n</task-notification>", "task-notification")
    log.say("이어서 본다.")
    assert seen(one(log)) == ("hold", WAIT)


def test_words_typed_in_the_terminal_own_their_answer():
    """끊긴 물음 뒤에 터미널에서 친 물음의 답은 앞 물음의 답이 아니다. 남이 보낸 글은 끊지 않는다."""
    for origin, want in (("human", ("none", None)), ("peer", ("ans", LONG))):
        log = Log()
        log.mine(M1)
        log.interrupt()
        log._user("다른 것을 묻는다", origin)
        log.say(LONG)
        log.end()
        assert seen(one(log)) == want, origin


def test_background_left_later_content_is_maybe():
    log = notified(notified(asked(WAIT), "아직입니다."), LONG)
    g = one(log)
    assert seen(g) == ("maybe", LONG) and g["between"]


def test_maybe_keeps_the_short_say_before_it():
    """배경 작업을 걸며 한 짧은 글이 진짜 답일 수 있다(#2478) — 뒤 글이 그것을 가리지 않는다. 다른 상태에는 없다."""
    def turn(origin, *says):
        return {"entries": ([] if origin else [{"t": "mine", "mid": "c1", "ts": "t0"}]) + [{"t": "say", "text": x, "ts": "t", "uuid": x[:3]} for x in says],
                "notes": [], "origin": origin, "end": {"ts": "t", "ms": 1, "uuid": "e"}, "superseded": False, "proc_end": False}
    tns = [turn("", "짧은 답이다"), turn("task-notification", "가" * 300)]
    g = talkpair.link(tns, short=160, bg_tail=0, ended=False)[0]
    assert (g["st"], g["held"]["text"]) == ("maybe", "짧은 답이다")
    g = talkpair.link(tns[:1], short=160, bg_tail=1, ended=False)[0]
    assert (g["st"], g["held"]) == ("hold", None)


def test_maybe_from_later_big_say():
    log = notified(asked(WAIT), BIG, "끝났습니다.")
    assert seen(one(log)) == ("maybe", BIG)


def test_last_turn_uses_running_count():
    assert seen(one(asked(WAIT), bg_tail=1)) == ("hold", WAIT)
    assert seen(one(asked(WAIT), bg_tail=0)) == ("ans", WAIT)


def test_past_turn_ignores_running_count():
    log = asked("네.")
    log._user("다른 말", "human")
    log.say("예.")
    log.end()
    assert seen(one(log, bg_tail=3)) == ("ans", "네.")


# ── 굳히기 ─────────────────────────────────────────────────────────────────

def test_hold_with_later_group_becomes_short():
    log = notified(asked(WAIT), "아직입니다.")
    log.mine(M2)
    log.say(LONG)
    log.end()
    assert seen(link(log)[0]) == ("short", WAIT)


def test_hold_of_ended_session_becomes_short():
    assert seen(one(asked(WAIT), bg_tail=1, ended=True)) == ("short", WAIT)


def test_no_text_of_ended_session_is_none():
    log = Log()
    log.mine(M1)
    assert seen(one(log, ended=True)) == ("none", None)


def test_no_text_with_later_group_is_none():
    log = Log()
    log.mine(M1)
    log.end()
    log.mine(M2)
    assert [g["st"] for g in link(log)] == ["none", "wait"]


@pytest.mark.parametrize("cut", ["interrupt", "proc_end"])
def test_cut_last_turn_is_none(cut):
    log = Log()
    log.mine(M1)
    getattr(log, cut)()
    assert seen(one(log, bg_tail=1)) == ("none", None)


def test_superseded_last_turn_is_none():
    log = Log()
    log.mine(M1)
    log._user("", "human")           # 다른 프롬프트가 연 빈 턴 — 앞 턴은 `superseded`, 빈 턴은 그리지 않는다
    assert transcript.turns(log.rows)[0]["superseded"]
    assert seen(one(log)) == ("none", None)


def test_normal_end_without_say_and_no_background_is_none():
    log = Log()
    log.mine(M1)
    log.tool()
    log.end()
    assert seen(one(log, bg_tail=0)) == ("none", None)


def test_normal_end_without_say_with_background_waits():
    log = Log()
    log.mine(M1)
    log.tool()
    log.end()
    assert seen(one(log, bg_tail=1)) == ("wait", None)


def test_running_turn_waits():
    log = Log()
    log.mine(M1)
    log.say("확인합니다.")
    g = one(log)
    assert (g["st"], g["e"], g["at"], g["between"], g["after"], g["akey"]) == ("wait", None, None, False, 0, "")


# ── 사이·뒤 ────────────────────────────────────────────────────────────────

def test_between_and_after():
    log = Log()
    log.mine(M1)
    log.say(LONG)
    log.end()
    notified(log, "하나", "둘")
    log.driver("구동기가 한 말")       # 흐름에 세션 글 줄로 선다
    g = one(log)
    assert (g["between"], g["after"]) == (False, 3)


def test_say_between_mine_and_answer():
    g = one(asked("보겠습니다.", LONG))
    assert (g["between"], g["after"]) == (True, 0)


def test_driver_note_is_not_answer():
    log = Log()
    log.mine(M1)
    log.end()
    log.driver("구" * 500)
    assert seen(one(log)) == ("none", None)


def test_same_result_for_drawn_turns():
    log = Log()
    log.mine(M1)
    log.say(WAIT)
    log.end()
    log._user("", "human")           # 빈 턴 — 그리는 목록(`sessionchat._turns`)에는 없다
    log.end()
    notified(log, LONG)
    drawn = [tn for tn, _tk in sessionchat._turns(log.rows)]
    assert len(drawn) < len(transcript.turns(log.rows))
    got = talkpair.link(drawn, short=160, bg_tail=0, ended=False)
    assert got == link(log)
    assert seen(got[0]) == ("maybe", LONG)


def test_skipped_words_neither_close_nor_open_a_group():
    """질문 카드의 답(`skip`)은 내 글이 아니다 — 앞 글이 그 뒤의 글까지 답을 찾는다."""
    log = Log()
    log.mine(M1)
    log.say(WAIT)
    log.end()
    log.mine(M2)
    log.say(LONG)
    log.end()
    turns = transcript.turns(log.rows)
    kw = {"short": 160, "bg_tail": 0, "ended": False}
    assert [g["mids"] for g in talkpair.link(turns, **kw)] == [[M1], [M2]]
    got = talkpair.link(turns, **kw, skip={M2})
    assert [g["mids"] for g in got] == [[M1]] and got[0]["between"] is False
    assert talkpair.link(turns, **kw, skip={M1, M2}) == []


def test_scan_keeps_skips_apart(tmp_path):
    log = Log()
    log.mine(M1)
    log.say(LONG)
    log.end()
    path = tmp_path / "a.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in log.rows) + "\n", encoding="utf-8")
    assert len(talkpair.scan(str(path), short=160)) == 1
    assert talkpair.scan(str(path), short=160, skip=frozenset({M1})) == []
    assert len(talkpair.scan(str(path), short=160)) == 1


# ── 열쇠 ──────────────────────────────────────────────────────────────────

def test_say_keys_match_session_lines():
    log = Log()
    log.mine(M1)
    log.say("첫 블록", "둘째 블록", uuid="two")
    log.tool()
    log.say(LONG)
    log.end()
    log.driver("구동기가 한 말")
    log._user("사람이 친 글", "human")
    log.say("셋", uuid="two")          # 되풀이된 uuid 는 세 번째
    for r in (log.say("uuid 없는 글"), log.say("같은 시각의 글")):
        r["uuid"], r["timestamp"] = "", "2027-01-01T00:59:00.000Z"
    log.end()
    ctx = sessionchat.LogCtx(iid=1, chats=[], lads={}, files={}, alive=True, keys=sessionchat._Keys())
    lines = sessionchat.session_lines(log.rows, ctx)
    want = [ln.key for ln in lines if ln.kind == "say"]
    turns = transcript.turns(log.rows)
    keys = talkpair.say_keys(turns)
    got = [keys[id(e)] for tn in turns for e in tn["entries"] + tn["notes"] if e["t"] == "say"]
    assert got == want
    assert want[:2] == ["two", "two~2"] and "two~3" in want


# ── 앞부분 ─────────────────────────────────────────────────────────────────

FIRST = "첫 문단은 마흔 자를 넘도록 넉넉하게 적은 글입니다. 결론은 이대로 둡니다."


def test_lead_first_paragraph():
    assert talkpair.lead(FIRST) == (FIRST, False)
    assert talkpair.lead(FIRST + "\n\n둘째 문단") == (FIRST, True)


def test_lead_short_first_paragraph_takes_next():
    assert talkpair.lead("네.\n\n" + FIRST + "\n\n셋째") == ("네.\n" + FIRST, True)


def test_lead_heading_takes_next():
    head = "## " + "아주 긴 제목 " * 8
    assert talkpair.lead(head + "\n\n" + FIRST) == (head[3:].strip() + "\n" + FIRST, False)
    assert talkpair.lead(head + "\n" + FIRST) == (head[3:].strip() + "\n" + FIRST, False)


def test_lead_table():
    table = "| 가 | 나 |\n|---|---|\n| 1 | 2 |"
    assert talkpair.lead("**지금 두 녹음**\n\n" + table + "\n\n" + FIRST) == ("지금 두 녹음\n(표)\n" + FIRST, True)
    assert talkpair.lead(table) == ("(표)", True)


@pytest.mark.parametrize("head", [
    "이 세션은 맥락 254K 를 안고 있어 턴마다 그만큼 다시 처리합니다 — 새 일이면 인계 뒤 새 세션에서 이어가길 권합니다.\n\n",
    "이 세션은 맥락 254K 를 안고 있어 턴마다 그만큼 다시 처리합니다. ",
])
def test_lead_drops_context_sentence(head):
    assert talkpair.lead(head + FIRST) == (FIRST, False)


def test_lead_keeps_other_first_sentence():
    text = "이 세션은 맥락을 다시 읽지 않고 이어서 일합니다. 그래서 그대로 두어도 괜찮습니다."
    assert talkpair.lead(text) == (text, False)


def test_lead_strips_markdown():
    text = ("> **굵게** 와 *기울임*, `a*b.in` 과 [링크](https://example.com/x) 입니다.\n"
            "- 첫 줄\n* 둘째 줄\n1. 셋째 줄")
    assert talkpair.lead(text) == ("굵게 와 기울임, a*b.in 과 링크 입니다. 첫 줄 둘째 줄 1. 셋째 줄", False)
    assert talkpair.lead("---\n```sh\nmake **x**\n\nmake y\n```") == ("make **x** make y", False)      # 울타리 안은 그대로다


def test_lead_empty():
    assert talkpair.lead("") == ("", False)


# ── 기록 읽기 ──────────────────────────────────────────────────────────────

def write(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    return str(path)


def full(path):
    with open(path, "rb") as f:
        return talkpair.link(transcript.turns(transcript._rows(f.read().split(b"\n"))), short=160, bg_tail=0, ended=False)


def scanned_log():
    log = Log()
    log.mine(M1)
    log.tool("t1", "긴 출력 " * 200)
    log.say("읽었습니다.")
    log.tool("t2")
    log.say(LONG)
    log.end()
    # 글에 `tool_result` 가 들었을 뿐인 행 — 버리면 안 된다
    log._user('내 글 "tool_result" 와 "type":"tool_result" 이야기\n' + log.wrapped(M2), "peer")
    log.say('`"message":{"role":"user","content":[{"type":"tool_result"` 꼴입니다. ' + LONG)
    log.end()
    return log


def test_scan_equals_full_parse(tmp_path):
    path = write(tmp_path / "a.jsonl", scanned_log().rows)
    got = talkpair.scan(path, short=160)
    assert got == full(path)
    assert [(g["mids"], g["st"]) for g in got] == [([M1], "ans"), ([M2], "ans")]


def test_scan_does_not_parse_tool_result_rows(tmp_path, monkeypatch):
    path = write(tmp_path / "a.jsonl", scanned_log().rows)
    parsed = []
    real = transcript._rows
    monkeypatch.setattr(transcript, "_rows", lambda lines: parsed.extend(real(lines)) or list(parsed))
    talkpair.scan(path, short=160)
    assert len(parsed) == len(scanned_log().rows) - 2


def test_scan_cache(tmp_path, monkeypatch):
    path = write(tmp_path / "a.jsonl", asked(WAIT).rows)
    reads = []
    real = talkpair._light_rows
    monkeypatch.setattr(talkpair, "_light_rows", lambda *a: reads.append(a) or real(*a))
    first = talkpair.scan(path, short=160)
    first[0]["mids"].append("cffffffff")        # 돌려받은 것을 고쳐도 기억은 그대로다
    assert talkpair.scan(path, short=160)[0]["mids"] == [M1] and len(reads) == 1
    assert talkpair.scan(path, short=160, bg_tail=1)[0]["st"] == "hold"
    assert talkpair.scan(path, short=160, ended=True)[0]["st"] == "ans"
    assert talkpair.scan(path, short=5)[0]["st"] == "ans" and len(reads) == 4
    write(tmp_path / "a.jsonl", asked(LONG).rows)
    assert talkpair.scan(path, short=160)[0]["e"]["text"] == LONG and len(reads) == 5


def test_scan_cache_holds_256(tmp_path):
    talkpair._memo.clear()
    path = write(tmp_path / "a.jsonl", asked(LONG).rows)
    for short in range(talkpair.MEMO_MAX + 5):
        talkpair.scan(path, short=short)
    assert len(talkpair._memo) == talkpair.MEMO_MAX == 256


def test_scan_live_uses_read_rows(tmp_path, monkeypatch):
    import talkflow
    path = write(tmp_path / "a.jsonl", scanned_log().rows)
    calls = []
    real = talkflow.read_rows
    monkeypatch.setattr(talkflow, "read_rows", lambda p, **kw: calls.append((p, kw)) or real(p, **kw))
    assert talkpair.scan(path, short=160, live=True) == full(path)
    assert calls == [(path, {"since_ms": 0, "full": True})]


def test_scan_missing_file(tmp_path):
    assert talkpair.scan(str(tmp_path / "없음.jsonl"), short=160) == []


def test_import_does_not_pull_console_modules():
    code = "import sys, talkpair; print(sorted({'talkflow', 'sessionchat'} & set(sys.modules)))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


@pytest.mark.parametrize("reg, items, want", [({"id": "a"}, [1], "hold"), ({"id": "a"}, [], "short"), (None, [], "hold")])
def test_settled_counts_background_before_calling_it_short(monkeypatch, reg, items, want):
    """「짧은 답」으로 굳히기 전에 도는 배경 작업을 센다. 등록부를 못 읽었으면 일이 남았다고 본다."""
    log = notified(asked(WAIT), "아직입니다.")
    monkeypatch.setattr(sessionchat, "bg_of", lambda *a: {"items": items})
    got = talkpair.settled(lambda n: link(log, bg_tail=n), short=160, path="x", reg=reg)
    assert got[-1]["st"] == want

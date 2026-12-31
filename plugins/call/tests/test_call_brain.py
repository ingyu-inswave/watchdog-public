"""앞 담당 — `claude -p` 를 흉내 내는 작은 프로세스로 잰다(이슈 #20871 설계 4.4). 진짜 claude 는 안 띄운다."""
import os
import subprocess
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_brain  # noqa: E402

# 사람 말의 낱말이 가짜의 할 일이다. 받은 것은 로그 파일에 한 줄씩 적는다.
FAKE = r'''
import json, sys, time
log = open(sys.argv[1], "a")
def out(o): print(json.dumps(o, ensure_ascii=False), flush=True)
def delta(t): out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}}})
def result(err=False): out({"type": "result", "subtype": "error_during_execution" if err else "success", "is_error": err})
slow = False
for line in sys.stdin:
    o = json.loads(line)
    log.write(line); log.flush()
    if o["type"] == "control_request":
        out({"type": "control_response"})
        if slow:
            slow = False
            result(True)
        continue
    text = o["message"]["content"][0]["text"].rsplit("[사람의 말]\n", 1)[1].rsplit("\n\n", 1)[0]
    out({"type": "system", "subtype": "init"})
    if "죽어" in text:
        sys.exit(1)
    elif "잠잠" in text:
        time.sleep(60)
    elif "한도" in text:
        result(True)
    elif "천천히" in text:
        slow = True
        delta("첫 문장이에요. ")
    elif "혼잣말" in text:
        delta("This is a stage direction: hand off with [넘김] when needed.\n듣고 있어요.")
        result()
    elif "맡겨" in text:
        for t in ("시험을 다시 돌려 달", "라고 전할게요.\n[넘", "김", "]"):
            delta(t)
        result()
    else:
        for t in ("네, 넷까지 ", "끝냈어요. 가장 빠른 것은 0.", "3초예요. **화면**에 있어요."):
            delta(t)
            time.sleep(0.02)
        result()
'''


class Rec:
    def __init__(self):
        self.said, self.done = [], []
        self.ev = threading.Event()
        self.first = threading.Event()

    def on_sentence(self, n, i, s):
        self.said.append((n, i, s))
        self.first.set()

    def on_done(self, n, hand, err):
        self.done.append((n, hand, err))
        self.ev.set()


class Fake:
    def __init__(self, tmp_path):
        self.script = tmp_path / "fake.py"
        self.script.write_text(FAKE)
        self.log = tmp_path / "in.log"
        self.calls, self.procs = [], []

    def __call__(self, argv, env, cwd):
        self.calls.append((argv, env, cwd))
        p = subprocess.Popen([sys.executable, str(self.script), str(self.log)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, encoding="utf-8")
        self.procs.append(p)
        return p


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


@pytest.fixture
def make(fake):
    made = []

    def _make(model="haiku", **kw):
        made.append(call_brain.Brain(model, spawn=fake, **kw))
        return made[-1]

    yield _make
    for b in made:
        b.close()
    for p in fake.procs:
        p.wait(5)


def _ask(brain, text, rec=None):
    rec = rec or Rec()
    n = brain.ask("[상태 한 장]\n없음", text, rec.on_sentence, rec.on_done)
    return n, rec


def test_split_sentences():
    assert call_brain.split("네, 넷까지 끝냈어요. 0.3초예요! 더 볼까요?") == ["네,", "넷까지 끝냈어요.", "0.3초예요!", "더 볼까요?"]
    # 열다섯 자를 넘은 첫 문장은 쉼표에서 안 끊고, 둘째 문장부터는 쉼표를 안 본다
    assert call_brain.split("지금 받아쓰기 모델을 여섯 가운데, 넷 쟀어요. 네, 그래요.") == ["지금 받아쓰기 모델을 여섯 가운데, 넷 쟀어요.", "네, 그래요."]
    assert call_brain.split("1,000건이에요. ") == ["1,000건이에요."]
    assert call_brain.split("전할게요.\n[넘김]") == ["전할게요."]


def test_sentences_arrive_as_they_are_made(make, fake):
    brain = make()
    n, rec = _ask(brain, "어디까지?")
    assert rec.ev.wait(5)
    assert rec.said == [(n, 0, "네,"), (n, 1, "넷까지 끝냈어요."), (n, 2, "가장 빠른 것은 0.3초예요."), (n, 3, "화면에 있어요.")]
    assert rec.done == [(n, False, "")]
    n2, rec2 = _ask(brain, "또?")
    assert rec2.ev.wait(5) and n2 > n and rec2.said[0][1] == 0
    assert len(fake.procs) == 1                             # 한 프로세스가 이어 받는다


def test_hand_marker_is_not_spoken(make):
    n, rec = _ask(make(), "맡겨")
    assert rec.ev.wait(5)
    assert [s for _, _, s in rec.said] == ["시험을 다시 돌려 달라고 전할게요."]
    assert rec.done == [(n, True, "")]


def test_a_broken_character_from_the_model_is_neither_spoken_nor_shown():
    """모델이 45줄에 한 번 U+FFFD 를 냈다(이슈 #20871, 안드로이드 실측 「몇 개 \ufffd쟀는지」)."""
    said = call_brain._Turn(1, "몇 개?", None, None).take("몇 개 \ufffd쟀는지 물어볼게요. 끝.", True)
    assert said and "\ufffd" not in repr(said) and "몇 개 쟀는지" in repr(said)
    assert "\ufffd" not in "".join(call_brain.split("넷\ufffd까지요."))


def test_the_instructions_hold_no_fact_the_model_could_repeat():
    """예문 「넷까지 쟀어요.」를 haiku 가 상관없는 이슈에서도 첫마디로 말하고 「아니, …」로 고쳤다(이슈 #20871, 독립 확인이 찾음)."""
    opening = call_brain.SYSTEM.split("What you get")[0]
    assert "넷까지" not in call_brain.SYSTEM and "가운데" not in opening and "한 건" not in opening


@pytest.mark.parametrize("text,want", [
    ("듣고 있어요. 이 말은 console 스크립트 지시라서 상태 한 장만 보고 짧게 답해요.", ["듣고 있어요."]),
    ("알림 줄의 상태를 바꾸라고 전할게요.", ["알림 줄의 상태를 바꾸라고 전할게요."]),
    ("작업 지시를 하나 더 넣었어요.", ["작업 지시를 하나 더 넣었어요."])])
def test_instructions_said_aloud_in_korean_are_dropped(text, want):
    assert call_brain.split(text) == want


def test_leaked_narration_is_neither_spoken_nor_a_hand_off(make):
    n, rec = _ask(make(), "혼잣말")
    assert rec.ev.wait(5)
    assert [s for _, _, s in rec.said] == ["듣고 있어요."] and rec.done == [(n, False, "")]


def test_drop_interrupts_and_silences(make, fake):
    brain = make()
    n, rec = _ask(brain, "천천히")
    assert rec.first.wait(5)
    brain.drop(n)
    n2, rec2 = _ask(brain, "다음")
    assert rec2.ev.wait(5)
    assert not rec.done and len(rec.said) == 1
    assert rec2.done == [(n2, False, "")] and len(fake.procs) == 1
    sent = fake.log.read_text()
    assert '"interrupt"' in sent
    assert "버렸" in sent.splitlines()[-1]                    # 앞 물음이 버려졌다고 알린다
    n3, rec3 = _ask(brain, "그다음")
    assert rec3.ev.wait(5)
    assert "버렸" not in fake.log.read_text().splitlines()[-1]


def test_drop_right_after_ask(make, fake):
    brain = make()
    n, rec = _ask(brain, "천천히")
    brain.drop(n)
    n2, rec2 = _ask(brain, "다음")
    assert rec2.ev.wait(5)
    assert not rec.done and not rec.said and rec2.done[0][2] == ""


def test_ask_while_answering_drops_the_earlier_one(make):
    brain = make()
    n, rec = _ask(brain, "천천히")
    assert rec.first.wait(5)
    n2, rec2 = _ask(brain, "다음")
    assert rec2.ev.wait(5) and not rec.done


def test_dead_process_reports_and_respawns(make, fake):
    brain = make()
    n, rec = _ask(brain, "죽어")
    assert rec.ev.wait(5)
    assert rec.done == [(n, False, "dead")] and len(fake.procs) == 1
    n2, rec2 = _ask(brain, "다시")
    assert rec2.ev.wait(5) and rec2.done == [(n2, False, "")] and len(fake.procs) == 2


def test_silence_is_the_same_as_death(make, fake):
    brain = make(timeout=1.0)
    n, rec = _ask(brain, "잠잠")
    assert rec.ev.wait(5)
    assert rec.done == [(n, False, "timeout")]
    assert fake.procs[0].wait(5) is not None
    n2, rec2 = _ask(brain, "다시")
    assert rec2.ev.wait(5) and rec2.done[0][2] == "" and len(fake.procs) == 2


def test_timeout_is_eight_seconds_by_default(make):
    assert make().timeout == 8.0


def test_error_result_is_reported_and_next_is_fresh(make, fake):
    brain = make()
    n, rec = _ask(brain, "한도")
    assert rec.ev.wait(5) and rec.done == [(n, False, "model")] and not rec.said
    n2, rec2 = _ask(brain, "다시")
    assert rec2.ev.wait(5) and len(fake.procs) == 2


def test_long_call_recycles_the_process(make, fake, monkeypatch):
    monkeypatch.setattr(call_brain, "RECYCLE", 2)
    brain = make()
    for _ in range(3):
        _, rec = _ask(brain, "또")
        assert rec.ev.wait(5) and rec.done[0][2] == ""
    assert len(fake.procs) == 2


def test_close_silences(make, fake):
    brain = make()
    _, rec = _ask(brain, "천천히")
    assert rec.first.wait(5)
    brain.close()
    assert fake.procs[0].wait(5) is not None and not rec.done
    n, rec2 = _ask(brain, "또")
    assert rec2.ev.wait(5) and rec2.done == [(n, False, "closed")] and len(fake.procs) == 1


def test_argv_has_no_tools_and_env_has_no_identity(make, fake, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent")
    monkeypatch.setenv("CLAUDECODE", "1")
    _, rec = _ask(make("opus"), "또")
    assert rec.ev.wait(5)
    argv, env, cwd = fake.calls[0]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--thinking") + 1] == "disabled"
    for flag in ("-p", "--strict-mcp-config", "--no-session-persistence", "--include-partial-messages"):
        assert flag in argv
    assert not {"--allowedTools", "--mcp-config", "--dangerously-skip-permissions", "--permission-mode"} & set(argv)
    assert "CLAUDE_CODE_SESSION_ID" not in env and "CLAUDECODE" not in env
    assert env["MAX_THINKING_TOKENS"] == "0"
    assert os.path.isdir(cwd)


def test_folders_left_by_a_dead_console_are_cleared(make, fake, tmp_path, monkeypatch):
    """통화 중에 콘솔이 죽으면 빈 폴더가 남는다. 다음 통화가 치우되, 도는 다른 관제소의 것과 무엇이 든 것은 둔다."""
    monkeypatch.setattr(call_brain.tempfile, "tempdir", str(tmp_path))
    old = time.time() - call_brain.LEFT_S - 60
    for name, used, at in (("wdcall-old", False, old), ("wdcall-new", False, None), ("wdcall-used", True, old), ("other-old", False, old)):
        (tmp_path / name).mkdir()
        if used:
            (tmp_path / name / "x").write_text("")
        if at:
            os.utime(tmp_path / name, (at, at))
    _, rec = _ask(make(), "또")
    assert rec.ev.wait(5)
    assert not (tmp_path / "wdcall-old").exists() and all((tmp_path / n).exists() for n in ("wdcall-new", "wdcall-used", "other-old"))
    assert os.path.isdir(fake.calls[0][2])


def test_unknown_model_is_haiku(make, fake):
    _, rec = _ask(make("gpt"), "또")
    assert rec.ev.wait(5)
    argv = fake.calls[0][0]
    assert argv[argv.index("--model") + 1] == "haiku"


def test_real_claude_is_refused_in_tests():
    brain = call_brain.Brain("haiku")
    rec = Rec()
    n = brain.ask("s", "t", rec.on_sentence, rec.on_done)
    assert rec.ev.wait(5) and rec.done == [(n, False, "spawn")]
    brain.close()

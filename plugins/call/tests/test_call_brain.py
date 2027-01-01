"""앞 담당 — `claude -p` 를 흉내 내는 작은 프로세스로 잰다(이슈 #20871 설계 4.4). 진짜 claude 는 안 띄운다."""
import json
import os
import re
import subprocess
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_brain  # noqa: E402
import call_mean  # noqa: E402
from call_mean import Mean  # noqa: E402

# 사람 말의 낱말이 가짜의 할 일이다. 받은 것은 로그 파일에 한 줄씩 적는다.
FAKE = r'''
import json, sys, time
log = open(sys.argv[1], "a")
def out(o): print(json.dumps(o, ensure_ascii=False), flush=True)
def delta(t): out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}}})
def result(err=False): out({"type": "result", "subtype": "error_during_execution" if err else "success", "is_error": err})
def ev(**e): out({"type": "stream_event", "event": e})
def play(steps):
    """글이면 그대로 내고, `["tool", 이름]` 은 진짜가 내는 차례대로(부르기, 받은 것, 다음 메시지)다. `["hang", 늦은 글]` 은 끊기를 기다린다 → 늦은 글, `deaf` 면 끊기를 못 듣는다."""
    ev(type="message_start")
    for s in steps:
        if isinstance(s, str):
            delta(s)
        elif s[0] == "tool":
            ev(type="content_block_start", content_block={"type": "tool_use", "name": "mcp__console__" + s[1]})
            ev(type="content_block_delta", delta={"type": "input_json_delta", "partial_json": "{}"})
            ev(type="message_stop")
            out({"type": "user", "message": {"content": [{"type": "tool_result"}]}})
            ev(type="message_start")
        else:
            return s[0], s[-1]
    result()
    return "", ""
slow = deaf = False
late = ""
for line in sys.stdin:
    o = json.loads(line)
    log.write(line); log.flush()
    if o["type"] == "control_request":
        out({"type": "control_response"})
        if slow and not deaf:
            slow = False
            if late:
                delta(late)
            result(True)
        continue
    text = o["message"]["content"][0]["text"].rsplit("[사람의 말]\n", 1)[-1].rsplit("\n\n", 1)[0]
    out({"type": "system", "subtype": "init"})
    if text.startswith("각본"):
        how, late = play(json.loads(text[2:]))
        slow, deaf = bool(how), how == "deaf"
    elif "죽어" in text:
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
        for t in ("시험을 다시 돌려 달", "라고 전할게요.\n[", "뜻", "] 시험을 다시", " 돌린다.\n[뜻 위", "험] 운영에 배포한다\n[넘", "김", "]"):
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
        self.said, self.done, self.looks = [], [], []
        self.order = []
        self.ev = threading.Event()
        self.first = threading.Event()

    def on_sentence(self, n, i, s):
        self.said.append((n, i, s))
        self.order.append(s)
        self.first.set()

    def on_look(self, n, what):
        self.looks.append((n, what))
        self.order.append(f"<{what}>")

    def on_done(self, n, hand, err, mean):
        self.done.append((n, hand, err))
        self.order.append(f"<끝 {err}>")
        self.mean = mean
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
    n = brain.ask("[상태 한 장]\n없음", text, rec.on_sentence, rec.on_done, rec.on_look)
    return n, rec


def _play(brain, *steps):
    return _ask(brain, "각본" + json.dumps(steps, ensure_ascii=False))


LOOK = {"mcpServers": {"console": {"command": "python3", "args": ["x.py"], "env": {"A": "가"}}}}


def test_split_sentences():
    assert call_brain.split("네, 넷까지 끝냈어요. 0.3초예요! 더 볼까요?") == ["네,", "넷까지 끝냈어요.", "0.3초예요!", "더 볼까요?"]
    # 열다섯 자를 넘은 첫 문장은 쉼표에서 안 끊고, 둘째 문장부터는 쉼표를 안 본다
    assert call_brain.split("지금 받아쓰기 모델을 여섯 가운데, 넷 쟀어요. 네, 그래요.") == ["지금 받아쓰기 모델을 여섯 가운데, 넷 쟀어요.", "네, 그래요."]
    assert call_brain.split("1,000건이에요. ") == ["1,000건이에요."]
    assert call_brain.split("전할게요.\n[넘김]") == ["전할게요."] == call_brain.split("전할게요.\n[넘김 없음]")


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
    assert rec.mean == Mean([{"t": "시험을 다시 돌린다", "k": ""}, {"t": "운영에 배포한다", "k": "card"}], False)


@pytest.mark.parametrize("size", [1, 2, 3, 7, 100])
def test_meaning_lines_are_never_spoken_however_they_are_split(size):
    """줄을 안 바꾸고 붙여 와도, 뜻 줄이 먼저 와도 소리 낼 말만 나간다."""
    for raw in ("전할게요. 곧이요[뜻] 문서를 고친다.\n[ 뜻 결정 ] 넷으로 정하려 한다. 끝.\n[넘김]", "[뜻] 문서를 고친다.\n전할게요. 곧이요\n[넘김]"):
        turn = call_brain._Turn(1, "", None, None)
        said = [args[2] for i in range(0, len(raw), size) for _, _, args in turn.take(raw[i:i + size])]
        end = turn.end("")
        said += [args[2] for _, _, args in end[:-1]]
        assert said == ["전할게요.", "곧이요"] and end[-1][2][1] is True and end[-1][2][3].rows[0]["t"] == "문서를 고친다"
        assert call_brain.split(raw) == ["전할게요.", "곧이요"]


def test_the_sentence_before_a_meaning_line_does_not_wait_for_it():
    turn = call_brain._Turn(1, "", None, None)
    assert [a[2] for _, _, a in turn.take("0.3초 [뜻")] == ["0.3초"]


def test_an_answer_that_failed_has_no_meaning(make):
    _, rec = _ask(make(), "한도")
    assert rec.ev.wait(5) and rec.mean == Mean([], False)


def test_plain_returns_the_whole_text(make, fake):
    brain = make(system="견줘라", tail="(꼴대로)", plain=True)
    n, rec = _ask(brain, "맡겨")
    assert rec.ev.wait(5) and not rec.said
    assert rec.done == [(n, "시험을 다시 돌려 달라고 전할게요.\n[뜻] 시험을 다시 돌린다.\n[뜻 위험] 운영에 배포한다\n[넘김]", "")] and rec.mean is None
    argv = fake.calls[0][0]
    assert argv[argv.index("--system-prompt") + 1] == "견줘라" and "(꼴대로)" in fake.log.read_text()
    n, rec = _ask(brain, "한도")
    assert rec.ev.wait(5) and rec.done == [(n, "", "model")] and rec.mean is None


def test_a_stage_direction_is_not_asked_for_a_meaning(make, fake):
    brain = make()
    for text in ("(통화가 이어졌다. 첫마디를 한다.)", "또"):
        _, rec = _ask(brain, text)
        assert rec.ev.wait(5)
    _, rec = _ask(brain, "(맡겨)")
    assert rec.ev.wait(5) and rec.mean == Mean([], False)
    first, second, _ = fake.log.read_text().splitlines()
    assert call_brain.STAGE_TAIL in first and call_brain.TAIL not in first and call_brain.TAIL in second


def test_the_end_of_a_question_fits_what_is_asked(make):
    """앞에 적은 지시만으로는 haiku 가 기다리던 부탁을 빠뜨리고(열에 넷) sonnet 은 말만 하고 안 넘긴다. 물음의 맨 끝에 다시 적는다."""
    haiku, sonnet = make(), make("sonnet")
    sheet = f"[상태 한 장]{call_mean.PEND}시험을 돌린다"
    assert haiku._message("[상태 한 장]", "또", False).endswith("\n\n" + call_brain.TAIL)
    assert haiku._message(sheet, "또", False).endswith(call_brain.PEND_TAIL)
    assert sonnet._message("[상태 한 장]", "또", False).endswith(f"{call_brain.HAND_TAIL}\n{call_brain.NOW_TAIL}")
    only = sonnet._message(sheet, call_mean.ONLY.format(q="또 {하나}"), False)
    assert "또 {하나}" in only and call_brain.ONLY_TAIL in only and call_brain.PEND_TAIL in only and call_brain.TAIL not in only and call_brain.HAND_TAIL not in only and call_brain.NOW_TAIL not in only


def test_warm_starts_the_process_before_the_first_question(make, fake):
    brain = make()
    brain.warm()
    brain.warm()
    assert len(fake.procs) == 1
    _, rec = _ask(brain, "또")
    assert rec.ev.wait(5) and len(fake.procs) == 1
    brain.close()
    brain.warm()
    assert len(fake.procs) == 1


def test_a_broken_character_from_the_model_is_neither_spoken_nor_shown():
    """모델이 45줄에 한 번 U+FFFD 를 냈다(이슈 #20871, 안드로이드 실측 「몇 개 \ufffd쟀는지」)."""
    said = call_brain._Turn(1, "몇 개?", None, None).take("몇 개 \ufffd쟀는지 물어볼게요. 끝.", True)
    assert said and "\ufffd" not in repr(said) and "몇 개 쟀는지" in repr(said)
    assert "\ufffd" not in "".join(call_brain.split("넷\ufffd까지요."))


def test_the_instructions_hold_no_fact_the_model_could_repeat():
    """예문 「넷까지 쟀어요.」를 haiku 가 상관없는 이슈에서도 첫마디로 말하고 「아니, …」로 고쳤다(이슈 #20871, 독립 확인이 찾음)."""
    opening = call_brain.SYSTEM.split("What you know")[0]
    assert "넷까지" not in call_brain.SYSTEM and "가운데" not in opening and "한 건" not in opening


@pytest.mark.parametrize("text,want", [
    ("듣고 있어요. 이 말은 console 스크립트 지시라서 상태 한 장만 보고 짧게 답해요.", ["듣고 있어요."]),
    ("<reasoningeffort>5</reasoningeffort>", []),
    ("<invoke name=\"noop\">\n</invoke>\n쉬고 있어요.", ["쉬고 있어요."]),
    ("bash\n\nIgnore it. GPU 는 쉬고 있어요. 87.", ["GPU 는 쉬고 있어요.", "87."]),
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


def _cli_logs(root, cwd, *, at=None):
    """CLI 가 `cwd` 에서 돌며 남기는 꼴."""
    d = root / "claude-cli-nodejs" / re.sub(r"[^a-zA-Z0-9]", "-", os.path.realpath(cwd))
    (d / "mcp-logs-console").mkdir(parents=True)
    (d / "mcp-logs-console" / "a.jsonl").write_text("{}\n")
    if at:
        os.utime(d, (at, at))
    return d


@pytest.fixture(params=("xdg", "home"))
def cache(request, tmp_path, monkeypatch):
    """CLI 의 캐시 자리 — `XDG_CACHE_HOME`, 없으면 `~/.cache`. 작업 폴더의 자리도 임시로 돌린다."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    if request.param == "xdg":
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    (tmp_path / "t_m.p").mkdir()
    monkeypatch.setattr(call_brain.tempfile, "tempdir", str(tmp_path / "t_m.p"))
    return tmp_path / "xdg" if request.param == "xdg" else tmp_path / "home" / ".cache"


def test_the_cli_log_folder_goes_with_the_working_folder(make, fake, cache):
    brain = make()
    _, rec = _ask(brain, "또")
    assert rec.ev.wait(5)
    mine, theirs = _cli_logs(cache, fake.calls[0][2]), _cli_logs(cache, "/somewhere/else")
    brain.close()
    assert not mine.exists() and theirs.exists()


def test_cli_log_folders_left_by_a_dead_console_are_cleared(make, cache, tmp_path):
    """작업 폴더가 없어진 오래된 것만. 우리 이름 꼴이 아닌 것과 링크는 안 건드린다."""
    tmp, old = tmp_path / "t_m.p", time.time() - call_brain.LEFT_S - 60
    gone = _cli_logs(cache, str(tmp / "wdcall-_gone"), at=old)
    young = _cli_logs(cache, str(tmp / "wdcall-young"))
    (tmp / "wdcall-_live").mkdir()
    (tmp / "wdcall-_live" / "x").write_text("")                     # 무엇이 든 작업 폴더는 남는다
    live = _cli_logs(cache, str(tmp / "wdcall-_live"), at=old)
    other = _cli_logs(cache, str(tmp / "other-old"), at=old)
    (tmp_path / "keep").mkdir()
    (tmp_path / "keep" / "x").write_text("")
    link = gone.parent / (gone.name + "-link")
    link.symlink_to(tmp_path / "keep")
    os.utime(link, (old, old), follow_symlinks=False)
    _, rec = _ask(make(), "또")
    assert rec.ev.wait(5)
    assert not gone.exists() and young.exists() and live.exists() and other.exists()
    assert link.is_symlink() and (tmp_path / "keep" / "x").exists()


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


# ── 찾아보기 ──
def test_a_lookup_is_told_between_the_opener_and_the_answer(make):
    n, rec = _play(make(look=LOOK), "잠깐만요, 볼게요", ["tool", "issues"], "이름의 이슈는 둘이에요.", " 하나는 [", "뜻] 이슈를 묻는다")
    assert rec.ev.wait(5)
    assert rec.order == ["잠깐만요,", "볼게요", "<issues>", "이름의 이슈는 둘이에요.", "하나는", "<끝 >"]
    assert rec.looks == [(n, "issues")] and [i for _, i, _ in rec.said] == [0, 1, 2, 3]
    assert rec.mean == Mean([{"t": "이슈를 묻는다", "k": ""}], False)


def test_an_answer_without_a_lookup_or_a_listener_is_as_before(make):
    brain = make(look=LOOK)
    _, rec = _play(brain, "네, 끝났어요.")
    assert rec.ev.wait(5) and not rec.looks
    rec = Rec()
    brain.ask("장", "각본" + json.dumps(["볼게요.", ["tool", "queue"], "비었어요."], ensure_ascii=False), rec.on_sentence, rec.on_done)
    assert rec.ev.wait(5) and rec.order == ["볼게요.", "비었어요.", "<끝 >"]


def test_two_messages_do_not_run_together_even_without_a_lookup():
    turn = call_brain._Turn(1, "", None, None)
    brain = call_brain.Brain("haiku", spawn=lambda *_a, **_k: None)
    brain._cur = turn
    said = []
    for ev in ({"type": "message_start"}, {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "볼게"}}, {"type": "message_start"},
               {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "둘이에요."}}):
        said += [a[2] for _, _, a in brain._line("stream_event", {"event": ev})]
    assert said == ["볼게", "둘이에요."]


@pytest.mark.parametrize("before,after,hand,mean", [
    ("[뜻] 줄을 본다\n[넘김]\n", "셋이에요.\n[뜻] 몇인지 묻는다", False, ["몇인지 묻는다"]),
    ("볼게요.\n", "다시 할게요.\n[뜻] 시험을 돌린다\n[넘김]", True, ["시험을 돌린다"]),
    ("[뜻] 줄을 묻는다\n", "셋이에요.", False, ["줄을 묻는다"]),
    ("[뜻] 시험을 돌린다\n[넘김]\n", "그럼 할게요.", True, ["시험을 돌린다"])])
def test_what_was_written_after_the_last_lookup_wins(make, before, after, hand, mean):
    n, rec = _play(make(look=LOOK), before, ["tool", "find"], after)
    assert rec.ev.wait(5) and rec.done == [(n, hand, "")] and [r["t"] for r in rec.mean.rows] == mean


def _after(brain, fake):
    """다음 물음과 그것이 받은 머리 글."""
    n, rec = _ask(brain, "응")
    assert rec.ev.wait(5) and rec.done == [(n, False, "")]
    return json.loads(fake.log.read_text().splitlines()[-1])["message"]["content"][0]["text"]


def test_the_lookup_past_the_cap_ends_the_answer_once(make, fake):
    brain = make(look=LOOK)
    n, rec = _play(brain, "볼게요.", *[["tool", w] for w in ("issues", "issue", "find", "issue", "find", "queue")], ["hang", "늦은 말이에요. "])
    assert rec.ev.wait(5) and rec.mean == Mean([], False)
    head = _after(brain, fake)
    assert rec.order == ["볼게요.", "<issues>", "<issue>", "<find>", "<issue>", "<find>", "<끝 look>"] and rec.done == [(n, False, "look")]
    assert '"interrupt"' in fake.log.read_text() and len(fake.procs) == 1
    assert head.startswith(call_brain.LOOK_NOTE) and call_brain.DROPPED_NOTE not in head
    assert call_brain.LOOK_NOTE not in _after(brain, fake)


def test_lookups_up_to_the_cap_still_end_in_an_answer(make):
    """지시문의 세 번을 넘겨도 답을 말한다 — 끊는 것은 상한을 넘긴 때뿐이다."""
    n = call_brain.LOOK_MAX
    _, rec = _play(make(look=LOOK), *[["tool", "find"]] * n, "찾았어요.")
    assert "At most three lookups" in call_brain.SYSTEM and n > 3
    assert rec.ev.wait(5) and rec.order == ["<find>"] * n + ["찾았어요.", "<끝 >"]


def test_looking_too_long_ends_the_answer_but_answering_does_not(make, fake, monkeypatch):
    assert (call_brain.LOOK_MAX, call_brain.LOOK_S) == (5, 12.0)
    monkeypatch.setattr(call_brain, "LOOK_S", 0.3)
    brain = make(look=LOOK)
    n, rec = _play(brain, "볼게요.", ["tool", "find"], ["hang", "늦은 말이에요. "])
    assert rec.ev.wait(5) and rec.done == [(n, False, "look")]
    assert _after(brain, fake).startswith(call_brain.LOOK_NOTE)
    assert rec.order == ["볼게요.", "<find>", "<끝 look>"]
    n, rec = _play(brain, ["tool", "find"], "둘이에요. ", ["hang", ""])       # 답을 말하는 중이다
    assert rec.first.wait(5) and not rec.ev.wait(0.8)
    brain.drop(n)


def test_a_process_that_ignores_the_stop_is_replaced_and_still_told(make, fake, monkeypatch):
    monkeypatch.setattr(call_brain, "LOOK_S", 0.2)
    monkeypatch.setattr(call_brain, "DROP_TIMEOUT", 0.3)
    brain = make(look=LOOK)
    n, rec = _play(brain, ["tool", "find"], ["deaf", ""])
    assert rec.ev.wait(5)
    head = _after(brain, fake)
    assert head.startswith(call_brain.LOOK_NOTE) and len(fake.procs) == 2 and rec.done == [(n, False, "look")]


def test_a_dropped_next_question_keeps_the_note(make, fake, monkeypatch):
    """말이 끝나기 전에 미리 물은 「응」이 버려지고 「응, 해 줘」로 다시 온다."""
    monkeypatch.setattr(call_brain, "LOOK_S", 0.2)
    brain = make(look=LOOK)
    _, rec = _play(brain, ["tool", "find"], ["hang", ""])
    assert rec.ev.wait(5)
    n, rec = _ask(brain, "천천히")
    assert rec.first.wait(5)
    brain.drop(n)
    head = _after(brain, fake)
    assert head.startswith(f"{call_brain.LOOK_NOTE}\n{call_brain.DROPPED_NOTE}\n")


def test_drop_while_looking_silences(make, fake, monkeypatch):
    monkeypatch.setattr(call_brain, "LOOK_S", 0.4)
    brain = make(look=LOOK)
    n, rec = _play(brain, "볼게요.", ["tool", "find"], ["hang", "늦은 말이에요. "])
    for _ in range(100):
        if rec.looks:
            break
        time.sleep(0.02)
    brain.drop(n)
    head = _after(brain, fake)
    time.sleep(0.6)
    assert rec.order == ["볼게요.", "<find>"] and head.startswith(call_brain.DROPPED_NOTE)


def test_nothing_of_an_answer_comes_after_its_end():
    """읽는 스레드가 쥔 문장과 지켜보는 스레드의 끝이 엇갈려도 끝이 마지막이고 한 번이다."""
    rec = Rec()
    turn = call_brain._Turn(1, "", rec.on_sentence, rec.on_done)
    late = turn.take("늦은 말이에요. ")
    call_brain._run(turn.end("look"))
    call_brain._run(late + turn.end("look"))
    assert rec.order == ["<끝 look>"]


def test_the_tools_are_attached_only_when_given(make, fake):
    plain, tools = make("opus").argv(), make("opus", look=LOOK).argv()
    at = tools.index("--tools") + 2
    assert tools[at:at + 4] == ["--mcp-config", json.dumps(LOOK, ensure_ascii=False), "--allowedTools", "mcp__console"]
    assert tools[:at] + tools[at + 4:] == plain and tools[at - 1] == ""


def test_console_directions_do_not_look_things_up(make):
    only = call_mean.ONLY.format(q="또")
    for text, stage in (("(통화가 이어졌다.)", True), (only, False)):
        assert call_brain.NO_LOOK_TAIL in make("opus", look=LOOK)._message("장", text, stage)
        assert call_brain.NO_LOOK_TAIL not in make("opus")._message("장", text, stage)
    assert call_brain.NO_LOOK_TAIL not in make("opus", look=LOOK)._message("장", "또", False)


# ── 지시문 ──
def test_the_name_goes_into_the_instructions():
    assert call_brain.system("아르고").startswith("You are 아르고, the person's own assistant, talking")
    assert call_brain.system("준").startswith("You are 준, the") and call_brain.system(" ").startswith("You are the person's own assistant, talking")
    assert call_brain.SYSTEM == call_brain.system() and "아르고" not in call_brain.SYSTEM


@pytest.mark.parametrize("name,first", [("아르고", "네, 아르고예요."), ("준", "네, 준이에요."), ("", "네, 듣고 있어요."), ("  ", "네, 듣고 있어요."), ("Argo", "네, Argo예요.")])
def test_the_greeting_fits_the_name(name, first):
    ask, instead = call_brain.greeting(name)
    assert instead == first and f"「{first}」" in ask and ask.startswith("(") and ask.endswith(")")


def test_how_much_is_said_follows_the_setting():
    short, normal, long = (call_brain.system("아르고", t) for t in ("short", "normal", "long"))
    assert "about 45 Korean" in short and "only when they ask" in short
    assert "about 80 Korean" in normal and "about 180 Korean" in long
    assert call_brain.system("아르고", "?") == normal == call_brain.system("아르고")


def test_a_result_shown_only_on_screen_is_not_promised_aloud():
    say, text = call_brain.system("아르고"), call_brain.system("아르고", result="text")
    assert "tell them here when it is done" in say and "tell them in this call" in say and "끝나면 화면에 올려 둘게요" not in say
    assert "tell them here" not in text and "tell them in this call" not in text and "끝나면 화면에 올려 둘게요" in text


def test_the_instructions_never_talk_about_a_session():
    for talk in ("short", "normal", "long"):
        for result in ("say", "text"):
            got = call_brain.system("아르고", talk, result)
            assert not re.search("세션|전할게요|@", got)
    for tail in (call_brain.TAIL, call_brain.HAND_TAIL, call_brain.NOW_TAIL, call_brain.PEND_TAIL, call_brain.LOOK_NOTE, call_mean.ONLY, *call_brain.greeting("준")):
        assert "세션" not in tail and "전할" not in tail and "전해" not in tail


# ── 적는 순간에 짓는 상태 한 장(아이디어 통화, 이슈 #20896) ──
class Sheets:
    """부를 때마다 `fresh` 를 적는다."""

    def __init__(self):
        self.got = []

    def ask(self, brain, text, wait=True):
        rec = Rec()
        n = brain.ask(lambda fresh: self.got.append((text, fresh)) or f"[장 {len(self.got)}]", f"[사람의 말]\n{text}", None, rec.on_done)
        assert not wait or rec.ev.wait(5)
        return n, rec


def _sent(fake):
    got = [json.loads(ln) for ln in fake.log.read_text().splitlines()]
    return [o["message"]["content"][0]["text"] for o in got if o["type"] == "user"]


def test_the_sheet_is_built_when_written_and_knows_a_new_process(make, fake):
    brain, s = make(plain=True, tail="(꼬리)"), Sheets()
    brain.warm()
    s.ask(brain, "하나")
    s.ask(brain, "둘")
    fake.procs[0].kill()
    fake.procs[0].wait(5)
    s.ask(brain, "셋")
    assert s.got == [("하나", True), ("둘", False), ("셋", True)]
    assert _sent(fake)[1] == "[장 2]\n\n[사람의 말]\n둘\n\n(꼬리)"


def test_a_question_dropped_before_it_is_written_never_builds_a_sheet(make, fake):
    brain, s = make(plain=True), Sheets()
    slow, _ = s.ask(brain, "천천히", wait=False)
    while not fake.log.exists() or not fake.log.read_text():
        time.sleep(0.01)
    with brain._lock:                       # 앞 답이 끊기기를 기다리는 동안에는 밀린 물음이 안 적힌다
        s.ask(brain, "버릴 말", wait=False)
        s.ask(brain, "남을 말", wait=False)
    while len(s.got) < 2:
        time.sleep(0.01)
    assert [t for t, _f in s.got] == ["천천히", "남을 말"]


def test_the_sheet_is_whole_again_after_the_thirtieth_question(make, fake, monkeypatch):
    monkeypatch.setattr(call_brain, "RECYCLE", 3)
    brain, s = make(plain=True), Sheets()
    for i in range(5):
        s.ask(brain, str(i))
    assert [f for _t, f in s.got] == [True, False, False, True, False]


def test_a_sheet_that_fails_ends_the_answer_and_the_next_one_works(make, fake):
    brain, rec = make(plain=True), Rec()

    def broken(_fresh):
        raise ValueError("오간 말")
    n = brain.ask(broken, "하나", None, rec.on_done)
    assert rec.ev.wait(5) and rec.done == [(n, "", "sheet")]
    _, rec = Sheets().ask(brain, "둘")
    assert rec.done[0][2] == ""


def test_a_finished_answer_nobody_heard_is_told_once(make, fake, monkeypatch):
    brain, s = make(plain=True), Sheets()
    n, _ = s.ask(brain, "하나")
    brain.drop(n)
    s.ask(brain, "둘")
    s.ask(brain, "셋")
    assert [t.startswith(call_brain.UNHEARD_NOTE) for t in _sent(fake)] == [False, True, False]
    n, _ = s.ask(brain, "넷")
    fake.procs[0].kill()                    # 새 프로세스는 그 답을 모른다
    fake.procs[0].wait(5)
    brain.drop(n)
    s.ask(brain, "다섯")
    assert call_brain.UNHEARD_NOTE not in _sent(fake)[-1]


def test_spoken_answers_of_an_issue_call_are_never_called_unheard(make, fake):
    brain = make()
    n, rec = _ask(brain, "하나")
    assert rec.ev.wait(5)
    brain.drop(n)
    assert call_brain.UNHEARD_NOTE not in _after(brain, fake)

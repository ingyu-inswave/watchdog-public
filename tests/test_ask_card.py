"""이슈 #20153 — 세션이 사람에게 묻는 것은 늘 결정 카드로: 짧은 물음(`issue-ask --short`), 물음 꼴 가르기(`lib/asktext.py`),
대화 글로만 물은 턴을 되돌리는 `Stop` 훅(`hooks/ask-card.py`)."""
import datetime
import http.server
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import threading

import pytest

import console
import decisions
import tracker
import transcript_data as td
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(WD, "claude-plugin", "hooks", "ask-card.py")
TOKEN = "tok-20153"
SID = "0f0e0d0c-1111-4222-8333-944455556666"
PID = "9782ea6d-99cf-4f02-8254-82d6444d969b"
SITE = "어느 사이트에서 본 증상인가요?"


def _load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


asktext = _load(os.path.join(WD, "claude-plugin", "lib", "asktext.py"), "asktext_20153")
issue_ask = _load(os.path.join(WD, "bin", "issue-ask"), "issue_ask_20153")


# ── 짧은 물음 ─────────────────────────────────────────────────────────────

def test_short_question_without_options_is_free_text_and_never_defaults():
    text, hints = decisions.compose_short(ask=SITE)
    assert hints == []
    d = tracker.parse_decision(text)
    assert (d["title"], d["options"], d["default_opt"]) == (SITE, [], None)
    assert decisions.is_short_note(d["default_note"])
    assert decisions.lint_decision(text) == []


def test_short_question_keeps_options_background_and_links():
    text, hints = decisions.compose_short(ask="어느 쪽인가요?", bg=["로그가 두 사이트 것이다."], goal="증상을 재현한다",
                                          opts=["가 사이트", "나 사이트 => 로그를 다시 받는다"], see=["로그 => /issues/7"])
    assert hints == []
    d = tracker.parse_decision(text)
    assert d["options"] == ["가 사이트", "나 사이트 — 로그를 다시 받는다"] and d["default_opt"] is None
    assert decisions.lint_decision(text) == []


@pytest.mark.parametrize("kw, flag", [
    ({"ask": ""}, "--short:"),
    ({"ask": "이것 · 저것?"}, "--short:"),
    ({"ask": "가" * 61}, "--short:"),
    ({"ask": "어느 쪽?", "opts": ["하나"]}, "--opt:"),
    ({"ask": "어느 쪽?", "opts": list("가나다라마")}, "--opt:"),
    ({"ask": "어느 쪽?", "opts": ["가", " "]}, "--opt 2번째:"),
    ({"ask": "어느 쪽?", "bg": ["가 — 나"]}, "--bg 1번째:"),
    ({"ask": "어느 쪽?", "see": ["로그 => 없음"]}, "--see 1번째:"),
])
def test_short_question_hints_name_the_flag(kw, flag):
    text, hints = decisions.compose_short(**kw)
    assert text == "" and hints[0].startswith(flag)


def test_short_form_is_not_a_way_around_weighty_decisions():
    """판 밖 등록과, 보기를 준 경계 결정은 배경과 결과가 있는 보통 꼴로만 받는다. 보기 없이 알려 달라는 물음은 낱말이 같아도 받는다."""
    tail = f" · 기본값(답 없으면): {decisions.SHORT_NOTE}"
    head = tracker.DECISION_PREFIX
    assert any("판 밖 등록" in p for p in decisions.lint_decision(f"{head} [판 밖 등록] 요약이 틀린다{tail}"))
    _t, hints = decisions.compose_short(ask="규칙을 바꿀까요?", opts=["바꾼다", "둔다"])
    assert any("규칙" in h for h in hints)
    assert decisions.compose_short(ask="예외가 어디서 났나요?")[1] == []
    assert any("합격선" in h for h in decisions.compose_short(ask="이번 합격선을 이대로 승인하시나요?")[1])


def test_ordinary_decision_still_needs_every_field():
    text = f"{tracker.DECISION_PREFIX} 어느 쪽인가 — 1) 가 2) 나 · 기본값(답 없으면): 없음 — 기다린다"
    assert decisions.lint_decision(text)


def _dry(monkeypatch, capsys, *args):
    monkeypatch.setattr(issue_ask, "cli_token", lambda: ("", ""))
    issue_ask.main(["issue-ask", "7", "--dry-run", *args])
    return capsys.readouterr().out


def test_cli_short_needs_only_the_question(monkeypatch, capsys):
    assert SITE in _dry(monkeypatch, capsys, "--short", SITE)


@pytest.mark.parametrize("args, said", [
    (["--short", "가?", "--pick", "1", "--wait"], "--pick, --wait"),
    (["--short", "가?", "--title", "나"], "--title"),
    (["--short", "가?", "--register"], "--register"),
    (["--title", "가"], "--pick, --why"),
    ([], "--short"),
])
def test_cli_separates_the_two_forms(monkeypatch, capsys, args, said):
    with pytest.raises(SystemExit) as e:
        _dry(monkeypatch, capsys, *args)
    assert said in str(e.value)


# ── 물음 꼴 가르기 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, kind", [
    ("둘 중 하나입니다.\n1. 🟢 이 판에서 고친다\n2. 🟡 후속으로 넘긴다", "choices"),
    ("- **1:** 🟢 가\n- **2:** 🔴 나", "choices"),
    ("needs input: 계정 이름", "needs"),
    ("blocked: 다음 회차 수동 발사 대기", "needs"),
    ("**이 작업을 새 이슈로 만들어 바로 시작할까요?** 그동안 시험을 계속합니다.", "question"),      # 굵은 글씨가 물음표를 감쌌다(#20698)
    ("로그를 봤습니다. 어느 사이트인가요?", "question"),
    ("이대로 지울까요?", "question"),
    ("이대로 지울까요?(기본은 1번)", "question"),
    ("이쪽으로 할지요?", "question"),
    ("괜찮으시겠어요?", "question"),
    ("**어느 쪽으로 갈지 정해 주세요.**", "request"),
    ("고칠 화면을 알려 주세요.", "request"),
    ("이슈 화면에서 삭제를 직접 눌러 주세요.", "request"),
])
def test_detects_questions(text, kind):
    assert asktext.detect(text) == kind


@pytest.mark.parametrize("text", [
    "", None, "result: 끝났습니다.",
    "문제가 있으면 알려 주세요.",
    "필요한 것이면 말씀해 주세요.",
    "결정 2409.14에 답해 주세요.",
    "관제소 카드에 답해 주세요.",
    "blocked: 관제소 결정 답 대기 — https://console/issues/7",
    "> 어느 사이트인가요?",
    "화면에 「지울까요?」 가 뜹니다.",
    "```\n어느 쪽인가요?\n1. 🟢 가\n2. 🟢 나\n```",
    "왜 느린가? 캐시가 없어서다.",
    "당신이 할 일: 멈춘 큐를 풀어 주세요.",                 # 끝난 일의 사람 몫은 리포트 「당신이 할 일」이 맡는다
    "1. 🟢 하나만 있는 목록",
])
def test_ignores_what_is_not_a_question(text):
    assert asktext.detect(text) == ""


# ── 멈춤 훅 ───────────────────────────────────────────────────────────────

class Fake:
    """가짜 관제소 — 붙은 이슈와 열린 결정을 낸다. `fail` 이면 500."""

    def __init__(self, issues=({"id": 7, "state": "doing"},), rows=(), fail=False):
        self.seen = []
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.seen.append(self.path)
                obj = {"issues": list(issues)} if self.path.startswith("/api/session/") else list(rows)
                data = json.dumps(obj).encode()
                self.send_response(500 if fail else 200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


def _local(sec):
    return (datetime.datetime.now() + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def box(tmp_path):
    """세션 하나 — 잡 자리와 기록(이 턴은 60초 전에 열렸다)."""
    (tmp_path / "jobs" / SID[:8]).mkdir(parents=True)
    (tmp_path / "home").mkdir()
    start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=60)
    rows = [{"type": "user", "promptId": "옛글", "timestamp": "2026-12-01T00:00:00.000Z"},
            {"type": "user", "promptId": PID, "timestamp": start.strftime("%Y-%m-%dT%H:%M:%S.000Z")},
            {"type": "user", "promptId": PID, "timestamp": "2099-01-01T00:00:00.000Z"}]
    (tmp_path / "t.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows),
                                      encoding="utf-8")
    return tmp_path


def _run(box, base, text=SITE, env=(), **data):
    e = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_JOB_DIR", "WATCHDOG_ASK_CARD")}
    e.update(HOME=str(box / "home"), WATCHDOG_TREE=WD, WATCHDOG_TOKEN=TOKEN, WATCHDOG_OPS=base,
             CLAUDE_JOB_DIR=str(box / "jobs" / SID[:8]), WATCHDOG_SESSION_CTL=str(box / "ctl"))
    e.update(env)
    d = {"hook_event_name": "Stop", "session_id": SID, "prompt_id": PID, "stop_hook_active": False,
         "transcript_path": str(box / "t.jsonl"), "last_assistant_message": text}
    d.update(data)
    p = subprocess.run([sys.executable, HOOK], input=json.dumps({k: v for k, v in d.items() if v is not None}), env=e,
                       capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stderr) == (0, "")
    return json.loads(p.stdout) if p.stdout else None


def test_question_without_a_card_is_sent_back_once_per_user_message(box):
    with Fake() as f:
        out = _run(box, f.base)
        assert out["decision"] == "block"
        assert "issue-ask 7 --short" in out["reason"] and "issue-wait-decision 7" in out["reason"]
        assert _run(box, f.base) is None                                # 같은 사람 글
        assert _run(box, f.base, stop_hook_active=True) is None
        # 다른 훅이 이은 턴이어도 새 사람 글이면 본다
        assert _run(box, f.base, prompt_id="다음글", stop_hook_active=True)["decision"] == "block"


def test_old_cli_without_prompt_id_relies_on_stop_hook_active(box):
    with Fake() as f:
        assert _run(box, f.base, prompt_id=None)["decision"] == "block"
        assert _run(box, f.base, prompt_id=None, stop_hook_active=True) is None


def test_no_network_unless_the_text_asks(box):
    with Fake() as f:
        assert _run(box, f.base, text="result: 끝났습니다.") is None
        assert f.seen == []


def test_terminal_subagent_and_switch_are_left_alone(box):
    with Fake() as f:
        assert _run(box, f.base, env={"CLAUDE_JOB_DIR": ""}) is None
        assert _run(box, f.base, agent_id="a1") is None
        assert _run(box, f.base, env={"WATCHDOG_ASK_CARD": "off"}) is None
        assert f.seen == []


def test_child_claude_of_a_background_session_is_left_alone(box):
    """백그라운드 세션이 부른 `claude -p` 는 잡 자리를 물려받지만 그 글은 부른 세션이 읽는다."""
    with Fake() as f:
        assert _run(box, f.base, session_id="11111111-2222-4333-8444-555566667777") is None
        assert f.seen == []


@pytest.mark.parametrize("more, blocked", [([], False), ([td.tool_use("Bash", tid="toolu_b", inp={"command": "ls"})], True)])
def test_question_card_past_its_deadline_already_stands(box, more, blocked):
    """마감 글이 물음을 글로 다시 적으라고 시킨다. 그 뒤 다른 도구를 쓰면 카드가 내려가므로 다시 본다."""
    msg = _load(os.path.join(WD, "claude-plugin", "hooks", "perm-ask.py"), "perm_ask_20153").CARD_DEADLINE_MSG
    rows = [td.tool_use("AskUserQuestion", tid="toolu_q", inp={}), td.tool_result("toolu_q", text=msg, error=True), *more]
    with open(box / "t.jsonl", "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))
    with Fake() as f:
        assert bool(_run(box, f.base)) is blocked


def test_session_without_an_issue_is_left_alone(box):
    with Fake(issues=()) as f:
        assert _run(box, f.base) is None


def test_plain_chat_is_never_sent_back_for_a_card(box):
    """일반 대화(이슈 #20544)는 사람이 앞에 앉은 창이라 대화 글로 묻는다 — 결정 카드를 시키지 않는다. `kind` 가 없는 옛 콘솔 응답과
    이슈 행은 지금과 같다. 커밋으로 붙은 이슈가 곁들어도 주 줄이 대화면 대화다."""
    with Fake(issues=({"id": 7, "state": "open", "kind": "chat", "origin": "launch"},)) as f:
        assert _run(box, f.base) is None
        assert f.seen == ["/api/session/%s/issues" % SID[:8]]            # 열린 결정까지 읽지 않는다
    with Fake(issues=({"id": 7, "state": "open", "kind": "chat", "origin": "launch"},
                      {"id": 9, "state": "doing", "kind": "normal", "origin": "commit"})) as f:
        assert _run(box, f.base, prompt_id="둘째") is None
    for kind in ({"kind": "normal"}, {}):
        with Fake(issues=({"id": 7, "state": "doing", **kind},)) as f:
            assert _run(box, f.base, prompt_id="셋째" + str(len(kind)))["decision"] == "block"


@pytest.mark.parametrize("age, issue, text, blocked", [
    (-5, 7, SITE, False),                                   # 이번 턴에 올렸다
    (-5, 7, "1. 🟢 가\n2. 🟡 나", False),
    (-600, 7, SITE, False),                                 # 앞 턴 결정을 다시 말한 것으로 본다
    (-600, 7, "1. 🟢 가\n2. 🟡 나", True),                   # 새 보기를 늘어놓았다
    (-5, 8, SITE, True),                                    # 남의 이슈 결정
])
def test_open_decisions_decide_whether_it_is_covered(box, age, issue, text, blocked):
    with Fake(rows=[{"issue_id": issue, "created": _local(age)}]) as f:
        assert bool(_run(box, f.base, text=text)) is blocked


def test_unreadable_transcript_trusts_an_open_decision(box):
    with Fake(rows=[{"issue_id": 7, "created": _local(-600)}]) as f:
        assert _run(box, f.base, text="1. 🟢 가\n2. 🟡 나", transcript_path=str(box / "없음")) is None


def test_open_issue_wins_and_a_closed_one_says_so(box):
    with Fake(issues=({"id": 7, "state": "done"}, {"id": 9, "state": "doing"})) as f:
        assert "issue-ask 9 --short" in _run(box, f.base)["reason"]
    # 커밋으로 우연히 붙은 열린 이슈는 닫힌 주 이슈 대신 고르지 않는다
    with Fake(issues=({"id": 7, "state": "done", "origin": "launch"}, {"id": 9, "state": "doing", "origin": "commit"})) as f:
        r = _run(box, f.base, prompt_id="둘째")["reason"]
    assert "#7 is already closed" in r and "--attach" in r and "issue-wait-decision <new issue>" in r
    assert "issue-ask 7" not in r and "issue-wait-decision 7" not in r and "#9" not in r
    with Fake(issues=({"id": 9, "state": "doing", "origin": "commit"},)) as f:
        assert "issue-ask 9 --short" in _run(box, f.base, prompt_id="셋째")["reason"]


def test_failures_never_hold_the_session(box):
    with Fake(fail=True) as f:
        assert _run(box, f.base) is None
    assert _run(box, "http://127.0.0.1:9") is None
    assert _run(box, "http://127.0.0.1:9", env={"WATCHDOG_TREE": ""}) is None
    assert _run(box, "http://127.0.0.1:9", session_id="../밖") is None
    with Fake() as f:
        (box / "ctl").write_text("디렉터리가 아니다", encoding="utf-8")   # 표식을 못 쓰면 되돌리지 않는다
        assert _run(box, f.base) is None


def test_hook_then_short_card_then_quiet_with_the_real_console(box, monkeypatch):
    """진짜 콘솔 — 물음 글을 되돌리고, 시킨 대로 짧은 카드를 올리면 결정이 서고, 같은 턴과 다음 턴의 같은 물음은 조용하다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    conn = tracker.connect()
    iid = tracker.create(conn, "현장 증상 보기", size="S")
    tracker.add_session(conn, iid, "", claude_sid=SID, bg_id=SID[:8])
    conn.close()
    with LiveConsole() as lc:
        out = _run(box, lc.base)
        assert f"issue-ask {iid} --short" in out["reason"]
        env = dict(os.environ, HOME=str(box / "home"), WATCHDOG_TOKEN=TOKEN, WATCHDOG_OPS=lc.base)
        p = subprocess.run([sys.executable, os.path.join(WD, "bin", "issue-ask"), str(iid), "--short", SITE], env=env,
                           capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        conn = tracker.connect()
        rows = tracker.decisions(conn, iid, state="open")
        conn.close()
        assert [(r["title"], r["default_opt"]) for r in rows] == [(SITE, None)]
        os.unlink(box / "ctl" / SID / "ask-card")           # 표식이 아니라 결정을 보고 조용해지는지
        assert _run(box, lc.base) is None
        assert _run(box, lc.base, prompt_id="다음글") is None

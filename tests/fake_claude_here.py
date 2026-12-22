#!/usr/bin/env python3
"""가짜 `claude` — 「여기서 묻기」(이슈 #20628)의 시험과 브라우저 하네스가 진짜 대신 부른다. 표준 라이브러리만 쓰고 관제소 모듈을 싣지 않는다.

끼우는 법: 사본 콘솔은 `WATCHDOG_CLAUDE_BIN=<이 파일의 절대경로>`, `WATCHDOG_CLAUDE_RUN_SSH=local` 로 띄운다(ssh 너머로는 아래
환경변수가 안 간다). pytest 안에서는 `claude_run.CLAUDE_BIN`·`claude_run.SSH` 를 바꾼다(`tests/test_herask_run.py` 의 `fake`).

갈리는 것은 환경변수뿐이고, 부를 때마다 새로 읽는다.

HERE_FAKE       답의 꼴. 비면 `ok`. `@<파일>` 이면 그 파일의 글을 읽는다 — 콘솔을 다시 안 띄우고 장면을 바꿀 때 쓴다.
    ok      `tests/fixtures/here_ask.jsonl` 그대로. 이어 묻기는 [여기서] 토막 하나, 웹은 글과 출처 둘(하나는 결과에 없는 주소)
    none    [모름] 과 [여기서]. 웹은 [없음]
    plain   표식 없는 글. 웹도 출처 없는 글
    slow    `ok` 와 같은 글을 조각마다 늦춰 흘린다(HERE_FAKE_MS 가 없으면 300ms)
    cut     글을 절반만 흘리고 `result` 없이 rc 1 로 끝난다
    fail    글 없이 오류 `result`
    limit   글 없이 계정 한도 `result`(HERE_FAKE_RESETS, 없으면 `7:20pm (Asia/Seoul)`)
    hang    첫 줄만 내고 답이 없다. SIGTERM 도 안 듣는다
HERE_FAKE_MS        글 조각 사이의 틈(ms)
HERE_FAKE_FIRST_MS  첫 글자 앞의 틈(ms). 두 값 모두 `@<파일>` 이면 그 파일의 수를 읽는다
HERE_FAKE_GO        파일 경로. 글을 절반 흘린 뒤 이 파일이 생길 때까지 기다린다 — 시험이 시간 대신 조건으로 순서를 맞춘다
HERE_FAKE_LOG       받은 것을 부름마다 JSON 한 줄로 적는다: {"argv","stdin","cwd","pid","mode"}. stdin 을 다 읽은 뒤에 적는다
HERE_FAKE_PROJECTS  있으면 진짜처럼 `<여기>/<폴더 이름>/<세션>.jsonl` 에 기록을 남기고, `--resume` 할 기록이 없으면 rc 1 로 진다.
                    콘솔의 `WATCHDOG_CLAUDE_PROJECTS` 와 같은 자리여야 이어 묻기가 기록을 찾는다. 없으면 아무것도 안 쓴다
HERE_FAKE_COST      부름 하나의 값(달러). `result` 에는 진짜처럼 그 세션의 누적값을 싣는다. 없으면 0.02
"""
import datetime
import json
import os
import re
import signal
import sys
import time

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "here_ask.jsonl")
MORE = "[여기서] 앞에서 읽은 글로 답하면, 3절이 그 순서를 정한다."
NONE = "[모름] 처음 보는 이름이라 뜻을 모른다.\n[여기서] 이름만 나오고 설명은 없다."
PLAIN = "표식 없이 온 답이다. 글로만 보인다."
WEB = "터미널에서 도는 오픈소스 코딩 도구다.\n[출처] https://opencode.example/docs\n[출처] https://made-up.example/x"
WEB_FOUND = "Links: https://opencode.example/docs"


def out(row):
    sys.stdout.write(json.dumps(row, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def event(ev, sid):
    out({"type": "stream_event", "event": ev, "session_id": sid})


def mode_of():
    m = os.environ.get("HERE_FAKE") or "ok"
    if m.startswith("@"):
        try:
            with open(m[1:], encoding="utf-8") as f:
                m = f.read().strip() or "ok"
        except FileNotFoundError:
            m = "ok"
    return m


def ms(name, default=0):
    v = os.environ.get(name) or ""
    if v.startswith("@"):
        try:
            with open(v[1:], encoding="utf-8") as f:
                v = f.read().strip()
        except OSError:
            v = ""
    return int(v or default) / 1000


def fixture_text():
    with open(FIXTURE, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    return [r["event"]["delta"]["text"] for r in rows
            if r["type"] == "stream_event" and (r["event"].get("delta") or {}).get("type") == "text_delta"]


def pieces(mode, resume, web):
    if mode == "none":
        text = "[없음]" if web else NONE
    elif mode == "plain":
        text = PLAIN
    elif web:
        text = WEB
    elif resume:
        text = MORE
    else:
        return fixture_text()
    return [text[i:i + 5] for i in range(0, len(text), 5)]


def transcript(sid):
    root = os.environ.get("HERE_FAKE_PROJECTS")
    return os.path.join(root, re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()), sid + ".jsonl") if root else ""


def keep(path, sid, model, text):
    """세션 기록 한 줄 — `usagescan` 이 「호출」로 세는 꼴이다."""
    if not path:
        return 1
    os.makedirs(os.path.dirname(path), exist_ok=True)
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    with open(path, "a+", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "sessionId": sid, "entrypoint": "sdk-cli", "timestamp": at, "cwd": os.getcwd(),
                            "uuid": f"{sid}-{os.getpid()}", "requestId": f"req-{os.getpid()}",
                            "message": {"id": f"msg-{os.getpid()}", "model": "claude-" + model, "role": "assistant",
                                        "content": [{"type": "text", "text": text}],
                                        "usage": {"input_tokens": 2, "cache_creation_input_tokens": 750, "cache_read_input_tokens": 0,
                                                  "output_tokens": 60}}}, ensure_ascii=False) + "\n")
        f.seek(0)
        return sum(1 for _ in f)


def main():
    argv, mode = sys.argv[1:], mode_of()
    if mode == "hang":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)

    def arg(name):
        return argv[argv.index(name) + 1] if name in argv else ""

    prompt = sys.stdin.read()
    if os.environ.get("HERE_FAKE_LOG"):
        line = json.dumps({"argv": argv, "stdin": prompt, "cwd": os.getcwd(), "pid": os.getpid(), "mode": mode}, ensure_ascii=False)
        with open(os.environ["HERE_FAKE_LOG"], "a", encoding="utf-8") as f:
            f.write(line + "\n")
    resume, web = "--resume" in argv, arg("--tools") == "WebSearch"
    sid = arg("--resume") or arg("--session-id")
    path = transcript(sid)
    if resume and path and not os.path.exists(path):
        sys.exit(f"No conversation found with session ID: {sid}")
    out({"type": "system", "subtype": "init", "session_id": sid})
    if mode == "hang":
        while True:
            time.sleep(60)

    def result(**kw):
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "duration_ms": 1876, **kw})

    if mode in ("fail", "limit"):
        why = ("You've hit your session limit · resets " + (os.environ.get("HERE_FAKE_RESETS") or "7:20pm (Asia/Seoul)")
               if mode == "limit" else "API Error: 500 Internal server error")
        result(is_error=True, result=why, total_cost_usd=0)
        sys.exit(1)

    if web and mode != "none":
        out({"type": "user", "session_id": sid, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": WEB_FOUND}]}})
    todo = pieces(mode, resume, web)
    half = max(1, len(todo) // 2)
    event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}, sid)
    time.sleep(ms("HERE_FAKE_FIRST_MS"))
    for i, piece in enumerate(todo):
        if i == half:
            if mode == "cut":
                sys.exit(1)
            go = os.environ.get("HERE_FAKE_GO")
            while go and not os.path.exists(go):
                time.sleep(0.02)
        if i:
            time.sleep(ms("HERE_FAKE_MS", 300 if mode == "slow" else 0))
        event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": piece}}, sid)
    event({"type": "content_block_stop", "index": 0}, sid)
    text = "".join(todo)
    turns = keep(path, sid, arg("--model"), text)
    result(result=text, total_cost_usd=float(os.environ.get("HERE_FAKE_COST") or 0.02) * turns)


if __name__ == "__main__":
    main()

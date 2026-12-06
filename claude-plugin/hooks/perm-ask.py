#!/usr/bin/env python3
"""권한 창 폰 답 훅(이슈 #1992) — `PermissionRequest` 에 걸린다(`hooks.json`, timeout 43260초).

백그라운드 세션(그 안의 subagent 포함)이 권한 창에 서면, 관제소에 요청을 만들고(`POST /api/perm`) 관제소가 사람에게
폰 알림을 낸다. 사람이 알림이 여는 화면에서 승인·거절하면 이 훅이 그 답을 읽어(`GET /api/perm/<id>`, 3초마다) 세션에
낸다 — 터미널 접속 없이 세션이 이어 간다. 마감(서버가 준 `ttl_sec` — 평시 30분, 조용시간이면 조용시간 끝 + 30분까지,
이슈 #20002)에 닿으면 요청을 닫고
(`POST /api/perm/<id>/expire`) 아무것도 내지 않는다 — 지금처럼 터미널 창이 뜬다. 만들기 응답의 `wait` 가 거짓이면
(폰에 알림이 안 갔고 이슈 패널이 답할 카드도 아니다) 기다리지 않고 바로 끝난다 — 아무도 모르는 30분 붙잡기를 하지
않는다. `wait` 가 없는 옛 콘솔이면 `notified` 를 본다.

질문 카드(`AskUserQuestion`, 이슈 #2112 설계 5.6): 만들기 본문에 `can_answer: true` 를 싣고 1초마다 묻는다.
- 패널 답: 서버 상태가 `allow` 이고 `answers` 가 비지 않은 dict 면 `updatedInput` 에 도구 입력 + `answers` 를 실어
  allow 를 낸다 — 세션은 그 답으로 이어 간다.
- 터미널 답: 훅이 시작할 때 기록(`transcript_path`)의 크기를 재 두고, 그 뒤에 붙은 줄에서 같은 질문의 답 행
  (`card_answered`)을 보면 `POST /api/perm/<id>/terminal` 로 닫고 아무것도 내지 않는다.
- 마감: `wait` 로 기다린 카드(이슈 카드)는 마감을 친 뒤 그 답이 `allow`+answers 가 아니면 `CARD_DEADLINE_MSG` 를 실은
  deny 를 낸다 — 세션은 턴을 끝내고 다음 글(패널 답)을 기다린다. `interrupt` 는 싣지 않는다(실으면 세션이 관제소 답을
  「사용자 답이 아니다」며 거부한다). 이슈에 안 붙은 카드·그 밖 도구는 지금처럼 출력 없음.

지키는 것:
- **이 훅은 스스로 allow 를 만들지 않는다.** allow 는 서버가 돌려준 상태가 정확히 `allow` 일 때만 낸다.
- **어떤 실패든 출력 없이 0 으로 끝난다** — 포그라운드 세션(env `CLAUDE_JOB_DIR` 없음), 관제소를 못 찾음, 토큰·주소
  없음, 요청 실패(접속·4xx·5xx·10초), 예외. 그러면 하네스가 지금처럼 터미널 창을 띄운다.
- 토큰·주소는 `bin/notify` 와 같은 해석이다(`config.cli_token` — env `WATCHDOG_TOKEN` → … → `~/.watchdog/token`, 주소는
  env `WATCHDOG_OPS` → `config.OPS_SVC_BASE`). 요청은 `config.cli_request` 로 친다.
- 관제소 모듈은 `watchdog` 명령의 자리에서 찾는다(`lib/wdtree.py`, 다른 훅과 같다).

시험용 env: `PERM_ASK_POLL_SEC`(폴링 간격, 기본 3 · 카드 1), `PERM_ASK_MAX_SEC`(훅 전체 상한, 기본 43230 — timeout
43260 보다 짧고 서버 `permask.MAX_TTL_SEC`(43200)보다 길게).
"""
import datetime
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

EVENT = "PermissionRequest"
REQ_TIMEOUT = 10
MAX_SEND = 900 * 1024           # 관제소 본문 상한(1MB)보다 작게 — 넘으면 도구 입력을 잘라 보낸다
DENY_MSG = ("A person denied this on their phone: {reason}. "
            "Do not retry the same command; choose another way or report it.")
ASK_TOOL = "AskUserQuestion"    # 답을 받는 질문 카드 도구(이슈 #2112)
# 첫 줄은 터미널을 보는 사람 몫이라 한국어다 — 하네스가 이 글을 `Error:` 머리로 터미널에 그대로 찍는다(이슈 #2391).
# 첫 줄 머리 `[관제소 질문 카드 마감]` 은 「지금」·흐름이 마감으로 닫힌 카드를 알아보는 표지다(`transcript.CARD_DEADLINE_MARKS`).
CARD_DEADLINE_MSG = ("[관제소 질문 카드 마감] 30분 동안 답이 없어 카드를 관제소 이슈 대화 화면에 남겼다 — 그 카드나 대화 글로 답하면 "
                     "세션이 이어 간다.\n"
                     "The user has not answered this question card yet. Do not wait for it: end this turn now. "
                     "The terminal does not show the card, so in your final message restate the question and every option "
                     "in plain text, then say the card stays on the issue's conversation screen (대화) in the console and "
                     "that a plain chat reply works too. Their answer will arrive as the next message from the console.")


def _env_sec(name, default):
    try:
        v = float(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default


def session_name(job_dir, sid):
    """세션 이름 — `state.json` 의 `name`, 없으면 `respawnFlags` 의 `--name` 다음 값, 없으면 id8."""
    try:
        with open(os.path.join(job_dir, "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if isinstance(st, dict):
        name = st.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        flags = st.get("respawnFlags")
        if isinstance(flags, list):
            for i, v in enumerate(flags[:-1]):
                if v == "--name" and isinstance(flags[i + 1], str) and flags[i + 1].strip():
                    return flags[i + 1].strip()
    return (sid or "")[:8]


def decision(behavior, reason=""):
    d = {"behavior": behavior}
    if behavior == "deny":
        d["message"] = DENY_MSG.format(reason=reason.strip() or "(no reason given)")
    return {"hookSpecificOutput": {"hookEventName": EVENT, "decision": d}}


def _card_answers(obj):
    """서버 응답의 카드 답 — 비지 않은 dict 일 때만, 아니면 None."""
    got = obj.get("answers") if isinstance(obj, dict) else None
    return got if isinstance(got, dict) and got else None


def _answer_of(obj, tool_input=None):
    """서버 응답 → 낼 결정(dict) 또는 None. 상태가 정확히 `allow`·`deny` 일 때만 결정이다. `allow` 에 카드 답
    (`answers`)이 실려 있으면 도구 입력에 그 답을 더해 `updatedInput` 으로 낸다."""
    if not isinstance(obj, dict):
        return None
    state = obj.get("state")
    if state == "allow":
        answers = _card_answers(obj)
        if answers is not None and isinstance(tool_input, dict):
            return {"hookSpecificOutput": {"hookEventName": EVENT, "decision": {
                "behavior": "allow", "updatedInput": {**tool_input, "answers": answers}}}}
        return decision("allow")
    if state == "deny":
        reason = obj.get("reason")
        return decision("deny", reason if isinstance(reason, str) else "")
    return None


def _deadline(start, obj, cap):
    """기다림을 끝낼 monotonic 시각 — 서버의 `ttl_sec`(상대값이라 시계 차에 안 흔들린다), 없으면 `expires_at`(로컬
    시각), 그리고 훅 상한 중 이른 쪽."""
    left = None
    ttl = obj.get("ttl_sec")
    if isinstance(ttl, (int, float)) and not isinstance(ttl, bool):
        left = float(ttl)
    else:
        try:
            exp = datetime.datetime.strptime(str(obj.get("expires_at")), "%Y-%m-%dT%H:%M:%S")
            left = (exp - datetime.datetime.now()).total_seconds()
        except (TypeError, ValueError):
            pass
    if left is None:
        left = 0.0
    return min(start + cap, time.monotonic() + max(0.0, left))


def _size(path):
    try:
        return os.path.getsize(path)
    except (OSError, TypeError, ValueError):
        return None


def _scan_answer(path, offset, questions):
    """`path` 의 `offset` 바이트 뒤 온전한 줄(끝 줄바꿈까지)을 읽어 `(찾았나, 다음 offset)`. 반쯤 쓰인 끝 줄은 다음에
    다시 읽는다. 못 읽으면 `(False, offset)`."""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except (OSError, TypeError, ValueError):
        return False, offset
    cut = data.rfind(b"\n") + 1
    for line in data[:cut].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        res = row.get("toolUseResult") if isinstance(row, dict) and row.get("type") == "user" else None
        if (isinstance(res, dict) and res.get("questions") == questions
                and isinstance(res.get("answers"), dict) and res["answers"]):
            return True, offset + cut
    return False, offset + cut


def card_answered(path, offset, questions):
    """`path` 의 `offset` 바이트 뒤 줄 가운데 `type == "user"` 이고 `toolUseResult.questions == questions` 이며
    `toolUseResult.answers` 가 비지 않은 행이 있나 — 터미널에서 카드에 먼저 답했다. `offset` 은 훅이 시작할 때 기록의
    크기다(사건 순서 = 파일 순서, 시각은 비교하지 않는다). 못 읽으면 False."""
    return _scan_answer(path, offset, questions)[0]


def run(data, env=None):
    """훅 본체 → 낼 출력(dict) 또는 None. 예외는 부르는 쪽(`main`)이 접는다."""
    env = os.environ if env is None else env
    job = (env.get("CLAUDE_JOB_DIR") or "").strip()
    if not job or not isinstance(data, dict):
        return None
    start = time.monotonic()
    tool_name = data.get("tool_name") or ""
    tool_input = data.get("tool_input")
    card = tool_name == ASK_TOOL
    tpath = data.get("transcript_path") if card and isinstance(data.get("transcript_path"), str) else None
    offset = (_size(tpath) or 0) if tpath else 0      # 이 뒤에 붙는 줄만 터미널 답이다(사건 순서 = 파일 순서)
    questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    poll = _env_sec("PERM_ASK_POLL_SEC", 1.0 if card else 3.0)
    cap = _env_sec("PERM_ASK_MAX_SEC", 43230.0)
    import wdtree
    tree = wdtree.tree()
    if not tree:
        return None
    sys.path.insert(0, tree)
    import config
    token, base = config.cli_token()
    if not token or not base:
        return None
    src = (token, base)

    def call(path, body=None):
        with config.cli_request("perm-ask", path, data=body, method="POST" if body is not None else "GET",
                                headers={"Content-Type": "application/json"} if body is not None else None,
                                timeout=REQ_TIMEOUT, resolved=src) as r:
            return json.loads(r.read().decode("utf-8"))

    sid = data.get("session_id") if isinstance(data.get("session_id"), str) else ""
    fields = {"session_id": sid, "session_name": session_name(job, sid),
              "agent_type": data.get("agent_type") or "", "cwd": data.get("cwd") or "",
              "tool_name": tool_name, "tool_input": tool_input}
    if card:
        fields["can_answer"] = True
    body = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_SEND:
        fields["tool_input"] = json.dumps(fields["tool_input"], ensure_ascii=False)[:MAX_SEND // 2]
        body = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    try:
        made = call("/api/perm", body)
        rid = int(made["id"])
    except Exception:  # noqa: BLE001 — 만들지 못했으면 지금처럼 터미널 창
        return None
    # 기다리나 — `wait`(폰 알림이 갔거나 이슈 패널이 답할 카드), 없으면(옛 콘솔) `notified`
    wait = made.get("wait") if "wait" in made else made.get("notified") is not False
    if not wait:
        return None
    card_wait = card and made.get("wait") is True      # 이슈 카드 — 마감에 턴을 끝내라는 deny 를 낸다
    end = _deadline(start, made, cap)
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(poll, left))
        if tpath:
            seen, offset = _scan_answer(tpath, offset, questions)
            if seen:    # 터미널에서 먼저 답했다 — 행을 닫고 아무것도 내지 않는다
                try:
                    call(f"/api/perm/{rid}/terminal", b"")
                except Exception:  # noqa: BLE001
                    pass
                return None
        try:
            got = _answer_of(call(f"/api/perm/{rid}"), tool_input)
        except Exception:  # noqa: BLE001 — 일시 실패는 건너뛰고 다음 차례에 다시 친다
            continue
        if got is not None:
            return got
    try:
        closed = call(f"/api/perm/{rid}/expire", b"")
    except Exception:  # noqa: BLE001
        return None
    if not card_wait:
        return _answer_of(closed)
    if isinstance(closed, dict) and closed.get("state") == "allow" and _card_answers(closed) is None:
        try:    # 마감 직전 패널 답이 이겼다 — 마감 응답엔 답이 없어 한 번 더 읽는다
            closed = call(f"/api/perm/{rid}")
        except Exception:  # noqa: BLE001
            pass
    if isinstance(closed, dict) and closed.get("state") == "allow" and _card_answers(closed) is not None:
        return _answer_of(closed, tool_input)
    return {"hookSpecificOutput": {"hookEventName": EVENT,
                                   "decision": {"behavior": "deny", "message": CARD_DEADLINE_MSG}}}


def main():
    try:
        data = json.load(sys.stdin)
        out = run(data)
    except BaseException:  # noqa: BLE001 — 훅 실패가 세션을 막거나 대신 답하면 안 된다
        return 0
    if out is not None:
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

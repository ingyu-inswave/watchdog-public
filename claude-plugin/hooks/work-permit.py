#!/usr/bin/env python3
"""PreToolUse 작업 허가 — 관제소와 끊긴 작업자 PC 에서 다음 도구를 붙들고, 이어지면 하던 그대로 보낸다(이슈 #20676 판 4, 설계 9.1).

`session-stop-gate.sh` 가 배경 세션의 허가가 묵었을 때만 여기로 exec 한다. 인자는 멈춤 표식의 자리다. 허가의 꼴과 갈래는
`lib/permit.py` 에 있다.

멈춤 표식은 두 번 본다. 기다리기 앞에서 보는 까닭: 시한이 5초이던 때 뜬 세션은 이 훅이 기다리다 죽고 도구가 돈다 — 멈춤부터
듣지 않으면 그 세션의 멈춤이 샌다. 풀린 뒤에 보는 것은 기다리는 동안 놓인 멈춤이다. 판정은 `session-stop.py` 가 하고, 읽어 둔
표준 입력을 그대로 넣어 준다.

사흘에서 10분을 뺀 때까지 안 풀리면 deny 와 `continue:false` 로 턴을 끝낸다. 시한에 닿으면 훅이 죽고 도구가 그냥 돌아서다.
그 밖의 실패는 표준 출력 없이 0 이다 — 훅 실패가 세션을 막지 않는다.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))       # 링크를 풀지 않는다 — 기다리는 사이 코드 폴더가 바뀌어도 지금 것을 부른다
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
PARENT = os.getppid()           # 이 훅을 부른 Claude 프로세스(`hooks.json` 과 앞 문의 `exec`)

DENY = {"continue": False, "stopReason": "[관제소 작업 허가] 관제소와 사흘 가까이 닿지 않아 턴을 끝냈다",
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "This PC has had no contact with the console for almost three days, so this tool did not run. "
                                        "Do not run more tools: end this turn and wait for the next message."}}


def stopped(marker, raw):
    """멈춤 표식이 있으면 `session-stop.py` 에 묻고, 막았으면 그 답을 내고 참."""
    hook = os.path.join(HERE, "session-stop.py")
    if not (os.path.exists(marker) and os.path.isfile(hook)):
        return False
    out = subprocess.run([sys.executable, hook], input=raw, stdout=subprocess.PIPE).stdout
    sys.stdout.write(out.decode("utf-8"))
    return bool(out.strip())


def _trace(e):
    """허가를 못 본 채 도구를 보낸 흔적 — 종류 이름만(예외 글에는 훅 입력이 섞일 수 있다)."""
    print(f"work-permit: {type(e).__name__}", file=sys.stderr)


def _field(data, key):
    v = data.get(key) if isinstance(data, dict) else None
    return v if isinstance(v, str) else ""


def held(raw, **clock):
    """기다린다 → `permit.wait` 의 끝. 허가를 볼 수 없으면(배포 도중 `lib` 이 없다) 빈 글 — 지나간다."""
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = {}
    try:
        import permit
    except ImportError:
        return ""
    try:
        return permit.wait(sid=_field(data, "session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID", ""),
                           tool=_field(data, "tool_name"), stop=lambda: os.getppid() != PARENT, **clock)
    except Exception as e:                                  # noqa: BLE001
        _trace(e)
        return ""


def main(argv, raw, tick=time.monotonic, sleep=time.sleep):
    marker = argv[0] if argv else ""
    if stopped(marker, raw):
        return
    end = held(raw, tick=tick, sleep=sleep)
    if end == "held":
        json.dump(DENY, sys.stdout, ensure_ascii=False)
    elif end != "stopped":                                  # `stopped` 는 세션이 죽은 것이다 — 들을 쪽이 없다
        stopped(marker, raw)


if __name__ == "__main__":
    try:
        main(sys.argv[1:], sys.stdin.buffer.read())
    except Exception as e:                                  # noqa: BLE001
        _trace(e)
    sys.exit(0)

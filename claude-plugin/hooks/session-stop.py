#!/usr/bin/env python3
"""PreToolUse 멈춤 문 — 관제소 「멈춤」 표식이 있으면 도구를 막고 턴을 세운다(이슈 #2112 판 2, 설계 5.7).

`session-stop-gate.sh` 가 표식 파일 `<WATCHDOG_SESSION_CTL 또는 ~/.watchdog/session-ctl>/<sid>/stop` 이 있을 때만
여기로 exec 한다. 표식 한 줄은 「<요청 id> <턴 promptId 또는 -> <기록 offset>」이다. 셋째 칸은 멈춤을 누른 때의
기록 크기라 그 뒤 행이 곧 멈춤 뒤에 일어난 일이다(파일 차례가 사건 차례).

**어느 턴이든 막는다** — 본 세션·서브에이전트·배경 작업 알림 턴 모두. 표식은 남긴다(병렬 도구 호출·다음 턴도
막는다). 「훅 `prompt_id` 가 표식의 턴과 다르면 지우고 허락」은 버렸다 — 서브에이전트 끝 알림이 연 새 턴에서
부모가 일을 이어 가 멈춤이 샜다(실측 7). 문은 턴을 대조하지 않는다.

문이 푸는 길은 하나(풀림 2): 훅 `prompt_id` 의 user 행이 표식 offset 뒤에 있고 사람이 친 글(`origin.kind=human`,
도구 결과 아님)이면 터미널에서 사람이 다시 말한 것이다 — 표식을 지우고 허락(출력 없음)한다. 나머지 풀림(사람
행동 라우트·멈춤 취소·세션 끝)은 관제소 몫이다. Stop 훅으로는 지우지 않는다(멈춘 턴엔 Stop 훅이 안 돈다).

막을 때는 deny 와 `continue:false` 를 함께 낸다 — `continue:false` 만이면 도구가 돈다(실측). `stopReason` 머리
「[관제소 멈춤 <요청 id>]」는 기록의 `hook_stopped_continuation.message` 에 남아 관제소가 읽는다. deny 사유는
세션이 읽으므로 영어다. 예외는 출력 없이 0 — 훅 실패가 세션을 막지 않는다.
"""
import json
import os
import re
import sys

STOP_HEAD = "[관제소 멈춤 "
DENY_REASON = ("The user pressed Stop in the console. This tool did not run. Do not run more tools: "
               "end this turn and wait for the user's next message.")
MARKER_RE = re.compile(r"(\d+) (\S+) (\d+)")


def marker_path():
    root = os.environ.get("WATCHDOG_SESSION_CTL") or os.path.join(os.path.expanduser("~"), ".watchdog",
                                                                   "session-ctl")
    return os.path.join(root, os.environ.get("CLAUDE_CODE_SESSION_ID") or "none", "stop")


def parse_marker(text):
    """표식 한 줄 → {"id", "turn", "offset"}. 깨졌으면 None."""
    m = MARKER_RE.fullmatch((text or "").strip())
    if not m:
        return None
    return {"id": m.group(1), "turn": m.group(2), "offset": int(m.group(3))}


def _is_tool_result(row):
    content = (row.get("message") or {}).get("content")
    return isinstance(content, list) and any(isinstance(c, dict) and c.get("type") == "tool_result"
                                             for c in content)


def _human_turn_after(path, offset, prompt_id):
    """기록의 `offset` 뒤에 `prompt_id` 를 연 사람 글 user 행이 있나. 기록은 offset 부터만 읽는다."""
    with open(path, "rb") as f:
        f.seek(offset)
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if (isinstance(row, dict) and row.get("type") == "user" and not _is_tool_result(row)
                    and row.get("promptId") == prompt_id
                    and (row.get("origin") or {}).get("kind") == "human"):
                return True
    return False


def released(marker, data):
    """풀림 2 — 훅 `prompt_id` 의 사람 글 user 행이 표식 offset 뒤에 있으면 참(표식을 지운다).

    표식의 턴은 대조하지 않는다(설계 5.7). 표식이 깨졌으면(`marker` None) 풀지 않는다 — 어디가 「뒤」인지 모른다."""
    pid = (data.get("prompt_id") or "").strip()
    path = data.get("transcript_path") or ""
    if not (marker and pid and path):
        return False
    try:
        if not _human_turn_after(path, marker["offset"], pid):
            return False
    except OSError:
        return False                            # 기록을 못 읽었다 — 푸는 근거가 없으니 막는 쪽
    try:
        os.remove(marker_path())
    except FileNotFoundError:
        pass
    return True


def deny_output(rid):
    return {"continue": False, "stopReason": f"{STOP_HEAD}{rid}] 사용자가 관제소에서 멈춤을 눌렀다",
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": DENY_REASON}}


def main():
    try:
        with open(marker_path(), encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return                                  # 문과 여기 사이에 풀렸다
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    marker = parse_marker(text)
    if released(marker, data):
        return
    rid = marker["id"] if marker else "?"       # 깨진 표식도 사람이 멈춤을 원했다 — 막는다
    json.dump(deny_output(rid), sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    try:
        main()
    except Exception:                                       # noqa: BLE001
        pass
    sys.exit(0)

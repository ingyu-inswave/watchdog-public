#!/usr/bin/env python3
"""heredoc 안 `$$(` 막기 훅(이슈 #1992) — `PreToolUse`(matcher `Bash`).

Bash 명령의 heredoc 연산자(`<<EOF`, `<<'EOF'`, `<<"EOF"`, `<<-EOF`) 뒤 어딘가에 `$$(` 가 있으면 Claude Code 의 내장
안전 검사가 사람에게 승인을 묻는다. 백그라운드 세션에선 그 창이 사람 없이 서 있게 된다(2026-11-22 실측 — 권한 요청을
가장 자주 띄운 명령 꼴). 그래서 실행 전에 막고 Write 도구로 파일을 쓰라고 돌려준다. 포그라운드·백그라운드를 가리지 않는다.

통과(출력 없이 0): heredoc 이 없다, `$$(` 가 heredoc 앞에만 있다, `$(` 만 있다, here-string(`<<<`)뿐이다, 입력이
깨졌다, 훅 자신이 예외로 죽었다.
"""
import json
import re
import sys

REASON = ('Blocked: a heredoc containing "$$(" makes Claude Code\'s built-in safety check ask a person to approve, '
          'which stalls background sessions. Write the file with the Write tool (or Edit) instead of a heredoc, '
          'then run it.')
# `<<` 한 쌍(앞뒤에 `<` 가 더 붙지 않음 — `<<<` here-string 은 아니다), 선택 `-`, 선택 역슬래시(`<<\EOF`), 선택 따옴표, 구분어.
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*\\?(['\"]?)[A-Za-z_][\w.-]*\1")


def blocks(command):
    """막을 명령인가 — heredoc 연산자 뒤 어딘가에 `$$(` 가 있다."""
    if not isinstance(command, str):
        return False
    m = HEREDOC.search(command)
    return m is not None and "$$(" in command[m.end():]


def main():
    try:
        data = json.load(sys.stdin)
        cmd = (data.get("tool_input") or {}).get("command")
        if blocks(cmd):
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": REASON}}))
    except Exception:  # noqa: BLE001 — 훅이 깨져도 세션을 막지 않는다
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

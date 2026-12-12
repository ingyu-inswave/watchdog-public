#!/usr/bin/env bash
# 관제소 멈춤의 빠른 문(이슈 #2112 판 2, 설계 5.7). PreToolUse 에 매처 없이 걸려 모든 세션의
# 모든 도구 호출(서브에이전트 포함)마다 불리므로 이 스크립트의 비용이 곧 모든 세션의 비용이다.
# 표식이 없으면 파이썬을 띄우지 않고 여기서 끝난다. 표준 입력(훅 JSON)은 exec 로 그대로 넘어간다.
#
# session-stop.py 가 없으면(되돌리기·리네임 도중) exec 하지 않는다 — `python3 <없는 파일>` 은
# exit 2 이고 PreToolUse 의 exit 2 는 「도구를 막아라」다(code-inbox-gate.sh 와 같은 교훈).
WD_HOME="${WATCHDOG_HOME:-$HOME/.watchdog}"
f="${WATCHDOG_SESSION_CTL:-$WD_HOME/session-ctl}/${CLAUDE_CODE_SESSION_ID:-none}/stop"
[ -e "$f" ] || exit 0
h="$(dirname "$0")/session-stop.py"
[ -f "$h" ] && exec python3 "$h"
exit 0

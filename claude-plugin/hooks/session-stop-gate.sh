#!/usr/bin/env bash
# 관제소 멈춤과 작업 허가의 빠른 문(이슈 #2112 판 2 설계 5.7, 이슈 #20676). PreToolUse 에 매처 없이 걸려 모든
# 세션의 모든 도구 호출(서브에이전트 포함)마다 불리므로 이 스크립트의 비용이 곧 모든 세션의 비용이다.
# 표식이 없고 허가가 살아 있으면 파이썬을 띄우지 않고 여기서 끝난다. 표준 입력(훅 JSON)은 exec 로 그대로 넘어간다.
#
# 부를 스크립트가 없으면(되돌리기·리네임 도중) exec 하지 않는다 — `python3 <없는 파일>` 은
# exit 2 이고 PreToolUse 의 exit 2 는 「도구를 막아라」다(code-inbox-gate.sh 와 같은 교훈).
#
# 작업 허가는 `run/work-permit` 한 줄 「<부팅 번호> <부팅 뒤 초>」이고 작업자 PC 의 배경 세션만 본다. 파일이 없으면 보지
# 않는다. 여기서는 살아 있나만 가르고(540초는 `lib/permit.py` 의 FRESH_SEC), 아니면 `work-permit.py` 가 다시 읽어 정한다.
WD_HOME="${WATCHDOG_HOME:-$HOME/.watchdog}"
f="${WATCHDOG_SESSION_CTL:-$WD_HOME/session-ctl}/${CLAUDE_CODE_SESSION_ID:-none}/stop"
p="$WD_HOME/run/work-permit"
late=
if [ -n "${CLAUDE_JOB_DIR:-}" ] && [ -e "$p" ]; then
  late=1 now= was= boot= at=
  read -r now _ < /proc/uptime
  read -r was < /proc/sys/kernel/random/boot_id
  { read -r boot at _ < "$p"; } 2>/dev/null
  # 10# — 앞에 0 이 붙은 수를 8진수로 읽지 않는다
  [ -n "$was" ] && [ "$boot" = "$was" ] && [[ "$at" =~ ^[0-9]{1,12}$ ]] && age=$(( ${now%.*} - 10#$at )) \
    && [ "$age" -ge 0 ] && [ "$age" -lt 540 ] && late=
fi
[ -n "$late" ] || [ -e "$f" ] || exit 0
d="$(dirname "$0")"
[ -n "$late" ] && [ -f "$d/work-permit.py" ] && exec python3 "$d/work-permit.py" "$f"
[ -e "$f" ] && [ -f "$d/session-stop.py" ] && exec python3 "$d/session-stop.py"
exit 0

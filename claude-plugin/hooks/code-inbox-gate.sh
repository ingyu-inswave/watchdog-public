#!/usr/bin/env bash
# 관제소 코드 코멘트 우편함의 빠른 문(이슈 #746). 모든 세션의 도구 호출·프롬프트·멈춤마다
# 불리므로 이 스크립트의 비용이 곧 모든 세션의 비용이다. 우편이 없으면 파이썬을 띄우지
# 않고 여기서 끝난다. 표준 입력(훅 JSON)은 exec 로 그대로 넘어간다.
#
# code-inbox.py 가 없으면(되돌리기·리네임 도중) 절대 exec 하지 않는다 — `python3 <없는
# 파일>` 은 exit 2 로 끝나는데, exit 2 는 Stop 대기자에겐 "깨워라", UserPromptSubmit 에겐
# "막아라" 다(리뷰 I1 실측: 되돌리기 도중 모든 Stop 이 "can't open file" 로 세션을 깨우는
# 무한 루프가 생긴다). 파일이 없으면 그냥 exit 0.
WD_HOME="${WATCHDOG_HOME:-$HOME/.watchdog}"
# 관제소에 못 적은 이어달리기 기록이 있으면 떼어 놓고 다시 보낸다(이슈 #20676). 폴더는 남은 것이 있을 때만 있다.
if [ -d "$WD_HOME/run/relay-late" ]; then
  ( t="$(python3 "$(dirname "$0")/../lib/wdtree.py")" && [ -x "$t/bin/relay-guard" ] && exec setsid "$t/bin/relay-guard" late ) </dev/null >/dev/null 2>&1 &
fi
d="${WATCHDOG_CODE_INBOX:-$WD_HOME/code-inbox}/${CLAUDE_CODE_SESSION_ID:-none}/pending"
for f in "$d"/*.json; do
  [ -e "$f" ] || break
  h="$(dirname "$0")/code-inbox.py"
  [ -f "$h" ] && exec python3 "$h"
  break
done
exit 0

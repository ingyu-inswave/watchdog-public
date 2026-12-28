#!/usr/bin/env bash
# 환경변수 출력 가리기 훅의 빠른 문(이슈 #20765). 모든 Bash 명령의 앞뒤에 불리므로, 입력에 환경을 찍는 명령의
# 낱말도, 이 환경의 비밀값도 없으면 파이썬을 띄우지 않고 끝난다. 정확한 판정은 `env-mask.py` 몫이다.
# `set` 은 `typeset`, `env` 는 `environ` 도 잡는다. 입력에는 값이 들 수 있어 here-string(임시 파일) 대신 파이프로 넘긴다.
input=$(command -p cat)

# 이 환경의 비밀값이 입력에 그대로 있나. `PWD` 는 입력의 `cwd` 와 늘 같아 뺀다. 입력은 JSON 이라 따옴표나 역슬래시가 든 값은
# 다른 꼴로 온다 — 그러면 있는 것으로 친다
holds_value() {
  local LC_ALL=C n v
  for n in $(compgen -e); do
    case "$n" in
      PWD | OLDPWD | *_FILE | *_PATH | *_DIR | *_URL) continue ;;
      *[Pp][Aa][Ss][Ss]* | *[Pp][Ww]* | *[Ss][Ee][Cc][Rr][Ee][Tt]* | *[Tt][Oo][Kk][Ee][Nn]* | *[Kk][Ee][Yy]*) ;;
      *) continue ;;
    esac
    v=${!n}
    [ "${#v}" -ge 12 ] || continue
    case "$v" in *[\"\\]*) return 0 ;; esac
    case "$input" in *"$v"*) return 0 ;; esac
  done
  return 1
}

case "$input" in
  *env* | *ENV* | *export* | *declare* | *set* | *docker* | *podman*) ;;
  # 3만 자를 넘어 따로 저장된 출력은 여기 앞머리만 오니 늘 본다
  *PostToolUse*persistedOutputPath* | *persistedOutputPath*PostToolUse*) ;;
  # 스크립트 파일처럼 명령만 보고는 모르는 것
  *PostToolUse*) holds_value || exit 0 ;;
  *) exit 0 ;;
esac
h="${0%/*}/env-mask.py"
[ -f "$h" ] && printf '%s' "$input" | python3 "$h"
exit 0

"""관제소 트리 찾기 — 플러그인 훅과 도구(`handoff-relay`, `bin/watchdog` 심)가 같이 쓴다(5단계 판 B, 이슈 #1106).

플러그인은 Claude Code 가 설정 아래 캐시로 **복사**해 실으므로(측정 요약) 자기 위치에서 관제소를 셀 수
없다. 그래서 사람이 관제소를 부르는 한 이름 `watchdog` 의 자리에서 푼다: `watchdog` → `readlink -f`(심링크면
원본) → 그 `bin/` 의 부모가 관제소 트리다(판 A 계약 — 사용자 머신은 원본 트리, 팀원은 배포 사본).

찾는 순서:
1. 환경변수 `WATCHDOG_TREE` 가 **있으면**(빈 값 포함) 그것만 본다 — 빈 값은 「관제소 없음」이다(테스트와 끄기용).
2. PATH 의 `watchdog` 들을 앞에서부터 — 트리로 인정되는 첫 것. 세션 PATH 에는 이 플러그인의 `bin/watchdog`
   심이 먼저 올 수 있는데, 그 실제 자리는 플러그인이라 트리로 인정되지 않아 건너뛴다.
3. 홈 아래 `.local/bin/watchdog` — 배포(`deploy-console`)와 설치(`install`)가 까는 링크 자리다. 비로그인 셸은
   PATH 에 이 디렉터리가 없을 때가 있다(이슈 #1106 리뷰 실측 — 세션 Bash 스냅샷의 절반).

트리로 인정하는 것은 `config.py` 와 `bin/watchdog` 가 둘 다 있는 디렉터리뿐이다. 못 찾으면 빈 문자열이고,
부르는 쪽은 조용히 아무것도 하지 않는다 — 관제소가 없는 머신에서 세션을 막지 않는다.

    python3 wdtree.py        # 찾은 트리 한 줄(못 찾으면 빈 출력, 종료코드 1)
"""
import os
import sys


def _is_tree(path):
    return (os.path.isfile(os.path.join(path, "config.py"))
            and os.path.isfile(os.path.join(path, "bin", "watchdog")))


def _tree_of(exe):
    """`watchdog` 실행 파일 자리 → 그 실제 자리의 트리(인정 안 되면 빈 값)."""
    if not (os.path.isfile(exe) and os.access(exe, os.X_OK)):
        return ""
    cand = os.path.dirname(os.path.dirname(os.path.realpath(exe)))
    return cand if _is_tree(cand) else ""


def tree(env=None):
    """관제소 트리의 절대경로. 못 찾으면 빈 문자열."""
    env = os.environ if env is None else env
    if "WATCHDOG_TREE" in env:
        cand = env["WATCHDOG_TREE"].strip()
        if not cand:
            return ""
        cand = os.path.realpath(os.path.expanduser(cand))
        return cand if _is_tree(cand) else ""
    for d in env.get("PATH", os.defpath).split(os.pathsep):
        if d:
            found = _tree_of(os.path.join(d, "watchdog"))
            if found:
                return found
    home = env.get("HOME") or os.path.expanduser("~")
    return _tree_of(os.path.join(home, ".local", "bin", "watchdog"))


def wd_home(env=None):
    """관제소 상태 뿌리(이슈 #20204) — 트리를 싣지 않는 훅이 쓴다. 값은 손대지 않는다: 셸 훅과 같은 자리를 봐야
    하고, 절대경로가 아닌 값은 관제소(`wdhome.check`)가 기동을 거절하므로 그런 벌은 없다."""
    env = os.environ if env is None else env
    return env.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")


def cli(name, env=None):
    """관제소 `bin/<name>` 의 절대경로 — 트리가 없거나 실행 파일이 아니면 빈 문자열."""
    t = tree(env)
    if not t:
        return ""
    p = os.path.join(t, "bin", name)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else ""


if __name__ == "__main__":
    found = tree()
    if found:
        print(found)
    sys.exit(0 if found else 1)

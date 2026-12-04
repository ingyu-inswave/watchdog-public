#!/usr/bin/env python3
"""관제소 코드 코멘트 우편함 훅(이슈 #746) — 세션 안에서 우편을 집어 맥락에 붙인다.

플러그인 `hooks/hooks.json` 이 이 스크립트를 여러 이벤트에 건다.
- PostToolUse·UserPromptSubmit·Stop: 우편을 집어 `hookSpecificOutput.additionalContext` 로
  붙인다. PostToolUse 는 일하는 중 다음 도구 호출 뒤, Stop 은 대화를 이어 가게 하고(연속 8회
  상한은 Claude Code 몫), 프롬프트는 사람이 칠 때다. 빈 우편함이면 `code-inbox-gate.sh` 가
  파이썬을 띄우기 전에 끊는다. PostToolUse 는 서브에이전트 도구 호출에도 부모 session_id 로
  불리므로(`agent_id`·`agent_type` 동봉) 그때는 집지 않는다 — 거기서 집으면
  additionalContext 가 서브에이전트 맥락에 붙어 본 대화가 못 본다(컨트롤러 ruling P21).
- SessionStart·CwdChanged: 세션이 지금 있는 폴더를 `where/<세션ID>.json` 에 적는다. 관제소가
  워크트리에서 받을 세션을 찾는 근거다(`claude agents` 의 cwd 는 시작 폴더라 교차 저장소
  세션을 놓친다).
- `--wait`(Stop 에 asyncRewake 로 건다): 세션당 하나(잠금)만 남아 우편을 기다린다. 우편이
  오면 집어서 stderr 로 내고 exit 2 — 공식 문서대로 놀고 있는 세션을 깨운다. `-p` 세션에선
  바로 끝난다(이슈 #800) — 안 그러면 턴을 마친 -p 세션이 대기자 때문에 안 끝난다.

**세션을 절대 막지 않는다.** 어떤 예외도 종료코드 0 으로 접는다(대기자의 exit 2 만 예외).

**관제소 모듈은 `watchdog` 명령의 자리에서 찾는다**(플러그인 사본, 5단계 판 B) — `lib/wdtree.py`.
못 찾으면(관제소 없는 머신) 어느 이벤트든 출력 없이 0 으로 끝난다.
"""
import fcntl
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import wdtree  # noqa: E402 — 플러그인 lib/ 의 관제소 찾기

_TREE = wdtree.tree()
if _TREE:
    sys.path.insert(0, _TREE)
try:
    import codeinbox  # noqa: E402 — 관제소 트리의 우편함 모듈
except ImportError:
    codeinbox = None                        # 관제소 없음 — main 이 0 으로 끝낸다

WAIT_POLL_S = 2.0
# hooks.json 의 timeout(43200초)보다 짧게 스스로 끝낸다 — 하네스가 죽이기 전에.
WAIT_MAX_S = float(os.environ.get("CODE_INBOX_WAIT_MAX", "43000"))
CLAIM_EVENTS = ("PostToolUse", "UserPromptSubmit", "Stop")
WHERE_EVENTS = ("SessionStart", "CwdChanged")


def _debug(msg):
    path = os.environ.get("CODE_INBOX_DEBUG")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {os.getpid()} {msg}\n")
        except OSError:
            pass


def _claude_pid(start=0):
    """훅 프로세스의 조상 중 Claude Code 프로세스 pid(못 찾으면 0). comm 이 `claude` 로
    시작하거나 실행 파일이 `…/claude/versions/…` 인 첫 조상이다(Task 3 스파이크 (f)가 확인)."""
    pid = start or os.getppid()
    for _ in range(8):
        if pid <= 1:
            return 0
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8") as f:
                comm = f.read().strip()
        except OSError:
            comm = ""
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            exe = ""
        if comm.startswith("claude") or "/claude/versions/" in exe:
            return pid
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return 0
    return 0


def _print_mode(pid):
    """그 Claude 프로세스가 `-p`/`--print`(비대화 한 턴)로 떴는가. 명령줄을 못 읽으면 False —
    종전대로 기다리는 쪽이 안전하다(대화형 세션을 못 깨우는 것보다 낫다)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            args = f.read().split(b"\0")
    except OSError:
        return False
    return b"-p" in args or b"--print" in args


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _sid(data):
    return data.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def handle(data):
    """이벤트 한 번 → (stdout, 종료코드)."""
    ev = data.get("hook_event_name", "")
    sid = _sid(data)
    if ev in WHERE_EVENTS:
        pid = _claude_pid()
        codeinbox.where_set(sid, data.get("new_cwd") or data.get("cwd") or "", ev, pid=pid)
        _debug(f"where {ev} sid={sid} pid={pid}")
        return "", 0
    if ev in CLAIM_EVENTS:
        if data.get("agent_id"):
            # 서브에이전트의 도구 호출 — 부모 session_id 를 달고 오지만 additionalContext 는
            # 서브에이전트 맥락에 붙는다. 집지 않고 그대로 두면 본 대화 차례(agent_id 없는
            # 호출)에 다시 보인다(ruling P21).
            return "", 0
        recs = codeinbox.claim(sid)
        if recs:
            _debug(f"claim {ev} sid={sid} n={len(recs)}")
            return json.dumps({"hookSpecificOutput": {"hookEventName": ev,
                                                      "additionalContext": codeinbox.joined(recs)}},
                              ensure_ascii=False), 0
    return "", 0


def wait(sid, poll=WAIT_POLL_S, max_s=WAIT_MAX_S):
    """놀고 있는 세션을 우편이 오면 깨운다 → (stderr, 종료코드). 세션당 한 대기자만 남는다.

    `-p` 세션은 기다리지 않는다(이슈 #800) — 한 턴짜리라 깨울 대상이 아닌데, -p 도 async
    훅이 끝나길 기다려서 대기자가 있으면 턴을 마친 세션이 최대 12시간 안 끝난다."""
    owner = _claude_pid()
    if owner and _print_mode(owner):
        _debug(f"wait skip: -p 세션 sid={sid} owner={owner}")
        return "", 0
    try:
        fd = os.open(codeinbox.lock_path(sid), os.O_CREAT | os.O_RDWR, 0o600)
    except (OSError, ValueError):
        return "", 0
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return "", 0                          # 이미 다른 대기자가 있다
    # 잠금은 **어느 출구에서든** 푼다 — flock 은 열린 파일에 붙어 있어서, 안 닫으면 같은
    # 프로세스(그물)나 다음 대기자가 영영 못 잡는다(2026-09-23 대조: 그물이 멈췄다).
    try:
        _debug(f"wait start sid={sid} owner={owner}")
        end = time.monotonic() + max_s
        while time.monotonic() < end:
            if owner and not _alive(owner):
                _debug("wait end: 세션 프로세스가 사라졌다")
                return "", 0
            recs = codeinbox.claim(sid)
            if recs:
                _debug(f"wait wake sid={sid} n={len(recs)}")
                return codeinbox.joined(recs), 2
            time.sleep(poll)
        return "", 0
    finally:
        os.close(fd)


def main(argv):
    if codeinbox is None:
        return 0
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    try:
        if "--wait" in argv:
            err, rc = wait(_sid(data))
            if err:
                sys.stderr.write(err)
            return rc
        out, rc = handle(data)
        if out:
            sys.stdout.write(out)
        return rc
    except Exception as e:  # noqa: BLE001 — 훅은 세션을 절대 막지 않는다
        _debug(f"예외 {e!r}")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""플러그인 훅 code-inbox.py 그물(이슈 #746) — `bin/claude-test` 의 `plugin-hooks` 레인이 종료코드로 센다.

플러그인 원본(`claude-plugin/hooks/`)을 직접 싣는다(이슈 #2294 판 A 작업 4 — claude-home `hooks/` 의 호환 심링크를 거치던
것을 옮겼다). claude-home `settings.json` 쪽 대조(플러그인 켜기·마켓·겹친 배선 없음)는 `tests/test_session_link.py` 가 잰다."""
import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

WD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # 관제소 디렉터리
HOOKS = os.path.join(WD, "claude-plugin", "hooks")
HOOK = os.path.join(HOOKS, "code-inbox.py")
GATE = os.path.join(HOOKS, "code-inbox-gate.sh")
SID = "0f0e0d0c-1111-4222-8333-944455556666"


def _load():
    spec = importlib.util.spec_from_file_location("code_inbox_hook", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(cmd, payload, env):
    data = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(cmd, input=data, capture_output=True, text=True, env=env, timeout=20)


def main():
    # 실패·예외에도 임시 우편함을 지운다 — 남기면 tmpfs /tmp inode 에 쌓인다(이슈 #796).
    with tempfile.TemporaryDirectory(prefix="test-code-inbox-") as tmp:
        return run_cases(tmp)


def run_cases(tmp):
    inbox = os.path.join(tmp, "inbox")
    # 훅의 원본은 세션 쪽 플러그인이라 우편함 모듈(codeinbox)을 관제소 트리에서 찾는다(`watchdog` 명령 자리).
    # 머신의 링크에 기대지 않게 이 관제소로 고정한다 — 링크 없는 머신에서는 못 찾아 `hook.codeinbox` 가 None 이 된다.
    tree = WD
    env = dict(os.environ, WATCHDOG_CODE_INBOX=inbox, CLAUDE_CODE_SESSION_ID=SID, WATCHDOG_TREE=tree)
    os.environ["WATCHDOG_CODE_INBOX"] = inbox
    os.environ["WATCHDOG_TREE"] = tree
    hook = _load()
    ci = hook.codeinbox
    fails = []

    def check(name, cond):
        if not cond:
            fails.append(name)

    ev = {"hook_event_name": "PostToolUse", "session_id": SID}
    r = _run(["bash", GATE], ev, env)
    check("빈 우편함 — 출력 0·종료 0", r.returncode == 0 and r.stdout == "")

    ci.post(SID, "[관제소 /code 코멘트] 테스트", "s", {})
    r = _run(["bash", GATE], ev, env)
    out = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
    check("문을 지나 붙는다", r.returncode == 0 and out.get("hookEventName") == "PostToolUse"
          and "테스트" in out.get("additionalContext", ""))
    check("한 번만", _run(["bash", GATE], ev, env).stdout == "")

    # P21(controller ruling) — PostToolUse 는 서브에이전트 도구 호출에도 부모 session_id 로
    # 불린다(agent_id·agent_type 동봉). 그 additionalContext 는 서브에이전트 맥락에 붙으므로
    # 거기서 집으면 본 대화가 영영 못 본다 — 대기 유지, 본 대화 차례(agent_id 없는 호출)에
    # 집힌다.
    mid = ci.post(SID, "서브에이전트엔 못 준다", "s", {})
    r = _run(["bash", GATE], {"hook_event_name": "PostToolUse", "session_id": SID,
                              "agent_id": "sub-1", "agent_type": "general-purpose"}, env)
    check("서브에이전트 PostToolUse — 출력 없음", r.returncode == 0 and r.stdout == "")
    st, _ = ci.status(SID, mid)
    check("서브에이전트 — 우편은 대기 유지", ci.pending_any(SID) and st == "pending")
    r = _run(["bash", GATE], ev, env)
    out = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
    check("본 대화 PostToolUse — 집는다", r.returncode == 0
          and "서브에이전트엔 못 준다" in out.get("additionalContext", ""))
    st, _ = ci.status(SID, mid)
    check("집힌 뒤 상태", st == "delivered" and not ci.pending_any(SID))

    for name in ("Stop", "UserPromptSubmit"):
        ci.post(SID, f"{name} 우편", "s", {})
        r = _run(["bash", GATE], {"hook_event_name": name, "session_id": SID}, env)
        o = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
        check(f"{name} 모양", o.get("hookEventName") == name
              and f"{name} 우편" in o.get("additionalContext", ""))

    _run([sys.executable, HOOK], {"hook_event_name": "CwdChanged", "session_id": SID,
                                  "cwd": "/a", "new_cwd": "/b"}, env)
    check("CwdChanged 는 new_cwd 를 적는다", ci.where_all().get(SID, {}).get("cwd") == "/b")

    for bad in ("not json", json.dumps({"hook_event_name": "PostToolUse", "session_id": "../x"})):
        check("세션을 막지 않는다", _run([sys.executable, HOOK], bad, env).returncode == 0)

    threading.Timer(0.5, lambda: ci.post(SID, "깨우는 우편", "s", {})).start()
    err, rc = hook.wait(SID, poll=0.1, max_s=5)
    check("대기자 — 우편이 오면 exit 2", rc == 2 and "깨우는 우편" in err)

    fd = os.open(ci.lock_path(SID), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    t0 = time.monotonic()
    err, rc = hook.wait(SID, poll=0.1, max_s=5)
    check("대기자는 세션당 하나", rc == 0 and time.monotonic() - t0 < 1)
    os.close(fd)

    err, rc = hook.wait(SID, poll=0.05, max_s=0.2)
    check("시간 상한이면 0", rc == 0 and err == "")

    # 이슈 #800 — `claude -p` 는 한 턴짜리라 깨울 대상이 아니다. 그런데 -p 도 async 훅이
    # 끝나길 기다려서, 대기자가 있으면 턴을 마친 세션이 최대 12시간 안 끝난다(실측: 기본
    # 90초 제한 rc=124 · WAIT_MAX=3 이면 21초 rc=0). 소유 프로세스 명령줄로 가른다.
    def _fake_session(extra):
        """가짜 세션 프로세스 — exec 이 끝나 `/proc/<pid>/cmdline` 에 인자가 보일 때까지 기다린다.
        Popen 은 자식이 exec 에 *들어간* 시점에 돌아오고 커널은 그 뒤에야 명령줄을 채우므로,
        곧장 읽으면 빈 명령줄이 나온다(실측 300회 중 235회). 그러면 `_print_mode` 가 False 로
        떨어져 -p 그물이 간헐 빨강이 된다(머지 큐 567 게이트 red, 2026-09-30)."""
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", *extra])
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                with open(f"/proc/{p.pid}/cmdline", "rb") as f:
                    if extra[0].encode() in f.read().split(b"\0"):
                        return p
            except OSError:
                pass
            time.sleep(0.005)
        return p

    orig_pid = hook._claude_pid
    for label, extra, expect_wait in (("-p", ["-p"], False), ("--print", ["--print"], False),
                                      ("대화형", ["--name", "x"], True)):
        p = _fake_session(extra)
        try:
            hook._claude_pid = lambda start=0, pid=p.pid: pid
            mid = ci.post(SID, f"{label} 우편", "s", {}) if not expect_wait else None
            t0 = time.monotonic()
            err, rc = hook.wait(SID, poll=0.05, max_s=0.6)
            took = time.monotonic() - t0
            if expect_wait:
                check(f"{label} 세션 — 종전대로 기다린다", rc == 0 and took >= 0.5)
            else:
                check(f"{label} 세션 — 기다리지 않고 바로 0", rc == 0 and err == "" and took < 0.3)
                st, _ = ci.status(SID, mid)
                check(f"{label} 세션 — 우편은 집지 않고 둔다", st == "pending")
                ci.claim(SID)
        finally:
            hook._claude_pid = orig_pid
            p.kill()
            p.wait()

    # 배선은 세션 쪽 플러그인 `watchdog` 의 hooks.json 한 자리다(이슈 #1107). settings.json 에도 남으면 이벤트마다
    # 두 번 돈다 — 그 대조와 플러그인 켜기는 claude-home 자리라 `tests/test_session_link.py` 가 잰다.
    with open(os.path.join(HOOKS, "hooks.json"), encoding="utf-8") as f:
        hooks = json.load(f)["hooks"]

    def cmds(name):
        return [h for g in hooks.get(name, []) for h in g.get("hooks", [])]

    for name in ("PostToolUse", "UserPromptSubmit", "Stop"):
        check(f"배선 {name}", any("code-inbox-gate.sh" in h.get("command", "") for h in cmds(name)))
    for name in ("SessionStart", "CwdChanged"):
        check(f"배선 {name}", any(h.get("command", "").rstrip('"').endswith("hooks/code-inbox.py")
                                  for h in cmds(name)))
    check("배선 대기자(asyncRewake)", any(h.get("command", "").replace('"', "").endswith("code-inbox.py --wait")
                                        and h.get("asyncRewake") is True for h in cmds("Stop")))

    # I1(리뷰 fix round 1) — code-inbox.py 가 없으면 `python3 <없는 파일>` 은 exit 2 로 끝나고,
    # 그건 Stop 대기자에겐 "깨워라", UserPromptSubmit 에겐 "막아라" 다. 빠른 문은 자기 옆에
    # code-inbox.py 가 없으면 exec 전에 exit 0 으로 끊어야 한다 — 그 증거로, code-inbox.py 가
    # 없는 디렉터리에 둔 빠른 문 사본을 우편이 대기 중인 채로 불러 exit 0·무출력을 확인한다.
    orphan_dir = os.path.join(tmp, "orphan-gate")
    os.makedirs(orphan_dir, exist_ok=True)
    orphan_gate = os.path.join(orphan_dir, "code-inbox-gate.sh")
    shutil.copy(GATE, orphan_gate)
    os.chmod(orphan_gate, 0o755)
    ci.post(SID, "고아 우편", "s", {})
    r = _run(["bash", orphan_gate], ev, env)
    check("code-inbox.py 없는 빠른 문 — exit 0·무출력", r.returncode == 0 and r.stdout == "")
    check("고아 우편은 안 집힌 채 대기", ci.pending_any(SID))

    if fails:
        print("FAIL:", " · ".join(fails))
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

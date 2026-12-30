#!/usr/bin/env python3
"""처리를 안 남긴 사람 말이 있는 턴 되돌리기(이슈 #20836) — `Stop` 에 걸린다(`hooks.json`).

사람이 보낸 말마다 세션은 어떻게 받았는지(처리)를 `issue-said` 로 남긴다. 이 훅은 멈추는 순간 이 세션이 받은 말 가운데 처리가 없는 것을
관제소에 묻고(`GET /api/session/<id8>/said`), 있으면 번호와 앞 40자를 보이며 `{"decision": "block"}` 으로 되돌린다. 어느 말이 이 세션의
몫인지, 일반 대화인지, 설정 `said.gate` 가 꺼졌는지는 관제소가 정한다(`said.unsaid`) — 그때는 빈 목록이 온다.

같은 말로는 한 번만 되돌린다. 보인 말의 번호를 `<WATCHDOG_SESSION_CTL 또는 ~/.watchdog/session-ctl>/<세션 id>/said` 에 한 줄씩 적고, 거기
있는 번호는 다시 안 보인다. `stop_hook_active` 는 보지 않는다 — 다른 `Stop` 훅이 이은 턴에서도 참이라 그새 온 말이 샌다. 번호가 유한하니
되돌리기도 유한하다. 표식을 못 읽거나 못 쓰면 되돌리지 않는다. 배경 작업을 기다리며 끝낸 턴도 되돌린다 — 처리는 받을 때 정해진다.

사람이 앉은 터미널 세션(`CLAUDE_JOB_DIR` 없음), subagent, 백그라운드 세션이 부른 `claude -p`(세션 id 앞 8자가 잡 이름과 다르다)는 묻지도
않는다. 되돌리는 글은 세션이 읽으므로 영어다. 이 주소가 없는 옛 관제소(404), 안 닿는 관제소, 깨진 답, 어떤 예외든 출력 없이 0 이다 — 여기서
잘못 막으면 모든 세션이 멈추지 못한다. 트리에 `bin/issue-said` 가 없거나 실행할 수 없어도 출력이 없다.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))

REQ_TIMEOUT = 3
SID_RE = re.compile(r"[0-9a-fA-F-]{8,64}")
MID_RE = re.compile(r"[0-9A-Za-z-]{1,40}")


def mark_path(sid, env):
    import wdtree
    root = env.get("WATCHDOG_SESSION_CTL") or os.path.join(wdtree.wd_home(env), "session-ctl")
    return os.path.join(root, sid, "said")


def shown(path):
    """이미 보인 말의 번호들. 파일이 없으면 빈 것이고, 있는데 못 읽으면 던진다(되돌리지 않는다)."""
    try:
        with open(path, encoding="utf-8") as f:
            return set(f.read().split())
    except FileNotFoundError:
        return set()


def reason(bin_, words):
    """세션에게 돌려줄 글. `words` 는 `{"mid", "head", "issue"}` 들이다."""
    cmd = f"{bin_}/issue-said"
    rows = "\n".join(f"- issue #{w['issue']}, message {w['mid']}: {w['head']}" for w in words)
    return (f"The user sent you {'a message' if len(words) == 1 else f'{len(words)} messages'} with no record of how you handled it. "
            "Only the first 40 characters are shown below.\n"
            "Exception first: if this excerpt is all you have of a message, do not record it from the excerpt. A queued message arrives "
            "next turn: finish this turn and record it then. A message relayed from another conversation is in that issue's log: "
            f"{bin_}/fetch /issues/<issue> --out <file> — find that message in that file and read it whole.\n\n"
            f"{rows}\n\n"
            "Record each message you have read, then finish. Pick the one that is true. "
            "The user is notified at once about the last two forms and can reverse them, so do not stop to ask.\n"
            f'- Did it, or started it, as asked: {cmd} <issue> <message> 그대로 "<how, one line in Korean>" '
            "(asked back with a decision card instead: also 그대로, \"<issue>.<seq> 로 물었다\")\n"
            f"- A question or a remark with nothing to do, and you answered it: {cmd} <issue> <message> 요청아님\n"
            f'- Another issue does it: {cmd} <issue> <message> 넘김 "<what>" --to <issue> --why "<reason>"\n'
            "- Did only part (일부), put it off (미룸), or are not doing it (안함): "
            f'{cmd} <issue> <message> <일부|미룸|안함> "<what>" --now "<what happens instead>" --why "<reason>"\n'
            "In the last two forms, <what> and what happens instead (넘김 adds it itself) form a one-line notification title: "
            "at most 22 Korean characters together.")


def run(data, env=None):
    """훅 본체 → 낼 출력(dict) 또는 None."""
    env = os.environ if env is None else env
    job = (env.get("CLAUDE_JOB_DIR") or "").strip()
    if not job or not isinstance(data, dict) or data.get("agent_id"):
        return None
    sid = data.get("session_id")
    bg = os.path.basename(job.rstrip("/"))
    if not (isinstance(sid, str) and SID_RE.fullmatch(sid)) or sid[:8] != bg:
        return None
    mark = mark_path(sid, env)
    seen = shown(mark)
    import wdtree
    tree = wdtree.tree()
    if not tree:
        return None
    record = os.path.join(tree, "bin", "issue-said")
    if not (os.path.isfile(record) and os.access(record, os.X_OK)):      # 플러그인이 트리보다 새롭다 — 칠 수 없는 명령을 시키지 않는다
        return None
    sys.path.insert(0, tree)
    import config
    src = config.cli_token()
    if not all(src):
        return None
    with config.cli_request("said-gate", f"/api/session/{bg}/said", timeout=REQ_TIMEOUT, resolved=src) as r:
        got = json.loads(r.read().decode("utf-8"))
    words = [{"mid": w["mid"], "head": " ".join(str(w.get("head") or "").split()), "issue": int(w.get("issue") or got["issue"])}
             for w in got["bare"] if MID_RE.fullmatch(w["mid"]) and w["mid"] not in seen]
    if not words:
        return None
    os.makedirs(os.path.dirname(mark), exist_ok=True)
    with open(mark, "a", encoding="utf-8") as f:
        f.write("".join(w["mid"] + "\n" for w in words))
    return {"decision": "block", "reason": reason(os.path.join(tree, "bin"), words)}


def main():
    try:
        out = run(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 — 훅 실패가 세션을 막지 않는다
        out = None
    if out:
        print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()

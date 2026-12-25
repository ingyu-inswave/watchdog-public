#!/usr/bin/env python3
"""대화 글로만 물은 턴 되돌리기(이슈 #20153) — `Stop` 에 걸린다(`hooks.json`).

관제소 이슈에 붙은 백그라운드 세션이 사람에게 묻고 멈추는데 그 물음이 대화 글에만 있으면, 세션을 열어 봐야 보여 사람이 놓친다. 이 훅은
멈추는 순간 마지막 글을 보고, 물음 꼴인데 이번 턴에 올린 결정이 없으면 `{"decision": "block"}` 으로 한 번 되돌려 결정 카드로 올리게
한다. 콘솔이 글 조각을 주워 카드를 세우지 않고 세션에게 시키는 까닭: 배경과 보기를 아는 것은 물은 세션이고, 카드에 답하면 그 세션으로
가는 길이 이미 있다(`batch.resume_on_decision`).

보는 차례(싼 것부터 — 이슈 없는 세션까지 전부 이 훅을 지난다):
1. 사람이 앉은 터미널 세션(`CLAUDE_JOB_DIR` 없음), subagent, 끄기 스위치(`WATCHDOG_ASK_CARD=off`)면 끝. 백그라운드 세션이 부른
   `claude -p` 도 끝 — `CLAUDE_JOB_DIR` 을 물려받지만 세션 id 앞 8자가 잡 이름과 다르다. 그 글은 사람이 아니라 부른 세션이 읽는다.
2. 마지막 글(`last_assistant_message`)이 물음 꼴인가(`lib/asktext.py`, 네트워크 없음).
3. 같은 사람 글(`prompt_id`)에서 이미 되돌렸으면 끝 — 한 턴에 한 번만. `stop_hook_active` 로 가르지 않는 까닭은 다른 `Stop` 훅이 이은
   턴에서도 참이라 거기서 나온 물음이 새기 때문이다. `prompt_id` 가 없는 옛 CLI 만 그 값을 본다.
4. 붙은 이슈가 있나(`GET /api/session/<id8>/issues`), 이번 턴에 올린 열린 결정이 있나(`GET /api/decisions?pending=1` 의 `created`).
   앞 턴에 올려 둔 결정이 열려 있으면 보기를 새로 늘어놓은 글만 되돌린다 — 나머지는 그 결정을 다시 말한 것이 대부분이다.
   커밋 메시지로 우연히 붙은 이슈(`origin` 이 `commit`)는 다른 묶음이 있으면 세지 않는다 — 무관한 이슈에 카드를 올리게 된다.
   30분 마감으로 닫힌 질문 카드가 이 턴의 마지막 도구면 끝 — 그 카드가 결정 화면에 남아 있고, 물음을 글로 다시 적은 것은
   마감 글이 시킨 일이다(`perm-ask.py` `CARD_DEADLINE_MSG`).

일반 대화(「대화」, 이슈 #20544)에 붙은 세션은 되돌리지 않는다 — 사람이 앞에 앉은 창이라 물음은 대화에서 바로 한다. 응답에 `kind` 가
없는 옛 콘솔이면 지금대로 이슈로 본다. 되돌리기 어려운 실행의 승인은 발사문 꼬리가 결정 카드로 시킨다.

표식은 `<WATCHDOG_SESSION_CTL 또는 ~/.watchdog/session-ctl>/<세션 id>/ask-card` 한 줄이다(세션 정리가 그 디렉터리째 쓴다). 표식을 못 쓰면
되돌리지 않는다 — 끝없이 되돌리는 것보다 놓치는 편이 낫다. 되돌리는 글은 세션이 읽으므로 영어다. 관제소가 없거나 안 닿거나 어떤
예외든 출력 없이 0 — 훅 실패가 세션을 막지 않는다.
"""
import datetime
import json
import mmap
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))

REQ_TIMEOUT = 3
SID_RE = re.compile(r"[0-9a-fA-F-]{8,64}")
CARD_LATE = "[관제소 질문 카드 마감]".encode("utf-8")     # `perm-ask.py` `CARD_DEADLINE_MSG` 의 머리


def mark_path(sid, env):
    import wdtree
    root = env.get("WATCHDOG_SESSION_CTL") or os.path.join(wdtree.wd_home(env), "session-ctl")
    return os.path.join(root, sid, "ask-card")


def seen(path, prompt_id):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() == prompt_id
    except (OSError, ValueError):
        return False


def turn_of(path, prompt_id):
    """이 턴 → (연 사람 글의 시각, 마감으로 닫힌 질문 카드가 남아 있나). 시각은 로컬이고 관제소 `created` 와 같은 꼴이며 못 찾으면
    빈 글이다. 기록이 수백 MB 일 수 있어 통째로 풀지 않고 `prompt_id` 가 처음 나오는 줄만 읽는다."""
    if not (path and prompt_id):
        return "", False
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            at = m.find(b'"promptId":"' + prompt_id.encode("utf-8") + b'"')
            if at < 0:
                return "", False
            late = m.rfind(CARD_LATE)
            late = late > at and m.find(b'"type":"tool_use"', late) < 0
            end = m.find(b"\n", at)
            row = json.loads(m[m.rfind(b"\n", 0, at) + 1:end if end >= 0 else len(m)])
        ts = datetime.datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        return ts.astimezone().strftime("%Y-%m-%dT%H:%M:%S"), late
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "", False


def run(data, env=None):
    """훅 본체 → 낼 출력(dict) 또는 None."""
    env = os.environ if env is None else env
    job = (env.get("CLAUDE_JOB_DIR") or "").strip()
    if not job or not isinstance(data, dict) or data.get("agent_id"):
        return None
    if (env.get("WATCHDOG_ASK_CARD") or "").strip().lower() == "off":
        return None
    import asktext
    kind = asktext.detect(data.get("last_assistant_message") if isinstance(data.get("last_assistant_message"), str) else "")
    if not kind:
        return None
    sid = data.get("session_id")
    bg = os.path.basename(job.rstrip("/"))
    if not (isinstance(sid, str) and SID_RE.fullmatch(sid)) or sid[:8] != bg:
        return None
    prompt_id = data.get("prompt_id") if isinstance(data.get("prompt_id"), str) else ""
    mark = mark_path(sid, env)
    if seen(mark, prompt_id) if prompt_id else data.get("stop_hook_active"):
        return None
    import wdtree
    tree = wdtree.tree()
    if not tree:
        return None
    sys.path.insert(0, tree)
    import config
    src = config.cli_token()
    if not all(src):
        return None

    def get(path):
        with config.cli_request("ask-card", path, timeout=REQ_TIMEOUT, resolved=src) as r:
            return json.loads(r.read().decode("utf-8"))

    start, late = turn_of(data.get("transcript_path"), prompt_id)
    if late:
        return None
    found = asktext.target(get(f"/api/session/{bg}/issues").get("issues") or [])
    if found is None:
        return None
    ids, main_ = found
    if asktext.covered(kind, get("/api/decisions?pending=1"), ids, start):
        return None
    if prompt_id:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w", encoding="utf-8") as f:
            f.write(prompt_id + "\n")
    return {"decision": "block", "reason": asktext.reason(os.path.join(tree, "bin"), main_["id"], main_.get("state") == "done")}


def main():
    try:
        out = run(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 — 훅 실패가 세션을 막지 않는다
        out = None
    if out:
        print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()

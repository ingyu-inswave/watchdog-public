"""읽기 전용 git MCP 서버 — 답 초안 세션(이슈 #20494 판 3)이 git 이력을 읽는 유일한 길.

`python3 askgit_mcp.py <저장소>` 로 띄우면 stdin 에서 JSON-RPC 한 줄씩 읽어 stdout 으로 답한다.
도구는 `git_log`·`git_show` 둘뿐이고, git 인자는 모두 이 코드가 짠다. 모델이 정하는 값은
`ref`·`path` 둘이며 ref 는 정규식으로, path 는 `-` 시작 거절 + `--` 뒤 배치로 막는다
(`--output=` 같은 옵션이나 저장소 밖 경로가 못 들어온다). 표준 라이브러리만 쓴다.
"""
import json
import os
import re
import subprocess
import sys

REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./~^-]{0,120}$")
CAP = 40000      # 출력 글자 상한
TIMEOUT_S = 20   # git 한 번의 제한
SCHEMA = {"type": "object", "properties": {"ref": {"type": "string"}, "path": {"type": "string"}}}
TOOLS = ("git_log", "git_show")


def _env():
    """사용자·시스템 git 설정과 바깥 GIT_* 가 새어 들지 않게 한다."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE") and not k.startswith("GIT_CONFIG")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def run_git(repo, *args):
    p = subprocess.run(["git", "--no-pager", "-C", repo, *args], capture_output=True, text=True,
                       errors="replace", timeout=TIMEOUT_S, env=_env())
    out = p.stdout or p.stderr
    if len(out) > CAP:
        out = out[:CAP] + "\n… 잘림"
    return out


def call_tool(repo, name, args):
    ref = args.get("ref") or "HEAD"
    path = args.get("path") or ""
    if not isinstance(ref, str) or not isinstance(path, str):
        raise ValueError("ref·path 는 글이어야 한다")
    if not REF_RE.match(ref):
        raise ValueError("ref 꼴이 아니다")
    if path.startswith("-"):
        raise ValueError("path 는 - 로 시작할 수 없다")
    tail = ["--", path] if path else ["--"]
    if name == "git_log":
        return run_git(repo, "log", "--no-ext-diff", "--no-textconv", "-n", "30",
                       "--format=%h %ad %an %s", "--date=short", ref, *tail)
    if name == "git_show":
        return run_git(repo, "show", "--no-ext-diff", "--no-textconv", "--stat", "-p", ref, *tail)
    raise ValueError("없는 도구")


def handle(repo, m):
    """요청 하나의 result 를 돌려준다."""
    me = m.get("method")
    if me == "initialize":
        return {"protocolVersion": (m.get("params") or {}).get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "askgit", "version": "1"}}
    if me == "tools/list":
        return {"tools": [{"name": n, "description": n + " (read only)", "inputSchema": SCHEMA}
                          for n in TOOLS]}
    if me == "tools/call":
        p = m.get("params") or {}
        try:
            return {"content": [{"type": "text", "text": call_tool(repo, p.get("name"), p.get("arguments") or {})}]}
        except Exception as e:  # 거절·시간 초과 모두 도구 오류로 돌려준다
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    return {}


def main(repo):
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if not isinstance(m, dict) or m.get("id") is None:
            continue  # 알림(id 없음)엔 답하지 않는다
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": handle(repo, m)}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])

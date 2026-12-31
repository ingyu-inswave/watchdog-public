"""전체 시험 막이(이슈 #20708) — 같은 이슈가 24시간 안에 다시 부르거나 머지 게이트가 어차피 돌 관제소 전체 시험(이슈 #20816)에 까닭을 묻는
`PreToolUse(Bash)` 판정.

부르는 곳은 `hooks/worktree-archive-guard.py` 의 `main` 이다. 세는 것과 판정(`pass`·`ask`·`tell`)은 관제소의
`POST /api/pcs/full-ask` 가 하고, 여기는 명령 글이 전체 시험인지 가르고 답을 훅 출력으로 바꾸기만 한다. 모든 세션의
모든 Bash 호출 앞에서 도는 자리라, 전체 시험이 아니면 관제소를 찾지도 싣지도 않는다.

어떤 실패(관제소 없음·못 닿음·답이 깨짐·예외)에도 통과다.

명령 글을 셸처럼 다 풀지는 않는다. 따옴표 안의 공백과 구분자는 뜻을 지워 한 낱말로 본다. 예외는 `bash -c`·`sh -c` 바로
뒤의 따옴표 글 하나로, 명령 글로 보고 같은 규칙을 한 겹만 적용한다. 그 안에 다시 감싼 것, `ssh <PC> '…'`, 큰따옴표 안
`$(…)`, heredoc 으로 셸에 먹인 것, 앞머리 목록에 없는 감싸개(`xargs` 따위)에 든 실행은
못 본다 — 놓치는 쪽이 `grep 'a|claude-test'` 를 막는 것보다 싸다.

`{ time bin/pc-run claude-test; }` 묶음과 셸 없이 바로 부르는 `systemd-run [옵션] bin/pc-run claude-test` 는 본다. 배포 사흘 뒤
(2026-12-28~30)에 세션의 긴 전체 시험 28번 가운데 3번이 이 두 꼴로 묻지 않고 지나갔고, 하나는 24시간 안의 둘째 실행이었다.
`systemd-run` 의 옵션은 `--이름`·`--이름=값`·`-p 값` 꼴만 읽는다 — `--unit 이름` 처럼 값을 띄어 쓴 긴 옵션 뒤의 실행은 놓친다.

지금 못 보는 꼴: `case … in y) bin/claude-test;;`, `time -p`, `ionice`, `ssh '…'`, `xargs`, 두 겹 감싸기.
`bash -c '…'` 안에서 `'\\''` 로 따옴표를 친 까닭은 읽지 못하므로, 까닭은 바깥 명령 앞머리에 붙여야 한다.

시험 도구에 넘기는 인자를 변수나 명령 치환으로 지은 호출(`-- "${A[@]}"`, `-- $(for t in …; do echo "--rerun pytest=$t"; done)`)은
전체 시험으로 보지 않는다. 펴 보지 못하는 글 안에 `--rerun` 이 들었는지 알 수 없어서다 — 배포 첫 밤(2026-12-24)에 실제 세션에서
막힌 넷 가운데 둘이 진 시험만 다시 돌리려던 이 꼴이었다. `pc-run` 은 `--` 뒤(시험 도구 몫)만 보므로 `--ref $(git rev-parse HEAD)`
나 `> $L` 은 여기에 걸리지 않는다.

워크트리 지우기가 같이 든 명령에는 부르는 쪽이 이 판정을 건너뛴다(그 훅의 머리말)."""
import json
import os
import re
import sys

import wdtree

REQ_TIMEOUT = 8      # 서버가 워크트리를 풀며 git 을 몇 번 부른다. 훅 시한(15초)보다 짧아야 한다.

# 여는 줄의 `<<` 한 쌍(`<<<` here-string 은 아니다)과 구분어.
_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*\\?['\"]?([A-Za-z_][\w.-]*)")
_SPECIAL = frozenset(" \t\n;&|()<>#")        # 따옴표 안에서 뜻을 지울 글자
_REDIRECT = re.compile(r"\d*>&\d*-?|&>>?")   # `2>&1` 의 `&` 는 명령 구분이 아니다
# 여는 따옴표 앞이 `bash -c`·`sh -lc` 꼴인가.
_SHELL_C = re.compile(
    r"(?:^|[\s;&|(/])(?:ba)?sh(?:[ \t]+(?:-[a-z]*o[ \t]+\w+|--?[\w-]+))*[ \t]+-[a-z]*c[ \t]+(?:--[ \t]+)?\Z")
_RUN = re.compile(
    r"(?:^|[;&|(]|(?<![\w$}])\{(?=[ \t\n]))[ \t]*(?:(?:then|do|else|if|elif|while|until|!)[ \t]+)*"   # 명령 자리(`{ …; }` 묶음의 머리도)
    r"(?:\w+=\S*[ \t]+)*"                                          # 이름=값
    r"(?:(?:timeout(?:[ \t]+-\S+(?:[ \t]+\d+[smhd]?(?=[ \t]+\d))?)*[ \t]+\d+[smhd]?"
    r"|setsid(?:[ \t]+-\S+)*|exec|nohup|time"
    r"|(?:\S*/)?systemd-run(?:[ \t]+(?:-[pEuMHGtdPSqr][ \t]+\S+|--[\w-]+(?:=\S+)?|-\w+))*(?:[ \t]+--)?"   # 셸 없이 바로 부른 것
    r"|(?:\S*/)?env(?:[ \t]+(?:-u[ \t]+\w+|-\S+))*"
    r"|(?:\S*/)?nice(?:[ \t]+(?:-n[ \t]*-?\d+|-\S+))*"
    r"|(?:\S*/)?python3?(?:\.\d+)?(?:[ \t]+-[uBIEsO]+)*)[ \t]+(?:\w+=\S*[ \t]+)*)*"
    r"(?:\S*/)?(claude-test|pc-run)(?![\w.-])([^;&|\n]*)", re.M)
_RUNS_TEST = re.compile(r"(?:^|\s)(?:\S*/)?claude-test(?![\w.-])")
_PARTIAL = re.compile(r"(?:^|\s)(?:--help|-h|--only|--rerun)(?![\w-])")
_TO_FILE = re.compile(r"\d*(?:>>?|<)[ \t]*\S+")     # 방향 바꾸기의 대상은 시험 도구의 인자가 아니다
_PASS_ON = re.compile(r"(?:^|\s)--(?=\s|$)")        # `pc-run … -- <시험 도구 인자>`
_UNREAD = re.compile(r"[$`]")                       # 변수·명령 치환 — 무엇으로 펴질지 여기서는 모른다
_WHY = re.compile(r"""(?<![\w$])WATCHDOG_FULL_WHY=(?:'([^']*)'|"((?:\\.|[^"\\])*)"|([^\s;&|)]*))""")


def _drop_heredocs(cmd):
    """heredoc 본문을 지운다. 여는 줄은 명령이라 남긴다."""
    out, end = [], None
    for line in cmd.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        m = _HEREDOC.search(line)
        if m:
            end = m.group(1)
        out.append(line)
    return "\n".join(out)


def _quoted(text, i):
    """`text[i]` 따옴표가 감싼 글 → (셸이 넘겨받는 글, 닫는 따옴표 다음 자리)."""
    quote, out, i = text[i], [], i + 1
    while i < len(text) and text[i] != quote:
        if quote == '"' and text[i] == "\\" and i + 1 < len(text) and text[i + 1] in '"\\$`\n':
            i += 1
            if text[i] == "\n":
                i += 1
                continue
        out.append(text[i])
        i += 1
    return "".join(out), i + 1


def _flatten(text, unwrap=True):
    """주석을 지우고, 따옴표를 벗기며 그 안의 공백·구분자를 `_` 로 바꾼다 — 남는 구분자는 셸이 보는 것뿐이다.

    `unwrap` 이면 `bash -c` 뒤 따옴표 글은 따로 편 명령 줄로 넣는다. 닫은 뒤의 `_` 는 남은 인자가 명령 자리로 읽히지 않게
    한다."""
    out, quote, i = [], "", 0
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            n = text[i + 1]
            out.append(" " if n == "\n" else "_" if n in _SPECIAL or n in "'\"\\" else n)
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
            else:
                out.append("_" if c in _SPECIAL else c)
        elif c in "'\"":
            if unwrap and _SHELL_C.search("".join(out[-80:])):
                script, i = _quoted(text, i)
                out.extend("\n" + _flatten(script, unwrap=False) + "\n_")
                continue
            quote = c
        elif c == "#" and (not out or out[-1] in " \t\n;&|("):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _unread(tool, args):
    """시험 도구에 넘기는 인자에 펴 보지 못하는 글이 있나 — 있으면 부분 실행(`--rerun` 따위)일 수 있어 막지 않는다."""
    if tool == "pc-run":
        parts = _PASS_ON.split(args, 1)
        if len(parts) < 2:
            return False
        args = parts[1]
    return bool(_UNREAD.search(_TO_FILE.sub(" ", args)))


def full_run(cmd):
    """명령이 관제소 전체 시험을 부르나."""
    if "claude-test" not in cmd:
        return False
    for m in _RUN.finditer(_REDIRECT.sub(" ", _flatten(_drop_heredocs(cmd)))):
        tool, args = m.group(1), m.group(2)
        if tool == "pc-run" and not _RUNS_TEST.search(args):
            continue
        if not _PARTIAL.search(args) and not _unread(tool, args):
            return True
    return False


def why_of(cmd):
    """명령 글의 `WATCHDOG_FULL_WHY=<값>` 에서 값(따옴표를 벗긴다), 없으면 빈 글."""
    m = _WHY.search(_drop_heredocs(cmd))
    return next((g for g in m.groups() if g is not None), "") if m else ""


def _text(answer, env):
    """`ask`·`tell` 답 → 세션에게 줄 글. 답이 깨졌으면 예외다(부르는 쪽이 통과시킨다)."""
    issue = answer["issue"]
    if not isinstance(issue, int):
        raise ValueError("issue")
    tree = wdtree.tree(env)
    bin_ = os.path.join(tree, "bin") if tree else "<watchdog>/bin"
    if not answer["runs"] and answer.get("after"):      # 게이트는 짧은 점검만 돌고 전체 시험은 머지 뒤다(설정 `gate.full_when`)
        return (
            f"Blocked: this same full suite runs on main right after this branch is merged ({answer['gate']}), and the console "
            "deploy waits for its result. Running it here first runs it twice.\n"
            f"- Run the tests of what you changed plus the short check ({bin_}/claude-test --only precheck), then register with "
            f"{bin_}/merge-request. The merge gate runs only the short check; if main goes red after the merge, a fix issue opens "
            "and the deploy stays stopped unless every failure is blamed on another merge.\n"
            "- If the whole suite really has to run before registering, prefix the same command with "
            "WATCHDOG_FULL_WHY='<one sentence saying why, at least 10 characters>' .")
    if not answer["runs"]:
        return (
            f"Blocked: the merge gate runs this same full suite on this branch as soon as it is registered ({answer['gate']}). "
            "Running it here first runs it twice.\n"
            f"- Run the tests of what you changed plus the short check ({bin_}/claude-test --only precheck), then register with "
            f"{bin_}/merge-request. If the gate goes red it names the failed tests and the queue moves on.\n"
            "- If the whole suite really has to run before registering, prefix the same command with "
            "WATCHDOG_FULL_WHY='<one sentence saying why, at least 10 characters>' .")
    last = answer["runs"][-1]
    return (
        f"Blocked: issue #{issue} already finished a full test run in the last 24 hours ({last['ended'][5:16].replace('T', ' ')}, {last['mins']} min, "
        f"rc={last['rc']}). The full suite belongs to the merge gate and the 3-hourly main check; a session runs the "
        "tests of what it changed plus the short check.\n"
        f"- Re-run only what failed: {bin_}/pc-run claude-test -- --rerun pytest=<nodeid> [...]   "
        f"(or {bin_}/claude-test --rerun ... here)\n"
        f"- Short check: {bin_}/claude-test --only precheck\n"
        "- If the whole suite really has to run again (for example you merged main and changed a core module since "
        "that run), prefix the same command with WATCHDOG_FULL_WHY='<one sentence saying why, at least 10 characters>' . "
        "The reason is recorded on the run ledger.")


def decide(data, env, ask):
    """훅 입력 → 낼 출력(dict) 또는 None. `ask(root, why, sid8) -> dict` 는 관제소에 묻는 함수다."""
    try:
        if data.get("tool_name") != "Bash":
            return None
        cmd = (data.get("tool_input") or {}).get("command") or ""
        if not full_run(cmd):
            return None
        # 서브에이전트의 호출도 `session_id` 는 부모 세션 것이라 같은 이슈로 센다.
        answer = ask(root=data.get("cwd") or "", why=why_of(cmd), sid8=(data.get("session_id") or "")[:8])
        verdict = answer["verdict"]
        if verdict == "ask":
            out = {"permissionDecision": "deny", "permissionDecisionReason": _text(answer, env)}
        elif verdict == "tell":
            out = {"additionalContext": _text(answer, env).replace("Blocked:", "Note (not blocked):", 1)}
        else:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", **out}}
    except Exception:  # noqa: BLE001 — 막이가 깨져도 세션을 막지 않는다
        return None


def run(data, env=None):
    """진짜 `ask` 를 물려 `decide` 를 부른다. 어떤 예외에도 None."""
    env = os.environ if env is None else env

    def ask(root, why, sid8):
        tree = wdtree.tree(env)
        if not tree:
            return None
        if tree not in sys.path:
            sys.path.insert(0, tree)
        import config
        src = config.cli_token()
        if not all(src):
            return None
        with config.cli_request("fullgate", "/api/pcs/full-ask", data={"root": root, "why": why},
                                headers={"X-Watchdog-Session": sid8}, timeout=REQ_TIMEOUT, resolved=src) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        return decide(data, env, ask)
    except (Exception, SystemExit):  # noqa: BLE001 — config 는 상태 뿌리가 틀리면 SystemExit 을 낼 수 있다
        return None

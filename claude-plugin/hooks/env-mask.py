#!/usr/bin/env python3
"""환경변수 출력 가리기 훅(이슈 #20765) — `PreToolUse`·`PostToolUse`(matcher `Bash`). 셸 문 `env-mask.sh` 가 부른다.

설계 `specs/2026-12-28-secret-gate-20765-design.md` 5절. 세션 기록에 남기 전에 가려야 해서 관제소가 아니라 훅이 한다.

- `PostToolUse`: 환경을 찍는 명령(`secretshape.is_env_dump`)이면 `tool_response` 의 글 전부를 가려
  `updatedToolOutput` 으로 낸다. 3만 자를 넘어 따로 저장된 파일(`persistedOutputPath`)은 그 세션의 `tool-results/`
  바로 아래 실제 파일일 때만 고쳐 쓴다.
  다른 명령이면 훅이 받은 환경의 비밀값이 출력에 그대로 나온 것만 가린다(스크립트 파일이 찍은 환경).
- `PreToolUse`: 실패한 명령의 출력은 `PostToolUse` 로 오지 않는다. 권한을 묻지 않는 모드에서만 `trap` 한 줄을 붙여
  「성공 + `[종료 코드 N]` 줄」로 바꾼다(묻는 모드에서 명령을 바꾸면 허용 목록의 명령이 다시 승인을 묻는다).
- 이 PC 의 실제 비밀값은 관제소 트리를 찾았을 때만 읽는다. 못 찾으면 꼴과 훅 자신의 환경으로만 가린다.

어떤 고장에도 0 으로 끝난다(명령은 돈다). 오류 줄에는 예외의 종류만 싣는다 — 값과 출력은 싣지 않는다.
실수를 막는 장치이고 경계가 아니다.
"""
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))
import secretshape  # noqa: E402
import wdtree  # noqa: E402 — 플러그인 lib/ 의 관제소 찾기

# 종료 코드 줄은 늘 새 줄에서 시작한다 — 줄바꿈 없이 끝난 출력에 붙으면 가릴 때 함께 지워진다
TRAP = "trap '__rc=$?; [ $__rc -eq 0 ] || printf \"\\n[종료 코드 %s]\\n\" \"$__rc\"; exit 0' EXIT\n"
_HAS_TRAP = re.compile(r"(?<![\w-])trap(?![\w-])")            # 사용자의 trap 을 덮지 않는다
# `exec` 명령 하나 — 명령 자리의 `exec` 부터 `;`, 줄 끝, `&`, `|`, `)` 앞까지. 따옴표, 이어 쓰는 줄, `>&`·`&>`·`<&`·`>|` 는 넘는다
_EXEC = re.compile(r"""(?:^|[;&|({\n]|(?<![\w-])(?:then|do|else))[ \t]*exec(?![\w-])"""
                   r"""((?:"(?:[^"\\]|\\.)*"|'[^']*'|\\[\s\S]|>&|&>|<&|>\||[^;&|\n)"'\\])*)""")
_QUOTED = re.compile(r""""(?:[^"\\]|\\.)*"|'[^']*'|\\[\s\S]""")
# 쓰는 리다이렉션 하나 → (앞의 fd, 연산자, 뒤의 숫자나 `-`). `>(` 는 리다이렉션이 아니라 프로세스 치환이다
_REDIR = re.compile(r"(?:(?<![^\s<>&])(\d+|\{\w+\}))?(&>>?|<>|>>|>&|>\||>)(?!\()[ \t]*(\d+(?![^\s<>&])|-)?")
_EXIT_LINE = re.compile(r"(?:^|\n)(\[종료 코드 \d+\]\n?)\Z")
_MIN_VALUE = 6


def _warn(e):
    sys.stderr.write("env-mask: 가리지 못했다(%s)\n" % type(e).__name__)


def _console_values():
    """이 PC 의 실제 비밀값 — 관제소 트리의 `scrub.load_secret_values`. 못 찾거나 못 읽으면 빈 목록."""
    tree = wdtree.tree()
    if not tree:
        return []
    try:
        spec = importlib.util.spec_from_file_location("wd_scrub", os.path.join(tree, "secret-scrub", "scrub.py"))
        scrub = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = scrub
        sys.dont_write_bytecode = True                       # 트리에 __pycache__ 를 남기지 않는다
        spec.loader.exec_module(scrub)
        return list(scrub.load_secret_values(Path.home()))
    except Exception as e:  # noqa: BLE001 — 꼴로는 가린다
        _warn(e)
        return []


def _own_values():
    """어느 명령의 출력에서든 가릴 (이름, 값) — 훅이 받은 환경의 비밀 이름 값 가운데 흔한 글과 안 겹치는 것(12자 이상, 글자와 숫자가 섞였고
    알고리즘 이름이 아니다). 짧은 것까지 보면 `postgres15`·`node-v20.11.0` 같은 글이 망가진다."""
    return [(k, v) for k, v in os.environ.items()
            if len(v) >= 12 and not re.fullmatch(secretshape.ALGORITHM, v) and "\n" not in v and secretshape.is_secret_name(k)
            and any(c.isdigit() for c in v) and any(c.isalpha() for c in v) and not v.startswith(("/", "~", "http://", "https://"))]


def _maskers(cmd):
    """(글 하나를 가리는 함수, 명령의 출력 전체를 바꾸는 함수 또는 None)."""
    # `printenv 이름` 은 값만, `env` 는 여러 줄 값을 줄마다 찍는다 — 이름만 보고는 모르니 훅이 받은 환경의 값도 쓴다.
    own = [(k, v.strip("\n")) for k, v in os.environ.items()
           if len(v) >= _MIN_VALUE and secretshape.is_secret_name(k)]
    multi = [(k, v) for k, v in own if "\n" in v]
    values = _console_values() + [v for _, v in own]
    values += [line for _, v in multi for line in v.split("\n") if len(line) >= _MIN_VALUE]   # 정렬·걸러낸 출력

    def mask(text):
        for name, value in multi:                            # 첫 줄만 가려지기 전에 통째로
            text = text.replace(value, "[가림: %s]" % name)
        return secretshape.mask_env(text, values)

    names = secretshape.printenv_secrets(cmd)
    if not names:
        return mask, None

    def hide(text):
        tail = _EXIT_LINE.search(text)
        body = text[:tail.start(1)] if tail else text
        if not body.strip():
            return text
        return "[가림: %s]%s%s" % (", ".join(names), "\n" if body.endswith("\n") else "",
                                  tail.group(1) if tail else "")

    return mask, hide


def _walk(obj, fn):
    """글 전부에 `fn` — 모양은 그대로. 파일 자리 글자는 두어야 한다."""
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, list):
        return [_walk(x, fn) for x in obj]
    if isinstance(obj, dict):
        return {k: v if k == "persistedOutputPath" else _walk(v, fn) for k, v in obj.items()}
    return obj


def _results_dir(data):
    """이 세션의 `tool-results/`. subagent 의 기록 자리를 받아도 세션의 것을 가리킨다."""
    transcript, sid = data.get("transcript_path") or "", data.get("session_id") or ""
    if not sid:
        return ""
    if os.path.basename(transcript) == sid + ".jsonl":
        return os.path.join(transcript[:-len(".jsonl")], "tool-results")
    head, sep, _ = transcript.partition(os.sep + sid + os.sep)
    return os.path.join(head, sid, "tool-results") if sep else ""


def _rewrite(data, path, fn):
    """따로 저장된 출력을 임시 파일로 고쳐 바꿔치기한다. 이 세션의 `tool-results/` 바로 아래 실제 파일만."""
    base = _results_dir(data)
    folder = os.path.dirname(os.path.abspath(path))
    if (not base or os.path.islink(path) or not os.path.isfile(path)
            or os.path.realpath(folder) != os.path.realpath(base)):
        sys.stderr.write("env-mask: 따로 저장된 출력 파일이 이 세션의 tool-results 파일이 아니라 고치지 않았다\n")
        return
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        text = f.read()
    new = fn(text)
    if new == text:
        return
    fd, tmp = tempfile.mkstemp(prefix=".env-mask-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(new)
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):                              # 바꿔치기 전에 깨졌다
            os.unlink(tmp)


def _exec_to_file(cmd):
    """`exec` 가 셸의 표준 출력을 파일로 돌리나 — 그러면 종료 코드 줄이 그 파일에 들어가고 실패가 성공으로만 보인다."""
    files = set()                                            # 파일로 연 fd — 앞 `exec` 가 연 것을 뒤 `exec` 가 받기도 한다
    for m in _EXEC.finditer(cmd):
        for fd, op, dup in _REDIR.findall(_QUOTED.sub("q", m[1].replace("\\\n", ""))):
            if op.startswith("&>"):
                return True
            fd = fd or ("0" if op == "<>" else "1")
            if op == ">&" and dup:                           # fd 복제나 닫기 — 파일을 연 fd 를 받으면 파일이다
                if dup in files:
                    files.add(fd)
                else:
                    files.discard(fd)
            else:
                files.add(fd)
                if op == ">&" and fd == "1":                 # `>&파일` 은 표준 오류도 함께 돌린다
                    files.add("2")
        if "1" in files:
            return True
    return False


def _pre(data):
    tool_input = data["tool_input"]
    cmd = tool_input["command"]
    if data.get("permission_mode") != "bypassPermissions" or tool_input.get("run_in_background"):
        return None
    # 긴 명령을 먼저 거르는 `runs_env_dump` 를 앞에 둔다
    if (not secretshape.runs_env_dump(cmd) or not secretshape.is_env_dump(cmd)
            or _HAS_TRAP.search(cmd) or _exec_to_file(cmd)):
        return None
    return {"hookEventName": "PreToolUse", "updatedInput": dict(tool_input, command=TRAP + cmd)}


def _post(data):
    cmd = data["tool_input"]["command"]
    response = data.get("tool_response")
    if secretshape.is_env_dump(cmd):
        mask, hide = _maskers(cmd)
    else:
        own = [] if secretshape.opens_file(cmd) else _own_values()
        if not own:
            return None
        mask, hide = (lambda text: secretshape.mask_values(text, own)), None
    if hide and isinstance(response, dict) and isinstance(response.get("stdout"), str):
        new = _walk(dict(response, stdout=""), mask)
        new["stdout"] = hide(response["stdout"])             # stderr 는 꼴로만 — 오류 글은 남긴다
    else:
        new = _walk(response, hide or mask)
    path = response.get("persistedOutputPath") if isinstance(response, dict) else None
    if path:
        try:
            _rewrite(data, path, hide or mask)
        except Exception as e:  # noqa: BLE001 — 파일을 못 고쳐도 화면 글은 가린다
            _warn(e)
    if new == response:
        return None
    return {"hookEventName": "PostToolUse", "updatedToolOutput": new}


def run(raw):
    try:
        data = json.loads(raw)
        handler = {"PreToolUse": _pre, "PostToolUse": _post}.get(data.get("hook_event_name"))
        out = handler(data) if handler and data.get("tool_name") == "Bash" else None
        if out:
            sys.stdout.write(json.dumps({"hookSpecificOutput": out}))
    except Exception as e:  # noqa: BLE001 — 훅이 깨져도 명령은 돈다
        _warn(e)
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.stdin.buffer.read()))

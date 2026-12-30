"""세션에 실을 글과 일꾼(이슈 #20643, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.4) — Claude Code 의 훅과 플러그인이 하던 몫이다.

글은 Claude 의 훅과 같은 함수로 짓는다. 여기서 더하는 것은 낱말표(`claude-plugin/rules/api-session.md`) 하나다. 규칙과 스킬은 Claude Code 의
도구 이름으로 적혀 있는데, 글을 치환하면 글이 바뀔 때마다 어긋나므로 뜻을 옮기는 표를 함께 준다.

- 주 세션(`MAIN`): 팀 규칙 온 판, 낱말표, 붙은 이슈. 바뀌는 것(이슈)이 맨 뒤라 바뀌어도 앞부분은 모델 서버의 캐시에 남는다.
- 일꾼(`SUB`): 팀 규칙의 짧은 판과 낱말표. 이슈는 주 세션의 몫이라 싣지 않는다.

모두 상자 밖에서 짓는다. 적는 것은 감독(`ar_super.brief`), 읽어 싣는 것은 상자 안의 플러그인(`oc_plugin/index.js`)이다.
"""
import functools
import importlib.util
import os
import re
import sys

import tracker
import wdhome

ROOT = os.path.dirname(os.path.realpath(wdhome.__file__))
PLUG = os.path.join(ROOT, "claude-plugin")
MAIN, SUB, MAIN_ID = "rules-main.md", "rules-sub.md", "main-session"      # `/run/wd` 안의 이름. 플러그인도 이 이름으로 읽는다
ANSWER_MAX = 4000       # 마지막 글을 끝에서 이만큼만 본다. 상자가 준 글이고, 빈 줄만 2만 개면 물음을 가르는 데 15초가 든다(4천 글자면 1초 아래)
REVIEWER = "watchdog:code-reviewer"     # 팀 규칙이 부르는 이름 그대로다
BUILTIN = ("general", "explore")      # OpenCode 에 든 하위 일꾼


@functools.lru_cache(maxsize=None)
def _hook(name, folder="hooks"):
    """`claude-plugin/<folder>/<name>.py`. 훅은 실리면서 `claude-plugin/lib` 를 `sys.path` 맨 앞에 얹는다. 거기 이름(`relay`, `ctx`)이 관제소의
    모듈을 가리지 않게 되돌린다."""
    spec = importlib.util.spec_from_file_location(f"{folder}_{name.replace('-', '_')}", os.path.join(PLUG, folder, name + ".py"))
    mod, was = importlib.util.module_from_spec(spec), list(sys.path)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = was
    return mod


@functools.lru_cache(maxsize=1)
def _attach():
    """`bin/issue-attach` 의 이름들. 확장자가 없는 명령이라 글로 읽어 싣는다. `bin/` 에 `__pycache__` 도 안 생긴다."""
    path = os.path.join(ROOT, "bin", "issue-attach")
    with open(path, encoding="utf-8") as f:
        code = compile(f.read(), path, "exec")
    names, was = {"__name__": "issue_attach", "__file__": path}, list(sys.path)
    try:
        exec(code, names)
    finally:
        sys.path[:] = was
    return names


def issues(conn, id8):
    """그 세션에 붙은 이슈들. 칸은 콘솔의 `/api/session/<id8>/issues` 와 같은 이름이다."""
    return [{"id": r["issue_id"], "title": r["title"], "state": r["state"], "kind": r["kind"], "origin": r["origin"]}
            for r in tracker.issues_of_session(conn, id8)]


def links(conn, id8):
    """그 세션에 붙은 이슈의 줄들. `bin/issue-attach` 가 찍는 것과 같다."""
    rows = issues(conn, id8)
    return _attach()["link_lines"]({"primary": rows[0]["id"], "issues": rows}) if rows else []


# `side-run` 의 일꾼에게 하는 말
WORKER = ("You are a worker that another session started with `side-run` for one bounded job. Do exactly what the message asks, then stop. "
          "Nobody reads along and nobody can answer you: do not ask questions, state the assumption you made instead. The console refuses "
          "every command here (`issue-*`, `handoff-relay`, `side-run`), so do not call them. Your last message is handed back word for word as "
          "the report: make it complete on its own (what you did, how you checked it, what is left). ")
ROLES = {"impl": "Commit your work on a branch in this clone. Only commits are brought back to the original repository.",
         "review": "This is a review: read and report only. Do not change or commit anything. Nothing in this clone is brought back."}


def texts(linked, role=""):
    """{파일 이름: 글}. `linked` 는 `links` 가 준 줄들이다. `role` 을 주면 일꾼이다. 이슈 흐름은 부른 세션의 몫이라 하위 일꾼의 글을 읽는다."""
    rules = _hook("team-rules").text_for
    with open(os.path.join(PLUG, "rules", "api-session.md"), encoding="utf-8") as f:
        words = f.read().strip()
    if role:
        sub = "\n\n".join(x for x in (rules("SubagentStart"), words) if x)
        return {MAIN: f"{sub}\n\n{WORKER}{ROLES[role]}\n", SUB: sub + "\n"}
    issue = _hook("session-issue-context").build_context("\n".join(linked))
    return {MAIN: "\n\n".join(x for x in (rules("SessionStart"), words, issue) if x) + "\n",
            SUB: "\n\n".join(x for x in (rules("SubagentStart"), words) if x) + "\n"}


def unasked(conn, id8, text, start):
    """턴의 마지막 글 `text` 가 사람에게 묻는데 결정 카드가 없으면 세션에 되돌려 줄 글, 아니면 빈 글. 판정과 글은 Claude 의 멈춤 훅과 같은
    함수다. 닫힌 이슈의 글만 다르다(`_register`). `start` 는 그 턴을 연 사람 글의 시각이고 관제소의 `created` 와 같은 꼴이다."""
    ask = _hook("asktext", "lib")
    kind = ask.detect(text[-ANSWER_MAX:])
    found = ask.target(issues(conn, id8)) if kind else None
    if found is None:
        return ""
    ids, main = found
    rows = [dict(r) for i in ids for r in tracker.decisions(conn, i, state="open")]
    if ask.covered(kind, rows, ids, start):
        return ""
    return _register(main["id"]) if main["state"] == "done" else ask.reason("", main["id"], False)


def _register(iid):
    """닫힌 이슈의 세션이 물었을 때의 글. Claude 의 훅은 새 이슈를 만들어 붙고 거기 카드를 올리라고 하지만, 상자의 세션은 새 이슈에 붙지도
    카드를 올리지도 못한다. 물음을 새 이슈의 본문에 남기면 사람이 읽고 띄운다."""
    return (
        "[watchdog] Your last message asks the user something, but only as chat text. The user does not read session chat, so this "
        "question would be missed. Leave it in a new issue now.\n"
        f"- Issue #{iid} is already closed. Register one new issue that holds the question: "
        'issue-new "<what is left to decide>" --size S --body "<the question, why it matters now, and each choice with what it leads to>". '
        "Write it in Korean, so that someone who never saw this chat can answer.\n"
        "- That only registers it. The user reads it and starts a session for it when they want one, so there is no answer to wait for.\n"
        "- Do not repeat the question in chat: end with one line that gives the new issue number.\n"
        "- If nothing in the message needs an answer (an optional offer or a report of finished work), register nothing and end with one "
        "line saying so. This check runs once per user message.")


def over_line(used, cut, heir):
    """맥락이 선을 넘었을 때 세션에 하는 말. `heir` 는 `handoff-relay` 가 다음 세션을 띄울 수 있나."""
    end = ("Finish only the step you are on, commit it, write HANDOFF.md, then hand over with `handoff-relay` (the `handoff` skill says how). "
           "Tell the user in one line that you handed over." if heir else
           "Finish only the step you are on, commit it, and wrap up: tell the user what is done, what is left and where it is.")
    return (f"[watchdog] This session's context is now {used:,} tokens, past the {cut:,} token line set for it. Every further step reads all of "
            f"it again. Do not start new work. {end} The user did not write this message. It is said once; do not answer it by itself.")


def agents(helper=""):
    """OpenCode 설정의 `agents` — 팀 규칙이 부르는 리뷰어 하나. 모델과 도구 제한은 Claude 의 것이라 싣지 않는다. 글을 못 읽으면 빈 것이다.
    `helper`(`<제공자>/<모델>`)를 주면 그 리뷰어와 OpenCode 에 든 하위 일꾼들이 그 모델로 돈다."""
    try:
        with open(os.path.join(PLUG, "agents", "code-reviewer.md"), encoding="utf-8") as f:
            _, head, body = f.read().split("---\n", 2)
    except (OSError, ValueError):
        got = {}
    else:
        got = {REVIEWER: _reviewer(head, body)}
    if helper:
        for name in (*got, *BUILTIN):
            got[name] = {**got.get(name, {}), "model": helper}
    return got


def _reviewer(head, body):
    m = re.search(r"^description:[ \t]*(?:[|>][+-]?[ \t]*\n((?:[ \t]+.*\n|\n)+)|(.+))", head, re.M)
    about = " ".join((m[1] or m[2]).split()) if m else "Independent code reviewer"
    return {"description": about, "mode": "subagent", "system": body.strip()}

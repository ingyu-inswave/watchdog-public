#!/usr/bin/env python3
"""SessionStart·SubagentStart 훅 — 관제소 팀 규칙 한 겹을 맥락에 넣는다(이슈 #2294 판 D, spec 3.6).

**왜 훅인가.** 플러그인 뿌리의 `CLAUDE.md` 는 맥락으로 실리지 않고 `claude plugin validate` 가 경고한다.
스킬은 이름과 설명만 늘 실리고 본문은 불릴 때만 실려 「늘 얹히는 한 겹」이 되지 못한다. 그래서 규칙 글
`rules/team-rules.md` 를 이 훅이 새 세션·`/clear` 뒤·압축 뒤(SessionStart `startup|clear|compact` —
재개·갈래는 앞 대화에 이미 실려 있다)와 subagent 시작(SubagentStart)에 싣는다.

**subagent 에는 짧은 판을 싣는다**(이슈 #20340). 온 판 3.5k 토큰이 subagent 요청마다 실리는데 그 대부분(결정 카드,
합격선, 머지 큐, 종료)은 controller 몫이다. SubagentStart 는 `rules/team-rules-subagent.md` 를 싣고, 그 파일이 없으면
(옛 배포 사본) 온 판으로 물러선다. 머리 줄에 「subagent 짧은 판」을 붙여 대화 기록에서 어느 글이 실렸는지 보인다.

**글 크기는 8,000자 아래로 지킨다.** 훅의 `additionalContext` 는 문자열마다 10,000자에서 잘리고 넘치면 파일
경로와 앞 2,000자만 보인다. 머리 줄을 더한 길이를 시험(`test_team_rules_text_under_8000`)이 잰다.

**관제소를 찾지 않는다.** 규칙 글은 관제소 트리가 아니라 플러그인 안에 있으므로 관제소가 없는 머신에서도
규칙을 낸다 — 다른 플러그인 훅의 「관제소가 없으면 출력 없이 0」 계약에서 이 훅만 빠진다. 세션을 막지
않는다는 약속(늘 0 으로 끝남)은 그대로다.

**조용히 끝나는 경우** — 환경변수 `WATCHDOG_TEAM_RULES` 가 `off`(끄기), 표준입력이 JSON 객체가 아님, 다른
이벤트, 규칙 파일이 없거나 비었음, 규칙 글이 아직 빈 틀(`PENDING_MARK` — 후보표 결정 전에는 빈 규칙
덩이를 어느 세션에도 싣지 않는다, 계획 8절 갈림 ③). 세션 시작마다 도는 자리라 잡음이 곧 전역 오염이다
(`session-issue-context.py` 와 같은 원칙).

**주입 형태는 JSON 이다** — `hookSpecificOutput.additionalContext` 는 SessionStart 평문을 버리던 옛 CLI 와
평문도 싣는 지금 CLI 어디서나 실린다. 첫 줄 「관제소 팀 규칙(플러그인 <판>)」으로 어느 판의 규칙이 실렸는지
대화 기록에서 보인다.

**옛 세션의 입력 꼴도 받는다.** 디렉터리 마켓 플러그인은 배포 사본 자리에서 그대로 실려, 배포가
`claude-plugin/` 을 바꿔 끼우는 순간 이미 도는 세션의 훅도 이 스크립트를 부른다. 그래서 입력에서는
`hook_event_name` 하나만 읽고 나머지 칸에 기대지 않는다."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(ROOT, "rules", "team-rules.md")
RULES_SUBAGENT = os.path.join(ROOT, "rules", "team-rules-subagent.md")
MANIFEST = os.path.join(ROOT, ".claude-plugin", "plugin.json")
EVENTS = ("SessionStart", "SubagentStart")
PENDING_MARK = "후보표 결정 뒤 채운다"


def _version():
    try:
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)["version"]
    except Exception:
        return "?"


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def text_for(ev):
    """그 사건에 실을 글(머리 줄까지). 싣지 않을 때면 빈 글. Claude Code 가 아닌 세션을 띄우는 쪽도 이것을 부른다."""
    if os.environ.get("WATCHDOG_TEAM_RULES", "").strip().lower() == "off":
        return ""
    text, label = None, ""
    if ev == "SubagentStart":
        text, label = _read(RULES_SUBAGENT), ", subagent 짧은 판"
    if not text:
        text, label = _read(RULES), ""
    if not text or PENDING_MARK in text:
        return ""
    return f"관제소 팀 규칙(플러그인 {_version()}{label})\n\n{text}"


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(data, dict):
        return
    ev = data.get("hook_event_name")
    if ev not in EVENTS:
        return
    text = text_for(ev)
    if not text:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": ev,
        "additionalContext": text,
    }}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

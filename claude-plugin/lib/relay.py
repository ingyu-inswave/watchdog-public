#!/usr/bin/env python3
"""handoff-relay — 세션 이어달리기 한 번을 기계로 처리한다.

handoff 스킬 Write 모드가 `HANDOFF.md` 를 저장(`handoff-relay save`)한 **뒤** 한 번 부른다. 그러면
① 같은 cwd 에 새 bg 세션을 띄워 그 문서를 Resume 모드로 읽게 하고 ② 새 id 를
로그(와 관제소 원장 — 이 세션이 관제소 소유일 때만)에 남기고 ③ 이 세션이 bg
세션이면 지연 자기정지를 예약한다. 사람이 손으로 하던 "새 세션 생성 → resume
→ 옛 세션 stop" 세 걸음이 이 명령 하나다.

승계 출처는 `~/.claude/jobs/<id8>/state.json` 이다 — `respawnFlags` 에 모델·
권한 모드·agent 가 하네스 자신의 재시작 형식 그대로 있고(2026-09-05 실측:
`['--agent','claude','--permission-mode','bypassPermissions','--model',
'claude-fable-5-1[1m]']`), `intent` 가 원래 지시, `name` 이 표시 이름이다.
transcript 를 뒤지지 않는 이유는 이 파일이 곧 하네스가 쓰는 정본이라서다.

세션 이름 규칙(사용자 습관 그대로 — "관제소 통합검색 2 → 3 → 4"):
`<기본 제목> <N>`. 현 이름 끝의 ` <숫자>` 를 떼어 기본 제목을 얻고 N 을 올린다.
번호가 잘리지 않게 **기본 제목을 먼저 자른다**(agent view 는 오른쪽이 잘린다).
관제소 이슈 세션 꼴 `#N [k/n판 ]K회 제목`(이슈 #1208)·`#N 판k/n K회 판 제목`(이슈 #1994)이면 끝 번호 대신 앞쪽
`K회` 를 올린다 — 판 위치와 제목은 그대로다. 옛 발사 접두 `iNNNxK` 가 붙은 이름은 옛 규칙(끝 번호)을 따른다.
다만 이슈를 아는 이름(`#N …`, 또는 허가 답의 주 이슈가 있는 손 이름)은 관제소가 지은 다음 이름(relay-facts
`next_name`)이 먼저다(이슈 #1994) — 회차를 그 이슈의 세션 행 수로 관제소가 세어 콘솔 목록과 같은 번호가 된다.

fail-closed: `HANDOFF.md` 가 없거나 저장 안 됐으면 발사하지 않는다(rc=2). 저장됨 = 마지막 판의
blob 이 파일과 같다. 전환기라 옛 방식(브랜치가 추적 중이고 HEAD 와 같다)도 통과로 친다.
발사 출력에서 id 를 못 읽으면 자기정지도 예약하지 않는다(rc=3) — 옛 세션을
끄고 새 세션이 없는 상태가 이 도구가 만들 수 있는 최악의 사고다.

**관제소(이슈 #841·#1159).** 이 명령은 관제소 DB 를 열지 않고 `config` 도 싣지 않는다 — 관제소에 닿는 길은
`bin/relay-guard` 하나다(토큰·주소·TLS 찾기를 그 CLI 의 공용 도우미가 한다, 두 벌 두지 않는다). 둘을 묻는다.
- 허가(`relay-guard permit <옛 id> --json`, 발사 앞): 관제소가 옛 세션이 묶인 열린 이슈(주 이슈 먼저)를
  답한다(답의 `team` 칸은 옛 호환으로 늘 `false` 다 — 형식만 보고 쓰지 않는다). 남의 산 세션이 있거나 인계 중이면 거절이다. 거절이거나 물어보지 못하면 아무것도 띄우지 않는다(rc=4) —
  한 이슈에 산 세션은 하나다(관제소 spec 9.3). 이슈에 안 묶인 세션도 묻는다(묶였는지는 관제소만 안다).
- 이어달리기(`relay-guard relay <주 이슈|0> …` → `POST /api/issues/<N>/relay`): 이 머신에서 띄운 새 id 를 실어
  부르고, 관제소가 원장(옛 세션이 관제소 소유일 때만 `via=handoff-relay`)·승계(묶인 열린 이슈마다
  `inherit`)·인계 잠금·늦춘 정지(`stop` 일, 새 세션이 살아 있을 때만)를 한다.
관제소를 못 찾는 머신(`watchdog` 명령 없음)이면 묻지 않고 혼자 이어달린다 — 그때 자기정지는 이 머신의 setsid
예약이다(setsid 로 떼어내지 않으면 자기가 죽을 때 예약도 같이 죽는다).

    handoff-relay save [--cwd DIR] [-m 제목]   # HANDOFF.md 를 refs/handoff/<브랜치> 판으로 저장
    handoff-relay [--cwd DIR] [--goal 문장] [--name 이름] [--no-stop] [--dry-run]
    handoff-relay --ledger <이슈>          # 조수의 교체 — HANDOFF.md 대신 관제소의 조수 원장으로 넘긴다
    handoff-relay measure [--cwd DIR]     # 인계문 작성·신선도 대조가 재는 값을 한 번에 출력
    handoff-relay check [--cwd DIR]       # 판과 지금 상태를 대조해 판정 한 줄(어긋남 0 → rc 0, 어긋남·판정 불가 → rc 1)
    handoff-relay restore <브랜치> --base <기준> [--name 새브랜치] [--cwd DIR]   # 착지한 브랜치의 판으로 새 워크트리

**원장으로 넘기기(이슈 #20111).** 관제소의 조수는 인계문이 이슈 본문의 원장이라 `HANDOFF.md` 를 쓰지 않는다. `--ledger <이슈>`
는 저장 검사 대신 허가 답을 전제로 삼는다 — 관제소가 원장이 최신인지 재고 새 세대의 발사문과 폴더를 준다(`--cwd`·`--goal` 은 안 쓴다).
이름·모델·effort 승계, 관제소 기록, 늦춘 정지는 같은 길이다. 관제소가 없거나 세션 id 가 없으면 rc 2, 거절이거나 답에 발사문·폴더가
없으면(옛 관제소) rc 4 이고 아무것도 안 띄운다. 거꾸로 조수가 `--ledger` 없이 부르면 관제소가 거절한다.

**API 구동기의 상자(이슈 #20643).** 환경변수 `WATCHDOG_DRIVER` 가 `api` 면 이 명령은 새 세션을 띄우지 않는다 — 상자 안에는 띄울 길이
없다. 여기서 재는 것(저장한 인계문, 커밋 안 한 것 없음, 이름 있는 브랜치)을 재고 `relay-guard heir <주 이슈>` 를 한 번 부르면 관제소가
허가, 띄우기, 기록, 늦춘 정지를 한 요청에 한다(`relay_box`). 다음 세션의 클론에는 커밋한 것만 건너가므로 커밋하지 않은 것이 있으면 rc 2 다.
모델, effort, 폴더는 옛 세션의 것이고 이름은 관제소가 지어 `--model`·`--effort`·`--name`·`--ledger`·`--no-stop`·`--delay` 는 받지 않는다. 답을 못 들었으면 다시 부른다 —
이미 뜬 세션이 있으면 관제소가 그것을 알려 준다. `save`·`measure`·`check` 는 상자에서도 같다.

**판(이슈 #1136).** 인계문은 브랜치에 커밋하지 않는다 — 인계 전용 커밋이 --no-ff 머지로 팀 develop
이력에 쌓였다. 살아남기(워크트리 삭제·reset 뒤에도 남는 것)는 공용 git 디렉터리의 ref 가 맡는다:
`refs/handoff/<브랜치>` 의 판 하나가 `git commit-tree` 커밋 하나다(트리는 `HANDOFF.md` 한 항목,
첫 판의 부모는 브랜치 HEAD, 다음 판부터 이전 판·브랜치 HEAD 둘 — 기준은 마지막 부모). 같은 내용이면
새 판을 만들지 않는다. `save` 와 relay 는 `git rev-parse --git-path info/exclude` 에 `/HANDOFF.md`
(앵커 붙은 한 줄)를 둔다. ref 는 지우지 않고 push 대상도 아니다(로컬 전용).

**자리(플러그인 사본, 5단계 판 B).** 세션 기록(`jobs`·`projects`)은 Claude Code 설정 디렉터리 아래다 —
env `CLAUDE_CONFIG_DIR` 이 있으면 그 아래를 본다(결정 1103.13). 관제소(`bin/relay-guard`)는 `watchdog` 명령의
자리에서 찾고(`lib/wdtree.py`), 못 찾으면 관제소 없는 이어달리기다(원장 등재·승계·허가 묻기를 건너뛴다). 로그는 플러그인 캐시가 아니라 상태 자리
(`$XDG_STATE_HOME/watchdog/relay.log`, 없으면 홈 아래 `.local/state`)에 쌓는다 — 캐시는 갱신 때 갈린다.

`measure` 는 handoff 스킬의 Write 1단계(측정)와 Resume 2단계(신선도 대조)가 항목별로
따로 치던 git 명령(릴레이 58세대 실측 세대당 중앙값 12회)을 한 호출로 접는다. 두 절차가
같은 함수로 재므로 "인계문: N → 실측: M" 대조가 같은 정의 위에서 선다.
`check` 는 판 본문의 지문(`Handoff-Status`·`Handoff-Stash`)과 지금을 대조해 어긋남 유무만 한 줄로 답한다 —
어긋남이 있거나 판정 불가면 `measure` 로 가라고 한다(읽기 전용).
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import wdtree  # noqa: E402 — 같은 lib/ 의 관제소 찾기

NAME_LIMIT = 40          # 관제소 발사 표시 이름과 같은 상한(claude_run.DISPLAY_LIMIT)
STOP_DELAY_SEC = 120     # issue-close 와 같은 값 — 마지막 보고를 쓸 시간
BG_RE = re.compile(r"\A[0-9a-f]{8}\Z")
# claude_run._BG_LINE 과 같은 꼴 — 그 모듈은 config 를 끌고 와서 여기선 복제한다.
_BG_LINE = re.compile(r"backgrounded\s*·\s*([0-9a-f]{8})\b")
# 발사 출력은 파이프여도 ANSI 색을 품는다(2026-09-05 실측: `·\x1b[36mc8639adb\x1b[39m`).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# 세대 번호는 3자리까지 — "테스트 2026" 의 연도를 세대로 읽어 2027 로 올리지 않는다(리뷰 Minor).
_TRAIL_NUM = re.compile(r"\A(?P<base>.*?)(?:\s+(?P<n>\d{1,3}))?\s*\Z", re.S)
# 관제소 이슈 세션 이름(이슈 #1208·#1225·#1994) — `#N [R-k/n ]K회 제목` 또는 판 장부가 있는 이슈의
# `#N 판k/n K회 판 제목`. 꼴의 정본은 관제소 claude_run.issue_display 다(그 모듈은 config 를 끌고 와서 여기선 읽기만
# 복제한다). 사슬 위치는 새 꼴 `R-k/n`(R=사슬 출발 번호)과 #1225 앞 꼴 `k/n판` 을 둘 다 읽는다 — 떠 있는 세션이 앞 꼴이다.
_ISSUE_NAME = re.compile(
    r"\A(?P<head>#\d+(?: \d+-\d+/\d+| \d+/\d+판| 판\d+/\d+)?) (?P<k>\d+)회(?: (?P<rest>.*))?\Z", re.S)
# 커밋 훅이 `#N ` 만 붙인 이름(손으로 띄운 세션 · 옛 발사 꼴 `#N iNxK …`) — 이슈 #1212.
_TAGGED_NAME = re.compile(r"\A#(?P<no>\d+)\s+(?P<rest>.*)\Z", re.S)
_ISSUE_NO = re.compile(r"\A#(\d+)")
# 이슈 작업 브랜치 `i<N>-…`(되살린 브랜치 이름 짓기, 이슈 #1994)와 끝의 `-숫자` 접미(여럿이면 모두).
# 워크트리 도구가 지은 `worktree-i<N>-…` 도 이슈 브랜치다 — 접두는 새 이름에 그대로 남긴다.
_ISSUE_BRANCH = re.compile(r"\A(?P<pre>(?:worktree-)?)i(?P<no>\d+)-")
_BRANCH_SEQ = re.compile(r"(?:-\d+)+\Z")
_LEGACY_SEQ = re.compile(r"\Ai\d+x\d+\s+")
_TITLE_MARK = re.compile(r"\A\[(\d+)/(\d+)\]\s*")
_HANDOFF_TITLE = re.compile(r"\A#\s*HANDOFF\s*[—\-–]\s*(?P<title>.+?)\s*(?:\(.*)?\s*\Z")
GOAL_HEAD = "[합격선 — 원래 지시]"
# 합격선 절의 끝 — 빈 줄로 자르면 다단락 지시가 3세대에서 첫 단락만 남는다(재리뷰 Important 1).
GOAL_TAIL = "컨텍스트 점유가 다시 커져"
RELAY_HEAD = "이어달리기로 넘어온"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

HOME = os.path.expanduser("~")
# 세션 기록 자리 — `CLAUDE_CONFIG_DIR` 이 있으면 그 아래(결정 1103.13).
_CFG = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
JOBS_DIR = os.path.join(_CFG, "jobs") if _CFG else os.path.expanduser("~/.claude/jobs")
# 끝난 잡 폴더의 보관 자리(이슈 #2134) — 관제소 `claude_run.jobs_archive_dir` 와 같은 자리(잡 폴더 옆 `jobs-archive`).
JOBS_ARCHIVE_DIR = os.path.join(_CFG, "jobs-archive") if _CFG else os.path.expanduser("~/.claude/jobs-archive")
PROJECTS_DIR = os.path.join(_CFG, "projects") if _CFG else os.path.expanduser("~/.claude/projects")
# 새 세션에 명시로 넘기는 플래그 — respawnFlags 에 같은 게 있으면 걷어내고 우리 값으로 한 번만 붙인다.
_EXPLICIT_FLAGS = {"--model": ("--model", "-m"), "--effort": ("--effort",), "--name": ("--name", "-n")}
LOG_PATH = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state"),
                        "watchdog", "relay.log")


_TREE = wdtree.tree()
CLAUDE = os.environ.get("HANDOFF_RELAY_CLAUDE") or shutil.which("claude") \
    or os.path.join(HOME, ".local", "bin", "claude")
# 관제소에 묻는 유일한 CLI(이슈 #841 허가 · #1159 이어달리기) — 관제소 트리의 `bin/relay-guard`. 원장·승계·잠금·
# 늦춘 정지는 그 CLI 가 부르는 `POST /api/issues/<N>/relay` 가 한다(관제소 DB 는 관제소만 연다).
GUARD_CLI = os.path.join(_TREE, "bin", "relay-guard") if _TREE else ""
GUARD_TIMEOUT_SEC = 20
RELAY_KEPT = 3          # `relay-guard relay` 가 못 닿아 기록을 남겼다 — 다음 훅이나 명령이 다시 보낸다(이슈 #20676)


# ---------------------------------------------------------------- 순수 함수

def own_bg_id(env=None):
    """이 명령을 부른 세션의 bg id(8자). 세션 밖이면 빈 문자열."""
    env = os.environ if env is None else env
    head = env.get("CLAUDE_CODE_SESSION_ID", "").strip()[:8].lower()
    return head if BG_RE.match(head) else ""


_SID_RE = re.compile(r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def own_sid(env=None):
    """이 세션의 전체 세션 id(uuid) — 관제소가 옛 세션을 sessionId 로도 찾는다. 꼴이 아니면 빈 문자열."""
    env = os.environ if env is None else env
    sid = env.get("CLAUDE_CODE_SESSION_ID", "").strip().lower()
    return sid if _SID_RE.match(sid) else ""


def load_job_state(bg_id, jobs_dir=None, archive_dir=None):
    """`jobs/<id8>/state.json`. 없으면 None — 터미널 대화형 세션은 이 파일이 없다.

    `jobs/` 에 그 잡 폴더가 없으면 보관 자리(`jobs-archive/<id8>`, 이슈 #2134)를 본다. 보관 자리는 `archive_dir`,
    없으면 `jobs_dir` 를 안 줬을 때만 `JOBS_ARCHIVE_DIR` 이다 — 잡 폴더를 따로 준 부름은 그 폴더만 본다.
    id8 꼴(`BG_RE`)이 아니면 None — 손상된 값이 두 폴더 밖(`../`)을 가리키지 못하게 한다(부르는 쪽 `own_bg_id` 는
    이미 그 꼴만 낸다)."""
    if not bg_id or not BG_RE.match(bg_id):
        return None
    if jobs_dir is None:
        jobs_dir = JOBS_DIR
        archive_dir = archive_dir or JOBS_ARCHIVE_DIR
    p = os.path.join(jobs_dir, bg_id, "state.json")
    if archive_dir and not os.path.isdir(os.path.join(jobs_dir, bg_id)):
        p = os.path.join(archive_dir, bg_id, "state.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def next_name(current, override=None, limit=NAME_LIMIT, issue_lookup=None):
    """이름 규칙. override 가 있으면 그것을 상한만 적용해 쓴다.

    이슈 번호를 아는 이름(`#N …`)이면 먼저 관제소가 지은 다음 이름(issue_lookup(N) 의 `next_name`, 이슈 #1994)을
    상한만 걸어 쓴다 — 회차는 그 이슈에 붙은 세션 행 수로 관제소가 센다(옛 이름의 K 를 올리면 다른 출처 세션과 겹친다).
    issue_lookup(N) → `issue_facts` 의 dict | (이슈 제목, 사슬 위치 (k, n) | None[, 출발 번호 R | None]) | None.
    그 이름을 못 받으면 지금 규칙이다 —
    `#N …` 인데 새 꼴(`K회`)이 아니면 — 손으로 띄운 세션에 커밋 훅이 `#N` 을 붙인 경우 —
    새 꼴 `#N [R-k/n ]K회 <이슈 제목>` 으로 옮긴다(이슈 #1212·#1225). K 는 옛 끝 번호 + 1(없으면 2). 이슈를 못 읽으면
    옛 이름에서 제목을 쓴다. 이슈 세션 꼴(`K회`)은 판 위치를 그대로 두고 K 만 올린다 — 앞 꼴 `k/n판`·판 꼴 `판k/n` 도
    고쳐 쓰지 않는다.

    >>> next_name("관제소 통합검색 3")
    '관제소 통합검색 4'
    >>> next_name("handoff session automation design")
    'handoff session automation design 2'
    >>> next_name("#1148 1144-5/7 2회 중계 v1 P3 구현")
    '#1148 1144-5/7 3회 중계 v1 P3 구현'
    >>> next_name("#1148 5/7판 2회 중계 v1 P3 구현")
    '#1148 5/7판 3회 중계 v1 P3 구현'
    >>> next_name("#1989 판3/3 11회 외부 지원 사이트")
    '#1989 판3/3 12회 외부 지원 사이트'
    >>> next_name("#1211 관제소 이슈 상태", issue_lookup=lambda n: ("[KB] 연결 층 실측", None))
    '#1211 2회 [KB] 연결 층 실측'
    >>> next_name("#1989 6회 x", issue_lookup=lambda n: {"title": "x", "next_name": "#1989 판3/3 11회 외부"})
    '#1989 판3/3 11회 외부'
    """
    if override:
        return override.strip()[:limit]
    cur = (current or "").strip()
    m = _ISSUE_NAME.match(cur)
    t = None if m else _TAGGED_NAME.match(cur)
    facts = _lookup(issue_lookup, int(_ISSUE_NO.match(cur).group(1))) if (m or t) else None
    given = _facts_field(facts, "next_name")
    if isinstance(given, str) and given.strip():
        return given.strip()[:limit]
    if m:
        # 이슈 세션 꼴은 앞쪽 회차만 올린다 — 판 위치·제목은 그대로(이슈 #1208).
        head = f"{m.group('head')} {int(m.group('k')) + 1}회"
        rest = _cut_words(m.group("rest") or "", limit - len(head) - 1)
        return f"{head} {rest}" if rest else head
    if t:
        tm = _TRAIL_NUM.match(t.group("rest"))
        old_title = _LEGACY_SEQ.sub("", (tm.group("base") if tm else t.group("rest")).strip())
        k = int(tm.group("n")) + 1 if tm and tm.group("n") else 2
        if isinstance(facts, dict) and isinstance(facts.get("title"), str):
            title, pos, root = facts["title"], facts.get("pos"), facts.get("root")
        elif facts and not isinstance(facts, dict):
            title, pos, root = (tuple(facts) + (None,))[:3]
        else:
            title, pos, root = old_title, None, None
        return issue_display(int(t.group("no")), title, k, pos, limit, root)
    m = _TRAIL_NUM.match(current or "")
    base = (m.group("base") if m else current or "").strip()
    n = int(m.group("n")) + 1 if m and m.group("n") else 2
    if not base:
        base = "relay"
    suffix = f" {n}"
    room = max(limit - len(suffix), 1)
    return base[:room].rstrip() + suffix


def _lookup(issue_lookup, issue_no):
    """issue_lookup(N) 한 번 — 없거나 터지면 None. 이름 짓기가 이어달리기·되살리기를 막지 않는다."""
    if not issue_lookup:
        return None
    try:
        return issue_lookup(int(issue_no))
    except Exception:                                   # noqa: BLE001 — 이름 짓기가 이어달리기를 막지 않는다
        return None


def console_name(issue_no, issue_lookup, limit=NAME_LIMIT):
    """관제소가 이 이슈에 지은 다음 세션 이름(relay-facts `next_name`, 이슈 #1994)을 상한만 걸어 — 못 받으면 "".
    `main` 이 손 이름 세션을 허가 뒤에 다시 지을 때 쓴다(이름에 `#N` 이 없어 `next_name` 이 이슈를 모른다).

    >>> console_name(1989, lambda n: {"next_name": " #1989 2회 사이트별 납품 "})
    '#1989 2회 사이트별 납품'
    >>> console_name(1989, lambda n: None)
    ''
    """
    given = _facts_field(_lookup(issue_lookup, issue_no), "next_name")
    return given.strip()[:limit] if isinstance(given, str) and given.strip() else ""


def _facts_field(facts, key):
    """`issue_facts` dict 의 한 칸 — 옛 3-튜플(시험의 람다·옛 호출부)이나 None 이면 None."""
    return facts.get(key) if isinstance(facts, dict) else None


def extract_goal(intent, limit=600):
    """state.json `intent` 에서 합격선. relay 로 뜬 세션의 intent 는 우리 프롬프트 자체라
    그대로 쓰면 세대마다 헤더가 겹겹이 쌓이고 원래 지시가 상한에서 잘린다(리뷰 Important 1).
    `[합격선 — 원래 지시]` 절만 뽑아 재귀를 끊는다."""
    text = (intent or "").strip()
    if GOAL_HEAD in text:
        text = text.split(GOAL_HEAD, 1)[1].split(GOAL_TAIL, 1)[0].strip()
    return text[:limit]


def handoff_title(cwd):
    """`# HANDOFF — <주제> (<워크트리>에서 계속)` 첫 줄의 주제. 없으면 ''.
    대화형 세션은 jobs state.json 이 없어 이름의 유일한 출처가 이 문서다."""
    try:
        with open(os.path.join(cwd, "HANDOFF.md"), encoding="utf-8") as f:
            first = f.readline().strip()
    except OSError:
        return ""
    m = _HANDOFF_TITLE.match(first)
    return m.group("title").strip() if m else ""


def build_prompt(cwd, old_id, old_name, generation, goal, is_bg=True, name_overridden=False):
    goal = (goal or "").strip() or "(원래 지시 없음 — HANDOFF.md 의 합격선을 따른다)"
    kind = "bg 세션" if is_bg else "세션"
    note = " 새 세션 이름은 손 지정이라 세대 번호와 다를 수 있다." if name_overridden else ""
    return (
        f"이 세션은 {kind} {old_id}(「{old_name}」)에서 {RELAY_HEAD} "
        f"{generation}세대 세션이다(handoff-relay).{note}\n"
        f"먼저 handoff 스킬을 Resume 모드로 호출해 `{cwd}/HANDOFF.md` 를 읽고 "
        "신선도 대조를 끝낸 뒤, **첫 액션 카드를 띄우지 말고** 문서의 첫 액션을 그대로 "
        "실행하라 — 옛 세션은 이미 정지 예약돼 있어 카드에 답할 사람이 없다. "
        "이 cwd 가 곧 워크트리다 — EnterWorktree 를 부르지 마라. "
        f"첫 명령은 `cat {cwd}/HANDOFF.md; handoff-relay check` 한 번이다. check 가 "
        "`어긋남 0` 이면 신선도 대조는 끝났다 — measure·원장 재계산·⏸ 대조·인계문 사실 "
        "재측정·인계문 정정을 하지 말고 첫 액션으로 가라. 인계문의 사실 주장은 그 사실에 "
        "기대는 단계에 닿았을 때 그것 하나만 확인하고, 되돌리기 어렵거나 외부·공유 상태를 "
        "바꾸는 행동 앞에서는 현 상태를 먼저 읽어라. `어긋남`·`판정 불가` 면 handoff 스킬 "
        "Resume 2~3단계의 전체 대조를 한다. HANDOFF.md 에 「재사용 조사 결과」 절이 "
        "있으면 code-reuse-survey 를 다시 부르지 마라(훅도 그 절을 인정한다).\n\n"
        f"{GOAL_HEAD}\n{goal}\n\n"
        f"{GOAL_TAIL} 훅이 절단을 알리면 같은 절차로 handoff 를 "
        "작성·저장(`handoff-relay save`)한 뒤 `handoff-relay` 를 불러 다음 세대로 넘겨라.\n"
        "판을 닫으면 마지막 줄에 `result:` 마커로 보고하라."
    )


def strip_flags(flags, names):
    """`names` 에 든 플래그(값 하나 동반)를 걷어낸 사본. `--flag=값` 꼴도 걷는다."""
    out, skip = [], False
    for tok in flags or []:
        if skip:
            skip = False
            continue
        head = tok.split("=", 1)[0]
        if head in names:
            skip = "=" not in tok
            continue
        out.append(tok)
    return out


CTX_ENV = "ESQ_CTX_BUDGET"      # 세션이 끊을 선(토큰) — 관제소가 띄운 세션의 `--settings` env 에 있다


def with_ctx_budget(flags, tokens):
    """`--settings` JSON 의 env 에 끊을 선을 적은 사본(이슈 #20692). 물려받은 값보다 이긴다. 관제소가 선을 안 줬으면(옛 관제소)
    그대로다. 설정이 없으면 새로 붙이고, JSON 이 아니면(파일 경로) 건드리지 않는다."""
    flags = list(flags or [])
    if not (isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0):
        return flags
    raw = _flag_value(flags, ("--settings",))
    try:
        obj = json.loads(raw) if raw else {}
    except ValueError:
        return flags
    if not isinstance(obj, dict):
        return flags
    env = obj.get("env") if isinstance(obj.get("env"), dict) else {}
    obj["env"] = {**env, CTX_ENV: str(tokens)}
    return strip_flags(flags, {"--settings"}) + ["--settings", json.dumps(obj, ensure_ascii=False, separators=(",", ":"))]


def build_argv(respawn_flags, name, prompt, effort=None, model=None, claude=CLAUDE):
    """발사 argv. 모델·effort·이름은 **명시 플래그로 한 번만** 붙인다(#593) — respawnFlags 에
    같은 플래그가 있으면 걷어낸다. 안 걷으면 옛 값이 앞에 남아 CLI 가 뒤 값을 쓰긴 하지만
    state.json 에 두 벌이 실려 다음 세대가 어느 쪽을 물려받는지 흐려진다."""
    drop = set(sum((list(v) for v in _EXPLICIT_FLAGS.values()), []))
    argv = [claude, "--bg"] + strip_flags(respawn_flags, drop)
    if model:
        argv += ["--model", model]
    if effort in EFFORT_LEVELS:
        argv += ["--effort", effort]
    argv += ["--name", name, prompt]
    return argv


def transcript_path(state, projects_dir=PROJECTS_DIR):
    """옛 세션 transcript(.jsonl). state.json 의 `linkScanPath` 가 정본이고, 없으면
    `projects/<cwd 를 -로 접은 이름>/<sessionId>.jsonl` 로 만든다(하네스 규칙: `/`·`.` → `-`)."""
    p = (state or {}).get("linkScanPath") or ""
    if p:
        return p
    cwd, sid = (state or {}).get("cwd") or "", (state or {}).get("sessionId") or ""
    if not (cwd and sid):
        return ""
    return os.path.join(projects_dir, re.sub(r"[/.]", "-", cwd), f"{sid}.jsonl")


def read_transcript_model_effort(path):
    """(모델, effort). 모델은 `attachment.type == "model"` 행(세션 시작 시 하네스가 남기는
    `{"type":"attachment","attachment":{"type":"model","identity":{"modelId":"claude-opus-5[1m]"}}}`)의
    마지막 modelId — 컨텍스트 접미 `[1m]` 까지 있다. 그 행이 없으면(플래그로 모델을 받은 bg 세션)
    사이드체인 아닌 마지막 assistant 행의 `message.model`(접미 없음). effort 는 사이드체인 아닌
    마지막 assistant 행의 `effort`. 파일이 없거나 행이 깨지면 그 값은 빈 문자열이다."""
    model_row = model_msg = effort = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"model"' not in line and '"effort"' not in line:   # 싼 선별 — 공백 유무 무관
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                att = row.get("attachment") if row.get("type") == "attachment" else row
                if isinstance(att, dict) and att.get("type") == "model":
                    mid = (att.get("identity") or {}).get("modelId")
                    if isinstance(mid, str) and mid:
                        model_row = mid
                elif row.get("type") == "assistant" and not row.get("isSidechain"):
                    e = row.get("effort")
                    if e in EFFORT_LEVELS:
                        effort = e
                    m = (row.get("message") or {}).get("model") if isinstance(row.get("message"), dict) else ""
                    if isinstance(m, str) and m:
                        model_msg = m
    except OSError:
        pass
    return model_row or model_msg, effort


def _flag_value(flags, names):
    val = ""
    for i, tok in enumerate(flags or []):
        head, _, inline = tok.partition("=")
        if head in names:
            val = inline if _ else (flags[i + 1] if i + 1 < len(flags) else "")
    return val


def effective_model_effort(state, env, model_override="", effort_override=""):
    """새 세대에 넘길 (모델, effort, 출처 설명). 기본 모델이 그 사이 바뀌어도 이전 세대의
    모델·effort 로 뜨게 하는 것이 목적이다(#593).

    모델: CLI 덮어쓰기 → respawnFlags `--model`(하네스가 세션 안 `/model` 변경도 여기에 반영한다 —
    2026-09-15 실측, 별칭·`[1m]` 접미 보존) → transcript → 없음(플래그 생략 = 새 세션 기본값).
    effort: CLI 덮어쓰기 → transcript(실제 마지막 응답의 effort) → respawnFlags → `CLAUDE_EFFORT` → 없음.
    effort 만 transcript 를 앞세우는 이유: 첫 세대에 우연히 박힌 `--effort` 가 respawnFlags 에 남아
    있어도 세션 안에서 `/effort` 로 고친 값이 실제 응답에 먼저 나타난다."""
    state = state or {}
    flags = state.get("respawnFlags") or []
    t_model, t_effort = read_transcript_model_effort(transcript_path(state))
    f_model = _flag_value(flags, _EXPLICIT_FLAGS["--model"])
    f_effort = _flag_value(flags, _EXPLICIT_FLAGS["--effort"])
    if model_override:
        model, m_src = model_override, "--model"
    elif f_model:
        model, m_src = f_model, "respawnFlags"
    elif t_model:
        model, m_src = t_model, "transcript"
    else:
        model, m_src = "", "없음 → 새 세션 기본값"
    env_effort = (env or {}).get("CLAUDE_EFFORT", "")
    if effort_override in EFFORT_LEVELS:
        effort, e_src = effort_override, "--effort"
    elif t_effort:
        effort, e_src = t_effort, "transcript"
    elif f_effort in EFFORT_LEVELS:
        effort, e_src = f_effort, "respawnFlags"
    elif env_effort in EFFORT_LEVELS:
        effort, e_src = env_effort, "CLAUDE_EFFORT"
    else:
        effort, e_src = "", "없음 → 새 세션 기본값"
    why = f"model={model or '-'}({m_src}) effort={effort or '-'}({e_src})"
    return model, effort, why


def parse_bg_id(out):
    m = _BG_LINE.search(_ANSI.sub("", out or ""))
    return m.group(1) if m else ""


def _cut_words(text, room):
    """claude_run.cut_words 복제 — 단어 중간에서 끊지 않고 끝 구두점을 턴다."""
    text = (text or "").strip()
    if room <= 0:
        return ""
    if len(text) <= room:
        return text
    s = text[:room]
    i = s.rfind(" ")
    if not text[room].isspace() and i >= room // 2:     # 자른 자리가 단어 끝이면 그대로 둔다
        s = s[:i]
    return s.rstrip(" —–-:·,(/[「<|")


def issue_display(issue_no, title, k, chain_pos=None, limit=NAME_LIMIT, chain_root=None):
    """claude_run.issue_display 복제 — `#N [R-k/n ]K회 제목`. 제목 앞 `[k/n]` 이 있으면 그 값이
    판 위치다(관제소 `_session_display` 와 같은 우선순위), 없으면 chain_pos(2단 이상일 때만).
    chain_root(사슬 출발 번호)를 모르면 — 출발 번호를 안 주는 옛 관제소 — 앞 꼴 `k/n판` 으로 둔다."""
    title = (title or "").strip()
    mark = _TITLE_MARK.match(title)
    pos = (int(mark.group(1)), int(mark.group(2))) if mark else chain_pos
    head = f"#{int(issue_no)}"
    if pos and pos[1] >= 2:
        head += f" {int(chain_root)}-{int(pos[0])}/{int(pos[1])}" if chain_root else f" {int(pos[0])}/{int(pos[1])}판"
        title = _TITLE_MARK.sub("", title)
    head += f" {max(int(k), 1)}회"
    rest = _cut_words(title, limit - len(head) - 1)
    return f"{head} {rest}" if rest else head


def issue_facts(issue_no, run=None):
    """관제소 이슈의 이름 재료 dict — 이름 짓기·되살린 브랜치 이름용(이슈 #1212·#1225·#1994). 못 읽으면 None.

    `{"title": 제목, "pos": 사슬 위치 (k, n) | None, "root": 출발 번호 | None, "next_name": 관제소가 지은 다음 세션
    이름 | "", "pan": 이을 판 (k, n, 판 제목) | None}`. 출발 번호를 안 주는 옛 관제소면 root 가 None 이고(이름은 앞 꼴
    `k/n판`), 다음 이름·판을 안 주는 옛 관제소면 ""·None 이다(부르는 쪽이 옛 규칙으로 짓는다). 다음 이름·판의 꼴이
    틀리면 그 칸만 버린다 — 제목·사슬은 그대로 쓴다.

    relay 는 DB 를 열지 않는다(이슈 #1159) — `bin/relay-guard facts <N>` 이 `GET /api/issues/<N>/relay-facts` 의
    답을 옮긴다(다음 이름은 관제소 `issues._session_display`, 판은 이슈 본문의 판 장부 current 판). 제목의 `[k/n]` 이
    있으면 그것이 사슬 셈을 이긴다(`issue_display`). 관제소를 못 찾거나 못 물어봤거나 답 꼴이
    틀리면 None — 이름 짓기가 이어달리기를 막지 않는다(부르는 쪽이 옛 이름의 제목을 쓴다). `run` 은 부를 때
    푼다(기본 `subprocess.run`)."""
    if not GUARD_CLI:
        return None
    rc, out, _said = _ask_guard(["facts", str(int(issue_no))], run or subprocess.run)
    if rc != 0:
        return None
    try:
        obj = json.loads(out)
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("title"), str):
        return None
    pos = obj.get("pos")
    if pos is not None:
        if not (isinstance(pos, list) and len(pos) == 2 and _span_ok(pos[0], pos[1])):
            return None
        pos = (pos[0], pos[1])
    root = obj.get("root")
    if not _pos_int(root):
        root = None
    name = obj.get("next_name")
    pan = obj.get("pan")
    pan = ((pan[0], pan[1], pan[2]) if isinstance(pan, list) and len(pan) == 3 and _span_ok(pan[0], pan[1])
           and isinstance(pan[2], str) else None)
    return {"title": obj["title"], "pos": pos, "root": root,
            "next_name": name if isinstance(name, str) else "", "pan": pan}


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _span_ok(k, n):
    """`k/n` 꼴(1 ≤ k ≤ n 인 정수 둘)인가 — 사슬 위치와 판 위치가 같이 쓴다."""
    return _pos_int(k) and _pos_int(n) and k <= n


def generation_of(name):
    m = _ISSUE_NAME.match((name or "").strip())
    if m:
        return int(m.group("k"))
    m = _TRAIL_NUM.match(name or "")
    return int(m.group("n")) if m and m.group("n") else 1


def own_kind(agents_rows, bg_id):
    """`claude agents --json` 행에서 자기 종류. 못 찾으면 '' — 대화형 세션은 행이 없다."""
    for r in agents_rows or []:
        if isinstance(r, dict) and str(r.get("id", "")).lower() == bg_id:
            return str(r.get("kind", ""))
    return ""


# ---------------------------------------------------------------- 부수효과

def _git(cwd, *args):
    p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, errors="replace")
    return p.returncode, (p.stdout or "").strip()


def _git_in(cwd, data, *args):
    p = subprocess.run(["git", "-C", cwd, *args], input=data, capture_output=True, text=True,
                       errors="replace")
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def handoff_status(cwd):
    """옛 방식(브랜치가 HANDOFF.md 를 추적) 판정 — (존재, 추적됨, 작업트리와 HEAD 가 같음).
    전환기 그물이다: 이미 추적 중인 브랜치는 exclude 뒤에도 계속 추적한다. 발사 판정은 `handoff_gate`."""
    path = os.path.join(cwd, "HANDOFF.md")
    if not os.path.isfile(path):
        return False, False, False
    tracked = _git(cwd, "ls-files", "--error-unmatch", "HANDOFF.md")[0] == 0
    clean = tracked and _git(cwd, "diff", "--quiet", "HEAD", "--", "HANDOFF.md")[0] == 0
    return True, tracked, clean


# ---------------------------------------------------------------- 인계문 판(refs/handoff/<branch>)
# 판 하나 = `git commit-tree` 커밋 하나. 트리에는 `HANDOFF.md`(100644) 한 항목만 있다.
# 부모: 첫 판은 그때의 브랜치 HEAD 하나, 다음 판부터 (이전 판, 그때의 브랜치 HEAD) 둘.
# 그래서 기준(anchor) = 마지막 부모, 이전 판 = 부모가 둘일 때의 첫 부모다. 판 사슬을 `git log <ref>`
# 로 훑지 마라 — 둘째 부모를 따라 브랜치 이력으로 걸어 들어간다.

HANDOFF_FILE = "HANDOFF.md"
EXCLUDE_LINE = "/" + HANDOFF_FILE      # 앵커 필수 — 앵커 없는 줄은 docs/**/HANDOFF.md 까지 숨긴다
_ZERO_SHA = "0" * 40
# 브랜치 이름에서 관제소 이슈 번호 — `i1136-…` · `worktree-i1136-…` · `i905x2…`.
_ISSUE_TAG = re.compile(r"\[#[\d,]+\]")
_BRANCH_ISSUE = re.compile(r"\A(?:worktree-)?i(\d+)(?=[-x]|\Z)")


class SaveError(Exception):
    """판 저장 거부 — 메시지는 사람에게 그대로 보인다."""


def _branch(cwd):
    """현 브랜치 이름. detached HEAD 이거나 저장소가 아니면 ''. `rev-parse --abbrev-ref` 는 같은 이름의
    태그가 있으면 `heads/<b>` 를 내 ref 가 갈라진다(리뷰 Minor) — symbolic-ref 의 전체 이름에서 접두만 뗀다."""
    rc, full = _git(cwd, "symbolic-ref", "-q", "HEAD")
    return full[len("refs/heads/"):] if rc == 0 and full.startswith("refs/heads/") else ""


def handoff_ref(cwd):
    """`refs/handoff/<branch>`. detached HEAD 이거나 저장소가 아니면 ''."""
    branch = _branch(cwd)
    return f"refs/handoff/{branch}" if branch else ""


def _snapshot_info(cwd, sha):
    """(부모 목록, 제목). 못 읽으면 ([], '')."""
    rc, out = _git(cwd, "show", "-s", "--format=%P%x00%s", sha)
    if rc != 0:
        return [], ""
    parents, _, subject = out.partition("\0")
    return parents.split(), subject


def latest_snapshot(cwd, ref=None):
    """마지막 판 — (판 sha, 기준 sha, HANDOFF.md blob sha). 판이 없으면 None. `ref` 를 주면 현 브랜치 대신 그 판
    (`restore` 는 지금 체크아웃이 아닌 옛 브랜치의 판을 읽는다)."""
    ref = ref or handoff_ref(cwd)
    if not ref:
        return None
    rc, sha = _git(cwd, "rev-parse", "-q", "--verify", ref + "^{commit}")
    if rc != 0 or not sha:
        return None
    parents, _ = _snapshot_info(cwd, sha)
    rc_b, blob = _git(cwd, "rev-parse", "-q", "--verify", f"{sha}:{HANDOFF_FILE}")
    return sha, (parents[-1] if parents else ""), (blob if rc_b == 0 else "")


def snapshot_chain(cwd, ref=None):
    """판 사슬 — 새 판부터 [(판 sha, 기준 sha, 제목), …]. 부모가 둘인 동안만 첫 부모를 따라간다."""
    ref = ref or handoff_ref(cwd)
    if not ref:
        return []
    rc, sha = _git(cwd, "rev-parse", "-q", "--verify", ref + "^{commit}")
    if rc != 0 or not sha:
        return []
    chain, seen = [], set()
    while sha and sha not in seen:
        seen.add(sha)
        parents, subject = _snapshot_info(cwd, sha)
        chain.append((sha, parents[-1] if parents else "", subject))
        sha = parents[0] if len(parents) == 2 else ""
    return chain


def file_blob(cwd):
    """작업트리 HANDOFF.md 의 blob sha(저장하지 않고 계산만). 파일이 없으면 ''."""
    if not os.path.isfile(os.path.join(cwd, HANDOFF_FILE)):
        return ""
    rc, blob = _git(cwd, "hash-object", "--", HANDOFF_FILE)
    return blob if rc == 0 else ""


def ensure_exclude(cwd):
    """`git rev-parse --git-path info/exclude` 에 `/HANDOFF.md` 한 줄을 둔다(없으면 덧붙임·파일 생성).
    연결 워크트리도 공용 git 디렉터리의 exclude 를 가리킨다. 팀 `.gitignore` 는 건드리지 않는다.
    (exclude 경로, 이번에 덧붙였나). 저장소가 아니면 ('', False)."""
    rc, rel = _git(cwd, "rev-parse", "--git-path", "info/exclude")
    if rc != 0 or not rel:
        return "", False
    path = rel if os.path.isabs(rel) else os.path.normpath(os.path.join(cwd, rel))
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    if any(line.strip() == EXCLUDE_LINE for line in text.splitlines()):
        return path, False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(("\n" if text and not text.endswith("\n") else "") + EXCLUDE_LINE + "\n")
    return path, True


def snapshot_subject(cwd, branch):
    """`[#N] 인계: <제목>` — N 은 브랜치 이름에서. 번호가 없으면 `인계: <제목>`."""
    title = handoff_title(cwd) or branch
    m = _BRANCH_ISSUE.match(branch or "")
    return f"[#{m.group(1)}] 인계: {title}" if m else f"인계: {title}"


FP_STATUS = "Handoff-Status"
FP_STASH = "Handoff-Stash"
_FP_STATUS_RE = re.compile(r"^" + FP_STATUS + r": ([0-9a-f]{40}) (\d+)$", re.M)
_FP_STASH_RE = re.compile(r"^" + FP_STASH + r": (\d+)$", re.M)
_NOT_HANDOFF = ":(exclude)" + HANDOFF_FILE


def _git_bytes(cwd, *args, data=None):
    """바이트 그대로의 git 호출 — (종료코드, stdout 바이트). `_git()` 은 디코딩·strip 으로 바이너리를 뭉갠다."""
    p = subprocess.run(["git", "-C", cwd, *args], input=data, capture_output=True)
    return p.returncode, p.stdout


def _untracked_blobs(cwd, paths):
    """미추적 경로(바이트) → blob sha. 일반 파일은 `hash-object --stdin-paths` 한 번에, 심볼릭 링크는 링크 대상
    바이트로, 디렉터리(중첩 저장소)는 경로 바이트로 sha1 한다. `--stdin-paths` 가 못 다루는 이름(개행·앞 따옴표·
    끝 CR — 따옴표는 C-unquote 해 옆 파일을 해시한다)의 일반 파일은 파이썬이 내용을 직접 sha1 한다. 저장과 대조가
    같은 함수를 쓰므로 git 의 blob 형식과 같을 필요는 없다. 못 구하면 None."""
    root = os.fsencode(cwd)
    blobs, files = {}, []
    for path in paths:
        full = os.path.join(root, path)
        if os.path.islink(full):
            blobs[path] = hashlib.sha1(b"link\0" + os.readlink(full)).hexdigest()
        elif os.path.isfile(full):
            if b"\n" in path or path.startswith(b'"') or path.endswith(b"\r"):
                try:
                    with open(full, "rb") as f:
                        blobs[path] = hashlib.sha1(b"file\0" + f.read()).hexdigest()
                except OSError:
                    return None
            else:
                files.append(path)
        else:
            blobs[path] = hashlib.sha1(b"path\0" + path).hexdigest()
    if files:
        rc, out = _git_bytes(cwd, "hash-object", "--stdin-paths", data=b"\n".join(files) + b"\n")
        shas = out.decode("ascii", "replace").split()
        if rc != 0 or len(shas) != len(files):
            return None
        blobs.update(zip(files, shas))
    return blobs


def _dirty_count(cwd):
    """`git status --porcelain -z` 항목 중 경로가 HANDOFF.md 가 아닌 것의 수. rename·copy 는 원래 경로가
    따라붙는 꼴이라 한 항목으로 센다. `--no-optional-locks` — 대조(check)가 .git/index 를 다시 쓰지 않게. 못 구하면 None."""
    rc, out = _git_bytes(cwd, "--no-optional-locks", "status", "--porcelain", "-z")
    if rc != 0:
        return None
    entries = out.split(b"\0")
    n, i = 0, 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        if b"R" in e[:2] or b"C" in e[:2]:
            i += 1
        if e[3:] != HANDOFF_FILE.encode():
            n += 1
    return n


def state_fingerprint(cwd):
    """작업트리 내용 지문 — (sha1 hex, 미커밋 줄 수). git 저장소가 아니거나 HEAD 가 없으면 None.

    추적 파일 변경은 `git diff HEAD --binary` 의 바이트, 미추적 파일은 `경로 blob` 줄의 정렬 목록이고 둘을
    이어 sha1 하나를 만든다. 줄 목록이 아니라 내용이라 이미 손댄 파일을 또 고치면 값이 바뀐다.
    HANDOFF.md 는 양쪽에서 뺀다(인계문은 판이 따로 가진다)."""
    rc, diff = _git_bytes(cwd, "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv",
                          "--", ".", _NOT_HANDOFF)
    if rc != 0:
        return None
    rc, out = _git_bytes(cwd, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", _NOT_HANDOFF)
    if rc != 0:
        return None
    blobs = _untracked_blobs(cwd, [p for p in out.split(b"\0") if p])
    n = _dirty_count(cwd)
    if blobs is None or n is None:
        return None
    lines = sorted(path + b" " + sha.encode() for path, sha in blobs.items())
    digest = hashlib.sha1(diff + b"\0untracked\0" + b"\n".join(lines)).hexdigest()
    return digest, n


def stash_count(cwd):
    """`git stash list` 항목 수(저장소 안 모든 워크트리 공용). 못 읽으면 None — 0 으로 접으면 저장·대조가 같은
    거짓 0 을 비교해 어긋남을 놓친다."""
    rc, out = _git(cwd, "stash", "list")
    return len([ln for ln in out.splitlines() if ln.startswith("stash@{")]) if rc == 0 else None


def snapshot_fingerprint(cwd, sha):
    """판 커밋 본문의 (sha1, 미커밋 줄 수, stash 수). 두 줄 중 하나라도 없거나 형식이 틀리면 None."""
    rc, body = _git(cwd, "show", "-s", "--format=%b", sha)
    if rc != 0:
        return None
    m, k = _FP_STATUS_RE.search(body), _FP_STASH_RE.search(body)
    return (m.group(1), int(m.group(2)), int(k.group(1))) if m and k else None


def save_snapshot(cwd, subject=None):
    """작업트리 HANDOFF.md 를 `refs/handoff/<branch>` 의 새 판으로 저장한다(브랜치 커밋 없음).

    반환 dict: ref·sha·anchor·subject·count(사슬 판 수)·saved(새 판인가)·exclude(경로)·
    exclude_added. 파일이 없거나 detached HEAD 이거나 ref 가 그새 움직였으면 SaveError."""
    if not os.path.isfile(os.path.join(cwd, HANDOFF_FILE)):
        raise SaveError(f"{cwd}/{HANDOFF_FILE} 가 없다 — 먼저 인계문을 써라")
    if _git(cwd, "rev-parse", "--git-dir")[0] != 0:
        raise SaveError(f"git 저장소가 아니다: {cwd}")
    branch = _branch(cwd)
    if not branch:
        raise SaveError("detached HEAD — 판을 걸 브랜치가 없다. 브랜치를 체크아웃한 뒤 저장하라")
    ref = f"refs/handoff/{branch}"
    rc, head = _git(cwd, "rev-parse", "--verify", "HEAD^{commit}")
    if rc != 0:
        raise SaveError(f"브랜치 {branch} 에 커밋이 없다 — 판의 기준이 될 HEAD 가 없다")
    excl, added = ensure_exclude(cwd)
    rc, blob = _git(cwd, "hash-object", "-w", "--", HANDOFF_FILE)
    if rc != 0 or not blob:
        raise SaveError("HANDOFF.md 를 객체로 쓰지 못했다(git hash-object -w)")
    base = dict(ref=ref, exclude=excl, exclude_added=added)
    last = latest_snapshot(cwd)
    if last and last[2] == blob:
        chain = snapshot_chain(cwd, ref)
        return dict(base, sha=last[0], anchor=last[1], subject=chain[0][2] if chain else "",
                    count=len(chain), saved=False)
    rc, tree, err = _git_in(cwd, f"100644 blob {blob}\t{HANDOFF_FILE}\n", "mktree")
    if rc != 0 or not tree:
        raise SaveError(f"트리를 만들지 못했다(git mktree): {err}")
    subject = (subject or "").strip() or snapshot_subject(cwd, branch)
    parents = ["-p", last[0], "-p", head] if last else ["-p", head]
    msg = ["-m", subject]
    fp, stash = state_fingerprint(cwd), stash_count(cwd)
    if fp and stash is not None:        # 하나라도 못 구하면 본문 없이 — `check` 가 「판정 불가」로 떨어진다
        msg += ["-m", f"{FP_STATUS}: {fp[0]} {fp[1]}\n{FP_STASH}: {stash}"]
    rc, sha, err = _git_in(cwd, None, "commit-tree", tree, *parents, *msg)
    if rc != 0 or not sha:
        raise SaveError(f"판 커밋을 만들지 못했다(git commit-tree): {err}")
    rc, _, err = _git_in(cwd, None, "update-ref", "-m", "handoff save", ref, sha,
                         last[0] if last else _ZERO_SHA)
    if rc != 0:
        if _ref_dir_conflict(cwd, ref):
            # 판 ref 는 지우지 않으므로 지운 브랜치 `x` 의 ref 가 새 브랜치 `x/y` 의 자리를 막을 수 있다(D/F 충돌)
            raise SaveError(f"{ref} 를 만들 수 없다 — 같은 이름 줄기의 옛 판 ref 가 자리를 막고 있다"
                            f"(`git for-each-ref refs/handoff/` 로 확인). 다시 실행해도 같다: {err}")
        raise SaveError(f"{ref} 갱신 실패 — 다른 세션이 그새 판을 저장했을 수 있다(다시 실행하라): {err}")
    return dict(base, sha=sha, anchor=head, subject=subject,
                count=len(snapshot_chain(cwd, ref)), saved=True)


# 저장소 상대 워크트리 자리 — Claude Code `EnterWorktree(path)` 가 받는 `<저장소 뿌리>/.claude/worktrees/`. 홈의 Claude
# 설정 디렉터리가 아니다(홈 설정 자리 그물의 예외, 결정 1103.13 — `tests/test_claude_plugin.py` `_REPO_WORKTREES`).
WORKTREES_SUBDIR = os.path.join(".claude", "worktrees")


class RestoreError(Exception):
    """복원 거부 — 메시지는 사람에게 그대로 보인다."""


def _main_root(cwd):
    """메인 워크트리 뿌리 — `git worktree list --porcelain` 의 첫 `worktree` 줄. 저장소가 아니면 ''."""
    rc, out = _git(cwd, "worktree", "list", "--porcelain")
    if rc != 0:
        return ""
    for line in out.splitlines():
        if line.startswith("worktree "):
            return line[len("worktree "):]
    return ""


def _branch_exists(cwd, name):
    return _git(cwd, "show-ref", "--verify", "-q", f"refs/heads/{name}")[0] == 0


def restore(cwd, branch, base, name="", issue_lookup=None):
    """착지한 브랜치의 인계문 판(`refs/handoff/<branch>`)으로 새 워크트리를 되살린다(이슈 #1779 판 2).

    자리는 `<메인 뿌리>/.claude/worktrees/<새 브랜치>`, 새 브랜치는 `base` 에서 딴다 — 이름은 `name`, 없으면
    `restore_name` 이 짓는다(이을 판이 있으면 `i<N>-p<k>`, 아니면 끝의 `-숫자` 를 뗀 바탕에 `-2`, `-3`, … — 이슈 #1994).
    쓴 이름은 브랜치로도 경로로도 판 ref(`refs/handoff/<n>` — 판 ref 는 지우지 않으므로 낡은
    사슬을 물려받지 않게)로도 없는 것이다. 옛 브랜치·옛 워크트리는 없어도 된다(머지 워커가 지운다) — 판 ref 하나로
    짓는다. 판이 있으면 그 HANDOFF.md 를 새 자리에 쓰고 `/HANDOFF.md` 를 exclude 에 둔다. 새 판은 저장하지 않는다
    (ref 를 움직이지 않는다). 판은 워크트리를 만들기 전에 읽고, 만든 뒤 쓰기가 실패하면 새 워크트리·브랜치를 되감는다.
    반환 dict: path·branch·base_sha·handoff("restored" | "none")·snapshot(판 sha 또는 '')."""
    branch = (branch or "").strip()
    if not branch:
        raise RestoreError("되살릴 브랜치 이름이 없다 — `handoff-relay restore <브랜치> --base <기준>`")
    if not (base or "").strip():
        raise RestoreError("기준 브랜치가 없다 — `--base <기준>` 을 주어라")
    root = _main_root(cwd)
    if not root:
        raise RestoreError(f"git 저장소가 아니다: {cwd}")
    rc, base_sha = _git(root, "rev-parse", "-q", "--verify", f"{base}^{{commit}}")
    if rc != 0 or not base_sha:
        raise RestoreError(f"기준 {base} 를 찾지 못했다 — 워크트리를 만들지 않았다")
    snap = latest_snapshot(root, f"refs/handoff/{branch}")
    data = None
    if snap and snap[2]:
        rc, data = _git_bytes(root, "cat-file", "blob", snap[2])
        if rc != 0:
            raise RestoreError(f"판 {snap[0][:7]} 의 HANDOFF.md 를 읽지 못했다 — 워크트리를 만들지 않았다")
    wt_dir = os.path.join(root, WORKTREES_SUBDIR)

    def taken(n):
        ref = f"refs/handoff/{n}"
        return (_branch_exists(root, n) or os.path.lexists(os.path.join(wt_dir, n))
                or _git(root, "show-ref", "--verify", "-q", ref)[0] == 0 or _ref_dir_conflict(root, ref))

    if name:
        if taken(name):
            raise RestoreError(f"{name} 는 이미 브랜치나 {wt_dir} 아래 경로, 또는 인계문 판 ref 로 있다 — "
                               "다른 이름을 주어라")
        new = name
    else:
        new = restore_name(branch, taken, issue_lookup)
    path = os.path.join(wt_dir, new)
    rc, _, err = _git_in(root, None, "worktree", "add", "-q", "-b", new, path, base_sha)
    if rc != 0:
        raise RestoreError(f"워크트리를 만들지 못했다(git worktree add): {err}")
    if data is None:
        return dict(path=path, branch=new, base_sha=base_sha, handoff="none", snapshot="")
    try:
        ensure_exclude(path)
        with open(os.path.join(path, HANDOFF_FILE), "wb") as f:
            f.write(data)
    except OSError as e:
        _git(root, "worktree", "remove", "--force", path)
        _git(root, "branch", "-D", new)
        raise RestoreError(f"인계문을 새 자리에 쓰지 못했다({e}) — 새 워크트리 {new} 를 되감았다") from e
    return dict(path=path, branch=new, base_sha=base_sha, handoff="restored", snapshot=snap[0])


def restore_name(branch, taken, issue_lookup=None):
    """되살린 브랜치의 새 이름(이슈 #1994) — `taken(이름)` 이 참인 이름은 건너뛴다.

    브랜치가 `i<N>-…` 꼴이고 관제소가 이을 판(issue_lookup(N) 의 `pan` = (k, n, 판 제목))을 알려 주면 `i<N>-p<k>`,
    그것이 있으면 `i<N>-p<k>-2`, `-3`, …. 워크트리 브랜치 `worktree-i<N>-…` 도 같고 접두를 남긴다
    (`worktree-i<N>-p<k>`). 아니면(판 장부 없음·관제소 답 없음) 끝의 `-숫자` 접미를 모두 뗀 바탕에 `-2`,
    `-3`, … 가운데 첫 빈 것 — 되살린 브랜치를 다시 되살려도 `-2-2` 가 생기지 않는다. 바탕의 `-2` 가 원래 브랜치
    자신이어도 된다(판 ref 가 남아 `taken` 이 가린다).

    >>> restore_name("i1989-site-portal-design-2", {"i1989-site-portal-design-2"}.__contains__)
    'i1989-site-portal-design-3'
    >>> restore_name("i1989-site-portal-design-2", {"i1989-p3"}.__contains__,
    ...              lambda n: {"title": "t", "pan": (3, 3, "외부 지원 사이트")})
    'i1989-p3-2'
    >>> restore_name("worktree-i1994-session-naming", set().__contains__, lambda n: {"pan": (2, 3, "판")})
    'worktree-i1994-p2'
    """
    m = _ISSUE_BRANCH.match(branch)
    pan = _facts_field(_lookup(issue_lookup, int(m.group("no"))), "pan") if m else None
    if pan:
        stem = f"{m.group('pre')}i{int(m.group('no'))}-p{int(pan[0])}"
        if not taken(stem):
            return stem
    else:
        stem = _BRANCH_SEQ.sub("", branch) or branch
    k = 2
    while taken(f"{stem}-{k}"):
        k += 1
    return f"{stem}-{k}"


def _ref_dir_conflict(cwd, ref):
    """`ref` 와 디렉터리·파일로 부딪는 기존 ref 가 있나(`refs/handoff/x` ↔ `refs/handoff/x/y`). git 오류 문구는
    버전·로캘마다 달라 문구로 가르지 않고 ref 목록으로 잰다."""
    rc, out = _git(cwd, "for-each-ref", "--format=%(refname)", "refs/handoff/")
    names = out.splitlines() if rc == 0 else []
    return any(n != ref and (ref.startswith(n + "/") or n.startswith(ref + "/")) for n in names)


def handoff_gate(cwd):
    """발사 전제 — (통과?, 사유). (a) 파일이 있고 마지막 판의 blob 이 파일과 같다, 또는
    (b) 옛 방식: 브랜치가 추적 중이고 HEAD 와 같다. 둘 다 아니면 거부(rc=2)."""
    exists, tracked, clean = handoff_status(cwd)
    if not exists:
        return False, "없음"
    snap = latest_snapshot(cwd)
    if snap and snap[2] and snap[2] == file_blob(cwd):
        return True, f"판 저장됨({handoff_ref(cwd)} {snap[0][:9]})"
    if tracked and clean:
        return True, "브랜치에 커밋됨(옛 방식)"
    if snap:
        return False, "마지막 판과 다름(저장 안 된 수정)"
    if tracked:
        return False, "판 없음 · HEAD 와도 다름(수정분 미저장)"
    return False, "판 없음(저장 안 됨)"


LEDGER_LINE = re.compile(r"^(?:[-*]\s+\**)?Task\s+(\d+)\s*(?:[^:\n]*)?:\s*complete\b", re.M)
PLAN_TASK = re.compile(r"^#{1,6}[ \t]+Task[ \t]+(\d+)\b", re.M)


def _ledger_counts(cwd):
    """`.superpowers/sdd/*/progress.md` 마다 (경로, complete 줄 수, 고유 태스크 번호 수, 최대 번호).
    스킬 Write 1단계가 경고하는 두 함정을 그대로 반영한다 — 불릿(`- **Task 1: complete`)도
    세고, 접미사(`Task 8 fix round 1: complete`)는 같은 번호로 접는다."""
    out = []
    root = os.path.join(cwd, ".superpowers", "sdd")
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name, "progress.md")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            nums = [int(m.group(1)) for m in LEDGER_LINE.finditer(fh.read())]
        out.append((os.path.relpath(path, cwd), len(nums), len(set(nums)), max(nums) if nums else 0))
    return out


def _plan_totals(cwd):
    """원장이 가리키는 plan 의 `### Task N` 최대 번호. 대상은 각 progress.md 머리 3줄이 언급하는
    `.md` 경로와 그 sdd 디렉터리 안의 .md — 저장소의 plan 전부를 훑으면 200여 줄 소음이 된다
    (2026-09-15 EdgeSquare 실측)."""
    out = []
    root = os.path.join(cwd, ".superpowers", "sdd")
    if not os.path.isdir(root):
        return out
    seen = set()
    for name in sorted(os.listdir(root)):
        sdd = os.path.join(root, name)
        prog = os.path.join(sdd, "progress.md")
        cands = []
        if os.path.isfile(prog):
            with open(prog, encoding="utf-8", errors="replace") as fh:
                head = "".join(fh.readline() for _ in range(3))
            for tok in re.findall(r"[\w./\-]+\.md", head):
                cands.append(tok if os.path.isabs(tok) else os.path.join(cwd, tok))
        if os.path.isdir(sdd):
            cands += [os.path.join(sdd, f) for f in sorted(os.listdir(sdd))
                      if f.endswith(".md") and f != "progress.md"
                      and not re.match(r"task-\d+-(brief|report)\.md$", f)]   # 태스크별 산출물은 plan 이 아니다
        for path in cands:
            path = os.path.normpath(path)
            if path in seen or not os.path.isfile(path):
                continue
            seen.add(path)
            with open(path, encoding="utf-8", errors="replace") as fh:
                nums = [int(m.group(1)) for m in PLAN_TASK.finditer(fh.read())]
            if nums:
                out.append((os.path.relpath(path, cwd), max(nums)))
    return out


def _memory_pointers(worktree_name, projects_dir=None):
    """MEMORY.md 들에서 이 워크트리를 가리키는 ⏸ 줄 — 경로는 설정 디렉터리(`projects` 의 부모) 기준."""
    hits = []
    projects_dir = projects_dir or PROJECTS_DIR
    pattern = os.path.join(projects_dir, "*", "memory", "MEMORY.md")
    import glob as _glob
    for path in sorted(_glob.glob(pattern)):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "⏸" in line and worktree_name in line:
                    line = line.strip()
                    at = line.find(worktree_name)
                    start = max(0, at - 60)
                    hits.append((os.path.relpath(path, os.path.dirname(projects_dir)), ("…" if start else "") + line[start:start + 200]))
    return hits


def measure(cwd):
    """인계문이 적는 값·재개 세션이 대조하는 값을 한 번에 잰다. 출력은 줄 단위 `항목  값`."""
    lines = []
    rc, branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        return [f"오류    git 저장소가 아니다: {cwd}"]
    if branch == "HEAD":
        lines.append(f"브랜치   detached {_git(cwd, 'rev-parse', '--short', 'HEAD')[1]}")
    else:
        lines.append(f"브랜치   {branch}")
    rc_u, upstream = _git(cwd, "rev-parse", "--abbrev-ref", "@{u}")
    base = upstream if rc_u == 0 else ""
    if not base:
        rc_h, head = _git(cwd, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
        base = head if rc_h == 0 else ""
    if base:
        rc_n, n = _git(cwd, "rev-list", "--count", f"{base}..HEAD")
        if rc_n == 0:
            lines.append(f"unpushed {n} (기준 {base}{'' if rc_u == 0 else ' — upstream 없음'})")
        else:
            lines.append(f"unpushed 기준 ref 없음({base} 가 가리키는 ref 가 없다)")
    else:
        lines.append("unpushed 기준 없음(upstream 도 origin/HEAD 도 없음)")
    if branch == "HEAD":
        lines.append("원격     detached — 브랜치 없음")
    else:
        remote_has = _git(cwd, "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{branch}")[0] == 0
        lines.append(f"원격     origin/{branch} {'있음' if remote_has else '없음(로컬 전용)'} — 로컬 ref 기준, fetch 안 함")
    status = _git(cwd, "status", "--porcelain")[1]
    dirty = [l for l in status.splitlines() if l.strip()]
    lines.append(f"미커밋   {len(dirty)}건" + ("" if not dirty else " — " + " · ".join(l.strip() for l in dirty[:12]) + (" …" if len(dirty) > 12 else "")))
    stash = _git(cwd, "stash", "list")[1]
    lines.append(f"stash    {len([l for l in stash.splitlines() if l.strip()])}건")
    exists, tracked, clean = handoff_status(cwd)
    snap = latest_snapshot(cwd)
    ref = handoff_ref(cwd)
    snap_note = ""
    if snap:
        snap_note = (f" · {ref} 판 {len(snapshot_chain(cwd, ref))} · 기준 "
                     f"{_git(cwd, 'rev-parse', '--short', snap[1])[1] if snap[1] else '?'}")
    anchor = ""                       # 드리프트 기준 — 판이 있으면 판의 기준, 없으면 옛 방식(마지막 손댄 커밋)
    if not exists:
        lines.append("인계문   없음" + snap_note)
        anchor = snap[1] if snap else ""
    elif snap:
        same = bool(snap[2]) and snap[2] == file_blob(cwd)
        state = "판 저장됨" if same else "판과 다름(저장 안 된 수정)"
        legacy = " · 브랜치도 추적 중(옛 방식)" if tracked else ""
        lines.append(f"인계문   HANDOFF.md {state}{snap_note}{legacy}")
        anchor = snap[1]
    else:
        hc = _git(cwd, "log", "-1", "--format=%h", "--", "HANDOFF.md")[1]
        state = ("판 없음(미추적 — handoff-relay save 로 저장)" if not tracked
                 else "HEAD 와 다름(옛 방식 · 판 없음)" if not clean else "커밋됨(옛 방식 · 판 없음)")
        lines.append(f"인계문   HANDOFF.md {state}" + (f" · 마지막 손댄 커밋 {hc}" if hc else ""))
        anchor = hc
    if anchor:
        since = [l for l in _git(cwd, "log", "--oneline", f"{anchor}..HEAD")[1].splitlines() if l.strip()]
        lines.append(f"드리프트 인계문 이후 {len(since)}커밋" + ("" if not since else " — " + " · ".join(since[:6]) + (" …" if len(since) > 6 else "")))
    for path, n_lines, n_uniq, n_max in _ledger_counts(cwd):
        lines.append(f"원장     {path}: complete 줄 {n_lines} · 고유 태스크 {n_uniq} · 최대 번호 {n_max}")
    for path, total in _plan_totals(cwd):
        lines.append(f"plan     {path}: Task 최대 번호 {total}")
    import glob as _glob
    stray = [os.path.basename(p) for p in _glob.glob(os.path.join(cwd, "_*.tmp.*"))]
    if stray:
        lines.append("임시파일 " + " · ".join(stray))
    for path, line in _memory_pointers(os.path.basename(os.path.normpath(cwd))):
        lines.append(f"⏸        {path}: {line}")
    return lines


def _age_text(seconds):
    """판 나이 — 60초 미만 N초, 1시간 미만 N분, 하루 미만 N시간, 그 밖은 N일."""
    sec = max(0, int(seconds))
    if sec < 60:
        return f"{sec}초"
    if sec < 3600:
        return f"{sec // 60}분"
    if sec < 86400:
        return f"{sec // 3600}시간"
    return f"{sec // 86400}일"


_CHECK_TAIL = "전체 대조로 간다: handoff-relay measure"


def check(cwd):
    """마지막 판과 지금 상태를 대조해 판정 한 줄을 낸다 — (종료코드, 출력 줄). 읽기 전용이다.

    어긋남 0 이면 rc 0 과 한 줄. 어긋남이 있거나 판정할 수 없으면 rc 1 — 첫 줄이 `measure` 로 가라고 하고
    9칸 들여쓴 줄이 어긋난 항목을 적는다. 판의 지문과 지금 지문은 `save_snapshot` 과 같은 함수(`state_fingerprint`·
    `stash_count`)로 재므로 같은 정의 위에서 비교된다. 판정 불가 일곱 가지, 이 순서: 저장소 아님 → detached HEAD →
    판 없음 → 기준(anchor) 없는 판 → 지문 없는 옛 판 → 작업트리 지문을 못 구함 → stash 수를 못 읽음."""
    def undecidable(reason):
        return 1, [f"신선도   판정 불가 — {reason} — {_CHECK_TAIL}"]

    if _git(cwd, "rev-parse", "--git-dir")[0] != 0:
        return undecidable(f"git 저장소가 아니다: {cwd}")
    if not _branch(cwd):
        return undecidable("detached HEAD — 판을 찾을 브랜치가 없다")
    snap = latest_snapshot(cwd)
    if not snap:
        return undecidable("판 없음")
    sha, anchor, blob = snap
    if not anchor:
        return undecidable("판에 기준 커밋(anchor)이 없다")
    saved = snapshot_fingerprint(cwd, sha)
    if not saved:
        return undecidable("지문 없는 옛 판(#1190 이전 저장)")
    now = state_fingerprint(cwd)
    if not now:
        return undecidable("작업트리 지문을 못 구했다")
    sha0, n0, stash0 = saved
    sha1, n1 = now
    stash1 = stash_count(cwd)
    if stash1 is None:
        return undecidable("stash 수를 못 읽었다")

    detail = []
    here = file_blob(cwd)
    if not here:
        detail.append("인계문이 없다")
    elif here != blob:
        detail.append("인계문이 판과 다르다(저장 안 된 수정)")
    since = [l for l in _git(cwd, "log", "--oneline", f"{anchor}..HEAD")[1].splitlines() if l.strip()]
    if since:
        detail.append(f"판 이후 커밋 {len(since)} — " + " · ".join(since[:6]) + (" …" if len(since) > 6 else ""))
    elif _git(cwd, "rev-parse", "HEAD")[1] != anchor:      # 되감김·갈림: anchor..HEAD 는 비는데 HEAD 가 다르다
        detail.append(f"HEAD 가 판의 기준 {anchor[:9]} 과 다르다(되감김·갈림)")
    if sha1 != sha0:
        detail.append(f"미커밋 내용이 저장 때와 다르다(저장 {n0}건 → 지금 {n1}건)")
    if stash1 != stash0:
        detail.append(f"stash 가 저장 때와 다르다({stash0} → {stash1})")
    if detail:
        return 1, [f"신선도   어긋남 {len(detail)} — {_CHECK_TAIL}"] + ["         " + d for d in detail]
    try:
        age = _age_text(time.time() - int(_git(cwd, "show", "-s", "--format=%ct", sha)[1]))
    except ValueError:
        age = "?"
    return 0, [f"신선도   어긋남 0 — 판 {sha[:9]}({age} 전 저장) 이후 커밋·미커밋·stash·인계문 변화 없음"]


def agents_rows(claude=CLAUDE):
    """`claude agents --json` 행 목록. **조회 실패는 None** — 빈 목록으로 접으면
    "bg 세션이 아니다" 라는 거짓 사실이 보고에 실린다(리뷰 Important 6)."""
    try:
        p = subprocess.run([claude, "agents", "--json"], capture_output=True,
                           text=True, timeout=30)
        return json.loads(p.stdout) if p.stdout.lstrip().startswith("[") else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


LAUNCH_TIMEOUT_SEC = 90


def launch(argv, cwd):
    """(rc, 출력, 새 id). 타임아웃은 rc=-1·id 없음으로 합류한다 — 그때 새 세션은 이미
    떴을 수 있으므로 호출자가 `claude agents` 확인을 안내한다(리뷰 Important 7)."""
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           timeout=LAUNCH_TIMEOUT_SEC)
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes)
               else (e.stdout or ""))
        return -1, f"{out}\n(launch 타임아웃 {LAUNCH_TIMEOUT_SEC}초)", parse_bg_id(out)
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out, parse_bg_id(out)


# 정지 스크립트(관제소 없는 이어달리기만 — 관제소가 있으면 관제소의 `stop` 일이 같은 판정을 한다): 새 세션이
# agents 목록에 **살아 있을 때만** 옛 세션을 멈춘다(리뷰 Important 3). 기동 중 죽었으면 STOP-SKIPPED 를 로그에
# 남기고 옛 세션을 살려 둔다. 셸 문자열을 조립하지 않는다 — 값은 전부 `sh` 위치 인자다.
STOP_SCRIPT = (
    'sleep "$1"; '
    'if "$2" agents --json 2>/dev/null | grep -Eq "\\"id\\": ?\\"$4\\""; then exec "$2" stop "$3"; '
    'else printf "%s STOP-SKIPPED old=%s new=%s 부재(새 세션이 agents 목록에 없다)\\n" '
    '"$(date "+%Y-%m-%d %H:%M:%S")" "$3" "$4" >> "$5"; fi'
)


def stop_argv(old_id, new_id, delay=STOP_DELAY_SEC, claude=CLAUDE, log_path=LOG_PATH):
    return ["setsid", "sh", "-c", STOP_SCRIPT, "handoff-relay-stop",
            str(int(delay)), claude, old_id, new_id, log_path]


def schedule_stop(old_id, new_id, delay=STOP_DELAY_SEC, claude=CLAUDE):
    if not old_id or not new_id:
        return ""
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    subprocess.Popen(
        stop_argv(old_id, new_id, delay, claude),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, start_new_session=True)
    return old_id


def _ask_guard(args, run):
    """`bin/relay-guard <args>` 한 번 — (종료 코드, stdout, 한 줄 사유). 부르지도 못하면 종료 코드가 None 이고
    사유가 그 까닭이다."""
    try:
        p = run([GUARD_CLI, *args], capture_output=True, text=True, timeout=GUARD_TIMEOUT_SEC)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", f"관제소에 못 물어봤다({e})"
    said = " ".join(((p.stdout or "") + " " + (p.stderr or "")).split())[:200]
    return p.returncode, p.stdout or "", said


_NOT_ASKED = {"asked": False, "issues": [], "team": False}
_UNREACHED = dict(_NOT_ASKED, unreached=True)       # 관제소가 답하지 못했다(호출 실패·시간 초과·rc 2) — 거절과 가른다


def guard_permit(old_id, run=None, ledger=0):
    """새 세대를 띄워도 되나 — (허가?, 사유, 관제소 답). 답은 `{"asked", "issues", "team"}` — 물었는가, 옛 세션이
    묶인 열린 이슈(주 이슈 먼저), 옛 호환 칸(관제소는 팀 모드를 걷어 늘 `False` 를 보낸다 — 형식만 보고 쓰지
    않는다). `ledger`(조수 이슈 번호, 이슈 #20111)를 주면 관제소가 지은 `prompt`·`cwd` 도 실린다 — 둘 중 하나라도 없으면(`--ledger` 를 모르는 옛 관제소) 거절이다. 조수의 끊을 선 `ctx_budget`(토큰)은 없어도 된다.

    옛 id 가 없으면(대화형 세션 밖) 묻지 않고 허가다. 관제소를 못 찾는 머신이면 묻지 않고 허가다(관제소 없는
    이어달리기). 그 밖에는 **늘 묻는다** — 묶였는지는 관제소만 안다(relay 는 DB 를 열지 않는다). 거절·못 물어봄·
    JSON 아님·묶인 이슈를 안 알려 준 답(옛 관제소)은 모두 거절이다(fail-closed). 못 물어봤으면 답에
    `unreached` 가 붙는다(main 이 「허가하지 않았다」 대신 「콘솔이 떠 있는지 보라」로 알린다). `run` 은 부를 때 푼다(기본
    `subprocess.run`) — 함수 기본 인자로 얼리면 테스트의 목이 안 따라온다."""
    if not old_id:
        return True, "이슈에 안 묶임", dict(_NOT_ASKED)
    if not GUARD_CLI:
        return True, "관제소 못 찾음 — 묻지 않음", dict(_NOT_ASKED)
    rc, out, said = _ask_guard(["permit", old_id, *(["--ledger", str(int(ledger))] if ledger else []), "--json"],
                               run or subprocess.run)
    if rc not in (0, 1):
        return False, said or f"관제소에 못 물어봤다(rc={rc})", dict(_UNREACHED)
    try:
        obj = json.loads(out)
    except ValueError:
        obj = None
    if not isinstance(obj, dict):
        return False, said or "관제소 답이 비었다", dict(_NOT_ASKED)
    msg = " ".join(str(obj.get("msg") or obj.get("error") or "").split())[:200] or said
    if rc != 0:
        # 거절은 재시도가 없다 — 관제소가 사람에게 알렸으면 그렇게 적어 사람이 기다리는 자리를 알게 한다(이슈 #1384)
        return False, msg + (" — 관제소가 사람에게 알렸다" if obj.get("alerted") is True else ""), dict(_NOT_ASKED)
    iids, team = obj.get("issues"), obj.get("team")
    if not (isinstance(iids, list) and isinstance(team, bool)
            and all(isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in iids)):
        return False, f"관제소가 묶인 이슈를 알려 주지 않았다(옛 관제소?) — {msg}", dict(_NOT_ASKED)
    seen = {"asked": True, "issues": iids, "team": team}
    if ledger:
        given = {k: obj.get(k) for k in ("prompt", "cwd")}
        if not all(isinstance(v, str) and v for v in given.values()):
            return False, f"관제소가 새 세대의 발사문과 폴더를 주지 않았다(옛 관제소?) — {msg}", dict(_NOT_ASKED)
        seen.update(given, **({"ctx_budget": obj["ctx_budget"]} if obj.get("ctx_budget") else {}))
    return True, msg, seen


def console_relay(iid, old_id, *, run=None, old_sid="", new_id="", delay=STOP_DELAY_SEC, stop=False):
    """`bin/relay-guard relay <N> …` 한 번 — (됐나, 관제소가 준 줄 목록 또는 사유). `N` 은 주 이슈(묶인 이슈가
    없으면 0). `new_id` 는 여기서 띄운 새 세대다. 못 닿아 기록을 남겨 뒀으면(`RELAY_KEPT`) 됐나가 None 이다."""
    args = ["relay", str(int(iid)), "--old-id8", old_id, "--delay", str(max(0, int(delay)))]
    for flag, val in (("--old-sid", old_sid), ("--new-id8", new_id)):
        if val:
            args += [flag, val]
    if stop:
        args.append("--stop")
    rc, out, said = _ask_guard(args, run or subprocess.run)
    if rc == 0:
        return True, [ln for ln in out.splitlines() if ln.strip()]
    return None if rc == RELAY_KEPT else False, said or f"관제소 답 없음(rc={rc})"


def _line_value(lines, head):
    """관제소가 준 줄 가운데 `<머리>    <값>` 꼴의 값 — 없으면 빈 값."""
    pre = f"{head}    "
    return next((ln[len(pre):] for ln in lines if ln.startswith(pre)), "")


LEDGER_NAME = "조수"                        # 잡 기록에 이름이 없는 조수의 옛 이름 — 허가 뒤 관제소 이름으로 다시 짓는다
LEDGER_LATER = "(관제소 허가 답에서 온다)"


def ledger_refusal(a, old_id):
    """`--ledger` 를 이렇게 부를 수 있나 → 거부 사유 또는 "". 조수의 교체는 관제소 허가 없이는 설 수 없다."""
    if a.command != "relay":
        return f"이어달리기에만 쓴다({a.command} 와 함께 못 쓴다)"
    if a.ledger <= 0:
        return f"이슈 번호는 1 이상이다: {a.ledger}"
    if not GUARD_CLI:
        return "관제소를 찾지 못했다 — 원장과 발사문이 관제소에 있다"
    return "" if old_id else "세션 id 가 없다 — 넘길 세션 안에서 불러라"


def append_log(line, path=LOG_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{stamp} {line}\n")


# ---------------------------------------------------------------- API 구동기의 상자 안(이슈 #20643)

HANDOFF_MAX = 64 * 1024         # 건네는 인계문의 상한(바이트). 콘솔이 같은 값으로 다시 잰다(`issues.HEIR_MAX`)
HEIR_TIMEOUT_SEC = 140          # 관제소가 가져오기와 클론까지 하는 한 번의 부름. `relay-guard heir` 의 시한보다 길다


def in_box(env=None):
    return (os.environ if env is None else env).get("WATCHDOG_DRIVER", "") == "api"


def box_refusal(a):
    """상자에서 못 쓰는 옵션 → 거부 사유 또는 "". 값은 관제소가 옛 세션의 것을 쓴다."""
    if a.ledger is not None:
        return "--ledger 는 조수만 쓴다. 조수는 이 상자에서 돌지 않는다"
    if a.model or a.effort:
        return "--model·--effort 는 상자에서 못 쓴다. 다음 세션은 이 세션의 모델과 effort 로 뜬다"
    if a.name:
        return "--name 은 상자에서 못 쓴다. 다음 세션의 이름은 관제소가 이슈 제목으로 짓는다"
    if a.no_stop or a.delay != STOP_DELAY_SEC:
        return "--no-stop·--delay 는 상자에서 못 쓴다. 다음 세션이 뜨면 이 세션은 관제소가 멈춘다"
    return ""


def box_name(env=None):
    """이 세션의 이름. 상자에는 잡 기록이 없어 감독이 적어 준 파일에서 읽는다. 없으면 ''."""
    path = (os.environ if env is None else env).get("WATCHDOG_NAME_FILE", "")
    try:
        with open(path, encoding="utf-8") as f:
            return " ".join(f.read().split())[:200]
    except (OSError, ValueError):
        return ""


def box_state(cwd):
    """건너갈 것을 잰다 → (거부 사유, {"cwd", "branch", "head", "handoff"}). 다음 세션의 클론에는 커밋한 것만 있다."""
    rc, top = _git(cwd, "rev-parse", "--show-toplevel")
    if rc != 0 or not top:
        return f"git 저장소가 아니다: {cwd}. 커밋으로 넘길 것이 없다", {}
    branch = _branch(top)
    if not branch:
        return "떨어진 HEAD 다. `git switch -c <이름>` 으로 브랜치를 만들고 다시 저장한 뒤 부른다", {}
    ok, why = handoff_gate(top)
    if not ok:
        return f"{top}/{HANDOFF_FILE} {why}. 먼저 `handoff-relay save` 를 실행하라", {}
    _exists, tracked, clean = handoff_status(top)
    if tracked and not clean:
        return f"이 브랜치는 {HANDOFF_FILE} 를 추적하고 있고 고친 것이 커밋되지 않았다. 커밋하거나 추적을 푼다(`git rm --cached`)", {}
    n = _dirty_count(top)
    if n is None:
        return "작업트리의 상태를 못 읽었다", {}
    if n:
        return f"커밋하지 않은 것이 {n}개 있다. 다음 세션에는 커밋한 것만 건너간다. 커밋하거나 치우고 다시 부른다", {}
    rc, head = _git(top, "rev-parse", "--verify", "HEAD^{commit}")
    if rc != 0:
        return f"브랜치 {branch} 에 커밋이 없다", {}
    try:
        with open(os.path.join(top, HANDOFF_FILE), "rb") as f:
            raw = f.read(HANDOFF_MAX + 1)
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return f"{HANDOFF_FILE} 를 UTF-8 글로 못 읽었다({type(e).__name__})", {}
    if len(raw) > HANDOFF_MAX:
        return f"{HANDOFF_FILE} 가 {HANDOFF_MAX // 1024}KB 를 넘는다. 줄이고 다시 저장한다", {}
    return "", {"cwd": top, "branch": branch, "head": head, "handoff": text}


def box_issue(old_id, run=None):
    """이 세션의 주 이슈 → (번호 또는 0, 못 물었으면 그 까닭). 커밋 제목으로 붙은 것과 끝난 것은 세지 않는다."""
    rc, out, said = _ask_guard(["mine", old_id], run or subprocess.run)
    try:
        rows = json.loads(out)["issues"] if rc == 0 else None
        return next((int(r["id"]) for r in rows if r.get("origin") != "commit" and r.get("state") != "done"), 0), ""
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0, said or f"관제소에 못 물어봤다(rc={rc})"


def relay_box(a, cwd, old_id, run=None):
    """상자 안의 이어달리기. 거부는 rc 2(여기서 잰 것)나 4(관제소)이고, 그때 이 세션은 그대로 산다."""
    def no(why, rc=2):
        print(f"handoff-relay: 거부 — {why}. 이 세션은 그대로 둔다.", file=sys.stderr)
        return rc

    if not old_id:
        return no("세션 id 가 없다")
    if not GUARD_CLI:
        return no("관제소를 찾지 못했다 — 다음 세션은 관제소가 띄운다")
    why, got = box_state(cwd)
    if why:
        return no(why)
    iid, why = box_issue(old_id, run)
    if why:
        return no(f"관제소에 못 물어봤다({why})", 4)
    if not iid:
        return no("이 세션에 붙은 열린 이슈가 없어 다음 세션이 설 자리가 없다. 넘기지 말고 하던 단계를 마무리하고 무엇이 됐고 무엇이 "
                  "남았는지 보고한다")
    old_name = box_name() or handoff_title(got["cwd"]) or f"#{iid}"
    prompt = build_prompt(got["cwd"], old_id, old_name, generation_of(old_name) + 1, a.goal)
    print(f"옛 세션  {old_id} 「{old_name}」")
    print(f"새 세션  (이름은 관제소가 짓는다) cwd={got['cwd']}")
    print(f"건네는 것  브랜치 {got['branch']} · 커밋 {got['head'][:9]} · 인계문 {len(got['handoff'])}자")
    if stash_count(got["cwd"]):
        print("주의    치워 둔 것(stash)은 건너가지 않는다. 필요하면 멈추기 전에 커밋한다")
    if a.dry_run:
        print("허가    (dry-run — 묻지 않음)")
        return 0
    form = {k: got[k] for k in ("branch", "head", "handoff")} | {"prompt": prompt}
    try:
        p = (run or subprocess.run)([GUARD_CLI, "heir", str(iid)], input=json.dumps(form, ensure_ascii=False), capture_output=True,
                                    text=True, timeout=HEIR_TIMEOUT_SEC)
        rc, out, said = p.returncode, p.stdout or "", " ".join(((p.stdout or "") + " " + (p.stderr or "")).split())[:400]
    except (OSError, subprocess.SubprocessError) as e:
        rc, out, said = 2, "", str(e)[:200]
    if rc == 1:
        append_log(f"REFUSED old={old_id} cwd={got['cwd']} {said}")
        return no(f"관제소가 넘기지 않았다({said})", 4)
    if rc != 0:
        append_log(f"UNHEARD old={old_id} cwd={got['cwd']} {said}")
        return no(f"관제소의 답을 못 들었다({said}). 새 세션이 떴을 수 있다. 잠시 뒤 `handoff-relay` 를 그대로 다시 부르면 떠 있는 것을 "
                  "알려 주고 둘을 띄우지 않는다", 4)
    append_log(f"old={old_id} cwd={got['cwd']} {' / '.join(out.splitlines())}")
    print(out, end="")
    return 0


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="handoff-relay", description=__doc__.split("\n\n")[0])
    ap.add_argument("command", nargs="?", choices=("relay", "measure", "save", "check", "restore"),
                    default="relay",
                    help="relay(기본): 이어달리기(판 저장이 전제) · save: HANDOFF.md 를 "
                         "refs/handoff/<브랜치> 판으로 저장(브랜치 커밋 없음) · measure: 인계문·신선도 대조 값만 출력 · "
                         "check: 판과 지금 상태 대조 — 판정 한 줄(어긋남 0 이면 rc 0) · "
                         "restore <브랜치> --base <기준>: 그 브랜치의 판으로 새 워크트리를 되살린다")
    ap.add_argument("target", nargs="?", default="", help="restore: 되살릴(착지한) 브랜치 이름")
    ap.add_argument("--base", default="", help="restore: 새 브랜치를 딸 기준(머지 요청의 기준 브랜치)")
    ap.add_argument("--cwd", default=os.getcwd(), help="HANDOFF.md 가 있는 워크트리(기본 cwd)")
    ap.add_argument("-m", "--message", default="",
                    help="save: 판 제목(기본 `[#N] 인계: <HANDOFF 제목>` — N 은 브랜치 이름에서)")
    ap.add_argument("--goal", default="", help="합격선. 없으면 jobs state.json 의 intent")
    ap.add_argument("--name", default="", help="새 세션 이름(규칙 대신 손 지정) · restore: 새 브랜치 이름")
    ap.add_argument("--model", default="", help="새 세션 모델(기본: 옛 세션이 실제 쓰던 모델)")
    ap.add_argument("--effort", default="", choices=("",) + EFFORT_LEVELS,
                    help="새 세션 effort(기본: 옛 세션이 실제 쓰던 effort)")
    ap.add_argument("--ledger", type=int, default=None, metavar="이슈",
                    help="조수의 교체 — HANDOFF.md 대신 그 이슈의 조수 원장으로 넘긴다(발사문과 폴더는 관제소가 준다)")
    ap.add_argument("--no-stop", action="store_true", help="옛 세션 자기정지를 예약하지 않음")
    ap.add_argument("--delay", type=int, default=STOP_DELAY_SEC, help="자기정지 지연 초")
    ap.add_argument("--dry-run", action="store_true", help="발사·정지 없이 계획만 출력")
    a = ap.parse_args(argv)

    if a.target and a.command != "restore":
        print(f"handoff-relay {a.command}: 거부 — 위치 인자를 받지 않는다(받는 것은 restore 뿐): {a.target}",
              file=sys.stderr)
        return 2
    old_id = own_bg_id()
    box = a.command == "relay" and in_box()
    if box and (why := box_refusal(a)):
        print(f"handoff-relay: 거부 — {why}", file=sys.stderr)
        return 2
    by_ledger = a.ledger is not None
    why = ledger_refusal(a, old_id) if by_ledger else ""
    if why:
        print(f"handoff-relay: 거부 — --ledger {why}", file=sys.stderr)
        return 2
    cwd = os.path.abspath(os.path.expanduser(a.cwd))
    if a.command == "restore":
        try:
            r = restore(cwd, a.target, a.base, a.name, issue_lookup=issue_facts)
        except RestoreError as e:
            print(f"handoff-relay restore: 거부 — {e}", file=sys.stderr)
            return 1
        print(f"복원 {r['path']}")
        print(f"브랜치 {r['branch']} (기준 {a.base} {r['base_sha'][:7]})")
        print(f"인계문 HANDOFF.md — 판 {r['snapshot'][:7]}" if r["handoff"] == "restored"
              else "인계문 판 없음 — 판 장부와 [잔여 본문] 으로 잇는다")
        print(f"다음: EnterWorktree(path={r['path']}) → handoff 스킬 Resume 2~3단계(전체 대조). "
              "check 빠른 길은 쓰지 않는다 — 되살린 인계문의 현 상태는 옛 브랜치 값이다")
        return 0
    if a.command == "measure":
        for line in measure(cwd):
            print(line)
        return 0
    if a.command == "check":
        rc, lines = check(cwd)
        for line in lines:
            print(line)
        return rc
    if a.command == "save":
        try:
            r = save_snapshot(cwd, a.message)
        except SaveError as e:
            print(f"handoff-relay save: 거부 — {e}", file=sys.stderr)
            return 2
        print(f"ref      {r['ref']}")
        print(f"판       {r['sha'][:9]} " + ("(새로 저장)" if r["saved"] else "(이미 저장됨 — 파일이 마지막 판과 같다)"))
        print(f"판 수    {r['count']}")
        print(f"기준     {r['anchor'][:9]} (판을 저장할 때의 브랜치 HEAD)")
        print(f"제목     {r['subject']}")
        print(f"제외     {EXCLUDE_LINE} → {r['exclude']} " + ("(덧붙임)" if r["exclude_added"] else "(이미 있음)"))
        if not _ISSUE_TAG.search(r["subject"]):
            print("주의     제목에 `[#N]` 이 없다 — 관제소 지난 회차 표가 이 판을 못 찾는다. 이슈 작업이면 "
                  "`-m \"[#N] 인계: …\"` 로 다시 저장하라(내용을 한 글자라도 고친 뒤)")
        if handoff_status(cwd)[1]:
            print("주의     이 브랜치는 HANDOFF.md 를 추적 중이다(옛 방식) — 판을 닫을 때 삭제 커밋이 필요하다")
        return 0
    if box:
        return relay_box(a, cwd, old_id)
    ok, why = (True, "") if by_ledger else handoff_gate(cwd)
    if not ok:
        print(f"handoff-relay: 거부 — {cwd}/HANDOFF.md {why}. 먼저 `handoff-relay save` 를 실행하라.",
              file=sys.stderr)
        return 2

    state = load_job_state(old_id)          # 대화형 세션은 None
    is_bg_state = state is not None
    state = state or {}
    # 이름 출처: state.json → HANDOFF.md 제목 → 거부. `<id8> 2` 같은 이름은 만들지 않는다(리뷰 Important 2).
    old_name = state.get("name") or (LEDGER_NAME if by_ledger else handoff_title(cwd))
    if not old_name and not a.name:
        print("handoff-relay: 거부 — 세션 이름을 정할 출처가 없다(jobs state.json 없음, "
              "HANDOFF.md 첫 줄이 `# HANDOFF — <주제>` 꼴이 아님). `--name` 으로 지정하라.",
              file=sys.stderr)
        return 2
    old_name = old_name or a.name
    respawn = state.get("respawnFlags") or []
    goal = a.goal or extract_goal(state.get("intent"))
    name = next_name(old_name, a.name, issue_lookup=issue_facts)
    gen = generation_of(old_name) + 1      # 손 지정 이름이어도 세대는 옛 이름 기준 +1
    prompt = "" if by_ledger else build_prompt(cwd, old_id or "(없음)", old_name, gen, goal,
                                               is_bg=is_bg_state, name_overridden=bool(a.name))
    model, effort, why_me = effective_model_effort(state, os.environ, a.model, a.effort)
    argv_new = build_argv(respawn, name, prompt, effort=effort, model=model)

    rows = agents_rows() if old_id else []
    kind = own_kind(rows, old_id) if (rows is not None and old_id) else ("?" if rows is None else "")
    will_stop = bool(old_id) and kind == "background" and not a.no_stop
    if a.no_stop:
        stop_note = "안 함(--no-stop)"
    elif kind == "background":
        stop_note = f"{a.delay}초 뒤 예약(새 세션이 살아 있을 때만)"
    elif kind == "?":
        stop_note = "판정 불가(claude agents 조회 실패) — 옛 세션은 손으로 닫아라"
    else:
        stop_note = "안 함 — bg 세션이 아니다(agents 목록에 없음). 옛 세션은 손으로 닫아라"

    print(f"옛 세션  {old_id or '(없음)'} 「{old_name}」 kind={kind or '-'}")
    print(f"새 세션  「{name}」 cwd={LEDGER_LATER if by_ledger else cwd}")
    print(f"플래그  {' '.join(respawn) or '(respawnFlags 없음)'}")
    print(f"모델    {why_me}")
    if a.dry_run:
        print("argv    " + json.dumps(argv_new[:-1] if by_ledger else argv_new, ensure_ascii=False))
        if by_ledger:
            print(f"발사문  {LEDGER_LATER}")
        print("허가    (dry-run — 묻지 않음)")
        print(f"정지    {stop_note}")
        return 0

    if not by_ledger:
        ensure_exclude(cwd)                # dry-run 은 아무것도 안 바꾼다 — 여기부터가 실제 이어달리기다
    # 관제소가 허가해야 띄운다 — 남의 산 세션이 있거나 인계 중이면 거절이다. 답에 묶인 이슈가 온다.
    permitted, why_permit, seen = guard_permit(old_id, ledger=a.ledger) if by_ledger else guard_permit(old_id)
    print(f"허가    {why_permit}")
    if not permitted:
        head = ("관제소에 못 물어봤다 — 콘솔이 떠 있는지 보라" if seen.get("unreached")
                else "관제소가 인계를 허가하지 않았다")
        print(f"handoff-relay: 거부 — {head}({why_permit}). 옛 세션은 그대로 둔다.", file=sys.stderr)
        append_log(f"REFUSED old={old_id} cwd={cwd} {why_permit}")
        return 4
    if by_ledger:
        prompt, cwd = seen["prompt"], seen["cwd"]
        respawn = with_ctx_budget(respawn, seen.get("ctx_budget"))      # 조수의 선은 관제소가 정한다 — 옛 세대엔 없을 수 있다
        argv_new = build_argv(respawn, name, prompt, effort=effort, model=model)
        print(f"폴더    {cwd}")
    primary = seen["issues"][0] if seen["issues"] else 0
    if primary and not a.name and not _ISSUE_NO.match(old_name.strip()):
        # 손 이름 세션(이름에 `#N` 이 없다)도 주 이슈에 묶였으면 관제소가 지은 이름으로 잇는다(이슈 #1994) — 주 이슈는
        # 허가 답에서만 알아 여기서 다시 짓는다. 프롬프트는 새 이름을 담지 않으므로 argv 만 다시 만든다.
        given = console_name(primary, issue_facts)
        if given:
            name = given
            argv_new = build_argv(respawn, name, prompt, effort=effort, model=model)
            print(f"이름    「{name}」 — 관제소가 #{primary} 이름으로 지었다")
    old_sid = own_sid()

    rc, out, new_id = launch(argv_new, cwd)
    if not new_id:
        print(f"handoff-relay: 발사 실패(rc={rc}) — id 를 못 읽었다. 옛 세션은 그대로 둔다. "
              f"`claude agents` 로 새 세션이 떴는지 확인하라.\n{out[-400:]}", file=sys.stderr)
        append_log(f"FAIL old={old_id} cwd={cwd} rc={rc}")
        return 3

    keep_line = left_line = ""
    if seen["asked"]:
        # 새 세대는 떴다. 원장·승계·인계 잠금·늦춘 정지는 관제소가 한다. 기록이 실패해도 이어달리기는
        # 계속한다(새 세대는 이미 떴다) — 다만 정지를 예약했다고 말하지 않는다.
        ok, got = console_relay(primary, old_id, old_sid=old_sid, new_id=new_id, delay=a.delay, stop=will_stop)
        if ok:
            ledger_why, why_inherit, why_lease = (_line_value(got, h) or "?" for h in ("원장", "승계", "잠금"))
            stop_line = _line_value(got, "정지") or stop_note
            keep_line = _line_value(got, "살려 둠")      # 이 줄과 다음 줄은 조수에만 온다
            left_line = _line_value(got, "남은 글")
        elif ok is None:
            ledger_why = why_inherit = why_lease = f"아직 못 적음 — {got}"
            stop_line = "기록이 관제소에 닿으면 그때 예약한다 — 이 세션은 일을 더 하지 말고 턴을 끝내라" if will_stop else stop_note
        else:
            ledger_why = why_inherit = why_lease = f"관제소 기록 실패: {got}"
            stop_line = (f"예약 못 함 — 관제소 기록 실패({got}). 옛 세션은 손으로 닫아라" if will_stop
                         else stop_note)
    else:
        # 관제소 없는 이어달리기 — 묻지도 적지도 않는다. 정지는 이 머신의 setsid 예약이다.
        ledger_why = "옛 id 없음" if not old_id else "관제소 없음"
        why_inherit = "옛 id 없음 — 승계 안 함" if not old_id else "관제소 없음 — 승계 안 함"
        why_lease = "해당 없음"
        stopped = schedule_stop(old_id, new_id, a.delay) if will_stop else ""
        if stopped:
            at = (_dt.datetime.now() + _dt.timedelta(seconds=a.delay)).strftime("%H:%M:%S")
            stop_line = (f"옛 세션 {old_id} 을 {a.delay}초 뒤({at}) 자동 정지(새 세션 {new_id} 이 "
                         f"살아 있을 때만 — 아니면 {LOG_PATH} 에 STOP-SKIPPED) — 그 전에 보고를 끝내라")
        else:
            stop_line = stop_note
    append_log(f"old={old_id} new={new_id} name={name!r} cwd={cwd} {why_me} "
               f"ledger={ledger_why} 승계={why_inherit} lease={why_lease} stop={stop_line}")

    print(f"발사    {new_id} · claude attach {new_id}")
    print(f"원장    {ledger_why}")
    print(f"승계    {why_inherit}")
    print(f"잠금    {why_lease}")
    if keep_line:
        print(f"살려 둠    {keep_line}")
    if left_line:
        print(f"남은 글    {left_line}")
    print(f"정지    {stop_line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

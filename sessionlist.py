"""sessionlist — 세션 목록의 회차·세대·묶음 판정과 목록 화면(이슈 #1024 spec 4·5.2·5.3·7절).

판정은 대화 기록(`transcript.block`)·세션 레지스트리·잡 폴더(`state.json`·`timeline.jsonl`)·결정·대기 꼬리표로
한다. **agents `state` 를 쓰지 않는다** — 카드가 열려도 `working`, 하위 에이전트를 기다려도 `blocked` 로 남는다
(spec 1.3 실측). 이 모듈은 ssh(`dispatch.agents`)를 부르지 않는다.

시각: tracker 는 KST 지역 시각, 잡 타임라인·대화 기록·mangru 는 `Z` UTC 다. 늘 `datetime` 으로 바꿔 비교한다."""
import datetime as dt
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.parse
from typing import NamedTuple

import askcopy
import cache
import claude_run
import driver
import machinewait
import mirror
import movedrow
import outpulse
import pan_ledger
import pcmark
import sessguard
import stuck
import tailfacts
import termend
import tracker
import transcript
import ui
import workledger

KST = dt.timezone(dt.timedelta(hours=9))
QUIET_MIN = 15                    # working 빈틈 6,735개의 p99 19.1분(spec 4.3)
# limit(계정 한도로 멈춤)도 나를 기다림이다 — 한도가 풀리거나 사람이 계정을 손볼 때까지 세션이 못 가고, 실행기가 같은
# 세션을 다른 계정으로 다시 띄우지 않는다(held·ask 와 같은 묶음, 기다린 분은 `block_min`).
BLOCK_WAIT = ("card", "perm", "ask", "held", "limit", "acct")
LIMIT_LINE = "계정 한도"           # 세션 목록 상태 줄 머리 — 「계정 한도 · <때>」(이슈 #20290, 시안 3절 빈칸 18)
LOGIN_LINE = "로그인 끊김"         # 같은 갈래의 로그인 끊김 머리(설계서 4.3)
# 계정 전환 뒤 옛 계정으로 연 세션이 「This session belongs to another account」 창에 걸린 상태(이슈 #20450, `transcript.acct_dialog`)
ACCT_LINE = "계정 확인 창"
JOB_BROKEN = "?"
WAIT_TAGS = tracker.WAIT_TAGS_DROPPED_ON_DONE
OPEN_STATES = ("open", "doing")   # 보류(hold)는 사람이 일부러 세운 것 — 「띄우기 기다림」이 아니다


def utc_to_kst(z):
    try:
        d = dt.datetime.fromisoformat(str(z).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(KST).replace(tzinfo=None)


def kst(s):
    try:
        return dt.datetime.fromisoformat(str(s)) if s else None
    except ValueError:
        return None


# 남의 이슈에 커밋을 덧붙이는 배치 잡 — 그 세션은 발사 전부터 있던 이슈의 회차가 아니다(#1031).
# 2026-10-12 운영 DB 실측: 배치 세션 commit 행 77건 중 47건이 edge-push 이고, 나머지 잡(수리·문서 낡음·
# 야간 비교 등)은 자기가 만든(또는 자기 트랙) 이슈에서 일한다. edge-push-repair 가 갈라지기(10-08) 전의
# edge-push 는 게이트가 빨개지면 이슈를 직접 만들고 고쳤다(#978·#816 등) — 그래서 잡 키에 더해 「이슈가
# 그 발사보다 먼저 있었나」로 가른다(재리뷰 Minor). 시각만으로는 못 가른다: 수리 잡은 check 잡이 먼저
# 만든 이슈에서 일한다.
ATTACH_ONLY_JOBS = ("edge-push", "edge-push-check")


class Round(NamedTuple):
    iid: object
    n: int
    gen: int
    bg: str
    sid: str
    origin: str
    start: str
    end: str
    label: str = ""          # 발사 기록의 표시 이름(`issue_session.tmux`) — 수리 세션은 `merge-<큐>-<브랜치>`(이슈 #20277)
    pc: str = ""             # 그 세션이 있는 다른 PC, 이 PC 면 빈 글(이슈 #20676)
    moved: str = ""          # 그 이슈를 옮겨 이어 가는 PC 의 이름 — 옮겨 간 회차에만 있다
    drv: str = ""            # Claude 밖 구동기의 이름, Claude 면 빈 글


def rounds_of(conn, iid):
    """그 이슈를 **주 이슈**로 둔 세션들의 회차(오래된 순). 회차 번호는 `sessions_for` 의 시작
    순서로 세고, 다른 이슈가 주 이슈인 세션은 뺀다. 이슈 상세 타임라인의 회차(`timeline.events`)는
    아래 배치 덧붙임 행도 세므로 두 화면의 회차 번호는 그런 이슈(#438 등)에서 다르다. commit 출처 행을 통째로 빼지
    않는다(#1003 은 그러면 회차가 0). 세대 = 1 + 이 회차까지 이어진 inherit 행 수.

    남의 이슈에 커밋을 덧붙이기만 하는 배치 잡(`ATTACH_ONLY_JOBS`)이 띄운 세션의 commit 출처 행은 회차가
    아니다(이슈 #1031) — edge-push 배치가 `[#438] …` 커밋을 남겨 #438 이 40회차로 보였다. 배치 발사는
    `batch_run.detail` 에 「세션 <bg8> 발사」로 남으므로 commit 출처 행만 그 기록·잡 키와 대조한다
    (launch·inherit·attach 행은 대조하지 않는다). 배치 전체를 빼지 않는 이유: 수리 배치(edge-push-repair 등)는
    이슈를 만들고 그 일을 하게 세션을 띄우므로 그 commit 행이 그 이슈의 유일한 회차다(#993)."""
    mine, seen, rows = [], set(), tracker.sessions_for(conn, iid)
    away = movedrow.gone(rows)
    to = away and (max((r for r in rows if r["moved_at"]), key=lambda r: r["moved_at"])["moved_to"] or "관제소 PC")
    for r in reversed(rows):
        bg = r.get("bg_id") or ""
        if bg:
            if bg in seen:
                continue
            seen.add(bg)
            if _attached(conn, r):
                continue
            first = primary_issue(conn, bg)
            if first is not None and first != iid:
                continue
        mine.append(r)
    out, chain = [], 0
    for n, r in enumerate(mine, 1):
        chain = chain + 1 if r.get("origin") == "inherit" else 0
        out.append(Round(iid, n, chain + 1, r.get("bg_id") or "", r.get("claude_sid") or "",
                         r.get("origin") or "launch", r["created"],
                         mine[n]["created"] if n < len(mine) else "", r.get("tmux") or "", r.get("pc") or "", to if movedrow.left(r, away) else "", r.get("driver") or ""))
    return out


def _attached(conn, r):
    """세션-이슈 행 `r` 이 배치 덧붙임인가 — commit 출처이고, 덧붙이는 잡(`ATTACH_ONLY_JOBS`)이 그 이슈가 생긴
    뒤에 띄운 세션이다(이슈가 발사보다 늦게 생겼으면 그 세션이 만든 이슈라 덧붙임이 아니다)."""
    if r.get("origin") != "commit" or not r.get("bg_id"):
        return False
    issue = tracker.get(conn, r["issue_id"])
    return tracker.batch_launched(conn, r["bg_id"][:8], ATTACH_ONLY_JOBS, after=(issue or {}).get("created") or "")


def primary_issue(conn, bg):
    """세션의 주 이슈 번호 — `tracker.issues_of_session` 의 첫 행이되 배치 덧붙임 행(`_attached`)은 건너뛴다.
    덧붙임이 첫 행이면 그 세션이 만든 이슈(#816·#984 꼴)가 둘째 행이라 회차를 잃는다(재리뷰 Minor). 없으면 None.
    첫 행의 이슈를 팀으로 올려 봉했고 올린 새 번호에도 이 세션 행이 있으면 새 번호다(이슈 #20080) — 발사 행은
    `attached_at` 이 빈 값이라 봉한 옛 번호가 늘 앞에 와, 산 세션이 안내 행 밑에 서고 새 번호 회차에서 빠진다."""
    rows = [r for r in tracker.issues_of_session(conn, bg) if not _attached(conn, r)]
    if not rows:
        return None
    first = rows[0]["issue_id"]
    new = tracker.sealed_to(conn, first)
    if new is not None and any(r["issue_id"] == new for r in rows):
        return new
    return first


def round_of_bg(conn, bg, sid=""):
    iid = primary_issue(conn, bg)
    if iid is not None:
        rnd = next((r for r in rounds_of(conn, iid) if r.bg == bg), None)
        if rnd is not None:
            return rnd, tracker.get(conn, iid)
    return Round(None, 0, 0, bg, sid, "", "", ""), None


def job_state(bg):
    """잡 `state.json` dict — 폴더가 없으면 None, 깨졌으면 JOB_BROKEN. 보관 자리(`jobs-archive`)로 옮긴 잡도
    읽는다(`claude_run.job_path`, 이슈 #2134). id8 꼴이 아니면 없는 것으로 본다.
    Claude 의 잡 파일이 없으면 다른 구동기에 묻는다(이슈 #20632) — 못 물었으면 「없다」가 아니라 JOB_BROKEN 이다."""
    path = claude_run.job_path(bg, "state.json")
    if path is None:
        return None
    try:
        d = mirror.read_json(path)
    except FileNotFoundError:
        try:
            return driver.job_state(bg)
        except driver.DriverError:
            return JOB_BROKEN
    except (OSError, ValueError):
        return JOB_BROKEN
    return d if isinstance(d, dict) else JOB_BROKEN


def timeline_last(bg):
    """잡 타임라인 마지막 줄의 (시각 `Z` UTC, 상태) — 없거나 못 읽으면 ("", "")(이슈 #1117). 상태는
    `working`·`blocked`·`done` 따위다. 세움 가운데 물음으로 끝난 회차(마지막 상태 `blocked`)를 가르는 근거다.
    보관 자리로 옮긴 잡도 읽는다(`claude_run.job_path`, 이슈 #2134)."""
    path = claude_run.job_path(bg, "timeline.jsonl")
    if path is None:
        return "", ""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            tail = f.read().splitlines()
    except OSError:
        return "", ""
    for line in reversed(tail):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("at"):
            return str(e["at"]), str(e.get("state") or "")
    return "", ""


# 끝난 모양(이슈 #1117, spec 1113 §4.1) — 프로세스가 없는 회차를 잡 `state.json` 의 `state` 하나로 가른다.
# 정상 종료(done)는 턴을 마쳐 결과가 나온 회차, 세움(stopped)은 사람이나 세션이 `claude stop` 으로 일부러 세운 회차,
# 끊김(cut)은 그 밖 — 작업 중인 채 사라졌거나(크래시·강제 종료·재부팅) 잡 폴더가 없거나 깨진 회차다. 정리 기록
# (`session_event` cleanup)은 근거로 쓰지 않는다 — 자동 정리는 done 인 세션만 세우고, 세운 뒤에도 잡 state 는 done 이다.
ENDED_DONE, ENDED_STOPPED, ENDED_CUT = "done", "stopped", "cut"


def ended_shape(job):
    """잡 상태(`job_state` 값) → 끝난 모양. 프로세스가 없는 회차에만 부른다."""
    st = job.get("state") if isinstance(job, dict) else None
    return {"done": ENDED_DONE, "stopped": ENDED_STOPPED}.get(st, ENDED_CUT)


class Signals(NamedTuple):
    live: object             # True·False·None(레지스트리 못 물어봄)
    open_decisions: tuple    # ((결정 id, 물은 시각), …) — 이 회차 창 안의 답 없는 것
    block: object            # transcript.block 값, ""=살아 있지 않아 안 봄, None=대화 기록 못 읽음
    block_min: object        # 대화 기록 마지막 행 뒤 분(물음·붙들림 상태 줄). 권한 요청은 등록부가 그 상태가 된 뒤 분
    tempo: str               # 잡 state.json tempo, ""=잡 폴더 없음, JOB_BROKEN=깨짐
    detail: str              # 잡 state.json detail(세션이 쓴 상태 한 줄)
    relaunch: bool
    sub_wait: bool
    quiet_min: object        # 잡 타임라인 마지막 줄 뒤 분, 없으면 None
    machine_wait: str        # 이슈의 wait:* 꼬리표 하나 또는 ""
    # 이슈 #1117 — 끝난 모양과 그 근거. 기본값은 옛 호출(시험의 손 조립)을 지키려고 둔다
    ended: str = ""          # 프로세스가 없으면 done·stopped·cut(`ended_shape`), 살아 있거나 모르면 ""
    last_state: str = ""     # 잡 타임라인 마지막 상태(working·blocked·done …), 못 읽으면 ""
    job: str = ""            # 잡 state.json `state` 그대로(산 세션의 턴 끝 = done, R2), 없으면 "", 깨짐 JOB_BROKEN
    job_at: object = None    # 잡 state.json `updatedAt`(지역 시각 datetime) — 회차 끝 시각, 없으면 None
    last_at: object = None   # 잡 타임라인 마지막 줄 시각(지역 시각 datetime) — 조용함 판정과 같은 근거, 못 읽으면 None
    limit_resets: str = ""   # 마지막 assistant 줄이 계정 한도 글이면 그 재설정 글(그대로), 아니면 "" — 끝난 세션도 싣는다
    turn: str = ""           # 예약·지난 예약·닫을 차례 낱말(`next_turn`, 이슈 #20018), 아니면 ""
    sub_min: object = None   # 하위 작업을 기다리는 세션의 마지막 신호 뒤 분(`_sub_min`), 안 쟀거나 모르면 None
    rest: bool = False       # 이슈 없는 산 세션이 일을 마치고 쉰다(잡 `done`, 등록부 `idle`, 이슈 #20052. 다른 구동기는 `idle` 만)
    machine: object = None   # 막혀 쉬는 산 세션이 기다리는 기계 일이나 다른 세션(`machinewait.Wait`, 이슈 #20142·#20698), 사람 몫이면 None
    stop: bool = False       # 화면에서 끌 수 있다 — 이슈 없는 산 백그라운드 세션이거나, 이 PC 의 터미널에서 연 산 세션(이슈 #20729)
    closed: bool = False     # 회차의 이슈가 닫혔다(`done`, 이슈 #20158) — 사람이 지난 회차를 열어 살아 있어도 기다림·일함이 아니다
    limit_why: str = ""      # 마지막 assistant 줄이 한도 갈래면 까닭 — "limit"(계정 한도)·"login"(로그인 끊김), 아니면 ""(이슈 #20290)
    limit_at: str = ""       # 그 줄의 시각(기록의 UTC 글 그대로), 아니면 "" — 끝난 세션도 싣는다
    limit_window: str = ""   # 한도 글의 창 — "session"(5시간)·"weekly"(주간), 모르면 ""(대화 지금 줄과 같은 판정이 되게, 이슈 #20290)
    idle: bool = False       # 다른 구동기의 산 세션이 턴을 마치고 쉰다(이슈 #20632) — Claude 세션은 잡 `state.json` 이 말하므로 늘 거짓이다
    limit_human: bool = False  # 사람 터미널 세션(등록부 `kind == "interactive"`)이다 — 관제소가 깨우지 않는다(매트릭스 13번)
    want: object = None      # 막혀 쉬는 산 세션이 사람에게 바란 문장(`stuck.Read`, 이슈 #20698), ""=묻지 않았다, None=안 쟀거나 못 읽었다
    ref: object = None       # 그 세션이 「결정 답 대기」로 가리킨 이슈 번호, 없으면 None
    halt: bool = False       # 등록부가 쉰다 하고 백그라운드 명령·하위 작업도 줄에 선 글도 없다 — 턴을 닫고 아무것도 안 기다린다(이슈 #20699)
    needs: str = ""          # 막혀 쉬는 세션의 잡 state.json `needs`(Claude 가 요약한 「다음에 필요한 것」) — 있다고 물은 것은 아니다
    pc: str = ""             # 산 세션이 도는 다른 PC(이슈 #20676), 이 PC 면 빈 글
    term: object = None      # 터미널에서 연 산 세션의 확인 글 재료(`termend.facts`, 이슈 #20729), 아니면 None
    moved: str = ""          # 회차의 이슈를 옮겨 이어 가는 PC 의 이름(`Round.moved`)


class Verdict(NamedTuple):
    group: str
    kind: str


def verdict(s):
    """spec 5.3·7절. 위에서부터 먼저 맞는 것이 이긴다. 권한 요청은 열린 결정보다 앞이다 — 결정은 세션이 일하면서도 열려 있지만
    권한 요청은 일을 세운다(이슈 #20020). 결정 수는 흐름 행의 `decisions` 로 남는다.

    닫힌 이슈의 회차는 무엇보다 먼저 끝남이다(이슈 #20158) — 막힌 채 남은 지난 회차를 사람이 fleet 화면에서 열면 데몬이 되살려
    pid 가 서고, 그것을 기다림·일함으로 세면 닫힌 이슈가 사람을 부른다. 권한 요청·결정보다 앞이어도 잃는 것이 없다 — 닫기
    관문이 답 없는 결정을 막고, 되살린 세션의 권한 요청은 그 세션을 연 사람이 앞에서 본다."""
    if s.closed:
        return Verdict("ended", "closed")
    if s.live and s.block == "perm":
        return Verdict("wait", "perm")
    if s.open_decisions:
        return Verdict("wait", "decision")
    if s.live is None:
        return Verdict("unknown", "registry")
    if s.live:
        rests = s.block == "ask" or s.block not in BLOCK_WAIT and s.tempo == "blocked"
        if s.machine and rests:
            # 세션은 막혔다고 적고 쉬지만 머지·push 가 되면 관제소가 깨우고(이슈 #20142), 다른 세션이 답하면 이어 간다(이슈 #20698).
            # 카드·권한·붙들림·한도는 사람이 먼저다
            return Verdict("work", s.machine.kind)
        if rests and s.want == "":
            # 물음이 없다(이슈 #20698) — 하위 작업을 기다리면 아래 갈래로 가고, 아니면 묻지 않고 멈춘 「막힘」이다
            if not s.sub_wait:
                return Verdict("wait", "blocked")
        elif s.block in BLOCK_WAIT:
            return Verdict("wait", s.block)
        elif s.tempo == "blocked":
            return Verdict("wait", "blocked")
        if s.rest:
            return Verdict("ended", "rest")
        if s.block is None:
            return Verdict("unknown", "transcript")
        if s.tempo == JOB_BROKEN:
            return Verdict("work", "job")
        if s.sub_wait:
            # 오래 기다린 것은 멈춘 증거가 아니다 — 하위 작업이 조용한지로 가른다(이슈 #20026). 신호를 모르면 조용하다 하지 않는다
            return Verdict("work", "quiet" if s.sub_min is not None and s.sub_min > QUIET_MIN else "sub")
        if s.quiet_min is not None and s.quiet_min > QUIET_MIN:
            return Verdict("work", "quiet")
        return Verdict("work", "idle" if s.idle else "working")
    if s.relaunch:
        # 다음 회차 후보(최신 회차·열린 이슈·산 회차 없음·`next_turn`) 가운데 끊긴 회차만 나를 기다림이다(이슈 #1117).
        # 정상 종료는 결과를 보고 닫거나 다음 회차를 정할 회차(next), 세움은 세운 쪽이 까닭을 아는 회차다
        if s.ended == ENDED_STOPPED:
            return Verdict("ended", "stopped")
        if s.ended == ENDED_DONE:
            return Verdict("ended", "next")
        return Verdict("wait", "relaunch")
    if s.machine_wait:
        return Verdict("ended", "machine")
    return Verdict("ended", "done")


TALK_BACK = "talk"     # `POST /sessions/launch` 의 `back=talk` — 대화 화면에서 눌렀다(이슈 #20061)
# 다음 회차 후보의 판정 셋(이슈 #1117) — 끊김(나를 기다림), 세움, 정상 종료. 흐름의 「다시 띄우기」와 ⋯ 메뉴
# 「다음 회차 띄우기」, 세션 목록 펼침의 「다시 띄우기」가 `/sessions/launch` 로 가고, 서버 게이트도 이 셋을 받는다(흐름 대기
# 행의 「띄우기」는 `/issues/<id>#launch` 로 가 상세 머리 줄에 닿는다). 3일 창 예외도 이 셋이다
NEXT_ROUND = (Verdict("wait", "relaunch"), Verdict("ended", "stopped"), Verdict("ended", "next"))


def _mins(now, then):
    return int((now - then).total_seconds() // 60) if then else None


def _limit_info(sid):
    """마지막 assistant 줄이 계정 한도 글이거나 로그인 끊김이면 `(재설정 글, 까닭, 줄 시각, 창)`, 아니면 `("", "", "", "")`. 산 세션은
    `block == "limit"` 일 때, 끝난 세션(`live is False`)은 늘 부른다(이슈 #20290) — 끝난 세션은 `block` 이 비어 있다. 후보 1,400여 개마다
    묻지만 안 바뀐 기록은 열지 않는다(`tailfacts`, 이슈 #20664)."""
    path = transcript.path_for(sid) if sid else None
    hit = tailfacts.limit_case(path) if path else None
    return (hit.get("resets", ""), hit["why"], hit["at"], hit.get("window") or "") if hit else ("", "", "", "")


def _block_of(sid, *, status, tempo, now, waiting_for="", status_at=0):
    path = transcript.path_for(sid) if sid else None
    if not path:
        return None, None
    try:
        os.stat(path)
    except OSError:
        return None, None
    kind, last = tailfacts.block(path, live=True, status=status,
                                 state="blocked" if tempo == "blocked" else "", asked=True, waiting_for=waiting_for,
                                 login=transcript.login_now() if str(waiting_for or "").startswith("dialog") else None)
    if kind == "perm" and status_at:          # subagent 의 요청이면 부모 기록의 마지막 행은 그 전 일이다
        return kind, _mins(now, dt.datetime.fromtimestamp(status_at / 1000, KST).replace(tzinfo=None))
    return kind, _mins(now, utc_to_kst(last))


def _sub_min(sid, quiet, now):
    """하위 작업을 기다리는 세션의 마지막 신호 뒤 분 — 안 끝난 하위 작업 기록의 가장 늦은 쓰기와 본 세션의 잡 타임라인(`quiet`) 가운데
    늦은 것. 본 세션이 문턱 안에 움직였으면 기록을 열지 않고(답이 안 바뀐다), 하위 작업 기록이 없으면 모르는 것이라 None 이다."""
    if quiet is not None and quiet <= QUIET_MIN:
        return None
    path = transcript.path_for(sid) if sid else None
    last = max((ns for _aid, ns, _size in transcript.subagent_stamp(path)), default=0) if path else 0      # 짝 기록 전은 0
    if not last:
        return None
    m = _mins(now, dt.datetime.fromtimestamp(last / 1e9, KST).replace(tzinfo=None))
    return m if quiet is None else min(m, quiet)


def next_turn(conn, issue, machine, today):
    """산 회차가 없는 열린 이슈의 최신 회차가 다음 회차 후보인가와 예약 낱말 — (후보인가, 「예약 12-13」·「지난 예약 11-27」·
    「닫을 차례」 또는 ""). 판정은 사슬(`chain_state.kind_of`)의 갈래를 그대로 읽고, 대기 꼬리표(`machine`)도 판 장부도 이슈 행에
    적은 예약도 없는 이슈는 묻지 않는다(늘 후보다).

    - 대기 꼬리표가 남아도 끊김이면 후보다(이슈 #1969). 발사가 실패한 뒤에도 꼬리표는 남으므로, 꼬리표만 보고 「기계가 이어
      띄운다」고 읽으면 아무도 안 띄우는 이슈가 세션 목록·흐름·`/sessions/launch` 에서 다시 띄울 길을 잃는다.
    - 예약(그날 관제소가 띄운다)과 닫을 차례(남은 판이 없다)는 후보가 아니다(이슈 #20018). 지난 예약은 사람이 띄울 차례라 후보다."""
    if not machine and not issue.get("resv_at") and pan_ledger.BEGIN not in (issue.get("body") or ""):
        return True, ""
    import chain_state      # 함수 안 — chain_state 가 이 모듈을 싣는다(순환)
    k = chain_state.kind_of(conn, issue, live=set(), today=today)
    ok = k["kind"] in ("broken", "past") if machine else k["kind"] not in ("resv", "close")
    return ok, k["word"] if k["kind"] in ("resv", "past", "close") else ""


def _owner(conn=None):
    """이 벌의 소속 재료 `(own, foreign)`(이슈 #20204 판 3) — `own` 은 이 벌 원장(`tracker.owned_bg_ids`), `foreign` 은
    다른 벌 원장의 합집합이고 못 읽으면 None(fail-closed: 이 벌 원장 밖 세션은 남의 것으로 친다). `conn` 이 없으면 제
    연결을 열고, 이 벌 DB 를 못 열면 `own` 을 빈 집합으로 둔다 — 벌 목록 없는 기본 벌은 그래도 모든 세션이 제 것이라
    지금과 같고, 이름 있는 벌은 아무것도 끄지 않는다."""
    import instowner
    try:
        foreign = instowner.foreign_owned()
    except (instowner.OwnerError, ValueError):     # ValueError — `WATCHDOG_HOME` 이 절대경로가 아니다(`wdhome.check`)
        foreign = None
    if conn is not None:
        return tracker.owned_bg_ids(conn), foreign
    try:
        c = tracker.connect()
        try:
            return tracker.owned_bg_ids(c), foreign
        finally:
            c.close()
    except Exception:  # noqa: BLE001 — 원장을 못 읽은 것도 「모름」이다, 화면·단추를 죽이지 않는다
        return set(), foreign


def _mine(conn=None):
    """이 벌의 세션인가를 묻는 한 인자 판정(`instowner.mine_filter`) — 세션 목록의 끄기 단추와 `/sessions/stop`·
    `/sessions/cleanup` 이 같은 판정을 쓴다. 목록은 조립 한 번에 한 번 짓는다(캐시 값에 판정이 묻어 간다)."""
    import instowner
    return instowner.mine_filter(*_owner(conn))


def collect(conn, rnd, *, registry, now, issue, issue_live, latest, mine=None):
    """회차 하나의 판정 재료(`Signals`). `mine` 은 이 벌의 세션인가를 묻는 판정(`_mine`) — 거짓이면 이슈 없는 산 세션도
    끄기 단추(`stop`)가 없다(다른 관제소 벌이 띄운 세션, 이슈 #20204 판 3). None 이면 묻지 않는다(지금과 같다)."""
    reg = None
    if registry is not None:
        reg = next((r for r in registry if (rnd.bg and r["bg"] == rnd.bg)
                    or (rnd.sid and r["sid"] == rnd.sid)), None)
    live = None if registry is None else reg is not None
    open_dec = ()
    if rnd.iid is not None and not askcopy.not_to_answer(conn, [rnd.iid]):     # 남의 요청의 물음은 세션의 결정 대기가 아니다(M-3)
        open_dec = tuple((d["id"], d["created"]) for d in tracker.decisions(conn, rnd.iid, state="open")
                         if rnd.start <= d["created"] and (not rnd.end or d["created"] < rnd.end))
    free = bool(live) and rnd.iid is None
    # 터미널에서 다시 연 백그라운드 세션에는 옛 잡이 남아 있다 — 지금 상태는 등록부만 말한다(이슈 #20729)
    job = job_state(rnd.bg) if rnd.bg and not (free and sessguard.in_terminal(reg)) else None
    tempo = JOB_BROKEN if job == JOB_BROKEN else str((job or {}).get("tempo") or "")
    detail = str((job or {}).get("detail") or "") if isinstance(job, dict) else ""
    block, block_min = "", None
    if live:
        block, block_min = _block_of(rnd.sid, status=(reg or {}).get("status", ""), tempo=tempo, now=now,
                                     waiting_for=(reg or {}).get("waiting_for", ""),
                                     status_at=(reg or {}).get("status_at", 0))
    sub = isinstance(job, dict) and "local_agent" in ((job.get("inFlight") or {}).get("kinds") or [])
    jst = JOB_BROKEN if job == JOB_BROKEN else str((job or {}).get("state") or "")
    # 다른 PC 로 옮겨 간 회차(이슈 #20676)는 끊긴 것이 아니다 — 옮긴 쪽이 까닭을 안다
    ended = "" if live is not False else ENDED_STOPPED if rnd.moved else ended_shape(job)
    # 타임라인 꼬리는 산 세션(조용함)과 세운 회차(물음으로 끝났나)만 읽는다 — 후보 수백 개마다 열지 않게
    t_at, t_state = timeline_last(rnd.bg) if (isinstance(job, dict) and (live or ended == ENDED_STOPPED)) \
        else ("", "")
    quiet = _mins(now, utc_to_kst(t_at)) if (live and isinstance(job, dict)) else None
    job_at = utc_to_kst(job.get("updatedAt")) if isinstance(job, dict) and job.get("updatedAt") else None
    tags = [t for t in ((issue or {}).get("tags") or "").split(",") if t]
    machine = next((t for t in tags if t in WAIT_TAGS), "")
    relaunch, turn = False, ""
    if live is False and latest and issue and issue.get("state") != "done" and not issue_live:
        relaunch, turn = next_turn(conn, issue, machine, now.date().isoformat())
        relaunch = relaunch and issue.get("state") in OPEN_STATES
    rests = bool(live) and (block == "ask" or tempo == "blocked")
    read = stuck.of_path(transcript.path_for(rnd.sid) if rnd.sid else None) if rests else stuck.NONE
    waits = machinewait.of(conn, issue) if rests and machine and not stuck.asks(read) else None
    if waits is None:
        waits = stuck.peer_wait(read.peer, registry, now.timestamp())
    # 「마치고 쉰다」는 누구 세션이든 참이다 — 다른 벌 세션을 「일하는 중」으로 바꿔 읽지 않게 단추(`stop`)에서만 가른다
    ours = mine is None or mine(rnd.bg)
    idle = bool(live) and reg.get("status") == "idle" and driver.name_of(conn, rnd.sid or rnd.bg) != driver.CLAUDE
    # 다른 구동기의 행은 쉬어도 `state` 가 `working` 이고(`driver` 계약) 백그라운드 작업 칸이 없다 — `idle` 이 곧 턴을 마친 것이다
    halt = bool(live) and isinstance(job, dict) and reg.get("status") == "idle" and not claude_run.in_flight(job)
    rest = free and (idle or (jst == "done" and halt))
    term = _term_of(rnd, reg) if live and sessguard.in_terminal(reg) else None
    if term and free:
        # 기록이 아직 없는 것은 못 읽은 것이 아니라 말을 안 건 것이다
        rest = term["state"] == "rest"
        if block is None and term["state"] and not transcript.path_for(rnd.sid):
            block = "idle"
    limit = _limit_info(rnd.sid) if (block == "limit" or live is False) else ("", "", "", "")
    return Signals(live, open_dec, block, block_min, tempo, detail, relaunch, sub, quiet, machine,
                   ended, t_state, jst, job_at, utc_to_kst(t_at) if t_at else kst(term["moved"]) if term and free else None,
                   limit[0], turn,
                   _sub_min(rnd.sid, quiet, now) if live and sub else None,
                   rest, waits, ours and (free and reg.get("kind") == "bg" or bool(term) and not reg.get("pc")),
                   closed=_closed(conn, rnd, issue), limit_why=limit[1], limit_at=limit[2], limit_window=limit[3], idle=idle,
                   limit_human=bool(reg) and reg.get("kind") == "interactive", want=read.want, ref=read.issue, halt=halt,
                   needs=str(job.get("needs") or "") if rests and isinstance(job, dict) else "",
                   pc=(reg or {}).get("pc") or "", term=term, moved=rnd.moved)


def _term_of(rnd, reg):
    """터미널에서 연 산 세션의 재료(`termend.facts`) — 나눈 대화가 있는지는 기록에서 읽는다."""
    import plainoutside            # 함수 안 — 대화 모듈을 끌고 온다
    path = transcript.path_for(rnd.sid) if rnd.sid else None
    try:
        wrote = os.stat(path).st_mtime if path else None
    except OSError:
        wrote = None
    return termend.facts(reg, plainoutside.talked(path) if path else bool(reg.get("pc")), wrote)      # 다른 PC 의 기록은 늦게 온다


def _closed(conn, rnd, issue):
    """이 회차를 「이슈 닫힘」으로 세나(이슈 #20158) — 주 이슈만 보지 않고 연결된 이슈 **모두**가 닫혔을 때다. 정리·관전·훅이
    쓰는 `tracker.closed_bg_ids` 와 같은 자다. 주 이슈가 닫혀도 같은 세션이 붙은 열린 이슈의 일(권한 요청 등)을 하고
    있으면 끝남으로 숨기지 않는다(독립 리뷰 Important). DB 는 주 이슈가 닫힌 회차에만 친다."""
    return bool(issue) and issue.get("state") == "done" and bool(rnd.bg) \
        and rnd.bg in tracker.closed_bg_ids(conn, [rnd.bg])


# ── 목록 화면(spec 4.1~4.3, 6.2) ────────────────────────────────────────────

# 「사람이 띄울 판」 표식(`hold:no-launch`, 이슈 #1481)도 `WAIT_TAGS` 에 들어 기계 대기로 읽힌다 — 세션 화면이 그 회차를
# 이슈 상세 까닭 줄과 같은 말로 적게 둔다(이슈 #1487).
_WAIT_WORD = {"wait:merge": "머지 기다림", "wait:push": "push 기다림",
              "wait:decision": "결정 기다림", "wait:slot": "자리 기다림",
              "wait:acct": "계정 여유 기다림", "wait:api": "API 자리 기다림", "wait:pc": "다른 PC 대기",
              tracker.NO_LAUNCH_TAG: "사람이 띄울 판"}
ENDED_DAYS, MORE_DAYS = 3, 14
LIST_TTL_S = 10
LIST_LAG_S = 1.0                 # 낡은 목록의 뒤 갱신은 부른 화면이 나간 뒤에 — 조립이 CPU 0.6~1.4초라 같이 돌면 이슈 화면이 두 배로 늦다(#20027)
STALE_AFTER_S = 60              # 이보다 낡은 목록 값은 나이를 알린다(만료 직후 SWR 은 조용히)
BAR_OLD_S = 120                 # 이걸 넘기면 상태 표시줄의 세션 칸도 경고한다(`statusbar.LIMITS`). 목록은 1분마다 다시 모여 60 으로 낮추면 깜빡인다
GROUP_HEAD = (("wait", "나를 기다림", "내가 움직여야 넘어갑니다"),
              ("work", "일하는 중", "세션이 혼자 하는 중"),
              ("unknown", "상태 모름", "못 물어봐서 묶지 못했습니다"),
              ("ended", "끝난 세션", "최근 {days}일"))
EMPTY = "도는 세션도 최근 3일 안에 끝난 세션도 없다"
EMPTY_RECENT = "최근 3일에는 맞는 세션이 없다"     # 거른 글이 3일 창엔 없고 「더 보기」(14일)에는 있거나 아직 모른다
RM_NOTE = ('<p class="sl-rm">이 기기는 움직임 줄이기가 켜져 있어 일하는 중 표시가 멈춰 보입니다</p>')


ASSEMBLE_SLACK_S = 30            # 세션 목록 한 번 모으기(평시 4~5초)의 여유 — `list_taken`
OLD_RELAUNCH_MIN = 1440          # 이보다 오래 끊긴 「다음 회차 띄우기 기다림」은 나를 기다림 맨 아래에 접는다
# 「나를 기다림」의 띄우기 기다림은 끊긴 회차뿐이다(이슈 #1117) — 정상 종료·세움은 끝난 세션으로 갔다
OLD_FOLD = "오래 끊긴 회차 {n} ▸"
# 세션 제공자 행이 아직 없는 세션 — 집계기가 다음 동기화에서 읽기 전이다(0원도, 못 읽음도 아니다).
COST_PENDING = "집계 전"
COST_PENDING_TITLE = "비용 집계가 아직 이 세션을 읽지 않았다"
UNPRICED = "단가 모름"              # 토큰은 셌는데 그 모델의 단가를 아무도 모른다 — 0달러가 아니다(이슈 #20700)
# 비용 산정 기준(이슈 #20209) — 사람이 「이 숫자가 뭔가」를 화면에서 알게. 관제소 본체는 어느 집계기를 쓰는지 모른다
# (사람 답 20209.4) — 누가 어떤 단가로 셌는지는 제공자가 행마다 `cost_basis` 한 문장으로 준다(이슈 #20211)
COST_BASIS = "추정치. 세션 기록의 토큰 수에 API 공개 단가를 곱한 값이라 구독 청구액이 아니다."


def cost_basis(mrow):
    """비용 기준 문구 — 본체 한 문장 뒤에 제공자가 그 행에 단 기준(`cost_basis`)을 잇는다."""
    extra = (mrow or {}).get("cost_basis") or ""
    return f"{COST_BASIS} {extra}".strip()


def money(x, unpriced=False):
    """금액 글. `unpriced`(단가를 못 찾은 몫이 들었다)면 0 이나 모자란 합을 값처럼 내지 않는다(이슈 #20700) — 아는 몫이 있으면
    「이상」을 붙이고, 없으면(반올림해 `$0.0` 이 될 만큼이어도) 「단가 모름」이다. 말은 사용량 화면(`usage_page.money`)과 같다."""
    if x is None:
        return COST_PENDING
    if unpriced:
        return UNPRICED if x < .05 else f"${x:.1f} 이상"
    return f"${x:.1f}"


def cost_known():
    """세션 비용을 읽을 제공자(개인판의 mangru)가 있나. 공개판처럼 없으면 비용 칸은 비우고 「비용 못 읽음」도 내지 않는다
    — 「집계 전」은 곧 읽힐 것이라는 뜻인데 제공자가 없으면 영영 안 읽힌다(이슈 #20187, 노트북 공개판 실측)."""
    import sessionref
    return sessionref.get() is not sessionref.NULL


def dur_text(m):
    """분 → 사람이 읽는 길이: `N분`(1시간 미만) · `H시간 M분`/`H시간`(하루 미만) · `D일 H시간`/`D일`."""
    m = max(0, int(m or 0))
    if m < 60:
        return f"{m}분"
    if m < 1440:
        h, mm = divmod(m, 60)
        return f"{h}시간 {mm}분" if mm else f"{h}시간"
    d, h = divmod(m // 60, 24)
    return f"{d}일 {h}시간" if h else f"{d}일"


def run_text(m, live):
    return dur_text(m) + ("째" if live else "")


PERM_WORD = "권한 요청"
PERM_LABEL, PERM_ICON = "승인 화면", "lock_open"     # 행 동작의 이름과 아이콘 — 지금·이슈·할 일·세션 목록이 같이 쓴다
PERM_TIP = "명령 전문을 읽고 승인하거나 거절하는 화면을 연다"


def perm_status(m):
    return f"{PERM_WORD} · 답 기다림 {dur_text(m)}"


def limit_line(case):
    """한도 판정(`limitcase.Case` 를 dict 로 실은 것) → 「계정 한도 · 00:00 깨움」 한 줄. 사람 몫 꼬리는 이미 머리가 붙은 꼴
    (「계정 한도 · 00:00 풀림」)이라 그대로, 관제소 몫 꼬리(「곧 깨움」)는 머리를 붙인다. 로그인 끊김 머리는 「로그인 끊김」이다."""
    tail = case.get("tail") or ""
    if tail.startswith((LIMIT_LINE + " · ", LOGIN_LINE + " · ")):
        return tail
    head = LOGIN_LINE if case.get("why") == "login" else LIMIT_LINE
    return f"{head} · {tail}" if tail else head


def _limit_case(conn, c, row, now):
    """한도 행의 판정(`limitcase.of_row`)을 dict 로 — 목록 캐시가 JSON 을 거쳐도 그대로다. 판정 칸에 동작 판 재료를 더한다:
    `at`(한도·끊김 줄 epoch 초) · `acct`(활성 계정 「edge04 · 이번 주 100%」, 스냅숏이 없으면 "") · `mode`(`launch.limit_wake`) ·
    `tries`(오늘 이 세션을 깨운 수). 닫힌 이슈의 회차는 판정하지 않는다(None)."""
    import acctroom
    import config
    import defaults
    import limitcase
    import limitwake
    if c.v.kind == "closed":
        return None
    row["limit_human"] = bool(c.sig.limit_human)
    t = now.timestamp()
    case = limitcase.of_row(conn, row, now=t, issue=c.issue)       # 표지(잡 표지·자동 발사 문)는 `of_row` 가 센다 — 대화·카드와 한 판정
    if case is None:
        return None
    room = acctroom.rows(now=t, pc=row.get("pc") or "") or {}
    act = next((r for r in room.get("rows") or () if r.get("active")), None)
    pct = (act or {}).get("weekly_pct")
    acct = f"{act['name']} · 이번 주 {pct}%" if act and pct is not None else (act or {}).get("name") or ""
    tries = limitcase._tries(limitwake.load_state(config.LIMIT_WAKE_PATH, t), c.rnd.sid or "", t)[0]
    return dict(case._asdict(), at=limitwake._hit_epoch({"at": c.sig.limit_at or ""}), acct=acct,
                mode=defaults.get(conn, "launch.limit_wake"), tries=tries)


def status_line(v, s, row):
    """행 둘째 줄 상태(spec 4.3 표). 손으로 쓴 말 없이 판정·신호·단계 요약에서만 만든다."""
    k = v.kind
    left = (f" · 남은 {row['remaining']}" if row.get("remaining") is not None else "")
    if k == "closed":
        # 닫힌 이슈의 회차는 마지막 단계·한도 글보다 「닫혔다」가 먼저다. 되살아난 세션이면 그것도 적는다(이슈 #20158)
        return "끝남 · 이슈 닫힘" + (" · 세션은 열려 있음" if s.live else "")
    if s.moved and v.group == "ended":
        return f"옮겨 감 · {s.moved} 에서 이어 간다"
    if k == "limit" or ((s.limit_why or s.limit_resets) and (v.group == "ended" or k == "relaunch")):
        # 한도로 멈춘 세션 — 산 세션(limit)도, 한도 글에서 끝난 세션(끝남·끊김)도 같은 한 줄. 때는 판정(`limitcase`)의 꼬리다 —
        # 흐른 분·재설정 원문은 싣지 않는다(시안 3절 빈칸 18). 판정이 없으면 머리만
        return row.get("limit_line") or (LOGIN_LINE if s.limit_why == "login" else LIMIT_LINE)
    if v.group == "wait":
        if k == "decision":
            ph = row.get("open_decision_phase") or ""
            return f"{ph + ' ' if ph else ''}결정 · 답 기다림 {dur_text(row.get('open_decision_min'))}"
        if k == "card":
            return f"질문 카드 · 답 기다림 {dur_text(row.get('open_card_min'))}"
        if k == "perm":
            return perm_status(s.block_min)
        if k == "ask":
            return f"물음 · 답 기다림 {dur_text(s.block_min)}"
        if k == "held":
            return f"대화 글 승인 기다림 {dur_text(s.block_min)}"
        if k == "acct":
            return f"{ACCT_LINE} · 답 기다림 {dur_text(s.block_min)} — 세션 터미널에서 계정을 고른다"
        if k == "blocked":
            return f"막힘 {dur_text(s.quiet_min)}째" + (f" · {s.detail}" if s.detail else "")
        return f"끊김 {dur_text(row.get('stop_min'))}째 — 다음 회차 띄워야 함"
    if v.group == "work":
        if k == "sub":
            return f"하위 작업 기다림 {dur_text(s.quiet_min)}째{left}"
        if k == "quiet":
            return f"조용함 {dur_text(s.sub_min if s.sub_wait else s.quiet_min)}째"
        if k == "job":
            return "잡 상태 못 읽음"
        if k == "idle":
            return RESTING["idle"] + left
        if k in machinewait.WORD:
            return machinewait.text(s.machine) + (f" {dur_text(s.block_min)}째" if s.block_min is not None else "")
        tail = " · 곧 끝남" if row.get("soon") else left
        return (s.detail or "일하는 중") + tail
    if v.group == "unknown":
        return "상태 모름 — 세션이 살았는지 못 물어봤다" if k == "registry" else "대화 기록 못 읽음"
    if k == "rest":
        return "끝남" + (f" · {s.detail}" if s.detail else "")
    if s.turn and k != "stopped":           # 다음에 무엇이 일어나나가 마지막 단계 이름보다 먼저다
        return f"끝남 · {s.turn}"
    if k == "machine":
        return f"끝남 · {_WAIT_WORD.get(s.machine_wait, s.machine_wait)}"
    if k == "stopped":
        return f"세움 · {row['last_phase']}" if row.get("last_phase") else "세움"
    return f"끝남 · {row['last_phase']}" if row.get("last_phase") else "끝남"


def _iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S") if d else ""


def _transcript_last(sid):
    path = transcript.path_for(sid) if sid else None
    return tailfacts.last_at(path) if path else ""


def ended_at(rnd, mrow):
    """끝난 시각(spec 4.2): mangru `last_activity_at` → 대화 기록 마지막 → 회차 끝 → 회차 시작.
    대화 기록은 mangru 시각이 없을 때만 묻는다(spec 6.4, #1024). 안 바뀐 기록은 열지 않는다(`tailfacts`, 이슈 #20664)."""
    for get in (lambda: (mrow or {}).get("last_activity_at"), lambda: _transcript_last(rnd.sid)):
        z = get()
        d = utc_to_kst(z) if z else None
        if d:
            return d
    return kst(rnd.end) or kst(rnd.start)


def with_stop_wait(steps, now):
    """마지막 회차의 「멈춤 → 지금」을 나를 기다림으로 더한다(spec 5.6 — 다음 회차가 아직 없으니
    끝은 지금이다). 지난 회차의 멈춤→다음 회차 시작은 `sessionsteps._wait` 가 이미 넣었다.
    원본(캐시된 값일 수 있다)은 건드리지 않고 고친 사본을 낸다."""
    w = steps.get("wait") or {}
    end = kst(steps.get("ended_at"))
    extra = _mins(now, end) if end else 0
    if not extra or extra <= 0:
        return steps
    run = (w.get("run_min") or 0) + extra
    ratio = (w.get("run_min") or 0) / run
    segs = [[k, round(f * ratio, 4)] for k, f in (w.get("segs") or [])]
    if segs and segs[-1][0] == "m":
        segs[-1][1] = round(segs[-1][1] + extra / run, 4)
    else:
        segs.append(["m", round(extra / run, 4)])
    out = dict(steps)
    out["wait"] = {"run_min": run, "me_min": (w.get("me_min") or 0) + extra,
                   "work_min": w.get("work_min") or 0, "segs": segs}
    return out


def _cost_usd(mrow):
    if not mrow:
        return None
    return (mrow.get("estimated_cost_usd") or 0) + (mrow.get("sub_cost_usd") or 0)


TOKEN_KINDS = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")


def _tokens(mrow):
    """본 세션과 하위 에이전트의 토큰 합(입력·출력·캐시 쓰기·캐시 읽기). 행이 없으면 None."""
    if not mrow:
        return None
    return sum((mrow.get(k) or 0) + (mrow.get("sub_" + k) or 0) for k in TOKEN_KINDS)


def tok_text(n):
    """토큰 수 → `950`·`12K`·`2.2M`(이슈 #20209 사람 답의 꼴)."""
    if n is None:
        return COST_PENDING
    n = int(n)
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)


def _unpriced(mrow):
    """단가를 못 찾은 모델이 든 행. 제공자가 표시(`cost_unpriced_models`, 이슈 #20211)를 주면 그것을 믿는다 — 한 회차에
    단가 있는 모델과 없는 모델이 섞이면 비용이 0 이 아니어도 모자란다. 표시가 없으면 토큰은 썼는데 비용이 0 인 행으로
    가린다(이슈 #20209: 단가표 캐시가 수집 도중 만료돼 새 모델이 0달러로 저장됐다). 0달러를 값으로 믿으면 합계가 소리 없이 준다."""
    if not mrow:
        return False
    if mrow.get("cost_unpriced_models"):
        return True
    return (mrow.get("output_tokens") or 0) > 0 and not (mrow.get("estimated_cost_usd") or 0)


class CostTotal(NamedTuple):
    """이슈 전 회차 비용·토큰 합(이슈 #20209) — 읽은 회차만의 합이고, 못 읽은 회차는 `pending` 으로 센다.
    `usd`·`tokens` 가 None 이면 한 회차도 못 읽었다. `run` 은 회차마다 돈 시간(분)의 합(이슈 #20485 5-1) — 시작부터 마지막 활동까지만
    더하고 회차 사이의 빈 시간은 넣지 않는다. `run_pending` 은 시간을 몰라 뺀 회차 수, `run` 이 None 이면 한 회차도 몰랐다."""
    usd: object
    rounds: int
    pending: int
    unpriced: int
    tokens: object = None
    run: object = None
    run_pending: int = 0


def as_cost_total(v):
    """행의 `cost_total` 을 CostTotal 로 — 목록 캐시(`cache`)가 행을 JSON 으로 두어 디스크를 거친 값은 list 다."""
    if v is None or isinstance(v, CostTotal):
        return v
    return CostTotal(*v)


def issue_cost_total(mine, rnd, mangru):
    """그 이슈의 회차들(`rounds_of`) 합. 지금 회차의 세션 id 는 레지스트리에서 채운 `rnd.sid` 를 쓴다."""
    usd = tokens = None
    pending = unpriced = 0
    for r in mine:
        sid = rnd.sid if r.bg == rnd.bg else r.sid
        mrow = mangru.get(sid) if sid else None
        if not mrow:
            pending += 1
            continue
        usd = (usd or 0) + _cost_usd(mrow)
        tokens = (tokens or 0) + _tokens(mrow)
        unpriced += _unpriced(mrow)
    return CostTotal(usd, len(mine), pending, unpriced, tokens)


def _round_run_min(r, mrow, busy, now, here_end, rest):
    """회차 하나가 실제로 돈 분 — 시작부터 마지막 활동까지(`busy` 면 지금까지). 끝은 다음 회차 시작을 넘지 않는다(같은 세션을 이어 쓰거나
    앞 회차가 산 채로 남아도 겹쳐 세지 않게). 모르면 None. `here_end` 는 지금 보는 회차만의 끝 후보이고, `rest` 는 그 회차가 산 채로 쉬나다 —
    그때는 잡 타임라인과 mangru 가운데 늦은 쪽이 마지막 활동이다(mangru 는 늦게 온다)."""
    start = kst(r.start)
    if start is None:
        return None
    z = (mrow or {}).get("last_activity_at")
    seen = utc_to_kst(z) if z else None
    if busy:
        end = now
    elif rest and seen and here_end:
        end = max(seen, here_end)
    else:
        end = seen or here_end
    nxt = kst(r.end)
    if end is not None and nxt is not None:
        end = min(end, nxt)
    return None if end is None else max(0, _mins(end, start))


def issue_run_total(mine, rnd, mangru, now, *, busy, live=False, here_end=None):
    """그 이슈의 회차들이 돈 시간 합 `(분 또는 None, 시간을 몰라 뺀 회차 수)` — 이미 읽은 레지스트리·mangru 행만 쓴다(회차마다
    `steps_for` 를 부르지 않는다, 목록을 짓는 시간이 늘지 않게). `busy` 는 지금 보는 회차(`rnd`)가 일하는 중인가다 — 등록부에 있기만 한
    회차를 지금까지로 세면 마치고 쉬는 세션의 빈 시간이 날마다 더해진다."""
    total, pending = None, 0
    for r in mine:
        here = r.bg == rnd.bg
        sid = rnd.sid if here else r.sid
        m = _round_run_min(r, mangru.get(sid) if sid else None, here and busy, now, here_end if here else None, here and live)
        if m is None:
            pending += 1
        else:
            total = (total or 0) + m
    return total, pending


# 비용 칸에 무엇을 보이나 — 사람 설정 `sessions.cost_view`(이슈 #20209 사람 답: 「사용량으로 표시할지 사용금액으로
# 표시할지는 사용자가 설정할 수 있으면 좋겠다」). 펼친 요약은 늘 둘 다 적는다
COST_VIEWS = (("usd", "사용 금액(달러)"), ("tokens", "토큰 사용량"))


def cost_view(conn):
    """보는 사람의 비용 칸 보기. 못 읽으면 금액이다 — 설정 하나 때문에 목록이 서면 안 된다."""
    import auth
    import defaults
    try:
        return defaults.get(conn, "sessions.cost_view", auth.acting_user())
    except Exception:  # noqa: BLE001
        return "usd"


def _amount(view, usd, tokens, unpriced):
    return tok_text(tokens) if view == "tokens" else money(usd, unpriced)


def cost_cell(c, view="usd"):
    """목록 줄 비용 칸 — 회차가 둘 이상이면 이슈 전 회차 합(`합 $80.7`·`합 2.2M`), 하나면 그 회차 값이다. 단가를 못 찾은 회차가
    들면 `합 $80.7 이상`, 아는 몫이 없으면 `단가 모름` 이다."""
    t = c.total
    if t is not None and t.rounds > 1:
        txt = COST_PENDING if t.usd is None else _amount(view, t.usd, t.tokens, bool(t.unpriced))
        return txt if txt in (COST_PENDING, UNPRICED) else f"합 {txt}"
    return round_text(c.mrow, view)


def round_text(mrow, view="usd"):
    return _amount(view, _cost_usd(mrow), _tokens(mrow), _unpriced(mrow))


def cost_tip(total, round_val):
    """합계 칸의 풀이 한 줄 — 몇 회차 합인지, 이번 회차 값, 빠진 회차. 회차가 하나면 없다."""
    total = as_cost_total(total)
    if total is None or total.rounds <= 1:
        return ""
    out = f"{total.rounds}회차 합 · 이번 회차 {round_val}"
    if total.pending:
        out += f" · 집계 전 회차 {total.pending}개는 빠졌다"
    if total.unpriced:
        out += f" · 단가를 못 찾은 모델이 든 회차 {total.unpriced}개"
    if total.run_pending:
        out += f" · 시간을 모르는 회차 {total.run_pending}개는 빠졌다"
    return out


def mine_sids(mine, rnd):
    return [s for s in ((rnd.sid if r.bg == rnd.bg else r.sid) for r in mine) if s]


def _wait_min(v, sig, row):
    k = v.kind
    if k == "decision":
        return row.get("open_decision_min")
    if k == "card":
        return row.get("open_card_min")
    if k in ("perm", "ask", "held", "limit", "acct"):
        return sig.block_min
    if k == "blocked":
        return sig.quiet_min
    if k == "relaunch":
        return row.get("stop_min")
    return None


def _sort_key(r):
    """나를 기다림 안: 답이 필요한 행(결정·카드·권한 요청·물음·붙들림·막힘)이 먼저 오래 기다린 순, 그 뒤
    「다음 회차 띄우기 기다림」(끊긴 회차, #1117)이 최근에 끊긴 순(이슈 #1031) — 오래 끊긴 것은 맨 아래 접힘으로 간다."""
    g = r["group"]
    if g == "wait":
        if r["kind"] == "relaunch":
            return (1, r["wait_min"] or 0, r["key"])
        return (0, -(r["wait_min"] or 0), r["key"])
    if g == "ended":
        return ("~" if not r["ended_at"] else "", _neg(r["ended_at"]), r["key"])
    return ("~" if not r["start"] else "", _neg(r["start"]), r["key"])


def _neg(s):
    """시각 문자열 내림차순 키(정렬 키를 한 방향으로 쓰려고)."""
    return "".join(chr(0x10FFFF - ord(c)) for c in s or "")


REGISTRY_FAIL = "세션이 살았는지 못 물어봤다"      # 등록부를 못 읽은 알림의 제목 — `live_rows` 가 이 글로 「모른다」를 안다


def live_rows(rows, notes, state="ok"):
    """세션 목록 행(`_assembled` 이 준 값) → 산 세션의 등록부 꼴 `[{"bg", "sid", "status"}]`(`sessguard.live_bound` 가 받는 꼴).
    아직 못 모았거나(`state` 는 `list_state` 값) 등록부를 못 읽은 목록이면 None — 빈 목록은 「읽었고 산 것이 없다」다. 흐름이
    등록부를 다시 읽지 않고 사슬 판정(`chain_state.kind_of`)에 산 세션을 넘기는 길이다(이슈 #20018)."""
    if state != "ok" or any(n and n[0] == REGISTRY_FAIL for n in notes or ()):
        return None
    return [{"bg": r.get("bg") or "", "sid": r.get("sid") or "", "status": ""} for r in rows if r.get("live")]


def _is_spare(r):
    """일을 안 받은 예비 프로세스인가(이슈 #20052) — 등록부 `spare` 이고 잡 상태가 없다. 명령줄(`claude bg-spare`)로는 못 가른다 —
    예비가 일을 받아 된 진짜 세션도 명령줄이 그대로다. 표식이 늦게 빠져도 잡이 있으면 세션이다."""
    return bool(r.get("spare")) and job_state(r["bg"]) is None


def _registry(notes, shown=False, broken=None):
    """산 세션의 등록부 행(예비 프로세스는 뺀다) — 못 읽으면 None 과 알림. `shown` 은 그리기만 하는 자리다(`sessguard.shown_rows`, `broken` 도 거기 준다)."""
    try:
        return [r for r in (sessguard.shown_rows(broken) if shown else sessguard.registry_rows()) if not _is_spare(r)]
    except sessguard.RegistryError as e:
        notes.append((REGISTRY_FAIL, str(e) or e.__class__.__name__,
                      "끝난 세션으로 보이는 것이 아니라 상태 모름 칸에 둔다"))
        return None


class _Ctx(NamedTuple):
    """행 하나를 만들 재료 — 목록과 펼친 조각이 같은 판정을 쓰게 한 자리에서 모은다."""
    rnd: Round
    issue: object
    mine: list
    sig: Signals
    v: Verdict
    mrow: object
    end: object
    total: object = None
    pulse: object = None             # 진행 중 줄의 출력 칸 재료(`outpulse.base_of`, 이슈 #20699)


def _context(conn, rnd, issue, mine, *, registry, live_bgs, mangru, now, owner=None):
    """`mine` 은 그 이슈의 회차 목록이고 `owner` 는 이 벌 세션 판정(`_mine`)이다 — 이름이 겹쳐 따로 둔다. 모르는 PC 의 세션은 `now` 대신
    마지막으로 들은 때로 잰다(`pcmark.as_of`). 행을 지을 때(`_row`)도 같은 때를 준다."""
    sig = collect(conn, rnd, registry=registry, now=now, issue=issue,
                  issue_live=any(r.bg in live_bgs for r in mine),
                  latest=bool(mine) and rnd.bg == mine[-1].bg, mine=owner)
    v = verdict(sig)
    mrow = mangru.get(rnd.sid) if rnd.sid else None
    end = None
    if v.group in ("ended", "unknown") or v == ("wait", "relaunch"):
        # 마치고 쉬는 산 세션은 잡 타임라인 마지막 줄의 때다(`flow._end_at` 과 같은 근거). 닫힌 이슈의 되살아난 회차도
        # 같다(이슈 #20158) — 옛 끝 시각으로 재면 사람이 방금 연 세션이 3일 칼에 바로 숨는다
        end = ((v.kind == "rest" or (v.kind == "closed" and sig.live)) and (sig.last_at or sig.job_at)) \
            or ended_at(rnd, mrow)
    here_end = end or (sig.live and (sig.last_at or sig.job_at)) or None
    total = issue_cost_total(mine, rnd, mangru) if rnd.iid is not None and mine else None
    if total is not None and total.rounds > 1:
        run, run_pending = issue_run_total(mine, rnd, mangru, now, busy=v.group == "work", live=sig.live,
                                           here_end=here_end)
        total = total._replace(run=run, run_pending=run_pending)
    start = rnd.start or _iso(utc_to_kst((mrow or {}).get("started_at")))        # 이슈 없는 회차는 발사 기록이 없다
    pulse = outpulse.base_of(rnd, mine, mangru, now, live=sig.live, kind=v.kind, halt=sig.halt, start=start,
                             run_min=_round_run_min(rnd._replace(start=start), mrow, bool(sig.live) and v.kind in outpulse.BUSY, now,
                                                    here_end, sig.live))
    return _Ctx(rnd, issue, mine, sig, v, mrow, end, total, pulse)


def wait_bar(bar):
    """나를 기다림 행의 막대에 「지금 칸」을 강조색(`w`)으로 세운다(이슈 #1031). 이미 `w` 칸이 있으면(열린
    결정·카드) 그대로. 없으면(띄우기 기다림·막힘·권한 요청 등) 지금 칸(`c`)이 있으면 그 칸을, 없으면 마지막
    근거 단계까지에서 첫 빈 칸(`t`)을, 빈 칸이 없으면 마지막 근거 단계의 마지막 칸을 바꾼다. 근거 단계가 없으면(모두 점선) 아무 칸도 바꾸지 않는다.
    **원본을 고치지 않는다** — 단계는 캐시된 값일 수 있다."""
    if any("w" in cells for _n, cells in bar):
        return bar
    out = [[name, list(cells)] for name, cells in bar]
    for _n, cells in out:
        if "c" in cells:
            cells[cells.index("c")] = "w"
            return out
    seen = [i for i, (_n, cells) in enumerate(out) if any(x != "u" for x in cells)]
    if not seen or not out[seen[-1]][1]:
        return bar
    for _n, cells in out[:seen[-1] + 1]:          # 단계를 건너서 첫 빈 칸 — 뒤 단계로 간 태스크가 있어도
        if "t" in cells:
            cells[cells.index("t")] = "w"
            return out
    out[seen[-1]][1][-1] = "w"
    return out


def _dot(c):
    """행 왼쪽 점 칸(시안 v6 `.g`): 기다림·일함·끝남(✓)·넘김(↪, 다음 회차가 이어받은 지난 회차)·모름."""
    g = c.v.group
    if g in ("wait", "work"):
        return g
    if g == "ended" and c.sig.term and c.sig.rest:
        return "unk"                # 쉴 뿐 켜져 있다(이슈 #20729)
    if g == "ended":
        return "pass" if c.rnd.iid is not None and c.mine and c.rnd.bg != c.mine[-1].bg else "done"
    return "unk"


RESTING = {"idle": "쉬는 중", **machinewait.WORD}      # 일하는 중 묶음에 서지만 턴을 마치고 쉬는 종류와 그 낱말
STILL = ("quiet", *RESTING)              # 일하는 중 묶음에 서지만 움직이지 않는 종류


def mark(kinds, stale=False):
    """대화 목록(옛 「지금」도)의 상태 점(이슈 #20026 판단 16) — `kinds` 는 그 줄에 걸린 일하는 중 세션들의 판정 종류다. 하나라도 일하면
    초록 찬 점, 모두 쉬거나 머지·push 를 기다리면 흐린 찬 점(쉬는 세션과 같다), 모두 조용하거나 기다리면 본문색 빈 고리, 낡은 값(`stale_note` 가 서는 때)이거나 일하는지 못 물어본 줄은 흐린 빈 고리. 목록 값은
    늦게 와서 「나아가는 것을 봤다」(점과 테)와 움직임은 쓰지 않는다."""
    cls = ("open" if stale or not kinds else "" if all(k in RESTING for k in kinds)
           else "ink open" if all(k in STILL for k in kinds) else "ok")
    return f'<i class="{f"mk {cls}".strip()}" aria-hidden="true"></i>'


def _row(conn, c, now, cwd="", name=""):
    """판정 재료 → 목록 행 dict. 이슈 있는 행은 단계(`sessionsteps.steps_for`)로 막대·남은 수를 얻는다.
    `cwd` 는 이슈 없는 행만 싣는다(등록부 행의 작업 폴더, 못 읽으면 빈 글) — 이슈 없는 줄의 범위가 그 폴더의 저장소다(이슈 #20179 판 4).
    `name` 도 이슈 없는 행만 싣는다(`_name_of` — 등록부의 원래 세션 이름, 없으면 잡 state 의 이름). 제목(`title`)은 요약으로 바뀔 수 있어
    `batch-` 로 시작하는 배치 세션을 가르는 일(`flow._free_row`, 이슈 #20277)은 이 칸으로 한다."""
    import sessionsteps            # 순환 import 를 피한다 — sessionsteps 가 이 모듈을 쓴다
    rnd, sig, v = c.rnd, c.sig, c.v
    known = cost_known()
    view = cost_view(conn) if known else "usd"
    job = job_state(rnd.bg) if rnd.iid is None else None
    title = ((c.issue or {}).get("title") or "") if rnd.iid is not None else \
        str((job if isinstance(job, dict) else {}).get("name") or rnd.bg)
    row = {"key": rnd.bg[:8], "bg": rnd.bg, "sid": rnd.sid, "iid": rnd.iid, "title": title, "chat": tracker.is_chat(c.issue),
           "n": rnd.n, "gen": rnd.gen, "group": v.group, "kind": v.kind, "status": "",
           "cost": cost_cell(c, view) if known else "",
           "cost_round": round_text(c.mrow, view) if known else "",
           "cost_total": c.total if known else None, "run": "", "bar": [], "start": rnd.start,
           "rounds": c.total.rounds if c.total else 1, "cost_tip": "",
           "ended_at": _iso(c.end) if v.group == "ended" else "", "live": bool(sig.live),
           "wait_min": None, "steps": None, "g": _dot(c),
           # 끝난 모양(이슈 #1117) — 작업 흐름이 구획을 가르는 근거. flow_only 는 3일 창 밖이지만 흐름이 쓰는 행
           "ended": sig.ended, "last_state": sig.last_state, "job": sig.job, "job_at": _iso(sig.job_at),
           "last_at": _iso(sig.last_at), "detail": sig.detail, "want": sig.want, "flow_only": False,
           # 권한 요청(이슈 #20020) — `perm` 은 열린 요청(`with_perms` 가 캐시 밖에서 입힌다), `at` 은 이 행을 만든 시각, `after` 는
           # 권한 요청이 풀린 뒤의 이 행(등록부만 보고 perm 이라 한 행에만)
           "perm": None, "at": _iso(now), "after": None, "stop": sig.stop, "term": sig.term,
           # 한도 갈래의 까닭·시각(이슈 #20290) — 「계정 한도」 구획·세션 줄·알림 카드가 같은 판정을 읽는 근거
           "limit_why": sig.limit_why, "limit_at": sig.limit_at, "limit_resets": sig.limit_resets,
           "limit_window": sig.limit_window, "limit": None,
           # 회차의 출처와 발사 때 이름(이슈 #20277) — 머지 큐 수리 세션(`origin=repair`, `merge-<큐>-…`)을 이슈 행이 알아본다
           "origin": rnd.origin, "label": rnd.label,
           "pulse": c.pulse and dict(c.pulse, kind=v.kind)}        # `after` 행은 판정이 바뀐 뒤의 종류를 싣는다
    if v.kind == "decision":
        # 열린 결정이 없었다면의 판정(이슈 #20762) — 결정은 세션이 일하면서도 열려 있어, 이슈 목록이 도는 것과 멈춘 것을 이것으로 가른다
        row["under"] = list(verdict(sig._replace(open_decisions=())))
    if rnd.drv:
        row["drv"] = rnd.drv
    if sig.pc or rnd.pc:
        row["pc"] = sig.pc or rnd.pc        # 닿는지는 캐시 밖에서 잰다(`with_pcs`)
    if rnd.iid is None:
        import plainoutside        # 함수 안 — 대화 모듈을 끌고 온다
        row["cwd"] = cwd
        row["name"] = name or title
        if sig.term:                   # 잡이 없어 제목이 번호뿐이다
            row["title"] = sig.term["name"]
        row["talk"] = plainoutside.can(conn, rnd.sid)        # 「대화로 열기」(`open_form`)가 서나
    info = {"stop_min": _mins(now, c.end) if c.end else 0}
    asked = [d for d in (kst(t) for _d, t in sig.open_decisions) if d]
    if asked:
        info["open_decision_min"] = _mins(now, min(asked))
    if rnd.iid is not None:
        steps = sessionsteps.steps_for(conn, rnd, live=bool(sig.live), now=now, mrow=c.mrow)
        if v == ("wait", "relaunch"):
            steps = with_stop_wait(steps, now)
        info.update({k: steps.get(k) for k in ("remaining", "soon", "last_phase",
                                               "open_decision_phase", "open_card_min")})
        bar = steps.get("bar") or []
        row.update(bar=wait_bar(bar) if v.group == "wait" else bar, steps=steps,
                   run=run_text((steps.get("wait") or {}).get("run_min") or 0, bool(sig.live)))
    else:
        st = utc_to_kst((c.mrow or {}).get("started_at")) if c.mrow else None
        to = c.end if v.kind == "rest" and c.end else now
        row["run"] = run_text(_mins(to, st), v.kind != "rest") if st and sig.live else ""
        row["began"] = _iso(st) if st else ""        # 회차 장부에 없는 세션이라 `start` 가 빈다 — 기록이 말하는 시작(이슈 #20762)
    t = c.total
    if rnd.iid is not None and t is not None and t.rounds > 1:
        # 이슈 줄 시간도 비용처럼 전 회차 합이다(이슈 #20485 5-1) — 몇 회차인지는 `rounds`, 빠진 회차는 풀이(`cost_tip`)에 센다
        if t.run is not None:
            row["run"] = "합 " + run_text(t.run, bool(sig.live))
        if known:
            row["cost_tip"] = cost_tip(t, row["cost_round"])
    if info.get("open_card_min") is None:
        info["open_card_min"] = sig.block_min
    if sig.limit_why and (v.kind == "limit" or v.group == "ended" or v.kind == "relaunch"):
        # 한도·로그인 끊김으로 선 회차(산 것도 끝난 것도) — 판정 하나를 이슈 목록 구획·메뉴 수·이 상태 줄이 함께 읽는다(이슈 #20290)
        row["limit"] = _limit_case(conn, c, row, now)
        info["limit_line"] = limit_line(row["limit"]) if row["limit"] else ""
    row["status"] = status_line(v, sig, info)
    if sig.term and rnd.iid is None:
        row["status"] = (termend.rest_text(sig.term, now) if v.kind == "rest" else f"{termend.who(sig.term)} · "
                         + ("일하는지 모른다" if v.group == "unknown" else row["status"]))
    row["wait_min"] = _wait_min(v, sig, info)
    if v == ("wait", "perm"):
        s2 = sig._replace(block="busy", tempo="active" if sig.tempo == "blocked" else sig.tempo)
        row["after"] = _row(conn, c._replace(sig=s2, v=verdict(s2)), now, cwd, name)
    return row


# ── 열린 권한 요청 입히기(이슈 #20020) ─────────────────────────────────────────

PERM_LAG_S = 5                   # 답이 저장된 뒤 훅이 읽고(3초마다 묻는다) 등록부가 바뀌기까지
PERM_UNDER = ("card", "held", "limit")      # 이 물음이 먼저인 행에는 안 입힌다(`transcript.block` 의 차례와 같다)


def with_perms(conn, rows, now=None):
    """세션 행들에 열린 권한 요청(`permask.open_by_sid`, 조회 한 번)을 입힌 새 목록. **캐시 밖에서** 입힌다 — 행은 10초 넘게 묵을 수
    있는데 요청은 그 사이에 열리고 닫히고 맥박이 끊긴다.
    - 열린 요청이 있는 세션은 등록부가 `busy` 라 해도(subagent 의 요청, 훅이 기다리는 동안) `perm` 이고 기다린 분은 요청을 만든 때부터다.
      `perm` 칸에 승인 화면 경로(`path`, 못 찾으면 빈 글)와 명령 한 줄(`line`)을 싣는다.
    - 열린 요청 없이 `perm` 인 행(등록부가 그렇게 말했다)은 그대로 두되, 그 행을 만들기 전이나 막 뒤(`PERM_LAG_S`)에 이 세션의 요청이
      답을 받았거나 닫혔으면 등록부가 늦은 것이라 풀린 뒤의 행(`after`)으로 바꾼다.
    못 읽으면 입히지 않은 행을 그대로 낸다 — 이 줄 하나가 목록을 죽이지 않는다."""
    import permask                  # 함수 안 — permask 가 알림·화면 모듈을 끌고 온다
    if not any(r.get("sid") for r in rows):
        return rows
    at = (now or dt.datetime.now()).replace(microsecond=0)
    try:
        asks = permask.open_by_sid(conn, now=at)
        stale = [r["sid"] for r in rows if r.get("after") and r["sid"] and r["sid"] not in asks]
        closed = permask.closed_at(conn, stale) if stale else {}
        out, touched = [], False
        for r in rows:
            a = asks.get(r.get("sid") or "")
            if a is not None and (r["live"] or r["group"] == "unknown") and r["kind"] not in PERM_UNDER:
                m = max(0, _mins(at, kst(a["created_at"])) or 0)
                r = dict(r, group="wait", kind="perm", g="wait", status=perm_status(m), wait_min=m, bar=wait_bar(r["bar"]),
                         perm={"id": a["id"], "path": permask.perm_path(conn, a["id"]), "line": permask.one_line(a)})
                touched = True
            elif r.get("after") and closed.get(r["sid"]) and kst(r["at"]) and \
                    kst(closed[r["sid"]]) >= kst(r["at"]) - dt.timedelta(seconds=PERM_LAG_S):
                r, touched = r["after"], True
            out.append(r)
    except Exception as e:  # noqa: BLE001
        print(f"[sessionlist] 열린 권한 요청을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return rows
    return _ordered(out) if touched else rows


def with_pcs(rows):
    """다른 PC 의 세션 행에 지금 닿는지를 입힌 새 목록(이슈 #20676). **캐시 밖에서** 입힌다 — 행은 10초 넘게 묵는데 PC 는 그 사이에 끊기고
    돌아온다. 닿지 않는 PC 의 산 세션은 `lost` 와 `pc_note`(「w1 이 3분째 닿지 않는다 · 마지막 값」)·`pc_short`(폰 한 줄의 글)를 달고 상태 글이 「모름」이다. 묶음(`group`)은
    마지막 값 그대로 둔다 — 끝난 것으로 세지 않는다. 다른 PC 의 거울이 없으면 이름도 안 싣는다."""
    pcs = {r["pc"] for r in rows if r.get("pc")}
    if not pcs:
        return rows
    if not pcmark.far():
        return [{k: v for k, v in r.items() if k != "pc"} for r in rows]
    notes, short, out = {pc: pcmark.lost_text(pc) for pc in pcs}, {pc: pcmark.lost_short(pc) for pc in pcs}, []
    for r in rows:
        note = notes.get(r.get("pc")) if r.get("live") else ""
        out.append(dict(r, lost=True, pc_note=note, pc_short=short[r["pc"]], said=r["status"], status=f"{pcmark.UNKNOWN} · {note}", g="unk", pulse=None) if note else r)
    return out


def _ordered(rows):
    order = {g: i for i, (g, _n, _m) in enumerate(GROUP_HEAD)}
    return sorted(rows, key=lambda r: (order[r["group"]], _sort_key(r)))


def _cwd_of(rnd, live_bgs):
    """이슈 없는 회차의 등록부 작업 폴더 — 이슈 있는 회차나 등록부에 없는 세션은 빈 글(`_row` 가 이슈 없는 행에만 싣는다)."""
    return ((live_bgs.get(rnd.bg) or {}).get("cwd") or "") if rnd.iid is None else ""


def _name_of(rnd, live_bgs):
    """이슈 없는 회차의 등록부 세션 이름 — 이슈 있는 회차나 등록부에 없는 세션·이름 없는 행은 빈 글(`_row` 가 잡 이름으로 메운다)."""
    return ((live_bgs.get(rnd.bg) or {}).get("name") or "") if rnd.iid is None else ""


@workledger.shared_heads()      # 회차마다 저장소의 지금 커밋과 인계 ref 표를 다시 묻지 않는다(이슈 #20668)
def list_rows_with_hidden(conn, *, now=None, more=False):
    """세션 목록 행(spec 4.2). → (행, 맨 위 알림 `(제목, 사유, 까닭)`, 「더 보기」가 늘리는 행 수).

    후보 = 레지스트리의 산 세션 ∪ `issue_session` 에서 14일 안에 시작한 bg. bg 하나는 주 이슈의
    회차로 한 번만 선다. 끝난 세션은 끝난 시각이 3일(`more` 면 14일) 안인 것만 — 「상태 모름」도
    같은 잣대로 거른다(레지스트리를 못 읽은 날 14일치 회차가 다 서지 않게). agents 는 부르지 않는다."""
    now = now or dt.datetime.now()
    notes = []
    registry = _registry(notes, shown=True)
    live_bgs = {r["bg"]: r for r in registry or ()}
    bgs = list(tracker.session_bgs_since(conn, _iso(now - dt.timedelta(days=MORE_DAYS))))
    bgs += [b for b in live_bgs if b not in bgs]
    drvs = tracker.drivers_of_bgs(conn, live_bgs) if live_bgs else {}        # 이슈 없는 회차의 것 — 회차 행이 없어 발사 원장에서 한 번에 읽는다
    rounds, issues, cand = {}, {}, []
    for bg in bgs:
        iid = primary_issue(conn, bg)
        if iid is not None:
            if iid not in rounds:
                rounds[iid] = rounds_of(conn, iid)
                issues[iid] = tracker.get(conn, iid)
            rnd = next((r for r in rounds[iid] if r.bg == bg), None)
            if rnd is not None:
                sid = rnd.sid or (live_bgs.get(bg) or {}).get("sid", "")
                cand.append((rnd._replace(sid=sid), issues[iid], rounds[iid]))
                continue
        # 이슈가 없거나, 주 이슈에 회차가 없는 세션(배치 잡이 띄운 세션 — 이슈 #1031). 살아 있을 때만 행이다.
        if bg in live_bgs:
            rnd = Round(None, 0, 0, bg, live_bgs[bg]["sid"], "", "", "", drv=drvs.get(bg, ""))
            cand.append((rnd, None, [rnd]))
    # 이슈 행은 전 회차 합을 내므로 그 이슈의 모든 회차 세션을 한 번에 묻는다(이슈 #20209)
    mangru = sessionref_by_id(list(dict.fromkeys(s for rnd, _i, mine in cand for s in mine_sids(mine, rnd))))
    cutoff = now - dt.timedelta(days=MORE_DAYS if more else ENDED_DAYS)
    # 이 벌 세션 판정은 이슈 없는 회차(끄기 단추가 설 수 있는 행)가 있을 때만 짓는다 — 다른 벌 DB 를 괜히 열지 않게
    owner = _mine(conn) if any(rnd.iid is None for rnd, _i, _m in cand) else None
    out, hid = [], []
    for rnd, issue, mine in cand:
        at = pcmark.as_of((live_bgs.get(rnd.bg) or {}).get("pc"), now)
        c = _context(conn, rnd, issue, mine, registry=registry, live_bgs=live_bgs, mangru=mangru, now=at,
                     owner=owner)
        # 마치고 쉬는 산 세션은 며칠이 지나도 남긴다 — 프로세스가 자리를 쥐고 있고, 끌 자리가 이 행이다(이슈 #20052)
        if c.v.group in ("ended", "unknown") and c.v.kind != "rest" and c.end is not None and c.end < cutoff:
            if c.v in NEXT_ROUND:
                # 열린 이슈의 최신 회차는 3일 칼을 받지 않는다(이슈 #1117, spec 1113 §4.1 f1) — 14일 후보 창 안이면
                # 작업 흐름이 「최근 끝남」·대기에 싣는다. 세션 목록 화면은 지금처럼 그리지 않는다(`render_list`)
                row = _row(conn, c, at, _cwd_of(rnd, live_bgs), _name_of(rnd, live_bgs))
                row["flow_only"] = True
                out.append(row)
                continue
            hid.append({"group": c.v.group, "iid": rnd.iid, "n": rnd.n})
            continue
        out.append(_row(conn, c, at, _cwd_of(rnd, live_bgs), _name_of(rnd, live_bgs)))
    out = latest_ended_per_issue(out)
    # 「더 보기 N」은 `more=1` 에서 늘어나는 행 수다(이슈 #1040 리뷰) — 그 화면도 같은 묶기를 거치므로 셈도 묶기에
    # 맡긴다. 손으로 세면 숨긴 상태 모름 회차가 같은 이슈의 끝난 행을 밀어내는 경우(행이 바뀌기만 한다)를 놓친다.
    # 흐름 전용 행(flow_only)은 그 화면에 안 서므로 「더 보기」 몫이다
    hidden = len(latest_ended_per_issue(out + hid)) - sum(1 for r in out if not r["flow_only"])
    out = _ordered(out)
    if out and cost_known() and all(r["cost"] == COST_PENDING for r in out):
        notes.append(("비용 못 읽음", "mangru 세션 색인에 행이 없거나 못 읽었다",
                      f"「{COST_PENDING}」은 0원이 아니다"))
    return out, notes, hidden


def latest_ended_per_issue(rows):
    """끝난 세션은 이슈마다 최신 회차 한 행(이슈 #1040). 회차마다 한 행이면 최근 3일 52행 가운데 서로 다른
    이슈가 31개뿐이라 같은 이슈가 여덟 번까지 겹쳤다. 같은 이슈가 다른 묶음(나를 기다림·일하는 중·상태 모름)에
    이미 서 있으면 그 이슈의 끝난 행은 모두 뺀다. 뺀 회차는 펼친 안 「회차 1 → 회차 2」 줄(`render_steps`)이 잇고,
    「더 보기」 수(기간 밖)에는 넣지 않는다 — 기간 안이라 숨긴 것이 아니다. 이슈 없는 행은 그대로 둔다."""
    standing = {r["iid"] for r in rows if r["group"] != "ended" and r["iid"] is not None}
    latest = {}
    for r in rows:
        if r["group"] == "ended" and r["iid"] is not None and r["iid"] not in standing:
            if r["iid"] not in latest or r["n"] > latest[r["iid"]]["n"]:
                latest[r["iid"]] = r
    return [r for r in rows if r["group"] != "ended" or r["iid"] is None or latest.get(r["iid"]) is r]


def context_for(conn, key, *, now=None):
    """bg id(앞 8자) 하나의 판정 재료 — 펼친 조각·찾은 회차·띄우기가 쓴다. 없으면 None."""
    now = now or dt.datetime.now()
    if not claude_run.is_bg_id(key):
        return None
    hit = conn.execute("SELECT bg_id FROM issue_session WHERE bg_id=? OR bg_id LIKE ?"
                       " ORDER BY created DESC LIMIT 1", (key, key + "%")).fetchone()
    notes = []
    registry = _registry(notes)
    live_bgs = {r["bg"]: r for r in registry or ()}
    if hit is not None:
        rnd, issue = round_of_bg(conn, hit["bg_id"])
        if rnd.iid is not None:
            mine = rounds_of(conn, rnd.iid)
            sid = rnd.sid or (live_bgs.get(rnd.bg) or {}).get("sid", "")
            rnd = rnd._replace(sid=sid)
            mangru = sessionref_by_id(mine_sids(mine, rnd))
            return _context(conn, rnd, issue, mine, registry=registry, live_bgs=live_bgs,
                            mangru=mangru, now=pcmark.as_of((live_bgs.get(rnd.bg) or {}).get("pc"), now)), notes
    live = next((r for b, r in live_bgs.items() if b.startswith(key)), None)
    if live is None:
        return None
    rnd = Round(None, 0, 0, live["bg"], live["sid"], "", "", "", drv=tracker.driver_of_bg(conn, live["bg"]))
    mangru = sessionref_by_id([rnd.sid] if rnd.sid else [])
    return _context(conn, rnd, None, [rnd], registry=registry, live_bgs=live_bgs,
                    mangru=mangru, now=pcmark.as_of(live.get("pc"), now), owner=_mine(conn)), notes


def is_resting(bg):
    """이슈 없는 이 세션이 **지금** 일을 마치고 쉬나 — 화면의 「끝남」과 같은 판정을 새로 잰다. CLI 목록의 `state` 는 백그라운드 셸이
    도는 세션도 `done` 이라 이 자리에 못 쓴다(펼친 화면의 끄기 폼은 몇 시간 묵을 수 있다)."""
    conn = tracker.connect()
    try:
        got = context_for(conn, bg)
    finally:
        conn.close()
    return got is not None and got[0].v.kind == "rest"


def sessionref_by_id(sids):
    import sessionref
    return sessionref.get().by_id(sids) if sids else {}


def list_rows(conn, *, now=None, more=False):
    rows, notes, _hidden = list_rows_with_hidden(conn, now=now, more=more)
    return rows, notes


def _find_text(r):
    """거르기 칸(이슈 #20007 판 4)이 보는 글 — 세션 id 앞 8자와 제목. 이슈 번호는 글이 아니라 번호(`data-ids`)로 맞춘다."""
    return f'{r["key"]} {r["title"]}'


def _head_html(r):
    """행의 첫 줄 — `#번호 제목`. 일반 대화(이슈 #20544)는 번호 없이 이름이 대화로 가는 링크다."""
    if r["iid"] is None:
        return f'{ui.esc(r["title"])} <span class="sl-free">이슈 없음</span>'
    if r.get("chat"):
        return f'<a href="{ui.base()}/talk/{int(r["iid"])}">{ui.esc(r["title"])}</a>'
    return f'<a href="{ui.base()}/issues/{int(r["iid"])}">#{int(r["iid"])}</a> {ui.esc(r["title"])}'


def _row_html(r, open_html=None):
    head = _head_html(r)
    nth = ("" if r["iid"] is None else
           f'{r["n"]}회차' + (f' · {r["gen"]}세대' if r["gen"] >= 2 else "") + " · ")
    bar = "".join(f'<b class="sl-pg" style="flex:{max(1, len(cells))}">'
                  + "".join(f'<i class="{"" if c == "t" else ui.esc(c)}"></i>' for c in cells) + "</b>"
                  for _name, cells in r["bar"])
    if r["group"] == "work" and r.get("kind") not in machinewait.WORD and not any("c" in cells for _name, cells in r["bar"]):
        # 지금 칸이 없는 일하는 중 행(머지 뒤 남은 세션·이슈 없는 세션)도 막대가 움직이게 빗금 꼬리 하나(이슈 #1040)
        bar += '<b class="sl-pg sl-tail"><i class="c"></i></b>'
    g = r.get("g") or {"wait": "wait", "work": "work", "ended": "done"}.get(r["group"], "unk")
    dot = (f'<span class="sl-g {ui.esc(g)}" aria-hidden="true">'
           + ('<span class="sl-pulse"></span>' if g == "work" else "") + "</span>")
    status = ui.esc(r["status"])
    lost = bool(r.get("lost"))
    if r["group"] == "wait" and not lost:
        status = f'<span class="sl-hot">{status}</span>'
    tip = COST_PENDING_TITLE if r["cost"] == COST_PENDING else cost_tip(r.get("cost_total"), r.get("cost_round"))
    cost_title = f' title="{ui.esc(tip)}"' if tip else ""
    op = open_html is not None
    still = " data-quiet" if r["group"] == "work" and (lost or r.get("kind") in STILL) else ""     # 조용함은 안 움직인다(이슈 #20026)
    return (f'<div class="sl-item{" lost" if lost else ""}{" open" if op else ""}" data-key="{ui.esc(r["key"])}"'
            f' data-grp="{ui.esc(r["group"])}"{still} data-ids="{"" if r["iid"] is None else int(r["iid"])}"'
            f' data-title="{ui.esc(_find_text(r))}">'
            f'<div class="sl-row" role="button" tabindex="0" aria-expanded="{"true" if op else "false"}">'
            f'{dot}<span class="sl-t" data-wd-name>{head}</span>'
            f'<span class="sl-cost"{cost_title}>{ui.esc(r["cost"])}</span>'
            f'<span class="sl-s">{"" if lost else pcmark.label(r.get("pc"))}{ui.driver_mark(r.get("drv"))}{ui.esc(nth)}{status}</span>'
            f'<span class="sl-run">{ui.esc(r["run"])}</span>'
            f'<span class="sl-bar">{bar}</span></div>'
            + (f'<div class="sl-ex">{open_html}</div></div>' if op else '<div class="sl-ex" hidden></div></div>'))


def _is_old_relaunch(r):
    return r["kind"] == "relaunch" and (r["wait_min"] or 0) > OLD_RELAUNCH_MIN


def _matches(r, q):
    return not r.get("flow_only") and tracker.filter_match(q, _find_text(r), (r["iid"],))


def _narrow(rows, hidden, more, q, now):
    """거르기 글 `q` 로 좁힌 목록(이슈 #20007 판 4) → (행, 「더 보기」 수, 전체 수, 모으는 중인가). 글이 없으면 받은
    그대로이고 전체 수는 None 이다.

    전체는 「더 보기」가 닿는 끝, 곧 14일 목록에서 걸린 수다 — 지금 창(3일)만 세면 칸의 0 이 무엇을 셌는지 알 수 없다(판단 45).
    14일 목록이 없으면 전체 수는 None(칸은 「n건+」)이고, 숨긴 행이 있으면 「더 보기」 수도 None 이다(수 없이 그린다).

    14일 목록은 기다리지 않는다(`wait=False`) — 캐시는 답·상태 바꾸기마다 지워지고(`drop_list_cache`) 첫 조립은 수십 초까지
    간다(2026-12-07 DB 사본 실측 34초, 세션 제공자 없이). 기다리면 3일 안의 행까지 늦고, 치다 쉴 때마다 같은 조립이 겹쳐 돈다."""
    if not q:
        return rows, hidden, None, False
    mine = [r for r in rows if _matches(r, q)]
    if more:
        return mine, 0, len(mine), False
    unknown = None if hidden else 0
    try:
        (wide, _notes, _hidden), note = _assembled(True, now, wait=False)
    except Exception as e:  # noqa: BLE001 — 지금 창의 행은 그대로 낸다, 전체 수만 모른다
        print(f"[sessionlist] 거르기 전체 수 못 셈: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return mine, unknown, None, False
    state = list_state(note)
    if state != "ok":
        return mine, unknown, None, state == "pending"
    n = sum(1 for r in wide if _matches(r, q))
    return mine, max(0, n - len(mine)), max(n, len(mine)), False


def _lost_line():
    """목록 머리의 닿지 않는 PC 한 줄(이슈 #20676) — 모두 닿거나 다른 PC 의 거울이 없으면 빈 글."""
    text = pcmark.lost_line()
    return f'<p class="sl-lost" role="status">{ui.icon("cloud_off")}<span>{ui.esc(text)}</span></p>' if text else ""


def _mark(total, q, pending=False):
    """목록 안쪽 맨 앞 표지 — 이 조각이 거른 글(`data-q`)과 그 글로 센 전체 수(안 셌거나 못 셌으면 빈 글). `talklist._total` 과
    같은 꼴이고 칸 안 「세션 n건」이 읽는다(web/filterbox.js `paged`). `pending` 이면 전체를 아직 모으는 중이라 화면이 5초 뒤 다시 받는다."""
    return (f'<i hidden data-wd-total="{"" if total is None else int(total)}" data-q="{ui.esc(q)}"'
            f'{" data-pending" if pending else ""}></i>')


def render_list(rows, *, more_hidden, more=False, open_key="", open_html=None, q="", total=None):
    """묶음 넷(빈 묶음은 안 그린다)과 「더 보기 N ▸」(`more_hidden` 이 None 이면 수 없이). `open_key` 행은 펼친 채(`open_html`)로
    그린다. 3일 창 밖의 흐름 전용 행(`flow_only`, 이슈 #1117)은 그리지 않는다 — 「더 보기」가 센다.
    `q`·`total` 은 거르기 글과 전체 수다(행은 `_narrow` 가 이미 좁혔다). 거르는 동안 「오래 끊긴 회차」는 열린 채로 그린다."""
    rows = [r for r in rows if not r.get("flow_only")]
    html = chips = ""
    for g, name, mean in GROUP_HEAD:
        mine = [r for r in rows if r["group"] == g]
        if not mine:
            continue
        mean = mean.format(days=MORE_DAYS if more else ENDED_DAYS)
        old = [r for r in mine if g == "wait" and _is_old_relaunch(r)]
        old_keys = {r["key"] for r in old}
        body = "".join(_row_html(r, open_html if r["key"] == open_key else None)
                       for r in mine if r["key"] not in old_keys)
        if old:
            op = " open" if q or any(r["key"] == open_key for r in old) else ""
            body += (f'<details class="sl-old"{op}><summary>{OLD_FOLD.format(n=len(old))}</summary>'
                     + "".join(_row_html(r, open_html if r["key"] == open_key else None) for r in old)
                     + "</details>")
        html += (f'<section id="sl-g-{g}" class="sl-grp sl-{g}"><h2 class="sl-sec">{name} <b>{len(mine)}</b>'
                 f' <span>· {mean}</span></h2><div class="sl-list" data-rows>{body}</div></section>')
        chips += f'<a class="{g}" href="#sl-g-{g}">{name} <b>{len(mine)}</b></a>'
    if chips:
        # 맨 위 묶음 요약 칩(이슈 #1040) — 끝난 세션이 길 때 수를 먼저 보고 그 묶음으로 내려간다
        html = f'<div class="sl-chips" role="navigation" aria-label="묶음">{chips}</div>' + html
    none = bool(q) and not rows and total == 0
    if not rows and not q:
        html += ui.empty(EMPTY)
    # 이 글로 거른 결과의 꼬리 — 글을 고친 뒤 새 조각이 올 때까지 web/sessions.js 가 숨긴다(옛 글의 다음 쪽이다)
    tail = ui.empty(EMPTY_RECENT) if q and not rows and not none else ""
    if more_hidden or more_hidden is None:
        # `more` 가 있으면 옛 대화 주소로 읽히지 않는다(`talklist.legacy_redirect`) — `view=rounds` 없이 글을 실어도 된다
        qs = "&q=" + urllib.parse.quote(q, safe="").replace("~", "%7E") if q else ""
        num = "" if more_hidden is None else f" {int(more_hidden)}"
        tail += f'<p class="sl-more"><a data-keepq href="{ui.base()}/sessions?more=1{ui.esc(qs)}">더 보기{num} ▸</a></p>'
    if tail:
        html += f'<div data-sl-tail>{tail}</div>'
    return html + ui.filter_zero("세션이", q if none else "")


def _assembled(more, now, *, wait=True):
    """`_assembled_base` 의 행에 열린 권한 요청을 입힌 것(`with_perms`) — 세션 행을 읽는 화면은 모두 이것을 부른다."""
    (rows, notes, hidden), stale = _assembled_base(more, now, wait=wait)
    if any(r.get("live") or r.get("group") == "unknown" for r in rows):
        conn = tracker.connect()
        try:
            rows = with_perms(conn, rows, now)
        finally:
            conn.close()
    return (with_pcs(rows), notes, hidden), stale


def _list_fetch(more, now=None):
    def fetch():
        conn = tracker.connect()
        try:
            got = list(list_rows_with_hidden(conn, now=now, more=more))
        finally:
            conn.close()
        tailfacts.save()        # 새로 읽은 기록의 답을 남긴다 — 다시 뜬 콘솔의 첫 조립이 쓴다(이슈 #20664)
        return got
    return fetch


def list_started():
    """세션 목록 캐시를 모으기 시작한 때(`cache.started` — 없으면 None, 모르면 0.0). 파일을 읽지 않는다."""
    return cache.started("sl-list-0")


def list_busy():
    return cache.refreshing(["sl-list-0"])


def list_failed():
    """마지막 뒤 갱신이 실패했나 — 쓰기가 캐시를 지워 버린 것(`drop_list_cache`)은 실패가 아니다."""
    return cache.fail_info("sl-list-0") is not None


def refresh_list():
    """세션 목록을 요청 밖에서 지금 다시 모은다 — 10초 신선 판정과 늦춤(`LIST_LAG_S`)을 건너뛴다. 부르는 쪽이 간격을 지킨다."""
    cache.refresh("sl-list-0", _list_fetch(False), LIST_TTL_S, LIST_LAG_S)


_KNOWN = (None, frozenset(), 0)  # 지난번 본 (DB 자리, 산 세션 번호들, 마지막 회차 행 번호)
_KNOWN_LOCK = threading.Lock()


def _look_for_new():
    """지난번 본 뒤로 돌기 시작한 세션이나 새 회차가 있으면 캐시를 비운다(이슈 #20676) — 띄운 사람이 10초 기한과 늦춤을 기다리지 않게. 뜬 것이
    없으면 등록부와 행 번호 하나만 읽고 만다(1ms). 등록부에 서는 때와 이슈에 붙는 때가 달라 둘 다 본다. 못 읽은 것은 지난번 값으로 친다.
    누른 자리에서 비우지 않는 까닭: 배치나 명령이 띄운 것은 다른 프로세스라 여기 쥔 옛 목록(`_KEPT`)을 못 만진다. 다른 PC 가 없으면 SQL 이 안 는다는
    약속의 정한 예외다 — 목록이 새 세션을 바로 아는 것은 이 PC 에도 이롭다."""
    global _KNOWN
    with _KNOWN_LOCK:
        where, bgs, last = _KNOWN
        first = where != tracker.DB_PATH
        rows = _registry([], shown=True, broken=(torn := []))
        live = bgs if rows is None else frozenset(r["bg"] for r in rows) | (bgs if torn else frozenset())      # 쓰는 중인 파일의 세션은 빠져 있다
        try:
            conn = tracker.connect_ro(busy=1)
            try:
                top = conn.execute("SELECT COALESCE(MAX(id), 0) FROM issue_session").fetchone()[0]
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            top = last
        if first and rows is None:
            return                      # 기준이 없다 — 다음에 읽은 것을 기준으로 삼는다
        _KNOWN = (tracker.DB_PATH, live, top)
        if not first and (live - bgs or top > last):
            drop_list_cache(keep=True)


def _assembled_base(more, now, *, wait=True):
    """((행, 알림, 숨긴 수), 낡음 알림 HTML). `now` 를 준 호출(시험)은 캐시를 건너뛴다. 캐시 10초(spec 6.2) —
    만료 뒤 갱신은 백그라운드 스레드라 fetch 가 자기 연결을 열고 닫는다. 실패는 캐시하지 않는다.
    백그라운드 갱신이 계속 실패하면 캐시는 낡은 값을 조용히 낸다 — 그때는 나이가 유일한 신호라(cache.py
    `_refresh_async`) 낡음 알림을 함께 낸다.

    `wait=False`(작업 흐름, 이슈 #1082): 캐시가 아예 없으면(첫 기동, 7일 청소 뒤) 조립(4~5초)을 기다리지 않고
    백그라운드로 걸어 둔 채 빈 행과 「모으는 중」 알림(`PENDING`)을 준다 — 맨 `/issues` 의 첫 방문이 세션 목록
    조립을 통째로 기다리지 않게. 세션 목록 화면은 기다린다(그 화면은 세션 행이 본문 전부다).
    상태 바꾸기가 캐시를 비운 직후(`drop_list_cache(keep=True)`, 이슈 #20314)면 빈 행 대신 비우기 전 목록과 숨은 재조회
    표식(`KEPT`)을 준다 — 이미 그린 목록이 알림과 빈 세션 칸으로 밀렸다가 돌아오지 않게."""
    fetch = _list_fetch(more, now)
    if now is not None:
        return fetch(), ""
    name = f"sl-list-{int(more)}"
    _look_for_new()
    if not wait:
        hit = cache.cached_nowait(name, fetch, ttl=LIST_TTL_S, lag=LIST_LAG_S)
        if hit is None:
            fails = cache.fail_info(name)
            if fails and fails[0] >= PENDING_FAIL_N:
                return ([], [], 0), pending_failed(*fails)
            kept = _kept(name)
            if kept is not None:
                return kept, KEPT
            return ([], [], 0), PENDING
        _KEPT.pop(name, None)           # 다시 모았다 — 쥔 옛 목록은 더 낼 일이 없다
        got, age, err, _refreshing = hit
        return got, stale_note(age, err, on_bar=not more)
    got, age, err, _refreshing = cache.cached(name, fetch, ttl=LIST_TTL_S, lag=LIST_LAG_S)
    return got, stale_note(age, err)


def list_taken():
    """세션 목록 캐시(`_assembled(False, None)`)를 모으기 시작한 때로 쳐도 되는 시각(지역 시각) — 캐시가 없으면 None. 캐시의 시각은
    모으기가 끝난 때라 `ASSEMBLE_SLACK_S` 를 뺀다. 갱신이 계속 실패하면 몇 시간 전일 수 있다(`stale_note`). 목록을 읽기 **전에**
    부른다 — 그 사이 새로 모아도 더 이른 시각이라 「모른다」 쪽으로만 틀린다."""
    hit = cache.load("sl-list-0", ttl=float("inf"))
    return None if hit is None else dt.datetime.now() - dt.timedelta(seconds=hit[1] + ASSEMBLE_SLACK_S)


def list_old():
    """세션 목록 캐시가 신선 기한(`LIST_TTL_S`)을 넘겼거나 없는가 — 파일만 읽는다. 목록을 읽기 **전에** 부른다. 읽고 나면 뒤 갱신이
    이미 새 값을 썼을 수 있다."""
    return cache.load("sl-list-0", ttl=LIST_TTL_S) is None


def _list_stat():
    try:
        return os.stat(cache._path("sl-list-0"))
    except OSError:
        return None


def list_age(now):
    """세션 목록 캐시의 (나이 초 | None, 다시 모으기 오류 글) — 상태 표시줄 몫(이슈 #20109). 캐시가 없거나 시계가 거꾸로 갔으면 나이가
    None, 마지막 뒤 갱신이 성공했으면 오류가 빈 글이다. 파일 시각만 보고 **갱신을 걸지 않는다**. `now` 는 epoch 초."""
    st, fail = _list_stat(), cache.fail_info("sl-list-0")
    age = None if st is None else int(now - st.st_mtime)
    return (None if age is None or age < 0 else age), (fail[1] if fail else "")


_LIVE_N = (None, None)           # (캐시 파일의 시각·크기, 산 세션 수)


def list_live_n():
    """캐시에 든 목록의 산 세션 수 — 목록이 없거나 그 목록이 등록부를 못 읽었으면 None. 갱신을 걸지 않고, 파일이 그대로면 다시 풀지
    않는다(5초마다 묻는데 목록이 수백 KB 다)."""
    global _LIVE_N
    st = _list_stat()
    if st is None:
        return None
    sig = st.st_mtime_ns, st.st_size
    if _LIVE_N[0] != sig:
        hit = cache.load("sl-list-0", ttl=float("inf"))
        if hit is None:                 # 그 사이 지워졌거나 시계가 어긋났다 — 기억하지 않고 다음에 다시 푼다
            return None
        live = live_rows(hit[0][0], hit[0][1])
        _LIVE_N = sig, None if live is None else len(live)
    return _LIVE_N[1]


LIST_NAMES = ("sl-list-0", "sl-list-1")
KEEP_S = 60                      # 비우기 전 목록을 쥐어 두는 끝 — 다시 모으기가 이보다 길면 「모으는 중」으로 돌아간다
_KEPT = {}                       # 캐시 이름 → (비우기 전 값, 쥔 때 monotonic 초) — `drop_list_cache(keep=True)` 가 채운다


def _kept(name):
    """쥔 옛 목록(`KEEP_S` 안) — 없거나 지났으면 None."""
    got = _KEPT.get(name)
    if got is None or time.monotonic() - got[1] > KEEP_S:
        _KEPT.pop(name, None)
        return None
    return got[0]


def drop_list_cache(keep=False):
    """세션 목록 캐시(`_assembled` 의 `sl-list-0`·`sl-list-1`)를 지운다 — 답·밀어 두기·되돌리기·상태 바꾸기 같은
    쓰기가 성공한 뒤 부른다. 안 지우면 10초 캐시 동안 「결정 대기」 행이 옛 값으로 남는다(이슈 #20004 설계 2.4).
    쓰기는 이미 저장됐다 — 지우기를 못 해도 요청은 그대로 가고 캐시는 TTL 이 거둔다(`decisions._clear_soon` 과
    같은 판단). 부르는 쪽은 함수 안에서 `import sessionlist` 한다(순환 회피).

    keep: 지우기 전 목록을 `KEEP_S` 동안 쥐어 둔다(이슈 #20314). 기다리지 않는 자리(`_assembled_base(wait=False)` — 작업
    흐름)가 다시 모일 때까지 빈 행과 「모으는 중」 알림 대신 그 목록을 숨은 재조회 표식(`KEPT`)과 함께 낸다 — 알림(64px)과
    빈 세션 칸(「내 차례」 행이 「진행 중」으로 옮겨 구획 머리가 빠진다)이 이미 그린 목록을 밀었다가 5초 재조회 뒤 되돌렸다.
    상태 바꾸기·닫기 취소만 쓴다 — 바뀐 것은 트래커 상태라 행은 DB 에서 새로 읽고, 세션 칸만 다시 모일 때까지 옛 값이다.
    keep 없는 비우기(결정 답 등)는 쥔 목록도 버린다 — 옛 「결정 대기」를 되살리지 않게. 세션 목록 화면(`wait=True`)은
    쥔 목록을 보지 않고 그대로 기다린다."""
    held = {}
    if keep:
        for n in LIST_NAMES:
            try:
                hit = cache.load(n, ttl=float("inf"))
            except Exception:  # noqa: BLE001 — 못 읽으면 쥐지 않는다(종전처럼 「모으는 중」)
                hit = None
            if hit is not None:
                held[n] = (hit[0], time.monotonic())
    else:
        _KEPT.clear()
    _KEPT.update(held)              # 그새 또 비웠으면(파일 없음) 앞서 쥔 값을 그대로 둔다
    try:
        cache.invalidate(*LIST_NAMES)
    except Exception as e:  # noqa: BLE001
        print(f"[sessionlist] 세션 목록 캐시 못 지움: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


# 세션 목록을 아직 한 번도 못 모은 자리(`_assembled(wait=False)`)의 알림. `data-pending` 은 `web/flow.js` 가 보고
# 30초를 기다리지 않고 몇 초 뒤 목록을 다시 받는다.
PENDING = ('<div data-pending>' + ui.alert("세션 상태를 모으는 중이다", "처음 여는 목록이라 세션 목록이 아직 없다",
                                           "세션 칸과 묶음은 몇 초 뒤 다시 받을 때 채워진다") + '</div>')
# 상태 바꾸기가 비운 뒤 쥔 옛 목록을 낼 때의 표지(이슈 #20314) — 알림 없이 `web/flow.js` 의 5초 재조회 표식만 숨겨 둔다.
# 값은 있으니 `list_state` 는 「ok」다
KEPT = '<div data-pending hidden></div>'
# 백그라운드 조립이 이만큼 잇달아 실패하면 「모으는 중」 대신 실패를 말한다. `data-pending` 이 없어 flow.js 의 5초 재조회도
# 멈추고, 30초 갱신이 다시 조립을 건다.
PENDING_FAIL_N = 2


PENDING_FAIL_TITLE = "세션 상태를 모으지 못했다"


def pending_failed(n, err):
    return ui.alert(PENDING_FAIL_TITLE, f"세션 목록 조립이 {n}번 잇달아 실패했다: {err}",
                    "세션 칸과 묶음은 비어 있다 — 30초 뒤 다시 받을 때 또 모은다. 계속되면 세션 목록 화면에서 오류를 본다")


def list_state(note):
    """`_assembled` 가 준 알림 → 세션 상태를 아는가. `pending`(첫 수집 중)·`failed`(잇달아 실패)·`ok`(낡음 알림 포함 —
    값은 있다). 옛 「지금」 재료(`now_model.build`, 이슈 #1214)는 앞 둘이면 세션 행이 0이라 멈춤·돌고 있음을 내지 않는다."""
    if note == PENDING:
        return "pending"
    if note and PENDING_FAIL_TITLE in note:
        return "failed"
    return "ok"


def stale_note(age, err, *, on_bar=False):
    """목록이 TTL 을 한참 넘긴 값이거나(갱신이 계속 실패) 갱신 오류를 실은 값이면 그 나이를 알린다.
    만료 직후 SWR(곧 새 값이 끼워진다)은 알리지 않는다. 한 줄 칩이다(이슈 #2320) — 빨간 상자는 폰에서 목록 위
    세 줄을 먹어 봐야 할 행을 밀어냈다. 사유는 칩을 눌러 펼친다.

    on_bar: 상태 표시줄의 세션 칸이 말하는 목록(`sl-list-0`, `list_age`)을 빌려 쓰는 화면의 칩. 14일 목록(`sl-list-1`)과 세션 목록 화면은
    아니다 — 앞은 표시줄이 안 보는 파일이고 뒤는 그 출처의 화면이다. 그 칸이 경고할 때(`BAR_OLD_S` 를 넘겼거나 오류)만 칩에 표식을 단다
    (`ui.stale_chip`) — 그 전에 감추면 낡음을 말하는 곳이 없다."""
    if age is None or (age < STALE_AFTER_S and not err):
        return ""
    label = f"{age // 3600}시간 전 값" if age >= 3600 else f"{max(1, age // 60)}분 전 값"
    return ui.stale_chip(f"세션 목록 {label} · {'갱신 실패' if err else '새로고침 중'}",
                         err or "목록 갱신이 끝나지 않았다",
                         "묶음과 상태는 그 시점 것이다 — 지금 상태가 아닐 수 있다",
                         on_bar=on_bar and (bool(err) or age > BAR_OLD_S))


def _more(q):
    return (q.get("more") or [""])[0] == "1"


def render_list_fragment(q, *, now=None):
    """30초 재조회와 거르기 칸의 서버 맞춤이 함께 받는 조각(web/sessions.js) — `#sl` 안쪽만, `q` 로 거른다. 실패는 조각 모양
    alert 이고 표지는 그때도 싣는다(표지 없는 답은 다른 쪽이 온 것이라 화면이 버린다)."""
    more, flt = _more(q), _q1(q, "q").strip()
    try:
        (rows, notes, hidden), stale = _assembled(more, now)
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return _mark(None, flt) + ui.alert("세션 목록을 만들 수 없다", str(e) or e.__class__.__name__)
    rows, hidden, total, pending = _narrow(rows, hidden, more, flt, now)
    return _mark(total, flt, pending) + stale + _lost_line() + render_list(rows, more_hidden=hidden, more=more, q=flt, total=total)


def _q1(q, k):
    return (q.get(k) or [""])[0]


def _open_step(q):
    step = _q1(q, "step")
    return int(step) if step.isdecimal() and len(step) < 4 else None


def _perm_box(row):
    """펼친 조각 머리의 권한 요청 한 줄 — 명령과 「승인 화면」. 승인·거절은 그 화면에서만 한다. 주소를 모르면 빈 글."""
    p = row.get("perm") or {}
    if not p.get("path"):
        return ""
    return (f'<p class="sl-perm"><code>{ui.esc(p.get("line") or "")}</code>'
            f'<a class="btn sm" href="{ui.esc(ui.addr(p["path"]))}"{ui.tip(PERM_TIP)}>{ui.icon(PERM_ICON)} {PERM_LABEL}</a></p>')


STOP_LABEL = "세션 끄기"
STOP_PATH = "/sessions/stop"


def stop_ask(row, now=None):
    """끄기 전에 묻는 글 — 세션이 지금 무엇을 하는지부터 말한다. 터미널에서 연 세션은 판단할 거리를 더 적는다(`termend.ask`)."""
    if row.get("term"):
        return termend.ask(row["term"], now or dt.datetime.now())
    g, k = row.get("group"), row.get("kind")
    if k == "rest":
        what = "일을 마친 세션이다."
    elif g == "wait":
        what = "답을 기다리는 세션이다. 끄면 하던 일이 여기서 멈춘다."
    elif (g, k) == ("work", "quiet"):
        what = "일을 마치지 않았고 지금은 조용하다. 끄면 하던 일이 멈춘다."
    elif (g, k) == ("work", "idle"):
        what = "턴을 마치고 쉬는 세션이다."
    elif g == "work":
        what = "지금 일하는 중이다. 끄면 하던 일이 멈춘다."
    else:
        what = "일하는 중인지 확인하지 못했다. 일하는 중이면 하던 일이 멈춘다."
    return f'「{row.get("title") or row.get("bg") or ""}」 — {what} 대화 기록은 남는다. 끌까?'


def stop_form(row, token, *, back="", cls="", now=None):
    """이슈 없는 백그라운드 세션(이슈 #20052)과 터미널에서 연 세션(이슈 #20729)의 끄기 폼 — 이슈 목록 시트와 세션 화면이 같이 쓴다. 끌 수 없는
    행은 빈 글. 터미널 세션은 확인 글이 말한 프로세스와 상태의 때(`start`·`was`)를 함께 보내, 그새 바뀌었으면 서버가 끄지 않는다.
    `seen` 은 확인 글이 말한 상태다 — 그린 뒤 다시 일을 시작했으면 서버가 끄지 않는다(`console.handle_sessions_stop`). 닿지 않는 PC 의
    세션이면 잠근 단추와 그 까닭이다."""
    if not row.get("stop"):
        return ""
    if away := pcmark.talk_why(row.get("pc") or ""):
        return (f'<p class="sl-stop sl-off"><button type="button" class="{cls or "btn sm"}" disabled>{ui.icon("stop_circle")} {STOP_LABEL}</button>'
                f'{pcmark.why(away)}</p>')
    ask, term = ui.esc(json.dumps(stop_ask(row, now), ensure_ascii=False)), row.get("term")
    rest = term["state"] == "rest" if term else row.get("kind") == "rest"
    btn = f' class="{cls}"' if cls else ""
    return (f'<form class="sl-stop" action="{ui.addr(STOP_PATH)}" method="post" onsubmit="return confirm({ask})">'
            + ui.hidden("token", token) + ui.hidden("bg_id", row["bg"]) + (ui.hidden("back", back) if back else "")
            + ui.hidden("seen", "rest" if rest else "live")
            + (ui.hidden("start", term["start"]) + ui.hidden("was", str(term["at"])) if term else "")
            + f'<button type="submit"{btn}>{ui.icon("stop_circle")} {STOP_LABEL}</button></form>')


OPEN_LABEL = "대화로 열기"


def open_form(row, token, *, cls="", attrs=""):
    """이슈 없는 세션을 대화로 여는 폼(이슈 #20544 판 2) — 이슈 목록의 판과 세션 화면이 같이 쓴다. 누르면 번호를 만들고 그 대화로 간다.
    관제소나 다른 세션이 일하려고 띄운 세션이면 빈 글이다(`row["talk"]`, `plainoutside.can` — 서버가 거절하는 것과 같은 자)."""
    if not row.get("talk"):
        return ""
    import plainoutside
    btn = f' class="{cls}"' if cls else ""
    return (f'<form class="sl-open"{attrs} action="{ui.addr(plainoutside.OPEN_PATH)}" method="post">'
            + ui.hidden("token", token) + ui.hidden("sid", row["sid"])
            + f'<button type="submit"{btn}>{ui.icon("chat")} {OPEN_LABEL}</button></form>')


def _fragment_for(conn, c, notes, *, token, now, open_step=None):
    """판정 재료 하나 → (행, 펼친 조각 HTML). 웹 터미널 「터미널 ▸」·「답하기 ▸」 단추는 걷었다(이슈 #2395)."""
    import links
    import sessionsteps
    row = with_pcs(with_perms(conn, [_row(conn, c, pcmark.as_of(c.sig.pc, now))], now))[0]
    last = f'<p class="sl-said">{pcmark.LAST} — {ui.esc(row["said"])}</p>' if row.get("lost") else ""
    head = "".join(ui.alert(*n) for n in notes) + _perm_box(row) + last
    if c.rnd.iid is None:
        left = f'<p>{ui.esc(c.sig.detail)}</p>' if c.sig.detail else ""
        return row, head + left + ui.empty("이슈 없는 세션이라 단계가 없다") + open_form(row, token, cls="btn sm") + stop_form(row, token, cls="btn sm danger", now=now)
    watch = ""
    if c.v == ("work", "quiet"):
        # 관전 링크는 브랜치 바로가기 묶음에서 얻는다(이슈 #1119, spec 1113 §4.7) — 폴더 이름으로 슬러그를 지어 내면
        # 저장소 간 이름이 겹친 워크트리에서 404 이고, 폴더가 둘인 이슈(#893)에선 아무거나 하나를 집는다
        probe = links.Probe()
        watch = next((href for label, href, _ic in links.shortcuts(
            links.branch_of_issue(conn, c.rnd.iid, probe=probe), probe) if label == links.WATCH_LABEL), "")
        # 묶음에 관전이 없으면 이슈 폴더로 한 번 더(리뷰 반영) — 가장 늦은 요청의 브랜치가 머지돼 워크트리가 없어도
        # 회차는 이슈 폴더에서 일한다(#1123). 폴더가 정확히 하나일 때만이다(#893 은 둘이라 없다)
        watch = watch or links.folder_watch(probe, c.rnd.iid)
    # 정상 종료·세움 회차도 다음 회차 후보다(이슈 #1117) — 「나를 기다림」에서 빠졌을 뿐 띄우기 폼은 그대로
    relaunch, spot = c.v in NEXT_ROUND, None
    if relaunch:
        import issues
        import repos
        spot = issues.launch_marks(conn, [c.rnd.iid], lambda iid: repos.repo_key_for(conn, iid)).get(c.rnd.iid)
    return row, head + sessionsteps.render_steps(
        row["steps"], c.rnd, token=token, rounds=c.mine, watch=watch,
        relaunch=relaunch, spot=spot, quiet=c.v == ("work", "quiet"),
        open_step=open_step, cost_text=row["cost"], cost_total=as_cost_total(row.get("cost_total"))
    ) + (stop_form(row, token, cls="btn sm danger", now=now) if row["term"] else "")      # 백그라운드 세션은 이슈 대화에서 끈다


def render_steps_fragment(q, *, token, now=None):
    """GET /sessions/steps?s=<bg8> — 행 하나의 펼친 조각. 실패는 조각 모양 alert(spec 7)."""
    key = _q1(q, "s")
    now = now or dt.datetime.now()
    if not claude_run.is_bg_id(key):
        return ui.alert("회차를 찾지 못했다", "세션 주소가 bg id 꼴이 아니다")
    try:
        conn = tracker.connect()
        try:
            got = context_for(conn, key, now=now)
            if got is None:
                return ui.alert("회차를 찾지 못했다", f"{key} — 이슈 회차도 산 세션도 아니다")
            c, notes = got
            return _fragment_for(conn, c, notes, token=token, now=now,
                                 open_step=_open_step(q))[1]
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("단계를 불러오지 못했다", str(e) or e.__class__.__name__)


def _opened(token, q, rows, *, now):
    """`?s=` 의 행 — 목록에 있으면 (key, 조각, ""), 없으면 (key, 조각, 「찾은 회차」 묶음 HTML)."""
    key = _q1(q, "s")
    if not claude_run.is_bg_id(key):
        return "", None, ""
    now = now or dt.datetime.now()
    try:
        conn = tracker.connect()
        try:
            got = context_for(conn, key, now=now)
            if got is None:
                return "", None, ""
            c, notes = got
            row, frag = _fragment_for(conn, c, notes, token=token, now=now,
                                      open_step=_open_step(q))
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 펼침 하나만 접는다, 목록은 그린다
        return key, ui.alert("단계를 불러오지 못했다", str(e) or e.__class__.__name__), ""
    if any(r["key"] == row["key"] for r in rows):
        return row["key"], frag, ""
    # 위 여백은 여기서 준다 — 목록 안쪽 맨 앞이 거르기 표지라 `.sl-grp:first-child` 가 안 걸린다
    found = (f'<section class="sl-grp sl-found" style="margin-top:4px"><h2 class="sl-sec">찾은 회차 <b>1</b>'
             f' <span>· 목록 밖 회차</span></h2><div class="sl-list" data-rows>'
             + _row_html(row, frag) + "</div></section>")
    return row["key"], None, found


def next_round_ok(conn, iid, issue, rounds, *, registry, now):
    """이 이슈의 마지막 회차가 다음 회차 후보(`NEXT_ROUND`)인가 — `handle_launch` 와 대화 ⋮ 의 「다시 띄우기」가 같은 자로 잰다
    (이슈 #20061). 등록부(`registry`)는 부르는 쪽이 읽어 준다 — 못 읽는 경우의 갈래는 부르는 쪽 몫이다."""
    live = {r["bg"] for r in registry}
    # 이 벌 판정(`mine`)은 넘기지 않는다 — 이슈 회차라 끄기 단추(`stop`)가 서지 않고 다음 회차 판정은 그것을 안 본다
    sig = collect(conn, rounds[-1], registry=registry, now=now, issue=issue,
                  issue_live=any(r.bg in live for r in rounds), latest=True)
    return verdict(sig) in NEXT_ROUND


@tracker.manual_entry
def handle_launch(form):
    """POST /sessions/launch — 끝난 회차의 다음 회차를 띄운다(spec 4.4). 다음 회차 후보 판정(`NEXT_ROUND` — 끊김·세움·
    정상 종료, 이슈 #1117) 뒤에는 이슈 상세 머리 줄의 한 번 누름과 같은 길을 탄다(이슈 #1487 결정 20·30, builder check
    정리 1): 옵션은 `issues.manual_launch_opts(carry=True)`(방향은 이슈에 적힌 그대로), 가드·경고·띄우기는 `issues._quick_launch` 이고 `_auto_launch` 는 거치지
    않는다. 사람이 누른 발사로 기록한다 — `_mark_doing` 은 손 발사 규칙이라 「사람이 띄울 판」 표식(`hold:no-launch`)도
    뗀다.

    이 손잡이는 세션 화면·차례별·행 더 보기·지금·알림함의 POST 단추가 같이 쓴다. 그 단추들은 경고 종류(`pf_seen`)를 싣지
    않으니 경고가 하나라도 서면 그 이슈 머리 줄로 302 한다(`look=pf`). 다음 회차 후보가 아니면(산 세션·대기 꼬리표·
    닫힘·열린 결정 — 화면이 낡았을 수 있다. 대기 꼬리표가 남아도 사슬 판정이 끊김이면 후보이고, 예약과 닫을 차례는 후보가 아니다 — `next_turn`) `look=notnext`, 산 세션이면 `look=live`, 등록부를 못 읽으면 `look=regerr` 다.
    세션은 어느 경우에도 멈추지 않는다 — 멈추는 일은 머리 줄 「멈추고 다시 띄우기」와 확인 창을 거친다. 띄우다 실패하면
    `[띄우기 실패]` 로그 뒤 머리 줄로 간다. `[프리플라이트 차단]`·`[재발사 차단]` 로그와 폰 알림은 자동 길 몫이라 없다.
    성공은 눌렀던 화면으로 돌아간다(세션 화면은 그 회차, 작업 흐름은 `/issues`).

    대화 화면 ⋮ 의 「다시 띄우기」·「띄우기」(이슈 #20061)는 `back=talk` 로 대화로 돌아오고, 회차가 없는 이슈도 이 길로
    띄운다(이슈 상세 한 번 누름과 같은 `_quick_launch`, 옵션은 `manual_launch_opts`). 띄울 수 있는 갈래 판정은
    `talkacts.relaunch_kind` 하나다 — 회차가 없으면 열린 이슈만, 있으면 `next_round_ok`."""
    import coord
    import dispatch
    import issues
    raw = (form.get("iid") or [""])[0]
    s = (form.get("s") or [""])[0]
    if not raw.isdecimal() or len(raw) > 7:
        return 400, "이슈 번호가 아니다", ""
    iid = int(raw)
    talk = (form.get("back") or [""])[0] == TALK_BACK
    conn = tracker.connect()
    try:
        issue = tracker.get(conn, iid)
        rounds = rounds_of(conn, iid)
        if not issue or (not rounds and not talk):
            return 404, f"없는 이슈거나 회차가 없다: #{iid}", ""
        try:
            registry = sessguard.registry_rows()
        except sessguard.RegistryError:
            # 사유는 쿼리에 싣지 않는다 — 머리 줄이 그릴 때 등록부를 다시 읽는다(계획 빈칸 1).
            return 409, "", issues._launch_loc(iid, "/issues", look="regerr")
        import talkacts     # 함수 안 — talkacts 가 이 모듈을 함수 안에서 싣는다(대칭)
        if not talkacts.relaunch_kind(conn, iid, issue, registry=registry, now=dt.datetime.now()):
            return 409, "", issues._launch_loc(iid, "/issues", look="notnext")
        held = issues._migrate_hold_line(issue)
        if held:
            # 옮기는 중(이슈 #1165 A8) — 어느 발사 길로도 띄우지 않는다. 글 한 줄은 지금 그대로다.
            return 409, held, ""
        import newround    # 함수 안 — newround 가 issues 를 싣는다
        if talk and newround.retry(conn, iid):
            # 대화에서 보낸 글의 새 회차가 안 떴던 것이다(이슈 #20808) — 받아 둔 글을 들고 같은 길로 다시 띄운다
            return 200, "", f"/issues/{iid}/talk"
        opts = issues.manual_launch_opts(conn, iid, issue, carry=True)
        try:                    # 단추가 말한 PC(이슈 #20676) — 칸이 없으면 앞 회차가 돈 PC 다
            opts["pc"] = dispatch.pick_pc(conn, (form.get("pc") or [""])[0], iid)
        except issues.repos.NoLaunchRepo as e:
            issues._log_launch_fail(conn, iid, str(e))
            return 409, "", issues._launch_loc(iid, "/issues", anchor=True)
        if coord.is_coord(issue):
            # 조정 이슈는 현재 조정자를 부른다(이슈 #841 spec 6절) — 지금 그대로다(실패는 그 줄 한 줄).
            msg = issues._coord_launch(conn, iid, issue, opts, "세션 목록에서 띄우기")
            if not msg.startswith("launched"):
                return 200, msg, ""
        else:
            code, loc, res = issues._quick_launch(
                conn, iid, issue, opts, issues.session_prompt(issue, opts["mode"]))
            if res is None or res.kind != "ok":
                return code, "", loc
            if opts.get("preset"):
                # 판에 정한 값으로 띄웠다는 한 줄 — 옛 자동 길(`_auto_launch`)이 남기던 것을 이 길에서도 남긴다
                issues._log_preset_launch(
                    conn, iid, f" ({issues.PRESET_SRC} {opts['model']}·{opts['effort']})")
    finally:
        conn.close()
    import flow     # 함수 안 — flow 가 이 모듈을 import 한다(순환)
    if talk:        # 대화 화면 ⋮ 의 「다시 띄우기」·「띄우기」(이슈 #20061) — 눌렀던 대화로
        return 200, "", f"/issues/{iid}/talk"
    back = flow.back_loc(form)          # 작업 흐름의 「띄우기」(이슈 #1082) — 고정 값 `/issues` 만
    if back:
        return 200, "", back
    return 200, "", f"/sessions?s={s}" if claude_run.is_bg_id(s) else "/sessions?view=rounds"


def render_page(token, q, *, now=None):
    more, flt = _more(q), _q1(q, "q").strip()
    try:
        (rows, notes, hidden), stale = _assembled(more, now)
    except Exception as e:  # noqa: BLE001 — 행을 만들 수 없으니 화면 전체 대신 경고 하나(spec 7)
        return ui.page("세션", ui.alert("세션 목록을 만들 수 없다", str(e) or e.__class__.__name__, act=ui.reread()),
                       active="/sessions")
    # 흐름 전용 행(3일 창 밖, 이슈 #1117)은 이 화면 목록에 없다 — `?s=` 로 연 그 회차가 「찾은 회차」로 서게 펼침 판단과
    # 목록 그림에 같은 걸러진 목록을 준다(결정 답 뒤 `decisions._back` 이 이 주소로 돌려보낸다)
    rows, hidden, total, pending = _narrow([r for r in rows if not r.get("flow_only")], hidden, more, flt, now)
    # 거른 글에 안 맞는 `?s=` 행도 「찾은 회차」로 그려 둔다 — 화면이 숨겼다가 글을 지우면 제자리로 옮긴다(web/sessions.js)
    open_key, open_html, found = _opened(token, q, rows, now=now)
    # 이슈 화면의 제목 줄 탭에 세션 칸은 없다(spec 1113 §4.6 → #20619) — 세션은 서랍 「도구 모두」로 간다. 「대화 · 세션별」 나눔은
    # 이슈 #2417 판단 5 로 걷었다(맨 `/sessions` 가 늘 세션별이다)
    body = (RM_NOTE + "".join(ui.alert(*n) for n in notes)
            + '<div class="fbox-bar">' + ui.filter_box("세션·이슈", "세션", q=flt, lst="[data-wd-sl]") + '</div>'
            + f'<div id="sl" data-wd-sl data-token="{ui.esc(token)}"'
              f' data-list="{ui.base()}/sessions/list{"?more=1" if more else ""}">' + _mark(total, flt, pending) + stale + _lost_line() + found
            + render_list(rows, more_hidden=hidden, more=more, open_key=open_key, open_html=open_html, q=flt, total=total)
            + f"</div><script>{ui.FILTERBOX_JS}</script><script>{ui.SESSIONS_JS}</script>")
    return ui.page("세션", body, active="/sessions")

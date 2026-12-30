"""/code 코멘트 보내기(이슈 #746) — 관제소가 세션에 코드 조각과 메모를 건네는 경로.

`codeview` 는 계속 POST 0 이다(읽기 전용 계약). 보내기의 쓰기는 이 모듈 한 곳에 모은다.
- 우편함 쓰기(`codeinbox.post`) — 도는 세션. 세션 안 훅이 집는다.
- 멈춘 세션 이어 띄우기(`resume` 주입 — `dispatch.resume_claude`) — 감독자가 idle bg
  세션의 프로세스를 ~1시간 뒤 멈추면(P22) 대기자도 함께 끝나 우편이 「대기 중」에
  갇힌다. 유일한 출구는 **전체 sessionId** 로 `claude --bg --resume <uuid> <prompt>`
  다(스파이크 Task 3 (g) 실측, 판정 P23) — 8자 id 나 다른 플래그가 하나라도 끼면
  대화형 선택 창에서 멈추거나 새 id 의 사본이 뜬다. 그래서 이 모듈은 8자 id 로
  되돌아가 부르는 길을 어디에도 두지 않는다: 주어진 sid 를 믿거나(P33), 그것도
  없으면 `agents_all`(= `claude agents --json --all`, 종료된 세션도 실린다) 에서
  찾고, 못 찾으면 409 다. 그 조회 자체가 실패했으면(`agents_all=None`) 409 가
  아니라 502 다 — "물어봤는데 없다"와 "못 물어봤다"는 다른 사실이다(재리뷰
  I4). `resume()` 이 예외를 던져도(subprocess 시간 초과 등) 우편은 이미
  들어갔으니 (False, 사유) 로 접어 502+mid 로 낸다(재리뷰 I3) — HTML 500 으로
  새지 않는다.
- API 세션(이슈 #20643) — 우편은 Claude 의 훅이 집으므로 우편함을 거치지 않고 글을 세션에 바로 넣는다(`driver.send`). 도는 중이면 다음
  도구 뒤에, 쉬면 새 턴으로 읽힌다. 멈췄으면 그 글로 이어 띄운다. 상자 안에서는 바깥의 전문 파일이 안 보여 글에 다 싣고, 우편과 같은
  상한을 넘으면 뒤쪽 코드 조각부터 빼고 글과 답에 그렇게 말한다(`fit`). 우편이 아니라 「대기 중」도 없다(`mid` 가 빈 글이다). 들어갔는지
  모르면 모른다고 답하고 다시 보내지 않는다.
- 이슈로 새 세션(`launch` 주입 — `issues._auto_launch`)
- 이슈 로그(`tracker.add_log`)

**보안 판단(명세 §5.6).** 보내기는 토큰 POST 다. 토큰이 있으면 이미 `/claude-run` 이 권한
확인 없는 세션을 띄울 수 있으므로, 도는 세션에 글을 넣는 이 경로가 토큰의 상한을 올리지
않는다. 받는 쪽 훅은 우편을 「사용자가 /code 에서 보냈다」는 머리와 함께 맥락으로만 붙인다.
"""
import functools
import os
import re
import sys
import time

import claude_run
import codeinbox
import driver
import movedrow
import peersock
import work
import sessguard
import dispatch     # 우편 경로(`post_code_mail`, 이슈 #1153) — dispatch 는 codesend 를 모른다
import sessionchat   # 이어 깨우기 자리(이슈 #841) — sessionchat 은 codesend 를 모른다

ITEMS_MAX = codeinbox.ITEMS_MAX  # SOT 는 codeinbox(판정 P47) — 트레이의 data-max 도 거기서 뜬다
SNIP_LINES = 60
SNIP_CHARS = 4000
NOTE_MAX = 4000
LOG_MAX = 6000
WHERE_FRESH_S = 30 * 60        # where 기록만 있는(목록 밖) 세션을 후보로 믿는 시간
MODES = ("session", "resume", "launch", "log")
TURN_WAIT_S = 20                    # 같은 이슈의 다른 띄우기에 차례를 내줬을 때 기다리는 시간 — 화면이 답을 기다린다
ISSUE_RE = re.compile(r"(?:^|[/_-])i(\d{1,6})-")
BG_RE = re.compile(r"^[0-9a-f]{8}$")
# Task 3 스파이크 (g) 결과 — `claude --bg --resume <전체 UUID>` 단독 호출(다른 플래그
# 없음)일 때만 같은 대화를 잇는다(판정 P23). 그 호출 꼴은 Step 7(claude_run·dispatch·
# bin/subexec-claude-run)이 고정한다.
RESUME_OK = True
# `agents_all`(claude agents --json --all, 이슈 #746 P50·P51)에서 이 워크트리
# 안의 끝난(pid 없는) 세션을 후보로 얹는 상한 — 끝난 세션은 수백 건이 실릴 수
# 있어(claude_run.agents_argv 문서) 전부 얹으면 목록이 못 쓸 만큼 길어진다.
ENDED_MAX = 3
RESTED_MAX = 10          # 쉬는 API 세션은 상자가 남은 사흘 동안 모두 쉬는 것이라 따로 자른다
_STOPPED_SUFFIX = " (멈춤)"          # P22·P34·P51 — 끝난(pid 없는) 세션의 **이름** 표식.
# **why 에는 안 붙인다**(재리뷰 M2) — "이 워크트리에서 도는 중" + " (멈춤)" 이
# 이어지면 "도는 중" 과 "멈춤" 이 한 문장에서 스스로 모순된다. 멈춘 행은 처음부터
# "멈춘"이 들어간 제 문구를 쓴다(판정 P34 분명화 — 아래 `_why()`).
_STOPPED_STATE = "stopped"          # P34 분명화 — 멈춘 행의 state 철자를 하나로 모은다.
# agents 행(`claude_run.DONE_STATE`)은 CLI 가 준 대로 "done" 을, 합성 행(이슈
# 기록만으로 지은 행)은 "stopped" 를 썼었다 — 서로 다른 철자가 같은 개념을
# 가리키면 Task 9(트레이)가 뭘 봐야 하는지 갈린다. 이 모듈이 **내놓는** 행은
# 출처와 무관하게 이 철자로 모은다(원 CLI state 를 보존할 이유가 없다 — 이
# 값은 "이어 띄우기 대상"이라는 이 모듈의 판단이지 CLI 상태 그대로가 아니다).
# **판정 기준 자체는 P51 이 다시 세웠다** — "done" 철자가 아니라 pid 유무다.
# `state` 는 CLI 가 준 그대로 화면 참고용으로 실릴 뿐, 이 모듈이 멈췄다고
# 판단하는 근거(`stopped = not a.get("pid")`)와는 이제 무관하다.
_RANK = {"이 워크트리에서 도는 중": 0, "이 워크트리의 멈춘 세션": 0.5,
         "이 워크트리에서 최근 본 세션(목록 밖)": 1, "이 브랜치 이슈의 세션": 2,
         "이 브랜치 이슈의 멈춘 세션": 3, "다른 세션": 4, "다른 멈춘 세션": 4.5}


def _why(in_wt, in_issue, stopped):
    """행 사유 문구. 멈춘 쪽은 살아있는 쪽과 **다른 문구**를 쓴다(판정 P34
    분명화, 재리뷰 M2) — 「도는 중」이라는 말을 멈춘 행에 절대 안 쓴다. 같은
    사유(워크트리 안/이슈/그 밖)라도 멈춘 이슈 세션의 문구("이 브랜치 이슈의
    멈춘 세션")는 agents 행이든 합성 행이든 하나로 모은다 — 전엔 agents 행이
    「이 브랜치 이슈의 세션 (멈춤)」, 합성 행이 「이 브랜치 이슈의 멈춘 세션」
    으로 서로 다른 문구였다(재리뷰 M2 가 잡은 두 번째 결함)."""
    if stopped:
        return ("이 워크트리의 멈춘 세션" if in_wt
                else "이 브랜치 이슈의 멈춘 세션" if in_issue else "다른 멈춘 세션")
    return ("이 워크트리에서 도는 중" if in_wt
            else "이 브랜치 이슈의 세션" if in_issue else "다른 세션")
# 이어 띄우기가 세션에 실제로 넣는 프롬프트(이슈 #746 P33) — **렌더한 전문이 아니다**.
# 전문은 이미 `codeinbox.post` 로 우편함에 들어가 있고, 이 짧은 문장은 그 세션의
# UserPromptSubmit 훅이 우편을 집게 만드는 방아쇠일 뿐이다(스파이크 Task 3 (g) 실측 —
# 깨우는 프롬프트 자체는 짧아도 훅이 우편함에서 전문을 집어 붙인다).
RESUME_PROMPT = ("[관제소 /code] 사용자가 /code 화면에서 코드 코멘트를 보냈다 — "
                 "우편함에 참고 자료로 붙어 있으니 확인하라.")


def issue_of(ref, wt_path=""):
    """브랜치·워크트리 이름의 `i<N>-` → 이슈 번호(관제소 발사 관례 `worktree-i746-…`). 없으면 None."""
    for s in (ref or "", os.path.basename(wt_path or "")):
        m = ISSUE_RE.search(s)
        if m:
            return int(m.group(1))
    return None


def clean(p):
    """보낸 바구니(JSON 을 푼 dict) → 다듬은 dict. 모양이 틀리면 ValueError(→ 400)."""
    if not isinstance(p, dict):
        raise ValueError("바구니 모양이 아니다")
    items = p.get("items") or []
    if not isinstance(items, list) or not items:
        raise ValueError("담은 코드가 없다")
    out = []
    for it in items[:ITEMS_MAX]:
        if not isinstance(it, dict):
            raise ValueError("항목 모양이 아니다")
        path = str(it.get("path") or "")[:500]
        try:
            start, end = int(it.get("start") or 0), int(it.get("end") or 0)
        except (TypeError, ValueError):
            raise ValueError("줄 번호가 숫자가 아니다") from None
        if not path or start < 1 or end < start:
            raise ValueError(f"항목이 불완전하다: {path!r} {start}-{end}")
        snip = "\n".join(str(it.get("snippet") or "").splitlines()[:SNIP_LINES])[:SNIP_CHARS]
        out.append({"repo": str(it.get("repo") or "")[:40], "ref": str(it.get("ref") or "")[:200],
                    "sha": str(it.get("sha") or "")[:40], "wt": bool(it.get("wt")),
                    "path": path, "start": start, "end": end, "snippet": snip,
                    "note": str(it.get("note") or "")[:NOTE_MAX], "seen": str(it.get("seen") or "")[:32]})
    tgt = p.get("target") or {}
    if not isinstance(tgt, dict) or tgt.get("mode") not in MODES:
        raise ValueError("받는 쪽을 고르지 않았다")
    issue = str(tgt.get("issue") or "")
    return {"items": out, "note": str(p.get("note") or "")[:NOTE_MAX],
            "target": {"mode": tgt["mode"], "sid": str(tgt.get("sid") or ""),
                       "bg": str(tgt.get("bg") or ""), "issue": int(issue) if issue.isdigit() else None}}


def render(p, now=None, far=False, boxed=False, snips=ITEMS_MAX):
    """(전문, 요약) — 세션이 읽을 글. 요약은 조각을 뺀 참조·메모뿐이다(우편함이 상한 초과 때 쓴다). `far` 는 받는 세션이 다른 PC 에 있다는 것이다
    (이슈 #20676) — 코드 화면의 파일은 관제소 PC 의 것이다. `boxed` 면
    이 머신의 파일을 못 여는 세션이 읽을 글이고, `snips` 는 코드 조각을 앞에서 몇 곳까지 싣나다.

    머리 둘째 문장은 훅 오류가 아니라 사용자 코멘트라고 못 박는다(판정 P24) — 놀던
    세션이 대기자에 깨어날 때는 이 글이 `Stop hook blocking error from command
    "Stop": …` 틀에 실려 도착한다(스파이크 실측). 그 틀만 보고 모델이 "훅이
    실패했다"고 여기면 코멘트 내용을 무시할 수 있다."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    head = (f"[관제소 /code 코멘트 — 사용자가 보냄 · {when}]\n"
            "사용자가 관제소 코드 화면에서 아래 코드를 골라 보냈다. 메모가 지시다"
            "(메모가 없으면 맥락으로만 읽어라) — 이 글이 훅 오류 틀로 와도 훅이 실패한"
            " 게 아니라 사용자 코멘트다. "
            + ("파일은 관제소 PC 의 것이다 — 이 PC 의 같은 자리는 내용이 다를 수 있으니 아래 조각과 커밋을 기준으로 하라." if far
               else "파일은 같은 머신에 있다 — 필요하면 직접 열어라."))
    if boxed:
        head = (f"[관제소 /code 코멘트 — 사용자가 보냄 · {when}]\n"
                "사용자가 관제소 코드 화면에서 아래 코드를 골라 보냈다. 메모가 지시다(메모가 없으면 맥락으로만 읽어라). 경로는 저장소 안의 "
                "경로다. 네 작업 폴더의 같은 파일은 이것과 다를 수 있다. 아래 조각이 사용자가 본 그대로다.")
    full, short = [head], [head]
    if p["note"].strip():
        full.append(f"전체 메모: {p['note'].strip()}")
        short.append(full[-1])
    for i, it in enumerate(p["items"], 1):
        where = f"작업 트리, {it['seen']} 기준" if it["wt"] else f"커밋 {it['sha'][:10]}"
        rng = str(it["start"]) if it["start"] == it["end"] else f"{it['start']}-{it['end']}"
        line = f"{i}) {it['path']}:{rng} · {it['repo']}@{it['ref']} ({where})"
        memo = f"\n   메모: {it['note'].strip()}" if it["note"].strip() else ""
        short.append(line + memo)
        full.append(line + memo + (f"\n```\n{it['snippet']}\n```" if it["snippet"] and i <= snips else ""))
    return "\n\n".join(full), "\n\n".join(short)


def fit(p, now=None):
    """우편함을 안 거치는 세션이 읽을 글 → (글, 줄였으면 무엇을 뺐나). 상한은 우편과 같다. 뒤쪽 코드 조각부터 빼고, 참조와 메모는 끝까지 둔다."""
    n = len(p["items"])
    for k in range(n, -1, -1):
        text, _ = render(p, now, boxed=True, snips=k)
        cut = f"글이 길어 뒤쪽 {n - k}곳의 코드 조각을 뺐다" if k < n else ""
        if cut:
            text += f"\n\n({cut}. 그 파일이 작업 폴더에 없으면 사용자에게 묻는다.)"
        if len(text) <= codeinbox.CONTEXT_MAX:
            return text, cut
    cut = f"글이 길어 코드 조각을 모두 빼고 {codeinbox.CONTEXT_MAX:,}자에서 잘랐다"
    tail = f"\n\n({cut}. 뒤에 메모가 더 있었다.)"
    return render(p, now, boxed=True, snips=0)[0][:codeinbox.CONTEXT_MAX - len(tail)] + tail, cut


def _fresh(rec, now):
    try:
        t = time.mktime(time.strptime(rec.get("at", ""), "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return False
    return now - t <= WHERE_FRESH_S


def _owner_known(row):
    """그 행의 구동기를 물을 수 있나. 못 물은 행은 후보에서 뺀다 — 「모른다」를 Claude 로 접으면 아무도 안 집을 우편이 쌓인다."""
    try:
        for x in (row["sid"], row["bg"]):
            driver.owner(x)
        return True
    except driver.DriverError as e:
        print(f"[codesend] 세션 주인을 못 물어 후보에서 뺀다({row['bg'] or row['name']}): {e}", file=sys.stderr, flush=True)
        return False


def _direct(sid):
    """(우편함을 거치지 않는 세션인가, 못 보내는 사유) — 보내는 자리에서 다시 잰다(바구니가 실어 온 대상은 후보 목록을 거치지 않았을 수 있다)."""
    try:
        return driver.owner(sid) is not None, ""
    except driver.DriverError as e:
        return False, f"세션 주인을 못 물어 코드 코멘트를 보내지 않았다 — {e}"


def targets(wt_path, agents, where, issue_bgs, now=None, other_worktrees=(), agents_all=(), away=()):
    """보낼 수 있는 세션 — 가까운 순.

    agents    : `claude agents --json` 을 다듬은 bg 세션 행(`claude_run.parse_agents`), None 이면 조회 실패
    where     : `codeinbox.where_all()` — 세션이 **지금** 있는 폴더. 시작 폴더만 아는 agents 의 cwd 가
                놓치는 교차 저장소 세션을 이것으로 잡는다
    issue_bgs : 이 브랜치 이슈의 세션 bg id(새것부터, `tracker.sessions_for`) — 멈춘 것도 든다
    other_worktrees : 같은 저장소의 **다른** 워크트리 절대경로들(예:
                `codeview._branch_map(spec["path"])` 의 값들) — trunk(본 체크아웃)
                경로는 그 아래에 중첩 워크트리를 폴더로 담고 있어(판정 P11), 이 목록이
                없으면 trunk 페이지가 단순 접두 비교로 남의 워크트리 세션까지
                "이 워크트리에서 도는 중"으로 가로챈다. 세션은 **가장 구체적인
                (최長-prefix) 워크트리**의 것으로만 친다.
    agents_all : `claude agents --json --all`(다듬은 행, 이슈 #746 P50·P51) — 종료된
                세션까지 실린다. **살았음의 판정은 여기서도 pid 다** — pid 있는
                행은 이미 `agents`(살아있는 목록)에 있어야 할 세션이라 절대 여기서
                새로 얹지 않는다. pid 없고 이 워크트리 안인 행만, 이미 나온 sid·bg
                와 안 겹칠 때, 최신 `ENDED_MAX`개까지 이어 띄우기 후보로 얹는다.
    away      : `issue_bgs` 가운데 닿지 않는 PC 의 세션(이슈 #20676) — 끝났어도 후보가 아니다.

    닿는 PC 의 세션은 이 이슈의 것만 후보다. 폴더로는 안 고른다 — 다른 PC 의 같은 이름은 다른 워크트리다."""
    now = time.time() if now is None else now
    root = os.path.realpath(wt_path) if wt_path else ""
    others = {os.path.realpath(p) for p in other_worktrees if p}
    others.discard(root)
    candidates = ([root] if root else []) + sorted(others)

    def _owner(p):
        """cwd `p` 의 가장 구체적인(최長-prefix) 워크트리 경로. 없으면 ''."""
        if not p:
            return ""
        rp = os.path.realpath(p)
        best = ""
        for c in candidates:
            if (rp == c or rp.startswith(c + os.sep)) and len(c) > len(best):
                best = c
        return best

    def inside(p):
        return bool(root) and _owner(p) == root

    rows, seen_sid, seen_bg = [], set(), set()
    for a in agents or []:
        sid, bg = a.get("sid") or "", a.get("id") or ""
        here = (where.get(sid) or {}).get("cwd") or a.get("cwd") or ""
        pc = a.get("pc") or ""
        in_wt, in_issue = not pc and inside(here), bg in issue_bgs
        stopped = not a.get("pid")      # P51 — 살았음은 pid 다, state 철자가 아니다
        seen_sid.add(sid)
        seen_bg.add(bg)
        if pc and (not in_issue or bg in away or sessguard.away_why(pc)):       # 세션 행에 PC 가 아직 안 적혔을 수 있다
            continue
        if stopped and not RESUME_OK:
            continue          # 이어 띄우기도 못 하면 대상으로 내놔도 우편만 쌓인다
        rows.append({"sid": sid, "bg": bg,
                    "name": (a.get("name") or bg) + (f" · {pc}" if pc else "") + (_STOPPED_SUFFIX if stopped else ""),
                    "state": _STOPPED_STATE if stopped else (a.get("state") or ""),
                    "why": _why(in_wt, in_issue, stopped),
                    "mode": "resume" if stopped else "session"})

    # P50·P51 — 끝난 세션은 살아있는 목록(agents)엔 원리상 안 실린다(`claude
    # agents --json` 은 pid 있는 행만 낸다, claude_run.agents_argv 문서) —
    # `agents_all`(--all)에서만 찾을 수 있다. pid 있는 행은 여기서도 절대 안
    # 얹는다(이미 살아있는 목록에 있어야 정상이지, 여기 있다는 사실 자체가
    # "끝났다"의 증거가 아니다).
    ended_all_pidless_sids = set()      # 위치 무관 — where-only 루프 억제용
    ended_candidates = []               # 이 워크트리 안 + 안 겹침 — ENDED_MAX 후보
    for a in agents_all or []:
        if a.get("pid"):
            continue
        sid, bg = a.get("sid") or "", a.get("id") or ""
        if sid:
            ended_all_pidless_sids.add(sid)
        here = (where.get(sid) or {}).get("cwd") or a.get("cwd") or ""
        if not inside(here) or sid in seen_sid or bg in seen_bg:
            continue
        try:
            started = int(a.get("startedAt") or 0)
        except (TypeError, ValueError):
            started = 0
        ended_candidates.append((started, sid, bg, a))
    if RESUME_OK:
        # 이슈 #20731 — 쉬어 내려간 API 세션은 다음 글이 오면 같은 대화로 다시 뜨므로 끝난 세션 상한 밖에서도
        # 후보에 얹는다. 진짜 끝난 세션(stopped·working·resumable=False 포함)만 최신 ENDED_MAX 개로 자른다.
        rested, ended = [], []
        for item in ended_candidates:
            (rested if driver.rested(item[3]) else ended).append(item)
        for group in (rested, ended):
            group.sort(key=lambda x: x[0], reverse=True)           # 새것부터
        for _started, sid, bg, a in rested[:RESTED_MAX] + ended[:ENDED_MAX]:
            rows.append({"sid": sid, "bg": bg,
                        "name": (a.get("name") or bg) + _STOPPED_SUFFIX,
                        "state": _STOPPED_STATE,
                        "why": _why(True, bg in issue_bgs, True),
                        "mode": "resume"})
            seen_sid.add(sid)
            seen_bg.add(bg)

    for sid, rec in (where or {}).items():
        if (sid in seen_sid or rec.get("pc") or not inside(rec.get("cwd")) or not _fresh(rec, now)
                or sid in ended_all_pidless_sids):
            continue          # P51 — agents_all 이 이미 pid 없다고 밝힌 sid 는
                               # session 으로 내놔도 우편이 영원히 「대기 중」이다
        rows.append({"sid": sid, "bg": "", "name": sid[:8], "state": "?",
                     "why": "이 워크트리에서 최근 본 세션(목록 밖)", "mode": "session"})
    newest = next((b for b in issue_bgs if b), "")
    if RESUME_OK and newest and newest not in seen_bg and newest not in away:
        rows.append({"sid": "", "bg": newest, "name": f"{newest}{_STOPPED_SUFFIX}",
                     "state": _STOPPED_STATE, "why": _why(False, True, True), "mode": "resume"})
    rows = [r for r in rows if _owner_known(r)]
    rows.sort(key=lambda r: (_RANK.get(r["why"], 9), r["name"]))
    return rows


def targets_response(ref, wt_path, agents, where, conn, other_worktrees=(), agents_all=()):
    iid = issue_of(ref, wt_path)
    bgs, away = [], set()
    if iid and conn is not None:
        import tracker
        rows = tracker.sessions_for(conn, iid)
        moved = movedrow.gone(rows)          # 다른 PC 로 옮겨 간 회차 — 이어 띄울 것은 새 회차다
        for r in rows:
            bgs.append(r.get("bg_id") or "")
            if movedrow.left(r, moved) or r.get("pc") and sessguard.away_why(r["pc"]):
                away.add(r.get("bg_id") or "")
    return {"rows": targets(wt_path, agents, where, bgs, other_worktrees=other_worktrees,
                            agents_all=agents_all, away=away),
            "issue": iid,
            # P50·P51 — agents_all 도 못 물어봤으면(None) "다 못 물어봤다"다:
            # live 목록만 됐어도 이어 띄우기 후보(끝난 세션)를 못 실었으니
            # 반쪽 조회다(트레이는 이미 agents_ok=false 를 이 문구로 그린다).
            "agents_ok": agents is not None and agents_all is not None}


def _log_issue(conn, iid, text):
    if iid and conn is not None:
        import tracker
        tracker.add_log(conn, iid, text)


def unarchive_target(t):
    """이어 띄우기 대상의 잡 폴더를 보관 자리에서 되돌린다(이슈 #2134) — 부르는 쪽(콘솔 `code_inbox_send`)이 `--all`
    조회(`_resolve_resume_row` 가 보는 행) **앞에서** 부른다. 보관 자리로 옮긴 세션은 그 목록에 없어 409 「못 찾았다」로
    접힌다. id8 은 bg, 없으면 sid 앞 8자다. → `claude_run.unarchive` 결과."""
    return claude_run.unarchive(t.get("bg") or (t.get("sid") or "")[:8])


def _far_row(t, pc):
    """다른 PC(`pc`)에서 끝난 이어 띄우기 대상의 `{"sid", "cwd"}`, 거울의 잡 상태로도 sid 를 모르면 None."""
    sid = t.get("sid") or ""
    row = sessionchat.far_job(pc, sid if codeinbox.SID_RE.match(sid) else "", t.get("bg") or "")
    return row if codeinbox.SID_RE.match(row["sid"]) else None


def _far_note(pc, note=""):
    """다른 PC 의 우편함에 넣은 답 — 그 우편을 받았는지는 여기서 못 보므로 `mid` 를 안 싣고 글로 말한다."""
    return {"mid": "", "note": f"{pc} 의 우편함에 넣었다{note and ' — ' + note}"}


def _resolve_resume_row(t, agents_all):
    """resume 대상의 `--all` 행 전체(판정 P50) — sid 뿐 아니라 **cwd 도
    필요하다**(이어 띄우기는 세션이 시작한 폴더에서만 된다,
    `claude_run.build_argv`). 바구니가 이미 유효한 sid 를 실어 왔으면 그 sid 로
    찾는다(판정 P33 — 다만 P50 부터는 sid 를 믿어도 이 조회가 필요하다, cwd 가
    이 행에만 있다). 없으면 bg id8 로 찾는다(판정 P23 — 8자 id 로 되돌아가
    `--resume` 를 부르지 않는다, 못 찾으면 호출부가 409 다). 두 경로 다 `claude
    agents --json --all`(종료된 세션도 실린다) 행에서만 찾는다 — 살아 있는
    목록(`agents`)엔 이 함수가 전제하는 "이어 띄우기 대상"이라는 표식이 없다."""
    sid = t.get("sid") or ""
    if codeinbox.SID_RE.match(sid):
        return next((a for a in agents_all or [] if a.get("sid") == sid), None)
    bg = t.get("bg") or ""
    return next((a for a in agents_all or []
                if a.get("id") == bg and codeinbox.SID_RE.match(a.get("sid") or "")), None)


def send(p, *, agents, where, conn, launch, resume, now=None, agents_all=None, agents_all_err="",
         guard=None):
    """보내기 한 번 → (HTTP 코드, 응답 dict). 부수효과는 주입받는다(테스트가 가짜로 바꾼다).
    launch(conn, iid, text=) → (ok, 요지) — text 는 이슈 로그에 적은 코멘트 글 그대로다(조정 이슈는
    새 세션 대신 조정자를 불러 이 글을 사람 말로 싣는다, 이슈 #841) · resume(sid, prompt, cwd) →
    (ok, 요지)(예외를 던져도
    이 함수가 (False, 사유) 로 접는다, I3) — sid·cwd 는 이미 `agents_all` 행에서
    풀린 값이다(P23·P50 — cwd 는 그 세션이 실제로 뜬 폴더, 이어 띄우기는 그
    폴더에서만 된다). agents_all 은 resume 모드가 대상 행(sid 를 이미 알아도,
    P50)을 풀 때 쓰는 `claude agents --json --all` 행 목록(세션모드·다른
    모드는 안 쓴다) — `None` 은 "그 조회 자체가 실패했다"(agents_all_err 에
    사유), `[]` 는 "물어봤는데 없다" 다. 이 둘을 같은 값으로 접지 않는다(I4)
    — `_agents_all_or_none()` 의 계약 그대로다.

    guard(이슈 #841)는 한 이슈에 산 세션은 하나 가드다 — `guard(conn, bg, resume: bool) -> str`
    이 사유를 돌려주면 409 로 끝내고 우편을 남기지 않는다. session 모드는 `guard(conn, sid[:8], False)`,
    resume 모드는 `guard(conn, sid[:8], True)` 를 우편 **앞**에서 부른다(다른 게이트를 다 지난
    뒤다). bg 는 바구니가 실어 온 `bg` 가 아니라 검증된 sid 의 앞 8자다 — 어긋난 바구니가 다른
    세션의 묶음으로 판정받아 조정 이슈의 「현재 조정자만」(`coord.check_wake`)을 비켜 가지 않게.
    conn 이 없으면(None) 부르지 않는다 — 이슈를 물을 DB 가 없다.

    resume 모드는 가드 뒤에 그 세션의 이어 깨우기 자리(`sessionchat._claim_wake`)를 잡는다 —
    세션 대화·조정자 호출(`coord.call`)과 같은 자리라, 둘이 같은 세션에 `--resume` 을 하나씩 내
    사본이 뜨지 않는다(#746). 잡혀 있으면 우편 없이 409 다. 깨웠으면 유예 동안 쥐고, 실패하면
    곧바로 놓는다(세션 대화와 같은 규칙)."""
    t, n = p["target"], len(p["items"])
    pc = ""
    iid = t["issue"]
    first = p["items"][0]
    if t["mode"] == "session":
        sid = t["sid"]
        if not codeinbox.SID_RE.match(sid):
            return 400, {"error": "세션 ID 꼴이 아니다"}
        pc, away = sessguard.where(sid)             # 우편함도 그 PC 의 것이다(이슈 #20676)
        if away:
            return away
        direct, why = _direct(sid)
        if why:
            return 409, {"error": why}
        row = next((a for a in (agents or []) if a.get("sid") == sid), None)
        if row is not None and not row.get("pid"):
            # P51 — 살았음은 pid 다. state 철자("done" 등)와 무관하게 pid 가
            # 없으면 대기자가 없어 우편이 영원히 「대기 중」이다 — 이어 띄우기로만
            # 닿는다.
            return 409, {"error": "그 세션은 멈췄다 — 이어 띄우기를 고르라"}
        live = {a.get("sid") for a in (agents or [])}
        if agents is not None and sid not in live and sid not in (where or {}):
            return 409, {"error": "그 세션이 목록에 없다 — 멈췄으면 이어 띄우기나 새 세션을 고르라"}
        why = guard(conn, sid[:8], False) if guard and conn is not None else ""
        if why:
            return 409, {"error": why}
        full, short = render(p, now, bool(pc))
        full, cut = fit(p, now) if direct else (full, "")
        to = f"[코드 코멘트] {n}곳 → 세션 {t['bg'] or sid[:8]}"
        try:
            mid = dispatch.post_code_mail(sid, full, short, {"items": n, "repo": first["repo"], "ref": first["ref"]})
        except work.Refused as e:               # 앞 검사 뒤에 구동기를 못 물었을 수 있다 — `post_chat` 처럼 사유로 답한다
            return 409, {"error": str(e)}
        except dispatch.errand.Unsure as e:
            return _mail_unsure(e)
        except peersock.PeerError as e:         # 우편은 이렇게 지지 않는다 — 세션에 바로 넣다 진 것이다. 다시 보내지 않는다
            if isinstance(e, peersock.Unsure):
                _log_issue(conn, iid, f"{to} · {sessionchat.UNSURE_FAIL}")
            return 502, {"error": sessionchat.post_why(e), "sid": sid, **sessionchat.unsure_mark(e)}
        if direct:
            _log_issue(conn, iid, to + (f" · {cut}" if cut else ""))
            return 200, {"ok": True, "mode": "session", "sid": sid, "mid": "", "note": cut or "보냄"}
        _log_issue(conn, iid, f"{to} (우편 {mid})")
        return 200, {"ok": True, "mode": "session", "sid": sid, "mid": mid, **(_far_note(pc) if pc else {})}
    if t["mode"] == "resume":
        if not RESUME_OK:
            return 409, {"error": "이어 띄우기를 쓸 수 없다 — 스파이크(Task 3)가 막았다"}
        given_sid = t.get("sid") or ""
        if not codeinbox.SID_RE.match(given_sid) and not BG_RE.match(t["bg"] or ""):
            return 400, {"error": "bg id 꼴이 아니다"}
        pc, away = (sessguard.where(given_sid) if codeinbox.SID_RE.match(given_sid)     # 못 찾은 까닭이 다른 PC 라서일 수 있다
                    else sessguard.where(bg=t["bg"]))
        if away:
            return away
        if agents_all is None and not pc:
            # I4(리뷰 재라운드) — `claude agents --all` 조회 자체가 실패한 것과
            # 「물어봤는데 없다」 는 다른 사실이다. P50 부터는 sid 를 이미 알아도
            # 이 조회가 필요하다(cwd 를 몰라서다) — 그래서 이 게이트는 sid
            # 유효성과 무관하게 선다. `_agents_all_or_none` 의 계약("못 물어본
            # 것을 '없다'로 접지 않는다")을 여기서 깨면 ssh 시간 초과가 "이미
            # 지워졌다" 는 틀린 진단으로 둔갑한다.
            return 502, {"error": f"세션 목록을 못 물어봤다: {agents_all_err or '알 수 없음'}"}
        row = _far_row(t, pc) if pc else _resolve_resume_row(t, agents_all)
        if row is None and pc:
            return 409, {"error": f"{pc} 에서 끝난 세션인데 그 번호를 모른다 — 이어 띄울 수 없다"}
        if row is None:
            return 409, {"error": f"그 세션을 못 찾았다({driver.agents_word(' --all')}) — 이미 지워졌을 수 있다"}
        sid = row.get("sid") or ""
        direct, why = _direct(sid)
        if why:
            return 409, {"error": why}
        if row.get("pid") or pc and any(a.get("sid") == sid and a.get("pid") for a in agents or ()):
            # P51 — 살아 있다(pid 있음). 이어 띄우기가 아니라 그 세션으로 바로
            # 보내야 한다 — 살아 있는 세션에 --resume 을 쓸 이유가 없다.
            return 409, {"error": "그 세션은 살아 있다 — 이어 띄우기 말고 그 세션으로 보내라"}
        cwd = row.get("cwd") or ""
        if not cwd:
            return 409, {"error": "그 세션의 작업 폴더를 모른다 — 이어 띄울 수 없다"}
        if not claude_run.RESUME_CWD_RE.match(cwd):
            # P52 — cwd 는 ssh 경계를 넘어 원격 셸 커맨드의 인자가 된다
            # (claude_run.build_argv) — 검증 없이 그대로 넘기면 공백·`;`·`$()` 가
            # 뒤 슬롯을 밀거나 임의 명령을 태운다.
            return 409, {"error": f"그 세션의 작업 폴더 이름({cwd})은 이어 띄우기에 넘길 수 없다"
                                  " — 영문·숫자·._@+-/ 밖의 문자가 있다"}
        if not pc and not os.path.isdir(cwd):         # 이 PC 의 같은 이름은 다른 폴더다
            return 409, {"error": f"그 세션의 작업 폴더가 없다({cwd}) — 이어 띄울 수 없다"}
        why = guard(conn, sid[:8], True) if guard and conn is not None else ""
        if why:
            return 409, {"error": why}
        import tracker      # 함수 안 — 이 모듈의 다른 tracker 자리와 같다
        ts = tracker.teamsync_for_issue(conn, iid) if iid and conn is not None else None
        why = ts.launch_gate(iid, conn=conn) if ts is not None else ""
        if why:
            # 담당 문턱(이슈 #2294 판 C 3.9) — 남이 담당인 팀 이슈의 쉬는 세션은 이 PC 에서 이어 깨우지 않는다.
            return 409, {"error": why}
        if not sessionchat._claim_wake(sid):
            return 409, {"error": sessionchat.WAKING_BUSY}
        ok, mid, cut = False, "", ""
        full, short = render(p, now, bool(pc))
        try:
            if direct:                          # 우편함이 없다. 이어 띄우는 글이 곧 코멘트다
                text, cut = fit(p, now)
            try:
                mid = "" if direct else dispatch.post_code_mail(sid, full, short, {"items": n, "repo": first["repo"], "ref": first["ref"]})
            except work.Refused as e:
                return 409, {"error": str(e)}
            except dispatch.errand.Unsure as e:     # 우편 없이 깨우면 읽을 것이 없는 턴이 돈다
                return _mail_unsure(e)
            # 우편은 이미 들어갔으니 예외가 여기서 HTML 500 으로 새면 트레이가 mid 를 못 받아 「전달됨」 을 못 쫓는다 — `_call_resume` 이 접는다
            ok, msg = sessionchat._call_resume(functools.partial(resume, raw=True) if direct else resume, sid, text if direct else RESUME_PROMPT, cwd,
                                               wait=TURN_WAIT_S)
        finally:
            sessionchat._release_wake(sid, ok is not False)
        did = {True: "성공", False: "실패", None: "떴는지 모름", sessionchat.RUNS: "이미 돌고 있다"}[ok]
        _log_issue(conn, iid, f"[코드 코멘트] {n}곳 → 멈춘 세션 {t['bg'] or sid[:8]} 이어 띄움 · {did}"
                             + (f" (우편 {mid})" if mid else f" · {cut}" if cut else ""))
        if not ok and direct:                   # 남은 우편이 없다. `mid` 없이 답해야 화면이 바구니를 비우지 않는다
            return 502, {"ok": False, "mode": "resume", "sid": sid, "error": f"이어 띄우지 못했다 — {msg}"}
        if not pc and ok is False and sessguard.waits(msg):     # 아래와 같다 — 실패가 아니라 차례를 기다린다
            return 200, {"ok": False, "mode": "resume", "sid": sid, "mid": mid, "note": f"우편은 들어 있다 — 아직 못 깨웠다. 다음에 깨면 받는다: {msg}"}
        if pc:                  # 우편은 들어갔다 — 502 면 화면이 바구니를 남겨 같은 우편이 또 간다
            why = {True: "", None: f"이어 띄웠는지 모른다: {msg}", False: f"이어 띄우기 실패 — 다음에 깨면 받는다: {msg}"}.get(ok, "이미 돌고 있다")
            return 200, {"ok": bool(ok), "mode": "resume", "sid": sid, **({"unsure": True} if ok is None else {}), **_far_note(pc, why)}
        if ok is None:
            return 502, {"ok": False, "mode": "resume", "sid": sid, "mid": mid, "unsure": True,
                         "note": f"이어 띄웠는지 모른다 — 우편은 들어 있다. 떴으면 곧 받고, 아니면 다음에 깨면 받는다: {msg}"}
        if not ok:
            return 502, {"ok": False, "mode": "resume", "sid": sid, "mid": mid,
                        "note": f"이어 띄우기 실패 — 우편은 남는다, 다음에 깨면 받는다: {msg}"}
        return 200, {"ok": True, "mode": "resume", "sid": sid, "mid": mid, **({"note": cut or "보냄"} if direct else {})}
    if not iid or conn is None:
        return 400, {"error": "이 브랜치의 이슈를 모른다 — 새 세션·로그는 이슈가 있어야 한다"}
    body = render(p, now)[0][:LOG_MAX]
    _log_issue(conn, iid, body)
    if t["mode"] == "log":
        return 200, {"ok": True, "mode": "log", "issue": iid}
    ok, msg = launch(conn, iid, text=body)
    return (200 if ok else 409), {"ok": ok, "mode": "launch", "issue": iid, "note": msg}


def _mail_unsure(e):
    return 502, {"error": f"{sessionchat.UNSURE_FAR}{sessionchat._far_because(e)}. 그 세션이 우편을 받았는지 보고, 안 받았으면 다시 보낸다",
                 "unsure": True}


def status_of(keys):
    """['<sid>:<mid>', …] → {key: {state, at}}. 모르는 꼴은 missing 이다 — 이 머신 우편함(`codeinbox.status`)이다."""
    out = {}
    for k in keys[:50]:
        sid, _, mid = k.partition(":")
        state, at = codeinbox.status(sid, mid)
        out[k] = {"state": state, "at": at}
    return out

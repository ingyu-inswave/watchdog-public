"""forcerelay — 새 세션으로 넘어가기(이슈 #20300, 설계 specs/2026-12-11-20253-pan3-relay-and-find.md 3절).

사람이 대화 면에서 이슈의 산 세션을 끄고 새 세션을 띄운다. 옛 세션에게 아무것도 묻지 않으므로 인계문은 관제소가 기록에서
짓는다(3.2) — 이 모듈의 `gather` 가 기록을 모으고 `build_brief` 가 글로 엮는다. 이 글은 이슈 기록 `[잔여 본문]` 으로 남아 다음
발사문의 「## 이번 회차」가 된다(`issues._current_handoff`). 이 모듈 이름의 「강제 이어달리기」는 이슈 기록·이음매에만 쓰고 화면
이름은 「새 세션으로 넘어가기」 하나다.

글 규칙: 관제소 위치 글자는 `{wd_bin}` 자리표시자만 쓴다(`prompt_pieces.fill_machine` 이 실행 직전 채운다). 사람·세션 글과
이슈 기록·지시는 `prompt_pieces.protect` 로 감싼다 — 자르기는 감싸기 전 원문에서 한다(감싼 겹중괄호를 반으로 자르지 않게).

`bin/session-tail` 은 `tail_main` 을 부른다 — 새 세션이 인계문 「더 읽기」의 명령으로 옛 대화를 필요한 만큼 더 읽는다.

넘기기 일(3.1 의 3~8): `handle_post` 가 가드·표식·첫 글 받아 두기까지 하고 202 로 답한 뒤 스레드(`_spawn`)가 `run` 을 돈다 —
인계문 짓기 → 옛 세션 앞 글 옮기기 → 끄기(15초) → 프로세스 끝내기(SIGTERM, 5초 뒤 SIGKILL, 시작 시각 대조) → 다시 재기 →
띄우기(보통 이슈 또는 조수 원장 길) → 등록 기다리기(60초) → `force` 잠금 → 받아 둔 글 넘기기 → 기록 줄."""
import argparse
import contextlib
import datetime as _dt
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from typing import Callable, NamedTuple

import chain_state
import chathold
import coord
import dispatch
import driver
import errand
import issue_file
import issues
import peersock
import prompt_pieces
import secretary
import secretary_ledger
import sessguard
import sessionchat
import sessionwake
import talk
import tooltoken
import tracker
import transcript
import work
import workledger
import wtread

BRIEF_MAX = issues.CONTINUE_BODY_MAX       # 인계문 합계 — `[잔여 본문]` 상한과 같다(8000)
DIRECTIVE_MAX = 2000                       # 이번 회차 지시
FAR_WAIT_SEC = 3.0                         # 다른 PC 의 HANDOFF.md 를 처음 읽을 때 기다리는 시간
DIRTY_LINES = 20                           # 작업 폴더 `git status --porcelain` 앞 줄
DECISIONS_MAX = 10                         # 열린 결정 제목
LOG_LINES = issues.PROMPT_LOG_MAX          # 이슈 기록 마지막 줄
LAST_TEXTS = 12                            # 옛 세션 마지막 사람·세션 글
TEXT_EACH = 600                            # 글마다 상한
HELD_TEXTS = "없음 — 대화 때의 글은 팀 기록에 싣지 않는다. 필요하면 아래 「더 읽기」의 옛 대화 기록을 읽어라"
HELD_IN_BOX = "없음 — 대화 때의 글은 팀 기록에 싣지 않는다"
FIRST_SOON = "사람의 첫 글이 곧 온다 — 인계문 다음 글로 받는다."
BOX_HAND_MAX = 4000                        # 상자의 세션이 저장한 인계문 — 가림이 늘려도 `BRIEF_MAX` 안에 드는 길이다
GIT_TIMEOUT_S = 5
ROLE_NAME = {"user": "사람", "assistant": "세션"}
# 이슈 기록 창을 채우지 않는 줄 — `issues._logs_block` 과 같은 거르기(결정 재개·대화·조정 사건·조수 원장).
_LOG_SKIP = (issues.DECISION_RESUME_LOG_PREFIX, sessionchat.LOG_TAG, coord.EVENT_LOG_TAG, secretary_ledger.LOG_HEAD)


# ── 옛 세션 마지막 글 ─────────────────────────────────────────────────────

def _items(rows, each=TEXT_EACH):
    """주 전사 행 → [(role, text, ts)] — 곁가지(`isSidechain`) 행은 빼고 `talk.texts` 의 거르기를 줄바꿈을 살려 쓴다."""
    out = []
    for r in rows:
        if not isinstance(r, dict) or r.get("isSidechain") or r.get("type") not in ROLE_NAME:
            continue
        for t in talk.texts(r, keep_lines=True):
            out.append((r["type"], t[:each], str(r.get("timestamp") or "")))
    return out


def last_texts(rows, n=LAST_TEXTS, each=TEXT_EACH, since=None):
    """옛 세션 주 전사의 마지막 사람·세션 text 블록 `n` 개 — [(role, text[:each])], 오래된 것부터. `since`(`plainchat.team_since`)가
    있으면 그 시각보다 뒤의 글만이고, 시각을 모르는 글은 뺀다(대화 때의 글이 팀 기록으로 가지 않게)."""
    items = _items(rows, each)
    if since is not None:
        import plainchat    # 함수 안 — plainchat 이 issues 를 부르고 이 모듈이 issues 를 싣는다
        items = [i for i in items if plainchat.after_ts(i[2], since)]
    return [(role, text) for role, text, _ts in items[-n:]] if n > 0 else []


# ── 모으기 ────────────────────────────────────────────────────────────────

def _git(cwd, args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
    return r.stdout if r.returncode == 0 else ""


def _ask(git, cwd, args):
    if not cwd:
        return ""
    try:
        return git(cwd, args) or ""
    except Exception:  # noqa: BLE001 — 작업 폴더를 못 읽어도 인계문은 지어진다
        return ""


def _round_n(conn, iid, old):
    rows = tracker.sessions_for(conn, iid)
    row = next((r for r in rows if (old.get("bg") and r.get("bg_id") == old["bg"])
                or (old.get("sid") and r.get("claude_sid") == old["sid"])), None)
    return sessionchat._round_n(conn, iid, row) if row is not None else len(rows)


def _log_lines(conn, iid, lifted):
    """이슈 기록 마지막 `LOG_LINES` 줄 — 최근이 위, `issues._logs_block` 과 같은 거르기와 꼴(`- 날짜 글`, 줄바꿈은 접는다).
    `lifted` 는 「이번 회차 지시」로 올린 `[잔여 본문]` 행 id 다 — 자리만 남긴다. 옛 회차 `[잔여 본문]` 은 접는다.
    다른 팀원이 쓴 줄은 발사문과 같은 머리로 감싼다 — 인계문은 다음 회차의 「이 지시가 우선」 자리에 선다(이슈 #20519)."""
    import askcopy      # 함수 안 — `issues._logs_block` 과 같은 까닭
    me, ask = askcopy.me(conn), askcopy.row(conn, iid)
    out, newest_body = [], {True: True, False: True}       # 남이 쓴 것(True)과 내 것을 따로 센다 — `issues._logs_block` 과 같다
    for e in tracker.logs(conn, iid):
        if len(out) >= LOG_LINES:
            break
        text = (e.get("text") or "").replace("\n", " ")
        if text.startswith(_LOG_SKIP):
            continue
        if lifted is not None and e["id"] == lifted:
            text = f"{issues.CONTINUE_BODY_TAG} (이번 회차 인계문 — 전문은 위 「이번 회차 지시」 절)"
            newest_body[False] = False
        elif text.startswith(issues.CONTINUE_BODY_TAG):
            keep = issues.OLD_CONTINUE_BODY_KEEP
            theirs = bool(askcopy.other_writer(e, me))
            if not newest_body[theirs] and len(text) > keep:
                text = f"{tooltoken.close_cut(text[:keep], ' ')} …(옛 회차 잔여 본문 {len(text) - keep}자 접음 — 이미 지나간 지시다)"
            newest_body[theirs] = False
        out.append(f'- {(e.get("at") or "")[:10]} {issues.prompt_log_text(e, text, me, ask)}')
    return out


def _decision_titles(conn, iid):
    """열린 결정 제목 — 다른 팀원이 올린 결정이면 감싼다. 쓴 사람은 그 결정을 올린 로그 줄(`log_id`)에서 읽는다(이슈 #20519)."""
    import askcopy      # 함수 안 — `_log_lines` 와 같은 까닭
    me, out = askcopy.me(conn), []
    for d in tracker.decisions(conn, iid, state="open"):
        r = conn.execute("SELECT by_login FROM issue_log WHERE id=?", (d["log_id"],)).fetchone()
        out.append(issues.prompt_log_text(r, d["title"], me) if r is not None else d["title"])
    return out


def _far_work(iid, pc, cwd):
    """다른 PC 의 세션의 작업 폴더와 인계문 → `gather` 의 칸들. `hand_seen`·`work_seen` 이 거짓이면 못 읽은 것이고 「없다」가 아니다. 떠 둔 것으로 답했으면
    그 시각이 `work_at` 이다."""
    out = {"hand_seen": False, "work_seen": False, "work_at": ""}
    try:
        hand, _text, why = chain_state.far_handoff(iid, pc=pc, wait=FAR_WAIT_SEC)
        out.update(handoff=hand.partition(":")[2], hand_seen=bool(hand) or not why)
    except Exception:  # noqa: BLE001 — 칸 하나가 져도 나머지로 짓는다
        pass
    try:
        inside = [w for w in workledger.far_trees().trees.values() if w.pc == pc and (cwd + "/").startswith(w.path + "/")]
        if inside:
            ch = wtread.far_changes(max(inside, key=lambda w: len(w.path)), wtread.VIEW_WT)
            out.update(branch=ch.branch or "HEAD", work_seen=True, work_at=ch.snap_at if ch.away else "",
                       dirty=[f"{c.raw or c.code} {c.orig and c.orig + ' -> '}{c.path}" for c in ch.by_path.values()])
    except Exception:  # noqa: BLE001
        pass
    return out


def _box_hand(id8, since):
    """API 세션이 저장해 원래 저장소에 와 있는 가장 새 인계문 → {"branch", "at", "text", "size"}, 없으면 None. `since`(`plainchat.team_since`)가
    있으면 그 뒤에 저장한 것만이다 — 이 글은 팀 기록으로 간다."""
    got, _rest = chain_state.box_handoffs({id8}, 1)
    if not got:
        return None
    _bg, branch, at, text, size = got[0]
    if since is not None:
        import plainchat    # 함수 안 — `last_texts` 와 같은 까닭
        if not plainchat.after_ts(at + "+09:00", since):
            return None
    return {"branch": branch, "at": at, "text": text, "size": size}


def gather(conn, iid, old, *, tail=transcript.tail_rows, path_for=transcript.path_sure, git=None, handoff=None,
           current=None):
    """인계문 재료 — `old` 는 `sessguard.live_bound` 행(끌 옛 세션). 읽기만 한다. 칸 하나가 실패해도 빈 값으로 지어진다.
    `n` 은 옛 세션의 회차 번호(정보 면 타임라인과 같은 수, `sessionchat._round_n`)다. 다른 PC 의 세션(`pc`, 이슈 #20676)이면 이 PC 의 git 과
    폴더를 안 본다 — 이 PC 의 같은 이름은 다른 폴더다. 그 PC 의 것을 창구로 읽고(`_far_work`), 못 읽은 것은 까닭을 말한다.

    API 구동기의 세션(이슈 #20643)은 상자 안의 클론에서 일한다. 행의 `cwd` 는 원래 저장소라, 거기서 읽은 브랜치와 고친 파일은 다른 사람의
    것이다. 읽지 않고 `box` 에 가져온 브랜치의 자리를 적는다. `handoff`(이슈 번호로 찾은 워크트리의 `HANDOFF.md`)도 남의 것이라 묻지 않고,
    그 세션이 저장한 인계문을 `box_hand` 에 글로 싣는다."""
    git = git or _git
    handoff = handoff or chain_state.find_handoff
    current = current or issues._current_handoff
    sid = old.get("sid") or ""
    cwd = old.get("cwd") or ""
    cur = None
    try:
        cur = current(iid)
    except Exception:  # noqa: BLE001
        cur = None
    at = ""
    if cur:
        r = conn.execute("SELECT at FROM issue_log WHERE id=?", (cur["id"],)).fetchone()
        at = r[0] if r else ""
    path = (path_for(sid) or "") if sid else ""
    rows = tail(path) if path else []
    import plainchat    # 함수 안 — 위 `last_texts` 와 같은 까닭
    since = plainchat.team_since(conn, iid)     # 대화였던 팀 번호면 바꾼 뒤의 글만 — 이 인계문은 팀 기록으로 간다
    id8, pc = old.get("bg") or sid[:8], old.get("pc") or ""
    box = f"api/{id8}/" if not pc and tracker.driver_of_bg(conn, id8) == driver.API else ""
    try:
        hand, box_hand = ("", _box_hand(id8, since)) if box else ("" if pc else handoff(iid) or "", None)
    except Exception:  # noqa: BLE001
        hand, box_hand = "", None
    far = _far_work(iid, pc, cwd) if pc else {}
    ask = (lambda args: "") if pc or box else (lambda args: _ask(git, cwd, args))
    return {
        "iid": int(iid), "n": _round_n(conn, iid, old), "sid8": sid[:8] or old.get("bg") or "",
        "busy": bool(old.get("busy")),
        "directive": (cur or {}).get("body") or "", "directive_at": at, "handoff": hand, "box_hand": box_hand,
        "pc": pc, "cwd": cwd, "box": box, "branch": ask(["rev-parse", "--abbrev-ref", "HEAD"]).strip(),
        "dirty": [ln for ln in ask(["status", "--porcelain"]).splitlines() if ln.strip()],
        **far,
        "decisions": _decision_titles(conn, iid),
        "logs": _log_lines(conn, iid, cur["id"] if cur else None),
        "texts": last_texts(rows, since=since), "texts_held": since is not None, "transcript": path,
        "more": "{wd_bin}/session-tail " + sid + " --n 40",
        "to_box": not driver.launches_claude(conn, iid),     # 새 세션이 상자에서 돌면 이 머신의 대화 기록을 못 연다. 옛 세션이 어디서 돌았나와 상관없다
    }


# ── 짓기 ──────────────────────────────────────────────────────────────────

def box_work(box, cwd):
    """API 세션이 한 일이 어디 있나 — 줄들. 새 세션의 클론에서 옛 세션의 브랜치는 원격 이름으로만 선다."""
    return [f"옛 세션은 상자 안의 클론에서 일했다. 커밋한 것은 {prompt_pieces.protect(cwd or '?')} 저장소의 `{box}<브랜치>` 에 있다.",
            f"이 세션도 상자의 클론에서 돌면 그 브랜치는 `origin/` 아래에 있다. `git branch -r --format='%(refname:short)' --list 'origin/{box}*'` 로 이름을 보고 "
            f"`git switch -c <브랜치> origin/{box}<브랜치>` 로 이어 간다.",
            "커밋하지 않은 것은 옛 상자에만 있어 여기서 읽지 못했다. 무엇이 남았는지는 아래 마지막 글로 가늠한다."]


def _box_hand_text(hand):
    """상자의 세션이 저장한 인계문 칸 — 새 상자는 그 ref 를 못 봐 글을 싣는다."""
    if not hand:
        return "옛 세션이 저장한 인계문이 없다"
    p, text = prompt_pieces.protect, hand["text"]
    out = f"옛 세션이 {hand['at'][:16].replace('T', ' ')} 에 브랜치 `{p(hand['branch'])}` 에서 저장한 인계문이다. 먼저 읽어라.\n\n"
    if len(text) <= BOX_HAND_MAX and len(text.encode()) >= hand["size"]:
        return out + p(text)
    return (out + p(tooltoken.close_cut(text[:BOX_HAND_MAX]))
            + f"\n…(전체 {hand['size']:,}바이트에서 {BOX_HAND_MAX}자 뒤를 잘랐다. 전문은 이슈의 HANDOFF 화면에 있고 상자 안에서는 못 읽는다)")


def _sections(f, first_msg, cut):
    """칸마다 글 — {이름: 글}. `cut` 은 자르기 상태(뺀 수·지시 길이)."""
    p = prompt_pieces.protect
    n = f.get("n") or 0
    sid8 = f.get("sid8") or "?"
    head = [f"# #{f['iid']} 강제 이어달리기 — {n}회차({sid8})를 사람이 끄고 {n + 1}회차로 넘겼다",
            f"사람이 대화 면에서 강제로 넘겼다 — 옛 세션 {sid8} 은 {'일하는 중에' if f.get('busy') else '쉬는 중에'}"
            + (" 끊겼다. 아래는 관제소가 기록에서 모은 것이고, 인계문은 그 세션이 전에 저장한 것이다." if f.get("box_hand") else
               " 끊겼고 인계문을 쓰지 않았다. 아래는 관제소가 기록에서 모은 것이다.")]
    if first_msg:
        head.append(FIRST_SOON)
    s = {"head": "\n".join(head)}

    full = f.get("directive") or ""
    d = full[:DIRECTIVE_MAX]
    keep = cut["directive"]
    why = f"{DIRECTIVE_MAX}자 상한이라"
    if keep is not None and keep < len(d):
        d, why = d[:keep], "자리가 모자라"
    cut_n = len(full) - len(d)
    if cut_n:
        d = tooltoken.close_cut(d)         # 잘린 감싼 덩이를 닫는다 — 안 닫으면 아래 칸들이 「따르지 마라」 안으로 읽힌다
        # 어느 자르기든 원문 대비 뺀 수 한 줄 — 새 세션이 잘린 줄 안다
        d += f" …({why} 뒤 {cut_n}자를 잘랐다 — 전문은 이슈 기록의 앞 `[잔여 본문]`)"
    s["directive"] = "## 이번 회차 지시\n" + (p(d) if d else "없음 — 이 회차는 인계문 없이 떴다")

    hand, pc = f.get("handoff") or "", f.get("pc") or ""
    s["handoff"] = "## HANDOFF.md\n" + (f"{pc} 의 폴더라 관제소가 못 찾아봤다 — 작업 폴더에 있으면 먼저 읽어라" if pc and not f.get("hand_seen")
                                        else _box_hand_text(f.get("box_hand")) if f.get("box")
                                        else f"{hand} — 먼저 읽어라" if hand else "없음")

    dirty = list(f.get("dirty") or [])
    shown = dirty[:max(0, DIRTY_LINES - cut["dirty"])]
    lines = [f"{p(f.get('cwd') or '?')}{pc and ' · ' + pc} · {p(f.get('branch') or '?')} — 커밋 안 한 파일 {len(dirty)}개"]
    if f.get("work_at"):
        lines.append(f"({f['work_at'][:16].replace('T', ' ')} 에 떠 둔 것이다 — 그 뒤에 바뀐 것은 모른다. 먼저 `git status` 로 확인해라)")
    lines += [p(x) for x in shown]
    if len(dirty) > len(shown):
        lines.append(f"(외 {len(dirty) - len(shown)}줄 — 작업 폴더에서 `git status`)")
    if pc and not f.get("work_seen"):
        lines = [f"{p(f.get('cwd') or '?')} · {pc} — 그 PC 의 폴더라 관제소가 브랜치와 커밋 안 한 파일을 못 봤다. 먼저 `git status` 로 확인해라"]
    elif f.get("box"):
        lines = box_work(f["box"], f.get("cwd"))
    s["work"] = "## 작업 폴더\n" + "\n".join(lines)

    decs = list(f.get("decisions") or [])[:DECISIONS_MAX]
    total = len(f.get("decisions") or [])
    decs = decs[:max(0, len(decs) - cut["decisions"])]
    body = [f"- {p(t)}" for t in decs]
    if total > len(decs):
        body.append(f"(외 {total - len(decs)}건 — 이슈 페이지의 결정)")
    s["decisions"] = "## 열린 결정\n" + ("\n".join(body) if total else "없음")

    logs = list(f.get("logs") or [])[:LOG_LINES]
    shown = logs[:max(0, len(logs) - cut["logs"])]
    body = [p(x) for x in shown]
    if len(logs) > len(shown):
        body.append(f"(오래된 {len(logs) - len(shown)}줄은 자리가 모자라 뺐다 — 이슈 페이지)")
    s["logs"] = "## 이슈 기록\n" + ("\n".join(body) if logs else "없음")

    texts = list(f.get("texts") or [])[-LAST_TEXTS:]
    shown = texts[cut["texts"]:]
    body = []
    if len(texts) > len(shown):
        body.append(f"(오래된 {len(texts) - len(shown)}개는 자리가 모자라 뺐다" + (")" if f.get("to_box") else " — 아래 「더 읽기」 명령으로 읽는다)"))
    body += [f"[{ROLE_NAME.get(role, role)}]\n{p(text[:TEXT_EACH])}" for role, text in shown]
    s["texts"] = f"## {n}회차 마지막 글\n" + ("\n\n".join(body) if texts else "없음" if not f.get("texts_held") else HELD_IN_BOX if f.get("to_box") else HELD_TEXTS)

    if f.get("to_box"):
        s["more"] = "## 더 읽기\n옛 대화 기록은 새 세션의 상자에서 열 수 없다. 위에 없는 것이 꼭 필요하면 결정 카드로 묻는다."
    else:
        s["more"] = ("## 더 읽기\n"
                     f"옛 대화 기록: {f'{pc} 에 있다 — 아래 명령이 찾는다' if pc else f.get('transcript') or '없음'}\n"
                     f"더 읽는 명령: {f.get('more') or ''}")
    return s


_ORDER = ("head", "directive", "handoff", "work", "decisions", "logs", "texts", "more")


def _join(s):
    return "\n\n".join(s[k] for k in _ORDER) + "\n"


def build_brief(f, *, first_msg):
    """인계문 글과 확인 칸 표의 행 — (글, [(이름, 설명, 글자 수)]). 합계가 `BRIEF_MAX` 를 넘으면 아래 칸부터 줄인다 — 마지막 글은
    오래된 것부터 빼고, 다음 이슈 기록 줄(오래된 것부터), 열린 결정, 작업 폴더 줄, 끝으로 이번 회차 지시 꼬리를 자른다. 머리·HANDOFF·
    더 읽기는 자르지 않는다. 「새 세션에 줄 말」(작성 줄 글)은 인계문에 넣지 않고(설계 3.3 — 따로 첫 글로 간다) 보이기만 한다."""
    cut = {"texts": 0, "logs": 0, "decisions": 0, "dirty": 0, "directive": None}
    room = {"texts": len((f.get("texts") or [])[-LAST_TEXTS:]),
            "logs": len((f.get("logs") or [])[:LOG_LINES]),
            "decisions": len((f.get("decisions") or [])[:DECISIONS_MAX]),
            "dirty": min(DIRTY_LINES, len(f.get("dirty") or []))}
    s = _sections(f, first_msg, cut)
    text = _join(s)
    while len(text) > BRIEF_MAX:
        k = next((k for k in ("texts", "logs", "decisions", "dirty") if cut[k] < room[k]), None)
        if k is not None:
            cut[k] += 1
        else:
            d = (f.get("directive") or "")[:DIRECTIVE_MAX]
            now = len(d) if cut["directive"] is None else cut["directive"]
            if now <= 0:
                break                      # 자를 칸이 없다 — 머리·HANDOFF·더 읽기만으로 넘친다
            cut["directive"] = max(0, now - (len(text) - BRIEF_MAX) - 1)
        s = _sections(f, first_msg, cut)
        text = _join(s)
    n = f.get("n") or 0
    at = f.get("directive_at") or ""
    dirty = f.get("dirty") or []
    far = f"{f['pc']} 의 폴더라 못 봤다" if f.get("pc") else ""
    far_hand, far = far if not f.get("hand_seen") else "", far if not f.get("work_seen") else ""
    decs = f.get("decisions") or []
    parts = [
        ("이번 회차 지시", f"이슈 기록 [잔여 본문] {at[11:16]}" if f.get("directive") else "없음",
         len(s["directive"]) if f.get("directive") else 0),
        ("HANDOFF.md", far_hand or f.get("handoff") or (f"옛 세션이 저장한 글 · 브랜치 {f['box_hand']['branch']}" if f.get("box_hand") else "없음"),
         len(s["handoff"]) if f.get("handoff") or f.get("box_hand") else 0),
        ("작업 폴더", f"커밋한 것은 {f['box']}<브랜치> · 커밋 안 한 것은 옛 상자에만" if f.get("box")
         else f"{f.get('cwd') or '?'} · 커밋 안 한 파일{far and '은 ' + far or f' {len(dirty)}개'}", len(s["work"])),
        ("열린 결정", f"{len(decs)}건" if decs else "없음", len(s["decisions"]) if decs else 0),
        ("이슈 기록", f"마지막 {len((f.get('logs') or [])[:LOG_LINES])}줄", len(s["logs"]) if f.get("logs") else 0),
        (f"{n}회차 마지막 글", f"나·세션 {len((f.get('texts') or [])[-LAST_TEXTS:])}개 원문",
         len(s["texts"]) if f.get("texts") else 0),
        ("옛 대화 기록", "새 세션이 못 연다" if f.get("to_box") else "경로와 더 읽는 명령", len(s["more"])),
        ("새 세션에 줄 말", "글 칸의 글" if first_msg else "없음", None),
    ]
    return text, parts


# ── 넘기기 일 ────────────────────────────────────────────────────────────

KIND = "force_relay"
KILL_GRACE_S = 5                     # SIGTERM 뒤 SIGKILL 까지
REGISTER_WAIT_S = 60                 # 새 세션이 등록부에 나타나기를 기다리는 상한
LEASE_SEC = 300                      # 일 장부 임대 — 표식 낡음(`tracker.RELAY_STALE_SEC`)과 같다
NOT_REGISTERED = "60초 안에 새 세션이 등록되지 않았다"
AUDIT_TAG = "[강제 이어달리기]"
FAIL_TAG = "[강제 이어달리기 실패]"
CUT_BUSY = " · 일하는 중에 끊음"
HELD_LEFT = " · 새 세션 소켓이 아직 없어 받아 둔 글 {n}개는 다음에 넘긴다"
HELD_SHUT = " · {pc} 의 길이 닫혀 받아 둔 글 {n}개는 다음에 넘긴다"
FAIL_BEGIN = "begin"                 # 표식은 섰는데 끄기 전에 멈췄다(첨부 저장·스레드 띄우기) — 옛 세션은 그대로다
STAGE_NAME = {FAIL_BEGIN: "시작", "stop": "끄기", "launch": "띄우기"}
REFUSE = {
    "coord": "조정 이슈는 coord-handover 로 넘긴다",
    "none": "이 이슈에 산 세션이 없다 — 다시 띄우기를 쓴다",
    "human": "사람이 띄운 세션은 끄지 않는다",
    "lease": "인계 중이다 — 끝나면 다시 한다",
    "waking": "세션을 깨우는 중이다 — 끝나면 다시 한다",
    "busy_relay": "이미 넘기는 중",
    "moved": "그새 세션 상태가 바뀌었다",
}
_REST = ("idle", "waiting")


def server_state(live):
    """산 세션들의 상태 한 낱말 — 하나라도 `idle`·`waiting` 밖이면 `busy`, 없고 `waiting` 이 있으면 `wait`, 아니면 `idle`."""
    sts = [s.get("status") or "" for s in live]
    if any(st not in _REST for st in sts):
        return "busy"
    return "wait" if "waiting" in sts else "idle"


def moved(confirm_state, live):
    """확인 칸이 본 상태와 지금이 「일하는 중」 여부로 갈렸나 — 확인 칸의 끊기는 일 줄이 그 여부만 가르기 때문이다."""
    return (confirm_state == "busy") != (server_state(live) == "busy")


def _refuse(code):
    return 409, {"error": REFUSE[code], "code": code}


def _away(conn, iid, registry):
    """이 이슈의 산 세션을 다 끌 수 없거나, 끈 뒤에 `check_start` 가 다른 PC 나 떴는지 모르는 띄우기 때문에 거절할 이슈면 (코드, 응답), 아니면
    None(이슈 #20676). 하나라도 끄기 전에 묻는다 — 끄고 나서 거절을 받으면 세션만 잃는다. 새 회차는 앞 회차가 돈 PC 에 뜨니(`issues._launch_core`)
    그 자리(`there=None`)로 묻고, 끌 세션들이 사라진 목록으로 묻는다. 다른 PC 가 없고 이 PC 의 띄우기도 다리를 안 지나면 SQL 이 없다."""
    try:
        if not sessguard.may_block():
            return None
        rows = (registry or sessguard.registry_rows)()
        live = sessguard.live_bound(conn, iid, rows)
        pc, why = sessguard.stop_elsewhere(conn, iid, rows, live)
        if not why:
            off = {s["bg"] for s in live} | {s["sid"] for s in live if s["sid"]}
            pc, why = sessguard.start_elsewhere(conn, iid, [r for r in rows if r["bg"] not in off and r["sid"] not in off], None)
    except sessguard.RegistryError as e:
        return 503, {"error": f"세션 레지스트리를 못 읽었다 — {e}"}
    return (409, {"error": why, "elsewhere": pc, "code": "elsewhere"}) if why else None


def _no_place(conn, iid):
    """새 회차가 뜰 PC 에 띄울 자리가 없으면(`issues._place` — 저장소의 묶음, 폴더 신뢰) (코드, 응답), 있으면 None. 다른 PC 가 있을 때만 끄기 앞에서
    묻는다: 그 PC 가 폴더를 아직 안 알렸을 수 있다."""
    try:
        refused = issues._place(conn, iid)[2] if sessguard.has_far() else None
    except sessguard.RegistryError as e:
        return 503, {"error": f"세션 레지스트리를 못 읽었다 — {e}"}
    return (409, {"error": refused.reason, "code": "place"}) if refused is not None else None


def refusal(conn, iid, issue, live, *, owned, waking, registry=None):
    """넘길 수 없는 까닭 → (409, {error, code}), 넘길 수 있으면 None. 차례는 조정 이슈 → 닿지 않는 PC(`_away`) → 산 세션 없음 →
    사람이 띄운 세션 → 인계 잠금 → 깨우는 중 → 이미 넘기는 중(설계 3.1 의 1단계) → 띄울 자리(`_no_place`). 잠금을 보기 전에 `check_start` 와 같이 열린 잠금을 먼저 정리한다
    (`resolve_leases`) — 지난 넘기기가 연 `force` 잠금은 옛 세대가 꺼졌으면 여기서 닫혀 다음 누름을 막지 않는다."""
    if coord.is_coord(issue):
        return _refuse("coord")
    away = _away(conn, iid, registry)      # 「산 세션이 없다」보다 앞이다 — 다시 띄우기도 거절되는데 그걸 쓰라고 하게 된다
    if away:
        return away
    if not live:
        return _refuse("none")
    # 관제소가 이어 띄웠던 세션도 사람이 터미널에서 다시 열었으면 그 사람의 것이다(이슈 #20544)
    if any(s["bg"] not in owned or sessguard.in_terminal(s) for s in live):
        return _refuse("human")
    sessguard.resolve_leases(conn, iid=iid, registry=registry)
    if tracker.leases_open(conn, iid):
        return _refuse("lease")
    if any(waking(s["sid"]) for s in live if s.get("sid")):
        return _refuse("waking")
    if tracker.relay_active(conn, iid):
        return _refuse("busy_relay")
    return _no_place(conn, iid)


def _waking(sid):
    return sessionchat.waking(sid) or sessionwake.running(sid)


def _check_upload(text, files, convert, now):
    """글·첨부 검사 — `sessionchat.send` 와 같은 400. 통과면 (이미지, 파일, None), 아니면 (None, None, (400, 응답))."""
    if len(text) > sessionchat.TEXT_MAX:
        return None, None, (400, {"error": f"글이 {sessionchat.TEXT_MAX:,}자를 넘는다({len(text):,}자)"})
    if len(files) > issue_file.MAX_UPLOAD_FILES:
        return None, None, (400, {"error": f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다"})
    if sum(len(f.get("data") or b"") for f in files) > issue_file.MAX_UPLOAD_BYTES:
        return None, None, (400, {"error": f"파일 합계가 {issue_file.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 를 넘는다"})
    kw = {"now": now} if convert is None else {"convert": convert, "now": now}
    ok_imgs, ok_files, bad = sessionchat.prepare_files(files, **kw) if files else ([], [], [])
    if bad:
        return None, None, (400, {"error": "파일을 받지 못했다 — 아무것도 보내지 않았다",
                                  "files": [{"name": n, "reason": w} for n, w in bad]})
    return ok_imgs, ok_files, None


@tracker.manual_entry
def handle_post(iid, fields, files, *, registry=None, spawn=None, convert=None, now=None):
    """`POST /issues/<id>/relay-now` 한 번 → (코드, 응답). 가드를 지나면 넘기는 중 표식을 세우고 작성 줄 글을 받아 둔 첫 글로
    남긴 뒤 넘기기 스레드를 띄우고 곧바로 202 다. 이 이슈의 산 세션을 모두 끈다(`olds`) — 인계문과 감사 줄은 가장 새 세션
    (`old_bg`)으로 짓는다. 표식을 세운 뒤 끄기 전에 멈추면(첨부 저장 실패·스레드 못 띄움·예외) 표식을 `failed`/`begin` 으로 내리고
    쓴 글을 `keep` 으로 돌려준다 — 끄기는 해 보지 않았다."""
    registry = registry or sessguard.registry_rows
    now = time.time() if now is None else now
    files = list(files or [])
    conn = tracker.connect()
    try:
        issue = tracker.get(conn, iid)
        if issue is None:
            return 404, {"error": f"#{iid} 이슈가 없다"}
        try:
            rows = registry()
        except sessguard.RegistryError as e:
            return 503, {"error": f"세션 레지스트리를 못 읽었다 — {e}"}
        live = sessguard.live_bound(conn, iid, rows)
        refused = refusal(conn, iid, issue, live, owned=tracker.owned_bg_ids(conn), waking=_waking,
                          registry=lambda: rows)
        if refused is not None:
            return refused
        if moved(sessionchat._one(fields, "confirm_state"), live):
            return 409, {"error": REFUSE["moved"], "code": "moved", "state": server_state(live)}
        if why := driver.refusal(conn, iid):     # 끄고 나서 거절을 받으면 세션만 잃는다(이슈 #20632)
            return 409, {"error": why, "code": "driver"}
        text = sessionchat._text_field(fields, "text")
        try:
            reuse = sessionchat._form_fids(conn, iid, fields)       # 고쳐 다시 고른 이 이슈 첨부(보통 보내기와 같은 400)
        except ValueError as e:
            return 400, {"error": str(e)}
        if len(files) + len(reuse) > issue_file.MAX_UPLOAD_FILES:
            return 400, {"error": f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다"}
        ok_imgs, ok_files, err = _check_upload(text, files, convert, now)
        if err is not None:
            return err
        old = live[0]
        n_old = _round_n(conn, iid, old)
        n_new = len(tracker.sessions_for(conn, iid)) + 1
        rid = tracker.relay_begin(conn, iid, {"old_bg": old["bg"], "old_sid": old.get("sid") or ""})
        if rid is None:
            return _refuse("busy_relay")
        first, saved = None, []
        try:
            if text or files or reuse:
                mid = sessionchat.new_mid()
                try:
                    row_fids = sessionchat._attach(conn, iid, mid, text, ok_imgs, ok_files, None, now, reuse=reuse, say=False)[0]
                except sessionchat._SAVE_ERRORS as e:
                    _fail_begin(conn, iid, rid, None, f"첨부를 저장하지 못했다 — {_why(e)}", text=text, fids=reuse)
                    return sessionchat._save_fail(e)
                saved = list(row_fids)     # 받아 둔 행을 못 써도 저장한 첨부를 keep 에 싣는다(파일만 보낸 글)
                first = tracker.park_chat(conn, iid, mid, text, row_fids, kind="first")
            tracker.relay_set(conn, rid, "asked", first=first, busy=server_state(live) == "busy",
                              old_bg=old["bg"], old_sid=old.get("sid") or "",
                              olds=[[s["bg"], s.get("sid") or ""] for s in live], n_old=n_old, n_new=n_new,
                              sec=secretary_ledger.is_secretary(issue), user=tracker.src_user_now())
            (spawn or _spawn)(rid)
        except BaseException as e:
            _fail_begin(conn, iid, rid, first, f"넘기기 일을 못 띄웠다 — {_why(e)}", text=text, fids=saved)
            raise
        return 202, {"ok": 1, "id": rid, "n_new": n_new}
    finally:
        conn.close()


def _why(e):
    return issues._one_line(str(e) or e.__class__.__name__)


def _guarded(what, fn, *a, **kw):
    """복구 한 걸음 — 실패해도 다음 걸음을 막지 않는다(stderr 한 줄). 성공하면 값, 실패하면 None."""
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001 — 실패 갈래 안의 실패는 표식·쓴 글을 잃게 하지 않는다
        print(f"[forcerelay] {what} 실패:", file=sys.stderr, flush=True)
        traceback.print_exc()
        return None


def _files_of(conn, iid, fids):
    """첨부 번호 → [{id, name, img}] — 던지지 않는다(이름을 못 읽으면 번호만 싣는다)."""
    fids = list(fids or ())
    try:
        info = sessionchat.chat_files(conn, iid, [{"fids": ",".join(map(str, fids))}])
        return [{"id": f, "name": info[f][0], "img": info[f][1]} for f in fids if f in info]
    except Exception:  # noqa: BLE001
        return [{"id": f, "name": "", "img": False} for f in fids]


def _keep_of(conn, iid, cid, text="", fids=()):
    """작성 줄로 돌려줄 첫 글 — `{"text", "files": [{id, name, img}]}`. 받아 둔 첫 행이 없으면 `text` 와 `fids`(저장한 첨부)로
    짓고, 둘 다 없으면 None. 파일만 보낸 글도 첨부 번호가 실려 다시 고를 수 있다. 던지지 않는다."""
    try:
        row = _chat_row(conn, cid) if cid else None
    except Exception:  # noqa: BLE001
        row = None
    if row is None or row.get("state") != "held":
        return {"text": text, "files": _files_of(conn, iid, fids)} if (text or fids) else None
    return {"text": row.get("text") or "", "files": _files_of(conn, iid, sessionchat._fid_list(row.get("fids")))}


def _fail_begin(conn, iid, rid, first, why, *, text="", fids=()):
    """끄기 전 실패 — 쓴 글을 `keep` 으로 적어 표식을 먼저 내리고, keep 이 적혔을 때만 받아 둔 첫 행을 지운다(못 적었으면 그 행이
    받아 둔 채 남아 다음에 뜨는 세션이 받는다 — 글이 사라지지 않게)."""
    keep = _keep_of(conn, iid, first, text, fids)
    stored = _guarded("표식 내리기", tracker.relay_set, conn, rid, "failed", fail=FAIL_BEGIN, why=why, keep=keep)
    if first and stored:
        _guarded("첫 글 거두기", tracker.drop_parked_chat, conn, iid, first)
    _guarded("기록 줄", tracker.add_log, conn, iid, f"{FAIL_TAG} {STAGE_NAME[FAIL_BEGIN]} — {why}")


def _first_line(text):
    return issues._one_line(((text or "").strip().splitlines() or [""])[0])


def _thread(rid, iid, db_path):
    """스레드 몸 — 요청자를 다시 세우고 `work.run` 으로 일 장부 행을 남기며 돈다. 예외는 stderr(표식은 `run` 이 내린다)."""
    user = None
    try:
        c = tracker.connect(db_path)
        try:
            r = tracker.relay_by_id(c, rid)
        finally:
            c.close()
        user = (r or {}).get("d", {}).get("user")
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    tracker.set_src("web", "강제 이어달리기", session="", user=user)
    try:
        with tracker.src_user_scope(user):
            work.run(KIND, {"rid": int(rid)}, issue_id=iid, lease_sec=LEASE_SEC)
    except Exception:  # noqa: BLE001 — 스레드는 조용히 죽지 않는다
        traceback.print_exc()
    finally:
        tracker.clear_src()


def _spawn(rid):
    """넘기기 스레드 하나 — 시험은 이 자리를 갈아 끼운다(루트 conftest 가 늘 막는다). 사람 발사 표지를 실어 넘긴다."""
    db = tracker.DB_PATH
    c = tracker.connect(db)
    try:
        r = tracker.relay_by_id(c, rid)
    finally:
        c.close()
    iid = int(r["issue_id"]) if r is not None else None
    threading.Thread(target=tracker.carry_manual(lambda: _thread(int(rid), iid, db)), name=f"force-relay-{int(rid)}",
                     daemon=True).start()


def _kill(pid, sig):
    """진짜 신호 — 루트 conftest 가 이 자리를 막는다(시험은 진짜 프로세스를 죽이지 않는다)."""
    os.kill(pid, sig)


class Deps(NamedTuple):
    """`run` 이 바깥에 닿는 자리 — 기본값은 진짜 함수(부를 때 모듈 이름을 풀어 시험의 monkeypatch 가 따라온다)."""
    registry: Callable = lambda: sessguard.registry_rows()
    stop: Callable = lambda bg: dispatch.stop_session(bg)
    kill: Callable = lambda pid, sig: _kill(pid, sig)
    read_start: Callable = lambda pid: sessguard.proc_start(pid)
    sleep: Callable = lambda s: time.sleep(s)
    clock: Callable = lambda: time.monotonic()
    launch: Callable = lambda *a: issues._launch_core(*a)
    sec_start: Callable = lambda conn, **kw: secretary.start(conn, **kw)
    post: Callable = lambda sock, body: dispatch.post_chat(sock, body)
    lookup: Callable = lambda sid: peersock.lookup(sid)
    tail: Callable = lambda path: transcript.tail_rows(path)
    path_for: Callable = lambda sid: transcript.path_sure(sid)
    git: Callable = lambda cwd, args: _git(cwd, args)
    sock_exists: Callable = lambda sock: peersock.there(sock)


def terminate(pid, start, *, kill, read_start, sleep, clock, grace=KILL_GRACE_S):
    """등록부 pid 를 끝낸다 → 이제 없나. 시작 시각이 등록부 값(`start`)과 다르면 pid 를 재사용한 남의 프로세스이거나 이미
    없으니 손대지 않고 True. SIGTERM → `grace` 초 동안 0.2초마다 확인 → 남으면 SIGKILL → 한 번 더 확인."""
    if not pid or not start or read_start(pid) != start:
        return True
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 0.2)):
        try:
            kill(pid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        end = clock() + wait
        while True:
            if read_start(pid) != start:
                return True
            if clock() >= end:
                break
            sleep(0.2)
    return read_start(pid) != start


def _end(row, deps):
    """등록부 행의 프로세스를 끝낸다(`terminate`) → 못 끝낸 까닭, 끝냈으면 빈 글. 다른 PC 의 세션이면 그 PC 에 시킨다 — 그 pid 로 여기 `/proc` 을
    보지 않는다. 거울이 따라올 때까지(`STOP_WAIT_S`) 기다린다. 안 그러면 끝낸 세션이 산 목록에 남아 보인다."""
    pc = row.get("pc")
    at = row.get("proc") or {} if pc else {"pid": row.get("pid"), "start": row.get("proc_start")}
    pid, start = at.get("pid"), at.get("start") or ""
    if not start:
        return f"시작 시각을 못 읽어 프로세스를 끝내지 않았다(pid {pid})"
    if not pc:
        gone = terminate(pid, start, kill=deps.kill, read_start=deps.read_start, sleep=deps.sleep, clock=deps.clock)
        return "" if gone else f"프로세스를 끝내지 못했다(pid {pid})"
    try:
        if not errand.call(pc, "kill", {"pid": pid, "start": start})["gone"]:
            return f"{pc} 에서 프로세스를 끝내지 못했다(pid {pid})"
    except errand.Refused as e:
        return f"프로세스를 끝내지 않았다 — {e}"
    except errand.Unsure as e:
        return f"프로세스를 끝냈는지 모른다 — {e}"
    end = deps.clock() + sessguard.STOP_WAIT_S
    while _alive(deps, row["bg"]) and deps.clock() < end:
        deps.sleep(0.5)
    return ""


def _sock_up(deps, sock):
    """지금 그 소켓에 넣을 수 있나. 닿지 않는 PC 의 것이면 거짓이다 — 두 자리 모두 받아 둔 글을 그대로 두고 다음에 다시 본다."""
    try:
        return deps.sock_exists(sock)
    except peersock.RegistryError:
        return False


def _chat_row(conn, cid):
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (int(cid),)).fetchone()
    return dict(r) if r is not None else None


def _enqueue_after(conn, cid):
    row = _chat_row(conn, cid)
    if row is None:
        return
    try:
        sessionchat.enqueue_after(conn, row)
    except (sqlite3.Error, work.Refused) as e:
        tracker.set_session_chat_state(conn, cid, "failed", reason=f"{sessionchat.AFTER_ENQUEUE_FAIL}: {e}",
                                       only_from="after")


def deliver(conn, iid, *, sid, sock, post, n_new):
    """받아 둔 글을 받는 세션(`sid`·`sock`)에 넘긴다 → 넘긴 수. 차례는 첫 글(`first`)이 맨 앞, 나머지는 id 순. `first`·`gap`·
    `queue` 는 소켓으로 보내고 `sent` + `[대화]` 기록 줄, `after` 는 그 세션의 끝난 뒤 보내기로 다시 건다. 소켓 실패면 그 행은
    받는 세션 앞 `failed` + 까닭이다(다시 보내기가 산다). `sock` 이 비면 아무것도 안 하고 0 이다. `n_new` 는 받는 세션의 회차 번호다(기록 줄의 받는 이 이름이 없을 때).

    보내는 순간에 다른 PC 의 길이 닫혔으면 그 글부터 받아 둔 채 둔다.

    행마다 **먼저 집고(`unpark_chat` 한 문장) 그다음 보낸다** — 넘기는 길이 셋(넘기기 일·발사 길의 `adopt`·5분 점검과 재기동
    복구의 `deliver_orphans`)이라 둘이 겹쳐도 한 행은 한 번만 간다. 집은 뒤 보내기가 실패하면 그 행을 `failed` 로 내린다."""
    if not sock:
        return 0                           # 받는 소켓이 아직 없다 — 받아 둔 채 두고 다음 넘기기가 넘긴다
    rows = sorted(tracker.parked_chats(conn, iid), key=lambda r: (r.get("reason") != "first", r["id"]))
    srow = next((r for r in tracker.sessions_for(conn, iid) if r.get("claude_sid") == sid), None)
    who = sessionchat._who(srow, sid) if sid else f"{n_new}회차"
    n = 0
    for r in rows:
        if r.get("reason") == "after":
            if tracker.unpark_chat(conn, r["id"], sid=sid, state="after"):
                _enqueue_after(conn, r["id"])
                n += 1
            continue
        if peersock.split(sock)[0]:        # 첨부는 「보냄」으로 잡기 전에 — 올리는 동안 콘솔이 죽어도 받아 둔 채다
            with contextlib.suppress(OSError):
                issue_file.place_ahead(sock, sessionchat.body_of(conn, iid, r))
        if not tracker.unpark_chat(conn, r["id"], sid=sid, state="sent"):
            continue                       # 다른 넘기기가 이미 집었다
        try:
            post(sock, sessionchat.body_of(conn, iid, r))
        except (peersock.PeerError, OSError) as e:
            if sessionchat.put_off(e):     # 안 들어간 것을 안다(그 PC 의 길이 그새 닫혔다) — 받아 둔 채 5분 점검이 다시 넘긴다
                tracker.repark_chat(conn, r["id"], kind=r["reason"], only_from="sent")
                break
            tracker.set_session_chat_state(conn, r["id"], "failed", reason=sessionchat.post_why(e),
                                           only_from="sent", sid=sid)
            continue
        info = sessionchat.chat_files(conn, iid, [r])
        n_img = sum(1 for v in info.values() if v[1])
        tracker.add_log(conn, iid, sessionchat._log_line(who, r.get("text") or "", n_img, len(info) - n_img,
                                                         f"{r['mid']}, socket"))
        n += 1
    return n


class _Fail(Exception):
    """넘기기 실패 — `stage` 는 `stop` 또는 `launch`."""

    def __init__(self, stage, why):
        super().__init__(why)
        self.stage, self.why = stage, why


def _olds(d):
    """끌 옛 세션들 — [(bg, sid)]. 옛 행(`olds` 없음)은 `old_bg`·`old_sid` 하나."""
    got = [(str(bg), str(sid or "")) for bg, sid in d.get("olds") or () if bg]
    return got or ([(d.get("old_bg") or "", d.get("old_sid") or "")] if d.get("old_bg") else [])


def _hold_kind(row):
    """들고 있던 글(이슈 #20705)을 받아 둘 갈래 — 「끝난 뒤」 바람이 적힌 글만 `after`, 나머지는 틈 글이다."""
    return "after" if row.get("reason") == "after" else "gap"


def _move_old(conn, iid, old_sid, deps):
    """옛 세션 앞으로 걸린 글(몇 초 들고 있는 `hold` 행, 끝난 뒤 보내기 `after` 행, 옛 큐의 안 읽은 `sent` 행)을 받아 둔다 → [[cid, 원래 상태, old_sid]].
    들고 있던 글을 넘기는 자리(`chathold.lock`)를 잡고 고른다 — 소켓에 넣는 도중인 글은 다 들어간 뒤에 옛 큐에서 보인다. 이 자리를 잡은
    쪽은 넘기기 일을 기다리지 않는다(끄기는 상한이 있고, 넘기기는 이 표식을 보면 받아 두고 돌아온다)."""
    if not old_sid:
        return []
    with chathold.lock(iid):
        return _move_old_rows(conn, iid, old_sid, deps)


def _move_old_rows(conn, iid, old_sid, deps):
    out = []
    for r in tracker.hold_chats(conn, iid, old_sid):       # 두면 끈 옛 세션을 깨운다(이슈 #20705)
        if tracker.repark_chat(conn, r["id"], kind=_hold_kind(r), only_from="hold"):
            out.append([int(r["id"]), "hold", old_sid])
    for r in conn.execute("SELECT id FROM issue_session_chat WHERE issue_id=? AND sid=? AND state='after' ORDER BY id",
                          (int(iid), old_sid)).fetchall():
        if tracker.repark_chat(conn, r["id"], kind="after", only_from="after"):
            out.append([int(r["id"]), "after", old_sid])
    path = deps.path_for(old_sid) or ""
    mids = [q["mid"] for q in transcript.unread_queue(deps.tail(path) if path else []) if q.get("mid")]
    for mid in mids:
        r = conn.execute("SELECT id FROM issue_session_chat WHERE issue_id=? AND sid=? AND mid=? AND state='sent'"
                         " ORDER BY id DESC LIMIT 1", (int(iid), old_sid, mid)).fetchone()
        if r is not None and tracker.repark_chat(conn, r["id"], kind="queue", only_from="sent"):
            out.append([int(r["id"]), "sent", old_sid])
    return out


def _alive(deps, bg):
    try:
        return any(r["bg"] == bg for r in deps.registry())
    except sessguard.RegistryError:
        return True


def _stop_one(bg, deps, setst):
    """세션 하나를 끈다 — 끄기 요청(15초) → 프로세스 끝내기 → 작업 기록 지우기. 실패면 그 까닭, 꺼졌으면 None. 닿지 않는 PC 의
    세션이면 끄기 요청도 안 보내고 그 까닭이다."""
    away = sessguard.elsewhere_answer(bg=bg)
    if away:
        return away[1]["error"]
    ok, why = sessguard.stop_confirm(bg, stop=deps.stop, registry=deps.registry, wait_s=sessguard.STOP_WAIT_S,
                                     sleep=deps.sleep, clock=deps.clock)
    if ok:
        return None
    setst("killing")
    try:
        row = next((r for r in deps.registry() if r["bg"] == bg), None)
    except sessguard.RegistryError as e:
        return f"{why} · 끝낼 프로세스를 못 찾았다 — {e}"
    if sessguard.in_terminal(row):          # 확인 칸을 지난 뒤 사람이 터미널에서 열었다 — 그 프로세스를 끝내지 않는다
        return f"{why} · 사람 터미널에 켜져 있어 프로세스를 끝내지 않았다"
    if row is not None:
        left = _end(row, deps)
        if left:
            return f"{why} · {left}"
    try:
        deps.stop(bg)              # 작업 기록 지우기 — 턴 도중에 죽은 세션이 `blocked` 로 남지 않게
    except Exception:  # noqa: BLE001
        pass
    if _alive(deps, bg):
        return f"{why} · 프로세스를 끝낸 뒤에도 등록부에 남았다"
    return None


def _stop(conn, iid, olds, deps, setst, done):
    """산 세션을 모두 끄고 다시 잰다 — 실패면 `_Fail("stop")`. 끈 bg 는 `done` 에 쌓인다(실패 글이 「이미 끈 세션」을 말한다)."""
    setst("stopping")
    for bg, _sid in olds:
        why = _stop_one(bg, deps, setst)
        if why:
            raise _Fail("stop", _stop_why(bg, why, done))
        done.append(bg)
    v = sessguard.check_start(conn, iid, relay_ok=True, registry=deps.registry, stop=deps.stop, there=None)
    if not v.ok:
        raise _Fail("stop", _stop_why("", v.reason, done))


def _stop_why(bg, why, done):
    head = f"{bg} — {why}" if bg else why
    return head + (f" · 이미 끈 세션 {', '.join(done)}" if done else "")


def _sec_launch(conn, iid, issue, deps):
    """조수 이슈 띄우기 → (새 bg, 조수 발사문). **이 이슈**만 띄운다 — `secretary.start` 는 이슈를 열쇠로 고르므로(`find_open`),
    열쇠가 있으면 그 열쇠의 열린 조수가 이 이슈인지 먼저 보고 답의 이슈도 다시 본다. 열쇠가 빈 옛 조수는 `start` 의 기본 열쇠가
    남의 조수를 고르거나 새로 만들므로, 같은 걸음(하루 접기 → 발사문 → 발사 알맹이)을 이 이슈에 바로 한다."""
    key = secretary.key_of(issue)
    gen = secretary.generation(conn, iid)
    if not key:
        secretary._fold_day(conn, iid)
        row = tracker.get(conn, iid) or issue
        prompt = secretary.build_prompt(conn, row, gen=gen)
        res = deps.launch(conn, iid, row, dict(secretary.LAUNCH_OPTS), prompt)
        if res.kind != "ok" or not res.bg:
            raise _Fail("launch", _not_up(conn, iid, _first_line(res.reason) or "조수를 띄우지 못했다", res.maybe, deps))
        return res.bg, prompt
    cur = secretary.find_open(conn, key)
    if cur is None or int(cur["id"]) != iid:
        other = f"#{cur['id']}" if cur is not None else "없음"
        raise _Fail("launch", f"열쇠 {key} 의 열린 조수가 이 이슈가 아니다({other}) — 띄우지 않았다")
    try:
        res = deps.sec_start(conn, repo=key,
                             guard=lambda c, i, k: sessguard.check_start(c, i, relay_ok=True, registry=deps.registry,
                                                                         stop=deps.stop, there=None),
                             before=secretary._fold_day)
    except secretary.Refused as e:
        raise _Fail("launch", _first_line(str(e))) from None
    if res.get("issue") != iid:
        raise _Fail("launch", f"조수 시작이 다른 이슈 #{res.get('issue')} 를 골랐다 — 새 세대로 치지 않는다")
    if not res.get("launched") or not res.get("bg"):
        raise _Fail("launch", _not_up(conn, iid, _first_line(res.get("reason") or "조수를 띄우지 못했다"), res.get("maybe"), deps))
    # 띄울 때와 같은 발사문 — 하루 접기 뒤 본문, 띄우기 전에 잰 세대
    return res["bg"], secretary.build_prompt(conn, tracker.get(conn, iid) or issue, gen=gen)


def _launch(conn, iid, issue, d, brief, deps, setst):
    """띄우기 → (새 bg, 인계문). 실패면 `_Fail("launch")`. 인계문 `[잔여 본문]` 은 `launching` 을 세우기 **앞**에 남긴다 — 둘 사이에서
    콘솔이 죽으면 재기동 복구(`_recover_one`)가 끄기 앞 단계로 보고 다시 남긴다(빠지지 않고 겹칠 뿐이다)."""
    if d.get("sec"):
        setst("launching")
        return _sec_launch(conn, iid, issue, deps)
    try:
        issues._log_continue_body(conn, iid, brief)
    except Exception as e:  # noqa: BLE001 — 옛 세션은 이미 껐다: 끄기 되돌리기가 아니라 띄우기 실패다
        setst("launching")
        raise _Fail("launch", f"인계문을 남기지 못했다 — {_why(e)}") from None
    setst("launching")
    row = tracker.get(conn, iid) or issue
    opts = issues.manual_launch_opts(conn, iid, row, carry=True)
    res = deps.launch(conn, iid, row, opts, issues.session_prompt(row, opts["mode"]))
    if res.kind != "ok" or not res.bg:
        raise _Fail("launch", _not_up(conn, iid, _first_line(res.reason) or "띄우지 못했다", res.maybe, deps))
    return res.bg, brief


def _not_up(conn, iid, why, maybe, deps):
    """새 회차가 안 뜬 까닭 `why` — 다리로 보내 떴는지 모르면(`maybe`) 가드가 그동안 새로 안 띄운다는 말을 잇는다. 뜬 것으로 밝혀지면 정산
    (`issues.bind_settled`)이 회차로 세우고, 받아 둔 글은 5분 점검이 넘긴다."""
    held = _away(conn, iid, deps.registry) if maybe else None
    return f"{why} · {held[1]['error']}" if held else why


def _wait_registered(bg, deps):
    """새 bg 가 등록부에 나타나고 그 수신 소켓 파일이 생기기를 `REGISTER_WAIT_S` 까지 1초마다 본다 → (등록부 행, 소켓 경로).
    끝내 행이 없으면 `_Fail("launch", NOT_REGISTERED)`. 행은 있는데 소켓이 아직이면 소켓 경로는 빈 글이다 — 그때 받아 둔 글은
    넘기지 않고 둔다(다음 넘기기가 넘긴다)."""
    end = deps.clock() + REGISTER_WAIT_S
    hit = None
    while True:
        try:
            hit = next((r for r in deps.registry() if r["bg"] == bg), None) or hit
        except sessguard.RegistryError:
            pass
        sock = (hit or {}).get("sock") or ""
        if sock and _sock_up(deps, sock):
            return hit, sock
        if deps.clock() >= end:
            if hit is None:
                shut = sessionchat.shut_why(bg=bg)          # 떴다는 답은 왔다 — 그 PC 가 끊겨 여기서 안 보인다
                raise _Fail("launch", NOT_REGISTERED + (f" — {shut}" if shut else ""))
            return hit, ""
        deps.sleep(1)


def _fail_stop(conn, iid, rid, d, why, deps, *, fail="stop"):
    """끄기 실패 — 첫 글을 `keep` 으로 적어 표식을 먼저 내린다(쓴 글이 사라지지 않게). keep 이 적혔을 때만 받아 둔 첫 행을
    거두고, 옮긴 글을 원래 세션 앞으로 돌리고, 그사이 받아 둔 틈 글은 아직 살아 있는 옛 세션 소켓으로 넘긴다. 걸음마다 실패해도
    다음 걸음을 한다. 잠금은 열지 않았다. `fail` 은 단계 이름(`stop`, 재기동 복구가 끄기 전이면 `begin`)이다."""
    first = d.get("first")
    keep = _keep_of(conn, iid, first)
    stored = _guarded("표식 내리기", tracker.relay_set, conn, rid, "failed", fail=fail, why=why, keep=keep)
    if first and stored:
        _guarded("첫 글 거두기", tracker.drop_parked_chat, conn, iid, first)
    held = False
    for cid, st, sid in d.get("moved") or ():
        if st == "after":
            if _guarded("끝난 뒤 보내기 되돌리기", tracker.unpark_chat, conn, cid, sid=sid, state="after"):
                _guarded("끝난 뒤 보내기 다시 걸기", _enqueue_after, conn, cid)
        elif st == "hold":
            held = _guarded("들고 있던 글 되돌리기", chathold.restore, conn, iid, cid, sid) or held
        else:
            _guarded("큐 글 되돌리기", tracker.unpark_chat, conn, cid, sid=sid, state="sent")
    _guarded("기록 줄", tracker.add_log, conn, iid, f"{FAIL_TAG} {STAGE_NAME[fail]} — {why}")
    if held and tracker.parked_chats(conn, iid):           # 틈 글보다 먼저 보낸 글이다
        _guarded("들고 있던 글 먼저 넘기기", chathold.flush, conn, iid)
    for _bg, sid in _olds(d):              # 틈 글 — 산 세션이 하나라도 있으면 그리로
        try:
            reg = deps.lookup(sid) if sid else None
        except peersock.RegistryError:
            reg = None
        if reg and reg.get("sock"):
            _guarded("틈 글 넘기기", deliver, conn, iid, sid=sid, sock=reg["sock"], post=deps.post,
                     n_new=d.get("n_old") or 0)
            break


def run(rid, *, deps=None, conn=None):
    """넘기기 일 몸통 → 끝 상태(`done`·`failed`). 행이 활성이 아니면 아무것도 안 하고 지금 상태를 돌려준다. 몸통은 요청자
    (`detail.user`) 아래에서 돈다 — 새 세션 행의 사람이 누른 사람이 된다. 예상 밖 예외는 표식을 실패로 내린 뒤 올린다."""
    deps = deps or Deps()
    own = conn is None
    conn = conn or tracker.connect()
    try:
        row = tracker.relay_by_id(conn, rid)
        if row is None:
            return ""
        if row["state"] not in tracker.RELAY_ACTIVE:
            return row["state"]
        with tracker.src_user_scope(row["d"].get("user")):
            return _run(conn, row, deps)
    finally:
        if own:
            conn.close()


_BEFORE_LAUNCH = ("asked", "stopping", "killing")


def _run(conn, row, deps):
    if row["d"].get("round"):              # 끌 옛 세션이 없다 — 대화 화면의 글이 새 회차를 띄운다(이슈 #20808)
        import newround                    # 늦은 import — newround 가 이 모듈을 싣는다
        return newround.run(conn, row, deps)
    rid, iid, d = row["id"], int(row["issue_id"]), dict(row["d"])
    stage = [row["state"]]
    restoring = [False]

    def setst(state, **upd):
        tracker.relay_set(conn, rid, state, **upd)
        stage[0] = state

    old_bg, old_sid = d.get("old_bg") or "", d.get("old_sid") or ""
    olds = _olds(d)
    err = None
    try:
        try:
            issue = tracker.get(conn, iid)
            brief = ""
            if not d.get("sec"):
                try:
                    rows = deps.registry()
                except sessguard.RegistryError:
                    rows = []
                old = next((s for s in sessguard.live_bound(conn, iid, rows) if s["bg"] == old_bg),
                           {"bg": old_bg, "sid": old_sid, "busy": d.get("busy"), "cwd": "", "pc": sessguard.row_pc(old_sid, old_bg)})
                old = {**old, "busy": bool(d.get("busy"))}
                brief, _parts = build_brief(gather(conn, iid, old, tail=deps.tail, path_for=deps.path_for,
                                                   git=deps.git), first_msg=bool(d.get("first")))
                setst(stage[0], brief=brief, brief_len=len(brief))
            if why := driver.refusal(conn, iid):     # 누른 뒤에 구동기가 깨졌다 — 끄기 앞에서 한 번 더 묻는다(이슈 #20632)
                raise _Fail("stop", why)
            if away := _away(conn, iid, deps.registry) or _no_place(conn, iid):     # 누른 뒤에 그 PC 가 끊겼거나 세션이 거기서 떴다
                raise _Fail("stop", away[1]["error"])
            d["moved"] = []
            for _bg, sid in olds:
                d["moved"] += _move_old(conn, iid, sid, deps)
            setst(stage[0], moved=d["moved"])
            _stop(conn, iid, olds, deps, setst, [])
            new_bg, brief = _launch(conn, iid, issue, d, brief, deps, setst)
            if d.get("sec"):
                setst(stage[0], brief=brief, brief_len=len(brief))
            hit, sock = _wait_registered(new_bg, deps)
            new_sid = hit.get("sid") or ""
            sessguard.open_lease(conn, iid, "force", old_bg, new_bg)
            deliver(conn, iid, sid=new_sid, sock=sock, post=deps.post, n_new=d.get("n_new") or 0)
            setst("done", new_bg=new_bg, new_sid=new_sid)
            deliver(conn, iid, sid=new_sid, sock=sock, post=deps.post, n_new=d.get("n_new") or 0)
            far = peersock.split(sock)[0]
            left = len(tracker.parked_chats(conn, iid)) if far or not sock else 0
            wait = (HELD_SHUT if far else HELD_LEFT).format(n=left, pc=far) if left else ""
            tracker.add_log(conn, iid, f"{AUDIT_TAG} 옛 {old_sid[:8] or old_bg} → 새 {new_sid[:8] or new_bg}"
                                       f" · 인계문 {len(brief)}자" + (CUT_BUSY if d.get("busy") else "")
                                       + wait)
            return "done"
        except _Fail as f:
            if f.stage == "stop":
                restoring[0] = True
                _fail_stop(conn, iid, rid, d, f.why, deps)
            else:
                tracker.relay_set(conn, rid, "failed", fail="launch", why=f.why)
                tracker.add_log(conn, iid, f"{FAIL_TAG} {STAGE_NAME['launch']} — {f.why}")
            return "failed"
    except BaseException as e:
        err = e
        if stage[0] in _BEFORE_LAUNCH and not restoring[0]:
            # 끄기까지의 예상 밖 예외 — 끄기 실패와 같은 되돌리기(첫 글 keep, 옮긴 글 되돌림, 틈 글)
            restoring[0] = True
            _guarded("끄기 단계 되돌리기", _fail_stop, conn, iid, rid, d, _why(e), deps, fail=_fail_of(stage[0]))
        raise
    finally:
        _lower(conn, iid, rid, stage[0], err)


def _fail_of(stage):
    """단계 → 실패 이름 — 띄우는 중은 `launch`, 끄기 앞(`asked`: 인계문 짓기·글 옮기기)은 `begin`(끄기를 해 보지 않았다), 그 밖 `stop`."""
    return "launch" if stage == "launching" else FAIL_BEGIN if stage == "asked" else "stop"


def _lower(conn, iid, rid, stage, err):
    """끝에 표식이 아직 활성이면 실패로 내린다 — 어느 갈래에서 무엇이 던져도 표식이 300초 동안 서 있지 않게."""
    try:
        r = tracker.relay_by_id(conn, rid)
        if r is None or r["state"] not in tracker.RELAY_ACTIVE:
            return
        fail = _fail_of(stage)
        why = _why(err) if err is not None else "넘기기가 끝을 적지 못했다"
        if tracker.relay_set(conn, rid, "failed", fail=fail, why=why):
            tracker.add_log(conn, iid, f"{FAIL_TAG} {STAGE_NAME[fail]} — {why}")
    except Exception:  # noqa: BLE001 — 원래 예외를 올린다
        traceback.print_exc()


def run_job(p):
    """`force_relay` 일 하나 → (값, 끝 상태, 결과)(`work.register` 꼴)."""
    st = run(int(p["rid"]))
    return st, ("done" if st == "done" else "failed"), {"state": st}


work.register(KIND, run_job)


# ── 받아 둔 글의 다른 넘기는 길 ──────────────────────────────────────────
# 넘기기 일이 새 세션 소켓을 못 보고 끝났거나(받아 둔 채 `done`) 띄우기에 실패하면 받아 둔 글은 남는다. 그 글은 다음에 뜨는
# 세션이 받는다 — 발사 길(`issues._launch_core`·`_auto_launch`)의 `adopt`, 5분 점검(`deliver_orphans`), 콘솔 재기동 복구
# (`recover`). 셋 다 `deliver` 로 넘기고, `deliver` 가 행마다 먼저 집으므로 겹쳐도 한 번만 간다.

MARK_WAIT = "새 세션으로 넘기는 중 — 새 세션이 뜨면 보낸다"
MARK_RETRY = "새 세션으로 넘기는 중 — 새 세션이 뜬 뒤 다시 눌러라"     # 사람이 누른 「지금 보내기」 — 그 행은 저절로 안 간다
RECOVER_WHY = "콘솔이 다시 떴다"


def park_send(conn, iid, mid, text, ok_imgs, ok_files, old, now, reuse=(), *, resend_of=None, once=""):
    """넘기는 중에 보낸 글(`sessionchat.send`) → (코드, 응답). 옛 세션을 깨우거나 그 소켓에 보내지 않고 첨부를 저장해 받아 둔
    `gap` 행으로 둔다 — 넘기기 일이 새 세션에 넘긴다. 받아 두는 사이에 넘기기가 끝났으면(끝난 뒤 훑기를 지났을 수 있다) 지금
    넘긴다(못 넘기면 5분 점검이 넘긴다). `resend_of`(다시 보내기)는 받아 둔 행에 실린다 — 옛 행이 「다시 보냈다」가 되어 한 번
    더 누르면 보통 길과 같이 `late: resent` 다."""
    try:
        row_fids = sessionchat._attach(conn, iid, mid, text, ok_imgs, ok_files, old, now, reuse=reuse, say=False)[0]
    except sessionchat._SAVE_ERRORS as e:
        return sessionchat._save_fail(e)
    cid = tracker.park_chat(conn, iid, mid, text, row_fids, kind="gap", resend_of=resend_of, once=once)
    if not tracker.relay_active(conn, iid):
        _guarded("늦은 틈 글 넘기기", _deliver_issue, conn, iid, Deps())
    return 200, {"ok": True, "state": "held", "mid": mid, "chat_id": cid, "parked": 1}


def park_row(conn, iid, row):
    """넘기는 중에 때가 된 들고 있던 글(이슈 #20705)을 받아 둔다 → 받아 뒀나(그새 취소했으면 False). `park_send` 와 같이 그 사이
    넘기기가 끝났으면 지금 넘긴다."""
    if not tracker.repark_chat(conn, row["id"], kind=_hold_kind(row), only_from="hold"):
        return False
    if not tracker.relay_active(conn, iid):
        _guarded("늦은 틈 글 넘기기", _deliver_issue, conn, iid, Deps())
    return True


def _deliver_issue(conn, iid, deps):
    """그 이슈의 받아 둔 글을 지금 산 묶인 세션(소켓 파일 있음, 가장 새 세션)에 넘긴다 → 넘긴 수. 넘기는 중이면 0 — 도는 일이
    직접 넘긴다."""
    if not tracker.parked_chats(conn, iid) or tracker.relay_active(conn, iid):
        return 0
    try:
        rows = deps.registry()
    except sessguard.RegistryError:
        return 0
    live = [s for s in sessguard.live_bound(conn, iid, rows)
            if s.get("sid") and s.get("sock") and _sock_up(deps, s["sock"])]
    if not live:
        return 0
    order = [r.get("bg_id") for r in tracker.sessions_for(conn, iid)]      # 가장 새 세션이 앞
    s = min(live, key=lambda s: order.index(s["bg"]) if s["bg"] in order else len(order))
    return deliver(conn, iid, sid=s["sid"], sock=s["sock"], post=deps.post, n_new=_round_n(conn, iid, s))


def deliver_orphans(conn, *, registry=None, deps=None):
    """받아 둔 글이 남은 이슈마다 산 묶인 세션이 있으면 넘긴다 → 넘긴 수(5분 점검). 넘기는 중인 이슈는 건드리지 않는다 — 도는
    일이 있다. 한 이슈의 실패가 다른 이슈를 막지 않는다."""
    deps = deps or Deps()
    if registry is not None:
        deps = deps._replace(registry=registry)
    n = 0
    for iid in tracker.parked_issues(conn):
        n += _guarded(f"#{iid} 받아 둔 글 넘기기", _deliver_issue, conn, iid, deps) or 0
    return n


def _recover_one(conn, row, deps):
    """도는 스레드 없이 남은 relay 행 하나를 실패로 내린다 → 내렸나. 끄기 앞 단계인데 옛 세션이 아직 살았으면 끄기 실패와 같은
    되돌리기(`_fail_stop`, 단계 `begin`·`stop`). 옛 세션이 다 꺼졌으면 띄우기 실패다 — 인계문을 `[잔여 본문]` 으로 남기고
    (띄우기 앞이었으면) 받아 둔 글은 다음에 뜨는 세션이 받는다."""
    rid, iid, d, st = row["id"], int(row["issue_id"]), dict(row["d"]), row["state"]
    if st in _BEFORE_LAUNCH and any(_alive(deps, bg) for bg, _sid in _olds(d)):
        _fail_stop(conn, iid, rid, d, RECOVER_WHY, deps, fail=FAIL_BEGIN if st == "asked" else "stop")
        return True
    if st in _BEFORE_LAUNCH and d.get("brief") and not d.get("sec"):
        issues._log_continue_body(conn, iid, d["brief"])
    if tracker.relay_set(conn, rid, "failed", fail="launch", why=RECOVER_WHY):
        tracker.add_log(conn, iid, f"{FAIL_TAG} {STAGE_NAME['launch']} — {RECOVER_WHY}")
        return True
    return False


def recover(conn, *, registry=None, deps=None):
    """콘솔이 다시 뜬 뒤 — 끝나지 않은 relay 행(그 스레드는 이제 없다)을 실패로 내리고(`why` = 「콘솔이 다시 떴다」, `fail` 은
    단계로), 받아 둔 글이 남은 이슈는 산 묶인 세션에 넘긴다(`deliver_orphans`) → 고친 수(내린 행 + 넘긴 글)."""
    deps = deps or Deps()
    if registry is not None:
        deps = deps._replace(registry=registry)
    fixed = sum(1 for row in tracker.relay_unfinished(conn)
                if _guarded(f"relay 행 {row['id']} 복구", _recover_one, conn, row, deps))
    return fixed + deliver_orphans(conn, deps=deps)


def adopt(conn, iid, bg):
    """발사 길이 새 세션 `bg` 를 기록한 뒤 — 받아 둔 글이 있고 넘기는 중이 아니면 그 세션이 뜨기를 기다려 넘기는 스레드를 띄운다
    → 띄웠나. 넘기는 중이면 그 일이 직접 넘긴다."""
    if not bg or not tracker.parked_chats(conn, iid) or tracker.relay_active(conn, iid):
        return False
    _spawn_deliver(int(iid), bg)
    return True


def deliver_when_up(conn, iid, bg, *, deps=None):
    """새 세션 `bg` 가 등록부에 서고 소켓 파일이 생기기를 `REGISTER_WAIT_S` 까지 기다려 받아 둔 글을 넘긴다 → 넘긴 수. 끝내
    안 서면 0 — 받아 둔 채 두고 5분 점검이 넘긴다."""
    deps = deps or Deps()
    try:
        hit, sock = _wait_registered(bg, deps)
    except _Fail:
        return 0
    if not sock or tracker.relay_active(conn, iid):
        return 0
    s = {"bg": bg, "sid": hit.get("sid") or ""}
    return deliver(conn, iid, sid=s["sid"], sock=sock, post=deps.post, n_new=_round_n(conn, iid, s))


def _deliver_thread(iid, bg, db, user=None):
    tracker.set_src("web", "받아 둔 글 넘기기", session="", user=user)
    try:
        c = tracker.connect(db)
        try:
            deliver_when_up(c, iid, bg)
        finally:
            c.close()
    except Exception:  # noqa: BLE001 — 스레드는 조용히 죽지 않는다(받아 둔 글은 5분 점검이 넘긴다)
        traceback.print_exc()
    finally:
        tracker.clear_src()


def _spawn_deliver(iid, bg):
    """받아 둔 글 넘기기 스레드 하나 — 시험은 이 자리를 갈아 끼운다(루트 conftest 가 늘 막는다)."""
    db, user = tracker.DB_PATH, tracker.src_user_now()      # 띄운 사람을 기록 줄 출처로 이어 싣는다
    threading.Thread(target=lambda: _deliver_thread(int(iid), bg, db, user), name=f"force-relay-adopt-{int(iid)}",
                     daemon=True).start()


# ── 확인 칸·이음매가 읽는 것(GET) ────────────────────────────────────────

def preview(conn, iid, *, registry=None, deps=None):
    """확인 칸 재료(`GET /issues/<id>/relay-now/preview`) → (코드, 응답). 지금 지을 인계문과 칸 표, 옛·새 회차, 일하는 중인지,
    새 세션이 뜰 모델 라벨. 읽기만 한다 — 표식도 행도 쓰지 않는다. 산 세션이 없으면 409 `none`, 닿지 않는 PC 때문이면 409
    `elsewhere`. 다른 PC 의 폴더면 `dirty` 는 null 이다."""
    import talkacts                # 늦은 import — 화면 라벨 자리에서만
    deps = deps or Deps()
    if registry is not None:
        deps = deps._replace(registry=registry)
    issue = tracker.get(conn, iid)
    if issue is None:
        return 404, {"error": f"#{iid} 이슈가 없다"}
    try:
        rows = deps.registry()
    except sessguard.RegistryError as e:
        return 503, {"error": f"세션 레지스트리를 못 읽었다 — {e}"}
    live = sessguard.live_bound(conn, iid, rows)
    with tracker.hand_press(preview=True):      # 누르면 될 것을 여기서 거절하지 않는다
        away = _away(conn, iid, deps.registry)
    if away:
        return away
    if not live:
        return _refuse("none")
    old = live[0]                      # `handle_post` 와 같은 세션으로 짓는다
    f = gather(conn, iid, old, tail=deps.tail, path_for=deps.path_for, git=deps.git)
    text, parts = build_brief(f, first_msg=False)
    text = _shown(text)
    sec = secretary_ledger.is_secretary(issue)
    opts = secretary.LAUNCH_OPTS if sec else issues.manual_launch_opts(conn, iid, issue, carry=True)
    state = server_state(live)
    model, eff = driver.launch_values(opts.get("model"), opts.get("effort"))     # `-` 는 「effort 기본」 자리 값이다(tracker·coord 와 같이 빈 값으로)
    return 200, {"ok": 1, "n_old": f["n"], "n_new": len(tracker.sessions_for(conn, iid)) + 1,
                 "busy": state == "busy", "state": state, "sec": sec, "cwd": old.get("cwd") or "",
                 "dirty": None if f["pc"] and not f["work_seen"] else len(f["dirty"]), "box": f["box"], "model": talkacts.label(model, None if eff in ("", "-") else eff),
                 "parts": [list(p) for p in parts], "len": len(text), "text": text}


def _shown(text):
    """보기 글 — 위치 자리표시를 지금 값으로 채운다(`prompt_pieces.fill_machine`, 사람 글의 겹중괄호는 글자로). 적어 두는 인계문과
    발사 길은 채우지 않은 채 두고 실행 직전에 채운다. 채울 수 없는 자리가 남으면 원문 그대로 보인다(보기만 하는 길이다)."""
    try:
        return prompt_pieces.fill_machine(text)
    except ValueError:
        return text


def brief_of(conn, iid, sid8):
    """이음매의 「인계문 n자 보기」(`GET /issues/<id>/relay-now/brief?sid8=`) → (코드, 응답). 그 새 세션(`new_bg`)으로 끝난 relay
    행의 인계문. 없으면 404, sid8 이 bg id 꼴이 아니면 400."""
    import claude_run              # 늦은 import — 이 길에서만
    if not claude_run.is_bg_id(sid8 or ""):
        return 400, {"error": "세션 id 꼴이 아니다"}
    row = next((r for r in reversed(tracker.relay_done_rows(conn, iid)) if r["d"].get("new_bg") == sid8), None)
    if row is None:
        return 404, {"error": "그 세션으로 넘긴 기록이 없다"}
    d = row["d"]
    return 200, {"ok": 1, "text": _shown(d.get("brief") or ""), "len": d.get("brief_len") or len(d.get("brief") or ""),
                 "sec": bool(d.get("sec"))}


def stage_of(conn, iid):
    """대화 면이 그릴 넘기기 단계 → dict 또는 None. 마지막 relay 행이 활성이고 낡지 않았으면 `{"st": 단계, "id", "n_old", "n_new",
    "sec"}`, `failed` 이고 그 행 `updated` 뒤에 선 세션 행(넘기기가 띄운 `new_bg` 는 빼고)이 없으면 같은 칸에 `fail`·`why`·`keep`·
    `old_bg` 를 더한 `{"st": "failed", …}`(판단 11 — 실패 줄은 다음 넘기기나 다음 세션 시작까지 남는다), 그 밖은 None. 읽기만 한다."""
    r = tracker.relay_row(conn, iid)
    if r is None:
        return None
    d = r["d"]
    base = {"id": r["id"], "n_old": d.get("n_old"), "n_new": d.get("n_new"), "sec": bool(d.get("sec")),
            **({"round": 1} if d.get("round") else {})}
    if r["state"] in tracker.RELAY_ACTIVE:
        return dict(base, st=r["state"]) if tracker.relay_active(conn, iid) else None
    if r["state"] != "failed" or d.get("round") and not tracker.parked_chats(conn, iid):
        return None                        # 새 회차를 못 띄운 줄(이슈 #20808)은 받아 둔 글이 기다리는 동안만 선다 — 글이 이미 갔으면 다시 띄울 것이 없다
    upd, own = str(r.get("updated") or ""), d.get("new_bg") or ""
    if any(str(s.get("created") or "") >= upd and (not own or s.get("bg_id") != own) for s in tracker.sessions_for(conn, iid)):
        return None
    return dict(base, st="failed", fail=d.get("fail") or "", why=d.get("why") or "", keep=d.get("keep"),
                old_bg=d.get("old_bg") or "")


def stamp(conn, iid):
    """흐름 도장 재료 — 마지막 relay 행의 `(id, state, updated, 표식이 섰나)`, 없으면 `()`. 이슈 단위 행(`sid=''`)이라 세션 행 재료에
    안 든다. 넷째 칸은 행이 그대로여도 300초가 지나 표식이 낡으면 바뀐다 — 그때 `stage_of` 가 None 이 되니 단계 그림을 걷게."""
    r = conn.execute("SELECT id, state, updated FROM session_ctl WHERE issue_id=? AND kind=? AND sid='' ORDER BY id DESC LIMIT 1",
                     (int(iid), tracker.RELAY_CTL)).fetchone()
    return (*tuple(r), tracker.relay_active(conn, iid) is not None) if r is not None else ()


# ── bin/session-tail ─────────────────────────────────────────────────────

def _hhmm(ts):
    try:
        return _dt.datetime.fromisoformat(ts).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return "--:--"


def tail_main(argv):
    """`bin/session-tail <sid> [--n 40] [--before K]` — 그 세션 주 전사의 마지막 사람·세션 글 `n` 개를 「[역할 HH:MM] 글」 꼴로
    찍는다(뒤에서 `K` 개를 건너뛰고 그 앞). 글은 자르지 않는다. 전사가 없으면 rc 1 과 한 줄."""
    ap = argparse.ArgumentParser(prog="session-tail", description="옛 세션 대화의 마지막 글을 읽는다(강제 이어달리기 인계문의 더 읽기)")
    ap.add_argument("sid", help="세션 id(전체)")
    ap.add_argument("--n", type=int, default=40, help="찍을 글 수(기본 40)")
    ap.add_argument("--before", type=int, default=0, help="마지막 K 개를 건너뛰고 그 앞을 찍는다")
    a = ap.parse_args(argv)
    path = transcript.path_for(a.sid)
    if not path:
        import owner            # 함수 안 — 이 명령만 쓴다
        where = " (이 PC 에서 찾았다. 다른 PC 에서 돈 세션의 기록은 관제소 화면에서 본다)" if owner.worker() else ""
        print(f"전사가 없다 — {a.sid}{where}", file=sys.stderr)
        return 1
    want = max(0, a.n) + max(0, a.before)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    limit = transcript.TAIL_BYTES
    while True:                         # 끝에서부터 읽고, 모자라면 넓힌다 — 큰 전사를 통째로 읽지 않게
        items = _items(transcript.tail_rows(path, limit=limit), each=None)
        if len(items) >= want or limit >= size:
            break
        limit *= 4
    end = max(0, len(items) - max(0, a.before))
    for role, text, ts in items[max(0, end - max(0, a.n)):end]:
        print(f"[{ROLE_NAME.get(role, role)} {_hhmm(ts)}] {text}\n")
    return 0


if __name__ == "__main__":     # pragma: no cover — bin/session-tail 이 부른다
    sys.exit(tail_main(sys.argv[1:]))

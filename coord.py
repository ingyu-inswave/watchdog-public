"""coord — 관제소 조정자(이슈 #841, Gas Town 의 Mayor 를 옮긴 것).

큰 일 하나를 맡은 조정 이슈(태그 `조정`)에 붙는 상주 세션이 조정자다. 관제소에 동시에
하나만 있고(`coord_slot` 한 행), 조정 이슈의 「발사」는 그 세션을 부르는 것이다(`call`).
조정자는 코드를 읽지 않고 원장·이슈·합격선만 쓴다 — 역할 지시문 `prompts/coordinator.md`.

조각(부모가 조정 이슈인 이슈)에 생긴 일은 관제소가 우편(`coord_event`)과 찌르기로
조정자에게 전한다. **보내기는 콘솔 프로세스만 한다** — 깨우기 자리
(`sessionchat._claim_wake`)가 콘솔 메모리라, 다른 프로세스가 각자 깨우면 같은 세션에
`--resume` 이 두 번 나가 기록되지 않는 사본이 뜬다(#746). 이 모듈이 세션 대화와 그
자리를 일부러 함께 쓴다. 콘솔 밖 프로세스(머지 워커·감시 tick·batch.service)는 우편 행을
쓰고 콘솔 API(`POST /api/coord/deliver`·`/api/coord/call`)로 부탁만 한다(`poke`·
`call_via_console`).

`sessguard` 위에 얹힌다 — 가드는 조정자를 모른다."""
import datetime
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import claude_run
import config
import defaults
import dispatch
import driver
import errand
import launchgate
import ledger
import movedrow
import notify
import pcpick
import peersock
import prompt_pieces
import recheck
import repos
import sessguard
import sessionchat
import tracker
import transcript
from config import OPS_SVC_BASE

COORD_TAG = tracker.COORD_TAG
EVENT_LOG_TAG = "[조정 사건]"
LEDGER_LOG_TAG = "[계획 원장]"
CALL_LOG_TAG = "[조정]"
PROMPT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "prompts", "coordinator.md")
WAKE_UNSURE = "떴는지 모른다"
UP_WAIT_S, UP_EVERY_S = 6.0, 0.5        # 이미 도는 조정자의 소켓이 등록부에 서기를 기다리는 때
EVENT_LABEL = {"close": "닫힘", "merge": "머지", "merge_fail": "머지 실패",
               "decision": "결정 필요", "finding": "발견", "stall": "멈춤", "release": "보류 풀림"}
# 조각 세션이 조정 이슈 로그에 남기는 발견 줄(이슈 #841) — 판 밖 발견, 머지를 기다릴 잔여, 합격선 안에서 끝내지
# 못한 일이다. 조각은 `issue-followup` 을 어느 갈래로도 못 써서(이슈 #883) 후속 이슈 대신 이 줄로 남긴다
# (`issues.followup_block` 의 조각 꼬리가 같은 꼴을 적으라고 한다). 번호가 그 조정 이슈의 조각이면 발견 사건이
# 된다(`issues.handle_log`). 줄 하나에 맞춰 쓴다 — 호출자가 줄마다 먹인다.
FINDING_RE = re.compile(r"\A\[조각 #([1-9][0-9]{0,5}) 발견\][ \t]*(.*)\Z", re.S)
# 조정자에게 보내기·띄우기를 콘솔 안에서 줄 세운다(call·deliver_all·handover).
_LOCK = threading.Lock()
# 이 프로세스가 콘솔인가 — 콘솔 `main()` 이 기동 때 켠다. 깨우기 자리(`sessionchat._claim_wake`)와
# `_LOCK` 이 콘솔 메모리라 조정자 호출은 콘솔 안에서만 한다. batch.service·머지 워커도
# `issues._auto_launch` 를 부르는 별도 프로세스라, 거기서 부르면 같은 세션에 `--resume` 이 둘
# 나갈 수 있다(#746). 그 갈래는 이 표지를 보고 콘솔에 부탁한다(`call_via_console`·`poke`).
IN_CONSOLE = False


def is_coord(row):
    # 판정은 `tracker.has_coord_tag` 한 곳이다(이슈 #841 최종 리뷰 I-1) — SQL 절·일괄 조회가 같은 판정을 따른다.
    return tracker.has_coord_tag((row or {}).get("tags"))


def parent_coord(conn, iid, row=None):
    """조각이면 그 조정 이슈 번호, 아니면 None."""
    row = row if row is not None else tracker.get(conn, iid)
    pid = (row or {}).get("parent_id")
    if not pid:
        return None
    return pid if is_coord(tracker.get(conn, pid)) else None


class Elsewhere(sessguard.RegistryError):
    """칸의 조정자가 닿지 않는 PC 에 있다(이슈 #20676). 글은 PC 이름으로 시작한다(`sessguard.away_why`)."""


def _slot_row(slot, registry):
    """칸의 세션의 `(산 등록부 행 또는 None, 그 세션이 있는 PC — 이 PC 거나 다른 PC 로 옮겨 가 이제 안 잇는 세션이면 빈 글)`."""
    sid = slot.get("sid") or ""
    r = next((x for x in registry() if x["bg"] == slot["bg_id"] or (sid and x["sid"] == sid)), None)
    if r is not None:
        return r, r.get("pc", "")
    away = "" if movedrow.is_gone(slot["bg_id"]) else sessguard.home_pc(sid=sid, bg=slot["bg_id"])
    return None, "" if away and _let_go(slot, away) else away


def _let_go(slot, pc):
    """끊긴 `pc` 의 조정자를 관제소가 놓았나(`pcmove.let_slot_go`) — 격리 파일에 있다. 격리가 멈추고 비운 뒤에도 칸이 그대로면 그 PC 에서 끝난 조정자다."""
    return any(s["bg"] == slot["bg_id"] for s in sessguard._held_back(pc))


def slot_pc(conn):
    """칸의 조정자가 있는 다른 PC, 이 PC 거나 칸이 비었으면 빈 글(이슈 #20676) — 조정 이슈를 잇는 것은 묶인 세션이 아니라 이 조정자다.
    못 읽으면 `sessguard.RegistryError`."""
    slot = tracker.coord_slot(conn)
    return "" if slot is None else _slot_row(slot, sessguard.registry_rows)[1]


def slot_state(slot, *, registry=None, agents_all=None):
    """칸의 세션 — ('live', 레지스트리 행) · ('stopped', agents --all 행) · ('gone', 사유).
    조회 실패는 예외로 올린다 — 부르는 쪽이 '못 물어봤다'로 거절한다. 닿지 않는 PC 의 조정자(이슈 #20676)는 끝났어도 그렇다:
    여기서 글을 넣을 수 없고, 「사라짐」으로 접으면 조정자가 둘이 된다. 닿는 PC 에서 끝난 것은 `stopped` 이고 폴더는 거울의 잡 상태다 —
    그것을 모르면 역시 `Elsewhere` 다."""
    registry = registry or sessguard.registry_rows
    agents_all = agents_all or dispatch.agents_all
    sid = slot.get("sid") or ""
    r, away = _slot_row(slot, registry)
    if why := sessguard.away_why(away):
        raise Elsewhere(why)
    if r is not None:
        return "live", r
    if away:
        job = sessionchat.far_job(away, sid, slot["bg_id"])
        if not claude_run.RESUME_SID_RE.match(job["sid"]) or not claude_run.RESUME_CWD_RE.match(job["cwd"] or ""):
            raise Elsewhere(f"{away} 에서 끝난 세션인데 작업 폴더를 모른다")
        return "stopped", {**job, "pc": away}
    if movedrow.is_gone(slot["bg_id"]):
        return "gone", "맡던 조정 이슈가 다른 PC 로 옮겨 갔다"
    if (home := sessguard.home_pc(sid=sid, bg=slot["bg_id"])) and _let_go(slot, home):
        return "gone", f"{home} 가 끊겨 놓았다"
    # 보관 자리로 옮긴 끝난 조정자는 `--all` 목록에 없다 — 되돌린 뒤 묻는다(이슈 #2134). 안 그러면 「사라짐」으로
    # 접혀 맥락 없는 새 세대가 뜬다.
    claude_run.unarchive(slot["bg_id"])
    a = next((x for x in agents_all() if x.get("id") == slot["bg_id"]), None)
    if a is None:
        return "gone", f"{driver.agents_word(' --all')} 에 없다"
    asid, cwd = a.get("sid") or "", a.get("cwd") or ""
    if not claude_run.RESUME_SID_RE.match(asid):
        return "gone", "세션 UUID 를 모른다"
    if not cwd or not claude_run.RESUME_CWD_RE.match(cwd) or not os.path.isdir(cwd):
        return "gone", f"작업 폴더를 쓸 수 없다({cwd or '없음'})"
    return "stopped", a


def event_line(e):
    return (f"- [{(e.get('created') or '')[11:16]}] 조정 #{e['coord_issue']} ← 하위 이슈 "
            f"#{e['frag_issue']} {EVENT_LABEL.get(e['kind'], e['kind'])}: {e['text']}")


def call_message(iid, title, who, text="", now=None):
    """조정자를 부를 때 넣는 글. 사람이 적은 말이 있으면 세션 대화와 같은 포장(사람 말),
    없으면 「사용자 말 아님」 머리다 — 관제소의 호출을 사람 지시로 읽지 않게."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    # 사람 글(말·제목)은 `protect` — 경로 안내는 `{wd_bin}` 이고 실행기가 채운다(이슈 #1153).
    title = prompt_pieces.protect(title)
    if (text or "").strip():
        return (f"[관제소 조정 호출 #{int(iid)} · 사용자가 보냄 · {when}]\n\n"
                f"{sessionchat.NOTE}\n\n{prompt_pieces.protect(text.strip())}\n\n"
                f"(조정 이슈 #{int(iid)} 「{title}」 에서 — {who})")
    return (f"[관제소 조정 호출 #{int(iid)} · 사용자 말 아님 · {when}]\n"
            f"{who} — 조정 이슈 #{int(iid)} 「{title}」 에서 이슈 조정자를 불렀다. 원장과 못 받은 "
            "사건부터 처리하라. 결정 재개면 `{wd_bin}/issue-decisions "
            f"{int(iid)}` 로 답을 읽어라(`--pending` 은 답한 결정을 숨긴다).")


def build_prompt(conn, gen, *, lead="", pending=None):
    """조정자 발사문 — 앞말 + 역할 지시문 + 지금 상황(세대, 열린 조정 이슈마다 제목·
    합격선·원장, 못 받은 사건). 발사문은 대화 기록에 남아 이어 깨워도 산다(spec 6절).
    이슈 하나짜리 `issues.session_prompt` 는 쓰지 않는다."""
    import issues  # 지연 import — issues 가 coord 를 부른다
    with open(PROMPT_PATH, encoding="utf-8") as f:
        role = f.read().strip()
    # 역할 지시문의 알림 표식만 바꾼다 — `{wd_bin}` 은 실행기가 채운다. 이슈 제목·합격선·원장·사건 글은
    # 사람 글이라 `protect` 로 감싼다(그 글자를 담은 이슈가 있다, 이슈 #1153).
    role = prompt_pieces.fill(role)
    parts = [lead.strip()] if (lead or "").strip() else []
    stamp = tracker._now()[:16].replace("T", " ")
    parts += [role, f"## 지금 상황(관제소가 {stamp} 에 붙임)\n\n"
                    f"- 너는 이슈 조정자를 맡은 {gen}세대 이슈 조정 세션이다."]
    opens = tracker.coord_issues_open(conn)
    if not opens:
        parts.append("- 열린 조정 이슈가 없다. 사람이 큰 일을 말하면 조정 이슈부터 만든다.")
    for r in opens:
        scope = (issues.scope_section(r["body"])
                 or "(아직 없음 — 계획 승인 결정에서 함께 정한다)")
        led = ledger.section(r["body"]) or "(아직 없음)"
        parts.append(prompt_pieces.protect(
            f"### #{r['id']} {r['title']} — {OPS_SVC_BASE}/issues/{r['id']}\n\n"
            f"합격선:\n{scope}\n\n계획 원장:\n{led}"))
    pending = tracker.coord_events_pending(conn) if pending is None else pending
    if pending:
        parts.append(f"## 못 받은 하위 이슈 사건 {len(pending)}건\n\n"
                     + prompt_pieces.protect("\n".join(event_line(e) for e in pending)))
    return "\n\n".join(parts) + "\n"


def _attach(conn, iid, bg, sid):
    """조정자를 그 조정 이슈에 붙인다 — 멱등(`attach_session`)."""
    tracker.attach_session(conn, iid, bg, {"name": "이슈 조정 세션", "sid": sid or ""},
                           origin="attach", pc=sessguard.row_pc(sid or "", bg))


def _sid_of(bg, registry=None):
    try:
        return next((r["sid"] for r in (registry or sessguard.registry_rows)()
                     if r["bg"] == bg), "")
    except sessguard.RegistryError:
        return ""


def _err(e):
    """예외 → 사람이 읽을 한 마디. 메시지가 빈 예외(`TimeoutError()`)는 이름으로 — 예외 객체는
    늘 참이라 `e or 이름` 으로는 이름에 안 닿는다."""
    return str(e) or e.__class__.__name__


def _launched_just_now(slot):
    """칸의 조정자를 띄운 지 `sessionchat.RESUME_GRACE_S` 가 안 됐나(`since`). `run_claude` 는
    `backgrounded` 줄이 나오면 바로 돌아오고 레지스트리 파일은 그 뒤에 생긴다 — 그 사이에는 갓 뜬
    조정자가 멈춤이나 사라짐으로 읽힌다. 시각을 못 읽으면 아니라고 본다(유예 전 동작)."""
    try:
        return sessguard._age_s(slot["since"], None) < sessionchat.RESUME_GRACE_S
    except (KeyError, TypeError, ValueError):
        return False


def call(conn, iid, *, who, text="", model="", effort="", registry=None,
         agents_all=None, post=None, resume=None, run=None):
    """조정 이슈에 세션을 띄우려는 모든 요청 → (ok, 한 줄). spec 6절 세 갈래.

    칸의 세션이 살아 있으면 이 이슈에 붙이고 소켓으로 글을 넣는다. 멈췄으면 붙이고 이어
    깨운다. 칸이 비었거나 이어 깨울 수 없으면 새 조정자(세대+1)를 띄워 열린 조정 이슈
    전부에 붙인다. 성공 줄은 `launched` 로 시작한다 — 결정 재개 같은 자동 호출자가 이
    접두로 성공을 가른다. 실패는 예외가 아니라 `launch-blocked:`·`launch-failed:` 줄이다.
    model·effort 는 새로 띄울 때만 쓴다.

    칸의 조정자를 띄운 지 `sessionchat.RESUME_GRACE_S` 가 안 됐는데 레지스트리에 아직 없으면
    깨우지도 새로 띄우지도 않고 거절한다 — 그때의 멈춤은 시작 중인 세션이라 이어 깨우면
    `--resume` 사본이 뜨고(#746), 사라짐은 아직 안 보이는 것이라 새로 띄우면 조정자가 둘이 된다.
    띄울 때 몰랐던 sid 는 레지스트리나 agents --all 에 보이면 칸에 채운다."""
    with _LOCK:
        return _call_locked(conn, iid, who=who, text=text, model=model, effort=effort,
                            registry=registry, agents_all=agents_all, post=post,
                            resume=resume, run=run)


def _reach_slot(conn, slot, msg, *, registry, agents_all, post, resume):
    """칸의 조정자에게 글 하나를 닿게 한다 — `call` 과 `deliver_all` 이 함께 쓰는 칸 경로(spec 6·8절).
    (갈래, 값) 하나를 돌려준다. 새 세대 발사는 부르는 쪽이 한다(무엇을 실어 띄울지가 다르다).

    - ("unknown", 사유) 칸 세션의 상태를 못 물어봤다 — 「없다」로 접지 않는다.
    - ("elsewhere", 사유) 칸의 조정자가 닿지 않는 PC 에 있다 — 글도 안 넣고 깨우지도 새로 띄우지도 않는다(이슈 #20676).
    - ("unsure", 사유) 떴는지, 글이 들어갔는지 모른다 — 깨우기 자리는 유예 동안 쥔다. 바로 다시 하면 둘이 된다.
    - ("starting", 사유) 다른 PC 의 산 조정자가 유예를 넘기고도 소켓을 안 적었다. 배달은 실패로 센다.
    - ("starting", None) 띄운 지 `sessionchat.RESUME_GRACE_S` 안인데 레지스트리에 아직 없다
      (`_launched_just_now`). 그때의 멈춤은 시작 중인 세션이라 이어 깨우면 `--resume` 사본이
      뜨고(#746), 사라짐은 아직 안 보이는 것이라 새로 띄우면 조정자가 둘이 된다.
    - ("posted", sid) · ("post-failed", 사유) — 산 조정자의 소켓에 넣었다 · 소켓이 거절했다.
      등록부에 섰는데 소켓을 아직 안 적은 세션도 이것이다.
    - ("waking", None) 다른 요청이 그 세션을 깨우는 중이거나 막 깨웠다(`sessionchat._claim_wake`). 이미 도는데 소켓이 안 선 것도 같다.
    - ("woke", sid) · ("wake-failed", 사유) — 멈춘 조정자를 이어 깨웠다 · 못 깨웠다. 깨우기 자리는
      세션 대화와 함께 쓴다: 성공이면 유예 동안 쥐고, 실패·예외면 바로 놓는다.
    - ("gone", 사유) 이어 깨울 수 없다(`claude agents --all` 에 없음·작업 폴더 없음). 세션을 안 받게 된 관제소 PC 에서 끝난 조정자도
      이것이다 — 새 세대가 세션 PC 에서 원장과 사건으로 잇는다.

    띄울 때 몰랐던 sid 는 레지스트리나 agents --all 에 보이면 칸에 채운다(`since` 는 그대로다 —
    유예가 다시 시작되면 안 된다)."""
    try:
        state, x = slot_state(slot, registry=registry, agents_all=agents_all)
    except Elsewhere as e:
        return "elsewhere", str(e)
    except Exception as e:  # noqa: BLE001 — 못 물어본 것을 '없다'로 접지 않는다
        return "unknown", _err(e)
    seen = (x.get("sid") or "") if state != "gone" else ""    # gone 이면 x 는 사유 글
    if not slot["sid"] and claude_run.RESUME_SID_RE.match(seen):
        tracker.coord_slot_fill_sid(conn, slot["bg_id"], seen)
    if state != "live" and _launched_just_now(slot):
        return "starting", None
    if state == "live":
        way, got = _post_slot(x, msg, post)
        if way == "starting" and not (_launched_just_now(slot) or sessionchat.waking(x["sid"])):   # 방금 깨운 것도 적는 중이다
            got = f"수신 소켓을 안 적었다{_on(x)}"            # 띄운 지 오래다 — 배달이 센다
        return way, got
    if state == "gone":
        return "gone", x
    sid = x["sid"]
    if not x.get("pc") and not sessionchat.waking(sid) and pcpick.hub_only(conn):
        return "gone", "관제소 PC 가 세션을 안 받는다"
    if not sessionchat._claim_wake(sid):
        return "waking", None
    woke, out, later = False, "", False
    try:
        got = sessionchat._call_resume(resume, sid, msg, x["cwd"], here=not x.get("pc"))
        (woke, out), later = got, isinstance(got, dispatch.Shut)
    finally:
        sessionchat._release_wake(sid, woke is not False)
    if woke is None:
        return "unsure", f"{WAKE_UNSURE} — {(out or '')[:120]}{_on(x)}"
    if woke == sessionchat.RUNS:            # 글은 안 들어갔다 — 소켓이 선 뒤에 넣는다
        up = _when_up(sid, registry or sessguard.registry_rows)
        return ("waking", None) if up is None else _post_slot(up, msg, post)
    if later:                               # 실패가 아니라 기다림이다 — 글은 안 들어갔다
        return "elsewhere", out
    return ("woke", sid) if woke else ("wake-failed", (out or "")[:120])


def _post_slot(row, msg, post):
    """산 조정자(`row`, 레지스트리 행)의 소켓에 글을 넣는다 → `_reach_slot` 의 답."""
    if row.get("pc") and not row["sock"]:
        return "starting", None
    try:
        post(row["sock"], msg)
    except peersock.PeerError as e:
        if sessionchat.put_off(e):
            return "elsewhere", sessionchat.shut_why(row["sid"]) or str(e)
        if row.get("pc") and isinstance(e, peersock.Unsure):
            return "unsure", f"{sessionchat.UNSURE_FAIL} — {e}{_on(row)}"
        return "post-failed", str(e)
    return "posted", row["sid"]


def _on(row):
    """까닭 뒤에 붙이는 그 세션의 PC, 이 PC 면 빈 글."""
    return f" ({sessguard.pc_label(row['pc'])})" if row.get("pc") else ""


def _when_up(sid, registry):
    """이미 도는 세션의 소켓이 등록부에 서기를 `UP_WAIT_S` 까지 기다린다 → 그 행, 안 섰으면 None."""
    end = time.monotonic() + UP_WAIT_S
    while True:
        try:
            row = next((r for r in registry() if r["sid"] == sid and r["sock"]), None)
        except sessguard.RegistryError:
            row = None
        if row is not None or time.monotonic() >= end:
            return row
        time.sleep(UP_EVERY_S)


def _call_locked(conn, iid, *, who, text, model, effort, registry, agents_all, post,
                 resume, run):
    row = tracker.get(conn, iid)
    if row is None or not is_coord(row):
        return False, f"launch-failed: #{iid} 는 조정 이슈가 아니다"
    # 담당 문턱(이슈 #2294 판 C 3.9) — 칸의 조정자에게 글을 넣든 깨우든 새로 띄우든 이 입구 하나에서 건다
    # (`_launch_new` 의 발사는 그래서 `issue_id` 를 안 싣는다 — 같은 문턱을 둘째 연결에서 다시 걸지 않게).
    # 문턱은 이 연결에서 커밋하지 않는다 — 들어올 때 열린 트랜잭션이 없었으면 넘겨받은 담당을 여기서 커밋한다.
    ts = tracker.teamsync_for_issue(conn, iid)
    if ts is not None:
        was = conn.in_transaction
        why = ts.launch_gate(iid, conn=conn)
        if why:
            # `launch-failed:` 다 — `launch-blocked:` 는 `retry_later` 가 일시 상태로 읽어 알림 없이 영영 다시 부른다.
            # 담당(과 레포 부딪힘·떠난 콘솔)은 다음 호출이 바꿔 주지 않는다(최종 리뷰 Q5c).
            return False, f"launch-failed: {why}"
        if not was and conn.in_transaction:
            conn.commit()
    slot = tracker.coord_slot(conn)
    if slot is None:
        return _launch_new(conn, iid, who=who, text=text, model=model, effort=effort, gen=1,
                           why="칸이 비었다", run=run, registry=registry)
    bg, gen = slot["bg_id"], slot["gen"]
    leases = tracker.leases_open(conn, iid)
    if leases and leases[-1]["new_bg"] != bg:
        lease = leases[-1]            # 문구는 sessguard.check_start 와 같은 꼴이다
        only = (f"새 세대 {lease['new_bg']} 를 부르는 것 말고는 거절한다" if lease["new_bg"]
                else "새 세대가 기록되지 않아 모두 거절한다")
        return False, (f"launch-blocked: 인계 중(옛 세대 {lease['old_bg'] or '?'} 정지 "
                       f"확인 전) — {only}")
    way, x = _reach_slot(conn, slot, call_message(iid, row["title"], who, text),
                         registry=registry, agents_all=agents_all,
                         post=post or dispatch.post_chat, resume=resume or dispatch.resume_claude)
    if way == "gone":
        return _launch_new(conn, iid, who=who, text=text, model=model, effort=effort,
                           gen=gen + 1, why=x, run=run, registry=registry)
    if way in ("posted", "woke"):
        did, how = ("에 글을 넣었다", "글") if way == "posted" else ("를 깨웠다", "깨움")
        _attach(conn, iid, bg, x)
        tracker.add_log(conn, iid, f"{CALL_LOG_TAG} {gen}세대 이슈 조정 세션 {bg} {did}({who})")
        return True, f"launched · {bg} ({gen}세대 이슈 조정 세션 — {how})"
    if way == "elsewhere":
        return False, f"launch-blocked: {gen}세대 이슈 조정 세션 {bg} — {x}"
    if way == "unsure":
        return False, f"launch-failed: {x}({gen}세대 이슈 조정 세션 {bg})"
    if way == "unknown":
        return False, f"launch-blocked: 이슈 조정 세션 상태를 못 물어봤다 — {x}"
    if way == "starting":
        return False, (f"launch-blocked: {gen}세대 이슈 조정 세션 {bg} 를 방금 띄웠다 — 아직 "
                       "레지스트리에 없다")
    if way == "waking":
        return False, f"launch-blocked: {sessionchat.WAKING_BUSY}"
    if way == "post-failed":
        return False, f"launch-failed: {gen}세대 이슈 조정 세션 {bg} 소켓 — {x}"
    return False, f"launch-failed: {gen}세대 이슈 조정 세션 {bg} 를 못 깨웠다 — {x}"    # wake-failed


def default_model(setting, conn=None):
    """모델을 안 준 조정자 호출이 쓸 모델 — 설정 모델 `setting` 을 기본 구동기에 맞춘 것이다. 조정자는 Claude 로만 떠서(`driver.issue_refusal`),
    「둘 다」에서 설정에 고른 API 모델을 그대로 쓰면 아무도 고르지 않은 까닭으로 안 뜬다."""
    if not driver.by_model(conn):
        return setting
    try:
        return driver.fit(driver.pick(conn, "-"), None if setting in ("", "-") else setting, None)[0] or "-"
    except (driver.DriverError, driver.Refused):
        return "-"


def _launch_new(conn, iid, *, who, text, model, effort, gen, why, run, registry,
                lead_extra=""):
    """새 조정자를 띄운다 — 칸을 바꾸고 열린 조정 이슈 전부에 붙이고, 발사문에 실은 못 받은
    사건을 보낸 것으로 찍는다. 실패하면 칸을 바꾸지 않는다(spec 13). 발사문을 못 지어도(지시문
    파일이 없다 — deploy-console 의 rm·cp 사이 등) 예외가 아니라 `launch-failed:` 줄이다."""
    try:
        d = driver.launch_settings(conn)
        model = model if driver.model_ok(model) else default_model(d["launch.model"], conn)
        effort = effort if driver.effort_ok(effort) else d["launch.effort"]
        row = tracker.get(conn, iid)
        pending = tracker.coord_events_pending(conn)
        lead = "\n\n".join(x for x in (lead_extra,
                                       call_message(iid, row["title"], who, text)) if x)
        read = _read_before(conn, pending)
        prompt = build_prompt(conn, gen, lead=lead, pending=[e for e in pending if e["id"] not in read])
    except Exception as e:  # noqa: BLE001 — 띄우기 전이다: 칸·사건은 그대로 두고 줄로 돌려준다
        return False, f"launch-failed: 이슈 조정 세션 발사문을 못 지었다 — {_err(e)}"
    try:
        # 조정자 세대 발사는 늘 사람 없는 길이다 — 「안 정함」이면 발사 자리가 저장소를 묻는 카드를 올린다(이슈 #20179 판 2)
        # 조정자는 관제소 PC 에서 돈다. 거기가 세션을 안 받으면 앞 세대가 돈 PC, 없으면 고른 세션 PC 다 — 원장과 사건은 명령으로만 만져 어느 PC 든 같다
        alone = pcpick.hub_only(conn)
        if alone and (at := _unsettled(conn)):
            return False, f"{launchgate.HELD_HEAD} {at} 에 띄운 이슈 조정 세션이 떴는지 아직 모른다 — 5분 점검이 확인한다"
        with driver.choosing(int(iid), model or "-"):
            cwd, pc = dispatch.launch_place(conn, iid, kind="auto", pc=None if alone else "")
    except repos.FarUnready as e:        # 세션 PC 를 기다린다 — 사건은 그대로 남아 다음 차례에 다시 부른다
        return False, f"{launchgate.HELD_HEAD} {e.why}"
    except repos.NoLaunchRepo as e:      # 띄우기 전이다 — 칸·사건은 그대로, 사유를 줄로 돌려준다
        if getattr(e, "asked", None):
            # 저장소를 묻는 카드를 올렸다 — 실패가 아니라 막힌 줄이다(`_auto_launch` 와 같은 꼴). 카드 알림 하나만 가게 부르는 쪽
            # (결정 재개·사건 배달·발사 큐)은 이 줄에 실패 글·알림을 내지 않는다. 답하면 결정 재개가 다시 부른다.
            return False, f"{launchgate.HELD_HEAD} {e}"
        return False, f"launch-failed: {e}"
    if why_not := driver.refusal(conn, iid, model or "-"):
        return False, f"launch-failed: {why_not}"
    opts = dict(cwd=cwd,
                model=None if model in ("", "-") else model,
                once=False, display=f"{gen}세대 이슈 조정 세션",
                effort=None if effort in ("", "-") else effort,
                **({"pc": pc, "tie": {"coord": gen, "coord_issue": int(iid)}} if pc else {}))
    try:
        # `run_claude` 는 별칭으로 받지 않는다 — 권한 명시 그물(tests/test_unattended_perms.py)이
        # 호출 자리만 훑으므로 별칭 발사는 그물 밖이다. 진짜 발사는 직접 불러 권한을 리터럴로
        # 말하고, 주입(`run`)은 같은 인자를 받는다.
        if run is None:
            res = dispatch.run_claude(prompt, f"coord{gen}", skip_perms=True,
                                      **opts)
        else:
            res = run(prompt, f"coord{gen}", skip_perms=True, **opts)
        name, rc, out = res
    except errand.Unsure as e:          # 정산이 푼다(`bind_settled`). 그때까지 새로 안 띄운다(`_unsettled`)
        return False, f"{launchgate.HELD_HEAD} {pc} 에 띄운 이슈 조정 세션이 떴는지 모른다({e}) — 5분 점검이 확인한다"
    except Exception as e:  # noqa: BLE001 — 떴는지 모르는 상태를 그대로 말한다
        return False, (f"launch-failed: {_err(e)} — 이슈 조정 세션이 떴는지 시스템 탭에서 확인해라")
    bg = claude_run.parse_bg_id(out) if rc == 0 else ""
    if not bg:
        if isinstance(res, dispatch.PutOff):            # 안 보냈다
            return False, f"{launchgate.HELD_HEAD} {res.why or (out or '').strip()[:160]}"
        return False, f"launch-failed: rc={rc} {(out or '').strip()[:120]}"
    used, swap_note = dispatch.replaced(res)
    if used:            # 바꿔 띄웠으면 원장과 줄에는 실제 값을 적는다
        model, effort = used.get("model", model), used.get("effort", effort) or "-"
    sid = (dispatch.until_seen(pc, bg) if pc else "") or _sid_of(bg, registry)
    tracker.coord_slot_set(conn, sid, bg, gen)
    tracker.add_session(conn, iid, name, sid, bg, model=model, effort=effort,
                        skip_perms=1, notify=1, auto=True, pc=pc or sessguard.row_pc(sid, bg))
    for r in tracker.coord_issues_open(conn):
        if r["id"] != int(iid):
            _attach(conn, r["id"], bg, sid)
    tracker.coord_event_done(conn, [e["id"] for e in pending])
    tracker.add_log(conn, iid, f"{CALL_LOG_TAG} {gen}세대 이슈 조정 세션 {bg} 발사({model}·"
                               f"{effort}, {who}) — {why}")
    if swap_note:
        tracker.add_log(conn, iid, f"[발사 옵션] {swap_note}")
    return True, f"launched · {bg} ({gen}세대 이슈 조정 세션 — 새로 띄움)"


def _unsettled(conn):
    """떴는지 모르는 조정자 띄우기가 간 PC, 없으면 빈 글. 이것을 모르고 새로 띄우면 조정자가 둘이다."""
    r = conn.execute("SELECT json_extract(payload, '$.pc') FROM work WHERE kind='launch' AND state IN ('leased', 'started', 'uncertain')"
                     " AND json_extract(payload, '$.tie.coord') IS NOT NULL LIMIT 1").fetchone()
    return (r[0] or "") if r else ""


def bind_settled(conn, r, got):
    """떴는지 모르던 조정자 띄우기(`work` 행 `r`)가 뜬 것으로 밝혀졌다 — `_launch_new` 가 뜬 뒤에 하는 일을 한다. 그새 다른 조정자가 칸에 앉았으면 두지 않고
    말하기만 한다. 두 번 불러도 한 번이다."""
    p, bg, pc = r["payload"], got.get("id8") or "", got.get("pc") or ""
    tie = p.get("tie") or {}
    gen, iid, slot = tie.get("coord"), tie.get("coord_issue"), tracker.coord_slot(conn)
    if not (gen and bg) or slot and slot["bg_id"] == bg:
        return
    if slot and slot["gen"] >= gen:
        tracker.add_log(conn, iid, f"{CALL_LOG_TAG} 떴는지 모르던 {gen}세대 이슈 조정 세션 {bg}({pc})가 돌고 있다 — 칸에는 {slot['bg_id']} 가 있다. 필요 없는 쪽을 꺼라")
        return
    sid = _sid_of(bg)
    tracker.coord_slot_set(conn, sid, bg, gen)
    tracker.add_session(conn, iid, got.get("via") or p.get("display") or "", sid, bg, model=p.get("model") or "-", effort=p.get("effort") or "-",
                        skip_perms=1, notify=1, auto=True, pc=pc)
    for i in tracker.coord_issues_open(conn):
        if i["id"] != iid:
            _attach(conn, i["id"], bg, sid)
    tracker.add_log(conn, iid, f"{CALL_LOG_TAG} {gen}세대 이슈 조정 세션 {bg} 발사(떴는지 모르다가 {pc} 에서 찾았다)")


def check_wake(conn, bg, *, resume):
    """세션 대화·/code 가드(spec 9.4) — '' 이면 통과. 조정 이슈에 묶인 세션은 현재
    조정자만 받는다(글도 깨우기도) — 사건과 사람 말이 현재 조정자에게만 가야 같은 조각을
    두 세대가 던지지 않는다. 그 밖의 이슈는 `sessguard.check_wake` 가 본다."""
    slot = tracker.coord_slot(conn)
    mine = []
    for r in tracker.issues_of_session(conn, bg):
        if r["origin"] not in sessguard.BOUND_ORIGINS or r["state"] == "done":
            continue
        if not is_coord(tracker.get(conn, r["issue_id"])):
            continue
        mine.append(r["issue_id"])
        if slot is None:
            return (f"#{r['issue_id']} 는 조정 이슈다 — 현재 이슈 조정 세션이 없다(조정 이슈 화면에서 "
                    "발사하면 새 이슈 조정 세션을 띄운다)")
        if slot["bg_id"] != bg:
            return (f"#{r['issue_id']} 는 조정 이슈다 — 현재 이슈 조정 세션은 {slot['gen']}세대 "
                    f"{slot['bg_id']} 다(조정 이슈 화면에서 발사하면 이슈 조정자를 부른다)")
        if resume:
            leases = tracker.leases_open(conn, r["issue_id"])
            if leases and leases[-1]["new_bg"] != bg:
                return (f"#{r['issue_id']} 인계 중 — 새 세대 {leases[-1]['new_bg']} 만 "
                        "깨운다")
    return sessguard.check_wake(conn, bg, resume=resume, skip=tuple(mine))


# ── 조각 사건 — 기록·우편·배달·찌르기(spec 8절) ─────────────────────────────

DELIVER_ALERT_TRIES = 5
READ_BYTES = 8 * 1024 * 1024        # 떴는지 모른 배달의 사건이 읽혔나 볼 기록의 꼬리 — 10분치 일이 든다
# 배달이 콘솔의 조정자 잠금(`_LOCK`)을 기다리는 상한 — `call` 이 이어 깨우기(~20초) 동안 쥔다.
DELIVER_LOCK_WAIT_S = 120
POKE_TIMEOUT_S = 5
# 콘솔 경유 호출(`call_via_console`)의 시간 제한 — 콘솔 안 `call` 이 `_LOCK`(배달 포함)과 이어
# 깨우기(~20초)를 기다릴 수 있다. 넘으면 `launch-failed` 줄이다(재개 호출자가 다음에 다시 부른다).
CALL_VIA_CONSOLE_TIMEOUT_S = 90
_VIA_CONSOLE_FAIL = "launch-failed: 콘솔에 못 물어봄 — "


def retry_later(line):
    """조정자 호출(`call`·`call_via_console`)의 결과 줄이 호출자가 그냥 다시 부르면 되는 일시 상태인가 —
    `launch-blocked`(방금 띄웠다·깨우는 중·인계 중)와 콘솔에 못 물어봄(`_VIA_CONSOLE_FAIL`), 그리고 막힌 줄(`launch-held` — 저장소를
    묻는 카드를 올렸다, 이슈 #20179 판 2)이다. 모두 알림을
    안 내고 다음 호출이 다시 시도하는 몫이라, 부른 쪽이 이슈를 사람 차례로 넘기지 않는다(이슈 #914)."""
    return line.startswith(("launch-blocked", _VIA_CONSOLE_FAIL, launchgate.HELD_HEAD))


def record_event(conn, frag_iid, kind, text):
    """조각에 생긴 일을 우편에 남긴다 — 우편 행 id, 조각이 아니면 None. 조정 이슈 로그에도 한 줄
    (`_logs_block` 이 발사문 로그 창에서 뺀다 — 사람의 결정 행이 밀려나면 안 된다)."""
    cid = parent_coord(conn, frag_iid)
    if cid is None:
        return None
    if driver.required() not in ("", driver.CLAUDE):
        # 조정자는 늘 Claude 다 — 상자의 글이 우편으로 상자 밖 세션의 지시문이 된다. 우편은 배달 스레드·5분 점검·다음 세대의 발사문이
        # 읽어 이 요청이 못 박은 구동기를 모르므로 넣지 않는다.
        what = EVENT_LABEL.get(kind, kind)
        tracker.add_log(conn, frag_iid, f"{EVENT_LOG_TAG} {what} — 이슈 조정자에게 안 보냈다. 상자 안의 세션이 낸 일이다 — 사람이 전한다")
        tracker.add_log(conn, cid, f"{EVENT_LOG_TAG} 하위 이슈 #{frag_iid} {what} — 상자 안의 세션이 낸 일이라 이슈 조정자에게 안 보냈다")
        return None
    eid = tracker.coord_event_add(conn, cid, frag_iid, kind, (text or "")[:600])
    tracker.add_log(conn, cid, f"{EVENT_LOG_TAG} 하위 이슈 #{frag_iid} "
                               f"{EVENT_LABEL.get(kind, kind)} — {(text or '')[:160]}")
    return eid


def close_text(conn, iid, end, note):
    """닫힘 사건 본문 — 종료 종류와 한 줄 요약, 리포트 링크, 머지 요청 유무(spec 8절 표)."""
    first = ((note or "").strip().splitlines() or ["(요약 없음)"])[0][:200]
    parts = [f"{end or '종료'} — {first}"]
    reps = tracker.reports_for(conn, iid)                       # 새것부터
    if reps:
        parts.append(f"리포트 {OPS_SVC_BASE}/issues/{iid}/report/{reps[0]['id']}")
    reqs = tracker.merge_reqs_for(conn, iid)                    # 등록 순
    parts.append(f"머지 요청 {reqs[-1]['state']}({reqs[-1]['branch']})" if reqs
                 else "머지 요청 없음")
    return " · ".join(parts)


def event_message(evs, now=None):
    """못 보낸 사건 묶음 → 조정자에게 넣는 글 한 통. 세션 대화의 「사용자가 보냄」 포장을 쓰지 않는다 —
    조각 보고가 사람 지시처럼 읽히면 조정자가 승인받지 않은 일을 사람 뜻으로 오해한다."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    return (f"[관제소 조정 사건 · 사용자 말 아님 · {when}]\n"
            "조정 하위 이슈에 생긴 일을 관제소가 전한다. 사람의 지시가 아니다 — 원장을 먼저 갱신하고 "
            "역할 지시문대로 처리하라.\n"
            + prompt_pieces.protect("\n".join(event_line(e) for e in evs)))


def _read_before(conn, evs):
    """앞선 배달이 맺지 못한 사건(선점이 묵은 채 남은 것) 가운데 칸의 조정자가 이미 읽은 것의 번호. 떴는지 모르는 채 끝난 배달은 선점을 안 풀므로
    그 표식이 여기까지 온다. 읽은 글에 그 사건의 줄이 있으면 읽은 것이다."""
    old = [e for e in evs if e["claimed_at"]]
    slot = tracker.coord_slot(conn) if old else None
    if not slot or not slot["sid"]:
        return set()
    said = transcript.heard(transcript.tail_rows(transcript.path_sure(slot["sid"]) or "", READ_BYTES))
    return {e["id"] for e in old if any(event_line(e).strip() in x for x in said)}


def _just_linked(slot):
    """칸의 조정자가 다른 PC 에 있고 그 다리가 방금 이어졌나 — 끊긴 동안의 기록이 거울에 아직 다 안 왔을 수 있다."""
    try:
        pc = sessguard.elsewhere(sid=slot["sid"], bg=slot["bg_id"])
    except sessguard.RegistryError:
        return False
    if not pc:
        return False
    import pclink               # 함수 안 — 다른 PC 를 만질 때만 쓴다
    since = next((r.get("since") for r in pclink.links() if r["name"] == pc), "")
    try:
        return sessguard._age_s(since or "", None) < sessguard.SEEN_SEC
    except (TypeError, ValueError):
        return False


def _alert_undelivered(rows, why):
    notify.emit("coord", f"🧭 이슈 조정자에게 사건을 못 보냈다({len(rows)}건)",
                body=f"{DELIVER_ALERT_TRIES}번 실패 — {why[:200]}",
                url=f"{OPS_SVC_BASE}/issues/{rows[0]['coord_issue']}", prio=4,
                issue_id=rows[0]["coord_issue"], tags=["compass"],
                about="", gist=f"조정 하위 이슈 사건 {len(rows)}건이 이슈 조정자에게 안 갔다 — {DELIVER_ALERT_TRIES}번 실패")


def _put_back(conn, evs, count):
    """사건을 우편에 돌려 둔다 — 앞선 배달이 맺지 못한 것(`_read_before`)은 다시 선점해 그 표식을 남긴다. 바뀐 뒤 행들."""
    rows = tracker.coord_event_release(conn, [e["id"] for e in evs], count=count)
    for e in evs:
        if e["claimed_at"]:
            tracker.coord_event_claim(conn, e["id"])
    return rows


def _failed(conn, evs, alert, why):
    """보내기 실패 — 우편에 돌려 두고 tries 를 올린다. 어떤 사건이 막 DELIVER_ALERT_TRIES 번째로 실패했으면
    사람에게 한 번 알린다(그 뒤의 실패는 조용하다 — 같은 알림이 5분마다 쌓이지 않게)."""
    rows = _put_back(conn, evs, count=True)
    hit = [r for r in rows if r["tries"] == DELIVER_ALERT_TRIES]
    if hit:
        try:
            alert(hit, why)
        except Exception:  # noqa: BLE001 — 알림 실패가 배달 판정을 바꾸지 않는다
            pass
    return "failed"


def deliver_all(*, conn=None, registry=None, agents_all=None, post=None, resume=None,
                run=None, alert=None):
    """못 보낸 사건을 모두 묶어 현재 조정자에게 보낸다 — 결과 한 단어(spec 8절): `none`(보낼 것
    없음)·`no-coordinator`(칸이 비었다 — 우편에 남아 다음 조정자 발사문이 싣는다)·`posted`·`woke`·
    `launched`(새 세대가 발사문에 싣는다)·`waking`(뜨는 중이거나 깨우는 중 — 다음 찌르기가 보낸다)·`held`(새 세대를 띄울
    조정 이슈가 저장소를 안 정해 발사 자리가 카드를 올렸다 — 실패로 세지 않는다, 이슈 #20179 판 2)·
    `unsure`(떴는지, 들어갔는지 모른다 — 실패로 세지 않고 선점을 쥔 채 두었다가 10분 뒤 차례에 읽혔나부터 본다)·`failed`·
    `busy`(잠금을 못 잡았다).

    **콘솔 프로세스 안에서만 부른다**(`/api/coord/deliver`·`poke`, 모듈 독스트링) — 칸 경로는 `call` 과
    같은 `_reach_slot` 이다. 같은 사건이 두 번 가지 않는 것은 사건 선점(`coord_event_claim`)이 지킨다."""
    if not _LOCK.acquire(timeout=DELIVER_LOCK_WAIT_S):
        return "busy"
    try:
        c = conn or tracker.connect()
        try:
            return _deliver_locked(c, registry=registry, agents_all=agents_all,
                                   post=post or dispatch.post_chat,
                                   resume=resume or dispatch.resume_claude, run=run,
                                   alert=alert or _alert_undelivered)
        finally:
            if c is not conn:
                c.close()
    finally:
        _LOCK.release()


def _launchable(conn, iids):
    """새 세대를 띄울 조정 이슈 — 저장소를 안 골라 멈춘 것(`repos.kept_card`, 이슈 #20596)은 건너뛴다. 모두 멈췄으면 첫 것이다(발사 자리가
    막힌 줄을 낸다). 세대 하나가 열린 조정 이슈를 모두 맡으니, 멈춘 하나 때문에 남의 사건이 밀리면 안 된다."""
    return next((i for i in iids if repos.kept_card(conn, i) is None), iids[0])


def _deliver_locked(conn, *, registry, agents_all, post, resume, run, alert):
    slot = tracker.coord_slot(conn)
    if slot is None:
        return "no-coordinator"
    evs = [e for e in tracker.coord_events_pending(conn)
           if tracker.coord_event_claim(conn, e["id"])]
    if read := _read_before(conn, evs):
        tracker.coord_event_done(conn, read)
        evs = [e for e in evs if e["id"] not in read]
    if not evs:
        return "none"
    if any(e["claimed_at"] for e in evs) and _just_linked(slot):
        _put_back(conn, evs, count=False)           # 「안 읽었다」를 아직 못 믿는다 — 다음 선점 차례에 다시 본다
        return "waking"
    ids = [e["id"] for e in evs]
    way, x = _reach_slot(conn, slot, event_message(evs), registry=registry,
                         agents_all=agents_all, post=post, resume=resume)
    if way in ("posted", "woke"):
        tracker.coord_event_done(conn, ids)
        return way
    if way == "starting" and x:
        return _failed(conn, evs, alert, f"이슈 조정 세션 — {x}")
    if way in ("starting", "waking"):
        # 뜨는 중이거나 다른 요청이 깨우는 중인 조정자 — 다시 깨우거나 2세대를 띄우지 않는다(#746).
        # 실패로 세지 않고 우편에 돌려 둔다 — 다음 사건이나 5분 점검이 보낸다.
        _put_back(conn, evs, count=False)
        return "waking"
    if way == "unsure":
        # 처음 모른 것은 들어갔을 수 있어 안 센다. 읽혔나 보고 다시 보낸 것이 또 모름이면 센다 — 안 세면 아무도 모르게 되풀이된다
        if again := [e for e in evs if e["claimed_at"]]:
            _failed(conn, again, alert, f"이슈 조정 세션 — {x}")
        return "unsure"
    if way == "gone":
        # 이어 깨울 수 없다 — 새 조정자가 발사문에 사건을 싣는다(spec 8절 「coord.call 로」).
        # `_launch_new` 가 우편을 다시 읽어 싣고 성공하면 보낸 것으로 찍으므로 선점부터 푼다.
        tracker.coord_event_release(conn, ids, count=False)
        last = tracker.launch_row_of(conn, slot["bg_id"])
        ok, line = _launch_new(conn, _launchable(conn, [e["coord_issue"] for e in evs]), who="하위 이슈 사건", text="",
                               model=last.get("model") or "", effort=last.get("effort") or "",
                               gen=slot["gen"] + 1, why=x, run=run, registry=registry)
        if not ok and launchgate.held_why(line) is not None:
            # 저장소를 안 정한 조정 이슈 — 발사 자리가 카드를 올렸다. 실패로 세지 않고 우편에 둔다(위에서 이미 풀었다) — 답한 뒤
            # 결정 재개가 띄운 새 세대가 발사문에 싣는다.
            return "held"
        return "launched" if ok else _failed(conn, evs, alert, line)
    why = {"unknown": "이슈 조정 세션 상태를 못 물어봤다", "elsewhere": "이슈 조정 세션", "post-failed": "소켓",
           "wake-failed": "이어 깨우기"}[way]
    return _failed(conn, evs, alert, f"{why} — {x}")


def deliver_async():
    """배달 스레드를 띄운다 — `/api/coord/deliver` 와 콘솔 안 `poke` 가 부른다. 이어 깨우기가 ~20초
    돌므로 요청을 붙들지 않는다."""
    threading.Thread(target=deliver_all, daemon=True, name="coord-deliver").start()


def _console_token():
    """콘솔 토큰(부를 때 읽는다, `config.TOKEN_PATH`). 못 읽으면 ''."""
    try:
        with open(config.TOKEN_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _console_token_path():
    """`_console_token` 이 읽는 자리 — 토큰이 없을 때의 안내 글에 싣는다."""
    return config.TOKEN_PATH


def _console_open(req, timeout):
    """콘솔에 보낸다 — 작업자 PC 면 다리의 소켓으로(이슈 #20676)."""
    op = config.console_opener(req.full_url)
    return urllib.request.urlopen(req, timeout=timeout) if op is None else op.open(req, timeout=timeout)


def poke(*, urlopen=None):
    """콘솔에 「못 보낸 사건을 보내라」를 알린다 — 알렸으면 True. 실패는 False 로 삼킨다(사건은 우편에
    남고 핵심 tick(`tick.py`) 5분 점검이 다시 찌른다). 사건을 우편에 쓴 자리가 부른다.

    콘솔 밖 프로세스(머지 워커·감시 tick)는 콘솔의 `POST /api/coord/deliver` 를 친다 — 보내기는 콘솔만
    한다. 콘솔 안(닫기·결정 로그·머지 버튼의 요청 스레드)이면 자기에게 HTTP 를 하지 않고 배달 스레드를
    바로 띄운다(`IN_CONSOLE`). `urlopen` 은 테스트가 전송을 주입하는 자리다(부를 때 푼다)."""
    if IN_CONSOLE:
        deliver_async()
        return True
    token = _console_token()
    if not token:
        return False
    req = urllib.request.Request(f"{OPS_SVC_BASE}/api/coord/deliver", data=b"",
                                 method="POST", headers={"X-Watchdog-Token": token})
    try:
        with (urlopen or _console_open)(req, timeout=POKE_TIMEOUT_S) as r:
            return 200 <= r.status < 300
    except Exception:  # noqa: BLE001 — 콘솔이 내려가 있어도 사건은 우편에 남는다
        return False


def call_via_console(conn, iid, *, who, model, effort, urlopen=None):
    """콘솔 밖 프로세스(batch.service·머지 워커)의 조정 이슈 호출 → (ok, 한 줄). 콘솔의
    `POST /api/coord/call` 이 콘솔 안에서 `call` 을 돌리고 그 줄을 돌려준다(이슈 #841) — 깨우기 자리와
    `_LOCK` 이 콘솔 메모리라 콘솔 밖에서 직접 부르면 같은 세션에 `--resume` 이 둘 나갈 수 있다(#746).

    사람 말은 싣지 않는다(본문 없음) — 콘솔 밖 호출자는 `issues._auto_launch` 의 조정 갈래뿐이고 그
    글은 늘 비어 있다(/code 코멘트는 콘솔 안이다). 진행 전이는 부른 프로세스(`issues._coord_launch`)가
    한다. 콘솔이 실은 줄(`launched…`·`launch-…`)만 그대로 쓰고, 그 밖(닿지 못함·시간 초과·토큰 거절·
    이 동작을 모르는 옛 콘솔·JSON 이 아닌 답)은 `launch-failed: 콘솔에 못 물어봄 — …` 이다 — 재개
    호출자는 대기 표식을 남기고 다음 기회에 다시 부른다. `conn` 은 `call` 과 같은 호출 꼴이라 받는다
    (콘솔이 제 연결로 돈다). `urlopen` 은 테스트가 전송을 주입하는 자리다(부를 때 푼다)."""
    del conn
    token = _console_token()
    if not token:
        return False, f"{_VIA_CONSOLE_FAIL}토큰이 없다({_console_token_path()})"
    q = urllib.parse.urlencode({"iid": int(iid), "who": who or "", "model": model or "",
                                "effort": effort or ""})
    req = urllib.request.Request(f"{OPS_SVC_BASE}/api/coord/call?{q}", data=b"",
                                 method="POST", headers={"X-Watchdog-Token": token})
    try:
        with (urlopen or _console_open)(req, timeout=CALL_VIA_CONSOLE_TIMEOUT_S) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            status, raw = e.code, e.read()
        except Exception:  # noqa: BLE001 — 본문을 못 읽어도 코드는 말한다
            status, raw = e.code, b""
    except Exception as e:  # noqa: BLE001 — 닿지 못했다·시간 초과·TLS
        why = config.console_unlinked(OPS_SVC_BASE)
        return False, f"{_VIA_CONSOLE_FAIL}{_err(e)}" + (f" — {why}" if why else "")
    text = raw.decode("utf-8", "replace")
    try:
        obj = json.loads(text)
    except ValueError:
        obj = None
    obj = obj if isinstance(obj, dict) else {}
    msg = obj.get("msg")
    if isinstance(msg, str) and msg.startswith(("launched", "launch-")):
        return obj.get("ok") is True and msg.startswith("launched"), msg
    said = str(obj.get("error") or msg or "").strip() or text.strip()[:80] or "빈 답"
    return False, f"{_VIA_CONSOLE_FAIL}HTTP {status} {said}"


# ── 멈춘 조각 감시 — tick.py 5분 점검(이슈 #883) ─────────────────────────────

# 조각이 이만큼 내리 멈춤 후보이면 조정자 우편에 멈춤 사건을, 사람에게 알림을 한 번씩 남긴다.
STALL_MIN = 15
# 멈춤 후보의 시계 — `{"조각 번호": "처음 본 시각"}` JSON 하나(`tracker.setting_get/set`).
STALL_SEEN_KEY = "coord.stall_seen"
# 이 표식이 있으면 그 재개(push·머지 재개, 판 밖 발사 자리, 계정 여유 — 이슈 #20259, 다른 PC — 이슈 #20676)가 조각에 세션을 띄우므로 멈춤이 아니라 대기다.
# `wait:decision` 은 넣지 않는다 — 열린 결정이 있으면 이미 후보가 아니고, 결정이 다 닫혔는데 남은 표식은
# 낡아서 아무것도 띄우지 않는다(#863 이 그 꼴이었다). 이름은 `issues.WAIT_TAGS` 에서 결정 표식을 뺀 것과
# 같아야 한다 — coord 는 issues·batch 를 맨 위에서 import 할 수 없어(둘이 coord 를 부른다) 한 번 더 적고,
# 같은지는 tests/test_coord_stall.py 가 잰다.
STALL_WAIT_TAGS = ("wait:push", "wait:merge", tracker.WAIT_SLOT_TAG, *tracker.LINE_TAGS, tracker.WAIT_PC_TAG)


def check_stalled(conn, *, now=None, registry=None, alert=None):
    """머지됐는데 열린 채 산 세션이 없는 조각을 조정자와 사람에게 한 번씩 알린다 — 감시기가 journal 에 찍을
    줄 목록. tick.py 5분 점검이 찌르기(`tick.poke_coord_mail`) 바로 앞에서 부른다(이슈 #883).

    닫힘·머지 사건은 세션이 닫거나 머지 워커가 머지할 때만 난다. 머지 뒤 세션이 이슈를 닫기 전에 사라지면
    아무도 그 자리를 말하지 않는다 — #863 에서 그 꼴이 9시간 40분 이어지는 동안 조정자 사건은 0건이었고,
    `coord-launch` 는 형제 조각 다섯을 의존 미해결로 붙들었다.

    후보는 아래가 모두 참인 조각이다. 부모가 열린 조정 이슈다(`tracker.coord_fragments`). 열림·진행이다 —
    보류는 사람이 건 것이다. 보관 중이 아니다(`launch_gate` 와 같은 경계, 오늘은 `now` 의 날짜다). 머지
    요청이 있고 가장 최근 것이 merged 다. 열린 결정이 없다 — 있으면 결정 파이프라인 몫이다. `STALL_WAIT_TAGS`
    가 없다. 열린 인계 잠금이 없다. 묶인 산 세션이 없다(`sessguard.live_bound` — 쉬는 세션도 산 것이다).

    처음 후보로 본 시각을 `STALL_SEEN_KEY` 에 적고, 후보가 아니게 되면 뺀다 — 세션이 돌아오면 시계가
    처음부터다. 값이 바뀔 때만 쓴다(`tick.check_quiet_release` 의 `notify.quiet_last` 와 같은 규율). 멈춤은
    「머지 뒤 `STALL_MIN` 분」이라, 처음 본 시각이 가장 최근 머지 요청의 `updated` 보다 앞서면(두 점검 사이에 새
    요청이 등록되고 머지까지 끝났거나, 레지스트리 장애가 시계를 얼려 두었다) 그 머지 시각부터 센다. 그 조각에
    가장 최근 머지 요청의 `updated` 와 같은 초이거나 그 뒤에 쓴 멈춤 사건이 이미 있으면 건너뛴다 — 새 머지 뒤 다시
    멈추면 새 일화다.

    사건은 우편에 쓰기만 한다(`record_event`). 보내기는 뒤따르는 찌르기 → 콘솔이 한다 — 콘솔 밖에서
    `deliver_all` 을 부르면 같은 세션에 `--resume` 이 두 번 나간다(#746). 사람 알림(`alert`, 기본
    `notify.emit`)은 사건 행이 우편에 들어간 뒤에만 보낸다 — 조정자 지시문이 「사람 알림은 관제소가 이미
    보냈다」고 말하는 근거다. 행이 안 들어갔으면 알리지 않고 다음 점검이 다시 시도한다. 행은 들어갔는데 뒤따르는
    조정 이슈 로그 한 줄만 못 남겼으면 알림은 보낸다 — 그 행이 다음 점검들의 중복 억제라 다시 시도할 기회가 없다.

    레지스트리는 산 세션을 물을 후보가 있을 때만 읽는다. 못 읽으면(`sessguard.RegistryError`) 아무것도 안
    보내고 시계도 건드리지 않은 채 건너뛴 사유 한 줄만 돌려준다 — 못 물어본 것은 「후보 아님」이 아니다.
    `now` 는 초 단위 ISO 지역 시각이다(`tick.check_quiet_release` 와 같은 관례) — 시계와 보관 판정이 이 값을
    쓰고, 시계는 머지 요청의 `updated`(DB 가 `tracker._now` 로 찍은 같은 지역 시각)와도 견준다. 중복 억제는 DB 가 한
    시계로 찍은 두 시각끼리 견준다. `registry`·`alert` 는 부를 때 푼다(`sessguard.check_start` 와 같다) — 테스트의
    monkeypatch 가 따라온다."""
    at = (now or datetime.datetime.now().isoformat(timespec="seconds"))[:19]
    registry = registry or sessguard.registry_rows
    alert = alert or notify.emit
    day, cands = at[:10], []
    for row in tracker.coord_fragments(conn):
        if (row["state"] not in ("open", "doing") or recheck.held(row, day)
                or set((row["tags"] or "").split(",")) & set(STALL_WAIT_TAGS)):
            continue
        reqs = tracker.merge_reqs_for(conn, row["id"])              # 등록 순
        if (not reqs or reqs[-1]["state"] != "merged"
                or tracker.unanswered_decisions(conn, row["id"])
                or tracker.leases_open(conn, row["id"])):
            continue
        cands.append((row, reqs[-1]))
    if cands:
        try:
            rows = registry()
        except sessguard.RegistryError as e:
            return [f"멈춘 조정 하위 이슈 감시 건너뜀 — 세션 레지스트리를 못 읽었다({e})"]
        cands = [(r, q) for r, q in cands if not sessguard.live_bound(conn, r["id"], rows)]
    seen = _stall_seen(conn)
    clock = {str(r["id"]): seen.get(str(r["id"]), at) for r, _q in cands}
    if clock != seen:
        tracker.setting_set(conn, STALL_SEEN_KEY, json.dumps(clock, sort_keys=True))
    t_now, lines = datetime.datetime.fromisoformat(at), []
    for row, req in cands:
        first = datetime.datetime.fromisoformat(clock[str(row["id"])][:19])
        # 멈춤은 「머지 뒤 15분」이라 처음 본 시각이 그 머지보다 앞서면 머지 시각부터 센다. `updated` 는 DB 가
        # `tracker._now` 로 찍은 지역 시각이라 `at` 과 같은 시계다.
        first = max(first, datetime.datetime.fromisoformat(req["updated"][:19]))
        if t_now - first < datetime.timedelta(minutes=STALL_MIN):
            continue
        if tracker.coord_event_since(conn, row["id"], "stall", req["updated"]) is not None:
            continue
        lines.append(_report_stall(conn, row, req, alert))
    return lines


def _stall_seen(conn):
    """`STALL_SEEN_KEY` 의 시계 — {조각 번호 문자열: 처음 본 시각}. 못 읽는 값(JSON·사전이 아니다)이나 항목
    (번호가 아니거나 시각이 문자열·ISO 가 아니다)은 버린다 — 후보면 이번 점검이 지금 시각으로 다시 적으니 시계가
    처음부터일 뿐이다. 버리지 않으면 시각을 못 읽는 항목 하나가 5분마다 감시를 통째로 죽인다. 문자열인지부터 본다 —
    사전에 `[:19]` 를 쓰면 Python 3.13 에서는 TypeError 가 아니라 KeyError 라 except 가 받지 못한다."""
    try:
        raw = json.loads(tracker.setting_get(conn, STALL_SEEN_KEY, "") or "{}")
    except ValueError:
        return {}
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(v, str):
            continue
        try:
            datetime.datetime.fromisoformat(v[:19])
        except ValueError:
            continue
        if str(k).isdecimal():
            out[str(k)] = v
    return out


def _report_stall(conn, row, req, alert):
    """멈춤 사건 하나를 우편에 쓰고, 행이 우편에 들어갔을 때만 사람에게 알린다 — journal 에 찍을 한 줄."""
    fid, cid, rid = row["id"], row["parent_id"], req["id"]
    fact = (f"머지 요청 #{rid}({req['branch']}) merged 뒤 {STALL_MIN}분 넘게 이슈가 {row['state']} 로 "
            "열린 채 산 세션이 없다")
    gap = ""
    try:
        eid = record_event(conn, fid, "stall", f"{fact} — 묻지 말고 절단으로 닫고 남은 일을 넘겨라(합격선 안이면 "
                           "coord-approve, 밖이면 issue-dispose, 남은 일을 가를 수 없을 때만 결정으로)")
    except Exception as e:  # noqa: BLE001 — 한 조각의 기록 실패가 다른 조각의 점검을 막으면 안 된다
        # `record_event` 는 우편 행을 커밋한 뒤 조정 이슈 로그 한 줄을 따로 쓴다 — 그 줄에서 터졌으면 행은 이미 조정자
        # 우편에 대기하고, 다음 점검들은 그 행 때문에 중복 억제로 건너뛴다. 사람 알림이 갈 자리가 이 호출뿐이라 행을
        # 다시 읽어, 있으면 알림으로 이어간다. 행을 못 읽거나 없으면 못 남긴 것이다(다음 점검이 다시 시도한다).
        try:
            eid = tracker.coord_event_since(conn, fid, "stall", req["updated"])
        except Exception:  # noqa: BLE001
            eid = None
        if not eid:
            return f"조정 하위 이슈 #{fid} 멈춤 사건을 못 남겼다 — {_err(e)}"
        gap = f" · 조정 이슈 로그 줄은 못 남겼다({_err(e)})"
    if not eid:
        return f"#{fid} 멈춤 사건을 못 남겼다 — 조정 하위 이슈가 아니다"
    try:
        sent = alert("coord", f"🧭 조정 하위 이슈 #{fid} 이 머지 뒤 멈췄다",
                     body=f"조정 #{cid} · {fact}. 이슈 조정자 우편에 멈춤 사건을 남겼다.",
                     url=f"{OPS_SVC_BASE}/issues/{fid}", prio=4, issue_id=fid, tags=["compass"],
                     dedup=f"coord-stall:{fid}:{rid}")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 남긴 사건을 되돌리지 않는다
        return f"조정 하위 이슈 #{fid} 멈춤 사건 #{eid}{gap} — 사람 알림 실패: {_err(e)}"
    return (f"조정 하위 이슈 #{fid} 멈춤 사건 #{eid}(조정 #{cid}){gap} — 사람 알림 "
            + ("보냄" if sent else "못 보냄(조용시간·중복이면 알림함에 남는다)"))


# ── 조각 발사 판정 — coord-launch 1~4단계(spec 11.5) ─────────────────────────

def launch_gate(conn, frag):
    """coord-launch 판정 1~4단계(spec 11.5) — (ok, 사유, model, effort). 5단계(산 세션 가드)부터는
    부르는 쪽(`issues.handle_coord_launch_api`)이 한다. 거절은 아무것도 안 바꾼다.

    1. 조각 이슈가 있고 열려 있다(상태 `open`만) 그리고 부모가 조정 이슈다. 닫힘은 「닫혔다」다. 보류(`hold`)는
       사람이 건 것이라 띄우면 그 보류를 덮는다(결정 재개도 사람 보류는 안 건드린다) — 거절. 진행(`doing`)은 이미
       띄운 조각이다: 이중 발사이거나 멈춘 조각의 재발사인데 뒤쪽은 이 판 밖이라 「원장을 맞춰라」로 거절한다.
       발사가 성공하면 조각이 `doing` 이 되므로(`_auto_launch` 의 `_mark_doing`), 레지스트리에 세션이 아직 안
       보이는 사이의 두 번째 호출도 5단계 가드에 닿기 전에 여기서 막힌다. 보관 중(`archived_until` 이 오늘보다
       뒤, 이슈 #841 최종 리뷰 I-3)도 사람이 치운 것이라 거절한다 — 띄우면 세션은 도는데 조각이 목록·홈·큐에서
       사라진다(`issues._handoff_continue` 의 보관 게이트가 적은 「화면에는 없는데 세션은 돈다」). 경계는
       `tracker.archive_visible` 과 같다: 보관 날짜가 오늘이면 돌아온 날이라 띄운다. 그다음 조각에 위임대기 표식
       (`disposition.HOLD_TAG`, 이슈 조정자가 자가 승인한 조각)이 남아 있으면 「위임대기가 풀리면」으로
       거절한다 — 아침 「위임대기 풀기」가 표식을 떼며 「보류 풀림」 사건을 보내면 그때 띄운다(이슈 #1963). 조각이 아닌 위임대기
       이슈는 그 사건이 안 오므로 「조각이 아니다」다.
    2. 부모 원장이 형식 오류 없이 읽히고, 거기에 `#N` 행이 있고 상태가 「대기」다. 오류를 버리고 행만
       읽지 않는다 — 손으로 고친 본문은 쓰기 검사(`ledger.validate`)를 안 거쳐서, 깨진 의존 칸이 「의존
       없음」으로 읽히고 깨진 줄에 가린 행이 빠진다.
    3. 모델 칸이 허용값이고 조각 본문에 합격선 구획(`issue-scope`)이 있다. 조각 세션은 이 합격선으로 「완료·절단」
       으로 닫을 일과 `[조각 #N 발견]` 으로 넘길 잔여를 가른다 — 조각은 `issue-followup` 으로 이어가지 못하므로
       (이슈 #883) 합격선이 없으면 어디까지 하고 닫을지 가를 기준이 없다.
    4. 의존(원장 의존 칸 + `issue_dep` 행)이 모두 닫혔고, 머지 요청이 있던 조각은 머지가 성사됐다. 의존 칸에
       이슈가 되지 못한 `안N` 이 남아 있으면 「의존 없음」으로 읽지 않고 거절한다."""
    import disposition  # 지연 import — disposition 이 coord 를 부른다(`release`)
    import issues  # 지연 import — issues 가 coord 를 부른다(`build_prompt` 와 같다)
    row = tracker.get(conn, frag)
    if row is None:
        return False, f"없는 이슈다(#{frag})", "", ""
    if row["state"] != "open":
        return False, {
            "done": f"#{frag} 는 닫혔다",
            "hold": f"조정 하위 이슈 #{frag} 은 보류 중이다 — 사람이 풀어야 띄운다",
            "doing": (f"조정 하위 이슈 #{frag} 은 이미 진행 중이다 — 원장을 맞춰라"
                      "(멈춘 하위 이슈 재발사는 이 판 밖)"),
        }.get(row["state"], f"#{frag} 의 상태가 「{row['state']}」다 — 「open」만 띄운다"), "", ""
    parked = row["archived_until"] or ""
    if recheck.on(row):                    # 다시 챙길 날은 날짜가 지나도 잡혀 있다(이슈 #20147 규칙 가)
        return False, recheck.refusal(row, f"조정 하위 이슈 #{frag}"), "", ""
    if parked > tracker.today_str():       # `issues._handoff_continue` 의 보관 게이트와 같은 식이다
        return False, f"조정 하위 이슈 #{frag} 은 {parked} 까지 보관 중이다 — 사람이 풀어야 띄운다", "", ""
    cid = parent_coord(conn, frag, row)
    # 자가 승인 조각 — 「위임대기」가 풀려 표식이 떨어지면 「보류 풀림」 사건이 간다. 조각이 아닌 위임대기 이슈(보통
    # 「등록만」)에는 그 사건이 안 오므로 이 글을 쓰지 않고 아래 「조각이 아니다」로 떨어진다(최종 리뷰 M3).
    if cid is not None and disposition.is_held(row):
        return False, (f"조정 하위 이슈 #{frag} 은 위임대기가 풀리면 띄운다 — 보류 풀림 사건이 "
                       "온다"), "", ""
    if cid is None:
        return False, f"#{frag} 는 조정 하위 이슈가 아니다(부모가 조정 이슈가 아니다)", "", ""
    rows, errs = ledger.parse(ledger.section(tracker.get(conn, cid)["body"]))
    if errs:
        n, why = errs[0]
        return False, (f"원장 형식 오류 — issue-ledger 로 다시 써라: {why}"
                       + (f" (표 {n}째 줄)" if n else "")), "", ""
    r = ledger.row_of(rows, frag)
    if r is None:
        return False, (f"조정 이슈 #{cid} 원장에 #{frag} 행이 없다 — 원장에 없는 하위 이슈는 "
                       "띄우지 않는다"), "", ""
    if r.state != "대기":
        return False, f"원장의 #{frag} 상태가 「{r.state}」다 — 「대기」만 띄운다", "", ""
    # 파서는 허용값 밖 모델 칸을 오류로 이미 보고했다 — 그래도 빈 값으로는 띄우지 않는다. 비면
    # `_auto_launch` 가 설정 기본값으로 말없이 떨어져 승인한 계획과 실제 발사 값이 갈린다.
    if not r.model or not r.effort:
        return False, f"원장의 #{frag} 모델 칸이 허용값이 아니다", "", ""
    if not issues.has_scope(row["body"]):
        return False, f"조정 하위 이슈 #{frag} 에 합격선이 없다 — issue-scope 로 먼저 박아라", "", ""
    drafts = [d for d in r.deps if d.startswith("안")]
    if drafts:
        return False, (f"의존 {', '.join(drafts)} 는 아직 이슈가 아니다 — 원장의 의존을 "
                       "#번호로 고쳐라"), "", ""
    deps = {int(d[1:]) for d in r.deps} | {int(d["id"]) for d in tracker.deps_of(conn, frag)}
    left = []
    for d in sorted(deps):
        drow = tracker.get(conn, d)
        if drow is None:
            left.append(f"#{d}(없음)")
            continue
        if drow["state"] != "done":
            left.append(f"#{d}(안 닫힘)")
            continue
        reqs = tracker.merge_reqs_for(conn, d)
        if reqs and not any(q["state"] == "merged" for q in reqs):
            left.append(f"#{d}(머지 안 됨: {reqs[-1]['state']})")
    if left:
        return False, "의존이 안 풀렸다 — " + ", ".join(left), "", ""
    return True, "", r.model, r.effort


# ── 세대 교체 — coord-handover(spec 9.4) ─────────────────────────────────────

# 교체로 뜬 세대의 발사문 첫 줄 — 새 세대가 첫 화면을 잘못 읽고 바로 또 넘기지 않게(spec 9.4 3단계).
HANDOVER_LEAD = "교체는 앞 세대가 이미 했다 — 다시 하지 마라."


def handover(conn, caller, *, model="", effort="", run=None, registry=None):
    """조정자 세대 교체(spec 9.4) — (HTTP 코드, 한 줄). 현재 조정자 자신(`caller` 가 칸의 bg)이나
    사람(`caller` 가 빈 값)이 부른다(`bin/coord-handover` → `POST /api/coord/handover`). 거절은 아무것도 안
    바꾼다 — 403 부를 자격이 없다, 409 칸이 비었다·열린 조정 이슈가 없다·아래 1·2단계.

    1. 열린 조정 이슈에 `coord` 인계 잠금이 열려 있으면 「교체 직후」로 거절한다 — 새 세대가 첫 화면을 잘못
       읽고 바로 또 넘기는 인계 고리를 막는다. 잠금은 옛 세대가 멎으면 잠금 정리가 닫는다.
    2. 열린 조정 이슈마다 원장의 마지막 갱신(`[계획 원장]` 로그 시각)이 그 이슈에 마지막으로 전달된 사건보다
       새것이어야 한다 — 원장이 인계문이라 원장에 없는 받은 사건은 새 세대가 모른다. 시각은 초 단위라 같은
       초는 새것이 아니다(원장이 그 사건 전에 쓰였을 수 있다). 아직 안 보낸 사건은 새 세대 발사문이 싣는다.
    3. 새 세대를 띄운다(`_launch_new`). model·effort 는 현재 조정자의 발사 행(`tracker.launch_row_of`)에서
       물려받고 허용값인 인자가 이긴다. 발사문 첫머리가 `HANDOVER_LEAD` 다.
    4. 띄웠으면 칸이 새 세대로 바뀌고 새 세대가 열린 조정 이슈 전부에 붙는다(`_launch_new`) — 그다음 조정
       이슈마다 `coord` 잠금을 남긴다. 못 띄웠으면 502 이고 칸은 옛 세대 그대로다(spec 13). 새 세대가 뜬
       뒤의 잠금 기록 실패는 오류가 아니라 200 줄 끝의 말이다 — 오류로 답하면 부른 쪽이 교체가 안 됐다고
       읽고 다시 불러 세대가 하나 더 뜬다(잠금이 없어 1단계도 못 막는다).
    5. 옛 세대 정지는 잠금 정리(`sessguard.resolve_leases`)가 맡는다 — 옛 세대는 교체를 부른 뒤 턴을 끝내고
       쉬므로 칸이 이미 새 세대를 가리키는 동안 겹쳐도 해가 없다. 옛 세대가 쥔 잠금 여럿에 정지·알림은
       한 번씩이다.

    콘솔 안에서만 부른다 — 칸과 발사를 `call`·`deliver_all` 과 같은 `_LOCK` 아래에서 바꾼다."""
    with _LOCK:
        slot = tracker.coord_slot(conn)
        if caller and (slot is None or caller != slot["bg_id"]):
            return 403, "현재 이슈 조정 세션이나 사람만 교체를 부른다"
        if slot is None:
            return 409, "칸이 비었다 — 조정 이슈 화면에서 발사하면 새 이슈 조정 세션이 뜬다"
        opens = tracker.coord_issues_open(conn)
        if not opens:
            return 409, "열린 조정 이슈가 없다 — 넘길 일이 없다"
        for r in opens:                                                     # 1. 교체 직후
            if any(L["kind"] == "coord" for L in tracker.leases_open(conn, r["id"])):
                return 409, f"교체 직후다(#{r['id']} 인계 잠금) — 다시 넘기지 마라"
        for r in opens:                                                     # 2. 원장 신선도
            ev = tracker.coord_last_delivered(conn, r["id"])
            led = tracker.log_last_at(conn, r["id"], LEDGER_LOG_TAG)
            if ev and (not led or led <= ev):
                return 409, f"원장부터 갱신하라(#{r['id']}) — 받은 사건이 원장에 아직 없다"
        last = tracker.launch_row_of(conn, slot["bg_id"])                  # 3. 새 세대
        model = model if driver.model_ok(model) else (last.get("model") or "")
        effort = effort if driver.effort_ok(effort) else (last.get("effort") or "")
        old_bg, gen = slot["bg_id"], slot["gen"] + 1
        ok, line = _launch_new(conn, _launchable(conn, [o["id"] for o in opens]), who="세대 교체", text="", model=model,
                               effort=effort, gen=gen, why=f"{gen - 1}세대 {old_bg} 가 넘김",
                               run=run, registry=registry, lead_extra=HANDOVER_LEAD)
        if not ok:
            return 502, f"새 세대를 못 띄웠다 — 칸은 그대로다({old_bg}): {line}"
        new_bg = tracker.coord_slot(conn)["bg_id"]                         # 4. 잠금
        done = f"handover · {old_bg} → {new_bg} ({gen}세대)"
        try:
            for r in opens:
                sessguard.open_lease(conn, r["id"], "coord", old_bg, new_bg)
        except sqlite3.Error as e:
            return 200, (f"{done} — 잠금 기록 실패({e}): 옛 세대 {old_bg} 정지와 재교체 막기는 "
                         "사람이 확인하라")
        return 200, done

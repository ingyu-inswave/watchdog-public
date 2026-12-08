"""secretary — 상시 비서(이슈 #20111)의 발사문과 시작.

상시 비서는 닫지 않는 이슈 하나(제목 `TITLE`, 태그 `secretary_ledger.TAG`)에 묶인 세션이고 세대만 바뀐다. 지침은 이슈 본문에
박지 않고 띄울 때마다 `prompts/secretary.md` 에서 읽는다 — 닫히지 않는 이슈라 본문에 박으면 고친 지침이 새 세대에 닿지 않는다.

어느 길로 떠도 같은 글을 받는다: `issues.session_prompt` 가 비서 이슈면 맨 앞에서 여기로 갈리고, 두 발사 알맹이
(`issues._launch_core`·`_auto_launch`)가 비서용 꼬리(`followup_block(mode=MODE)`)를 붙이고 살려 둠을 켠다
(`issues.keep_if_secretary`).

시작하는 길은 셋이다 — 화면 `/secretary/start`(폼 토큰), API `POST /api/secretary/start`(헤더 토큰), CLI `bin/secretary-start`
(API 를 부른다). 셋 다 `start` 하나를 지나고, 비서 이슈와 산 세션은 관제소에 하나뿐이다.

넘기는 길은 하나다 — 비서가 부르는 `handoff-relay --ledger <이슈>`. 허가(`issues.handle_relay_api`)가 원장이 최신인지 재고
(`ledger_stale`) 다음 세대의 발사문(`handover_prompt`)을 준다.

새벽마다 배치 잡 `secretary-renew` 가 비서에게 교체를 시킨다(`run_batch` → `renew`). 꺼져 있으면 원장으로 새 세대를 띄운다."""
import contextlib
import fcntl
import math
import os
import sqlite3
import sys
import time

import config
import dispatch
import issues
import launchgate
import peersock
import prompt_pieces
import repo_pick
import repos
import secretary_ledger
import sessguard
import sessionchat
import sessionctl
import sessionwake
import tracker
import transcript
import ui
import work

TITLE = "[상시 비서] 관제소"
MODE = "secretary"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "secretary.md")
PAGE_PATH = "/secretary/start"
API_PATH = "/api/secretary/start"
LOG_HEAD = "[비서 시작]"
RESULT_HEAD = "[새 비서 결과]"
REPO = "watchdog"                   # 새 비서 이슈를 둘 저장소 키 — 없거나 거기서 못 띄우면 전체 기본이다
LAUNCH_OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1, "perm_mode": "", "mode": MODE}
INTRO = "관제소의 상시 비서가 사는 이슈다. 닫지 않는다 — 세션만 세대를 바꿔 이어 간다. 시킬 일은 이 이슈의 대화로 보낸다."
RENEW_HEAD = "[새벽 교체]"
RENEW_KIND = "secretary_renew"
RENEW_MAX_SEC = 6 * 3600            # 비서의 턴이 끝나기를 이만큼 기다린다(대화의 「끝난 뒤 보내기」와 같다)


@contextlib.contextmanager
def _start_lock():
    """찾기부터 살려 둠까지를 한 줄로 세운다. 산 세션 가드는 세션 행을 보는데 그 행은 발사(최대 수십 초)가 돌아온 뒤에 서므로, 그
    사이의 둘째 시작이 이슈를 또 만들거나 세션을 또 띄운다. 새벽 배치는 콘솔 밖 프로세스(timer)라 파일로 잠근다."""
    with open(f"{tracker.DB_PATH}.secretary.lock", "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


class Refused(Exception):
    """시작할 수 없다 — 아무것도 만들지 않았다. 글은 사람에게 그대로 보인다. `code` 는 HTTP 상태."""

    def __init__(self, text, code=409):
        super().__init__(text)
        self.code = code


def generation(conn, iid):
    """지금 띄우면 몇 세대인가 — 그 이슈의 세션 행 수 + 1(세션 이름의 회차와 같은 셈)."""
    return len(tracker.sessions_for(conn, iid)) + 1


def build_prompt(conn, row, *, gen, handed=""):
    """비서 발사문(꼬리 앞) — 머리 줄, 교체 줄(`handed` 는 넘겨준 옛 세대 bg id, 비면 새로 띄운 것), 지침, 원장, 최근 이슈 기록.

    제목·원장·기록은 사람 글이라 `protect` 로 감싼다. 원장은 `row` 가 아니라 지금 본문에서 읽는다 — 앞 세대가 교체 직전에
    고치므로 부른 쪽이 읽어 둔 행은 낡았을 수 있다."""
    protect, iid = prompt_pieces.protect, int(row["id"])
    with open(TEMPLATE, encoding="utf-8") as f:
        guide = f.read().replace("{{issue}}", str(iid))
    table = secretary_ledger.section((tracker.get(conn, iid) or row)["body"]) or secretary_ledger.EMPTY
    swap = (f"교체는 앞 세대({handed})가 이미 했다 — 다시 넘기지 말고 아래 「첫 턴」부터 한다.\n" if handed else "")
    return (f"관제소 이슈 #{iid} 「{protect(row['title'])}」 — 상시 비서 {gen}세대.\n{swap}\n{guide.strip()}\n\n"
            f"{secretary_ledger.HEAD}\n\n{protect(table)}\n" + protect(issues._logs_block(iid)))


# ── 교체 ────────────────────────────────────────────────────────────────


def _texts(conn, iid, caller):
    """세션 `caller`(bg id)가 이 이슈에서 받은 사람 글 → (아직 안 읽은 글 수, 읽은 글마다 닿은 로컬 시각).

    - 관제소가 들고 있는 글: `after` 는 일 표에 있어 늘 센다. `held`·`waking` 은 넘기는 일이 콘솔 메모리에 있을 때만 센다 — 콘솔이
      다시 뜨면 그 행은 그 상태로 영영 남는다.
    - 닿은 글(`sent`)의 시각은 `updated` 다. `sent` 뒤에 바뀌는 것은 `failed` 뿐이고 그것은 안 센다. 일하는 세션에 닿은 글은
      큐에 섰다가 도구 사이에 읽히므로, 세션 기록에 읽은 때가 있으면 더 늦은 쪽이다 — 원장을 쓰는 동안 들어온 글은 원장에 없다.
      큐에 서고 읽은 자국이 없으면 안 읽은 글이다. 세션이 지금 프로세스에 서기 전에 큐에 선 글은 빼고 본다 — 강제로 죽은
      프로세스의 큐는 다시 오지 않는데, 이어 띄운 세션의 기록에는 남는다. 기록에 흔적이 없는 글은 DB 시각만 본다(기록은 꼬리만
      읽는다)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_session_chat WHERE issue_id=? AND (substr(sid,1,8)=? OR sid IN"
        " (SELECT claude_sid FROM issue_session WHERE issue_id=? AND bg_id=? AND claude_sid<>'')) ORDER BY id",
        (int(iid), caller, int(iid), caller))]
    unread = sum(r["state"] == "after" or (r["state"] in ("held", "waking") and sessionwake.running(r["sid"])) for r in rows)
    sent = [r for r in rows if r["state"] == "sent"]
    read, queued = {}, set()
    try:
        born = {r["sid"]: (r.get("started_at") or 0) / 1000 for r in sessguard.registry_rows()} if sent else {}
    except sessguard.RegistryError:
        born = {}                       # 모르면 큐를 다 본다 — 거절 쪽으로 틀린다
    for sid in {r["sid"] for r in sent}:
        tail = transcript.tail_rows(transcript.path_for(sid) or "")
        queued |= {q["mid"] for q in transcript.unread_queue(
            [r for r in tail if (transcript._epoch(r.get("timestamp")) or math.inf) >= born.get(sid, 0)])}
        for turn in transcript.turns(tail):
            for e in turn["entries"]:
                if e["t"] == "mine":
                    read.setdefault(e["mid"], transcript._epoch(e["ts"]))
    reached = []
    for r in sent:
        if r["mid"] in queued and r["mid"] not in read:
            unread += 1
            continue
        seen = read.get(r["mid"])
        reached.append(max(r["updated"] or r["created"],
                           "" if seen is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(seen))))
    return unread, reached


def ledger_stale(conn, iid, caller):
    """세션 `caller`(bg id)가 비서 이슈 `iid` 를 넘기기에 원장이 낡았나 → 사유 글(비서가 읽고 스스로 고친다), 최신이면 "".

    마지막 `[비서 원장]` 로그보다 새롭거나 같은 초인 사람 말·결정 답·`[새 비서 결과]` 가 있으면 낡았다 — 시각이 초 단위라 같은 초는
    어느 쪽이 먼저인지 모른다. 사람 말은 부른 세션이 받은 것만 본다(`_texts`)."""
    unread, reached = _texts(conn, iid, caller)
    if unread:
        return f"아직 안 읽은 사람 말이 있다({unread}건) — 턴을 끝내면 들어온다. 읽고 원장에 옮긴 뒤 다시 넘겨라"
    at = tracker.log_last_at(conn, iid, secretary_ledger.LOG_HEAD)
    if not at:
        return "원장부터 갱신하라 — 갱신한 기록이 없다"
    answered = conn.execute("SELECT MAX(answered_at) FROM issue_decision WHERE issue_id=?", (int(iid),)).fetchone()[0]
    newer = [f"{name}({t[11:19]})" for name, t in (("사람 말", max(reached, default="")), ("결정 답", answered),
                                                   (RESULT_HEAD, tracker.log_last_at(conn, iid, RESULT_HEAD)))
             if t and t[:19] >= at[:19]]
    return f"원장부터 갱신하라 — 원장({at[11:19]})에 없는 것: {', '.join(newer)}" if newer else ""


def texts_after_ledger(conn, iid, caller):
    """세션 `caller`(bg id)에 온 사람 글 가운데 원장에 없는 것의 수 — 허가 때는 0 이었으므로, 새 세대를 기록할 때 세면 그 사이에
    옛 세대에 온 글이다(`issues._relay_left`)."""
    unread, reached = _texts(conn, iid, caller)
    at = tracker.log_last_at(conn, iid, secretary_ledger.LOG_HEAD) or ""
    return unread + sum(t[:19] >= at[:19] for t in reached)


def handover_prompt(conn, row, old):
    """옛 세대 `old`(bg id)가 넘기는 다음 세대의 발사문 전문. 발사 길과 같은 글이고, handoff-relay 는 실행기를 안 지나므로 기계
    자리표시를 여기서 채운다."""
    return prompt_pieces.fill_machine(
        build_prompt(conn, row, gen=generation(conn, row["id"]), handed=old)
        + issues.followup_block(row["id"], LAUNCH_OPTS["ctx_max"], 0, mode=MODE))


# ── 시작 ────────────────────────────────────────────────────────────────


def find_open(conn):
    """열린 비서 이슈 — 제목과 태그가 둘 다 맞고 `done` 이 아닌 가장 새것 한 행, 없으면 None."""
    for r in conn.execute("SELECT id, tags FROM issue_task WHERE title=? AND state<>'done' ORDER BY id DESC", (TITLE,)):
        if secretary_ledger.is_secretary(r):
            return tracker.get(conn, r["id"])
    return None


def _generations(conn, iid, live):
    """산 세션(`sessguard.live_bound` 의 행) 가운데 비서 세대의 bg id — 새것부터. 이슈에 붙기만 한 세션은 뺀다. 잣대는
    `issues._secretary_generation` 과 같고 태그는 안 본다 — 태그를 뗀 이슈의 비서도 살아 있다. 넘겨받아 살려 둠이 켜진 행도 세대로
    친다 — 교체 때 발사 원장에 올리는 것만 실패했어도 비서다(`issues.schedule_prior_stop` 과 같다)."""
    ours = {s["bg_id"] for s in tracker.sessions_for(conn, iid)
            if sessionchat._forwardable(conn, s, True) or (s["origin"] == "inherit" and s["keep"])}
    return [s["bg"] for s in live if s["bg"] in ours]


def _hidden(conn, rows):
    """`find_open` 이 못 찾는 비서 이슈(닫혔거나 제목이나 태그가 바뀐 것)에 아직 산 비서가 있나 → 사유 또는 "". 화면에서 닫아도 세션은
    멈추지 않고 살려 둠도 그대로다. `rows` 는 등록부의 산 세션이다."""
    for r in conn.execute("SELECT id, title, tags, state FROM issue_task WHERE title=? OR instr(tags, ?) ORDER BY id DESC",
                          (TITLE, secretary_ledger.TAG)).fetchall():
        if r["title"] != TITLE and not secretary_ledger.is_secretary(r):
            continue
        bgs = _generations(conn, r["id"], sessguard.live_bound(conn, r["id"], rows))
        if bgs:
            how = "이슈를 다시 열거나" if r["state"] == "done" else "제목과 태그를 되돌리거나"
            return f"#{r['id']} 의 비서(세션 {', '.join(bgs)})가 아직 살아 있다 — {how} 그 세션을 멈춰라"
    return ""


def _guard(conn, iid):
    """산 세션 가드의 답. 아직 이슈가 없으면(`iid` None) 세션 등록부를 읽어 다른 이슈에 산 비서가 있는지 본다(`_hidden`)."""
    if iid is not None:
        return sessguard.check_start(conn, iid)
    try:
        why = _hidden(conn, sessguard.registry_rows())
    except sessguard.RegistryError as e:
        return sessguard.Verdict(False, f"세션 레지스트리를 못 읽었다 — {e}", error=str(e))
    return sessguard.Verdict(not why, why)


def _current(conn, iid, v):
    """가드가 막은 답 `v` 에서 지금 비서 세대의 bg id, 없으면 "". 인계 중이면 산 새 세대다 — 옛 세대를 답하면 살려 둠이 켜져 예약된
    정지가 취소된다."""
    if not v.lease:
        return next(iter(_generations(conn, iid, v.live)), "")
    new = v.lease["new_bg"]
    try:
        return new if new and any(r["bg"] == new for r in sessguard.registry_rows()) else ""
    except sessguard.RegistryError:
        return ""


def _new_tags(conn):
    """새 비서 이슈의 태그 — `REPO` 에서 띄울 수 있고 팀 저장소가 아니면 `repo:` 를 단다. 전체 기본에서도 못 띄우면 `Refused`.

    팀 저장소의 태그는 이 이슈를 팀 이슈로 만들어(`teamsync.judge`), 팀원의 관제소도 같은 이슈를 자기 비서로 잡는다. 그래서 `REPO` 가
    팀 저장소면 전체 기본으로 가고, 전체 기본으로 갈 때는 `repo:` 를 달지 않는다(안 달면 그리로 풀린다)."""
    try:
        repos.check_pick(conn, REPO)
        tags, ts = repos.with_tag(secretary_ledger.TAG, REPO), tracker._teamsync(conn)
        if ts is None or not ts.judge(conn, tags, (), None):
            return tags
    except repos.PickRefused:
        pass
    key = repos.unpicked_key(conn)[0]
    if not key:
        raise Refused(f"{repos.NO_DEFAULT}. 아무것도 만들지 않았다")
    try:
        repos.check_pick(conn, key)
    except repos.PickRefused as e:
        raise Refused(repo_pick.refusal_text(e, "아무것도 만들지 않았다")) from None
    return secretary_ledger.TAG


def _create(conn, tags):
    """비서 이슈를 만든다 → 행. 본문은 안내 한 줄과 빈 원장, 담당은 `me`(담당이 비면 이슈 정리자가 「처리」로 띄운다)."""
    body = issues._apply_marked(INTRO, secretary_ledger.BEGIN, secretary_ledger.END, secretary_ledger.HEAD, secretary_ledger.EMPTY)
    iid = tracker.create(conn, TITLE, body=body, tags=tags, owner="me", size="S")
    if iid is None:
        raise Refused("이슈를 만들지 못했다", 500)
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return tracker.get(conn, iid)


def _keep(conn, iid, bg):
    """살려 둠을 켠다(멱등) → 답의 `kept`·`note` 칸."""
    try:
        if issues._keep_session(conn, iid, bg)[0]:
            return {"kept": True, "note": ""}
        why = f"세션 {bg} 행이 없다"
    except sqlite3.Error as e:
        why = str(e) or e.__class__.__name__
    return {"kept": False, "note": f"살려 둠을 켜지 못했다 — {why}"}


def start(conn, *, launch=None, guard=None, before=None):
    """상시 비서 시작 한 번 → 결과 사전. 비서 이슈가 없으면 만들고, 산 세션이 없으면 띄운다. 이슈가 없는데 시작할 수 없으면
    `Refused` 를 올린다(아무것도 안 만들었다). 있는 이슈의 저장소는 바꾸지 않는다.

    칸: `issue`·`created`(이번에 만들었나)·`launched`·`existing`(산 세션이 있어 안 띄웠다)·`bg`·`kept`(살려 둠이 켜졌나)·`note`.
    띄우지 못했으면 `refused`(아무것도 안 떴다) 또는 `failed`(시도했는데 실패)가 서고 `reason`·`maybe`(떠 있을 수도 있다)가
    실린다 — 이슈는 남고 다시 부르면 같은 이슈에 띄운다.

    `before(conn, 이슈)` 는 산 세션이 없음을 잠금 안에서 본 뒤, 발사문을 짓기 전에 돈다(새벽 교체의 하루 접기).
    `launch`·`guard` 는 시험이 갈아 끼우는 자리다(기본 `issues._launch_core`·`_guard`). `sqlite3.Error` 는 올린다."""
    launch, guard = launch or issues._launch_core, guard or _guard
    with _start_lock(), tracker.manual_launch():   # 사람 발사 — 팀 번호 이슈의 담당을 넘겨받는다(세션이 부른 CLI 는 빼고)
        return _start_locked(conn, launch, guard, before)


def _start_locked(conn, launch, guard, before):
    row = find_open(conn)
    out = {"issue": row["id"] if row else None, "created": row is None, "launched": False, "existing": False, "bg": "",
           "kept": False, "note": ""}
    v = guard(conn, out["issue"])
    if not v.ok:
        if row is None:
            raise Refused(f"{v.reason}. 아무것도 만들지 않았다")
        bg = _current(conn, row["id"], v)
        if bg:                   # 살려 둠은 다시 켠다 — 안 켜진 채 「살아 있다」고 답하면 배치 정리가 멈춘다
            return {**out, "existing": True, "bg": bg, **_keep(conn, row["id"], bg)}
        guest = ". 이슈에 붙기만 한 세션이라 상시 비서가 아니다 — 그 세션을 멈추고 다시 시작한다" if v.live else ""
        return {**out, "refused": True, "reason": v.reason + guest, "maybe": False}
    if row is None:
        row = _create(conn, _new_tags(conn))
        out["issue"] = row["id"]
    iid = row["id"]
    if before:
        before(conn, iid)
    res = launch(conn, iid, row, dict(LAUNCH_OPTS), build_prompt(conn, row, gen=generation(conn, iid)))
    if res.kind != "ok":
        issues._log_launch_fail(conn, iid, res.reason, res.maybe)
        # 떠 있을 수도 있으면 세션 id 를 싣는다 — 기록이 없어 가드가 못 보니, 다시 누르면 중복이다
        return {**out, "refused" if res.kind == "refuse" else "failed": True, "reason": res.reason, "maybe": res.maybe,
                "bg": res.bg or ""}
    # 진짜 발사 알맹이는 이미 켰다(`issues.keep_if_secretary`). 답이 실제 상태를 말하게 한 번 더 켠다
    out.update(launched=True, bg=res.bg, **_keep(conn, iid, res.bg))
    try:
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — {'살려 둠 켬' if out['kept'] else out['note']}")
    except sqlite3.Error as e:   # 세션은 떴다 — 올리면 부른 쪽이 발사 실패로 읽는다
        print(f"[secretary] 시작 기록을 못 남겼다(#{iid}): {e}", file=sys.stderr, flush=True)
    return out


# ── 새벽 교체 ───────────────────────────────────────────────────────────


def renew_text(iid, bg):
    """비서에게 교체를 시키는 글. 걸음을 다 적는다 — 지금 세대는 새 지침이 나오기 전에 떴을 수 있다."""
    return (f"{RENEW_HEAD} 관제소 배치가 세션 {bg} 에 보낸 글이다. 사람 말이 아니니 원장에 적지 말고, 세대를 넘긴 뒤에 보여도 새 세대에 "
            "전하지 마라. 하던 일이 있으면 그것부터 원장에 옮긴다.\n"
            f"1. 원장을 갱신한다. 끝난 일은 지우지 말고 「끝」 행으로 둔 채 `{{wd_bin}}/secretary-ledger {iid} --file <원장.md> --day` 로 "
            f"보낸다. 관제소가 세어 `{secretary_ledger.DAY_HEAD}` 줄을 남기고 「끝」 행을 지운다. 그 뒤에 원장을 또 고치면 세어진 「끝」 행을 다시 넣지 "
            "말고 `--day` 없이 보낸다.\n"
            f"2. 그 결과를 본 다음, 따로 `handoff-relay --ledger {iid}` 를 부른다. 거절하면 적힌 까닭대로 고치고 다시 부른다.\n"
            "사람에게 알림을 보내지 않는다.")


def _fold_day(conn, iid):
    """꺼진 비서의 원장을 대신 접는다 — `secretary-ledger --day` 와 같은 일이다. 표가 깨졌으면 손대지 않는다. `[비서 원장]` 줄은 남기지
    않는다 — 비서가 갱신한 것이 아니라서, 남기면 그 앞에 온 결정 답이 원장에 있는 것으로 보인다."""
    body = tracker.get(conn, iid)["body"]
    table = secretary_ledger.section(body)
    rows, errs = secretary_ledger.validate(table)
    if errs:
        return
    folded = secretary_ledger.without_done(table)
    if folded == table or tracker.update(conn, iid, body=issues._apply_marked(
            body, secretary_ledger.BEGIN, secretary_ledger.END, secretary_ledger.HEAD, folded)):
        issues.log_secretary_day(conn, iid, rows)


def _human_first(conn, sid):
    """이 세션에 사람 글이 걸려 있나 — 「끝난 뒤 보내기」로 들고 있거나 방금 넣었다. 등록부는 글을 넣은 직후에도 잠깐 「쉬는 중」이라
    이것을 안 보면 사람 부탁과 새벽 글이 한 턴에 겹쳐, 부탁이 원장의 행으로만 남고 그 세대가 끝난다."""
    return conn.execute("SELECT 1 FROM issue_session_chat WHERE sid=? AND (state='after' OR updated>=?) LIMIT 1",
                        (sid, work._now(-dispatch.IDLE_POLL_SEC))).fetchone() is not None


def renew(conn, *, only="", launch=None, post=None):
    """새벽 교체 한 번 → (결과, 한 줄, bg). 결과는 `ok`(시켰거나 띄웠거나 할 일이 없다)·`busy`(비서가 일하는 중이거나 사람
    글이 먼저라 아무것도 안 했다)·`fail` 이다. 교체는 비서가 자기 턴에서 한다 — 여기는 글을 넣고 돌아온다.

    글은 사람이 보낸 글 표(`issue_session_chat`)에 남기지 않는다. 그 표는 알림과 내 글 찾기가 사람 말로 센다.

    `only` 는 앞서 본 세대다(`run_renew`). 그 사이 다른 세대가 떴으면 이미 바뀐 것이라 시키지 않는다. 비서 이슈가 없으면 만들지
    않는다 — 이 잡은 비서를 안 쓰는 관제소에도 켜져 있다. `launch`·`post` 는 시험이 갈아 끼우는 자리다."""
    row = find_open(conn)
    if row is None:
        return "ok", "열린 상시 비서 이슈가 없다 — 할 일이 없다", ""
    iid = row["id"]
    v = sessguard.check_start(conn, iid)
    if v.ok:
        why = launchgate.block(conn, row, by="daily")
        if why:
            return "ok", f"#{iid} 비서가 꺼져 있고 띄우지 않는다 — {why}", ""
        got = start(conn, launch=launch, before=_fold_day)
        if got["existing"]:         # 그 사이 사람이 띄웠거나 앞의 조회가 놓쳤다 — 산 비서로 다시 본다
            return "busy", f"#{iid} 비서(세션 {got['bg']})가 살아 있다 — 다시 본다", got["bg"]
        if got["launched"]:
            return "ok", f"#{iid} 비서가 꺼져 있어 원장으로 새 세대를 띄웠다 — 세션 {got['bg']}", got["bg"]
        maybe = " (떠 있을 수도 있다 — /sessions 에서 본다)" if got["maybe"] else ""
        return "fail", f"#{iid} 비서를 띄우지 못했다 — {got['reason']}{maybe}", ""
    if v.lease:
        return "ok", f"#{iid} 이미 세대를 바꾸는 중이다", ""
    gens = _generations(conn, iid, v.live)
    if not gens:
        return "fail", f"#{iid} 산 비서를 못 찾았다 — {v.reason}", ""
    if only and only not in gens:
        return "ok", f"#{iid} 이미 다음 세대로 바뀌었다 — 세션 {gens[0]}", gens[0]
    s = next(x for x in v.live if x["bg"] == gens[0])
    if sessionchat.turn_busy(s["status"]):
        return "busy", f"#{iid} 비서(세션 {s['bg']})가 일하는 중이다 — 턴이 끝나면 시킨다", s["bg"]
    if _human_first(conn, s["sid"]):
        return "busy", f"#{iid} 비서(세션 {s['bg']})에 사람이 보낸 글이 먼저다 — 그 턴이 끝나면 시킨다", s["bg"]
    try:
        if not s["sock"]:
            raise peersock.PeerError("수신 소켓이 없다")
        sessionctl.release(conn, s["sid"])     # 사람이 멈춘 채 둔 세션이면 멈춤 표식이 이 턴의 첫 도구를 막는다
        mark, text = transcript.delivery_mark(s["sid"]), renew_text(iid, s["bg"])
        (post or dispatch.post_chat)(s["sock"], text)
    except peersock.PeerError as e:
        return "fail", f"#{iid} 비서(세션 {s['bg']})에 글을 못 넣었다 — {e}", s["bg"]
    sessionchat._after_mark(s["sid"], time.monotonic())
    if transcript.watch_delivery(mark, prompt_pieces.fill_machine(text)) == "held":
        return "fail", f"#{iid} 새벽 글이 비서(세션 {s['bg']})의 승인 창에 걸렸다 — 그 세션에서 승인하면 넘긴다", s["bg"]
    tracker.add_log(conn, iid, f"{RENEW_HEAD} 세션 {s['bg']} 에 원장 갱신과 교체를 시켰다")
    return "ok", f"#{iid} 비서(세션 {s['bg']})에 교체를 시켰다", s["bg"]


def run_batch():
    """배치 명령 잡 `secretary-renew` 의 몸 → (ok, 한 줄). 비서가 일하는 중이면 콘솔의 대기 일로 넘기고 돌아온다."""
    conn = tracker.connect()
    try:
        how, line, bg = renew(conn)
        if how == "busy" and conn.execute("SELECT 1 FROM work WHERE kind=? AND state IN ('queued','leased','started')",
                                          (RENEW_KIND,)).fetchone() is None:
            work.enqueue(conn, RENEW_KIND, {"bg": bg, "give_up": work._now(RENEW_MAX_SEC)}, executor_id=work.LOCAL_EXECUTOR,
                         not_before=work._now())
        return how != "fail", line
    finally:
        conn.close()


def run_renew(p):
    """대기 일 `secretary_renew` 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 비서의 턴이 끝날 때까지 다시 보고, 끝나면 시킨다.
    배치 이력은 이미 닫혔으므로 못 하면 비서 이슈에 까닭을 남긴다. 뜻밖의 DB 오류도 기한까지 다시 본다."""
    conn = tracker.connect()
    try:
        try:
            how, line, _bg = renew(conn, only=p["bg"])
        except sqlite3.Error as e:
            how, line = "busy", f"DB 오류 — {e}"
        if how == "busy":
            if work._now() < p["give_up"]:
                return (False, line), "held", {"retry_sec": dispatch.IDLE_POLL_SEC, "reason": line}
            how, line = "fail", sessionchat.AFTER_TIMEOUT
        row = find_open(conn)
        if how == "fail" and row is not None:
            tracker.add_log(conn, row["id"], f"{RENEW_HEAD} 못 했다 — {line}")
        return (how == "ok", line), "done" if how == "ok" else "failed", {"reason": line}
    finally:
        conn.close()


work.register(RENEW_KIND, lambda p: run_renew(p))


# ── API·화면 손잡이 ───────────────────────────────────────────────────────

_ANSWER = ("issue", "created", "launched", "existing", "bg", "kept", "note")


def handle_api():
    """POST /api/secretary/start → (코드, 응답 사전). 칸은 `ok`·`url` 과 `start` 의 칸이고 실패면 `error`(이슈가 있으면 나머지
    칸도)다. 떴거나 산 세션이 있으면 200, 거절 409, 발사 실패 502, 떠 있을 수도 있으면(`maybe`) 500, DB 오류 500."""
    try:
        conn = tracker.connect()
        try:
            got = start(conn)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"DB 오류 — {e}"}
    obj = {"ok": True, "url": f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{got['issue']}", **{k: got[k] for k in _ANSWER}}
    if got["launched"] or got["existing"]:
        return 200, obj
    code = 409 if got.get("refused") else 500 if got["maybe"] else 502
    return code, {**obj, "ok": False, "error": got["reason"], "maybe": got["maybe"]}


def handle_form():
    """POST /secretary/start(화면 폼, 토큰은 라우트가 쟀다) → (코드, 본문, 302 목적지). 떴거나 산 세션이 있으면 그 이슈 상세로,
    그 밖은 알림 화면이다."""
    code, obj = handle_api()
    if obj["ok"]:
        return 302, "", f"/issues/{obj['issue']}"
    iid, why, back = obj.get("issue"), "", ""
    if obj.get("maybe"):
        why = (f"세션 {obj['bg'] or '(id 모름)'} 이 떠 있을 수도 있다 — /sessions?view=rounds 에서 확인해라. "
               "기록이 없어 다시 누르면 중복 세션이 뜬다")
    elif iid:
        why = "사유를 풀고 다시 눌러라 — 같은 이슈에 띄운다"
    if iid:
        back = f'<p class="meta"><a href="{ui.url(f"/issues/{iid}")}">이슈 #{iid} 열기</a> — 이슈는 남아 있다.</p>'
    body = (ui.alert("상시 비서를 띄우지 못했다", obj["error"], why) + back
            + f'<p class="meta"><a href="{ui.url(PAGE_PATH)}">상시 비서 시작으로 돌아가기</a></p>')
    return code, ui.page("상시 비서 시작", body, active="/issues"), ""


def _is_live(conn):
    """비서 이슈에 산 세션이 있나 — 읽기만 한다(`sessguard.check_start` 는 묵은 인계 잠금을 정리한다). 등록부를 못 읽으면 거짓이고
    까닭은 누른 뒤 `start` 가 말한다."""
    row = find_open(conn)
    try:
        return row is not None and bool(sessguard.live_bound(conn, row["id"], sessguard.registry_rows()))
    except sessguard.RegistryError:
        return False


def render_page(token):
    """GET /secretary/start — 한 줄 설명과 단추 하나(「상시 비서 시작」, 산 세션이 있으면 「상시 비서 열기」). 여는 길은 DB 에 쓰지
    않는다. 둘 다 같은 제출이다 — 「열기」로 그린 뒤 세션이 끝났으면 띄우고 연다."""
    try:
        conn = tracker.connect()
        try:
            conn.execute("PRAGMA query_only=1")
            live = _is_live(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("상시 비서 시작", ui.alert("이슈를 읽지 못했다", str(e), "잠시 뒤 새로 고친다"), active="/issues")
    name, icon = ("상시 비서 열기", "forum") if live else ("상시 비서 시작", "play_circle")
    # `data-launch` 는 누른 단추를 「띄우는 중」으로 바꾼다(`submit_guard.js`) — 열기에는 달지 않는다. 잠금은 둘 다 걸린다
    body = (f"<style>{ui.FIELD_CSS}</style>"
            f'<div><form class="card fd" action="{ui.base()}{PAGE_PATH}" method="post"{"" if live else " data-launch"}>'
            + ui.hidden("token", token)
            + '<p class="fd-lead">상시 비서는 늘 떠 있는 세션 하나다. 조회와 진단은 바로 하고, 고칠 일은 이슈로 띄운다.</p>'
            f'<div><button type="submit" class="fd-go">{ui.icon(icon)}<span>{name}</span></button></div></form></div>')
    return ui.page("상시 비서 시작", body, active="/issues")

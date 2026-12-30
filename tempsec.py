"""tempsec — 임시 조수(이슈 #20111 판 3, 설계 3.5)의 서버 알맹이.

임시 조수는 조수가 일하는 동안 사람이 맡긴 부탁 하나를 처리하는 세션이다. 조수 이슈의 자식 이슈(제목 `TITLE_HEAD + 요지`,
태그 `secretary_ledger.TEMP_TAG`)에 묶이고, 살려 둠은 켜지 않는다. 부탁을 마치면 세션이 스스로 `issue-close` 로 닫고, 닫기
(`issues.handle_close_api`)가 조수 이슈에 `RESULT_HEAD` 줄을 남기고 알림을 보낸다 — 줄을 세션에게 쓰게 하면 빠뜨리거나 닫기
전에 끊긴다. 원장은 쓰지 않는다(두 세션이 같은 본문을 동시에 쓰지 않게).

조수 이슈에 남는 줄은 넷이고 모두 `<머리> #<자식> <글>` 꼴이다 — 결과(`RESULT_HEAD`), 사람이 접음(`FOLD_HEAD`), 결과 없이
끝남(`LOST_HEAD`), 닫힌 뒤 살아 있던 세션을 끔(`LATE_HEAD`).

여기 있는 것: 만들기(`create_child`)·띄우기(`launch`)·한 줄 세우기 잠금(`lock`)·발사문(`build_prompt`)·접기(`fold`)·쓸기(`sweep`),
그리고 대화에서 준 글을 임시 조수로 넘기는 길(`start`·`give`·`give_waiting`·`pass_back`)과 재기동 복구(`recover`).

대화 행(`issue_session_chat`, 조수 이슈)의 상태 — `temp`(띄우는 중) → `given`(줌, `child_id`) · `unsure`(떴는지 모름, `child_id`) ·
`after`(조수 차례, `reason` 이 `temp_fail`·`temp_full`·`temp_pass`). 넘기기는 대기 일(`GIVE_KIND`, 재기동 복구용)과 스레드 하나가
함께 집고, 잠금 안에서 행이 아직 `temp` 인지 다시 보아 먼저 집은 쪽만 한다.

사람이 누른 보내기는 설정 「보내기 취소 시간」(`talk.hold_s`)만큼 띄우기를 늦춘다(이슈 #20705) — 그동안 행에 `due` 가 있다. 그 안의
취소(`cancel`, 행 `withdrawn`)와 띄우기로 잡기(`due` 비우기)는 조건 한 문장을 겨뤄 하나만 이긴다. 취소가 잠금을 안 기다려야 다른
글을 띄우는 동안 누른 취소가 안 진다."""
import contextlib
import fcntl
import os
import re
import sqlite3
import sys
import threading
import time
import traceback

import chathold
import chatsched
import issue_file
import issues
import movedrow
import prompt_pieces
import repos
import secretary
import secretary_ledger
import sessguard
import sessionchat
import tracker
import work

NAME = "임시 " + secretary.NAME
TITLE_HEAD = f"[{NAME}] "
CAP = 3                             # 동시에 열린 임시 조수 상한(설계 3.5) — 세는 것은 `open_rows`
MODE = "secretary-temp"             # 발사 꼬리 갈래 — `issues._tail_mode` 가 같은 글자로 가른다
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "secretary-temp.md")
LAUNCH_OPTS = {**secretary.LAUNCH_OPTS, "mode": MODE}
RESULT_HEAD = secretary.RESULT_HEAD             # `[임시 조수 결과]` — 조수의 원장 낡음 판정(`ledger_stale`)이 이 머리를 본다
FOLD_HEAD = f"[{NAME} 접음]"
LOST_HEAD = f"[{NAME} 끊김]"
LATE_HEAD = f"[{NAME} 늦은 세션]"
GIST_MAX = 40
LOST_MISSES = 2                     # 등록부에서 이만큼 이어 못 보면 끊긴 것이다(쓸기는 15초에 한 번 — `console.LOCAL_QUEUE_SEC`)
LATE_WINDOW_SEC = 24 * 3600         # 닫힌 지 이 안의 임시 조수만 본다
LATE_GRACE_SEC = 300                # 닫은 세션은 `issue-close` 가 120초 뒤 멈춘다 — 그동안은 늦은 것이 아니다
RECOVER_SEC = 3600                  # 다시 뜬 콘솔이 때가 지난 기다리는 글을 마저 띄우는 한도 — 넘으면 조수 차례다
NAP_SEC = 1                         # 넘기기 스레드가 한 번에 자는 상한 — 그사이 취소한 글의 스레드가 곧 끝난다
# 조수 지침에서 그대로 옮겨 싣는 절 — 하는 일과 하지 않는 일은 조수와 같다
RULE_SECTIONS = ("### 하는 일", "### 확인을 받고 하는 일", "### 하지 않는 일(넘긴다)")

_MISSING = {}                       # (자식, bg) → 등록부에서 이어 못 본 횟수. 콘솔 메모리라 다시 뜨면 처음부터 센다


def gist(text, files):
    """맡긴 말의 요지 — 첫 줄을 `GIST_MAX` 자로 자르고(넘으면 `…`), 글이 비면 사진만이면 `사진 n장`, 그 밖은 `파일 n개`.
    `files` 는 (이름, 형식) 목록이다."""
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if line:
        return line if len(line) <= GIST_MAX else line[:GIST_MAX] + "…"
    files = list(files or ())
    if files and all((mime or "").startswith("image/") for _name, mime in files):
        return f"사진 {len(files)}장"
    return f"파일 {len(files)}개"


def open_rows(conn):
    """닫히지 않은 임시 조수 이슈 — 만든 차례(`created, id`). 셋 상한·목록·「여럿」이 모두 이것 하나를 본다(시안 결정 24).
    `<>` 로 물으면 상태 색인을 못 타 이슈 표를 다 훑는다 — 상태 표시줄이 5초마다 부른다(이슈 #20676)."""
    rows = conn.execute("SELECT * FROM issue_task WHERE (state<'done' OR state>'done') AND instr(tags, ?) ORDER BY created, id",
                        (secretary_ledger.TEMP_TAG,)).fetchall()
    return [r for r in rows if secretary_ledger.is_temp(r)]


@contextlib.contextmanager
def lock():
    """셋 상한 세기부터 만들기·띄우기까지를 한 줄로 세운다 — `secretary._start_lock` 과 같은 파일 잠금(다른 파일)."""
    with open(f"{tracker.DB_PATH}.tempsec.lock", "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def create_child(conn, sec_iid, text, files):
    """임시 조수 이슈를 만든다 → 번호. `lock()` 안에서만 부른다. 본문은 사람 글 원문이고, 태그는 `TEMP_TAG` 와 조수 이슈의
    `repo:` 태그(있으면), 담당은 `me`. 발사 프리셋은 조수와 같다. 출처는 사람이 대화에서 보낸 것이라 `web` 을 심는다 — 스레드에서
    불려 요청 문맥이 없다. 못 만들면 `sqlite3.Error` 를 올린다."""
    parent = tracker.get(conn, int(sec_iid)) or {}
    key = repos.tag_repo(parent.get("tags"))
    tags = repos.with_tag(secretary_ledger.TEMP_TAG, key) if key else secretary_ledger.TEMP_TAG
    title = TITLE_HEAD + gist(text, files)
    iid = tracker.create(conn, title, body=text or "", tags=tags, owner="me", size="S", parent_id=int(sec_iid),
                         src=("web", f"#{int(sec_iid)} {secretary.NAME} 대화 — {NAME}"))
    if iid is None:
        raise sqlite3.IntegrityError(f"{NAME} 이슈를 만들지 못했다")
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return iid


def _rules():
    """조수 지침의 「하는 일·확인을 받고 하는 일·하지 않는 일」 세 절 — 머리 줄부터 다음 `### ` 앞까지 그대로."""
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        text = f.read()
    out = []
    for head in RULE_SECTIONS:
        m = re.search(rf"^{re.escape(head)}\n.*?(?=^### |\Z)", text, re.M | re.S)
        if m is None:
            raise ValueError(f"{secretary.NAME} 지침에 「{head}」 절이 없다")
        out.append(m.group(0).strip())
    return "\n\n".join(out)


def build_prompt(conn, row):
    """임시 조수 발사문(꼬리 앞) — 머리 줄, 지침(`prompts/secretary-temp.md`), 부탁 원문(이슈 본문), 첨부 경로.
    `issues.session_prompt` 가 임시 조수 이슈면 여기로 가른다. 제목·본문은 사람 글이라 `protect` 로 감싼다."""
    protect, iid = prompt_pieces.protect, int(row["id"])
    parent = row["parent_id"] or ""
    with open(TEMPLATE, encoding="utf-8") as f:
        guide = (f.read().replace("{{secretary_rules}}", _rules())
                 .replace("{{issue}}", str(iid)).replace("{{secretary}}", str(parent)))
    body = (tracker.get(conn, iid) or row)["body"] or ""
    return (f"관제소 이슈 #{iid} 「{protect(row['title'])}」 — {NAME}({secretary.NAME} 이슈 #{parent} 의 부탁 하나).\n\n"
            f"{guide.strip()}\n\n## 부탁(사람이 보낸 글 원문)\n\n{protect(body.strip())}\n"
            + issues._files_block(iid) + issues._said_block(iid))


def launch(conn, child_iid, *, launch=None):
    """임시 조수 이슈에 세션을 띄운다 → `issues.LaunchResult`. 살려 둠은 켜지 않는다(사람 발사 알맹이 `issues._launch_core` 는
    조수 이슈만 켠다). 꼬리는 그 알맹이가 `MODE` 갈래로 붙인다. `launch` 는 시험이 갈아 끼우는 자리다."""
    launch = launch or issues._launch_core
    row = tracker.get(conn, int(child_iid))
    return launch(conn, int(child_iid), row, dict(LAUNCH_OPTS), build_prompt(conn, row))


def _note(conn, child, head, text):
    """조수 이슈(자식의 부모)에 `<머리> #<자식> <글>` 한 줄 — 부모가 없으면 남기지 않는다. 남겼나."""
    parent = child["parent_id"]
    if not parent:
        return False
    tracker.add_log(conn, int(parent), f"{head} #{int(child['id'])} {text}")
    return True


def _said(conn, child, head, lead):
    """`<머리> #<자식> <lead>` 로 시작하는 줄이 이미 조수 이슈에 있나 — 같은 세션에 대해 되풀이하지 않는다."""
    first = f"{head} #{int(child['id'])} {lead}"
    return conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? LIMIT 1",
                        (child["parent_id"] or 0, len(first), first)).fetchone() is not None


def fold(conn, child_iid, *, stop=None):
    """사람이 임시 조수에 맡긴 부탁을 접는다 → (코드, 한 줄). 일하는 중이면 409(먼저 멈춘다). 세션이 살아 있으면 끄고, 이슈를
    닫고(`end_kind="절단"`), 조수 이슈에 `FOLD_HEAD` 줄을 남긴다. 등록부를 못 읽으면 산 세션을 모르니 503 이고 아무것도 안
    바꾼다. `stop` 은 시험이 갈아 끼우는 자리다(기본 `sessguard.stop_confirm`)."""
    stop = stop or sessguard.stop_confirm
    row = tracker.get(conn, int(child_iid))
    if not secretary_ledger.is_temp(row):
        return 404, f"#{child_iid} 는 {NAME} 이슈가 아니다"
    if row["state"] == "done":
        return 409, f"#{child_iid} 는 이미 닫혔다"
    try:
        rows = sessguard.registry_rows()
        live = sessguard.live_bound(conn, row["id"], rows)
        away = sessguard.stop_elsewhere(conn, row["id"], rows, live)[1]
    except sessguard.RegistryError as e:
        return 503, f"세션 상태를 못 읽었다 — {e}. 아무것도 바꾸지 않았다"
    if away:                    # 하나라도 다른 PC 에 있으면 끄지도 닫지도 않는다(이슈 #20676)
        return 409, f"{away}. 아무것도 바꾸지 않았다"
    busy = [s["bg"] for s in live if s["busy"]]
    if busy:
        return 409, f"{NAME}(세션 {', '.join(busy)})가 일하는 중이다 — 먼저 멈춘 뒤 접는다"
    for s in live:
        ok, why = stop(s["bg"])
        if not ok:
            return 502, f"세션 {s['bg']} 을 끄지 못했다 — {why}. 이슈는 닫지 않았다"
    if not tracker.update(conn, row["id"], state="done", end_kind="절단"):
        return 500, f"이슈 상태를 바꾸지 못했다: #{child_iid}"
    tracker.add_log(conn, row["id"], "[절단] 사람이 부탁을 접었다")
    _drop_decisions(conn, row["id"], "사람이 부탁을 접었다")
    _note(conn, row, FOLD_HEAD, "사람이 부탁을 접었다")
    return 200, f"#{child_iid} 를 접었다"


def _drop_decisions(conn, iid, why):
    """닫는 임시 조수의 답 없는 결정을 `dropped` 로 걷는다 — 닫힌 이슈의 결정이 결정함·메뉴 숫자에 남지 않게(보통 닫기 길
    `issues.handle_close_api` 의 결정 폐기와 같다). `expect_state="open"` 이라 그새 사람이 단 답은 덮지 않는다."""
    pending = tracker.unanswered_decisions(conn, iid)
    if not pending:
        return
    for d in pending:
        tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open")
    tracker.add_log(conn, iid, f"[결정 폐기] {why} — 미응답 {len(pending)}건")


def _stamp(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(epoch))


def _check_lost(conn, row, rows, seen):
    """열린 임시 조수 하나 — 세션이 붙은 적이 있는데 등록부에 `LOST_MISSES` 번 이어 없으면 `LOST_HEAD` 를 한 번 남긴다.

    결정 재개 표식(`tracker.WAIT_DECISION_TAG`, `issue-wait-decision` 이 단다)이 달린 것은 건너뛴다 — 결정을 올리고 턴을 끝낸
    임시 조수는 살려 둠이 없어 정리 쓸기가 멈추지만, 사람이 답하면 관제소가 다시 띄운다. 끊긴 것이 아니다. 닿지 않는 PC 의 세션(이슈 #20676)은
    도는지 모르는 것이라 안 센다. 다른 PC 로 옮겨 새 회차를 기다리는 것도 안 센다."""
    bound = tracker.sessions_for(conn, row["id"])
    bgs = [s["bg_id"] for s in bound if s["bg_id"]]
    if not bgs or tracker.WAIT_DECISION_TAG in (row["tags"] or "").split(","):
        return
    key = (int(row["id"]), bgs[0])
    seen.add(key)
    if movedrow.waits(bound) or sessguard.live_bound(conn, row["id"], rows) or sessguard._far_in(rows) and sessguard.lost_hold(conn, row["id"], rows):
        _MISSING.pop(key, None)
        return
    _MISSING[key] = _MISSING.get(key, 0) + 1
    text = f"결과 없이 끝났다 — 세션 {bgs[0]}"
    if _MISSING[key] >= LOST_MISSES and not _said(conn, row, LOST_HEAD, text):
        _note(conn, row, LOST_HEAD, text)


def _stop_late(conn, row, rows, stop):
    """닫힌 임시 조수에 아직 산 세션(이름이 `#<자식> ` 로 시작하거나 그 이슈에 묶인 것)을 끄고 `LATE_HEAD` 를 한 번 남긴다. 닿지 않는 PC 의
    세션은 말없이 건너뛴다 — 이어지면 다음 쓸기가 본다."""
    iid, rows = int(row["id"]), [r for r in rows if not (r.get("pc") and sessguard.away_why(r["pc"]))]
    bgs = {r["bg"] for r in rows if (r.get("name") or "").startswith(f"#{iid} ")}
    bgs |= {s["bg"] for s in sessguard.live_bound(conn, iid, rows)}
    for bg in sorted(bgs):
        ok, why = stop(bg)
        lead = f"닫힌 뒤에도 살아 있던 세션 {bg} 을 "
        if not _said(conn, row, LATE_HEAD, lead):        # 못 끈 까닭은 매번 다를 수 있어 앞머리로 잰다
            _note(conn, row, LATE_HEAD, lead + ("껐다" if ok else f"끄지 못했다 — {why}"))


def sweep(conn, registry=None, now=None, *, stop=None):
    """30초에 한 번 — 대기 일 고리가 부른다. ① 열린 임시 조수의 세션이 결과 없이 사라졌으면 조수 이슈에 `LOST_HEAD` 를 한 번
    남긴다(`_check_lost`). ② 닫힌 지 `LATE_GRACE_SEC`~`LATE_WINDOW_SEC` 사이인 임시 조수에 산 세션이 보이면 끄고 `LATE_HEAD`
    를 남긴다(`_stop_late`). 등록부를 못 읽으면 아무것도 안 한다 — 모르는 것을 「없다」로 읽으면 산 세션을 끊겼다고 적는다.

    `registry` 는 등록부의 산 세션을 주는 함수(기본 `sessguard.registry_rows`), `now` 는 epoch 초, `stop` 은 시험이 갈아 끼우는
    자리다(기본 `sessguard.stop_confirm`)."""
    registry = registry or sessguard.registry_rows
    stop = stop or sessguard.stop_confirm
    now = time.time() if now is None else now
    try:
        rows = registry()
    except sessguard.RegistryError:
        return
    seen = set()
    for row in open_rows(conn):
        _check_lost(conn, row, rows, seen)
    for key in [k for k in _MISSING if k not in seen]:
        del _MISSING[key]
    for row in conn.execute("SELECT * FROM issue_task WHERE state='done' AND done_at>=? AND done_at<=? AND instr(tags, ?)",
                            (_stamp(now - LATE_WINDOW_SEC), _stamp(now - LATE_GRACE_SEC),
                             secretary_ledger.TEMP_TAG)).fetchall():
        if secretary_ledger.is_temp(row):
            _stop_late(conn, row, rows, stop)


# ── 대화에서 준 글 넘기기(판 3 작업 2) ─────────────────────────────────────────

GIVE_KIND = "temp_give"
FULL_TEXT = f"{NAME} 셋이 아직 안 끝났다. 하나가 끝나거나 하나를 접으면 더 맡길 수 있다."   # 시안 결정 23 글 그대로
NO_CHAT = "그 글을 못 찾았다"


def _chat(conn, cid):
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (int(cid),)).fetchone()
    return None if r is None else dict(r)


def _chat_by_mid(conn, sec, mid):
    r = conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? AND mid=?", (int(sec), mid or "")).fetchone()
    return None if r is None else dict(r)


def _fall(conn, c, reason, only_from):
    """글을 조수 차례로 — 행 `after`/`reason` 으로 바꾸고 끝난 뒤 보내기 일을 넣는다 → 끝 상태. 그새 다른 쪽이 바꿨으면 그 상태.
    일을 못 넣으면 행 `failed`(다시 보내기가 산다) — `sessionchat._send_after` 와 같은 처방."""
    if tracker.set_session_chat_state(conn, c["id"], "after", reason=reason, only_from=only_from) != 1:
        return (_chat(conn, c["id"]) or {}).get("state", "")
    try:
        sessionchat.enqueue_after(conn, c)
    except (sqlite3.Error, work.Refused) as e:
        tracker.set_session_chat_state(conn, c["id"], "failed", reason=f"{sessionchat.AFTER_ENQUEUE_FAIL}: {e}",
                                       only_from="after")
        return "failed"
    return "after"


def _close_child(conn, child, why):
    """못 띄운 자식 이슈를 닫는다(`end_kind="절단"`) — 까닭은 자식 기록에 남는다(결정 32)."""
    tracker.add_log(conn, int(child), f"[절단] {NAME}를 못 띄웠다 — {why}")
    tracker.update(conn, int(child), state="done", end_kind="절단")


def _files(conn, sec, c):
    """그 글의 첨부 → [(이름, 형식, 바이트)]. 조수 이슈에서 지워졌거나 못 읽는 파일은 뺀다. 형식은 그림이면 `image/` 뿐이다
    (`gist` 가 그림만인지 볼 때만 쓴다)."""
    fids = sessionchat._fid_list(c.get("fids"))
    info = sessionchat.chat_files(conn, sec, [{"fids": ",".join(map(str, fids))}])
    out = []
    for fid in fids:
        data = issue_file.read(conn, info[fid].iid, fid) if fid in info else None
        if data is not None:
            name, img = info[fid]
            out.append((name, "image/" if img else "", data))
    return out


def waiting(c):
    """그 행이 띄우기를 기다리나 — 아직 취소할 수 있다(이슈 #20705). 「보내기 취소 시간」을 가진 글만 `due` 가 있다."""
    return bool(c and c["state"] == "temp" and c.get("due") and not c.get("child_id"))


def _wait(c, now):
    """띄울 때까지 남은 초 — 0 이하면 지금이다. 벽시계가 뒤로 가도 고른 초보다 오래 기다리지 않게 재는 것은 들고 있는 글과 같다."""
    return chathold._left(c, now) if waiting(c) else 0


def full(conn):
    """임시 조수 자리가 다 찼나 — 띄우기를 기다리는 글(`waiting`)도 자리를 잡는다. 띄우는 때의 검사(`give`)는 열린 것만 센다."""
    n = conn.execute("SELECT COUNT(*) FROM issue_session_chat WHERE state='temp' AND due<>'' AND child_id IS NULL").fetchone()[0]
    return len(open_rows(conn)) + n >= CAP


def cancel(conn, cid):
    """아직 안 띄운 글을 취소한다 → 취소했나. 띄우기로 이미 잡았거나 기다림 없이 보낸 글이면 아무것도 안 바꾼다."""
    return tracker.set_session_chat_state(conn, cid, "withdrawn", only_from="temp", only_waiting=True) == 1


def _log_sent(conn, c):
    """기다린 글의 보낸 기록 줄 — 취소한 글은 안 남게 띄우기로 잡은 때 쓴다(기다림이 없는 글은 `sessionchat._send_temp` 가 쓴다).
    못 써도 띄운다."""
    sec, sid = int(c["issue_id"]), c["sid"]
    try:
        info = sessionchat.chat_files(conn, sec, [c])
        n_img = sum(1 for _name, img in info.values() if img)
        who = sessionchat._who(dict(sessionchat.issue_sids(tracker.sessions_for(conn, sec), None)).get(sid), sid)
        with tracker.src_user_scope(chathold._sender(conn, c, GIVE_KIND)):
            chatsched.log_quiet(conn, sec, sessionchat._log_line(who, c.get("text") or "", n_img, len(info) - n_img,
                                                                 f"{c['mid']}, {sessionchat.WHEN_TAG['temp']}"))
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def give(conn, cid, *, launch=None, now=None):
    """조수 대화의 `temp` 행 하나를 임시 조수에게 준다 → 끝 상태(`given`·`unsure`·`after`, 이미 다른 쪽이 집었으면 그 상태).

    잠금(`lock`) 안에서 행이 아직 `temp` 이고 자식이 없을 때만 한다 — 대기 일과 스레드가 같은 행을 집어도 하나만 띄운다. 열린 임시
    조수가 `CAP` 이상이면 `after/temp_full`. 아니면 자식을 만들어 행에 `child_id` 를 먼저 적고(재기동 복구가 본다), 첨부를 자식에
    복사하고(`issue_file.read` → `save`), 띄운다. `ok` → `given`, 떴는지 모르는 실패(`maybe`) → `unsure`, 그 밖의 실패 → 자식을
    닫고 `after/temp_fail`. `launch` 는 시험이 갈아 끼우는 자리다(모듈 함수 `launch` 의 같은 인자).

    기다리는 글(`waiting`)은 때가 되기 전에는 `temp` 그대로 둔다. 때가 되면 `due` 를 비워 먼저 잡는다 — 그 뒤의 취소는 지고, 자식을
    만들다 콘솔이 죽어도 복구가 다시 띄우지 않는다(둘이 뜨지 않는다)."""
    with lock():
        c = _chat(conn, cid)
        if c is None:
            return ""
        if c["state"] != "temp" or c.get("child_id"):
            return c["state"]
        sec = int(c["issue_id"])
        if waiting(c):
            if _wait(c, time.time() if now is None else now) > 0:
                return "temp"
            if tracker.set_session_chat_state(conn, c["id"], "temp", due="", only_from="temp", only_waiting=True) != 1:
                return (_chat(conn, cid) or {}).get("state", "")          # 그새 취소했다
            _log_sent(conn, c)
        if len(open_rows(conn)) >= CAP:
            return _fall(conn, c, "temp_full", "temp")
        try:
            files = _files(conn, sec, c)
            child = create_child(conn, sec, c.get("text") or "", [(n, m) for n, m, _d in files])
        except Exception as e:  # noqa: BLE001 — 무엇이 실패해도 글은 「띄우는 중」에 갇히지 않고 조수 차례로 간다(결정 32)
            print(f"[tempsec] #{sec} 글 {c['mid']} — {NAME} 이슈를 못 만들었다: {e}", file=sys.stderr, flush=True)
            return _fall(conn, c, "temp_fail", "temp")
        tracker.set_session_chat_state(conn, c["id"], "temp", child_id=child, only_from="temp")
        try:
            for name, _m, data in files:
                if issue_file.save(conn, child, name, data) is None:
                    raise LookupError(f"#{child} 가 없다")
        except (OSError, sqlite3.Error, issue_file.PartialSave, LookupError) as e:
            _close_child(conn, child, f"첨부를 옮기지 못했다: {e}")
            return _fall(conn, c, "temp_fail", "temp")
        try:
            res = _launch_child(conn, child, launch)
        except Exception as e:  # noqa: BLE001 — 띄우기 알맹이의 뜻밖 예외도 「못 띄움」이다(글을 잃지 않는다)
            res = issues.LaunchResult("fail", code=500, reason=f"{type(e).__name__}: {e}")
        if res.kind == "ok":
            tracker.set_session_chat_state(conn, c["id"], "given", only_from="temp")
            return "given"
        if res.maybe:
            tracker.set_session_chat_state(conn, c["id"], "unsure", only_from="temp")
            return "unsure"
        _close_child(conn, child, res.reason or "띄우기 실패")
        return _fall(conn, c, "temp_fail", "temp")


def _launch_child(conn, child, fn):
    return launch(conn, child, launch=fn)


_nap = time.sleep                   # 시험은 이 자리를 갈아 끼운다


def _give_thread(cid, db_path):
    """스레드 몸 — 제 DB 연결로 때를 기다려(잠금을 안 쥐고) `give`. 예외는 stderr 한 줄(대기 일이 다시 본다)."""
    try:
        conn = tracker.connect(db_path)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return
    try:
        while (left := _wait(_chat(conn, cid), time.time())) > 0:
            _nap(min(left, NAP_SEC))
        give(conn, cid)
    except Exception:  # noqa: BLE001 — 스레드는 조용히 죽지 않는다
        traceback.print_exc()
    finally:
        conn.close()


def _spawn(cid):
    """넘기기 스레드 하나 — 시험은 이 자리를 갈아 끼운다(루트 conftest 가 늘 막는다). DB 자리는 지금 값으로 묶는다."""
    threading.Thread(target=_give_thread, args=(int(cid), tracker.DB_PATH), name=f"tempsec-give-{int(cid)}",
                     daemon=True).start()


def start(conn, cid):
    """`temp` 행 하나를 넘기기 시작한다 — 대기 일(`GIVE_KIND`, 콘솔이 다시 떠도 남는다) 하나와 스레드 하나. 대기 일을 못 넣어도
    스레드는 띄운다(재기동 복구 `recover` 가 남은 `temp` 행을 정리한다). 기다리는 글이면 둘 다 `due` 에 띄운다."""
    c = _chat(conn, cid) or {}
    try:
        work.enqueue(conn, GIVE_KIND, {"chat_id": int(cid)}, executor_id=work.LOCAL_EXECUTOR,
                     issue_id=int(c.get("issue_id") or 0) or None, not_before=c.get("due") or work._now())
    except (sqlite3.Error, work.Refused) as e:
        print(f"[tempsec] 글 {cid} 의 넘기기 일을 못 넣었다 — 스레드만 돈다: {e}", file=sys.stderr, flush=True)
    _spawn(cid)


def run_give(p, *, connect=None, now=None):
    """`GIVE_KIND` 일 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 이미 스레드가 집었으면 아무것도 안 하고 `done`. 아직 때가
    아니면(벽시계가 뒤로 갔다) `held` 다."""
    connect = connect or tracker.connect
    conn = connect()
    try:
        cid, now = int(p["chat_id"]), time.time() if now is None else now
        st = give(conn, cid, now=now)
        if st == "temp" and _wait(_chat(conn, cid), now) > 0:
            return (False, "아직 띄울 때가 아니다"), "held", {"retry_sec": 1}
    finally:
        conn.close()
    return (True, st), "done", {"state": st}


work.register(GIVE_KIND, lambda p: run_give(p))


def recover(conn):
    """콘솔이 뜰 때 한 번 — 넘기는 도중 콘솔이 내려가 `temp` 로 남은 행을 정리한다 → 고친 행 수. 자식이 없으면 조수 차례
    (`after/temp_fail`), 자식에 세션 행이 있으면 `given`, 없으면 `unsure`(사람이 열어 보거나 넘긴다 — 결정 33). 자식이 없어도
    기다리는 글(`waiting`)이 때가 안 됐거나 지난 지 `RECOVER_SEC` 안이면 남겨 다시 `start` 한다(안 센다, 이슈 #20705)."""
    n, again, now = 0, [], time.time()
    with lock():
        for r in conn.execute("SELECT * FROM issue_session_chat WHERE state='temp' ORDER BY id").fetchall():
            c = dict(r)
            if waiting(c) and now - chathold.due_ms(c) / 1000 < RECOVER_SEC:
                again.append(c["id"])
                continue
            if not c.get("child_id"):
                if waiting(c):
                    _log_sent(conn, c)          # 기다리던 글은 보낸 기록이 아직 없다
                _fall(conn, c, "temp_fail", "temp")
            else:
                st = "given" if tracker.sessions_for(conn, int(c["child_id"])) else "unsure"
                tracker.set_session_chat_state(conn, c["id"], st, only_from="temp")
            n += 1
    for cid in again:
        start(conn, cid)
    if n:
        print(f"[tempsec] 띄우는 중으로 남은 글 {n}건을 정리했다(콘솔 재기동)", file=sys.stderr, flush=True)
    return n


def give_waiting(conn, sec, mid):
    """조수 차례에서 기다리는 글(`after`)을 임시 조수에게 → (코드, 응답)(시안 결정 34). 「보내기 취소 시간」 없이 바로 띄운다. 조수 이슈가 아니면 404, 그 글이 없으면 404,
    들고 있는 글이 아니거나 임시 조수 폴백 글이면 409, 셋이 찼으면 409(`full`). 행을 `after → temp` 한 문장으로 바꾸고(그새
    넘어갔으면 409) `start` 로 같은 길이다 — 남은 끝난 뒤 보내기 일은 행이 `after` 가 아니라 아무것도 안 넘긴다."""
    if not secretary_ledger.is_secretary(tracker.get(conn, int(sec))):
        return 404, {"error": f"#{sec} 는 {secretary.NAME} 이슈가 아니다"}
    c = _chat_by_mid(conn, sec, mid)
    if c is None:
        return 404, {"error": NO_CHAT}
    if c["state"] != "after" or (c.get("reason") or "") in sessionchat.TEMP_REASONS:
        return 409, {"error": f"{secretary.NAME} 차례에서 기다리는 글만 {NAME}에게 보낸다", "state": c["state"]}
    if full(conn):
        return 409, {"error": FULL_TEXT, "full": 1}
    if tracker.set_session_chat_state(conn, c["id"], "temp", reason="", due="", only_from="after") != 1:
        return 409, {"error": f"그새 {secretary.NAME}에게 넘어갔다", "state": (_chat(conn, c["id"]) or {}).get("state", "")}
    start(conn, c["id"])
    return 200, {"ok": True, "state": "temp", "mid": c["mid"], "chat_id": c["id"]}


def pass_back(conn, sec, mid, *, stop=None, registry=None):
    """떴는지 모르는 임시 조수(`unsure`)에게 준 글을 조수에게 넘긴다 → (코드, 응답)(시안 결정 33). 자식 이슈를 닫고(세션이 보이면
    끈다 — 등록부를 못 읽으면 503, 못 끄면 502 이고 아무것도 안 바꾼다) 행을 `after/temp_pass` 로 바꿔 조수 차례에 넣는다. 닫힌
    뒤 늦게 뜬 세션은 쓸기(`sweep`)가 끈다. `stop`·`registry` 는 시험이 갈아 끼우는 자리다."""
    stop = stop or sessguard.stop_confirm
    registry = registry or sessguard.registry_rows
    c = _chat_by_mid(conn, sec, mid)
    if c is None:
        return 404, {"error": NO_CHAT}
    if c["state"] != "unsure":
        return 409, {"error": f"떴는지 모르는 {NAME}에게 준 글만 넘긴다", "state": c["state"]}
    child = tracker.get(conn, int(c.get("child_id") or 0))
    if child is not None and child["state"] != "done":
        try:
            rows = registry()
            live = sessguard.live_bound(conn, child["id"], rows)
            pc, away = sessguard.stop_elsewhere(conn, child["id"], rows, live)
        except sessguard.RegistryError as e:
            return 503, {"error": f"세션 상태를 못 읽었다 — {e}. 아무것도 바꾸지 않았다"}
        if away:
            return 409, {"error": f"{away}. 넘기지 않았다", "elsewhere": pc}
        for s in live:
            ok, why = stop(s["bg"])
            if not ok:
                return 502, {"error": f"세션 {s['bg']} 을 끄지 못했다 — {why}. 넘기지 않았다"}
        tracker.add_log(conn, child["id"], f"[절단] 떴는지 몰라 사람이 {secretary.NAME}에게 넘겼다")
        tracker.update(conn, child["id"], state="done", end_kind="절단")
        _drop_decisions(conn, child["id"], f"떴는지 몰라 사람이 {secretary.NAME}에게 넘겼다")
    st = _fall(conn, c, "temp_pass", "unsure")
    if st not in ("after", "failed"):
        return 409, {"error": "그새 바뀌었다", "state": st}
    return 200, {"ok": True, "state": st, "mid": c["mid"]}

"""묻지 않고 정한 것을 뒤집는 길(이슈 #20794, 설계 5) — 문은 `settle.flip` 과 `POST /decisions/<did>/flip` 이다.

원래 결정 행은 고치지 않는다(팀 이슈의 결정은 고칠 수 없다). 「[뒤집음] <제목>」 결정을 새로 만들어 사람 답으로 닫고, 그 답을 할 세션에
전한다. 새 결정을 어디에 두고 누가 받나:

- 「등록만」으로 이미 생긴 이슈가 있으면 그 이슈를 고른 보기대로 바꾼다 — 띄우거나 닫거나, 아직 안 뜬 「위임대기」면 표식만 바꾼다.
- 이슈가 닫혔으면 후속 이슈 하나가 받는다. 같은 이슈에서 또 뒤집으면 열려 있는 그 후속이 받는다.
- 그 밖에는 그 이슈가 받는다 — 산 세션, 없으면 다음 회차. 못 뜨면 까닭을 말한다.

`settled` 줄의 `flip_did` 는 새 결정을 만든 바로 뒤, 전하기 **앞**에 적는다. 전하다 죽거나 져도(`flip_state` 가 `going`·`failed`) 다시
누르면 새 결정 없이 전하기만 다시 한다. 그 밖의 상태면 이미 간 것이라 아무 일도 하지 않는다.

잠금은 둘이고 이 차례로만 쥔다. `lock` 은 결정이 달린 이슈마다 하나로 콘솔 안의 겹친 요청을 줄 세운다. `hold` 는 이미 생긴 이슈마다 하나인
파일 잠금이라 다른 프로세스인 아침 발사(`disposition._launch_marked`)와도 갈린다. 전하는 동안에는 그 안에서 결정마다의 자리(`_GOING`)를 하나 더
쥔다 — 콘솔이 뜰 때 남은 `going` 을 치우는 `recover` 가 보고 건너뛴다."""
import contextlib
import datetime
import fcntl
import json
import os
import re
import sqlite3
import struct
import sys
import threading
import time
import traceback
from typing import NamedTuple

import settle
import tracker
import wdhome
from settle import Refused

TITLE_HEAD = "[뒤집음]"
FOLLOW_SRC = "뒤집은 결정"             # 후속의 출처 글 끝 — 같은 이슈의 다음 뒤집기가 이 글로 그 후속을 찾는다
_AGAIN = ("going", "failed")            # 새 결정까지 만들고 못 전했을 수 있다 — 같은 뒤집기를 다시 누르면 전한다
_LOCKS = {}
_GOING = 1 << 40        # 전하는 중인 결정의 잠금 자리 — 이 수 + 결정 번호. 이슈 번호의 자리(`hold`)와 안 겹친다
WAIT_SEC = 40           # 띄우기 하나가 끝나기를 기다리는 한도 — 발사 명령의 시한(20초)과 그 앞의 점검보다 길게
BUSY = "그 결정으로 만든 이슈를 지금 띄우거나 바꾸고 있어 바꾸지 못했다 — 잠시 뒤 다시 누른다"


def lock(iid):
    """이슈마다 하나 — 겹친 두 번 누르기는 기다렸다 같은 답을 받고, 닫힌 이슈의 결정 둘을 함께 뒤집어도 후속이 하나다. 다시 열기
    (`decisions.handle_reopen`)도 쥔다."""
    return _LOCKS.setdefault(iid, threading.Lock())


@contextlib.contextmanager
def hold(iid):
    """이미 생긴 이슈 `iid` 를 띄우거나 바꾸는 동안 쥔다 → 쥐었나. 뒤집기, 다시 열기, 아침 발사가 함께 쓴다: 띄우는 사이 온 뒤집기는 기다렸다
    뜬 세션을 보고 답하고, 먼저 온 뒤집기는 발사가 다시 읽을 때 보인다. 이슈 번호가 자리(바이트)인 잠금이라(`sessguard._launch_lock` 꼴)
    다른 이슈와 안 얽히고, 쥔 프로세스가 죽으면 풀린다. `WAIT_SEC` 안에 못 쥐면 거짓이다. 번호가 없으면 쥘 것이 없다."""
    if not iid:
        yield True
        return
    with _byte(int(iid), WAIT_SEC) as mine:
        yield mine


@contextlib.contextmanager
def _byte(at, wait):
    """잠금 파일의 바이트 `at` 하나를 쥔다 → `wait` 초 안에 쥐었나."""
    fd, mine = None, False

    def put(kind):
        fcntl.fcntl(fd, wdhome.OFD_SETLK, struct.pack("hhqqi4x", kind, os.SEEK_SET, at, 1, 0))
    try:
        try:
            fd = os.open(f"{tracker.DB_PATH}.settle-flip.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
            end = time.monotonic() + wait
            while not mine:
                try:
                    put(fcntl.F_WRLCK)
                    mine = True
                except (BlockingIOError, PermissionError):
                    if time.monotonic() >= end:
                        break
                    time.sleep(0.1)
        except OSError as e:            # 잠글 수 없으면 바꾸지도 띄우지도 않는다
            print(f"[settleflip] 자리 {at} 을 잠그지 못했다: {e}", file=sys.stderr, flush=True)
        yield mine
    finally:
        if mine:
            put(fcntl.F_UNLCK)          # 닫기만 하면 그새 갈라져 나간 자식이 물려받은 것으로 계속 쥔다
        if fd is not None:
            os.close(fd)


def made_id(conn, did):
    """그 결정이 만든 이슈의 번호(`settled.made_issue`), 없으면 None."""
    r = conn.execute("SELECT made_issue FROM settled WHERE did=? AND q=0", (did,)).fetchone()
    return r["made_issue"] if r else None


class _Ask(NamedTuple):
    """뒤집을 물음 — 보통 결정이거나 승인 묶음 속 갈림길 하나."""
    row: object
    q: int
    title: str
    opts: list
    now: int            # 처음 정한 보기 번호(글이면 0)
    said: str           # 처음 정한 것의 글
    line: object        # `settled` 줄, 없으면 None
    prev: object        # 앞서 뒤집은 결정, 없으면 None

    @property
    def addr(self):
        return f"{self.row['issue_id']}.{self.row['seq']}"


def _find(conn, did):
    import decisions
    row = decisions._moved(conn, did) or tracker.get_decision(conn, did)
    if row is None:
        raise Refused(404, "그런 결정이 없다")
    return row


def _ask(conn, did, q):
    import decisions
    row = _find(conn, did)
    if why := decisions.page_refusal(row):
        raise Refused(409, why)
    if tracker.is_ask(conn, row["issue_id"]):
        raise Refused(409, decisions.ask_refusal(row["issue_id"]))
    line = conn.execute("SELECT * FROM settled WHERE did=? AND q=?", (row["id"], q)).fetchone()
    if line is not None and (why := replaced_why(conn, line)):
        raise Refused(409, why)
    prev = tracker.get_decision(conn, line["flip_did"]) if line and line["flip_did"] else None
    if q:
        bundle = decisions.parse_bundle(row)
        sub = next((s for s in bundle["subs"] if s["n"] == q), None) if bundle else None
        if sub is None:
            raise Refused(404, "그런 물음이 없다")
        if row["state"] != "answered" or line is None or line["mode"] != "settled":
            raise Refused(409, "사람이 답한 물음이라 뒤집을 것이 없다")
        opts = [o["text"] for o in sub["opts"]]
        # 뒤집으면 `pick` 이 덮이니, 카드에서 고른 것은 저장된 묶음 답에서 읽는다
        got = decisions._bundle_match(bundle, decisions.split_answer_tail(row["answer"] or "")[0])
        now = (got[0][bundle["subs"].index(sub)] + 1 if got
               else line["rec"] if prev is not None or line["pick"] is None else line["pick"])
        said = opts[now - 1] if 1 <= now <= len(opts) else row["answer"] or ""
        return _Ask(row, q, sub["label"], opts, now, said, line, prev)
    if row["state"] != "answered" or row["answered_by"] not in tracker.UNPICKED_BY:
        raise Refused(409, "사람이 답했거나 답을 기다리는 결정이라 뒤집을 것이 없다")
    return _Ask(row, 0, row["title"], tracker.decision_options(row), row["answer_opt"] or 0, tracker._answer_label(row), line, prev)


def replaced_why(conn, line):
    """세션이 고쳐 남겨 물러난 줄이면 뒤집지도 다시 열지도 못하는 까닭, 아니면 "" — 옛 알림과 열어 둔 화면이 그 줄을 든다."""
    if not settle.replaced(line):
        return ""
    now = tracker.get_decision(conn, settle.newest(conn, line))
    return "세션이 고쳐 남겨 물러난 줄이다 — " + (f"지금 것은 결정 {now['issue_id']}.{now['seq']} 이다" if now is not None else "지금 것은 지워졌다")


def look(conn, did, q=0):
    """저녁 한 장이 그릴 것 — `flip` 이 볼 물음(`_Ask`)과 그 결정으로 이미 생긴 이슈. 뒤집을 수 없는 결정이면 `(None, None)`."""
    try:
        ask = _ask(conn, did, q)
    except Refused:
        return None, None
    return ask, _made_issue(conn, ask)


def open_follow(conn, iid):
    """닫힌 이슈 `iid` 에서 뒤집은 것을 받는 열린 후속 이슈의 번호, 없으면 None."""
    r = conn.execute("SELECT id FROM issue_task WHERE parent_id=? AND state<>'done' AND src_kind='child' AND src_detail LIKE ?"
                     " ORDER BY id LIMIT 1", (iid, f"%{FOLLOW_SRC}")).fetchone()
    return r["id"] if r else None


def flip(conn, did, *, opt=0, text="", q=0):
    """`settle.flip` 의 몸. 커밋한다."""
    text = text.strip()
    if not opt and not text:
        raise Refused(400, "고른 보기도 글도 없다")
    with lock(_find(conn, did)["issue_id"]):
        ask = _ask(conn, did, q)
        if opt and not 1 <= opt <= len(ask.opts):
            raise Refused(400, f"선택지 범위 밖: {opt}")
        made = _made_issue(conn, ask)
        with hold(made and made["id"]) as mine:
            if not mine:
                return {"state": "failed", "text": BUSY, "href": f"/issues/{made['id']}", "did": None}
            return _flip(conn, ask, made, opt, text)


def _flip(conn, ask, made, opt, text):
    """잠금을 쥔 채 뒤집는다. `made` 는 그 결정으로 이미 생긴 이슈다."""
    import decisions
    # 같은 뒤집기인지는 `pick` 이 아니라 뒤집은 결정의 답으로 본다 — 글 답은 `pick` 이 늘 0 이다
    same = ask.prev is not None and (ask.prev["answer_opt"] or 0, ask.prev["answer"]) == (
        opt, text or decisions._answer_label(ask.prev, opt, text))
    # 생긴 이슈가 보류·보관·동료 담당이라 못 바꾼 것(`wait`)은 저절로 다시 오지 않는다 — 다시 누르면 다시 해 본다
    if same and ask.line["flip_state"] not in (*_AGAIN, *(("wait",) if made else ())):
        state = ask.line["flip_state"]
        made = made if state == "issue" else None
        where = made["id"] if made else ask.prev["issue_id"]
        return {"state": state, "text": f"이미 이렇게 뒤집었다 — 결정 {ask.prev['issue_id']}.{ask.prev['seq']}",
                "href": f"/issues/{where}", "did": ask.prev["id"]}
    if ask.prev is None and not text and opt == ask.now:
        raise Refused(409, "이미 그 보기로 정했다")
    with _byte(_GOING + ask.row["id"], WAIT_SEC):          # 전하는 동안 쥔다 — `recover` 가 도는 것을 남은 것으로 안 본다. 못 쥐어도 전한다
        return _deliver(conn, _claim(conn, ask, same), opt, text, same)


def _deliver(conn, ask, opt, text, same):
    """선점한 뒤집기를 전하고 결과를 적는다."""
    import decisions
    import sessionlist
    run = _Run(conn, ask, opt, text, ask.prev if same else None)
    try:
        state, said = run.go()
    except Exception as e:  # noqa: BLE001 — 어디까지 됐든 줄에 남기고 다시 누를 수 있게 한다
        if conn.in_transaction:
            conn.rollback()
        traceback.print_exc(file=sys.stderr)
        state, said = "failed", f"전하지 못했다({type(e).__name__}) — 다시 누르면 다시 전한다"
    off = _wrap_up(conn, ask, state, run.new is not None)
    said = f"{said}. {off}" if off else said
    decisions._clear_soon()
    sessionlist.drop_list_cache()
    return {"state": state, "text": said, "href": f"/issues/{run.where}", "did": run.new["id"] if run.new is not None else None}


def _wrap_up(conn, ask, state, flipped):
    """전한 결과를 적고 브레이크를 건다 → 글에 덧붙일 것. 져도 던지지 않는다 — 전하기는 이미 끝나, 던지면 간 것이 못 간 것으로 보인다.
    다시 뒤집다 새 결정을 못 만들었으면 줄은 앞서 뒤집은 것이라 안 고친다(`_claim`)."""
    try:
        if flipped or ask.line["flip_state"] == "going":
            with conn:
                conn.execute("UPDATE settled SET flip_state=? WHERE did=? AND q=?", (state, ask.row["id"], ask.q))
        if flipped and ask.line["kind"] in settle.KINDS and ask.line["mode"] == "settled":      # `said` 는 켜고 끄는 종류가 아니다
            return settle.brake(conn, ask.line["kind"])
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[settleflip] 뒤집은 뒤 기록 실패 {ask.row['id']}: {e}", file=sys.stderr, flush=True)
        return "뒤집은 기록은 다 적지 못했다"
    return ""


def recover(conn):
    """콘솔이 뜰 때 한 번(`console._flip_recover`) — 전하는 중에 콘솔이 내려가 `going` 으로 남은 줄을 정리한다 → 고친 줄 수. 새 결정까지
    만든 것은 `failed` 로 바꿔 화면에 「다시 보내기」가 서고, 아직 못 만든 것은 안 뒤집은 것으로 돌린다. 콘솔 프로세스만 한다 — 명령과 미리
    짓기 자식은 도는 콘솔과 같은 DB 를 본다. 콘솔이 하나 더 떠도 도는 뒤집기는 잠금을 쥐고 있어 건너뛴다. 커밋한다."""
    import coord
    if not coord.IN_CONSOLE:
        return 0
    n = 0
    for r in conn.execute("SELECT did, q FROM settled WHERE flip_state='going'").fetchall():
        with _byte(_GOING + r["did"], 0) as mine:
            if mine:
                with conn:
                    n += conn.execute("UPDATE settled SET flip_state=CASE WHEN flip_did IS NULL THEN '' ELSE 'failed' END"
                                      " WHERE did=? AND q=? AND flip_state='going'", (r["did"], r["q"])).rowcount
    return n


def _claim(conn, ask, same):
    """선점 — 줄이 없으면(종류 없이 정한 것, 기본값으로 된 것) 비율에 안 드는 빈 종류로 만든다. 읽은 뒤 바뀌었으면 409. 뒤집은 것을 다른 보기로
    또 뒤집는 것이면 상태를 그대로 두고 새 결정이 설 때 `going` 이 된다(`_decide`) — 그 앞에서 끊기면 앞서 뒤집은 것이 그대로 남아야지,
    `failed` 가 되면 「다시 보내기」가 앞의 답을 또 보내고 새로 고른 것은 말없이 사라진다."""
    row, q = ask.row, ask.q
    was = (ask.line["flip_state"], ask.line["flip_did"]) if ask.line else ("", None)
    with conn:
        conn.execute("INSERT OR IGNORE INTO settled(did, q, issue_id, kind, rec, mode, at) VALUES(?, ?, ?, '', ?, ?, ?)",
                     (row["id"], q, row["issue_id"], ask.now, "settled" if row["answered_by"] == "session-decided" else "asked",
                      row["created"]))
        took = conn.execute("UPDATE settled SET flip_state=? WHERE did=? AND q=? AND flip_state=? AND flip_did IS ?",
                            ("going" if same or ask.prev is None else was[0], row["id"], q, *was)).rowcount
    if not took:
        raise Refused(409, "다른 창이 먼저 뒤집었다 — 새로 고쳐 지금 것을 본다")
    return ask._replace(line=conn.execute("SELECT * FROM settled WHERE did=? AND q=?", (row["id"], q)).fetchone())


def _is_done(row):
    return row["state"] == "done"


class _Run:
    """뒤집기 한 번. `new` 는 뒤집은 결정(아직 없으면 None), `where` 는 사람이 가서 볼 이슈다."""

    def __init__(self, conn, ask, opt, text, new):
        self.conn, self.ask, self.opt, self.text, self.new = conn, ask, opt, text, new
        self.where = ask.row["issue_id"]
        self.said = text or ask.opts[opt - 1]

    def go(self):
        """→ (상태, 사람이 읽을 글)."""
        conn, origin = self.conn, self.ask.row["issue_id"]
        origin_open = not _is_done(tracker.get(conn, origin))
        made = _made_issue(conn, self.ask)
        want = settle._want(self.ask.opts[self.opt - 1]) if self.opt else ""
        if made and not tracker.is_mine(conn, made["id"]):
            # 동료의 이슈다 — 뒤집은 것만 적는다. 글은 그 이슈에 적어 담당자가 읽게 한다
            self._decide(made["id"] if not origin_open or not self.opt and not _is_done(made) else origin, wake=False)
            if want in ("register", "launch"):
                self._note_made(made["id"])
            self.where = made["id"]
            return "wait", f"담당이 다른 사람이라 #{made['id']} 은 띄우거나 닫지 않고 그대로 두었다 — 담당자에게 직접 알려야 한다"
        if made and self.opt and not self.text and not want:
            self._decide(origin if origin_open else made["id"], wake=False)
            tracker.claim_issue_tag(conn, made["id"], tracker.DISPOSE_LAUNCH_TAG)      # 띄우기로 정했던 것을 뒤집었다 — 아침에 안 뜬다
            self.where = made["id"]
            if _running(conn, made["id"]):
                return "wait", f"「{settle.label(self.said)}」 로는 #{made['id']} 을 어떻게 할지 모른다. {_runs(made['id'])}"
            return "wait", f"「{settle.label(self.said)}」 로는 #{made['id']} 을 띄울지 닫을지 몰라 띄우지 않고 그대로 두었다 — 그 이슈에서 정하거나 글로 뒤집는다"
        if made and want in ("register", "launch", "drop"):
            self._decide(origin if origin_open else made["id"], wake=False)
            return self._change(made["id"], want)
        # 글은 생긴 이슈의 세션이 읽는다. 「이 판에서 고친다」만 원래 이슈가 도로 맡는다
        back = made and want == "here" and origin_open
        base = made["id"] if made and not back else origin
        home = base if not _is_done(tracker.get(conn, base)) else self._followup(base)
        self._decide(home)
        if back and not _is_done(made) and (why := self._close(made["id"])):
            return "failed", why
        if made and home == made["id"] and _live(conn, home) is None and _running(conn, home):
            return "failed", f"#{home} 의 세션이 막 뜨고 있어 아직 전하지 못했다 — 잠시 뒤 다시 누르면 전한다"
        if home == base != origin and _held(conn, home):
            self._mark_launch(home)
            return "issue", f"#{home} 이 보류가 풀릴 때 떠서 읽는다"
        state, said = _send(conn, home, self.new["id"])
        if state in ("session", "round") and home != origin:
            return ("followup", f"후속 이슈 #{home} 이 받았다") if home != base else ("issue", f"#{home} 이 받았다")
        return state, said

    # ---- 새 결정 ----

    def _decide(self, home, *, wake=True):
        """`home` 이슈에 「[뒤집음]」 결정을 만들고 사람 답으로 닫아 `settled` 줄에 잇는다. 다시 전하는 것이고 그 결정이 `home` 에 있으면 그대로
        쓴다(전하는 사이 이슈가 닫혔으면 후속에 새로 만든다). `wake` 가 거짓이면 적기만 한다 — 담당 PC 가 띄울 표식을 안 단다."""
        import decisions
        import said
        conn, ask = self.conn, self.ask
        self.where = home
        if self.new is not None and self.new["issue_id"] == home:
            return
        head = f"{ask.addr} 에서 정한 것을 사람이 뒤집었다 — 정한 것: {ask.said}"
        if ask.prev is not None:
            head += f" (앞서 「{tracker._answer_label(ask.prev)}」 쪽으로 뒤집었던 것이다)"
        head += self._first_word(". ")
        rest = "" if ask.q else decisions._strip_head(ask.row)      # 묶음 본문을 실으면 새 결정까지 묶음으로 읽힌다
        # 담당이 남이면 그 PC 의 재개가 답을 받을 때 이 표식을 봐야 띄운다 — 답보다 먼저 보낸다
        flag = (wake and not tracker.is_mine(conn, home) and _live(conn, home) is None
                and tracker.WAIT_DECISION_TAG not in tracker.norm_tags(tracker.get(conn, home)["tags"] or "").split(","))
        if flag:
            tracker.add_issue_tag(conn, home, tracker.WAIT_DECISION_TAG)
        did = None
        try:
            did = tracker.add_decision(conn, home, title=f"{TITLE_HEAD} {ask.title}", body=f"{head}\n{rest}".strip(), options=ask.opts)
            if not decisions._save_answer(conn, tracker.get_decision(conn, did), self.opt or None, self.text, by="user"):
                raise RuntimeError(f"결정 {did} 를 닫지 못했다")
            with conn:
                # 물었던 것(`asked`)의 `pick` 은 두고 `flip_did` 만 적는다 — 말없이 둔 답은 안 세므로 뒤집은 것만 세면 비율이 기운다
                took = conn.execute("UPDATE settled SET flip_did=?, flip_state='going', pick=CASE WHEN mode='settled' THEN ? ELSE pick END,"
                                    " seen_at=CASE WHEN seen_at='' THEN ? ELSE seen_at END WHERE did=? AND q=? AND flip_did IS ?",
                                    (did, self.opt, tracker._now(), ask.row["id"], ask.q, ask.line["flip_did"])).rowcount
                if not took:            # 잠금을 못 쥔 채 겹친 다른 콘솔이 먼저 뒤집었다
                    raise RuntimeError(f"결정 {ask.addr} 를 다른 콘솔이 먼저 뒤집었다")
                if ask.prev is not None:
                    _supersede(conn, ask.prev, did)
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            if did is not None:
                decisions._undo_decision(conn, did)
            if flag:
                tracker.claim_issue_tag(conn, home, tracker.WAIT_DECISION_TAG)
            raise
        self.new = tracker.get_decision(conn, did)
        if home != ask.row["issue_id"]:
            tracker.add_log(conn, ask.row["issue_id"], f"{TITLE_HEAD} {ask.addr} 에서 정한 것을 사람이 뒤집었다 → #{home}")
        if ask.line["kind"] == said.KIND:
            said.note_taker(conn, ask.line, did, home, keep=not self.text and ask.opts[self.opt - 1] != said.AS_SAID)

    def _first_word(self, lead):
        """「시킨 말과 다르게」를 뒤집은 것이면 무엇을 말한 대로 하라는 것인지 — 처음 시킨 말의 대화 번호. 원문은 안 베낀다."""
        import said
        mid = said.first_word(self.conn, self.ask.line) if self.ask.line["kind"] == said.KIND else ""
        return f"{lead}처음 시킨 말은 {mid} 다" if mid else ""

    def _followup(self, iid):
        """닫힌 이슈 `iid` 의 뒤집은 것을 받을 후속 — 열린 것이 있으면 그것, 없으면 원래 물음·정한 것·바꿀 것을 본문에 적어 만든다."""
        import decisions
        import issues
        conn, ask = self.conn, self.ask
        if (kid := open_follow(conn, iid)) is not None:
            return kid
        parent, model = tracker.get(conn, iid), decisions.decision_model(ask.row)
        why = "\n".join(str(model.get(k) or "") for k in ("goal", "pre") if model.get(k))
        opts, gap = "\n".join(f"{n}) {o}" for n, o in enumerate(ask.opts, 1)), "\n\n"
        body = (f"닫힌 이슈 #{iid} 에서 세션이 정한 것을 사람이 뒤집었다. 고른 대로 고친다. 뒤에 더 뒤집은 것은 이 이슈의 "
                f"「{TITLE_HEAD}」 결정에 있다.\n\n## 원래 물음 — 결정 {ask.addr}\n\n{ask.title}\n\n" + (f"{why}\n\n" if why else "")
                + f"{opts}\n\n## 정한 것\n\n{ask.said}\n\n## 바꿀 것\n\n{self.said}{self._first_word(gap)}\n")
        kid = tracker.create(conn, f"{parent['title']} — {FOLLOW_SRC}", body=body, parent_id=iid, size=parent["size"] or "M",
                             tags=issues._strip_wait(parent["tags"]), projects=issues._parent_pids(conn, iid),
                             src=("child", f"#{iid} {FOLLOW_SRC}"))
        if not kid:
            raise RuntimeError(f"#{iid} 의 후속을 만들지 못했다")
        return kid

    # ---- 이미 생긴 이슈 ----

    def _note_made(self, iid):
        """닫기 게이트가 찾는 처리 줄 — 새 결정을 든 이슈에 한 번 적는다."""
        new = self.new
        head = f"{tracker.REGISTER_DONE_TAG} {new['issue_id']}.{new['seq']} → "
        if not any(r["text"].startswith(head) for r in tracker.logs(self.conn, new["issue_id"])):
            tracker.add_log(self.conn, new["issue_id"], f"{head}#{iid}")

    def _mark_launch(self, iid):
        """「위임대기」가 풀리는 아침에 뜨게 한다. 아침 작업은 `made_issue` 가 가리키는 이슈만 띄우므로(`disposition.run_release`) 보통 위임
        처분으로 만든 이슈도 여기서 잇는다."""
        with self.conn:
            self.conn.execute("UPDATE settled SET made_issue=? WHERE did=? AND q=?", (iid, self.ask.row["id"], self.ask.q))
        tracker.add_issue_tag(self.conn, iid, tracker.DISPOSE_LAUNCH_TAG)

    def _change(self, iid, want):
        """「등록만」으로 생긴 이슈를 고른 보기대로 바꾼다."""
        conn = self.conn
        self.where = iid
        row, held, busy = tracker.get(conn, iid), _held(conn, iid), _running(conn, iid)
        if want != "drop":
            self._note_made(iid)
        if want != "launch":
            tracker.claim_issue_tag(conn, iid, tracker.DISPOSE_LAUNCH_TAG)
        if _is_done(row) and (want == "drop" or row["end_kind"] != "절단"):
            return "issue", f"#{iid} 은 이미 닫혀 있어 바꿀 것이 없다"
        if want == "drop":
            why = self._close(iid)
            return ("failed", why) if why else ("issue", f"#{iid} 을 닫았다")
        if busy:
            return ("issue", f"#{iid} 은 이미 돌고 있다") if want == "launch" else (
                "failed", _runs(iid))
        if _is_done(row):
            tracker.update(conn, iid, state="open")
            tracker.add_log(conn, iid, f"{TITLE_HEAD} {self.ask.addr} 를 다시 뒤집어 이슈를 도로 열었다")
            if held:                    # 닫을 때 떨어진 표식 — 없으면 「위임대기」가 풀리기 전에 자동 발사가 띄울 수 있다
                tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
        if want == "launch" and held:
            self._mark_launch(iid)
            return "issue", f"#{iid} 은 보류가 풀릴 때 뜬다"
        if want == "register":
            # 사람이 남기라고 한 것이다 — 「위임대기」인 채 두면 아침 풀기가 띄우지 말라는 표식까지 떼어 보통 재고가 되고, 정리자가 띄울 수 있다
            tracker.claim_issue_tag(conn, iid, tracker.DISPOSE_HOLD_TAG)
            tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
            return "issue", f"#{iid} 을 띄우지 않고 남긴다"
        state, said = _launch(conn, iid)
        return ("issue", f"#{iid} 을 띄웠다") if state == "round" else (state, said)

    def _close(self, iid):
        """생긴 이슈를 절단으로 닫는다 — 못 닫았으면 까닭, 닫았으면 ""."""
        import issues
        if _running(self.conn, iid):
            return f"#{iid} 이 돌고 있어 닫지 않았다 — 그 세션을 끈 뒤 다시 누른다"
        form = {"state": "done", "end": "절단", "withdraw": "1", "fmt": "json", "was": tracker.get(self.conn, iid)["state"],
                "why": f"결정 {self.ask.addr} 를 사람이 뒤집었다 — {self.said}"}
        _code, body, _loc = issues.handle_state(iid, {k: [v] for k, v in form.items()})
        got = json.loads(body)
        return "" if got.get("ok") else f"#{iid} 을 닫지 못했다 — {got.get('said') or '답을 기다리는 등록 물음이 있다'}"


def _supersede(conn, old, new_did):
    """앞서 뒤집은 결정 `old` 도 뒤집혔다고 적는다 — 닫기 게이트와 흐름도가 이 줄을 본다. 종류가 비고 사람이 물음에 답한 꼴(`asked`)이라 어느
    비율에도, 「정한 것」 목록에도 안 든다. 커밋은 부른 쪽 몫이다."""
    conn.execute("INSERT OR REPLACE INTO settled(did, q, issue_id, kind, rec, mode, flip_did, at) VALUES(?, 0, ?, '', ?, 'asked', ?, ?)",
                 (old["id"], old["issue_id"], old["answer_opt"] or 0, new_did, tracker._now()))


def _addrs(conn, row):
    """결정의 지금 주소와 옛 주소들 — 팀으로 올렸거나 서버가 번호를 새로 매겼으면 그 전에 적은 처리 줄은 옛 주소를 든다(글은 안 고친다).
    임시 번호는 이슈마다 1001 부터 되쓴다. 다른 결정도 가졌던 주소는 누구의 줄인지 몰라 뺀다 — 남의 이슈를 닫느니 못 찾는다."""
    out, ids = [(row["issue_id"], row["seq"])], [row["id"]]
    if not tracker._has_table(conn, "migrate_map"):
        return [f"{i}.{s}" for i, s in out]
    for did in ids:
        for r in conn.execute("SELECT old_id, data FROM migrate_map WHERE kind='decision' AND new_id=? ORDER BY old_id", (did,)):
            if r["old_id"] in ids:
                continue
            ids.append(r["old_id"])
            old = tracker.get_decision(conn, r["old_id"])
            if old is not None:
                out.append((old["issue_id"], old["seq"]))
                continue
            try:                        # 임시 번호는 행이 없고 대응표가 옛 주소를 든다(`teampush.renumber_decision`)
                was = json.loads(r["data"] or "{}")
                out.append((int(was["issue_id"]), int(was["seq_old"])))
            except (ValueError, TypeError, KeyError):
                pass
    had = {}            # 주소 → 그 주소를 가졌거나 가진 결정들
    for r in conn.execute("SELECT new_id, data FROM migrate_map WHERE kind='decision' AND data<>''"):
        try:
            was = json.loads(r["data"])
            had.setdefault((int(was["issue_id"]), int(was["seq_old"])), set()).add(r["new_id"])
        except (ValueError, TypeError, KeyError):
            pass
    for at in out:
        had.setdefault(at, set()).update(r["id"] for r in conn.execute("SELECT id FROM issue_decision WHERE issue_id=? AND seq=?", at))
    return [f"{i}.{s}" for i, s in out if had[i, s] <= set(ids)]


def _made_issue(conn, ask):
    """그 결정으로 생긴 이슈 행, 없으면 None. 위임 처분이 남긴 처리 줄은 꼬리 「(위임 처분)」이 있는 것만 믿는다 — 없는 줄은 이미 있던 남의
    이슈를 가리킬 수 있어 닫으면 안 된다. 올라간 이슈의 줄은 옛 주소로도 찾는다."""
    if ask.q:
        return None
    n = ask.line["made_issue"] if ask.line else None
    if not n:
        if not (addrs := _addrs(conn, ask.row)):
            return None
        mark = re.compile(rf"{re.escape(tracker.REGISTER_DONE_TAG)} (?:{'|'.join(map(re.escape, addrs))}) → #(\d{{1,9}}) \(위임 처분\)$")
        iids = dict.fromkeys(int(a.partition(".")[0]) for a in addrs)
        m = next(filter(None, (mark.match(r["text"]) for i in iids for r in tracker.logs(conn, i))), None)
        if m is None:
            return None
        import decisions
        n = decisions._moved_issue(conn, int(m[1])) or int(m[1])
    return tracker.get(conn, n)


def _held(conn, iid):
    import disposition
    return disposition.is_held(tracker.get(conn, iid))


# ---- 전하기 ----------------------------------------------------------------------

def _live(conn, iid):
    import batch
    return batch._decision_live_session(conn, iid)


def _running(conn, iid):
    """그 이슈의 세션이 도나 — 방금 띄워 산 목록에 아직 안 보이는 것도 돈다고 본다."""
    import sessguard
    if _live(conn, iid) is not None:
        return True
    since = datetime.datetime.fromisoformat(tracker._now()[:19]) - datetime.timedelta(seconds=sessguard.SEEN_SEC)
    return conn.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND origin='launch' AND bg_id<>'' AND created>=?",
                        (iid, since.strftime("%Y-%m-%dT%H:%M:%S"))).fetchone() is not None


def _runs(iid):
    return f"#{iid} 은 이미 돌고 있다 — 멈추려면 그 이슈에서 세션을 끈다"


def _launch(conn, iid):
    """세션을 하나 띄운다 → (상태, 글). 사람의 답이 방아쇠다."""
    import batch
    import issues
    import launchgate
    line = issues._auto_launch(conn, iid, batch._decision_resume_opts(conn, iid)[0], why="사람이 정한 것을 뒤집었다", by="answer")
    if line.startswith("launched"):
        return "round", f"#{iid} 의 세션을 띄웠다"
    held = launchgate.held_why(line)
    return ("wait", held) if held is not None else ("failed", f"#{iid} 을 띄우지 못했다 — {line}")


def waits(conn, iid):
    """산 세션이 없는 열린 이슈 `iid` 에 전해도 새 회차가 안 뜨는 까닭 한 줄, 뜨면 "" — 화면이 누르기 전에 말한다. `_send` 가 가는 길의 판정
    차례다: 한 번도 안 뜬 이슈는 곧바로 띄우니 발사 문만 보고, 나머지는 재개(`batch.resume_on_decision`)가 먼저 보는 기다림도 본다."""
    import batch
    import coord
    import issues
    import launchgate
    import repos
    import secretary_ledger
    row, opts = tracker.get(conn, iid), batch._decision_resume_opts(conn, iid)[0]
    again = opts or conn.execute("SELECT 1 FROM issue_session WHERE issue_id=?", (iid,)).fetchone() is not None
    if again:
        if tracker.unanswered_decisions(conn, iid) and not secretary_ledger.is_secretary(row):
            return "답을 기다리는 결정이 있다"
        if repos.kept_card(conn, iid) is not None:
            return "저장소를 고르지 않았다"
        kind = issues._wait_kind(row["tags"])
        if kind == "push":
            return "push 를 기다린다"
        if kind == "merge" and not issues.self_merge_landed(conn, iid) and (issues.self_merge_waiting(conn, iid) or (
                row["parent_id"] and not issues._merge_already_landed(conn, row["parent_id"]))):
            return "머지를 기다린다"
    if why := launchgate.block(conn, row, by="answer"):
        return why
    return "관제소가 띄운 적이 없다" if again and not opts and not coord.is_coord(row) else ""


def _told(conn, iid):
    """산 세션에 답을 넣은 재개 줄의 수 — 다른 결정이 열려 있으면 재개는 세션에 넣고도 「대기」를 돌려줘 이 수로 가른다."""
    return sum(1 for r in tracker.logs(conn, iid) if r["text"].startswith("[결정 재개] 답을") and "넣지 못했다" not in r["text"])


def _send(conn, iid, did):
    """열린 이슈 `iid` 에 뒤집은 결정을 전한다 → (상태, 글) — 결정 답과 같은 길(`batch.resume_on_decision`)이다.

    산 세션이 있으면 표식 없이 부른다 — 달면 다른 결정을 기다리는 이슈로 보인다. 못 넣었거나(보고 넣는 사이 죽었다) 산 세션이 없으면
    `wait:decision` 을 달고 부른다. 표식이 있어야 다음 회차가 뜬다."""
    import batch
    told, st, line = _told(conn, iid), "", ""

    def resume():
        return batch.resume_on_decision(conn, iid, by="user", source="answer", dids=[did])
    mine = tracker.is_mine(conn, iid)
    if not mine or _live(conn, iid) is not None:
        st, line = resume()
    if st in ("", "undelivered"):
        if not mine:
            return ("wait", "담당이 다른 사람이라 담당자의 관제소가 이어 간다") if not st else ("failed", _plain(line))
        if not batch._decision_resume_opts(conn, iid)[0] and not conn.execute(
                "SELECT 1 FROM issue_session WHERE issue_id=?", (iid,)).fetchone():
            return _launch(conn, iid)           # 한 번도 안 뜬 이슈 — 재개는 물려받을 발사 옵션이 없으면 접는다
        tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
        st, line = resume()
    if st in ("delivered", "held", "waking") or st == "waiting" and _told(conn, iid) > told:
        return "session", f"#{iid} 의 세션에 전했다"
    if st in ("launched", "raced"):
        return "round", f"#{iid} 의 다음 회차가 받는다"
    if _is_done(tracker.get(conn, iid)):
        return "failed", "전하는 사이 이슈가 닫혔다 — 다시 누르면 후속 이슈가 받는다"
    return "failed" if st in ("", "failed") else "wait", _plain(line) or "전하지 못했다 — 다시 누르면 다시 전한다"


def _plain(line):
    """재개 로그 줄에서 `[…]` 머리를 뗀 글."""
    return re.sub(r"^\[[^\]]*\]\s*", "", line)


# ---- 다시 열기 -------------------------------------------------------------------

def kept_from_session(conn, did):
    """지금 부른 것이 세션이고 사람이 그 결정(묶음이면 그 안의 물음)을 뒤집었나 — 다시 열면 `reopened` 가 뒤집은 것을 지운다."""
    import disposition
    return disposition.from_session() and any(not settle.replaced(r) for r in conn.execute(
        "SELECT kind, mode, flip_did FROM settled WHERE did=? AND flip_did IS NOT NULL", (did,)))


def reopened(conn, did):
    """다시 연 결정(「다시 묻게 하기」)을 기록에 적는다. 사람이 정한 것을 다시 열면 뒤집은 것으로 센다(`pick=0`, 새 답이 오면 그 답으로
    바뀐다). 물었던 것과 세션이 연 것은 고른 보기만 잊는다. 승인 묶음의 갈림길은 답하기 전으로 돌아간다. 세션이 고쳐 남겨 물러난 줄은
    안 건드린다 — 이은 결정까지 물러난다. 커밋한다."""
    import disposition
    line = conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone()
    if line is not None and settle.replaced(line):
        return
    counts = line is not None and line["mode"] == "settled" and not disposition.from_session()
    old = tracker.get_decision(conn, line["flip_did"]) if line is not None and line["flip_did"] else None
    with conn:
        conn.execute("UPDATE settled SET pick=NULL, flip_did=NULL, flip_state='' WHERE did=?", (did,))
        conn.execute("UPDATE settled SET mode='asked', seen_at='' WHERE did=? AND q>0", (did,))
        if counts:
            conn.execute("UPDATE settled SET pick=0, seen_at=CASE WHEN seen_at='' THEN ? ELSE seen_at END WHERE did=? AND q=0",
                         (tracker._now(), did))
        if old is not None:             # 뒤집은 결정은 물러난다 — 다시 연 결정의 새 답이 이긴다
            _supersede(conn, old, did)
    if line is not None and line["made_issue"]:       # 다시 묻는 동안 옛 답으로 뜨지 않게
        tracker.claim_issue_tag(conn, line["made_issue"], tracker.DISPOSE_LAUNCH_TAG)
    if counts and line["kind"] in settle.KINDS:
        settle.brake(conn, line["kind"])

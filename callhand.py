"""통화에서 맡긴 말을 세션에 넘긴다(이슈 #20871, 설계 4.4·4.5). 화면의 보내기와 같은 길(`sessionchat.send`)이다 — 산 세션이면 끼워 넣고,
끝났으면 깨우고, 없으면 새 회차다. 요청이 아니라 콘솔 프로세스의 통화 스레드에서 부르므로 연결과 세션 목록을 스스로 마련한다
(`chatsched.live_deps`). 통화 머리와 들린 말은 `sessionchat` 이 본문을 지을 때 붙인다. 그때 어느 줄이 이 글인지 알아야 하므로 글 번호를
여기서 먼저 짓고 보내기 전에 기록에 적는다(`calllog.bind`)."""
import collections
import sqlite3
import sys
import traceback

import calllog
import chatsched
import sentact
import sessionchat
import tracker

VIA = "call"
LIMIT_WHY = "계정 한도라 지금은 못 보내고 예약으로 두었다"
# 앞 글을 어떻게 하나 — `swap` 은 대신 줄이 가리킬 글, `again` 은 다시 보내는 셈이 되는 못 간 글의 행 번호, `why` 는 못 대신하는 까닭
_Old = collections.namedtuple("_Old", "swap again why", defaults=("", None, ""))


def send(iid, text, *, lines=(), swap=""):
    """→ `{"state", "mid", "why"}`. `state` 는 보내기의 상태 낱말(sent·waking·held·after·sched)이거나 `failed` 다. 예외를 올리지
    않는다 — 통화 스레드는 「전달 안 됨」을 말해야 한다. `hold` 는 0 이다: 취소할 시간은 통화 방이 이미 셌다.

    `text` 는 화면에 보인 뜻이고(사람이 고쳐 적었으면 그 글) 말풍선에 서는 글이다. `lines` 는 이 글이 되는 말의 기록 줄 번호로, 그 말이
    참고로 뒤에 붙는다. `swap` 은 이 글이 대신할 앞 글의 `mid` 다. 안 줘도 `lines` 가 이미 어떤 글이 됐으면 그 글을 대신한다. 앞 글이 아직
    세션에 안 갔으면 거두고, 못 간 글이면 그 글의 다시 보내기가 된다."""
    try:
        return _send(int(iid), text, [int(i) for i in lines], swap or "")
    except Exception as e:  # noqa: BLE001
        print(f"[call] #{iid} 맡긴 말을 못 넘겼다 — {type(e).__name__}", file=sys.stderr, flush=True)
        traceback.print_tb(e.__traceback__)          # 예외 글에는 오간 말이 들 수 있어 자리만 남긴다
        return {"state": "failed", "mid": "", "why": f"보내지 못했다: {type(e).__name__}"}


def _quiet(conn, iid, what, do, *args, **kw):
    """기록 쓰기 하나 — 잠겨도 보내기를 막지 않는다."""
    try:
        return do(conn, *args, **kw)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        print(f"[call] #{iid} {what} — {type(e).__name__}", file=sys.stderr, flush=True)


def _find(conn, iid, mid):
    marks, ids = sentact._talk(conn, iid)
    r = conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id IN ({marks}) AND mid=? ORDER BY id DESC LIMIT 1", (*ids, mid)).fetchone()
    return dict(r) if r is not None else None


def _give_way(conn, iid, mid, d):
    """대신할 앞 글 `mid` 를 치운다 → `_Old`. 아직 안 간 글은 거둬야 둘 다 가지 않는다. 거둔 글이 또 다른 글을 대신하던 것이면 이 글이 그 글을
    이어받는다. 거둔 글의 머리에 실렸던 통화 줄은 이 글에 다시 싣는다."""
    row = _find(conn, iid, mid)
    if row is None:
        return _Old()
    row = tracker.session_chat_row(conn, row["issue_id"], tracker.session_chat_resent(conn, row["issue_id"], row["id"])) or row
    before = (sentact._swapped(conn, row)[1] or {}).get("mid") or ""
    if row["state"] in tracker.CHAT_DRAFT_STATES:            # 계정 한도로 미뤄 둔 글
        if tracker.delete_pre_chat(conn, row["issue_id"], row["id"]) == 1:
            sentact.unswap(conn, row)
            row["state"] = "withdrawn"
        else:
            row = tracker.session_chat_row(conn, row["issue_id"], row["id"]) or {**row, "state": "withdrawn"}
    if row["state"] == "withdrawn" or sentact._cancel(conn, row, d)[0]:
        _quiet(conn, iid, "거둔 글의 통화 줄을 못 풀었다", calllog.uncarry, row["mid"], head=True)
        return _Old(before)
    row = tracker.session_chat_row(conn, row["issue_id"], row["id"]) or row
    if sentact._dead(row):
        return _Old(before, row["id"] if row["issue_id"] == iid else None)
    if row["state"] not in ("sent", "waking", "failed"):
        return _Old(why=sentact.RELAYING if row["state"] == "held" else sentact.CHANGED)
    return _Old(row["mid"])


def _undo(conn, mid, was):
    """행도 못 남기고 거절된 글 — 실었던 줄을 풀고, 앞서 다른 글이던 줄은 그 글로 돌려놓는다."""
    if conn.execute("SELECT 1 FROM issue_session_chat WHERE mid=?", (mid,)).fetchone() is not None:
        return
    calllog.uncarry(conn, mid)
    for old in set(was.values()):
        calllog.bind(conn, [i for i, m in was.items() if m == old], old)


def _send(iid, text, lines, swap):
    d = chatsched.live_deps()
    conn = tracker.connect()
    try:
        sid, _why = chatsched.pick_sid(conn, iid, "", agents=d.agents, registry=d.registry)      # 없으면 "" — 새 회차가 받는다
        was = calllog.bound(conn, lines) if lines else {}
        prior = was[max(was)] if was else ""
        old = _give_way(conn, iid, swap or prior, d) if swap or prior else _Old()
        if old.why:
            return {"state": "failed", "mid": prior, "why": old.why}
        mid, gone = sessionchat.new_mid(), False
        _quiet(conn, iid, "맡긴 말이 어느 글인지 못 적었다", calllog.bind, lines, mid)
        try:
            fields = {"sid": [sid], "text": [text], **({"swap": [old.swap]} if old.swap else {})}
            code, obj = sessionchat.send(conn, iid, fields, [], agents=d.agents, agents_err=d.agents_err,
                                         agents_all=d.agents_all, resume=d.resume, lookup=d.lookup, post=d.post,
                                         sock_exists=d.sock_exists, guard=d.guard, hold_on_limit=True, hold=0.0, via=VIA, mid=mid,
                                         resend_of=old.again)
            gone = code == 200 or bool(obj.get("mid"))          # 글은 갔는데 행만 못 남긴 답도 `mid` 를 준다
        finally:
            if not gone:
                _quiet(conn, iid, "안 간 글의 통화 줄을 못 돌려놓았다", _undo, mid, was)
        if code != 200:
            return {"state": "failed", "mid": obj.get("mid") or prior, "why": obj.get("error") or f"보내지 못했다(HTTP {code})"}
        mid = obj.get("mid") or ""
        if obj.get("chat_id"):
            row = tracker.session_chat_row(conn, iid, obj["chat_id"]) or {}
            mid = mid or row.get("mid") or ""
            if row.get("via") == "":
                # 예약으로 둔 글 같은 곁길은 `via` 를 안 적는다 — 나중에 넘길 때도 통화 머리가 붙게 여기서 적는다. 글은 벌써 받아졌으니
                # 여기서 기록이 잠겨도 못 전한 것이 아니다. 그렇게 말하면 사람이 같은 말을 또 시킨다
                try:
                    conn.execute("UPDATE issue_session_chat SET via=? WHERE id=? AND via=''", (VIA, obj["chat_id"]))
                    conn.commit()
                except sqlite3.Error as e:
                    print(f"[call] #{iid} 맡긴 글의 출처를 못 적었다 — {type(e).__name__}", file=sys.stderr, flush=True)
        why = obj.get("stop_note") or (LIMIT_WHY if obj.get("state") == "sched" else "")
        return {"state": obj.get("state") or "sent", "mid": mid, "why": why}
    finally:
        conn.close()

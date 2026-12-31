"""통화에서 맡긴 말을 세션에 넘긴다(이슈 #20871, 설계 4.5). 화면의 보내기와 같은 길(`sessionchat.send`)이다 — 산 세션이면 끼워 넣고,
끝났으면 깨우고, 없으면 새 회차다. 요청이 아니라 콘솔 프로세스의 통화 스레드에서 부르므로 연결과 세션 목록을 스스로 마련한다
(`chatsched.live_deps`). 통화 머리와 함께 싣는 통화 줄은 `sessionchat` 이 본문을 지을 때 붙인다."""
import sqlite3
import sys
import traceback

import chatsched
import sessionchat
import tracker

VIA = "call"
LIMIT_WHY = "계정 한도라 지금은 못 보내고 예약으로 두었다"


def send(iid, text):
    """→ `{"state", "mid", "why"}`. `state` 는 보내기의 상태 낱말(sent·waking·held·after·sched)이거나 `failed` 다. 예외를 올리지
    않는다 — 통화 스레드는 「전달 안 됨」을 말해야 한다. `hold` 는 0 이다: 취소할 시간은 통화 방이 이미 셌다."""
    try:
        return _send(int(iid), text)
    except Exception as e:  # noqa: BLE001
        print(f"[call] #{iid} 맡긴 말을 못 넘겼다 — {type(e).__name__}", file=sys.stderr, flush=True)
        traceback.print_tb(e.__traceback__)          # 예외 글에는 오간 말이 들 수 있어 자리만 남긴다
        return {"state": "failed", "mid": "", "why": f"보내지 못했다: {type(e).__name__}"}


def _send(iid, text):
    d = chatsched.live_deps()
    conn = tracker.connect()
    try:
        sid, _why = chatsched.pick_sid(conn, iid, "", agents=d.agents, registry=d.registry)      # 없으면 "" — 새 회차가 받는다
        code, obj = sessionchat.send(conn, iid, {"sid": [sid], "text": [text]}, [], agents=d.agents, agents_err=d.agents_err,
                                     agents_all=d.agents_all, resume=d.resume, lookup=d.lookup, post=d.post,
                                     sock_exists=d.sock_exists, guard=d.guard, hold_on_limit=True, hold=0.0, via=VIA)
        if code != 200:
            return {"state": "failed", "mid": obj.get("mid") or "", "why": obj.get("error") or f"보내지 못했다(HTTP {code})"}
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

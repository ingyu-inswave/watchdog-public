"""사람이 카드에서 승인한 녹음과 통화만 지운다(이슈 #20838) — `bin/thoughts --delete <이슈>.<순번>` 이 부른다.

카드는 핵심(`launchmode`)이 짓고 승인도 거기 적힌다. 핵심은 이 플러그인을 못 부르니 카드에 적을 것은 제공자 `thoughts`(`Door`)로 내준다.
녹음의 글은 어디에도 싣지 않는다."""
import sqlite3
import threading

import apprec
import launchmode
import recdoor
import thoughts
import tracker

_LOCK = threading.Lock()        # 같은 승인으로 두 번 부르면 뒤의 것이 다 쓴 승인을 본다


def _card(rid):
    # 받은 자리를 먼저 읽는다 — 거꾸로면 그 사이 글이 된 것이 어느 쪽에도 없다.
    rec, meta = apprec.load(rid), thoughts.load_meta(rid)
    if meta is not None:
        return {"id": rid, "at": meta["at"], "getting": False, **({"call": True} if thoughts.is_call(meta) else {})}
    if rec is None or rec["kind"] != apprec.QUICK or rec["state"] == "done":
        return None
    return {"id": rid, "at": thoughts.at_secs(rec), "getting": rec["state"] == "receiving"}


class Door:
    """제공자 `thoughts` — 계약은 `plugin_registry.PROVIDER_SLOTS`."""

    @staticmethod
    def cards(ids):
        return [c for c in map(_card, ids) if c]


def _plain(code, text):
    return code, text, "text/plain; charset=utf-8"


def post_drop(path, form, token=""):
    """POST /thoughts/drop — `decision`(`<이슈>.<순번>`)이 승인받은 녹음을 지우고 그 승인을 쓴다. 지울 id 는 카드에 적힌 것이고 요청에서 받지
    않는다. 도중에 깨지면 승인을 남긴다 — 다시 부르면 남은 것을 마저 지운다."""
    try:
        conn = tracker.connect()
        try:
            with _LOCK:
                card, why = launchmode.thoughts_card(conn, (form.get("decision") or [""])[0])
                if card is None:
                    return _plain(409, f"지우지 않았다 — {why}")
                return _drop(conn, card)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _plain(500, f"관제소의 기록을 읽거나 쓰지 못했다({e.__class__.__name__}) — 다시 부르면 남은 것을 마저 지운다")


def _drop(conn, card):
    ids, inbox, n, calls = card["branch"].split(","), recdoor.inbox_dir(), 0, 0
    for k, rid in enumerate(ids):
        try:
            call = thoughts.is_call(thoughts.load_meta(rid) or {})
            if thoughts.delete(rid, inbox):
                n, calls = n + 1, calls + call
        except OSError as e:
            return _plain(500, launchmode.thoughts_stopped(conn, card, n, len(ids) - k, e.strerror or e.__class__.__name__, calls))
    return _plain(200, launchmode.spend_thoughts(conn, card, n, len(ids) - n, calls))

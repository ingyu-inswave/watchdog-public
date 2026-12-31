"""통화 기록(이슈 #20871) — 표 `issue_call`·`issue_call_line` 을 읽고 쓰는 곳은 여기 하나다(설계서 4.7).

- 표가 플러그인(`plugins/call`)이 아니라 핵심(`tracker.SCHEMA`)에 있는 까닭: 대화 흐름과 세션에 넘기는 글이 핵심이라, 플러그인을 꺼도 지난 통화는 읽힌다.
- 오간 말의 글만 든다. 소리는 어디에도 쓰지 않는다. 이 PC 에만 두고 팀 서버로 보내지 않는다.
- 이슈를 팀으로 올려 번호가 바뀌어도 행은 옮기지 않는다. 읽는 쪽이 `tracker.talk_ids` 로 올리기 전후 번호를 합친다. 지우기는 `tracker.delete` 가 한다.
- 줄의 `heard` 는 끼어들기로 끊긴 대답에서 들은 글자 수다(빈 값 NULL = 끊긴 적 없음, 0 = 하나도 못 들음). `hand` 는 세션에 맡기는 말의 자리다
  (빈 값이면 맡기는 말이 아니다. `undecided` 는 맡길 말인지 아직 모르는 줄이고, 그 말을 되짚는 통화 담당의 줄도 제 글이 갈 때까지 그렇다). `mid` 는 그 줄이 실려 간 보낸 글의 번호다(빈 값이면 아직 안 실렸다).
- `updated` 만 초 아래까지 적는다 — 흐름이 다시 그릴지를 `stamp` 로 가리는데, 맡기기의 자리는 한 초 안에 두 번 바뀔 수 있다.
"""
from datetime import datetime

import defaults
import tracker

# 통화 하나가 읽는 설정. 끝의 둘은 음성 대화의 들려주기 빠르기와 보내기 취소 시간을 함께 쓰는 것이다(설계서 5절)
SETTING_KEYS = ("call.model", "call.voice", "call.pause", "call.barge", "call.result", "call.idle", "call.name", "call.miss",
                "talk.voice_rate", "talk.hold_s")

SPEAKERS = ("me", "call")                           # 사람, 통화 담당
UNDECIDED = "undecided"                             # 맡길 말인지 통화 방이 아직 못 정했다. 적는 순간부터 이 값이고, 정해지면 바뀐다
HANDS = (UNDECIDED, "hold", "sent", "dropped", "failed")       # 맡기기: 정하는 중, 취소할 시간 중, 넘김, 거둠, 못 넘김
CARRY_MAX = 40                                      # 보낸 글에 함께 싣는 통화 줄은 최근 이만큼까지
# 정하는 중인 말은 거둘 수도 있어 먼저 못 가고, 기다리는 말은 제 때에 스스로 나가고, 거둔 말은 세션에 가면 안 된다
_HAND_WAITS = (UNDECIDED, "hold", "dropped")


def _stamp():
    return datetime.now().isoformat(timespec="microseconds")


def _talk(conn, iid):
    """(`IN` 자리표, 번호들) — 팀으로 올리기 전후를 한 대화로 읽는다."""
    ids = tracker.talk_ids(conn, iid)
    return ",".join("?" * len(ids)), ids


def settings(conn, who):
    """`{키: 값}` — 건 사람의 통화 설정. 값은 설정 화면의 글 그대로이고 이름만 빈칸을 고른다."""
    got = {key: defaults.get(conn, key, who) for key in SETTING_KEYS}
    got["call.name"] = clean_name(got["call.name"])
    return got


def clean_name(text):
    """통화 담당의 이름 — 앞뒤 빈칸을 떼고 사이의 빈칸은 하나로. 빈칸뿐이면 이름이 없는 것이다."""
    return " ".join((text or "").split())


def open_call(conn, iid, who, device):
    cur = conn.execute("INSERT INTO issue_call(issue_id, who, device, started, updated) VALUES(?,?,?,?,?)",
                       (int(iid), who, device, tracker._now(), _stamp()))
    conn.commit()
    return cur.lastrowid


def close_call(conn, call_id, why):
    """끝낸다. 말이 한 줄도 없던 통화(걸다가 그만둔 것)는 남기지 않는다. 이미 끝난 통화의 까닭은 덮지 않는다.
    끝난 통화의 사람 말은 더 정할 것이 없다 — 방이 못 풀고 남긴 줄(기록이 잠겼을 때)도 여기서 풀어, 다음 글에 실리게 한다."""
    conn.execute("UPDATE issue_call_line SET hand='', updated=? WHERE call_id=? AND who='me' AND hand=?", (_stamp(), call_id, UNDECIDED))
    conn.execute("DELETE FROM issue_call WHERE id=? AND NOT EXISTS (SELECT 1 FROM issue_call_line WHERE call_id=?)",
                 (call_id, call_id))
    conn.execute("UPDATE issue_call SET ended=?, why=?, updated=? WHERE id=? AND ended=''",
                 (tracker._now(), why, _stamp(), call_id))
    conn.commit()


def add_line(conn, call_id, who, text, hand=""):
    """줄 번호. 없는 통화(그새 이슈를 지웠거나 빈 채 닫았다)면 적지 않고 0 이다 — 주인 없는 말을 남기지 않는다."""
    if who not in SPEAKERS:
        raise ValueError(f"who 는 {SPEAKERS} 중 하나다: {who!r}")
    _hand_ok(hand)
    cur = conn.execute("INSERT INTO issue_call_line(call_id, who, text, hand, at, updated)"
                       " SELECT id, ?, ?, ?, ?, ? FROM issue_call WHERE id=?", (who, text, hand, tracker._now(), _stamp(), call_id))
    conn.commit()
    return cur.lastrowid if cur.rowcount else 0


def _hand_ok(hand):
    if hand and hand not in HANDS:
        raise ValueError(f"hand 는 빈 값이거나 {HANDS} 중 하나다: {hand!r}")


def set_line(conn, line_id, *, text=None, heard=None, hand=None, mid=None):
    """준 칸만 바꾼다. `hand=""` 는 맡기는 말이 아니라고 정한 것이다."""
    _hand_ok(hand)
    cells = {k: v for k, v in (("text", text), ("heard", heard), ("hand", hand), ("mid", mid)) if v is not None}
    if not cells:
        return
    cells["updated"] = _stamp()
    conn.execute(f"UPDATE issue_call_line SET {', '.join(f'{k}=?' for k in cells)} WHERE id=?", (*cells.values(), line_id))
    conn.commit()


def calls(conn, iid):
    """그 대화의 통화들, 오래된 것부터. 통화마다 `lines`(말한 차례)를 단다."""
    marks, ids = _talk(conn, iid)
    out = {r["id"]: dict(r, lines=[]) for r in conn.execute(
        f"SELECT id, issue_id, started, ended, why, device FROM issue_call WHERE issue_id IN ({marks}) ORDER BY id", ids)}
    for r in conn.execute(f"SELECT l.* FROM issue_call_line l JOIN issue_call c ON c.id=l.call_id"
                          f" WHERE c.issue_id IN ({marks}) ORDER BY l.id", ids):
        if r["call_id"] in out:        # 두 읽기 사이에 선 통화의 줄은 다음에 읽는다
            out[r["call_id"]]["lines"].append(dict(r))
    return list(out.values())


def stamp(conn, iid, ids=None):
    """(통화 수, 줄 수, 가장 큰 updated) — 통화 기록이 바뀌었나를 싸게 가린다. `ids` 는 부른 쪽이 이미 아는 `tracker.talk_ids` 다 —
    흐름 도장은 0.2초마다 다시 재니 번호를 또 묻지 않게 준다."""
    marks, ids = _talk(conn, iid) if ids is None else (",".join("?" * len(ids)), ids)
    row = conn.execute(f"SELECT COUNT(DISTINCT c.id), COUNT(l.id), MAX(MAX(c.updated, COALESCE(l.updated, '')))"
                       f" FROM issue_call c LEFT JOIN issue_call_line l ON l.call_id=c.id WHERE c.issue_id IN ({marks})",
                       ids).fetchone()
    return (row[0], row[1], row[2] or "")


def carry(conn, iid, mid):
    """아직 안 실린 줄에 `mid` 를 적고 그 줄들을 돌려준다. 최근 `CARRY_MAX` 줄 안에서만 — 그보다 옛 줄은 뒤늦게 싣지 않는다.
    한 문장(`UPDATE … RETURNING`)이라 보내기 둘이 겹쳐도 한 줄은 한 글에만 실린다."""
    if not mid:
        return []
    marks, ids = _talk(conn, iid)
    rows = conn.execute(
        f"UPDATE issue_call_line SET mid=?, updated=? WHERE mid='' AND hand NOT IN ({','.join('?' * len(_HAND_WAITS))})"
        f" AND id IN (SELECT l.id FROM issue_call_line l JOIN issue_call c ON c.id=l.call_id WHERE c.issue_id IN ({marks})"
        " ORDER BY l.id DESC LIMIT ?) RETURNING *", (mid, _stamp(), *_HAND_WAITS, *ids, CARRY_MAX)).fetchall()
    conn.commit()
    return sorted((dict(r) for r in rows), key=lambda r: r["id"])


def uncarry(conn, mid):
    """그 글이 끝내 안 갔고 다시 보낼 행도 없다 — 실었던 줄을 도로 풀어 다음 글에 싣는다."""
    if mid:
        conn.execute("UPDATE issue_call_line SET mid='', updated=? WHERE mid=?", (_stamp(), mid))
        conn.commit()


def carried(conn, mid):
    """그 글에 실린 줄, 말한 차례."""
    if not mid:
        return []
    return [dict(r) for r in conn.execute("SELECT * FROM issue_call_line WHERE mid=? ORDER BY id", (mid,))]


def sweep(conn):
    """콘솔이 다시 뜬 뒤 한 번. 열린 통화를 `restart` 로 닫고, 기다리던 맡기기는 시계가 사라졌으니 못 넘김으로 둔다(이미 끝난 통화의 것도).
    정하는 중이던 말은 맡긴 적이 없으니 보통 말로 풀어 다음 글에 실리게 한다. 닫은 통화 수를 낸다."""
    conn.execute("UPDATE issue_call_line SET hand='', updated=? WHERE hand=?", (_stamp(), UNDECIDED))
    conn.execute("UPDATE issue_call_line SET hand='failed', updated=? WHERE hand='hold'", (_stamp(),))
    opened = [r[0] for r in conn.execute("SELECT id FROM issue_call WHERE ended=''")]
    for call_id in opened:
        close_call(conn, call_id, "restart")
    conn.commit()
    return len(opened)

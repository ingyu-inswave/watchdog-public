"""통화 기록(이슈 #20871) — 표 `issue_call`·`issue_call_line` 을 읽고 쓰는 곳은 여기 하나다(설계서 4.7).

- 표가 플러그인(`plugins/call`)이 아니라 핵심(`tracker.SCHEMA`)에 있는 까닭: 대화 흐름과 세션에 넘기는 글이 핵심이라, 플러그인을 꺼도 지난 통화는 읽힌다.
- 오간 말의 글만 든다. 소리는 어디에도 쓰지 않는다. 이 PC 에만 두고 팀 서버로 보내지 않는다.
- 이슈를 팀으로 올려 번호가 바뀌어도 행은 옮기지 않는다. 읽는 쪽이 `tracker.talk_ids` 로 올리기 전후 번호를 합친다. 지우기는 `tracker.delete` 가 한다.
- 줄의 `heard` 는 끼어들기로 끊긴 대답에서 들은 글자 수다(빈 값 NULL = 끊긴 적 없음, 0 = 하나도 못 들음). `hand` 는 세션에 맡기는 말의 자리다
  (빈 값이면 맡기는 말이 아니다. `undecided` 는 맡길 말인지 아직 모르는 줄이고, 그 말을 되짚는 통화 담당의 줄도 제 글이 갈 때까지 그렇다). `mid` 는 그 줄이 실려 간 보낸 글의 번호다(빈 값이면 아직 안 실렸다).
- `own` 이 1 이면 `mid` 의 글이 **된** 말이고, 0 이면 그 글의 머리에 참고로 실린 말이다. 사람이 뜻을 고쳐 보내면 글이 서로 달라 글로는 못 가린다.
- 한 차례가 줄 여럿이면 뜻 `mean`(`[{"t","was"?,"k"}]`), 말풍선의 마지막 상태 `way`(`WAYS`, 빈 값이면 옛 기록), 다시 들은 글 `exact` 는 마지막 줄에만
  적는다. `exact` 는 그 차례의 첫 줄부터 그 줄까지를 통째로 다시 들은 글이다(`spoken`).
  `typed` 가 1 이면 그 뜻은 사람이 글로 고쳐 적은 것이다.
- `issue_id` 가 `IDEA`(0)인 통화는 이슈 없이 건 아이디어 통화다(이슈 #20896). 끝나면 아이디어 항목으로 옮기고 지운다(`idea_rows`·`drop_idea`).
  `seed` 는 그 통화가 이어 가는 것의 이름이다 — 꼴과 뜻은 제공자 `idea_call` 이 정하고 여기서는 나르기만 한다.
- `updated` 만 초 아래까지 적는다 — 흐름이 다시 그릴지를 `stamp` 로 가리는데, 맡기기의 자리는 한 초 안에 두 번 바뀔 수 있다.
"""
import json
from datetime import datetime

import defaults
import tracker

# 통화 하나가 읽는 설정. 끝의 둘은 음성 대화의 들려주기 빠르기와 보내기 취소 시간을 함께 쓰는 것이다(설계서 5절)
SETTING_KEYS = ("call.model", "call.talk", "call.voice", "call.pause", "call.barge", "call.result", "call.idle", "call.name", "call.miss", "call.again", "call.wait",
                "call.hold_tone", "call.hold_say", "call.mute_tone",
                "talk.voice_rate", "talk.hold_s")
# 아이디어 통화 하나가 읽는 설정(이슈 #20896 설계 6절). 뒤의 열은 이슈 통화의 칸을 함께 쓴다
IDEA_KEYS = ("idea.talk", "idea.wait", "idea.long", "idea.cue", "idea.model", "idea.find", "idea.end",
             "call.voice", "call.barge", "call.idle", "call.name", "call.again", "call.miss", "call.wait", "call.hold_tone",
             "call.mute_tone", "talk.voice_rate")

SPEAKERS = ("me", "call")                           # 사람, 통화 담당
IDEA = 0                                            # 아이디어 통화의 `issue_id` — 이슈 번호는 1부터라 어느 대화에도 안 섞인다
UNDECIDED = "undecided"                             # 맡길 말인지 통화 방이 아직 못 정했다. 적는 순간부터 이 값이고, 정해지면 바뀐다
HANDS = (UNDECIDED, "hold", "held", "sent", "dropped", "failed")       # 맡기기: 정하는 중, 취소할 시간 중, 사람을 기다림, 넘김, 거둠, 못 넘김
# 말풍선의 마지막 상태 — 시안 「다음 줄의 상태 표」의 이름. 세션이 읽고 끝내는 것은 보낸 글이 안다
WAYS = ("hear", "catch", "answer", "hold", "ask", "redo", "talkover", "fixing", "held", "sent", "fail", "card", "unclear", "noans", "drop", "keep",
        "swap", "over", "cancel", "swapsent")
QUIET = "quiet"                                     # 아이디어 통화에만 — 통화 쪽이 대답하지 않기로 한 차례. 이슈 화면의 말풍선이 모르는 이름이라 `WAYS` 에 안 넣는다
_WAY_GONE = ("drop", "keep", "swap", "over", "cancel", "unclear")      # 화면이 「안 맡겼다」고 한 말과 「취소」 한마디. 다음 글에 실리면 시킨 것처럼 읽힌다
CARRY_MAX = 40                                      # 보낸 글에 함께 싣는 통화 줄은 최근 이만큼까지
# 정하는 중인 말은 거둘 수도 있어 먼저 못 가고, 기다리는 말은 제 때에 스스로 나가거나 사람이 눌러야 가고, 거둔 말은 세션에 가면 안 된다
_HAND_WAITS = (UNDECIDED, "hold", "held", "dropped")


def _stamp():
    return datetime.now().isoformat(timespec="microseconds")


def _talk(conn, iid):
    """(`IN` 자리표, 번호들) — 팀으로 올리기 전후를 한 대화로 읽는다."""
    ids = tracker.talk_ids(conn, iid)
    return ",".join("?" * len(ids)), ids


def _read(conn, keys, who):
    got = {key: defaults.get(conn, key, who) for key in keys}
    got["call.name"] = clean_name(got["call.name"])
    return got


def settings(conn, who):
    """`{키: 값}` — 건 사람의 통화 설정. 값은 설정 화면의 글 그대로이고 이름만 빈칸을 고른다."""
    return _read(conn, SETTING_KEYS, who)


def idea_settings(conn, who):
    """`settings` 의 아이디어 통화 몫 — `IDEA_KEYS`."""
    return _read(conn, IDEA_KEYS, who)


def clean_name(text):
    """통화 담당의 이름 — 앞뒤 빈칸을 떼고 사이의 빈칸은 하나로. 빈칸뿐이면 이름이 없는 것이다."""
    return " ".join((text or "").split())


def open_call(conn, iid, who, device, started="", seed=""):
    """통화 번호. `started` 는 건 때다 — 잠겨서 늦게 여는 쪽이 준다. `seed` 는 이어 가는 아이디어 통화의 것이다."""
    cur = conn.execute("INSERT INTO issue_call(issue_id, who, device, started, updated, seed) VALUES(?,?,?,?,?,?)",
                       (int(iid), who, device, started or tracker._now(), _stamp(), seed))
    conn.commit()
    return cur.lastrowid


_OVER = "UPDATE issue_call_line SET hand='dropped', way='over', updated=? WHERE hand='held'"


def _let_undecided(conn, where="", *args):
    """정하는 중이던 줄을 푼다. 말풍선이 듣거나 알아듣는 중이었으면 「통화가 끝났다」로 선다 — 화면이 안 맡겼다고 한 말이라 실려 가지 않는다."""
    conn.execute("UPDATE issue_call_line SET hand='', way=CASE WHEN way IN ('hear','catch') THEN 'over' ELSE way END, updated=?"
                 f" WHERE hand=?{where}", (_stamp(), UNDECIDED, *args))


def close_call(conn, call_id, why):
    """끝낸다. 말이 한 줄도 없던 통화(걸다가 그만둔 것)는 남기지 않는다. 이미 끝난 통화의 까닭은 덮지 않는다.
    끝난 통화의 사람 말은 더 정할 것이 없다 — 방이 못 풀고 남긴 줄(기록이 잠겼을 때)도 여기서 풀어, 다음 글에 실리게 한다. 사람을 기다리던
    말(`held`)은 안 맡긴 것으로 끝난다. 취소할 시간을 세는 말(`hold`)은 끝난 뒤에도 제 때에 나가니 둔다."""
    _let_undecided(conn, " AND who='me' AND call_id=?", call_id)
    conn.execute(f"{_OVER} AND call_id=?", (_stamp(), call_id))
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


def set_line(conn, line_id, *, text=None, heard=None, hand=None, mid=None, mean=None, way=None, exact=None, typed=None):
    """준 칸만 바꾼다. `hand=""` 는 맡기는 말이 아니라고 정한 것이다. `mid` 를 적는 것은 그 줄이 그 글이 됐다는 말이라 `own` 도 함께 선다.
    `mean` 은 뜻 줄의 목록이고 빈 목록이면 지운다."""
    _hand_ok(hand)
    if way and way not in (*WAYS, QUIET):
        raise ValueError(f"way 는 빈 값이거나 {(*WAYS, QUIET)} 중 하나다: {way!r}")
    if mean is not None:
        mean = json.dumps(list(mean), ensure_ascii=False) if mean else ""
    cells = {k: v for k, v in (("text", text), ("heard", heard), ("hand", hand), ("mid", mid), ("mean", mean), ("way", way), ("exact", exact),
                               ("typed", None if typed is None else int(bool(typed))),
                               ("own", None if mid is None else int(bool(mid)))) if v is not None}
    if not cells:
        return
    cells["updated"] = _stamp()
    conn.execute(f"UPDATE issue_call_line SET {', '.join(f'{k}=?' for k in cells)} WHERE id=?", (*cells.values(), line_id))
    conn.commit()


def bind(conn, ids, mid):
    """그 줄들이 글 `mid` 가 된다 — 본문을 짓기 전에 적어야 지시와 참고가 갈린다. 사람 말에만 적는다."""
    ids = [int(i) for i in ids]
    if ids and mid:
        conn.execute(f"UPDATE issue_call_line SET mid=?, own=1, updated=? WHERE who='me' AND id IN ({','.join('?' * len(ids))})",
                     (mid, _stamp(), *ids))
        conn.commit()


def bound(conn, ids):
    """`{줄 번호: 그 줄이 된 글의 번호}` — 이미 글이 된 줄만."""
    ids = [int(i) for i in ids]
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT id, mid FROM issue_call_line WHERE own=1 AND mid<>'' AND id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)}


def spoken(lines):
    """한 차례의 줄들에서 들린 말. 다시 들은 글은 첫 줄부터 그 줄까지를 통째로 옮긴 것이라 마지막 것부터 쓰고, 그 뒤의 줄은 받아쓴 글이다."""
    out = []
    for ln in lines:
        out = [ln["exact"]] if ln["exact"] else [*out, ln["text"]]
    return " ".join(" ".join(out).split())


def _line(row):
    """기록의 한 줄 → dict. `mean` 은 목록으로 푼다(못 읽으면 빈 목록)."""
    got = dict(row)
    try:
        mean = json.loads(got["mean"] or "[]")
    except ValueError:
        mean = []
    got["mean"] = mean if isinstance(mean, list) else []
    return got


def calls(conn, iid):
    """그 대화의 통화들, 오래된 것부터. 통화마다 `lines`(말한 차례)를 단다. 줄의 `mean` 은 목록이다."""
    marks, ids = _talk(conn, iid)
    out = {r["id"]: dict(r, lines=[]) for r in conn.execute(
        f"SELECT id, issue_id, started, ended, why, device FROM issue_call WHERE issue_id IN ({marks}) ORDER BY id", ids)}
    for r in conn.execute(f"SELECT l.* FROM issue_call_line l JOIN issue_call c ON c.id=l.call_id"
                          f" WHERE c.issue_id IN ({marks}) ORDER BY l.id", ids):
        if r["call_id"] in out:        # 두 읽기 사이에 선 통화의 줄은 다음에 읽는다
            out[r["call_id"]]["lines"].append(_line(r))
    return list(out.values())


def idea_lines(rows):
    """아이디어 항목에 남길 말. 사람의 말은 차례마다 한 줄(`spoken`)이고, 통화 쪽의 끊긴 대답은 들은 데까지다.
    차례의 끝은 뜻·상태·다시 들은 글이 적힌 줄이다 — 통화 쪽이 잠자코 있으면 두 차례가 붙어 서는데, 한 묶음으로 보면 뒤 차례의
    다시 들은 글이 앞 차례의 말을 지운다. 하나도 못 들린 대답은 차례를 가르지 않는다(그 앞뒤가 한 차례로 이어질 수 있다)."""
    out, turn = [], []

    def said():
        if turn and (text := spoken(turn)):
            out.append({"who": "me", "text": text})
        turn.clear()

    for ln in rows:
        if ln["who"] == "me":
            turn.append(ln)
            if ln["way"] or ln["exact"]:
                said()
        elif ln["heard"] != 0 and ln["text"]:
            said()
            out.append({"who": "call", "text": ln["text"] if ln["heard"] is None else ln["text"][:ln["heard"]] + "…"})
    said()
    return out


def idea_rows(conn):
    """끝났는데 아직 안 옮긴 아이디어 통화, 오래된 것부터. 관제소가 꺼져 끝난 통화(`restart`)의 `ended` 는 마지막 말을 적은 때다 — 적힌 것은 다시
    켜진 때라, 밤새 꺼져 있었으면 통화가 여덟 시간이 된다."""
    out = {r["id"]: dict(r, lines=[]) for r in conn.execute(
        "SELECT id, started, ended, why, device, who, seed FROM issue_call WHERE issue_id=? AND ended<>'' ORDER BY id", (IDEA,))}
    for r in conn.execute("SELECT l.* FROM issue_call_line l JOIN issue_call c ON c.id=l.call_id WHERE c.issue_id=? ORDER BY l.id", (IDEA,)):
        if r["call_id"] in out:
            out[r["call_id"]]["lines"].append(r)
    for call in out.values():
        if call["why"] == "restart" and call["lines"]:
            call["ended"] = max(r["at"] for r in call["lines"])
    return [dict(call, lines=idea_lines(call["lines"])) for call in out.values()]


def rewrite(conn, call_id, who, device, started, lines, seed=""):
    """아이디어 통화의 말을 통째로 다시 적는다 → (통화 번호, 줄 번호들). 못 적은 줄을 뒤에 붙이면 차례가 틀린다. 한 번에 커밋하니 지면 앞의 것이 그대로다.
    `call_id` 가 0 이면 못 연 통화이고, 빈 통화로 지워졌으면 같은 번호로 다시 연다 — 번호가 아이디어 항목의 열쇠에 든다.
    `seed` 는 새로 열 때만 적는다."""
    with conn:
        if not call_id or not conn.execute("SELECT 1 FROM issue_call WHERE id=?", (call_id,)).fetchone():
            call_id = conn.execute("INSERT INTO issue_call(id, issue_id, who, device, started, updated, seed) VALUES(?,?,?,?,?,?,?)",
                                   (call_id or None, IDEA, who, device, started, _stamp(), seed)).lastrowid
        conn.execute("DELETE FROM issue_call_line WHERE call_id=?", (call_id,))
        return call_id, [conn.execute("INSERT INTO issue_call_line(call_id, who, text, heard, way, exact, at, updated) VALUES(?,?,?,?,?,?,?,?)",
                                      (call_id, ln["who"], ln["text"], ln["heard"], ln["way"], ln["exact"], tracker._now(), _stamp())).lastrowid for ln in lines]


def drop_idea(conn, call_id):
    """옮긴 아이디어 통화와 그 줄을 지운다. 이슈의 통화면 아무것도 안 하고 False."""
    found = conn.execute("DELETE FROM issue_call WHERE id=? AND issue_id=?", (call_id, IDEA)).rowcount > 0
    if found:
        conn.execute("DELETE FROM issue_call_line WHERE call_id=?", (call_id,))
    conn.commit()
    return found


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
        f" AND way NOT IN ({','.join('?' * len(_WAY_GONE))})"
        f" AND id IN (SELECT l.id FROM issue_call_line l JOIN issue_call c ON c.id=l.call_id WHERE c.issue_id IN ({marks})"
        " ORDER BY l.id DESC LIMIT ?) RETURNING *", (mid, _stamp(), *_HAND_WAITS, *_WAY_GONE, *ids, CARRY_MAX)).fetchall()
    conn.commit()
    return sorted((_line(r) for r in rows), key=lambda r: r["id"])


def uncarry(conn, mid, *, head=False):
    """그 글이 끝내 안 갔고 다시 보낼 행도 없다 — 실었던 줄을 도로 풀어 다음 글에 싣는다. `head` 면 머리에 실렸던 줄만 푼다(다른 말이
    대신해서 거둔 글이다 — 그 글이 됐던 말은 다시 실리면 안 된다)."""
    if mid:
        conn.execute(f"UPDATE issue_call_line SET mid='', own=0, updated=? WHERE mid=?{' AND own=0' if head else ''}", (_stamp(), mid))
        conn.commit()


def carried(conn, mid):
    """그 글에 실린 줄, 말한 차례."""
    if not mid:
        return []
    return [_line(r) for r in conn.execute("SELECT * FROM issue_call_line WHERE mid=? ORDER BY id", (mid,))]


def sweep(conn):
    """콘솔이 다시 뜬 뒤 한 번. 열린 통화를 `restart` 로 닫고, 기다리던 맡기기는 시계가 사라졌으니 못 넘김으로 둔다(이미 끝난 통화의 것도).
    글은 벌써 갔는데 적기 전에 죽은 것은 넘긴 것이다 — 못 넘겼다고 하면 사람이 같은 일을 또 맡긴다. 정하는 중이던 말은 맡긴 적이 없으니
    보통 말로 풀어 다음 글에 실리게 한다. 닫은 통화 수를 낸다."""
    _let_undecided(conn)
    conn.execute(_OVER, (_stamp(),))
    conn.execute("UPDATE issue_call_line SET hand='sent', way=CASE way WHEN '' THEN '' ELSE 'sent' END, updated=? WHERE hand='hold' AND own=1"
                 " AND EXISTS (SELECT 1 FROM issue_session_chat s WHERE s.mid=issue_call_line.mid AND s.state NOT IN ('failed','withdrawn'))", (_stamp(),))
    conn.execute("UPDATE issue_call_line SET hand='failed', way=CASE way WHEN '' THEN '' ELSE 'fail' END, updated=? WHERE hand='hold'", (_stamp(),))
    opened = [r[0] for r in conn.execute("SELECT id FROM issue_call WHERE ended=''")]
    for call_id in opened:
        close_call(conn, call_id, "restart")
    conn.commit()
    return len(opened)

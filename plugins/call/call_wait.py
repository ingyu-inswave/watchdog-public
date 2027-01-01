"""맡긴 일이 어디쯤인가(이슈 #20871) — 세션의 기록과 등록부에서 맡긴 글마다 아직 안 읽었나, 하는 중인가, 마쳤나를 가른다. 읽기만 한다.
그때 할 말(`words`)도 여기 있다. 화면의 낱말과 같아야 해서다(정본은 시안 `waiting/decisions.md` 의 「상태표」와 「들리는 말」).

- 끝난 것은 그 글을 읽은 턴이 끝난 것이다. 아무 턴이나 끝났다고 마친 것으로 치면, 앞일을 하는 세션에 맡긴 말이 읽히기도 전에 「맡긴 일」에서 빠진다.
- 기다리면 되는 때(`OK`)와 아닌 때를 가르는 것이 이 파일의 일이다. 통화는 `OK` 에서만 대기음을 낸다. 이름의 뜻은 설계서 「진짜 상태」 표에 있다.
  모르는 것을 기다리면 되는 쪽으로 읽지 마라 — 멈춘 세션 앞에서 대기음이 나면 사람은 끝없이 기다린다."""
import time

import call_brief
import sessionchat
import tracker
import transcript

GRACE = 15.0            # 막 보낸 글을 세션이 집기까지 봐주는 초. 쉬던 세션에 보낸 글은 1~2초면 턴을 연다
LONG = 60.0             # 도구 하나가 이만큼 돌면 움직임을 보지 못하는 것이다. 점이 번지지 않는다
OK = ("queue", "wake", "work")
DEAD = ("ended", "limit", "fail")       # 기다려도 답이 안 온다
QUEUE, WAKE, THINK = "하던 일 끝내는 중", "준비하는 중", "생각하는 중"
_ASKS = ("card", "perm", "perm_term", "wait", "ask")


def _chat(conn, iid, mid):
    marks = ",".join("?" * len(ids := tracker.talk_ids(conn, iid)))
    return conn.execute(f"SELECT state, updated FROM issue_session_chat WHERE issue_id IN ({marks}) AND mid=? ORDER BY id DESC LIMIT 1", (*ids, mid)).fetchone()


def _read(turns):
    """세션이 읽은 글 → 그 글을 읽은 턴."""
    return {e["mid"]: t for t in turns for e in t["entries"] if e["t"] == "mine"}


def over(mids, turns, chats, limit=""):
    """`mids` 가운데 세션이 마친 것. 한도 글(`limit`, 그 줄의 uuid)로 끝난 턴은 마친 것이 아니라 멈춘 것이다. 기록의 끝만 읽으니 긴 턴이면 글을 받은 줄이 창 밖이다 — 그때는 보낸 뒤에 시작한 턴이 끝났으면 마친 것이다."""
    turns = [t for t in turns if not limit or all(e.get("uuid") != limit for e in t["entries"])]
    read, out = _read(turns), []
    shut = [transcript._epoch(t["start"]) or 0 for t in turns if t["end"] and not t["end"].get("note")]
    for mid in mids:
        t, row = read.get(mid), chats.get(mid)
        if t["end"] or t["superseded"] if t is not None else row is not None and row["state"] == "sent" and \
                any(at > transcript._local_epoch(row["updated"]) for at in shut):
            out.append(mid)
    return out


def cut(mids, turns):
    """`mids` 가운데 읽은 턴을 사람이 끊은 것(멈춤 단추나 터미널의 Esc). 마친 것이 아니라 멈춘 것이라 답을 기다리지도 읽지도 않는다."""
    read = _read(turns)
    return [m for m in mids if (t := read.get(m)) is not None and t["end"] and t["end"].get("why") == "interrupt"]


def _wait(k, what="", still=False):
    return {"k": k, "what": what, "still": still}


def judge(mids, turns, chats, nl, now):
    """아직 안 끝난 `mids` 를 기다리는 지금 → `{k, what, still}`. `nl` 은 `transcript.now_line` 의 답(등록부를 못 읽었으면 그 `kind` 가 `unknown`).
    세션이 일하지 않는데 맡긴 글도 안 끝났으면 `unk` 다."""
    kind, rows = nl["kind"], [chats[m] for m in mids if chats.get(m) is not None]
    sent = max((transcript._local_epoch(r["updated"]) or 0 for r in rows), default=0)
    fresh = rows and now - sent < GRACE
    if rows and all(r["state"] == "failed" for r in rows):
        return _wait("fail")
    if kind in _ASKS:
        return _wait("ask")
    if kind == "limit":
        # 막 보낸 글보다 앞선 한도 글은 지난번에 멈춘 자국이다. 세션이 새 글을 집으면 사라진다
        old = fresh and int(transcript._epoch((nl.get("limit") or {}).get("at") or "") or 0) < sent
        return _wait("wake", WAKE) if old else _wait("limit")
    if kind == "held" or nl.get("sub") in ("kill", "stopped"):
        return _wait("ended")
    if kind in ("waking", "new") or any(r["state"] in ("waking", "held") for r in rows):
        return _wait("wake", WAKE)
    if kind in ("busy", "shell"):
        # 긴 턴이면 글을 받은 줄이 읽은 창 밖이다. 그때의 열린 턴은 앞이 잘린 꼬리 턴이다
        if not any(m in _read(turns) for m in mids) and not any(t["key"] == "tail" and not t["end"] for t in turns):
            return _wait("queue", QUEUE)
        tool = nl.get("tool") or {}
        what = call_brief._TOOL.get(tool.get("name"), "도구를 쓰는 중") if tool else call_brief._TOOL["Bash"] if kind == "shell" else THINK
        return _wait("work", what, bool(tool) and now - (transcript._epoch(tool.get("ts")) or now) > LONG)
    if fresh:
        return _wait("wake", WAKE)
    return _wait("ended" if kind == "gone" else "unk")


_ENDED = {"ended": ("하던 일이 멈췄어요.", "기다리셔도 답이 안 나와요.", "다시 말씀하시면 이어서 할게요."),
          "limit": ("하던 일이 멈췄어요.", "계정 한도에 걸려서 지금은 기다리셔도 답이 안 와요."),
          "fail": ("시작을 못 했어요.", "다시 한 번 말씀해 주세요."),
          "ask": ("이제 답하실 차례예요.", "화면의 카드를 누르셔야 이어서 해요."),
          "unk": ("지금은 일이 어디까지 됐는지 안 보여요.", "다시 알아보는 중이에요.")}
TAP = "카드를 누르셔야 이어서 해요."       # 카드가 올라왔다는 말 뒤에 붙는다


def words(k, what="", nth=1, gone=0.0, last=""):
    """할 말의 문장들. `OK` 는 되풀이다 — `nth` 번째, 맡긴 지 `gone` 초, `last` 는 앞에 말한 활동이다. 나머지는 그 상태가 된 때 한 번."""
    if k not in OK:
        return _ENDED.get(k, ())
    name, mins = "확인 중" if k == "work" else "시작하는 중", int(gone // 60)
    head = "아직" if nth == 1 else f"{mins}분째" if nth > 2 and mins else "계속"
    what = (what or THINK).replace("하위 작업 도는", "하위 작업이 도는")
    say = {"queue": "하던 일이 끝나면 시작해요." if nth == 2 else "하던 일을 먼저 끝내는 중이에요.", "wake": f"{WAKE}이에요."}.get(k) or f"{'아직' if nth > 2 and what == last else '지금은'} {what}이에요."
    return (f"{head} {name}이에요.", say, *(("그사이 말씀하셔도 들려요.",) if nth == 2 else ()))


def note(k, what, gone):
    """상태 한 장에 적을 글 — 「언제쯤 돼?」에 통화 담당이 화면과 같은 말로 답하게."""
    if k in OK:
        return f"{'확인 중' if k == 'work' else '시작하는 중'}({what or THINK}), 맡은 지 {int(gone)}초. 언제 끝날지는 모른다"
    return {"ask": "멈춰서 사람이 화면의 카드를 누르기를 기다림", "ended": "멈췄음. 기다려도 답이 안 옴", "limit": "계정 한도에 걸려 멈췄음",
            "fail": "시작하지 못했음", "unk": "상태를 모름", "done": "끝났고 답을 곧 들려줌"}.get(k, "")


def look(conn, iid, mids, registry, now=None):
    """`(마친 글의 번호들, 사람이 끊은 글의 번호들, 기다리는 지금)`. 기다릴 것이 없으면 뒤는 None 이다. `registry` 는 `sessguard.shown_rows()` 의 행, 못 읽었으면 None."""
    if not mids:
        return [], [], None
    now = time.time() if now is None else now
    chats = {m: row for m in mids if (row := _chat(conn, iid, m)) is not None}
    sids, live = call_brief._sessions(conn, iid, registry), {r.get("sid"): r for r in registry or ()}
    got = call_brief._newest([s for s in sids if s in live]) or call_brief._newest(sids)
    rows = transcript.tail_rows(got[1]) if got else []
    turns = transcript.turns(rows)
    gone = cut(mids, turns)
    fin = [m for m in over(mids, turns, chats, (transcript.limit_hit(rows) or {}).get("uuid") or "") if m not in gone]
    left = [m for m in mids if m not in fin and m not in gone]
    if not left:
        return fin, gone, None
    # 하위 작업의 권한 요청은 등록부가 `busy` 인 채로 사람을 기다린다. 요청의 표까지 봐야 안다
    perm, answered = sessionchat._open_perm(conn, got[0], transcript.tail_state(rows).tool, now) if got else (None, False)
    nl = transcript.now_line(rows, reg=None if registry is None else live.get(got[0] if got else "") or {}, has_file=bool(got),
                             perm_open=bool(perm and perm["state"] == "pending"), perm_answered=answered)
    return fin, gone, judge(left, turns, chats, nl, now)

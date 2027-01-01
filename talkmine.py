"""대화 면 「내 글 목록」(이슈 #20071) — `GET /issues/<id>/talk/mine` 의 항목·판 표시, 흐름 조각 뿌리의 수.

결정 13: 「내 글」은 `issue_session_chat` 행 가운데 거둔(`withdrawn`) 행을 뺀 전부다(다른 이름표 포함, 터미널 글·발사 지시문은
안 든다). 보내기 전 글(임시저장·예약, 이슈 #20289)도 뺀다. 결정 14: 오가기의 분모는 이 목록 전부라 안 불러온 회차의 글도 든다. 결정 16: 모아 보기 자료는 서버가 한 번에 준다
(항목 꼴은 설계 12절 3~10).

글마다의 답과 상태(이슈 #20883)는 `talkpair` 가 잇는다.

**아무것도 쓰지 않는다** — 읽기만 한다. JSON 만 내고, HTML 은 답 전문(`answer`)의 본문뿐이다."""
import json

import sessionchat
import talkflow
import talkpair
import timeline
import tracker

MINE = "내 글"
_LIVE = f"{tracker.CHAT_MINE} AND state<>'withdrawn'"


DEC_WHO = "결정 {iid}.{seq} 답"     # 결정 카드에 쓴 글의 이름표(이슈 #20260) — 흐름 말풍선 머리(`talkview.DEC_MINE_WHO`)와 같다


def dec_rows(conn, iid):
    """이 이슈의 결정 가운데 사람이 결정 카드에 글을 쓴 답(이슈 #20260) → [(결정 행 dict, 쓴 글)], 답한 시각 차례. 글 판정은
    `decisions.typed_text` 하나다 — 흐름 말풍선(`talkflow.build`)과 같은 잣대라 목록과 흐름이 어긋나지 않는다."""
    import decisions               # 늦은 import — decisions 가 ui 를 싣는다
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_decision WHERE issue_id=? AND state='answered' AND answered_by=?"
        " AND answered_at IS NOT NULL AND answered_at<>'' ORDER BY answered_at, seq", (int(iid), decisions.TYPED_BY))]
    me = decisions.mine_login(conn)
    return [(d, t) for d, t in ((d, decisions.typed_text(d, me)) for d in rows) if t]


def _where(conn, iid):
    """(조건, 값) — 이 대화의 내 글. 팀으로 올려 번호가 바뀌었으면 두 번호의 글이다(`tracker.talk_ids`)."""
    ids = tracker.talk_ids(conn, iid)
    return f"issue_id IN ({','.join('?' * len(ids))}) AND {_LIVE}", ids


def count(conn, iid):
    """거둔 행을 뺀 내 글 수 + 결정 카드에 쓴 글 수 — 조각 뿌리 `data-mine`(서랍 두 칸이 서는지·오가기의 m)."""
    where, ids = _where(conn, iid)
    n = int(conn.execute(f"SELECT COUNT(*) FROM issue_session_chat WHERE {where}", ids).fetchone()[0])
    return n + len(dec_rows(conn, iid))


def version(conn, iid, *, pair=None):
    """판 표시 `"<수>:<MAX(id)>:<MAX(updated)>"`(거둔 행 제외, 12절 5) — 행이 없으면 `"0::"`. 글이 더해지거나 거둬지거나
    상태가 바뀌면 달라진다. 흐름 도장(`talkview.flow_stamp`)이 이미 같은 표를 집계하므로 이 값이 바뀌면 조각도 다시 온다. `pair`(`talkpair.last`, 이슈 #20883)가
    있으면 끝에 `|a<열쇠>:<봤나 0·1>:<앞의 안 본 답 수>` 가 붙는다 — 답이 오거나 다른 기기에서 보면 판이 바뀐다."""
    where, ids = _where(conn, iid)
    n, mid, upd = conn.execute(f"SELECT COUNT(*), MAX(id), MAX(updated) FROM issue_session_chat WHERE {where}", ids).fetchone()
    v = f"{int(n)}:{'' if mid is None else int(mid)}:{upd or ''}"
    decs = dec_rows(conn, iid)
    if decs:                       # 결정 카드에 쓴 글(이슈 #20260) — 답이 더해지면 판이 바뀐다
        v += f"|d{len(decs)}:{max(int(d['id']) for d, _t in decs)}"
    if pair:
        v += f"|a{pair['key']}:{int(pair['seen'])}:{pair['older']}"
    return v


def _keys(conn, iid, issue, chats, threads):
    """{mid: (흐름 열쇠, 이름표)} — 흐름(`talkflow.build`)이 그 글을 그리는 규칙을 따른다(12절 9). 글 행의 sid 가 첫 같은 sid 실에서
    그려지거나(`talkflow.drawable`) 기록이 아직 없으면(`talkflow.unwritten`) 말풍선 `m:<mid>`, 아니면 짝 1·5 가 맞춘 로그가 이력 줄로 남아 그 이력 열쇠(`talkview._hist_key`).
    로그도 없으면 흐름에 없는 글이라 `m:<mid>` 그대로 둔다. 이름표는 `talkflow.pair` 의 `who`(없으면 「내 글」)."""
    import talkview                # 늦은 import — talkview 가 조각 뿌리 수를 이 모듈에서 읽는다
    logs = list(reversed(tracker.logs(conn, iid)))
    paired = talkflow.pair({"logs": logs, "chats": chats, "threads": threads, "field": talkflow.field_issue(issue)})
    log_of = {}
    by_id = {lg["id"]: lg for lg in logs}
    for lid, mid in paired["log_mid"].items():
        log_of.setdefault(mid, by_id[lid])
    first = {}
    for t in threads:
        if t["sid"]:
            first.setdefault(t["sid"], t)
    out = {}
    for c in chats:
        mid, t = c["mid"], first.get(c["sid"])
        key = "m:" + mid
        if (t is None or not (talkflow.drawable(t) or talkflow.unwritten(t))) and mid in log_of:
            key = talkview._hist_key({"kind": "log", "row": log_of[mid]})
        out[mid] = (key, paired["who"].get(mid, MINE))
    return out


def items(conn, iid, *, threads, registry=None):
    """내 글 목록 항목(12절 3) — 거둔 행을 뺀 이 이슈 글 행, `id` 오름차순(화면이 뒤집는다). `threads` 는 `talkflow.threads` 결과.

    항목: `mid` · `n`(첫 같은 `sid` 실의 회차, 없으면 None) · `sid8` · `created`(행 값 그대로) · `text`(빈 글 가능) · `files`
    (`[{"id", "name", "img"}]` — `img` 는 `sessionchat.chat_files` 의 그림 판정, 첨부 표에서 지워진 파일은 뺀다) · `who` · `key`
    (흐름의 `data-k`, `_keys`) · `gone`(그 회차가 보관 지남 `seam == "expired"`) · `round_at`(그 실의 `at`, 회차를 못 찾으면 None) ·
    `a`(그 글의 답 `_answer_of`, 이슈 #20883 — 결정 카드에 쓴 글, 답을 기다리지 않는 글, 기록이 지워진 회차의 글에는 칸이 없다)."""
    allrows = tracker.talk_chats(conn, iid)
    chats = [c for c in allrows if c.get("state") != "withdrawn"        # 빼라는 글은 내가 쓴 글이 아니다(`tracker.CHAT_MINE`)
             and c.get("via") != "drop" and not (c.get("via") == "relay" and c.get("reason") == "drop")]
    # 짝 맞추기는 흐름과 같은 재료(거둔 행 포함 전부)로 돌린다 — 짝 5 의 1:1 차례가 흐름과 같아야 이름표·열쇠가 같다
    keys = _keys(conn, iid, tracker.get(conn, iid) or {}, allrows, threads)
    files = sessionchat.chat_files(conn, iid, chats)
    first = {}
    for t in threads:
        if t["sid"]:
            first.setdefault(t["sid"], t)
    out = []
    for c in chats:
        t = first.get(c["sid"])
        fids = [int(f) for f in (c.get("fids") or "").split(",") if f.isdecimal()]
        key, who = keys[c["mid"]]
        out.append({"mid": c["mid"], "n": t["n"] if t else None, "sid8": t["sid8"] if t else (c["sid"] or "")[:8],
                    "created": c["created"], "text": c.get("text") or "",
                    "files": [{"id": f, "name": files[f][0], "img": bool(files[f][1])} for f in fids if f in files],
                    "who": who, "key": key, "gone": bool(t and t["seam"] == "expired"),
                    "round_at": t["at"] if t else None})
    out += dec_items(conn, iid, threads=threads)
    out.sort(key=lambda x: timeline.norm(x["created"] or ""))      # 안정 정렬 — 같은 시각이면 대화 글이 앞
    book = talkpair.Book(conn, iid, threads, registry=registry)
    above = None                   # 화면은 새것이 위다 — 바로 뒤 항목이 「위 글」이다
    for x in reversed(out):
        p = book.pair(x["mid"])
        if p is not None:
            x["a"] = _answer_of(p, same=bool(p["e"]) and p is above)
        above = p
    return out


def _answer_of(p, *, same):
    """항목의 `a` — `st`·`at`(지역 시각, 없으면 "")·`text`(벗긴 글, `talkpair.PLAIN_MAX` 자까지)·`key`(본 것을 적을 때 돌려줄 값)·`same`(위
    글과 같은 답)·`new`(안 본 답)."""
    return {"st": p["st"], "at": p["at"], "text": talkpair.plain(p["e"]["text"]) if p["e"] else "", "key": p["key"],
            "same": same, "new": bool(p["e"]) and not p["seen"]}


def dec_items(conn, iid, *, threads):
    """결정 카드에 쓴 글의 목록 항목(이슈 #20260) — 꼴은 `items` 항목과 같다. `mid` 는 `dec-<결정 id>`(짝 기록 값과 같다 — `config.SRC_MID_RE`),
    `key` 는 흐름 말풍선 열쇠 `m:dec-<id>`(`talkflow.DEC_MINE_KEY`), 회차는 답한 시각에 돌던 회차(그 시각보다 늦지 않게 뜬 마지막
    실 — 오가기가 그 회차부터 불러와 말풍선을 찾는다), `files` 는 답에 붙은 그림·파일(첨부 표에 남은 것)."""
    import decisions               # 늦은 import — decisions 가 ui 를 싣는다
    out = []
    names = {int(r["id"]): (r.get("name") or "") for r in tracker.files_for(conn, iid)}
    for d, text in dec_rows(conn, iid):
        at = timeline.norm(d["answered_at"])
        t = None
        for th in threads:
            if th.get("at") and timeline.norm(th["at"]) <= at:
                t = th
        imgs, others = decisions.answer_attached(d.get("answer") or "")
        files = [{"id": fid, "name": names[fid], "img": img}
                 for part, img in ((imgs, True), (others, False)) for _n, fid in part if fid in names]
        out.append({"mid": f"dec-{int(d['id'])}", "n": t["n"] if t else None, "sid8": t["sid8"] if t else "",
                    "created": at, "text": text, "files": files,
                    "who": DEC_WHO.format(iid=int(d["issue_id"]), seq=int(d["seq"])),
                    "key": talkflow.DEC_MINE_KEY.format(id=int(d["id"])), "gone": False,
                    "round_at": t["at"] if t else None})
    return out


def render(conn, iid, *, v_in, agents, registry):
    """GET /issues/<id>/talk/mine → (코드, 몸). 없는 이슈 404 `""`, 받은 판 표시(`v_in`)가 지금 `version` 과 같으면 (304, ""),
    아니면 (200, `{"v", "items"}` JSON). **아무것도 쓰지 않는다.**"""
    if tracker.get(conn, iid) is None:
        return 404, ""
    ths = talkflow.threads(conn, iid, agents=agents, registry=registry)
    v = version(conn, iid, pair=talkpair.last(conn, iid, ths, registry=registry))
    if v_in == v:
        return 304, ""
    return 200, json.dumps({"v": v, "items": items(conn, iid, threads=ths, registry=registry)}, ensure_ascii=False)


def answer(conn, iid, mid, *, agents, registry):
    """GET /issues/<id>/talk/mine?answer=<mid> → (코드, 몸) — 그 글의 답 전문 `{"st", "at", "html", "held"}`(이슈 #20883). 이 대화의 글이 아니거나
    아직 답이 없으면 404. **아무것도 쓰지 않는다** — 본 것은 화면이 `…/talk/pair-seen` 으로 따로 적는다."""
    if tracker.get(conn, iid) is None:
        return 404, ""
    ths = talkflow.threads(conn, iid, agents=agents, registry=registry)
    p = talkpair.Book(conn, iid, ths, registry=registry).pair(mid)
    if p is None or not p["e"]:
        return 404, ""
    return 200, json.dumps({"st": p["st"], "at": p["at"], "html": talkpair.html_of(p), "held": talkpair.held_of(p)}, ensure_ascii=False)

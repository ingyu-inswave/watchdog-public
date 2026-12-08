"""대화 면 「내 글 목록」(이슈 #20071) — `GET /issues/<id>/talk/mine` 의 항목·판 표시, 흐름 조각 뿌리의 수.

결정 13: 「내 글」은 `issue_session_chat` 행 가운데 거둔(`withdrawn`) 행을 뺀 전부다(다른 이름표 포함, 터미널 글·발사 지시문은
안 든다). 결정 14: 오가기의 분모는 이 목록 전부라 안 불러온 회차의 글도 든다. 결정 16: 모아 보기 자료는 서버가 한 번에 준다
(항목 꼴은 설계 12절 3~10).

**아무것도 쓰지 않는다** — 읽기만 한다. 그리기(HTML)는 하지 않고 JSON 만 낸다."""
import json

import sessionchat
import talkflow
import tracker

MINE = "내 글"
_LIVE = "issue_id=? AND state<>'withdrawn'"


def count(conn, iid):
    """거둔 행을 뺀 내 글 수 — 조각 뿌리 `data-mine`(서랍 두 칸이 서는지·오가기의 m)."""
    return int(conn.execute(f"SELECT COUNT(*) FROM issue_session_chat WHERE {_LIVE}", (int(iid),)).fetchone()[0])


def version(conn, iid):
    """판 표시 `"<수>:<MAX(id)>:<MAX(updated)>"`(거둔 행 제외, 12절 5) — 행이 없으면 `"0::"`. 글이 더해지거나 거둬지거나
    상태가 바뀌면 달라진다. 흐름 도장(`talkview.flow_stamp`)이 이미 같은 표를 집계하므로 이 값이 바뀌면 조각도 다시 온다."""
    n, mid, upd = conn.execute(f"SELECT COUNT(*), MAX(id), MAX(updated) FROM issue_session_chat WHERE {_LIVE}",
                               (int(iid),)).fetchone()
    return f"{int(n)}:{'' if mid is None else int(mid)}:{upd or ''}"


def _keys(conn, iid, issue, chats, threads):
    """{mid: (흐름 열쇠, 이름표)} — 흐름(`talkflow.build`)이 그 글을 그리는 규칙을 따른다(12절 9). 글 행의 sid 가 첫 같은 sid 실에서
    그려지면(`talkflow.drawable`) 말풍선 `m:<mid>`, 아니면 짝 1·5 가 맞춘 로그가 이력 줄로 남아 그 이력 열쇠(`talkview._hist_key`).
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
        if (t is None or not talkflow.drawable(t)) and mid in log_of:
            key = talkview._hist_key({"kind": "log", "row": log_of[mid]})
        out[mid] = (key, paired["who"].get(mid, MINE))
    return out


def items(conn, iid, *, threads):
    """내 글 목록 항목(12절 3) — 거둔 행을 뺀 이 이슈 글 행, `id` 오름차순(화면이 뒤집는다). `threads` 는 `talkflow.threads` 결과.

    항목: `mid` · `n`(첫 같은 `sid` 실의 회차, 없으면 None) · `sid8` · `created`(행 값 그대로) · `text`(빈 글 가능) · `files`
    (`[{"id", "name", "img"}]` — `img` 는 `sessionchat.chat_files` 의 그림 판정, 첨부 표에서 지워진 파일은 뺀다) · `who` · `key`
    (흐름의 `data-k`, `_keys`) · `gone`(그 회차가 보관 지남 `seam == "expired"`) · `round_at`(그 실의 `at`, 회차를 못 찾으면 None)."""
    allrows = [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id", (int(iid),))]
    chats = [c for c in allrows if c.get("state") != "withdrawn"]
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
    return out


def render(conn, iid, *, v_in, agents, registry):
    """GET /issues/<id>/talk/mine → (코드, 몸). 없는 이슈 404 `""`, 받은 판 표시(`v_in`)가 지금 `version` 과 같으면 (304, ""),
    아니면 (200, `{"v", "items"}` JSON). **아무것도 쓰지 않는다.**"""
    if tracker.get(conn, iid) is None:
        return 404, ""
    v = version(conn, iid)
    if v_in == v:
        return 304, ""
    ths = talkflow.threads(conn, iid, agents=agents, registry=registry)
    return 200, json.dumps({"v": v, "items": items(conn, iid, threads=ths)}, ensure_ascii=False)

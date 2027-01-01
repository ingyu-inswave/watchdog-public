"""통화 중인 아르고가 스스로 찾아보는 읽기 도구 넷(이슈 #20871 설계 4.3) — `python3 call_look.py <통화 폴더>` 로 뜨는 stdio MCP 서버.

읽기만 한다. DB 는 읽기 연결로만 열고, 서버로 뜨면 다른 모듈이 여는 연결도 읽기로 바꿔 끼운다(세션 기록을 찾는 길이 DB 를 따로 연다).
이슈 묶음과 산 세션의 표는 콘솔이 통화 폴더에 적어 둔 것(`call_world`)을 읽는다 — 목록을 모으는 길은 읽기 연결을 줘도 쓰기 연결을 따로
열고 공유 캐시를 고친다. 도구가 내는 글은 담당이 그대로 말하니 「세션」을 쓰지 않는다.
콘솔도 이 모듈을 싣는다(`server`, `SHOWN`) — 맨 위에서 무거운 모듈을 부르지 않는다."""
import json
import os
import re
import sys
import threading

sys.path[:0] = [p for p in (os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),) if p not in sys.path]

import call_world  # noqa: E402

SHOWN = {"issues": "이슈 목록", "issue": "이슈 내용", "find": "지난 기록", "queue": "머지 줄"}
TOOL_S = 3.0                # 도구 하나가 답하는 데 쓰는 시간
CAP = 5000                  # 답 하나의 글자
UNSEEN = "지금은 안 보인다(없다는 뜻이 아니다): "
_ENV = ("WATCHDOG_HOME", "WATCHDOG_TREE", "WATCHDOG_TRACKER_DB", "WATCHDOG_SEARCH_DIR", "WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")
_GROUP = {"waiting_for_person": ("me", "내 차례"), "working": ("run", "처리 중"), "scheduled": ("resv", "예약"), "not_started": ("fresh", "시작 전"),
          "finished": ("done", "끝남")}
_loader = None              # 무거운 모듈을 싣는 스레드


class _Unseen(Exception):
    """못 읽었다 — 까닭 낱말 하나."""


def server(folder):
    """`claude --mcp-config` 에 주는 설정. 환경은 관제소의 자리를 가리키는 것만 — 사본 콘솔의 통화가 운영 DB 를 읽지 않게."""
    return {"mcpServers": {"console": {"command": sys.executable, "args": [os.path.abspath(__file__), folder],
                                       "env": {k: os.environ[k] for k in _ENV if k in os.environ}}}}


def _scrub(text):
    """`call_world.scrub` — 규칙을 못 읽으면 아무 글도 안 낸다."""
    try:
        return call_world.scrub(text)
    except call_world.Unscrubbed:
        raise _Unseen("규칙")


def _p(text, limit):
    import call_brief
    return call_brief._plain(_scrub(text), limit)


def _when(at):
    return str(at or "")[5:16].replace("T", " ")


def _issues(folder, which):
    key, name = _GROUP[which]
    groups = (call_world.read(folder) or {}).get("groups")
    if not groups:
        raise _Unseen("목록")
    part = groups[key]
    if not part["n"]:
        return [f"없다. 이슈 목록의 「{name}」 묶음을 봤다."]
    out = [f"{name} {part['n']}건"]
    for r in part["rows"]:
        no = f"#{r['iid']} " if r["iid"] is not None else ""
        out.append(no + " | ".join(x for x in (_p(r["title"], 70), r["when"], _p(r["fact"], 60)) if x))
    if part["n"] > len(part["rows"]):
        out.append(f"(앞의 {len(part['rows'])}건만 실었다)")
    return out


def _newest(conn, iid, live):
    """`call_brief._newest`, 산 것부터. 맡은 번호는 있는데 기록 파일을 못 찾으면 못 읽은 것이다 — 「없다」가 아니다."""
    import call_brief
    sids, alive = call_brief._sessions(conn, iid, live), {r.get("sid") for r in live or ()}
    got = call_brief._newest([s for s in sids if s in alive]) or call_brief._newest(sids)
    if sids and not got:
        raise _Unseen("기록")
    return got


def _now(conn, folder, row, live):
    import call_brief
    import tracker
    no = row["id"]
    _newest(conn, no, live)
    doing, answer = call_brief._session(conn, no, live)
    merges = sorted((m for i in tracker.talk_ids(conn, no) for m in tracker.merge_reqs_for(conn, i)), key=lambda m: -m["id"])[:3]
    return [f"#{no} {_p(row['title'], 120)} ({tracker.STATE_LABEL.get(row['state'], row['state'])})",
            f"하는 일: {_p(row['body'], 500) or '없음'}",
            f"작업은 지금: {doing}",
            f"마지막 답: {_p(answer, 900) or '없음'}",
            "답 기다리는 결정: " + (" / ".join(_p(d["title"], 120) for d in tracker.unanswered_decisions(conn, no)) or "없음"),
            "머지: " + (", ".join(f"{m['repo']} {call_brief._MERGE.get(m['state'], m['state'])}({_when(m['updated'])})" for m in merges) or "없음"),
            "최근 기록: " + (" / ".join(f"{_when(x['at'])} {_p(x['text'], 120)}" for x in tracker.logs(conn, no)[:5]) or "없음")]


def _decisions(conn, folder, row, live):
    import tracker
    out = []
    for d in tracker.decisions(conn, row["id"])[::-1][:25]:
        answer = _p(d["answer"], 160) if d["answer"] else "(답 기다리는 중)" if d["state"] == "open" else "(답 없이 닫힘)"
        if d["answer"] and d["answered_by"] in tracker.UNPICKED_BY:
            answer += " (사람이 고른 것이 아니라 저절로 정해짐)"
        out.append(f"{_when(d['created'])} {_p(d['title'], 110)} → {answer}")
    return out or [f"없다. #{row['id']} 의 결정을 봤다."]


def _logs(conn, folder, row, live):
    import tracker
    return [f"{_when(x['at'])} {_p(x['text'], 200)}" for x in tracker.logs(conn, row["id"])[:25]] or [f"없다. #{row['id']} 의 기록을 봤다."]


def _talk(conn, folder, row, live):
    import transcript
    got = _newest(conn, row["id"], live)
    rows = transcript.tail_rows(got[1]) if got else []
    errs = {r.get("uuid") for r in rows if r.get("isApiErrorMessage") is True}     # 한도, 로그인 안내는 답이 아니다
    # 콘솔에서 보낸 글은 기록에 표지만 남는다(`mine`) — 글은 보낸 글의 표에 있다
    sent = dict(conn.execute("SELECT mid, text FROM issue_session_chat WHERE sid=?", (got[0],)).fetchall()) if got else {}
    out = []
    for e in (e for t in transcript.turns(rows)[-4:] for e in t["entries"]):
        mine = e["t"] in ("mine", "prompt") or e["t"] == "other" and e.get("who") == "human"
        if not mine and (e["t"] != "say" or e.get("uuid") in errs):
            continue
        said = _p(sent.get(e["mid"]) if e["t"] == "mine" else e.get("text"), 400)
        if said:
            out.append(("사람: " if mine else "답: ") + said)
    return out or [f"없다. #{row['id']} 의 대화 기록을 찾아봤다."]


_PARTS = {"now": _now, "decisions": _decisions, "logs": _logs, "talk": _talk}


def _issue(folder, no, part="now"):
    import tracker
    no, read = int(str(no).lstrip("#")), _PARTS[part]
    conn = tracker.connect_ro(busy=1.0)
    try:
        row = tracker.get(conn, no)
        if not row:
            return [f"없다. 트래커에서 #{no} 를 찾았다."]
        return read(conn, folder, row, (call_world.read(folder) or {}).get("live"))
    finally:
        conn.close()


def _scrub_before_snippets():
    """검색의 발췌는 본문의 토막이라 잘린 비밀값이 꼴에 안 걸리고 남는다 — 본문 전부를 읽어 가린 뒤에 발췌하게 한다.
    색인의 본문은 줄을 이어 둔 것이라, 비밀값이 든 글은 발췌 없이 제목만 난다."""
    import textindex
    if textindex.SNIP_SPAN >= 10**7:
        return
    cut = textindex._snippet
    textindex.SNIP_BEFORE = textindex.SNIP_SPAN = textindex.SNIP_SCAN = 10**7
    textindex._snippet = lambda text, *a: cut(_scrub(text), *a)


def hits(words, limit):
    """색인 검색 → `([(번호 글 "#12 "·"", 거른 제목, 검색 행)], 짓는 중)`. 갈래마다 `limit` 건. 색인을 못 봤으면 `_Unseen` — 「없다」가 아니다.
    아이디어 통화의 찾기(`call_find`, 이슈 #20896)도 콘솔 안에서 이것을 쓴다."""
    import search
    notes = []
    token = search._NOTES.set(notes)        # 색인을 못 본 것은 예외가 아니라 안내로 온다 — 안 받으면 「없다」가 된다
    try:
        got = search.search_all(str(words), limit=limit, code=False)
    finally:
        search._NOTES.reset(token)
    if any(n == search.INDEX_MISSING_NOTICE or n.startswith(search.INDEX_ERROR_NOTICE) for n in notes):
        raise _Unseen("색인")
    out = []
    for found in got.values():
        for h in found:
            m = re.search(r"/issues/(\d+)", h["href"] or "")      # 주소는 소리로 못 읽는다 — 번호만 남긴다
            no = f"#{m.group(1)} " if m else ""
            out.append((no, _p(h["title"].removeprefix(no), 90), h))       # 거름이 `#` 을 걷으니 번호는 거른 뒤에 붙인다
    building = search.INDEX_BUILDING_NOTICE in notes
    if not out and building:
        raise _Unseen("색인")
    return out, building


def _find(folder, words):
    _scrub_before_snippets()
    found, building = hits(words, 4)
    out = [f"[{h['kind']}] {no}{title} — {_p(h.get('detail'), 160)}" for no, title, h in found]
    if not out:
        # 플러그인의 갈래(회의록, 메모)는 플러그인을 안 싣는 이 프로세스에는 없다 — 안 본 곳까지 「없다」로 읽히지 않게 둘 다 말한다
        return [f"없다. 이슈, 이슈 기록, 프로젝트, 리포트에서 「{_p(words, 60)}」 을 찾았다. 회의록과 메모는 여기서 안 보여 못 찾아봤다."]
    return out + (["(색인을 짓는 중이라 빠진 것이 있을 수 있다)"] if building else [])


def _queue(folder):
    import call_brief
    import tracker
    conn = tracker.connect_ro(busy=1.0)
    try:
        rows = tracker.merge_reqs(conn)         # 새것부터
    finally:
        conn.close()
    live = [m for m in rows if m["state"] in ("waiting", "approved", "running")][::-1]
    last = [m for m in rows if m["state"] in ("merged", "failed")][:5]
    if not live and not last:
        return ["없다. 머지 요청 표를 봤다."]

    def one(m):
        return f"{m['repo']} #{m['issue_id']} {call_brief._MERGE.get(m['state'], m['state'])}"

    return ["지금 줄: " + ("; ".join(map(one, live)) or "비었다"), "최근에 끝난 것: " + ("; ".join(map(one, last)) or "없다")]


def _schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


_TOOLS = {
    "issues": (_issues, "List the console's issues in one group, the same groups the person sees on screen: waiting_for_person (needs the person), "
               "working (a session is on it now), scheduled, not_started, finished (latest first).",
               _schema({"which": {"type": "string", "enum": list(_GROUP)}}, ["which"])),
    "issue": (_issue, "Look at one issue by number. part: now (state, latest answer, open decisions, merges), decisions (questions asked and what "
              "the person answered), logs (history), talk (recent conversation in its session).",
              _schema({"no": {"type": "integer"}, "part": {"type": "string", "enum": list(_PARTS)}}, ["no"])),
    "find": (_find, "Search issues, issue history lines (answered decisions are among them), projects and reports by words (Korean keywords, "
             "1-3 words). Meeting notes, memos and conversations are NOT searched.",
             _schema({"words": {"type": "string"}}, ["words"])),
    "queue": (_queue, "The merge queue: what is running or waiting, and the last few results.", _schema({})),
}


def _reply(folder, name, args):
    if _loader:
        _loader.join()
    text = _scrub("\n".join(_TOOLS[name][0](folder, **args)))       # 이어 붙여서야 꼴이 되는 것까지
    if not text:
        raise _Unseen("가림")
    if len(text) <= CAP:
        return text
    if name == "issue" and args.get("part") == "talk":              # 대화는 뒤가 지금이다
        return "…" + text[1 - CAP:]
    return text[:CAP - 1] + "…"


def call(folder, name, args):
    """`(글, 못 읽었나)`. `TOOL_S` 안에 못 답하면 못 읽은 것이다 — 늦은 스레드는 버린다. SQLite 연결은 그 스레드가 열고 닫는다."""
    if name not in _TOOLS:
        return "없는 도구다.", True
    box = []

    def run():
        try:
            box.append((_reply(folder, name, args), False))
        except _Unseen as e:
            box.append((UNSEEN + str(e), True))
        except Exception as e:  # noqa: BLE001 — 예외 글에는 읽던 글이 섞일 수 있어 종류만
            box.append((UNSEEN + type(e).__name__, True))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(TOOL_S)
    return box[0] if box else (UNSEEN + "시간초과", True)


def handle(folder, m):
    """요청 하나의 result."""
    me, p = m.get("method"), m.get("params") or {}
    if me == "initialize":
        return {"protocolVersion": p.get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "console", "version": "1"}}
    if me == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": {"readOnlyHint": True}}
                          for n, (_, d, s) in _TOOLS.items()]}
    if me == "tools/call":
        text, err = call(folder, p.get("name"), p.get("arguments") or {})
        return {"content": [{"type": "text", "text": text}], "isError": err}
    return {}


def _read_only():
    """이 프로세스에서 트래커를 여는 길을 모두 읽기 연결로 바꾼다."""
    import tracker

    def ro(path=None, factory=None):
        return tracker.connect_ro(path, busy=1.0)

    tracker.connect = tracker.connect_plain = ro


def _load():
    import call_brief  # noqa: F401
    import search  # noqa: F401
    import secretgate  # noqa: F401
    import transcript  # noqa: F401


def main(folder):
    global _loader
    out, sys.stdout = sys.stdout, sys.stderr        # 딴 모듈의 print 가 응답 줄에 섞이지 않게
    _read_only()
    _loader = threading.Thread(target=_load, daemon=True)
    _loader.start()
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if not isinstance(m, dict) or m.get("id") is None:
            continue                                # 알림(id 없음)엔 답하지 않는다
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": handle(folder, m)}, ensure_ascii=False), file=out, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])

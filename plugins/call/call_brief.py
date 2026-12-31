"""앞 담당에게 물을 때마다 주는 「상태 한 장」과 「세션의 턴이 끝났나」(이슈 #20871 설계 4.4, 4.6). 읽기만 한다.

앞 담당의 말은 소리가 되므로, 세션과 이슈에서 온 글은 경로·커밋 번호·도구 이름을 여기서 말로 바꾸거나 뺀다."""
import os
import re

import tracker
import transcript

LIMIT = 2500
ANSWER_MAX = 1500       # `session_done` 이 돌려주는 마지막 답

_MERGE = {"waiting": "머지 차례를 기다림", "approved": "승인됨, 차례를 기다림", "running": "게이트 시험 중", "merged": "합쳐짐", "failed": "머지 실패",
          "canceled": "머지 취소됨"}
_TOOL = {"Bash": "명령을 돌리는 중", "Read": "파일을 읽는 중", "Grep": "파일을 읽는 중", "Glob": "파일을 읽는 중", "Edit": "코드를 고치는 중",
         "Write": "코드를 고치는 중", "Agent": "보조 작업의 끝을 기다리는 중", "Task": "보조 작업의 끝을 기다리는 중", "WebFetch": "자료를 찾는 중",
         "WebSearch": "자료를 찾는 중"}
_NOW = {"busy": "일하는 중", "card": "사람에게 물어 놓고 답을 기다리는 중", "perm": "권한 허락을 기다리는 중", "perm_term": "권한 허락을 기다리는 중",
        "wait": "답을 기다리는 중", "ask": "사람에게 물어 놓고 답을 기다리는 중", "idle": "마지막 일을 끝내고 쉬는 중", "held": "멈춰 있음",
        "limit": "계정 한도에 걸려 멈춤", "gone": "세션이 끝났음", "new": "막 띄움", "waking": "깨우는 중", "shell": "명령이 도는 중",
        "still": "기다리는 중"}
_HAND = {"hold": "곧 세션에 넘김", "sent": "세션에 넘김", "dropped": "넘기기를 취소함", "failed": "세션에 전달 안 됨"}

_PLAIN = [(re.compile(p, f), to) for p, to, f in (
    (r"```.*?(```|\Z)", " (코드) ", re.S),
    (r"!?\[([^\]\n]*)\]\([^)\n]*\)", r"\1", 0),
    (r"https?://[^\s)>\]]+", "(링크)", 0),
    # 경로: `/`·`~/` 로 시작하거나, `/` 가 있고 파일 꼬리를 달았거나, `/` 가 둘 이상(「3/5」는 남긴다)
    (r"(?:(?<![A-Za-z0-9_.])(?:~|\.{1,2})?/(?=[A-Za-z_.])[A-Za-z0-9_.\-/]+"
     r"|(?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_\-]*\.[A-Za-z]{1,6}(?::\d+)?"
     r"|(?:[A-Za-z_][A-Za-z0-9_.\-]*/){2,}[A-Za-z0-9_.\-]*)", "(파일)", 0),
    (r"(?<![A-Za-z0-9_])[A-Za-z0-9_\-]+\.(?:py|js|mjs|ts|md|json|toml|ya?ml|sh|css|html|txt|db|log|sql|java|xml)(?::\d+)?(?![A-Za-z0-9_])", "(파일)", 0),
    (r"(?<![A-Za-z0-9])(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}(?![A-Za-z0-9])|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", "", 0),
    (r"mcp__\w+|(?<![A-Za-z])(?:Bash|Grep|Glob|WebFetch|WebSearch|ToolSearch|TaskUpdate)(?![A-Za-z])", "도구", re.A),
    (r"[*`#]+|^\s*\|.*\|\s*$|^\s*[-•]\s+", "", re.M),
)]


def _plain(text, limit):
    text = str(text or "")[:limit * 3]
    for pat, to in _PLAIN:
        text = pat.sub(to, text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _sessions(conn, iid, registry=None):
    """이 대화의 세션 번호들(번호를 올리기 전 것까지). 번호를 아직 모르는 행은 등록부의 bg 로 찾는다."""
    by_bg = {r.get("bg"): r.get("sid") for r in registry or ()}
    out = []
    for i in tracker.talk_ids(conn, iid):
        for r in tracker.sessions_for(conn, i):
            sid = r.get("claude_sid") or by_bg.get(r.get("bg_id"))
            if sid and sid not in out:
                out.append(sid)
    return out


def _newest(sids):
    """`sids` 가운데 가장 늦게 쓴 기록 → `(sid, 경로, stat)`, 없으면 None."""
    best = None
    for sid in sids:
        path = transcript.path_sure(sid)
        if not path:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        if best is None or st.st_mtime_ns > best[2].st_mtime_ns:
            best = (sid, str(path), st)
    return best


def _session(conn, iid, registry):
    """(세션이 지금 하는 일, 마지막 답). 산 세션이 있으면 그것, 없으면 가장 늦게 쓴 것."""
    sids = _sessions(conn, iid, registry)
    live = {r.get("sid"): r for r in registry or ()}
    got = _newest([s for s in sids if s in live]) or _newest(sids)
    if got is None:
        return ("기록이 아직 없음" if sids else "세션 없음"), ""
    sid, path, _ = got
    rows = transcript.tail_rows(path)
    nl = transcript.now_line(rows, reg=None if registry is None else live.get(sid) or {})
    now = _NOW.get(nl["kind"], "상태를 알 수 없음")
    tool = (nl.get("tool") or {}).get("name")
    if nl["kind"] == "busy" and tool:
        now += f" ({_TOOL.get(tool, '도구를 쓰는 중')})"
    say = next((t["last_say"] for t in reversed(transcript.turns(rows)) if t["last_say"]), "")
    return now, say


def _said(line):
    """오간 말 한 줄. 끼어들기로 끊긴 대답은 들린 데까지만 적는다(`heard` 는 들은 글자 수)."""
    text, heard, mine = line.get("text") or "", line.get("heard"), line.get("who") == "me"
    note = ""
    if not mine and heard is not None and heard < len(text):
        if heard <= 0:
            return "너: (대답이 들리기 전에 끊김)"
        text, note = text[:heard], " (여기까지만 들리고 끊김)"
    hand = _HAND.get(line.get("hand"))
    text = " ".join(text.split())
    if len(text) > 200:
        text = text[:199] + "…"
    return f"{'사람' if mine else '너'}: {text}{note}{f' [{hand}]' if hand else ''}"


def sheet(conn, iid, *, lines, agents, registry, name="", missed=0):
    """상태 한 장(2,500자까지). `registry` 는 `sessguard.shown_rows()` 의 행, 못 읽었으면 None(세션 상태는 「알 수 없음」).
    `agents` 는 제공자 쪽과 인자를 맞춘 것이다 — 살아 있나의 정본은 등록부라 읽지 않는다. `missed` 는 소리는 났는데 글이 안 된 말의 수다. 자리가 모자라면 오래된 말부터 뺀다."""
    row = tracker.get(conn, iid) or {}
    summary = next((s["body"] for s in tracker.summaries_for(conn, iid) if s["state"] == "done" and s["body"]), "") or row.get("body")
    now, answer = _session(conn, iid, registry)
    open_ = tracker.unanswered_decisions(conn, iid)
    cards = "없음" if not open_ else f"{len(open_)}건(화면에서만 답한다) — " + _plain(" / ".join(d["title"] for d in open_), 220)
    merges = [m for i in tracker.talk_ids(conn, iid) for m in tracker.merge_reqs_for(conn, i)]
    merge = "없음" if not merges else f"{len(merges)}건, 최근 것부터 " + ", ".join(
        f"{m['repo']} {_MERGE.get(m['state'], m['state'])}" for m in sorted(merges, key=lambda m: -m["id"])[:3])
    out = ["[상태 한 장]",
           f"이슈 제목: {_plain(row.get('title'), 120)}",
           f"이슈 요약(처음에 정한 일이라 지금과 다를 수 있다): {_plain(summary, 400) or '없음'}",
           f"세션이 지금: {now}",
           f"세션의 마지막 답: {_plain(answer, 550) or '없음'}",
           f"답을 기다리는 결정 카드: {cards}",
           f"머지 요청: {merge}",
           *([f"너의 이름: {name}"] if name else []),
           *([f"방금 네가 못 알아들은 말: {missed}번(소리는 났는데 글이 안 됐다)"] if missed else []),
           "이 통화에서 오간 말:"]
    room = LIMIT - len("\n".join(out)) - 1
    said = []
    for line in reversed(list(lines)):
        got = _said(line)
        room -= len(got) + 1
        if room < 0:
            break
        said.append(got)
    out += said[::-1] or ["(아직 없음)"]
    return "\n".join(out)[:LIMIT]


def session_done(conn, iid, seen):
    """`(seen, 글 또는 None)`. `seen` 은 `(기록 파일, mtime_ns, 크기, 마지막으로 본 턴 끝)` 이다. None 으로 부르면 지금을 바탕으로만 잡는다.
    새로 끝난 턴이면 그 턴의 마지막 답. 턴 끝 시각이 본 것보다 늦을 때만이라 같은 턴도, 옛 세션의 턴도 두 번 알리지 않는다."""
    got = _newest(_sessions(conn, iid))
    if got is None:
        return seen or ("", 0, 0, ""), None
    _, path, st = got
    mark = (path, st.st_mtime_ns, st.st_size)
    if seen and mark == seen[:3]:
        return seen, None
    ended = [t for t in transcript.turns(transcript.tail_rows(path)) if t["end"] and not t["end"].get("note")]
    last = max(ended, key=lambda t: t["end"]["ts"], default=None)
    end = last["end"]["ts"] if last else ""
    if seen is None:
        return (*mark, end), None
    if end <= seen[3]:
        return (*mark, seen[3]), None
    return (*mark, end), _plain(last["last_say"], ANSWER_MAX) or None

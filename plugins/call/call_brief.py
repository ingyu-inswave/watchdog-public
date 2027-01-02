"""앞 담당에게 물을 때마다 주는 「상태 한 장」과 「세션의 턴이 끝났나」(이슈 #20871 설계 4.2, 4.6). 읽기만 한다.

앞 담당의 말은 소리가 되므로, 세션과 이슈에서 온 글은 경로·커밋 번호·도구 이름을 여기서 말로 바꾸거나 뺀다. 담당은 읽은 낱말을 그대로 말하니
이 파일이 짓는 글에는 「세션」을 쓰지 않는다."""
import json
import os
import re
import time

import call_world
import calllog
import pan_ledger
import tracker
import transcript

LIMIT = 6000
TALK_MIN = 1500         # 이 통화의 말에 남기는 자리
PAST = 8                # 지난 통화의 끝말, 최근에 정한 것
MEAN_MAX = 300          # 한 차례의 뜻(방은 400자를 넘는 뜻을 안 세운다)
ANSWER_MAX = 1500       # `session_done` 이 돌려주는 답

_MERGE = {"waiting": "머지 차례를 기다림", "approved": "승인됨, 차례를 기다림", "running": "게이트 시험 중", "merged": "합쳐짐", "failed": "머지 실패",
          "canceled": "머지 취소됨"}
_TOOL = {"Bash": "명령을 돌리는 중", "Read": "파일을 읽는 중", "Grep": "파일을 읽는 중", "Glob": "파일을 읽는 중", "Edit": "코드를 고치는 중",
         "Write": "코드를 고치는 중", "Agent": "하위 작업 도는 중", "Task": "하위 작업 도는 중", "WebFetch": "자료를 찾는 중",
         "WebSearch": "자료를 찾는 중"}
_NOW = {"busy": "일하는 중", "card": "사람에게 물어 놓고 답을 기다리는 중", "perm": "권한 허락을 기다리는 중", "perm_term": "권한 허락을 기다리는 중",
        "wait": "답을 기다리는 중", "ask": "사람에게 물어 놓고 답을 기다리는 중", "idle": "마지막 일을 끝내고 쉬는 중", "held": "멈춰 있음",
        "limit": "계정 한도에 걸려 멈춤", "gone": "지금 하는 일 없음", "new": "막 시작함", "waking": "준비하는 중", "shell": "명령이 도는 중",
        "still": "기다리는 중"}
_HAND = {"hold": "곧 시작함", "held": "아직 시작 안 함. 사람이 정하기를 기다림", "sent": "시작함", "dropped": "취소함", "failed": "시작 못 함"}
# 뒤의 말이 이어받은 말 — 자리(`hand`)만 보면 「취소함」이나 「시작함」이라 담당이 두 가지 일로 센다
_WAY = {"swap": "뒤의 말로 이어져 따로 시작 안 함", "swapsent": "뒤의 말로 바꿔 시작함", "keep": "바꾸지 않기로 함. 앞서 한 말 그대로"}

_UNREAD = "못 읽었다"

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


def _clean(text, limit):
    """거름(`call_world.scrub`). `_plain` 이 볼 만큼만 거르되 줄은 끝까지 넣는다 — 잘린 비밀값은 꼴에 안 걸린다.
    거르지 못하면 글 대신 `_UNREAD` 다."""
    text = str(text or "")
    end = text.find("\n", limit * 3)
    try:
        return call_world.scrub(text if end < 0 else text[:end])
    except call_world.Unscrubbed:
        return _UNREAD


def _safe(text, limit):
    """상태 한 장에 싣는 남의 글은 이것으로만 — 걸러서 말로 바꾼다."""
    return _plain(_clean(text, limit), limit)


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


def told(rows, turn):
    """그 턴의 답 — 턴을 끝내려고 쓴 글을 모두 잇는다. 마치려던 턴을 훅이 되돌리면 세션은 한마디를 더 쓰고, 그 끝 글만 읽으면 사람이 물은 것의
    답이 묻힌다(2027-01-01 통화 13). 끝내려던 글이 없으면 마지막 글이다. 한도나 로그인 끊김 안내는 세션의 답이 아니다 — 멈췄다는 말은 `call_wait` 가 한다."""
    errs = {r.get("uuid") for r in rows if r.get("isApiErrorMessage") is True}
    ends = {r.get("uuid") for r in rows if r.get("type") == "assistant" and (r.get("message") or {}).get("stop_reason") == "end_turn"}
    says = [e for e in turn["entries"] if e["t"] == "say" and e["uuid"] not in errs]
    return "\n".join(e["text"] for e in says if e["uuid"] in ends or e is says[-1])


def _session(conn, iid, registry):
    """(세션이 지금 하는 일, 마지막 답). 산 세션이 있으면 그것, 없으면 가장 늦게 쓴 것."""
    sids = _sessions(conn, iid, registry)
    live = {r.get("sid"): r for r in registry or ()}
    got = _newest([s for s in sids if s in live]) or _newest(sids)
    if got is None:
        return ("기록이 아직 없음" if sids else "아직 시작 안 함"), ""
    sid, path, _ = got
    rows = transcript.tail_rows(path)
    nl = transcript.now_line(rows, reg=None if registry is None else live.get(sid) or {})
    now = _NOW.get(nl["kind"], "상태를 알 수 없음")
    tool = (nl.get("tool") or {}).get("name")
    if nl["kind"] == "busy" and tool:
        now += f" ({_TOOL.get(tool, '도구를 쓰는 중')})"
    return now, next((a for t in reversed(transcript.turns(rows)) if (a := told(rows, t))), "")


def _means(rows):
    """뜻 줄들을 한 줄로. 빠진 줄(빈 글)은 뺀다."""
    text = " / ".join(t for t in (" ".join((r or "").split()) for r in rows) if t)
    return text if len(text) <= MEAN_MAX else text[:MEAN_MAX - 1] + "…"


def _said(line):
    """오간 말 한 줄. 끼어들기로 끊긴 대답은 들린 데까지만 적는다(`heard` 는 들은 글자 수). 알아들은 뜻(`mean`)이 있으면 함께 적는다 —
    맡긴 것은 받아쓴 글이 아니라 그 뜻이다."""
    text, heard, mine = line.get("text") or "", line.get("heard"), line.get("who") == "me"
    note = ""
    if not mine and heard is not None and heard < len(text):
        if heard <= 0:
            return "너: (대답이 들리기 전에 끊김)"
        text, note = text[:heard], " (여기까지만 들리고 끊김)"
    hand = _WAY.get(line.get("way")) or _HAND.get(line.get("hand"))
    text = " ".join(text.split())
    if len(text) > 200:
        text = text[:199] + "…"
    mean = _means(m.get("t") for m in line.get("mean") or ()) if mine else ""
    if mean:
        note += f" (알아들은 뜻: {mean})"
    return f"{'사람' if mine else '너'}: {text}{note}{f' [{hand}]' if hand else ''}"


def _card(d):
    """기다리는 결정 하나 — 제목, 보기 넷, 권하는 쪽. 권하는 쪽은 자르기 전의 글에서 읽는다(꼬리의 「(권장)」이 잘려 나간다)."""
    try:
        opts = [str(o) for o in json.loads(d["options"] or "[]")]
    except (ValueError, TypeError):
        opts = []
    rec = next((i for i, o in enumerate(opts, 1) if "(권장)" in o), d["default_opt"])
    shown = opts[:4]
    out = _safe(d["title"], 120)
    if shown:
        out += " — 보기: " + " ".join(f"{i}) {_safe(o, 110)}" for i, o in enumerate(shown, 1))
    if isinstance(rec, int) and 1 <= rec <= len(shown):
        out += f" 권하는 쪽: {rec}"
    return out


def _decided(conn, ids):
    """사람이 그 자리에서 고른 것만, 최근 것부터 `PAST` 개. 기본값으로 저절로 정해진 것은 「이 사람이 정한 것」이 아니다."""
    rows = [d for i in ids for d in tracker.decisions(conn, i, state="answered") if d["answer"] and d["answered_by"] not in tracker.UNPICKED_BY]
    rows.sort(key=lambda d: (d["answered_at"] or "", d["id"]), reverse=True)
    return [f"{(d['answered_at'] or '')[5:10]} {_safe(d['title'], 70)} → {_safe(d['answer'], 90)}" for d in rows[:PAST]]


def _past(conn, iid):
    """`(시각, 줄들)` — 끝난 통화 가운데 마지막 것의 끝말. 걸자마자 이 통화의 행이 서므로 끝난 것만 고른다."""
    for call in reversed(calllog.calls(conn, iid)):
        if not call["ended"]:
            continue
        out = []
        for line in call["lines"]:
            mine = line["who"] == "me"
            full = calllog.spoken([line]) if mine else line["text"]
            heard = None if mine else line["heard"]             # 안 들린 대답은 한 말이 아니다
            if full[:heard].strip() and (said := _clean(full, 110)[:heard]):
                out.append(f"{'사람' if mine else '너'}: {_plain(said, 110)}")
        if out:
            return call["started"][5:16].replace("T", " "), out[-PAST:]
    return "", []


def _pans(body):
    pans = pan_ledger.parse_ledger(body) or ()
    return " / ".join(f"{p.k}{' ' + _safe(p.title, 40) if p.title else ''}({ {'': '손대지 않음', '?': '상태 모름'}.get(p.state, p.state)})"
                      for p in pans)[:600]


def _world(world, at, rows):
    """관제소 전체 두 줄. `rows` 는 처리 중의 이름을 몇까지 싣나(내 차례는 넷까지)."""
    groups = (world or {}).get("groups")
    if not groups or at - world["at"] > call_world.STALE_S:
        return ["관제소 전체: 아직 못 읽었다(없다는 뜻이 아니다)"]
    out = []
    for key, name, most in (("run", "처리 중", 6), ("me", "내 차례", 4)):
        got, names = groups[key], []
        for r in got["rows"][:min(rows, most)]:
            fact = f"({_safe(r['fact'], 40)})" if key == "me" and r["fact"] else ""
            names.append((f"#{r['iid']} " if r["iid"] is not None else "") + _safe(r["title"], 70) + fact)
        tail = ": " + " / ".join(names) if names else "" if got["n"] else ": 없음"      # 자리가 없어 이름을 뺀 것은 「없음」이 아니다
        out.append(f"관제소 전체, {name} {got['n']}건{tail}")
    return out


def _elsewhere(conn, ids):
    """다른 이슈에서 기다리는 결정 한 줄, 없으면 빈 목록."""
    total, shown, more = call_world.waiting_elsewhere(conn, ids)
    if not total:
        return []
    names = " / ".join(f"#{i} {_safe(title, 40)}" + (f"({n}건)" if n > 1 else "") for i, title, n in shown)
    return [f"다른 이슈에서 이 사람의 답을 기다리는 결정(화면에서만 답한다): {total}건 — {names}" + (f" / 외 이슈 {more}곳" if more else "")]


def sheet(conn, iid, *, lines, agents, registry, name="", missed=0, pending=(), wait="", world=None, now=None):
    """상태 한 장(`LIMIT` 자까지). `registry` 는 `sessguard.shown_rows()` 의 행, 못 읽었으면 None(세션 상태는 「알 수 없음」).
    `agents` 는 제공자 쪽과 인자를 맞춘 것이다 — 살아 있나의 정본은 등록부라 읽지 않는다. `missed` 는 소리는 났는데 글이 안 된 말의 수, `pending` 은
    아직 세션에 안 맡긴 뜻의 글들, `wait` 는 맡긴 일이 지금 어떤가의 글, `world` 는 `call_world.World.now()`, `now` 는 epoch 초다.
    자리가 모자라면 지난 통화, 최근에 정한 것, 관제소 전체의 이름, 마지막 답의 차례로 줄이고, 이 통화의 말은 오래된 것부터 뺀다."""
    at = time.time() if now is None else now
    t = time.localtime(at)
    row = tracker.get(conn, iid) or {}
    ids = tracker.talk_ids(conn, iid)
    summary = next((s["body"] for s in tracker.summaries_for(conn, iid) if s["state"] == "done" and s["body"]), "") or row.get("body")
    doing, answer = _session(conn, iid, registry)
    answer = _clean(answer, ANSWER_MAX)
    open_ = tracker.unanswered_decisions(conn, iid)
    cards = "없음" if not open_ else f"{len(open_)}건 — " + " // ".join(_card(d) for d in open_[:3])
    others = _elsewhere(conn, ids)
    merges = [m for i in ids for m in tracker.merge_reqs_for(conn, i)]
    merge = "없음" if not merges else f"{len(merges)}건, 최근 것부터 " + ", ".join(
        f"{m['repo']} {_MERGE.get(m['state'], m['state'])}" for m in sorted(merges, key=lambda m: -m["id"])[:3])
    pans, decided, (when, past) = _pans(row.get("body") or ""), _decided(conn, ids), _past(conn, iid)
    head = ["[상태 한 장]",
            f"지금: {t.tm_mon}월 {t.tm_mday}일 {'월화수목금토일'[t.tm_wday]}요일 {t.tm_hour:02d}:{t.tm_min:02d}",
            *([f"너의 이름: {name}"] if name else []),
            f"이 통화의 이슈: {_safe(row.get('title'), 120)}",
            f"처음에 정한 일(지금과 다를 수 있다): {_safe(summary, 500) or '없음'}",
            *([f"판: {pans}"] if pans else []),
            f"네 작업은 지금: {doing}"]
    foot = [*([f"방금 네가 못 알아들은 말: {missed}번(소리는 났는데 글이 안 됐다)"] if missed else []),
            *([f"네가 맡은 일은 지금: {wait}"] if wait else []),
            *([f"아직 안 맡긴 뜻: {waits}"] if (waits := _means(pending)) else []),
            "이 통화에서 오간 말:"]
    cut = {"past": len(past), "decided": len(decided), "rows": 6, "answer": 1400}

    def fixed():
        kept = decided[:cut["decided"]]
        return "\n".join([*head,
                          f"네가 마지막에 한 말(작업 결과): {_plain(answer, cut['answer']) or '없음'}",
                          f"이 이슈에서 답을 기다리는 결정 카드(화면에서만 답한다): {cards}",
                          *others,
                          *([f"최근에 이 사람이 정한 것: {' // '.join(kept) or '없음'}"] if kept or not decided else []),
                          f"머지 요청: {merge}",
                          *_world(world, at, cut["rows"]),
                          *([f"지난 통화({when})의 끝말:", *past[-cut["past"]:]] if cut["past"] else []),
                          *foot])

    text = fixed()
    while len(text) + 1 > LIMIT - TALK_MIN:
        key = next((k for k in ("past", "decided", "rows") if cut[k]), "answer")
        if key == "answer" and cut[key] <= 200:
            break
        cut[key] -= 200 if key == "answer" else 1
        text = fixed()
    room = LIMIT - len(text) - 1
    said = []
    for line in reversed(list(lines)):
        got = _said(line)
        room -= len(got) + 1
        if room < 0:
            break
        said.append(got)
    return "\n".join([text, *(said[::-1] or ["(아직 없음)"])])[:LIMIT]


def session_done(conn, iid, seen):
    """`(seen, 글 또는 None)`. `seen` 은 `(기록 파일, mtime_ns, 크기, 마지막으로 본 턴 끝)` 이다. None 으로 부르면 지금을 바탕으로만 잡는다.
    새로 끝난 턴이면 그 답. 그사이 둘이 끝났으면 둘 다 잇는다. 턴 끝 시각이 본 것보다 늦을 때만이라 같은 턴도, 옛 세션의 턴도 두 번 알리지 않는다."""
    got = _newest(_sessions(conn, iid))
    if got is None:
        return seen or ("", 0, 0, ""), None
    _, path, st = got
    mark = (path, st.st_mtime_ns, st.st_size)
    if seen and mark == seen[:3]:
        return seen, None
    rows = transcript.tail_rows(path)
    # 사람이 끊은 턴의 글은 하다 만 말이지 답이 아니다
    ended = sorted((t for t in transcript.turns(rows) if t["end"] and not t["end"].get("note") and t["end"].get("why") != "interrupt"), key=lambda t: t["end"]["ts"])
    end = ended[-1]["end"]["ts"] if ended else ""
    if seen is None:
        return (*mark, end), None
    new = [a for t in ended if t["end"]["ts"] > seen[3] and (a := told(rows, t))]
    return (*mark, max(end, seen[3])), _safe("\n".join(new), ANSWER_MAX) or None

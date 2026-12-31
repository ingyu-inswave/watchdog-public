"""지난 회의의 요점과 할 일을 다른 화면에 내주는 제공자(`meeting_sheet`, 이슈 #20789,
`specs/2026-12-29-premeet-20789-design.md` 3.2) — 「지난번 이야기」가 읽는다. 플러그인끼리는 import 하지 않아서 자리를 거친다.

쓰는 것은 고객 화면의 `choose`·`undo` 둘뿐이고(계약은 `picks` 의 같은 이름) 나머지는 읽기만 한다. 고객 일인지는 부른 쪽이 `titles()` 의 `text` 로 정하고, 정한 회의록들을 `sheets()` 에 한 번에 넘긴다 — 한
화면에 수십 건이라 이슈 표와 산 세션은 한 번만 읽고, 할 일은 `picks` 가 기억한 것을 읽으며 원문(`raw.txt`)은 열지 않는다.

`titles()` 는 새것부터 `[{"id","at","title","text","who","ready","parts"}]` 다. `at` 은 녹음한 때(모르면 회의록 id 의 때)의
`YYYY-MM-DDTHH:MM`, `text` 는 고객을 가릴 글(파일 제목, 주제, 첫 머리글), `ready` 는 정리가 끝났나다. `parts` 는 합친
회의록에 든 id 들(나뉜 것과 거기 들어간 다른 합친 것)이다 — 그 회의록들은 목록에 없지만 거기서 만든 이슈의 출처는 그대로다.

`sheets(mids, conn)` 은 `mids` 차례대로 `[{"id","at","title","who","topic","decisions","items","left"}]` 이고 모르는 id 는
빠진다. `topic` 은 `notes.md` 머리의 「주제」 줄(없으면 meta 의 `subject`, 둘 다 없으면 빈 글)이다 — `subject` 는 흔히 제목이 곧
그것이라 한 줄 요약은 그 줄에 있다. `items` 의 줄은 `{"k","text","owner","g","act","issue","used","field","done"}` 이고 재정리로 짝을 잃었어도
골라 둔 것은 `k` 를 비워 뒤에 든다. `left` 는 아직 고를 내 몫과 담당 미정의 수다."""
import re
import time

import apprec
import join
import meetings
import picks
import reply

choose, undo = picks.choose, picks.undo         # 고객 화면의 할 일 줄이 회의록 화면과 같은 기록에 적는다
_HEADS = {}         # notes.md 자리 → (서명, 첫 머리글) — 목록은 회의록이 수백 건이어도 바뀐 것만 다시 읽는다
_HEADING = re.compile(r"^(#+)\s+(.*)$")
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+(.*)$")
_RULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")        # 절 사이의 가로줄(`---`)
_STAMP = re.compile(r"\s*\[⏱[^\]]*\]")
_NONE = re.compile(r"^(?:해당\s*)?없(?:음|다)\.?$")
_TOPIC = re.compile(r"^주제\s*[:：](.*)$")
_OPEN = re.compile(r"미결|미정")        # 「미결정 사항」에도 「결정」이 든다
_DECIDED = re.compile(r"결정\s*(?:사항|된)|결정$")     # 정한 것을 모은 절의 이름 — 「배포 방식 결정 논의」 같은 안건과 가른다
_SEPARATOR = re.compile(r"^\|(?=.*-)[\s|:-]+$")        # 표의 머리와 본문 사이 줄


def _head(mid):
    """`notes.md` 의 첫 머리글(`#` 은 뗀다), 없으면 빈 글."""
    path = picks._path(mid, "notes.md")
    sig = picks._sig(path)
    hit = _HEADS.get(path)
    if hit and hit[0] == sig:
        return hit[1]
    lines = (meetings.read_text(mid, "notes.md") or "").splitlines()
    got = next((t for line in lines if line.startswith("#") and (t := line.lstrip("#").strip())), "")
    if sig is not None:
        _HEADS[path] = (sig, got)
    return got


def _names(meta, head):
    """`(주제, 사람이 보는 제목)`. 제목은 `meetings._subject_of` 와 같은 규칙이고, 기억한 머리글을 받아 파일을 다시 읽지 않는다."""
    subject = (meta.get("subject") or "").strip()
    return subject, subject or head[:40] or meta.get("title") or ""


def _at(mid, meta):
    """회의 때. 녹음한 때가 먼저인 까닭은 늦게 올린 녹음이 올린 날의 회의로 서지 않게다. 합친 회의록은 맨 앞 녹음의 때다."""
    if join.load(mid):
        return time.strftime("%Y-%m-%dT%H:%M", time.localtime(join.start_of(mid, meta)[0]))
    for text, form in ((apprec.doc_at(meta), "%y%m%d_%H%M%S"), (mid[:15], "%Y%m%d-%H%M%S")):
        try:
            return time.strftime("%Y-%m-%dT%H:%M", time.strptime(text, form))
        except ValueError:
            continue
    return ""


def _texts(mid, meta):
    """`(사람이 보는 제목, 고객을 가리는 글)`."""
    head = _head(mid)
    subject, title = _names(meta, head)
    return title, " / ".join((meta.get("title") or "", subject, head))


def title(mid):
    """회의록 하나의 `{"id","title","text"}`, 없으면 None — 한 건만 볼 때 목록(`titles`)을 통째로 읽지 않게. 목록에 안 서는 것은 여기도 같다:
    합친 회의록에 든 것이면 합친 것의 줄(다른 `id`)이고, 되돌린 합친 회의록이면 None 이다."""
    mid = join.parent(mid) or mid
    if join.closed(mid):
        return None
    meta = meetings.load_meta(mid)
    if meta is None:
        return None
    said, text = _texts(mid, meta)
    return {"id": mid, "title": said, "text": text}


def titles():
    out, inside = [], {}
    for part, head in sorted(join._up().items()):
        inside.setdefault(head, []).append(part)
    for meta in meetings.shown_meetings():
        mid = meta["id"]
        said, text = _texts(mid, meta)
        out.append({"id": mid, "at": _at(mid, meta), "title": said, "text": text,
                    "who": meetings._who(mid), "ready": meta.get("status") == "완료", "parts": inside.get(mid, [])})
    return sorted(out, key=lambda r: (r["at"], r["id"]), reverse=True)


def _topic_line(notes):
    """첫 `##` 절 앞 머리의 「주제」 줄 — 정리 규칙(`meeting-notes.md`)이 `- **주제**: …` 로 적는다. 없으면 빈 글."""
    for line in notes.splitlines():
        head = _HEADING.match(line)
        if head and len(head.group(1)) >= 2:
            break
        bullet = _BULLET.match(line)
        got = _TOPIC.match(meetings.strip_emphasis(bullet.group(1) if bullet else line.strip()))
        if got:
            return got.group(1).strip()
    return ""


def _section(notes, named):
    """제목(굵은 글씨를 벗긴 것)이 `named` 에 맞는 첫 `##` 절의 줄들, 그런 절이 없으면 None. 「미결」·「미정」 머리글은 건너뛴다."""
    level, body = 0, []
    for line in notes.splitlines():
        head = _HEADING.match(line)
        if level:
            if head and len(head.group(1)) <= level:
                break
            body.append("" if head or _RULE.match(line) else line.strip())
        elif head and len(head.group(1)) >= 2:
            name = meetings.strip_emphasis(head.group(2)).strip()
            if named.search(name) and not _OPEN.search(name):
                level = len(head.group(1))
    return body if level else None


def _listed(body):
    """표의 본문 행을 글머리 줄로 바꾼다(빈 칸을 뺀 칸들을 「 · 」로 잇는다). 머리 행과 가름 줄은 비운다. 머리 행은 표의 첫 줄뿐이다 —
    `-` 만 든 빈 행 앞의 진짜 행까지 머리로 보면 정한 것이 사라진다."""
    out = []
    for i, line in enumerate(body):
        if not line.startswith("|"):
            out.append(line)
        elif _SEPARATOR.match(line) or (not (i and body[i - 1].startswith("|")) and i + 1 < len(body) and _SEPARATOR.match(body[i + 1])):
            out.append("")
        else:
            out.append("- " + " · ".join(c for c in (x.strip() for x in line.strip("|").split("|")) if c))
    return out


def _decisions(notes):
    """결정 절의 글머리 줄과 표 행들, 둘 다 없으면 문단들. 절 이름이 회의록마다 달라, 정한 것을 모은 이름을 먼저 찾고 없으면
    「결정」이 든 첫 절이다."""
    body = _section(notes, _DECIDED)
    if body is None:
        body = _section(notes, re.compile("결정")) or []
    body = _listed(body)
    got = [m.group(1) for m in map(_BULLET.match, body) if m] or [" ".join(p.split()) for p in "\n".join(body).split("\n\n")]
    clean = (meetings.strip_emphasis(_STAMP.sub("", t)).strip() for t in got)
    return [t for t in clean if t and not _NONE.match(t)]


def _todos(mid, conn, mine, legacy, live):
    """`(회의록의 할 일 줄, 짝 잃었지만 골라 둔 줄)`. `legacy` 는 `picks.taken` 의 이 회의록 몫이다."""
    try:
        items, rec, pairs, orphans = picks._read_cached(mid)
    except picks.Broken:        # 기록을 못 읽어도 할 일은 보인다 — 기록이 없는 꼴이다
        items, rec = picks._items(mid), picks._blank()
        pairs, orphans = picks._pair(items, [])

    def todo(k, text, owner, act, issue, used, field, done):
        return {"k": k, "text": text, "owner": owner, "g": picks.whose(owner, mine) if mine else "me",
                "act": act, "issue": issue, "used": used, "field": field, "done": done}

    rows = [todo(r["key"], r["item"]["text"], r["item"]["owner"], r["act"], r["issue"], r["used"], r["field"], r["done"])
            for r in picks._rows(mid, conn, items, pairs, rec, live, legacy)]
    lost = [todo("", r.get("text") or "", r.get("owner") or "", act, issue, used,
                 (r.get("field") or 0) if act == "field" else 0, False)
            for r, issue, act, used in picks._lost_picks(mid, conn, orphans, rec, live)]
    return rows, lost


def _sheet(mid, meta, rows, lost):
    subject, title = _names(meta, _head(mid))
    notes = meetings.read_text(mid, "notes.md") or ""
    return {"id": mid, "at": _at(mid, meta), "title": title, "who": meetings._who(mid),
            "topic": _topic_line(notes) or subject, "decisions": _decisions(notes), "items": rows + lost,
            "left": sum(r["g"] != "ot" and not r["done"] and not r["act"] for r in rows)}


def sheets(mids, conn):
    mine, taken, live = picks.names(conn), picks.taken(conn), reply.live_once()
    out = []
    for mid in mids:
        meta = meetings.load_meta(mid)
        if meta is not None:
            out.append(_sheet(mid, meta, *_todos(mid, conn, mine, taken.get(mid, {}), live)))
    return out

"""`bin/chain` 의 글 꼴(이슈 #1947, spec `specs/2026-11-19-chain-state-design.md` 5.4). `chain_state.build`·`open_chains` 가
돌려준 dict 만 읽는 순수 함수다 — HTTP 도 DB 도 모른다(시험이 서버 없이 잰다)."""
import unicodedata

from chain_words import KIND_RANK, ROLE_WORD, UNKNOWN_LINE, blockers_more, clock_text   # chain_state 를 싣지 않는다 — `bin/chain` 기동(#1955)

TITLE_COL = 48                    # 제목 칸 너비(화면 칸 수) — 상태 말이 같은 줄에 가지런히 선다
CLOSED_WORD = "닫힘"
OUTSIDE_WORD = "바깥"
EMPTY_LIST = "열린 사슬이 없다"
INDENT = "     "                 # 부가 줄(왜·막힌 줄·다시·다음) 들여쓰기 — spec 5.4 예시와 같은 5칸
FOLLOW_WORD = {"push": "push 뒤 자동", "close": "닫으면 자동"}


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _pad(text, cols):
    return text + " " * max(cols - _width(text), 1)


def _next_word(p):
    mark = "자동" if p.get("auto") else FOLLOW_WORD.get(p.get("follow") or "", "")
    extra = [w for w in (mark, p.get("launch") or "") if w]
    return f"#{p['id']} {p.get('title') or ''}" + (f" ({' · '.join(extra)})" if extra else "")


def _work(d):
    """`work`(이슈 #20134 판 B) 가 실려 있고 읽을 수 있고 이슈 둘 이상인 일이면 그 dict, 아니면 None — 일 층이 터졌거나({"error"}) 이슈 하나뿐이면
    사슬 글은 지금 그대로다(판단 31)."""
    w = d.get("work")
    return w if w and "error" not in w and w.get("size", 0) >= 2 else None


def _header(d):
    members, root = d["members"], d["root"]["id"]
    tails = [m["id"] for m in members if m["role"] == "tail" and m["id"] != root]
    head = f"사슬 #{root}" + (" → " + ", ".join(f"#{t}" for t in tails) if tails else "") + f"  ({len(members)}단)"
    if not d.get("done"):
        return head
    w = _work(d)
    if w is not None and not w["end"] and w["blocking"]:         # 사슬은 닫혔는데 일은 아직 — 닫힌 처음 이슈를 끝난 일로 읽게 두지 않는다(판단 28나·44)
        return head + f" · 모두 닫힘 — 일은 아직(막는 것 {blockers_more(w['blocking'])})"
    return head + " · 모두 닫힘"


def _work_line(w):
    """일 줄 한 줄(판단 28나) — 「일: #N · MM-DD HH:MM 시작 · 끝 아직 · 막는 것 #a #b · 남겨 둠 n건 · 이 일 S건」, 끝났으면 「끝 MM-DD HH:MM」(막는 것 없음)."""
    parts = [f"일: #{w['first']['id']}", f"{clock_text(w['start'])} 시작"]
    if w["end"]:
        parts.append(f"끝 {clock_text(w['end'])}")
    else:
        parts += ["끝 아직", "막는 것 " + " ".join(f"#{i}" for i in w["blocking"])]
    return " · ".join(parts + [f"남겨 둠 {len(w['left'])}건", f"이 일 {w['size']}건"])


def format_chain(d):
    """`chain_state.build` 결과 하나 → 사슬 상태 글(spec 5.4 「watchdog chain 1653」 꼴). 줄: 머리, 구성원마다 한 줄(`▸` 는 부른
    이슈), 열린 구성원 아래 왜·막힌 줄·다시·다음. 막힌 줄·다시는 비면 줄을 싣지 않는다."""
    opened = {o["id"]: o for o in d["open"]}
    lines = [_header(d)]
    w = _work(d)
    if w is not None:
        lines.append(_work_line(w))
    for m in d["members"]:
        o = opened.get(m["id"])
        if o is None:
            if m["state"] != "done":
                status = m["state"]
            else:
                status = CLOSED_WORD + (f"({m['end']})" if m.get("end") else "")
        else:
            status = " · ".join(w for w in (ROLE_WORD.get(m["role"], m["role"]), o["word"]) if w)
        if m.get("outside"):
            status += f" · {OUTSIDE_WORD}"
        mark = "▸ " if m.get("cur") else "  "
        label = "#%d %s" % (m["id"], m.get("title") or "")
        lines.append(f"{mark}{_pad(label, TITLE_COL)}{status}")
        if o is None:
            continue
        when = clock_text(o.get("at"))
        lines.append(f"{INDENT}왜: {o['why']}" + (f" ({when})" if when else ""))
        if o.get("miss"):
            lines.append(f"{INDENT}막힌 줄: {o['miss']}")
        if o.get("restart"):
            lines.append(f"{INDENT}다시: {o['restart']}")
        if o.get("handoff"):
            lines.append(f"{INDENT}인계: {o['handoff']}")
        nxt = o.get("next") or []
        lines.append(f"{INDENT}다음: " + (" → ".join(_next_word(p) for p in nxt) if nxt else "(없음)"))
    if d.get("live_unknown"):
        lines.append(UNKNOWN_LINE)
    return "\n".join(lines)


def head_item(c):
    """사슬을 대표하는 열린 구성원 — 꼬리와 끊긴 중간 가운데 `open_chains` 정렬과 같은 잣대(갈래 순, 같으면 큰 id)로 앞선 것.
    CLI 목록(`format_list`)과 이슈 화면 「사슬」 보기(`chain_view`, 이슈 #1956)가 함께 부른다 — 둘이 다른 줄 머리를 고를 길이 없다."""
    items = list(c["tails"]) + list(c["broken_mid"])
    return min(items, key=lambda o: (KIND_RANK.get(o["kind"], 3), -o["id"])) if items else None


def chain_span(c):
    """사슬 칸 글 — `#시작` 에 시작이 아닌 꼬리를 `→#꼬리,#꼬리` 로 잇는다(`#1649→#1653`). 사슬이 이슈 하나면 `#시작` 뿐이다."""
    root = c["root"]["id"]
    ends = [t["id"] for t in c["tails"] if t["id"] != root]
    return f"#{root}" + ("→" + ",".join(f"#{t}" for t in ends) if ends else "")


def list_line(c):
    """`open_chains` 항목 하나 → 목록 한 줄(`끊김 #1653  사슬 #1649→#1653 · 왜`). 대표 구성원이 없으면 None."""
    it = head_item(c)
    if it is None:
        return None
    return f"{it['word']} #{it['id']}  사슬 {chain_span(c)} · {it['why']}"


def format_list(chains):
    """`open_chains` 결과 → 사슬 하나에 한 줄(`list_line`). 줄 머리가 갈래 낱말이다."""
    lines = [ln for ln in (list_line(c) for c in chains) if ln is not None]
    return "\n".join(lines) if lines else EMPTY_LIST

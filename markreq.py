"""화면 마킹 요청의 본문 꼴(이슈 #20442) — 팀원이 화면에 찍은 마크를 관제소 담당자에게 보내는 이슈의 본문을 짓고 읽는다.

보내는 쪽(`body`)과 받는 카드(`parse`)가 같은 모듈이라 꼴이 한 곳에 있다. 마크마다::

    ### 1
    > 메모 첫 줄
    > 메모 둘째 줄

    화면: /issues (이슈) · 1280×900
    자리: div.rows > a:nth-child(3)
    글: 「누른 곳의 글」
    좌표: 10,20 · 300×40
    그림: mark-20261215-170102-1.jpg
    그림에서 입력칸 2곳의 값을 가렸다

마크 사이는 빈 줄 하나다. 메모는 줄마다 `> ` 를 붙여 본문 줄(`화면:`·`팀 포털 마크:` 따위)을 흉내 내지 못하게 한다. `화면`~`좌표` 줄은
`inbox.mark_body` 그대로다. 그림이 없으면 `그림 없음(사람이 뺐다)`·`그림 없음(찍지 못했다)`. 팀 포털 마크는 그림 줄 대신
`찍은 사람: <login> · <when>` 과 `팀 포털 마크: #<번호>`(`teammarks._BODY_MARK_RE` 가 읽는다)다.

자리가 둘 이상인 마크(이슈 #20568)는 메모 뒤가 `inbox.mark_body(…, places=, screens=)` 의 꼴이다 — `화면 k:`(화면이 하나면 `화면:`) 아래
`자리 n:` 과 두 칸 들여 쓴 `글`·`좌표`·`메모`·`그림` 줄이 온다. 자리가 하나면 언제나 위의 옛 꼴이다: 옛 담당자 콘솔이 그 꼴만 카드로 읽는다.

`parse` 는 읽은 마크로 `body` 를 다시 지어 받은 글과 한 글자라도 다르면 None 이다 — 사람이 고친 본문, 메모로 꾸민 가짜 마크, 다른 길로 온 글은
카드가 마크로 믿지 않는다.
"""
import re

import inbox

PIC_USER = inbox.MARK_PIC_USER
PIC_FAIL = inbox.MARK_PIC_FAIL
_NOPIC_LINE = {"user": PIC_USER, "fail": PIC_FAIL}
_NOPIC_OF = {v: k for k, v in _NOPIC_LINE.items()}

_HEAD_RE = re.compile(r"^### ([1-9][0-9]*)$")
_SCREEN = r"(\S*)(?: \((.*)\))?(?: · ([0-9]+)×([0-9]+))?$"
_SCREEN_RE = re.compile(r"^화면: " + _SCREEN)
_SCREEN_N_RE = re.compile(r"^화면 [1-9][0-9]?: " + _SCREEN)       # 번호가 맞는지는 다시 지어 견줄 때 드러난다
_PLACE_RE = re.compile(r"^자리: (.+)$")
_TEXT_RE = re.compile(r"^글: 「(.*)」$")
_RECT_RE = re.compile(r"^좌표: (-?[0-9]+),(-?[0-9]+) · (-?[0-9]+)×(-?[0-9]+)$")
_PLACE_N_RE = re.compile(r"^자리 ([1-9][0-9]?): (.+)$")
_WIN_RE = re.compile(r"^(좌표: .+) · (셸 )?창 ([0-9]+)×([0-9]+)$")
_NOTE_RE = re.compile(r"^메모: (.+)$")
_PIC_RE = re.compile(r"^그림: (\S+)$")
_MASK_RE = re.compile(r"^그림에서 입력칸 ([0-9]+)곳의 값을 가렸다$")
_WHO_RE = re.compile(r"^찍은 사람: (\S+) · (.*)$")
_PORTAL_RE = re.compile(r"^팀 포털 마크: #([0-9]+)$")


def title(marks):
    """이슈 제목 — 첫 메모의 첫 줄, 자리가 둘 이상이면 앞에 「3곳 · 」."""
    first = (marks[0].get("memo") or "").strip().partition("\n")[0].strip() if marks else ""
    n = sum(map(count, marks))
    return f"{n}곳 · {first}" if n > 1 else first


def count(m):
    """마크에 든 자리 수."""
    return len(m.get("places") or [m])


def lone(p, screen):
    """자리 하나 → 옛 꼴의 일곱 칸(path·title·vw·vh·selector·excerpt·rect). 창 크기는 좌표를 잰 창의 것이다: 셸 틀의 자리는 셸 창, 다른 크기의 창에서
    찍은 자리는 그 창. 옛 `parse` 가 좌표 줄의 `· 셸 창` 꼬리를 모른다. 끌어 고른 자리는 선택자 앞에 그 말이 든다."""
    vw, vh = p["shell"] or p["win"] or (screen["vw"], screen["vh"])
    return {"path": screen["path"], "title": screen["title"], "vw": vw, "vh": vh, "selector": inbox._place_head(p) if p["selector"] else "",
            "excerpt": p["excerpt"], "rect": p["rect"]}


def _size(w, h):
    w, h = int(w or 0), int(h or 0)
    return (w, h) if w and h else (0, 0)


def _norm_places(m):
    """자리 여럿인 마크 → (자리 목록, 화면 목록). 자리가 든 화면만 남겨 0 부터 다시 센다 — 본문이 그렇게 센다. 본문에 안 실리는 칸은 비운다."""
    ps = sorted(m["places"], key=lambda p: p["n"])
    used = sorted({p["s"] for p in ps})
    if used[0] < 0 or used[-1] >= len(m["screens"]):
        raise ValueError("자리의 화면이 없다")
    screens = []
    for k in used:
        c = m["screens"][k]
        vw, vh = _size(c.get("vw"), c.get("vh"))
        screens.append({"path": str(c["path"] or ""), "title": str(c.get("title") or ""), "vw": vw, "vh": vh})
    out = []
    for p in ps:
        sel = str(p["selector"] or "")
        rect = tuple(int(v) for v in p["rect"]) if sel and p["rect"] else None
        shell, win = (tuple(int(v) for v in p[k]) if rect and p[k] else None for k in ("shell", "win"))
        out.append({"n": int(p["n"]), "s": used.index(p["s"]), "kind": str(p["kind"]), "selector": sel, "excerpt": str(p["excerpt"] or "") if sel else "",
                    "rect": rect, "note": str(p["note"] or ""), "shell": shell, "win": None if shell else win, "pic": str(p["pic"] or ""),
                    "nopic": str(p["nopic"] or ""), "masked": int(p["masked"] or 0) if p["pic"] else 0})
    return out, screens


def _norm(m):
    """마크 dict → 열쇠를 다 채우고 꼴이 하나로 정해진 사본. 본문에 실리지 않는 칸은 비운다(화면 전체의 발췌·좌표, 포털 아닌 마크의 찍은 사람).
    자리가 둘 이상이면 `places`·`screens` 가 더 들고 나머지 칸은 첫 자리를 비춘다."""
    if count(m) > 1:
        places, screens = _norm_places(m)
        p = places[0]
        one = {**lone(p, screens[p["s"]]), "memo": m.get("memo"), "pic": p["pic"], "nopic": p["nopic"], "masked": p["masked"]}
        return {**_norm(one), "places": places, "screens": screens}
    selector = str(m.get("selector") or "")
    rect = m.get("rect")
    vw, vh = _size(m.get("vw"), m.get("vh"))
    portal = int(m.get("portal") or 0)
    out = {"memo": str(m.get("memo") or ""), "path": str(m.get("path") or ""), "title": str(m.get("title") or ""), "vw": vw, "vh": vh,
           "selector": selector, "excerpt": str(m.get("excerpt") or "") if selector else "",
           "rect": tuple(int(v) for v in rect) if selector and rect else None,
           "pic": "", "nopic": "", "masked": 0, "login": "", "when": "", "portal": portal}
    if portal:
        out.update(login=str(m.get("login") or ""), when=str(m.get("when") or ""))
    else:
        out.update(pic=str(m.get("pic") or ""), nopic=str(m.get("nopic") or ""), masked=int(m.get("masked") or 0))
    return out


def _render(ms):
    parts = []
    for k, m in enumerate(ms, 1):
        lines = [f"### {k}", *("> " + t for t in m["memo"].split("\n")), ""]
        if "places" in m:
            places = [{**p, "shot": p["pic"] or p["nopic"]} for p in m["places"]]
            parts.append("\n".join([*lines, inbox.mark_body(m["screens"][0], places=places, screens=m["screens"])]))
            continue
        lines += inbox.mark_body(m).split("\n")
        if m["portal"]:
            lines += [f"찍은 사람: {m['login']} · {m['when']}", f"팀 포털 마크: #{m['portal']}"]
        else:
            lines.append(f"그림: {m['pic']}" if m["pic"] else _NOPIC_LINE[m["nopic"]])
            if m["masked"] > 0:
                lines.append(inbox.MARK_MASKED.format(n=m["masked"]))
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _check(m):
    """`parse` 가 읽어 낼 수 없는 마크면 ValueError — 줄 하나에 실리는 칸이 줄을 넘거나, 그림 상태가 없거나 겹친다. 자리 여럿은 자리마다 본다
    (나머지 어긋남은 `body` 가 도로 읽어 견줄 때 드러난다)."""
    for p in m.get("places", ()):
        if "\n" in p["note"] or "\r" in p["note"]:
            raise ValueError("자리 메모가 한 줄이 아니다")
        _check({**_norm({**lone(p, m["screens"][p["s"]]), "pic": p["pic"], "nopic": p["nopic"]})})
    for f in ("path", "title", "selector", "excerpt", "pic", "login", "when"):
        if "\n" in m[f] or "\r" in m[f]:
            raise ValueError(f"마크의 {f} 가 한 줄이 아니다")
    for f in ("path", "pic", "login"):
        if re.search(r"\s", m[f]):
            raise ValueError(f"마크의 {f} 에 빈칸이 있다")
    if m["portal"]:
        if not m["login"]:
            raise ValueError("포털 마크에 찍은 사람이 없다")
    elif bool(m["pic"]) == bool(m["nopic"]) or (m["nopic"] and m["nopic"] not in _NOPIC_LINE):
        raise ValueError("그림 상태가 하나가 아니다 — pic 이거나 nopic(user·fail) 이어야 한다")


def body(marks):
    """마크 dict 목록 → 이슈 본문. 마크가 없거나 `parse` 가 도로 읽지 못할 마크가 있으면 ValueError(보내는 쪽의 잘못이다)."""
    ms = [_norm(m) for m in marks]
    if not ms:
        raise ValueError("마크가 없다")
    for m in ms:
        _check(m)
    text = _render(ms)
    if parse(text) != ms:
        raise ValueError("본문이 도로 읽히지 않는다")
    return text


def _screen_of(s):
    return {"path": s[1], "title": s[2] or "", "vw": int(s[3] or 0), "vh": int(s[4] or 0)}


def _places_at(lines, i):
    """`lines[i:]` 의 화면과 자리들 → ({"screens", "places"}, 다음 줄 번호), 자리가 둘 이상인 꼴이 아니면 (None, i). 줄의 차례와 화면 번호는
    여기서 안 잰다 — `parse` 가 다시 지어 견줄 때 드러난다."""
    screens, places = [], []
    while i < len(lines) and lines[i]:
        line, i = lines[i], i + 1
        s, p = _SCREEN_RE.match(line) or _SCREEN_N_RE.match(line), _PLACE_N_RE.match(line)
        if s:
            screens.append(_screen_of(s))
        elif p and screens:
            area = p[2].startswith(inbox.MARK_AREA + " ")
            sel = "" if p[2] == inbox.MARK_WHOLE else p[2][len(inbox.MARK_AREA) + 1:] if area else p[2]
            places.append({"n": int(p[1]), "s": len(screens) - 1, "kind": "whole" if not sel else "area" if area else "el", "selector": sel,
                           "excerpt": "", "rect": None, "note": "", "shell": None, "win": None, "pic": "", "nopic": "", "masked": 0})
        elif not (places and line.startswith("  ") and _place_line(places[-1], line[2:])):
            return None, i
    if any(bool(p["pic"]) == bool(p["nopic"]) for p in places):          # 그림 줄이 빠졌거나 겹쳤다 — 사람이 고친 글이다
        return None, i
    if len(places) < 2 or len({p["n"] for p in places}) < len(places):
        return None, i
    return {"places": sorted(places, key=lambda p: p["n"]), "screens": screens}, i


def _place_line(p, line):
    """자리의 칸 줄 하나를 `p` 에 적는다 → 아는 줄인가."""
    w = _WIN_RE.match(line)
    r = _RECT_RE.match(w[1] if w else line)
    if r:
        p["rect"] = tuple(int(v) for v in r.groups())
        if w:
            p["shell" if w[2] else "win"] = (int(w[3]), int(w[4]))
        return True
    if line in _NOPIC_OF:
        p["nopic"] = _NOPIC_OF[line]
        return True
    for f, rx in (("excerpt", _TEXT_RE), ("note", _NOTE_RE), ("pic", _PIC_RE), ("masked", _MASK_RE)):
        t = rx.match(line)
        if t:
            p[f] = int(t[1]) if f == "masked" else t[1]
            return True
    return False


def _mark_at(lines, i, n):
    """`lines[i:]` 의 마크 하나 → (마크 dict, 다음 줄 번호), 꼴이 아니면 (None, i). 줄마다 정해진 자리만 받는다."""
    def at(j):
        return lines[j] if j < len(lines) else None

    if at(i) != f"### {n}":
        return None, i
    i += 1
    memo = []
    while at(i) is not None and at(i).startswith("> "):
        memo.append(at(i)[2:])
        i += 1
    if not memo or at(i) != "":
        return None, i
    if _SCREEN_N_RE.match(at(i + 1) or "") or _PLACE_N_RE.match(at(i + 2) or ""):
        got, i = _places_at(lines, i + 1)
        try:
            return (got and _norm({"memo": "\n".join(memo), **got})), i
        except ValueError:
            return None, i
    s = _SCREEN_RE.match(at(i + 1) or "")
    p = _PLACE_RE.match(at(i + 2) or "")
    if not s or not p:
        return None, i
    i += 3
    m = {"memo": "\n".join(memo), **_screen_of(s),
         "selector": "" if p[1] == inbox.MARK_WHOLE else p[1], "excerpt": "", "rect": None,
         "pic": "", "nopic": "", "masked": 0, "login": "", "when": "", "portal": 0}
    if m["selector"]:
        t = _TEXT_RE.match(at(i) or "")
        if t:
            m["excerpt"], i = t[1], i + 1
        r = _RECT_RE.match(at(i) or "")
        if r:
            m["rect"], i = tuple(int(v) for v in r.groups()), i + 1
    line = at(i) or ""
    who, pic = _WHO_RE.match(line), _PIC_RE.match(line)
    if who:
        pm = _PORTAL_RE.match(at(i + 1) or "")
        if not pm:
            return None, i
        m.update(login=who[1], when=who[2], portal=int(pm[1]))
        return m, i + 2
    if pic:
        m["pic"] = pic[1]
    elif line in _NOPIC_OF:
        m["nopic"] = _NOPIC_OF[line]
    else:
        return None, i
    i += 1
    mk = _MASK_RE.match(at(i) or "")
    if mk:
        m["masked"], i = int(mk[1]), i + 1
    return m, i


def parse(text):
    """본문 → 마크 dict 목록, 이 모듈의 `body` 가 짓지 않았을 글이면 None(한 글자라도 다르면 None).
    마크 dict 열쇠: memo·path·title·vw·vh·selector·excerpt·rect(정수 넷 tuple 또는 None)·pic·nopic(`user`·`fail`·"")·masked·login·when·portal
    (0 이면 포털 마크가 아니다). 없는 값은 빈 글·0·None 이다. 자리가 둘 이상인 마크에만 `places`(n·s·kind·selector·excerpt·rect·note·
    shell·win·pic·nopic·masked)와 `screens`(path·title·vw·vh)가 더 들고, 앞의 칸은 첫 자리를 비춘다."""
    if not isinstance(text, str) or not text:
        return None
    lines = text.split("\n")
    marks, i = [], 0
    while True:
        m, i = _mark_at(lines, i, len(marks) + 1)
        if m is None:
            return None
        marks.append(m)
        if i == len(lines):
            break
        if lines[i] != "":
            return None
        i += 1
    return marks if _render(marks) == text else None

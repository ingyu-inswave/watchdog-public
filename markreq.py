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

`parse` 는 읽은 마크로 `body` 를 다시 지어 받은 글과 한 글자라도 다르면 None 이다 — 사람이 고친 본문, 메모로 꾸민 가짜 마크, 다른 길로 온 글은
카드가 마크로 믿지 않는다.
"""
import re

import inbox

PIC_USER = "그림 없음(사람이 뺐다)"
PIC_FAIL = "그림 없음(찍지 못했다)"
_NOPIC_LINE = {"user": PIC_USER, "fail": PIC_FAIL}
_NOPIC_OF = {v: k for k, v in _NOPIC_LINE.items()}

_HEAD_RE = re.compile(r"^### ([1-9][0-9]*)$")
_SCREEN_RE = re.compile(r"^화면: (\S*)(?: \((.*)\))?(?: · ([0-9]+)×([0-9]+))?$")
_PLACE_RE = re.compile(r"^자리: (.+)$")
_TEXT_RE = re.compile(r"^글: 「(.*)」$")
_RECT_RE = re.compile(r"^좌표: (-?[0-9]+),(-?[0-9]+) · (-?[0-9]+)×(-?[0-9]+)$")
_PIC_RE = re.compile(r"^그림: (\S+)$")
_MASK_RE = re.compile(r"^그림에서 입력칸 ([0-9]+)곳의 값을 가렸다$")
_WHO_RE = re.compile(r"^찍은 사람: (\S+) · (.*)$")
_PORTAL_RE = re.compile(r"^팀 포털 마크: #([0-9]+)$")


def title(marks):
    """이슈 제목 — 첫 메모의 첫 줄, 둘 이상이면 앞에 「3곳 · 」."""
    first = (marks[0].get("memo") or "").strip().partition("\n")[0].strip() if marks else ""
    return f"{len(marks)}곳 · {first}" if len(marks) > 1 else first


def _norm(m):
    """마크 dict → 열쇠를 다 채우고 꼴이 하나로 정해진 사본. 본문에 실리지 않는 칸은 비운다(화면 전체의 발췌·좌표, 포털 아닌 마크의 찍은 사람)."""
    selector = str(m.get("selector") or "")
    rect = m.get("rect")
    vw, vh = int(m.get("vw") or 0), int(m.get("vh") or 0)
    if not (vw and vh):
        vw = vh = 0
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
        lines = [f"### {k}", *("> " + t for t in m["memo"].split("\n")), "", *inbox.mark_body(m).split("\n")]
        if m["portal"]:
            lines += [f"찍은 사람: {m['login']} · {m['when']}", f"팀 포털 마크: #{m['portal']}"]
        else:
            lines.append(f"그림: {m['pic']}" if m["pic"] else _NOPIC_LINE[m["nopic"]])
            if m["masked"] > 0:
                lines.append(f"그림에서 입력칸 {m['masked']}곳의 값을 가렸다")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _check(m):
    """`parse` 가 읽어 낼 수 없는 마크면 ValueError — 줄 하나에 실리는 칸이 줄을 넘거나, 그림 상태가 없거나 겹친다."""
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
    s = _SCREEN_RE.match(at(i + 1) or "")
    p = _PLACE_RE.match(at(i + 2) or "")
    if not s or not p:
        return None, i
    i += 3
    m = {"memo": "\n".join(memo), "path": s[1], "title": s[2] or "", "vw": int(s[3] or 0), "vh": int(s[4] or 0),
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
    (0 이면 포털 마크가 아니다). 없는 값은 빈 글·0·None 이다."""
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

"""API 세션의 상자가 올린 결과 리포트(이슈 #20731) — 확인 수를 관제소가 정하고, 화면을 관제소의 띠와 상자의 글로 가른다.

리포트의 HTML 은 상자가 쓴 글이라 「확인됨 5/5」 라고 적혀 있어도 아무 뜻이 없다. 셀 수 있는 것은 관제소가 상자 밖에 둔 확인(`proofask.outcome`)뿐이다.
- 받을 때(`receive`) 그 셈을 띠로 그려 **파일 맨 앞에 적는다**. 띠가 있는 파일이 곧 상자의 리포트다. 상자가 보낸 바이트는 늘 그 뒤에 서므로 띠를 빼거나 흉내 낼
  수 없고, 뒤 회차가 앞 리포트의 셈을 바꾸지 않으며, 팀 서버를 거쳐 다른 관제소로 가도 따라간다.
- 확인은 리포트가 댄 항목표의 sha256(`dr-ask`, `proof.ask_sum`)이 확인받은 것과 같을 때만 센다. 상자가 그 값을 베껴 적을 수는 있다. 그래서 띠가 무엇을
  확인했는지 항목마다 적는다.
- 제목, 판정, 할 일은 목록과 알림에 글로 나간다. 거기 「확인됨」이 있으면 모두 확인된 때만 받는다(`diff-report` 의 규칙과 같다).
- 열람 화면(`page`)은 상자의 글을 틀(iframe) 안에 둔다. 같은 문서에 두면 그 꾸밈이 띠를 가리거나 덮는다.
- 딸린 묶음의 HTML 도 같은 틀에 둔다(`asset`). 그대로 열면 띠 없는 가짜 리포트를 보일 수 있다.

상자가 올렸는지는 `driver.pins()` 로 안다. 중계(`ar_relay`)만 다는 머리말이고 상자는 못 달거나 못 뗀다."""
import html
import re
import unicodedata

import driver
import issue_report

HEAD = b'<!doctype html><!--wd-box-report-->'
END = b"<!--/wd-box-report-->"
NONE = "독립 확인 없음"
NOTE = "아래 글은 API 세션이 썼다. 확인한 수는 관제소가 센 이 줄만 맞다."
TEXT_MAX = 300                  # 띠에 옮기는 항목과 본 것의 글자 수
_ASK = re.compile(rb'<meta name="dr-ask" content="([0-9a-f]{64})"')
_FONT = "font:13px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans KR',sans-serif"
_WAITING = {"asked": "사람이 확인자를 띄울지 아직 정하지 않았다", "running": "확인자가 아직 돌고 있었다"}
_VERDICT = {"done": "됨", "not_done": "안 됨", "unverified": "확인 못 함"}


def _count(conn, iid, data):
    """받는 지금의 셈 `{"ok", "n", "un", "why", "at", "items"}`. 셀 확인이 없으면 `ok` 가 None 이고 `why` 가 까닭이다."""
    import proofask     # 함수 안 — 발사까지 싣는 모듈이다
    none = {"ok": None, "n": 0, "un": 0, "why": "", "at": "", "items": []}
    got, said = proofask.outcome(conn, iid), _ASK.search(data)
    if got is None:
        return {**none, "why": "독립 확인을 청하지 않았다"}
    if got["state"] != "done":
        return {**none, "why": _WAITING.get(got["state"]) or got["reason"]}
    if said is None or said[1].decode() != got["sum"]:
        return {**none, "why": "이 리포트의 항목표가 확인받은 것과 다르다"}
    ok, n = got["counts"]["done"], got["counts"]["total"]
    return {"ok": ok, "n": n, "un": n - ok + len(got["missing"]), "why": "", "at": got["at"],
            "items": [*((it["id"], it["ask"], _VERDICT.get(it["verdict"], "판정 없음"), it["saw"] or it["why"] or it["reason"] or "") for it in got["items"]),
                      *(("", m, "항목표에 없는 요청", "") for m in got["missing"])]}


# 그려도 자리가 비거나 아예 안 보이는 글자. 유니코드 16 의 `Default_Ignorable_Code_Point` 전부와, 그 밖에 빈 꼴로 그려지는 셋(U+2800 빈 점자,
# U+16FE4 거란 채움, U+1D159 빈 음표)이다. 결합 글자(Mn)를 통째로 막지 않는 것은 악센트를 따로 적은 글도 정상이라서다. 표준 라이브러리에는 이
# 성질이 없다. 띄어쓰기는 빈칸으로 보이니 넣지 않는다.
_UNSEEN = ((0xAD, 0xAD), (0x34F, 0x34F), (0x61C, 0x61C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
           (0x2060, 0x206F), (0x2800, 0x2800), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
           (0x16FE4, 0x16FE4), (0x1BCA0, 0x1BCA3), (0x1D159, 0x1D159), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))


def unseen(ch):
    """사람 눈에 안 보이거나 앞뒤 글의 차례를 바꾸는 글자인가 — 제어, 서식, 짝 없는 대리, 사용자 정의, 줄·문단 가름과 `_UNSEEN` 이다."""
    n = ord(ch)
    return unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") or any(a <= n <= b for a, b in _UNSEEN)


def _says(text):
    """「확인됨」이라고 적었나. 띄어 쓰거나 안 보이는 글자를 끼운 것도 센다."""
    seen = "".join(c for c in text or "" if not c.isspace() and not unseen(c))      # 먼저 빼야 풀어 쓴 한글이 도로 붙는다
    return "확인됨" in "".join(unicodedata.normalize("NFKC", seen).split())


def _line(c):
    return NONE if c["ok"] is None else f'확인됨 {c["ok"]}/{c["n"]} · 확인 못 한 것 {c["un"]}'


def _cut(text):
    t = " ".join(str(text).split())
    return html.escape(t if len(t) <= TEXT_MAX else t[:TEXT_MAX] + "…")


def stamp(c):
    """파일 맨 앞에 적을 바이트. 첫 `sumline` 이 관제소의 것이라 그 줄을 읽는 곳(`issue_face`)이 상자의 줄에 닿지 않는다."""
    good = c["ok"] is not None and c["ok"] == c["n"] and not c["un"]
    back, edge = ("#143524", "#2f6b48") if good else ("#4a3a12", "#8a6a1e")
    at = f' <span style="opacity:.75">{html.escape(c["at"][:16].replace("T", " "))} 에 청한 확인</span>' if c["at"] else ""
    why = f'<div>{_cut(c["why"])}</div>' if c["why"] else ""
    rows = "".join(f'<li style="margin:4px 0">{f"{i}. " if i != "" else ""}{_cut(a)} <b>{v}</b>'
                   + (f'<div style="opacity:.8">{_cut(s)}</div>' if s else "") + "</li>" for i, a, v, s in c["items"])
    more = (f'<details><summary style="cursor:pointer;padding:13px 0">무엇을 확인했나 ({len(c["items"])})</summary>'
            f'<ul style="list-style:none;margin:0;padding:0 0 8px">{rows}</ul></details>') if rows else ""
    return (HEAD + f'<meta charset="utf-8"><div data-box-report style="padding:9px 12px;background:{back};color:#f3efe4;border-bottom:1px solid {edge};{_FONT};'
            'overflow-wrap:anywhere">'
            f'<div style="display:flex;flex-wrap:wrap;gap:0 10px;align-items:baseline"><b style="font-size:15px"><div class="sumline">{_line(c)}</div>'
            f'</b>{at}</div>{why}<div style="opacity:.85">{NOTE}</div>{more}</div>'.encode() + END)


def receive(conn, iid, title, data):
    """방금 온 리포트 → (거절할 까닭, 저장할 바이트). 상자가 올린 것이 아니면 온 그대로다."""
    if not driver.pins():
        return "", data
    c = _count(conn, iid, data)
    if c["ok"] is None or c["ok"] != c["n"] or c["un"]:
        for where, text in (("제목", title), ("판정", issue_report.extract_verdict(data)),
                            ("할 일", " ".join(x for pair in issue_report.extract_next(data) for x in pair))):
            if _says(text):
                return (f"{where}에 「확인됨」이 있는데 관제소가 센 것은 「{_line(c)}」이다{'(' + c['why'] + ')' if c['why'] else ''} — 그 말을 빼고 다시 만든다"), data
    return "", stamp(c) + data


def split(data):
    """저장본 → (띠, 상자의 글). 상자의 리포트가 아니면 (None, 온 그대로)."""
    if not data.startswith(HEAD):
        return None, data
    strip, _, rest = data[len(HEAD):].partition(END)        # 띠의 글은 모두 싸 두어 첫 끝표가 관제소의 것이다
    return strip, rest


_LINK = re.compile(rb"""<a\b([^>]*?\bhref=["']?)#""", re.IGNORECASE)


def page(top, strip, inner):
    """열람 화면 — `top` 은 복귀 바, `strip` 은 관제소의 띠, `inner` 는 상자의 글이다. 틀은 제 주소가 없어(`srcdoc`) 띠 없이 열 길이 없다.

    스크립트는 부모의 CSP 를 물려받아 상자의 글에서는 하나도 안 돈다. 틀 안의 링크는 바깥 화면을 옮기고 같은 문서 안의 `#` 만 틀 안에서 움직인다.
    `#` 만 적으면 부모의 주소에 붙어 틀이 그 주소로 떠나려다 막히므로 틀의 주소를 적는다."""
    m = re.search(rb"<body\b[^>]*>", inner, re.IGNORECASE)
    at = m.end() if m else 0
    return _framed(top + strip, inner[:at] + b'<base target="_parent">' + inner[at:], "API 세션이 쓴 리포트")


ASSET_NOTE = "API 세션이 만든 파일이다. 여기 적힌 확인 수는 관제소가 센 것이 아니다."


def asset(iid, rid, data, ctype):
    """리포트에 딸린 묶음 파일 → (바이트, 형식, 더할 머리말). 상자가 올린 리포트의 HTML 은 관제소의 띠 아래 틀에 두고, 주소로 바로 열면 문서가 되는
    SVG 와 XML 은 내려받게 한다(HTML 안의 그림으로는 그대로 보인다). 다른 리포트와 다른 파일은 온 그대로다."""
    kind = ctype.split(";")[0]
    if kind not in ("text/html", "image/svg+xml", "application/xml") or not _boxed(iid, rid):
        return data, ctype, ()
    if kind != "text/html":
        return data, ctype, (("Content-Disposition", "attachment"),)
    return _framed(f'<div data-box-report style="padding:9px 12px;background:#4a3a12;color:#f3efe4;border-bottom:1px solid #8a6a1e;word-break:keep-all;{_FONT}">{ASSET_NOTE}</div>'
                   .encode(), data, "API 세션이 만든 파일"), ctype, ()


def _boxed(iid, rid):
    try:
        with open(issue_report.path_for(iid, rid), "rb") as f:
            return f.read(len(HEAD)) == HEAD
    except (OSError, ValueError):
        return False


def _framed(top, inner, title):
    """`top` 을 위에, `inner` 를 그 아래 틀에 둔 문서."""
    inner = _LINK.sub(rb'<a target="_self"\1about:srcdoc#', inner)
    src = inner.replace(b"&", b"&amp;").replace(b'"', b"&quot;").replace(b"<", b"&lt;").replace(b">", b"&gt;")
    return (b'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            b"<style>html,body{height:100%;margin:0}body{display:flex;flex-direction:column;height:100dvh;background:#fff}"
            b".bx-top{flex:none;max-height:60dvh;overflow:auto}iframe{flex:1;min-height:0;width:100%;border:0;display:block}</style></head><body>"
            b'<div class="bx-top">' + top + b'</div><iframe title="' + title.encode() + b'" srcdoc="'
            + src + b'"></iframe></body></html>')

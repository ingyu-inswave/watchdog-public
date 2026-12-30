"""확인자 띄우기 화면 `/proof-ask/<결정 번호>`(이슈 #20731) — 카드의 지금(`proofask.state`)을 그리고 띄우기와 안 띄우기를 받는다.

발사문은 상자가 쓴 항목표로 만든 글이고 띄우면 거기 적힌 명령이 상자 밖에서 돈다. 그래서 **글 전부**를 글자 그대로 싣고(링크도 줄임도 없다)
그 글의 sha256 을 폼에 싣는다 — 둔 글이 그새 바뀌었으면 아무것도 안 뜬다. 폰은 접어 두되 펼치기 전에는 띄우는 단추가 없다.
"""
import contextlib
import json
import re

import proofask
import tracker
import ui

PATH_RE = re.compile(r"/proof-ask/([0-9]{1,12})")
TOLD_RE = re.compile(r"/issues/([0-9]{1,9})/proof-ask(?:/([0-9]{1,4})/([0-9]{1,9}-(?:before|after)-[0-9]{1,4}\.[a-z]{3,4}))?")
TITLE = "독립 확인"
WARN = "확인자는 발사문에 적힌 명령을 상자 밖, 이 PC 에서 내 계정으로 돌린다. 모르는 명령이나 주소가 있으면 띄우지 않는다."
CHANGED = "발사문이 카드를 올린 뒤 바뀌어 띄우지 않았다. 지금 글로 새 카드를 올렸으니 다시 읽고 정한다."
_PILL = {"running": ("acc", "확인하는 중"), "done": ("ok", "확인 끝"), "failed": ("bad", "확인 못 함"), "refused": ("idle", "안 띄웠다"),
         "closed": ("idle", "닫혔다"), "elsewhere": ("idle", "다른 관제소의 카드")}
_SAY = {"running": "Claude 확인자가 돌고 있다. 끝나면 이 화면에 항목마다의 판정이 뜬다.", "closed": proofask.CLOSED,
        "elsewhere": f"{proofask.ELSEWHERE}. 필요 없는 카드면 안 띄운다로 닫는다."}
_VERDICT = {"done": ("ok", "됨"), "not_done": ("bad", "안 됨"), "unverified": ("warn", "확인 못 함")}


def _form(st, token, do, inner, fid):
    return (f'<form method="post" action="{ui.base()}/proof-ask/{st["did"]}" id="{fid}">'
            f'{ui.hidden("token", token)}{ui.hidden("do", do)}{inner}</form>')


def _pre(text):
    return f'<div class="pa-box"><pre tabindex="0" aria-label="발사문">{ui.esc(text)}</pre></div>'


def _wait(st, token):
    n = len(st["text"].splitlines())
    no = '<button type="submit" class="btn ghost" form="pa-no">안 띄운다</button>'
    go = "" if st["why"] else '<button type="submit" class="btn pa-press" form="pa-go">확인자 띄우기</button>'
    why = f'<p class="sec-err" role="alert">{ui.icon("report_problem")}<span>{ui.esc(st["why"])}</span></p>' if st["why"] else ""
    return (f'<p class="sec-warn">{ui.icon("warning")}<span>{WARN}</span></p>{why}'
            f'<p class="sec-l">발사문 전문 {n}줄</p><input type="checkbox" class="pa-on" id="pa-on" autocomplete="off" aria-label="발사문 다 펼치기">'
            f'{_pre(st["text"])}<label class="btn ghost pa-more" for="pa-on">{n}줄 다 펼치기</label><div class="sec-go">{go}{no}</div>'
            + ("" if st["why"] else _form(st, token, "go", ui.hidden("sum", st["sum"]), "pa-go")) + _form(st, token, "no", "", "pa-no")
            + '<div class="sec-n"><p>Claude 세션 하나가 이 글 그대로 한 번 뜬다. 띄운 뒤에는 되돌리지 못한다.</p></div>')


def _verdicts(got):
    rows = ""
    for it in got["items"]:
        kind, word = _VERDICT.get(it["verdict"], ("idle", "판정 없음"))
        note = it["why"] or it["reason"] or ""
        rows += (f'<li><p>{ui.pill(kind, word)} {it["id"]}. {ui.esc(it["ask"])}</p>'
                 + "".join(f'<p class="sec-m">{ui.esc(str(t))}</p>' for t in (it["saw"], note) if t) + "</li>")
    rows += "".join(f'<li><p>{ui.pill("warn", "항목표에 없는 요청")} {ui.esc(m)}</p></li>' for m in got["missing"])
    return f'<ul class="pa-v">{rows}</ul>'


def _after(st, token):
    kind, got = st["kind"], st["got"]
    say = _SAY.get(kind) or (got["reason"] if got else "")
    if kind == "done":
        c = got["counts"]
        say = f"항목 {c['total']}개 가운데 됨 {c['done']}, 안 됨 {c['not_done']}, 확인 못 함 {c['unverified']}"
    out = ui.pill(*_PILL[kind]) + (f'<p class="sec-p">{ui.esc(say)}</p>' if say else "") + (_verdicts(got) if kind == "done" else "")
    if kind == "elsewhere" and st["open"]:
        out += _form(st, token, "no", '<div class="sec-go"><button type="submit" class="btn ghost">안 띄운다</button></div>', "pa-no")
    if st["text"]:
        out += f'<details><summary>발사문 {len(st["text"].splitlines())}줄 보기</summary>{_pre(st["text"])}</details>'
    return out


def render(st, token, err=""):
    """카드의 지금 하나를 그린 화면. `err` 는 방금 거절한 까닭이나 새 카드로 온 까닭이다. `st` 가 None 이면 없는 카드다."""
    if st is None:
        body = f'<p class="sec-m">{proofask.NO_CARD}</p>'
    else:
        iid = st["issue_id"]
        body = (f'<p class="sec-t">{ui.esc(st["title"])}</p><p class="sec-m"><a class="sec-i" href="{ui.base()}/issues/{iid}">#{iid}</a></p>'
                + (f'<p class="sec-err" role="alert">{ui.icon("report_problem")}<span>{ui.esc(err)}</span></p>' if err else "")
                + (_wait if st["kind"] == "wait" else _after)(st, token))
    return ui.page(TITLE, f'<style>{ui.SECRET_CSS}{ui.PROOF_ASK_CSS}</style><div class="card sec pa">{body}</div>', active="/decisions",
                   refresh=20 if st is not None and st["kind"] == "running" else None)


def handle_get(did, token, moved=False):
    """GET → (코드, 화면). 확인자 카드가 아니면 404 다. `moved` 는 발사문이 바뀌어 새 카드로 온 것이다."""
    with contextlib.closing(tracker.connect()) as conn:
        st = proofask.state(conn, did)
        return (404 if st is None else 200), render(st, token, CHANGED if moved and st is not None and st["kind"] == "wait" else "")


def handle_told(iid, id8, n, name):
    """상자가 청한 확인의 지금(JSON)이나 캡처 하나 → (코드, 형식, 바이트). `id8` 은 부른 세션이다."""
    with contextlib.closing(tracker.connect()) as conn:
        try:
            if name:
                kind, data = proofask.picture(conn, iid, id8, n, name)
                return 200, f"image/{kind}", data
            code, got = 200, proofask.told(conn, iid, id8)
        except proofask.Refused as e:
            code, got = e.code, {"error": str(e)}
    return code, "application/json; charset=utf-8", json.dumps(got, ensure_ascii=False).encode()


def handle_post(did, form, token):
    """POST → (303, 돌아갈 주소) 또는 (거절 코드, 까닭을 단 화면). 토큰과 사람 손은 라우트가 먼저 잰다."""
    with contextlib.closing(tracker.connect()) as conn:
        try:
            if form.get("do") == "go":
                to = proofask.press(conn, did, form.get("sum", ""))
                was = proofask.state(conn, did)
                return 303, f"/proof-ask/{to}" + ("" if was is None or was["did"] == to else "?moved=1")
            if form.get("do") == "no":
                return 303, f"/proof-ask/{proofask.decline(conn, did)}"
            raise proofask.Refused(400, "무엇을 할지 적히지 않은 요청이다")
        except proofask.Refused as e:
            return e.code, render(proofask.state(conn, did), token, str(e))

"""비밀값 넣는 화면 `/secret/<결정 번호>`(이슈 #20726, 설계서 3절) — 카드의 지금(`secretask.state`)을 그리고 넣기·안 넣기·지우기를 받는다.

**친 값은 응답에 되돌리지 않는다.** 거절이면 까닭만 적고 칸은 빈 채로 다시 그린다 — `handle_post` 는 `value` 를 `secretask.fill` 에 넘길
뿐 그리는 쪽(`render`)에 주지 않는다. 「파일에서 읽기」(이슈 #20765)의 파일은 브라우저 안에서만 읽고, 그 칸에는 `name` 이 없어 폼에
실리지 않는다. 초안(`data-draft`)도 달지 않고, 화면 마킹과 화면 보내기는 `ui.page(private=True)` 가 뺀다.
글과 자리의 정본은 `specs/2026-12-25-secret-handover-20726-mockups/mock.html` 2~4 다.
"""
import contextlib
import datetime
import re
import sqlite3
import time

import config
import defaults
import secretask
import secretstore
import sessguard
import tracker
import ui

PATH_RE = re.compile(r"/secret/([0-9]{1,12})")
MAX_BODY = 64 * 1024        # 값 상한 8192바이트가 줄바꿈마다 두 바이트로 와도 들어간다 — 조금 넘는 값은 413 이 아니라 까닭을 단 거절로 간다

TITLE = "비밀값"
RELAY_NOTE = "지금 주소로 넣으면 값이 팀 서버를 지나간다."
_KEEP_NOTE = {
    "once": "한 번 쓰거나 이슈가 닫히면 지운다. 길어도 7일을 넘기지 않는다.",
    "1h": "넣고 1시간 뒤, 또는 이슈가 닫히면 지운다.",
    "8h": "넣고 8시간 뒤, 또는 이슈가 닫히면 지운다.",
    "24h": "넣고 24시간 뒤, 또는 이슈가 닫히면 지운다.",
    "close": "이슈가 닫히면 지운다. 길어도 7일을 넘기지 않는다.",
}
_KEEP_WHEN = {"once": "한 번 쓰면 지운다", "close": "이슈가 닫히면 지운다"}      # 나머지는 지울 시각을 적는다
# 값 칸 없는 화면 셋 — 알약 글과 까닭
_CLOSED = {"no": "안 넣기로 했다", "closed": "닫혔다", "elsewhere": "다른 관제소의 카드"}


def _at(t, now):
    """시각 글 — 오늘이거나 12시간 안이면 `18:41`, 그 밖은 날짜까지."""
    d = datetime.datetime.fromtimestamp(t)
    near = d.date() == datetime.datetime.fromtimestamp(now).date() or abs(t - now) < 12 * 3600
    return d.strftime("%H:%M" if near else "%m-%d %H:%M")


def _form(st, token, do, inner, fid=""):
    idat = f' id="{fid}"' if fid else ""
    return (f'<form method="post" action="{ui.base()}/secret/{st["did"]}" enctype="multipart/form-data" autocomplete="off"{idat}>'
            f'{ui.hidden("token", token)}{ui.hidden("do", do)}{inner}</form>')


def _err(text):
    return f'<p class="sec-err" role="alert">{ui.icon("report_problem")}<span>{ui.esc(text)}</span></p>' if text else ""


def _put_form(st, token, keep, err=""):
    """값 넣는 폼과 아래 글. 「안 넣는다」는 아직 답이 없는 카드에만 선다. 스크립트가 꺼져 있으면 한 줄 칸만 쓴다(`[data-sec-js]` 는 감춘 채)."""
    name = ui.esc(st["name"])
    no = '<button type="submit" class="btn ghost" form="sec-no">안 넣는다</button>' if st["kind"] == "wait" else ""
    relay = f'<p class="sec-warn">{ui.icon("warning")}<span>{RELAY_NOTE}</span></p>' if config.request_is_relay() else ""
    fields = (
        f'<label class="sec-l" for="sec-one">{name}</label>{_err(err)}'
        '<div class="sec-f"><input id="sec-one" type="password" name="value" autocomplete="new-password" autocapitalize="off" spellcheck="false">'
        f'<textarea id="sec-many" name="value" rows="6" autocomplete="new-password" autocapitalize="off" spellcheck="false" aria-label="{name}"'
        ' hidden disabled></textarea>'
        '<button type="button" class="sec-eye" data-sec-eye data-sec-js aria-pressed="false" hidden>보기</button></div>'
        '<label class="sec-sw" data-sec-js hidden><input type="checkbox" data-sec-many autocomplete="off"> 여러 줄 값 (열쇠 파일 등)</label>'
        '<button type="button" class="btn ghost" data-sec-pick data-sec-js hidden>파일에서 읽기</button>'
        f'<input id="sec-file" type="file" data-max="{secretstore.MAX_BYTES}" autocomplete="off" hidden>'
        f'<p class="sec-err" id="sec-why" role="alert" hidden>{ui.icon("report_problem")}<span></span></p>'
        f'{relay}<div class="sec-go"><button type="submit" class="btn">넣기</button>{no}</div>')
    return (_form(st, token, "put", fields, "sec-put") + (_form(st, token, "no", "", "sec-no") if no else "")
            + '<div class="sec-n"><p>세션에는 「들어왔다」만 간다. 값은 대화와 이슈 기록에 안 남는다.</p>'
            f'<p>{_KEEP_NOTE[keep]}</p>'
            '<p>세션은 이 PC 의 같은 계정으로 돈다. 실수로 새는 것은 막지만, 일부러 꺼내는 것까지 막지는 못한다.</p></div>')


def _idle(st):
    """값은 들어 있는데 그 값을 쓸 세션이 안 돈다는 말과 띄우러 가는 링크(이슈 #20765)."""
    return ('<p class="sec-p">도는 세션이 없다. 값을 쓰려면 이슈에서 세션을 띄운다.</p>'
            f'<a class="btn ghost" href="{ui.base()}/issues/{st["issue_id"]}">#{st["issue_id"]} 이슈 열기</a>')


def _in(st, token, keep, err, now, idle):
    """들어 있는 값 — 넣은 때, 지울 때, 쓴 기록. 바꾸는 폼은 접어 두고, 바꾸다 거절된 때만 펴서 그린다."""
    info = st["info"]
    gone = _KEEP_WHEN.get(info["keep"]) or f'{_at(info["until"], now)} 에 지운다'
    uses = " · ".join(f'{_at(u["at"], now)} {ui.esc(u["cmd"])}' for u in info["uses"]) or "아직 쓰지 않았다"
    return (ui.pill("ok", "들어 있다") + f'<p class="sec-t">{ui.esc(st["name"])}</p>'
            f'<p class="sec-m">{_issue(st)} · {_at(info["at"], now)} 에 넣음 · {gone}</p>'
            f'{_idle(st) if idle else ""}'
            f'<p class="sec-l">쓴 기록</p><p class="sec-m">{uses}</p>'
            '<div class="sec-acts">' + _form(st, token, "drop", '<button type="submit" class="btn danger">지금 지우기</button>')
            + f'<details class="sec-re"{" open" if err else ""}><summary class="btn ghost">다른 값으로 바꾸기</summary>'
            + _put_form(st, token, keep, err) + '</details></div>')


def _issue(st):
    return f'<a class="sec-i" href="{ui.base()}/issues/{st["issue_id"]}">#{st["issue_id"]}</a>'


def render(st, token, *, keep="8h", err="", now=None, idle=False):
    """카드의 지금 하나(`secretask.state`)를 그린 화면. `err` 는 방금 거절한 까닭이다 — 온 글은 받지 않는다. `None` 이면 없는 카드다.
    `idle` 은 그 이슈에 도는 세션이 없다고 아는 때만 참이다(`_no_session`) — 값이 든 화면에만 쓴다."""
    if st is None:
        body = f'<p class="sec-m">{secretask.NO_CARD}</p>'
    elif st["kind"] == "in":
        body = _in(st, token, keep, err, time.time() if now is None else now, idle)
    elif st["kind"] in _CLOSED:
        why = secretask._REFUSE[st["kind"]]
        say, act = why, ""
        if st["declinable"]:      # 다른 관제소에서 옮겨 온 카드 — 값은 못 받아도 여기서 닫을 수는 있어야 한다
            say = f"{why}. 필요 없는 카드면 안 넣는다로 닫는다"
            act = _form(st, token, "no", '<div class="sec-go"><button type="submit" class="btn ghost">안 넣는다</button></div>')
        body = (_err(err if err != why else "") + ui.pill("idle", _CLOSED[st["kind"]]) + f'<p class="sec-t">{ui.esc(st["name"])}</p>'
                f'<p class="sec-m">{_issue(st)} · {ui.esc(st["why"])}</p><p class="sec-p">{say}</p>{act}')
    else:
        gone = st["kind"] == "gone"
        body = ((ui.pill("warn", "지워졌다") if gone else "") + '<p class="sec-t">비밀값 넣기</p>'
                f'<p class="sec-m">{_issue(st)} · {ui.esc(st["why"])}</p>'
                + ('<p class="sec-p">넣었던 값은 지워졌다. 세션이 다시 쓰게 하려면 값을 다시 넣는다.</p>' if gone else "")
                + _put_form(st, token, keep, err))
    return ui.page(TITLE, f'<style>{ui.SECRET_CSS}</style><div class="card sec">{body}</div><script>{ui.SECRET_JS}</script>',
                   active="/decisions", private=True)


def _no_session(conn, iid):
    """이 이슈에 도는 세션이 없다고 **아나**. 목록을 못 읽었거나, 닿지 않는 PC 나 못 실은 구동기에 있을지 모르면 거짓이다 — 모름을
    없음으로 말하지 않는다. 산 세션은 `sessguard.live_bound` 가, 다른 PC 에서 돌지 모르는 것은 `running_hold` 가 센다."""
    try:
        rows = sessguard.registry_rows()
        return not (sessguard.live_bound(conn, iid, rows) or sessguard.running_hold(conn, iid, rows)
                    or sessguard._broken_driver_hold(conn, iid, set()))
    except (sessguard.RegistryError, sqlite3.Error):
        return False


def _draw(conn, did, token, err=""):
    st = secretask.state(conn, did)
    idle = st is not None and st["kind"] == "in" and _no_session(conn, st["issue_id"])
    return st, render(st, token, keep=defaults.get(conn, "secret.keep"), err=err, idle=idle)


def handle_get(did, token):
    """GET → (코드, 화면). 비밀값 카드가 아니면 404 다."""
    with contextlib.closing(tracker.connect()) as conn:
        st, html = _draw(conn, did, token)
    return (404 if st is None else 200), html


def handle_post(did, form, token):
    """POST → (303, 돌아갈 주소) 또는 (거절 코드, 까닭을 단 화면). `form` 은 `issue_file.parse_multipart` 의 글 칸이고 토큰은 라우트가 쟀다."""
    do = (form.get("do") or [""])[0]
    with contextlib.closing(tracker.connect()) as conn:
        if do == "put":
            code, why = secretask.fill(conn, did, (form.get("value") or [""])[0])
        elif do in ("no", "drop"):
            code, why = (secretask.decline if do == "no" else secretask.drop)(conn, did)
        else:
            code, why = 400, "무엇을 할지 적히지 않은 요청이다"
        if code == 200:
            return 303, f"/secret/{did}"
        return code, _draw(conn, did, token, why)[1]

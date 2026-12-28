"""설정 화면 「등록한 기기」 카드(이슈 #20757) — 직접 주소의 문을 켜고 끄고, 등록한 기기를 끊고, 새 기기의 코드를 받는 자리.

판정과 기록은 `devdoor`, 라우트는 `console.Handler` 가 맡고 여기는 받은 값으로 꼴만 그린다(시안 `specs/2026-12-27-device-door-20757-mockups/mock.html`).
코드와 QR 은 카드를 그릴 때 싣지 않는다 — 단추를 누를 때 `web/doorcard.js` 가 `POST /api/door/code` 로 받는다.
도메인으로 연 카드(`relay`)에는 이 브라우저의 등록 칸이 없다(쿠키는 직접 주소의 것이다). 직접 주소로 가는 링크는 응답의 주소 바꿔 쓰기가 도메인 주소로
바꾸지 못하게 `://` 를 글자 참조로 적는다(`direct_href`, `mylinks_view` 와 같은 길).
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다)."""
import devdoor
import door_page
import qr
import ui

OFF_PATH, ON_PATH, CLOSE_PATH = "/settings/door/off", "/settings/door/on", "/settings/door/close"
FORM_PATHS = (OFF_PATH, ON_PATH, CLOSE_PATH)
API_PREFIX = "/api/door/"
API_ACTIONS = ("code", "list", "status", "on", "close", "off", "pass", "rotate")
BACK = door_page.CARD

UNREGISTERED_WARN = "지금 이 브라우저는 등록되어 있지 않아, 켜면 이 화면도 열리지 않게 됩니다. 먼저 이 기기를 등록해 주세요."
REVIVE_HINT = "마지막 기기입니다. 되살리려면 관제소 PC 에서 <code>watchdog door code</code>를 실행해 주세요."


def direct_href(address):
    """직접 주소를 `href` 에 적는 글 — 브라우저는 참조를 풀어 같은 주소로 읽고, 도메인 길의 바꿔 쓰기는 이 글자를 못 본다."""
    return ui.esc(address).replace("://", ":&#47;&#47;")


def code_answer(base, code):
    """`POST /api/door/code` 의 답 — QR 의 글은 `<직접 주소>/device#<코드>` 다. 주소가 너무 길어 그림에 안 들어가면 그림만 뺀다."""
    address = base + door_page.PATH
    text = f"{address}#{code}"
    return {"code": code, "url": address, "svg": qr.svg(text) if qr.fits(len(text.encode("utf-8"))) else "",
            "ttl": devdoor.CODE_TTL}


def _form(path, token, button, extra=""):
    return (f'<form method="post" action="{ui.esc(ui.addr(path))}"><input type="hidden" name="token" value="{ui.esc(token)}">'
            f'{extra}{button}</form>')


def _when(device, now):
    used = ui.ago(device["last_at"], now=now)
    return f'{ui.esc(ui.fmt_dt(device["created"], now=now))} 등록 · {ui.esc(used) + " 씀" if used else "아직 안 씀"}'


def _row(token, d, *, mine, last, on, now):
    name = ui.esc(d["label"])
    this = " · 이 기기" if mine else ""
    note = [f"<b>{name}</b> — 이 기기의 등록을 끊습니다. 다음 요청부터 직접 주소가 열리지 않습니다."]
    if mine and on:
        note.append("지금 쓰는 이 브라우저도 바로 닫힙니다.")
    if last and on:
        note.append(REVIVE_HINT)
    hidden = f'<input type="hidden" name="id" value="{int(d["id"])}">'
    confirm = _form(OFF_PATH, token, f'<button class="app-btn dg" type="submit" aria-label="{name} 끊기">끊기</button>', hidden)
    return (f'<li class="door-row"><div class="door-who"><b>{name}</b>{this}<br><span class="door-m num">{_when(d, now)}</span></div>'
            f'<details class="door-cut"><summary class="app-btn"><span class="when-closed">끊기</span><span class="when-open">그만</span>'
            f'</summary><div class="door-cf" role="group" aria-label="{name} 끊기 확인">{"".join(f"<p>{n}</p>" for n in note)}{confirm}'
            "</div></details></li>")


def _register_row(token, label):
    return (f'<li class="door-row"><form class="door-reg" method="post" action="{ui.esc(ui.addr(door_page.PATH))}" data-draft="door-label">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="next" value="{ui.esc(BACK)}">'
            '<div class="door-who"><label for="door-label"><b>이 기기는 아직 등록 전입니다</b></label>'
            f'<input id="door-label" class="door-name" name="label" maxlength="{devdoor.LABEL_MAX}" autocomplete="off" '
            f'value="{ui.esc(label)}"></div><button class="app-btn" type="submit">이 기기 등록</button></form></li>')


def _relay_row(base, on):
    """도메인으로 연 카드의 직접 주소 길 — 꺼진 문이면 직접 주소의 이 카드(한 번 누르면 등록), 켜졌으면 직접 주소의 등록 화면."""
    target, text = (base + door_page.PATH, "직접 주소의 등록 화면") if on else (base + BACK, "직접 주소에서 등록")
    return ('<li class="door-row"><div class="door-who"><b>도메인으로 연 화면입니다</b><br>'
            '<span class="door-m">기기 등록은 직접 주소에서 합니다.</span></div>'
            f'<a class="app-btn" href="{direct_href(target)}" target="_blank" rel="noopener">{text}</a></li>')


def _unturned():
    return f'<p class="door-dg">{devdoor.UNTURNED} 관제소 PC 에서 <code>{devdoor.TURN_CMD}</code>를 실행해 주세요.</p>'


def _turn_on(token, devs, *, me_id, unregistered, unturned):
    rows = "".join(f'<li>{ui.esc(d["label"])}{" · 이 기기" if d["id"] == me_id else ""}</li>' for d in devs)
    warn = f'<p class="door-dg">{UNREGISTERED_WARN}</p>' if unregistered else ""
    warn += _unturned() if unturned else ""
    button = '<button class="app-btn pri" type="submit">켜기</button>'
    return ('<details class="door-on"><summary class="app-btn">문 켜기</summary>'
            '<div class="door-cf" role="group" aria-label="문 켜기 확인"><p><b>켜면 직접 주소는 아래 기기에서만 열립니다.</b></p>'
            f'<ul>{rows}</ul>{warn}{_form(ON_PATH, token, button)}</div></details>')


def _issue(token):
    return (f'<div class="door-issue" data-door-issue data-token="{ui.esc(token)}">'
            '<div class="door-qr" data-door-qr hidden></div>'
            '<div class="door-body"><b>새 기기 등록</b>'
            '<p class="door-m">폰은 카메라로 QR 을 찍고, PC 는 직접 주소를 열어 코드를 넣습니다.</p>'
            '<p data-door-shown hidden><span class="door-code" data-door-code></span> '
            '<span class="door-m num" role="timer" data-door-left></span></p>'
            '<button type="button" class="app-btn" data-door-get hidden>코드 받기</button>'
            '<noscript><p class="door-m">코드 받기는 스크립트가 켜져 있어야 합니다.</p></noscript>'
            '<p class="door-msg" role="status" data-door-msg hidden></p></div></div>')


def settings_card(token, *, on, devs, why, me, relay, base, label, unturned=False, now=None, head_tail=""):
    """「등록한 기기」 카드 — `<div class="card" id="sec-door">` 로 시작한다. `me` 는 이 요청의 쿠키가 가리키는 문의 통과(`devdoor.Device`)나
    None, `why` 는 지금 켤 수 없는 까닭(`devdoor.ready`), `base` 는 직접 주소, `label` 은 이 브라우저의 기본 이름,
    `unturned` 는 토큰을 바꾼 적이 없나(`devdoor.unturned`)다."""
    mine = me.id if me is not None and me.kind == "device" else None
    if on:
        state = ('<p><b class="door-ok">문이 켜져 있습니다.</b> 직접 주소는 아래 기기에서만 열립니다.</p>'
                 + _form(CLOSE_PATH, token, '<button class="app-btn" type="submit">문 끄기</button>')
                 + (_unturned() if unturned else ""))
    else:
        turn = (f'<p class="door-m door-why">{ui.esc(why)}</p>' if why
                else _turn_on(token, devs, me_id=mine, unregistered=me is None and not relay, unturned=unturned))
        state = ('<p><b class="door-dg">문이 꺼져 있습니다.</b> 이 주소에 닿는 사람은 누구나 관제소를 쓸 수 있습니다. '
                 f'쓰는 기기를 모두 등록한 뒤 켜세요.</p>{turn}')
    rows = "".join(_row(token, d, mine=d["id"] == mine, last=len(devs) == 1, on=on, now=now) for d in devs)
    if relay:
        rows += _relay_row(base, on)
    elif not on and mine is None:
        rows += _register_row(token, label)
    return ('<div class="card" id="sec-door"><div class="card-head"><span class="card-title">등록한 기기</span>'
            f'{head_tail}</div><div class="door"><div class="door-st">{state}</div><ul class="door-list">{rows}</ul>'
            f'{_issue(token) if on else ""}</div></div>')

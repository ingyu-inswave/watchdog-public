"""설정 화면 「폰 앱」 카드(이슈 #20594 판 1) — 이은 폰의 이름·이은 때·마지막으로 쓴 때·알림 상태와 「끊기」.

- 폰 목록은 `applink.phones` 가 주는 꼴이다 — 토큰 해시·허가증·잠그는 열쇠는 거기서 이미 빠져 있어 이 모듈은 받은 칸만 그린다.
- 알림이 안 오는 폰은 까닭을 사람 말로 적는다(`push_err` 낱말 → `WHY`). 모르는 낱말은 낱말을 싣지 않고 한 줄로 갈음한다.
- 끊기는 제 폼으로 `POST /settings/app/off` 를 쏜다(토큰은 본문 필드, 처리는 `console._post_app_off`) — 이미 끊긴 폰이어도 같은 데로 돌아온다.
- QR 과 「폰 잇기」는 판 2 몫이라 그리지 않는다. 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다).
"""
import ui

OFF_PATH = "/settings/app/off"
BACK = "/settings#sec-app"

# `push_err` 낱말(`applink.push_results` 가 적는다 — `apppush._word` 가 정한다) → 알림이 안 오는 까닭.
# 못 간 알림은 다시 보내지 않는다 — 다음 알림이 그 폰에 다시 해 볼 뿐이고, `gone` 은 그것도 안 한다. 글이 재전송을 약속하지 않게 한다
WHY = {
    "gone": "폰의 알림 주소가 없어졌다. 앱을 지웠거나 앱 데이터를 지운 때다. 앱을 열어 다시 로그인하면 돌아온다",
    "permit": "폰의 알림 허가가 맞지 않는다. 앱을 열어 다시 로그인한다",
    "old_server": "팀 서버가 옛 판이라 앱 알림을 못 받는다. 팀 서버를 올린다",
    "no_key": "팀 서버에 알림 서비스 키가 없다. 서버 쪽에서 키를 둬야 한다",
    "push": "알림 서비스(Firebase)가 받지 않았다. 다음 알림 때 다시 해 본다",
    "limit": "짧은 시간에 너무 많이 보내 서버가 잠시 막았다. 다음 알림 때 다시 해 본다",
    "size": "알림 글이 너무 커서 서버가 받지 않았다",
    "net": "팀 서버에 닿지 못했다. 다음 알림 때 다시 해 본다",
    "relink": "이 PC 에 이 관제소의 알림 표지가 없어 보내지 않는다. 관제소를 다른 자리로 옮겼거나 DB 만 복사한 때다. 폰에서 앱을 열면 돌아온다(로그인이 풀렸으면 로그인도 한다)",
}
WHY_OTHER = "마지막 알림을 못 보냈다. 다음 알림 때 다시 해 본다"
WHY_NONE = "이 폰은 알림을 받을 주소를 아직 안 알렸다. 앱에서 팀 서버에 한 번 로그인하면 온다"


def push_text(phone):
    """`(이름, 까닭)` — 이름은 「알림이 온다」·「알림이 안 온다」, 까닭은 안 오는 때의 한 줄(오면 빈 글)."""
    state, err = phone.get("push"), phone.get("push_err") or ""
    if state == "dead":
        return "알림이 안 온다", WHY["gone"]
    if state != "on":
        return "알림이 안 온다", WHY_NONE
    if err:
        return "알림이 안 온다", WHY.get(err, WHY_OTHER)
    return "알림이 온다", ""


def _row(token, p, now):
    name = ui.esc(p.get("label") or "폰")
    made = ui.esc(ui.fmt_dt(p.get("created"), now=now))
    last = ui.esc(ui.ago(p.get("last_at"), now=now) or "아직 안 썼다")
    status, why = push_text(p)
    ok = status == "알림이 온다"
    icon = ui.icon("notifications") if ok else ui.icon("notifications_off")      # 스캔(`icon_scan`)은 첫 인자의 글자만 읽는다
    why_html = f'<span class="app-why">{ui.esc(why)}</span>' if why else ""
    return (f'<li class="app-row" data-app-phone="{int(p["id"])}">'
            f'<b class="app-nm">{name}</b>'
            f'<span class="app-meta">이은 때 <span class="num">{made}</span> · 마지막으로 쓴 때 <span class="num">{last}</span></span>'
            f'<span class="app-st {"ok" if ok else "wr"}">{icon}{ui.esc(status)}</span>{why_html}'
            f'<details class="app-off"><summary class="app-btn"><span class="when-closed">끊기</span>'
            f'<span class="when-open">그만</span></summary>'
            f'<div class="app-cf" role="group" aria-label="{name} 끊기 확인"><p><b>{name}</b> — 이 폰을 끊는다. 이 관제소를 못 열고 '
            f'알림도 못 받는다. 다시 쓰려면 폰에서 앱으로 다시 잇는다.</p>'
            f'<form method="post" action="{ui.esc(ui.addr(OFF_PATH))}">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="id" value="{int(p["id"])}">'
            f'<button class="app-btn dg" type="submit" aria-label="{name} 끊기">끊기</button></form></div></details></li>')


def settings_card(token, phones, now=None, head_tail=""):
    """설정 화면 「폰 앱」 카드(`settings_page._app_card` 가 「PC」 카드 뒤에 싣는다) — `<div class="card" id="sec-app">` 로 시작한다
    (절 이동 칩 시험이 그 꼴만 센다). `head_tail` 은 머리 제목 뒤에 붙는 조각(이미 이스케이프한 것)."""
    head = f'<div class="card" id="sec-app"><div class="card-head"><span class="card-title">폰 앱</span>{head_tail}</div>'
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 부른다
    lead = f'<p class="app-lead">{settings_page.card_lead("sec-app")}</p>'
    if not phones:
        body = ('<p class="app-empty"><b>아직 이은 폰이 없다.</b></p>'
                '<p class="app-lead">폰의 관제소 앱에서 GitHub 로 로그인하면 이어진다.</p>')
    else:
        body = '<ul class="app-list">' + "".join(_row(token, p, now) for p in phones) + "</ul>"
    return head + lead + f'<div class="appset">{body}</div></div>'

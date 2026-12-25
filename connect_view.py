"""설정 화면 「내 도구 잇기」 카드(이슈 #20434 판 4) — 도구 폴더를 적고 누르면 이어 붙이기 세션을 띄운다.

저장 폼 밖 카드다(폼 안에 폼을 못 둔다) — 제 폼이 `POST /settings/connect` 로 바로 가고, 띄우면 그 이슈로, 못 띄우면 까닭 화면으로
간다(`connectstart.handle_form`). 꼴은 설정 화면 기존 카드 클래스(`.card.set-sec`·`.set-lead`·`.set-row`)에 입력 줄 한 겹(`.cn-row`,
`web/settings.css`)을 더한 것이다 — 폰은 입력과 단추가 줄을 나눠 쓰고 데스크톱은 한 줄이다.
"""
import connectstart
import ui


def settings_card(token):
    """카드 HTML — `<div class="card set-sec" id="sec-connect">` 로 시작한다(절 이동 칩 시험이 그 꼴만 센다)."""
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 먼저 import 한다
    return (
        '<div class="card set-sec" id="sec-connect"><div class="card-head"><span class="card-title">내 도구 잇기</span></div>'
        f'<p class="set-lead meta">{settings_page.card_lead("sec-connect")}</p>'
        f'<form class="set-row cn-row" method="post" action="{ui.addr(connectstart.PATH)}" data-launch data-draft="connect">'
        + ui.hidden("token", token)
        + '<label class="flabel cn-lb" for="cn-folder">도구 폴더</label>'
        '<input type="text" id="cn-folder" name="folder" required maxlength="400" placeholder="~/my-tool" '
        'autocapitalize="off" autocomplete="off" spellcheck="false" aria-describedby="cn-help">'
        f'<button type="submit" class="btn sm cn-go">{ui.icon("play_arrow")}<span>세션 띄우기</span></button>'
        '<p class="meta cn-help" id="cn-help">터미널에서는 <code>watchdog connect &lt;도구 폴더&gt;</code></p>'
        '</form></div>')

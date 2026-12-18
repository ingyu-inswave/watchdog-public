"""대화 면 폰 입력칸(이슈 #2390) — 글자 크기·포커스 꼴·길게 쓰면 넓게의 CSS·JS 그물.

화면 동작 자체는 라이브 하네스 `tests/live/talk-compose.mjs` 가 잰다. 여기서는 규칙이 빠지거나 되돌아가는 것만 문자열로 막는다."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "web" / "talk.css").read_text(encoding="utf-8")
JS = (ROOT / "web" / "sessionchat.js").read_text(encoding="utf-8")
PHONE = "@media (max-width:1179px) and (pointer:coarse){"


def _phone_blocks():
    """폰 media 블록 본문들(중첩 없는 한 겹)."""
    out, i = [], 0
    while True:
        i = CSS.find(PHONE, i)
        if i < 0:
            return out
        j, depth = i + len(PHONE), 1
        k = j
        while depth:
            depth += {"{": 1, "}": -1}.get(CSS[k], 0)
            k += 1
        out.append((i, CSS[j:k - 1]))
        i = k


def test_phone_textarea_font_follows_flow_not_fixed_16():
    rules = [b for _, b in _phone_blocks() if ".sc-form textarea{" in b]
    assert rules, "폰 입력칸 규칙이 없다"
    body = rules[0]
    assert "font-size:clamp(12px,var(--fz,14px),16px)" in body
    assert not re.search(r"\.sc-form textarea\{font-size:16px", body), "16px 고정이 돌아왔다"


def test_ios_keeps_16px_only_under_touch_callout_supports():
    i = CSS.find("@supports (-webkit-touch-callout:none){")
    assert i >= 0, "iOS 확대 대책이 없다"
    assert "#sessionchat.talk .sc-form textarea{font-size:calc(16px * var(--uz, 1))}" in CSS[i:i + 300]


def test_focus_ring_is_one_layer():
    assert "#sessionchat.talk .sc-form textarea:focus-visible{outline:2px solid var(--accent);outline-offset:-1px}" in CSS


def test_wide_form_puts_textarea_on_its_own_row_below_preview():
    assert "#sessionchat.talk .sc-form.wide textarea{order:-1;flex:1 0 100%}" in CSS
    # 미리보기·오류·잠금 안내는 넓어진 글 칸보다 위(order -2)
    assert re.search(r"\.sc-prev,#sessionchat\.talk \.sc-err,#sessionchat\.talk \.sc-form \.tk-lock\{order:-2;", CSS)


def test_js_sets_wide_and_clears_only_when_empty():
    i = JS.find("function widen(){")
    assert i >= 0
    body = JS[i:JS.find("\n  }\n", i)]
    assert "if (!ta.value) { form.classList.remove('wide'); return; }" in body
    assert "form.classList.add('wide')" in body
    # 입력(draftText)·보낸 뒤·글 되살린 뒤 모두 부른다
    assert JS.count("widen();") >= 3


def test_nav_borrows_compose_height():
    """#20071 결정 7·8 — 폰 꼴(`(max-width:767px)` 이거나 손가락 1179 이하)에서 오가기 동안(뿌리 `tk-hold`) 작성 줄은 숨고(서랍은
    순서 바꾸기가 열어 둘 수 있게 남긴다) 오가기 줄이 그 자리(높이 `--tap` = 손가락 44px, 둥근 꼴)를 빌린다. 넓은 창은 모델 줄 자리를
    빌린다(오가기 줄이 서면 `.tk-subrow` 를 숨긴다)."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    head = "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){"
    blocks, i = [], 0
    while (i := css.find(head, i)) >= 0:
        j, depth = i + len(head), 1
        k = j
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        blocks.append(css[j:k - 1])
        i = k
    phone = "".join(blocks)
    assert "#sessionchat.talk.tk-hold .sc-form>:not(.tk-drawer){display:none}" in phone
    assert re.search(r"#sessionchat\.talk \.tk-mnav\{[^}]*border-radius:calc\(var\(--tap\) / 2\)", phone)
    base = css[:css.index(head)]
    assert re.search(r"#sessionchat\.talk \.tk-mnav\{[^}]*box-sizing:border-box;height:var\(--tap\)", base)
    shell = (ROOT / "web" / "shell.css").read_text(encoding="utf-8")
    assert "@media (pointer:coarse){.sc{--row:48px;--tap:44px}}" in shell
    assert "#sessionchat.talk>.sc-dockwrap:has(>.tk-mnav:not([hidden]))>.tk-subrow{display:none}" in css
    assert "#sessionchat.talk .tk-mnav[hidden],#sessionchat.talk .tk-mwarn[hidden],#sessionchat.talk .tk-mined[hidden]{display:none}" in css


def test_hidden_mine_tiles_and_wide_button_really_hide():
    """#20071 — JS(`talkmine.js` `tiles`)가 `hidden` 을 다는 서랍 「내 글 목록」·「마지막 내 글」 칸과 넓은 창 「마지막 내 글」 단추는
    칸의 `display:flex`·단추의 `inline-flex` 가 브라우저 기본 `[hidden]` 을 덮는다 — 그 둘보다 무거운 숨김 규칙이 있어야 화면에서 빠진다
    (`test_talkmine_js.py` 의 `hidden` 시험과 짝)."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    rule = "#sessionchat.talk .tk-dt[hidden],#sessionchat.talk .tk-mined .btn[hidden]{display:none}"
    assert rule in css
    # 덮는 규칙이 이 고르개 그대로라 숨김 규칙(속성 고르개 하나 더)이 차례와 상관없이 이긴다
    assert "#sessionchat.talk .tk-dt{display:flex;" in css
    assert re.search(r"#sessionchat\.talk \.tk-mined \.btn\{[^}]*display:inline-flex", css)


def test_mine_list_loading_icon_does_not_spin():
    """#20071 — 모아 보기 「내 글을 받는 중」 아이콘은 돌지 않는다(결정 5절 아이콘 표 「돌지 않음」, 오가기 줄 「n회차 받는 중」과 같다)."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    rules = re.findall(r"\.tk-ml[^{}]*\{[^}]*\}", css)
    assert rules and not [r for r in rules if "animation" in r]


def test_dbar_borrows_compose_height():
    """#20071 결정 34 — 순서 바꾸기 동안(뿌리 `tk-dedit`, `composeHold` 가 `tk-hold` 를 단다) 작성 줄은 숨고 손잡이 줄(`.tk-dbar` —
    [완료][기본 순서로] … [‹][›])이 그 자리(높이 `--tap` = 손가락 44px)를 빌린다. 넓은 창에서는 서지 않는다. 안내 줄(`.tk-dhint`)은 숨는
    작성 줄 자식이지만 모드 동안 선다. 칸은 길게 누르기를 받으려 끌기 손짓(`touch-action:none`)·글 고르기를 끈다."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    head = "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){"
    blocks, i = [], 0
    while (i := css.find(head, i)) >= 0:
        j, depth = i + len(head), 1
        k = j
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        blocks.append(css[j:k - 1])
        i = k
    phone = "".join(blocks)
    base = css[:css.index(head)]
    assert "#sessionchat.talk .tk-dbar,#sessionchat.talk .tk-dhint{display:none}" in base
    assert "#sessionchat.talk.tk-hold .sc-form>:not(.tk-drawer){display:none}" in phone
    bar = re.search(r"#sessionchat\.talk\.tk-dedit \.tk-dbar:not\(\[hidden\]\)\{([^}]*)\}", phone)
    assert bar and "display:flex" in bar.group(1) and "height:var(--tap)" in bar.group(1) and "box-sizing:border-box" in bar.group(1)
    assert re.search(r"#sessionchat\.talk \.tk-dbn\{[^}]*width:var\(--tap\);height:var\(--tap\)", phone)
    assert "#sessionchat.talk.tk-dedit.tk-hold .sc-form>.tk-dhint{display:flex}" in phone
    assert "#sessionchat.talk.tk-dedit .tk-dt[data-d=edit]{display:none}" in phone
    assert re.search(r"#sessionchat\.talk \.tk-dt\{[^}]*touch-action:none", phone)
    assert re.search(r"#sessionchat\.talk\.tk-dedit \.tk-dt\[aria-pressed=true\]>\.msr\{[^}]*var\(--accent\)", phone)
    shell = (ROOT / "web" / "shell.css").read_text(encoding="utf-8")
    assert "@media (pointer:coarse){.sc{--row:48px;--tap:44px}}" in shell
    assert "composeHold(true)" in (ROOT / "web" / "talkdrawer.js").read_text(encoding="utf-8")


def test_nochrome_talk_window_keeps_no_rail_gap():
    """5-5 — 대화를 따로 창으로 열면(`body.nochrome`, 레일 없음) 왼쪽 레일 폭을 비우지 않는다. 같은 까닭으로 레일 폭을 읽는
    단축키 안내 알약(`.hkpromo`)과 완료 알림(`.ss-toast`)도 패널 문서에서는 레일 자리를 빼지 않는다."""
    m = re.search(r"@media \(min-width:1180px\)\{body:has\(#sessionchat\.talk\)([^{]*)\{padding:0 0 0 var\(--rail\)\}\}", CSS)
    assert m and ":not(.nochrome)" in m.group(1)
    shell = (ROOT / "web" / "shell.css").read_text(encoding="utf-8")
    assert re.search(r"body\.nochrome \.hkpromo\{left:16px\}", shell)
    assert re.search(r"\.nochrome \.ss-toast\{left:50%\}", shell)

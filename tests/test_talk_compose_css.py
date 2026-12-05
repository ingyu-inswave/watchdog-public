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
    assert "#sessionchat.talk .sc-form textarea{font-size:16px}" in CSS[i:i + 300]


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

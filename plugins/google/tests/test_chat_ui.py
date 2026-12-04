"""채팅방 보기 화면 스크립트·스타일(이슈 #605) — 문법·이름 범위·HTML 주입 금지.

화면 동작 자체(스크롤·검색·더 보기)는 브라우저만 안다 — 여기서는 문자열로 잴 수 있는
계약만 붙든다: 스크립트가 파싱되는가, 새 이름이 `chat-` 밖으로 새지 않는가, 사용자 글자가
innerHTML 로 들어갈 길이 없는가."""
import re
import shutil
import subprocess

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트를 sys.path 에 얹는다(판 G)

import chat_ui  # noqa: E402


# ── JS ──────────────────────────────────────────────────────────────────

def test_chat_js_parses(tmp_path):
    """문법 오류 하나면 화면의 스크립트가 통째로 죽는다(한 <script> 안)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 문법 검사를 건너뛴다")
    f = tmp_path / "chat.js"
    f.write_text(chat_ui.CHAT_JS)
    p = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_chat_js_is_one_iife_ending_with_semicolon():
    """계약 §4 — 본문 끝 `<script>` 에 그대로 실리므로 전역 이름을 흘리지 않는다."""
    js = chat_ui.CHAT_JS.strip()
    assert js.startswith("(function(){") and js.endswith("})();")
    assert "<script" not in js and "</script" not in js


def test_chat_js_sets_innerhtml_only_on_template():
    """사용자 글자는 textContent·텍스트 노드로만 다룬다. HTML 문자열을 넣는 곳은 서버
    조각뿐이고 그건 `<template>` 으로 파싱한다(계약 §4)."""
    js = chat_ui.CHAT_JS
    for bad in ("outerHTML", "insertAdjacentHTML", "document.write"):
        assert bad not in js, bad
    targets = re.findall(r"([\w$]+)\.innerHTML\s*=(?!=)", js)
    assert len(targets) == js.count("innerHTML"), "모르는 꼴의 innerHTML 사용"
    for name in targets:
        assert re.search(rf"\b{re.escape(name)}\s*=\s*document\.createElement\(\s*"
                         r"['\"]template['\"]\s*\)", js), f"{name}.innerHTML 은 template 이 아니다"


def test_chat_js_new_names_are_chat_prefixed():
    """스크립트가 붙이는 클래스·data 속성도 `chat-` 접두다 — 전역 CSS 와 부딪히면
    조용히 모양이 깨진다(계약 머리). `data-before` 는 계약 §3.2 의 서버 속성이다."""
    js = chat_ui.CHAT_JS
    classes = re.findall(r"classList\.(?:add|remove|toggle)\(([^)]*)\)", js)
    names = [s for args in classes for s in re.findall(r"'([^']+)'", args)]
    names += re.findall(r"className\s*=\s*'([^']+)'", js)
    assert names, "잴 클래스가 0건 — 정규식이 코드 꼴을 놓쳤다"
    assert all(n.startswith("chat-") for n in names), names
    attrs = re.findall(r"setAttribute\('([^']+)'", js)
    assert all(a.startswith("data-chat-") or a == "data-before" for a in attrs), attrs


# ── CSS ─────────────────────────────────────────────────────────────────

def _blocks(css):
    """최상위 `머리{몸}` 짝 — 중첩 괄호(@media·@keyframes)를 센다."""
    out, i = [], 0
    while True:
        j = css.find("{", i)
        if j < 0:
            assert not css[i:].strip(), f"괄호 밖 찌꺼기: {css[i:][:60]!r}"
            return out
        depth, k = 1, j + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out.append((css[i:j].strip(), css[j + 1:k - 1]))
        i = k


def _split_top(s):
    parts, depth, cur = [], 0, ""
    for ch in s:
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [p.strip() for p in parts + [cur]]


def _first_compound(sel):
    depth = 0
    for i, ch in enumerate(sel):
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(ch, 0)
        if depth == 0 and (ch.isspace() or ch in ">+~"):
            return sel[:i]
    return sel


def _unscoped(css):
    """chat- 로 닻을 내리지 않은 셀렉터 목록. 셀렉터마다 **첫 복합 선택자**에 `.chat-*`
    클래스가 있어야 한다(`.chat-bar .btn`·`mark.chat-mark`·`.rows.chat-spaces` 는 통과,
    `.btn`·`.card .chat-x` 는 실패). @media 는 안을 다시 재고, @keyframes 는 이름을 잰다."""
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    body = body.replace("<style>", "").replace("</style>", "")
    bad = []
    for head, inner in _blocks(body):
        if head.startswith("@media"):
            bad += _unscoped(inner)
        elif head.startswith("@keyframes"):
            if not head.split()[1].startswith("chat-"):
                bad.append(head)
        elif head.startswith("@"):
            bad.append(head)
        else:
            bad += [s for s in _split_top(head)
                    if not re.search(r"\.chat-[\w-]", _first_compound(s))]
    return bad


def test_scope_checker_rejects_unscoped_rules():
    """그물이 이름값을 하는지 — 전역 규칙 넷을 심으면 넷 다 잡아야 한다."""
    planted = ("<style>.btn{a:1}.card .chat-x{a:1}@media (x){.row{a:1}.chat-ok{a:1}}"
               "@keyframes pulse{0%{a:1}}.chat-y .btn,.meta{a:1}</style>")
    assert _unscoped(planted) == [".btn", ".card .chat-x", ".row", "@keyframes pulse", ".meta"]


def test_chat_css_is_style_block_with_only_chat_scoped_rules():
    css = chat_ui.CHAT_CSS
    assert css.startswith("<style>") and css.endswith("</style>")
    rules = _blocks(re.sub(r"/\*.*?\*/", "", css, flags=re.S)[len("<style>"):-len("</style>")])
    assert len(rules) > 20, "잴 규칙이 거의 없다 — 파서가 본문을 놓쳤다"
    assert _unscoped(css) == []


def test_narrow_space_list_cap_stays_inside_narrow_query():
    """공간 목록 상한(34vh)은 방이 열린 좁은 화면에만 건다. 좁은 쿼리 밖에 두면 `:has(.chat-room)` 가
    얹는 명시도가 넓은 화면의 뷰포트 기준 상한을 이기고(리뷰 Minor — 1280×900 에서 목록이 306px),
    한정자를 빼면 방이 안 열린 좁은 화면의 목록까지 조인다."""
    body = re.sub(r"/\*.*?\*/", "", chat_ui.CHAT_CSS, flags=re.S)[len("<style>"):-len("</style>")]
    blocks = _blocks(body)
    assert not [h for h, b in blocks if not h.startswith("@media") and "34vh" in b], "34vh 상한이 쿼리 밖에 있다"
    narrow = [inner for h, inner in blocks if h.replace(" ", "") == "@media(max-width:899.98px)"]
    capped = [" ".join(h.split()) for inner in narrow for h, b in _blocks(inner) if "34vh" in b]
    assert capped == [".chat-cols:has(.chat-room) .chat-spaces"], capped


def test_chat_css_uses_only_existing_color_tokens():
    """다크 모드는 토큰이 알아서 바꾼다 — 새 변수를 만들거나 색을 박으면 한쪽 테마가 깨진다."""
    import ui
    css = re.sub(r"/\*.*?\*/", "", chat_ui.CHAT_CSS, flags=re.S)
    used = set(re.findall(r"var\((--[\w-]+)\)", css))
    defined = set(re.findall(r"(--[\w-]+)\s*:", ui.CSS))
    assert used and used <= defined, sorted(used - defined)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", css), "색을 직접 박았다"

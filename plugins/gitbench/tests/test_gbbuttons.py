"""Git 작업대 머리·도구 줄 단추 규칙 — 소스 그물 ①②③(이슈 #20278, 시안 정본 8.2절).

화면 스크립트는 JS 라 렌더 HTML 이 없다. 단추를 만드는 호출(`h('button', …)`)을 소스에서 잘라 재고, 뜻 사전(`iconwords`)이 정한 이름과 맞춘다.
 ① 글자가 보이는 동작 단추는 `data-keep-label` 갈래(risk·next·clash)를 달고, risk·clash 는 그 갈래의 이름이다. 아이콘만이면 aria-label 과 툴팁이 있다
 ② 단추 안에 글쇠 상자(`kbd`)를 그리지 않는다
 ③ 제품 소스에 `more_vert` 가 없다
"""
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _HERE)
sys.path.insert(0, _WD)         # 핵심 — 플러그인→핵심 import 는 허용

import iconwords  # noqa: E402
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

JS = os.path.join(_PLUGIN, "web", "gitbench.js")
KEEP_KINDS = ("risk", "next", "clash")
VALUE_ACTS = ("repos",)         # 폰 저장소 카드 — 고른 값이 글자인 고르기 칸이라 동작 단추가 아니다(규칙 1-2)

# 머리·도구 줄·칸 머리·빈·오류 자리를 만드는 함수(정본 2.4절 `.gb-bar`·`.gb-pbar`·`.gb-macts`·`.gb-mfilt`·`.mhead`).
# 폰 머리는 phoneView 안이라 따로 잘라 잰다(고르기 줄 `.selbar` 는 판 머리가 아니다)
BUILDERS = ("fetchBtn", "pullBtn", "pushBtn", "writeBtns", "deskBar", "treePane", "logPane", "diffPanes", "mBranches", "mLog",
            "treeBody", "logEmpty", "detBody", "diffBody", "emptyPage")


def _src():
    with open(JS, encoding="utf-8") as f:
        return f.read()


def _close(s, k):
    """`s[k]` 의 여는 괄호에 짝이 되는 닫는 괄호 자리 — 글(따옴표)과 주석은 건너뛴다."""
    depth, n = 0, len(s)
    while k < n:
        c = s[k]
        if c in "'\"`":
            q = c
            k += 1
            while s[k] != q:
                k += 2 if s[k] == "\\" else 1
        elif s.startswith("//", k):
            k = s.find("\n", k)
        elif s.startswith("/*", k):
            k = s.find("*/", k) + 1
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    raise AssertionError("닫는 괄호를 못 찾았다")


def _fn(src, name):
    i = src.index("function " + name + "(")
    j = src.find("\n  function ", i + 1)
    return src[i:j if j > 0 else len(src)]


def _buttons(text):
    """`h('button', { 속성 }, 자식…)` 호출마다 (속성 글, 자식 글, 호출 전체) — 자식에서 아이콘 호출은 뺀다."""
    out, i = [], 0
    while True:
        i = text.find("h('button',", i)
        if i < 0:
            return out
        end = _close(text, text.index("(", i))
        call = text[i:end + 1]
        b = call.index("{")
        pe = _close(call, b)
        props, kids = call[b:pe + 1], call[pe + 1:-1]
        while "icon(" in kids:
            k = kids.index("icon(")
            kids = kids[:k] + kids[_close(kids, k + 4) + 1:]
        kids = re.sub(r"//[^\n]*", "", kids)
        out.append((props, kids, call))
        i = end


def _label(kids):
    return "".join(a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", kids)).strip()


def _attr(props, name):
    m = re.search(r"(?<![\w-])['\"]?" + re.escape(name) + r"['\"]?:\s*'([^']*)'", props)
    return m.group(1) if m else None


def _scopes(src):
    """(이름, 글) — 위 함수들과 폰 머리(phoneView 의 고르는 중 머리 + 쌓기 머리)."""
    parts = [(n, _fn(src, n)) for n in BUILDERS]
    pv = _fn(src, "phoneView")
    parts.append(("phoneView.head", pv[:pv.index("h('div', { class: 'selbar'")] + pv[pv.index("const head ="):pv.index("const body =")]))
    return parts


def test_scopes_find_buttons():
    """그물이 빈 손이 아니다 — 잘라 낸 단추가 모자라면 아래 시험이 아무것도 안 재고 통과한다."""
    n = {name: len(_buttons(t)) for name, t in _scopes(_src())}
    assert n["deskBar"] >= 2 and n["treePane"] == 3 and n["phoneView.head"] >= 3 and n["logEmpty"] == 3, n
    assert sum(n.values()) >= 25, n


def test_net1_text_buttons_carry_keep_label():
    """① 글자가 보이는 동작 단추 — 갈래 표식과, risk·clash 는 그 갈래의 이름."""
    bad = []
    for scope, text in _scopes(_src()):
        for props, kids, _call in _buttons(text):
            label = _label(kids)
            if not re.search(r"[A-Za-z가-힣]", label) or _attr(props, "data-act") in VALUE_ACTS:
                continue                                              # 아이콘만(또는 개수만) · 값 고르기
            kind = _attr(props, "data-keep-label")
            if kind not in KEEP_KINDS:
                bad.append((scope, label, "표식 없음"))
            elif kind != "next" and not iconwords.keep_ok(kind, label):
                bad.append((scope, label, kind + " 이름이 아니다"))
    assert not bad, bad


def test_net1_icon_only_buttons_have_name_and_tip():
    """① 아이콘만 단추는 aria-label 과 툴팁을 들고, 툴팁은 그 이름으로 시작한다(그물 ⑤ 의 한쪽)."""
    bad = []
    for scope, text in _scopes(_src()):
        for props, kids, call in _buttons(text):
            if re.search(r"[A-Za-z가-힣]", _label(kids)) or _attr(props, "data-act") in VALUE_ACTS:
                continue
            aria, tip = _attr(props, "aria-label"), _attr(props, "title") or _attr(props, "data-tip")
            if aria is None and "'aria-label'" not in props:
                bad.append((scope, call[:80], "aria-label 없음"))
            elif _attr(props, "title") is None and "title:" not in props and "'data-tip'" not in props:
                bad.append((scope, call[:80], "툴팁 없음"))
            elif aria and tip and not tip.startswith(aria):
                bad.append((scope, aria, "툴팁이 이름으로 시작하지 않는다: " + tip))
    assert not bad, bad


def test_net1_changed_buttons_use_dictionary_names():
    """이번에 바뀐 아이콘만 단추의 이름이 뜻 사전의 글 이름 틀 안에 든다."""
    src = _src()
    want = {"viewmenu": ("tune", "보기 설정"), "viewsheet": ("tune", "보기 설정"), "undiff": ("chevron_left", "뒤로 — 커밋"),
            "back": ("chevron_left", "뒤로"), "keys": ("keyboard", "이 화면 단축키")}
    seen = set()
    for scope, text in _scopes(src):
        for props, kids, call in _buttons(text):
            act = _attr(props, "data-act")
            if act in want:
                icon, name = want[act]
                assert "icon('%s')" % icon in call, (act, icon)
                assert _attr(props, "aria-label") == name, (act, _attr(props, "aria-label"))
                assert iconwords.name_ok(icon, name)
                seen.add(act)
    assert seen == set(want), seen
    row = [c for _p, _k, c in _buttons(_fn(src, "phoneView")) if "'rowmore'" in c][0]
    assert "icon('more_horiz')" in row and "'aria-label': '더 보기 — '" in row and "'data-tip': '더 보기 — '" in row


def test_net1_risk_group_and_clash_label_marks():
    """위험 무리 넷은 risk, 가져오기는 clash — 데스크톱 도구 줄과 폰 동작 줄이 같은 만드는 함수를 쓴다."""
    src = _src()
    for fn, kind in (("fetchBtn", "clash"), ("pullBtn", "risk"), ("pushBtn", "risk")):
        (props, _kids, _call), = _buttons(_fn(src, fn))
        assert _attr(props, "data-keep-label") == kind, fn
    kinds = [_attr(p, "data-keep-label") for p, _k, _c in _buttons(_fn(src, "writeBtns"))]
    assert kinds == ["risk", "risk"], kinds                           # 머지·선택 업데이트 (Pull·Push 는 위 함수가 만든다)
    assert "fetchBtn(true), pullBtn(true), pushBtn(true)" in _fn(src, "mBranches")   # 폰 동작 줄 — 같은 단추를 쓴다


def test_net2_no_kbd_inside_buttons():
    """② 단추 안에는 글쇠 상자를 그리지 않는다 — 키는 툴팁 끝과 `?` 목록이 싣는다(메뉴 줄의 키 글은 단추 밖 항목이라 센다)."""
    for scope, text in _scopes(_src()):
        for _props, _kids, call in _buttons(text):
            assert "kbd" not in call, (scope, call[:100])


def test_net3_no_more_vert_in_product_source():
    """③ 더 보기는 `more_horiz` 하나다 — 이 플러그인 소스(시험 뺌)에 `more_vert` 가 없다."""
    hits = []
    for dp, _dirs, files in os.walk(_PLUGIN):
        if os.path.basename(dp) in ("tests", "__pycache__"):
            continue
        for fn in files:
            if fn.endswith((".py", ".js", ".css", ".html", ".md")):
                with open(os.path.join(dp, fn), encoding="utf-8") as f:
                    if "more_vert" in f.read():
                        hits.append(os.path.join(dp, fn))
    assert not hits, hits


def test_desk_bar_order_and_wrap():
    """어긋남 31 — [저장소 … 다시 읽기] … [단축키][가져오기] | [Pull][Push][머지][선택 업데이트]. 접지 않고 감싼다."""
    src = _src()
    bar = _fn(src, "deskBar")
    order = [bar.index(x) for x in ("class: 'bl'", "'data-act': 'refresh'", "class: 'bsafe'", "'data-act': 'keys'", "fetchBtn(false)",
                                    "class: 'brisk'", "writeBtns()")]
    assert order == sorted(order), order
    wb = _fn(src, "writeBtns")
    assert wb.index("pullBtn(false)") < wb.index("pushBtn(false)") < wb.index("'data-act': 'merge'") < wb.index("'data-act': 'upd'")
    with open(os.path.join(_PLUGIN, "web", "gitbench.css"), encoding="utf-8") as f:
        css = f.read().replace(" ", "")
    assert ".gb-app.gb-br{flex-wrap:wrap;max-width:100%}" in css and ".gb-app.gb-brisk{padding-left:8px;border-left:" in css
    assert "overflow:hidden" not in css[css.index(".gb-app.gb-bsafe"):css.index(".gb-app.gb-brisk{padding")]   # 접지 않는다


def test_phone_acts_list_the_view_action():
    """폰 「이 화면」 칸 — 글자를 잃은 「보기 설정」이 글로 선다(규칙 1-7). 대상은 그 단추의 `data-pact`."""
    import gbpage
    assert gbpage.ACTS == (("viewsheet", "보기 설정", "tune", "viewsheet"),)
    (props, _k, _c), = [b for b in _buttons(_fn(_src(), "mBranches")) if "'viewsheet'" in b[0]]
    assert _attr(props, "data-pact") == "viewsheet"

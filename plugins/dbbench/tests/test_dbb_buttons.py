"""DB 작업대 머리·도구 줄 단추 규칙 — 소스 그물 ①②③(이슈 #20278, 시안 정본 8.2절).

서버가 그리는 머리(`.dbb-head`)·연결 줄(`.dbb-tbar`)은 렌더 HTML 로, 화면 스크립트가 그리는 줄은 단추 호출(`el('button', …)`)을 소스에서 잘라 잰다.
 ① 글자가 보이는 동작 단추는 `data-keep-label` 갈래(risk·next·clash)를 달고, 아이콘만이면 aria-label 과 툴팁이 있다
 ② 단추 안에 글쇠 상자(`kbd`)를 그리지 않는다
 ③ 제품 소스에 `more_vert` 가 없다
"""
import os
import re
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import config  # noqa: E402,F401
import console  # noqa: E402,F401
import dbb_page  # noqa: E402
import iconwords  # noqa: E402

JS = os.path.join(_PLUGIN, "web", "dbbench.js")
KEEP_KINDS = ("risk", "next", "clash")
VALUE_MARKS = ("data-dbb-tab", "data-dbb-seg", "data-dbb-view", "role: 'tab'", "role: 'radio'")     # 값 고르기(탭·세그먼트) — 글자만이 규칙이다
HAS_TEXT = re.compile(r"[A-Za-z가-힣]")

# 머리·연결 줄·빈·오류 자리를 만드는 함수(정본 2.4절 `.dbb-head`·`.dbb-tbar`·`.dbb-tabs`). 쿼리 편집기의 실행줄은 이 경계 밖이다
BUILDERS = ("retryBtn", "toQueryBtn", "refBtn", "connRow", "tabHead", "renderList", "renderWork")


def _src():
    with open(JS, encoding="utf-8") as f:
        return f.read()


def _close(s, k):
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
    """`el('button', { 속성 }, 자식…)` 호출마다 (속성 글, 자식 글, 호출 전체) — 자식에서 아이콘 호출은 뺀다."""
    out, i = [], 0
    while True:
        i = text.find("el('button',", i)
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


def _label(props, kids):
    t = "".join(a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", kids)).strip()
    m = re.search(r"\btext:\s*'([^']*)'", props)
    return t or (m.group(1) if m else "")


def _attr(props, name):
    m = re.search(r"(?<![\w-])['\"]?" + re.escape(name) + r"['\"]?:\s*'([^']*)'", props)
    return m.group(1) if m else None


def _scopes():
    src = _src()
    parts = [(n, _fn(src, n)) for n in BUILDERS]
    pq = _fn(src, "paintQuery")
    parts.append(("paintQuery.empty", pq[pq.index("else if (!S.conns.length)"):pq.index("else if (!c)")]))
    return parts


def _is_value(props):
    return any(m in props for m in VALUE_MARKS)


def test_scopes_find_buttons():
    n = {name: len(_buttons(t)) for name, t in _scopes()}
    assert n["retryBtn"] == 1 and n["connRow"] == 1 and n["renderList"] >= 2 and n["renderWork"] >= 3 and n["paintQuery.empty"] == 1, n
    assert sum(n.values()) >= 10, n


def test_net1_text_buttons_carry_keep_label():
    """① 글자가 보이는 동작 단추 — 화면 스크립트가 그리는 줄은 모두 빈·오류 자리의 다음 동작(next)이다."""
    bad = []
    for scope, text in _scopes():
        for props, kids, _call in _buttons(text):
            label = _label(props, kids)
            if not HAS_TEXT.search(label) or _is_value(props):
                continue
            kind = _attr(props, "data-keep-label")
            if kind not in KEEP_KINDS:
                bad.append((scope, label, "표식 없음"))
            elif kind != "next" and not iconwords.keep_ok(kind, label):
                bad.append((scope, label, kind + " 이름이 아니다"))
    assert not bad, bad


def test_net1_icon_only_buttons_have_name_and_tip():
    bad = []
    for scope, text in _scopes():
        for props, kids, call in _buttons(text):
            if HAS_TEXT.search(_label(props, kids)) or _is_value(props):
                continue
            aria, tip = _attr(props, "aria-label"), _attr(props, "title") or _attr(props, "data-tip")
            if "'aria-label'" not in props:
                bad.append((scope, call[:80], "aria-label 없음"))
            elif "title:" not in props and "'data-tip'" not in props:
                bad.append((scope, call[:80], "툴팁 없음"))
            elif aria and tip and not tip.startswith(aria):
                bad.append((scope, aria, "툴팁이 이름으로 시작하지 않는다: " + tip))
    assert not bad, bad


def _html_buttons(body, cls):
    """렌더 HTML 의 `class="<cls>"` 묶음 안 단추들 — (여는 태그, 아이콘을 뺀 안쪽 글, 단추 전체)."""
    i = body.index('class="%s"' % cls)
    seg = body[i:]
    seg = seg[:seg.index("</aside>")] if cls == "dbb-tbar" else seg[:seg.index('<p id="dbb-msg"')]
    out = []
    for m in re.finditer(r"(<button\b[^>]*>)(.*?)</button>", seg, re.S):
        inner = re.sub(r"<span class=\"msr\"[^>]*>.*?</span>", "", m.group(2))
        out.append((m.group(1), re.sub(r"<[^>]+>", "", inner).strip(), m.group(0)))
    return out


def _body():
    code, body, _ = dbb_page.page("/dbbench", {}, token="tk")
    assert code == 200
    return body


def test_net1_head_and_toolbar_html():
    """머리(다시 읽기·이 화면 단축키)와 연결 줄(거르기 지우기·연결 추가)은 모두 아이콘만 — 이름·툴팁이 있고 사전의 이름이다."""
    body = _body()
    head, tbar = _html_buttons(body, "dbb-head"), _html_buttons(body, "dbb-tbar")
    assert len(head) == 2 and len(tbar) == 2, (head, tbar)
    want = {"reload": ("refresh", "다시 읽기"), "keys": ("keyboard", "이 화면 단축키"), "add": ("add", "연결 추가")}
    seen = set()
    for tag, text, whole in head + tbar:
        assert text == "", (tag, text)                                 # 글자가 없다 — 이 줄에는 1-4 갈래 동작이 없다
        assert "aria-label=" in tag and "title=" in tag and "data-tip=" in tag, tag
        label = re.search(r'aria-label="([^"]*)"', tag).group(1)
        tip = re.search(r'title="([^"]*)"', tag).group(1)
        assert tip.startswith(label), (label, tip)
        act = re.search(r'data-dbb-act="([^"]*)"', tag)
        if act and act.group(1) in want:
            icon, name = want[act.group(1)]
            assert label == name and ">" + icon + "<" in whole and iconwords.name_ok(icon, label), (tag, whole)
            seen.add(act.group(1))
    assert seen == set(want), seen


def test_net1_tooltip_names_keys_on_desktop():
    """키는 툴팁 끝 「(키)」 로 — 연결 추가 n, 이 화면 단축키 ?. 단추 안에는 글쇠 상자가 없다(그물 ②)."""
    body = _body()
    keys = [t for t, _x, _w in _html_buttons(body, "dbb-head") if 'data-dbb-act="keys"' in t][0]
    add = [t for t, _x, _w in _html_buttons(body, "dbb-tbar") if 'data-dbb-act="add"' in t][0]
    assert 'title="이 화면 단축키 (?)"' in keys and 'title="연결 추가 (n)"' in add
    for _tag, _text, whole in _html_buttons(body, "dbb-head") + _html_buttons(body, "dbb-tbar"):
        assert "<kbd" not in whole
    js = _src()
    assert "row(kb('?')" in js and "row(kb('n'), '연결 추가')" in js     # `?` 목록(「이 화면 단축키」 창)에 둘 다 실린다


def test_net2_no_kbd_inside_buttons():
    """② 화면 스크립트가 그리는 줄의 단추 안에 글쇠 상자가 없다. (쿼리 편집기·고치기 칸의 「취소 Esc」 는 판 안 동작이라 이 경계 밖이다)"""
    for scope, text in _scopes():
        for _props, _kids, call in _buttons(text):
            assert "kbd" not in call, (scope, call[:100])


def test_net3_no_more_vert_in_product_source():
    """③ 더 보기는 `more_horiz` 하나다 — 이 플러그인 소스(시험 뺌)에 `more_vert` 가 없다."""
    hits = []
    for dp, _dirs, files in os.walk(_PLUGIN):
        if os.path.basename(dp) in ("tests", "__pycache__", "jdbc", "bin"):
            continue
        for fn in files:
            if fn.endswith((".py", ".js", ".css", ".html", ".md")):
                with open(os.path.join(dp, fn), encoding="utf-8") as f:
                    if "more_vert" in f.read():
                        hits.append(os.path.join(dp, fn))
    assert not hits, hits
    src = _src()
    assert src.count("icon('more_horiz')") == 2                      # 연결 줄 단추와 폰 연결 화면 머리 — 이름은 「더 보기 — …」
    assert iconwords.name_ok("more_horiz", "더 보기 — 연결 메뉴")


def test_phone_acts_list_the_add_action():
    """폰 「이 화면」 칸 — 글자를 잃은 「연결 추가」가 글로 선다(규칙 1-7). 대상은 그 단추의 `data-pact`."""
    assert dbb_page.ACTS == (("add", "연결 추가", "add", "add"),)
    body = _body()
    assert 'data-dbb-act="add" data-pact="add"' in body
    assert "data-fab-pact=\"add\"" in body and "연결 추가" in body


def test_back_buttons_are_chevron_left_icon_only():
    """뒤로는 `chevron_left` 하나다(어긋남 50, Git 과 같은 꼴) — 폰 연결 화면 머리·표 머리의 둘이 이름 「뒤로」와 길게 누르기 툴팁을 든다."""
    src = _src()
    assert "arrow_back" not in src
    backs = [c for _p, _k, c in _buttons(src) if "'data-dbb-act': 'back'" in c]
    assert len(backs) == 2 and all("icon('chevron_left')" in c and "'data-tip': '뒤로'" in c and "'aria-label': '뒤로'" in c for c in backs)
    assert iconwords.name_ok("chevron_left", "뒤로")

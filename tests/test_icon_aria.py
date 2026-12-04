"""아이콘의 접근 이름(이슈 #1116, spec `specs/2026-10-15-console-flow-1113-design.md` §4.5 f5).

`ui.icon` 이 `aria-hidden` 을 달면서 ligature 글자(「play_circle」)가 단추 이름에서 빠졌다. 그 대신 글 없는 아이콘
단추는 이름이 비므로 `aria-label` 을 같이 단다. 이 파일은 두 겹으로 그것을 지킨다.

- 렌더: `ui.icon`, 그리고 같은 마크업을 손으로 만드는 JS 세 곳(`web/sheet.js`, `web/frag.js`, `livediff.py`).
- 소스: 제품 코드에서 `>{ui.icon("…")}</button>` 꼴(아이콘 하나뿐인 단추·링크)을 모두 찾아 여는 태그에
  `aria-label` 이 있는지 본다. 이름이 붙은 넷(search·codeview 둘·google assist 둘)은 그물이 실제로 그 자리를
  보는지도 따로 단언한다 — 정규식이 하나도 못 찾으면 그물은 헛돈다."""
import os
import re

import search
import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SKIP = ("__pycache__", "tests", "evidence", "docs", "specs", "plans", ".git", "node_modules")
# 아이콘 하나만 든 단추·링크의 닫는 자리 — 앞이 여는 태그의 `>` 이고(f-string 이음 따옴표·줄바꿈 허용), 뒤가 곧 닫는 태그
_ONLY = re.compile(r'>\s*(?:[\'"]\s*\n\s*f?[\'"])?\{ui\.icon\(\s*"([a-z_0-9]+)"\s*\)\}\s*</(button|a)>')


def _product_py():
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [d for d in dirnames if d not in _SKIP]
        for f in filenames:
            if f.endswith(".py"):
                yield os.path.join(dirpath, f)


def _icon_only_controls():
    """[(상대 경로, 아이콘, 여는 태그 조각)] — 여는 태그는 닫는 자리 앞의 마지막 `<button`/`<a ` 부터."""
    out = []
    for p in _product_py():
        src = open(p, encoding="utf-8").read()
        for m in _ONLY.finditer(src):
            tag = m.group(2)
            start = src.rfind("<button" if tag == "button" else "<a ", 0, m.start() + 1)
            out.append((os.path.relpath(p, HERE), m.group(1), src[start:m.start() + 1]))
    return out


def test_icon_is_hidden_from_screen_readers():
    assert ui.icon("search") == '<span class="msr" aria-hidden="true">search</span>'


def test_js_builders_of_the_same_markup_hide_the_icon_too():
    import livediff
    for name in ("sheet.js", "frag.js"):
        js = open(os.path.join(HERE, "web", name), encoding="utf-8").read()
        assert re.findall(r'<span class="msr"(?! aria-hidden="true")', js) == [], name
        assert 'class="msr" aria-hidden="true">' in js, name
    src = open(livediff.__file__, encoding="utf-8").read()
    assert re.findall(r'<span class="msr"(?! aria-hidden="true")', src) == []


def test_icon_only_buttons_and_links_carry_aria_label():
    found = _icon_only_controls()
    missing = [(p, ic) for p, ic, opening in found if "aria-label" not in opening]
    assert missing == []
    # 그물이 실제로 이름 붙은 자리를 본다(spec §4.5 넷 + render_search) — 못 찾으면 위 단언은 헛참이다.
    # 비서의 아이콘만 있던 두 단추(일정 지우기 `delete`, 메일 「+」 `add`)는 이슈 #2308 판단 4·6 으로 판의 글 줄이 됐다 —
    # 이제 그 파일에 아이콘만 있는 단추가 없어야 한다(되살아나면 위험 동작이 다시 아이콘만으로 선다)
    seen = {(p.replace(os.sep, "/"), ic) for p, ic, _o in found}
    for want in (("search.py", "search"), ("codeview.py", "search")):
        assert want in seen, want
    assert not [ic for p, ic in seen if p == "plugins/google/assist.py"]
    assert sum(1 for p, ic, _o in found if p == "codeview.py" and ic == "search") == 2


def test_search_bar_button_has_a_name():
    html = search._form("", "all")
    m = re.search(r'<button type="submit" class="btn"([^>]*)><span class="msr" aria-hidden="true">search</span>'
                  r'</button>', html)
    assert m and 'aria-label="찾기"' in m.group(1)

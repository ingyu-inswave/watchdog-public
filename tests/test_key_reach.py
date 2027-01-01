"""키보드 길 그물 — 글로 잡는 쪽(이슈 #20799). 정본 `docs/dev-standards.md` 1절 첫 줄 「마우스 없이 키보드만으로 다룰 길이 늘 있다」.

새 단추나 판이 마우스만 되는 꼴로 들어오면 빨갛다. 화면 코드(파이썬·`web/`·플러그인)의 마크업 글과 CSS 를 훑어 다섯을 잰다.

- K1 — 누를 것이라고 적은 role(`button`·`tab`·`option`·`link` 등)이나 `onclick` 이 있는데 초점을 못 받는 태그(`tabindex` 없음).
- K2 — 손 모양 커서(`pointer`·`grab`·`*-resize`)를 받는 클래스·속성·id 가 누를 수 없는 태그(`div`·`span` 등)에만 붙고 `tabindex` 도 없다.
  태그 안에 바로 적은 커서(`style="cursor:pointer"`)도 본다. 어느 태그에 붙는지 글에서 못 찾은 것도 빨강이다(모르고 넘기지 않는다).
- K3 — 「끌」 글이 든 `title` 을 단 손잡이가 초점을 못 받는다.
- K5 — `hidden` 인 파일 칸(`<input type="file" hidden>`). 이름표를 눌러야만 열려 Tab 도 `;` 도 못 닿는다. 안 보이되 초점은 받게 둔다
  (본보기: `talkview.py` `sc-pick`).
- K4 — 마우스를 올려야만 드러나는 것(`:hover` 가 `display`·`visibility`·`opacity` 로 켠다)에 초점 짝(`:focus-visible`·`:focus-within`·`:focus`)이 없다.

고치는 법: 누를 것은 `<button>`·`<a href>` 로 쓴다. 안 되면 `tabindex="0"` 과 Enter 를 준다. 끄는 것은 화살표로도 옮기게 한다
(본보기: 조수 창 폭 손잡이 `web/secwin.js` `keyStep`, 트리 폭 `web/tree.js`, 간트 마감 `plan.py`). 정말 마우스만 되는 자리는 `EXEMPT` 에
까닭(키로는 어디서 같은 일을 하나)과 함께 적는다. 까닭이 없거나 더는 안 걸리는 항목은 빨강이다. 이 시험은 글만 본다 — 스크립트가 붙이는
것과 진짜로 닿는지는 브라우저 시험(`tests/test_key_reach_browser.py`)이 잰다."""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE = {"a", "button", "input", "select", "textarea", "summary", "label", "option", "iframe", "video", "audio"}
_FOCUS = re.compile(r":focus(?:-visible|-within)?\b")

# (갈래, 파일, 이름) → 까닭. 이름은 `scan` 이 내는 대로 적는다(K4 는 선택자의 마지막 덩이).
EXEMPT = {
    ("K1", "web/searchwin.js", ".sw-row"): "검색 창의 줄 — 초점은 글 칸에 남고 ↑ ↓ 로 고르고 Enter 로 연다(aria-activedescendant)",
    ("K2", "web/shell.css", ".sw-row"): "검색 창의 줄 — 초점은 글 칸에 남고 ↑ ↓ 로 고르고 Enter 로 연다(aria-activedescendant)",
    ("K2", "web/map.css", ".imap-band"): "전체 지도의 되감기 띠 — 누르면 멈춤·이어 보기, 끌면 그날. 키로는 Space 와 ← →, 멈춤 단추, 띠 안의 날짜 슬라이더",
    ("K2", "web/graphkit.css", "li"): "이슈 관계 그림의 찾기 목록 — 초점은 글 칸에 남고 ↑ ↓ 로 고르고 Enter 로 간다(aria-activedescendant)",
    ("K1", "web/sessionchat.js", ".tk-qi"): "대화 글 칸의 / 명령 줄 — 초점은 글 칸에 남고 ↑ ↓ 로 고르고 Enter 로 넣는다",
    ("K2", "web/talk.css", ".tk-qi"): "대화 글 칸의 / 명령 줄 — 초점은 글 칸에 남고 ↑ ↓ 로 고르고 Enter 로 넣는다",
    ("K2", "web/talk.css", ".tk-title"): "넓은 창의 대화 제목 — 누르는 꼴(`data-bp-open`)에는 tabindex 가 있고 Enter 를 받는다. 이슈 없는 대화의 제목은 누를 것이 아니다",
    ("K2", "web/stage.css", ".sg-t"): "폰 단계 껍데기의 제목 — 누를 수 있을 때 `web/stage.js` 가 role 과 tabindex 를 단다",
    ("K2", "web/shell.css", ".shandle"): "폰 시트의 끌기 손잡이 — 데스크톱에는 안 선다. 시트는 Esc 로 닫는다",
    ("K2", "web/settled.css", ".shandle"): "좁은 마우스 창의 시트 손잡이 — 키로는 같은 시트 바닥의 「닫기」 단추(`data-ev-close`)나 Esc 다",
    ("K2", "web/usage.css", ".us-pc"): "폰에서만 누르는 카드다(`pointer:coarse` 안의 규칙) — 데스크톱은 카드 안의 것이 다 펴져 있다",
    ("K2", "web/field.css", ".fw-r"): "기술지원 행 — 누르면 행 안 사이트 링크(`data-fw-go`)로 간다. 키로는 그 링크다",
    ("K2", "plugins/meetings/web/meetings.css", ".mt-note"): "안내 줄이다 — 바로 아래 규칙이 `cursor:default` 로 되돌린다",
    ("K2", "plugins/meetings/web/photos.css", ".ph-big"): "견주기의 사진 — 두 번 눌러 키우기와 끌기다. 키로는 + - 0 과 머리 줄의 단추",
    ("K2", "plugins/meetings/web/photos.css", ".ph-z"): "견주기의 키운 사진 — 끌어 옮긴다. 키로는 0 으로 되돌리거나 배율 단추",
    ("K2", "plugins/meetings/web/photos.css", ".ph-ib"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "plan.py", ".gmark"): "간트의 마감 ○ — 끌 수 있는 것(`data-duedrag`)에는 tabindex 가 있고 ← → 와 Enter 를 받는다. 나머지는 표시다",
    ("K2", "plan.py", ".hnd"): "간트 막대 끝 끌기 — 키로는 그 행의 일수 칸(`.pdays`)이다",
    ("K2", "web/shell.css", ".drag-h"): "순서 끌기 — 키로는 간트면 그 행 메뉴의 「위로·아래로」, 이슈 목록의 고정한 행이면 Alt+↑ ↓ 다",
    ("K1", "flow_view.py", ".drag-h"): "고정한 행의 차례 끌기 — 키로는 행에서 Alt+↑ ↓ 다(`web/pinsort.js`)",
    ("K1", "mine_view.py", ".drag-h"): "고정한 행의 차례 끌기 — 키로는 행에서 Alt+↑ ↓ 다(`web/pinsort.js`)",
    ("K2", "plugins/dbbench/web/dbbench.css", ".dbb-conn"): "연결 나무의 줄(`role=treeitem`) — 나무 안에서 화살표로 고르고 Enter 로 연다",
    ("K2", "web/shell.css", ".dp-tile"): "결정 카드의 사진·파일 이름표(`<label>`) — 안의 파일 칸이 안 보이는 채 초점을 받는다",
    ("K2", "web/talk.css", ".dc-tile"): "결정 카드의 사진·파일 이름표(`<label>`) — 안의 파일 칸이 안 보이는 채 초점을 받는다",
    ("K2", "web/settings.css", ".set-to"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/shell.css", ".kp-x"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/shell.css", ".rp-line"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/shell.css", ".rp-pri"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/talk.css", ".tk-fin"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/talk.css", ".tk-fon"): "단추다(`<button>`) — 태그와 클래스를 다른 줄에서 지어 글로는 못 잇는다",
    ("K2", "web/desk.css", ".gchip"): "탭 묶음의 머리 — 묶음 메뉴는 묶음에 든 탭의 메뉴에서 키로 연다",
    ("K2", "web/shell.css", ".sl-st"): "세션 단계 줄 — `sessionsteps.py` 가 tabindex 를 달고 `web/sessions.js` 가 Enter 를 받는다",
    ("K2", "web/update.css", ".up-row"): "링크나 단추다(`a.up-row`·`button.up-row`) — 속성을 따로 지어 글로는 못 잇는다",
    ("K2", "web/shell.css", ".nw-more"): "이 클래스를 단 마크업이 지금 없다 — 남은 규칙이다",
    ("K2", "web/shell.css", ".nw-link"): "이 클래스를 단 마크업이 지금 없다 — 남은 규칙이다",
    ("K2", "web/shell.css", ".tm-ov-stage"): "그림 크게 보기의 바탕 — 닫기는 Esc 와 닫기 단추, 넘기기는 화살표다",
    ("K2", "web/shell.css", ".tm-big"): "그림 크게 보기의 바탕 — 닫기는 Esc 와 닫기 단추, 넘기기는 화살표다",
    ("K2", "web/shell.css", ".tm-tall"): "그림 크게 보기의 바탕 — 닫기는 Esc 와 닫기 단추, 넘기기는 화살표다",
    ("K2", "web/skyline.css", "*"): "스카이라인의 건물 — 키로는 위 단계 칸에서 Enter 로 같은 이슈가 든 목록을 연다",
    ("K2", "web/talk.css", ".sfold"): "접힌 배치 이음매 — `talkview.py` 가 role 과 tabindex 를 이어 붙인 글로 단다",
    ("K2", "web/mymenu.css", ".mm-hdl"): "내 메뉴 순서 끌기 — 키로는 그 행 「옮기기」 메뉴다",
    ("K3", "mymenu_page.py", ".mm-hdl"): "내 메뉴 순서 끌기 — 키로는 그 행 「옮기기」 메뉴다",
    ("K2", "plugins/google/cal_grid.py", ".hnd"): "일정 길이 끌기 — 키로는 일정을 열어 시작·끝 칸을 고친다",
    ("K5", "secret_page.py", ".sec-file"): "보이는 「파일에서 읽기」 단추가 스크립트로 이 칸을 연다 — 키로는 그 단추다",
    ("K5", "web/secretary.js", 'type="file" multiple hidden da'): "보이는 「파일 붙이기」 단추가 스크립트로 이 칸을 연다 — 키로는 그 단추다",
    ("K5", "talkview.py", 'type="file" {attrs} hidden{off'): "폰의 ＋ 서랍 칸이다 — 데스크톱에는 안 선다. 데스크톱은 작성 줄의 「파일」이다",
    ("K4", "web/plainops.css", ".pc-qa"): "대화 목록 행 끝의 보관 단추 — 키로는 행에서 `.` 메뉴의 「보관」이다",
}


def _files():
    """화면 코드 — 파이썬·`web/`·플러그인. [(경로, 글)]."""
    out = []
    for d, exts in ((".", (".py",)), ("web", (".js", ".css"))):
        out += [os.path.normpath(os.path.join(d, n)) for n in sorted(os.listdir(os.path.join(ROOT, d))) if n.endswith(exts)]
    plug = os.path.join(ROOT, "plugins")
    for name in sorted(os.listdir(plug)) if os.path.isdir(plug) else ():
        for sub, exts in (("", (".py",)), ("web", (".js", ".css"))):
            d = os.path.join(plug, name, sub)
            if os.path.isdir(d):
                out += [os.path.relpath(os.path.join(d, n), ROOT) for n in sorted(os.listdir(d)) if n.endswith(exts)]
    got = []
    for p in out:
        with open(os.path.join(ROOT, p), encoding="utf-8") as f:
            got.append((p, f.read()))
    return got


_TAG = re.compile(r"<(span|div|li|tr|td|th|i|b|p|img|svg|ul|ol|em|strong|figure|section|article|header|h[1-6]|time|code|pre)\b([^<>]*)", re.S)
_OFF_BTN = re.compile(r"""(?=.*role=\\?["']button)(?=.*tabindex=\\?["']-1)""", re.S)
_ROLE = re.compile(r"""role=\\?["'](?:button|menuitem\w*|tab|option|link|switch|checkbox|slider)\\?["']|\bonclick=""")
_FILE = re.compile(r'<input\b[^<>]*type=\\?"file\\?"[^<>]*')
_DRAG = re.compile(r"""title=\\?["'][^"']*끌""")
_ANY_CLASS = re.compile(r"""<([a-z][a-z0-9]*)\b([^<>]*?)\bclass=\\?["']([^"'<>]*)([^<>]*)""")
_POINT = re.compile(r"cursor:\s*(?:pointer|grab|zoom-in|(?:col|row|ew|ns|nwse|nesw)-resize)\b")
_BODY = re.compile(r"\{([^{}]*)\}")
_SHOWN = re.compile(r"(?:^|;)\s*(?:display:\s*(?!none)[a-z-]+|visibility:\s*visible|opacity:\s*(?:1|0?\.\d+))\s*(?:!important)?\s*(?:;|$)")


# 스크립트가 태그를 짓는 꼴 셋 — `createElement('div')…className='x'`, 도우미 `mk('div','x')`·`h('div',{cls:'x'})`, 단추만 짓는 `btn(…,'x'…)`
_MADE = re.compile(r"""createElement\('([a-z][a-z0-9]*)'\)([^\n]{0,200}?)\.className\s*=\s*'([\w -]+)([^\n]{0,300})""")
_HELP = re.compile(r"""\b(\w+)\('([a-z][a-z0-9]*)'\s*,\s*((?:\{[^{}]{0,200}?\b['"]?(?:class|cls|className)['"]?:\s*)?)'([\w -]+)(?=([^\n]{0,300}))""")
_BTN = re.compile(r"""\b\w*[bB]tn\((?:'[\w-]*',\s*)?'([\w -]+)'""")


def _made(text):
    """스크립트가 짓는 태그 → [(태그, 초점을 받나, 클래스들)]."""
    out = [(t, "tabindex" in (a + b).lower(), c) for t, a, c, b in _MADE.findall(text)]
    out += [(t, "tabindex" in (a + b).lower(), c) for f, t, a, c, b in _HELP.findall(text) if not re.search(r"[bB]tn$", f)]
    out += [(t, f, "gb-" + c.replace(" ", " gb-")) for t, f, c in out if "'gb-' + t" in text]      # Git 작업대의 도우미는 앞머리를 붙인다
    return out + [("button", True, c) for c in _BTN.findall(text)]


def _head(attrs):
    """그 태그를 가리키는 이름 — 첫 클래스(없으면 id, 그것도 없으면 태그 앞머리)."""
    m = re.search(r"""\bclass=\\?["']\s*([\w-]+)""", attrs) or re.search(r"""\bid=\\?["']([\w-]+)""", attrs)
    return "." + m.group(1) if m else attrs.strip()[:30]


def _last(sel):
    """선택자의 마지막 덩이 — `a>b .c:hover` → `.c:hover`. 괄호 안의 빈칸·콤마는 가르지 않는다."""
    return re.split(r"[\s>+~]+(?![^()]*\))", sel.strip())[-1]


def _all_native(base):
    """`:is(a,button)`·`:where(button)` — 괄호 안의 갈래가 모두 제 힘으로 초점을 받는 태그인가. 하나라도 아니면 그 갈래 때문에 본다."""
    m = re.search(r":(?:is|where)\(([^()]*)\)", base)
    return bool(m) and all((re.match(r"[a-z][a-z0-9]*", x.strip()) or [""])[0] in NATIVE for x in m.group(1).split(","))


def _rules(css):
    """[(선택자들, 몸)] — 몸을 먼저 찾고 앞 규칙의 끝까지 거슬러 선택자를 읽는다(긴 글에서도 한 번만 훑는다)."""
    out, end = [], 0
    for m in _BODY.finditer(css):
        head = css[max(end, m.start() - 2000):m.start()]
        out.append((re.split(r"[{};]", head)[-1], m.group(1)))
        end = m.end()
    return out


def scan(files):
    """→ {(갈래, 파일, 이름): 까닭 글}. 파일은 `_files()` 꼴의 [(경로, 글)]."""
    hits = {}
    tags = {}                                            # 클래스 → {(태그, 초점을 받나)}
    for path, text in files:
        if path.endswith(".css"):
            continue
        for m in _TAG.finditer(text):
            attrs = m.group(2)
            if _OFF_BTN.match(attrs):
                hits.setdefault(("K1", path, _head(attrs)), f"{path}:{text.count(chr(10), 0, m.start()) + 1} 단추라면서 초점 차례에서 빠졌다")
            if _POINT.search(attrs) and "tabindex" not in attrs:
                hits.setdefault(("K2", path, _head(attrs)), f"{path}:{text.count(chr(10), 0, m.start()) + 1} <{m.group(1)}> 손 모양 커서인데 초점을 못 받는다")
            if "tabindex" in attrs or "aria-hidden" in attrs and not _DRAG.search(attrs):
                continue
            line = text.count("\n", 0, m.start()) + 1
            if _ROLE.search(attrs):
                hits.setdefault(("K1", path, _head(attrs)), f"{path}:{line} <{m.group(1)}> 가 누를 것이라면서 초점을 못 받는다")
            if _DRAG.search(attrs):
                hits.setdefault(("K3", path, _head(attrs)), f"{path}:{line} <{m.group(1)}> 끄는 손잡이가 초점을 못 받는다")
        for m in _FILE.finditer(text):
            if re.search(r"\bhidden\b", m.group(0)):
                hits.setdefault(("K5", path, _head(m.group(0)[6:])), f"{path}:{text.count(chr(10), 0, m.start()) + 1} 숨은 파일 칸은 키로 못 고른다")
        for m in _ANY_CLASS.finditer(text):
            for c in re.findall(r"[A-Za-z][\w-]*", re.sub(r"\{[^}]*\}", " ", m.group(3))):
                tags.setdefault(c, set()).add((m.group(1), "tabindex" in m.group(2) + m.group(4)))
        for t, f, cs in _made(text):
            for c in cs.split():
                tags.setdefault(c, set()).add((t, f))
        for m in re.finditer(r"<([a-z][a-z0-9]*)\b([^<>]*)", text):
            for a in re.findall(r"\b(data-[\w-]+)", m.group(2)):
                tags.setdefault("[" + a, set()).add((m.group(1), "tabindex" in m.group(2)))
            for a in re.findall(r"""\bid=\\?["']([\w-]+)""", m.group(2)):
                tags.setdefault("#" + a, set()).add((m.group(1), "tabindex" in m.group(2)))
    for path, text in files:
        if path.endswith(".js") or not ("cursor:" in text or ":hover" in text):
            continue                                     # CSS 는 `.css` 와 파이썬 글에만 있다
        rules = _rules(re.sub(r"/\*.*?\*/", "", text, flags=re.S))
        lit = set()                                      # 초점 짝이 있는 규칙 — 상태를 뗀 선택자
        for sels, _b in rules:
            if ":focus" in sels:
                for sel in re.split(r",(?![^()]*\))", sels):
                    lit.add(_last(re.sub(_FOCUS, "", sel)) if _FOCUS.search(sel) else "")
        for sels, body in rules:
            for sel in re.split(r",(?![^()]*\))", sels):
                last = _last(sel)
                if _POINT.search(body):
                    base = re.sub(r":not\([^)]*\)", "", last)
                    if re.match(r"[a-z]", base) and re.match(r"[a-z][a-z0-9]*", base).group(0) in NATIVE or "tabindex" in base or _all_native(base):
                        continue
                    base = re.sub(r":has\(.*$", "", _last(re.sub(r":has\(.*$", "", sel)))
                    keys = re.findall(r"\.([\w-]+)", base) or re.findall(r"\[data-[\w-]+|#[\w-]+", base)
                    got = set().union(*[tags.get(c, set()) for c in keys] or [set()])
                    if not any(t in NATIVE for t, _f in got) and not (got and all(f for _t, f in got)):
                        name = "." + keys[-1] if keys and keys[-1][0] not in "[#" else base
                        what = f"<{'·'.join(sorted({t for t, _f in got}))}> 뿐이다" if got else "어느 태그에 붙는지 못 찾았다"
                        hits.setdefault(("K2", path, name), f"{path} `{sel.strip()[-80:]}` — 손 모양 커서인데 {what}")
                if ":hover" in sel and _SHOWN.search(body) and re.match(r"^[^{]*\S", sel):
                    bare = _last(sel.replace(":hover", ""))
                    if bare not in lit:
                        hits.setdefault(("K4", path, bare), f"{path} `{sel.strip()[-90:]}` — 마우스를 올려야만 드러난다")
    return hits


def test_every_press_has_a_key_path():
    hits = scan(_files())
    bad = [f"{k[0]} {why} — 이름 {k[2]!r}" for k, why in sorted(hits.items()) if k not in EXEMPT]
    assert not bad, ("키보드로 못 닿는 자리다. <button> 으로 바꾸거나 tabindex 와 Enter 를 주고, 정말 마우스만 되면 "
                     "tests/test_key_reach.py 의 EXEMPT 에 까닭과 함께 적어라:\n" + "\n".join(bad))


def test_exemptions_are_live_and_have_reasons():
    hits = scan(_files())
    assert not [k for k, why in EXEMPT.items() if len(why.strip()) < 10], "까닭 없는 예외"
    assert not sorted(set(EXEMPT) - set(hits)), "더는 안 걸리는 예외다 — 지워라"


def test_the_net_catches_mouse_only_code():
    """일부러 넣은 나쁜 꼴 다섯이 갈래마다 걸리고, 고친 꼴은 안 걸린다."""
    bad = [("web/x.js", """h='<div class="zz-row" role="button">열기</div><span class="zz-grip" title="끌어서 옮기기"></span><div class="zz-card">보기</div><label>파일<input type="file" class="zz-file" hidden></label>'"""),
           ("web/x.css", ".zz-card{cursor:pointer}\n.zz-more{display:none}\n.zz-card:hover .zz-more{display:block}")]
    assert {(k, n) for k, _p, n in scan(bad)} == {("K1", ".zz-row"), ("K3", ".zz-grip"), ("K2", ".zz-card"), ("K4", ".zz-more"), ("K5", ".zz-file")}
    # 스크립트가 짓는 것, 태그에 바로 적은 커서, 속성 선택자, 초점 차례에서 뺀 단추, 어디에도 없는 클래스
    more = [("web/y.js", """var b=document.createElement('div');b.className='zy-made';h('div',{cls:'zy-help'},'x');
             t='<div class="zy-inl" style="cursor:pointer">보기</div><span data-zy>x</span><div class="zy-off" role="button" tabindex="-1">x</div>'"""),
            ("web/y.css", ".zy-made{cursor:pointer}\n.zy-help{cursor:pointer}\n[data-zy]{cursor:pointer}\n.zy-lost{cursor:pointer}\n.zy-pan :is(button,.zy-mix){cursor:pointer}")]
    assert {n for _k, _p, n in scan(more)} == {".zy-made", ".zy-help", ".zy-inl", "[data-zy]", ".zy-off", ".zy-lost", ".zy-mix"}
    good = [("web/x.js", """h='<button class="zz-row">열기</button><span class="zz-grip" tabindex="0" title="끌거나 화살표로 옮기기"></span><div class="zz-card" tabindex="0">보기</div><label>파일<input type="file" class="zz-file sr-only"></label>'"""),
            ("web/x.css", ".zz-card{cursor:pointer}\n.zz-more{display:none}\n.zz-card:hover .zz-more,.zz-card:focus-within .zz-more{display:block}\n.zz-pan :where(button){cursor:pointer}\n.zz-pan :is(a,button){cursor:pointer}")]
    assert not scan(good)


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_hint_labels_stay_put_and_never_shadow_each_other():
    """`;` 표지 글자 — 앞 대상의 글자는 나머지 대상(링크·고르기 칸)이 몇이든 그대로이고, 어느 글자도 다른 글자의 앞부분이 아니다
    (앞부분이면 두 글자째를 치기 전에 눌린다)."""
    with open(os.path.join(ROOT, "web/keys.js"), encoding="utf-8") as f:
        js = f.read()
    a, b = js.index("  var HINT_CHARS="), js.index("  var hints=null")
    out = subprocess.run(["node", "-e", js[a:b] + """
      console.log(JSON.stringify([[5,0],[39,10],[60,168],[60,169],[41,2000]].map(function(x){return labels(x[0]).concat(restLabels(x[1]));})))"""],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert [len(x) for x in got] == [5, 49, 228, 229, 2041]
    for ls in got:
        assert len(set(ls)) == len(ls)
        heads = set(ls)
        assert not [x for x in ls if any(x[:k] in heads for k in range(1, len(x)))]
    assert got[1][:5] == got[0] and got[2][:39] == got[3][:39] == got[1][:39]      # 앞 대상은 안 밀린다
    assert max(map(len, got[2][60:])) == 2                                          # 나머지는 168개까지 두 글자다

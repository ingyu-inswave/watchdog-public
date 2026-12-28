"""문서 화면 — `/docs` 목록과 관제소 문서 묶음(#860). 핵심이다(판 D #998, 결정 947.19).

**관제소 문서 묶음**은 굽지 않는 묶음이다 — 이 모듈 옆 `docs/` 를 그대로 읽는다
(`/docs/console/<이름>`). html(안내서)은 파일에 공통 CSS 와 시리즈 띠를 넣어 내고(`_dress_guide`, 이슈 #1622) 캡처는
`docs/guide-img/` 에서 따로 낸다. md 는 콘솔이 렌더해 관제소 셸 안에 낸다.
이름이 `console_docs()` 목록에 **정확히** 있을 때만 연다(목록과 서빙이 같은 함수를 본다 —
갈라 두면 목록에서 뺀 것이 URL 로는 열린다). 낡음 판정은 해당이 없다 — 콘솔과 함께 배포되는
판이라 낡을 산출이 따로 없다.

**허브의 묶음**(이슈 #1611 설계 3·4절, 판 1 #1619)은 `docs/index.toml`(목록표)이 정한다 — 묶음과 순서만 얹는다.
목록표에 없는 문서는 맨 아래 「분류 안 됨」에 서고(숨기지 않는다), 목록표에는 있는데 폴더에 없는 문서는 걷고, 0편이
된 묶음은 머리째 걷는다(판단 기록 결정 35·42). 목록표를 못 읽으면 묶음 없는 평면 목록으로 내려가고 못 읽은 자리를
한 줄로 말한다. 화면 계약은 `specs/2026-11-10-console-docs-1611-mockups/decisions.md` 가 정본이다.

절 가르기와 절 주소는 `docsections` 하나다 — 허브의 절 수·절 링크와 md 화면의 머리 id 가 같은 함수에서 나온다.

**브랜드 매뉴얼**(`bin/docs-build` 정적 산출)은 문서 제공자가 갖는다 — 핵심은 묻기만 한다.
제공자는 플러그인이 `reg.provider("docs", obj)` 로 넣고(`plugin_registry.PROVIDERS`), 메서드
셋(`index_html`, `fetch`, `adapt_html`)은 `plugins/edgesquare/esq_docs.py` 머리말이 계약이다.
선택 메서드 `search_sections(since=None)`(`plugin_registry.OPTIONAL_METHODS`, 이슈 #2203)이 있으면 본문 색인이
매뉴얼 절을 싣는다 — 반환 꼴도 같은 머리말이 계약이다.
제공자가 없으면 목록은 관제소 묶음만이고 브랜드 경로는 404 다. 경로 안전(루트 밖·확장자
허용목록·낡음)은 전부 제공자 계약이다 — 여기서 다시 판정하지 마라(두 곳에 두면 한 곳만 고쳐진다).
"""
import datetime
import html
import json
import os
import re
import stat
import tomllib
import urllib.parse

import config
import docsections
import mdrender
import plugin_registry
import ui

# 문서 제공자 자리 이름(`plugin_registry.PROVIDER_SLOTS`).
PROVIDER = "docs"
# 관제소 묶음 html 의 Content-Type(브랜드 쪽 허용목록 `esq_docs.MIME` 의 html 과 같은 값).
HTML_TYPE = "text/html; charset=utf-8"

# 관제소 문서 묶음의 자리. 새 설정·환경변수를 두지 않는다 — `bin/deploy-console` 이
# `docs/` 를 통째로 옮기므로 배포 사본의 `docs/` 에서는 모듈 옆이 곧 운영
# 경로다(`coord.PROMPT_PATH` 와 같은 꼴).
CONSOLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
# 본문 색인기와 이름 원천이 읽는 문서 자리(이슈 #2203) — None 이면 `CONSOLE_DIR`. 시험이 빈 폴더로 돌린다(색인기를
# 지나는 시험마다 실제 `docs/` 900행을 새 색인에 넣지 않게). 허브와 서빙은 이 값을 보지 않는다.
INDEX_ROOT = None


def index_root():
    return INDEX_ROOT or CONSOLE_DIR


# URL 첫 조각. 이 갈래를 제공자보다 **먼저** 가져가고, 문서 제공자(`esq_docs.brand_keys`)도
# 이 이름을 **예약**한다 — 같은 이름의 산출 디렉터리가 생겨도 브랜드로 받지 않는다. 한 URL 에
# 두 묶음이 겹치면 목록이 보인 것과 URL 이 여는 것이 갈린다. 그 브랜드가 `brands.json` 에 오르면
# 제공자의 `missing_brands` 가 낡음을 내는데, 보이는 실패라 감수한다.
CONSOLE_KEY = "console"
# 관제소 묶음이 받는 확장자 — 이 묶음의 허용목록이다(md 는 렌더, html 은 파일 서빙).
_CONSOLE_EXT = (".html", ".md")
# 원문·이력은 코드 화면이 갖는다 — md 화면에서 그리로 잇는다. 자리는 관제소가 든 저장소(`config.SELF_REPO`,
# 이슈 #2294 판 A)로 짓는다 — 지금은 `/code/claude/main/blob/tools/watchdog/docs/…`, 관제소가 레포 뿌리면
# `/code/watchdog/main/blob/docs/…`. 못 찾았으면(`("", "")`) 빈 값이고 화면은 그 링크를 빼고 그린다.
def src_repo_docs():
    """`(저장소 키, 레포 뿌리에서 문서 폴더까지)` — 관제소가 든 저장소를 못 찾았으면 None."""
    key, prefix = config.SELF_REPO
    if not key:
        return None
    return key, (f"{prefix}/docs" if prefix else "docs")


def src_href(name):
    """문서 `name` 의 원문(코드 화면) 주소 — 저장소를 못 찾았으면 빈 값."""
    r = src_repo_docs()
    return f"/code/{r[0]}/main/blob/{r[1]}/{urllib.parse.quote(name)}" if r else ""


def tree_href():
    """문서 폴더(코드 화면) 주소 — 폴더를 못 읽을 때 잇는 자리(판단 기록 11절 「저장소의 docs 폴더 보기(코드 화면)」).
    저장소를 못 찾았으면 빈 값."""
    r = src_repo_docs()
    return f"/code/{r[0]}/main/tree/{r[1]}" if r else ""


def src_key(name):
    """문서 `name` 의 이름 색인 파일 행 키(`f:<저장소>:<경로>`, 검색이 같은 파일을 한 행으로 접는다 — 이슈 #2203).
    저장소를 못 찾았으면 None."""
    r = src_repo_docs()
    return f"f:{r[0]}:{r[1]}/{name}" if r and name else None


# 안내서의 공통 셸(이슈 #1622, 설계 5.6) — 여섯 편이 함께 쓰는 CSS 와 캡처 자리. `_` 로 시작하는 이름과 폴더라 문서
# 목록에 들지 않는다. 안내서 파일은 CSS 도 시리즈 띠도 들지 않고, 서빙할 때 `_dress_guide` 가 넣는다.
GUIDE_CSS_NAME = "_guide.css"
GUIDE_IMG_DIR = "guide-img"
_GUIDE_IMG_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
# 목록표와 상태 파일 — 확장자와 머리 글자 때문에 `console_docs()` 목록에 들지 않는다.
INDEX_NAME = "index.toml"
# 판 3 의 `bin/deploy-console` 이 배포 사본에 놓는 상태 파일(설계 5.4). 이 판은 읽기만 한다 — 없으면 고친 날이 빈칸이다.
STATUS_NAME = ".status.json"
# 안내서 묶음 — 절 줄을 늘 펴 두고(결정 7) 넓은 화면의 왼쪽 단에 선다(결정 29).
GUIDE_KEY = "guide"
# 목록표에 없는 문서의 묶음(결정 35) — 감사 기록 아래, 접지 않는다.
UNSORTED = {"key": "unsorted", "label": "분류 안 됨", "reader": "목록표에 없는 문서다. index.toml 에 올린다",
            "word": "문서", "docs": [], "band": [], "folded": False}
# 목록표를 못 읽었을 때 평면 목록 한 묶음.
_FLAT = {"key": "all", "label": "관제소 문서", "reader": "", "word": "문서", "docs": [], "band": [], "folded": False}

# 셸 밖 문서 창(안내서 html)이 쓰는 칠 — 셸 `:root` 의 `--mark-bg` 값(밝음·어두움)을 그대로 읽는다. 그 창은 셸 CSS 를
# 싣지 않으므로 이름을 `--dm-mark` 로 가둔다(`mark_float.css` 의 `--mk-*` 와 같은 사정).
_MARK = re.findall(r"--mark-bg:([^;]+);", ui.CSS)
# MSR `arrow_back` 글리프(`assets/msr.woff2` 의 uniE5C4, fontTools SVGPathPen 으로 뽑고 y 를 뒤집었다 — `ui.MARK_ICON_PATH`
# 와 같은 방식). 안내서 창은 아이콘 폰트를 싣지 않는다.
_BACK_PATH = ("M313 -440 509 -244Q521 -232 520.5 -216Q520 -200 508 -188Q496 -177 480 -176.5Q464 -176 452 -188L188 -452"
              "Q182 -458 179.5 -465Q177 -472 177 -480Q177 -488 179.5 -495Q182 -502 188 -508L452 -772Q463 -783 479.5 -783"
              "Q496 -783 508 -772Q520 -760 520 -743.5Q520 -727 508 -715L313 -520H760Q777 -520 788.5 -508.5Q800 -497 800 -480"
              "Q800 -463 788.5 -451.5Q777 -440 760 -440Z")
_BACK_SVG = ('<svg viewBox="0 -960 960 960" width="18" height="18" aria-hidden="true" focusable="false"'
             ' style="flex:none;margin-right:4px"><path fill="currentColor" d="' + _BACK_PATH + '"/></svg>')


def origin_of(referer):
    """떠나온 화면 `(경로, 이름)` 또는 None(결정 25). 이름과 경로는 **서버의 화면 표**(`ui.fold_screens()`)에서
    낸다 — 요청에 실려 온 Referer 는 표의 어느 줄인지 고르는 열쇠로만 쓰고 글자를 되울리지 않는다. 허브(`/docs`)는
    「문서 허브」다. 표의 경로와 같거나 그 아래 경로(`/issues/12` → 이슈)면 그 화면이고, 다른 문서(`/docs/…`)나
    표에 없는 곳은 None(지금 줄 그대로)이다."""
    if not referer:
        return None
    try:
        p = urllib.parse.urlsplit(str(referer)).path or "/"
    except ValueError:
        return None
    pre = ui.base()
    if pre and (p == pre or p.startswith(pre + "/")):
        p = p[len(pre):] or "/"
    if p in ("/docs", "/docs/"):
        return ("/docs", "문서 허브")
    if p.startswith("/docs/"):
        return None
    table = {}
    for path, label, _g, _f in ui.fold_screens():
        table.setdefault(path, label)
    if p in table:
        return (p, table[p])
    best = max((k for k in table if k != "/" and p.startswith(k + "/")), key=len, default=None)
    return (best, table[best]) if best else None


# 문서 위에 얹는 복귀 줄. 산출 파일은 건드리지 않고 응답 스트림에서만 넣는다
# (`tools/mark/adapters/docs-server.js` 와 같은 관용구). 폰에서 문서로 들어가면
# 관제소 하단 탭이 사라지므로, 돌아갈 길이 브라우저 뒤로가기밖에 없어진다.
#
# 링크 칸이 곧 탭 표적이다(#760 G6-23) — 폰에서 나가는 유일한 길인데 68×18·36×18
# 이었다. 여백을 줄에서 링크로 옮겨 칸을 44px(글자 18px + 위아래 13px)로 세운다.
# 줄 높이는 그 칸이 정하므로 줄 자체는 위아래 여백이 없다. 글자 자리는 그대로다
# (왼쪽 8+6=14px, 두 글자 사이 2+6+6=14px — 종전 여백·간격과 같다).
#
# 맨 앞 링크는 `arrow_back` 아이콘을 달고(종전 `&larr;` 글리프 — 판단 기록 4절), 떠나온 화면을 알면 그 이름이 맨 앞에
# 선다(「머지 큐 화면으로」, 결정 25). 누르면 뒤로 가기와 같다(`web/docs_back.js`). 허브에서 왔으면 맨 앞이 「문서 허브」다.
_A = 'style="color:{c};text-decoration:none;padding:13px 6px;display:inline-flex;align-items:center{w}"'


def _bar(origin=None):
    """문서 창 위 얇은 이동 줄(바이트) — 접두가 부를 때 읽히도록 함수다. `origin` 은 `origin_of` 의 값."""
    def a(href, text, *, first=False, back=False, color="#79c0ff"):
        st = _A.format(c=color, w=";font-weight:600" if back and origin and origin[0] != "/docs" else "")
        return (f'<a href="{ui.url(href)}"{" data-back" if back else ""} {st}>'
                f'{_BACK_SVG if first else ""}{ui.esc(text)}</a>')
    if origin and origin[0] != "/docs":
        links = a(origin[0], f"{origin[1]} 화면으로", first=True, back=True) + a("/docs", "문서 허브")
    else:
        links = a("/docs", "문서 허브", first=True, back=bool(origin))
    links += a("/", "관제소", color="#8b949e")
    # 폰 뒤로 단추(이슈 #20200) — 지금 링크는 그대로 두고 맨 앞에 더한다. 이 창은 아이콘 폰트·셸 CSS 가 없어 인라인 SVG 다.
    # 단계 2(`/docs/…`)·부모는 문서 허브, 이름은 메뉴의 「문서」다. 속성의 부모는 접두 없는 앱 주소다.
    parent = "/docs"
    return (
        f'<style>{ui.STAGE_BACK_FLOAT_CSS}</style>'
        '<div style="font:13px/1.4 -apple-system,BlinkMacSystemFont,&quot;Segoe UI&quot;,'
        '&quot;Malgun Gothic&quot;,sans-serif;background:#1f2328;color:#d1d9e0;'
        f'padding:0 8px;display:flex;gap:2px;align-items:center;flex-wrap:wrap" data-stage="2" data-parent="{parent}">'
        f'{ui.stage_back_html(parent, _docs_menu_name(), svg=True)}{links}</div>'
    ).encode("utf-8")


def _docs_menu_name():
    """뒤로 단추의 이름 — 메뉴(`desk.menu_rows()`)에서 `/docs` 의 이름. 못 읽으면 「문서」."""
    try:
        import desk
        return next((label for path, label, _ic in desk.menu_rows() if path == "/docs"), "문서")
    except Exception:       # 메뉴를 못 읽어도 줄은 선다 — 이름은 편의다
        return "문서"


def _arrive_style():
    """안내서 창에 닿은 절의 칠과 위 띄우기(결정 26) — `<h2>`·`<h3>` 의 `:target`. 어두움은 뿌리 `data-scheme` 을 따르고, 그
    속성이 없는 묶음의 독립 html(판단 22)은 OS 질의 폴백이 같은 값을 건다(이슈 #20317)."""
    light = _MARK[0].strip() if _MARK else "#fbe2a2"
    dark = _MARK[1].strip() if len(_MARK) > 1 else light
    return ('<style>:root{--dm-mark:' + light + '}:root[data-scheme=dark]{--dm-mark:' + dark + '}'
            '@media (prefers-color-scheme:dark){:root:not([data-scheme]){--dm-mark:' + dark + '}}'
            ':is(h2,h3)[id]{scroll-margin-top:16px}'
            ':is(h2,h3):target{background:var(--dm-mark);border-radius:4px;padding-left:8px;padding-right:8px}</style>')


def _md_title_at(lines):
    """첫 `# ` 줄의 (줄 번호, 제목). 펜스 안의 `# ` 는 셸 주석이지 제목이 아니다.
    제목에서는 꾸밈 글자(`*`·백틱)를 뺀다 — 목록 한 줄과 탭 이름은 글자로만 나간다.
    없으면 (None, None)."""
    fenced = False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("# "):
            title = " ".join(line[2:].replace("*", "").replace("`", "").split())
            return (i, title) if title else (None, None)
    return (None, None)


def _doc_title(path, ext):
    """목록에 쓸 제목 — md 는 첫 `# ` 줄, html 은 `<title>`. 앞 8KB 만 본다(239KB 짜리
    md 를 목록 한 줄 때문에 통째로 읽지 않는다). BOM 은 뗀다 — 안 떼면 첫 줄이 `# ` 로
    시작하지 않아 제목을 놓친다. 못 찾으면 None."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192).decode("utf-8-sig", "replace")
    except OSError:
        return None
    if ext == ".md":
        return _md_title_at(head.split("\n"))[1]
    m = re.search(r"<title>(.*?)</title>", head, re.S | re.I)
    if not m:
        return None
    return " ".join(html.unescape(m.group(1)).split()) or None


def console_docs(root=None):
    """관제소 묶음에 실을 문서 목록 — **서빙·목록이 함께 보는 SOT**(`esq_docs.brand_keys` 와
    같은 원칙). `fetch` 는 이름이 여기 **정확히** 있을 때만 연다. 이름은 `listdir` 산출이라
    `/`·`..` 이 섞일 수 없고, 그래서 이 갈래는 브랜드 쪽 `resolve` 같은 경로 판정이 없다.

    빼는 것: 허용 밖 확장자 · `.`·`_` 로 시작하는 것(숨김·초안) · 정규 파일이 아닌 것 ·
    **심링크**(대상이 어디든 뺀다 — 이 폴더에 링크를 둘 이유가 없고, 있다면 통로다).
    순서는 안내(html) 먼저, md 는 파일명 순(목록표를 못 읽을 때의 평면 목록 순서이기도 하다).
    폴더를 못 읽으면 `[]` — 화면이 어디를 봤는지 말한다(`_console_block`). `root` 는 읽을 폴더(없으면 `CONSOLE_DIR` —
    본문 색인기는 `index_root()` 를 준다)."""
    root = root or CONSOLE_DIR
    try:
        names = os.listdir(root)
    except OSError:
        return []
    out = []
    for n in names:
        ext = os.path.splitext(n)[1].lower()
        path = os.path.join(root, n)
        if (ext not in _CONSOLE_EXT or n.startswith((".", "_"))
                or os.path.islink(path) or not os.path.isfile(path)):
            continue
        out.append({"name": n, "kind": ext[1:], "title": _doc_title(path, ext) or n})
    out.sort(key=lambda d: (d["kind"] != "html", d["name"]))
    return out


def load_index(root=None):
    """목록표 `docs/index.toml` → `(묶음 목록, "")` 또는 `(None, 못 읽은 까닭 한 줄)`. 묶음은
    `{key, label, reader, word, docs, band, folded}` 이다. 파서는 `tomllib`(`sitecfg` 와 같다). `root` 는
    `console_docs` 와 같다."""
    path = os.path.join(root or CONSOLE_DIR, INDEX_NAME)
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError:
        return None, f"목록표 {path} 가 없다"
    except OSError as e:
        return None, f"목록표 {path} 를 못 읽었다({e.strerror or e})"
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        return None, f"목록표 {path} 를 못 읽었다({e})"
    groups = raw.get("group")
    if not isinstance(groups, list) or not groups:
        return None, f"목록표 {path} 에 [[group]] 이 없다"
    out = []
    for n, g in enumerate(groups, 1):
        docs = g.get("docs") if isinstance(g, dict) else None
        if not (isinstance(g, dict) and isinstance(g.get("key"), str) and g["key"]
                and isinstance(g.get("label"), str) and g["label"]
                and isinstance(docs, list) and all(isinstance(d, str) for d in docs)):
            return None, f"목록표 {path} 의 {n}번째 묶음에 key·label·docs 가 없거나 꼴이 틀렸다"
        band = g.get("band") or []
        out.append({"key": g["key"], "label": g["label"], "reader": str(g.get("reader") or ""),
                    "word": str(g.get("word") or ""), "docs": list(docs),
                    "band": [str(b) for b in band] if isinstance(band, list) else [],
                    "folded": g.get("folded") is True})
    return out, ""


def hub_groups(docs=None, root=None):
    """허브에 설 묶음 — `([(묶음, [문서 …])], 못 읽은 까닭)`. 문서는 `console_docs()` 의 행이다.

    한 문서는 목록표에서 먼저 나온 묶음 하나에만 선다. 목록표에 없는 문서는 맨 뒤 「분류 안 됨」, 폴더에 없는
    이름은 걷고, 0편 묶음은 내지 않는다(결정 35·42). 목록표를 못 읽으면 평면 목록 한 묶음과 그 까닭이다.
    `root` 는 `console_docs` 와 같다(본문 색인기가 묶음 키와 종류 낱말을 여기서 얻는다)."""
    docs = console_docs(root) if docs is None else docs
    groups, err = load_index(root)
    if groups is None:
        return ([(_FLAT, list(docs))] if docs else []), err
    by = {d["name"]: d for d in docs}
    placed = set()
    out = []
    for g in groups:
        mine = []
        for n in g["docs"]:
            if n in by and n not in placed:
                placed.add(n)
                mine.append(by[n])
        if mine:
            out.append((g, mine))
    rest = [d for d in docs if d["name"] not in placed]
    if rest:
        out.append((UNSORTED, rest))
    return out, ""


def load_status():
    """판 3 의 상태 파일 `docs/.status.json` — `{"generated": "YYYY-MM-DD HH:MM", "docs": {이름: {"modified":
    "YYYY-MM-DD"}}}` 꼴로 읽는다. 안내서에는 `reviewed`(확인한 날)와 `changes`(그 뒤 화면 코드 변경 수, 못 셌으면 null)가 더
    있다. 없거나 못 읽거나 꼴이 다르면 `{}`(고친 날 칸이 빈칸으로 선다 — 설계 5.4, 7절).
    파일은 `bin/deploy-console` 이 `bin/docs-status --json` 으로 배포 사본에 쓴다(이슈 #1621)."""
    try:
        with open(os.path.join(CONSOLE_DIR, STATUS_NAME), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _day(value, year=None):
    """고친 날 칸(판단 기록 11절) — 올해는 `MM-DD`, 다른 해는 `YYYY-MM-DD`. 날짜 꼴이 아니면 빈칸."""
    s = str(value or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return ""
    year = year or datetime.date.today().year
    return s[5:10] if s[:4] == str(year) else s[:10]


def _modified(status, name):
    d = (status.get("docs") or {}) if isinstance(status.get("docs"), dict) else {}
    row = d.get(name)
    return str(row.get("modified") or "") if isinstance(row, dict) else ""


def _rel_href(target):
    """문서 속 상대 링크 `[글](경로)` 의 행선지(이슈 #20234) — 접두 없는 콘솔 안 경로(접두는 `mdrender` 가 붙인다) 또는
    None(글자로 남긴다).

    같은 묶음 문서(`console_docs` 에 정확히 있는 이름)면 문서 화면 `/docs/console/<이름>`(닻 그대로)이다. 그 밖
    (`../GLOSSARY.md`·`../plugins/…`)은 문서 폴더 기준으로 푼 저장소 경로를 `textlinks.path_url` 에 맡긴다 — 저장소
    base 판에 실제로 있을 때만 코드 화면 주소가 나오고, 저장소 밖으로 나가거나 없는 경로는 None 이다(죽은 링크를 안 만든다).
    코드 화면에는 머리글 id 가 없어 닻은 버린다."""
    import posixpath
    import textlinks              # 지연 import — textlinks 가 codeview·livediff 를 늦게 싣는 순환 고리 안에 있다
    path, _, frag = str(target or "").partition("#")
    if not path or "\\" in path or "\0" in path:
        return None
    norm = posixpath.normpath(path)
    if "/" not in norm and any(d["name"] == norm for d in console_docs()):
        return "/docs/console/" + urllib.parse.quote(norm) + (f"#{frag}" if frag else "")
    r = src_repo_docs()
    if not r:
        return None
    full = posixpath.normpath(f"{r[1]}/{norm}")
    if full.startswith("..") or full.startswith("/"):
        return None
    return textlinks.path_url(full)


# 폰 떠 있는 메뉴 「이 화면」 칸 — 머리의 「여기서 묻기」 단추(`data-pact="ask"`)를 대신 누른다(코드 화면 `codeview.FILE_ACTS` 의 첫 줄과 같다)
MD_ACTS = (("ask", "여기서 묻기", "dictionary", "ask"),)


def _render_md(doc, text, origin=None):
    """관제소 md 한 편을 콘솔 셸에 싣는다. 렌더러는 `mdrender.md_html` — escape-first
    라 콘솔 오리진에 그대로 실어도 된다. 상대 링크는 `_rel_href` 가 행선지를 정하고(이슈 #20234 — 못 정하면 글자),
    그 렌더러가 못 하는 것(raw HTML 은 글자로 남는다)은 원문을 갖는 코드 화면으로 잇는다. 첫 `# ` 줄은 페이지 제목과
    겹치므로 본문에서 뺀다 — 그 줄이 목록 제목으로 쓰였을 때만이다. 제목은 앞 8KB 에서
    찾으므로, 첫 머리가 그 뒤에 있으면 제목은 파일명이 되고 그 머리는 본문에 남는다.

    문서 화면만 켜는 것(이슈 #1619): 머리글마다 GitHub 꼴 id 와 같은 문서 안 `[글](#닻)` 링크(결정 19 —
    `mdrender` 의 선택 인자 `anchors`, 기본 출력은 그대로다), 돌아가는 줄 아래 `##` 절 목록 접이 하나(결정 28 —
    16개 이하면 펴 둔다), 떠나온 화면이 맨 앞에 서는 돌아가는 줄(결정 25). 주소의 번호는 `docsections.Slugger` 가
    지은 차례다 — 뺀 제목 줄도 먼저 세어 절 가르기(`docsections.split_md`)와 같은 주소가 나온다."""
    lines = text.split("\n")
    i, title = _md_title_at(lines)
    slugger = docsections.Slugger()
    if i is not None and title == doc["title"]:
        m = mdrender.HEADING_RE.match(lines[i].strip())
        slugger(docsections.plain_heading(m.group(2) if m else title))
        del lines[i]
    body_md = mdrender.md_html("\n".join(lines), anchors=lambda raw: slugger(docsections.plain_heading(raw)),
                               links=_rel_href)
    src = src_href(doc["name"])
    back = ui.icon("arrow_back")
    if origin and origin[0] != "/docs":
        links = (f'<a class="dm-from" href="{ui.url(origin[0])}" data-back>{back}{ui.esc(origin[1])} 화면으로</a>'
                 f'<a href="{ui.url("/docs")}" data-dm-hub><span data-dm-hubt>문서 허브</span></a>')
    else:
        links = (f'<a href="{ui.url("/docs")}" data-dm-hub{" data-back" if origin else ""}>{back}'
                 '<span data-dm-hubt>문서 허브</span></a>')
    # `<nav>` 가 아니다 — 셸 CSS 의 `nav` 규칙은 하단 탭 몫이라 이 줄이 바닥에 붙는다.
    meta = (f'<div class="dm-meta" role="navigation" aria-label="돌아가기">{links}'
            + (f'<a href="{ui.addr(src)}">원문·이력은 코드 화면</a>' if src else "") + '</div>')
    ask = (f'<button type="button" class="askopen" data-pact="ask" aria-haspopup="dialog">{ui.icon("dictionary")}<span>여기서 묻기</span>'
           '<kbd>q</kbd></button>')
    h2s = [s for s in docsections.split_md(text) if s.level == 2]
    toc = ""
    if h2s:
        items = "".join(f'<li><a href="#{ui.esc(s.anchor)}">{ui.esc(s.heading)}</a></li>' for s in h2s)
        toc = (f'<details class="dm-toc" data-dm-toc{" open" if len(h2s) <= 16 else ""}>'
               f'<summary><b>절</b><span class="dm-n">{len(h2s)}</span>{ui.icon("expand_more")}</summary>'
               f'<ul class="dm-toc-l">{items}</ul></details>')
    body = (f'<style>{ui.DOCS_CSS}</style><div class="dm-doc"><div class="dm-top">{meta}{ask}</div>{toc}'
            f'<div class="card" data-ask="docs">{body_md}</div></div><script>{ui.DOCS_BACK_JS}</script>'
            + ui.herask_tags("docs"))
    return ui.page(doc["title"], body, active="/docs",
                   subtitle=f"관제소 문서 · {doc['name']}", acts=MD_ACTS)


def _open_plain(path):
    """정규 파일의 바이트 — 심링크는 따라가지 않고, 없거나 정규 파일이 아니면 None."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read()
    except OSError:
        return None
    finally:
        os.close(fd)


def guide_band(name):
    """안내서 머리의 시리즈 띠 — 목록표 `guide` 묶음의 순서와 짧은 이름(`band`)으로 그린다. 폴더에 없는 편은 뺀다
    (팀 발행본에는 이슈 조정자 안내가 없다). 그 묶음의 문서가 아니거나 목록표를 못 읽었으면 빈 글이다."""
    groups, _err = load_index()
    g = next((g for g in groups or [] if g["key"] == GUIDE_KEY), None)
    if g is None or name not in g["docs"]:
        return ""
    here = {d["name"] for d in console_docs()}
    cells = [f"<b>{ui.esc(short)}</b>" if n == name else f'<a href="{ui.url(doc_href(n))}">{ui.esc(short)}</a>'
             for n, short in zip(g["docs"], g["band"]) if n in here]
    return "" if not cells else '<nav class="series" aria-label="관제소 안내 문서">\n' + "\n".join(cells) + "\n</nav>\n"


def _dress_guide(name, data):
    """안내서 html 에 공통 셸을 입힌다 — `</head>` 앞에 `_guide.css`, `<main>` 바로 뒤에 시리즈 띠. 파일은 건드리지
    않는다. 넣을 것이나 넣을 자리가 없으면 그 조각만 빠진 채로 낸다(꾸밈이 없어도 글은 읽힌다). 글자가 아니라
    바이트로 다뤄 나머지는 파일 그대로 나간다."""
    css = _open_plain(os.path.join(CONSOLE_DIR, GUIDE_CSS_NAME))
    if css:
        data = data.replace(b"</head>", b"<style>\n" + css + b"</style>\n</head>", 1)
    band = guide_band(name).encode("utf-8")
    return data.replace(b"<main>\n", b"<main>\n" + band, 1) if band else data


def _fetch_guide_img(parts):
    """`console/guide-img/<안내서 이름>/<캡처 이름>.webp` — 그 자리의 정규 파일인 `.webp` 만 연다. 이름은 글자 허용목록을
    지나고(`..`·숨김·빈 이름이 못 온다), 폴더든 파일이든 심링크면 열지 않는다."""
    if len(parts) != 4 or not all(_GUIDE_IMG_PART.match(p) for p in parts[2:]) or not parts[3].endswith(".webp"):
        return None
    root = os.path.join(CONSOLE_DIR, GUIDE_IMG_DIR)
    folder = os.path.join(root, parts[2])
    if os.path.islink(root) or os.path.islink(folder):
        return None
    data = _open_plain(os.path.join(folder, parts[3]))
    return None if data is None else ("file", "image/webp", data)


def _fetch_console(rel, parts, origin=None):
    """관제소 묶음 갈래. 꼴은 `fetch` 와 같고 하나가 더 있다 — md 는 `("page", html)`
    (콘솔 셸에 렌더한 화면)이다.

    묶음 목록은 허브의 카드라 `console`·`console/` 은 허브로 보낸다. Location 은 상수다 —
    입력을 되울리지 않는다(`_loc` 머리말). 끝 슬래시와, 안내서 캡처(`guide-img/…`, 이슈 #1622) 밖의 하위 경로는 없는
    것으로 친다. 안내서 html 은 공통 셸을 입혀 낸다(`_dress_guide`)."""
    if len(parts) == 1:
        return ("redirect", "/docs")
    if rel.endswith("/"):
        return None
    if parts[1] == GUIDE_IMG_DIR:
        return _fetch_guide_img(parts)
    if len(parts) != 2:
        return None
    doc = next((d for d in console_docs() if d["name"] == parts[1]), None)
    if doc is None:
        return None
    # 목록 판정과 여는 순간 사이에 파일이 링크로 바뀌어도 따라가지 않는다.
    data = _open_plain(os.path.join(CONSOLE_DIR, doc["name"]))
    if data is None:
        return None
    if doc["kind"] == "html":
        return ("file", HTML_TYPE, _dress_guide(doc["name"], data))
    return ("page", _render_md(doc, data.decode("utf-8-sig", "replace"), origin))


def _provider():
    """문서 제공자 또는 None(켠 플러그인이 그 자리를 안 채웠다)."""
    return plugin_registry.PROVIDERS.get(PROVIDER)


def fetch(rel, referer=None):
    """상대경로 하나를 읽는다. 돌려주는 꼴 셋(관제소 묶음은 넷 — `_fetch_console`):

    - `("redirect", "<경로>")` — 끝 슬래시가 실제와 안 맞는다(브랜드 쪽 사정은 `esq_docs.fetch`).
    - `("file", content_type, bytes)` — 보낼 파일.
    - `None` — 없거나 규약 밖. 부르는 쪽이 404 를 낸다.

    관제소 묶음이 먼저다. 나머지는 문서 제공자에게 묻고, 제공자가 없으면 None 이다.
    `referer` 는 관제소 md 화면의 돌아가는 줄에만 쓴다(`origin_of` — 화면 표의 이름만 낸다).
    """
    rel = str(rel or "")
    parts = [p for p in rel.split("/") if p]
    if parts and parts[0] == CONSOLE_KEY:
        return _fetch_console(rel, parts, origin_of(referer))
    prov = _provider()
    return None if prov is None else prov.fetch(rel)


def adapt_html(data, ctype, referer=None):
    """서빙 직전 HTML 손질 — 문서 제공자의 손질(다운로드 버튼 걷기)을 먼저 거치고, 복귀 줄과
    화면 마킹 토글을 얹는다. 산출 파일은 건드리지 않는다(응답 스트림에서만). 관제소 묶음 html 도 같은 길이다.

    `referer` 를 주면(콘솔은 관제소 묶음 html 에만 준다) 복귀 줄 맨 앞에 떠나온 화면이 서고(결정 25), 닿은 절의
    칠과 뒤로 가기 동작(`web/docs_back.js`)을 함께 싣는다(결정 26). 브랜드 매뉴얼은 그 둘 없이 종전 줄이다.
    폰 뒤로 단추와 그 스크립트(`stageback.js`)는 둘 다 싣는다(이슈 #20200).

    `<body>` 를 못 찾으면 바는 그냥 안 넣는다 — 주입은 편의이지 계약이 아니다
    (못 넣었다고 문서를 안 보여 줄 이유가 없다)."""
    if not ctype.startswith("text/html"):
        return data
    prov = _provider()
    if prov is not None:
        data = prov.adapt_html(data, ctype)
    if b"<body>" not in data:
        return data
    extra = b""
    bar = _bar()
    if referer is not None:
        bar = _bar(origin_of(referer))
        extra = (_arrive_style() + f"<script>{ui.DOCS_BACK_JS}</script>").encode("utf-8")
    # 뒤로 단추 스크립트(이슈 #20200) — 바가 선 곳이면 늘 싣는다(허브 밖 브랜드 매뉴얼도). WD_BASE 를 먼저 적고, 마킹 묶음보다 앞이다.
    extra += ui.stageback_script().encode("utf-8")
    # 바 뒤에 화면 마킹 묶음(이슈 #1132) — 문서 CSP(console.DOCS_CSP)가 인라인 스크립트와
    # `connect-src 'self'` 를 이미 열어 nonce 가 필요 없다. 응답마다 새로 그린다(토큰·단축키 설정).
    return data.replace(b"<body>", b"<body>" + ui.stageboot_script().encode("utf-8") + bar + extra + ui.mark_float().encode("utf-8"), 1)


# ── 허브 ────────────────────────────────────────────────────────────────

def doc_href(name, anchor=""):
    """관제소 문서(그 절) 주소 — 접두 없는 콘솔 안 경로다. 화면에는 `ui.url()` 로 싣는다. 본문 색인의 문서 행도
    이 주소를 쓴다(이슈 #2203)."""
    return f"/docs/{CONSOLE_KEY}/{urllib.parse.quote(name)}" + ("#" + urllib.parse.quote(anchor) if anchor else "")


def _checked(status, name):
    """(표 칸, 폰 줄) — 안내서 행의 확인 상태 칸(설계 5.4, 결정 1621.2 「두 줄 글자」) — 고친 날 왼쪽에 「확인 MM-DD」와 그 뒤 화면 코드
    변경 수 두 줄. 수는 `bin/docs-status` 가 배포 때 상태 파일에 적은 값이다. 0건은 「그 뒤 변경 없음」이고 「최신」이라고
    쓰지 않는다(확인 뒤 안 바뀐 것이지 맞다고 다시 본 것이 아니다). 셀 수 없었으면(확인 커밋 모름) 「변경 모름」, 확인 기록이
    없으면(상태 파일 없음·팀 설치 길) 빈 칸 — 칸 자리는 남겨 줄이 어긋나지 않게 한다. 폰은 칸을 세우면
    제목 폭이 칸과 사이만큼(84px) 줄어 같은 글을 제목 아래 설명 자리에 한 줄로 둔다(`.dh-lk`, 갈아 보이기는 CSS)."""
    d = (status.get("docs") or {}) if isinstance(status.get("docs"), dict) else {}
    row = d.get(name) if isinstance(d.get(name), dict) else {}
    rv = str(row.get("reviewed") or "")
    day = _day(rv)
    if not day:
        return '<span class="dh-c-k"></span>', ""
    n = row.get("changes")
    if n == 0:
        cnt, tip = "그 뒤 변경 없음", "그 뒤 화면 코드 변경 없음"
    elif isinstance(n, int) and not isinstance(n, bool) and n > 0:
        cnt, tip = f"변경 {n}건", f"그 뒤 화면 코드 변경 {n}건"
    else:
        cnt, tip = "변경 모름", "그 뒤 화면 코드 변경 수를 세지 못했다"
    return (f'<span class="dh-c-k" title="확인 {ui.esc(rv[:10])}, {tip}"><span>확인 {ui.esc(day)}</span>'
            f'<span class="dh-k-n">{cnt}</span></span>', f'<span class="dh-lk">확인 {ui.esc(day)} · {cnt}</span>')


def _doc_row(d, info, guide, status):
    """문서 한 줄(결정 8·33·34·37) — 제목, 한 줄 설명, 파일 이름, 절 수, 고친 날. 안내서는 절 줄이 늘 아래에 선다
    (결정 7, 폰은 「N ∨」 단추). 다른 문서는 거른 절 줄이 들어갈 빈 자리(`data-dh-hits`)를 둔다. 거르기 자료(절 머리·
    주소·윗 절)는 `data-secs` 에 싣는다(허브 거르기는 본문 색인 없이 돈다 — 판단 기록 12절)."""
    secs = info.sections
    name, title = d["name"], d["title"]
    n = len(secs)
    data = json.dumps([[s.heading, s.anchor, s.parent] for s in secs], ensure_ascii=False, separators=(",", ":"))
    mod = _modified(status, name)
    day = _day(mod)
    dtitle = f' title="고친 날 {ui.esc(mod)}"' if day else ""
    tgl = (f'<button class="dh-tgl" type="button" data-dh-tgl aria-expanded="false" title="절 {n}개 펴기·접기"'
           f' aria-label="절 {n}개 펴기·접기">{n}{ui.icon("expand_more")}</button>') if guide and n else ""
    lead = ui.esc(info.lead)
    cell, phone = _checked(status, name) if guide else ("", "")
    line = (f'<div class="dh-line{" has-tgl" if tgl else ""}">'
            f'<a class="dh-row" data-dh-nav href="{ui.url(doc_href(name))}" title="{ui.esc(name)}">'
            f'<span class="dh-main"><span class="dh-t" data-dh-t>{ui.esc(title)}</span>'
            f'<span class="dh-l">{phone}<span class="dh-fn"><span data-dh-f>{ui.esc(name)}</span>'
            f'{" · " if info.lead else ""}</span><span class="dh-lead">{lead}</span></span></span>'
            f'<span class="dh-c-file" data-dh-f>{ui.esc(name)}</span></a>'
            f'<span class="dh-c-n">{n}</span>{tgl}'
            f'{cell}'
            f'<span class="dh-c-d"{dtitle}>{ui.esc(day)}</span></div>')
    if guide and n:
        links = "".join(f'<a href="{ui.url(doc_href(name, s.anchor))}" data-dh-sec>{ui.esc(s.heading)}</a>' for s in secs)
        below = f'<div class="dh-secs-wrap" data-dh-strip><div class="dh-secs">{links}</div></div>'
    else:
        below = '<div data-dh-hits></div>'
    return (f'<div class="dh-doc" data-dh-doc data-name="{ui.esc(name)}" data-title="{ui.esc(title)}"'
            f'{" data-guide" if guide else ""} data-secs="{ui.esc(data)}">{line}{below}</div>')


def _group(g, docs, status):
    """묶음 하나(결정 3·6·29) — 머리(이름·편수·곁글·칸 머리)와 문서 줄. `folded` 묶음은 접이다."""
    guide = g["key"] == GUIDE_KEY
    rows = "".join(_doc_row(d, docsections.doc_info(os.path.join(CONSOLE_DIR, d["name"])), guide, status)
                   for d in docs)
    head = (f'<h2>{ui.esc(g["label"])}</h2><span class="dh-gn" data-dh-gn>{len(docs)}편</span>'
            f'<span class="dh-who">{ui.esc(g["reader"])}</span>'
            + (f'<span class="msr dh-chev" aria-hidden="true">expand_more</span>' if g["folded"] else "")
            + '<span class="dh-ch dh-c-file">파일</span><span class="dh-ch dh-c-n">절</span>'
            + ('<span class="dh-ch dh-c-k">확인</span>' if guide else "")
            + '<span class="dh-ch dh-c-d">고친 날</span>')
    attrs = f'data-dh-grp data-g="{ui.esc(g["key"])}"'
    if g["folded"]:
        return (f'<details class="dh-grp" {attrs}><summary class="dh-gh">{head}</summary>'
                f'<div class="dh-rows">{rows}</div></details>')
    return f'<section class="dh-grp" {attrs}><div class="dh-gh">{head}</div><div class="dh-rows">{rows}</div></section>'


def _console_block(docs, status):
    """관제소 묶음 전체 — 닻 `id="console"` 은 묶음이 아니라 이 감싼 자리에 단다(결정 42: 안내서가 빠진 발행본에도
    산다). 넓으면 두 단(왼쪽 안내서, 오른쪽 나머지 — 결정 29). 폴더를 못 읽으면 지금 문구와 저장소의 docs 폴더로
    잇는 단추 하나(결정 17)."""
    if not docs:
        tree = tree_href()
        err = (f'<div class="dh-empty err" role="alert"><h3>{ui.icon("report_problem")}'
               f'<span><code>{ui.esc(CONSOLE_DIR)}</code> 에서 읽을 관제소 문서가 없다</span></h3>'
               '<p>콘솔과 함께 배포된 사본에 docs/ 가 빠졌다. 매뉴얼 묶음은 따로 읽으므로 위에 그대로 있다.</p>'
               + (f'<p><a class="dh-btn" href="{ui.url(tree)}" data-keep-label="next">{ui.icon("folder_open")}저장소의 docs 폴더 보기(코드 화면)</a></p>'
                  if tree else "") + '</div>')
        return f'<div class="dh-console" id="console" data-dh-console>{err}</div>'
    groups, why = hub_groups(docs)
    note = (f'<div class="dh-note" role="status">{ui.icon("report_problem")}'
            f'<span>{ui.esc(why)} — 묶음 없이 늘어놓았다</span></div>') if why else ""
    left = "".join(_group(g, ds, status) for g, ds in groups if g["key"] == GUIDE_KEY)
    right = "".join(_group(g, ds, status) for g, ds in groups if g["key"] != GUIDE_KEY)
    cols = "".join(f'<div class="dh-col" data-dh-col>{c}</div>' for c in (left, right) if c)
    two = " two" if left and right else ""
    return (f'<div class="dh-console" id="console" data-dh-console>{note}'
            f'<div class="dh-cols{two}" data-dh-cols>{cols}</div></div>')


# 폰 떠 있는 메뉴 「이 화면」 칸(`ui.page(acts=…)`) — 아이콘만인 도구 줄 단추의 글자 이름. 본문의 `[data-pact="dh-body"]` 를 대신 누른다
ACTS = (("body", "본문에서 찾기", "find_in_page", "dh-body"),)


def _body_button(q, cls="dh-body", icon_only=False):
    """「본문에서 찾기」 단추(결정 17·30, 이슈 #2203) — 검색 창의 문서 탭으로 간다. 스크립트(`web/docs_hub.js`)가 있으면
    같은 화면에서 창을 열고 친 말을 글과 주소에 갈아 끼운다. 없으면 페이지 꼴 `/search?tab=doc&q=…` 다.
    도구 줄(세는 줄)의 것은 아이콘만이다(단추 규칙 1-3, 이슈 #20278) — 이름은 `aria-label` 과 툴팁이 들고 친 말은 툴팁 꼬리에 싣는다.
    0건 상자의 것은 빈 자리의 다음 동작이라 늘 아이콘과 글자다(규칙 1-8)."""
    q = str(q or "").strip()
    qs = urllib.parse.urlencode({"tab": "doc", "q": q})
    path = "/search?" + qs
    if icon_only:
        name = f"본문에서 찾기 — 「{q}」" if q else "본문에서 찾기"
        return (f'<a class="{cls}" data-dh-body data-dh-ico data-pact="dh-body" href="{ui.esc(ui.url(path))}" aria-label="본문에서 찾기"{ui.tip(name)}>'
                f'{ui.icon("find_in_page")}</a>')
    label = f"본문에서 「{q}」 찾기" if q else "본문에서 찾기"
    return f'<a class="{cls}" data-keep-label="next" data-dh-body href="{ui.esc(ui.url(path))}">{ui.icon("find_in_page")} <span data-dh-bt>{ui.esc(label)}</span></a>'


def _count_line(docs, status, q=""):
    """찾기 칸 아래 줄(결정 30, 판단 기록 11절) — 편수와 판. 고친 날 기록이 있을 때만 「고친 날 기준 …」을 붙인다. 오른쪽
    끝이 「본문에서 찾기」 단추다. 치는 중의 수는 칸 안 「문서·절 n건」이 말하고 이 줄은 안 바뀐다(이슈 #20007 판 3)."""
    gen = str(status.get("generated") or "")
    when = f" · 고친 날 기준 {gen[5:16]}" if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", gen) else ""
    text = f"관제소 문서 {len(docs)}편 · 콘솔과 함께 배포된 판{when}" if docs else "관제소 문서 0편"
    return ('<div class="dh-sub">'
            f'<span class="dh-meta" data-dh-meta aria-live="polite">{ui.esc(text)}</span>'
            '<span class="dh-hint" data-dh-hint hidden><kbd>Enter</kbd> 고른 줄 열기</span>'
            f'{_body_button(q, icon_only=True)}</div>')


def render_index(q=""):
    """문서 고르기 화면 — 관제소 셸 안에 뜬다(하단 탭·레일이 그대로 붙는다). 맨 위 찾기 칸(치는 대로 거른다, 결정 9·36),
    그 아래 세는 줄, 문서 제공자의 몫(브랜드 목록과 낡음 판정 — 칸 띠로 놓인다, 결정 21·29), 관제소 묶음 순이다.
    관제소 묶음은 제공자 유무·산출 유무와 무관하게 선다. `q` 는 주소의 `?q=`(결정 18) — 칸에 채워 두고 거르기는
    스크립트(`web/docs_hub.js`)가 한다. 이 화면에는 보이는 찾기 칸이 있어 머리 검색 단추의 `/` 표식을 뗀다(결정 31)."""
    prov = _provider()
    brand = "" if prov is None else prov.index_html()
    docs = console_docs()
    nsec = sum(len(docsections.doc_info(os.path.join(CONSOLE_DIR, d["name"])).sections) for d in docs)
    status = load_status()
    q = str(q or "")[:200]
    # 공용 거르기 칸(`ui.filter_box`, 이슈 #20007 판 3) — 지우기·Esc·주소 `q`·칸 안 「문서·절 n건」은 공용 모듈
    # (web/filterbox.js), 화면 엔진(web/docs_hub.js)은 꼬리 `data-dh-q` 로 칸을 찾는다. `/` 는 `data-wd-find`, `f` 는
    # `data-wd-filter` 로 온다.
    bar = ui.filter_box("문서·절 이름", "문서·절", q=q, keys=("f", "/"), attrs="data-dh-q")
    # 머리(`h3`)는 flex·gap 이라 글과 칸을 span 하나로 싼다(따로 놓이면 낫표 안에 빈칸이 보인다). 친 말 뒤 「에」는 받침과
    # 상관없이 붙는다 — 공용 0건 줄(`ui.filter_zero`)과 같은 글꼴이고 단추만 「본문에서 찾기」 그대로다(결정 이력 5).
    zero = ('<div class="dh-empty" data-dh-zero hidden>'
            '<h3><span>「<span data-dh-zq></span>」에 맞는 문서나 절이 없다</span></h3>'
            f'<p>관제소 문서 {len(docs)}편의 제목·파일 이름과 절 머리 {nsec}개에서 찾았다.'
            '<span data-dh-zb hidden> <span data-dh-zbt></span> <span data-dh-zbn></span>건은 벌 이름에만 필터를 건다'
            '(그 안은 벌마다 자체 검색).</span> 본문 속 낱말은 검색 창이 찾는다.</p>'
            f'<p>{_body_button(q, "dh-btn dh-body")}</p></div>')
    brand_html = f'<section class="dh-brand" id="brand" data-dh-brand>{brand}</section>' if brand else ""
    body = (f'<style>{ui.DOCS_CSS}</style><div class="dh" data-dh>{bar}{_count_line(docs, status, q)}'
            f'{brand_html}{_console_block(docs, status)}{zero}</div>'
            f'<script>{ui.FILTERBOX_JS}</script><script>{ui.DOCS_HUB_JS}</script>')
    return ui.page("문서", body, active="/docs", findbox=True, acts=ACTS)

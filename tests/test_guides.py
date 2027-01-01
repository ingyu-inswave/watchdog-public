"""관제소 안내서 그물(이슈 #1621 — #1611 설계 5.2절). 규칙의 정본은 `docs/guide-authoring.md` 이고, 진 시험마다 그 절을 가리킨다.

안내서는 `docs/index.toml` 의 `guide` 묶음 일곱 편이다. 갈래는 아홉이다.

① 화면 이름 — `<code class="ui">` 글자(`data-example` 표시가 없는 것)가 제품 코드의 문자열에 있다.
② 명령 — `<code>` 의 첫 낱말이 `bin/` 의 실행 파일이거나 `watchdog <하위 명령>`·`bin/<이름>` 꼴이면 그 명령이 있고, 함께 적은
   `--옵션` 이 그 도구의 소스에 있다.
③ 화면 덮임 — 플러그인을 싣지 않은 `ui.fold_screens()` 의 화면마다 어느 안내서의 `guide-screens` 에 있거나 장부
   `docs/guide-exclusions.toml` 에 까닭과 함께 있다. 화면이 아닌 경로가 장부나 머리 정보에 남으면 빨강이다.
④ 머리 표 — 독자 길 표가 한 편에 하나, 10행 이하, 첫 `<h2>` 앞이거나 첫 절 안. 표의 `#id` 링크가 살아 있고 `<h2>` 마다 id 가 있다.
⑤ 머리 정보 — `guide-reviewed`(날짜와 커밋)·`guide-watch`·`guide-screens` 세 줄. 커밋이 저장소에 있고, 본문 확인 줄의 첫
   날짜가 확인 표식의 날짜와 같고, 지켜볼 무늬마다 맞는 파일이 하나는 있다.
⑥ 서빙 계약 — 속성 없는 `<body>` 하나, 외부 자원 0(옛 `test_docs_page.py` 의 이슈 조정자 안내 한 편 시험을 여섯 편으로 넓혔다).
⑦ 문체 — `tests/guide_style_probe.py`(EdgeSquare `evolving-docs` 의 `style_probe.py` 사본) guide 프로파일 통과. 원본이 이
   머신에 있으면 사본과 같은지도 본다.
⑧ 공통 셸과 캡처(이슈 #1622) — 안내서 파일에는 `<style>`·시리즈 띠·박힌 그림이 없고 서빙할 때 들어온다. 안내서가 가리키는
   캡처가 모두 있고 적힌 크기가 파일과 같으며, `docs/guide-img/` 에 아무도 안 가리키는 파일이 없다.
⑨ 긴 화면 글(이슈 #20905) — `<code class="ui">` 는 한 줄로 서므로, 폰 폭을 넘길 만큼 긴 글에는 줄을 접는 `data-long` 이 있고
   짧은 이름에는 없다. 표는 모두 가로로 미는 상자 `.tbl` 안에 있다.

안내서가 없는 트리(팀 발행본은 이슈 조정자 안내를 뺀다)에서는 그 편을 건너뛰고, 작업 체크아웃에서 없으면 빨강이다.
제품 글자 대조는 관제소 저장소 안의 코드만 읽는다 — 개인 플러그인을 켰든 껐든 같은 답이다."""
import ast
import functools
import glob
import html
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from helpers import in_work_checkout  # noqa: E402

import docs_page  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(WD, "docs")
RULES = "docs/guide-authoring.md"
LEDGER = os.path.join(DOCS, "guide-exclusions.toml")
PROBE = os.path.join(WD, "tests", "guide_style_probe.py")
PROBE_ORIGIN = (os.environ.get("GUIDE_STYLE_PROBE_SRC")
                or os.path.expanduser("~/git/EdgeSquare/.claude-shared/skills/evolving-docs/references/style_probe.py"))


def _guide_names():
    with open(os.path.join(DOCS, docs_page.INDEX_NAME), "rb") as f:
        groups = tomllib.load(f)["group"]
    return [g for g in groups if g["key"] == "guide"][0]["docs"]


GUIDES = _guide_names()


def _read(name):
    """안내서 글 — 없으면 작업 체크아웃에서는 빨강, 밖(발행본)에서는 건너뛴다."""
    path = os.path.join(DOCS, name)
    if not os.path.exists(path):
        if in_work_checkout():
            pytest.fail(f"작업 체크아웃인데 안내서 {name} 이 없다 — 옮겼으면 docs/index.toml 도 함께 고쳐라", pytrace=False)
        pytest.skip(f"안내서가 없는 트리(발행본은 이 파일을 뺀다): {name}")
    with open(path, encoding="utf-8") as f:
        return f.read()


def _text(fragment):
    """태그를 걷고 엔터티를 푼 글."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


# ── ① 화면 이름 ───────────────────────────────────────────────────────────

# js 의 문자열(그대로 둔다)과 주석(걷는다) — 문자열을 먼저 먹어 URL 속 `//` 가 주석으로 안 읽힌다
_JS_TOKEN = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""", re.S)
_SKIP_DIRS = {"__pycache__", "tests", "evidence", "docs", "specs", "plans", "node_modules", "vendor"}
_UI = re.compile(r'<code class="ui"([^>]*)>(.*?)</code>', re.S)


def _py_strings(path):
    """docstring 을 뺀 문자열 상수(f-string 조각 포함) — `test_terminal_names._strings` 와 같은 방식."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def js_without_comments(src):
    """주석을 걷은 js — 주석은 옛 이름을 말할 수 있어 이름 바뀜을 가린다."""
    return _JS_TOKEN.sub(lambda m: m.group(1) or " ", src)


@functools.lru_cache(maxsize=None)
def product_text():
    """제품 글자 한 덩어리 — 관제소 트리의 `.py` 문자열 상수(`plugins/` 포함)와 `web/` 의 js(주석 빼고). 개인 플러그인은 저장소 밖이라 읽지 않는다."""
    parts = []
    for dirpath, dirnames, filenames in os.walk(WD):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for f in sorted(filenames):
            p = os.path.join(dirpath, f)
            if f.endswith(".py"):
                parts += _py_strings(p)
            elif f.endswith(".js") and os.path.basename(dirpath) == "web":
                with open(p, encoding="utf-8") as fh:
                    parts.append(js_without_comments(fh.read()))
    return "\n".join(parts)


def ui_names(text, *, examples=False):
    """`<code class="ui">` 글자 목록. 기본은 `data-example` 표시가 없는 것만, `examples=True` 면 표시한 것만."""
    return [_text(m.group(2)) for m in _UI.finditer(text) if ("data-example" in m.group(1)) == examples]


def missing_names(text, product):
    return sorted({t for t in ui_names(text) if t not in product})


@pytest.mark.parametrize("name", GUIDES)
def test_ui_names_are_product_strings(name):
    """작업 체크아웃에서만 잰다 — 발행본은 프로젝트 플러그인을 빼서, 거기에만 있는 글자(4편 「구버전 서빙」)가 없다."""
    if not in_work_checkout():
        pytest.skip("발행본은 프로젝트 플러그인 코드를 뺀다 — 같은 커밋을 작업 체크아웃에서 쟀다")
    miss = missing_names(_read(name), product_text())
    assert miss == [], (f"{name}: 제품 코드에 없는 화면 이름 {miss} — 제품이 이름을 바꿨으면 안내서 낱말을 바꾸고, 예시 값이나 "
                        f"조합 글자면 data-example 을 단다({RULES} 「표기」)")


def test_js_comments_are_not_product_strings():
    src = "a = 'https://x/y 남는다'; // 줄 주석\n/* 묶음\n주석 */ b = `틀 // 남는다`;"
    out = js_without_comments(src)
    assert "https://x/y 남는다" in out and "틀 // 남는다" in out and "주석" not in out


def test_missing_names_reads_marks_and_entities():
    text = ('<code class="ui">있는 이름</code> <code class="ui">없는 이름</code> '
            '<code class="ui" data-example>큐 784</code> <code class="ui">A &amp; <b>B</b></code>')
    assert missing_names(text, "있는 이름\nA & B") == ["없는 이름"]
    assert ui_names(text, examples=True) == ["큐 784"]


# ── ⑨ 긴 화면 글 ──────────────────────────────────────────────────────────

# 폭 360 폰에서 번호 단계 안의 칸은 286px 이고 `code.ui` 의 안쪽 여백과 테두리가 14px 이다. 글자 크기 14.4px 로 나누면 한글 18자다.
LONG_UI = 18


def ui_width(text):
    """한글 한 자를 1 로 친 어림 폭. 글꼴이 기기마다 달라 영문과 숫자, 기호는 0.6, 빈칸은 0.3 으로 넉넉히 친다."""
    return sum(1 if ord(c) >= 0x1100 else 0.3 if c == " " else 0.6 for c in text)


def long_ui_errors(text):
    out = []
    for m in _UI.finditer(text):
        name, marked = _text(m.group(2)), "data-long" in m.group(1)
        if (ui_width(name) > LONG_UI) != marked:
            out.append(f"{'짧은 이름에 data-long 이 있다' if marked else 'data-long 이 없다'}: {name}")
    return out


@pytest.mark.parametrize("name", GUIDES)
def test_long_ui_text_folds(name):
    errs = long_ui_errors(_read(name))
    assert errs == [], (f"{name}: {errs} — 한 줄로 선 긴 글은 폰에서 쪽을 옆으로 민다. 긴 글에만 data-long 을 단다"
                        f"({RULES} 「표기」)")


def test_long_ui_errors_goes_red_on_each_kind():
    long = "한눈 알림에 PC 를 보이는 폰이 없어 지금은 넘을 때마다 울린다"
    assert long_ui_errors(f'<code class="ui">{long}</code>') == [f"data-long 이 없다: {long}"]
    assert long_ui_errors(f'<code class="ui" data-example data-long>{long}</code> <code class="ui">저장</code>') == []
    assert long_ui_errors('<code class="ui" data-long>저장</code>') == ["짧은 이름에 data-long 이 있다: 저장"]


def test_long_ui_mark_is_what_the_stylesheet_folds():
    """표시만 있고 꾸밈이 없으면 그대로 넘친다 — 보통 이름은 한 덩이, 표시한 글만 폰 폭에서 접힌다."""
    with open(os.path.join(DOCS, docs_page.GUIDE_CSS_NAME), encoding="utf-8") as f:
        css = f.read()
    assert re.search(r"code\.ui\{[^}]*white-space:nowrap", css)
    assert re.search(r"@media \(max-width:640px\)\{code\.ui\[data-long\]\{white-space:normal\}\}", css)


_TABLE = re.compile(r'(<div class="tbl">\s*)?<table\b')


def bare_tables(text):
    """가로로 미는 상자 없이 선 표의 줄 번호."""
    return [text[:m.start()].count("\n") + 1 for m in _TABLE.finditer(text) if not m.group(1)]


@pytest.mark.parametrize("name", GUIDES)
def test_tables_scroll_in_their_own_box(name):
    assert bare_tables(_read(name)) == [], (f"{name}: 표를 <div class=\"tbl\"> 로 감싼다 — 맨 표는 폰에서 쪽을 옆으로 민다"
                                            f"({RULES} 「절의 꼴」)")


def test_bare_tables_goes_red():
    assert bare_tables('<div class="tbl"><table class="paths"></table></div>\n<table><tr></tr></table>') == [2]


# ── ② 명령 ────────────────────────────────────────────────────────────────

_CODE = re.compile(r'<code(?![^>]*class="ui")[^>]*>(.*?)</code>', re.S)
_OPT = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
_WATCHDOG_OWN = ("url", "tree", "help")                         # bin/watchdog 이 스스로 답한다
_DIFF_REPORT = ("proof", "capture", "serve", "diff-report")     # 관제소 트리 diff-report/ 의 같은 이름


_TOOL_NAME = re.compile(r"[a-z]+(?:-[a-z]+)+")                  # 이름만 적은 명령의 꼴(`issue-new`)
_ELSEWHERE = {"req-compare"}                                    # bin/ 밖의 명령(EdgeSquare 플러그인의 bin/)


def _bins(wd):
    d = os.path.join(wd, "bin")
    return {n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n)) and os.access(os.path.join(d, n), os.X_OK)}


def command_of(code, bins):
    """`<code>` 글 하나가 부르는 명령 이름 — 명령이 아니면 None. 첫 낱말이 명령 꼴(`issue-new`)이면 `bin/` 에 없어도 명령으로
    본다(이름이 바뀌거나 없어진 명령이 조용히 지나가지 않게). `watchdog` 만 적었거나 자리표시자(`<명령>`)면 `watchdog`."""
    words = code.split()
    if not words:
        return None
    first = words[0]
    if first == "watchdog":
        sub = words[1] if len(words) > 1 else ""
        return sub if sub and not sub.startswith("<") else "watchdog"
    if first.startswith("bin/"):
        return first[len("bin/"):].rstrip("/") or None
    return first if first in bins or (_TOOL_NAME.fullmatch(first) and first not in _ELSEWHERE) else None


def _tool_source(wd, name):
    if name in _WATCHDOG_OWN:
        name = "watchdog"
    for p in ((os.path.join(wd, "diff-report", name),) if name in _DIFF_REPORT else ()) + (os.path.join(wd, "bin", name),):
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read()
    return None


def command_errors(text, wd):
    bins, bad = _bins(wd), []
    for m in _CODE.finditer(text):
        code = _text(m.group(1))
        name = command_of(code, bins)
        if name is None:
            continue
        src = _tool_source(wd, name)
        if src is None:
            bad.append(f"없는 명령 {name}: {code[:80]}")
            continue
        bad += [f"{name} 의 소스에 없는 옵션 {o}: {code[:80]}" for o in _OPT.findall(code)
                if not re.search(re.escape(o) + r"(?![\w-])", src)]       # `--no` 가 `--now` 안에서 맞지 않게
    return bad


@pytest.mark.parametrize("name", GUIDES)
def test_commands_exist_with_their_options(name):
    bad = command_errors(_read(name), WD)
    assert bad == [], f"{name}: {bad} — 명령 이름과 옵션은 지금 bin/ 의 것으로 적는다({RULES} 「표기」)"


def test_command_check_goes_red_on_each_kind(tmp_path):
    (tmp_path / "bin").mkdir()
    tool = tmp_path / "bin" / "issue-new"
    tool.write_text("#!/bin/sh\n# --size --now\n", encoding="utf-8")
    tool.chmod(0o755)
    (tmp_path / "bin" / "watchdog").write_text("#!/bin/sh\n", encoding="utf-8")
    (tmp_path / "bin" / "watchdog").chmod(0o755)
    ok = "<code>issue-new --now</code> <code>watchdog issue-new --size M</code> <code>watchdog url</code> <code>watchdog &lt;명령&gt;</code>"
    assert command_errors(ok, str(tmp_path)) == []
    bad = command_errors("<code>issue-new --gone</code> <code>watchdog nope</code> <code>bin/nada</code>", str(tmp_path))
    assert [b.split(":")[0] for b in bad] == ["issue-new 의 소스에 없는 옵션 --gone", "없는 명령 nope", "없는 명령 nada"]
    assert command_errors("<code>issue-gone 12</code> <code>req-compare a</code>", str(tmp_path)) == ["없는 명령 issue-gone: issue-gone 12"]
    assert command_errors('<code class="ui">issue-new --gone</code> <code>ls --gone</code>', str(tmp_path)) == []
    assert command_errors("<code>issue-new --no</code>", str(tmp_path))[0].startswith("issue-new 의 소스에 없는 옵션 --no:")


# ── ③ 화면 덮임 ───────────────────────────────────────────────────────────

_CORE = r'''
import json, ui
print("@@CORE@@" + json.dumps(sorted({p for p, *_ in ui.fold_screens()})))
'''


@pytest.fixture(scope="module")
def core_screens(tmp_path_factory):
    """플러그인을 싣지 않은 자식 프로세스의 `ui.fold_screens()` 경로 — 이 프로세스가 무슨 플러그인을 실었든 같은 답이다
    (`test_personal_menu_golden.py` 와 같은 꼴)."""
    tmp = tmp_path_factory.mktemp("guide-core-screens")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp), WATCHDOG_SITE=str(tmp / "site.toml"), WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS="",
               WATCHDOG_TRACKER_DB=str(tmp / "t.db"))
    p = subprocess.run([sys.executable, "-c", _CORE], cwd=WD, env=env, capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("@@CORE@@")][-1]
    return json.loads(line[len("@@CORE@@"):])


def _ledger(path=LEDGER):
    with open(path, "rb") as f:
        return tomllib.load(f).get("screens", {})


def coverage_errors(core, screens_by_guide, ledger):
    """빨강 사유 목록 — 비면 통과. `screens_by_guide` 는 {안내서: [경로]}, `ledger` 는 {경로: 까닭}."""
    core, bad = set(core), []
    covered = {p for ps in screens_by_guide.values() for p in ps}
    for g, ps in sorted(screens_by_guide.items()):
        bad += [f"{g} 의 guide-screens 에 화면이 아닌 경로: {p}" for p in ps if p not in core]
    for p, why in sorted(ledger.items()):
        if p not in core:
            bad.append(f"장부에 화면이 아닌 경로: {p}")
        if not str(why).strip():
            bad.append(f"장부의 까닭이 비었다: {p}")
        if p in covered:
            bad.append(f"장부에 있는데 안내서가 다룬다: {p}")
    bad += [f"안내서에도 장부에도 없는 화면: {p}" for p in sorted(core - covered - set(ledger))]
    return bad


def test_every_core_screen_is_in_a_guide_or_the_ledger(core_screens):
    texts = {}
    for name in GUIDES:
        if not os.path.exists(os.path.join(DOCS, name)) and not in_work_checkout():
            pytest.skip(f"안내서가 빠진 트리라 덮임을 잴 수 없다: {name}")
        texts[name] = _read(name)
    bad = coverage_errors(core_screens, {n: meta(t).get("guide-screens", "").split() for n, t in texts.items()}, _ledger())
    assert bad == [], f"{bad} — 새 화면은 안내서의 guide-screens 에 싣거나 docs/guide-exclusions.toml 에 까닭을 적는다({RULES} 「화면 덮임 장부」)"


def test_core_screens_ignore_plugins(core_screens):
    """핵심 화면은 플러그인 몫을 빼고 잰다 — 플러그인 메뉴 경로가 섞이면 켠 플러그인에 따라 답이 갈린다."""
    assert "/issues" in core_screens and "/settings" in core_screens
    assert not {"/assist", "/meetings", "/gitbench", "/today"} & set(core_screens)


def test_coverage_errors_goes_red_on_each_kind():
    core = ["/a", "/b", "/c", "/d"]
    assert coverage_errors(core, {"g.html": ["/a", "/b"]}, {"/c": "안내서 없음", "/d": "까닭"}) == []
    bad = coverage_errors(core, {"g.html": ["/a", "/gone"]}, {"/b": " ", "/a": "까닭", "/old": "까닭"})
    assert bad == ["g.html 의 guide-screens 에 화면이 아닌 경로: /gone", "장부에 있는데 안내서가 다룬다: /a",
                   "장부의 까닭이 비었다: /b", "장부에 화면이 아닌 경로: /old",
                   "안내서에도 장부에도 없는 화면: /c", "안내서에도 장부에도 없는 화면: /d"]


# ── ④ 머리 표 ─────────────────────────────────────────────────────────────

def head_table_errors(text):
    bad = []
    tables = [m for m in re.finditer(r'<table class="paths">(.*?)</table>', text, re.S)]
    if len(tables) != 1:
        return [f"독자 길 표(table.paths)가 {len(tables)}개다"]
    t = tables[0]
    rows = re.findall(r"<tr>", t.group(1).split("<tbody>", 1)[-1])
    if not 1 <= len(rows) <= 10:
        bad.append(f"독자 길 표의 행이 {len(rows)}개다(1~10)")
    h2 = [m.start() for m in re.finditer(r"<h2\b", text)]
    if h2 and not (t.start() < h2[0] or (len(h2) == 1 or t.start() < h2[1])):
        bad.append("독자 길 표가 첫 <h2> 앞에도 첫 절 안에도 없다")
    ids = set(re.findall(r'\bid="([^"]+)"', text))
    bad += [f"독자 길 표의 링크 #{a} 가 가리키는 id 가 없다" for a in re.findall(r'href="#([^"]+)"', t.group(1)) if a not in ids]
    bad += [f"id 없는 <h2>: {_text(h)[:40]}" for h in re.findall(r"<h2(?![^>]*\bid=)[^>]*>(.*?)</h2>", text, re.S)]
    return bad


@pytest.mark.parametrize("name", GUIDES)
def test_head_table(name):
    bad = head_table_errors(_read(name))
    assert bad == [], f"{name}: {bad} ({RULES} 「독자와 편 나누기」)"


def test_head_table_errors_goes_red_on_each_kind():
    good = ('<p>머리</p><table class="paths"><tbody><tr><td><a href="#a">가</a></td></tr></tbody></table>'
            '<h2 id="a">가</h2><h2 id="b">나</h2>')
    assert head_table_errors(good) == []
    inside_first = '<h2 id="a">가</h2>' + good.split("<h2")[0] + '<h2 id="b">나</h2>'
    assert head_table_errors(inside_first) == []
    late = '<h2 id="a">가</h2><h2 id="b">나</h2>' + good.split("<h2")[0]
    assert head_table_errors(late) == ["독자 길 표가 첫 <h2> 앞에도 첫 절 안에도 없다"]
    assert head_table_errors(good.replace("#a", "#z")) == ["독자 길 표의 링크 #z 가 가리키는 id 가 없다"]
    assert head_table_errors(good.replace('<h2 id="b">', "<h2>")) == ["id 없는 <h2>: 나"]
    many = good.replace("<tbody>", "<tbody>" + "<tr><td>x</td></tr>" * 10)
    assert head_table_errors(many) == ["독자 길 표의 행이 11개다(1~10)"]
    assert head_table_errors(good + good) == ["독자 길 표(table.paths)가 2개다"]


# ── ⑤ 머리 정보 ───────────────────────────────────────────────────────────

_META = re.compile(r'<meta name="(guide-[a-z]+)" content="([^"]*)">')
_REVIEWED = re.compile(r"^(\d{4}-\d{2}-\d{2}) ([0-9a-f]{8,40})$")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def meta(text):
    """`<head>` 의 guide-* 세 줄 {이름: 값}. 같은 이름이 둘이면 값 목록을 남겨 시험이 잡게 한다."""
    head = text.split("</head>", 1)[0]
    out = {}
    for k, v in _META.findall(head):
        out[k] = v if k not in out else [out[k], v] if isinstance(out[k], str) else out[k] + [v]
    return out


def confirm_line(text):
    """본문 머리의 확인 줄 — 「…화면…확인했…」나 「…확인하며 썼…」 문단 가운데 첫째의 글."""
    body = text.split("<body", 1)[-1]
    for m in re.finditer(r"<p\b[^>]*>(.*?)</p>", body, re.S):
        t = _text(m.group(1))
        if "화면" in t and ("확인했" in t or "확인하며 썼" in t):
            return t
    return None


def meta_errors(text, wd, *, check_commit=True):
    m, bad = meta(text), []
    for k in ("guide-reviewed", "guide-watch", "guide-screens"):
        if not isinstance(m.get(k), str) or not m[k].strip():
            bad.append(f"<head> 의 {k} 가 하나가 아니거나 비었다")
    if bad:
        return bad
    r = _REVIEWED.match(m["guide-reviewed"])
    if not r:
        return [f"guide-reviewed 꼴이 「YYYY-MM-DD <커밋>」이 아니다: {m['guide-reviewed']}"]
    day, sha = r.groups()
    if check_commit:
        p = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=wd, capture_output=True, timeout=30)
        if p.returncode != 0:
            bad.append(f"guide-reviewed 의 커밋 {sha} 이 저장소에 없다")
    line = confirm_line(text)
    first = _DATE.search(line or "")
    if not first:
        bad.append("본문에 「…화면으로 확인했…」 확인 줄이 없다")
    elif first.group(0) != day:
        bad.append(f"본문 확인 줄의 첫 날짜 {first.group(0)} 와 guide-reviewed 의 날짜 {day} 가 다르다")
    bad += [f"guide-watch 무늬에 맞는 파일이 없다: {pat}" for pat in m["guide-watch"].split()
            if not glob.glob(os.path.join(wd, pat))]
    bad += [f"guide-screens 의 경로 꼴이 아니다: {p}" for p in m["guide-screens"].split() if not re.fullmatch(r"/[a-z0-9/_-]*", p)]
    return bad


@pytest.mark.parametrize("name", GUIDES)
def test_head_meta(name):
    bad = meta_errors(_read(name), WD, check_commit=in_work_checkout())
    assert bad == [], (f"{name}: {bad} — guide-reviewed 는 편 전체를 화면과 다시 맞춰 본 날에만 옮기고, 본문 확인 줄의 첫 날짜와 같게 "
                       f"둔다({RULES} 「머리 정보」)")


def test_meta_errors_goes_red_on_each_kind(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    head = ('<head><meta name="guide-reviewed" content="2026-12-07 0123abcd">'
            '<meta name="guide-watch" content="a.py">'
            '<meta name="guide-screens" content="/merge"></head><body>')
    body = "<p>2026-12-07 화면으로 확인했고, 절은 2026-12-09 화면으로 다시 확인했습니다.</p></body>"
    assert meta_errors(head + body, str(tmp_path), check_commit=False) == []
    assert meta_errors(head + body.replace("2026-12-07", "2026-12-08"), str(tmp_path), check_commit=False) == [
        "본문 확인 줄의 첫 날짜 2026-12-08 와 guide-reviewed 의 날짜 2026-12-07 가 다르다"]
    assert meta_errors(head.replace("a.py", "a.py gone*.py") + body, str(tmp_path), check_commit=False) == [
        "guide-watch 무늬에 맞는 파일이 없다: gone*.py"]
    assert meta_errors(head.replace("0123abcd", "zz") + body, str(tmp_path), check_commit=False)[0].startswith(
        "guide-reviewed 꼴이")
    assert meta_errors(head.replace('<meta name="guide-screens" content="/merge">', "") + body, str(tmp_path),
                       check_commit=False) == ["<head> 의 guide-screens 가 하나가 아니거나 비었다"]
    assert meta_errors(head + "<p>확인 줄 없음</p>", str(tmp_path), check_commit=False) == [
        "본문에 「…화면으로 확인했…」 확인 줄이 없다"]
    # 확인하며 썼다 꼴(1편과 이슈 조정자 안내)도 읽는다
    wrote = "<p>2026-12-07 의 화면(main 커밋 <code>x</code>)에 맞춰 확인하며 썼습니다.</p>"
    assert meta_errors(head + wrote, str(tmp_path), check_commit=False) == []


# ── ⑥ 서빙 계약 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", GUIDES)
def test_guide_keeps_the_console_contract(name):
    """저장소의 안내 HTML 이 관제소와 맺은 계약 — 속성 없는 `<body>` 라야 복귀 줄이 붙고
    (`adapt_html` 은 정확히 그 꼴을 찾는다, 못 찾으면 조용히 안 붙인다), 문서 CSP 가 외부
    리소스를 막으니 외부 스크립트·스타일·글꼴·이미지를 싣지 않는다."""
    text = _read(name)
    data = text.encode("utf-8")
    assert docs_page._bar() in docs_page.adapt_html(data, docs_page.HTML_TYPE), f"{name} ({RULES} 「시험」)"
    assert text.count("<body") == 1 and "<body>" in text, f"{name}: 속성 없는 <body> 하나 ({RULES} 「시험」)"
    assert not re.search(r"<(script|link|img|iframe|source|video|audio)\b[^>]*"
                         r"\b(src|href)\s*=\s*[\"']?(https?:)?//", text, re.I), f"{name}: 외부 자원 ({RULES} 「시험」)"
    assert "@import" not in text and not re.search(r"url\(\s*[\"']?(https?:)?//", text), f"{name}: 외부 자원 ({RULES} 「시험」)"


# ── ⑦ 문체 ────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=None)
def _probe():
    spec = importlib.util.spec_from_file_location("guide_style_probe", PROBE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", GUIDES)
def test_guide_style(name):
    _read(name)
    found = _probe().measure(os.path.join(DOCS, name))["findings"]
    assert found == [], f"{name}: {found} — 낱말을 바꿔 문장 안에서 고친다({RULES} 「문체」)"


def test_style_probe_copy_matches_origin():
    """사본은 EdgeSquare `evolving-docs` 의 원본과 같은 바이트다. 원본이 없는 머신(발행본, 등록 PC)에서는 건너뛴다.
    원본이 바뀌었으면 사본을 다시 떠서 안내서 여섯 편을 다시 잰다."""
    if not os.path.isfile(PROBE_ORIGIN):
        pytest.skip(f"style_probe 원본이 이 머신에 없다: {PROBE_ORIGIN}")
    with open(PROBE, "rb") as a, open(PROBE_ORIGIN, "rb") as b:
        assert a.read() == b.read(), f"tests/guide_style_probe.py 가 원본과 다르다 — 다시 복사한다({RULES} 「문체」)"


def test_style_probe_catches_a_middot(tmp_path):
    p = tmp_path / "g.html"
    p.write_text("<article><p>사진·카메라를 붙입니다. <code>a·b</code></p></article>", encoding="utf-8")
    assert [f for f in _probe().measure(str(p))["findings"] if f.startswith("가운뎃점(·) 1개")]


# ── ⑧ 공통 셸과 캡처 파일 ──────────────────────────────────────────────────

IMG_DIR = os.path.join(DOCS, docs_page.GUIDE_IMG_DIR)
_IMG = re.compile(r"<img\b[^>]*>")


def webp_size(data):
    """webp 의 (폭, 높이) — 손실(VP8)·무손실(VP8L)·확장(VP8X) 머리만 읽는다. webp 가 아니면 None."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    kind = data[12:16]
    if kind == b"VP8 ":
        return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    if kind == b"VP8L":
        n = int.from_bytes(data[21:25], "little")
        return (n & 0x3FFF) + 1, (n >> 14 & 0x3FFF) + 1
    if kind == b"VP8X":
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return None


def capture_errors(name, text, img_dir):
    """안내서 한 편의 캡처가 어긋난 자리 — 자기 폴더의 `.webp` 를 가리키고, 파일이 있고, 적힌 크기가 파일과 같아야 한다."""
    own, bad = f"guide-img/{name[:-len('.html')]}/", []
    for tag in _IMG.findall(text):
        at = dict(re.findall(r'\b(src|width|height)="([^"]*)"', tag))
        src = at.get("src", "")
        if not src.startswith(own) or "/" in src[len(own):] or not src.endswith(".webp"):
            bad.append(f"자기 폴더({own})의 webp 가 아닌 그림: {src[:60]}")
            continue
        path = os.path.join(img_dir, *src.split("/")[1:])
        if not os.path.isfile(path) or os.path.islink(path):
            bad.append(f"없는 캡처: {src}")
            continue
        with open(path, "rb") as f:
            size = webp_size(f.read(40))
        if size is None or (at.get("width"), at.get("height")) != tuple(map(str, size)):
            bad.append(f"크기가 파일과 다르다: {src} 적힌 {at.get('width')}x{at.get('height')} 실제 {size}")
    return bad


def orphan_captures(texts, img_dir):
    """`guide-img/` 에 있는데 어느 안내서도 안 가리키는 파일 — `texts` 는 안내서 글 목록."""
    used = {s for t in texts for s in re.findall(r'src="guide-img/([^"]+)"', t)}
    have = {os.path.relpath(os.path.join(d, f), img_dir).replace(os.sep, "/") for d, _ds, fs in os.walk(img_dir) for f in fs}
    return sorted(have - used)


@pytest.mark.parametrize("name", GUIDES)
def test_guide_captures_exist(name):
    bad = capture_errors(name, _read(name), IMG_DIR)
    assert bad == [], f"{name}: {bad} ({RULES} 「캡처」)"


def test_no_orphan_captures():
    texts = []
    for name in GUIDES:
        path = os.path.join(DOCS, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
    orphans = orphan_captures(texts, IMG_DIR)
    assert orphans == [], f"아무 안내서도 안 가리키는 캡처 {orphans} — 안내서에서 뺐으면 파일도 지운다({RULES} 「캡처」)"


@pytest.mark.parametrize("name", GUIDES)
def test_guide_file_leaves_the_shell_to_serving(name):
    """공통 CSS·시리즈 띠·캡처는 파일에 적지 않는다 — 적으면 편마다 다시 갈린다. 넣을 자리(`</head>`, 줄바꿈이 따르는
    `<main>`)가 하나씩 있고, 내는 글에는 둘 다 들어 있다."""
    text = _read(name)
    assert "<style" not in text and 'class="series"' not in text and "data:" not in text, f"{name} ({RULES} 「공통 셸」)"
    assert text.count("</head>") == 1 and text.count("<main>\n") == 1, f"{name}: </head> 와 <main> 이 하나씩 ({RULES} 「공통 셸」)"
    _kind, _type, data = docs_page.fetch(f"console/{name}")
    served = data.decode("utf-8")
    with open(os.path.join(DOCS, docs_page.GUIDE_CSS_NAME), encoding="utf-8") as f:
        assert served.count("<style>") == 1 and f.read() in served
    band = re.search(r'<main>\n<nav class="series"[^>]*>\n(.*?)\n</nav>', served, re.S).group(1)
    here = [g for g in GUIDES if os.path.exists(os.path.join(DOCS, g))]
    assert band.count("<b>") == 1 and re.findall(r'href="/docs/console/([^"]+)"', band) == [g for g in here if g != name]


def test_unpublished_guide_takes_its_captures_along():
    """발행에서 빠지는 안내서는 캡처 폴더도 빠지고, 실리는 안내서는 캡처도 실린다 — 파일로 떼면서 생긴 새 구멍이다."""
    import pubgate
    for name in GUIDES:
        folder = f"docs/guide-img/{name[:-len('.html')]}/"
        assert (f"docs/{name}" in pubgate.PUBLISH_EXCLUDE) == (folder in pubgate.PUBLISH_EXCLUDE), name
    assert "docs/guide-img/" not in pubgate.PUBLISH_EXCLUDE


def test_capture_checks_go_red_on_each_kind(tmp_path):
    d = tmp_path / "g"
    d.mkdir()
    head = b"RIFF\0\0\0\0WEBPVP8X" + bytes(8) + (99).to_bytes(3, "little") + (49).to_bytes(3, "little")
    (d / "a-1.webp").write_bytes(head)
    (d / "old-1.webp").write_bytes(head)
    ok = '<img alt="x" src="guide-img/g/a-1.webp" width="100" height="50">'
    assert capture_errors("g.html", ok, str(tmp_path)) == []
    assert capture_errors("g.html", ok.replace("a-1", "gone"), str(tmp_path)) == ["없는 캡처: guide-img/g/gone.webp"]
    assert capture_errors("g.html", ok.replace('"100"', '"90"'), str(tmp_path))[0].startswith("크기가 파일과 다르다")
    assert capture_errors("h.html", ok, str(tmp_path))[0].startswith("자기 폴더")
    assert capture_errors("g.html", '<img src="data:image/webp;base64,AA">', str(tmp_path))[0].startswith("자기 폴더")
    assert orphan_captures([ok], str(tmp_path)) == ["g/old-1.webp"]

"""글자 크기 곱 토큰 `--uz` 의 그물(이슈 #20317 판 2 작업 2, 시안 `specs/2026-12-11-global-view-mockups/decisions.md` 19·20·23절).

보기 설정의 글자 크기는 뿌리 `<html>` 의 `--uz`(고른 px ÷ 14)로 모든 화면에 건다. 본문 글자·줄 높이는
`calc(Npx * var(--uz, 1))` 로 따르고, 틀(레일·머리 줄·하단 탭·판·시트·토스트·툴팁·뜬 메뉴·대화 면 머리와 작성 줄)은
`web/shell.css` 의 「틀은 `--uz:1`」 블록이 되돌린다. 여기서 재는 것:

- 옮기지 않은 `font-size:Npx`·`line-height:Npx`·`font:` 단축의 px 가 허용 목록(까닭을 단 자리) 밖에 0 이다
- 틀 블록이 19절 자리의 뿌리 선택자를 들고, 부모 글자를 물려받는 뿌리는 제 px 를 함께 적는다(23절)
- 이미 배율을 받는 식(`--fz`·`--zk`)에 `--uz` 를 또 곱하지 않는다(곱은 한 번)

훑는 함수(`raw_sizes`)는 (이름, 글) 목록을 받는다 — 작업 3 이 Python 이 내는 CSS 문자열(`py_css_sources`, 인라인
`style="…"` 포함)과 플러그인 CSS(`PLUGIN_CSS`), JS 의 인라인 스타일 글(`js_raw_sizes`)을 같은 그물에 넣었다(21절 범위).

훑지 않는 곳(판단 22·21절) — `server/`(팀 서버, 콘솔 모듈을 안 쓴다), `diff-report/`(결과 리포트 생성기), `tests/`·`specs/`·
`evidence/`(시험과 시안). 코어 안 독립 문서(`permask`·`showroute`·`preview`·`codeview._pending_preview`)는 훑되 px 가 있는 것만
허용 목록에 둔다(`preview.py`·`_pending_preview` 는 px 글자가 없다) — 그 넷은 `--uz` 를 쓰지도 않는다(`test_standalone_docs_stay_off_uz`)."""
import ast
import functools
import glob
import os
import re

from pubgate import PROJECT_PLUGINS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _not_project(p):
    """프로젝트 플러그인은 관제소 레포 밖으로 따로 발행된다 — 코어 그물은 그 파일을 훑지도 이름 대지도 않는다(test_layer_boundary)."""
    rel = os.path.relpath(p, ROOT).split(os.sep)
    return not (len(rel) > 1 and rel[0] == "plugins" and rel[1] in PROJECT_PLUGINS)


CORE_CSS = sorted(glob.glob(os.path.join(ROOT, "web", "*.css")))
PLUGIN_CSS = sorted(filter(_not_project, glob.glob(os.path.join(ROOT, "plugins", "*", "web", "*.css"))))
PY_FILES = sorted(glob.glob(os.path.join(ROOT, "*.py"))) + sorted(
    p for p in glob.glob(os.path.join(ROOT, "plugins", "**", "*.py"), recursive=True)
    if os.sep + "tests" + os.sep not in p and "__pycache__" not in p and _not_project(p))
JS_FILES = sorted(glob.glob(os.path.join(ROOT, "web", "*.js"))) + sorted(
    filter(_not_project, glob.glob(os.path.join(ROOT, "plugins", "*", "web", "*.js"))))

NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"   # `.66rem` 처럼 앞 0 을 뺀 값도 센다
# 속성 이름 앞이 글자·`-` 가 아니어야 한다 — 커스텀 속성(`--fs-body:14px`)과 접두 속성은 따로 손으로 가른다
RAW_PROP = re.compile(r"(?<![-\w])(font-size|line-height)\s*:\s*(" + NUM + r")(?:px|rem)(?=\s*(?:!important)?\s*(?:;|$))")
FONT = re.compile(r"(?<![-\w])font\s*:\s*([^;]*)")
PX = re.compile(r"(?<![-\w.(])(" + NUM + r")(?:px|rem)\b")   # rem 은 뿌리 글자(16px)를 따라 `--uz` 를 비켜 간다
UZ_FORM = re.compile(r"calc\(" + NUM + r"px \* var\(--uz, 1\)\)")
UZR_FORM = re.compile(r"calc\(" + NUM + r"px \* var\(--uzr, 1\)\)")   # 쪽 제목 하한(작업 4, 판단 34) — 틀 안에서 실제 배율

# 남겨 둔 자리 — (파일 이름, 선택자) 또는 (파일 이름, "*") → 까닭. 갈래는 셋이다: 틀(되돌린 자리와 같은 몫)·SVG(19절)·독립 문서(판단 22)
ALLOW = {
    ("shell.css", ".drawer,.top,body>nav,.sheet,.fab,.vpop,.scp-pop,.secpick,#sessionchat.talk"):
        "틀 — 「틀은 `--uz:1`」 블록이 물려받던 15px 를 되적는다(23절)",
    ("shell.css", ".sw-head,.sw-bar"): "틀 — 검색 창 머리·탭 줄이 `.sw` 의 14px 를 되적는다(19절 「입력·탭·머리는 그대로」)",
    ("mark_float.css", "*"): "독립 문서 — 리포트 열람·/docs 문서 창처럼 셸 CSS 도 뿌리 `--uz` 도 없는 창에 `ui.mark_float()` 가 싣는 "
                             "뜬 마킹 토글(틀이기도 하다). 판단 22 로 그대로 둔다",
    ("call.css", "#sessionchat.talk .tk-call .cbd>.msr"):
        "그림 — 음소거 단추 귀퉁이의 마이크 그림(이슈 #20871). 20px 로 못 박은 동그라미 안이라 글자 크기를 따라 키우면 잘린다",
    ("callbar.css", ".cmic.cmic>.cbd>.msr"): "그림 — 위와 같은 귀퉁이 그림, 통화 띠와 아이디어 통화의 것",
    # ── Python 이 내는 CSS(작업 3) — 이름은 저장소 기준 경로, 인라인 `style="…"` 는 선택자 `[style]`, 중괄호 없는 선언 글은 `[decl]`
    ("permask.py", "*"): "독립 문서 — 권한 묻기 독립 페이지, 제 `:root` 를 든다(판단 22)",
    ("showroute.py", "*"): "독립 문서 — `show` 시안 문서의 격리 머리·글(판단 22)",
    ("door_page.py", "*"): "독립 문서 — 등록 안 한 기기가 보는 화면(이슈 #20757), 셸과 `:root` 를 안 싣는다(판단 22)",
    ("decision_graph.py", "*"): "결과 리포트 조각 — diff-report 가 API 로 받아 리포트 HTML 에 싣는다(리포트 CSP, 뿌리 `--uz` 없음, 판 밖)",
    ("issue_report_view.py", "*"): "결과 리포트 HTML 에 끼우는 열람 바·형제 안내 — 리포트 문서는 판 밖(판단 22)",
    ("boxreport.py", "*"): "API 세션 리포트의 확인 띠 — 저장본 맨 앞에 적혀 셸 밖에서도 열린다, 위 열람 바와 같은 자리",
    ("docs_page.py", "[style]"): "독립 문서 — /docs 묶음의 독립 .html 에 끼우는 위 바(셸 CSS·뿌리 값 없는 창, 21절·판단 22)",
    ("mdrender.py", "[decl]"): "메일 — `email=True` 표 인라인 꼴(메일 클라이언트엔 콘솔 CSS·변수가 없다)",
    ("plugins/meetings/share.py", "[style]"): "메일 — 회의록 공유 메일 본문 감싸개",
    ("plugins/google/briefing.py", ".s"): "독립 문서 — `/briefing` 머리 숫자(rem, 문서 뿌리 16px), 아래 body 와 같은 까닭(판단 22)",
    ("plugins/google/briefing.py", "body"): "독립 문서 — `/briefing` 은 디스크에 한 번 써 두는 문서(`REPORT_CSP`, 스크립트 0)라 "
                                          "뿌리 `--uz` 를 굽지 않는다(설계서 59행, 판단 22)",
    ("plan.py", ".gscale .gtrack"): "차트 — 간트 시간축 주 이름표(날짜 좌표, 제 확대 ＋－⟲, 19절)",
    ("plan.py", ".goff"): "차트 — 간트 트랙의 날짜 밖 표지(19절)",
    ("plan.py", ".gmark"): "차트 — 간트 마감 ○(날짜 좌표, 유령 ○ 탭 여백 불변식 GHOST_OFFSET_PX 가 11px 글리프 전제)",
    ("plan.py", ".gduelab"): "차트 — 간트 마감 날짜 글자(날짜 좌표, 19절)",
    ("plan.py", ".gbadge"): "차트 — 간트 트랙 늦음 배지(날짜 좌표, 19절)",
    ("plan.py", ".glinelab"): "차트 — 간트 기준선 이름표(날짜 좌표, 19절)",
}


def rules(text):
    """(선택자, 선언 몸, 줄 번호) — 주석을 걷고 가장 안쪽 규칙만(@media 안도 그 안 규칙으로) 돌려준다."""
    clean = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    for m in re.finditer(r"([^{}]*)\{([^{}]*)\}", clean):
        sel = " ".join(m.group(1).split())
        if sel.startswith("@font-face"):
            continue
        yield sel, m.group(2), clean.count("\n", 0, m.start(2)) + 1


def declarations(body):
    return [d.strip() for d in body.split(";") if d.strip()]


def raw_sizes(sources):
    """(이름, CSS 글) 목록에서 옮기지 않은 px 글자 크기·줄 높이 → [(이름, 선택자, 줄, 선언)]."""
    found = []
    for name, text in sources:
        for sel, body, line in rules(text):
            for d in declarations(body):
                if RAW_PROP.search(d):
                    found.append((name, sel, line, d))
                    continue
                m = FONT.search(d)
                if m:
                    val = m.group(1)
                    for t in PX.finditer(val):
                        head = val[:t.start()]
                        if head.count("(") == head.count(")"):   # calc()·var() 안 px 는 이미 옮긴 꼴이다
                            found.append((name, sel, line, d))
                            break
    return found


def allowed(name, sel):
    return (name, "*") in ALLOW or (name, sel) in ALLOW


def css_sources(paths):
    return [(os.path.basename(p), open(p, encoding="utf-8").read()) for p in paths]


_STYLE_ATTR = re.compile(r"""style\s*=\s*\\?["']([^"'\\]*)""")
_STYLE_TAG = re.compile(r"^.*<style[^>]*>", re.S)


def _py_strings(path):
    """파일의 문자열 상수 — 붙여 쓴 글은 ast 가 하나로 합치고, f-string 은 끼운 값 자리를 NUL 로 둔 한 글로 본다."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    inner = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            yield "".join(v.value if isinstance(v, ast.Constant) else "\0" for v in n.values)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inner:
            yield n.value


def py_css_sources(paths=None):
    """Python 이 내는 CSS → (저장소 기준 경로, CSS 글). 한 문자열에서 셋을 뽑는다 — 중괄호 규칙(`<style>` 머리는 걷는다),
    인라인 `style="…"`(선택자 `[style]`), 중괄호도 style 도 없는 선언 글(선택자 `[decl]`, 나중에 style 속성에 끼우는 상수)."""
    out = []
    for p in PY_FILES if paths is None else paths:
        name = os.path.relpath(p, ROOT).replace(os.sep, "/")
        for s in _py_strings(p):
            if "{" in s or "}" in s:
                out.append((name, s))
            out.extend((name, "[style]{" + m.group(1) + "}") for m in _STYLE_ATTR.finditer(s))
            if "{" not in s and "}" not in s and "style" not in s and ":" in s:
                out.append((name, "[decl]{" + s + "}"))
    return out


def _sel(sel):
    return _STYLE_TAG.sub("", sel).strip()


@functools.lru_cache(maxsize=1)
def all_sources():
    return tuple(css_sources(CORE_CSS) + [(os.path.relpath(p, ROOT).replace(os.sep, "/"), open(p, encoding="utf-8").read())
                                    for p in PLUGIN_CSS] + py_css_sources())


# JS 는 규칙이 아니라 요소에 거는 인라인 스타일 글이다(`put(d, '…')`, `style: '…'`) — 따옴표 안 선언만 잡는다
JS_RAW = re.compile(r"(?<![-\w])(font-size|line-height)\s*:\s*" + NUM + r"(?:px|rem)(?=\s*(?:!important)?\s*[;'\"`])")


def js_raw_sizes():
    found = []
    for p in JS_FILES:
        for i, line in enumerate(open(p, encoding="utf-8"), 1):
            code = re.sub(r"/\*.*?\*/|(?<![:\\'\"])//.*$", "", line)
            if JS_RAW.search(code):
                found.append(f"{os.path.relpath(p, ROOT)}:{i} {line.strip()[:120]}")
    return found


def shell_rules():
    return list(rules(open(os.path.join(ROOT, "web", "shell.css"), encoding="utf-8").read()))


def test_core_css_has_no_raw_px_font_sizes():
    left = [f"{n}:{line} {sel[:80]} — {d}" for n, sel, line, d in raw_sizes(css_sources(CORE_CSS)) if not allowed(n, sel)]
    assert not left, "옮기지 않은 px 글자 크기(허용 목록에 까닭과 함께 넣거나 calc(Npx * var(--uz, 1)) 로):\n" + "\n".join(left)


def test_plugin_css_python_and_js_have_no_raw_px_font_sizes():
    """21절 범위 — 플러그인 `web/*.css`(gitbench·dbbench·meetings), 코어·플러그인 Python 이 내는 CSS(인라인 style 포함), JS 인라인."""
    src = [(n, t) for n, t in all_sources() if n.endswith(".py") or n.startswith("plugins/")]
    left = [f"{n}:{line} {_sel(sel)[:80]} — {d}" for n, sel, line, d in raw_sizes(src) if not allowed(n, _sel(sel))]
    left += js_raw_sizes()
    assert not left, "옮기지 않은 px 글자 크기(허용 목록에 까닭과 함께 넣거나 calc(Npx * var(--uz, 1)) 로):\n" + "\n".join(left)


def test_python_scan_reads_strings_styles_and_decls(tmp_path):
    """Python 훑개가 세 꼴(규칙·인라인 style·선언 상수)과 f-string·붙여 쓴 글을 잡고, 옮긴 꼴은 건너뛴다."""
    f = tmp_path / "m.py"
    f.write_text("A = ('<style>.a{color:red;'\n     'font-size:12px}</style>')\n"
                 "B = f'<p style=\"flex:1;font-size:13px\">{x}</p>'\n"
                 "C = 'margin:0;line-height:18px'\n"
                 "D = '.d{font-size:calc(12px * var(--uz, 1))}'\n", encoding="utf-8")
    got = sorted((_sel(sel), d) for _, sel, _, d in raw_sizes(py_css_sources([str(f)])))
    assert got == [(".a", "font-size:12px"), ("[decl]", "line-height:18px"), ("[style]", "font-size:13px")]


def test_allow_list_entries_still_match_something():
    hits = {(n, "*") if (n, "*") in ALLOW else (n, _sel(sel)) for n, sel, _, _ in raw_sizes(all_sources())}
    assert set(ALLOW) <= hits, f"쓰이지 않는 허용 줄: {set(ALLOW) - hits}"


def test_standalone_docs_stay_off_uz():
    """판단 22 — 독립 문서는 뿌리 `--uz` 가 없어 옮겨 봐야 폴백 1 이고, 옮기면 「따른다」로 잘못 읽힌다. 손대지 않은 채로 둔다."""
    for rel in ("permask.py", "showroute.py", "preview.py", "decision_graph.py", "issue_report_view.py", "plugins/meetings/share.py", "door_page.py"):
        assert "--uz" not in open(os.path.join(ROOT, rel), encoding="utf-8").read(), rel
    for p in glob.glob(os.path.join(ROOT, "server", "*.py")):
        assert "--uz" not in open(p, encoding="utf-8").read(), p


_CSS_DECL = re.compile(r"\s*(--)?[a-z][\w-]*\s*:")   # CSS 선언만 — Python 글 속 스크립트(`view.boot_script` 의 setProperty)는 뺀다


def _decls_with_uz():
    for n, text in all_sources():
        for sel, body, line in rules(text):
            for d in declarations(body):
                if "--uz" in d and _CSS_DECL.match(d):
                    yield n, sel, line, d


def test_every_uz_use_is_the_canonical_form():
    """`--uz` 는 늘 `calc(Npx * var(--uz, 1))` 꼴로 쓴다 — 폴백 1 이 스크립트 없는 창을 오늘 그대로 둔다. 틀 블록의 되살림
    (`--uz:var(--uzr, 1)`)과 행 메뉴 나눔(`/ var(--uzr, 1)`)만 다른 꼴이다. 쪽 제목 하한은 같은 꼴에 `--uzr` 를 쓴다."""
    odd = []
    for n, sel, line, d in _decls_with_uz():
        rest = UZR_FORM.sub("", UZ_FORM.sub("", d))
        if "--uz" in rest and not re.fullmatch(r"--uz\s*:\s*(1|var\(--uzr, 1\))", rest.strip()) \
                and "/ var(--uzr, 1)" not in rest:
            odd.append(f"{n}:{line} {_sel(sel)[:60]} — {d}")
    assert not odd, "\n".join(odd)


def test_no_double_multiplication():
    """곱은 한 번 — `--fz`·`--zk` 는 뿌리 값이라 이미 배율을 품는다(대화 면 흐름). 그 식에 `--uz` 를 또 곱하면 171% 가 2.9 배다."""
    both = [f"{n}:{line} {_sel(sel)[:60]} — {d}" for n, sel, line, d in _decls_with_uz() if re.search(r"--(fz|zk)\b", d)]
    assert not both, "\n".join(both)


# 19절 「그대로」 자리의 뿌리 — 부모 글자를 물려받아 제 px 를 함께 적어야 하는 것과, 제 글자 크기 선언이 있어 `--uz` 만 되돌리는 것
FRAMES_WITH_SIZE = {
    ".drawer": "15px",            # 레일(1180 이상)·드로어 — 바닥 묶음 `.drfoot`·보기 설정 줄을 품는다
    ".top": "15px",               # 머리 줄·폰 머리(쪽 제목 하한은 작업 4)
    "body>nav": "15px",           # 하단 탭
    ".sheet": "15px",             # 셸 시트(메뉴 시트·보기 설정 시트·상세 시트)
    ".fab": "15px",               # 빠른 액션 다이얼
    ".vpop": "15px",              # 보기 설정 판(넓은 창)
    ".scp-pop": "15px",           # 보는 저장소 고르개 판
    ".secpick": "15px",           # 폰 조수 저장소 고르개
    "#sessionchat.talk": "15px",  # 대화 면 — 머리 줄·작성 줄·크기 알약·뜬 판은 그대로, 흐름만 아래에서 되살린다
    ".sw-head": "14px",           # 검색 창 머리·입력(`.sw` 14px 안)
    ".sw-bar": "14px",            # 검색 창 탭 줄
}
FRAMES_OWN_SIZE = ("body.desk", "body.stage-shell", "footer.sb", ".toast", ".tipbox", "[data-tip]::after", ".hkhint",
                   ".hkwhich", ".hkline", ".secbtn", ".secwin", ".secpk", ".sw-foot", ".tk-lp.tk-lpb", ".navpick", ".slotnote")
TALK_FLOW = ("#sessionchat.talk>.sc-body", "#sessionchat.talk>.tk-pend", "#sessionchat.talk>.tk-vpend", "#sessionchat.talk .sc-decslot",
             "#sessionchat.talk .dc-outs", "#sessionchat.talk .tk-dec")


def _frame_rules():
    out = {}
    for sel, body, _ in shell_rules():
        if re.search(r"(?<![-\w])--uz\s*:", body):
            for s in sel.split(","):
                out[s.strip()] = body
    return out


def test_frame_block_holds_the_section_19_roots():
    fr = _frame_rules()
    for sel, px in FRAMES_WITH_SIZE.items():
        assert sel in fr, f"틀 블록에 {sel} 이 없다"
        assert re.search(r"--uz\s*:\s*1\b", fr[sel]), sel
        assert re.search(r"(?<![-\w])font-size\s*:\s*" + re.escape(px), fr[sel]), f"{sel} 은 제 글자 크기 {px} 를 함께 적는다(23절)"
    for sel in FRAMES_OWN_SIZE:
        assert sel in fr and re.search(r"--uz\s*:\s*1\b", fr[sel]), f"틀 블록에 {sel} 이 없다"
    rm = fr.get(".rowmenu .rmenu", "")
    assert re.search(r"--uz\s*:\s*1\b", rm) and "font-size:calc(1em / var(--uzr, 1))" in rm, "⋯ 행 메뉴는 행 배율로 나눠 되돌린다"


def test_frames_that_only_reset_uz_declare_their_own_size():
    """`--uz` 만 되돌리는 뿌리는 제 글자 크기 선언이 있어야 한다 — 없으면 부모가 곱한 px 를 물려받아 틀이 커진다(23절)."""
    sources = css_sources(CORE_CSS)
    own = set()
    for _, text in sources:
        for sel, body, _ in rules(text):
            if re.search(r"(?<![-\w])font(-size)?\s*:", body):
                own.update(s.strip() for s in sel.split(","))
    for f in FRAMES_OWN_SIZE:
        if f.startswith("body."):
            assert "body" in own, f   # 뿌리 `body` 의 `font:` 단축이 같은 요소의 `--uz:1` 로 15px 가 된다
            continue
        assert any(s == f or s.endswith(" " + f) for s in own), f"{f} 에 제 글자 크기 선언이 없다"


def test_talk_flow_comes_back_with_the_real_factor():
    """대화 면 뿌리를 틀로 되돌렸으니 흐름(`talk.css` 「흐름 글자 크기」가 `--fz` 로 `--fs-*` 를 다시 정하는 칸)은 `--uzr` 로 되살린다 —
    두 목록이 어긋나면 흐름 안 px 가 안 커지거나 틀이 커진다."""
    fr = _frame_rules()
    for sel in TALK_FLOW:
        assert re.fullmatch(r"\s*--uz\s*:\s*var\(--uzr, 1\)\s*;?\s*", fr.get(sel, "")), sel
    talk = open(os.path.join(ROOT, "web", "talk.css"), encoding="utf-8").read()
    fz_sels = set()
    for sel, body, _ in rules(talk):
        if re.search(r"--fs-body\s*:\s*var\(--fz", body):
            fz_sels.update(s.strip() for s in sel.split(","))
    assert fz_sels and fz_sels == set(TALK_FLOW), fz_sels ^ set(TALK_FLOW)


def test_flow_tokens_scale_and_frame_tokens_stay_px():
    """`var(--fs-*)` 로 글자를 받는 칸 — 본문 칸(결정 영역 `.dz`, 게이트 로그 `--gl-fs-s`)은 토큰 정의를 옮기고, 틀 칸(대화 면 `.sc`,
    내 글 모아 보기 `.tk-ml`, 모델·보기 설정 시트 `.tm-sh`)은 px 그대로 둔다. 흐름은 `--fz` 로 따로 다시 정한다."""
    def body_of(rs, sel, token):
        return any(s == sel and token in b for s, b, _ in rs)
    shell = shell_rules()
    assert body_of(shell, ".dz", "--fs-2:calc(14px * var(--uz, 1))")
    assert body_of(shell, ".sc", "--fs-body:14px")
    gl = open(os.path.join(ROOT, "web", "gatelog.css"), encoding="utf-8").read()
    assert "--gl-fs-s:calc(13px * var(--uz, 1))" in gl
    talk = list(rules(open(os.path.join(ROOT, "web", "talk.css"), encoding="utf-8").read()))
    assert body_of(talk, ".tk-ml", "--fs-body:14px") and body_of(talk, ".tm-sh", "--fs-body:14px")


def test_raw_sizes_reads_the_three_forms():
    """작업 3 이 Python 문자열에 그대로 쓸 수 있게 — 세 꼴을 잡고, 이미 옮긴 꼴·em·단위 없는 줄 높이·커스텀 속성은 건너뛴다."""
    css = (".a{font-size:13px}.b{line-height:18px !important}.c{font:600 13px/1.5 x}.d{font:12px/18px var(--mono)}"
           ".e{font-size:calc(13px * var(--uz, 1));line-height:1.5}.f{font:600 calc(11px * var(--uz, 1))/1 x}"
           ".g{--fs-body:14px;font-size:1.2em}.h{font:inherit}"
           ".i{font-size:.66rem}.j{font:600 1.1rem/1.4 x}")   # rem 은 뿌리 16px 를 따라 `--uz` 를 비켜 간다(확인 3회차 /plan 달력)
    got = [sel for _, sel, _, _ in raw_sizes([("x.css", css)])]
    assert got == [".a", ".b", ".c", ".d", ".i", ".j"]



# ── 작업 4 — 행 높이·큰 글자 두 줄·쪽 제목 하한·코드 상자 그림자 ─────────────────────────────────────────

SHELL = os.path.join(ROOT, "web", "shell.css")


def _shell():
    return open(SHELL, encoding="utf-8").read()


def _at(text, head):
    """`head{` 로 여는 at 블록들의 몸(중괄호 짝을 센다)."""
    out, i = [], 0
    while True:
        i = text.find(head + "{", i)
        if i < 0:
            return out
        j = i + len(head) + 1
        depth = 1
        k = j
        while depth:
            depth += {"{": 1, "}": -1}.get(text[k], 0)
            k += 1
        out.append(text[j:k - 1])
        i = k


def _row_h(h):
    """행 높이 꼴(판단 3·41) — 오늘 높이가 터치 바닥 44 밑이면 바닥을 오늘 높이로 깎는다(터치에도 서는 행의 100% 를 오늘 그대로)."""
    floor = "var(--rowfloor, 24px)" if h >= 44 else f"min(var(--rowfloor, 24px), {h}px)"
    return f"max({floor}, calc({h}px * var(--uz, 1)))"


# (선택자, 속성, 오늘 높이, 그 규칙이 든 at 블록 머리 또는 None) — 목록 행·묶음 머리·「더 보기」·도구 줄
ROW_RULES = [
    # 이슈 목록 행은 두 줄 48(이슈 #20284 판단 5) — 「내가 할 일」 판 행(`.mb-row`)은 종전 한 줄 40 을 되돌려 쓴다
    (".wf-go", "min-height", 48, None), (".mb-row>.wf-go", "min-height", 40, None),
    (".wf-g", "min-height", 40, None), (".wf-layer", "min-height", 24, None),
    # 관련 이슈 펼친 자리(이슈 #20284 R1) — 자식 행·접힌 둘째 층 줄. 데스크톱은 한 줄 32
    (".wf-row.kid>.wf-go", "min-height", 48, None), (".wf-rel-fold", "min-height", 44, None),
    (".wf-row.kid>.wf-go", "height", 32, "@container wflist (min-width:900px)"),
    (".wf-rel-fold", "min-height", 32, "@container wflist (min-width:900px)"),
    (".wf-bar:not(:empty)", "min-height", 32, None),
    # 목록 끝 층 「본문·대화·결정에서 맞은 이슈」 행(이슈 #20525) — 데스크톱 40, 폰 48
    (".wf-xb", "min-height", 40, None), (".wf-xb", "min-height", 48, "@media (max-width:1179px) and (pointer:coarse)"),
    # 제목 층의 「n건 더」 줄(이슈 #20645) — 층 행과 같은 높이
    (".wf-xb-more", "min-height", 40, None), (".wf-xb-more", "min-height", 48, "@media (max-width:1179px) and (pointer:coarse)"),
    (".wf-row:not(.mb-row)>.wf-go", "min-height", 48, "@container wflist (max-width:899px)"),    # 둘째 줄 꼴(이슈 #20361) — 폰도 48(제목 21 + 꼬리 18 + 여백 8)
    # 작업 탭의 묶음(이슈 #20762) — 머리와 줄은 32, 좁은 목록의 두 줄 행은 48, 터치의 머리는 44 이고 줄은 폭과 상관없이 48
    (".wf-gh", "min-height", 32, None), (".wf-gsub,.wf-gall", "min-height", 32, None), (".wf-gl", "min-height", 32, None),
    (".wf-gl,.wf-gs:has(.wf-gl .wf-rp) .wf-gl", "min-height", 48, "@container wflist (max-width:899px)"),
    (".wf-gh,.wf-gsub,.wf-gall", "min-height", 44, "@media (pointer:coarse)"), (".wf-gl", "min-height", 48, "@media (pointer:coarse)"),
    # 짜임 「시간 순 한 줄」의 띠와 「세 열」의 탭(이슈 #20762)
    (".wf-now", "min-height", 32, None), (".wf-now", "min-height", 44, "@media (pointer:coarse)"),
    (".wf-ct>button", "min-height", 32, "@container wflist (max-width:899px)"), (".wf-ct>button", "min-height", 44, "@media (pointer:coarse)"),
    (".wf-ends>.wf-more", "min-height", 44, "@media (max-width:1179px) and (pointer:coarse)"),
    (".mb-row>.wf-go", "min-height", 64, "@media (max-width:1179px) and (pointer:coarse)"),
    (".mv-row", "min-height", 40, None), (".mv-more", "min-height", 40, None), (".mv-state", "min-height", 40, None),
    (".mv-day", "height", 32, None),
    (".mv-row", "min-height", 48, "@media (max-width:1179px)"),
    (".mv-more,.mv-state", "min-height", 48, "@media (max-width:767px),(max-width:1179px) and (pointer:coarse)"),
    (".mv-row", "min-height", 64, "@media (max-width:1179px) and (pointer:coarse)"),
    (".dlist .dl-row", "min-height", 56, None),
    (".dlist .dl-row", "min-height", 48, "@media (pointer:fine) and (min-width:1180px)"),
    (".dlist .dfr>summary,.dlist .dl-h", "min-height", 48, None),
    (".sw-row", "height", 32, None), (".sw.sw-phone .sw-row", "height", 48, None),
    # 리뷰 고침 — 글을 담은 고정 높이(묶음 머리·표 머리·경로 줄)가 글자를 따른다. `.mv-day` 의 sticky `top` 은 `.mv-th` 높이를 따라간다
    (".mv-th", "height", 32, None), (".mv-day", "top", 32, None), (".sw-grp", "height", 24, None),
    (".filehead .crumbs", "height", 44, "@media (max-width:1179px) and (pointer:coarse)"),
    (".filehead .crumbs", "line-height", 44, "@media (max-width:1179px) and (pointer:coarse)"),
]


def test_row_floor_token_is_24_mouse_44_touch():
    css = _shell()
    root = next(b for s, b, _ in rules(css) if s == ":root" and "--rowfloor" in b)
    assert "--rowfloor:24px" in root
    assert "@media (pointer:coarse){:root{--rowfloor:44px}}" in css


def test_row_heights_follow_uz_with_a_floor():
    css = _shell()
    for sel, prop, h, head in ROW_RULES:
        pool = [css] if head is None else _at(css, head)
        want = f"{prop}:{_row_h(h)}"
        hit = any(s == sel and want in declarations(b) for text in pool for s, b, _ in rules(text))
        assert hit, f"{head or ''} {sel} 에 {want} 가 없다"


def test_every_row_floor_use_keeps_100_percent():
    """`--rowfloor` 를 쓰는 식은 모두 `_row_h` 꼴이다 — `--uz` 가 1 이면 오늘 높이 그대로다(바닥이 오늘 높이를 넘지 않는다)."""
    form = re.compile(r"max\((?:var\(--rowfloor, 24px\)|min\(var\(--rowfloor, 24px\), (\d+)px\)), calc\((\d+)px \* var\(--uz, 1\)\)\)")
    n = 0
    for sel, body, line in rules(_shell()):
        for d in declarations(body):
            if "--rowfloor" not in d or d.startswith("--rowfloor"):
                continue
            m = form.search(d)
            assert m, f"{line} {sel} — {d}"
            assert d.split(":", 1)[1] == _row_h(int(m.group(2))), f"{line} {sel} — 오늘 높이 44 밑은 바닥을 깎는다: {d}"
            n += 1
    assert n == len(ROW_RULES), "`--rowfloor` 를 쓰는 규칙은 ROW_RULES 에 하나씩 적는다(어느 행이 따르는지의 목록)"


def test_page_title_floor_uses_the_real_factor():
    """판단 34 — 머리 줄은 틀(`--uz:1`)이라 쪽 제목은 `--uzr` 로 키운다. 데스크톱은 20px 밑으로 안 가고, 폰 머리는 28px 에서 멈춘다.
    100% 에서 둘 다 20px 이다."""
    css = _shell()
    desk = [b for s, b, _ in rules(css) if s == ".top h1" and "font-size" in b]
    assert any("font-size:max(20px, calc(20px * var(--uzr, 1)))" in declarations(b) for b in desk)
    phone = _at(css, "@media (max-width:1179px) and (pointer:coarse),(max-width:719.98px)")
    assert any(s == ".top h1" and "font-size:clamp(20px, calc(20px * var(--uzr, 1)), 28px)" in declarations(b)
               for text in phone for s, b, _ in rules(text))


def test_big_text_rows_go_two_lines():
    """판단 33 — 뿌리 `data-big`(129% 이상)이면 이슈 행의 고정 열이 글자 폭을 따른다. 행은 폭과 상관없이 늘 두 줄 꼴(이슈 #20284 G)이라
    칸 배치를 다시 적지 않고 열 폭만 푼다 — 단계 열은 제 낱말 폭(auto), 저장소 칸은 배율을 곱한 폭. 폰 제목은 두 줄까지.
    규칙은 모두 `html[data-big]` 아래라 100% 에는 안 걸린다. 내가 할 일 보드 행은 제 꼴이라 뺀다."""
    css = _shell()
    wide = "".join(_at(css, "@container wflist (min-width:900px)"))
    big = dict((s, b) for s, b, _ in rules(wide) if s.startswith("html[data-big]"))
    grid = big.get("html[data-big] .wf-row:not(.mb-row)>.wf-go", "")
    assert "grid-template-columns:20px auto minmax(0,1fr) auto" in grid and "padding-left" not in grid   # 고정 행의 손잡이 자리는 그대로
    assert "calc(112px * var(--uz, 1))" in big.get("html[data-big] .wf-row:not(.mb-row)>.wf-go:has(>.wf-rp)", "")
    narrow = "".join(_at(css, "@container wflist (max-width:899px)"))
    nb = dict((s, b) for s, b, _ in rules(narrow) if s.startswith("html[data-big]"))
    # 둘째 줄 꼴(이슈 #20361) — 표지·단계 칸은 글자 폭(auto), 두 줄 높이는 글자를 따라 자란다(꼬리는 두 줄까지)
    assert "grid-template-columns:auto auto minmax(0,1fr)" in nb.get("html[data-big] .wf-row:not(.mb-row)>.wf-go", "")
    assert "grid-template-rows:auto auto" in nb.get("html[data-big] .wf-row:not(.mb-row)>.wf-go", "")
    assert "height:auto" in nb.get("html[data-big] .wf-row:not(.mb-row)>.wf-go>.wf-st", "")
    phone = "".join(_at(css, "@media (max-width:1179px) and (pointer:coarse)"))
    clamp = [b for s, b, _ in rules(phone) if s == "html[data-big] :is(.wf-t,.mv-t1)"]
    assert clamp and "-webkit-line-clamp:2" in clamp[0] and "white-space:normal" in clamp[0]
    outside = [s for s, _, _ in rules(css) if "[data-big]" in s]
    assert all(s.startswith("html[data-big] ") for s in outside), outside


def test_code_edge_shadow_css():
    """판단 35 — 그림자는 `--pop-shadow` 곁의 토큰 `--edge-shadow` 하나, 클래스 `.edge-r` 이 선 상자에만 붙는다."""
    css = _shell()
    root = next(b for s, b, _ in rules(css) if s == ":root" and "--pop-shadow" in b)
    assert "--edge-shadow:inset -12px 0 12px -10px color-mix(in srgb, var(--text) 55%, transparent)" in declarations(root)
    after = next(b for s, b, _ in rules(css) if s == ".edge-r::after")
    for d in ("position:absolute", "right:0", "pointer-events:none", "transform:translateX(var(--edge-x, 0px))",
              "box-shadow:var(--edge-shadow)"):
        assert d in declarations(after), d


_EDGE_H = r"""
function Box(sw, cw){
  var me = this; this.nodeType = 1; this.scrollWidth = sw; this.clientWidth = cw; this.scrollLeft = 0; this.cls = {}; this.props = {};
  this.classList = {contains: function(c){ return !!me.cls[c]; }, toggle: function(c, on){ if (on) me.cls[c] = 1; else delete me.cls[c]; }};
  this.style = {getPropertyValue: function(k){ return me.props[k] || ''; }, setProperty: function(k, v){ me.props[k] = v; },
                removeProperty: function(k){ delete me.props[k]; }};
  this.matches = function(){ return true; };
}
var SEL_SEEN = null, boxes = [], dl = {}, wl = {}, frames = [];
var doc = {documentElement: {}, getElementById: function(){ return null; },
  querySelectorAll: function(s){ SEL_SEEN = s; return boxes; },
  addEventListener: function(t, f){ (dl[t] = dl[t] || []).push(f); }};
var win = {addEventListener: function(t, f){ (wl[t] = wl[t] || []).push(f); },
  requestAnimationFrame: function(f){ frames.push(f); }};
function frame(){ var f = frames; frames = []; f.forEach(function(x){ x(); }); }
function fire(L, t, e){ (L[t] || []).forEach(function(f){ f(e || {}); }); }
function st(b){ return {on: !!b.cls['edge-r'], x: b.props['--edge-x'] || null}; }
"""


def test_code_edge_script_follows_scroll_and_resize():
    """판단 35 — 오른쪽에 더 있으면 `.edge-r` 과 굴린 거리, 끝까지 밀면 뗀다. 굴림·창 크기에 다시 잰다. 문서 굴림은 건너뛴다."""
    import json
    from test_sessionchat_js import _node
    src = open(os.path.join(ROOT, "web", "code.js"), encoding="utf-8").read()
    js = (f"var SRC = {json.dumps(src)};" + _EDGE_H + r"""
var a = new Box(800, 300), b = new Box(300, 300); boxes = [a, b];
new Function('window', 'document', SRC)(win, doc);
var out = {sel: null, start: null};
frame(); out.sel = SEL_SEEN; out.start = [st(a), st(b)];
a.scrollLeft = 500; fire(dl, 'scroll', {target: a}); out.end = st(a);
a.scrollLeft = 120; fire(dl, 'scroll', {target: a}); out.back = st(a);
a.scrollLeft = 498; fire(dl, 'scroll', {target: a}); out.near = st(a);
a.scrollLeft = 499; fire(dl, 'scroll', {target: a}); out.last = st(a);
fire(dl, 'scroll', {target: {nodeType: 9}}); out.docScroll = frames.length;
b.clientWidth = 200; fire(wl, 'resize'); out.beforeFrame = st(b); frame(); out.resized = st(b);
out.api = typeof win.wdCodeEdge;
console.log(JSON.stringify(out));
""")
    r = _node(js)
    assert r["sel"] == ".code,.diff,.diff.side .dl,.diff.side .dr,.md pre"
    assert r["start"] == [{"on": True, "x": "0px"}, {"on": False, "x": None}]
    assert r["end"] == {"on": False, "x": None}                  # 끝까지 밀면 사라진다
    assert r["back"] == {"on": True, "x": "120px"}
    assert r["near"] == {"on": True, "x": "498px"}               # 2px 남음 — 아직 더 있다
    assert r["last"] == {"on": False, "x": None}                 # 1px 남음은 끝으로 친다(소수 굴림 거리의 반올림 오차)
    assert r["docScroll"] == 0
    assert r["beforeFrame"] == {"on": False, "x": None} and r["resized"] == {"on": True, "x": "0px"}
    assert r["api"] == "function"

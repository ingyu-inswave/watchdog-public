"""이슈 #760 UI/UX 감사 3회차 — 코드(/code)·관전(/live)·커밋(/git) 화면 S 묶음 그물.

감사 결과(G1·G4·G5 findings)의 행이 계약이다. 여기서 재는 것은 렌더 문자열·
모듈 CSS 문자열·셸 JS 의 동작(가짜 DOM 위 node)이고, 실제 픽셀은 컨트롤러의
라이브 A/B 스윕이 잰다 — pytest 는 브라우저가 아니다."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeview  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import livediff  # noqa: E402
import ui  # noqa: E402
from helpers import css_rule  # noqa: E402
from test_codecache import _g, _commit  # noqa: E402
from test_codeview import repo, changes_wt  # noqa: E402,F401 — 픽스처
from test_livediff import wt, h  # noqa: E402,F401 — 픽스처·관전 호출
from test_ux_r3_css import _media_of  # noqa: E402

# code-server 링크를 재는 파일 — 사이트 설정 없는 스위트(이슈 #1050)에서 주소를 세운다.
pytestmark = pytest.mark.usefixtures("code_server_base")


def _block(css, head):
    """`head{` 로 시작하는 블록 본문 — 중괄호 깊이로 끝을 찾는다."""
    i = css.index(head)
    j = css.index("{", i) + 1
    depth, k = 1, j
    while depth:
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        k += 1
    return css[j:k - 1]


# ── G1-23 없는 워크트리 404 ─────────────────────────────────────────────────

def test_g1_23_missing_worktree_404_has_own_wording_and_one_way_out(wt):
    """워크트리 자체가 없으면(머지 뒤 정리) 파일용 설명(「커밋되면 … 빠진다」)과 같은
    404 로 도는 제자리 링크 둘을 내지 않는다 — 나가는 길은 /live 하나다."""
    for q in ({}, {"frag": ["1"]}):
        r = h("/live/no-such-slug", q)
        assert r.code == (200 if q else 404)
        assert "머지 뒤 정리됐을 수 있다" in r.body, q
        assert '<a href="/live"><span class="msr" aria-hidden="true">visibility</span> 워크트리 전체</a>' in r.body, q
        assert 'href="/live/no-such-slug' not in r.body, q          # 같은 404 로 도는 링크 없음
        assert "이 워크트리 목록" not in r.body, q
        assert "커밋되면 「지금 편집 중」에서 빠진다" not in r.body, q
    # 대조 — 워크트리는 있는데 파일이 이 보기에 없으면 종전 길(목록·다른 보기)이 산다.
    r = h("/live/feat-wt/f/src/a.py", {"view": ["wt"]})
    assert r.code == 404 and 'href="/live/feat-wt?view=wt"' in r.body
    assert "머지 뒤 정리됐을 수 있다" not in r.body


# ── G4-4 · G4-15 경로 조각 ──────────────────────────────────────────────────

def test_g4_4_root_crumb_is_the_repo_name_and_g4_15_breaks_after_slashes(repo):
    spec = dict(config.MERGE_REPOS["edge"], key="edge")
    got = codeview._crumbs(spec, "main", "src/A.java")
    assert got == ('<a href="/code/edge/main/tree">EdgeSquare</a>/<wbr>'
                   '<a href="/code/edge/main/tree/src">src</a>/<wbr><b>A.java</b>')
    body = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    crumbs = re.search(r'<div class="crumbs"><bdi dir="ltr">(.*?)</bdi></div>', body).group(1)
    assert crumbs.startswith('<a href="/code/edge/main/tree">EdgeSquare</a>/<wbr>')
    assert ">/</a>" not in crumbs                                    # 폭 4px 짜리 「/」 링크가 없다
    tree = codeview.handle("/code/edge/main/tree", {}).body            # 뿌리는 같은 이름(링크 아님)
    assert '<div class="crumbs"><b>EdgeSquare</b>/</div>' in tree
    sub = codeview.handle("/code/edge/main/tree/src", {}).body
    assert '<div class="crumbs"><a href="/code/edge/main/tree">EdgeSquare</a>/<wbr>' in sub


def test_g4_15_short_path_breaks_after_slashes_and_size_is_one_chunk(repo):
    assert codeview._short_path("a/b/c/d/e.java") == (
        '<span class="phead">a/<wbr>b/<wbr></span><span class="ptail">c/<wbr>d/<wbr>e.java</span>')
    assert codeview._short_path("a/b.java") == "a/<wbr>b.java"
    assert codeview._short_path("x.java") == "x.java"
    body = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    size = len(b"class A {\n  int getName() { return 2; }\n}\n")
    assert f'<span class="nw">{size:,} B · 3줄</span>' in body


# ── G4-5 · G4-10 안내문 ─────────────────────────────────────────────────────

def test_g4_5_code_search_placeholder_is_short(repo):
    body = codeview.handle("/code/edge/main", {}).body
    assert 'placeholder="본문·경로 찾기"' in body
    assert "글자마다 바로 찾는다" not in body


def test_g4_10_file_find_placeholder_short_and_keys_only_in_title(repo):
    body = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    inp = re.search(r'<input type="search" id="codef"[^>]*>', body).group(0)
    assert 'placeholder="파일 안 찾기"' in inp
    assert 'title="f · ↓↑ 이동 · Esc 로 풀고 줄 걷기"' in inp          # 키 안내는 마우스 툴팁으로만
    assert "(f · " not in body


# ── G4-6 최근 검색 행 이름 ──────────────────────────────────────────────────

def test_g4_6_recent_query_name_is_one_line_with_the_full_text_in_title(repo):
    """붙여 넣은 긴 질의가 「최근 검색」 카드에서 다섯 줄로 늘어졌다. 행 이름은 한 줄에서
    말줄임하고 전문은 title 로 남긴다. 말줄임은 이 카드에만 건다 — `.row-name` 맨
    이름은 이슈·세션 목록이 함께 쓰고, 거기선 제목이 잘리면 안 된다."""
    import search
    q = "equalsIgnoreCase(a) && " * 6 + '<b>"x"'
    search.touch_query("edge", "main", q, {})
    body = codeview.handle("/code/edge/main", {}).body
    rows = re.search(r'<div class="rows recent-q">(.*?)</div></div></a></div>', body, re.S)
    assert rows, "최근 검색 목록에 제 클래스가 없다"
    assert f'title="{ui.esc(q)}"' in rows.group(1)
    rule = re.search(r"\n\.recent-q \.row-name\{([^{}]*)\}", ui.CSS)
    assert rule and _media_of(ui.CSS, rule.group(0)) is None
    assert {d.strip() for d in rule.group(1).split(";") if d.strip()} == {
        "white-space:nowrap", "overflow:hidden", "text-overflow:ellipsis"}
    # 맨 이름은 그대로 여러 줄 — 첫 규칙만 보면 뒤에 따로 선 `.row-name{white-space:nowrap}`
    # 가 지나간다(재리뷰 2라운드 변이 B3). 홀로 선 `.row-name` 규칙을 미디어 안팎 모두 본다.
    bare = [b for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}",
                                     re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S))
            if ".row-name" in [x.strip() for x in s.split(",")]]
    assert bare and not any("nowrap" in b for b in bare), bare


# ── G4-7 검색 히트 가로 위치(셸 JS) ─────────────────────────────────────────

_HARNESS_HEAD = r"""
var window={},handlers={};
function R(l,r){return {left:l,right:r};}
function mk(l,r){return {getBoundingClientRect:function(){return R(l,r);}};}
function hit(cw,hl,hr,m,ln){return {clientWidth:cw,scrollLeft:0,
  getBoundingClientRect:function(){return R(hl,hr);},
  querySelector:function(s){return s==='mark'?m:(s==='.ln'?(ln||null):null);}};}
var cut=hit(300,10,310,mk(400,450)),seen=hit(300,10,310,mk(100,150)),
    folded=hit(0,0,0,mk(0,0)),nomark=hit(300,10,310,null),late=hit(300,10,310,mk(500,520)),
    numbered=hit(300,10,310,mk(400,450),mk(10,47));
function list(a){return {querySelectorAll:function(s){return s==='.hit'?a:[];}};}
var box=list([cut,seen,folded,nomark,numbered]);box.getAttribute=function(){return null;};
var fold=list([late]);
var inp={dataset:{hits:'/code/x/main/hits'},value:'',addEventListener:function(){},form:null};
global.document={getElementById:function(id){return id==='codeq'?inp:(id==='hits'?box:null);},
  addEventListener:function(t,f){(handlers[t]=handlers[t]||[]).push(f);}};
"""

_HARNESS_TAIL = r"""
var tgl={classList:{contains:function(c){return c==='tgl';}},
  closest:function(s){return s==='#hits'?box:null;},parentNode:fold};
(handlers.change||[]).forEach(function(f){f({target:tgl});});
console.log(JSON.stringify({cut:cut.scrollLeft,seen:seen.scrollLeft,folded:folded.scrollLeft,
  nomark:nomark.scrollLeft,late:late.scrollLeft,numbered:numbered.scrollLeft}));
"""


def test_g4_7_hits_scroll_so_the_first_match_is_visible(tmp_path):
    """폰 히트 칸(≈300px)에선 매치 앞 맥락 40칸이 칸을 다 채워 매치가 오른쪽 끝에서 잘렸다.
    조각을 끼운 뒤·첫 화면·접이를 편 뒤, 첫 `mark` 가 칸 밖인 줄만 그 앞 24px 까지 민다 —
    이미 보이는 줄(넓은 화면)·접혀 폭이 0 인 줄·매치 없는 줄은 그대로다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 셸 JS 동작 검사를 건너뛴다")
    f = tmp_path / "harness.js"
    f.write_text(_HARNESS_HEAD + ui.CODE_JS + _HARNESS_TAIL, encoding="utf-8")
    p = subprocess.run([node, str(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    # 줄 번호가 있으면 기준은 번호 상자 오른쪽이다 — 번호는 붙박혀 밀린 글자를 덮는다.
    assert got == {"cut": 400 - 10 - 24, "seen": 0, "folded": 0, "nomark": 0,
                   "late": 500 - 10 - 24, "numbered": 400 - 47 - 24}, got


def test_g4_7_line_number_stays_put_while_the_hit_scrolls():
    # fit 이 줄을 가로로 밀어도 번호는 남는다 — 밀린 글자는 칠한 번호 밑으로 지나간다.
    assert "\n.hit .ln{position:sticky;left:0;background:var(--surface)}" in ui.CSS
    # 번호 뒤 틈도 칠해진다(padding) — margin 이면 밀린 글자가 번호에 붙어 보였다.
    ln = css_rule(ui.CSS, ".hit .ln")
    assert "padding-right:8px" in ln and "margin-right" not in ln, ln
    # 행 hover 바탕은 마우스에서만 따라간다 — 터치에선 탭 뒤 번호만 칠한 채 남는다.
    hov = "\na.hit.row:hover .ln{background:var(--surface-2)}"
    assert hov in ui.CSS and _media_of(ui.CSS, hov) == "@media (hover:hover)"
    swap = ui.CODE_JS.split("function swap(h){", 1)[1].split("\n  }\n", 1)[0]
    assert "fit(n)" in swap                                       # 조각을 갈아 끼울 때마다


# ── G4-11 다크 코드 색 ──────────────────────────────────────────────────────

def test_g4_11_dark_code_colors_not_bold_red_and_not_underlined():
    css = codeview.hl_css()
    if not css:
        pytest.skip("pygments 없음")
    pre = codeview._HL_DARK                                          # 어두움 갈래는 뿌리 `data-scheme`(이슈 #20317)
    dark = css[css.index(pre):css.index("\n@media (prefers-color-scheme:dark)")]
    assert all(ln.startswith(pre) for ln in dark.removesuffix("</style>").splitlines()), "어두움 갈래 뒤에 다른 규칙이 섞였다"
    last_cp = re.findall(r"\.hl \.cp\s*\{([^}]*)\}", dark)[-1]         # 문서 순서상 마지막이 이긴다
    assert "#ff3a3a" not in last_cp and "font-weight:normal" in last_cp.replace(" ", ""), last_cp
    over = dark.rindex(f"{pre}.hl .nc,{pre}.hl .nn,{pre}.hl .gu{{text-decoration:none}}")
    assert over > dark.index(".hl .nn {"), "native 규칙 뒤에 와야 이긴다(특이도 같음)"
    assert over > dark.index(".hl .cp {")
    light = css.split(pre)[0]
    assert "text-decoration:none" not in light                       # 라이트는 원래 밑줄이 없다


# ── G4-12 CSV ───────────────────────────────────────────────────────────────

def test_g4_12_csv_bom_stripped_first_row_is_sticky_head(repo):
    path, _ = repo
    _commit(path, "bom csv", **{"data/port.csv": '\ufeff"Solution","Port"\n"A","1"\n"B","2"\n'.encode()})
    body = codeview.handle("/code/edge/main/blob/data/port.csv", {}).body
    assert "<thead><tr><th>Solution</th><th>Port</th></tr></thead>" in body
    assert "<tbody><tr><td>A</td><td>1</td></tr><tr><td>B</td><td>2</td></tr></tbody>" in body
    assert "&quot;Solution" not in body and "\ufeff" not in body
    # 머리가 붙박이로 서려면 세로로 스크롤하는 상자 안이어야 한다 — `.tablewrap` 의
    # overflow-x:auto 가 이미 스크롤 조상이라 페이지 스크롤로는 sticky 가 안 걸린다.
    style = re.search(r"<style>([^<]*csvwrap[^<]*)</style>", body).group(1)
    assert "max-height:" in style and "overflow:auto" in style
    assert re.search(r"\.csvwrap th\{[^}]*position:sticky;top:0", style)
    assert 'class="tablewrap csvwrap"' in body
    # 대조 — BOM 없는 파일도 같은 머리 행(첫 행 = 머리)
    body = codeview.handle("/code/edge/main/blob/data/t.csv", {}).body
    assert "<thead><tr><th>h1</th><th>h2</th></tr></thead>" in body


# ── G4-13 이미지·이진 머리 ─────────────────────────────────────────────────

def test_g4_13_image_and_binary_head_has_no_code_only_actions(repo):
    codeview._BRANCH_MAP_CACHE.clear()
    for p in ("img/x.png", "bin/blob.bin"):
        body = codeview.handle(f"/code/edge/main/blob/{p}", {}).body
        acts = re.search(r'<div class="acts">(.*?)</div>', body).group(1)
        assert 'data-view="blame"' not in acts and ">blame</a>" not in acts, p
        assert "/pick/" not in acts and "문자열 기록" not in acts, p
        assert "편집↗" not in acts and "code-server 에서 열기" not in acts, p
        assert ">코드</a>" not in acts, p                            # 그림을 「코드」 라 부르지 않는다
        for want in (f"/log/{p}", f"/diff/{p}", f"/raw/{p}"):          # 기록·직전 diff·원문은 산다
            assert want in acts, (p, want)
    # 대조 — 코드 파일은 종전 그대로 셋 다 선다.
    body = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    acts = re.search(r'<div class="acts">(.*?)</div>', body).group(1)
    assert 'data-view="blame"' in acts and "/pick/" in acts and "편집↗" in acts


# ── G4-16 겹친 말 ───────────────────────────────────────────────────────────

def test_g4_16_changes_subtitle_and_search_head_do_not_repeat(repo):
    body = codeview.handle("/code/edge/main/changes", {}).body
    sub = re.search(r'<p class="sub">(.*?)</p>', body).group(1)
    assert re.sub(r"<[^>]+>", "", sub) == "EdgeSquare · main"         # 글자로 잰다(마디 span 은 CSS 몫)
    body = codeview.handle("/code/edge/main", {}).body
    meta = re.search(r'<div class="card"><p class="meta">EdgeSquare · (.*?)</p>', body).group(1)
    assert "트리</a>" not in meta and "다른 ref</a>" in meta
    assert '<a class="chip" href="/code/edge/main/tree">트리</a>' in body   # 칩은 산다


# ── G4-19 랜딩 ref 칸 · 기준 폼 단추 ───────────────────────────────────────

def test_g4_19_landing_ref_input_is_empty_and_buttons_are_not_search(repo):
    # 카드마다 칸이던 것이 카드 위 칸 하나가 됐다(이슈 #1374 결정 58) — 칸은 비어 있다. 「열기」 단추는 공용 거르기 칸으로
    # 갈며 뗐고(이슈 #20007 판 3 결정 이력 6 — Enter 가 같은 일) 칸 안 단추는 지우기(close) 하나뿐, 돋보기 단추는 없다.
    body = codeview.handle("/code", {}).body
    base = config.MERGE_REPOS["edge"]["base"]
    form = re.search(r'<form method="get" action="/code" class="lfind" data-lform>.*?</form>', body).group(0)
    assert re.search(r'name="ref"[^>]*value=""', form)
    assert f'title="비우고 Enter 면 EdgeSquare 의 {base}"' in form
    assert re.search(r'class="[^"]*\bmsr\b[^"]*"[^>]*>\s*search\b', form) is None and "열기</button>" not in form
    assert form.count("<button") == 1 and "data-wd-fclear" in form
    # 빈 칸 제출은 여전히 base 로 간다 — 숨은 `go=1`(parse_qs 가 빈 `ref=` 를 지운다), 옛 `repo=` 주소도.
    assert dict(codeview.handle("/code", {"go": ["1"]}).headers)["Location"] == f"/code/edge/{base}/changes"
    r = codeview.handle("/code", {"repo": ["edge"], "ref": [""]})
    assert r.code == 302
    body = codeview.handle("/code/edge/main/changes", {}).body
    form = re.search(r'<form class="basebar".*?</form>', body).group(0)
    assert re.search(r'class="[^"]*\bmsr\b[^"]*"[^>]*>\s*search\b', form) is None and ">적용</button>" in form


# ── G4-22 트리 목록 폴더/파일 ───────────────────────────────────────────────

def test_g4_22_tree_rows_tell_folders_from_files(repo):
    body = codeview.handle("/code/edge/main/tree", {}).body
    assert ('<a class="row" href="/code/edge/main/tree/src"><span class="msr" aria-hidden="true">folder_open</span>'
            '<div class="row-main"><div class="row-name">src/</div>') in body
    assert ('<a class="row" href="/code/edge/main/blob/notes.txt"><span class="msr" aria-hidden="true">description</span>'
            '<div class="row-main"><div class="row-name">notes.txt</div>') in body


# ── G5-2 · G5-13 /git 머리 ─────────────────────────────────────────────────

def test_g5_2_commit_head_title_wraps(repo):
    path, (s1, s2) = repo
    code, body = gitlog.render_page("edge", s2)
    assert code == 200 and '<span class="card-title wrap">' in body


def test_g5_13_range_title_uses_arrow_and_marks_only_the_cut_side(repo):
    path, (s1, s2) = repo
    _g(path, "branch", "worktree-i760-ux-r3", s2)
    code, body = gitlog.render_page("edge", "main..worktree-i760-ux-r3")
    assert code == 200
    assert "<h1>범위 main → worktree-i76…</h1>" in body               # 자른 쪽 끝에만 「…」
    code, body = gitlog.render_page("edge", f"{s1[:9]}..{s2[:9]}")
    assert f"<h1>범위 {s1[:9]} → {s2[:9]}</h1>" in body               # 안 잘랐으면 「…」 도 없다


# ── G5-4 · G5-9 · G5-10 관전 CSS ────────────────────────────────────────────

def test_g5_9_live_chip_font_is_longhand_and_g5_4_coarse_44():
    css = re.sub(r"/\*.*?\*/", "", livediff.CSS, flags=re.S)
    assert re.search(r"font:[^;{}]*\binherit\b", css) is None
    for sel in (".lvchip{", ".lvbadge{"):
        rule = css[css.index(sel):].split("}", 1)[0]
        assert "font-size:calc(12px * var(--uz, 1))" in rule and "font-family:inherit" in rule, sel
    coarse = _block(css, "@media (pointer:coarse)")
    m = re.search(r"\.lvchip,\.lvbadge\{([^}]*)\}", coarse)
    assert m and "min-height:44px" in m.group(1) and "min-width:44px" in m.group(1)
    # `hidden` 으로 숨긴 「집중 나가기」·새 변경 배지를 display 로 되살리지 않는다.
    assert "display" not in m.group(1)


def test_g5_10_session_badges_get_coarse_spacing():
    css = re.sub(r"/\*.*?\*/", "", livediff.CSS, flags=re.S)
    coarse = _block(css, "@media (pointer:coarse)")
    sess = re.search(r"\.sessb\{([^}]*)\}", coarse).group(1)
    assert "display:inline-block" in sess and "max-width:100%" in sess and "margin:4px 0" in sess
    assert re.search(r"\.sessb>\.pill\{[^}]*padding:6px 10px", coarse)


# ── G5-11 세션 배지 상태 ────────────────────────────────────────────────────

@pytest.mark.parametrize("state,kind,icon", [
    ("working", "ok", "play_circle"), ("busy", "ok", "play_circle"),
    ("blocked", "warn", "hourglass_top"), ("done", "idle", "check_circle")])
def test_g5_11_badge_state_first_with_its_own_icon(state, kind, icon):
    got = livediff.session_badges([{"name": "아주 긴 세션 이름", "state": state}])
    assert f'<span class="pill {kind}"><span class="msr" aria-hidden="true">{icon}</span> {state} · 아주 긴 세션 이름</span>' in got
    assert f'title="{state} · 아주 긴 세션 이름"' in got


def test_g5_11_badge_unknown_state_keeps_the_old_default():
    got = livediff.session_badges([{"name": "n", "state": "idle"}, {"name": "m"}])
    assert '<span class="pill idle"><span class="msr" aria-hidden="true">hourglass_top</span> idle · n</span>' in got
    assert '<span class="pill idle"><span class="msr" aria-hidden="true">hourglass_top</span> m</span>' in got


# ── G5-12 관전 빈 상태·보기 칩 ─────────────────────────────────────────────

def test_g5_12_empty_states_differ_per_view_and_wt_points_to_the_whole(wt, tmp_path):
    repo_, work = wt
    _g(work, "add", "-A")
    _g(work, "commit", "-q", "-m", "세션이 방금 커밋했다")
    body = h("/live/feat-wt", {"view": ["wt"]}).body
    empty = re.search(r'<p class="empty">(.*?)</p>', body, re.S).group(1)
    assert "미커밋 변경이 없다" in empty and "「이 판 전체」" in empty
    assert '<a class="chip" href="/live/feat-wt">' in empty            # 다음 길 — 이 판 전체 목록
    assert "갈래" not in empty
    clean = tmp_path / "clean-wt"
    _g(repo_, "worktree", "add", "-q", "-b", "clean", str(clean))
    body = h("/live/clean-wt").body
    empty = re.search(r'<p class="empty">(.*?)</p>', body, re.S).group(1)
    assert empty == "기준(갈림점) 대비 바뀐 파일이 없다"


def test_g5_12_view_chip_says_list_in_words_not_an_arrow(wt):
    body = h("/live/feat-wt/f/src/a.py").body                        # 커밋분 — wt 보기엔 없다
    chip = re.search(r'<a class="chip"[^>]*>지금 편집 중[^<]*</a>', body).group(0)
    assert chip.endswith(">지금 편집 중 (목록)</a>") and "↗" not in chip
    assert "이 보기엔 이 파일이 없다 — 목록으로" in chip and "갈래" not in chip


# ── G5-6 · G5-15 blame 스위치·힌트 ─────────────────────────────────────────

def test_g5_6_blame_toggle_is_a_chip_with_on_off_words(repo):
    body = codeview.handle("/code/edge/main/blame/src/A.java", {}).body
    assert re.search(r'</p><input type="checkbox" class="tgl" id="blametog">'
                     r'<label class="fh chip" for="blametog">'
                     r'<span class="fh-off">커밋 띠 보기</span><span class="fh-on">커밋 띠 끄기</span>'
                     r'</label><div class="code">', body)
    style = re.search(r"<style>([^<]*\.fh-on[^<]*)</style>", body).group(1)
    assert ".blame>.fh .fh-on{display:none}" in style
    assert ".blame>.tgl:checked+.fh .fh-on{display:inline}" in style
    assert ".blame>.tgl:checked+.fh .fh-off{display:none}" in style


def test_g5_15_blame_mouse_hint_is_fine_pointer_only(repo):
    body = codeview.handle("/code/edge/main/blame/src/A.java", {}).body
    guide = re.search(r'<p class="meta cguide"><span>(.*?)</span></p>', body).group(1)
    assert guide == ("띠를 누르면 그 커밋의 이 파일 diff 를 그 자리에서 펼친다"
                     '<span class="fine-only"> · 띠에 마우스를 올리면 sha·커밋 제목</span>')


def test_g5_15_live_key_hint_is_fine_pointer_only(wt):
    live = h("/live/feat-wt").body
    hint = re.search(r'<p class="lvhint">(.*?)</p>', live).group(1)
    assert hint.startswith('<span class="fine-only">키보드 — <kbd>j</kbd>')
    assert hint.endswith("</span>파일 머리를 누르면 그 파일만 전문")


# ── G5-17 작업 트리 diff 머리 줄 수 ─────────────────────────────────────────

def test_g5_17_wtdiff_head_counts_lines_without_hunk_headers(changes_wt):
    repo_, work = changes_wt
    (work / "multi.txt").write_text("a\nb\nc\nd\ne\n")
    body = codeview.handle("/code/edge/feat/wtdiff/multi.txt", {}).body
    assert '<span class="nw">10 B · 5줄</span>' in body               # 파일 머리
    assert "→ 지금 디스크 · 5줄</p>" in body                          # diff 머리 — @@ 는 안 센다
    assert "6줄" not in body

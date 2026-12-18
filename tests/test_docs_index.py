"""관제소 문서 목록표(`docs/index.toml`)와 허브 묶음(이슈 #1619 — #1611 설계 3절, 판단 기록 결정 3·17·29·30·31·35·42).

① 목록표와 폴더의 대조 — 폴더에 있는데 표에 없음, 표에 있는데 폴더에 없음, 한 문서가 두 묶음 모두 빨강이다. 팀 발행본에서
   빠지는 안내서는 `pubgate.PUBLISH_EXCLUDE` 와 대조해 통과시킨다.
② 허브의 묶음 — 분류 안 됨·0편 묶음 걷기·목록표를 못 읽을 때의 평면 목록·폴더를 못 읽을 때.
③ 찾기 칸이 선 화면(`/docs`, `/code`)은 머리 검색 단추의 `/` 표식이 없고 다른 화면은 그대로다(결정 31).
④ 돌아가는 줄 — 떠나온 화면의 이름과 주소는 서버의 화면 표에서만 나온다(결정 25).
"""
import os
import re
import sys
import tomllib

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docs_page  # noqa: E402
import plugin_registry  # noqa: E402
import pubgate  # noqa: E402
import ui  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DOCS = os.path.join(WD, "docs")


# ── ① 목록표와 폴더 ────────────────────────────────────────────────────────

def _table(path):
    with open(path, "rb") as f:
        return tomllib.load(f)["group"]


def cross_check(folder, groups, excluded=()):
    """빨강 사유 목록 — 비면 통과. `excluded` 는 발행본에서 빠져 폴더에 없어도 되는 이름."""
    names = {d["name"] for d in docs_page.console_docs()} if folder is None else set(folder)
    seen, bad = {}, []
    for g in groups:
        for n in g["docs"]:
            if n in seen:
                bad.append(f"두 묶음에 있음: {n} ({seen[n]}, {g['key']})")
            seen[n] = g["key"]
            if n not in names and n not in excluded:
                bad.append(f"표에 있는데 폴더에 없음: {n}")
    bad += [f"폴더에 있는데 표에 없음: {n}" for n in sorted(names - set(seen))]
    return bad


def _pub_excluded():
    return {p[len("docs/"):] for p in pubgate.PUBLISH_EXCLUDE if p.startswith("docs/") and not p.endswith("/")}


def test_index_toml_matches_the_docs_folder():
    """이 트리의 `docs/` 와 목록표가 맞는다. 문서를 더하거나 빼면 `docs/index.toml` 에도 적어라."""
    groups = _table(os.path.join(REAL_DOCS, docs_page.INDEX_NAME))
    folder = [d["name"] for d in docs_page.console_docs()]
    assert cross_check(folder, groups, _pub_excluded()) == []
    assert [g["key"] for g in groups] == ["guide", "ops", "canon", "record"]
    assert [g["folded"] for g in groups if g.get("folded")] == [True] and groups[3].get("folded") is True
    guide = groups[0]
    assert len(guide["band"]) == len(guide["docs"])
    # 팀 발행본 꼴: 안내서가 빠져도 그 이름은 발행 제외 목록이라 통과한다
    team = [n for n in folder if n not in _pub_excluded()]
    assert cross_check(team, groups, _pub_excluded()) == []
    # 예시 기록으로 찍은 1~5편은 발행본에 싣고, 실제 기록 캡처가 남은 조정자 안내만 뺀다(이슈 #20083)
    assert set(guide["docs"]) & _pub_excluded() == {"coordinator-guide.html"}


def test_cross_check_goes_red_on_each_kind_of_drift():
    groups = [{"key": "a", "docs": ["x.md", "y.md"]}, {"key": "b", "docs": ["y.md", "gone.md"]}]
    bad = cross_check(["x.md", "y.md", "new.md"], groups)
    assert "두 묶음에 있음: y.md (a, b)" in bad
    assert "표에 있는데 폴더에 없음: gone.md" in bad
    assert "폴더에 있는데 표에 없음: new.md" in bad
    assert cross_check(["x.md", "y.md"], [{"key": "a", "docs": ["x.md", "y.md", "g.html"]}], {"g.html"}) == []


# ── ② 허브 묶음 ───────────────────────────────────────────────────────────

@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, docs_page.PROVIDER, raising=False)
    d = tmp_path / "docs"
    d.mkdir()
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(d))
    (d / "g1.html").write_text('<html><head><title>안내 하나</title></head><body><p>안내의 첫 문단</p>'
                               '<h2 id="one">첫 절</h2><p>a</p><h3>속</h3><h2 id="two">둘째 절</h2></body></html>',
                               encoding="utf-8")
    (d / "ops.md").write_text("# 운영 문서\n\n운영의 첫 문단이다.\n\n## 깔기\n\n### 폰에 깔기\n", encoding="utf-8")
    (d / "new.md").write_text("# 새 문서\n\n본문\n", encoding="utf-8")
    (d / docs_page.INDEX_NAME).write_text(
        '[[group]]\nkey = "guide"\nlabel = "관제소 쓰는 법"\nreader = "쓰는 사람"\nword = "안내서"\n'
        'docs = ["g1.html", "g2.html"]\nband = ["1 처음", "2 둘째"]\n\n'
        '[[group]]\nkey = "ops"\nlabel = "설치·운영"\nreader = "까는 사람"\nword = "운영 문서"\ndocs = ["ops.md"]\n\n'
        '[[group]]\nkey = "record"\nlabel = "지난 감사 기록"\nreader = "그때"\nword = "감사 기록"\nfolded = true\n'
        'docs = ["gone.md"]\n', encoding="utf-8")
    return d


def test_hub_groups_follow_the_table_and_show_unsorted(folder):
    groups, err = docs_page.hub_groups()
    assert err == ""
    assert [(g["key"], [d["name"] for d in ds]) for g, ds in groups] == [
        ("guide", ["g1.html"]), ("ops", ["ops.md"]), ("unsorted", ["new.md"])]   # 0편 묶음(record)은 걷는다(결정 42)
    html = docs_page.render_index()
    assert 'data-g="record"' not in html and "지난 감사 기록" not in html
    assert "분류 안 됨" in html and "목록표에 없는 문서다. index.toml 에 올린다" in html
    assert html.index('data-g="ops"') < html.index('data-g="unsorted"')
    assert 'id="console"' in html and html.count('id="console"') == 1


def test_hub_rows_carry_lead_file_section_count_and_guide_sections(folder):
    html = docs_page.render_index()
    assert "안내의 첫 문단" in html and "운영의 첫 문단이다." in html          # 한 줄 설명(결정 37)
    assert re.search(r'<span class="dh-c-n">2</span><button class="dh-tgl"', html)     # 안내서 절 수 + 폰 「N ∨」
    assert '<span class="dh-c-n">2</span><span class="dh-c-d"></span>' in html          # ops.md: `##`+`###`, 고친 날 빈칸
    assert 'href="/docs/console/g1.html#one" data-dh-sec>첫 절</a>' in html               # 안내서 절 링크(결정 7)
    assert "관제소 문서 3편 · 콘솔과 함께 배포된 판</span>" in html                      # 상태 파일이 없으면 「고친 날 기준」 없음
    assert "절 머리 4개에서 찾았다" in html                                   # 안내서 `<h2>` 2 + md `##`·`###` 2


def test_hub_reads_status_file_when_present(folder):
    (folder / docs_page.STATUS_NAME).write_text(
        '{"generated": "2026-11-10 11:32", "docs": {"ops.md": {"modified": "2026-11-06"},'
        ' "new.md": {"modified": "2025-12-31"}}}', encoding="utf-8")
    html = docs_page.render_index()
    assert "고친 날 기준 11-10 11:32" in html
    assert re.search(r'title="고친 날 2025-12-31">2025-12-31<', html)
    assert f'>{docs_page._day("2026-11-06")}<' in html
    assert docs_page._day("2026-11-06", 2026) == "11-06" and docs_page._day("nope") == ""


@pytest.mark.parametrize("row,lines,tip", [
    ({"reviewed": "2026-11-08", "changes": 41}, ("확인 11-08", "변경 41건"), "확인 2026-11-08, 그 뒤 화면 코드 변경 41건"),
    ({"reviewed": "2026-11-08", "changes": 0}, ("확인 11-08", "그 뒤 변경 없음"), "확인 2026-11-08, 그 뒤 화면 코드 변경 없음"),
    ({"reviewed": "2026-11-08", "changes": None}, ("확인 11-08", "변경 모름"), "확인 2026-11-08, 그 뒤 화면 코드 변경 수를 세지 못했다"),
])
def test_guide_row_shows_review_day_and_changes_left_of_modified(folder, row, lines, tip):
    """안내서 행의 확인 상태(설계 5.4, 결정 1621.2 「두 줄 글자」) — 고친 날 왼쪽에 확인한 날과 그 뒤 변경 수. 0건을 「최신」이라고
    쓰지 않는다. 안내서가 아닌 행과 다른 묶음 머리에는 칸이 없다."""
    import json as _json
    (folder / docs_page.STATUS_NAME).write_text(_json.dumps(
        {"generated": "2026-11-10 11:32", "docs": {"g1.html": dict(row, modified="2026-11-09"), "ops.md": {"modified": "2026-11-06"}}}),
        encoding="utf-8")
    html = docs_page.render_index()
    rv, md = docs_page._day("2026-11-08"), docs_page._day("2026-11-09")       # 올해면 MM-DD, 아니면 YYYY-MM-DD
    cell = (f'<span class="dh-c-k" title="{tip}"><span>{lines[0].replace("11-08", rv)}</span>'
            f'<span class="dh-k-n">{lines[1]}</span></span><span class="dh-c-d" title="고친 날 2026-11-09">{md}</span>')
    assert cell in html
    assert f'<span class="dh-l"><span class="dh-lk">{lines[0].replace("11-08", rv)} · {lines[1]}</span><span class="dh-fn">' in html   # 폰 줄
    assert "최신" not in html
    assert html.count('<span class="dh-ch dh-c-k">확인</span>') == 1          # 안내서 묶음 머리에만
    assert html.count('<span class="dh-c-k"') == 1                          # 안내서 행 하나(ops.md 행엔 없다)


def test_guide_row_check_cell_is_blank_without_status(folder):
    """상태 파일이 없으면(저장소에서 띄운 콘솔·팀 설치 길) 확인 칸은 빈 자리로 남는다 — 줄이 어긋나지 않게 자리만."""
    html = docs_page.render_index()
    assert '<span class="dh-c-k"></span><span class="dh-c-d"></span>' in html
    assert 'class="dh-lk"' not in html


@pytest.mark.parametrize("body,why", [
    ("[[group]\nkey=", "를 못 읽었다"),
    ('[[group]]\nkey = "a"\n', "꼴이 틀렸다"),
    ('title = "묶음 없음"\n', "[[group]] 이 없다"),
])
def test_broken_table_falls_back_to_flat_list_and_says_where(folder, body, why):
    (folder / docs_page.INDEX_NAME).write_text(body, encoding="utf-8")
    html = docs_page.render_index()
    assert why in html and "묶음 없이 늘어놓았다" in html
    assert 'data-g="all"' in html and "g1.html" in html and "new.md" in html
    assert 'data-g="guide"' not in html


def test_team_build_without_guides_has_no_guide_group_but_keeps_the_anchor(folder):
    (folder / "g1.html").unlink()
    html = docs_page.render_index()
    assert 'data-g="guide"' not in html and "관제소 쓰는 법" not in html
    assert 'id="console"' in html and 'data-g="ops"' in html
    assert 'class="dh-cols"' in html                                 # 한 단(두 단은 왼쪽 안내서가 있을 때만)


def test_unreadable_folder_keeps_filter_and_points_to_code_view(tmp_path, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, docs_page.PROVIDER, raising=False)
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(tmp_path / "없다"))
    html = docs_page.render_index()
    assert "에서 읽을 관제소 문서가 없다" in html and 'id="console"' in html
    assert "콘솔과 함께 배포된 사본에 docs/ 가 빠졌다" in html
    assert 'href="/code/claude/main/tree/tools/watchdog/docs"' in html
    assert "data-dh-q" in html                                        # 찾기 칸은 남는다(결정 17)


def test_hub_box_is_the_shared_filter_box(folder):
    """이슈 #20007 판 3 — 칸은 공용 거르기 칸(`ui.filter_box("문서·절 이름", "문서·절", keys=("f", "/"))`). 옛 `dh-bar`·지우기·
    `/` kbd 는 걷었고, 공용 모듈이 화면 엔진 앞에 실린다. 세는 줄은 치는 동안 안 바뀐다(「문서 N · 절 M」 바꾸기를 걷었다)."""
    html = docs_page.render_index("머지")
    tag = re.search(r'<input type="search" data-wd-filter[^>]*>', html).group(0)
    assert "data-wd-find" in tag and "data-dh-q" in tag and 'data-unit="문서·절"' in tag and 'value="머지"' in tag
    assert 'placeholder="문서·절 이름 거르기"' in tag and "name=" not in tag
    assert "dh-bar" not in html and "data-dh-clear" not in html and "data-dh-k" not in html
    assert html.index(ui.FILTERBOX_JS) < html.index(ui.DOCS_HUB_JS)
    js = ui.DOCS_HUB_JS
    assert "W.mount(inp," in js and "'<b>문서 '" not in js and "history.replaceState(history.state, '', u." not in js


def test_query_is_kept_in_the_box_and_escaped(folder):
    html = docs_page.render_index('머지 "큐"<b>')
    assert 'value="머지 &quot;큐&quot;&lt;b&gt;"' in html and "<b>\"" not in html


# ── ③ `/` 표식(결정 31, 이슈 #20278 — 단추 안 글쇠는 걷고 `data-nokey` 가 툴팁 끝 `/` 를 가른다) ──────────────────────

def _topsearch(html):
    return re.search(r'<a class="topsearch.*?</a>', html, re.S).group(0)


def test_header_search_drops_slash_key_on_findbox_screens(folder, monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: True)
    hub = _topsearch(docs_page.render_index())
    assert "<kbd" not in hub and " data-nokey" in hub and "Shift 두 번" in hub and "(/ ·" not in hub
    for page in (ui.page("제목", "<p>x</p>", active="/issues"), ui.page("제목", "<p>x</p>", active="/docs")):   # 둘째는 md 문서 화면 등 칸 없는 화면
        top = _topsearch(page)
        assert "<kbd" not in top and "data-nokey" not in top and ">검색<" not in top      # 돋보기뿐 — 글쇠 `/` 는 키 표(ACTS)가 싣는다


def test_code_landing_and_search_pass_findbox():
    """`/code` 의 찾기 칸 화면 둘(랜딩·코드 찾기)이 `findbox=True` 로 그린다 — 소스로 잰다(렌더는 저장소가 있어야 선다)."""
    with open(os.path.join(WD, "codeview.py"), encoding="utf-8") as f:
        src = f.read()
    assert src.count("findbox=True") == 2
    assert re.search(r'ui\.page\("코드", page, active="/code", subtitle=sub, findbox=True\)', src)


# ── ④ 돌아가는 줄(결정 25·26) ──────────────────────────────────────────────

BACK_LINK = re.compile(r"<a [^>]*\bdata-back\b")

def test_origin_comes_from_the_screen_table_only():
    o = docs_page.origin_of
    assert o("https://h:8097/merge") == ("/merge", "머지 큐")
    assert o("https://h:8097/merge?x=1#y") == ("/merge", "머지 큐")
    assert o("https://h/issues/12") == ("/issues", "이슈")             # 표의 경로 아래면 그 화면
    assert o("https://h/docs?q=머지") == ("/docs", "문서 허브")
    assert o("https://h/docs/console/a.md") is None                    # 문서에서 문서로 — 지금 줄
    assert o("https://h/<script>alert(1)</script>") is None
    assert o("") is None and o(None) is None


def test_guide_bar_names_the_screen_and_loads_back_and_arrive(folder):
    raw = b"<html><body><h2 id='one'>x</h2></body></html>"
    out = docs_page.adapt_html(raw, docs_page.HTML_TYPE, referer="https://h/merge").decode("utf-8")
    assert "머지 큐 화면으로</a>" in out and BACK_LINK.search(out) and ui.DOCS_BACK_JS in out
    assert ":is(h2,h3):target" in out and "--dm-mark:" in out
    assert "&larr;" not in out and 'viewBox="0 -960 960 960"' in out   # 글리프 대신 arrow_back 아이콘
    plain = docs_page.adapt_html(raw, docs_page.HTML_TYPE).decode("utf-8")
    assert not BACK_LINK.search(plain) and ui.DOCS_BACK_JS not in plain    # 브랜드 매뉴얼 길은 종전 줄
    unknown = docs_page.adapt_html(raw, docs_page.HTML_TYPE, referer="https://h/nope").decode("utf-8")
    assert not BACK_LINK.search(unknown) and "문서 허브</a>" in unknown


def test_md_page_has_ids_toc_and_return_line(folder):
    kind, html = docs_page.fetch("console/ops.md", referer="https://h/merge")
    assert kind == "page"
    assert '<h4 id="깔기">깔기</h4>' in html and '<h5 id="폰에-깔기">폰에 깔기</h5>' in html
    assert '<details class="dm-toc" data-dm-toc open><summary><b>절</b><span class="dm-n">1</span>' in html
    assert re.search(r'<a class="dm-from" href="/merge" data-back>.*?머지 큐 화면으로</a>', html)
    assert "<span data-dm-hubt>문서 허브</span>" in html and "원문·이력은 코드 화면" in html
    _k, hub = docs_page.fetch("console/ops.md", referer="https://h/docs?q=x")
    assert 'data-dm-hub data-back>' in hub and 'class="dm-from"' not in hub


def test_md_toc_folds_past_16_sections(folder):
    (folder / "big.md").write_text("# 큰 문서\n\n" + "".join(f"## 절 {i}\n\n글\n\n" for i in range(17)),
                                   encoding="utf-8")
    _k, html = docs_page.fetch("console/big.md")
    assert '<details class="dm-toc" data-dm-toc><summary>' in html and '<span class="dm-n">17</span>' in html


def test_hub_has_body_search_button_and_zero_hint(folder):
    """결정 17·30 — 세는 줄 오른쪽 끝 「본문에서 찾기」(친 말이 있으면 「본문에서 「…」 찾기」), 스크립트가 없으면 페이지 꼴
    `/search?tab=doc&q=…` 로 간다. 0건 상자 끝 문장과 같은 단추 하나."""
    html = docs_page.render_index("머지")
    assert html.count('data-dh-body href=') == 1 and html.count('data-dh-ico ') == 1      # 0건 상자 글자 단추 하나, 도구 줄 아이콘 단추 하나
    assert "tab=doc" in html and "q=%EB%A8%B8%EC%A7%80" in html
    assert "본문에서 「머지」 찾기" in html          # 0건 상자의 글자 단추(규칙 1-8)
    # 도구 줄의 것은 아이콘만이다(단추 규칙 1-3) — 이름은 aria-label·툴팁, 친 말은 툴팁 꼬리
    assert 'data-dh-ico data-pact="dh-body"' in html and 'aria-label="본문에서 찾기"' in html
    assert 'data-tip="본문에서 찾기 — 「머지」"' in html
    assert "본문 속 낱말은 검색 창이 찾는다." in html
    assert "본문에서 찾기</span></a>" in docs_page.render_index()       # 0건 상자의 글자 단추
    assert 'data-tip="본문에서 찾기"' in docs_page.render_index()


def test_hub_zero_heading_has_no_particle_and_no_flex_gaps(folder):
    """리뷰 반영 — 0건 머리는 친 말 뒤에 받침 따라 갈리는 조사(「스냅숏가」)를 붙이지 않는다. 머리(`h3`)는 flex·gap 8px 이라
    글과 칸이 따로 놓이면 낫표 안에 빈칸이 보였다 — 글 전체를 한 덩어리(span 하나)로 싼다. 이슈 #20007 판 3 부터 글꼴은 공용
    0건 줄과 같은 「「q」에 맞는 …」(「에」는 받침과 상관없다)."""
    html = docs_page.render_index("스냅숏")
    head = html.split('data-dh-zero hidden>', 1)[1].split("</h3>", 1)[0]
    assert head == "<h3><span>「<span data-dh-zq></span>」에 맞는 문서나 절이 없다</span>"
    assert "」가 든" not in html

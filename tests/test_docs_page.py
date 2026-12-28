"""문서 화면의 핵심 몫 — `/docs` 목록 조립과 관제소 문서 묶음(#860), 복귀 줄.

EdgeSquare 매뉴얼(브랜드 산출 서빙·낡음 판정)은 문서 제공자 `plugins/edgesquare/esq_docs.py` 이고
그 그물은 `plugins/edgesquare/tests/test_esq_docs.py` 다(판 D #998, 결정 947.19). 여기 테스트는
제공자를 떼어 둔 채로 돈다 — 핵심 화면이 제공자 없이 서는지가 이 파일의 전제다.
"""
import os
import re
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from helpers import LiveConsole  # noqa: E402

import docs_page  # noqa: E402
import plugin_registry  # noqa: E402


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """문서 제공자가 없는 문서 화면. 관제소 묶음은 이 모듈 옆 실제 `docs/` 를 읽는다 — 떼어 두지
    않으면 목록 화면 테스트가 저장소의 문서 이름에 기대게 된다. 채우는 건 ⑩ 의 픽스처다."""
    monkeypatch.delitem(plugin_registry.PROVIDERS, docs_page.PROVIDER, raising=False)
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(tmp_path / "console-docs"))
    return tmp_path


class _FakeDocs:
    """문서 제공자 대역 — 자리 계약(메서드 셋)만 지킨다."""

    def index_html(self):
        return '<div class="card" id="brands">브랜드 목록</div>'

    def fetch(self, rel):
        return ("file", "image/png", b"png") if rel == "b/x.png" else None

    def adapt_html(self, data, ctype):
        return data.replace(b"BTN", b"")


# ── 제공자 자리 ──────────────────────────────────────────────────────


def test_docs_index_shows_console_bundle_without_docs_provider(hub):
    """제공자가 없으면 `/docs` 는 관제소 카드만이다 — 「산출이 없다」 경고는 제공자 몫이다."""
    html = docs_page.render_index()
    assert 'id="console"' in html
    assert "문서 산출이 없다" not in html and "docs-build" not in html
    assert "<title>관제소 · 문서</title>" in html


def test_docs_brand_path_404_without_provider(hub):
    for rel in ("edgesquare/", "edgesquare", "edgesquare/index.html", "x/y.png"):
        assert docs_page.fetch(rel) is None, rel
    with LiveConsole() as c:
        assert c.get("/docs/edgesquare/")[0] == 404
        assert c.get("/docs")[0] == 200


def test_docs_provider_rows_render_above_console_card(hub, monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, docs_page.PROVIDER, _FakeDocs())
    html = docs_page.render_index()
    assert html.index('id="brands"') < html.index('id="console"')
    assert docs_page.fetch("b/x.png") == ("file", "image/png", b"png")
    assert docs_page.fetch("b/nope") is None
    # 제공자 손질 뒤에 복귀 줄이 붙는다.
    out = docs_page.adapt_html(b"<html><body>BTN x</body></html>", docs_page.HTML_TYPE)
    assert b"BTN" not in out and docs_page._bar() in out


def test_provider_slot_names_the_three_methods():
    assert plugin_registry.PROVIDER_SLOTS[docs_page.PROVIDER] == (
        "index_html", "fetch", "adapt_html")


# ── ⑤ 서빙 직전 손질 — 복귀 줄 ───────────────────────────────────────

def test_bar_injected_into_html_only(hub):
    html = b"<html><body>\xeb\xb3\xb8\xeb\xac\xb8</body></html>"
    out = docs_page.adapt_html(html, "text/html; charset=utf-8")
    assert b"/docs" in out and out.index(b"<body>") < out.index(b"\xeb\xb3\xb8")
    png = b"\x89PNG <body> not really"
    assert docs_page.adapt_html(png, "image/png") == png


def test_page_without_download_button_unharmed(hub):
    html = "<html><body><h1>제목</h1></body></html>".encode()
    out = docs_page.adapt_html(html, "text/html; charset=utf-8")
    assert "제목".encode() in out and b"/docs" in out


def test_bar_skipped_when_no_body_tag(hub):
    """못 넣는다고 문서를 안 보여 줄 이유는 없다 — 주입은 편의이지 계약이 아니다."""
    frag = "<div>body 없는 조각</div>".encode()
    assert docs_page.adapt_html(frag, "text/html; charset=utf-8") == frag


def _headers(base, path):
    req = urllib.request.Request(base + path)
    with urllib.request.urlopen(req, timeout=10) as r:
        return dict(r.headers)


def _headers_allow_404(base, path):
    """4xx 에서도 헤더를 본다 — 주입은 실패 응답에도 붙을 수 있다."""
    import urllib.error
    try:
        return _headers(base, path)
    except urllib.error.HTTPError as e:
        return dict(e.headers)


# ── ⑩ 관제소 문서 묶음(#860) ──────────────────────────────────────────
# 굽지 않는 묶음이다 — 모듈 옆 `docs/`(배포 사본이면 그 자리의 `docs`)를 그대로 읽는다.
# 서빙 판정은 브랜드(`esq_docs`)와 같은 원칙이다: **목록 함수 하나**가 낸 이름과 정확히 같을 때만 연다.

@pytest.fixture
def console_docs(hub, tmp_path):
    """관제소 문서 폴더 — 안내 html 하나 + md 둘, 그리고 목록에 오르면 안 되는 것들
    (숨김·`_` 초안·허용 밖 확장자·확장자 붙은 폴더·루트 밖을 가리키는 심링크)."""
    d = tmp_path / "console-docs"
    d.mkdir()
    (d / "guide.html").write_text(
        "<html><head><title>조정자 &amp; 안내</title></head>"
        "<body>흐름도</body></html>", encoding="utf-8")
    (d / "b.md").write_text("# 둘째 **굵게** `코드`\n\n본문 **b**\n", encoding="utf-8")
    (d / "a.md").write_text("머리 없는 문서\n\n본문 a\n", encoding="utf-8")
    (d / ".hidden.md").write_text("# 숨김\n", encoding="utf-8")
    (d / "_draft.md").write_text("# 초안\n", encoding="utf-8")
    (d / "notes.txt").write_text("텍스트\n", encoding="utf-8")
    (d / "dir.md").mkdir()
    secret = tmp_path / "secret.md"
    secret.write_text("# 비밀\n", encoding="utf-8")
    os.symlink(secret, d / "leak.md")
    return d


def test_console_docs_list_html_first_then_md_by_name(console_docs, monkeypatch):
    """안내(html)가 맨 위, md 는 파일명 순 — 읽으러 오는 사람이 먼저 찾는 게 안내다.

    `listdir` 순서는 파일시스템마다 다르다(tmpfs 는 생성 역순이라 a·b 가 저절로 정렬돼
    「파일명 순」 절반이 빈 통과였다). 정렬과도 그 역과도 다른 순서를 준다."""
    real = os.listdir
    monkeypatch.setattr(docs_page.os, "listdir", lambda p: (
        ["b.md", "guide.html", "a.md"] if p == docs_page.CONSOLE_DIR else real(p)))
    assert [r["name"] for r in docs_page.console_docs()] == ["guide.html", "a.md", "b.md"]


def test_console_docs_skip_what_is_not_a_document(console_docs):
    """심링크는 대상이 어디든 뺀다 — 폴더 안의 링크는 문서가 아니라 통로다(머리말 ①)."""
    names = {r["name"] for r in docs_page.console_docs()}
    for bad in (".hidden.md", "_draft.md", "notes.txt", "dir.md", "leak.md"):
        assert bad not in names, bad


def test_console_doc_titles(console_docs):
    titles = {r["name"]: r["title"] for r in docs_page.console_docs()}
    assert titles["guide.html"] == "조정자 & 안내"       # html 은 <title>, 엔티티를 푼다
    assert titles["b.md"] == "둘째 굵게 코드"            # md 는 첫 `# ` 줄, 꾸밈 글자를 뺀다
    assert titles["a.md"] == "a.md"                       # 머리가 없으면 파일명


def test_console_docs_missing_dir_is_empty_not_crash(hub):
    assert docs_page.console_docs() == []                 # `hub` 픽스처는 폴더를 안 만든다


def test_console_html_is_served_as_file(console_docs):
    """html 은 브랜드 문서와 같은 꼴 — 콘솔이 복귀 줄과 문서 CSP 를 얹어 낸다. 공통 CSS 도 목록표도 없는 폴더라 파일
    그대로다(입히는 쪽은 `test_guide_gets_the_common_shell_when_served`)."""
    assert docs_page.fetch("console/guide.html") == (
        "file", docs_page.HTML_TYPE, (console_docs / "guide.html").read_bytes())


@pytest.fixture
def guide_shell(console_docs):
    """안내서 묶음 — 편 둘(하나는 폴더에 없다)과 공통 CSS, 캡처 하나, 열리면 안 되는 이웃들(이슈 #1622)."""
    d = console_docs
    (d / "guide.html").write_text("<html><head><title>안내</title>\n</head>\n<body>\n<main>\n<p>글</p></main></body></html>",
                                  encoding="utf-8")
    (d / "two.html").write_text("<html><head></head><body><main>\n둘</main></body></html>", encoding="utf-8")
    (d / "_guide.css").write_text("main{max-width:880px}\n", encoding="utf-8")
    (d / "index.toml").write_text('[[group]]\nkey = "guide"\nlabel = "쓰는 법"\ndocs = ["two.html", "guide.html", "gone.html"]\n'
                                  'band = ["1 처음", "2 <둘>", "3 없음"]\n', encoding="utf-8")
    img = d / "guide-img" / "guide"
    img.mkdir(parents=True)
    (img / "open-1.webp").write_bytes(b"RIFFwebp")
    (img / "note.txt").write_text("글", encoding="utf-8")
    (img / ".hid.webp").write_bytes(b"x")
    (img / "dir.webp").mkdir()
    os.symlink(img / "open-1.webp", img / "link.webp")
    os.symlink(img, d / "guide-img" / "linked")
    return d


def test_guide_gets_the_common_shell_when_served(guide_shell):
    """CSS 는 `</head>` 앞, 시리즈 띠는 `<main>` 뒤 — 순서와 글자는 목록표, 폴더에 없는 편은 띠에서 빠진다.
    나머지 바이트는 파일 그대로다."""
    kind, ctype, data = docs_page.fetch("console/guide.html")
    raw = (guide_shell / "guide.html").read_text(encoding="utf-8")
    css = "<style>\nmain{max-width:880px}\n</style>\n"
    band = ('<nav class="series" aria-label="관제소 안내 문서">\n<a href="/docs/console/two.html">1 처음</a>\n<b>2 &lt;둘&gt;</b>\n</nav>\n')
    out = data.decode("utf-8")
    assert (kind, ctype) == ("file", docs_page.HTML_TYPE)
    assert out == raw.replace("</head>", css + "</head>").replace("<main>\n", "<main>\n" + band)


def test_guide_still_opens_without_table_or_css(guide_shell):
    raw = (guide_shell / "guide.html").read_bytes()
    (guide_shell / "_guide.css").unlink()
    for broken in ("깨진 = [".encode("utf-8"), "깨진 = 1".encode("cp949"),
                   '[[group]]\nkey = "guide"\nlabel = "x"\ndocs = ["guide.html"]\n'.encode("utf-8")):    # 셋째는 band 가 없다
        (guide_shell / "index.toml").write_bytes(broken)
        assert docs_page.fetch("console/guide.html")[2] == raw, broken


def test_guide_img_root_link_and_fifo_do_not_open(guide_shell, tmp_path):
    """캡처 뿌리가 심링크거나 이름만 `.webp` 인 파이프·폴더면 열지 않고, 연 손잡이를 남기지 않는다."""
    os.mkfifo(guide_shell / "guide-img" / "guide" / "pipe.webp")
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(5):
        assert docs_page.fetch("console/guide-img/guide/pipe.webp") is None
        assert docs_page.fetch("console/guide-img/guide/dir.webp") is None
    assert len(os.listdir("/proc/self/fd")) == before
    (guide_shell / "guide-img").rename(tmp_path / "away")
    os.symlink(tmp_path / "away", guide_shell / "guide-img")
    assert docs_page.fetch("console/guide-img/guide/open-1.webp") is None


def test_guide_capture_is_served(guide_shell):
    assert docs_page.fetch("console/guide-img/guide/open-1.webp") == ("file", "image/webp", b"RIFFwebp")
    with LiveConsole() as c:
        h = _headers(c.base, "/docs/console/guide-img/guide/open-1.webp")
        assert h.get("Content-Type") == "image/webp" and h.get("X-Content-Type-Options") == "nosniff"
        assert c.get("/docs/console/guide-img/guide/..%2f..%2f_guide.css")[0] == 404


@pytest.mark.parametrize("rel", [
    "console/guide-img", "console/guide-img/guide", "console/guide-img/open-1.webp",
    "console/guide-img/guide/nosuch.webp", "console/guide-img/guide/note.txt", "console/guide-img/guide/.hid.webp",
    "console/guide-img/guide/dir.webp", "console/guide-img/guide/link.webp", "console/guide-img/linked/open-1.webp",
    "console/guide-img/../guide.html", "console/guide-img/guide/../../_guide.css", "console/guide-img/guide/open-1.webp/",
    "console/guide-img/guide/open-1.webp\x00", "console/guide-img/guide/open-1.webp\n", "console/guide-img/guide/sub/open-1.webp",
    "console/_guide.css",
])
def test_guide_img_opens_only_plain_webp_in_place(rel, guide_shell):
    assert docs_page.fetch(rel) is None


def test_console_md_is_rendered_in_console_shell(console_docs):
    """md 는 글자 그대로가 아니라 렌더해서, 관제소 셸 안(문서 메뉴 활성)에 낸다."""
    kind, html = docs_page.fetch("console/b.md")
    assert kind == "page"
    assert "<title>관제소 · 둘째 굵게 코드</title>" in html
    assert "본문 <b>b</b>" in html
    assert "<h3>둘째" not in html                         # 첫 머리는 페이지 제목과 겹친다
    assert 'class="chip on" href="/docs"' in html
    # 원문·이력은 코드 화면이 갖는다 — 거기로 잇는다.
    assert 'href="/code/claude/main/blob/tools/watchdog/docs/b.md"' in html


def test_console_md_carries_the_ask_panel(console_docs):
    """여기서 묻기(이슈 #20628) — md 본문 카드만 읽는 칸이고, 단추는 돌아가는 줄 밖에 선다. 폰은 ＋ 의 「이 화면」 칸이 그 단추를 대신 누른다."""
    html = docs_page.fetch("console/b.md")[1]
    assert '<div class="card" data-ask="docs">' in html and html.count("data-ask=") == 1
    assert html.count('data-pact="ask"') == 1 and 'data-fab-pact="ask"' in html
    assert 'data-here-face="docs"' in html
    nav = html[html.index('class="dm-meta"'):]
    assert "askopen" not in nav[:nav.index("</div>")]


def test_html_docs_and_hub_have_no_ask_panel(console_docs):
    guide = docs_page.fetch("console/guide.html")[2]
    for body in (guide.decode("utf-8"), docs_page.render_index()):
        assert "data-ask=" not in body and 'data-pact="ask"' not in body and "data-here-face" not in body


@pytest.mark.parametrize("self_repo, href", [
    (("claude", "tools/watchdog"), "/code/claude/main/blob/tools/watchdog/docs/b.md"),
    (("watchdog", ""), "/code/watchdog/main/blob/docs/b.md"),
])
def test_console_md_source_link_follows_self_repo(console_docs, monkeypatch, self_repo, href):
    """원문 링크는 관제소가 든 저장소(`config.SELF_REPO`, 이슈 #2294 판 A)로 짓는다 — 지금 자리와 레포 뿌리 둘."""
    import config
    monkeypatch.setattr(config, "SELF_REPO", self_repo)
    _kind, html = docs_page.fetch("console/b.md")
    assert f'href="{href}"' in html and "원문·이력은 코드 화면" in html
    assert docs_page.tree_href() == href.replace("/blob/", "/tree/").rsplit("/", 1)[0]
    assert docs_page.src_key("b.md") == "f:" + href[len("/code/"):].replace("/main/blob/", ":", 1)


def test_console_md_without_self_repo_has_no_source_link(console_docs, monkeypatch):
    """관제소가 든 저장소를 못 찾았으면(`("", "")` — 등록에 없는 자리) 원문 링크를 빼고 그린다."""
    import config
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    kind, html = docs_page.fetch("console/b.md")
    assert kind == "page" and "본문 <b>b</b>" in html
    assert "원문·이력은 코드 화면" not in html and "/code/" not in html
    assert docs_page.src_href("b.md") == "" and docs_page.tree_href() == "" and docs_page.src_key("b.md") is None


@pytest.mark.parametrize("rel", [
    "console/nosuch.md", "console/notes.txt", "console/_draft.md",
    "console/.hidden.md", "console/leak.md", "console/dir.md",
    "console/sub/b.md", "console/../secret.md", "console/./b.md",
    "console/b.md/", "console/guide.html/", "console/b.md\x00",
    "console/b.md\r\nSet-Cookie: x",
])
def test_console_outside_the_list_is_404(rel, console_docs):
    assert docs_page.fetch(rel) is None


def test_console_open_does_not_follow_a_link_swapped_in(console_docs, monkeypatch):
    """목록 판정과 여는 순간 사이에 파일이 링크로 바뀐 경우 — 여는 쪽(`O_NOFOLLOW`)이 막는다.
    목록은 이미 심링크를 빼므로, 목록이 그 이름을 냈다고 치고 여는 갈래만 잰다."""
    monkeypatch.setattr(docs_page, "console_docs", lambda: [
        {"name": "leak.md", "kind": "md", "title": "leak.md"}])
    assert docs_page.fetch("console/leak.md") is None


def test_console_md_bom_does_not_hide_the_title(console_docs):
    """BOM 이 붙은 md — 제목을 찾고, 그 머리가 본문에 글자로 남지 않는다."""
    (console_docs / "bom.md").write_bytes("\ufeff# 비오엠 제목\n\n본문\n".encode("utf-8"))
    assert {r["name"]: r["title"] for r in docs_page.console_docs()}["bom.md"] == "비오엠 제목"
    kind, html = docs_page.fetch("console/bom.md")
    assert kind == "page" and "<title>관제소 · 비오엠 제목</title>" in html
    assert "# 비오엠" not in html


def test_console_md_heading_past_8kb_stays_in_body(console_docs):
    """제목은 앞 8KB 에서 찾는다 — 첫 머리가 그 뒤면 제목은 파일명이고, 그 머리는 본문에 남는다
    (목록 제목으로 안 쓰인 머리를 지우면 그 절 이름만 소리 없이 사라진다)."""
    (console_docs / "deep.md").write_text("본문 줄\n" * 2000 + "# 부록\n\n부록 본문\n",
                                          encoding="utf-8")
    assert {r["name"]: r["title"] for r in docs_page.console_docs()}["deep.md"] == "deep.md"
    kind, html = docs_page.fetch("console/deep.md")
    assert kind == "page" and '<h3 id="부록">부록</h3>' in html


@pytest.mark.parametrize("rel", ["console", "console/"])
def test_console_bundle_root_goes_back_to_hub(rel, console_docs):
    """묶음 목록은 허브 카드다 — 따로 목차 화면이 없다. Location 은 상수다(머리말 ②)."""
    assert docs_page.fetch(rel) == ("redirect", "/docs")


def test_console_card_says_where_it_looked_when_empty(hub):
    """못 읽으면 숨기지 않고 어디를 봤는지 말한다 — 없는 카드는 장애로 안 보인다."""
    html = docs_page.render_index()
    assert 'id="console"' in html and docs_page.CONSOLE_DIR in html


def test_live_console_bundle(console_docs):
    """`do_GET` 분기를 지나가며 — html 은 문서 CSP·복귀 줄, md 는 콘솔 셸."""
    import console
    with LiveConsole() as c:
        h = _headers(c.base, "/docs/console/guide.html")
        assert h.get("Content-Security-Policy") == console.DOCS_CSP
        st, body = c.get("/docs/console/guide.html")
        assert st == 200 and "흐름도" in body and "문서 허브" in body
        st, body = c.get("/docs/console/b.md")
        assert st == 200 and "<title>관제소 · 둘째 굵게 코드</title>" in body
        assert c.get("/docs/console/nosuch.md")[0] == 404
        assert c.get("/docs/console/leak.md")[0] == 404
        assert c.get("/docs/console/b.md%00")[0] == 404
        st, loc, _b = c.get_raw("/docs/console")
        assert st == 302 and loc == "/docs"


# ── 폰 뒤로 단추(이슈 #20200 판 1 작업 3) ───────────────────────────────

def test_docs_html_bar_has_stage_and_back_button():
    bar = docs_page._bar().decode("utf-8")
    assert 'data-stage="2" data-parent="/docs"' in bar
    first = re.search(r"<a\b[^>]*>", bar).group(0)
    assert 'class="stg-back"' in first and 'href="/docs"' in first and "data-stage-back" in first
    assert "<svg" in bar and "msr" not in bar            # 아이콘 폰트가 없는 창 — 인라인 SVG
    assert 'aria-label="뒤로 — ' in first
    # 지금 링크(허브·관제소)는 그대로, 뒤로 단추가 맨 앞이다
    assert bar.index("stg-back") < bar.index("문서 허브") < bar.index("관제소")
    assert "a.stg-back[data-stage-back]{display:none}" in bar


def test_docs_html_bar_keeps_return_line_with_origin():
    bar = docs_page._bar(("/merge", "머지 큐")).decode("utf-8")
    assert "data-back" in bar and "머지 큐 화면으로" in bar
    assert bar.index("stg-back") < bar.index("머지 큐 화면으로")


def test_docs_html_runs_stageback(hub):
    raw = b"<html><body><p>D</p></body></html>"
    for ref in (None, "https://h/merge"):
        out = docs_page.adapt_html(raw, docs_page.HTML_TYPE, referer=ref).decode("utf-8")
        assert "wd.stage.names" in out and out.index("data-stage-back") < out.index("wd.stage.names")


def test_docs_html_bar_under_relay_prefix(hub, monkeypatch):
    import config
    monkeypatch.setattr(config, "base_path", lambda: "/watchdog/c/alice")
    out = docs_page.adapt_html(b"<html><body>x</body></html>", docs_page.HTML_TYPE).decode("utf-8")
    assert 'data-parent="/docs"' in out and 'class="stg-back" href="/watchdog/c/alice/docs"' in out
    assert out.index('window.WD_BASE="/watchdog/c/alice"') < out.index("wd.stage.names")


def test_console_md_relative_links_resolve(console_docs, monkeypatch):
    """문서 속 상대 링크(이슈 #20234) — 같은 묶음 문서는 문서 화면, 그 밖 저장소 파일은 코드 화면, 못 찾으면 글자."""
    import config
    import textlinks
    monkeypatch.setattr(config, "SELF_REPO", ("watchdog", ""))
    seen = []
    monkeypatch.setattr(textlinks, "path_url",
                        lambda p, line=None: seen.append(p) or ("/code/watchdog/main/blob/" + p if p == "GLOSSARY.md" else None))
    (console_docs / "a.md").write_text(
        "[`b.md`](b.md#절) 「절」, [안내](guide.html), [용어](../GLOSSARY.md), [없음](../nope.md), "
        "[밖](../../etc/passwd), [숨김](.hidden.md)\n", encoding="utf-8")
    _kind, html = docs_page.fetch("console/a.md")
    assert '<a href="/docs/console/b.md#절"><code>b.md</code></a> 「절」' in html
    assert '<a href="/docs/console/guide.html">안내</a>' in html
    assert '<a href="/code/watchdog/main/blob/GLOSSARY.md">용어</a>' in html
    assert "[없음](../nope.md)" in html and "[밖](../../etc/passwd)" in html and "[숨김](.hidden.md)" in html
    # 저장소 경로로 풀어 묻는다(`docs/../nope.md` → `nope.md`). 저장소 밖(`../../`)은 묻지도 않는다 — 글 조각 링크
    # (`textlinks.html`)는 `path_href` 로 따로 묻는다.
    assert {"GLOSSARY.md", "nope.md", "docs/.hidden.md"} <= set(seen) and "etc/passwd" not in seen


def test_console_md_relative_links_get_base_prefix_once(console_docs, monkeypatch):
    """접두(`config.BASE_PATH`)는 `mdrender` 가 한 번만 붙인다 — 문서 화면·코드 화면 두 갈래 다."""
    import config
    import textlinks
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    monkeypatch.setattr(config, "SELF_REPO", ("watchdog", ""))
    monkeypatch.setattr(textlinks, "path_url", lambda p, line=None: "/code/watchdog/main/blob/" + p if p == "GLOSSARY.md" else None)
    (console_docs / "a.md").write_text("[`b.md`](b.md) [용어](../GLOSSARY.md)\n", encoding="utf-8")
    _kind, html = docs_page.fetch("console/a.md")
    assert '<a href="/wd/docs/console/b.md"><code>b.md</code></a>' in html
    assert '<a href="/wd/code/watchdog/main/blob/GLOSSARY.md">용어</a>' in html


def test_html_opened_directly_boots_the_phone_shell():
    """바로 연 html 문서도 폰 껍데기로 갈아탄다(이슈 #20769) — 부트는 `<body>` 바로 뒤이고, 서버가 싣지 않기로 한 요청에는 없다."""
    import ui
    raw = b"<html><body>x</body></html>"
    boot = f"<body><script>{ui.STAGEBOOT_JS}</script>"
    ui.set_stage_boot(True)
    try:
        on = docs_page.adapt_html(raw, docs_page.HTML_TYPE).decode("utf-8")
    finally:
        ui.set_stage_boot(False)
    assert boot in on
    assert ui.STAGEBOOT_JS not in docs_page.adapt_html(raw, docs_page.HTML_TYPE).decode("utf-8")

"""관제소 문서 절 가르기와 절 주소(`docsections`, 이슈 #1619 — #1611 설계 4.2·6.1, 판단 기록 결정 12·19·33·38).

판 1 의 허브·md 화면과 판 2 의 색인기가 같은 함수를 쓴다. 여기 그물은 규칙(펜스 안 `#`, `###` 의 윗 절, 같은 글자 머리의
번호, 안내서 `<h2>` 가르기), md 화면의 id 가 같은 주소를 내는지, 문서 네 편이 이미 건 닻 28곳이 살아 있는지, 그리고 이 판이
`mdrender` 의 기본 출력을 한 글자도 안 바꿨는지를 잰다.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docs_page  # noqa: E402
import docsections  # noqa: E402
import mdrender  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(WD, "docs")


# ── 주소 ──────────────────────────────────────────────────────────────────

def test_slug_is_github_shaped():
    assert docsections.slug("무엇이 어디서 일하나") == "무엇이-어디서-일하나"
    assert docsections.slug("vendor 구성 (tools/mangru)") == "vendor-구성-toolsmangru"
    assert docsections.slug("Chrome 쪽 스위치로 해 본 것") == "chrome-쪽-스위치로-해-본-것"
    assert docsections.slug("a_b-c  d") == "a_b-c--d"          # 빈칸 하나가 붙임표 하나


def test_slugger_numbers_repeats_like_github():
    sl = docsections.Slugger()
    assert [sl("그물"), sl("그물"), sl("그물"), sl("그물-1")] == ["그물", "그물-1", "그물-2", "그물-1-1"]


# ── md 가르기 ─────────────────────────────────────────────────────────────

MD = """# 제목

머리말

## 하나

글 하나

```bash
# 펜스 안 주석은 머리가 아니다
## 이것도 아니다
```

### 하나의 아래

#### 더 깊은 머리

깊은 글

## 그물

## 그물

| ## 표 | 머리 |
|---|---|
| a | b |
"""


def test_split_md_cuts_at_h2_h3_and_skips_fences():
    secs = docsections.split_md(MD)
    assert [(s.level, s.heading, s.anchor, s.parent) for s in secs] == [
        (2, "하나", "하나", ""),
        (3, "하나의 아래", "하나의-아래", "하나"),        # 윗 절 이름(결정 38)
        (2, "그물", "그물", ""),
        (2, "그물", "그물-1", ""),                       # 같은 글자는 번호로 가른다(결정 19)
    ]
    assert "펜스 안 주석은 머리가 아니다" in secs[0].text   # 펜스 안 `#` 줄은 앞 절의 글이다
    assert "더 깊은 머리" in secs[1].text and "깊은 글" in secs[1].text   # `####` 는 앞 절에 든다


def test_split_md_heading_text_drops_inline_marks():
    secs = docsections.split_md("## `watchdog` **명령** [링크](https://x)\n")
    assert secs[0].heading == "watchdog 명령 링크" and secs[0].anchor == "watchdog-명령-링크"


def test_md_lead_is_first_paragraph_without_marks():
    text = "# 제목\n\n> 첫 줄 **굵게** [링크](#닻)\n> 둘째 줄\n\n둘째 문단\n"
    assert docsections.md_lead(text) == "첫 줄 굵게 링크 둘째 줄"
    assert docsections.md_lead("# 제목\n\n## 절\n\n| a | b |\n") == ""


# ── html 안내서 가르기 ─────────────────────────────────────────────────────

HTML = """<html><head><title>안내</title></head><body>
<p class="lede">첫 <b>문단</b> &amp; 설명</p>
<h2 id="before">시작하기 전에</h2><p>준비</p>
<h3>적용 확인</h3><p>확인 글</p>
<h2 id="how">하는 일</h2><p>설명 <img src="data:image/webp;base64,AAAA"></p>
<h2>id 없는 절</h2><p>끝</p>
</body></html>"""


def test_split_html_cuts_at_h2_with_its_id():
    secs = docsections.split_html(HTML)
    assert [(s.level, s.heading, s.anchor) for s in secs] == [
        (2, "시작하기 전에", "before"), (2, "하는 일", "how"), (2, "id 없는 절", "id-없는-절")]
    assert "적용 확인" in secs[0].text and "확인 글" in secs[0].text   # `<h3>` 는 앞선 `<h2>` 에 든다
    assert "base64" not in secs[1].text
    assert docsections.html_lead(HTML) == "첫 문단 & 설명"


def test_doc_info_is_cached_by_file_signature(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("# a\n\n## 하나\n", encoding="utf-8")
    one = docsections.doc_info(str(p))
    assert one is docsections.doc_info(str(p))        # 같은 서명이면 다시 가르지 않는다
    p.write_text("# a\n\n## 하나\n\n## 둘째 절\n", encoding="utf-8")
    assert [s.heading for s in docsections.doc_info(str(p)).sections] == ["하나", "둘째 절"]
    assert docsections.doc_info(str(tmp_path / "없다.md")) == docsections.DocInfo([], "")


# ── 실제 문서 ────────────────────────────────────────────────────────────

ANCHOR_LINKS = {"install-app.md": 13, "ntfy-channel.md": 6, "mangru.md": 5, "icons.md": 4}


def test_the_28_existing_anchor_links_resolve():
    """md 네 편이 「읽는 길」 표에서 이미 건 `[글](#닻)` 28곳이 모두 제 머리 id 에 닿는다(결정 19). 렌더된 문서 화면의
    id 로 잰다 — 링크가 실제로 걸리는지(`<a href="#…">`)도 같이 본다."""
    total = 0
    for name, n in ANCHOR_LINKS.items():
        with open(os.path.join(DOCS, name), encoding="utf-8") as f:
            text = f.read()
        links = re.findall(r"\[[^\]]+\]\(#([^)\s]+)\)", text)
        assert len(links) == n, name
        page = docs_page._render_md({"name": name, "title": docs_page._md_title_at(text.split("\n"))[1]}, text)
        ids = set(re.findall(r'<h\d id="([^"]+)"', page))
        assert [a for a in links if a not in ids] == [], name
        hrefs = re.findall(r'<a href="#([^"]+)">', page)
        assert all(a in hrefs for a in links), name
        total += n
    assert total == 28


def test_md_page_ids_match_the_splitter_for_every_doc():
    """문서 화면의 머리 id 와 절 가르기의 주소가 같다 — 허브의 절 링크와 판 2 의 검색 결과가 그 절에 닿는 근거다."""
    for name in sorted(os.listdir(DOCS)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(DOCS, name), encoding="utf-8-sig") as f:
            text = f.read()
        title = docs_page._md_title_at(text.split("\n"))[1] or name
        page = docs_page._render_md({"name": name, "title": title}, text)
        ids = re.findall(r'<h\d id="([^"]+)"', page)
        assert len(ids) == len(set(ids)), name
        import html as _h
        ids = {_h.unescape(i) for i in ids}
        missing = [s.anchor for s in docsections.split_md(text) if s.anchor not in ids]
        assert missing == [], (name, missing[:5])


# ── mdrender 기본 출력 ─────────────────────────────────────────────────────

SAMPLE = """# 제목 **굵게**

머리말 [읽는 길](#이-문서를-읽는-길) 과 [밖](https://example.com/a).

## 이 문서를 읽는 길

| 하려는 일 | 읽을 곳 |
|---|---|
| 깐다 | [설치](#설치) |

### 설치 `bin/x`

```bash
# 펜스 안 주석
## 이것도 머리가 아니다
```

#### 깊은 머리

- 목록 [a](#b)
1. 번호

> 인용 [c](#d)

## 설치
## 설치
"""

# 이 판 앞 코드(8b39125a1)의 `mdrender.md_html(SAMPLE)` 출력 그대로 — 이슈·리포트·회의록·메일이 보는 기본 출력이다.
SAMPLE_OUT = (
    '<div class="md"><h3>제목 <b>굵게</b></h3><p>머리말 [읽는 길](#이-문서를-읽는-길) 과 <a href="https://example.com/a"'
    ' target="_blank" rel="noopener">밖</a>.</p><h4>이 문서를 읽는 길</h4><div class="mdt"><table><thead><tr><th>하려는 일'
    '</th><th>읽을 곳</th></tr></thead><tbody><tr><td>깐다</td><td>[설치](#설치)</td></tr></tbody></table></div><h5>설치 '
    '<code>bin/x</code></h5><pre><code># 펜스 안 주석\n## 이것도 머리가 아니다</code></pre><h6>깊은 머리</h6><ul><li>목록 '
    '[a](#b)</li></ul><ol><li>번호</li></ol><blockquote>인용 [c](#d)</blockquote><h4>설치</h4><h4>설치</h4></div>')


def test_mdrender_default_output_is_unchanged():
    assert mdrender.md_html(SAMPLE) == SAMPLE_OUT
    assert 'id="' not in mdrender.md_html(SAMPLE, email=True)
    assert '<a href="#' not in mdrender.md_html(SAMPLE, email=True)


def test_mdrender_anchors_opt_in_adds_ids_and_local_links():
    sl = docsections.Slugger()
    out = mdrender.md_html(SAMPLE, anchors=lambda raw: sl(docsections.plain_heading(raw)))
    assert '<h4 id="이-문서를-읽는-길">' in out and '<h5 id="설치-binx">' in out
    assert '<h4 id="설치">설치</h4><h4 id="설치-1">설치</h4>' in out
    for a in ("이-문서를-읽는-길", "설치", "b", "d"):
        assert f'<a href="#{a}">' in out, a                # 문단·표·목록·인용 어디서든
    assert '# 펜스 안 주석' in out and 'id="이것도' not in out
    # 닻 안의 글자는 이스케이프를 지난 그대로다 — 속성을 깨고 나갈 수 없다
    evil = mdrender.md_html('[x](#a"onmouseover=y)', anchors=lambda raw: "")
    assert 'href="#a&quot;onmouseover=y"' in evil


def test_anchor_link_not_made_inside_inline_code():
    """#1619 리뷰 Minor 2 — 인라인 코드 안의 `[글](#닻)` 은 예시 글자라 링크가 아니다."""
    import mdrender
    out = mdrender._md_inline("see `[글](#닻)` and [x](#y)", local=True)
    assert "<code>[글](#닻)</code>" in out
    assert '<a href="#y">x</a>' in out


def test_h2_id_attr_ignores_data_id():
    """#1619 리뷰 Minor 3 — `data-id=` 는 머리의 id 가 아니다."""
    assert docsections._ID_ATTR.search('<h2 data-id="x" id="real">').group(1) == "real"

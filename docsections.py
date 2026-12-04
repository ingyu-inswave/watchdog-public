"""관제소 문서의 절 가르기와 절 주소(이슈 #1611 설계 4.2·6.1, 판 1 이슈 #1619).

**한 규칙, 여러 손님.** 판 1 의 `/docs` 허브(행의 절 수, 안내서 절 링크, 절 머리 거르기)와 md 문서 화면(머리글
id, 머리의 절 목록)이 이 모듈을 부르고, 판 2 의 본문 색인기(`indexer` 의 `docs` 원천)가 **같은 함수를 그대로**
부른다. 허브의 「절」 칸과 검색에 서는 절이 같은 수여야 하므로(판단 기록 결정 33) 가르기와 주소를 다른 곳에
다시 짓지 마라.

규칙:

- md: `##` 와 `###` 에서 자른다. 더 깊은 머리글(`####`~)은 앞선 절의 글에 든다. 첫 `##` 앞(제목과 머리말)은
  절이 아니다. 머리글 판정은 렌더러(`mdrender.md_html`)와 **같다** — 줄 앞뒤 공백을 걷고 `mdrender.HEADING_RE`
  로 보고, 펜스(```) 안의 `#` 줄은 머리글이 아니며, 다음 줄이 표 구분행이면 그 줄은 표 머리행이다. 렌더러와
  갈리면 문서 화면의 id 와 여기서 낸 주소가 어긋난다(`tests/test_docsections.py` 가 실제 문서로 대조한다).
- html 안내서: `<h2>` 에서 자르고 그 `id` 를 주소로 그대로 쓴다. `<h3>` 는 앞선 `<h2>` 에 든다(설계 6.1).
  id 가 없는 `<h2>` 는 머리 글자로 주소를 만든다.
- 절 주소(`slug`, `Slugger`): GitHub 꼴(판단 기록 결정 19) — 글자·숫자·밑줄·붙임표·빈칸만 남기고 소문자로,
  빈칸은 붙임표로. 한 문서에 같은 글자가 또 나오면 둘째부터 `-1`, `-2` 를 붙인다. 번호는 **모든 단의 머리글**
  (`#` 제목 포함)을 문서 순서로 세어 붙인다 — GitHub 와 같고, md 문서 네 편이 이 꼴로 이미 링크를 걸고 있다.

`Section` 의 칸: `level`(2 또는 3), `heading`(꾸밈 표식을 뗀 머리 글자), `anchor`(주소), `parent`(`###` 절이면
윗 `##` 절의 머리 글자, 아니면 빈 값 — 결정 38), `text`(절의 글. md 는 머리글 줄을 뺀 원문, html 은 태그를
걷은 평문 — 색인에 실을 때는 `indexer.clean_text` 를 지난다).

`doc_info(path)` 는 파일 서명 `(mtime_ns, size, ino)`(`indexer._file_sig` 와 같은 값)으로 결과를 쥔다 — 허브가
요청마다 400KB 문서 둘을 다시 가르지 않는다.
"""
import collections
import html
import os
import re
import threading
import unicodedata

import mdrender

Section = collections.namedtuple("Section", "level heading anchor parent text")
DocInfo = collections.namedtuple("DocInfo", "sections lead")

# 머리 글자의 인라인 꾸밈 — 링크는 글자만 남기고, 강조·코드 표식은 뗀다(GitHub 는 렌더된 글자로 주소를 만든다).
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_H2 = re.compile(r"<h2\b([^>]*)>(.*?)</h2\s*>", re.S | re.I)
_ID_ATTR = re.compile(r"""(?<![\w-])id\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
_FIRST_P = re.compile(r"<p\b[^>]*>(.*?)</p\s*>", re.S | re.I)
_BODY_OPEN = re.compile(r"<body\b[^>]*>", re.I)


def plain_heading(raw):
    """md 머리 줄의 글자(`#` 뒤) → 화면과 주소에 쓸 글자. 링크는 글자만, `*`·백틱은 뗀다, 공백은 하나로."""
    s = _LINK.sub(r"\1", str(raw or ""))
    s = s.replace("*", "").replace("`", "")
    return " ".join(s.split())


def slug(text):
    """GitHub 꼴 주소 바탕(번호 붙이기 전) — 글자·숫자·밑줄·붙임표·빈칸만 남기고 소문자, 빈칸은 붙임표."""
    out = []
    for ch in str(text or "").lower():
        if ch.isalnum() or ch in "_- " or unicodedata.category(ch).startswith("M"):
            out.append(ch)
    return "".join(out).replace(" ", "-")


class Slugger:
    """한 문서 안의 주소 짓기 — 같은 바탕이 또 나오면 `-1`, `-2`(github-slugger 와 같은 셈)."""

    def __init__(self):
        self._seen = {}

    def __call__(self, text):
        base = slug(text)
        out = base
        while out in self._seen:
            self._seen[base] += 1
            out = f"{base}-{self._seen[base]}"
        self._seen[out] = 0
        return out


def md_headings(text):
    """md 의 머리글 전부 — [(줄 번호, 단, 원래 글자)]. 판정은 `mdrender.md_html` 과 같다(머리말)."""
    lines = str(text or "").split("\n")
    out = []
    fenced = False
    for i, raw in enumerate(lines):
        s = raw.strip()
        if s.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not s:
            continue
        if "|" in s and i + 1 < len(lines) and mdrender.md_is_sep(lines[i + 1]):
            continue   # 표 머리행 — 렌더러가 표로 낸다
        m = mdrender.HEADING_RE.match(s)
        if m:
            out.append((i, len(m.group(1)), m.group(2)))
    return out


def split_md(text):
    """md 한 편 → [Section]. `##`·`###` 에서 자르고 더 깊은 머리글은 앞선 절에 든다."""
    lines = str(text or "").split("\n")
    heads = md_headings(text)
    sl = Slugger()
    anchors = [sl(plain_heading(h[2])) for h in heads]
    cuts = [(k, h) for k, h in enumerate(heads) if h[1] in (2, 3)]
    out = []
    parent = ""
    for n, (k, (line, level, raw)) in enumerate(cuts):
        end = cuts[n + 1][1][0] if n + 1 < len(cuts) else len(lines)
        heading = plain_heading(raw)
        if level == 2:
            parent = heading
        out.append(Section(level, heading, anchors[k], parent if level == 3 else "",
                           "\n".join(lines[line + 1:end]).strip("\n")))
    return out


def html_plain(s):
    """HTML → 평문 — 색인기의 `indexer.html_plain`(script·style·주석을 걷고 태그를 공백으로, 실체참조를 푼다)에 공백
    접기를 더했다. 안내서의 base64 캡처는 `<img>` 태그와 함께 떨어진다. 색인기는 판 2 에서 이 모듈을 import 하므로
    여기서는 부를 때 import 한다(머리에서 서로 import 하면 순환이다)."""
    import indexer
    return " ".join(indexer.html_plain(s).split())


def split_html(text):
    """html 안내서 한 편 → [Section]. `<h2>` 에서 자르고 그 id 를 쓴다. `<h3>` 는 앞선 `<h2>` 의 글에 든다."""
    text = str(text or "")
    hs = list(_H2.finditer(text))
    sl = Slugger()
    out = []
    for n, m in enumerate(hs):
        heading = html_plain(m.group(2))
        idm = _ID_ATTR.search(m.group(1))
        given = next((g for g in idm.groups() if g is not None), "") if idm else ""
        anchor = html.unescape(given) if given else sl(heading)
        end = hs[n + 1].start() if n + 1 < len(hs) else len(text)
        out.append(Section(2, heading, anchor, "", html_plain(text[m.end():end])))
    return out


def md_lead(text):
    """md 의 한 줄 설명(결정 37) — 제목 뒤 첫 문단. 빈 줄까지 이어진 줄을 합치고, 머리·표·코드 블록은 건너뛰고,
    인용·목록 표식과 링크·강조 표식을 뗀다. 없으면 빈 값."""
    para = []
    fenced = False
    for raw in str(text or "").split("\n"):
        s = raw.strip()
        if s.startswith("```"):
            fenced = not fenced
            if para:
                break
            continue
        if fenced:
            continue
        if not s or s.startswith("#") or s.startswith("|") or s.startswith("<!--"):
            if para:
                break
            continue
        if para and re.match(r"^([-*]|\d{1,3}[.)])\s+", s):
            break
        para.append(re.sub(r"^(>\s*|[-*]\s+|\d{1,3}[.)]\s+)", "", s))
    return plain_heading(" ".join(para))


def html_lead(text):
    """html 안내서의 한 줄 설명(결정 37) — `<body>` 뒤 첫 `<p>` 의 글자."""
    text = str(text or "")
    b = _BODY_OPEN.search(text)
    m = _FIRST_P.search(text, b.end() if b else 0)
    return html_plain(m.group(1)) if m else ""


def split(name, text):
    """이름의 확장자로 가른다 — `.md` 는 `split_md`, `.html` 은 `split_html`, 나머지는 빈 목록."""
    ext = os.path.splitext(str(name))[1].lower()
    if ext == ".md":
        return split_md(text)
    if ext == ".html":
        return split_html(text)
    return []


def lead(name, text):
    ext = os.path.splitext(str(name))[1].lower()
    if ext == ".md":
        return md_lead(text)
    if ext == ".html":
        return html_lead(text)
    return ""


def _sig(path):
    """`indexer._file_sig` — `(mtime_ns, size, ino)`, 못 재면 None. 부를 때 import 하는 까닭은 `html_plain` 과 같다."""
    import indexer
    sig = indexer._file_sig(path)
    return tuple(sig) if sig else None


_CACHE = {}
_LOCK = threading.Lock()


def doc_info(path):
    """파일 하나의 `DocInfo(sections, lead)` — 서명이 같으면 쥔 값을 낸다. 못 읽으면 `DocInfo([], "")`(행은
    선다: 제목은 `_doc_title` 규칙, 설명은 빈칸, 절 0 — 판단 기록 11절)."""
    sig = _sig(path)
    with _LOCK:
        hit = _CACHE.get(path)
        if hit is not None and sig is not None and hit[0] == sig:
            return hit[1]
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            text = f.read().decode("utf-8-sig", "replace")
    except (OSError, ValueError):
        return DocInfo([], "")
    name = os.path.basename(path)
    info = DocInfo(split(name, text), lead(name, text))
    if sig is not None:
        with _LOCK:
            _CACHE[path] = (sig, info)
    return info

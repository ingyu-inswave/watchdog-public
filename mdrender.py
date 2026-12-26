"""마크다운 미니 렌더러 — 이슈 본문·리포트·회의록·세션 턴이 같이 쓰는 핵심 부품.

`ai_sessions`(mangru 플러그인)에 있던 것을 2단계 판 B 가 올렸다. 핵심 모듈 아홉과
플러그인 셋이 이 한 벌을 쓴다."""
import html
import re

import textlinks
import ui


# ── markdown — escape-first 미니 렌더러 ────────────────────────────────────
# 외부 라이브러리를 안 쓰는 이유는 ui.py 와 같다(VPN 안 오프라인 동작·표준 lib 만).
# 원격 유래 텍스트이므로 **모든 경로가 ui.esc 를 먼저** 지나고, 그 뒤에 우리가
# 만든 태그만 끼워 넣는다 — 이스케이프가 곧 토큰 방어선이라는 원칙 그대로다.

_MD_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_MD_ITAL_RE = re.compile(r"\*([^*\n]+)\*")
_STAR = "\x00"     # 코드 조각 안 `*` 의 자리표
# http(s) 만 링크로 — javascript: 등은 규칙상 애초에 안 잡힌다
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
# 문서 화면만 켜는 같은 문서 안 닻 링크(`[글](#닻)`, 이슈 #1619) — `anchors` 를 줄 때만 건다. 이스케이프를 지난
# 글자 위에서 맞추므로 닻 안의 `"`·`<` 는 이미 실체참조다. 새 탭이 아니다(같은 문서 안 이동).
_MD_ANCHOR_RE = re.compile(r"\[([^\]]+)\]\((#[^)\s]+)\)")
# 문서 화면만 켜는 상대 링크(`[글](console-screens.md)`·`[글](../GLOSSARY.md#절)`, 이슈 #20234) — `links` 고리가 행선지를
# 정한다. 글 칸은 인라인 코드를 품을 수 있다(`[`이름`](경로)` — 문서가 파일 이름을 코드 글씨로 쓴다). 맨 앞이 `#`·`/` 이거나
# 주소 꼴(`이름:`)인 행선지는 이 규칙이 아니다.
_MD_REL_RE = re.compile(r"\[([^\]]+)\]\(((?![#/])(?![A-Za-z][A-Za-z0-9+.-]*:)[^)\s]+)\)")
# 세 링크 꼴마다 (글 칸이 끝나는 자리 `](…` 의 머리, 위 정규식) — `_sub_links` 가 머리부터 찾는다
_LINKS = _HTTP, _ANCHOR, _REL = tuple((re.compile(r"\]\(" + head), rx) for head, rx in (
    ("https?://", _MD_LINK_RE), ("#", _MD_ANCHOR_RE), (r"(?![#/])(?![A-Za-z][A-Za-z0-9+.-]*:)", _MD_REL_RE)))
_LINK_STOP_RE = re.compile(r"[)\s]")
# 머리글 줄(줄 앞뒤 공백을 걷은 뒤 본다). 공개 이름 — 절 가르기(`docsections.md_headings`)가 같은 판정을 쓴다.
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)")
# 줄 전체가 주석 **하나**인 줄(#760 G2-4) — `<!-- a --> 글 <!-- b -->` 처럼 사이에
# 글이 있으면 주석 줄이 아니다(그 글은 보여야 한다). 여러 줄에 걸친 주석은 안 다룬다.
_MD_COMMENT_LINE_RE = re.compile(r"^<!--(?:(?!-->).)*-->$")


def is_marker_line(line):
    """줄 전체가 HTML 주석(기계용 구획 표지 `<!-- 합격선:시작 -->` 등)인가 — 본문 그림(`render`)이 안 그리는 줄. 앞뒤 빈칸은 본다.
    다른 곳(「내가 할 일」 메모, `mine._memo_lines`)이 같은 줄을 거를 때 정규식을 베끼지 않고 이것을 부른다."""
    return bool(_MD_COMMENT_LINE_RE.match((line or "").strip()))


def _sub_links(link, repl, s):
    """`rx.sub(repl, s)` 와 같은 글을 글 길이에 비례하는 시간에 낸다(이슈 #20643).

    그 정규식은 `[` 마다 다음 `]` 까지, 닫는 괄호가 없으면 끝까지 다시 읽어 `[` 만 이은 글에 길이의 제곱이 걸린다. 여기서는 `](` 머리를
    찾은 뒤 글 칸의 처음(앞 `]` 뒤의 첫 `[`)과 닫는 괄호를 확인하고, 맞을 자리에서만 정규식을 부른다."""
    head, rx = link
    out, end, stop = [], 0, -1             # end: 앞 링크의 끝, stop: 다음 `)`·빈칸(지나가기 전까지 다시 찾지 않는다)
    for m in head.finditer(s):
        p = m.start()
        at = s.find("[", max(end, s.rfind("]", end, p) + 1), p - 1) if p > end else -1     # 글 칸은 한 글자 이상이다
        if at < 0:
            continue
        if stop < m.end():
            hit = _LINK_STOP_RE.search(s, m.end())
            stop = hit.start() if hit else len(s)
        got = rx.match(s, at) if stop > m.end() and s[stop:stop + 1] == ")" else None
        if got:
            out += s[end:at], repl(got)
            end = got.end()
    return "".join(out) + s[end:] if out else s


def _md_inline(escaped, email=False, local=False):
    # 코드 조각 안의 `*` 는 예시 글자다 — 굵게·기울임을 거는 동안 빼 두었다가 되돌린다(이슈 #20455). 조각 단위로 쪼개지
    # 않는 까닭은 `**글 `이름` 글**` 처럼 코드를 감싼 굵게가 그대로 서야 해서다.
    escaped = _MD_CODE_RE.sub(lambda m: f"<code>{m[1].replace('*', _STAR)}</code>", escaped)
    escaped = _MD_BOLD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _MD_ITAL_RE.sub(r"<i>\1</i>", escaped).replace(_STAR, "*")
    escaped = _sub_links(_HTTP, (lambda m: m.expand(r'<a href="\2" target="_blank" rel="noopener">\1</a>')) if email else _md_link, escaped)
    if local:
        # 인라인 코드 안의 `[글](#닻)` 은 예시 글자라 링크로 걸지 않는다(#1619 리뷰 Minor 2). 글 칸 안의 코드는 받는다
        # (`[`이름`](#닻)`, 이슈 #20234) — 그래서 코드 조각으로 쪼개지 않고 맞은 자리가 코드 안인지를 본다.
        spans = [m.span() for m in _CODE_SPAN_RE.finditer(escaped)]

        def in_code(m):
            return any(a < m.start() < b or a < m.end() - 1 < b for a, b in spans)

        def anchor(m):
            return m.group(0) if in_code(m) else m.expand(r'<a href="\2">\1</a>')

        rel = local if callable(local) else None
        bare = isinstance(local, _RelOnly)      # 코드 화면 — 머리글 id 가 없어 `[글](#닻)` 은 글자로 둔다

        def relative(m):
            href = None if in_code(m) else rel(html.unescape(m.group(2)))
            return f'<a href="{ui.esc(ui.addr(href))}">{m.group(1)}</a>' if href else m.group(0)
        if not bare:
            escaped = _sub_links(_ANCHOR, anchor, escaped)
        if rel is not None:
            escaped = _sub_links(_REL, relative, escaped)
    # 맨 URL·실재 경로를 새 창 링크로(이슈 #1638) — `[글](주소)`·`[글](#닻)` 앵커 안은 건드리지 않는다. 메일엔 걸지 않는다:
    # 경로 링크는 콘솔 안 상대 주소라 메일에선 갈 곳이 없고, 메일 본문은 종전과 글자 하나까지 같아야 한다.
    return escaped if email else textlinks.html(escaped)


def _md_link(m):
    """`[글](주소)` — 다른 PC 의 `localhost` 는 그 PC 의 서버로 가고, 누가 썼는지 모르면 `글(주소)` 라는 글자다(`textlinks.url_href`)."""
    url = html.unescape(m[2])
    href = textlinks.url_href(url)
    if href is None:
        return f"{m[1]}({m[2]})"
    abs_url = m[2] if href == url else ui.esc(href)
    return f'<a href="{abs_url}" target="_blank" rel="noopener">{m[1]}</a>'


_CODE_SPAN_RE = re.compile(r"<code>.*?</code>")


class _RelOnly:
    """`anchors` 없이 `links` 만 준 렌더(코드 화면 md, 이슈 #20402)의 상대 링크 고리 — 상대 링크만 걸고 닻 링크는 안 건다."""
    __slots__ = ("fn",)

    def __init__(self, fn):
        self.fn = fn

    def __call__(self, target):
        return self.fn(target)

# 표 렌더(이슈 #371). **콘솔은 클래스, 메일은 인라인 스타일**로 갈라 낸다 —
# 콘솔은 다크가 1급이라 색을 박으면 밤에 깨지고(`var(--border)` 가 정본,
# `table.csv` 와 같은 관용구), 메일엔 콘솔 CSS 가 아예 없어 클래스만 주면
# 테두리 없는 표가 간다(`share.build_mail_html` 의 "콘솔 CSS 는 메일에 없다").
_MD_TSEP_RE = re.compile(r"^:?-{1,}:?$")
_MD_PIPE_SPLIT_RE = re.compile(r"(?<!\\)\|")
# 표 본문은 **다른 블록이 시작되면 끊는다**(GFM). 안 끊으면 표 바로 뒤의
# 헤딩·목록·인용이 파이프를 품고 있을 때 셀로 삼켜져 절 제목이 오류 없이
# 표 안으로 사라진다(`## 소계 | 비고` → `<td>## 소계</td>`, #371 재리뷰).
# 여기 나열한 꼴은 md_html 본문의 블록 처리기와 **같은 것**을 가리킨다 —
# 한쪽만 고치면 같은 줄이 위치에 따라 다르게 읽힌다. 수평선은 파이프가
# 없어 `"|" not in s` 가 이미 잡으므로 뺀다.
_MD_BLOCK_START_RE = re.compile(r"^(?:#{1,6}\s|[-*]\s|\d{1,3}[.)]\s|>)")
_MD_MAIL_STYLE = {
    "table": "border-collapse:collapse;margin:6px 0;font-size:13px",
    "th": "border:1px solid #bbb;padding:4px 8px;background:#f4f4f4",
    "td": "border:1px solid #bbb;padding:4px 8px",
}


def _md_cells(raw):
    """`| a | b |` → ['a','b']. 양끝 파이프는 선택이고 `\\|` 는 셀 구분이 아니다."""
    s = raw.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in _MD_PIPE_SPLIT_RE.split(s)]


def _md_align(cell):
    c = cell.strip()
    if c.startswith(":") and c.endswith(":"):
        return "center"
    if c.endswith(":"):
        return "right"
    return ""


def _md_is_sep(raw):
    """구분행인가 — 셀이 하나라도 있고 전부 `---`/`:-:` 꼴이어야 한다.

    파이프가 든 평범한 문장이 표로 오인되는 걸 막는 유일한 관문이다."""
    if "|" not in raw:
        return False
    cells = _md_cells(raw)
    return bool(cells) and all(_MD_TSEP_RE.match(c) for c in cells if c != "") \
        and any(c for c in cells)


# 공개 이름(이슈 #1024) — 세션 목록이 인계 문서 태스크 표를 같은 규칙으로 가른다(workledger).
md_cells = _md_cells
md_is_sep = _md_is_sep


MD_PAD_MAX = 20_000      # 글 하나의 표들이 머리행에 맞추느라 채우는 빈 칸의 합. 넘기는 행부터는 표가 아니다


def _md_table(lines, i, email, local=False, pad=None):
    """lines[i] 가 머리행, lines[i+1] 이 구분행. (html, 다음 인덱스) 를 낸다.

    `pad` 는 [더 채울 수 있는 빈 칸 수]다(글 하나가 나눠 쓴다). 머리행의 칸은 두 글자, 빈 행도 두 글자라 상한이 없으면 짧은 글이 수억 칸이
    된다(이슈 #20643)."""
    head = _md_cells(lines[i])
    aligns = [_md_align(c) for c in _md_cells(lines[i + 1])]
    j = i + 2
    body = []
    while j < len(lines):
        s = lines[j].strip()
        if (not s or "|" not in s or s.startswith("```")
                or _MD_BLOCK_START_RE.match(s)):
            break
        row = _md_cells(lines[j])
        short = max(0, len(head) - len(row))
        if pad is not None:
            if short > pad[0]:
                break
            pad[0] -= short
        body.append(row)
        j += 1

    def cell(tag, text, idx):
        # 열 수가 어긋나도 표는 낸다 — 머리행 기준으로 자르고 채운다(GFM).
        al = aligns[idx] if idx < len(aligns) else ""
        sty = _MD_MAIL_STYLE[tag] if email else ""
        if al:
            sty = f"{sty};text-align:{al}" if sty else f"text-align:{al}"
        attr = f' style="{sty}"' if sty else ""
        return f"<{tag}{attr}>{_md_inline(ui.esc(text), email, local)}</{tag}>"

    n = len(head)
    tsty = f' style="{_MD_MAIL_STYLE["table"]}"' if email else ""
    html = [f"<table{tsty}><thead><tr>"]
    html += [cell("th", head[k], k) for k in range(n)]
    html.append("</tr></thead><tbody>")
    for row in body:
        html.append("<tr>")
        html += [cell("td", row[k] if k < len(row) else "", k) for k in range(n)]
        html.append("</tr>")
    html.append("</tbody></table>")
    # 폰 폭에서 표는 넘친다 — 페이지를 가로로 밀지 말고 표만 스크롤시킨다.
    # 메일엔 그 CSS 가 없으니 감싸도 소용없어 감싸지 않는다.
    inner = "".join(html)
    return (inner if email else f'<div class="mdt">{inner}</div>'), j


@textlinks.one_text()
def md_html(text, email=False, anchors=None, fence=None, links=None, line_ids=False):
    """markdown 부분집합 — 펜스·헤딩·목록·인용·수평선·표·인라인. 줄 전체가
    HTML 주석인 줄은 안 그린다(펜스 안은 그대로 글자다).

    중첩 목록은 평문으로 남긴다. 인라인 규칙의 사소한 과잉 매칭(곱셈 별표
    등)은 개인 뷰어 수준에서 수용.

    `email=True` 는 콘솔 CSS 가 닿지 않는 산출(메일 본문)용 — 표에 인라인
    스타일을 박고 스크롤 래퍼를 뺀다. 그 밖엔 산출이 같다.

    `anchors` 는 관제소 문서 화면(`docs_page._render_md`)만 켜는 선택 인자다(이슈 #1619) — 머리글의 원래
    글자(`#` 뒤)를 받아 id 를 내는 함수(`docsections.Slugger` 와 `plain_heading`)를 주면 머리글마다 `id` 를
    달고 같은 문서 안 닻 링크 `[글](#닻)` 을 링크로 건다. 이슈 본문·리포트·회의록·메일은 이 인자를 안 주므로
    산출이 글자 하나까지 그대로다(`tests/test_docsections.py` 가 그 출력을 고정한다).

    `fence(lang, code) -> str | None` 는 코드 울타리 고리다(이슈 #2245 판 2 — 이슈 대화 면만 준다). `lang` 은 여는 줄
    ```` ``` ```` 뒤 첫 낱말(없으면 `""`), `code` 는 **escape 하지 않은** 원문 줄을 `\\n` 으로 이은 글이다. 돌려준 HTML 이
    `<pre><code>…</code></pre>` 자리에 그대로 들어가고, None 이면 그 꼴 그대로다. 닫히지 않은 울타리도 같다. 안 주면
    산출이 글자 하나까지 그대로다.

    `links(target) -> href | None` 는 상대 링크 고리다(이슈 #20234 문서 화면, #20402 코드 화면). `[글](경로)` 의
    경로(이스케이프를 푼 원문, `#닻` 포함)를 받아 주소를 내면 그 링크가 되고(`/` 로 시작하는 콘솔 안 경로면 접두는 여기서
    `ui.addr` 가 붙인다), None 이면 글자 그대로다. `anchors` 없이 주면(코드 화면) 상대 링크만 걸고 머리글 id·닻 링크는
    안 단다.

    `line_ids=True` 는 코드 화면(`/code` md 렌더, 이슈 #20571)만 켜는 선택 인자다 — 원문 줄마다(1부터)
    `<span class="mdln" id="L<줄>"></span>` 을 그 줄이 든 블록의 맨 앞에 달아 `…#L128` 주소가 렌더된 블록으로 닿게 한다.
    자리: `<p>`·`<li>`·`<hN>`·`<blockquote>` 는 여는 태그 안 맨 앞, 코드 울타리 `<pre>`·표 `<div class="mdt">`·`<hr>`
    은 그 블록 앞(목록 `<ul>/<ol>` 직속에는 안 둔다 — 첫 `<li>` 안으로 들어간다). 빈 줄·주석 줄은 다음 블록이 받고,
    문단은 마지막 문단 줄까지만 받으며, 끝에 남은 줄은 산출 맨 끝에 모인다 — 줄 번호 1..N 이 정확히 한 번씩 나온다.
    `email=True` 면 무시한다. 안 주면 산출이 글자 하나까지 그대로다.
    """
    if anchors is not None:
        local = links or True
    else:
        local = _RelOnly(links) if links is not None else False
    lines = str(text or "").split("\n")
    out, stack, para = [], [], []
    in_code, code_buf = False, []
    code_raw, code_lang = [], ""      # fence 고리용 — escape 하지 않은 원문 줄(escape 한 줄을 되돌리지 않는다)

    pad = [MD_PAD_MAX]
    pend = 1          # 아직 줄 닻을 안 단 다음 줄 번호(`line_ids`)
    para_last = 0     # 지금 쌓는 문단의 마지막 줄 번호

    def claim(upto):
        # 줄 pend..upto 의 닻 span 들을 내고 pend 를 옮긴다. 안 켰으면 빈 글.
        nonlocal pend
        if not line_ids or email or upto < pend:
            return ""
        got = "".join(f'<span class="mdln" id="L{n}"></span>' for n in range(pend, upto + 1))
        pend = upto + 1
        return got

    def flush_code(last):
        # last: 울타리의 끝 줄 번호(닫는 줄, 닫는 줄이 없으면 마지막 줄) — 여는 줄부터 거기까지가 `<pre>` 앞 닻이다
        got = fence(code_lang, "\n".join(code_raw)) if fence is not None else None
        out.append(claim(last)
                   + (got if got is not None else "<pre><code>%s</code></pre>" % "\n".join(code_buf)))
    gap = False  # 직전 줄이 빈 줄인가(목록이 열린 채) — 아래 빈 줄 처리 주석

    def flush_para():
        # 인라인 규칙은 문단을 **합친 뒤 한 번** 건다(#760 G3-6·G6-6) — 줄마다 따로
        # 걸면 줄을 넘는 `**굵게**` 의 짝이 어긋나 별표째 보이고, 엉뚱한 구간(다음
        # 줄의 닫는 별표 ~ 여는 별표 사이)이 굵어졌다. 굵게는 줄바꿈을 건너지만
        # 코드·기울임은 `[^…\n]` 라 여전히 한 줄 안이다. 문단 안 줄바꿈은 종전대로
        # <br> 이다 — 폼으로 쓴 이슈 본문은 한 줄 개행을 줄바꿈으로 쓴다(소프트
        # 줄바꿈 처리는 G4-2·G6-7 이 따로 다룬다).
        if para:
            out.append("<p>%s%s</p>"
                       % (claim(para_last),
                          _md_inline("\n".join(para), email, local).replace("\n", "<br>")))
            para.clear()

    def close_lists():
        while stack:
            out.append(f"</{stack.pop()}>")

    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        if raw.strip().startswith("```"):
            if in_code:
                flush_code(i)
                code_buf, code_raw, in_code = [], [], False
            else:
                flush_para()
                close_lists()
                in_code = True
                words = raw.strip()[3:].split()
                code_lang = words[0] if words else ""
            continue
        if in_code:
            code_buf.append(ui.esc(raw))
            code_raw.append(raw)
            continue
        s = raw.strip()
        if not s:
            flush_para()
            # 빈 줄은 목록을 **아직** 안 닫는다(이슈 #695 D) — 항목 사이를 빈
            # 줄로 띄운 번호 목록이 `<ol>` 둘로 갈려 화면에 전부 `1.` 로 떴다
            # (`"1. a\n\n2. b"` 재현 — CRLF 와 무관). 같은 종류 항목이 이어지면
            # 한 목록이고, 다른 블록이 오면 그 분기가(문단은 아래에서) 닫는다.
            gap = bool(stack)
            continue
        if _MD_COMMENT_LINE_RE.match(s):
            # 줄 전체가 HTML 주석이면 안 그린다(#760 G2-4·F4-c) — 이슈 본문의 구획
            # 표지(`<!-- 합격선:시작 -->`, issues.SCOPE_BEGIN 등)가 기계용인데 사람이
            # 읽는 본문 한가운데 글자로 박혔다. 문단은 여기서 끊는다: 표지는 구획
            # 경계라 양옆 글이 한 문단으로 붙으면 안 된다. `gap` 은 안 건드린다 —
            # 없는 줄로 친다(빈 줄 뒤 주석 뒤 문단이 목록을 닫는 판정이 그대로 선다).
            flush_para()
            continue
        was_gap, gap = gap, False
        # 표는 머리행 하나로 판정하지 않는다 — 바로 다음 줄이 구분행일 때만.
        if "|" in s and i < len(lines) and _md_is_sep(lines[i]):
            flush_para()
            close_lists()
            tbl, i = _md_table(lines, i - 1, email, local, pad)
            out.append(claim(i) + tbl)
            continue
        m = HEADING_RE.match(s)
        if m:
            flush_para()
            close_lists()
            lvl = min(len(m.group(1)) + 2, 6)  # h3부터 — 페이지 h1 과 층이 안 겹치게
            hid = anchors(m.group(2)) if anchors is not None else ""
            ida = f' id="{ui.esc(hid)}"' if hid else ""
            out.append(f"<h{lvl}{ida}>{claim(i)}{_md_inline(ui.esc(m.group(2)), email, local)}</h{lvl}>")
            continue
        if re.match(r"^(-{3,}|\*{3,})$", s):
            flush_para()
            close_lists()
            out.append(claim(i) + "<hr>")
            continue
        m = re.match(r"^[-*]\s+(.*)", s)
        if m:
            flush_para()
            if not stack or stack[-1] != "ul":
                close_lists()
                out.append("<ul>")
                stack.append("ul")
            out.append(f"<li>{claim(i)}{_md_inline(ui.esc(m.group(1)), email, local)}</li>")
            continue
        m = re.match(r"^(\d{1,3})[.)]\s+(.*)", s)
        if m:
            flush_para()
            if not stack or stack[-1] != "ol":
                close_lists()
                # 1 이 아닌 번호로 시작하면 그 번호부터 — 문단이 끼어 목록이
                # 갈린 경우에도 글쓴이의 번호가 산다(이슈 #695 D).
                n = int(m.group(1))
                out.append(f'<ol start="{n}">' if n != 1 else "<ol>")
                stack.append("ol")
            out.append(f"<li>{claim(i)}{_md_inline(ui.esc(m.group(2)), email, local)}</li>")
            continue
        if s.startswith(">"):
            flush_para()
            close_lists()
            quoted = ui.esc(s[1:].lstrip())
            out.append(f"<blockquote>{claim(i)}{_md_inline(quoted, email, local)}</blockquote>")
            continue
        if was_gap:
            close_lists()  # 빈 줄 뒤 문단 — 여기서 목록이 끝난다
        para_last = i
        para.append(ui.esc(s))   # 인라인 규칙은 flush_para 가 문단째 건다(G3-6)
    if in_code:  # 닫는 펜스가 없는 잘린 본문 — 있는 만큼은 코드로 보여준다
        flush_code(len(lines))
    flush_para()
    close_lists()
    out.append(claim(len(lines)))   # 끝에 남은 줄(꼬리 빈 줄·주석)
    return '<div class="md">%s</div>' % "".join(out)

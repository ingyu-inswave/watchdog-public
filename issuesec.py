"""이슈 본문의 절 주소(이슈 #20839) — `/issues/<번호>#sec-<절>` 하나를 짓고, 찾고, 그 절만 떼어 낸다.

결정 카드의 「볼 것」이 이슈 본문의 한 절을 가리킬 때 쓴다. 부르는 곳은 넷이다: 이슈 상세의 본문 렌더(`issues.render_issue_detail` 이 머리글마다
id 를 단다), 카드 안에서 펼쳐 읽는 조각(`GET /issues/<번호>/sec?at=`), 결정을 올리기 전 검사(`issues._cli_decision_refusal`),
`bin/issue-ask --see`(라벨과 이름으로 절을 찾는다).

- 주소의 뒷부분은 문서 화면과 같은 GitHub 꼴이다(`docsections.Slugger`). 앞에 `sec-` 를 붙이는 까닭은 이슈 상세가 `summary`·`docs`·`iset`·`log12`
  같은 id 를 이미 쓰기 때문이다 — 본문에 「## docs」 가 있으면 겹친다.
- 절은 그 머리글부터 같은 단이나 윗단의 다음 머리글 앞까지다. 화면의 칠(web/idhead.js)도 같은 규칙이다."""
import re
import urllib.parse

import config
import docsections
import mdrender
import textlinks
import ui

PREFIX = "sec-"
ACTION = "sec"
# 이슈 화면이 이미 쓰는 자리 — 본문에 같은 이름의 머리글이 있어도 이 조각은 그 자리다(`#docs` 는 리포트 칸, `#log12` 는 기록 줄)
_PAGE_RE = re.compile(r"(?:log|round|d|dfree)[0-9]+|s-.*|rq-.*|(?:h-)?(?:files|sessions)|docs|summary|ledger|info|idec|decisions|ival|iset|imore|irepo(?:-row)?|"
                      r"launch|lineage|req|code|ask-card|_")
_PATH_RE = re.compile(r"/issues/([0-9]{1,9})/?")


def slug(name):
    """절 이름 → 주소 조각 바탕(`sec-` 앞)."""
    return docsections.slug(docsections.plain_heading(name))


def anchors():
    """`mdrender.md_html(anchors=…)` 에 줄 함수 — 머리글 글자를 받아 `sec-…` id 를 낸다. 렌더 한 번에 하나씩 새로 만든다."""
    slugger = docsections.Slugger()
    return lambda raw: PREFIX + slugger(docsections.plain_heading(raw))


def split(body):
    """본문 → [(이름, id, 단, 머리 줄 번호, 끝 줄 번호)] — 끝 줄은 들지 않는다."""
    text = str(body or "")
    heads, name = docsections.md_headings(text), anchors()
    end = len(text.split("\n"))
    out = []
    for k, (line, level, raw) in enumerate(heads):
        stop = next((h[0] for h in heads[k + 1:] if h[1] <= level), end)
        out.append((docsections.plain_heading(raw), name(raw), level, line, stop))
    return out


def names(body):
    """본문의 절 이름들 — 거절 글이 「있는 절」로 적는다."""
    return [s[0] for s in split(body) if s[0]]


def find(body, name):
    """절 이름이나 주소 조각 → 그 절의 id, 없으면 ''. 같은 이름이 여럿이면 첫 절이다. `sec-` 가 붙은 것은 id 로 먼저 본다."""
    want = urllib.parse.unquote(str(name or "")).strip().lstrip("#").strip()
    secs = split(body)
    if not want:
        return ""
    if any(s[1] == want for s in secs):
        return want
    at = slug(want)
    return next((s[1] for s in secs if at and PREFIX + at == s[1]), "")


def resolve(body, frag):
    """이슈 주소의 조각 → 절의 id, `None`(절이 아니라 화면의 자리이거나 조각이 없다), 없는 절이면 ''. `issue-ask` 와 서버의 검사가 함께 쓴다."""
    at = urllib.parse.unquote(str(frag or "")).strip()
    return None if not at or _PAGE_RE.fullmatch(at) else find(body, at)


def text(body, at):
    """id → (이름, 머리 줄을 뺀 절의 글), 없으면 None."""
    for name, sid, _level, line, stop in split(body):
        if sid == at:
            return name, "\n".join(str(body).split("\n")[line + 1:stop]).strip("\n")
    return None


def _own(p, bases):
    try:
        port = p.port or {"http": 80, "https": 443}[p.scheme]
    except (KeyError, ValueError):
        return False
    at = f"{p.scheme}://{p.netloc}"
    return config.is_console(p.scheme, p.hostname, port) or any(at == "/".join(b.split("/", 3)[:3]) for b in bases if b)


def ref(url, bases=()):
    """주소 → (이슈 번호, 조각) — 이슈 상세 주소가 아니면 None. 조각은 푼 글자이고 없으면 ''. `/issues/…` 경로와 이 관제소의 http(s) 주소
    (`config.is_console`, `bases` 는 명령이 부르는 주소)만 본다. `?` 가 붙은 주소는 이슈 상세의 다른 보기라 안 본다."""
    try:
        p = urllib.parse.urlsplit(str(url or ""))
        if (p.scheme or p.netloc) and not _own(p, bases):
            return None
    except ValueError:
        return None
    m = _PATH_RE.fullmatch(p.path.removeprefix(config.BASE_PATH or ""))
    return (int(m[1]), urllib.parse.unquote(p.fragment)) if m and not p.query else None


def body_html(row):
    """이슈 본문을 그린다 — 머리글마다 `sec-…` id 와 원래 단(`data-lv`, 렌더는 `####` 부터 모두 h6 이다)이 있고, 글 안의 `[글](#절)` 은 그 절이
    있을 때만 링크다."""
    with textlinks.by_row(row):
        out = mdrender.md_html(row["body"], anchors=anchors())
    level = {ui.esc(s[1]): s[2] for s in split(row["body"])}

    def link(m):
        at = m[1] if m[1] in level else PREFIX + m[1]
        return f'<a href="#{at}">{m[2]}</a>' if at in level else f"[{m[2]}](#{m[1]})"

    out = re.sub(rf'(<h[3-6] id="({PREFIX}[^"]*)")>', lambda m: f'{m[1]} data-lv="{level.get(m[2], 1)}">', out)
    return re.sub(r'<a href="#([^"]*)">(.*?)</a>', link, out)


def render(row, at):
    """`GET /issues/<번호>/sec?at=` 의 조각 — 카드 안에서 펼쳐 읽는 그 절의 글. 절이 없으면 없어졌다는 한 줄이다."""
    got = text(row["body"], at)
    if got is None:
        return f'<p class="dsx-gone" role="status">{ui.icon("link_off")}<span>{ui.esc(gone_line(at))}</span></p>'
    name, body = got
    with textlinks.by_row(row):
        inner = mdrender.md_html(body) if body.strip() else f'<p class="meta">「{ui.esc(name)}」 절에 적힌 글이 없다.</p>'
    return f'<div class="dsx-t">{inner}</div>'


def said(at):
    """없어진 절을 부를 이름 — 주소에서 되짚은 글자다(붙임표는 빈칸이었다)."""
    return urllib.parse.unquote(str(at or "")).removeprefix(PREFIX).replace("-", " ").strip()


def missing_line(label, iid, at, body):
    """올리기 전 거절 글 — 없는 절의 이름과 지금 있는 절들."""
    have = names(body)
    return (f"없는 절: 「볼 것: {label}」 이 가리키는 「{said(at)}」 절이 #{iid} 본문에 없다. "
            + ("있는 절은 " + ", ".join(f"「{n}」" for n in have) + " 이다" if have else "그 본문에는 머리글(`## …`)이 없다 — 이슈만 가리킨다"))


def gone_line(at):
    """절이 없을 때의 한 줄(카드 조각). 이슈 화면은 web/idhead.js 가 같은 글을 세운다."""
    return f"「{said(at)}」 절이 지금 이슈 본문에 없다. 결정을 올린 뒤에 지워졌거나 이름이 바뀌었다."

"""콘솔 `/show/<열쇠>/…` — 세션이 등록한 폴더·파일·서버를 관제소 주소로 낸다(이슈 #20059 판 2, 설계 4.2).

등록부는 `showreg` 다. 여기는 요청 하나를 받아 무엇을 낼지 정한다 — 폴더·파일은 콘솔이 직접 읽어 내고, 포트는 사내면 그 서버로
302, 표로 온 사외면 대리(`showproxy`)다. 다른 PC 의 행(`pc`, 이슈 #20676)은 이 PC 의 디스크와 포트를 안 보고 창구(`farside`)로 그 PC 에 열쇠로 묻는다 —
포트는 사내에서도 대리한다(브라우저가 그 PC 에 못 닿는다). 그때도 사내는 읽기뿐이다.

**모든 응답이 격리 머리(`isolate.csp(앞부분)`)와 CORS 를 단다** — 200·302·404·405·413·502 모두. 표로 온 응답에 `sandbox` CSP 가
없으면 `console.Handler._send_bytes` 가 글 없는 404 로 접는다(판 1 교훈). 그래서 응답은 이 모듈의 발신 자리(`send_error`·
`Handler._send_bytes(…, show=True)`·`Handler._send_show_stream`·`Handler._send_media_file`)로만 낸다. 앞부분을 모르는 응답
(꼴이 틀린 열쇠, 바깥 origin 을 모르는 표 요청, 표 없는 사외 요청)만 CSP 없는 404 다 — 접혀도 같은 글 없는 404 다.

`POST` 는 중계로 왔고 표가 있는 요청만 받는다. 사내(문 `devdoor` 를 켜지 않으면 로그인 없이 답한다)와 표 없는 사외는 404 — 대상에 한 바이트도 닿지 않는다.

손님(`tlsserve.relay_guest`, 판 4)에게 열린 콘솔 주소는 여기뿐이다 — 그 밖은 `console.Handler._guest_refused` 가 라우트보다 먼저
끝낸다.
"""
import datetime
import html
import json
import os
import re
import sqlite3
import ssl
import typing
import urllib.parse

import codeview
import config
import fileview
import isolate
import mdrender
import pcmark
import relayproto
import showkept
import showproxy
import showreg
import tlsserve
import tracker
import ui

MAX_BODY = 32 * 1024 * 1024                 # 표로 온 POST 본문 상한(대리 몫)
STATE_SUB = relayproto.STATE_SUB             # 대리의 쿠키 상태 끝점 — 서버 문지기도 같은 글자를 본다
FILE_MAX = codeview.PREVIEW_MAX_BYTES        # 폴더·파일에서 낼 한 파일의 상한(16 MiB) — mp4 는 구간으로 내므로 따로
PREFIX = "/show/"
_HOST_RE = re.compile(r"[A-Za-z0-9.:\[\]-]+")
_NOSNIFF = (("X-Content-Type-Options", "nosniff"),)
_NO_STORE = (("Cache-Control", "no-store"),)
_DOC_DESTS = ("", "document", "iframe", "frame")
_TEXT = "; charset=utf-8"

# 낼 확장자 → 형식. 정적 웹 형식과 mp4 만이다(설계 4.2). 마크다운은 표 밖이다 — `MD_EXTS` 가 HTML 로 렌더해 낸다(이슈 #20180).
# 그 밖의 확장자는 404 지만 글이 「없는 파일」이 아니라 「이 형식은 보여 주지 않는다」다 — 링크가 틀렸는지 형식이 막혔는지 가른다.
TYPES = {
    "html": "text/html" + _TEXT, "htm": "text/html" + _TEXT, "css": "text/css" + _TEXT,
    "js": "text/javascript" + _TEXT, "mjs": "text/javascript" + _TEXT,
    "json": "application/json" + _TEXT, "map": "application/json" + _TEXT,
    "svg": "image/svg+xml" + _TEXT, "txt": "text/plain" + _TEXT, "xml": "application/xml" + _TEXT,
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "avif": "image/avif", "ico": "image/x-icon",
    "woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf", "otf": "font/otf",
    "wasm": "application/wasm", "mp4": "video/mp4",
}

MD_EXTS = ("md", "markdown")

# 폴더·파일 등록이 낸 HTML 문서에 끼우는 저장소 대역(이슈 #20166). `sandbox` 에 `allow-same-origin` 을 여는 길은 고르지 않았다 —
# 문서가 관제소와 같은 출처가 되어 `isolate` 머리말의 사슬(콘솔 DOM → 토큰 → 상태 변경 POST)이 되열린다.
STORE_TAG = f"<script>{ui.SHOWSTORE_JS}</script>".encode("utf-8")


def with_store(data):
    """격리 문서로 낼 HTML 바이트에 저장소 대역을 끼운 것. 격리 문서는 저장소에 닿으면 던져 시안·시제품 스크립트가 그 줄에서 멈춘다. 콘솔이 직접
    읽어 내는 세 자리가 함께 쓴다 — `/show/` 의 폴더·파일(#20166), `/code/…/preview/` 와 리포트의 시안 묶음(#20827)."""
    return showproxy.inject_tag(data, STORE_TAG)

# 렌더한 마크다운 화면의 꼴 — 콘솔 CSS 가 닿지 않는 격리 문서라 스스로 완결한다(표는 `md_html(email=True)` 가 인라인 스타일을 박는다).
_MD_STYLE = (
    "body{margin:0 auto;max-width:860px;padding:16px 18px 48px;font:16px/1.65 system-ui,-apple-system,'Noto Sans KR',sans-serif;"
    "color:#1f2328;background:#fff;word-break:keep-all;overflow-wrap:anywhere}"
    "header{display:flex;gap:12px;align-items:baseline;justify-content:space-between;border-bottom:1px solid #d0d7de;"
    "padding-bottom:8px;margin-bottom:12px;font-size:13px;color:#59636e}header b{font-size:14px;color:inherit}"
    "a{color:#0969da}pre{overflow:auto;background:#f6f8fa;padding:10px 12px;border-radius:6px;font-size:13px;line-height:1.5}"
    "code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.92em}"
    "blockquote{margin:0;padding:0 12px;border-left:3px solid #d0d7de;color:#59636e}"
    "table{display:block;overflow-x:auto;max-width:100%}h3,h4,h5,h6{line-height:1.3}h3{font-size:1.5em}h4{font-size:1.25em}"
    "@media (prefers-color-scheme:dark){body{color:#e6edf3;background:#0d1117}header{border-color:#30363d;color:#9198a1}"
    "a{color:#4493f8}pre{background:#161b22}blockquote{border-color:#30363d;color:#9198a1}"
    "table th,table td{border-color:#30363d!important}table th{background:#161b22!important}}"
)

_WHY = {
    "down": "미리보기 서버(포트 {port})가 꺼져 있다",
    "moved": "포트 {port} 를 다른 폴더의 프로그램이 쥐고 있다",
    "gone": "등록한 폴더(파일)가 그 자리에서 지워졌다 — 워크트리·잡 폴더를 정리하면 이렇게 된다. 이 주소로는 되살리지 못했다(관제소 고장이 아니다)",
    "far": "포트 {port} 의 등록 주소가 {here} 가리키지 않는다",
    "console": "포트 {port} 를 관제소(사본 포함)·팀 포털이 쥐고 있다 — 열지 않는다",
    "unsure": "포트 {port} 를 새로 쥔 서버가 관제소인지 확인하지 못했다 — 열지 않는다",
    "away": "{pc} 에 닿지 않는다 — 꺼졌는지 지워졌는지는 모른다, 다시 닿으면 열린다",
    "unkept": "{pc} 에 이 등록이 남아 있지 않다 — 세션이 다시 등록하면 열린다",
    "busy": "{pc} 의 화면을 보는 사람이 많다 — 잠시 뒤 다시 연다",
    "unread": "{pc} 에서 읽다가 졌다 — 잠시 뒤 다시 연다",
    "other": "이 화면이 같은 PC 의 다른 서버로 보냈다 — 공유한 것은 이 서버뿐이라 열지 않는다",
}


def split(app_path):
    """`/show/<열쇠>/<나머지>` → `(열쇠, 나머지)`(나머지는 퍼센트 그대로), 꼴이 아니면 None. 열쇠는 `showreg.KEY_RE` 꼴만 —
    머리(CSP)에 싣는 값이라 자유 입력을 받지 않는다."""
    if not isinstance(app_path, str) or not app_path.startswith(PREFIX):
        return None
    key, sep, rest = app_path[len(PREFIX):].partition("/")
    if not sep or not showreg.KEY_RE.fullmatch(key):
        return None
    return key, rest


def is_document(handler):
    """문서(화면 이동·틀) 요청인가 — `Sec-Fetch-Dest` 가 없거나 document·iframe·frame."""
    return (handler.headers.get("Sec-Fetch-Dest") or "").strip().lower() in _DOC_DESTS


def front(handler, key):
    """그 등록 문서가 사는 바깥 절대 주소의 앞부분(끝 `/`) — 격리 CSP 의 출처다. 모르면 빈 값.

    표로 온 사외는 `<바깥 origin><접두>/~<표>/show/<열쇠>/`(바깥 origin 을 모르면 빈 값 — `console.screen_response` 와 같다),
    표 없는 사외는 빈 값, 사내는 요청의 `Host` 로 짓는다(꼴이 아니면 빈 값, 직접 주소의 문의 표로 왔으면 그 표를 끼운다)."""
    if config.request_is_relay():
        ticket = config.request_ticket()
        outside = config.request_outside_base()
        if not ticket or not outside.startswith(("https://", "http://")):
            return ""
        return f"{outside}/~{ticket}/show/{key}/"
    ticket = config.door_ticket()               # 직접 주소의 문(이슈 #20757)이 확인한 표 — 문서의 딸린 파일도 표 주소로 온다
    host = handler.headers.get("Host") or ""
    if not _HOST_RE.fullmatch(host):
        return ""
    scheme = "https" if isinstance(getattr(handler, "connection", None), ssl.SSLSocket) else "http"
    return f"{scheme}://{host}{config.base_path()}{f'/~{ticket}' if ticket else ''}/show/{key}/"


def base_headers(front_url):
    """격리 머리 둘 — `allow-same-origin` 없는 `sandbox` CSP 와 `no-referrer`."""
    return (("Content-Security-Policy", isolate.csp(front_url)), ("Referrer-Policy", "no-referrer"))


def send_error(handler, front_url, code, msg):
    """짧은 평문 오류. 앞부분을 알면 격리 머리를 단다(표로 온 응답이 접히지 않게). CORS 는 `show=True` 가 단다."""
    headers = (base_headers(front_url) if front_url else ()) + _NOSNIFF + _NO_STORE
    handler._send_bytes(code, msg.encode("utf-8"), "text/plain; charset=utf-8", headers, show=True)


def _when(created):
    try:
        return datetime.datetime.fromisoformat(created).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return created or ""


def _issue_link(issue):
    """이슈 주소 — 사외 길이면 바깥 전체 주소, 아니면 콘솔 안 경로. 접두는 부르는 자리의 `ui.addr` 가 붙인다."""
    path = f"/issues/{int(issue)}"
    if config.request_is_relay():
        return config.request_outside_base() + path
    return path


def why_text(row, why, guest=False):
    """`showreg.check_live` 의 까닭 → 사람이 읽는 한 줄 — `/show/` 의 이유 화면과 `/offsite/<스킴>/…` 안내 화면이 함께 쓴다. 손님에게는 PC 의
    이름을 말하지 않는다."""
    try:
        port = urllib.parse.urlsplit(row.get("target") or "").port
    except ValueError:
        port = None
    pc = row.get("pc") or ""
    return _WHY.get(why, _WHY["gone"]).format(port=port if port is not None else "?", pc="그 PC" if guest else pc,
                                              here="그 PC 를" if pc else "이 머신을")


def fail_page(row, why, guest=False, reports=()):
    """열 수 없을 때의 단독 HTML(셸·쓰기 토큰 없음) — 무엇이 왜 안 되는지와 누가(이슈) 언제 등록했는지, 대신 볼 자리(그 이슈의 최근 결과
    리포트 `reports` 와 이슈, 이슈 #20827). 손님에게는 까닭 한 줄만 낸다 — 이슈와 제목, 등록한 때는 공유한 것이 아니다."""
    msg = why_text(row, why, guest)
    head = tail = link = mark = ""
    if not guest:
        mark = pcmark.label(row.get("pc")) if why not in showreg.FAR_WHY else ""
        mark = mark and mark + " · "
        when = _when(row.get("created"))
        issue = row.get("issue")
        tail = f" · #{int(issue)} 이 {when} 에 등록" if issue else f" · {when} 에 등록"
        spots = [(f"/report/{int(r['id'])}", f"결과 리포트 — {r['title']} ({_when(r['created'])})") for r in reports] + [("", f"#{int(issue)} 이슈 보기")] \
            if issue else []
        seen = ""
        old = showkept.last_seen(row) if why == "gone" else None
        if old:
            ext = old[2].rpartition(".")[2].lower()
            kind = "preview" if ext in codeview.PREVIEW_TYPES and "." in old[2] else "blob" if row.get("kind") == "file" else "tree"
            spots.insert(0, (None, "지우기 전 모습 — 커밋에서 연다"))
            seen = f"/code/{urllib.parse.quote(old[0], safe='')}/{old[1]}/{kind}/{urllib.parse.quote(old[2])}"
        link = "".join(f'<li><a href="{html.escape(ui.addr(seen if at is None else _issue_link(issue) + at))}">{html.escape(name)}</a></li>' for at, name in spots)
        link = f"<p>대신 볼 자리</p><ul>{link}</ul>" if link else ""
        title = html.escape(row.get("title") or "")
        head = f"<h1>{title}</h1>" if title else ""
        if why == "gone" and row.get("target"):
            link = f'<p>등록한 자리: <code>{html.escape(row["target"])}</code></p>' + link
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>미리보기를 열 수 없다</title>'
            '<style>body{font:15px/1.6 system-ui,sans-serif;margin:2rem 1rem;color:#222;background:#fff}'
            'h1{font-size:1.1rem}a{color:#0b57d0}ul{padding-left:1.2rem;margin:0}li{padding:.4rem 0}code{overflow-wrap:anywhere;word-break:break-all}'
            '@media (prefers-color-scheme:dark){body{color:#ddd;background:#16181c}a{color:#8ab4f8}}</style>'
            f'</head><body>{head}<p>{mark}{html.escape(msg + tail)}</p>{link}</body></html>')


def _reports(row):
    """그 등록의 이슈에 붙은 최근 결과 리포트 — 이슈가 없거나 못 읽으면 빈 목록."""
    if not row.get("issue"):
        return []
    try:
        conn = tracker.connect()
        try:
            return tracker.recent_reports(conn, row["issue"])[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def send_fail_page(handler, row, why, front_url):
    """문서 요청의 502 — `fail_page` 를 격리 머리와 `no-store` 로 낸다(폴더·파일·대리가 함께 쓴다)."""
    guest = tlsserve.relay_guest(handler)
    handler._send_bytes(502, fail_page(row, why, guest, () if guest else _reports(row)).encode("utf-8"),
                        "text/html; charset=utf-8", base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)


def _touch(key):
    conn = tracker.connect()
    try:
        showreg.touch(conn, key, tracker._now())
    except sqlite3.Error:
        pass                    # 마지막으로 연 때를 못 적어도 내기는 그대로다
    finally:
        conn.close()


def _send_media(handler, front_url, path, size, ctype, opened=None):
    """mp4 — 구간 요청(`Range`)을 받는 `_send_media_file` 에 격리 머리와 CORS 를 실어 넘긴다(416 에도). `opened` 는 연 파일(다른 PC 의 것)이다."""
    hdrs = base_headers(front_url) + _NOSNIFF + _NO_STORE
    names = ["Content-Type", "Accept-Ranges", "Content-Range", *(k for k, _v in hdrs), "Content-Length"]
    cors = isolate.cors_headers(names)
    return handler._send_media_file(path, size, ctype, hdrs + cors, fail_headers=hdrs + cors, opened=opened)


def inside_location(row, rest, query, host_header):
    """사내 302 의 주소 — 등록한 `scheme://호스트:포트` + `/나머지?질의`. 호스트가 루프백(`localhost`·127.x·::1, 그렇게 풀리는
    머신 이름)이면 요청 `Host` 의 호스트로 바꾼다(포트·경로는 그대로, R-T11-2) — 루프백으로 가면 VPN 폰·다른 PC 는 제
    루프백에 닿는다. 단 그 포트가 루프백에만 들으면 그대로 둔다 — 바꾸면 같은 머신에서도 안 열리고(관제소가 wg0 주소에 묶여
    `Host` 가 늘 그 주소다) 다른 기기는 어차피 못 연다. 그 경우는 등록 때 `showreg.loopback_only` 가 알린다."""
    p = urllib.parse.urlsplit(row.get("target") or "")
    netloc = p.netloc
    port = p.port or (443 if p.scheme == "https" else 80)
    if p.hostname and showreg.loopback_host(p.hostname) and not showreg.loopback_only(port):
        seen = urllib.parse.urlsplit("//" + (host_header or "")).hostname
        if seen:
            netloc = (f"[{seen}]" if ":" in seen else seen) + (f":{p.port}" if p.port else "")
    return f"{p.scheme}://{netloc}/{rest}" + (f"?{query}" if query else "")


def _md_page(name, data, query):
    """마크다운 한 파일 → (본문 바이트, 형식). `?raw=1` 이면 날 글이다. 렌더는 escape-first 렌더러(`mdrender.md_html`)라 md 속
    `<script>` 는 글자로 남는다. 메일 꼴(`email=True`)로 렌더한다 — 콘솔 CSS 가 없는 문서이고, 글 속 경로를 관제소 `/code` 로
    거는 링크는 격리 문서 안에서 갈 곳이 틀린다."""
    text = data.decode("utf-8", errors="replace")
    if "raw=1" in query.split("&"):
        return data, TYPES["txt"]
    title = html.escape(name)
    raw = html.escape(urllib.parse.quote(name, safe="") + "?raw=1", quote=True)
    page = ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title}</title><style>{_MD_STYLE}</style></head><body>"
            f'<header><b>{title}</b><a href="./{raw}">원문 보기</a></header>'
            f"<main>{mdrender.md_html(text, email=True)}</main></body></html>")
    return page.encode("utf-8"), TYPES["html"]


IMAGE_EXTS = ("png", "jpg", "jpeg", "gif", "webp", "avif", "svg")

_LIST_STYLE = (
    "body{margin:0 auto;max-width:1100px;padding:12px 14px 48px;font:15px/1.55 system-ui,-apple-system,'Noto Sans KR',sans-serif;"
    "color:#1f2328;background:#fff;word-break:keep-all;overflow-wrap:anywhere}"
    "header{border-bottom:1px solid #d0d7de;padding-bottom:8px;margin-bottom:12px}h1{font-size:17px;margin:0 0 2px}"
    "header p{margin:0;font-size:13px;color:#59636e}a{color:#0969da}h2{font-size:14px;margin:18px 0 8px;color:#59636e}"
    ".strip{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;gap:8px;-webkit-overflow-scrolling:touch;"
    "overscroll-behavior-x:contain;padding-bottom:6px}"
    ".strip figure{flex:0 0 100%;scroll-snap-align:center;margin:0;scroll-margin-top:8px}"
    ".strip img{display:block;width:100%;max-height:78vh;object-fit:contain;background:#f6f8fa;border-radius:6px}"
    ".strip figcaption{font-size:13px;color:#59636e;padding:4px 2px;display:flex;gap:8px;justify-content:space-between}"
    ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}"
    ".grid a{display:block;text-decoration:none;color:inherit;font-size:12px}"
    ".grid img{display:block;width:100%;aspect-ratio:16/10;object-fit:cover;border:1px solid #d0d7de;border-radius:6px;"
    "background:#f6f8fa}.grid span{display:block;padding-top:3px}"
    "ul{list-style:none;padding:0;margin:0}li{padding:7px 2px;border-bottom:1px solid #eaeef2;display:flex;gap:10px;"
    "justify-content:space-between}li small{color:#59636e;white-space:nowrap}.off{color:#59636e}"
    "@media (prefers-color-scheme:dark){body{color:#e6edf3;background:#0d1117}header,li{border-color:#30363d}"
    "header p,h2,li small,.off,.strip figcaption{color:#9198a1}a{color:#4493f8}"
    ".strip img,.grid img{background:#161b22;border-color:#30363d}}"
)


def _human_size(n):
    for unit in ("B", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024


EAGER_THUMBS = 12      # 첫 화면에 서는 썸네일 수 — 지연 로딩이면 폰에서 첫 화면이 빈 칸으로 서 있다가 늦게 찬다(실측)


def _load(i, eager):
    return "eager" if i <= eager else "lazy"


def listing_page(row, dirs, files, dparts, mark=""):
    """index.html 없는 폴더의 목록 화면(이슈 #20398) — 그림은 넘겨 보는 띠(한 장씩, 누르면 원본)와 썸네일 모음(누르면 띠의 그 장),
    그 밖의 파일은 이름 링크, 하위 폴더는 같은 규칙의 목록으로. 링크는 모두 상대 주소라 사내·사외(표) 어느 앞부분에서도 산다.
    스크립트 없이 CSS 스크롤 맞춤만 쓴다 — 격리 문서라도 같다. `dirs`·`files` 는 `showreg.listing_entries` 의 답, `mark` 는 PC 이름 표지다."""
    rel = lambda n: html.escape(urllib.parse.quote(n), quote=True)   # noqa: E731 — 그 폴더 안 상대 주소(접두 없음)
    imgs = [(n, s) for n, s in files if os.path.splitext(n)[1][1:].lower() in IMAGE_EXTS]
    others = [f for f in files if f not in imgs]
    title = html.escape(showreg.show_name(row))
    where = html.escape("/".join(dparts) + "/") if dparts else ""
    counts = " · ".join(t for t in (f"그림 {len(imgs)}장" if imgs else "", f"파일 {len(others)}개" if others else "",
                                    f"폴더 {len(dirs)}개" if dirs else "") if t) or "빈 폴더"
    out = ['<!doctype html><html lang="ko"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>{title}</title><style>{_LIST_STYLE}</style></head><body>",
           f"<header><h1>{title}{(' · ' + where) if where else ''}</h1><p>{mark}{counts}"
           + (' · <a href="../">위 폴더</a>' if dparts else "") + "</p></header>"]
    if imgs:
        n = len(imgs)
        out.append('<h2>넘겨 보기 — 옆으로 밀면 다음 장, 그림을 누르면 원본</h2><div class="strip">')
        for i, (name, _s) in enumerate(imgs, 1):
            out.append(f'<figure id="g{i}"><a href="{rel(name)}"><img src="{rel(name)}" alt="{html.escape(name)}" '
                       f'loading="{_load(i, 1)}" decoding="async"></a><figcaption><span>{html.escape(name)}</span>'
                       f"<span>{i}/{n}</span></figcaption></figure>")
        out.append('</div><h2>모두 보기 — 누르면 위 띠의 그 장</h2><div class="grid">')
        for i, (name, _s) in enumerate(imgs, 1):
            out.append(f'<a href="#g{i}"><img src="{rel(name)}" alt="" loading="{_load(i, EAGER_THUMBS)}" decoding="async">'
                       f"<span>{html.escape(name)}</span></a>")
        out.append("</div>")
    if dirs or others:
        out.append("<h2>파일</h2><ul>" if not dirs else "<h2>폴더와 파일</h2><ul>")
        for d in dirs:
            out.append(f'<li><a href="{rel(d)}/">{html.escape(d)}/</a><small>폴더</small></li>')
        for name, size in others:
            ext = os.path.splitext(name)[1][1:].lower()
            shown = ext in TYPES or ext in MD_EXTS
            # 형식 밖도 이름 링크다 — 누르면 「이 형식은 보여 주지 않는다 — 파일은 있다」 404 가 까닭을 말한다
            label = f'<a href="{rel(name)}"{"" if shown else " class=off"}>{html.escape(name)}</a>'
            out.append(f"<li>{label}<small>{_human_size(size)}{'' if shown else ' · 보여 주지 않는 형식'}</small></li>")
        out.append("</ul>")
    if not files and not dirs:
        out.append("<p>보일 파일이 없다.</p>")
    out.append("</body></html>")
    return "".join(out)


def _send_listing(handler, row, dirs, files, dparts, front_url):
    mark = pcmark.label(row.get("pc")) if not tlsserve.relay_guest(handler) else ""
    page = listing_page(row, dirs, files, dparts, mark and mark + " · ").encode("utf-8")
    handler._send_bytes(200, page, TYPES["html"], base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)
    return 200


def _serve_local(handler, method, row, rest, front_url, query=""):
    """폴더·파일 등록 — 콘솔이 직접 읽어 낸다. 탈출(`..`·링크·`.git`·비밀 이름)은 「없는 파일」 404 다(비밀은 있는지도 말하지
    않는다). 그 검사를 지난 실제 파일이 형식 밖이거나 상한을 넘으면 404 의 글로 까닭을 가른다(이슈 #20180)."""
    if method != "GET":
        send_error(handler, front_url, 405, "읽기만 된다")
        return 405
    name, far = urllib.parse.unquote(rest), bool(row.get("pc"))
    kind, path, size, data, opened, parts = _read_far(row, name) if far else _look_here(row, name)
    if kind in showreg.FAR_WHY:
        send_error(handler, front_url, 502, why_text(row, kind, tlsserve.relay_guest(handler)))
        return 502
    if kind == "lost":
        send_error(handler, front_url, 502, "등록한 폴더(파일)가 그 자리에서 지워졌다 — 정리된 것이다, 관제소 고장이 아니다")
        return 502
    if kind == "list":
        return _send_listing(handler, row, *data, parts, front_url)
    if kind == "move":
        loc = urllib.parse.quote(parts[-1]) + "/" + (f"?{query}" if query else "")
        handler._send_bytes(302, b"", "text/plain; charset=utf-8",
                            (("Location", loc),) + base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)
        return 302
    if size is None:
        send_error(handler, front_url, 404, "없는 파일이다")
        return 404
    ext = os.path.splitext(path)[1][1:].lower()
    md = ext in MD_EXTS
    ctype = TYPES.get(ext)
    if ctype is None and not md:
        send_error(handler, front_url, 404,
                   f"이 형식({'.' + ext if ext else '확장자 없음'})은 보여 주지 않는다 — 파일은 있다")
        return 404
    if ctype != "video/mp4" and size > FILE_MAX:
        send_error(handler, front_url, 404, f"파일이 {FILE_MAX // (1024 * 1024)}MiB 를 넘어 보여 주지 않는다 — 파일은 있다")
        return 404
    if ctype == "video/mp4":
        return _send_media(handler, front_url, path, size, ctype, opened)
    if not far:
        try:
            with open(path, "rb") as f:
                data = f.read(FILE_MAX + 1)
        except OSError:
            data = None
    if data is None or len(data) > FILE_MAX:
        send_error(handler, front_url, 404, "없는 파일이다")
        return 404
    if md:
        data, ctype = _md_page(os.path.basename(path), data, query)
    elif ctype == TYPES["html"]:
        data = with_store(data)
    handler._send_bytes(200, data, ctype, base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)
    return 200


class _Got(typing.NamedTuple):
    """열쇠 뒤의 경로 하나를 본 것. `path` 는 이 PC 면 경로이고 다른 PC 면 파일 이름이다. `size` 가 None 이면 없는 파일이고, 목록이면 `data` 가
    `(폴더, 파일)` 이다. `opened` 는 다른 PC 의 연 파일이다."""
    kind: str
    path: str = ""
    size: int | None = None
    data: object = None
    opened: object = None
    parts: object = ()


def _look_here(row, name):
    kind, path, root, parts = showreg.resolve(row, name)
    if kind == "list":
        return _Got(kind, data=showreg.listing_entries(root, path), parts=parts)
    try:
        size = os.stat(path).st_size if path and kind == "file" else None
    except OSError:
        size = None
    return _Got(kind, path, size, parts=parts)


def _read_far(row, name):
    """그 PC 에 열쇠와 경로로 묻는다 → `_Got`. `kind` 는 `showreg.resolve` 의 것이거나, 못 물었으면
    `showreg.FAR_WHY` 의 낱말이다. 보여 줄 형식이 아니거나 구간으로 낼 것은 크기만 묻는다."""
    import farside
    if (why := showreg.check_live_cached(row)) in showreg.FAR_WHY:
        return _Got(why)          # 딸린 파일마다 끊긴 다리를 기다리지 않는다

    def ask(at, size):
        return farside.ask(row["pc"], "show", {"key": row["key"], "file": name, "at": at, "size": size}, timeout=fileview.FAR_SEC)
    ext = os.path.splitext(name)[1][1:].lower()
    whole = name.endswith("/") or not name or ext in MD_EXTS or TYPES.get(ext, "video/mp4") != "video/mp4"
    try:
        head, data = ask(0, FILE_MAX + 1 if whole else 0)
        if head["kind"] == "file":
            return _Got("file", head["name"], head["size"], data, fileview.FarFile(ask, head, data))
        if head["kind"] == "list":
            got = json.loads(data)
            return _Got("list", data=(got["dirs"], got["files"]), parts=head["parts"])
        return _Got("move", parts=[head["name"]])
    except farside.Gone:
        return _Got("none")
    except farside.Trouble as e:
        why = showreg.far_why(e)
        return _Got("lost" if why == "gone" else why if why in showreg.FAR_WHY else "unread")


def handle(handler, method, u, length):
    """`/show/<열쇠>/<나머지>` 한 건(GET·POST) → 낸 상태 코드. 먼저 걸린 것이 답이다(설계 4.2, 판 2 계획 Task 4).
    본문(`length`)은 표로 온 사외 포트 대리(`showproxy.forward`)만 읽는다 — 다른 갈래는 읽지 않는다(HTTP/1.0 이라 응답 뒤 닫힌다)."""
    sp = split(u.path)
    row = showreg.lookup(sp[0]) if sp else None
    if row is None:
        send_error(handler, front(handler, sp[0]) if sp else "", 404, "없는 주소다")
        return 404
    key, rest = sp
    relay, ticket = config.request_is_relay(), config.request_ticket()
    if (relay and not ticket) or (method == "POST" and not (relay and ticket)):
        # 표 없는 사외(로그인 쿠키로 온 화면 이동)는 격리 앞부분이 없다. 사내 POST 는 문이 꺼져 있으면 로그인 없이 대상에 닿는 길이라 닫는다
        send_error(handler, front(handler, key), 404, "없는 주소다")
        return 404
    front_url = front(handler, key)
    if not front_url or any(ord(c) < 0x21 or ord(c) == 0x7F for c in rest + u.query):
        send_error(handler, front_url, 404, "없는 주소다")
        return 404
    if is_document(handler):
        # 문서를 열 때는 대상을 새로 잰다(딸린 파일마다 `/proc` 을 훑지 않는다 — 대리는 이 값을 10초 캐시로 다시 쓴다) —
        # 포트를 다른 폴더의 프로그램이 물려받았으면 닫는다
        why = showreg.check_live_cached(row, fresh=True)
        if why:
            send_fail_page(handler, row, why, front_url)
            return 502
        if row.get("pc") or row.get("kind") == "port" or not showkept.inside(showreg.locate(row) or ""):
            _touch(key)         # 되살린 것은 안 적는다 — 「마지막으로 연 때」가 어느 커밋을 되살릴지 정한다(`showkept._until`)
    if row.get("kind") in ("folder", "file"):
        return _serve_local(handler, method, row, rest, front_url, u.query)
    # 직접 주소를 앞문이 가졌으면(`[console] redirect`) 이 PC 의 포트로 302 해도 브라우저는 앞문의 PC 로 간다 — 다른 PC 의 것처럼 대리한다
    if not relay and not row.get("pc") and not config.CONSOLE_REDIRECT:
        if method != "GET":
            send_error(handler, front_url, 405, "읽기만 된다")
            return 405
        loc = inside_location(row, rest, u.query, handler.headers.get("Host") or "")
        handler._send_bytes(302, b"", "text/plain; charset=utf-8",
                            (("Location", loc),) + base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)
        return 302
    return showproxy.forward(handler, row, method, rest, u.query, length)

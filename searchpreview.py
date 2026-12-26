"""`GET /search/preview` — 검색 창 미리보기 몸통(이슈 #1409 T11, 계획 결정 11, UX 결정 9·40·47, B22).

화면이 고른 행의 칸(`key`·`kind`·`href`·`line`·`q`)을 넘기면 종류별 몸통 HTML 조각을 낸다. 머리(이름·자리·Enter 가
여는 곳·단추)는 화면(`web/searchwin.js`)이 행 칸으로 그린다 — 여기는 열어 보지 않으면 모르는 것만 읽는다.

- 코드·글(저장소): `href` 의 `/code/<저장소>/<ref>/blob/<경로>#L<줄>` 을 읽어 `git cat-file` 한 번(크기 확인 한 번 더)으로
  맞은 줄 위아래 `AROUND` 줄. 줄이 없으면 질의가 처음 맞는 줄, 그것도 없으면 첫 줄이다. 이진·`MAX_BYTES` 넘는 파일은
  크기만.
- 저장소 밖 자리(`/f/<자리>/<경로>`): `fileview.resolve` 의 그물(자리 밖 `..`·링크·정규 파일 아님)을 그대로 지난 파일만
  읽는다. 글이면 위와 같고, 이진이면 종류·크기·고친 시각.
- 이슈(`/issues/<N>`): 상태, 본문 앞 `BODY_CHARS` 자, 마지막 기록 한 줄. 리포트(`/issues/<N>/report/<M>`)·결정은
  제목과 그 이슈의 제목·본문 앞부분.
- 관제소 화면(`a:<경로>`): 경로.
- 문서(`doc:…`, 이슈 #2203 판단 기록 결정 16): 관제소 문서 행은 절 목록(줄마다 그 절 링크, 자르지 않는다) → 한 줄 설명 →
  고친 날(값이 있을 때만) → 「원문은 코드 화면」. 절 행은 맞은 낱말 둘레의 절 글이 먼저이고 그다음 같은 꼴이다. 매뉴얼 행
  (`doc:m:`)은 맞은 낱말 둘레 글과 브랜드별 열기 링크다. 글은 본문 색인에서 읽는다.
- 워크트리 자리(이슈 #1722 D10): 창이 `dir`(워크트리 디렉터리 이름)·`path`(저장소 경로)를 함께 넘기면 그 워크트리의
  작업 사본을 워크트리 화면(`/live/<dir>/f/<경로>`)과 같은 경로 풀이로 읽는다 — `href` 의 커밋본은 행 글자와 어긋난다.
  허용 범위는 변경분 목록의 그 워크트리 슬롯 `files` 이고 그 밖은 빈 몸통이다. 심링크는 따라가지 않고 그 글자를 낸다.

검색 경로다 — 색인을 짓거나 갱신하지 않는다(그물 `tests/test_talk.py`). 읽기만 한다.
"""
import datetime
import html
import os
import re
import sqlite3
import subprocess
import urllib.parse

import branchsearch
import config
import docs_page
import fileview
import livediff
import reserve
import textindex
import tracker
import ui
import workspan

AROUND = 6                       # 맞은 줄 위아래(UX 결정 40)
MAX_BYTES = 256 * 1024           # 미리보기로 읽는 파일 상한(계획 결정 11)
BODY_CHARS = 220                 # 이슈 본문 앞부분(UX 결정 40)
GIT_TIMEOUT = 5
_REF = re.compile(r"^[0-9A-Za-z][\w./-]{0,199}$")
_CODE = re.compile(r"^/code/([\w-]+)/([^/]+)/blob/([^?#]+)(?:\?[^#]*)?(?:#L(\d+))?$")
_ISSUE = re.compile(r"^/issues/(\d{1,9})(?:/report/(\d{1,9}))?(?:[/?#].*)?$")
_DECISION = re.compile(r"^/decisions\?(?:.*&)?d=(\d{1,9})\.(\d{1,9})")


def _esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _meta(text):
    return f'<p class="meta">{_esc(text)}</p>'


def _size(n):
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f}KB"
    return f"{n / 1024 / 1024:.1f}MB"


def _hit_line(lines, line, q):
    if line and 1 <= line <= len(lines):
        return line
    needle = (q or "").strip().lower()
    for word in ([needle] + needle.split()) if needle else []:
        if not word:
            continue
        for i, t in enumerate(lines, 1):
            if word in t.lower():
                return i
    return 1


def _lines_html(text, line, q):
    """맞은 줄 위아래 `AROUND` 줄 — 줄 번호 칸 + 줄(맞은 줄은 `sw-hit`). 줄은 화면이 줄 바꿈한다."""
    lines = text.splitlines() or [""]
    hit = _hit_line(lines, line, q)
    lo, hi = max(1, hit - AROUND), min(len(lines), hit + AROUND)
    out = []
    for n in range(lo, hi + 1):
        cls = ' class="sw-hit"' if n == hit else ""
        out.append(f'<span{cls}><span class="sw-ln">{n}</span>{_esc(lines[n - 1])}</span>')
    return f'<pre class="pvcode">{"".join(out)}</pre>'


def _blob_text(raw):
    if b"\0" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


class _GitSlow(Exception):
    """git 이 `GIT_TIMEOUT` 안에 끝나지 않았다 — 미리보기는 안내 한 줄로 갈음한다."""


def _git(path, *args):
    try:
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        raise _GitSlow() from e
    return p.returncode, p.stdout


def _repo_file(repo, ref, path, line, q):
    spec = config.merge_repo(repo)
    if spec is None or not _REF.match(ref):
        return ""
    path = urllib.parse.unquote(path)
    if any(p in ("", ".", "..") for p in path.split("/")):
        return ""
    return _blob(spec["path"], f"{ref}:{path}", line, q, "이 기준에서 파일을 못 읽었다 — 열면 코드 화면이 까닭을 말한다",
                 "열면 코드 화면이 읽는다")


def _blob(top, obj, line, q, gone, slow):
    """저장소 `top` 의 `<커밋>:<경로>` 하나. `gone` 은 없을 때, `slow` 는 git 이 늦을 때 덧붙이는 글."""
    try:
        rc, out = _git(top, "cat-file", "-s", obj)
        if rc != 0:
            return _meta(gone)
        size = int(out.strip() or 0)
        if size > MAX_BYTES:
            return _meta(f"큰 파일 {_size(size)} — 미리보기는 {_size(MAX_BYTES)}까지")
        rc, raw = _git(top, "cat-file", "blob", obj)
    except _GitSlow:
        return _meta(f"git 이 {GIT_TIMEOUT}초 시간 안에 답하지 않았다 — {slow}")
    text = _blob_text(raw) if rc == 0 else None
    if text is None:
        return _meta(f"이진 파일 · {_size(size)}")
    return _lines_html(text, line, q)


def _place_file(place, parts, line, q):
    code, real = fileview.resolve(place, parts)
    if code != 200:
        return ""
    got = fileview.open_regular(real)          # `/f/` 와 같은 열기 — 링크로 바뀐 자리·FIFO·사라진 파일은 None
    if got is None:
        return _meta("파일이 사라졌거나 정규 파일이 아니다")
    f, st = got
    with f:
        when = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        ext = os.path.basename(real).rsplit(".", 1)[-1].lower() if "." in os.path.basename(real) else ""
        info = f"{ext or '확장자 없음'} · {_size(st.st_size)} · {when} 고침"
        if st.st_size > MAX_BYTES:
            return _meta(info)
        try:
            raw = f.read(MAX_BYTES)
        except OSError:
            return _meta(info)
    text = _blob_text(raw)
    if text is None:
        return _meta(info)
    return _meta(info) + _lines_html(text, line, q)


def _worktree_file(wdir, path, line, q):
    """워크트리 자리 — 목록의 그 워크트리 슬롯 `files` 에 든 경로만, 워크트리 화면과 같은 풀이(`livediff`)로 읽는다.
    상태 조회(git)를 부르지 않는다 — 허용 범위는 목록이 정한다. 다른 PC 의 것은 창구에 묻지 않고 목록이 적은 떠 둔 커밋에서 읽는다."""
    man = branchsearch.load_manifest()
    if man is None:
        return ""
    slot = next((s for s in man.slots if s.get("kind") == "worktree" and s.get("dir") == wdir
                 and path in (man.files.get(s["slot"]) or {})), None)
    if slot is None:
        return ""
    if slot.get("snap"):
        spec = config.merge_repo("edge")
        return _blob(spec["path"], f"{slot['snap']}:{path}", line, q, "떠 둔 것이 사라졌다 — 다음 모으기에서 목록이 바뀐다",
                     "열면 워크트리 화면이 읽는다") if spec else ""
    try:
        full = livediff.work_file(livediff.resolve(wdir), livediff.norm_path(path))
    except livediff.NotFound:
        return ""
    if full is None:
        return ""
    try:
        if os.path.islink(full):
            return _lines_html(os.readlink(full), line, q)
        size = os.path.getsize(full)
        if size > MAX_BYTES:
            return _meta(f"큰 파일 {_size(size)} — 미리보기는 {_size(MAX_BYTES)}까지")
        with open(full, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError:
        return _meta("파일이 사라졌거나 정규 파일이 아니다")
    text = _blob_text(raw)
    if text is None:
        return _meta(f"이진 파일 · {_size(len(raw))}")
    return _lines_html(text, line, q)


def _tracker_ro():
    """읽기 전용 연결(`mode=ro`) — 스키마·이관을 도는 쓰기 연결은 검색 경로에 무겁고 쓰기 잠금을 잡는다
    (`search._existing_reports` 와 같은 길, #1409 결정 이력 62). DB 가 없으면 None."""
    path = tracker.DB_PATH
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    return conn


def _issue_meta(conn, it):
    """이슈 미리보기 메타 줄 — 닫힌 처음 이슈는 일 상태를 말한다(이슈 #20134 판단 49: 「이슈 닫힘 … · 일 아직 — 막는 것 #M」·「완료 · 일 끝남 …」).
    그 밖과 일 층이 터진 경우는 지금 낱말(`reserve.state_word`)이다."""
    if it["state"] == "done":
        try:
            work = workspan.work_of(conn, it["id"])
            meta = workspan.preview_meta(work, it["id"]) if work else ""
        except Exception as e:  # noqa: BLE001 — 줄 하나 때문에 미리보기가 죽으면 안 된다
            workspan.warn(f"searchpreview #{it['id']}", e)
            meta = ""
        if meta:
            return meta
    return reserve.state_word(it)


def _issue(iid, rid=None):
    try:
        conn = _tracker_ro()
    except sqlite3.Error:
        return ""
    if conn is None:
        return ""
    try:
        it = tracker.get(conn, iid)
        if not it:
            return ""
        out = []
        if rid is not None:
            rep = tracker.get_report(conn, iid, rid)
            if rep:
                out.append(_meta(f"리포트 · {rep.get('created') or ''}"))
            out.append(_meta(f"이슈 #{iid} {it['title']}"))
        else:
            out.append(_meta(_issue_meta(conn, it)))
        body = " ".join((it.get("body") or "").split())
        if body:
            out.append(f"<p>{_esc(body[:BODY_CHARS])}{'…' if len(body) > BODY_CHARS else ''}</p>")
        if rid is None:
            logs = tracker.logs(conn, iid)
            if logs:
                last = " ".join((logs[0].get("text") or "").split())
                out.append(_meta(f"마지막 기록: {last[:BODY_CHARS]}"))
        return "".join(out)
    except sqlite3.Error:
        return ""
    finally:
        conn.close()


DOC_BEFORE = 6                   # 문서 발췌는 맞은 낱말 여섯 글자 앞에서 시작한다(판단 기록 11절 「발췌」)
DOC_SPAN = BODY_CHARS * 2        # 미리보기 문서 발췌 길이
MANUAL_KEY = "doc:m:"            # 매뉴얼 행 키 머리(색인기 원천 `manual`)


def _doc_excerpt(text, q):
    """맞은 낱말(질의 덩어리 가운데 처음 찾은 것) 여섯 글자 앞부터 `DOC_SPAN` 자. 못 찾으면 글 머리."""
    raw = " ".join((text or "").split())
    if not raw:
        return ""
    low, at = raw.lower(), -1
    for c in textindex.parse_chunks(q or ""):
        at = low.find(c)
        if at >= 0:
            break
    a = max(0, at - DOC_BEFORE) if at >= 0 else 0
    b = min(len(raw), a + DOC_SPAN)
    return f"<p>{'…' if a else ''}{_esc(raw[a:b])}{'…' if b < len(raw) else ''}</p>"


def _console_path(href):
    """콘솔 안 경로(`ui.url` 이 받는 꼴)인가 — `/` 로 시작하고 바깥 주소·제어 글자가 아니다."""
    try:
        ui.url(href)
    except ValueError:
        return False
    return True


def _doc_sections(head, current):
    """문서 행의 meta `secs` → 「이 문서의 절 N」 머리와 절 링크 목록(자르지 않는다 — 미리보기 칸이 스크롤한다).
    지금 고른 절은 굵게 선다."""
    meta = head.meta or {}
    secs = [s for s in (meta.get("secs") or []) if isinstance(s, (list, tuple)) and len(s) >= 2 and s[1]]
    if not secs:
        return ""
    name = meta.get("file") or head.key[len(textindex.DOC_KIND_PREFIX):]
    items = []
    for s in secs:
        label = _esc(s[0])
        if current == f"{head.key}#{s[1]}":
            label = f"<b>{label}</b>"
        cls = ' class="sub"' if len(s) > 2 and s[2] else ""
        items.append(f'<li{cls}><a href="{_esc(ui.url(docs_page.doc_href(name, str(s[1]))))}">{label}</a></li>')
    return _meta(f"이 문서의 절 {len(secs)} — 누르면 그 절로 간다") + f'<ul class="pvsecs">{"".join(items)}</ul>'


def _doc(key, kind, q):
    """문서·매뉴얼 행의 몸통(이슈 #2203). 색인이 없거나 키가 없으면 빈 문자열."""
    kinds = (kind,) if kind.startswith(textindex.DOC_KIND_PREFIX) else textindex.doc_state().kinds
    if key.startswith(MANUAL_KEY):
        got = textindex.lookup([key], kinds=kinds)
        if not got:
            return ""
        # 브랜드 주소는 콘솔 안 경로(`/docs/<브랜드>/…`)라 접두를 붙인다 — 그 꼴이 아닌 값은 링크로 내지 않는다
        links = [f'<a href="{_esc(ui.url(b["href"]))}">{_esc(b.get("label") or b.get("key"))} 에서 열기</a>'
                 for b in ((got[0].meta or {}).get("brands") or []) if isinstance(b, dict) and _console_path(b.get("href"))]
        brands = f'<p class="pvbrands">{" · ".join(links)}</p>' if links else ""
        return _doc_excerpt(textindex.doc_body(key), q) + brands
    head_key = key.split("#", 1)[0]
    got = {h.key: h for h in textindex.lookup(list(dict.fromkeys([key, head_key])), kinds=kinds)}
    if key not in got:
        return ""
    head = got.get(head_key)
    name = head_key[len(textindex.DOC_KIND_PREFIX):]
    secs = _doc_sections(head, key) if head is not None else ""
    if key == head_key:
        lead = " ".join((textindex.doc_body(key) or "").split())
        out = secs + (f"<p>{_esc(lead)}</p>" if lead else "")
    else:
        out = _doc_excerpt(textindex.doc_body(key), q) + secs
    day = docs_page._day(docs_page._modified(docs_page.load_status(), name))
    if day:
        out += _meta(f"고친 날 {day}")          # 값이 없으면 칸을 그리지 않는다(설계 10.4)
    src = docs_page.src_href(name)             # 관제소가 든 저장소를 못 찾았으면 링크를 뺀다
    return out + (f'<p><a href="{_esc(ui.url(src))}">원문은 코드 화면</a></p>' if src else "")


def render(params):
    """`params` = 질의 문자열 사전(값은 목록). 몸통 HTML 조각(없으면 빈 문자열)."""
    def one(k):
        return (params.get(k) or [""])[0]
    key, href, q = one("key"), one("href"), one("q")
    try:
        line = int(one("line") or 0)
    except ValueError:
        line = 0
    if key.startswith("a:"):
        return _meta(f"관제소 메뉴 화면 {key[2:]}")
    if key.startswith(textindex.DOC_KIND_PREFIX):
        return _doc(key, one("kind"), q)
    if one("dir"):
        return _worktree_file(one("dir"), one("path"), line, q)
    m = _CODE.match(href)
    if m:
        repo, ref, path, hl = m.groups()
        return _repo_file(repo, urllib.parse.unquote(ref), path, line or int(hl or 0), q)
    if href.startswith(fileview.PREFIX):
        try:
            place, parts = fileview.split(href.split("?", 1)[0].split("#", 1)[0])
        except UnicodeDecodeError:
            return ""                          # 깨진 퍼센트 인코딩(`%ff`) — `/f/` 도 404 다
        return _place_file(place, parts, line, q) if parts else ""
    m = _ISSUE.match(href)
    if m:
        return _issue(int(m.group(1)), int(m.group(2)) if m.group(2) else None)
    m = _DECISION.match(href)
    if m:
        return _issue(int(m.group(1)), None)
    return ""

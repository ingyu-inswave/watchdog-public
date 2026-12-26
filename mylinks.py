"""mylinks — 「내 링크」 저장값의 적재·저장·데우기(이슈 #20434 판 1). 화면은 여기 없다(설정 화면의 카드가 이 함수들을 부른다).

값은 사람 설정 `KEY = "links.mine"` 한 줄의 JSON 목록이고 행은 `{"id": "my-<16진 8자>", "name", "url", "show"}` 다. `url` 은
사람이 적은 주소, `show` 는 관제소를 거쳐 열 때의 등록 열쇠(`showreg`, 없으면 빈 값)다. 같은 포트의 등록은 열쇠 하나에 첫 경로도
하나만 기억하므로 링크마다의 경로는 `url` 에서 다시 뽑는다(`href`).

적재는 관대하고(걸리는 행만 버린다 — 저장값 하나 때문에 모든 화면이 죽지 않는다) 저장은 엄격하다(하나라도 걸리면 아무것도 안
쓴다). 거절은 `ValueError(사람이 읽는 한 줄)` 이고 등록 거절은 `showreg.Refused` 그대로다. 문구의 정본은 시안
`specs/2026-12-15-own-tools-links-mockups/src/view.js` 다.

쓰기는 읽기까지 쓰기 잠금(`BEGIN IMMEDIATE`) 하나 안이다 — 콘솔은 스레드가 여럿이라, 밖에서 읽으면 동시에 더한 링크 하나를 잃는다.
포트를 묻는 등록은 몇 초 걸릴 수 있어 잠금 밖에서 먼저 한다.

`showreg` 는 함수 안에서 싣는다 — 그쪽도 이 모듈을 쓴다(`purge` 가 링크의 등록을 남기고 `register` 가 바뀐 열쇠를 알린다)."""
import json
import re
import secrets
import sqlite3
import threading
import unicodedata
import urllib.parse

import config
import hotkeys
import people
import tracker
import ui

KEY = "links.mine"
MAX = 20
NAME_MAX = 40
URL_MAX = 2000

_ID_RE = re.compile(r"my-[0-9a-f]{8}")
_SCHEME_RE = re.compile(r"https?://", re.I)
_HOST_BAD_RE = re.compile(r'[\x00-\x20\x7f#/<>?@\[\\\]^|%]')      # 브라우저가 호스트로 안 받는 글자(`:` 은 IPv6 몫이라 뺐다)
_HOST_MAPPED = frozenset("\u3002\uff0e\uff61")      # 브라우저가 마침표로 맞추는 글자 — 파이썬이 본 호스트와 다른 곳으로 간다
_BIDI = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200e\u200f")      # 글 순서를 바꾸는 방향 제어 글자
_GONE = "이 링크가 없다. 다른 화면에서 지웠을 수 있다."
_CHANGED = "그 사이 이 링크가 바뀌었다. 다시 연 뒤 고친다."

_warm_lock = threading.Lock()       # 읽기와 갈아 끼우기가 한 덩이여야 늦게 끝난 쪽이 옛 목록을 되덮지 않는다


# ── 검사 ────────────────────────────────────────────────────────────────────────────────────

def _host(url):
    """`http(s)://` 주소의 호스트(소문자) — 꼴이 틀리면 빈 값. 포트가 숫자가 아니거나 넘쳐도 틀린 것이다(브라우저와 같다).
    호스트 자리의 역슬래시도 받지 않는다 — 브라우저는 `/` 로 읽어 파이썬이 본 호스트와 다른 곳으로 간다."""
    try:
        p = urllib.parse.urlsplit(url)
        p.port      # noqa: B018 — 틀린 포트면 여기서 던진다
        host = p.hostname or ""
    except ValueError:
        return ""
    if "\\" in p.netloc or _HOST_BAD_RE.search(host):
        return ""
    # 서식 글자(Cf: U+200B·U+00AD 등)는 브라우저가 지우고, 전각·표의 마침표는 `.` 로 맞춘다 — 둘 다 우리가 본 것과 다른 호스트가 된다
    return "" if any(c in _HOST_MAPPED or unicodedata.category(c) == "Cf" for c in host) else host


def _odd(text):
    """제어 문자·줄 가름·짝 없는 대리 글자가 들었나 — 대리 글자는 화면을 UTF-8 로 낼 때 던진다."""
    return any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in text)


def _name_problem(name):
    if _odd(name) or any(c in _BIDI for c in name):       # ZWJ·ZWNJ 는 이모지와 글자 이음에 쓰니 받는다
        return "이름에 쓸 수 없는 글자가 있다."
    if not any(c.isprintable() and not c.isspace() for c in name):       # 안 보이는 글자만 있어도 빈 이름이다
        return "이름을 적는다. 메뉴에 이 글자로 선다."
    return ""


def _url_problem(url):
    if not url:
        return "주소를 적는다."
    if not _SCHEME_RE.match(url):
        return ("주소 앞에 http:// 나 https:// 가 있어야 한다." if suggest(url)
                else "http:// 나 https:// 로 시작하는 주소만 넣는다.")
    if _odd(url) or re.search(r"\s", url):
        return "주소에 빈칸이나 쓸 수 없는 글자가 있다."
    if not _host(url) or config.link_problem("my-link", "x", url, ""):      # 뒤쪽은 메뉴가 쓰는 검사 — 여기를 지난 주소는 거기도 지난다
        return "주소 꼴이 아니다. 예: http://127.0.0.1:포트/"
    return ""


def _tidy(name, url):
    """사람이 적은 글의 앞뒤 빈칸을 떼고 스킴을 소문자로."""
    name, url = (name or "").strip(), (url or "").strip()
    m = _SCHEME_RE.match(url)
    return name, (m.group().lower() + url[m.end():] if m else url)


def problems(rows, name, url, own=""):
    """칸마다의 까닭 `{"name": 글, "url": 글}` — 걸린 칸만 든다. `own` 은 고치는 링크의 id(제 이름·주소와는 겹치지 않는다).
    저장은 첫 까닭 하나를 `ValueError` 로 낸다. 화면이 칸마다 글을 세우려면 이것을 부른다."""
    name, url = _tidy(name, url)
    others = [r for r in rows if r["id"] != own]
    out = {}
    why = _name_problem(name)
    if not why and len(name) > NAME_MAX:
        why = f"이름은 {NAME_MAX}자까지 적는다."
    if not why and any(r["name"] == name for r in others):
        why = "같은 이름의 링크가 이미 있다."
    if why:
        out["name"] = why
    why = f"주소는 {URL_MAX}자까지 적는다." if len(url) > URL_MAX else _url_problem(url)
    if not why:
        same = ([r["name"] for r in others if r["url"] == url]
                + [label for lid, label, u in ui.EXT_LINKS if u == url and not _ID_RE.fullmatch(lid)])
        why = f"「{same[0]}」 링크가 이미 이 주소다." if same else ""
    if why:
        out["url"] = why
    return out


def _check(rows, name, url, own=""):
    for why in problems(rows, name, url, own).values():
        raise ValueError(why)


def _check_room(rows):
    if len(rows) >= MAX:
        raise ValueError(f"링크는 {MAX}개까지 둔다. 안 쓰는 링크를 지우고 더한다.")


def here(url):
    """관제소 PC 안의 주소인가 — 루프백이거나 이 머신의 주소. 이름이면 풀어 본다."""
    import showreg
    host = _host(url)
    return bool(host) and (showreg.loopback_host(host) or showreg.local_host(host))


def suggest(url):
    """스킴이 빠진 주소의 고친 글, 고칠 것이 없으면 빈 값 — 규칙은 시안 `view.js` 의 `suggest` 다."""
    u = (url or "").strip()
    if (re.match(r"[a-z][a-z0-9+.-]*://|(?:javascript|data|file|mailto|ftp|tel):", u, re.I)
            or re.search(r"\s", u) or u.startswith("/") or _odd(u)):
        return ""
    host = _host("http://" + u)
    if not host:
        return ""
    plain = (re.search(r":\d+", u) or re.fullmatch(r"\d+(\.\d+){3}", host) or "." not in host
             or here("http://" + u))            # 이름을 푸는 일이라 맨 뒤다
    return ("http://" if plain else "https://") + u


# ── 읽기 ────────────────────────────────────────────────────────────────────────────────────

def _row(raw):
    """저장값·되돌리기 글의 한 행 → 멀쩡한 행 dict, 아니면 None. 열쇠 꼴이 아닌 `show` 는 빈 값(적은 주소로 연다)."""
    import showreg
    if not isinstance(raw, dict):
        return None
    rid, name, url, show = (raw.get(k) for k in ("id", "name", "url", "show"))
    if not (isinstance(rid, str) and _ID_RE.fullmatch(rid) and isinstance(name, str) and isinstance(url, str)):
        return None
    if _name_problem(name) or not url.startswith(("http://", "https://")) or _url_problem(url):
        return None
    return {"id": rid, "name": name, "url": url,
            "show": show if isinstance(show, str) and showreg.KEY_RE.fullmatch(show) else ""}


def load(conn):
    """저장값 → 행 목록(관대). 깨진 JSON 은 빈 목록, 꼴이 틀리거나 주소가 걸리는 행과 겹친 id 의 뒤 행은 버린다."""
    try:
        val = json.loads(people.pref_get(conn, KEY, None, "") or "[]")
    except (ValueError, RecursionError):
        return []
    out = {}
    for raw in val if isinstance(val, list) else []:
        row = _row(raw)
        if row is not None:
            out.setdefault(row["id"], row)
    return list(out.values())


def show_keys(conn):
    """내 링크가 쓰는 등록 열쇠 — `showreg.purge` 가 지우지 않을 행이다."""
    return {r["show"] for r in load(conn) if r["show"]}


def why(conn, row):
    """관제소를 거쳐 여는 링크가 안 열리는 까닭 — 열리면 빈 값. 등록이 없으면 `gone`, 나머지는 `showreg.check_live` 의
    `down`·`moved`·`console`·`unsure`·`far`, 다른 PC 의 것이면 `showreg.FAR_WHY` 그대로다. 적은 주소로 여는 링크는 늘 빈 값이다. 포트를 물으니 몇 초 걸릴 수 있다."""
    import showreg
    if not row["show"]:
        return ""
    return why_of(showreg.get(conn, row["show"]))


def why_of(reg):
    """`why` 의 포트 묻기 절반 — 읽어 둔 등록(없으면 None)만 받아 DB 에 닿지 않는다. 여러 스레드가 나눠 물을 때 쓴다."""
    import showreg
    return showreg.check_live_cached(reg) if reg else "gone"


def state(conn, row):
    """링크의 지금(배지 한 낱말) — 열린다 `""`, 도구가 꺼졌다 `"down"`, 나머지 까닭(`why`)은 모두 닫혔다 `"closed"`."""
    got = why(conn, row)
    return got if got in ("", "down") else "closed"


def href(row):
    """메뉴가 여는 주소 — 등록이 있으면 콘솔 안 경로 `/show/<열쇠>/<이 링크의 경로>`, 없으면 적은 주소."""
    import showreg
    if not row["show"]:
        return row["url"]
    path = showreg.app_path({"key": row["show"], "kind": "port"}, showreg.url_sub(row["url"]))
    frag = urllib.parse.urlsplit(row["url"].strip()).fragment      # `url_sub` 가 떼는 `#조각` — 해시 라우터 앱이 첫 쪽으로 떨어지지 않게
    if frag:
        path += "#" + urllib.parse.quote(frag, safe="!$&'()*+,/:;=?@[]%-._~#")
    return path


# ── 쓰기 ────────────────────────────────────────────────────────────────────────────────────

def _write(conn, work):
    """쓰기 잠금을 쥐고 읽어 `work(행 목록)` 이 제자리에서 고친 것을 쓴다 → `work` 의 답. 던지면 아무것도 안 쓴다.

    부르는 쪽이 열어 둔 트랜잭션은 여기서 **커밋한다**(쓰기 잠금을 새로 잡으려면 먼저 닫아야 한다)."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = load(conn)
        out = work(rows)
        people.pref_set(conn, KEY, None, json.dumps(rows, ensure_ascii=False))      # 여기서 커밋한다
    finally:
        if conn.in_transaction:
            conn.rollback()
    warm(conn)
    return out


def _find(rows, link_id):
    for i, r in enumerate(rows):
        if r["id"] == link_id:
            return i
    raise ValueError(_GONE)


def _register(conn, name, url, was=""):
    """이 머신 포트를 등록한다 → 열쇠. 거절은 `showreg.Refused` 그대로. `was` 는 이 링크가 쓰던 열쇠다 — 그것이 다른 PC 의 것이고 주소의 호스트가
    같으면 그 PC 에 등록한다. 같은 글자의 주소가 관제소에서는 딴 프로그램이다."""
    import showreg
    old = showreg.get(conn, was) if was else None
    at = {"pc": old["pc"]} if old and old.get("pc") and _host(old["target"]) == _host(url) else {}
    row, _existing = showreg.register(conn, url, issue=None, title=name, session="", now=tracker._now(), **at)
    return row["key"]


def _covers(conn, key, url):
    """등록 `key` 가 남아 있고 `url` 과 같은 자리(스킴·호스트·포트)인가."""
    import showreg
    reg = showreg.get(conn, key) if key else None
    if reg is None:
        return False
    a, b = urllib.parse.urlsplit(reg["target"]), urllib.parse.urlsplit(url)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def add(conn, name, url, *, show):
    """맨 뒤에 더한다 → 새 행. `show` 면 관제소를 거쳐 열게 포트를 등록한다."""
    name, url = _tidy(name, url)
    rows = load(conn)
    _check(rows, name, url)
    _check_room(rows)
    key = _register(conn, name, url) if show else ""

    def work(rows):
        _check(rows, name, url)             # 묻는 사이 다른 탭이 같은 것을 더했을 수 있다
        _check_room(rows)
        new = "my-" + secrets.token_hex(4)
        while any(r["id"] == new for r in rows):
            new = "my-" + secrets.token_hex(4)
        rows.append({"id": new, "name": name, "url": url, "show": key})
        return rows[-1]
    return _write(conn, work)


def edit(conn, id, name, url, *, show):
    """이름·주소·여는 길을 고친다 → 고친 행. id 가 그대로라 단축키 글자도 남는다. 이미 등록한 같은 포트면 다시 묻지 않는다 —
    꺼 둔 도구의 이름만 고치는데 「듣는 서버가 없다」로 거절되지 않게."""
    name, url = _tidy(name, url)
    rows = load(conn)
    old = rows[_find(rows, id)]
    _check(rows, name, url, id)
    keep = bool(show) and _covers(conn, old["show"], url)
    key = _register(conn, name, url, old["show"]) if show and not keep else ""

    def work(rows):
        row = rows[_find(rows, id)]
        _check(rows, name, url, id)
        if keep and not _covers(conn, row["show"], url):
            raise ValueError(_CHANGED)
        row.update(name=name, url=url, show=row["show"] if keep else key)
        return row
    return _write(conn, work)


def remove(conn, id):
    """지운다 → 지운 행(되돌리기가 `restore` 에 다시 준다). 등록은 끄지 않는다 — 이미 나눈 주소를 말없이 닫지 않는다."""
    return _write(conn, lambda rows: rows.pop(_find(rows, id)))


def restore(conn, row, at):
    """지운 행을 같은 id 로 `at` 번째(0부터, 넘치면 맨 끝)에 되돌린다 → 그 행."""
    row = _row(row)
    if row is None:
        raise ValueError("되돌릴 링크를 읽지 못했다.")

    def work(rows):
        if any(r["id"] == row["id"] for r in rows):
            raise ValueError("되돌릴 링크가 이미 있다.")
        _check(rows, row["name"], row["url"])
        _check_room(rows)
        rows.insert(max(0, at), row)
        return row
    return _write(conn, work)


def move(conn, id, step):
    """한 칸 앞(-1)이나 뒤(1)로 옮긴다. 끝에서는 그대로다."""
    if step not in (-1, 1):
        raise ValueError(f"한 칸씩만 옮긴다: {step!r}")

    def work(rows):
        i = _find(rows, id)
        if 0 <= i + step < len(rows):
            rows[i], rows[i + step] = rows[i + step], rows[i]
    _write(conn, work)


def relink(conn, id):
    """닫힌 링크의 포트를 지금 뜬 프로그램으로 다시 등록한다 → 고친 행. 같은 등록을 쓰던 다른 링크도 함께 옮긴다."""
    rows = load(conn)
    old = dict(rows[_find(rows, id)])
    key = _register(conn, old["name"], old["url"], old["show"])

    def work(rows):
        row = rows[_find(rows, id)]
        if row["url"] != old["url"]:
            raise ValueError(_CHANGED)
        for r in rows:
            if old["show"] and r["show"] == old["show"]:
                r["show"] = key
        row["show"] = key
        return row
    return _write(conn, work)


def swap_key(conn, old, new):
    """등록 열쇠가 바뀌었다(`showreg.register` 의 `replaced`) → 고친 링크 수. 쓰는 링크가 없으면 쓰지 않는다."""
    if old not in show_keys(conn):
        return 0

    def work(rows):
        hit = [r for r in rows if r["show"] == old]
        for r in hit:
            r["show"] = new
        return len(hit)
    return _write(conn, work)


def warm(conn=None):
    """DB → 메뉴(`ui.set_my_links`)와 단축키 칸(`hotkeys.warm`). DB 실패는 삼키고 메뉴를 종전대로 둔다. 성공이면 True."""
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            with _warm_lock:
                ui.set_my_links([(r["id"], r["name"], href(r)) for r in load(conn)])
                return hotkeys.warm(conn)
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return False

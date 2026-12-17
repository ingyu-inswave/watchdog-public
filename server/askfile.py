"""팀원 요청(이슈 #20494) — 서버에 올린 파일(설계서 5.5).

행은 표 `ask_file`, 본문은 서버 폴더 `ask-files/<행 번호>` 한 파일이다(폴더 0700, 파일 0600). 폴더는 새 환경변수 없이
`issue_file.FILES_DIR` 의 옆에서 부를 때마다 계산한다 — 시험의 격리가 그대로 듣고 systemd 유닛도 안 고친다. 이 폴더는 서버
백업(`state_backup.server_sources`)에 없다: 14일 남는 사본에 기한을 넘긴 본문이 살아 있지 않게 하려는 것이다.

- **보내기 전**(`issue_id` 가 비었다)에는 초안에 달리고 `expires=0` 이다. 기한으로 안 치고, 초안을 버릴 때나 30일 손대지
  않은 초안을 정리할 때 함께 지운다.
- **보낸 뒤**(`issue_id` 가 찼다)에는 `expires>0`(보낸 때부터 센 초 시각)이고, 지나거나 물은 사람이 끄면 링크가 「기한이
  지났다」(410)이고 본문은 **다음 쓰기** 때 지운다(`sweep`). 행·이름·크기는 남는다.
- **디스크와 트랜잭션.** 본문은 행을 넣은 뒤 쓰고, 트랜잭션을 버리면 쓴 본문을 지운다(`cleanup` 목록 — `db.tx` 의 `on_abort`).
  본문 지우기는 커밋 **뒤**에 한다(`after` 목록) — 커밋 못 한 쓰기가 남긴 행을 가리키던 본문을 먼저 지우면 안 된다.
- **보여 주는 꼴은 이름이 아니라 정해 둔 표로 가른다**(`view_type`). 그림·PDF 는 첫 바이트, HTML 은 `.html`·`.htm` 이고 UTF-8,
  글은 정해 둔 확장자이고 NUL 없는 UTF-8, 나머지(SVG 포함)는 내려받기다."""
import hashlib
import os
import time
import urllib.parse

import issue_file
import issue_report
import tracker

from server import db
from server.app import ApiError, Response

MAX_BYTES = 20 * 1024 * 1024          # 파일 하나(코드 상수)
MAX_FILES = 10                         # 한 요청(초안)에 달 수 있는 수
DAYS = (1, 7, 30)                      # `share.DAYS` 와 같다
DEFAULT_DAYS = 7
NAME_MAX = 200
DRAFT_KEEP_DAYS = 30

TEXT_EXTS = frozenset(("txt", "md", "log", "sql", "json", "csv", "tsv", "diff", "patch", "yml", "yaml"))
HTML_EXTS = frozenset(("html", "htm"))
OCTET = "application/octet-stream"
HTML_CTYPE = "text/html; charset=utf-8"
TEXT_CTYPE = "text/plain; charset=utf-8"
# 보인 HTML 은 스크립트·폼·바깥 자원이 막히고 포털과 다른 출처로 친다. PDF 는 `sandbox` 를 안 단다(Chrome 의 PDF 보기가 안 선다).
HTML_CSP = issue_report.REPORT_CSP + "; sandbox"


def _bad(message, *fields):
    return ApiError(400, "bad_request", message, fields=list(fields))


def _not_found(what):
    return ApiError(404, "not_found", f"없는 {what}다")


# ── 서버 폴더 ─────────────────────────────────────────────────────────

def files_dir():
    return os.path.join(os.path.dirname(issue_file.FILES_DIR.rstrip("/")), "ask-files")      # 끝 `/` 가 있어도 첨부 트리 옆이다


def path_for(fid):
    return os.path.join(files_dir(), str(int(fid)))


def write_body(fid, data):
    """본문을 쓴다 — 폴더 0700, 파일 0600. 행 번호가 이름이라 같은 번호를 다시 쓰면 덮는다."""
    d = files_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)                                    # umask 가 깎은 폴더도 0700 으로
    fd = os.open(path_for(fid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def remove_body(fid):
    try:
        os.remove(path_for(fid))
    except FileNotFoundError:
        pass


def remove_bodies(fids):
    """본문들을 지운다 — 하나가 안 지워져도 나머지는 지운다(끝난 쓰기의 뒷정리라 던지지 않는다)."""
    for fid in fids:
        try:
            remove_body(fid)
        except OSError as e:
            print(f"[server] 요청 파일 본문을 못 지웠다 {fid}: {e}", flush=True)


def read(conn, fid):
    """본문 바이트 — 디스크에 없으면 None(행은 있는데 본문이 없는 것은 「파일이 없다」, 기한이 지난 것과 다른 답이다)."""
    try:
        with open(path_for(fid), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def clean_name(name):
    """올린 이름 → 저장할 이름. 제어 문자(CR·LF·NUL 등)를 빼고 경로 구분자는 `_` 로, 빈 이름과 긴 이름은 400."""
    if not isinstance(name, str):
        raise _bad("name 은 글이다", "name")
    out = "".join(ch for ch in name if ch.isprintable()).replace("/", "_").replace("\\", "_").strip()
    if not out:
        raise _bad("파일 이름이 비었다", "name")
    if len(out) > NAME_MAX:
        raise _bad(f"파일 이름은 {NAME_MAX}자까지다", "name")
    return out


def file_dict(r):
    return {"id": r["id"], "name": r["name"], "bytes": r["bytes"], "days": r["days"], "expires": r["expires"],
            "draft_id": r["draft_id"], "issue_id": r["issue_id"]}


def expired(row, now=None):
    """보낸 파일의 기한이 지났나 — `expires=0`(초안의 것·기한 없음)은 기한으로 안 친다."""
    return row["expires"] > 0 and row["expires"] <= (int(time.time()) if now is None else now)


# ── 초안의 파일 ───────────────────────────────────────────────────────

def _bump(conn, draft_id):
    conn.execute("UPDATE ask_draft SET rev=rev+1, updated=? WHERE id=?", (tracker._now(), draft_id))


def add(conn, owner_id, draft_id, name, data, days, *, cleanup=None):
    """초안에 파일을 단다 → 파일 줄. `tx` 안에서 부른다(`cleanup` 은 그 `tx` 의 `on_abort` 목록 — 버리면 쓴 본문을 지운다).
    남의 초안·없는 초안은 404, 답 초안은 422 `request_only`, 날수가 1·7·30 이 아니면 400, 빈 파일 400, 20MB 초과 413, 열한 번째는 422 `too_many_files`."""
    d = conn.execute("SELECT kind FROM ask_draft WHERE id=? AND owner_id=?", (draft_id, owner_id)).fetchone()
    if d is None:
        raise _not_found("초안이")
    if d["kind"] != "request":       # 답은 글뿐이다 — 답을 보낼 때 초안과 함께 조용히 사라질 파일을 받지 않는다
        raise ApiError(422, "request_only", "파일은 요청 초안에만 단다 — 답의 근거는 글로 적는다")
    if isinstance(days, bool) or days not in DAYS:
        raise _bad(f"days 는 {'·'.join(map(str, DAYS))} 가운데 하나다", "days")
    if not data:
        raise _bad("빈 파일이다")
    if len(data) > MAX_BYTES:
        raise ApiError(413, "too_large", f"파일 상한({MAX_BYTES})을 넘는다", limit=MAX_BYTES)
    clean = clean_name(name)
    if conn.execute("SELECT COUNT(*) FROM ask_file WHERE draft_id=?", (draft_id,)).fetchone()[0] >= MAX_FILES:
        raise ApiError(422, "too_many_files", f"한 요청에 파일은 {MAX_FILES}개까지다", limit=MAX_FILES)
    fid = conn.execute("INSERT INTO ask_file(owner_id, draft_id, name, sha256, bytes, days, expires)"
                       " VALUES (?, ?, ?, ?, ?, ?, 0)",
                       (owner_id, draft_id, clean, hashlib.sha256(data).hexdigest(), len(data), days)).lastrowid
    if cleanup is not None:
        cleanup.append(lambda: remove_body(fid))              # 쓰다 멎은 본문도 지운다
    write_body(fid, data)
    _bump(conn, draft_id)
    return file_dict(conn.execute("SELECT * FROM ask_file WHERE id=?", (fid,)).fetchone())


def set_days(conn, owner_id, draft_id, fid, days):
    """초안 파일을 보여 줄 날수를 고친다. 저장과 같은 `tx` 안에서 부른다(초안의 `rev` 는 그 저장이 올린다). 날수가 틀리면 400, 남의 것이거나
    그사이 뺀 파일이면 아무것도 안 한다 — 글을 저장하는 일이 파일 한 줄 때문에 막히지 않게."""
    if isinstance(days, bool) or days not in DAYS:
        raise _bad(f"days 는 {'·'.join(map(str, DAYS))} 가운데 하나다", "days")
    conn.execute("UPDATE ask_file SET days=? WHERE id=? AND draft_id=? AND owner_id=?", (days, fid, draft_id, owner_id))


def drop(conn, owner_id, draft_id, fid, *, after):
    """초안의 파일을 뺀다 → 뺀 줄. 본문은 커밋 뒤에 지우도록 `after` 에 얹는다."""
    r = conn.execute("SELECT * FROM ask_file WHERE id=? AND draft_id=? AND owner_id=?", (fid, draft_id, owner_id)).fetchone()
    if r is None:
        raise _not_found("파일이")
    conn.execute("DELETE FROM ask_file WHERE id=?", (fid,))
    _bump(conn, draft_id)
    after.append(lambda: remove_body(fid))
    return file_dict(r)


def drop_draft_files(conn, draft_id, *, after):
    """초안을 버릴 때 그 파일 줄을 모두 지운다. 본문은 커밋 뒤(`after`)."""
    ids = [r[0] for r in conn.execute("SELECT id FROM ask_file WHERE draft_id=?", (draft_id,))]
    conn.execute("DELETE FROM ask_file WHERE draft_id=?", (draft_id,))
    if ids:
        after.append(lambda: remove_bodies(ids))


def draft_files(conn, draft_id):
    return [file_dict(r) for r in conn.execute("SELECT * FROM ask_file WHERE draft_id=? ORDER BY id", (draft_id,))]


# ── 보낸 요청의 파일 ──────────────────────────────────────────────────

def off(conn, j, login, iid, fid):
    """물은 사람이 파일을 끈다 — 기한을 지금으로 적고 `ask` 변경을 일지에 한 줄 더 쓴다. 본문은 다음 쓰기 때 지운다.
    물은 사람이 아니면 403 `not_sender`, 이 요청의 파일이 아니면 404. 이미 기한이 지났으면 아무것도 안 쓴다."""
    from server import journal
    r = conn.execute("SELECT * FROM ask_file WHERE id=? AND issue_id=?", (fid, iid)).fetchone()
    ask = conn.execute("SELECT from_login FROM ask WHERE issue_id=?", (iid,)).fetchone()
    if r is None or ask is None:
        raise _not_found("파일이")
    if (ask["from_login"] or "").lower() != (login or "").lower():
        raise ApiError(403, "not_sender", "파일은 요청을 보낸 사람만 끌 수 있다")
    if expired(r):
        return file_dict(r)
    conn.execute("UPDATE ask_file SET expires=? WHERE id=?", (int(time.time()), fid))
    j.add("ask", "update", iid, issue_id=iid, fields=["files"], data=lambda: journal.ask_row(conn, iid))
    return file_dict(conn.execute("SELECT * FROM ask_file WHERE id=?", (fid,)).fetchone())


def sweep(conn, now):
    """다음 쓰기 때의 정리 — ① 30일 손대지 않은 초안과 그 파일 ② 기한이 지난(보낸) 파일의 본문. 둘 다 부르는 쪽이 `tx` 밖에서
    부른다. 행은 ②에서 안 지운다(이름과 크기가 요청에 남는다). 본문 없는 행 쪽에서 본문 폴더를 훑지 않고, 폴더에서 행 없는 파일은
    지우지 않는다(다른 연결이 막 쓴 본문일 수 있다)."""
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - DRAFT_KEEP_DAYS * 86400))
    old = [r[0] for r in conn.execute("SELECT id FROM ask_draft WHERE updated < ?", (cutoff,))]
    after = []
    if old:
        with db.tx(conn):
            for did in old:
                # 읽은 뒤 그사이 고친 초안은 살린다 — 안에서 다시 확인한다
                if conn.execute("SELECT 1 FROM ask_draft WHERE id=? AND updated < ?", (did, cutoff)).fetchone() is None:
                    continue
                drop_draft_files(conn, did, after=after)
                conn.execute("DELETE FROM ask_draft WHERE id=?", (did,))
        for fn in after:
            fn()
    d = files_dir()
    if not os.path.isdir(d):
        return
    on_disk = {int(n) for n in os.listdir(d) if n.isdigit()}
    if on_disk:
        gone = [r[0] for r in conn.execute("SELECT id FROM ask_file WHERE issue_id IS NOT NULL AND expires>0 AND expires<=?",
                                           (now,)) if r[0] in on_disk]
        remove_bodies(gone)


# ── 보여 주는 꼴 ──────────────────────────────────────────────────────

def _ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def text_of(data):
    """글로 된 파일의 글 — NUL 이 있거나 UTF-8 이 아니면 None(글로 치지 않는다). 보여 주기와 비밀값 검사가 같은 잣대를 쓴다."""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


_BOMS = ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))


def scan_text_of(name, data):
    """비밀값 검사가 훑을 글 — 글이 아니면 None. 보여 주기(`text_of`)보다 넓다: UTF-8 과 BOM 이 있는 UTF-16·32(윈도우의 `.reg`·
    `.ini`)는 이름과 상관없이, 나머지(CP949 등)는 **글 확장자**(`TEXT_EXTS`·`HTML_EXTS`)일 때만 `errors="replace"` 인 UTF-8 로
    풀어 그 안의 ASCII 비밀값이 걸리게 한다. BOM 없이 NUL 이 든 것과 글 확장자가 아닌 UTF-8 밖 파일은 바이너리라 건너뛴다."""
    text = text_of(data)
    if text is not None:
        return text
    for bom, codec in _BOMS:
        if data.startswith(bom):
            return data.decode(codec, "replace")
    if b"\0" in data or _ext(name) not in TEXT_EXTS | HTML_EXTS:
        return None
    return data.decode("utf-8", "replace")


def _utf8_text(data):
    return text_of(data) is not None


def view_type(name, data):
    """그 자리에서 보일 꼴(`Content-Type`) — 못 보이면 None(내려받기). 그림·PDF 는 첫 바이트가 정하고 이름이 정하지 않는다.
    HTML·글은 확장자가 후보를 좁히고 UTF-8 이어야 한다. SVG 는 같은 출처에서 스크립트를 돌려 내려받기다."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    ext = _ext(name)
    if ext in HTML_EXTS and _utf8_text(data):
        return HTML_CTYPE
    if ext in TEXT_EXTS and _utf8_text(data):
        return TEXT_CTYPE
    return None


def disposition(kind, name):
    """`Content-Disposition` — 한글·따옴표·줄바꿈이 든 이름도 머리를 못 깨게 ASCII 대체 이름과 RFC 5987 `filename*` 를 함께 낸다."""
    shown = "".join(ch for ch in str(name) if ch.isprintable())
    fallback = "".join(ch if ch.isascii() and ch not in '"\\;%' else "_" for ch in shown) or "file"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{urllib.parse.quote(shown, safe='')}"


def view_response(row, data, *, download=False):
    """파일 본문 응답 — 모든 응답에 `no-store` 와 `nosniff`. HTML 만 `REPORT_CSP; sandbox`. `download` 면 늘 내려받기."""
    ctype = None if download else view_type(row["name"], data)
    headers = [("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
               ("Content-Disposition", disposition("inline" if ctype else "attachment", row["name"]))]
    if ctype == HTML_CTYPE:
        headers.append(("Content-Security-Policy", HTML_CSP))
    return Response(200, data, ctype or OCTET, tuple(headers))

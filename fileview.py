"""`/f/<자리>/<경로>` — 저장소 밖 허용 자리의 파일 보기(이슈 #1409 T7, 설계 4.7·9.3, UX 결정 39).

자리 이름 → 경로는 `config.SEARCH_PLACES` 한 곳이다. 경로를 입력에서 받지 않는다 — 자리는 표의 열쇠이고, 그 아래
상대 경로만 사람이 준다. 그 상대 경로는 세 겹으로 잰다(하나라도 어긋나면 403):

1. 조각에 `..`·`.`·빈 조각이 없다(퍼센트 인코딩을 푼 뒤 — `%2e%2e`, `..%2f` 도 같은 조각이 된다).
2. 자리 뿌리 아래 어느 조각도 심볼릭 링크가 아니다 — 자리 안을 가리키는 링크도 막는다(링크가 가리키는 곳은
   나중에 바뀔 수 있고, 이름 색인도 링크를 따라가지 않는다). 자리 뿌리 자체가 링크인 것은 그 자리의 뜻이라 푼다.
3. 다 푼 실제 경로가 자리 뿌리 아래다(`os.path.commonpath`).

재고 여는 사이의 바꿔치기는 **마지막 조각만** 막는다 — 그 조각을 `O_NOFOLLOW` 로 열어 그 자리에 들어선 링크는 열리지
않고, 연 fd 를 다시 재어 정규 파일만 넘긴다(FIFO 를 열면 요청 스레드가 선다 — `O_NONBLOCK`). 그 사이 **중간
디렉터리**가 링크로 바뀌면 `open` 이 그 링크를 따라간다(조각마다 `openat` 으로 걷지 않는다). 자리 안에 쓸 수 있는 사람이
나뿐이라는 전제의 그물이다. 비밀 그물(`is_secret`, 아래)은 조각마다 재고 걸리면 404 다.

글 파일(UTF-8 로 읽히고 NUL 이 없고 `TEXT_MAX_BYTES` 이하)은 `/code` 와 같은 줄 번호 뷰어(`codeview.code_lines`),
그 밖은 내려받기다. 영상·비트맵 그림은 inline 으로 보인다. SVG 는 같은 오리진에서 스크립트를 돌리므로 그림이어도
inline 으로 내지 않는다.
"""
import dataclasses
import fnmatch
import os
import stat
import urllib.parse

import codeview
import config
import ui

PREFIX = "/f/"
TEXT_MAX_BYTES = 2 * 1024 * 1024
CHUNK = 256 * 1024
# 브라우저가 그 자리에서 보이는 형식 — 내려받지 않고 inline. SVG·HTML 은 넣지 않는다(위 머리말).
INLINE_TYPES = {"png": "image/png", "gif": "image/gif", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm", "pdf": "application/pdf"}
# 보이는 것도 내려받는 것도 이 문서 안에서 스크립트를 못 돌린다(PDF 뷰어·영상은 그대로 돈다).
# `allow-same-origin` 은 알림에서 돌아올 자리로 잡히게 한다(이슈 #20043, `console.INLINE_IMAGE_HEADERS` 와 같다).
RAW_HEADERS = (("X-Content-Type-Options", "nosniff"),
               ("Content-Security-Policy", "sandbox allow-same-origin; default-src 'none'; img-src 'self'; media-src 'self'"),
               ("Cache-Control", "no-store"))
EDGE_MARK = "@edge/"

# ── 비밀 그물(#1409 결정 이력 60) ──────────────────────────────────────────────
# 허용 자리 `watchdog`(`~/.watchdog`)에는 콘솔 TLS 키·토큰·실행기 설정·세션 토큰·site.toml 이 산다. 이름 색인
# (밖 자리 걷기 `walk_place`)·`/f/`(`resolve`)·검색 미리보기(`searchpreview._place_file`, `resolve` 를 지난다)가 **이 표 하나**를
# 읽는다. 세 겹이다 — 하나라도 걸리면 그 파일·디렉터리는 없는 것이다.
# 1. 관제소 상수가 가리키는 비밀 자리(`_secret_paths`) — 그 파일·디렉터리 자체와 그 아래.
# 2. 어느 자리에서나 비밀인 이름(`SECRET_NAMES`·`SECRET_GLOBS`, 대소문자 무시). 흔한 낱말(`token`·`executor`)을 글자 일부로
#    품은 소스 이름(`TokenService.java`)까지 막지 않게 꼴을 좁게 둔다.
# 3. 자리 뿌리 **바로 아래** 항목 가운데 주인만 읽는 권한(그룹·다른 사람 비트 0 — 0600·0700). `~/.watchdog` 바로 아래의
#    `iptime_pw`·`jira-cred`·`google/`·`claude-accounts/` 를 이름 없이 잡는다. 더 깊은 자리에는 걸지 않는다 — 콘솔이 쓰는
#    `cache/`·`reports/`·`batch-gate/` 아래 보통 파일 수천 개가 0600 이라 깊이까지 걸면 B10 이 빨갛다(결정 이력 67).
#    깊은 자리의 비밀(`~/esq-qa` 의 `db.env`·`token`·`agent.token`)은 2 의 이름 꼴이 잡는다.
# 관제소 DB(`tracker.db`·`issues.db` 와 WAL·백업)와 사람 설정(`people.json`)은 0644 라 3 에 안 걸리고, 이슈 기록에 적힌
# 경로가 그대로 내려받기 링크가 됐다(#1642) — 2 의 이름 꼴로 막는다. 어느 깊이에서나 걸리니 `backup/<날짜>/tracker.db` 도,
# `*.db.*` 가 `tracker.db.bak-i146`·`tracker.db.before-restore` 같은 손 백업도 잡는다. 라이브 콘솔이 DB 파일을 열고 닫으면
# 그 프로세스의 SQLite 잠금이 풀려 운영 DB 가 어긋난다(2026-11-16 장애, #1837) — 내려받기 자체가 위험하다.
SECRET_NAMES = frozenset({".env", ".netrc", ".pgpass", ".git-credentials", ".htpasswd", ".ssh", ".gnupg",
                          "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json", "people.json",
                          "firebase-key.json",      # 팀 서버의 Firebase 서비스 계정 키(이슈 #20594)
                          "app-push-key.pem",       # 관제소의 웹 푸시 비밀 키(이슈 #20775)
                          "term-devices.json"})     # 터미널을 허락한 기기의 열쇠(이슈 #20898) — 깨져 옮겨 둔 것은 아래 꼴이 막는다
SECRET_GLOBS = ("*.key", "*.pem", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.env", "*-secret*", "*_secret*",
                "*-token", "*_token", "*_token.json", "*.token", "*-cred", "*_cred", "*.cred", "*_pw", "*-pw",
                "*.db", "*.db-wal", "*.db-shm", "*.db-journal", "*.db.*", "term-devices.json.bad-*")


def _firebase_key():
    """이 머신의 사이트 파일에 적힌 `[firebase] key_file`(기본 이름 `firebase-key.json` 은 `SECRET_NAMES` 가 따로 막는다) — 글이 아니면
    없는 것으로 친다. 같은 머신에서 서버가 읽는 사이트 값을 콘솔도 같은 파일에서 읽을 때만 맞는다. 다른 머신의 서버가 이름을 바꿔 둔
    키 파일은 여기서 알 수 없다."""
    try:
        v = config.sitecfg.get("firebase.key_file")
    except config.sitecfg.SiteError:      # 사이트 파일이 깨졌어도 비밀 그물이 같이 죽지 않는다 — 이름 꼴(`firebase-key.json`)이 남는다
        return None
    return os.path.expanduser(v) if isinstance(v, str) and v else None


def _secret_paths():
    """관제소 상수에서 나온 비밀 자리(실제 경로 — 이 콘솔이 직접 보내는 Firebase 키 `config.FIREBASE_KEY` 도 든다) — 부를 때 읽는다(시험·site.toml 이 바꾼다)."""
    tls_home = os.path.expanduser(os.path.join("~", os.path.dirname(config.TLS_KEY_REL)))
    raw = (config.TLS_KEY, tls_home, config.wdhome.path("tls"), config.TOKEN_PATH, config.EXECUTOR_CONF_PATH,
           os.path.dirname(config.SESSION_TOKEN_DIR), config.sitecfg.site_path(),
           (config.GITHUB_LOGIN or {}).get("secret_file"), _firebase_key(), config.FIREBASE_KEY, config.APP_PUSH_KEY)
    out = set()
    for p in raw:
        if p:
            out.add(os.path.realpath(p))
    return frozenset(out)


def secret_names():
    """어느 자리에서나 비밀인 파일 이름 — 상수 파일의 이름(`token`·`executor.toml`·`site.toml`)을 더한다."""
    return SECRET_NAMES | {os.path.basename(p) for p in (config.TOKEN_PATH, config.EXECUTOR_CONF_PATH,
                                                           config.sitecfg.site_path()) if p}


def is_secret(path, st, *, paths=None, names=None, top=False):
    """`path`(실제 경로, 자리 뿌리 아래)와 그 `lstat` 결과 → 비밀이면 True. 디렉터리면 그 아래 전부가 비밀이다 —
    걷는 쪽은 들어가지 않고, `resolve` 는 조각마다 잰다. `paths`·`names` 는 한 번 걷는 동안 재사용하라고 받는다."""
    paths = _secret_paths() if paths is None else paths
    names = secret_names() if names is None else names
    if path in paths:
        return True
    base = os.path.basename(path).lower()
    if base in names or any(fnmatch.fnmatchcase(base, g) for g in SECRET_GLOBS):
        return True
    return top and st is not None and (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)) and not st.st_mode & 0o077


@dataclasses.dataclass
class Resp:
    code: int
    body: object = ""            # str(HTML 페이지)
    headers: tuple = ()
    stream: object = None        # 내려받기·inline 이면 연 파일 — 부르는 쪽이 흘려 보내고 닫는다
    size: int = 0


def places():
    """자리 이름 → 절대 경로. `@edge/…` 는 edge 저장소 자리가 등록돼 있을 때만 선다."""
    out = {}
    edge = None
    for name, raw in dict(config.SEARCH_PLACES).items():
        if raw.startswith(EDGE_MARK):
            if edge is None:
                spec = config.merge_repo("edge")
                edge = (spec or {}).get("path") or ""
            if not edge:
                continue
            out[name] = os.path.join(edge, raw[len(EDGE_MARK):])
        else:
            out[name] = os.path.expanduser(raw)
    return out


def split(raw_path):
    """`/f/<자리>/<경로>` → (자리, 상대 경로 조각 목록). 퍼센트 인코딩은 **나누기 전에** 푼다 — 나눈 뒤 풀면
    `..%2f..` 가 조각 하나로 남아 `..` 검사를 비켜 간다."""
    rest = urllib.parse.unquote(raw_path[len(PREFIX):], errors="strict") if raw_path.startswith(PREFIX) else ""
    place, _sep, rel = rest.partition("/")
    return place, rel.split("/") if rel else []


def resolve(place, rel):
    """(상태, 실제 경로 또는 None). 200 이면 정규 파일의 실제 경로다. `rel` 은 문자열이나 조각 목록."""
    parts = rel.split("/") if isinstance(rel, str) else list(rel)
    root = places().get(place)
    if not root:
        return 404, None
    return resolve_under(root, parts)


def resolve_under(root, parts, *, folder=False):
    """`resolve` 의 세 겹을 임의 뿌리에 — (상태, 실제 경로 또는 None). `/f/` 는 자리 표에서, `/show/` 는 등록 표에서
    뿌리를 찾아 부른다(이슈 #20059 판 2). 뿌리 자체가 링크인 것은 풀고, 그 아래 조각만 잰다.

    `folder` 면 끝이 보통 파일이 아니라 폴더여야 하고, 빈 `parts` 는 뿌리 자체다 — `/show/` 폴더 목록(이슈 #20398)."""
    if not parts:
        return (200, os.path.realpath(root)) if folder and os.path.isdir(root) else (404, None)
    if any(p in ("", ".", "..") or "\0" in p for p in parts):
        return 403, None
    root_real = os.path.realpath(root)
    cur = root_real
    paths, names = _secret_paths(), secret_names()
    for i, p in enumerate(parts):
        cur = os.path.join(cur, p)
        try:
            st = os.lstat(cur)
        except OSError:
            return 404, None
        if stat.S_ISLNK(st.st_mode):
            return 403, None
        if is_secret(cur, st, paths=paths, names=names, top=i == 0):
            return 404, None             # 비밀은 있는지도 말하지 않는다(결정 이력 60)
    real = os.path.realpath(cur)
    if os.path.commonpath([real, root_real]) != root_real:
        return 403, None
    want = stat.S_ISDIR if folder else stat.S_ISREG
    if not want(os.lstat(real).st_mode):
        return 404, None
    return 200, real


class FarFile:
    """다른 PC 의 파일을 연 파일처럼 읽는다 — 창구에 `CHUNK` 씩 묻는다. `ask(at, size)` 는 `farside.ask` 의 답이고, `head`·`first` 는 이미 받은
    첫 답(크기와 때, 0 부터의 바이트)이다. 읽는 사이 그 파일이 바뀌었거나 창구가 끊기면 거기서 끝난다 — 받는 쪽은 짧은 본문으로 안다."""
    CHUNK = 4 << 20

    def __init__(self, ask, head, first=b""):
        self._ask, self._seen = ask, (head["size"], head["mtime"])
        self.size, self._at, self._from, self._buf = head["size"], 0, 0, first

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._buf = b""

    def seek(self, at):
        self._at = at

    def read(self, n):
        import farside
        i = self._at - self._from
        if not 0 <= i < len(self._buf):
            if self._at >= self.size:
                return b""
            try:
                head, data = self._ask(self._at, min(self.CHUNK, self.size - self._at))
            except farside.Trouble:
                return b""
            if head.get("kind") != "file" or (head["size"], head["mtime"]) != self._seen:
                return b""
            self._from, self._buf, i = self._at, data, 0
        out = self._buf[i:i + n]
        self._at += len(out)
        return out


def _ext(path):
    base = os.path.basename(path)
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def _disposition(kind, name):
    quoted = urllib.parse.quote(name, safe="")
    ascii_name = "".join(c if c.isascii() and c.isprintable() and c not in '"\\;' else "_" for c in name) or "file"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"


def _text(head, size):
    """글 파일이면 본문 문자열, 아니면 None."""
    if size > TEXT_MAX_BYTES or b"\0" in head:
        return None
    try:
        return head.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _viewer(place, parts, text, pc=""):
    name = parts[-1]
    lines, mode = codeview.code_lines(name, text)
    dl = PREFIX + urllib.parse.quote(place) + "/" + "/".join(urllib.parse.quote(p) for p in parts) + "?dl=1"
    if pc:
        dl += "&pc=" + urllib.parse.quote(pc)
    head = (f'<div class="card"><div class="card-head"><b>{ui.esc(name)}</b>{_pc_label(pc)}'
            f' <span class="meta">{ui.esc(place)}/{ui.esc("/".join(parts))}</span>'
            f' <a class="meta" href="{ui.esc(ui.url(dl))}">내려받기</a></div></div>')
    return ui.page(name, head + codeview._code_block(lines, mode), active="/search")


def _pc_label(pc):
    if not pc:
        return ""
    import pcmark               # 함수 안 — 작업자의 창구도 이 모듈을 싣는다
    return " " + pcmark.label(pc)


def open_regular(real):
    """`resolve` 를 지난 경로를 연다 → (열린 파일, `fstat`) 또는 None. 마지막 조각은 `O_NOFOLLOW` 로 열고(재고 여는 사이
    링크로 바뀐 것), 연 fd 를 다시 재어 정규 파일만 넘긴다(FIFO 는 `O_NONBLOCK` 이라 여는 데서 서지 않는다). 사라진
    파일도 None 이다. `/f/`(`handle`)와 검색 미리보기(`searchpreview`)가 같이 쓴다. 부르는 쪽이 닫는다."""
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    f = os.fdopen(fd, "rb")
    try:
        st = os.fstat(f.fileno())
    except OSError:
        f.close()
        return None
    if not stat.S_ISREG(st.st_mode):
        f.close()
        return None
    return f, st


def copy_exact(src, dst, size, chunk=CHUNK):
    """`src` 에서 정확히 `size` 바이트를 `dst` 로 — `Content-Length` 는 연 때의 `fstat` 크기라, 흘려 보내는 사이 자라는
    파일(로그)을 EOF 까지 복사하면 선언보다 많이 간다(#1409 결정 이력 64). 그 사이 줄었으면 있는 만큼에서 멈춘다."""
    left = size
    while left > 0:
        buf = src.read(min(chunk, left))
        if not buf:
            return
        dst.write(buf)
        left -= len(buf)


def handle(raw_path, q=None):
    """GET 한 건 → `Resp`. 내려받기·inline 이면 `stream` 에 연 파일이 들어 있다(부르는 쪽이 닫는다). `?pc=` 가 있으면 그 PC 의 파일이고, 이
    PC 의 같은 자리는 보지 않는다."""
    q = q or {}
    try:
        place, parts = split(raw_path)
    except UnicodeDecodeError:
        return Resp(404, _gone("주소를 읽지 못했다"))
    if pc := (q.get("pc") or [""])[0]:
        return _handle_far(pc, place, parts, q)
    code, real = resolve(place, parts)
    if code == 403:
        return Resp(403, _outside())
    if code != 200:
        return Resp(404, _gone("그 자리에 그 파일이 없다"))
    got = open_regular(real)
    if got is None:
        return Resp(404, _gone("파일을 열지 못했다(사라졌거나 정규 파일이 아니다)"))
    f, st = got
    try:
        return _opened(place, parts, f, st.st_size, q)
    except BaseException:
        f.close()
        raise


def _opened(place, parts, f, size, q, pc=""):
    """연 파일 → 글이면 뷰어, 아니면 그 파일을 실은 `Resp`."""
    want_dl = (q.get("dl") or [""])[0] == "1"
    if not want_dl and size <= TEXT_MAX_BYTES:
        head = f.read(TEXT_MAX_BYTES + 1)
        text = _text(head, len(head))
        if text is not None:
            f.close()
            return Resp(200, _viewer(place, parts, text, pc))
        f.seek(0)
    ctype = None if want_dl else INLINE_TYPES.get(_ext(parts[-1]))
    disp = _disposition("inline" if ctype else "attachment", parts[-1])
    headers = (("Content-Type", ctype or "application/octet-stream"),
               ("Content-Disposition", disp)) + RAW_HEADERS
    return Resp(200, headers=headers, stream=f, size=size)


FAR_SEC = 20                    # 다른 PC 의 바이트 한 번(많아야 16MiB)을 기다리는 시간 — 다리가 끊겼으면 곧바로 안다


def _handle_far(pc, place, parts, q):
    """작업자 PC 의 자리에서 읽는다. 막이는 그 PC 가 제 설정으로 지난다(`showhost.do_place`). 등록된 작업자의 이름이 아니면 거절이다."""
    import farside
    import showreg
    import tracker
    conn = tracker.connect_ro()
    try:
        known = showreg.worker_pc(conn, pc)
    finally:
        conn.close()
    if not known:
        return Resp(404, _gone("등록된 작업자 PC 의 이름이 아니다"))

    def ask(at, size):
        return farside.ask(pc, "place", {"place": place, "file": "/".join(parts), "at": at, "size": size}, timeout=FAR_SEC)
    try:
        head, first = ask(0, TEXT_MAX_BYTES + 1)
    except farside.Gone as e:
        return Resp(404, _gone(f"{pc}: {e.why}"))
    except farside.Failed as e:
        return Resp(403, _outside()) if e.code == "refused" else Resp(502, _unread(f"{pc} 에서 읽지 못했다", e.why))
    except farside.Away as e:
        return Resp(502, _unread(f"{pc} 에 닿지 않는다", e.why))
    return _opened(place, parts, FarFile(ask, head, first), head["size"], q, pc)


def _unread(title, why):
    return ui.page("파일", ui.alert(title, why, "파일이 없다는 뜻이 아니다. 다시 닿으면 열린다."), active="/search")


def _outside():
    return ui.page("파일", ui.alert("열 수 없다", "허용 자리 밖을 가리킨다.", "주소의 `..`·링크를 빼고 다시 열어라."), active="/search")


def _gone(msg):
    return ui.page("파일", ui.alert("찾지 못했다", msg, "자리 이름과 경로를 확인하라."), active="/search")

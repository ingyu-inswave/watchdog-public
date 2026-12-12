"""DB 작업대 연결 파일과 비밀번호 파일(이슈 #20183 설계 3절).

`<자리>/connections.json`(비밀 없는 연결 행)과 `<자리>/db-secret.json`(`{연결 id: 값}` 한 장)을 0600 으로, 자리는 0700 으로 둔다.
비밀 값은 `secret_of`·`bridge_conn` 으로만 나가고 `list_conns`·`public_row` 에는 「있음」 표지만 실린다.
읽기가 깨진 JSON 을 만나면 덮어쓰지 않고 `StoreError` 로 멈춘다. 순수 파일 모듈이라 JVM·네트워크를 쓰지 않는다.
"""
import json
import os
import re
import secrets
import threading
import urllib.parse

import dbb_sql
import wdhome

CONNS = "connections.json"
SECRETS = "db-secret.json"

_LOCK = threading.Lock()
_PW = dbb_sql.CRED_KEYS[0]       # 옵션 키가 이 낱말로 끝나면 비밀 칸이다
_MULTI = "allowmultiqueries"
_BAD_HOST = re.compile(r"[\s/@;?#]")
_BAD_DB = re.compile(r"[\s@;?#]")
_FIELDS = ("id", "name", "engine", "host", "port", "database", "user", "options", "url_mode", "url", "repo", "ssh")
_SSH_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]*@[A-Za-z0-9.][A-Za-z0-9.-]*(:[0-9]{1,5})?$")
_SSH_SHAPE_MSG = "SSH 터널은 사람@호스트 또는 사람@호스트:포트 꼴이어야 한다"
_SSH_URL_MSG = "URL 직접 입력과 SSH 터널은 함께 쓸 수 없다 — 터널 연결의 접속 옵션은 「추가 옵션」으로 고친다"


class StoreError(ValueError):
    """글이 그대로 400 응답의 error 다."""


def base_dir(env=None) -> str:
    e = os.environ if env is None else env
    return e.get("WATCHDOG_DBBENCH_DIR") or wdhome.path("dbbench")


def ensure_dir(d: str) -> None:
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.stat(d).st_mode & 0o077:
        os.chmod(d, 0o700)


# ---------------------------------------------------------------- 파일 읽고 쓰기

def _read(d: str, name: str, empty):
    p = os.path.join(d, name)
    try:
        with open(p, "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError) as e:      # UnicodeDecodeError·JSONDecodeError 는 ValueError
        raise StoreError(f"연결 파일을 못 읽었다 — {p}") from e
    if not isinstance(data, type(empty)):
        raise StoreError(f"연결 파일을 못 읽었다 — {p}")
    return data


def _write(d: str, name: str, data) -> None:
    p = os.path.join(d, name)
    tmp = p + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)        # 임시 파일이 남아 있던 것이어도 쓰기 전에 좁힌다
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _rows(d: str) -> list[dict]:
    rows = _read(d, CONNS, [])
    if not all(isinstance(r, dict) for r in rows):
        raise StoreError(f"연결 파일을 못 읽었다 — {os.path.join(d, CONNS)}")
    return rows


def _secrets(d: str) -> dict:
    return _read(d, SECRETS, {})


def _pick(r: dict) -> dict:
    out = {k: r.get(k) for k in _FIELDS}
    out["ssh"] = out["ssh"] if isinstance(out["ssh"], str) else ""     # 옛 행(칸 없음)은 직접 연결
    return out


def list_conns(d=None) -> list[dict]:
    return [_pick(r) for r in _rows(d or base_dir())]


def get_conn(cid: str, d=None) -> dict | None:
    return next((r for r in list_conns(d) if r["id"] == cid), None)


def secret_of(cid: str, d=None) -> str:
    v = _secrets(d or base_dir()).get(cid, "")
    return v if isinstance(v, str) else ""


def has_secret(cid: str, d=None) -> bool:
    return bool(secret_of(cid, d))


# ---------------------------------------------------------------- 값 다루기

def parse_options(text: str) -> dict:
    out = {}
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, eq, val = line.partition("=")
        key = key.strip()
        if not eq or not key:
            raise StoreError(f"추가 옵션 {n}번째 줄이 `키=값` 꼴이 아니다")
        low = key.lower()
        if low in dbb_sql.CRED_KEYS or low.endswith(_PW):
            raise StoreError(f"추가 옵션에 비밀 칸({key})을 둘 수 없다 — 비밀번호 칸에 적어라")
        out[key] = val.strip()
    return out


def _url_forms(url: str) -> list[str]:
    """URL 글과 퍼센트 풀이를 더 안 바뀔 때까지 푼 글(소문자) — 드라이버가 이름을 풀어 읽는 경우를 위해."""
    forms, cur = [url.lower()], url
    for _ in range(8):
        nxt = urllib.parse.unquote(cur)
        if nxt == cur:
            break
        cur = nxt
        forms.append(cur.lower())
    return forms


def effective_url(row: dict) -> str:
    if row.get("url_mode"):
        return row.get("url") or ""
    return dbb_sql.jdbc_url(row["engine"], row["host"], row["port"], row.get("database") or "")


def public_row(row: dict, *, has_secret: bool) -> dict:
    out = _pick(row)
    out["has_secret"] = bool(has_secret)
    out["effective_url"] = effective_url(row)
    return out


def bridge_conn(row: dict, secret: str) -> dict:
    return {"url": effective_url(row), "user": row.get("user") or "", "secret": secret,
            "props": parse_options(row.get("options") or ""), "engine": row["engine"]}


def scrub(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


def _validate(f: dict, repos) -> dict:
    name = (f.get("name") or "").strip()
    if not 1 <= len(name) <= 100:
        raise StoreError("이름은 1~100자여야 한다")
    engine = (f.get("engine") or "").strip()
    if engine not in dbb_sql.ENGINES:
        raise StoreError(f"지원하지 않는 엔진이다: {engine}")
    repo = (f.get("repo") or "").strip()
    if repo and repo not in repos:
        raise StoreError(f"등록되지 않은 저장소다: {repo}")
    options = f.get("options") or ""
    props = parse_options(options)
    url_mode = (f.get("url_mode") or "") == "1"
    row = {"name": name, "engine": engine, "user": (f.get("user") or "").strip(), "options": options,
           "url_mode": url_mode, "repo": repo, "host": "", "port": dbb_sql.PORT[engine], "database": "", "url": "", "ssh": ""}
    ssh = (f.get("ssh") or "").strip()
    if ssh:
        m = _SSH_RE.fullmatch(ssh)
        if not m or (m.group(1) and not 1 <= int(m.group(1)[1:]) <= 65535):
            raise StoreError(_SSH_SHAPE_MSG)
        if url_mode:
            raise StoreError(_SSH_URL_MSG)
    if url_mode:
        url = (f.get("url") or "").strip()
        if not url.startswith(dbb_sql.URL_PREFIX[engine]):
            raise StoreError(f"{engine} 의 URL 은 {dbb_sql.URL_PREFIX[engine]} 로 시작해야 한다")
        if dbb_sql.url_has_credentials(url):
            raise StoreError("URL 에 비밀 칸을 둘 수 없다 — 비밀번호 칸에 적어라")
        row["url"] = url
    else:
        host = (f.get("host") or "").strip()
        if not host or _BAD_HOST.search(host):
            raise StoreError("호스트는 비어 있거나 공백·`/`·`@`·`;`·`?`·`#` 을 품을 수 없다")
        database = (f.get("database") or "").strip()
        if _BAD_DB.search(database):
            raise StoreError("데이터베이스 이름에 공백·`@`·`;`·`?`·`#` 을 둘 수 없다")
        port = (f.get("port") or "").strip()
        if port:
            if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
                raise StoreError("포트는 1~65535 정수여야 한다")
            row["port"] = int(port)
        row["host"], row["database"] = host, database
        row["ssh"] = ssh
    if engine in ("mysql", "mariadb"):      # 문장 판정의 「한 문장」 검사는 글자 훑기라, 드라이버가 여러 문장을 거절하게 둔다
        if any(k.lower() == _MULTI for k in props) or any(_MULTI in u for u in _url_forms(effective_url(row))):
            raise StoreError("allowMultiQueries 는 쓸 수 없다 — 한 번에 한 문장만 실행한다")
    return row


# ---------------------------------------------------------------- 쓰기

def save_conn(fields: dict, *, repos, d=None) -> dict:
    d = d or base_dir()
    new = _validate(fields, repos)
    cid = (fields.get("id") or "").strip()
    with _LOCK:
        rows = _rows(d)
        secs = _secrets(d)
        if cid:
            if not any(r.get("id") == cid for r in rows):
                raise StoreError(f"없는 연결이다: {cid}")
        else:
            cid = "c" + secrets.token_hex(6)
        new["id"] = cid
        new = {k: new[k] for k in _FIELDS}
        rows = [new if r.get("id") == cid else r for r in rows]
        if not any(r.get("id") == cid for r in rows):
            rows.append(new)
        sec = fields.get("secret") or ""
        if (fields.get("clear_secret") or "") == "1":
            secs.pop(cid, None)
        elif sec:
            secs[cid] = sec
        ensure_dir(d)
        _write(d, CONNS, rows)
        _write(d, SECRETS, secs)
        return public_row(new, has_secret=bool(secs.get(cid)))


def delete_conn(cid: str, d=None) -> bool:
    d = d or base_dir()
    with _LOCK:
        rows = _rows(d)
        keep = [r for r in rows if r.get("id") != cid]
        if len(keep) == len(rows):
            return False
        secs = _secrets(d)
        secs.pop(cid, None)
        ensure_dir(d)
        _write(d, CONNS, keep)
        _write(d, SECRETS, secs)
        return True

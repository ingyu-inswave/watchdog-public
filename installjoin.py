"""합류 준비(이슈 #20573, 설계서 `2026-12-20-team-install-20569-design.md` 4·6.2절) — `bin/install --join` 이 전제 검사 뒤,
다른 것을 쓰기 전에 부른다.

    python3 installjoin.py prepare --url U --root WD_HOME --site SITE --src SRC --installed N [--dry-run]
    python3 installjoin.py line <이름> [칸=값 …]     # LINES 의 한 줄
    python3 installjoin.py fix                        # stdin: team check·join 의 출력 → 고칠 것 한 마디

`prepare` 는 설치 코드를 환경변수 `WD_INSTALL_CODE` 로 받는다(argv 는 `ps` 에 보인다). 사람이 읽는 줄은 표준출력, 결과는 fd 3 에
`<아이디>\\t<버전 번호>\\t<옮겼나 0|1>` 한 줄(dry-run 에서 아이디를 모르면 `-`), 실패는 표준오류의 마지막 줄 `실패: …` 와 rc 1
(주소 꼴과 인자는 2)이다. 실패하면 fd 3 에 아무것도 쓰지 않는다.

- **차례.** 코드는 한 번 쓰면 타므로 멈출 수 있는 것(다른 팀에 합류, 서버, 고친 클론, 못 고치는 사이트 설정, 토큰 자리)을 먼저 보고
  태운다. 토큰은 받자마자 저장하고 바로 이어 `site.toml` 의 주소를 고친다. 그 뒤 어디서 멈춰도 같은 명령이 저장된 토큰으로 이어 간다.
- **저장된 토큰은 그 토큰이 이 서버 것일 때만 보낸다.** 사이트 설정의 `[team] url` 이 받은 주소와 같거나 비어 있을 때다. 되돌림(3xx)도
  따라가지 않는다 — urllib 은 `Authorization` 을 새 주소에 그대로 싣는다.
- **비밀값.** 토큰과 코드는 어떤 출력에도 싣지 않는다. 사람에게 가는 글은 모두 `hide` 를 지난다(서버가 준 까닭 글, 예외 글까지).
- 서버를 부를 때 `teamapi.call` 을 쓰지 않는다. 그 길은 사이트 설정의 주소와 토큰을 스스로 읽고 관제소 DB 에 버전 상태를 적는다."""
import argparse
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request

import sitecfg

# 마지막 줄 — 포털 `/install` 의 도움말 제목과 같은 글자다(시안 판단표 5절의 표). `bin/install` 도 여기서 읽는다.
LINES = {
    "unreachable": "팀 서버에 닿지 못했다 — {url}({why})",
    "token_full": "연결 토큰이 10개다 — 포털의 내 연결 토큰에서 하나를 폐기하고 같은 명령을 다시 친다",
    "code_invalid": "코드가 낡았거나 이미 썼다 — 포털에서 명령을 새로 받는다: {url}/install",
    "no_token": "저장된 연결 토큰이 없다 — 포털에서 명령을 새로 받는다: {url}/install",
    "not_joined": "깔렸지만 팀에 이어지지 않았다 — {fix}",
    "joined": "팀에 이어졌다 — {login}, r{release}",
}
FIX = {
    "net": "주소와 망을 확인하고 같은 명령을 다시 친다",
    "token": "서버가 이 연결 토큰을 받지 않는다. 같은 명령을 다시 친다",
    "version": "이 버전을 팀 서버가 받지 않는다. 팀 관리자에게 알린다",
    "refused": "위에 적힌 어긋난 것을 고치고 같은 명령을 다시 친다",
    "other": "위에 적힌 까닭을 고치고 같은 명령을 다시 친다",
}
AGAIN = "같은 명령을 다시 친다"

API = "/api/v1"
TIMEOUT = 15
MAX_BODY = 1 << 20
GIT_TIMEOUT, FETCH_TIMEOUT = 30, 120
RESULT_FD = 3
_TOKEN_RE = re.compile(r"wdc_[A-Za-z0-9_-]{43}")
_CODE_RE = re.compile(r"wdi_[A-Za-z0-9_-]{1,196}")
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_SECRET_RE = re.compile(r"(wd[a-z]_)[A-Za-z0-9_-]+")
_USERINFO_RE = re.compile(r"://[^/@\s]+@")


class Fail(Exception):
    """여기서 멈춘다 — 글은 사람이 읽을 마지막 줄이고 토큰과 코드는 싣지 않는다."""

    def __init__(self, text, rc=1):
        super().__init__(hide(text))
        self.rc = rc


def hide(text):
    """토큰·코드 꼴과 주소에 낀 계정 글을 가린다."""
    return _USERINFO_RE.sub("://", _SECRET_RE.sub(r"\1…", str(text)))


def _say(text):
    print(f"  {hide(text)}", flush=True)


def _plan(text):
    _say(f"(dry-run) {text}")


# ── 주소와 서버 ───────────────────────────────────────────────────────

def check_url(url):
    """받은 주소의 꼴을 보고 끝 `/` 를 걷는다. `https://` 만, 루프백은 `http://` 도 된다. 틀리면 rc 2."""
    base = url.strip().rstrip("/")
    try:
        u = urllib.parse.urlsplit(base)
        host = u.hostname
        u.port                                  # 숫자가 아니면 ValueError
    except ValueError:
        u = host = None
    ok = (host and re.fullmatch(r"\S+", base) and base.isprintable() and "@" not in u.netloc
          and "?" not in base and "#" not in base
          and (u.scheme == "https" or (u.scheme == "http" and sitecfg.is_loopback(host))))
    if not ok:
        raise Fail(f"팀 서버 주소는 https:// 로 시작한다(루프백만 http://) — 받은 값: {base}", rc=2)
    return base


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def _call(base, method, path, *, bearer="", body=None):
    """`(코드, 사전 또는 None, 머리, 까닭)` — 닿지 못하면 코드 0. 연결 2초 상한과 사내 IP 물러서기는 `teamapi` 의 것을 쓴다."""
    import teamapi
    import teamver
    h = {"Accept": "application/json", **teamver.headers()}
    if bearer:
        h["Authorization"] = f"Bearer {bearer}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("ascii")
        h["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(base + API + path, data=data, method=method, headers=h)
    opener = urllib.request.build_opener(teamapi._HTTPHandler, teamapi._HTTPSHandler, _NoRedirect)
    try:
        try:
            r = opener.open(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            code, headers, raw = r.code, r.headers, r.read(MAX_BODY)
    except (OSError, ValueError, http.client.HTTPException) as e:
        return 0, None, {}, str(getattr(e, "reason", None) or e) or type(e).__name__
    try:
        out = json.loads(raw.decode("utf-8"))
    except ValueError:
        out = None
    return code, out if isinstance(out, dict) else None, headers, f"HTTP {code}"


def _unreachable(base, why):
    return Fail(LINES["unreachable"].format(url=base, why=why))


def _health(base):
    """서버가 도는 발행 번호 — 발행본이 아니면 0. 팀 서버의 답이 아니면(머리 없음 포함) 닿지 못한 것이다: 코드와 토큰을 줄 자리가 아니다."""
    import teamver
    code, body, headers, why = _call(base, "GET", "/health")
    if code != 200:
        raise _unreachable(base, why)
    pair = teamver.parse(headers.get("X-Watchdog-Server-Version"))
    if body is None or pair is None:
        raise _unreachable(base, "팀 서버의 답이 아니다")
    return pair[1]


def _login(base, body):
    """답의 아이디 — fd 3 의 칸이자 화면 글이라 공백과 제어 글자가 든 것은 받지 않는다."""
    v = (body or {}).get("login")
    if not isinstance(v, str) or not v.isprintable() or not re.fullmatch(r"\S{1,100}", v):
        raise _unreachable(base, "답에 아이디가 없다")
    return v


def _install_info(body, own):
    """답의 `install` → `(팀 버전 번호, 커밋 또는 "")`. 칸이 없으면 서버가 도는 버전이 곧 팀 버전이다."""
    v = body.get("install")
    v = v if isinstance(v, dict) else {}
    n, sha = v.get("release"), v.get("commit")
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        return own, ""
    return n, sha if isinstance(sha, str) and _SHA_RE.fullmatch(sha) else ""


# ── 사이트 설정의 주소 ────────────────────────────────────────────────

def _team(site):
    try:
        v = sitecfg.load(site).get("team")
    except sitecfg.SiteError as e:
        raise Fail(f"{e} — 고친 뒤 {AGAIN}") from None
    return v if isinstance(v, dict) else {}


def _site_url(team):
    v = team.get("url")
    return v.strip().rstrip("/") if isinstance(v, str) else ""


def _edited(text, url):
    """`[team] url` 하나만 `url` 로 읽히게 고친 글. 그 꼴로 못 고치면 None — 사람이 다르게 적은 자리라 손대지 않는다."""
    old = tomllib.loads(text)
    team = old.get("team", {})
    if not isinstance(team, dict):
        return None
    lines = text.splitlines(keepends=True)
    nl = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    val = json.dumps(url, ensure_ascii=False)
    sec, heads, hits = None, [], []
    for i, ln in enumerate(lines):
        m = re.match(r"\s*(\[\[?)([^\[\]]+)\]\]?\s*(#.*)?$", ln)
        if m:                                       # `[[links]]` 도 절을 끝낸다 — 그 아래의 url 은 팀 주소가 아니다
            sec = m.group(2).strip() if m.group(1) == "[" else None
            if sec == "team":
                heads.append(i)
        elif sec == "team" and re.match(r"\s*url\s*=", ln):
            hits.append(i)
    if "url" in team:
        if len(hits) != 1:
            return None
        body = lines[hits[0]].rstrip("\r\n")
        m = re.fullmatch(r"(\s*url\s*=\s*)(\"(?:[^\"\\]|\\.)*\"|'[^']*')(\s*(?:#.*)?)", body)
        if not m:
            return None
        lines[hits[0]] = m.group(1) + val + m.group(3) + lines[hits[0]][len(body):]
    elif "team" in old:
        if len(heads) != 1:
            return None
        if not lines[heads[0]].endswith("\n"):
            lines[heads[0]] += nl
        lines.insert(heads[0] + 1, f"url = {val}{nl}")
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += nl
        lines.append(f"{nl}[team]{nl}url = {val}{nl}")
    out = "".join(lines)
    try:
        return out if tomllib.loads(out) == {**old, "team": {**team, "url": url}} else None
    except tomllib.TOMLDecodeError:
        return None


def _plan_url(site, url):
    """고칠 것이 없으면(파일 없음 포함) None, 있으면 새 글. 못 고치면 넣을 두 줄을 찍고 멈춘다."""
    if not os.path.isfile(site) or _site_url(_team(site)) == url:
        return None
    try:
        with open(site, encoding="utf-8", newline="") as f:
            out = _edited(f.read(), url)
    except (OSError, ValueError) as e:
        raise Fail(f"사이트 설정을 못 읽었다({site}: {e}) — 고친 뒤 {AGAIN}") from None
    if out is None:
        _say("[team] url 을 고치지 못했다 — 이 두 줄로 읽히게 고친다:")
        _say("  [team]")
        _say(f"  url = {json.dumps(url, ensure_ascii=False)}")
        raise Fail(f"사이트 설정의 팀 서버 주소를 못 고쳤다({site}) — 위의 두 줄을 넣고 {AGAIN}")
    return out


def _write_private(path, text, check=None):
    """600 임시 파일에 쓰고 바꿔 끼운다. `check(임시 경로)` 가 예외를 내면 원래 파일은 그대로다."""
    tmp = f"{path}.new.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if check:
            check(tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_team_url(site, url):
    """있는 `site.toml` 의 `[team] url` 을 `url` 로 고친다 → 고쳤나. 파일이 없으면 False(초안은 `bin/install` 이 쓴다)."""
    out = _plan_url(site, url)
    if out is None:
        return False
    try:
        _write_private(site, out, check=sitecfg.load)
    except (OSError, sitecfg.SiteError) as e:
        raise Fail(f"사이트 설정을 못 썼다({site}: {e}) — 고친 뒤 {AGAIN}") from None
    return True


# ── 연결 토큰 ─────────────────────────────────────────────────────────

def _token_place(root, team):
    v = team.get("token_file")
    return os.path.expanduser(v.strip()) if isinstance(v, str) and v.strip() else os.path.join(root, "team-token")


def _check_place(path):
    """토큰을 둘 수 있는 자리인가 — 코드를 태운 뒤에야 못 쓰는 줄 알면 토큰을 잃는다."""
    why = "폴더다" if os.path.isdir(path) else ""
    d = os.path.dirname(os.path.abspath(path))
    while not os.path.lexists(d):
        d = os.path.dirname(d)
    if not why and not (os.path.isdir(d) and os.access(d, os.W_OK | os.X_OK)):
        why = f"{d} 에 쓸 수 없다"
    if why:
        raise Fail(f"연결 토큰을 둘 수 없다({path}: {why}) — 고친 뒤 {AGAIN}")


def _read_token(path):
    """저장된 연결 토큰. 없거나 연결 토큰 꼴이 아니면 빈 값."""
    try:
        with open(path, encoding="utf-8") as f:
            tok = f.readline().strip()
    except (FileNotFoundError, NotADirectoryError, UnicodeDecodeError):
        return ""
    except OSError as e:
        raise Fail(f"연결 토큰 파일을 못 읽는다({path}: {e.strerror or e}) — 고친 뒤 {AGAIN}") from None
    return tok if _TOKEN_RE.fullmatch(tok) else ""


def _store_token(path, tok):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), mode=0o700, exist_ok=True)
        _write_private(path, tok + "\n")
    except OSError as e:
        raise Fail(f"받은 연결 토큰을 저장하지 못했다({path}: {e.strerror or e}) — 고친 뒤 포털의 「관제소 설치」에서 "
                   "명령을 다시 만들고, 안 쓰는 연결 토큰은 폐기한다") from None


def _use_stored(base, tok):
    """저장된 토큰이 이 서버에서 통하면 `GET /me` 의 답, 서버가 거절하면(401) None."""
    code, body, _h, why = _call(base, "GET", "/me", bearer=tok)
    if code == 401:
        return None
    if code != 200:
        raise _unreachable(base, why)
    _login(base, body)
    return body


def _exchange(base, code, bearer=""):
    """설치 코드를 넘긴다 → 서버의 답. 코드가 안 통하면 None. `bearer` 가 있으면 서버는 코드를 그 토큰에 잇기만 한다."""
    if not _CODE_RE.fullmatch(code):
        return None
    st, body, _h, why = _call(base, "POST", "/install-code", bearer=bearer,
                              body={"code": code, "host": socket.gethostname()[:200]})
    err = body.get("error") if body else None
    if st == 403 and err == "code_invalid":
        return None
    if st == 409 and err == "token_full":
        raise Fail(LINES["token_full"])
    if st != 200:                                   # 앞단(nginx·방화벽)의 403 은 코드 탓이 아니다
        raise _unreachable(base, why)
    return body or {}


def _connect(base, code, tok, place, site):
    """통하는 토큰을 `place` 에 두고 사이트 설정의 주소를 맞춘다 → 아이디와 `install` 이 든 답."""
    me = _use_stored(base, tok) if tok else None
    if me is not None:
        _say(f"저장된 연결 토큰이 통한다 — {_login(base, me)}")
        ans = _exchange(base, code, bearer=tok) if code else {}
        if ans is None:
            _say("설치 코드는 낡았거나 이미 썼다 — 저장된 연결 토큰으로 이어 간다")
    else:
        if not code:
            raise Fail(LINES["no_token"].format(url=base))
        ans = _exchange(base, code)
        if ans is None:
            raise Fail(LINES["code_invalid"].format(url=base))
        if "token" not in ans:
            raise _unreachable(base, "답에 연결 토큰이 없다")
    # 설치 코드의 답만 본다 — `GET /me` 의 `token` 칸은 토큰의 이름표다. 저장된 토큰이 그 사이 폐기됐으면 서버가 새로 낸다.
    if ans and "token" in ans:
        new = ans["token"]
        if not isinstance(new, str) or not _TOKEN_RE.fullmatch(new):
            raise _unreachable(base, "받은 연결 토큰의 꼴이 다르다")
        _store_token(place, new)
        _say(f"설치 코드를 연결 토큰으로 바꿔 {place} 에 두었다(600, 값은 찍지 않는다)")
    # 토큰을 저장한 바로 뒤여야 한다 — 옛 주소가 남은 채 멈추면 다음 실행이 이 토큰을 앞 팀 것으로 보고 쓰지 않는다.
    if set_team_url(site, base):
        _say(f"사이트 설정의 팀 서버 주소를 {base} 로 적었다")
    return ans or me


# ── 버전 맞추기 ───────────────────────────────────────────────────────

def _git(src, *args, timeout=GIT_TIMEOUT):
    """`(rc, 표준출력, 까닭 한 줄)` — 묻지 않고(끝없이 기다리지 않게) 부르는 쪽의 `GIT_DIR` 류를 물려받지 않는다."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    cmd = ["git", "-C", src, "--no-optional-locks", "-c", "core.quotepath=false", "-c", "advice.detachedHead=false", *args]
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                           env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", f"{timeout}초 안에 안 끝났다"
    except OSError as e:
        return 127, "", str(e)
    err = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
    fatal = [ln for ln in err if ln.startswith(("fatal:", "error:"))]
    return r.returncode, r.stdout.strip("\n"), (fatal or err or [f"git rc {r.returncode}"])[0]


def _refuse_dirty(src):
    rc, out, why = _git(src, "status", "--porcelain", "--untracked-files=no")
    if rc:
        raise Fail(f"클론의 상태를 못 읽었다({src}: {why}) — 고친 뒤 {AGAIN}")
    names = [ln[3:] for ln in out.splitlines()]
    if names:
        more = f" 외 {len(names) - 3}개" if len(names) > 3 else ""
        raise Fail(f"클론에 고친 파일이 있어 버전을 맞출 수 없다({src}: {', '.join(names[:3])}{more}) — "
                   f"되돌리거나 다른 곳에 옮긴 뒤 {AGAIN}")
    # 팀 클론은 늘 태그 위의 떨어진 HEAD 다. 거기서 한 커밋은 옮기면 어느 가지에도 안 남으므로 말없이 떼어 놓지 않는다.
    rc, out, why = _git(src, "rev-list", "--count", "HEAD", "--not", "--branches", "--tags", "--remotes")
    if rc:
        raise Fail(f"클론의 커밋을 못 읽었다({src}: {why}) — 고친 뒤 {AGAIN}")
    if out.strip() != "0":
        raise Fail(f"클론에 어느 가지에도 없는 커밋 {out.strip()}개가 있어 버전을 맞출 수 없다({src}) — "
                   f"git switch -c <가지 이름> 으로 남긴 뒤 {AGAIN}")


def _commit(src, ref):
    rc, out, _why = _git(src, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return out.strip() if rc == 0 else ""


def _go_back(src, branch, head):
    """옮기기 전 자리로 — 브랜치 위였으면 그 브랜치로. 되돌린 결과를 말하는 글. `-f` 인 까닭: 옮기다 끊기면 반쯤 바뀐 파일이 고친
    파일로 보여 보통 checkout 이 거절한다. 옮기기 직전에 고친 파일이 없는 것을 봤으므로 버려지는 것은 그 반쪽뿐이다."""
    args = ["checkout", "-f", branch, "--"] if branch else ["checkout", "-f", "--detach", head]
    rc, _out, _why = _git(src, *args)
    if rc == 0 and _commit(src, "HEAD") == head:
        return "옮기기 전 자리로 되돌렸다"
    return f"옮기기 전 자리로 되돌리지 못했다(git -C {src} {' '.join(args)})"


def _move(src, n, want):
    """클론을 발행 r<n> 에 세운다(떨어진 HEAD). `want` 는 서버가 말한 커밋이고 모르면 빈 값."""
    _refuse_dirty(src)
    ref = f"refs/tags/r{n}"
    sha = _commit(src, ref)
    if not sha:
        _say(f"r{n} 을 받는다(git fetch --tags)")
        rc, _out, why = _git(src, "fetch", "--tags", "origin", timeout=FETCH_TIMEOUT)
        sha = _commit(src, ref)                     # 다른 태그가 어긋나 rc 가 0 이 아니어도 이 태그는 받았을 수 있다
        if not sha and rc:
            raise Fail(f"공개 저장소에 닿지 못했다({why}) — 망을 확인하고 {AGAIN}")
        if not sha:
            raise Fail(f"공개 저장소에 r{n} 이 없다 — 팀 관리자에게 알린다")
    if want and sha != want:
        raise Fail(f"r{n} 의 커밋이 팀 서버가 말한 것과 다르다(클론 {sha[:12]}, 서버 {want[:12]}) — 클론을 옮기지 않았다. "
                   "팀 관리자에게 알린다")
    rc, text, _why = _git(src, "show", f"{sha}:bin/install")
    if rc or "--join" not in text:
        raise Fail(f"r{n} 의 설치는 --join 을 모른다 — 클론을 옮기지 않았다. 팀 관리자에게 알린다")
    head = _commit(src, "HEAD")
    rc, branch, _why = _git(src, "symbolic-ref", "--quiet", "--short", "HEAD")
    branch = branch if rc == 0 else ""
    rc, _out, why = _git(src, "checkout", "--detach", ref)
    now = _commit(src, "HEAD")
    if rc or now != sha:
        why = why if rc else f"HEAD 가 {now[:12] or '없다'}"
        back = _go_back(src, branch, head)
        raise Fail(f"클론을 r{n} 으로 옮기지 못했다({why}) — {back}. 고친 뒤 {AGAIN}")


def _align(src, is_git, clone_n, release, want, installed):
    """클론을 받을 버전으로 맞춘다 → `(그 번호, 옮겼나)`. 깔린 버전이 더 새것이면 낮추지 않는다."""
    n = max(release, installed)
    if n > release:
        _say(f"깔려 있는 r{installed} 이 팀 버전 r{release} 보다 새것이라 지킨다")
        want = ""
    if clone_n == n and (not is_git or not want or _commit(src, "HEAD") == want):
        _say(f"클론이 이미 r{n} 이다")
        return n, False
    if not is_git:
        _say(f"{src} 는 git 클론이 아니라 버전을 맞추지 않는다(지금 r{clone_n}, 받을 버전 r{n})")
        return clone_n, False
    _move(src, n, want)
    _say(f"클론을 r{n} 으로 옮겼다(전: r{clone_n})")
    return n, True


# ── prepare ───────────────────────────────────────────────────────────

def prepare(url, root, site, src, installed, code="", dry=False):
    """합류 준비 한 벌 → `(아이디, 버전 번호, 옮겼나)`. 멈추면 `Fail`."""
    import installrec
    import release
    base = check_url(url)
    team = _team(site)
    cur = _site_url(team)
    db = os.environ.get("WATCHDOG_TRACKER_DB") or os.path.join(root, "tracker.db")
    if cur and cur != base and installrec.joined(db):
        raise Fail(f"다른 팀에 합류한 관제소다(지금 {cur}, 받은 {base}) — watchdog team leave 를 치고 {AGAIN}")
    own = _health(base)
    _say(f"서버 {base} 에 닿았다" + (f" — r{own}" if own else ""))

    # 여기부터 코드를 태우기 전의 마지막 검사다. 팀 버전은 아직 모르고(서버가 도는 버전 이상이다) 옮길 수도 있으면 미리 멈춘다.
    clone_n = release.number(src)
    is_git = os.path.exists(os.path.join(src, ".git"))
    if is_git and own and (clone_n != own or installed > own):
        _refuse_dirty(src)
    edits = _plan_url(site, base) is not None
    place = _token_place(root, team)
    _check_place(place)
    tok = _read_token(place) if cur in ("", base) else ""

    if dry:
        me = _use_stored(base, tok) if tok else None
        if me is None and not code:
            raise Fail(LINES["no_token"].format(url=base))
        if me is None:
            _plan(f"설치 코드를 연결 토큰으로 바꿔 {place} 에 둔다(600, 값은 찍지 않는다)")
        else:
            _plan(f"저장된 연결 토큰을 쓴다 — {_login(base, me)}")
        if edits:
            _plan(f"사이트 설정의 팀 서버 주소를 {base} 로 적는다")
        n = max(_install_info(me or {}, own)[0], installed) if own else clone_n
        if own and is_git and n != clone_n:
            _plan(f"클론을 r{n} 으로 옮기고 설치를 다시 시작한다(지금 r{clone_n})")
        return _login(base, me) if me else "-", n, False

    body = _connect(base, code, tok, place, site)
    if not own:
        _say("서버가 발행본이 아니다 — 클론을 옮기지 않는다")
        n, moved = clone_n, False
    else:
        n, moved = _align(src, is_git, clone_n, *_install_info(body, own), installed)
    return _login(base, body), n, moved


# ── 한 줄과 고칠 것 ───────────────────────────────────────────────────

def fix(text):
    """`watchdog team check`·`join` 의 출력에서 고칠 것 한 마디. 가르는 글자는 `teamapi.check`·`teamsync.join` 의 것이다."""
    def has(*marks):
        return any(m in text for m in marks)
    if has("어긋난 것:"):
        return FIX["refused"]
    if has("서버에 닿지 못했다"):
        return FIX["net"]
    if has("이 토큰을 받지 않는다", "서버가 401("):
        return FIX["token"]
    if has("받는 폭 밖", "갱신 필요", "서버가 426("):
        return FIX["version"]
    return FIX["other"]


# ── CLI ───────────────────────────────────────────────────────────────

def _result_fd():
    """부른 쪽이 fd 3 을 열어 두었나 — 다른 파일이 그 번호를 차지하기 전에 본다."""
    try:
        os.fstat(RESULT_FD)
    except OSError:
        return None
    return RESULT_FD


def _prepare_cli(a):
    out = _result_fd()
    code = os.environ.pop("WD_INSTALL_CODE", "").strip()        # git 자식에게 물려주지 않는다
    root, site = os.path.abspath(a.root), os.path.abspath(a.site)
    # 아래에서 싣는 관제소 모듈(config 를 거친다)이 이 설치의 뿌리와 설정을 보게 — import 보다 먼저다.
    os.environ["WATCHDOG_HOME"], os.environ["WATCHDOG_SITE"] = root, site
    login, n, moved = prepare(a.url, root, site, os.path.abspath(a.src), a.installed, code, a.dry_run)
    if out is not None:
        os.write(out, f"{login}\t{n}\t{int(moved)}\n".encode())
    return 0


def _line_cli(a):
    try:
        print(hide(LINES[a.name].format(**dict(x.split("=", 1) for x in a.fields))))
    except (KeyError, ValueError):
        raise Fail(f"모르는 줄이거나 칸이 모자라다: {a.name}", rc=2) from None
    return 0


def _fix_cli(_a):
    print(fix(sys.stdin.read()))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="installjoin", description="bin/install --join 의 합류 준비")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prepare")
    for name in ("--url", "--root", "--site", "--src"):
        s.add_argument(name, required=True)
    s.add_argument("--installed", type=int, required=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=_prepare_cli)
    s = sub.add_parser("line")
    s.add_argument("name")
    s.add_argument("fields", nargs="*")
    s.set_defaults(fn=_line_cli)
    sub.add_parser("fix").set_defaults(fn=_fix_cli)
    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except Fail as e:
        print(f"실패: {e}", file=sys.stderr)
        return e.rc
    except Exception as e:  # noqa: BLE001 — 예외 글에 요청 머리(토큰)가 섞일 수 있어 그대로 흘리지 않는다
        print(f"실패: 합류 준비가 넘어졌다({type(e).__name__}: {hide(e)})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""팀 콘솔 P3 Task 12 — 인증·권한 경계 그물(이슈 #1157)과 시험 전용 가짜 GitHub 로그인.

그물 다섯은 소스를 AST 로 읽어 센다(실행하지 않는다). 각 그물은 **고장을 일부러 심은 합성 소스**로 잡히는지도
함께 잰다 — 초록이 「그물이 비어서」가 아님을 보이는 자리다.

1. `test_no_client_address_auth` — `client_address`·`X-Forwarded-For` 를 읽는 자리는 `tlsserve.py`(접속 로그)와
   `auth.audit_ip`(감사 기록) 뿐이다. 출처 주소로 권한을 주지 않는다(하위 설계 5 의 3.4).
2. `test_perms_cover_admin_routes` — 라우트 표·옛 사슬·`auth.require`/`people.can` 호출이 쓰는 동작 이름이 모두
   `people.PERMS` 키다.
3. `test_no_role_string_compare` — 역할 문자열(`admin`·`member`) 비교는 `people.py` 안에만 있다.
4. `test_team_plugins_fixed` — 팀 모드 허용 플러그인 목록은 시험으로 고정한다(상위 설계 9절).
5. `test_new_core_no_repo_literals` — `people.py`·`auth.py`·`people_api.py` 에 저장소 키·개인 경로·개인 이름 리터럴이 없다.
"""
import ast
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import plugin_registry
import tracker

WD = pathlib.Path(__file__).resolve().parent.parent


def _sources():
    """(상대 경로, AST) — 핵심 최상위 `*.py` 와 플러그인 소스. `tests/`·`conftest.py` 는 재지 않는다."""
    out = []
    for p in sorted(WD.glob("*.py")) + sorted((WD / "plugins").rglob("*.py")):
        rel = p.relative_to(WD)
        if p.name == "conftest.py" or "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        out.append((rel.as_posix(), ast.parse(p.read_text(encoding="utf-8"), filename=str(p))))
    return out


def _parents(tree):
    up = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            up[child] = node
    return up


def _docstrings(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def _chain(node, up):
    while node is not None:
        yield node
        node = up.get(node)


# ── 1. 출처 주소는 권한이 아니다 ─────────────────────────────────────────────

_ADDR_STRINGS = ("x-forwarded-for", "x-real-ip")


def _address_hits(rel, tree):
    """출처 주소를 읽는 자리 — `client_address` 이름·속성·문자열, `X-Forwarded-For`·`X-Real-IP` 머리 이름.
    허용: `tlsserve.py` 전체(접속 로그), `auth.audit_ip` 함수 안, `auth.audit_ip(...)` 호출의 인자(소켓 주소를 넘긴다).
    독스트링은 글일 뿐이라 안 센다."""
    up = _parents(tree)
    docs = _docstrings(tree)
    hits = []
    for node in ast.walk(tree):
        what = None
        if isinstance(node, ast.Attribute) and node.attr == "client_address":
            what = "client_address"
        elif isinstance(node, ast.Name) and node.id == "client_address":
            what = "client_address"
        elif isinstance(node, ast.arg) and node.arg == "client_address":
            what = "client_address"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            low = node.value.lower()
            if low == "client_address":
                what = "client_address"
            elif any(s in low for s in _ADDR_STRINGS):
                what = node.value
        if what is None:
            continue
        if rel == "tlsserve.py":
            continue
        ok = False
        for anc in _chain(node, up):
            if rel == "auth.py" and isinstance(anc, ast.FunctionDef) and anc.name == "audit_ip":
                ok = True
            if isinstance(anc, ast.Call) and getattr(anc.func, "attr", getattr(anc.func, "id", "")) == "audit_ip" \
                    and node is not anc.func:
                ok = True
        if not ok:
            hits.append(f"{rel}:{node.lineno} → {what}")
    return hits


def test_no_client_address_auth():
    bad = []
    for rel, tree in _sources():
        bad += _address_hits(rel, tree)
    assert not bad, ("출처 주소를 읽는 자리가 허용 밖에 있다(허용은 tlsserve.py 로그와 auth.audit_ip 뿐):\n  "
                     + "\n  ".join(bad) + "\n출처 주소로 인증·권한을 가르지 마라 — 감사 기록은 `auth.audit_ip` 를 거친다")


def test_address_net_catches_the_shapes():
    cases = {
        "속성": "def f(self):\n    return self.client_address[0]\n",
        "XFF 머리": "def f(h):\n    return h.get('X-Forwarded-For')\n",
        "XFF 소문자": "def f(h):\n    return h['x-forwarded-for']\n",
        "X-Real-IP": "def f(h):\n    return h.get('X-Real-IP')\n",
        "getattr": "def f(s):\n    return getattr(s, 'client_address')\n",
    }
    for label, src in cases.items():
        assert _address_hits("console.py", ast.parse(src)), label
    # 허용 둘: audit_ip 호출 인자, auth.audit_ip 함수 안
    assert not _address_hits("console.py", ast.parse(
        "def f(self):\n    return auth.audit_ip(self.headers, self.client_address[0])\n"))
    assert not _address_hits("auth.py", ast.parse(
        "def audit_ip(headers, client_ip):\n    return headers.get('X-Forwarded-For', '') or client_ip\n"))
    # auth.py 라도 다른 함수는 안 된다
    assert _address_hits("auth.py", ast.parse(
        "def other(headers):\n    return headers.get('X-Forwarded-For', '')\n"))
    # audit_ip 호출이라도 함수 자리만 인자가 아니다 — 다른 호출의 인자는 안 된다
    assert _address_hits("console.py", ast.parse("def f(self):\n    return who(self.client_address[0])\n"))


# ── 2. 권한 동작 이름은 모두 PERMS 키 ────────────────────────────────────────

def _perm_literals(rel, tree):
    """[(자리, 동작 이름)] — `perm="…"` 키워드, `require("…")` 첫 인자, `can(주체, "…")` 둘째 인자."""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        for kw in node.keywords:
            if kw.arg == "perm" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                out.append((f"{rel}:{kw.value.lineno}", kw.value.value))
        arg = None
        if name == "require" and node.args:
            arg = node.args[0]
        elif name == "can" and len(node.args) >= 2:
            arg = node.args[1]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            out.append((f"{rel}:{arg.lineno}", arg.value))
    return out


def test_perms_cover_admin_routes():
    used = []
    for rel, tree in _sources():
        used += _perm_literals(rel, tree)
    for table in (console.GET_ROUTES, console.POST_ROUTES):
        used += [(f"라우트 {r.method} {r.name or r.pattern!r}", r.perm) for r in table.routes() if r.perm]
    used += [(f"ADMIN_CHAIN {pattern!r}", action) for _kind, pattern, action in console.ADMIN_CHAIN]
    names = {a for _w, a in used}
    # 그물이 살아 있는지 — 관리자 몫과 멤버 몫을 쓰는 자리가 실제로 잡혀야 한다
    assert {"repo.admin", "people.admin", "settings.own"} <= names, sorted(names)
    bad = [f"{where} → {action!r}" for where, action in used if action not in people.PERMS]
    assert not bad, "people.PERMS 에 없는 동작 이름이다:\n  " + "\n  ".join(bad)
    assert set(people.PERMS.values()) <= set(people.ROLES), "PERMS 의 최소 역할이 ROLES 밖이다"


def test_perm_net_catches_the_shapes():
    src = ("Route('POST', 'x', '/a', 'h', perm='no.such')\n"
           "auth.require('typo.action')\n"
           "people.can(p, 'other.typo')\n"
           "auth.require(variable)\n")
    got = [a for _w, a in _perm_literals("x.py", ast.parse(src))]
    assert got == ["no.such", "typo.action", "other.typo"]
    with pytest.raises(ValueError):
        console.routes.Route("POST", "html", "/zz", "h", perm="no.such")


# ── 3. 역할 문자열 비교는 people.py 안에만 ───────────────────────────────────

_ROLE_WORDS = frozenset(people.ROLES)
_SQL_ROLE_RE = re.compile(r"""\brole\s*(=|!=|<>|\bIN\b)\s*\(?\s*['"](admin|member)['"]""", re.I)


def _role_hits(rel, tree):
    """역할 문자열이 든 비교 — `==`·`!=`·`in`·`not in` 의 어느 쪽에든 `"admin"`·`"member"`(또는 그 모음)이 있는 `Compare`,
    그리고 SQL 문자열 속 `role = 'admin'` 꼴. 독스트링은 안 센다. `people.py` 는 이 그물 밖이다."""
    if rel == "people.py":
        return []
    docs = _docstrings(tree)
    hits = []

    def has_word(n):
        if isinstance(n, ast.Constant):
            return n.value in _ROLE_WORDS
        if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
            return any(has_word(e) for e in n.elts)
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(has_word(n) for n in [node.left, *node.comparators]):
            hits.append(f"{rel}:{node.lineno} → 역할 문자열 비교")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                and _SQL_ROLE_RE.search(node.value):
            hits.append(f"{rel}:{node.lineno} → SQL 역할 비교")
    return hits


def test_no_role_string_compare():
    bad = []
    for rel, tree in _sources():
        bad += _role_hits(rel, tree)
    for name in ("user", "executor"):                       # 사람·실행기 CLI 도 같은 그물 안이다(최종 리뷰 Minor 2)
        p = WD / "bin" / name
        bad += _role_hits(f"bin/{name}", ast.parse(p.read_text(encoding="utf-8"), filename=str(p)))
    assert not bad, ("people.py 밖에서 역할 문자열을 비교한다:\n  " + "\n  ".join(bad)
                     + "\n동작은 `auth.require(\"<동작>\")`, 사람 집합은 `people.is_admin(행)` 을 써라")


def test_role_net_catches_the_shapes():
    cases = {
        "==": "def f(r):\n    return r['role'] == 'admin'\n",
        "!=": "def f(p):\n    return p.role != 'admin'\n",
        "뒤집힘": "def f(p):\n    return 'admin' == p.role\n",
        "in 모음": "def f(p):\n    return p.role in ('admin', 'member')\n",
        "SQL": "Q = \"SELECT id FROM user WHERE role='admin'\"\n",
    }
    for label, src in cases.items():
        assert _role_hits("console.py", ast.parse(src)), label
    assert not _role_hits("people.py", ast.parse(cases["=="]))               # people.py 는 그물 밖
    assert not _role_hits("console.py", ast.parse("def f(r):\n    return people.is_admin(r)\n"))
    assert not _role_hits("console.py", ast.parse("def f(r):\n    return r['kind'] == 'person'\n"))


# ── 4. 팀 모드 허용 플러그인 고정 ────────────────────────────────────────────

def test_team_plugins_fixed(monkeypatch):
    assert plugin_registry.TEAM_PLUGINS == ("edgesquare",)
    # 목록만이 아니라 등록부가 실제로 그 목록으로 거른다
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(plugin_registry, "HEADLESS_FAILED", {})
    got = plugin_registry.enabled_names({"WATCHDOG_PLUGINS": "edgesquare,ntfy,meetings,google,home"}, None, [])
    assert got == ["edgesquare"]
    assert {n for n, kind in plugin_registry.HEADLESS_FAILED if kind == "team"} == {"ntfy", "meetings", "google", "home"}
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert plugin_registry.enabled_names({"WATCHDOG_PLUGINS": "edgesquare,ntfy"}, None, []) == ["edgesquare", "ntfy"]


# ── 5. 새 핵심 파일에는 저장소 키·개인 경로 리터럴이 없다 ────────────────────

_NEW_CORE = ("people.py", "auth.py", "people_api.py")
# 개인 이름·메일 조각 — 이 파일도 발행 트리라 글자를 그대로 적지 않는다(`test_personal_literals`). 조각을 이어 짓는다.
_NAME_PARTS = (("ing", "yu"), ("insw", "ave"), ("이인", "규"))
_PATH_RES = (re.compile(r"~/git/"), re.compile(r"EdgeSquare"),
             *(re.compile("".join(parts), re.I) for parts in _NAME_PARTS))
_SQL_REPO_RE = re.compile(r"""\brepo\w*\s*=\s*['"](edge|claude)['"]""", re.I)
_REPO_KEYS = frozenset({"edge", "claude"})


def _literal_hits(rel, text):
    """저장소 키(`edge`·`claude` 가 **문자열 값 전체**인 리터럴 — `kind='claude'` 같은 SQL 속 사람 종류는 아니다)와
    개인 경로·이름. 독스트링·주석도 글자로 센다(경로·이름만)."""
    tree = ast.parse(text)
    docs = _docstrings(tree)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            if node.value.strip().lower() in _REPO_KEYS or _SQL_REPO_RE.search(node.value):
                bad.append(f"{rel}:{node.lineno} → 저장소 키 {node.value[:40]!r}")
    for rx in _PATH_RES:
        for m in rx.finditer(text):
            bad.append(f"{rel}:{text.count(chr(10), 0, m.start()) + 1} → {m.group(0)}")
    return bad


def test_new_core_no_repo_literals():
    bad = []
    for name in _NEW_CORE:
        bad += _literal_hits(name, (WD / name).read_text(encoding="utf-8"))
    assert not bad, ("새 핵심 파일에 저장소 키·개인 경로·이름이 있다:\n  " + "\n  ".join(bad)
                     + "\n저장소 값은 등록부(`repos`)에서 받고, 사람의 클로드 행은 `kind='claude'` 로 찾는다")


def test_literal_net_catches_the_shapes():
    assert _literal_hits("auth.py", "REPO = 'edge'\n")
    assert _literal_hits("auth.py", "K = ['claude']\n")
    assert _literal_hits("auth.py", "Q = \"SELECT 1 FROM x WHERE repo='edge'\"\n")
    assert _literal_hits("auth.py", "P = '~/git/EdgeSquare'\n")
    assert _literal_hits("auth.py", "# " + "".join(_NAME_PARTS[0]) + "\nX = 1\n")
    assert not _literal_hits("people.py", "Q = \"SELECT * FROM user WHERE kind='claude'\"\n")


# ── 시험 전용 가짜 GitHub 로그인(WATCHDOG_GITHUB_FAKE) ───────────────────────

LIVE = os.path.expanduser("~/.watchdog")


@pytest.fixture
def fake_env(monkeypatch):
    """사본 콘솔 꼴 — 루프백, 임시 DB(conftest), 없는 site.toml(conftest)."""
    monkeypatch.setenv("WATCHDOG_GITHUB_FAKE", "1")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8296/watchdog")     # Step 4 꼴 — 접두를 떼는 루프백 프록시 주소
    monkeypatch.setattr(config, "COOKIE_SECURE", False)


def test_fake_exchange_returns_the_fixed_account(fake_env):
    assert config.github_fake_problem() == ""
    got = auth.github_exchange("any-code", "https://x.test/auth/github/callback")
    assert got == auth.FAKE_GITHUB_USER == {"id": 4242424242, "login": "tester", "name": "Tester"}
    got["login"] = "mutated"
    assert auth.FAKE_GITHUB_USER["login"] == "tester"                       # 사본을 준다


def test_fake_login_goes_through_the_real_callback(fake_env, monkeypatch):
    """가짜 길은 `github_exchange` 한 자리만 바꾼다 — 허용 목록·state 대조·세션 발급은 진짜 `oauth_finish` 다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:1")
    conn = tracker.connect()
    try:
        cookie = "STATE123|/issues"
        res = auth.oauth_finish(conn, code="c", state="STATE123", oauth_cookie=cookie, ip="127.0.0.1", ua="t")
        assert res.status == 302 and res.location == "/login?err=not-allowed"      # 목록에 없으면 못 들어온다
        assert res.rejected_login == "tester"
        people.add(conn, "tester", role="admin")
        res = auth.oauth_finish(conn, code="c", state="STATE123", oauth_cookie=cookie, ip="127.0.0.1", ua="t")
        assert res.status == 302 and res.location == "/issues"
        assert any(c.startswith(auth.COOKIE + "=") for c in res.cookies)
        res = auth.oauth_finish(conn, code="c", state="WRONG", oauth_cookie=cookie, ip="127.0.0.1", ua="t")
        assert res.status == 403                                                   # state 대조는 그대로
    finally:
        conn.close()


@pytest.mark.parametrize("value", ["", "0", "true", "yes", "1 "])
def test_fake_switch_is_exactly_one(monkeypatch, value):
    monkeypatch.setenv("WATCHDOG_GITHUB_FAKE", value)
    assert config.github_fake_on() is False
    assert config.github_fake_problem() == ""
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "c", "secret_file": "/nonexistent/secret"})
    with pytest.raises(auth.GithubError):                                           # 진짜 길(비밀값 파일이 없어 실패)
        auth.github_exchange("c", "https://x.test/cb")


def test_fake_unset_never_fakes(monkeypatch):
    monkeypatch.delenv("WATCHDOG_GITHUB_FAKE", raising=False)
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "c", "secret_file": "/nonexistent/secret"})
    with pytest.raises(auth.GithubError):
        auth.github_exchange("c", "https://x.test/cb")


@pytest.mark.parametrize("bind", ["0.0.0.0", "192.0.2.7", "", "::"])
def test_fake_refused_when_not_loopback(fake_env, monkeypatch, bind):
    monkeypatch.setattr(config, "CONSOLE_BIND", bind)
    assert "루프백" in config.github_fake_problem()
    with pytest.raises(SystemExit) as e:
        config.validate_console()
    assert "WATCHDOG_GITHUB_FAKE" in str(e.value)
    with pytest.raises(auth.GithubError):                                           # 시작 검사를 비껴도 교환이 거절한다
        auth.github_exchange("c", "https://x.test/cb")


@pytest.mark.parametrize("url", ["https://ops.example.test/watchdog", "http://192.0.2.7:8097", "https://[2001:db8::1]/", ""])
def test_fake_refused_when_public_url(fake_env, monkeypatch, url):
    """역프록시 뒤 실배포 꼴(루프백 바인드 + 공개 주소) — 이전엔 통과해 `tester` 로 로그인이 열렸다(리뷰 I1)."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", url)
    assert "공개 주소" in config.github_fake_problem()
    with pytest.raises(SystemExit) as e:
        config.validate_console()
    assert "WATCHDOG_GITHUB_FAKE" in str(e.value)
    with pytest.raises(auth.GithubError):
        auth.github_exchange("attacker-code", "https://x.test/cb")


def test_fake_refused_with_secure_cookie(fake_env, monkeypatch):
    """`Secure` 쿠키는 https 공개 설치의 설정이다 — 루프백 url 이어도 거절."""
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert "Secure" in config.github_fake_problem()
    with pytest.raises(SystemExit):
        config.validate_console()
    with pytest.raises(auth.GithubError):
        auth.github_exchange("attacker-code", "https://x.test/cb")


@pytest.mark.parametrize("url", ["http://127.0.0.1:8296/watchdog", "http://localhost:8097", "http://[::1]:8097/"])
def test_fake_allowed_on_loopback_proxy_url(fake_env, monkeypatch, url):
    """Step 4 꼴(url 이 루프백 프록시 주소, 비보안 쿠키)은 계속 통과한다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", url)
    assert config.github_fake_problem() == ""
    config.validate_console()
    assert auth.github_exchange("c", "https://x.test/cb")["login"] == "tester"


def test_fake_refused_on_the_live_db(fake_env, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", os.path.join(LIVE, "tracker.db"))
    assert "운영 DB" in config.github_fake_problem()
    monkeypatch.delenv("WATCHDOG_TRACKER_DB")                                       # 지정이 없으면 기본이 운영 DB 다
    assert "운영 DB" in config.github_fake_problem()
    with pytest.raises(SystemExit):
        config.validate_console()
    with pytest.raises(auth.GithubError):
        auth.github_exchange("c", "https://x.test/cb")


def test_fake_refused_on_the_live_site_config(fake_env, monkeypatch):
    monkeypatch.setenv("WATCHDOG_SITE", os.path.join(LIVE, "site.toml"))
    assert "site.toml" in config.github_fake_problem()
    monkeypatch.delenv("WATCHDOG_SITE")                                             # 지정이 없으면 기본이 운영 설정이다
    assert "site.toml" in config.github_fake_problem()
    with pytest.raises(SystemExit):
        config.validate_console()


def test_fake_off_leaves_validate_console_quiet(monkeypatch):
    monkeypatch.delenv("WATCHDOG_GITHUB_FAKE", raising=False)
    monkeypatch.setattr(config, "CONSOLE_BIND", "0.0.0.0")
    config.validate_console()


def test_console_refuses_to_start_with_fake_on_a_public_bind():
    """진짜 프로세스로 — `console.py` 가 뜨기 전에 거절하고 0 이 아닌 값으로 끝난다(포트를 안 연다)."""
    env = dict(os.environ, WATCHDOG_GITHUB_FAKE="1", OPS_SVC_HOST="0.0.0.0", OPS_SVC_PORT="8298")
    r = subprocess.run([sys.executable, str(WD / "console.py")], cwd=str(WD), env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "WATCHDOG_GITHUB_FAKE" in r.stderr and "루프백" in r.stderr, r.stderr[-400:]


# ── WATCHDOG_MODE 가 팀 사이트를 내리지 못한다(최종 리뷰 I2) ───────────────────

def test_validate_refuses_env_lowering_a_team_site(monkeypatch):
    """site.toml 이 team 인데 WATCHDOG_MODE 가 다르면 시작을 거절한다 — 로그인 없는 개인 모드로 조용히 안 내려간다."""
    monkeypatch.setattr(config, "SITE_CONSOLE_MODE", "team")
    for env_mode in ("personal", "bogus"):
        monkeypatch.setattr(config, "CONSOLE_MODE", env_mode)
        with pytest.raises(SystemExit) as e:
            config.validate_console()
        assert "WATCHDOG_MODE" in str(e.value)


def test_validate_allows_env_team_and_matching_modes(monkeypatch):
    """반대편 — 시험이 쓰는 길(사이트에 mode 없음·personal + env team)과 사이트·env 가 같은 값인 경우는 그대로 산다."""
    for site, mode in ((None, "team"), ("personal", "team"), ("team", "team"), (None, "personal")):
        monkeypatch.setattr(config, "SITE_CONSOLE_MODE", site)
        monkeypatch.setattr(config, "CONSOLE_MODE", mode)
        config.validate_console()


def _site_toml_with_mode(tmp_path, mode):
    p = tmp_path / "site.toml"
    p.write_text(f'[console]\nmode = "{mode}"\n')
    return str(p)


def _run_console(tmp_path, site_mode, env_mode):
    env = dict(os.environ, WATCHDOG_SITE=_site_toml_with_mode(tmp_path, site_mode), WATCHDOG_MODE=env_mode,
               OPS_SVC_HOST="127.0.0.1", OPS_SVC_PORT="8298", HOME=str(tmp_path))     # HOME 을 비워 토큰이 없다
    env.pop("WATCHDOG_GITHUB_FAKE", None)
    return subprocess.run([sys.executable, str(WD / "console.py")], cwd=str(WD), env=env,
                          capture_output=True, text=True, timeout=60)


def test_console_refuses_to_start_when_env_lowers_a_team_site(tmp_path):
    """진짜 프로세스로 — site.toml mode=team + WATCHDOG_MODE=personal 이면 토큰 단계 전에 거절하고 0 이 아닌 값으로 끝난다."""
    r = _run_console(tmp_path, "team", "personal")
    assert r.returncode != 0
    assert "WATCHDOG_MODE" in r.stderr and "team" in r.stderr and "토큰 미설정" not in r.stderr, r.stderr[-400:]


def test_console_start_check_passes_env_team_over_personal_site(tmp_path):
    """반대편 — 사이트 personal + env team 은 모드 검사를 통과한다(토큰이 없어 그 뒤 단계에서 멈춘다)."""
    r = _run_console(tmp_path, "personal", "team")
    assert r.returncode != 0
    assert "WATCHDOG_MODE" not in r.stderr and "토큰 미설정" in r.stderr, r.stderr[-400:]

"""팀 콘솔 P3 Task 12 — 인증·권한 경계 그물(이슈 #1157)과 시험 전용 가짜 GitHub 로그인 스위치.

권한 표(`people.PERMS`)와 팀 모드 허용 플러그인 그물은 팀 모드와 함께 걷었다(이슈 #2294). 남은 그물 셋은 소스를 AST 로 읽어 센다(실행하지 않는다). 각 그물은 **고장을 일부러 심은 합성 소스**로 잡히는지도
함께 잰다 — 초록이 「그물이 비어서」가 아님을 보이는 자리다.

1. `test_no_client_address_auth` — `client_address`·`X-Forwarded-For` 를 읽는 자리는 `tlsserve.py`(접속 로그)와
   `auth.audit_ip`(감사 기록) 뿐이다. 출처 주소로 권한을 주지 않는다(하위 설계 5 의 3.4).
3. `test_no_role_string_compare` — 역할 문자열(`admin`·`member`) 비교는 `people.py` 안에만 있다.
5. `test_new_core_no_repo_literals` — `people.py`·`auth.py` 에 저장소 키·개인 경로·개인 이름 리터럴이 없다.
"""
import ast
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import people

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

# 이름 단 예외(이슈 #20014) — (파일, 상수 이름). 그 상수에 머리 이름 글자를 **대입하는 자리 하나**만 허용한다. 사외 길 중계는
# 브라우저가 실어 보낸 출처 주소 머리를 콘솔로 넘기지 않으려고 지우는 목록에 그 이름을 든다 — 읽어서 권한을 가르는 자리가 아니다.
# 상수가 지우는 목록 밖에서 쓰이지 않는지는 `test_drop_only_exception_is_used_only_to_drop` 가 잰다.
_DROP_ONLY = {("relayproto.py", "DROP_SOURCE_ADDR_HEADER")}

# 이름 단 예외 둘(이슈 #20676) — 다른 PC 의 `/show` 포트를 사내에서 대신 읽을 때, 그 앱의 쿠키를 보는 기기마다 따로 담는 자리의 이름이다. 그 이름이
# 자리를 고르는 데만 쓰이는지는 `test_seat_only_exception_only_picks_a_cookie_jar` 가 잰다.
_SEAT_ONLY = {("showproxy.py", "seat")}


def _drop_only_assign(rel, anc):
    return isinstance(anc, ast.Assign) and any(
        isinstance(t, ast.Name) and (rel, t.id) in _DROP_ONLY | _SEAT_ONLY for t in anc.targets)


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
            if _drop_only_assign(rel, anc):
                ok = True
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
    # 이름 단 예외: 그 파일의 그 상수 대입만 — 다른 파일·다른 이름·읽는 자리는 그대로 걸린다(이슈 #20014)
    assert not _address_hits("relayproto.py", ast.parse("DROP_SOURCE_ADDR_HEADER = 'x-real-ip'\n"))
    assert _address_hits("console.py", ast.parse("DROP_SOURCE_ADDR_HEADER = 'x-real-ip'\n"))
    assert _address_hits("relayproto.py", ast.parse("OTHER = 'x-real-ip'\n"))
    assert _address_hits("relayproto.py", ast.parse("def f(h):\n    return h.get('x-real-ip')\n"))


def test_drop_only_exception_is_used_only_to_drop():
    """이름 단 예외 상수는 지우는 목록(`REQ_DROP`)에만 든다 — 머리를 읽는 데 쓰이면 예외의 뜻이 깨진다."""
    import relayproto
    for rel, name in _DROP_ONLY:
        tree = ast.parse((WD / rel).read_text(encoding="utf-8"))
        uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)]
        up = _parents(tree)
        for n in uses:
            owner = next((a for a in _chain(n, up) if isinstance(a, ast.Assign)), None)
            assert owner is not None and any(isinstance(t, ast.Name) and t.id == "REQ_DROP" for t in owner.targets), \
                f"{rel}:{n.lineno} — {name} 이 지우는 목록 밖에서 쓰인다"
        assert uses, f"{rel} 에 {name} 쓰임이 없다 — 예외를 지워라"
    assert relayproto.DROP_SOURCE_ADDR_HEADER in relayproto.REQ_DROP


def test_seat_only_exception_only_picks_a_cookie_jar():
    """`seat` 는 「비었나」와 `view(…)` 의 인자로만 읽힌다 — 다른 데 쓰이면 출처 주소가 권한을 가르는 길이 된다."""
    for rel, name in _SEAT_ONLY:
        tree = ast.parse((WD / rel).read_text(encoding="utf-8"))
        up = _parents(tree)
        uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)]
        for n in uses:
            by = up.get(n)
            assert (isinstance(by, ast.UnaryOp) and isinstance(by.op, ast.Not)) or (
                isinstance(by, ast.Call) and getattr(by.func, "id", "") == "view"), f"{rel}:{n.lineno} — {name} 이 자리를 고르는 것 밖에서 쓰인다"
        assert uses, f"{rel} 에 {name} 쓰임이 없다 — 예외를 지워라"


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
    server = [(p.relative_to(WD).as_posix(), ast.parse(p.read_text(encoding="utf-8")))
              for p in [*sorted((WD / "server").rglob("*.py")), WD / "bin" / "watchdog-server"]]
    assert len(server) > 5
    for rel, tree in _sources() + server:
        bad += _role_hits(rel, tree)
    assert not bad, ("people.py 밖에서 역할 문자열을 비교한다:\n  " + "\n  ".join(bad)
                     + "\n사람 집합은 `people.is_admin(행)` 을 써라")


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


# ── 5. 새 핵심 파일에는 저장소 키·개인 경로 리터럴이 없다 ────────────────────

_NEW_CORE = ("people.py", "auth.py")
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


@pytest.mark.parametrize("value", ["", "0", "true", "yes", "1 "])
def test_fake_switch_is_exactly_one(monkeypatch, value):
    monkeypatch.setenv("WATCHDOG_GITHUB_FAKE", value)
    assert config.github_fake_on() is False
    assert config.github_fake_problem() == ""


@pytest.mark.parametrize("bind", ["0.0.0.0", "192.0.2.7", "", "::"])
def test_fake_refused_when_not_loopback(fake_env, monkeypatch, bind):
    monkeypatch.setattr(config, "CONSOLE_BIND", bind)
    assert "루프백" in config.github_fake_problem()
    with pytest.raises(SystemExit) as e:
        config.validate_console()
    assert "WATCHDOG_GITHUB_FAKE" in str(e.value)


@pytest.mark.parametrize("url", ["https://ops.example.test/watchdog", "http://192.0.2.7:8097", "https://[2001:db8::1]/", ""])
def test_fake_refused_when_public_url(fake_env, monkeypatch, url):
    """역프록시 뒤 실배포 꼴(루프백 바인드 + 공개 주소) — 이전엔 통과해 `tester` 로 로그인이 열렸다(리뷰 I1)."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", url)
    assert "공개 주소" in config.github_fake_problem()
    with pytest.raises(SystemExit) as e:
        config.validate_console()
    assert "WATCHDOG_GITHUB_FAKE" in str(e.value)


def test_fake_refused_with_secure_cookie(fake_env, monkeypatch):
    """`Secure` 쿠키는 https 공개 설치의 설정이다 — 루프백 url 이어도 거절."""
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert "Secure" in config.github_fake_problem()
    with pytest.raises(SystemExit):
        config.validate_console()


@pytest.mark.parametrize("url", ["http://127.0.0.1:8296/watchdog", "http://localhost:8097", "http://[::1]:8097/"])
def test_fake_allowed_on_loopback_proxy_url(fake_env, monkeypatch, url):
    """Step 4 꼴(url 이 루프백 프록시 주소, 비보안 쿠키)은 계속 통과한다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", url)
    assert config.github_fake_problem() == ""
    config.validate_console()


def test_fake_refused_on_the_live_db(fake_env, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", os.path.join(LIVE, "tracker.db"))
    assert "운영 DB" in config.github_fake_problem()
    monkeypatch.delenv("WATCHDOG_TRACKER_DB")                                       # 지정이 없으면 기본이 운영 DB 다
    assert "운영 DB" in config.github_fake_problem()
    with pytest.raises(SystemExit):
        config.validate_console()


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

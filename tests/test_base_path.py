"""팀 콘솔 P3(이슈 #1157) Task 1 R1 · Task 11 — 경로 접두 `config.BASE_PATH`: `ui.url(path)` 와 콘솔이 내는 모든 주소의 접두.

위쪽 셋은 `ui.url` 자체(Task 1), 아래는 Task 11 의 그물이다.
- 쪽 훑기(`test_pages_all_prefixed`) — 접두 `/watchdog` 의 콘솔에서 라우트 표의 GET 화면을 공유 토큰으로 렌더해, 주소 칸
  (`href`·`action`·`src`·`data-*` 주소 칸)과 3xx `Location` 이 접두를 품는지 센다. 쪽 안 스크립트의 주소 호출도 센다.
- 스크립트 그물(`test_js_uses_wd_base`·`test_python_embedded_js_uses_wd_base`) — 정규식. 접두 없는 **앱 경로**(비교·`back` 값)는
  리터럴 앞에 `/*app*/` 를 달아 밝힌다.
- 소스 그물(`test_python_sources_have_no_bare_root_address_attrs`·`test_no_address_built_at_import_time`) — AST. 렌더가 닿지 못하는
  길(오류 화면·POST 응답)과 import 때 굳은 접두를 소스에서 잰다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import ui  # noqa: E402


def test_url_identity_when_empty(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert ui.url("/issues?x=1") == "/issues?x=1"
    assert ui.url("/") == "/"


def test_url_prefixes(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert ui.url("/issues?x=1") == "/watchdog/issues?x=1"


@pytest.mark.parametrize("bad", ["//evil", "https://x", "", "issues", "/\\evil", "/\\\\evil", "/a\tb", "/a\nb", "/a\rb",
                                 "/a\x00b", "/a\x7fb"])
def test_url_rejects_external(monkeypatch, bad):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    with pytest.raises(ValueError):
        ui.url(bad)


# ── 쪽 훑기: 팀 모드 접두에서 콘솔이 내는 모든 주소가 접두를 품는다 ─────────────────────────────────
import html as _html  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402
import re  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402

import console  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole, tree_py  # noqa: E402
from test_route_characterization import FORM_CT, GET_PATHS, PK  # noqa: E402

BASE = "/watchdog"
TOKEN = "base-path-token"
# 주소 칸 — 값이 콘솔 안 경로(`/` 한 칸으로 시작)면 접두를 품어야 한다. `data:`·`#조각`·`?질의`·바깥 주소·상대 경로는 짚지 않는다.
_ATTR_RE = re.compile(r"""(?<![\w-])([a-z][\w:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
# 이름이 주소가 아닌 칸 — 값이 `/…` 로 시작해도 앱 경로 **값**(`back` 처럼 내보낼 때 접두가 붙는다)이거나 글일 뿐이다.
# 이름 허용 목록이 아니라 **불허 목록**이다: 새 `data-*` 주소 칸(lvsec·lvfull·hits…)이 목록에 없어 새던 일을 막는다.
NOT_ADDRESS_ATTRS = {"value", "placeholder", "title", "alt", "aria-label", "content", "data-tip", "data-back", "data-key",
                     "data-sid", "data-name", "data-dir", "data-path", "data-lvpath", "data-lvsig", "data-lvfp", "data-keep",
                     "data-panel", "data-recent", "data-after", "data-token", "data-hk", "data-slot", "data-pane", "data-field",
                     "data-subnav", "data-parent", "data-relay-skip", "data-lcount", "data-kr", "data-kr-at", "data-copy"}   # data-subnav: 서브탭 줄의 묶음 이름(`"/"` = 「지금」 묶음, 이슈 #1229) — 주소가 아니다
# data-kr·data-kr-at: 단축키 표 줄 열쇠(`keytable.row_key` — 글쇠 `/` 줄은 `/@어디서나`)와 착지할 열쇠(이슈 #20485 6-1) — 주소가 아니다
# data-copy: 「복사」가 클립보드에 넣는 글(명령 — `/…/bin/spk-setup`). 붙여 넣는 곳이 화면 밖이라 접두를 붙이면 틀린다(`config._as_written_at` 도 그대로 둔다)
# data-parent: 단계 지도의 부모 앱 경로 값(이슈 #20200 — 판단 33, 접두 없음). 스크립트가 `WD_BASE` 를 붙여 쓴다(`data-back` 과 같다)
# data-relay-skip: 사외 길 SKIP 앱 경로 접두 목록(이슈 #20179 판 6, 접두 없음) — `web/scope.js` `relayKey` 가 접두를 뗀 경로와 견준다
# data-lcount: `/code` 첫 화면 워크트리 셈 칸의 열쇠(워크트리 realpath) — 파일 경로라 주소가 아니다(이슈 #2340)
# 스크립트가 부를 때 `WD_BASE` 를 앞에 붙이는 앱 경로 칸(`web/fetchpoll.js`·`web/codefind.js` 의 `fetch(B+path…)`, 이슈 #2340).
# 서버가 접두를 붙여 그리면 `/watchdog/watchdog/…` 로 부르게 되니, 이 칸은 거꾸로 접두가 **없어야** 한다.
APP_PATH_ATTRS = {"data-fetchpoll", "data-seencounts", "data-heldcounts", "data-lfiles-q"}
NOT_ADDRESS_ATTRS |= APP_PATH_ATTRS
# 갱신 meta 의 `url=` 도 주소다.
_REFRESH_RE = re.compile(r"""http-equiv=["']?refresh["']?[^>]*content=["']\s*\d+\s*;\s*url=([^"']*)""", re.I)
# 쪽 안 스크립트(<script> 본문)에서 콘솔 경로 리터럴로 시작하는 호출·대입(서버가 풀어 넣은 접두 리터럴 `"/watchdog" +` 자체는 아니다)
JS_RAW_ADDR = re.compile(
    r"""(?:\bfetch\(\s*|\blocation(?:\.href)?\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\bwindow\.open\(\s*"""
    r"""|\.(?:action|href|src)\s*=\s*|\bgo\(\s*|\bhistory\.(?:push|replace)State\([^,]*,[^,]*,\s*)["'`]/(?!/|watchdog["'`]\s*\+)""")


def _bad_addr(v):
    v = _html.unescape(v).strip()
    if not v.startswith("/") or v.startswith("//"):
        return False
    if v.startswith(BASE + BASE + "/") or v == BASE + BASE:                 # 이중 접두
        return True
    return not (v == BASE or v.startswith(BASE + "/") or v.startswith(BASE + "?") or v.startswith(BASE + "#"))


def stray_addresses(doc):
    """HTML 한 장에서 접두를 못 품은 콘솔 경로 주소 목록 — (칸, 값)."""
    out = [(m.group(1).lower(), m.group(2) if m.group(2) is not None else m.group(3))
           for m in _ATTR_RE.finditer(doc) if m.group(1).lower() not in NOT_ADDRESS_ATTRS]
    out += [("refresh", m.group(1)) for m in _REFRESH_RE.finditer(doc)]
    bad = [(k, v) for k, v in out if _bad_addr(v)]
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", doc, re.S | re.I):
        bad += [("script", m.group(0)[max(0, x.start() - 20):x.end() + 40]) for x in JS_RAW_ADDR.finditer(m.group(1))]
    return bad


def _prefixed_console(monkeypatch, allow_git=False):
    """접두 `/watchdog` 콘솔을 띄우고 (콘솔, 이슈 번호, 토큰 헤더)를 낸다. 밖으로 나가는 길(자식 프로세스·남의 소켓)은
    막는다 — `allow_git` 면 `git`·`tar`·`rg` 만 허용(코드 화면의 스냅샷·찾기용)."""
    real_popen = subprocess.Popen
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(cmd, *a, **kw):
        if allow_git and isinstance(cmd, (list, tuple)) and cmd and os.path.basename(str(cmd[0])) in ("git", "tar", "rg"):
            return real_popen(cmd, *a, **kw)
        raise OSError(f"base path: 자식 프로세스 금지 {cmd!r}")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"base path: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "접두 이슈", body="본문 #1", state="doing", prio="high", tags="alpha", size="M")
        assert iid and tracker.project_create(conn, PK, "접두 프로젝트")
    finally:
        conn.close()
    return lc, iid, {"X-Watchdog-Token": TOKEN}


@pytest.fixture
def prefixed(monkeypatch):
    lc, iid, cookie = _prefixed_console(monkeypatch)
    with lc:
        yield lc, iid, cookie


def _page_paths(iid):
    css = sorted(n for n in ui._ASSETS if n.endswith(".css"))
    paths = [p.replace("{id}", str(iid)).replace("{pk}", PK).replace("{css}", css[0]) for p in GET_PATHS]
    for r in console.GET_ROUTES.routes():
        if r.kind == "exact":
            paths.append(r.pattern)
        elif r.kind == "prefix":
            paths.append(r.pattern + "x")
    seen, out = set(), []
    for p in paths:
        if p not in seen and not p.startswith(("/assets/", "/logout")) and p != "/favicon.ico":
            seen.add(p)
            out.append(p)
    return out


def test_pages_all_prefixed(prefixed):
    """라우트 표의 모든 GET 화면을 렌더해, 주소 칸이 모두 접두를 품는지 센다(200 의 본문, 3xx 의 Location)."""
    lc, iid, cookie = prefixed
    bad, seen_html, seen_redirect = [], 0, 0
    for path in _page_paths(iid):
        status, headers, body = lc.request("GET", path, cookie)
        if 300 <= status < 400:
            seen_redirect += 1
            loc = headers.get("location", "")
            if _bad_addr(loc):
                bad.append((path, "Location", loc))
        ctype = headers.get("content-type", "")
        if ctype.startswith("text/html"):
            seen_html += 1
            bad += [(path, k, v) for k, v in stray_addresses(body)]
    assert seen_html > 60 and seen_redirect > 3, (seen_html, seen_redirect)       # 훑기가 빈손이 아니다
    assert bad == [], f"접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


# ── 그물 둘: 스크립트 파일·소스 속 주소 ─────────────────────────────────────────────────────────────
import ast  # noqa: E402

WD_ROOT = pathlib.Path(__file__).resolve().parent.parent
# 콘솔이 받는 경로의 첫 마디(라우트 표는 술어 행이 많아 표에서 뽑지 못한다) — JS 가 이 마디로 시작하는 문자열을 만들면 접두가 앞에 서야 한다
CONSOLE_SEGS = ("api|issues|fragment|merge|sessions|projects|code|git|docs|infra|settings|notifications|inbox|batch|op|live|"
                "calendar|plan|roadmap|chat|assist|search|go|palette|pending|decisions|meetings|memos|memo|keys|recent|assets|"
                "db|o|work|claude-run|code-inbox|relay|verdict|confirm|briefing|nightly|docs-stale|ai|login|logout|auth|people|"
                "executors|dev|preview|manifest|favicon")
# 따옴표로 열린 문자열이 콘솔 경로로 시작한다
_JS_ADDR_LIT = re.compile(r"""(?<![\w$.\]\)])(['"`])/(?:%s)(?![\w-]*\.[a-z]{2,4}\b)(?=[/?#'"`\\]|$)""" % CONSOLE_SEGS)
# 그 문자열 바로 앞에 접두가 있다(`WDB +`·`WD_BASE +`·`(window.WD_BASE||'') +`·`%s`·서버가 풀어 넣은 `"/watchdog" +` — `ui.BasedJS`)
_PREFIXED = re.compile(r"""(?:WDB|WD_BASE|\bB|\bbase\(\)|\|\|\s*(['"])\1\)|(?P<q>['"])/watchdog(?P=q))\s*\+\s*$""")
# 주소를 곧장 쓰는 호출·대입에 콘솔 경로 리터럴이 바로 온다(이 그물은 앞 접두 검사와 별개로 더 엄하다)
_JS_DIRECT = re.compile(
    r"""(?:\bfetch\(\s*|\blocation(?:\.href)?\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\.(?:action|href)\s*=\s*"""
    r"""|\bwindow\.open\(\s*|\bgo\(\s*)(['"`])/(?!/|watchdog['"`]\s*\+)""")
_JS_LIKE = re.compile(r"\bdocument\.|\bfunction\s*\(|addEventListener|=>")


def _blank(m):
    return re.sub(r"[^\n]", " ", m.group(0))               # 길이와 줄 수를 지켜 비운다(줄 번호·앞 글자 대조가 어긋나지 않게)


def _strip_js_comments(js):
    js = re.sub(r"/\*.*?\*/", _blank, js, flags=re.S)
    return re.sub(r"(?<![:\w'\"\\])//[^\n]*", _blank, js)


_APP_MARK = re.compile(r"/\*app\*/\s*$")


def stray_js_addresses(js):
    """JS 본문에서 접두 없이 만든 콘솔 주소 — (줄 번호, 줄). 앞에 `/*app*/` 를 단 리터럴은 **앱 경로**(접두 없는 값 — 비교·`back`
    값·표시 열쇠)라고 밝힌 것이라 건너뛴다."""
    raw, js = js, _strip_js_comments(js)
    bad = []
    for m in _JS_ADDR_LIT.finditer(js):
        before = js[max(0, m.start() - 40):m.start()]
        if _PREFIXED.search(before) or _APP_MARK.search(raw[max(0, m.start() - 12):m.start()]):
            continue
        bad.append((js.count("\n", 0, m.start()) + 1, js.splitlines()[js.count("\n", 0, m.start())].strip()[:120]))
    for m in _JS_DIRECT.finditer(js):
        bad.append((js.count("\n", 0, m.start()) + 1, js.splitlines()[js.count("\n", 0, m.start())].strip()[:120]))
    return sorted(set(bad))


def _js_files():
    out = sorted(WD_ROOT.glob("web/*.js"))
    out += sorted(WD_ROOT.glob("plugins/*/web/*.js"))
    return out


# ── 저장소·워크트리·인박스·세션이 있어야 뜨는 화면 ───────────────────────────────────────────────
# 위 쪽 훑기는 빈 DB 에서 렌더 가능한 쪽만 본다. 코드 화면·livediff·인박스 상세·세션 화면은 저장소와 항목이 있어야 뜨므로, 이미 그런
# 화면을 렌더하는 시험의 도구(`test_livediff.wt` — 저장소 하나와 워크트리 하나)를 가져다 쓴다.
from test_livediff import _fresh_memos, wt  # noqa: E402,F401  (fixture 로 쓴다 — `_fresh_memos` 는 autouse 메모 비우기)

import codeview  # noqa: E402
import inbox  # noqa: E402
import livediff  # noqa: E402


@pytest.fixture
def prefixed_rich(wt, monkeypatch, code_server_base):
    """`prefixed` + 저장소(`edge`)·워크트리(`feat-wt`)·인박스 항목 둘·세션 한 줄. 자식 프로세스는 `git`·`tar`·`rg` 만 허용한다."""
    repo, _work = wt                                          # 저장소는 막기 전에 만든다
    lc, iid, cookie = _prefixed_console(monkeypatch, allow_git=True)
    monkeypatch.setattr(codeview, "BLAME_CHUNK_LINES", 1)                    # 3줄짜리 파일도 구간 이동 줄이 선다
    monkeypatch.setattr(livediff, "TEXT_MAX_BYTES", 8)                       # 작은 파일도 「잘랐다」→ raw 링크가 선다
    conn = tracker.connect()
    try:
        for t in ("접두 생각 하나", "접두 생각 둘"):
            inbox.handle_new({"text": [t]})
        ideas = [r["id"] for r in tracker.list_ideas(conn)]
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin) VALUES (?,?,?,?,?,?)",
                     (iid, f"i{iid}", "aaaaaaaa-1111-4222-8333-444444444444", "2026-10-12T14:00:00", "aaaaaaaa", "launch"))
        conn.commit()
    finally:
        conn.close()
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    with lc:
        yield lc, iid, cookie, ideas, sha


def _rich_paths(iid, ideas, sha):
    code = ["/code", "/code/edge", "/code/edge/main", "/code/edge/main/tree", "/code/edge/main/tree/src",
            "/code/edge/main/blob/src/a.py", "/code/edge/main/blob/doc/r.md", "/code/edge/main/blob/data/t.csv",
            "/code/edge/main/blob/img/logo.png", "/code/edge/main/blame/doc/r.md?from=2", "/code/edge/main/annot/doc/r.md",
            "/code/edge/main/log/src/a.py", "/code/edge/main/changes", "/code/edge/main/hits?q=return",
            "/code/edge/main?q=return", "/code/edge/main/trace/src/a.py", "/code/edge/main/pick/src/a.py",
            f"/code/edge/main/diff/src/a.py?a={sha}", f"/git/edge/{sha}", "/search?q=return&tab=text", "/search?q=a",
            "/search/hits?q=return", "/code-inbox/targets", "/code-inbox/status", "/code/edge/feat/blob/src/a.py",
            "/code/edge/feat/wtdiff/doc/r.md"]
    live = ["/live", "/live/feat-wt", "/live/feat-wt?view=wt", "/live/feat-wt/f/src/a.py", "/live/feat-wt/f/doc/r.md?view=wt",
            "/live/feat-wt/f/img/logo.png", "/live/feat-wt/v", "/live/feat-wt/s/src/a.py", "/live/feat-wt/raw/src/a.py"]
    rest = [f"/inbox/{i}" for i in ideas] + ["/inbox", "/sessions", "/sessions?s=aaaaaaaa", "/sessions/list",
                                             "/sessions/steps?s=aaaaaaaa", f"/issues/{iid}", f"/issues/{iid}/sessionchat",
                                             "/issues/flow", f"/issues/{iid}/panel"]
    return code + live + rest


def test_pages_prefixed_with_repo_worktree_inbox_and_session(prefixed_rich):
    """저장소·워크트리·인박스 항목·세션이 있어야 뜨는 화면(코드·livediff·인박스 상세·세션)도 같은 훑기 — 이전엔 여기가 새도 안 보였다."""
    lc, iid, cookie, ideas, sha = prefixed_rich
    bad, rendered, seen, app = [], 0, set(), {}
    for path in _rich_paths(iid, ideas, sha):
        status, headers, body = lc.request("GET", path, cookie)
        if 300 <= status < 400 and _bad_addr(headers.get("location", "")):
            bad.append((path, "Location", headers["location"]))
        if headers.get("content-type", "").startswith("text/html") and status == 200:
            rendered += 1
            bad += [(path, k, v) for k, v in stray_addresses(body)]
            for m in _ATTR_RE.finditer(body):                                       # 앱 경로 칸은 접두가 없어야 한다
                if m.group(1).lower() in APP_PATH_ATTRS:
                    v = _html.unescape(m.group(2) if m.group(2) is not None else m.group(3))
                    app.setdefault(m.group(1).lower(), []).append(v)
                    if not v.startswith("/") or v.startswith(BASE + "/"):
                        bad.append((path, m.group(1), v + "  ← 스크립트가 WD_BASE 를 붙이는 앱 경로 칸"))
        elif headers.get("content-type", "").startswith("application/json") and status == 200:
            bad += [(path, k, v) for k, v in stray_addresses(body.replace('\\"', '"').replace("\\/", "/"))]
        seen.add(path)
    assert rendered >= 25, rendered                                                  # 실제로 그려진 쪽이 충분하다
    assert set(app) == APP_PATH_ATTRS, sorted(app)                                   # `/code` 첫 화면이 그 칸을 다 그렸다
    assert bad == [], f"접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_js_uses_wd_base():
    """`web/*.js`(와 플러그인 `web/*.js`)가 콘솔 경로 리터럴로 주소를 만들면 앞에 `WD_BASE` 접두가 선다 — 정규식 그물.
    `fetch(`·`location.href=`·`.action=` 에 리터럴이 곧장 오는 것은 0 이고, 그 밖에 따옴표로 열린 문자열이 콘솔 경로 마디
    (`/api`·`/issues`·…)로 시작하면 바로 앞이 `WDB +` 꼴이어야 한다."""
    files = _js_files()
    assert len(files) > 25, files
    bad = []
    for f in files:
        # 인라인으로 싣는 파일은 원문이 개인 모드 글자 그대로라 접두가 없다 — 접두 쪽 글자(`ui.BasedJS.based`)를 잰다
        text = (getattr(ui, _BASED_WEB[f.name]).based(BASE) if f.name in _BASED_WEB and f.parent.name == "web"
                else f.read_text(encoding="utf-8"))
        bad += [(f.name, ln, line) for ln, line in stray_js_addresses(text)]
    assert bad == [], "접두 없는 스크립트 주소:\n" + "\n".join(map(repr, bad))


# 인라인으로 싣는 `web/*.js`(파일 이름 → `ui` 상수 이름)
_BASED_WEB = {"sessions.js": "SESSIONS_JS", "flow.js": "FLOW_JS", "sessionchat.js": "SESSIONCHAT_JS",
              "annot.js": "ANNOT_JS", "tray.js": "TRAY_JS", "issueload.js": "ISSUELOAD_JS",
              "outpulse.js": "OUTPULSE_JS"}


def _based_call_ancestor(node, parent):
    """`ui.BasedJS(...)` 호출이나 `_WEB_BASE_EDITS` 표 안에 든 노드인가 — 원문 조각이라 접두가 없는 게 맞다."""
    while node is not None:
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "BasedJS":
            return True
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_WEB_BASE_EDITS" for t in node.targets):
            return True
        node = parent.get(node)
    return False


def test_based_js_is_personal_bytes_and_prefixed_when_based(monkeypatch):
    """R28 — 인라인 스크립트(`ui.BasedJS`)는 개인 모드(접두 빔)에서 원문 글자 그대로이고 `WD_BASE` 참조가 없다. 접두가 서면 서버가
    접두를 글자에 풀어 넣고(`\"/watchdog\"`), 그 글에는 접두 없는 주소가 없다. 표의 조각이 원문에 한 번씩 있는지는 `based()` 가 잰다."""
    import calendar_page  # noqa: F401  (BasedJS 를 만드는 모듈을 모두 싣는다)
    import chat_ui  # noqa: F401
    import plan  # noqa: F401
    assert len(ui.BASED_REGISTRY) >= 8, len(ui.BASED_REGISTRY)
    for js in ui.BASED_REGISTRY:
        assert js.based("") == str(js) and "WD_BASE" not in js, js[:60]
        monkeypatch.setattr(config, "BASE_PATH", "")
        assert f"{js}" == str(js)                                                  # f-string 도 원문
        monkeypatch.setattr(config, "BASE_PATH", BASE)
        based = f"{js}"
        assert based != str(js) and "WD_BASE" not in based and '"/watchdog"' in based, js[:60]
        assert stray_js_addresses(based) == [], (js[:60], stray_js_addresses(based))
    with pytest.raises(ValueError):                                              # 원문을 고치고 표를 안 고친 날
        ui.BasedJS("var a = 1;", (("var b", "var c"),)).based(BASE)


def test_personal_page_inline_scripts_have_no_wd_base(monkeypatch):
    """개인 모드로 렌더한 화면은 인라인 스크립트에 `WD_BASE` 가 한 글자도 없다(R28) — 세션 목록 화면이 대표다."""
    import sessionlist as sl
    monkeypatch.setattr(config, "BASE_PATH", "")
    html = sl.render_page("tok", {})
    assert ui.SESSIONS_JS in html and "WD_BASE" not in html
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    based = sl.render_page("tok", {})
    assert "WDB + '/sessions/steps?s='" in based and ui.SESSIONS_JS not in based


def test_python_embedded_js_uses_wd_base():
    """파이썬 소스에 박힌 스크립트(`plan._JS`·`chat_ui`·`issue_file`…)도 같다 — 스크립트처럼 생긴 문자열 상수만 훑는다."""
    bad = []
    for f in _py_sources():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        for node in ast.walk(tree):
            if _based_call_ancestor(node, parent):
                continue                                                          # `ui.BasedJS` 원문 — 접두 쪽 글자는 위 시험이 잰다
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _JS_LIKE.search(node.value):
                bad += [(str(f.relative_to(WD_ROOT)), node.lineno + ln - 1, line)
                        for ln, line in stray_js_addresses(node.value)]
    assert bad == [], "접두 없는 스크립트 주소:\n" + "\n".join(map(repr, bad))


def _py_sources():
    """콘솔의 파이썬 소스 — 시험·증적·diff-report·시안 생성기(`specs/`, 콘솔이 싣지 않는 정적 시안을 찍는 스크립트)는 뺀다."""
    out = []
    for f in tree_py(WD_ROOT):
        rel = f.relative_to(WD_ROOT).parts
        if rel[0] in ("tests", "evidence", "diff-report", "specs", "__pycache__") or "tests" in rel or "__pycache__" in rel:
            continue
        out.append(f)
    return out


# 주소 칸을 여는 글자 — `href="`·`action="`·`data-아무거나="`. `data-*` 는 이름 허용 목록이 아니다(새 주소 칸이 목록에 없어 새던 일).
_ATTR_OPEN = re.compile(r"""\b(href|action|src|formaction|poster|data-[\w-]+)=\\?["']""")
_UI_CALL = re.compile(r"\bui\.(?:addr|base|url)\(")           # 접두를 거치는 길 — 모듈의 `url()`(코드 화면 등)은 접두가 없다
_UI_CALL_IN_UI = re.compile(r"(?<![\w.])(?:addr|base|url)\(")
# 팀 서버 포털(`server/portal.py`, 이슈 #2294 판 B)은 `ui` 를 싣지 않는다 — 제 `href()` 가 서버 사이트의 접두
# (`server.conf.base_path`)를 붙인다. 접두가 실제로 붙는지는 `tests/test_server_portal.py` 가 렌더해서 잰다.
_SERVER_CALL = re.compile(r"(?<![\w.])href\(")
# 값이 바깥 주소거나 이미 접두가 붙은 채 들어오는 칸 — (칸 이름, 식 원문). 핵심 파일이 플러그인 파일을 가리키지 않도록 파일 이름은 안 적는다.
ADDR_EXPR_OK = {
    ("href", "NIGHTLY_BOT_BASE"),                                         # 팀 야간 봇 서버(바깥 주소)
    ("href", "esc(href)"),
    ("href", "ui.esc(m['path'])"),                                        # 받은 마크 카드 — 포털 마크의 바깥 `http(s)` 주소만 링크로 단다(이슈 #20442)
    ("href", "abs_url"),                                                  # ui.esc_links — 글 속 `https?://` 절대 주소(이슈 #1498)
    ("href", "path_url"),                                                 # ui._esc_paths — `path_href` 가 접두까지 붙여 돌려준 경로 주소(이슈 #1638)
    ("href", "html.escape(g['key'])"),                                    # 리포트 묶음 안 상대 주소 — 묶음 속 정적 한 장(콘솔 화면이 아니라 접두를 붙이면 깨진다, 이슈 #1556)
    ("src", "src"),                                                       # 같은 묶음 안 상대 주소(이미지)
    ("href", "offsite_abs"),                                              # 사내 망 전용 링크 안내의 원래 주소(바깥 절대 주소, 이슈 #20105)
    ("href", "esc(dom_href)"),                                            # 도메인 주소(팀 서버의 바깥 절대 주소, 이슈 #20149)
    ("href", "ui.esc(dom_href)"),
    ("href", "ui.esc(get_href)"),                                         # 설정 「폰 앱」 카드 「받는 화면 열기」 — 팀 서버 포털의 바깥 절대 주소(이슈 #20594)
    ("href", "ui.esc(auto_href)"),                                        # 설정 머지 큐 절 — 같은 쪽 조각(`#set-…`, 이슈 #20168)
    ("href", "_merge_settings_href(repo)"),                               # 머지 큐 화면 → 설정 머지 큐 카드 — 도우미가 `ui.url` 로 접두를 붙인다(이슈 #20168)
    ("href", "_merge_settings_href(key)"),
    ("href", "_merge_settings_href(PUSH_REPO)"),
    ("href", "esc(domain_href)"),                                        # 사내 주소로 연 팀원 요청 — 도메인 로그인(`conf.public_url()` 에 접두가 이미 들었다, 이슈 #20494)
    ("href", "esc(console_href)"),                                       # 사내 로그인 단추 — 내 콘솔 직접 주소(서버 경로가 아닌 바깥 절대 주소, 이슈 #20219)
    ("href", "rel(name)"),                                                # /show 폴더 목록 — 그 폴더 안 상대 주소(격리 문서라 콘솔 접두를 붙이면 깨진다, 이슈 #20398)
    ("src", "rel(name)"),
    ("href", "rel(d)"),
    ("href", "direct_href(target)"),                                    # 도메인으로 연 「등록한 기기」 카드 — 직접 주소의 바깥 절대 주소(이슈 #20757)
    ("action", "ui.esc(first['run'])"),                                  # 전체 지도의 「지금 셈하기」 — 첫 답의 `run` 은 `ui.url` 로 접두가 붙어 온다(이슈 #20806)
}
_DATA_ADDR_NAME = re.compile(r"url|href|frag|link", re.I)             # data-* 칸의 값 식 이름이 주소처럼 읽히면 접두를 요구한다


def _parts(node):
    """문자열 식을 (종류, 값) 조각 열로 편다 — 상수 조각 `("c", 글)`, 식 조각 `("e", 노드)`. `+` 로 이은 것도, f-string 도 한 열이다."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [("c", node.value)]
    if isinstance(node, ast.JoinedStr):
        out = []
        for v in node.values:
            out += _parts(v) if isinstance(v, ast.Constant) else [("e", v.value)]
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _parts(node.left) + _parts(node.right)
    return [("e", node)]


def stray_attr_sources(tree, fname):
    """AST 에서 접두 없이 주소를 내는 자리 — (줄, 칸, 종류, 값). 조각이 갈린 꼴(`'<form action="' + f"/inbox/…"`)도 본다.
    - 주소 칸이 열린 같은 상수 안에서 값이 `/`(`//` 아님)로 시작하면 `lit`.
    - 칸이 상수 끝에서 열리고 다음 조각이 `/` 로 시작하는 상수면 `split`.
    - 다음 조각이 식이면 `ui.addr(…)`·`ui.base()`·`ui.url(…)` 를 불러야 한다(`href`·`action`·`src`, 그리고 식 이름이 url·href·frag·link 로 읽히는 `data-*`)."""
    parent = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, (ast.JoinedStr, ast.Constant, ast.BinOp))):
            continue
        if isinstance(n, ast.BinOp) and not isinstance(n.op, ast.Add):
            continue
        if isinstance(n, ast.Constant) and not isinstance(n.value, str):
            continue
        up = parent.get(n)
        if isinstance(up, (ast.JoinedStr, ast.FormattedValue)) or (isinstance(up, ast.BinOp) and isinstance(up.op, ast.Add)):
            continue                                      # 뿌리 식만 — 안쪽 조각은 뿌리에서 함께 본다
        if _based_call_ancestor(n, parent):
            continue                                      # `ui.BasedJS` 원문·접두 표 — 스크립트 글이라 위 스크립트 그물이 본다
        ps = _parts(n)
        for i, (kind, val) in enumerate(ps):
            if kind != "c":
                continue
            for m in _ATTR_OPEN.finditer(val):
                name, rest = m.group(1), val[m.end():]
                if rest:
                    if rest.startswith("/") and not rest.startswith("//"):
                        out.append((n.lineno, name, "lit", rest[:30]))
                    continue
                if i + 1 >= len(ps):
                    continue
                nk, nv = ps[i + 1]
                if nk == "c":
                    if nv.startswith("/") and not nv.startswith("//"):
                        out.append((n.lineno, name, "split", nv[:30]))
                    continue
                src = ast.unparse(nv)
                if (_UI_CALL_IN_UI if fname == "ui.py" else _UI_CALL).search(src):
                    continue
                if fname.startswith("server/") and _SERVER_CALL.search(src):
                    continue                              # 서버 포털은 `ui` 를 못 싣는다 — 제 `href()` 가 서버 사이트 접두를 붙인다
                if name.startswith("data-") and not _DATA_ADDR_NAME.search(src):
                    continue
                if (name, src) in ADDR_EXPR_OK:
                    continue
                out.append((n.lineno, name, "expr", src[:70]))
    return out


def test_python_sources_have_no_unprefixed_address_attrs():
    """파이썬 소스의 문자열 식(상수·f-string·`+` 로 이은 것)에서 주소 칸이 접두 없이 나가는 자리가 0 — 렌더 시험이 닿지 못하는 길
    (오류 화면·POST 응답·저장소/세션/인박스가 있어야 뜨는 화면)까지 소스에서 잰다. 접두가 비면 `{ui.base()}` 가 빈 문자열이라
    개인 모드의 출력은 그대로다."""
    bad = []
    for f in _py_sources():
        rel = str(f.relative_to(WD_ROOT))
        bad += [(rel, *x) for x in stray_attr_sources(ast.parse(f.read_text(encoding="utf-8")), rel)]
    assert bad == [], f"접두 없는 주소 칸 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_attr_source_net_sees_split_and_unlisted_names():
    """그물 자체의 시험 — 갈린 상수·목록 밖 `data-*`·접두 없는 식을 잡고, 접두를 단 꼴은 통과시킨다."""
    def run(code, fname="x.py"):
        return stray_attr_sources(ast.parse(code), fname)
    assert run("x = '<form action=\"' + f\"/inbox/{i}/add\"") != []                     # 갈린 상수
    assert run("x = f'<div data-foo=\"/x\">'") != []                                    # 목록에 없는 data-*
    assert run("x = f'<a href=\"{ui.esc(url(k))}\">'") != []                            # 모듈의 url() 은 접두가 없다
    assert run("x = f'<a data-lvsec=\"{ui.esc(sec_url)}\">'") != []                     # 주소처럼 읽히는 식의 data-*
    assert run("x = f'<a href=\"{ui.base()}/x\" data-foo=\"{ui.addr(ui.esc(sec_url))}\">'") == []
    assert run("x = '<form action=\"' + f\"{ui.base()}/inbox/{i}/add\"") == []
    assert run("x = f'<a href=\"#f-{i}\" data-key=\"{key}\">'") == []


# ── 머리·자산·Location ───────────────────────────────────────────────────────────────────────────

def test_addr_prefixes_only_console_paths(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    assert ui.addr("/issues?x=1") == "/watchdog/issues?x=1" and ui.addr("/") == "/watchdog/"
    for same in ("https://github.com/x", "//evil", "/\\evil", "", "issues", "?q=1", "#a", "mailto:a@b", ":8100/p/x", None, 3):
        assert ui.addr(same) == same, same
    for ctl in ("/a\tb", "/search?q=a\nb"):                       # 제어 문자가 든 앱 경로는 접두가 비어도 거절(헤더 주입)
        with pytest.raises(ValueError):
            ui.addr(ctl)
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert ui.addr("/issues?x=1") == "/issues?x=1" and ui.base() == ""


def test_page_head_carries_base_only_when_prefixed(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    plain = ui.page("t", "<p>x</p>")
    assert "wd-base" not in plain and 'window.WD_BASE="' not in plain          # 개인 모드의 머리는 종전 글자 그대로
    assert 'href="/search"' in plain and 'src="/assets/' in plain
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    doc = ui.page("t", "<p>x</p>")
    assert '<meta name="wd-base" content="/watchdog">' in doc and '<script>window.WD_BASE="/watchdog";</script>' in doc
    assert doc.index("wd-base") < doc.index('<script src="/watchdog/assets/shell.')               # 셸 스크립트가 서기 전에 정해진다
    assert stray_addresses(doc) == [], stray_addresses(doc)
    assert 'window.WD_BASE="/watchdog";' in ui.mark_float()
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert 'window.WD_BASE="' not in ui.mark_float()


def test_css_and_manifest_follow_base():
    assert ui.css_with_base("") == ui.SHELL_CSS and "url(/assets/msr.woff2" in ui.CSS
    css = ui.css_with_base(BASE)
    assert "url(/watchdog/assets/msr.woff2" in css and "url(/assets/" not in css
    m = ui.manifest("")
    assert (m["id"], m["start_url"], m["scope"]) == ("/", "/", "/") and m["icons"][0]["src"] == ui.ICON_PNG_192
    m = ui.manifest(BASE)
    assert (m["id"], m["start_url"], m["scope"]) == ("/watchdog/",) * 3
    assert all(i["src"].startswith("/watchdog/assets/") for i in m["icons"])
    assert m["shortcuts"] and all(s["url"].startswith("/watchdog/") for s in m["shortcuts"])


def test_redirect_after_post_is_prefixed(prefixed):
    """쓰기 뒤 302/303 의 Location 도 접두를 품는다(`send_header` 한 자리)."""
    lc, iid, cookie = prefixed
    body = f"token={cookie['X-Watchdog-Token']}&state=hold&back=/issues".encode()
    status, h, _b = lc.request("POST", f"/issues/{iid}/state", {**cookie, "Content-Type": FORM_CT}, body)
    assert status in (302, 303) and h["location"].startswith(BASE + "/"), (status, h)     # 앱 경로(`back`)에 접두가 붙어 나간다
    assert h["location"] == BASE + "/issues", h["location"]


def test_ops_base_url_carries_the_prefix_when_site_says_so(tmp_path):
    """알림이 싣는 관제소 주소(`config.OPS_SVC_BASE`)는 site.toml `console.url` 그대로다 — 그 값이 접두를 품으면 알림 링크도 품는다."""
    import subprocess
    site = tmp_path / "site.toml"
    site.write_text('[console]\nurl = "https://team.example.org/watchdog"\nbase_path = "/watchdog"\n', encoding="utf-8")
    env = {**os.environ, "WATCHDOG_SITE": str(site), "WATCHDOG_TEST_SITE": str(site)}
    env.pop("WATCHDOG_OPS", None)
    out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import config; "
                          "print(config.OPS_SVC_BASE, config.BASE_PATH)" % str(WD_ROOT)],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    base_url, base_path = out.stdout.split()
    assert base_path == "/watchdog" and base_url.endswith(base_path)
    assert f"{base_url}/issues/7" == "https://team.example.org/watchdog/issues/7"


_ADDR_CALLS = {"base", "addr", "url", "frag", "toast", "collected", "nav", "subnav", "drawer", "page", "mark_float", "login_page",
               "message_page", "not_found_page", "base_head"}


def test_no_address_built_at_import_time():
    """모듈 수준(함수 밖)에서 접두를 읽는 `ui.base()`·`ui.addr()`·`ui.frag()` 류 호출이 0 — 접두를 import 때 굳히면 부를 때 읽는다는
    계약(`BASE_PATH` 를 시험이 갈아 끼운다)이 깨지고, 굳은 글자는 한 번 틀리면 프로세스가 죽을 때까지 간다. 내용주소 자산(CSS·manifest)만
    `config.BASE_PATH` 를 import 때 읽는 예외이고 `ui.css_with_base`·`ui.manifest` 로 따로 잰다."""
    bad = []
    for f in _py_sources():
        tree = ast.parse(f.read_text(encoding="utf-8"))

        def visit(node, infn):
            for ch in ast.iter_child_nodes(node):
                fn = infn or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                if not fn and isinstance(ch, ast.Call):
                    c = ch.func
                    if ((isinstance(c, ast.Attribute) and c.attr in _ADDR_CALLS and isinstance(c.value, ast.Name)
                         and c.value.id == "ui")
                            or (f.name == "ui.py" and isinstance(c, ast.Name) and c.id in _ADDR_CALLS)):
                        bad.append((str(f.relative_to(WD_ROOT)), ch.lineno))
                visit(ch, fn)
        visit(tree, False)
    assert bad == [], f"import 때 만든 주소: {bad}"


# ── 요청마다의 접두(이슈 #2294 판 F 작업 2) ──────────────────────────────────────────────────────

import threading  # noqa: E402

import tlsserve  # noqa: E402

from helpers import RELAY_PREFIX, relay_request as _relay  # noqa: E402,F401 — 옮겼다(이슈 #20059), 이름은 그대로


def _plain_console(monkeypatch):
    """접두 빈 콘솔 — `_prefixed_console` 와 같은 막이고 접두만 비운다."""
    lc, iid, cookie = _prefixed_console(monkeypatch)
    monkeypatch.setattr(config, "BASE_PATH", "")
    return lc, iid, cookie


# 접두가 빈 사내 화면은 접두 장치가 없던 때와 바이트까지 같아야 한다(이슈 #20068·#20069) — 접두가 빈 출력에 접두가 새면 안 된다.
# 예전엔 세 화면의 sha256 을 고정값으로 박아 견줬는데, 공유 자산(shell.css·셸 스크립트·인라인 web/*.js)을 고친 가지마다 값이
# 바뀌어 머지 큐에서 한 가지가 착지하면 뒤에 선 가지가 줄줄이 빨개졌다(이슈 #20102, 하루 정지 7번). 그래서 고정값 대신 같은
# 프로세스·같은 트리에서 빈 접두 출력과 사외 접두(`RELAY_PREFIX`) 출력을 받아, 알려진 접두 차이만 걷은 뒤 바이트 같음을 잰다.
# 걷는 것은 다섯뿐이다 — ① 머리의 `ui.base_head()`(접두가 빌 때는 아예 안 나간다) ② 접두가 든 자산 두 벌(셸 CSS·manifest)의 내용
# 해시와 사외 manifest 의 `crossorigin` ③ 인라인 `BasedJS` 의 접두 조각(`var WDB`·`WDB +` — 등록부로 원문에 되돌린다)
# ④ 주소 앞의 접두 글자 ⑤ `<html>` 의 사외 길 표지 `data-relay-scope`(이슈 #20179 판 6 — 사외 길의 기억은 탭의 주소라 `web/scope.js` 가 읽는다,
# `ui.relay_doc_attrs` — 플러그인 SKIP 경로 `data-relay-skip` 이 뒤에 붙는다). 그 밖의 차이는 무엇이든 빨갛다.
_PREFIX_ASSET_RES = (re.compile(rb'/assets/shell\.[0-9a-f]+\.css"'),                  # 글꼴 url( 이 접두를 품는다
                     re.compile(rb'/assets/manifest\.[0-9a-f]+\.webmanifest"'))        # start_url·scope 가 접두를 품는다
_MANIFEST_CRED_RE = re.compile(rb'(<link rel="manifest" href="[^"]*") crossorigin="use-credentials">')
_RELAY_MARK_RE = re.compile(rb'(<html lang="ko"[^>]*?) data-relay-scope="[^"]*"(?: data-relay-skip="[^"]*")?')


def _undate_archive(raw):
    """`/issues` 행 메뉴의 보관 「돌아올 날」 select(`issues._archive_options`)는 오늘 날짜에서 1주·1달·3달 뒤를 센다 — 날이 바뀌면
    지문이 바뀌어 전날 찍은 골든이 다음 날 아침부터 발행·게이트를 빨갛게 했다(이슈 #20068, 12-08 05:50 부터). 그 select 안의 날짜만
    지운다 — 보기 글(「1주 뒤」 등)과 기본 선택은 남는다(자정을 끼고 두 번 받아도 흔들리지 않게)."""
    def strip(m):
        blk = re.sub(rb'value="\d{4}-\d\d-\d\d"', b'value=""', m.group(0))
        return re.sub(rb' \xc2\xb7 \d{1,2}/\d{1,2}</option>', b' \xc2\xb7 </option>', blk)
    return re.sub(rb'<select name="until">.*?</select>', strip, raw, flags=re.S)


def _unclock(raw):
    """시계·프로세스 값만 비운다 — 두 출력이 서로 다른 순간에 그려져도 같게."""
    raw = re.sub(rb'data-mpnow="\d+"', b'data-mpnow="0"', raw)       # 머지 큐 띠가 지금 시각(초)을 싣는다 — 이것만 시계다
    raw = re.sub(rb'data-fresh-boot="[^"]*"', b'data-fresh-boot=""', raw)  # 기동 id 는 프로세스마다 다르다(이슈 #20004)
    return _undate_archive(raw)                                            # 「돌아올 날」 보기는 오늘에서 센다(이슈 #20068)


def _unprefix(raw):
    """사외 접두 출력에서 알려진 접두 차이(위 주석 ①~⑤)만 걷는다. ①은 정확히 한 번 있어야 한다 — 없으면 견주기가 헛돈다."""
    head = ui.base_head()                                   # 사외 요청 접두가 심긴 채로 부른다(호출 자리)
    assert head and RELAY_PREFIX in head
    assert raw.count(head.encode()) == 1, "사외 출력 머리의 접두 알림이 한 번이 아니다"
    raw = raw.replace(head.encode(), b"")
    for js in {str(j): j for j in ui.BASED_REGISTRY}.values():      # ③ 같은 원문이 여러 번 등록돼도 한 번만
        try:
            based = js.based(RELAY_PREFIX)
        except ValueError:                                  # 다른 시험이 일부러 만든 틀린 조각 — 화면에 실릴 수 없다
            continue
        if based != str(js):
            raw = raw.replace(based.encode(), str(js).encode())
    raw = _MANIFEST_CRED_RE.sub(rb'\1>', raw)               # ② 사외 manifest 만 자격을 싣고 가져온다(판 F 3.9)
    assert raw.count(b" data-relay-scope=") == 1, "사외 출력의 사외 길 표지가 한 번이 아니다"
    raw = _RELAY_MARK_RE.sub(rb'\1', raw, count=1)            # ⑤ 사외 길 표지(판 6)
    # ④ 주소 앞 접두만 지운다 — 맨 접두 값(따옴표 안)은 ①·③ 이 원문으로 되돌렸다. 접두를 아무 데서나 지우면 빈 접두 쪽에
    # 무조건 나가는 빈 값(`data-x=""`)이 사외 쪽 `data-x="<접두>"` 와 같아져 원래 목적(#20068·#20069)을 놓친다(머지 전 리뷰).
    return raw.replace((RELAY_PREFIX + "/").encode(), b"/")


def _unhash(raw):
    """② 접두가 든 자산 두 벌의 내용 해시를 비운다(양쪽 다). 셸 스크립트 등 접두 없는 자산의 해시는 그대로 견준다."""
    for rx in _PREFIX_ASSET_RES:
        raw = rx.sub(lambda m: re.sub(rb'\.[0-9a-f]+\.', b'.H.', m.group(0), count=1), raw)
    return raw


def _settled(get):
    """(상태, 본문). 일부 화면은 처음 열 때 비동기 캐시(세션 목록 등)가 차는 중이라 본문이 한 번 바뀐다 — 같은 본문이 연달아
    두 번 나올 때까지 받아 굳은 값을 잰다."""
    import time
    prev = None
    for _ in range(60):
        status, _h, body = get()
        cur = (status, _unclock(body if isinstance(body, bytes) else body.encode()))
        if cur == prev:
            break
        prev = cur
        time.sleep(0.1)
    return cur


def _both_prefixes(lc, cookie, relay_srv):
    """두 화면마다 {경로: (빈 접두 (상태, 본문), 사외 접두 (상태, 본문))}."""
    out = {}
    for path in ("/issues", "/settings"):    # `/` 는 이슈로 302 한다(#20145 판 2)
        plain = _settled(lambda: lc.request("GET", path, cookie))
        relay = _settled(lambda: _relay(relay_srv, "GET", path, cookie))
        out[path] = (plain, relay)
    return out


def _first_diff(a, b):
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    return f"{i}바이트째: 빈 접두 {a[max(0, i - 80):i + 120]!r}\n사외 접두(걷은 뒤) {b[max(0, i - 80):i + 120]!r}"


def test_empty_prefix_pages_byte_identical(monkeypatch, relay_srv):
    lc, _iid, cookie = _plain_console(monkeypatch)
    with lc:
        got = _both_prefixes(lc, cookie, relay_srv)
        again = _both_prefixes(lc, cookie, relay_srv)
    assert got == again, "화면이 흔들린다 — 같은 화면을 두 번 받은 바이트가 다르다"
    config.set_request_base(RELAY_PREFIX)                   # `_unprefix` 가 사외 접두의 머리 알림·BasedJS 조각을 그린다
    try:
        for path, ((ps, plain), (rs, relay)) in got.items():
            assert ps == rs == 200, (path, ps, rs)
            # 빈 접두 출력엔 접두 흔적이 없다 — 접두 글자도, 머리의 접두 알림(빈 값으로라도)도
            assert RELAY_PREFIX.encode() not in plain and b"/watchdog/c/" not in plain, path
            assert b'name="wd-base"' not in plain and b'window.WD_BASE="' not in plain, path
            # 사외 출력은 접두를 품는다 — 아니면 아래 견주기가 헛돈다
            assert (RELAY_PREFIX + "/assets/").encode() in relay and b'name="wd-base"' in relay, path
            # 설정의 바로 열기 켬끔은 도메인으로 연 화면에만 선다(이슈 #20149) — 그 한 줄을 걷으면 같다
            row = settings_page.direct_row().encode()
            assert (relay.count(row), plain.count(row)) == ((1, 0) if path == "/settings" else (0, 0)), path
            # 「PC 에 붙기」를 켜는 것은 직접 주소에서만 한다(이슈 #20898) — 켜기 줄 하나가 길마다 다르다
            line = re.compile(rb'<div class="tms-line"><p class="tms-g"><b>' + "꺼져 있다".encode() + rb"</b>.*?</div>", re.S)
            assert len(line.findall(relay)) == len(line.findall(plain)) == (1 if path == "/settings" else 0), path
            plain = line.sub(b"", plain)
            norm = _unhash(_unprefix(line.sub(b"", relay.replace(row, b""))))
            assert _unhash(plain) == norm, f"{path} 빈 접두 출력이 사외 출력과 접두 차이 밖에서 갈린다\n" + _first_diff(
                _unhash(plain), norm)
    finally:
        config.set_request_base(None)


def test_request_base_overrides_and_clears(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    config.set_request_base(RELAY_PREFIX)
    try:
        assert ui.url("/issues") == RELAY_PREFIX + "/issues"
        assert ui.base() == RELAY_PREFIX and ui.addr("/x") == RELAY_PREFIX + "/x"
        assert config.base_path() == RELAY_PREFIX and config.request_is_relay()
    finally:
        config.set_request_base(None)
    assert ui.url("/issues") == "/issues" and not config.request_is_relay()
    # 요청 접두는 사이트 접두를 **덮는다**(이어 붙이지 않는다 — 서버가 준 접두가 이미 사이트 접두를 품는다)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    config.set_request_base(RELAY_PREFIX)
    try:
        assert ui.url("/issues") == RELAY_PREFIX + "/issues"
    finally:
        config.set_request_base(None)
    assert ui.url("/issues") == "/watchdog/issues"


def test_request_origin_rides_with_base_and_clears(monkeypatch):
    """바깥 origin(사외 링크 설계 3.2)은 접두와 함께 심기고 함께 지워진다 — `request_outside_base` 는 `origin + 접두`,
    origin 을 모르면 접두만, 사외 요청이 아니면 빈 값."""
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert config.request_outside_base() == ""
    config.set_request_base(RELAY_PREFIX, "https://out.example")
    try:
        assert config.request_outside_base() == "https://out.example" + RELAY_PREFIX
    finally:
        config.set_request_base(None)
    assert config.request_outside_base() == "" and getattr(config._RB, "origin", "") == ""
    config.set_request_base(RELAY_PREFIX)
    try:
        assert config.request_outside_base() == RELAY_PREFIX
    finally:
        config.set_request_base(None)


def test_relay_addr_origin_field():
    """`RelayAddr.origin` 은 기본 빈 값이라 옛 호출(스트림, 접두)이 그대로 돈다. `relay_origin` 은 중계가 아니면 빈 값."""
    old = tlsserve.RelayAddr(3, RELAY_PREFIX)
    new = tlsserve.RelayAddr(3, RELAY_PREFIX, "https://out.example")
    assert old.origin == "" and new.origin == "https://out.example" and new == ("relay", 3) and new.prefix == RELAY_PREFIX

    class H:
        client_address = new
    assert tlsserve.relay_origin(H()) == "https://out.example"
    H.client_address = ("127.0.0.1", 5)
    assert tlsserve.relay_origin(H()) == "" and tlsserve.relay_prefix(H()) is None


def test_request_base_does_not_leak_across_threads(monkeypatch):
    """스레드 A 는 사외 접두를 심고 200번 그리고, 스레드 B 는 접두 없이 200번 그린다 — B 의 출력에 사외 접두가 0번."""
    monkeypatch.setattr(config, "BASE_PATH", "")
    start = threading.Barrier(2)
    seen = {"a": [], "b": []}

    def worker(name, prefix):
        start.wait()
        for _ in range(200):
            config.set_request_base(prefix)
            try:
                seen[name].append(ui.page("t", f'<a href="{ui.url("/issues")}">x</a>'))
            finally:
                config.set_request_base(None)

    ta = threading.Thread(target=worker, args=("a", RELAY_PREFIX))
    tb = threading.Thread(target=worker, args=("b", None))
    ta.start(), tb.start()
    ta.join(30), tb.join(30)
    assert len(seen["a"]) == len(seen["b"]) == 200
    assert all("/watchdog/c/" not in d for d in seen["b"])
    assert all(RELAY_PREFIX + "/issues" in d for d in seen["a"])


# ── 중계(사외 길) 요청을 실제 `console.Handler` 로 ─────────────────────────────────────────────────

# `_relay` 는 `helpers.relay_request`, 고정물 `relay_srv` 는 루트 conftest 로 옮겼다(이슈 #20059).


def test_relay_prefix_location(monkeypatch, relay_srv):
    """사외 길 POST 의 302 Location 은 요청 접두로 시작하고, 사이트 접두가 있어도 겹치지 않는다."""
    lc, iid, cookie = _prefixed_console(monkeypatch)
    with lc:
        for site_base in ("", BASE):
            monkeypatch.setattr(config, "BASE_PATH", site_base)
            body = f"token={TOKEN}&state=hold&back=/issues".encode()
            status, h, _b = _relay(relay_srv, "POST", f"/issues/{iid}/state", {**cookie, "Content-Type": FORM_CT}, body)
            assert status in (302, 303), (site_base, status, h)
            assert h["location"] == RELAY_PREFIX + "/issues", (site_base, h["location"])
            assert "/watchdog/c/alice/watchdog/" not in h["location"]


def test_relay_binding_is_cleared_after_each_request(monkeypatch, relay_srv):
    """중계 요청이 끝나면 접두가 지워진다 — 다음 요청(중계 아님)이 사외 접두를 안 본다."""
    lc, iid, cookie = _plain_console(monkeypatch)
    with lc:
        status, _h, body = _relay(relay_srv, "GET", "/issues", cookie)
        assert status == 200 and (RELAY_PREFIX + "/issues").encode() in body
        assert not config.request_is_relay()
        status, _h, body = lc.request("GET", "/issues", cookie)
        assert status == 200 and "/watchdog/c/" not in (body if isinstance(body, str) else body.decode())


def test_relay_handler_plants_origin_and_clears(monkeypatch, relay_srv):
    """`Handler` 가 중계 요청의 접두와 바깥 origin·표(이슈 #20059)를 함께 심고, 끝나면 `set_request_base(None)` 으로 다 지운다."""
    lc, _iid, cookie = _plain_console(monkeypatch)
    calls, real = [], config.set_request_base
    ticket = "0123456789abcdef0123456789abcdef"

    def spy(value, origin="", ticket=""):
        calls.append((value, origin, ticket))
        real(value, origin, ticket)
    monkeypatch.setattr(config, "set_request_base", spy)
    with lc:
        status, _h, _b = _relay(relay_srv, "GET", "/issues", cookie, origin="https://out.example")
        assert status == 200
        assert calls[0] == (RELAY_PREFIX, "https://out.example", "") and calls[-1][0] is None, calls
        calls.clear()
        status, _h, _b = _relay(relay_srv, "GET", "/issues", {**cookie, "X-Watchdog-Relay-Ticket": ticket},
                                origin="https://out.example")
    assert status == 404                     # 표로 온 요청의 격리 머리 없는 화면은 글 없는 404 로 접힌다(리뷰 Important)
    assert calls[0] == (RELAY_PREFIX, "https://out.example", ticket) and calls[-1][0] is None, calls
    assert config.request_ticket() == ""


def _stray_for(doc, prefix):
    """`stray_addresses` 의 사외 접두판 — 콘솔 안 경로 주소가 `prefix` 로 시작해야 하고 접두가 겹치면 안 된다."""
    def bad(v):
        v = _html.unescape(v).strip()
        if not v.startswith("/") or v.startswith("//"):
            return False
        if v.startswith(prefix + prefix) or "/watchdog/c/alice/watchdog/" in v:
            return True
        return not (v == prefix or v.startswith((prefix + "/", prefix + "?", prefix + "#")))
    out = [(m.group(1).lower(), m.group(2) if m.group(2) is not None else m.group(3))
           for m in _ATTR_RE.finditer(doc) if m.group(1).lower() not in NOT_ADDRESS_ATTRS]
    out += [("refresh", m.group(1)) for m in _REFRESH_RE.finditer(doc)]
    return [(k, v) for k, v in out if bad(v)]


def test_relay_prefix_pages_all_prefixed(monkeypatch, relay_srv):
    """`test_pages_all_prefixed` 의 경로 목록을 사외 접두로 다시 그린다 — 주소 칸과 `Location` 이 모두 사외 접두를 품는다."""
    lc, iid, cookie = _plain_console(monkeypatch)
    bad, seen_html, seen_redirect = [], 0, 0
    with lc:
        for path in _page_paths(iid):
            status, h, body = _relay(relay_srv, "GET", path, cookie)
            if 300 <= status < 400:
                seen_redirect += 1
                loc = h.get("location", "")
                if loc.startswith("/") and not (loc == RELAY_PREFIX or loc.startswith((RELAY_PREFIX + "/", RELAY_PREFIX + "?"))):
                    bad.append((path, "Location", loc))
            if h.get("content-type", "").startswith("text/html"):
                seen_html += 1
                bad += [(path, k, v) for k, v in _stray_for(body.decode("utf-8", "replace"), RELAY_PREFIX)]
    assert seen_html > 60 and seen_redirect > 3, (seen_html, seen_redirect)
    assert bad == [], f"사외 접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_relay_shell_css_fonts_prefixed(monkeypatch, relay_srv):
    """셸 CSS 는 접두마다 한 벌이다 — 사외 접두 쪽 글꼴 url( 이 사외 접두의 `/assets/` 로 시작한다."""
    lc, _iid, cookie = _plain_console(monkeypatch)
    with lc:
        status, _h, body = _relay(relay_srv, "GET", "/issues", cookie)
        html_ = body.decode("utf-8", "replace")
        css_href = re.search(r'<link rel="stylesheet" href="([^"]*shell\.[^"]+\.css)"', html_).group(1)
        assert css_href.startswith(RELAY_PREFIX + "/assets/shell.")
        status, _h, css = _relay(relay_srv, "GET", css_href[len(RELAY_PREFIX):], cookie)
    css = css.decode()
    assert status == 200
    urls = [m for m in re.findall(r"url\(([^)]+)\)", css) if m.startswith("/")]
    assert urls and all(m.startswith(RELAY_PREFIX + "/assets/") for m in urls), urls[:5]

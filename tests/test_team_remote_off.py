"""팀 모드 — 이 판(이슈 #1374)의 새 부품·새 주소를 끄는 그물(Task 10 — spec 5.13, 5.11 팀 모드 줄, 결정 58·76, C30).

지키는 것. ① 5.10 의 새 주소(`/o/remote-view/…`, `/code/fetch`, `/code/fetch-state`, `/code/seen/undo`·`/code/seen/mark`,
`/code/seen-counts`, `/code/files`)가 팀 모드에서 member·admin 주체로 GET·POST 모두 404 다 — 쿠키 세션의 CSRF 를 본문과
헤더에 맞춰 실어도(403 이 아니라 404). 처리 몸이 「성공」을 돌려줄 수 있게 바꿔 둬도 404 이고 그 몸은 불리지 않는다.
② 같은 목록이 개인 모드에선 그 처리 몸까지 닿는다(그물이 비어 통과하지 않게). ③ 팀 모드 /o·/code 랜딩은 찾기 칸과
`?q=` 되살리기만 서고, 원격 묶음·받기 상태·「지금 받기」·파일 묶음·원격 보기 부품이 HTML 에 없다. ④ 팀 모드 변경 화면
GET 은 `code_seen` 에 적지 않고 받기를 띄우지 않는다(열 때 받기 포함). ⑤ 「내」를 전제한 글을 내지 않는다.
⑥ `people.PERMS` 와 라우트 골든 두 파일은 이 판 앞(HEAD `4f321a25a`) 그대로다.
모든 요청은 진짜 소켓(`LiveConsole`)으로 라우트 사슬을 지난다. 저장소는 임시 bare origin 과 복제본뿐이다(결정 86).
"""
import hashlib
import os
import pathlib
import re
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auth  # noqa: E402
import codeopen  # noqa: E402
import codeseen  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import executor_api  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import merge_queue  # noqa: E402
import people  # noqa: E402
import remotebranch  # noqa: E402
import remoteview  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

git = helpers.git
TOKEN = "team-remote-off-token"
FORM = "application/x-www-form-urlencoded"
B = "origin/for-a"
MIA_URL = "https://192.0.2.9:8443"

NEW_GET = ["/o/remote-view/edge?job=1", "/o/remote-view/edge/job/1", "/o/remote-view/edge/stash",
           "/code/fetch-state?repo=edge&screen=o&since=0", "/code/seen-counts?repo=edge&b=origin/for-a",
           "/code/files?repo=edge&q=ab"]
NEW_POST = ["/o/remote-view/edge/switch", "/o/remote-view/edge/job/1/go", "/o/remote-view/edge/job/1/resume",
            "/o/remote-view/edge/job/1/refetch", "/o/remote-view/edge/job/1/as-is", "/o/remote-view/edge/cancel",
            "/o/remote-view/edge/stash/1/restore", "/o/remote-view/edge/stash/1/drop",
            "/code/fetch", "/code/seen/undo", "/code/seen/mark"]

# 처리 몸 — 콘솔이 팀 모드 갈래로 닫는 것은 「성공」을 돌려주는 가짜로 바꿔 둔다(팀 모드 404 가 몸의 「없는 작업」 404 가
# 아니라 콘솔 갈래의 404 라는 증거). 몸이 스스로 팀 모드를 닫는 둘(`counts_json`·`render_files`)은 진짜 그대로 둔다.
_FAKE = {
    (remoteview, "handle_get"): lambda rest, q: (200, "html", "<p>가짜 진행 화면</p>"),
    (remoteview, "handle_post"): lambda rest, form: (303, "/o"),
    (fetchstate, "state_json"): lambda q: (200, {"state": "none"}),
    (fetchstate, "handle_post"): lambda form: "/code",
    (codeseen, "handle_post"): lambda action, form: (303, "/code"),
}
# 경로 → 그 경로가 닿아야 할 몸(개인 모드) — 가짜 몸 이름 또는 진짜 몸 표식.
_REACH = {"/o/remote-view/edge?job=1": "handle_get", "/o/remote-view/edge/job/1": "handle_get",
          "/o/remote-view/edge/stash": "handle_get", "/code/fetch-state": "state_json",
          "/code/fetch": "fetchstate.handle_post", "/code/seen/undo": "codeseen.handle_post",
          "/code/seen/mark": "codeseen.handle_post"}

# 이 판 앞(HEAD 4f321a25a)의 `people.PERMS` 키와 라우트 골든 두 파일의 sha256 — 이 판은 어느 것도 바꾸지 않는다(5.13).
# (`route_golden.json` 의 해시는 새 라우트가 골든에 들어올 때마다 갱신한다 — 이슈 #1556 이 `/issues/{id}/req` 여섯 칸을,
# 이슈 #1779 가 `/issues/{id}/pan?k=1` 여섯 칸을 더했고 `POST /issues/{id}/split[/] [token]` 두 칸을 302 에서 거절
# 화면 200 으로 바꿨다 — 새 분할 거절 D10. 이슈 #2348 이 `GET /sessions/talk [anon]` 한 칸을 더했다.)
PERMS_BEFORE = ['batch.admin', 'decision.answer', 'executor.any', 'executor.own', 'issue.write', 'launch.own',
                'log.write', 'maint.toggle', 'merge.halt', 'merge.own', 'merge.request', 'people.admin', 'pool.admin',
                'project.admin', 'repo.admin', 'settings.own', 'settings.team', 'team_merge.admin', 'view']
GOLDEN_SHA256 = {"route_golden.json": "3160dacd4511d2b1e689c721e146b951143d2b497ae195bc31d0d32f5f37e1d5",
                 "route_golden_team.json": "8d25786becf03fc82c02039be99f57421b353b51dcea2a4f8d9eb4eec2889e5e"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """임시 origin + 복제본(팀원 브랜치 `for-a` 를 받아 둠)을 `edge` 로 등록하고, 처리 몸을 가짜로 바꾸고, 받기·적기
    길을 모두 엿본다. `calls` 에 불린 몸 이름이 쌓인다."""
    p = helpers.remote_pair(tmp_path)
    helpers.mate_push(p, "for-a", {"src/a.txt": "1\n"}, "팀원 첫 커밋")
    git(p.mine, "fetch", "-q", "origin")
    git(p.mine, "worktree", "add", "-q", "-b", "i13-feat", str(tmp_path / "wt-i13"), "develop")
    helpers.use_repo(monkeypatch, "edge", str(p.mine))
    remotebranch.invalidate()
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(codeopen, "_TEAM_MEMO", {})
    monkeypatch.setattr(codeopen, "TEAM_MEMO_SEC", 0)
    calls = []

    def _spy(name, fn):
        def run(*a, **kw):
            calls.append(name)
            return fn(*a, **kw)
        return run
    for (mod, name), fake in _FAKE.items():
        label = name if mod is remoteview or name == "state_json" else f"{mod.__name__}.{name}"
        monkeypatch.setattr(mod, name, _spy(label, fake))
    # 받기·적기 길 — 팀 모드에서 하나라도 불리면 진다. 개인 모드에서는 받기를 띄우지 않게 막아 둔다.
    monkeypatch.setattr(merge_queue, "push_pending_peek", _spy("push_pending_peek", lambda *a, **k: None))
    monkeypatch.setattr(merge_queue, "push_pending", _spy("push_pending", lambda *a, **k: (None, "막음")))
    monkeypatch.setattr(fetchstate, "fetch", _spy("fetch", lambda *a, **k: (0, "")))
    monkeypatch.setattr(codeseen, "record", _spy("record", codeseen.record))
    monkeypatch.setattr(codeseen, "mark", _spy("mark", codeseen.mark))
    monkeypatch.setattr(codeseen, "undo", _spy("undo", codeseen.undo))
    yield {"pair": p, "calls": calls}
    auth.clear()


def _team(monkeypatch):
    """팀 모드로 바꾸고 member(mia)·admin(ada) 의 쿠키·CSRF. 둘 다 실행기가 워크트리 둘과 code-server 주소를 실었다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    out = {}
    try:
        for login, role in (("mia", "member"), ("ada", "admin")):
            uid = people.add(c, login, role=role)
            eid = people.executor_new(c, uid, f"{login}-pc")[0]
            cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
            out["member" if role == "member" else "admin"] = {
                "h": {"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf}, "csrf": csrf, "ex": eid}
    finally:
        c.close()
    rows = [{"slug": "i9-feat", "path": "/srv/mia/git/E/.worktrees/i9-feat", "repo": "edge", "branch": "i9-feat",
             "main": False},
            {"slug": "E", "path": "/srv/mia/git/E", "repo": "edge", "branch": "develop", "main": True}]
    for who in ("member", "admin"):
        executor_api.beat(out[who]["ex"], {"worktrees": rows, "code_server_url": MIA_URL})
    return out


def _post_body(token, path):
    form = {"token": token, "back": "/o", "branch": B, "repo": "edge", "to": "0" * 40, "stash": "1"}
    return urllib.parse.urlencode(form).encode()


def _markup(html):
    """인라인 `<style>`·`<script>` 를 걷은 표시 HTML — 부품이 없다는 단언이 JS·CSS 안 글자에 걸리지 않게."""
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.S)


def _hist():
    c = tracker.connect()
    try:
        return c.execute("SELECT repo, branch, sha FROM code_seen").fetchall()
    finally:
        c.close()


# ── ① ② 새 주소 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who", ["member", "admin"])
def test_new_paths_404_in_team_mode(who, world, monkeypatch):
    heads = _team(monkeypatch)[who]
    with LiveConsole() as lc:
        for path in NEW_GET:
            code, _h, _b = lc.request("GET", path, dict(heads["h"]))
            assert code == 404, (who, "GET", path, code)
        for path in NEW_POST:
            code, rh, _b = lc.request("POST", path, {**heads["h"], "Content-Type": FORM},
                                      _post_body(heads["csrf"], path))
            assert code == 404, (who, "POST", path, code, rh.get("location"))
    assert world["calls"] == [], world["calls"]                 # 처리 몸·받기·적기 어느 것도 불리지 않았다
    assert _hist() == []


def test_new_paths_exist_in_personal_mode(world):
    """같은 목록이 개인 모드에선 404 가 아니고 그 경로의 처리 몸에 닿는다 — 위 시험이 빈 그물로 통과하지 않게."""
    calls = world["calls"]
    h = {"X-Watchdog-Token": TOKEN}
    with LiveConsole() as lc:
        for path in NEW_GET:
            del calls[:]
            code, _h, _b = lc.request("GET", path, dict(h))
            assert code == 200, (path, code)
            want = _REACH.get(path) or _REACH.get(path.split("?")[0])
            if want:
                assert want in calls, (path, calls)
        for path in NEW_POST:
            del calls[:]
            code, rh, _b = lc.request("POST", path, {**h, "Content-Type": FORM}, _post_body(TOKEN, path))
            assert code == 303, (path, code)
            want = _REACH.get(path) or "handle_post"
            assert want in calls, (path, calls)


# ── ③ ⑤ /o 와 /code 랜딩 ───────────────────────────────────────────────────

_GONE = ("pkstate", "pkremote", "pkview", "pksum", "data-fetchpoll", "data-seencounts", "data-fs-slot", "지금 받기",
         "마지막 받기", "받은 기록이 없다", "/code/fetch", "/o/remote-view/", "원격 보기", "팀원 브랜치", "방금 받음",
         "원격 브랜치 목록", "본 뒤", "data-lfiles", "data-lshort", "/code/files", "/code/seen", "내 워크트리",
         "내 원격")


@pytest.mark.parametrize("who", ["member", "admin"])
def test_team_o_and_landing_have_field_only(who, world, monkeypatch):
    heads = _team(monkeypatch)[who]
    with LiveConsole() as lc:
        code, _h, o = lc.request("GET", "/o?q=i9", dict(heads["h"]))
        assert code == 200
        code, _h, land = lc.request("GET", "/code?q=for", dict(heads["h"]))
        assert code == 200
    o_m, land_m = _markup(o), _markup(land)
    for gone in _GONE:
        assert gone not in o_m, ("/o", gone)
        assert gone not in land_m, ("/code", gone)
    assert ui.FETCHPOLL_JS not in o and ui.FETCHPOLL_JS not in land       # 받기 조각 읽기 JS 도 안 싣는다
    # 찾기 칸 둘은 선다 — /o(결정 76)는 `name=q`, 랜딩(결정 58)은 `name=ref` + `data-wd-find`
    assert 'class="pkfind"' in o_m and 'name="q"' in o_m
    assert "data-wd-find" in land_m and 'name="ref"' in land_m
    assert 'value="i9"' in o_m, "팀 모드 /o 가 ?q= 를 칸에 되살리지 않는다(결정 78)"
    assert 'data-g="wt"' in o_m and "i9-feat" in o_m
    assert 'value="for"' in land_m, "팀 모드 랜딩이 ?q= 를 칸에 되살리지 않는다(결정 78)"
    assert world["calls"] == [], world["calls"]                 # 열 때 받기를 띄우지 않는다


def test_team_wording_drops_my(world, monkeypatch):
    """5.13 끝 — 「나」를 전제한 글을 내지 않는다: 묶음 이름은 「워크트리」, 랜딩 부제는 파일 찾기를 말하지 않는다."""
    heads = _team(monkeypatch)["member"]
    with LiveConsole() as lc:
        _c, _h, land = lc.request("GET", "/code", dict(heads["h"]))
        _c, _h, o = lc.request("GET", "/o", dict(heads["h"]))
    land_m, o_m = _markup(land), _markup(o)
    assert "내 워크트리" not in land_m and ">워크트리<" in land_m
    assert "파일 이름" not in land_m and "파일 찾기" not in land_m
    assert "내 워크트리" not in o_m and "워크트리·브랜치 이름" not in o_m and "작성자" not in o_m


# ── ④ 변경 화면 ────────────────────────────────────────────────────────────

def test_team_changes_writes_no_code_seen_and_kicks_no_fetch(world, monkeypatch):
    heads = _team(monkeypatch)["member"]
    path = codeview.url("edge", B, "changes")
    with LiveConsole() as lc:
        code, _h, body = lc.request("GET", path, dict(heads["h"]))
        assert code == 200
        sha = git(world["pair"].mine, "rev-parse", B)
        code, _h, again = lc.request("GET", path + f"?to={sha}&mode=since&from={sha}", dict(heads["h"]))
        assert code == 200
    for html in (body, again):
        m = _markup(html)
        for part in ('class="seg"', "본 것으로", "되돌리기", "data-fetchpoll", "data-lfilt", "원격 보기 바꿔",
                     "/code/seen/", "/o/remote-view/", "data-rangeurl", "본 뒤", "이 브랜치에만", "이 목록 거르기",
                     "지금 받기", 'class="card rband"'):
            assert part not in m, part
    assert _hist() == [] and world["calls"] == [], world["calls"]


def test_personal_changes_does_record(world):
    """위 시험의 거울 — 개인 모드의 같은 GET 은 적는다(엿보기가 실제로 걸려 있다)."""
    with LiveConsole() as lc:
        code, _h, _b = lc.request("GET", codeview.url("edge", B, "changes"), {"X-Watchdog-Token": TOKEN})
    assert code == 200 and "record" in world["calls"] and len(_hist()) == 1


# ── ⑥ 바꾸지 않은 것 ───────────────────────────────────────────────────────

def test_people_perms_unchanged():
    assert sorted(people.PERMS) == PERMS_BEFORE


def test_new_post_paths_need_no_perm():
    """새 POST 는 팀 권한 동작을 요구하지 않는다 — 팀 모드에선 처리 몸이 404 로 닫으므로(`post_perm` 이 빈 값)."""
    for path in NEW_POST:
        assert console.post_perm(path) == "", path


def test_route_goldens_unchanged():
    d = pathlib.Path(__file__).parent / "fixtures"
    for name, want in GOLDEN_SHA256.items():
        assert hashlib.sha256((d / name).read_bytes()).hexdigest() == want, name

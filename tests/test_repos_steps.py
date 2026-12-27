"""저장소 더하기·묶기·끄고 켜기와 프로젝트 기본의 걸음 화면과 길(이슈 #20028) — `repos_steps` 와 콘솔의 아홉 길.

폴더와 GitHub 는 `tests/test_repo_add.py` 의 임시 홈과 맨 저장소다. 무엇이 되는지는 그 시험이 재고, 여기서는 그것이 화면 글과 길로 어떻게
나오는지를 잰다."""
import html as _html
import json
import re
import urllib.parse

import pytest

import config
import console
import helpers
import relayproto
import repo_add
import repo_state
import repos
import repos_page
import repos_steps
import tlsserve
import tracker
import ui
from helpers import LiveConsole
from test_repo_add import GOOD, JOBS, registry, table, w, with_conn  # noqa: F401 — `w` 는 픽스처다

TOKEN = "repos-steps-token"
JSON = {"Accept": "application/json"}
ADDING = ("/repos/find", "/repos/preview", "/repos/add", "/repos/bind", "/repos/enable")


@pytest.fixture
def c(w, monkeypatch):                                          # noqa: F811
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as live:
        yield live


@pytest.fixture
def outside(monkeypatch):
    monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/wd/c/abc")


def raw_post(c, path, fields=None, headers=JSON, token=TOKEN):
    data = urllib.parse.urlencode({**(fields or {}), **({"token": token} if token else {})}).encode()
    return c.request("POST", path, {"Content-Type": "application/x-www-form-urlencoded", **headers}, data)


def post(c, path, fields=None, **kw):
    code, _h, b = raw_post(c, path, fields, **kw)
    return code, json.loads(b)


def step(c, path, fields=None):
    code, d = post(c, path, fields)
    assert code == 200 and d["ok"] is True, d
    return d["step"]


def plain(html):
    """화면에 읽히는 글 — 잠긴 동안·보낸 동안의 글과 아이콘 이름은 뺀다."""
    html = re.sub(r'<span class="(?:rs-wt|rs-lock)".*?</span>(?=</|<)', "", html)
    html = re.sub(r'<span class="msr"[^>]*>\w+</span>', "", html)
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", html)).split())


def fields_of(html, path):
    """그 길로 보내는 첫 폼의 칸들 — 브라우저가 실어 보내는 것과 같다."""
    form = re.search(rf'<form method="post" action="[^"]*{re.escape(path)}".*?</form>', html, re.S).group(0)
    return {k: _html.unescape(v) for k, v in re.findall(r'<input [^>]*?name="(\w+)"[^>]*?value="([^"]*)"', form) if k != "agree"}


def preview(c, **kw):
    return step(c, "/repos/preview", {"kind": "add", "path": "~/git/New", **kw})


def off_row(key="old"):
    with_conn(lambda conn: repos.set_enabled(conn, key, False))


# ── 문 ────────────────────────────────────────────────────────────────

def test_길마다_토큰을_잰다(c, w):                              # noqa: F811
    w.registered()
    was = registry()
    assert set(repos_steps.PATHS) == {*ADDING, "/repos/off", "/repos/disable", "/repos/project", "/repos/default",
                                      "/repos/pc", "/repos/lay", "/repos/lay-stop", "/repos/home", "/repos/move", "/repos/live"}
    for path in repos_steps.PATHS:
        for tok in ("", "nope"):
            code, d = post(c, path, {"key": "old", "kind": "enable", "agree": "1"}, token=tok)
            assert code == 403 and d == {"ok": False, "error": "화면이 오래됐다. 새로 열고 다시 누른다"}, path
            code, h, b = raw_post(c, path, {"key": "old"}, headers={}, token=tok)
            assert code == 403 and h["content-type"].startswith("text/html") and "화면이 오래됐다" in b, path
        assert raw_post(c, path, {"path": "x" * 5000})[0] == 413, path
        assert console.post_max_bytes(path) == 4096
    assert registry() == was


def test_도메인으로_연_주인은_더하고_묶고_끄고_켠다(c, w, outside):     # noqa: F811
    """직접 연 화면과 같은 단추, 같은 걸음, 같은 글이다. 다른 것은 주소의 접두뿐이다."""
    w.registered()
    w.folder()
    w.folder("Team")
    with_conn(lambda conn: repos.add(conn, "team", github="Own/Team", base="main"))
    page = c.get("/repos")[1]
    assert "data-repo-add" in page and "사내" not in page and "사외" not in page
    assert fields_of(page.split('data-key="repo-team"')[1], "/repos/find") == {"token": TOKEN, "bind": "team"}

    html = step(c, "/repos/find")
    assert 'action="/wd/c/abc/repos/preview"' in html and "New 더할 수 있음" in plain(html)
    html = step(c, "/repos/preview", fields_of(html, "/repos/preview"))
    code, d = post(c, "/repos/add", {**fields_of(html, "/repos/add"), "key": "new", "agree": "1"})
    assert code == 200 and d["toast"].startswith("이름-New 를 더했다") and 'data-key="repo-new"' in d["list"]

    html = step(c, "/repos/preview", {"kind": "bind", "key": "team", "path": "~/git/Team"})
    assert post(c, "/repos/bind", {**fields_of(html, "/repos/bind"), "agree": "1"})[1]["toast"] == "이름-Team 을 ~/git/Team 에 묶었다"

    html = step(c, "/repos/off", {"key": "new"})
    assert "폴더, 이슈, 머지 기록. 다시 켤 수 있다" in plain(html) and "사내" not in html
    assert 'action="/wd/c/abc/repos/disable"' in html and 'href="/wd/c/abc/repos#repo-new"' in html
    assert post(c, "/repos/disable", {"key": "new"})[1]["toast"] == "이름-New 를 껐다. 다시 켜려면 행을 누른다"
    assert raw_post(c, "/repos/disable", {"key": "new"}, headers={})[1]["location"] == "/wd/c/abc/repos#repo-new"
    page = c.get("/repos")[1].split('data-key="repo-new"')[1]
    html = step(c, "/repos/preview", fields_of(page, "/repos/preview"))
    assert post(c, "/repos/enable", {**fields_of(html, "/repos/enable"), "agree": "1"})[1]["toast"] == "이름-New 를 다시 켰다"
    assert [(r["key"], r["enabled"]) for r in table("repo")] == [("old", 1), ("team", 1), ("new", 1)]
    assert {r["repo_key"]: r["local_path"] for r in table("executor_repo")}["team"] == str(w.home / "git" / "Team")


TICKET = {relayproto.H_TICKET: "0123456789abcdef" * 2}
GUEST = {relayproto.H_GUEST: "1"}


@pytest.mark.parametrize("who,code", [({}, 200), (TICKET, 404), ({**TICKET, **GUEST}, 404), (GUEST, 404)],
                         ids=["주인", "표", "손님의 표", "표 없는 손님"])
def test_표와_손님은_맞는_토큰을_실어도_저장소_길에_못_닿는다(w, relay_srv, monkeypatch, who, code):     # noqa: F811
    """같은 중계 요청을 주인, 표, 손님으로 보낸다. 화면 길과 `/api/repos/*` 를 함께 잰다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    w.registered()
    off_row()
    with_conn(lambda conn: repos.add(conn, "team", github="Own/Team", base="main"))
    new, team = str(w.folder()), str(w.folder("Team"))
    was = registry()
    base = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": TOKEN, **JSON, **who}

    def send(url, **fields):
        body = urllib.parse.urlencode({"token": TOKEN, **fields}).encode()
        st, _h, b = helpers.relay_request(relay_srv, "POST", url, base, body)
        assert st == code and (code == 200 or b == b""), (url, st, b[:200])
    send("/repos/find")
    for kind, key, path in (("enable", "old", ""), ("bind", "team", team), ("add", "new", new)):
        send("/repos/preview", kind=kind, key=key, path=path)
        seen = repo_add.preview(tracker.connect, kind=kind, key=key, path=path)
        send(f"/repos/{kind}", key=key, path=path, seal=seen["seal"], agree="1")
    rows, folders = registry()
    if code == 200:
        assert [(r["key"], r["enabled"]) for r in rows] == [("old", 1), ("team", 1), ("new", 1)]
        assert {r["repo_key"]: r["local_path"] for r in folders} == {"old": str(w.home / "git" / "Old"), "team": team, "new": new}
    send("/api/repos/add", key="api", github="Own/Api", base="main")
    send("/api/repos/bind", key="team", local_path=new)
    send("/api/repos/disable", key="old")
    send("/api/repos/enable", key="old")
    if code == 200:
        assert [r["key"] for r in table("repo")] == ["old", "team", "new", "api"]
        assert {r["repo_key"]: r["local_path"] for r in table("executor_repo")}["team"] == new
    else:
        assert registry() == was


# ── 폴더 찾기 ─────────────────────────────────────────────────────────

def test_찾은_폴더와_까닭을_보인다(c, w):                       # noqa: F811
    w.registered()
    w.folder()
    w.folder("a<b>", "Own/ab", text=GOOD.format(label="x", base="main") + 'zz = "<i>"\n')
    w.folder("none", text="")
    was = registry()
    html = step(c, "/repos/find")
    text = plain(html)
    assert "저장소 더하기" in text and "등록된 폴더 옆(~/git)에서 찾은 폴더다." in text
    assert "New 더할 수 있음 · Own/New" in text and "none 더할 수 있음 · Own/none" in text      # 선언 없음도 된다(이슈 #20089)
    assert "a<b>" in text and "<b>b" not in html and "a&lt;b&gt;" in html and "<i>" not in html
    assert html.count("data-repo-go") == 3 and "Old" not in text         # 되는 폴더 둘과 경로 칸. 등록된 폴더는 없다
    assert "머지 전에 시험을 돌리려면" in text and "data-repo-back" not in html and "GitHub 에서 받는 중" in html
    assert fields_of(html, "/repos/preview") == {"token": TOKEN, "kind": "add", "path": "~/git/New"}
    assert registry() == was


@pytest.mark.parametrize("path,why", [("", "경로를 적는다"), ("git/New", "~ 나 / 로 시작하는 경로를 적는다"),
                                      ("/etc", "내 홈 폴더 안의 폴더만 더한다"), ('~/<"x">', "그 폴더가 없다")])
def test_적은_경로가_안_되면_까닭이_붙고_적은_글이_남는다(c, path, why):
    html = step(c, "/repos/find", {"path": path})
    assert "등록된 폴더가 없어 찾아볼 자리를 모른다. 경로를 적는다." in plain(html)
    assert why in plain(html[html.index("data-repo-one"):])
    assert fields_of(html, "/repos/find")["path"] == path and "/repos/preview" not in html and '<"x">' not in html


def test_적은_경로가_되면_눌러_확인으로_간다(c, w):             # noqa: F811
    w.folder(where=w.home / "far")
    html = step(c, "/repos/find", {"path": "~/far/.watchdog"})
    sent = fields_of(html[html.index("data-repo-one"):], "/repos/preview")
    assert sent == {"token": TOKEN, "kind": "add", "path": "~/far", "typed": "1"}
    back = fields_of(step(c, "/repos/preview", sent), "/repos/find")
    assert back == {"token": TOKEN, "path": "~/far"}                      # 뒤로 가도 적은 것이 남는다


def test_더할_폴더가_없으면_그렇게_말한다(c, w):                # noqa: F811
    w.registered()
    assert "등록된 폴더 옆(~/git)에는 더할 폴더가 없다. 아래에 경로를 적는다." in plain(step(c, "/repos/find"))


def test_선언이_없다는_안내에서_할_일로_담는다(c, w):             # noqa: F811
    """등록 전이라 저장소가 없다 — 판은 `repo:` 칸 없이 서고 어느 폴더인지 사람이 적는다. 폴더를 묶는 걸음에는 이 안내가 없다."""
    w.registered()
    link = '<a class="rs-btn" href="/repos?for=manifest#new" data-wd-new data-ni-q="for=manifest">PC 에서 할 일로 담기</a>'
    assert link in step(c, "/repos/find") and link not in step(c, "/repos/find", {"bind": "old"})
    html = c.get("/repos?for=manifest")[1]
    form = re.search(r'<form id="new".*?</form>', html, re.S).group(0)
    text = _html.unescape(re.search(r"<textarea[^>]*>(.*?)</textarea>", form, re.S).group(1))
    assert text.startswith("저장소 선언 파일 올리기\n폴더: \n아래를 .watchdog/repo.toml 로") and text.endswith(repos.MIN_MANIFEST.strip())
    assert 'name="repo"' not in form and "안 고름 아직 등록하지 않은 저장소다" in plain(form)
    assert 'href="/repos" data-ni-close' in form and 'value="repos"' in form


def test_안내의_선언은_검증을_지난다():
    assert repos.validate_manifest(repos.MIN_MANIFEST, base="main")[1] == ""
    assert len(repos.MIN_MANIFEST.strip().splitlines()) == 5


# ── 더하기 ────────────────────────────────────────────────────────────

def test_확인_화면은_선언_글자와_남는_일을_보인다(c, w):        # noqa: F811
    w.folder(text=GOOD.format(label="가<나>", base="main") + JOBS.replace("bin/w", "bin/w <x>"))
    html = preview(c)
    text = plain(html)
    for part in ("가<나> 더하기", "더하면 사람 없이 도는 일 3", "머지 게이트", "bin/t --all", "고치는 Claude 세션", "bin/w <x>", "꺼진 채 생긴다",
                 "main 커밋", "의 선언 파일에서 읽었다.", "더한 뒤 남는 일 1", "세션을 못 띄운다", "cd ~/git/New && claude", "GitHub Own/New",
                 "이 PC 의 폴더 ~/git/New", "소속 개인 저장소", "이 PC 에서 사람 없이 돌아도 된다. 앞으로 main 에 머지되는 선언이 바뀌면"
                 " 묻지 않고 따라 바뀌는 것도 안다.", "일 3개"):
        assert part in text, part
    assert "<나>" not in html and "<x>" not in html and "못 닿았다" not in text
    assert text.index("bin/w <x>") < text.index("의 선언 파일에서 읽었다") and html.index("bin/w") < html.index("data-repo-end")
    sent = fields_of(html, "/repos/add")
    assert set(sent) == {"token", "path", "seal", "key"} and sent["key"] == "new" and len(sent["seal"]) == 64
    assert table("repo") == [] and " data-repo-go" in html and "disabled" not in html     # 확인 칸은 열린 채 나간다
    assert re.search(r'<input type="checkbox" name="agree" value="1" required>', html)


def test_남는_일과_도는_일은_판정_그대로다(c, w, monkeypatch):   # noqa: F811
    w.folder()
    real = repo_state.judge

    def judge(key, facts):
        return {**real(key, facts), "auto": [{"what": "ㄱ", "when": "ㄴ", "cmd": "ㄷ"}], "name": "판정 이름", "team": True,
                "fixes": [repo_state._fix("wait", "ㄹ", ["ㅁ", "ㅂ"])]}
    monkeypatch.setattr(repo_state, "judge", judge)
    text = plain(preview(c))
    for part in ("판정 이름 더하기", "사람 없이 도는 일 1 ㄱ ㄴ ㄷ", "남는 일 1 ㄹ ㅁ ㅂ", "팀 저장소"):
        assert part in text, part


def test_더하면_목록과_알림이_오고_판을_연다(c, w):             # noqa: F811
    w.folder()
    sent = fields_of(preview(c), "/repos/add")
    code, d = post(c, "/repos/add", {**sent, "key": "my-new", "agree": "1"})
    assert code == 200 and (d["ok"], d["row"], d["open"]) == (True, "repo-my-new", True) and d["at"] > 0
    assert d["toast"] == "이름-New 를 더했다. 세션을 띄우려면 폴더 신뢰가 남았다"
    assert 'data-key="repo-my-new"' in d["list"] and 'data-repo-check="my-new"' in d["list"] and 'data-key="unpicked"' in d["list"]
    assert [r["key"] for r in table("repo")] == ["my-new"] and table("executor_repo")[0]["manifest_ok"] == 1


def test_믿는_폴더를_더하면_남은_말이_없다(c, w):               # noqa: F811
    w.trust(w.folder())
    html = preview(c)
    assert "남는 일" not in html
    assert post(c, "/repos/add", {**fields_of(html, "/repos/add"), "agree": "1"})[1]["toast"] == "이름-New 를 더했다"


def test_확인_없이는_안_더한다(c, w):                           # noqa: F811
    w.folder()
    code, d = post(c, "/repos/add", fields_of(preview(c), "/repos/add"))
    assert code == 400 and d["ok"] is False and repo_add.AGREE_TEXT in plain(d["step"]) and table("repo") == []


@pytest.mark.parametrize("key,why", [("", repo_add.KEY_TEXT), ("a b", repo_add.KEY_TEXT), ("OLD", "이미 있는 키다: old")])
def test_못_쓰는_키는_칸에_까닭이_붙고_적은_것과_확인이_남는다(c, w, key, why):   # noqa: F811
    w.registered()
    w.folder()
    sent = fields_of(preview(c), "/repos/add")
    code, d = post(c, "/repos/add", {**sent, "key": key, "agree": "1"})
    html = d["step"]
    assert code == 400 and html.count(_html.escape(why)) == 1 and 'aria-invalid="true"' in html
    assert fields_of(html, "/repos/add") == {**sent, "key": key} and 'required checked' in html
    assert len(table("repo")) == 1


def test_본_뒤_선언이_바뀌었으면_새_목록을_다시_묻는다(c, w):    # noqa: F811
    path = w.folder()
    sent = {**fields_of(preview(c), "/repos/add"), "key": "mine"}
    w.put("Own/New", GOOD.format(label="이름-New", base="main").replace("--all", "--other"))
    helpers.git(path, "fetch", "-q", "origin")
    code, d = post(c, "/repos/add", {**sent, "agree": "1"})
    text = plain(d["step"])
    assert code == 409 and "그새 선언이 바뀌었다 아무것도 더하지 않았다." in text and "bin/t --other" in text
    assert " checked" not in d["step"] and table("repo") == []
    now = fields_of(d["step"], "/repos/add")
    assert now["key"] == "mine" and now["seal"] != sent["seal"]
    assert post(c, "/repos/add", {**now, "agree": "1"})[0] == 200


def test_확인_뒤에_폴더가_안_되면_적은_키를_들고_다시_읽는다(c, w):     # noqa: F811
    path = w.folder()
    sent = {**fields_of(preview(c), "/repos/add"), "key": "mine"}
    path.rename(w.home / "git" / "Moved")
    code, d = post(c, "/repos/add", {**sent, "agree": "1"})
    assert code == 400 and "더할 수 없다 그 폴더가 없다" in plain(d["step"]) and "agree" not in d["step"]
    again = fields_of(d["step"], "/repos/preview")
    assert again == {"token": TOKEN, "kind": "add", "path": "~/git/New", "key": "mine"}
    (w.home / "git" / "Moved").rename(path)
    assert fields_of(step(c, "/repos/preview", again), "/repos/add")["key"] == "mine"


def test_미리_보기가_안_되면_까닭과_원문을_보인다(c, w):        # noqa: F811
    w.folder(text=GOOD.format(label="x", base="main") + "timeouts = 3\n")
    html = preview(c)
    assert "New 더하기" in plain(html) and "선언 파일에 모르는 항목 「gate.timeouts」이 있다" in plain(html)
    assert "검사 결과 원문" in html and "/repos/add" not in html
    assert post(c, "/repos/preview", {"kind": "zz"}) == (400, {"ok": False, "error": "모르는 동작: zz"})


def test_원격에_못_닿으면_그렇게_말하고_더해진다(c, w):         # noqa: F811
    w.folder()
    (w.hub / "Own").rename(w.hub / "away")
    html = preview(c)
    assert "GitHub 에 못 닿았다." in plain(html) and "받아 둔 선언으로 본 결과다." in plain(html)
    assert post(c, "/repos/add", {**fields_of(html, "/repos/add"), "agree": "1"})[0] == 200


# ── 폴더 묶기 ─────────────────────────────────────────────────────────

def test_안_묶은_저장소는_폴더를_골라_묶는다(c, w):             # noqa: F811
    w.registered()
    w.folder()
    w.folder("Other")
    with_conn(lambda conn: repos.add(conn, "team", github="Own/New", base="main", label="팀 것"))
    page = c.get("/repos")[1]
    assert fields_of(page.split('data-key="repo-team"')[1], "/repos/find") == {"token": TOKEN, "bind": "team"}
    html = step(c, "/repos/find", {"bind": "team"})
    assert "팀 것 폴더 고르기" in plain(html) and "New 묶을 수 있음 · Own/New" in plain(html) and "Other" not in html
    assert "선언 파일이 없다고" not in html and 'href="/repos#repo-team" data-repo-back' in html
    sent = fields_of(html, "/repos/preview")
    assert sent == {"token": TOKEN, "kind": "bind", "path": "~/git/New", "key": "team"}
    html = step(c, "/repos/preview", sent)
    assert "이름-New 폴더 묶기" in plain(html) and "묶으면 사람 없이 도는 일 2" in plain(html) and "type=\"text\"" not in html
    assert fields_of(html, "/repos/find") == {"token": TOKEN, "bind": "team"}
    code, d = post(c, "/repos/bind", {**fields_of(html, "/repos/bind"), "agree": "1"})
    assert code == 200 and d["open"] is False and d["toast"] == "이름-New 를 ~/git/New 에 묶었다"
    assert {r["repo_key"]: r["local_path"] for r in table("executor_repo")}["team"] == str(w.home / "git" / "New")


def test_사라진_폴더는_옮긴_자리로_다시_묶는다(c, w):           # noqa: F811
    w.registered().rename(w.home / "git" / "Moved")
    page = c.get("/repos")[1]
    assert "옮겼다면 옮긴 폴더를 고른다." in page and "watchdog repo bind" not in page
    html = step(c, "/repos/find", {"bind": "old"})
    assert "Moved 묶을 수 있음" in plain(html)
    html = step(c, "/repos/preview", fields_of(html, "/repos/preview"))
    assert post(c, "/repos/bind", fields_of(html, "/repos/bind"))[0] == 400
    assert post(c, "/repos/bind", {**fields_of(html, "/repos/bind"), "agree": "1"})[0] == 200
    assert table("executor_repo")[0]["local_path"].endswith("/Moved")


def test_꺼진_저장소를_묶을_때는_아직_안_돈다고_말한다(c, w):    # noqa: F811
    w.folder()
    with_conn(lambda conn: repos.add(conn, "team", github="Own/New", base="main"))
    off_row("team")
    row = c.get("/repos")[1].split('data-key="repo-team"')[1]
    assert "이 PC 에 묶은 폴더가 없어 무엇이 돌지 보일 수 없다. 폴더를 고른 뒤에 켤 수 있다." in row and "disabled>다시 켜기<" in row
    assert fields_of(row, "/repos/find")["bind"] == "team"
    html = step(c, "/repos/preview", {"kind": "bind", "key": "team", "path": "~/git/New"})
    assert "꺼져 있어 묶어도 아직 돌지 않는다. 다시 켜면 아래 일이 돈다." in plain(html) and "다시 켜면 사람 없이 도는 일 2" in plain(html)
    d = post(c, "/repos/bind", {**fields_of(html, "/repos/bind"), "agree": "1"})[1]
    assert d["toast"].endswith("묶었다. 다시 켜야 일이 돈다") and table("repo")[0]["enabled"] == 0


def test_모르는_저장소는_말한다(c):
    for path, fields in (("/repos/find", {"bind": "z<z>"}), ("/repos/off", {"key": "z<z>"}), ("/repos/disable", {"key": "z<z>"})):
        assert post(c, path, fields) == (400, {"ok": False, "error": "등록되지 않은 저장소: z<z>"})
        code, _h, b = raw_post(c, path, fields, headers={})
        assert code == 400 and "z&lt;z&gt;" in b and "z<z>" not in b


# ── 끄기와 다시 켜기 ──────────────────────────────────────────────────

FACTS = {"key": "aa", "name": "가", "enabled": True, "team": False, "open": 0, "waiting": 0, "running": 0, "batch": False}


def off_text(**over):
    return plain(repos_steps.off_html("t", {**FACTS, **over}))


def test_끄기_글은_하는_일만_말한다():
    text = off_text()
    assert "새 세션이 안 뜬다. 새 머지 요청을 받지 않는다. 주기 작업과 머지 뒤 작업이 안 돌고, 코드 화면에서 빠진다." in text
    assert "이미 도는 세션과 이미 시작한 작업 폴더, 이슈, 머지 기록. 다시 켤 수 있다" in text and text.endswith("가 끄기")
    for word in ("전체 기본", "팀", "배치", "기다리는", "시험 중", "여기서는"):
        assert word not in text, word
    busy = off_text(open=6, waiting=2, running=1, batch=True, team=True)
    assert "열린 이슈 6건이 여기 걸린다." in busy and "기다리는 2건은 차례가 오면 실패로 끝나고" in busy
    assert "시험 중인 1건은 통과하면 머지까지 간다." in busy and "이미 시작한 작업, 배치 push 세션" in busy and "팀 포털에서 끈다" in busy
    assert "전체 기본" not in busy and "안 고른 이슈" not in busy and "옮겨 간다" not in busy
    assert "agree" not in repos_steps.off_html("t", FACTS) and "agree" not in repos_steps.off_html("t", {**FACTS, "open": 18})   # 동의 단계가 없다(#20179 판 2)
    gone = repos_steps.off_html("t", {**FACTS, "enabled": False, "name": "<i>"})
    assert "이미 꺼져 있다." in gone and "/repos/disable" not in gone and "<i>" not in gone


def test_끄기는_행을_남긴다(c, w):                               # noqa: F811
    """이슈 판정이 전체 기본을 안 따르므로(이슈 #20179 판 2) 첫 저장소를 끌 때도 동의 단계가 없다."""
    w.registered()
    row = c.get("/repos")[1].split('data-key="repo-old"')[1]
    html = step(c, "/repos/off", fields_of(row, "/repos/off"))
    assert 'name="agree"' not in html and "전체 기본" not in plain(html) and "안 고른 이슈" not in plain(html)
    assert table("repo")[0]["enabled"] == 1                                # 여는 것은 쓰지 않는다
    sent = fields_of(html, "/repos/disable")
    code, d = post(c, "/repos/disable", sent)
    assert code == 200 and d["toast"] == "이름-Old 를 껐다. 다시 켜려면 행을 누른다" and d["open"] is False
    assert table("repo")[0]["enabled"] == 0 and len(table("executor_repo")) == 1 and "꺼짐" in d["list"]


def test_켜기는_돌_일을_보이고_확인받는다(c, w):                # noqa: F811
    w.registered()
    off_row()
    row = c.get("/repos")[1].split('data-key="repo-old"')[1]
    html = step(c, "/repos/preview", fields_of(row, "/repos/preview"))
    text = plain(html)
    assert "이름-Old 다시 켜기 켜면 아래 일이 다시 사람 없이 돈다." in text and "켜면 사람 없이 도는 일 2" in text and "bin/t --all" in text
    assert 'href="/repos#repo-old" data-repo-back' in html
    sent = fields_of(html, "/repos/enable")
    assert post(c, "/repos/enable", sent)[0] == 400 and table("repo")[0]["enabled"] == 0
    code, d = post(c, "/repos/enable", {**sent, "agree": "1"})
    assert code == 200 and d["toast"] == "이름-Old 를 다시 켰다" and table("repo")[0]["enabled"] == 1


def test_전체_기본_상자가_안_선다(c, w, monkeypatch):         # noqa: F811
    """안 고른 이슈가 사이트 기본에서 뜨지 않으므로(이슈 #20179 판 2) 첫 저장소를 더하거나 사이트 기본을 다시 켜도 「전체 기본 저장소다」
    상자와 「안 고른 이슈, 배치 세션」 동의가 서지 않는다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    w.folder()
    first = plain(preview(c))
    assert "일 2개가 이 PC 에서 사람 없이 돌아도 된다" in first
    w.registered()
    off_row()
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "old")
    on = plain(step(c, "/repos/preview", {"kind": "enable", "key": "old"}))
    assert "일 2개가 이 PC 에서 사람 없이 돌아도 된다" in on
    for text in (first, on):
        assert "전체 기본" not in text and "안 고른 이슈" not in text and "배치 세션" not in text, text


def test_쓴_뒤_다시_그리지_못하면_저장은_됐다고_말한다(c, w, monkeypatch, capsys):      # noqa: F811
    w.folder()
    sent = fields_of(preview(c), "/repos/add")
    monkeypatch.setattr(repos_steps.page, "content", lambda t: 1 / 0)
    code, d = post(c, "/repos/add", {**sent, "agree": "1"})
    assert code == 500 and d["error"].startswith("저장은 됐다") and len(table("repo")) == 1
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_켤_수_없는_때는_단추가_잠기고_까닭을_말한다(c, w):      # noqa: F811
    path = w.registered()
    off_row()

    def row():
        return c.get("/repos")[1].split('data-key="repo-old"')[1].split('data-key="unpicked"')[0]
    assert "disabled" not in row()
    for sql, why in (("manifest_ok=0", "선언 파일이 깨져 무엇이 돌지 보일 수 없다. 고치고 점검한 뒤에 켤 수 있다."),
                     ("reported_at=''", "아직 점검하지 않아 무엇이 돌지 보일 수 없다. 점검한 뒤에 켤 수 있다.")):
        with_conn(lambda conn, sql=sql: (conn.execute(f"UPDATE executor_repo SET {sql}"), conn.commit()))
        assert why in row() and "disabled>다시 켜기<" in row() and "/repos/preview" not in row() and "/repos/find" not in row()
    path.rename(w.home / "git" / "Moved")
    assert "폴더가 없어 무엇이 돌지 보일 수 없다. 폴더를 고른 뒤에 켤 수 있다." in row() and "/repos/find" in row()


# ── 프로젝트 기본(판 4) ───────────────────────────────────────────────

NONE = "정하지 않음"


@pytest.fixture
def p(w):                                                       # noqa: F811
    """`old` 는 첫 저장소, `two` 는 세션이 뜨는 저장소, `no` 는 폴더 신뢰가 없다. 프로젝트 `pj` 에 저장소를 안 고른 이슈가 하나 있다."""
    paths = [w.registered(), w.registered("two", "Two")]
    w.registered("no", "No")
    w.trust(*paths)

    def make(conn):
        pid, iid = tracker.project_create(conn, "pj", "가나"), tracker.create(conn, "안 고른 이슈", size="S")
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (iid, pid))
        conn.commit()
        return iid
    return with_conn(make)


def set_by_cli(key, **cols):
    def go(conn):
        repos.set_default(conn, "pj", key)
        for k, v in cols.items():
            conn.execute(f"UPDATE project SET {k}=? WHERE key='pj'", (v,))
        conn.commit()
    with_conn(go)


def goes(iid):
    return with_conn(lambda conn: repos.repo_key_for(conn, iid))


def radios(html):
    return [(k, "checked" in rest, "disabled" in rest) for k, rest in re.findall(r'<input type="radio" name="key" value="(\w*)"([^>]*)>', html)]


def test_프로젝트_기본을_정하고_바꾸고_푼다(c, p):
    def panel(html):
        return plain(html[html.index('data-key="unpicked"'):])
    page = c.get("/repos")[1]
    assert "기본 없는 프로젝트 1 가나 기본 없음" in panel(page) and "안 정함 1" in panel(page) and "열린 이슈 1건" in panel(page)  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    assert "전체 기본" not in panel(page)
    html = step(c, "/repos/project", fields_of(page, "/repos/project"))
    assert radios(html) == [("old", False, False), ("two", False, False), ("no", False, True), ("", True, False)]
    text = plain(html)
    assert text.startswith("가나 기본 저장소 이름-Old old ~/git/Old 이름-Two two ~/git/Two 이름-No no 세션 못 띄움 · 폴더 신뢰가 없다")
    assert text.endswith(f"{NONE} {repos_page.NO_BASE_LINE} 이 저장소로 정하기") and "전체 기본" not in text
    assert 'href="/repos#unpicked" data-repo-back' in html and 'data-repo-row="unpicked"' in html and "data-repo-now" in html
    assert goes(p) == ""                                                    # 여는 것은 쓰지 않는다 — 「안 정함」

    sent = {k: v for k, v in fields_of(html, "/repos/default").items() if k != "key"}
    assert sent == {"token": TOKEN, "project": "pj"}
    code, d = post(c, "/repos/default", {**sent, "key": "two"})
    assert code == 200 and (d["ok"], d["row"], d["open"], d["toast"]) == (True, "unpicked", True, "가나 기본을 이름-Two 로 정했다") and d["at"] > 0
    assert goes(p) == "two" and "기본을 정한 프로젝트 1 가나 이름-Two · 이 프로젝트의 기본" in panel(d["list"])
    assert "기본 없는 프로젝트" not in panel(d["list"]) and "열린 이슈 없음" in panel(d["list"])      # 안 고른 이슈 수도 새로 왔다
    assert "프로젝트 1곳의 이슈가 여기로 온다" in d["list"]

    assert post(c, "/repos/default", {**sent, "key": "old"})[1]["toast"] == "가나 기본을 이름-Old 로 정했다" and goes(p) == "old"
    assert radios(step(c, "/repos/project", sent))[0] == ("old", True, False)
    code, d = post(c, "/repos/default", {**sent, "key": ""})
    assert (code, d["toast"]) == (200, f"가나 기본을 풀었다. {repos_page.NO_BASE_LINE}") and "기본을 정한 프로젝트" not in d["list"]
    assert table("project")[0]["default_repo"] == ""


def test_쓴_뒤에만_채운_등록_사전을_버린다(c, p, monkeypatch):
    seen = []
    monkeypatch.setattr(config, "repos_reload", lambda: seen.append(table("project")[0]["default_repo"]))
    step(c, "/repos/project", {"project": "pj"})
    post(c, "/repos/default", {"project": "pj", "key": "no"})
    assert seen == []
    post(c, "/repos/default", {"project": "pj", "key": "two"})
    assert seen == ["two"]


def test_프로젝트_기본의_거절은_아무것도_안_쓴다(c, p):
    was = table("project")
    for fields, code, why in (({"project": "없<b>", "key": "two"}, 400, "없는 프로젝트: 없<b>"), ({"key": "two"}, 400, "없는 프로젝트: "),
                              ({"project": "pj", "key": "z<b>"}, 400, "모르는 저장소다: z<b> — 아무것도 바꾸지 않았다"),
                              ({"project": "pj"}, 400, "저장소를 고르지 않았다. 아무것도 바꾸지 않았다"),
                              ({"project": "pj", "key": "no"}, 409, "이름-No 에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 바꾸지 않았다")):
        got, d = post(c, "/repos/default", fields)
        assert (got, d["ok"], d["error"]) == (code, False, why) and ("step" in d) is (fields.get("project") == "pj"), fields
        assert _html.escape(why) in d.get("step", _html.escape(why)) and "<b>" not in re.sub(r"<b>[^<]*</b>", "", d.get("step", ""))
        got, _h, b = raw_post(c, "/repos/default", fields, headers={})
        assert got == code and _html.escape(why) in b
    assert post(c, "/repos/project", {"project": "zz"}) == (400, {"ok": False, "error": "없는 프로젝트: zz"})
    assert table("project") == was


def test_못_띄우게_된_기본은_그대로_두거나_푼다(c, p):
    """CLI 로 정했거나 정한 뒤에 막힌 값이다 — 화면은 잠근 채 고른 것으로 보이고, 같은 값을 보내면 그대로다."""
    set_by_cli("no")
    was = table("project")
    assert radios(step(c, "/repos/project", {"project": "pj"}))[2:] == [("no", True, True), ("", False, False)]
    code, d = post(c, "/repos/default", {"project": "pj", "key": "no"})
    assert (code, d["ok"], d["toast"]) == (200, True, "") and table("project") == was
    assert post(c, "/repos/default", {"project": "pj", "key": ""})[0] == 200 and goes(p) == ""


def test_끝난_프로젝트는_정해_둔_기본을_풀_수_있다(c, p):
    set_by_cli("two", state="done")
    assert fields_of(c.get("/repos")[1], "/repos/project")["project"] == "pj"
    d = post(c, "/repos/default", {"project": "pj", "key": ""})[1]
    assert d["toast"].startswith("가나 기본을 풀었다.") and goes(p) == "" and "/repos/project" not in d["list"]      # 끝난 것은 기본이 있을 때만 선다


def test_도메인으로_열어도_프로젝트_기본을_정한다(c, p, outside):
    page = c.get("/repos")[1]
    assert 'action="/wd/c/abc/repos/project"' in page
    html = step(c, "/repos/project", {"project": "pj"})
    assert 'action="/wd/c/abc/repos/default"' in html and 'href="/wd/c/abc/repos#unpicked"' in html
    assert post(c, "/repos/default", {"project": "pj", "key": "two"})[0] == 200 and goes(p) == "two"
    assert raw_post(c, "/repos/default", {"project": "pj", "key": ""}, headers={})[1]["location"] == "/wd/c/abc/repos#unpicked"


def test_스크립트가_없어도_프로젝트_기본을_정하고_푼다(c, p):
    page = c.get("/repos")[1]
    code, _h, b = raw_post(c, "/repos/project", fields_of(page, "/repos/project"), headers={})
    assert code == 200 and b.startswith("<!doctype html>") and str(ui.REPOS_JS) not in b and ui.REPOPICK_CSS in b
    assert re.search(r'<button type="submit" class="rk-btn rk-save">.*?이 저장소로 정하기', b) and len(radios(b)) == 4
    for key in ("two", ""):
        code, h, _b = raw_post(c, "/repos/default", {**fields_of(b, "/repos/default"), "key": key}, headers={})
        assert (code, h["location"], goes(p)) == (302, "/repos#unpicked", key)


def test_프로젝트_기본_걸음의_팀_꼬리와_이스케이프():
    evil = "</ul><script>x"
    j = {"key": "aa", "name": evil, "path": evil, "state": "ok", "can_launch": True, "team": True}
    html = repos_steps.project_html(evil, {"key": evil, "name": evil, "default_repo": ""}, [j, {**j, "key": "bb", "name": "나", "team": False}],
                                    err=evil)
    assert "<script" not in html and html.count("</ul>") == 1 and html.count(" · 팀 저장소") == 1 and html.count("팀") == 1
    none = plain(repos_steps.project_html("t", {"key": "p", "name": "가", "default_repo": "aa"}, [j]))
    assert none.endswith(f"{NONE} {repos_page.NO_BASE_LINE} 이 저장소로 정하기") and "전체 기본" not in none and "세션 못 띄움" not in none


# ── 스크립트 없이 ─────────────────────────────────────────────────────

def test_스크립트가_없으면_걸음마다_온전한_쪽이다(c, w):         # noqa: F811
    w.registered()
    w.folder()

    def walk(path, fields):
        code, h, b = raw_post(c, path, fields, headers={})
        assert h["content-type"].startswith("text/html") and b.startswith("<!doctype html>") and "data-repo-step" in b
        assert str(ui.REPOS_JS) not in b and "<title>" in b
        return code, b
    page = c.get("/repos")[1]
    code, b = walk("/repos/find", fields_of(page, "/repos/find"))
    assert code == 200
    code, b = walk("/repos/preview", fields_of(b, "/repos/preview"))
    sent = fields_of(b, "/repos/add")
    assert code == 200 and walk("/repos/add", sent)[0] == 400
    assert walk("/repos/add", {**sent, "seal": "x", "agree": "1"})[0] == 409
    code, h, _b = raw_post(c, "/repos/add", {**sent, "agree": "1"}, headers={})
    assert (code, h["location"]) == (302, "/repos#repo-new")
    assert walk("/repos/off", {"key": "new"})[0] == 200
    code, h, _b = raw_post(c, "/repos/disable", {"key": "new"}, headers={})
    assert (code, h["location"]) == (302, "/repos#repo-new") and table("repo")[1]["enabled"] == 0


def test_오류도_그_걸음이_읽을_수_있는_꼴이다(c, monkeypatch, capsys):
    def boom(*a, **kw):
        raise RuntimeError("비밀")
    monkeypatch.setattr(repo_add, "find", boom)
    code, d = post(c, "/repos/find")
    assert code == 500 and d == {"ok": False, "error": "관제소 오류로 하지 못했다(RuntimeError). 다시 누른다"}
    code, _h, b = raw_post(c, "/repos/find", headers={})
    assert code == 500 and "관제소 오류로 하지 못했다" in b and "비밀" not in b
    capsys.readouterr()


def test_걸음은_읽기만_한다(c, w):                              # noqa: F811
    """찾기·미리 보기·끄기 확인·프로젝트 기본 고르기는 쓰지 않는다 — 연결이 잠겨 있어 쓰려 하면 던진다."""
    w.registered()
    w.folder()
    off_row()
    with_conn(lambda conn: tracker.project_create(conn, "pj", "가나"))
    was = registry(), table("project")
    step(c, "/repos/find", {"path": "~/git/New"})
    preview(c)
    step(c, "/repos/preview", {"kind": "enable", "key": "old"})
    step(c, "/repos/off", {"key": "old"})
    step(c, "/repos/project", {"project": "pj"})
    assert (registry(), table("project")) == was
    seen = []
    repos_steps._read(lambda conn: seen.append(conn.execute("PRAGMA query_only").fetchone()[0]))
    assert seen == [1]

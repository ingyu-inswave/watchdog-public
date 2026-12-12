"""저장소 점검 — `repos.check_now`, `POST /repos/check`, 머지 큐 줄 판에서 이어지는 길(이슈 #20028 판 1 작업 3).

받기와 재기는 임시 폴더의 진짜 git(맨 저장소 origin 과 복제본)으로 잰다. 화면 스크립트는 `tests/test_repos_js.py` 가 잰다."""
import json
import os
import stat
import subprocess
import threading
import time
import types
import urllib.parse

import pytest

import config
import console
import fetchstate
import helpers
import repos
import repos_page
import tlsserve
import tracker
from helpers import LiveConsole

TOKEN = "repos-check-token"
GOOD = 'schema = 1\n[repo]\nlabel = "{}"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
BAD = GOOD + "timeouts = 3\n"
JSON = {"Accept": "application/json"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def declare(repo, text):
    """선언을 바꿔 origin 에 올린다 — GitHub 에서 머지된 것과 같다."""
    (repo / ".watchdog").mkdir(exist_ok=True)
    (repo / ".watchdog" / "repo.toml").write_text(text, encoding="utf-8")
    helpers.git(repo, "add", "--", ".watchdog/repo.toml")
    helpers.git(repo, "commit", "-q", "-m", "선언")
    helpers.git(repo, "push", "-q", "origin", "HEAD:main")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """등록된 저장소 `aa`(복제본 `mine` 에 묶임)와 원격을 바꾸는 손 `mate`. 앞 점검은 1월 2일이다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setenv("HOME", str(tmp_path))
    pair = helpers.remote_pair(tmp_path, base="main")
    declare(pair.mate, GOOD.format("처음"))
    helpers.git(pair.mine, "fetch", "-q", "origin")
    (tmp_path / ".claude.json").write_text(json.dumps(
        {"projects": {str(pair.mine): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    conn = tracker.connect()
    repos.add(conn, "aa", github="own/aa", base="main")
    repos.bind(conn, "aa", "local", str(pair.mine))
    repos.probe(conn, "aa")
    conn.execute("UPDATE executor_repo SET reported_at='2026-01-02T10:35:00'")
    conn.commit()
    yield types.SimpleNamespace(conn=conn, pair=pair, tmp=tmp_path)
    conn.close()


def row(w, key="aa"):
    return dict(w.conn.execute("SELECT * FROM executor_repo WHERE repo_key=?", (key,)).fetchone())


def fresh(w):
    """이번에 잰 값이 적혔나."""
    return row(w)["reported_at"] > "2026-01-02T10:35:00"


def cut(w):
    """원격이 안 닿는다 — 받아 둔 것은 지난 시각의 것이다."""
    head = w.pair.mine / ".git" / "FETCH_HEAD"
    old = time.mktime((2026, 1, 2, 9, 10, 0, 0, 0, -1))
    os.utime(head, (old, old))
    w.pair.origin.rename(w.tmp / "gone.git")


# ── check_now ─────────────────────────────────────────────────────────

def test_원격에서_바뀐_선언이_점검에_나온다(world):
    declare(world.pair.mate, BAD.format("둘째"))
    assert repos.handle_api("check", {"key": "aa"})[1]["manifest_ok"] == 1          # CLI 길은 받지 않는다 — 옛 선언
    assert fetchstate.state("aa")["fetch_no"] == 0
    code, got = repos.check_now("aa")
    assert code == 200 and (got["fetched"], got["recorded"], got["manifest_ok"]) == (True, True, 0)
    assert "timeouts" in row(world)["manifest_error"] and fetchstate.state("aa")["state"] == "ok"
    declare(world.pair.mate, GOOD.format("셋째"))                                   # 깨진 저장소도 받아서 푼다
    assert repos.check_now("aa")[1]["manifest_ok"] == 1 and "셋째" in row(world)["manifest_text"]


def test_받기가_재기보다_먼저다(world, monkeypatch):
    calls = []
    real = repos.handle_api
    monkeypatch.setattr(repos, "handle_api", lambda a, f, **kw: calls.append((a, f)) or real(a, f, **kw))
    repos.check_now("aa", runner=lambda path, *args: calls.append((path, args)) or (0, ""))
    assert calls == [(str(world.pair.mine), ("fetch", "-q", "origin")), ("check", {"key": "aa"})]


@pytest.mark.parametrize("fail", [
    lambda *a: (128, "fatal: unable to access"),
    lambda *a: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 20)),
    lambda *a: (_ for _ in ()).throw(OSError("git 없음")),
])
def test_못_받아도_잰다(world, fail):
    code, got = repos.check_now("aa", runner=fail)
    assert code == 200 and (got["fetched"], got["recorded"], got["manifest_ok"]) == (False, True, 1) and fresh(world)


def test_꺼진_저장소도_받고_잰다(world):
    repos.set_enabled(world.conn, "aa", False)
    config.repos_reload()
    declare(world.pair.mate, GOOD.format("꺼진 뒤"))
    code, got = repos.check_now("aa")
    assert code == 200 and got["fetched"] is True and "꺼진 뒤" in row(world)["manifest_text"]


def test_덮기_오류_저장소도_점검한다(world, monkeypatch):
    monkeypatch.setattr(config, "_repo_overrides", lambda key: {"gate": {"cmd": ["x"]}})
    config.repos_reload()
    assert config.merge_repo("aa") is None                                          # 명세가 없다
    assert repos.check_now("aa")[1]["fetched"] is True and fresh(world)


def test_폴더가_없거나_안_묶였으면_받지_않는다(world):
    def never(*a):
        raise AssertionError("받았다")
    repos.bind(world.conn, "aa", "local", str(world.tmp / "none"))
    code, got = repos.check_now("aa", runner=never)
    assert code == 200 and (got["fetched"], got["recorded"]) == (None, True) and "경로가 없다" in row(world)["manifest_error"]
    repos.add(world.conn, "bb", github="own/bb", base="main")
    code, got = repos.check_now("bb", runner=never)
    assert code == 200 and (got["fetched"], got["recorded"]) == (None, True)


def test_모르는_키는_400(world):
    assert repos.check_now("zz")[0] == 400 and repos.check_now("")[0] == 400


def test_적지_못하면_그렇게_말한다(world, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(repos, "store_probe", boom)
    code, got = repos.check_now("aa")
    assert code == 200 and got["recorded"] is False and got["reported_at"] == "2026-01-02T10:35:00"


def test_점검_뒤에_채운_사전을_다시_짓는다(world):
    config.repos_reload()
    assert config.merge_repo("aa")["label"] == "처음"
    declare(world.pair.mate, GOOD.format("새 이름"))
    repos.check_now("aa")
    assert config.merge_repo("aa")["label"] == "새 이름"
    assert world.conn.execute("SELECT COUNT(*) FROM work WHERE kind='repo_probe'").fetchone()[0] == 1


# ── 요청을 붙들지 않는다 ──────────────────────────────────────────────

def test_끝나지_않는_받기는_시한에_묶음째_끝낸다(world, monkeypatch):
    """git 이 ssh 를 띄운 채 안 끝난다 — ssh 까지 끝내고 나머지를 잰다. 비밀번호를 물을 길(터미널)도 없다."""
    note = world.tmp / "ssh.txt"
    ssh = world.tmp / "ssh"
    ssh.write_text(f'#!/bin/sh\necho "$$ $GIT_TERMINAL_PROMPT $SSH_ASKPASS_REQUIRE [$SSH_ASKPASS]" > {note}\n'
                   f'(: < /dev/tty) 2>/dev/null && echo tty >> {note}\nexec sleep 60\n')
    ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("GIT_SSH", str(ssh))
    monkeypatch.setenv("SSH_ASKPASS", "/bin/true")
    monkeypatch.setattr(repos, "CHECK_FETCH_SEC", 1)
    helpers.git(world.pair.mine, "remote", "set-url", "origin", "git@nowhere.invalid:own/aa.git")
    t = time.monotonic()
    code, got = repos.check_now("aa")
    assert time.monotonic() - t < 6
    assert code == 200 and (got["fetched"], got["recorded"]) == (False, True)
    pid, rest = note.read_text().split(" ", 1)
    assert rest.strip() == "0 never []"                                             # 둘째 줄 `tty` 가 있으면 물을 길이 열린 것이다
    for _ in range(100):                                                            # 끝낸 것이 걷힐 때까지
        if not os.path.exists(f"/proc/{pid}") or " Z " in open(f"/proc/{pid}/stat").read():
            break
        time.sleep(0.02)
    else:
        raise AssertionError("ssh 가 남았다")


def test_다른_받기가_쥐고_있으면_시한만큼만_기다린다(world, monkeypatch):
    monkeypatch.setattr(repos, "CHECK_FETCH_SEC", 0.3)
    inside, go = threading.Event(), threading.Event()

    def slow(path, *args):
        inside.set()
        go.wait(20)
        return 0, ""
    th = threading.Thread(target=fetchstate.fetch, args=("aa", str(world.pair.mine), slow))
    th.start()
    try:
        assert inside.wait(5)
        t = time.monotonic()
        code, got = repos.check_now("aa")
        assert time.monotonic() - t < 5 and code == 200 and got["fetched"] is False and fresh(world)
        assert fetchstate.state("aa")["state"] == "run"                             # 도는 받기는 그대로 둔다
        assert fetchstate.miss("aa")[0]
    finally:
        go.set()
        th.join(10)
    assert fetchstate.miss("aa") == ("", "") and fetchstate.state("aa")["fetch_no"] == 1


def test_기다리는_사이_받았으면_다시_받지_않는다(world):
    inside, n = threading.Event(), []

    def slow(path, *args):
        n.append(1)
        inside.set()
        time.sleep(0.5)
        return 0, ""
    th = threading.Thread(target=fetchstate.fetch, args=("aa", str(world.pair.mine), slow))
    th.start()
    assert inside.wait(5)
    assert repos.check_now("aa", runner=slow)[1]["fetched"] is True
    th.join(10)
    assert len(n) == 1
    fetchstate.fetch("aa", str(world.pair.mine), slow)                              # `wait` 없는 길은 늘 받는다
    assert len(n) == 2


def test_못_받은_기록은_처음_실패와_그때_든_것을_쥔다(world, monkeypatch):
    path = str(world.pair.mine)
    cut(world)
    repos.check_now("aa")
    miss_at, held_at = fetchstate.miss("aa")
    assert held_at == "2026-01-02T09:10:00" and miss_at <= row(world)["reported_at"]
    assert fetchstate.last_ok_at("aa", path) == ""                                  # 실패가 비운 FETCH_HEAD 는 받은 시각이 아니다
    monkeypatch.setattr(fetchstate, "_now", lambda: fetchstate.datetime.datetime(2030, 1, 1))
    repos.check_now("aa")
    assert fetchstate.miss("aa") == (miss_at, held_at)                              # 되풀이한 실패가 덮지 않는다
    (world.pair.mine / ".git" / "FETCH_HEAD").write_text("사람이 터미널에서 받았다\n")
    later = time.time() + 60
    os.utime(world.pair.mine / ".git" / "FETCH_HEAD", (later, later))
    assert fetchstate.miss("aa") == ("", "")


def test_콘솔_밖에서_받은_뒤_다시_실패하면_그_받은_때를_쥔다(world, monkeypatch):
    """콘솔 실패, 사람이 터미널에서 성공, 콘솔 실패 — 들고 있는 것은 사람이 받은 것이다."""
    head, day = world.pair.mine / ".git" / "FETCH_HEAD", fetchstate.datetime.datetime

    def wrote(text, hour):
        head.write_text(text)
        os.utime(head, (day(2026, 1, 2, hour).timestamp(),) * 2)

    def fail(hour):
        monkeypatch.setattr(fetchstate, "_now", lambda: day(2026, 1, 2, hour))
        fetchstate.fetch("aa", str(world.pair.mine), lambda *a: wrote("", hour) or (1, "끊김"))   # 진짜 git 도 실패하면 비운다
    wrote("받았다\n", 9)
    fail(10)
    assert fetchstate.miss("aa") == ("2026-01-02T10:00:00", "2026-01-02T09:00:00")
    wrote("사람이 받았다\n", 11)
    fail(12)
    fail(13)
    assert fetchstate.miss("aa") == ("2026-01-02T12:00:00", "2026-01-02T11:00:00")


def test_채워진_채_남은_FETCH_HEAD_와_받은_차례(world, monkeypatch):
    """ref 잠금에 막힌 받기는 `FETCH_HEAD` 를 채운 채 실패한다 — 콘솔의 실패를 밖에서 받은 것으로 읽지 않는다. 들고 있는 것은 콘솔이
    받은 것과 밖에서 받은 것 가운데 새것이다."""
    head, day = world.pair.mine / ".git" / "FETCH_HEAD", fetchstate.datetime.datetime

    def wrote(hour, minute=0):
        head.write_text("받았다\n")
        os.utime(head, (day(2026, 1, 2, hour, minute).timestamp(),) * 2)

    def run(hour, rc):
        """콘솔 받기 — 시각은 `hour` 시, `FETCH_HEAD` 는 그 1분 뒤에 채워진다(실패 시각보다 새것으로 읽히는 나쁜 경우)."""
        monkeypatch.setattr(fetchstate, "_now", lambda: day(2026, 1, 2, hour))
        fetchstate.fetch("aa", str(world.pair.mine), lambda *a: wrote(hour, 1) or (rc, "잠김"))
    run(9, 0)
    wrote(10)                                        # 밖에서 받았다(콘솔이 받은 뒤)
    for hour in (11, 12, 13):
        run(hour, 1)
        assert fetchstate.miss("aa") == ("2026-01-02T11:00:00", "2026-01-02T10:00:00")
    wrote(14)
    assert fetchstate.miss("aa") == ("", "")
    run(15, 0)
    wrote(8)                                         # 파일 시각이 콘솔이 받은 때보다 옛것이다
    run(16, 1)
    assert fetchstate.miss("aa") == ("2026-01-02T16:00:00", "2026-01-02T15:00:00")


def test_화면의_점검과_CLI_의_점검은_시킨_곳이_다르게_남는다(world):
    repos.handle_api("check", {"key": "aa"})
    repos.check_now("aa")
    got = [r["requested_by"] for r in world.conn.execute("SELECT requested_by FROM work WHERE kind='repo_probe' ORDER BY id")]
    assert got == ["cli:repo", "web:repos"]


# ── POST /repos/check ─────────────────────────────────────────────────

def post(c, fields, headers=None, token=TOKEN):
    data = urllib.parse.urlencode({**fields, **({"token": token} if token else {})}).encode()
    code, h, b = c.request("POST", "/repos/check", {**FORM, **(headers or {})}, data)
    return code, h, b


def test_스크립트에는_다시_그린_본문을_준다(world):
    declare(world.pair.mate, GOOD.format("새 <이름>"))
    with LiveConsole() as c:
        code, h, b = post(c, {"key": "aa"}, JSON)
    d = json.loads(b)
    assert code == 200 and h["content-type"].startswith("application/json") and h["cache-control"] == "no-store"
    assert (d["ok"], d["key"], d["net"], d["toast"]) == (True, "aa", True, "새 <이름> 점검했다") and d["at"] > 0
    assert 'data-repos' in d["list"] and 'data-key="repo-aa"' in d["list"] and 'data-key="unpicked"' in d["list"]
    assert "새 &lt;이름&gt;" in d["list"] and "<이름>" not in d["list"] and "못 닿았다" not in d["list"]


def test_못_닿으면_언제_받아_둔_것인지_말한다(world):
    cut(world)
    with LiveConsole() as c:
        d = json.loads(post(c, {"key": "aa"}, JSON)[2])
        page = c.get("/repos")[1]
    text = "GitHub 에 못 닿았다. 01-02 09:10 에 받아 둔 선언으로 본 결과다."
    assert d["ok"] is True and d["net"] is False and "받아 둔 선언으로 봤다" in d["toast"]
    for html in (d["list"], page):
        assert f'<p class="rs-note rs-net">{text}</p>' in html and f'<p class="rs-note">{text}</p>' in html


def test_점검_뒤에_난_실패는_그_결과와_상관없다(world):
    fetchstate.fetch("aa", str(world.pair.mine), lambda *a: (1, "끊김"))              # 점검은 1월, 실패는 지금
    assert "못 닿았다" not in repos_page.render_page("t")


def test_적지_못했으면_ok_가_거짓이다(world, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(repos, "store_probe", boom)
    with LiveConsole() as c:
        code, _h, b = post(c, {"key": "aa"}, JSON)
    d = json.loads(b)
    assert code == 200 and d["ok"] is False and d["toast"] == "처음 점검하지 못했다"


def test_스크립트가_없으면_그_저장소의_판으로_돌려보낸다(world):
    with LiveConsole() as c:
        code, h, _b = post(c, {"key": "aa"})
    assert code == 302 and h["location"] == "/repos#repo-aa" and fresh(world)


def test_토큰과_키를_검사한다(world, monkeypatch):
    with LiveConsole() as c:
        for tok in ("", "nope"):
            code, _h, b = post(c, {"key": "aa"}, JSON, token=tok)
            assert code == 403 and json.loads(b)["ok"] is False
            assert post(c, {"key": "aa"}, token=tok)[0] == 403
        assert not fresh(world) and fetchstate.state("aa")["fetch_no"] == 0
        code, _h, b = post(c, {"key": "z<b>"}, JSON)
        assert code == 400 and json.loads(b)["toast"].startswith("점검하지 못했다")
        code, _h, b = post(c, {"key": "z<b>"})
        assert code == 400 and "z&lt;b&gt;" in b and "z<b>" not in b

        def boom(*a, **kw):
            raise RuntimeError("x")
        monkeypatch.setattr(repos_page, "content", boom)
        code, _h, b = post(c, {"key": "aa"}, JSON)
        assert code == 500 and json.loads(b) == {"ok": False, "error": "점검하지 못했다: RuntimeError", "toast": "점검하지 못했다"}


def test_사외_요청도_받는다(world, monkeypatch):
    monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/wd/c/abc")
    with LiveConsole() as c:
        code, h, _b = post(c, {"key": "aa"})
        assert code == 302 and h["location"] == "/wd/c/abc/repos#repo-aa"
        d = json.loads(post(c, {"key": "aa"}, JSON)[2])
    assert d["ok"] is True and 'action="/wd/c/abc/repos/check"' in d["list"]


# ── 머지 큐에서 이어진다 ──────────────────────────────────────────────

def test_머지_큐_줄_판_끝에_저장소_정보와_머지_큐_설정이_선다():
    with LiveConsole() as c:
        _st, html = c.get("/merge")
    key = next(iter(config.MERGE_REPOS))
    link = f'<a class="mq-repo" href="/repos#repo-{key}">저장소 정보'
    at = html.index(link)
    body = html[html.rindex("<template", 0, at):html.index("</template>", at)]
    mset = f'<a class="mq-repo" href="/settings#merge-{key}">머지 큐 설정'
    # 저장소 정보 바로 뒤에 같은 꼴로 「머지 큐 설정」이 서고 판은 거기서 끝난다(#20168 판단 17)
    rest = body.split(link)[1].split("</a>", 1)[1]
    assert body.index("mq-status") < body.index(link) and rest.startswith(mset)
    assert rest.split("</a>", 1)[1].replace("</div>", "").strip() == ""
    assert "meta links" not in body.split("mq-status")[1]      # Enter 가 집는 메타 줄이 아니다

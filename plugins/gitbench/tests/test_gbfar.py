"""작업자 PC 의 저장소를 Git 작업대로 읽는다(이슈 #20676 판 5) — 답이 그 PC 에서 바로 부른 것과 바이트까지 같나, 두 PC 의 같은 자리가 섞이지 않나,
못 읽은 것이 빈 이력이 되지 않나, 목록이 PC 를 기다리지 않나. 쓰기는 `test_gbfar_write.py` 다.

창구의 서버는 진짜 프로세스이고 다리만 소켓의 링크로 갈음한다."""
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.parse

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path[:0] = [_WD, _HERE, _PLUGIN, os.path.join(_WD, "tests")]

import farside  # noqa: E402
import gbfar  # noqa: E402
import gblock  # noqa: E402
import gbpage  # noqa: E402
import gbrepos  # noqa: E402
import gbstore  # noqa: E402
import mirror  # noqa: E402
import pcmark  # noqa: E402
import wtread  # noqa: E402
from gbfixture import _isolated_gbstore, api_get, api_post  # noqa: E402,F401

CLEAN = {**{k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "GIT_", "PYTEST_"))},
         "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
SERVER = "import sys; sys.path.insert(0, {wd!r})\nimport farside\nprint(farside.keep() or '놓았다', flush=True)\nsys.stdin.read()\n"
DIRECT = ("import json, sys; sys.path[:0] = [{wd!r}, {pl!r}]\nimport gbpage\nfor path, q in json.load(sys.stdin):\n"
          "    code, text, _ = gbpage.api_get(path, q)\n    print(json.dumps([code, text]))\n")


def g(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=CLEAN, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(repo, name, text, msg):
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")
    g(repo, "add", name)
    g(repo, "commit", "-qm", msg)
    return g(repo, "rev-parse", "HEAD")


def repo_at(path, mark):
    """원격이 있고 브랜치 둘과 꼬리표와 안 커밋한 파일이 있는 저장소."""
    path.mkdir(parents=True)
    g(path, "init", "-qb", "main")
    commit(path, "글/하나.txt", f"{mark}\n", f"{mark} 첫 커밋")
    g(path, "clone", "-q", "--bare", ".", str(path) + ".git")
    g(path, "remote", "add", "origin", str(path) + ".git")
    g(path, "fetch", "-q", "origin")
    g(path, "branch", "-q", "--set-upstream-to=origin/main", "main")
    g(path, "tag", "v1")
    g(path, "switch", "-qc", "feat")
    commit(path, "글/하나.txt", f"{mark}\n둘\n", f"{mark} 갈래 커밋")
    g(path, "switch", "-q", "main")
    commit(path, "b.txt", "b\n", f"{mark} 둘째 커밋")
    (path / "b.txt").write_text("b\n안 커밋함\n")
    return path


class Pc:
    """작업자 PC 하나 — 제 홈과 상태 뿌리와 창구. 등록 저장소는 `~/edge` 라 어느 PC 에서나 글자가 같다."""

    def __init__(self, hub, name, plugins="gitbench"):
        self.top, self.name, self.p = hub / name, name, None
        self.edge = repo_at(self.top / "edge", name)
        self.solo = repo_at(self.top / "work" / "solo", name + " solo")
        state = self.top / "s"
        state.mkdir(mode=0o700)
        (state / "site.toml").write_text('[plugins.gitbench]\nroots = ["~/work"]\n')
        self.env = {**CLEAN, "HOME": str(self.top), "WATCHDOG_HOME": str(state), "WATCHDOG_SITE": str(state / "site.toml"),
                    "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": plugins}
        self.register("edge")
        os.makedirs(hub / "run/far", mode=0o700, exist_ok=True)
        os.symlink(state / "run/far.sock", hub / f"run/far/{name}.sock")
        os.makedirs(hub / "mirror" / name)
        (hub / "mirror" / name / "trees.json").write_text(json.dumps({"at": 1, "repos": {"edge": {"tips": "x", "trees": [
            {"path": str(self.edge), "branch": "main", "head": "", "main": True, "ts": 1}]}}}))
        self.start()

    def register(self, *keys):
        """작은 사본을 갈아 끼운다."""
        db = self.top / "s" / "new.db"
        db.unlink(missing_ok=True)
        with sqlite3.connect(db) as conn:
            conn.executescript("CREATE TABLE repo(key TEXT, label TEXT, github TEXT, base TEXT, enabled INTEGER);"
                               "CREATE TABLE executor_repo(executor_id TEXT, repo_key TEXT, local_path TEXT, manifest_ok INTEGER, manifest_text TEXT,"
                               " manifest_error TEXT);")
            for k in keys:
                conn.execute("INSERT INTO repo VALUES (?, '', '', 'main', 1)", (k,))
                conn.execute("INSERT INTO executor_repo VALUES ('local', ?, ?, 0, '', '선언 파일이 없다: x')", (k, "~/" + k))
        conn.close()
        os.replace(db, self.top / "s" / "tracker.db")

    def start(self):
        self.p = subprocess.Popen([sys.executable, "-c", SERVER.format(wd=_WD)], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert self.p.stdout.readline() == "놓았다\n"

    def stop(self):
        if self.p:
            (server,) = subprocess.run(["pgrep", "-P", str(self.p.pid)], capture_output=True, text=True).stdout.split()
            os.kill(int(server), signal.SIGKILL)
            self.p.kill()
            self.p.wait()
            self.p.stdin.close()
            self.p.stdout.close()
            self.p = None

    def direct(self, *asks):
        """그 PC 에서 바로 부른 `api_get` 의 `[(코드, 글)]`."""
        p = subprocess.run([sys.executable, "-c", DIRECT.format(wd=_WD, pl=_PLUGIN)], env=self.env, input=json.dumps(asks), capture_output=True,
                           text=True, check=True)
        return [tuple(json.loads(x)) for x in p.stdout.splitlines()]


@pytest.fixture
def hub(short_dir, monkeypatch):
    """작업자가 없는 관제소. 등록 저장소 `edge` 는 작업자의 것과 이름이 같다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    monkeypatch.setenv(mirror.ROOT_ENV, str(short_dir / "mirror"))
    monkeypatch.setattr(pcmark, "lost_text", lambda pc: "")
    here = repo_at(short_dir / "hub" / "edge", "hub")
    monkeypatch.setattr(gbrepos, "configured", lambda: ({"edge": {"path": str(here), "base": "main"}}, []))
    monkeypatch.setattr(gbfar, "_seen", {})
    for memo in (wtread._behind, wtread._lists):
        memo.clear()
    pcs = []

    def add(name, **how):
        pcs.append(Pc(short_dir, name, **how))
        return pcs[-1]
    add.top = short_dir
    yield add
    for pc in pcs:
        pc.stop()


def rows():
    code, got = api_get("/gitbench/api/repos")
    assert code == 200
    return got


def settled(pc="w1"):
    """그 PC 의 목록을 다 잰 뒤의 행들."""
    until = time.monotonic() + 30
    while time.monotonic() < until:
        got = [r for r in rows() if r.get("pc") == pc]
        if not any(r["wait"] for r in got):
            return got
        time.sleep(0.05)
    raise AssertionError("목록을 못 쟀다")


def url(key, rest):
    return f"/gitbench/api/{urllib.parse.quote(key, safe='')}/{rest}"


def test_every_read_is_the_answer_of_that_pc_to_the_byte(hub):
    w = hub("w1")
    main, feat, first = (g(w.edge, "rev-parse", x) for x in ("main", "feat", "v1"))
    tip = g(w.solo, "rev-parse", "feat")
    asks = [("r:edge", rest, q) for rest, q in [
        ("refs", {}), ("log", {}), ("log", {"ref": ["refs/heads/feat"], "not": ["refs/heads/main"], "n": ["5"], "skip": ["0"]}),
        ("log", {"q": ["둘째"], "author": ["t"]}), ("log", {"n": ["많이"]}), ("log", {"ref": ["--all"]}), ("log", {"ref": ["refs/pc/x"]}),
        ("commit/" + feat, {}), ("commit/" + first, {}), ("commit/HEAD", {}), ("commit/" + "0" * 40, {}),
        ("diff/" + feat, {"path": ["글/하나.txt"]}), ("diff/" + feat, {"path": ["../x"]}), ("diff/" + main, {}),
        ("push-preview", {"branch": ["refs/heads/main"]}), ("push-preview", {}), ("merge-preview", {"from": ["refs/heads/feat"]}),
        ("merge-preview", {"from": ["feat"]}), ("pull-preview", {}), ("update-preview", {}),
        ("delete-preview", {"branch": ["refs/heads/feat"]}), ("restore-preview", {"name": ["x"], "sha": [feat]})]]
    asks += [("w:solo", rest, q) for rest, q in [
        ("refs", {}), ("delete-preview", {"branch": ["refs/heads/feat"]}), ("restore-preview", {"name": ["gone"], "sha": [tip]}), ("pull-preview", {})]]
    asks += [("w:none", "refs", {})]
    want = w.direct(*[(url(k, rest), q) for k, rest, q in asks])
    for (key, rest, q), said in zip(asks, want, strict=True):
        code, text, ctype = gbpage.api_get(url(key + "@w1", rest), q)
        assert (code, text) == said, (key, rest, q)
        assert ctype == gbpage.JSON
    codes = [code for code, _text in want]
    assert codes.count(200) > 12 and {400, 403, 404} <= {*codes}, codes


def test_one_question_for_each_read(hub, monkeypatch):
    hub("w1")
    asked, real = [], farside.ask
    monkeypatch.setattr(farside, "ask", lambda pc, do, a, **k: asked.append((pc, do, a["act"])) or real(pc, do, a, **k))
    for act in ("refs", "log", "pull-preview", "update-preview"):
        assert api_get(url("r:edge@w1", act))[0] == 200
    assert asked == [("w1", "bench", a) for a in ("refs", "log", "pull-preview", "update-preview")]


def test_a_big_diff_keeps_the_cap_of_today(hub):
    w = hub("w1")
    sha = commit(w.edge, "big.txt", "가나다라\n" * 200_000, "큰 것")
    path = url("r:edge", "diff/" + sha), {"path": ["big.txt"]}
    [(code, text)] = w.direct(path)
    got = gbpage.api_get(url("r:edge@w1", "diff/" + sha), {"path": ["big.txt"]})
    assert got[:2] == (code, text) and json.loads(text)["truncated"] is True and len(text.encode()) > 400_000


def test_the_same_path_on_two_pcs_is_two_repositories(hub):
    hub("w1"), hub("w2")
    subjects = {key: api_get(url(key, "log"))[1][0]["subject"] for key in ("r:edge", "r:edge@w1", "r:edge@w2")}
    assert subjects == {"r:edge": "hub 둘째 커밋", "r:edge@w1": "w1 둘째 커밋", "r:edge@w2": "w2 둘째 커밋"}
    assert [settled(pc)[0]["path"] for pc in ("w1", "w2")] == ["~/edge", "~/edge"]
    a, b = (gbrepos.Repo("r:edge", "edge", "r", "/x/edge", "main", pc) for pc in ("", "w1"))
    lock = gblock._lock_of(a)
    with lock:
        assert gblock.own_write_busy(a) and not gblock.own_write_busy(b)


def test_the_picker_does_not_wait_and_then_shows_what_that_pc_has(hub):
    hub("w1")
    server = farside.ask("w1", "ping", {}, timeout=20)[0]["pid"]
    os.kill(server, signal.SIGSTOP)
    since = time.monotonic()
    first = rows()
    assert time.monotonic() - since < 1
    os.kill(server, signal.SIGCONT)
    assert [(r["key"], r["wait"], r["dirty"]) for r in first if r.get("pc")] == [("r:edge@w1", True, None)]
    assert set(first[0]) == {"key", "name", "kind", "current", "dirty", "path", "sharesWith"}      # 이 PC 의 행은 글자까지 그대로다
    got = {r["key"]: r for r in settled()}
    assert set(got) == {"r:edge@w1", "w:solo@w1"}
    r = got["r:edge@w1"]
    assert (r["name"], r["current"], r["dirty"], r["lost"]) == ("edge", "main", 1, "") and r["readonly"] == ""


def test_a_cut_pc_keeps_its_known_repositories_and_never_shows_an_empty_history(hub):
    w = hub("w1")
    settled()
    w.stop()
    wtread._behind.clear()
    rows()
    got = settled()
    assert {r["key"] for r in got} == {"r:edge@w1", "w:solo@w1"} and all("닿지 않는다" in r["lost"] for r in got)
    for act in ("refs", "log", "pull-preview"):
        code, body = api_get(url("r:edge@w1", act))
        assert code == 503 and body["far"] == "away" and "닿지 않는다" in body["error"]


def test_a_pc_never_measured_and_cut_shows_the_repositories_of_its_last_list(hub):
    hub("w1").stop()
    assert [r["key"] for r in settled()] == ["r:edge@w1"] and "닿지 않는다" in settled()[0]["lost"]


def test_a_pc_whose_repositories_nobody_knows_says_so(hub):
    w = hub("w1")
    w.stop()
    (hub.top / "mirror/w1/trees.json").unlink()
    [r] = settled()
    assert r["unknown"] and r["kind"] == "far"


def test_a_mirror_that_cannot_be_read_is_told_and_not_an_absence(hub, monkeypatch):
    def broken():
        raise mirror.Unreadable(13, "권한이 없다", "/x")
    monkeypatch.setattr(mirror, "pcs", broken)
    assert "권한이 없다" in rows()[-1]["unknown"]
    code, body = api_get(url("r:edge@w1", "log"))
    assert code == 503 and "권한이 없다" in body["error"]
    assert api_get(url("r:edge", "refs"))[0] == 200


@pytest.mark.parametrize("kind,code,word", [
    (farside.Away("끊겼다"), 503, "닿지 않는다"), (farside.Refused("꺼져 있다"), 502, "거절했다"), (farside.Failed("판이 다르다", "version"), 502, "거절했다"),
    (farside.Failed("git 이 졌다"), 502, "읽다가 졌다"), (farside.Failed("자리가 없다", "busy"), 503, "바쁘다"), (farside.Gone("없다"), 404, "없다")])
def test_each_trouble_has_its_own_word(hub, monkeypatch, kind, code, word):
    os.makedirs(hub.top / "mirror/w1")

    def ask(*_a, **_k):
        raise kind
    monkeypatch.setattr(farside, "ask", ask)
    got, body = api_get(url("r:edge@w1", "log"))
    assert got == code and word in body["error"] and kind.why in body["error"]


@pytest.mark.parametrize("a", [
    {"act": "fetch", "key": "r:edge"}, {"act": ["refs"], "key": "r:edge"}, {"act": "refs"}, {"act": "refs", "key": "r:../edge"}, {"act": "refs", "key": "/etc"},
    {"act": "refs", "key": "w:a/b"}, {"act": "refs", "key": "w:.."}, {"act": "refs", "key": "r:edge", "tail": "x"}, {"act": "commit", "key": "r:edge"},
    {"act": "commit", "key": "r:edge", "tail": 7}, {"act": "log", "key": "r:edge", "q": {"args": "--all"}}, {"act": "log", "key": "r:edge", "q": {"n": 3}},
    {"act": "log", "key": "r:edge", "q": ["n"]}, {"act": "log", "key": "r:edge", "q": {"q": "x" * 9000}}, {"act": "refs", "key": "r:edge", "recorded": True},
    {"act": "restore-preview", "key": "w:solo", "recorded": "yes"}, {"act": "refs", "key": "r:edge", "path": "/etc"}, {"act": "refs", "key": "r:other"},
    {"act": "repos", "key": "r:edge"}])
def test_the_worker_checks_every_value_again(shared, a):
    with pytest.raises(farside.Failed) as e:
        farside.ask("w1", "bench", a, timeout=20)
    assert e.value.code == "refused", e.value.why


@pytest.fixture(scope="module")
def _one(tmp_path_factory):
    import pathlib
    import shutil
    import shortdir  # tests/ 의 것
    top = pathlib.Path(shortdir.make())
    w = Pc(top, "w1")
    yield top
    w.stop()
    shutil.rmtree(top, ignore_errors=True)


@pytest.fixture
def shared(_one, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(_one))


def test_a_repository_registered_later_is_seen_without_a_restart(hub):
    w = hub("w1")
    assert api_get(url("r:late@w1", "refs"))[0] == 502
    repo_at(w.top / "late", "늦은 것")
    w.register("edge", "late")
    assert api_get(url("r:late@w1", "log"))[1][0]["subject"] == "늦은 것 둘째 커밋"
    w.register()                                        # 빈 사본은 「저장소가 없다」가 아니다
    code, body = api_get(url("r:late@w1", "refs"))
    assert code == 502 and "작은 사본" in body["error"] and "읽다가 졌다" in body["error"]


def test_a_plugin_that_is_off_there_is_refused_in_words(hub):
    hub("w1", plugins="")
    code, body = api_get(url("r:edge@w1", "refs"))
    assert code == 502 and "거절했다" in body["error"] and "꺼져 있다" in body["error"]
    assert "꺼져 있다" in settled()[0]["lost"]          # 아는 저장소는 남는다


def test_favorites_and_deleted_records_of_a_worker_live_on_the_hub(hub):
    w = hub("w1")
    assert api_post(url("r:edge@w1", "favorite"), {"ref": "refs/heads/feat", "on": "1"}) == (200, {"favorites": ["refs/heads/feat"]})
    assert api_get(url("r:edge@w1", "favorites")) == (200, {"favorites": ["refs/heads/feat"]})
    assert api_get(url("r:edge", "favorites")) == (200, {"favorites": []})
    assert api_post(url("r:edge@w1", "favorite"), {"ref": "refs/heads/none", "on": "1"})[0] == 400
    sha = g(w.solo, "rev-parse", "feat")
    gbstore.add_deleted("w:solo@w1", "gone", sha)
    assert [d["name"] for d in api_get(url("w:solo@w1", "deleted"))[1]["deleted"]] == ["gone"]
    assert api_get(url("w:solo@w1", "restore-preview"), name="gone", sha=sha)[1]["canRestore"] is True
    w.stop()
    code, body = api_post(url("r:edge@w1", "favorite"), {"ref": "refs/heads/main", "on": "1"})
    assert code == 503 and body["far"] == "away"
    assert api_post(url("r:edge@w1", "favorite"), {"ref": "refs/heads/feat", "on": "0"}) == (200, {"favorites": []})


def test_without_another_pc_nothing_more_is_done(hub, monkeypatch):
    calls = []
    for mod, name in ((farside, "ask"), (wtread, "_later"), (wtread, "_list_of")):
        monkeypatch.setattr(mod, name, lambda *a, _n=name, **k: calls.append(_n))
    assert [r["key"] for r in rows()] == ["r:edge"] and set(rows()[0]) == {"key", "name", "kind", "current", "dirty", "path", "sharesWith"}
    assert api_get(url("r:edge@w1", "refs")) == (404, {"error": "저장소 없음"})
    monkeypatch.setattr(mirror, "pcs", lambda: pytest.fail("이 PC 의 저장소에 다른 PC 를 찾았다"))
    assert api_get(url("r:edge", "refs"))[0] == 200
    assert not calls

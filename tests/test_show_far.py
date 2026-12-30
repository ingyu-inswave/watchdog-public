"""다른 PC 의 `/show`(이슈 #20676 판 5) — 등록은 부른 PC 의 것으로만 서고, 작업자는 적어 둔 열쇠만 막이를 지나 내주나.

작업자는 이 프로세스 안의 진짜 창구(`farside.serve`)와 진짜 부탁의 몸통(`errand.TABLE`)이고, 다리만 없다."""
import http.server
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time

import pytest

import config
import errand
import farside
import fileview
import issues
import owner
import repos
import sessguard
import showhost
import showproxy
import showreg
import showroute
import slimdb
import tracker
from helpers import git_commit, git_tester
from test_farside import CLEAN, WD, home, init, worker  # noqa: F401 — 진짜 창구 프로세스
from test_showreg import area  # noqa: F401 — 허용 자리 한 벌

KEY = "ab" * 16


@pytest.fixture
def conn():
    c = tracker.connect()
    for n, name in enumerate(("w1", "w2")):
        c.execute("INSERT INTO pc(name, ssh, jobs, session_slots, on_mode, rank, created, updated) VALUES (?, 'u@h', 'session', 1, 'always', ?, 't', 't')", (name, n))
    c.commit()
    yield c
    c.close()


@pytest.fixture
def ask(monkeypatch):
    """부탁의 다리 대신 — 꼴을 보고 몸통을 부른다. 몸통이 DB 를 열면 진다. 열쇠를 거두는 부탁은 뒤 스레드에서 온다(`showreg._take_back`) — 부를
    때마다 `tracker.connect` 를 갈았다 되돌리면 둘이 겹칠 때 갈린 채 남아 같은 일꾼의 뒤 시험이 모두 진다(이슈 #20739). 한 번만 갈고 스레드로 가른다."""
    said, body, real = [], threading.local(), tracker.connect

    def connect(*a, **k):
        if getattr(body, "on", False):
            pytest.fail("몸통이 DB 를 열었다")
        return real(*a, **k)
    monkeypatch.setattr(tracker, "connect", connect)

    def call(pc, name, args, **_kw):
        args = errand.TABLE[name].check(json.loads(json.dumps(args)))
        said.append((pc, args["op"]))
        body.on = True
        try:
            state, got = errand._outcome(errand.TABLE[name], args)
        finally:
            body.on = False
        if state != "done":
            raise errand.Refused(got["code"], f"{pc}: {got['reason']}")
        return json.loads(json.dumps(got))
    monkeypatch.setattr(errand, "call", call)
    return said


@pytest.fixture
def win(short_dir, monkeypatch, area):  # noqa: F811
    """창구 하나. `win(동사, 값)` 이 묻는다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    ear = farside.place()
    tie, mine = os.pipe()
    t = threading.Thread(target=farside.serve, args=(ear, tie, os.pidfd_open(os.getpid()), lambda line: None), daemon=True)
    t.start()
    os.mkdir(short_dir / "run" / "far")
    os.symlink("../far.sock", short_dir / "run" / "far" / "w1.sock")
    yield lambda do, **a: farside.ask("w1", do, a, timeout=10)
    os.close(mine)
    t.join(10)
    assert not t.is_alive()
    os.close(tie)


def reg(conn, target, pc, **kw):
    return showreg.register(conn, str(target), issue=None, title="", session="", now=tracker._now(), pc=pc, **kw)


def files():
    d = showhost.wdhome.path("run", "show")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


class Echo(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"app")
        if self.path == "/sse":
            self.wfile.flush()
            self.server.held.set()
            time.sleep(0.2)
            self.wfile.write(b" more")

    def log_message(self, *a):
        pass


@pytest.fixture
def app():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    s.held = threading.Event()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()


# ── 등록 ────────────────────────────────────────────────────────────────────

def test_the_same_path_and_port_on_two_pcs_are_two_keys(conn, ask, win, area, app):  # noqa: F811
    for target in (area["repo"] / "docs", f"http://127.0.0.1:{app}/a?b=1"):
        rows = [reg(conn, target, pc)[0] for pc in ("", "w1", "w2")]
        assert len({r["key"] for r in rows}) == 3 and len({r["target"] for r in rows}) == 1
        assert [r["pc"] for r in rows] == ["", "w1", "w2"] and rows[1]["sub"] == rows[0]["sub"]
        assert reg(conn, target, "w1") == ({**rows[1], "pid": rows[1]["pid"]}, True)
    assert len(files()) == 4 and ask.count(("w1", "add")) == 4, "있던 대상은 부탁 한 번이고 열쇠가 안 는다"
    folder = showhost.wdhome.path("run", "show")
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert {stat.S_IMODE(os.stat(os.path.join(folder, f)).st_mode) for f in files()} == {0o600}


def test_a_path_through_a_link_keeps_the_key_it_has(conn, ask, win, area, tmp_path):  # noqa: F811
    (tmp_path / "way").symlink_to(area["repo"])
    row, _ = reg(conn, area["repo"] / "docs", "w1")
    again, existing = reg(conn, tmp_path / "way" / "docs", "w1")
    assert existing and again["key"] == row["key"] and files() == [row["key"] + ".json"]


def rows(conn):
    return {r["key"]: r["target"] for r in conn.execute("SELECT key, target FROM show")}


def opens(win, key, file):
    return win("show", key=key, file=file, at=0, size=10)[1]


def test_a_moved_repository_gets_a_new_key_through_the_old_path(conn, ask, win, area, tmp_path):  # noqa: F811
    old = reg(conn, area["repo"] / "docs", "w1")[0]["key"]
    moved = tmp_path / "moved"
    shutil.move(str(area["repo"]), str(moved))
    area["repo"].symlink_to(moved)
    new, existing = reg(conn, area["repo"] / "docs", "w1")
    assert not existing and new["replaced"] == old != new["key"] and rows(conn) == {new["key"]: str(moved / "docs")}
    assert files() == [new["key"] + ".json"]
    again, existing = reg(conn, area["repo"] / "docs", "w1")
    assert existing and again["key"] == new["key"]


@pytest.mark.parametrize("known", [False, True])
def test_a_key_never_moves_to_another_folder(conn, ask, win, area, tmp_path, monkeypatch, known):  # noqa: F811
    """저장소를 치우고 그 자리에 딴 저장소로 가는 링크를 둔 것. 공유 허용은 열쇠에 붙는다."""
    two = tmp_path / "two"
    (two / "docs").mkdir(parents=True)
    (two / "docs" / "secret.html").write_text("B")
    git_tester(two, "init", "-q", "-b", "main")
    git_commit(two, "첫", README="x\n")
    monkeypatch.setattr(config, "MERGE_REPOS", {"r": {"path": str(area["repo"])}, "t": {"path": str(two)}})
    old = reg(conn, area["repo"] / "docs", "w1")[0]["key"]
    other = reg(conn, two / "docs", "w1")[0]["key"] if known else ""
    shutil.move(str(area["repo"]), str(tmp_path / "away"))
    area["repo"].symlink_to(two)
    new, existing = reg(conn, area["repo"] / "docs", "w1")
    assert existing == known and new["replaced"] == old != new["key"] and rows(conn) == {new["key"]: str(two / "docs")}
    assert not known or new["key"] == other
    assert files() == [new["key"] + ".json"] and opens(win, new["key"], "secret.html") == b"B"
    with pytest.raises(farside.Failed):
        opens(win, old, "secret.html")


@pytest.mark.parametrize("lost", [False, True])
def test_a_key_is_not_reused_without_the_same_record(conn, ask, win, area, lost):  # noqa: F811
    """파일이던 자리가 폴더가 됐거나, 작업자가 적어 둔 것을 잃었으면 그 열쇠가 무엇을 열었는지 모른다. 제목과 이슈는 안 주면 옛 것이다."""
    target = area["repo"] / "page.html"
    target.write_text("a")
    old = showreg.register(conn, str(target), issue=7, title="이름", session="", now=tracker._now(), pc="w1")[0]["key"]
    if lost:
        showhost.drop(old)
    else:
        target.unlink()
        target.mkdir()
    new = reg(conn, target, "w1")[0]
    assert new["replaced"] == old != new["key"] and list(rows(conn)) == [new["key"]] and files() == [new["key"] + ".json"]
    assert (new["title"], new["issue"]) == ("이름", 7)


def test_a_row_that_left_while_registering_is_said_in_words(conn, ask, win, area, monkeypatch):  # noqa: F811
    monkeypatch.setattr(showreg, "find_target", lambda *a: None)
    with pytest.raises(showreg.Refused, match="다시 등록"):
        reg(conn, area["repo"] / "docs", "w1")


def test_what_the_worker_refuses_is_not_registered(conn, ask, win, area):  # noqa: F811
    for bad in (area["repo"], area["repo"] / "link", area["repo"] / "x" / "site.key", "/etc"):
        with pytest.raises(showreg.Refused, match="^w1: "):
            reg(conn, bad, "w1")
    assert files() == [] and not conn.execute("SELECT 1 FROM show").fetchone()


def test_a_port_another_folder_took_gets_a_new_key(conn, ask, win, area, app):  # noqa: F811
    row, _ = reg(conn, f"http://127.0.0.1:{app}", "w1")
    conn.execute("UPDATE show SET workdir='/딴 곳', title='딴 앱', issue=7")
    conn.commit()
    new, existing = reg(conn, f"http://127.0.0.1:{app}", "w1")
    assert not existing and new["replaced"] == row["key"] != new["key"] and files() == [new["key"] + ".json"]
    assert (new["title"], new["issue"]) == ("", None), "다른 프로그램은 옛 이름을 안 잇는다"


def test_off_and_purge_take_the_key_back(conn, ask, win, area):  # noqa: F811
    a, b = reg(conn, area["repo"] / "docs", "w1")[0], reg(conn, area["wt"] / "out", "w1")[0]
    assert showreg.off(conn, a["key"]) and not showreg.off(conn, a["key"])
    conn.execute("UPDATE show SET created='2000-01-01T00:00:00'")
    assert showreg.purge(conn, tracker._now()) == 1
    until = time.monotonic() + 10
    while files() and time.monotonic() < until:
        time.sleep(0.01)
    assert files() == [], b


def test_who_called(conn, monkeypatch):
    far = []
    monkeypatch.setattr(sessguard, "has_far", lambda: bool(far))
    monkeypatch.setattr(sessguard, "elsewhere", lambda sid="", bg="": "w2" if bg == "aaaaaaaa" else "")
    monkeypatch.setattr(sessguard, "alive_here", lambda sid="", bg="": bg == "bbbbbbbb")
    assert showreg.caller_pc(conn, "", "") == "" == showreg.caller_pc(conn, "-", "")
    far.append(1)
    assert [showreg.caller_pc(conn, *a) for a in (("w1", "x"), ("-", ""), ("", "aaaaaaaa"), ("", "bbbbbbbb"))] == ["w1", "", "w2", ""]
    for told in ("?", "", "nobody", "../w1"):
        with pytest.raises(showreg.Refused, match="어느 PC"):
            showreg.caller_pc(conn, told, "cccccccc")


def test_the_route_registers_on_the_callers_pc(conn, ask, win, area):  # noqa: F811
    form = {"target": str(area["repo"] / "docs")}
    code, here = showreg.handle_api("register", form, "")
    assert code == 200 and ask == []
    code, far = showreg.handle_api("register", form, "", "w1")
    assert code == 200 and far["key"] != here["key"] and ask == [("w1", "add")]
    assert showreg.handle_api("register", form, "", "?")[0] == 400
    rows = {r["key"]: r for r in showreg.handle_api("list", {}, "")[1]["rows"]}
    assert "pc" not in rows[here["key"]] and rows[far["key"]]["pc"] == "w1"


def test_list_names_the_other_pc(monkeypatch):
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "show")
    spec = importlib.util.spec_from_loader("show_cli", importlib.machinery.SourceFileLoader("show_cli", path))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    row = {"key": KEY, "kind": "file", "target": "/a", "url": "u"}
    assert cli.row_line(row).endswith("  u") and cli.row_line({**row, "pc": "w1"}).endswith("  u  w1")
    monkeypatch.setattr(owner, "pc_name", lambda: "w1")
    assert cli.row_line(row).endswith("  u  관제소 PC") and cli.row_line({**row, "pc": "w1"}).endswith("  u")


def test_a_cards_localhost_is_the_callers(conn, ask, win, area, app, monkeypatch):  # noqa: F811
    card = f"[결정 필요] 물음 — 볼 것 1: 화면 http://localhost:{app}/x — 가"
    assert showreg.card_refusals(conn, card, issue=1, told="w1") == []
    assert [(r["pc"], r["title"]) for r in conn.execute("SELECT pc, title FROM show")] == [("w1", "화면")]
    assert "어느 PC" in showreg.card_refusals(conn, card, issue=1, told="?")[0][1]
    assert showreg.card_refusals(conn, "[결정 필요] 주소 없음", issue=1, told="?") == []
    assert showreg.card_refusals(conn, card, issue=1) == [] and len(ask) == 1
    assert not conn.execute("SELECT 1 FROM show WHERE pc=''").fetchone(), "관제소의 카드는 지금 그대로 — 관제소의 주소가 아닌 localhost 는 안 본다"
    monkeypatch.setattr(config, "port_origin", lambda scheme, at: f"{scheme}://{at}")
    assert showreg.card_refusals(conn, card.replace("localhost", "127.0.0.1"), issue=1, told="-") == [] and len(ask) == 1
    assert conn.execute("SELECT COUNT(*) FROM show WHERE pc=''").fetchone()[0] == 1
    assert "src_pc_now" in issues._cli_decision_refusal.__code__.co_names


def test_a_workers_card_may_link_to_the_console_itself(conn, ask, win, area, app, monkeypatch):  # noqa: F811
    """관제소 주소의 공장값은 루프백이다 — 그 주소는 누가 적어도 관제소의 것이다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "http://127.0.0.1:8080")
    for told in ("w1", "-", "?"):
        for url in ("http://127.0.0.1:8097/issues/5", "http://localhost:8097/issues/5", "http://127.0.0.1:8080/?folder=/x"):
            assert showreg.card_refusals(conn, f"[결정 필요] 물음 — 볼 것: 이슈 {url}", issue=1, told=told) == [], (told, url)
    assert ask == [] and not conn.execute("SELECT 1 FROM show").fetchone()
    assert showreg.card_refusals(conn, f"물음 — 볼 것: 앱 http://0.0.0.0:{app}/", issue=1, told="w1") == []
    assert [tuple(r) for r in conn.execute("SELECT pc, target FROM show")] == [("w1", f"http://0.0.0.0:{app}")]


def test_which_names_say_here(monkeypatch):
    for host in ("localhost", "LOCALHOST.", "app.localhost", "127.0.0.1", "127.9.9.9", "::1", "[::1]", "::ffff:127.0.0.1", "0.0.0.0", "[::]", "127.1", "0"):
        assert config.says_here(host), host
    for host in ("", None, "192.0.2.8", "tower", "localhost.example.com", "notlocalhost", "::2", "1", "192.168.1"):
        assert not config.says_here(host), host
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://127.0.0.1:8097")
    assert config.is_console("https", "localhost", 8097) and not config.is_console("http", "localhost", 8097)
    assert not config.is_console("https", "localhost", 8098) and not config.is_console("https", "192.0.2.8", 8097)
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://192.0.2.8")
    assert config.is_console("https", "192.0.2.8", 443) and not config.is_console("https", "localhost", 443)


@pytest.mark.parametrize("url", ["http://localhost:/x", "http:/localhost:9000/x", "http://127.1:9000/x", "http://0:9000/x"])
def test_rare_spellings_of_here_are_the_workers_port(monkeypatch, url):
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://192.0.2.8:8097")
    far = showproxy._Far({"pc": "w1", "target": "http://127.0.0.1:5173"}, "/show/K", "", False)
    to = far.location(url, "http://127.0.0.1:5173")
    assert to.startswith("/offsite/http@w1/") and to.endswith("/x")
    assert far.location("https:/x", "http://127.0.0.1:5173") == "https:/x"


def test_another_loopback_address_is_not_the_console(monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    for host in ("127.0.0.1", "127.1", "::ffff:127.0.0.1", "::1", "localhost", "0.0.0.0"):
        assert config.is_console("http", host, 8097), host
    assert not config.is_console("http", "127.0.0.2", 8097)


def test_a_notice_does_not_guess_whose_loopback_it_is(monkeypatch):
    """알림은 누가 썼는지 모른다 — 다른 PC 가 있으면 그 주소를 관제소의 포트로 안 바꾼다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    url, out = "http://127.0.0.1:5173/x", "https://out.example"
    assert config.port_offsite_url(url, out) == f"{out}/offsite/http/127.0.0.1:5173/x"
    monkeypatch.setattr(sessguard, "has_far", lambda: True)
    assert config.port_offsite_url(url, out) == url
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://192.0.2.8:8097")
    monkeypatch.setattr(sessguard, "has_far", lambda: pytest.fail("루프백이 아니면 안 묻는다"))
    assert config.port_offsite_url("http://192.0.2.8:5173/x", out) == f"{out}/offsite/http/192.0.2.8:5173/x"


# ── 열기 ────────────────────────────────────────────────────────────────────

def test_a_folder_is_served_by_key_and_path_only(conn, ask, win, area):  # noqa: F811
    docs = area["repo"] / "docs"
    (docs / "b").mkdir()
    (docs / "b" / "10.png").write_bytes(b"0123456789")
    (docs / "b" / "2.png").write_bytes(b"")
    (docs / "b" / "db.env").write_text("비밀")
    (docs / "out").symlink_to("/etc")
    (docs / ".git").mkdir()
    (docs / ".git" / "config").write_text("x")
    key = reg(conn, docs, "w1")[0]["key"]

    def get(name, at=0, size=100):
        return win("show", key=key, file=name, at=at, size=size)
    row, data = get("")
    assert (row["kind"], row["name"], row["size"], data) == ("file", "index.html", 9, b"<p>hi</p>")
    assert get("b/10.png", 3, 4)[1] == b"3456" and get("b/10.png", 0, 0)[0]["size"] == 10
    assert get("b")[0]["kind"] == "move"
    row, data = get("b/")
    assert row["kind"] == "list" and row["parts"] == ["b"] and json.loads(data) == {"dirs": [], "files": [["2.png", 0], ["10.png", 10]]}
    for bad in ("../report.html", "b/../../a.txt", "/etc/passwd", "out/passwd", "b/db.env", ".git/config", ".GIT/config", "없다", "b//10.png", "a\0"):
        with pytest.raises(farside.Gone):
            get(bad)
    assert win("show", key=key)[0]["why"] == ""
    os.rename(docs, area["repo"] / "gone")
    assert win("show", key=key)[0]["why"] == "gone"
    with pytest.raises(farside.Failed) as e:
        get("")
    assert e.value.code == "lost"
    docs.symlink_to("/etc")
    with pytest.raises(farside.Trouble):
        get("passwd")


def test_a_file_opens_its_neighbours_but_not_the_checkout_root(conn, ask, win, area):  # noqa: F811
    (area["repo"] / "docs" / "a.css").write_text("css")
    inner, top = (reg(conn, area["repo"] / p, "w1")[0]["key"] for p in ("docs/index.html", "report.html"))
    assert win("show", key=inner, file="a.css", at=0, size=9)[1] == b"css"
    assert win("show", key=top, file="report.html", at=0, size=9)[1] == b"<p>r</p>"
    with pytest.raises(farside.Gone):
        win("show", key=top, file="a.txt", at=0, size=9)


@pytest.mark.parametrize("a", [{}, {"file": "", "at": 0, "size": 9}, {"port": 80}])
def test_only_written_keys(win, area, a):  # noqa: F811
    for key in (KEY, "../far", "", None, 3):
        with pytest.raises(farside.Failed) as e:
            win("show", key=key, **a)
        assert e.value.code == "refused"


@pytest.mark.parametrize("a", [{"file": ""}, {"file": 1, "at": 0, "size": 1}, {"file": "", "at": -1, "size": 1}, {"file": "", "at": 0, "size": 1 << 30},
                               {"port": "80"}, {"port": True}, {"port": 1, "file": "", "at": 0, "size": 1}, {"target": "/etc"}])
def test_odd_words_are_refused(conn, ask, win, area, a):  # noqa: F811
    key = reg(conn, area["repo"] / "docs", "w1")[0]["key"]
    with pytest.raises(farside.Failed) as e:
        win("show", key=key, **a)
    assert e.value.code == "refused"


def talk(s, path):
    s.settimeout(10)
    s.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode())
    got = b""
    while data := s.recv(4096):
        got += data
    return got


def test_a_port_flows_both_ways(conn, ask, win, area, app):  # noqa: F811
    key = reg(conn, f"http://localhost:{app}", "w1")[0]["key"]
    for path, end in (("/", b"\r\n\r\napp"), ("/sse", b"\r\n\r\napp more")):
        with farside.stream("w1", "show", {"key": key, "port": app}) as s:
            assert talk(s, path).endswith(end)
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "show", {"key": key, "port": app + 1})
    assert e.value.code == "refused"
    path = showhost._path(key)
    row = json.load(open(path))
    with open(path, "w") as f:
        json.dump({**row, "workdir": "/딴 곳"}, f)
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "show", {"key": key, "port": app})
    assert e.value.code == "moved" == win("show", key=key)[0]["why"]


def test_who_holds_a_port_is_looked_up_once_per_listener(conn, ask, win, area, app, monkeypatch):  # noqa: F811
    """`/proc` 을 훑는 일은 요청마다가 아니라 듣는 소켓이 바뀐 때다. 열쇠의 작업 폴더가 바뀌면 다시 본다."""
    row = reg(conn, f"http://127.0.0.1:{app}", "w1")[0]
    looks, real = [], showreg.listener
    monkeypatch.setattr(showreg, "listener", lambda port: looks.append(port) or real(port))
    for _ in range(3):
        with farside.stream("w1", "show", {"key": row["key"], "port": app}) as s:
            assert talk(s, "/").endswith(b"app")
    assert looks == [app]
    showhost._write(row["key"], {**{k: row[k] for k in ("kind", "target", "pid")}, "workdir": "/딴 곳"})
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "show", {"key": row["key"], "port": app})
    assert e.value.code == "moved"


def test_a_late_pid_does_not_bring_a_dropped_key_back(conn, ask, win, area, app, monkeypatch):  # noqa: F811
    row = reg(conn, f"http://127.0.0.1:{app}", "w1")[0]
    was = {**showhost.written(row["key"]), "pid": 1}
    monkeypatch.setattr(showreg, "probe_is_console", lambda origin: showhost.drop(row["key"]) and False)
    assert showhost._live(was) == "" and files() == [], "재는 사이에 거뒀다"
    moved = {"kind": "port", "target": was["target"], "workdir": "/딴 곳", "pid": 7}
    showreg.forget(row["key"])
    monkeypatch.setattr(showreg, "probe_is_console", lambda origin: showhost._write(row["key"], moved) and False)
    showhost._live(was)
    assert showhost.written(row["key"])["pid"] == 7, "재는 사이에 다시 등록한 것을 옛 값으로 안 덮는다"


def test_a_full_pc_is_not_a_failed_read(monkeypatch):
    row, says = {"pc": "w1", "key": KEY, "target": "http://127.0.0.1:1"}, [farside.Failed("찼다", "busy"), ({"why": ""}, b"")]

    def ask(*a, **k):
        got = says.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(farside, "ask", ask)
    showreg.forget(KEY)
    assert showreg.check_live_cached(row) == "busy" and showreg.check_live_cached(row) == "", "잠깐 찬 것을 10초 동안 믿지 않는다"
    assert "보는 사람이 많다" in showroute.why_text(row, "busy")
    showreg.forget(KEY)


def test_a_port_that_stopped_is_down(conn, ask, win, area):  # noqa: F811
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port = s.server_address[1]
    key = reg(conn, f"http://127.0.0.1:{port}", "w1")[0]["key"]
    s.shutdown()
    s.server_close()
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "show", {"key": key, "port": port})
    assert e.value.code == "down"


def pumped():
    (caller, a), (b, app_) = socket.socketpair(), socket.socketpair()
    t = threading.Thread(target=lambda: (showhost._pump(a, b), a.close(), b.close()), daemon=True)
    t.start()
    for s in (caller, app_):
        s.settimeout(10)
    return caller, app_, t


def test_the_pump_lets_go_when_the_caller_leaves():
    for leave in (socket.socket.close, lambda s: s.shutdown(socket.SHUT_WR)):
        caller, app_, t = pumped()
        app_.sendall(b"x")
        assert caller.recv(9) == b"x"
        leave(caller)
        t.join(10)
        assert not t.is_alive() and app_.recv(9) == b""


def test_the_pump_carries_all_of_a_long_answer_to_a_slow_reader():
    caller, app_, t = pumped()
    big = os.urandom(3 << 20)
    threading.Thread(target=lambda: (app_.sendall(big), app_.close()), daemon=True).start()
    time.sleep(0.2)
    got = b""
    while data := caller.recv(1 << 16):
        got += data
    assert got == big
    t.join(10)
    assert not t.is_alive()


def test_an_early_answer_survives_an_unread_upload():
    caller, app_, t = pumped()
    app_.sendall(b"413")
    app_.shutdown(socket.SHUT_RDWR)
    caller.setblocking(False)
    try:
        caller.send(b"z" * (1 << 20))
    except OSError:
        pass
    caller.settimeout(10)
    assert caller.recv(9) == b"413"
    t.join(10)
    assert not t.is_alive()


ADD = """
import json, sys
import errand, tracker
def boom(*a, **k): raise SystemExit("DB 를 열었다")
tracker.connect = boom
v = errand.TABLE["show_add"].check({"op": "add", "key": sys.argv[1], "target": sys.argv[2], "old": "", "workdir": ""})
print(json.dumps(errand._outcome(errand.TABLE["show_add"], v)))
"""


def test_real_processes_with_the_small_copy_only(home, worker, tmp_path):  # noqa: F811
    """허용 자리는 작은 사본의 등록 표에서 온다. 창구의 서버는 `farside` 를 `__main__` 으로 돈다 — 몸통의 예외가 같은 종류여야 까닭이 산다."""
    repo = home / "repo"
    (repo / "docs").mkdir(parents=True)
    init(repo)
    (repo / "docs" / "a.html").write_text("그 PC 의 것")
    c = tracker.connect(str(tmp_path / "hub.db"))
    c.execute("INSERT INTO repo(key, label, base, created, updated) VALUES ('r', 'r', 'main', 't', 't')")
    c.execute("INSERT INTO executor_repo(executor_id, repo_key, local_path, manifest_error) VALUES ('local', 'r', ?, ?)",
              (str(repo), repos.ABSENT + ": 없음"))
    c.commit()
    c.close()
    (home / "tracker.db").write_bytes(slimdb.read(str(tmp_path / "hub.db")))
    env = {**CLEAN, "WATCHDOG_HOME": str(home), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}

    def add(target):
        r = subprocess.run([sys.executable, "-c", ADD, KEY, str(target)], cwd=WD, env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)
    assert add(repo)[0] == "refused"
    got = add(repo / "docs")
    assert got[0] == "done", got
    worker.parent()
    row, data = farside.ask("w1", "show", {"key": KEY, "file": "a.html", "at": 0, "size": 99}, timeout=20)
    assert (row["name"], data.decode()) == ("a.html", "그 PC 의 것")
    for args, code in (({"key": KEY, "file": "../x", "at": 0, "size": 9}, "gone"), ({"key": "cd" * 16}, "refused")):
        with pytest.raises(farside.Trouble) as e:
            farside.ask("w1", "show", args, timeout=20)
        assert e.value.code == code


# ── 저장소 밖 자리 ───────────────────────────────────────────────────────────

def test_a_place_goes_through_the_same_net(win, tmp_path, monkeypatch):
    top = tmp_path / "place"
    (top / "d").mkdir(parents=True)
    (top / "d" / "a.log").write_bytes(b"0123456789")
    (top / "d" / "token").write_text("비밀")
    (top / "d" / "out").symlink_to("/etc/passwd")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"자리": str(top)})

    def get(file, place="자리", at=0, size=100):
        return win("place", place=place, file=file, at=at, size=size)
    row, data = get("d/a.log", at=2, size=3)
    assert (row["name"], row["size"], data) == ("a.log", 10, b"234")
    for bad, code in (("../x", "refused"), ("d/out", "refused"), ("/etc/passwd", "refused"), ("d/token", "gone"), ("d", "gone"), ("없다", "gone")):
        with pytest.raises(farside.Trouble) as e:
            get(bad)
        assert e.value.code == code, bad
    with pytest.raises(farside.Gone):
        get("a", place="없는 자리")
    assert fileview.places() == {"자리": str(top)}


def test_one_pc_writes_nothing_new(conn, area, monkeypatch):  # noqa: F811
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 불렀다"))
    row, _ = reg(conn, area["repo"] / "docs", "")
    said = []
    conn.set_trace_callback(said.append)
    showreg.list_rows(conn, tracker._now())
    showreg.off(conn, row["key"])
    conn.set_trace_callback(None)
    # 지울 때가 된 행 찾기(이슈 #20827)·지우기·나열·끄기
    assert len([s for s in said if " show " in s]) == 4 and files() == []

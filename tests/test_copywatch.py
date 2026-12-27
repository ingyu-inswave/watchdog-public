"""이슈 #20676 판 8 — 사본 PC 의 감시. 사본이 안 오고 관제소도 답하지 않을 때만 한 번 알리고, 돌아오면 한 번 풀렸다고 한다."""
import http.server
import json
import threading

import pytest

import consolecopy_restore
import copywatch

NOW = 1_800_000_000.0
TOKEN = "tok-9f1c-secret"


class Site(http.server.BaseHTTPRequestHandler):
    """관제소이자 푸시 서버. 어떤 상태로든 답하면 산 것이다."""
    def do_GET(self):
        self.send_response(403)
        self.end_headers()

    def do_POST(self):
        self.server.got.append((self.headers["X-ESQ-Api-Token"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(self.server.say)
        self.end_headers()

    def log_message(self, *_a):
        pass


@pytest.fixture
def pc(tmp_path, monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    srv.got, srv.say = [], 200
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / ".watchdog"))
    root = tmp_path / "copy"
    (root / "secrets").mkdir(parents=True)
    (root / "secrets" / "webpush-token").write_text(TOKEN)
    (root / "secrets" / "site.toml").write_text('[plugins.webpush]\nserver = "http://127.0.0.1:%d"\nedge_app_id = "e"\nweb_app_id = "w"\n' % srv.server_port)
    code = tmp_path / ".local/share/watchdog-pc/code"
    (code / "bin").mkdir(parents=True)
    (code / "fromcopy.py").write_text("")
    (code / "bin" / "console-move").write_text("")
    srv.root, srv.code, srv.home = str(root), code, tmp_path
    srv.copied = lambda at: (root / "manifest.json").write_text(json.dumps({"at": at}))
    monkeypatch.setattr(copywatch, "doors", lambda conf: [("tcp", "127.0.0.1", srv.door)])
    srv.door, srv.dead = 1, 1
    yield srv
    srv.shutdown()
    srv.server_close()


def test_it_tells_once_and_once_more_when_it_is_over(pc):
    pc.copied(NOW - 60)
    assert copywatch.check(pc.root, NOW)[0] == "fresh" and not pc.got
    late = NOW + copywatch.LATE_SEC
    assert [copywatch.check(pc.root, late + n)[0] for n in (0, 300)] == ["gone", "gone"]
    (token, sent), = pc.got
    body = sent["notification"]["body"]
    assert token == TOKEN and f"cd {pc.code} && python3 bin/console-move --from-copy" in body and TOKEN not in body
    pc.copied(late + 500)
    assert [copywatch.check(pc.root, late + n)[0] for n in (600, 900)] == ["fresh", "fresh"]
    assert len(pc.got) == 2 and "풀렸다" in pc.got[1][1]["notification"]["body"]


def test_a_late_copy_with_an_answering_console_is_not_told(pc):
    pc.copied(NOW - 9999)
    pc.door = pc.server_port
    case, line = copywatch.check(pc.root, NOW)
    assert case == "late" and "관제소는 답한다" in line and not pc.got


def test_a_failed_push_is_sent_again(pc):
    pc.say = 500
    assert "500" in copywatch.check(pc.root, NOW)[1]
    pc.say = 200
    copywatch.check(pc.root, NOW + 300)
    copywatch.check(pc.root, NOW + 600)
    assert len(pc.got) == 2


def test_an_unknown_address_is_said_and_the_console_itself_is_quiet(pc, monkeypatch):
    monkeypatch.setattr(copywatch, "doors", lambda conf: [])
    assert copywatch.check(pc.root, NOW)[0] == "blind" and "주소를 몰라" in pc.got[0][1]["notification"]["body"]
    (pc.home / ".watchdog").mkdir()
    (pc.home / ".watchdog" / "owner.json").write_text('{"here": true, "gen": 3, "owner": "tower"}')
    assert copywatch.check(pc.root, NOW + 300)[0] == "hub" and len(pc.got) == 1


def test_the_doors_come_from_both_site_files(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / ".watchdog"))
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "site.toml").write_text('[console]\nbind = "192.0.2.8"\nport = 9000\n')
    assert copywatch.doors(copywatch.site(str(tmp_path))) == [("tcp", "192.0.2.8", 9000)]
    (tmp_path / "secrets" / "site.local.toml").write_text('[console]\nbind = "127.0.0.1"\nredirect = "https://192.0.2.8:8097"\n')
    assert copywatch.doors(copywatch.site(str(tmp_path))) == [("tcp", "192.0.2.8", 8097)]


def test_the_timer_is_laid_and_lifted_by_the_copy_program(pc, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(copywatch, "_systemctl", lambda *a: calls.append(a) or (0, "active"))
    me = pc.home / "copy" / "bin" / "copywatch.py"
    assert copywatch.watch(pc.root, "on") == 2
    me.parent.mkdir()
    me.write_text("")
    pc.copied(NOW)
    unit = pc.home / ".config/systemd/user/watchdog-copywatch.timer"
    assert copywatch.watch(pc.root, "on") == 0 and f"{me} --check" in unit.with_suffix(".service").read_text()
    assert ("enable", "--now", "watchdog-copywatch.timer") in calls and "켜짐" in capsys.readouterr().out
    assert copywatch.watch(pc.root, "off") == 0 and not unit.exists() and copywatch.watch(pc.root, "status") == 1
    (pc.home / "copy" / "db").mkdir()
    me.write_text("def watch(root, word):\n    return 40 + len(word)\n")
    assert consolecopy_restore.main(["--copy", pc.root, "--watch", "status"]) == 46

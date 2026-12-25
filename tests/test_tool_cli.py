"""`bin/tool` — 바깥 도구 문 명령(이슈 #20434 판 2). 대역 서버로 실제 보낸 머리·본문을 잰다."""
import datetime as dt
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

import applink
import phonefiles
import tooldoor
import tooltoken

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "bin", "tool")


class _Stub(http.server.BaseHTTPRequestHandler):
    seen = []
    reply = (200, {}, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        type(self).seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        code, obj, extra = type(self).reply
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def stub():
    _Stub.seen = []
    _Stub.reply = (200, {}, {})
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield _Stub, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def run(base, *args, tool_token=None, home):
    env = {"PATH": os.environ["PATH"], "WATCHDOG_OPS": base, "WATCHDOG_TOKEN": "shared-secret",
           "WATCHDOG_TOKEN_FILE": os.path.join(home, "none"), "HOME": home, "WATCHDOG_HOME": home}
    if tool_token:
        env["WATCHDOG_TOOL_TOKEN"] = tool_token
    return subprocess.run([sys.executable, TOOL, *args], env=env, capture_output=True, text=True, timeout=30)


@pytest.fixture
def home(tmp_path):
    return str(tmp_path)


def test_add_prints_token_once_with_management_token(stub, home):
    S, base = stub
    S.reply = (201, {"name": "n1", "scope": "write", "token": "RAWTOKEN123"}, {})
    r = run(base, "add", "n1", "--scope", "write", home=home)
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("RAWTOKEN123") == 1
    assert "RAWTOKEN123" not in r.stderr
    assert "지금만 보인다" in r.stdout + r.stderr
    s = S.seen[0]
    assert s["path"] == "/api/tooltoken/add"
    assert s["headers"]["X-Watchdog-Token"] == "shared-secret"
    assert "name=n1" in s["body"] and "scope=write" in s["body"]


def test_add_server_error_rc1(stub, home):
    S, base = stub
    S.reply = (400, {"error": "이름이 겹친다"}, {})
    r = run(base, "add", "n1", "--scope", "read", home=home)
    assert r.returncode == 1 and "이름이 겹친다" in r.stderr and r.stdout == ""


def test_list_and_off(stub, home):
    S, base = stub
    S.reply = (200, {"tools": [{"name": "n1", "scope": "write", "on": True, "created": "c",
                                "last_at": None, "today_issues": 2, "today_notes": 1}]}, {})
    r = run(base, "list", home=home)
    assert r.returncode == 0 and "n1" in r.stdout and "write" in r.stdout
    S.reply = (404, {"error": "없는 도구"}, {})
    r = run(base, "off", "zz", home=home)
    assert r.returncode == 1 and "없는 도구" in r.stderr
    S.reply = (200, {"ok": True}, {})
    assert run(base, "off", "n1", home=home).returncode == 0


@pytest.mark.parametrize("args", [
    ["add", "n1"],
    ["add", "--scope", "write"],
    ["add", "n1", "--scope", "x"],
    ["put-issue", "--key", "k"],
    ["put-issue", "T"],
    ["put-issue", "--key", "k", "T", "--size", "X"],
    ["put-issue", "--key", "k", "T", "--body", "a", "--body-file", "/dev/null"],
    ["bogus"],
    [],
])
def test_bad_usage_rc2(stub, home, args):
    S, base = stub
    r = run(base, *args, tool_token="tt", home=home)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert S.seen == []


def test_put_issue_sends_bearer_not_shared(stub, home):
    S, base = stub
    S.reply = (201, {"v": 1, "id": 77, "created": True, "state": "open", "url": "u"}, {})
    r = run(base, "put-issue", "--key", "K1", "제목", "--body", "본문", "--due", "2026-12-20",
            "--size", "M", "--url", "http://x/y", tool_token="TT-1", home=home)
    assert r.returncode == 0, r.stderr
    assert "#77 새로 넣었다" in r.stdout
    s = S.seen[0]
    assert s["path"] == "/api/tool/v1/issues"
    h = {k.lower(): v for k, v in s["headers"].items()}
    assert h["authorization"] == "Bearer TT-1"
    assert "x-watchdog-token" not in h
    assert h["content-type"].startswith("application/json")
    b = json.loads(s["body"])
    assert b["key"] == "K1" and b["title"] == "제목" and b["body"] == "본문"
    assert b["due"] == "2026-12-20" and b["size"] == "M" and b["url"] == "http://x/y"


def test_put_issue_existing_and_body_file_and_token_file(stub, home, tmp_path):
    S, base = stub
    S.reply = (200, {"v": 1, "id": 5, "created": False, "state": "open", "url": "u"}, {})
    bf = tmp_path / "b.txt"
    bf.write_text("파일 본문")
    tf = tmp_path / "tok"
    tf.write_text("FILETOK\n")
    r = run(base, "put-issue", "--key", "K", "T", "--body-file", str(bf), "--token-file", str(tf), home=home)
    assert r.returncode == 0, r.stderr
    assert "#5 이미 있다(상태 open)" in r.stdout
    h = {k.lower(): v for k, v in S.seen[0]["headers"].items()}
    assert h["authorization"] == "Bearer FILETOK"
    assert json.loads(S.seen[0]["body"])["body"] == "파일 본문"


def test_no_tool_token_rc2_never_falls_back(stub, home):
    S, base = stub
    r = run(base, "notify", "제목", home=home)
    assert r.returncode == 2 and "WATCHDOG_TOOL_TOKEN" in r.stderr
    assert S.seen == []


def test_notify_ok_and_429(stub, home):
    S, base = stub
    S.reply = (200, {"v": 1, "ok": True}, {})
    r = run(base, "notify", "제목", "--body", "b", tool_token="T", home=home)
    assert r.returncode == 0
    s = S.seen[0]
    assert s["path"] == "/api/tool/v1/notify"
    assert "X-Watchdog-Token" not in s["headers"]
    S.reply = (429, {"v": 1, "error": "너무 잦다", "code": "rate"}, {"Retry-After": "30"})
    r = run(base, "notify", "제목", tool_token="T", home=home)
    assert r.returncode == 1 and "너무 잦다" in r.stderr and "30" in r.stderr


def test_help_flag(stub, home):
    S, base = stub
    for a in (["-h"], ["--help"], ["put-issue", "-h"]):
        r = run(base, *a, home=home)
        assert r.returncode == 0 and "usage" in r.stdout.lower()
    assert S.seen == []


# ── 폰 파일 명령 셋(이슈 #20704) ─────────────────────────────────────────────────────────────────
# 대역 대신 진짜 문(`tooldoor.handle`)과 진짜 저장(`phonefiles`)을 뒤에 둔 서버로 잰다.

EPOCH, FID = "e1" * 8, "f1" * 8
FOLDER, DATA = "DCIM/Camera", b"movie-bytes" * 200_000       # 1MB 를 넘겨 나눠 읽는 길도 탄다


class _Door(http.server.BaseHTTPRequestHandler):
    seen = []

    def _go(self):
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": data})
        code, obj, extra = tooldoor.handle(self.command, self.path, self.headers, data)
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in {**tooldoor.HEADERS, **extra}.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _go

    def log_message(self, *a):
        pass


class Phone:
    def __init__(self, conn, pid):
        self.conn, self.pid = conn, pid

    def add_phone(self):
        token = applink.link(self.conn, applink.new_code(1000.0), "둘째 폰", 1000.0)["token"]
        return Phone(self.conn, applink.who(self.conn, token)["id"])

    def beat(self, names=("v.mp4",), epoch=EPOCH, fid=FID, folder=FOLDER, state="ok", size=len(DATA)):
        files = [[n, size, 1_700_000_000_000] for n in names]
        fp = hashlib.sha256(repr((fid, files)).encode()).hexdigest()
        out = phonefiles.beat(self.conn, self.pid, {"epoch": epoch, "folders": [
            {"id": fid, "path": folder, "types": ["mp4"], "keep": True, "state": state, "n": len(files), "fp": fp}]})
        if out["want"]:
            phonefiles.put_part(self.conn, self.pid, {"epoch": epoch, "folder": fid, "fp": fp, "part": 0, "last": True,
                                                      "files": files})
        return out

    def off(self):
        phonefiles.beat(self.conn, self.pid, {"epoch": ""})

    def answer(self, word, **kw):
        """기다리는 부탁에 폰이 결과를 알린다."""
        ids = [r["rid"] for r in self.conn.execute("SELECT rid FROM phone_ask WHERE state='wait' AND phone_id=?", (self.pid,))]
        phonefiles.done(self.conn, self.pid, {"items": [
            {"id": i, "result": word, "at": dt.datetime.now().isoformat(timespec="seconds"), **kw} for i in ids]})

    def keys(self):
        return [r["key"] for r in self.conn.execute("SELECT key FROM phone_ask ORDER BY rowid")]


@pytest.fixture
def door(conn, monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    pid = applink.who(conn, applink.link(conn, applink.new_code(1000.0), "내 폰", 1000.0)["token"])["id"]
    _Door.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Door)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ph = Phone(conn, pid)
    ph.beat()
    ph.base = f"http://127.0.0.1:{srv.server_port}"
    ph.token = tooltoken.add(conn, "mover", "read", "delete")
    yield ph
    srv.shutdown()
    applink._CODES.clear()


@pytest.fixture
def copy(tmp_path):
    p = tmp_path / "옮긴것" / "v.mp4"
    p.parent.mkdir()
    p.write_bytes(DATA)
    return str(p)


def _delete(door, home, path, *extra, folder=FOLDER):
    return run(door.base, "phone-delete", folder, path, *extra, tool_token=door.token, home=home)


def _sent(door):
    return [json.loads(s["body"]) for s in _Door.seen if s["method"] == "POST"]


def _key(folder, name, *more):
    text = "\0".join([folder, name, str(len(DATA)), hashlib.sha256(DATA).hexdigest(), *more])
    return "del:" + hashlib.sha256(text.encode()).hexdigest()[:32]


def test_cli_hashes_copy_and_default_key_is_stable(door, home, copy):
    r = _delete(door, home, copy)
    assert r.returncode == 0, r.stderr
    assert r.stdout == "부탁했다 v.mp4\n"
    assert _sent(door)[0] == {"key": _key(FOLDER, "v.mp4"), "folder": FOLDER, "name": "v.mp4", "size": len(DATA),
                              "sha256": hashlib.sha256(DATA).hexdigest(), "place": copy}
    h = {k.lower(): v for k, v in _Door.seen[0]["headers"].items()}
    assert h["authorization"] == f"Bearer {door.token}" and "x-watchdog-token" not in h
    r = _delete(door, home, copy)
    assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 기다림\n", (r.stdout, r.stderr)
    assert door.keys() == [_key(FOLDER, "v.mp4")]


def test_cli_name_place_key_and_phone_override(door, home, copy):
    assert _delete(door, home, copy).returncode == 0
    r = _delete(door, home, copy, "--name", "w.mp4", "--place", "외장 디스크")
    assert r.returncode == 0 and r.stdout == "부탁했다 w.mp4\n", r.stderr
    assert (_sent(door)[1]["name"], _sent(door)[1]["place"], _sent(door)[1]["key"]) == \
        ("w.mp4", "외장 디스크", _key(FOLDER, "w.mp4"))
    assert "phone" not in _sent(door)[1]
    assert _delete(door, home, copy, "--name", "x.mp4", "--phone", str(door.pid)).returncode == 0
    assert (_sent(door)[2]["phone"], _sent(door)[2]["key"]) == (door.pid, _key(FOLDER, "x.mp4", str(door.pid)))
    assert _delete(door, home, copy, "--key", "mine").returncode == 0
    assert _sent(door)[3]["key"] == "mine"


@pytest.mark.parametrize("make", ["missing", "empty", "dir", "fifo", "unreadable"])
def test_cli_empty_or_missing_file_exits_2_without_call(door, home, tmp_path, make):
    p = tmp_path / "x.mp4"
    if make == "empty":
        p.write_bytes(b"")
    elif make == "dir":
        p.mkdir()
    elif make == "fifo":
        os.mkfifo(p)
    elif make == "unreadable":
        if os.geteuid() == 0:
            pytest.skip("root 는 권한을 안 탄다")
        p.write_bytes(b"x")
        p.chmod(0)
    r = _delete(door, home, str(p))
    assert r.returncode == 2 and r.stderr and r.stdout == "", (r.stdout, r.stderr)
    assert "Traceback" not in r.stderr
    assert _Door.seen == []


def test_cli_door_refusal_is_rc1(door, home, copy):
    r = _delete(door, home, copy, folder="Movies")
    assert r.returncode == 1 and "지켜보는 폴더가 아니다" in r.stderr and r.stdout == ""


@pytest.mark.parametrize("word,why,shown", [("differs", None, "달라서 남김"), ("failed", "io", "못 지움"),
                                             ("failed", "big", "못 지움")])
def test_cli_asks_again_after_unmet_end(door, home, copy, word, why, shown):
    base = _key(FOLDER, "v.mp4")
    assert _delete(door, home, copy).returncode == 0
    for n in range(2, 10):
        door.answer(word, **({"why": why} if why else {}))
        r = _delete(door, home, copy)
        assert r.stdout == "부탁했다 v.mp4\n", (n, r.stdout, r.stderr)
        assert door.keys()[-1] == f"{base}:{n}"
    door.answer(word, **({"why": why} if why else {}))
    r = _delete(door, home, copy)                          # 열쇠를 다 썼다 — 넣은 것이 없으니 1
    assert r.returncode == 1 and r.stdout == "" and len(door.keys()) == 9
    assert shown in r.stderr and "--key" in r.stderr and "v.mp4" in r.stderr
    assert _delete(door, home, copy, "--key", "mine").stdout == "부탁했다 v.mp4\n"


def test_cli_asks_again_after_phone_was_turned_off(door, home, copy):
    assert _delete(door, home, copy).returncode == 0
    door.off()
    r = _delete(door, home, copy)                          # 아직 꺼져 있다 — 넣을 곳이 없다고 말한다
    assert r.returncode == 1 and "지켜보는 폴더가 아니다" in r.stderr and r.stdout == ""
    door.beat(epoch="e2" * 8)
    r = _delete(door, home, copy)
    assert r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    assert door.keys() == [_key(FOLDER, "v.mp4"), _key(FOLDER, "v.mp4") + ":2"]
    r = _delete(door, home, copy)                          # 기다리는 것에서 멈춘다
    assert r.stdout == "이미 부탁했다 v.mp4 — 기다림\n" and len(door.keys()) == 2


@pytest.mark.parametrize("word,why,shown", [("deleted", None, "지움"), ("gone", None, "이미 없음"),
                                             ("failed", "restored", "못 지움 (되살린 파일이라 지우지 않았다)")])
def test_cli_stops_at_settled_end(door, home, copy, word, why, shown):
    assert _delete(door, home, copy).returncode == 0
    door.answer(word, **({"why": why} if why else {}))
    door.beat(names=())                                    # 다음 점검 — 폰의 목록에 그 파일이 없다
    r = _delete(door, home, copy)
    assert r.returncode == 0 and r.stdout == f"이미 부탁했다 v.mp4 — {shown}\n", (r.stdout, r.stderr)
    assert len(door.keys()) == 1


@pytest.mark.parametrize("word", ["deleted", "gone"])
def test_cli_asks_for_a_file_that_is_back_only_with_again(door, home, copy, word):
    base = _key(FOLDER, "v.mp4")
    assert _delete(door, home, copy, "--again").stdout == "부탁했다 v.mp4\n"      # 처음이면 --again 이 있어도 첫 열쇠다
    door.answer(word)
    r = _delete(door, home, copy, "--again")               # 목록에 없으면 --again 이어도 새로 부탁하지 않는다
    assert r.returncode == 0 and r.stdout.startswith("이미 부탁했다 v.mp4 — ") and door.keys() == [base], (r.stdout, r.stderr)
    door.beat()                                            # 같은 파일이 폰에 다시 생겼다 — 사람이 되돌려 놓은 것일 수 있다
    for _ in range(2):
        r = _delete(door, home, copy)
        assert r.returncode == 1 and r.stdout == "" and door.keys() == [base], (r.stdout, r.stderr)
        assert r.stderr == "앞서 지웠는데 폰에 같은 파일이 다시 있다 v.mp4 — 또 지우려면 --again 을 준다\n"
    r = _delete(door, home, copy, "--again")
    assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    assert door.keys() == [base, base + ":2"]
    door.answer("deleted")
    door.beat(names=())
    r = _delete(door, home, copy)                          # 지운 뒤 목록에 없다
    assert r.stdout == "이미 부탁했다 v.mp4 — 지움\n" and len(door.keys()) == 2
    door.beat()                                            # 또 생겼다 — 앞의 --again 이 다음 것까지 허락하지 않는다
    r = _delete(door, home, copy)
    assert r.returncode == 1 and "--again" in r.stderr and len(door.keys()) == 2


def _delete_then_put_back(door, home, copy, *first):
    assert _delete(door, home, copy, *first).returncode == 0
    door.answer("deleted")
    door.beat()                                            # 같은 파일이 폰에 다시 생겼다


def _refused(door, r, asks):
    assert r.returncode == 1 and r.stdout == "" and "--again" in r.stderr, (r.stdout, r.stderr)
    assert len(door.keys()) == asks


def test_cli_phone_flag_added_later_does_not_ask_twice(door, home, copy):
    _delete_then_put_back(door, home, copy)
    _refused(door, _delete(door, home, copy, "--phone", str(door.pid)), 1)
    r = _delete(door, home, copy, "--phone", str(door.pid), "--again")
    assert r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    assert door.keys()[-1] == _key(FOLDER, "v.mp4", str(door.pid))     # --phone 을 주면 폰 있는 줄에 넣는다
    door.answer("deleted")
    door.beat()
    _refused(door, _delete(door, home, copy), 2)           # 두 줄에 걸친 앞 부탁 — 가장 늦은 것이 「지움」이다


def test_cli_phone_flag_dropped_later_does_not_ask_twice(door, home, copy):
    _delete_then_put_back(door, home, copy, "--phone", str(door.pid))
    _refused(door, _delete(door, home, copy), 1)
    r = _delete(door, home, copy, "--again")
    assert r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    assert door.keys()[-1] == _key(FOLDER, "v.mp4")        # --phone 이 없으면 폰 없는 줄에 넣는다


@pytest.mark.parametrize("first,then", [(False, True), (True, False)])
def test_cli_restore_blocks_across_the_phone_flag(door, home, copy, first, then):
    flag = ("--phone", str(door.pid))
    assert _delete(door, home, copy, *(flag if first else ())).returncode == 0
    door.answer("deleted")
    _restore(door)
    door.beat()
    r = _delete(door, home, copy, *(flag if then else ()), "--again")
    assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 지움 (폰에서 되살렸다)\n", (r.stdout, r.stderr)
    assert len(door.keys()) == 1


def test_cli_same_file_on_two_phones_asks_each_once(door, home, copy):
    two = door.add_phone()
    two.beat()
    for pid in (door.pid, two.pid):
        r = _delete(door, home, copy, "--phone", str(pid))
        assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    door.answer("deleted")
    two.answer("deleted")
    for pid in (door.pid, two.pid):
        assert _delete(door, home, copy, "--phone", str(pid)).stdout.startswith("이미 부탁했다 v.mp4 — ")
    assert door.keys() == [_key(FOLDER, "v.mp4", str(p)) for p in (door.pid, two.pid)]


def test_cli_ask_without_the_flag_belongs_to_one_phone(door, home, copy):
    """폰 없는 줄의 부탁도 그 폰의 것만 본다 — 다른 폰의 「지움」은 이 폰의 새 부탁을 막지 않는다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    two = door.add_phone()
    two.beat()
    r = _delete(door, home, copy, "--phone", str(two.pid))
    assert r.stdout == "부탁했다 v.mp4\n" and len(door.keys()) == 2, (r.stdout, r.stderr)


@pytest.mark.parametrize("flag", [False, True])
def test_cli_relinked_phone_does_not_forget_a_deletion(door, home, copy, flag):
    """폰을 다시 이으면 번호가 바뀐다 — 끊긴 번호로 지운 기록도 되돌려 놓은 파일을 막는다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    applink.off(door.conn, door.pid)
    two = door.add_phone()
    two.beat()
    assert two.pid != door.pid
    more = ("--phone", str(two.pid)) if flag else ()
    _refused(door, _delete(door, home, copy, *more), 1)


def _relink(door):
    """폰을 다시 잇는다 — 번호가 바뀌고, 새 번호의 목록에 같은 파일이 있다."""
    applink.off(door.conn, door.pid)
    two = door.add_phone()
    two.beat()
    assert two.pid != door.pid
    return two


def _first(door, how):
    return ("--phone", str(door.pid)) if how == "phone" else ("--key", "mine")


@pytest.mark.parametrize("how", ["phone", "key"])
def test_cli_relinked_phone_reads_asks_outside_the_key_lines(door, home, copy, how):
    """`--phone 옛번호` 나 `--key` 로 지운 기록은 기본 열쇠 줄에 없다 — 그래도 되돌려 놓은 파일은 --again 이 있어야 한다."""
    assert _delete(door, home, copy, *_first(door, how)).returncode == 0
    door.answer("deleted")
    first = door.keys()
    two = _relink(door)
    for flag in ((), ("--phone", str(two.pid))):
        _refused(door, _delete(door, home, copy, *flag), 1)
    r = _delete(door, home, copy, "--again")
    assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n", (r.stdout, r.stderr)
    assert door.keys() == first + [_key(FOLDER, "v.mp4")]          # 새 열쇠를 고르는 법은 그대로다
    assert _delete(door, home, copy).stdout == "이미 부탁했다 v.mp4 — 기다림\n"


@pytest.mark.parametrize("how", ["phone", "key"])
def test_cli_restore_of_an_unlinked_number_needs_again_only(door, home, copy, how):
    assert _delete(door, home, copy, *_first(door, how)).returncode == 0
    door.answer("deleted")
    _restore(door)
    _relink(door)
    _refused(door, _delete(door, home, copy), 1)
    r = _delete(door, home, copy, "--again")
    assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n" and len(door.keys()) == 2, (r.stdout, r.stderr)


@pytest.mark.parametrize("restored", [False, True])
def test_cli_new_content_with_the_same_name_and_size_is_a_new_ask(door, home, copy, restored):
    """이름과 크기만 같고 속이 다른 새 파일이다 — 앞 파일의 「지움」으로 답하면 안 지운 것을 지웠다고 말한다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    if restored:
        _restore(door)
    with open(copy, "rb") as f:
        old = f.read()
    with open(copy, "wb") as f:
        f.write(bytes([old[0] ^ 1]) + old[1:])
    r = _delete(door, home, copy)
    assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n" and len(door.keys()) == 2, (r.stdout, r.stderr)
    door.beat()                                     # 새 파일이 목록에 올랐다
    r = _delete(door, home, copy)
    assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 기다림\n" and len(door.keys()) == 2, (r.stdout, r.stderr)


@pytest.mark.parametrize("how", ["phone", "key"])
def test_cli_restore_on_the_current_number_blocks_even_with_again(door, home, copy, how):
    assert _delete(door, home, copy, *_first(door, how)).returncode == 0
    door.answer("deleted")
    _restore(door)
    door.beat()
    r = _delete(door, home, copy, "--again")
    assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 지움 (폰에서 되살렸다)\n", (r.stdout, r.stderr)
    assert len(door.keys()) == 1


def test_cli_two_live_phones_without_the_flag_creates_nothing(door, home, copy):
    door.add_phone().beat()
    r = _delete(door, home, copy)
    assert r.returncode == 1 and r.stdout == "" and "phone" in r.stderr and door.keys() == [], (r.stdout, r.stderr)


@pytest.mark.parametrize("how,off", [("phone", False), ("key", False), ("key", True)])
def test_cli_another_linked_phone_does_not_need_again(door, home, copy, how, off):
    """이어져 있는 다른 폰의 「지움」은 남의 것이다 — 그 폰이 꺼져 있어도."""
    two = door.add_phone()
    two.beat()
    more = () if how == "phone" else ("--key", "mine")
    assert _delete(door, home, copy, "--phone", str(door.pid), *more).returncode == 0
    door.answer("deleted")
    if off:
        door.off()
    r = _delete(door, home, copy, "--phone", str(two.pid))
    assert r.returncode == 0 and r.stdout == "부탁했다 v.mp4\n" and len(door.keys()) == 2, (r.stdout, r.stderr)


def test_cli_explicit_key_says_the_file_is_back(door, home, copy):
    _delete_then_put_back(door, home, copy, "--key", "mine")
    r = _delete(door, home, copy, "--key", "mine")
    assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 지움 (폰에 같은 파일이 다시 있다)\n", (r.stdout, r.stderr)
    assert door.keys() == ["mine"]


def test_cli_again_stops_when_keys_are_spent(door, home, copy):
    for _ in range(9):
        assert _delete(door, home, copy, "--again").stdout == "부탁했다 v.mp4\n"
        door.answer("deleted")
        door.beat()
    r = _delete(door, home, copy, "--again")
    assert r.returncode == 1 and r.stdout == "" and "--key" in r.stderr and len(door.keys()) == 9


def test_cli_again_and_key_do_not_mix(door, home, copy):
    r = _delete(door, home, copy, "--again", "--key", "mine")
    assert r.returncode == 2 and r.stdout == "" and door.keys() == [] and _Door.seen == []


def _restore(door):
    rid = door.conn.execute("SELECT rid FROM phone_ask WHERE state='deleted' ORDER BY rowid DESC").fetchone()["rid"]
    phonefiles.done(door.conn, door.pid, {"restored": [{"id": rid, "at": dt.datetime.now().isoformat(timespec="seconds")}]})


@pytest.mark.parametrize("how", ["restored_at", "why"])
def test_cli_again_never_asks_for_a_restored_file(door, home, copy, how):
    assert _delete(door, home, copy).returncode == 0
    if how == "why":
        door.answer("failed", why="restored")
    else:
        door.answer("deleted")
        _restore(door)
    door.beat()                                            # 목록에 섞여 와도 되살린 파일은 부탁하지 않는다
    for extra in ((), ("--again",)):
        r = _delete(door, home, copy, *extra)
        assert r.returncode == 0 and r.stdout.startswith("이미 부탁했다 v.mp4 — ") and len(door.keys()) == 1, (r.stdout, r.stderr)


def test_cli_again_minds_a_restore_of_an_older_ask(door, home, copy):
    """첫 부탁으로 지운 것을 되살렸으면, 뒤 열쇠의 부탁이 어떻게 끝났든 새로 부탁하지 않는다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    door.beat()
    assert _delete(door, home, copy, "--again").stdout == "부탁했다 v.mp4\n"
    _restore(door)
    assert _delete(door, home, copy).stdout == "이미 부탁했다 v.mp4 — 기다림\n"       # 지금 도는 부탁은 그대로 말한다
    for word in ("failed", "differs"):
        door.conn.execute("UPDATE phone_ask SET state='wait', by_phone=0 WHERE key LIKE '%:2'")
        door.conn.commit()
        door.answer(word)
        r = _delete(door, home, copy, "--again")
        assert r.returncode == 0 and r.stdout == "이미 부탁했다 v.mp4 — 지움 (폰에서 되살렸다)\n" and len(door.keys()) == 2, (r.stdout, r.stderr)


@pytest.mark.parametrize("word,shown", [("deleted", "지움"), ("gone", "이미 없음")])
@pytest.mark.parametrize("key", [(), ("--key", "mine")])
def test_cli_says_when_the_list_cannot_confirm(door, home, copy, word, shown, key):
    unsure = " (지금 목록으로는 확인하지 못했다)"
    assert _delete(door, home, copy, *key).returncode == 0
    door.answer(word)

    def said():
        r = _delete(door, home, copy, *key)
        assert r.returncode == 0, r.stderr
        return r.stdout

    assert said() == f"이미 부탁했다 v.mp4 — {shown}{unsure}\n"      # 결과를 받은 뒤의 새 목록이 아직 안 왔다
    door.beat(names=())
    assert said() == f"이미 부탁했다 v.mp4 — {shown}\n"
    door.beat(names=(), state="noaccess")                  # 폴더를 못 읽는다
    assert said() == f"이미 부탁했다 v.mp4 — {shown}{unsure}\n"
    door.beat(names=())
    assert said() == f"이미 부탁했다 v.mp4 — {shown}\n"
    door.beat(names=(), folder="Movies", fid="f2" * 8)     # 그 폴더를 더는 지켜보지 않는다
    assert said() == f"이미 부탁했다 v.mp4 — {shown}{unsure}\n"
    door.off()
    assert said() == f"이미 부탁했다 v.mp4 — {shown}{unsure}\n"


def test_cli_unsure_is_only_for_deleted_and_gone(door, home, copy):
    assert _delete(door, home, copy, "--key", "mine").returncode == 0
    door.off()
    assert _delete(door, home, copy, "--key", "mine").stdout == "이미 부탁했다 v.mp4 — 못 지움 (폰에서 껐다)\n"


def test_cli_back_file_must_match_name_size_and_phone(door, home, copy, tmp_path):
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    other = tmp_path / "v.mp4"
    other.write_bytes(DATA)
    door.beat(names=("w.mp4",))                            # 이름이 다르다
    assert _delete(door, home, copy).stdout == "이미 부탁했다 v.mp4 — 지움\n"
    door.beat(names=("v.mp4",), size=len(DATA) + 1)        # 크기가 다르다
    assert _delete(door, home, copy).stdout == "이미 부탁했다 v.mp4 — 지움\n"
    door.beat(names=("v.mp4",))
    assert _delete(door, home, copy, "--key", "mine").returncode == 0 and door.keys()[-1] == "mine"
    door.answer("deleted")
    door.beat(names=("v.mp4",), epoch="e2" * 8, fid="f2" * 8)
    r = _delete(door, home, copy, "--key", "mine")         # 열쇠를 직접 주면 다시 부탁하지 않는다
    assert r.stdout == "이미 부탁했다 v.mp4 — 지움 (폰에 같은 파일이 다시 있다)\n" and len(door.keys()) == 2


def test_cli_back_file_is_looked_up_on_the_named_phone(door, home, copy):
    pid = str(door.pid)
    assert _delete(door, home, copy, "--phone", pid).returncode == 0
    door.answer("deleted")
    door.beat(names=())
    two = door.add_phone()                                 # 다른 폰에는 같은 파일이 있다
    two.beat()
    r = _delete(door, home, copy, "--phone", pid)
    assert r.stdout == "이미 부탁했다 v.mp4 — 지움\n", (r.stdout, r.stderr)
    looked = [s["path"] for s in _Door.seen if "phone-files" in s["path"]]
    assert looked and f"phone={pid}" in looked[-1] and len(door.keys()) == 1


def test_cli_cannot_check_the_list_is_rc1(door, home, copy, monkeypatch):
    """목록을 못 읽으면 「지움」이라고 말하지 않는다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(tooldoor, "phone_files", boom)
    r = _delete(door, home, copy)
    assert r.returncode == 1 and r.stdout == "" and r.stderr


def test_cli_cannot_read_the_earlier_asks_is_rc1(door, home, copy, monkeypatch):
    """지난 부탁 목록을 못 읽으면 새로 부탁하지 않는다."""
    real = tooldoor.phone_deletes

    def boom(conn, tool, query):
        if not (query or {}).get("key"):
            raise RuntimeError("x")
        return real(conn, tool, query)

    monkeypatch.setattr(tooldoor, "phone_deletes", boom)
    r = _delete(door, home, copy)
    assert r.returncode == 1 and r.stdout == "" and r.stderr and door.keys() == [], (r.stdout, r.stderr)


def test_cli_explicit_key_never_asks_again(door, home, copy):
    assert _delete(door, home, copy, "--key", "mine").returncode == 0
    door.answer("differs")
    r = _delete(door, home, copy, "--key", "mine")
    assert r.stdout == "이미 부탁했다 v.mp4 — 달라서 남김\n" and door.keys() == ["mine"]


def test_cli_restored_is_told(door, home, copy):
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    rid = door.conn.execute("SELECT rid FROM phone_ask").fetchone()["rid"]
    phonefiles.done(door.conn, door.pid, {"restored": [{"id": rid, "at": dt.datetime.now().isoformat(timespec="seconds")}]})
    assert _delete(door, home, copy).stdout == "이미 부탁했다 v.mp4 — 지움 (폰에서 되살렸다)\n"
    r = run(door.base, "phone-results", tool_token=door.token, home=home)
    assert r.stdout == f"지움  {FOLDER}/v.mp4  폰에서 되살렸다\n", r.stderr


def test_cli_phone_results(door, home, copy):
    assert _delete(door, home, copy).returncode == 0
    door.answer("failed", why="big")
    assert _delete(door, home, copy, "--name", "w.mp4").returncode == 0
    r = run(door.base, "phone-results", tool_token=door.token, home=home)
    assert r.stdout == (f"기다림  {FOLDER}/w.mp4\n"
                        f"못 지움  {FOLDER}/v.mp4  파일이 커서 다 재지 못했다\n"), (r.stdout, r.stderr)
    r = run(door.base, "phone-results", "--state", "failed", "--json", tool_token=door.token, home=home)
    assert [d["name"] for d in json.loads(r.stdout)["deletes"]] == ["v.mp4"]
    r = run(door.base, "phone-results", "--key", _key(FOLDER, "w.mp4"), tool_token=door.token, home=home)
    assert r.stdout == f"기다림  {FOLDER}/w.mp4\n"
    assert run(door.base, "phone-results", "--state", "x", tool_token=door.token, home=home).returncode == 2


def test_cli_phone_files(door, home):
    door.beat(names=("v.mp4", "줄\n바꿈.mp4"), epoch="e2" * 8, fid="f2" * 8)
    r = run(door.base, "phone-files", tool_token=door.token, home=home)
    assert r.returncode == 0, r.stderr
    head, *files = r.stdout.splitlines()
    assert head.startswith(f"# {FOLDER}  보인다  마지막으로 알린 때 ") and head.endswith(f"폰 {door.pid} 내 폰")
    assert [f.split("  ")[:3] for f in files] == [[FOLDER, "v.mp4", str(len(DATA))], [FOLDER, "줄?바꿈.mp4", str(len(DATA))]]
    assert all(len(f.split("  ")) == 4 for f in files)
    r = run(door.base, "phone-files", "--folder", FOLDER, "--phone", str(door.pid), "--json", tool_token=door.token, home=home)
    assert json.loads(r.stdout)["phones"][0]["folders"][0]["count"] == 2
    assert "folder=DCIM%2FCamera" in _Door.seen[-1]["path"] and f"phone={door.pid}" in _Door.seen[-1]["path"]
    r = run(door.base, "phone-files", "--folder", "Movies", tool_token=door.token, home=home)
    assert "지켜보는 폴더 없음" in r.stdout
    door.off()
    r = run(door.base, "phone-files", tool_token=door.token, home=home)
    assert r.stdout.startswith(f"# 폰 {door.pid} 내 폰  꺼짐") and len(r.stdout.splitlines()) == 1


def test_cli_phone_files_says_when_list_is_incomplete(door, home):
    """폰이 말한 수와 보이는 파일 수가 다르면 말한다 — 안 보이는 파일이 「없다」로 읽히지 않게."""
    phonefiles.beat(door.conn, door.pid, {"epoch": EPOCH, "folders": [
        {"id": FID, "path": FOLDER, "types": ["mp4"], "keep": True, "state": "ok", "n": 5, "fp": "a" * 64}]})
    r = run(door.base, "phone-files", tool_token=door.token, home=home)
    assert "폰의 지금 목록과 다를 수 있다(폰이 말한 수 5, 여기 보이는 목록 1) — 다음 점검 뒤 맞춰진다" in r.stdout.splitlines()[0]
    phonefiles.beat(door.conn, door.pid, {"epoch": EPOCH, "folders": [
        {"id": FID, "path": FOLDER, "types": ["mp4"], "keep": True, "state": "ok", "n": 1, "fp": "b" * 64}]})
    r = run(door.base, "phone-files", tool_token=door.token, home=home)      # 수는 같아도 지금 것이 아니다
    assert "(폰이 말한 수 1, 여기 보이는 목록 1)" in r.stdout.splitlines()[0]
    door.beat(state="noaccess")
    head = run(door.base, "phone-files", tool_token=door.token, home=home).stdout.splitlines()[0]
    assert "파일 접근이 꺼졌다  아래는 앞서 받은 목록이다" in head and "맞춰진다" not in head
    door.beat()
    assert "목록" not in run(door.base, "phone-files", tool_token=door.token, home=home).stdout.splitlines()[0]


def test_cli_phone_level_commands(stub, home):
    S, base = stub
    S.reply = (201, {"name": "n1", "scope": "read", "phone": "delete", "token": "RAW"}, {})
    assert run(base, "add", "n1", "--scope", "read", "--phone", "delete", home=home).returncode == 0
    assert "phone=delete" in S.seen[-1]["body"]
    assert run(base, "add", "n2", "--scope", "read", home=home).returncode == 0
    assert "phone=off" in S.seen[-1]["body"]
    S.reply = (200, {"name": "n1", "phone": "list"}, {})
    r = run(base, "phone", "n1", "list", home=home)
    assert r.returncode == 0 and "n1" in r.stdout and "list" in r.stdout, r.stderr
    assert S.seen[-1]["path"] == "/api/tooltoken/phone" and S.seen[-1]["headers"]["X-Watchdog-Token"] == "shared-secret"
    assert run(base, "phone", "n1", "all", home=home).returncode == 2
    S.reply = (200, {"tools": [{"name": "n1", "scope": "read", "phone": "list", "on": True, "last_at": "",
                                "today_issues": 0, "today_notes": 0, "today_deletes": 3}]}, {})
    r = run(base, "list", home=home)
    assert "폰 list" in r.stdout and "지우기 3" in r.stdout


def test_cli_reports_the_newest_ask_not_an_older_deleted(door, home, copy):
    """첫 열쇠가 「지움」이어도 뒤 열쇠의 부탁이 지면 「지움」이라고 말하지 않는다."""
    assert _delete(door, home, copy).returncode == 0
    door.answer("deleted")
    door.beat()
    assert _delete(door, home, copy, "--again").stdout == "부탁했다 v.mp4\n" and len(door.keys()) == 2
    door.off()                                             # 둘째 부탁이 닫히고 목록도 사라진다
    r = _delete(door, home, copy)
    assert r.returncode == 1 and r.stdout == "" and "지켜보는 폴더가 아니다" in r.stderr, (r.stdout, r.stderr)
    door.beat(names=("w.mp4",), epoch="e2" * 8)
    door.beat(names=(), epoch="e2" * 8)
    r = _delete(door, home, copy)                          # 다시 켰다 — 목록에 없어도 다음 열쇠로 묻는다
    assert r.stdout == "부탁했다 v.mp4\n" and door.keys()[-1].endswith(":3"), (r.stdout, r.stderr)
    r = _delete(door, home, copy)
    assert r.stdout == "이미 부탁했다 v.mp4 — 기다림\n", (r.stdout, r.stderr)

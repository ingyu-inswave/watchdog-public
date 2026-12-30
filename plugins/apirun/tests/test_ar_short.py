"""상자 없는 짧은 부름(`ar_short`, 이슈 #20643) — 날소켓으로 답하는 가짜 추론 서버에 물려 답, 까닭, 멈춤, 장부의 줄을 잰다."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)                 # 핵심

import ar_driver  # noqa: E402
import ar_ledger  # noqa: E402
import ar_relay  # noqa: E402
import ar_day  # noqa: E402
import ar_helpers  # noqa: E402
import ar_rest  # noqa: E402
import ar_short  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402

KEY = "sk-short/key+77"
USE = {"prompt_tokens": 1000, "completion_tokens": 200, "prompt_tokens_details": {"cached_tokens": 400}}


def http(code=200, body=b"", *, length=None, **headers):
    """응답 하나의 바이트. `length` 는 실제와 다른 길이를 말할 때."""
    body = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body).encode()
    head = {"Content-Type": "application/json", "Content-Length": len(body) if length is None else length, **headers}
    return (f"HTTP/1.1 {code} X\r\n" + "".join(f"{k.replace('_', '-')}: {v}\r\n" for k, v in head.items()) + "\r\n").encode() + body


def chat(content="답이다", finish="stop", usage=USE, **message):
    return {"choices": [{"message": {"role": "assistant", "content": content, **message}, "finish_reason": finish}],
            **({"usage": usage} if usage else {})}


class Server:
    """요청을 다 읽고 `reply` 의 바이트를 보낸다. `reply` 가 함수면 소켓을 넘긴다."""

    def __init__(self):
        self.reply, self.seen = http(body=chat()), []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.base = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        with c:
            try:
                got = b""
                while b"\r\n\r\n" not in got:
                    if not (d := c.recv(65536)):
                        return
                    got += d
                head, _, body = got.partition(b"\r\n\r\n")
                line, *rest = head.decode().split("\r\n")
                h = {k.lower(): v for k, v in (x.split(": ", 1) for x in rest)}
                while len(body) < int(h["content-length"]):
                    body += c.recv(65536)
                self.seen.append((line, h, json.loads(body)))
                c.sendall(self.reply) if isinstance(self.reply, bytes) else self.reply(c)
            except OSError:
                pass


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    """곳의 쉼(`ar_rest`)은 상태 뿌리에 선다. 안 가르면 운영 관제소의 것을 읽고 쓴다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """곳 하나(`lab`)가 가짜 서버를 가리키는 관제소. `lab.site(글)` 로 칸을 더한다."""
    srv = Server()
    key = tmp_path / "key"
    key.write_text(KEY)
    key.chmod(0o600)

    def site(more="", base=srv.base):
        f = tmp_path / f"site{len(list(tmp_path.iterdir()))}.toml"       # 같은 이름을 바로 고쳐 쓰면 `sitecfg` 가 읽어 둔 것을 준다
        f.write_text(f'[plugins.apirun.places.lab]\nbase_url = "{base}/v1"\nmodels = ["org/fast"]\nkey_file = "{key}"\n'
                     f'price = {{ in = 2.0, out = 10.0, cached = 0.5 }}\n{more}', encoding="utf-8")
        monkeypatch.setenv("WATCHDOG_SITE", str(f))
    site()
    srv.site, srv.key = site, key
    conn = tracker.connect()
    conn.executescript(ar_ledger.SQL)
    conn.close()
    ar_helpers.api_specs()
    monkeypatch.setattr(ar_short, "_BOOK", ar_ledger.Ledger())
    yield srv
    srv.sock.close()


def ask(timeout=10, effort=None, what="triage", model="lab/org/fast"):
    return ar_driver.ApiDriver().short("규칙", "이슈 글", what=what, model=model, effort=effort, timeout=timeout)


def rows():
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM llm_call ORDER BY id")]
    finally:
        conn.close()


# ── 되는 부름 ────────────────────────────────────────────────────────────

def test_answer_and_one_ledger_line(lab):
    lab.reply = http(body=chat("답\n둘째 줄", reasoning_content="속생각", reasoning="속생각"), X_Generation_Id="gen-1")
    got = ask()
    assert got[:3] == ("답\n둘째 줄", "", "") and got.cost_usd == pytest.approx(0.0034) and type(got.ms) is int
    ((line, h, body),) = lab.seen
    assert line == "POST /v1/chat/completions HTTP/1.1" and h["authorization"] == "Bearer " + KEY
    assert body == {"model": "org/fast", "stream": False, "messages": [{"role": "system", "content": "규칙"},
                                                                       {"role": "user", "content": "이슈 글"}]}
    (r,) = rows()
    assert (r["sid"], r["place"], r["model"], r["code"], r["src"], r["why"], r["gen"]) == ("short:triage", "lab", "org/fast", 200, "rate", "", "gen-1")
    assert (r["tok_in"], r["tok_cached"], r["tok_out"], r["usd"]) == (1000, 400, 200, got.cost_usd)


def test_effort_and_extra_follow_the_place(lab):
    lab.site('efforts = ["low", "high"]\nextra = { stream = true, provider = { only = ["a"] } }\n')
    assert ask(effort="max", what="summary").body == "답이다"
    body = lab.seen[0][2]
    assert body["reasoning_effort"] == "high" and body["provider"] == {"only": ["a"]}
    assert body["stream"] is False                      # 스트리밍으로 오면 한 덩이로 읽지 못한다
    assert rows()[0]["sid"] == "short:summary"


def test_bill_and_unknown_cost(lab):
    lab.reply = http(body=chat(usage={**USE, "cost": 0.02}))
    assert ask().cost_usd == 0.02
    lab.reply = http(body=chat(usage=None))
    got = ask()
    assert got.body == "답이다" and got.cost_usd is None and rows()[1]["why"] == "nousage"


def test_content_in_parts(lab):
    lab.reply = http(body=chat([{"type": "thinking", "text": "속"}, {"type": "text", "text": "가"}, {"type": "text", "text": "나"}]))
    assert ask().body == "가나"


# ── 다음 부름도 질 것 ────────────────────────────────────────────────────

@pytest.mark.parametrize("code", [401, 402, 404, 429])
def test_these_codes_stop_the_run(lab, code):
    lab.reply = http(code, {"error": {"message": "서버의  까닭"}})
    got = ask()
    assert got.body == "" and got.stop == got.error and f"HTTP {code}" in got.error and "\n" not in got.error
    assert ("서버의 까닭" in got.error) == (code != 401)
    (r,) = rows()
    assert (r["code"], r["why"], r["usd"], got.cost_usd) == (code, "fail", None, None) and len(lab.seen) == 1


def test_a_403_fails_that_call_only(lab):
    lab.reply = http(403, {"error": {"message": "input was flagged"}})
    got = ask()
    assert "HTTP 403" in got.error and "flagged" in got.error and got.stop == ""


def test_redirect_is_refused_and_not_followed(lab):
    other = Server()
    lab.reply = http(302, Location=other.base + "/v1/chat/completions")
    got = ask()
    assert "다른 주소로 넘겼다" in got.stop and "HTTP 302" in got.stop and got.error == got.stop
    assert not other.seen and len(lab.seen) == 1 and rows()[0]["why"] == "fail"
    other.sock.close()


def test_no_place_no_key_and_no_server_leave_no_line(lab):
    assert "모르는 모델" in ask(model="none/x").stop
    lab.key.unlink()
    assert "키 파일이 없다" in ask().stop
    lab.key.write_text(KEY)
    lab.key.chmod(0o600)
    lab.site(base="http://127.0.0.1:9")
    got = ask()
    assert "연결하지 못했다" in got.stop and got.error == got.stop and got.cost_usd is None
    assert not lab.seen and rows() == []


def test_connect_that_never_ends_is_given_up(lab, monkeypatch):
    """이름 찾기와 TLS 악수에는 시한이 없다. 늦게 이어져도 요청은 떠나지 않는다."""
    gate, real, done = threading.Event(), ar_relay.dial, threading.Event()

    def slow(place):
        gate.wait(10)
        up = real(place)
        close = up.close
        up.close = lambda: (close(), done.set())
        return up
    monkeypatch.setattr(ar_relay, "dial", slow)
    t0 = time.monotonic()
    got = ask(timeout=0.5)
    assert time.monotonic() - t0 < 2 and "연결하지 못했다" in got.stop
    gate.set()
    assert done.wait(5) and not lab.seen and rows() == []


# ── 그 부름만 진 것 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("reply, said", [
    (http(500, "<html>오류 화면</html>", Content_Type="text/html"), "오류로 답했다(HTTP 500)"),
    (http(503, "잠깐 쉰다", Content_Type="text/plain"), "HTTP 503) — 잠깐 쉰다"),
    (http(400, {"error": {"message": "너무 길다"}}), "HTTP 400) — 너무 길다"),
    (http(body=chat("")), "답이 비었다"),
    (http(body=chat(None, reasoning_content="생각만 했다")), "답이 비었다"),
    (http(body={"choices": []}), "답이 비었다"),
    (http(body="[" * 100000), "JSON 객체가 아니다"),
    (http(body="여기는 다른 서버다"), "JSON 객체가 아니다"),
    (http(body=[1]), "JSON 객체가 아니다"),
    (http(body=chat("반쯤", finish="length")), "길이 상한에서 잘렸다"),
    (http(body=chat("반쯤", finish="content_filter")), "내용 거름"),
    (http(body={"error": {"message": "제공자가 졌다"}}), "제공자가 졌다"),
    (http(body=chat(), length=9999), "받다 끊겼다"),
    (http(body=chat(), Content_Encoding="gzip"), "압축한 답"),
    (b"", "받다 끊겼다"),
])
def test_these_fail_only_this_call(lab, reply, said):
    lab.reply = reply
    got = ask()
    assert got.body == "" and said in got.error and got.stop == ""
    assert got.error.startswith("API 서버 「lab」") and "<" not in got.error and "생각만" not in got.error
    assert len(rows()) == len(lab.seen) == 1            # 한 번만 부르고 한 줄만 적는다


def test_error_inside_a_200_keeps_its_code(lab):
    lab.reply = http(body={"error": {"message": "돈이 없다", "code": 402}})
    got = ask()
    assert "HTTP 402" in got.stop and "돈이 없다" in got.stop and rows()[0]["why"] == "fail"


def test_answer_cut_by_length_still_costs(lab):
    lab.reply = http(body=chat("반쯤", finish="length"))
    got = ask()
    assert got.error and got.cost_usd == pytest.approx(0.0034) and rows()[0]["src"] == "rate"


def test_too_big_an_answer(lab, monkeypatch):
    monkeypatch.setattr(ar_short, "ANSWER_MAX", 2000)

    def endless(c):
        c.sendall(b"HTTP/1.1 200 X\r\nContent-Type: application/json\r\n\r\n")
        while True:
            c.sendall(b" " * 1000)
    lab.reply = endless
    got = ask()
    assert "상한" in got.error and got.stop == "" and rows()[0]["why"] == "fail"


@pytest.mark.parametrize("head", [b"HTTP/1.1 200 X\r\nX-A: ", http(200, length=500000), http(402, length=500000), b""])
def test_dripping_server_ends_at_the_deadline(lab, head):
    """바이트가 이어지면 읽을 때마다의 시한은 걸리지 않는다."""
    gone = threading.Event()

    def drip(c):
        try:
            c.sendall(head)
            while True:
                if head:
                    c.sendall(b"a")
                elif not c.recv(1):
                    raise OSError
                time.sleep(0.02)
        except OSError:
            gone.set()
            raise
    lab.reply = drip
    t0 = time.monotonic()
    got = ask(timeout=1)
    assert time.monotonic() - t0 < 1.5 and gone.wait(5)        # 서버 쪽 연결도 끊는다
    if b"402" in head:
        assert "HTTP 402" in got.stop                         # 거절인 줄은 머리만 보고도 안다
    else:
        assert "1초 안에" in got.error and got.stop == ""
    (r,) = rows()
    assert r["why"] == "fail" and r["usd"] is None


# ── 키와 장부 ────────────────────────────────────────────────────────────

def _wide(s):
    return "\u200b".join(s)


@pytest.mark.parametrize("code", [400, 401, 402, 500])
@pytest.mark.parametrize("said", [
    f"나쁜 키 {KEY} 다", json.dumps({"error": {"message": f"나쁜 키 {KEY} 다"}}),
    json.dumps({"error": {"message": f"나쁜 키 {KEY} 다"}}).replace("sk-", "\\u0073k-"),      # 풀어야 보이는 꼴
    json.dumps({"error": {"message": f"나쁜 키 {_wide(KEY)} 다"}}),                           # 다듬으면 이어지는 꼴
    json.dumps({"error": {"message": "x" * (ar_short.QUOTE_MAX - 5) + KEY}}),                # 자르는 자리에 걸친 꼴
])
def test_key_never_reaches_the_reason(lab, code, said):
    lab.reply = http(code, said, X_Generation_Id=KEY)
    got = ask()
    assert got.error and "sk-sh" not in repr(got).replace("\u200b", "") and "sk-sh" not in repr(rows()).replace("\u200b", "")


def test_key_is_removed_from_the_answer_and_bad_text_is_mended(lab):
    lab.reply = http(body=chat(f"답 {KEY} \ud800 끝"))
    got = ask()
    assert got.body == "답 *** ? 끝" and got.body.encode()


def test_ledger_trouble_never_fails_the_call(lab, monkeypatch, capsys):
    real, broken = tracker.connect, [True]

    def connect():
        if broken:
            raise RuntimeError("잠겼다")
        return real()
    monkeypatch.setattr(ar_short, "_BOOK", ar_ledger.Ledger(connect))
    assert ask().body == "답이다" and "장부에 1줄" in (err := capsys.readouterr().err) and KEY not in err
    broken.clear()
    assert ask().body == "답이다" and len(rows()) == 2          # 다음 부름이 밀린 줄까지 적는다


def test_locked_ledger_does_not_hold_the_answer(lab, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(ar_short, "_BOOK", ar_ledger.Ledger(lambda: gate.wait(10) and tracker.connect()))
    t0 = time.monotonic()
    assert ask(timeout=2).body == "답이다" and time.monotonic() - t0 < 1.5
    gate.set()
    assert ar_short._BOOK.last(5) == 0


def test_surprise_is_a_reason_not_a_throw(lab, monkeypatch):
    monkeypatch.setattr(ar_relay, "model_body", lambda *a, **k: 1 / 0)
    got = ask()
    assert isinstance(got, driver.Short) and "ZeroDivisionError" in got.error and got.stop == "" and got.body == ""


def test_batch_process_writes_the_ledger_before_the_console_does(lab, tmp_path):
    """분류 배치는 콘솔 밖 프로세스다. 장부의 표가 아직 없는 관제소에서도 제안과 금액이 남는다."""
    say = {"size": "M", "owner_hint": "claude", "deps": [], "reason": "코드 일"}
    lab.reply = http(body=chat(json.dumps(say)))
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env |= {"HOME": str(tmp_path), "WATCHDOG_HOME": str(tmp_path / "wd"), "WATCHDOG_TRACKER_DB": str(tmp_path / "fresh.db"),
            "WATCHDOG_PLUGINS": "apirun", "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"], "PYTHONPATH": _WD}
    code = """if 1:
        import json, defaults, issue_triage, tracker
        c = tracker.connect()
        defaults.put(c, "driver.on", "api")
        iid = tracker.create(c, "일", size="L")
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='llm_call'").fetchone()
        why = issue_triage.run_job(iid)
        c = tracker.connect()
        r = tracker.get(c, iid)
        print(json.dumps([why, r["size"], r["owner_hint"], [tuple(x) for x in c.execute("SELECT sid, code, usd FROM llm_call")]]))"""
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=_WD, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    assert json.loads(p.stdout.splitlines()[-1]) == ["", "M", "claude", [["short:triage", 200, pytest.approx(0.0034)]]], p.stderr


def test_a_resting_place_stops_the_run_without_a_call(lab, monkeypatch):
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **kw: True)
    assert ar_rest.start("lab", "추론 서버가 HTTP 500 으로 답했다")
    got = ask()
    assert got.body == "" and "까지 쉰다" in got.stop and got.error == got.stop and lab.seen == [] and rows() == []
    later = time.time() + ar_rest.REST_SEC + 1
    monkeypatch.setattr(ar_rest, "clock", lambda: later)
    assert ask().body == "답이다" and ar_rest.noted("rest") == {}


def test_a_spent_day_stops_the_run_without_a_call(lab, monkeypatch):
    told = []
    monkeypatch.setattr(ar_rest, "tell", lambda title, body, *a, **kw: told.append(body) or True)
    monkeypatch.setattr(ar_day, "_SEEN", ("", 0.0))
    lab.reply = http(body=json.dumps({"choices": [{"message": {"content": "답"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 1.5}}).encode())
    assert ask().body == "답" and len(told) == 1                # 이 부름으로 넘었다
    got = ask()
    assert got.body == "" and "하루 금액 1달러에 닿았다" in got.stop and got.error == got.stop and len(lab.seen) == len(rows()) == 1 and len(told) == 1

"""사진을 올리는 브라우저의 길(`photonote`, 이슈 #20792) — 라우트와 제공자 `photo_note` 로의 넘기기. 제공자는 늘 대역이다."""
import errno
import json

import pytest

import auth
import console
import photonote
import plugin_registry
import share_page
from helpers import LiveConsole

PID = "a" * 32
SHOT = f"/app/share/photo/{PID}/2"
COMMIT = f"/app/share/photo/{PID}"
ROW = {"to": "meet:wait", "ic": "hourglass_top", "t": "<b>회의", "sub": "아직 & 없다", "tm": "15:02"}


class _Refused(Exception):
    code, word, message, extra = 415, "shot", "사진 2 은 깨졌다", {"n": 2}


class _Note:
    def __init__(self):
        self.calls, self.boom = [], None

    def _seen(self, *call):
        self.calls.append(call)
        if self.boom:
            raise self.boom

    def rows(self, at):
        self._seen("rows", at)
        return [ROW]

    def find(self, q):
        self._seen("find", q)
        return [ROW]

    def put(self, pid, n, data, at):
        self._seen("put", pid, n, data, at)

    def commit(self, pid, to, src):
        self._seen("commit", pid, to, src)
        return {"ok": True, "go": "/meetings/x", "line": "회의록에 붙었다"}


@pytest.fixture
def note(monkeypatch):
    fake = _Note()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "photo_note", fake)
    return fake


def post(c, path, body=b"", token=True, **headers):
    head = {"Content-Type": "application/octet-stream", **({"X-Watchdog-Token": auth.page_token()} if token else {}), **headers}
    code, _head, text = c.request("POST", path, head, body)
    return code, json.loads(text) if text.startswith("{") else text


def commit(c, **body):
    return post(c, COMMIT, json.dumps(body).encode())


def test_shot_and_commit_reach_the_provider(note):
    with LiveConsole() as c:
        assert post(c, SHOT + "?at=2026-01-02T03:04:05", b"\xff\xd8\x00") == (200, {"ok": True})
        assert commit(c, to="memo", src="share") == (200, {"ok": True, "go": "/meetings/x", "line": "회의록에 붙었다"})
    assert note.calls == [("put", PID, 2, b"\xff\xd8\x00", "2026-01-02T03:04:05"), ("commit", PID, "memo", "share")]


def test_wrong_token_is_refused_before_the_provider(note):
    with LiveConsole() as c:
        assert post(c, SHOT, b"x", token=False)[0] == 403
        assert post(c, COMMIT, b"{}", token=False)[0] == 403
    assert note.calls == []


def test_wrong_token_is_refused_before_the_body_is_read(note):
    """길이만 크게 알리고 본문은 안 보낸다 — 본문을 먼저 읽는 콘솔이면 답이 안 온다."""
    with LiveConsole() as c:
        for path, size in ((SHOT, photonote.SHOT_MAX), (COMMIT, photonote.COMMIT_MAX)):
            assert post(c, path, token=False, **{"Content-Length": str(size)})[0] == 403
    assert note.calls == []


def test_limits_and_bad_ids(note):
    with LiveConsole() as c:
        assert post(c, SHOT, **{"Content-Length": str(photonote.SHOT_MAX + 1)})[0] == 413
        assert post(c, "/app/share/photo/" + "1" * 20 + "/1", b"x")[0] == 404
        assert post(c, "/app/share/photo/" + "1" * 20, b"{}")[0] == 404
    assert note.calls == []
    assert console.post_max_bytes(SHOT) == 20 * 1024 * 1024 and console.post_max_bytes(COMMIT) == photonote.COMMIT_MAX


def test_commit_body_must_be_two_words(note):
    with LiveConsole() as c:
        for body in (b"nope", b"[]", json.dumps({"to": 1, "src": "share"}).encode()):
            assert post(c, COMMIT, body)[1]["error"] == "input"
    assert note.calls == []


def test_refusal_keeps_its_fields(note):
    note.boom = _Refused()
    with LiveConsole() as c:
        assert post(c, SHOT, b"x") == (415, {"error": "shot", "message": "사진 2 은 깨졌다", "n": 2})


@pytest.mark.parametrize("boom, code, word", [(OSError(errno.ENOSPC, "x"), 507, "disk"), (RuntimeError("비밀 제목"), 500, "fail")])
def test_failures_are_json_without_their_words(note, capsys, boom, code, word):
    note.boom = boom
    got, obj = photonote.commit(COMMIT, b'{"to":"memo","src":"file"}')
    assert (got, obj["error"]) == (code, word)
    assert "비밀 제목" not in capsys.readouterr().err + obj["message"]


def test_without_a_provider_uploads_are_off_and_meets_is_empty(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "photo_note", raising=False)
    with LiveConsole() as c:
        for path, body in ((SHOT, b"x"), (COMMIT, b'{"to":"memo","src":"file"}')):
            code, obj = post(c, path, body)
            assert (code, obj["error"]) == (409, "off")
        assert c.get("/app/share/meets?at=x") == (200, "")
    assert photonote.find("회의") == []


def test_meets_renders_the_rows_like_the_other_groups(note):
    with LiveConsole() as c:
        code, html = c.get("/app/share/meets?at=2026-01-02T15:02:00")
    assert code == 200 and note.calls == [("rows", "2026-01-02T15:02:00")]
    assert html == share_page.meet_group([ROW])
    assert '<h2 class="sh-gh">회의</h2><button type="button" class="sh-row" data-to="meet:wait" data-k="meet">' in html
    assert "&lt;b&gt;회의" in html and "아직 &amp; 없다" in html and '<span class="sh-tm">15:02</span>' in html
    assert share_page.meet_group([]) == ""


def test_meets_failure_is_empty(note):
    note.boom = RuntimeError("비밀 제목")
    assert photonote.meets("") == (500, "")
    assert photonote.find("x") == []


def test_the_near_search_is_logged_without_its_words(tmp_path, monkeypatch, capfd):
    """옮기기 창의 찾는 글은 회의 제목이다(이슈 #20792) — 감사 로그에 질의를 적지 않는다."""
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        c.get("/photos/near?id=" + "a" * 32 + "&q=%EA%B0%80%EC%98%A8")
    said = log.read_text(encoding="utf-8")
    assert "GET /photos/near " in said and "q=" not in said and "%EA" not in said + capfd.readouterr().err

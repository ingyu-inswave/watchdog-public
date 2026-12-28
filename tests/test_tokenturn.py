"""토큰 바꾸기(이슈 #20757) — 파일을 갈아 끼우는 `tokenturn.turn` 과 `POST /api/door/rotate`.

값을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다 — 실패 글에 값이 찍히지 않게."""
import json
import os
import re
import stat

import pytest

import console
import devdoor
import tokenturn
from test_door_gate import FILE_TOKEN, _oplog, door, stand  # noqa: F401 — 픽스처

OLD = "old-token-value"


@pytest.fixture
def tok(tmp_path):
    d = tmp_path / "home"
    d.mkdir()
    p = d / "token"
    p.write_text(OLD + "\n", encoding="utf-8")
    p.chmod(0o644)
    return p


def _left(p):
    return sorted(os.listdir(p.parent))


def test_turn_writes_a_new_value_of_the_same_shape(tok):
    tokenturn.turn(str(tok))
    raw = tok.read_text(encoding="utf-8")
    ok = bool(re.fullmatch(r"[A-Za-z0-9_-]{32}\n", raw)) and OLD not in raw
    assert ok
    assert stat.S_IMODE(tok.stat().st_mode) == 0o600 and _left(tok) == ["token"]


@pytest.mark.parametrize("where", ["replace", "fsync", "fchmod"])
def test_a_failure_before_the_swap_keeps_the_old_value(tok, monkeypatch, where):
    def boom(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(os, where, boom)
    with pytest.raises(OSError):
        tokenturn.turn(str(tok))
    assert tok.read_text(encoding="utf-8") == OLD + "\n" and _left(tok) == ["token"]


def test_a_failure_after_the_swap_is_not_called_a_failure(tok, monkeypatch):
    real = os.open

    def no_dir(path, flags, *a, **k):
        if flags & os.O_DIRECTORY:
            raise OSError(5, "I/O error")
        return real(path, flags, *a, **k)
    monkeypatch.setattr(os, "open", no_dir)
    tokenturn.turn(str(tok))
    ok = OLD not in tok.read_text(encoding="utf-8")
    assert ok


def test_turn_refuses_what_is_not_our_plain_file(tok, monkeypatch):
    link = tok.parent / "link"
    link.symlink_to(tok)
    for path, why in ((link, "심링크"), (tok.parent / "none", "없다"), (tok.parent, "보통 파일이 아니다")):
        with pytest.raises(tokenturn.Refused, match=why):
            tokenturn.turn(str(path))
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(tokenturn.Refused, match="이 사용자의 것이 아니다"):
        tokenturn.turn(str(tok))
    assert tok.read_text(encoding="utf-8") == OLD + "\n" and _left(tok) == ["link", "token"]


# ── 도는 콘솔 ───────────────────────────────────────────────────────────────

def _rotate(d, token):
    return d.post("/api/door/rotate", headers={"X-Watchdog-Token": token})


def _now(d):
    return d.token_path.read_text(encoding="utf-8").strip()


def test_rotate_kills_the_old_value_everywhere_at_once(door):
    cookie = door.register()
    passed = "wd_dev_%d=%s" % (console.config.CONSOLE_PORT, devdoor.session_pass(FILE_TOKEN))
    ticket = devdoor.ticket(FILE_TOKEN, "dev:1", "/show/abcdefgh/")
    assert door.get("/issues", cookie=passed).code == 200 and door.get("/issues", cookie=cookie).code == 200     # 미리 지은 판도 선다
    r = _rotate(door, FILE_TOKEN)
    assert r.code == 200 and json.loads(r.body) == {"rotated": True}        # 옛 값으로 부른 이 요청은 제 답을 받는다
    new = _now(door)
    ok = new != FILE_TOKEN and new not in r.text and new not in str(r.headers) and new not in _oplog() and FILE_TOKEN not in _oplog()
    assert ok
    assert stat.S_IMODE(door.token_path.stat().st_mode) == 0o600
    # 문: 옛 값은 통과가 아니고 새 값은 통과다
    assert door.get("/issues", {"X-Watchdog-Token": FILE_TOKEN}).code == 401
    assert door.get("/issues", {"X-Watchdog-Token": new}).code == 200
    # 쓰기: 옛 값과 거기서 파생한 화면용 토큰이 함께 죽는다
    for dead in (FILE_TOKEN, devdoor.page_token(FILE_TOKEN)):
        assert door.post("/api/door/list", headers={"X-Watchdog-Token": dead}, cookie=cookie).code == 403
    assert door.post("/api/door/list", headers={"X-Watchdog-Token": new}).code == 200
    # 통과 쿠키와 표도 옛 값에서 나온 것이다. 등록한 기기는 그대로다
    assert door.get("/issues", cookie=passed).code == 401 and door.get(f"/~{ticket}/show/abcdefgh/").code in (401, 404)
    page = door.get("/issues", cookie=cookie)
    ok = page.code == 200 and devdoor.page_token(FILE_TOKEN) not in page.text and devdoor.page_token(new) in page.text
    assert ok


def test_rotate_takes_only_the_file_value(door):
    cookie = door.register()
    r = door.post("/api/door/rotate", headers={"X-Watchdog-Token": door.page_token}, cookie=cookie)
    assert r.code == 403 and "토큰 파일의 값" in json.loads(r.body)["error"]
    assert door.post("/api/door/rotate", headers={"X-Watchdog-Token": "x"}, cookie=cookie).code == 403
    ok = _now(door) == FILE_TOKEN
    assert ok


def test_rotate_that_cannot_write_says_so_and_changes_nothing(door, monkeypatch):
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(tokenturn.putfile, "whole", full)
    r = _rotate(door, FILE_TOKEN)
    ok = r.code == 500 and _now(door) == FILE_TOKEN and FILE_TOKEN not in r.text
    assert ok
    assert door.get("/issues", {"X-Watchdog-Token": FILE_TOKEN}).code == 200


def test_rotate_refusal_is_a_reason(door):
    aside = door.token_path.with_name("aside")
    door.token_path.rename(aside)
    door.token_path.symlink_to(aside)
    r = _rotate(door, FILE_TOKEN)
    assert r.code == 409 and "심링크" in json.loads(r.body)["error"]


def test_second_name_is_refused(tmp_path):
    path = tmp_path / "token"
    path.write_text("OLD\n")
    os.link(path, tmp_path / "copy")
    with pytest.raises(tokenturn.Refused, match="다른 이름"):
        tokenturn.turn(str(path))
    assert path.read_text() == "OLD\n"

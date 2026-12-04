"""내 메뉴 라우트(이슈 #1647 설계 6.8) — 진짜 소켓(LiveConsole)으로 사슬과 표를 지난다. DB·ops.log·캐시는 conftest 가 임시로 돌린다."""
import datetime
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import auth  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import mymenu  # noqa: E402
import people  # noqa: E402
import sesstoken  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(mymenu, "_PREV", None)
    with LiveConsole() as c:
        yield c


def _save(c, paths, token="tok", n=None):
    return c.post("/settings/menu/save", {"p": list(paths), "n": str(len(paths)) if n is None else n}, token=token)


def _stored():
    c = tracker.connect()
    try:
        raw = tracker.setting_get(c, mymenu.KEY)
    finally:
        c.close()
    return json.loads(raw) if raw else None


def test_save_ok_then_page_is_folded(live):
    code, _loc, body = _save(live, ["/issues", "/"])
    assert (code, body) == (200, "ok") and ui._MINE == ("/issues", "/") and _stored() == ["/issues", "/"]
    code, html = live.get("/settings/menu")
    assert code == 200 and html.startswith('<!doctype html><html lang="ko" class="mine">')


def test_empty_list_is_accepted(live):
    _save(live, ["/issues"])
    code, _loc, body = _save(live, [])
    assert (code, body) == (200, "ok") and ui._MINE == () and _stored() == []


@pytest.mark.parametrize("paths,n,reason", [
    (["/search"], None, "찾기"), (["/never-seen"], None, "모르는 화면"), (["/issues", "/issues"], None, "겹친"),
    (["/issues"], "2", "목록 수가 맞지 않는다"), ([], "x", "목록 수가 맞지 않는다"), ([], "9" * 5000, "목록 수가 맞지 않는다"),
    ([""], None, "빈 칸"),                                   # 빈 `p` 칸(Ruling F5) — 목록 꼴이 깨진 요청은 한 행도 안 쓴다
    (["/issues", ""], None, "빈 칸"),
])
def test_rejections_write_nothing(live, paths, n, reason):
    _save(live, ["/plan"])
    code, _loc, body = _save(live, paths, n=n)
    assert code == 400 and reason in body
    assert ui._MINE == ("/plan",) and _stored() == ["/plan"]


def test_missing_count_is_rejected(live):
    code, _loc, body = live.post("/settings/menu/save", {"p": ["/issues"]}, token="tok")
    assert code == 400 and "목록 수가 맞지 않는다" in body and _stored() is None


def test_token_mismatch_is_403(live):
    code, _loc, body = _save(live, ["/issues"], token="bad")
    assert code == 403 and "토큰 불일치" in body and ui._MINE == () and _stored() is None


def test_missing_token_is_403(live):
    code, _loc, body = live.post("/settings/menu/save", {"p": ["/issues"], "n": "1"})   # token 필드 없음(Ruling F5)
    assert code == 403 and "토큰 불일치" in body and ui._MINE == () and _stored() is None


def test_db_error_is_500_db_error(live, monkeypatch):
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(people, "pref_set", boom)
    code, _loc, body = _save(live, ["/issues"])
    assert (code, body.strip()) == (500, "DB 오류") and ui._MINE == ()


def test_days_route_counts_in_the_background(live):
    yday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    with open(console.OPS_LOG, "a", encoding="utf-8") as f:
        f.write(f"{yday} 10:00:00 GET /issues hdr_token=N -> 200\n")
    deadline, obj = time.time() + 5, None
    while time.time() < deadline:
        code, h, body = live.request("GET", "/settings/menu/days")
        assert code == 200 and h["content-type"].startswith("application/json") and h.get("cache-control") == "no-store"
        assert h.get("x-content-type-options") == "nosniff"
        obj = json.loads(body)
        assert set(obj) == {"state", "days", "lo", "hi", "at"} and obj["hi"] == yday
        if obj["state"] == "ok":
            break
        time.sleep(0.1)
    assert obj["state"] == "ok" and obj["days"]["/issues"] == 1
    assert list(obj["days"]) == sorted(obj["days"])          # 키 차례가 고정이다


def test_page_route_renders(live):
    code, html = live.get("/settings/menu")
    assert code == 200 and '<section class="mm"' in html and 'data-days-url="/settings/menu/days"' in html


def test_team_mode_three_404(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "t")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))

    def no(*a, **kw):
        raise AssertionError("팀 모드가 내 메뉴를 건드렸다")
    monkeypatch.setattr(mymenu, "save", no)
    c = tracker.connect()
    try:
        uid = people.add(c, "mia", role="admin")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    hdr = {"Cookie": f"{auth.COOKIE}={cookie}"}
    try:
        with LiveConsole() as lc:
            assert lc.request("GET", "/settings/menu", hdr)[0] == 404
            assert lc.request("GET", "/settings/menu/days", hdr)[0] == 404
            body = f"token={csrf}&n=1&p=%2Fissues".encode()
            assert lc.request("POST", "/settings/menu/save",
                              {**hdr, "Content-Type": "application/x-www-form-urlencoded"}, body)[0] == 404
    finally:
        auth.clear()

"""PC 등록 폼·API·값 길(이슈 #20228 판 2 작업 6) — `/settings/pc/*`·`/api/pcs/*`·`/infra/pc/data` 와 `pcs.handle_*`·`pc_view.reply`."""
import json
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

import pytest

import auth
import console
import helpers
import pc_view
import pcs
import relayproto
import tracker
from helpers import LiveConsole

TOKEN = "pc-route-token"
FORM = {"name": "pc-a", "ssh": "user@pc-a.example", "slots": "2", "jobs": "run", "session_slots": "0",
        "on_mode": "always", "rank": "2", "only_on_net": "", "wd_dir": ""}


@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    kicks = []
    monkeypatch.setattr(pcs.SAMPLER, "kick", lambda name=None: kicks.append(name))
    with LiveConsole() as c:
        c.kicks = kicks
        yield c


def _api(lc, action, fields=None, token=TOKEN, session=""):
    headers = {"X-Watchdog-Token": token}
    if session:
        headers["X-Watchdog-Session"] = session
    req = urllib.request.Request(lc.base + "/api/pcs/" + action, method="POST",
                                 data=urllib.parse.urlencode(fields or {}).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _row(name):
    c = tracker.connect()
    try:
        return pcs.get(c, name)
    finally:
        c.close()


def test_form_add_off_on_delete_roundtrip(lc):
    code, loc, _ = lc.post("/settings/pc/add", FORM, token=TOKEN)
    assert (code, loc) == (303, "/settings?pcck=pc-a#sec-pc")
    code, loc, _ = lc.post("/settings/pc/off", {"name": "pc-a", "for": "3h", "back": "/infra/pc"}, token=TOKEN)
    assert (code, loc) == (303, "/infra/pc#pc-pc-a")
    r = _row("pc-a")
    assert r["off_until"] > 0 and r["off_by"] == "화면"
    assert lc.post("/settings/pc/on", {"name": "pc-a"}, token=TOKEN)[0] == 303
    code, loc, _ = lc.post("/settings/pc/on", {"name": "pc-a", "back": "/settings"}, token=TOKEN)
    assert (code, loc) == (303, "/settings#sec-pc")
    assert _row("pc-a")["off_until"] == 0
    assert lc.post("/settings/pc/delete", {"name": "pc-a"}, token=TOKEN)[0] == 303
    assert _row("pc-a") is None
    assert lc.post("/settings/pc/on", {"name": "pc-a"}, token=TOKEN)[0] == 404


class _Fields(HTMLParser):
    """폼이 그대로 보낼 값 — 글·숫자·숨김 칸의 `value`, 고른 라디오와 체크박스."""

    def __init__(self):
        super().__init__()
        self.got = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and (a.get("type") not in ("radio", "checkbox") or "checked" in a):
            self.got[a["name"]] = a.get("value") or ""


def _edit_form(name):
    """설정 카드가 그린 그 PC 의 고치기 폼 — 저장을 누르면 가는 값."""
    h = pc_view.settings_card(TOKEN, pcs.current_board())
    h = h[h.index(f'id="pc-edit-{name}"'):]
    start = h.index('action="/settings/pc/update"')
    p = _Fields()
    p.feed(h[start:h.index("</form>", start)])
    return p.got


@pytest.mark.parametrize("caps, saved", [
    ({}, (0, 0, "hold")),
    ({"net_cap_gb": "", "net_hour_gb": "", "net_over": "hold"}, (0, 0, "hold")),
    ({"net_cap_gb": "20", "net_hour_gb": "5", "net_over": "alert"}, (20, 5, "alert")),
    ({"net_cap_gb": "100000", "net_hour_gb": "", "net_over": "hold"}, (100000, 0, "hold"))])
def test_the_edit_form_sends_the_saved_traffic_caps_back(lc, caps, saved):
    """고치기 폼은 통째로 보낸다 — 저장한 한도를 그려 주지 않으면 다른 칸을 고쳐 저장할 때 지워진다(이슈 #20768)."""
    assert lc.post("/settings/pc/add", {**FORM, **caps}, token=TOKEN)[0] == 303

    def row():
        r = _row("pc-a")
        return r["net_cap_gb"], r["net_hour_gb"], r["net_over"]
    assert row() == saved
    assert lc.post("/settings/pc/update", {**_edit_form("pc-a"), "slots": "3"}, token=TOKEN)[0] == 303
    assert row() == saved and _row("pc-a")["slots"] == 3


@pytest.mark.parametrize("sent, saved", [({}, 0), ({"net_max_mbps": ""}, 0), ({"net_max_mbps": "20"}, 20)])
def test_the_edit_form_sends_the_saved_max_speed_back(lc, sent, saved):
    assert lc.post("/settings/pc/add", {**FORM, **sent}, token=TOKEN)[0] == 303
    assert _row("pc-a")["net_max_mbps"] == saved
    assert lc.post("/settings/pc/update", {**_edit_form("pc-a"), "slots": "3"}, token=TOKEN)[0] == 303
    assert _row("pc-a")["net_max_mbps"] == saved


def test_form_off_records_the_acting_user(lc, monkeypatch):
    """로그인한 사람이 있는 콘솔이면 빼 둔 이로 그 사람이 남는다(개인 콘솔은 None 이라 「화면」)."""
    monkeypatch.setattr(auth, "acting_user", lambda: "dana")
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    assert lc.post("/settings/pc/off", {"name": "pc-a", "for": "1h"}, token=TOKEN)[0] == 303
    assert _row("pc-a")["off_by"] == "dana"


def test_form_off_lengths_the_screens_send(lc):
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    for length in ("1h", "3h", "today"):
        assert lc.post("/settings/pc/off", {"name": "pc-a", "for": length}, token=TOKEN)[0] == 303, length
        assert _row("pc-a")["off_until"] > 0
    assert lc.post("/settings/pc/off", {"name": "pc-a", "for": "until_on"}, token=TOKEN)[0] == 303
    assert _row("pc-a")["off_until"] == pcs.OFF_UNTIL_ON
    code, _loc, body = lc.post("/settings/pc/off", {"name": "pc-a", "for": "8d"}, token=TOKEN)
    assert code == 400 and "저장 못 했다" in body
    assert lc.post("/settings/pc/off", {"name": "nope", "for": "1h"}, token=TOKEN)[0] == 404


def test_form_refuses_bad_token_and_bad_fields(lc):
    assert lc.post("/settings/pc/add", FORM, token="nope")[0] == 403
    assert _row("pc-a") is None
    code, _loc, body = lc.post("/settings/pc/add", {**FORM, "ssh": "-oProxyCommand=x"}, token=TOKEN)
    assert code == 400 and "저장 못 했다" in body
    assert lc.post("/settings/pc/add", {**FORM, "back": "https://evil.example/"}, token=TOKEN)[1] == "/settings?pcck=pc-a#sec-pc"
    code, _loc, body = lc.post("/settings/pc/add", FORM, token=TOKEN)          # 같은 이름 — 거절이지 500 이 아니다
    assert code == 400 and "이미 있는 이름" in body


def test_form_update_missing_is_404_and_bad_is_400(lc):
    assert lc.post("/settings/pc/update", FORM, token=TOKEN)[0] == 404
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    assert lc.post("/settings/pc/update", {**FORM, "slots": "99"}, token=TOKEN)[0] == 400
    assert lc.post("/settings/pc/update", {**FORM, "slots": "3"}, token=TOKEN)[0] == 303
    assert _row("pc-a")["slots"] == 3


def test_a_session_pc_keeps_one_name_and_one_target(lc):
    """다리와 기록은 이름 하나에 ssh 대상 하나로 선다. 거절은 다른 칸과 함께 와도 폼의 오류이고 아무 칸도 안 바뀐다."""
    def send(op, **over):
        code, _loc, body = lc.post(f"/settings/pc/{op}", {**FORM, **over}, token=TOKEN)
        return code, body
    session = {"jobs": "session", "session_slots": "2"}
    assert send("add", name="loopback")[0] == 400 and _row("loopback") is None
    assert send("add", **session)[0] == 303
    code, body = send("update", **{**session, "ssh": "me@new.example", "slots": "9"})
    assert code == 400 and "먼저 이 PC 를 뺀다" in body
    assert send("update", ssh="me@new.example")[0] == 400                        # 받는 일을 함께 낮춰도 앞 대상의 세션이 남는다
    assert (_row("pc-a")["ssh"], _row("pc-a")["slots"], _row("pc-a")["jobs"]) == (FORM["ssh"], int(FORM["slots"]), "session")
    assert send("update", **session, slots="9")[0] == 303 and _row("pc-a")["slots"] == 9
    code, body = send("add", **session, name="pc-b")
    assert code == 400 and "pc-a" in body and _row("pc-b") is None
    assert send("add", name="pc-b")[0] == 303                                    # 실행만 맡기는 행은 지금처럼 자유롭다
    assert send("update", name="pc-b", **session)[0] == 400 and _row("pc-b")["jobs"] == "run"
    assert send("update", name="pc-b", **session, ssh="me@b.example")[0] == 303 and _row("pc-b")["jobs"] == "session"
    code, body = send("add", **session)
    assert code == 400 and "이미 있는 이름" in body
    assert send("update", name="pc-z", **session)[0] == 404                      # 이름은 열쇠라 바꾸는 길이 없다


def test_two_session_rows_of_one_target_from_before_can_still_be_saved(lc):
    c = tracker.connect()
    for name in ("pc-a", "pc-b"):
        pcs.add(c, pcs.validate({**FORM, "name": name, "jobs": "session", "session_slots": "1"}), 0)
    c.close()
    assert lc.post("/settings/pc/update", {**FORM, "jobs": "session", "session_slots": "1", "slots": "7"}, token=TOKEN)[0] == 303
    assert _row("pc-a")["slots"] == 7


def test_update_without_checkbox_clears_only_on_power(lc):
    lc.post("/settings/pc/add", {**FORM, "only_on_power": "1"}, token=TOKEN)
    assert _row("pc-a")["only_on_power"] == 1
    lc.post("/settings/pc/update", FORM, token=TOKEN)
    assert _row("pc-a")["only_on_power"] == 0


def test_writes_kick_the_sampler_for_that_pc(lc):
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    lc.post("/settings/pc/update", {**FORM, "ssh": "user@pc-b.example"}, token=TOKEN)
    lc.post("/settings/pc/off", {"name": "pc-a", "for": "1h"}, token=TOKEN)
    lc.post("/settings/pc/on", {"name": "pc-a"}, token=TOKEN)
    lc.post("/settings/pc/add", {**FORM, "ssh": "-x"}, token=TOKEN)            # 거절은 안 깨운다
    assert lc.kicks == ["pc-a", "pc-a", "pc-a"]                                 # add·update·on — 빼 두기·거절은 아니다


def test_update_retargets_only_when_ssh_changes(lc, monkeypatch):
    seen = []
    monkeypatch.setattr(pcs.SAMPLER, "retarget", lambda name: seen.append(name))
    assert lc.post("/settings/pc/add", FORM, token=TOKEN)[0] == 303
    assert lc.post("/settings/pc/update", {**FORM, "slots": "3"}, token=TOKEN)[0] == 303
    assert lc.post("/settings/pc/on", {"name": "pc-a"}, token=TOKEN)[0] == 303
    assert lc.post("/settings/pc/update", {**FORM, "ssh": "user@pc-b.example"}, token=TOKEN)[0] == 303
    assert seen == ["pc-a", "pc-a"]                  # 더하기와 대상 바꾸기


def test_api_list_off_on(lc):
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    code, got = _api(lc, "list")
    assert code == 200 and [p["name"] for p in got["pcs"]] == ["pc-a"] and got["pcs"][0]["reasons"][0]["code"] == "unseen"
    code, got = _api(lc, "off", {"name": "pc-a", "for": "until_on"}, session="abcd1234")
    assert code == 200 and got["until"] == pcs.OFF_UNTIL_ON and got["text"] == "빼 둠 — 다시 켤 때까지"
    assert _row("pc-a")["off_by"] == "cli:abcd1234"
    assert _api(lc, "off", {"name": "pc-a", "for": "8d"})[0] == 400
    assert _api(lc, "off", {"name": "nope", "for": "1h"})[0] == 404
    assert _api(lc, "on", {"name": "pc-a"}) == (200, {"ok": True})
    assert _api(lc, "off", {"name": "pc-a", "for": "30m"})[0] == 200 and _row("pc-a")["off_by"] == "cli"
    assert _api(lc, "on", {"name": "nope"})[0] == 404
    assert _api(lc, "list", token="nope")[0] == 403
    assert _api(lc, "zap")[0] == 404


def test_api_answers_400_for_non_string_values():
    """JSON 본문이 글이 아닌 값을 실어도 검증 실패는 400 이다(500 이 아니다)."""
    assert pcs.handle_api("off", {"name": 7, "for": "1h"}, "", now=1.0)[0] == 400
    assert pcs.handle_api("off", {"name": "pc-a", "for": ["1h"]}, "", now=1.0)[0] in (400, 404)
    assert pcs.handle_form("add", {"name": "pc-a", "ssh": None}, by="화면", now=1.0)[0] == 400
    assert pcs.handle_form("update", {"name": {"x": 1}}, by="화면", now=1.0)[0] == 400
    assert pcs.handle_form("zap", {}, by="화면", now=1.0)[0] == 404


def test_data_answers_json_without_audit(lc, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with urllib.request.urlopen(lc.base + pc_view.DATA_PATH, timeout=10) as r:
        assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
        assert r.headers["Content-Type"] == "application/json; charset=utf-8"
        assert set(json.load(r)) == {"ts", "pcs"}
    lc.get("/fresh")                                    # 뒤 요청의 줄이 서면 앞 요청 줄이 있었다면 같이 서 있다
    helpers.log_lines(str(log), 1)
    assert pc_view.DATA_PATH not in log.read_text()      # 주기로 묻는 값이라 감사 줄을 남기지 않는다


def test_check_fragment_for_a_known_pc_only(lc):
    lc.post("/settings/pc/add", FORM, token=TOKEN)
    with urllib.request.urlopen(lc.base + pc_view.CHECK_PATH + "?name=pc-a", timeout=10) as r:
        assert r.status == 200 and "pc-a 점검" in r.read().decode() and r.headers["Cache-Control"] == "no-store"
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(lc.base + pc_view.CHECK_PATH + "?name=nope", timeout=10)
    assert e.value.code == 404
    assert lc.post("/settings/pc/check", {"name": "pc-a"}, token=TOKEN)[:2] == (303, "/settings?pcck=pc-a#sec-pc")
    assert lc.post("/settings/pc/check", {"name": "nope"}, token=TOKEN)[0] == 404


def test_reply_copies_and_leaves_out_hist():
    board = [{"name": "pc-a", "reasons": [], "hist": [1, 2]}]
    got = pc_view.reply(board, 1796796674.9)
    assert got == {"ts": 1796796674, "pcs": [{"name": "pc-a", "reasons": []}]}
    got["pcs"][0]["reasons"].append("x")
    assert board == [{"name": "pc-a", "reasons": [], "hist": [1, 2]}]      # 사본이다


def test_constants():
    assert pc_view.FORM_PATHS == tuple(f"/settings/pc/{op}" for op in ("add", "update", "delete", "off", "on", "check", "leave", "leave-cancel", "leave-force", "permit-gone", "login-gone"))
    assert pc_view.BACKS == {"/settings": "/settings#sec-pc", "/infra/pc": "/infra/pc"}


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2}, {relayproto.H_GUEST: "1"}])
def test_data_is_closed_to_tickets_and_guests(relay_srv, who):
    for path in (pc_view.DATA_PATH, pc_view.CHECK_PATH + "?name=pc-a"):
        code, headers, body = helpers.relay_request(relay_srv, "GET", path, who)
        assert code == 404 and body == b"", path


_WHO = [{relayproto.H_TICKET: "0123456789abcdef" * 2}, {relayproto.H_GUEST: "1"}]
_FORM_BODY = {**FORM, "for": "3h", "token": TOKEN, "back": "/settings"}


@pytest.mark.parametrize("who", _WHO)
@pytest.mark.parametrize("path", pc_view.FORM_PATHS)
def test_forms_are_closed_to_tickets_and_guests(relay_srv, monkeypatch, path, who):
    """사외 길 표와 손님은 폼을 못 쏜다 — 토큰이 맞아도 등록부가 안 바뀐다(작업 6 검토 이월)."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    kicks = []
    monkeypatch.setattr(pcs.SAMPLER, "kick", lambda name=None: kicks.append(name))
    body = urllib.parse.urlencode(_FORM_BODY).encode()
    code, headers, out = helpers.relay_request(relay_srv, "POST", path,
                                               {**who, "Content-Type": "application/x-www-form-urlencoded"}, body)
    assert code == 404 and out == b"", (code, out[:80])
    assert _row("pc-a") is None and kicks == []


@pytest.mark.parametrize("who", _WHO)
@pytest.mark.parametrize("action", ["off", "on"])
def test_api_writes_are_closed_to_tickets_and_guests(relay_srv, monkeypatch, action, who):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    body = urllib.parse.urlencode({"name": "pc-a", "for": "3h"}).encode()
    code, headers, out = helpers.relay_request(
        relay_srv, "POST", "/api/pcs/" + action,
        {**who, "Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": TOKEN}, body)
    assert code == 404 and out == b"", (code, out[:80])

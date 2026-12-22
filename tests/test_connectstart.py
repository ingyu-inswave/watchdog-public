"""내 도구 이어 붙이기 시작(이슈 #20434 판 4) — `connectstart` 의 폴더 검사·제목·본문·찾기·발사와 세 길(API·화면).

발사는 사람 발사 알맹이(`issues._launch_core`)를 가짜로 바꾼다 — 진짜 세션은 띄우지 않는다. 운영 DB 는 루트 conftest 가
tmp 로 돌려 놓았고, 관제소 상태 자리(`WATCHDOG_HOME`)는 시험마다 tmp 로 둔다.
"""
import json
import os
import re

import pytest

import config
import connectstart
import console
import issues
import repos
import sessguard
import tracker
from helpers import _REAL_LAUNCH_CWD, LiveConsole


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """관제소 상태 자리를 tmp 로 — 운영 토큰·DB 자리에 닿지 않는다."""
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(state))
    return state


@pytest.fixture(autouse=True)
def neutral_trusted(monkeypatch):
    """중립 작업 폴더의 폴더 신뢰는 있는 것으로 둔다 — 이 사용자의 `.claude.json` 을 읽지 않게. 신뢰가 없는 갈래는 시험이 되돌린다."""
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)


@pytest.fixture
def tool(tmp_path):
    d = tmp_path / "my-tool"
    d.mkdir()
    (d / "README.md").write_text("# my tool\n", encoding="utf-8")
    return d


def _ok_launch(calls, bg="abcd1234"):
    def launch(conn, iid, row, opts, prompt):
        calls.append((iid, dict(opts), prompt))
        tracker.add_session(conn, iid, "t", "", bg, auto_next=0, ctx_max=opts["ctx_max"],
                            model=opts["model"], effort=opts["effort"], skip_perms=1, perm_mode="", notify=1)
        return issues.LaunchResult("ok", bg=bg)
    return launch


def _free(conn, iid):
    return sessguard.Verdict(True)


def _live(bg="abcd1234"):
    row = {"bg": bg, "sid": bg, "status": "idle", "busy": False, "cwd": ""}
    return lambda conn, iid: sessguard.Verdict(False, "이 이슈에 산 세션이 있다", live=(row,))


def _start(conn, folder, *, guard=_free, launch=None):
    return connectstart.start(conn, str(folder), guard=guard, launch=launch or _ok_launch([]))


# ── 폴더 검사 ───────────────────────────────────────────────────────────


def test_clean_folder_refuses_bad_input(tmp_path, home, tool):
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    for bad, word in (("", "비었다"), ("   ", "비었다"), ("my-tool", "절대경로"), ("./my-tool", "절대경로"),
                      (str(tmp_path / "nope"), "폴더가 없다"), (str(tmp_path / "file.txt"), "폴더가 없다"),
                      (str(home), "상태 자리"), (str(home / "sub"), "폴더가 없다"), ("/" + "a" * 400, "넘는다"),
                      (str(tool) + "{wd_bin}", "중괄호"), (str(tool) + "\nx", "제어 문자")):
        with pytest.raises(connectstart.Refused) as e:
            connectstart.clean_folder(bad)
        assert word in str(e.value), (bad, str(e.value))


def test_clean_folder_refuses_inside_state_even_through_symlink(tmp_path, home):
    (home / "sub").mkdir()
    link = tmp_path / "link"
    link.symlink_to(home / "sub")
    with pytest.raises(connectstart.Refused) as e:
        connectstart.clean_folder(str(home / "sub"))
    assert "상태 자리" in str(e.value)
    with pytest.raises(connectstart.Refused):
        connectstart.clean_folder(str(link))


def test_clean_folder_refuses_ancestor_of_state(tmp_path, home):
    """상태 자리를 품은 윗 폴더(`~`·`/` 꼴)는 도구 폴더가 아니다 — 세션이 토큰·DB 를 훑게 된다."""
    for up in (tmp_path, os.path.dirname(str(tmp_path)), "/"):
        with pytest.raises(connectstart.Refused) as e:
            connectstart.clean_folder(str(up))
        assert "상태 자리" in str(e.value), up
    with pytest.raises(connectstart.Refused):
        connectstart.clean_folder("~", home=str(tmp_path))


def test_clean_folder_accepts_and_expands(tmp_path, tool):
    assert connectstart.clean_folder(f"  {tool}  ") == str(tool)
    assert connectstart.clean_folder("~/my-tool", home=str(tmp_path)) == str(tool)
    assert connectstart.clean_folder("~", home=str(tool)) == str(tool)


def test_title_and_body(tool):
    assert connectstart.title_for("/hm/me/tools/my-tool", home="/hm/me") == "[내 도구 잇기] ~/tools/my-tool"
    assert connectstart.title_for("/srv/my-tool/", home="/hm/me") == "[내 도구 잇기] /srv/my-tool"
    assert connectstart.title_for("/a/" + "가" * 80, home="/hm/me") == "[내 도구 잇기] …" + "가" * 59
    # 부모가 다른 같은 이름 폴더는 제목이 갈린다
    assert connectstart.title_for("/x/t", home="/h") != connectstart.title_for("/y/t", home="/h")
    body = connectstart.render_body(str(tool), 77)
    assert str(tool) in body and "#77" in body and "{{" not in body
    assert "watchdog:connect" in body and "읽기만" in body and "merge-request" in body
    assert "소유자에게 보내지 않는다" in body


def test_body_carries_the_folder_mark(tool):
    assert connectstart.folder_mark(str(tool)) in connectstart.render_body(str(tool), 5)


def test_long_paths_with_same_tail_are_two_issues(conn, tmp_path):
    """제목은 긴 경로를 앞에서 잘라 꼬리가 같으면 같아진다 — 본문의 폴더 줄이 다르면 다른 이슈다."""
    tail = "t" * 59
    a, b = tmp_path / ("a" * 30) / tail, tmp_path / ("b" * 30) / tail
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    assert connectstart.title_for(str(a)) == connectstart.title_for(str(b))
    first, second = _start(conn, a), _start(conn, b)
    assert first["created"] and second["created"] and first["issue"] != second["issue"]
    again = _start(conn, a, guard=_live())
    assert again["issue"] == first["issue"] and not again["created"]


def test_template_has_no_location_literal():
    with open(connectstart.TEMPLATE, encoding="utf-8") as f:
        text = f.read()
    assert "tools/watchdog" not in text and "{wd_" not in text
    assert "{" not in text.replace("{{issue}}", "").replace("{{folder}}", "")


# ── 시작 ────────────────────────────────────────────────────────────────


def test_creates_issue_and_launches(conn, tool):
    calls = []
    got = _start(conn, tool, launch=_ok_launch(calls))
    assert got["created"] and got["launched"] and not got["existing"] and got["bg"] == "abcd1234"
    assert got["folder"] == str(tool)
    row = tracker.get(conn, got["issue"])
    assert row["title"] == connectstart.title_for(str(tool)) and row["tags"] == "도구잇기,repo:none" and row["size"] == "S"
    assert str(tool) in row["body"]
    (iid, opts, _prompt), = calls
    assert iid == got["issue"] and opts == {**connectstart.LAUNCH_OPTS, "mode": "review"}     # 공장 설정의 방향
    assert opts["model"] == "opus" and opts["effort"] == "high"
    assert any(connectstart.LOG_HEAD in l["text"] and "abcd1234" in l["text"] and str(tool) in l["text"]
               for l in tracker.logs(conn, iid))


def test_second_call_reuses_the_issue(conn, tool):
    first = _start(conn, tool)
    second = _start(conn, tool, guard=_live())
    assert second["issue"] == first["issue"] and not second["created"]
    assert second["existing"] and not second["launched"] and second["bg"] == "abcd1234"
    n = conn.execute("SELECT COUNT(*) FROM issue_task WHERE title=?", (connectstart.title_for(str(tool)),)).fetchone()[0]
    assert n == 1


def test_live_session_is_not_launched_again(conn, tool):
    calls = []
    _start(conn, tool)
    got = _start(conn, tool, guard=_live("ffff0000"), launch=_ok_launch(calls))
    assert got["existing"] and got["bg"] == "ffff0000" and calls == []


def test_closed_issue_makes_a_new_one(conn, tool):
    first = _start(conn, tool)
    tracker.update(conn, first["issue"], state="done")
    second = _start(conn, tool)
    assert second["created"] and second["issue"] != first["issue"]


def test_guard_refusal_before_creation_makes_nothing(conn, tool):
    with pytest.raises(connectstart.Refused) as e:
        _start(conn, tool, guard=lambda c, i: sessguard.Verdict(False, "레지스트리 읽기 실패"))
    assert e.value.code == 409 and "아무것도 만들지 않았다" in str(e.value)
    assert conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0] == 0


def test_untrusted_neutral_dir_refuses_before_creation(conn, tool, monkeypatch):
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    with pytest.raises(connectstart.Refused) as e:
        _start(conn, tool)
    assert e.value.code == 409 and "폴더 신뢰" in str(e.value) and "아무것도 만들지 않았다" in str(e.value)
    assert conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0] == 0


def test_new_issue_launches_from_neutral_dir_with_real_place_judgment(conn, tool, monkeypatch):
    """발사 자리 판정을 진짜로 되돌린다(루트 conftest 의 대역을 벗는다) — `repo:none` 표지가 없으면 「저장소를 안 정한 이슈」로 거절한다."""
    monkeypatch.setattr(repos, "launch_cwd", _REAL_LAUNCH_CWD)
    seen = []

    def launch(conn, iid, row, opts, prompt):
        seen.append(repos.launch_cwd(conn, iid))   # 거절이면 NoLaunchRepo 가 올라 이 시험이 진다
        return issues.LaunchResult("ok", bg="abcd1234")
    got = _start(conn, tool, launch=launch)
    assert got["launched"] and seen == [config.NEUTRAL_DIR]


def test_launch_failure_keeps_the_issue(conn, tool):
    def fail(conn, iid, row, opts, prompt):
        return issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — 끊김")
    got = _start(conn, tool, launch=fail)
    assert got["failed"] and got["reason"] and not got["launched"] and got["issue"]
    again = _start(conn, tool)
    assert again["issue"] == got["issue"] and again["launched"] and not again["created"]


def test_launch_refusal_is_refused_not_failed(conn, tool):
    def refuse(conn, iid, row, opts, prompt):
        return issues.LaunchResult("refuse", code=409, reason="자리가 막혔다")
    got = _start(conn, tool, launch=refuse)
    assert got["refused"] and "failed" not in got


# ── API·화면 ─────────────────────────────────────────────────────────────


def test_parse_body_form_and_json(tool):
    assert connectstart.parse_body(f"folder={tool}".encode()) == str(tool)
    assert connectstart.parse_body(json.dumps({"folder": str(tool)}).encode(), "application/json") == str(tool)
    assert connectstart.parse_body(b"{}", "application/json") == ""
    with pytest.raises(connectstart.Refused):
        connectstart.parse_body(b"{x", "application/json")
    with pytest.raises(connectstart.Refused):
        connectstart.parse_body(b"[1]", "application/json")


def test_handle_api_shape(tool, monkeypatch):
    monkeypatch.setattr(connectstart.fieldstart, "_guard", _free)
    calls = []
    monkeypatch.setattr(issues, "_launch_core", _ok_launch(calls))
    code, obj = connectstart.handle_api(json.dumps({"folder": str(tool)}).encode(), "application/json")
    assert code == 200 and obj["ok"] and obj["launched"] and obj["bg"] == "abcd1234" and obj["folder"] == str(tool)
    assert obj["url"].endswith(f"/issues/{obj['issue']}") and set(obj) == {"ok", "url", "issue", "launched", "existing", "bg", "folder"}
    code, obj = connectstart.handle_api(b'{"folder": "rel"}', "application/json")
    assert code == 400 and not obj["ok"] and "절대경로" in obj["error"]
    code, obj = connectstart.handle_api(b"{x", "application/json")
    assert code == 400 and obj["error"]


def test_handle_api_launch_failure(tool, monkeypatch):
    monkeypatch.setattr(connectstart.fieldstart, "_guard", _free)
    monkeypatch.setattr(issues, "_launch_core",
                        lambda *a: issues.LaunchResult("fail", code=502, reason="끊김", maybe=False))
    code, obj = connectstart.handle_api(f"folder={tool}".encode(), "application/x-www-form-urlencoded")
    assert code == 502 and not obj["ok"] and obj["error"] == "끊김" and obj["issue"] and obj["maybe"] is False


def test_handle_form_redirects(tool, monkeypatch):
    monkeypatch.setattr(connectstart.fieldstart, "_guard", _free)
    monkeypatch.setattr(issues, "_launch_core", _ok_launch([]))
    code, body, loc = connectstart.handle_form({"folder": [str(tool)]})
    assert code == 302 and body == "" and re.fullmatch(r"/issues/[0-9]+", loc)
    code, body, loc = connectstart.handle_form({"folder": ["rel"]})
    assert code == 400 and loc == "" and "띄우지 못했다" in body and "절대경로" in body and "#sec-connect" in body


def test_handle_form_failure_names_the_kept_issue(tool, monkeypatch):
    monkeypatch.setattr(connectstart.fieldstart, "_guard", _free)
    monkeypatch.setattr(issues, "_launch_core",
                        lambda *a: issues.LaunchResult("fail", code=502, reason="끊김", maybe=True, bg="beef1234"))
    code, body, loc = connectstart.handle_form({"folder": [str(tool)]})
    assert code == 500 and loc == "" and "beef1234" in body and "이슈는 남아 있다" in body


# ── 라우트·설정 화면 카드 ───────────────────────────────────────────────

@pytest.fixture
def tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


@pytest.fixture
def fake_launch(monkeypatch):
    monkeypatch.setattr(connectstart.fieldstart, "_guard", _free)
    calls = []
    monkeypatch.setattr(issues, "_launch_core", _ok_launch(calls))
    return calls


def test_api_route_launches(tok, tool, fake_launch):
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", connectstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                  json.dumps({"folder": str(tool)}).encode())
        obj = json.loads(raw)
        assert code == 200, raw
        assert obj["ok"] and obj["launched"] and obj["bg"] == "abcd1234" and obj["url"].endswith(f"/issues/{obj['issue']}")
        code, _h, raw = c.request("POST", connectstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded"},
                                  b"folder=relative")
        assert code == 400 and "절대경로" in json.loads(raw)["error"]
        code, _h, _raw = c.request("POST", connectstart.API_PATH, {"X-Watchdog-Token": "bad"}, b"folder=x")
        assert code == 403
    assert len(fake_launch) == 1


def test_form_route(tok, tool, fake_launch):
    with LiveConsole() as c:
        code, loc, _b = c.post(connectstart.PATH, {"folder": str(tool)}, token="tok")
        assert code == 302 and re.fullmatch(r"/issues/[0-9]+", loc), (code, loc)
        code, _loc, body = c.post(connectstart.PATH, {"folder": ""}, token="tok")
        assert code == 400 and "띄우지 못했다" in body
        code, _loc, _b = c.post(connectstart.PATH, {"folder": str(tool)}, token="bad")
        assert code == 403
        code, _loc, _b = c.post(connectstart.PATH, {"folder": str(tool)})
        assert code == 403
    assert len(fake_launch) == 1


def test_settings_page_has_the_card_and_chip():
    import settings_page
    html = settings_page.render_page("T")
    card = re.search(r'<div class="card set-sec" id="sec-connect"[^>]*>.*?</form></div>', html, re.S).group()
    assert f'action="{connectstart.PATH}"' in card and 'name="folder"' in card and 'name="token" value="T"' in card
    assert "세션 띄우기" in card and "watchdog connect" in card and 'placeholder="~/my-tool"' in card
    assert '<a href="#sec-connect" data-toc="sec-connect"><span>내 도구 잇기</span>' in html
    assert html.index('id="sec-links"') < html.index('id="sec-connect"') < html.index('id="sec-desk"')
    assert ".cn-row" in html          # 폰·데스크톱 줄 꼴이 설정 CSS 에 실렸다

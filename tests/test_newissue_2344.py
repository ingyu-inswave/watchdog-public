"""새 이슈 판(이슈 #2344 판 3) — `POST /issues/new` multipart 한 번 길과 판 폼·여는 길.

재는 것(계획 `plans/2026-12-04-issues-find-pan3-plan.md` 태스크 1~3):
1. multipart 담기만·담고 띄우기·일부 실패(0 바이트)면 이슈는 남고 안 띄움·`[첨부 실패]` 로그·JSON 칸·JS 없는 302 목적지 셋.
2. `text` 가르기(첫 줄 제목), 빈 제목 400(아무것도 안 만든다), 같은 제목 10초 가드는 같은 번호에 첨부를 붙인다.
3. urlencoded 종전 길(빠른등록·CLI 꼴 그대로)과 그 413 상한(넓어지지 않는다).
4. `/issues/<N>/file`·`/issues/<N>/session` 의 `fmt=json` 이어 하기, 다듬어 담기는 첨부 뒤에 띄운다, 클로드에게는 owner.
5. 작업·만든 순 보기가 판 폼·「새 이슈」 단추·스크립트를 싣고 접힌 빠른등록은 없다. 키 층·FAB 가 판을 연다.
6. 저장소 화면에서 여는 판(이슈 #20028 판 4) — 채운 글과 저장소 줄, `repo` 칸의 태그와 거절, 돌아갈 주소.
7. `web/newissue.js` 의 DOM 없는 조각(가운데 줄임·크기 글자·한도·첫 줄 제목) — node 위에서.

발사는 `dispatch.run_claude` 대역이다 — 실제 세션은 띄우지 않는다(루트 conftest 가 진짜 발사를 이미 끊는다)."""
import hashlib
import json
import re
import shutil
import subprocess

import pytest

import console
import defaults
import dispatch
import flow_view
import helpers
import issue_file
import issues
import made_view
import newissue
import preflight
import repo_pick
import repos
import repos_page
import sessguard
import tracker
import ui
from helpers import LiveConsole

NEW_BG = "abc45678"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


@pytest.fixture
def launches(monkeypatch):
    """`dispatch.run_claude` 대역 — 부른 인자를 모으고 `backgrounded · <bg>` 를 낸다. 산 세션 가드·프리플라이트는 통과."""
    calls = []

    def run(prompt, seq, **kw):
        calls.append(dict(kw, prompt=prompt, seq=seq))
        return "nm", 0, f"backgrounded · {NEW_BG}"
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    return calls


@pytest.fixture
def no_launch(monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail("띄우지 않아야 한다"))


def _mp(fields, files=()):
    """(본문, Content-Type) — fields 는 [(이름, 값)], files 는 [(칸 이름, 파일 이름, 바이트)]."""
    b = "niboundary2344"
    out = b""
    for k, v in fields:
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n').encode() + str(v).encode() + b"\r\n"
    for k, fn, data in files:
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + data + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return out, f"multipart/form-data; boundary={b}"


def _post(c, path, fields, files=(), headers=None):
    body, ct = _mp(fields, files)
    return c.request("POST", path, {"Content-Type": ct, **(headers or {})}, body)


def _json(c, path, fields, files=()):
    st, _h, body = _post(c, path, [("token", "tok"), ("fmt", "json")] + list(fields), files)
    return st, json.loads(body)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


# ── 1. 한 번 길 ─────────────────────────────────────────────────────────────

def test_save_only_creates_issue_with_split_text_and_files(token, conn, no_launch):
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "  고객 화면 캡처 원인\r\n첨부된 캡쳐를 보고\r\n분석하라  "), ("note", "첫 장")],
                      [("files", "a.png", b"PNG1"), ])
    assert st == 200 and r["ok"] is True and r["launched"] is False
    assert r["uploaded"] == ["a.png"] and r["failed"] == [] and r["title"] == "고객 화면 캡처 원인"
    row = tracker.get(conn, r["issue"])
    assert row["title"] == "고객 화면 캡처 원인" and row["body"] == "첨부된 캡쳐를 보고\n분석하라"
    assert (row["src_kind"], row["src_detail"]) == ("web", "새 이슈 판")
    files = tracker.files_for(conn, r["issue"])
    assert [(f["name"], f["note"]) for f in files] == [("a.png", "첫 장")]


def test_launch_uploads_first_then_launches_with_attachment_in_prompt(token, conn, launches):
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "세션으로 바로\n이 파일을 봐라"), ("launch", "1"), ("back", "/issues")],
                      [("files", "log.txt", b"hello")])
    assert st == 200 and r["ok"] is True and r["launched"] is True
    assert r["talk"] == f"/issues/{r['issue']}/talk" == r["loc"]
    assert len(launches) == 1
    p = launches[0]["prompt"]
    assert "첨부 파일(참고자료" in p and "log.txt" in p and "이 파일을 봐라" in p
    sess = tracker.sessions_for(conn, r["issue"])
    assert [s["bg_id"] for s in sess] == [NEW_BG]


def test_launch_uses_settings_defaults(token, conn, launches):
    """판단 25·문항 26 — 새 이슈에는 앞 회차가 없어 설정 `launch.*` 가 그대로 쓰인다. 생략·알림은 설정이 「1」이면 켠다."""
    for k, v in (("launch.model", "sonnet"), ("launch.effort", "high"), ("launch.skip_perms", "1"),
                 ("launch.notify", "1"), ("launch.ctx_max", "30")):
        tracker.setting_set(conn, k, v)
    with LiveConsole() as c:
        _st, r = _json(c, "/issues/new", [("text", "설정 기본값으로"), ("launch", "1")])
    assert r["launched"] is True
    kw = launches[0]
    assert kw["model"] == "sonnet" and kw["effort"] == "high" and kw["skip_perms"] is True
    s = tracker.sessions_for(conn, r["issue"])[0]
    assert (s["model"], s["effort"], s["skip_perms"], s["notify"], s["ctx_max"]) == ("sonnet", "high", 1, 1, 30)


def test_partial_failure_keeps_issue_logs_and_does_not_launch(token, conn, no_launch):
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "일부 실패"), ("launch", "1")],
                      [("files", "ok.txt", b"x"), ("files", "empty.txt", b"")])
    assert st == 200 and r["ok"] is False and r["launched"] is False and r["issue"]
    assert r["uploaded"] == ["ok.txt"]
    assert r["failed"] == [{"name": "empty.txt", "why": "0 바이트 — 저장하지 않는다"}]
    logs = [e["text"] for e in tracker.logs(conn, r["issue"])]
    assert "[첨부 실패] 1개 — empty.txt: 0 바이트 — 저장하지 않는다 — 세션은 띄우지 않았다" in logs
    assert tracker.sessions_for(conn, r["issue"]) == []


def test_save_only_failure_log_has_no_session_tail(token, conn):
    with LiveConsole() as c:
        _st, r = _json(c, "/issues/new", [("text", "담기만 실패")], [("files", "e.bin", b"")])
    logs = [e["text"] for e in tracker.logs(conn, r["issue"])]
    assert "[첨부 실패] 1개 — e.bin: 0 바이트 — 저장하지 않는다" in logs


def test_blank_title_is_400_and_creates_nothing(token, conn):
    n = _count(conn)
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", " \r\n\r\n  ")], [("files", "a.txt", b"x")])
        st2, _h, body = _post(c, "/issues/new", [("token", "tok"), ("text", "")])
    assert st == 400 and r == {"ok": False, "why": "첫 줄(제목)을 적어야 담을 수 있다"}
    assert st2 == 400 and "만들지 않았다" in body
    assert _count(conn) == n


def test_no_js_destinations(token, conn, launches):
    """문항 7 끝 — JS 없는 같은 폼: 띄우기 성공 302 대화 면, 담기만 302 `back?added=N`, 첨부 실패 302 상세 `#files`."""
    with LiveConsole() as c:
        st1, h1, _ = _post(c, "/issues/new", [("token", "tok"), ("text", "JS 없이 띄우기"), ("launch", "1"), ("back", "/issues")])
        st2, h2, _ = _post(c, "/issues/new", [("token", "tok"), ("text", "JS 없이 담기"), ("back", "/issues?view=made")])
        st3, h3, _ = _post(c, "/issues/new", [("token", "tok"), ("text", "JS 없이 실패"), ("launch", "1")],
                           [("files", "z.txt", b"")])
        n3 = int(h3["location"].split("/issues/")[1].split("?")[0])
        st4, detail = c.get(f"/issues/{n3}?upfail=1")
    assert st1 == 302 and h1["location"].endswith("/talk")
    assert st2 == 302 and h2["location"].startswith("/issues?view=made&added=")
    assert st3 == 302 and h3["location"] == f"/issues/{n3}?upfail=1#files"
    assert len(launches) == 1                                     # 실패한 쪽은 안 띄웠다
    assert st4 == 200 and 'id="files"' in detail
    assert "올리지 못한 파일 1개" in detail and "z.txt: 0 바이트" in detail


def test_launch_refused_reports_why_and_head_line(token, conn, monkeypatch):
    """띄우기 거절(산 세션 가드 등)이면 `launched:false`·`why`·`loc`(그 이슈 머리 줄 `look=`)."""
    monkeypatch.setattr(issues, "_launch_core",
                        lambda *a, **kw: issues.LaunchResult("refuse", code=409, reason="띄울 자리가 없다 — 테스트"))
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    with LiveConsole() as c:
        _st, r = _json(c, "/issues/new", [("text", "거절"), ("launch", "1")])
    assert r["ok"] is False and r["launched"] is False and r["issue"]
    assert r["why"] == "띄울 자리가 없다 — 테스트" and r["loc"].endswith("#launch")
    logs = [e["text"] for e in tracker.logs(conn, r["issue"])]
    assert any(t.startswith(issues.LAUNCH_FAIL_HEAD) for t in logs)


def test_dedup_returns_same_issue_and_attaches(token, conn):
    with LiveConsole() as c:
        _s1, r1 = _json(c, "/issues/new", [("text", "두 번 누름")])
        _s2, r2 = _json(c, "/issues/new", [("text", "두 번 누름")], [("files", "b.txt", b"b")])
    assert r1["issue"] == r2["issue"]
    assert [f["name"] for f in tracker.files_for(conn, r1["issue"])] == ["b.txt"]


def test_refine_launches_after_files_and_not_on_failure(token, conn, monkeypatch):
    seen = []

    def fake(conn_, row):
        seen.append(len(tracker.files_for(conn_, row["id"])))
    monkeypatch.setattr(issues, "_launch_reinterpret", fake)
    with LiveConsole() as c:
        _s, r = _json(c, "/issues/new", [("text", "다듬기"), ("refine", "1")], [("files", "c.txt", b"c")])
        _s, r2 = _json(c, "/issues/new", [("text", "다듬기 실패"), ("refine", "1")], [("files", "d.txt", b"")])
    assert r["ok"] is True and seen == [1]                       # 첨부가 오른 뒤에 불렸다
    assert r2["ok"] is False and seen == [1]                     # 실패면 안 부른다
    assert "[첨부 실패] 1개 — d.txt: 0 바이트 — 저장하지 않는다 — 세션은 띄우지 않았다" in [
        e["text"] for e in tracker.logs(conn, r2["issue"])]


def test_reinterpret_prompt_carries_attachments(conn):
    iid = tracker.create(conn, "첨부 있는 다듬기", size="M")
    plain = issues.reinterpret_prompt(tracker.get(conn, iid))
    assert "첨부 파일(참고자료" not in plain
    issue_file.save(conn, iid, "cap.png", b"png")
    assert "cap.png" in issues.reinterpret_prompt(tracker.get(conn, iid))


def test_to_claude_sets_owner(token, conn):
    with LiveConsole() as c:
        _s, r = _json(c, "/issues/new", [("text", "클로드에게"), ("to_claude", "1")])
    assert tracker.get(conn, r["issue"])["owner"] == "claude"


# ── 2. 종전 urlencoded 길 ──────────────────────────────────────────────────

def test_urlencoded_quick_form_path_unchanged(token, conn):
    with LiveConsole() as c:
        st, loc, _b = c.post("/issues/new", {"title": "빠른등록 그대로", "back": "/issues?view=made"}, token="tok")
        st_cli, h, _ = c.request("POST", "/issues/new",
                                 {"Content-Type": "application/x-www-form-urlencoded",
                                  "X-Watchdog-Src": "cli:issue-new"},
                                 b"token=tok&title=cli+%EA%B8%B8&size=S&req=none")
        bad, _l, body = c.post("/issues/new", {"title": "x"}, token="nope")
    assert st == 302 and loc.startswith("/issues?view=made&added=")
    iid = int(loc.rsplit("=", 1)[1])
    assert (tracker.get(conn, iid)["src_kind"], tracker.get(conn, iid)["src_detail"]) == ("web", "빠른등록 폼")
    assert st_cli == 302 and "added=" in h["location"]
    cli = tracker.get(conn, int(h["location"].rsplit("=", 1)[1]))
    assert cli["src_kind"] == "cli" and cli["title"] == "cli 길"
    assert bad == 403 and "토큰 불일치" in body


def test_urlencoded_413_limit_stays_form_limit(token):
    assert console.post_max_bytes("/issues/new") == console.MAX_POST_BYTES
    assert console.post_max_bytes("/issues/new", "application/x-www-form-urlencoded") == console.MAX_POST_BYTES
    assert console.post_max_bytes("/issues/new", "multipart/form-data; boundary=x") == issue_file.MAX_UPLOAD_BYTES
    with LiveConsole() as c:
        st, _h, body = c.request("POST", "/issues/new", {"Content-Type": "application/x-www-form-urlencoded",
                                                         "Content-Length": str(console.MAX_POST_BYTES + 1)})
    assert st == 413 and "64KB" in body


def test_route_row_is_field_auth_multipart():
    r = console.POST_ROUTES.resolve("POST", "/issues/new")
    assert (r.auth, r.body, r.resp, r.limit()) == ("field", "multipart", "html", issue_file.MAX_UPLOAD_BYTES)
    assert console.POST_ROUTES.resolve("POST", "/issues/new/") is None       # 꼬리 슬래시는 옛 사슬(404) 그대로


# ── 3. 이어 하기 ─────────────────────────────────────────────────────────────

def test_file_retry_json_and_html_paths(token, conn):
    iid = tracker.create(conn, "다시 올리기", size="M")
    with LiveConsole() as c:
        st, r = _json(c, f"/issues/{iid}/file", [("note", "n1"), ("note", "n2")],
                      [("file", "g.txt", b"g"), ("file", "h.txt", b"")])
        st_html, h, _ = _post(c, f"/issues/{iid}/file", [("token", "tok")], [("file", "i.txt", b"i")])
        st_none, r_none = _json(c, f"/issues/{iid}/file", [])
    assert st == 200 and r == {"ok": False, "uploaded": ["g.txt"],
                               "failed": [{"name": "h.txt", "why": "0 바이트 — 저장하지 않는다"}]}
    assert st_html == 302 and h["location"] == f"/issues/{iid}"
    assert st_none == 400 and r_none["ok"] is False
    assert [f["note"] for f in tracker.files_for(conn, iid) if f["name"] == "g.txt"] == ["n1"]


def test_session_json_launches_with_defaults(token, conn, launches):
    iid = tracker.create(conn, "파일 빼고 세션 시작", size="M")
    with LiveConsole() as c:
        st, _h, body = c.request("POST", f"/issues/{iid}/session", {"Content-Type": "application/x-www-form-urlencoded"},
                                 b"token=tok&fmt=json&back=%2Fissues")
    r = json.loads(body)
    assert st == 200 and r["ok"] is True and r["launched"] is True and r["talk"] == f"/issues/{iid}/talk"
    assert len(launches) == 1


def test_session_json_refuses_idea(token, conn, no_launch):
    iid = tracker.create(conn, "조각", kind="idea")
    code, r = issues.handle_session_json(iid, {"token": ["tok"], "fmt": ["json"]})
    assert code == 409 and r["launched"] is False and r["why"]


# ── 4. 판 폼·여는 길 ─────────────────────────────────────────────────────────

def _views(conn):
    tracker.create(conn, "보이는 이슈", size="M")
    return {"turn": flow_view.render_page("TOK"),
            "made": made_view.render_page({"view": ["made"]}, token="TOK")}


def test_issue_views_carry_sheet_button_and_script(conn):
    for name, html in _views(conn).items():
        assert html.count('<form id="new" class="ni"') == 1, name
        assert 'enctype="multipart/form-data"' in html, name
        # 도구줄 것은 아이콘만(단추 규칙 #20278 어긋남 39) — 이름은 aria-label, 툴팁 끝 글쇠 n 은 data-kbd
        assert 'class="ni-new ni-ic" href="/issues#new" data-wd-new data-kbd="n" aria-label="새 이슈"' in html, name
        assert '새 이슈</a>' not in html.split('class="ni-new ni-ic"')[1].split('</a>')[0], name
        assert newissue.NEW_TIP in html, name
        assert ui.NEWISSUE_HOOK_JS in html and ui.NEWISSUE_JS not in html, name     # 창 속은 자산, 쪽에는 갈고리만(#20485 판 2)
        assert 'name="text"' in html and "data-wd-compose" in html, name
        assert 'input type="text" name="title"' not in html.split('<form id="new"')[1].split("</form>")[0], name
        assert "quickfold" not in html, name


def test_sheet_words_and_limits_and_launch_line(conn):
    tracker.setting_set(conn, "launch.model", "opus")
    tracker.setting_set(conn, "launch.effort", "high")
    html = newissue.block("TOK", "/issues")
    for w in ("첫 줄은 제목, 둘째 줄부터는 세션이 처음 읽을 말", "닫기 — 쓰던 글과 첨부는 남는다", "파일 넣기",
              "한 파일 200MB, 한 번에 300MB까지", "다른 방식으로 담기", "다듬어 담기", "클로드에게 맡기고 담기",
              "세션은 설정의 띄우기 기본값(지금 opus · high · 머지 전 확인)으로 뜨고, 뜨면 대화 면으로 간다.",
              "담기만", "담고 세션 시작", 'name="launch" value="1"', 'name="refine" value="1"', 'name="to_claude" value="1"',
              'type="file" name="files" multiple'):
        assert w in html, w
    assert 'data-rows' not in html and 'data-peek' not in html and 'data-pk' not in html


def test_chains_view_has_no_new_button():
    assert "data-wd-new" not in flow_view.toolbar("chains")


def test_keys_layer_and_fab_open_the_sheet():
    # 새 이슈 창(#20485 판 2) — 키 층은 창 주인의 창 틀을 부르고, 창 틀이 없을 때만 종전 길(이슈 화면 `#new`)
    assert "sw.newIssue({origin:document.activeElement,how:'key',q:" in ui.KEYS_JS
    assert "go(WDB+'/issues#new')" in ui.KEYS_JS and "WdNewIssue.open" not in ui.KEYS_JS
    assert "location.hash==='#new'&&!window.wdSecWin&&focusTitle()" in ui.KEYS_JS
    page = ui.page("x", "<p>x</p>", active="/")
    assert 'href="/issues#new" data-wd-new' in page


def test_css_section_present():
    css = ui.CSS
    assert "html:not(.ni-js) .ni:target,.ni.on{display:flex}" in css
    assert "@media (min-width:1180px){.ni-new{display:inline-flex}}" in css
    assert "width:440px" in css.split("/* 새 이슈 판")[1]


# ── 저장소 화면에서 여는 판(이슈 #20028 판 4) ─────────────────────────────────

def judged(key="aa", *todos, can=True, name=None, path=None):
    """판정 사전에서 판이 읽는 칸만."""
    return {"key": key, "name": name or f"이름-{key}", "path": path or f"~/{key}", "can_launch": can, "state": "ok" if can else "nolaunch",
            "word": "세션 못 띄움", "tail": "", "more": 0, "caps": {"session": {"text": "폴더 신뢰가 없다"}},
            "fixes": [{"todo": None}] + [{"todo": t} for t in todos]}


TRUST = {"id": "trust", "title": "가 폴더 신뢰하기", "body": "실행한다\n\ncd ~/aa && claude", "pc": True}
DECL = {"id": "decl", "title": "가 선언 고치기", "body": "고친다", "pc": False}


def _sheet(p, tails=None):
    return newissue.sheet("TOK", "/repos", defaults.factory("launch"), preset=p, tails=tails)


def test_안_채운_판은_종전과_바이트까지_같다():
    """이슈 화면의 판은 저장소 줄을 얹기 전(2ecc586)에 찍은 지문 그대로다. 판을 일부러 고치는 날 새로 찍는다."""
    html = newissue.sheet("TOK", "/issues", defaults.factory("launch"))
    assert hashlib.sha256(html.encode()).hexdigest() == "9f73821c05c4263b4c8288c5757059c185997c465832b6760b9ff4d9a3061ea5"
    for mark in ("data-ni-preset", "data-ni-pc", 'name="repo"', 'name="home"', "rk-"):
        assert mark not in html
    # 이슈 화면의 판(`block`)은 이제 「안 정함」 저장소 접이와 그 스타일을 늘 싣는다(이슈 #20179 판 2 갈림길 5) — `sheet` 에 `pick` 을
    # 안 주면 그대로다. 접이 글은 `tests/test_repo_ask_20179.py`.
    assert ui.REPOPICK_CSS_URL in newissue.block("TOK", "/issues")


def test_채울_것은_판정에서만_나온다():
    js = [judged("aa", DECL), judged("bb", TRUST, can=False)]
    got = newissue.preset(js, "aa", "")
    assert (got["text"], got["pc"], got["repo"]["key"]) == ("", False, "aa")
    got = newissue.preset(js, "bb", "trust")
    assert (got["text"], got["pc"]) == ("가 폴더 신뢰하기\n실행한다\n\ncd ~/aa && claude", True)
    got = newissue.preset(js, "", "manifest")
    assert got["repo"] is None and got["pc"] and got["text"].endswith(repos.MIN_MANIFEST.strip())
    for key, want in (("bb", ""), ("aa", "trust"), ("zz", ""), ("zz", "decl"), ("", ""), ("", "decl"), ("aa", "manifest"), ("zz", "manifest")):
        assert newissue.preset(js, key, want) is None, (key, want)


def test_맡기기_판은_저장소를_바꿀_수_있다():
    js = [judged("aa"), judged("bb"), judged("cc", can=False)]
    html = _sheet(newissue.preset(js, "aa", ""), {"bb": "팀 이슈로 만든다"})
    row = html[html.index('<details class="rk-fold">'):html.index('<div class="ni-drop"')]      # 첨부 칸 앞, 접힌 채
    assert html.index("</textarea>") < html.index("rk-fold")
    assert re.findall(r'<input type="radio" name="repo" value="(\w+)"([^>]*)>', row) == [
        ("aa", " checked"), ("bb", ""), ("cc", " disabled"), ("none", "")]                     # 「저장소 없음」 줄(이슈 #20179 판 5)
    assert re.findall(r'<template data-ib-line="(\w+)">', row) == ["aa", "bb", "none"] and "팀 이슈로 만든다" in row
    assert 'type="hidden" name="repo"' not in html
    assert 'data-ni-preset="aa/"' in html and "data-ni-pc" not in html and "담고 세션 시작" in html and "다듬어 담기" in html
    assert 'name="home" value="repos"' in html and 'name="home_key" value="aa"' in html
    assert re.findall(r'href="([^"]*)" data-ni-close', html) == ["/repos#repo-aa"] * 2
    assert newissue.REPOS_PATH == repos_page.PATH


def test_손볼_것에서_온_판은_저장소가_글이다():
    html = _sheet(newissue.preset([judged("aa", DECL)], "aa", "decl"), {"aa": "팀 이슈로 만든다"})
    assert 'type="hidden" name="repo" value="aa"' in html and 'type="radio"' not in html
    text = " ".join(re.sub(r"<[^>]+>", " ", html[html.index("ni-repo"):html.index('<div class="ni-drop"')]).split())
    assert text.endswith("저장소 이름-aa aa ~/aa · 팀 이슈로 만든다")
    assert "담고 세션 시작" in html and "다른 방식으로 담기" in html and ">가 선언 고치기\n고친다</textarea>" in html


def test_PC_에서_할_일은_담기만_된다():
    html = _sheet(newissue.preset([judged("bb", TRUST, can=False)], "bb", "trust"))
    assert "data-ni-pc" in html and html.count('type="submit"') == 1
    assert '<button class="ni-btn pri" type="submit" data-ni-act="save">담기만</button>' in html
    assert newissue.PC_NOTE in html and "띄우기 기본값" not in html and "다른 방식으로 담기" not in html
    assert "cd ~/aa &amp;&amp; claude</textarea>" in html


def test_채운_판은_이름과_글을_이스케이프한다():
    evil = '</textarea><script>"x'
    for want, j in (("", judged("aa", name=evil, path=evil)), ("decl", judged("aa", {**DECL, "title": evil, "body": evil}, name=evil, path=evil))):
        html = _sheet(newissue.preset([j], "aa", want), {"aa": evil})
        assert "<script" not in html and html.count("</textarea>") == 1 and "&lt;script&gt;" in html


@pytest.fixture
def two(conn, tmp_path, monkeypatch):
    """`aa` 는 세션이 뜨고 `nt` 는 폴더 신뢰가 없다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("aa", "nt"):
        (tmp_path / key).mkdir()
        repos.add(conn, key, github=f"own/{key}", base="main", label=f"이름-{key}")
        repos.bind(conn, key, "local", str(tmp_path / key))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(tmp_path / "aa"): {"hasTrustDialogAccepted": True}}}))
    return conn


def _tags(conn, iid):
    return tracker.get(conn, iid)["tags"].split(",")


def test_고른_저장소가_태그로_붙고_기본_태그는_남는다(token, two, no_launch):
    for base, want in (("", ["repo:nt"]), ("가,나", ["가", "나", "repo:nt"]), ("가,repo:aa,나,repo:bb", ["가", "repo:nt", "나"])):
        tracker.setting_set(two, "issue.tags", base)
        with LiveConsole() as c:
            st, r = _json(c, "/issues/new", [("text", f"담기 {base}"), ("repo", "nt")])
        assert st == 200 and r["ok"] and sorted(_tags(two, r["issue"])) == sorted(want) and "home" not in r
        assert repos.repo_key_for(two, r["issue"]) == "nt"


def test_저장소_없음을_고른_담기는_그_꼬리표를_단다(token, two, no_launch):
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "메모"), ("repo", "none")])
    assert st == 200 and r["ok"] and "repo:none" in _tags(two, r["issue"])


def test_고른_저장소_폴더에서_뜬다(token, two, launches, tmp_path, monkeypatch):
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    with LiveConsole() as c:
        _st, r = _json(c, "/issues/new", [("text", "띄우기"), ("repo", "aa"), ("launch", "1")])
    assert r["launched"] is True and [str(k["cwd"]) for k in launches] == [str(tmp_path / "aa")]


@pytest.mark.parametrize("how", [("launch", "1"), ("refine", "1")])
def test_못_띄우는_저장소로_띄우기는_만들기_전에_거절한다(token, two, no_launch, how):
    n = _count(two)
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "띄우기"), ("repo", "nt"), how])
        st2, _h, page = _post(c, "/issues/new", [("token", "tok"), ("text", "띄우기"), ("repo", "nt"), how])
    assert (st, r) == (409, {"ok": False, "why": "이름-nt 에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 만들지 않았다"})
    assert st2 == 409 and "폴더 신뢰가 없다. 아무것도 만들지 않았다" in page
    assert _count(two) == n


@pytest.mark.parametrize("more", [[], [("launch", "1")]])
def test_모르는_저장소는_400_이고_아무것도_안_만든다(token, two, no_launch, more):
    n = _count(two)
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "담기"), ("repo", "zz<b>"), *more])
    assert st == 400 and r["why"] == "모르는 저장소다: zz<b> — 아무것도 만들지 않았다" and _count(two) == n


def test_제목이_같아도_저장소가_다르면_다른_이슈다(token, two):
    with LiveConsole() as c:
        a, b, b2, none = (_json(c, "/issues/new", [("text", "같은 제목"), *([("repo", k)] if k else [])])[1]["issue"] for k in ("aa", "nt", "nt", ""))
    assert a != b and b2 == b and none == b                        # 저장소를 안 준 요청의 가드는 종전 그대로다
    assert (_tags(two, a), _tags(two, b)) == (["repo:aa"], ["repo:nt"])


def test_저장소_화면에서_온_판은_그_화면으로_돌아간다(token, two, no_launch):
    """주소의 키는 사람이 바꾼 저장소(`nt`)가 아니라 온 저장소(`aa`)다. 등록 전이거나 모르는 키면 조각이 없다."""
    home = [("home", "repos"), ("home_key", "aa"), ("back", "/repos")]
    with LiveConsole() as c:
        _s, r = _json(c, "/issues/new", [("text", "하나"), ("repo", "nt"), *home])
        _s, bad = _json(c, "/issues/new", [("text", "첨부 실패"), ("repo", "nt"), *home], [("files", "z.txt", b"")])
        _s, none = _json(c, "/issues/new", [("text", "둘"), ("home", "repos"), ("home_key", "")])
        _s, odd = _json(c, "/issues/new", [("text", "셋"), ("home", "repos"), ("home_key", 'x"\r\nA: b')])
        st, h, _b = _post(c, "/issues/new", [("token", "tok"), ("text", "스크립트 없이"), ("repo", "nt"), *home])
    assert r["home"] == f"/repos?added={r['issue']}#repo-aa" and r["loc"] == f"/issues/{r['issue']}?back=/repos"
    assert bad["ok"] is False and bad["home"] == f"/repos?added={bad['issue']}#repo-aa"
    assert none["home"] == f"/repos?added={none['issue']}" and odd["home"] == f"/repos?added={odd['issue']}"
    assert st == 302 and re.fullmatch(r"/repos\?added=\d+#repo-aa", h["location"])


def test_선언_없는_폴더의_할_일에는_등록_기본_태그의_저장소도_안_붙는다(token, two, no_launch):
    """판이 「안 고름 · 아직 등록하지 않은 저장소다」라고 말했다. 저장소 화면의 칸이 없는 요청은 종전 그대로 기본 태그를 받는다."""
    bare = [("home", "repos"), ("home_key", "")]
    with LiveConsole() as c:
        for n, (base, want) in enumerate((("가,repo:aa,나", "가,나"), ("repo:aa", ""), ("", ""), ("가", "가"))):
            tracker.setting_set(two, "issue.tags", base)
            got = _json(c, "/issues/new", [("text", f"선언 {n}"), *bare])[1]["issue"]
            assert tracker.get(two, got)["tags"] == want, base
            plain = _json(c, "/issues/new", [("text", f"그냥 {n}")])[1]["issue"]
            assert tracker.get(two, plain)["tags"] == base
        tracker.setting_set(two, "issue.tags", "repo:aa")
        tagged, kept, again = (_json(c, "/issues/new", [("text", "같은 제목"), *more])[1]["issue"] for more in ([], bare, bare))
        st, h, _b = _post(c, "/issues/new", [("token", "tok"), ("text", "스크립트 없이"), *bare])
    assert tagged != kept == again                                         # 저장소가 달린 앞 이슈는 다른 일이다
    assert st == 302 and tracker.get(two, int(h["location"].split("=")[1]))["tags"] == ""


def test_저장소_화면으로_되돌아가는_주소를_받는다():
    assert issues.safe_back("/repos") == "/repos" and issues.safe_back("/repos/x") == "/issues"


@pytest.mark.parametrize("exc", [RuntimeError("뜻밖"), KeyError("칸"), __import__("sqlite3").OperationalError("잠겼다")])
def test_이슈_화면_판은_접이_재료가_터져도_접이_없이_선다(conn, monkeypatch, capsys, exc):
    """이슈 화면의 판은 저장소 접이를 늘 세운다(이슈 #20179 판 2 갈림길 5 — 예전 그물 「저장소 꼬리를 안 읽는다」를 걷었다). 접이
    재료(`repo_pick.light_judged`)가 무엇으로 터지든 이슈 목록은 서고 판은 접이와 그 스타일 없이 선다(리뷰 1회차) — stderr 한 줄."""
    def broken(conn):
        raise exc
    monkeypatch.setitem(newissue._PICK_MEMO, "key", None)
    monkeypatch.setattr(repo_pick, "light_judged", broken)
    html = newissue.block("TOK", "/issues")
    assert 'name="text"' in html and '<details class="rk-fold"' not in html and ui.REPOPICK_CSS_URL not in html
    for page in (flow_view.render_page("tok"), made_view.render_page({}, token="tok")):
        assert '<form id="new"' in page and '<details class="rk-fold"' not in page
    assert "[newissue] 저장소 접이를 못 지었다" in capsys.readouterr().err


def test_이슈_화면_판의_접이_재료는_지문이_같으면_다시_쓴다(conn, monkeypatch):
    """이슈 목록이 늘 싣는 판이라 가벼운 판정을 `PICK_TTL_S` 동안 다시 쓰고, 등록이 바뀌면(지문) 그 전에도 다시 짓는다."""
    calls, real = [], repo_pick.light_judged
    monkeypatch.setitem(newissue._PICK_MEMO, "key", None)
    monkeypatch.setattr(repo_pick, "light_judged", lambda c: calls.append(1) or real(c))
    newissue.block("TOK", "/issues")
    newissue.block("TOK", "/issues")
    assert calls == [1]
    repos.add(conn, "zz", github="own/zz", base="main")
    assert 'value="zz"' in newissue.block("TOK", "/issues") and calls == [1, 1]
    monkeypatch.setitem(newissue._PICK_MEMO, "at", newissue._PICK_MEMO["at"] - newissue.PICK_TTL_S)
    newissue.block("TOK", "/issues")
    assert calls == [1, 1, 1]


# ── 5. 순수 조각(node) ────────────────────────────────────────────────────────

def _pure(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — newissue.js 순수 함수 검사를 건너뛴다")
    js = ("var W = {}; (new Function('window', 'document', %s))(W, undefined);"
          "console.log(JSON.stringify(W.WdNewIssuePure.%s));") % (json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS), expr)
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_pure_mid_name_keeps_last_18():
    head, tail = _pure("midName('Screenshot_20261202_213801_Chrome.jpg')")
    assert tail == "_213801_Chrome.jpg" and head + tail == "Screenshot_20261202_213801_Chrome.jpg"
    assert _pure("midName('a.png')") == ["", "a.png"]


def test_pure_size_label():
    assert _pure("sizeLabel(308224)") == "301 KB"
    assert _pure("sizeLabel(10)") == "1 KB"
    assert _pure("sizeLabel(1572864)") == "1.5 MB"


def test_pure_limits():
    mb = 1048576
    r = _pure(f"limits([{201 * mb}, {150 * mb}, {160 * mb}], {200 * mb}, {300 * mb}, 20)")
    assert r["errs"] == ["200MB 넘음", "", ""] and r["over"] == "한 번에 300MB까지 — 10 MB 넘음" and r["count"] == ""
    r = _pure("limits([1,1,1], 100, 1000, 2)")
    assert r["count"] == "한 번에 2개까지 — 1개 넘음" and r["over"] == ""


def test_pure_title_of_follows_inbox_split():
    assert _pure("titleOf('\\r\\n  첫 줄 \\r\\n둘째')") == "첫 줄"
    assert _pure("titleOf('   ')") == ""


def test_launch_line_without_effort():
    d = defaults.factory("launch")
    assert d["launch.model"] == "opus" and d["launch.effort"] == "-"
    assert "(지금 opus · 머지 전 확인)으로 뜨고" in newissue._launch_line(d)          # effort 가 '-'(지정 안 함)면 모델만


@pytest.mark.parametrize("mode, perm, want", [
    ("do", "-", ""), ("probe", "-", " · 조사만"), ("design", "-", " · 설계까지"), ("approve", "-", " · 설계 확인"),
    ("review", "-", " · 머지 전 확인"), ("review", "plan", " · 설계까지"), ("probe", "plan", " · 조사만")])
def test_launch_line_names_the_direction(mode, perm, want):
    """「처리」는 안 적는다(이슈 #20611). 권한 모드 plan 이면 실제로 뜨는 방향인 「설계까지」다."""
    line = newissue._launch_line({**defaults.factory("launch"), "launch.mode": mode, "launch.perm_mode": perm})
    assert f"(지금 opus{want})으로 뜨고" in line


def test_launch_line_stay_branch():
    """새 이슈 창(#20485 판 2)은 띄워도 보던 화면에 머문다 — `stay` 가 거짓이면 쪽 폼 글 그대로."""
    d = defaults.factory("launch")
    stay = newissue._launch_line(d, stay=True)
    assert "띄워도 이 화면에 머문다" in stay and "「담기만」 뒤 이슈에서 띄운다" in stay and "대화 면으로 간다" not in stay
    assert newissue._launch_line(d) == newissue._launch_line(d, stay=False) and "뜨면 대화 면으로 간다" in newissue._launch_line(d)


def test_launch_line_says_skip_perms_when_on():
    """판 단추는 설정 `launch.skip_perms` 를 곧바로 쓴다 — 켜져 있으면 바닥 줄이 「권한 확인 생략」을 말한다(머지 전 리뷰 Minor)."""
    on = newissue._launch_line({"launch.model": "opus", "launch.effort": "high", "launch.skip_perms": True, "launch.perm_mode": "-"})
    off = newissue._launch_line({"launch.model": "opus", "launch.effort": "high", "launch.skip_perms": False, "launch.perm_mode": "-"})
    plan = newissue._launch_line({"launch.model": "opus", "launch.effort": "high", "launch.skip_perms": True, "launch.perm_mode": "plan"})
    assert "지금 opus · high · 권한 확인 생략" in on
    assert "권한 확인 생략" not in off and "권한 확인 생략" not in plan


def test_js_review_guards_present():
    """머지 전 리뷰 Important 둘의 그물 — 띄우기 실패는 쓰던 글을 비우고, 글이 든 클립보드는 그림을 가로채지 않는다."""
    import pathlib
    js = (pathlib.Path(__file__).resolve().parent.parent / "web" / "newissue.js").read_text(encoding="utf-8")
    lf = js[js.index("function launchFail"):js.index("function afterFiles")]   # 새 이슈 창(#20485 판 2) — 「첨부 뒤 끝」 함수 이름
    assert lf.index("clearDraft()") < lf.index("mode = 'lfail'")
    assert "getData('text/plain')" in js


def test_clear_draft_unchecks_projects():
    """띄우기 실패 뒤 비운 판에 프로젝트 체크가 남으면 다음 이슈가 말없이 팀 이슈가 된다(서버에 지우기가 없다, 최종 리뷰 I4) —
    `clearDraft` 가 `project` 칸을 모두 풀고 프로젝트 접이(`data-ni-projects`)를 닫는다."""
    import pathlib
    js = (pathlib.Path(__file__).resolve().parent.parent / "web" / "newissue.js").read_text(encoding="utf-8")
    cd = js[js.index("function clearDraft"):js.index("/* ── 첨부 ── */")]
    assert "input[name=\"project\"]" in cd and ".checked = false" in cd
    assert "[data-ni-projects]" in cd and ".open = false" in cd


def test_쓰던_글의_열쇠는_판마다_다르다():
    assert _pure("draftKeys(null, '')") == ["wd-new-draft", "wd-new-files"]
    keys = [_pure(f"draftKeys({json.dumps(p)}, {json.dumps(t)})")[0] for p, t in (("aa/", ""), ("bb/", ""), ("aa/trust", "가"), ("aa/trust", "나"))]
    assert len({*keys, "wd-new-draft"}) == 5


def test_launch_line_names_the_model_that_really_launches(monkeypatch, tmp_path):
    """저장값이 API 모델이어도 「구동기」가 claude 면 실제로 뜨는 것을 말한다(이슈 #20644)."""
    import driver
    helpers.fake_driver(monkeypatch, tmp_path)
    import fakedrv_core
    monkeypatch.setattr(fakedrv_core, "MODELS", driver.Models(("fake-small", "fake-big"), ("low", "turbo"), "fake-small"))
    c = tracker.connect()
    try:
        defaults.put(c, "launch.model", "fake-big")
        defaults.put(c, "launch.effort", "turbo")
        got = {}
        for on in ("claude", "api"):
            defaults.put(c, "driver.on", on)
            got[on] = newissue._launch_line(newissue._launch_defaults())
    finally:
        c.close()
    assert "(지금 opus · 머지 전 확인)" in got["claude"]
    assert "(지금 fake-big · turbo · 머지 전 확인)" in got["api"]

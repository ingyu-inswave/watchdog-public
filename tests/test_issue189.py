"""이슈 #189 관제소 개선요건 — 유지보수 표기(5항) 등 횡단 회귀.

항목별 그물이 이미 사는 자리(test_menu·test_tracker·test_merge_queue)는
거기 두고, 새 축(maint·support_url)만 여기 모은다.
"""
import io
import json

import pytest

import issues
import projects
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ----------------------------------------------------------- 저장 게이트

def test_issue_maint_and_support_url_roundtrip(conn):
    iid = tracker.create(conn, "유지보수 건", size="M")
    assert tracker.update(conn, iid, maint="1",
                          support_url="https://sup.example/reg/7") is True
    row = tracker.get(conn, iid)
    assert row["maint"] == 1
    assert row["support_url"] == "https://sup.example/reg/7"
    # 해제 — 폼 select 는 '0' 을 보낸다.
    assert tracker.update(conn, iid, maint="0", support_url="") is True
    row = tracker.get(conn, iid)
    assert (row["maint"], row["support_url"]) == (0, "")


def test_issue_support_url_rejects_non_http(conn):
    """href 가 되는 값 — 스킴을 입력에서 받으면 javascript: 가 링크로 산다
    (issue_commit.gh_repo 의 교훈). https?:// 밖은 저장 전체 거부."""
    iid = tracker.create(conn, "유지보수 건", size="M")
    assert tracker.update(conn, iid, support_url="javascript:alert(1)") is False
    assert tracker.get(conn, iid)["support_url"] == ""


def test_project_maint_and_support_url(conn):
    pid = tracker.project_create(conn, "proj-a", "프로젝트 A")
    assert tracker.project_update(
        conn, pid, maint="1", support_url="https://sup.example/reg/9") is True
    row = tracker.project_get(conn, pid)
    assert row["maint"] == 1
    assert row["support_url"] == "https://sup.example/reg/9"
    assert tracker.project_update(
        conn, pid, support_url="javascript:x") is False


# ----------------------------------------------------------- 화면·프롬프트

def test_detail_shows_support_link(conn):
    iid = tracker.create(conn, "유지보수 건", size="M")
    tracker.update(conn, iid, maint="1",
                   support_url="https://sup.example/reg/7")
    conn.commit()
    _code, html = issues.render_issue_detail("T", iid)
    assert 'href="https://sup.example/reg/7"' in html
    assert "유지보수" in html


def test_session_prompt_carries_maint(conn):
    iid = tracker.create(conn, "유지보수 건", size="M")
    tracker.update(conn, iid, maint="1",
                   support_url="https://sup.example/reg/7")
    text = issues.session_prompt(tracker.get(conn, iid))
    assert "유지보수: 기술지원시스템 등록 대상" in text
    assert "https://sup.example/reg/7" in text


def test_session_prompt_unchanged_without_maint(conn):
    """표기 없는 이슈의 프롬프트에 유지보수 조각이 안 낀다 — 전문 등가
    계약(무프로젝트 이슈 프롬프트 바이트 동일)의 연장."""
    iid = tracker.create(conn, "평범한 건", size="M")
    text = issues.session_prompt(tracker.get(conn, iid))
    assert "유지보수" not in text
    assert "기술지원 등록 건" not in text


def test_project_edit_fields_carry_maint():
    """편집 카드·상한 초과 되싣기 폼이 같은 _edit_fields 를 쓴다 — 필드가
    한쪽에서 떨어지면 재제출이 값을 지운다(#124 의 branch 사고와 같은 형태)."""
    html = projects._edit_fields(
        {"name": "n", "app_id": "", "branch": "",
         "maint": 1, "support_url": "https://sup.example/reg/7"}, "active")
    assert 'name="maint"' in html
    assert 'value="https://sup.example/reg/7"' in html
    assert '<option value="1" selected' in html


# ----------------------------------------------------- 6항 — JSON API·CLI

def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def test_api_show_returns_whitelisted_fields(conn):
    iid = tracker.create(conn, "API 조회 건", body="본문", due="2026-09-01", size="M")
    code, text = issues.handle_api_show(iid)
    import json
    obj = json.loads(text)
    assert (code, obj["id"], obj["title"]) == (200, iid, "API 조회 건")
    assert obj["body"] == "본문" and obj["due"] == "2026-09-01"
    # 내부 재료는 계약 밖 — 화면 리팩토링이 API 에 볼모잡히지 않게
    assert "owner_hint" not in obj


def test_api_show_missing_is_404(conn):
    code, text = issues.handle_api_show(999999)
    assert code == 404 and "없는 이슈" in text


def test_api_list_filters_state_and_omits_body(conn):
    a = tracker.create(conn, "열린 것", body="긴 본문", size="M")
    b = tracker.create(conn, "끝난 것", size="M")
    tracker.update(conn, b, state="done")
    import json
    code, text = issues.handle_api_list("open")
    rows = json.loads(text)
    ids = {r["id"] for r in rows}
    assert code == 200 and a in ids and b not in ids
    assert all("body" not in r for r in rows)
    code, text = issues.handle_api_list("nope")
    assert code == 400


def test_api_list_title_search_is_not_cut_at_the_list_limit(conn):
    """제목으로 찾기(이슈 #20676) — 목록의 200행 상한과 보관 가림에 안 걸린다. `%`·`_` 는 글자다."""
    import json
    old = tracker.create(conn, "주간 회고 1회차 — 옛", size="M")
    tracker.update(conn, old, state="done")
    held = tracker.create(conn, "주간 회고 2회차 — 보관", size="M")
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (held,))
    conn.commit()
    for n in range(210):
        tracker.create(conn, f"다른 것 {n}", size="M")
    code, text = issues.handle_api_list("", "주간 회고")
    rows = json.loads(text)
    assert code == 200 and [r["id"] for r in rows] == [old, held]
    assert all("body" not in r for r in rows)
    assert [r["id"] for r in json.loads(issues.handle_api_list("done", "주간 회고")[1])] == [old]
    assert json.loads(issues.handle_api_list("", "%")[1]) == []
    assert len(json.loads(issues.handle_api_list("", "다른 것")[1])) == 210


def test_issue_list_title_goes_to_the_console(conn, monkeypatch, capsys):
    """`bin/issue list --title` 은 그 글을 콘솔에 그대로 묻는다."""
    import importlib.machinery
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue")
    loader = importlib.machinery.SourceFileLoader("bin_issue_title", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("bin_issue_title", loader))
    loader.exec_module(mod)
    asked = []
    monkeypatch.setattr(mod, "cli_token", lambda: ("t", "http://x"))
    monkeypatch.setattr(mod, "call", lambda method, p, **kw: asked.append(p) or [])
    mod.main(["issue", "list", "--title", "주간 회고&x", "--state", "done"])
    assert asked == ["/api/issues?state=done&title=%EC%A3%BC%EA%B0%84+%ED%9A%8C%EA%B3%A0%26x"]


def test_api_update_partial_only_touches_given_fields(conn):
    iid = tracker.create(conn, "옛 제목", body="본문 유지", due="2026-09-01", size="M")
    code, text = issues.handle_api_update(iid, _form(title="새 제목"))
    import json
    obj = json.loads(text)
    assert (code, obj["title"]) == (200, "새 제목")
    # 안 준 필드는 그대로다 — 폼 화면(전 필드 재기록)과 다른 계약
    assert obj["body"] == "본문 유지" and obj["due"] == "2026-09-01"


def test_api_update_rejects_bad_domain_and_empty(conn):
    iid = tracker.create(conn, "검증 건", size="M")
    code, _ = issues.handle_api_update(iid, _form(state="finished"))
    assert code == 400
    code, _ = issues.handle_api_update(iid, _form())
    assert code == 400
    code, _ = issues.handle_api_update(999999, _form(title="x"))
    assert code == 404


def test_api_update_clears_with_empty_value(conn):
    """빈 문자열은 '비워라'다(keep_blank_values 계약) — due 해제가 실례."""
    iid = tracker.create(conn, "해제 건", due="2026-09-01", size="M")
    import json
    code, text = issues.handle_api_update(iid, _form(due=""))
    assert code == 200 and json.loads(text)["due"] is None


def test_api_update_forwards_owner_and_size(conn):
    """API_SET_FIELDS 에 owner·size 가 없으면 `bin/issue set --owner`·`--size`
    가 조용히 버려진다(이슈 #703) — handle_api_update 는 API_SET_FIELDS 로
    거른 키만 tracker.update 로 넘긴다."""
    iid = tracker.create(conn, "본건", size="S")
    code, text = issues.handle_api_update(iid, _form(size="L", owner="me"))
    import json
    obj = json.loads(text)
    assert code == 200 and (obj["size"], obj["owner"]) == ("L", "me")


# ------------------------------------------------- dep(`bin/issue set --dep`)

def test_api_update_dep_adds_dependency(conn):
    """이슈 #703 — dep 은 issue 행 컬럼이 아니라 issue_dep 행이다."""
    dep_id = tracker.create(conn, "선행", size="M")
    iid = tracker.create(conn, "본건", size="M")
    code, _ = issues.handle_api_update(iid, _form(dep=str(dep_id)))
    assert code == 200
    assert {d["id"] for d in tracker.deps_of(conn, iid)} == {dep_id}


def test_api_update_dep_parses_commas_and_hash_prefix(conn):
    a = tracker.create(conn, "선행A", size="M")
    b = tracker.create(conn, "선행B", size="M")
    iid = tracker.create(conn, "본건", size="M")
    code, _ = issues.handle_api_update(iid, _form(dep=f"#{a}, {b}"))
    assert code == 200
    assert {d["id"] for d in tracker.deps_of(conn, iid)} == {a, b}


def test_api_update_dep_rejects_nonnumeric(conn):
    iid = tracker.create(conn, "본건", size="M")
    code, text = issues.handle_api_update(iid, _form(dep="367,abc"))
    assert code == 400 and "이슈 번호" in text


def test_api_update_dep_rejects_done_dependency(conn):
    """`add_dep` 의 기존 거절(순환·자기참조·done)이 그대로 400 이 된다 —
    여기서 새로 검사하지 않는다."""
    done_id = tracker.create(conn, "이미 끝남", size="M")
    tracker.update(conn, done_id, state="done")
    iid = tracker.create(conn, "본건", size="M")
    code, text = issues.handle_api_update(iid, _form(dep=str(done_id)))
    assert code == 400 and "이미 완료" in text
    assert tracker.deps_of(conn, iid) == []


def test_api_update_dep_alone_is_not_a_missing_fields_400(conn):
    """dep 만 줘도(다른 필드 없이) '갱신할 필드가 없다' 400 이 아니다."""
    dep_id = tracker.create(conn, "선행", size="M")
    iid = tracker.create(conn, "본건", size="M")
    code, _ = issues.handle_api_update(iid, _form(dep=str(dep_id)))
    assert code == 200


def test_api_update_dep_and_field_together(conn):
    """dep 과 일반 필드를 한 요청에 같이 보내도 둘 다 반영된다."""
    dep_id = tracker.create(conn, "선행", size="M")
    iid = tracker.create(conn, "옛 제목", size="M")
    code, text = issues.handle_api_update(
        iid, _form(title="새 제목", dep=str(dep_id)))
    import json
    assert code == 200 and json.loads(text)["title"] == "새 제목"
    assert {d["id"] for d in tracker.deps_of(conn, iid)} == {dep_id}


# ------------------------------------------- bin/issue set --owner 안내 줄

def _load_issue_cli():
    """`bin/issue` 는 확장자가 없어 일반 import 가 안 된다."""
    import importlib.machinery
    import importlib.util
    import os
    import sys
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "issue")
    spec = importlib.util.spec_from_loader(
        "issue_cli_owner_msg", importlib.machinery.SourceFileLoader(
            "issue_cli_owner_msg", path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["issue_cli_owner_msg"] = mod
    spec.loader.exec_module(mod)
    return mod


def _fake_json_resp(obj):
    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(obj).encode("utf-8")
    return _R()


def test_cli_set_owner_claude_folded_message(monkeypatch, capsys):
    """수리 라운드 1 — 미판정 행(서버 응답 owner=''): 서버가 제안으로
    접었다는 사실을 안내한다."""
    cli = _load_issue_cli()
    monkeypatch.setattr(
        cli.urllib.request, "urlopen",
        lambda req, timeout=None: _fake_json_resp({"id": 7, "owner": ""}))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    cli.main(["issue", "set", "7", "--owner", "claude"])
    assert "제안으로 접혔다" in capsys.readouterr().out


def test_cli_set_owner_claude_ignored_message(monkeypatch, capsys):
    """수리 라운드 1 — 이미 판정된 행에 owner 와 **다른 필드를 같이** 보낸
    경우(서버 응답 owner='me', title 은 반영됨): 요청이 무시됐다는 사실과
    현재 값을 안내한다(옛 메시지 "접혔다" 는 여기 오면 거짓말이다 —
    owner_hint 도 안 세워졌으니 "확정해라" 가 가리킬 대상이 없다).

    `--owner` **단독**으로는 이 200 응답 자체가 안 온다 — 아래
    `test_cli_set_owner_claude_alone_on_judged_row_exits_loudly` 참조. 다른
    필드를 같이 보내야 `tracker.update` 의 `sets` 가 owner 제거 후에도
    안 비어 200 이 난다(수리 라운드 1 의 field-level no-op 계약)."""
    cli = _load_issue_cli()
    monkeypatch.setattr(
        cli.urllib.request, "urlopen",
        lambda req, timeout=None: _fake_json_resp(
            {"id": 7, "owner": "me", "title": "새 제목"}))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    cli.main(["issue", "set", "7", "--title", "새 제목", "--owner", "claude"])
    out = capsys.readouterr().out
    assert "무시됐다" in out
    assert "'me'" in out


def test_cli_set_owner_claude_alone_on_judged_row_exits_loudly(monkeypatch):
    """수리 라운드 1 — `--owner claude` **단독**으로 이미 판정된 행을 치면
    `tracker.update` 의 sets 가 owner 제거 후 비어 `False` 를 돌려주고,
    `handle_api_update` 는 그 `False` 를 "저장 거절 — 값 도메인을 봐라"
    400 으로 접는다. `bin/issue`(`call()`)는 HTTPError 를 잡아 그 문구
    그대로 `sys.exit` 한다 — 즉 위 test 의 "무시됐다" 안내 줄은 이 단독
    호출에는 **닿지 않는다**(advisor 상담 지적, 코드 수정 없이 여기 고정).
    문구는 부정확하지만("값 도메인" 이 아니라 이미판정 no-op) 침묵은 아니다
    — 사용자는 실패를 loudly 본다, 이유만 정확하지 않다."""
    cli = _load_issue_cli()

    def fake_urlopen(req, timeout=None):
        raise cli.urllib.error.HTTPError(
            req.full_url, 400, "Bad Request", {},
            io.BytesIO(json.dumps(
                {"error": "저장 거절 — 값 도메인을 봐라"}).encode("utf-8")))
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with pytest.raises(SystemExit) as e:
        cli.main(["issue", "set", "7", "--owner", "claude"])
    assert "저장 거절" in str(e.value)


def test_api_routes_and_cli_are_wired():
    import os
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(base, "console.py"), encoding="utf-8").read()
    assert 'u.path == "/api/issues" or u.path.startswith("/api/issues/")' in src
    assert "issues.handle_api_update(int(rest), form)" in src
    assert "def _send_json" in src
    cli = os.path.join(base, "bin", "issue")
    assert os.access(cli, os.X_OK), "bin/issue 실행권한"
    body = open(cli, encoding="utf-8").read()
    assert "X-Watchdog-Token" in body and "/api/issues" in body
